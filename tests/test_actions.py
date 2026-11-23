"""App / PC action tools (app/tools/actions.py) and their router checks + templates."""
import asyncio

import pytest

from app import router as R
from app.router_replies import render
from app.tools import actions


def sem(tool, args, text):
    ok, why, _ = asyncio.run(R.validate_semantics(tool, args, text))
    return ok, why


# -- tools ---------------------------------------------------------------------
def test_ui_tools_return_actions():
    assert actions.set_theme("dark")["ui_action"] == {"type": "theme", "mode": "dark"}
    assert "error" in actions.set_theme("pink")
    assert actions.open_panel("settings")["ui_action"] == {"type": "panel", "panel": "settings"}
    assert "error" in actions.open_panel("kitchen")
    assert actions.new_chat()["ui_action"] == {"type": "new_chat"}
    assert actions.set_mute(True)["ui_action"] == {"type": "mute", "muted": True}
    assert actions.voice_mode(False)["ui_action"] == {"type": "voice_mode", "open": False}


@pytest.mark.parametrize("site,url", [
    ("YouTube", "https://www.youtube.com"), ("youtube.com", "https://www.youtube.com"),
    ("the gmail website", "https://mail.google.com"), ("example.org", "https://example.org"),
])
def test_resolve_site(site, url):
    assert actions.resolve_site(site)[1] == url


def test_open_website_only_http_and_unknown_becomes_search():
    assert actions.resolve_site("javascript:alert(1)") is None
    r = actions.open_website("my bank portal")
    assert r["url"].startswith("https://www.google.com/search?q=my+bank+portal")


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


# -- router pre-check and checks ------------------------------------------------
@pytest.mark.parametrize("text", ["dark mode on karo", "open settings", "notepad kholo", "mute yourself",
                                  "YouTube kholo", "start a new chat", "open my notes"])
def test_precheck_accepts_app_commands(text):
    assert R.precheck(text) is None


@pytest.mark.parametrize("tool,args,text", [
    ("set_theme", {"mode": "dark"}, "dark mode on karo"),
    ("set_theme", {"mode": "light"}, "switch to light theme"),
    ("set_theme", {"mode": "dark"}, "डार्क मोड कर दो"),
    ("open_panel", {"panel": "settings"}, "open settings"),
    ("open_panel", {"panel": "notes"}, "open my notes"),
    ("open_panel", {"panel": "close"}, "close the panel"),
    ("new_chat", {}, "naya chat shuru karo"),
    ("set_mute", {"muted": True}, "mute your voice"),
    ("set_mute", {"muted": False}, "awaaz chalu karo"),
    ("voice_mode", {"open": True}, "open voice mode"),
    ("voice_mode", {"open": False}, "close voice mode"),
    ("open_website", {"site": "youtube"}, "YouTube kholo"),
    ("open_website", {"site": "youtube.com"}, "यूट्यूब खोलो"),
    ("open_app", {"app": "calculator"}, "open calculator"),
    ("write_in_notepad", {"text": "buy milk"}, "notepad mein likho buy milk"),
])
def test_action_checks_accept(tool, args, text):
    assert sem(tool, args, text) == (True, "")


@pytest.mark.parametrize("tool,args,text,why", [
    ("set_theme", {"mode": "light"}, "dark mode on karo", "theme_not_in_text"),
    ("open_panel", {"panel": "settings"}, "open windows settings", "panel_is_pc_settings"),
    ("open_panel", {"panel": "latency"}, "open my notes", "panel_not_in_text"),
    ("new_chat", {}, "open settings", "new_chat_not_in_text"),
    ("set_mute", {"muted": True}, "unmute please", "mute_mismatch"),
    ("voice_mode", {"open": True}, "close voice mode", "voice_mode_mismatch"),
    ("open_website", {"site": "netflix"}, "YouTube kholo", "site_not_in_text"),
    ("open_app", {"app": "paint"}, "open calculator", "app_not_in_text"),
    ("write_in_notepad", {"text": "buy eggs tomorrow evening"}, "notepad mein likho buy milk", "notepad_text_not_in_text"),
    ("write_in_notepad", {"text": "buy milk"}, "note karo buy milk", "notepad_not_in_text"),
])
def test_action_checks_reject(tool, args, text, why):
    assert sem(tool, args, text) == (False, why)


def test_dark_outside_is_not_a_theme_command():
    # "dark" alone (no mode/theme) must not switch the theme
    assert sem("set_theme", {"mode": "dark"}, "it's dark outside, will it rain?") == (False, "theme_word_missing")
    assert "app" not in R.cue_groups("it's dark outside, will it rain?")


# -- templates -------------------------------------------------------------------
def test_templates():
    assert render("set_theme", {}, actions.set_theme("dark"), "en")[0] == "Dark mode on."
    assert render("set_theme", {}, actions.set_theme("dark"), "hi")[0] == "डार्क मोड चालू कर दिया।"
    assert render("open_website", {}, actions.open_website("youtube"), "en")[1] == "Opening YouTube."
    assert render("open_panel", {}, actions.open_panel("settings"), "hi")[0] == "सेटिंग्स खोल दिए।"
    shown, spoken = render("write_in_notepad", {"text": "buy milk"}, {"ok": True, "file": "x.txt"}, "en")
    assert "buy milk" in shown and "buy milk" not in spoken
    assert render("set_mute", {}, actions.set_mute(False), "en")[0] == "Voice replies are back on."
