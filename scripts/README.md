# Scripts

Run them from the project root with the venv's Python, e.g.
`.\.venv\Scripts\python.exe scripts\setup\check_system.py`.

## setup/

| Script | What it does |
|---|---|
| `download_models.py` | Downloads the speech and embedding models (~2 GB, once). `--all` adds the Kokoro fallback |
| `fetch_vendor.py` | Downloads the browser voice-detector files into `frontend/vendor/` (~14 MB, SHA-256 checked) |
| `check_system.py` | Checks Python, packages, models and your Gemini key, and lists the models the key can use |
| `make_cert.py` | Self-signed https certificate so phones on your Wi-Fi get the microphone (prints the `.env` lines) |
| `make_icons.py` | Builds every app icon from `frontend/icons/logo.svg` or `--source your.png` (needs Pillow) |
| `prune_hf_cache.py` | Removes unused model-cache files (the Docker build uses it) |

## eval/

| Script | What it does |
|---|---|
| `bench_latency.py` | Latency benchmark (STT → Gemini → TTS) on 12 clips from `tests/eval/audio`. `--no-llm` skips Gemini |
| `eval_stt.py` | Speech-to-text accuracy (WER/CER) per language |
| `eval_agent.py` | 25 prompts: right tool, right reply language and script. `--live` uses the real tools |
| `eval_actions.py` | FunctionGemma accuracy on held-out commands |
| `make_eval_audio.py` | Regenerates the eval clips with synthetic voices |
| `evalkit.py` | WER/CER helpers used by `eval_stt.py` |

## finetune/

| Script | What it does |
|---|---|
| `generate_dataset.py` | FunctionGemma training data (JSONL) from the action registry, into `data/finetune/` |
