#!/usr/bin/env python3
import json, pathlib
from batch23_pure_spec import run_op
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": run_op(op, inp)})

U1 = "ocid1.user.oc1..aaaa1111"
U2 = "ocid1.user.oc1..bbbb2222"
U3 = "ocid1.user.oc1..cccc3333"
for i, r in enumerate(["super_admin", "iam_admin", "readonly", "bot_api",
                       "nope", "", None, 0, False]):
    add(f"label-{i}", "role_label", {"role": r})
for i, (data, missing) in enumerate([
        ({"roles": {U1: "super_admin", U2: "readonly"}}, False),
        ({"roles": {U1: "super_admin"}}, True),
        ({"roles": {}}, False), ({"roles": []}, False), ({}, False),
        (None, False), ("x", False),
        ({"roles": {U1: "bad", U2: "bot_api", "bad": "readonly",
                    " ocid1.user.oc1..dddd4444": "readonly",
                    f"{U3} ": "iam_admin"}}, False),
        ({"roles": {U1: "readonly", f"{U1} ": "super_admin"}}, False)]):
    add(f"parse-{i}", "parse_roles", {"data": data, "file_missing": missing})
for i, roles in enumerate([
        {U1: "super_admin"}, {}, None, {U1: "bad"}, {"bad": "readonly"},
        {f"{U1} ": "readonly"}, {U2: "bot_api", U1: "iam_admin"},
        {U1: None}, {"ocid1.user.": "readonly"}]):
    add(f"clean-{i}", "clean_roles", {"roles": roles})
for i, roles in enumerate([{U2: "readonly", U1: "super_admin"}, {},
                           {U1: "bad"}, None]):
    add(f"payload-{i}", "roles_payload", {"roles": roles})
for i, (roles, status, ocid, role) in enumerate([
        ({}, "present", U1, "super_admin"),
        ({U1: "readonly"}, "present", U1, "iam_admin"),
        ({}, "missing", U2, "bot_api"),
        ({}, "corrupt", U1, "readonly"),
        ({}, "present", "bad", "readonly"),
        ({}, "present", U1, "bad"),
        ({}, "present", None, "readonly"),
        (None, "present", f"{U3} ", "readonly"),
        ({"bad": "readonly"}, "present", U1, "readonly")]):
    add(f"set-{i}", "set_role", {"roles": roles, "status": status,
                                 "ocid": ocid, "role": role})
for i, (roles, status, ocid) in enumerate([
        ({U1: "readonly", U2: "bot_api"}, "present", U1),
        ({U1: "readonly"}, "present", U2),
        ({U1: "readonly"}, "corrupt", U1),
        ({U1: "readonly"}, "present", None),
        ({U1: "readonly"}, "missing", f" {U1} "),
        (None, "present", U1),
        ({"bad": "readonly"}, "present", U1)]):
    add(f"remove-{i}", "remove_role",
        {"roles": roles, "status": status, "ocid": ocid})
BASE = {"actor": U1, "protected": [U1], "status": "present",
        "bootstrap": False, "allow_empty": False,
        "roles": {U1: "readonly", U2: "iam_admin"}}
for i, over in enumerate([
        {}, {"actor": U2}, {"actor": U3}, {"actor": f" {U1} "},
        {"protected": [], "allow_empty": True},
        {"protected": [], "allow_empty": False},
        {"protected": None, "status": "corrupt"},
        {"protected": None, "roles": {}, "bootstrap": True},
        {"protected": None, "roles": {}, "bootstrap": False},
        {"protected": None, "actor": U2},
        {"protected": None, "actor": U3, "bootstrap": True},
        {"protected": None, "actor": U1, "bootstrap": True},
        {"protected": None, "actor": U2, "bootstrap": True},
        {"protected": None, "status": "missing", "bootstrap": True},
        {"protected": None, "status": "missing", "bootstrap": False},
        {"actor": None}, {"actor": ""},
        {"roles": {U1: "bad"}, "protected": [U2]},
        {"protected": [U2], "actor": U2}]):
    add(f"resolve-{i}", "resolve_actor_role", dict(BASE, **over))

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
