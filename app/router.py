"""Local action router: FunctionGemma-270M in front of Gemini (ROUTER_ENABLED=1).

For simple one-step commands ("note karo doodh lana hai", "remind me in 10 minutes", "kal ka mausam") a tiny
on-device model picks the tool and its arguments. The tool runs and the reply comes from a bilingual template,
so Gemini isn't called at all. Anything else, or anything that fails a check, takes the normal Gemini path:

    transcript ─► pre-check ─► FunctionGemma ─► parse ─► schema + meaning + grounding checks ─► run tool ─► template
          └─────────── no / fail at any step ──────────────────────────────────────────────────► Gemini (unchanged)

Prompt format (model card + Google's FunctionGemma formatting guide): a `developer` turn starting with
"You are a model that can do function calling with the following functions" plus the tool declarations, rendered
by the model's OWN chat template (tokenizer.apply_chat_template(..., tools=...)). The model answers with
    <start_function_call>call:NAME{key:<escape>text<escape>,n:5}<end_function_call>
Backends: transformers (ROUTER_MODEL, gated on Hugging Face -> HF_TOKEN) or onnxruntime (ROUTER_ONNX_MODEL).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from .config import settings
from .tools.registry import Tool, registry

log = logging.getLogger("router")

DEV_PROMPT = "You are a model that can do function calling with the following functions"
ESC = "<escape>"
# generation_config eos ids [1, 50, 106] + end of the (single) call we accept
STOP_TOKENS = ("<eos>", "<start_function_response>", "<end_of_turn>", "<end_function_call>")

# Words that signal each kind of action (pre-check + "does the tool match what was said?").
CUES = {
    "note": r"\bnotes?\b|\blikh\s*lo\b|\blikho\b|write (this|it) down|\bjot\b|yaad rakh|नोट|लिख",
    "reminder": r"\bremind|\breminders?\b|\balarm\b|yaad dila|याद दिला|रिमाइंडर|अलार्म",
    "time": r"\btime\b|\bdate\b|\bday\b|\bbaje\b|\bsamay\b|\btarikh\b|\btareekh\b|\bwaqt\b|समय|तारीख|बजे|टाइम|दिन",
    "weather": r"\bweather\b|\brain|\btemperature\b|\bmausam\b|\bbaarish\b|\bbarish\b|\bumbrella\b|\bgarmi\b|"
               r"\bthand\b|\bforecast\b|मौसम|बारिश|तापमान",
    "cricket": r"\bcricket\b|\bscores?\b|\bmatch\b|\bipl\b|\bwickets?\b|क्रिकेट|स्कोर|मैच",
    # controlling the app or the PC: theme, panels, mute, new chat, voice mode, websites, Notepad...
    "app": r"\b(open|close|kholo|khol|band|show|dikhao|start|launch)\b|खोल|बंद|\bpanel\b|\bsettings?\b|\bsidebar\b|"
           r"\blatency\b|\b(un)?mute\b|\bawaa?z\b|आवाज़?|\bvoice mode\b|वॉइस मोड|\bnew chat\b|\bnay[ai] chat\b|"
           r"नई चैट|नया चैट|\bnotepad\b|नोटपैड|\bcalculator\b|कैलकुलेटर|\bpaint\b|\bexplorer\b|\bwebsite\b|"
           r"\b(dark|light|night)\s*(mode|theme)\b|\btheme\b|डार्क|लाइट|थीम",
}
TOOL_GROUP = {"add_note": "note", "list_notes": "note", "add_reminder": "reminder", "list_reminders": "reminder",
              "cancel_reminder": "reminder", "get_current_datetime": "time", "get_weather": "weather",
              "get_cricket_scores": "cricket", "set_theme": "app", "open_panel": "app", "new_chat": "app",
              "set_mute": "app", "voice_mode": "app", "open_website": "app", "open_app": "app",
              "write_in_notepad": "app"}
# Requests the router must never take: they need Gemini's reasoning, search or the user's documents.
SKIP = {
    "documents": r"\b(documents?|pdfs?|resume|cv|files?)\b|दस्तावेज़|दस्तावेज|डॉक्यूमेंट",
    "web": r"\b(search|google|news|khabar|khabren|latest|wikipedia|look up)\b|ख़बर|खबर|समाचार",
    "reasoning": r"\b(why|explain|compare|should i|how to|how do|recommend|suggest|kyun|kyon|kyu|samjhao)\b|"
                 r"क्यों|समझाओ",
    "multi_step": r"\b(and then|then|after that|also|aur phir|phir|uske baad|saath hi)\b|और फिर|फिर|उसके बाद",
}
READ_ONLY = {"list_notes", "list_reminders", "get_current_datetime", "get_weather", "get_cricket_scores"}


@dataclass
class Decision:
    routed: bool
    reason: str                                   # "routed", or why the turn goes to Gemini
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""                                 # model output (for logs / eval)
    latency_ms: int = 0                           # model time only
    extra: dict[str, Any] = field(default_factory=dict)  # e.g. resolved reminder time, geocoded place


# ---------------------------------------------------------------------------
# pre-check (no model)
# ---------------------------------------------------------------------------
def cue_groups(text: str) -> set[str]:
    t = text.lower()
    return {g for g, pat in CUES.items() if re.search(pat, t)}


def precheck(text: str) -> str | None:
    """Return a fallback reason, or None if the router may try this text."""
    t = (text or "").strip()
    if not t:
        return "empty"
    if len(t.split()) > settings.router_max_words:
        return "too_long"
    low = t.lower()
    for reason, pat in SKIP.items():
        if re.search(pat, low):
            return reason
    groups = cue_groups(t)
    if not groups:
        return "no_action_words"
    # time words are usually arguments ("remind me at 6") and app words verbs on another target ("open my notes")
    if len(groups - {"time", "app"}) > 1:
        return "multi_step"
    return None


# ---------------------------------------------------------------------------
# FunctionGemma output parser
# ---------------------------------------------------------------------------
_CALL_RE = re.compile(r"<start_function_call>\s*call:([A-Za-z_][\w.\-]*)\s*(\{.*?)"
                      r"(?=<end_function_call>|<start_function_response>|<end_of_turn>|<eos>|<start_function_call>|$)",
                      re.S)


class ParseError(ValueError):
    pass


class _Reader:
    """Recursive-descent reader for FunctionGemma's argument syntax:
    {key:<escape>text<escape>,n:5,flag:true,list:[...],obj:{...}}"""

    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def peek(self, tok: str) -> bool:
        self.ws()
        return self.s.startswith(tok, self.i)

    def expect(self, tok: str) -> None:
        if not self.peek(tok):
            raise ParseError(f"expected {tok!r} at {self.i}")
        self.i += len(tok)

    def value(self) -> Any:
        self.ws()
        if self.peek(ESC):
            self.i += len(ESC)
            end = self.s.find(ESC, self.i)
            if end < 0:
                raise ParseError("unterminated string")
            out, self.i = self.s[self.i:end], end + len(ESC)
            return out
        if self.peek("{"):
            return self.obj()
        if self.peek("["):
            self.i += 1
            items = []
            while not self.peek("]"):
                items.append(self.value())
                if self.peek(","):
                    self.i += 1
            self.expect("]")
            return items
        m = re.match(r"[^,}\]]+", self.s[self.i:])
        if not m:
            raise ParseError(f"empty value at {self.i}")
        self.i += m.end()
        tok = m.group(0).strip()
        low = tok.lower()
        if low in ("true", "false"):
            return low == "true"
        if low in ("null", "none"):
            return None
        try:
            return int(tok)
        except ValueError:
            pass
        try:
            return float(tok)
        except ValueError:
            return tok

    def obj(self) -> dict:
        self.expect("{")
        out: dict[str, Any] = {}
        while not self.peek("}"):
            m = re.match(r"\s*([A-Za-z_][\w\-]*)\s*:", self.s[self.i:])
            if not m:
                raise ParseError(f"expected key at {self.i}")
            self.i += m.end()
            out[m.group(1)] = self.value()
            if self.peek(","):
                self.i += 1
            elif not self.peek("}"):
                raise ParseError(f"expected ',' or '}}' at {self.i}")
        self.expect("}")
        return out


def parse_calls(text: str) -> list[tuple[str, dict]]:
    """All function calls in a FunctionGemma output (decoded WITH special tokens)."""
    calls = []
    for m in _CALL_RE.finditer(text or ""):
        r = _Reader(m.group(2))
        args = r.obj()
        calls.append((m.group(1), args))
    return calls


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def _coerce(v: Any, spec: dict) -> Any:
    typ = spec.get("type", "string")
    if typ == "string":
        if isinstance(v, (dict, list)) or v is None:
            raise ValueError("not a string")
        return str(v).strip()
    if typ == "integer":
        f = float(v)
        if f != int(f):
            raise ValueError("not an integer")
        return int(f)
    if typ == "number":
        return float(v)
    if typ == "boolean":
        if isinstance(v, bool):
            return v
        if str(v).lower() in ("true", "false"):
            return str(v).lower() == "true"
        raise ValueError("not a boolean")
    return v


def validate_schema(tool: Tool, args: dict) -> tuple[dict | None, str]:
    clean: dict[str, Any] = {}
    for k, v in (args or {}).items():
        spec = tool.params.get(k)
        if spec is None:
            return None, f"unknown_arg:{k}"
        try:
            clean[k] = _coerce(v, spec)
        except (TypeError, ValueError):
            return None, f"bad_type:{k}"
        if "enum" in spec and clean[k] not in spec["enum"]:
            return None, f"bad_enum:{k}"
    for r in tool.required:
        if clean.get(r) in (None, ""):
            return None, f"missing:{r}"
    return clean, ""


def grounded(value: str, text: str, ratio: float = 0.6) -> bool:
    """Most words of a model-written argument must appear in what the user said (no invented content)."""
    words = [w for w in re.findall(r"\w+", (value or "").lower()) if len(w) > 2]
    if not words:
        return True
    hay = text.lower()
    return sum(1 for w in words if w in hay) / len(words) >= ratio


def _city_grounded(location: str, text: str) -> bool:
    from .tools.builtin import _CITY_ALIASES

    if grounded(location, text, ratio=1.0):
        return True
    loc = location.lower().split(",")[0].strip()
    return any(alias in text.lower() for alias, official in _CITY_ALIASES.items() if official.lower() == loc)


async def validate_semantics(tool: str, args: dict, text: str, now: datetime | None = None) -> tuple[bool, str, dict]:
    """Meaning checks that a JSON schema can't express. Returns (ok, reason, extra)."""
    from .tools.builtin import _geocode, _parse_due, store

    tz = ZoneInfo(settings.timezone)
    now = now or datetime.now(tz)
    extra: dict[str, Any] = {}
    if tool == "add_note":
        if not grounded(args.get("text", ""), text):
            return False, "note_not_in_text", extra
    elif tool == "add_reminder":
        if not args.get("text") or not grounded(args["text"], text, ratio=0.5):
            return False, "reminder_text_not_in_text", extra
        mins, at = args.get("minutes_from_now"), (args.get("remind_at") or "").strip()
        if mins not in (None, "") and at:
            return False, "ambiguous_time", extra
        if mins not in (None, ""):
            if not 0 < float(mins) <= 366 * 24 * 60:
                return False, "bad_minutes", extra
            due = now + timedelta(minutes=float(mins))
        else:
            if not at:
                return False, "missing_time", extra
            try:
                due = _parse_due(at, None)
            except (TypeError, ValueError):
                return False, "unparseable_time", extra
            if due.tzinfo is None:
                due = due.replace(tzinfo=tz)
        if due <= now + timedelta(seconds=20):
            return False, "time_not_in_future", extra
        if due - now > timedelta(days=366):
            return False, "time_too_far", extra
        extra["due"] = due
    elif tool == "cancel_reminder":
        ids = {r["id"] for r in await asyncio.to_thread(store.list_reminders)}
        if args.get("reminder_id") not in ids:
            return False, "unknown_reminder_id", extra
    elif tool == "list_notes":
        if "limit" in args and not 1 <= args["limit"] <= 50:
            return False, "bad_limit", extra
        if args.get("query") and not grounded(args["query"], text):
            return False, "query_not_in_text", extra
    elif tool == "get_current_datetime":
        if args.get("timezone"):
            try:
                ZoneInfo(args["timezone"])
            except Exception:  # noqa: BLE001
                return False, "bad_timezone", extra
    elif tool == "get_weather":
        if "days" in args and not 1 <= args["days"] <= 7:
            return False, "bad_days", extra
        loc = (args.get("location") or "").strip()
        if loc:
            if not _city_grounded(loc, text):
                return False, "location_not_in_text", extra
            import httpx

            from .tools.builtin import HTTP_TIMEOUT, UA
            try:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=UA) as client:
                    place = await _geocode(client, loc)
            except Exception:  # noqa: BLE001
                return False, "geocode_error", extra
            if place is None:
                return False, "city_not_found", extra
            extra["place"] = place
    elif tool == "get_cricket_scores":
        if args.get("query") and not grounded(args["query"], text, ratio=0.5):
            return False, "query_not_in_text", extra
    elif tool in ACTION_CHECKS:
        why = ACTION_CHECKS[tool](args, text.lower())
        if why:
            return False, why, extra
    return True, "", extra


