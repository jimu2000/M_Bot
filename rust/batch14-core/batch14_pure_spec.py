#!/usr/bin/env python3
"""Reconstructed pure-logic spec: keyboards group 3 (VERSION 3.42, zh).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
"""


def btn(text, cb):
    return {"text": text, "callback_data": cb}


def _d(v):
    return v if isinstance(v, dict) else {}


def _l(v):
    return v if isinstance(v, list) else []


def domain_records_keyboard(zone_id):
    return [
        [btn("➕ 添加记录", f"domain:add:{zone_id}")],
        [btn("🗑️ 删除记录", f"domain:delpick:{zone_id}")],
        [btn("🔄 刷新", f"domain:zone:{zone_id}"),
         btn("◀ Zone 列表", "domain:back")],
    ]


def domain_add_type_keyboard(zone_id):
    types = ["A", "AAAA", "CNAME", "TXT", "MX"]
    rows = []
    for i in range(0, len(types), 2):
        rows.append([btn(t, f"domain:addtype:{zone_id}:{t}")
                     for t in types[i:i + 2]])
    rows.append([btn("❌ 取消", f"domain:zone:{zone_id}")])
    return rows


def domain_add_confirm_keyboard(zone_id):
    return [
        [btn("✅ 确认添加", f"domain:add:confirm:{zone_id}")],
        [btn("❌ 取消", f"domain:zone:{zone_id}")],
    ]


def domain_add_cancel_keyboard(zone_id):
    return [[btn("❌ 取消添加", f"domain:zone:{zone_id}")]]


def domain_delete_pick_keyboard(zone_id, records, bound_map):
    bound_map = _d(bound_map)
    items = list(enumerate(_l(records)[:20]))

    def is_bound(rec):
        rec = _d(rec)
        return rec.get("type") == "A" and rec.get("content") in bound_map

    items.sort(key=lambda p: 0 if is_bound(p[1]) else 1)
    rows = []
    for i, rec in items:
        rec = _d(rec)
        text = f"🗑️ {rec.get('type') or '?'} {rec.get('name') or '?'}"
        if is_bound(rec):
            text += f" 🔗{bound_map[rec.get('content')]}"
        rows.append([btn(text, f"domain:del:{zone_id}:{i}")])
    rows.append([btn("◀ 返回记录列表", f"domain:zone:{zone_id}")])
    return rows


def domain_delete_confirm_keyboard(zone_id, idx):
    return [
        [btn("🗑️ 确认删除", f"domain:del:yes:{zone_id}:{idx}")],
        [btn("❌ 取消", f"domain:delpick:{zone_id}")],
    ]


def fmt_threshold(gb):
    try:
        v = int(gb)
    except (TypeError, ValueError):
        return f"{gb}GB"
    if v >= 1024 and v % 1024 == 0:
        return f"{v // 1024}TB"
    return f"{v}GB"


def traffic_action_label(action):
    return {
        "notify": "仅通知",
        "block": "阻断断网（保留SSH）",
        "limit": "限速200K",
    }.get(action, "仅通知")


_LEVELS = {200: "日常提醒（推荐）", 1024: "轻度使用",
           5120: "半程预警", 9216: "封顶保护（推荐阻断）"}


