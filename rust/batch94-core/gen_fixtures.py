#!/usr/bin/env python3
import copy, json, pathlib
import batch94_pure_spec as spec
HERE = pathlib.Path(__file__).parent
USER = {"id": "ocid1.user.oc1..aaaaaaa1", "name": "api_user",
        "email": "api@example.com", "state": "ACTIVE",
        "profile": "DEFAULT", "region": "ap-singapore-1"}
USER2 = {"id": "ocid1.user.oc1..aaaaaaa2", "name": "operator",
         "email": "op@example.com", "profile": "DEFAULT",
         "region": "ap-singapore-1"}
GROUP = {"id": "ocid1.group.oc1..aaaaaaa1", "name": "Operators"}
ADMIN_GROUP = {"id": "ocid1.group.oc1..aaaaaaa9", "name": "Administrators"}
POLICY = {"id": "ocid1.policy.oc1..aaaaaaa1", "name": "api-policy"}
KEY = {"fingerprint": "aa:bb:cc:dd", "state": "ACTIVE"}
ENTRY6 = {"id": "ocid1.ipv6.oc1..aaaaaaa1", "name": "v6-main", "ip": "2001:db8::10"}
ENTRY6B = {"id": "ocid1.ipv6.oc1..aaaaaaa2", "name": "v6-backup", "ip": "2001:db8::11"}
PUBIP = {"id": "ocid1.publicip.oc1..aaaaaaa1", "ip": "203.0.113.10"}
BASE = {
 "confirm_upgrade_run": {},
 "confirm_delipv6": {"idx": 0, "entries": [ENTRY6, ENTRY6B]},
 "confirm_delpubip": {"idx": 0, "entries": [PUBIP], "confirmed": PUBIP["id"]},
 "confirm_userdesc": {"user": USER, "new_desc": "只读账单账号"},
 "confirm_useremail": {"user": USER, "new_email": "new@example.com"},
 "confirm_delapikey": {"idx": 0, "keys": [KEY], "owner": USER,
                       "current_profile": "DEFAULT",
                       "current_region": "ap-singapore-1",
                       "confirmed": KEY["fingerprint"]},
 "confirm_deluser": {"user": USER2, "confirmed": USER2["id"]},
 "confirm_rmgroup": {"idx": 0, "target": USER2, "groups": [GROUP, ADMIN_GROUP],
                     "current_profile": "DEFAULT",
                     "current_region": "ap-singapore-1",
                     "confirmed": USER2["id"]},
 "confirm_delgroup": {"idx": 0, "groups": [GROUP, ADMIN_GROUP],
                      "stored_profile": "DEFAULT",
                      "current_profile": "DEFAULT",
                      "stored_region": "ap-singapore-1",
                      "current_region": "ap-singapore-1",
                      "confirmed": GROUP["id"]},
 "confirm_delpolicy": {"idx": 0, "policies": [POLICY],
                       "stored_profile": "DEFAULT",
                       "current_profile": "DEFAULT",
                       "stored_region": "ap-singapore-1",
                       "current_region": "ap-singapore-1",
                       "confirmed": POLICY["id"]},
 "confirm_addiamuser": {"target": USER, "current_profile": "DEFAULT",
                        "current_region": "ap-singapore-1",
                        "draft": {"name": "new_user", "email": "new@example.com"},
                        "tenancy": "ocid1.tenancy.oc1..aaaaaaa1"},
 "confirm_addlowpriv": {"target": USER, "current_profile": "DEFAULT",
                        "current_region": "ap-singapore-1",
                        "draft": {"name": "billing_user", "email": "bill@example.com"},
                        "result": {"groups": ["BillingReaders"]}},
 "confirm_resetpwd": {"user": USER2, "password_present": True},
 "confirm_createapikey": {"user": USER,
                          "key_data": {"fingerprint": "aa:bb:cc:dd",
                                       "pem_present": True},
                          "region": "ap-singapore-1",
                          "tenancy": "ocid1.tenancy.oc1..aaaaaaa1"},
 "confirm_createbotuser": {"target": USER, "profile": "DEFAULT",
                           "region": "ap-singapore-1",
                           "result": {"user_id": USER["id"], "group": "api_user",
                                      "policy": "api_user"},
                           "key_data": {"fingerprint": "aa:bb:cc:dd",
                                        "pem_present": True},
                           "tenancy": "ocid1.tenancy.oc1..aaaaaaa1"},
 "confirm_addadmin": {"admin": {"name": "new_admin", "email": "admin@example.com"},
                      "user": {"id": "ocid1.user.oc1..aaaaaaa3"},
                      "group_id": ADMIN_GROUP["id"],
                      "tenancy": "ocid1.tenancy.oc1..aaaaaaa1"},
 "unknown_confirm": {},
}
VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "create", "error_text": "create failed"},
 {"error_stage": "deliver", "error_text": "send failed"},
 {"error_stage": "group", "error_text": "group lookup failed"},
 {"error_stage": "add_group", "error_text": "add failed"},
 {"error": "remote failed"}, {"user": None}, {"user": {}},
 {"idx": -1}, {"idx": 99}, {"idx": "abc"}, {"idx": "1"}, {"idx": ""},
 {"entries": []}, {"keys": []}, {"groups": []}, {"policies": []},
 {"protected": True}, {"denied": True},
 {"denied": "❌ 自定义拒绝。"}, {"cap_denied": True},
 {"cap_denied": "❌ 需要管理员。"}, {"current_key": True},
 {"current_user": True}, {"confirmed": ""},
 {"confirmed": "other-target"}, {"confirmed": None},
 {"current_profile": "ACCOUNT2"}, {"current_region": "us-ashburn-1"},
 {"stored_profile": "ACCOUNT2"}, {"stored_region": "us-ashburn-1"},
 {"owner": {"id": USER["id"], "name": "api_user", "profile": "ACCOUNT2"}},
 {"owner": {"name": "no-id"}},
 {"target": None}, {"target": {}},
 {"target": {"id": USER2["id"], "name": "operator", "profile": "ACCOUNT2"}},
 {"draft": {}}, {"draft": {"name": "only_name"}},
 {"draft": {"email": "only@example.com"}},
 {"admin": {}}, {"admin": {"name": "only_name"}},
 {"new_desc": None}, {"new_desc": ""}, {"new_email": None},
 {"password_present": False}, {"precheck": "❌ 预检未通过：最后一个管理员。"},
 {"precheck": {"text": "❌ 预检对象已变化。"}},
 {"locked": {"error": "locked delete failed"}},
 {"result": {"groups": [{"name": "BillingReaders"}, "Auditors"],
             "role_warning": True}},
 {"result": {"role_warning": True}},
 {"key_data": {"fingerprint": "ee:ff:00:11", "state": "CREATING",
               "pem_present": True}},
 {"key_data": {}}, {"rollback_error": True},
 {"group_id": None}, {"group_id": ""},
 {"idx": 1, "confirmed": ADMIN_GROUP["id"]},
 {"region": "us-ashburn-1", "tenancy": "ocid1.tenancy.oc1..bbbbbbb1"},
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