# -- app / PC actions: the argument must match what was said -------------------
_THEME = {"dark": r"\bdark\b|\bnight\b|\bblack\b|डार्क", "light": r"\blight\b|\bwhite\b|लाइट",
          "system": r"\bsystem\b|\bauto(matic)?\b|सिस्टम"}
_PANEL = {"notes": r"\bnotes?\b|\breminders?\b|नोट|रिमाइंडर", "documents": r"\bdocuments?\b|\bdocs\b|दस्तावेज",
          "settings": r"\bsettings?\b|सेटिंग", "latency": r"\blatency\b|\btimings?\b",
          "chats": r"\bchats?\b|\bconversations?\b|\bhistory\b|\bsidebar\b|चैट",
          "close": r"\bclose\b|\bband\b|\bhide\b|बंद"}
_APP = {"notepad": r"\bnotepad\b|नोटपैड", "calculator": r"\bcalculator\b|\bcalc\b|कैलकुलेटर",
        "paint": r"\bpaint\b|पेंट", "file_explorer": r"\b(file )?explorer\b|\bmy computer\b|\bthis pc\b|\bfolders?\b",
        "windows_settings": r"\b(windows|pc|computer|laptop|system) settings?\b|विंडोज़? सेटिंग"}
_PC_SETTINGS = _APP["windows_settings"]
_UNMUTE = r"\bunmute\b|\bchalu\b|चालू|\bwapas\b|\bturn on (the )?(voice|sound)\b|\b(voice|sound|awaa?z) on\b"
_MUTE = r"\bmute\b|\bband\b|बंद|\bsilent\b|\bchup\b|\bturn off (the )?(voice|sound)\b|\bstop speaking\b"
_CLOSE = r"\bclose\b|\bband\b|\bexit\b|\bhide\b|बंद"
_HI_SITES = {"यूट्यूब": "youtube", "जीमेल": "gmail", "गूगल": "google", "विकिपीडिया": "wikipedia", "व्हाट्सऐप": "whatsapp",
             "व्हाट्सएप": "whatsapp", "इंस्टाग्राम": "instagram", "फेसबुक": "facebook", "अमेज़न": "amazon",
             "अमेजन": "amazon", "फ्लिपकार्ट": "flipkart", "नेटफ्लिक्स": "netflix", "स्पॉटिफाई": "spotify"}


