# Saathi: a real-time voice assistant for English, Hindi and Hinglish

[![CI](https://github.com/Prashant-Patil98/saathi-voice-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Prashant-Patil98/saathi-voice-agent/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.0.0-blue) ![license](https://img.shields.io/badge/license-MIT-green)
![python](https://img.shields.io/badge/python-3.11-blue)

Talk or type to Saathi in the browser. It hears you with local speech-to-text, thinks with Google Gemini (free tier),
uses tools (weather, cricket, web search, notes, reminders, your own documents) and **speaks back sentence by
sentence**. You can interrupt it at any time. Speech recognition and synthesis run on your own CPU: no GPU and no
paid services.

| Desktop | Voice mode | Phone (installable app) |
|---|---|---|
| ![Desktop chat](docs/screenshots/desktop.png) | ![Voice mode](docs/screenshots/voice-mode.png) | ![Phone](docs/screenshots/phone.png) |

## Features

- **Voice in, voice out** in English, Hindi and Hinglish: hands-free (voice detection) or push-to-talk, with barge-in.
- **Fast replies**: the first few words are spoken while Gemini is still writing the rest.
- **Local speech models**: Parakeet (English) and Whisper-Hinglish (Hindi) for speech-to-text, and Supertonic-3
  for speech, with 10 voices that speak both languages.
- **Tools**: weather, live cricket, web search, notes, reminders, and questions about your own documents with citations.
- **Voice-controlled app and PC actions**: "dark mode on karo", "open settings", "new chat", "mute",
  "YouTube kholo", and on your own Windows PC "open calculator" or "write in Notepad: …".
- **Hands-free extras**: "Hey Saathi" wake word, Hindi ⇄ English translate mode, memory, personalities,
  repeating reminders with phone notifications, timers, lists and a morning brief.
- **Chat history**: search, pin, rename, regenerate, replay, plus latency details for every turn.
- **Optional voice actions with FunctionGemma-270M** (on-device): "switch to dark mode", "scroll down",
  "fill the email field with …", "click save" run as checked actions without Gemini, with confirmation for
  risky ones and undo. See [docs/actions.md](docs/actions.md).
- **Native Android app** (`android/`) with reminders that ring from the phone itself.
- **Installable app (PWA)** for Android and desktop, with an offline page and a phone-friendly layout.
- **Ready to deploy**: Docker image, optional password login, and a low-cost Google Cloud Run script.

## Quick start (Windows)

You need **Python 3.11** (`winget install Python.Python.3.11`) and a free **Gemini API key** from
https://aistudio.google.com/apikey.

```powershell
git clone https://github.com/Prashant-Patil98/saathi-voice-agent.git
cd saathi-voice-agent
.\setup.ps1        # creates .venv, installs dependencies, downloads models (~2 GB, one time), creates .env
notepad .env       # set GEMINI_API_KEY=...
.\run.ps1          # opens http://127.0.0.1:8000
```

Use **Chrome or Edge**, click the mic, and allow microphone access. Headphones make interrupting much more reliable.

### Voice actions (optional)

```powershell
$env:ENABLE_FUNCTION_ACTIONS = "1"; .\run.ps1   # first start downloads FunctionGemma (ONNX, ~800 MB)
```

Then say "switch to dark mode", "scroll down", "search for rent" or "submit the message form" (it asks for a
yes first). **Adding an action** takes one entry in `backend/actions/registry.py` and one handler in
`frontend/js/actions/executor.js`. The base model gets few commands right; make training data with
`scripts\finetune\generate_dataset.py`, fine-tune with Google's guide, and measure with `scripts\eval\eval_actions.py`.
Details: [docs/actions.md](docs/actions.md).

## Documentation

| Guide | What's inside |
|---|---|
| [User guide](docs/user-guide.md) | Using the app, installing it on your phone, troubleshooting |
| [Architecture](docs/architecture.md) | How a voice turn flows, the models, project layout, API and WebSocket protocol |
| [Configuration](docs/configuration.md) | Every `.env` setting, with defaults |
| [Development](docs/development.md) | Setup details, tests, latency tuning, benchmarks and evaluation |
| [Voice actions](docs/actions.md) | FunctionGemma actions: how a command is checked and run, adding an action, fine-tuning |
| [Deployment](docs/deployment.md) | Docker, login and security, and [Google Cloud Run](deploy/cloudrun.md) |
| [Scripts](scripts/README.md) | Helper scripts: model download, benchmarks, evals, icons |

## Project structure

```
backend/        Python server (FastAPI): api/ routes, ws/ voice session, agent/ (Gemini, RAG), voice/ (STT, TTS,
                wake word), actions/ (FunctionGemma), tools/, storage/, services/, core/
frontend/       Web app: plain JS modules in js/core, voice, chat, panels, features, actions; css/; PWA files
android/        Native Android app (Kotlin) that talks to your Saathi server
scripts/        setup/, eval/ and finetune/ helpers
tests/          pytest suite (no models or network needed), js/ (node:test), eval/ clips
deploy/         Docker entrypoint and Google Cloud Run deployment
docs/           Documentation and screenshots
data/docs/      Your personal documents for Q&A (a sample is included)
```

## Tech stack

FastAPI + WebSocket · Gemini (google-genai) · Parakeet-TDT-0.6B-v3 (onnx-asr) · Whisper-Hindi2Hinglish (CTranslate2) ·
Supertonic-3 TTS · Silero VAD in the browser · multilingual-e5 embeddings + BM25 · SQLite · vanilla JS PWA

## Contributing and license

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [CHANGELOG](CHANGELOG.md).
The code is released under the [MIT License](LICENSE). Each model keeps its own license: Parakeet (CC-BY-4.0),
Whisper-Hinglish (Apache-2.0), Supertonic (OpenRAIL-M weights, MIT code), Kokoro (Apache-2.0) and e5 (MIT).
Check each model card before commercial use.
# saathi-voice-agent
