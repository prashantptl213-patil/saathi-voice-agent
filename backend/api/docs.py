"""Your documents for question answering (RAG)."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.agent.rag import SUPPORTED, rag
from backend.core.config import settings

router = APIRouter()


# -- documents ----------------------------------------------------------------
@router.get("/api/docs")
async def list_docs():
    return {"files": rag.list_files(), "supported": sorted(SUPPORTED)}


@router.post("/api/docs")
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


@router.delete("/api/docs/{name}")
async def delete_doc(name: str):
    ok = await asyncio.to_thread(rag.remove_file, Path(name).name)
    if not ok:
        raise HTTPException(404, "not found")
    return {"deleted": name}
