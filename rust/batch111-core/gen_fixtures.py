#!/usr/bin/env python3
import copy, json, pathlib
import batch111_pure_spec as spec
HERE = pathlib.Path(__file__).parent
RECORDS = {
    "i1": {"id": "i1", "public_ip": "203.0.113.10", "name": "AMD_2026-12-25",
           "region": "ap-singapore-1", "state": "enabled", "error": "",
           "updated_at": "2026-12-25T00:00:00",
           "notify_signature": "boom", "notify_at": "2026-12-25T00:00:00"},
    "ip:198.51.100.9": {"public_ip": "198.51.100.9", "state": "failed",
                         "error": "ssh refused",
                         "updated_at": "2026-12-24T00:00:00"},
    "i3": {"id": "i3", "public_ip": "203.0.113.30", "state": "installing",
           "error": "", "last_probe_error": "probe timeout",
           "last_probe_at": "2026-12-25T01:00:00"},
}
BASE = {
 "watchdog_status_path": {"env": {"MBOT_WEB_DATA_DIR": "/data/web"},
                          "home": "/root"},
 "load_all_status": {"data": RECORDS},
 "status_file_error": {"data": RECORDS},
 "load_status_for_write": {"data": RECORDS, "path": "/data/web/watchdog_auto_status.json",
                           "now": "2026-12-25T02:03:04"},
 "watchdog_key": {"id": "i1", "ip": "203.0.113.10"},
 "record_watchdog_status": {"records": RECORDS, "id": "i1",
                            "ip": "203.0.113.10", "name": "AMD_2026-12-25",
                            "region": "ap-singapore-1", "state": "enabled",
                            "error": "", "action": "install",
                            "now_iso": "2026-12-25T03:00:00"},
 "record_matches": {"record": RECORDS["i1"], "id": "i1",
                    "ip": "203.0.113.10"},
 "find_watchdog_record": {"records": RECORDS, "id": "i1",
                          "ip": "203.0.113.10"},
 "get_watchdog_status": {"records": RECORDS, "ip": "198.51.100.9"},
 "probe_output_valid": {"code": 0, "output": "SCRIPT=/opt/mbot/watchdog.sh\nOK"},
 "probe_state": {"status": {"enabled": True, "installed": True}},
 "probe_state_error": {"state": "failed", "lang": "zh"},
 "record_probe_failure": {"records": RECORDS, "id": "i1",
                          "ip": "203.0.113.10", "error": "probe timeout",
                          "now_iso": "2026-12-25T04:00:00"},
 "watchdog_labels": {"record": RECORDS["i1"], "lang": "zh"},
 "should_notify_watchdog": {"record": RECORDS["i1"], "error": "boom",
                            "now_ts": "2026-12-25T00:30:00"},
 "mark_watchdog_notified": {"records": RECORDS, "id": "i1",
                            "ip": "203.0.113.10", "error": "boom",
                            "now_iso": "2026-12-25T05:00:00"},
 "evaluate_watchdog_status": {"status": {"enabled": True, "installed": True,
                                         "cron_ok": True, "security_ok": True}},
 "default_watchdog_install": {"host": {"host": "203.0.113.10",
                                       "key_present": True}},
 "default_watchdog_notify": {"title": "安全守护", "body": "重装失败",
                             "token_present": True, "chat_id": 42,
                             "bark_configured": True},
 "run_watchdog_install": {"records": RECORDS, "id": "i1",
                          "ip": "203.0.113.10", "name": "AMD_2026-12-25",
                          "region": "ap-singapore-1", "attempts": 3,
                          "interval": 10, "host": {"host": "203.0.113.10"},
                          "results": [{"ok": True}],
                          "now_iso": "2026-12-25T06:00:00",
                          "now_ts": "2026-12-25T06:00:00"},
 "schedule_watchdog_install": {"records": RECORDS, "id": "i9",
                               "ip": "203.0.113.99", "force": False,
                               "in_flight": []},
}
VARIANTS = [
 {}, {"error_stage": "file_not_found"}, {"error_stage": "os", "error": "permission denied"},
 {"error_stage": "value", "error": "bad json"}, {"error_stage": "other", "error": "boom"},
 {"error_stage": "hostkey", "error": "host key changed"},
 {"error_stage": "watchdog", "error": "watchdog rejected"},
 {"error_stage": "notify", "notify_error": "telegram down"},
 {"data": None}, {"data": []}, {"data": "text"}, {"data": {}},
 {"records": {}}, {"records": None}, {"records": []},
 {"id": ""}, {"id": None}, {"id": "i3"}, {"id": "nope"},
 {"ip": ""}, {"ip": None}, {"ip": "198.51.100.9"}, {"ip": " 203.0.113.30 "},
 {"state": "disabled"}, {"state": "failed", "error": "install failed"},
 {"state": "installing"}, {"state": "tampered"}, {"state": ""},
 {"probe": True}, {"probe": {"tampered": True}}, {"probe": {"installed": False}},
 {"probe": {"tripped": True}}, {"probe": {"limited": True}},
 {"probe": {"disabled": True}}, {"probe": {"failed": True}},
 {"probe": "enabled"}, {"probe": "not installed"},
 {"status": {}}, {"status": None}, {"status": "disabled"},
 {"status": {"installed": False}}, {"status": {"tampered": True, "enabled": True}},
 {"status": {"enabled": True, "cron_ok": False, "security_ok": False}},
 {"status": {"enabled": True, "systemd_timers_ok": False, "selfheal_ok": False,
             "network_conflict": True}},
 {"status": {"enabled": False}}, {"status": {"error": "probe failed"}},
 {"lang": "en"}, {"lang": "fr"},
 {"expected": "2026-12-25T00:00:00"}, {"expected": "stale"},
 {"expected": "UNSET"}, {"expected_updated_at": "2026-12-25T00:00:00"},
 {"code": 1}, {"code": "0"}, {"output": ""}, {"output": "no script here"},
 {"output": "  SCRIPT=/opt/wd.sh  "},
 {"result": {"code": 0, "stdout": "SCRIPT=/opt/wd.sh"}},
 {"result": {"code": 2, "stdout": "SCRIPT=/opt/wd.sh"}},
 {"error": ""}, {"error": "new error"}, {"error": None},
 {"now_ts": "2026-12-25T01:00:00"}, {"now_ts": "2026-12-25T02:00:00"},
 {"now_ts": 1766620800}, {"now": "20261225020304"}, {"now": 1766620800},
 {"backup_error": "read-only"}, {"override": "~/custom/status.json"},
 {"override": "/srv/wd"}, {"env": {}}, {"env": {"MBOT_WATCHDOG_AUTO_STATUS": "/srv/wd.json"}},
 {"data_dir": "/srv/web/data"}, {"data_dir": ""}, {"home": "/home/op"},
 {"record": None}, {"record": {}}, {"record": RECORDS["ip:198.51.100.9"]},
 {"record": RECORDS["i3"]},
 {"host": None}, {"host": {}}, {"host": {"type_error": True}},
 {"attempts": 1}, {"attempts": 0}, {"attempts": "2"}, {"interval": 0},
 {"results": [{"error_stage": "other", "error": "ssh timeout"}, {"ok": True}]},
 {"results": [{"error_stage": "hostkey", "error": "host key changed"}, {"ok": True}]},
 {"results": [{"error_stage": "watchdog", "error": "bark missing"}, {"ok": True}]},
 {"results": [{"error_stage": "other", "error": "boom"}] * 3},
 {"results": []}, {"results": [True]}, {"results": [False, True]},
 {"force": True}, {"in_flight": ["i9"]}, {"in_flight": ["203.0.113.99"]},
 {"existing": RECORDS["i1"], "id": "i1", "ip": "203.0.113.10"},
 {"token_present": False}, {"chat_id": None}, {"bark_configured": False},
 {"guard_labels": {"enabled": {"zh": "守护中", "en": "Guarding"}}},
]

def main():
    cases, seen = [], set()
    for op, base in BASE.items():
        inputs = []
        for v in VARIANTS:
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(v))
            inputs.append(inp)
        for i, v in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(v))
            inp.update(copy.deepcopy(VARIANTS[(i + 23) % len(VARIANTS)]))
            inputs.append(inp)
        for inp in inputs:
            key = (op, json.dumps(inp, sort_keys=True, ensure_ascii=False,
                                  default=str))
            if key in seen:
                continue
            seen.add(key)
            cases.append({"name": f"{op}-{len(cases)}", "op": op,
                          "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))

if __name__ == "__main__":
    main()
