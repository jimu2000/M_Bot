#!/usr/bin/env python3
"""batch50 pure-logic spec: web/app + telegram_notify (VERSION 3.42).

Mirror of the leader's interconnect spec (2026-12-25 17:30 CST).
Synthetic host only; telegram token is presence-only, never a value.
Shadow pool: not deployed, not hooked into execution.
"""
from urllib.parse import urlparse

CSRF_EXEMPT = [
    "/api/auth/login",
    "/api/auth/telegram/send-code",
    "/api/auth/telegram/verify",
    "/api/auth/magic-login",
]
WRITE_METHODS = ["POST", "PUT", "PATCH", "DELETE"]
ROUTERS = [
    "auth", "system", "instances", "volumes", "boot_backups", "boot_shrink",
    "rescue", "gfw", "bark", "quota", "monthly_cost", "dns", "bind_domain",
    "create", "hosts", "objectstorage", "email", "mailbox", "plans",
    "profiles", "iam", "batch", "favorites", "firewall", "security_guard",
    "cert", "inspect", "cloudreport", "monitor", "settings", "pages",
]
OPTIONAL_ROUTERS = ["ssh", "console_rescue", "tftp", "sftp"]


def _s(v):
    return v if isinstance(v, str) else ""


def security_headers(matomo_url):
    script = ["'self'", "https://iooc.eu.org", "https://www.clarity.ms",
              "https://*.clarity.ms"]
    connect = ["'self'", "https://iooc.eu.org"]
    if matomo_url:
        m = str(matomo_url).rstrip("/")
        script.append(m)
        connect.append(m)
    csp = "; ".join([
        "default-src 'self'",
        "script-src " + " ".join(script),
        "style-src 'self'",
        "style-src-attr 'unsafe-inline'",
        "img-src 'self' data: https:",
        "connect-src " + " ".join(connect),
        "font-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "frame-ancestors 'none'",
    ])
    return {
        "Content-Security-Policy": csp,
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def csrf_check(path, method, origin, referer, netloc, require_origin,
               session_present, token_valid):
    path = _s(path)
    method = _s(method).upper()
    if not path.startswith("/api/") or method not in WRITE_METHODS:
        return [True]
    for p in CSRF_EXEMPT:
        if path == p or path.startswith(p + "/"):
            return [True]
    candidates = [c.strip() for c in (_s(origin), _s(referer))]
    candidates = [c for c in candidates if c]
    if not candidates:
        if require_origin:
            return [False, 403, "csrf_origin", "缺少 Origin/Referer，请求已拒绝"]
        return [True, "warn_missing_origin"]
    for c in candidates:
        if urlparse(c).netloc != netloc:
            return [False, 403, "csrf_origin", "跨站请求已拒绝"]
    if not session_present:
        return [True]
    if not token_valid:
        return [False, 403, "csrf_token", "缺少有效的 CSRF token，请刷新页面重试"]
    return [True]


def http_error_envelope(status, detail, code):
    content = {"ok": False, "error": detail}
    if code:
        content["code"] = code
    return {"status": status, "content": content}


def validation_envelope(errors, failed):
    details = ""
    if not failed and isinstance(errors, list) and errors:
        parts = []
        for e in errors:
            if not isinstance(e, dict):
                e = {}
            loc = e.get("loc") or []
            if not isinstance(loc, (list, tuple)):
                loc = [loc]
            msg = e.get("msg")
            parts.append(".".join(str(x) for x in loc) + ": " +
                         ("" if msg is None else str(msg)))
        details = "; ".join(parts)
    if not details:
        details = "请求参数错误"
    return {"status": 422,
            "content": {"ok": False, "error": f"请求参数错误：{details}"}}


def startup_decision(hash_present, panel_url, plan_scheduler,
                     inspect_scheduler):
    if not hash_present:
        return [False, "未设置管理员密码哈希，拒绝启动。先运行 python3 -m web.auth "
                       "生成哈希，再设环境变量 MBOT_WEB_PASSWORD_HASH 后启动。"]
    start = []
    if plan_scheduler:
        start.append("plan_scheduler")
    if inspect_scheduler:
        start.append("inspect_scheduler")
    return {
        "ok": True,
        "warnings": [] if panel_url else ["missing_panel_url"],
        "start": start,
        "shutdown": ["plan_scheduler", "inspect_scheduler", "prewarm"],
    }


def static_decision(static_exists, favicon_exists):
    return {
        "static": "mount_no_cache" if static_exists else "warn_missing",
        "robots": "User-agent: *\nDisallow: /\n",
        "favicon": "file" if favicon_exists else [404, "not found"],
    }


def router_order():
    return {"routers": list(ROUTERS), "optional": list(OPTIONAL_ROUTERS)}


def app_meta():
    return {"title": "M_Bot Web 面板", "version": "1.2.0",
            "docs_url": None, "redoc_url": None, "openapi_url": None}


def telegram_request(token_present, chat_id, text, timeout):
    if not token_present:
        return None
    return {
        "url": "https://api.telegram.org/bot<token>/sendMessage",
        "timeout": timeout or 10,
        "payload": {"chat_id": chat_id, "text": text},
    }


def telegram_send_decision(token_present, chat_id, text, allowed,
                           http_status, json_ok, json_is_dict, timeout):
    if not token_present or chat_id is None or not text:
        return False
    if not allowed:
        return False
    if http_status != 200:
        return False
    return bool(json_is_dict and json_ok)


def telegram_broadcast_count(token_present, user_ids, results):
    if not token_present or not isinstance(user_ids, list) or not user_ids:
        return 0
    ids = sorted(user_ids)
    if not isinstance(results, list):
        results = []
    return sum(1 for i in range(len(ids))
               if i < len(results) and results[i])


def app_constants():
    return {
        "csrf_exempt": list(CSRF_EXEMPT),
        "write_methods": list(WRITE_METHODS),
        "telegram_base": "https://api.telegram.org",
        "telegram_timeout": 10,
    }


OPS = [
    "security_headers", "csrf_check", "http_error_envelope",
    "validation_envelope", "startup_decision", "static_decision",
    "router_order", "app_meta", "telegram_request",
    "telegram_send_decision", "telegram_broadcast_count", "app_constants",
]


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "security_headers":
        return security_headers(g("matomo_url"))
    if op == "csrf_check":
        return csrf_check(g("path"), g("method"), g("origin"), g("referer"),
                          g("netloc"), g("require_origin"),
                          g("session_present"), g("token_valid"))
    if op == "http_error_envelope":
        return http_error_envelope(g("status"), g("detail"), g("code"))
    if op == "validation_envelope":
        return validation_envelope(g("errors"), g("failed"))
    if op == "startup_decision":
        return startup_decision(g("hash_present"), g("panel_url"),
                                g("plan_scheduler"), g("inspect_scheduler"))
    if op == "static_decision":
        return static_decision(g("static_exists"), g("favicon_exists"))
    if op == "router_order":
        return router_order()
    if op == "app_meta":
        return app_meta()
    if op == "telegram_request":
        return telegram_request(g("token_present"), g("chat_id"), g("text"),
                                g("timeout"))
    if op == "telegram_send_decision":
        return telegram_send_decision(
            g("token_present"), g("chat_id"), g("text"), g("allowed"),
            g("http_status"), g("json_ok"), g("json_is_dict"), g("timeout"))
    if op == "telegram_broadcast_count":
        return telegram_broadcast_count(g("token_present"), g("user_ids"),
                                        g("results"))
    if op == "app_constants":
        return app_constants()
    raise KeyError(op)
