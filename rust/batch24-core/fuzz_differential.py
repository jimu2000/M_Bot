#!/usr/bin/env python3
"""Randomized differential: Python spec vs Rust binary."""
import json, pathlib, random, subprocess, sys
from batch24_pure_spec import dispatch, ACTION_LABELS
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch24-core"
random.seed(20261225)
ROLES = ["super_admin","iam_admin","readonly","bot_api","nope",None,"",1]
ACTIONS = list(ACTION_LABELS) + ["nope", None, ""]
TARGETS = [None, "", "ocid1.user.oc1..fakeadmin1",
           " ocid1.user.oc1..fakeadmin1 ", "ocid1.user.oc1..other"]
GROUPS = [None, "", "Administrators", " Administrators ", "Operators"]
def gen(op):
    if op == "action_label":
        return {"action": random.choice(ACTIONS)}
    if op == "role_allowed":
        return {"role": random.choice(ROLES), "action": random.choice(ACTIONS)}
    if op == "authorize":
        return {"role": random.choice(ROLES), "action": random.choice(ACTIONS),
                "target": random.choice(TARGETS),
                "protected": random.choice([[], ["ocid1.user.oc1..fakeadmin1"], None]),
                "group_name": random.choice(GROUPS),
                "is_admin_group": random.choice([True, False, None])}
    return {"role": random.choice(ROLES)}
OPS = ["action_label","role_allowed","authorize","billing_allowed"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version":1,"op":op,"input":inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try: resp = json.loads(p.stdout)
        except Exception: resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1; print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
