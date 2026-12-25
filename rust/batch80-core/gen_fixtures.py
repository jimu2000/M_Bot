#!/usr/bin/env python3
import json, pathlib
from batch80_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

ATT = {"volume_id": "vol-1"}
BKS = [{"id": "b1", "lifecycle_state": "AVAILABLE"},
       {"id": "b2", "lifecycle_state": "CREATING"},
       {"id": "b3", "state": "available"},
       {"id": "b4", "lifecycleState": "TERMINATED"}, "junk", {}]
for inp in [
        {"id": "i1", "attachment": ATT, "backups": BKS},
        {"id": "i1", "attachment": ATT, "backups": BKS, "include_all": True},
        {"id": "i1", "attachment": None, "backups": BKS},
        {"id": "i1", "backups": BKS},
        {"id": "i1", "attachment": "vol-9", "backups": []},
        {"id": "i1", "attachment": {"id": "vol-2"}, "backups": [],
         "all_backups": BKS},
        {"id": "i1", "attachment": ATT, "backups": [], "all_error": True},
        {"id": "i1", "attachment": ATT,
         "backups": [{"id": "b2", "lifecycle_state": "CREATING"}],
         "all_backups": BKS},
        {"id": "i1", "attachment": ATT, "backups": BKS,
         "error_stage": "value", "error_text": "参数坏"},
        {"id": "i1", "attachment": ATT, "backups": BKS,
         "error_stage": "oci", "error_text": "oci 坏"},
        {"id": "i1", "attachment": ATT, "backups": None},
        {"id": "i1", "attachment": ATT, "backups": BKS, "include_all": 1},
        {"id": "i1", "attachment": {"boot_volume_id": "vol-3"}, "backups": BKS},
        {"id": "i1", "attachment": ATT, "backups": [], "all_backups": []},
        {"id": "i1", "attachment": ATT, "backups": [], "all_backups": None},
        {"id": "i1", "attachment": ATT, "backups": BKS, "profile": "DEFAULT",
         "region": "ap-singapore-1"},
        {"id": "i1", "attachment": ATT,
         "backups": [{"id": "b1", "lifecycle_state": " available "}]},
        {}, {"attachment": ATT}, {"attachment": ATT, "include_all": True,
                                  "backups": []}]:
    add("boot_backups_route", inp)

BK = {"id": "b9", "display_name": "每日备份"}
for inp in [
        {"id": "i1", "body": {}, "attachment": ATT, "backup": BK},
        {"id": "i1", "body": {"type": "INCREMENTAL", "display_name": "增量"},
         "attachment": ATT, "backup": BK, "quota": {"count": 2, "limit": 5}},
        {"id": "i1", "body": {"type": "BAD"}, "type_error": True,
         "attachment": ATT},
        {"id": "i1", "body": {"type": "BAD"}, "type_error": "类型不对",
         "attachment": ATT},
        {"id": "i1", "body": {}, "attachment": None},
        {"id": "i1", "body": {}, "attachment": ATT, "paid": True,
         "quota": {"count": 9, "limit": 5, "full": True}, "backup": BK},
        {"id": "i1", "body": {}, "attachment": ATT,
         "quota": {"count": 5, "limit": 5, "full": True}},
        {"id": "i1", "body": {}, "attachment": ATT,
         "quota": {"count": 5, "limit": 5}},
        {"id": "i1", "body": {}, "attachment": ATT,
         "quota": {"count": 4, "limit": 5}, "backup": BK},
        {"id": "i1", "body": {}, "attachment": ATT, "quota": {},
         "backup": BK, "chat": 123, "token_present": True,
         "detail": {"display_name": "实例甲"}},
        {"id": "i1", "body": {}, "attachment": ATT, "backup": BK,
         "chat": 123, "detail_error": True},
        {"id": "i1", "body": {}, "attachment": ATT, "backup": {"id": "b1"},
         "chat": "c1", "detail": {"data": {"name": "乙"}}},
        {"id": "i1", "body": {}, "attachment": ATT,
         "error_stage": "value", "error_text": "创建坏"},
        {"id": "i1", "body": {}, "attachment": ATT,
         "error_stage": "oci", "error_text": "oci 坏"},
        {"id": "i1", "body": {"display": "显示名"}, "attachment": ATT},
        {"id": "i1", "body": {}, "attachment": ATT, "profile": "P1",
         "default": "DEFAULT", "backup": BK},
        {"id": "i1", "body": {}, "attachment": ATT, "default": "DEFAULT",
         "backup": BK, "quota": {"count": None, "limit": None}},
        {"id": "i1", "body": {}, "attachment": ATT, "paid": True},
        {"id": "i1", "body": {"type": ""}, "attachment": ATT, "backup": BK},
        {"id": "i1", "attachment": ATT, "backup": BK, "chat": None},
        {}, {"body": {"type": "FULL"}, "attachment": ATT,
             "quota": {"count": 0, "limit": 0}, "backup": BK},
        {"id": "i1", "body": {}, "attachment": ATT,
         "quota": {"count": 3, "limit": 5, "full": False}, "backup": BK},
        {"id": "i1", "body": {}, "attachment": ATT, "backup": BK,
         "chat": 0, "token_present": False}]:
    add("create_boot_backup_route", inp)

