#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch75_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch75-core"
random.seed(75)
REC = [{"type": "TXT", "name": "s1._domainkey.example.com",
        "content": "v=DKIM1; p=FAKE", "required": True},
       {"type": "TXT", "name": "example.com", "content": "v=spf1 ~all",
        "required": True},
       {"type": "MX", "name": "example.com", "content": "mx.example.com",
        "required": False}]
TASK = {"id": "t1", "domain": "example.com", "domain_id": "dom1",
        "profile": "DEFAULT", "region": "ap-singapore-1", "records": REC,
        "cf_configured": True, "smtp_password": "FAKE"}


def gen(op):
    r = random.choice
    task = dict(TASK)
    task["step"] = r(["dkim_records", "dns", "verify", "test_send", "done",
                      "bogus", None])
    task["records"] = r([REC, [], None])
    task["cf_configured"] = r([True, False, None])
    return {
        "profile": r(["DEFAULT", "ACCOUNT2", None, ""]),
        "default": r(["DEFAULT", None]),
        "region": r(["ap-singapore-1", None]),
        "senders": r([[{"email": "a@example.com"}], [], None]),
        "sender": r([{"email": "a@example.com"}, {}, None]),
        "users": r([[{"name": "api_user"}], [], None]),
        "visible": r([[{"name": "api_user"}], None]),
        "hidden": r([0, 2, [{"name": "root"}], None, "x"]),
        "role": r(["super_admin", "admin", None]),
        "caller": r(["DEFAULT", None]),
        "protected": r([True, False, None]),
        "credential": r([{"id": "c1", "smtp_password": "FAKE"}, {}, None]),
        "credential_present": r([True, False, None]),
        "authorize_error": r([None, "拒绝"]),
        "domains": r([[{"id": "dom1", "name": "example.com"}], [], None]),
        "domain": r(["example.com", "mail.sub.example.com",
                     " MAIL.Example.COM ", "badexample.com", "", None,
                     {"id": "dom1", "name": "example.com"}]),
        "id": r(["dom1", "t1", None]),
        "status": r([{"state": "ACTIVE"}, {},
                     {"domain_state": "ACTIVE", "dkim_state": "ACTIVE"},
                     {"domain": "active", "dkim": "pending"}, "ACTIVE",
                     None]),
        "result": r([{"sent": True}, {"repaired": True}, {}, None]),
        "dkim": r([{"state": "ACTIVE"}, None]),
        "created": r([True, False, {"id": "dom1"}, "dom2", None]),
        "records": r([REC, [], None]),
        "host": r(["smtp.example.com", None]),
        "error": r([True, False, None, "no token"]),
        "zones": r([[{"id": "z1", "name": "example.com"},
                     {"id": "z2", "name": "sub.example.com"}],
                    [{"id": "z1", "name": "EXAMPLE.com"}], [], None]),
        "zone_id": r(["z1", None, ""]),
        "results": r([{"0": {"ok": True, "created": {"id": "r1"}},
                       "1": {"ok": False}},
                      {"example.com": False}, {}, None]),
        "task": r([task, None]),
        "task_id": r(["t1", None]),
        "valid": r([True, False, None]),
        "cf_configured": r([True, False, None]),
        "applied": r([{"applied": [], "failed": []}, None]),
        "detail": r(["", "note", None]),
        "error_stage": r([None, "value", "oci", "resolve_value",
                          "create_oci", "list_value", "get_oci",
                          "delete_value", "repair_oci", "ensure_value",
                          "records_oci", "apply_value", "status_oci",
                          "effective_value", "host_oci", "send_value",
                          "smtp", "os", "authorize"]),
        "error_text": r([None, "", "boom", "DKIM 还在创建中，请稍后"]),
        "body": {
            "email": r(["a@example.com", None]),
            "user": r(["api_user", None]),
            "description": r(["mbot", "", None]),
            "name": r([" example.com ", "example.org", None]),
            "domain": r(["example.com", " mail.example.org ",
                         "not a domain", "", None]),
            "sender": r(["a@example.com", None]),
            "recipient": r(["b@example.org", None]),
            "username": r(["user1", None]),
            "password_present": r([True, False, None]),
            "subject": r(["hi", "", None]),
            "body": r(["hello", "", None]),
            "mode": r(["auto", " AUTO ", "manual", "", None]),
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
