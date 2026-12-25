#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch84_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch84-core"
random.seed(84)
NOTIFY = {"token_present": True, "chat": 1001}
RESULT = {"id": "ocid1.instance.oc1..aaaaaaaafake",
          "old": "ocid1.bootvolume.oc1..oldfake1",
          "new": "ocid1.bootvolume.oc1..newfake2",
          "was_running": True, "deleted": True}
PLAN = {"id": "p1", "cron": "0 2 * * *", "shape": "A1", "ocpus": 1,
        "memory_gb": 6, "enabled": True, "profile": "DEFAULT",
        "region": "ap-singapore-1",
        "image": "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake",
        "subnet": "ocid1.subnet.oc1..aaaaaaaafake"}
PLANS = [PLAN, {**PLAN, "id": "p2", "enabled": False}]

def gen(op):
    r = random.choice
    return {
        "name": r(["甲机", "", None]), "id": r(["p1", "p2", "i1", None]),
        "task_id": r(["t1", None]), "backup": r(["b1", None]),
        "backup_name": r(["备份甲", None]), "notify": r([NOTIFY, {}, None]),
        "result": r([RESULT, {}, None]),
        "params": r([{"target_gb": 47, "ip": "203.0.113.10",
                      "delete_backup": True}, {}, None]),
        "error_stage": r([None, "bootswap", "bootshrink", "other",
                          "missing", "corrupt", "tampered", "os"]),
        "error_text": r([None, "boom"]), "rolled": r([True, False]),
        "notify_error": r([None, "bark down"]),
        "steps": r([[], ["s1"], None]),
        "running_swap": r([True, False]), "running_shrink": r([True, False]),
        "backend_present": r([True, False, None]),
        "create_error": r([None, "db locked"]),
        "expr": r(["0 2 * * *", "", "bad", None]),
        "cron": r(["0 2 * * *", "", None]),
        "trigger_present": r([True, False, None]),
        "trigger_error": r([None, "parse fail"]),
        "cron_error": r([None, "parse fail"]),
        "interval_error": r([None, "no next"]),
        "first": r([None, 0, 100]), "second": r([None, 60, 300, 86400]),
        "data_dir": r(["/data", "/data/", "", None]),
        "data": r([PLANS, {"version": 1, "plans": PLANS}, "junk", None]),
        "mtime": r([None, 1000, 1795968000]),
        "warned": r([True, False]), "save_error": r([None, "readonly"]),
        "verified": r([True, False, None]),
        "plans": r([PLANS, [], None]), "plan": r([PLAN, {}, None]),
        "shape": r(["A1", "E2", "X9", None]),
        "ocpus": r([0, 1, 4, 5, "2", None]),
        "memory_gb": r([0, 1, 6, 24, 25, None]),
        "enabled": r([True, False, None]), "now": r([100, None]),
        "extra": r([{"display": "乙", "profile": "DEFAULT"}, {}, None]),
        "keys_error": r([None, "keys missing"]),
        "defaults": r([{"display": "grab"}, {}, None]),
        "region": r(["ap-singapore-1", "us-ashburn-1", None]),
        "default_image": r([PLAN["image"],
                            "ocid1.image.oc1.us-ashburn-1.aaaaaaaafake",
                            None]),
        "resolved": r([None, "ocid1.image.oc1.ap-singapore-1.bbbbbbbbfake"]),
        "profile": r(["DEFAULT", "OTHER", None]),
        "profiles": r([["DEFAULT"], ["OTHER"], None]),
        "message": r(["boom", None]),
        "status": r([None, "tampered", "corrupt", "ok"]),
        "tasks": r([[], [{"kind": "grab", "status": "running",
                          "detail": "抢机计划 p1"}], None]),
        "cfg": r([{"region": "ap-singapore-1", "compartment": "c1"},
                  {}, None]),
        "scheduler": r(["bg", None]),
        "jobs": r([["plan-p1", "other"], [], None]),
        "cron_results": r([{}, {"p1": "bad"}, None]),
        "background_present": r([True, False, None]),
        "compartment": r(["c1", None]),
    }

fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = OPS[op](json.loads(json.dumps(inp)))
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, payload, p.stdout.strip(), "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
