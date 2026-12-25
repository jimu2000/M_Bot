#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch35_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, raw in enumerate([
        "203.0.113.7", " 203.0.113.7 ", "0.0.0.0", "255.255.255.255",
        "203.0.113.256", "010.0.0.1", "203.0.113", "203.0.113.1.2",
        "2001:db8::1", "2001:0db8:0000:0000:0000:ff00:0042:8329",
        "::", "::1", "1::", "fe80::1%eth0", "fe80::1%", "::ffff:203.0.113.1",
        "1:2:3:4:5:6:203.0.113.1", "1:2:3:4:5:6:7::", "1:2:3:4:5:6:7:8",
        "1:2:3:4:5:6:7:8::", "1:2:3:4:5:6:7", "1::2::3", "12345::",
        "gggg::1", ":1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8:",
        "example.com", "", "   ", None, 0]):
    add(f"tftp-{i}", "parse_tftp_node", {"raw": raw})

add("quota-exact", "volume_quota", {"used": 141, "needed": 59})
add("quota-over", "volume_quota", {"used": 141, "needed": 60})
add("quota-zero", "volume_quota", {"used": 0, "needed": 200})
add("quota-full", "volume_quota", {"used": 200, "needed": 1})
add("quota-overused", "volume_quota", {"used": 250, "needed": 0})
add("quota-float", "volume_quota", {"used": 47.5, "needed": 100})
add("quota-null", "volume_quota", {"used": None, "needed": None})

B = [{"id": "bk-1", "display-name": "备份甲", "boot-volume-id": "vol-1",
      "lifecycle-state": "AVAILABLE", "size-in-gbs": 47},
     {"id": "bk-2", "boot-volume-id": "vol-1",
      "lifecycle-state": "CREATING", "size-in-gbs": 47},
     {"id": "bk-3", "display-name": "备份丙", "boot-volume-id": "vol-2",
      "lifecycle-state": "AVAILABLE", "size-in-gbs": 50},
     {"id": "bk-4", "display-name": "", "boot-volume-id": "vol-1",
      "lifecycle-state": "AVAILABLE", "size-in-gbs": 47}]
add("by-source-hit", "backups_by_source", {"backups": B, "volume_id": "vol-1"})
add("by-source-miss", "backups_by_source", {"backups": B, "volume_id": "vol-9"})
add("by-source-null", "backups_by_source", {"backups": None, "volume_id": "vol-1"})
add("by-source-null-id", "backups_by_source",
    {"backups": [{"id": "bk-x"}], "volume_id": None})

add("safety-source", "delete_safety", {"backups": B, "volume_id": "vol-1"})
add("safety-one", "delete_safety", {"backups": B, "volume_id": "vol-2"})
add("safety-none", "delete_safety", {"backups": B, "volume_id": "vol-9"})
add("safety-empty", "delete_safety", {"backups": [], "volume_id": "vol-1"})
add("safety-noname", "delete_safety",
    {"backups": [{"boot-volume-id": "vol-1"}], "volume_id": "vol-1"})

add("guard-noconfirm", "delete_guard",
    {"confirm": False, "allow_source": True, "is_source": False,
     "warning": ""})
add("guard-noconfirm-source", "delete_guard",
    {"confirm": None, "allow_source": False, "is_source": True,
     "warning": "W"})
add("guard-blocked", "delete_guard",
    {"confirm": True, "allow_source": False, "is_source": True,
     "warning": "该启动盘是 1 个备份的源盘（备份甲）。"})
add("guard-allowed-source", "delete_guard",
    {"confirm": True, "allow_source": True, "is_source": True,
     "warning": "W"})
add("guard-plain", "delete_guard",
    {"confirm": True, "allow_source": False, "is_source": False,
     "warning": ""})
add("guard-truthy", "delete_guard",
    {"confirm": 1, "allow_source": "yes", "is_source": 1, "warning": None})

D = {"id": "vol-1", "source-details": {"type": "bootVolumeBackup"}}
add("orphan-yes", "is_orphan_volume", {"detail": D, "attached_ids": ["vol-2"]})
add("orphan-attached", "is_orphan_volume",
    {"detail": D, "attached_ids": ["vol-1", "vol-2"]})
