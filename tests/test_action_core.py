"""Voice action layer core: parser, validator, confirmation gate, questions, rate limit, pre-check, engine.

No model is loaded: the model's raw output is faked, so these tests run in CI without downloads."""
import asyncio
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend import storage

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.actions import engine as E  # noqa: E402
from backend.actions import registry as reg  # noqa: E402
from backend.actions.gate import Clarifier, ConfirmationGate, is_no, is_yes  # noqa: E402
from backend.actions.parser import ParseError, parse, parse_calls  # noqa: E402
from backend.actions.replies import render, when_en, when_hi  # noqa: E402
from backend.actions.validator import (  # noqa: E402
    ActionRateLimiter,
    _city_grounded,
    check_meaning,
    grounded,
    said_number,
    url_allowed,
    validate_schema,
)
from backend.core.config import settings  # noqa: E402

TZ = ZoneInfo("Asia/Kolkata")
A = reg.ACTIONS


def call(name, body=""):
    return f"<start_function_call>call:{name}{{{body}}}<end_function_call>"


def run(coro):
    return asyncio.run(coro)


def meaning(name, args, text, now=None):
    return run(check_meaning(A[name], args, text, now))


# -- registry --------------------------------------------------------------------------------------------
def test_registry_has_all_actions():
    assert len(reg.WEB_ACTIONS) == 30 and all(n in A for n in reg.WEB_ACTIONS)
    assert A["submit_form"].risk == reg.CONFIRM
    assert A["add_note"].params["text"]["type"] == "string"          # server actions take the tool's schema
    d = A["scroll"].declaration()["function"]
    assert d["parameters"]["properties"]["direction"]["enum"] == ["up", "down"]
    assert "grounded" not in json.dumps(d)                            # internal keys never reach the model
    names = [a.name for a in reg.available(list(A), reg.WEB, desktop=False)]
    assert "open_app" not in names and "set_theme" in names
    assert "open_app" in [a.name for a in reg.available(["open_app"], reg.WEB, desktop=True)]


# -- parser ------------------------------------------------------------------------------------------------
def test_parse_types_and_escapes():
    raw = call("add_reminder", "text:<escape>call mom, then {dad}<escape>,minutes_from_now:30,loud:true,"
                               "tags:[<escape>a<escape>,2],opt:{x:1.5}")
    assert parse_calls(raw) == [("add_reminder", {"text": "call mom, then {dad}", "minutes_from_now": 30,
                                                  "loud": True, "tags": ["a", 2], "opt": {"x": 1.5}})]
    assert parse_calls(call("go_back")) == [("go_back", {})]
    assert parse_calls("Sorry, I can't help with that.") == []
    two = call("scroll", "direction:<escape>down<escape>") + call("go_back")
    assert [n for n, _ in parse_calls(two)] == ["scroll", "go_back"]
    assert parse_calls("<start_function_call>call:clear_filters{}") == [("clear_filters", {})]  # no end token


@pytest.mark.parametrize("bad", ["<start_function_call>call:fill_field{value:<escape>oops}",
                                 "<start_function_call>call:fill_field{value <escape>x<escape>}",
                                 "<start_function_call>call:x{a:[<escape>1<escape>",
                                 "<start_function_call>call:x{a:}"])
def test_parse_malformed_never_raises(bad):
    with pytest.raises(ParseError):
        parse_calls(bad)
    res = parse(bad)
    assert not res.ok and res.error and res.calls == []
    assert parse(None).ok and parse(None).calls == []


# -- schema --------------------------------------------------------------------------------------------------
def test_validate_schema():
    assert validate_schema(A["add_reminder"], {"text": "x", "minutes_from_now": "10"}) == \
        ({"text": "x", "minutes_from_now": 10.0}, "")
    assert validate_schema(A["add_reminder"], {"minutes_from_now": 5})[1] == "missing:text"
    assert validate_schema(A["fill_field"], {"field_name": "email", "colour": "red"})[1] == "unknown_arg:colour"
    assert validate_schema(A["open_result"], {"index": "2.5"})[1] == "bad_type:index"
    assert validate_schema(A["open_result"], {"index": "3"})[0] == {"index": 3}
    assert validate_schema(A["toggle_checkbox"], {"field_name": "a", "state": "maybe"})[1] == "bad_enum:state"
    assert validate_schema(A["zoom"], {"level": 300})[1] == "out_of_range:level"
    assert validate_schema(A["zoom"], {"level": "150%"})[0] == {"level": 150}
    assert validate_schema(A["fill_field"], {"field_name": "email"})[1] == "missing:value"


