#!/usr/bin/env python3
"""Randomized differential fuzz vs Python spec (seeded)."""
import json, pathlib, random, subprocess, sys
from batch3_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target/release/mbot-batch3-core"
rng = random.Random(20261225)
WORDS = [None, "", "arm", "amd", "intel", "ubuntu", "centos", "x", "VM.Standard.A1.Flex",
         "VM.Standard.E2.1.Micro", "BM.Standard.E5.192", "@", "203.0.113.9", True, False, 0, 3]
FORMS = [{}, {"cpu": "arm"}, {"cpu": "intel"}, {"os": "ubuntu"}, {"delays": [5, 50]},
         {"delays": []}, {"mode": "reserved_new"}, {"public_ip": False},
         {"mode": "reserved_existing", "reserved_ip_id": "id1"}]

def gen(op):
    w = lambda: rng.choice(WORDS)
    if op == "normalize_paid":
        return {"data": rng.choice([None, {}, {"paid": [w(), w()]}, {"paid": "x"}])}
    if op == "set_paid":
        return {"current": [str(w())], "profile": str(w()), "paid": rng.choice([True, False])}
    if op == "is_paid":
        return {"current": ["a", "b"], "profile": rng.choice(["a", "c"])}
    if op == "parse_int":
        return {"raw": rng.choice(["12", " x ", "-1", None, 5, "3.5"]), "what": "字段"}
    if op in ("resolve_shape", "resolve_arch", "resolve_delay", "cpu_label",
              "os_label", "delay_label", "pubip_display"):
        return {"form": rng.choice(FORMS)}
    if op == "image_region":
        return {"image_id": rng.choice([None, "ocid1.image.oc1.eu-frankfurt-1.aaaa", "x.y"])}
    if op == "region_of_availability_domain":
        return {"ad": rng.choice(["", "x:EU-FRANKFURT-1-AD-3", "-AD-1", "none"])}
    if op == "generate_display_name":
        return {"shape": rng.choice(["", "arm", "VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "BM.Standard.E5.192", "XVM.Standard.YBM.Standard.Z", "VM.Standard.VM.Standard.E4.Flex", None]), "ocpus": rng.choice([1, 4]), "memory_gb": rng.choice([6, 24]),
                "now_date": "2026-12-25", "now_timestamp": "20261225-120000"}
    if op == "normalize_script":
        return {"script": rng.choice([None, "", "echo a", "#!/bin/sh\nx", "#cloud-config\ny"])}
    if op == "ssh_key_display":
        return {"public_key": rng.choice([None, "", "ssh-rsa AAAAB3abcd u@h"]),
                "use_bot_key": rng.choice([True, False])}
    raise AssertionError(op)

OPS = ["normalize_paid", "set_paid", "is_paid", "parse_int", "resolve_shape",
       "resolve_arch", "image_region", "resolve_delay",
       "region_of_availability_domain", "generate_display_name",
       "normalize_script", "cpu_label", "os_label", "ssh_key_display",
       "delay_label", "pubip_display"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                                            ensure_ascii=False))
        total += 1
        try:
            got = json.loads(p.stdout).get("result")
        except Exception:
            got = None
        if p.returncode != 0 or got != expected:
            fails += 1
            print("FAIL", op, inp, "got", p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
