#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch72_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch72-core"
random.seed(72)
CACHE = [{"key": ["P1", "ap-singapore-1", "quota"], "expires": 130,
          "payload": {"ok": True, "count": 2}},
         {"key": ["P1", "ap-singapore-1", "list"], "expires": 999,
          "payload": {"ok": True, "backups": []}},
         {"key": "junk", "expires": 1, "payload": None}]
BK = {"backupId": "b1", "displayName": "bk1", "sizeInGBs": 47,
      "type": "FULL", "timeCreated": "2026-12-25T10:00:00Z"}
BK_OLD = {"id": "b-old", "display-name": "old", "size-in-gbs": 50}


def gen(op):
    r = random.choice
    return {
        "cache": r([CACHE, [], None]),
        "profile": r(["P1", "P2", None, ""]),
        "default": r(["P2", None]),
        "region": r(["ap-singapore-1", "us-ashburn-1", None]),
        "refresh": r([True, False, None]),
        "now": r([0, 100, 130, 1000, 5.5, None]),
        "backup": r([BK, BK_OLD, {}, None]),
        "backups": r([[BK, BK_OLD], [], None]),
        "value": r(["2026-12-25T18:30:00Z", "2026-12-25", "", None, 0,
                    1234567890123456, True]),
        "body_shape": r(["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
                         "auto", "", None]),
        "ocpus": r([0, 1, 2, 4, None]),
        "memory": r([0, 6, 12, 24, None]),
        "detected": r([{"shape": "VM.Standard.A1.Flex", "ocpus": 2,
                        "memory": 12},
                       {"shape": "VM.Standard.E2.1.Micro"},
                       ["VM.Standard.A1.Flex", 1, 6], None, {}]),
        "paid": r([True, False, None]),
        "count": r([0, 3, 5, 9, None]),
        "limit": r([5, None]),
        "full": r([True, False, None]),
        "oldest": r([{"id": "b1", "name": "first",
                      "time_created": "2026-12-01T00:00:00Z"}, None, {}]),
        "body": r([{"paid": True}, {"ids": ["b1", "b2"]},
                   {"volume": "v1", "type": "FULL"},
                   {"volume": "v1", "type": "INCREMENTAL"},
                   {"confirm": True}, {"confirm": True, "display": "x",
                                       "assign": False},
                   {}, None]),
        "ids": r([["b1", "b2"], [], None]),
        "results": r([{"b2": {"ok": False, "error": "x",
                              "sanitized": "san"}}, {}, None]),
        "sanitized": r(["san msg", None]),
        "validated_type": r(["FULL", "INCREMENTAL", None]),
        "id": r(["b1", None]),
        "confirm": r([True, False, None]),
        "shape_tuple": r([["VM.Standard.A1.Flex", 1, 6],
                          ["VM.Standard.E2.1.Micro", 1, 1], None]),
        "cap_error": r(["cap full", None, ""]),
        "can_ok": r([True, False, None]),
        "can_reason": r(["no quota", None]),
        "defaults": r([{"ad": "ad2", "subnet": "sn1",
                        "keys": "/home/u/k.pub"},
                       {"ad": "xxxx:AP-SINGAPORE-1-AD-1", "subnet": "sn1"},
                       {"ad": "ad2",
                        "subnet": "ocid1.subnet.oc1..xxxxxxxx"},
                       {}, None]),
        "result": r([{"instance": "i1", "boot_volume": "bv1"}, {}, None]),
        "error_stage": r([None, "value", "oci", "resolve_value",
                          "resolve_oci", "validate_value", "get_value"]),
        "error_text": r([None, "", "boom"]),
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
