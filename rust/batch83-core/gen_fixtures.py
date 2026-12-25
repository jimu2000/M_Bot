#!/usr/bin/env python3
import json, pathlib
from batch83_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

IP = "203.0.113.10"
NOTIFY = {"token_present": True, "chat": 1001}
RESULT = {"id": "ocid1.instance.oc1..aaaaaaaafake", "name": "甲机", "ip": IP,
          "attempts": 3, "releases": 1, "elapsed": 65}
PARAMS = {"name": "甲机", "shape": "VM.Standard.A1.Flex", "profile": "DEFAULT",
          "region": "ap-singapore-1", "ocpus": 1, "memory_gb": 6, "boot_gb": 47}

# notify_grab_success
for inp in [
    {}, {"result": RESULT, "params": PARAMS, "notify": NOTIFY},
    {"result": {**RESULT, "ip": None}, "params": PARAMS, "notify": NOTIFY},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "password_present": True},
     "notify": NOTIFY, "previous": {"id": "old1"}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "password_present": True},
     "notify": NOTIFY, "save_error": "disk full"},
    {"ip": IP, "result": RESULT, "params": PARAMS, "notify": NOTIFY,
     "previous": "old2", "previous_error": True},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "shape": "VM.Standard.E2.1.Micro",
     "memory_gb": None}, "notify": NOTIFY},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "shape": "VM.Standard3.Flex"},
     "notify": NOTIFY},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "shape": "VM.Standard3.Flex"},
     "notify": NOTIFY, "paid_outcome": {"errors": ["bark down"]}},
    {"ip": IP, "result": RESULT, "params": PARAMS, "notify": NOTIFY,
     "outcome": {"errors": ["tg down", "bark down"]}},
    {"ip": IP, "result": RESULT, "params": PARAMS, "notify": NOTIFY,
     "outcome": ["only error"]},
    {"error_stage": "other", "error_text": "boom"},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "enabled": False},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True,
     "events": {"outcome": "done", "actual_port": 16789}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True, "ipv6": True},
     "notify": NOTIFY, "dd_password_present": True,
     "events": {"outcome": "ipv6"}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True,
     "events": {"outcome": "ipv6_failed"}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True,
     "events": {"outcome": "timeout", "message": "等太久"}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True,
     "events": {"outcome": "host"}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True, "expected_ipv6": True,
     "payload": {"keys": ["ssh-ed25519 AAAAfake"], "guard_present": True,
                 "files": [{"name": "vps_security_guard"}]}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "dd": True},
     "notify": NOTIFY, "dd_password_present": True, "expected_ipv6": True,
     "ipv6_assigned": True},
    {"ip": IP, "result": {**RESULT, "name": None}, "params": {}, "notify": {}},
    {"ip": IP, "result": RESULT, "params": {**PARAMS, "recorded_port": 22022,
     "ssh_keys_file": "/home/u/keys.pub", "cpu_unverified": True,
     "cpu_model": "Ampere", "lang": "en"}, "notify": NOTIFY},
]:
    add("notify_grab_success", inp)

# notify_grab_failure
for inp in [
    {}, {"notify": NOTIFY, "params": PARAMS, "reason": "容量不足"},
    {"notify": NOTIFY, "params": {}, "task": {"label": "抢机甲"}, "reason": "x"},
    {"notify": NOTIFY, "params": {**PARAMS, "region": None, "code": "sin"},
     "reason": "y", "outcome": {"errors": ["bark down"]}},
    {"error_stage": "other", "error_text": "boom", "notify": NOTIFY},
    {"notify_present": True, "params": PARAMS},
    {"notify": {"chat": 5}, "params": PARAMS, "error_text": "配额不足"},
]:
    add("notify_grab_failure", inp)

# oci_error_code
for raw in ['{"code": "LimitExceeded", "message": "x"}', '{"code":"NotAuthorized"}',
            'no code here', '', None, '{"code" :  "QuotaExceeded" }',
            'prefix "code": "InternalError" suffix', '{"Code": "X"}']:
    add("oci_error_code", {"raw": raw})
add("oci_error_code", {"error_text": '{"code": "LimitExceeded"}'})

# pasted_keys_file
KEY = "ssh-ed25519 AAAAC3NzaCfake guard@example"
KEY2 = "ssh-rsa AAAAB3NzaCfake user@example"
for inp in [{}, {"key": ""}, {"key": "  "}, {"key": KEY},
            {"key": f"  {KEY}  "}, {"key": KEY, "validated": [KEY, KEY2]},
            {"key": KEY, "validated": False, "error_text": "坏公钥"},
            {"key": KEY, "temp": "/tmp/mbot-pasted-keys-ab12.pub"},
            {"key": KEY, "unlink_error": True}]:
    add("pasted_keys_file", inp)

