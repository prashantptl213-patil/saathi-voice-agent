"""Latency benchmark: run a mixed set of tests/eval/audio clips through STT -> Gemini -> chunker -> TTS, the same way
the server does (LLM streaming and TTS overlap), and print p50/p90 per stage.

    python scripts/eval/bench_latency.py                     # a mixed set of 12 clips, 2 runs each
    python scripts/eval/bench_latency.py --runs 5
    python scripts/eval/bench_latency.py --glob "chat*.wav"   # only the no-tool chit-chat turns
    python scripts/eval/bench_latency.py --no-llm            # STT + TTS only (no Gemini quota used)
    python scripts/eval/bench_latency.py --stt-engine hinglish --tts-engine kokoro   # the old stack

Stages are milliseconds since the audio was received (what the server logs per turn):
  stt_done, llm_first_token, first_sentence_ready, first_tts_done (~ first audio sent), turn_done.
Add your VAD silence timeout (default 500 ms) to first_tts_done for "stop speaking -> first audio".
Tools run for real against a throw-away database, so your notes/reminders are not touched.
"""
import argparse
import asyncio
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "bench.db")  # before importing app


# tool turns from the eval set + chit-chat without tools
BENCH_SET = ["en01", "en02", "en05", "hi01", "hi06", "hg01", "hg03", "hg05",
             "chat1_en", "chat2_en", "chat3_hi", "chat4_hi"]

def pct(vals: list[float], q: float) -> float:
    vals = sorted(vals)
    if not vals:
        return float("nan")
    k = (len(vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


async def one_turn(audio, args, stt, tts, agent, Conversation, SentenceChunker):
    from backend.core.text import detect_lang

    t0 = time.perf_counter()
    ms = lambda: int((time.perf_counter() - t0) * 1000)  # noqa: E731
    marks: dict[str, int] = {}
    res = await asyncio.to_thread(stt.transcribe, audio, "auto", None, False)
    marks["stt_done"] = ms()
    text = res.text or "hello"
    lang = res.lang if res.text else detect_lang(text)
    chunker = SentenceChunker(first_min_words=args.first_min_words, first_max_words=args.first_max_words)
    q: asyncio.Queue = asyncio.Queue()
    tool_used = []

    async def speaker():
        first = True
        while (s := await q.get()) is not None:
            await asyncio.to_thread(tts.synth, s, None, None, None, None, first)
            first = False
            marks.setdefault("first_tts_done", ms())

    sp = asyncio.create_task(speaker())
    if args.no_llm:
        reply = ("ठीक है, मैं अभी देखती हूँ। बेंगलुरु में आज मौसम साफ़ रहेगा।" if lang == "hi"
                 else "Sure, here's what I found. It will be clear and sunny in Bangalore today.")
        for tok in reply.split(" "):
            marks.setdefault("llm_first_token", ms())
            for s in chunker.push(tok + " "):
                marks.setdefault("first_sentence_ready", ms())
                await q.put(s)
    else:
        async for ev in agent.respond(Conversation(), text, lang=lang):
            if ev["type"] == "text":
                marks.setdefault("llm_first_token", ms())
                for s in chunker.push(ev["text"]):
                    marks.setdefault("first_sentence_ready", ms())
                    await q.put(s)
            elif ev["type"] == "tool":
                tool_used.append(ev["name"])
    for s in chunker.flush():
        marks.setdefault("first_sentence_ready", ms())
        await q.put(s)
    await q.put(None)
    await sp
    marks["turn_done"] = ms()
    return marks, res, tool_used


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--stt-engine")
    ap.add_argument("--tts-engine")
    ap.add_argument("--first-min-words", type=int, default=4)
    ap.add_argument("--first-max-words", type=int, default=8)
    ap.add_argument("--delay", type=float, default=0.0, help="seconds between LLM turns (free-tier RPM)")
    ap.add_argument("--label", default="")
    ap.add_argument("--glob", default="", help="which files in tests/eval/audio, e.g. 'chat*.wav' for no-tool turns")
    args = ap.parse_args()
    if args.stt_engine:
        os.environ["STT_ENGINE"] = args.stt_engine
    if args.tts_engine:
        os.environ["TTS_ENGINE"] = args.tts_engine
    os.environ["FILLER_AUDIO"] = "0"

    from eval_stt import read_wav

    from backend.agent.llm import Conversation, agent
    from backend.core.text import SentenceChunker
    from backend.voice.stt import STT
    from backend.voice.tts import TTS

    audio = ROOT / "tests/eval/audio"
    wavs = sorted(audio.glob(args.glob)) if args.glob else [audio / f"{n}.wav" for n in BENCH_SET]
    wavs = [w for w in wavs if w.exists()]
    if not wavs:
        sys.exit("No WAVs in tests/eval/audio - run: python scripts/eval/make_eval_audio.py")
    stt, tts = STT(args.stt_engine), TTS()
    t = time.time()
    stt.load()
    tts.load()
    print(f"models loaded in {time.time() - t:.1f}s  (STT {stt.engine}, TTS {tts.engine})")
    audios = [(w.name, read_wav(w)) for w in wavs]
    await asyncio.to_thread(stt.transcribe, audios[0][1])  # warm-up

    stages = ("stt_done", "llm_first_token", "first_sentence_ready", "first_tts_done", "turn_done")
    rows = {"all": {s: [] for s in stages}, "no_tool": {s: [] for s in stages}}
    for r in range(args.runs):
        for name, audio in audios:
            try:
                marks, res, tools = await one_turn(audio, args, stt, tts, agent, Conversation, SentenceChunker)
            except Exception as e:  # noqa: BLE001
                print(f"  {name}: FAILED {type(e).__name__}: {str(e)[:160]}")
                continue
            for key in ("all",) + (("no_tool",) if not tools else ()):
                for s in stages:
                    if s in marks:
                        rows[key][s].append(marks[s])
            print(f"  run {r + 1} {name:10s} [{res.engine:12s}] tools={','.join(tools) or '-':22s} "
                  + "  ".join(f"{s}={marks.get(s, '-')}" for s in stages))
            if args.delay and not args.no_llm:
                await asyncio.sleep(args.delay)

    title = args.label or f"STT {stt.engine} + TTS {tts.engine}" + (" (no LLM)" if args.no_llm else "")
    print(f"\n### {title}\n")
    print("| Stage (ms since audio received) | p50 all | p90 all | p50 no-tool | p90 no-tool |")
    print("|---|---|---|---|---|")
    for s in stages:
        a, n = rows["all"][s], rows["no_tool"][s]
        f = lambda v: "-" if not v else f"{v:.0f}"  # noqa: E731
        print(f"| {s} | {f(pct(a, .5) if a else None)} | {f(pct(a, .9) if a else None)} | "
              f"{f(pct(n, .5) if n else None)} | {f(pct(n, .9) if n else None)} |")
    if rows["all"]["stt_done"]:
        print(f"\nturns: {len(rows['all']['stt_done'])} (no-tool: {len(rows['no_tool']['stt_done'])}); "
              f"median STT {statistics.median(rows['all']['stt_done']):.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())
