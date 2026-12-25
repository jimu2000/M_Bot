#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch69_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch69-core"
random.seed(69)
ORPH = {"id": "ocid1.bootvolume.oc1..aaaaaaa", "display-name": "d", "size-in-gbs": 50,
        "lifecycle-state": "AVAILABLE", "availability-domain": "AD-1"}
BODY = {"confirm": True, "allow": True, "instance_id": "i1", "backup_id": "b1",
        "display_name": "n", "assign_public_ip": False}
DEF = {"ad": "AD-1", "subnet": "ocid1.subnet.oc1..aaaaaaa", "keys": "/k.pub",
       "shape": "S", "ocpus": 2, "memory": 12}

def gen(op):
    r = random.choice
    return {
        "orphan": r([ORPH, {}, None, {"id": "v"}]),
        "query": r([{"instance_id": "i", "action": a} for a in
                    ["start", "restore", "bogus", None]] + [{}, None]),
        "body": r([BODY, {}, None, {"confirm": False}, {"confirm": True, "allow": "y"}]),
        "profile": r(["P", "", None]), "default_profile": r(["D", None]),
        "result": r([{"x": 1}, {}, None, {"ok": False}]),
        "plan": r([{"steps": []}, None]), "guide": r([{"g": 1}, None]),
        "instance_id": r(["i1", "", None]), "volume_id": r(["v1", None]),
        "connection_id": r(["c1", None]), "connections": r([[{"id": "c"}], None]),
        "connection": r([{"id": "c"}, None]),
        "backup": r([{"display-name": "bk"}, {}, None]),
        "shape_tuple": r([["S", 1, 6], [], None, [None, None, None]]),
        "defaults": r([DEF, {}, None, {"ad": "xxxx:AP-SINGAPORE-1-AD-1"}]),
        "found": r([[ORPH], [], None]), "total_gb": r([50, 0, None]),
        "region": r(["ap-singapore-1", None]), "tftp": r([{"enabled": True}, None]),
        "raw": r(["", "{}", '"{}"', None, 1]),
        "parsed": r([{}, "{}", "  ", [1], None, {"a": 1}]),
        "second": r([{}, [1], None]),
        "validation_error": r([None, "bad"]),
        "error_stage": r([None, "x_value", "x_oci", "x_other", ""]),
        "error_text": r(["boom", "", None]),
    }

fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
