#!/usr/bin/env python3
import json, pathlib
from batch78_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

I1 = {"id": "i1", "name": "AMD_1", "state": "RUNNING",
      "shape": "VM.Standard.E2.1.Micro",
      "config": {"ocpus": 1, "memoryInGBs": 1},
      "timeCreated": "2026-01-01T00:00:00Z"}
I2 = {"id": "i2", "name": "ARM_1", "lifecycleState": "STOPPED",
      "shape": "VM.Standard.A1.Flex",
      "config": {"ocpus": 2, "memory_gb": 12}}
I3 = {"id": "i3", "displayName": "old", "state": "TERMINATED"}
CPU = {"i1": {"model": "EPYC"}, "i2": {"error": "ssh fail"}}
OSV = {"i1": {"version": "Debian 13"}, "i2": "Ubuntu 24.04"}

for inp in [
        {"instances": [I1, I2], "ips": ["203.0.113.1", "203.0.113.2"],
         "now": 1000},
        {"instances": [I1], "ips": ["203.0.113.1"], "cpu_models": CPU,
         "os_versions": OSV, "now": 1000},
        {"instances": [I1], "ips": [None], "now": 1000},
        {"instances": [I1], "ips": ["203.0.113.1"], "in_flight": ["i1"],
         "now": 1000},
        {"instances": [I1], "ips": ["203.0.113.1"], "now": 1000,
         "last_attempt": {"i1": 970}},
        {"instances": [I1], "ips": ["203.0.113.1"], "now": 1000,
         "last_attempt": {"i1": 900}},
        {"instances": [I3, I2], "ips": ["203.0.113.3", "203.0.113.2"],
         "now": 1000},
        {"instances": [], "ips": [], "now": 1000}, {}]:
    add("refresh_cpu_models", inp)
for inp in [
        {"id": "i1", "ip": "203.0.113.1", "need_cpu": True, "now": 1000},
        {"id": "i1", "ip": "203.0.113.1", "need_os": True, "now": 1000},
        {"id": "i1", "ip": "203.0.113.1", "now": 1000},
        {"id": None, "ip": "203.0.113.1", "need_cpu": True},
        {"id": "i1", "ip": None, "need_cpu": True},
        {"id": "i1", "ip": "203.0.113.1", "need_cpu": True,
         "in_flight": ["i1"], "now": 1000},
        {"id": "i1", "ip": "203.0.113.1", "need_cpu": True,
         "last_attempt": 990, "now": 1000},
        {"id": "i1", "ip": "203.0.113.1", "need_cpu": True,
         "last_attempt": {"i1": 100}, "now": 1000}, {}]:
    add("refresh_instance_detail", inp)
CACHE = [{"key": ["DEFAULT", "r1", "running"], "expires": 2000,
          "payload": {"ok": True}},
         {"key": ["ACCOUNT2", "r1", "all"], "expires": 2000,
          "payload": {"ok": True}}, {"key": [], "expires": 1}]
for inp in [{"cache": CACHE}, {"cache": CACHE, "profile": "DEFAULT"},
            {"cache": CACHE, "profile": "ACCOUNT2"},
            {"cache": CACHE, "profile": "X"}, {"cache": []}, {}]:
    add("clear_instance_cache", inp)
for inp in [{"bark_chat": "c1", "allowed": ["c2"]},
            {"bark_chat": "", "allowed": ["c2", "c3"]},
            {"allowed": []}, {"bark_chat": None, "allowed": None}, {}]:
    add("instance_notify_chat", inp)
for inp in [
        {"id": "ocid1.instance.oc1..aaaaaaa1", "chat": "c1",
         "token_present": True, "old": "203.0.113.1",
         "new": "203.0.113.9", "attempts": 3, "prefix": "203.0.113.",
         "detail": {"displayName": "AMD_1"},
         "result": {"telegram": True, "bark": False}},
        {"id": "i1", "chat": "c1", "token_present": True,
         "detail_error": True, "result": {"bark": True}},
        {"id": "i1", "token_present": True, "bark_chat": "c9",
         "detail": {"data": {"name": "ARM_1"}}, "lang": "en",
         "result": {}},
        {"id": "i1", "chat": "c1", "token_present": False},
        {"id": "i1", "token_present": True, "allowed": []},
        {"id": "i1", "chat": "c1", "token_present": True,
         "lang_error": True, "title": "T", "body": "B",
         "result": {"telegram": True, "bark": True}},
        {"id": "i1", "chat": "c1", "token_present": True,
         "error_stage": "notify"},
        {"id": "i1", "chat": "", "token_present": True,
         "bark_chat": "c9"}, {}]:
    add("notify_prefix_change", inp)
