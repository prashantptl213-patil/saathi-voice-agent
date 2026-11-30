"""Compare STT engines on tests/eval (10 English, 10 Hindi, 10 Hinglish): WER/CER per language.

    python scripts/eval/eval_stt.py                                  # hinglish, hinglish-ct2, parakeet, hybrid
    python scripts/eval/eval_stt.py --engines hybrid,parakeet -v     # print every hypothesis
    python scripts/eval/eval_stt.py --mode hi                        # force the language mode

Scoring: lower-cased, punctuation stripped, spelled numbers before units normalized, and common
romanization variants folded (aa->a, ee->i, w->v, ...), because Hinglish has no fixed spelling.
Devanagari output is scored against the Devanagari reference.
"""
import argparse
import json
import statistics
import sys
import time
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evalkit import pick_reference, wer_cer  # noqa: E402

from backend.voice.stt import STT  # noqa: E402

LANGS = ("en", "hi", "hinglish")


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2" if width == 2 else np.int32)
    audio = data.astype(np.float32) / (32768.0 if width == 2 else 2 ** 31)
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        audio = np.interp(np.arange(0, audio.size, sr / 16000), np.arange(audio.size), audio).astype(np.float32)
    return audio


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="hinglish,hinglish-ct2,parakeet,hybrid")
    ap.add_argument("--mode", default="auto", choices=["auto", "en", "hi"])
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--json", help="also write results to this file")
    args = ap.parse_args()

    items = json.loads((ROOT / "tests/eval/manifest.json").read_text(encoding="utf-8"))
    audio_dir = ROOT / "tests/eval/audio"
    items = [it for it in items if (audio_dir / f"{it['id']}.wav").exists()]
    if not items:
        sys.exit("No WAVs in tests/eval/audio - run: python scripts/eval/make_eval_audio.py")
    audios = {it["id"]: read_wav(audio_dir / f"{it['id']}.wav") for it in items}

    rows = []
    for name in [e.strip() for e in args.engines.split(",") if e.strip()]:
        router = STT(name)
        try:
            t0 = time.time()
            router.load(name)
            load_s = time.time() - t0
        except Exception as e:  # noqa: BLE001
            print(f"[{name}] failed to load: {e}")
            continue
        if not router.is_loaded(name):
            print(f"[{name}] not available ({router.errors()}) - skipped")
            continue
        acc = defaultdict(lambda: [0, 0, 0, 0])
        times, routed = [], defaultdict(int)
        router.transcribe(audios[items[0]["id"]], args.mode)  # extra warm-up
        for it in items:
            res = router.transcribe(audios[it["id"]], args.mode)
            hyp = res.raw
            ref = pick_reference(it, hyp)
            we, wn, ce, cn = wer_cer(ref, hyp)
            a = acc[it["lang"]]
            a[0] += we; a[1] += wn; a[2] += ce; a[3] += cn  # noqa: E702
            times.append(res.ms)
            routed[res.engine or "-"] += 1
            if args.verbose:
                print(f"  [{name}] {it['id']} {res.engine:<13} {res.ms:>5}ms  WER {we / wn:5.0%}  "
                      f"hyp={hyp!r}  ref={ref!r}" + (f"  REJECTED({res.rejected})" if res.rejected else ""))
        row = {"engine": name, "load_s": round(load_s, 1), "p50_ms": int(statistics.median(times)),
               "routed": dict(routed)}
        for lang in LANGS:
            we, wn, ce, cn = acc[lang]
            row[f"{lang}_wer"] = we / wn if wn else None
            row[f"{lang}_cer"] = ce / cn if cn else None
        rows.append(row)
        del router

    def pct(v):
        return "  -  " if v is None else f"{v:6.1%}"

    print("\n| Engine | EN WER | EN CER | HI WER | HI CER | Hinglish WER | Hinglish CER | p50 latency | routed to |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['engine']} | {pct(r['en_wer'])} | {pct(r['en_cer'])} | {pct(r['hi_wer'])} | {pct(r['hi_cer'])} | "
              f"{pct(r['hinglish_wer'])} | {pct(r['hinglish_cer'])} | {r['p50_ms']} ms | "
              f"{', '.join(f'{k}:{v}' for k, v in r['routed'].items())} |")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
