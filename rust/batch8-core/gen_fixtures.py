#!/usr/bin/env python3
import json, pathlib
from batch8_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
C = []
def add(name, op, inp): C.append({"name": name, "op": op, "input": inp, "expected": dispatch(op, inp)})

facts = {"instance_state": "RUNNING", "has_boot_volume": True, "remaining_gb": 59,
         "is_backup_source": True, "backup_count": 2}
add("preflight-ok", "format_preflight_text", {"result": {"can_do": True, "blockers": [], "warnings": ["注意甲"], "facts": facts}})
add("preflight-blocked", "format_preflight_text", {"result": {"can_do": False, "blockers": ["无额度", "盘在用"], "warnings": [], "facts": {**facts, "has_boot_volume": False, "remaining_gb": None, "is_backup_source": False}}})
add("preflight-empty", "format_preflight_text", {"result": {}})
add("preflight-null", "format_preflight_text", {"result": None})
add("preflight-zero-gb", "format_preflight_text", {"result": {"can_do": True, "facts": {"instance_state": "STOPPED", "remaining_gb": 0}}})
add("preflight-float-gb", "format_preflight_text", {"result": {"facts": {"remaining_gb": 12.5, "is_backup_source": True, "backup_count": 1}}})

orphans = [{"display-name": "boot-a", "id": "ocid1.volume.oc1..fake1", "size-in-gbs": 47},
           {"id": "ocid1.volume.oc1..fake2", "size-in-gbs": 50}, {"size-in-gbs": 10}]
add("orphan-empty", "format_orphan_list_text", {"orphans": [], "total_gb": 0})
add("orphan-null", "format_orphan_list_text", {"orphans": None, "total_gb": None})
add("orphan-three", "format_orphan_list_text", {"orphans": orphans, "total_gb": 107})
add("orphan-one", "format_orphan_list_text", {"orphans": orphans[:1], "total_gb": 47.0})

add("diskless-rebuild", "format_diskless_plan_text", {"plan": {"message": "无盘方案", "cost_note": "不收费", "can_rebuild": True, "backups": orphans[:2]}})
add("diskless-no", "format_diskless_plan_text", {"plan": {"message": "不能重建", "cost_note": "", "can_rebuild": False, "backups": orphans}})
add("diskless-empty", "format_diskless_plan_text", {"plan": {}})
add("diskless-rebuild-nobak", "format_diskless_plan_text", {"plan": {"can_rebuild": True, "backups": []}})

guide = {"applies_when": "系统起不来", "prerequisites": ["有控制台", "有备份"],
         "console_steps": [{"text": "打开控制台", "manual": True}, {"text": "重启", "manual": False}],
         "efi_commands": ["map -r", "fs0:"], "efi_arch_note": "ARM 用 AARCH64",
         "tftp_available": True, "tftp_server": "192.0.2.10",
         "menu_steps": [{"text": "选 Linux"}, {"text": "选 Debian"}],
         "dd_steps": ["下载镜像", "写入"]}
add("netboot-full", "format_netboot_text", {"guide": guide})
add("netboot-no-tftp", "format_netboot_text", {"guide": {**guide, "tftp_available": False}})
add("netboot-tftp-note", "format_netboot_text", {"guide": {**guide, "tftp_server": "", "tftp_note": "节点维护中"}})
add("netboot-empty", "format_netboot_text", {"guide": {}})
add("netboot-no-note", "format_netboot_text", {"guide": {k: v for k, v in guide.items() if k != "efi_arch_note"}})

add("console-full", "format_console_text", {"name": "ARM_2026", "console": {"connection-string": "ssh -i fake.key fake@console.example.com", "lifecycle-state": "ACTIVE", "fingerprint": "SHA256:fakefingerprint"}})
add("console-bare", "format_console_text", {"name": "vm1", "console": {}})
add("console-state-only", "format_console_text", {"name": "vm2", "console": {"lifecycle-state": "CREATING"}})
add("console-null", "format_console_text", {"name": None, "console": None})

sftp = {"sftp": {"address_text": "sftp://fakeuser@192.0.2.20:22/boot"},
        "files": [{"name": "grubaa64.efi", "arch": "aarch64", "size": 123456},
                  {"name": "vmlinuz", "arch": "aarch64", "size": 999}],
        "transfer": {"skipped": ["initrd.img", "config.txt"]},
        "firewall": {"warnings": ["端口未放行"]}}
add("sftp-full", "format_sftp_rescue_text", {"result": sftp})
add("sftp-url", "format_sftp_rescue_text", {"result": {"sftp_url": "sftp://fake@192.0.2.21/", "files": []}})
add("sftp-empty", "format_sftp_rescue_text", {"result": {}})
add("sftp-no-skip-warn", "format_sftp_rescue_text", {"result": {**sftp, "transfer": {}, "firewall": {}}})
add("sftp-warn-only", "format_sftp_rescue_text", {"result": {"firewall": {"warnings": ["甲", "乙"]}}})
add("preflight-many-warn", "format_preflight_text", {"result": {"can_do": False, "warnings": ["甲", "乙", "丙"], "facts": facts}})
add("orphan-float-total", "format_orphan_list_text", {"orphans": orphans[1:], "total_gb": 60.5})
add("netboot-one-step", "format_netboot_text", {"guide": {"applies_when": "x", "console_steps": [{"text": "一步"}], "menu_steps": [{"text": "菜单"}], "dd_steps": ["DD"]}})
add("console-fp-only", "format_console_text", {"name": "n", "console": {"fingerprint": "SHA256:x"}})

(HERE / "fixtures.json").write_text(json.dumps(C, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(C), "fixtures")
