"""All tools the voice agent can call. Every tool is free; optional free keys (CricAPI, Currents) improve some."""
from __future__ import annotations

import asyncio
import html
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from backend import storage
from backend.core.config import settings
from backend.tools.registry import registry

HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) voice-agent/1.0"}


def now_local() -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


# ----------------------------------------------------------------------------
# Time
# ----------------------------------------------------------------------------
@registry.register(
    "Current local date, day and time.",
    {"timezone": {"type": "string", "description": "IANA timezone, e.g. Asia/Kolkata. Optional."}},
)
def get_current_datetime(timezone: str = "") -> dict:
    try:
        tz = ZoneInfo(timezone) if timezone else ZoneInfo(settings.timezone)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo(settings.timezone)
    n = datetime.now(tz)
    return {"datetime": n.isoformat(timespec="minutes"), "day": n.strftime("%A"),
            "readable": n.strftime("%A, %d %B %Y, %I:%M %p"), "timezone": str(tz)}


# ----------------------------------------------------------------------------
# Weather — Open-Meteo (free, no key)
# ----------------------------------------------------------------------------
WMO = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers",
    81: "showers", 82: "violent showers", 85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}


# Open-Meteo knows the official names ("Bangalore" alone resolves to a town in Pakistan).
_CITY_ALIASES = {"bangalore": "Bengaluru", "banglore": "Bengaluru", "bengalooru": "Bengaluru", "bombay": "Mumbai",
                 "calcutta": "Kolkata", "madras": "Chennai", "gurgaon": "Gurugram", "dilli": "Delhi",
                 "poona": "Pune", "baroda": "Vadodara", "trivandrum": "Thiruvananthapuram", "mysore": "Mysuru",
                 "mangalore": "Mangaluru", "benares": "Varanasi", "banaras": "Varanasi", "cochin": "Kochi"}


async def _geocode(client: httpx.AsyncClient, location: str) -> dict | None:
    """Resolve a city name before calling the forecast API (prefers Indian matches)."""
    name = re.sub(r",?\s*(india|bharat)$", "", location.strip(), flags=re.I).strip() or location
    name = _CITY_ALIASES.get(name.lower(), name)
    g = await client.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": name, "count": 10, "language": "en", "format": "json"})
    g.raise_for_status()
    results = g.json().get("results") or []
    if not results:
        return None
    india = [r for r in results if r.get("country_code") == "IN"]
    pool = india or results
    return max(pool, key=lambda r: r.get("population") or 0)


@registry.register(
    "Current weather + daily forecast for a city (weather, rain, temperature, umbrella, mausam).",
    {
        "location": {"type": "string", "description": "City in English, e.g. 'Bangalore'. Default: user's city."},
        "days": {"type": "integer", "description": "Forecast days 1-7 (default 1; 2 for tomorrow)."},
    },
    cache_ttl=lambda: settings.cache_weather_s,
)
async def get_weather(location: str = "", days: int = 1) -> dict:
    location = (location or settings.default_city).strip()
    try:
        days = max(1, min(int(days or 1), 7))
    except (TypeError, ValueError):
        days = 1
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=UA) as client:
        place = await _geocode(client, location)
        if place is None:
            return {"error": f"Could not find a place called '{location}'. Ask the user which city they mean."}
        f = await client.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": place["latitude"], "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto", "forecast_days": days,
        })
        f.raise_for_status()
        data = f.json()
    cur = data.get("current", {})
    daily = data.get("daily", {})
    forecast = []
    for i, day in enumerate(daily.get("time", [])):
        forecast.append({
            "date": day,
            "condition": WMO.get(daily["weather_code"][i], "unknown"),
            "max_c": daily["temperature_2m_max"][i],
            "min_c": daily["temperature_2m_min"][i],
            "rain_chance_pct": daily["precipitation_probability_max"][i],
        })
    return {
        "source": "Open-Meteo",
        "place": f"{place.get('name')}, {place.get('admin1', '')}, {place.get('country', '')}".strip(", "),
        "now": {
            "condition": WMO.get(cur.get("weather_code"), "unknown"),
            "temp_c": cur.get("temperature_2m"),
            "feels_like_c": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "precip_mm": cur.get("precipitation"),
        },
        "forecast": forecast,
    }


