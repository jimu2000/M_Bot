"""Batch66 pure spec: web/routes/dns (VERSION 3.42), synthetic only.

Credential values never enter fixtures: token/key only as presence+space
flags; email is synthetic. Side effects are call/log/warning markers.
"""
import re

CF_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CF_CONFIG_FUNCS = ["get_configured_client", "resolve_credentials",
                   "save_credentials", "clear_credentials",
                   "validate_credentials", "mask_email"]
EXTRACT_FUNCS = ["extract_credentials", "get_instance_public_ip",
                 "ssh_host_present"]
CF_ERRORS = {
    "config": (502, "Cloudflare 未配置或认证失败"),
    "auth": (502, "Cloudflare 未配置或认证失败"),
    "not_found": (404, "DNS 记录或 Zone 不存在"),
    "rate_limit": (429, "Cloudflare 请求过于频繁，请稍后再试"),
}
CF_DEFAULT = (502, "Cloudflare 调用失败")
MODULE_NOT_READY = "凭据管理模块未就绪"


def _s(v):
    return v.strip() if isinstance(v, str) else ""


def _d(v):
    return v if isinstance(v, dict) else {}


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _ok(body, status=200, call=None, extra=None):
    out = {"status": status, "body": body}
    if call is not None:
        out["call"] = call
    if extra:
        out.update(extra)
    return out


def dns_import_fallbacks(inp):
    def flag(name):
        v = inp.get(name)
        return True if v is None else bool(v)
    cf_ok = flag("cloudflare_ok")
    cfg_ok = flag("cf_config_ok")
    ex_ok = flag("extract_ok")
    return {
        "instance": "<instance>" if flag("instance_ok") else None,
        "network": "<network>" if flag("network_ok") else None,
        "cloudflare": {
            "client": "<client>" if cf_ok else None,
            "error": ("<CloudflareError>" if cf_ok
                      else "<exception:kind=api>"),
        },
        "cf_config": {name: (f"<{name}>" if cfg_ok else None)
                      for name in CF_CONFIG_FUNCS},
        "extract": {name: (f"<{name}>" if ex_ok else None)
                    for name in EXTRACT_FUNCS},
    }


def valid_cf_id(inp):
    value = inp.get("value")
    return isinstance(value, str) and bool(CF_ID_RE.match(value))


def invalid_cf_id(inp):
    return _err(400, "无效的 Zone 或记录 ID")


def get_cf_client(inp):
    if inp.get("configured_present"):
        return {"client": "configured", "error": None, "kind": None}
    if not inp.get("client_present"):
        return {"client": None, "error": "Cloudflare 客户端未就绪",
                "kind": "config"}
    return {"client": "client", "error": None, "kind": None}


def cf_error_response(inp):
    kind = inp.get("kind")
    status, msg = CF_ERRORS.get(kind, CF_DEFAULT) \
        if isinstance(kind, str) else CF_DEFAULT
    return {"status": status,
            "body": {"ok": False, "error": msg, "kind": kind}}


def bound_by_ip(inp):
    if not inp.get("available", True) or inp.get("error"):
        return {"bound": {}, "warning": True}
    bound = {}
    instances = inp.get("instances")
    if isinstance(instances, list):
        for inst in instances:
            if not isinstance(inst, dict):
                continue
            ip = inst.get("ip") or inst.get("public_ip") \
                or inst.get("public-ip")
            name = inst.get("name") or inst.get("display-name")
            if isinstance(ip, str) and ip and isinstance(name, str) \
                    and name and ip not in bound:
                bound[ip] = name
    return {"bound": bound, "warning": False}


def get_credentials_route(inp):
    if not inp.get("resolve_present", True):
        return _ok({"ok": True, "configured": False, "source": None,
                    "auth": None, "email": None})
    source = inp.get("source")
    auth = None
    if source:
        auth = "token" if inp.get("token_present") else "api_key"
    email = inp.get("masked") if inp.get("email") else None
    return _ok({"ok": True, "configured": source is not None,
                "source": source, "auth": auth, "email": email})


def _flag(body, inp, name):
    if name in body:
        return bool(body.get(name))
    return bool(inp.get(name))


