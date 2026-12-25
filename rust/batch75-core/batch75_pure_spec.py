"""Batch75 pure spec: web/routes/email (VERSION 3.42). Synthetic only.

Side effects (OCI/CF/SMTP) are inputs/markers. Password presence-only.
"""
VERSION = "3.42"
PROTECTED = "受保护的高级管理员账号不能在 M_Bot 里增删凭据；请在 OCI 控制台操作。"
SMTP_FAIL = "测试邮件发送失败，请检查发件人是否已验证、SMTP 凭据是否正确"
SETUP_404 = "向导任务不存在（可能已重启面板）"
STEPS = ["dkim_records", "dns", "verify", "test_send", "done"]


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _ok(body, status=200):
    return {"status": status, "body": {"ok": True, **body}}


def _s(v):
    return v if isinstance(v, str) else ""


def _strip(v):
    return v.strip() if isinstance(v, str) else ""


def _arr(v):
    return v if isinstance(v, list) else []


def _obj(v):
    return v if isinstance(v, dict) else {}


def _profile(inp):
    return inp.get("profile") or inp.get("default") or None


def _stage_err(inp, stages):
    stage = inp.get("error_stage")
    if stage in stages:
        text = inp.get("error_text") or ""
        if stage == "oci" or stage.endswith("_oci"):
            return _err(502, "<oci_error:%s>" % text)
        if stage in ("smtp", "os"):
            return _err(502, SMTP_FAIL)
        return _err(400, text)
    return None


def _merge_ok(value, status=200, extra=None):
    body = {}
    if isinstance(value, dict):
        body.update(value)
    elif value is not None:
        body["result"] = value
    if extra:
        body.update(extra)
    return _ok(body, status)


def list_senders_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "list_value",
                         "list_oci", "value", "oci"))
    if e:
        return e
    return _ok({"profile": _profile(inp), "senders": _arr(inp.get("senders")),
                "call": ["resolve", "list_senders"]})


def create_sender_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "create_value",
                         "create_oci", "value", "oci"))
    if e:
        return e
    body = _obj(inp.get("body"))
    return _ok({"sender": _obj(inp.get("sender")),
                "call": ["resolve",
                         {"create_sender": {"email": body.get("email"),
                                            "region": inp.get("region")}}]}, 201)


def list_email_users_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "list_value",
                         "list_oci", "value", "oci"))
    if e:
        return e
    users = inp.get("visible") if isinstance(inp.get("visible"), list) \
        else _arr(inp.get("users"))
    hidden = inp.get("hidden")
    if isinstance(hidden, list):
        hidden_n = len(hidden)
    elif isinstance(hidden, (int, float)) and not isinstance(hidden, bool):
        hidden_n = int(hidden)
    else:
        hidden_n = 0
    if inp.get("role") != "super_admin":
        hidden_n = 0
    caller = inp.get("caller") or _profile(inp)
    return _ok({"profile": _profile(inp), "users": users,
                "hidden_protected_count": hidden_n,
                "call": ["resolve", "list_users",
                         {"filter": {"caller": caller}}]})


def create_smtp_route(inp):
    if inp.get("protected"):
        return _err(400, PROTECTED)
    body = _obj(inp.get("body"))
    caller = inp.get("caller") or _profile(inp)
    auth = {"authorize": {"caller": caller,
                          "action": "action_create_smtp_credential",
                          "user": body.get("user"),
                          "profile": _profile(inp)}}
    if inp.get("error_stage") == "authorize" or inp.get("authorize_error"):
        return _err(400, inp.get("error_text")
                    or inp.get("authorize_error") or "")
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "create_value",
                         "create_oci", "value", "oci"))
    if e:
        return e
    cred = {k: v for k, v in _obj(inp.get("credential")).items()
            if k not in ("smtp_password", "password")}
    present = bool(inp.get("credential_present") or inp.get("credential"))
    return _ok({"credential": cred, "credential_present": present,
                "call": [auth, "resolve",
                         {"create_smtp_credential": {
                             "user": body.get("user"),
                             "description": body.get("description") or "mbot"}}]},
               201)


def list_email_domains_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "list_value",
                         "list_oci", "value", "oci"))
    if e:
        return e
    return _ok({"profile": _profile(inp), "domains": _arr(inp.get("domains")),
                "call": ["resolve", "list_domains"]})


