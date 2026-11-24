"""Action tools: control the Saathi app (theme, panels, mute, new chat, voice mode, open a website) and, when the
server runs on your own Windows PC, open desktop apps or write text into Notepad.

App actions don't run on the server. The tool returns {"ok": true, "ui_action": {...}} and the server forwards
that to the browser as a `ui_action` WebSocket message (app/main.py), where static/js/main.js applies it.
So they work the same whether Gemini or FunctionGemma (app/actions) picked the tool.

Desktop actions (open_app, write_in_notepad) are only registered when DESKTOP_ACTIONS allows it. The default
`auto` turns them on only on Windows with the server bound to this machine (HOST=127.0.0.1/localhost), so a
deployed server (Cloud Run) or someone on your Wi-Fi can never open programs on your PC. Only a fixed list of
programs can start, without a shell, and user text only ever goes into a .txt file.
"""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime
from urllib.parse import quote_plus

from backend.core.config import settings
from backend.tools.registry import registry

# -- app (browser) actions ----------------------------------------------------
PANELS = ["notes", "documents", "settings", "latency", "chats"]
SITES = {  # spoken name -> (display name, url)
    "youtube": ("YouTube", "https://www.youtube.com"), "google": ("Google", "https://www.google.com"),
    "gmail": ("Gmail", "https://mail.google.com"), "maps": ("Google Maps", "https://maps.google.com"),
    "google maps": ("Google Maps", "https://maps.google.com"), "wikipedia": ("Wikipedia", "https://www.wikipedia.org"),
    "github": ("GitHub", "https://github.com"), "whatsapp": ("WhatsApp", "https://web.whatsapp.com"),
    "instagram": ("Instagram", "https://www.instagram.com"), "facebook": ("Facebook", "https://www.facebook.com"),
    "twitter": ("X", "https://x.com"), "x": ("X", "https://x.com"), "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "amazon": ("Amazon", "https://www.amazon.in"), "flipkart": ("Flipkart", "https://www.flipkart.com"),
    "netflix": ("Netflix", "https://www.netflix.com"), "hotstar": ("Hotstar", "https://www.hotstar.com"),
    "spotify": ("Spotify", "https://open.spotify.com"), "cricbuzz": ("Cricbuzz", "https://www.cricbuzz.com"),
    "espncricinfo": ("ESPNcricinfo", "https://www.espncricinfo.com"), "irctc": ("IRCTC", "https://www.irctc.co.in"),
    "reddit": ("Reddit", "https://www.reddit.com"), "news": ("Google News", "https://news.google.com"),
}
_DOMAIN = re.compile(r"^(https?://)?([a-z0-9-]+\.)+[a-z]{2,}(/\S*)?$", re.I)


def resolve_site(site: str) -> tuple[str, str] | None:
    """'YouTube' -> ('YouTube', 'https://www.youtube.com'); 'example.com' -> https://example.com. http(s) only."""
    s = (site or "").strip().lower().rstrip("/.")
    s = re.sub(r"^(the\s+)?", "", s)
    s = re.sub(r"\s+(website|site|app|web)$", "", s)
    if not s:
        return None
    key = re.sub(r"^(https?://)?(www\.)?", "", s).removesuffix(".com").removesuffix(".in")
    if key in SITES:
        return SITES[key]
    if _DOMAIN.match(s):
        url = s if s.startswith(("http://", "https://")) else f"https://{s}"
        return re.sub(r"^https?://(www\.)?", "", url).split("/")[0], url
    return None


def _ui(action: str, args: dict, **extra) -> dict:
    """The browser executor (static/js/actions/executor.js) runs `action` with `args`."""
    return {"ok": True, "ui_action": {"name": action, "args": args}, **extra}


@registry.register("Switch the app's colour theme: dark mode, light mode, or follow the system setting.",
                   {"mode": {"type": "string", "enum": ["dark", "light", "system"], "description": "Theme."}}, ["mode"])
def set_theme(mode: str) -> dict:
    if mode not in ("dark", "light", "system"):
        return {"error": f"unknown theme {mode!r}"}
    return _ui("set_theme", {"mode": mode}, mode=mode)


@registry.register("Open a panel of the app: notes (notes and reminders), documents, settings, latency, or chats "
                   "(the conversation list). Use close to close the panel.",
                   {"panel": {"type": "string", "enum": [*PANELS, "close"], "description": "Panel to open."}},
                   ["panel"])
