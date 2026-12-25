#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch78_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch78-core"
random.seed(78)
I1 = {"id": "i1", "name": "AMD_1", "state": "RUNNING",
      "shape": "VM.Standard.E2.1.Micro",
      "config": {"ocpus": 1, "memoryInGBs": 1}}
I2 = {"id": "i2", "displayName": "ARM_1", "lifecycleState": "STOPPED",
      "shape": "VM.Standard.A1.Flex", "config": {"ocpus": 2,
                                                 "memory_gb": 12}}
I3 = {"id": "i3", "name": "old", "state": "TERMINATED"}


def gen(op):
    r = random.choice
    return {
        "id": r(["i1", "i2", None]),
        "profile": r(["DEFAULT", "ACCOUNT2", None]),
        "default": r(["DEFAULT", None]),
        "region": r(["ap-singapore-1", None]),
        "cli_region": r(["ap-singapore-1", None]),
        "state": r(["all", "running", "ALL", "", None]),
        "refresh": r([True, False, None]),
        "now": r([1000, 2000, None]),
        "instances": r([[I1, I2], [I1], [I3], [], None]),
        "raw": r([[I1, I2, I3], [I1], [], None]),
        "ips": r([["203.0.113.1", "203.0.113.2"], ["203.0.113.1"],
                  [None], [], None]),
        "fallback_ips": r([["203.0.113.7"], [], None]),
        "ip_map": r([{"i1": "203.0.113.1", "i2": "203.0.113.2"},
                     {}, None]),
        "ip_error": r([True, False, None]),
        "ip": r(["203.0.113.1", None]),
        "public_ip": r(["203.0.113.1", None]),
        "cpu_models": r([{"i1": {"model": "EPYC"}},
                         {"i2": {"error": "ssh fail"}}, {}, None]),
        "os_versions": r([{"i1": {"version": "Debian 13"}},
                          {"i1": "Debian 13"}, {}, None]),
        "models": r([{"i1": {"model": "EPYC"}, "i2": {}}, {}, None]),
        "watchdog": r([True, False, {"i1": True}, None]),
        "watchdog_map": r([{"i1": True}, {}, None]),
        "ssh_port": r([16789, {"i1": 16789}, None]),
        "port_map": r([{"i1": 16789}, {}, None]),
        "port": r([16789, None]),
        "error": r([True, False, None]),
        "in_flight": r([["i1"], [], None]),
        "last_attempt": r([{"i1": 970}, {"i1": 100}, 990, None]),
        "need_cpu": r([True, False, None]),
        "need_os": r([True, False, None]),
        "cache": r([[{"key": ["DEFAULT", "ap-singapore-1", "running"],
                      "expires": 2000,
                      "payload": {"ok": True, "instances":
                                  [{"id": "i1"}]}}], [], None]),
        "bark_chat": r(["c1", "", None]),
        "allowed": r([["c2"], [], None]),
        "chat": r(["c1", "", None]),
        "token_present": r([True, False, None]),
        "password_present": r([True, False, None]),
        "old": r(["203.0.113.1", None]),
        "new": r(["203.0.113.9", None]),
        "attempts": r([1, 3, None]),
        "prefix": r(["203.0.113.", None]),
        "detail": r([{"displayName": "AMD_1"}, {"data": I1}, I1,
                     {}, None]),
        "detail_error": r([True, False, None]),
        "lang": r(["zh", "en", None]),
        "lang_error": r([True, False, None]),
        "title": r(["T", None]),
        "body": {
            "action": r(["start", "stop", "restart", "terminate",
                         "bogus", None]),
            "ids": r([["i1"], ["i1", "i2"], [], None]),
            "confirm": r([True, False, None]),
            "confirm_name": r(["AMD_1", "x", "", None]),
            "confirm_names": r([{"i1": "AMD_1", "i2": "ARM_1"},
                                {"i1": "x"}, {}, None]),
            "name": r([" AMD_2 ", "", None]),
            "password_present": r([True, False, None]),
            "preserve_boot_volume": r([True, False, None]),
            "preserve": r([True, False, None]),
        },
        "action": r(["start", "terminate", None]),
        "action_name": r(["start", "stop", "terminate", None]),
        "kind": r(["restart", None]),
        "name": r(["AMD_2", None]),
        "current_name": r(["AMD_1", None]),
        "current": r([I1, {"data": I1}, {}, None]),
        "current_names": r([{"i1": "AMD_1", "i2": "ARM_1"}, {}, None]),
        "result": r([{"succeeded": ["i1"], "failed": []},
                     {"telegram": True, "bark": False},
                     {"updated": ["a.example.com"], "failed": []},
                     {"updated": [],
                      "failed": [{"name": "a.example.com",
                                  "error": "boom"}]}, {}, None]),
        "data": r([{"data": I1}, I1, {}, None]),
        "inst": r([I1, I2, {}, None]),
        "instance": r([I1, None]),
        "cpu_model": r(["EPYC", None]),
        "os_version": r(["Debian 13", None]),
        "cpu_error": r(["ssh fail", None]),
        "labels": r([{"team": "a"}, {}, None]),
        "extras": r([{"privateIp": "10.0.0.1"}, None]),
        "ad": r(["ad1", None]),
        "vnics": r([[{"isPrimary": True, "privateIp": "10.0.0.1"}],
                    [{"private_ip": "10.0.0.9"}], [], None]),
        "vnics_error": r([True, False, None]),
        "ipv6s": r([[{"ip-address": "2001:db8::1"}], [], None]),
        "ipv6_error": r([True, False, None]),
        "attachments": r([[{"instanceId": "i1", "state": "ATTACHED",
                            "volumeId": "v1"}], [], None]),
        "attachments_error": r([True, False, None]),
        "volume": r([{"id": "v1", "sizeInGBs": 47, "vpusPerGB": 10,
                      "lifecycleState": "AVAILABLE"}, {}, None]),
        "volume_error": r([True, False, None]),
        "connection": r([{"id": "c1"}, None]),
        "task_id": r(["t1", None]),
        "tasks": r([[{"id": "t1", "kind": "change-ip",
                      "status": "running", "detail": "i1",
                      "label": "换 IP"}], [], None]),
        "error_stage": r([None, "value", "oci", "other", "protected",
                          "conflict", "os", "detail", "lang",
                          "resolve_value"]),
        "error_text": r([None, "", "boom"]),
    }


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)],
                           input=json.dumps(
                               {"schema_version": 1, "op": op,
                                "input": inp}, ensure_ascii=False),
                           capture_output=True, text=True, timeout=30)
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
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
