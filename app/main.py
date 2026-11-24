"""FastAPI server: WebSocket voice pipeline + REST for conversations, documents, notes, reminders.

Pipeline per user turn (streaming, overlapped):
  browser VAD / push-to-talk -> 16 kHz PCM -> STT (Parakeet | Whisper-Hinglish CT2)
  -> Gemini (stream + parallel tools) -> sentence chunker (first chunk 4-8 words)
  -> Supertonic TTS (chunk N+1 is synthesized while chunk N plays)
  -> binary int16 PCM frames {turn, seq, rate} -> browser gapless audio queue
Barge-in: the browser stops playback instantly and sends "interrupt"; the server cancels the
turn, rolls the Gemini context back, and the client drops stale frames by turn id.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, commands, memory, persist, push, pwa, security  # noqa: F401  (memory registers tools)
from .actions.engine import engine as actions_engine
from .actions.layer import ActionSession, Outcome
from .brief import build_brief, render_brief
from .cards import followups as make_followups
from .cards import make_card
from .config import ROOT, settings
from .conversations import ConversationStore, title_from_text
from .llm import PERSONAS, PROMPT_OPTS, THINKING_LEVELS, Conversation, QuotaExceeded, agent, list_models
from .protocol import (
    KIND_FILLER,
    KIND_PREVIEW,
    KIND_REMINDER,
    KIND_REPLY,
    TurnTimer,
    pack_audio_frame,
    summarize_tool,
    tool_label,
)
from .rag import SUPPORTED, rag
from .stt import ENGINES as STT_ENGINES
from .stt import stt
from .text_utils import SentenceChunker, detect_lang, is_hindi, is_romanized_hindi
from .tools import registry
from .tools.builtin import now_local, store
from .tts import PREVIEW, to_pcm16, tts
from .wake import split_wake

logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO), format="%(asctime)s %(levelname)-5s %(name)s: %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("server")
latency_log = logging.getLogger("latency")
STATIC = ROOT / "static"
SLOW_TOOLS = {"get_weather", "get_cricket_scores", "web_search", "read_webpage", "search_documents"}

conv_store = ConversationStore(settings.db_path, settings.timezone)
sessions: set["Session"] = set()
load_state: dict = {"stt": "pending", "tts": "pending", "rag": "pending", "errors": [], "detail": {}}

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
def _load_all() -> None:
    steps = [("stt", stt.load), ("tts", tts.load), ("rag", rag.sync_folder)]
    if actions_engine.enabled:
        steps.append(("actions", actions_engine.load))  # FunctionGemma + warm-up; on failure every turn uses Gemini
    for name, fn in steps:
        load_state[name] = "loading"
        try:
            fn()
            load_state[name] = "ready"
        except Exception as e:  # noqa: BLE001
            log.exception("%s failed to load", name)
            load_state[name] = "error"
            load_state["errors"].append(f"{name}: {type(e).__name__}: {e}")


def _health_detail() -> dict:
    return {"stt": dict(stt.status), "stt_errors": stt.errors(), "tts_engine": tts.engine,
            "tts_errors": list(tts.errors)}


async def _reminder_loop() -> None:
    while True:
        await asyncio.sleep(10)
        await check_reminders()


async def check_reminders() -> None:
    """Ring due reminders: spoken in open tabs, or as a phone/desktop notification when nothing is open."""
    if not sessions and not push.has_subscribers():
        return  # keep reminders pending until someone can hear them
    try:
        due = await asyncio.to_thread(store.pop_due_reminders, now_local())
    except Exception:  # noqa: BLE001
        log.exception("reminder check failed")
        return
    if due and not sessions:
        for r in due:
            res = await asyncio.to_thread(push.send, push.reminder_payload(r))
            log.info("reminder %s pushed: %s", r["id"], res)
        return
    for r in due:
        text = r["text"]
        phrase = f"रिमाइंडर: {text}" if is_hindi(text) else f"Reminder: {text}"
        out = await asyncio.to_thread(tts.synth, phrase) if tts.ready else None
        for s in list(sessions):
            await s.send({"type": "reminder", "text": phrase, "id": r["id"]})
            if out:
                await s.send_bytes(pack_audio_frame(0, 0, out[1], to_pcm16(out[0]), KIND_REMINDER))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.preload_models:
        threading.Thread(target=_load_all, daemon=True).start()
    task = asyncio.create_task(_reminder_loop())
    sync_task = asyncio.create_task(persist.sync_loop()) if persist.enabled() else None
    log.info("Saathi %s - open http://%s:%s in Chrome/Edge (login %s)", __version__, settings.host, settings.port,
             "ON" if security.auth_enabled() else "off")
    yield
    task.cancel()
    if sync_task:
        sync_task.cancel()
        await asyncio.to_thread(persist.final_sync)  # Cloud Run allows ~10 s after SIGTERM


app = FastAPI(title="Saathi Voice Agent", version=__version__, lifespan=lifespan,
              docs_url=None if security.auth_enabled() else "/docs", redoc_url=None,
              openapi_url=None if security.auth_enabled() else "/openapi.json")
# order matters: the last one added runs first (headers wrap everything, auth guards everything below it)
app.add_middleware(pwa.CacheHeadersMiddleware)
# gzip text + wasm: ~3x smaller page and VAD download (less waiting on mobile, less Cloud Run egress)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
app.add_middleware(security.AuthMiddleware)
app.add_middleware(security.SecurityHeadersMiddleware)
app.include_router(pwa.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    # log the traceback on the server, never send it to the browser
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"error": "internal error"}, status_code=500)


# ---------------------------------------------------------------------------
# WebSocket session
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
        self.persona = "friendly"      # Settings -> Personality (app/llm.py PERSONAS)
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
        conv = conv_store.get(cid) if cid else None
        self.conversation_id = conv["id"] if conv else None
        self.conv = Conversation.from_messages(conv_store.last_turns(conv["id"], settings.max_history_turns)) \
            if conv else Conversation()
        return conv

    async def _ensure_conversation(self, first_text: str) -> str:
        if self.conversation_id and conv_store.get(self.conversation_id):
            return self.conversation_id
        c = conv_store.create(title_from_text(first_text))
        self.conversation_id = c["id"]
        await self.send({"type": "conversation_created", "conversation": c})
        if settings.auto_title == "llm":
            asyncio.create_task(self._llm_title(c["id"], first_text))
        return c["id"]

    async def _llm_title(self, cid: str, text: str) -> None:
        try:
            title = await agent.make_title(text)
            if title:
                c = conv_store.update(cid, title=title)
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
            out = await asyncio.to_thread(tts.synth, spoken, self.voice_en, self.voice_hi, self.speed,
                                          None, seq == 0)
            tm.mark("first_tts_done")
            if out and tid == self.turn:
                await self.send_audio(tid, seq, out, KIND_REPLY, sentence)
                tm.mark("first_audio_sent")
                st["audio_sent"] = True
                seq += 1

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
            user_msg = conv_store.add_message(cid, "user", text, raw_text=raw, meta={"lang": lang, "stt": stt_info})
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
            return conv_store.add_message(cid, "assistant", body, meta=meta)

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
        from .tools.lists import fmt_duration, timer_result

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
        """App-control tools (app/tools/actions.py) return a ui_action for the browser to apply."""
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
            return conv_store.add_message(cid, "assistant", display,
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


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    s = Session(ws)
    sessions.add(s)
    await s.send({"type": "hello", "assistant": settings.assistant_name, "model": agent.model,
                  "load": {**load_state, "detail": _health_detail()}, "voices": tts.voices(),
                  "voice_en": tts.resolve_voice("en", s.voice_en) if tts.ready else s.voice_en,
                  "voice_hi": tts.resolve_voice("hi", s.voice_hi) if tts.ready else s.voice_hi,
                  "speed": s.speed})
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                raw = msg["bytes"]
                if len(raw) > settings.max_audio_s * 16000 * 4 or len(raw) % 4:
                    await s.send({"type": "error", "text": f"Audio too long (max {settings.max_audio_s} s)."})
                    continue
                wake, s.next_wake = s.next_wake, False
                if wake:   # "Hey Saathi" mode: background chatter must never cut off a reply or hit the turn limit
                    if s.busy() or not s.wake_hits.hit("wake"):
                        continue
                elif not s.turns.hit("turn"):
                    await s.send({"type": "error", "text": "Too many requests. Please wait a moment."})
                    continue
                s.start_turn(audio=np.frombuffer(raw, dtype=np.float32).copy(), wake=wake)
                continue
            if len(msg.get("text") or "") > 20_000:
                continue
            try:
                data = json.loads(msg.get("text") or "{}")
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            kind = data.get("type")
            if kind == "text" and str(data.get("text", "")).strip():
                if not s.turns.hit("turn"):
                    await s.send({"type": "error", "text": "Too many requests. Please wait a moment."})
                    continue
                s.start_turn(text=str(data["text"]).strip()[:4000])
            elif kind == "audio_meta":   # describes the next binary audio frame
                s.next_wake = bool(data.get("wake"))
            elif kind == "translate":    # the Translate button: {"target": "auto" | "en" | "hi" | null}
                t = data.get("target")
                s.translate = t if t in ("auto", "en", "hi") else None
                await s.send({"type": "mode", "translate": s.translate})
            elif kind == "interrupt":
                s.cancel()
                s.turn += 1  # any in-flight audio for older turns is now stale
                await s.send({"type": "status", "state": "listening", "turn": s.turn})
            elif kind == "bind":
                conv = s.bind(data.get("conversation_id"))
                await s.send({"type": "bound", "conversation_id": conv["id"] if conv else None, "turn": s.turn})
            elif kind == "settings":
                notes = s.apply_settings(data)
                if notes:
                    await s.send({"type": "notice", **notes})
            elif kind == "regenerate":
                if s.conversation_id:
                    s.cancel()
                    if s.task:
                        await asyncio.gather(s.task, return_exceptions=True)
                    u = conv_store.pop_last_reply(s.conversation_id)
                    if u:
                        s.conv = Conversation.from_messages(
                            conv_store.last_turns(s.conversation_id, settings.max_history_turns))
                        s.conv.drop_last_exchange()
                        s.start_turn(text=u["text"], regenerate=True)
            elif kind == "edit" and str(data.get("text", "")).strip():
                # edit one of your messages and resend it: everything from that message on is replaced
                if s.conversation_id and s.turns.hit("turn"):
                    s.cancel()
                    if s.task:
                        await asyncio.gather(s.task, return_exceptions=True)
                    try:
                        mid = int(data.get("message_id"))
                    except (TypeError, ValueError):
                        continue
                    m = conv_store.get_message(s.conversation_id, mid)
                    if not m or m["role"] != "user":
                        await s.send({"type": "error", "text": "That message can't be edited."})
                        continue
                    conv_store.truncate_from(s.conversation_id, mid)
                    s.conv = Conversation.from_messages(
                        conv_store.last_turns(s.conversation_id, settings.max_history_turns))
                    s.start_turn(text=str(data["text"]).strip()[:4000])
            elif kind == "preview":
                asyncio.create_task(s.preview(data.get("lang", "en"), data.get("voice"), data.get("text")))
            elif kind == "replay" and str(data.get("text", "")).strip():
                asyncio.create_task(s.replay(str(data["text"])))
            elif kind == "action_result":
                s.actions.resolve(data)
            elif kind == "latency":
                s.client_metrics(int(data.get("turn") or 0), data)
            elif kind == "reset":
                s.bind(None)
                await s.send({"type": "bound", "conversation_id": None, "turn": s.turn})
            elif kind == "ping":
                await s.send({"type": "pong", "t": data.get("t")})
    except WebSocketDisconnect:
        pass
    finally:
        s.cancel()
        sessions.discard(s)
        if persist.enabled():
            # save right away: on Cloud Run the CPU is throttled once no request is open
            await asyncio.to_thread(persist.final_sync)


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------
@app.get("/")
async def index():
    return await pwa.index_response()


@app.get("/healthz")
async def healthz():
    """Liveness probe for Docker / Render / Cloud Run: 200 as soon as the server is up (models may still load)."""
    return {"ok": True, "version": __version__}


@app.get("/login", response_class=HTMLResponse)
async def login_form():
    if not security.auth_enabled():
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(security.login_page())


@app.post("/login")
async def login(request: Request):
    if not security.auth_enabled():
        return RedirectResponse("/", status_code=303)
    ip = security.client_ip(request.scope)
    if security.login_limiter.blocked(ip):
        return HTMLResponse(security.login_page("Too many attempts. Try again in a few minutes."), status_code=429)
    form = security.parse_form((await request.body())[:4096])
    if not security.check_password(form.get("password", "")):
        security.login_limiter.hit(ip)
        log.warning("failed login from %s", ip)
        return HTMLResponse(security.login_page("Wrong password."), status_code=401)
    security.login_limiter.reset(ip)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(security.COOKIE, security.make_token(), max_age=86400 * settings.session_days, httponly=True,
                    secure=security.is_https(request.scope), samesite="lax", path="/")
    return resp


@app.post("/logout")
async def logout():
    resp = RedirectResponse("/login" if security.auth_enabled() else "/", status_code=303)
    resp.delete_cookie(security.COOKIE, path="/")
    return resp


@app.get("/api/health")
async def health():
    return {"version": __version__, "load": {**load_state, "detail": _health_detail()}, "model": agent.model,
            "fallback": settings.gemini_fallback_model,
            "stt": {"engine": stt.engine, "status": stt.status},
            "tts": {"engine": tts.engine, "sample_rate": tts.sr if tts.ready else None},
            "docs": len(rag.manifest), "actions": actions_engine.describe()}


@app.get("/api/config")
async def config():
    return {"assistant": settings.assistant_name, "user": settings.user_name,
            "stt_engines": list(STT_ENGINES), "stt_engine": stt.engine,
            "tts_engine": tts.engine, "voices": tts.voices(),
            "voice_en": tts.resolve_voice("en", settings.voice_en) if tts.ready else settings.voice_en,
            "voice_hi": tts.resolve_voice("hi", settings.voice_hi) if tts.ready else settings.voice_hi,
            "speed": settings.tts_speed, "thinking_levels": ["default", *THINKING_LEVELS],
            "thinking": settings.gemini_thinking, "model": agent.model,
            "fallback_model": settings.gemini_fallback_model,
            "auth": security.auth_enabled(), "version": __version__,
            "idle_disconnect_min": settings.idle_disconnect_min, "storage": settings.storage_backend}


@app.get("/api/models")
async def models():
    try:
        names = await list_models()
    except Exception as e:  # noqa: BLE001
        log.info("model list failed: %s", e)
        names = []
    for m in (agent.model, settings.gemini_fallback_model):
        if m and m not in names:
            names.insert(0, m)
    chat = [n for n in names if "gemini" in n and not any(x in n for x in ("embedding", "tts", "image", "aqa"))]
    return {"models": chat or names, "default": agent.model}


# -- conversations ------------------------------------------------------------
@app.get("/api/conversations")
async def list_conversations(q: str = ""):
    return {"conversations": conv_store.list(q.strip())}


@app.post("/api/conversations")
async def create_conversation(body: dict = Body(default={})):
    return conv_store.create(body.get("title"))


@app.patch("/api/conversations/{cid}")
async def update_conversation(cid: str, body: dict = Body(...)):
    c = conv_store.update(cid, title=body.get("title"), pinned=body.get("pinned"))
    if not c:
        raise HTTPException(404, "not found")
    return c


@app.delete("/api/conversations/{cid}")
async def delete_conversation(cid: str):
    if not conv_store.delete(cid):
        raise HTTPException(404, "not found")
    for s in sessions:
        if s.conversation_id == cid:
            s.bind(None)
    return {"deleted": cid}


@app.get("/api/conversations/{cid}/messages")
async def conversation_messages(cid: str, before: int | None = None, limit: int = 40):
    if not conv_store.get(cid):
        raise HTTPException(404, "not found")
    limit = max(1, min(limit, 200))
    msgs = conv_store.messages(cid, before=before, limit=limit)
    return {"messages": msgs, "has_more": len(msgs) == limit}


def _rebind(cid: str) -> None:
    """Rebuild Gemini's context for sessions showing this chat after its messages changed."""
    for s in sessions:
        if s.conversation_id == cid and not (s.task and not s.task.done()):   # never interrupt a reply
            s.conv = Conversation.from_messages(conv_store.last_turns(cid, settings.max_history_turns))