DET = {"display_name": "实例甲", "lifecycle_state": "RUNNING"}
RBK = {"id": "b1", "volume_id": "vol-1", "lifecycle_state": "AVAILABLE",
       "size_in_gbs": 47, "display_name": "备份甲"}
RB = {"confirm": True, "backup_id": "b1"}
for inp in [
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "task_id": "t1", "chat": 123, "token_present": True},
        {"id": "i1", "body": {}, "detail": DET, "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": {"confirm": True, "backup_id": "  "},
         "detail": DET, "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": {"confirm": True}, "detail": DET,
         "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": {**DET, "lifecycle_state": "STOPPED"},
         "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": {**DET, "lifecycle_state": "STARTING"},
         "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": {"display_name": "甲"},
         "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": {"data": DET},
         "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": DET, "attachment": None,
         "backup": RBK},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": {**RBK, "volume_id": "vol-other"}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": {**RBK, "lifecycle_state": "CREATING"}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": {k: v for k, v in RBK.items() if k != "lifecycle_state"}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "space": {"ok": False, "remaining": 10}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": {**RBK, "sizeInGBs": 100, "size_in_gbs": None},
         "space": {"ok": False, "remaining_gb": 3}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "space": False},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "space": {"ok": True, "remaining": 200}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "error_stage": "value",
         "error_text": "正在换盘，请稍后再试"},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "error_stage": "value",
         "error_text": "正在缩容中"},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "error_stage": "value", "error_text": "普通坏"},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "error_stage": "oci", "error_text": "oci 坏"},
        {"id": "i1", "body": {"confirm": True, "backup_id": " b1 "},
         "detail": DET, "attachment": ATT, "backup": RBK},
        {"id": "instance-1234", "body": RB, "detail_error": True,
         "detail": DET, "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": {**DET, "state": "running",
         "lifecycle_state": None}, "attachment": ATT, "backup": RBK},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": {k: v for k, v in RBK.items()
                    if k not in ("volume_id", "display_name")}},
        {"id": "i1", "body": RB, "detail": DET, "attachment": ATT,
         "backup": RBK, "compartment": "comp-1"},
        {}, {"body": RB}, {"body": {"confirm": 1, "backup_id": "b1"},
                           "detail": DET, "attachment": ATT, "backup": RBK}]:
    add("restore_boot_route", inp)

for inp in [
        {"ip": "203.0.113.1"}, {"ip": "203.0.113.1", "host": "h.example.com"},
        {"ip": "203.0.113.1", "ip_error": True},
        {"host": {"host": "h2"}}, {"host": {"ip": "203.0.113.2"}},
        {"ip": None}, {}, {"ip": "203.0.113.1", "host": ""}]:
    add("watchdog_host", inp)

LAB = {"zh": "看门狗：已开启", "en": "Watchdog: on"}
REC = {"state": "enabled", "updated": "2026-01-02T03:04:05"}
for inp in [
        {"id": "i1", "labels": LAB, "record": REC},
        {"id": "i1", "labels": LAB, "record": {"state": "disabled"}},
        {"id": "i1", "labels": LAB, "record": {"updated": "2026-01-02"}},
        {"id": "i1", "labels": LAB},
        {"id": "i1"},
        {"id": "i1", "labels": "看门狗：已开启", "record": REC,
         "guard_key": {"configured": True}},
        {"id": "i1", "labels": LAB, "record": REC, "guard_key": True,
         "public_ip": "203.0.113.1"},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "status": {"state": "enabled"}, "record": REC},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_state": "disabled"},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "status": {"state": "enabled"}, "write_result": "skipped",
         "new_record": {"state": "enabled", "updated": "2026-01-03"}},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "status": {"state": "enabled"}, "skipped": True},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "status": {"state": "enabled"}, "write_error": True},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "valid": False, "code": 3, "record": REC},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "valid": False, "code": 0},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": "连接超时", "record": REC},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": "连接超时", "record": {"updated": "2026-01-02"}},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": "连接超时"},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": True, "record": {"state": "enabled"}},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": "解析坏", "probe_error_kind": "parse",
         "record_error": True, "record": REC},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1",
         "probe_error": "远程坏", "probe_error_kind": "remote"},
        {"id": "i1", "labels": LAB, "error_stage": "value",
         "error_text": "参数坏"},
        {"id": "i1", "labels": LAB, "error_stage": "oci",
         "error_text": "oci 坏"},
        {"id": "i1", "labels": LAB, "host": {"host": "203.0.113.1"},
         "status": {"state": "enabled"}},
        {"id": "i1", "host": "203.0.113.1", "status": None},
        {"id": "i1", "labels": LAB, "record": {"status": "enabled",
         "date": "2026-02-03 04:05"}},
        {"id": "i1", "labels": {"zh": "狗"}, "record": REC},
        {"id": "i1", "labels": LAB, "host": "203.0.113.1", "valid": True,
         "code": 0, "out": "ok", "status": {"state": "enabled"},
         "guard_key": {"configured": False}},
        {}, {"host": "203.0.113.1"}, {"record": REC}]:
    add("watchdog_status_route", inp)

