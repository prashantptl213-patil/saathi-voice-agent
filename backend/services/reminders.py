"""Rings due reminders: spoken in open tabs, or as a push notification."""
from __future__ import annotations

import asyncio
import logging

from backend import storage
from backend.core.protocol import (
    KIND_REMINDER,
    pack_audio_frame,
)
from backend.core.text import is_hindi
from backend.services import push
from backend.tools.builtin import now_local
from backend.voice.tts import to_pcm16, tts
from backend.ws.session import sessions

log = logging.getLogger("server")



async def reminder_loop() -> None:
    while True:
        await asyncio.sleep(10)
        await check_reminders()


async def check_reminders() -> None:
    """Ring due reminders: spoken in open tabs, or as a phone/desktop notification when nothing is open."""
    if not sessions and not push.has_subscribers():
        return  # keep reminders pending until someone can hear them
    try:
        due = await asyncio.to_thread(storage.db.pop_due_reminders, now_local())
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