def _one_of(table: dict[str, str], value: str, text: str) -> str:
    """'' if `value` is the only option of `table` mentioned in the text, else a reason."""
    said = [k for k, pat in table.items() if re.search(pat, text)]
    if value not in said:
        return "not_in_text"
    return "" if len(said) == 1 else "ambiguous"


def _check_theme(args, text):
    if not re.search(r"\bmode\b|\btheme\b|मोड|थीम", text):
        return "theme_word_missing"
    why = _one_of(_THEME, args.get("mode", ""), text)
    return f"theme_{why}" if why else ""


def _check_panel(args, text):
    panel = args.get("panel", "")
    if panel == "settings" and re.search(_PC_SETTINGS, text):
        return "panel_is_pc_settings"
    if panel == "close":
        return "" if re.search(_PANEL["close"], text) and re.search(r"\bpanel\b|\bdrawer\b|पैनल", text) else \
            "panel_close_not_in_text"
    said = [k for k, pat in _PANEL.items() if k != "close" and re.search(pat, text)]
    return "" if said == [panel] else "panel_not_in_text"


def _check_new_chat(args, text):
    ok = re.search(r"\bnew (chat|conversation)\b|\bfresh chat\b|\bnay[ai] (chat|baat)\b|नई चैट|नया चैट|नई बातचीत", text)
    return "" if ok else "new_chat_not_in_text"