for inp in [{"data": {"data": {"id": "i1"}}}, {"data": {"id": "i1"}},
            {"data": {"data": None}}, {"data": None}, {"data": []}, {}]:
    add("unwrap_data", inp)
for inp in [{"ip": "203.0.113.1"}, {"ip": "203.0.113.1", "error": True},
            {"ip": None}, {}]:
    add("safe_public_ip", inp)
EX = {"id": "i1", "ad": "ad1",
      "vnics": [{"is-primary": False, "private-ip": "10.0.0.2"},
                {"isPrimary": True, "privateIp": "10.0.0.1"}],
      "ipv6s": [{"ip-address": "2001:db8::1"}, "2001:db8::2"],
      "attachments": [{"instance-id": "i2", "state": "ATTACHED"},
                      {"instanceId": "i1", "lifecycleState": "ATTACHED",
                       "volumeId": "v1"}],
      "volume": {"id": "v1", "sizeInGBs": 47, "vpusPerGB": 10,
                 "lifecycleState": "AVAILABLE"}}
for inp in [EX, {**EX, "vnics_error": True}, {**EX, "ipv6s": []},
            {**EX, "ipv6_error": True}, {**EX, "ad": None},
            {**EX, "attachments_error": True},
            {**EX, "volume": {"size": 50, "vpus": 20, "state": "AVAILABLE"}},
            {"vnics": [{"private_ip": "10.0.0.9"}]}, {}]:
    add("instance_detail_extras", inp)
for inp in [
        {"inst": I1, "ip": "203.0.113.1", "region": "ap-singapore-1",
         "cpu_models": CPU, "os_versions": OSV, "watchdog": True,
         "ssh_port": 16789},
        {"inst": I2, "ip": None, "cpu_models": CPU,
         "os_versions": OSV},
        {"instance": I3, "ip": "203.0.113.3"},
        {"inst": I1, "ip": "203.0.113.1",
         "watchdog": {"i1": False}, "ssh_port": {"i9": 22}},
        {"inst": {}, "ip": None}, {}]:
    add("format_instance", inp)
for inp in [{"port": 16789}, {"port": 16789, "error": True},
            {"port": None}, {}]:
    add("recorded_ssh_port", inp)
LIST = {"profile": "DEFAULT", "region": "ap-singapore-1", "now": 1000,
        "raw": [I1, I2, I3],
        "ip_map": {"i1": "203.0.113.1", "i2": "203.0.113.2"},
        "cpu_models": CPU, "os_versions": OSV,
        "watchdog_map": {"i1": True}, "port_map": {"i1": 16789}}
CACHED = [{"key": ["DEFAULT", "ap-singapore-1", "running"],
           "expires": 2000,
           "payload": {"ok": True, "profile": "DEFAULT",
                       "instances": [{"id": "i1", "watchdog": False,
                                      "sshPort": 22}]}}]
for inp in [LIST, {**LIST, "state": "all"}, {**LIST, "state": "ALL"},
            {**LIST, "cache": CACHED},
            {**LIST, "cache": CACHED, "refresh": True},
            {**LIST, "cache": CACHED, "now": 3000},
            {**LIST, "error_stage": "resolve_value",
             "error_text": "未知账号：X", "cache": CACHED},
            {**LIST, "error_stage": "value", "error_text": "未知账号：X"},
            {**LIST, "error_stage": "oci", "error_text": "boom"},
            {**LIST, "ip_error": True,
             "fallback_ips": ["203.0.113.7"]},
            {**LIST, "ips": ["203.0.113.8", "203.0.113.9"]},
            {"raw": [], "now": 1000}, {}]:
    add("list_instances_route", inp)
