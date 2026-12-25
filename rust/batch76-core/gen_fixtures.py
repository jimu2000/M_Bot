#!/usr/bin/env python3
import json, pathlib
from batch76_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

U = "ocid1.user.oc1..aaaaaaa1"
U2 = "ocid1.user.oc1..bbbbbbb2"
for inp in [{"code": "NotAuthorizedOrNotFound", "msg": "nope"},
            {"code": "NotAuthorizedOrNotFound", "msg": "x",
             "admin_text": "自定义"},
            {"msg": "description size must be between 1 and 400 chars"},
            {"code": "Other", "msg": "boom"}, {"msg": None}, {}]:
    add("translate_iam_message", inp)
for inp in [{"text": "  boom  "},
            {"text": "x", "authz_failure": True},
            {"text": '{"code":"NotAuthorizedOrNotFound","message":"no"}'},
            {"text": '{"code":"X","message":" description size must be '
                     'between 1 and 400 "}'},
            {"text": '{"code":"X","message":""}'},
            {"text": "{not json"},
            {"text": "y" * 250},
            {"text": "boom", "sanitized": "clean"},
            {"text": '{"a":1}', "parsed": {"code": "C", "message": "m"}},
            {"text": '{"a":1}', "parsed": None}, {}]:
    add("short_iam_message", inp)
for inp in [{"default": "DEFAULT", "bound": "ACCOUNT2"},
            {"default": "DEFAULT"}, {"bound": ""}, {}]:
    add("bound_profile", inp)
for inp in [{"requested": " ACCOUNT2 ", "bound": "DEFAULT"},
            {"bound": "DEFAULT"},
            {"requested": "ACCOUNT2", "resolved": "ACCOUNT3"},
            {"requested": "X", "error": "拒绝"},
            {"error": {"status": 403, "body": {"ok": False, "error": "d"}}},
            {}]:
    add("data_profile", inp)
for inp in [{"profile": "DEFAULT", "tenancy": "t1", "compartment": "c1"},
            {"bound": "ACCOUNT2", "compartment": "c1"}, {}]:
    add("iam_cli", inp)
for inp in [{"user": U, "current": U}, {"user": U, "current": U2},
            {"user": "", "current": U}, {"user": U}, {}]:
    add("is_current_user", inp)
for inp in [{"user": U, "current_user": U, "fingerprint": " AA:BB ",
             "current_fp": "aa:bb"},
            {"user": U, "current_user": U2, "fingerprint": "aa",
             "current_fp": "aa"},
            {"user": U, "current_user": U, "fingerprint": "",
             "current_fp": ""},
            {"user": U, "current_user": U, "fingerprint": "aa",
             "current_fp": "bb"}, {}]:
    add("is_current_key", inp)
for inp in [{"bound_user": U, "requested": U2}, {}]:
    add("caller_user", inp)
for inp in [{"role": "super_admin"}, {"role": "admin"}, {}]:
    add("is_super_admin", inp)
for inp in [{"protected": True}, {"protected": False}, {}]:
    add("protected_error", inp)
for inp in [{"protected": True, "caller": U, "protected_list": [U]},
            {"protected": True, "caller": U2, "protected_list": [U]},
            {"protected": False, "caller": U2, "protected_list": []},
            {"protected": True, "caller": " ", "protected_list": [U]}, {}]:
    add("is_hidden_user", inp)
for inp in [{"profile": "DEFAULT", "action": "delete_user", "target": U,
             "caller": U2, "bound": "DEFAULT", "kwargs": {"x": 1}},
            {"action": "x", "data_denied": "数据拒绝"},
            {"action": "x", "error_stage": "authorize",
             "error_text": "无权限"},
            {"action": "x", "error_text": "拒绝2"}, {}]:
    add("authorize_iam", inp)
for inp in [{"profile": "DEFAULT", "tenancy": "t1", "caller": U,
             "bound": "DEFAULT",
             "capability": {"is_admin": True, "can_manage": False}}, {}]:
    add("detect_capability", inp)
for inp in [{"capability": {"is_admin": True}},
            {"capability": {"is_admin": False}},
            {"capability": {}, "admin_text": "自定义"}, {}]:
    add("admin_capability_error", inp)
for inp in [{"capability": {"can_manage": True}},
            {"capability": {"can_manage": False}}, {}]:
    add("manage_capability_error", inp)
for inp in [{"profile": "DEFAULT"}, {"profile": "DEFAULT",
                                     "denied": "拒绝"}, {}]:
    add("require_manage", inp)
USERS = [{"name": "api_user"}, {"name": "other"}]
for inp in [{"profile": "DEFAULT", "users": USERS, "caller": U,
             "hidden": 2, "super": True},
            {"profile": "DEFAULT", "users": USERS, "caller": U,
             "hidden": 2, "super": False},
            {"data_profile": "ACCOUNT2", "visible": USERS[:1],
             "users": USERS, "hidden": [{"name": "root"}],
             "role": "super_admin", "caller": U2},
            {"users": [], "hidden": "x", "super": True},
            {"denied": "无权限"},
            {"data_error": "数据拒绝"},
            {"error_stage": "value", "error_text": "未知账号：X"},
            {"error_stage": "value"},
            {"error_stage": "other", "error_text": "boom", "status": 500},
            {"error_stage": "oci", "error_text": "boom"}, {}]:
    add("list_iam_users_route", inp)
