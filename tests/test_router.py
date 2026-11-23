"""Local action router (FunctionGemma): parsing, pre-check, validation, fallback, templates, pipeline.

No model is loaded: the model's raw output is faked, so these tests run in CI without downloads."""
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import router as R  # noqa: E402
from app.config import settings  # noqa: E402
from app.router_replies import render, when_en, when_hi  # noqa: E402
from app.tools.registry import registry  # noqa: E402

TZ = ZoneInfo("Asia/Kolkata")


def call(name, body=""):
    return f"<start_function_call>call:{name}{{{body}}}<end_function_call>"


# -- parser -------------------------------------------------------------------
def test_parse_types_and_escapes():
    raw = call("add_reminder", "text:<escape>call mom, then {dad}<escape>,minutes_from_now:30,loud:true,"
                               "tags:[<escape>a<escape>,2],opt:{x:1.5}")
    assert R.parse_calls(raw) == [("add_reminder", {"text": "call mom, then {dad}", "minutes_from_now": 30,
                                                    "loud": True, "tags": ["a", 2], "opt": {"x": 1.5}})]
    assert R.parse_calls(call("list_notes")) == [("list_notes", {})]
    assert R.parse_calls("Sorry, I can't help with that.") == []
    two = call("get_weather", "location:<escape>Pune<escape>") + call("list_notes")
    assert [n for n, _ in R.parse_calls(two)] == ["get_weather", "list_notes"]
    # end token missing (generation stopped at <end_function_call>) still parses
    assert R.parse_calls("<start_function_call>call:list_reminders{}") == [("list_reminders", {})]


@pytest.mark.parametrize("bad", ["<start_function_call>call:add_note{text:<escape>oops}",
                                 "<start_function_call>call:add_note{text <escape>x<escape>}"])
def test_parse_errors(bad):
    with pytest.raises(R.ParseError):
        R.parse_calls(bad)


# -- pre-check ------------------------------------------------------------------
@pytest.mark.parametrize("text,reason", [
    ("Tell me a joke", "no_action_words"),
    ("Search my documents for the rent agreement", "documents"),
    ("latest news about the weather in Delhi", "web"),
    ("why is it raining so much", "reasoning"),
    ("note this down and then remind me at 5", "multi_step"),
    ("note karo milk aur reminder lagao 5 baje cricket match ka", "multi_step"),
    ("weather " * 40, "too_long"),
])
def test_precheck_rejects(text, reason):
    assert R.precheck(text) == reason


@pytest.mark.parametrize("text", ["note karo doodh lana hai", "remind me at 6 pm to call mom",
                                  "kal Bangalore ka mausam kaisa rahega", "abhi kitne baje hain", "IPL score",
                                  "मेरे लिए नोट लिखो"])
def test_precheck_accepts(text):
    assert R.precheck(text) is None


# -- schema + meaning checks -------------------------------------------------------
def test_validate_schema():
    tool = registry.tools["add_reminder"]
    assert R.validate_schema(tool, {"text": "x", "minutes_from_now": "10"}) == ({"text": "x", "minutes_from_now": 10.0}, "")
    assert R.validate_schema(tool, {"minutes_from_now": 5})[1] == "missing:text"
    assert R.validate_schema(tool, {"text": "x", "colour": "red"})[1] == "unknown_arg:colour"
    assert R.validate_schema(registry.tools["cancel_reminder"], {"reminder_id": "2.5"})[1] == "bad_type:reminder_id"
    assert R.validate_schema(registry.tools["cancel_reminder"], {"reminder_id": "3"})[0] == {"reminder_id": 3}


def test_grounding():
    assert R.grounded("doodh lana hai", "note karo doodh lana hai")
    assert not R.grounded("Save milk for sale.", "Save a note: buy milk tomorrow")   # real base-model output
    assert R._city_grounded("Bengaluru", "kal bangalore ka mausam")                  # alias
    assert not R._city_grounded("London", "mausam kaisa hai")


def run(coro):
    return asyncio.run(coro)


