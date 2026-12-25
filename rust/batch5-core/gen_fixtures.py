#!/usr/bin/env python3
import json, pathlib
from batch5_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
CASES = []
def add(name, op, inp): CASES.append({"name": name, "op": op, "input": inp, "expected": dispatch(op, inp)})

for p in [0, 1, 2, 3, -1, 99, None, "1", "x"]:
    add(f"menu-{p}", "menu_page", {"page": p})
for s in ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "BM.Standard.E5.Flex",
          "", None, "VM.Standard.", "A1", "VM.Standard.VM.Standard.A1.Flex",
          ".Flex", "custom.shape.x"]:
    add(f"shape-{s}", "short_shape", {"shape": s})
INSTS = [
    {"display-name": "ARM_2026", "shape": "VM.Standard.A1.Flex", "public-ip": "203.0.113.10", "state": "RUNNING"},
    {"display-name": "amd1", "shape": "VM.Standard.E2.1.Micro", "state": "RUNNING"},
    {"display-name": "amd2", "shape": "VM.Standard.E2.1.Micro", "state": "stopped"},
    {"id": "ocid1.instance.oc1..abcdef123456", "shape": "VM.Standard.A1.Flex", "state": "TERMINATED"},
    {"id": "xy", "state": "PROVISIONING"},
    {},
    {"display-name": "", "id": "12345678", "shape": "", "state": ""},
    {"display-name": "n", "shape": "BM.Standard.E5.Flex", "public-ip": "", "state": "starting"},
    None,
]
for i, inst in enumerate(INSTS):
    add(f"btn-{i}", "instance_button_text", {"inst": inst})
URLS = [
    "https://api.day.app/fakeKey1234567890abcd/",
    "https://bark.example.com:8443/push/fakeKey1234",
    "http://192.0.2.1:8080/abcdefgh",
    "", None,
    "https://api.day.app/",
    "https://api.day.app",
    "api.day.app/fakeKey1234",
    "https://user:pass@bark.example.com/xyz98765?x=1#frag",
    "https://[::1]:8080/abcd1234",
    "https://[bad/abcd",
    "/only/path1234",
    "https://h/abc",
]
for i, u in enumerate(URLS):
    add(f"mask-{i}", "mask_bark_url", {"url": u})
CFGS = [
    {"url": "https://api.day.app", "key": "a" * 32},
    {"url": "https://api.day.app", "key": "a" * 31},
    {"url": "https://api.day.app", "key": "a" * 33},
    {"url": "", "key": "a" * 32},
    {"key": "a" * 32},
    {"url": "https://x"},
    {},
    None,
    {"url": "https://x", "key": 12345678901234567890123456789012},
]
for i, c in enumerate(CFGS):
    add(f"cfg-{i}", "bark_configured", {"cfg": c})

(HERE / "fixtures.json").write_text(json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "fixtures")
