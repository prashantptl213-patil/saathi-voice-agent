"""PWA plumbing: manifest, service worker, offline page, index.html asset paths, cache headers.

* /manifest.webmanifest, /sw.js, /offline.html are served from the site root (a service worker's scope is the
  folder it is served from, so /sw.js controls the whole app). These and /static/icons/* are public (no login):
  Chrome fetches the manifest and icons without cookies, and the offline page must work when logged out.
* sw.js gets a cache version = app version + hash of the shell files, so a deploy that changes any file
  automatically replaces the old cache.
* If scripts/setup/fetch_vendor.py has downloaded the VAD/onnxruntime files into frontend/vendor/, index.html is served
  with local URLs; otherwise it keeps the jsdelivr CDN URLs.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, Response

from backend import __version__
from backend.core.config import ROOT

STATIC = ROOT / "frontend"
VENDOR = STATIC / "vendor"
# Keep in sync with scripts/setup/fetch_vendor.py (versions) and the <script> tags in frontend/index.html.
ORT_CDN = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/"
VAD_CDN = "https://cdn.jsdelivr.net/npm/@ricky0123/vad-web@0.0.29/dist/"
CDN = {ORT_CDN: "/static/vendor/ort/", VAD_CDN: "/static/vendor/vad/"}

# Content types that Python's mimetypes table may not know (wasm must be application/wasm to stream-compile).
for ext, typ in ((".webmanifest", "application/manifest+json"), (".wasm", "application/wasm"),
                 (".mjs", "text/javascript"), (".onnx", "application/octet-stream"), (".svg", "image/svg+xml")):
    mimetypes.add_type(typ, ext)

router = APIRouter()


def vendor_ready() -> bool:
    return (VENDOR / "VERSION").exists() and all(
        (VENDOR / p).exists() for p in ("vad/bundle.min.js", "vad/silero_vad_v5.onnx", "ort/ort.wasm.min.js",
                                        "ort/ort-wasm-simd-threaded.wasm", "ort/ort-wasm-simd-threaded.mjs"))


def _shell_files() -> list[Path]:
    files = [STATIC / "index.html", STATIC / "css" / "style.css", STATIC / "offline.html", STATIC / "manifest.webmanifest"]
    files += sorted((STATIC / "js").rglob("*.js"))  # includes js/actions/
    files += [STATIC / "icons" / n for n in ("icon-192.png", "icon-512.png", "favicon-32.png", "logo.svg")]
    return [f for f in files if f.exists()]


def precache_urls() -> list[str]:
    urls = []
    for f in _shell_files():
        rel = f.relative_to(STATIC).as_posix()
        if rel == "index.html":
            continue  # pages are never cached (login state); the SW serves offline.html instead
        urls.append("/" + rel if rel in ("offline.html", "manifest.webmanifest") else "/static/" + rel)
    return urls


def _signature() -> tuple:
    return tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in _shell_files()) + (vendor_ready(),)


@lru_cache(maxsize=4)
def _shell_version(sig: tuple) -> str:
    h = hashlib.sha256()
    for path, _mt, _sz in sig[:-1]:
        h.update(Path(path).read_bytes())
    return f"{__version__}-{h.hexdigest()[:10]}"


def shell_version() -> str:
    return _shell_version(_signature())


@lru_cache(maxsize=4)
def _index_html(sig: tuple) -> str:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    local = sig[-1]
    if local:
        for cdn, path in CDN.items():
            html = html.replace(cdn, path)
    assets = {"vad": CDN[VAD_CDN] if local else VAD_CDN, "ort": CDN[ORT_CDN] if local else ORT_CDN,
              "local": bool(local), "version": __version__}
    inject = f"<script>window.SAATHI_ASSETS = {json.dumps(assets)};</script>\n"
    return html.replace("</head>", inject + "</head>", 1)


def index_html() -> str:
    return _index_html(_signature())


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@router.get("/manifest.webmanifest", include_in_schema=False)
async def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    js = (STATIC / "sw.js").read_text(encoding="utf-8")
    js = js.replace("__SHELL_VERSION__", shell_version()).replace("__PRECACHE__", json.dumps(precache_urls()))
    return Response(js, media_type="text/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@router.get("/offline.html", include_in_schema=False)
async def offline():
    return FileResponse(STATIC / "offline.html", media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(STATIC / "icons" / "favicon-32.png", media_type="image/png",
                        headers={"Cache-Control": "public, max-age=604800"})


async def index_response() -> HTMLResponse:
    return HTMLResponse(index_html(), headers={"Cache-Control": "no-cache"})


class CacheHeadersMiddleware:
    """Cache-Control for static files: vendor files are versioned (immutable), the rest revalidate (ETag)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith("/static/"):
            return await self.app(scope, receive, send)
        if path.startswith("/static/vendor/"):
            value = b"public, max-age=31536000, immutable"
        elif path.startswith("/static/icons/"):
            value = b"public, max-age=604800"
        else:
            value = b"no-cache"

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                msg["headers"] = [(k, v) for k, v in msg.get("headers", []) if k.lower() != b"cache-control"]
                msg["headers"].append((b"cache-control", value))
            await send(msg)

        await self.app(scope, receive, wrapped)
