#!/usr/bin/env python3
"""Reconstructed pure-logic spec: keyboards group 2 (VERSION 3.42, zh).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
"""


def btn(text, callback_data):
    return {"text": text, "callback_data": callback_data}


_REGION_LABELS = {
    "ap-singapore-1": "新加坡",
    "ap-seoul-1": "首尔",
    "us-sanjose-1": "圣何塞",
    "us-chicago-1": "芝加哥",
}


def get_region_label(code):
    return _REGION_LABELS.get(code, code)


def _normalize_filter(value):
    return value if value in ("running", "failed", "success", "all") else "running"


def _filter_tasks(tasks, filter_value):
    f = _normalize_filter(filter_value)
    tasks = tasks if isinstance(tasks, list) else []
    if f == "all":
        return list(tasks)
    wanted = {"failed": {"failed"}, "success": {"done"}}.get(
        f, {"pending", "running"})
    return [t for t in tasks
            if isinstance(t, dict) and t.get("status") in wanted]


_FILTER_BUTTONS = [
    ("running", "▶️ 正在运行"),
    ("failed", "❌ 失败"),
    ("success", "✅ 成功"),
    ("all", "📋 全部任务"),
]


def task_list_keyboard(tasks, filter_value):
    f = _normalize_filter(filter_value)
    rows = [[btn(("✅ " if key == f else "") + text, f"t:filter:{key}")
             for key, text in _FILTER_BUTTONS]]
    for t in _filter_tasks(tasks, f):
        if not isinstance(t, dict):
            continue
        if t.get("status") in ("running", "pending"):
            rows.append([btn(f"❌ 取消 {t.get('label') or t.get('id')}",
                             f"t:cancel:{t.get('id')}")])
    rows.append([btn("🔄 刷新", f"o:tasks:{f}"),
                 btn("◀ Oracle 菜单", "o:menu")])
    return rows


def profile_keyboard(profiles, current, labels):
    labels = labels if isinstance(labels, dict) else {}
    rows = []
    for name in profiles if isinstance(profiles, list) else []:
        prefix = "✅ " if name == current else ""
        rows.append([btn(prefix + str(labels.get(name) or name), f"p:{name}")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def _region_rows(profile, regions, current, quota):
    rows = []
    for r in regions if isinstance(regions, list) else []:
        if not isinstance(r, dict):
            r = {}
        code = r.get("region-name") or r.get("region-key") or "?"
        text = str(get_region_label(code))
        if r.get("is-home-region"):
            text += "（Home）"
        if not quota and current and current == code:
            text = "✅ " + text
        cb = f"q:region:{profile}:{code}" if quota else f"pr:{profile}:{code}"
        rows.append([btn(text, cb)])
    return rows


def profile_regions_keyboard(profile, regions, current):
    rows = _region_rows(profile, regions, current, quota=False)
    rows.append([btn("◀ 返回账号列表", "o:profiles")])
    return rows


def quota_accounts_keyboard(labels):
    labels = labels if isinstance(labels, dict) else {}
    rows = [[btn(str(display), f"q:acct:{name}")]
            for name, display in labels.items()]
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def quota_regions_keyboard(profile, regions):
    rows = _region_rows(profile, regions, None, quota=True)
    rows.append([btn("◀ 返回账号列表", "q:list")])
    return rows


def domain_zones_keyboard(zones):
    rows = []
    for z in zones if isinstance(zones, list) else []:
        if not isinstance(z, dict):
            z = {}
        text = f"🌐 {z.get('name') or z.get('id') or '?'}"
        if z.get("status") != "active":
            text += f"（{z.get('status') or ''}）"
        rows.append([btn(text, f"domain:zone:{z.get('id')}")])
    rows.append([btn("⚙️ 凭据管理", "cf:manage")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def cf_config_keyboard():
    return [
        [btn("➕ 手动添加凭据", "cf:add")],
        [btn("🔍 从服务器提取", "cf:extract")],
        [btn("◀ Oracle 菜单", "o:menu")],
    ]


def cf_add_mode_keyboard():
    return [
        [btn("API Token（推荐）", "cf:add:token")],
        [btn("Global API Key + 邮箱", "cf:add:key")],
        [btn("❌ 取消", "cf:cancel")],
    ]


def cf_manage_keyboard():
    return [
        [btn("🔄 更换凭据", "cf:add")],
        [btn("🗑️ 删除已保存凭据", "cf:delete")],
        [btn("🌐 查看 Zone 列表", "domain:back")],
        [btn("◀ Oracle 菜单", "o:menu")],
    ]


def cf_delete_confirm_keyboard():
    return [
        [btn("🗑️ 确认删除", "cf:delete:yes")],
        [btn("❌ 取消", "cf:manage")],
    ]


def cf_extract_hosts_keyboard(hosts):
    rows = []
    for i, h in enumerate(hosts if isinstance(hosts, list) else []):
        if not isinstance(h, dict):
            h = {}
        name = h.get("display-name") or str(h.get("id") or "?")[-6:]
        ip = h.get("public-ip") or ""
        rows.append([btn(f"{name}（{ip}）", f"cf:extract:{i}")])
    rows.append([btn("❌ 取消", "cf:cancel")])
    return rows


def cf_cancel_keyboard():
    return [[btn("❌ 取消", "cf:cancel")]]


def back_to_oracle_keyboard():
    return [[btn("◀ Oracle 菜单", "o:menu")]]


def dispatch(op, inp):
    inp = inp or {}
    if op == "get_region_label":
        return get_region_label(inp.get("code"))
    if op == "task_list_keyboard":
        return task_list_keyboard(inp.get("tasks"), inp.get("filter"))
    if op == "profile_keyboard":
        return profile_keyboard(inp.get("profiles"), inp.get("current"),
                                inp.get("labels"))
    if op == "profile_regions_keyboard":
        return profile_regions_keyboard(inp.get("profile"),
                                        inp.get("regions"),
                                        inp.get("current"))
    if op == "quota_accounts_keyboard":
        return quota_accounts_keyboard(inp.get("labels"))
    if op == "quota_regions_keyboard":
        return quota_regions_keyboard(inp.get("profile"), inp.get("regions"))
    if op == "domain_zones_keyboard":
        return domain_zones_keyboard(inp.get("zones"))
    if op == "cf_config_keyboard":
        return cf_config_keyboard()
    if op == "cf_add_mode_keyboard":
        return cf_add_mode_keyboard()
    if op == "cf_manage_keyboard":
        return cf_manage_keyboard()
    if op == "cf_delete_confirm_keyboard":
        return cf_delete_confirm_keyboard()
    if op == "cf_extract_hosts_keyboard":
        return cf_extract_hosts_keyboard(inp.get("hosts"))
    if op == "cf_cancel_keyboard":
        return cf_cancel_keyboard()
    if op == "back_to_oracle_keyboard":
        return back_to_oracle_keyboard()
    raise ValueError(f"unknown op {op}")