def test_url_allowlist(monkeypatch):
    monkeypatch.setattr(settings, "actions_url_allowlist", ["youtube.com", "google.com"])
    assert validate_schema(A["open_url"], {"url": "YouTube"})[0] == {"url": "https://www.youtube.com"}
    assert validate_schema(A["open_url"], {"url": "gmail"})[0] == {"url": "https://mail.google.com"}  # subdomain
    assert validate_schema(A["open_url"], {"url": "evil.example.com"})[1] == "url_not_allowed:url"
    assert validate_schema(A["open_url"], {"url": "javascript:alert(1)"})[1] == "bad_url:url"
    assert not url_allowed("ftp://youtube.com") and not url_allowed("https://youtube.com.evil.io")
    assert url_allowed("https://m.youtube.com/watch?v=1")


# -- meaning ---------------------------------------------------------------------------------------------------
def test_grounding():
    assert grounded("doodh lana hai", "note karo doodh lana hai")
    assert not grounded("Save milk for sale.", "Save a note: buy milk tomorrow")   # real base-model output
    assert _city_grounded("Bengaluru", "kal bangalore ka mausam")                  # alias
    assert not _city_grounded("London", "mausam kaisa hai")


def test_number_words():
    assert said_number(150, "zoom to one fifty") and said_number(150, "zoom 150 percent")
    assert said_number(75, "zoom to seventy five") and said_number(200, "make it two hundred")
    assert not said_number(150, "zoom to 1500") and not said_number(80, "zoom in")


@pytest.mark.parametrize("name,args,text", [
    ("set_theme", {"mode": "dark"}, "switch to dark mode"),
    ("set_theme", {"mode": "dark"}, "डार्क मोड कर दो"),
    ("fill_field", {"field_name": "email", "value": "x@y.com"}, "fill the email field with x at y dot com"),
    ("click_element", {"label": "save"}, "click save"),
    ("scroll", {"direction": "down", "amount": "bottom"}, "scroll to the bottom"),
    ("scroll", {"direction": "up"}, "thoda upar scroll karo"),
    ("toggle_checkbox", {"field_name": "barge-in", "state": "off"}, "turn off barge-in"),
    ("sort_results", {"field": "date", "order": "desc"}, "sort by date newest first"),
    ("open_result", {"index": 2}, "open the second result"),
    ("open_result", {"index": 3}, "open result number 3"),
    ("zoom", {"level": 125}, "zoom to 125 percent"),
    ("set_font_size", {"size": "large"}, "make the font bigger"),
    ("set_language", {"language": "hindi"}, "speak in hindi"),
    ("open_url", {"url": "https://www.youtube.com"}, "YouTube kholo"),
    ("open_url", {"url": "https://www.youtube.com"}, "यूट्यूब खोलो"),
    ("open_url", {"url": "https://mail.google.com"}, "open gmail"),
    ("open_panel", {"panel": "settings"}, "open settings"),
    ("set_mute", {"muted": False}, "awaaz chalu karo"),
    ("voice_mode", {"open": False}, "close voice mode"),
    ("write_in_notepad", {"text": "buy milk"}, "notepad mein likho buy milk"),
])
def test_meaning_accepts(name, args, text):
    assert meaning(name, args, text)[:2] == (True, "")


@pytest.mark.parametrize("name,args,text,why", [
    ("set_theme", {"mode": "light"}, "dark mode on karo", "theme_not_in_text"),
    ("set_theme", {"mode": "dark"}, "it's dark outside, will it rain?", "theme_word_missing"),
    ("fill_field", {"field_name": "email", "value": "bob@example.com"}, "fill the email field", "value_not_in_text"),
    ("click_element", {"label": "delete account"}, "click save", "label_not_in_text"),
    ("scroll", {"direction": "up"}, "scroll down", "direction_mismatch"),
    ("scroll", {"direction": "down", "amount": "bottom"}, "scroll down a bit", "amount_not_in_text"),
    ("toggle_checkbox", {"field_name": "barge-in", "state": "on"}, "turn off barge-in", "state_mismatch"),
    ("sort_results", {"field": "date", "order": "asc"}, "sort by date newest first", "order_mismatch"),
    ("open_result", {"index": 4}, "open the second result", "index_not_in_text"),
    ("zoom", {"level": 150}, "zoom in", "level_not_in_text"),
    ("set_font_size", {"size": "small"}, "make the font bigger", "size_not_in_text"),
    ("open_url", {"url": "https://www.netflix.com"}, "YouTube kholo", "site_not_in_text"),
    ("open_panel", {"panel": "settings"}, "open windows settings", "panel_is_pc_settings"),
    ("set_mute", {"muted": True}, "unmute please", "mute_mismatch"),
    ("add_note", {"text": "Save milk for sale."}, "Save a note: buy milk tomorrow", "text_not_in_text"),
])
def test_meaning_rejects(name, args, text, why):
    assert meaning(name, args, text)[:2] == (False, why)


