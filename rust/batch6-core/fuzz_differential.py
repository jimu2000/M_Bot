#!/usr/bin/env python3
"""Random differential fuzz vs Python spec."""
import json, pathlib, random, subprocess, sys
from batch6_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch6-core"
random.seed(20261225)
SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "E2.1.Micro", None, "", "BM.Standard.X.Y", "custom"]
STATES = ["RUNNING", "STOPPED", "TERMINATED", "AVAILABLE", "TERMINATING", "running", "", None, "PROVISIONING"]
def rnd_input(op):
    if op == "fmt_shape_spec":
        return {"shape": random.choice(SHAPES), "ocpus": random.choice([1, 2, 4, 1.5, "4"]),
                "memory": random.choice([1, 6, 24, 6.5])}
    if op in ("instance_group_title", "volume_group_title"):
        return {"state": random.choice(STATES)}
    if op in ("sort_instances_by_group", "sort_volumes_by_group"):
        key = "instances" if "instances" in op else "volumes"
        return {key: [{"id": str(i), "lifecycle-state": random.choice(STATES)}
                      for i in range(random.randint(0, 6))]}
    if op == "fmt_duration":
        return {"seconds": random.randint(-100000, 200000)}
    if op == "normalize_task_filter":
        return {"value": random.choice(["running", "failed", "success", "all", "x", None])}
    return {"tasks": [{"id": i, "status": random.choice(["pending", "running", "failed", "done", "x"])}
                      for i in range(random.randint(0, 6))],
            "filter": random.choice(["running", "failed", "success", "all", "x", None])}
OPS = ["fmt_shape_spec", "instance_group_title", "sort_instances_by_group",
       "volume_group_title", "sort_volumes_by_group", "fmt_duration",
       "normalize_task_filter", "filter_tasks"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = rnd_input(op)
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} matched")
sys.exit(1 if fails else 0)