add("orphan-image", "is_orphan_volume",
    {"detail": {"id": "vol-1", "source-details": {"type": "image"}},
     "attached_ids": []})
add("orphan-noid", "is_orphan_volume",
    {"detail": {"source-details": {"type": "bootVolumeBackup"}},
     "attached_ids": []})
add("orphan-nosource", "is_orphan_volume",
    {"detail": {"id": "vol-1"}, "attached_ids": []})
add("orphan-null-attached", "is_orphan_volume",
    {"detail": D, "attached_ids": None})
add("orphan-case", "is_orphan_volume",
    {"detail": {"id": "vol-1",
                "source-details": {"type": "BootVolumeBackup"}},
     "attached_ids": []})

add("total-basic", "orphan_total_gb",
    {"orphans": [{"size-in-gbs": 47}, {"size-in-gbs": 50}, {}]})
add("total-empty", "orphan_total_gb", {"orphans": []})
add("total-null", "orphan_total_gb", {"orphans": None})
add("total-float", "orphan_total_gb",
    {"orphans": [{"size-in-gbs": 47.5}, {"size-in-gbs": 2}]})
add("total-null-size", "orphan_total_gb",
    {"orphans": [{"size-in-gbs": None}, {"size-in-gbs": 47}]})

for i, (arch, shape) in enumerate([
        ("amd", None), ("x86_64", None), ("x86-64", None), (" AMD64 ", None),
        ("arm", None), ("arm64", None), ("aarch64", None),
        ("", "VM.Standard.A1.Flex"), (None, "VM.Standard.E2.1.Micro"),
        (None, "VM.Standard.E4.Flex"), ("sparc", "VM.Custom"),
        ("arm64", "VM.Standard.E2.1.Micro"),
        ("amd64", "VM.Standard.A1.Flex"), (None, None), ("", "  "),
        (None, " vm.standard.a1.flex ")]):
    add(f"arch-{i}", "infer_arch", {"arch": arch, "shape": shape})

add("efi-amd", "efi_commands",
    {"arch": "amd64", "shape": None, "tftp_server": "203.0.113.7"})
add("efi-arm", "efi_commands",
    {"arch": None, "shape": "VM.Standard.A1.Flex",
     "tftp_server": "2001:db8::7"})
add("efi-unknown", "efi_commands",
    {"arch": None, "shape": None, "tftp_server": None})
add("efi-unknown-server", "efi_commands",
    {"arch": "sparc", "shape": "VM.Custom", "tftp_server": "203.0.113.9"})
add("efi-empty-server", "efi_commands",
    {"arch": "arm", "shape": None, "tftp_server": ""})

DET = {"display-name": "inst-a", "lifecycle-state": "STOPPED"}
add("plan-has-boot", "diskless_plan",
    {"detail": DET, "instance_id": "inst-1", "has_boot": True,
     "backups": B})
add("plan-rebuild", "diskless_plan",
    {"detail": DET, "instance_id": "inst-1", "has_boot": False,
     "backups": B})
add("plan-no-backup", "diskless_plan",
    {"detail": DET, "instance_id": "inst-1", "has_boot": False,
     "backups": [{"id": "bk-2", "lifecycle-state": "CREATING"}]})
add("plan-empty-backups", "diskless_plan",
    {"detail": DET, "instance_id": "inst-1", "has_boot": False,
     "backups": []})
add("plan-noname", "diskless_plan",
    {"detail": {"lifecycle-state": "RUNNING"}, "instance_id": "inst-1",
     "has_boot": False, "backups": B})
add("plan-null-detail", "diskless_plan",
    {"detail": None, "instance_id": "inst-1", "has_boot": None,
     "backups": None})
add("plan-one-avail", "diskless_plan",
    {"detail": DET, "instance_id": "inst-1", "has_boot": False,
     "backups": [{"id": "bk-1", "lifecycle-state": "AVAILABLE"}]})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