for inp in [
        {"body": {"action": "start", "ids": ["i1", "i2"]},
         "result": {"succeeded": ["i1"], "failed": ["i2"]}},
        {"body": {"action": "stop", "ids": ["i1"]}},
        {"body": {"action": "restart", "ids": ["i1"]},
         "result": {"succeeded": [{"id": "i1"}], "failed": []}},
        {"body": {"action": "terminate", "ids": ["i1"],
                  "confirm": True, "confirm_names": {"i1": "AMD_1"}},
         "current_names": {"i1": "AMD_1"},
         "result": {"succeeded": ["i1"], "failed": []}},
        {"body": {"action": "terminate", "ids": ["i1"]}},
        {"body": {"action": "terminate", "ids": ["i1"],
                  "confirm": True, "confirm_names": {"i1": "x"}},
         "current_names": {"i1": "AMD_1"}},
        {"body": {"action": "bogus", "ids": ["i1"]}},
        {"body": {"action": "start", "ids": []}},
        {"body": {"action": "start", "ids": ["i1"]},
         "error_stage": "value", "error_text": "未知账号"},
        {"body": {"action": "start", "ids": ["i1"]},
         "error_stage": "oci", "error_text": "boom"}, {}]:
    add("batch_instances_route", inp)
for inp in [{"models": CPU}, {"models": {"i1": "EPYC", "i2": ""}},
            {"models": {}}, {}]:
    add("cpu_models_route", inp)
for inp in [
        {"id": "i1", "data": {"data": I1}, "public_ip": "203.0.113.1",
         "cpu_models": CPU, "os_versions": OSV,
         "labels": {"team": "a"}, **EX},
        {"id": "i2", "data": I2, "public_ip": "203.0.113.2",
         "cpu_error": "ssh fail"},
        {"id": "i1", "data": I1, "public_ip": None,
         "cpu_model": "EPYC", "os_version": "Debian 13"},
        {"id": "i1", "data": I1, "ip_error": True,
         "public_ip": "203.0.113.1"},
        {"id": "i1", "error_stage": "value", "error_text": "未知账号"},
        {"id": "i1", "error_stage": "oci", "error_text": "boom"},
        {"id": "i1", "data": I1, "extras": {"privateIp": "10.0.0.1"}},
        {}]:
    add("instance_detail_route", inp)
for inp in [{"password_present": True}, {"password_present": False}, {}]:
    add("get_root_password_route", inp)
for inp in [{"id": "i1", "password_present": True},
            {"id": "i1", "body": {"password_present": True}},
            {"id": "i1", "password_present": False},
            {"id": "i1", "password_present": True,
             "error_stage": "os"}, {}]:
    add("save_root_password_route", inp)
for inp in [{"id": "i1"}, {"id": "i1", "error_stage": "os"}, {}]:
    add("delete_root_password_route", inp)
for inp in [{"id": "i1", "action_name": "start"},
            {"id": "i1", "action": "stop"},
            {"id": "i1", "kind": "restart"},
            {"id": "i1", "action_name": "terminate"},
            {"id": "i1", "action_name": "start",
             "error_stage": "value", "error_text": "未知账号"},
            {"id": "i1", "action_name": "start",
             "error_stage": "oci", "error_text": "boom"}, {}]:
    add("instance_action_route", inp)
for inp in [{"id": "i1", "connection": {"id": "c1"}},
            {"id": "i1", "error_stage": "value",
             "error_text": "未知账号"},
            {"id": "i1", "error_stage": "oci", "error_text": "boom"}, {}]:
    add("instance_console_route", inp)
for inp in [{"id": "i1", "body": {"name": " AMD_2 "},
             "detail": {"name": "AMD_1"}},
            {"id": "i1", "body": {"name": "  "}},
            {"id": "i1", "body": {}},
            {"id": "i1", "name": "AMD_2", "current_name": "AMD_1"},
            {"id": "i1", "body": {"name": "AMD_2"},
             "error_stage": "oci", "error_text": "boom"}, {}]:
    add("rename_instance_route", inp)
DD = {"id": "i1", "current": I1, "public_ip": "203.0.113.1",
      "task_id": "t1", "token_present": True, "chat": "c1",
      "body": {"confirm": True, "confirm_name": "AMD_1",
               "password_present": True}}
