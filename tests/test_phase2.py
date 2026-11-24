"""Phase 2: instant voice commands, timers, lists and the morning brief."""
import asyncio
import json
from datetime import timedelta

import pytest

from backend import storage
from backend.agent.commands import match, parse_duration
from backend.core.config import settings
from backend.ws import session


# -- commands ------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,name", [
    ("ruko", "stop"), ("Stop!", "stop"), ("bas karo", "stop"), ("repeat that please", "repeat"), ("phir se bolo", "repeat"),
    ("louder", "volume_up"), ("awaaz badhao", "volume_up"), ("awaaz kam karo", "volume_down"), ("dheere bolo", "slower"),
    ("speak faster", "faster"), ("cancel the timer", "cancel_timer"), ("timer band karo", "cancel_timer"),
])
def test_quick_commands(text, name):
    c = match(text)
    assert c and c.name == name and c.quick


@pytest.mark.parametrize("text,secs,label", [
    ("5 minute ka timer lagao", 300, ""), ("set a timer for 1 hour 30 minutes", 5400, ""), ("timer for 90 seconds", 90, ""),
    ("do minute ka timer", 120, ""), ("set a 10 min timer for pasta", 600, "pasta"), ("timer for half an hour", 1800, ""),
])
def test_timer_commands(text, secs, label):
    c = match(text)
    assert c and c.name == "timer" and not c.quick and c.args == {"seconds": secs, "label": label}


@pytest.mark.parametrize("text", ["good morning", "Good morning Saathi!", "brief me", "what's my day like", "aaj ka plan batao"])
def test_brief_command(text):
    assert match(text).name == "brief"


@pytest.mark.parametrize("text", ["stop the music and tell me a joke", "what is a timer", "Tell me a joke",
                                  "good morning, what's the weather in delhi tomorrow and the news", "timer for 9 hours",
                                  "can you repeat the main points of my resume"])
def test_not_commands(text):
    assert match(text) is None


def test_parse_duration():
    assert parse_duration("2 hours 5 minutes 10 seconds") == 7510
    assert parse_duration("no numbers here") == 0


# -- lists ---------------------------------------------------------------------------------------
@pytest.fixture
def lists_store(monkeypatch, tmp_path):
    from backend.storage.store import Store
    from backend.tools import lists

    st = Store(tmp_path / "s.db")
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(storage, "db", st)
    return st, lists


def test_list_tools(lists_store):
    st, L = lists_store
    assert L.norm_list_name("My Shopping List") == "shopping" and L.norm_list_name("") == "shopping"
    assert L.norm_list_name("to-do list") == "to-do"
    assert L.split_items("bread, eggs and milk") == ["bread", "eggs", "milk"]
    assert L.split_items("doodh aur anda") == ["doodh", "anda"]
    r = L.add_to_list("bread, eggs and milk", "my shopping list")
    assert r["list"] == "shopping" and r["added"] == ["bread", "eggs", "milk"] and r["list_card"]["name"] == "shopping"
    assert L.add_to_list("Milk, butter")["already_there"] == ["Milk"]          # no duplicates (case-insensitive)
    r = L.check_off_item("milk")
    assert r["item"] == "milk" and "milk" not in r["open_items"]
    assert L.check_off_item("butter", remove=True)["removed"]
    assert L.show_list("shopping")["open_items"] == ["bread", "eggs"]
    assert "error" in L.check_off_item("caviar")
    assert L.show_list("packing")["exists"] is False
    assert [x["name"] for x in L.show_list()["lists"]] == ["shopping"]
    assert L.set_timer(minutes=5)["ui_action"] == {"name": "set_timer", "args": {"seconds": 300, "label": ""}}
    assert "error" in L.set_timer(minutes=600)
    assert L.fmt_duration(5400) == "1 hour and 30 minutes" and L.fmt_duration(90, "hi") == "1 मिनट 30 सेकंड"


