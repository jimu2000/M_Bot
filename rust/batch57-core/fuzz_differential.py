#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch57_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch57-core"
random.seed(57)
B = [True, False]
ERR = [None, "ValueError", "OCIError", "RuntimeError"]

def gen(op):
    r = random.choice
    S = {"cpu1": [r([0, 100, 1000]), r([0, 50, 800])],
         "cpu2": [r([100, 1100, 2000]), r([50, 880, 900])],
         "net1": [r([0, 1000]), r([0, 2000])],
         "net2": [r([0, 3000, 500]), r([0, 6000, 100])]}
    MEM = r([{}, {"MemTotal": 4194304, "MemAvailable": 1048576},
             {"MemTotal": 1048576, "MemAvailable": 0}])
    DISK = r([{}, {"total": 10737418240, "used": 1073741824, "free": 9663676416}])
    if op == "cpu_times":
        return {"line": r(["cpu 1 2 3 4 5", "cpu", "", None, "cpu a b c d",
                           "cpu 10 0 5 80 5 0 0"])}
    if op == "net_bytes":
        return {"lines": r([[], ["lo: 9 0 0 0 0 0 0 0 9"],
                            ["eth0: 5 0 0 0 0 0 0 0 7"], ["junk"], None])}
    if op == "meminfo":
        return {"lines": r([[], ["MemTotal: 100 kB"], ["MemTotal: x kB", "junk"],
                            None])}
    if op == "cpu_model":
        return {"lines": r([[], ["model name : Synthetic"], ["model name :"]]),
                "read_error": r([None, "OSError"])}
    if op == "process_rss":
        return {"lines": r([[], ["VmRSS: 2048 kB"], ["VmRSS: 777 kB"]]),
                "error": r([None, "OSError"])}
    if op == "uptime_seconds":
        return {"text": r(["123.4 5", "0.1", "bad", "", None]),
                "error": r([None, "OSError"])}
    if op == "health_status":
        return {"samples": S, "mem": MEM, "disk": DISK, "model": r([None, "Syn"]),
                "cores": r([None, 0, 4]), "rss": r([None, 1.5]),
                "uptime": r([None, 60]), "now": r([None, 100.7]),
                "interval": r([None, 0, 0.1, 2])}
    if op == "system_status":
        return {"samples": S, "mem": MEM, "disk": DISK,
                "interval": r([None, 0, 0.5])}
    if op == "detect_services":
        return {"unit_dir": r([None, "/tmp/units"]),
                "existing_files": r([[], ["mbot-web.service"],
                                     ["rbot-clone-web.service", "rbot-clone-bot.service"],
                                     ["mbot-web.service", "mbot-bot.service"]])}
    if op == "restart_decision":
        return {"web": r([None, "mbot-web"]), "bot": r([None, "mbot-bot"])}
    if op == "monthly_route":
        return {"month": r([None, "2026-12", "2026-13", "bad"]),
                "refresh": r(B), "now_month": "2026-01",
                "entry": r([None, {"expires": 100, "payload": {"ok": True}}]),
                "monotonic": r([0, 50, 150]),
                "accounts": r([[], [{"currency": "SGD", "mtd_cost": 1.5},
                                    {"error": "x", "mtd_cost": 9},
                                    {"mtd_cost": "2.25"}]]),
                "budget": r([None, 10]),
                "error_kind": r(ERR), "error_text": r([None, "boom"])}
    if op == "account_labels":
        return {"profiles": r([[], ["DEFAULT", "P2"]]),
                "labels": r([None, {"DEFAULT": "SG"}]),
                "counts": r([None, {"DEFAULT": {"a1": 1}}])}
    if op in ("billing_report_route", "daily_status_route",
              "cost_guard_status_route"):
        return {"report": r([None, {}, {"x": 1, "ok": False}])}
    if op == "billing_check_route":
        return {"outcome": r([None, {}, {"alerts": ["a"], "report": {"t": 1}},
                              {"report": {"manual": False}}])}
    if op == "daily_update_route":
        return {"on": r(B), "current_chat_id": r([None, 111]),
                "bark_chat_id": r([None, 222]),
                "allowed_ids": r([None, [], [333]]),
                "state_report": r([None, {"on": True}])}
    if op == "daily_preview_route":
        return {"default_profile": r([None, "DEFAULT", "PX"]),
                "profiles": r([[], ["DEFAULT"], ["P2"]]),
                "text": r([None, "report"]),
                "error_kind": r(ERR), "error_text": r([None, "boom"]),
                "state_report": r([None, {"on": True}])}
    if op == "cost_guard_update_route":
        return {"body": r([None, {}, {"enabled": True, "threshold": None},
                          {"acknowledged": False}]),
                "error": r([None, "bad"]),
                "cfg_report": r([None, {"enabled": True}])}
    if op == "cost_guard_check_route":
        return {"result": r([None, {}, {"checked": 2, "errors": []}]),
                "report": r([None, {"checked": 9}])}
    return {}

def main():
    ops = sorted(OPS)
    total = fails = 0
    for _ in range(100):
        for op in ops:
            inp = gen(op)
            expected = OPS[op](json.loads(json.dumps(inp)))
            payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                                 ensure_ascii=False)
            p = subprocess.run([str(BIN)], input=payload,
                               capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(p.stdout)
            except Exception:
                resp = {}
            if p.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