def create_email_domain_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "create_value",
                         "create_oci", "value", "oci"))
    if e:
        return e
    body = _obj(inp.get("body"))
    name = _strip(body.get("name"))
    desc = body.get("description") or None
    domain = inp.get("domain") if isinstance(inp.get("domain"), dict) \
        else {"name": name, "description": desc}
    return _ok({"domain": domain,
                "call": ["resolve", {"create_domain": {"name": name,
                                                       "description": desc}}]},
               201)


def get_email_domain_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "get_value",
                         "get_oci", "value", "oci"))
    if e:
        return e
    return _ok({"domain": _obj(inp.get("domain")),
                "call": ["resolve", {"get_domain": inp.get("id")}]})


def delete_email_domain_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "delete_value",
                         "delete_oci", "value", "oci"))
    if e:
        return e
    return _ok({"domain_id": inp.get("id"), "deleted": True,
                "call": ["resolve", {"delete_domain": inp.get("id")}]})


def get_dkim_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "get_value",
                         "get_oci", "value", "oci"))
    if e:
        return e
    return _merge_ok(inp.get("status"),
                     extra={"call": ["resolve", {"get_dkim": inp.get("id")}]})


def repair_dkim_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "repair_value",
                         "repair_oci", "value", "oci"))
    if e:
        return e
    return _merge_ok(inp.get("result"),
                     extra={"call": ["resolve",
                                     {"repair_dkim": inp.get("id")}]})


def email_dns_records_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "get_value",
                         "get_oci", "ensure_value", "ensure_oci",
                         "records_value", "records_oci", "value", "oci"))
    if e:
        return e
    domain = inp.get("domain")
    name = domain.get("name") if isinstance(domain, dict) else domain
    return _ok({"domain": domain, "dkim": inp.get("dkim"),
                "created": bool(inp.get("created")),
                "records": _arr(inp.get("records")),
                "call": ["resolve", {"get_domain": inp.get("id")},
                         {"ensure_dkim": inp.get("id")},
                         {"dns_records": name}]})


def _send_call(inp, body):
    return ["effective_region", {"smtp_host": inp.get("host")},
            {"send": {"username": body.get("username"),
                      "password_present": bool(body.get("password_present")),
                      "sender": body.get("sender"),
                      "recipient": body.get("recipient"),
                      "subject": body.get("subject") or None,
                      "body": body.get("body") or None}}]


def email_test_send_route(inp):
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "effective_value",
                         "effective_oci", "host_value", "host_oci",
                         "send_value", "value", "oci", "smtp", "os"))
    if e:
        return e
    body = _obj(inp.get("body"))
    return _merge_ok(inp.get("result"), extra={"call": _send_call(inp, body)})


def cf_configured(inp):
    return {"configured": not bool(inp.get("error")),
            "call": ["get_cf_client"]}


def find_cf_zone(inp):
    domain = _strip(inp.get("domain")).lower()
    best = None
    best_name = ""
    for zone in _arr(inp.get("zones")):
        if not isinstance(zone, dict):
            continue
        name = _strip(zone.get("name")).lower()
        if not name or not domain:
            continue
        if domain == name or domain.endswith("." + name):
            if len(name) > len(best_name):
                best = zone
                best_name = name
    return {"zone_id": best.get("id") if best else None,
            "matched_name": best_name or None}


def apply_cf_dns(inp):
    domain = inp.get("domain")
    zone_id = inp.get("zone_id")
    if not zone_id:
        return {"ok": False,
                "error": "Cloudflare 里没有管辖 %s 的 Zone" % _s(domain),
                "applied": [], "failed": [], "zone_id": None, "call": []}
    results = _obj(inp.get("results"))
    applied, failed, call = [], [], []
    for i, rec in enumerate(_arr(inp.get("records"))):
        if not isinstance(rec, dict) or not rec.get("required"):
            continue
        call.append({"create_dns_record": {
            "zone_id": zone_id, "type": rec.get("type"),
            "name": rec.get("name"), "content": rec.get("content"),
            "proxied": False, "ttl": 1}})
        res = results.get(str(i))
        if res is None and rec.get("name") is not None:
            res = results.get(rec.get("name"))
        if isinstance(res, dict):
            ok = res.get("ok", True)
            created = res.get("created")
        elif isinstance(res, bool):
            ok, created = res, None
        else:
            ok, created = True, None
        if ok:
            applied.append({"record": rec, "created": created})
        else:
            failed.append({"record": rec,
                           "error": "创建失败（可能已存在同名记录）"})
    return {"ok": True, "applied": applied, "failed": failed,
            "zone_id": zone_id, "call": call}


