"""Batch77 pure spec: web/routes/iam second half (VERSION 3.42). Synthetic only.

Side effects (OCI IAM) are inputs/markers. Credentials presence-only.
"""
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
BOT_NOTICE = ("私钥只显示一次，请立即保存并轮换：本次响应之后面板不再返回该私钥，"
              "旧 Key 请及时在 OCI 控制台删除。")
PWD_NOTICE = ("临时密码只显示一次，请立即保存并尽快登录修改："
              "本次响应之后面板不再返回该密码。")
RESET_LONG = ("当前 API 用户重置自己的控制台密码也被 OCI 拒绝。OCI 文档支持用户"
              "通过 API 重置自身密码，因此这不是面板主动拦截。请检查该用户是否"
              "启用了控制台登录、是否属于 Identity Domains，以及当前 profile "
              "是否指向正确租户和主区域。若为 Identity Domains 用户，请在身份域"
              "用户管理中发起密码重置邮件；若为经典 IAM 用户，请在 OCI 控制台的"
              "用户资料中检查登录能力后重试。面板不会尝试绕过 OCI 的身份验证或授权。")
CORRUPT_TEXT = ("IAM 角色表文件已损坏，无法列出角色；请检查服务端角色表文件、"
                "修复或恢复备份后再重试。")
ROLE_LABELS = {"super_admin": "超级管理员", "iam_admin": "IAM 低权限管理员",
               "readonly": "只读用户", "bot_api": "Bot API 用户"}


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _ok(body, status=200):
    return {"status": status, "body": {"ok": True, **body}}


def _strip(v):
    return v.strip() if isinstance(v, str) else ""


def _arr(v):
    return v if isinstance(v, list) else []


def _obj(v):
    return v if isinstance(v, dict) else {}


def _suffix(v):
    return v[-4:] if isinstance(v, str) and v else ""


def _denied(v, status=400):
    if isinstance(v, dict) and v:
        return v
    if isinstance(v, str) and v:
        return _err(status, v)
    if v:
        return _err(status, "")
    return None


def _protected(inp):
    if inp.get("protected_denied"):
        return _denied(inp.get("protected_denied"), 400)
    if inp.get("protected"):
        return _err(400, PROTECTED_TEXT)
    return None


def _auth(inp, action):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 400)
    return None


def _cap_gate(inp, kind):
    if inp.get("capability_denied"):
        return _err(400, ADMIN_TEXT if kind == "admin" else MANAGE_TEXT)
    cap = inp.get("capability")
    if isinstance(cap, dict):
        if kind == "admin" and not cap.get("is_admin"):
            return _err(400, ADMIN_TEXT)
        if kind == "manage" and not cap.get("can_manage"):
            return _err(400, MANAGE_TEXT)
        if kind == "any" and not cap.get("is_admin") \
                and not cap.get("can_manage"):
            return _err(400, MANAGE_TEXT)
    return None


def _stage(inp, label, value_default=None, use_short=False, prefix=None):
    stage = inp.get("error_stage")
    if prefix:
        if stage == prefix + "_value":
            stage = "value"
        elif stage == prefix + "_other":
            stage = "other"
        elif stage in ("value", "other"):
            return None
        else:
            return None
    if stage == "value":
        return _err(400, inp.get("error_text")
                    or value_default or label + "失败")
    if stage in ("other", "oci", "runtime"):
        exc = (inp.get("short") or inp.get("error_text") or "") \
            if use_short else (inp.get("error_text") or inp.get("short") or "")
        return _err(inp.get("status") or 502, "%s失败：%s" % (label, exc))
    return None


def _call(action, **kw):
    return [{"authorize": {"action": action, **kw}}]


def list_api_keys_route(inp):
    if inp.get("hidden"):
        return _err(400, "受保护的高级管理员账号的 API Key 只有高级管理员可见。")
    d = _auth(inp, "list_api_keys")
    if d:
        return d
    e = _stage(inp, "列出 API Key", value_default="未知账号")
    if e:
        return e
    return _ok({"keys": _arr(inp.get("keys")),
                "call": _call("list_api_keys", target=inp.get("id"))
                + ["iam_cli", {"list_api_keys": {"user": inp.get("id"),
                                                 "caller": inp.get("caller")}}]})


