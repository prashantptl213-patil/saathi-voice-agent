"""Text-to-speech on CPU, behind one interface.

Engines (TTS_ENGINE) — tried in order, falling back to the next one if loading fails:
  supertonic   Supertone Supertonic-3 (ONNX Runtime, ~99M params, 44.1 kHz). 31 languages including
               English and Hindi, 10 voices (F1-F5, M1-M5) usable for every language. Default.
               Note: the upstream project is archived; the weights are pinned to a fixed revision.
  kokoro       hexgrad/Kokoro-82M (PyTorch, 24 kHz). Hindi needs espeak-ng.
  kokoro-onnx  Kokoro int8 ONNX via the optional `kokoro-onnx` package (files in data/models/kokoro-onnx).
  sapi         Windows built-in voices via pyttsx3 (always-available offline fallback).

Hindi text must be in Devanagari; the agent prompt makes Gemini reply that way for Hindi/Hinglish.
"""
from __future__ import annotations

import io
import logging
import os
import random
import tempfile
import threading
import time
import wave

import numpy as np

from backend.core.config import settings
from backend.core.text import clean_for_speech, is_hindi

log = logging.getLogger("tts")

KOKORO_VOICES = {
    "en": ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_michael", "am_fenrir", "am_puck",
           "bf_emma", "bf_isabella", "bm_george", "bm_fable"],
    "hi": ["hf_alpha", "hf_beta", "hm_omega", "hm_psi"],
}
FILLERS = {
    "en": ["One moment.", "Let me check.", "Sure, one second."],
    "hi": ["एक सेकंड।", "बस एक पल।", "अभी देखते हैं।"],
}
PREVIEW = {
    "en": "Hi, I'm Saathi. This is how I sound.",
    "hi": "नमस्ते, मैं साथी हूँ। मेरी आवाज़ ऐसी है।",
}


def _resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or audio.size == 0:
        return audio
    n = int(round(audio.size * dst / src))
    return np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.float32)