def traffic_guard_keyboard(cfg, presets):
    cfg = _d(cfg)
    if presets is None:
        presets = [200, 1024, 5120, 9216]
    presets = _l(presets)
    rows = []
    rows.append([btn("✅ 关闭流量看门狗" if cfg.get("enabled")
                     else "🚀 开启流量看门狗", "g:toggle")])
    rows.append([
        btn(("✅ " if cfg.get("action") == a else "")
            + traffic_action_label(a), f"g:action:{a}")
        for a in ("notify", "block", "limit")
    ])
    notify_on = cfg.get("notify_enabled", True)
    rows.append([btn("🔔 通知：开（点关闭）" if notify_on
                     else "🔕 通知：关（点开启）", "g:notify")])
    for i in range(0, len(presets), 2):
        row = []
        for gb in presets[i:i + 2]:
            text = (fmt_threshold(gb) + " "
                    + _LEVELS.get(gb, "")).strip()
            if cfg.get("threshold_gb") == gb:
                text = "✅ " + text
            row.append(btn(text, f"g:threshold:{gb}"))
        rows.append(row)
    rows.append([btn("✏️ 自定义阈值（任意填，如 350 或 1.5TB）", "g:custom")])
    ids = _l(cfg.get("instance_ids"))
    scope_text = (f"🎯 实例范围：{len(ids)} 台指定（点选）" if ids
                  else "🎯 实例范围：全部实例（点选）")
    rows.append([btn(scope_text, "g:scope")])
    rows.append([btn("⚡ 一键应用到全部租户/全部实例", "g:apply_all")])
    rows.append([btn("🔓 解除限制（取消阻断/限速）", "g:unblock")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def traffic_guard_scope_keyboard(instances, cfg):
    cfg = _d(cfg)
    scope = set(_l(cfg.get("instance_ids")))
    first = "✅ 全部实例（清空指定）" if not scope else "全部实例（清空指定）"
    rows = [[btn(first, "g:scope:all")]]
    for i, inst in enumerate(_l(instances)):
        inst = _d(inst)
        name = inst.get("display-name") or str(inst.get("id") or "")[-4:] or "?"
        mark = "✅" if inst.get("id") in scope else "⬜"
        rows.append([btn(f"{mark} {name}", f"g:scope:{i}")])
    rows.append([btn("◀ 返回流量看门狗", "g:back")])
    return rows


def keepalive_keyboard(instances, cfg, state):
    cfg = _d(cfg)
    gave_up = set(_l(_d(state).get("gave_up")))
    rows = []
    for i, inst in enumerate(_l(instances)):
        inst = _d(inst)
        name = inst.get("display-name") or str(inst.get("id") or "")[-4:]
        mark = "✅" if cfg.get(inst.get("id")) else "⬜"
        suffix = " ⚠️已停试" if inst.get("id") in gave_up else ""
        rows.append([btn(f"{mark} {name}{suffix}", f"k:toggle:{i}")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def ssl_watch_keyboard(domains):
    rows = [[btn("➕ 添加域名", "s:add")]]
    for i, domain in enumerate(_l(domains)):
        rows.append([btn(f"🗑️ 删除 {domain}", f"s:del:{i}")])
    rows.append([btn("🔄 刷新", "s:refresh"),
                 btn("◀ Oracle 菜单", "o:menu")])
    return rows


def ssl_add_cancel_keyboard():
    return [[btn("❌ 取消添加", "s:add_cancel")]]


def dispatch(op, inp):
    inp = _d(inp)
    if op == "domain_records_keyboard":
        return domain_records_keyboard(inp.get("zone_id"))
    if op == "domain_add_type_keyboard":
        return domain_add_type_keyboard(inp.get("zone_id"))
    if op == "domain_add_confirm_keyboard":
        return domain_add_confirm_keyboard(inp.get("zone_id"))
    if op == "domain_add_cancel_keyboard":
        return domain_add_cancel_keyboard(inp.get("zone_id"))
    if op == "domain_delete_pick_keyboard":
        return domain_delete_pick_keyboard(
            inp.get("zone_id"), inp.get("records"), inp.get("bound_map"))
    if op == "domain_delete_confirm_keyboard":
        return domain_delete_confirm_keyboard(inp.get("zone_id"), inp.get("idx"))
    if op == "fmt_threshold":
        return fmt_threshold(inp.get("gb"))
    if op == "traffic_action_label":
        return traffic_action_label(inp.get("action"))
    if op == "traffic_guard_keyboard":
        return traffic_guard_keyboard(inp.get("cfg"), inp.get("presets"))
    if op == "traffic_guard_scope_keyboard":
        return traffic_guard_scope_keyboard(inp.get("instances"), inp.get("cfg"))
    if op == "keepalive_keyboard":
        return keepalive_keyboard(
            inp.get("instances"), inp.get("cfg"), inp.get("state"))
    if op == "ssl_watch_keyboard":
        return ssl_watch_keyboard(inp.get("domains"))
    if op == "ssl_add_cancel_keyboard":
        return ssl_add_cancel_keyboard()
    raise ValueError(f"unknown op {op}")
