"""Sanity checks: Python, CPU/RAM, espeak-ng, Gemini key + which models it can use, tools.

    python scripts/setup/check_system.py
"""
import asyncio
import os
import platform
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.core.config import settings  # noqa: E402

ok = lambda m: print(f"  [OK]   {m}")  # noqa: E731
warn = lambda m: print(f"  [WARN] {m}")  # noqa: E731
bad = lambda m: print(f"  [FAIL] {m}")  # noqa: E731

print("System")
v = sys.version_info
(ok if (3, 10) <= v[:2] <= (3, 12) else bad)(f"Python {platform.python_version()} (3.10-3.12 recommended)")
ok(f"{platform.system()} {platform.release()}, {os.cpu_count()} CPU threads, using {settings.cpu_threads}")
try:
    import psutil  # optional

    gb = psutil.virtual_memory().total / 1e9
    (ok if gb >= 8 else warn)(f"RAM {gb:.1f} GB")
except ImportError:
    pass

print("Speech")
if shutil.which("espeak-ng") or Path(r"C:\Program Files\eSpeak NG\espeak-ng.exe").exists():
    ok("espeak-ng installed")
else:
    try:
        import espeakng_loader  # noqa: F401

        ok("espeak-ng bundled via espeakng-loader")
    except ImportError:
        warn("espeak-ng not found - Hindi TTS needs it: https://github.com/espeak-ng/espeak-ng/releases")
for mod in ("onnx_asr", "faster_whisper", "ctranslate2", "supertonic", "onnxruntime", "torch", "transformers",
            "kokoro", "sentence_transformers", "ddgs", "google.genai"):
    try:
        __import__(mod)
        ok(f"import {mod}")
    except Exception as e:  # noqa: BLE001
        bad(f"import {mod}: {e}")

(ok if (settings.hinglish_ct2_dir / "model.bin").exists() else warn)(
    f"Whisper-Hinglish CTranslate2 model {'present' if (settings.hinglish_ct2_dir / 'model.bin').exists() else 'missing - run scripts/setup/download_models.py'}")
(ok if (settings.supertonic_dir / "onnx").exists() else warn)(
    f"Supertonic-3 {'present' if (settings.supertonic_dir / 'onnx').exists() else 'missing - run scripts/setup/download_models.py'}")
print(f"  [INFO] STT_ENGINE={settings.stt_engine}  TTS_ENGINE={settings.tts_engine}  CPU_THREADS={settings.cpu_threads}")

print("Gemini")
if not settings.gemini_api_key:
    bad("GEMINI_API_KEY is empty in .env  ->  https://aistudio.google.com/apikey")
else:
    from backend.agent.llm import list_models

    try:
        models = asyncio.run(list_models())
        flash = [m for m in models if "flash" in m or "gemma" in m]
        ok(f"key works, {len(models)} models visible")
        print("        flash/gemma models:", ", ".join(sorted(flash)[:20]))
        for name in (settings.gemini_model, settings.gemini_fallback_model):
            (ok if name in models else warn)(f"configured model '{name}' {'available' if name in models else 'NOT listed - pick one above'}")
    except Exception as e:  # noqa: BLE001
        bad(f"Gemini call failed: {e}")

print("Tools")
from backend.tools import registry  # noqa: E402


async def _tools():
    for name, args in (("get_weather", {"location": settings.default_city}),
                       ("web_search", {"query": "India cricket news", "max_results": 2})):
        r = await registry.call(name, args)
        (bad if isinstance(r, dict) and "error" in r else ok)(f"{name}: {str(r)[:110]}")


asyncio.run(_tools())
