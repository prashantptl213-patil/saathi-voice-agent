"""Status, settings data, model list, the morning brief and 'clear everything'."""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter

from backend import __version__, storage
from backend.actions.engine import engine as actions_engine
from backend.agent.brief import build_brief, render_brief
from backend.agent.cards import make_card
from backend.agent.llm import THINKING_LEVELS, agent, list_models
from backend.agent.rag import rag
from backend.core import security
from backend.core.config import settings
from backend.startup import health_detail, load_state
from backend.tools import registry
from backend.voice.stt import ENGINES as STT_ENGINES
from backend.voice.stt import stt
from backend.voice.tts import tts
from backend.ws.session import sessions

log = logging.getLogger("server")

router = APIRouter()


@router.get("/api/health")
async def health():
    return {"version": __version__, "load": {**load_state, "detail": health_detail()}, "model": agent.model,
            "fallback": settings.gemini_fallback_model,
            "stt": {"engine": stt.engine, "status": stt.status},
            "tts": {"engine": tts.engine, "sample_rate": tts.sr if tts.ready else None},
            "docs": len(rag.manifest), "actions": actions_engine.describe()}


@router.get("/api/config")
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


@router.get("/api/models")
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


@router.get("/api/brief")
async def morning_brief(lang: str = "en"):
    b = await build_brief()
    return {"brief": b, "text": render_brief(b, "hi" if lang == "hi" else "en")[0]}


@router.get("/api/cricket")
async def cricket_card(q: str = ""):
    """Fresh data for a cricket card's refresh (the tool's own 30 s cache keeps this cheap)."""
    result = await registry.call("get_cricket_scores", {"query": q[:100]})
    return {"card": make_card("get_cricket_scores", {"query": q[:100]}, result)}


@router.delete("/api/data")
async def clear_all_data(docs: bool = False):
    storage.chats.clear_all()
    storage.db.clear_all()
    registry.clear_cache()
    for s in sessions:
        s.bind(None)
    removed = 0
    if docs:
        for f in rag.list_files():
            removed += await asyncio.to_thread(rag.remove_file, f["name"])
    return {"cleared": True, "docs_removed": removed}
