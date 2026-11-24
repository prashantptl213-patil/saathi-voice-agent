"""Evaluate FunctionGemma on held-out voice commands (made by scripts/finetune/generate_dataset.py).

Reports per-action tool accuracy, argument accuracy, invalid-output rate, how often it took a real action when
it should have escalated, how many wrong calls would still pass the schema + "did they say it" checks, and
latency p50/p90. Run it on the base model and on your fine-tuned model to compare:

    python scripts/eval/eval_actions.py --data data/finetune/test.jsonl                       # base model (ONNX)
    python scripts/eval/eval_actions.py --backend transformers --model path/to/your-checkpoint
    python scripts/eval/eval_actions.py --limit 100 --json data/finetune/report-base.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def norm(v):
    if isinstance(v, str):
        return v.strip().strip(".!?").lower()
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return v


def same_args(name: str, got: dict, want: dict) -> bool:
    from backend.tools.app_control import resolve_site

    if name == "open_url":
        g, w = resolve_site(str(got.get("url", ""))), resolve_site(str(want.get("url", "")))
        return bool(g and w and g[1] == w[1])
    if name == "escalate_to_cloud_model":
        return True   # the query is passed through as-is; only the decision matters
    return {k: norm(v) for k, v in got.items() if v not in (None, "")} == {k: norm(v) for k, v in want.items()}


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))] if xs else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data/finetune/test.jsonl")
    ap.add_argument("--backend", choices=["onnx", "transformers", "vllm", "ollama"], default=None)
    ap.add_argument("--model", help="transformers: Hugging Face id or local folder (your fine-tuned checkpoint)")
    ap.add_argument("--onnx-model", help="onnx: Hugging Face id or local folder of an ONNX export")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--json", help="also write the full report here")
    a = ap.parse_args()

    os.environ["ENABLE_FUNCTION_ACTIONS"] = "1"
    os.environ["DESKTOP_ACTIONS"] = "1"           # offer every action, as in the training data
    if a.backend:
        os.environ["ACTIONS_BACKEND"] = a.backend
    if a.model:
        os.environ["ACTIONS_MODEL"] = a.model
    if a.onnx_model:
        os.environ["ACTIONS_ONNX_MODEL"] = a.onnx_model

    from backend.actions import registry as reg
    from backend.actions.engine import engine
    from backend.actions.parser import parse
    from backend.actions.validator import check_meaning, cue_matches, validate_schema

    rows = [json.loads(line) for line in open(a.data, encoding="utf-8")]
    rows = [r for r in rows if r["meta"]["kind"] != "multi_turn"]   # yes/no follow-ups are handled by word rules
    if a.limit:
        rows = rows[:a.limit]
    engine.load()
    print(f"model: {engine.client.name} | {len(rows)} examples from {a.data}\n")

    per = defaultdict(lambda: {"n": 0, "tool": 0, "args": 0})
    invalid = false_action = wrong_but_valid = 0
    lat, details = [], []
    for i, r in enumerate(rows, 1):
        m = r["meta"]
        want_name, want_args, text = m["action"], m["args"], m["text"]
        raw, ms = engine.generate_text(text)
        lat.append(ms)
        res = parse(raw)
        got = res.calls[0] if res.ok and res.calls else None
        name = got.name if got else None
        args = got.args if got else {}
        action = reg.get(name) if name else None
        bad = (not res.ok) or (got is not None and action is None) or (len(res.calls) > 1)
        if action and m["kind"] != "missing" and validate_schema(action, args)[0] is None:
            bad = True
        invalid += bad
        escalated = name in (None, "escalate_to_cloud_model")
        if m["kind"] == "negative" and not escalated:
            false_action += 1
        ok_tool = name == want_name or (want_name == "escalate_to_cloud_model" and escalated)
        ok_args = ok_tool and (escalated or same_args(name, args, want_args))
        if action and not ok_args and not escalated and m["kind"] != "missing":
            clean, _ = validate_schema(action, args)
            if clean is not None and cue_matches(action, text) and action.executor != "server":
                if asyncio.run(check_meaning(action, clean, text))[0]:
                    wrong_but_valid += 1   # the checks would NOT have caught this one
        p = per[want_name]
        p["n"] += 1
        p["tool"] += ok_tool
        p["args"] += ok_args
        details.append({"text": text, "want": [want_name, want_args], "got": [name, args], "ok_tool": ok_tool,
                        "ok_args": ok_args, "ms": ms, "raw": raw[:200]})
        if i % 25 == 0:
            print(f"  {i}/{len(rows)}")

    n = len(rows)
    tool_acc = sum(p["tool"] for p in per.values()) / n
    arg_acc = sum(p["args"] for p in per.values()) / n
    negatives = sum(1 for r in rows if r["meta"]["kind"] == "negative")
    print(f"\n{'action':28} {'n':>4} {'tool':>7} {'args':>7}")
    for name in sorted(per):
        p = per[name]
        print(f"{name:28} {p['n']:4d} {p['tool'] / p['n']:7.0%} {p['args'] / p['n']:7.0%}")
    summary = {
        "examples": n, "tool_accuracy": round(tool_acc, 3), "argument_accuracy": round(arg_acc, 3),
        "invalid_output_rate": round(invalid / n, 3),
        "false_action_rate": round(false_action / negatives, 3) if negatives else None,
        "wrong_calls_passing_checks": wrong_but_valid,
        "latency_ms_p50": pct(lat, 50), "latency_ms_p90": pct(lat, 90), "model": engine.client.name,
    }
    print("\n" + "\n".join(f"{k:28} {v}" for k, v in summary.items()))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"summary": summary, "per_action": per, "details": details},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nfull report: {a.json}")


if __name__ == "__main__":
    main()
