#!/usr/bin/env python3
import json, pathlib
from batch81_pure_spec import OPS, SUPPORT, BASELINES
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

for inp in [{}, {"message": "坏了"}, {"message": "坏", "log_tail": "日志"},
            {"message": "坏", "log": ["a", "b"], "checks": {"done": True}},
            {"error": "错", "checks": "junk"}, {"message": 123}]:
    add("install_error", inp)
for inp in [{}, {"text": "hello"}, {"text": "a SECRET b", "secrets": ["SECRET"]},
            {"text": "x1y2", "secrets": ["1", "2"]},
            {"text": "keep", "secrets": ["", None, 0]},
            {"text": None, "secrets": ["a"]},
            {"text": "pw=FAKEPW end", "secrets": ["FAKEPW"]},
            {"text": "aaa", "secrets": ["a"]}]:
    add("scrub_secrets", inp)
for inp in [{}, {"lines": ["a", "b"]}, {"lines": "单行"},
            {"lines": ["x" * 9000]}, {"lines": ["y" * 8000]},
            {"lines": ["y" * 8001]}, {"lines": ["含 SECRET"], "secrets": ["SECRET"]},
            {"log": ["l1", "l2"]}, {"lines": []},
            {"lines": ["a"] * 100}]:
    add("install_log_tail", inp)
for inp in [{}, {"id": ""}, {"id": "  "},
            {"id": "i1", "host": "203.0.113.1"},
            {"id": "i1", "host": "203.0.113.1", "fixed_present": True,
             "recorded": 16789, "protected": True, "profile": "DEFAULT",
             "region": "ap-singapore-1"},
            {"id": "i1", "host": "203.0.113.1", "stored_present": True},
            {"id": "i1", "host": None, "protected": True},
            {"id": "i1", "resolve_error": "账号不存在"},
            {"id": "i1", "resolve_error": True},
            {"id": "i1", "error_stage": "resolve", "error_text": "解析坏"},
            {"id": "i1", "host_error": "超时"},
            {"id": "i1", "error_stage": "host"},
            {"id": "i1", "host": "203.0.113.2", "fixed_present": True,
             "stored_present": True, "recorded": 22, "credential_error": True},
            {"id": "i1", "host": "203.0.113.2", "stored_present": True,
             "recorded": 22, "error_stage": "credential"},
            {"id": " i2 ", "host": "h.example.com"},
            {"instance_id": "i3", "host": "203.0.113.3"}]:
    add("resolve_install_target", inp)
T = {"id": "i1", "host": "203.0.113.1", "recorded_port": 16789,
     "password_present": True, "protected": False}
for inp in [{}, {"target": T}, {"target": {**T, "protected": True}},
            {"target": {**T, "password_present": False}},
            {"target": {**T, "protected": True, "password_present": False}},
            {"host": "203.0.113.9"}, {"host": ""},
            {"target": T, "ports": [22, 16789, 22]},
            {"target": {**T, "recorded_port": None}},
            {"id": "i9", "host": "203.0.113.9", "profile": "P", "region": "r"}]:
    add("install_preview", inp)
for inp in [{}, {"configured": True, "key_present": True},
            {"configured": True}, {"key_present": True},
            {"configured": True, "key_present": True, "error": True},
            {"configured": False, "key_present": False}]:
    add("guard_pkey", inp)
