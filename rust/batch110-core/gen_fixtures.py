#!/usr/bin/env python3
import copy, json, pathlib
import batch110_pure_spec as spec
HERE = pathlib.Path(__file__).parent
DATA = {"i1": {"model": "AMD EPYC 7763", "checked_at": "2026-12-25T00:00:00"},
        "i2": {"error": "ssh timeout", "checked_at": "2026-12-25T00:00:00"},
        "i3": {"model": "Ampere Altra"}}
CACHE = {"at": 999, "data": DATA, "path": "cpu_models.json"}
HOST = {"host": "203.0.113.10", "port": 16789, "id": "i1",
        "username": "root", "key_present": True, "auto_trust": True}
MARKUP = {"inline_keyboard": [[{"text": "实例", "callback_data": "o:instances"}],
                              [{"text": "返回", "callback_data": "o:menu"}]]}
STATE = {"live": {"42": 100}, "chat_id": 42}
BASE = {
 "parse_cpu_model": {"text": "model name : AMD EPYC 7763 64-Core Processor"},
 "cpu_cache_invalidate": {"cache": CACHE},
 "cpu_cache_load": {"cache": CACHE, "now": 1000, "data": DATA,
                    "path": "cpu_models.json"},
 "cpu_cached_entry": {"data": DATA, "id": "i1"},
 "cpu_save_model": {"data": DATA, "id": "i9", "model": "Intel Xeon Platinum 8480+",
                    "now_iso": "2026-12-25T01:00:00"},
 "cpu_delete_entry": {"data": DATA, "id": "i2"},
 "cpu_prune_stale": {"data": DATA, "keep": ["i1", "i3"]},
 "host_for_ip": {"ip": "203.0.113.10", "id": "i1", "key_present": True,
                 "port": 16789, "user": "root"},
 "cpu_labels": {"lang": "zh"},
 "fetch_cpu_model": {"host": HOST,
                     "result": {"code": 0,
                                "stdout": "model name : Ampere Altra Max",
                                "stderr": ""}},
 "cpu_cached_error": {"data": DATA, "id": "i2"},
 "cpu_save_error": {"data": DATA, "id": "i9", "error": "ssh refused",
                    "now_iso": "2026-12-25T01:00:00"},
 "get_cpu_model": {"data": DATA, "id": "i1", "host": HOST,
                   "result": {"code": 0, "stdout": "model name : AMD EPYC 7763"}},
 "guard_default_path": {"data_dir": "/data/mbot"},
 "guard_configured": {"path": "/data/mbot/.ssh/mbot_guard", "is_file": True},
 "guard_label": {"configured": True, "lang": "zh"},
 "guard_tighten": {"path": "/data/mbot/.ssh/mbot_guard", "pub_exists": True},
 "guard_ensure": {"path": "/data/mbot/.ssh/mbot_guard", "exists": False,
                  "keygen_present": True},
 "ipv6_constants": {},
 "detect_sysctl": {"result": {"code": 0, "stdout": "/sbin/sysctl\n"}},
 "ipv6_set_command": {"sysctl": "/sbin/sysctl", "value": 1},
 "ipv6_read_command": {"sysctl": "/sbin/sysctl"},
 "parse_ipv6_disabled": {"output": "1\n"},
 "parse_global_ipv6": {"output": "inet6 fe80::1/64 scope link\n"
                                 "inet6 2001:db8::10/64 scope global"},
 "probe_ipv6_disabled": {"result": {"code": 0, "stdout": "1"}},
 "disable_ipv6": {"sysctl": "/sbin/sysctl",
                  "result": {"code": 0, "stdout": "", "stderr": ""},
                  "probe": True},
 "enable_ipv6": {"sysctl": "/sbin/sysctl", "ifaces": ["eth0"],
                 "result": {"code": 0, "stdout": "", "stderr": ""},
                 "poll_results": [{"code": 0, "stdout": "inet6 fe80::1/64 scope link"},
                                  {"code": 0, "stdout": "inet6 2001:db8::10/64 scope global"}],
                 "wait": 10, "poll": 1},
 "markup_equal": {"old": MARKUP, "new": MARKUP},
 "safe_edit_message": {"message": {"message_id": 100, "chat_id": 42,
                                   "text": "旧菜单", "markup": MARKUP},
                       "text": "新菜单", "markup": MARKUP},
 "delete_message_safe": {"chat_id": 42, "id": 100},
 "delete_live_message": {"state": STATE, "chat_id": 42, "except_id": 101},
 "forget_live_message": {"state": STATE, "chat_id": 42},
 "menu_reply": {"state": STATE,
                "query": {"id": "q1", "message": {"message_id": 100}},
                "message": {"message_id": 100, "chat_id": 42},
                "chat_id": 42, "text": "菜单", "markup": MARKUP,
                "sent_id": 101},
 "ssh_keygen": {"which": "/usr/bin/ssh-keygen", "public_present": True,
                "private_present": True},
 "validate_pasted_key": {"text": "ssh-ed25519 AAAAC3Synthetic mbot"},
 "backup_watch_thread": {"state": "AVAILABLE", "max_seconds": 1800},
 "start_backup_watch": {"token_present": True, "chat_id": 42, "id": "b1"},
}
VARIANTS = [
 {},
 {"error_stage": "run", "error": "run boom"},
 {"error_stage": "read", "error": "read boom"},
 {"error_stage": "write", "error": "write boom"},
 {"error_stage": "keygen", "error": "keygen boom"},
 {"error_stage": "timeout", "error": "timed out"},
 {"error_stage": "called", "error": "called boom"},
 {"error_stage": "not_modified", "error": "not modified"},
 {"error_stage": "not_found", "error": "not found"},
 {"error_stage": "other", "error": "other boom"},
 {"error_stage": "exists", "error": "exists"},
 {"error_stage": "os", "error": "os boom"},
 {"error_stage": "value", "error": "bad value"},
 {"text": ""}, {"text": "Model name: Intel(R) Xeon(R) Platinum 8480+ CPU @ 2.00GHz"},
 {"text": "cpu: Ampere Altra Max 128-Core"},
 {"text": "Neoverse-N1"}, {"text": "ARM Neoverse-N1 processor"},
 {"text": "Some Very Long Processor Name That Keeps Going And Going On"},
 {"text": "-----BEGIN OPENSSH PRIVATE KEY-----"},
 {"text": "onlyone"}, {"text": "  \nmodel name: AMD EPYC 9654"},
 {"now": 1003}, {"now": 1010}, {"now": 500},
 {"cache": {"at": 0, "data": {}, "path": None}},
 {"cache": {"at": 999, "data": DATA, "path": "other.json"}},
 {"data": {}}, {"data": None}, {"data": {"i1": "AMD EPYC 7763"}},
 {"id": "i2"}, {"id": "nope"}, {"id": ""}, {"id": None},
 {"model": ""}, {"model": "  Ampere Altra  "},
 {"keep": []}, {"keep": ["i1", "i2", "i3"]}, {"keep": ["nope"]},
 {"ip": ""}, {"ip": " 198.51.100.9 "}, {"key_present": False},
 {"recorded": 22022}, {"recorded": {"port": 22023}},
 {"port": 22}, {"port": "2222"}, {"user": "ubuntu"}, {"user": ""},
 {"lang": "en"}, {"lang": "fr"},
 {"host": None}, {"host": {}},
 {"result": {"code": 1, "stdout": "", "stderr": "ssh: connect failed\nmore"}},
 {"result": {"code": 0, "stdout": "", "stderr": ""}},
 {"result": {"code": 0, "stdout": "model name: Intel Xeon Gold 6338"}},
 {"result": "model name: AMD EPYC 7543"},
 {"force": True}, {"force": True, "id": "i2"},
 {"error": ""}, {"error": "x" * 400},
 {"data_dir": ""}, {"data_dir": "/data/mbot/"},
 {"path": ""}, {"path": "~/.ssh/mbot_guard", "home": "/root"},
 {"is_file": False}, {"configured": False},
 {"pub_exists": False},
 {"exists": True}, {"keygen_present": False}, {"which": ""},
 {"which": None}, {"env": {"MBOT_GUARD_KEY": "/preset/key"}},
 {"stage_results": {"keygen": {"code": 1, "stderr": "keygen stderr tail"}}},
 {"link_error": "exists"}, {"link_error": "permission denied"},
 {"result": {"code": 0, "stdout": "sysctl"}},
 {"result": {"code": 0, "stdout": "/usr/sbin/sysctl"}},
 {"result": {"code": 1, "stdout": "/sbin/sysctl"}},
 {"sysctl": ""}, {"sysctl": "sysctl"}, {"value": 0}, {"value": True},
 {"value": "1"}, {"value": "yes"},
 {"output": "0"}, {"output": " 1 "}, {"output": "2"}, {"output": ""},
 {"output": "inet6 fe80::1/64 scope link"},
 {"output": "inet6 2001:db8::99 scope global dynamic"},
 {"probe": False}, {"probe": None},
 {"probe_result": {"code": 0, "stdout": "0"}},
 {"ifaces": []}, {"ifaces": ["eth0", "lo"]},
 {"poll_results": []},
 {"poll_results": [{"code": 0, "stdout": "inet6 fe80::1/64 scope link"}]},
 {"poll_results": ["inet6 2001:db8::5/64 scope global"]},
 {"wait": 0}, {"wait": 2, "poll": 1}, {"poll": 0}, {"poll": "0.5"},
 {"old": None}, {"new": None}, {"old": None, "new": None},
 {"new": {"inline_keyboard": []}},
 {"new": [[{"text": "实例", "callback_data": "o:instances"}]]},
 {"markup": None}, {"markup": []},
 {"message": {"message_id": 100, "chat_id": 42, "text": "新菜单",
              "markup": MARKUP}},
 {"message": None}, {"chat_id": None}, {"id": None},
 {"state": {}}, {"state": {"live_message_id": 100, "chat_id": 42}},
 {"except_id": 100}, {"except_id": None},
 {"query": None}, {"query": {"id": "q2"}},
 {"message_gone": True}, {"sent_id": 100}, {"sent_id": None},
 {"public_present": False, "private_present": False},
 {"public_key": "ssh-ed25519 AAAACustomSynthetic host"},
 {"state": "FAILED"}, {"state": {"lifecycle_state": "AVAILABLE"}},
 {"state": ""}, {"max_seconds": 600}, {"max_seconds": 0},
 {"token_present": False}, {"chat_id": None}, {"id": ""},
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