# ----------------------------------------------------------------------------
# Web search — DuckDuckGo via the `ddgs` package (free, no key)
# ----------------------------------------------------------------------------
def _ddgs():
    try:
        from ddgs import DDGS
    except ImportError:  # older package name
        from duckduckgo_search import DDGS  # type: ignore
    return DDGS()


def _search_sync(query: str, max_results: int, news: bool) -> list[dict]:
    d = _ddgs()
    if news:
        rows = d.news(query, region="in-en", max_results=max_results)
        return [{"title": r.get("title"), "snippet": r.get("body"), "url": r.get("url"),
                 "source": r.get("source"), "date": r.get("date")} for r in rows]
    rows = d.text(query, region="in-en", max_results=max_results)
    return [{"title": r.get("title"), "snippet": r.get("body"), "url": r.get("href")} for r in rows]


@registry.register(
    "Web search for current info: news, facts, prices, people, events, anything recent or uncertain.",
    {
        "query": {"type": "string", "description": "Search query (English works best)."},
        "news": {"type": "boolean", "description": "True for latest news/headlines."},
        "max_results": {"type": "integer", "description": "1-8, default 5."},
    },
    required=["query"],
    cache_ttl=lambda: settings.cache_search_s,
)
async def web_search(query: str, news: bool = False, max_results: int = 5) -> dict:
    max_results = max(1, min(int(max_results or 5), 8))
    news = bool(news) or bool(_NEWS_QUERY.search(query or ""))
    if news and settings.currents_api_key:
        # Currents and DuckDuckGo side by side, then merged: Currents first, web results fill the gaps
        cur, web = await asyncio.gather(_currents_news(query, max_results), _ddg(query, max_results, True),
                                        return_exceptions=True)
        cur = [] if isinstance(cur, BaseException) else cur
        if isinstance(web, BaseException):
            if not cur:
                raise web
            web = []
        results = _merge(cur, web, max_results)
        sources = (["Currents API"] if cur else []) + (["web search"] if web else [])
        return {"query": query, "source": " + ".join(sources), "results": results}
    return {"query": query, "results": await _ddg(query, max_results, news)}


# "news", "headlines", "khabar"... in the query means a news search even if the model didn't say so
_NEWS_QUERY = re.compile(r"\b(news|headlines?|khabar|khabren|samachar|breaking)\b", re.I)


async def _ddg(query: str, max_results: int, news: bool) -> list[dict]:
    try:
        results = await asyncio.to_thread(_search_sync, query, max_results, news)
    except Exception:
        if not news:
            raise
        results = await asyncio.to_thread(_search_sync, query, max_results, False)  # news endpoint is flakier
    for r in results:
        r["site"] = _site(r.get("url") or "")
    return results


def _merge(first: list[dict], second: list[dict], limit: int) -> list[dict]:
    """Interleave two result lists, dropping repeats (same URL or same title)."""
    out, seen = [], set()
    for pair in zip(first + [None] * len(second), second + [None] * len(first)):
        for r in pair:
            if not r:
                continue
            keys = {(r.get("url") or "").split("?")[0].rstrip("/").lower(), re.sub(r"\W+", "", (r.get("title") or "").lower())} - {""}
            if keys & seen:
                continue
            seen |= keys
            out.append(r)
    return out[:limit]


# Currents API (free key, 600 calls/day). The key goes in a header so it never shows up in URLs or logs.
CURRENTS = "https://api.currentsapi.services/v1"
_HEADLINE_WORDS = re.compile(r"\b(latest|today'?s?|top|news|headlines?|khabar|khabren|aaj ki)\b", re.I)


