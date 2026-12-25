#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch76_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch76-core"
random.seed(76)
U = "ocid1.user.oc1..aaaaaaa1"
U2 = "ocid1.user.oc1..bbbbbbb2"


def gen(op):
    r = random.choice
    return {
        "code": r(["NotAuthorizedOrNotFound", "Other", None]),
        "msg": r(["boom", "description size must be between 1 and 400 x",
                  None, ""]),
        "admin_text": r([None, "自定义管理员文案", ""]),
        "text": r(["  boom  ", '{"code":"X","message":"m"}',
                   '{"code":"NotAuthorizedOrNotFound","message":"no"}',
                   "{bad", "y" * 250, "", None]),
        "authz_failure": r([True, False, None]),
        "parsed": r([{"code": "C", "message": "m"}, {"code": "C"},
                     None, "x"]),
        "sanitized": r([None, "clean"]),
        "default": r(["DEFAULT", None]),
        "bound": r(["ACCOUNT2", "", None]),
        "requested": r([" ACCOUNT2 ", "", None]),
        "resolved": r(["ACCOUNT3", None]),
        "error": r([None, "拒绝", True]),
        "profile": r(["DEFAULT", "ACCOUNT2", None]),
        "tenancy": r(["t1", None]),
        "compartment": r(["c1", None]),
        "user": r([U, U2, "", None, {"name": "alice"}]),
        "current": r([U, U2, None, True, False]),
        "current_user": r([U, U2, None]),
        "fingerprint": r([" AA:BB ", "aa", "", None]),
        "current_fp": r(["aa:bb", "bb", "", None]),
        "bound_user": r([U, None]),
        "role": r(["super_admin", "admin", None]),
        "protected": r([True, False, None]),
        "caller": r([U, U2, " ", None]),
        "protected_list": r([[U], [U, U2], [], None]),
        "action": r(["delete_user", "create_user", None]),
        "target": r([U, None]),
        "kwargs": r([{"x": 1}, {}, None]),
        "data_denied": r([None, "数据拒绝"]),
        "capability": r([{"is_admin": True, "can_manage": True},
                         {"is_admin": False, "can_manage": False},
                         {}, None]),
        "capability_denied": r([True, False, None]),
        "denied": r([None, "拒绝", True]),
        "data_error": r([None, "数据拒绝"]),
        "data_profile": r(["ACCOUNT2", None]),
        "users": r([[{"name": "api_user"}], [], None]),
        "visible": r([[{"name": "api_user"}], None]),
        "hidden": r([0, 2, [{"name": "root"}], None, "x", True]),
        "super": r([True, False, None]),
        "result": r([{"user": {"name": "alice"}, "admin": True,
                      "group_id": "g1", "id": "u1", "groups": ["g"],
                      "policies": ["p"], "billing": False,
                      "manage": True, "role_warning": "warn"},
                     {"group_error": "加组失败"}, {}, None]),
        "ocids": r([[U2, U], [], None, ["x"]]),
        "valid": r([True, False, None]),
        "updated": r([[U], [U, U2], [], None]),
        "ocid": r([U, U2, " " + U + " ", "bad", "", None]),
        "key": r([{"fingerprint": "aa:bb", "state": "ACTIVE",
                   "private_present": True}, {}, None]),
        "config": r([{"profile": "api_user", "user": "u1"}, None]),
        "region": r(["ap-singapore-1", None]),
        "id": r(["u1", None]),
        "protected_denied": r([None, "自定义保护", True]),
        "verify_error": r([None, "校验失败", True]),
        "protected_checks": r([[True, False], [False, True],
                               [False, False], [], None]),
        "last_admin": r([True, False, None]),
        "last_error": r([None, "查管理员失败"]),
        "short": r([None, "boom"]),
        "status": r([500, 502, None]),
        "error_stage": r([None, "value", "other", "oci", "runtime",
                          "authorize"]),
        "error_text": r([None, "", "boom"]),
        "body": {
            "name": r([" alice ", "bob", "", None]),
            "email": r(["a@example.com", " bot@example.com ", "", None]),
            "description": r(["d", "", None]),
            "profile": r(["DEFAULT", "", None]),
            "confirm": r([True, False, None]),
            "billing": r([True, False, None]),
            "manage": r([True, False, None]),
            "ocid": r([U, "bad", "", None]),
            "seed_current": r([True, False, None]),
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
