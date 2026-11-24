"""Fast tests that need no models or network:  pytest -q"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.core.text import SentenceChunker, clean_for_speech, is_garbage_transcript, is_hindi  # noqa: E402


def test_is_hindi():
    assert is_hindi("आज मौसम बहुत अच्छा है")
    assert is_hindi("आज का मैच India जीत गया")
    assert not is_hindi("aaj mausam kaisa hai")
    assert not is_hindi("The weather is nice")


def test_chunker_streams_sentences():
    c = SentenceChunker()
    out = []
    for tok in ["Bangalore ", "mein abhi ", "24 degree hai. ", "Shaam ko ", "baarish ho sakti hai", "!"]:
        out += c.push(tok)
    out += c.flush()
    assert out == ["Bangalore mein abhi 24 degree hai.", "Shaam ko baarish ho sakti hai!"]


def test_chunker_hindi_danda_and_decimals():
    c = SentenceChunker()
    out = c.push("तापमान 23.5 डिग्री है। कल बारिश होगी।") + c.flush()
    assert out == ["तापमान 23.5 डिग्री है।", "कल बारिश होगी।"]


def test_chunker_early_first_chunk():
    c = SentenceChunker(first_min=30)
    out = c.push("Sure, here is a very quick summary of today's match, India won by 5 wickets")
    assert out and out[0].endswith(",")


def test_clean_for_speech():
    assert clean_for_speech("**Hello** - see https://x.com 😀") == "Hello - see link"
    assert "degree Celsius" in clean_for_speech("It is 28°C")


def test_garbage():
    assert is_garbage_transcript("Thank you.")
    assert not is_garbage_transcript("kal ka weather batao")


def test_rag_hybrid(tmp_path):
    from backend.agent.rag import RAG, chunk_text

    vocab = ["rent", "gym", "office", "wedding", "cricket"]

    def fake_embed(texts, is_query):
        v = np.array([[t.lower().count(w) + 0.01 for w in vocab] for t in texts], dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    docs = tmp_path / "docs"
    idx = tmp_path / "idx"
    docs.mkdir()
    idx.mkdir()
    (docs / "a.md").write_text("Rent is due on the 5th. Rent goes to the PG owner.\n\nGym is at 7 AM.", encoding="utf-8")
    (docs / "b.txt").write_text("Office starts at 9:30. The office is in Koramangala.", encoding="utf-8")
    r = RAG(docs, idx, embedder=fake_embed)
    r.sync_folder()
    assert {f["name"] for f in r.list_files()} == {"a.md", "b.txt"}
    hits = r.search("when is rent due", top_k=1)
    assert hits[0]["source"] == "a.md"
    hits = r.search("office timing", top_k=1)
    assert hits[0]["source"] == "b.txt"
    # persistence + delete
    r2 = RAG(docs, idx, embedder=fake_embed)
    assert len(r2.chunks) == len(r.chunks)
    assert r2.remove_file("b.txt")
    assert {f["name"] for f in r2.list_files()} == {"a.md"}
    assert len(chunk_text("x" * 2000, 900, 150)) >= 2


def test_store_and_reminders(tmp_path):
    from backend.storage.store import Store

    tz = ZoneInfo("Asia/Kolkata")
    s = Store(tmp_path / "t.db")
    now = datetime.now(tz)
    nid = s.add_note("buy milk", now)
    assert s.list_notes()[0]["id"] == nid
    s.add_reminder("call mom", now - timedelta(minutes=1), now)
    s.add_reminder("later", now + timedelta(hours=1), now)
    due = s.pop_due_reminders(now)
    assert [d["text"] for d in due] == ["call mom"]
    assert [r["text"] for r in s.list_reminders()] == ["later"]
    assert s.delete_note(nid)


def test_parse_due():
    from backend.tools.builtin import _parse_due

    tz = ZoneInfo("Asia/Kolkata")
    now = datetime.now(tz)
    d = _parse_due("", 10)
    assert timedelta(minutes=9) < d - now < timedelta(minutes=11)
    d = _parse_due("2030-01-02 18:30", None)
    assert d.hour == 18 and d.tzinfo is not None
    d = _parse_due("07:00", None)
    assert d > now


def test_registry_dispatch():
    from backend.tools import registry

    r = asyncio.run(registry.call("get_current_datetime", {"timezone": "Asia/Kolkata", "junk": 1}))
    assert "datetime" in r
    r = asyncio.run(registry.call("nope", {}))
    assert "error" in r
    names = set(registry.tools)
    assert {"get_weather", "get_cricket_scores", "web_search", "search_documents", "add_reminder"} <= names
