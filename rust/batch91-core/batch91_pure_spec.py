"""Batch91 pure spec: tgbot/handlers_extra middle5 (VERSION 3.52, zh).

Bark / GFW / MFA / batch / rename / DD / console / reauth.
Synthetic inputs; credentials only as presence flags; Bark/GFW keys
synthetic and never echoed. Side effects as markers.
"""
GFW_INTERVAL_MIN = 30
REAUTH_TTL = 300
REAUTH_MAX = 3
BATCH_VERBS = {"start": "开机", "stop": "关机", "restart": "重启", "terminate": "删除"}

def s(v):
    if v is None: return ""
    if isinstance(v, bool): return "True" if v else "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15: return f"{v:.1f}"
    return str(v)
def truthy(v): return bool(v)
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
def or_val(*opts, default=None):
    for o in opts:
        if truthy(o): return o
    return default
def parse_int(v, default=None):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, int): return v
    if isinstance(v, float): return int(v)
    if isinstance(v, str):
        try: return int(v.strip())
        except ValueError: return default
    return default
def stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None
def err_text(inp, default=""):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=default))
def btn(text, data): return {"text": text, "callback_data": data}
def back_kb(data="o:menu", text="返回"): return [[btn(text, data)]]
def fmt_error(inp):
    return "❌ " + (err_text(inp) or "操作失败，请稍后再试。")
def at(items, idx):
    items = lst(items)
    return items[idx] if isinstance(idx, int) and 0 <= idx < len(items) else None
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"), item.get("display-name"), default=default))
def state_of(item, default=""):
    item = d(item)
    return s(or_val(item.get("state"), item.get("lifecycle_state"), item.get("lifecycle-state"), default=default))
def id_of(item):
    item = d(item)
    return s(or_val(item.get("id"), item.get("ocid"), default=""))
def ip_of(item):
    item = d(item)
    return s(or_val(item.get("public_ip"), item.get("public-ip"), item.get("ip"), default=""))
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text,
         "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r
def parts_of(data): return s(data).split(":")
def part_idx(parts, i):
    return parse_int(parts[i], -1) if len(parts) > i else -1
def denied_text(inp):
    v = inp.get("denied")
    if isinstance(v, str) and v: return v
    return "❌ 当前账号没有权限执行该操作。" if truthy(v) else ""