def open_panel(panel: str) -> dict:
    if panel not in (*PANELS, "close"):
        return {"error": f"unknown panel {panel!r}"}
    return _ui("open_panel", {"panel": panel}, panel=panel)


@registry.register("Start a new, empty chat (conversation).")
def new_chat() -> dict:
    return _ui("new_chat", {})


@registry.register("Mute or unmute the assistant's spoken voice replies (muted = text only).",
                   {"muted": {"type": "boolean", "description": "true to mute, false to unmute."}}, ["muted"])
def set_mute(muted: bool) -> dict:
    return _ui("set_mute", {"muted": bool(muted)}, muted=bool(muted))


@registry.register("Open or close the full-screen voice mode.",
                   {"open": {"type": "boolean", "description": "true to open, false to close."}}, ["open"])
def voice_mode(open: bool) -> dict:  # noqa: A002 (the argument name the model sees)
    return _ui("voice_mode", {"open": bool(open)}, open=bool(open))


@registry.register("Open a website in a new browser tab, e.g. YouTube, Gmail, Wikipedia or a domain like example.com.",
                   {"site": {"type": "string", "description": "Website name or domain."}}, ["site"])
def open_website(site: str) -> dict:
    hit = resolve_site(site)
    if hit is None:  # unknown name: a web search for it is the most useful thing to open
        name, url = site.strip(), f"https://www.google.com/search?q={quote_plus(site.strip())}"
    else:
        name, url = hit
    from backend.actions.validator import url_allowed

    if not url_allowed(url):
        return {"error": f"{name} is not on the list of sites I may open (ACTIONS_URL_ALLOWLIST)"}
    return _ui("open_url", {"url": url, "name": name}, name=name, url=url)


# -- desktop actions (your own Windows PC only) --------------------------------
APPS = {  # enum value -> (display name, command). Fixed programs only; never a shell.
    "notepad": ("Notepad", ["notepad.exe"]),
    "calculator": ("Calculator", ["calc.exe"]),
    "paint": ("Paint", ["mspaint.exe"]),
    "file_explorer": ("File Explorer", ["explorer.exe"]),
    "windows_settings": ("Windows Settings", "ms-settings:"),
}
NOTEPAD_DIR = settings.db_path.parent / "notepad"
MAX_NOTEPAD_CHARS = 5000


def desktop_enabled() -> bool:
    mode = (settings.desktop_actions or "auto").lower()
    if mode in {"1", "true", "yes", "on"}:
        return sys.platform == "win32"
    if mode in {"0", "false", "no", "off"}:
        return False
    return sys.platform == "win32" and settings.host in {"127.0.0.1", "localhost", "::1"}


def _launch(cmd) -> None:
    if isinstance(cmd, str):  # a Windows URI such as ms-settings:
        import os

        os.startfile(cmd)  # noqa: S606 (fixed, built-in URI)
    else:
        subprocess.Popen(cmd, close_fds=True)  # noqa: S603 (fixed program list, no shell)


def _slug(title: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", title, flags=re.U).strip().replace(" ", "-")[:40]
    return s or "note"


def _open_app(app: str) -> dict:
    if app not in APPS:
        return {"error": f"unknown app {app!r}"}
    name, cmd = APPS[app]
    _launch(cmd)
    return {"ok": True, "app": app, "name": name}


def _write_in_notepad(text: str, title: str = "") -> dict:
    text = (text or "").strip()
    if not text:
        return {"error": "nothing to write"}
    NOTEPAD_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = NOTEPAD_DIR / f"{_slug(title)}-{stamp}.txt"
    path.write_text(text[:MAX_NOTEPAD_CHARS] + "\n", encoding="utf-8")
    _launch(["notepad.exe", str(path)])
    return {"ok": True, "file": path.name, "chars": min(len(text), MAX_NOTEPAD_CHARS)}


if desktop_enabled():
    registry.register(
        "Open a program on the user's computer: notepad, calculator, paint, file_explorer or windows_settings.",
        {"app": {"type": "string", "enum": list(APPS), "description": "Program to open."}}, ["app"],
        name="open_app")(_open_app)
    registry.register(
        "Open Notepad on the user's computer with the given text written in it (saved as a .txt file).",
        {"text": {"type": "string", "description": "Exact text to write, as the user said it."},
         "title": {"type": "string", "description": "Optional short file name."}}, ["text"],
        name="write_in_notepad")(_write_in_notepad)


__all__ = ["APPS", "PANELS", "SITES", "desktop_enabled", "resolve_site"]
