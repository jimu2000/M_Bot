#!/usr/bin/env python3
import json, pathlib
from batch11_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp): cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                                "expected": dispatch(op, inp)})
for o in ["ocid1.instance.oc1.ap-singapore-1.aaaa1234", "", None, "ab", "abcd", "abcde"]:
    add("tail", {"ocid": o})
def inst(s): return {"lifecycle-state": s}
add("fmt_instance_list", {"instances": [], "profile": "账号甲"})
add("fmt_instance_list", {"instances": None, "profile": "账号甲"})
add("fmt_instance_list", {"instances": [inst("TERMINATED"), inst("terminated")], "profile": "乙"})
add("fmt_instance_list", {"instances": [inst("RUNNING")], "profile": "甲"})
add("fmt_instance_list", {"instances": [inst("RUNNING"), inst("running"), inst("STOPPED"),
    inst("PROVISIONING"), inst("TERMINATED"), {}, {"lifecycle-state": None}], "profile": "甲"})
add("fmt_instance_list", {"instances": [inst("STOPPED"), inst("STOPPED")], "profile": "丙"})
add("fmt_quota_summary", {"profile": "甲", "summary": {"overall_ok": True, "ocpu_used": 3,
    "ocpu_limit": 4, "memory_used_gb": 18, "memory_limit_gb": 24, "count": 1, "limit": 2,
    "used_gb": 141, "limit_gb": 200}})
add("fmt_quota_summary", {"profile": "乙", "summary": {"overall_ok": False, "ocpu_used": 5,
    "ocpu_limit": 4, "memory_used_gb": 30.5, "memory_limit_gb": 24, "count": 3, "limit": 2,
    "used_gb": 210, "limit_gb": 200}})
add("fmt_quota_summary", {"profile": "丙", "summary": {}})
add("fmt_quota_summary", {"profile": "丁", "summary": None})
for k in ["capacity", "rate_limit", "quota", "auth", "not_found", "oci", "other", None, ""]:
    add("fmt_error", {"kind": k, "detail": "假详情 fake"})
base_inst = {"display-name": "vm<甲>&\"1\"", "id": "ocid1.instance.oc1..zzzz9999",
    "shape": "VM.Standard.A1.Flex", "shape-config": {"ocpus": 4, "memory-in-gbs": 24},
    "lifecycle-state": "RUNNING", "availability-domain": "AD-1",
    "time-created": "2026-12-25T10:11:12.345Z"}
add("fmt_instance_detail", {"inst": base_inst, "public_ip": "203.0.113.10",
    "cpu_model": "FakeCPU X1", "cpu_error": None, "os_version": "Debian 13",
    "has_root_password": True, "domains": ["a.example.com", "b<x>.example.com"],
    "domain_status": "ok"})
add("fmt_instance_detail", {"inst": {"data": base_inst}, "public_ip": None,
    "cpu_model": None, "cpu_error": "连接超时", "os_version": None,
    "has_root_password": False, "domains": ["a.example.com"], "domain_status": "partial"})
add("fmt_instance_detail", {"inst": {"data": None, **base_inst}, "cpu_model": "",
    "cpu_error": "", "has_root_password": False, "domains": [], "domain_status": "unknown"})
add("fmt_instance_detail", {"inst": base_inst, "has_root_password": True,
    "domains": [], "domain_status": "no_ip"})
add("fmt_instance_detail", {"inst": base_inst, "has_root_password": True,
    "domains": None, "domain_status": "unbound"})
add("fmt_instance_detail", {"inst": base_inst, "has_root_password": True,
    "domains": [], "domain_status": "partial"})
add("fmt_instance_detail", {"inst": base_inst, "has_root_password": True,
    "domains": ["a.example.com"], "domain_status": None})
e2 = {**base_inst, "shape": "VM.Standard.E2.1.Micro",
      "shape-config": {"ocpus": 1, "memory-in-gbs": 1}, "lifecycle-state": "STOPPED"}
add("fmt_instance_detail", {"inst": e2, "public_ip": "203.0.113.11", "cpu_model": None,
    "cpu_error": None, "os_version": "Ubuntu 24.04", "has_root_password": False,
    "domains": [], "domain_status": "ok"})
add("fmt_instance_detail", {"inst": {}, "has_root_password": False,
    "domains": [], "domain_status": "ok"})
add("fmt_instance_detail", {"inst": None, "has_root_password": False})
add("fmt_instance_detail", {"inst": {"display-name": None, "shape": None,
    "shape-config": None, "time-created": ""}, "has_root_password": True,
    "domains": [], "domain_status": "unknown"})
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
