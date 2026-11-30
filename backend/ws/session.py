"""One browser tab's voice session: a turn is speech-to-text -> Gemini (or a local shortcut) -> speech."""
from __future__ import annotations

import asyncio
import json
import logging
import threading

import numpy as np
from fastapi import WebSocket

from backend import storage
from backend.actions.engine import engine as actions_engine
from backend.actions.layer import ActionSession, Outcome
from backend.agent import commands, handoff
from backend.agent.brief import build_brief, render_brief
from backend.agent.cards import followups as make_followups
from backend.agent.cards import make_card
from backend.agent.llm import PERSONAS, PROMPT_OPTS, THINKING_LEVELS, Conversation, QuotaExceeded, agent
from backend.core import security
from backend.core.config import settings
from backend.core.protocol import (
    KIND_FILLER,
    KIND_PREVIEW,
    KIND_REPLY,
    TurnTimer,
    pack_audio_frame,
    summarize_tool,
    tool_label,
)
from backend.core.text import SentenceChunker, detect_lang, is_hindi, is_romanized_hindi
from backend.storage.conversations import title_from_text
from backend.voice.stt import ENGINES as STT_ENGINES
from backend.voice.stt import stt
from backend.voice.tts import PREVIEW, to_pcm16, tts
from backend.voice.wake import split_wake

log = logging.getLogger("server")
latency_log = logging.getLogger("latency")
SLOW_TOOLS = {"get_weather", "get_cricket_scores", "web_search", "read_webpage", "search_documents"}

sessions: set["Session"] = set()   # open tabs

MESSAGES = {
    "quota": {"en": "The free Gemini quota is used up for now. Please try again in a minute.",
              "hi": "अभी मुफ़्त Gemini कोटा खत्म हो गया है। एक मिनट बाद फिर कोशिश कीजिए।"},
    "llm": {"en": "Sorry, I could not reach the language model.",
            "hi": "माफ़ कीजिए, मैं अभी भाषा मॉडल तक नहीं पहुँच पा रही हूँ।"},
    "generic": {"en": "Sorry, something went wrong.", "hi": "माफ़ कीजिए, कुछ गड़बड़ हो गई।"},
    "empty": {"en": "Sorry, I couldn't find a good answer to that. Could you ask it another way?",
              "hi": "माफ़ कीजिए, मुझे इसका ठीक जवाब नहीं मिला। क्या आप दूसरे तरीके से पूछ सकते हैं?"},
}


# ---------------------------------------------------------------------------
# model loading (background thread so the UI is reachable immediately)
# ---------------------------------------------------------------------------


