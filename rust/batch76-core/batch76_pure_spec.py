"""Batch76 pure spec: web/routes/iam first half (VERSION 3.42). Synthetic only.

Side effects (OCI IAM) are inputs/markers. Credentials presence-only.
"""
import json

VERSION = "3.42"
ADMIN_TEXT = ("当前 Oracle 账号权限不足：该操作需要管理员 profile"
              "（Administrators 组成员，或受保护的高级管理员账号），"
              "当前账号为低权账号。请切换到管理员账号的 profile 后再试，"
              "或请高级管理员操作。")
MANAGE_TEXT = ("当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的账号"
               "（Administrators 组，或 MBOT_User_Managers 组成员），"
               "当前账号没有管理用户的权限。请切换到有权限的账号的 profile "
               "后再试，或请高级管理员操作。")
PROTECTED_TEXT = ("受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；"
                  "请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。")
DESC_TEXT = "用户描述不能为空，长度需在 1–400 字符之间"
BOT_NOTICE = ("私钥只显示一次，请立即保存并轮换：本次响应之后面板不再返回该私钥，"
              "旧 Key 请及时在 OCI 控制台删除。")
CURRENT_TEXT = ("不能删除该用户：它是当前账号正在使用的 API 用户，"
                "删了机器人会立刻失联。请先换账号或换 API 密钥。")
LAST_ADMIN_TEXT = ("不能删除该用户：它是租户里最后一个管理员 "
                   "（Administrators 组只剩它一人），删了整个租户就没人能管了。"
                   "请先把另一个用户加进 Administrators 组，再删除它。")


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


def _suffix(v):
    return v[-4:] if isinstance(v, str) and v else ""


def _denied(v, status=400):
    """Denied input: dict passthrough, str message, truthy generic."""
    if isinstance(v, dict) and v:
        return v
    if isinstance(v, str) and v:
        return _err(status, v)
    if v:
        return _err(status, "")
    return None


def translate_iam_message(inp):
    code = inp.get("code")
    msg = inp.get("msg")
    if code == "NotAuthorizedOrNotFound":
        return {"message": inp.get("admin_text") or ADMIN_TEXT}
    if isinstance(msg, str) and "description size must be between 1 and 400" in msg:
        return {"message": DESC_TEXT}
    return {"message": msg}


def _sanitize(inp, value):
    if isinstance(inp.get("sanitized"), str):
        return inp["sanitized"]
    return _strip(value)


def short_iam_message(inp):
    if inp.get("authz_failure"):
        return {"message": _sanitize(inp, inp.get("admin_text") or ADMIN_TEXT)}
    text = _s(inp.get("text"))
    stripped = text.strip()
    if stripped.startswith("{"):
        if "parsed" in inp:
            parsed = inp.get("parsed")
        else:
            try:
                parsed, _ = json.JSONDecoder().raw_decode(stripped)
            except Exception:
                parsed = None
        if isinstance(parsed, dict):
            code = _strip(parsed.get("code"))
            msg = _strip(parsed.get("message"))
            if msg:
                translated = translate_iam_message(
                    {"code": code, "msg": msg,
                     "admin_text": inp.get("admin_text")})["message"]
                return {"message": _sanitize(inp, translated)}
    return {"message": _sanitize(inp, text)[:200]}


def bound_profile(inp):
    bound = inp.get("bound")
    return {"profile": bound or inp.get("default") or None,
            "server_bound": bool(bound)}


def data_profile(inp):
    if inp.get("error"):
        return _denied(inp.get("error"), 403)
    requested = _strip(inp.get("requested"))
    profile = inp.get("resolved") or requested or inp.get("bound") or None
    return {"profile": profile, "requested": requested or None}


def iam_cli(inp):
    profile = inp.get("profile") or inp.get("bound") or None
    tenancy = inp.get("tenancy") or inp.get("compartment") or None
    return {"profile": profile, "tenancy": tenancy,
            "compartment": inp.get("compartment"),
            "call": [{"client": {"profile": profile, "tenancy": tenancy}}]}


def is_current_user(inp):
    user = inp.get("user")
    current = inp.get("current")
    return {"current": bool(user) and current is not None and user == current}


def is_current_key(inp):
    fp = _strip(inp.get("fingerprint")).lower()
    cur = _strip(inp.get("current_fp")).lower()
    ok = bool(inp.get("user")) and bool(fp) and bool(cur) and fp == cur \
        and is_current_user({"user": inp.get("user"),
                             "current": inp.get("current_user")})["current"]
    return {"current": ok}


def caller_user(inp):
    return {"caller": inp.get("bound_user")}


def is_super_admin(inp):
    return {"super_admin": inp.get("role") == "super_admin"}


def protected_error(inp):
    if inp.get("protected"):
        return {"error": _err(400, PROTECTED_TEXT)}
    return {"error": None}


