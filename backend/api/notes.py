"""Notes and reminders."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Body, HTTPException

from backend import storage
from backend.core.config import settings
from backend.tools.builtin import now_local

router = APIRouter()


# -- notes & reminders ----------------------------------------------------------
@router.get("/api/notes")
async def notes():
    return {"notes": storage.db.list_notes(50)}


def _note_text(body: dict) -> str:
    text = str(body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Note text is empty")
    if len(text) > 4000:
        raise HTTPException(400, "Note is too long (max 4000 characters)")
    return text


@router.post("/api/notes")
async def add_note(body: dict = Body(...)):
    nid = storage.db.add_note(_note_text(body), now_local())
    return storage.db.get_note(nid)


@router.patch("/api/notes/{nid}")
async def edit_note(nid: int, body: dict = Body(...)):
    text = _note_text(body) if "text" in body else None
    pinned = bool(body["pinned"]) if "pinned" in body else None
    n = storage.db.update_note(nid, text, pinned)
    if not n:
        raise HTTPException(404, "not found")
    return n


@router.delete("/api/notes/{nid}")
async def delete_note(nid: int):
    if not storage.db.delete_note(nid):
        raise HTTPException(404, "not found")
    return {"deleted": nid}


@router.get("/api/reminders")
async def reminders():
    return {"reminders": storage.db.list_reminders()}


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


@router.post("/api/reminders")
async def add_reminder(body: dict = Body(...)):
    text = str(body.get("text") or "").strip()[:500]
    if not text:
        raise HTTPException(400, "Reminder text is empty")
    rid = storage.db.add_reminder(text, _reminder_due(body.get("due_at")), now_local(), _repeat(body))
    return storage.db.get_reminder(rid)


@router.post("/api/reminders/{rid}/snooze")
async def snooze_reminder(rid: int, body: dict = Body(default={})):
    """From a notification: ring again in N minutes (works even after the reminder has rung)."""

    r = storage.db.get_reminder(rid)
    if not r:
        raise HTTPException(404, "not found")
    minutes = max(1, min(int(body.get("minutes") or 10), 24 * 60))
    new = storage.db.add_reminder(r["text"], now_local() + timedelta(minutes=minutes), now_local())
    return storage.db.get_reminder(new)


@router.post("/api/reminders/{rid}/rung")
async def reminder_rung(rid: int):
    """The Android app rang this reminder itself: mark it done, or move a repeating one to its next time."""
    rung = storage.db.pop_due_reminders(now_local(), only_id=rid)
    return {"rung": bool(rung), "reminder": storage.db.get_reminder(rid)}


@router.patch("/api/reminders/{rid}")
async def edit_reminder(rid: int, body: dict = Body(...)):
    text = str(body["text"]).strip()[:500] if body.get("text") is not None else None
    if text == "":
        raise HTTPException(400, "Reminder text is empty")
    due = _reminder_due(body["due_at"]) if body.get("due_at") else None
    r = storage.db.update_reminder(rid, text, due, _repeat(body) if "repeat" in body else None)
    if not r:
        raise HTTPException(404, "not found")
    return r


@router.delete("/api/reminders/{rid}")
async def cancel_reminder(rid: int):
    if not storage.db.cancel_reminder(rid):
        raise HTTPException(404, "not found")
    return {"cancelled": rid}
