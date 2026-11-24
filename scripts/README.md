# Scripts

Run them from the project root with the virtual environment's Python, for example
`.\.venv\Scripts\python.exe scripts\setup\check_system.py`.

| Script | What it does |
|---|---|
| `download_models.py` | Downloads and prepares the speech and embedding models (~2 GB, one time). `--all` adds the Kokoro fallback |
| `fetch_vendor.py` | Downloads the browser voice-detector files into `static/vendor/` (~14 MB, SHA-256 checked) |
| `check_system.py` | Checks Python, packages, models and your Gemini key, and lists the models the key can use |
| `bench_latency.py` | Latency benchmark (STT → Gemini → TTS) on `tests/audio/*.wav`. `--no-llm` skips Gemini |
| `eval_stt.py` | Speech-to-text accuracy (WER/CER) per language on `tests/eval/` |
| `eval_agent.py` | 25-prompt agent check: right tool, right reply language and script. `--live` uses real tools |
| `generate_dataset.py` | FunctionGemma fine-tuning data (JSONL, official format) from the action registry -> `data/finetune/` |
| `eval_actions.py` | FunctionGemma accuracy on held-out commands: per action, arguments, invalid output, latency |
| `make_eval_audio.py` | Regenerates the eval and benchmark clips with synthetic voices |
| `make_icons.py` | Generates every app icon from `frontend/icons/logo.svg` or `--source your.png` (needs Pillow) |
| `prune_hf_cache.py` | Removes unused model-cache files (used by the Docker build) |