def to_pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def to_wav_bytes(audio: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(to_pcm16(audio))
    return buf.getvalue()


def _trim(audio: np.ndarray, sr: int, thresh: float = 0.002, lead_ms: int = 120, tail_ms: int = 150) -> np.ndarray:
    """Trim long leading/trailing silence so chunks join naturally, keeping a soft lead-in so the first
    consonant is never clipped, and fading the edges (no clicks)."""
    idx = np.flatnonzero(np.abs(audio) > thresh)
    if idx.size == 0:
        return audio
    a = audio[max(0, idx[0] - int(sr * lead_ms / 1000)): min(audio.size, idx[-1] + int(sr * tail_ms / 1000))].copy()
    n = min(int(sr * 0.008), a.size // 4)
    if n > 1:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        a[:n] *= ramp
        a[-n:] *= ramp[::-1]
    return a


# ---------------------------------------------------------------------------
# engines: load(); synth(text, lang, voice, speed) -> float32 mono at self.sr
# ---------------------------------------------------------------------------
class _Engine:
    name = "base"
    sr = 24000
    voices: dict[str, list[str]] = {"en": [], "hi": []}

    def load(self) -> None:
        raise NotImplementedError

    def supports(self, lang: str) -> bool:
        return bool(self.voices.get(lang))

    def synth(self, text: str, lang: str, voice: str, speed: float, steps: int | None = None) -> np.ndarray | None:
        raise NotImplementedError


class SupertonicEngine(_Engine):
    name = "supertonic"

    def load(self) -> None:
        from supertonic import TTS as Supertonic

        d = settings.supertonic_dir
        self._tts = Supertonic(model=settings.supertonic_model, model_dir=d, auto_download=True,
                               intra_op_num_threads=settings.cpu_threads, inter_op_num_threads=1)
        self.sr = int(self._tts.sample_rate)
        names = sorted(self._tts.voice_style_names)
        self.voices = {"en": names, "hi": names}
        self._styles: dict[str, object] = {}

    def _style(self, voice: str):
        if voice not in self._styles:
            self._styles[voice] = self._tts.get_voice_style(voice)
        return self._styles[voice]

    def synth(self, text, lang, voice, speed, steps=None):
        wav, _dur = self._tts.synthesize(text, voice_style=self._style(voice), lang=lang,
                                         total_steps=steps or settings.supertonic_steps, speed=speed,
                                         silence_duration=0.12)
        return np.asarray(wav, dtype=np.float32).reshape(-1)


class KokoroEngine(_Engine):
    name = "kokoro"
    sr = 24000

    def load(self) -> None:
        import torch
        from kokoro import KModel, KPipeline

        torch.set_num_threads(settings.cpu_threads)
        model = KModel(repo_id="hexgrad/Kokoro-82M").to("cpu").eval()
        self._pipes = {"en": KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", model=model)}
        self.voices = {"en": KOKORO_VOICES["en"], "hi": []}
        try:
            self._pipes["hi"] = KPipeline(lang_code="h", repo_id="hexgrad/Kokoro-82M", model=model)
            self.voices["hi"] = KOKORO_VOICES["hi"]
        except Exception as e:  # noqa: BLE001
            log.error("Kokoro Hindi pipeline failed (%s). Install espeak-ng (see README).", e)

    def synth(self, text, lang, voice, speed, steps=None):
        chunks = []
        for result in self._pipes[lang](text, voice=voice, speed=speed):
            audio = result.audio if hasattr(result, "audio") else result[2]
            if audio is not None:
                chunks.append(audio.detach().cpu().numpy() if hasattr(audio, "detach") else np.asarray(audio))
        return np.concatenate(chunks).astype(np.float32) if chunks else None


class KokoroOnnxEngine(_Engine):
    name = "kokoro-onnx"
    sr = 24000

    def load(self) -> None:
        from kokoro_onnx import Kokoro  # optional: pip install kokoro-onnx

        d = settings.kokoro_onnx_dir
        model = next((p for p in (d / "kokoro-v1.0.int8.onnx", d / "kokoro-v1.0.onnx") if p.exists()), None)
        if model is None or not (d / "voices-v1.0.bin").exists():
            raise RuntimeError(f"kokoro-onnx model files missing in {d} (see README)")
        self._k = Kokoro(str(model), str(d / "voices-v1.0.bin"))
        self.voices = KOKORO_VOICES

    def synth(self, text, lang, voice, speed, steps=None):
        samples, sr = self._k.create(text, voice=voice, speed=speed, lang="hi" if lang == "hi" else "en-us")
        self.sr = int(sr)
        return np.asarray(samples, dtype=np.float32)


class SapiEngine(_Engine):
    name = "sapi"
    sr = 22050
    voices = {"en": ["default"], "hi": ["default"]}

    def load(self) -> None:
        import pyttsx3  # noqa: F401  (import check)

    def synth(self, text, lang, voice, speed, steps=None):
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", int(180 * speed))
        if lang == "hi":
            for v in engine.getProperty("voices"):
                if "hindi" in (v.name or "").lower() or "hi" in str(getattr(v, "languages", "")).lower():
                    engine.setProperty("voice", v.id)
                    break
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            engine.save_to_file(text, path)
            engine.runAndWait()
            with wave.open(path, "rb") as w:
                self.sr = w.getframerate()
                frames, width = w.readframes(w.getnframes()), w.getsampwidth()
            if width != 2:
                return None
            return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


_ENGINE_CLASSES = {"supertonic": SupertonicEngine, "kokoro": KokoroEngine,
                   "kokoro-onnx": KokoroOnnxEngine, "sapi": SapiEngine}
ENGINES = tuple(_ENGINE_CLASSES)


# ---------------------------------------------------------------------------
# facade
# ---------------------------------------------------------------------------
class TTS:
    def __init__(self) -> None:
        want = settings.tts_engine.lower()
        self.requested = want if want in _ENGINE_CLASSES else "supertonic"
        self.engine = self.requested
        self._eng: _Engine | None = None
        self._sapi: _Engine | None = None
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._fillers: dict[tuple, list[np.ndarray]] = {}
        self._ready = False
        self.errors: list[str] = []

    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def sr(self) -> int:
        return self._eng.sr if self._eng else 24000

    def load(self) -> None:
        with self._load_lock:
            if self._ready:
                return
            t0 = time.time()
            order = [self.requested] + [e for e in ("supertonic", "kokoro", "sapi") if e != self.requested]
            for name in order:
                try:
                    eng = _ENGINE_CLASSES[name]()
                    eng.load()
                    self._eng, self.engine = eng, name
                    break
                except Exception as e:  # noqa: BLE001
                    log.exception("TTS engine %s failed to load", name)
                    self.errors.append(f"{name}: {type(e).__name__}: {e}")
            if self._eng is None:
                raise RuntimeError("no TTS engine could be loaded: " + "; ".join(self.errors))
            self._ready = True
            self._synth("Ready.", "en", None, None)  # warm-up
            log.info("TTS ready (%s, %d Hz) in %.1fs", self.engine, self.sr, time.time() - t0)
            if settings.filler_audio:
                self.warm_fillers(settings.voice_en, settings.voice_hi, settings.tts_speed)

    # -- voices -----------------------------------------------------------
    def voices(self) -> dict[str, list[str]]:
        return dict(self._eng.voices) if self._eng else {"en": [], "hi": []}

    def resolve_voice(self, lang: str, voice: str | None) -> str:
        v = self.voices().get(lang) or []
        if voice in v:
            return voice  # type: ignore[return-value]
        want = settings.voice_hi if lang == "hi" else settings.voice_en
        return want if want in v else (v[0] if v else "default")

    # -- synthesis --------------------------------------------------------
    def synth(self, text: str, voice_en: str | None = None, voice_hi: str | None = None,
              speed: float | None = None, lang: str | None = None,
              first: bool = False) -> tuple[np.ndarray, int] | None:
        """Returns (float32 mono audio, sample_rate) or None if nothing speakable.
        first=True: the first chunk of a reply -> fewer diffusion steps (SUPERTONIC_FIRST_STEPS) for latency."""
        if not self._ready:
            self.load()
        text = clean_for_speech(text)
        if not text:
            return None
        lang = lang or ("hi" if is_hindi(text) else "en")
        return self._synth(text, lang, voice_hi if lang == "hi" else voice_en, speed,
                           (settings.supertonic_first_steps or None) if first else None)

    def _synth(self, text: str, lang: str, voice: str | None, speed: float | None, steps: int | None = None):
        speed = speed or settings.tts_speed
        eng = self._eng
        t0 = time.time()
        with self._lock:
            if not eng.supports(lang):
                eng = self._sapi_engine()
            audio = eng.synth(text, lang, self.resolve_voice(lang, voice) if eng is self._eng else "default",
                              speed, steps)
            sr = eng.sr
        if audio is None or audio.size == 0:
            return None
        if eng is not self._eng:  # keep one sample rate per session
            audio, sr = _resample(audio, sr, self.sr), self.sr
        audio = _trim(audio, sr)
        log.debug("TTS %d chars -> %.2fs audio in %.2fs", len(text), audio.size / sr, time.time() - t0)
        return audio, sr

    def _sapi_engine(self) -> _Engine:
        if self._sapi is None:
            self._sapi = SapiEngine()
            self._sapi.load()
        return self._sapi

    def synthesize(self, text: str, voice_en: str | None = None, voice_hi: str | None = None,
                   speed: float | None = None) -> bytes | None:
        """WAV bytes (kept for scripts / backwards compatibility)."""
        out = self.synth(text, voice_en, voice_hi, speed)
        return to_wav_bytes(*out) if out else None

    # -- filler clips ("Ek second…") ----------------------------------------
    def _filler_key(self, lang: str, voice: str | None, speed: float | None) -> tuple:
        return (self.engine, lang, self.resolve_voice(lang, voice), round(speed or settings.tts_speed, 2))

    def warm_fillers(self, voice_en: str | None, voice_hi: str | None, speed: float | None) -> None:
        for lang, voice in (("en", voice_en), ("hi", voice_hi)):
            key = self._filler_key(lang, voice, speed)
            if key in self._fillers:
                continue
            clips = []
            for phrase in FILLERS[lang]:
                try:
                    out = self._synth(phrase, lang, voice, speed)
                    if out:
                        clips.append(out[0])
                except Exception:  # noqa: BLE001
                    log.exception("filler synth failed")
            self._fillers[key] = clips

    def filler(self, lang: str, voice: str | None, speed: float | None) -> np.ndarray | None:
        clips = self._fillers.get(self._filler_key(lang, voice, speed))
        return random.choice(clips) if clips else None


tts = TTS()
