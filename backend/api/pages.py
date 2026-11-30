"""Pages outside /api: the app itself, health probe, login."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from backend import __version__
from backend.api import pwa
from backend.core import security
from backend.core.config import settings

log = logging.getLogger("server")

router = APIRouter()


@router.get("/")
async def index():
    return await pwa.index_response()


@router.get("/healthz")
@router.get("/health")   # Cloud Run answers /healthz itself (a Google 404), so the app and checks use /health
async def healthz():
    """Liveness probe for Docker / Render / Cloud Run: 200 as soon as the server is up (models may still load)."""
    return {"ok": True, "version": __version__}


@router.get("/login", response_class=HTMLResponse)
async def login_form():
    if not security.auth_enabled():
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(security.login_page())


@router.post("/login")
async def login(request: Request):
    if not security.auth_enabled():
        return RedirectResponse("/", status_code=303)
    ip = security.client_ip(request.scope)
    if security.login_limiter.blocked(ip):
        return HTMLResponse(security.login_page("Too many attempts. Try again in a few minutes."), status_code=429)
    form = security.parse_form((await request.body())[:4096])
    if not security.check_password(form.get("password", "")):
        security.login_limiter.hit(ip)
        log.warning("failed login from %s", ip)
        return HTMLResponse(security.login_page("Wrong password."), status_code=401)
    security.login_limiter.reset(ip)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(security.COOKIE, security.make_token(), max_age=86400 * settings.session_days, httponly=True,
                    secure=security.is_https(request.scope), samesite="lax", path="/")
    return resp


@router.post("/logout")
async def logout():
    resp = RedirectResponse("/login" if security.auth_enabled() else "/", status_code=303)
    resp.delete_cookie(security.COOKIE, path="/")
    return resp
