#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/iam_auth (VERSION 3.42).
Mirror of spec text; ambiguities noted in SPEC.md. Fake OCIDs only.
"""

def _groups(groups):
    if not isinstance(groups, list):
        return []
    return sorted({g for g in groups if isinstance(g, str)})

def capability_dict(caller, role, is_admin, can_manage, can_list,
                    can_billing, known, source, groups):
    if caller:
        s = str(caller)
        suffix = s[-4:] if len(s) > 4 else "????"
    else:
        suffix = ""
    return {
        "caller_ocid_suffix": suffix,
        "role": role,
        "is_admin_profile": bool(is_admin),
        "can_manage_users": bool(can_manage),
        "can_manage_admins": bool(is_admin),
        "can_list_users": bool(can_list),
        "can_read_billing": bool(can_billing),
        "capability_known": bool(known),
        "source": source,
        "groups": _groups(groups),
    }

def detect_capability(actor, role, protected, list_corrupt, bootstrap,
                      has_cli, tenancy, can_list, groups):
    actor = actor.strip() if isinstance(actor, str) and actor.strip() else None
    prot = protected if isinstance(protected, list) else []
    def low(source):
        return capability_dict(actor, role, False, False, False, False,
                               False, source, [])
    def full(source):
        return capability_dict(actor, role, True, True, True, True,
                               True, source, [])
    if actor is None:
        return low("unknown")
    if list_corrupt:
        return low("protected_list_unavailable")
    if not prot:
        return full("bootstrap") if bootstrap else low("protected_list_unavailable")
    if actor in prot:
        return full("protected_list")
    if not has_cli or not tenancy:
        return low("unknown")
    gs = _groups(groups)
    is_admin = "Administrators" in gs
    return capability_dict(
        actor, role, is_admin,
        is_admin or "MBOT_User_Managers" in gs,
        can_list,
        is_admin or "MBOT_Billing_Readers" in gs,
        True, "admin_group" if is_admin else "probes", gs)

def require_admin(cap):
    if isinstance(cap, dict) and cap.get("is_admin_profile"):
        return [True, ""]
    return [False, "当前 Oracle 账号权限不足：该操作需要管理员 profile"
                   "（Administrators 组成员，或受保护的高级管理员账号），"
                   "当前账号为低权账号。请切换到管理员账号的 profile 后再试，"
                   "或请高级管理员操作。"]

def require_manage_users(cap):
    if isinstance(cap, dict) and cap.get("can_manage_users"):
        return [True, ""]
    return [False, "当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的账号"
                   "（Administrators 组，或 MBOT_User_Managers 组成员），"
                   "当前账号没有管理用户的权限。请切换到有权限的账号的 profile "
                   "后再试，或请高级管理员操作。"]

AUTHZ_MARKERS = ("notauthorizedornotfound", "not authorized",
                 "authorization failed", "not authorised")

def is_authz_failure(text):
    if not text:
        return False
    s = str(text).lower()
    return any(m in s for m in AUTHZ_MARKERS)

def config_user(profile, text):
    """Manual INI parse approximating configparser (interpolation off).

    DEFAULT is an ordinary section (no fallback). Duplicate section/key
    and malformed lines are parse failures. No continuation lines.
    """
    if not profile or not isinstance(text, str):
        return None
    profile = profile if isinstance(profile, str) else str(profile)
    sections = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in ";#":
            continue
        if line.startswith("["):
            if not line.endswith("]") or len(line) < 3:
                return None
            name = line[1:-1].strip()
            if not name or name in sections:
                return None
            sections[name] = {}
            current = name
            continue
        if current is None:
            return None
        idx = [i for i in (line.find("="), line.find(":")) if i >= 0]
        if not idx:
            return None
        i = min(idx)
        key = line[:i].strip().lower()
        if not key or key in sections[current]:
            return None
        sections[current][key] = line[i + 1:].strip()
    value = sections.get(profile, {}).get("user")
    return value if value else None

def dispatch(op, inp):
    inp = inp or {}
    if op == "capability_dict":
        return capability_dict(inp.get("caller"), inp.get("role"),
                               inp.get("is_admin"), inp.get("can_manage"),
                               inp.get("can_list"), inp.get("can_billing"),
                               inp.get("known"), inp.get("source"),
                               inp.get("groups"))
    if op == "detect_capability":
        return detect_capability(inp.get("actor"), inp.get("role"),
                                 inp.get("protected"),
                                 inp.get("list_corrupt"),
                                 inp.get("bootstrap"), inp.get("has_cli"),
                                 inp.get("tenancy"), inp.get("can_list"),
                                 inp.get("groups"))
    if op == "require_admin":
        return require_admin(inp.get("cap"))
    if op == "require_manage_users":
        return require_manage_users(inp.get("cap"))
    if op == "is_authz_failure":
        return is_authz_failure(inp.get("text"))
    if op == "config_user":
        return config_user(inp.get("profile"), inp.get("text"))
    raise ValueError(f"unknown op {op}")
