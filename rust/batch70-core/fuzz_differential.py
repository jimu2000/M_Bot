#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch70_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch70-core"
random.seed(70)
I1 = "ocid1.instance.oc1..aaaaaaa"
I2 = "ocid1.instance.oc1..bbbbbbb"
GUARD = {"enabled": True, "threshold_gb": 200, "action": "block", "notify": False,
         "instance_ids": [I1], "profile": "P1"}
STORED = [{"id": "r1", "kind": "auto_stop", "enabled": True, "name": "s",
           "instance_id": I1, "threshold_gb": 500},
          {"id": "r2", "kind": "custom", "enabled": False, "name": "w",
           "instance_id": I2, "threshold_gb": 50}]
BODY = {"enabled": True, "threshold_gb": 100, "action": "limit", "notify": True,
        "instance_ids": [I1], "profile": "P1", "kind": "custom", "name": "n",
        "instance_id": I1, "ack": True}

def gen(op):
    r = random.choice
    return {
        "raw": r([None, [], [{"threshold_gb": 10, "name": "a"}],
                  [{"threshold_gb": "nan"}], [{"threshold_gb": 1.5}],
                  [{"name": "x" * 70, "threshold_gb": 2, "action": "bogus"}],
                  [{"threshold": 3}], ["junk"]]),
        "profile": r(["P1", "P2", "", None, "DEFAULT", "PX"]),
        "profiles": r([["P1", "P2"], [], None]),
        "default_profile": r(["P1", None]),
        "error": r([None, "boom"]),
        "error_text": r([None, "", "boom"]),
        "threshold_gb": r([200, 1.5, None]),
        "action": r(["notify", "block", None]),
        "notify": r([True, False, None]),
        "username": r(["op", None]),
        "instance_ids": r([[I1], [], None, ["nope"]]),
        "instances": r([[{"id": I1, "name": "web"}, {"id": I2}], [], None]),
        "hosts": r([{I1: "h", I2: "h"}, {}, None]),
        "results_input": r([{I1: {"code": 0, "out": "APPLIED"},
                             I2: {"code": 1, "err": "bad"}},
                            {I1: {"error": "ssh"}}, {}, None]),
        "guard": r([GUARD, {}, None, {"enabled": False}]),
        "keepalive": r([{I1: True}, {I1: {"enabled": False}, I2: True}, {}, None]),
        "stored": r([STORED, [], None, {"rules": STORED}]),
        "labels": r([None, {"kind": {"traffic_guard": "TG"},
                            "action": {"block": "B"}}]),
        "load_error": r([None, "db"]),
        "normalized_ids": r([None, [], [I2]]),
        "id": r(["traffic_guard", "keepalive:" + I1, "keepalive:" + I2,
                 "r1", "r2", I1, None]),
        "enabled": r([True, False, 1, None]),
        "rule": r([STORED[0], STORED[1], {}, None]),
        "warning": r([None, "careful"]),
        "fmt_threshold": r([None, "500GB"]),
        "body": r([BODY, {}, None, {"enabled": False},
                   {"action": "bogus"}, {"threshold_gb": 0},
                   {"threshold_gb": "inf"}, {"enabled": True, "ack": True}]),
        "saved": r([None, {"enabled": True, "threshold_gb": 9}]),
        "saved_guard": r([None, {"enabled": False, "threshold_gb": 7}]),
        "saved_keepalive": r([None, True, False]),
        "results": r([[{"ok": True}, {"ok": False}], [], None]),
        "guards": r([{"P1": GUARD}, {}, None]),
        "results_by_profile": r([{"P1": [{"ok": True}]}, {}, None]),
        "deleted": r([True, False, None]),
        "state": r([{}, None]),
    }

fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, p.returncode, p.stdout.strip()[:400],
                  "expected", json.dumps(expected, ensure_ascii=False)[:400],
                  "input", payload[:400])
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
