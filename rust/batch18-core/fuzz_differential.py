#!/usr/bin/env python3
"""Randomized differential: Rust vs Python spec, 100 rounds x 15 ops."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch18_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch18-core"
random.seed(20261225)
IDS = ["i1", "i2", "pending:abcd1234", "", None]
PWS = ["FakePass1234", "enc:v1:fake", "", None, "short1",
       "Fake`Pass1234", "123456789012", "FakePassWord!!"]
PORTS = [22, 16789, 0, 65536, "22", 22.9, True, None, "abc"]
IPS = ["203.0.113.10", "203.0.113.11", "", None]
TIMES = ["2026-12-25T00:00:00+00:00", "2025-12-01T00:00:00Z",
         "2025-12-24T08:00:00+08:00", "2025-12-18T00:00:00",
         "not-a-date", None, 123]

def entry():
    return {"ip": random.choice(IPS),
            "root_password": random.choice(PWS),
            "updated_at": random.choice(TIMES),
            "instance_name": random.choice(["甲机", "乙机", None, ""]),
            "ssh_port": random.choice(PORTS),
            "pending_grab": random.choice([True, False, None])}

def data():
    return random.choice([
        None, {},
        {"i1": entry(), "i2": entry()},
        {"i1": entry(), "pending:abcd1234": entry(), "x": "y"}])

def gen(op):
    if op == "is_encrypted":
        return {"value": random.choice(PWS + [123])}
    if op == "validate_root_password_strength":
        return {"password": random.choice(PWS)}
    if op == "names_by_ip":
        return {"data": data()}
    if op == "credential_tail":
        return {"instance_id": random.choice(IDS + ["fakewxyz"])}
    if op == "valid_port":
        return {"port": random.choice(PORTS)}
    if op == "save_credential":
        return {"data": data(), "instance_id": random.choice(IDS),
                "password": random.choice(PWS),
                "ip": random.choice(IPS),
                "name": random.choice(["新机", "", None]),
                "ssh_port": random.choice(PORTS),
                "updated_at": random.choice(TIMES)}
    if op == "get_ssh_port":
        return {"entry": random.choice([entry(), None, {}])}
    if op == "update_ssh_port":
        return {"data": data(), "instance_id": random.choice(IDS),
                "ssh_port": random.choice(PORTS),
                "ip": random.choice(IPS),
                "name": random.choice(["新机", "", None]),
                "updated_at": random.choice(TIMES)}
    if op == "update_ip":
        return {"data": data(), "instance_id": random.choice(IDS),
                "ip": random.choice(IPS),
                "updated_at": random.choice(TIMES)}
    if op == "delete_credential":
        return {"data": data(), "instance_id": random.choice(IDS)}
    if op == "prune_credentials":
        return {"data": data(),
                "keep_ids": random.sample(["i1", "i2", "x"], random.randint(0, 3))}
    if op == "pending_key":
        return {"ref": random.choice(["abcd1234", "x", ""])}
    if op == "pending_expired":
        return {"entry": random.choice([entry(), None, {}]),
                "now_epoch": random.choice([1766620800, 1766620800 + 86400 * 30]),
                "max_age": random.choice([None, 604800, 1, 86400 * 365])}
    if op == "prune_pending":
        return {"data": data(),
                "now_epoch": random.choice([1766620800, 1766620800 + 86400 * 30]),
                "max_age": random.choice([None, 604800, 1])}
    return {"ref": random.choice(["abcd1234", "ab-c_d123", "short", None,
                                   "a" * 65, "ab cd1234"])}

OPS = ["is_encrypted", "validate_root_password_strength", "names_by_ip",
       "credential_tail", "valid_port", "save_credential", "get_ssh_port",
       "update_ssh_port", "update_ip", "delete_credential",
       "prune_credentials", "pending_key", "pending_expired",
       "prune_pending", "valid_pending_ref"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
