#!/usr/bin/env python3
import json, pathlib
from batch77_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

U = "ocid1.user.oc1..aaaaaaa1"
U2 = "ocid1.user.oc1..bbbbbbb2"
G = [{"id": "g1", "name": "Administrators"}, {"id": "g2", "name": " Readers "},
     {"id": "g3", "name": ""}]
KEY = {"fingerprint": "aa:bb", "state": "ACTIVE"}
for inp in [{"id": "u1", "keys": [KEY], "caller": U},
            {"id": "u1", "keys": []},
            {"id": "u1", "hidden": True},
            {"id": "u1", "hidden": True, "denied": "x"},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "error_stage": "value", "error_text": "未知账号：X"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "error_text": "boom",
             "status": 500},
            {"id": "u1", "error_stage": "other"},
            {"keys": "bad"}, {}]:
    add("list_api_keys_route", inp)
for inp in [{"id": "u1", "body": {"public_key": " ssh-rsa AAAA "},
             "key": KEY, "caller": U},
            {"id": "u1", "body": {"public": "ssh-ed25519 AAAA"}},
            {"id": "u1", "body": {}},
            {"id": "u1", "body": {"public_key": "  "}},
            {"id": "u1", "body": {"public_key": "k"}, "protected": True},
            {"id": "u1", "body": {"public_key": "k"},
             "protected_denied": "自定义"},
            {"id": "u1", "body": {"public_key": "k"}, "denied": "拒绝"},
            {"id": "u1", "body": {"public_key": "k"},
             "error_stage": "value", "error_text": "已存在"},
            {"id": "u1", "body": {"public_key": "k"}, "error_stage": "value"},
            {"id": "u1", "body": {"public_key": "k"},
             "error_stage": "other", "error_text": "boom"}, {}]:
    add("upload_api_key_route", inp)
for inp in [{"id": "u1", "key_data": [KEY, True], "caller": U,
             "tenancy": "t1", "region": "ap-singapore-1"},
            {"id": "u1", "key_data": {**KEY, "private_present": True}},
            {"id": "u1", "key_data": [KEY, False],
             "users": [{"id": "u1", "name": "api_user"}]},
            {"id": "u1", "key_data": [KEY, True],
             "users": [{"id": "u2", "name": "other"}]},
            {"id": "u1", "key_data": [KEY, True],
             "users": [{"id": "u1", "name": ""}]},
            {"id": "u1", "key": KEY, "private_present": True,
             "config": {"profile": "api_user", "user": "u1"}},
            {"id": "u1", "protected": True},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "error_stage": "value", "error_text": "x"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "error_text": "boom"}, {}]:
    add("create_api_key_route", inp)
for inp in [{"id": "u1", "fingerprint": "aa:bb", "caller": U},
            {"id": "u1", "fingerprint": "aa:bb", "current": True},
            {"id": "u1", "protected": True},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "error_stage": "value", "error_text": "x"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "error_text": "boom"}, {}]:
    add("delete_api_key_route", inp)
for inp in [{"id": "u1", "caller": U},
            {"id": "u1", "password_present": False},
            {"id": "u1", "protected": True},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "error_stage": "value", "error_text": "x"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "error_text": "boom"},
            {"id": "u1", "error_stage": "other", "current": True,
             "error_text": "NotAuthorizedOrNotFound"},
            {"id": "u1", "error_stage": "other", "current": True,
             "error_text": "PATCH request failed", "status": 403},
            {"id": "u1", "error_stage": "other", "current": False,
             "error_text": "NotAuthorizedOrNotFound"}, {}]:
    add("reset_password_route", inp)
for inp in [{"id": "u1", "body": {"description": "d"},
             "user": {"name": "alice"}, "caller": U},
            {"id": "u1", "body": {"email": "a@example.com"}},
            {"id": "u1", "body": {"description": "", "email": None}},
            {"id": "u1", "body": {}},
            {"id": "u1", "body": {"description": "d"}, "protected": True},
            {"id": "u1", "body": {"description": "d"}, "denied": "拒绝"},
            {"id": "u1", "body": {"description": "d"},
             "capability_denied": True},
            {"id": "u1", "body": {"description": "d"},
             "capability": {"can_manage": False}},
            {"id": "u1", "body": {"description": "d"},
             "capability": {"can_manage": True}, "user": {"name": "a"}},
            {"id": "u1", "body": {"description": "d"},
             "error_stage": "value", "error_text": "x"},
            {"id": "u1", "body": {"description": "d"}, "error_stage": "value"},
            {"id": "u1", "body": {"description": "d"},
             "error_stage": "other", "short": "boom"}, {}]:
    add("update_iam_user_route", inp)
