#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch33_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch33-core"
random.seed(33)
OPS = ["pick_attachment", "check_space", "wait_state_decision",
       "wait_attachment_decision", "replace_failed_message",
       "precheck_restore", "state_timeout_message", "swap_constants"]
STATES = ["RUNNING", "STOPPED", "STOPPING", "STARTING", "TERMINATED", None]
ASTATES = ["ATTACHED", "ATTACHING", "DETACHED", None]
IDS = ["vol-old", "vol-new", None, "vol-x"]

def att(i):
    return {"id": f"att-{i}", "instance-id": random.choice(["inst-1", "inst-2"]),
            "boot-volume-id": random.choice(IDS),
            "lifecycle-state": random.choice(ASTATES)}

def gen(op):
    if op == "pick_attachment":
        return {"instance_id": random.choice(["inst-1", "inst-2", "inst-9"]),
                "attachments": [att(i) for i in range(random.randint(0, 4))]}
    if op == "check_space":
        return {"used": random.choice([0, 50, 150, 200, 210, 150.5, None]),
                "needed": random.choice([0, 50, 100, 49.5, None])}
    if op == "wait_state_decision":
        return {"state": random.choice(STATES),
                "targets": random.choice(["RUNNING", ["RUNNING", "STOPPED"],
                                          ["STOPPED"], []]),
                "elapsed": random.choice([0, 10, 600, 601]),
                "timeout": 600}
    if op == "wait_attachment_decision":
        return {"attachment": random.choice([None, att(1),
                        {"boot-volume-id": "vol-1234",
                         "lifecycle-state": "ATTACHED"}]),
                "boot_id": random.choice(["vol-1234", "vol-old", "v1"]),
                "elapsed": random.choice([0, 10, 300, 301]),
                "timeout": 300}
    if op == "replace_failed_message":
        return {"exc": random.choice(["boom", "LimitExceeded", ""]),
                "attached_id": random.choice(IDS),
                "old_id": "vol-old", "new_id": "vol-new",
                "state": random.choice(STATES),
                "was_running": random.choice([True, False]),
                "cleanup_ok": random.choice([True, False])}
    if op == "precheck_restore":
        backup = {"display-name": random.choice(["bk-1", "", None]),
                  "lifecycle-state": random.choice(
                      ["AVAILABLE", "CREATING", None]),
                  "size-in-gbs": random.choice([50, 0, None, 100]),
                  "availability-domain": "AD-1"}
        detail = {"display-name": random.choice(["inst-a", "", None]),
                  "lifecycle-state": random.choice(STATES),
                  "availability-domain": random.choice(["AD-2", None])}
        return {"backup": backup, "backup_id": "bk-id-1", "detail": detail,
                "instance_id": "inst-9999",
                "attachment": random.choice(
                    [None, {"boot-volume-id": "vol-old"}]),
                "used_gb": random.choice([0, 100, 150, 160, 200])}
    if op == "state_timeout_message":
        return {"was_running": random.choice([True, False, None, 1])}
    return {}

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
