"""Central configuration, loaded from .env (see .env.example).

Every optional engine/feature has a safe default so the app still runs if an optional
package is missing.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
MODELS_DIR = ROOT / os.getenv("MODELS_DIR", "data/models").strip()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    return _env(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str = "") -> list[str]:
    return [w.strip() for w in _env(name, default).split(",") if w.strip()]


def _env2(name: str, old: str, default: str = "") -> str:
    """New setting name first, then its older name."""
    return _env(name) or _env(old, default)


def _int2(name: str, old: str, default: int) -> int:
    try:
        return int(_env2(name, old, str(default)))
    except ValueError:
        return default


def _default_threads() -> int:
    """Physical cores are usually fastest for ONNX/CT2 on laptops (hyper-threads hurt)."""
    try:
        import psutil

        n = psutil.cpu_count(logical=False)
        if n:
            return max(1, min(n, 8))
    except Exception:  # noqa: BLE001
        pass
    return max(1, min((os.cpu_count() or 4) // 2, 8))


@dataclass
class Settings:
    # --- identity ---
    assistant_name: str = field(default_factory=lambda: _env("ASSISTANT_NAME", "Saathi"))
    user_name: str = field(default_factory=lambda: _env("USER_NAME", ""))
    timezone: str = field(default_factory=lambda: _env("TIMEZONE", "Asia/Kolkata"))
    default_city: str = field(default_factory=lambda: _env("DEFAULT_CITY", "Bangalore"))

    # --- LLM (Gemini free tier) ---
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.6-flash"))
    gemini_fallback_model: str = field(default_factory=lambda: _env("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"))
    # off | minimal | low | medium | high. Chat turns use GEMINI_THINKING; turns that hit
    # the personal documents (search_documents) switch to GEMINI_THINKING_DOCS.
    gemini_thinking: str = field(default_factory=lambda: _env("GEMINI_THINKING", "off"))
    gemini_thinking_docs: str = field(default_factory=lambda: _env("GEMINI_THINKING_DOCS", "low"))
    max_history_turns: int = field(default_factory=lambda: _int("MAX_HISTORY_TURNS", 12))
    max_tool_steps: int = field(default_factory=lambda: _int("MAX_TOOL_STEPS", 5))
    auto_title: str = field(default_factory=lambda: _env("AUTO_TITLE", "words"))  # words | llm

    # --- STT ---
    # hybrid         -> Parakeet for English, Whisper-Hinglish (CT2) for Hindi/Hinglish (default)
    # parakeet       -> nvidia/parakeet-tdt-0.6b-v3 via onnx-asr (English + 24 EU languages, no Hindi)
    # hinglish-ct2   -> Oriserve Whisper-Hindi2Hinglish-Swift converted to CTranslate2 int8
    # hinglish       -> same model via transformers (slow, original path)
    # faster-whisper -> generic Whisper (FASTER_WHISPER_MODEL)
    # qwen3-asr-onnx -> experimental, needs a local Qwen3-ASR ONNX export (QWEN3_ASR_DIR)
    stt_engine: str = field(default_factory=lambda: _env("STT_ENGINE", "hybrid"))
    stt_model: str = field(default_factory=lambda: _env("STT_MODEL", "Oriserve/Whisper-Hindi2Hinglish-Swift"))
    hinglish_ct2_dir: Path = field(default_factory=lambda: ROOT / _env("HINGLISH_CT2_DIR", "data/models/whisper-hinglish-swift-ct2"))
    parakeet_model: str = field(default_factory=lambda: _env("PARAKEET_MODEL", "nemo-parakeet-tdt-0.6b-v3"))
    parakeet_quant: str = field(default_factory=lambda: _env("PARAKEET_QUANTIZATION", "int8"))
    fw_model: str = field(default_factory=lambda: _env("FASTER_WHISPER_MODEL", "small"))
    fw_language: str = field(default_factory=lambda: _env("FASTER_WHISPER_LANGUAGE", ""))  # "" = auto
    qwen3_asr_dir: str = field(default_factory=lambda: _env("QWEN3_ASR_DIR", ""))
    stt_hotwords: list[str] = field(default_factory=lambda: _list(
        "STT_HOTWORDS", "Saathi,Bangalore,reminder,IPL,Gemini"))
    stt_hotwords_prompt: bool = field(default_factory=lambda: _bool("STT_HOTWORDS_PROMPT", False))
    # hybrid: accept Parakeet when its mean token log-prob is above this, else re-run Whisper-Hinglish
    hybrid_min_logprob: float = field(default_factory=lambda: _float("STT_HYBRID_MIN_LOGPROB", -0.12))
    # reject Whisper output below this mean log-prob as a likely hallucination
    stt_min_logprob: float = field(default_factory=lambda: _float("STT_MIN_LOGPROB", -1.0))
    stt_min_audio_ms: int = field(default_factory=lambda: _int("STT_MIN_AUDIO_MS", 250))
    cpu_threads: int = field(default_factory=lambda: _int("CPU_THREADS", _default_threads()))

    # --- TTS ---
    # supertonic (Supertone Supertonic-3, ONNX, 31 languages incl. Hindi) | kokoro | kokoro-onnx | sapi
    tts_engine: str = field(default_factory=lambda: _env("TTS_ENGINE", "supertonic"))
    supertonic_model: str = field(default_factory=lambda: _env("SUPERTONIC_MODEL", "supertonic-3"))
    supertonic_dir: Path = field(default_factory=lambda: ROOT / _env("SUPERTONIC_DIR", "data/models/supertonic3"))
    supertonic_steps: int = field(default_factory=lambda: _int("SUPERTONIC_STEPS", 4))
    # 0 = same as SUPERTONIC_STEPS. Fewer steps on the first chunk saves ~0.1 s/step but sounds robotic.
    supertonic_first_steps: int = field(default_factory=lambda: _int("SUPERTONIC_FIRST_STEPS", 0))
    kokoro_onnx_dir: Path = field(default_factory=lambda: ROOT / _env("KOKORO_ONNX_DIR", "data/models/kokoro-onnx"))
    voice_en: str = field(default_factory=lambda: _env("VOICE_EN", "F1"))
    voice_hi: str = field(default_factory=lambda: _env("VOICE_HI", "F1"))
    tts_speed: float = field(default_factory=lambda: _float("TTS_SPEED", 1.05))
    first_chunk_min_words: int = field(default_factory=lambda: _int("FIRST_CHUNK_MIN_WORDS", 4))
    first_chunk_max_words: int = field(default_factory=lambda: _int("FIRST_CHUNK_MAX_WORDS", 10))
    filler_audio: bool = field(default_factory=lambda: _bool("FILLER_AUDIO", True))

    # --- RAG ---
    embed_model: str = field(default_factory=lambda: _env("EMBED_MODEL", "intfloat/multilingual-e5-small"))
    docs_dir: Path = field(default_factory=lambda: ROOT / _env("DOCS_DIR", "data/docs"))
    index_dir: Path = field(default_factory=lambda: ROOT / _env("INDEX_DIR", "data/index"))
    chunk_chars: int = field(default_factory=lambda: _int("CHUNK_CHARS", 900))
    chunk_overlap: int = field(default_factory=lambda: _int("CHUNK_OVERLAP", 150))
    reranker_enabled: bool = field(default_factory=lambda: _bool("RERANKER", False))
    reranker_model: str = field(default_factory=lambda: _env("RERANKER_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"))

    # --- tools ---
    cricapi_key: str = field(default_factory=lambda: _env("CRICAPI_KEY"))
    currents_api_key: str = field(default_factory=lambda: _env("CURRENTS_API_KEY"))
    db_path: Path = field(default_factory=lambda: ROOT / _env("DB_PATH", "data/assistant.db"))
    cache_weather_s: int = field(default_factory=lambda: _int("CACHE_WEATHER_S", 600))
    cache_cricket_s: int = field(default_factory=lambda: _int("CACHE_CRICKET_S", 30))
    cache_search_s: int = field(default_factory=lambda: _int("CACHE_SEARCH_S", 300))

    # --- voice actions: FunctionGemma in front of Gemini (backend/actions, docs/actions.md; off by default) ---
    # ROUTER_* names from earlier versions still work
    enable_function_actions: bool = field(default_factory=lambda: _bool(
        "ENABLE_FUNCTION_ACTIONS", _bool("ROUTER_ENABLED", False)))
    # onnx (default, no login) | transformers (ACTIONS_MODEL, gated: HF_TOKEN) | vllm | ollama (ACTIONS_ENDPOINT)
    actions_backend: str = field(default_factory=lambda: _env2("ACTIONS_BACKEND", "ROUTER_BACKEND", "onnx").lower())
    actions_model: str = field(default_factory=lambda: _env2("ACTIONS_MODEL", "ROUTER_MODEL",
                                                             "google/functiongemma-270m-it"))
    actions_onnx_model: str = field(default_factory=lambda: _env2(
        "ACTIONS_ONNX_MODEL", "ROUTER_ONNX_MODEL", "onnx-community/functiongemma-270m-it-ONNX"))
    actions_onnx_file: str = field(default_factory=lambda: _env2("ACTIONS_ONNX_FILE", "ROUTER_ONNX_FILE",
                                                                 "model_q4.onnx"))
    actions_endpoint: str = field(default_factory=lambda: _env("ACTIONS_ENDPOINT").rstrip("/"))
    actions_endpoint_model: str = field(default_factory=lambda: _env("ACTIONS_ENDPOINT_MODEL"))
    # which actions the model is offered (empty = all in backend/actions/registry.py)
    actions_allow: list[str] = field(default_factory=lambda: _list("ACTIONS_ALLOW") or _list("ROUTER_TOOLS"))
    actions_confirm: list[str] = field(default_factory=lambda: _list("ACTIONS_CONFIRM"))   # extra "confirm" actions
    actions_block: list[str] = field(default_factory=lambda: _list("ACTIONS_BLOCK"))       # never run these
    actions_url_allowlist: list[str] = field(default_factory=lambda: [d.lower() for d in _list(
        "ACTIONS_URL_ALLOWLIST", "youtube.com,google.com,wikipedia.org,github.com,whatsapp.com,instagram.com,"
        "facebook.com,x.com,linkedin.com,amazon.in,flipkart.com,netflix.com,hotstar.com,spotify.com,cricbuzz.com,"
        "espncricinfo.com,irctc.co.in,reddit.com")])
    actions_max_new_tokens: int = field(default_factory=lambda: _int2("ACTIONS_MAX_NEW_TOKENS",
                                                                      "ROUTER_MAX_NEW_TOKENS", 128))
    actions_max_words: int = field(default_factory=lambda: _int2("ACTIONS_MAX_WORDS", "ROUTER_MAX_WORDS", 30))
    actions_confirm_timeout_s: float = field(default_factory=lambda: _float("ACTIONS_CONFIRM_TIMEOUT_S", 15))
    actions_result_timeout_s: float = field(default_factory=lambda: _float("ACTIONS_RESULT_TIMEOUT_S", 4))
    actions_log_pii: bool = field(default_factory=lambda: _bool("ACTIONS_LOG_PII", False))

    # --- reminder notifications when the app is closed (Web Push; optional `pywebpush`) ---
    # push services want a contact in the VAPID "sub" claim: a mailto: or https: URL you control
    vapid_subject: str = field(default_factory=lambda: _env("VAPID_SUBJECT", "mailto:saathi@example.com"))

    # --- action tools (backend/tools/app_control.py) ---
    # open_app / write_in_notepad: auto = only on Windows with HOST bound to this machine; 1 = on (Windows); 0 = off
    desktop_actions: str = field(default_factory=lambda: _env("DESKTOP_ACTIONS", "auto"))

    # --- server ---
    host: str = field(default_factory=lambda: _env("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _int("PORT", 8000))
    # https on your own network, so phones can use the mic (scripts/setup/make_cert.py writes both files)
    ssl_certfile: str = field(default_factory=lambda: _env("SSL_CERTFILE", ""))
    ssl_keyfile: str = field(default_factory=lambda: _env("SSL_KEYFILE", ""))
    preload_models: bool = field(default_factory=lambda: _bool("PRELOAD_MODELS", True))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO").upper())

    # --- security (public deployments). Empty APP_PASSWORD = no login (local dev) ---
    app_password: str = field(default_factory=lambda: _env("APP_PASSWORD"))
    session_secret: str = field(default_factory=lambda: _env("SESSION_SECRET"))
    session_days: int = field(default_factory=lambda: _int("SESSION_DAYS", 30))
    allowed_origins: list[str] = field(default_factory=lambda: _list("ALLOWED_ORIGINS"))
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 10))
    max_audio_s: int = field(default_factory=lambda: _int("MAX_AUDIO_S", 60))
    turns_per_minute: int = field(default_factory=lambda: _int("TURNS_PER_MINUTE", 20))
    # client closes an idle WebSocket after this many minutes (0 = never). Saves money on Cloud Run.
    idle_disconnect_min: int = field(default_factory=lambda: _int("IDLE_DISCONNECT_MIN", 0))

    # --- persistence: local (disk) | gcs (Cloud Storage bucket, for Cloud Run) ---
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "local").lower())
    gcs_bucket: str = field(default_factory=lambda: _env("GCS_BUCKET"))
    gcs_prefix: str = field(default_factory=lambda: _env("GCS_PREFIX", "saathi"))
    persist_interval_s: int = field(default_factory=lambda: _int("PERSIST_INTERVAL_S", 30))


settings = Settings()
for p in (settings.docs_dir, settings.index_dir, settings.db_path.parent, MODELS_DIR):
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:  # read-only image layer (models baked in) is fine
        pass
