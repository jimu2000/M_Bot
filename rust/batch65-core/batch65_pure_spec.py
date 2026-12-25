"""Batch65 pure spec: web/routes/mailbox (VERSION 3.42), synthetic only.

Password values never enter fixtures: only password_present markers.
"""
import re

NOT_READY = "收信邮箱核心模块未就绪，请稍后再试。"
NOT_READY_FUNCS = ["get_config", "set_config", "test_connection",
                   "create_address", "list_addresses", "delete_address",
                   "list_mails", "get_mail", "delete_mail", "list_domains",
                   "qr_code", "clean_domain", "clean_address"]
DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
ADDRESS_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}$")
SPLIT_RE = re.compile(r"[\s,;，；]+")


def _s(v):
    return v.strip() if isinstance(v, str) else ""


def _d(v):
    return v if isinstance(v, dict) else {}


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _stage(inp, stages):
    """error_stage in stages -> 400 (404 for *_notfound) with error_text."""
    stage = inp.get("error_stage")
    if stage in stages:
        return _err(404 if stage.endswith("_notfound") else 400,
                    inp.get("error_text"))
    return None


def mailbox_import_fallback(inp):
    if not inp.get("error"):
        return {"import_ok": True,
                "exceptions": {"InboxError": "<InboxError>",
                               "MailNotFound": "<MailNotFound>"},
                "not_ready_message": None, "public": None,
                "inbox_configured": None, "not_ready_functions": [],
                "exempt_functions": ["load", "public", "configured"]}
    return {"import_ok": False,
            "exceptions": {"InboxError": "<exception:InboxError>",
                           "MailNotFound": "<subclass:InboxError>"},
            "not_ready_message": NOT_READY,
            "public": {"worker_url": "", "domains": [], "notify": False,
                       "password_set": False, "configured": False},
            "inbox_configured": False,
            "not_ready_functions": list(NOT_READY_FUNCS),
            "exempt_functions": ["load", "public", "configured"]}


def public_payload(inp):
    cfg = _d(inp.get("config"))
    out = {k: v for k, v in cfg.items()
           if k not in ("admin_password", "password")}
    out["ok"] = True
    return out


def parse_domains(inp):
    value = inp.get("value")
    if value is None:
        return None
    if isinstance(value, str):
        parts = SPLIT_RE.split(value)
    elif isinstance(value, list):
        parts = []
        for item in value:
            parts.extend(SPLIT_RE.split(str(item or "")))
    else:
        return []
    out = []
    for part in parts:
        cleaned = part.strip().strip(".").lower()
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def coerce_id(inp):
    raw = inp.get("raw")
    if raw is None:
        text = ""
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        text = str(raw).strip()
    if text.isdigit():
        try:
            return int(text)
        except ValueError:
            return text
    return text


def clean_domain(inp):
    domain = _s(inp.get("domain")).lower().strip(".")
    if not domain:
        return [True, None]
    if not DOMAIN_RE.match(domain):
        return [False, "域名格式不正确。"]
    return [True, domain]


def clean_address(inp):
    address = _s(inp.get("address"))
    if not address:
        return [True, None]
    if not ADDRESS_RE.match(address):
        return [False, "邮箱地址格式不正确。"]
    return [True, address]


def page_payload(inp):
    page = _d(inp.get("page"))
    limit = page.get("limit")
    if limit is None:
        limit = inp.get("limit")
    offset = page.get("offset")
    if offset is None:
        offset = inp.get("offset")
    return {"ok": True, "configured": True,
            "results": page.get("results") or [],
            "total": page.get("total"),
            "has_more": bool(page.get("has_more")),
            "limit": limit, "offset": offset}


def get_config_route(inp):
    e = _stage(inp, ("inbox",))
    if e:
        return e
    return {"status": 200, "body": public_payload(inp)}


def set_config_route(inp):
    body = _d(inp.get("body"))
    kwargs = {}
    call = {}
    worker = body.get("worker_url")
    if worker is not None:
        cleaned = _s(worker).rstrip("/")
        if cleaned:
            if not (cleaned.startswith("http://")
                    or cleaned.startswith("https://")):
                return _err(400, "Worker 地址格式不正确：请以 http:// 或 https:// 开头。")
            call["blocked_check"] = {"fail_closed": True}
            if inp.get("blocked"):
                return _err(400, f"Worker 地址被拒绝：{inp.get('reason')}")
        kwargs["worker_url"] = cleaned
    if body.get("password_present"):
        kwargs["password_present"] = True
    if body.get("domains") is not None:
        kwargs["domains"] = parse_domains({"value": body.get("domains")})
    if body.get("notify") is not None:
        kwargs["notify"] = bool(body.get("notify"))
    if not kwargs:
        return _err(400, "没有要保存的修改。")
    e = _stage(inp, ("update_inbox", "update_value",
                     "public_inbox", "public_value"))
    if e:
        e["call"] = {**call, "update_config": kwargs}
        return e
    return {"status": 200, "body": public_payload(inp),
            "call": {**call, "update_config": kwargs}}


def test_route(inp):
    e = _stage(inp, ("inbox",))
    if e:
        return e
    result = inp.get("result")
    if isinstance(result, dict) and not result.get("ok"):
        return _err(400, result.get("error")
                    or "连接测试失败，请检查 Worker 地址与管理员密码。")
    body = {"ok": True}
    if isinstance(result, dict):
        body.update(result)
        body["ok"] = True
    return {"status": 200, "body": body}


