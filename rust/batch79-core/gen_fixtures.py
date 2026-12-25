#!/usr/bin/env python3
import json, pathlib
from batch79_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

B = {"confirm": True}
for inp in [
        {"id": "i1", "body": B, "old_ip": "203.0.113.1",
         "result": {"new": "203.0.113.9", "attempts": 3, "matched": True,
                    "released": True}},
        {"id": "i1", "body": {"confirm": True, "prefix": "203.0.113."},
         "old_ip": "203.0.113.1", "result": "203.0.113.9"},
        {"id": "i1", "body": {"confirm": True, "prefix": " 203.0.113. ",
                              "max_attempts": 5},
         "old_ip": "203.0.113.1", "old_lifetime": "RESERVED",
         "result": {"new_ip": "203.0.113.9", "note": "备注"},
         "dns_sync": {"updated": ["a.example.com"], "failed": []}},
        {"id": "i1", "body": {}, "old_ip": "203.0.113.1"},
        {"id": "i1", "body": {"confirm": True, "prefix": "bad"},
         "prefix_error": True},
        {"id": "i1", "body": {"confirm": True, "prefix": "bad"},
         "prefix_error": "前缀格式不对"},
        {"id": "i1", "body": B, "running": True},
        {"id": "i1", "body": B, "old_ip": "203.0.113.1",
         "error_stage": "value", "error_text": "参数坏"},
        {"id": "i1", "body": B, "old_ip": "203.0.113.1",
         "error_stage": "oci", "error_text": "oci 坏"},
        {"id": "i1", "body": B, "error_stage": "runtime",
         "error_text": "运行时坏", "record_status": "cancelled"},
        {"id": "i1", "body": B, "old_ip": "203.0.113.1",
         "result": {"new": "203.0.113.9", "stopped": True}},
        {"id": "i1", "body": B, "old_ip": "203.0.113.1",
         "result": {"cancelled": True, "attempts": 2}},
        {"id": "i1", "body": B, "result": {}},
        {"id": "i1", "body": B, "result": None, "task_id": "t9"},
        {"id": "i1", "body": {"confirm": True, "prefix": "198.51.100."},
         "old_ip": "203.0.113.1",
         "result": {"new": "198.51.100.9", "matched": False}},
        {}]:
    add("change_ip_route", inp)
for inp in [
        {"region": "ap-singapore-1",
         "result": {"segments": ["203.0.113.0/24"], "source": "cache",
                    "updated": "2026-01-01", "status": "ok"}},
        {"cli_region": "us-sanjose-1", "segments": []},
        {"config_region": "eu-frankfurt-1"},
        {"region": "r1", "error_stage": "value", "error_text": "区域坏"},
        {"error_stage": "value"}, {}]:
    add("ip_ranges_route", inp)
for inp in [{"stored_present": True}, {"stored_present": True,
            "fixed_present": True}, {"stored_error": True,
            "stored_present": True}, {"fixed_present": True}, {}]:
    add("root_password_value", inp)
SSH = {"host": "203.0.113.1", "command": "id", "id": "i1"}
for inp in [
        {**SSH, "password_present": True,
         "attempt_results": [{"kind": "ok", "code": 0, "out": "uid=0",
                              "err": ""}]},
        {**SSH, "key_present": True, "key_exists": True,
         "attempt_results": [{"kind": "ok", "code": 2,
                              "out": [104, 105], "err": [255]}]},
        {**SSH, "key_present": True, "key_exists": False},
        {**SSH},
        {**SSH, "password_present": True, "pinned": "SHA256:abc",
         "attempt_results": [{"kind": "unknown", "sanitized": "unknown host"}]},
        {**SSH, "password_present": True, "recorded": "SHA256:rec",
         "attempt_results": [{"kind": "changed", "sanitized": "changed"}]},
        {**SSH, "password_present": True, "recorded": "SHA256:rec",
         "recorded_error": True,
         "attempt_results": [{"kind": "ok", "out": "x"}]},
        {**SSH, "key_present": True, "password_present": True,
         "attempt_results": [{"kind": "auth"},
                             {"kind": "ok", "out": "ok"}]},
        {**SSH, "key_present": True, "password_present": True,
         "attempt_results": [{"kind": "auth", "label": "密钥"},
                             {"kind": "auth"}]},
        {**SSH, "password_present": True,
         "attempt_results": [{"kind": "badhost",
                              "fingerprint": "SHA256:new"}]},
        {**SSH, "password_present": True,
         "attempt_results": [{"kind": "badhost",
                              "fingerprint": "SHA256:new",
                              "record_error": True}]},
        {**SSH, "password_present": True, "ports": [16789, 22],
         "attempt_results": [{"kind": "ssh", "sanitized": "timeout"},
                             {"kind": "ok", "out": "second"}]},
        {**SSH, "password_present": True, "ports": [16789, 22],
         "attempt_results": [{"kind": "os", "sanitized": "reset",
                              "command_sent": True},
                             {"kind": "ok", "out": "never"}]},
        {**SSH, "password_present": True,
         "attempt_results": [{"kind": "ssh", "sanitized": "refused"}]},
        {**SSH, "password_present": True, "timeout": 5,
         "attempt_results": [{"kind": "ok", "code_error": True,
                              "out": 123}]},
        {**SSH, "key_present": True, "ports": [],
         "attempt_results": []},
        {}]:
    add("ssh_exec", inp)
