"""The /ws endpoint: audio frames and JSON messages from the browser."""
from __future__ import annotations

import asyncio
import json

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend import storage
from backend.agent.llm import Conversation, agent
from backend.core import persist
from backend.core.config import settings
from backend.startup import health_detail, load_state
from backend.voice.tts import tts
from backend.ws.session import Session, sessions

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    s = Session(ws)
    sessions.add(s)
    await s.send({"type": "hello", "assistant": settings.assistant_name, "model": agent.model,
                  "load": {**load_state, "detail": health_detail()}, "voices": tts.voices(),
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
                    u = storage.chats.pop_last_reply(s.conversation_id)
                    if u:
                        s.conv = Conversation.from_messages(
                            storage.chats.last_turns(s.conversation_id, settings.max_history_turns))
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
                    m = storage.chats.get_message(s.conversation_id, mid)
                    if not m or m["role"] != "user":
                        await s.send({"type": "error", "text": "That message can't be edited."})
                        continue
                    storage.chats.truncate_from(s.conversation_id, mid)
                    s.conv = Conversation.from_messages(
                        storage.chats.last_turns(s.conversation_id, settings.max_history_turns))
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
