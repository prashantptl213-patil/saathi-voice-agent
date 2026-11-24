"""Validator: an action only runs if it exists, its arguments match the schema (types, enums, ranges), URLs are
on the allowlist, it matches what the user actually said, and it isn't being repeated too fast.

validate_schema() -> (clean_args, reason)    reason "" = ok, e.g. "missing:field_name", "bad_enum:state"
check_meaning()   -> (ok, reason, extra)     async: grounding, said-words checks, geocoding for weather
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from backend.actions.registry import Action
from backend.core.config import settings

# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


def _coerce(v: Any, spec: dict) -> Any:
    typ = spec.get("type", "string")
    if typ == "string":
        if isinstance(v, (dict, list)) or v is None:
            raise ValueError("not a string")
        return str(v).strip()
    if typ == "integer":
        f = float(str(v).rstrip("%"))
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


def url_allowed(url: str) -> bool:
    """http(s) only, and the host must be on ACTIONS_URL_ALLOWLIST (a domain also allows its subdomains)."""
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        return False
    return any(host == d or host.endswith("." + d) for d in settings.actions_url_allowlist)


def validate_schema(action: Action, args: dict) -> tuple[dict | None, str]:
    clean: dict[str, Any] = {}
    for k, v in (args or {}).items():
        spec = action.params.get(k)
        if spec is None:
            return None, f"unknown_arg:{k}"
        if v in (None, "") and k not in action.required:
            continue
        try:
            clean[k] = _coerce(v, spec)
        except (TypeError, ValueError):
            return None, f"bad_type:{k}"
        if "enum" in spec and clean[k] not in spec["enum"]:
            return None, f"bad_enum:{k}"
        if "minimum" in spec and clean[k] < spec["minimum"] or "maximum" in spec and clean[k] > spec["maximum"]:
            return None, f"out_of_range:{k}"
        if spec.get("format") == "url":
            from backend.tools.app_control import resolve_site

            hit = resolve_site(clean[k])
            if hit is None:
                return None, f"bad_url:{k}"
            if not url_allowed(hit[1]):
                return None, f"url_not_allowed:{k}"
            clean[k] = hit[1]
    for r in action.required:
        if clean.get(r) in (None, ""):
            return None, f"missing:{r}"
    return clean, ""


# ---------------------------------------------------------------------------
# "did the user actually say this?"
# ---------------------------------------------------------------------------
def grounded(value: str, text: str, ratio: float = 0.6) -> bool:
    """Most words of a model-written argument must appear in what the user said (no invented content)."""
    words = [w for w in re.findall(r"\w+", (value or "").lower()) if len(w) > 2]
    if not words:
        return True
    hay = text.lower()
    return sum(1 for w in words if w in hay) / len(words) >= ratio


def cue_matches(action: Action, text: str) -> bool:
    return not action.cue or bool(re.search(action.cue, text.lower()))


def _one_of(table: dict[str, str], value: Any, text: str) -> str:
    """'' if `value` is the only option of `table` mentioned in the text, else a reason."""
    said = [k for k, pat in table.items() if re.search(pat, text)]
    if value not in said:
        return "not_in_text"
    return "" if len(said) == 1 else "ambiguous"


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINALS = {1: r"\b(first|1st|pehla|pehli|pahla|pahli)\b|पहला|पहली|पहले", 2: r"\b(second|2nd|doosra|dusra|doosri|dusri)\b|दूसरा|दूसरी|दूसरे",
            3: r"\b(third|3rd|teesra|tisra|teesri)\b|तीसरा|तीसरी|तीसरे", 4: r"\b(fourth|4th|chautha|chauthi)\b|चौथा|चौथी",
            5: r"\b(fifth|5th|paanchva|panchva)\b|पाँचवा|पांचवां"}


def number_words(n: int) -> list[str]:
    """Spoken forms of 1..999: 150 -> ['one hundred fifty', 'hundred fifty', 'one fifty', ...]."""
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        t, o = divmod(n, 10)
        return [_TENS[t] + (f" {_ONES[o]}" if o else ""), _TENS[t] + (f"-{_ONES[o]}" if o else "")]
    h, rest = divmod(n, 100)
    head = f"{_ONES[h]} hundred"
    if not rest:
        return [head] + (["hundred"] if h == 1 else [])
    tails = number_words(rest)
    out = [f"{head} {t}" for t in tails] + [f"{head} and {t}" for t in tails] + [f"{_ONES[h]} {t}" for t in tails]
    return out + ([f"hundred {t}" for t in tails] + [f"hundred and {t}" for t in tails] if h == 1 else [])


def said_number(n: int, text: str) -> bool:
    t = text.lower()
    return bool(re.search(rf"(?<!\d){n}(?!\d)", t)) or any(re.search(rf"\b{re.escape(w)}\b", t) for w in number_words(n))


_THEME = {"dark": r"\bdark\b|\bnight\b|\bblack\b|डार्क", "light": r"\blight\b|\bwhite\b|लाइट",
          "system": r"\bsystem\b|\bauto(matic)?\b|सिस्टम"}
_PANEL = {"notes": r"\bnotes?\b|\breminders?\b|नोट|रिमाइंडर", "documents": r"\bdocuments?\b|\bdocs\b|दस्तावेज",
          "settings": r"\bsettings?\b|सेटिंग", "latency": r"\blatency\b|\btimings?\b",
          "chats": r"\bchats?\b|\bconversations?\b|\bhistory\b|\bsidebar\b|चैट",
          "close": r"\bclose\b|\bband\b|\bhide\b|बंद"}
_APP = {"notepad": r"\bnotepad\b|नोटपैड", "calculator": r"\bcalculator\b|\bcalc\b|कैलकुलेटर",
        "paint": r"\bpaint\b|पेंट", "file_explorer": r"\b(file )?explorer\b|\bmy computer\b|\bthis pc\b|\bfolders?\b",
        "windows_settings": r"\b(windows|pc|computer|laptop|system) settings?\b|विंडोज़? सेटिंग"}
_UNMUTE = r"\bunmute\b|\bchalu\b|चालू|\bwapas\b|\bturn on (the )?(voice|sound)\b|\b(voice|sound|awaa?z) on\b"
_MUTE = r"\bmute\b|\bband\b|बंद|\bsilent\b|\bchup\b|\bturn off (the )?(voice|sound)\b|\bstop speaking\b|\bvoice off\b"
_CLOSE = r"\bclose\b|\bband\b|\bexit\b|\bhide\b|बंद"
_UP = r"\bup\b|\bupar\b|\boopar\b|ऊपर|\btop\b"
_DOWN = r"\bdown\b|\bneeche\b|\bniche\b|नीचे|\bbottom\b"
_ON = r"\b(check|tick|enable|turn on|switch on|on|chalu|select)\b|चालू"
_OFF = r"\b(uncheck|untick|disable|turn off|switch off|off|band|deselect)\b|बंद"
_ORDER = {"asc": r"\bascending\b|\basc\b|\blow(est)? to high\b|\boldest\b|\ba to z\b|\bsmallest\b|\bcheapest\b",
          "desc": r"\bdescending\b|\bdesc\b|\bhigh(est)? to low\b|\bnewest\b|\blatest\b|\bz to a\b|\blargest\b|"
                  r"\bbiggest\b|\brecent\b"}
_SIZE = {"small": r"\bsmall(er)?\b|\bchhot[ae]\b|छोट", "large": r"\b(large|larger|big|bigger)\b|\bbad[ae]\b|बड़",
         "medium": r"\bmedium\b|\bnormal\b|\bdefault\b|\bregular\b"}
_LANG = {"english": r"\benglish\b|\bangrezi\b|अंग्रेज़ी|अंग्रेजी|इंग्लिश", "hindi": r"\bhindi\b|\bhinglish\b|हिंदी|हिन्दी",
         "auto": r"\bauto(matic)?\b|\bboth\b|\bdono\b|दोनों"}
_HI_SITES = {"यूट्यूब": "youtube", "जीमेल": "gmail", "गूगल": "google", "विकिपीडिया": "wikipedia", "व्हाट्सऐप": "whatsapp",
             "व्हाट्सएप": "whatsapp", "इंस्टाग्राम": "instagram", "फेसबुक": "facebook", "अमेज़न": "amazon",
             "अमेजन": "amazon", "फ्लिपकार्ट": "flipkart", "नेटफ्लिक्स": "netflix", "स्पॉटिफाई": "spotify"}


def _check_theme(args, text):
    if not re.search(r"\bmode\b|\btheme\b|मोड|थीम", text):
        return "theme_word_missing"
    why = _one_of(_THEME, args.get("mode"), text)
    return f"theme_{why}" if why else ""


def _check_panel(args, text):
    panel = args.get("panel", "")
    if panel == "settings" and re.search(_APP["windows_settings"], text):
        return "panel_is_pc_settings"
    if panel == "close":
        ok = re.search(_PANEL["close"], text) and re.search(r"\bpanel\b|\bdrawer\b|पैनल", text)
        return "" if ok else "panel_close_not_in_text"
    said = [k for k, pat in _PANEL.items() if k != "close" and re.search(pat, text)]
    return "" if said == [panel] else "panel_not_in_text"


def _check_mute(args, text):
    want = False if re.search(_UNMUTE, text) else True if re.search(_MUTE, text) else None
    if want is None:
        return "mute_not_in_text"
    return "" if bool(args.get("muted")) == want else "mute_mismatch"


def _check_voice_mode(args, text):
    return "" if bool(args.get("open")) != bool(re.search(_CLOSE, text)) else "voice_mode_mismatch"


def _check_url(args, text):
    for hi, en in _HI_SITES.items():
        text = text.replace(hi, en)
    host = (urlparse(args.get("url", "")).hostname or "").removeprefix("www.")
    name = host.split(".")[0]
    if host in text or re.search(rf"\b{re.escape(name)}\b", text):
        return ""
    from backend.tools.app_control import SITES  # spoken names that map to a different host (gmail -> mail.google.com)

    said = [k for k, (_, url) in SITES.items() if url == args.get("url") and re.search(rf"\b{re.escape(k)}\b", text)]
    return "" if said else "site_not_in_text"


def _check_app(args, text):
    why = _one_of(_APP, args.get("app"), text)
    return f"app_{why}" if why else ""


def _check_scroll(args, text):
    want = "up" if re.search(_UP, text) else "down" if re.search(_DOWN, text) else None
    if want and args.get("direction") != want:
        return "direction_mismatch"
    amount = args.get("amount")
    if amount == "top" and not re.search(r"\btop\b|\bsabse upar\b|सबसे ऊपर|\bbeginning\b|\bstart\b", text):
        return "amount_not_in_text"
    if amount == "bottom" and not re.search(r"\bbottom\b|\bend\b|\bsabse neeche\b|सबसे नीचे", text):
        return "amount_not_in_text"
    return ""


def _check_toggle(args, text):
    want = "off" if re.search(_OFF, text) else "on" if re.search(_ON, text) else None
    return "" if want == args.get("state") else "state_mismatch"


def _check_sort(args, text):
    order = args.get("order")
    if order:
        said = [k for k, pat in _ORDER.items() if re.search(pat, text)]
        if said and said != [order]:
            return "order_mismatch"
        if not said:
            args.pop("order")  # not said: let the page use its default order
    return ""


def _check_open_result(args, text):
    n = args.get("index")
    if n in ORDINALS and re.search(ORDINALS[n], text):
        return ""
    return "" if said_number(n, text) else "index_not_in_text"


def _check_zoom(args, text):
    return "" if said_number(args.get("level"), text) else "level_not_in_text"


def _check_enum(table, key):
    def check(args, text):
        why = _one_of(table, args.get(key), text)
        return f"{key}_{why}" if why else ""
    return check


def _check_notepad(args, text):
    return "" if grounded(args.get("text", ""), text) else "notepad_text_not_in_text"


UI_CHECKS = {"set_theme": _check_theme, "open_panel": _check_panel, "set_mute": _check_mute,
             "voice_mode": _check_voice_mode, "open_url": _check_url, "open_app": _check_app,
             "write_in_notepad": _check_notepad, "scroll": _check_scroll, "toggle_checkbox": _check_toggle,
             "sort_results": _check_sort, "open_result": _check_open_result, "zoom": _check_zoom,
             "set_font_size": _check_enum(_SIZE, "size"), "set_language": _check_enum(_LANG, "language")}


def _city_grounded(location: str, text: str) -> bool:
    from backend.tools.builtin import _CITY_ALIASES

    if grounded(location, text, ratio=1.0):
        return True
    loc = location.lower().split(",")[0].strip()
    return any(alias in text.lower() for alias, official in _CITY_ALIASES.items() if official.lower() == loc)


async def _check_server_tool(tool: str, args: dict, text: str, now: datetime) -> tuple[str, dict]:
    """Personal data and live-info tools (notes, reminders, weather...)."""
    from backend import storage
    from backend.tools.builtin import _geocode, _parse_due

    tz = ZoneInfo(settings.timezone)
    extra: dict[str, Any] = {}
    if tool == "add_reminder":
        mins, at = args.get("minutes_from_now"), (args.get("remind_at") or "").strip()
        if mins not in (None, "") and at:
            return "ambiguous_time", extra
        if mins not in (None, ""):
            if not 0 < float(mins) <= 366 * 24 * 60:
                return "bad_minutes", extra
            due = now + timedelta(minutes=float(mins))
        else:
            if not at:
                return "missing_time", extra
            try:
                due = _parse_due(at, None)
            except (TypeError, ValueError):
                return "unparseable_time", extra
            if due.tzinfo is None:
                due = due.replace(tzinfo=tz)
        if due <= now + timedelta(seconds=20):
            return "time_not_in_future", extra
        if due - now > timedelta(days=366):
            return "time_too_far", extra
        extra["due"] = due
    elif tool == "cancel_reminder":
        ids = {r["id"] for r in await asyncio.to_thread(storage.db.list_reminders)}
        if args.get("reminder_id") not in ids:
            return "unknown_reminder_id", extra
    elif tool == "list_notes":
        if "limit" in args and not 1 <= args["limit"] <= 50:
            return "bad_limit", extra
    elif tool == "get_current_datetime":
        if args.get("timezone"):
            try:
                ZoneInfo(args["timezone"])
            except Exception:  # noqa: BLE001
                return "bad_timezone", extra
    elif tool == "get_weather":
        if "days" in args and not 1 <= args["days"] <= 7:
            return "bad_days", extra
        loc = (args.get("location") or "").strip()
        if loc:
            if not _city_grounded(loc, text):
                return "location_not_in_text", extra
            import httpx

            from backend.tools.builtin import HTTP_TIMEOUT, UA
            try:
                async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=UA) as client:
                    place = await _geocode(client, loc)
            except Exception:  # noqa: BLE001
                return "geocode_error", extra
            if place is None:
                return "city_not_found", extra
            extra["place"] = place
    return "", extra


# args that are grounded with a looser ratio, or by a dedicated check instead of word overlap
_RATIO = {("add_reminder", "text"): 0.5, ("get_cricket_scores", "query"): 0.5}
_SKIP_GENERIC = {("get_weather", "location"), ("write_in_notepad", "text")}


async def check_meaning(action: Action, args: dict, text: str, now: datetime | None = None) -> tuple[bool, str, dict]:
    """Meaning checks a JSON schema can't express. Returns (ok, reason, extra)."""
    low = text.lower()
    now = now or datetime.now(ZoneInfo(settings.timezone))
    for k, spec in action.params.items():
        if spec.get("grounded") and args.get(k) and (action.name, k) not in _SKIP_GENERIC:
            if not grounded(str(args[k]), text, _RATIO.get((action.name, k), 0.6)):
                return False, f"{k}_not_in_text", {}
    if action.name in UI_CHECKS:
        why = UI_CHECKS[action.name](args, low)
        if why:
            return False, why, {}
    if action.executor == "server":
        why, extra = await _check_server_tool(action.name, args, text, now)
        return (not why), why, extra
    return True, "", {}


# ---------------------------------------------------------------------------
# rate limit
# ---------------------------------------------------------------------------
class ActionRateLimiter:
    """Blocks the same action+args more than `repeat` times in `window_s`, and more than `per_minute` actions."""

    def __init__(self, repeat: int = 3, window_s: float = 10, per_minute: int = 30) -> None:
        self.repeat, self.window_s, self.per_minute = repeat, window_s, per_minute
        self.events: deque[tuple[float, str]] = deque()

    def hit(self, name: str, args: dict, now: float | None = None) -> str:
        """'' if allowed (and recorded), else the reason."""
        now = time.monotonic() if now is None else now
        while self.events and now - self.events[0][0] > 60:
            self.events.popleft()
        key = f"{name}:{sorted(args.items())}"
        same = sum(1 for t, k in self.events if k == key and now - t <= self.window_s)
        if same >= self.repeat:
            return "repeated_too_fast"
        if len(self.events) >= self.per_minute:
            return "too_many_actions"
        self.events.append((now, key))
        return ""
