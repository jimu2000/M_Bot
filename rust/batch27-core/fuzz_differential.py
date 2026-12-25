#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch27_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch27-core"
random.seed(27)
STATES = ["AVAILABLE", "CREATING", "TERMINATED", "TERMINATING", "FAULTY",
          "available", "", None, "RESTORING"]
def bk(i):
    return {"id": f"ocid1.bootvolumebackup.oc1..fake{i:04d}",
            "display-name": random.choice([f"bk{i}", None]),
            "lifecycle-state": random.choice(STATES),
            "time-created": random.choice(
                [None, "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", ""]),
            "size-in-gbs": random.choice([47, 50, None]),
            "type": random.choice(["FULL", "INCREMENTAL", None])}
def gen(op):
    if op == "extract_data":
        return {"result": random.choice(
            [{"data": [1]}, {"data": None}, {"x": 1}, None, [1], "s"])}
    if op == "simplify_backup":
        return {"item": random.choice([bk(1), {}, None, "x"])}
    if op == "is_counted_backup":
        return {"backup": bk(1)}
    if op == "default_backup_name":
        return {"base": random.choice(["vol", "", None, "  v  "]),
                "stamp": "20260101-1200"}
    if op in ("list_backups", "backup_quota"):
        items = [bk(i) for i in range(random.randint(0, 7))]
        inp = {"items": items}
        if op == "list_backups":
            inp["include_terminated"] = random.choice([True, False])
        return inp
    if op == "validate_backup_type":
        return {"type": random.choice(
            ["FULL", "full", "INCREMENTAL", "x", "", None, 0])}
    if op == "wait_decision":
        return {"state": random.choice(STATES),
                "backup_id": "ocid1.bootvolumebackup.oc1..fake1234",
                "timeout": random.choice([60, 600]),
                "deadline_reached": random.choice([True, False])}
    return {"error_text": random.choice(
                ["LimitExceeded", "Other", "", None, "xLimitExceededY"]),
            "attempt": random.randint(0, 6),
            "max_attempts": random.choice([None, 1, 2, 5])}
OPS = ["extract_data", "simplify_backup", "is_counted_backup",
       "default_backup_name", "list_backups", "backup_quota",
       "validate_backup_type", "wait_decision", "retry_decision"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
