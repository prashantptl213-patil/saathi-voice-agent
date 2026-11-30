"""Tests for the latency/accuracy/conversation features. No models or network needed."""
import asyncio
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.core.text import (  # noqa: E402
    SentenceChunker,
    apply_hotwords,
    detect_lang,
    is_garbage_transcript,
    is_romanized_hindi,
    normalize_transcript,
)


# -- language detection ---------------------------------------------------------
def test_detect_lang():
    assert detect_lang("kal Bangalore ka weather batao") == "hi"
    assert detect_lang("mera note save karo") == "hi"
    assert detect_lang("आज मौसम कैसा है") == "hi"
    assert detect_lang("What's the weather in Bangalore tomorrow?") == "en"
    assert detect_lang("Remind me in 10 minutes to drink water") == "en"
    assert detect_lang("Live India score") == "en"
    assert is_romanized_hindi("Bangalore mein abhi 24 degree hai")
    assert not is_romanized_hindi("बेंगलुरु में अभी 24 डिग्री है")
    assert not is_romanized_hindi("It is 24 degrees in Bangalore")


# -- first chunk is 4-8 words ---------------------------------------------------
def test_first_chunk_hard_cut_at_max_words():
    c = SentenceChunker(first_min_words=4, first_max_words=8)
    out = c.push("The weather in Bangalore today looks quite pleasant with light clouds and ")
    assert out and len(out[0].split()) == 8
    rest = c.push("a breeze. ") + c.flush()
    assert rest == ["with light clouds and a breeze."]


def test_first_chunk_waits_for_min_words_and_short_sentence_ok():
    c = SentenceChunker(first_min_words=4, first_max_words=8)
    assert c.push("Sure, ") == []           # comma after 1 word: too short to cut
    assert c.push("here you go") == []      # 4 words but no boundary yet, below max
    assert c.push(". More text follows") == ["Sure, here you go."]
    c2 = SentenceChunker()
    assert c2.push("Hello! ") == []         # 1-word sentence is too short to sound natural alone
    assert c2.push("How can I help you today? ") == ["Hello! How can I help you today?"]


def test_chunker_streaming_tokens_hindi():
    c = SentenceChunker()
    out = []
    for tok in ["कल ", "बेंगलुरु ", "में ", "हल्की ", "बारिश ", "हो ", "सकती ", "है। ", "छाता ", "रख ", "लेना।"]:
        out += c.push(tok)
    out += c.flush()
    assert out == ["कल बेंगलुरु में हल्की बारिश हो सकती है।", "छाता रख लेना।"]


# -- transcript hygiene ---------------------------------------------------------
def test_normalize_transcript_numbers_and_case():
    assert normalize_transcript("remind me in ten minutes") == "Remind me in 10 minutes"
    assert normalize_transcript("remind me in twenty five minutes") == "Remind me in 25 minutes"
    assert normalize_transcript("das minute baad yaad dilana") == "10 minute baad yaad dilana"
    assert normalize_transcript("which one is better") == "Which one is better"  # no unit -> untouched
    assert normalize_transcript("i think so") == "I think so"


def test_hotwords():
    hw = ["Saathi", "Bangalore", "IPL"]
    assert apply_hotwords("hey sathi what's up", hw) == "hey Saathi what's up"
    assert apply_hotwords("weather in banglore", hw) == "weather in Bangalore"
    assert apply_hotwords("what is the time", hw) == "what is the time"


def test_garbage_more():
    assert is_garbage_transcript("Thanks for watching!")
    assert is_garbage_transcript("Subtitles by the Amara.org community")
    assert is_garbage_transcript("haan haan haan haan haan haan haan")
    assert not is_garbage_transcript("haan theek hai")


# -- STT router (fake engines) --------------------------------------------------
class FakeEngine:
    def __init__(self, name, text, lp):
        self.name, self.text, self.lp, self.ready, self.calls = name, text, lp, True, 0
        import threading
        self._lock = threading.Lock()

    def run(self, audio, lang):
        self.calls += 1
        return self.text, self.lp


def _router(p_text, p_lp, w_text, w_lp=-0.2):
    from backend.voice.stt import STT

    r = STT("hybrid")
    r._engines = {"parakeet": FakeEngine("parakeet", p_text, p_lp),
                  "hinglish-ct2": FakeEngine("hinglish-ct2", w_text, w_lp)}
    return r


def _speech(seconds=1.5):
    t = np.linspace(0, seconds, int(16000 * seconds), dtype=np.float32)
    return (0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)


def test_hybrid_keeps_confident_english():
    r = _router("What's the weather in Bangalore tomorrow?", -0.02, "unused")
    res = r.transcribe(_speech())
    assert res.engine == "parakeet" and res.lang == "en" and r._engines["hinglish-ct2"].calls == 0


def test_hybrid_falls_back_to_whisper_for_hindi():
    r = _router("Namaste mesatihu.", -0.2, "Kal Bangalore mein mausam kaisa rahega?")
    res = r.transcribe(_speech())
    assert res.engine == "hinglish-ct2" and res.lang == "hi"
    assert res.text.startswith("Kal Bangalore")
    assert res.tried == ["parakeet", "hinglish-ct2"]


def test_hybrid_sticky_hindi_and_modes():
    r = _router("What time is it", -0.01, "Abhi kitne baje hain?")
    res = r.transcribe(_speech(), prefer_hi=True)
    assert res.engine == "hinglish-ct2" and r._engines["parakeet"].calls == 0
    res = r.transcribe(_speech(), mode="en")
    assert res.engine == "parakeet"
    res = r.transcribe(_speech(), mode="hi")
    assert res.engine == "hinglish-ct2" and res.lang == "hi"