def is_hidden_user(inp):
    if not inp.get("protected"):
        return {"hidden": False}
    caller = _strip(inp.get("caller"))
    if caller and caller in _arr(inp.get("protected_list")):
        return {"hidden": False}
    return {"hidden": True}


def authorize_iam(inp):
    if inp.get("data_denied"):
        return _denied(inp.get("data_denied"), 403)
    call = {"authorize": {"caller": inp.get("caller"),
                          "action": inp.get("action"),
                          "target": inp.get("target"),
                          "profile": inp.get("profile"),
                          "bound": inp.get("bound"),
                          "kwargs": _obj(inp.get("kwargs"))}}
    if inp.get("error_stage") == "authorize" or inp.get("error_text"):
        return _err(400, inp.get("error_text") or "")
    return {"authorized": True, "call": [call]}


def detect_capability(inp):
    return {"capability": _obj(inp.get("capability")),
            "call": [{"detect_capability": {
                "profile": inp.get("profile"),
                "tenancy": inp.get("tenancy"),
                "caller": inp.get("caller"),
                "bound": inp.get("bound")}}]}


def admin_capability_error(inp):
    cap = _obj(inp.get("capability"))
    if cap.get("is_admin"):
        return {"error": None}
    return {"error": _err(400, inp.get("admin_text") or ADMIN_TEXT)}


def manage_capability_error(inp):
    cap = _obj(inp.get("capability"))
    if cap.get("can_manage"):
        return {"error": None}
    return {"error": _err(400, MANAGE_TEXT)}


def require_manage(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 403)
    return {"authorized": True,
            "call": [{"authorize": {"action": "manage_protected_list",
                                    "profile": inp.get("profile")}}]}


def _cap_gate(inp, kind):
    """capability_denied flag or capability dict gate."""
    if inp.get("capability_denied"):
        return _err(400, ADMIN_TEXT if kind == "admin" else MANAGE_TEXT)
    if isinstance(inp.get("capability"), dict):
        fn = admin_capability_error if kind == "admin" \
            else manage_capability_error
        return fn(inp)["error"]
    return None


def _create_error(inp, label):
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or label + "失败")
    if stage in ("other", "oci", "runtime"):
        short = inp.get("short") or inp.get("error_text") or ""
        status = inp.get("status") or 502
        return _err(status, "%s失败：%s" % (label, short))
    return None


def list_iam_users_route(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    if inp.get("data_error"):
        return _denied(inp.get("data_error"), 403)
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or "未知账号")
    if stage in ("other", "oci", "runtime"):
        return _err(inp.get("status") or 502,
                    "列出用户失败：%s" % (inp.get("error_text") or ""))
    users = inp.get("visible") if isinstance(inp.get("visible"), list) \
        else _arr(inp.get("users"))
    hidden = inp.get("hidden")
    if isinstance(hidden, list):
        hidden_n = len(hidden)
    elif isinstance(hidden, (int, float)) and not isinstance(hidden, bool):
        hidden_n = int(hidden)
    else:
        hidden_n = 0
    is_super = inp.get("super")
    if is_super is None:
        is_super = inp.get("role") == "super_admin"
    if not is_super:
        hidden_n = 0
    profile = inp.get("data_profile") or inp.get("profile") or None
    caller = inp.get("caller")
    return _ok({"profile": profile,
                "current_user_suffix": _suffix(caller),
                "users": users,
                "hidden_protected_count": hidden_n,
                "call": [{"authorize": {"action": "list_users",
                                        "profile": inp.get("profile")}},
                         "data_profile", "iam_cli", "list_users",
                         {"filter": {"caller": caller}}]})


def _name_email(inp):
    body = _obj(inp.get("body"))
    return body, _strip(body.get("name")), _strip(body.get("email"))


def create_iam_user_route(inp):
    body, name, email = _name_email(inp)
    if not name or not email:
        return _err(400, "用户名与邮箱不能为空")
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    gate = _cap_gate(inp, "manage")
    if gate:
        return gate
    e = _create_error(inp, "创建用户")
    if e:
        return e
    return _ok({"user": _obj(inp.get("user")), "admin": False,
                "note": "新用户未加入任何组，无任何权限；需要权限请走低权用户入口，"
                        "或由高级管理员加组。",
                "call": [{"authorize": {"action": "create_user"}},
                         "iam_cli", "manage_capability",
                         {"create_user": {
                             "name": name, "email": email,
                             "description": body.get("description") or None,
                             "caller": inp.get("caller")}}]})


