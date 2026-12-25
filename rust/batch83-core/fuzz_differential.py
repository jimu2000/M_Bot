#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch83_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch83-core"
random.seed(83)
IP = "203.0.113.10"
KEY = "ssh-ed25519 AAAAC3NzaCfake guard@example"
RESULT = {"id": "ocid1.instance.oc1..aaaaaaaafake", "name": "甲机", "ip": IP,
          "attempts": 3, "releases": 1, "elapsed": 65}
PARAMS = {"name": "甲机", "shape": "VM.Standard.A1.Flex", "profile": "DEFAULT",
          "region": "ap-singapore-1", "ocpus": 1, "memory_gb": 6,
          "boot_gb": 47, "ad": "xxxx:AP-SINGAPORE-1-AD-1",
          "image": "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake",
          "subnet": "ocid1.subnet.oc1..aaaaaaaafake",
          "ssh_keys_file": "/home/u/keys.pub"}
REC = {"id": "t1", "kind": "grab", "status": "running", "origin": "web",
       "spec": {"params": PARAMS, "notify": {"token_present": True}}}

def gen(op):
    r = random.choice
    shape = r(["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
               "VM.Standard3.Flex", ""])
    params = {**PARAMS, "shape": shape, "dd": r([True, False]),
              "password_present": r([True, False]),
              "memory_gb": r([6, None, 1]), "ocpus": r([1, None, 2]),
              "ipv6": r([True, False]), "count": r([1, 2, None])}
    return {
        "task": r([{"label": "抢机甲"}, {}, None]),
        "params": r([params, {}, None]),
        "result": r([RESULT, {**RESULT, "ip": None}, {}, None]),
        "notify": r([{"token_present": True, "chat": 1001}, {}, None]),
        "notify_present": r([True, False]),
        "ip": r([IP, None, ""]),
        "previous": r([{"id": "old1"}, "old2", None]),
        "previous_error": r([True, False]),
        "previous_port": r([22, 22022, None]),
        "save_error": r([None, "disk full"]),
        "outcome": r([None, {"errors": ["tg down"]}, ["x"], {}]),
        "paid_outcome": r([None, {"errors": ["bark down"]}]),
        "dd_password_present": r([True, False]),
        "password_present": r([True, False]),
        "payload": r([{"keys": [KEY], "guard_present": True}, {}, None]),
        "expected_ipv6": r([True, False, None]),
        "ipv6_assigned": r([True, False]),
        "enabled": r([True, False, None]),
        "events": r([{"outcome": "done", "actual_port": 16789},
                     {"outcome": "ipv6"}, {"outcome": "timeout"},
                     {"cpu": "failed"}, {"cpu": "unavailable"}, {}, None]),
        "error_stage": r([None, "cancelled", "quota", "other", "value",
                          "cli", "migrate", "os", "spec"]),
        "error_text": r([None, "boom", '{"code": "LimitExceeded"} 容量不足']),
        "reason": r([None, "容量不足"]),
        "raw": r(['{"code": "LimitExceeded"}', "none", "", None]),
        "key": r([KEY, "", None]),
        "validated": r([[KEY], True, False, None]),
        "temp": r([None, "/tmp/mbot-pasted-keys-ab12.pub"]),
        "unlink_error": r([True, False]),
        "compartment": r(["ocid1.compartment.oc1..aaaaaaaafake", None]),
        "resume_spec": r([None, {"params": PARAMS}]),
        "spec": r([None, {"params": PARAMS, "notify": {"token_present": True}}, {}]),
        "spec_error": r([None, "disk full"]),
        "allowed": r([["Intel"], [], None]),
        "filtering": r([True, False]),
        "applies": r([True, False, None]),
        "boot_guard": r([True, False]),
        "target": r([["Intel"], None, []]),
        "hook": r([True, False, None]),
        "code": r([None, "InternalError"]),
        "stop_set": r([True, False]),
        "progress_error": r([None, "io"]),
        "successes": r([None, {"count": 1}, [RESULT], []]),
        "prefix": r([None, "定时", ""]),
        "resolved": r([None, "ocid1.image.oc1.ap-singapore-1.bbbbbbbbfake"]),
        "region_label": r([None, "新加坡", ""]),
        "task_id": r([None, "t42"]),
        "record": r([REC, {}, None]),
        "records": r([[REC], [REC, {**REC, "id": "t2"}], [], None]),
        "verified": r([True, False, None]),
        "verified_map": r([{}, {"t1": False}]),
        "successes_map": r([{}, {"t1": [RESULT]}]),
        "resolve_error": r([None, "凭据坏"]),
        "cli_error": r([None, "no cli"]),
        "migrate_error": r([None, "bad"]),
        "fd": r([None, 5]),
        "new_fd": r([None, 9]),
        "path": r([None, "/tmp/mbot/tasks.json", "tasks.json"]),
        "open_error": r([None, "perm"]),
        "flock_error": r([True, False]),
        "registry": r([None, "CUSTOM"]),
        "lock": r([True, False, None]),
        "cli_region": r([None, "ap-singapore-1"]),
    }

fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, payload, p.stdout.strip(), "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