B = {"name": " alice ", "email": "a@example.com", "description": "d"}
for inp in [{"body": B, "user": {"name": "alice"}, "caller": U},
            {"body": {"name": "bob", "email": "b@example.com"}},
            {"body": {"name": "", "email": "b@example.com"}},
            {"body": {"name": "bob"}},
            {"body": B, "denied": "拒绝"},
            {"body": B, "capability_denied": True},
            {"body": B, "capability": {"can_manage": False}},
            {"body": B, "capability": {"can_manage": True},
             "user": {"name": "alice"}},
            {"body": B, "error_stage": "value", "error_text": "已存在"},
            {"body": B, "error_stage": "value"},
            {"body": B, "error_stage": "other", "short": "boom",
             "status": 500}, {}]:
    add("create_iam_user_route", inp)
BA = {**B, "confirm": True}
for inp in [{"body": BA, "result": {"user": {"name": "alice"},
                                   "admin": True, "group_id": "g1"}},
            {"body": BA, "result": {"group_error": "加组失败"}},
            {"body": B},
            {"body": {"name": "", "email": "", "confirm": True}},
            {"body": BA, "denied": "拒绝"},
            {"body": BA, "capability": {"is_admin": False}},
            {"body": BA, "error_stage": "value", "error_text": "x"},
            {"body": BA, "error_stage": "other", "short": "boom"}, {}]:
    add("create_admin_route", inp)
for inp in [{"body": B, "result": {"user": {"name": "alice"}, "id": "u1",
                                   "groups": ["g"], "policies": ["p"],
                                   "billing": True, "manage": False,
                                   "role_warning": None}},
            {"body": {**B, "billing": False, "manage": True}},
            {"body": {"name": "bob"}},
            {"body": B, "denied": "拒绝"},
            {"body": B, "capability_denied": True},
            {"body": B, "error_stage": "value"},
            {"body": B, "error_stage": "other", "short": "boom"}, {}]:
    add("create_low_route", inp)
for inp in [{"ocids": [U2, U]}, {"ocids": []},
            {"denied": True, "ocids": [U]}, {}]:
    add("list_protected_route", inp)
for inp in [{"body": {"ocid": " " + U + " "}, "updated": [U]},
            {"body": {"seed_current": True}, "caller": U, "updated": [U, U2]},
            {"body": {"ocid": "bad"}},
            {"body": {}},
            {"body": {"ocid": U}, "valid": False},
            {"body": {"ocid": "anything"}, "valid": True, "updated": []},
            {"body": {"ocid": U}, "error_text": "已存在"},
            {"body": {"ocid": U}, "denied": "拒绝"}, {}]:
    add("add_protected_route", inp)
for inp in [{"ocid": U, "current": [U, U2], "updated": [U2]},
            {"ocid": U, "current": [U]},
            {"ocid": U2, "current": [U]},
            {"ocid": " " + U + " ", "current": [U, U2]},
            {"ocid": U, "current": [U, U2], "error_text": "x"},
            {"ocid": U, "denied": "拒绝"}, {}]:
    add("remove_protected_route", inp)
for inp in [{"body": {"email": " bot@example.com "},
             "result": {"user": {"id": "u1", "name": "api_user"}},
             "key": {"fingerprint": "aa:bb", "state": "ACTIVE",
                     "private_present": True},
             "tenancy": "t1", "region": "ap-singapore-1", "caller": U},
            {},
            {"body": {}, "config": {"profile": "api_user", "user": "u1"}},
            {"denied": "拒绝"},
            {"capability": {"is_admin": False}},
            {"error_stage": "value", "error_text": "已存在"},
            {"error_stage": "value"},
            {"error_stage": "other", "error_text": "boom", "status": 500}]:
    add("create_bot_route", inp)
for inp in [{"id": "u1", "profile": "DEFAULT", "caller": U,
             "tenancy": "t1"},
            {"id": "u1", "protected": True},
            {"id": "u1", "protected_denied": "自定义保护"},
            {"id": "u1", "denied": "拒绝"},
            {"id": "u1", "current": True},
            {"id": "u1", "verify_error": "校验失败"},
            {"id": "u1", "protected_checks": [True, False]},
            {"id": "u1", "last_error": "查管理员失败"},
            {"id": "u1", "last_admin": True},
            {"id": "u1", "protected_checks": [False, True]},
            {"id": "u1", "protected_checks": [False, False],
             "error_stage": "value", "error_text": "x"},
            {"id": "u1", "error_stage": "value"},
            {"id": "u1", "error_stage": "other", "short": "boom",
             "status": 500}, {}]:
    add("delete_iam_user_route", inp)
add("iam_body_defaults", {})
add("iam_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
