#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch67_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch67-core"
random.seed(67)
B = [True, False, None]
OCID1 = "ocid1.instance.oc1..aaaaaaa1"
OCID2 = "ocid1.instance.oc1..aaaaaaa2"
SCHED = [{"id": "insp1", "cron": "0 9 * * *", "targets": ["all"],
          "enabled": True, "created_at": "t1"},
         {"id": "insp3", "cron": "30 8 * * 1", "targets": [OCID1],
          "enabled": False, "created_at": "t2"}]
INST = [{"id": OCID1, "name": "web-1", "state": "RUNNING"},
        {"id": OCID2, "display-name": "web-2",
         "lifecycle-state": "STOPPED"}, "junk", None]
VOLS = [{"lifecycle-state": "AVAILABLE", "size-in-gbs": 47},
        {"state": "TERMINATED", "sizeInGBs": 100},
        {"size": 10.5}, "junk"]
NAMES = ["insp1-100.json", "insp1-200.json", "bad.json",
         "insp2-150.json"]
CONTENTS = {"insp1-100.json": {"ok": True},
            "insp1-200.json": {"ok": False},
            "insp2-150.json": {"error": "x"}}


def gen(op):
    r = random.choice
    return {
        "data_dir": r(["/data", "/data/", "", None]),
        "data": r([SCHED, [], None, {"x": 1}]),
        "error": r(B), "schedules": r([SCHED, [], None]),
        "id": r(["insp1", "insp3", "insp9", None]),
        "cron": r(["0 9 * * *", "bad", None]),
        "validated_cron": r(["0 9 * * *", "", None]),
        "targets": r([["all"], [OCID1], [OCID1, OCID2], [],
                      ["nope"], [123], "all", None]),
        "enabled": r(B), "now": r(["2026-01-01T00:00:00", None]),
        "error_text": r([None, "boom", "cron 无效"]),
        "schedule": r([SCHED[0], SCHED[1], {}, None]),
        "started": r([1767225600.7, 100, "bad", None]),
        "started_iso": r(["2026-01-01T00:00:00", None]),
        "finished_iso": r(["2026-01-01T00:01:00", None]),
        "instances": r([INST, [], None]),
        "volumes": r([VOLS, [], None]),
        "summary": r([{"overallOk": True}, {"overallOk": False},
                      None, {}]),
        "write_error": r(B), "notify": r(B),
        "error_stage": r([None, "resolve", "list", "attach", "other"]),
        "sanitized": r(["boom", "", None]),
        "report": r([{"scheduleId": "insp1", "ok": True,
                      "instances": [{"state": "RUNNING"}],
                      "volumes": {"count": 1, "totalGB": 47},
                      "errors": []},
                     {"scheduleId": "insp2", "ok": False,
                      "instances": [], "volumes": {},
                      "errors": ["e1", "e2"]}, {}, None]),
        "names": r([NAMES, [], None]),
        "contents": r([CONTENTS, {}, None]),
        "limit": r([20, 2, 0, "x", None]),
        "list_error": r(B),
        "scheduler_present": r(B),
        "jobs": r([["inspect-insp1", "inspect-refresh", "other"],
                   [], None]),
        "trigger_errors": r([{}, {"insp1": "ValueError"}, None]),
        "existing": r(B), "deps_present": r(B),
        "body": {"cron": r(["0 9 * * *", None]),
                 "targets": r([["all"], []]),
                 "enabled": r(B)},
        "deleted": r(B),
        "reports": r([[{"reportFile": "insp1-1.json"}], [], None]),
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
