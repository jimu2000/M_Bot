#!/usr/bin/env python3
import json, pathlib
from batch68_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []


def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})


CACHE = [{"key": ["DEFAULT", "ap-singapore-1", "summary"],
          "expires": 1000, "payload": {"ok": True, "v": 1}},
         {"key": ["ACCOUNT2", "us-sanjose-1", "a1"],
          "expires": 1000, "payload": {"ok": True, "v": 2}},
         {"key": ["a1-audit"], "expires": 1000,
          "payload": {"ok": True, "v": 3}}, "junk"]
USAGE = {"cap_ocpu": 4, "used_ocpu": 6, "cap_mem": 24, "used_mem": 30,
         "instances": [
             {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "web-1",
              "ocpus": 4, "memoryInGBs": 24, "state": "RUNNING"},
             {"id": "ocid1.instance.oc1..aaaaaaa2",
              "display_name": "web-2", "ocpus": 2, "memory_gb": 12},
             {"id": "x", "display-name": "web-3"}, "junk", None]}
PLAN = {"feasible": True, "reason": "可降配",
        "actions": [{"id": "a"}, {"id": "b"}]}

for inp in [{"cache": CACHE, "profile": "DEFAULT"},
            {"cache": CACHE, "profile": None},
            {"cache": CACHE, "profile": "NOPE"},
            {"cache": None, "profile": "DEFAULT"}, {}]:
    add("clear_quota_cache", inp)
for inp in [
        {"cache": CACHE, "key": ["DEFAULT", "ap-singapore-1", "summary"],
         "now": 900},
        {"cache": CACHE, "key": ["DEFAULT", "ap-singapore-1", "summary"],
         "now": 1000},
        {"cache": CACHE, "key": ["DEFAULT", "ap-singapore-1", "summary"],
         "now": 900, "refresh": True},
        {"cache": CACHE, "key": ["a1-audit"], "now": 1},
        {"cache": CACHE, "key": ["nope"], "now": 1},
        {"cache": None, "key": [], "now": "x"}]:
    add("quota_cache_get", inp)
for inp in [
        {"cache": CACHE, "key": ["DEFAULT", "ap-singapore-1", "summary"],
         "payload": {"ok": True, "v": 9}, "now": 100},
        {"cache": [], "key": ["a1-audit"], "payload": None, "now": 0},
        {"cache": None, "key": None, "payload": {}, "now": 1.5}]:
    add("quota_cache_put", inp)

BASE = {"profile": "DEFAULT", "region": "ap-singapore-1",
        "default": "DEFAULT", "cli_region": "ap-singapore-1"}
for inp in [
        {**BASE, "summary": {"total": 3}, "label": "主账号"},
        {**BASE, "cached": {"ok": True, "v": 1}},
        {**BASE, "cached": {"ok": True},
         "error_stage": "summary_value", "error_text": "boom"},
        {**BASE, "error_stage": "resolve_value", "error_text": "无账号"},
        {**BASE, "error_stage": "resolve_oci", "error_text": "oci down"},
        {**BASE, "error_stage": "summary_value", "error_text": "汇总失败"},
        {**BASE, "error_stage": "summary_oci", "error_text": "oci down"},
        {"default": "ACCOUNT2", "region": "us-sanjose-1",
         "summary": None, "label": None, "refresh": True},
        {}]:
    add("quota_summary_route", inp)
for inp in [{"usage": USAGE},
            {"usage": {"capOcpu": 4, "usedOcpu": 4, "capMem": 24,
                       "usedMem": 24, "instances": []}},
            {"usage": {"cap_ocpu": 4.5, "used_ocpu": 4.25}},
            {"usage": None}, {}, {"usage": "junk"}]:
    add("format_a1", inp)
for inp in [
        {**BASE, "usage": USAGE},
        {**BASE, "cached": {"ok": True, "a1": {}}},
        {**BASE, "error_stage": "usage_value", "error_text": "用量失败"},
        {**BASE, "error_stage": "usage_oci", "error_text": "oci"},
        {**BASE, "error_stage": "resolve_oci", "error_text": "oci"}]:
    add("a1_route", inp)
for inp in [
        {**BASE, "health": {"overallOk": True}},
        {**BASE, "result": {"overallOk": False}},
        {**BASE, "cached": {"ok": True, "health": {}}},
        {**BASE, "error_stage": "summary_value", "error_text": "体检失败"},
        {**BASE, "error_stage": "summary_oci", "error_text": "oci"}]:
    add("a1_health_route", inp)
for inp in [{"profile": "DEFAULT", "refresh": True},
            {"profile": None}, {}]:
    add("audit_helpers", inp)
