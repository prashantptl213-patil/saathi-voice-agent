"""Shopping, to-do and other lists."""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException

from backend import storage
from backend.tools.builtin import now_local

router = APIRouter()


# -- lists ----------------------------------------------------------------------
def _list_or_404(lid: int) -> dict:
    lst = storage.db.get_list(lid)
    if not lst:
        raise HTTPException(404, "not found")
    return lst


@router.get("/api/lists")
async def get_lists():
    return {"lists": storage.db.lists()}


@router.post("/api/lists")
async def create_list(body: dict = Body(...)):
    from backend.tools.lists import norm_list_name

    name = norm_list_name(str(body.get("name") or ""))
    return storage.db.ensure_list(name, now_local())


@router.delete("/api/lists/{lid}")
async def delete_list(lid: int):
    if not storage.db.delete_list(lid):
        raise HTTPException(404, "not found")
    return {"deleted": lid}


@router.post("/api/lists/{lid}/items")
async def add_list_items(lid: int, body: dict = Body(...)):
    from backend.tools.lists import split_items

    _list_or_404(lid)
    texts = split_items(str(body.get("text") or ""))
    if not texts:
        raise HTTPException(400, "Item text is empty")
    storage.db.add_list_items(lid, texts, now_local())
    return storage.db.get_list(lid)


@router.patch("/api/lists/{lid}/items/{iid}")
async def edit_list_item(lid: int, iid: int, body: dict = Body(...)):
    _list_or_404(lid)
    text = str(body["text"]).strip()[:120] if body.get("text") is not None else None
    if text == "":
        raise HTTPException(400, "Item text is empty")
    if not storage.db.update_list_item(iid, text=text, done=body.get("done")):
        raise HTTPException(404, "not found")
    return storage.db.get_list(lid)


@router.delete("/api/lists/{lid}/items/{iid}")
async def delete_list_item(lid: int, iid: int):
    _list_or_404(lid)
    if not storage.db.delete_list_item(iid):
        raise HTTPException(404, "not found")
    return storage.db.get_list(lid)


@router.post("/api/lists/{lid}/clear-done")
async def clear_done_items(lid: int):
    _list_or_404(lid)
    storage.db.clear_done(lid)
    return storage.db.get_list(lid)
