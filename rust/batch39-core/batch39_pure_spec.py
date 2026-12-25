#!/usr/bin/env python3
"""batch39 oci/iam pure logic spec (VERSION 3.42), synthetic OCID/email.

Python behaviour baseline; Rust mirrors it. Shadow pool only.
"""
import re

FORBIDDEN = [
    "manage all-resources", "manage policies", "manage groups",
    "manage dynamic-groups", "manage compartments",
    "manage identity-providers", "manage identity providers",
    "manage api-keys", "manage api keys",
    "manage auth-tokens", "manage auth tokens",
    "manage customer-secret-keys", "manage customer secret keys",
    "Administrators",
]
READ_RE = re.compile(r"^allow\s+group\s+\S+\s+to\s+(read|inspect)\b")
BUDGET_RE = re.compile(r"^allow\s+group\s+\S+\s+to\s+manage\s+usage-budgets\b")


def py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def truthy(v):
    return bool(v)


def extract_data(result):
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def extract_list(result):
    if isinstance(result, dict):
        data = result.get("data")
        return data if isinstance(data, list) else []
    if isinstance(result, list):
        return result
    return []


def create_user_args(compartment, name, email, description):
    args = ["iam", "user", "create", "--compartment-id", py_str(compartment),
            "--name", py_str(name)]
    if truthy(email):
        args += ["--email", py_str(email)]
    safe = py_str(description).strip() if description is not None else ""
    if not safe:
        safe = f"Managed by M_Bot: {py_str(name)}"[:400]
    if len(safe) > 400:
        return [False, "用户描述不能超过 400 个字符"]
    args += ["--description", safe, "--wait-for-state", "ACTIVE",
             "--wait-interval-seconds", "2", "--max-wait-seconds", "60"]
    return [True, args]


def group_id(groups, name):
    if isinstance(groups, list):
        for g in groups:
            if isinstance(g, dict) and g.get("name") == name:
                return g.get("id")
    return None


def build_config(profile, user, fingerprint, tenancy, region):
    if not (truthy(profile) and truthy(user) and truthy(fingerprint)
            and truthy(tenancy)):
        return [False, "生成 OCI 配置缺少必要字段"]
    text = (f"[{py_str(profile)}]\nuser={py_str(user)}\n"
            f"fingerprint={py_str(fingerprint)}\n"
            "key_file=/root/oci_api_key.pem\n"
            f"tenancy={py_str(tenancy)}\n"
            f"region={py_str(region) if truthy(region) else 'ap-singapore-1'}\n")
    return [True, text]


def normalize_statement(text):
    s = text if isinstance(text, str) else py_str(text)
    return re.sub(r"\s+", " ", s.lower())


def _group_name(group):
    if not isinstance(group, str) or not group.strip():
        return None, "group_name 不能为空"
    return group.strip(), None


def billing_statements(group):
    g, err = _group_name(group)
    if err:
        return [False, err]
    if g.lower() == "administrators":
        return [False, "账单只读组不能是 Administrators 组"]
    return [True, [f"Allow group {g} to read usage-report in tenancy",
                   f"Allow group {g} to inspect invoices in tenancy"]]


def user_manager_statements(group):
    g, err = _group_name(group)
    if err:
        return [False, err]
    if g.lower() == "administrators":
        return [False, "用户管理组不能是 Administrators 组"]
    return [True, [f"Allow group {g} to manage users in tenancy"]]


def check_forbidden(statements, context, extra):
    fragments = list(FORBIDDEN)
    if isinstance(extra, list):
        fragments += [f for f in extra if isinstance(f, str)]
    if isinstance(statements, list):
        for st in statements:
            if not isinstance(st, str):
                continue
            norm = normalize_statement(st)
            for frag in fragments:
                if frag.lower() in norm:
                    return [False, f"{py_str(context)} 不允许包含提权语句：{frag}"]
    return [True, "ok"]


def filter_old_statements(old, expected):
    exp = set(expected) if isinstance(expected, list) else set()
    out = []
    if isinstance(old, list):
        for item in old:
            if not isinstance(item, str):
                continue
            norm = normalize_statement(item).strip()
            if norm in exp or READ_RE.search(norm) or BUDGET_RE.search(norm):
                out.append(item)
    return out


def iam_constants():
    return {"max_description": 255, "admin_group": "Administrators",
            "billing_group": "MBOT_Billing_Readers",
            "user_manager_group": "MBOT_User_Managers",
            "billing_policy": "MBOT_Billing_Read_Policy",
            "user_manager_policy": "MBOT_User_Manager_Policy"}


def last_admin_decision(groups, members, user):
    if not isinstance(user, str) or user == "":
        return [False, "user_id 不能为空"]
    gid = group_id(groups, "Administrators")
    if not truthy(gid):
        return [False, "无法确认目标用户是否为最后一名管理员：租户下找不到 "
                       "Administrators 组，已拒绝删除；请在 OCI 控制台核查组是否存在后再操作。"]
    if not isinstance(members, list):
        return [False, "无法确认目标用户是否为最后一名管理员：Administrators "
                       "组成员返回格式异常，已拒绝删除。"]
    ids = []
    for m in members:
        if not isinstance(m, dict) or not truthy(m.get("user-id")):
            return [False, "无法确认目标用户是否为最后一名管理员：Administrators "
                           "组成员信息不全（有成员缺 user-id），已拒绝删除。"]
        ids.append(m["user-id"])
    if len(ids) == 1 and ids[0] == user:
        return [True, None]
    return [False, None]


def dispatch(op, inp):
    inp = inp or {}
    if op == "extract_data":
        return extract_data(inp.get("result"))
    if op == "extract_list":
        return extract_list(inp.get("result"))
    if op == "create_user_args":
        return create_user_args(inp.get("compartment"), inp.get("name"),
                                inp.get("email"), inp.get("description"))
    if op == "group_id":
        return group_id(inp.get("groups"), inp.get("name"))
    if op == "build_config":
        return build_config(inp.get("profile"), inp.get("user"),
                            inp.get("fingerprint"), inp.get("tenancy"),
                            inp.get("region"))
    if op == "normalize_statement":
        return normalize_statement(inp.get("text"))
    if op == "billing_statements":
        return billing_statements(inp.get("group"))
    if op == "user_manager_statements":
        return user_manager_statements(inp.get("group"))
    if op == "check_forbidden":
        return check_forbidden(inp.get("statements"), inp.get("context"),
                               inp.get("extra"))
    if op == "filter_old_statements":
        return filter_old_statements(inp.get("old"), inp.get("expected"))
    if op == "iam_constants":
        return iam_constants()
    if op == "last_admin_decision":
        return last_admin_decision(inp.get("groups"), inp.get("members"),
                                   inp.get("user"))
    raise KeyError(op)