for inp in [{"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "caller": U, "tenancy": "t1"},
            {"id": "u1", "body": {"group_id": "g2"}, "groups": G},
            {"id": "u1", "body": {"group_id": "g3"}, "groups": G},
            {"id": "u1", "body": {"group_id": "gx"}, "groups": G},
            {"id": "u1", "body": {"group_id": " "}, "groups": G},
            {"id": "u1", "body": {}, "groups": G},
            {"id": "u1", "body": {"group_id": "g1", "group_name": "伪造"},
             "groups": G},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "protected": True},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "data_denied": "数据拒绝"},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "denied": "拒绝"},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "capability_denied": True},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "capability": {"is_admin": False, "can_manage": False}},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "capability": {"is_admin": True, "can_manage": False}},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "error_stage": "list_value", "error_text": "x"},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "error_stage": "list_other", "short": "boom"},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "error_stage": "value", "error_text": "x"},
            {"id": "u1", "body": {"group_id": "g1"}, "groups": G,
             "error_stage": "other", "short": "boom"}, {}]:
    add("add_to_group_route", inp)
for op, field in [("list_groups_route", "groups"),
                  ("list_policies_route", "policies")]:
    for inp in [{"profile": "DEFAULT", field: G if field == "groups"
                 else [{"id": "p1"}]},
                {"data_profile": "ACCOUNT2", field: []},
                {"denied": "拒绝"},
                {"data_denied": "数据拒绝"},
                {"error_stage": "value", "error_text": "未知账号：X"},
                {"error_stage": "value"},
                {"error_stage": "other", "short": "boom"}, {}]:
        add(op, inp)
for inp in [{"id": "u1", "profile": "DEFAULT", "groups": G, "caller": U},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "data_denied": "数据拒绝"},
            {"id": "u1", "error_stage": "value", "error_text": "x"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "short": "boom"}, {}]:
    add("list_user_groups_route", inp)
for inp in [{"id": "u1", "group": "g1", "groups": G, "caller": U,
             "tenancy": "t1"},
            {"id": "u1", "group": "g2", "groups": G,
             "query_group_name": "伪造"},
            {"id": "u1", "group": "g3", "groups": G},
            {"id": "u1", "group": "gx", "groups": G},
            {"id": "u1", "group": "g1", "groups": G, "protected": True},
            {"id": "u1", "group": "g1", "groups": G,
             "data_denied": "数据拒绝"},
            {"id": "u1", "group": "g1", "groups": G, "denied": "拒绝"},
            {"id": "u1", "group": "g1", "groups": G,
             "capability_denied": True},
            {"id": "u1", "group": "g1", "groups": G,
             "protected_recheck": True},
            {"id": "u1", "group": "g1", "groups": G, "current": True},
            {"id": "u1", "group": "g2", "groups": G, "current": True},
            {"id": "u1", "group": "g1", "groups": G,
             "error_stage": "list_other", "short": "boom"},
            {"id": "u1", "group": "g1", "groups": G,
             "error_stage": "value", "error_text": "x"},
            {"id": "u1", "group": "g1", "groups": G,
             "error_stage": "other", "short": "boom"}, {}]:
    add("remove_from_group_route", inp)
for op in ["delete_policy_route", "delete_group_route"]:
    for inp in [{"id": "x1", "caller": U, "tenancy": "t1"},
                {"id": "x1", "denied": "拒绝"},
                {"id": "x1", "capability_denied": True},
                {"id": "x1", "capability": {"is_admin": False}},
                {"id": "x1", "capability": {"is_admin": True}},
                {"id": "x1", "error_stage": "value", "error_text": "x"},
                {"id": "x1", "error_stage": "value"},
                {"id": "x1", "error_stage": "other", "short": "boom"}, {}]:
        add(op, inp)
