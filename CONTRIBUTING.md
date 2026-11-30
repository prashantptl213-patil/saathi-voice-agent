# Contributing

Thanks for helping out! Keep changes small and focused.

1. Fork the repo and create a branch: `git checkout -b fix/short-name`.
2. Set it up locally with `.\setup.ps1` (Windows). See [docs/development.md](docs/development.md) for details.
3. Before you push, run:
   ```bash
   ruff check .          # lint (ruff check . --fix fixes most issues)
   pytest -q             # fast tests: no models, no network
   ```
4. New settings go behind an environment variable with a safe default. Add them to `.env.example` and the README table.
5. Never commit secrets (`.env`, keys, keystores) or personal data (`data/`).
6. Open a pull request that explains what changed and why. For latency or accuracy changes, include the
   before/after numbers from `scripts/eval/bench_latency.py` or `scripts/eval/eval_stt.py`.

Rules: stay free and open source, stay CPU-friendly, and don't add paid services.
