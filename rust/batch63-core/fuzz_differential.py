#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch63_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch63-core"
random.seed(63)
B = [True, False, None]
I = ["ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01", None, ""]
STAGE = [None, "resolve_value", "resolve_oci", "total_value",
         "total_oci", "start_value", "start_oci", "other"]


def ent(r, state):
    return {"display-name": r(["name", "", None]),
            "lifecycle-state": r(state), "size-in-gbs": r([47, 100, 40,
                                                           None, 47.0])}


def gen(op):
    r = random.choice
    ids = {"new_volume_id": r(["vol-new", "", None, " vol-new "]),
           "old_volume_id": r(["vol-old", "", None]),
           "backup_id": r(["bk-1", "", None]),
           "helper_instance_id": r(["helper-1", "", None])}
    resolved = r([{"instance_name": "inst", "state": "STOPPED",
                   "backup_name": "bk", "backup_state": "AVAILABLE",
                   "backup_size_gb": 100, "old_size_gb": 100,
                   "new_size_gb": 47, "helper_name": "helper"},
                  [False, "前置失败"], {}, None])
    if op == "parse_target":
        return {"value": r([47, "47", " 47 ", 0, -1, "x", None, True,
                            47.0, "4_7", "+47"])}
    if op == "safe_public_ip":
        return {"ip": r(["192.0.2.10", None, ""]), "error": r(B + ["oci"])}
    if op == "resolve_inputs":
        return {"instance_id": r(I), "helper_id": r(I),
                "backup_id": r(["bk-1", None]),
                "detail": ent(r, ["STOPPED", "RUNNING", "provisioning",
                                  None]),
                "backup": ent(r, ["AVAILABLE", "CREATING", None]),
                "old": ent(r, [None]), "new": ent(r, [None]),
                "helper": ent(r, ["RUNNING", "STOPPED", None]),
                "target": r([47, 50, None]),
                "require_stopped": r(B)}
    if op == "plan_route":
        return {"instance_id": r(I),
                "query": {**ids,
                          "target_size_gb": r([47, "47", 0, None, "x"]),
                          "delete_old": r(B), "delete_backup": r(B)},
                "total_now": r([141, 141.5, None, 0]),
                "resolved": resolved, "error_stage": r(STAGE),
                "error_text": r(["合成错误", None])}
    if op == "shrink_route":
        return {"instance_id": r(I),
                "body": {**ids,
                         "target_size_gb": r([47, 0, True, "47", 47.0,
                                              None]),
                         "delete_old": r(B), "delete_backup": r(B),
                         "confirm": r(B)},
                "profile": r(["DEFAULT", None, ""]),
                "default": r(["DEFAULT", "ACCOUNT2"]),
                "resolved": resolved,
                "helper_ip": r(["192.0.2.20", None, ""]),
                "target_ip": r(["192.0.2.10", None]),
                "password_present": r(B),
                "guard_key": r(["", " /fake/key ", None]),
                "key_exists": r(B),
                "recorded_port": r([16789, None]),
                "task_id": r(["task-1", None]),
                "error_stage": r(STAGE),
                "error_text": r(["合成错误", None]),
                "sanitized": r(["正在缩容中", "普通失败", None, ""]),
                "username": r(["admin", None])}
    return {}


fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op,
                                "input": inp}, ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
