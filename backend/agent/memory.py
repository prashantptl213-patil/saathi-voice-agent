"""Long-term memory: lasting facts about the user ("I'm vegetarian", "my sister's birthday is 12 March").

Facts are stored locally (app/tools/storage.db.py) and added to Gemini's instructions on every turn, so Saathi can
use them later. The user sees and edits them in Settings -> Memory, and can switch memory off.
"""
from __future__ import annotations

from backend import storage
from backend.tools.builtin import now_local
from backend.tools.registry import registry

MAX_FACTS = 40          # newest first if there are more
MAX_CHARS = 2500        # keeps the prompt small


def memory_block() -> str:
    facts = storage.db.memories()[-MAX_FACTS:]
    if not facts:
        return ""
    lines, size = [], 0
    for f in reversed(facts):          # newest first, then restore order
        line = f"- {f['text']}"
        if size + len(line) > MAX_CHARS:
            break
        lines.append(line)
        size += len(line)
    return ("\n\nWHAT YOU KNOW ABOUT THE USER (they asked you to remember these; use them when relevant, don't recite "
            "them unprompted):\n" + "\n".join(reversed(lines)))


@registry.register(
    "Remember a lasting fact about the user for future conversations: preferences, diet, family, birthdays, "
    "work, important dates. Use when the user says 'remember that…' or shares something clearly worth keeping. "
    "Not for to-dos (add_note) or timed alerts (add_reminder).",
    {"fact": {"type": "string", "description": "The fact in third person, short, e.g. 'Is vegetarian'."}}, ["fact"])
def remember(fact: str) -> dict:
    fact = (fact or "").strip().rstrip(".")[:300]
    if not fact:
        return {"error": "Nothing to remember."}
    m = storage.db.add_memory(fact, now_local())
    return {"remembered": m["text"], "id": m["id"], "total": len(storage.db.memories())}


@registry.register(
    "Forget something you remembered about the user ('forget that I'm vegetarian', 'forget my address').",
    {"about": {"type": "string", "description": "Words from the fact to forget."}}, ["about"])
def forget(about: str) -> dict:
    words = [w for w in (about or "").lower().split() if len(w) > 2]
    if not words:
        return {"error": "Ask the user what to forget."}
    hits = [m for m in storage.db.memories() if all(w in m["text"].lower() for w in words)] or \
           [m for m in storage.db.memories() if any(w in m["text"].lower() for w in words)]
    if not hits:
        return {"forgotten": [], "note": "Nothing matched."}
    if len(hits) > 3:
        return {"error": "That matches several things; ask which one.", "matches": [m["text"] for m in hits[:6]]}
    for m in hits:
        storage.db.delete_memory(m["id"])
    return {"forgotten": [m["text"] for m in hits]}
