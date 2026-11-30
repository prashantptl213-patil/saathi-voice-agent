"""Memory, repeating reminders, push notifications and personalities."""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend import storage
from backend.core.config import settings
from backend.services import reminders
from backend.storage.store import Store, next_due

TZ = ZoneInfo("Asia/Kolkata")


# -- repeating reminders --------------------------------------------------------------------------------
def test_next_due():
    fri = datetime(2026, 11, 27, 9, 0, tzinfo=TZ)                          # a Friday
    assert next_due(fri, "daily", fri) == fri + timedelta(days=1)
    assert next_due(fri, "weekdays", fri).weekday() == 0                     # Friday -> Monday
    assert next_due(fri, "weekly", fri) == fri + timedelta(days=7)
    jan31 = datetime(2026, 1, 31, 8, 0, tzinfo=TZ)
    assert next_due(jan31, "monthly", jan31).date().isoformat() == "2026-02-28"   # clamps to the month's end
    # missed several days (server was off): jumps to the next time after now, not one step
    assert next_due(fri, "daily", fri + timedelta(days=3, hours=1)) == fri + timedelta(days=4)
    with pytest.raises(ValueError):
        next_due(fri, "yearly", fri)


@pytest.fixture
def st(monkeypatch, tmp_path):

    s = Store(tmp_path / "s.db")
    monkeypatch.setattr(storage, "db", s)
    return s


def test_repeating_reminder_stays_pending(st):
    now = datetime.now(TZ)
    daily = st.add_reminder("water the plants", now - timedelta(minutes=1), now, "daily")
    once = st.add_reminder("call mom", now - timedelta(minutes=1), now)
    assert {r["id"] for r in st.pop_due_reminders(now)} == {daily, once}
    pending = {r["id"]: r for r in st.list_reminders()}
    assert once not in pending and pending[daily]["repeat"] == "daily"
    assert datetime.fromisoformat(pending[daily]["due_at"]) > now
    with pytest.raises(ValueError):
        st.add_reminder("x", now, now, "hourly")


def test_old_database_gets_the_repeat_column(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due_at TEXT NOT NULL, "
                "created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending')")
    con.commit()
    con.close()
    s = Store(db)
    s.add_reminder("x", datetime.now(TZ), datetime.now(TZ), "weekly")
    assert s.list_reminders()[0]["repeat"] == "weekly"


def test_reminder_tool_repeat(st):
    from backend.tools.builtin import add_reminder

    r = add_reminder("stand-up call", minutes_from_now=30, repeat="weekdays")
    assert r["repeat"] == "weekdays" and st.get_reminder(r["id"])["repeat"] == "weekdays"
    assert add_reminder("x", minutes_from_now=30, repeat="every blue moon")["repeat"] == ""


# -- memory -----------------------------------------------------------------------------------------------
def test_memory_tools_and_prompt(st):
    from backend.agent.llm import PROMPT_OPTS, system_prompt
    from backend.agent.memory import forget, memory_block, remember

    assert memory_block() == ""
    assert remember("Is vegetarian.")["remembered"] == "Is vegetarian"
    remember("Sister's birthday is 12 March")
    assert remember("is vegetarian")["total"] == 2                         # no duplicates
    assert "- Is vegetarian" in memory_block() and "12 March" in memory_block()
    PROMPT_OPTS.set({"persona": "didi", "memory": True})
    p = system_prompt("hi")
    assert "Is vegetarian" in p and "Didi" in p
    PROMPT_OPTS.set({"persona": "professional", "memory": False})
    p = system_prompt("en")
    assert "Is vegetarian" not in p and "businesslike" in p
    PROMPT_OPTS.set(None)
    assert "Is vegetarian" in system_prompt("en")                          # defaults: friendly, memory on
    assert forget("vegetarian")["forgotten"] == ["Is vegetarian"]
    assert forget("pizza")["forgotten"] == []
    assert [m["text"] for m in st.memories()] == ["Sister's birthday is 12 March"]


