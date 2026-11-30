"""FunctionGemma engine: transcript -> pre-check -> model -> parse -> validate -> Decision.

    transcript ─► pre-check ─► FunctionGemma ─► parse ─► schema + "did they say it?" checks ─► Decision
          └─────────── no / fail at any step / escalate_to_cloud_model ───────────────────────► Gemini

Prompt (official format, gemma.ai/models/functiongemma/formatting): a `developer` turn with
"You are a model that can do function calling with the following functions" plus the action declarations,
rendered by the model's OWN chat template (tokenizer.apply_chat_template(..., tools=...)).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from backend.actions import registry as reg
from backend.actions.model_client import ModelClient, make_client
from backend.actions.parser import parse
from backend.actions.validator import check_meaning, cue_matches, validate_schema
from backend.core.config import settings

log = logging.getLogger("actions")

DEV_PROMPT = "You are a model that can do function calling with the following functions"
ESCALATE = "escalate_to_cloud_model"
# Requests that need Gemini's reasoning, web search or the user's documents never reach the model.
SKIP = {
    "documents": r"\b(documents?|pdfs?|resume|cv)\b|दस्तावेज़|दस्तावेज|डॉक्यूमेंट",
    "web": r"\b(news|khabar|khabren|latest news|wikipedia|look up|google for|on the web|online|internet)\b|"
           r"ख़बर|खबर|समाचार",
    "reasoning": r"\b(why|explain|compare|should i|how to|how do|recommend|suggest|kyun|kyon|kyu|samjhao)\b|"
                 r"क्यों|समझाओ",
    "multi_step": r"\b(and then|then|after that|also|aur phir|phir|uske baad|saath hi)\b|और फिर|फिर|उसके बाद",
}


@dataclass
class Decision:
    routed: bool
    reason: str                                   # "routed", or why the turn goes elsewhere
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""                                 # model output (for logs / eval)
    latency_ms: int = 0                           # model time only
    extra: dict[str, Any] = field(default_factory=dict)  # e.g. resolved reminder time, geocoded place
    clarify: str | None = None                    # the missing argument to ask the user for


def offered() -> list[reg.Action]:
    """The actions FunctionGemma is offered on this server (config allow/block lists, platform, desktop gate)."""
    from backend.tools.app_control import desktop_enabled

    names = settings.actions_allow or list(reg.ACTIONS)
    if ESCALATE not in names:
        names = [*names, ESCALATE]
    return [a for a in reg.available(names, reg.WEB, desktop_enabled()) if a.name not in settings.actions_block]


def risk_of(action: reg.Action) -> str:
    if action.name in settings.actions_block:
        return reg.BLOCKED
    return reg.CONFIRM if action.name in settings.actions_confirm else action.risk


def precheck(text: str, actions: list[reg.Action] | None = None) -> str | None:
    """A fallback reason, or None if the model may try this text."""
    t = (text or "").strip()
    if not t:
        return "empty"
    if len(t.split()) > settings.actions_max_words:
        return "too_long"
    low = t.lower()
    for reason, pat in SKIP.items():
        if re.search(pat, low):
            return reason
    matched = [a for a in (actions or offered()) if a.cue and re.search(a.cue, low)]
    if not matched:
        return "no_action_words"
    # time words are usually arguments ("remind me at 6"); ui/agent words are verbs on another target
    if len({a.family for a in matched} - {"time", "ui", "agent"}) > 1:
        return "multi_step"
    return None


class ActionEngine:
    def __init__(self) -> None:
        self.client: ModelClient | None = None
        self.status = "off"
        self.error = ""
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return settings.enable_function_actions

    @property
    def ready(self) -> bool:
        return self.status == "ready"

    def declarations(self) -> list[dict]:
        return [a.declaration() for a in offered()]

    def prompt(self, text: str) -> str:
        # the local time follows the user's words so relative times ("in 10 minutes", "kal subah") can be
        # resolved; the training data (scripts/finetune/generate_dataset.py) uses the same format
        now = datetime.now(ZoneInfo(settings.timezone)).strftime("%A %Y-%m-%d %H:%M")
        messages = [{"role": "developer", "content": DEV_PROMPT}, {"role": "user", "content": f"{text}\n(Now: {now})"}]
        return self.client.tokenizer.apply_chat_template(messages, tools=self.declarations(),
                                                         add_generation_prompt=True, tokenize=False)

    def load(self) -> None:
        if not self.enabled:
            return
        t0 = time.time()
        self.status = "loading"
        try:
            client = make_client()
            client.load()
            self.client = client
            marker = "SAATHIUSERTEXT"           # cache everything before the user's words
            full = self.prompt(marker)
            client.prime(full[:full.index(marker)])
            self.generate_text("What time is it?")  # warm-up
            self.status = "ready"
            log.info("actions ready (%s, %d actions) in %.1fs", client.name, len(offered()), time.time() - t0)
        except Exception as e:  # noqa: BLE001
            self.status, self.error = "error", f"{type(e).__name__}: {e}"
            log.exception("FunctionGemma failed to load; every turn will use Gemini")
            raise

    def generate_text(self, text: str) -> tuple[str, int]:
        """Raw model output (special tokens kept) and its latency in ms."""
        with self._lock:
            t0 = time.perf_counter()
            raw = self.client.complete(self.prompt(text), settings.actions_max_new_tokens)
            return raw, int((time.perf_counter() - t0) * 1000)

    def decide(self, text: str, use_precheck: bool = True) -> Decision:
        """Pre-check + model + parse + schema (sync, CPU). Meaning checks happen in route()."""
        if use_precheck and (why := precheck(text)):
            return Decision(False, why)
        raw, ms = self.generate_text(text)
        res = parse(raw)
        if not res.ok:
            return Decision(False, f"parse_error:{res.error}", raw=raw, latency_ms=ms)
        if not res.calls:
            return Decision(False, "no_call", raw=raw, latency_ms=ms)
        if len(res.calls) > 1:
            return Decision(False, "multiple_calls", raw=raw, latency_ms=ms)
        name, args = res.calls[0].name, res.calls[0].args
        if name == ESCALATE:
            return Decision(False, "escalate", name, args, raw, ms)
        action = reg.get(name)
        if action is None or action not in offered():
            return Decision(False, f"not_offered:{name}", name, args, raw, ms)
        if use_precheck and not cue_matches(action, text):
            return Decision(False, f"tool_mismatch:{name}", name, args, raw, ms)
        clean, why = validate_schema(action, args)
        if clean is None:
            d = Decision(False, f"schema:{why}", name, args, raw, ms)
            if why.startswith("missing:"):
                d.clarify = why.split(":", 1)[1]
                d.args = {k: v for k, v in args.items() if k in action.params and v not in (None, "")}
            return d
        return Decision(True, "routed", name, clean, raw, ms)

    async def route(self, text: str) -> Decision:
        if not self.ready:
            return Decision(False, f"actions_{self.status}")
        if why := precheck(text):
            return Decision(False, why)
        try:
            d = await asyncio.to_thread(self.decide, text)
        except Exception as e:  # noqa: BLE001
            log.exception("FunctionGemma failed")
            return Decision(False, f"model_error:{type(e).__name__}")
        if d.routed:
            ok, why, extra = await check_meaning(reg.get(d.tool), d.args, text)
            if not ok:
                d.routed, d.reason = False, f"check:{why}"
            d.extra = extra
        return d

    def describe(self) -> dict:
        return {"enabled": self.enabled, "status": self.status, "error": self.error,
                "backend": settings.actions_backend, "actions": len(offered())}


def log_line(d: Decision, text: str = "", pii: bool | None = None) -> str:
    """One JSON log line per decision. Typed values and transcripts are hidden unless ACTIONS_LOG_PII=1."""
    pii = settings.actions_log_pii if pii is None else pii
    action = reg.get(d.tool) if d.tool else None

    def hide(k, v):
        free = action and action.params.get(k, {}).get("grounded") and isinstance(v, str)
        return v if pii or not free else f"<{len(v)} chars>"
    out = {"routed": d.routed, "reason": d.reason, "tool": d.tool,
           "args": {k: hide(k, v) for k, v in d.args.items()}, "model_ms": d.latency_ms}
    if text:
        out["transcript"] = text if pii else f"<{len(text.split())} words>"
    return json.dumps(out, ensure_ascii=False, default=str)


engine = ActionEngine()
