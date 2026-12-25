#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch39_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch39-core"
random.seed(39)
OPS = ["extract_data", "extract_list", "create_user_args", "group_id",
       "build_config", "normalize_statement", "billing_statements",
       "user_manager_statements", "check_forbidden",
       "filter_old_statements", "iam_constants", "last_admin_decision"]
STRS = ["", " ", "api_user", "Administrators", "administrators",
        "MBOT_Billing_Readers", "ocid1.user.fake", "a@example.com",
        "Allow group X to read usage-report in tenancy",
        "Allow group X to manage groups in tenancy",
        "allow  group  Y  to  inspect  invoices",
        "Allow group X to manage usage-budgets in tenancy",
        "Allow group X to manage users in tenancy",
        "custom statement", "x" * 405, "u1", "u2"]
VALS = STRS + [None, 0, 1, 42, True, False, 2.5, [], ["a"], {}]


def gen(op):
    if op in ("extract_data", "extract_list"):
        return {"result": random.choice(
            [{"data": [1]}, {"data": None}, {"x": 1}, [1, 2],
             "s", None, 42, {"data": {"id": "ocid1.fake"}}])}
    if op == "create_user_args":
        return {"compartment": random.choice(VALS),
                "name": random.choice(STRS),
                "email": random.choice(VALS),
                "description": random.choice(VALS)}
    if op == "group_id":
        groups = [{"name": random.choice(STRS),
                   "id": random.choice(VALS)}
                  for _ in range(random.randint(0, 3))]
        return {"groups": random.choice([groups, None, "x"]),
                "name": random.choice(STRS)}
    if op == "build_config":
        return {k: random.choice(VALS) for k in
                ("profile", "user", "fingerprint", "tenancy", "region")}
    if op == "normalize_statement":
        return {"text": random.choice(VALS)}
    if op in ("billing_statements", "user_manager_statements"):
        return {"group": random.choice(VALS)}
    if op == "check_forbidden":
        return {"statements": [random.choice(VALS)
                               for _ in range(random.randint(0, 3))],
                "context": random.choice(STRS),
                "extra": random.choice(
                    [None, [], ["manage users"], ["x", 42]])}
    if op == "filter_old_statements":
        return {"old": [random.choice(VALS)
                        for _ in range(random.randint(0, 4))],
                "expected": random.choice(
                    [None, [], ["custom statement"],
                     ["allow group x to manage users in tenancy"]])}
    if op == "iam_constants":
        return {}
    groups = [{"name": "Administrators", "id": "ocid1.group.fake"}]
    members = [{"user-id": random.choice(["u1", "u2", "", None])}
               for _ in range(random.randint(0, 3))]
    return {"groups": random.choice([groups, [], None]),
            "members": random.choice([members, None, "x", [42]]),
            "user": random.choice(["u1", "u2", "", None, 42])}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.returncode, p.stdout.strip(),
                  "expected", expected)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
