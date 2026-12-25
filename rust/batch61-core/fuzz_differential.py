#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch61_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch61-core"
random.seed(61)
B = [True, False, None]
V = ["ocid1.bootvolume.oc1.ap-singapore-1.aaaaaaaavolume0001",
     "ocid1.bootvolume.oc1.ap-singapore-1.aaaaaaaavolume0002", None, "v-x"]
I = ["ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01", None, ""]
AD = ["Uocm:AP-SINGAPORE-1-AD-1", "Uocm:AP-SINGAPORE-1-AD-2", "", None]
STAGE = [None, "resolve_value", "resolve_oci", "payload_value",
         "payload_oci", "get_value", "get_oci", "current_value",
         "current_oci", "resize_value", "resize_oci", "action_value",
         "action_oci"]


def vol(r):
    return {"id": r(V), "display-name": r(["boot-1", None, "boot-2"]),
            "size-in-gbs": r([47, 50, None]),
            "vpus-per-gb": r([0, 10, 20]),
            "lifecycle-state": r(["AVAILABLE", "TERMINATED", None]),
            "availability-domain": r(AD),
            "time-created": "2026-12-01T00:00:00Z",
            "instance-id": r(I)}


def att(r):
    return {"id": r(["att-1", None]), "boot-volume-id": r(V),
            "instance-id": r(I),
            "lifecycle-state": r(["ATTACHED", "ATTACHING", "DETACHED",
                                  None])}


def cache(r):
    return [{"key": [r(["DEFAULT", "ACCOUNT2", None]),
                      r(["ap-singapore-1", "us-sanjose-1", None]),
                      r(["list", f"detail:{V[0]}"])],
             "expires": r([0, 500, 1000]),
             "payload": {"ok": True, "volumes": [], "volume": None}},
            "junk"]


def gen(op):
    r = random.choice
    if op == "clear_volumes_cache":
        return {"cache": cache(r),
                "profile": r(["DEFAULT", "ACCOUNT2", None, ""])}
    if op == "attachment_map":
        return {"volumes": [vol(r) for _ in range(r([0, 1, 3]))],
                "results": {AD[0]: {"error": r([None, "OCIError 合成"]),
                                    "attachments": [att(r), att(r)]},
                            AD[1]: {"attachments": [att(r)]}}}
    if op == "instance_name_map":
        return {"instances": [{"id": r(I), "display-name": r(["a", None])}
                              for _ in range(3)],
                "error": r([None, "OCIError 合成", ""])}
    if op == "format_volume":
        return {"volume": vol(r), "attachment": r([att(r), None]),
                "instance_name": r(["AMD_x", None])}
    if op == "format_volumes":
        return {"volumes": [vol(r) for _ in range(3)],
                "attachments": {V[0]: att(r)},
                "names": {I[0]: "AMD_x"}}
    if op == "volumes_payload":
        return {"cache": cache(r), "profile": r(["DEFAULT", None]),
                "region": r(["ap-singapore-1", None]),
                "refresh": r(B), "now": r([0, 500, 1000, 10.5]),
                "volumes": [{"id": V[0]}]}
    if op in ("orphans_route", "volumes_list_route"):
        return {"profile": r(["DEFAULT", None, ""]),
                "region": r(["ap-singapore-1", None]), "refresh": r(B),
                "default_profile": "DEFAULT",
                "cli_region": r(["ap-singapore-1", None]),
                "payload": {"volumes": [
                    {"lifecycleState": r(["AVAILABLE", "TERMINATED"]),
                     "attached": r(B)} for _ in range(3)]},
                "error_stage": r(STAGE), "error_text": r([None, "合成错误"])}
    if op == "volume_detail_route":
        return {"volume_id": V[0], "profile": r(["DEFAULT", None]),
                "region": "ap-singapore-1", "refresh": r(B),
                "default_profile": "DEFAULT",
                "cli_region": "ap-singapore-1", "cache": cache(r),
                "now": r([0, 500, 1000]), "volume": {"id": V[0]},
                "error_stage": r(STAGE), "error_text": "合成错误"}
    if op == "volume_resize_route":
        return {"volume_id": V[0], "size": r([40, 47, 100, 47.5]),
                "profile": r(["DEFAULT", None]),
                "region": "ap-singapore-1", "default_profile": "DEFAULT",
                "current": r([47, None, {"size-in-gbs": 47},
                              {"sizeInGBs": 50}]),
                "volume": {"id": V[0]}, "error_stage": r(STAGE),
                "error_text": "合成错误"}
    if op == "volume_vpus_route":
        return {"volume_id": V[0], "vpus": r([0, 10, 20]),
                "profile": r(["DEFAULT", None]),
                "region": "ap-singapore-1", "default_profile": "DEFAULT",
                "volume": {"id": V[0]}, "error_stage": r(STAGE),
                "error_text": "合成错误"}
    if op == "volume_delete_route":
        return {"volume_id": V[0], "profile": r(["DEFAULT", None]),
                "region": "ap-singapore-1", "default_profile": "DEFAULT",
                "error_stage": r(STAGE), "error_text": "合成错误"}
    return {}


fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        expected = OPS[op](inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
