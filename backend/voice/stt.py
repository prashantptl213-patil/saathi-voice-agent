"""Speech-to-text on CPU, behind one interface.

Engines (STT_ENGINE)
--------------------
hybrid (default)
    English  -> nvidia/parakeet-tdt-0.6b-v3 (onnx-asr, int8): very fast and accurate English,
                but it has NO Hindi.
    Hindi / Hinglish -> Oriserve/Whisper-Hindi2Hinglish-Swift as CTranslate2 int8 (faster-whisper),
                which outputs romanized Hinglish.
    Language mode "auto": Parakeet runs first. If it is not confident, or the text does not
    look like English, Whisper-Hinglish re-runs on the same audio. After a Hindi turn the
    router tries Whisper first (sticky language), so Hindi speakers don't pay for two passes.
parakeet / hinglish-ct2 / hinglish (transformers) / faster-whisper / qwen3-asr-onnx
    Single engines. Every engine is loaded at startup (never in the request path) and warmed up.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from backend.core.config import settings
from backend.core.text import apply_hotwords, detect_lang, english_score, is_garbage_transcript, normalize_transcript

log = logging.getLogger("stt")
SAMPLE_RATE = 16000
ENGINES = ("hybrid", "parakeet", "hinglish-ct2", "hinglish", "faster-whisper", "qwen3-asr-onnx")


@dataclass
class STTResult:
    text: str                      # normalized text for the LLM ("" when rejected)
    raw: str = ""                  # what the engine heard (shown in the UI)
    lang: str = "en"
    engine: str = ""
    confidence: float | None = None  # mean token log-prob, if the engine gives one
    rejected: str | None = None    # too_short | silence | low_confidence | junk
    ms: int = 0
    tried: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"text": self.text, "raw": self.raw, "lang": self.lang, "engine": self.engine,
                "confidence": None if self.confidence is None else round(self.confidence, 3),
                "rejected": self.rejected, "stt_ms": self.ms, "tried": self.tried}


# ---------------------------------------------------------------------------
# single engines: load() + run(audio, language) -> (text, mean_logprob | None)
# ---------------------------------------------------------------------------
class _Engine:
    name = "base"
    langs = ("en", "hi")

    def __init__(self) -> None:
        self.ready = False
        self._lock = threading.Lock()

    def load(self) -> None:
        raise NotImplementedError

    def run(self, audio: np.ndarray, lang: str) -> tuple[str, float | None]:
        raise NotImplementedError

    def warmup(self) -> None:
        t = np.linspace(0, 1, SAMPLE_RATE, dtype=np.float32)
        self.run((0.01 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), "en")


class ParakeetEngine(_Engine):
    name = "parakeet"
    langs = ("en",)

    def load(self) -> None:
        import onnx_asr
        import onnxruntime as rt

        so = rt.SessionOptions()
        so.intra_op_num_threads = settings.cpu_threads
        so.inter_op_num_threads = 1
        model = onnx_asr.load_model(settings.parakeet_model, quantization=settings.parakeet_quant or None,
                                    sess_options=so, providers=["CPUExecutionProvider"])
        self._model = model.with_timestamps()  # gives per-token log-probs
        self.warmup()
        self.ready = True

    def run(self, audio, lang):
        texts, lps = [], []
        step = 25 * SAMPLE_RATE  # model limit is ~20-30 s per call
        for i in range(0, max(len(audio), 1), step):
            r = self._model.recognize(audio[i:i + step], sample_rate=SAMPLE_RATE)
            if r.text:
                texts.append(r.text.strip())
            if r.logprobs:
                lps.extend(r.logprobs)
        return " ".join(texts).strip(), (float(np.mean(lps)) if lps else None)


class WhisperCT2Engine(_Engine):
    """faster-whisper. For the Hinglish model the English task token is used (that is how it
    was trained to emit romanized Hinglish)."""

    def __init__(self, name: str, model: str, hinglish: bool) -> None:
        super().__init__()
        self.name, self.model_ref, self.hinglish = name, model, hinglish

    def load(self) -> None:
        from faster_whisper import WhisperModel

        if self.hinglish:
            ensure_hinglish_ct2()
        self._model = WhisperModel(str(self.model_ref), device="cpu", compute_type="int8",
                                   cpu_threads=settings.cpu_threads, num_workers=1)
        self.warmup()
        self.ready = True

    def run(self, audio, lang):
        # Off by default: in tests/eval the prompt helped English but hurt Hindi (STT_HOTWORDS_PROMPT=1 to enable).
        # Hotwords are always applied afterwards as fuzzy post-correction (apply_hotwords).
        hot = (", ".join(settings.stt_hotwords) or None) if settings.stt_hotwords_prompt else None
        language = "en" if self.hinglish else ({"en": "en", "hi": "hi"}.get(lang) or settings.fw_language or None)
        segments, _info = self._model.transcribe(
            audio, beam_size=1, language=language, task="transcribe",
            without_timestamps=True, condition_on_previous_text=False, vad_filter=False,
            hotwords=hot,
        )
        segs = list(segments)
        text = " ".join(s.text.strip() for s in segs).strip()
        if not segs:
            return "", None
        if all(s.no_speech_prob > 0.8 for s in segs):
            return "", -9.0
        lp = float(np.average([s.avg_logprob for s in segs], weights=[max(1, len(s.text)) for s in segs]))
        return text, lp


class HFWhisperEngine(_Engine):
    """Original path: transformers pipeline (slowest, kept for comparison/eval)."""
    name = "hinglish"

    def load(self) -> None:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        torch.set_num_threads(settings.cpu_threads)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(settings.stt_model, dtype=torch.float32,
                                                          low_cpu_mem_usage=True, use_safetensors=True)
        processor = AutoProcessor.from_pretrained(settings.stt_model)
        self._model = pipeline("automatic-speech-recognition", model=model, tokenizer=processor.tokenizer,
                               feature_extractor=processor.feature_extractor, device="cpu")
        self.warmup()
        self.ready = True

    def run(self, audio, lang):
        out = self._model({"raw": audio, "sampling_rate": SAMPLE_RATE},
                          generate_kwargs={"task": "transcribe", "language": "en"},
                          return_timestamps=len(audio) > 30 * SAMPLE_RATE)
        return (out.get("text") or "").strip(), None


class Qwen3AsrOnnxEngine(_Engine):
    """Experimental: Qwen3-ASR-0.6B exported to ONNX for CPU. The community exports are
    ~2.5 GB, so nothing is downloaded automatically. Point QWEN3_ASR_DIR at a folder that
    contains an ``onnx_inference.py`` exposing ``transcribe(audio: np.ndarray, sr: int, language)``
    (see README). Falls back to the default engine if unavailable."""
    name = "qwen3-asr-onnx"

    def load(self) -> None:
        import importlib.util
        from pathlib import Path

        d = Path(settings.qwen3_asr_dir) if settings.qwen3_asr_dir else None
        if not d or not (d / "onnx_inference.py").exists():
            raise RuntimeError("Qwen3-ASR ONNX not installed: set QWEN3_ASR_DIR to a folder with onnx_inference.py")
        spec = importlib.util.spec_from_file_location("qwen3_asr_onnx", d / "onnx_inference.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        if not hasattr(mod, "transcribe"):
            raise RuntimeError("onnx_inference.py must define transcribe(audio, sr, language)")
        self._mod = mod
        self.warmup()
        self.ready = True

    def run(self, audio, lang):
        language = {"en": "English", "hi": "Hindi"}.get(lang)
        out = self._mod.transcribe(audio, SAMPLE_RATE, language)
        return (out if isinstance(out, str) else str(out.get("text", ""))).strip(), None


def ensure_hinglish_ct2() -> None:
    """Convert Whisper-Hindi2Hinglish-Swift -> CTranslate2 once (cached in data/models).

    Weights are stored as float32 and quantized to int8 when loaded (compute_type="int8"):
    same speed as converter-side int8, but measurably better Hindi WER in tests/eval."""
    out = settings.hinglish_ct2_dir
    if (out / "model.bin").exists():
        return
    log.info("Converting %s to CTranslate2 (one time, ~15 s)...", settings.stt_model)
    from ctranslate2.converters import TransformersConverter

    TransformersConverter(settings.stt_model, copy_files=["tokenizer.json", "preprocessor_config.json"]) \
        .convert(str(out), force=True)


def _make(name: str) -> _Engine:
    if name == "parakeet":
        return ParakeetEngine()
    if name == "hinglish-ct2":
        return WhisperCT2Engine("hinglish-ct2", settings.hinglish_ct2_dir, hinglish=True)
    if name == "faster-whisper":
        return WhisperCT2Engine("faster-whisper", settings.fw_model, hinglish=False)
    if name == "hinglish":
        return HFWhisperEngine()
    if name == "qwen3-asr-onnx":
        return Qwen3AsrOnnxEngine()
    raise ValueError(f"unknown STT engine {name}")


def _components(engine: str) -> list[str]:
    return ["parakeet", "hinglish-ct2"] if engine == "hybrid" else [engine]


# ---------------------------------------------------------------------------
# router
# ---------------------------------------------------------------------------
class STT:
    def __init__(self, engine: str | None = None) -> None:
        e = (engine or settings.stt_engine).lower()
        self.engine = e if e in ENGINES else "hybrid"
        self._engines: dict[str, _Engine] = {}
        self._errors: dict[str, str] = {}
        self._load_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self.status: dict[str, str] = {}

    @property
    def ready(self) -> bool:
        return any(e.ready for e in self._engines.values())

    def available(self) -> list[str]:
        return list(ENGINES)

    # -- loading --------------------------------------------------------
    def _load_one(self, name: str) -> _Engine | None:
        eng = self._engines.get(name)
        if eng and eng.ready:
            return eng
        if name in self._errors:
            return None
        self.status[name] = "loading"
        t0 = time.time()
        try:
            eng = _make(name)
            eng.load()
            self._engines[name] = eng
            self.status[name] = "ready"
            log.info("STT engine %s ready in %.1fs", name, time.time() - t0)
            return eng
        except Exception as e:  # noqa: BLE001
            log.exception("STT engine %s failed to load", name)
            self._errors[name] = f"{type(e).__name__}: {e}"
            self.status[name] = "error"
            return None

    def load(self, engine: str | None = None) -> None:
        """Load (and warm up) every component of an engine. Called at startup / in background."""
        engine = engine or self.engine
        with self._load_lock:
            names = _components(engine)
            for n in names:
                self._load_one(n)
            if engine == "hybrid" and "hinglish-ct2" in self._errors:
                self._load_one("hinglish")  # CT2 conversion failed -> transformers fallback
            if not self.ready:
                # last resort so the app still works
                for n in ("hinglish-ct2", "hinglish", "parakeet"):
                    if self._load_one(n):
                        break
            if not self.ready:
                raise RuntimeError("no STT engine could be loaded: " + "; ".join(self._errors.values()))

    def load_async(self, engine: str) -> None:
        threading.Thread(target=self.load, args=(engine,), daemon=True).start()

    def is_loaded(self, engine: str) -> bool:
        return all(self._engines.get(n) and self._engines[n].ready for n in _components(engine))

    def errors(self) -> dict[str, str]:
        return dict(self._errors)

    def _get(self, *names: str) -> _Engine | None:
        for n in names:
            e = self._engines.get(n)
            if e and e.ready:
                return e
        return None

    def _hindi_engine(self) -> _Engine | None:
        return self._get("hinglish-ct2", "hinglish", "qwen3-asr-onnx", "faster-whisper")

    # -- transcription --------------------------------------------------
    def transcribe(self, audio: np.ndarray, mode: str = "auto", engine: str | None = None,
                   prefer_hi: bool = False) -> STTResult:
        """audio: float32 mono 16 kHz in [-1, 1]. mode: auto | en | hi."""
        t0 = time.time()
        engine = engine or self.engine
        if not self.is_loaded(engine) and engine != self.engine:
            log.warning("STT engine %s not loaded yet, using %s for this turn", engine, self.engine)
            engine = self.engine
        if not self.ready:
            self.load()  # only reached when PRELOAD_MODELS=0
        res = STTResult(text="")
        dur_ms = 1000 * audio.size / SAMPLE_RATE
        if dur_ms < settings.stt_min_audio_ms:
            res.rejected = "too_short"
            return res
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak < 1e-3:
            res.rejected = "silence"
            return res
        audio = (audio / peak * 0.9 if peak > 1.0 or peak < 0.1 else audio).astype(np.float32)

        with self._run_lock:
            raw, lp, used, lang = self._route(audio, mode, engine, prefer_hi, res.tried)
        res.raw, res.confidence, res.engine, res.lang = raw, lp, used, lang
        res.ms = int((time.time() - t0) * 1000)
        min_lp = settings.stt_min_logprob
        if not raw or is_garbage_transcript(raw):
            res.rejected = "junk" if raw else "empty"
        elif lp is not None and lp < min_lp and used != "parakeet":
            res.rejected = "low_confidence"
        elif used == "parakeet" and lp is not None and lp < -1.0:
            res.rejected = "low_confidence"
        else:
            fixed = apply_hotwords(raw, settings.stt_hotwords)
            res.raw = fixed
            res.text = normalize_transcript(fixed)
        log.info("STT %.2fs audio -> %dms [%s lp=%s] %r%s", dur_ms / 1000, res.ms, used,
                 None if lp is None else round(lp, 3), raw, f" REJECTED({res.rejected})" if res.rejected else "")
        return res

    def _run(self, eng: _Engine, audio, lang, tried) -> tuple[str, float | None]:
        tried.append(eng.name)
        with eng._lock:
            return eng.run(audio, lang)

    @staticmethod
    def parakeet_accepts(text: str, lp: float | None) -> bool:
        """Is Parakeet's output real English (not a phonetic guess at Hindi speech)?"""
        if not text or lp is None:
            return False
        if any(ord(c) > 0x24F for c in text):  # non-Latin script (e.g. Cyrillic) -> not English
            return False
        if detect_lang(text) == "hi":
            return False
        words = text.split()
        if lp >= -0.04 and len(words) <= 3:
            return True
        return lp >= settings.hybrid_min_logprob and english_score(text) >= 0.2

    def _route(self, audio, mode, engine, prefer_hi, tried):
        if engine != "hybrid":
            eng = self._get(engine) or self._get("hinglish-ct2", "hinglish", "parakeet")
            text, lp = self._run(eng, audio, mode if mode in ("en", "hi") else "", tried)
            lang = "en" if eng.name == "parakeet" else ("hi" if mode == "hi" else detect_lang(text))
            return text, lp, eng.name, lang
        parakeet, hindi = self._get("parakeet"), self._hindi_engine()
        if mode == "en" and parakeet:
            text, lp = self._run(parakeet, audio, "en", tried)
            return text, lp, "parakeet", "en"
        if (mode == "hi" or prefer_hi or not parakeet) and hindi:
            text, lp = self._run(hindi, audio, "hi", tried)
            if mode != "hi" and parakeet and detect_lang(text) == "en" and english_score(text) >= 0.3:
                # sticky-Hindi guess was wrong: the user switched to English -> use the better English model
                ptext, plp = self._run(parakeet, audio, "en", tried)
                if self.parakeet_accepts(ptext, plp):
                    return ptext, plp, "parakeet", "en"
            return text, lp, hindi.name, ("hi" if mode == "hi" else detect_lang(text))
        if parakeet:
            text, lp = self._run(parakeet, audio, "en", tried)
            if self.parakeet_accepts(text, lp) or not hindi:
                return text, lp, "parakeet", "en"
            htext, hlp = self._run(hindi, audio, "hi", tried)
            return htext, hlp, hindi.name, detect_lang(htext) if htext else "hi"
        raise RuntimeError("no STT engine loaded")


stt = STT()
