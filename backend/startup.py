"""Loads the speech models in a background thread so the page opens right away."""
from __future__ import annotations

import logging

from backend.actions.engine import engine as actions_engine
from backend.agent.rag import rag
from backend.voice.stt import stt
from backend.voice.tts import tts

log = logging.getLogger("server")
load_state: dict = {"stt": "pending", "tts": "pending", "rag": "pending", "errors": [], "detail": {}}



def load_models() -> None:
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


def health_detail() -> dict:
    return {"stt": dict(stt.status), "stt_errors": stt.errors(), "tts_engine": tts.engine,
            "tts_errors": list(tts.errors)}
