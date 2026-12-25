#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/iam_roles (VERSION 3.42).
Mirror of老大 spec text; ambiguities in SPEC.md. Fake OCIDs only.
clean/set/remove/payload return [bool, value_or_error]."""

ROLES = ("super_admin", "iam_admin", "readonly", "bot_api")
LABELS = {"super_admin": "超级管理员", "iam_admin": "IAM 低权限管理员",
          "readonly": "只读用户", "bot_api": "Bot API 用户"}
CORRUPT_MSG = ("IAM 角色表文件已损坏，拒绝写入新角色（直接改写会把全表登记清空）；"
               "请检查服务端角色表文件、修复或恢复备份后再重试。")


def _unknown(role):
    return f"未知角色：{role}（只允许 super_admin, iam_admin, readonly, bot_api）"


def role_label(role):
    try:
        return LABELS.get(role, role)
    except TypeError:
        return role


def parse_roles(data, file_missing):
    if file_missing:
        return [{}, "missing"]
    if not isinstance(data, dict) or not isinstance(data.get("roles"), dict):
        return [{}, "corrupt"]
    roles = {}
    for ocid, role in data["roles"].items():
        if isinstance(ocid, str) and ocid.startswith("ocid1.user.") \
                and role in ROLES:
            roles[ocid.strip()] = role
    return [roles, "present"]


def clean_roles(roles):
    cleaned = {}
    for ocid, role in (roles or {}).items():
        if not isinstance(ocid, str) or not ocid.startswith("ocid1.user."):
            return [False, "角色表只接受 OCI 用户 OCID（ocid1.user.… 形态）"]
        if role not in ROLES:
            return [False, _unknown(role)]
        cleaned[ocid.strip()] = role
    return [True, cleaned]


def roles_payload(roles):
    ok, cleaned = clean_roles(roles)
    if not ok:
        return [False, cleaned]
    return [True, {"version": 1,
                   "roles": {k: cleaned[k] for k in sorted(cleaned)}}]


def set_role(roles, status, ocid, role):
    if not isinstance(ocid, str) or not ocid.startswith("ocid1.user."):
        return [False, "只接受 OCI 用户 OCID（ocid1.user.… 形态）"]
    if role not in ROLES:
        return [False, _unknown(role)]
    if status == "corrupt":
        return [False, CORRUPT_MSG]
    new = dict(roles or {})
    new[ocid.strip()] = role
    return clean_roles(new)


def remove_role(roles, status, ocid):
    if status == "corrupt":
        return [False, CORRUPT_MSG]
    new = dict(roles or {})
    new.pop(ocid.strip() if isinstance(ocid, str) else "", None)
    return clean_roles(new)


def resolve_actor_role(actor, protected, status, bootstrap, allow_empty, roles):
    # Original semantics (oci/iam_roles.py): protected=None means the
    # protected list is missing/empty on disk; unless corrupt, bootstrap
    # decides immediately (on -> super_admin, off -> readonly
    # fail-closed) WITHOUT consulting the roles table.
    if protected is not None and len(protected) == 0:
        return "super_admin" if allow_empty else "readonly"
    if protected is None:
        if status == "corrupt":
            return "readonly"
        return "super_admin" if bootstrap else "readonly"
    actor_key = actor.strip() if isinstance(actor, str) else ""
    if actor_key and actor_key in protected:
        return "super_admin"
    if actor_key and isinstance(roles, dict):
        role = roles.get(actor_key)
        if role in ROLES:
            return role
    return "readonly"


OPS = {
    "role_label": lambda i: role_label(i.get("role")),
    "parse_roles": lambda i: parse_roles(i.get("data"), i.get("file_missing")),
    "clean_roles": lambda i: clean_roles(i.get("roles")),
    "roles_payload": lambda i: roles_payload(i.get("roles")),
    "set_role": lambda i: set_role(i.get("roles"), i.get("status"),
                                   i.get("ocid"), i.get("role")),
    "remove_role": lambda i: remove_role(i.get("roles"), i.get("status"),
                                         i.get("ocid")),
    "resolve_actor_role": lambda i: resolve_actor_role(
        i.get("actor"), i.get("protected"), i.get("status"),
        i.get("bootstrap"), i.get("allow_empty"), i.get("roles")),
}


def run_op(op, inp):
    return OPS[op](inp)
