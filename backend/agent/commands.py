"""Instant voice commands, matched by word rules (no model): they work offline and in a few milliseconds.

Quick controls (not saved in the chat):
    "stop" / "ruko" / "bas"                 stop talking
    "repeat that" / "phir se bolo"          say the last reply again
    "louder" / "awaaz badhao"               volume up        "softer" / "awaaz kam karo"   volume down
    "slower" / "dheere bolo"                speak slower     "faster" / "jaldi bolo"       speak faster
    "cancel the timer" / "timer band karo"  cancel timers
Turns (saved like any other reply):
    "5 minute ka timer lagao", "set a timer for 1 hour 30 minutes"
    "good morning", "brief me", "aaj ka plan"  -> the morning brief
    "translate mode", "translate to English", "stop translating", "anuvad band karo"  -> translate mode on / off
Only short, whole requests match: "stop the music and tell me a joke" is not a command.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

MAX_WORDS = 8
_FILLER = r"(?:please|plz|saathi|sathi|na|yaar|ji|now|thoda|zara|jara)"


@dataclass
class Command:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    quick: bool = True        # True = a control: runs in the browser, nothing is saved in the chat


def _clean(text: str) -> str:
    t = re.sub(r"[.!?,।]+", " ", (text or "").lower())
    t = re.sub(rf"(^|\s){_FILLER}(?=\s|$)", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _whole(pattern: str) -> re.Pattern:
    return re.compile(rf"^(?:{pattern})$", re.I)


QUICK = [
    ("stop", _whole(r"stop|stop it|stop talking|ruko|ruk jao|bas|bas karo|chup|chup raho|chup ho jao|enough|be quiet|"
                    r"रुको|रुक जाओ|बस|बस करो|चुप")),
    ("repeat", _whole(r"repeat|repeat (that|it|again)|say (that|it) again|come again|what did you say|again|"
                      r"phir se( bolo)?|fir se( bolo)?|dobara( bolo)?|ek baar aur|kya kaha|फिर से( बोलो)?|दोबारा( बोलो)?|क्या कहा")),
    ("volume_up", _whole(r"louder|speak louder|(be )?louder|volume up|increase (the )?volume|turn it up|"
                         r"awaaz (badhao|tez karo|upar karo)|aawaz badhao|zor se bolo|आवाज़ बढ़ाओ|आवाज बढ़ाओ|ज़ोर से बोलो")),
    ("volume_down", _whole(r"softer|quieter|speak softer|(be )?quieter|volume down|decrease (the )?volume|turn it down|"
                           r"awaaz kam karo|aawaz kam karo|dheemi awaaz|आवाज़ कम करो|आवाज कम करो")),
    ("slower", _whole(r"slower|speak slower|slow down|(speak|talk) (more )?slowly|dheere bolo|dheere dheere bolo|"
                      r"aaram se bolo|धीरे बोलो|धीरे धीरे बोलो")),
    ("faster", _whole(r"faster|speak faster|(speak|talk) (more )?quickly|speed up|jaldi bolo|jaldi jaldi bolo|"
                      r"जल्दी बोलो")),
    ("cancel_timer", _whole(r"(cancel|stop|clear) (the |my |all )?timers?|timer (cancel|band|bandh|stop) karo|"
                            r"timer hatao|टाइमर (बंद|कैंसल) करो")),
]
BRIEF = _whole(r"(good morning|morning|gm|hello good morning|subh prabhat|suprabhat|सुप्रभात|गुड मॉर्निंग)"
               r"( saathi| sathi)?|(my |the )?(daily |morning )?brief(ing)?( me)?|brief me|give me (my|the) "
               r"(daily |morning )?brief(ing)?|what'?s my day( like)?|how does my day look|aaj ka (plan|brief|din)|"
               r"aaj kya (hai|plan hai)|aaj ka plan batao|आज का प्लान|आज क्या है")

_LANG = r"(?:english|hindi|angrezi|इंग्लिश|अंग्रेज़ी|अंग्रेजी|हिंदी|हिन्दी)"
TRANSLATE_ON = _whole(r"(start |turn on |switch on |open )?(the )?(translate|translation|translator|interpreter|anuvad) "
                      r"mode( on)?|(be my |act as (an? |my )?)(translator|interpreter)|"
                      rf"translate (everything |what i say )?(in)?to {_LANG}|translate|"
                      rf"{_LANG} (me|mein|में) (translate|anuvad|अनुवाद) karo|"
                      r"(translate|anuvad) (mode )?(chalu|shuru|on) karo|अनुवाद (मोड )?(चालू|शुरू) करो|ट्रांसलेट मोड( चालू करो)?")
TRANSLATE_OFF = _whole(r"(stop|end|exit|quit|close|cancel|turn off|switch off) (the )?(translat(e|ing|ion|or)|interpret(er|ing)|"
                       r"anuvad)( mode)?|(translate|translation|translator|interpreter|anuvad) mode off|"
                       r"stop translating|(translate|anuvad) (mode )?band karo|अनुवाद (मोड )?बंद करो|ट्रांसलेट मोड बंद( करो)?")

_NUM = {"a": 1, "an": 1, "one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3, "four": 4, "char": 4, "chaar": 4,
        "five": 5, "paanch": 5, "panch": 5, "six": 6, "chhe": 6, "seven": 7, "saat": 7, "eight": 8, "aath": 8,
        "nine": 9, "nau": 9, "ten": 10, "das": 10, "fifteen": 15, "pandrah": 15, "twenty": 20, "bees": 20,
        "thirty": 30, "tees": 30, "forty": 40, "chalis": 40, "forty-five": 45, "fifty": 50, "pachas": 50,
        "half": 0.5, "aadha": 0.5, "dhai": 2.5, "dedh": 1.5, "एक": 1, "दो": 2, "तीन": 3, "पांच": 5, "पाँच": 5, "दस": 10}
_UNIT = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "second ka": 1, "सेकंड": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60, "minat": 60, "मिनट": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600, "ghanta": 3600, "ghante": 3600, "घंटा": 3600, "घंटे": 3600}
_DUR = re.compile(r"(\d+(?:\.\d+)?|" + "|".join(sorted(map(re.escape, _NUM), key=len, reverse=True)) + r")\s*"
                  r"(seconds?|secs?|minutes?|mins?|minat|hours?|hrs?|ghant[ae]|सेकंड|मिनट|घंट[ाे]|[smh])\b", re.I)
_TIMER = re.compile(r"\btimer\b|टाइमर", re.I)


def parse_duration(text: str) -> int:
    """Total seconds of every '<number> <unit>' in the text: '1 hour 30 minutes' -> 5400. 0 if none."""
    total = 0.0
    text = re.sub(r"\bhalf (an )?hour\b|\baadha ghanta\b|आधा घंटा", "30 minutes", text.lower())
    for num, unit in _DUR.findall(text):
        n = float(num) if re.match(r"\d", num) else _NUM.get(num.lower(), 0)
        u = _UNIT.get(unit.lower()) or _UNIT.get(unit.lower().rstrip("s"), 60)
        total += n * u
    if re.search(r"\b(and a half|aur aadha|saadhe)\b", text.lower()) and total:
        total += 1800 if total >= 3600 else 30
    return int(round(total))


def match(text: str) -> Command | None:
    t = _clean(text)
    if not t or len(t.split()) > MAX_WORDS:
        return None
    for name, pat in QUICK:
        if pat.match(t):
            return Command(name)
    if _TIMER.search(t) and not re.search(r"\b(cancel|stop|band|hatao)\b", t):
        secs = parse_duration(t)
        if 1 <= secs <= 6 * 3600:
            label = ""
            m = re.search(r"\bfor (?:the |my )?([a-z][a-z ]{2,20}?)$", t)
            if m and not _DUR.search(m.group(1)):
                label = m.group(1).strip()
            return Command("timer", {"seconds": secs, "label": label}, quick=False)
    if BRIEF.match(t):
        return Command("brief", quick=False)
    if TRANSLATE_OFF.match(t):
        return Command("translate", {"target": None}, quick=False)
    if TRANSLATE_ON.match(t):
        target = "en" if re.search(r"english|angrezi|इंग्लिश|अंग्रेज", t) else \
            "hi" if re.search(r"hindi|हिंदी|हिन्दी", t) else "auto"
        return Command("translate", {"target": target}, quick=False)
    return None


# spoken / shown confirmations for quick controls (English, Hindi)
QUICK_LABEL = {
    "stop": ("Stopped", "रुक गई"), "repeat": ("Repeating", "फिर से"), "volume_up": ("Louder", "आवाज़ बढ़ाई"),
    "volume_down": ("Softer", "आवाज़ कम की"), "slower": ("Speaking slower", "धीरे बोलूँगी"),
    "faster": ("Speaking faster", "जल्दी बोलूँगी"), "cancel_timer": ("Timers cancelled", "टाइमर बंद"),
}