def save_credentials_route(inp):
    body = _d(inp.get("body"))
    if not inp.get("validate_present", True):
        return _err(502, MODULE_NOT_READY)
    mode = body.get("mode")
    email = _s(body.get("email"))
    if mode == "token":
        if not _flag(body, inp, "token_present") \
                or _flag(body, inp, "token_has_space"):
            return _err(400, "Token 不能为空也不能带空格")
        validate = {"token_present": True, "key_present": False,
                    "email": ""}
    else:
        if not _flag(body, inp, "key_present") \
                or _flag(body, inp, "key_has_space"):
            return _err(400, "Key 不能为空也不能带空格")
        if not inp.get("email_valid"):
            return _err(400, "邮箱格式不对")
        validate = {"token_present": False, "key_present": True,
                    "email": email}
    call = {"validate": validate}
    if not inp.get("ok"):
        out = _err(502, "凭据校验没通过（无效或权限不足），没有保存")
        out["call"] = call
        return out
    call["save"] = {"mode": mode,
                    "token_present": validate["token_present"],
                    "key_present": validate["key_present"],
                    "email": validate["email"]}
    return _ok({"ok": True, "zones": inp.get("zones"),
                "source": "file"}, call=call)


def delete_credentials_route(inp):
    if not inp.get("resolve_present", True) \
            or not inp.get("clear_present", True):
        return _err(502, MODULE_NOT_READY)
    source = inp.get("source")
    if source != "file":
        if source == "oci_config":
            suffix = "（当前用的是 OCI 配置文件 ~/oci_config 里的凭据）"
        else:
            suffix = "（当前用的是环境变量里的凭据）"
        return _err(400, "没有已保存的凭据文件" + suffix)
    return _ok({"ok": True}, call={"clear": True})


def extract_credentials_route(inp):
    body = _d(inp.get("body"))
    if not inp.get("extract_present", True) \
            or not inp.get("validate_present", True):
        return _err(502, MODULE_NOT_READY)
    if not inp.get("ip_present", True) \
            or not inp.get("host_present", True):
        return _err(502, "提取功能未就绪")
    stage = inp.get("error_stage")
    if stage in ("client", "ip", "client_error", "ip_error"):
        out = _err(502, "查不到该实例的公网 IP，请稍后再试")
        out["log"] = True
        return out
    if not inp.get("public_ip"):
        return _err(400, "该实例没有公网 IP")
    host_result = inp.get("host_present_result", inp.get("host_result"))
    if host_result is None:
        return _err(502, "未配置守护 SSH 密钥，面板连不上该服务器")
    if inp.get("extract_error"):
        out = _err(502, "提取凭据失败，请稍后再试")
        out["warning"] = True
        return out
    email = _s(inp.get("email"))
    validate = {"token_present": False,
                "key_present": bool(inp.get("key_present")),
                "email": email}
    call = {"extract": {"instance_id": body.get("instance_id"),
                        "profile": body.get("profile"),
                        "region": body.get("region")},
            "validate": validate}
    if not inp.get("ok"):
        out = _err(502, "提取到的凭据校验没通过（可能已失效），没有保存")
        out["call"] = call
        return out
    call["save"] = {"mode": "key", "token_present": False,
                    "key_present": validate["key_present"],
                    "email": email}
    return _ok({"ok": True, "zones": inp.get("zones"),
                "source": "file", "email_masked": inp.get("masked")},
               call=call)


def list_zones_route(inp):
    kind = inp.get("kind")
    if kind:
        return cf_error_response({"kind": kind})
    return _ok({"ok": True, "zones": inp.get("zones")})


def _record_error(inp):
    stage = inp.get("error_stage")
    if stage == "value":
        return invalid_cf_id({})
    if stage == "cf":
        return cf_error_response({"kind": inp.get("kind")})
    return None


def _valid(value):
    return valid_cf_id({"value": value})


def list_records_route(inp):
    zone = inp.get("zone_id")
    if not _valid(zone):
        return invalid_cf_id({})
    err = _record_error(inp)
    if err:
        return err
    bound = _d(inp.get("bound"))
    records = inp.get("records") or []
    out = []
    if isinstance(records, list):
        for rec in records:
            if not isinstance(rec, dict):
                out.append(rec)
                continue
            item = dict(rec)
            rtype = rec.get("type")
            name = None
            if isinstance(rtype, str) and rtype.upper() == "A":
                content = rec.get("content")
                if isinstance(content, str):
                    name = bound.get(content.strip())
            item["bound_instance"] = name
            out.append(item)
    call = {"list_records": {"zone_id": zone, "type": inp.get("type"),
                             "name": inp.get("name")}}
    return _ok({"ok": True, "zone_id": zone, "records": out}, call=call)


def _record_body(body):
    return {"type": body.get("type"), "name": body.get("name"),
            "content": body.get("content"),
            "proxied": bool(body.get("proxied", False)),
            "ttl": body.get("ttl", 1)}


