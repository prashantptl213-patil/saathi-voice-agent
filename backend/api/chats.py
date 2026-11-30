"""Conversations: list, rename, pin, delete, messages, export."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import PlainTextResponse

from backend import storage
from backend.agent.llm import Conversation
from backend.core.config import settings
from backend.ws.session import sessions

router = APIRouter()


# -- conversations ------------------------------------------------------------
@router.get("/api/conversations")
async def list_conversations(q: str = ""):
    return {"conversations": storage.chats.list(q.strip())}


@router.post("/api/conversations")
async def create_conversation(body: dict = Body(default={})):
    return storage.chats.create(body.get("title"))


@router.patch("/api/conversations/{cid}")
async def update_conversation(cid: str, body: dict = Body(...)):
    c = storage.chats.update(cid, title=body.get("title"), pinned=body.get("pinned"))
    if not c:
        raise HTTPException(404, "not found")
    return c


@router.delete("/api/conversations/{cid}")
async def delete_conversation(cid: str):
    if not storage.chats.delete(cid):
        raise HTTPException(404, "not found")
    for s in sessions:
        if s.conversation_id == cid:
            s.bind(None)
    return {"deleted": cid}


@router.get("/api/conversations/{cid}/messages")
async def conversation_messages(cid: str, before: int | None = None, limit: int = 40):
    if not storage.chats.get(cid):
        raise HTTPException(404, "not found")
    limit = max(1, min(limit, 200))
    msgs = storage.chats.messages(cid, before=before, limit=limit)
    return {"messages": msgs, "has_more": len(msgs) == limit}


def _rebind(cid: str) -> None:
    """Rebuild Gemini's context for sessions showing this chat after its messages changed."""
    for s in sessions:
        if s.conversation_id == cid and not (s.task and not s.task.done()):   # never interrupt a reply
            s.conv = Conversation.from_messages(storage.chats.last_turns(cid, settings.max_history_turns))


@router.delete("/api/conversations/{cid}/messages/{mid}")
async def delete_message(cid: str, mid: int):
    ids = storage.chats.delete_message(cid, mid)
    if not ids:
        raise HTTPException(404, "not found")
    _rebind(cid)
    return {"deleted": ids}


@router.get("/api/conversations/{cid}/export")
async def export_conversation(cid: str):
    md = storage.chats.export_markdown(cid, settings.assistant_name)
    if md is None:
        raise HTTPException(404, "not found")
    title = storage.chats.get(cid)["title"]
    safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in title).strip()[:60] or "chat"
    return PlainTextResponse(md, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.md"'})
