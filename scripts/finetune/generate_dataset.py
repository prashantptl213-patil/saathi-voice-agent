"""Generate FunctionGemma fine-tuning data (JSONL) from the action registry.

Each row uses the format of Google's official fine-tuning guide (gemma.ai/models/functiongemma/fine-tuning):
    {"messages": [developer, user, assistant(tool_calls) ...], "tools": [declarations], "meta": {...}}
"meta" (action, kind, the plain utterance) is for scripts/eval/eval_actions.py; drop it before training.

What's generated, for every action in backend/actions/registry.py:
  * >= --per-action varied utterances: templates x slot values, casual phrasing, filler words, ASR-style errors
    (typos, homophones, no punctuation), and Hinglish / Hindi-English phrasing for many actions
  * negatives: questions and chat -> escalate_to_cloud_model(query)
  * missing values: the call with only what was said (fill_field{field_name}); the validator then asks the
    clarifying question ("What should I type?"), see backend/actions/layer.py
  * multi-turn confirm / cancel flows for actions that need a yes

The user turn ends with "(Now: <day date time>)" exactly like backend/actions/engine.py builds it at run time.

    python scripts/finetune/generate_dataset.py                      # -> data/finetune/train.jsonl + test.jsonl
    python scripts/finetune/generate_dataset.py --per-action 60 --test-ratio 0.15 --seed 1 --out data/finetune
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.actions import registry as reg  # noqa: E402
from backend.actions.engine import DEV_PROMPT  # noqa: E402

# ----------------------------------------------------------------------------- slot values: (spoken, value)
FIELDS = [("email", "email"), ("email address", "email address"), ("phone number", "phone number"), ("name", "name"),
          ("first name", "first name"), ("city", "city"), ("promo code", "promo code"), ("message", "message"),
          ("address", "address"), ("username", "username"), ("pincode", "pincode")]
VALUES = [("x@y.com", "x@y.com"), ("riya at gmail dot com", "riya@gmail.com"), ("98765 43210", "98765 43210"),
          ("Rahul Sharma", "Rahul Sharma"), ("Pune", "Pune"), ("SAVE20", "SAVE20"), ("hello how are you", "hello how are you"),
          ("221B Baker Street", "221B Baker Street"), ("priya123", "priya123"), ("560001", "560001")]
LABELS = ["save", "submit", "next", "cancel", "log in", "sign up", "add to cart", "buy now", "continue", "send",
          "download", "show more", "new chat", "close", "apply", "save draft", "play", "accept"]
TABS = ["documents", "notes and reminders", "settings", "latency", "reviews", "specifications", "overview", "details"]
PAGES = ["settings", "notes", "documents", "home", "profile", "cart", "orders", "chats", "help", "account"]
SITES = ["youtube", "gmail", "wikipedia", "github", "amazon", "flipkart", "cricbuzz", "netflix", "spotify",
         "youtube.com", "wikipedia.org", "linkedin"]
SECTIONS = ["privacy", "pricing", "contact", "reviews", "faq", "about", "shipping", "features"]
QUERIES = ["blue shoes", "rent agreement", "pizza", "python tutorial", "doctor appointment", "train tickets to pune",
           "birthday gift", "electricity bill", "meeting notes", "running shoes"]
FILTERS = [("price", "under 1000"), ("color", "blue"), ("brand", "nike"), ("rating", "4 stars"), ("size", "medium"),
           ("category", "books")]
SORT_FIELDS = ["price", "date", "rating", "name", "popularity", "distance"]
SELECTS = [("country", "india"), ("language", "hindi"), ("voice", "F2"), ("size", "large"), ("state", "karnataka"),
           ("gemini model", "flash"), ("speech engine", "parakeet")]
CHECKBOXES = ["newsletter", "remember me", "barge-in", "echo guard", "terms and conditions", "mute voice",
              "dark mode", "notifications"]
NOTES = ["doodh lana hai", "buy milk and bread", "call the plumber", "pay electricity bill", "book train tickets",
         "dentist on friday", "mom's birthday gift", "renew passport"]
CITIES = ["Pune", "Mumbai", "Delhi", "Bangalore", "Chennai", "Jaipur", "Kolkata", "Hyderabad"]
TEAMS = ["india vs australia", "india", "ipl", "rcb vs csk", "england vs india"]
ORD = [(1, "first"), (2, "second"), (3, "third"), (4, "fourth"), (5, "fifth")]
HI_ORD = [(1, "pehla"), (2, "doosra"), (3, "teesra")]
ZOOMS = [(50, "50"), (75, "seventy five"), (90, "90"), (110, "110"), (125, "125"), (150, "one fifty"), (150, "150"),
         (175, "175"), (200, "200"), (200, "two hundred")]


def T(*templates):
    return list(templates)


# action -> list of (template, args) generators. Templates use {slot}; args may reference the same slots.
def build(rng: random.Random, now: datetime) -> dict[str, list[tuple[str, dict]]]:
    S = defaultdict(list)

    def add(action, template, args, **slots):
        S[action].append((template.format(**slots), args))

    for _ in range(3):
        for spoken, mode in [("dark", "dark"), ("night", "dark"), ("light", "light"), ("white", "light"),
                             ("system", "system")]:
            for t in T("switch to {m} mode", "turn on {m} mode", "{m} theme please", "change the theme to {m}",
                       "use {m} mode", "make it {m} mode", "{m} mode kar do", "theme {m} karo", "{m} mode on karo"):
                add("set_theme", t, {"mode": mode}, m=spoken)
    for spoken, val in FIELDS:
        for vs, vv in VALUES:
            add("fill_field", rng.choice(T("fill the {f} field with {v}", "type {v} in {f}", "enter {v} as the {f}",
                                            "put {v} in the {f} box", "{f} mein {v} daalo", "{f} me {v} likho",
                                            "set {f} to {v}")), {"field_name": val, "value": vv}, f=spoken, v=vs)
        for t in T("clear the {f} field", "erase {f}", "empty the {f} box", "{f} saaf karo", "{f} hatao",
                   "delete what's in {f}"):
            add("clear_field", t, {"field_name": val}, f=spoken)
    for lab in LABELS:
        for t in T("click {l}", "press the {l} button", "tap on {l}", "hit {l}", "{l} pe click karo", "{l} dabao",
                   "click on {l} button"):
            add("click_element", t, {"label": lab}, l=lab)
    for tab in TABS:
        for t in T("switch to the {t} tab", "go to {t} tab", "open the {t} tab", "{t} tab kholo", "show {t} tab"):
            add("switch_tab", t, {"tab_name": tab}, t=tab)
    for p in PAGES:
        for t in T("open {p}", "go to {p}", "take me to the {p} page", "show me {p}", "{p} kholo", "{p} page pe chalo"):
            add("open_page", t, {"page_name": p}, p=p)
    for s in SITES:
        for t in T("open {s}", "go to {s}", "launch {s}", "{s} kholo", "{s} khol do", "visit {s}", "open the {s} website"):
            add("open_url", t, {"url": s}, s=s)
    for t in T("go back", "back", "previous page", "go to the previous page", "peeche jao", "wapas jao", "back jao"):
        add("go_back", t, {})
    for t in T("go forward", "forward", "next page", "aage jao", "go to the next page"):
        add("go_forward", t, {})
    for t in T("refresh the page", "reload", "refresh", "reload this page", "page refresh karo", "page reload karo"):
        add("refresh_page", t, {})
    for d, words in [("down", ["scroll down", "neeche scroll karo", "go down", "scroll niche", "move down"]),
                     ("up", ["scroll up", "upar scroll karo", "go up", "thoda upar jao", "move up"])]:
        for w in words:
            add("scroll", w, {"direction": d})
            add("scroll", w.replace("scroll", "scroll a little").replace("thoda ", ""), {"direction": d, "amount": "small"})
            add("scroll", w + " a lot", {"direction": d, "amount": "large"})
    for t, a in [("scroll to the top", {"direction": "up", "amount": "top"}), ("go to the top", {"direction": "up", "amount": "top"}),
                 ("sabse upar jao", {"direction": "up", "amount": "top"}), ("scroll to the bottom", {"direction": "down", "amount": "bottom"}),
                 ("go to the end of the page", {"direction": "down", "amount": "bottom"}),
                 ("sabse neeche jao", {"direction": "down", "amount": "bottom"})]:
        add("scroll", t, a)
    for sec in SECTIONS:
        for t in T("scroll to the {s} section", "go to {s}", "jump to {s} section", "take me to the {s} section",
                   "{s} section pe jao"):
            add("scroll_to_section", t, {"section_name": sec}, s=sec)
    for f in ["contact", "login", "message", "signup", "feedback", "payment"]:
        for t in T("submit the {f} form", "send the {f} form", "{f} form submit karo", "submit {f}"):
            add("submit_form", t, {"form_name": f}, f=f)
    for q in QUERIES:
        for t in T("search for {q}", "find {q}", "look for {q}", "{q} search karo", "{q} dhundo", "search {q}"):
            add("search", t, {"query": q}, q=q)
    for f, v in FILTERS:
        for t in T("filter by {f} {v}", "only show {v}", "filter {f} to {v}", "{f} {v} wale dikhao", "show only {f} {v}"):
            add("filter_results", t, {"field": f, "value": v}, f=f, v=v)
    for f in SORT_FIELDS:
        for t, o in [("sort by {f}", None), ("sort by {f} low to high", "asc"), ("sort by {f} high to low", "desc"),
                     ("sort by {f} descending", "desc"), ("{f} ke hisaab se sort karo", None), ("order by {f} ascending", "asc")]:
            add("sort_results", t, {"field": f, **({"order": o} if o else {})}, f=f)
    for t in T("clear all filters", "remove the filters", "reset filters", "filters hatao", "clear the search",
               "remove all filters please"):
        add("clear_filters", t, {})
    for n, w in ORD:
        for t in T("open the {w} result", "open result number {n}", "click the {w} one", "show me the {w} result"):
            add("open_result", t, {"index": n}, w=w, n=n)
    for n, w in HI_ORD:
        add("open_result", f"{w} result kholo", {"index": n})
    for t in T("read this page", "read the page aloud", "read it out", "read the screen to me", "ye page padho",
               "padh ke sunao", "can you read this aloud"):
        add("read_page_aloud", t, {})
    for t in T("summarize this page", "give me a summary of the page", "summarize", "what's the gist of this page",
               "is page ka saar batao", "tl;dr this page", "short summary of this"):
        add("summarize_page", t, {})
    for lvl, w in ZOOMS:
        for t in T("zoom to {w} percent", "set zoom to {w}", "zoom {w}%", "zoom {w} percent karo"):
            add("zoom", t, {"level": lvl}, w=w)
    for spoken, lang in [("english", "english"), ("hindi", "hindi"), ("both languages", "auto"), ("auto", "auto")]:
        for t in T("change the language to {l}", "speak in {l}", "reply in {l}", "set language to {l}",
                   "{l} mein baat karo", "language {l} kar do"):
            add("set_language", t, {"language": lang}, l=spoken)
    for spoken, size in [("bigger", "large"), ("larger", "large"), ("smaller", "small"), ("normal", "medium"),
                         ("medium", "medium"), ("large", "large"), ("small", "small")]:
        for t in T("make the font {s}", "make the text {s}", "font size {s}", "set text size to {s}", "font {s} karo"):
            add("set_font_size", t, {"size": size}, s=spoken)
    add("set_font_size", "font bada karo", {"size": "large"})
    add("set_font_size", "akshar chhote karo", {"size": "small"})
    for t in T("yes", "yes please", "yeah go ahead", "confirm", "haan", "haan kar do", "ok do it", "sure", "ji haan"):
        add("confirm_action", t, {})
    for t in T("no", "cancel", "don't do it", "nahi", "mat karo", "rehne do", "stop, cancel that", "no thanks"):
        add("cancel_action", t, {})
    for t in T("undo", "undo that", "undo the last action", "revert that", "pehle jaisa karo", "wapas karo",
               "undo last change"):
        add("undo_last_action", t, {})
    for t, a in [("help", {}), ("what can you do", {}), ("help me with reminders", {"topic": "reminders"}),
                 ("help with settings", {"topic": "settings"}), ("madad karo", {}), ("tum kya kar sakti ho", {}),
                 ("how do notes work, help", {"topic": "notes"})]:
        add("get_help", t, a)
    for p in ["notes", "documents", "settings", "latency", "chats"]:
        for t in T("open the {p} panel", "show {p} panel", "{p} panel kholo"):
            add("open_panel", t, {"panel": p}, p=p)
    add("open_panel", "close the panel", {"panel": "close"})
    add("open_panel", "panel band karo", {"panel": "close"})
    for t in T("start a new chat", "new chat", "new conversation please", "naya chat shuru karo", "nayi chat kholo",
               "fresh chat"):
        add("new_chat", t, {})
    for t, m in [("mute yourself", True), ("mute your voice", True), ("awaaz band karo", True), ("stop speaking out loud", True),
                 ("unmute", False), ("unmute your voice", False), ("awaaz chalu karo", False), ("turn the voice on", False)]:
        add("set_mute", t, {"muted": m})
    for t, o in [("open voice mode", True), ("start voice mode", True), ("voice mode kholo", True),
                 ("close voice mode", False), ("exit voice mode", False), ("voice mode band karo", False)]:
        add("voice_mode", t, {"open": o})
    for spoken, app in [("notepad", "notepad"), ("calculator", "calculator"), ("calc", "calculator"), ("paint", "paint"),
                        ("file explorer", "file_explorer"), ("windows settings", "windows_settings")]:
        for t in T("open {a}", "launch {a}", "{a} kholo", "start {a}"):
            add("open_app", t, {"app": app}, a=spoken)
    for n in NOTES:
        for t in T("write in notepad {n}", "notepad mein likho {n}", "open notepad and write {n}"):
            add("write_in_notepad", t, {"text": n}, n=n)
        for t in T("note karo {n}", "save a note: {n}", "make a note {n}", "add a note that says {n}", "likh lo {n}",
                   "yaad rakhna {n}"):
            add("add_note", t, {"text": n}, n=n)
    for t, a in [("show my notes", {}), ("list my notes", {}), ("mere notes dikhao", {}), ("notes about milk", {"query": "milk"}),
                 ("find my note about the plumber", {"query": "plumber"}), ("what notes do I have", {})]:
        add("list_notes", t, a)
    for n in NOTES:
        for mins, spoken in [(10, "10 minutes"), (30, "half an hour"), (60, "an hour"), (5, "5 minute")]:
            add("add_reminder", rng.choice(T(f"remind me in {spoken} to {{n}}", f"{spoken} baad {{n}} yaad dilana",
                                             f"set a reminder in {spoken}: {{n}}")), {"text": n, "minutes_from_now": mins}, n=n)
        tomorrow = (now + timedelta(days=1)).replace(hour=18, minute=0)
        add("add_reminder", "remind me tomorrow at 6 pm to {n}", {"text": n, "remind_at": tomorrow.strftime("%Y-%m-%d %H:%M")}, n=n)
    for t in T("show my reminders", "list reminders", "what reminders do I have", "mere reminders dikhao", "any alarms set"):
        add("list_reminders", t, {})
    for i in (1, 2, 3, 7, 12):
        for t in T("cancel reminder {i}", "delete reminder number {i}", "reminder {i} cancel karo"):
            add("cancel_reminder", t, {"reminder_id": i}, i=i)
    for t, a in [("what time is it", {}), ("what's the date today", {}), ("abhi kitne baje hain", {}), ("aaj kya din hai", {}),
                 ("time in London", {"timezone": "Europe/London"}), ("what day is it", {}), ("samay batao", {})]:
        add("get_current_datetime", t, a)
    for c in CITIES:
        for t, a in [("weather in {c}", {"location": c}), ("{c} ka mausam", {"location": c}),
                     ("will it rain in {c} tomorrow", {"location": c, "days": 2}),
                     ("kal {c} ka mausam kaisa rahega", {"location": c, "days": 2})]:
            add("get_weather", t, a, c=c)
    for t in T("what's the weather", "mausam kaisa hai", "do I need an umbrella today", "temperature right now"):
        add("get_weather", t, {})
    for q in TEAMS:
        for t in T("{q} score", "live score {q}", "{q} match ka score batao", "cricket score {q}"):
            add("get_cricket_scores", t, {"query": q}, q=q)
    for t in T("live cricket score", "cricket score batao", "what's the score"):
        add("get_cricket_scores", t, {})
    for f, o in SELECTS:
        for t in T("select {o} in {f}", "choose {o} for {f}", "set {f} to {o}", "{f} mein {o} chuno", "pick {o} from {f}"):
            add("select_option", t, {"field_name": f, "option": o}, f=f, o=o)
    for c in CHECKBOXES:
        for t, s in [("check {c}", "on"), ("tick {c}", "on"), ("turn on {c}", "on"), ("enable {c}", "on"),
                     ("{c} chalu karo", "on"), ("uncheck {c}", "off"), ("turn off {c}", "off"), ("disable {c}", "off"),
                     ("{c} band karo", "off")]:
            add("toggle_checkbox", t, {"field_name": c, "state": s}, c=c)
    return S


NEGATIVES = [
    "tell me a joke", "who won the world cup in 2011", "explain how a credit score works", "why is the sky blue",
    "what's the capital of australia", "write a poem about rain", "how do I make chai", "kya haal hai",
    "translate good morning to french", "what's 15 percent of 2400", "recommend a good book", "aaj ki news kya hai",
    "compare iphone and pixel", "what should I eat for dinner", "how far is the moon", "who is the prime minister of india",
    "tell me about yourself", "what's the meaning of serendipity", "summarize the history of rome", "how to learn python",
    "save a note and then remind me at 5", "open youtube and play a song and then mute", "kya tum mujhse shaadi karogi",
    "search the web for the latest iphone price", "search my documents for the rent agreement", "good night",
    "thank you so much", "how are you", "solve x squared minus 4 equals 0", "is it safe to eat raw eggs",
    "bitcoin price today", "write an email to my boss asking for leave", "suggest a name for my dog",
    "mujhe ek kahani sunao", "who directed sholay", "what does my resume say about python",
    "plan a trip to goa for 3 days", "how many calories in a banana", "why does my phone battery drain fast",
    "explain quantum computing simply", "what happened in the news today", "convert 100 dollars to rupees",
    "best time to visit kerala", "how do vaccines work", "debug this python error for me", "sing a song",
    "who are you", "is it a good idea to buy a car now", "dark matter kya hota hai", "teach me some hindi words"]
MISSING = [  # said what to do, not the value -> the call with what's known; the validator asks for the rest
    ("fill the email field", "fill_field", {"field_name": "email"}),
    ("type in the name box", "fill_field", {"field_name": "name"}),
    ("phone number mein daalo", "fill_field", {"field_name": "phone number"}),
    ("click the button", "click_element", {}), ("press it", "click_element", {}),
    ("search for something", "search", {}), ("search karo", "search", {}),
    ("zoom in", "zoom", {}), ("zoom karo", "zoom", {}),
    ("open a website", "open_url", {}), ("select an option in country", "select_option", {"field_name": "country"}),
    ("remind me to call mom", "add_reminder", {"text": "call mom"}),
    ("mujhe paani peena yaad dilana", "add_reminder", {"text": "paani peena"}),
    ("write in notepad", "write_in_notepad", {}), ("switch tab", "switch_tab", {}),
    ("scroll to the section", "scroll_to_section", {}), ("filter the results", "filter_results", {}),
    ("change the language", "set_language", {}), ("change the font size", "set_font_size", {}),
    ("open result", "open_result", {})]
CONFIRM_FLOWS = ["submit the contact form", "send the message form", "submit the payment form", "feedback form submit karo",
                 "submit the login form"]

FILLERS_PRE = ["", "", "", "please ", "can you ", "could you ", "hey saathi ", "um ", "uh ", "ok so ", "zara ",
               "ek kaam karo, ", "saathi, ", "jaldi se "]
FILLERS_POST = ["", "", "", " please", " now", " na", " yaar", " thanks"]
HOMOPHONES = {"scroll": "scrawl", "theme": "team", "field": "feild", "click": "klik", "search": "surch", "zoom": "zoon",
              "mode": "mod", "notepad": "note pad", "reminder": "remainder", "weather": "whether", "font": "fond"}


def noisy(text: str, rng: random.Random) -> str:
    """Casual phrasing + ASR-style errors, keeping the meaning."""
    t = rng.choice(FILLERS_PRE) + text + rng.choice(FILLERS_POST)
    r = rng.random()
    if r < 0.15:   # a homophone the speech recogniser might produce
        for a, b in HOMOPHONES.items():
            if re.search(rf"\b{a}\b", t):
                t = re.sub(rf"\b{a}\b", b, t, count=1)
                break
    elif r < 0.25:  # one typo (two letters swapped) in a long word
        words = t.split()
        idx = [i for i, w in enumerate(words) if len(w) > 4 and w.isalpha()]
        if idx:
            i = rng.choice(idx)
            w = words[i]
            j = rng.randrange(1, len(w) - 2)
            words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
            t = " ".join(words)
    if rng.random() < 0.5:
        t = t.lower()
    if rng.random() < 0.6:
        t = re.sub(r"[?.!,:]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def tool_call(name: str, args: dict) -> dict:
    return {"role": "assistant", "tool_calls": [{"type": "function", "function": {"name": name, "arguments": args}}]}


def row(text: str, name: str, args: dict, kind: str, tools: list, now: datetime, extra_turns=None) -> dict:
    user = f"{text}\n(Now: {now.strftime('%A %Y-%m-%d %H:%M')})"
    msgs = [{"role": "developer", "content": DEV_PROMPT}, {"role": "user", "content": user}, tool_call(name, args)]
    msgs += extra_turns or []
    return {"messages": msgs, "tools": tools, "meta": {"action": name, "kind": kind, "text": text, "args": args}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-action", type=int, default=40, help="utterances per action (min 30)")
    ap.add_argument("--test-ratio", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="data/finetune")
    a = ap.parse_args()
    rng = random.Random(a.seed)
    tools = [x.declaration() for x in reg.ACTIONS.values()]
    base_now = datetime(2026, 11, 23, 10, 0)
    rows, missing_templates = [], []
    per_action = max(30, a.per_action)
    for name, examples in build(rng, base_now).items():
        if name not in reg.ACTIONS:
            raise SystemExit(f"template for unknown action {name}")
        seen, out = set(), []
        for attempt in range(per_action * 30):
            text, args = examples[attempt % len(examples)] if attempt < len(examples) else rng.choice(examples)
            if attempt >= len(examples) or rng.random() < 0.5:
                text = noisy(text, rng)
            if text.lower() in seen:
                continue
            seen.add(text.lower())
            out.append((text, args))
            if len(out) >= per_action:
                break
        if len(out) < 30:
            missing_templates.append(f"{name}: only {len(out)}")
        for text, args in out:
            now = base_now + timedelta(days=rng.randrange(0, 60), minutes=rng.randrange(0, 600))
            if "remind_at" in args:  # keep "tomorrow at 6 pm" consistent with the Now line
                args = {**args, "remind_at": (now + timedelta(days=1)).replace(hour=18, minute=0).strftime("%Y-%m-%d %H:%M")}
            rows.append(row(text, name, args, "single", tools, now))
    missing = set(reg.ACTIONS) - {r["meta"]["action"] for r in rows} - {"escalate_to_cloud_model"}
    if missing or missing_templates:
        raise SystemExit(f"not enough examples: {sorted(missing)} {missing_templates}")
    for text in NEGATIVES:
        for v in {text, noisy(text, rng)}:
            rows.append(row(v, "escalate_to_cloud_model", {"query": v}, "negative", tools, base_now))
    for text, name, args in MISSING:
        rows.append(row(text, name, args, "missing", tools, base_now))
    for text in CONFIRM_FLOWS:
        form = re.search(r"(contact|message|payment|feedback|login)", text).group(1)
        for answer, final in [("yes", "confirm_action"), ("haan", "confirm_action"), ("no", "cancel_action"),
                              ("rehne do", "cancel_action")]:
            turns = [{"role": "tool", "name": "submit_form", "content": {"status": "waiting_for_confirmation"}},
                     {"role": "assistant", "content": f"Should I submit the {form} form? Say yes or no."},
                     {"role": "user", "content": answer}, tool_call(final, {})]
            rows.append(row(text, "submit_form", {"form_name": form}, "multi_turn", tools, base_now, turns))

    # split per action (and kind), so every action is in both files
    by = defaultdict(list)
    for r in rows:
        by[(r["meta"]["action"], r["meta"]["kind"])].append(r)
    train, test = [], []
    for group in by.values():
        rng.shuffle(group)
        k = max(1, round(len(group) * a.test_ratio)) if len(group) > 3 else 0
        test += group[:k]
        train += group[k:]
    rng.shuffle(train)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for fname, data in (("train.jsonl", train), ("test.jsonl", test)):
        with open(out / fname, "w", encoding="utf-8") as f:
            for r in data:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    kinds = Counter(r["meta"]["kind"] for r in rows)
    print(f"{len(rows)} examples ({dict(kinds)}) for {len(reg.ACTIONS)} actions -> "
          f"{out / 'train.jsonl'} ({len(train)}), {out / 'test.jsonl'} ({len(test)})")


if __name__ == "__main__":
    main()