def test_semantics_reminder():
    now = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
    ok, why, extra = run(R.validate_semantics("add_reminder", {"text": "drink water", "minutes_from_now": 10.0},
                                              "remind me in 10 minutes to drink water", now))
    assert ok and extra["due"] == now + timedelta(minutes=10)
    assert run(R.validate_semantics("add_reminder", {"text": "drink water", "minutes_from_now": -5.0},
                                    "remind me to drink water", now))[1] == "bad_minutes"
    assert run(R.validate_semantics("add_reminder", {"text": "drink water", "remind_at": "kal subah"},
                                    "kal subah drink water yaad dilana", now))[1] == "unparseable_time"
    assert run(R.validate_semantics("add_reminder", {"text": "Reminder, spoken aloud when due.", "minutes_from_now": 10.0},
                                    "remind me in 10 minutes to drink water", now))[1] == "reminder_text_not_in_text"
    assert run(R.validate_semantics("add_reminder", {"text": "x y z", "minutes_from_now": 5.0, "remind_at": "18:00"},
                                    "x y z", now))[1] == "ambiguous_time"
    past = (datetime.now(TZ) - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    assert run(R.validate_semantics("add_reminder", {"text": "call mom", "remind_at": past},
                                    "remind me to call mom"))[1] == "time_not_in_future"


def test_semantics_weather_and_ids(monkeypatch):
    from app.tools import builtin

    async def fake_geocode(client, loc):
        return {"name": "Pune", "latitude": 18.5, "longitude": 73.8} if loc.lower() == "pune" else None
    monkeypatch.setattr(builtin, "_geocode", fake_geocode)
    ok, _, extra = run(R.validate_semantics("get_weather", {"location": "Pune", "days": 2}, "kal pune ka mausam"))
    assert ok and extra["place"]["name"] == "Pune"
    assert run(R.validate_semantics("get_weather", {"location": "Atlantis"}, "weather in atlantis"))[1] == "city_not_found"
    assert run(R.validate_semantics("get_weather", {"location": "London"}, "mausam batao"))[1] == "location_not_in_text"
    assert run(R.validate_semantics("get_weather", {"days": 9}, "weather"))[1] == "bad_days"
    monkeypatch.setattr(builtin.store, "list_reminders", lambda: [{"id": 4}])
    assert run(R.validate_semantics("cancel_reminder", {"reminder_id": 4}, "cancel reminder 4"))[0]
    assert run(R.validate_semantics("cancel_reminder", {"reminder_id": 9}, "cancel reminder 9"))[1] == "unknown_reminder_id"


# -- decide(): the fallback rules ---------------------------------------------------
@pytest.fixture
def ready_router(monkeypatch):
    monkeypatch.setattr(settings, "router_enabled", True)
    monkeypatch.setattr(R.router, "status", "ready")

    def fake(raw):
        monkeypatch.setattr(R.router, "generate_text", lambda text: (raw, 42))
    return fake


@pytest.mark.parametrize("text,raw,routed,reason", [
    ("note karo doodh lana hai", call("add_note", "text:<escape>doodh lana hai<escape>"), True, "routed"),
    ("note karo doodh lana hai", "I cannot help with notes.", False, "no_call"),
    ("note karo doodh lana hai", call("add_note", "text:<escape>a<escape>") + call("list_notes"), False, "multiple_calls"),
    ("note karo doodh lana hai", call("get_weather"), False, "tool_mismatch:get_weather"),
    ("note karo doodh lana hai", call("web_search", "query:<escape>doodh<escape>"), False, "not_whitelisted:web_search"),
    ("note karo doodh lana hai", call("add_note", "colour:<escape>red<escape>"), False, "schema:unknown_arg:colour"),
    ("note karo doodh lana hai", "<start_function_call>call:add_note{text:<escape>x}", False,
     "parse_error:unterminated string"),
])
def test_decide(ready_router, text, raw, routed, reason):
    ready_router(raw)
    d = R.router.decide(text)
    assert (d.routed, d.reason) == (routed, reason)
    assert d.latency_ms == 42


def test_route_disabled_or_loading(monkeypatch):
    monkeypatch.setattr(R.router, "status", "loading")
    assert run(R.router.route("note karo milk")).reason == "router_loading"


def test_execute_fallback_rules(monkeypatch):
    async def fake_call(name, args):
        return {"error": "boom"}
    monkeypatch.setattr(R.registry, "call", fake_call)
    # read-only tool failed -> hand the turn to Gemini
    assert run(R.router.execute(R.Decision(True, "routed", "get_weather", {}), "en")) is None
    # a tool that changes something is never retried by Gemini -> spoken apology instead
    _, display, _ = run(R.router.execute(R.Decision(True, "routed", "add_note", {"text": "x"}), "hi"))
    assert display == "माफ़ कीजिए, यह काम नहीं हो पाया।"


# -- templates ------------------------------------------------------------------------
def test_templates():
    now = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
    due = datetime(2026, 11, 24, 18, 30, tzinfo=TZ)
    assert when_en(due, now) == "tomorrow at 6:30 PM"
    assert when_hi(due, now) == "कल शाम 6:30 बजे"
    disp, speech = render("add_reminder", {"text": "call mom"}, {"saved": True}, "hi", {"due": due})
    assert "याद दिला दूँगी" in speech
    wx = {"place": "Bengaluru, Karnataka, India", "now": {"condition": "light rain", "temp_c": 23.6, "feels_like_c": 24},
          "forecast": [{"condition": "light rain", "min_c": 19, "max_c": 27, "rain_chance_pct": 70},
                       {"condition": "overcast", "min_c": 18, "max_c": 26, "rain_chance_pct": 40}]}
    assert render("get_weather", {}, wx, "en")[0].startswith("In Bengaluru it's 24°C and light rain")
    assert render("get_weather", {"days": 2}, wx, "hi")[0].startswith("कल बेंगलुरु में घने बादल")
    assert render("get_weather", {"days": 5}, wx, "en") is None                       # -> Gemini summarises
    assert render("get_cricket_scores", {}, {"results": []}, "en") is None             # web results -> Gemini
    assert render("list_notes", {}, {"notes": []}, "en")[1] == "You don't have any notes yet."


# -- pipeline (WebSocket): local turn vs unchanged Gemini turn ----------------------------
@pytest.fixture
def app_client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main
    from app.conversations import ConversationStore
    from app.tools import builtin
    from app.tools.store import Store

    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "router_enabled", True)
    monkeypatch.setattr(R.router, "status", "ready")
    monkeypatch.setattr(main, "conv_store", ConversationStore(tmp_path / "c.db", settings.timezone))
    monkeypatch.setattr(builtin, "store", Store(tmp_path / "s.db"))
    monkeypatch.setattr(main.tts, "synth", lambda *a, **k: None)
    gemini_calls = []

    async def fake_respond(conv, text, **kw):
        gemini_calls.append(text)
        yield {"type": "text", "text": "Here is a joke from Gemini."}
    monkeypatch.setattr(main.agent, "respond", fake_respond)
    return TestClient(main.app), main, gemini_calls


