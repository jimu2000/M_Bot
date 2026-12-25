#!/usr/bin/env python3
import itertools, json, pathlib
import batch89_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "ARM_2026-01-01", "state": "STOPPED"}
INST_R = dict(INST, state="RUNNING")
ATT = {"id": "att1", "volume_id": "ocid1.bootvolume.oc1..aaaaaaa2"}
BK = [{"id": "ocid1.bootvolumebackup.oc1..aaaaaaa3", "name": "bk-a", "size_gb": 47,
       "state": "AVAILABLE", "created": "2026-01-02T03:04:05Z"},
      {"id": "ocid1.bootvolumebackup.oc1..aaaaaaa4", "name": "bk-b", "size_gb": 50,
       "state": "CREATING", "created": "2026-01-03T00:00:00Z"}]
PLAN = {"instance_id": INST["id"], "instance_name": INST["name"], "state": "STOPPED",
        "old_id": "ocid1.bootvolume.oc1..aaaaaaa2", "old_size": 100,
        "helper_id": "ocid1.instance.oc1..aaaaaaa5", "helper_name": "helper",
        "new_id": "ocid1.bootvolume.oc1..aaaaaaa6", "new_name": "small", "new_size": 47,
        "backup_id": BK[0]["id"], "backup_name": "bk-a", "delete_old": True, "delete_backup": False}
USER = {"id": "ocid1.user.oc1..aaaaaaa7", "name": "api_user", "email": "api@example.com",
        "state": "ACTIVE", "description": "bot", "created": "2026-01-01T00:00:00Z"}
GROUPS = [{"id": "ocid1.group.oc1..aaaaaaa8", "name": "Administrators"},
          {"id": "ocid1.group.oc1..aaaaaaa9", "name": "MBOT_User_Managers"}]
POLICIES = [{"id": "ocid1.policy.oc1..aaaaaa10", "name": "Api_User_Policy"}]
KEYS = [{"fingerprint": "aa:bb:cc:dd:ee:ff:00:11", "state": "ACTIVE", "created": "2026-01-01T00:00:00Z"}]

BASE = {
 "bootswap_handler": {"idx": 0, "inst": INST, "attachment": ATT, "backups": BK, "all_backups": BK},
 "bootswap_callback": {"data": "bs:pick:0", "backups": BK, "inst": INST},
 "bootswap_thread": {"instance": INST, "backup": BK[0], "token_present": True, "chat": 1,
   "result": {"old": "ocid1.bootvolume.oc1..aaaaaaa2", "new": "ocid1.bootvolume.oc1..aaaaaa11",
              "deleted": True, "was_running": True}},
 "bootshrink_get": {"plan": PLAN},
 "bootshrink_fmt": {"plan": PLAN},
 "bootshrink_keyboard": {"plan": PLAN},
 "bootshrink_show": {"plan": PLAN, "total": 147, "volumes": [{"id": PLAN["old_id"]}]},
 "shrink_start": {"instances": [INST, INST_R]},
 "shrink_pick_instance": {"data": "sh:inst:0", "inst": INST, "attachment": ATT,
   "old_volume": {"id": PLAN["old_id"], "size_gb": 100}, "backups": BK,
   "instances": [INST, dict(INST_R, id="ocid1.instance.oc1..aaaaaaa5", name="helper")],
   "volumes": [{"id": PLAN["new_id"], "name": "small", "size_gb": 47, "state": "AVAILABLE"}]},
 "shrink_pick_helper": {"plan": PLAN, "data": "sh:helper:0",
   "helpers": [{"id": PLAN["helper_id"], "name": "helper"}],
   "new_volumes": [{"id": PLAN["new_id"], "name": "small", "size_gb": 47}]},
 "shrink_pick_newvol": {"plan": PLAN, "data": "sh:newvol:0",
   "new_volumes": [{"id": PLAN["new_id"], "name": "small", "size_gb": 47}], "backups": BK},
 "shrink_pick_backup": {"plan": PLAN, "data": "sh:backup:0", "backups": BK, "total": 147,
   "volumes": [{"id": PLAN["old_id"]}]},
 "shrink_toggle": {"plan": PLAN, "total": 147, "volumes": [{"id": PLAN["old_id"]}]},
 "shrink_runner": {"host_present": True, "command": "true", "timeout": 60},
 "shrink_execute": {"plan": PLAN, "runner_present": True, "result": {"ok": True}},
 "shrink_thread": {"plan": PLAN, "host_present": True, "token_present": True, "chat": 1,
   "public_ip": "203.0.113.10", "result": {"deleted": True}},
 "backup_ms_fmt": {"backups": BK, "selected": [0], "title": "启动卷备份"},
 "backup_ms": {"backups": BK},
 "backup_mstoggle": {"data": "bb:mst:0", "backups": BK, "selected": []},
 "backup_msdelete": {"backups": BK, "selected": [0, 1]},
 "backup_mscancel": {},
 "iam_cli": {"profile": "DEFAULT", "region": "ap-singapore-1"},
 "iam_tenancy": {"profile": "DEFAULT", "tenancy": "ocid1.tenancy.oc1..aaaaaa12"},
 "handle_users": {"users": [USER], "hidden": 1, "may": True, "profile": "DEFAULT",
   "region": "ap-singapore-1", "auth": {"create_admin": True, "create_low": True,
   "create_bot": True, "delete_group": True, "delete_policy": True}},
 "resolve_user": {"idx": 0, "users": [USER], "stored_profile": "DEFAULT",
   "current_profile": "DEFAULT", "stored_region": "ap-singapore-1", "current_region": "ap-singapore-1"},
 "current_api_user": {"user_id": USER["id"], "current": USER["id"]},
 "current_api_key": {"user_id": USER["id"], "fingerprint": " AA:BB ", "current_user": USER["id"],
   "current_fp": "aa:bb"},
 "iam_caller": {"profile_user": USER["id"]},
 "caller_manage": {"caller": USER["id"], "may": True},
 "hidden_note": {"hidden": 2, "may": True},
 "iam_authorize": {},
 "admin_capability": {"capability": {"is_admin": True}},
 "protected_target": {"user_id": USER["id"], "protected": True},
 "hidden_caller": {"protected": True, "may": False},
 "protected_text": {"name": "admin"},
 "user_detail": {"user": USER},
 "user_keyboard": {"idx": 0},
 "user_callback": {"data": "u:detail:0", "user": USER},
 "user_keys": {"user": USER, "keys": KEYS, "idx": 0, "profile": "DEFAULT", "region": "ap-singapore-1"},
 "iam_groups": {"groups": GROUPS, "profile": "DEFAULT", "region": "ap-singapore-1"},
 "iam_policies": {"policies": POLICIES, "profile": "DEFAULT", "region": "ap-singapore-1"},
 "group_delete": {"idx": 1, "groups": GROUPS, "stored_profile": "DEFAULT",
   "current_profile": "DEFAULT", "stored_region": "ap-singapore-1", "current_region": "ap-singapore-1"},
 "policy_delete": {"idx": 0, "policies": POLICIES, "stored_profile": "DEFAULT",
   "current_profile": "DEFAULT", "stored_region": "ap-singapore-1", "current_region": "ap-singapore-1"},
 "rmgroup_list": {"user": USER, "groups": GROUPS, "idx": 0, "profile": "DEFAULT", "region": "ap-singapore-1"},
 "rmgroup_pick": {"gidx": 1, "groups": GROUPS,
   "target": {"profile": "DEFAULT", "region": "ap-singapore-1", "user_name": "api_user"},
   "current_profile": "DEFAULT", "current_region": "ap-singapore-1"},
}

VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "value", "error_text": "bad value"},
 {"error_stage": "protected", "error_text": "protected"},
 {"error_stage": "auth", "error_text": "no auth"},
 {"error_stage": "bootswap", "error_text": "swap fail", "rolled_back": True},
 {"error_stage": "bootswap", "error_text": "swap fail", "rolled_back": False},
 {"error_stage": "bootshrink", "error_text": "shrink fail", "rolled_back": True},
 {"error_stage": "not_available", "error_text": "后端未部署"},
 {"error_stage": "attachment", "error_text": "attach fail"},
 {"error_stage": "backups", "error_text": "list fail"},
 {"inst": None}, {"inst": dict(INST, state="TERMINATED")}, {"inst": INST_R},
 {"attachment": None}, {"backups": []}, {"backups": [BK[1]]},
 {"data": "bs:pick:9"}, {"data": "bs:noop:0"}, {"data": "u:list"},
 {"data": "u:adduser"}, {"data": "u:addadmin"}, {"data": "u:addlowpriv"},
 {"data": "u:botuser"}, {"data": "u:groups"}, {"data": "u:policies"},
 {"data": "u:desc:0"}, {"data": "u:email:0"}, {"data": "u:keys:0"},
 {"data": "u:addkey:0"}, {"data": "u:upload:0"}, {"data": "u:reset:0"},
 {"data": "u:rmgroup:0"}, {"data": "u:del:0"}, {"data": "u:unknown:0"},
 {"data": "bb:mst:1", "selected": [0]}, {"data": "bb:mst:x"}, {"selected": []},
 {"selected": [0]}, {"selected": [9]}, {"selected": "bad"},
 {"plan": {}}, {"plan": dict(PLAN, delete_backup=True)}, {"plan": dict(PLAN, delete_old=False)},
 {"total": None}, {"total": 200, "volumes": []},
 {"host_present": False}, {"denied": True}, {"hidden": True}, {"hidden": 0},
 {"may": False}, {"protected": True}, {"protected": False},
 {"users": []}, {"groups": []}, {"policies": []}, {"keys": []},
 {"idx": 9}, {"idx": -1}, {"gidx": 0}, {"gidx": 9},
 {"current_user": True}, {"last_admin": True},
 {"stored_profile": "OTHER"}, {"stored_region": "us-ashburn-1"},
 {"capability": {"is_admin": False}}, {"capability": True}, {"capability": False},
 {"result": {"deleted": False, "was_running": False}},
 {"instances": []}, {"instances": [INST_R]},
 {"user": None}, {"user": dict(USER, email="", description="")},
]

cases = []
for op, base in BASE.items():
    for i, var in enumerate(VARIANTS):
        inp = dict(base); inp.update(var)
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.dispatch(op, inp)})
(HERE / "fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
