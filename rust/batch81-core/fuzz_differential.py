#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch81_pure_spec import OPS, SUPPORT, BASELINES
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch81-core"
random.seed(81)
FULL = "\n".join([f"{f['name']}=1" for f in SUPPORT] +
                 ["done=1", "failed=0", "cron=1"] +
                 [f"baseline:{b}=1" for b in BASELINES])
CHECKS = OPS["parse_probe_output"]({"text": FULL})

def gen(op):
    r = random.choice
    return {
        "id": r(["i1", "instance-1234", "", None]),
        "profile": r(["DEFAULT", None]), "region": r(["ap-singapore-1", None]),
        "message": r(["坏了", "", None]), "error": r(["错", True, None]),
        "text": r(["a SECRET b", "done=1\ncron=1", FULL, "", None]),
        "secrets": r([["SECRET"], [], ["FAKEPW"], None]),
        "lines": r([["a", "b"], ["x" * 9000], [], None]),
        "log": r([["开始"], [], None]), "log_tail": r(["日志", None]),
        "checks": r([CHECKS, {**CHECKS, "done": False}, {}, None]),
        "resolve_error": r(["账号不存在", True, None]),
        "host_error": r(["超时", None]), "credential_error": r([True, None]),
        "error_stage": r(["resolve", "host", "credential", "start",
                          "upload", "exec", None]),
        "error_text": r(["坏", "", None]),
        "host": r(["203.0.113.1", "", None]),
        "fixed_present": r([True, False, None]),
        "stored_present": r([True, False, None]),
        "recorded": r([16789, 22, None]), "protected": r([True, False, None]),
        "target": r([{"id": "i1", "host": "203.0.113.1", "recorded_port": 16789,
                      "password_present": True, "protected": False},
                     {"host": None}, {}, None]),
        "ports": r([[16789, 22], [22], [], None]),
        "configured": r([True, False, None]),
        "key_present": r([True, False, None]),
        "guard_present": r([True, False, None]),
        "password_present": r([True, False, None]),
        "attempt_results": r([[{"kind": "ok"}], [{"kind": "auth"}, {"kind": "ok"}],
                              [{"kind": "unknown"}], [{"kind": "bad"}],
                              [{"kind": "ssh", "error": "超时"}, {"kind": "ok"}],
                              [{"kind": "auth"}] * 4, None]),
        "update_error": r([True, None]),
        "command": r(["echo hi", "sleep 9", "", None]),
        "timeout": r([30, 120, None]),
        "start_error": r(["启动坏", None]),
        "chunks": r([["hi\n"], [[104, 105]], [], None]),
        "alive": r([True, False, None]),
        "exit_code": r([0, 1, None]), "exit_error": r([True, None]),
        "code": r([0, 1, 3, None]), "out": r([FULL, "输出", "", None]),
        "name": r(["vps_security_guard", "x.sh", None]),
        "content": r(["fake", "", None]),
        "content_present": r([True, None]), "size": r([42, None]),
        "bark": r([{"key_present": True, "server": "s", "device": "d"}, {}, None]),
        "load_error": r([True, None]),
        "server": r(["bark.example.com", None]), "device": r(["dev1", None]),
        "url": r(["https://bark.example.com/dev1", None]),
        "rendered": r([{"traffic": "t", "enc": "e"}, {}, None]),
        "temp": r(["/tmp/mbot-security-abcd1234", None]),
        "payloads": r([[{"name": "a.sh", "hash": "a" * 64}], [], None]),
        "exec_results": r([[{"code": 0, "out": "a" * 64}],
                           [{"code": 0, "out": ""}] * 6,
                           [{"code": 1, "out": "坏"}], [], None]),
        "port": r([16789, 22, None]),
        "running": r([True, False, None]),
        "result": r([{"ok": True}, {"ok": False, "error": "坏"}, None]),
        "bark_payloads": r([[{"name": "bark_traffic.conf", "mode": 384}], [], None]),
        "upload_error": r(["哈希坏", None]),
        "script": r(["dd_security.sh", None]),
        "probe_out": r([FULL, "", None]),
    }

fails = 0
ops = list(OPS)
for i in range(100):
    for op in ops:
        inp = gen(op)
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, json.dumps(inp, ensure_ascii=False)[:300],
                  p.stdout.strip()[:300], "expected",
                  json.dumps(expected, ensure_ascii=False)[:300])
            if fails > 5:
                sys.exit(1)
print(f"{100 * len(ops) - fails}/{100 * len(ops)} passed")
sys.exit(1 if fails else 0)
