"""Login / hardening tests. No models: TestClient is used without `with`, so the lifespan (model loading) never runs."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from backend.core import security  # noqa: E402
from backend.core.config import settings  # noqa: E402
from backend.main import app  # noqa: E402


@pytest.fixture
def locked(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "correct horse")
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    security.login_limiter._hits.clear()
    return TestClient(app, follow_redirects=False)


def test_open_when_no_password(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "")
    c = TestClient(app)
    assert c.get("/healthz").json()["ok"] is True
    assert c.get("/api/config").json()["auth"] is False


def test_requires_login(locked):
    assert locked.get("/healthz").status_code == 200          # public probe
    assert locked.get("/health").status_code == 200           # the same, for Cloud Run
    assert locked.get("/api/config").status_code == 401        # API -> 401 JSON
    r = locked.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert locked.get("/static/style.css").status_code == 303
    with locked.websocket_connect("/ws") as ws, pytest.raises(WebSocketDisconnect) as e:
        ws.receive_text()   # accepted, then closed with 4401 so the page can redirect to /login
    assert e.value.code == 4401


def test_login_flow_and_cookie(locked):
    assert locked.post("/login", data={"password": "nope"}).status_code == 401
    r = locked.post("/login", data={"password": "correct horse"})
    assert r.status_code == 303
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert locked.get("/api/config").json()["auth"] is True    # cookie now stored in the client
    r = locked.post("/logout")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_login_rate_limit(locked):
    for _ in range(5):
        assert locked.post("/login", data={"password": "bad"}).status_code == 401
    assert locked.post("/login", data={"password": "correct horse"}).status_code == 429


def test_token_tamper_and_expiry(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "pw")
    monkeypatch.setattr(settings, "session_secret", "s")
    t = security.make_token()
    assert security.check_token(t)
    assert not security.check_token(t[:-1] + ("0" if t[-1] != "0" else "1"))
    assert not security.check_token("garbage")
    monkeypatch.setattr(settings, "session_secret", "rotated")   # rotating the secret logs everyone out
    assert not security.check_token(t)


def test_upload_cap_and_headers(locked, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    locked.post("/login", data={"password": "correct horse"})
    r = locked.post("/api/docs", files={"files": ("big.txt", b"x" * (2 * 1024 * 1024), "text/plain")})
    assert r.status_code == 413
    h = locked.get("/healthz").headers
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"


def test_websocket_foreign_origin_rejected(monkeypatch):
    monkeypatch.setattr(settings, "app_password", "")
    c = TestClient(app)
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect("/ws", headers={"origin": "https://evil.example"}):
            pass
    assert e.value.code == 4403
