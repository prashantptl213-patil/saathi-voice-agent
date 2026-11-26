# Development

## Setup in detail

`setup.ps1` does the following, once:

1. Creates `.venv` and installs CPU-only PyTorch, then `requirements.txt`.
2. Copies `.env.example` → `.env`. Put your `GEMINI_API_KEY` there, never in `.env.example`.
3. Downloads and prepares the models into `data/models/`, about 2 GB: Parakeet 650 MB, Supertonic 400 MB,
   Whisper-Hinglish 290 MB plus its CTranslate2 copy, and e5 470 MB.
4. Downloads the browser voice-detector files and the QR code library into `frontend/vendor/` (about 14 MB,
   SHA-256 checked).
5. Runs `scripts/setup/check_system.py`, which also lists the Gemini models your key can use.

If PowerShell blocks scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

VS Code launch configurations (`.vscode/launch.json`) include: server, text-only agent chat, pytest, latency
benchmark (with or without Gemini), STT eval, agent eval, make eval audio, and system check.

## Tests and lint

```powershell
.\.venv\Scripts\python.exe -m pytest -q     # fast: no models, no network
ruff check .                                 # lint (ruff check . --fix fixes most issues)
node --test tests/js                         # action lookup, intent parser, links (Node 18+, no npm packages)
```

CI (`.github/workflows/ci.yml`) runs ruff, pytest and the Node tests with only `requirements-ci.txt` installed, then builds the
Docker image without pushing it. Heavy libraries (torch, ONNX, Supertonic) are imported lazily inside the engines,
so the tests never load them.

## Latency tuning

Every turn logs one line on the server, for example:

```
latency: turn 7 | stt_done=310 | llm_first_token=1180 | first_sentence_ready=1182 | first_tts_done=1590 |
first_audio_sent=1600 | turn_done=4300 | client.e2e_ms=1650 | client.vad_silence_ms=500 | stt=parakeet | lang=en
```

Times are in ms since the audio reached the server. `client.e2e_ms` is measured in the browser, from the end of
speech to the moment the first audio starts playing.

| Knob | Where | Effect |
|---|---|---|
| Silence to end a turn | Settings → Listening | The biggest win: 500 ms by default (the vad-web default is 1400 ms). Lower is faster but may cut you off |
| `CPU_THREADS` | `.env` | Physical cores by default. More threads were **slower** on the test laptop |
| `SUPERTONIC_FIRST_STEPS` | `.env` | 2–3 saves ~0.1–0.2 s on the first chunk but sounds robotic. 0 = same as `SUPERTONIC_STEPS` |
| `FIRST_CHUNK_MIN_WORDS` / `MAX_WORDS` | `.env` | The first spoken chunk is 4–10 words; 1–2 word sentences are merged with the next one |
| `GEMINI_THINKING=off` | `.env` | Gemini 3 maps it to `minimal` |
| Language mode | Header | Forcing English or Hindi skips the hybrid router's second pass |
| `FILLER_AUDIO=1` | `.env` | Plays "One moment." as soon as a slow tool starts |
| Power | Windows | On battery with the Balanced power plan, the local stages were about 2× slower |

**Benchmark**: `python scripts\eval\bench_latency.py` runs `tests\audio\*.wav` through STT → Gemini → chunker → TTS, the
same way the server does, and prints p50/p90 per stage.
- `--no-llm` skips Gemini, so it uses no quota.
- `--glob "chat*.wav"` runs only the turns that don't call tools.

## Evaluation

- `python scripts\eval\make_eval_audio.py` regenerates the 30 eval clips (10 English, 10 Hindi, 10 Hinglish, defined in
  `tests\eval\manifest.json`) and the benchmark clips, using synthetic voices plus light noise. Synthetic speech is
  cleaner than a real mic, so treat the WER as optimistic. To use your own recordings, save them as
  `tests\eval\audio\<id>.wav` and pass `--keep`.
- `python scripts\eval\eval_stt.py [--engines hybrid,parakeet,hinglish-ct2] [-v]` prints WER/CER per language.
- `python scripts\eval\eval_agent.py` runs 25 prompts and checks the tool called and the reply language and script. Tools
  are mocked unless you pass `--live`. It uses about 50 Gemini requests, so add `--delay` on the free tier.

Results on a 4-core laptop (synthetic clips):

| STT engine | EN WER | HI WER | Hinglish WER | p50 latency |
|---|---|---|---|---|
| hinglish (transformers) | 5.6% | 14.9% | 12.9% | 3254 ms |
| hinglish-ct2 | 5.6% | 13.4% | 12.9% | 778 ms |
| parakeet | 14.1% | 92.5% | 95.2% | 255 ms |
| hybrid | 9.9% | 13.4% | 12.9% | 974 ms |

## Web app assets

- Icons: edit `frontend/icons/logo.svg`, or bring a PNG, then run `python scripts\setup\make_icons.py [--source logo.png]`.
- The service worker (`frontend/sw.js`) caches only the app shell. Its cache name includes a hash of the files, so
  each deploy replaces it. To check installability: Chrome DevTools → **Application** → *Manifest*.
