#!/usr/bin/env python3
"""batch58 pure-logic spec: web/routes/bind_domain (VERSION 3.42).
Synthetic instance/zone/IP/domain only. Reconstruction from leader spec;
ambiguities noted in SPEC.md. No network/file/env/time (inputs only).
Side effects represented as markers only.
"""
import re

INSTANCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")


def _err(status, msg, **extra):
    body = {"ok": False, "error": msg}
    body.update(extra)
    return {"status": status, "body": body}


def _invalid_cf():
    return _err(400, "<invalid_cf_id>", code="invalid_cf_id")


def _oci(text):
    return _err(502, "<oci_error:%s>" % ("" if text is None else text))


def _cf(kind, text):
    return _err(502, "<cf_error:%s>" % ("" if text is None else text), kind=kind)


def valid_instance_id(instance_id):
    if not isinstance(instance_id, str) or not instance_id:
        return False
    return bool(INSTANCE_RE.match(instance_id))


def get_client_decision(configured_present, fallback_present):
    if configured_present:
        return {"ok": True, "source": "configured"}
    if not fallback_present:
        return {"ok": False, "error_type": "CloudflareError",
                "error": "Cloudflare 客户端未就绪", "kind": "config"}
    return {"ok": True, "source": "fallback"}


def conflict_response(fqdn, record, zone_name):
    content = record.get("content") if isinstance(record, dict) else None
    return _err(409, "%s 已有一条 A 记录指向 %s，确认覆盖后可更新" % (fqdn, content),
                exists=True, fqdn=fqdn, existing=record, zone_name=zone_name)


def _zone_name(zone):
    if isinstance(zone, dict):
        return zone.get("name")
    return zone


def bind_route(instance_id, zone_id, subdomain, overwrite, zone_valid,
               public_ip, sub_ok, sub, zone, action, record,
               error_kind, error_text, fqdn):
    if not valid_instance_id(instance_id):
        return _err(400, "instance_id 格式不对")
    if not zone_valid:
        return _invalid_cf()
    if error_kind == "resolve_value":
        return _err(400, error_text)
    if error_kind == "resolve_oci":
        return _oci(error_text)
    if not public_ip:
        return _err(400, "该实例没有公网 IP，无法绑定域名")
    if not sub_ok:
        return _err(400, "二级域名格式不对：只允许字母、数字、-、_、.，或单独一个 @")
    if error_kind in ("client_cf", "zone_cf"):
        return _cf(error_kind, error_text)
    zone_name = _zone_name(zone)
    if not zone_name:
        return _err(404, "Zone 不存在")
    if not fqdn:
        label = sub if sub else subdomain
        fqdn = zone_name if label == "@" else "%s.%s" % (label, zone_name)
    if error_kind == "bind_cf":
        return _cf(error_kind, error_text)
    if action == "exists_conflict":
        return conflict_response(fqdn, record, zone_name)
    return {"status": 200, "body": {"ok": True, "instance_id": instance_id,
            "fqdn": fqdn, "ip": public_ip, "action": action,
            "record": record, "zone_name": zone_name}}


_CF_WARNINGS = {
    "config": ("not_configured",
               "Cloudflare 凭据未配置，查不到绑定关系（不是未绑定），请先在 DNS 管理页配置凭据"),
    "auth": ("auth_error",
             "Cloudflare 认证失败，查不到绑定关系（不是未绑定），请在 DNS 管理页检查凭据"),
    "rate_limit": ("rate_limit",
                   "Cloudflare 请求过于频繁，绑定关系暂查不到，请稍后再试"),
}
_CF_OTHER = ("error", "Cloudflare 查询失败，绑定关系未知（不是未绑定）")


def bindings_route(payload, instances, result, error_kind):
    if not isinstance(payload, dict):
        return {"status": 200, "body": payload, "passthrough": True}
    if instances is None:
        instances = payload.get("instances") or []
    base = {"ok": True, "profile": payload.get("profile"),
            "region": payload.get("region")}
    headers = {"Cache-Control": "no-store"}
    if error_kind:
        cf_status, warning = _CF_WARNINGS.get(error_kind, _CF_OTHER)
        body = dict(base)
        body.update({"cf_status": cf_status, "warning": warning,
                     "warnings": [warning], "zones_total": 0,
                     "zones_scanned": 0,
                     "bindings": [{"instance": i, "domains": []}
                                  for i in instances]})
        return {"status": 200, "body": body, "headers": headers}
    result = result if isinstance(result, dict) else {}
    warnings = result.get("warnings") or []
    body = dict(base)
    body.update({
        "cf_status": result.get("cf_status") or ("partial" if warnings else "ok"),
        "warning": warnings[0] if warnings else None,
        "warnings": warnings,
        "zones_total": result.get("zones_total", 0),
        "zones_scanned": result.get("zones_scanned", 0),
        "bindings": result.get("bindings") or []})
    return {"status": 200, "body": body, "headers": headers}