def _turn(ws, text):
    ws.send_text(json.dumps({"type": "text", "text": text}))
    events = []
    while True:
        m = json.loads(ws.receive_text())
        events.append(m)
        if m["type"] == "assistant_done":
            return events


def test_pipeline_local_then_gemini_keeps_history(app_client, monkeypatch):
    client, main, gemini_calls = app_client
    monkeypatch.setattr(R.router, "generate_text",
                        lambda text: (call("add_note", "text:<escape>doodh lana hai<escape>"), 37))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()  # hello
        ev = _turn(ws, "note karo doodh lana hai")
        types = [e["type"] for e in ev]
        assert "tool" in types and "tool_result" in types
        done = ev[-1]
        assert done["route"] == "local" and done["router_ms"] == 37 and "router_done" in done["timings"]
        delta = next(e for e in ev if e["type"] == "assistant_delta")["text"]
        assert delta.startswith("नोट सेव कर दिया")                        # Hinglish input -> Devanagari reply
        assert not gemini_calls                                           # Gemini was not called
        from app.tools import builtin
        assert builtin.store.list_notes()[0]["text"] == "doodh lana hai"   # the tool really ran

        monkeypatch.setattr(R.router, "generate_text", lambda text: ("", 0))
        ev = _turn(ws, "Tell me a joke")                                  # no action words -> Gemini, unchanged
        assert ev[-1].get("route") is None and gemini_calls == ["Tell me a joke"]
        session = next(iter(main.sessions))
        roles = [c.role for c in session.conv.contents]
        assert roles[:2] == ["user", "model"]                             # the local turn is in Gemini's context
        assert session.conv.contents[1].parts[0].text.startswith("नोट सेव कर दिया")


def test_pipeline_ui_action_local_and_gemini(app_client, monkeypatch):
    """App-control tools reach the browser as a ui_action, whether FunctionGemma or Gemini picked them."""
    client, main, gemini_calls = app_client
    monkeypatch.setattr(R.router, "generate_text", lambda text: (call("set_theme", "mode:<escape>dark<escape>"), 12))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()  # hello
        ev = _turn(ws, "dark mode on karo")
        ui = [e for e in ev if e["type"] == "ui_action"]
        assert ui and ui[0]["action"] == {"type": "theme", "mode": "dark"}
        assert ev[-1]["route"] == "local" and not gemini_calls

        async def gemini_with_tool(conv, text, **kw):
            gemini_calls.append(text)
            yield {"type": "tool", "call": 0, "name": "open_website", "args": {"site": "youtube"}}
            yield {"type": "tool_result", "call": 0, "name": "open_website",
                   "result": await R.registry.call("open_website", {"site": "youtube"})}
            yield {"type": "text", "text": "Opening YouTube."}
        monkeypatch.setattr(main.agent, "respond", gemini_with_tool)
        monkeypatch.setattr(R.router, "generate_text", lambda text: ("", 0))
        ev = _turn(ws, "can you put on some youtube for me")              # router declines -> Gemini's tool call
        ui = [e for e in ev if e["type"] == "ui_action"]
        assert ui[0]["action"]["type"] == "open_url" and ui[0]["action"]["url"] == "https://www.youtube.com"
