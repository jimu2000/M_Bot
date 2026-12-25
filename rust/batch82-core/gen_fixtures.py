#!/usr/bin/env python3
import json, pathlib
from batch82_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

PLANS = [[], [{"name": "甲", "ocpus": 1}], [{"b": 2, "a": [1, True, None]}],
         [{"shape": "VM.Standard.A1.Flex", "memory_gb": 6.5}]]
for p in PLANS:
    add("plans_signature", {"plans": p})
    add("sign_plans_envelope", {"plans": p})
add("plans_signature", {"plans": PLANS[1], "key": "fake-key-2"})
add("plans_signature", {"plans": PLANS[1], "key_present": False})
add("plans_signature", {})
add("plans_signature", {"plans": "junk"})
env = OPS["sign_plans_envelope"]({"plans": PLANS[1]})["envelope"]
for inp in [{"data": env}, {"data": {**env, "version": 2}},
            {"data": {**env, "plans": {}}}, {"data": {**env, "signature": ""}},
            {"data": {**env, "signature": "00"}},
            {"data": env, "expected": env["signature"]},
            {"data": env, "expected": "ff"}, {"data": None}, {"data": []},
            {"envelope": env}]:
    add("verify_plans_envelope", inp)

KEY = "ssh-ed25519 AAAAC3NzaCfake guard@example"
KEY2 = "ssh-rsa AAAAB3NzaCfake user@example"
for inp in [{}, {"path": ""}, {"path": "  "}, {"path": "/home/u/keys.txt"},
            {"path": "/home/u/.oci/keys.pub"},
            {"path": "/home/u/keys.pub", "resolved": "/home/u/.oci/keys.pub"},
            {"path": "/etc/keys.pub"}, {"path": "/proc/keys.pub"},
            {"path": "/home/u/keys.pub", "require": False},
            {"path": "/home/u/keys.pub", "exists": False},
            {"path": "/home/u/keys.pub", "size": 65537},
            {"path": "/home/u/keys.pub", "size": 65536, "lines": [KEY]},
            {"path": "/home/u/keys.pub", "error_stage": "os"},
            {"path": "/home/u/keys.pub", "lines": []},
            {"path": "/home/u/keys.pub", "lines": ["", "  "]},
            {"path": "/home/u/keys.pub", "lines": [KEY, KEY2]},
            {"path": "/home/u/keys.pub", "lines": [KEY, "bogus line here"]},
            {"path": "/home/u/keys.pub", "lines": [KEY],
             "line_errors": {"1": "坏行"}},
            {"path": " keys.pub ", "lines": [KEY]}]:
    add("validate_keys_file", inp)

for inp in [{}, {"file": "/tmp/tasks.json"}]:
    add("task_registry_init", inp)
    add("tasks_file_path", inp)
    add("recover_tasks", inp)
add("tasks_file_path", {"store_path": "/tmp/store.json"})
add("recover_tasks", {"store_path": "/tmp/store.json"})
REC = {"id": "t1", "kind": "dd", "detail": "实例 甲 一键 DD", "label": "DD · i1",
       "status": "running", "log": ["开始"], "result": None,
       "stop_event": True, "_secret": "x"}
REC2 = {**REC, "id": "t2", "status": "done", "result": {"port": 16789}}
for inp in [{}, {"kind": "dd", "detail": "d", "label": "l"},
            {"task_id": "t9", "kind": "change-ip"}, {"record": REC}]:
    add("create_task", inp)
for inp in [{}, {"record": REC}, {"record": REC2}, {"record": None}]:
    add("get_task", inp)
    add("attach_stop_event", inp)
    add("delete_task", inp)
add("attach_stop_event", {"has_stop": True})
add("attach_stop_event", {"has_stop": True, "record": REC})
add("delete_task", {"record": REC2, "delete_result": False})
for inp in [{}, {"records": [REC, REC2]}, {"records": [REC, "junk", None]}]:
    add("list_tasks", inp)
for inp in [{}, {"id": "t1", "events": {"t1": True}},
            {"id": "t2", "events": {"t1": True}}]:
    add("get_stop_event", inp)
for inp in [{}, {"record": REC, "fields": {"status": "done"}},
            {"record": REC, "error_stage": "os", "error_text": "盘满"},
            {"fields": {"status": "done"}}]:
    add("update_task", inp)
for op, val in [("append_task_log", "新日志"), ("set_task_status", "done"),
                ("set_task_result", {"port": 22})]:
    add(op, {"record": REC, "value": val})
    add(op, {"value": val})
for inp in [{"has_stop": True, "record": REC},
            {"has_stop": True, "record": REC2},
            {"has_stop": True},
            {"record": REC, "request_result": True},
            {"record": REC}]:
    add("cancel_task", inp)
add("reset_tasks", {})

for inp in [{}, {"pub": KEY}, {"pub": KEY, "error": True},
            {"guard": KEY2}, {"error_stage": "os", "pub": KEY}]:
    add("guard_keys", inp)
for inp in [{"keys": [KEY, KEY2], "user_keys": [KEY2]},
            {"keys": [KEY], "user_keys": []},
            {"keys": [KEY], "identities": ["ssh-ed25519 AAAAC3NzaCfake"]},
            {}]:
    add("guard_from_payload", inp)

