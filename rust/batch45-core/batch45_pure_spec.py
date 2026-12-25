#!/usr/bin/env python3
"""batch45 pure spec — web/deps pure logic (VERSION 3.42).

Mirror of the leader's spec (2026-12-25). Synthetic profiles only.
Shadow pool: not deployed, not hooked into execution.
"""

ROLE_LABELS = {
    "super_admin": "超级管理员",
    "iam_admin": "IAM 低权限管理员",
    "readonly": "只读用户",
    "bot_api": "Bot API 用户",
}

OCI_STATUS = {
    "NotFoundError": 404,
    "AuthError": 502,
    "RateLimitError": 429,
    "QuotaExceededError": 409,
    "OutOfCapacityError": 503,
    "OCIError": 502,
}

OCI_ERROR_TABLE = {
    "NotFoundError": (404, "not_found", "请求的资源不存在"),
    "AuthError": (502, "oci_auth_error", "OCI 认证失败（面板配置问题）"),
    "RateLimitError": (429, "oci_rate_limited", "OCI 请求限流，请稍后重试"),
    "QuotaExceededError": (409, "quota_exceeded", "配额不足"),
    "OutOfCapacityError": (503, "out_of_capacity",
                           "该区域暂无容量，请稍后重试"),
    "OCIError": (502, "oci_error", "OCI 调用失败"),
}


def _num(v):
    """Numeric value or None (bool counts as 1/0, Python-style)."""
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    return None


def current_user_decision(username):
    if not username:
        return [False, 401, "未登录，请先登录"]
    return [True, username]


def recent_auth_decision(username, fresh):
    if not username:
        return [False, 401, "未登录，请先登录"]
    if not fresh:
        return [False, 403, {
            "code": "reauth_required",
            "detail": "敏感操作需要重新认证：请重新输入登录密码确认身份",
        }]
    return [True, username]


def actor_role_info(role, actor, failed):
    if failed:
        return {"role": "readonly", "label": "只读用户",
                "low_privilege": True, "known": False}
    label = ROLE_LABELS.get(role, role) if isinstance(role, str) else role
    return {"role": role, "label": label,
            "low_privilege": role != "super_admin",
            "known": bool(actor)}


def _label(info):
    if isinstance(info, dict):
        label = info.get("label")
        if label:
            return label
        role = info.get("role")
        return ROLE_LABELS.get(role, role) if isinstance(role, str) else role
    return None


def require_privileged(info):
    role = info.get("role") if isinstance(info, dict) else None
    if role in ("readonly", "bot_api"):
        return [False, 403,
                f"当前 Oracle 账号权限不足（角色：{_label(info)}）："
                "该操作需要管理员权限的 Oracle 账号，请切换账号或请管理员授权"]
    return [True, info]


def require_admin(info):
    role = info.get("role") if isinstance(info, dict) else None
    if role != "super_admin":
        return [False, 403,
                f"当前 Oracle 账号权限不足（角色：{_label(info)}）："
                "该敏感操作只有超级管理员账号可以执行，请切换账号或请管理员授权"]
    return [True, info]


def regions_cache_hit(regions, at, now):
    at_n, now_n = _num(at), _num(now)
    if not regions or at_n is None or now_n is None:
        return False
    return now_n - at_n < 3600


def region_codes(data):
    if not isinstance(data, list):
        return []
    return [item["region-name"] for item in data
            if isinstance(item, dict) and item.get("region-name")]


def region_counts(regions):
    if not isinstance(regions, dict):
        return {}
    return {profile: len(codes) if isinstance(codes, list) else 0
            for profile, codes in regions.items()}


def effective_region(region, home):
    return region or home


def validate_region(name, region, subs):
    if region and subs and isinstance(subs, (list, tuple, set, dict)) \
            and region not in subs:
        return [False, f"账号 {name} 未订阅该区域：{region}"]
    return [True, "ok"]


def client_key(name, region, home):
    return [name, region or home]


def client_cache_clear(cache, profile):
    entries = cache if isinstance(cache, list) else []
    if profile is None:
        return []
    kept = []
    for entry in entries:
        key = entry.get("key") if isinstance(entry, dict) else None
        if isinstance(key, (list, tuple)) and key and key[0] == profile:
            continue
        kept.append(entry)
    return kept


def oci_status(kind, chain):
    names = chain if isinstance(chain, list) and chain else [kind]
    for name in names:
        if isinstance(name, str) and name in OCI_STATUS:
            return OCI_STATUS[name]
    return 502


def error_response(message, status, extra, sanitized):
    content = {"ok": False, "error": sanitized}
    if isinstance(extra, dict):
        content.update(extra)
    return {"status": status or 400, "content": content}


def sanitized_error_response(status, fallback):
    text = "操作失败" if fallback is None else fallback
    return error_response(text, status, {"code": "operation_failed"}, text)


def oci_error_response(kind, chain):
    row = OCI_ERROR_TABLE.get(kind) if isinstance(kind, str) else None
    if row is None and isinstance(chain, list):
        for name in chain:
            if isinstance(name, str) and name in OCI_ERROR_TABLE:
                row = OCI_ERROR_TABLE[name]
                break
    if row is None:
        row = OCI_ERROR_TABLE["OCIError"]
    status, code, message = row
    return {"status": status,
            "content": {"ok": False, "error": message, "code": code}}


def deps_constants():
    return {"region_ttl": 3600, "reauth_max_age": 600}


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "current_user_decision":
        return current_user_decision(g("username"))
    if op == "recent_auth_decision":
        return recent_auth_decision(g("username"), g("fresh"))
    if op == "actor_role_info":
        return actor_role_info(g("role"), g("actor"), g("failed"))
    if op == "require_privileged":
        return require_privileged(g("info"))
    if op == "require_admin":
        return require_admin(g("info"))
    if op == "regions_cache_hit":
        return regions_cache_hit(g("regions"), g("at"), g("now"))
    if op == "region_codes":
        return region_codes(g("data"))
    if op == "region_counts":
        return region_counts(g("regions"))
    if op == "effective_region":
        return effective_region(g("region"), g("home"))
    if op == "validate_region":
        return validate_region(g("name"), g("region"), g("subs"))
    if op == "client_key":
        return client_key(g("name"), g("region"), g("home"))
    if op == "client_cache_clear":
        return client_cache_clear(g("cache"), g("profile"))
    if op == "oci_status":
        return oci_status(g("kind"), g("chain"))
    if op == "error_response":
        return error_response(g("message"), g("status"), g("extra"),
                              g("sanitized"))
    if op == "sanitized_error_response":
        return sanitized_error_response(g("status"), g("fallback"))
    if op == "oci_error_response":
        return oci_error_response(g("kind"), g("chain"))
    if op == "deps_constants":
        return deps_constants()
    raise KeyError(op)
