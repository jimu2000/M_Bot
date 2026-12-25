#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch77_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch77-core"
random.seed(77)
U = "ocid1.user.oc1..aaaaaaa1"
U2 = "ocid1.user.oc1..bbbbbbb2"
G = [{"id": "g1", "name": "Administrators"},
     {"id": "g2", "name": " Readers "}, {"id": "g3", "name": ""}]


def gen(op):
    r = random.choice
    return {
        "id": r(["u1", "g1", "p1", None]),
        "profile": r(["DEFAULT", "ACCOUNT2", None]),
        "data_profile": r(["ACCOUNT2", None]),
        "caller": r([U, U2, None]),
        "tenancy": r(["t1", None]),
        "region": r(["ap-singapore-1", None]),
        "hidden": r([True, False, None]),
        "protected": r([True, False, None]),
        "protected_denied": r([None, "自定义保护", True]),
        "protected_recheck": r([True, False, None]),
        "denied": r([None, "拒绝", True]),
        "data_denied": r([None, "数据拒绝"]),
        "data_error": r([None, "数据拒绝"]),
        "capability": r([{"is_admin": True, "can_manage": True},
                         {"is_admin": False, "can_manage": False},
                         {"is_admin": True, "can_manage": False}, {}, None]),
        "capability_denied": r([True, False, None]),
        "current": r([True, False, None]),
        "fingerprint": r(["aa:bb", None]),
        "device": r(["d1", None]),
        "group": r(["g1", "g2", "g3", "gx", None]),
        "group_id": r(["g1", None]),
        "query_group_name": r(["伪造", None]),
        "groups": r([G, [], None]),
        "policies": r([[{"id": "p1"}], [], None]),
        "keys": r([[{"fingerprint": "aa:bb", "state": "ACTIVE"}], [], None,
                   "bad"]),
        "key": r([{"fingerprint": "aa:bb", "state": "ACTIVE"}, {}, None]),
        "key_data": r([[{"fingerprint": "aa:bb"}, True],
                       {"fingerprint": "aa:bb", "private_present": True},
                       [], {}, None]),
        "private_present": r([True, False, None]),
        "password_present": r([True, False, None]),
        "users": r([[{"id": "u1", "name": "api_user"}],
                    [{"id": "u2", "name": "other"}], [], None]),
        "user": r([{"name": "alice"}, {}, None]),
        "config": r([{"profile": "api_user", "user": "u1"}, {}, None]),
        "result": r([{"policy": {"id": "p1"}}, {}, None]),
        "data": r([{"is_admin": True, "groups": ["Administrators"],
                    "role": "super_admin"},
                   {"is_admin": False, "groups": ["Readers"]}, {}, None]),
        "super": r([True, False, None]),
        "roles": r([{U: "super_admin", U2: "readonly"}, {U: "custom"},
                    {}, None]),
        "old_roles": r([{U: "iam_admin"}, {}, None]),
        "old": r(["readonly", None]),
        "valid": r([True, False, None]),
        "corrupt": r([True, False, None]),
        "ocid": r([U, "bad", None]),
        "role": r(["readonly", "admin", None]),
        "statements": r([["a"], [], None]),
        "short": r([None, "boom"]),
        "status": r([500, 502, 503, None]),
        "error_stage": r([None, "value", "other", "oci", "corrupt", "os",
                          "list_value", "list_other"]),
        "error_text": r([None, "", "boom", "NotAuthorizedOrNotFound",
                         "PATCH request failed"]),
        "body": {
            "public_key": r([" ssh-rsa AAAA ", "", None]),
            "public": r(["ssh-ed25519 AAAA", None]),
            "description": r(["d", "", None]),
            "email": r(["a@example.com", None]),
            "group_id": r(["g1", "g2", "gx", " ", None]),
            "group_name": r(["伪造", None]),
            "statements": r([["Allow a"], [], [""], ["a", 1], "a", None]),
            "ocid": r([U, U2, "bad", "", None]),
            "role": r(["super_admin", "readonly", "bot_api", "admin", "",
                       None]),
            "profile": r(["DEFAULT", "", None]),
        },
    }


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, p.returncode, p.stdout.strip()[:400],
                  "expected", json.dumps(expected, ensure_ascii=False)[:400],
                  "input", payload[:400])
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
