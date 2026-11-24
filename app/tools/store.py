"""SQLite storage for the personal-assistant tools (notes and reminders)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,          -- ISO 8601 with offset
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'   -- pending | done | cancelled
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # notes -------------------------------------------------------------
    def add_note(self, text: str, now: datetime) -> int:
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO notes(text, created_at) VALUES (?, ?)", (text, now.isoformat()))
            return int(cur.lastrowid)

    def list_notes(self, limit: int = 10, query: str = "") -> list[dict]:
        with self._conn() as c:
            if query:
                rows = c.execute(
                    "SELECT * FROM notes WHERE text LIKE ? ORDER BY id DESC LIMIT ?", (f"%{query}%", limit)
                ).fetchall()
            else:
                rows = c.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_note(self, note_id: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
            return dict(r) if r else None

    def update_note(self, note_id: int, text: str) -> dict | None:
        with self._lock, self._conn() as c:
            if c.execute("UPDATE notes SET text = ? WHERE id = ?", (text, note_id)).rowcount == 0:
                return None
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0

    # reminders -----------------------------------------------------------
    def add_reminder(self, text: str, due: datetime, now: datetime) -> int:
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO reminders(text, due_at, created_at) VALUES (?, ?, ?)",
                (text, due.isoformat(), now.isoformat()),
            )
            return int(cur.lastrowid)

    def list_reminders(self, include_done: bool = False) -> list[dict]:
        with self._conn() as c:
            q = "SELECT * FROM reminders"
            if not include_done:
                q += " WHERE status = 'pending'"
            q += " ORDER BY due_at"
            return [dict(r) for r in c.execute(q).fetchall()]

    def get_reminder(self, rid: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM reminders WHERE id = ?", (rid,)).fetchone()
            return dict(r) if r else None

    def update_reminder(self, rid: int, text: str | None = None, due: datetime | None = None) -> dict | None:
        """Change a pending reminder's text and/or time."""
        sets, args = [], []
        if text is not None:
            sets.append("text = ?")
            args.append(text)
        if due is not None:
            sets.append("due_at = ?")
            args.append(due.isoformat())
        if sets:
            with self._lock, self._conn() as c:
                n = c.execute(f"UPDATE reminders SET {', '.join(sets)} WHERE id = ? AND status = 'pending'",
                              (*args, rid)).rowcount
                if n == 0:
                    return None
        return self.get_reminder(rid)

    def cancel_reminder(self, rid: int) -> bool:
        with self._lock, self._conn() as c:
            return c.execute(
                "UPDATE reminders SET status='cancelled' WHERE id=? AND status='pending'", (rid,)
            ).rowcount > 0

    def clear_all(self) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM notes")
            c.execute("DELETE FROM reminders")

    def pop_due_reminders(self, now: datetime) -> list[dict]:
        """Return pending reminders whose time has come and mark them done."""
        out = []
        with self._lock, self._conn() as c:
            for r in c.execute("SELECT * FROM reminders WHERE status='pending'").fetchall():
                try:
                    due = datetime.fromisoformat(r["due_at"])
                except ValueError:
                    continue
                if due <= now:
                    out.append(dict(r))
                    c.execute("UPDATE reminders SET status='done' WHERE id=?", (r["id"],))
        return out