async def _currents_news(query: str, max_results: int) -> list[dict]:
    keywords = re.sub(r"\s+", " ", _HEADLINE_WORDS.sub(" ", query or "")).strip()
    params = {"language": "en"}
    if keywords:
        url = f"{CURRENTS}/search"
        params["keywords"] = keywords
    else:  # "latest news" with no topic -> Indian headlines
        url = f"{CURRENTS}/latest-news"
        params["country"] = "IN"
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers={**UA, "Authorization": settings.currents_api_key}) as client:
        r = await client.get(url, params=params)
        r.raise_for_status()
        rows = r.json().get("news") or []
    return [{"title": n.get("title"), "snippet": (n.get("description") or "")[:300], "url": n.get("url"),
             "source": _site(n.get("url") or ""), "date": (n.get("published") or "")[:16], "site": _site(n.get("url") or "")}
            for n in rows[:max_results]]


def _site(url: str) -> str:
    m = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return m.group(1) if m else ""


@registry.register(
    "Read a web page's main text (after web_search, when snippets are not enough).",
    {"url": {"type": "string", "description": "Full http(s) URL."}},
    required=["url"],
    cache_ttl=lambda: settings.cache_search_s,
)
async def read_webpage(url: str) -> dict:
    if not re.match(r"https?://", url or ""):
        return {"error": "Not a valid http(s) URL."}
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=UA, follow_redirects=True) as client:
        r = await client.get(url)
        r.raise_for_status()
        body = r.text
    body = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", body)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", body))
    text = re.sub(r"\s+", " ", text).strip()
    return {"url": url, "text": text[:3500]}


# ----------------------------------------------------------------------------
# Cricket — CricAPI free key (100 calls/day) if set, otherwise web search
# ----------------------------------------------------------------------------
@registry.register(
    "Live/recent cricket scores and results (cricket, IPL, India match).",
    {"query": {"type": "string", "description": "Team, series or match, e.g. 'India vs Australia', 'IPL'. Optional."}},
    cache_ttl=lambda: settings.cache_cricket_s,
)
async def get_cricket_scores(query: str = "") -> dict:
    query = (query or "").strip()
    if settings.cricapi_key:
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers=UA) as client:
                r = await client.get("https://api.cricapi.com/v1/currentMatches",
                                     params={"apikey": settings.cricapi_key, "offset": 0})
                r.raise_for_status()
                payload = r.json()
            matches = payload.get("data") or []
            words = [w.lower() for w in re.findall(r"\w+", query) if w.lower() not in {"vs", "v", "match", "score"}]
            out = []
            for m in matches:
                hay = " ".join([m.get("name", ""), " ".join(m.get("teams") or []), m.get("matchType", "")]).lower()
                if words and not any(w in hay for w in words):
                    continue
                out.append({
                    "match": m.get("name"), "type": m.get("matchType"), "status": m.get("status"),
                    "venue": m.get("venue"), "date": m.get("date"),
                    "score": [f"{s.get('inning')}: {s.get('r')}/{s.get('w')} in {s.get('o')} overs"
                              for s in (m.get("score") or [])],
                })
            if out:
                return {"source": "CricAPI", "matches": out[:6]}
        except Exception:  # noqa: BLE001
            pass  # fall through to web search
    q = f"{query} cricket live score" if query else "live cricket score today"
    res = await web_search(q, news=True, max_results=6)
    sites = sorted({r.get("site") or r.get("source") or "" for r in res["results"]} - {""})
    res["source"] = ("web search: " + ", ".join(sites))[:90]
    return res


# ----------------------------------------------------------------------------
# Notes
# ----------------------------------------------------------------------------
@registry.register("Save a personal note.",
                   {"text": {"type": "string", "description": "The note content."}}, required=["text"])
def add_note(text: str) -> dict:
    if not (text or "").strip():
        return {"error": "Empty note. Ask the user what to write."}
    nid = storage.db.add_note(text.strip(), now_local())
    return {"saved": True, "id": nid}


@registry.register(
    "List or search the user's saved notes.",
    {"query": {"type": "string", "description": "Optional keyword filter."},
     "limit": {"type": "integer", "description": "Max notes, default 10."}},
)
def list_notes(query: str = "", limit: int = 10) -> dict:
    return {"notes": storage.db.list_notes(int(limit or 10), query or "")}


@registry.register("Delete a note by id.", {"note_id": {"type": "integer", "description": "Note id."}},
                   required=["note_id"])
def delete_note(note_id: int) -> dict:
    return {"deleted": storage.db.delete_note(int(note_id))}


