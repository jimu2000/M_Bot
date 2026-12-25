#!/usr/bin/env python3
import json, pathlib, random, subprocess, sys
from batch22_pure_spec import run_op
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch22-core"
random.seed(20261225)
NAMES = ["Debian-aarch64", "Debian-x86_64", "img-arm64", "img-amd64",
         "plain", "", None, "AARCH64-13"]
IDS = ["ocid1.image.oc1.ap-singapore-1.aaaa",
       "ocid1.image.oc1.us-chicago-1.bbbb",
       "ocid1.image.oc1.ap-singapore-1.xxxxxxxx", "", None, "id-1"]
REGIONS = ["ap-singapore-1", "AP-SINGAPORE-1", "us-chicago-1", "", None, " x "]

def gen(op):
    if op == "ocid_region":
        return {"image_id": random.choice(IDS + [123, "a.b.c.d.e"])}
    if op == "image_field":
        return {"item": random.choice([{"a": None, "b": 1}, {"a": 0}, {}, None]),
                "names": random.choice([["a", "b"], ["b"], [], None])}
    if op == "arch_from_name":
        return {"name": random.choice(NAMES + [7])}
    if op == "select_region_image":
        images = [{"display-name": random.choice(NAMES),
                   "id": random.choice(IDS),
                   "time-created": random.choice(
                       ["2026-01-01", "2026-02-01", "", None])}
                  for _ in range(random.randint(0, 5))]
        if random.random() < 0.1:
            images = {"not": "list"}
        return {"images": images, "region": random.choice(REGIONS),
                "arch": random.choice(["aarch64", "x86_64", "riscv", None]),
                "os_name": "Debian", "os_version": "13"}
    return {"lookup_ok": random.choice([True, False]),
            "lookup_value": random.choice(IDS),
            "lookup_error": "boom",
            "region": random.choice(REGIONS),
            "fallback_id": random.choice(IDS)}

OPS = ["ocid_region", "image_field", "arch_from_name",
       "select_region_image", "resolve_fallback"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = run_op(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"schema_version": 1, "op": op,
                                             "input": inp}, ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