def _public(task):
    return {k: v for k, v in _obj(task).items() if k != "smtp_password"}


def public_setup_task(inp):
    return {"task": _public(inp.get("task"))}


def _valid_domain(domain):
    if not domain or len(domain) > 253 or " " in domain or "." not in domain:
        return False
    for label in domain.split("."):
        if not label or label.startswith("-") or label.endswith("-"):
            return False
        if not all(c.isalnum() and c.isascii() or c == "-" for c in label):
            return False
    return True


def setup_start_route(inp):
    body = _obj(inp.get("body"))
    domain = _strip(body.get("domain"))
    valid = inp.get("valid")
    if valid is None:
        valid = _valid_domain(domain)
    if not valid:
        return _err(400, "域名格式不正确：'%s'" % domain)
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "create_value",
                         "create_oci", "value", "oci"))
    if e:
        return e
    created = inp.get("created")
    domain_id = created.get("id") if isinstance(created, dict) else created
    if domain_id is None:
        domain_id = body.get("domain_id")
    task = {"id": inp.get("task_id") or "setup-task", "domain": domain,
            "domain_id": domain_id, "profile": _profile(inp),
            "region": inp.get("region"), "step": "dkim_records",
            "detail": inp.get("detail") or "", "dkim": None, "records": [],
            "cf_configured": bool(inp.get("cf_configured")),
            "dns_applied": None, "verified": None, "test": None}
    return _ok({"task": _public(task),
                "call": ["resolve", {"create_domain": {"name": domain}},
                         {"store_task": task["id"]}]}, 201)


def setup_get_route(inp):
    task = inp.get("task")
    if not isinstance(task, dict):
        return _err(404, SETUP_404)
    return _ok({"task": _public(task)})


def setup_continue_route(inp):
    task_in = inp.get("task")
    if not isinstance(task_in, dict):
        return _err(404, SETUP_404)
    task = dict(task_in)
    step = task.get("step")
    if step == "done":
        return _ok({"task": _public(task), "message": "向导已完成"})
    body = _obj(inp.get("body"))
    resolve = {"resolve": {"profile": task.get("profile"),
                           "region": task.get("region")}}
    stage = inp.get("error_stage")
    text = inp.get("error_text") or ""
    if step == "dkim_records" and stage in ("ensure_value", "value") \
            and "还在创建中" in text:
        return _ok({"task": _public(task), "message": text,
                    "call": [resolve, {"ensure_dkim": task.get("domain_id")}]})
    e = _stage_err(inp, ("resolve_value", "resolve_oci", "ensure_value",
                         "ensure_oci", "records_value", "records_oci",
                         "apply_value", "apply_oci", "status_value",
                         "status_oci", "effective_value", "effective_oci",
                         "host_value", "host_oci", "send_value",
                         "value", "oci", "smtp", "os"))
    if e:
        return e
    if step == "dkim_records":
        records = _arr(inp.get("records"))
        task["dkim"] = inp.get("dkim")
        task["dkim_created"] = bool(inp.get("created"))
        task["records"] = records
        task["cf_configured"] = bool(inp.get("cf_configured"))
        task["step"] = "dns"
        return _ok({"task": _public(task), "records": records,
                    "cf_configured": task["cf_configured"],
                    "call": [resolve, {"ensure_dkim": task.get("domain_id")},
                             {"dns_records": task.get("domain")}]})
    if step == "dns":
        records = task.get("records") if isinstance(task.get("records"), list) \
            else _arr(inp.get("records"))
        mode = (_strip(body.get("mode")) or "manual").lower()
        if mode == "auto":
            cf = inp.get("cf_configured")
            if cf is None:
                cf = task.get("cf_configured")
            if not cf:
                return _ok({"task": _public(task), "records": records,
                            "cf_configured": False,
                            "message": "Cloudflare 未配置，请按记录清单手工配置 DNS",
                            "call": [resolve]})
            applied = inp.get("applied")
            task["dns_applied"] = applied
            task["step"] = "verify"
            return _ok({"task": _public(task), "applied": applied,
                        "call": [resolve,
                                 {"apply_dns": {"domain": task.get("domain"),
                                                "records": records}}]})
        task["step"] = "verify"
        return _ok({"task": _public(task), "records": records,
                    "message": "请按记录清单手工配置 DNS，配好后继续验证",
                    "call": [resolve]})
    if step == "verify":
        status = _obj(inp.get("status"))
        d_state = _strip(status.get("domain_state") or status.get("domain")
                         or status.get("state")).upper()
        k_state = _strip(status.get("dkim_state") or status.get("dkim")
                         or status.get("dkim_status")).upper()
        verified = d_state == "ACTIVE" and k_state == "ACTIVE"
        st = {"domain": d_state, "dkim": k_state, "verified": verified}
        task["verified"] = verified
        task["status"] = st
        if verified:
            task["step"] = "test_send"
        return _ok({"task": _public(task), "verified": verified, "status": st,
                    "call": [resolve,
                             {"domain_status": task.get("domain_id")},
                             {"dkim_status": task.get("domain_id")}]})
    if step == "test_send":
        result = inp.get("result")
        task["test"] = result
        task["step"] = "done"
        return _ok({"task": _public(task), "result": result,
                    "call": [resolve] + _send_call(inp, body)})
    return _err(400, "未知的向导步骤：%s" % _s(step))


