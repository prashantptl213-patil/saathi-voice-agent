"""Device hand-offs: call, SMS, WhatsApp, email, Maps, rides, UPI, calendar, copy / share.

The browser parses these (frontend/js/actions/intents.js): it knows the saved contacts and whether it runs on a
phone or a computer. This module is only the cheap check that decides whether to ask it, so a normal question
never waits for the round trip. A false alarm costs one browser round trip, then Gemini answers as usual.
Test cases are shared with the browser parser: tests/fixtures/intents.json.
"""
from __future__ import annotations

import re

_LEAD = r"^(?:(?:hey |hi |ok |okay )?(?:saathi|sathi)[,!.]? )?(?:please |pls |plz |zara )?"
_RIDE = r"uber|ola|rapido|cab|taxi|auto|bike"
_MSG = r"whatsapp|wa|sms|text|message|msg"

TRIGGER = re.compile("|".join([
    _LEAD + r"(?:call|phone|dial|ring)(?: up)? \S",                                   # call mom / call a cab
    _LEAD + rf"(?:send (?:an? )?)?(?:{_MSG}|e-?mail|mail)(?: message)? (?:to )?\S",   # whatsapp rahul ... / email x
    _LEAD + rf"(?:book|get|order|find)(?: me)?(?: an?| the)? (?:{_RIDE})\b",           # book an uber
    _LEAD + rf"(?:{_RIDE}) (?:ride )?(?:to|for) ",
    _LEAD + r"(?:pay|send|transfer|give) (?:to )?\S",                                 # pay ₹200 to rahul
    _LEAD + r"(?:navigate|navigation|directions?|get directions|route|drive|take me|show (?:me )?(?:the )?(?:way|route|directions)"
            r"|how (?:do i|can i|to) (?:get|go|reach))\b",
    _LEAD + r"(?:add|put|create|schedule|set up|make) .+ (?:to|in|on|into) (?:my |the )?(?:google )?calendar$",
    _LEAD + r"(?:schedule|set up) (?:an? )?(?:meeting|call|appointment|event)\b",
    _LEAD + r"(?:calendar|cal) (?:me|mein|par|pe) ",
    _LEAD + r"(?:copy|share)(?: (?:that|this|it|the (?:last |previous )?(?:reply|answer|message|response)))?$",
    _LEAD + r"(?:ise|isko|ye|yeh) (?:copy|share) ",
    rf"\bko (?:call|phone|fone|ring|{_MSG}|e-?mail|mail)\b",                          # rahul ko call karo
    r"\bka (?:number|phone) (?:milao|lagao)",
    r"\bko .*\d.* (?:bhejo|bhej do|de do|dedo|pay karo|transfer karo|send karo)$",      # rahul ko 500 bhejo
    r"\b(?:ka|ki|ke liye|tak ka) (?:rasta|raasta|route|directions?|map)\b",            # koramangala ka rasta
    r"\ble chal(?:o)?$",
    _LEAD + r"(?:open|launch) \S",                                                    # open calculator / open swiggy app
    r"\b(?:kholo|khol do|kholna|open karo|open kar do|chalu karo|start karo|chalao)$",  # whatsapp kholo
    rf"\b(?:ke liye|tak) (?:ek |an? )?(?:{_RIDE})\b",
]), re.I)


def maybe(text: str) -> bool:
    """True if the browser's parser should look at this before the normal turn."""
    t = re.sub(r"\s+", " ", (text or "").strip()).rstrip(" .!?।")
    return bool(t) and len(t.split()) <= 40 and bool(TRIGGER.search(t))


def reply_ok(result: object) -> dict | None:
    """The browser's answer, if it found a hand-off: {"intent": {...}, "reply": "..."}."""
    if not isinstance(result, dict) or result.get("status") != "ok":
        return None
    intent, reply = result.get("intent"), result.get("reply")
    if not isinstance(intent, dict) or not isinstance(reply, str) or not reply.strip():
        return None
    return {"intent": intent, "reply": reply.strip()[:300]}
