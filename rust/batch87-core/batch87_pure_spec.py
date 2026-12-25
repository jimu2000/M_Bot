"""Batch87 pure spec: tgbot/handlers_extra middle1 (VERSION 3.52, zh).

Quota/traffic/watchdog/cost/cost-guard/inbox. Synthetic inputs only;
credentials only as presence flags; synthetic mail/code. Side effects
returned as markers (calls/logs/text/keyboard).
"""

def s(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        return f"{v:.1f}"
    return str(v)

def truthy(v):
    return bool(v)

def d(v):
    return v if isinstance(v, dict) else {}

def lst(v):
    return v if isinstance(v, list) else []

def or_val(*opts, default=None):
    for o in opts:
        if truthy(o):
            return o
    return default

def num(v, default=0.0):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return default
    return default

def parse_int(v, default=None):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            return default
    return default

def stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None

def err_text(inp, default=""):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=default))

def btn(text, data):
    return {"text": text, "callback_data": data}

def esc(v):
    return (s(v).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))

def fmt2(v):
    return f"{num(v):.2f}"

def profile_names(inp):
    out = []
    for p in lst(inp.get("profiles")):
        if isinstance(p, dict):
            n = or_val(p.get("name"), p.get("profile"), default="")
            if truthy(n):
                out.append(s(n))
        elif truthy(p):
            out.append(s(p))
    return out

def label_of(inp, profile):
    labels = d(inp.get("labels"))
    return s(or_val(labels.get(profile), default=profile))

def count_of(inp, profile):
    counts = inp.get("counts")
    if isinstance(counts, dict):
        return parse_int(counts.get(profile), 0)
    return 0

def quota_keyboard(inp):
    rows = []
    for p in profile_names(inp):
        rows.append([btn(f"{label_of(inp, p)}（{count_of(inp, p)} 区）",
                         f"q:acct:{p}")])
    rows.append([btn("返回", "o:menu")])
    return rows

def handle_quota(inp):
    return {"ok": True, "action": "choose_account", "answer": True,
            "text": "请选择账号查看配额：", "keyboard": quota_keyboard(inp),
            "calls": ["answer", "reply"]}

