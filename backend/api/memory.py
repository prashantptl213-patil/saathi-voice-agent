"""Facts Saathi remembers about the user."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from backend import storage
from backend.tools.builtin import now_local

router = APIRouter()


# -- memory -----------------------------------------------------------------------
def _memory_text(body: dict) -> str:
    text = str(body.get("text") or "").strip()[:300]
    if not text:
        raise HTTPException(400, "Memory text is empty")
    return text


@router.get("/api/memories")
async def get_memories():
    return {"memories": storage.db.memories()}


@router.post("/api/memories")
async def add_memory(body: dict = Body(...)):
    return storage.db.add_memory(_memory_text(body), now_local())


@router.patch("/api/memories/{mid}")
async def edit_memory(mid: int, body: dict = Body(...)):
    if not storage.db.update_memory(mid, _memory_text(body)):
        raise HTTPException(404, "not found")
    return {"id": mid, "text": _memory_text(body)}


@router.delete("/api/memories/{mid}")
async def delete_memory(mid: int):
    if not storage.db.delete_memory(mid):
        raise HTTPException(404, "not found")
    return {"deleted": mid}