# run_grabber
GPARAMS = {**PARAMS, "ad": "xxxx:AP-SINGAPORE-1-AD-1",
           "image": "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake",
           "subnet": "ocid1.subnet.oc1..aaaaaaaafake",
           "ssh_keys_file": "/home/u/keys.pub"}
for inp in [
    {"params": GPARAMS, "compartment": "ocid1.compartment.oc1..aaaaaaaafake",
     "result": RESULT},
    {"params": {**GPARAMS, "shape": "VM.Standard.E2.1.Micro"},
     "allowed": ["Intel"], "result": RESULT},
    {"params": {**GPARAMS, "shape": "VM.Standard.E2.1.Micro"},
     "allowed": [], "result": RESULT},
    {"params": GPARAMS, "resume_spec": {"params": GPARAMS}, "result": RESULT},
    {"params": GPARAMS, "spec_error": "disk full", "result": RESULT},
    {"params": GPARAMS, "events": {"cpu": "failed"}, "result": RESULT},
    {"params": GPARAMS, "events": {"cpu": "unavailable"}, "result": RESULT},
    {"params": {**GPARAMS, "shape": "VM.Standard.E2.1.Micro"},
     "filtering": True, "boot_guard": True, "target": ["Intel"],
     "hook": True, "result": RESULT},
    {"params": GPARAMS, "filtering": True, "result": RESULT},
    {"params": {**GPARAMS, "shape": "VM.Standard.E2.1.Micro"},
     "filtering": True, "result": RESULT},
    {"params": GPARAMS, "error_stage": "cancelled", "error_text": "stop"},
    {"params": GPARAMS, "error_stage": "quota", "error_text": "配额不足"},
    {"params": GPARAMS, "error_stage": "other",
     "error_text": '{"code": "LimitExceeded"} 容量不足'},
    {"params": GPARAMS, "error_stage": "other", "error_text": "boom",
     "code": "InternalError"},
    {"params": GPARAMS, "error_stage": "other", "error_text": "boom"},
    {"params": GPARAMS, "stop_set": True, "result": RESULT},
    {"params": GPARAMS, "progress_error": "io", "result": RESULT},
    {"params": GPARAMS, "spec": {"params": GPARAMS},
     "successes": {"count": 1}, "result": RESULT},
    {"params": {**GPARAMS, "ocpus": None, "memory_gb": None,
                "assign_public_ip": False, "ipv6": True,
                "user_script_present": True, "min_delay": 5, "max_delay": 30,
                "create_reserved": True}, "result": RESULT},
    {"params": {}, "result": {}},
]:
    add("run_grabber", inp)

# start_grab
for inp in [
    {"params": GPARAMS},
    {"params": GPARAMS, "prefix": "定时"},
    {"params": GPARAMS, "region_label": "新加坡"},
    {"params": GPARAMS, "prefix": "定时", "region_label": "新加坡",
     "task_id": "t42"},
    {"params": {}, },
    {"params": GPARAMS, "resolved": "ocid1.image.oc1.ap-singapore-1.bbbbbbbbfake"},
    {"params": GPARAMS, "error_stage": "value", "error_text": "镜像区域不一致"},
    {"params": {**GPARAMS, "shape": "VM.Standard.E2.1.Micro", "name": "乙机"}},
]:
    add("start_grab", inp)

# resume_notify
for inp in [
    {}, {"notify": NOTIFY},
    {"spec": {"notify": NOTIFY}, "error_stage": "value", "error_text": "凭据坏"},
    {"spec": {}, "resolve_error": "no creds"},
    {"notify": {"chat": 7}},
]:
    add("resume_notify", inp)

# relaunch_grab
REC = {"id": "t1", "kind": "grab", "status": "running", "origin": "web",
       "spec": {"params": GPARAMS, "notify": NOTIFY}}
for inp in [
    {"record": REC, "spec": REC["spec"]},
    {"record": REC, "spec": REC["spec"], "verified": False},
    {"record": REC, "spec": REC["spec"], "resolve_error": "凭据坏"},
    {"record": REC, "spec": REC["spec"], "cli_error": "no cli"},
    {"record": REC, "spec": {"params": {}}, "task_id": "t9"},
    {},
]:
    add("relaunch_grab", inp)

