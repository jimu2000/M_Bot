#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch85_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch85-core"
random.seed(85)
MSG = {"message_id": 11, "chat": 1001}
USERS = [{"id": "u1", "name": "甲", "state": "ACTIVE",
          "email": "a@example.com"},
         {"id": "u2", "name": "乙", "state": "INACTIVE"}]
VOLS = [{"id": "ocid1.bootvolume.oc1..volfake1", "name": "盘甲",
         "size": 47, "state": "AVAILABLE"},
        {"id": "ocid1.bootvolume.oc1..volfake2", "size": 50,
         "state": "TERMINATED"}]
BACKUPS = [{"id": "ocid1.bootvolumebackup.oc1..bakfake1", "name": "备份甲",
            "size": 47, "state": "AVAILABLE",
            "time": "2026-12-01T02:00:00Z"},
           {"id": "ocid1.bootvolumebackup.oc1..bakfake2",
            "state": "CREATING"}]
PRESETS = [{"name": "预设甲"}, {"name": "预设乙"}]

def gen(op):
    r = random.choice
    return {
        "id": r(["ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaafake",
                 "ocid1.securitylist.oc1..xxxxxxxx", "x", None, 5]),
        "region": r(["ap-singapore-1", "us-ashburn-1", "", None]),
        "profiles": r([[{"profile": "DEFAULT",
                         "region": "ap-singapore-1"}], ["DEFAULT"],
                       {"A": {"region": "r1"}}, [], None]),
        "result": r([{"data": USERS}, USERS, {"name": "甲"}, None, []]),
        "message": r([MSG, None, {}]), "chat": r([1001, None]),
        "message_id": r([11, 9, None]), "text": r(["你好", "", None]),
        "markup": r([None, {"inline": []}]), "parse_mode": r(["HTML", None]),
        "prompts": r([[1, 2], [], None]),
        "kind": r(["start", "stop", "terminate", "other", None]),
        "existing": r([[11], [], None]), "duplicate": r([True, False]),
        "label": r(["自定义", None]),
        "query_present": r([True, False]), "data": r([PRESETS, "x:1",
                       {"name": "甲租户", "home_region": "r1"}, None, []]),
        "path": r(["p.json", None]), "preset": r([{"name": "新",
                  "root_password": "fake"}, {}, None]),
        "presets": r([PRESETS, [], None]), "now": r([100, 10000, None]),
        "idx": r([0, 1, 9, -1, None]),
        "items": r([[{"time": "2026-12-01", "amount": 1.5,
                      "currency": "SGD", "service": "Data Transfer",
                      "quantity": 2.25}], [], None]),
        "months": r([3, 6, None]), "currencies": r([["SGD"], [], None]),
        "entries": r([[{"label": "甲", "total": 1.5, "cost": 0.5,
                        "budget": 1.0, "month": "2026-12",
                        "regions": ["r1"],
                        "invoices": [{"date": "2026-12-01",
                                      "number": "INV1", "amount": 0.5,
                                      "unpaid": True}]},
                       {"label": "乙", "total": None, "error": "boom"}],
                      [], None]),
        "now_month": r(["2026-12", None]),
        "compartment": r(["c1", None]), "users": r([USERS, [], None]),
        "user": r([USERS[0], USERS[1], {}, None]),
        "limit": r([10, 2, -1, None]),
        "requests": r([[{"op": "Launch", "status": "FAILED",
                         "accepted": "2026-12-01T02:00:00Z"}], [], None]),
        "regions": r([[{"name": "r1", "home": True, "status": "READY"}],
                      {"A": ["r1"]}, [], None]),
        "cache": r([{"DEFAULT": ["r1"]}, {}, None]),
        "cache_at": r([100, None]),
        "results": r([{"DEFAULT": ["r1"], "u1": [{"state": "ACTIVE",
                      "created": "2026-01-01"}]}, {}, None]),
        "profile": r(["DEFAULT", "B", None]),
        "display": r(["乙账号", None]),
        "protected": r([["u2"], [], None]),
        "devices": r([[{"name": "甲", "device": {"state": "ACTIVE",
                       "created": "2026-01-01"}}], [], None]),
        "reserved": r([[{"addr": "203.0.113.10", "assigned": True}],
                       [], None]),
        "instances": r([[{"name": "甲机", "addr": "203.0.113.12"}],
                        [], None]),
        "volumes": r([VOLS, [], None]),
        "orphans": r([[{"id": VOLS[0]["id"], "size": 47}], [], None]),
        "total": r([47, None]), "counts": r([{"AVAILABLE": 1}, {}, None]),
        "ordered": r([[["AVAILABLE", [VOLS[0]]]], None]),
        "volume": r([VOLS[0], {}, None]),
        "value": r(["2026-12-01T02:00:00Z", "", None]),
        "backups": r([BACKUPS, [], None]), "count": r([2, 5, None]),
        "paid": r([True, False]), "full": r([True, False]),
        "load_text": r(["0.10 0.20 0.30", "0.1", "", None]),
        "meminfo": r(["MemTotal: 24576000 kB\nMemAvailable: 12288000 kB",
                      "", None]),
        "load": r([["0.10", "0.20"], [], None]),
        "mem_total_mb": r([24000, None]), "mem_avail_mb": r([12000, None]),
        "lines": r([30, 2, 0, None]),
        "state": r(["AVAILABLE", "TERMINATED", "terminating", None]),
        "selected": r([[0], [], None]), "prefix": r(["bb", "v", None]),
        "models": r([["AMD EPYC"], [], None]),
        "spec_text": r(["E2.1.Micro", "A1.Flex", None]),
        "ok": r([True, False]), "reason": r(["额度充足", "", None]),
        "error_stage": r([None, "os", "value", "edit", "delete"]),
    }

fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            if fails <= 5:
                print("FAIL", op, json.dumps(inp, ensure_ascii=False),
                      p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