def show_quota(inp):
    profile = s(or_val(inp.get("profile"), default="DEFAULT"))
    cfg = d(inp.get("cfg"))
    home = s(or_val(cfg.get("region"), inp.get("home_region"),
                    default="ap-singapore-1"))
    region = s(or_val(inp.get("region"), default=home))
    multi = truthy(inp.get("multi"))
    rows = []
    if multi:
        rows.append([btn("返回区域列表", f"q:acct:{profile}")])
    rows.append([btn("返回账号列表", "q:list")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    if stage(inp) in ("value", "oci", "other"):
        return {"ok": False, "action": "show", "profile": profile,
                "region": region, "multi": multi,
                "text": f"❌ {err_text(inp, '查询配额失败')}",
                "keyboard": rows, "calls": ["summary"]}
    summary = inp.get("summary")
    label = label_of(inp, profile)
    head = label if region == home else f"{label} · {region}"
    if isinstance(summary, str) and summary:
        body = summary
    elif isinstance(summary, dict) and summary:
        body = "\n".join(f"{k}：{s(v)}" for k, v in summary.items())
    else:
        body = "暂无配额数据。"
    return {"ok": True, "action": "show", "profile": profile,
            "region": region, "multi": multi,
            "text": f"📊 配额（{head}）\n\n{body}", "keyboard": rows,
            "calls": ["summary"]}

def quota_account(inp):
    profile = s(or_val(inp.get("profile"), default=""))
    names = profile_names(inp)
    if names and profile not in names:
        return {"ok": False, "action": "no_account",
                "text": f"账号 {profile} 未配置。", "keyboard": quota_keyboard(inp),
                "calls": ["answer"]}
    regions = [r for r in lst(inp.get("regions"))]
    cfg = d(inp.get("cfg"))
    home = s(or_val(cfg.get("region"), inp.get("home_region"),
                    default="ap-singapore-1"))
    if not regions:
        out = show_quota({**inp, "profile": profile, "region": home,
                          "multi": False})
        out["calls"] = ["regions", "summary"]
        return out
    if len(regions) == 1:
        r = d(regions[0])
        code = s(or_val(r.get("code"), r.get("region"), r.get("key"),
                        default=home)) if isinstance(regions[0], dict) \
            else s(regions[0])
        out = show_quota({**inp, "profile": profile, "region": code,
                          "multi": False})
        out["calls"] = ["regions", "summary"]
        return out
    rows = []
    for r in regions:
        if isinstance(r, dict):
            code = s(or_val(r.get("code"), r.get("region"), r.get("key"),
                            default="?"))
            name = s(or_val(r.get("name"), r.get("label"), default=code))
        else:
            code = name = s(r)
        rows.append([btn(name, f"q:region:{profile}:{code}")])
    rows.append([btn("返回账号列表", "q:list")])
    return {"ok": True, "action": "choose_region", "profile": profile,
            "text": f"请选择 {label_of(inp, profile)} 的区域：",
            "keyboard": rows, "calls": ["regions"]}

def quota_region(inp):
    profile = s(or_val(inp.get("profile"), default=""))
    names = profile_names(inp)
    if names and profile not in names:
        return {"ok": False, "action": "no_account",
                "text": f"账号 {profile} 未配置。", "keyboard": quota_keyboard(inp),
                "calls": ["answer"]}
    return show_quota({**inp, "multi": True})

def quota_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    if action == "list":
        out = handle_quota(inp)
        out["calls"] = ["answer", "edit"]
        return out
    if action == "acct" and len(parts) == 3:
        return quota_account({**inp, "profile": parts[2]})
    if action == "region" and len(parts) == 4:
        return quota_region({**inp, "profile": parts[2], "region": parts[3]})
    return {"ok": False, "action": "invalid_op", "text": "无效的操作。",
            "keyboard": [[btn("返回", "q:list")]], "calls": ["answer"]}

# ---- traffic / watchdog ----

def fmt_traffic(inp):
    entries = lst(inp.get("entries"))
    if not entries:
        return {"ok": True, "text": "本月暂无流量数据。", "counted": 0,
                "total_rx": 0, "total_tx": 0}
    guard_label = s(inp.get("guard_label"))
    statuses = d(inp.get("guard_statuses"))
    lines = ["📶 本月流量："]
    if guard_label:
        lines.append(guard_label)
    counted = 0
    total_rx = 0.0
    total_tx = 0.0
    for i, e in enumerate(entries):
        e = d(e)
        lines.append("")
        name = s(or_val(e.get("name"), e.get("id"), default=f"实例{i + 1}"))
        ip = s(or_val(e.get("ip"), default="无公网 IP"))
        city = s(or_val(e.get("city"), default="unknown"))
        lines.append(f"• {name}（{ip} · {city}）")
        rx, tx = e.get("rx"), e.get("tx")
        if rx is not None and tx is not None:
            counted += 1
            total_rx += num(rx)
            total_tx += num(tx)
            lines.append(f"  入站 {fmt2(rx)} GB / 出站 {fmt2(tx)} GB"
                         f"（合计 {fmt2(num(rx) + num(tx))} GB）")
        else:
            lines.append(f"  暂无数据：{s(or_val(e.get('error'), default='unknown'))}")
        status = or_val(e.get("guard_status"), statuses.get(s(e.get("id"))),
                        e.get("auto_status"))
        if truthy(status):
            lines.append(f"  看门狗：{s(status)}")
        if truthy(e.get("auto")):
            lines.append("  自动停机保活：开")
        if truthy(e.get("ssh_port")):
            lines.append(f"  SSH 端口：{s(e.get('ssh_port'))}（已记录）")
        else:
            lines.append("  SSH 端口：未记录（使用默认端口探测）")
        if truthy(e.get("conflict")):
            lines.append("  ⚠️ 网络配置冲突，建议修复网络。")
        if truthy(e.get("installed")):
            lines.append("  vnstat 已自动安装。")
        if truthy(e.get("fresh")):
            lines.append("  数据刚刚刷新。")
    lines.append("")
    lines.append(f"合计（{counted} 台）：入站 {fmt2(total_rx)} GB / "
                 f"出站 {fmt2(total_tx)} GB")
    return {"ok": True, "text": "\n".join(lines).rstrip("\n"),
            "counted": counted,
            "total_rx": int(total_rx) if total_rx == int(total_rx) else total_rx,
            "total_tx": int(total_tx) if total_tx == int(total_tx) else total_tx}

def vnstat_missing(inp):
    text = s(inp.get("stderr")).lower()
    return {"ok": True, "missing": "vnstat" in text and "not found" in text}

def fetch_traffic(inp):
    instances = lst(inp.get("instances"))
    results = d(inp.get("results"))
    cities = d(inp.get("cities"))
    ports = d(inp.get("ports"))
    autos = d(inp.get("autos"))
    key_present = truthy(or_val(inp.get("guard_key_present"),
                                inp.get("key_present"), default=False))
    entries = []
    logs = []
    for inst in instances:
        inst = d(inst)
        if s(inst.get("state")) not in ("RUNNING", ""):
            continue
        iid = s(or_val(inst.get("id"), default=""))
        ip = or_val(inst.get("ip"), inst.get("public_ip"))
        entry = {"id": iid,
                 "name": s(or_val(inst.get("name"), default=iid)),
                 "ip": ip if truthy(ip) else None,
                 "city": or_val(inst.get("city"), cities.get(iid)),
                 "auto": truthy(or_val(inst.get("auto"), autos.get(iid),
                                       default=False)),
                 "ssh_port": or_val(inst.get("ssh_port"), ports.get(iid)),
                 "rx": None, "tx": None, "error": None,
                 "installed": False, "guard_status": inst.get("guard_status"),
                 "conflict": truthy(inst.get("conflict"))}
        host = or_val(inst.get("host"), inp.get("host"), ip)
        if not truthy(host):
            entry["error"] = "未配置 SSH 密钥" if not key_present else "无公网 IP"
            entries.append(entry)
            continue
        r = d(results.get(iid))
        if stage(inp) == "remote" or truthy(r.get("ssh_error")):
            entry["error"] = "SSH 连不上该实例"
            entries.append(entry)
            continue
        code = parse_int(r.get("code"), 0)
        if code != 0:
            missing = vnstat_missing({"stderr": r.get("stderr")})["missing"] \
                or truthy(r.get("missing"))
            if missing:
                if truthy(r.get("install_ok")):
                    entry["installed"] = True
                    retry = d(r.get("retry"))
                    if parse_int(retry.get("code"), 0) != 0:
                        entry["error"] = "vnstat 查询失败"
                    elif retry.get("rx") is None and retry.get("tx") is None:
                        entry["error"] = "vnstat 无本月数据"
                    else:
                        entry["rx"] = retry.get("rx")
                        entry["tx"] = retry.get("tx")
                else:
                    logs.append(f"vnstat 安装失败：{iid}")
                    entry["error"] = "vnstat 未安装，自动安装失败"
            else:
                entry["error"] = "vnstat 查询失败"
            entries.append(entry)
            continue
        if r.get("rx") is None and r.get("tx") is None:
            entry["error"] = "vnstat 无本月数据"
        else:
            entry["rx"] = r.get("rx")
            entry["tx"] = r.get("tx")
        entries.append(entry)
    return {"ok": True, "entries": entries, "logs": logs,
            "calls": ["list_instances", "fetch"]}

def traffic_keyboard(inp):
    entries = lst(inp.get("entries"))
    key_present = truthy(or_val(inp.get("guard_key_present"),
                                inp.get("key_present"), default=True))
    rows = []
    for i, e in enumerate(entries):
        e = d(e)
        if not truthy(e.get("ip")) or not key_present:
            continue
        name = s(or_val(e.get("name"), e.get("ip"), default=f"实例{i + 1}"))
        enabled = truthy(or_val(e.get("guard_enabled"), e.get("enabled"),
                                default=False))
        action = "关闭看门狗" if enabled else "开启看门狗"
        rows.append([btn(f"{action} · {name}", f"wd:toggle:{i}")])
        if truthy(e.get("conflict")):
            rows.append([btn(f"修复网络 · {name}", f"wd:fixnet:{i}")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    return {"ok": True, "keyboard": rows}

def handle_traffic(inp):
    if stage(inp) in ("value", "remote", "other"):
        return {"ok": False, "text": f"❌ {err_text(inp, '查询流量失败')}",
                "keyboard": [[btn("Oracle 菜单", "o:menu")]],
                "calls": ["fetch"]}
    entries = lst(inp.get("entries"))
    fmt = fmt_traffic(inp)
    return {"ok": True, "text": fmt["text"], "entries": entries,
            "keyboard": traffic_keyboard(inp)["keyboard"],
            "calls": ["fetch", "store", "reply"]}

WD_MESSAGES = {
    "installed": "看门狗已安装并开启",
    "upgraded": "看门狗已升级到自动识别端口版并开启",
    "enabled": "看门狗已重新开启",
    "already": "看门狗已经是开启状态",
    "repaired": "看门狗已修复并开启（定时任务/脚本已恢复）",
    "disabled": "看门狗已关闭（cron 已摘，熔断/限速已解除）",
    "already_off": "看门狗已经是关闭状态",
}

def watchdog_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    entries = lst(inp.get("entries"))
    idx = parse_int(parts[2], -1) if len(parts) == 3 else -1
    action = parts[1] if len(parts) == 3 else ""
    if action not in ("toggle", "fixnet") or idx is None \
            or idx < 0 or idx >= len(entries):
        return {"ok": False, "action": action or None,
                "text": "列表已过期，请重新打开菜单 19（本月流量）。",
                "calls": ["answer", "edit"]}
    entry = d(entries[idx])
    host = or_val(inp.get("host"), entry.get("host"), entry.get("ip"))
    if not truthy(host):
        return {"ok": False, "action": action,
                "text": "这台没有公网 IP 或未配置 SSH 密钥。",
                "alert": True, "calls": ["answer"]}
    name = s(or_val(entry.get("name"), entry.get("ip"), default="实例"))
    result = d(inp.get("result"))
    if action == "fixnet":
        if stage(inp) in ("watchdog", "remote", "value"):
            tail = err_text(inp, "修复失败")[-200:]
            done = f"❌ 修复失败：{tail}"
            ok = False
        elif parse_int(result.get("code"), 0) != 0:
            tail = s(or_val(result.get("err"), result.get("out"),
                            default=""))[-200:]
            done = f"❌ 修复失败：{tail}"
            ok = False
        else:
            done = f"✅ {name} 网络配置已修复。"
            ok = True
    else:
        enabled = truthy(or_val(entry.get("guard_enabled"),
                                entry.get("enabled"), default=False))
        if stage(inp) in ("watchdog", "remote", "value"):
            done = f"❌ {err_text(inp, '操作失败')}"
            ok = False
        else:
            act = s(or_val(result.get("action"),
                           default="disabled" if enabled else "installed"))
            done = WD_MESSAGES.get(act, "操作完成")
            if act in ("installed", "upgraded", "enabled") \
                    and result.get("test") is False:
                done += "（测试推送没发出去，请检查 Bark 配置）"
            ok = True
    fresh = inp.get("fresh")
    if truthy(inp.get("refresh_error")):
        text = done + "\n刷新失败，请重新打开菜单 19（本月流量）。"
        return {"ok": ok, "action": action, "text": text,
                "calls": ["answer", "edit", "remote", "refresh"]}
    if isinstance(fresh, list):
        text = done + "\n\n" + fmt_traffic({**inp, "entries": fresh})["text"]
        return {"ok": ok, "action": action, "text": text, "entries": fresh,
                "keyboard": traffic_keyboard({**inp, "entries": fresh})["keyboard"],
                "calls": ["answer", "edit", "remote", "store", "edit"]}
    return {"ok": ok, "action": action, "text": done,
            "calls": ["answer", "edit", "remote"]}

# ---- cost ----

def handle_cost(inp):
    results = lst(or_val(inp.get("results"), inp.get("entries"), default=[]))
    months = parse_int(inp.get("months"), 3)
    if not results and not profile_names(inp):
        text = "没有配置任何账号。"
    else:
        lines = [f"💰 近 {months} 个月总花费（{len(results)} 个账号）："]
        grand = 0.0
        currency = "SGD"
        for e in results:
            e = d(e)
            label = s(or_val(e.get("label"), e.get("profile"), default="?"))
            if e.get("total") is None:
                lines.append(f"• {label}：查询失败")
            else:
                currency = s(or_val(e.get("currency"), default=currency))
                grand += num(e.get("total"))
                lines.append(f"• {label}：{fmt2(e.get('total'))} {currency}")
        lines.append("")
        lines.append(f"合计：{fmt2(grand)} {currency}")
        text = "\n".join(lines)
    return {"ok": True, "text": text,
            "keyboard": [[btn("返回", "o:menu")]], "calls": ["usage", "reply"]}

def handle_monthly(inp):
    entries = lst(inp.get("entries"))
    month = s(or_val(inp.get("now_month"), inp.get("month"), default="本月"))
    for e in entries:
        if truthy(d(e).get("month")):
            month = s(d(e).get("month"))
            break
    if not entries and not profile_names(inp):
        text = "没有配置任何账号。"
    else:
        lines = [f"💰 本月消费（{month}，{len(entries)} 个账号）："]
        grand = 0.0
        currency = "SGD"
        for e in entries:
            e = d(e)
            label = s(or_val(e.get("label"), e.get("profile"), default="?"))
            if truthy(e.get("error")):
                lines.append(f"• {label}：查询失败")
                continue
            currency = s(or_val(e.get("currency"), default="SGD"))
            cost = num(e.get("cost"))
            grand += cost
            budget = num(e.get("budget"))
            status = ""
            if budget > 0:
                status = " ⚠️ 已超预算" if cost > budget else " ✅ 未超预算"
            lines.append(f"• {label}：{fmt2(cost)} {currency}"
                         f"（预算 {fmt2(budget)}）{status}")
            if lst(e.get("regions")):
                lines.append("  订阅区域：" + "、".join(
                    s(r) for r in lst(e.get("regions"))))
            if "invoices_available" in e and not truthy(e.get("invoices_available")):
                lines.append("  发票：暂无发票记录/不可用")
            for inv in lst(e.get("invoices")):
                inv = d(inv)
                unpaid = "⚠️ 未缴" if truthy(inv.get("unpaid")) else \
                    s(or_val(inv.get("status"), default="—"))
                lines.append(f"  发票 {s(or_val(inv.get('date'), default='?'))} "
                             f"{s(or_val(inv.get('number'), default='?'))}："
                             f"{fmt2(inv.get('amount'))} "
                             f"{s(or_val(inv.get('currency'), default=currency))} {unpaid}")
        lines.append("")
        lines.append(f"合计：{fmt2(grand)} {currency}")
        text = "\n".join(lines)
    return {"ok": True, "text": text,
            "keyboard": [[btn("返回", "o:menu")]], "calls": ["collect", "reply"]}

def cost_profiles(inp):
    displays = d(inp.get("displays"))
    out = []
    for p in profile_names(inp):
        out.append({"name": p,
                    "display": s(or_val(displays.get(p), default=p))})
    return {"ok": True, "profiles": out}

def fmt_cost_guard(inp):
    cfg = d(inp.get("cfg"))
    profiles = profile_names(inp)
    enabled = truthy(cfg.get("enabled"))
    lines = ["🛡️ 费用熔断：", "",
             f"状态：{'✅ 已启用' if enabled else '⬜ 未启用'}",
             f"检查间隔：{s(or_val(cfg.get('interval_hours'), cfg.get('interval'), default=1))} 小时",
             f"动作：{s(or_val(cfg.get('action_label'), cfg.get('action'), default='alert_stop'))}",
             f"范围：{s(or_val(cfg.get('scope'), default='paid_only'))}",
             f"停止方式：{s(or_val(cfg.get('stop_mode'), cfg.get('stop'), default='downscale_delete'))}",
             f"保护机最后处理：{'是' if truthy(or_val(cfg.get('protected_last'), default=True)) else '否'}",
             f"降配深度：{s(or_val(cfg.get('depth'), default='release'))}",
             f"释放保留 IP：{'是' if truthy(cfg.get('release_reserved')) else '否'}",
             f"删除孤儿启动盘：{'是' if truthy(cfg.get('delete_volumes')) else '否'}"]
    thresholds = d(cfg.get("thresholds"))
    for p in profiles:
        lines.append(f"• {label_of(inp, p)}：阈值 "
                     f"{fmt2(thresholds.get(p))} SGD")
    lines.append(f"受保护实例：{parse_int(inp.get('env_count'), 0)} 台")
    if truthy(cfg.get("last_checked")):
        lines.append("上次检查：" + s(cfg.get("last_checked"))[:19].replace("T", " "))
    lines.append("")
    lines.append("注：熔断先降配、仍超额才删除，保护机最后处理。")
    return {"ok": True, "text": "\n".join(lines)}

def cost_guard_keyboard(cfg):
    enabled = truthy(cfg.get("enabled"))
    return [[btn("关闭费用熔断" if enabled else "开启费用熔断", "cg:toggle")],
            [btn("立即检查", "cg:check")],
            [btn("返回", "o:menu")]]

def handle_cost_guard(inp):
    cfg = dict(d(inp.get("cfg")))
    calls = ["load"]
    if truthy(inp.get("chat")):
        cfg["chat"] = inp.get("chat")
        calls.append("save")
    calls.append("reply")
    return {"ok": True, "cfg": cfg, "text": fmt_cost_guard(inp)["text"],
            "keyboard": cost_guard_keyboard(cfg), "calls": calls}

CG_PRESETS = [0.5, 1.0, 2.0, 5.0, 10.0]

def cost_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    cfg = dict(d(inp.get("cfg")))
    profiles = profile_names(inp)
    def finish(text=None, confirm=None):
        out = {"ok": True, "action": action, "cfg": cfg,
               "text": text if text is not None else fmt_cost_guard(
                   {**inp, "cfg": cfg})["text"],
               "keyboard": cost_guard_keyboard(cfg), "calls": ["save", "handle"]}
        if confirm:
            out["confirm"] = confirm
            out["keyboard"] = [[btn("确认", confirm)], [btn("取消", "cg:menu")]]
            out["calls"] = ["handle"]
        return out
    def param_error():
        return {"ok": False, "action": action, "cfg": cfg,
                "text": "参数错误，请重新打开菜单。", "calls": ["answer"]}
    if stage(inp) == "value":
        return {"ok": False, "action": action, "cfg": cfg,
                "text": f"❌ {err_text(inp, '参数错误')}", "calls": ["answer"]}
    if action == "menu":
        return handle_cost_guard(inp)
    if action == "toggle":
        if truthy(cfg.get("enabled")):
            cfg["enabled"] = False
            return finish()
        return finish("开启费用熔断后，超额实例会被自动降配/删除，确认开启？",
                      confirm="cg:yes:enable")
    if action == "yes" and len(parts) == 3:
        what = parts[2]
        if what == "enable":
            cfg["enabled"] = True
            cfg["acknowledged"] = True
        elif what == "orderdelete":
            cfg["stop_mode"] = "delete"
        elif what == "protectedlast":
            cfg["protected_last"] = False
        elif what == "scope":
            cfg["scope"] = "include_free"
        elif what == "release":
            cfg["release_reserved"] = True
        elif what == "delvol":
            cfg["delete_volumes"] = True
        else:
            return param_error()
        return finish()
    if action == "interval":
        cur = num(or_val(cfg.get("interval_hours"), cfg.get("interval"),
                         default=1))
        cycle = [1, 3, 6, 12, 24]
        nxt = cycle[0]
        for v in cycle:
            if v > cur:
                nxt = v
                break
        cfg["interval_hours"] = nxt
        return finish()
    if action == "action":
        cfg["action"] = "stop" if s(cfg.get("action")) == "alert_only" \
            else "alert_only"
        return finish()
    if action == "order":
        cur = s(or_val(cfg.get("stop_mode"), cfg.get("stop"),
                       default="downscale_delete"))
        order = ["downscale", "downscale_delete", "delete"]
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order \
            else order[0]
        if nxt == "delete" and truthy(cfg.get("enabled")):
            return finish("改为直接删除后，超额实例会被直接删除，确认？",
                          confirm="cg:yes:orderdelete")
        cfg["stop_mode"] = nxt
        return finish()
    if action == "protectedlast":
        if truthy(or_val(cfg.get("protected_last"), default=True)):
            if truthy(cfg.get("enabled")):
                return finish("取消保护机最后处理后，保护机可能先被处理，确认？",
                              confirm="cg:yes:protectedlast")
            cfg["protected_last"] = False
        else:
            cfg["protected_last"] = True
        return finish()
    if action == "scope":
        if s(or_val(cfg.get("scope"), default="paid_only")) == "include_free":
            cfg["scope"] = "paid_only"
            return finish()
        return finish("范围改为含免费实例后，免费实例也可能被处理，确认？",
                      confirm="cg:yes:scope")
    if action in ("release", "delvol"):
        key = "release_reserved" if action == "release" else "delete_volumes"
        if truthy(cfg.get(key)):
            cfg[key] = False
            return finish()
        return finish("确认开启该清理选项？", confirm=f"cg:yes:{action}")
    if action == "threshold" and len(parts) == 3:
        idx = parse_int(parts[2], -1)
        if idx is None or idx < 0 or idx >= len(profiles):
            return param_error()
        thresholds = dict(d(cfg.get("thresholds")))
        cur = num(thresholds.get(profiles[idx]))
        nxt = CG_PRESETS[0]
        for v in CG_PRESETS:
            if v > cur:
                nxt = v
                break
        thresholds[profiles[idx]] = nxt
        cfg["thresholds"] = thresholds
        return finish()
    if action == "check":
        result = d(inp.get("check_result"))
        if not truthy(result.get("checked")):
            return finish("本次检查已跳过。")
        details = []
        for item in lst(result.get("details")):
            item = d(item)
            details.append(f"{s(or_val(item.get('label'), default='?'))} "
                           f"{fmt2(item.get('cost'))} "
                           f"{s(or_val(item.get('currency'), default='SGD'))}")
        done = f"检查完成（{parse_int(result.get('count'), len(details))} 个账号）"
        if details:
            done += "：" + "；".join(details)
        return finish(done)
    return param_error()

# ---- inbox ----

def inbox_keyboard(inp):
    enabled = truthy(inp.get("enabled"))
    return {"ok": True, "keyboard": [
        [btn("新建地址", "mb:new"), btn("查看邮件", "mb:mails")],
        [btn("我的地址", "mb:addrs"),
         btn("关闭通知" if enabled else "开启通知", "mb:toggle_notify")],
        [btn("Oracle 菜单", "o:menu")]]}

def inbox_back(inp):
    return {"ok": True, "keyboard": [[btn("返回收信邮箱", "mb:menu")],
                                     [btn("Oracle 菜单", "o:menu")]]}

def inbox_domains(inp):
    cfg = d(inp.get("cfg"))
    raw = or_val(inp.get("domains"), cfg.get("domains"), default=[])
    out = []
    if isinstance(raw, str):
        raw = raw.split(",")
    for item in lst(raw):
        v = s(item).strip()
        if v:
            out.append(v)
    return {"ok": True, "domains": out}

def inbox_items(inp):
    result = inp.get("result")
    keys = lst(inp.get("keys")) or ["results", "items", "data"]
    items = []
    if isinstance(result, list):
        items = result
    elif isinstance(result, dict):
        for k in keys:
            if isinstance(result.get(s(k)), list):
                items = result[s(k)]
                break
    return {"ok": True, "items": [i for i in items if isinstance(i, dict)]}

def inbox_address(inp):
    item = inp.get("item")
    if isinstance(item, str):
        return {"ok": True, "address": item}
    item = d(item)
    addr = or_val(item.get("address"), item.get("email"))
    if truthy(addr):
        return {"ok": True, "address": s(addr)}
    name = s(or_val(item.get("name"), default="?"))
    domain = s(item.get("domain"))
    return {"ok": True, "address": f"{name}@{domain}" if domain else name}

def inbox_id(inp):
    item = d(inp.get("item"))
    return {"ok": True, "id": or_val(item.get("id"),
                                     item.get("address_id"), default=None)}

def md_code(inp):
    text = s(inp.get("text")).replace("`", "").strip()
    return {"ok": True, "text": f"```\n{text}\n```" if text else ""}

def inbox_qr(inp):
    text = s(inp.get("text"))
    if not truthy(inp.get("message")) or not text:
        return {"ok": True, "sent": False, "calls": []}
    if stage(inp) == "qr":
        return {"ok": False, "sent": False,
                "logs": [f"二维码发送失败：{err_text(inp, 'qr error')}"],
                "calls": ["qr"]}
    return {"ok": True, "sent": True, "caption": s(inp.get("caption")),
            "calls": ["reply_photo"]}

def inbox_notify_chat(inp):
    chat = inp.get("chat")
    user = inp.get("user")
    allowed = lst(inp.get("allowed"))
    chat_id = chat.get("id") if isinstance(chat, dict) else chat
    chat_type = chat.get("type") if isinstance(chat, dict) else inp.get("type")
    cid = parse_int(chat_id)
    uid = parse_int(user)
    if cid is None or uid is None or chat_type != "private" or cid != uid:
        return {"ok": True, "chat": None}
    allowed_ids = [parse_int(a) for a in allowed]
    if allowed and cid not in allowed_ids:
        return {"ok": True, "chat": None}
    return {"ok": True, "chat": cid}

def private_chat(inp):
    chat = inp.get("chat")
    ctype = chat.get("type") if isinstance(chat, dict) else inp.get("type")
    return {"ok": True, "private": ctype == "private"}

def inbox_cfg(inp):
    return dict(d(inp.get("cfg")))

def handle_inbox(inp):
    if not truthy(or_val(inp.get("private"), default=True)):
        return {"ok": False, "action": "private_only",
                "text": "收信邮箱只能在私聊里使用。",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["reply"]}
    cfg = inbox_cfg(inp)
    calls = []
    logs = []
    if truthy(inp.get("notify_chat")):
        cfg["chat"] = inp.get("notify_chat")
        calls.append("update_chat")
        if truthy(inp.get("save_error")):
            logs.append("保存通知 chat 失败")
    configured = inp.get("configured")
    if configured is None:
        configured = truthy(cfg.get("configured")) or bool(inbox_domains(inp)["domains"])
    if stage(inp) in ("inbox", "value"):
        return {"ok": False, "action": "error", "cfg": cfg,
                "text": f"❌ {err_text(inp, '收信邮箱不可用')}",
                "keyboard": inbox_back(inp)["keyboard"], "logs": logs,
                "calls": calls + ["reply"]}
    if not truthy(configured):
        return {"ok": False, "action": "not_configured", "cfg": cfg,
                "text": "收信邮箱尚未配置，请先在面板里完成配置。",
                "keyboard": inbox_back(inp)["keyboard"], "logs": logs,
                "calls": calls + ["reply"]}
    domains = inbox_domains(inp)["domains"]
    enabled = truthy(or_val(cfg.get("notify_enabled"), cfg.get("enabled"),
                            inp.get("enabled"), default=False))
    lines = ["📬 收信邮箱", "",
             "域名：" + ("、".join(domains) if domains else "未配置"),
             f"新邮件通知：{'开' if enabled else '关'}", "",
             "注：验证码邮件会自动识别并推送。"]
    return {"ok": True, "action": "menu", "cfg": cfg, "domains": domains,
            "notify_enabled": enabled, "text": "\n".join(lines),
            "keyboard": inbox_keyboard({"enabled": enabled})["keyboard"],
            "logs": logs, "calls": calls + ["store", "reply"]}

def inbox_create(inp):
    if stage(inp) in ("inbox", "value"):
        return {"ok": False, "action": "create_failed",
                "text": f"❌ 创建地址失败：{err_text(inp, '未知错误')}",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["create"]}
    result = d(inp.get("result"))
    address = s(or_val(result.get("address"), inp.get("address"),
                       default=f"user@{s(or_val(inp.get('domain'), default='example.com'))}"))
    text = f"✅ 已创建地址：\n{md_code({'text': address})['text']}"
    return {"ok": True, "action": "created", "address": address,
            "text": text, "parse_mode": "Markdown",
            "keyboard": inbox_back(inp)["keyboard"],
            "qr": {"text": address, "caption": address},
            "calls": ["create", "reply", "qr"]}

def mail_code(mail):
    return s(or_val(mail.get("code"), mail.get("verification_code"),
                    default="")).strip()

def inbox_mails(inp):
    if stage(inp) in ("inbox", "value"):
        return {"ok": False, "action": "mails_failed",
                "text": f"❌ 查询邮件失败：{err_text(inp, '未知错误')}",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]}
    mails = [d(m) for m in lst(inp.get("mails"))][:10]
    if not mails:
        return {"ok": True, "action": "mails_empty", "text": "暂无邮件。",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]}
    lines = [f"📬 最近邮件（{len(mails)} 封）："]
    first_code = ""
    for m in mails:
        code = mail_code(m)
        if code and not first_code:
            first_code = code
        lines.append("")
        if code:
            lines.append(f"验证码：{esc(code)}")
            lines.append(md_code({"text": code})["text"])
        lines.append(f"来源：{esc(or_val(m.get('source'), m.get('from'), default='?'))}")
        lines.append(f"主题：{esc(or_val(m.get('subject'), default='（无主题）'))}")
        lines.append(f"地址：{esc(inbox_address({'item': m})['address'])}")
        if truthy(m.get("time")):
            lines.append("时间：" + s(m.get("time"))[:19].replace("T", " "))
        preview = s(m.get("preview")).strip()
        if preview and not code:
            lines.append(esc(preview[:200]))
    out = {"ok": True, "action": "mails", "text": "\n".join(lines),
           "parse_mode": "Markdown",
           "keyboard": inbox_back(inp)["keyboard"], "calls": ["list", "reply"]}
    if first_code:
        out["qr"] = {"text": first_code, "caption": first_code}
        out["calls"].append("qr")
    return out

def inbox_addrs(inp):
    if stage(inp) in ("inbox", "value"):
        return {"ok": False, "action": "addrs_failed",
                "text": f"❌ 查询地址失败：{err_text(inp, '未知错误')}",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["list"]}
    addresses = lst(inp.get("addresses"))[:20]
    if not addresses:
        return {"ok": True, "action": "addrs_empty", "addresses": [],
                "text": "暂无已创建地址。",
                "keyboard": inbox_back(inp)["keyboard"],
                "calls": ["list", "store"]}
    lines = [f"📧 我的地址（{len(addresses)} 个）：", ""]
    rows = []
    for i, item in enumerate(addresses):
        addr = inbox_address({"item": item})["address"]
        lines.append(f"• `{addr.replace('`', '')}`")
        rows.append([btn(f"删除 {addr}", f"mb:deladdr:{i}")])
    rows.append([btn("返回收信邮箱", "mb:menu")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    return {"ok": True, "action": "addrs", "addresses": addresses,
            "text": "\n".join(lines), "parse_mode": "Markdown",
            "keyboard": rows, "calls": ["list", "store", "reply"]}

def inbox_callback(inp):
    if not truthy(or_val(inp.get("private"), default=True)):
        return {"ok": False, "action": "private_only",
                "text": "收信邮箱只能在私聊里使用。",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]}
    data = s(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    cfg = inbox_cfg(inp)
    domains = inbox_domains(inp)["domains"]
    addresses = list(lst(inp.get("addresses")))
    if action == "menu":
        return handle_inbox(inp)
    if action == "new" and len(parts) == 2:
        configured = inp.get("configured")
        if configured is None:
            configured = True
        if not truthy(configured):
            return handle_inbox({**inp, "configured": False})
        if len(domains) > 1:
            rows = [[btn(dom, f"mb:new:{i}")] for i, dom in enumerate(domains)]
            rows.append([btn("返回收信邮箱", "mb:menu")])
            return {"ok": True, "action": "pick_domain", "domains": domains,
                    "text": "请选择域名：", "keyboard": rows,
                    "calls": ["store", "edit"]}
        return inbox_create({**inp, "domain": domains[0] if domains else None})
    if action == "new" and len(parts) == 3:
        idx = parse_int(parts[2], -1)
        if idx is None or idx < 0 or idx >= len(domains):
            return {"ok": False, "action": "param_error",
                    "text": "参数错误，请重新打开收信邮箱。",
                    "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]}
        return inbox_create({**inp, "domain": domains[idx]})
    if action == "mails":
        return inbox_mails(inp)
    if action == "addrs":
        return inbox_addrs(inp)
    if action in ("deladdr", "deladdr_yes") and len(parts) == 3:
        idx = parse_int(parts[2], -1)
        if idx is None or idx < 0 or idx >= len(addresses):
            return {"ok": False, "action": "addr_gone",
                    "text": "该地址已不存在，请刷新列表。",
                    "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]}
        addr = inbox_address({"item": addresses[idx]})["address"]
        if action == "deladdr":
            return {"ok": True, "action": "del_confirm", "address": addr,
                    "text": f"确认删除地址 {addr}？",
                    "keyboard": [[btn("确认删除", f"mb:deladdr_yes:{idx}")],
                                 [btn("取消", "mb:addrs")]],
                    "calls": ["edit"]}
        if stage(inp) in ("inbox", "value"):
            return {"ok": False, "action": "addr_delete_failed",
                    "text": f"❌ 删除地址失败：{err_text(inp, '未知错误')}",
                    "keyboard": inbox_back(inp)["keyboard"],
                    "calls": ["delete"]}
        removed = addresses.pop(idx)
        return {"ok": True, "action": "deleted", "address": addr,
                "removed_id": inbox_id({"item": removed})["id"],
                "addresses": addresses, "text": f"🗑️ 已删除地址 {addr}。",
                "keyboard": inbox_back(inp)["keyboard"],
                "calls": ["delete", "edit"]}
    if action == "toggle_notify":
        enabled = not truthy(or_val(cfg.get("notify_enabled"),
                                    cfg.get("enabled"), default=False))
        cfg["notify_enabled"] = enabled
        calls = ["update_enabled"]
        if enabled and truthy(inp.get("notify_chat")):
            cfg["chat"] = inp.get("notify_chat")
            calls.append("update_chat")
        out = handle_inbox({**inp, "cfg": cfg, "enabled": enabled})
        out["cfg"] = cfg
        out["calls"] = calls + out.get("calls", [])
        return out
    if stage(inp) in ("inbox", "value"):
        return {"ok": False, "action": "error",
                "text": f"❌ {err_text(inp, '收信邮箱不可用')}",
                "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]}
    return {"ok": False, "action": "param_error",
            "text": "参数错误，请重新打开收信邮箱。",
            "keyboard": inbox_back(inp)["keyboard"], "calls": ["answer"]}

def inbox_poll(inp):
    logs = []
    calls = []
    if truthy(inp.get("cfg_before_error")):
        logs.append("读取收信配置失败")
    if stage(inp) in ("inbox", "value") and truthy(inp.get("poll_error")):
        logs.append(f"收信轮询失败：{err_text(inp, '未知错误')}")
        return {"ok": False, "sent": 0, "logs": logs, "calls": ["poll"]}
    mails = [d(m) for m in lst(inp.get("mails"))]
    if not mails:
        return {"ok": True, "sent": 0, "logs": logs, "calls": ["poll"]}
    cfg = inbox_cfg(inp)
    if truthy(inp.get("cfg_error")):
        logs.append("读取收信配置失败")
        return {"ok": False, "sent": 0, "logs": logs, "calls": ["poll"]}
    if not truthy(or_val(cfg.get("notify_enabled"), cfg.get("enabled"),
                         inp.get("enabled"), default=False)):
        return {"ok": True, "sent": 0, "logs": logs, "calls": ["poll"]}
    chat = parse_int(or_val(inp.get("chat"), cfg.get("chat"),
                            d(inp.get("cfg_before")).get("chat")))
    allowed = [parse_int(a) for a in lst(inp.get("allowed"))]
    if chat is None or (allowed and chat not in allowed):
        logs.append("收信通知 chat 未授权，已跳过")
        return {"ok": True, "sent": 0, "logs": logs, "calls": ["poll"]}
    tg_results = d(inp.get("tg_results"))
    bark_results = d(inp.get("bark_results"))
    sent = 0
    advanced = []
    for m in mails:
        mid = m.get("id")
        code = mail_code(m)
        title = f"📬 新邮件：{inbox_address({'item': m})['address']}"
        if code:
            title += f"\n验证码：{code}"
        body_lines = [f"来源：{s(or_val(m.get('source'), m.get('from'), default='?'))}",
                      f"主题：{s(or_val(m.get('subject'), default='（无主题）'))}"]
        preview = s(m.get("preview")).strip()
        if preview and not code:
            body_lines.append(preview[:200])
        body = "\n".join(body_lines)
        tg_ok = tg_results.get(s(mid), True)
        bark_ok = bark_results.get(s(mid), True)
        calls.append("tg_send")
        if code:
            calls.append("tg_photo")
        calls.append("bark_send")
        if not truthy(tg_ok) and not truthy(bark_ok):
            logs.append(f"新邮件通知双通道失败：{s(mid)}")
            break
        sent += 1
        if parse_int(mid) is not None:
            if truthy(inp.get("advance_error")):
                logs.append("推进收信游标失败")
                break
            advanced.append(parse_int(mid))
            calls.append("advance")
    return {"ok": True, "sent": sent, "advanced": advanced,
            "logs": logs, "calls": ["poll"] + calls}

OPS = {
    "handle_quota": handle_quota,
    "quota_callback": quota_callback,
    "quota_account": quota_account,
    "quota_region": quota_region,
    "show_quota": show_quota,
    "fmt_traffic": fmt_traffic,
    "vnstat_missing": vnstat_missing,
    "fetch_traffic": fetch_traffic,
    "handle_traffic": handle_traffic,
    "traffic_keyboard": traffic_keyboard,
    "watchdog_callback": watchdog_callback,
    "handle_cost": handle_cost,
    "handle_monthly": handle_monthly,
    "cost_profiles": cost_profiles,
    "fmt_cost_guard": fmt_cost_guard,
    "handle_cost_guard": handle_cost_guard,
    "cost_callback": cost_callback,
    "inbox_keyboard": inbox_keyboard,
    "inbox_back": inbox_back,
    "inbox_domains": inbox_domains,
    "inbox_items": inbox_items,
    "inbox_address": inbox_address,
    "inbox_id": inbox_id,
    "md_code": md_code,
    "inbox_qr": inbox_qr,
    "inbox_notify_chat": inbox_notify_chat,
    "private_chat": private_chat,
    "handle_inbox": handle_inbox,
    "inbox_create": inbox_create,
    "inbox_mails": inbox_mails,
    "inbox_addrs": inbox_addrs,
    "inbox_callback": inbox_callback,
    "inbox_poll": inbox_poll,
}