# finish_resumed_grab
for inp in [
    {"spec": {"params": GPARAMS}, "successes": [RESULT]},
    {"spec": {"params": {}}, "successes": []},
    {"spec": {"params": GPARAMS}, "successes": [RESULT], "cli_error": "no cli"},
    {},
]:
    add("finish_resumed_grab", inp)

# acquire_resume_lock
for inp in [
    {}, {"fd": 5}, {"path": "/tmp/mbot/tasks.json"},
    {"path": "/tmp/mbot/tasks.json", "open_error": "perm"},
    {"path": "/tmp/mbot/tasks.json", "flock_error": True},
    {"path": "tasks.json", "new_fd": 9},
    {"error_stage": "os", "error_text": "io"},
]:
    add("acquire_resume_lock", inp)

# resume_grabs
def rec(rid, **kw):
    base = {"id": rid, "kind": "grab", "status": "running", "origin": "web",
            "spec": {"params": {**GPARAMS, "count": 1}, "notify": NOTIFY}}
    base.update(kw); return base
for inp in [
    {}, {"path": "/tmp/tasks.json", "records": [rec("t1")]},
    {"path": "/tmp/tasks.json", "lock": False, "records": [rec("t1")]},
    {"path": "/tmp/tasks.json", "migrate_error": "bad", "records": [rec("t1")]},
    {"path": "/tmp/tasks.json", "records": [rec("t1")],
     "successes_map": {"t1": [RESULT]}},
    {"path": "/tmp/tasks.json", "records": [rec("t1"), rec("t2")]},
    {"path": "/tmp/tasks.json", "records": [rec("t1")],
     "verified_map": {"t1": False}},
    {"path": "/tmp/tasks.json", "records": [
        rec("t1", origin="bot"), rec("t2", kind="dd"),
        rec("t3", status="done"), rec("t4", spec={}),
        rec("t5", spec={"params": "junk"}), rec("t6")]},
    {"records": [rec("t1", status="pending")]},
    {"path": "/tmp/tasks.json", "registry": "CUSTOM", "records": []},
    {"path": "/tmp/tasks.json", "records": [
        {"id": "t1", "kind": "grab", "status": "running",
         "spec": {"params": {**GPARAMS, "count": 2}}}] ,
     "successes_map": {"t1": [RESULT]}},
]:
    add("resume_grabs", inp)

# combinatorial padding: vary shapes/outcomes/stages deterministically
shapes = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "VM.Standard3.Flex", ""]
for i, shape in enumerate(shapes):
    for j, outcome in enumerate(["done", "ipv6", "timeout", ""]):
        add("notify_grab_success", {
            "ip": IP, "result": RESULT, "notify": NOTIFY,
            "params": {**PARAMS, "shape": shape, "dd": True,
                       "memory_gb": None if j % 2 else 6},
            "dd_password_present": True,
            "events": {"outcome": outcome}})
    for stage_name in ["cancelled", "quota", "other"]:
        add("run_grabber", {"params": {**GPARAMS, "shape": shape},
                            "error_stage": stage_name,
                            "error_text": f"err-{i}-{stage_name}",
                            "result": RESULT})
    add("start_grab", {"params": {**GPARAMS, "shape": shape, "name": f"机{i}"},
                       "region_label": "新加坡" if i % 2 else ""})
    add("notify_grab_failure", {"notify": NOTIFY,
                                "params": {**PARAMS, "shape": shape},
                                "reason": f"原因{i}"})
for n in range(30):
    add("oci_error_code", {"raw": f'{{"code": "Code{n}", "message": "m"}}'})
    add("pasted_keys_file", {"key": KEY, "validated": [KEY] * (n % 3 + 1),
                             "temp": f"/tmp/mbot-pasted-keys-{n:04d}.pub"})
    add("resume_grabs", {"path": "/tmp/tasks.json",
                         "records": [rec(f"t{k}") for k in range(n % 4)]})
    add("acquire_resume_lock", {"path": f"/tmp/dir{n}/tasks.json",
                                "new_fd": 3 + n})
for n in range(20):
    add("run_grabber", {"params": {**GPARAMS, "name": f"机{n}"},
                        "result": {**RESULT, "attempts": n, "releases": n % 3,
                                   "elapsed": 30 + n}})
    add("finish_resumed_grab", {"spec": {"params": GPARAMS},
                                "successes": [{**RESULT, "attempts": n}]})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
