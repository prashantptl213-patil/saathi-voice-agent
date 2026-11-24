"""Lists (shopping, to-do, packing...) and timers, as tools Gemini can call.

"add bread and eggs to my shopping list", "what's on my to-do list?", "tick off milk", "5 minute ka timer".
Lists are stored on the server (app/tools/storage.db.py); timers run in the browser (static/js/actions/executor.js).
"""
from __future__ import annotations

import re

from backend import storage
from backend.tools.builtin import now_local
from backend.tools.registry import registry

_LIST_WORDS = re.compile(r"\b(list|lists|ki|ka|wali|waali|my|the|mera|meri)\b|लिस्ट|सूची", re.I)


def norm_list_name(name: str) -> str:
    """'My Shopping List' -> 'shopping'; empty -> 'shopping' (the most common list)."""
    n = _LIST_WORDS.sub(" ", name or "")
    n = re.sub(r"\s+", " ", n).strip(" .,-").lower()
    return n[:40] or "shopping"


def split_items(items: str) -> list[str]:
    """'bread, eggs and milk' -> ['bread', 'eggs', 'milk'] (also Hindi 'aur' / 'और')."""
    parts = re.split(r",|;|\n|\band\b|\baur\b|और|\s&\s", items or "", flags=re.I)
    out = []
    for p in parts:
        p = re.sub(r"\s+", " ", p).strip(" .")
        if p and p.lower() not in {x.lower() for x in out}:
            out.append(p[:120])
    return out[:20]


def _find_item(lst: dict, text: str, open_only: bool = True) -> dict | None:
    t = (text or "").strip().lower()
    items = [i for i in lst["items"] if not (open_only and i["done"])]
    return (next((i for i in items if i["text"].lower() == t), None)
            or next((i for i in items if t and (t in i["text"].lower() or i["text"].lower() in t)), None))


def _card(lst: dict) -> dict:
    return {"list_card": {"id": lst["id"], "name": lst["name"], "items": lst["items"]}}


@registry.register(
    "Add one or more items to a list (shopping, to-do, packing...). Creates the list if needed.",
    {"list_name": {"type": "string", "description": "Which list, e.g. 'shopping' or 'to-do'. Default shopping."},
     "items": {"type": "string", "description": "Items to add, comma-separated, e.g. 'bread, eggs, milk'."}},
    ["items"])
def add_to_list(items: str, list_name: str = "") -> dict:
    name = norm_list_name(list_name)
    texts = split_items(items)
    if not texts:
        return {"error": "No items given. Ask the user what to add."}
    lst = storage.db.ensure_list(name, now_local())
    added = storage.db.add_list_items(lst["id"], texts, now_local())
    lst = storage.db.get_list(lst["id"])
    return {"list": name, "added": added, "already_there": [t for t in texts if t not in added],
            "open_items": [i["text"] for i in lst["items"] if not i["done"]], **_card(lst)}


@registry.register(
    "Show what is on a list, or all lists when no name is given.",
    {"list_name": {"type": "string", "description": "Which list, e.g. 'shopping'. Optional."}})
def show_list(list_name: str = "") -> dict:
    if list_name:
        lst = storage.db.get_list(name=norm_list_name(list_name))
        if not lst:
            return {"list": norm_list_name(list_name), "exists": False, "open_items": [],
                    "all_lists": [x["name"] for x in storage.db.lists()]}
        return {"list": lst["name"], "open_items": [i["text"] for i in lst["items"] if not i["done"]],
                "done_items": [i["text"] for i in lst["items"] if i["done"]], **_card(lst)}
    return {"lists": [{"name": x["name"], "open_items": [i["text"] for i in x["items"] if not i["done"]]}
                      for x in storage.db.lists()]}


@registry.register(
    "Tick off (mark done) or remove an item on a list.",
    {"list_name": {"type": "string", "description": "Which list. Default shopping."},
     "item": {"type": "string", "description": "The item, as the user said it."},
     "remove": {"type": "boolean", "description": "true to delete it instead of ticking it off."}},
    ["item"])
def check_off_item(item: str, list_name: str = "", remove: bool = False) -> dict:
    lst = storage.db.get_list(name=norm_list_name(list_name))
    if not lst:
        return {"error": "That list doesn't exist yet."}
    found = _find_item(lst, item)
    if not found:
        return {"error": f"'{item}' isn't on the {lst['name']} list.",
                "open_items": [i["text"] for i in lst["items"] if not i["done"]]}
    if remove:
        storage.db.delete_list_item(found["id"])
    else:
        storage.db.update_list_item(found["id"], done=True)
    lst = storage.db.get_list(lst["id"])
    return {"list": lst["name"], "item": found["text"], "removed" if remove else "done": True,
            "open_items": [i["text"] for i in lst["items"] if not i["done"]], **_card(lst)}


@registry.register(
    "Start a countdown timer on the user's screen, e.g. for cooking. For a time of day or anything longer than a "
    "few hours, use add_reminder instead.",
    {"minutes": {"type": "number", "description": "Minutes (may be fractional)."},
     "seconds": {"type": "integer", "description": "Extra seconds."},
     "label": {"type": "string", "description": "Optional name, e.g. 'pasta'."}})
def set_timer(minutes: float = 0, seconds: int = 0, label: str = "") -> dict:
    try:
        total = int(round(float(minutes or 0) * 60 + int(seconds or 0)))
    except (TypeError, ValueError):
        return {"error": "Couldn't read the duration."}
    if not 1 <= total <= 6 * 3600:
        return {"error": "Timers can run from 1 second to 6 hours. For longer, set a reminder."}
    return timer_result(total, (label or "").strip()[:40])


def timer_result(total: int, label: str = "") -> dict:
    return {"ok": True, "seconds": total, "label": label,
            "ui_action": {"name": "set_timer", "args": {"seconds": total, "label": label}}}


def fmt_duration(total: int, lang: str = "en") -> str:
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    if lang == "hi":
        parts = [f"{h} घंटे" if h else "", f"{m} मिनट" if m else "", f"{s} सेकंड" if s else ""]
        return " ".join(p for p in parts if p)
    unit = lambda n, w: f"{n} {w}{'s' if n != 1 else ''}"  # noqa: E731
    parts = [unit(h, "hour") if h else "", unit(m, "minute") if m else "", unit(s, "second") if s else ""]
    parts = [p for p in parts if p]
    return " and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else parts[0]
