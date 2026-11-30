"""Pre-download / prepare every open-source model so the first conversation is fast.

    python scripts/setup/download_models.py            # models for the engines in .env
    python scripts/setup/download_models.py --all      # also the Kokoro fallback

Sizes (approx.): Parakeet int8 650 MB · Supertonic-3 400 MB · Whisper-Hinglish-Swift 290 MB
(+ 280 MB CTranslate2 copy) · multilingual-e5-small 470 MB · Kokoro 330 MB (fallback).
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.core.config import settings  # noqa: E402


def step(label, fn):
    t = time.time()
    print(f"-> {label} ...", flush=True)
    try:
        fn()
        print(f"   ok ({time.time() - t:.0f}s)")
    except Exception as e:  # noqa: BLE001
        print(f"   FAILED: {type(e).__name__}: {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="also download the Kokoro fallback TTS")
    args = ap.parse_args()

    from backend.voice.stt import STT
    from backend.voice.tts import TTS

    stt_engine = settings.stt_engine
    step(f"STT ({stt_engine}): download, convert and warm up", lambda: STT(stt_engine).load(stt_engine))
    step(f"TTS ({settings.tts_engine})", lambda: TTS().load())
    if args.all or settings.tts_engine == "kokoro":
        from huggingface_hub import snapshot_download

        step("Kokoro-82M (fallback TTS)", lambda: snapshot_download(
            "hexgrad/Kokoro-82M", allow_patterns=["*.json", "*.pth", "voices/af_*.pt", "voices/am_*.pt",
                                                  "voices/bf_*.pt", "voices/bm_*.pt", "voices/h*.pt"]))

    def emb():
        from backend.agent.rag import rag
        rag.embed(["test"], is_query=True)
    step(f"Embeddings ({settings.embed_model})", emb)


if __name__ == "__main__":
    main()
