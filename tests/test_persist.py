"""Bucket persistence with an in-memory fake GCS (no network)."""
import asyncio
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.core import persist  # noqa: E402
from backend.core.config import settings  # noqa: E402


class FakeGCS:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.uploads = 0

    def list(self, prefix):
        return [k for k in self.objects if k.startswith(prefix)]

    def download(self, name):
        return self.objects[name]

    def upload(self, name, data):
        self.uploads += 1
        self.objects[name] = data

    def delete(self, name):
        self.objects.pop(name, None)


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "data" / "assistant.db")
    monkeypatch.setattr(settings, "docs_dir", tmp_path / "data" / "docs")
    monkeypatch.setattr(settings, "index_dir", tmp_path / "data" / "index")
    for p in (settings.docs_dir, settings.index_dir):
        p.mkdir(parents=True)


def test_sync_uploads_changes_and_deletes(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    con = sqlite3.connect(settings.db_path)
    con.execute("create table t(x)")
    con.execute("insert into t values (42)")
    con.commit()
    (settings.docs_dir / "a.md").write_text("hello")
    g = FakeGCS()
    s = persist.Syncer(g, "saathi")
    assert s.sync() == 2 and set(g.objects) == {"saathi/db/assistant.db", "saathi/docs/a.md"}
    assert s.sync() == 0                      # nothing changed -> no API calls
    (settings.docs_dir / "a.md").unlink()
    assert s.sync() == 1 and "saathi/docs/a.md" not in g.objects
    con.close()

    # a fresh container restores the DB from the bucket
    settings.db_path.unlink()
    s2 = persist.Syncer(g, "saathi")
    assert s2.restore() == 1
    assert sqlite3.connect(settings.db_path).execute("select x from t").fetchone() == (42,)


def test_sync_loop_refuses_without_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(persist, "RESTORED_MARK", tmp_path / "missing")
    # returns immediately instead of syncing an empty disk over the saved data
    asyncio.run(asyncio.wait_for(persist.sync_loop(), 2))


def test_restore_ignores_path_traversal(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    g = FakeGCS()
    g.objects = {"saathi/docs/../../evil.txt": b"x", "saathi/docs/ok.md": b"ok"}
    assert persist.Syncer(g, "saathi").restore() == 1
    assert not (tmp_path / "evil.txt").exists()