for inp in [{}, {"host": "203.0.113.1"},
            {"host": "203.0.113.1", "password_present": True},
            {"host": "203.0.113.1", "guard_present": True, "recorded": 16789},
            {"host": "203.0.113.1", "guard_present": True, "password_present": True,
             "attempt_results": [{"kind": "auth"}, {"kind": "ok"}]},
            {"host": "203.0.113.1", "password_present": True,
             "attempt_results": [{"kind": "unknown", "fingerprint": "SHA256:fake",
                                  "key_type": "ssh-ed25519"}]},
            {"host": "203.0.113.1", "password_present": True,
             "attempt_results": [{"kind": "changed"}]},
            {"host": "203.0.113.1", "password_present": True,
             "attempt_results": [{"kind": "bad"}]},
            {"host": "203.0.113.1", "password_present": True,
             "attempt_results": [{"kind": "auth"}] * 2},
            {"host": "203.0.113.1", "password_present": True, "recorded": 16789,
             "attempt_results": [{"kind": "ssh", "error": "超时"},
                                 {"kind": "ok"}]},
            {"host": "203.0.113.1", "password_present": True, "id": "i1",
             "attempt_results": [{"kind": "os", "error": "拒绝"},
                                 {"kind": "timeout", "error": "慢"}]},
            {"host": "203.0.113.1", "password_present": True, "id": "i1",
             "recorded": 22, "ports": [16789],
             "attempt_results": [{"kind": "ok"}]},
            {"host": "203.0.113.1", "password_present": True, "id": "i1",
             "recorded": 22, "ports": [16789], "update_error": True,
             "attempt_results": [{"kind": "ok"}]},
            {"host": "203.0.113.1", "guard_present": True,
             "attempt_results": {"16789:guard": {"kind": "ok"}}},
            {"target": T, "guard_present": True}]:
    add("connect_install_ssh", inp)
for inp in [{}, {"command": "echo hi", "chunks": ["hi\n"]},
            {"command": "ls -la", "chunks": [[104, 105, 10]], "exit_code": 0},
            {"command": "bad cmd", "start_error": "启动坏"},
            {"command": "sleep 99", "alive": True, "timeout": 30},
            {"command": "", "alive": True},
            {"command": "x", "exit_error": True, "chunks": ["部分"]},
            {"command": "x", "code": 3, "out": "输出"},
            {"command": "x", "chunks": ["a", "b", [200, 65]]},
            {"command": "x", "error_stage": "start", "error_text": "坏"}]:
    add("exec_install_command", inp)
for inp in [{}, {"name": "vps_security_guard", "content": "fake"},
            {"name": "x.sh", "error": "不存在"},
            {"name": "x.sh", "content_present": True, "size": 42},
            {"name": "x.sh", "content": "中文内容"}]:
    add("local_support_bytes", inp)
for inp in [{}, {"load_error": True},
            {"key_present": True},
            {"key_present": True, "server": "bark.example.com", "device": "dev1",
             "rendered": {"traffic": "t", "enc": "e"}},
            {"bark": {"key_present": True, "url": "https://bark.example.com/dev1",
                      "device": "dev1"}},
            {"bark": {"key": True, "server": "s", "device_key": "d"}},
            {"key_present": True, "server": "s"},
            {"key_present": False, "server": "s", "device": "d"}]:
    add("bark_payloads", inp)
P = [{"name": "a.sh", "mode": 493, "hash": "a" * 64},
     {"name": "b.conf", "mode": 384, "hash": "b" * 64}]
for inp in [{}, {"payloads": P,
             "exec_results": [{"code": 0, "out": "a" * 64 + "  a.sh"},
                              {"code": 0, "remote_hash": "b" * 64}]},
            {"payloads": P, "exec_results": [{"code": 0, "out": "c" * 64}]},
            {"payloads": P, "exec_results": [{"code": 1, "out": ""}]},
            {"payloads": [{"name": "a.sh", "hash": "a" * 64}],
             "exec_results": [{}], "log": ["开始"]},
            {"payloads": [], "log": ["空"]},
            {"temp": "/tmp/x", "payloads": P[:1],
             "exec_results": [{"code": 0, "out": "a" * 64}]}]:
    add("upload_install_files", inp)
add("probe_command", {}); add("probe_command", {"x": 1})
FULL = "\n".join([f"{f['name']}=1" for f in SUPPORT] +
                 ["done=1", "failed=0", "cron=1"] +
                 [f"baseline:{b}=1" for b in BASELINES])
for inp in [{}, {"text": FULL}, {"text": "done=1\ncron=0"},
            {"text": "done = 1 \n failed=1\njunk line\ncron=1"},
            {"out": "vps_security_guard=1\ndone=0"},
            {"text": "\n\n"}, {"text": "done=2\ncron=yes"}]:
    add("parse_probe_output", inp)
