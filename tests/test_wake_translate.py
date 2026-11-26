"""The "Hey Saathi" wake word and translate mode."""
import json

import numpy as np
import pytest

from backend import storage
from backend.agent.commands import match
from backend.core.config import settings
from backend.voice.wake import split_wake
from backend.ws import session


# -- wake word --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, rest", [
    ("Hey Saathi, what's the weather?", "what's the weather?"),
    ("hey sathi open my notes", "open my notes"),
    ("um okay Sarthi set a timer", "set a timer"),
    ("साथी, टाइमर लगाओ", "टाइमर लगाओ"),
    ("अरे साथी मौसम कैसा है", "मौसम कैसा है"),
    ("what's the time, Saathi?", "what's the time?"),
    ("is it raining hey saathi", "is it raining"),
    ("Hey Saathi.", ""),
    ("Saathi", ""),
    ("pass the salt", None),
    ("I told my saathi friend about it", None),      # the word inside a sentence is not a wake word
    ("okay so what now", None),
    ("", None),
])
def test_split_wake(text, rest):
    assert split_wake(text) == rest


def test_custom_assistant_name(monkeypatch):
    monkeypatch.setattr(settings, "assistant_name", "Mitra")
    assert split_wake("hey mitra, what's up") == "what's up"
    assert split_wake("hey saathi, what's up") == "what's up"      # the default name keeps working
    assert split_wake("hey jarvis") is None


# -- translate mode commands ------------------------------------------------------------------------------
@pytest.mark.parametrize("text, target", [
    ("translate mode", "auto"), ("start translate mode", "auto"), ("be my interpreter", "auto"),
    ("translate to English", "en"), ("hindi mein translate karo", "hi"), ("anuvad mode chalu karo", "auto"),
    ("stop translating", None), ("translate mode off", None), ("अनुवाद बंद करो", None),
])
def test_translate_commands(text, target):
    cmd = match(text)
    assert cmd and cmd.name == "translate" and not cmd.quick and cmd.args["target"] == target


def test_translate_with_content_is_not_a_command():
    assert match("translate good morning to hindi") is None     # a one-off request: Gemini handles it