def create_admin_route(inp):
    body, name, email = _name_email(inp)
    if not name or not email:
        return _err(400, "用户名与邮箱不能为空")
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    if not body.get("confirm"):
        return _err(400, "创建高级管理员需显式确认（confirm=true）："
                         "该操作会赋予新用户租户最高管理权限，请确认后再提交。")
    gate = _cap_gate(inp, "admin")
    if gate:
        return gate
    e = _create_error(inp, "创建用户")
    if e:
        return e
    result = _obj(inp.get("result"))
    out = {"user": result.get("user") if isinstance(result.get("user"), dict)
           else _obj(inp.get("user")),
           "admin": bool(result["admin"]) if "admin" in result else True,
           "group_id": result.get("group_id"),
           "call": [{"authorize": {"action": "create_admin"}},
                    "iam_cli", "admin_capability",
                    {"create_admin": {
                        "name": name, "email": email,
                        "description": body.get("description") or None,
                        "caller": inp.get("caller")}}]}
    if result.get("group_error"):
        out["group_error"] = result["group_error"]
    return _ok(out)


def create_low_route(inp):
    body, name, email = _name_email(inp)
    if not name or not email:
        return _err(400, "用户名与邮箱不能为空")
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    gate = _cap_gate(inp, "admin")
    if gate:
        return gate
    e = _create_error(inp, "创建低权用户")
    if e:
        return e
    result = _obj(inp.get("result"))
    billing = body.get("billing")
    manage = body.get("manage")
    return _ok({"user": result.get("user") if isinstance(result.get("user"), dict)
                else _obj(inp.get("user")),
                "id": result.get("id"),
                "groups": _arr(result.get("groups")),
                "policies": _arr(result.get("policies")),
                "billing": result["billing"] if "billing" in result
                else (True if billing is None else bool(billing)),
                "manage": result["manage"] if "manage" in result
                else bool(manage),
                "role_warning": result.get("role_warning"),
                "call": [{"authorize": {"action": "create_low_priv_user"}},
                         "iam_cli", "admin_capability",
                         {"create_low_priv_user": {
                             "name": name, "email": email,
                             "billing": True if billing is None
                             else bool(billing),
                             "manage": bool(manage),
                             "caller": inp.get("caller")}}]})


def list_protected_route(inp):
    if inp.get("denied"):
        return _err(403, "只有超级管理员可以查看受保护名单。")
    ocids = sorted(_s(o) for o in _arr(inp.get("ocids")))
    return _ok({"protected": [{"suffix": _suffix(o)} for o in ocids],
                "count": len(ocids),
                "call": [{"authorize": {"action": None}},
                         "manage_protected_list"]})


def add_protected_route(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 403)
    body = _obj(inp.get("body"))
    ocid = _strip(body.get("ocid"))
    if body.get("seed_current"):
        ocid = _strip(inp.get("caller")) or ocid
    valid = inp.get("valid")
    if valid is None:
        valid = ocid.startswith("ocid1.user.")
    if not ocid or not valid:
        return _err(400, "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态），"
                         "或用 seed_current 登记当前账号的 API 用户。")
    if inp.get("error_text") or inp.get("error_stage") == "value":
        return _err(400, inp.get("error_text") or "")
    updated = inp.get("updated")
    count = len(updated) if isinstance(updated, list) else None
    return _ok({"suffix": _suffix(ocid), "count": count,
                "call": ["require_manage",
                         {"add_protected": {"suffix": _suffix(ocid)}}]})


def remove_protected_route(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 403)
    ocid = _strip(inp.get("ocid"))
    current = _arr(inp.get("current"))
    if ocid in current and len(current) <= 1:
        return _err(400, "不能移除最后一个受保护账号：请先登记另一个高级管理员，"
                         "再移除这一个。")
    if inp.get("error_text") or inp.get("error_stage") == "value":
        return _err(400, inp.get("error_text") or "")
    updated = inp.get("updated")
    if isinstance(updated, list):
        count = len(updated)
    else:
        count = max(len(current) - 1, 0) if ocid in current else len(current)
    return _ok({"suffix": _suffix(ocid), "count": count,
                "call": ["require_manage",
                         {"remove_protected": {"suffix": _suffix(ocid),
                                               "profile": inp.get("profile")}}]})