for inp in [
        {"id": "i1", "host": "203.0.113.1", "model": "Ampere Altra"},
        {"id": "i1", "host": "203.0.113.1", "model": None,
         "cpu_error": "超时"},
        {"id": "i1", "host": "203.0.113.1"},
        {"id": "i1"},
        {"id": "i1", "host": None, "model": "X"},
        {"id": "i1", "host": "203.0.113.1", "model": "",
         "error_text": "连不上"},
        {"id": "i1", "error_stage": "value", "error_text": "参数坏",
         "host": "203.0.113.1"},
        {"id": "i1", "error_stage": "oci", "error_text": "oci 坏"},
        {"id": "i1", "host": "203.0.113.1", "model": "Neoverse-N1"},
        {}, {"host": "h", "model": "M", "profile": "DEFAULT"},
        {"host": "h", "cpu_error": ""}]:
    add("refresh_cpu_route", inp)

for action in ["installed", "upgraded", "enabled", "already", "repaired",
               "disabled", "already_off", "weird"]:
    add("watchdog_toggle_route",
        {"id": "i1", "body": {"enabled": action != "disabled"},
         "host": "203.0.113.1", "public_ip": "203.0.113.1",
         "result": {"action": action}})
for inp in [
        {"id": "i1", "body": {"enabled": True}, "host": "203.0.113.1",
         "result": {"action": "installed", "test": False}},
        {"id": "i1", "body": {"enabled": True}, "host": "203.0.113.1",
         "result": {"action": "enabled", "test": False}},
        {"id": "i1", "body": {"enabled": True}, "host": "203.0.113.1",
         "result": {"action": "repaired", "test": False}},
        {"id": "i1", "body": {"enabled": False}, "host": "203.0.113.1"},
        {"id": "i1", "body": {}, "host": "203.0.113.1"},
        {"id": "i1", "body": {"enabled": True}},
        {"id": "i1", "body": {"enabled": True}, "host": "203.0.113.1",
         "error_stage": "watchdog", "error_text": "装失败"},
        {"id": "i1", "body": {"enabled": True}, "host": "203.0.113.1",
         "error_stage": "remote", "error_text": "远程坏"},
        {"id": "i1", "body": {"enabled": False}, "host": "203.0.113.1",
         "public_ip": "203.0.113.1", "ip_error": True,
         "result": {"action": "disabled"}},
        {"id": "i1", "host": "203.0.113.1", "action": "upgraded"},
        {}, {"body": {"enabled": None}, "host": "h"}]:
    add("watchdog_toggle_route", inp)

for inp in [{"id": "i1", "port": 16789}, {"id": "i1", "port": None},
            {"id": "i1"}, {}]:
    add("get_ssh_port_route", inp)

for inp in [
        {"id": "i1", "body": {"ssh_port": 16789}},
        {"id": "i1", "body": {"ssh_port": 22}},
        {"id": "i1", "body": {"ssh_port": 1}},
        {"id": "i1", "body": {"ssh_port": 65535}},
        {"id": "i1", "body": {"ssh_port": 0}},
        {"id": "i1", "body": {"ssh_port": 65536}},
        {"id": "i1", "body": {"ssh_port": -1}},
        {"id": "i1", "body": {"ssh_port": "16789"}},
        {"id": "i1", "body": {}},
        {"id": "i1", "body": {"ssh_port": 16789}, "updated": False},
        {"id": "i1", "body": {"port": 22022}},
        {"id": "i1", "port": 22023},
        {"id": "i1", "body": {"ssh_port": True}},
        {"id": "i1", "body": {"ssh_port": 16789.0}}]:
    add("set_ssh_port_route", inp)

for inp in [
        {"id": "i1", "host": "203.0.113.1", "code": 0, "out": "ok"},
        {"id": "i1", "host": "203.0.113.1"},
        {"id": "i1"},
        {"id": "i1", "host": "203.0.113.1", "code": 1, "err": "坏了"},
        {"id": "i1", "host": "203.0.113.1", "code": 2, "out": "输出坏"},
        {"id": "i1", "host": "203.0.113.1", "code": 1, "err": "  ",
         "out": " 尾巴 "},
        {"id": "i1", "host": "203.0.113.1", "code": 1,
         "err": "x" * 300},
        {"id": "i1", "host": "203.0.113.1", "error_stage": "remote",
         "error_text": "远程坏"},
        {"id": "i1", "error_stage": "value", "error_text": "参数坏",
         "host": "203.0.113.1"},
        {"id": "i1", "error_stage": "oci", "error_text": "oci 坏"},
        {}, {"host": "h", "code": None}]:
    add("fix_network_route", inp)

add("instances3_body_defaults", {})
add("instances3_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases))
