#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch32_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

B = lambda i, **kw: dict({"id": f"vol-{i}", "display-name": f"disk-{i}",
                          "size-in-gbs": 50, "lifecycle-state": "AVAILABLE",
                          "availability-domain": "AD-1",
                          "time-created": "2026-01-01"}, **kw)
add("boot-full", "simplify_boot_volume",
    {"item": B(1, **{"instance-id": "inst-1", "vpus-per-gb": 10, "x": 1})})
add("boot-plain", "simplify_boot_volume", {"item": B(2)})
add("boot-vpu0", "simplify_boot_volume", {"item": B(3, **{"vpus-per-gb": 0})})
add("boot-inst-empty", "simplify_boot_volume",
    {"item": B(4, **{"instance-id": "", "vpus-per-gb": None})})
add("boot-empty", "simplify_boot_volume", {"item": {}})
add("boot-null", "simplify_boot_volume", {"item": None})

add("vols", "simplify_volumes", {"items": [B(1), B(2, **{"extra": 9})]})
add("vols-empty", "simplify_volumes", {"items": []})
add("vols-null", "simplify_volumes", {"items": None})
add("vols-partial", "simplify_volumes", {"items": [{"id": "vol-9"}]})

A = [{"id": "att-1", "boot-volume-id": "vol-1", "instance-id": "inst-1",
      "lifecycle-state": "ATTACHED", "x": 1},
     {"id": "att-2", "boot-volume-id": "vol-2", "instance-id": "inst-2",
      "lifecycle-state": "DETACHED"}]
add("attach-noid", "simplify_attachments", {"items": A, "include_id": False})
add("attach-id", "simplify_attachments", {"items": A, "include_id": True})
add("attach-null", "simplify_attachments", {"items": None, "include_id": True})
add("attach-truthy", "simplify_attachments", {"items": A, "include_id": 1})

V = [B(1), B(2), B(3, **{"lifecycle-state": "PROVISIONING"}),
     B(4, **{"instance-id": "inst-4"}),
     B(5, **{"lifecycle-state": "available"}), B(6)]
add("orphan", "orphan_volumes", {"volumes": V, "attachments": A})
add("orphan-attaching", "orphan_volumes", {"volumes": V, "attachments": [
    {"boot-volume-id": "vol-6", "lifecycle-state": "ATTACHING"}]})
add("orphan-none-att", "orphan_volumes", {"volumes": V, "attachments": []})
add("orphan-null", "orphan_volumes", {"volumes": None, "attachments": None})

add("total", "total_gb", {"volumes": [
    B(1), B(2, **{"size-in-gbs": 100, "lifecycle-state": "TERMINATED"}),
    B(3, **{"size-in-gbs": 25, "lifecycle-state": "TERMINATING"}),
    B(4, **{"size-in-gbs": None}), B(5, **{"size-in-gbs": 0})]})
add("total-empty", "total_gb", {"volumes": []})
add("total-null", "total_gb", {"volumes": None})
add("total-float", "total_gb", {"volumes": [B(1, **{"size-in-gbs": 50.5})]})

for i, v in enumerate([50, 1, "50", " 50 ", "+50", "1_000", 50.9, -3, 0,
                       "0", "-1", "abc", "", None, True, False, "5_0",
                       "_50", "50_", "5__0", 50.0, "  -7 "]):
    add(f"resize-{i}", "validate_resize", {"size": v})

for i, v in enumerate([10, 20, 30, "10", 10.9, 15, 0, -10, "abc", None,
                       True, " 20 ", "1_0", 30.0]):
    add(f"vpus-{i}", "validate_vpus", {"value": v})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
