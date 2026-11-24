"""Morning brief: today's weather, today's reminders, open list items and the latest note, in ~20 seconds.

Built from the tools Saathi already has, so it works without Gemini ("good morning", "brief me",
"aaj ka plan"). Also registered as the get_daily_brief tool for other phrasings.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from backend import storage
from backend.agent.cards import weather_icon
from backend.core.config import settings
from backend.tools.builtin import now_local
from backend.tools.registry import registry

HI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]


def _greeting(hour: int, lang: str) -> str:
    if lang == "hi":
        return "सुप्रभात" if hour < 12 else "नमस्ते"
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


async def build_brief() -> dict:
    now = now_local()
    weather = await registry.call("get_weather", {"location": settings.default_city, "days": 1})
    w = None
    if isinstance(weather, dict) and "error" not in weather:
        today = (weather.get("forecast") or [{}])[0]
        cur = weather.get("now") or {}
        w = {"place": (weather.get("place") or "").split(",")[0], "condition": cur.get("condition"),
             "icon": weather_icon(cur.get("condition", "")), "temp": _r(cur.get("temp_c")),
             "max": _r(today.get("max_c")), "min": _r(today.get("min_c")), "rain": _r(today.get("rain_chance_pct"))}
    reminders = []
    for r in await asyncio.to_thread(storage.db.list_reminders):
        try:
            due = datetime.fromisoformat(r["due_at"])
        except ValueError:
            continue
        if due.date() == now.date() and due >= now:
            reminders.append({"id": r["id"], "text": r["text"], "time": due.strftime("%I:%M %p").lstrip("0"),
                              "hour": due.hour, "minute": due.minute})
    lists = [{"name": x["name"], "open": [i["text"] for i in x["items"] if not i["done"]]}
             for x in await asyncio.to_thread(storage.db.lists)]
    lists = [x for x in lists if x["open"]]
    notes = await asyncio.to_thread(storage.db.list_notes, 1)
    return {"date": now.date().isoformat(), "weekday": now.weekday(), "day": now.day, "month": now.month,
            "hour": now.hour, "weather": w, "reminders": reminders[:5], "lists": lists[:3],
            "latest_note": notes[0]["text"] if notes else None}


def _r(x):
    try:
        return round(float(x))
    except (TypeError, ValueError):
        return None


def _hi_time(hour: int, minute: int) -> str:
    part = "सुबह" if 4 <= hour < 12 else "दोपहर" if 12 <= hour < 16 else "शाम" if 16 <= hour < 20 else "रात"
    h12 = hour % 12 or 12
    return f"{part} {h12}:{minute:02d} बजे" if minute else f"{part} {h12} बजे"


def render_brief(b: dict, lang: str) -> tuple[str, str]:
    """(display, speech). Short sentences, so the first one is spoken almost at once."""
    hi = lang == "hi"
    out = []
    if hi:
        out.append(f"{_greeting(b['hour'], 'hi')}! आज {HI_DAYS[b['weekday']]}, {b['day']} {HI_MONTHS[b['month'] - 1]} है।")
    else:
        d = datetime.fromisoformat(b["date"])
        out.append(f"{_greeting(b['hour'], 'en')}! It's {d.strftime('%A')}, {d.day} {d.strftime('%B')}.")
    w = b.get("weather")
    if w:
        if hi:
            s = f"{w['place']} में अभी {w['temp']} डिग्री है"
            s += f", आज ज़्यादा से ज़्यादा {w['max']} डिग्री" if w.get("max") is not None else ""
            s += f" और बारिश की संभावना {w['rain']} प्रतिशत।" if w.get("rain") is not None else "।"
        else:
            s = f"In {w['place']} it's {w['temp']} degrees and {w['condition']}"
            s += f", up to {w['max']} today" if w.get("max") is not None else ""
            s += f", with a {w['rain']} percent chance of rain." if w.get("rain") is not None else "."
        out.append(s)
    rs = b.get("reminders") or []
    if rs:
        if hi:
            items = ", ".join(f"{_hi_time(r['hour'], r['minute'])} {r['text']}" for r in rs[:3])
            out.append(f"आज आपके {len(rs)} रिमाइंडर हैं: {items}।")
        else:
            items = ", ".join(f"{r['text']} at {r['time']}" for r in rs[:3])
            out.append(f"You have {len(rs)} reminder{'s' * (len(rs) != 1)} today: {items}.")
    else:
        out.append("आज कोई रिमाइंडर नहीं है।" if hi else "No reminders today.")
    for lst in (b.get("lists") or [])[:2]:
        n = len(lst["open"])
        out.append(f"{lst['name']} लिस्ट में {n} चीज़ें बाकी हैं।" if hi
                   else f"Your {lst['name']} list has {n} item{'s' * (n != 1)} left.")
    out.append("आपका दिन शुभ हो!" if hi else "Have a great day!")
    text = " ".join(out)
    return text, text


@registry.register("The user's daily brief: today's date, weather, reminders, open list items and latest note. "
                   "Use for 'good morning', 'what's my day like', 'brief me'.")
async def get_daily_brief() -> dict:
    return await build_brief()
