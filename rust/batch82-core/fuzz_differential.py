#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch82_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch82-core"
random.seed(82)
KEY = "ssh-ed25519 AAAAC3NzaCfake guard@example"
KEY2 = "ssh-rsa AAAAB3NzaCfake user@example"
IMG = "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake"
REC = {"id": "t1", "kind": "dd", "detail": "实例 i1 DD", "label": "DD · i1",
       "status": "running", "log": ["开始"], "result": None}

def gen(op):
    r = random.choice
    return {
        "plans": r([[], [{"name": "甲", "ocpus": 1}], [{"b": 2, "a": [1, None]}]]),
        "key": r(["fake-key", "", None]), "key_present": r([True, False, None]),
        "data": r([{"version": 1, "plans": [], "signature": "00"}, None, {}]),
        "path": r(["/home/u/keys.pub", "/etc/keys.pub", "", "x.txt"]),
        "resolved": r([None, "/home/u/.oci/keys.pub"]),
        "require": r([True, False]), "exists": r([True, False]),
        "size": r([100, 70000, None]),
        "lines": r([[KEY], [KEY, "bad"], [], None]),
        "file": r(["/tmp/tasks.json", None]),
        "store_path": r(["/tmp/store.json", None]),
        "kind": r(["dd", "change-ip", ""]), "detail": r(["d", ""]),
        "label": r(["l", ""]), "task_id": r(["t9", None]),
        "record": r([REC, {**REC, "status": "done"}, None]),
        "records": r([[REC], [], None]),
        "has_stop": r([True, False]),
        "events": r([{"t1": True}, {"outcome": "done"},
                     {"outcome": "cancelled"}, {"outcome": "timeout"}, {}]),
        "fields": r([{"status": "done"}, {}, None]),
        "value": r(["日志", "done", {"port": 22}, None]),
        "request_result": r([True, False]),
        "delete_result": r([True, False]),
        "pub": r([KEY, "", None]), "guard": r([KEY, "bogus", None]),
        "guard_error": r([True, None]), "guard_valid": r([True, False]),
        "keys": r([[KEY, KEY2], [], None]),
        "user_keys": r([[KEY2], [], None]),
        "identities": r([[], ["ssh-ed25519 AAAAC3NzaCfake"]]),
        "install": r([True, False]),
        "existing": r([None, [], ["vps_security_guard"]]),
        "bark": r([{"key_present": True, "server": "https://bark.example",
                    "device": "dev1"}, {}, None]),
        "bark_error": r([True, None]),
        "file_lines": r([[KEY2], ["bad"], [], None]),
        "file_error": r([True, None]),
        "public_keys": r([[KEY2], ["bad"], [], None]),
        "user_script": r(["echo hi", "", None]),
        "security_script": r(["# sec", "", None]),
        "id": r(["i1", IMG, "debian-aarch64", "debian-x86", "", None]),
        "image_id": r([IMG, None]),
        "region": r(["ap-singapore-1", "us-sanjose-1", None]),
        "cli_region": r(["ap-singapore-1", None]),
        "compartment": r([True, False]), "callable": r([True, False]),
        "table": r([{"aarch64": IMG}, {}, None]),
        "resolved_img": None, "resolved": r([IMG, None]),
        "params": r([{"dd": True, "port": 2200}, {"dd": False}, None]),
        "dd": r([True, False]), "normalized": r([2222, None]),
        "cli_present": r([True, False]), "new": r([16789, 22]),
        "old": r([22, None]),
        "result": r([{"status": "ok", "removed": 1}, {}, None]),
        "log": r([True, False]),
        "tasks": r([[REC], [], None]), "kinds": r([["dd"], None]),
        "name": r(["甲", "", None]), "ip": r(["203.0.113.1", None]),
        "state": r(["RUNNING", "STOPPED", None]),
        "shape": r(["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", None]),
        "enabled": r([True, False]), "configured": r([True, False]),
        "protected": r([True, False]), "ip_error": r([True, None]),
        "blocking": r([None, {"kind": "dd", "id": "t1"}]),
        "password_present": r([True, False]),
        "stored_present": r([True, False]),
        "password_error": r([None, "太短"]),
        "recorded": r([2200, None]),
        "token_present": r([True, False]), "chat": r(["c1", None]),
        "lang": r(["zh", "en", None]),
        "payload": r([{"keys": [KEY]}, {}, None]),
        "error": r([True, None]), "error_stage": r(["os", "value", None]),
        "error_text": r(["坏", "", None]),
    }

fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        # resolved doubles as keys-file resolved and image resolved; keep both
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            if fails <= 5:
                print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