def upload_api_key_route(inp):
    body = _obj(inp.get("body"))
    public = _strip(body.get("public_key") or body.get("public")
                    or inp.get("public_key"))
    if not public:
        return _err(400, "请粘贴或选择一个 RSA 公钥（PEM 格式）")
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "upload_api_key")
    if d:
        return d
    e = _stage(inp, "添加 API Key")
    if e:
        return e
    return _ok({"key": _obj(inp.get("key")),
                "call": _call("upload_api_key", target=inp.get("id"))
                + [{"upload_api_key": {"user": inp.get("id"),
                                       "public_present": True,
                                       "caller": inp.get("caller")}}]})


def create_api_key_route(inp):
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "create_api_key")
    if d:
        return d
    e = _stage(inp, "新增 API Key")
    if e:
        return e
    kd = inp.get("key_data")
    key, pem_present = {}, False
    if isinstance(kd, list) and kd:
        key = _obj(kd[0])
        pem_present = bool(kd[1]) if len(kd) > 1 else False
    elif isinstance(kd, dict):
        key = {k: v for k, v in kd.items()
               if k not in ("private_key", "pem", "private")}
        pem_present = bool(kd.get("private_present") or kd.get("pem_present"))
    if isinstance(inp.get("key"), dict) and inp.get("key"):
        key = _obj(inp.get("key"))
    if inp.get("private_present") is not None:
        pem_present = bool(inp.get("private_present"))
    profile_name = inp.get("id")
    for u in _arr(inp.get("users")):
        if isinstance(u, dict) and u.get("id") == inp.get("id") \
                and u.get("name"):
            profile_name = u["name"]
            break
    config = inp.get("config")
    if not isinstance(config, dict) or not config:
        config = {"profile": profile_name, "user": inp.get("id"),
                  "fingerprint": key.get("fingerprint"),
                  "tenancy": inp.get("tenancy"), "region": inp.get("region")}
    return _ok({"key": key, "private_present": pem_present, "config": config,
                "one_time": True, "notice": BOT_NOTICE,
                "call": _call("create_api_key", target=inp.get("id"))
                + [{"create_api_key": {"user": inp.get("id"),
                                       "caller": inp.get("caller")}}]})


def delete_api_key_route(inp):
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "delete_api_key")
    if d:
        return d
    if inp.get("current"):
        return _err(400, "不能删除该 API Key：它是当前账号正在签名使用的密钥，"
                         "删了机器人会立刻失联。请先换 API 密钥。")
    e = _stage(inp, "删除 API Key")
    if e:
        return e
    return _ok({"call": _call("delete_api_key", target=inp.get("id"))
                + ["iam_cli", {"delete_api_key": {
                    "user": inp.get("id"),
                    "fingerprint": inp.get("fingerprint"),
                    "caller": inp.get("caller")}}]})


def reset_password_route(inp):
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "reset_password")
    if d:
        return d
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or "重置密码失败")
    if stage in ("other", "oci", "runtime"):
        text = inp.get("error_text") or ""
        if inp.get("current") and ("NotAuthorizedOrNotFound" in text
                                   or "PATCH request failed" in text):
            return _err(inp.get("status") or 502, RESET_LONG)
        return _err(inp.get("status") or 502, "重置密码失败：%s" % text)
    return _ok({"password_present": bool(inp.get("password_present", True)),
                "one_time": True, "notice": PWD_NOTICE,
                "call": _call("reset_password", target=inp.get("id"))
                + ["iam_cli", {"reset_password": {
                    "user": inp.get("id"), "caller": inp.get("caller")}}]})


def update_iam_user_route(inp):
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "update_user")
    if d:
        return d
    body = _obj(inp.get("body"))
    if body.get("description") is None and body.get("email") is None:
        return _err(400, "description 与 email 至少要传一个")
    gate = _cap_gate(inp, "manage")
    if gate:
        return gate
    e = _stage(inp, "修改用户", use_short=True)
    if e:
        return e
    return _ok({"user": _obj(inp.get("user")),
                "call": _call("update_user", target=inp.get("id"))
                + ["iam_cli", "manage_capability", {"update_user": {
                    "user": inp.get("id"),
                    "description": body.get("description"),
                    "email": body.get("email"),
                    "caller": inp.get("caller")}}]})


