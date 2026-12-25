#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch34_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch34-core"
random.seed(34)
OPS = ["slim_instances", "state_of", "validate_rename", "validate_resize",
       "batch_summary", "find_by_name", "launch_args", "action_args"]
STATES = ["RUNNING", "STOPPED", "STOPPING", "TERMINATED", None]
NAMES = ["inst-a", "inst-b", "", None, " 实例 ", "x" * 256]

def inst(i):
    return {"id": f"inst-{i}", "display-name": random.choice(NAMES),
            "shape": random.choice(["VM.Standard.A1.Flex",
                                    "VM.Standard.E2.1.Micro", None]),
            "lifecycle-state": random.choice(STATES),
            "time-created": "2026-01-01T00:00:00Z",
            "shape-config": random.choice([{"ocpus": 2}, None])}

def gen(op):
    if op == "slim_instances":
        return {"items": [inst(i) for i in range(random.randint(0, 3))],
                "include_shape": random.choice([True, False, None, 1])}
    if op == "state_of":
        return {"result": random.choice([
            None, {}, {"lifecycle-state": random.choice(STATES)},
            {"data": {"lifecycle-state": random.choice(STATES)}},
            {"data": None}])}
    if op == "validate_rename":
        return {"name": random.choice(NAMES + ["  ok-name ", 123, 0, True])}
    if op == "validate_resize":
        vals = [0, 1, 2, 4, 6, 12, 24, -1, True, False, 2.0, "2", None]
        return {"ocpus": random.choice(vals),
                "memory": random.choice(vals)}
    if op == "batch_summary":
        return {"results": [{"id": f"inst-{i}",
                             "error": random.choice([None, "", "boom"])}
                            for i in range(random.randint(0, 4))]}
    if op == "find_by_name":
        return {"items": [inst(i) for i in range(random.randint(0, 3))],
                "name": random.choice(NAMES)}
    if op == "launch_args":
        return {"ad": "AD-1", "compartment": "comp-1",
                "shape": "VM.Standard.A1.Flex", "image": "img-1",
                "subnet": "sub-1", "name": random.choice(NAMES),
                "keys_file": "/tmp/k.pub",
                "assign_public": random.choice([True, False, None, 1]),
                "no_retry": random.choice([True, False, None])}
    return {"instance_id": random.choice(["inst-1", None]),
            "action": random.choice(["start", "stop", "restart",
                                     "terminate", "pause", None]),
            "preserve": random.choice([True, False, None])}

fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        want = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        total += 1
        try:
            got = json.loads(p.stdout).get("result")
        except Exception:
            got = None
        if p.returncode != 0 or got != want:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "want", want)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
