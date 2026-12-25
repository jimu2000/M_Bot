#!/usr/bin/env python3
import json, pathlib
from batch63_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

I1 = "ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01"
H1 = "ocid1.instance.oc1.ap-singapore-1.aaaaaaahelper0001"
IDS = {"new_volume_id": "vol-new", "old_volume_id": "vol-old",
       "backup_id": "bk-1", "helper_instance_id": H1}
DETAIL = {"display-name": "AMD_2026-12-01", "lifecycle-state": "STOPPED"}
BACKUP = {"display-name": "bk-name", "lifecycle-state": "AVAILABLE",
          "size-in-gbs": 100}
OLD = {"size-in-gbs": 100}
NEW = {"size-in-gbs": 47}
HELPER = {"display-name": "helper", "lifecycle-state": "RUNNING"}
RESOLVE = {"instance_id": I1, "detail": DETAIL, "backup": BACKUP,
           "old": OLD, "new": NEW, "helper": HELPER, "helper_id": H1,
           "backup_id": "bk-1", "target": 47, "require_stopped": True}
RESOLVED = OPS["resolve_inputs"](RESOLVE)[1]

for v in [47, "47", " 47 ", "+47", "4_7", 0, -1, "0", "abc", None,
          True, 47.0, "", "47.5"]:
    add("parse_target", {"value": v})
for ip, e in [("192.0.2.10", None), ("192.0.2.10", "oci"),
              (None, None), ("", None), (None, "x")]:
    add("safe_public_ip", {"ip": ip, "error": e})

add("resolve_inputs", RESOLVE)
add("resolve_inputs", {**RESOLVE, "require_stopped": False,
                       "detail": {**DETAIL, "lifecycle-state": "RUNNING"}})
add("resolve_inputs", {**RESOLVE,
                       "detail": {**DETAIL, "lifecycle-state": "RUNNING"}})
add("resolve_inputs", {**RESOLVE,
                       "detail": {"lifecycle-state": "provisioning"}})
add("resolve_inputs", {**RESOLVE, "detail": {}})
add("resolve_inputs", {**RESOLVE, "detail": {"data": DETAIL}})
add("resolve_inputs", {**RESOLVE,
                       "backup": {**BACKUP, "lifecycle-state": "CREATING"}})
add("resolve_inputs", {**RESOLVE, "backup": {}})
add("resolve_inputs", {**RESOLVE, "old": {}})
add("resolve_inputs", {**RESOLVE, "new": {}})
add("resolve_inputs", {**RESOLVE, "new": {"size-in-gbs": 50}})
add("resolve_inputs", {**RESOLVE, "old": {"size-in-gbs": 47}})
add("resolve_inputs", {**RESOLVE, "old": {"size-in-gbs": 40}})
add("resolve_inputs", {**RESOLVE,
                       "helper": {**HELPER, "lifecycle-state": "STOPPED"}})
add("resolve_inputs", {**RESOLVE, "helper": {}})
add("resolve_inputs", {**RESOLVE, "detail": None, "backup": None})
add("resolve_inputs", {**RESOLVE, "new": {"size_in_gbs": 47.0},
                       "old": {"size": 100}})
add("resolve_inputs", {**RESOLVE,
                       "detail": {"lifecycle_state": "stopped"},
                       "backup": {"state": "available", "size": 90},
                       "helper": {"state": "running"}})

PLAN = {"instance_id": I1,
        "query": {**IDS, "target_size_gb": 47, "delete_old": True,
                  "delete_backup": False},
        "total_now": 141, "resolved": RESOLVED}
add("plan_route", PLAN)
add("plan_route", {**PLAN, "query": {**PLAN["query"],
                                      "delete_old": False}})
add("plan_route", {**PLAN, "query": {**PLAN["query"],
                                      "delete_backup": True},
                   "total_now": 141.5})
for f in ["new_volume_id", "old_volume_id", "backup_id",
          "helper_instance_id"]:
    add("plan_route", {**PLAN, "query": {**PLAN["query"], f: "  "}})
    add("plan_route", {**PLAN, "query": {**PLAN["query"], f: None}})
for t in [0, "x", None, "47"]:
    add("plan_route", {**PLAN, "query": {**PLAN["query"],
                                          "target_size_gb": t}})
for stage in ["resolve_value", "resolve_oci", "total_value", "total_oci"]:
    add("plan_route", {**PLAN, "error_stage": stage,
                       "error_text": "合成错误"})
add("plan_route", {**PLAN, "resolved": [False, "前置失败"]})
add("plan_route", {**PLAN, "resolved": [True, RESOLVED]})
add("plan_route", {**PLAN, "total_now": None})
add("plan_route", {**PLAN, "query": {**IDS, "target_size_gb": " 47 ",
                                      "new_volume_id": " vol-new "}})

BODY = {**IDS, "target_size_gb": 47, "delete_old": True,
        "delete_backup": False, "confirm": True}
SHRINK = {"instance_id": I1, "body": BODY, "profile": "DEFAULT",
          "default": "DEFAULT", "resolved": RESOLVED,
          "helper_ip": "192.0.2.20", "target_ip": "192.0.2.10",
          "password_present": True, "guard_key": "", "key_exists": False,
          "recorded_port": 16789, "task_id": "task-1",
          "username": "admin"}
add("shrink_route", SHRINK)
add("shrink_route", {**SHRINK, "body": {**BODY, "confirm": False}})
add("shrink_route", {**SHRINK, "body": None})
for f in ["new_volume_id", "old_volume_id", "backup_id",
          "helper_instance_id"]:
    add("shrink_route", {**SHRINK, "body": {**BODY, f: ""}})
for t in [0, -1, True, "47", 47.0, None]:
    add("shrink_route", {**SHRINK, "body": {**BODY, "target_size_gb": t}})
for stage in ["resolve_value", "resolve_oci"]:
    add("shrink_route", {**SHRINK, "error_stage": stage,
                         "error_text": "合成错误"})
add("shrink_route", {**SHRINK, "resolved": [False, "前置失败"]})
add("shrink_route", {**SHRINK, "helper_ip": None})
add("shrink_route", {**SHRINK, "helper_ip": ""})
add("shrink_route", {**SHRINK, "password_present": False,
                     "guard_key": " /fake/key "})
add("shrink_route", {**SHRINK, "password_present": False,
                     "key_exists": True})
add("shrink_route", {**SHRINK, "password_present": False})
add("shrink_route", {**SHRINK, "profile": None, "default": "ACCOUNT2"})
add("shrink_route", {**SHRINK, "recorded_port": None,
                     "target_ip": None, "task_id": None})
add("shrink_route", {**SHRINK, "error_stage": "start_value",
                     "sanitized": "该实例正在缩容中"})
add("shrink_route", {**SHRINK, "error_stage": "start_value",
                     "sanitized": "正在换盘，请稍后"})
add("shrink_route", {**SHRINK, "error_stage": "start_value",
                     "error_text": "普通失败"})
add("shrink_route", {**SHRINK, "error_stage": "start_oci",
                     "error_text": "oci boom"})
add("shrink_route", {**SHRINK, "body": {**BODY, "delete_old": False,
                                        "delete_backup": True},
                     "notify_token_present": False,
                     "notify_chat_present": False})
add("shrink_body_defaults", {})
add("shrink_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
