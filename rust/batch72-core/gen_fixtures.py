#!/usr/bin/env python3
import json, pathlib
from batch72_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

CACHE = [{"key": ["P1", "ap-singapore-1", "quota"], "expires": 130,
          "payload": {"ok": True, "profile": "P1", "count": 2}},
         {"key": ["P2", "us-ashburn-1", "list"], "expires": 50,
          "payload": {"ok": True, "backups": []}},
         {"key": ["P1", "ap-singapore-1", "list"], "expires": 999,
          "payload": {"ok": True, "profile": "P1", "backups": []}},
         {"key": "junk", "expires": 999, "payload": {}}]
BK = {"backupId": "ocid1.bootvolumebackup.oc1..aaaaaaa", "displayName": "bk1",
      "bootVolumeId": "ocid1.bootvolume.oc1..aaaaaaa", "sizeInGBs": 47,
      "lifecycleState": "AVAILABLE", "sourceType": "BOOT", "type": "FULL",
      "timeCreated": "2026-12-25T10:00:00Z",
      "imageId": "ocid1.image.oc1..aaaaaaa"}
BK_OLD = {"id": "b-old", "display-name": "old", "boot-volume-id": "v-old",
          "size-in-gbs": 50, "lifecycle-state": "CREATING",
          "source-type": "BOOT", "time-created": "2026-12-24T09:00:00Z",
          "image-id": "img-old"}
OLDEST = {"id": "b1", "name": "first", "time_created": "2026-12-01T00:00:00Z"}

for inp in [{"cache": CACHE, "profile": None}, {"cache": CACHE, "profile": "P1"},
            {"cache": CACHE, "profile": "PX"}, {"cache": [], "profile": "P1"},
            {"cache": None}, {"profile": "P1"}]:
    add("clear_boot_cache", inp)
for inp in [{"backup": BK}, {"backup": BK_OLD}, {"backup": {}},
            {"backup": {**BK, "sizeInGBs": 0}},
            {"backup": {**BK_OLD, "type": "INCREMENTAL"}},
            BK, {}]:
    add("format_backup", inp)
for inp in [{"value": "2026-12-25T18:30:00.000Z"}, {"value": "2026-12-25"},
            {"value": ""}, {"value": None}, {"value": 0},
            {"value": "2026-12-25 18:30:00"}, {"value": "shortT"},
            {"value": 1234567890123456}]:
    add("fmt_backup_time", inp)
for inp in [{"body_shape": "VM.Standard.A1.Flex", "ocpus": 2, "memory": 12},
            {"body_shape": "VM.Standard.A1.Flex"},
            {"body_shape": "VM.Standard.E4.Flex", "ocpus": 0, "memory": 0},
            {"body_shape": "VM.Standard.E2.1.Micro", "ocpus": 1, "memory": 1},
            {"body_shape": "auto", "detected": {"shape": "VM.Standard.A1.Flex",
                                                "ocpus": 4, "memory": 24}},
            {"body_shape": "auto", "detected": {"shape": "VM.Standard.A1.Flex"}},
            {"detected": ["VM.Standard.E2.1.Micro", 1, 1]},
            {"detected": {"shape": "VM.Standard.E2.1.Micro"}},
            {"body_shape": None}, {"body_shape": ""}, {}]:
    add("resolve_restore_shape", inp)
Q = {"profile": "P1", "region": "ap-singapore-1", "cache": CACHE, "now": 100,
     "paid": False, "count": 3, "limit": 5, "full": False, "oldest": OLDEST}
for inp in [Q, {**Q, "refresh": True}, {**Q, "now": 130}, {**Q, "now": 129},
            {**Q, "refresh": True, "paid": True, "full": True},
            {**Q, "refresh": True, "full": True, "count": 5},
            {**Q, "refresh": True, "oldest": None},
            {**Q, "profile": None, "default": "P9", "refresh": True},
            {**Q, "error_stage": "resolve_value", "error_text": "bad prof"},
            {**Q, "error_stage": "resolve_oci", "error_text": "down"},
            {**Q, "refresh": True, "error_stage": "value",
             "error_text": "quota bad"},
            {**Q, "refresh": True, "error_stage": "oci",
             "error_text": "oci down"}]:
    add("boot_quota_route", inp)
for inp in [{"body": {"paid": True}, "profile": "P1"},
            {"body": {"paid": False}, "profile": None, "default": "P2"},
            {"paid": True, "profile": "P1"},
            {"body": {}, "profile": "P1"},
            {"body": {"paid": True}, "profile": "P1",
             "error_stage": "value", "error_text": "nope"}]:
    add("set_paid_route", inp)