for inp in [
        {"ip": "203.0.113.1", "password_present": True, "id": "i1",
         "command": "id", "attempt_results": [{"kind": "ok", "out": "x"}]},
        {"ip": "203.0.113.1", "key": True, "command": "id",
         "attempt_results": [{"kind": "ok", "out": "x"}]},
        {"ip": "203.0.113.1", "command": "id"}, {}]:
    add("ssh_runner", inp)
for inp in [
        {"id": "i1", "created": {"ip-address": "2001:db8::1"}},
        {"id": "i1", "created": "2001:db8::2", "vnic": "v1"},
        {"id": "i1", "error_stage": "value", "error_text": "坏"},
        {"id": "i1", "error_stage": "oci", "error_text": "oci 坏"}, {}]:
    add("add_ipv6_route", inp)
for inp in [
        {"id": "i1", "ipv6s": []},
        {"id": "i1", "ipv6s": [{"ip-address": "2001:db8::1"},
                               "2001:db8::2"]},
        {"id": "i1", "error_stage": "value", "error_text": "坏"},
        {"id": "i1", "error_stage": "oci"}, {}]:
    add("delete_ipv6_route", inp)
GATE = {"id": "i1", "public_ip": "203.0.113.1", "password_present": True}
for inp in [GATE, {"id": "i1", "password_present": True},
            {"id": "i1", "public_ip": "203.0.113.1"},
            {**GATE, "error_stage": "toggle", "error_text": "ssh 坏"},
            {**GATE, "error_stage": "value", "error_text": "坏"},
            {**GATE, "error_stage": "oci", "error_text": "oci 坏"}, {}]:
    add("disable_ipv6_route", inp)
for inp in [
        {**GATE, "report": {"ok": True, "address": "2001:db8::1",
                            "created": True}},
        {**GATE, "address": "2001:db8::2"},
        {**GATE, "report": {"ok": False, "error": "无前缀"}},
        {**GATE, "report": {"ok": False}},
        {"id": "i1", "password_present": True},
        {"id": "i1", "public_ip": "203.0.113.1"},
        {**GATE, "error_stage": "toggle", "error_text": "ssh 坏"}, {}]:
    add("enable_ipv6_route", inp)
A1 = {"shape": "VM.Standard.A1.Flex"}
for inp in [
        {"id": "i1", "body": {"confirm": True, "ocpus": 2, "memory_gb": 12},
         "detail": A1},
        {"id": "i1", "body": {"ocpus": 2, "memory_gb": 12}, "detail": A1},
        {"id": "i1", "body": {"confirm": True, "ocpus": 0, "memory_gb": 12},
         "detail": A1},
        {"id": "i1", "body": {"confirm": True, "ocpus": 2}, "detail": A1},
        {"id": "i1", "body": {"confirm": True, "ocpus": 1, "memory": 1},
         "detail": {"shape": "VM.Standard.E2.1.Micro"}},
        {"id": "i1", "body": {"confirm": True, "ocpus": 2, "memory_gb": 12},
         "detail": {"data": {"shape": "VM.Standard3.Flex"}}},
        {"id": "i1", "body": {"confirm": True, "ocpus": 4, "memory_gb": 24},
         "detail": A1, "cap_error": "A1 配额不足"},
        {"id": "i1", "body": {"confirm": True, "ocpus": 2, "memory_gb": 12},
         "detail": A1, "error_stage": "value", "error_text": "坏"},
        {"id": "i1", "body": {"confirm": True, "ocpus": 2.5,
                              "memory_gb": 12.5}, "detail": A1}, {}]:
    add("resize_instance_route", inp)
for inp in [
        {"id": "i1", "report": {"fixed": ["ipv6"]}},
        {"id": "i1", "error_stage": "value", "error_text": "坏"},
        {"id": "i1", "error_stage": "oci", "error_text": "oci 坏"}, {}]:
    add("repair_instance_route", inp)
add("instances2_constants", {})
# bulk variations to exceed 150
for i in range(30):
    add("change_ip_route", {"id": f"i{i}", "body": B,
                            "old_ip": f"203.0.113.{i+1}",
                            "result": {"new": f"198.51.100.{i+1}",
                                       "attempts": i % 5 + 1,
                                       "matched": i % 2 == 0,
                                       "released": i % 3 == 0}})
for i in range(30):
    add("ssh_exec", {**SSH, "password_present": i % 2 == 0,
                     "key_present": i % 3 == 0,
                     "ports": [16789, 22][: i % 2 + 1],
                     "attempt_results": [
                         {"kind": ["ok", "auth", "ssh"][i % 3],
                          "out": f"o{i}", "sanitized": f"e{i}"},
                         {"kind": "ok", "out": "fallback"}]})
for i in range(20):
    add("resize_instance_route",
        {"id": f"i{i}", "body": {"confirm": True, "ocpus": i % 4 + 1,
                                 "memory_gb": (i % 4 + 1) * 6},
         "detail": A1})
for i in range(10):
    add("delete_ipv6_route", {"id": f"i{i}",
                              "ipv6s": [f"2001:db8::{i}"] * (i % 3)})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases))