class Session:
    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.conv = Conversation()
        self.conversation_id: str | None = None
        self.turn = 0
        self.task: asyncio.Task | None = None
        self._send_lock = asyncio.Lock()
        self.turns = security.RateLimiter(settings.turns_per_minute, 60)
        self.voice_en = settings.voice_en
        self.voice_hi = settings.voice_hi
        self.speed = settings.tts_speed
        self.lang_mode = "auto"        # auto | en | hi
        self.stt_engine: str | None = None
        self.model: str | None = None
        self.thinking: str | None = None
        self.mute = False
        self.persona = "friendly"      # Settings -> Personality (backend/agent/llm.py PERSONAS)
        self.memory_on = True          # Settings -> Memory: use remembered facts in replies
        self.last_lang = "en"
        self.translate: str | None = None   # translate mode: "auto" | "en" | "hi" (target), None = off
        self.next_wake = False              # the next audio frame needs the wake word ("Hey Saathi")
        self.wake_hits = security.RateLimiter(120, 60)   # wake-gated phrases (background chatter) per minute
        self._pending_metrics: dict[int, TurnTimer] = {}
        self.actions = ActionSession(self.send)   # voice actions: confirmations, questions, browser round trips

    # -- transport ------------------------------------------------------
    async def send(self, obj: dict) -> None:
        try:
            async with self._send_lock:
                await self.ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001  (socket closed)
            pass

    async def send_bytes(self, data: bytes) -> None:
        try:
            async with self._send_lock:
                await self.ws.send_bytes(data)
        except Exception:  # noqa: BLE001
            pass

    async def send_audio(self, turn: int, seq: int, out: tuple[np.ndarray, int] | None, kind: int,
                         text: str = "") -> bool:
        if not out:
            return False
        audio, sr = out
        if text:
            await self.send({"type": "speak", "turn": turn, "seq": seq, "kind": kind, "text": text})
        await self.send_bytes(pack_audio_frame(turn, seq, sr, to_pcm16(audio), kind))
        return True

    # -- turn control ---------------------------------------------------
    def cancel(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()

    def start_turn(self, *, audio: np.ndarray | None = None, text: str | None = None,
                   regenerate: bool = False, wake: bool = False) -> None:
        prev = self.task
        self.cancel()
        self.turn += 1
        self.task = asyncio.create_task(self._run_turn(self.turn, audio, text, prev, regenerate, wake))

    def busy(self) -> bool:
        return bool(self.task and not self.task.done())

    def bind(self, cid: str | None) -> dict | None:
        self.cancel()
        self.turn += 1
        conv = storage.chats.get(cid) if cid else None
        self.conversation_id = conv["id"] if conv else None
        self.conv = Conversation.from_messages(storage.chats.last_turns(conv["id"], settings.max_history_turns)) \
            if conv else Conversation()
        return conv

    async def _ensure_conversation(self, first_text: str) -> str:
        if self.conversation_id and storage.chats.get(self.conversation_id):
            return self.conversation_id
        c = storage.chats.create(title_from_text(first_text))
        self.conversation_id = c["id"]
        await self.send({"type": "conversation_created", "conversation": c})
        if settings.auto_title == "llm":
            asyncio.create_task(self._llm_title(c["id"], first_text))
        return c["id"]

    async def _llm_title(self, cid: str, text: str) -> None:
        try:
            title = await agent.make_title(text)
            if title:
                c = storage.chats.update(cid, title=title)
                await self.send({"type": "conversation_updated", "conversation": c})
        except Exception as e:  # noqa: BLE001
            log.info("auto-title failed: %s", e)

    # -- metrics ----------------------------------------------------------
    def _finish_metrics(self, tid: int, tm: TurnTimer) -> None:
        self._pending_metrics[tid] = tm

        async def later():
            await asyncio.sleep(6)
            if self._pending_metrics.pop(tid, None) is not None:
                latency_log.info(tm.line(tid))
        asyncio.create_task(later())

    def client_metrics(self, tid: int, data: dict) -> None:
        tm = self._pending_metrics.pop(tid, None)
        if tm is None:
            return
        keep = {k: data[k] for k in ("e2e_ms", "upload_ms", "vad_silence_ms", "first_audio_played_ms")
                if isinstance(data.get(k), (int, float))}
        latency_log.info(tm.line(tid, keep))

    # -- the turn ---------------------------------------------------------
    async def _speaker(self, tid: int, q: asyncio.Queue, tm: TurnTimer, st: dict) -> None:
        seq = 0
        while True:
            sentence = await q.get()
            if sentence is None:
                return
            if self.mute or tid != self.turn:
                continue
            spoken = sentence
            if st["lang"] == "hi" and is_romanized_hindi(sentence) and st["rewrites"] < 3:
                # model broke the Devanagari rule -> one quick rewrite so the Hindi voice can read it
                st["rewrites"] += 1
                try:
                    spoken = await asyncio.wait_for(agent.to_devanagari(sentence), timeout=4)
                except Exception:  # noqa: BLE001
                    pass
            out = None
            if tts.ready:   # still loading (or failed): don't make the reply wait for it
                out = await asyncio.to_thread(tts.synth, spoken, self.voice_en, self.voice_hi, self.speed,
                                              None, seq == 0)
            tm.mark("first_tts_done")
            if tid != self.turn:
                continue
            if out:
                await self.send_audio(tid, seq, out, KIND_REPLY, sentence)
                tm.mark("first_audio_sent")
                st["audio_sent"] = True
                seq += 1
            else:   # no server voice: the browser reads it with its own voice
                await self.send({"type": "speak_text", "turn": tid, "text": spoken, "lang": st["lang"]})

    async def _filler(self, tid: int, st: dict) -> None:
        if st["filler"] or st["spoke"] or self.mute or not settings.filler_audio or not tts.ready:
            return
        st["filler"] = True
        clip = tts.filler(st["lang"], self.voice_hi if st["lang"] == "hi" else self.voice_en, self.speed)
        if clip is not None and tid == self.turn:
            await self.send_audio(tid, 0xFFFF, (clip, tts.sr), KIND_FILLER)

    async def _wake_stt(self, audio: np.ndarray):
        """Wake-word mode: transcribe a phrase and keep it only if it is addressed to Saathi.
        Returns (STTResult, request text) or None. Long phrases are checked on their first 3 s first (cheap)."""
        def run(a):
            return stt.transcribe(a, self.lang_mode, self.stt_engine, self.last_lang == "hi")

        if len(audio) > 4 * 16000:
            head = await asyncio.to_thread(run, audio[:3 * 16000])
            if split_wake(head.text or head.raw or "") is None:
                return None
        res = await asyncio.to_thread(run, audio)
        rest = split_wake(res.text or res.raw or "")
        if rest is None:
            return None
        return res, rest

    async def _run_turn(self, tid: int, audio: np.ndarray | None, text: str | None,
                        prev: asyncio.Task | None = None, regenerate: bool = False, wake: bool = False) -> None:
        if prev is not None and not prev.done():
            # let the interrupted turn finish rolling back the conversation first
            await asyncio.gather(prev, return_exceptions=True)
        tm = TurnTimer()
        stt_info: dict = {}
        if audio is not None and wake:
            got = await self._wake_stt(audio)
            tm.mark("stt_done")
            if got is None or not got[1]:
                # not for Saathi (dropped, nothing saved), or just "Hey Saathi" (the browser now waits for the request)
                await self.send({"type": "wake" if got else "wake_miss", "turn": tid})
                latency_log.info(tm.line(tid) + (" | wake=name-only" if got else " | wake=miss"))
                return
            res, text = got
            raw = text
            stt_info = res.as_dict()
            tm.info.update(stt=res.engine, lang=res.lang, wake="yes")
            await self.send({"type": "status", "state": "transcribing", "turn": tid})
            lang = self.lang_mode if self.lang_mode in ("en", "hi") else (res.lang or detect_lang(text))
        elif audio is not None:
            await self.send({"type": "status", "state": "transcribing", "turn": tid})
            res = await asyncio.to_thread(stt.transcribe, audio, self.lang_mode, self.stt_engine,
                                          self.last_lang == "hi")
            tm.mark("stt_done")
            stt_info = res.as_dict()
            tm.info.update(stt=res.engine, lang=res.lang)
            if not res.text:
                await self.send({"type": "stt_rejected", "turn": tid, "reason": res.rejected, "raw": res.raw,
                                 "timings": tm.marks})
                await self.send({"type": "status", "state": "idle", "turn": tid, "note": "didn't catch that"})
                latency_log.info(tm.line(tid) + f" | rejected={res.rejected}")
                return
            text, raw, lang = res.text, res.raw, res.lang
        else:
            assert text is not None
            raw = text
            lang = self.lang_mode if self.lang_mode in ("en", "hi") else detect_lang(text)
            tm.info.update(lang=lang, input="text")
        # instant voice controls ("ruko", "repeat that", "louder"): run in the browser, nothing saved, no model
        cmd = None if regenerate or self.actions.gate.pending else commands.match(text)
        if cmd and self.translate and not cmd.quick and cmd.name != "translate":
            cmd = None   # translate mode: "good morning" is something to translate, not the morning brief
        if cmd and cmd.quick:
            label = commands.QUICK_LABEL[cmd.name][1 if lang == "hi" else 0]
            await self.send({"type": "command", "turn": tid, "name": cmd.name, "args": cmd.args, "label": label,
                             "text": raw})
            await self.send({"type": "status", "state": "idle", "turn": tid})
            latency_log.info(tm.line(tid) + f" | command={cmd.name}")
            return
        self.last_lang = lang
        cid = await self._ensure_conversation(text)
        user_msg = None
        if not regenerate:
            user_msg = storage.chats.add_message(cid, "user", text, raw_text=raw, meta={"lang": lang, "stt": stt_info})
        await self.send({"type": "transcript", "turn": tid, "text": raw, "normalized": text, "lang": lang,
                         "stt": stt_info, "message_id": user_msg["id"] if user_msg else None,
                         "conversation_id": cid, "regenerate": regenerate, "timings": dict(tm.marks)})
        await self.send({"type": "status", "state": "thinking", "turn": tid})

        if cmd and cmd.name == "translate":   # translate mode on / off
            out = self._translate_mode(cmd.args.get("target"), lang)
            await self.send({"type": "mode", "turn": tid, "translate": self.translate})
            await self._local_turn(tid, cid, text, lang, out, tm)
            return
        if cmd:   # timer / morning brief: answered here, saved like any reply
            out = await self._command_turn(cmd, lang)
            tm.mark("router_done")
            tm.info.update(route=f"local:{cmd.name}", router="command")
            await self._local_turn(tid, cid, text, lang, out, tm)
            return
        if self.translate:   # translate mode: say it in the other language (not added to Gemini's chat context)
            out = await self._translate_turn(text, lang)
            tm.mark("router_done")
            tm.info.update(route="translate", router="translate")
            await self._local_turn(tid, cid, text, out.args.get("lang", lang), out, tm, remember=False)
            return

        # call / message / maps / UPI / calendar: the browser parses it and draws a card; we only say the reply
        if not regenerate and handoff.maybe(text):
            got = handoff.reply_ok(await self.actions.run_in_browser(tid, "parse_intent", {"text": text, "lang": lang}))
            if got:
                tm.mark("router_done")
                tm.info.update(route=f"device:{got['intent'].get('action')}", router="intents")
                out = Outcome("reply", "device", got["reply"], got["reply"], tool="device", args=got["intent"],
                              result={"status": "ok", "detail": got["intent"].get("action")}, engine="Saathi (on device)")
                await self._local_turn(tid, cid, text, lang, out, tm)
                return

        llm_text = text
        if not regenerate and (actions_engine.enabled or self.actions.gate.pending or self.actions.clarifier.question):
            out = await self.actions.handle(text, lang, tid)
            tm.mark("router_done")
            tm.info.update(route=f"local:{out.tool or out.reason}" if out.kind == "reply" else "gemini",
                           router=out.reason)
            if out.kind == "reply":
                await self._local_turn(tid, cid, text, lang, out, tm)
                return
            llm_text = out.gemini_text or text
            # anything else: the normal Gemini path below, unchanged

        st = {"lang": lang, "rewrites": 0, "filler": False, "spoke": False, "audio_sent": False}
        q: asyncio.Queue = asyncio.Queue()
        speaker = asyncio.create_task(self._speaker(tid, q, tm, st))
        chunker = SentenceChunker(first_min_words=settings.first_chunk_min_words,
                                  first_max_words=settings.first_chunk_max_words)
        reply: list[str] = []
        tools: dict[int, dict] = {}
        model_used = self.model or agent.model
        PROMPT_OPTS.set({"persona": self.persona, "memory": self.memory_on})
        gen = agent.respond(self.conv, llm_text, lang=lang, model=self.model, thinking=self.thinking)

        def save_reply(interrupted: bool = False, error: str | None = None) -> dict | None:
            body = "".join(reply).strip()
            if not body and not tools and not error:
                return None
            meta = {"lang": lang, "model": model_used, "tools": list(tools.values()),
                    "citations": [c for t in tools.values() for c in t.get("citations", [])],
                    "latency": dict(tm.marks), "interrupted": interrupted, "error": error,
                    "followups": [] if interrupted or error else suggestions}
            return storage.chats.add_message(cid, "assistant", body, meta=meta)

        error = None
        suggestions: list[str] = []
        try:
            async for ev in gen:
                if ev["type"] == "text":
                    tm.mark("llm_first_token")
                    reply.append(ev["text"])
                    await self.send({"type": "assistant_delta", "turn": tid, "text": ev["text"]})
                    for s in chunker.push(ev["text"]):
                        tm.mark("first_sentence_ready")
                        st["spoke"] = True
                        await q.put(s)
                elif ev["type"] == "tool":
                    tm.mark("first_tool")
                    tools[ev["call"]] = {"call": ev["call"], "name": ev["name"], "args": ev["args"],
                                         "label": tool_label(ev["name"], ev["args"]), "status": "running"}
                    await self.send({"type": "tool", "turn": tid, **tools[ev["call"]]})
                    if ev["name"] in SLOW_TOOLS:
                        await self._filler(tid, st)
                elif ev["type"] == "tool_result":
                    summ = summarize_tool(ev["name"], tools[ev["call"]]["args"], ev["result"])
                    tools[ev["call"]].update(status="ok" if summ["ok"] else "error", **summ)
                    card = make_card(ev["name"], tools[ev["call"]]["args"], ev["result"])
                    if card:
                        tools[ev["call"]]["card"] = card
                    await self.send({"type": "tool_result", "turn": tid, **tools[ev["call"]]})
                    await self._ui_action(tid, ev["result"])
                elif ev["type"] == "model":
                    model_used = ev["model"]
                    await self.send({"type": "model_fallback", "turn": tid, "model": ev["model"]})
            for s in chunker.flush():
                tm.mark("first_sentence_ready")
                await q.put(s)
            if not "".join(reply).strip():  # model ended without speaking (e.g. tool loop) -> never stay silent
                fallback = MESSAGES["empty"][lang]
                reply.append(fallback)
                await self.send({"type": "assistant_delta", "turn": tid, "text": fallback})
                await q.put(fallback)
            suggestions = make_followups([(t["name"], t["args"]) for t in tools.values() if t.get("status") == "ok"], lang)
            if suggestions:   # shown while Saathi is still speaking
                await self.send({"type": "followups", "turn": tid, "items": suggestions})
        except asyncio.CancelledError:
            speaker.cancel()
            save_reply(interrupted=True)
            raise
        except QuotaExceeded as e:
            log.warning("quota exhausted: %s", str(e)[:200])
            error = "quota"
            await self.send({"type": "error", "turn": tid, "code": "quota", "text": MESSAGES["quota"]["en"]})
            await q.put(MESSAGES["quota"][lang])
        except Exception as e:  # noqa: BLE001
            log.exception("turn failed")
            msg = str(e)
            error = "llm" if ("API" in msg or "key" in msg.lower() or "Gemini" in msg) else "generic"
            await self.send({"type": "error", "turn": tid, "code": error, "text": msg[:400]})
            await q.put(MESSAGES[error][lang])
        finally:
            await gen.aclose()  # runs the agent's rollback immediately, not at GC time
            await q.put(None)
        await speaker
        tm.mark("turn_done")
        tm.info["model"] = model_used
        msg = save_reply(error=error)
        await self.send({"type": "assistant_done", "turn": tid, "message_id": msg["id"] if msg else None,
                         "conversation_id": cid, "timings": tm.marks, "model": model_used,
                         "citations": msg["meta"]["citations"] if msg else []})
        self._finish_metrics(tid, tm)

    async def _command_turn(self, cmd, lang: str) -> Outcome:
        from backend.tools.lists import fmt_duration, timer_result

        if cmd.name == "timer":
            secs, label = cmd.args["seconds"], cmd.args.get("label", "")
            dur = fmt_duration(secs, lang)
            if lang == "hi":
                text = f"{dur} का टाइमर लगा दिया" + (f" ({label})" if label else "") + "।"
            else:
                text = f"Timer set for {dur}" + (f" for {label}" if label else "") + "."
            return Outcome("reply", "command:timer", text, text, tool="set_timer", args={"seconds": secs, "label": label},
                           result=timer_result(secs, label), engine="Saathi (instant)")
        brief = await build_brief()
        display, speech = render_brief(brief, lang)
        return Outcome("reply", "command:brief", display, speech, tool="get_daily_brief", args={}, result=brief,
                       engine="Saathi (instant)")

    def _translate_mode(self, target: str | None, lang: str) -> Outcome:
        self.translate = target if target in ("auto", "en", "hi") else None
        if self.translate is None:
            text = ("अनुवाद मोड बंद। अब मैं पहले की तरह जवाब दूँगी।" if lang == "hi"
                    else "Translate mode is off. Back to normal.")
        else:
            how = {"auto": ("Hindi ⇄ English", "हिंदी ⇄ अंग्रेज़ी"), "en": ("into English", "अंग्रेज़ी में"),
                   "hi": ("into Hindi", "हिंदी में")}[self.translate]
            text = (f"अनुवाद मोड चालू: {how[1]}। बोलिए, मैं अनुवाद करके बोलूँगी। बंद करने के लिए कहिए “अनुवाद बंद करो”।"
                    if lang == "hi" else f"Translate mode on: {how[0]}. Speak and I'll say it in the other language. "
                    "Say “stop translating” to finish.")
        return Outcome("reply", "command:translate", text, text, engine="Saathi (instant)")

    async def _translate_turn(self, text: str, lang: str) -> Outcome:
        names = {"en": "English", "hi": "Hindi"}
        try:
            out = await asyncio.wait_for(agent.translate(text, self.translate or "auto"), timeout=20)
        except Exception as e:  # noqa: BLE001
            log.warning("translate failed: %s", str(e)[:200])
            out = ""
        if not out:
            msg = MESSAGES["llm"][lang]
            return Outcome("reply", "translate:error", msg, msg, engine="Gemini", args={"lang": lang})
        to = "hi" if is_hindi(out) else "en"
        frm = "en" if to == "hi" else ("hi" if lang == "hi" or is_hindi(text) or is_romanized_hindi(text) else "en")
        result = {"source": text, "text": out, "from": names[frm], "to": names[to]}
        return Outcome("reply", "translate", out, out, tool="translate", args={"lang": to}, result=result,
                       engine=f"{settings.gemini_fallback_model or agent.model} (translate)")

    async def _ui_action(self, tid: int, result) -> None:
        """App-control tools (backend/tools/app_control.py) return a ui_action for the browser to apply."""
        if isinstance(result, dict) and isinstance(result.get("ui_action"), dict):
            await self.send({"type": "ui_action", "turn": tid, "id": None, **result["ui_action"]})

    async def _local_turn(self, tid: int, cid: str, text: str, lang: str, out: Outcome, tm: TurnTimer,
                          remember: bool = True) -> None:
        """Speak the action layer's reply (the action already ran, or this is a question / confirmation)."""
        display, speech = out.display, out.speech
        chips = []
        if out.tool:
            tm.mark("first_tool")
            chip = {"call": 0, "name": out.tool, "args": out.args, "label": tool_label(out.tool, out.args),
                    "local": True}
            summ = summarize_tool(out.tool, out.args, out.result)
            chip.update(status="ok" if summ["ok"] else "error", **summ)
            card = make_card(out.tool, out.args, out.result)
            if card:
                chip["card"] = card
            await self.send({"type": "tool_result", "turn": tid, **chip})
            await self._ui_action(tid, out.result)   # e.g. a timer starts in the browser
            chips.append(chip)
        await self.send({"type": "assistant_delta", "turn": tid, "text": display})

        # templates are already in the right script: no Devanagari rewrite (that would call Gemini)
        st = {"lang": lang, "rewrites": 99, "filler": True, "spoke": True, "audio_sent": False}
        q: asyncio.Queue = asyncio.Queue()
        speaker = asyncio.create_task(self._speaker(tid, q, tm, st))
        chunker = SentenceChunker(first_min_words=settings.first_chunk_min_words,
                                  first_max_words=settings.first_chunk_max_words)
        suggestions = make_followups([(c["name"], c["args"]) for c in chips if c["status"] == "ok"], lang)
        if suggestions:
            await self.send({"type": "followups", "turn": tid, "items": suggestions})
        route = "translate" if out.reason.startswith("translate") else "local"   # translations come from Gemini
        meta = {"lang": lang, "model": out.engine, "route": route, "router_ms": out.model_ms,
                "tools": chips, "citations": [], "error": None, "followups": suggestions}

        def save(interrupted: bool) -> dict:
            if remember:
                self.conv.add_exchange(text, display)  # Gemini sees this turn in later context
            return storage.chats.add_message(cid, "assistant", display,
                                          meta={**meta, "latency": dict(tm.marks), "interrupted": interrupted})

        try:
            for s in chunker.push(speech + " ") + chunker.flush():
                tm.mark("first_sentence_ready")
                await q.put(s)
            await q.put(None)
            await speaker
        except asyncio.CancelledError:
            speaker.cancel()
            save(interrupted=True)  # the tool already ran: keep the record even if speech was cut off
            raise
        tm.mark("turn_done")
        tm.info["model"] = "functiongemma"
        msg = save(interrupted=False)
        await self.send({"type": "assistant_done", "turn": tid, "message_id": msg["id"], "conversation_id": cid,
                         "timings": tm.marks, "route": route, "router_ms": out.model_ms, "citations": []})
        self._finish_metrics(tid, tm)

    # -- misc requests ----------------------------------------------------
    async def preview(self, lang: str, voice: str | None, text: str | None = None) -> None:
        lang = "hi" if lang == "hi" else "en"
        phrase = text or PREVIEW[lang].replace("Saathi", settings.assistant_name)
        out = await asyncio.to_thread(tts.synth, phrase, voice if lang == "en" else self.voice_en,
                                      voice if lang == "hi" else self.voice_hi, self.speed, lang)
        await self.send_audio(0, 0, out, KIND_PREVIEW)

    async def replay(self, text: str) -> None:
        out = await asyncio.to_thread(tts.synth, text, self.voice_en, self.voice_hi, self.speed)
        await self.send_audio(0, 0, out, KIND_PREVIEW)

    def apply_settings(self, data: dict) -> dict:
        notes = {}
        self.voice_en = data.get("voice_en") or self.voice_en
        self.voice_hi = data.get("voice_hi") or self.voice_hi
        try:
            self.speed = max(0.6, min(1.6, float(data.get("speed") or self.speed)))
        except (TypeError, ValueError):
            pass
        if data.get("lang_mode") in ("auto", "en", "hi"):
            self.lang_mode = data["lang_mode"]
        if "mute" in data:
            self.mute = bool(data["mute"])
        if data.get("persona") in PERSONAS:
            self.persona = data["persona"]
        if "memory" in data:
            self.memory_on = bool(data["memory"])
        eng = data.get("stt_engine")
        if eng in STT_ENGINES:
            self.stt_engine = None if eng == stt.engine else eng
            if self.stt_engine and not stt.is_loaded(eng):
                stt.load_async(eng)
                notes["stt"] = f"loading {eng} in the background; using {stt.engine} until it is ready"
        if data.get("model"):
            self.model = None if data["model"] == agent.model else str(data["model"])
        if data.get("thinking") in THINKING_LEVELS or data.get("thinking") == "default":
            self.thinking = None if data["thinking"] == "default" else data["thinking"]
        if settings.filler_audio and tts.ready:
            threading.Thread(target=tts.warm_fillers, args=(self.voice_en, self.voice_hi, self.speed),
                             daemon=True).start()
        return notes