def create_bot_route(inp):
    body = _obj(inp.get("body"))
    email = _strip(body.get("email")) or "api@example.com"
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    gate = _cap_gate(inp, "admin")
    if gate:
        return gate
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or "创建 Bot 用户失败")
    if stage in ("other", "oci", "runtime"):
        return _err(inp.get("status") or 502,
                    "创建 Bot 用户失败：%s" % (inp.get("error_text") or ""))
    result = _obj(inp.get("result"))
    key = _obj(inp.get("key"))
    user = result.get("user") if isinstance(result.get("user"), dict) \
        else _obj(inp.get("user"))
    config = inp.get("config") if isinstance(inp.get("config"), dict) else {
        "profile": "api_user",
        "user": user.get("id") or result.get("id"),
        "fingerprint": key.get("fingerprint"),
        "tenancy": inp.get("tenancy"),
        "region": inp.get("region")}
    return _ok({"user": user,
                "name": result.get("name") or "api_user",
                "group": result.get("group") or "Group_for_Api_used",
                "policy": result.get("policy") or "Api_User_Policy",
                "key": {"fingerprint": key.get("fingerprint"),
                        "state": key.get("state"),
                        "private_present": bool(key.get("private_present"))},
                "config": config,
                "one_time": True,
                "role_warning": result.get("role_warning"),
                "notice": BOT_NOTICE,
                "call": [{"authorize": {"action": "create_bot_user"}},
                         "iam_cli", "admin_capability",
                         {"create_bot_user": {
                             "group": "Group_for_Api_used",
                             "name": "api_user", "email": email,
                             "policy": "Api_User_Policy",
                             "caller": inp.get("caller")}},
                         {"create_key": {"caller": inp.get("caller")}},
                         "decode_pem"]})


def delete_iam_user_route(inp):
    if inp.get("protected_denied") or inp.get("protected"):
        v = inp.get("protected_denied")
        return _err(400, v if isinstance(v, str) and v else PROTECTED_TEXT)
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    checks = _arr(inp.get("protected_checks"))
    call = [{"authorize": {"action": "delete_user", "target": inp.get("id"),
                           "profile": inp.get("profile")}},
            "iam_cli", "lock_verify"]
    if inp.get("current"):
        return _err(400, CURRENT_TEXT)
    if inp.get("verify_error"):
        return _err(400, inp["verify_error"]
                    if isinstance(inp["verify_error"], str) else "")
    if checks and checks[0]:
        return _err(400, PROTECTED_TEXT)
    if inp.get("last_error"):
        return _err(400, inp["last_error"]
                    if isinstance(inp["last_error"], str) else "")
    if inp.get("last_admin"):
        return _err(400, LAST_ADMIN_TEXT)
    if len(checks) > 1 and checks[1]:
        return _err(400, PROTECTED_TEXT)
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or "删除用户失败")
    if stage in ("other", "oci", "runtime"):
        short = inp.get("short") or inp.get("error_text") or ""
        return _err(inp.get("status") or 502, "删除用户失败：%s" % short)
    call.append({"delete_user": {"id": inp.get("id"),
                                 "caller": inp.get("caller"),
                                 "tenancy": inp.get("tenancy")}})
    return _ok({"user_id": inp.get("id"), "deleted": True, "call": call})


def iam_body_defaults(inp):
    create = {"profile": "", "name": "", "email": "", "description": ""}
    return {
        "create": dict(create),
        "bot": {"profile": "", "email": ""},
        "profile": {"profile": ""},
        "admin": {**create, "confirm": False},
        "low": {**create, "billing": True, "manage": False},
        "protected": {"profile": "", "ocid": "", "seed_current": False},
    }


def iam_constants(inp):
    return {
        "bot": {"name": "api_user", "email": "api@example.com",
                "group": "Group_for_Api_used", "policy": "Api_User_Policy"},
        "routes": [
            {"method": "GET", "path": "/api/iam/users"},
            {"method": "POST", "path": "/api/iam/users"},
            {"method": "POST", "path": "/api/iam/users/admin"},
            {"method": "POST", "path": "/api/iam/users/low"},
            {"method": "GET", "path": "/api/iam/protected"},
            {"method": "POST", "path": "/api/iam/protected"},
            {"method": "DELETE", "path": "/api/iam/protected/{ocid}"},
            {"method": "POST", "path": "/api/iam/bot"},
            {"method": "DELETE", "path": "/api/iam/users/{id}"},
        ],
        "reauth_write": True,
    }


OPS = {
    "translate_iam_message": translate_iam_message,
    "short_iam_message": short_iam_message,
    "bound_profile": bound_profile,
    "data_profile": data_profile,
    "iam_cli": iam_cli,
    "is_current_user": is_current_user,
    "is_current_key": is_current_key,
    "caller_user": caller_user,
    "is_super_admin": is_super_admin,
    "protected_error": protected_error,
    "is_hidden_user": is_hidden_user,
    "authorize_iam": authorize_iam,
    "detect_capability": detect_capability,
    "admin_capability_error": admin_capability_error,
    "manage_capability_error": manage_capability_error,
    "require_manage": require_manage,
    "list_iam_users_route": list_iam_users_route,
    "create_iam_user_route": create_iam_user_route,
    "create_admin_route": create_admin_route,
    "create_low_route": create_low_route,
    "list_protected_route": list_protected_route,
    "add_protected_route": add_protected_route,
    "remove_protected_route": remove_protected_route,
    "create_bot_route": create_bot_route,
    "delete_iam_user_route": delete_iam_user_route,
    "iam_body_defaults": iam_body_defaults,
    "iam_constants": iam_constants,
}
