"""Per-session action layer: the part of a turn between the transcript and Gemini.

    transcript ─► waiting confirmation? (yes/no) ─► open question? (answer) ─► engine.route() ─► rate limit
               ─► confirmation gate ─► executor (browser / server / PC / Gemini with page text) ─► reply
          └── no call, failed checks, escalate_to_cloud_model ──► Gemini, unchanged

Browser actions travel over the existing WebSocket:
    server ─► {"type": "ui_action", "turn": 7, "id": "a3", "name": "fill_field", "args": {...}}
    browser ─► {"type": "action_result", "id": "a3", "status": "ok|error|ambiguous|not_found", ...}
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from backend.actions import registry as reg
from backend.actions import replies as R
from backend.actions.engine import Decision, engine, log_line, risk_of
from backend.actions.gate import Clarifier, ConfirmationGate, is_no, is_yes
from backend.actions.validator import ActionRateLimiter, validate_schema
from backend.core.config import settings
from backend.tools import registry as tools

log = logging.getLogger("actions")
READ_ONLY = {"list_notes", "list_reminders", "get_current_datetime", "get_weather", "get_cricket_scores"}
TARGET_SLOT = {"click_element": "label", "fill_field": "field_name", "clear_field": "field_name",
               "select_option": "field_name", "toggle_checkbox": "field_name", "switch_tab": "tab_name",
               "open_page": "page_name", "scroll_to_section": "section_name", "submit_form": "form_name",
               "filter_results": "field", "sort_results": "field"}
_ids = itertools.count(1)


@dataclass
class Outcome:
    """What the action layer decided for a turn."""
    kind: str                         # "reply" = answered here; "gemini" = normal Gemini path
    reason: str = ""
    display: str = ""
    speech: str = ""
    tool: str | None = None           # the action that ran (for the chip), if any
    args: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    model_ms: int = 0
    gemini_text: str | None = None    # replaces the transcript for Gemini (summarize_page)
    engine: str = "FunctionGemma (local)"   # shown as the reply's "model"


class ActionSession:
    def __init__(self, send: Callable[[dict], Awaitable[None]]) -> None:
        self.send = send
        self.gate = ConfirmationGate(settings.actions_confirm_timeout_s)
        self.clarifier = Clarifier()
        self.limiter = ActionRateLimiter()
        self.waiting: dict[str, asyncio.Future] = {}

    # -- transport ---------------------------------------------------------------------------
    def resolve(self, data: dict) -> None:
        """An action_result message from the browser."""
        fut = self.waiting.pop(str(data.get("id")), None)
        if fut and not fut.done():
            fut.set_result(data)

    async def run_in_browser(self, turn: int, name: str, args: dict) -> dict:
        aid = f"a{next(_ids)}"
        fut = asyncio.get_running_loop().create_future()
        self.waiting[aid] = fut
        await self.send({"type": "ui_action", "turn": turn, "id": aid, "name": name, "args": args})
        try:
            return await asyncio.wait_for(fut, settings.actions_result_timeout_s)
        except asyncio.TimeoutError:
            return {"status": "error", "detail": "the page didn't answer"}
        finally:
            self.waiting.pop(aid, None)

    # -- one turn -----------------------------------------------------------------------------
    async def handle(self, text: str, lang: str, turn: int) -> Outcome:
        t0 = time.perf_counter()
        out = await self._decide(text, lang, turn)
        log.info("actions: %s", log_line(Decision(out.kind == "reply" and out.tool is not None, out.reason, out.tool,
                                                  out.args, latency_ms=out.model_ms), text) +
                 f" total_ms={int((time.perf_counter() - t0) * 1000)}")
        return out

    async def _decide(self, text: str, lang: str, turn: int) -> Outcome:
        # 1) a held action is waiting for yes/no
        if self.gate.active():
            if is_yes(text):
                p = self.gate.confirm()
                return await self._execute(reg.get(p.name), p.args, p.extra, lang, turn, "confirmed")
            if is_no(text):
                self.gate.cancel()
                return Outcome("reply", "cancelled", *R.line("cancelled", lang))
            self.gate.cancel()  # anything else is a new request: drop the held action
        # 2) the answer to our last question ("which one?", "what should I type?")
        if self.clarifier.question:
            answered = self.clarifier.answer(text)
            if answered:
                name, args = answered
                action = reg.get(name)
                clean, why = validate_schema(action, args)
                if clean is not None:
                    return await self._gated(action, clean, {}, lang, turn, "answered")
        if not engine.enabled:
            return Outcome("gemini", "off")
        # 3) the model
        d = await engine.route(text)
        if d.clarify and d.tool:
            self.clarifier.ask(d.tool, d.args, d.clarify)
            return Outcome("reply", f"ask:{d.clarify}", *R.ask_slot(d.clarify, lang), model_ms=d.latency_ms)
        if not d.routed:
            return Outcome("gemini", d.reason, model_ms=d.latency_ms)
        action = reg.get(d.tool)
        if action.name in ("confirm_action", "cancel_action"):   # nothing is held (step 1 would have caught it)
            return Outcome("reply", "nothing_pending", *R.line("nothing_pending", lang), model_ms=d.latency_ms)
        out = await self._gated(action, d.args, d.extra, lang, turn, "routed")
        out.model_ms = d.latency_ms
        return out

    async def _gated(self, action: reg.Action, args: dict, extra: dict, lang: str, turn: int, reason: str) -> Outcome:
        risk = risk_of(action)
        if risk == reg.BLOCKED:
            return Outcome("reply", "blocked", *R.line("blocked", lang))
        if why := self.limiter.hit(action.name, args):
            return Outcome("reply", why, *R.line("rate_limited", lang))
        if risk == reg.CONFIRM:
            self.gate.hold(action.name, args, extra)
            return Outcome("reply", "confirm", *R.ask_confirm(action.name, args, lang), tool=None, args=args)
        return await self._execute(action, args, extra, lang, turn, reason)

    async def _execute(self, action: reg.Action, args: dict, extra: dict, lang: str, turn: int,
                       reason: str) -> Outcome:
        name = action.name
        if name == "get_help":
            return Outcome("reply", reason, *R.render(name, args, {}, lang), tool=name, args=args, result={"ok": True})
        if action.executor in (reg.SERVER, reg.PC):
            result = await tools.call(name, args)
            failed = isinstance(result, dict) and "error" in result
            rendered = None if failed else R.render(name, args, result, lang, extra)
            if rendered is None:
                if name in READ_ONLY:
                    return Outcome("gemini", "template_fallback")
                rendered = R.failure(lang)  # never re-run a tool that changed something
            return Outcome("reply", reason, *rendered, tool=name, args=args, result=result)
        # browser (and summarize_page, which needs the page text first)
        if name == "open_url":
            from backend.tools.app_control import SITES

            extra = {**extra, "name": next((n for n, u in SITES.values() if u == args["url"]), args["url"])}
        res = await self.run_in_browser(turn, name, {**args, **({"name": extra["name"]} if "name" in extra else {})})
        status = res.get("status")
        if status == "ambiguous" and res.get("options") and name in TARGET_SLOT:
            self.clarifier.ask(name, args, TARGET_SLOT[name], res["options"])
            return Outcome("reply", "ambiguous", *R.ask_which(res["options"], lang), tool=name, args=args, result=res)
        if status == "not_found":
            what = args.get(TARGET_SLOT.get(name, ""), "") or name.replace("_", " ")
            return Outcome("reply", "not_found", *R.not_found(what, lang), tool=name, args=args, result=res)
        if status != "ok":
            return Outcome("reply", f"browser_{status}", *R.failure(lang), tool=name, args=args, result=res)
        if action.executor == reg.LLM:   # summarize_page: Gemini summarises the text the page sent back
            page = (res.get("text") or "").strip()[:6000]
            return Outcome("gemini", "summarize", gemini_text=f"Summarize this page for me briefly:\n\n{page}")
        rendered = R.render(name, args, {**args, **{k: v for k, v in res.items() if k != "status"}}, lang, extra)
        return Outcome("reply", reason, *(rendered or R.failure(lang)), tool=name, args=args, result=res)
