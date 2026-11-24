"""Web Push: key, subscribe, unsubscribe, test."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Body, HTTPException

from backend import storage
from backend.services import push

router = APIRouter()


# -- push notifications ---------------------------------------------------------------
@router.get("/api/push/key")
async def push_key():
    if not push.available():
        return {"available": False, "reason": "Install the optional pywebpush package to enable notifications."}
    return {"available": True, "key": await asyncio.to_thread(push.public_key)}


@router.post("/api/push/subscribe")
async def push_subscribe(body: dict = Body(...)):
    try:
        push.subscribe(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"subscribed": True}


@router.post("/api/push/unsubscribe")
async def push_unsubscribe(body: dict = Body(...)):
    return {"removed": storage.db.delete_push_sub(str(body.get("endpoint") or ""))}


@router.post("/api/push/test")
async def push_test():
    if not push.has_subscribers():
        raise HTTPException(400, "No device has notifications turned on yet")
    return await asyncio.to_thread(push.send, {"kind": "test", "title": "Saathi", "tag": "test",
                                               "body": "Notifications work. Reminders will show up like this."}, 120)