def create_record_route(inp):
    zone = inp.get("zone_id")
    if not _valid(zone):
        return invalid_cf_id({})
    err = _record_error(inp)
    if err:
        return err
    call = {"create_record": {"zone_id": zone,
                              **_record_body(_d(inp.get("body")))}}
    return _ok({"ok": True, "zone_id": zone,
                "record": inp.get("record")}, call=call)


def update_record_route(inp):
    zone, rid = inp.get("zone_id"), inp.get("record_id")
    if not _valid(zone) or not _valid(rid):
        return invalid_cf_id({})
    err = _record_error(inp)
    if err:
        return err
    call = {"update_record": {"zone_id": zone, "record_id": rid,
                              **_record_body(_d(inp.get("body")))}}
    return _ok({"ok": True, "zone_id": zone,
                "record": inp.get("record")}, call=call)


def delete_record_route(inp):
    zone, rid = inp.get("zone_id"), inp.get("record_id")
    if not _valid(zone) or not _valid(rid):
        return invalid_cf_id({})
    err = _record_error(inp)
    if err:
        return err
    call = {"delete_record": {"zone_id": zone, "record_id": rid}}
    return _ok({"ok": True, "zone_id": zone, "record_id": rid,
                "deleted": True}, call=call)


def set_proxied_route(inp):
    zone, rid = inp.get("zone_id"), inp.get("record_id")
    if not _valid(zone) or not _valid(rid):
        return invalid_cf_id({})
    err = _record_error(inp)
    if err:
        return err
    call = {"set_proxied": {"zone_id": zone, "record_id": rid,
                            "proxied": bool(inp.get("proxied"))}}
    return _ok({"ok": True, "zone_id": zone,
                "record": inp.get("record")}, call=call)


def dns_body_defaults(inp):
    return {
        "record": {"type": None, "name": None, "content": None,
                   "proxied": False, "ttl": 1,
                   "required": ["type", "name", "content"],
                   "types": ["A", "AAAA", "CNAME", "TXT", "MX"]},
        "proxied": {"proxied": None, "required": ["proxied"]},
        "credentials": {"mode": None, "token_present": False,
                        "key_present": False, "email": None,
                        "required": ["mode"],
                        "modes": ["token", "key"]},
        "extract": {"instance_id": None, "profile": None,
                    "region": None, "required": ["instance_id"]},
    }


def dns_constants(inp):
    errors = {kind: {"status": status, "message": msg}
              for kind, (status, msg) in CF_ERRORS.items()}
    errors["default"] = {"status": CF_DEFAULT[0],
                         "message": CF_DEFAULT[1]}
    return {
        "cf_id_pattern": "^[0-9a-f]{32}$",
        "record_types": ["A", "AAAA", "CNAME", "TXT", "MX"],
        "credential_modes": ["token", "key"],
        "cf_errors": errors,
        "routes": [
            {"method": "GET", "path": "/api/dns/credentials"},
            {"method": "POST", "path": "/api/dns/credentials"},
            {"method": "DELETE", "path": "/api/dns/credentials"},
            {"method": "POST",
             "path": "/api/dns/credentials/extract"},
            {"method": "GET", "path": "/api/dns/zones"},
            {"method": "GET",
             "path": "/api/dns/zones/{zone_id}/records"},
            {"method": "POST",
             "path": "/api/dns/zones/{zone_id}/records"},
            {"method": "PUT",
             "path": "/api/dns/zones/{zone_id}/records/{record_id}"},
            {"method": "DELETE",
             "path": "/api/dns/zones/{zone_id}/records/{record_id}"},
            {"method": "POST",
             "path": "/api/dns/zones/{zone_id}/records/"
                     "{record_id}/proxied"},
        ],
    }


OPS = {
    "dns_import_fallbacks": dns_import_fallbacks,
    "valid_cf_id": valid_cf_id,
    "invalid_cf_id": invalid_cf_id,
    "get_cf_client": get_cf_client,
    "cf_error_response": cf_error_response,
    "bound_by_ip": bound_by_ip,
    "get_credentials_route": get_credentials_route,
    "save_credentials_route": save_credentials_route,
    "delete_credentials_route": delete_credentials_route,
    "extract_credentials_route": extract_credentials_route,
    "list_zones_route": list_zones_route,
    "list_records_route": list_records_route,
    "create_record_route": create_record_route,
    "update_record_route": update_record_route,
    "delete_record_route": delete_record_route,
    "set_proxied_route": set_proxied_route,
    "dns_body_defaults": dns_body_defaults,
    "dns_constants": dns_constants,
}