def _match_group(inp, group_id):
    for g in _arr(inp.get("groups")):
        if isinstance(g, dict) and g.get("id") == group_id:
            return g
    return None


def add_to_group_route(inp):
    body = _obj(inp.get("body"))
    group_id = _strip(body.get("group_id") or body.get("group")
                      or inp.get("group_id"))
    if not group_id:
        return _err(400, "group_id 不能为空")
    p = _protected(inp)
    if p:
        return p
    if inp.get("data_denied"):
        return _denied(inp.get("data_denied"), 403)
    e = _stage(inp, "加组", use_short=True, prefix="list")
    if e:
        return e
    match = _match_group(inp, group_id)
    if match is None:
        return _err(400, "租户下找不到该组")
    resolved = _strip(match.get("name"))
    d = _auth(inp, "add_to_group")
    if d:
        return d
    gate = _cap_gate(inp, "any")
    if gate:
        return gate
    e = _stage(inp, "加组", use_short=True)
    if e:
        return e
    return _ok({"user": inp.get("id"), "group": group_id,
                "group_name": resolved or None,
                "call": _call("add_to_group", target=inp.get("id"),
                              group_name=resolved or None,
                              is_admin=resolved == "Administrators")
                + ["iam_cli", "list_groups", "admin_manage_capability",
                   {"add_to_group": {"user": inp.get("id"),
                                     "group": group_id, "group_name": None,
                                     "tenancy": inp.get("tenancy"),
                                     "caller": inp.get("caller")}}]})


def _list_route(inp, action, label, field, value_default="未知账号"):
    d = _auth(inp, action)
    if d:
        return d
    if inp.get("data_denied"):
        return _denied(inp.get("data_denied"), 403)
    if inp.get("data_error"):
        return _denied(inp.get("data_error"), 403)
    e = _stage(inp, label, value_default=value_default, use_short=True)
    if e:
        return e
    profile = inp.get("data_profile") or inp.get("profile") or None
    body = {"profile": profile, field: _arr(inp.get(field)),
            "call": _call(action, profile=inp.get("profile"))
            + ["data_profile", "iam_cli", action]}
    if field == "groups" and inp.get("id") is not None:
        body["user"] = inp.get("id")
    return _ok(body)


def list_groups_route(inp):
    return _list_route(inp, "delete_group", "列出组", "groups")


def list_policies_route(inp):
    return _list_route(inp, "delete_policy", "列出 Policy", "policies")


def list_user_groups_route(inp):
    return _list_route(inp, "view_user", "列出用户组", "groups",
                       value_default="列出用户组失败")


def remove_from_group_route(inp):
    p = _protected(inp)
    if p:
        return p
    if inp.get("data_denied"):
        return _denied(inp.get("data_denied"), 403)
    group_id = inp.get("group") or inp.get("group_id")
    e = _stage(inp, "移出组", use_short=True, prefix="list")
    if e:
        return e
    match = _match_group(inp, group_id)
    if match is None:
        return _err(400, "租户下找不到该组")
    resolved = _strip(match.get("name"))
    d = _auth(inp, "remove_from_group")
    if d:
        return d
    gate = _cap_gate(inp, "any")
    if gate:
        return gate
    if inp.get("protected_recheck"):
        return _err(400, PROTECTED_TEXT)
    if resolved == "Administrators" and inp.get("current"):
        return _err(400, "不能把当前账号正在使用的 API 用户移出 Administrators "
                         "组，移出后机器人会立刻失联。请先换账号或换 API 密钥。")
    e = _stage(inp, "移出组", use_short=True)
    if e:
        return e
    return _ok({"user": inp.get("id"), "group": group_id,
                "group_name": resolved,
                "call": _call("remove_from_group", target=inp.get("id"),
                              group_name=resolved or None,
                              is_admin=resolved == "Administrators")
                + ["iam_cli", "list_groups", "admin_manage_capability",
                   "lock", "protected_recheck",
                   {"remove_from_group": {"user": inp.get("id"),
                                          "group": group_id,
                                          "group_name": None,
                                          "tenancy": inp.get("tenancy"),
                                          "caller": inp.get("caller")}}]})


