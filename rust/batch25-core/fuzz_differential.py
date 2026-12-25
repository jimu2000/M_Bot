#!/usr/bin/env python3
"""Randomized differential: Python spec vs Rust binary."""
import json, pathlib, random, subprocess, sys
from batch25_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch25-core"
random.seed(20261225)
A = "ocid1.user.oc1..fakeadmin1"
CALLERS = [None, "", A, "ocid1.user.oc1..fakeuser22", "abc", "abcde", 12345]
ROLES = ["super_admin", "iam_admin", "readonly", "bot_api", None, ""]
GROUPS = [[], ["Administrators"], ["MBOT_User_Managers"],
          ["MBOT_Billing_Readers", "Operators"],
          ["Administrators", "Administrators"], None, "Administrators"]
BOOLS = [True, False, None, 1, 0, ""]
TEXTS = [None, "", "NotAuthorizedOrNotFound", "not authorized",
         "Authorization Failed", "not authorised", "boom", 0]
INIS = ["[DEFAULT]\nuser = ocid1.user.oc1..d1\n[P]\nuser = ocid1.user.oc1..p1\n",
        "[P]\nUSER: x1\n", "[P]\nregion = x\n", "user = x\n",
        "[P]\nuser =\n", ";c\n[P]\nuser = y2 ; note\n",
        "[P]\nuser = a\nuser = b\n", "[Q]\nuser = q1\n", "", None]
def gen(op):
    if op == "capability_dict":
        return {"caller": random.choice(CALLERS),
                "role": random.choice(ROLES),
                "is_admin": random.choice(BOOLS),
                "can_manage": random.choice(BOOLS),
                "can_list": random.choice(BOOLS),
                "can_billing": random.choice(BOOLS),
                "known": random.choice(BOOLS),
                "source": random.choice(["unknown", "probes", None]),
                "groups": random.choice(GROUPS)}
    if op == "detect_capability":
        return {"actor": random.choice(CALLERS + [" " + A + " "]),
                "role": random.choice(ROLES),
                "protected": random.choice([[], [A], None]),
                "list_corrupt": random.choice(BOOLS),
                "bootstrap": random.choice(BOOLS),
                "has_cli": random.choice(BOOLS),
                "tenancy": random.choice([None, "", "ocid1.tenancy.oc1..fake"]),
                "can_list": random.choice(BOOLS),
                "groups": random.choice(GROUPS)}
    if op in ("require_admin", "require_manage_users"):
        return {"cap": random.choice([None, {}, {"is_admin_profile": True},
                {"can_manage_users": True}, {"is_admin_profile": 0}, "x"])}
    if op == "is_authz_failure":
        return {"text": random.choice(TEXTS)}
    return {"profile": random.choice(["DEFAULT", "P", "Q", "", None]),
            "text": random.choice(INIS)}
OPS = ["capability_dict", "detect_capability", "require_admin",
       "require_manage_users", "is_authz_failure", "config_user"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version":1,"op":op,"input":inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try: resp = json.loads(p.stdout)
        except Exception: resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1; print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