@app.delete("/api/conversations/{cid}/messages/{mid}")
async def delete_message(cid: str, mid: int):
    ids = conv_store.delete_message(cid, mid)
    if not ids:
        raise HTTPException(404, "not found")
    _rebind(cid)
    return {"deleted": ids}


@app.get("/api/conversations/{cid}/export")
async def export_conversation(cid: str):
    md = conv_store.export_markdown(cid, settings.assistant_name)
    if md is None:
        raise HTTPException(404, "not found")
    title = conv_store.get(cid)["title"]
    safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in title).strip()[:60] or "chat"
    return PlainTextResponse(md, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.md"'})


# -- lists ----------------------------------------------------------------------
def _list_or_404(lid: int) -> dict:
    lst = store.get_list(lid)
    if not lst:
        raise HTTPException(404, "not found")
    return lst


@app.get("/api/lists")
async def get_lists():
    return {"lists": store.lists()}


@app.post("/api/lists")
async def create_list(body: dict = Body(...)):
    from .tools.lists import norm_list_name

    name = norm_list_name(str(body.get("name") or ""))
    return store.ensure_list(name, now_local())


@app.delete("/api/lists/{lid}")
async def delete_list(lid: int):
    if not store.delete_list(lid):
        raise HTTPException(404, "not found")
    return {"deleted": lid}


@app.post("/api/lists/{lid}/items")
async def add_list_items(lid: int, body: dict = Body(...)):
    from .tools.lists import split_items

    _list_or_404(lid)
    texts = split_items(str(body.get("text") or ""))
    if not texts:
        raise HTTPException(400, "Item text is empty")
    store.add_list_items(lid, texts, now_local())
    return store.get_list(lid)


@app.patch("/api/lists/{lid}/items/{iid}")
async def edit_list_item(lid: int, iid: int, body: dict = Body(...)):
    _list_or_404(lid)
    text = str(body["text"]).strip()[:120] if body.get("text") is not None else None
    if text == "":
        raise HTTPException(400, "Item text is empty")
    if not store.update_list_item(iid, text=text, done=body.get("done")):
        raise HTTPException(404, "not found")
    return store.get_list(lid)


@app.delete("/api/lists/{lid}/items/{iid}")
async def delete_list_item(lid: int, iid: int):
    _list_or_404(lid)
    if not store.delete_list_item(iid):
        raise HTTPException(404, "not found")
    return store.get_list(lid)


@app.post("/api/lists/{lid}/clear-done")
async def clear_done_items(lid: int):
    _list_or_404(lid)
    store.clear_done(lid)
    return store.get_list(lid)


@app.get("/api/brief")
async def morning_brief(lang: str = "en"):
    b = await build_brief()
    return {"brief": b, "text": render_brief(b, "hi" if lang == "hi" else "en")[0]}


# -- memory -----------------------------------------------------------------------
def _memory_text(body: dict) -> str:
    text = str(body.get("text") or "").strip()[:300]
    if not text:
        raise HTTPException(400, "Memory text is empty")
    return text


@app.get("/api/memories")
async def get_memories():
    return {"memories": store.memories()}


@app.post("/api/memories")
async def add_memory(body: dict = Body(...)):
    return store.add_memory(_memory_text(body), now_local())


@app.patch("/api/memories/{mid}")
async def edit_memory(mid: int, body: dict = Body(...)):
    if not store.update_memory(mid, _memory_text(body)):
        raise HTTPException(404, "not found")
    return {"id": mid, "text": _memory_text(body)}


@app.delete("/api/memories/{mid}")
async def delete_memory(mid: int):
    if not store.delete_memory(mid):
        raise HTTPException(404, "not found")
    return {"deleted": mid}


# -- push notifications ---------------------------------------------------------------
@app.get("/api/push/key")
async def push_key():
    if not push.available():
        return {"available": False, "reason": "Install the optional pywebpush package to enable notifications."}
    return {"available": True, "key": await asyncio.to_thread(push.public_key)}


@app.post("/api/push/subscribe")
async def push_subscribe(body: dict = Body(...)):
    try:
        push.subscribe(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"subscribed": True}


@app.post("/api/push/unsubscribe")
async def push_unsubscribe(body: dict = Body(...)):
    return {"removed": store.delete_push_sub(str(body.get("endpoint") or ""))}


@app.post("/api/push/test")
async def push_test():
    if not push.has_subscribers():
        raise HTTPException(400, "No device has notifications turned on yet")
    return await asyncio.to_thread(push.send, {"kind": "test", "title": "Saathi", "tag": "test",
                                               "body": "Notifications work. Reminders will show up like this."}, 120)


@app.get("/api/cricket")
async def cricket_card(q: str = ""):
    """Fresh data for a cricket card's refresh (the tool's own 30 s cache keeps this cheap)."""
    result = await registry.call("get_cricket_scores", {"query": q[:100]})
    return {"card": make_card("get_cricket_scores", {"query": q[:100]}, result)}


@app.delete("/api/data")
async def clear_all_data(docs: bool = False):
    conv_store.clear_all()
    store.clear_all()
    registry.clear_cache()
    for s in sessions:
        s.bind(None)
    removed = 0
    if docs:
        for f in rag.list_files():
            removed += await asyncio.to_thread(rag.remove_file, f["name"])
    return {"cleared": True, "docs_removed": removed}


# -- documents ----------------------------------------------------------------
@app.get("/api/docs")
async def list_docs():
    return {"files": rag.list_files(), "supported": sorted(SUPPORTED)}


@app.post("/api/docs")
async def upload_docs(files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        name = Path(f.filename or "").name
        if not name or Path(name).suffix.lower() not in SUPPORTED:
            raise HTTPException(400, f"Unsupported file: {name}. Allowed: {', '.join(sorted(SUPPORTED))}")
        data = await f.read(settings.max_upload_mb * 1024 * 1024 + 1)
        if len(data) > settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"{name} is too large (max {settings.max_upload_mb} MB)")
        dest = settings.docs_dir / name
        dest.write_bytes(data)
        n = await asyncio.to_thread(rag.add_file, dest)
        added.append({"name": name, "chunks": n})
    return {"added": added}


@app.delete("/api/docs/{name}")
async def delete_doc(name: str):
    ok = await asyncio.to_thread(rag.remove_file, Path(name).name)
    if not ok:
        raise HTTPException(404, "not found")
    return {"deleted": name}


# -- notes & reminders ----------------------------------------------------------
@app.get("/api/notes")
async def notes():
    return {"notes": store.list_notes(50)}


def _note_text(body: dict) -> str:
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Note text is empty")
    if len(text) > 4000:
        raise HTTPException(400, "Note is too long (max 4000 characters)")
    return text


@app.post("/api/notes")
async def add_note(body: dict = Body(...)):
    nid = store.add_note(_note_text(body), now_local())
    return store.get_note(nid)


@app.patch("/api/notes/{nid}")
async def edit_note(nid: int, body: dict = Body(...)):
    n = store.update_note(nid, _note_text(body))
    if not n:
        raise HTTPException(404, "not found")
    return n


@app.delete("/api/notes/{nid}")
async def delete_note(nid: int):
    if not store.delete_note(nid):
        raise HTTPException(404, "not found")
    return {"deleted": nid}


@app.get("/api/reminders")
async def reminders():
    return {"reminders": store.list_reminders()}


def _reminder_due(value) -> datetime:
    """A local date-time from the form ("2026-11-24T18:30"), in the user's time zone, in the future."""
    from zoneinfo import ZoneInfo

    try:
        due = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise HTTPException(400, "Pick a valid date and time") from None
    if due.tzinfo is None:
        due = due.replace(tzinfo=ZoneInfo(settings.timezone))
    if due <= now_local():
        raise HTTPException(400, "Pick a time in the future")
    return due


def _repeat(body: dict) -> str:
    rep = str(body.get("repeat") or "")
    if rep not in ("", "daily", "weekdays", "weekly", "monthly"):
        raise HTTPException(400, "repeat must be daily, weekdays, weekly or monthly")
    return rep


@app.post("/api/reminders")
async def add_reminder(body: dict = Body(...)):
    text = str(body.get("text") or "").strip()[:500]
    if not text:
        raise HTTPException(400, "Reminder text is empty")
    rid = store.add_reminder(text, _reminder_due(body.get("due_at")), now_local(), _repeat(body))
    return store.get_reminder(rid)


@app.post("/api/reminders/{rid}/snooze")
async def snooze_reminder(rid: int, body: dict = Body(default={})):
    """From a notification: ring again in N minutes (works even after the reminder has rung)."""
    from datetime import timedelta

    r = store.get_reminder(rid)
    if not r:
        raise HTTPException(404, "not found")
    minutes = max(1, min(int(body.get("minutes") or 10), 24 * 60))
    new = store.add_reminder(r["text"], now_local() + timedelta(minutes=minutes), now_local())
    return store.get_reminder(new)


@app.patch("/api/reminders/{rid}")
async def edit_reminder(rid: int, body: dict = Body(...)):
    text = str(body["text"]).strip()[:500] if body.get("text") is not None else None
    if text == "":
        raise HTTPException(400, "Reminder text is empty")
    due = _reminder_due(body["due_at"]) if body.get("due_at") else None
    r = store.update_reminder(rid, text, due, _repeat(body) if "repeat" in body else None)
    if not r:
        raise HTTPException(404, "not found")
    return r


@app.delete("/api/reminders/{rid}")
async def cancel_reminder(rid: int):
    if not store.cancel_reminder(rid):
        raise HTTPException(404, "not found")
    return {"cancelled": rid}


def run() -> None:
    import uvicorn

    # proxy_headers: trust X-Forwarded-For/Proto from the hosting proxy (Render, Cloud Run) so rate limits see
    # the real client IP and cookies know the page is HTTPS. Pings keep idle WebSockets alive through proxies.
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False,
                ws_max_size=(settings.max_audio_s * 16000 * 4) + 65536, ws_ping_interval=20, ws_ping_timeout=30,
                proxy_headers=True, forwarded_allow_ips="*", log_level=settings.log_level.lower())


if __name__ == "__main__":
    run()