def create_address_route(inp):
    body = _d(inp.get("body"))
    call = {"create_address": {"name": _s(body.get("name")) or None,
                               "domain": _s(body.get("domain")) or None}}
    e = _stage(inp, ("inbox",))
    if e:
        e["call"] = call
        return e
    out = {"ok": True}
    out.update(_d(inp.get("result")))
    out["ok"] = True
    return {"status": 201, "body": out, "call": call}


def _unconfigured_page(inp):
    return {"status": 200,
            "body": {"ok": True, "configured": False, "results": [],
                     "total": 0, "has_more": False,
                     "limit": inp.get("limit"), "offset": inp.get("offset")}}


def list_addresses_route(inp):
    ok, domain = clean_domain({"domain": inp.get("domain")})
    if not ok:
        return _err(400, domain)
    if not inp.get("configured"):
        return _unconfigured_page(inp)
    call = {"list_addresses": {"limit": inp.get("limit"),
                               "offset": inp.get("offset"),
                               "domain": domain,
                               "query": _s(inp.get("query")) or None}}
    e = _stage(inp, ("page_inbox",))
    if e:
        e["call"] = call
        return e
    return {"status": 200, "body": page_payload(inp), "call": call}


def _delete_route(inp, key):
    call = {key: coerce_id({"raw": inp.get("id")})}
    e = _stage(inp, ("inbox",))
    if e:
        e["call"] = call
        return e
    return {"status": 200, "body": {"ok": True}, "call": call}


def delete_address_route(inp):
    return _delete_route(inp, "delete_address")


def list_mails_route(inp):
    ok, address = clean_address({"address": inp.get("address")})
    if not ok:
        return _err(400, address)
    ok, domain = clean_domain({"domain": inp.get("domain")})
    if not ok:
        return _err(400, domain)
    if not inp.get("configured"):
        return _unconfigured_page(inp)
    call = {"list_mails": {"limit": inp.get("limit"),
                           "offset": inp.get("offset"),
                           "address": address, "domain": domain,
                           "full": bool(inp.get("full"))}}
    e = _stage(inp, ("page_inbox",))
    if e:
        e["call"] = call
        return e
    return {"status": 200, "body": page_payload(inp), "call": call}


def get_mail_route(inp):
    ok, address = clean_address({"address": inp.get("address")})
    if not ok:
        return _err(400, address)
    if not inp.get("configured"):
        return _err(400, "收信邮箱还没配置。")
    call = {"get_mail": {"id": coerce_id({"raw": inp.get("id")}),
                         "address": address}}
    e = _stage(inp, ("get_value", "get_notfound", "get_inbox"))
    if e:
        e["call"] = call
        return e
    return {"status": 200,
            "body": {"ok": True, "configured": True,
                     "mail": inp.get("mail")},
            "call": call}


def delete_mail_route(inp):
    return _delete_route(inp, "delete_mail")


def list_domains_route(inp):
    e = _stage(inp, ("outer_inbox",))
    if e:
        return e
    configured = inp.get("configured_domains")
    configured = configured if isinstance(configured, list) else []
    if not inp.get("configured"):
        return {"status": 200,
                "body": {"ok": True, "configured": False,
                         "results": configured}}
    worker = inp.get("worker_domains")
    if inp.get("error_stage") == "worker_inbox" \
            or not isinstance(worker, list):
        worker = []
    merged = []
    for item in configured + worker:
        if item not in merged:
            merged.append(item)
    return {"status": 200,
            "body": {"ok": True, "configured": True, "results": merged}}


def qr_route(inp):
    e = _stage(inp, ("inbox",))
    if e:
        return e
    return {"status": 200,
            "headers": {"Content-Type": "image/png",
                        "Cache-Control": "private, no-store"},
            "body": {"ok": True, "text": inp.get("text"),
                     "png": "<png_bytes>" if inp.get("png") else None}}


def mailbox_body_defaults(inp):
    return {"config": {"worker_url": None, "password": None,
                       "domains": None, "notify": None},
            "address": {"name": None, "domain": None},
            "query": {"limit": 50, "limit_min": 1, "limit_max": 200,
                      "offset": 0, "offset_min": 0,
                      "query_max_length": 128},
            "qr": {"text_min_length": 1, "text_max_length": 512},
            "required": {"config": [], "address": []}}


def mailbox_constants(inp):
    return {"routes": [
                {"method": "GET", "path": "/api/mailbox/config"},
                {"method": "POST", "path": "/api/mailbox/config"},
                {"method": "POST", "path": "/api/mailbox/test"},
                {"method": "GET", "path": "/api/mailbox/addresses"},
                {"method": "POST", "path": "/api/mailbox/addresses"},
                {"method": "DELETE",
                 "path": "/api/mailbox/addresses/{address_id}"},
                {"method": "GET", "path": "/api/mailbox/mails"},
                {"method": "GET", "path": "/api/mailbox/mails/{mail_id}"},
                {"method": "DELETE",
                 "path": "/api/mailbox/mails/{mail_id}"},
                {"method": "GET", "path": "/api/mailbox/domains"},
                {"method": "GET", "path": "/api/mailbox/qr"}],
            "query_limit_default": 50, "query_limit_min": 1,
            "query_limit_max": 200, "query_offset_default": 0,
            "query_max_length": 128, "qr_text_min_length": 1,
            "qr_text_max_length": 512,
            "unconfigured_degrade": True,
            "not_ready_message": NOT_READY}


OPS = {name: fn for name, fn in list(globals().items())
       if callable(fn) and not name.startswith("_")}
