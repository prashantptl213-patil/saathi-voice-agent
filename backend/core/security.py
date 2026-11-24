"""Login + hardening for public deployments.

Everything here is OFF when APP_PASSWORD is empty (local development with .\\run.ps1).

* Login: POST /login with the password -> a signed, HttpOnly session cookie.
  The cookie is "<expiry>.<nonce>.<hmac>" signed with SESSION_SECRET (stdlib hmac, no extra dependency).
  Changing APP_PASSWORD or SESSION_SECRET logs every device out.
* AuthMiddleware guards every HTTP route and the WebSocket, except a few public paths.
* Failed logins are rate-limited per client IP; WebSocket origins must match the host.
* SecurityHeadersMiddleware adds standard browser hardening headers.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse

from backend.core.config import settings

log = logging.getLogger("security")

COOKIE = "saathi_session"
PUBLIC_PATHS = {"/login", "/logout", "/healthz", "/favicon.ico", "/manifest.webmanifest", "/sw.js", "/offline.html"}
# Chrome fetches the manifest + icons without cookies; Android verifies /.well-known/assetlinks.json anonymously.
PUBLIC_PREFIXES = ("/static/icons/", "/.well-known/")


def auth_enabled() -> bool:
    return bool(settings.app_password)


def _secret() -> bytes:
    s = settings.session_secret or ("saathi-session:" + settings.app_password)
    return hashlib.sha256(s.encode()).digest()


def make_token(days: int | None = None) -> str:
    exp = int(time.time() + 86400 * (days or settings.session_days))
    body = f"{exp}.{secrets.token_urlsafe(12)}"
    sig = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def check_token(token: str | None) -> bool:
    if not token or token.count(".") != 2:
        return False
    exp, nonce, sig = token.split(".")
    good = hmac.new(_secret(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, good):
        return False
    try:
        return int(exp) > time.time()
    except ValueError:
        return False


def check_password(pw: str) -> bool:
    return bool(settings.app_password) and hmac.compare_digest(pw.encode(), settings.app_password.encode())


class RateLimiter:
    """Sliding window: at most `limit` events per `window` seconds per key."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        """Record one event. Returns False if the key is over the limit."""
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self._hits) > 10_000:  # don't let a scan fill memory
            self._hits.clear()
        return True

    def blocked(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits.get(key)
        while q and now - q[0] > self.window:
            q.popleft()
        return bool(q) and len(q) >= self.limit

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)


login_limiter = RateLimiter(limit=5, window=300)  # 5 wrong passwords per 5 minutes per IP


# ---------------------------------------------------------------------------
# ASGI helpers
# ---------------------------------------------------------------------------
def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def _cookie(scope) -> str | None:
    raw = _headers(scope).get("cookie")
    if not raw:
        return None
    c = SimpleCookie()
    try:
        c.load(raw)
    except Exception:  # noqa: BLE001
        return None
    m = c.get(COOKIE)
    return m.value if m else None


def client_ip(scope) -> str:
    c = scope.get("client")
    return c[0] if c else "?"


def is_https(scope) -> bool:
    return scope.get("scheme") in ("https", "wss") or _headers(scope).get("x-forwarded-proto") == "https"


def _origin_ok(scope) -> bool:
    """Block cross-site WebSocket hijacking: the page's Origin must be this host (or an allowed origin)."""
    h = _headers(scope)
    origin = h.get("origin")
    if not origin:
        return True  # non-browser clients (scripts) don't send Origin; they still need the cookie
    allowed = set(settings.allowed_origins)
    if origin in allowed:
        return True
    return urlparse(origin).netloc == h.get("host")


async def _send_json(send, status: int, obj: dict, extra: list | None = None) -> None:
    body = json.dumps(obj).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            *(extra or [])]})
    await send({"type": "http.response.body", "body": body})


