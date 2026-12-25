#!/usr/bin/env python3
"""batch52 pure-logic spec: web/routes/auth (VERSION 3.42).

Mirror of the leader's interconnect spec (2026-12-25 17:38 CST).
Synthetic password/code/token/host only. Shadow pool: not deployed, not
hooked into execution. Return shapes / field names marked in SPEC.md are
reconstruction assumptions for the leader to check against the original.
Route decisions use a consistent {status, body, actions} shape; side
effects (cookie set, revoke, bark, rehash...) are action markers only.
"""
import math


def _s(v):
    return v if isinstance(v, str) else ""


def _py_str(v):
    if isinstance(v, str):
        return v
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e16:
        return str(int(v)) + ".0"
    return str(v)


def _num(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _int_trunc(x):
    if x is None or math.isnan(x) or math.isinf(x):
        return 0
    return int(x)


def _err(status, msg, extra=None, actions=None):
    body = {"ok": False, "error": msg}
    if extra:
        body.update(extra)
    return {"status": status, "body": body, "actions": actions or []}


def password_matches(i):
    if not i.get("password"):
        return False
    return bool(i.get("username") == i.get("admin_username")
                and i.get("admin_hash_present") and i.get("verify_ok"))


def validate_new_password(i):
    pw = i.get("password")
    if not isinstance(pw, str) or len(pw) < 8:
        return [False, "新密码至少 8 位"]
    if not any(c.isalpha() for c in pw) or not any(c.isdigit() for c in pw):
        return [False, "新密码必须同时包含字母和数字"]
    return [True]


def env_hash_lines(i):
    path = i.get("env_file") or i.get("default_env") or ""
    path = _py_str(path) if not isinstance(path, str) else path
    if "/" in path:
        parent = path.rsplit("/", 1)[0] or "/"
    else:
        parent = "."
    new_line = "MBOT_WEB_PASSWORD_HASH='" + _py_str(i.get("new_hash")) + "'\n"
    lines, replaced = [], False
    raw = i.get("lines")
    for line in raw if isinstance(raw, list) else []:
        text = line if isinstance(line, str) else _py_str(line)
        if text.startswith("MBOT_WEB_PASSWORD_HASH="):
            lines.append(new_line)
            replaced = True
        else:
            lines.append(text)
    if not replaced:
        lines.append(new_line)
    return {"path": path, "parent": parent, "tmp_prefix": ".mbot-env-",
            "replace": True, "chmod": 0o600, "lines": lines}


def is_https(i):
    if not i.get("request_present"):
        return False
    forwarded = _s(i.get("forwarded_proto")).split(",")[0].strip().lower()
    if forwarded:
        return forwarded == "https"
    return _s(i.get("scheme")) == "https"


def cookie_decision(i):
    if i.get("remember"):
        max_age = _int_trunc((_num(i.get("remember_days")) or 0) * 24 * 3600)
    else:
        max_age = _int_trunc((_num(i.get("session_hours")) or 0) * 3600)
    return {"name": i.get("cookie_name") or "mbot_session",
            "max_age": max_age, "httponly": True,
            "secure": bool(i.get("https")), "samesite": "lax", "path": "/"}


def captcha_route(i):
    if not i.get("enabled"):
        return {"status": 200, "body": {"ok": True, "enabled": False},
                "actions": []}
    if not i.get("allowed"):
        retry = i.get("retry")
        return _err(429, f"取验证码太频繁，请 {_py_str(retry)} 秒后再试",
                    {"retry_after_seconds": retry})
    if i.get("generate_error"):
        return _err(503, "验证码服务繁忙，请稍后再试")
    return {"status": 200,
            "body": {"ok": True, "enabled": True,
                     "captchaId": "<captcha_id>", "image": "<image>"},
            "actions": []}


def csrf_route(i):
    return {"status": 200,
            "body": {"ok": True,
                     "csrfToken": "<token>" if i.get("token_present") else None},
            "actions": []}


def login_decision(i):
    if i.get("captcha_enabled"):
        if not i.get("captcha_id") or not i.get("captcha_answer"):
            return _err(400, "请填写图形验证码")
        if not i.get("captcha_ok"):
            return _err(400, "验证码错误或已过期，请刷新验证码重试")
    if i.get("locked"):
        remaining = i.get("remaining")
        return _err(429, f"登录失败次数过多，已锁定，{_py_str(remaining)} 秒后重试",
                    {"remaining_seconds": remaining})
    ok = password_matches({"username": i.get("username"),
                           "password": i.get("password_present"),
                           "admin_username": i.get("admin_username"),
                           "admin_hash_present": i.get("admin_hash_present"),
                           "verify_ok": i.get("verify_ok")})
    if not ok:
        return _err(401, "用户名或密码错误", actions=["record_failure"])
    actions = ["record_success"]
    if i.get("needs_rehash"):
        actions.append("rehash_warning" if i.get("rehash_error") else "rehash")
    return {"status": 200,
            "body": {"ok": True, "username": i.get("username")},
            "actions": actions,
            "cookie_remember": bool(i.get("remember"))}


def panel_base_url(i):
    raw = _s(i.get("panel_url")).strip().rstrip("/")
    if not raw or "://" not in raw:
        return None
    scheme, rest = raw.split("://", 1)
    netloc = rest
    for sep in "/?#":
        netloc = netloc.split(sep)[0]
    if scheme.lower() == "https" and netloc:
        return raw
    return None


def bark_login_message(i):
    url = f"{_s(i.get('base_url'))}/login#token={_py_str(i.get('magic_token'))}"
    return {"title": "M_Bot 面板登录",
            "body": f"验证码：{_py_str(i.get('code'))}，5 分钟内有效。\n"
                    f"点这里直接登录：{url}",
            "url": url}


def telegram_send_decision(i):
    if not i.get("base_url"):
        return _err(503, "一键登录链接未配置：请在面板服务器上配置 "
                         "MBOT_PANEL_URL（https 地址）后再发码")
    if not i.get("reserved"):
        remaining = i.get("remaining")
        if i.get("scope") == "cooldown":
            msg = f"发送太频繁，请 {_py_str(remaining)} 秒后再试"
        else:
            msg = f"今日发送次数已达上限，请 {_py_str(remaining)} 秒后再试"
        return _err(429, msg, {"retry_after_seconds": remaining})
    revoke = ["revoke_code", "revoke_magic", "release"]
    if i.get("send_error"):
        out = _err(500, _py_str(i.get("send_error")), actions=revoke)
        out["raise"] = True
        return out
    sent = _num(i.get("sent"))
    if sent is None or sent <= 0:
        return _err(503, "Telegram 机器人未配置或发送失败：请检查面板服务器的 "
                         "MBOT_TELEGRAM_TOKEN 与 MBOT_ALLOWED_USERS",
                    actions=revoke)
    return {"status": 200,
            "body": {"ok": True, "codeId": "<code_id>",
                     "expiresInSeconds": 300},
            "actions": ["bark"]}


def telegram_login_text(i):
    return (f"【M_Bot 面板登录】验证码：{_py_str(i.get('code'))}，5 分钟内有效，"
            f"请勿告诉他人。如非本人操作请忽略。\n点这里直接登录："
            f"{_s(i.get('base_url'))}/login#token={_py_str(i.get('token'))}")


def _session_ok(admin):
    return {"status": 200, "body": {"ok": True, "username": admin},
            "actions": [], "cookie": True}


def telegram_verify_decision(i):
    if not i.get("verify_ok"):
        return _err(401, "验证码错误或已过期，请重新发送")
    return _session_ok(i.get("admin_username"))


def magic_login_decision(i):
    if not i.get("consume_ok"):
        return _err(401, "登录链接已失效，请重新发送验证码")
    return _session_ok(i.get("admin_username"))


def logout_decision(i):
    if i.get("all_devices") and i.get("username"):
        actions = ["revoke_user"]
    else:
        actions = ["revoke_token"]
    actions.append("clear_reauth")
    return {"status": 200, "body": {"ok": True}, "actions": actions,
            "delete_cookie": {"name": i.get("cookie_name") or "mbot_session",
                              "path": "/"}}


def me_decision(i):
    return {"status": 200,
            "body": {"ok": True, "username": i.get("username")},
            "actions": []}


def reauth_decision(i):
    if i.get("locked"):
        remaining = i.get("remaining")
        return _err(429, f"重新认证失败次数过多，已锁定，{_py_str(remaining)} 秒后重试",
                    {"remaining_seconds": remaining})
    if not i.get("password_ok"):
        return _err(401, "密码不正确", actions=["record_failure"])
    return {"status": 200,
            "body": {"ok": True,
                     "message": "已重新认证，10 分钟内可执行敏感操作",
                     "valid_seconds": 600},
            "actions": ["record_success", "mark_reauth"]}


def change_password_decision(i):
    if i.get("locked"):
        remaining = i.get("remaining")
        return _err(429, f"改密码失败次数过多，已锁定，{_py_str(remaining)} 秒后重试",
                    {"remaining_seconds": remaining})
    if not i.get("old_ok"):
        return _err(401, "旧密码不正确", actions=["record_failure"])
    actions = ["record_success"]
    valid = validate_new_password({"password": i.get("new_password")})
    if not valid[0]:
        return _err(400, valid[1], actions=actions)
    if i.get("new_password") == i.get("old_password"):
        return _err(400, "新密码不能与旧密码相同", actions=actions)
    if i.get("env_error"):
        return _err(500, "写入 env 文件失败，请检查面板服务器权限与磁盘空间",
                    actions=actions)
    return {"status": 200,
            "body": {"ok": True,
                     "message": "密码已更新，全部旧会话已失效；重启 Web 面板服务后"
                                "生效，重启后请用新密码重新登录"},
            "actions": actions + ["bump_version", "revoke_user",
                                  "clear_reauth"]}


def body_defaults(i):
    return {"login": {"captcha_id": None, "captcha_answer": None,
                      "remember": False},
            "logout": {"all_devices": False},
            "required": {"login": ["username", "password"],
                         "telegram_verify": ["code_id", "code"],
                         "magic_login": ["token"],
                         "reauth": ["password"],
                         "change_password": ["old_password", "new_password"]}}


def auth_route_constants(i):
    routes = ["captcha", "csrf-token", "login", "telegram/send-code",
              "telegram/verify", "telegram/magic-login", "logout", "me",
              "reauth", "change-password"]
    return {"min_password_length": 8,
            "routes": ["/api/auth/" + r for r in routes],
            "telegram_expires": 300, "reauth_valid_seconds": 600}


OPS = {
    "password_matches": password_matches,
    "validate_new_password": validate_new_password,
    "env_hash_lines": env_hash_lines,
    "is_https": is_https,
    "cookie_decision": cookie_decision,
    "captcha_route": captcha_route,
    "csrf_route": csrf_route,
    "login_decision": login_decision,
    "panel_base_url": panel_base_url,
    "bark_login_message": bark_login_message,
    "telegram_send_decision": telegram_send_decision,
    "telegram_login_text": telegram_login_text,
    "telegram_verify_decision": telegram_verify_decision,
    "magic_login_decision": magic_login_decision,
    "logout_decision": logout_decision,
    "me_decision": me_decision,
    "reauth_decision": reauth_decision,
    "change_password_decision": change_password_decision,
    "body_defaults": body_defaults,
    "auth_route_constants": auth_route_constants,
}
