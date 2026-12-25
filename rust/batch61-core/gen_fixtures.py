#!/usr/bin/env python3
import json, pathlib
from batch61_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

V1 = "ocid1.bootvolume.oc1.ap-singapore-1.aaaaaaaavolume0001"
V2 = "ocid1.bootvolume.oc1.ap-singapore-1.aaaaaaaavolume0002"
V3 = "ocid1.bootvolume.oc1.us-sanjose-1.aaaaaaaavolume0003"
I1 = "ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01"
I2 = "ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance02"
AD1, AD2 = "Uocm:AP-SINGAPORE-1-AD-1", "Uocm:AP-SINGAPORE-1-AD-2"
CACHE = [
    {"key": ["DEFAULT", "ap-singapore-1", "list"], "expires": 1000,
     "payload": {"ok": True, "volumes": []}},
    {"key": ["ACCOUNT2", "us-sanjose-1", "list"], "expires": 1000,
     "payload": {"ok": True, "volumes": [1]}},
    {"key": ["DEFAULT", "ap-singapore-1", f"detail:{V1}"], "expires": 900,
     "payload": {"ok": True, "volume": {"id": V1}}},
    "junk",
    {"key": "bad", "expires": 1, "payload": None},
]
for profile in [None, "DEFAULT", "ACCOUNT2", "NOPE", ""]:
    add("clear_volumes_cache", {"cache": CACHE, "profile": profile})
add("clear_volumes_cache", {"cache": None, "profile": "DEFAULT"})
add("clear_volumes_cache", {"cache": [], "profile": None})

VOLUMES = [
    {"id": V1, "display-name": "boot-1", "size-in-gbs": 47,
     "vpus-per-gb": 10, "lifecycle-state": "AVAILABLE",
     "availability-domain": AD1, "time-created": "2026-12-01T00:00:00Z",
     "instance-id": I1},
    {"id": V2, "display-name": "boot-2", "size-in-gbs": 50,
     "vpus-per-gb": 20, "lifecycle-state": "AVAILABLE",
     "availability-domain": AD1, "time-created": "2026-12-02T00:00:00Z"},
    {"id": V3, "display-name": "boot-3", "size-in-gbs": 100,
     "vpus-per-gb": 0, "lifecycle-state": "TERMINATED",
     "availability-domain": AD2, "time-created": "2026-12-03T00:00:00Z"},
    {"id": "vol-no-ad", "lifecycle-state": "AVAILABLE"},
    {"id": "vol-empty-ad", "availability-domain": ""},
    "junk",
]
ATT1 = {"id": "att-1", "boot-volume-id": V1, "instance-id": I1,
        "lifecycle-state": "ATTACHED"}
ATT1B = {"id": "att-1b", "boot-volume-id": V1, "instance-id": I2,
         "lifecycle-state": "ATTACHING"}
ATT2 = {"id": "att-2", "boot-volume-id": V2, "instance-id": I2,
        "lifecycle-state": "DETACHED"}
ATTN = {"id": "att-n", "instance-id": I1, "lifecycle-state": "ATTACHED"}
RESULTS = {
    AD1: {"error": None, "attachments": [ATT1, ATT2, ATT1B, ATTN, "junk"]},
    AD2: {"error": "OCIError 合成", "attachments": [
        {"id": "att-3", "boot-volume-id": V3, "instance-id": I2,
         "lifecycle-state": "ATTACHED"}]},
}
add("attachment_map", {"volumes": VOLUMES, "results": RESULTS})
add("attachment_map", {"volumes": VOLUMES,
                       "results": {AD1: {"attachments": [ATT1]}}})
add("attachment_map", {"volumes": [], "results": RESULTS})
add("attachment_map", {"volumes": None, "results": None})
add("attachment_map", {"volumes": VOLUMES, "results": {}})
add("attachment_map", {"volumes": [{"availability-domain": AD2},
                                   {"availability-domain": AD1},
                                   {"availability-domain": AD2}],
                       "results": RESULTS})

INSTANCES = [{"id": I1, "display-name": "AMD_2026-12-01"},
             {"id": I2, "display-name": "ARM_2026-12-02"},
             {"id": I1, "display-name": "AMD_renamed"},
             {"display-name": "no-id"}, "junk", {"id": "x"}]
for err in [None, "", "OCIError 合成", True]:
    add("instance_name_map", {"instances": INSTANCES, "error": err})
add("instance_name_map", {"instances": None, "error": None})

for vol, att, name in [
        (VOLUMES[0], ATT1, "AMD_2026-12-01"),
        (VOLUMES[0], ATT1B, "ARM_2026-12-02"),
        (VOLUMES[1], ATT2, "ARM_2026-12-02"),
        (VOLUMES[1], None, None),
        (VOLUMES[2], None, None),
        ({}, None, None),
        (None, None, None),
        (VOLUMES[0], {"id": "att-x", "lifecycle-state": "DETACHING"}, None),
        ({"id": V2, "instance-id": I2},
         {"id": "a", "instance-id": "", "lifecycle-state": "ATTACHED"},
         "fallback")]:
    add("format_volume", {"volume": vol, "attachment": att,
                          "instance_name": name})

ATTS = {V1: ATT1, V2: ATT2}
NAMES = {I1: "AMD_2026-12-01", I2: "ARM_2026-12-02"}
add("format_volumes", {"volumes": VOLUMES, "attachments": ATTS,
                       "names": NAMES})
