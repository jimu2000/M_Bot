#!/usr/bin/env python3
import copy, json, pathlib
import batch90_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "ARM_2026-01-01",
        "state": "RUNNING", "public_ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "AMD_2026-01-02",
         "state": "STOPPED", "public_ip": "203.0.113.11"}
USER = {"id": "ocid1.user.oc1..aaaaaaa7", "name": "api_user",
        "email": "api@example.com", "state": "ACTIVE"}
KEYS = [{"fingerprint": "aa:bb:cc:dd:ee:ff:00:11", "state": "ACTIVE",
         "created": "2026-01-01T00:00:00Z"}]
CFG = {"profile": "DEFAULT", "enabled": True, "threshold_gb": 200,
       "action": "notify", "notify": True, "instance_ids": [],
       "last_applied": "2026-01-02T03:04:05Z"}
RUN_RES = {INST["id"]: {"code": 0, "out": "GUARD-OK applied", "host": "203.0.113.10"}}
BASE = {
 "key_delete": {"idx": 0, "keys": KEYS, "user": USER,
   "owner": {"profile": "DEFAULT", "region": "ap-singapore-1"},
   "current_profile": "DEFAULT", "current_region": "ap-singapore-1"},
 "user_delete": {"user": USER, "idx": 0},
 "emails_handler": {"users": [USER, dict(USER, name="b", email="b@example.com")],
   "hidden": 1, "may": True},
 "workflows_handler": {"requests": [
   {"operation": "LaunchInstance", "status": "SUCCEEDED", "accepted": "2026-01-02T03:04:05Z"},
   {"operation": "TerminateInstance", "status": "FAILED", "accepted": "2026-01-02T04:00:00Z"}]},
 "regions_handler": {"regions": [
   {"name": "ap-singapore-1", "is_home": True, "status": "READY"},
   {"name": "us-ashburn-1", "status": "READY"}]},
 "load_handler": {"load": {"load": [0.5, 0.4, 0.3], "mem_total_mb": 24576, "mem_avail_mb": 12000}},
 "logs_handler": {"tail": "line1\nline2 `tick`\nline3", "log_file": "mbot.log"},
 "presets_handler": {"presets": [
   {"name": "small", "shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory_gb": 6, "count": 1},
   {"name": "big", "shape": "VM.Standard.A1.Flex", "ocpus": 4, "memory_gb": 24, "count": 2}]},
 "monitor_state": {"state": {"on": True}},
 "daily_state": {"legacy": {"on": True, "chat": 42}, "state": {}},
 "monitor_toggle": {"state": {"on": False, "chat": None}, "chat": 42},
 "autostart_toggle": {"state": {"on": False, "autostart": False}, "chat": 42},
 "daily_toggle": {"state": {"on": False}, "chat": 42},
 "menu_states": {"monitor": {"on": True, "autostart": False},
   "guard": {"enabled": True}, "keepalive": {"instances": [INST["id"]]},
   "bark": {"enabled": True, "configured": True}, "tftp": {"port": 69},
   "cost": {"enabled": False}},
 "fmt_guard": {"cfg": CFG, "used_gb": 123.456, "used_note": "1 台可达"},
 "guard_host": {"ip": "203.0.113.10", "instance": INST},
 "guard_run": {"command": "apply", "instances": [INST, INST2], "results": RUN_RES},
 "guard_fetch": {"key_present": True, "instances": [INST], "cfg": CFG,
   "results": {INST["id"]: {"code": 0, "parsed_gb": 12.5, "host": "203.0.113.10"}}},
 "handle_guard": {"cfg": CFG, "used": {"used_gb": 12.5, "note": "1 台可达"}},
 "guard_callback": {"data": "g:toggle", "cfg": CFG, "chat": 42,
   "instances": [INST], "scope_ids": [INST]},
 "guard_apply": {"cfg": CFG, "profiles": [{"name": "DEFAULT"}],
   "results": {"DEFAULT": {"instances": [INST], "run_results": RUN_RES}}},
 "guard_unblock": {"instances": [INST], "results": RUN_RES, "cfg": CFG},
 "fmt_keepalive": {"instances": [INST, INST2], "cfg": {"instances": [INST["id"]]},
   "state": {"gave_up": [INST2["id"]], "failures": {INST2["id"]: 3}}},
 "keepalive_menu": {"instances": [INST, INST2], "cfg": {"instances": [INST["id"]]},
   "state": {}},
 "handle_keepalive": {"instances": [INST], "cfg": {"instances": []}, "state": {}},
 "keepalive_callback": {"data": "ka:toggle:0", "instances": [INST, INST2],
   "cfg": {"instances": []}, "state": {"failures": {INST["id"]: 2}}, "chat": 42},
 "fmt_ssl": {"results": [{"domain": "example.com", "days": 45},
   {"domain": "a.example.com", "days": 5}, {"domain": "b.example.com", "days": -2},
   {"domain": "c.example.com", "days": None}]},
 "handle_ssl": {"domains": ["example.com"], "checker_present": True,
   "results": [{"domain": "example.com", "days": 45}]},
 "ssl_callback": {"data": "ssl:add", "cfg": {"domains": ["example.com"]}, "chat": 42},
 "ssl_input": {"text": "New.Example.com.", "cfg": {"domains": ["example.com"]}, "chat": 42},
 "fmt_bark": {"cfg": {"enabled": True, "configured": True,
   "url": "https://api.day.app", "key_len": 32}},
 "handle_bark": {"cfg": {"enabled": True, "configured": True,
   "url": "https://api.day.app", "key_len": 32}},
}
VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "value", "error_text": "bad value"},
 {"error_stage": "remote", "error_text": "ssh fail"},
 {"denied": True}, {"denied": "❌ 无权限（合成）"},
 {"protected": True}, {"current_key": True}, {"current_user": True},
 {"last_admin": True}, {"idx": 9}, {"idx": -1}, {"idx": "x"},
 {"keys": []}, {"users": []}, {"visible": []}, {"hidden": 0}, {"may": False},
 {"requests": []}, {"regions": []}, {"presets": []}, {"notice": "已保存。"},
 {"tail": None}, {"tail": "  \n "}, {"tail": "\n".join(f"l{i}" for i in range(50))},
 {"load": {}}, {"load": {"load": [], "mem_total_mb": None}},
 {"state": {}}, {"state": {"on": True, "autostart": True, "chat": 7}},
 {"chat": None}, {"legacy": {}, "state": {"on": True, "chat": 9}},
 {"monitor": {}, "guard": {}, "keepalive": {}, "bark": {}, "tftp": None, "cost": {}},
 {"cfg": {}}, {"cfg": dict(CFG, enabled=False, action="block", notify=False,
   instance_ids=[INST["id"]], threshold_gb=9216.5)},
 {"used_gb": None, "used_note": ""}, {"used_gb": 0},
 {"ip": None, "instance": None}, {"key_present": False},
 {"instances": []}, {"instances": [INST2]},
 {"results": {}}, {"results": {INST["id"]: {"code": 1, "err": "denied", "host": "203.0.113.10"}}},
 {"results": {INST["id"]: {"error": "SSH 连不上该实例"}}},
 {"data": "g:notify"}, {"data": "g:action:limit"}, {"data": "g:action:next"},
 {"data": "g:custom"}, {"data": "g:scope"}, {"data": "g:scope:all"},
 {"data": "g:scope:0"}, {"data": "g:scope:9"}, {"data": "g:back"},
 {"data": "g:threshold:512"}, {"data": "g:threshold:0"}, {"data": "g:apply"},
 {"data": "g:unblock"}, {"data": "g:unknown"}, {"data": ""},
 {"data": "ka:toggle:1"}, {"data": "ka:toggle:9"}, {"data": "ka:bad"},
 {"data": "ssl:del:0"}, {"data": "ssl:del:9"}, {"data": "ssl:refresh"},
 {"data": "ssl:add_cancel"}, {"data": "ssl:unknown"},
 {"text": "bad domain"}, {"text": "example.com"}, {"valid": False},
 {"domains": []}, {"checker_present": False},
 {"cfg": {"enabled": False, "configured": False, "url": "", "key_len": 0}},
 {"cfg": {"enabled": False, "configured": True, "url": "https://api.day.app", "key_present": True}},
 {"owner": {"profile": "OTHER", "region": "ap-singapore-1"}},
 {"owner": {"profile": "DEFAULT", "region": "us-ashburn-1"}},
 {"profiles": []},
 {"profiles": [{"name": "DEFAULT"}, {"name": "ACCOUNT2"}],
  "results": {"ACCOUNT2": {"error": "boom"}}},
]
cases = []
for op, base in BASE.items():
    for i, var in enumerate(VARIANTS):
        inp = copy.deepcopy(base); inp.update(copy.deepcopy(var))
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.dispatch(op, copy.deepcopy(inp))})
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
