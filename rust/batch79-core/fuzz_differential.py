#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch79_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch79-core"
random.seed(79)

def gen(op):
    r = random.choice
    return {
        "id": r(["i1", "i2", None]),
        "profile": r(["DEFAULT", None]), "region": r(["ap-singapore-1", None]),
        "cli_region": r(["us-sanjose-1", None]),
        "config_region": r(["eu-frankfurt-1", None]),
        "body": {"confirm": r([True, False, None]),
                 "prefix": r(["203.0.113.", " bad ", "", None]),
                 "max_attempts": r([10, 5, None]),
                 "ocpus": r([1, 2, 0, 2.5, None]),
                 "memory_gb": r([6, 12, 0, None])},
        "prefix_error": r([True, False, "前缀坏", None]),
        "running": r([True, False, None]),
        "task_id": r(["t1", None]),
        "old_ip": r(["203.0.113.1", None]),
        "old_lifetime": r(["EPHEMERAL", "RESERVED", None]),
        "result": r([{"new": "198.51.100.9", "attempts": 3,
                      "matched": True, "released": True},
                     {"new_ip": "198.51.100.9", "stopped": True},
                     {"cancelled": True}, {}, "198.51.100.9", None,
                     {"segments": ["203.0.113.0/24"], "source": "cache",
                      "updated": "2026-01-01", "status": "ok"}]),
        "dns_sync": r([{"updated": ["a.example.com"], "failed": []}, None]),
        "error_stage": r(["value", "oci", "runtime", "toggle", None]),
        "error_text": r(["坏了", "", None]),
        "record_status": r(["cancelled", "recorded", None]),
        "segments": r([["203.0.113.0/24"], [], None]),
        "stored_present": r([True, False, None]),
        "stored_error": r([True, False, None]),
        "fixed_present": r([True, False, None]),
        "host": "203.0.113.1", "ip": r(["203.0.113.1", None]),
        "command": "id", "timeout": r([30, 5, None]),
        "key_present": r([True, False, None]),
        "key": r([True, False, None]),
        "key_exists": r([True, False, None]),
        "password_present": r([True, False, None]),
        "pinned": r(["SHA256:abc", None]),
        "recorded": r(["SHA256:rec", None]),
        "recorded_error": r([True, False, None]),
        "ports": r([[16789], [16789, 22], [], None]),
        "known_hosts": r(["/tmp/kh", None]),
        "attempt_results": r([
            [{"kind": "ok", "code": 0, "out": "x", "err": ""}],
            [{"kind": "auth"}, {"kind": "ok", "out": "y"}],
            [{"kind": "ssh", "sanitized": "timeout"},
             {"kind": "ok", "out": "z"}],
            [{"kind": "unknown", "sanitized": "u"}],
            [{"kind": "badhost", "fingerprint": "SHA256:n"}],
            [{"kind": "os", "sanitized": "r", "command_sent": True}],
            [], None]),
        "created": r([{"ip-address": "2001:db8::1"}, "2001:db8::2",
                      True, False, None]),
        "vnic": r(["v1", None]),
        "ipv6s": r([[], [{"ip-address": "2001:db8::1"}], ["2001:db8::2"],
                    None]),
        "public_ip": r(["203.0.113.1", None]),
        "report": r([{"ok": True, "address": "2001:db8::1",
                      "created": True},
                     {"ok": False, "error": "无前缀"}, {"fixed": []},
                     {}, None]),
        "address": r(["2001:db8::3", None]),
        "detail": r([{"shape": "VM.Standard.A1.Flex"},
                     {"shape": "VM.Standard.E2.1.Micro"},
                     {"data": {"shape": "VM.Standard3.Flex"}}, {}, None]),
        "cap_error": r(["配额不足", True, None]),
    }

fails = 0
total = 0
for op in OPS:
    for _ in range(100):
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
            if fails <= 5:
                print("FAIL", op, json.dumps(inp, ensure_ascii=False),
                      p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
