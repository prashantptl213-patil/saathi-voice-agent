"""End to end over the WebSocket, with a fake FunctionGemma and a test client playing the browser executor."""
import json

import pytest

from backend import storage
from backend.actions import engine as E
from backend.core.config import settings
from backend.ws import session


def call(name, body=""):
    return f"<start_function_call>call:{name}{{{body}}}<end_function_call>"


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.storage.conversations import ConversationStore
    from backend.storage.store import Store

    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "enable_function_actions", True)
    monkeypatch.setattr(E.engine, "status", "ready")
    monkeypatch.setattr(storage, "chats", ConversationStore(tmp_path / "c.db", settings.timezone))
    monkeypatch.setattr(storage, "db", Store(tmp_path / "s.db"))
    monkeypatch.setattr(session.tts, "synth", lambda *a, **k: None)
    gemini_calls = []

    async def fake_respond(conv, text, **kw):
        gemini_calls.append(text)
        yield {"type": "text", "text": "Here is a joke from Gemini."}
    monkeypatch.setattr(session.agent, "respond", fake_respond)
    return TestClient(main.app), main, gemini_calls


def model_says(monkeypatch, raw):
    monkeypatch.setattr(E.engine, "generate_text", lambda text: (raw, 12))


def turn(ws, text, browser=None):
    """Send a text turn; answer every ui_action like the browser executor would (browser(name, args) -> dict)."""
    ws.send_text(json.dumps({"type": "text", "text": text}))
    events = []
    while True:
        m = json.loads(ws.receive_text())
        events.append(m)
        if m["type"] == "ui_action" and m.get("id") and browser:
            ws.send_text(json.dumps({"type": "action_result", "id": m["id"], **browser(m["name"], m["args"])}))
        if m["type"] == "assistant_done":
            return events


def reply(events):
    return "".join(e["text"] for e in events if e["type"] == "assistant_delta")


def ok(name, args):
    return {"status": "ok"}


def test_switch_to_dark_mode_runs_set_theme(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    model_says(monkeypatch, call("set_theme", "mode:<escape>dark<escape>"))
    seen = []
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()  # hello
        ev = turn(ws, "switch to dark mode", lambda n, a: seen.append((n, a)) or {"status": "ok"})
    assert seen == [("set_theme", {"mode": "dark"})]                  # the browser executed it
    assert reply(ev) == "Dark mode on." and ev[-1]["route"] == "local" and not gemini_calls
    chip = next(e for e in ev if e["type"] == "tool_result")
    assert chip["name"] == "set_theme" and chip["status"] == "ok"


def test_local_note_then_gemini_keeps_history(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    model_says(monkeypatch, call("add_note", "text:<escape>doodh lana hai<escape>"))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "note karo doodh lana hai")
        assert reply(ev).startswith("नोट सेव कर दिया")                    # Hinglish in -> Devanagari reply
        assert storage.db.list_notes()[0]["text"] == "doodh lana hai" and not gemini_calls
        ev = turn(ws, "Tell me a joke")                                  # no action words -> Gemini, unchanged
        assert ev[-1].get("route") is None and gemini_calls == ["Tell me a joke"]
        s = next(iter(session.sessions))
        assert [c.role for c in s.conv.contents][:2] == ["user", "model"]   # local turn is in Gemini's context


def test_submit_needs_confirmation(app_client, monkeypatch):
    client, main, _ = app_client
    model_says(monkeypatch, call("submit_form", "form_name:<escape>message<escape>"))
    seen = []
    browser = lambda n, a: seen.append(n) or {"status": "ok"}  # noqa: E731
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "submit the message form", browser)
        assert "Say yes or no" in reply(ev) and seen == []             # held, not run
        ev = turn(ws, "yes", browser)
        assert seen == ["submit_form"] and reply(ev) == "Submitted."
        ev = turn(ws, "submit the message form", browser)
        ev = turn(ws, "no", browser)
        assert seen == ["submit_form"] and reply(ev) == "Okay, I won't."


def test_ambiguous_element_asks_which(app_client, monkeypatch):
    client, main, _ = app_client
    model_says(monkeypatch, call("click_element", "label:<escape>save<escape>"))
    clicked = []

    def browser(name, args):
        if args["label"] == "save":
            return {"status": "ambiguous", "options": ["Save draft", "Save and send"]}
        clicked.append(args["label"])
        return {"status": "ok"}
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "click save", browser)
        assert reply(ev) == "I found “Save draft” and “Save and send”. Which one?"
        ev = turn(ws, "the second one", browser)
        assert clicked == ["Save and send"] and reply(ev) == "Clicked Save and send."


def test_missing_value_is_asked_for(app_client, monkeypatch):
    client, main, _ = app_client
    model_says(monkeypatch, call("fill_field", "field_name:<escape>email<escape>"))
    filled = []
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "fill the email field")
        assert reply(ev) == "What should I type?"
        ev = turn(ws, "x@y.com", lambda n, a: filled.append(a) or {"status": "ok"})
        assert filled == [{"field_name": "email", "value": "x@y.com"}] and reply(ev) == "Filled in email."


def test_not_found_and_no_browser_answer(app_client, monkeypatch):
    client, main, _ = app_client
    monkeypatch.setattr(settings, "actions_result_timeout_s", 0.2)
    model_says(monkeypatch, call("click_element", "label:<escape>pay now<escape>"))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "click pay now", lambda n, a: {"status": "not_found"})
        assert reply(ev) == "I couldn't find “pay now” on this page."
        ev = turn(ws, "click pay now")                                  # an old page that never answers
        assert reply(ev) == "Sorry, I couldn't do that."


def test_escalate_and_summarize_go_to_gemini(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        model_says(monkeypatch, call("escalate_to_cloud_model", "query:<escape>x<escape>"))
        turn(ws, "click the thing that explains quantum physics")
        assert gemini_calls[-1] == "click the thing that explains quantum physics"
        model_says(monkeypatch, call("summarize_page"))
        turn(ws, "summarize this page", lambda n, a: {"status": "ok", "text": "Saathi is a voice assistant."})
        assert gemini_calls[-1].endswith("Saathi is a voice assistant.")


def test_gemini_app_tool_reaches_the_browser(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    model_says(monkeypatch, "")

    async def gemini_with_tool(conv, text, **kw):
        from backend.tools import registry
        yield {"type": "tool", "call": 0, "name": "open_website", "args": {"site": "youtube"}}
        yield {"type": "tool_result", "call": 0, "name": "open_website",
               "result": await registry.call("open_website", {"site": "youtube"})}
        yield {"type": "text", "text": "Opening YouTube."}
    monkeypatch.setattr(session.agent, "respond", gemini_with_tool)
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "can you put on some youtube for me")
    ui = [e for e in ev if e["type"] == "ui_action"]
    assert ui[0]["name"] == "open_url" and ui[0]["args"]["url"] == "https://www.youtube.com" and ui[0]["id"] is None


def test_actions_off_by_default_keeps_gemini_path(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    monkeypatch.setattr(settings, "enable_function_actions", False)
    monkeypatch.setattr(E.engine, "generate_text", lambda t: pytest.fail("model must not run when disabled"))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = turn(ws, "switch to dark mode")
    assert gemini_calls == ["switch to dark mode"] and ev[-1].get("route") is None