def email_body_defaults(inp):
    return {
        "sender": {"email": {"required": True}},
        "smtp": {"user": {"required": True}, "description": "mbot"},
        "domain": {"name": {"required": True}, "description": ""},
        "test": {"sender": {"required": True},
                 "recipient": {"required": True},
                 "username": {"required": True},
                 "password_present": {"required": True},
                 "subject": "", "body": ""},
        "setup_start": {"domain": {"required": True}},
        "setup_continue": {"mode": "manual", "sender": "",
                           "recipient": "", "username": "",
                           "password_present": False, "subject": "",
                           "body": ""}}


def email_constants(inp):
    return {"version": VERSION, "steps": STEPS,
            "routes": [
                {"method": "GET", "path": "/api/email/senders"},
                {"method": "POST", "path": "/api/email/senders"},
                {"method": "GET", "path": "/api/email/users"},
                {"method": "POST", "path": "/api/email/smtp-credentials"},
                {"method": "GET", "path": "/api/email/domains"},
                {"method": "POST", "path": "/api/email/domains"},
                {"method": "GET", "path": "/api/email/domains/{id}"},
                {"method": "DELETE", "path": "/api/email/domains/{id}"},
                {"method": "GET", "path": "/api/email/domains/{id}/dkim"},
                {"method": "POST",
                 "path": "/api/email/domains/{id}/dkim/repair"},
                {"method": "GET",
                 "path": "/api/email/domains/{id}/dns-records"},
                {"method": "POST", "path": "/api/email/test-send"},
                {"method": "POST", "path": "/api/email/setup"},
                {"method": "GET", "path": "/api/email/setup/{id}"},
                {"method": "POST",
                 "path": "/api/email/setup/{id}/continue"}]}


OPS = {
    "list_senders_route": list_senders_route,
    "create_sender_route": create_sender_route,
    "list_email_users_route": list_email_users_route,
    "create_smtp_route": create_smtp_route,
    "list_email_domains_route": list_email_domains_route,
    "create_email_domain_route": create_email_domain_route,
    "get_email_domain_route": get_email_domain_route,
    "delete_email_domain_route": delete_email_domain_route,
    "get_dkim_route": get_dkim_route,
    "repair_dkim_route": repair_dkim_route,
    "email_dns_records_route": email_dns_records_route,
    "email_test_send_route": email_test_send_route,
    "cf_configured": cf_configured,
    "find_cf_zone": find_cf_zone,
    "apply_cf_dns": apply_cf_dns,
    "public_setup_task": public_setup_task,
    "setup_start_route": setup_start_route,
    "setup_get_route": setup_get_route,
    "setup_continue_route": setup_continue_route,
    "email_body_defaults": email_body_defaults,
    "email_constants": email_constants,
}
