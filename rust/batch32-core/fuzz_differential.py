#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch32_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch32-core"
random.seed(32)
OPS = ["simplify_boot_volume", "simplify_volumes", "simplify_attachments",
       "orphan_volumes", "total_gb", "validate_resize", "validate_vpus"]
STATES = ["AVAILABLE", "ATTACHED", "ATTACHING", "DETACHED", "TERMINATED",
          "TERMINATING", "PROVISIONING", "available", None]

def vol(i):
    v = {"id": f"vol-{i}", "display-name": f"disk-{i}",
         "size-in-gbs": random.choice([50, 100, 0, None, 25]),
         "lifecycle-state": random.choice(STATES),
         "availability-domain": "AD-1", "time-created": "2026-01-01"}
    if random.random() < 0.4:
        v["instance-id"] = random.choice(["inst-1", "", None])
    if random.random() < 0.4:
        v["vpus-per-gb"] = random.choice([10, 0, None])
    return v

def gen(op):
    vols = [vol(i) for i in range(random.randint(0, 4))]
    atts = [{"id": f"att-{i}", "boot-volume-id": f"vol-{i}",
             "instance-id": "inst-1",
             "lifecycle-state": random.choice(STATES)} for i in range(3)]
    if op == "simplify_boot_volume":
        return {"item": random.choice([vol(1), {}, None])}
    if op == "simplify_volumes":
        return {"items": random.choice([vols, [], None])}
    if op == "simplify_attachments":
        return {"items": atts,
                "include_id": random.choice([True, False, 1, None])}
    if op == "orphan_volumes":
        return {"volumes": vols, "attachments": atts}
    if op == "total_gb":
        return {"volumes": vols}
    vals = [50, 0, -1, "50", "1_0", "_5", 10.9, True, None, "x", 20, 30, 15]
    if op == "validate_resize":
        return {"size": random.choice(vals)}
    return {"value": random.choice(vals)}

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
