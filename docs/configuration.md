# Configuration

All settings live in `.env` in the project root. Copy it from [`.env.example`](../.env.example), which `setup.ps1`
does for you. Every option has a safe default; only `GEMINI_API_KEY` is required. Never commit `.env`.

## Required and identity

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` | *(required)* | Free key from https://aistudio.google.com/apikey |
| `ASSISTANT_NAME` / `USER_NAME` | `Saathi` / empty | Names used in the prompt and the UI |
| `DEFAULT_CITY` / `TIMEZONE` | `Bangalore` / `Asia/Kolkata` | Used by weather and reminders when you don't say otherwise |

## Language model (Gemini)

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL` | `gemini-3.6-flash` / `gemini-3.5-flash-lite` | Main model, and the model used on 429/5xx and for small helper calls. Run `python scripts\check_system.py` to list what your key can use |
| `GEMINI_THINKING` / `GEMINI_THINKING_DOCS` | `off` / `low` | Thinking level for chat, and after a document search |
| `MAX_HISTORY_TURNS` | `12` | Past turns sent to Gemini |
| `AUTO_TITLE` | `words` | `words` = first words of the chat, `llm` = a Gemini-written title |

## Speech-to-text

| Variable | Default | What it does |
|---|---|---|
| `STT_ENGINE` | `hybrid` | `hybrid`, `parakeet`, `hinglish-ct2`, `hinglish`, `faster-whisper`, `qwen3-asr-onnx` |
| `PARAKEET_MODEL` / `PARAKEET_QUANTIZATION` | `nemo-parakeet-tdt-0.6b-v3` / `int8` | English model |
| `STT_MODEL` / `HINGLISH_CT2_DIR` | `Oriserve/Whisper-Hindi2Hinglish-Swift` / `data/models/whisper-hinglish-swift-ct2` | Hindi model and its converted copy |
| `FASTER_WHISPER_MODEL` / `FASTER_WHISPER_LANGUAGE` | `small` / auto | Only for `STT_ENGINE=faster-whisper` |
| `QWEN3_ASR_DIR` | empty | Only for the experimental Qwen3-ASR engine |
| `STT_HOTWORDS` / `STT_HOTWORDS_PROMPT` | `Saathi,Bangalore,…` / `0` | Custom vocabulary ("Sathi" → "Saathi"); optionally also given to Whisper as a prompt |
| `STT_HYBRID_MIN_LOGPROB` | `-0.12` | Parakeet confidence needed before Whisper is skipped |
| `STT_MIN_LOGPROB` / `STT_MIN_AUDIO_MS` | `-1.0` / `250` | Rejects hallucinations and too-short audio |
| `CPU_THREADS` | physical cores | Threads for speech models. Set it to the CPU count in containers |

## Text-to-speech

| Variable | Default | What it does |
|---|---|---|
| `TTS_ENGINE` | `supertonic` | `supertonic`, `kokoro`, `kokoro-onnx`, `sapi` (falls back in that order) |
| `SUPERTONIC_MODEL` / `SUPERTONIC_DIR` | `supertonic-3` / `data/models/supertonic3` | Model and its folder |
| `SUPERTONIC_STEPS` / `SUPERTONIC_FIRST_STEPS` | `4` / `0` (= same) | Voice quality vs. speed. Fewer first-chunk steps start faster but sound robotic |
| `VOICE_EN` / `VOICE_HI` / `TTS_SPEED` | `F1` / `F1` / `1.05` | Default voices and speed (changeable in Settings) |
| `FIRST_CHUNK_MIN_WORDS` / `FIRST_CHUNK_MAX_WORDS` | `4` / `10` | Size of the first spoken chunk |
| `FILLER_AUDIO` | `1` | Says "One moment." when a slow tool starts |

## Documents (RAG) and tools

