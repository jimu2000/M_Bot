#!/usr/bin/env python3
import json, pathlib
from batch57_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

S = {"cpu1": [1000, 800], "cpu2": [1100, 880], "net1": [1000, 2000], "net2": [3000, 6000]}
MEM = {"MemTotal": 4194304, "MemAvailable": 1048576}
DISK = {"total": 10737418240, "used": 5368709120, "free": 5368709120}

for line in ["cpu  100 0 50 800 50 0 0 0 0 0", "cpu 1 2 3 4", "cpu 1 2 3",
             "cpu", "", None, "cpu a b c d e", "cpu0 10 20 30 40 50"]:
    add("cpu_times", {"line": line})
for lines in [[], ["lo: 999 0 0 0 0 0 0 0 888", "eth0: 100 1 2 3 4 5 6 7 200"],
              ["no colon here"], [" eth0 : 5 0 0 0 0 0 0 0 7", "wlan0: 1 0 0 0 0 0 0 0 2"],
              ["eth0: x 0 0 0 0 0 0 0 y"], None]:
    add("net_bytes", {"lines": lines})
for lines in [["MemTotal: 4194304 kB", "MemAvailable: 1048576 kB"],
              ["MemTotal: 100 kB", "MemTotal: 200 kB", "BadLine", "SwapFree: x kB"],
              [], None, ["  MemFree :  512 kB"]]:
    add("meminfo", {"lines": lines})
for inp in [{"lines": ["model name : Synthetic CPU X", "model name : Second"]},
            {"lines": ["processor : 0"]}, {"lines": ["model name :"]},
            {"lines": ["model name: ARM Synthetic"], "read_error": "OSError"},
            {"lines": None}, {"lines": ["model name :  Spaced  "]}]:
    add("cpu_model", inp)
for inp in [{"lines": ["VmRSS: 2048 kB"]}, {"lines": ["VmSize: 1 kB", "VmRSS: 1536 kB"]},
            {"lines": []}, {"lines": ["VmRSS: x kB"]},
            {"lines": ["VmRSS: 2048 kB"], "error": "OSError"},
            {"lines": ["VmRSS: 1280 kB"]}]:
    add("process_rss", inp)
for inp in [{"text": "12345.67 999.0"}, {"text": "0.9 0"}, {"text": "bad"},
            {"text": ""}, {"text": "100 200", "error": "OSError"}, {"text": None}]:
    add("uptime_seconds", inp)
for inp in [
    {"samples": S, "mem": MEM, "disk": DISK, "model": "Synthetic", "cores": 4,
     "rss": 12.5, "uptime": 3600, "now": 1700000000.9},
    {"samples": {"cpu1": [100, 50], "cpu2": [100, 50], "net1": [0, 0], "net2": [0, 0]},
     "mem": {}, "disk": {}, "model": None, "cores": None, "rss": None,
     "uptime": None, "now": None},
    {"samples": S, "mem": MEM, "disk": DISK, "model": "S", "cores": 2,
     "rss": 1.0, "uptime": 10, "now": 100, "interval": 2},
    {"samples": {"cpu1": [0, 0], "cpu2": [3, 1], "net1": [100, 100], "net2": [50, 30]},
     "mem": {"MemTotal": 1048576, "MemAvailable": 1048576},
     "disk": {"total": 1073741824, "used": 1073741824, "free": 0},
     "model": "S", "cores": 1, "rss": 0.0, "uptime": 0, "now": 5, "interval": 0},
]:
    add("health_status", inp)
for inp in [{"samples": S, "mem": MEM, "disk": DISK},
            {"samples": None, "mem": None, "disk": None},
            {"samples": S, "mem": MEM, "disk": DISK, "interval": 0.5}]:
    add("system_status", inp)
for inp in [{"existing_files": ["mbot-web.service", "mbot-bot.service"]},
            {"existing_files": ["rbot-clone-web.service", "mbot-bot.service"]},
            {"existing_files": ["rbot-clone-web.service", "rbot-clone-bot.service"]},
            {"existing_files": []}, {"unit_dir": "/tmp/units",
             "existing_files": ["mbot-web.service"]},
            {"existing_files": ["mbot-bot.service"]},
            {"existing_files": ["mbot-web.service", "rbot-clone-web.service",
                                "rbot-clone-bot.service"]}]:
    add("detect_services", inp)
for inp in [{"web": "mbot-web", "bot": "mbot-bot"}, {"web": "mbot-web"},
            {"web": None, "bot": "mbot-bot"}, {}]:
    add("restart_decision", inp)

ACC = [{"profile": "DEFAULT", "currency": "SGD", "mtd_cost": 1.23456},
       {"profile": "ACCOUNT2", "mtd_cost": "2.5"},
       {"profile": "ACCOUNT3", "currency": "USD", "mtd_cost": 3},
       {"profile": "BAD", "error": "x", "mtd_cost": 99}]
