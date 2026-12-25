#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic OCID/email)."""
import json, pathlib
from batch39_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
CASES = []


def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})


# extract_data / extract_list
for i, r in enumerate([{"data": [1, 2]}, {"data": None}, {"x": 1},
                       [1], "s", None, 42, {"data": {"id": "ocid1.fake"}}]):
    add(f"extract-data-{i}", "extract_data", {"result": r})
for i, r in enumerate([{"data": [1]}, {"data": "x"}, {"data": None}, {},
                       [1, 2], "s", None, {"data": []}]):
    add(f"extract-list-{i}", "extract_list", {"result": r})

# create_user_args
add("create-basic", "create_user_args",
    {"compartment": "ocid1.tenancy.fake", "name": "api_user",
     "email": "api@example.com", "description": None})
add("create-no-email", "create_user_args",
    {"compartment": "comp-1", "name": "api_user", "email": "",
     "description": "  hello  "})
add("create-desc-empty", "create_user_args",
    {"compartment": "comp-1", "name": "n1", "description": "   "})
add("create-desc-400", "create_user_args",
    {"compartment": "comp-1", "name": "n1", "description": "x" * 400})
add("create-desc-401", "create_user_args",
    {"compartment": "comp-1", "name": "n1", "description": "x" * 401})
add("create-long-name", "create_user_args",
    {"compartment": "comp-1", "name": "n" * 500, "description": None})
add("create-desc-num", "create_user_args",
    {"compartment": "comp-1", "name": "n1", "description": 42})
add("create-email-num", "create_user_args",
    {"compartment": "comp-1", "name": "n1", "email": 0})

# group_id
GROUPS = [{"name": "Administrators", "id": "ocid1.group.fake1"},
          {"name": "MBOT_Billing_Readers", "id": "ocid1.group.fake2"},
          {"name": "Administrators", "id": "ocid1.group.fake3"}]
add("group-hit", "group_id", {"groups": GROUPS, "name": "Administrators"})
add("group-hit2", "group_id",
    {"groups": GROUPS, "name": "MBOT_Billing_Readers"})
add("group-miss", "group_id", {"groups": GROUPS, "name": "Nope"})
add("group-empty", "group_id", {"groups": [], "name": "A"})
add("group-nolist", "group_id", {"groups": None, "name": "A"})
add("group-noid", "group_id",
    {"groups": [{"name": "A"}], "name": "A"})

# build_config
add("config-ok", "build_config",
    {"profile": "DEFAULT", "user": "ocid1.user.fake",
     "fingerprint": "aa:bb:cc", "tenancy": "ocid1.tenancy.fake",
     "region": "ap-seoul-1"})
add("config-default-region", "build_config",
    {"profile": "P1", "user": "ocid1.user.fake", "fingerprint": "aa",
     "tenancy": "ocid1.tenancy.fake", "region": ""})
add("config-missing-user", "build_config",
    {"profile": "P1", "user": "", "fingerprint": "aa",
     "tenancy": "ocid1.tenancy.fake"})
add("config-missing-profile", "build_config",
    {"profile": None, "user": "u", "fingerprint": "aa", "tenancy": "t"})
add("config-num", "build_config",
    {"profile": "P1", "user": 42, "fingerprint": "aa", "tenancy": "t",
     "region": None})

# normalize_statement
for i, t in enumerate(["Allow  GROUP   X\tto\nread", "  padded  ",
                       "NoSpace", "", "a\u00a0b", None, 42]):
    add(f"normalize-{i}", "normalize_statement", {"text": t})

# billing / user_manager statements
for i, g in enumerate(["MBOT_Billing_Readers", " administrators ",
                       "ADMINISTRATORS", "", "   ", None, 42,
                       "Custom Group"]):
    add(f"billing-{i}", "billing_statements", {"group": g})
