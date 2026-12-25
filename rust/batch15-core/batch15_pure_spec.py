#!/usr/bin/env python3
"""Reconstructed pure-logic spec: keyboards group 4 (VERSION 3.42, zh).

Mirror of老大 spec text; ambiguities noted in SPEC.md. Synthetic fixtures.
"""

MENU = [
    (1, "开机(刷机)", "boot"), (2, "ip管理", "ip"),
    (3, "被暂停开机", "resume"), (4, "ipv6管理", "ipv6"),
    (5, "升/降级实例", "resize"), (6, "实例管理", "instances"),
    (7, "磁盘管理", "volumes"), (8, "云账户管理", "users"),
    (9, "实例状态监控通知", "monitor"), (10, "实例状态监控自启", "autostart"),
    (11, "开放云面板端口", "openport"), (12, "工作流错误", "workflows"),
    (14, "客户端管理", "clients"), (15, "一键测活", "health"),
    (16, "GFW自动换IP", "autoip"), (17, "快捷开机", "presets"),
    (18, "订阅信息", "subscription"), (19, "本月流量", "traffic"),
    (20, "查询配额", "quota"), (21, "任务管理", "tasks"),
    (22, "查看客户端负载", "load"), (23, "占用25%内存", "memballoon"),
    (24, "清除缓存和占用", "memclear"), (25, "近3月花费查询", "cost"),
    (26, "清除所有2FA设备", "mfa"), (27, "一键禁用被封账户", "disable"),
    (28, "删除当前API", "delapi"), (29, "每日报告", "daily"),
    (30, "批量查询邮箱", "emails"), (31, "重启", "restart"),
    (32, "升级客户端", "upgrade"), (33, "自动拓展子区域", "regions"),
    (34, "查询最新日志", "logs"), (35, "批量操作", "batch"),
    (36, "A1 配置体检", "a1health"), (37, "流量看门狗", "traffic_guard"),
    (38, "停机保活", "keepalive"), (39, "SSL 监控", "sslwatch"),
    (40, "对象存储", "objectstorage"), (41, "Email 发件人", "email"),
    (42, "抢机计划", "plans"), (43, "Bark 通知设置", "bark"),
    (44, "救机", "rescue"), (45, "Oracle 全球区域测速", "oracleping"),
    (46, "Cloudflare 优选 IP", "cfip"), (47, "本月消费", "monthly_cost"),
    (48, "防火墙一键放行", "firewall"), (49, "A1 跨账号体检", "a1audit"),
    (50, "邮件域名", "emaildomains"), (51, "TFTP 救砖节点", "tftp"),
    (52, "成本熔断", "cost_guard"), (53, "收信邮箱", "inbox"),
    (54, "安全防护", "security_guard"), (55, "域名", "domains"),
]
PAGE_SIZE = 22
STATE_KEYS = {"monitor", "autostart", "traffic_guard", "keepalive",
              "bark", "tftp", "cost_guard"}


def btn(text, cb):
    return {"text": text, "callback_data": cb}


def _d(v):
    return v if isinstance(v, dict) else {}


def _l(v):
    return v if isinstance(v, list) else []