for inp in [{"id": "u1", "device": "d1", "caller": U},
            {"id": "u1", "device": "d1", "protected": True},
            {"id": "u1", "device": "d1", "denied": "拒绝"},
            {"id": "u1", "device": "d1", "error_stage": "value",
             "error_text": "x"},
            {"id": "u1", "device": "d1", "error_stage": "value"},
            {"id": "u1", "device": "d1", "error_stage": "other",
             "short": "boom"}, {}]:
    add("delete_mfa_route", inp)
for inp in [{"id": "p1", "body": {"statements": ["Allow group g to read all"]},
             "caller": U},
            {"id": "p1", "body": {"statements": [" a ", "b"]},
             "result": {"policy": {"id": "p1"}}},
            {"id": "p1", "body": {"statements": []}},
            {"id": "p1", "body": {"statements": [""]}},
            {"id": "p1", "body": {"statements": ["a", 1]}},
            {"id": "p1", "body": {"statements": "a"}},
            {"id": "p1", "body": {}},
            {"id": "p1", "body": {"statements": ["a"]}, "denied": "拒绝"},
            {"id": "p1", "body": {"statements": ["a"]},
             "capability_denied": True},
            {"id": "p1", "body": {"statements": ["a"]},
             "capability": {"is_admin": False}},
            {"id": "p1", "body": {"statements": ["a"]},
             "error_stage": "value", "error_text": "x"},
            {"id": "p1", "body": {"statements": ["a"]},
             "error_stage": "value"},
            {"id": "p1", "body": {"statements": ["a"]},
             "error_stage": "other", "short": "boom"}, {}]:
    add("update_policy_route", inp)
for inp in [{"profile": "DEFAULT",
             "data": {"is_admin": True, "groups": ["Administrators"],
                      "role": "super_admin"}},
            {"profile": "DEFAULT",
             "data": {"is_admin": False, "groups": ["Readers"]}},
            {"profile": "DEFAULT", "super": True,
             "data": {"groups": ["Readers"]}},
            {"data_profile": "ACCOUNT2", "data": {}},
            {"denied": "拒绝"},
            {"data_denied": "数据拒绝"},
            {"error_stage": "value", "error_text": "未知账号：X"},
            {"error_stage": "value"},
            {"error_stage": "other", "short": "boom"}, {}]:
    add("iam_capability_route", inp)
for inp in [{"roles": {U2: "readonly", U: "super_admin"}},
            {"roles": {U: "custom"}},
            {"roles": {}},
            {"roles": {U: "bot_api"}, "denied": "拒绝"},
            {"roles": {U: "bot_api"}, "error_stage": "corrupt"},
            {"roles": {U: "bot_api"}, "corrupt": True, "status": 503}, {}]:
    add("list_roles_route", inp)
for inp in [{"body": {"ocid": U, "role": "readonly"},
             "old_roles": {U: "iam_admin"}},
            {"body": {"ocid": " " + U + " ", "role": " super_admin "}},
            {"body": {"ocid": U, "role": "bot_api"}, "old": "readonly"},
            {"body": {"ocid": "bad", "role": "readonly"}},
            {"body": {"ocid": U, "role": "admin"}},
            {"body": {"ocid": U, "role": ""}},
            {"body": {"ocid": U, "role": "readonly"}, "protected": True},
            {"body": {"ocid": U, "role": "super_admin"}, "protected": True},
            {"body": {"ocid": "anything", "role": "readonly"},
             "valid": True},
            {"body": {"ocid": U, "role": "readonly"}, "valid": False},
            {"body": {"ocid": U, "role": "readonly"}, "denied": "拒绝"},
            {"body": {"ocid": U, "role": "readonly"},
             "error_stage": "corrupt"},
            {"body": {"ocid": U, "role": "readonly"},
             "error_stage": "value", "error_text": "x"},
            {"body": {"ocid": U, "role": "readonly"},
             "error_stage": "value"},
            {"body": {"ocid": U, "role": "readonly"}, "error_stage": "os"},
            {"body": {"ocid": U, "role": "readonly"},
             "error_stage": "other", "status": 503}, {}]:
    add("set_role_route", inp)
add("iam2_body_defaults", {})
add("iam2_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
