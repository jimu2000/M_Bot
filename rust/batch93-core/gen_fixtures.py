#!/usr/bin/env python3
import copy, json, pathlib
import batch93_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "ARM_2026-01-01",
        "state": "RUNNING", "shape": "VM.Standard.A1.Flex",
        "public_ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "AMD_2026-01-02",
         "state": "STOPPED", "shape": "VM.Standard.E2.1.Micro",
         "public_ip": "203.0.113.11"}
USER = {"id": "ocid1.user.oc1..aaaaaaa1", "name": "api_user",
        "email": "api@example.com", "state": "ACTIVE"}
BACKUP = {"id": "ocid1.bootvolumebackup.oc1..aaaaaaa1", "name": "boot-1",
          "state": "AVAILABLE", "size": 47}
BACKUP2 = {"id": "ocid1.bootvolumebackup.oc1..aaaaaaa2", "name": "boot-2",
           "state": "AVAILABLE", "size": 50}
BASE = {
 "a1_health_handler": {"profile": "DEFAULT", "result": {"overall_ok": True, "suggestions": []}},
 "fmt_a1_health": {"profile": "DEFAULT", "result": {"overall_ok": False, "suggestions": [
     {"severity": "warning", "message": "A1 核数接近上限"},
     {"severity": "info", "message": "内存余量充足"}]}},
 "fresh_precheck": {"user": USER, "fresh_users": [USER]},
 "fresh_precheck_async": {"user": USER, "current": False, "display": "api_user"},
 "locked_delete_user": {"user": USER},
 "locked_delete_group": {"group": {"id": "ocid1.group.oc1..aaaaaaa1", "name": "Operators"}},
 "locked_delete_policy": {"policy": {"id": "ocid1.policy.oc1..aaaaaaa1", "name": "api-policy"}},
 "locked_remove": {"user": USER, "group": {"id": "ocid1.group.oc1..aaaaaaa1", "name": "Operators"}},
 "confirmed_target": {"resolved": "target-1", "confirmed": "target-1"},
 "confirm_entry": {"action": "deluser", "idx": 0, "handled": True, "chat": 42, "query": True},
 "confirm_gates": {"action": "deluser", "idx": 0, "tail": "target-1",
                   "nonce_ok": True, "consume_ok": True,
                   "resolved": "target-1", "confirmed": "target-1"},
 "confirm_resetadminpw": {},
 "confirm_changeip": {"inst": INST, "draft": {"prefix": "203.0.113.", "retries": 10},
                      "result": {"new": "203.0.113.99", "attempts": 3, "matched": True},
                      "dns": {"updated": ["demo.example.com"]}, "chat": 42},
 "confirm_resize": {"inst": INST, "target": {"ocpus": 2, "memoryInGBs": 12}},
 "confirm_delvol": {"vol": {"id": "ocid1.volume.oc1..aaaaaaa1", "name": "data-1"}},
 "confirm_delbb": {"backup": BACKUP},
 "confirm_delbbsel": {"idx": "0,1", "backups": [BACKUP, BACKUP2], "results": [{}, {}]},
 "confirm_delibbsel": {"idx": "1", "backups": [BACKUP, BACKUP2], "results": [{}]},
 "confirm_deloldestbb": {"vol": {"id": "ocid1.bootvolume.oc1..aaaaaaa1", "name": "boot-vol"},
                         "oldest": BACKUP, "backup": BACKUP2},
 "confirm_restorebb": {"backup": BACKUP, "name": "ARM_restored",
                       "detected": {"shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory": 6},
                       "ad": "AD-1", "subnet": "subnet-1",
                       "result": {"id": "ocid1.instance.oc1..bbbbbbb1"}},
 "confirm_bootswap": {"backups": [BACKUP, BACKUP2], "inst": INST, "idx": 0,
                      "space": {"ok": True}, "chat": 42, "token_present": True},
 "confirm_bootshrink": {"plan": {"instance_id": INST["id"], "helper_id": INST2["id"],
                                 "old_size": 100, "new_size": 47},
                        "helper": INST2, "ssh_host": "203.0.113.11", "chat": 42},
 "confirm_delmfa": {"devices": [{"id": "mfa-1", "name": "phone"}], "results": [{}]},
 "confirm_rename": {"inst": INST, "new_name": "ARM_renamed"},
 "confirm_dd": {"inst": INST, "idx": 0, "password_present": True},
 "confirm_batch": {"action": "batchstart", "selected": [1, 0],
                   "instances": [INST, INST2]},
 "confirm_delbucket": {"idx": 0, "buckets": [{"name": "bucket-1"}],
                       "confirmed": "bucket-1"},
 "confirm_delobj": {"idx": 0, "bucket_idx": 0, "buckets": [{"name": "bucket-1"}],
                    "objects": [{"name": "obj-1"}]},
 "confirm_createsender": {"email": "sender@example.com"},
 "confirm_firewallallow": {"pending": {"instance": INST["id"], "port": 8080,
                                       "source": "203.0.113.0/24"},
                           "result": {"already": False, "describe": "规则已添加"}},
 "confirm_tftpon": {"pending": {"minutes": 30, "source": "203.0.113.0/24"},
                    "node_ip": "203.0.113.10", "status": {"node": "203.0.113.10"}},
 "confirm_tftpoff": {"status": {"enabled": False}},
 "confirm_a1downscale": {"pending": {"profile": "DEFAULT", "actions": [{"ocpus": 1}]},
                         "token_present": True, "chat": 42},
 "confirm_delemaildomain": {"pending": {"domain": "example.com"},
                            "domains": [{"name": "example.com"}]},
 "confirm_delplan": {"idx": "plan-1", "deleted": True},
 "confirm_restart": {"action": "svc", "idx": 0, "services": [{"name": "nginx"}]},
 "confirm_openport": {"security_id": "ocid1.securitylist.oc1..aaaaaaa1",
                      "panel_cli": True, "added": True, "port": 8080},
 "confirm_upgrade": {"is_repo": True, "result": {"tag": "v3.52", "commit": "abcdef1234567"}},
}
VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "value", "error_text": "bad value"},
 {"error_stage": "capacity", "error_text": "no capacity"},
 {"error": "remote failed"}, {"inst": None}, {"user": None},
 {"backup": None}, {"vol": None}, {"pending": {}},
 {"pending": None}, {"draft": {}}, {"chat": None}, {"chat": 7},
 {"idx": -1}, {"idx": 99}, {"idx": "abc"}, {"idx": "0,9"},
 {"idx": ""}, {"protected": True}, {"current": True},
 {"last_admin": True}, {"fresh_users": []}, {"denied": True},
 {"denied": "❌ 自定义拒绝。"}, {"handled": False}, {"query": False},
 {"nonce_ok": False}, {"consume_ok": False},
 {"reauth_required": True, "now": 1700000000},
 {"reauth_required": True, "reauth_valid": True},
 {"profile_error": "profile broken"}, {"confirmed": ""},
 {"confirmed": "other-target"}, {"resolved": ""},
 {"result": {"overall_ok": False, "suggestions": [
     {"severity": "critical", "message": "超额"}, {"message": "无等级"}]}},
 {"result": {}}, {"result": "203.0.113.50"},
 {"result": {"stopped": True, "current": "203.0.113.20", "attempts": 2}},
 {"result": {"new": "198.51.100.9", "attempts": 10, "matched": False}},
 {"result": {"already": True}}, {"dns": {"updated": []}},
 {"record": {"cancelled": True}}, {"progress_msg": 123},
 {"target": {}}, {"target": {"ocpus": 4, "memory": 24}},
 {"backups": []}, {"results": [{"error": "delete failed"}, {}]},
 {"oldest": None}, {"name": ""}, {"detected": {}},
 {"detected": {"shape": "VM.Standard.E2.1.Micro"}},
 {"can": {"ok": False, "reason": "A1 已满"}}, {"cap_error": True},
 {"ad": ""}, {"ad": "占位AD"}, {"subnet": "占位子网"}, {"keys": "占位公钥"},
 {"space": {"ok": False, "remaining": 10, "need": 47}},
 {"running": True}, {"thread_error": True},
 {"plan": {}}, {"helper": None}, {"ssh_host": None, "ssh_error": "timeout"},
 {"devices": []}, {"new_name": ""}, {"password_present": False},
 {"action": "batchterminate", "confirmed": "ocid1.instance.oc1..aaaaaaa1,ocid1.instance.oc1..aaaaaaa2"},
 {"action": "batchstop"}, {"action": "batchunknown"}, {"selected": []},
 {"buckets": []}, {"objects": []}, {"email": ""},
 {"status": {"enabled": True}}, {"token_present": False},
 {"domains": [{"name": "other.example.com"}]}, {"deleted": False},
 {"action": "bot"}, {"services": []}, {"services": ["xray"]},
 {"security_id": "xxxxxxxx"}, {"added": False}, {"panel_cli": False},
 {"is_repo": False}, {"minutes": 15},
 {"pending": {"minutes": 60, "source": "198.51.100.0/24"}},
]
def main():
    cases = []
    for op, base in BASE.items():
        for i, var in enumerate(VARIANTS):
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(var))
            cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))
if __name__ == "__main__":
    main()
