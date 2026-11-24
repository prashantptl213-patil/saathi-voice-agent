"""Rich answer cards and follow-up suggestions (no extra model calls).

make_card(): a small, UI-ready summary of a tool result. The browser draws it (static/js/cards.js) under the
reply: a weather card with a 3-day strip, a cricket scorecard (refreshable), or a reminder card with actions.
Saathi still speaks the short text answer; the card is for the eyes.

followups(): up to three one-tap suggestions for what to ask next, from the tools the turn used, in the reply's
language. Templates only: free, instant, and never wrong about what the app can do.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

VS = "\ufe0f"   # emoji presentation: without it Windows draws some of these as flat black symbols
WEATHER_ICON = [  # (words in the condition, emoji); first match wins
    (("thunder",), "⛈" + VS), (("snow",), "❄" + VS), (("drizzle", "rain", "shower"), "🌧" + VS), (("fog",), "🌫" + VS),
    (("overcast",), "☁" + VS), (("partly", "mainly clear"), "⛅"), (("clear",), "☀" + VS),
]


def weather_icon(condition: str) -> str:
    c = (condition or "").lower()
    return next((icon for words, icon in WEATHER_ICON if any(w in c for w in words)), "🌡" + VS)


def _round(x: Any) -> int | None:
    try:
        return round(float(x))
    except (TypeError, ValueError):
        return None


def make_card(name: str, args: dict, result: Any) -> dict | None:
    if not isinstance(result, dict) or "error" in result:
        return None
    try:
        if name == "get_weather":
            now = result.get("now") or {}
            days = []
            for d in (result.get("forecast") or [])[:3]:
                try:
                    label = datetime.fromisoformat(d["date"]).strftime("%a")
                except (KeyError, ValueError):
                    label = ""
                days.append({"day": label, "icon": weather_icon(d.get("condition", "")), "condition": d.get("condition"),
                             "max": _round(d.get("max_c")), "min": _round(d.get("min_c")),
                             "rain": _round(d.get("rain_chance_pct"))})
            return {"kind": "weather", "place": (result.get("place") or "").split(",")[0],
                    "region": ", ".join(p.strip() for p in (result.get("place") or "").split(",")[1:] if p.strip()),
                    "icon": weather_icon(now.get("condition", "")), "condition": now.get("condition"),
                    "temp": _round(now.get("temp_c")), "feels": _round(now.get("feels_like_c")),
                    "humidity": _round(now.get("humidity_pct")), "wind": _round(now.get("wind_kmh")),
                    "days": days, "source": result.get("source", "Open-Meteo")}
        if name == "get_cricket_scores":
            card = {"kind": "cricket", "query": (args or {}).get("query", ""), "source": result.get("source", "")}
            if result.get("matches"):
                card["matches"] = [{"match": m.get("match"), "status": m.get("status"), "score": m.get("score") or [],
                                    "type": m.get("type")} for m in result["matches"][:3]]
            else:
                card["headlines"] = [{"title": r.get("title"), "url": r.get("url"), "site": r.get("site") or r.get("source")}
                                     for r in (result.get("results") or [])[:4] if r.get("title")]
            return card if card.get("matches") or card.get("headlines") else None
        if name == "add_reminder" and result.get("id"):
            return {"kind": "reminder", "id": result.get("id"), "text": (args or {}).get("text", ""),
                    "due": result.get("due"), "repeat": result.get("repeat", "")}
        if name == "remember" and result.get("remembered"):
            return {"kind": "memory", "text": result["remembered"]}
        if name == "add_note" and result.get("id"):
            return {"kind": "note", "id": result.get("id"), "text": (args or {}).get("text", "")}
        if name in ("add_to_list", "show_list", "check_off_item") and result.get("list_card"):
            return {"kind": "list", **result["list_card"]}
        if name == "set_timer" and result.get("seconds"):
            return {"kind": "timer", "seconds": result["seconds"], "label": result.get("label", ""),
                    "started": datetime.now().astimezone().isoformat(timespec="seconds")}
        if name == "translate" and result.get("text"):
            return {"kind": "translate", "source": result.get("source", ""), "text": result["text"],
                    "from": result.get("from", ""), "to": result.get("to", "")}
        if name == "get_daily_brief":
            return {"kind": "brief", "weather": result.get("weather"), "reminders": result.get("reminders") or [],
                    "lists": result.get("lists") or [], "note": result.get("latest_note")}
    except Exception:  # noqa: BLE001  (a card is a nice-to-have; never break a turn)
        return None
    return None


# --------------------------------------------------------------------------- follow-ups
_F = {  # tool -> (English, Hindi) suggestions; {place} / {query} come from the call
    "get_weather": (["Tomorrow's weather in {place}?", "Will it rain this week?", "Remind me to carry an umbrella"],
                    ["कल {place} का मौसम?", "इस हफ़्ते बारिश होगी?", "छाता ले जाने का रिमाइंडर लगाओ"]),
    "get_cricket_scores": (["What's the latest score?", "Who's batting now?", "Remind me in 30 minutes to check the score"],
                           ["अभी का स्कोर क्या है?", "अभी कौन बैटिंग कर रहा है?", "30 मिनट बाद स्कोर देखने का रिमाइंडर लगाओ"]),
    "add_reminder": (["Show my reminders", "Remind me again in an hour"],
                     ["मेरे रिमाइंडर दिखाओ", "एक घंटे बाद फिर याद दिलाना"]),
    "list_reminders": (["Cancel my next reminder", "Remind me tomorrow at 9 am"],
                       ["मेरा अगला रिमाइंडर कैंसल करो", "कल सुबह 9 बजे याद दिलाना"]),
    "add_note": (["Show my notes", "Add another note"], ["मेरे नोट्स दिखाओ", "एक और नोट जोड़ो"]),
    "remember": (["What do you remember about me?"], ["तुम्हें मेरे बारे में क्या याद है?"]),
    "list_notes": (["Add a note", "Remind me about my latest note tomorrow"],
                   ["एक नोट जोड़ो", "कल मेरे आख़िरी नोट की याद दिलाना"]),
    "web_search": (["Tell me more", "Any newer updates?", "Summarize that in one line"],
                   ["और बताओ", "कोई नई अपडेट?", "एक लाइन में बताओ"]),
    "search_documents": (["What else does it say?", "Summarize that document"],
                         ["इसमें और क्या लिखा है?", "उस डॉक्यूमेंट का सारांश बताओ"]),
    "get_current_datetime": (["What's on my reminders today?", "Weather right now?"],
                             ["आज के रिमाइंडर क्या हैं?", "अभी मौसम कैसा है?"]),
    "get_daily_brief": (["Tomorrow's weather?", "Show my reminders", "What's on my shopping list?"],
                        ["कल का मौसम?", "मेरे रिमाइंडर दिखाओ", "मेरी शॉपिंग लिस्ट में क्या है?"]),
    "add_to_list": (["What's on my shopping list?", "Remind me to go shopping at 6 pm"],
                    ["मेरी शॉपिंग लिस्ट में क्या है?", "शाम 6 बजे शॉपिंग का रिमाइंडर लगाओ"]),
    "show_list": (["Add milk to my shopping list", "Clear the done items"],
                  ["शॉपिंग लिस्ट में दूध जोड़ो", "हो चुकी चीज़ें हटाओ"]),
    "set_timer": (["Cancel the timer", "Set another timer for 10 minutes"],
                  ["टाइमर बंद करो", "10 मिनट का एक और टाइमर लगाओ"]),
}


def followups(tools: list[tuple[str, dict]], lang: str, limit: int = 3) -> list[str]:
    """Suggestions for the next turn, from the tools used (latest first). Empty when nothing fits."""
    out: list[str] = []
    for name, args in reversed(tools):
        pair = _F.get(name)
        if not pair:
            continue
        place = ((args or {}).get("location") or "").split(",")[0].strip()
        for s in pair[1 if lang == "hi" else 0]:
            if "{place}" in s and not place:
                s = s.replace(" in {place}", "").replace(" {place} का", "")
            s = s.format(place=place, query=(args or {}).get("query", ""))
            if s not in out:
                out.append(s)
    return out[:limit]