add("format_volumes", {"volumes": [], "attachments": {}, "names": {}})
add("format_volumes", {"volumes": None, "attachments": None, "names": None})
add("format_volumes", {"volumes": VOLUMES[:2], "attachments": {V1: "junk"},
                       "names": {I1: "only"}})

FORMATTED = OPS["format_volumes"](
    {"volumes": VOLUMES[:3], "attachments": ATTS, "names": NAMES})["volumes"]
for refresh, now in [(False, 500), (False, 1000), (False, 1500),
                     (True, 500)]:
    add("volumes_payload",
        {"cache": CACHE, "profile": "DEFAULT", "region": "ap-singapore-1",
         "refresh": refresh, "now": now, "volumes": FORMATTED})
add("volumes_payload",
    {"cache": [], "profile": "ACCOUNT2", "region": "us-sanjose-1",
     "refresh": False, "now": 10, "volumes": []})
add("volumes_payload",
    {"cache": CACHE, "profile": None, "region": None, "refresh": False,
     "now": 10.5, "volumes": None})

PAYLOAD = {"ok": True, "profile": "DEFAULT", "region": "ap-singapore-1",
           "volumes": FORMATTED}
for op in ["orphans_route", "volumes_list_route"]:
    add(op, {"profile": "DEFAULT", "region": "ap-singapore-1",
             "refresh": False, "default_profile": "DEFAULT",
             "cli_region": "ap-singapore-1", "payload": PAYLOAD,
             "error_stage": None, "error_text": None})
    add(op, {"profile": None, "region": None, "refresh": True,
             "default_profile": "ACCOUNT2", "cli_region": "us-sanjose-1",
             "payload": PAYLOAD, "error_stage": None, "error_text": None})
    for stage in ["resolve_value", "resolve_oci", "payload_value",
                  "payload_oci"]:
        add(op, {"profile": "DEFAULT", "region": "ap-singapore-1",
                 "refresh": False, "default_profile": "DEFAULT",
                 "cli_region": "ap-singapore-1", "payload": PAYLOAD,
                 "error_stage": stage, "error_text": "合成错误"})
    add(op, {"profile": "", "region": "eu-frankfurt-1", "refresh": False,
             "default_profile": "DEFAULT", "cli_region": None,
             "payload": None, "error_stage": None, "error_text": None})

DETAIL_VOL = FORMATTED[0]
for refresh, now, stage in [(False, 500, None), (False, 900, None),
                            (True, 500, None), (False, 500, "get_oci"),
                            (False, 950, "get_value"), (False, 950, "get_oci"),
                            (False, 950, "resolve_value"),
                            (False, 950, "resolve_oci")]:
    add("volume_detail_route",
        {"volume_id": V1, "profile": "DEFAULT", "region": "ap-singapore-1",
         "refresh": refresh, "default_profile": "DEFAULT",
         "cli_region": "ap-singapore-1", "cache": CACHE, "now": now,
         "volume": DETAIL_VOL, "error_stage": stage,
         "error_text": "合成错误"})
add("volume_detail_route",
    {"volume_id": V2, "profile": None, "region": None, "refresh": False,
     "default_profile": "ACCOUNT2", "cli_region": "us-sanjose-1",
     "cache": [], "now": 0, "volume": FORMATTED[1], "error_stage": None,
     "error_text": None})

for size, current, stage in [
        (100, 47, None), (47, 47, None), (40, 47, None), (100, None, None),
        (100, {"size-in-gbs": 47}, None), (47, {"sizeInGBs": 47}, None),
        (100, 47, "resolve_value"), (100, 47, "resolve_oci"),
        (100, 47, "current_value"), (100, 47, "current_oci"),
        (100, 47, "resize_value"), (100, 47, "resize_oci"),
        (40, 47, "resize_value"), (100.5, 47.5, None), (47.5, 47.5, None)]:
    add("volume_resize_route",
        {"volume_id": V1, "size": size, "profile": "DEFAULT",
         "region": "ap-singapore-1", "default_profile": "DEFAULT",
         "current": current, "volume": DETAIL_VOL,
         "error_stage": stage, "error_text": "合成错误"})
add("volume_resize_route",
    {"volume_id": V1, "size": 100, "profile": None, "region": None,
     "default_profile": "ACCOUNT2", "current": 47, "volume": DETAIL_VOL,
     "error_stage": None, "error_text": None})

for stage in [None, "resolve_value", "resolve_oci", "action_value",
              "action_oci"]:
    add("volume_vpus_route",
        {"volume_id": V1, "vpus": 20, "profile": "DEFAULT",
         "region": "ap-singapore-1", "default_profile": "DEFAULT",
         "volume": DETAIL_VOL, "error_stage": stage,
         "error_text": "合成错误"})
    add("volume_delete_route",
        {"volume_id": V1, "profile": "DEFAULT", "region": "ap-singapore-1",
         "default_profile": "DEFAULT", "error_stage": stage,
         "error_text": "合成错误"})
add("volume_vpus_route",
    {"volume_id": V2, "vpus": 0, "profile": None, "region": None,
     "default_profile": "ACCOUNT2", "volume": FORMATTED[1],
     "error_stage": None, "error_text": None})
add("volume_delete_route",
    {"volume_id": V2, "profile": None, "region": None,
     "default_profile": "ACCOUNT2", "error_stage": None,
     "error_text": None})

add("volumes_body_required", {})
add("volumes_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
