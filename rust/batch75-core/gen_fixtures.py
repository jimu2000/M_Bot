#!/usr/bin/env python3
import json, pathlib
from batch75_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

S = [{"email": "a@example.com", "state": "ACTIVE"}]
for inp in [{"profile": "DEFAULT", "senders": S},
            {"default": "ACCOUNT2", "senders": []},
            {"senders": None},
            {"error_stage": "resolve_value", "error_text": "未知账号"},
            {"error_stage": "list_oci", "error_text": "boom"},
            {"error_stage": "value", "error_text": "x"}, {}]:
    add("list_senders_route", inp)
for inp in [{"body": {"email": "a@example.com"}, "profile": "DEFAULT",
             "region": "ap-singapore-1", "sender": S[0]},
            {"body": {"email": "b@example.com"}},
            {"error_stage": "create_value", "error_text": "已存在"},
            {"error_stage": "oci", "error_text": "boom"}, {}]:
    add("create_sender_route", inp)
U = [{"name": "api_user"}, {"name": "other"}]
for inp in [{"profile": "DEFAULT", "users": U, "hidden": 2,
             "role": "super_admin"},
            {"profile": "DEFAULT", "users": U, "hidden": 2, "role": "admin"},
            {"default": "ACCOUNT2", "visible": U[:1], "users": U,
             "hidden": [{"name": "root"}], "role": "super_admin",
             "caller": "ACCOUNT2"},
            {"users": [], "hidden": "x", "role": "super_admin"},
            {"error_stage": "list_value", "error_text": "x"}, {}]:
    add("list_email_users_route", inp)
for inp in [{"body": {"user": "api_user"}, "profile": "DEFAULT",
             "credential": {"id": "cred1", "smtp_password": "FAKE"},
             "credential_present": True},
            {"body": {"user": "api_user", "description": "mine"},
             "default": "ACCOUNT2"},
            {"body": {"user": "root"}, "protected": True},
            {"body": {"user": "api_user"}, "error_stage": "authorize",
             "error_text": "无权限"},
            {"body": {"user": "api_user"}, "authorize_error": "拒绝"},
            {"body": {"user": "api_user"}, "error_stage": "create_oci",
             "error_text": "boom"},
            {"body": {"user": "api_user"}, "error_stage": "value",
             "error_text": "x"}, {}]:
    add("create_smtp_route", inp)
D = [{"id": "dom1", "name": "example.com", "state": "ACTIVE"}]
for inp in [{"profile": "DEFAULT", "domains": D},
            {"default": "ACCOUNT2", "domains": []},
            {"error_stage": "oci", "error_text": "boom"}, {}]:
    add("list_email_domains_route", inp)
for inp in [{"body": {"name": " example.com ", "description": "main"},
             "domain": D[0]},
            {"body": {"name": "example.org"}},
            {"body": {"name": "example.org", "description": ""}},
            {"error_stage": "create_value", "error_text": "已存在"}, {}]:
    add("create_email_domain_route", inp)
for inp in [{"id": "dom1", "domain": D[0]},
            {"id": "dom1", "error_stage": "get_value", "error_text": "不存在"},
            {"id": "dom1", "error_stage": "oci", "error_text": "boom"}, {}]:
    add("get_email_domain_route", inp)
for inp in [{"id": "dom1"},
            {"id": "dom1", "error_stage": "delete_value", "error_text": "x"},
            {"id": "dom1", "error_stage": "oci", "error_text": "boom"}, {}]:
    add("delete_email_domain_route", inp)
for inp in [{"id": "dom1", "status": {"state": "ACTIVE", "selector": "s1"}},
            {"id": "dom1", "status": {}},
            {"id": "dom1", "status": "ACTIVE"},
            {"id": "dom1", "error_stage": "value", "error_text": "x"}, {}]:
    add("get_dkim_route", inp)
for inp in [{"id": "dom1", "result": {"repaired": True}},
            {"id": "dom1", "result": {}},
            {"id": "dom1", "error_stage": "repair_oci", "error_text": "boom"},
            {}]:
    add("repair_dkim_route", inp)
REC = [{"type": "TXT", "name": "s1._domainkey.example.com",
        "content": "v=DKIM1; k=rsa; p=FAKE", "required": True},
       {"type": "TXT", "name": "example.com",
        "content": "v=spf1 include:example.net ~all", "required": True},
       {"type": "MX", "name": "example.com", "content": "mx.example.com",
        "required": False}]
for inp in [{"id": "dom1", "domain": D[0], "dkim": {"state": "ACTIVE"},
             "created": True, "records": REC},
            {"id": "dom1", "domain": "example.com", "records": []},
            {"id": "dom1", "error_stage": "ensure_value",
             "error_text": "还在创建中"},
            {"id": "dom1", "error_stage": "oci", "error_text": "boom"}, {}]:
    add("email_dns_records_route", inp)
TB = {"sender": "a@example.com", "recipient": "b@example.org",
      "username": "user1", "password_present": True,
      "subject": "hi", "body": "hello"}
for inp in [{"body": TB, "profile": "DEFAULT", "region": "ap-singapore-1",
             "host": "smtp.example.com", "result": {"sent": True}},
            {"body": {**TB, "subject": "", "body": ""}, "result": {}},
            {"body": TB, "error_stage": "value", "error_text": "发件人未验证"},
            {"body": TB, "error_stage": "smtp", "error_text": "auth"},
            {"body": TB, "error_stage": "os", "error_text": "conn"},
            {"body": TB, "error_stage": "oci", "error_text": "boom"}, {}]:
    add("email_test_send_route", inp)
for inp in [{}, {"error": True}, {"error": "no token"}, {"error": None}]:
    add("cf_configured", inp)