for inp in [{}, {"code": 0, "out": FULL}, {"code": 1, "out": "坏了"},
            {"code": 3, "out": "x" * 600}, {"out": "done=1"}]:
    add("probe_install_client", inp)
CHECKS = OPS["parse_probe_output"]({"text": FULL})
for inp in [{}, {"target": T, "checks": CHECKS},
            {"target": {**T, "host": None}, "checks": CHECKS},
            {"target": {**T, "password_present": False}, "checks": CHECKS},
            {"target": T, "out": FULL},
            {"host": "203.0.113.1", "password_present": True, "port": 22,
             "checks": {"installed": False}}]:
    add("probe_install_status", inp)
for inp in [{}, {"running": True},
            {"result": {"ok": True, "host": "203.0.113.1"}},
            {"result": {"ok": False, "error": "装失败"}},
            {"running": False, "result": "junk"}]:
    add("install_security", inp)
OKR = [{"code": 0, "out": ""}] * 6
BARKP = [{"name": "bark_traffic.conf", "mode": 384}]
for inp in [{}, {"target": T, "exec_results": OKR, "checks": CHECKS,
             "bark_payloads": BARKP},
            {"target": T, "exec_results": OKR, "checks": CHECKS},
            {"target": {**T, "protected": True}, "exec_results": OKR,
             "checks": CHECKS, "bark_payloads": BARKP},
            {"target": {**T, "host": None}},
            {"target": T, "upload_error": "哈希坏"},
            {"target": T, "error_stage": "upload", "error_text": "上传坏"},
            {"target": T, "exec_results": [{"code": 1, "out": "mkdir 坏"}]},
            {"target": T, "exec_results": [{}, {"code": 2, "out": "语法坏"}]},
            {"target": T, "exec_results": [{}, {}, {"code": 1, "out": "装坏"}]},
            {"target": T, "exec_results": [{}, {}, {}, {"code": 5, "out": "dd 输出"}]},
            {"target": T, "exec_results": [{}, {}, {},
             {"code": 0, "timeout": True, "error": "超时"}]},
            {"target": T, "exec_results": [{}, {}, {}, {}, {"code": 1, "out": "删坏"}]},
            {"target": T, "exec_results": OKR,
             "checks": {**CHECKS, "done": False}},
            {"target": T, "exec_results": OKR,
             "checks": {**CHECKS, "failed": True, "cron": False}},
            {"target": T, "exec_results": OKR,
             "checks": {**CHECKS, "guard": {"vps_security_guard": False}}},
            {"target": T, "exec_results": OKR,
             "checks": {**CHECKS, "baselines": {BASELINES[0]: False}}},
            {"target": T, "exec_results": [{}, {}, {}, {"code": 0, "out": "dd ok"},
             {}, {"code": 0, "out": "guard ok"}], "probe_out": FULL,
             "bark_payloads": BARKP, "port": 22, "temp": "/tmp/mbot-security-abcd1234"},
            {"target": T, "exec_results": OKR, "checks": CHECKS,
             "secrets": ["FAKEPW"]}]:
    add("install_security_locked", inp)
add("security_install_constants", {}); add("security_install_constants", {"x": 1})

# combinatorial padding to >=170 with meaningful variations
for i in range(30):
    add("scrub_secrets", {"text": f"line{i} SECRET{i} end", "secrets": [f"SECRET{i}"]})
    add("resolve_install_target", {"id": f"i{i}", "host": f"203.0.113.{i}",
        "recorded": 16789 if i % 2 else None, "fixed_present": i % 3 == 0,
        "stored_present": i % 3 == 1, "protected": i % 5 == 0})
    add("connect_install_ssh", {"host": "203.0.113.1", "password_present": True,
        "guard_present": i % 2 == 0, "recorded": 16789 if i % 3 else None,
        "attempt_results": [{"kind": k} for k in
                            (["auth", "ok"] if i % 2 else ["ok"])]})
    add("parse_probe_output", {"text": f"done={i % 2}\ncron={1 if i % 3 else 0}\nfailed=0"})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
