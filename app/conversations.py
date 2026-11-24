"""Persistent chat history (SQLite): conversations + messages.

Shares the data/assistant.db file with notes/reminders. Each WebSocket session binds to
one conversation; its last N turns are loaded back into Gemini context.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT 'New chat',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,              -- user | assistant
    text TEXT NOT NULL,              -- what goes to the LLM (normalized for user turns)
    raw_text TEXT,                   -- what STT heard (shown in the UI)
    meta TEXT,                       -- JSON: tools, citations, latency, lang, interrupted
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
"""


def title_from_text(text: str, words: int = 6) -> str:
    w = re.sub(r"\s+", " ", text).strip().split(" ")
    t = " ".join(w[:words]).strip(" ,.!?।")
    return (t[:1].upper() + t[1:] if t else "New chat")[:60] + ("…" if len(w) > words else "")


class ConversationStore:
    def __init__(self, path: Path, tz: str = "Asia/Kolkata") -> None:
        self.path = path
        self.tz = ZoneInfo(tz)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _now(self) -> str:
        return datetime.now(self.tz).isoformat(timespec="seconds")

    @staticmethod
    def _conv(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["pinned"] = bool(d["pinned"])
        return d

    @staticmethod
    def _msg(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["meta"] = json.loads(d["meta"]) if d.get("meta") else {}
        return d

    # -- conversations -------------------------------------------------
    def create(self, title: str | None = None) -> dict:
        cid, now = uuid.uuid4().hex[:16], self._now()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
                      (cid, (title or "New chat")[:80], now, now))
        return self.get(cid)  # type: ignore[return-value]

    def get(self, cid: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
            return self._conv(r) if r else None

    def list(self, q: str = "", limit: int = 200) -> list[dict]:
        with self._conn() as c:
            if q:
                like = f"%{q}%"
                rows = c.execute(
                    "SELECT DISTINCT c.* FROM conversations c LEFT JOIN messages m ON m.conversation_id=c.id "
                    "WHERE c.title LIKE ? OR m.text LIKE ? OR m.raw_text LIKE ? "
                    "ORDER BY c.pinned DESC, c.updated_at DESC LIMIT ?", (like, like, like, limit)).fetchall()
            else:
                rows = c.execute("SELECT * FROM conversations ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                                 (limit,)).fetchall()
            return [self._conv(r) for r in rows]

    def update(self, cid: str, title: str | None = None, pinned: bool | None = None) -> dict | None:
        sets, args = [], []
        if title is not None:
            sets.append("title=?")
            args.append(title.strip()[:80] or "New chat")
        if pinned is not None:
            sets.append("pinned=?")
            args.append(1 if pinned else 0)
        if sets:
            with self._lock, self._conn() as c:
                c.execute(f"UPDATE conversations SET {', '.join(sets)} WHERE id=?", (*args, cid))
        return self.get(cid)

    def delete(self, cid: str) -> bool:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM messages WHERE conversation_id=?", (cid,))
            return c.execute("DELETE FROM conversations WHERE id=?", (cid,)).rowcount > 0

    def clear_all(self) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM messages")
            c.execute("DELETE FROM conversations")

    # -- messages ------------------------------------------------------
    def add_message(self, cid: str, role: str, text: str, raw_text: str | None = None,
                    meta: dict | None = None) -> dict:
        now = self._now()
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO messages(conversation_id, role, text, raw_text, meta, created_at) VALUES (?,?,?,?,?,?)",
                (cid, role, text, raw_text, json.dumps(meta or {}, ensure_ascii=False, default=str), now))
            c.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, cid))
            mid = int(cur.lastrowid)
        return {"id": mid, "conversation_id": cid, "role": role, "text": text, "raw_text": raw_text,
                "meta": meta or {}, "created_at": now}

    def messages(self, cid: str, before: int | None = None, limit: int = 50) -> list[dict]:
        """Oldest-first page of messages; `before` = load older than this message id."""
        with self._conn() as c:
            if before:
                rows = c.execute("SELECT * FROM messages WHERE conversation_id=? AND id<? ORDER BY id DESC LIMIT ?",
                                 (cid, before, limit)).fetchall()
            else:
                rows = c.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
                                 (cid, limit)).fetchall()
            return [self._msg(r) for r in reversed(rows)]

    def count(self, cid: str) -> int:
        with self._conn() as c:
            return int(c.execute("SELECT COUNT(*) FROM messages WHERE conversation_id=?", (cid,)).fetchone()[0])

    def last_turns(self, cid: str, turns: int) -> list[dict]:
        """Messages covering the last N user turns, oldest first (for Gemini context)."""
        msgs = self.messages(cid, limit=max(2, turns * 2 + 2))
        users = [i for i, m in enumerate(msgs) if m["role"] == "user"]
        if len(users) > turns:
            msgs = msgs[users[-turns]:]
        return msgs

    def get_message(self, cid: str, mid: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM messages WHERE conversation_id=? AND id=?", (cid, mid)).fetchone()
            return self._msg(r) if r else None

    def delete_message(self, cid: str, mid: int) -> list[int]:
        """Delete one message. Deleting your own message also deletes the replies to it (up to your next
        message), so the conversation stays a sequence of question/answer turns. Returns the deleted ids."""
        with self._lock, self._conn() as c:
            m = c.execute("SELECT id, role FROM messages WHERE conversation_id=? AND id=?", (cid, mid)).fetchone()
            if not m:
                return []
            ids = [mid]
            if m["role"] == "user":
                nxt = c.execute("SELECT MIN(id) FROM messages WHERE conversation_id=? AND id>? AND role='user'",
                                (cid, mid)).fetchone()[0]
                q = "SELECT id FROM messages WHERE conversation_id=? AND id>? AND role!='user'"
                args: tuple = (cid, mid)
                if nxt:
                    q += " AND id<?"
                    args = (cid, mid, nxt)
                ids += [r[0] for r in c.execute(q, args).fetchall()]
            c.execute(f"DELETE FROM messages WHERE id IN ({','.join('?' * len(ids))})", ids)
            return ids

    def truncate_from(self, cid: str, mid: int) -> int:
        """Delete message `mid` and everything after it (editing a message replaces the rest of the chat)."""
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM messages WHERE conversation_id=? AND id>=?", (cid, mid)).rowcount

    def export_markdown(self, cid: str, assistant: str = "Saathi") -> str | None:
        conv = self.get(cid)
        if not conv:
            return None
        with self._conn() as c:
            rows = [self._msg(r) for r in c.execute(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (cid,)).fetchall()]
        out = [f"# {conv['title']}", "", f"_Exported from {assistant} · {conv['created_at'][:10]}_", ""]
        for m in rows:
            who = "You" if m["role"] == "user" else assistant
            out += [f"**{who}** · {m['created_at'][:16].replace('T', ' ')}", "", m["raw_text"] or m["text"], ""]
        return "\n".join(out)

    def pop_last_reply(self, cid: str) -> dict | None:
        """Delete assistant messages after the last user message; return that user message."""
        with self._lock, self._conn() as c:
            u = c.execute("SELECT * FROM messages WHERE conversation_id=? AND role='user' ORDER BY id DESC LIMIT 1",
                          (cid,)).fetchone()
            if not u:
                return None
            c.execute("DELETE FROM messages WHERE conversation_id=? AND id>?", (cid, u["id"]))
            return self._msg(u)
