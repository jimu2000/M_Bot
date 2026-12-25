#!/usr/bin/env python3
import json, pathlib, random, subprocess
from batch11_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch11-core"
random.seed(42)
STATES = ["RUNNING", "STOPPED", "TERMINATED", "PROVISIONING", "running", "", None]
SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "VM.Standard.X9.Flex", "", None]
def make(op):
    if op == "tail":
        return {"ocid": random.choice(["ocid1.instance.oc1..aaaa1234", "", None, "xy", "longer-id-9876"])}
    if op == "fmt_instance_list":
        return {"profile": random.choice(["甲", "乙"]),
                "instances": [{"lifecycle-state": random.choice(STATES)}
                              for _ in range(random.randint(0, 5))]}
    if op == "fmt_quota_summary":
        return {"profile": "甲", "summary": {
            "overall_ok": random.choice([True, False, None]),
            "ocpu_used": random.choice([0, 3, 4.5, None]), "ocpu_limit": 4,
            "memory_used_gb": random.choice([0, 18, 24.0]), "memory_limit_gb": 24,
            "count": random.choice([0, 1, 2]), "limit": 2,
            "used_gb": random.choice([47, 141.5]), "limit_gb": 200}}
    if op == "fmt_error":
        return {"kind": random.choice(["capacity", "rate_limit", "quota", "auth",
                "not_found", "oci", "x", None]),
                "detail": random.choice(["假详情", "", None])}
    inst = {"display-name": random.choice(["vm1", "a<b>&c", None, ""]),
            "id": random.choice(["ocid1.instance.oc1..zzzz9999", None, ""]),
            "shape": random.choice(SHAPES),
            "shape-config": random.choice([{"ocpus": 4, "memory-in-gbs": 24},
                {"ocpus": 1}, {}, None]),
            "lifecycle-state": random.choice(STATES),
            "availability-domain": random.choice(["AD-1", None]),
            "time-created": random.choice(["2026-12-25T10:11:12.345Z", "", None, "2026-01-01"])}
    if random.random() < 0.3:
        inst = {"data": inst}
    return {"inst": inst,
            "public_ip": random.choice(["203.0.113.10", None, ""]),
            "cpu_model": random.choice(["FakeCPU", None, ""]),
            "cpu_error": random.choice(["超时", None, ""]),
            "os_version": random.choice(["Debian 13", None, ""]),
            "has_root_password": random.choice([True, False]),
            "domains": random.choice([[], ["a.example.com"], ["a.example.com", "b<x>.example.com"], None]),
            "domain_status": random.choice([None, "ok", "partial", "unknown", "no_ip", "unbound"])}
ops = ["tail", "fmt_instance_list", "fmt_quota_summary", "fmt_error", "fmt_instance_detail"]
fails = total = 0
for _ in range(100):
    for op in ops:
        inp = make(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
            input=json.dumps({"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False))
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "want", expected)
print(f"fuzz {total-fails}/{total} matched")
raise SystemExit(1 if fails else 0)