def _delete_named(inp, action, label, field):
    d = _auth(inp, action)
    if d:
        return d
    gate = _cap_gate(inp, "admin")
    if gate:
        return gate
    e = _stage(inp, label, use_short=True)
    if e:
        return e
    return _ok({field: inp.get("id"),
                "call": _call(action, target=inp.get("id"))
                + ["iam_cli", "admin_capability", "lock",
                   {action: {"id": inp.get("id"),
                             "tenancy": inp.get("tenancy"),
                             "caller": inp.get("caller")}}]})


def delete_policy_route(inp):
    return _delete_named(inp, "delete_policy", "删除 Policy", "policy")


def delete_group_route(inp):
    return _delete_named(inp, "delete_group", "删除组", "group")


def delete_mfa_route(inp):
    p = _protected(inp)
    if p:
        return p
    d = _auth(inp, "delete_mfa")
    if d:
        return d
    e = _stage(inp, "删除 MFA 设备", use_short=True)
    if e:
        return e
    return _ok({"call": _call("delete_mfa", target=inp.get("id"))
                + ["iam_cli", {"delete_mfa": {
                    "user": inp.get("id"), "device": inp.get("device"),
                    "caller": inp.get("caller")}}]})


def update_policy_route(inp):
    d = _auth(inp, "manage_policy")
    if d:
        return d
    body = _obj(inp.get("body"))
    statements = body.get("statements")
    if statements is None:
        statements = inp.get("statements") or []
    if not isinstance(statements, list) or not statements or any(
            not isinstance(x, str) or not x.strip() for x in statements):
        return _err(400, "statements 必须是非空字符串列表")
    gate = _cap_gate(inp, "admin")
    if gate:
        return gate
    e = _stage(inp, "修改 Policy", use_short=True)
    if e:
        return e
    result = _obj(inp.get("result"))
    return _ok({"policy": result.get("policy", inp.get("id")),
                "call": _call("manage_policy", target=inp.get("id"))
                + ["iam_cli", "admin_capability", {"update_policy": {
                    "id": inp.get("id"), "statements": statements,
                    "caller": inp.get("caller")}}]})


def iam_capability_route(inp):
    d = _auth(inp, "list_users")
    if d:
        return d
    if inp.get("data_denied"):
        return _denied(inp.get("data_denied"), 403)
    if inp.get("data_error"):
        return _denied(inp.get("data_error"), 403)
    e = _stage(inp, "识别账号能力", value_default="未知账号", use_short=True)
    if e:
        return e
    data = dict(_obj(inp.get("data")))
    is_super = inp.get("super")
    if is_super is None:
        is_super = data.get("role") == "super_admin"
    if not is_super:
        data["groups"] = []
    profile = inp.get("data_profile") or inp.get("profile") or None
    body = dict(data)
    body["profile"] = profile
    body["admin_profile_required_text"] = (
        "该操作需要管理员 profile（Administrators 组成员，"
        "或受保护的高级管理员账号）。")
    body["call"] = _call("list_users", profile=inp.get("profile")) \
        + ["data_profile", "iam_cli", "detect_capability"]
    return _ok(body)


def list_roles_route(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 403)
    if inp.get("error_stage") == "corrupt" or inp.get("corrupt"):
        return _err(inp.get("status") or 500, CORRUPT_TEXT)
    roles = _obj(inp.get("roles"))
    items = [{"suffix": _suffix(k), "role": roles[k],
              "label": ROLE_LABELS.get(roles[k], roles[k])}
             for k in sorted(roles)]
    return _ok({"roles": items, "count": len(items),
                "call": _call(None, action2="manage_roles")})


