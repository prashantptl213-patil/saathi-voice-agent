"""SQLite storage for the personal-assistant tools (notes and reminders)."""
from __future__ import annotations

import calendar
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

REPEATS = ("", "daily", "weekdays", "weekly", "monthly")


def next_due(due: datetime, repeat: str, now: datetime) -> datetime:
    """The next time a repeating reminder rings after `now`."""
    def step(d: datetime) -> datetime:
        if repeat == "daily":
            return d + timedelta(days=1)
        if repeat == "weekly":
            return d + timedelta(days=7)
        if repeat == "weekdays":
            d += timedelta(days=1)
            while d.weekday() >= 5:
                d += timedelta(days=1)
            return d
        if repeat == "monthly":
            y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
            return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
        raise ValueError(repeat)
    d = step(due)
    while d <= now:
        d = step(d)
    return d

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
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,              -- a lasting fact about the user: "I'm vegetarian"
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- "shopping", "to-do", "packing"
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS list_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)
            cols = {r[1] for r in c.execute("PRAGMA table_info(reminders)").fetchall()}
            if "repeat" not in cols:   # databases from before repeating reminders
                c.execute("ALTER TABLE reminders ADD COLUMN repeat TEXT NOT NULL DEFAULT ''")
            if "pinned" not in {r[1] for r in c.execute("PRAGMA table_info(notes)").fetchall()}:
                c.execute("ALTER TABLE notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")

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
                    "SELECT * FROM notes WHERE text LIKE ? ORDER BY pinned DESC, id DESC LIMIT ?", (f"%{query}%", limit)
                ).fetchall()
            else:
                rows = c.execute("SELECT * FROM notes ORDER BY pinned DESC, id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_note(self, note_id: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
            return dict(r) if r else None

    def update_note(self, note_id: int, text: str | None = None, pinned: bool | None = None) -> dict | None:
        with self._lock, self._conn() as c:
            if c.execute("UPDATE notes SET text = COALESCE(?, text), pinned = COALESCE(?, pinned) WHERE id = ?",
                         (text, None if pinned is None else int(pinned), note_id)).rowcount == 0:
                return None
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0

    # reminders -----------------------------------------------------------
    def add_reminder(self, text: str, due: datetime, now: datetime, repeat: str = "") -> int:
        if repeat not in REPEATS:
            raise ValueError(f"repeat must be one of {REPEATS}")
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO reminders(text, due_at, created_at, repeat) VALUES (?, ?, ?, ?)",
                (text, due.isoformat(), now.isoformat(), repeat),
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

    def update_reminder(self, rid: int, text: str | None = None, due: datetime | None = None,
                        repeat: str | None = None) -> dict | None:
        """Change a pending reminder's text, time and/or repeat."""
        sets, args = [], []
        if repeat is not None:
            if repeat not in REPEATS:
                raise ValueError(f"repeat must be one of {REPEATS}")
            sets.append("repeat = ?")
            args.append(repeat)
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

    # lists (shopping, to-do...) -------------------------------------------
    def _list(self, c, row) -> dict:
        items = c.execute("SELECT id, text, done, created_at FROM list_items WHERE list_id=? ORDER BY done, id",
                          (row["id"],)).fetchall()
        return {"id": row["id"], "name": row["name"], "created_at": row["created_at"],
                "items": [{**dict(i), "done": bool(i["done"])} for i in items]}

    def lists(self) -> list[dict]:
        with self._conn() as c:
            return [self._list(c, r) for r in c.execute("SELECT * FROM lists ORDER BY id").fetchall()]

    def get_list(self, list_id: int | None = None, name: str | None = None) -> dict | None:
        with self._conn() as c:
            r = (c.execute("SELECT * FROM lists WHERE id=?", (list_id,)) if list_id is not None
                 else c.execute("SELECT * FROM lists WHERE name=?", (name,))).fetchone()
            return self._list(c, r) if r else None

    def ensure_list(self, name: str, now: datetime) -> dict:
        with self._lock, self._conn() as c:
            c.execute("INSERT OR IGNORE INTO lists(name, created_at) VALUES (?, ?)", (name, now.isoformat()))
        return self.get_list(name=name)  # type: ignore[return-value]

    def add_list_items(self, list_id: int, texts: list[str], now: datetime) -> list[str]:
        """Add items, skipping ones already open on the list (case-insensitive). Returns what was added."""
        added = []
        with self._lock, self._conn() as c:
            open_items = {r[0].lower() for r in c.execute(
                "SELECT text FROM list_items WHERE list_id=? AND done=0", (list_id,)).fetchall()}
            for t in texts:
                if t.lower() in open_items:
                    continue
                c.execute("INSERT INTO list_items(list_id, text, created_at) VALUES (?, ?, ?)", (list_id, t, now.isoformat()))
                open_items.add(t.lower())
                added.append(t)
        return added

    def update_list_item(self, item_id: int, text: str | None = None, done: bool | None = None) -> bool:
        sets, args = [], []
        if text is not None:
            sets.append("text=?")
            args.append(text)
        if done is not None:
            sets.append("done=?")
            args.append(1 if done else 0)
        if not sets:
            return False
        with self._lock, self._conn() as c:
            return c.execute(f"UPDATE list_items SET {', '.join(sets)} WHERE id=?", (*args, item_id)).rowcount > 0

    def delete_list_item(self, item_id: int) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM list_items WHERE id=?", (item_id,)).rowcount > 0

    def clear_done(self, list_id: int) -> int:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM list_items WHERE list_id=? AND done=1", (list_id,)).rowcount

    def delete_list(self, list_id: int) -> bool:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM list_items WHERE list_id=?", (list_id,))
            return c.execute("DELETE FROM lists WHERE id=?", (list_id,)).rowcount > 0

    def clear_all(self) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM notes")
            c.execute("DELETE FROM reminders")
            c.execute("DELETE FROM list_items")
            c.execute("DELETE FROM lists")
            c.execute("DELETE FROM memories")

    def pop_due_reminders(self, now: datetime, only_id: int | None = None) -> list[dict]:
        """Return pending reminders whose time has come: one-off ones are marked done, repeating ones move to
        their next time. `only_id` handles one reminder the phone app has just rung (its clock may be a bit ahead)."""
        out = []
        sql, args = "SELECT * FROM reminders WHERE status='pending'", ()
        if only_id is not None:
            sql, args, now = sql + " AND id=?", (only_id,), now + timedelta(minutes=2)
        with self._lock, self._conn() as c:
            for r in c.execute(sql, args).fetchall():
                try:
                    due = datetime.fromisoformat(r["due_at"])
                except ValueError:
                    continue
                if due <= now:
                    out.append(dict(r))
                    if r["repeat"]:
                        c.execute("UPDATE reminders SET due_at=? WHERE id=?",
                                  (next_due(due, r["repeat"], now).isoformat(), r["id"]))
                    else:
                        c.execute("UPDATE reminders SET status='done' WHERE id=?", (r["id"],))
        return out

    # memory: lasting facts about the user ------------------------------------
    def memories(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM memories ORDER BY id").fetchall()]

    def add_memory(self, text: str, now: datetime) -> dict:
        with self._lock, self._conn() as c:
            r = c.execute("SELECT * FROM memories WHERE lower(text)=lower(?)", (text,)).fetchone()
            if r:
                return dict(r)
            cur = c.execute("INSERT INTO memories(text, created_at) VALUES (?, ?)", (text, now.isoformat()))
            return {"id": int(cur.lastrowid), "text": text, "created_at": now.isoformat()}

    def update_memory(self, mid: int, text: str) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("UPDATE memories SET text=? WHERE id=?", (text, mid)).rowcount > 0

    def delete_memory(self, mid: int) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM memories WHERE id=?", (mid,)).rowcount > 0

    # web push subscriptions + small settings ----------------------------------
    def add_push_sub(self, endpoint: str, p256dh: str, auth: str, now: datetime) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO push_subs(endpoint, p256dh, auth, created_at) VALUES (?, ?, ?, ?) "
                      "ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth",
                      (endpoint, p256dh, auth, now.isoformat()))

    def push_subs(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM push_subs").fetchall()]

    def delete_push_sub(self, endpoint: str) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,)).rowcount > 0

    def kv_get(self, key: str) -> str | None:
        with self._conn() as c:
            r = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            return r[0] if r else None

    def kv_set(self, key: str, value: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (key, value))
