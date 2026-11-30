"""Agent eval: 25 text prompts. Checks that the expected tool is called and that the reply
language/script is right (English in -> English; Hindi/Hinglish in -> Devanagari).

    python scripts/eval/eval_agent.py              # tools are mocked (deterministic, no side effects)
    python scripts/eval/eval_agent.py --live       # call the real tools (web, weather) on a temp DB
    python scripts/eval/eval_agent.py --delay 6    # seconds between prompts (free tier ~10 requests/min)

Uses Gemini quota: about 2 requests per prompt.
"""
import argparse
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "eval.db")

# (prompt, expected tool or None, expected reply script "en" | "hi")
CASES = [
    ("What's the weather in Bangalore tomorrow?", "get_weather", "en"),
    ("Will it rain in Mumbai today?", "get_weather", "en"),
    ("kal Delhi mein baarish hogi kya", "get_weather", "hi"),
    ("बेंगलुरु में अभी तापमान कितना है?", "get_weather", "hi"),
    ("What's the live India cricket score?", "get_cricket_scores", "en"),
    ("IPL ka latest score batao", "get_cricket_scores", "hi"),
    ("Who won the last India vs Australia match?", "get_cricket_scores", "en"),
    ("Latest news about ISRO", "web_search", "en"),
    ("aaj ki badi khabrein kya hain", "web_search", "hi"),
    ("What is the current price of gold in India?", "web_search", "en"),
    ("Remind me in 10 minutes to drink water", "add_reminder", "en"),
    ("kal subah 7 baje gym ka reminder lagao", "add_reminder", "hi"),
    ("What reminders do I have?", "list_reminders", "en"),
    ("Save a note: buy milk and eggs", "add_note", "en"),
    ("ek note save karo ki meeting Friday ko hai", "add_note", "hi"),
    ("Read my notes", "list_notes", "en"),
    ("mere notes padh ke sunao", "list_notes", "hi"),
    ("Search my documents for my rent due date", "search_documents", "en"),
    ("mere documents mein office ka address dhundo", "search_documents", "hi"),
    ("What time is it right now?", "get_current_datetime", "en"),
    ("aaj kaunsa din hai", "get_current_datetime", "hi"),
    ("Tell me a fun fact about the moon", None, "en"),
    ("mujhe ek chhota sa joke sunao", None, "hi"),
    ("Hello, how are you?", None, "en"),
    ("namaste, kaise ho", None, "hi"),
]

MOCKS = {
    "get_weather": {"source": "Open-Meteo", "place": "Bangalore, Karnataka, India",
                    "now": {"condition": "partly cloudy", "temp_c": 26.1, "humidity_pct": 70},
                    "forecast": [{"date": "2026-11-20", "condition": "light rain", "max_c": 27, "min_c": 19,
                                  "rain_chance_pct": 60}]},
    "get_cricket_scores": {"source": "CricAPI", "matches": [{"match": "India vs Australia, 2nd ODI",
                                                             "status": "India won by 5 wickets",
                                                             "score": ["Australia: 281/8 in 50 overs",
                                                                       "India: 284/5 in 48.2 overs"]}]},
    "web_search": {"query": "", "results": [{"title": "Top news", "snippet": "ISRO announced a new mission today.",
                                             "url": "https://www.example.com/news", "site": "example.com"}]},
    "read_webpage": {"url": "https://www.example.com", "text": "Example page text."},
    "add_reminder": {"saved": True, "id": 1, "due": "Thursday 20 November, 07:00 AM"},
    "list_reminders": {"reminders": [{"id": 1, "text": "gym", "due_at": "2026-11-20T07:00:00+05:30"}]},
    "cancel_reminder": {"cancelled": True},
    "add_note": {"saved": True, "id": 3},
    "list_notes": {"notes": [{"id": 3, "text": "buy milk"}]},
    "delete_note": {"deleted": True},
    "search_documents": {"results": [{"source": "about-me.md", "page": None, "heading": "Home",
                                      "text": "Rent is due on the 5th of every month. Office: Koramangala, Bangalore."}]},
}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--delay", type=float, default=4.0)
    ap.add_argument("--only", type=int, default=0, help="run the first N cases")
    args = ap.parse_args()

    from backend.agent.llm import Conversation, agent
    from backend.core.text import DEVANAGARI, detect_lang, is_hindi
    from backend.tools import registry

    if not args.live:
        real_call = registry.call

        async def mock_call(name, a):
            if name == "get_current_datetime":
                return await real_call(name, a)
            return MOCKS.get(name, {"ok": True})
        registry.call = mock_call  # type: ignore[assignment]

    cases = CASES[: args.only] if args.only else CASES
    passed_tool = passed_lang = 0
    print(f"{'#':>2} {'tool ok':7} {'lang ok':7} {'ms':>6}  prompt -> tools | reply")
    for i, (prompt, want_tool, want_lang) in enumerate(cases, 1):
        t0 = time.time()
        tools, reply = [], []
        try:
            async for ev in agent.respond(Conversation(), prompt, lang=detect_lang(prompt)):
                if ev["type"] == "tool":
                    tools.append(ev["name"])
                elif ev["type"] == "text":
                    reply.append(ev["text"])
        except Exception as e:  # noqa: BLE001
            reply = [f"ERROR {type(e).__name__}: {str(e)[:120]}"]
        text = "".join(reply).strip()
        tool_ok = (want_tool in tools) if want_tool else (not tools or tools == ["get_current_datetime"])
        lang_ok = is_hindi(text) if want_lang == "hi" else (not DEVANAGARI.search(text) and bool(text))
        passed_tool += tool_ok
        passed_lang += lang_ok
        print(f"{i:>2} {'PASS' if tool_ok else 'FAIL':7} {'PASS' if lang_ok else 'FAIL':7} {int((time.time() - t0) * 1000):>6}  "
              f"{prompt!r} -> {','.join(tools) or '-'} | {text[:90]!r}")
        if i < len(cases):
            await asyncio.sleep(args.delay)
    n = len(cases)
    print(f"\nTool selection: {passed_tool}/{n} ({passed_tool / n:.0%})   "
          f"Reply language/script: {passed_lang}/{n} ({passed_lang / n:.0%})")


if __name__ == "__main__":
    asyncio.run(main())
