"""App / PC tools that Gemini can call (backend/tools/app_control.py)."""
import pytest

from backend.core.config import settings
from backend.tools import app_control as actions


def test_ui_tools_return_browser_actions():
    assert actions.set_theme("dark")["ui_action"] == {"name": "set_theme", "args": {"mode": "dark"}}
    assert "error" in actions.set_theme("pink")
    assert actions.open_panel("settings")["ui_action"] == {"name": "open_panel", "args": {"panel": "settings"}}
    assert "error" in actions.open_panel("kitchen")
    assert actions.new_chat()["ui_action"] == {"name": "new_chat", "args": {}}
    assert actions.set_mute(True)["ui_action"]["args"] == {"muted": True}
    assert actions.voice_mode(False)["ui_action"]["args"] == {"open": False}


@pytest.mark.parametrize("site,url", [
    ("YouTube", "https://www.youtube.com"), ("youtube.com", "https://www.youtube.com"),
    ("the gmail website", "https://mail.google.com"), ("example.org", "https://example.org"),
])
def test_resolve_site(site, url):
    assert actions.resolve_site(site)[1] == url


def test_open_website_respects_allowlist(monkeypatch):
    assert actions.resolve_site("javascript:alert(1)") is None
    r = actions.open_website("my bank portal")                       # unknown name -> a Google search
    assert r["ui_action"]["args"]["url"].startswith("https://www.google.com/search?q=my+bank+portal")
    assert "error" in actions.open_website("example.org")            # not on ACTIONS_URL_ALLOWLIST
    monkeypatch.setattr(settings, "actions_url_allowlist", [*settings.actions_url_allowlist, "example.org"])
    assert actions.open_website("example.org")["url"] == "https://example.org"


def test_desktop_gate(monkeypatch):
    s = actions.settings
    monkeypatch.setattr(actions.sys, "platform", "win32")
    monkeypatch.setattr(s, "desktop_actions", "auto")
    monkeypatch.setattr(s, "host", "127.0.0.1")
    assert actions.desktop_enabled()
    monkeypatch.setattr(s, "host", "0.0.0.0")  # reachable from other machines -> never by default
    assert not actions.desktop_enabled()
    monkeypatch.setattr(s, "desktop_actions", "1")
    assert actions.desktop_enabled()
    monkeypatch.setattr(s, "desktop_actions", "0")
    monkeypatch.setattr(s, "host", "127.0.0.1")
    assert not actions.desktop_enabled()
    monkeypatch.setattr(actions.sys, "platform", "linux")
    monkeypatch.setattr(s, "desktop_actions", "1")
    assert not actions.desktop_enabled()


def test_desktop_tools_launch_fixed_programs(monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(actions, "_launch", launched.append)
    monkeypatch.setattr(actions, "NOTEPAD_DIR", tmp_path)
    assert actions._open_app("calculator")["name"] == "Calculator"
    assert "error" in actions._open_app("cmd")
    r = actions._write_in_notepad("buy milk & eggs", "shopping list")
    f = tmp_path / r["file"]
    assert f.read_text(encoding="utf-8").strip() == "buy milk & eggs"
    assert f.name.startswith("shopping-list-")
    assert launched == [["calc.exe"], ["notepad.exe", str(f)]]
    assert "error" in actions._write_in_notepad("  ")
