"""Saathi server.

A voice turn: browser VAD -> 16 kHz audio -> speech-to-text -> Gemini (streaming, with tools) -> sentences
-> text-to-speech -> audio frames back to the browser. Barge-in cancels the turn and rolls Gemini's context back.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import __version__
from backend.agent import memory  # noqa: F401  (registers the memory tools)
from backend.api import chats, docs, lists, notes, pages, push, pwa, system
from backend.api import memory as memory_api
from backend.core import persist, security
from backend.core.config import ROOT, settings
from backend.services.reminders import reminder_loop
from backend.startup import load_models
from backend.ws import endpoint

logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO),
                    format="%(asctime)s %(levelname)-5s %(name)s: %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("server")
FRONTEND = ROOT / "frontend"


def _lan_ips() -> list[str]:
    """This PC's address on the local network (what a phone on the same Wi-Fi would use)."""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))   # picks the outgoing interface; nothing is sent
            return [s.getsockname()[0]]
    except OSError:
        return []


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.preload_models:
        threading.Thread(target=load_models, daemon=True).start()
    task = asyncio.create_task(reminder_loop())
    sync_task = asyncio.create_task(persist.sync_loop()) if persist.enabled() else None
    scheme = "https" if settings.ssl_certfile else "http"
    # 0.0.0.0 means "listen everywhere", it isn't an address a browser can open
    hosts = ["127.0.0.1", *_lan_ips()] if settings.host in ("0.0.0.0", "::") else [settings.host]
    log.info("Saathi %s - open %s in Chrome/Edge (login %s)", __version__,
             " or ".join(f"{scheme}://{h}:{settings.port}" for h in hosts), "ON" if security.auth_enabled() else "off")
    yield
    task.cancel()
    if sync_task:
        sync_task.cancel()
        await asyncio.to_thread(persist.final_sync)  # Cloud Run allows ~10 s after SIGTERM


app = FastAPI(title="Saathi Voice Agent", version=__version__, lifespan=lifespan,
              docs_url=None if security.auth_enabled() else "/docs", redoc_url=None,
              openapi_url=None if security.auth_enabled() else "/openapi.json")
# order matters: the last one added runs first (headers wrap everything, auth guards everything below it)
app.add_middleware(pwa.CacheHeadersMiddleware)
# gzip text + wasm: ~3x smaller page and VAD download (less waiting on mobile, less Cloud Run egress)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
app.add_middleware(security.AuthMiddleware)
app.add_middleware(security.SecurityHeadersMiddleware)
for r in (pwa, pages, endpoint, system, chats, notes, lists, memory_api, push, docs):
    app.include_router(r.router)
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    # log the traceback on the server, never send it to the browser
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"error": "internal error"}, status_code=500)


def run() -> None:
    import uvicorn

    # proxy_headers: trust X-Forwarded-For/Proto from the hosting proxy (Render, Cloud Run) so rate limits see
    # the real client IP and cookies know the page is HTTPS. Pings keep idle WebSockets alive through proxies.
    uvicorn.run("backend.main:app", host=settings.host, port=settings.port, reload=False,
                ws_max_size=(settings.max_audio_s * 16000 * 4) + 65536, ws_ping_interval=20, ws_ping_timeout=30,
                proxy_headers=True, forwarded_allow_ips="*", log_level=settings.log_level.lower(),
                ssl_certfile=settings.ssl_certfile or None, ssl_keyfile=settings.ssl_keyfile or None)


if __name__ == "__main__":
    run()