def test_stt_rejects_short_and_silent_audio():
    r = _router("x", -0.01, "y")
    assert r.transcribe(np.zeros(16000, np.float32)).rejected == "silence"
    assert r.transcribe(_speech(0.1)).rejected == "too_short"
    r2 = _router("Thank you.", -0.01, "Thank you.")
    assert r2.transcribe(_speech()).rejected == "junk"


# -- protocol -------------------------------------------------------------------
def test_audio_frame_roundtrip():
    from backend.core.protocol import KIND_FILLER, pack_audio_frame, unpack_audio_frame

    pcm = (np.arange(10, dtype="<i2")).tobytes()
    f = unpack_audio_frame(pack_audio_frame(7, 3, 44100, pcm, KIND_FILLER))
    assert (f["turn"], f["seq"], f["sample_rate"], f["kind"]) == (7, 3, 44100, KIND_FILLER)
    assert f["pcm"] == pcm


def test_summarize_tool_citations():
    from backend.core.protocol import summarize_tool

    s = summarize_tool("search_documents", {"query": "rent"}, {"results": [
        {"source": "lease.pdf", "page": 2, "text": "..."}, {"source": "lease.pdf", "page": 2, "text": "..."},
        {"source": "about-me.md", "page": None, "text": "..."}]})
    assert [c["label"] for c in s["citations"]] == ["lease.pdf p.2", "about-me.md"]
    assert summarize_tool("get_weather", {}, {"error": "boom"})["ok"] is False


# -- tools ----------------------------------------------------------------------
def test_registry_ttl_cache():
    from backend.tools.registry import Registry

    reg = Registry()
    calls = {"n": 0}

    @reg.register("x", {"q": {"type": "string"}}, cache_ttl=60)
    def thing(q: str = ""):
        calls["n"] += 1
        return {"q": q, "n": calls["n"]}

    a = asyncio.run(reg.call("thing", {"q": "a"}))
    b = asyncio.run(reg.call("thing", {"q": "a"}))
    c = asyncio.run(reg.call("thing", {"q": "b"}))
    assert a == b and calls["n"] == 2 and c["q"] == "b"
    reg.clear_cache()
    asyncio.run(reg.call("thing", {"q": "a"}))
    assert calls["n"] == 3


def test_reminder_validation():
    from backend.tools.builtin import add_reminder, now_local

    past = (now_local() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")
    assert "error" in add_reminder("call mom", remind_at=past)
    assert "error" in add_reminder("", minutes_from_now=5)
    assert "error" in add_reminder("x", remind_at="next blursday")


# -- conversations --------------------------------------------------------------
def test_conversation_store(tmp_path):
    from backend.storage.conversations import ConversationStore, title_from_text

    s = ConversationStore(tmp_path / "c.db")
    c = s.create(title_from_text("kal bangalore ka mausam kaisa rahega bhai batao na"))
    assert c["title"].startswith("Kal bangalore ka mausam kaisa rahega")
    for i in range(5):
        s.add_message(c["id"], "user", f"q{i}", raw_text=f"Q{i}")
        s.add_message(c["id"], "assistant", f"a{i}", meta={"tools": [{"name": "get_weather"}]})
    page = s.messages(c["id"], limit=4)
    assert [m["text"] for m in page] == ["q3", "a3", "q4", "a4"]
    older = s.messages(c["id"], before=page[0]["id"], limit=2)
    assert [m["text"] for m in older] == ["q2", "a2"]
    assert [m["text"] for m in s.last_turns(c["id"], 2)] == ["q3", "a3", "q4", "a4"]
    assert page[1]["meta"]["tools"][0]["name"] == "get_weather"
    s.update(c["id"], title="Weather", pinned=True)
    assert s.list()[0]["pinned"] is True and s.list("q4")[0]["id"] == c["id"]
    u = s.pop_last_reply(c["id"])
    assert u["text"] == "q4" and s.messages(c["id"])[-1]["text"] == "q4"
    assert s.delete(c["id"]) and s.list() == []


def test_conversation_history_to_gemini():
    from backend.agent.llm import Conversation

    conv = Conversation.from_messages([
        {"role": "assistant", "text": "orphan"},  # leading model turn is dropped
        {"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"},
        {"role": "user", "text": "weather?"}, {"role": "assistant", "text": ""},
        {"role": "user", "text": "again"},
    ])
    roles = [c.role for c in conv.contents]
    assert roles == ["user", "model", "user"]  # empty reply skipped, consecutive users merged
    conv.drop_last_exchange()
    assert [c.role for c in conv.contents] == ["user", "model"]


# -- RAG pages / headings ---------------------------------------------------------
def test_rag_sections_and_pages(tmp_path):
    from backend.agent.rag import RAG, split_sections

    secs = split_sections("# Home\nRent is due on the 5th.\n\n## Work\nOffice in Koramangala.", markdown=True)
    assert [h for h, _ in secs] == ["Home", "Work"]
    secs = split_sections("PERSONAL DETAILS\nName: Asha Rao\nEducation History\nB.Tech 2015.", markdown=False)
    assert [h for h, _ in secs] == ["PERSONAL DETAILS", "Education History"]

    def fake_embed(texts, is_query):
        vocab = ["rent", "office", "gym"]
        v = np.array([[t.lower().count(w) + 0.01 for w in vocab] for t in texts], dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    docs, idx = tmp_path / "d", tmp_path / "i"
    docs.mkdir()
    idx.mkdir()
    (docs / "me.md").write_text("# Home\nRent is due on the 5th.\n\n# Work\nThe office is in Koramangala.",
                                encoding="utf-8")
    r = RAG(docs, idx, embedder=fake_embed)
    r.sync_folder()
    hit = r.search("where is the office", top_k=1)[0]
    assert hit["source"] == "me.md" and hit["heading"] == "Work"
    assert (idx / "version.txt").exists()