def test_lists_api(lists_store, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    st, _ = lists_store
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(settings, "app_password", "")
    c = TestClient(main.app)
    lst = c.post("/api/lists", json={"name": "Groceries list"}).json()
    assert lst["name"] == "groceries"
    lst = c.post(f"/api/lists/{lst['id']}/items", json={"text": "rice, dal"}).json()
    assert [i["text"] for i in lst["items"]] == ["rice", "dal"]
    rice = lst["items"][0]["id"]
    lst = c.patch(f"/api/lists/{lst['id']}/items/{rice}", json={"done": True}).json()
    assert [i["done"] for i in lst["items"]] == [False, True]                    # done items sort last
    assert [i["text"] for i in c.post(f"/api/lists/{lst['id']}/clear-done").json()["items"]] == ["dal"]
    assert c.post(f"/api/lists/{lst['id']}/items", json={"text": " "}).status_code == 400
    assert c.delete(f"/api/lists/{lst['id']}").status_code == 200
    assert c.get("/api/lists").json()["lists"] == []
    assert c.delete("/api/lists/999").status_code == 404


# -- brief -------------------------------------------------------------------------------------------
def test_brief(lists_store, monkeypatch):
    from backend.agent import brief
    from backend.tools import builtin

    st, L = lists_store
    monkeypatch.setattr(storage, "db", st)
    now = builtin.now_local()

    async def fake_call(name, args):
        return {"place": "Bengaluru, Karnataka, India", "now": {"condition": "clear sky", "temp_c": 22.4},
                "forecast": [{"max_c": 29, "min_c": 18, "rain_chance_pct": 10}]}
    monkeypatch.setattr(brief.registry, "call", fake_call)
    later = now + timedelta(minutes=30)
    if later.date() == now.date():
        st.add_reminder("call mom", later, now)
    st.add_reminder("dentist", now + timedelta(days=2), now)                    # not today
    L.add_to_list("bread, eggs")
    b = asyncio.run(brief.build_brief())
    assert b["weather"]["place"] == "Bengaluru" and b["weather"]["temp"] == 22
    assert [r["text"] for r in b["reminders"]] == (["call mom"] if later.date() == now.date() else [])
    assert b["lists"] == [{"name": "shopping", "open": ["bread", "eggs"]}]
    en = brief.render_brief(b, "en")[0]
    assert "In Bengaluru it's 22 degrees and clear sky, up to 29 today" in en and "shopping list has 2 items" in en
    hi = brief.render_brief(b, "hi")[0]
    assert "Bengaluru में अभी 22 डिग्री है" in hi and "शुभ हो" in hi


# -- over the WebSocket ------------------------------------------------------------------------------
@pytest.fixture
def ws_app(monkeypatch, tmp_path, lists_store):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.agent import brief
    from backend.storage.conversations import ConversationStore

    st, _ = lists_store
    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "enable_function_actions", False)
    monkeypatch.setattr(storage, "chats", ConversationStore(tmp_path / "c.db", settings.timezone))
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(storage, "db", st)
    monkeypatch.setattr(session.tts, "synth", lambda *a, **k: None)

    async def no_weather(name, args):
        return {"error": "offline"}
    monkeypatch.setattr(brief.registry, "call", no_weather)
    calls = []

    async def gemini(conv, text, **kw):
        calls.append(text)
        yield {"type": "text", "text": "Gemini here."}
    monkeypatch.setattr(session.agent, "respond", gemini)
    return TestClient(main.app), main, calls


def _send(ws, text, until):
    ws.send_text(json.dumps({"type": "text", "text": text}))
    events = []
    while True:
        m = json.loads(ws.receive_text())
        events.append(m)
        if until(m):
            return events


def test_quick_command_is_instant_and_not_saved(ws_app):
    client, main, calls = ws_app
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = _send(ws, "louder please", lambda m: m["type"] == "status" and m["state"] == "idle")
        cmd = next(e for e in ev if e["type"] == "command")
        assert cmd["name"] == "volume_up" and cmd["label"] == "Louder"
        assert not any(e["type"] == "transcript" for e in ev) and not calls     # no chat bubble, no Gemini
        ev = _send(ws, "awaaz kam karo", lambda m: m["type"] == "status" and m["state"] == "idle")
        assert next(e for e in ev if e["type"] == "command")["label"] == "आवाज़ कम की"
    assert storage.chats.list() == []                                            # nothing saved


def test_timer_and_brief_turns(ws_app):
    client, main, calls = ws_app
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ev = _send(ws, "5 minute ka timer lagao", lambda m: m["type"] == "assistant_done")
        ui = next(e for e in ev if e["type"] == "ui_action")
        assert ui["name"] == "set_timer" and ui["args"]["seconds"] == 300
        assert next(e for e in ev if e["type"] == "tool_result")["card"]["kind"] == "timer"
        assert "".join(e["text"] for e in ev if e["type"] == "assistant_delta") == "5 मिनट का टाइमर लगा दिया।"
        ev = _send(ws, "Good morning", lambda m: m["type"] == "assistant_done")
        card = next(e for e in ev if e["type"] == "tool_result")["card"]
        assert card["kind"] == "brief" and card["weather"] is None            # weather offline: the brief still works
        assert "".join(e["text"] for e in ev if e["type"] == "assistant_delta").startswith("Good")
        assert ev[-1]["route"] == "local" and not calls