| Variable | Default | What it does |
|---|---|---|
| `EMBED_MODEL` / `DOCS_DIR` | `intfloat/multilingual-e5-small` / `data/docs` | Document search |
| `RERANKER` / `RERANKER_MODEL` | `0` / `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | Optional reranker (about 470 MB download) |
| `CRICAPI_KEY` | empty | Optional free cricket API key; otherwise web search is used |
| `CACHE_WEATHER_S` / `CACHE_CRICKET_S` / `CACHE_SEARCH_S` | `600` / `30` / `300` | Tool result cache times (seconds) |

## Local action router (optional)

| Variable | Default | What it does |
|---|---|---|
| `ROUTER_ENABLED` | `0` | Turn the FunctionGemma router on. See [router.md](router.md) |
| `ROUTER_BACKEND` | `transformers` | `transformers` (uses `ROUTER_MODEL`) or `onnx` (uses `ROUTER_ONNX_MODEL`) |
| `ROUTER_MODEL` | `google/functiongemma-270m-it` | Hugging Face model or local folder (e.g. your fine-tuned checkpoint). Gated: needs `HF_TOKEN` |
| `ROUTER_ONNX_MODEL` / `ROUTER_ONNX_FILE` | `onnx-community/functiongemma-270m-it-ONNX` / `model_q4.onnx` | ONNX model and file |
| `ROUTER_TOOLS` | the simple actions (notes, reminders, time, weather, cricket, app and PC actions) | Whitelist of tools the router may call |
| `ROUTER_MAX_NEW_TOKENS` / `ROUTER_MAX_WORDS` | `128` / `30` | Generation limit; longer requests skip the router |
| `HF_TOKEN` | empty | Hugging Face token for the gated model |

## App and PC actions

| Variable | Default | What it does |
|---|---|---|
| `DESKTOP_ACTIONS` | `auto` | `open_app` and `write_in_notepad` (Notepad, Calculator, Paint, File Explorer, Windows Settings). `auto` = on only on Windows with `HOST` = `127.0.0.1`/`localhost`; `1` = on (Windows only); `0` = off. App actions (theme, panels, mute, new chat, voice mode, websites) are always available |

## Server, storage and security

| Variable | Default | What it does |
|---|---|---|
| `HOST` / `PORT` / `PRELOAD_MODELS` | `127.0.0.1` / `8000` / `1` | Server address; load models at startup |
| `LOG_LEVEL` | `INFO` | Server log detail |
| `DB_PATH` / `DOCS_DIR` / `INDEX_DIR` / `MODELS_DIR` | `data/...` | Where data and models live (Docker: `/data/...`, `/models`) |
| `APP_PASSWORD` | empty (= no login) | **Set it for any public deployment.** Turns on the login page |
| `SESSION_SECRET` / `SESSION_DAYS` | derived / `30` | Signs the login cookie; how long a login lasts |
| `ALLOWED_ORIGINS` | empty | Extra sites allowed to open the WebSocket |
| `MAX_UPLOAD_MB` / `MAX_AUDIO_S` / `TURNS_PER_MINUTE` | `10` / `60` / `20` | Abuse limits |
| `IDLE_DISCONNECT_MIN` | `0` (off) | The browser disconnects after N idle minutes (saves money on Cloud Run) |
| `STORAGE_BACKEND` | `local` | `gcs` = also save the DB, docs and index to a Cloud Storage bucket |
| `GCS_BUCKET` / `GCS_PREFIX` / `PERSIST_INTERVAL_S` | empty / `saathi` / `30` | Bucket, folder inside it, and how often changes are saved |

## Engine notes

- **Qwen3-ASR** has no official CPU ONNX build, and the community exports are about 2.5 GB, so nothing is downloaded.
  To try it, point `QWEN3_ASR_DIR` at a folder whose `onnx_inference.py` exposes `transcribe(audio, sr, language)`.
- **Hotwords**: in the evaluation, also prompting Whisper with them (`STT_HOTWORDS_PROMPT=1`) helped English but hurt Hindi.
- **Rejected transcripts** (too short, silence, low confidence, known Whisper junk such as "Thanks for watching")
  show "didn't catch that" and are never sent to Gemini.
- **Kokoro-ONNX**: `pip install kokoro-onnx` and put the files in `data/models/kokoro-onnx/`.