# -- over the WebSocket -------------------------------------------------------------------------------------
@pytest.fixture
def ws_app(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.storage.conversations import ConversationStore
    from backend.voice.stt import STTResult

    monkeypatch.setattr(settings, "app_password", "")
    monkeypatch.setattr(settings, "enable_function_actions", False)
    monkeypatch.setattr(storage, "chats", ConversationStore(tmp_path / "c.db", settings.timezone))
    monkeypatch.setattr(session.tts, "synth", lambda *a, **k: None)
    heard: list[str] = []      # what the fake speech-to-text "hears", one per call
    stt_calls: list[int] = []

    def fake_stt(audio, *a, **k):
        stt_calls.append(len(audio))
        text = heard.pop(0)
        return STTResult(text=text, raw=text, lang="hi" if any("ऀ" <= c <= "ॿ" for c in text) else "en",
                         engine="fake")
    monkeypatch.setattr(session.stt, "transcribe", fake_stt)
    gemini, translations = [], []

    async def respond(conv, text, **kw):
        gemini.append(text)
        yield {"type": "text", "text": "Gemini here."}

    async def translate(text, target="auto"):
        translations.append((text, target))
        return "नमस्ते, आप कैसे हैं?" if target != "en" else "Hello, how are you?"
    monkeypatch.setattr(session.agent, "respond", respond)
    monkeypatch.setattr(session.agent, "translate", translate)
    return TestClient(main.app), main, heard, stt_calls, gemini, translations


def _until(ws, pred):
    events = []
    while True:
        m = json.loads(ws.receive_text())
        events.append(m)
        if pred(m):
            return events


def _audio(ws, seconds=1.0, wake=True):
    if wake:
        ws.send_text(json.dumps({"type": "audio_meta", "wake": True}))
    ws.send_bytes(np.zeros(int(16000 * seconds), dtype=np.float32).tobytes())


def test_wake_word_gate(ws_app):
    client, main, heard, stt_calls, gemini, _ = ws_app
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        heard.append("pass the salt please")                    # background talk: dropped quietly
        _audio(ws)
        assert _until(ws, lambda m: m["type"] in ("wake_miss", "transcript"))[-1]["type"] == "wake_miss"
        heard.append("hey saathi")                              # just the name: the browser listens for the request
        _audio(ws)
        assert _until(ws, lambda m: m["type"] in ("wake", "transcript"))[-1]["type"] == "wake"
        heard.append("Hey Saathi, tell me a joke")              # name + request: a normal turn without the name
        _audio(ws)
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        t = next(e for e in ev if e["type"] == "transcript")
        assert t["text"] == "tell me a joke" and gemini == ["tell me a joke"]
        heard.append("and another one")                         # follow-up without the flag: no wake word needed
        _audio(ws, wake=False)
        _until(ws, lambda m: m["type"] == "assistant_done")
        assert gemini[-1] == "and another one"
    assert [m["text"] for m in storage.chats.messages(storage.chats.list()[0]["id"]) if m["role"] == "user"] == \
        ["tell me a joke", "and another one"]                   # the ignored phrases were never saved


def test_wake_word_checks_long_phrases_cheaply(ws_app):
    client, main, heard, stt_calls, gemini, _ = ws_app
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        heard.append("so yesterday we went to the market")
        _audio(ws, seconds=8)
        _until(ws, lambda m: m["type"] == "wake_miss")
        assert stt_calls == [3 * 16000]                         # only the first 3 s was transcribed
        heard.extend(["hey saathi what is", "hey saathi what is the capital of France"])
        _audio(ws, seconds=8)
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        assert stt_calls[1:] == [3 * 16000, 8 * 16000]          # then the whole phrase
        assert next(e for e in ev if e["type"] == "transcript")["text"] == "what is the capital of France"


def test_translate_mode(ws_app):
    client, main, heard, stt_calls, gemini, translations = ws_app
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "text", "text": "translate mode"}))
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        assert next(e for e in ev if e["type"] == "mode")["translate"] == "auto"
        assert "Translate mode on" in "".join(e["text"] for e in ev if e["type"] == "assistant_delta")
        ws.send_text(json.dumps({"type": "text", "text": "Hello, how are you?"}))
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        assert "".join(e["text"] for e in ev if e["type"] == "assistant_delta") == "नमस्ते, आप कैसे हैं?"
        card = next(e for e in ev if e["type"] == "tool_result")["card"]
        assert card == {"kind": "translate", "source": "Hello, how are you?", "text": "नमस्ते, आप कैसे हैं?",
                        "from": "English", "to": "Hindi"}
        ws.send_text(json.dumps({"type": "text", "text": "good morning"}))   # translated, not the morning brief
        _until(ws, lambda m: m["type"] == "assistant_done")
        assert translations[-1] == ("good morning", "auto") and not gemini
        ws.send_text(json.dumps({"type": "translate", "target": "en"}))      # the Translate bar's menu
        assert _until(ws, lambda m: m["type"] == "mode")[-1]["translate"] == "en"
        ws.send_text(json.dumps({"type": "text", "text": "stop translating"}))
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        assert next(e for e in ev if e["type"] == "mode")["translate"] is None
        ws.send_text(json.dumps({"type": "text", "text": "how are you"}))
        _until(ws, lambda m: m["type"] == "assistant_done")
        assert gemini == ["how are you"]                                      # back to normal answers


def test_browser_voice_fallback_when_tts_is_not_ready(ws_app, monkeypatch):
    client, main, heard, stt_calls, gemini, _ = ws_app
    from backend.ws import session

    monkeypatch.setattr(type(session.tts), "ready", property(lambda self: False))
    with client.websocket_connect("/ws") as ws:
        ws.receive_text()
        ws.send_text(json.dumps({"type": "text", "text": "hello"}))
        ev = _until(ws, lambda m: m["type"] == "assistant_done")
        spoken = [e for e in ev if e["type"] == "speak_text"]
        assert spoken and spoken[0]["text"] == "Gemini here." and spoken[0]["lang"] == "en"
