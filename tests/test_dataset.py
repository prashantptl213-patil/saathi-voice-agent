"""The fine-tuning data must agree with the action registry (names, schemas, prompt format)."""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from backend.actions import registry as reg
from backend.actions.engine import DEV_PROMPT
from backend.actions.validator import validate_schema

ROOT = Path(__file__).resolve().parent.parent


def test_generated_rows_match_the_registry(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "finetune" / "generate_dataset.py"), "--out", str(tmp_path),
                    "--per-action", "30"], check=True, capture_output=True)
    rows = [json.loads(line) for f in ("train.jsonl", "test.jsonl")
            for line in (tmp_path / f).read_text(encoding="utf-8").splitlines()]
    kinds = Counter(r["meta"]["kind"] for r in rows)
    assert kinds["negative"] >= 50 and kinds["missing"] >= 10 and kinds["multi_turn"] >= 10
    per_action = Counter(r["meta"]["action"] for r in rows if r["meta"]["kind"] == "single")
    assert set(per_action) == set(reg.ACTIONS) - {"escalate_to_cloud_model"}
    assert min(per_action.values()) >= 30
    names = {d["function"]["name"] for d in rows[0]["tools"]}
    assert names == set(reg.ACTIONS)
    for r in rows:
        m, msgs = r["meta"], r["messages"]
        assert msgs[0] == {"role": "developer", "content": DEV_PROMPT}
        assert msgs[1]["role"] == "user" and msgs[1]["content"].startswith(m["text"] + "\n(Now: ")
        fn = msgs[2]["tool_calls"][0]["function"]
        assert fn["name"] == m["action"] and fn["arguments"] == m["args"]
        clean, why = validate_schema(reg.ACTIONS[m["action"]], m["args"])
        if m["kind"] == "missing" and m["action"] == "add_reminder":
            assert clean is not None and not {"remind_at", "minutes_from_now"} & set(clean)  # meaning check: missing_time
        elif m["kind"] == "missing":
            assert why.startswith("missing:"), (m, why)       # the validator will ask for the rest
        else:
            assert clean is not None, (m, why)
    # the test split has every action too
    test_actions = {json.loads(line)["meta"]["action"] for line in (tmp_path / "test.jsonl").read_text("utf-8").splitlines()}
    assert set(reg.ACTIONS) <= test_actions