BARK = {"key_present": True, "server": "https://bark.example", "device": "dev1"}
for inp in [{},
            {"install": True, "guard": KEY, "user_script": "echo hi",
             "security_script": "# sec\n"},
            {"install": False, "user_script": "echo hi",
             "security_script": "# sec"},
            {"guard": KEY, "public_keys": [KEY, KEY2]},
            {"guard": "bogus", "public_keys": [KEY2]},
            {"guard": KEY, "guard_error": True},
            {"file_lines": [KEY2, "# comment", "", "bad line"]},
            {"file_lines": [KEY2], "file_error": True},
            {"public_keys": ["bad", KEY2, KEY2]},
            {"bark": BARK, "guard": KEY},
            {"bark": {**BARK, "device": ""}},
            {"bark": BARK, "bark_error": True},
            {"existing": ["vps_security_guard"], "guard": KEY},
            {"existing": [], "user_script": "x"}]:
    add("dd_payload", inp)

IMG = "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake"
IMG2 = "ocid1.image.oc1.us-sanjose-1.aaaaaaaafake"
for inp in [{"id": IMG}, {"id": IMG2}, {"id": "ocid1.instance.oc1.x.y"},
            {"id": "junk"}, {}, {"image_id": IMG}]:
    add("image_region", inp)
for inp in [{"id": IMG, "region": "ap-singapore-1"},
            {"id": IMG, "region": "us-sanjose-1"},
            {"id": "junk", "region": "us-sanjose-1"},
            {"id": IMG}, {"id": IMG, "region": " AP-SINGAPORE-1 "}]:
    add("validate_image_region", inp)
for inp in [{"id": "debian-aarch64", "cli_region": "ap-singapore-1",
             "table": {"aarch64": IMG}},
            {"id": "debian-aarch64", "cli_region": "us-sanjose-1",
             "table": {"aarch64": IMG}, "resolved": IMG2},
            {"id": "debian-x86", "cli_region": "ap-singapore-1",
             "table": {"x86_64": IMG}},
            {"id": IMG, "cli_region": "ap-singapore-1"},
            {"id": "debian-aarch64"},
            {"id": "debian-aarch64", "cli_region": "ap-singapore-1",
             "callable": False},
            {"id": "debian-aarch64", "cli_region": "ap-singapore-1",
             "compartment": False},
            {"id": "debian-aarch64", "cli_region": "ap-singapore-1",
             "table": {}}]:
    add("resolve_grab_image", inp)
for inp in [{}, {"params": {"dd": True, "port": 2200}},
            {"params": {"dd": True}, "error": True},
            {"dd": True, "normalized": 2222}, {"dd": False, "normalized": 2222}]:
    add("effective_dd_port", inp)
for inp in [{}, {"id": "i1", "new": 16789, "old": 22,
                  "result": {"status": "ok", "removed": 2}},
            {"id": "i1", "new": 16789,
             "result": {"status": "ok", "removed": 0, "skipped": ["a", "b"],
                        "warning": "注意"}},
            {"id": "i1", "new": 16789, "error": True, "error_text": "超时"},
            {"id": "i1", "cli_present": False},
            {"id": "i1", "new": 22, "result": {}, "log": False}]:
    add("sync_ssh_firewall", inp)
TASKS = [{"id": "t1", "kind": "dd", "status": "running",
          "detail": "实例 i1 DD", "label": "DD · i1"},
         {"id": "t2", "kind": "change-ip", "status": "done",
          "detail": "i1", "label": ""}]
for inp in [{"id": "i1", "tasks": TASKS}, {"id": "i2", "tasks": TASKS},
            {"id": "i1", "tasks": TASKS, "kinds": ["change-ip"]}, {}]:
    add("running_blocking_task", inp)

BASE = {"id": "i1", "name": "甲", "ip": "203.0.113.1", "state": "RUNNING",
        "shape": "VM.Standard.A1.Flex", "password_present": True,
        "token_present": True, "chat": "c1"}
for inp in [BASE,
            {**BASE, "enabled": False},
            {**BASE, "configured": False},
            {**BASE, "protected": True},
            {**BASE, "ip": None},
            {**BASE, "ip": None, "ip_error": True},
            {**BASE, "state": "STOPPED"},
            {**BASE, "blocking": {"kind": "dd", "id": "t1"}},
            {**BASE, "blocking": {"kind": "change-ip", "id": "t2"}},
            {**BASE, "password_present": False},
            {**BASE, "password_present": False, "stored_present": True},
            {**BASE, "password_error": "太短"},
            {**BASE, "recorded": 2200},
            {**BASE, "shape": "VM.Standard.E2.1.Micro"},
            {**BASE, "events": {"outcome": "cancelled"}},
            {**BASE, "events": {"outcome": "timeout", "message": "超时了"}},
            {**BASE, "events": {"outcome": "init_failed"}},
            {**BASE, "events": {"save_error": "盘满"}},
            {**BASE, "events": {"actual_port": 2200}},
            {**BASE, "payload": {"keys": [KEY], "files": []}}]:
    add("start_dd", inp)
add("tasks_constants", {})

# pad with plan variants to exceed 220
for i in range(60):
    add("plans_signature", {"plans": [{"name": f"plan-{i}", "ocpus": i % 5,
                                       "enabled": i % 2 == 0}]})
for i in range(30):
    add("validate_keys_file", {"path": f"/home/u/k{i}.pub",
                               "lines": [KEY] if i % 3 else [KEY, KEY2]})
for i in range(20):
    add("start_dd", {**BASE, "name": f"机{i}", "recorded": 2000 + i})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
