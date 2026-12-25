#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch68_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch68-core"
random.seed(68)
B = [True, False, None]
CACHE = [{"key": ["DEFAULT", "ap-singapore-1", "summary"],
          "expires": 1000, "payload": {"ok": True, "v": 1}},
         {"key": ["a1-audit"], "expires": 500,
          "payload": {"ok": True}}, "junk", {"nope": 1}]
USAGE = {"cap_ocpu": 4, "used_ocpu": 6, "cap_mem": 24, "used_mem": 20,
         "instances": [{"id": "ocid1.instance.oc1..aaaaaaa1",
                        "name": "web-1", "ocpus": 4,
                        "memoryInGBs": 24, "state": "RUNNING"},
                       {"id": "x", "display_name": "web-2"}, "junk"]}
PLAN = {"feasible": True, "reason": "ok", "actions": [{"id": "a"}]}


def gen(op):
    r = random.choice
    return {
        "cache": r([CACHE, [], None, "junk"]),
        "profile": r(["DEFAULT", "ACCOUNT2", "", None]),
        "key": r([["DEFAULT", "ap-singapore-1", "summary"],
                  ["a1-audit"], ["nope"], None]),
        "refresh": r(B), "now": r([0, 100, 900, 1000, 1.5, "x", None]),
        "payload": r([{"ok": True}, None, 1, "x"]),
        "region": r(["ap-singapore-1", "", None]),
        "default": r(["DEFAULT", "ACCOUNT2", None]),
        "cli_region": r(["ap-singapore-1", "", None]),
        "cached": r([None, {"ok": True, "v": 1}]),
        "summary": r([{"total": 1}, None, {}]),
        "label": r(["主账号", "", None]),
        "usage": r([USAGE, {}, None,
                    {"capOcpu": 2, "usedOcpu": 1.5, "instances": []}]),
        "health": r([{"overallOk": True}, None]),
        "result": r([{"status": "done", "total": 1},
                     {"summary": {}, "accounts": []}, None, {}]),
        "error_stage": r([None, "resolve_value", "resolve_oci",
                          "summary_value", "summary_oci", "usage_value",
                          "usage_oci", "plan_value", "other"]),
        "error_text": r([None, "boom", "失败"]),
        "token_present": r(B),
        "bark_chat": r([111, 0, None]),
        "allowed": r([[222], [], None, "junk"]),
        "title": r(["t", None]), "body": {
            "profile": r(["DEFAULT", "NOPE", "", None]),
            "target_ocpu": r([2, 0, 8, 1.5, None]),
            "target_memory": r([12, 0, 4, 6.5, None]),
            "confirm": r(B),
            "shape": r(["VM.Standard.A1.Flex", None]),
            "ocpus": r([1, 2, None]),
            "memory_gb": r([6, 12, None])},
        "error": r([None, "Timeout", True]),
        "task_id": r(["task-1", None]),
        "plan": r([PLAN, {"feasible": False, "reason": "不行",
                          "actions": []},
                   {"feasible": True, "reason": "已达标",
                    "actions": []}, None, {}]),
        "profiles": r([["DEFAULT", "ACCOUNT2"], [], None]),
        "username": r(["admin", None]),
        "can_launch": r(B), "ok": r(B),
        "reason": r(["额度内", None]),
    }


fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op,
                              "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(),
                  "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
