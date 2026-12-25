#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/iam_authz (VERSION 3.42).
Mirror of spec text; ambiguities noted in SPEC.md. Fake OCIDs only.
"""
ACTION_LABELS = {
    "create_user": "新建普通用户",
    "create_admin": "新建高级管理员",
    "create_low_priv_user": "新建低权用户",
    "create_bot_user": "新建 Bot API 用户",
    "update_user": "修改用户（描述/邮箱）",
    "delete_user": "删除用户",
    "reset_password": "重置控制台密码",
    "create_api_key": "新增 API Key",
    "upload_api_key": "上传 API Key",
    "delete_api_key": "删除 API Key",
    "create_smtp_credential": "新建 SMTP 凭据",
    "delete_mfa": "删除 MFA 设备",
    "add_to_group": "把用户加进组",
    "remove_from_group": "把用户移出组",
    "delete_policy": "删除 IAM Policy",
    "delete_group": "删除 IAM 组",
    "manage_policy": "管理 IAM Policy",
    "list_users": "列出 IAM 用户",
    "view_user": "查看用户详情",
    "list_api_keys": "列出 API Key",
    "read_billing": "读取账单/用量",
    "manage_protected_list": "管理受保护名单",
    "manage_roles": "管理 IAM 角色",
}
IAM_ADMIN = {"create_user","update_user","delete_user","reset_password",
    "create_api_key","upload_api_key","delete_api_key","create_smtp_credential",
    "delete_mfa","add_to_group","remove_from_group","list_users","view_user",
    "list_api_keys","read_billing"}
READONLY = {"list_users","view_user","list_api_keys","read_billing"}
READ_ACTIONS = {"list_users","view_user","list_api_keys"}

def action_label(action):
    return ACTION_LABELS.get(action, action)

def role_allowed(role, action):
    if role == "super_admin":
        return action in ACTION_LABELS
    if role == "iam_admin":
        return action in IAM_ADMIN
    if role == "readonly":
        return action in READONLY
    return False

def authorize(role, action, target=None, protected=None, group_name=None,
              is_admin_group=False):
    if action not in ACTION_LABELS:
        return [False, f"未知 IAM 动作：{action}，已拒绝"]
    label = ACTION_LABELS[action]
    if isinstance(target, str) and target.strip() in (protected or []):
        if action in READ_ACTIONS and role == "super_admin":
            return [True, role]
        _t = target.strip()
        _tail = _t[-4:] if len(_t) > 4 else "????"
        return [False, f"受保护的高级管理员账号（…{_tail}）"
                       f"不能在 M_Bot 里{label}；请在 OCI 控制台操作，"
                       f"或先由高级管理员把它移出受保护名单。"]
    if action in ("add_to_group", "remove_from_group") and (
            is_admin_group or (isinstance(group_name, str)
                               and group_name.strip() == "Administrators")):
        if role != "super_admin":
            return [False, "只有超级管理员可以把用户加进 / 移出 Administrators 组；"
                           "低权账号不能通过改组自我提权或破坏管理面。"]
    if role_allowed(role, action):
        return [True, role]
    return [False, f"角色“{role}”无权{label}；请用超级管理员账号操作，"
                   f"或请超级管理员在角色表里调整你的权限。"]

def billing_allowed(role):
    return authorize(role, "read_billing")

def dispatch(op, inp):
    inp = inp or {}
    if op == "action_label":
        return action_label(inp.get("action"))
    if op == "role_allowed":
        return role_allowed(inp.get("role"), inp.get("action"))
    if op == "authorize":
        return authorize(inp.get("role"), inp.get("action"), inp.get("target"),
                         inp.get("protected"), inp.get("group_name"),
                         inp.get("is_admin_group"))
    if op == "billing_allowed":
        return billing_allowed(inp.get("role"))
    raise ValueError(f"unknown op {op}")