# -- REST -----------------------------------------------------------------------------------------------
@pytest.fixture
def client(st, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setattr(settings, "app_password", "")
    return TestClient(main.app)


def test_memory_and_reminder_api(client, st):
    m = client.post("/api/memories", json={"text": "Works at a bank"}).json()
    assert client.patch(f"/api/memories/{m['id']}", json={"text": "Works at a hospital"}).status_code == 200
    assert [x["text"] for x in client.get("/api/memories").json()["memories"]] == ["Works at a hospital"]
    assert client.post("/api/memories", json={"text": ""}).status_code == 400
    assert client.delete(f"/api/memories/{m['id']}").status_code == 200
    due = (datetime.now(TZ) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/api/reminders", json={"text": "gym", "due_at": due, "repeat": "daily"}).json()
    assert r["repeat"] == "daily"
    assert client.patch(f"/api/reminders/{r['id']}", json={"repeat": "weekly"}).json()["repeat"] == "weekly"
    assert client.post("/api/reminders", json={"text": "x", "due_at": due, "repeat": "hourly"}).status_code == 400
    snoozed = client.post(f"/api/reminders/{r['id']}/snooze", json={"minutes": 10}).json()
    assert snoozed["text"] == "gym" and snoozed["repeat"] == "" and snoozed["id"] != r["id"]
    assert client.post("/api/reminders/999/snooze").status_code == 404


# -- push -------------------------------------------------------------------------------------------------
SUB = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "BPk", "auth": "xyz"}}


def test_push_keys_subscribe_and_send(client, st, monkeypatch):
    from backend.services import push

    if not push.available():
        pytest.skip("pywebpush not installed")
    k1 = client.get("/api/push/key").json()
    assert k1["available"] and len(k1["key"]) > 80
    assert client.get("/api/push/key").json()["key"] == k1["key"]             # made once, then reused
    assert client.post("/api/push/test").status_code == 400                    # nobody subscribed yet
    assert client.post("/api/push/subscribe", json={"endpoint": "http://insecure"}).status_code == 400
    assert client.post("/api/push/subscribe", json=SUB).json() == {"subscribed": True}
    client.post("/api/push/subscribe", json={**SUB, "endpoint": "https://push.example.com/gone"})

    import pywebpush
    sent = []

    class Resp:
        status_code = 410

    def fake_webpush(info, data, **kw):
        if info["endpoint"].endswith("/gone"):
            raise pywebpush.WebPushException("gone", response=Resp())
        sent.append((info["endpoint"], data, kw["vapid_claims"]))
    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)
    assert client.post("/api/push/test").json() == {"sent": 1, "dropped": 1, "failed": 0}
    assert [s["endpoint"] for s in st.push_subs()] == [SUB["endpoint"]]       # the expired one was removed
    assert sent[0][2]["sub"].startswith("mailto:")
    assert client.post("/api/push/unsubscribe", json={"endpoint": SUB["endpoint"]}).json() == {"removed": True}


def test_due_reminder_is_pushed_when_no_tab_is_open(client, st, monkeypatch):
    from backend.services import push

    if not push.available():
        pytest.skip("pywebpush not installed")
    client.post("/api/push/subscribe", json=SUB)
    now = datetime.now(TZ)
    rid = st.add_reminder("take medicine", now - timedelta(seconds=5), now)
    payloads = []
    monkeypatch.setattr(push, "send", lambda payload, ttl=3600: payloads.append(payload) or {"sent": 1})
    monkeypatch.setattr(reminders, "sessions", set())
    asyncio.run(reminders.check_reminders())
    assert payloads == [{"kind": "reminder", "title": "⏰ Reminder", "body": "take medicine", "id": rid,
                         "text": "take medicine", "tag": f"reminder-{rid}"}]
    assert st.list_reminders() == []                                           # rang once, marked done


def test_phone_app_marks_a_reminder_rung(client, st):
    now = datetime.now(TZ)
    once = st.add_reminder("call mom", now + timedelta(seconds=30), now)          # phone clock slightly ahead
    daily = st.add_reminder("walk", now - timedelta(seconds=5), now, "daily")
    later = st.add_reminder("later", now + timedelta(hours=3), now)
    assert client.post(f"/api/reminders/{once}/rung").json()["rung"] is True
    r = client.post(f"/api/reminders/{daily}/rung").json()
    assert r["rung"] and datetime.fromisoformat(r["reminder"]["due_at"]) > now      # moved to tomorrow
    assert client.post(f"/api/reminders/{later}/rung").json()["rung"] is False     # not due yet: untouched
    assert {x["id"] for x in st.list_reminders()} == {daily, later}