for inp in [
    {"month": "2026-12", "monotonic": 100, "accounts": ACC, "budget": 10},
    {"month": None, "now_month": "2026-01", "monotonic": 0, "accounts": []},
    {"month": "2026-13", "monotonic": 0, "accounts": []},
    {"month": "2026-1", "monotonic": 0, "accounts": []},
    {"month": "bad", "monotonic": 0},
    {"month": "2026-12", "monotonic": 50, "accounts": ACC,
     "entry": {"expires": 80, "payload": {"ok": True, "month": "2026-12", "cached": 1}}},
    {"month": "2026-12", "refresh": True, "monotonic": 50, "accounts": ACC,
     "entry": {"expires": 80, "payload": {"ok": True}}},
    {"month": "2026-12", "monotonic": 90, "accounts": ACC,
     "entry": {"expires": 80, "payload": {"ok": True}}},
    {"month": "2026-12", "monotonic": 0, "error_kind": "ValueError",
     "error_text": "bad month data"},
    {"month": "2026-12", "monotonic": 0, "error_kind": "OCIError",
     "error_text": "synthetic oci fail"},
    {"month": "2026-12", "monotonic": 0,
     "accounts": [{"currency": "", "mtd_cost": None},
                  {"currency": "SGD", "mtd_cost": "bad"},
                  {"mtd_cost": 0.00004}, {"mtd_cost": 0.00006}]},
]:
    add("monthly_route", inp)
for inp in [{"profiles": ["DEFAULT", "ACCOUNT2"],
             "labels": {"DEFAULT": "Singapore"}, "counts": {"DEFAULT": {"a1": 3}}},
            {"profiles": []}, {"profiles": ["X"]}, {}]:
    add("account_labels", inp)
for inp in [{"report": {"total": 1.5, "currency": "SGD"}}, {"report": None},
            {"report": {"ok": False, "x": 1}}]:
    add("billing_report_route", inp)
for inp in [{"outcome": {"alerts": ["a"], "report": {"total": 2}}},
            {"outcome": {"alerts": ["a"], "report": {"alerts": ["b"], "manual": False}}},
            {"outcome": {}}, {}]:
    add("billing_check_route", inp)
for inp in [{"report": {"on": True, "chat_id": 111}}, {"report": None}]:
    add("daily_status_route", inp)
for inp in [
    {"on": True, "current_chat_id": None, "bark_chat_id": 222,
     "allowed_ids": [333], "state_report": {"on": True}},
    {"on": True, "current_chat_id": None, "bark_chat_id": None,
     "allowed_ids": [333, 444], "state_report": {}},
    {"on": True, "current_chat_id": 111, "bark_chat_id": 222,
     "allowed_ids": [333], "state_report": {}},
    {"on": False, "current_chat_id": None, "bark_chat_id": 222,
     "allowed_ids": [333], "state_report": {"on": False}},
    {"on": True, "allowed_ids": [], "state_report": {}},
]:
    add("daily_update_route", inp)
for inp in [
    {"default_profile": "DEFAULT", "profiles": ["DEFAULT", "ACCOUNT2"],
     "text": "report text", "state_report": {"on": True}},
    {"default_profile": "MISSING", "profiles": ["ACCOUNT2", "ACCOUNT3"],
     "text": "t", "state_report": {}},
    {"default_profile": "DEFAULT", "profiles": [], "text": "t"},
    {"default_profile": "DEFAULT", "profiles": ["DEFAULT"],
     "error_kind": "OCIError", "error_text": "synthetic"},
    {"default_profile": "DEFAULT", "profiles": ["DEFAULT"],
     "error_kind": "RuntimeError", "error_text": "boom"},
]:
    add("daily_preview_route", inp)
for inp in [{"report": {"enabled": True, "threshold": 1.0}}, {"report": None}]:
    add("cost_guard_status_route", inp)
for inp in [
    {"body": {"enabled": True, "threshold": None, "acknowledged": False},
     "cfg_report": {"enabled": True}},
    {"body": {"mode": "downscale"}, "error": "bad mode"},
    {"body": {}, "cfg_report": {}},
    {"body": {"threshold": 0}, "cfg_report": {"threshold": 0}},
]:
    add("cost_guard_update_route", inp)
for inp in [
    {"result": {"checked": 3, "skipped": 1, "triggered": False, "errors": []},
     "report": {"enabled": True}},
    {"result": {"checked": 1}, "report": {"checked": 99}},
    {},
]:
    add("cost_guard_check_route", inp)
add("system_monthly_body_defaults", {})
add("system_monthly_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