def oracle_menu_keyboard(page, states, current_account):
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    total = (len(MENU) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(0, min(page, total - 1))
    rows = []
    if current_account:
        rows.append([btn(f"🔄 切换账号：{current_account}", "o:profiles")])
    items = MENU[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    buttons = []
    for num, label, key in items:
        text = f"{num}. {label}"
        if isinstance(states, dict) and key in STATE_KEYS:
            text += " (开启)" if states.get(key) else " (关闭)"
        buttons.append(btn(text, f"o:{key}"))
    for i in range(0, len(buttons), 2):
        rows.append(buttons[i:i + 2])
    nav = []
    if page > 0:
        nav.append(btn("◀ 上一页", f"o:page:{page - 1}"))
    nav.append(btn(f"{page + 1}/{total}", "x"))
    if page < total - 1:
        nav.append(btn("下一页 ▶", f"o:page:{page + 1}"))
    rows.append(nav)
    rows.append([btn("🌐 Language: English", "o:lang")])
    return rows


def _lc_state(inst):
    return str(_d(inst).get("lifecycle-state") or "").upper()


def _group_title(state):
    return {"RUNNING": "🟢 运行中", "STOPPED": "🟡 已停止"}.get(state, "❓ 其他")


def _short_shape(shape):
    if not shape:
        return "?"
    text = str(shape).replace("VM.Standard.", "")
    if not text:
        return "?"
    return text.split(".")[0] or "?"


STATE_WORDS = {"RUNNING": "运行中", "STOPPED": "已停止", "TERMINATED": "已终止"}


def _button_text(inst):
    inst = _d(inst)
    name = inst.get("display-name") or str(inst.get("id") or "")[-4:]
    shape = _short_shape(inst.get("shape"))
    ip = inst.get("public-ip")
    if ip:
        return f"{name} · {shape} · {ip}"
    state = str(inst.get("state") or "").upper()
    word = STATE_WORDS.get(state, state or "?")
    return f"{name} · {shape} · {word}"


def instance_list_keyboard(instances):
    order = {"RUNNING": 0, "STOPPED": 1}
    pairs = [[i, inst] for i, inst in enumerate(_l(instances))
             if _lc_state(inst) != "TERMINATED"]
    pairs.sort(key=lambda p: order.get(_lc_state(p[1]), 2))
    counts = {}
    for _, inst in pairs:
        t = _group_title(_lc_state(inst))
        counts[t] = counts.get(t, 0) + 1
    rows = []
    last_title = None
    for i, inst in pairs:
        title = _group_title(_lc_state(inst))
        if title != last_title:
            rows.append([btn(f"{title}（{counts[title]} 台）：", "i:noop")])
            last_title = title
        rows.append([btn(_button_text(inst), f"i:detail:{i}")])
    rows.append([btn("🔄 刷新", "i:list"), btn("◀ Oracle 菜单", "o:menu")])
    return rows


def boot_preset_keyboard():
    return [
        [btn("AMD 微型 1C/1G（E2.1.Micro）", "b:boot:e2")],
        [btn("ARM A1 1C/6G（小）", "b:boot:a1small")],
        [btn("ARM A1 4C/24G（满配）", "b:boot:a1full")],
        [btn("◀ Oracle 菜单", "o:menu")],
    ]


def boot_confirm_keyboard(preset, allowed_models):
    rows = []
    preset = _d(preset)
    if preset and preset.get("shape") == "VM.Standard.E2.1.Micro":
        models = "/".join(str(m) for m in _l(allowed_models))
        first = f"只抢 {models}"
        second = "什么 CPU 都可以"
        if preset.get("target_cpu"):
            first = "✅ " + first
        else:
            second = "✅ " + second
        rows.append([btn(first, "b:cpu:7j13"), btn(second, "b:cpu:any")])
    rows.append([btn("🚀 开始抢机", "b:go")])
    rows.append([btn("❌ 取消", "x")])
    return rows


def bark_keyboard(enabled, configured):
    return [
        [btn("🔗 设置 Bark 地址", "bark:url"),
         btn("🔑 设置加密 Key", "bark:key")],
        [btn("🎲 自动生成 Key", "bark:genkey"),
         btn("📲 测试推送", "bark:test")],
        [btn("✅ 关闭 Bark 推送" if enabled else "🚀 开启 Bark 推送",
             "bark:toggle")],
        [btn("◀ Oracle 菜单", "o:menu")],
    ]


def bark_genkey_confirm_keyboard():
    return [[btn("✅ 确定生成", "bark:genkey:go")],
            [btn("❌ 取消", "bark:genkey:cancel")]]


def bark_input_cancel_keyboard():
    return [[btn("❌ 取消", "bark:cancel_input")]]


def gfw_keyboard(instances, enabled_ids, configured):
    enabled = set(_l(enabled_ids))
    rows = []
    for i, inst in enumerate(_l(instances)):
        inst = _d(inst)
        name = inst.get("display-name") or "?"
        ip = inst.get("public-ip") or "无公网 IP"
        mark = "✅" if inst.get("id") in enabled else "☐"
        rows.append([btn(f"{mark} {name} · {ip}", f"gfw:toggle:{i}")])
    action = []
    if configured:
        action.append(btn("🔍 立即检查", "gfw:check"))
    action.append(btn("🔑 设置 API Key", "gfw:key"))
    rows.append(action)
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def gfw_input_cancel_keyboard():
    return [[btn("❌ 取消", "gfw:cancel_input")]]


ORDER_NAMES = {
    "downscale_delete": "先降配→删最新",
    "downscale_stop": "先降配→停机",
    "stop_direct": "直接停机",
    "downscale_only": "只降配",
}


def _mark(v):
    return "✅" if v else "⬜"


def cost_guard_keyboard(cfg, profiles):
    cfg = _d(cfg)
    rows = [
        [btn("✅ 关闭成本熔断" if cfg.get("enabled") else "🚀 开启成本熔断",
             "cg:toggle")],
        [btn(f"检查频率：每 {cfg.get('check_interval_hours')} 小时（点切换）",
             "cg:interval"),
         btn("动作：{}（点切换）".format(
             "只报警" if cfg.get("action") == "alert_only" else "报警+自动止损"),
             "cg:action")],
        [btn("止损顺序：{}（点切换）".format(
            ORDER_NAMES.get(cfg.get("order"), "先降配→删最新")), "cg:order")],
        [btn("处理范围：{}（点切换）".format(
            "含免费实例" if cfg.get("scope") == "include_free"
            else "只处理付费/超额"), "cg:scope")],
        [btn("保护机最后降配：{}".format(
            _mark(cfg.get("protected_last_downscale", True))),
            "cg:protectedlast")],
        [btn(f"释放未绑保留 IP：{_mark(cfg.get('release_reserved_ip'))}",
             "cg:release"),
         btn(f"删多余孤儿启动盘：{_mark(cfg.get('delete_orphan_volumes'))}",
             "cg:delvol")],
    ]
    thresholds = _d(cfg.get("thresholds"))
    for i, pair in enumerate(_l(profiles)):
        pair = _l(pair)
        name = pair[0] if len(pair) > 0 else None
        label = pair[1] if len(pair) > 1 else None
        try:
            amount = float(thresholds.get(name) or 0)
        except (TypeError, ValueError):
            amount = 0.0
        rows.append([btn(f"{label} 阈值 {amount:.2f} SGD（点切换）",
                         f"cg:threshold:{i}")])
    rows.append([btn("🔍 立即检查一次", "cg:check")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def cost_guard_confirm_keyboard(what):
    return [[btn("✅ 确认", f"cg:yes:{what}")],
            [btn("❌ 取消", "cg:menu")]]


def dispatch(op, inp):
    inp = _d(inp)
    if op == "oracle_menu_keyboard":
        return oracle_menu_keyboard(inp.get("page"), inp.get("states"),
                                    inp.get("current_account"))
    if op == "instance_list_keyboard":
        return instance_list_keyboard(inp.get("instances"))
    if op == "boot_preset_keyboard":
        return boot_preset_keyboard()
    if op == "boot_confirm_keyboard":
        return boot_confirm_keyboard(inp.get("preset"),
                                     inp.get("allowed_models"))
    if op == "bark_keyboard":
        return bark_keyboard(inp.get("enabled"), inp.get("configured"))
    if op == "bark_genkey_confirm_keyboard":
        return bark_genkey_confirm_keyboard()
    if op == "bark_input_cancel_keyboard":
        return bark_input_cancel_keyboard()
    if op == "gfw_keyboard":
        return gfw_keyboard(inp.get("instances"), inp.get("enabled_ids"),
                            inp.get("configured"))
    if op == "gfw_input_cancel_keyboard":
        return gfw_input_cancel_keyboard()
    if op == "cost_guard_keyboard":
        return cost_guard_keyboard(inp.get("cfg"), inp.get("profiles"))
    if op == "cost_guard_confirm_keyboard":
        return cost_guard_confirm_keyboard(inp.get("what"))
    raise ValueError(f"unknown op {op}")
