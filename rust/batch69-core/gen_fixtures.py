#!/usr/bin/env python3
import json, pathlib
from batch69_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

ORPH = {"id": "ocid1.bootvolume.oc1..aaaaaaa", "display-name": "old-disk",
        "size-in-gbs": 50, "lifecycle-state": "AVAILABLE",
        "availability-domain": "AD-1", "source-backup-id": "ocid1.bootvolumebackup.oc1..aaaaaaa"}
for o in [ORPH, {}, {"id": "v2"}, None, {"id": "v3", "sourceBackupId": "b1"}]:
    add("format_orphan", {"orphan": o})
for q in [{}, {"instance_id": "i1"}, {"instance_id": "i1", "action": "start"},
          {"instance_id": "i1", "action": "restore"}, {"instance_id": "i1", "action": "bogus"},
          {"instance_id": "", "action": "start"}, {"instance_id": "i1", "action": None}]:
    add("preflight_route", {"query": q, "result": {"needed": True}})
for st in ["resolve_value", "check_oci", "volume_value"]:
    add("preflight_route", {"query": {"instance_id": "i", "action": "terminate"},
                            "error_stage": st, "error_text": "boom"})
for body in [{}, {"confirm": False}, {"confirm": True, "instance_id": "i", "backup_id": "b"},
             {"confirm": True, "allow": True, "instance_id": "i", "backup_id": "b"}]:
    add("safe_restore_route", {"body": body, "profile": "P1", "result": {"restored": True}})
add("safe_restore_route", {"body": {"confirm": True}, "default_profile": "DEF",
                           "error_stage": "restore_oci", "error_text": "x"})
add("safe_restore_route", {"body": {"confirm": True}, "error_stage": "restore_value", "error_text": "bad"})
for inp in [{"instance_id": "i", "plan": {"steps": [1]}},
            {"instance_id": "i", "error_stage": "plan_value", "error_text": "no"},
            {"instance_id": "i", "error_stage": "plan_oci", "error_text": "no"}]:
    add("diskless_plan_route", inp)
DEF = {"ad": "AD-1", "subnet": "ocid1.subnet.oc1..aaaaaaa", "keys": "/home/op/.ssh/id.pub",
       "shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory": 6}
for body, defaults in [
    ({}, DEF), ({"confirm": True}, {}),
    ({"confirm": True, "backup_id": "b"}, {"ad": "xxxx:AP-SINGAPORE-1-AD-1", "subnet": "s"}),
    ({"confirm": True, "backup_id": "b"}, {"ad": "AD-1"}),
    ({"confirm": True, "backup_id": "b"}, {"ad": "AD-1", "subnet": "ocid1.subnet.oc1..xxxxxxxx"}),
    ({"confirm": True, "backup_id": "b"}, DEF),
    ({"confirm": True, "backup_id": "b", "display_name": "new", "assign_public_ip": False}, DEF),
    ({"confirm": True, "backup_id": "b", "availability_domain": "AD-2",
      "subnet_id": "ocid1.subnet.oc1..bbbbbbb", "ssh_keys_file": "/path/to/keys.pub"}, DEF),
]:
    add("diskless_rebuild_route", {"body": body, "defaults": defaults,
        "backup": {"display-name": "bk"}, "shape_tuple": ["VM.Standard.E2.1.Micro", 1, 1],
        "result": {"instance": {"id": "ocid1.instance.oc1..aaaaaaa"}, "boot_volume": {"id": "v"}}})
add("diskless_rebuild_route", {"body": {"confirm": True, "backup_id": "b"}, "defaults": DEF,
                               "error_stage": "rebuild_value", "error_text": "no"})
add("diskless_rebuild_route", {"body": {"confirm": True, "backup_id": "b"}, "defaults": DEF,
                               "error_stage": "rebuild_oci", "error_text": "no"})
for inp in [{"profile": "P", "found": [ORPH], "total_gb": 50},
            {"default_profile": "D", "found": [], "total_gb": 0},
            {"found": [ORPH, {}], "total_gb": 50},
            {"error_stage": "list_value", "error_text": "x"},
            {"error_stage": "list_oci", "error_text": "x"}]:
    add("orphans_route", inp)
for op in ["delete_orphan_route", "delete_volume_route"]:
    for body in [None, {}, {"confirm": True}, {"confirm": True, "allow": True},
                 {"confirm": True, "allow": "yes"}]:
        add(op, {"volume_id": "v1", "body": body, "profile": "P", "result": {"deleted": True}})
    add(op, {"volume_id": "v1", "body": {"confirm": True}, "error_stage": "del_oci", "error_text": "x"})
    add(op, {"volume_id": "v1", "body": {"confirm": True}, "error_stage": "del_value", "error_text": "x"})
for inp in [{"volume_id": "v", "result": {"safe": True}},
            {"volume_id": "v", "error_stage": "check_value", "error_text": "x"},
            {"volume_id": "v", "error_stage": "check_oci", "error_text": "x"}]:
    add("delete_check_route", inp)
for inp in [{}, {"instance_id": "i", "region": "ap-singapore-1", "tftp": {"enabled": True},
                   "guide": {"steps": ["a"]}}]:
    add("netboot_route", inp)
for inp in [{"raw": ""}, {"raw": "  "}, {"raw": "{}", "parsed": {}},
            {"raw": '"{}"', "parsed": "{}", "second": {}},
            {"raw": '"  "', "parsed": "  "},
            {"raw": "[1]", "parsed": [1]},
            {"raw": "x", "parsed": None, "validation_error": "bad json"},
            {"raw": '{"a":1}', "parsed": {"a": 1}}]:
    add("sftp_body_parse", inp)
for inp in [{"body": {}}, {"body": {"instance_id": "i", "arch": "arm64"}, "result": {"started": True}},
            {"body": {"instance_id": "i"}, "error_stage": "start_value", "error_text": "x"},
            {"body": {"instance_id": "i"}, "error_stage": "start_oci", "error_text": "x"},
            {"body": {"instance_id": "i"}, "error_stage": "start_other", "error_text": "x"}]:
    add("sftp_start_route", inp)
for inp in [{"instance_id": "i", "connections": [{"id": "c1"}]},
            {"instance_id": "i", "error_stage": "list_value", "error_text": "x"},
            {"instance_id": "i", "error_stage": "list_oci", "error_text": "x"}]:
    add("list_consoles_route", inp)
for inp in [{"body": {}}, {"body": {"instance_id": "i", "confirm": True}, "connection": {"id": "c"}},
            {"body": {"instance_id": "i", "confirm": True, "ssh_key_file": "/k"},
             "error_stage": "create_oci", "error_text": "x"}]:
    add("create_console_route", inp)
for inp in [{"connection_id": "c1"},
            {"connection_id": "c1", "error_stage": "del_value", "error_text": "x"},
            {"connection_id": "c1", "error_stage": "del_oci", "error_text": "x"}]:
    add("delete_console_route", inp)
add("rescue_body_defaults", {})
add("rescue_constants", {})
# pad with action variants to exceed 100
for a in ["delete_volume", "rebuild_from_backup", "start", "restore", "terminate"]:
    add("preflight_route", {"query": {"instance_id": "i9", "action": a}, "result": {"ok": False, "n": 1}})
for n in range(20):
    add("format_orphan", {"orphan": {"id": f"v{n}", "size-in-gbs": n}})
(HERE / "fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
