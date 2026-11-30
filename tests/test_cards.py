"""Rich cards and follow-up suggestions (backend/agent/cards.py), and that both reach the browser."""
import json

from backend import storage
from backend.agent.cards import followups, make_card, weather_icon
from backend.api import system
from backend.ws import session

WEATHER = {"source": "Open-Meteo", "place": "Pune, Maharashtra, India",
           "now": {"condition": "partly cloudy", "temp_c": 24.4, "feels_like_c": 25.1, "humidity_pct": 61, "wind_kmh": 9.6},
           "forecast": [{"date": "2026-11-24", "condition": "light rain", "max_c": 29.2, "min_c": 19.1, "rain_chance_pct": 70},
                        {"date": "2026-11-25", "condition": "clear sky", "max_c": 30, "min_c": 18, "rain_chance_pct": 5}]}


def test_weather_card():
    c = make_card("get_weather", {"location": "Pune"}, WEATHER)
    assert c["kind"] == "weather" and c["place"] == "Pune" and c["region"] == "Maharashtra, India"
    assert (c["temp"], c["feels"], c["humidity"], c["wind"], c["icon"]) == (24, 25, 61, 10, "⛅")
    assert [(d["day"], d["icon"], d["max"], d["rain"]) for d in c["days"]] == [("Tue", "🌧\ufe0f", 29, 70), ("Wed", "☀\ufe0f", 30, 5)]


def test_cricket_reminder_note_cards():
    live = make_card("get_cricket_scores", {"query": "india"},
                     {"source": "CricAPI", "matches": [{"match": "IND vs AUS", "status": "IND need 20", "score": ["IND: 180/4 in 18 overs"]}]})
    assert live["matches"][0]["score"] == ["IND: 180/4 in 18 overs"] and live["query"] == "india"
    web = make_card("get_cricket_scores", {}, {"source": "web search: cricbuzz.com",
                                               "results": [{"title": "Live: IND vs AUS", "url": "https://x", "site": "cricbuzz.com"}]})
    assert web["headlines"][0]["site"] == "cricbuzz.com"
    assert make_card("get_cricket_scores", {}, {"results": []}) is None
    r = make_card("add_reminder", {"text": "call mom"}, {"saved": True, "id": 7, "due": "Tuesday 24 November, 06:30 PM"})
    assert r == {"kind": "reminder", "id": 7, "text": "call mom", "due": "Tuesday 24 November, 06:30 PM", "repeat": ""}
    assert make_card("add_note", {"text": "milk"}, {"saved": True, "id": 3})["kind"] == "note"
    assert make_card("get_weather", {}, {"error": "no city"}) is None
    assert make_card("web_search", {}, {"results": []}) is None
    assert weather_icon("thunderstorm with hail") == "⛈\ufe0f" and weather_icon("???") == "🌡\ufe0f"


def test_followups():
    assert followups([("get_weather", {"location": "Pune, India"})], "en")[0] == "Tomorrow's weather in Pune?"
    assert followups([("get_weather", {})], "en")[0] == "Tomorrow's weather?"
    assert followups([("get_weather", {"location": "Pune"})], "hi")[0] == "कल Pune का मौसम?"
    both = followups([("get_weather", {}), ("add_note", {"text": "x"})], "en")
    assert both[0] == "Show my notes" and len(both) == 3          # latest tool first, at most 3
    assert followups([("set_theme", {"mode": "dark"})], "en") == []


def test_cards_and_followups_reach_the_browser(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.core.config import settings
    from backend.storage.conversations import ConversationStore

    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "enable_function_actions", False)
    monkeypatch.setattr(storage, "chats", ConversationStore(tmp_path / "c.db", settings.timezone))
    monkeypatch.setattr(session.tts, "synth", lambda *a, **k: None)

    async def gemini(conv, text, **kw):
        yield {"type": "tool", "call": 0, "name": "get_weather", "args": {"location": "Pune"}}
        yield {"type": "tool_result", "call": 0, "name": "get_weather", "result": WEATHER}
        yield {"type": "text", "text": "Partly cloudy, 24 degrees."}
    monkeypatch.setattr(session.agent, "respond", gemini)
    with TestClient(main.app).websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "text", "text": "weather in pune"}))
        events = []
        while not events or events[-1]["type"] != "assistant_done":
            events.append(json.loads(ws.receive_text()))
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["card"]["kind"] == "weather" and result["card"]["temp"] == 24
    fu = next(e for e in events if e["type"] == "followups")
    assert fu["items"][0] == "Tomorrow's weather in Pune?"
    assert events.index(fu) < len(events) - 1                         # sent before the turn ends (while speaking)
    saved = storage.chats.messages(events[-1]["conversation_id"])[-1]["meta"]
    assert saved["followups"] == fu["items"] and saved["tools"][0]["card"]["place"] == "Pune"


def test_cricket_refresh_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.core.config import settings

    monkeypatch.setattr(settings, "app_password", "")
    seen = {}

    async def fake_call(name, args):
        seen.update(name=name, args=args)
        return {"source": "CricAPI", "matches": [{"match": "IND vs AUS", "status": "live", "score": ["IND: 50/1"]}]}
    monkeypatch.setattr(system.registry, "call", fake_call)
    r = TestClient(main.app).get("/api/cricket", params={"q": "india"}).json()
    assert seen == {"name": "get_cricket_scores", "args": {"query": "india"}}
    assert r["card"]["matches"][0]["score"] == ["IND: 50/1"]
