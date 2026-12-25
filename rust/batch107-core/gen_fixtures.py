#!/usr/bin/env python3
import copy, json, pathlib
import batch107_pure_spec as spec
HERE = pathlib.Path(__file__).parent
PROF = {"profile": "DEFAULT", "region": "ap-singapore-1",
        "fields": {"region": "ap-singapore-1"}}
PROF2 = {"name": "ACCOUNT2", "region": "us-sanjose-1"}
BASE = {
 "handlers_menu_constants": {},
 "menu_reply": {"text": "你好", "markup": [[{"text": "取消",
                "callback_data": "x"}]], "parse": "Markdown"},
 "clear_oci_pending": {"state": {"oci_awaiting": True,
                      "oci_pending": {"kind": "oci"}, "keep": 1}},
 "oci_command": {"state": {"ua_awaiting": True, "ua_pending": {},
                 "pending_input": True}, "config_path": "~/oci_config"},
 "handle_oci_text": {"text": "[DEFAULT]\nregion=ap-singapore-1",
    "parsed": {"cloudflare": True},
    "prepared": {"profiles": [PROF], "cloudflare": True,
                 "skipped": ["ACCOUNT2"]},
    "cf_exists": False, "now": 1000, "state": {"oci_awaiting": True}},
 "oci_callback": {"query_data": "oci:confirm",
    "pending": {"kind": "oci", "profiles": [PROF], "cloudflare": True,
                "created_at": 1000},
    "now": 1100, "results": [PROF], "cf_saved": "saved",
    "added_vars": ["MBOT_COMPARTMENT_DEFAULT"],
    "state": {"oci_awaiting": True, "oci_pending": {}}},
 "handle_oci_document": {"state": {"oci_awaiting": True},
    "document": {"file_name": "oci_config.txt", "file_size": 128},
    "raw": "[DEFAULT]", "parsed": {},
    "prepared": {"profiles": [PROF]}, "now": 1000},
 "handle_oci_text_input": {"state": {"oci_awaiting": True},
    "text": "[DEFAULT]", "parsed": {},
    "prepared": {"profiles": [PROF]}, "now": 1000},
 "clear_lockout": {},
 "clearlock_command": {"result": "✅ 已重启，锁定清除。"},
 "generate_password_shape": {"length": 20, "choices": [
    {"length": 20, "has_letter": True, "has_digit": False},
    {"length": 20, "has_letter": True, "has_digit": True}]},
 "reset_admin_password": {"env": {"MBOT_ADMIN_USER": "admin"},
    "password_file": "~/.mbot-admin-password", "admin": "admin"},
 "password_expired": {"path": "~/.mbot-admin-password",
                      "mtime": 1000, "now": 2000, "ttl": 86400},
 "prune_password_file": {"expired": True},
 "discard_password_file": {},
 "read_password_once": {"expired": False, "content_present": True},
 "expire_password_job": {"data": {"path": "~/.mbot-admin-password",
                          "created": 1000}, "mtime": 1000, "now": 1003},
 "raninfo_command": {"admin": "admin"},
 "execute_reset_admin": {"info": {"file": "~/.mbot-admin-password",
                          "admin": "admin"}, "now": 1000},
 "raninfo_callback": {"query": {"id": "q1"}, "discarded": True},
 "read_version": {"content": "3.55\n"},
 "count_running": {"instances": [
    {"id": "i1", "state": "RUNNING"},
    {"id": "i2", "state": "STOPPED"},
    {"id": "i3", "lifecycle_state": "RUNNING"}]},
 "me_command": {"user": {"id": 42, "username": "vega"},
    "version": "3.55",
    "profiles": [{"label": "DEFAULT"}, {"label": "ACCOUNT2"}],
    "counts": {"DEFAULT": 2, "ACCOUNT2": {"running": 1}}},
 "admin_keyboard": {},
 "menu_confirm_keyboard": {"data": "admin:confirm-web", "text": "确认重启"},
 "admin_command": {},
 "admin_callback": {"data": "admin:status", "version": "3.55",
                    "web_state": "active", "bot_state": "active"},
}
VARIANTS = [
 {},
 {"error_stage": "value", "error": "bad value"},
 {"error_stage": "os", "error": "io failed"},
 {"error_stage": "cf", "error": "cf failed"},
 {"error_stage": "compartments", "error": "env failed"},
 {"error_stage": "runtime", "error": "restart failed"},
 {"error_stage": "notify", "error": "notify failed"},
 {"error_stage": "restart", "error": "restart failed"},
 {"error_stage": "decode", "error": "not utf8"},
 {"error_stage": "other", "error": "other failed"},
 {"error_stage": "file_not_found", "error": "missing"},
 {"error_stage": "job", "error": "job failed"},
 {"error_stage": "unlink_os", "error": "unlink failed"},
 {"state": {}}, {"state": {"oci_awaiting": True}},
 {"state": {"ua_awaiting": True, "oci_awaiting": True}},
 {"state": {"pending_input": True, "oci_awaiting": True}},
 {"state": {"bind_domain_zone": "example.com", "oci_awaiting": True}},
 {"text": ""}, {"text": None}, {"text": "x" * 70000},
 {"now": 0}, {"now": 100000}, {"now": None},
 {"cf_exists": True}, {"cloudflare": True},
 {"parsed": {"error": "parse boom"}},
 {"prepared": {"error": "prepare boom"}},
 {"prepared": {"profiles": [], "cloudflare": False,
               "skipped": [{"profile": "OLD", "reason": "exists"}]}},
 {"prepared": {"profiles": [PROF, PROF2], "skipped": []}},
 {"pending": None}, {"pending": {}},
 {"pending": {"profiles": [], "cloudflare": False, "created_at": 0}},
 {"pending": {"profiles": [PROF], "cloudflare": False,
              "created_at": "1000"}},
 {"query_data": "oci:nope"}, {"data": "admin:version"},
 {"data": "admin:restart-web"}, {"data": "admin:confirm-web"},
 {"data": "admin:restart-bot"}, {"data": "admin:confirm-bot"},
 {"data": "admin:unknown"}, {"data": ""},
 {"document": None},
 {"document": {"file_name": "evil.exe", "file_size": 10}},
 {"document": {"file_name": "a.INI", "file_size": 70000}},
 {"raw": "y" * 70000}, {"raw_len": 70000}, {"raw": None},
 {"expired": True}, {"expired": False},
 {"content_present": False}, {"content": ""}, {"content": " 3.55 "},
 {"mtime": None}, {"mtime": 0, "now": 999999}, {"ttl": 10},
 {"length": 0}, {"length": 32}, {"choices": []},
 {"admin": ""}, {"admin": "root-admin"}, {"callback": "confirm:x:1"},
 {"query": None}, {"discarded": False},
 {"version": ""}, {"version": "未知"},
 {"web_state": "", "bot_state": None},
 {"user": {"id": None, "username": ""}},
 {"profiles": [], "counts": {}},
 {"counts": {"DEFAULT": {"error": "boom"}, "ACCOUNT2": 0}},
 {"instances": []},
 {"instances": [{"state": "running"}, {"lifecycle-state": "RUNNING"}]},
 {"markup": None, "parse": None},
 {"config_path": ""}, {"password_file": ""},
 {"env": {}}, {"info": {}}, {"result": ""},
 {"results": [], "cf_saved": "exists", "added_vars": {"B_VAR": "1",
                                                      "A_VAR": "2"}},
 {"added_vars": []},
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
            inp.update(copy.deepcopy(VARIANTS[(i + 13) % len(VARIANTS)]))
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
