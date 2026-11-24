"""Confirmation gate and follow-up questions, one per WebSocket session.

ConfirmationGate: an action with risk "confirm" is held until the user says yes (confirm_action) or no
(cancel_action). It expires after ACTIONS_CONFIRM_TIMEOUT_S (15 s by default).

Clarifier: when an action is missing a value ("fill the email field" -> with what?) or the page has several
matching elements ("click save" -> which one?), the question's context is kept for one follow-up answer.

Yes/no answers are matched with plain word rules, so confirming never depends on the model getting it right.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

# a yes/no word, optionally followed by a few more words ("haan kar do", "no thanks"), but not a whole new request
_TAIL = r"(?:[\s,.!]+(?:\S+\s*){0,3})?$"
YES = re.compile(r"^\W*(yes|yeah|yep|yup|sure|ok|okay|confirm|confirmed|do it|go ahead|haan|haa|han|ha|ji|ji haan|"
                 r"kar do|karo|theek hai|thik hai|हाँ|हां|जी|जी हाँ|कर दो|ठीक है)" + _TAIL, re.I)
NO = re.compile(r"^\W*(no|nope|nah|cancel|stop|don'?t|do not|nahi|nahin|mat|mat karo|rehne do|ruko|नहीं|मत|रहने दो|रुको)"
                + _TAIL, re.I)


def is_yes(text: str) -> bool:
    return bool(YES.match(text.strip())) and not is_no(text)


def is_no(text: str) -> bool:
    return bool(NO.match(text.strip()))


@dataclass
class Pending:
    name: str
    args: dict[str, Any]
    expires: float
    extra: dict[str, Any] = field(default_factory=dict)


class ConfirmationGate:
    def __init__(self, timeout_s: float = 15) -> None:
        self.timeout_s = timeout_s
        self.pending: Pending | None = None

    def hold(self, name: str, args: dict, extra: dict | None = None, now: float | None = None) -> Pending:
        now = time.monotonic() if now is None else now
        self.pending = Pending(name, dict(args), now + self.timeout_s, dict(extra or {}))
        return self.pending

    def active(self, now: float | None = None) -> Pending | None:
        now = time.monotonic() if now is None else now
        if self.pending and now > self.pending.expires:
            self.pending = None
        return self.pending

    def confirm(self, now: float | None = None) -> Pending | None:
        """The held action, released to run (None if nothing is pending or it expired)."""
        p = self.active(now)
        self.pending = None
        return p

    def cancel(self, now: float | None = None) -> Pending | None:
        p = self.active(now)
        self.pending = None
        return p


@dataclass
class Question:
    name: str                    # the action being completed
    args: dict[str, Any]         # what we already know
    slot: str                    # the argument the answer fills
    options: list[str] = field(default_factory=list)   # for "which one?" questions
    expires: float = 0.0


ORDINAL_WORDS = {1: r"\b(first|1st|pehla|pehli|pahla|pahli)\b|पहला|पहली|पहले|^(number )?(one|1)$",
                 2: r"\b(second|2nd|doosra|dusra|doosri|dusri)\b|दूसरा|दूसरी|दूसरे|^(number )?(two|2)$",
                 3: r"\b(third|3rd|teesra|tisra|teesri)\b|तीसरा|तीसरी|तीसरे|^(number )?(three|3)$",
                 4: r"\b(fourth|4th|chautha|chauthi)\b|चौथा|चौथी|^(number )?(four|4)$",
                 5: r"\b(fifth|5th)\b|^(number )?(five|5)$"}


class Clarifier:
    def __init__(self, timeout_s: float = 30) -> None:
        self.timeout_s = timeout_s
        self.question: Question | None = None

    def ask(self, name: str, args: dict, slot: str, options: list[str] | None = None,
            now: float | None = None) -> Question:
        now = time.monotonic() if now is None else now
        self.question = Question(name, dict(args), slot, list(options or []), now + self.timeout_s)
        return self.question

    def answer(self, text: str, now: float | None = None) -> tuple[str, dict] | None:
        """If `text` answers the open question, the completed (name, args); else None. One try only."""
        now = time.monotonic() if now is None else now
        q, self.question = self.question, None
        if q is None or now > q.expires:
            return None
        t = re.sub(r"^\W*(the|it'?s|it is|use|wo|woh|vo)\s+", "", text.strip(), flags=re.I).strip(" .!?")
        if not t or is_no(t):
            return None
        if q.options:
            pick = _pick(t, q.options)
            if pick is None:
                return None
            return q.name, {**q.args, q.slot: pick}
        if len(t.split()) > 12:   # a long sentence is a new request, not an answer
            return None
        return q.name, {**q.args, q.slot: t}


def _pick(text: str, options: list[str]) -> str | None:
    low = text.lower()
    for n, pat in ORDINAL_WORDS.items():
        if n <= len(options) and re.search(pat, low):
            return options[n - 1]
    hits = [o for o in options if o.lower() in low or low in o.lower()]
    return hits[0] if len(hits) == 1 else None