for inp in [{"body": {"ids": ["b1", "b2", "b3"]}, "profile": "P1",
             "results": {"b2": {"ok": False, "error": "raw secret-ish",
                                "sanitized": "delete failed"}}},
            {"body": {"ids": ["b1"]}, "profile": "P1", "results": {}},
            {"body": {"ids": []}, "profile": "P1"},
            {"body": {}, "profile": "P1"},
            {"ids": ["b1", "b2"], "profile": None, "default": "P2",
             "results": {"b1": {"error": "x"}, "b2": {"error": "y"}},
             "sanitized": "sanitized msg"},
            {"body": {"ids": ["b1"]}, "profile": "P1",
             "error_stage": "resolve_value", "error_text": "bad"}]:
    add("delete_backup_batch_route", inp)
L = {"profile": "P1", "region": "ap-singapore-1", "cache": CACHE, "now": 100,
     "backups": [BK, BK_OLD]}
for inp in [L, {**L, "refresh": True}, {**L, "backups": []},
            {**L, "profile": "P2", "region": "us-ashburn-1", "now": 10},
            {**L, "refresh": True, "error_stage": "oci",
             "error_text": "list down"},
            {**L, "error_stage": "resolve_value", "error_text": "bad"}]:
    add("list_backups_route", inp)
C = {"body": {"volume": "v1", "display": "bk", "type": "FULL"},
     "profile": "P1", "paid": False, "count": 2, "limit": 5,
     "full": False, "oldest": OLDEST, "backup": BK}
for inp in [C, {**C, "paid": True, "full": True, "count": 9},
            {**C, "full": True, "count": 5},
            {**C, "full": True, "count": 5,
             "body": {"volume": "v1", "type": "INCREMENTAL"}},
            {**C, "full": True, "count": 5, "oldest": None},
            {**C, "validated_type": "INCREMENTAL", "full": True, "count": 5},
            {**C, "error_stage": "validate_value",
             "error_text": "bad type"},
            {**C, "error_stage": "resolve_oci", "error_text": "down"},
            {**C, "error_stage": "oci", "error_text": "create down"},
            {**C, "body": {"volume": "v1"}, "backup": BK_OLD}]:
    add("create_backup_route", inp)
for inp in [{"id": "b1", "profile": "P1", "confirm": True},
            {"id": "b1", "profile": "P1", "body": {"confirm": True}},
            {"id": "b1", "profile": "P1"},
            {"id": "b1", "profile": None, "default": "P2", "confirm": True},
            {"id": "b1", "profile": "P1", "confirm": True,
             "error_stage": "value", "error_text": "in use"},
            {"id": "b1", "profile": "P1", "confirm": True,
             "error_stage": "oci", "error_text": "down"}]:
    add("delete_backup_route", inp)
R = {"id": "b1", "profile": "P1",
     "body": {"confirm": True, "display": "restored1"},
     "backup": BK, "shape_tuple": ["VM.Standard.A1.Flex", 1, 6],
     "can_ok": True,
     "defaults": {"ad": "xxxx:AP-SINGAPORE-1-AD-2",
                  "subnet": "ocid1.subnet.oc1..aaaaaaa",
                  "keys": "/home/u/.ssh/k.pub"},
     "result": {"instance": "i1", "boot_volume": "bv1"}}
for inp in [R, {**R, "body": {"confirm": False}},
            {**R, "cap_error": "A1 cap reached"},
            {**R, "shape_tuple": ["VM.Standard.E2.1.Micro", 1, 1],
             "cap_error": "ignored"},
            {**R, "can_ok": False, "can_reason": "no quota"},
            {**R, "defaults": {"ad": "xxxx:AP-SINGAPORE-1-AD-1",
                               "subnet": "ocid1.subnet.oc1..aaaaaaa"}},
            {**R, "defaults": {"ad": "ad2",
                               "subnet": "ocid1.subnet.oc1..xxxxxxxx"}},
            {**R, "defaults": {"ad": "ad2", "subnet": "sn1",
                               "keys": "/path/to/keys.pub"}},
            {**R, "body": {"confirm": True,
                           "availability_domain": "ad9",
                           "subnet_id": "sn9", "keys": "/home/u/k.pub",
                           "assign": False}},
            {**R, "backup": BK_OLD, "body": {"confirm": True}},
            {**R, "error_stage": "oci", "error_text": "restore down"},
            {**R, "error_stage": "get_value", "error_text": "not found"}]:
    add("restore_backup_route", inp)
add("boot_body_defaults", {})
add("boot_constants", {})
for n in range(8):
    add("format_backup", {"backup": {**BK, "displayName": f"bk{n}",
                                     "sizeInGBs": 47 + n}})
    add("fmt_backup_time", {"value": f"2026-12-{10+n}T0{n}:15:00Z"})
    add("resolve_restore_shape",
        {"body_shape": "VM.Standard.A1.Flex", "ocpus": n, "memory": n * 6})
    add("boot_quota_route", {**Q, "refresh": True, "count": n,
                             "full": n >= 5})
    add("delete_backup_batch_route",
        {"body": {"ids": [f"b{n}", "bx"]}, "profile": "P1",
         "results": {"bx": {"ok": False, "sanitized": "no"}}})
(HERE / "fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
print(len(cases), "fixtures")