def html_escape(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

# ---- Bark ----
def bark_cfg(inp): return d(inp.get("cfg"))
def bark_key_len(cfg):
    n = parse_int(cfg.get("key_len"), None)
    if n is not None: return n
    return 32 if truthy(cfg.get("key_present")) else 0
def bark_configured(cfg):
    if "configured" in cfg: return truthy(cfg.get("configured"))
    return bool(s(cfg.get("url"))) and bark_key_len(cfg) == 32
def mask_url(url):
    url = s(url)
    if "://" in url:
        scheme, rest = url.split("://", 1)
        host = rest.split("/", 1)[0]
        return f"{scheme}://{host}/***" if "/" in rest else url
    return url
def bark_kb(enabled, configured):
    return [[btn("⏸️ 关闭 Bark" if enabled else "▶️ 开启 Bark", "bark:toggle"),
             btn("🧪 测试推送", "bark:test")],
            [btn("🌐 设置地址", "bark:url"), btn("🔑 设置加密钥", "bark:key")],
            [btn("🎲 生成新加密钥", "bark:genkey")],
            [btn("返回", "o:menu")]]
def fmt_bark_text(cfg):
    enabled = truthy(cfg.get("enabled")); configured = bark_configured(cfg)
    url = s(cfg.get("url")); key_len = bark_key_len(cfg)
    lines = ["🔔 Bark 加密通知", "",
             f"开关：{'已开启' if enabled else '已关闭'}",
             f"地址：{mask_url(url) if url else '未配置'}",
             f"加密钥：{'已配置（' + str(key_len) + ' 位）' if key_len else '未配置'}", ""]
    if not configured:
        lines.append("尚未配置 Bark：请填写 Bark 地址与 32 位加密钥。")
    elif enabled:
        lines.append("Bark 加密通知已开启，重要事件会推送到你的设备。")
    else:
        lines.append("Bark 已配置但开关关闭，开启后才会推送。")
    return "\n".join(lines)
def bark_command(inp):
    cfg = bark_cfg(inp)
    return reply(fmt_bark_text(cfg), bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg)
def bark_save_error(inp):
    return stage(inp) == "value" or (stage(inp) is None and bool(err_text(inp)) and truthy(inp.get("save_error")))
def bark_callback(inp):
    cfg = dict(bark_cfg(inp)); parts = parts_of(inp.get("data"))
    action = parts[1] if len(parts) > 1 else ""
    chat = inp.get("chat")
    if action in ("url", "key"):
        kind = "bark_url" if action == "url" else "bark_key"
        prompt = ("请发送 Bark 地址（http:// 或 https:// 开头）。" if action == "url"
                  else "请发送 32 位加密钥（不会回显）。")
        return reply(prompt, [[btn("❌ 取消", "bark:cancel_input")]],
                     pending={"kind": kind})
    if action == "genkey":
        if len(parts) > 2 and parts[2] == "go":
            calls = []
            if truthy(inp.get("user")): calls.append("audit:" + s(inp.get("user")))
            if bark_save_error(inp):
                return reply("❌ 保存失败：" + (err_text(inp) or "请稍后再试。"),
                             bark_kb(False, False), cfg=cfg, calls=calls)
            cfg["key_len"] = 32; cfg["key_present"] = True; cfg["configured"] = True
            if chat is not None: cfg["chat"] = chat
            calls.append("save")
            if truthy(inp.get("qr_present")) and chat is not None:
                calls.append("photo")  # photo_error swallowed
            return reply("✅ 已生成新的 32 位加密钥（合成，只显示一次，请立即保存；旧钥已失效）。",
                         bark_kb(truthy(cfg.get("enabled")), True), cfg=cfg, calls=calls)
        return reply("确认生成新的 32 位加密钥？生成后旧钥立即失效，"
                     "已配置的设备需换新钥。",
                     [[btn("✅ 确认生成", "bark:genkey:go"), btn("❌ 取消", "bark:cancel")]],
                     cfg=cfg)
    if action == "cancel":
        return bark_command(inp)
    if action == "cancel_input":
        r = bark_command(inp); r["calls"] = ["delete_prompts"]; r["pending"] = None
        return r
    if action == "test":
        res = d(inp.get("test_result"))
        ok = truthy(res.get("ok")) if "ok" in res else stage(inp) is None
        if ok:
            text = "✅ 测试推送已发送，请查看设备是否收到。"
        else:
            text = "❌ 测试推送失败：" + (s(or_val(res.get("error"), err_text(inp), default="请检查 Bark 配置。")))
        return reply(text, bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg)
    if action == "toggle":
        if not truthy(cfg.get("enabled")) and not bark_configured(cfg):
            return reply("还没配齐 Bark 地址与加密钥，先配置后再开启。",
                         bark_kb(False, False), cfg=cfg)
        cfg["enabled"] = not truthy(cfg.get("enabled"))
        if chat is not None: cfg["chat"] = chat
        if bark_save_error(inp):
            r = bark_command(inp); r["text"] = "❌ 保存失败：" + (err_text(inp) or "请稍后再试。")
            return r
        r = bark_command({**inp, "cfg": cfg}); r["calls"] = ["save"]
        return r
    return reply("参数错误，请重新打开菜单。", bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg)
def bark_url_input(inp):
    cfg = dict(bark_cfg(inp)); text = s(inp.get("text")).strip()
    if not (text.startswith("http://") or text.startswith("https://")):
        return reply("❌ 格式不正确：请发送 http:// 或 https:// 开头的 Bark 地址。",
                     bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg)
    cfg["url"] = text
    if inp.get("chat") is not None: cfg["chat"] = inp.get("chat")
    if bark_configured(cfg): cfg["configured"] = True
    if bark_save_error(inp):
        return reply("❌ 保存失败：" + (err_text(inp) or "请稍后再试。"),
                     bark_kb(truthy(cfg.get("enabled")), bark_configured(bark_cfg(inp))), cfg=bark_cfg(inp))
    return reply(f"✅ 已保存 Bark 地址：{mask_url(text)}",
                 bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg, calls=["save"])
def bark_key_input(inp):
    cfg = dict(bark_cfg(inp))
    n = parse_int(inp.get("text_len"), None)
    if n is None: n = len(s(inp.get("text")).strip())
    if n != 32:
        return reply("❌ 加密钥必须是 32 位，请重新发送。",
                     bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg)
    cfg["key_len"] = 32; cfg["key_present"] = True
    if inp.get("chat") is not None: cfg["chat"] = inp.get("chat")
    if bark_configured(cfg): cfg["configured"] = True
    if bark_save_error(inp):
        return reply("❌ 保存失败：" + (err_text(inp) or "请稍后再试。"),
                     bark_kb(truthy(cfg.get("enabled")), bark_configured(bark_cfg(inp))), cfg=bark_cfg(inp))
    return reply("✅ 已保存加密钥（32 位，不回显）。",
                 bark_kb(truthy(cfg.get("enabled")), bark_configured(cfg)), cfg=cfg, calls=["save"])

# ---- GFW ----
GFW_MARKS = {"healthy": "✅ 健康", "recovered": "♻️ 已恢复", "exhausted": "⛔ 已耗尽",
             "unknown": "❓ 未知", "error": "❌ 检查失败", "skipped": "⏭️ 已跳过"}
def gfw_enabled_map(cfg):
    e = d(cfg).get("enabled")
    return e if isinstance(e, dict) else {}
def gfw_configured(cfg):
    cfg = d(cfg)
    if "configured" in cfg: return truthy(cfg.get("configured"))
    return truthy(cfg.get("key_present")) or parse_int(cfg.get("key_len"), 0) > 0
def gfw_line(inp):
    cfg = d(inp.get("cfg")); inst = d(inp.get("instance"))
    entry = gfw_enabled_map(cfg).get(id_of(inst))
    if not truthy(entry) and not truthy(inst.get("gfw_enabled")):
        return {"ok": True, "text": ""}
    status = s(or_val(inst.get("gfw_status"), inst.get("status"), default="unknown"))
    mark = GFW_MARKS.get(status, status)
    detail = s(or_val(inst.get("gfw_detail"), inst.get("detail"), default=""))
    at = s(or_val(inst.get("gfw_at"), inst.get("checked_at"), inst.get("at"), default=""))
    text = f"• {name_of(inst)}：{mark}"
    if detail: text += f"（{detail}）"
    if at: text += f"，上次检查 {at[:16].replace('T', ' ')} UTC"
    return {"ok": True, "text": text}
def fmt_gfw(inp):
    cfg = d(inp.get("cfg")); instances = lst(inp.get("instances"))
    configured = gfw_configured(cfg)
    count = sum(1 for v in gfw_enabled_map(cfg).values() if truthy(v))
    lines = ["🌐 GFW 自动换 IP", "",
             f"Key：{'已配置（***）' if configured else '未设置'}",
             f"已开启实例：{count} 台",
             f"检查间隔：每 {GFW_INTERVAL_MIN} 分钟", ""]
    if not configured:
        lines.append("尚未配置 Key：先设置 Key 后才能开启自动检查与换 IP。")
    if not instances:
        lines.append("没有运行中的实例。")
    else:
        lines.append("点下面按钮开关每台实例的自动检查：")
        for inst in instances:
            line = gfw_line({"cfg": cfg, "instance": inst})["text"]
            if line: lines.append(line)
    return {"ok": True, "text": "\n".join(lines), "configured": configured, "count": count}
def running_instances(inp):
    return [i for i in lst(inp.get("instances")) if state_of(i).upper() == "RUNNING" and ip_of(i)]
def autoip_keyboard(cfg, running):
    enabled = gfw_enabled_map(cfg); rows = []
    for idx, inst in enumerate(running):
        on = truthy(enabled.get(id_of(inst))) or truthy(d(inst).get("gfw_enabled"))
        rows.append([btn(f"{'✅' if on else '⬜'} {name_of(inst)}", f"autoip:toggle:{idx}")])
    rows.append([btn("🔍 立即检查", "autoip:check"), btn("🔑 设置 Key", "autoip:key")])
    rows.append([btn("返回", "o:menu")])
    return rows
def autoip_handler(inp):
    if stage(inp):
        return reply(fmt_error(inp), back_kb())
    cfg = d(inp.get("cfg")); running = running_instances(inp)
    return reply(fmt_gfw({"cfg": cfg, "instances": running})["text"],
                 autoip_keyboard(cfg, running),
                 store={"instances": running, "cfg": cfg})
def gfw_notify_chat(inp):
    chat = or_val(inp.get("bark_chat"), inp.get("monitor_chat"), inp.get("daily_chat"))
    if chat is None:
        allowed = lst(inp.get("allowed"))
        chat = allowed[0] if allowed else None
    return {"ok": True, "chat": chat}
def gfw_thread(inp):
    results = lst(inp.get("results"))
    if not results:
        return {"ok": True, "text": "没有可检查的实例。", "notify": None, "lines": []}
    lines = []
    for r in results:
        r = d(r); name = s(or_val(r.get("name"), r.get("id"), default="?"))
        status = s(or_val(r.get("status"), default="unknown"))
        if status in ("healthy", "recovered"):
            line = f"• {name}：{GFW_MARKS[status]}"
            changes = lst(r.get("changes"))
            if changes: line += "，变更：" + "、".join(s(c) for c in changes)
            if s(r.get("ip")): line += f"，IP {s(r.get('ip'))}"
        elif status in GFW_MARKS:
            line = f"• {name}：{GFW_MARKS[status]}"
            if s(r.get("detail")): line += f"（{s(r.get('detail'))}）"
        else:
            line = f"• {name}：{status}"
            if s(r.get("detail")): line += f"（{s(r.get('detail'))}）"
        lines.append(line)
    body = "\n".join(lines)
    return {"ok": True, "text": body, "lines": lines,
            "notify": {"title": "🌐 GFW 检查完成", "body": body, "group": "gfw"}}
def gfw_callback(inp):
    cfg = dict(d(inp.get("cfg"))); parts = parts_of(inp.get("data"))
    action = parts[1] if len(parts) > 1 else ""
    configured = truthy(inp.get("configured")) if "configured" in inp else gfw_configured(cfg)
    running = running_instances(inp)
    if action == "key":
        return reply("请发送 GFW 检查的 Key（不会回显）。",
                     [[btn("❌ 取消", "autoip:cancel_input")]], pending={"kind": "gfw_key"})
    if action == "cancel_input":
        r = autoip_handler(inp); r["calls"] = ["delete_prompts"]; r["pending"] = None
        return r
    if action == "check":
        if not configured:
            return reply("还没配置 GFW 检查的 Key，先设置 Key 后再检查。",
                         autoip_keyboard(cfg, running), cfg=cfg)
        if not any(truthy(v) for v in gfw_enabled_map(cfg).values()):
            return reply("还没开启任何实例的 GFW 检查，先点开关开启。",
                         autoip_keyboard(cfg, running), cfg=cfg)
        calls = ["thread"] if inp.get("chat") is not None else []
        return reply("🔍 已开始检查，结果会推送通知。", autoip_keyboard(cfg, running),
                     cfg=cfg, calls=calls)
    if action == "toggle":
        idx = part_idx(parts, 2); inst = at(running, idx)
        if inst is None:
            return reply("列表已过期，请重新打开 GFW 自动换 IP。", back_kb(), cfg=cfg)
        enabled = dict(gfw_enabled_map(cfg)); iid = id_of(inst)
        enabled[iid] = not (truthy(enabled.get(iid)) or truthy(d(inst).get("gfw_enabled")))
        cfg["enabled"] = enabled
        cfg["profile"] = s(or_val(inp.get("profile"), cfg.get("profile"), default=""))
        cfg["region"] = s(or_val(inp.get("region"), cfg.get("region"), default=""))
        cfg["name"] = name_of(inst); cfg["ip"] = ip_of(inst)
        r = autoip_handler({**inp, "cfg": cfg}); r["cfg"] = cfg; r["calls"] = ["save"]
        return r
    return reply("参数错误，请重新打开菜单。", autoip_keyboard(cfg, running), cfg=cfg)
def gfw_key_input(inp):
    cfg = dict(d(inp.get("cfg"))); text = s(inp.get("text")).strip()
    valid = truthy(inp.get("valid")) if "valid" in inp else (len(text) >= 8 and not any(c.isspace() for c in text))
    if not valid:
        return reply("❌ Key 格式不正确：至少 8 位且不能含空白，请重新发送。",
                     autoip_keyboard(cfg, running_instances(inp)), cfg=cfg)
    cfg["key_present"] = True; cfg["configured"] = True
    masked = s(or_val(inp.get("masked"), default="***"))
    return reply(f"✅ 已保存 GFW Key（{masked}），每 {GFW_INTERVAL_MIN} 分钟自动检查。",
                 autoip_keyboard(cfg, running_instances(inp)), cfg=cfg, calls=["save"])
def gfw_job(inp):
    cfg = d(inp.get("cfg"))
    configured = truthy(inp.get("configured")) if "configured" in inp else gfw_configured(cfg)
    if not configured or not any(truthy(v) for v in gfw_enabled_map(cfg).values()):
        return {"ok": True, "action": "skip", "text": "", "calls": [], "logs": []}
    if inp.get("chat") is None:
        return {"ok": True, "action": "skip", "text": "", "calls": [],
                "logs": ["warning: GFW 检查无通知 chat，跳过"]}
    return {"ok": True, "action": "cycle", "text": "", "calls": ["cycle"],
            "notify": {"group": "gfw"}, "logs": []}

# ---- MFA ----
def mfa_handler(inp):
    dt = denied_text(inp)
    if dt: return reply(dt, back_kb("o:users"))
    if stage(inp): return reply(fmt_error(inp), back_kb("o:users"))
    devices = lst(inp.get("devices"))
    if not devices:
        return reply("没有任何 MFA TOTP 设备。", back_kb("o:users"))
    lines = [f"🔐 MFA TOTP 设备（{len(devices)} 个）：", ""]
    for dev in devices:
        dev = d(dev)
        lines.append(f"• {s(or_val(dev.get('user_name'), dev.get('name'), default='?'))}："
                     f"{s(or_val(dev.get('state'), default='?'))}"
                     + (f"，创建于 {s(dev.get('created'))[:10]}" if s(dev.get("created")) else ""))
    lines += ["", "⚠️ 删除 MFA 设备后，该用户将无法用 TOTP 登录，请确认。"]
    ids = ",".join(id_of(x) for x in devices)
    return reply("\n".join(lines),
                 [[btn("✅ 确认删除", f"confirm:delmfa:{ids}"), btn("❌ 取消", "x")]],
                 register={"kind": "delmfa", "target": ids})

# ---- batch ----
def selected_list(inp):
    sel = inp.get("selected")
    if isinstance(sel, dict): return sorted(parse_int(k, -1) for k in sel if truthy(sel[k]))
    return sorted({parse_int(x, -1) for x in lst(sel)})
def batch_text(inp):
    n = len(selected_list(inp))
    return {"ok": True, "count": n, "text": f"已选 {n} 台实例，点下面按钮批量操作。"}
def batch_keyboard(instances, selected):
    rows = []
    for idx, inst in enumerate(instances):
        mark = "☑️" if idx in selected else "☐"
        rows.append([btn(f"{mark} {name_of(inst)}", f"batch:toggle:{idx}")])
    rows.append([btn("下一步 ▶️", "batch:next")])
    rows.append([btn("返回", "o:menu")])
    return rows
def batch_handler(inp):
    if stage(inp): return reply(fmt_error(inp), back_kb())
    instances = lst(inp.get("instances"))
    if not instances:
        return reply("没有实例。", back_kb())
    return reply(batch_text({"selected": []})["text"], batch_keyboard(instances, []),
                 store={"instances": instances, "selected": []})
def batch_toggle(inp):
    instances = lst(inp.get("instances")); parts = parts_of(inp.get("data"))
    idx = part_idx(parts, 2); inst = at(instances, idx)
    calls = ["answer"] if truthy(inp.get("query")) else []
    if inst is None:
        return reply("该实例不存在，请重新打开批量操作。", back_kb(), calls=calls)
    selected = selected_list(inp)
    if idx in selected: selected.remove(idx)
    else: selected = sorted(selected + [idx])
    action = "edit" if truthy(d(inp.get("query")).get("message")) and not truthy(inp.get("edit_error")) else "reply"
    return reply(batch_text({"selected": selected})["text"],
                 batch_keyboard(instances, selected),
                 action=action, selected=selected, calls=calls,
                 store={"instances": instances, "selected": selected})
def resolve_selected(inp):
    instances = lst(inp.get("instances"))
    return [(i, instances[i]) for i in selected_list(inp) if 0 <= i < len(instances)]
def batch_next(inp):
    instances = lst(inp.get("instances"))
    if not selected_list(inp):
        return reply("请先选至少一台实例。", batch_keyboard(instances, []))
    chosen = resolve_selected(inp)
    if not chosen:
        return reply("所选实例已过期，请重新打开批量操作。", back_kb())
    names = "、".join(name_of(i) for _, i in chosen)
    rows = [[btn("▶️ 开机", "batch:action:start"), btn("⏸️ 关机", "batch:action:stop")],
            [btn("🔄 重启", "batch:action:restart"), btn("🗑️ 删除", "batch:action:terminate")],
            [btn("返回", "batch:back")]]
    return reply(f"已选 {len(chosen)} 台：{names}\n请选择批量动作：", rows,
                 selected=[i for i, _ in chosen])
def batch_action(inp):
    parts = parts_of(inp.get("data"))
    action = parts[2] if len(parts) > 2 else ""
    if action not in BATCH_VERBS:
        return reply("未知的批量动作，请重新选择。", back_kb())
    chosen = resolve_selected(inp)
    if not chosen:
        return reply("所选实例已过期，请重新打开批量操作。", back_kb())
    verb = BATCH_VERBS[action]
    names = "、".join(html_escape(name_of(i)) for _, i in chosen)
    ids = ",".join(sorted(id_of(i) for _, i in chosen))
    kind = "batchterminate" if action == "terminate" else "batch" + action
    warn = "\n⚠️ 删除不可恢复，请确认。" if action == "terminate" else ""
    return reply(f"确认批量{verb} {len(chosen)} 台实例：{names}？{warn}",
                 [[btn("✅ 确认", f"confirm:{kind}:{ids}"), btn("❌ 取消", "x")]],
                 register={"kind": kind, "target": ids},
                 pending={"kind": "batch_action", "action": action},
                 parse_mode="HTML")
def batch_result(inp):
    verb = s(or_val(inp.get("verb"), BATCH_VERBS.get(s(inp.get("action")), ""), default="操作"))
    result = d(inp.get("result"))
    succeeded = lst(result.get("succeeded")); failed = lst(result.get("failed"))
    lines = [f"批量{verb}完成：成功 {len(succeeded)} 台，失败 {len(failed)} 台。"]
    for item in succeeded:
        lines.append(f"✅ {name_of(item) if isinstance(item, dict) else s(item)}")
    for item in failed:
        if isinstance(item, dict):
            lines.append(f"❌ {name_of(item)}：{s(or_val(item.get('error'), default='?'))}")
        else:
            lines.append(f"❌ {s(item)}：?")
    return {"ok": True, "text": "\n".join(lines),
            "succeeded": len(succeeded), "failed": len(failed)}

# ---- rename / DD / console / reauth ----
def rename_handler(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return reply("请先选一台实例。", back_kb("o:instances"))
    idx = parse_int(inp.get("idx"), 0)
    return reply(f"当前实例名：{name_of(inst)}\n请发送新实例名。",
                 [[btn("❌ 取消", "x")]],
                 pending={"kind": "rename", "idx": idx})
def dd_start_handler(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return reply("该实例已不存在，请刷新列表。", back_kb("o:instances"))
    name = name_of(inst); st = stage(inp)
    if st == "protected":
        return reply(f"❌ 实例「{name}」是受保护实例（面板本机 / 哨兵），绝不能 DD。",
                     back_kb("o:instances"))
    if st == "conflict":
        return reply(f"❌ 实例「{name}」正在跑 DD/换 IP 任务，请等任务结束后再 DD。",
                     back_kb("o:instances"))
    if st:
        return reply(fmt_error(inp), back_kb("o:instances"))
    task = d(inp.get("task"))
    return reply(f"🚀 一键 DD 已开始：{name}（{state_of(inst, '?')}，{s(or_val(d(inst).get('shape'), default=''))}），"
                 "Debian 13，密码登录保持开启，IPv6 关闭。",
                 back_kb("o:instances"), task=task,
                 calls=["start_dd"], password_present=truthy(inp.get("password_present")))
def dd_prompt(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return reply("请先选一台实例。", back_kb("o:instances"))
    idx = parse_int(inp.get("idx"), 0)
    return reply(f"确认对实例「{name_of(inst)}」一键 DD 到 Debian 13？"
                 "系统盘会被重装，数据将丢失，密码登录保持开启，IPv6 关闭。",
                 [[btn("✅ 确认 DD", f"dd:go:{idx}"), btn("❌ 取消", "x")]])
def fmt_console(inp):
    name = s(or_val(inp.get("name"), default="?"))
    console = d(inp.get("console")); lang = s(or_val(inp.get("lang"), default="zh"))
    command = s(or_val(console.get("command"), console.get("connection"), default=""))
    lines = [f"🖥️ 控制台连接：{name}", ""]
    lines.append(command if command else
                 ("No console command available." if lang == "en" else "暂无控制台连接命令。"))
    if s(console.get("state")): lines.append(f"状态：{s(console.get('state'))}")
    if s(console.get("fingerprint")): lines.append(f"指纹：{s(console.get('fingerprint'))}")
    lines += ["", "提示：控制台连接有时效，过期后重新打开本页获取。" if lang != "en"
              else "Hint: console connections expire; reopen this page to refresh."]
    return {"ok": True, "text": "\n".join(lines)}
def console_handler(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return reply("请先选一台实例。", back_kb("o:instances"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb("o:instances"))
    return reply(fmt_console({"name": name_of(inst), "console": inp.get("console"),
                              "lang": inp.get("lang")})["text"],
                 back_kb("o:instances"))
def reauth_input(inp):
    pending = d(inp.get("pending"))
    action = s(pending.get("action"))
    if not pending or not action:
        return reply("确认已过期，请重新操作。", back_kb(), pending=None)
    ttl = parse_int(inp.get("ttl"), REAUTH_TTL) or REAUTH_TTL
    max_try = parse_int(inp.get("max_attempts"), REAUTH_MAX) or REAUTH_MAX
    now = parse_int(inp.get("now"), 0) or 0
    created = parse_int(pending.get("created"), 0) or 0
    if now - created > ttl:
        return reply("确认已超时，请重新操作。", back_kb(), pending=None)
    if not truthy(inp.get("hash_configured")):
        return reply("⚠️ 未配置管理员密码哈希，无法二次确认。",
                     back_kb(), pending=None, logs=["warning: reauth hash not configured"])
    idx = parse_int(pending.get("idx"), None)
    if idx is None:
        tail = action.rsplit(":", 1)[-1]
        idx = parse_int(tail, -1)
    if truthy(inp.get("valid")):
        return reply("✅ 已确认，正在执行。", back_kb(), pending=None,
                     confirm={"action": action, "idx": idx},
                     calls=["mark", "log", "confirm"])
    attempts = (parse_int(pending.get("attempts"), 0) or 0) + 1
    if attempts >= max_try:
        return reply(f"❌ 密码输错 {max_try} 次，已取消本次操作。",
                     back_kb(), pending=None, attempts=attempts,
                     logs=["warning: reauth failed"])
    new_pending = dict(pending); new_pending["attempts"] = attempts
    return reply(f"❌ 密码不正确，还可重试 {max_try - attempts} 次，请重新输入管理员密码。",
                 [[btn("❌ 取消", "x")]], pending=new_pending, attempts=attempts,
                 logs=["warning: reauth failed"])

OPS = {
    "bark_command": bark_command, "bark_callback": bark_callback,
    "bark_url_input": bark_url_input, "bark_key_input": bark_key_input,
    "gfw_line": gfw_line, "fmt_gfw": fmt_gfw, "autoip_handler": autoip_handler,
    "gfw_notify_chat": gfw_notify_chat, "gfw_thread": gfw_thread,
    "gfw_callback": gfw_callback, "gfw_key_input": gfw_key_input,
    "gfw_job": gfw_job, "mfa_handler": mfa_handler,
    "batch_text": batch_text, "batch_handler": batch_handler,
    "batch_toggle": batch_toggle, "batch_next": batch_next,
    "batch_action": batch_action, "batch_result": batch_result,
    "rename_handler": rename_handler, "dd_start_handler": dd_start_handler,
    "dd_prompt": dd_prompt, "console_handler": console_handler,
    "fmt_console": fmt_console, "reauth_input": reauth_input,
}

def dispatch(op, inp):
    return OPS[op](inp if isinstance(inp, dict) else {})