for inp in [DD, {**DD, "body": {"confirm_name": "AMD_1"}},
            {**DD, "body": {"confirm": True, "confirm_name": "x"}},
            {**DD, "error_stage": "protected"},
            {**DD, "error_stage": "conflict",
             "error_text": "已有 DD 任务在运行"},
            {**DD, "error_stage": "value", "error_text": "未知账号"},
            {**DD, "error_stage": "oci", "error_text": "boom"},
            {**DD, "error_stage": "resolve_value",
             "error_text": "未知账号"},
            {**DD, "ip_error": True}, {}]:
    add("dd_instance_route", inp)
TERM = {"id": "i1", "current": I1,
        "body": {"confirm": True, "confirm_name": "AMD_1",
                 "preserve_boot_volume": True}}
for inp in [TERM, {**TERM, "body": {"confirm_name": "AMD_1"}},
            {**TERM, "body": {"confirm": True, "confirm_name": "x"}},
            {**TERM, "body": {"confirm": True,
                              "confirm_name": "AMD_1",
                              "preserve": False}},
            {**TERM, "error_stage": "oci", "error_text": "boom"}, {}]:
    add("terminate_instance_route", inp)
TASKS = [{"id": "t1", "kind": "change-ip", "status": "running",
          "detail": "instance i1", "label": "换 IP"},
         {"id": "t2", "kind": "change_ip", "status": "done",
          "detail": "i1", "label": ""},
         {"id": "t3", "kind": "other", "status": "pending",
          "detail": "i1", "label": ""}]
for inp in [{"id": "i1", "tasks": TASKS}, {"id": "i9", "tasks": TASKS},
            {"id": "i1", "tasks": []}, {}]:
    add("running_change_ip_task", inp)
for inp in [
        {"old": "203.0.113.1", "new": "203.0.113.9",
         "result": {"updated": [{"name": "a.example.com"},
                                "b.example.com"], "failed": []}},
        {"old": "203.0.113.1", "new": "203.0.113.9",
         "result": {"updated": [],
                    "failed": [{"name": "a.example.com",
                                "error": "boom"}]}},
        {"old": "203.0.113.1", "new": "203.0.113.9",
         "result": {"updated": ["a.example.com"],
                    "failed": [{"name": "b.example.com",
                                "error": "x"}]}},
        {"old": "203.0.113.1", "new": "203.0.113.9",
         "error_text": "cf down"},
        {"result": {}}, {}]:
    add("sync_bound_dns", inp)
for state in ["RUNNING", "STOPPED", "TERMINATED", "STARTING"]:
    for cpu in [CPU, {}, None]:
        add("refresh_cpu_models",
            {"instances": [{**I1, "state": state}],
             "ips": ["203.0.113.1"], "cpu_models": cpu,
             "os_versions": OSV, "now": 1000})
        add("format_instance",
            {"inst": {**I1, "state": state}, "ip": "203.0.113.1",
             "cpu_models": cpu, "os_versions": OSV})
for action in ["start", "stop", "restart", "terminate", "bogus", None]:
    add("batch_instances_route",
        {"body": {"action": action, "ids": ["i1", "i2"],
                  "confirm": True,
                  "confirm_names": {"i1": "AMD_1", "i2": "ARM_1"}},
         "current_names": {"i1": "AMD_1", "i2": "ARM_1"},
         "result": {"succeeded": ["i1"], "failed": ["i2"]}})
    add("instance_action_route", {"id": "i1", "action_name": action})
for stage in ["value", "oci", "other", "protected", "conflict", None]:
    add("dd_instance_route", {**DD, "error_stage": stage,
                              "error_text": "boom"})
    add("instance_detail_route",
        {"id": "i1", "data": I1, "public_ip": "203.0.113.1",
         "error_stage": stage, "error_text": "boom"})
for state in ["all", "running", "ALL", "", None]:
    add("list_instances_route", {**LIST, "state": state})
    add("list_instances_route", {**LIST, "state": state,
                                 "refresh": True, "cache": CACHED})
for present in [True, False, None]:
    add("notify_prefix_change",
        {"id": "i1", "chat": "c1", "token_present": present,
         "attempts": 1, "result": {"telegram": present}})
    add("save_root_password_route",
        {"id": "i1", "password_present": present})
add("instances_body_defaults", {})
add("instances_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