# ----------------------------------------------------------------------------
# Reminders (the server speaks them out loud when due)
# ----------------------------------------------------------------------------
def _parse_due(remind_at: str, minutes_from_now: float | None) -> datetime:
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    if minutes_from_now not in (None, "", 0):
        return now + timedelta(minutes=float(minutes_from_now))
    s = (remind_at or "").strip().replace("T", " ")
    if not s:
        raise ValueError("Give remind_at or minutes_from_now")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%H:%M"):
        try:
            dt = datetime.strptime(s[:19], fmt)
            if fmt == "%H:%M":
                dt = now.replace(hour=dt.hour, minute=dt.minute, second=0, microsecond=0)
                if dt <= now:
                    dt += timedelta(days=1)
                return dt
            return dt.replace(tzinfo=tz)
        except ValueError:
            continue
    dt = datetime.fromisoformat(remind_at)
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


@registry.register(
    "Set a reminder, spoken aloud when due (and a phone notification if enabled). Give EITHER minutes_from_now "
    "OR remind_at (local time). Must be in the future. Use repeat for 'every day', 'every Monday', 'weekdays'.",
    {
        "text": {"type": "string", "description": "What to remind about."},
        "remind_at": {"type": "string", "description": "Local time 'YYYY-MM-DD HH:MM' (24h) or 'HH:MM'."},
        "minutes_from_now": {"type": "number", "description": "Relative delay in minutes."},
        "repeat": {"type": "string", "enum": ["daily", "weekdays", "weekly", "monthly"],
                   "description": "Optional: repeat the reminder. weekly = same weekday as the first time."},
    },
    required=["text"],
)
def add_reminder(text: str, remind_at: str = "", minutes_from_now: float | None = None, repeat: str = "") -> dict:
    if not (text or "").strip():
        return {"error": "No reminder text. Ask the user what to remind them about."}
    try:
        due = _parse_due(remind_at, minutes_from_now)
    except (TypeError, ValueError):
        return {"error": "Could not understand the time. Ask the user when exactly (e.g. 'in 10 minutes' or '6:30 PM')."}
    now = now_local()
    if due <= now + timedelta(seconds=20):
        return {"error": f"That time is not in the future (it is now {now.strftime('%I:%M %p, %d %B')}). "
                         "Ask the user for a future time."}
    if due - now > timedelta(days=366):
        return {"error": "That is more than a year away. Confirm the date with the user."}
    repeat = (repeat or "").strip().lower()
    if repeat not in ("", "daily", "weekdays", "weekly", "monthly"):
        repeat = ""
    rid = storage.db.add_reminder(text.strip(), due, now_local(), repeat)
    return {"saved": True, "id": rid, "due": due.strftime("%A %d %B, %I:%M %p"), "repeat": repeat}


@registry.register("List upcoming reminders.")
def list_reminders() -> dict:
    return {"reminders": storage.db.list_reminders()}


@registry.register("Cancel a reminder by id.", {"reminder_id": {"type": "integer", "description": "Reminder id."}},
                   required=["reminder_id"])
def cancel_reminder(reminder_id: int) -> dict:
    return {"cancelled": storage.db.cancel_reminder(int(reminder_id))}


# ----------------------------------------------------------------------------
# Personal documents (RAG)
# ----------------------------------------------------------------------------
@registry.register(
    "Search the user's personal documents (PDFs, resumes, bills, manuals...). Use for 'my' files "
    "or info only the user would have.",
    {"query": {"type": "string", "description": "What to look for, in English or Hindi."},
     "top_k": {"type": "integer", "description": "Number of passages, default 4."}},
    required=["query"],
)
async def search_documents(query: str, top_k: int = 4) -> dict:
    from backend.agent.rag import rag

    hits = await asyncio.to_thread(rag.search, query, int(top_k or 4))
    if not hits:
        return {"results": [], "note": "No matching documents. Upload files in the Documents panel."}
    return {"results": [{"source": h["source"], "page": h.get("page"), "heading": h.get("heading") or None,
                         "text": h["text"], "score": round(h["score"], 3)} for h in hits]}