def _check_mute(args, text):
    want = False if re.search(_UNMUTE, text) else True if re.search(_MUTE, text) else None
    if want is None:
        return "mute_not_in_text"
    return "" if bool(args.get("muted")) == want else "mute_mismatch"


def _check_voice_mode(args, text):
    if not re.search(r"\bvoice mode\b|वॉइस मोड|\bconversation mode\b", text):
        return "voice_mode_not_in_text"
    return "" if bool(args.get("open")) != bool(re.search(_CLOSE, text)) else "voice_mode_mismatch"


def _check_website(args, text):
    from .tools.actions import resolve_site

    site = (args.get("site") or "").strip().lower()
    if not site or resolve_site(site) is None:
        return "unknown_site"
    for hi, en in _HI_SITES.items():
        text = text.replace(hi, en)
    key = re.sub(r"^(https?://)?(www\.)?", "", site).split("/")[0]
    bare = re.sub(r"\.(com|in|org|net|co\.in)$", "", key)
    return "" if key in text or grounded(bare, text, ratio=1.0) else "site_not_in_text"


def _check_app(args, text):
    why = _one_of(_APP, args.get("app", ""), text)
    return f"app_{why}" if why else ""


def _check_notepad(args, text):
    if not re.search(_APP["notepad"], text):
        return "notepad_not_in_text"
    return "" if grounded(args.get("text", ""), text) else "notepad_text_not_in_text"


