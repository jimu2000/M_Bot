#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch80_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch80-core"
random.seed(80)

def gen(op):
    r = random.choice
    return {
        "id": r(["i1", "instance-1234", None]),
        "profile": r(["DEFAULT", None]), "default": r(["DEFAULT", None]),
        "region": r(["ap-singapore-1", None]),
        "body": {"confirm": r([True, False, None]),
                 "backup_id": r(["b1", " b1 ", "", None]),
                 "type": r(["FULL", "INCREMENTAL", "", None]),
                 "display_name": r(["备份甲", "", None]),
                 "enabled": r([True, False, None]),
                 "ssh_port": r([16789, 22, 0, 65536, "x", None])},
        "include_all": r([True, False, None]),
        "attachment": r([{"volume_id": "vol-1"}, {"id": "vol-2"},
                         "vol-9", None]),
        "backups": r([[{"id": "b1", "lifecycle_state": "AVAILABLE"},
                       {"id": "b2", "state": "CREATING"}], [], None]),
        "all_backups": r([[{"id": "b1", "lifecycle_state": "AVAILABLE"}],
                          [], None]),
        "all_error": r([True, False, None]),
        "type_error": r([True, False, "类型坏", None]),
        "paid": r([True, False, None]),
        "quota": r([{"count": 2, "limit": 5}, {"count": 5, "limit": 5},
                    {"count": 5, "limit": 5, "full": True}, {}, None]),
        "backup": r([{"id": "b1", "volume_id": "vol-1",
                      "lifecycle_state": "AVAILABLE", "size_in_gbs": 47,
                      "display_name": "备份甲"},
                     {"id": "b2", "volume_id": "vol-other",
                      "lifecycle_state": "CREATING", "size_in_gbs": 100},
                     {"id": "b3"}, None]),
        "chat": r([123, "c1", None]),
        "token_present": r([True, False, None]),
        "detail": r([{"display_name": "实例甲",
                      "lifecycle_state": "RUNNING"},
                     {"display_name": "乙", "lifecycle_state": "STOPPED"},
                     {"lifecycle_state": "STARTING"}, {}, None]),
        "detail_error": r([True, False, None]),
        "space": r([{"ok": True, "remaining": 200},
                    {"ok": False, "remaining": 10}, False, None]),
        "task_id": r(["t1", None]),
        "compartment": r(["comp-1", None]),
        "ip": r(["203.0.113.1", None]),
        "ip_error": r([True, False, None]),
        "public_ip": r(["203.0.113.1", None]),
        "host": r(["203.0.113.1", {"host": "h.example.com"}, "", None]),
        "record": r([{"state": "enabled", "updated": "2026-01-02T03:04:05"},
                     {"state": "disabled"}, {"updated": "2026-01-02"},
                     {}, None]),
        "guard_key": r([{"configured": True}, {"configured": False},
                        True, False, None]),
        "labels": r([{"zh": "看门狗：已开启", "en": "Watchdog: on"},
                     {"zh": "狗"}, "看门狗", None]),
        "code": r([0, 1, 3, None]),
        "out": r(["ok", "输出坏", "", None]),
        "err": r(["坏了", "  ", None]),
        "valid": r([True, False, None]),
        "status": r([{"state": "enabled"}, {"state": "disabled"},
                     "enabled", None]),
        "probe_state": r(["enabled", "disabled", None]),
        "probe_error": r(["连接超时", True, False, None]),
        "probe_error_kind": r(["remote", "parse", None]),
        "record_error": r([True, False, None]),
        "write_result": r(["skipped", "written", None]),
        "write_error": r([True, False, None]),
        "skipped": r([True, False, None]),
        "new_record": r([{"state": "enabled"}, None]),
        "model": r(["Ampere Altra", "", None]),
        "cpu_error": r(["超时", "", None]),
        "result": r([{"action": "installed"},
                     {"action": "enabled", "test": False},
                     {"action": "disabled"}, {"action": "weird"}, {}, None]),
        "action": r(["upgraded", None]),
        "port": r([16789, None]),
        "updated": r([True, False, None]),
        "error_stage": r(["value", "oci", "remote", "watchdog", None]),
        "error_text": r(["坏了", "正在换盘", "", None]),
    }

fails = 0
total = 0
for _ in range(100):
    for op in OPS:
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
            print("FAIL", op, json.dumps(inp, ensure_ascii=False),
                  p.stdout.strip(), "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