def test_sort_order_not_said_is_dropped():
    args = {"field": "date", "order": "asc"}
    assert meaning("sort_results", args, "sort by date")[0] and "order" not in args


def test_meaning_reminder():
    now = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
    ok, why, extra = meaning("add_reminder", {"text": "drink water", "minutes_from_now": 10.0},
                             "remind me in 10 minutes to drink water", now)
    assert ok and extra["due"] == now + timedelta(minutes=10)
    assert meaning("add_reminder", {"text": "drink water", "minutes_from_now": -5.0},
                   "remind me to drink water", now)[1] == "bad_minutes"
    assert meaning("add_reminder", {"text": "drink water", "remind_at": "kal subah"},
                   "kal subah drink water yaad dilana", now)[1] == "unparseable_time"
    assert meaning("add_reminder", {"text": "x y z", "minutes_from_now": 5.0, "remind_at": "18:00"},
                   "x y z", now)[1] == "ambiguous_time"
    past = (datetime.now(TZ) - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    assert meaning("add_reminder", {"text": "call mom", "remind_at": past}, "remind me to call mom")[1] == \
        "time_not_in_future"


def test_meaning_weather_and_ids(monkeypatch):
    from backend.tools import builtin

    async def fake_geocode(client, loc):
        return {"name": "Pune", "latitude": 18.5, "longitude": 73.8} if loc.lower() == "pune" else None
    monkeypatch.setattr(builtin, "_geocode", fake_geocode)
    ok, _, extra = meaning("get_weather", {"location": "Pune", "days": 2}, "kal pune ka mausam")
    assert ok and extra["place"]["name"] == "Pune"
    assert meaning("get_weather", {"location": "Atlantis"}, "weather in atlantis")[1] == "city_not_found"
    assert meaning("get_weather", {"location": "London"}, "mausam batao")[1] == "location_not_in_text"
    monkeypatch.setattr(storage.db, "list_reminders", lambda: [{"id": 4}])
    assert meaning("cancel_reminder", {"reminder_id": 4}, "cancel reminder 4")[0]
    assert meaning("cancel_reminder", {"reminder_id": 9}, "cancel reminder 9")[1] == "unknown_reminder_id"


# -- confirmation gate, questions, rate limit -----------------------------------------------------------------
@pytest.mark.parametrize("text", ["yes", "Yes please", "haan", "haan kar do", "ok", "go ahead", "हाँ", "ji haan"])
def test_yes(text):
    assert is_yes(text) and not is_no(text)


@pytest.mark.parametrize("text", ["no", "nahi", "cancel it", "don't", "रहने दो", "mat karo"])
def test_no(text):
    assert is_no(text) and not is_yes(text)


@pytest.mark.parametrize("text", ["yes and also open youtube please now", "what's the weather", "no idea what you mean"])
def test_not_a_plain_answer(text):
    assert not is_yes(text) and not is_no(text)   # a new request, not an answer


def test_gate_confirm_cancel_expiry():
    g = ConfirmationGate(timeout_s=15)
    g.hold("submit_form", {"form_name": "message"}, now=100)
    assert g.active(now=110).name == "submit_form"
    assert g.confirm(now=110).args == {"form_name": "message"} and g.active(now=110) is None
    g.hold("submit_form", {"form_name": "message"}, now=100)
    assert g.cancel(now=101).name == "submit_form" and g.confirm(now=101) is None
    g.hold("submit_form", {"form_name": "message"}, now=100)
    assert g.active(now=116) is None and g.confirm(now=116) is None      # expired after 15 s


def test_clarifier():
    c = Clarifier(timeout_s=30)
    c.ask("click_element", {}, "label", ["Save draft", "Save and send"], now=0)
    assert c.answer("the second one", now=5) == ("click_element", {"label": "Save and send"})
    c.ask("click_element", {}, "label", ["Save draft", "Save and send"], now=0)
    assert c.answer("save draft", now=5) == ("click_element", {"label": "Save draft"})
    c.ask("fill_field", {"field_name": "email"}, "value", now=0)
    assert c.answer("x@y.com", now=5) == ("fill_field", {"field_name": "email", "value": "x@y.com"})
    c.ask("fill_field", {"field_name": "email"}, "value", now=0)
    assert c.answer("x@y.com", now=31) is None                           # too late
    c.ask("fill_field", {"field_name": "email"}, "value", now=0)
    assert c.answer("no", now=1) is None and c.question is None           # one try only


def test_rate_limit():
    rl = ActionRateLimiter(repeat=3, window_s=10, per_minute=5)
    assert [rl.hit("scroll", {"direction": "down"}, now=t) for t in (0, 1, 2, 3)] == ["", "", "", "repeated_too_fast"]
    assert rl.hit("scroll", {"direction": "down"}, now=20) == ""
    assert rl.hit("go_back", {}, now=21) == ""
    assert rl.hit("go_forward", {}, now=22) == "too_many_actions"
    assert rl.hit("go_forward", {}, now=90) == ""


# -- pre-check + engine.decide -------------------------------------------------------------------------------------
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
    assert E.precheck(text) == reason


@pytest.mark.parametrize("text", ["note karo doodh lana hai", "remind me at 6 pm to call mom", "switch to dark mode",
                                  "scroll down", "search for blue shoes", "fill the email field with x@y.com",
                                  "click save", "go back", "yes", "undo that", "zoom to 150"])
def test_precheck_accepts(text):
    assert E.precheck(text) is None


@pytest.fixture
def ready_engine(monkeypatch):
    monkeypatch.setattr(settings, "enable_function_actions", True)
    monkeypatch.setattr(E.engine, "status", "ready")

    def fake(raw):
        monkeypatch.setattr(E.engine, "generate_text", lambda text: (raw, 42))
    return fake


@pytest.mark.parametrize("text,raw,routed,reason", [
    ("switch to dark mode", call("set_theme", "mode:<escape>dark<escape>"), True, "routed"),
    ("switch to dark mode", "I cannot help.", False, "no_call"),
    ("switch to dark mode", call("set_theme", "mode:<escape>dark<escape>") + call("go_back"), False, "multiple_calls"),
    ("switch to dark mode", call("get_weather"), False, "tool_mismatch:get_weather"),
    ("switch to dark mode", call("web_search", "query:<escape>x<escape>"), False, "not_offered:web_search"),
    ("switch to dark mode", call("set_theme", "colour:<escape>red<escape>"), False, "schema:unknown_arg:colour"),
    ("switch to dark mode", call("escalate_to_cloud_model", "query:<escape>dark mode<escape>"), False, "escalate"),
    ("switch to dark mode", "<start_function_call>call:set_theme{mode:<escape>x}", False,
     "parse_error:unterminated string"),
])
def test_decide(ready_engine, text, raw, routed, reason):
    ready_engine(raw)
    d = E.engine.decide(text)
    assert (d.routed, d.reason) == (routed, reason) and d.latency_ms == 42


def test_decide_missing_argument_asks(ready_engine):
    ready_engine(call("fill_field", "field_name:<escape>email<escape>"))
    d = E.engine.decide("fill the email field")
    assert not d.routed and d.clarify == "value" and d.args == {"field_name": "email"}


def test_blocked_and_confirm_overrides(monkeypatch):
    monkeypatch.setattr(settings, "actions_block", ["go_back"])
    monkeypatch.setattr(settings, "actions_confirm", ["refresh_page"])
    names = [a.name for a in E.offered()]
    assert "go_back" not in names and "escalate_to_cloud_model" in names
    assert E.risk_of(A["refresh_page"]) == reg.CONFIRM and E.risk_of(A["go_back"]) == reg.BLOCKED


def test_log_line_hides_personal_values():
    d = E.Decision(True, "routed", "fill_field", {"field_name": "email", "value": "me@x.com"}, latency_ms=5)
    hidden = json.loads(E.log_line(d, "fill the email field with me at x dot com", pii=False))
    assert hidden["args"]["value"] == "<8 chars>" and "me" not in hidden["transcript"]
    shown = json.loads(E.log_line(d, "fill it", pii=True))
    assert shown["args"]["value"] == "me@x.com" and shown["transcript"] == "fill it"


# -- templates ---------------------------------------------------------------------------------------------------
def test_templates():
    now = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
    due = datetime(2026, 11, 24, 18, 30, tzinfo=TZ)
    assert when_en(due, now) == "tomorrow at 6:30 PM"
    assert when_hi(due, now) == "कल शाम 6:30 बजे"
    assert "याद दिला दूँगी" in render("add_reminder", {"text": "call mom"}, {"saved": True}, "hi", {"due": due})[1]
    assert render("get_weather", {"days": 5}, {"place": "x", "now": {}, "forecast": []}, "en") is None
    assert render("set_theme", {"mode": "dark"}, {"mode": "dark"}, "en")[0] == "Dark mode on."
    assert render("fill_field", {"field_name": "email", "value": "secret"}, {}, "en") == ("Filled in email.",) * 2
    assert render("scroll", {"direction": "down", "amount": "bottom"}, {}, "en")[0] == "Scrolled to the bottom."
    assert render("search", {"query": "rent"}, {"count": 2}, "en")[0] == "Found 2 results for rent."
    assert render("toggle_checkbox", {"field_name": "barge-in", "state": "off"}, {}, "hi")[0] == "barge-in बंद कर दिया।"
    assert render("open_url", {"url": "u"}, {}, "en", {"name": "YouTube"})[0] == "Opening YouTube."
    assert render("undo_last_action", {}, {"nothing": True}, "en")[0] == "There's nothing to undo."
