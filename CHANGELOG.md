# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-11-20

First public release.

### Added
- Real-time voice-to-voice assistant in English, Hindi and Hinglish, with hands-free VAD, push-to-talk and barge-in.
- Hybrid local STT: `nvidia/parakeet-tdt-0.6b-v3` (ONNX int8) for English and
  `Oriserve/Whisper-Hindi2Hinglish-Swift` on CTranslate2 for Hindi/Hinglish, with confidence-based routing.
- Supertone Supertonic-3 TTS (44.1 kHz, 10 voices), with Kokoro and Windows SAPI as automatic fallbacks.
- Streaming pipeline: the first 4–10 words are spoken while Gemini is still writing; audio goes over binary WebSocket frames.
- Gemini tools (called in parallel with TTL caching): weather, cricket, web search, notes, reminders, time and document search.
- Automatic switch to the fallback model on 429, with a 60 s cooldown on the main model.
- Local RAG over your documents with page and heading citations; optional cross-encoder reranker.
- Rejection of hallucinated or junk transcripts, hotwords, and transcript normalization (numbers, casing).
- A new chat UI (vanilla ES modules): conversation sidebar, tool chips, citations, voice mode, settings,
  latency panel, and light/dark themes.
- SQLite storage and a REST API for conversations and messages.
- Benchmark and eval scripts: `bench_latency.py`, `eval_stt.py`, `eval_agent.py`.
- App version shown in `/api/health` and in the UI footer.
- GitHub Actions CI: ruff, pytest (no model downloads) and a Docker build.
- Production Docker image: python:3.11-slim, multi-stage, CPU-only torch, models baked in, non-root, `/healthz`.
- Optional login (`APP_PASSWORD`): signed HttpOnly cookie on every route and the WebSocket; login rate limit;
  upload, audio and turn caps; WebSocket origin check; security headers; no stack traces sent to clients.
- Google Cloud Run deployment (`deploy/cloudrun.ps1`): scale to zero, Secret Manager, a Cloud Storage bucket for
  persistence (`STORAGE_BACKEND=gcs`), a budget alert, and a one-command teardown.
- Idle auto-disconnect (`IDLE_DISCONNECT_MIN`) to avoid paying for forgotten tabs.
- Installable PWA: web manifest, original icon set (`scripts/setup/make_icons.py`), app-shell service worker with an
  offline page, a self-hosted VAD/onnxruntime (`scripts/setup/fetch_vendor.py`), and gzip (the 11 MB WASM downloads as 2.9 MB).
- Phone UI: two-row composer, larger touch targets, safe areas, Screen Wake Lock in voice mode, and
  microphone-permission explainer and help screens.

### Performance (CPU laptop, on battery, p50, Gemini excluded)
- STT 4.9 s → 2.3 s; first TTS audio 8.3 s → 3.3 s; VAD end-of-turn 1400 ms → 500 ms.

[1.0.0]: https://github.com/Prashant-Patil98/saathi-voice-agent/releases/tag/v1.0.0
