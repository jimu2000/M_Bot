#!/usr/bin/env python3
import copy, json, pathlib
import batch91_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "ARM_2026-01-01",
        "state": "RUNNING", "shape": "VM.Standard.A1.Flex",
        "public_ip": "203.0.113.10", "gfw_status": "healthy",
        "gfw_detail": "ok", "gfw_at": "2026-01-02T03:04:05Z"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "AMD_2026-01-02",
         "state": "STOPPED", "shape": "VM.Standard.E2.1.Micro",
         "public_ip": "203.0.113.11"}
BARK = {"enabled": True, "configured": True, "url": "https://api.day.app/push",
        "key_len": 32, "chat": 42}
GFW = {"key_present": True, "configured": True,
       "enabled": {INST["id"]: True}, "profile": "DEFAULT",
       "region": "ap-singapore-1"}
BASE = {
 "bark_command": {"cfg": BARK},
 "bark_callback": {"data": "bark:toggle", "cfg": BARK, "chat": 42, "user": "admin"},
 "bark_url_input": {"text": "https://api.day.app/new", "cfg": BARK, "chat": 42},
 "bark_key_input": {"text_len": 32, "cfg": BARK, "chat": 42},
 "gfw_line": {"cfg": GFW, "instance": INST},
 "fmt_gfw": {"cfg": GFW, "instances": [INST, INST2]},
 "autoip_handler": {"cfg": GFW, "instances": [INST, INST2]},
 "gfw_notify_chat": {"bark_chat": 42, "monitor_chat": 43, "allowed": [44]},
 "gfw_thread": {"results": [
   {"name": "ARM_2026-01-01", "status": "healthy", "ip": "203.0.113.10"},
   {"name": "AMD_2026-01-02", "status": "recovered", "changes": ["换 IP"],
    "ip": "203.0.113.12"},
   {"id": "ocid1.instance.oc1..aaaaaaa3", "status": "exhausted", "detail": "无可用 IP"}]},
 "gfw_callback": {"data": "autoip:toggle:0", "cfg": GFW, "chat": 42,
   "instances": [INST, INST2], "profile": "DEFAULT", "region": "ap-singapore-1"},
 "gfw_key_input": {"text": "synthetic-gfw-key", "cfg": {}, "instances": [INST]},
 "gfw_job": {"cfg": GFW, "chat": 42},
 "mfa_handler": {"devices": [
   {"id": "ocid1.mfa.oc1..aaaaaaa1", "user_name": "api_user",
    "state": "ACTIVE", "created": "2026-01-01T00:00:00Z"}]},
 "batch_text": {"selected": [0, 2]},
 "batch_handler": {"instances": [INST, INST2]},
 "batch_toggle": {"data": "batch:toggle:1", "instances": [INST, INST2],
   "selected": [0], "query": {"message": True}},
 "batch_next": {"instances": [INST, INST2], "selected": [0, 1]},
 "batch_action": {"data": "batch:action:terminate", "instances": [INST, INST2],
   "selected": [1, 0]},
 "batch_result": {"verb": "删除", "result": {
   "succeeded": [INST], "failed": [dict(INST2, error="boom")]}},
 "rename_handler": {"idx": 0, "inst": INST},
 "dd_start_handler": {"idx": 0, "inst": INST, "password_present": True,
   "task": {"id": "task-1"}},
 "dd_prompt": {"idx": 0, "inst": INST},
 "console_handler": {"idx": 0, "inst": INST,
   "console": {"command": "ssh -o ProxyCommand=synthetic console@example.com",
               "state": "ACTIVE", "fingerprint": "aa:bb:cc"}},
 "fmt_console": {"name": "ARM_2026-01-01",
   "console": {"connection": "ssh synthetic@example.com", "state": "ACTIVE"}},
 "reauth_input": {"pending": {"action": "deluser:2", "created": 1000, "attempts": 0},
   "now": 1100, "hash_configured": True, "valid": True,
   "password_present": True, "user": "admin"},
}
VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "value", "error_text": "bad value"},
 {"error_stage": "protected", "error_text": "protected"},
 {"error_stage": "conflict", "error_text": "busy"},
 {"denied": True}, {"denied": "❌ 无权限（合成）"},
 {"cfg": {}}, {"cfg": dict(BARK, enabled=False)},
 {"cfg": dict(BARK, configured=False, url="", key_len=0)},
 {"cfg": dict(GFW, enabled={})}, {"cfg": dict(GFW, configured=False, key_present=False)},
 {"chat": None}, {"user": None}, {"qr_present": True}, {"qr_present": True, "photo_error": "x"},
 {"save_error": True, "error_text": "disk full"},
 {"data": "bark:url"}, {"data": "bark:key"}, {"data": "bark:genkey"},
 {"data": "bark:genkey:go"}, {"data": "bark:cancel"}, {"data": "bark:cancel_input"},
 {"data": "bark:test"}, {"data": "bark:test", "test_result": {"ok": False, "error": "timeout"}},
 {"data": "bark:unknown"}, {"data": ""},
 {"text": "ftp://example.com"}, {"text": " http://example.com/x "}, {"text": ""},
 {"text_len": 31}, {"text_len": 0}, {"text": "x" * 32},
 {"instances": []}, {"instances": [INST2]},
 {"instance": INST2}, {"instance": dict(INST, gfw_status="error", gfw_detail="timeout")},
 {"instance": dict(INST, gfw_status="weird", gfw_at="")},
 {"results": []},
 {"results": [{"status": "unknown"}, {"name": "x", "status": "skipped", "detail": "off"}]},
 {"data": "autoip:key"}, {"data": "autoip:cancel_input"}, {"data": "autoip:check"},
 {"data": "autoip:toggle:9"}, {"data": "autoip:unknown"},
 {"configured": False}, {"text": "short"}, {"text": "has space key"}, {"valid": False},
 {"bark_chat": None, "monitor_chat": None, "daily_chat": 45},
 {"bark_chat": None, "monitor_chat": None, "daily_chat": None},
 {"devices": []},
 {"selected": []}, {"selected": [9]}, {"selected": {"0": True, "1": False}},
 {"data": "batch:toggle:0"}, {"data": "batch:toggle:9"},
 {"query": None}, {"edit_error": True},
 {"data": "batch:action:start"}, {"data": "batch:action:stop"},
 {"data": "batch:action:restart"}, {"data": "batch:action:unknown"},
 {"verb": None, "action": "start"}, {"result": {}},
 {"result": {"succeeded": ["a"], "failed": ["b"]}},
 {"inst": None}, {"idx": 3},
 {"password_present": False}, {"task": {}},
 {"console": {}}, {"lang": "en"},
 {"pending": None}, {"pending": {}}, {"now": 2000},
 {"hash_configured": False}, {"valid": False},
 {"pending": {"action": "deluser:2", "created": 1000, "attempts": 2}, "valid": False},
 {"pending": {"action": "x", "idx": 5, "created": 1000, "attempts": 1}, "valid": False},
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
