"""PWA routes: manifest, service worker, offline page, icons, index asset paths. No models (no lifespan)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import __version__  # noqa: E402
from backend.api import pwa
from backend.core.config import settings  # noqa: E402
from backend.main import app  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "frontend"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "")
    return TestClient(app)


@pytest.fixture
def locked(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "pw-for-tests")
    monkeypatch.setattr(settings, "session_secret", "s")
    return TestClient(app, follow_redirects=False)


def test_manifest_fields_and_icons(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["id"] == "/" and m["scope"] == "/" and m["start_url"].startswith("/")
    assert m["display"] == "standalone" and m["short_name"] == "Saathi" and m["lang"] == "en-IN"
    assert m["theme_color"] == m["background_color"] == "#F8F7F4"
    by_purpose = {}
    for icon in m["icons"]:
        assert (STATIC / icon["src"].removeprefix("/static/")).exists(), icon["src"]
        by_purpose.setdefault(icon["purpose"], set()).add(icon["sizes"])
    assert {"192x192", "512x512"} <= by_purpose["any"]
    assert "512x512" in by_purpose["maskable"] and "512x512" in by_purpose["monochrome"]


def test_service_worker_is_versioned_and_never_caches_api(client):
    r = client.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["cache-control"] == "no-cache"
    js = r.text
    assert "__SHELL_VERSION__" not in js and "saathi-shell-${VERSION}" in js
    assert f'"{__version__}-' in js
    pre = json.loads(js.split("const PRECACHE = ", 1)[1].split(";\n", 1)[0])
    assert "/offline.html" in pre and "/static/js/main.js" in pre
    assert not any(u.startswith(("/api", "/ws", "/login")) or u == "/" for u in pre)
    for pattern in (r"/^\/api\//", r"/^\/ws/", r"/^\/login/"):
        assert pattern in js
    assert 'req.method !== "GET"' in js


def test_public_paths_when_login_is_on(locked):
    for path in ("/manifest.webmanifest", "/sw.js", "/offline.html", "/static/icons/icon-192.png", "/favicon.ico"):
        assert locked.get(path).status_code == 200, path
    assert locked.get("/").status_code == 303                    # the app itself still needs login
    assert locked.get("/static/js/main.js").status_code == 303


@pytest.mark.parametrize("local", [True, False])
def test_index_uses_local_vendor_or_cdn(client, monkeypatch, local):
    monkeypatch.setattr(pwa, "vendor_ready", lambda: local)
    html = client.get("/").text
    assert '<link rel="manifest" href="/manifest.webmanifest"' in html and "viewport-fit=cover" in html
    assets = json.loads(html.split("window.SAATHI_ASSETS = ", 1)[1].split(";</script>", 1)[0])
    if local:
        assert assets["vad"] == "/static/vendor/vad/" and "cdn.jsdelivr.net" not in html
    else:
        assert assets["vad"].startswith("https://cdn.jsdelivr.net/") and "/static/vendor/" not in html


def test_cache_headers(client):
    assert client.get("/static/style.css").headers["cache-control"] == "no-cache"
    assert "max-age=604800" in client.get("/static/icons/icon-512.png").headers["cache-control"]
    if pwa.vendor_ready():
        r = client.get("/static/vendor/ort/ort-wasm-simd-threaded.wasm")
        assert r.headers["content-type"] == "application/wasm" and "immutable" in r.headers["cache-control"]


def test_every_local_url_in_index_html_exists():
    import re

    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for url in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
        assert (STATIC / url.removeprefix("/static/")).exists(), url
    assert "/frontend/" not in html   # files are served under /static/


def test_logo_svg_is_valid_xml():
    import xml.dom.minidom

    xml.dom.minidom.parse(str(STATIC / "icons" / "logo.svg"))   # a "--" inside a comment breaks the image