ACTION_CHECKS = {"set_theme": _check_theme, "open_panel": _check_panel, "new_chat": _check_new_chat,
                 "set_mute": _check_mute, "voice_mode": _check_voice_mode, "open_website": _check_website,
                 "open_app": _check_app, "write_in_notepad": _check_notepad}


# ---------------------------------------------------------------------------
# model backends
# ---------------------------------------------------------------------------
class _OnnxBackend:
    """Greedy decoding with an explicit KV cache (onnx-community export: input_ids, attention_mask,
    position_ids, past_key_values.N.key/value -> logits, present.N.key/value)."""

    name = "onnx"

    def load(self):
        import onnxruntime as ort
        from huggingface_hub import snapshot_download
        from transformers import AutoTokenizer

        f = settings.router_onnx_file
        path = snapshot_download(settings.router_onnx_model, allow_patterns=[
            f"onnx/{f}", f"onnx/{f}_data", "tokenizer*", "chat_template.jinja", "config.json", "generation_config.json"])
        self.tokenizer = AutoTokenizer.from_pretrained(path)
        so = ort.SessionOptions()
        so.intra_op_num_threads = settings.cpu_threads
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(f"{path}/onnx/{f}", so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name: i for i in self.sess.get_inputs()}
        self.outputs = [o.name for o in self.sess.get_outputs()]
        self.past_names = [n for n in self.inputs if n.startswith("past_key_values.")]
        first = self.inputs[self.past_names[0]]
        self.kv_shape = (1, first.shape[1], 0, first.shape[3])
        self.kv_dtype = np.float16 if "float16" in first.type else np.float32

    def _run(self, ids: list[int], start: int, past: dict) -> tuple[np.ndarray, dict]:
        n = len(ids)
        feed = {"input_ids": np.array([ids], dtype=np.int64),
                "attention_mask": np.ones((1, start + n), np.int64),
                "position_ids": np.arange(start, start + n, dtype=np.int64)[None], **past}
        res = self.sess.run(None, {k: v for k, v in feed.items() if k in self.inputs})
        new_past = {name.replace("present.", "past_key_values."): val for name, val in zip(self.outputs[1:], res[1:])}
        return res[0][0, -1], new_past

    def prime(self, prefix: list[int]) -> None:
        """Pre-compute the KV cache of the fixed prompt part (instructions + tool declarations)."""
        empty = {n: np.zeros(self.kv_shape, self.kv_dtype) for n in self.past_names}
        _, self.prefix_past = self._run(prefix, 0, empty)
        self.prefix = list(prefix)

    def generate(self, ids: list[int], max_new: int, stop: set[int], must_start: list[int] | None = None) -> list[int]:
        p = getattr(self, "prefix", None)
        if p and ids[:len(p)] == p and len(ids) > len(p):
            start, past, todo = len(p), self.prefix_past, ids[len(p):]
        else:
            start, past, todo = 0, {n: np.zeros(self.kv_shape, self.kv_dtype) for n in self.past_names}, ids
        out: list[int] = []
        for _ in range(max_new):
            logits, past = self._run(todo, start, past)
            start += len(todo)
            nxt = int(logits.argmax())
            if nxt in stop or (must_start and len(out) < len(must_start) and nxt != must_start[len(out)]):
                break  # a stop token, or the answer isn't a function call at all
            out.append(nxt)
            todo = [nxt]
        return out