for inp in [
        {"token_present": True, "bark_chat": 111, "allowed": [222],
         "title": "t", "body": "b"},
        {"token_present": True, "allowed": [222, 333],
         "title": "t", "body": "b"},
        {"token_present": False, "bark_chat": 111},
        {"token_present": True, "allowed": []},
        {"token_present": True, "bark_chat": 111, "error": "Timeout"},
        {"token_present": True, "bark_chat": 111, "error": True}]:
    add("notify_downscale", inp)
for inp in [
        {"task_id": "t1", "profile": "DEFAULT", "label": "主账号",
         "plan": PLAN,
         "result": {"status": "done", "total": 2, "success": 2}},
        {"task_id": "t1", "profile": "DEFAULT", "label": "主账号",
         "error_stage": "resolve_value", "error_text": "连接超时"},
        {"task_id": "t1", "profile": "DEFAULT", "label": None,
         "error_stage": "resolve_oci", "error_text": "oci down"},
        {"task_id": "t2", "profile": "ACCOUNT2", "result": None},
        {}]:
    add("run_downscale", inp)
for inp in [
        {"profiles": ["DEFAULT", "ACCOUNT2"],
         "result": {"summary": {"over": 1}, "accounts": [{"p": 1}]}},
        {"cached": {"ok": True, "summary": {}}},
        {"profiles": [], "result": None, "refresh": True},
        {"profiles": None}, {}]:
    add("a1_audit_route", inp)

BODY = {"profile": "DEFAULT", "target_ocpu": 2, "target_memory": 12,
        "confirm": True}
BATCH = {"username": "admin", "default": "DEFAULT",
         "profiles": ["DEFAULT", "ACCOUNT2"], "label": "主账号",
         "usage": USAGE, "plan": PLAN, "task_id": "task-1"}
for inp in [
        {**BATCH, "body": BODY},
        {**BATCH, "body": {**BODY, "confirm": False}},
        {**BATCH, "body": {**BODY, "profile": "NOPE"}},
        {**BATCH, "body": {**BODY, "profile": ""}},
        {**BATCH, "body": {**BODY, "target_ocpu": 0}},
        {**BATCH, "body": {**BODY, "target_memory": 0}},
        {**BATCH, "body": {**BODY, "target_ocpu": 8,
                           "target_memory": 4}},
        {**BATCH, "body": BODY, "error_stage": "resolve_value",
         "error_text": "无账号"},
        {**BATCH, "body": BODY, "error_stage": "usage_oci",
         "error_text": "oci down"},
        {**BATCH, "body": BODY, "error_stage": "plan_value",
         "error_text": "计划失败"},
        {**BATCH, "body": BODY,
         "plan": {"feasible": False, "reason": "容量不够", "actions": []}},
        {**BATCH, "body": BODY,
         "plan": {"feasible": True, "reason": "已达标", "actions": []}},
        {**BATCH, "body": {"confirm": True}},
        {**BATCH, "body": {**BODY, "target_ocpu": 1.5,
                           "target_memory": 6.5}},
        {"body": None}]:
    add("batch_downscale_route", inp)

CL = {"profile": "DEFAULT", "region": "ap-singapore-1",
      "default": "DEFAULT", "cli_region": "ap-singapore-1",
      "body": {"shape": "VM.Standard.A1.Flex", "ocpus": 2,
               "memory_gb": 12}}
for inp in [
        {**CL, "can_launch": True, "reason": "额度内"},
        {**CL, "can_launch": False, "reason": "超额"},
        {**CL, "ok": True, "reason": None},
        {**CL, "cached": {"ok": True, "can_launch": True}},
        {**CL, "error_stage": "resolve_value", "error_text": "无账号"},
        {**CL, "error_stage": "can_launch_oci", "error_text": "oci"},
        {**CL, "body": {"shape": "VM.Standard.E2.1.Micro",
                        "ocpus": 1, "memory": 1},
         "can_launch": True, "refresh": True},
        {}]:
    add("can_launch_route", inp)


for stage in ["resolve_value", "resolve_oci", "summary_value",
              "summary_oci", "usage_value", "usage_oci"]:
    add("quota_summary_route", {**BASE, "error_stage": stage,
                                "error_text": "e"})
    add("can_launch_route", {**CL, "error_stage": stage,
                             "error_text": "e"})
for prof in ["DEFAULT", "ACCOUNT2", None]:
    add("clear_quota_cache", {"cache": CACHE, "profile": prof})
    add("audit_helpers", {"profile": prof, "refresh": False})
for used in [0, 2, 4, 8]:
    add("format_a1", {"usage": {"cap_ocpu": 4, "used_ocpu": used,
                                "cap_mem": 24, "used_mem": used * 6,
                                "instances": []}})

add("quota_body_defaults", {})
add("quota_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
