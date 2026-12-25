#!/usr/bin/env python3
import json, pathlib
from batch24_pure_spec import dispatch, ACTION_LABELS
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})
for a in ACTION_LABELS:
    add(f"label-{a}", "action_label", {"action": a})
add("label-unknown", "action_label", {"action": "nope"})
add("label-none", "action_label", {"action": None})
for role in ["super_admin","iam_admin","readonly","bot_api","nope",None]:
    for a in ["create_user","create_admin","delete_policy","list_users",
              "read_billing","manage_roles","nope"]:
        add(f"allowed-{role}-{a}", "role_allowed", {"role": role, "action": a})
add("allowed-super-unknown-action", "role_allowed", {"role":"super_admin","action":"unknown_action"})
P = ["ocid1.user.oc1..fakeadmin1"]
add("authz-unknown", "authorize", {"role":"super_admin","action":"nope"})
add("authz-super-create-admin", "authorize", {"role":"super_admin","action":"create_admin"})
add("authz-iam-create-admin", "authorize", {"role":"iam_admin","action":"create_admin"})
add("authz-iam-create-user", "authorize", {"role":"iam_admin","action":"create_user"})
add("authz-readonly-list", "authorize", {"role":"readonly","action":"list_users"})
add("authz-readonly-delete", "authorize", {"role":"readonly","action":"delete_user"})
add("authz-bot-list", "authorize", {"role":"bot_api","action":"list_users"})
add("authz-protected-super-view", "authorize",
    {"role":"super_admin","action":"view_user","target":P[0],"protected":P})
add("authz-protected-super-delete", "authorize",
    {"role":"super_admin","action":"delete_user","target":P[0],"protected":P})
add("authz-protected-iam-list", "authorize",
    {"role":"iam_admin","action":"list_users","target":P[0],"protected":P})
add("authz-protected-spaces", "authorize",
    {"role":"super_admin","action":"list_api_keys","target":" "+P[0]+" ","protected":P})
add("authz-unprotected-target", "authorize",
    {"role":"iam_admin","action":"delete_user","target":"ocid1.user.oc1..other","protected":P})
add("authz-admin-group-iam", "authorize",
    {"role":"iam_admin","action":"add_to_group","group_name":"Administrators"})
add("authz-admin-group-flag", "authorize",
    {"role":"iam_admin","action":"remove_from_group","is_admin_group":True})
add("authz-admin-group-super", "authorize",
    {"role":"super_admin","action":"add_to_group","group_name":"Administrators"})
add("authz-normal-group-iam", "authorize",
    {"role":"iam_admin","action":"add_to_group","group_name":"Operators"})
add("authz-group-spaces", "authorize",
    {"role":"readonly","action":"add_to_group","group_name":" Administrators "})
add("authz-short-target", "authorize",
    {"role":"iam_admin","action":"delete_user","target":"ab","protected":["ab"]})
add("authz-short4-target", "authorize",
    {"role":"iam_admin","action":"delete_user","target":"abcd","protected":["abcd"]})
add("authz-nonstring-target", "authorize",
    {"role":"iam_admin","action":"delete_user","target":12345,"protected":["12345"]})
add("authz-nonstring-group", "authorize",
    {"role":"iam_admin","action":"add_to_group","group_name":12345})
for role in ["super_admin","iam_admin","readonly","bot_api",None]:
    add(f"billing-{role}", "billing_allowed", {"role": role})
(HERE/"fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
print(len(cases), "fixtures")