for i, g in enumerate(["MBOT_User_Managers", "Administrators", "",
                       None, " ops "]):
    add(f"usermgr-{i}", "user_manager_statements", {"group": g})

# check_forbidden
add("forbid-ok", "check_forbidden",
    {"statements": ["Allow group MBOT_Billing_Readers to read usage-report in tenancy"],
     "context": "billing", "extra": []})
add("forbid-groups", "check_forbidden",
    {"statements": ["Allow group X to manage groups in tenancy"],
     "context": "billing", "extra": []})
add("forbid-admin", "check_forbidden",
    {"statements": ["Allow group Administrators to read foo in tenancy"],
     "context": "ctx", "extra": []})
add("forbid-extra", "check_forbidden",
    {"statements": ["Allow group X to manage users in tenancy"],
     "context": "billing", "extra": ["manage users"]})
add("forbid-order", "check_forbidden",
    {"statements": ["manage policies and manage all-resources"],
     "context": "ctx", "extra": []})
add("forbid-nonstring", "check_forbidden",
    {"statements": [42, None, "Allow group X to inspect invoices in tenancy"],
     "context": "ctx", "extra": None})
add("forbid-case", "check_forbidden",
    {"statements": ["ALLOW GROUP X TO MANAGE API KEYS IN TENANCY"],
     "context": "ctx", "extra": []})
add("forbid-empty", "check_forbidden",
    {"statements": [], "context": "ctx", "extra": ["x"]})

# filter_old_statements
OLD = ["Allow group MBOT_Billing_Readers to read usage-report in tenancy",
       "Allow group X to inspect invoices in tenancy",
       "Allow group X to manage usage-budgets in tenancy",
       "Allow group X to manage users in tenancy",
       "Allow group X to readx foo in tenancy",
       "allow  group  Y  to  read  foo",
       "Custom statement here", 42, None,
       "Allow group X to inspect-foo in tenancy"]
add("filter-basic", "filter_old_statements",
    {"old": OLD, "expected": ["custom statement here"]})
add("filter-expected-norm", "filter_old_statements",
    {"old": ["Allow group X to manage users in tenancy"],
     "expected": ["allow group x to manage users in tenancy"]})
add("filter-empty", "filter_old_statements", {"old": [], "expected": []})
add("filter-nolist", "filter_old_statements",
    {"old": None, "expected": None})

add("constants", "iam_constants", {})

# last_admin_decision
ADM = [{"name": "Administrators", "id": "ocid1.group.fake1"}]
add("last-true", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": "ocid1.user.fake"}],
     "user": "ocid1.user.fake"})
add("last-two", "last_admin_decision",
    {"groups": ADM,
     "members": [{"user-id": "u1"}, {"user-id": "u2"}], "user": "u1"})
add("last-dup", "last_admin_decision",
    {"groups": ADM,
     "members": [{"user-id": "u1"}, {"user-id": "u1"}], "user": "u1"})
add("last-other", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": "u2"}], "user": "u1"})
add("last-empty-members", "last_admin_decision",
    {"groups": ADM, "members": [], "user": "u1"})
add("last-no-group", "last_admin_decision",
    {"groups": [], "members": [{"user-id": "u1"}], "user": "u1"})
add("last-group-noid", "last_admin_decision",
    {"groups": [{"name": "Administrators"}],
     "members": [{"user-id": "u1"}], "user": "u1"})
add("last-members-nolist", "last_admin_decision",
    {"groups": ADM, "members": {"user-id": "u1"}, "user": "u1"})
add("last-member-noid", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": "u1"}, {}], "user": "u1"})
add("last-member-nondict", "last_admin_decision",
    {"groups": ADM, "members": ["u1"], "user": "u1"})
add("last-user-empty", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": "u1"}], "user": ""})
add("last-user-none", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": "u1"}], "user": None})
add("last-user-space", "last_admin_decision",
    {"groups": ADM, "members": [{"user-id": " "}], "user": " "})

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures")