def set_role_route(inp):
    if inp.get("denied"):
        return _denied(inp.get("denied"), 403)
    body = _obj(inp.get("body"))
    ocid = _strip(body.get("ocid") or inp.get("ocid"))
    role = _strip(body.get("role") or inp.get("role"))
    valid = inp.get("valid")
    if valid is None:
        valid = ocid.startswith("ocid1.user.") and len(ocid) > 11
    if not valid:
        return _err(400, "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态）。")
    if role not in ROLE_LABELS:
        return _err(400, "未知角色：%s（只允许 super_admin, iam_admin, "
                         "readonly, bot_api）" % role)
    if inp.get("protected") and role != "super_admin":
        return _err(400, "受保护的高级管理员只能是超级管理员角色，不能改成 %s。"
                    % ROLE_LABELS[role])
    if inp.get("error_stage") == "corrupt" or inp.get("corrupt"):
        return _err(inp.get("status") or 500, "角色表已损坏")
    if inp.get("error_stage") == "value":
        return _err(400, inp.get("error_text") or "保存角色失败")
    if inp.get("error_stage") in ("os", "other"):
        return _err(inp.get("status") or 500,
                    "保存角色失败：服务端写盘错误，请检查磁盘空间与角色表"
                    "文件权限后重试。")
    old_roles = _obj(inp.get("old_roles"))
    old = inp.get("old") if inp.get("old") is not None \
        else old_roles.get(ocid)
    return _ok({"suffix": _suffix(ocid), "old": old, "role": role,
                "label": ROLE_LABELS[role],
                "call": _call(None, action2="manage_roles")
                + [{"set_role": {"ocid_suffix": _suffix(ocid),
                                 "role": role}}]})


def iam2_body_defaults(inp):
    return {
        "upload": {"profile": "", "public_key": ""},
        "profile": {"profile": ""},
        "update": {"profile": "", "description": None, "email": None},
        "add": {"profile": "", "group_id": "", "group_name": ""},
        "update_policy": {"profile": "", "statements": []},
        "set_role": {"ocid": "", "role": ""},
    }


def iam2_constants(inp):
    return {
        "roles": list(ROLE_LABELS),
        "role_labels": dict(ROLE_LABELS),
        "corrupt_text": CORRUPT_TEXT,
        "reauth_write": True,
        "routes": [
            {"method": "GET", "path": "/api/iam/users/{id}/keys"},
            {"method": "POST", "path": "/api/iam/users/{id}/keys/upload"},
            {"method": "POST", "path": "/api/iam/users/{id}/keys"},
            {"method": "DELETE",
             "path": "/api/iam/users/{id}/keys/{fingerprint}"},
            {"method": "POST",
             "path": "/api/iam/users/{id}/reset-password"},
            {"method": "PATCH", "path": "/api/iam/users/{id}"},
            {"method": "POST", "path": "/api/iam/users/{id}/groups"},
            {"method": "GET", "path": "/api/iam/groups"},
            {"method": "GET", "path": "/api/iam/policies"},
            {"method": "GET", "path": "/api/iam/users/{id}/groups"},
            {"method": "DELETE",
             "path": "/api/iam/users/{id}/groups/{group}"},
            {"method": "DELETE", "path": "/api/iam/policies/{id}"},
            {"method": "DELETE", "path": "/api/iam/groups/{id}"},
            {"method": "DELETE",
             "path": "/api/iam/users/{id}/mfa/{device}"},
            {"method": "PATCH", "path": "/api/iam/policies/{id}"},
            {"method": "GET", "path": "/api/iam/capability"},
            {"method": "GET", "path": "/api/iam/roles"},
            {"method": "POST", "path": "/api/iam/roles"},
        ],
    }


OPS = {
    "list_api_keys_route": list_api_keys_route,
    "upload_api_key_route": upload_api_key_route,
    "create_api_key_route": create_api_key_route,
    "delete_api_key_route": delete_api_key_route,
    "reset_password_route": reset_password_route,
    "update_iam_user_route": update_iam_user_route,
    "add_to_group_route": add_to_group_route,
    "list_groups_route": list_groups_route,
    "list_policies_route": list_policies_route,
    "list_user_groups_route": list_user_groups_route,
    "remove_from_group_route": remove_from_group_route,
    "delete_policy_route": delete_policy_route,
    "delete_group_route": delete_group_route,
    "delete_mfa_route": delete_mfa_route,
    "update_policy_route": update_policy_route,
    "iam_capability_route": iam_capability_route,
    "list_roles_route": list_roles_route,
    "set_role_route": set_role_route,
    "iam2_body_defaults": iam2_body_defaults,
    "iam2_constants": iam2_constants,
}
