#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
from batch19_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch19-core"
random.seed(19)
IPS = ["203.0.113.10", "203.0.113.11", "198.51.100.7", "", None, "none"]
PORTS = [22, 16789, 2222, 0, 65535, 65536, "22", "abc", "", None, True, 22.9]
FPS = ["aa:bb:cc", "AABB", "", None, "11:22:33", [0, 255], "zz"]
PWS = ["FakePass-1234", "a b", "a:b;c", "", None,
       "550e8400-e29b-41d4-a716-446655440000", "x\ty", "x\x02y"]
def rnd_input(op):
    if op == "parse_protected_dd_env":
        return {"raw": random.choice([None, "", "none",
                ",".join(random.choice(IPS[:3]) for _ in range(random.randint(0, 3)))])}
    if op == "is_protected_dd_ip":
        return {"ip": random.choice(IPS),
                "protected": random.sample(IPS[:3], random.randint(0, 3))}
    if op in ("validate_ssh_port", "normalize_ssh_port"):
        return {"port": random.choice(PORTS)}
    if op == "ssh_ports_to_try":
        return {"recorded": random.choice(PORTS)}
    if op == "normalize_fingerprint":
        return {"fingerprint": random.choice(FPS)}
    if op == "host_key_label":
        return {"host": random.choice(IPS), "port": random.choice(PORTS)}
    if op == "pin_host_key":
        store = random.choice([None, {}, {"203.0.113.10:22": "aabbcc"}])
        return {"store": store, "host": "203.0.113.10",
                "port": random.choice([22, None]),
                "fingerprint": random.choice(FPS),
                "expected": random.choice([None, "aa:bb:cc", "11:22"])}
    if op == "drop_host_key":
        return {"store": random.choice([None, {}, {"203.0.113.10:22": "aabb"}]),
                "ip": random.choice(IPS), "port": random.choice([22, None])}
    return {"password": random.choice(PWS)}
OPS = ["parse_protected_dd_env", "is_protected_dd_ip", "validate_ssh_port",
       "normalize_ssh_port", "ssh_ports_to_try", "normalize_fingerprint",
       "host_key_label", "pin_host_key", "drop_host_key",
       "validate_dd_password"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = rnd_input(op)
        expected = dispatch(op, inp)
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
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
