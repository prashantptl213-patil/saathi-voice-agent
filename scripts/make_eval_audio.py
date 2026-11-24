"""Generate the eval/bench WAVs (16 kHz mono) from tests/eval/manifest.json with Supertonic-3.

    python scripts/make_eval_audio.py            # writes tests/eval/audio/*.wav and tests/audio/*.wav
    python scripts/make_eval_audio.py --snr 20   # noisier

Synthetic speech is cleaner than a real microphone, so WER on it is optimistic. For a real
comparison record yourself: put <id>.wav files (same ids as the manifest) in tests/eval/audio/
and they are used as-is (pass --keep to not overwrite existing files).
"""
import argparse
import json
import shutil
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.voice.tts import SupertonicEngine, _resample  # noqa: E402

VOICES = ["M1", "F1", "M2", "F2", "M3", "F3", "M4", "F4", "M5", "F5"]
# no-tool turns for the latency benchmark (the < 1.5 s target is for these)
BENCH_CHAT = [
    ("Hello, how are you today?", "en"),
    ("Tell me a fun fact about the moon.", "en"),
    ("नमस्ते, आप कैसे हैं?", "hi"),
    ("मुझे एक छोटा सा जोक सुनाओ।", "hi"),
]


def write_wav(path: Path, audio: np.ndarray, sr: int = 16000) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snr", type=float, default=30.0, help="add white noise at this SNR in dB (0 = none)")
    ap.add_argument("--keep", action="store_true", help="don't overwrite existing WAVs (e.g. your recordings)")
    args = ap.parse_args()

    items = json.loads((ROOT / "tests/eval/manifest.json").read_text(encoding="utf-8"))
    out_dir = ROOT / "tests/eval/audio"
    bench_dir = ROOT / "tests/audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    bench_dir.mkdir(parents=True, exist_ok=True)
    eng = SupertonicEngine()
    eng.load()
    rng = np.random.default_rng(7)
    for i, it in enumerate(items):
        path = out_dir / f"{it['id']}.wav"
        if args.keep and path.exists():
            continue
        lang = "en" if it["lang"] == "en" else "hi"
        audio = eng.synth(it["tts"], lang, VOICES[i % len(VOICES)], 1.0)
        audio = _resample(audio, eng.sr, 16000)
        audio = np.concatenate([np.zeros(3200, np.float32), audio, np.zeros(3200, np.float32)])
        if args.snr > 0:
            p = float(np.mean(audio ** 2)) or 1e-6
            audio = audio + rng.normal(0, np.sqrt(p / 10 ** (args.snr / 10)), audio.size).astype(np.float32)
        write_wav(path, audio)
        print(f"{path.name}: {audio.size / 16000:.1f}s  {it['tts']}")
    # a small, mixed set for scripts/bench_latency.py (tool turns from the eval set + chit-chat without tools)
    for name in ("en01", "en02", "en05", "hi01", "hi06", "hg01", "hg03", "hg05"):
        src = out_dir / f"{name}.wav"
        if src.exists():
            shutil.copy(src, bench_dir / src.name)
    for i, (text, lang) in enumerate(BENCH_CHAT):
        path = bench_dir / f"chat{i + 1}_{lang}.wav"
        if args.keep and path.exists():
            continue
        audio = _resample(eng.synth(text, lang, VOICES[(i + 3) % len(VOICES)], 1.0), eng.sr, 16000)
        write_wav(path, np.concatenate([np.zeros(3200, np.float32), audio, np.zeros(3200, np.float32)]))
    print(f"\nwrote {len(items)} files to {out_dir} and a bench subset to {bench_dir}")


if __name__ == "__main__":
    main()
