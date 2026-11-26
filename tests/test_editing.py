"""Edit / delete / export: notes, reminders, messages and chats (REST + the WebSocket "edit" message)."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend import storage
from backend.core.config import settings
from backend.ws import session


@pytest.fixture
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.storage.conversations import ConversationStore
    from backend.storage.store import Store

    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "enable_function_actions", False)
    cs = ConversationStore(tmp_path / "c.db", settings.timezone)
    st = Store(tmp_path / "s.db")
    monkeypatch.setattr(storage, "chats", cs)
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(session.tts, "synth", lambda *a, **k: None)
    calls = []

    async def fake_respond(conv, text, **kw):
        calls.append(text)
        yield {"type": "text", "text": f"reply to {text}"}
    monkeypatch.setattr(session.agent, "respond", fake_respond)
    return TestClient(main.app), cs, calls


def future(hours=2):
    return (datetime.now(ZoneInfo(settings.timezone)) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M")


def test_notes_add_edit_delete(client):
    c, _, _ = client
    n = c.post("/api/notes", json={"text": "  buy milk "}).json()
    assert n["text"] == "buy milk"
    assert c.patch(f"/api/notes/{n['id']}", json={"text": "buy milk and bread"}).json()["text"] == "buy milk and bread"
    assert c.get("/api/notes").json()["notes"][0]["text"] == "buy milk and bread"
    assert c.post("/api/notes", json={"text": " "}).status_code == 400
    assert c.patch("/api/notes/999", json={"text": "x"}).status_code == 404
    assert c.delete(f"/api/notes/{n['id']}").status_code == 200
    assert c.get("/api/notes").json()["notes"] == []


def test_reminders_add_edit_cancel(client):
    c, _, _ = client
    r = c.post("/api/reminders", json={"text": "call mom", "due_at": future()}).json()
    assert r["text"] == "call mom" and r["status"] == "pending"
    assert "+05:30" in r["due_at"]                                   # stored in the user's time zone
    r2 = c.patch(f"/api/reminders/{r['id']}", json={"text": "call dad", "due_at": future(5)}).json()
    assert r2["text"] == "call dad" and r2["due_at"] > r["due_at"]
    assert c.post("/api/reminders", json={"text": "x", "due_at": "2020-01-01T10:00"}).status_code == 400  # past
    assert c.post("/api/reminders", json={"text": "x", "due_at": "tomorrow-ish"}).status_code == 400
    assert c.post("/api/reminders", json={"text": "", "due_at": future()}).status_code == 400
    assert c.delete(f"/api/reminders/{r['id']}").status_code == 200
    assert c.patch(f"/api/reminders/{r['id']}", json={"text": "y"}).status_code == 404   # cancelled: not editable


def test_delete_message_and_export(client):
    c, cs, _ = client
    conv = cs.create("Trip plan")
    u1 = cs.add_message(conv["id"], "user", "first question")
    a1 = cs.add_message(conv["id"], "assistant", "first answer")
    u2 = cs.add_message(conv["id"], "user", "second question")
    a2 = cs.add_message(conv["id"], "assistant", "second answer")
    md = c.get(f"/api/conversations/{conv['id']}/export")
    assert md.status_code == 200 and "Trip plan.md" in md.headers["content-disposition"]
    assert "**You**" in md.text and "second answer" in md.text
    # deleting your message also removes its reply
    assert c.delete(f"/api/conversations/{conv['id']}/messages/{u1['id']}").json()["deleted"] == [u1["id"], a1["id"]]
    # deleting a reply removes only the reply
    assert c.delete(f"/api/conversations/{conv['id']}/messages/{a2['id']}").json()["deleted"] == [a2["id"]]
    assert [m["text"] for m in cs.messages(conv["id"])] == ["second question"]
    assert c.delete(f"/api/conversations/{conv['id']}/messages/{u2['id'] + 99}").status_code == 404
    assert c.get("/api/conversations/nope/export").status_code == 404


def test_edit_and_resend_replaces_the_rest(client):
    c, cs, calls = client
    with c.websocket_connect("/ws") as ws:
        ws.receive_text()  # hello

        def turn(msg):
            ws.send_text(json.dumps(msg))
            events = []
            while True:
                m = json.loads(ws.receive_text())
                events.append(m)
                if m["type"] == "assistant_done":
                    return events
        ev = turn({"type": "text", "text": "weather in pune"})
        cid = ev[-1]["conversation_id"]
        first_user = next(e for e in ev if e["type"] == "transcript")["message_id"]
        turn({"type": "text", "text": "and mumbai?"})
        assert len(cs.messages(cid)) == 4
        ev = turn({"type": "edit", "message_id": first_user, "text": "weather in delhi"})
        assert next(e for e in ev if e["type"] == "transcript")["text"] == "weather in delhi"
    texts = [m["text"] for m in cs.messages(cid)]
    assert texts == ["weather in delhi", "reply to weather in delhi"]      # the old turns are gone
    assert calls[-1] == "weather in delhi"


def test_pinned_notes_come_first(client):
    c, _, _ = client
    a = c.post("/api/notes", json={"text": "first"}).json()
    c.post("/api/notes", json={"text": "second"})
    assert c.patch(f"/api/notes/{a['id']}", json={"pinned": True}).json()["pinned"] == 1
    assert [n["text"] for n in c.get("/api/notes").json()["notes"]] == ["first", "second"]
    assert c.patch(f"/api/notes/{a['id']}", json={"pinned": False}).json()["text"] == "first"   # text untouched
    assert [n["text"] for n in c.get("/api/notes").json()["notes"]] == ["second", "first"]