async def _redirect(send, location: str) -> None:
    await send({"type": "http.response.start", "status": 303,
                "headers": [(b"location", location.encode()), (b"content-length", b"0")]})
    await send({"type": "http.response.body", "body": b""})


class AuthMiddleware:
    """Require the session cookie on every route except PUBLIC_PATHS (when APP_PASSWORD is set).

    Also enforces the upload size cap (Content-Length) for every request."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if scope["type"] == "http":
            cl = _headers(scope).get("content-length")
            if cl and cl.isdigit() and int(cl) > settings.max_upload_mb * 1024 * 1024:
                return await _send_json(send, 413, {"error": f"too large (max {settings.max_upload_mb} MB)"})
        if scope["type"] == "websocket" and not _origin_ok(scope):
            log.warning("websocket from foreign origin rejected: %s", _headers(scope).get("origin"))
            return await send({"type": "websocket.close", "code": 4403})
        if not auth_enabled() or path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)                 or check_token(_cookie(scope)):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            # accept, then close with 4401: a browser only sees custom close codes after the handshake,
            # and the page uses 4401 to go to /login instead of reconnecting forever
            if (await receive())["type"] == "websocket.connect":
                await send({"type": "websocket.accept"})
                await send({"type": "websocket.close", "code": 4401})
            return
        if path.startswith("/api/"):
            return await _send_json(send, 401, {"error": "login required"})
        return await _redirect(send, "/login")


class SecurityHeadersMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        https = is_https(scope)

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                h = list(msg.get("headers", []))
                h += [(b"x-content-type-options", b"nosniff"),
                      (b"x-frame-options", b"DENY"),
                      (b"referrer-policy", b"same-origin"),
                      (b"permissions-policy", b"microphone=(self), camera=(), geolocation=()"),
                      (b"content-security-policy", b"frame-ancestors 'none'; base-uri 'self'; object-src 'none'"),
                      (b"cross-origin-opener-policy", b"same-origin")]
                if https:
                    h.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                msg["headers"] = h
            await send(msg)

        await self.app(scope, receive, wrapped)


# ---------------------------------------------------------------------------
# login page + handlers (registered from main.py)
# ---------------------------------------------------------------------------
def login_page(error: str = "") -> str:
    name = html.escape(settings.assistant_name)
    err = f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{name} · Sign in</title>
<meta name="color-scheme" content="light dark"><meta name="robots" content="noindex">
<meta name="theme-color" content="#0f1115"><link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/static/icons/favicon-32.png" sizes="32x32"><link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">
<style>
:root{{--bg:#f6f7f9;--card:#fff;--fg:#14161a;--mut:#5b6270;--acc:#0f766e;--line:#dfe3e8;--err:#b42318}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1115;--card:#171a20;--fg:#e8eaee;--mut:#9aa3b2;--acc:#2dd4bf;--line:#2a2f38;--err:#f97066}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;padding:16px}}
form{{width:100%;max-width:360px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px}}
h1{{margin:0 0 4px;font-size:1.5rem}}p{{margin:0 0 20px;color:var(--mut)}}
label{{display:block;font-size:.9rem;margin-bottom:6px}}
input{{width:100%;padding:12px 14px;font-size:1rem;border:1px solid var(--line);border-radius:10px;background:transparent;color:inherit}}
input:focus{{outline:2px solid var(--acc);outline-offset:1px}}
button{{margin-top:16px;width:100%;padding:12px;font-size:1rem;font-weight:600;border:0;border-radius:10px;background:var(--acc);color:#fff;cursor:pointer}}
.err{{color:var(--err);margin:12px 0 0}}
</style></head><body>
<form method="post" action="/login" autocomplete="on">
<h1>{name}</h1><p>Sign in to continue.</p>
<label for="pw">Password</label>
<input id="pw" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit">Sign in</button>{err}
</form></body></html>"""


def parse_form(body: bytes) -> dict[str, str]:
    q = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
    return {k: v[0] for k, v in q.items()}
