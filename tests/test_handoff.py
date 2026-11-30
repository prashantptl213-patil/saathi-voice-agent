"""The server-side trigger for device hand-offs agrees with the browser parser's test cases."""
import json
from pathlib import Path

import pytest

from backend.agent import handoff
from backend.agent.cards import make_card

CASES = json.loads((Path(__file__).parent / "fixtures" / "intents.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", [c for c in CASES if c.get("device")], ids=lambda c: c["text"])
def test_every_device_case_is_sent_to_the_browser(case):
    assert handoff.maybe(case["text"])


@pytest.mark.parametrize("case", [c for c in CASES if c["action"] is None], ids=lambda c: c["text"])
def test_ordinary_questions_skip_the_round_trip(case):
    assert not handoff.maybe(case["text"])


def test_reply_ok():
    assert handoff.reply_ok({"status": "ok", "intent": {"action": "call"}, "reply": "Tap Call."}) == \
        {"intent": {"action": "call"}, "reply": "Tap Call."}
    assert handoff.reply_ok({"status": "not_found"}) is None
    assert handoff.reply_ok({"status": "error", "detail": "unknown action parse_intent"}) is None   # old page
    assert handoff.reply_ok({"status": "ok", "intent": "x", "reply": "y"}) is None


def test_device_card():
    intent = {"action": "navigate", "target": "Indiranagar", "params": {}, "fallbackUrl": "https://x", "status": "ready"}
    assert make_card("device", intent, {"status": "ok"}) == {"kind": "device", "intent": intent}
