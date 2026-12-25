#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch36_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch36-core"
random.seed(36)
OPS = ["normalize_targets", "delay_range", "assign_public_decision",
       "find_existing", "grabber_launch_args", "quota_checks",
       "verify_quota", "normalize_caps", "grabber_constants"]
NOW = 1798156800
SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
          "VM.Standard.E4.Flex", None, ""]
CREATED = ["2026-12-25T00:00:00Z", "2026-12-24T23:55:00+00:00",
           "2026-12-25T08:00:00+08:00", "2026-12-25T00:00:00",
           "not-a-time", None, "2026-02-30T00:00:00Z",
           "2026-12-24T23:59:59.500000Z"]
STATES = ["RUNNING", "PROVISIONING", "STARTING", "STOPPED", "", None,
          "running"]


def gen(op):
    if op == "normalize_targets":
        return {"target": random.choice(
            ["7J13", "", ["a", "", None, "b"], [], None, 7])}
    if op == "delay_range":
        vals = [None, 0, 10, 20, 25, 30, 10.5]
        return {"min_delay": random.choice(vals),
                "max_delay": random.choice(vals)}
    if op == "assign_public_decision":
        return {"reserved_id": random.choice([None, "rsv-1", ""]),
                "reserved_create": random.choice([None, True, False]),
                "assign": random.choice([True, False, None])}
    if op == "find_existing":
        items = [{"id": f"inst-{i}",
                  "lifecycle-state": random.choice(STATES),
                  "time-created": random.choice(CREATED)}
                 for i in range(random.randint(0, 4))]
        return {"items": items,
                "now_epoch": NOW + random.choice([-60, 0, 300, 900, 901])}
    if op == "grabber_launch_args":
        return {"cfg": {
            "compartment_id": "comp-1", "availability_domain": "AD-1",
            "shape": random.choice(SHAPES[0:3]), "image_id": "img-1",
            "subnet_id": "sub-1",
            "assign_public_ip": random.choice([True, False]),
            "display_name": "inst-a",
            "ssh_keys_file": random.choice([None, "/tmp/key.pub"]),
            "ocpus": random.choice([None, 1, 2, 4]),
            "memory_gb": random.choice([None, 6, 12, 24]),
            "boot_volume_size_gb": random.choice([None, 0, 47, 100]),
            "assign_ipv6": random.choice([True, False, None]),
            "user_data_file": random.choice([None, "/tmp/ud.sh"])}}
    if op == "quota_checks":
        return {"shape": random.choice(SHAPES),
                "ocpus": random.choice([None, 0, 1, 2, 4]),
                "memory": random.choice([None, 0, 6, 12, 24]),
                "boot_size": random.choice([None, 0, 47, 100])}
    if op == "verify_quota":
        results = []
        for _ in range(random.randint(0, 3)):
            if random.random() < 0.4:
                results.append({
                    "kind": "storage", "limit_name": "boot-volume-gb",
                    "need": random.choice([47, 100]), "unit": "GB",
                    "used_gb": random.choice([0, 141, 180, 200]),
                    "limit_gb": 200,
                    "error": random.choice([None, None, "boom"])})
            else:
                results.append({
                    "kind": "limits",
                    "limit_name": random.choice(
                        ["standard-a1-core-count",
                         "standard-a1-memory-count",
                         "standard-e2-micro-core-count"]),
                    "need": random.choice([1, 2, 12]),
                    "unit": random.choice(["核", "GB"]),
                    "avail": random.choice([None, 0, 1, 2, 12]),
                    "used": random.choice([0, 2, 4]),
                    "error": random.choice([None, None, "denied"])})
        return {"shape": random.choice(SHAPES), "checks_results": results}
    if op == "normalize_caps":
        vals = [None, 0, -1, 1, 100, "inf", 1.5, True]
        return {"max_attempts": random.choice(vals),
                "max_seconds": random.choice(vals)}
    return {}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