class _TransformersBackend:
    name = "transformers"

    def load(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(settings.router_model)
        self.model = AutoModelForCausalLM.from_pretrained(settings.router_model, dtype=torch.float32)
        self.model.eval()

    def prime(self, prefix: list[int]) -> None:
        from transformers import DynamicCache

        cache = DynamicCache()
        with self.torch.inference_mode():
            self.model(self.torch.tensor([prefix]), past_key_values=cache, use_cache=True)
        self.prefix, self.prefix_cache = list(prefix), cache

    def generate(self, ids: list[int], max_new: int, stop: set[int], must_start: list[int] | None = None) -> list[int]:
        import copy

        t = self.torch.tensor([ids])
        kw = {}
        p = getattr(self, "prefix", None)
        if p and ids[:len(p)] == p and len(ids) > len(p):
            kw["past_key_values"] = copy.deepcopy(self.prefix_cache)  # reuse the cached instructions + tools
        with self.torch.inference_mode():
            out = self.model.generate(t, attention_mask=self.torch.ones_like(t), max_new_tokens=max_new,
                                      do_sample=False, eos_token_id=sorted(stop),
                                      pad_token_id=self.tokenizer.pad_token_id or 0, **kw)
        toks = out[0][len(ids):].tolist()
        if must_start and toks[:len(must_start)] != must_start:
            return []
        while toks and toks[-1] in stop:
            toks.pop()
        return toks


# ---------------------------------------------------------------------------
# the router
# ---------------------------------------------------------------------------
class Router:
    def __init__(self) -> None:
        self.backend = None
        self.status = "off"
        self.error = ""
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return settings.router_enabled

    @property
    def ready(self) -> bool:
        return self.status == "ready"

    def tools(self) -> list[Tool]:
        return [registry.tools[n] for n in settings.router_tools if n in registry.tools]

    def declarations(self) -> list[dict]:
        """JSON-schema tool list for the chat template (only the whitelisted simple actions)."""
        decls = []
        for t in self.tools():
            props = {}
            for pname, spec in t.params.items():
                p = {"type": spec.get("type", "string"), "description": spec.get("description", "")}
                if "enum" in spec:
                    p["enum"] = spec["enum"]
                props[pname] = p
            desc = t.description
            decls.append({"type": "function", "function": {
                "name": t.name, "description": desc,
                "parameters": {"type": "object", "properties": props, "required": list(t.required)}}})
        return decls

    def prompt(self, text: str) -> str:
        # the current local time follows the user's words so relative times ("in 10 minutes", "kal subah") can be
        # resolved; the fine-tuning data (finetune/functiongemma) uses the same format
        now = datetime.now(ZoneInfo(settings.timezone)).strftime("%A %Y-%m-%d %H:%M")
        messages = [{"role": "developer", "content": DEV_PROMPT}, {"role": "user", "content": f"{text}\n(Now: {now})"}]
        return self.backend.tokenizer.apply_chat_template(messages, tools=self.declarations(),
                                                          add_generation_prompt=True, tokenize=False)

    def _prime(self) -> None:
        """Cache everything before the user's words: it's identical for every request."""
        marker = "SAATHIUSERTEXT"
        full = self.prompt(marker)
        prefix_text = full[:full.index(marker)]
        self.backend.prime(self.backend.tokenizer(prefix_text, add_special_tokens=False)["input_ids"])

    def load(self) -> None:
        if not self.enabled:
            return
        t0 = time.time()
        self.status = "loading"
        try:
            backend = _OnnxBackend() if settings.router_backend == "onnx" else _TransformersBackend()
            backend.load()
            self.backend = backend
            tok = backend.tokenizer
            self.stop_ids = {tok.convert_tokens_to_ids(t) for t in STOP_TOKENS} - {None, tok.unk_token_id}
            self.call_prefix = tok("<start_function_call>call", add_special_tokens=False)["input_ids"]
            self._prime()
            self.generate_text("What time is it?")  # warm-up
            self.status = "ready"
            log.info("router ready (%s) in %.1fs", backend.name, time.time() - t0)
        except Exception as e:  # noqa: BLE001
            self.status, self.error = "error", f"{type(e).__name__}: {e}"
            log.exception("router failed to load; every turn will use Gemini")
            raise

    def generate_text(self, text: str) -> tuple[str, int]:
        """Raw model output (special tokens kept) and its latency in ms."""
        with self._lock:
            t0 = time.perf_counter()
            ids = self.backend.tokenizer(self.prompt(text), add_special_tokens=False)["input_ids"]
            out = self.backend.generate(ids, settings.router_max_new_tokens, self.stop_ids, must_start=self.call_prefix)
            raw = self.backend.tokenizer.decode(out, skip_special_tokens=False)
            return raw, int((time.perf_counter() - t0) * 1000)

    def decide(self, text: str, use_precheck: bool = True) -> Decision:
        """Pre-check + model + parse + schema (sync, CPU). Meaning checks happen in route()."""
        if use_precheck:
            why = precheck(text)
            if why:
                return Decision(False, why)
        raw, ms = self.generate_text(text)
        try:
            calls = parse_calls(raw)
        except ParseError as e:
            return Decision(False, f"parse_error:{e}", raw=raw, latency_ms=ms)
        if not calls:
            return Decision(False, "no_call", raw=raw, latency_ms=ms)
        if len(calls) > 1:
            return Decision(False, "multiple_calls", raw=raw, latency_ms=ms)
        name, args = calls[0]
        if name not in settings.router_tools or name not in registry.tools:
            return Decision(False, f"not_whitelisted:{name}", name, args, raw, ms)
        group = TOOL_GROUP.get(name)
        if use_precheck and group and group not in cue_groups(text):
            return Decision(False, f"tool_mismatch:{name}", name, args, raw, ms)
        clean, why = validate_schema(registry.tools[name], args)
        if clean is None:
            return Decision(False, f"schema:{why}", name, args, raw, ms)
        return Decision(True, "routed", name, clean, raw, ms)

    async def route(self, text: str) -> Decision:
        if not self.ready:
            return Decision(False, f"router_{self.status}")
        why = precheck(text)
        if why:
            return Decision(False, why)
        try:
            d = await asyncio.to_thread(self.decide, text)
        except Exception as e:  # noqa: BLE001
            log.exception("router failed")
            return Decision(False, f"router_error:{type(e).__name__}")
        if d.routed:
            ok, why, extra = await validate_semantics(d.tool, d.args, text)
            if not ok:
                d.routed, d.reason = False, f"check:{why}"
            d.extra = extra
        return d

    async def execute(self, d: Decision, lang: str) -> tuple[Any, str, str] | None:
        """Run the tool and render the reply. None = hand the turn to Gemini (read-only tools only)."""
        from .router_replies import failure, render

        result = await registry.call(d.tool, d.args)
        failed = isinstance(result, dict) and "error" in result
        rendered = None if failed else render(d.tool, d.args, result, lang, d.extra)
        if rendered is None:
            if d.tool in READ_ONLY:
                return None
            rendered = failure(lang)  # never re-run a tool that changed something
        return result, rendered[0], rendered[1]

    def describe(self) -> dict:
        return {"enabled": self.enabled, "status": self.status, "error": self.error,
                "backend": settings.router_backend, "tools": settings.router_tools}


def log_line(d: Decision) -> str:
    return json.dumps({"routed": d.routed, "reason": d.reason, "tool": d.tool, "args": d.args,
                       "router_ms": d.latency_ms}, ensure_ascii=False, default=str)


router = Router()