Z = [{"id": "z1", "name": "example.com"},
     {"id": "z2", "name": "sub.example.com"},
     {"id": "z3", "name": "other.org"}, {"id": "z4", "name": ""},
     {"id": "z5"}]
for inp in [{"domain": "example.com", "zones": Z},
            {"domain": "mail.sub.example.com", "zones": Z},
            {"domain": " MAIL.Example.COM ", "zones": Z},
            {"domain": "badexample.com", "zones": Z},
            {"domain": "example.org", "zones": Z},
            {"domain": "", "zones": Z},
            {"domain": "example.com", "zones": []},
            {"domain": "a.example.com",
             "zones": [{"id": "z1", "name": "EXAMPLE.com"}]}, {}]:
    add("find_cf_zone", inp)
for inp in [{"domain": "example.com", "records": REC, "zone_id": "z1",
             "results": {"0": {"ok": True, "created": {"id": "r1"}},
                         "1": {"ok": False}}},
            {"domain": "example.com", "records": REC, "zone_id": "z1"},
            {"domain": "example.com", "records": REC, "zone_id": "z1",
             "results": {"s1._domainkey.example.com": False}},
            {"domain": "example.com", "records": [], "zone_id": "z1"},
            {"domain": "example.com", "records": REC, "zone_id": None},
            {"domain": "example.com", "records": [REC[2]], "zone_id": "z1"},
            {}]:
    add("apply_cf_dns", inp)
TASK = {"id": "t1", "domain": "example.com", "domain_id": "dom1",
        "profile": "DEFAULT", "region": "ap-singapore-1",
        "step": "dkim_records", "detail": "", "dkim": None, "records": [],
        "cf_configured": True, "dns_applied": None, "verified": None,
        "test": None, "smtp_password": "FAKE"}
for inp in [{"task": TASK}, {"task": {"id": "t2"}}, {"task": None}, {}]:
    add("public_setup_task", inp)
for inp in [{"body": {"domain": "example.com"}, "profile": "DEFAULT",
             "region": "ap-singapore-1", "created": D[0], "task_id": "t1",
             "cf_configured": True},
            {"body": {"domain": " mail.example.org "}, "default": "ACCOUNT2",
             "created": "dom2"},
            {"body": {"domain": "not a domain"}},
            {"body": {"domain": "example"}, "valid": True},
            {"body": {"domain": "example.com"}, "valid": False},
            {"body": {"domain": "example.com"},
             "error_stage": "create_value", "error_text": "已存在"},
            {"body": {"domain": "example.com"}, "error_stage": "oci",
             "error_text": "boom"}, {}]:
    add("setup_start_route", inp)
for inp in [{"task": TASK}, {"task": None}, {}]:
    add("setup_get_route", inp)

def cont(step, body=None, task=None, **kw):
    t = {**TASK, "step": step, **(task or {})}
    inp = {"id": "t1", "body": body or {}, "task": t}
    inp.update(kw)
    return inp
for inp in [cont("dkim_records", dkim={"state": "ACTIVE"}, created=True,
                 records=REC, cf_configured=True),
            cont("dkim_records", records=[], cf_configured=False),
            cont("dkim_records", error_stage="ensure_value",
                 error_text="DKIM 还在创建中，请稍后"),
            cont("dkim_records", error_stage="value", error_text="其他错误"),
            cont("dkim_records", error_stage="oci", error_text="boom"),
            cont("dns", {"mode": "auto"}, task={"records": REC},
                 cf_configured=True,
                 applied={"applied": [REC[0]], "failed": []}),
            cont("dns", {"mode": " AUTO "}, task={"records": REC,
                                                  "cf_configured": False}),
            cont("dns", {"mode": "auto"}, task={"records": REC},
                 cf_configured=False),
            cont("dns", {"mode": "manual"}, task={"records": REC}),
            cont("dns", {}, task={"records": REC}),
            cont("dns", {"mode": "auto"}, error_stage="apply_value",
                 error_text="CF 失败"),
            cont("verify", status={"domain_state": "ACTIVE",
                                   "dkim_state": "ACTIVE"}),
            cont("verify", status={"domain": "active", "dkim": "pending"}),
            cont("verify", status={}),
            cont("verify", status={"state": "ACTIVE",
                                   "dkim_status": "ACTIVE"}),
            cont("test_send", TB, host="smtp.example.com",
                 result={"sent": True}),
            cont("test_send", {**TB, "subject": "", "body": ""}, result={}),
            cont("test_send", TB, error_stage="smtp", error_text="auth"),
            cont("test_send", TB, error_stage="value", error_text="x"),
            cont("done"),
            cont("bogus"),
            {"id": "zz", "body": {}, "task": None},
            {}]:
    add("setup_continue_route", inp)
for inp in [cont("verify", status={"domain_state": " ACTIVE ",
                                   "dkim_state": "active"}),
            cont("dns", {"mode": "manual"}, task={"records": None}),
            {"body": {"domain": "-bad.example.com"}},
            {"domain": "x.sub.example.com",
             "zones": [{"id": "z2", "name": "sub.example.com"},
                       {"id": "z1", "name": "example.com"}]},
            {"body": {"user": "api_user"}, "protected": True,
             "error_stage": "authorize", "error_text": "x"}]:
    add("setup_continue_route" if "task" in inp else
        "setup_start_route" if "body" in inp and "user" not in inp["body"]
        else "find_cf_zone" if "zones" in inp else "create_smtp_route", inp)
add("email_body_defaults", {})
add("email_body_defaults", {"x": 1})
add("email_constants", {})
add("email_constants", {"x": 1})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