def unbind_route(zone_id, record_id, confirm, expected_fqdn,
                 expected_content, ids_valid, target, error_kind, error_text):
    if not confirm:
        return _err(400, "解绑需要二次确认：确认后带 confirm=true 再请求",
                    needs_confirm=True)
    if not ids_valid:
        return _invalid_cf()
    if not expected_fqdn or not expected_content:
        return _err(400, "解绑须带 expected_fqdn 与 expected_content 回查核对")
    if error_kind == "resolve_value":
        return _err(400, error_text)
    if error_kind == "resolve_oci":
        return _oci(error_text)
    if error_kind == "safe_value":
        return _err(404, "要解绑的 A 记录不存在或已变化（可能已解绑），未删除")
    if error_kind == "cf":
        return _cf(error_kind, error_text)
    fqdn = target.get("name") if isinstance(target, dict) else None
    return {"status": 200, "body": {"ok": True, "zone_id": zone_id,
            "record_id": record_id, "fqdn": fqdn, "deleted": True}}


def _parse_ipv4(text):
    if not isinstance(text, str):
        return None
    text = text.strip()
    parts = text.split(".")
    if len(parts) != 4:
        return None
    out = []
    for p in parts:
        if not p or not p.isdigit() or (len(p) > 1 and p[0] == "0"):
            return None
        v = int(p)
        if v > 255:
            return None
        out.append(str(v))
    return ".".join(out)


def sync_route(instance_id, old_ip, public_ip, dns_sync, error_kind, error_text):
    if not valid_instance_id(instance_id):
        return _err(400, "instance_id 格式不对")
    old = _parse_ipv4(old_ip)
    if old is None:
        return _err(400, "old_ip 不是合法 IPv4 地址")
    if error_kind == "resolve_value":
        return _err(400, error_text)
    if error_kind == "resolve_oci":
        return _oci(error_text)
    if not public_ip:
        return _err(400, "该实例没有公网 IP，无法同步域名")
    if old == public_ip:
        return _err(400, "old_ip 与当前公网 IP 相同，无需同步")
    if isinstance(dns_sync, dict):
        failed = dns_sync.get("failed") or []
    elif isinstance(dns_sync, list):
        failed = dns_sync
    else:
        failed = []
    if failed:
        detail = "；".join(
            "%s：%s" % (f.get("name") if isinstance(f, dict) else None,
                        f.get("error") if isinstance(f, dict) else None)
            for f in failed)
        r = _err(502, "绑定域名同步仍失败：%s" % detail, dns_sync=dns_sync)
        r["clear_cache"] = True
        return r
    return {"status": 200, "clear_cache": True,
            "body": {"ok": True, "instance_id": instance_id, "ip": public_ip,
                     "dns_sync": dns_sync}}


def bind_import_fallback(configured_import_ok, clouds_import_ok):
    return {
        "configured_client": "<configured_client>" if configured_import_ok else None,
        "get_client": "<get_client>" if clouds_import_ok else None,
        "cloudflare_error_kind": "<kind>" if clouds_import_ok else "api",
    }


def bind_body_defaults():
    return {
        "bind": {"zone_id": None, "subdomain": None, "overwrite": False,
                 "required": ["zone_id", "subdomain"]},
        "sync": {"old_ip": None, "required": ["old_ip"]},
        "unbind": {"confirm": False, "expected_fqdn": None,
                   "expected_content": None, "profile": None, "region": None},
    }


def bind_constants():
    return {
        "instance_id_pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$",
        "routes": [
            {"method": "POST", "path": "/api/instances/{instance_id}/bind-domain"},
            {"method": "GET", "path": "/api/domains/bindings"},
            {"method": "DELETE",
             "path": "/api/domains/bindings/{zone_id}/{record_id}"},
            {"method": "POST",
             "path": "/api/instances/{instance_id}/sync-domain-dns"},
        ],
        "list_state": "all",
        "list_refresh": False,
    }


OPS = {
    "valid_instance_id": lambda i: valid_instance_id(i.get("instance_id")),
    "get_client_decision": lambda i: get_client_decision(
        i.get("configured_present"), i.get("fallback_present")),
    "bind_route": lambda i: bind_route(
        i.get("instance_id"), i.get("zone_id"), i.get("subdomain"),
        i.get("overwrite"), i.get("zone_valid", True), i.get("public_ip"),
        i.get("sub_ok", True), i.get("sub"), i.get("zone"), i.get("action"),
        i.get("record"), i.get("error_kind"), i.get("error_text"),
        i.get("fqdn")),
    "conflict_response": lambda i: conflict_response(
        i.get("fqdn"), i.get("record"), i.get("zone_name")),
    "bindings_route": lambda i: bindings_route(
        i.get("payload"), i.get("instances"), i.get("result"),
        i.get("error_kind")),
    "unbind_route": lambda i: unbind_route(
        i.get("zone_id"), i.get("record_id"), i.get("confirm"),
        i.get("expected_fqdn"), i.get("expected_content"),
        i.get("ids_valid", True), i.get("target"), i.get("error_kind"),
        i.get("error_text")),
    "sync_route": lambda i: sync_route(
        i.get("instance_id"), i.get("old_ip"), i.get("public_ip"),
        i.get("dns_sync"), i.get("error_kind"), i.get("error_text")),
    "bind_import_fallback": lambda i: bind_import_fallback(
        i.get("configured_import_ok"), i.get("clouds_import_ok")),
    "bind_body_defaults": lambda i: bind_body_defaults(),
    "bind_constants": lambda i: bind_constants(),
}
