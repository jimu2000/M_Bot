"""Batch85 pure spec: tgbot/handlers_extra first (VERSION 3.52, zh).

Presets/usage/tenancy/users/work/regions/MFA/IP/volumes/backups/load/log/
keyboards. Synthetic inputs only; credentials only as presence flags (fake
password only, stripped on save). Side effects returned as markers.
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

def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def f2(v):
    return f"{num(v):.2f}"

def stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None

def unwrap(v):
    if isinstance(v, dict) and "data" in v:
        return v.get("data")
    return v

def tail4(v):
    v = s(v)
    return v[-4:] if len(v) > 4 else v

def chat_of(inp):
    m = d(inp.get("message"))
    return or_val(inp.get("chat"), m.get("chat"), d(m.get("chat")).get("id"))

def msg_id(inp):
    m = d(inp.get("message"))
    return or_val(inp.get("message_id"), m.get("message_id"), m.get("id"))

# --- panel / telegram helpers ---
def panel_region(inp):
    i = inp.get("id")
    region = None
    if isinstance(i, str) and "xxxxxxxx" not in i:
        parts = i.split(".")
        if len(parts) >= 4 and parts[0] == "ocid1" and parts[1] == "securitylist":
            region = parts[3]
    return {"ok": True, "region": region}

def panel_cli(inp):
    region = inp.get("region")
    cli = None
    if truthy(region):
        profs = inp.get("profiles")
        items = lst(profs)
        if isinstance(profs, dict):
            items = [{"profile": k, **d(v)} for k, v in profs.items()]
        for p in items:
            p = d(p)
            if p.get("region") == region:
                cli = {"profile": p.get("profile"), "region": region}
                break
    return {"ok": True, "cli": cli}

def unwrap_result(inp):
    return {"ok": True, "result": unwrap(inp.get("result"))}

def tg_reply(inp):
    return {"ok": True, "call": "reply", "chat": chat_of(inp),
            "text": inp.get("text"), "reply_markup": inp.get("markup"),
            "parse_mode": inp.get("parse_mode")}

def tg_edit_progress(inp):
    if not truthy(inp.get("message")) and msg_id(inp) is None:
        return {"ok": True, "edited": False}
    if stage(inp) == "edit":
        return {"ok": True, "edited": False, "debug": True}
    return {"ok": True, "edited": True, "chat": chat_of(inp),
            "message_id": msg_id(inp), "text": inp.get("text"),
            "reply_markup": None}

def tg_delete_msg(inp):
    if not truthy(inp.get("message")) and msg_id(inp) is None:
        return {"ok": True, "deleted": False}
    if stage(inp) == "delete":
        return {"ok": True, "deleted": False, "debug": True}
    return {"ok": True, "deleted": True, "chat": chat_of(inp),
            "message_id": msg_id(inp)}

def tg_delete_prompts(inp):
    prompts = lst(inp.get("prompts"))
    if stage(inp) == "delete":
        return {"ok": True, "deleted": 0, "prompts": prompts, "debug": True}
    return {"ok": True, "deleted": len(prompts), "prompts": []}

def tg_track_switch(inp):
    return {"ok": True, "tracked": True, "chat": chat_of(inp),
            "message_id": msg_id(inp), "kind": inp.get("kind")}

def tg_delete_switch(inp):
    if stage(inp) == "delete":
        return {"ok": True, "deleted": False, "debug": True}
    return {"ok": True, "deleted": truthy(inp.get("message")) or msg_id(inp) is not None,
            "chat": chat_of(inp), "message_id": msg_id(inp)}

def tg_duplicate_switch(inp):
    existing = lst(inp.get("existing"))
    dup = msg_id(inp) in existing if existing else bool(inp.get("duplicate"))
    return {"ok": True, "duplicate": dup, "message_id": msg_id(inp)}

def tg_switch_label(inp):
    labels = {"start": "开机", "stop": "关机", "restart": "重启",
              "terminate": "删除"}
    label = or_val(inp.get("label"), labels.get(s(inp.get("kind"))),
                   default="切换")
    return {"ok": True, "label": label}

def tg_show_menu(inp):
    return {"ok": True, "call": "show_menu", "chat": chat_of(inp),
            "text": or_val(inp.get("text"), default="主菜单"),
            "reply_markup": inp.get("markup")}

def tg_reply_prompt(inp):
    return {"ok": True, "call": "reply_prompt", "chat": chat_of(inp),
            "text": inp.get("text"), "tracked": True,
            "kind": inp.get("kind")}

def tg_callback_data(inp):
    data = ""
    if truthy(inp.get("query_present")) and isinstance(inp.get("data"), str):
        data = inp.get("data")
    return {"ok": True, "data": data}

# --- presets ---
DEFAULT_PRESETS_PATH = "presets.json"

def load_presets(inp):
    path = or_val(inp.get("path"), default=DEFAULT_PRESETS_PATH)
    if stage(inp) in ("os", "value"):
        return {"ok": True, "path": path, "presets": []}
    data = inp.get("data")
    return {"ok": True, "path": path,
            "presets": data if isinstance(data, list) else []}

def _clean_preset(inp):
    p = dict(d(inp.get("preset")))
    p.pop("root_password", None)
    p["saved_at"] = inp.get("now")
    return p

def save_preset(inp):
    path = or_val(inp.get("path"), default=DEFAULT_PRESETS_PATH)
    presets = list(lst(inp.get("presets")))
    presets.append(_clean_preset(inp))
    return {"ok": True, "path": path, "presets": presets,
            "atomic": True, "mode": 600}

def _idx(inp, presets):
    i = inp.get("idx")
    if isinstance(i, bool) or not isinstance(i, (int, float)):
        return None
    i = int(i)
    return i if 0 <= i < len(presets) else None

def update_preset(inp):
    path = or_val(inp.get("path"), default=DEFAULT_PRESETS_PATH)
    presets = list(lst(inp.get("presets")))
    i = _idx(inp, presets)
    if i is not None:
        presets[i] = _clean_preset(inp)
    return {"ok": True, "path": path, "presets": presets,
            "atomic": True, "mode": 600, "updated": i is not None}

def delete_preset(inp):
    path = or_val(inp.get("path"), default=DEFAULT_PRESETS_PATH)
    presets = list(lst(inp.get("presets")))
    i = _idx(inp, presets)
    if i is not None:
        del presets[i]
    return {"ok": True, "path": path, "presets": presets,
            "atomic": True, "mode": 600, "deleted": i is not None}

# --- usage / cost ---
def fmt_usage_monthly(inp):
    items = lst(inp.get("items"))
    months = inp.get("months")
    months = int(num(months, 3)) if is_num(months) else 3
    if not items:
        return {"ok": True, "text": f"近 {months} 个月没有用量记录。"}
    groups = {}
    for it in items:
        it = d(it)
        t = s(it.get("time"))
        month = t[:7] if len(t) >= 7 else "未知"
        g = groups.setdefault(month, {"amount": 0.0, "transfer": 0.0,
                                      "currency": None})
        g["amount"] += num(it.get("amount"))
        if "Data Transfer" in s(it.get("service")):
            g["transfer"] += num(it.get("quantity"))
        if g["currency"] is None and truthy(it.get("currency")):
            g["currency"] = it.get("currency")
    currencies = lst(inp.get("currencies"))
    lines = [f"📈 近 {months} 个月流量与费用：", ""]
    total = 0.0
    last_cur = None
    for month in sorted(groups):
        g = groups[month]
        cur = or_val(g["currency"], currencies[0] if currencies else None,
                     default="SGD")
        last_cur = cur
        total += g["amount"]
        lines.append(f"• {month}：费用 {f2(g['amount'])} {cur}，"
                     f"出站流量 {f2(g['transfer'])} GB")
    lines.append("")
    lines.append(f"合计：{f2(total)} {last_cur}")
    return {"ok": True, "text": "\n".join(lines)}

def fmt_usage_totals(inp):
    entries = lst(inp.get("entries"))
    months = inp.get("months")
    months = int(num(months, 3)) if is_num(months) else 3
    if not entries:
        return {"ok": True, "text": "没有配置任何账号。"}
    currencies = lst(inp.get("currencies"))
    lines = [f"💰 近 {months} 个月总花费（{len(entries)} 个账号）：", ""]
    grand = 0.0
    last_cur = None
    for e in entries:
        e = d(e)
        label = or_val(e.get("label"), e.get("profile"), default="?")
        if e.get("total") is None:
            lines.append(f"• {label}：查询失败")
            continue
        cur = or_val(e.get("currency"),
                     currencies[0] if currencies else None, default="SGD")
        last_cur = cur
        grand += num(e.get("total"))
        lines.append(f"• {label}：{f2(e.get('total'))} {cur}".rstrip())
    lines.append("")
    cur = or_val(last_cur, currencies[0] if currencies else None,
                 default="SGD")
    lines.append(f"合计：{f2(grand)} {cur}".rstrip())
    return {"ok": True, "text": "\n".join(lines)}

def fmt_monthly_costs(inp):
    entries = lst(inp.get("entries"))
    if not entries:
        return {"ok": True, "text": "没有配置任何账号。"}
    month = None
    for e in entries:
        if truthy(d(e).get("month")):
            month = d(e).get("month")
            break
    month = or_val(month, inp.get("now_month"), default="?")
    lines = [f"💰 本月消费（{month}，{len(entries)} 个账号）：", ""]
    grand = 0.0
    last_cur = None
    for e in entries:
        e = d(e)
        label = or_val(e.get("label"), e.get("profile"), default="?")
        if truthy(e.get("error")):
            lines.append(f"• {label}：查询失败")
            continue
        cur = or_val(e.get("currency"), default="SGD")
        last_cur = cur
        cost = num(e.get("cost"))
        grand += cost
        budget = e.get("budget")
        if budget is None:
            lines.append(f"• {label}：{f2(cost)} {cur}")
        else:
            over = cost > num(budget)
            status = " ⚠️ 已超预算" if over else " ✅ 未超预算"
            lines.append(f"• {label}：{f2(cost)} {cur}"
                         f"（预算 {f2(budget)}）{status}")
        regions = lst(e.get("regions"))
        if regions:
            lines.append("  订阅区域：" + "、".join(s(r) for r in regions))
        if "invoices_available" in e and not truthy(e.get("invoices_available")):
            lines.append("  发票：暂无发票记录/不可用")
        invoices = lst(e.get("invoices"))
        if invoices:
            lines.append("  发票：")
            for inv in invoices:
                inv = d(inv)
                unpaid = "⚠️ 未缴" if truthy(inv.get("unpaid")) else \
                    or_val(inv.get("status"), default="—")
                lines.append(f"  • {s(inv.get('date'))} {s(inv.get('number'))} "
                             f"{f2(inv.get('amount'))} "
                             f"{or_val(inv.get('currency'), cur)} {unpaid}")
    lines.append("")
    cur = or_val(last_cur, default="SGD")
    lines.append(f"合计：{f2(grand)} {cur}")
    return {"ok": True, "text": "\n".join(lines)}

# --- tenancy / users / work / regions ---
def get_tenancy(inp):
    data = unwrap(inp.get("result"))
    return {"ok": True, "compartment": inp.get("compartment"),
            "tenancy": data if isinstance(data, dict) else {}}

def fmt_tenancy(inp):
    data = inp.get("data")
    if not isinstance(data, dict) or not data:
        return {"ok": True, "text": "订阅信息：无法解析返回结果。"}
    lines = ["📄 订阅信息：", "",
             f"名称：{or_val(data.get('name'), default='?')}",
             f"Home 区域：{or_val(data.get('home_region'), data.get('home'), default='?')}"]
    if truthy(data.get("description")):
        lines.append(f"描述：{data.get('description')}")
    return {"ok": True, "text": "\n".join(lines)}

def fmt_tenancies(inp):
    entries = lst(inp.get("entries"))
    if not entries:
        return {"ok": True, "text": "没有配置任何账号。"}
    sections = [f"📄 订阅信息（{len(entries)} 个账号）："]
    for e in entries:
        e = d(e)
        label = or_val(e.get("label"), e.get("profile"), default="?")
        data = e.get("data")
        if not isinstance(data, dict) or not data:
            body = "查询失败。"
        else:
            body = fmt_tenancy({"data": data})["text"]
            body = "\n".join(body.split("\n")[2:])
        sections.append(f"{label}\n{body}")
    return {"ok": True, "text": "\n\n".join(sections)}

def _list_result(inp):
    data = unwrap(inp.get("result"))
    return data if isinstance(data, list) else []

def list_iam_users(inp):
    return {"ok": True, "compartment": inp.get("compartment"),
            "users": _list_result(inp)}

def fmt_user_list(inp):
    users = lst(inp.get("users"))
    if not users:
        return {"ok": True, "text": "该租户下没有 IAM 用户。"}
    return {"ok": True, "text": f"👥 云账户（{len(users)} 个用户）：\n\n"
            "点下面按钮查看详情或操作。"}

def user_button(inp):
    u = d(inp.get("user"))
    name = or_val(u.get("name"), default="?")
    state = or_val(u.get("state"), default="ACTIVE")
    if state == "ACTIVE":
        text = f"👤 {name}"
    elif state == "INACTIVE":
        text = f"👤 {name} · 已停用"
    else:
        text = f"👤 {name} · {state}"
    return {"ok": True, "text": text}

def fmt_emails(inp):
    emails = [s(d(u).get("email")) for u in lst(inp.get("users"))
              if truthy(d(u).get("email"))]
    if not emails:
        return {"ok": True, "text": "没有查到任何用户邮箱。"}
    lines = [f"📧 用户邮箱（{len(emails)} 个）：", ""]
    lines += [f"• {e}" for e in emails]
    return {"ok": True, "text": "\n".join(lines)}

def list_work_requests(inp):
    limit = inp.get("limit")
    limit = int(num(limit, 10)) if is_num(limit) else 10
    reqs = _list_result(inp)
    return {"ok": True, "compartment": inp.get("compartment"),
            "limit": limit, "requests": reqs[:limit] if limit >= 0 else []}

def fmt_work_requests(inp):
    reqs = lst(inp.get("requests"))
    if not reqs:
        return {"ok": True, "text": "最近没有工作请求记录。"}
    lines = ["🛠 最近工作请求：", ""]
    for r in reqs:
        r = d(r)
        status = or_val(r.get("status"), default="?")
        mark = "❌" if status == "FAILED" else "•"
        accepted = s(r.get("accepted"))[:19].replace("T", " ")
        lines.append(f"{mark} {or_val(r.get('op'), r.get('operation'), default='?')}"
                     f"：{status}（{accepted}）")
    return {"ok": True, "text": "\n".join(lines)}

def list_regions(inp):
    return {"ok": True, "compartment": inp.get("compartment"),
            "regions": _list_result(inp)}

def fmt_regions(inp):
    regions = lst(inp.get("regions"))
    if not regions:
        return {"ok": True, "text": "没有查到已订阅区域。"}
    lines = ["🌍 已订阅区域：", ""]
    for r in regions:
        r = d(r)
        name = or_val(r.get("name"), r.get("key"), default="?")
        home = "（Home 区域）" if truthy(r.get("home")) or \
            truthy(r.get("is_home")) else ""
        lines.append(f"• {name}{home}：{or_val(r.get('status'), default='?')}")
    return {"ok": True, "text": "\n".join(lines)}

def profile_regions(inp):
    cache = d(inp.get("cache"))
    at = inp.get("cache_at")
    now = inp.get("now")
    if cache and is_num(at) and is_num(now) and num(now) - num(at) < 3600:
        return {"ok": True, "regions": {k: list(lst(v)) for k, v in cache.items()},
                "cached": True, "cache_at": at}
    results = d(inp.get("results"))
    regions = {}
    for p in lst(inp.get("profiles")):
        name = s(d(p).get("profile")) if isinstance(p, dict) else s(p)
        if name in results and isinstance(results[name], list):
            regions[name] = list(results[name])
    return {"ok": True, "regions": regions, "cached": False,
            "cache_at": now}

def region_counts(inp):
    regions = inp.get("regions")
    if isinstance(regions, dict):
        return {"ok": True,
                "counts": {k: len(lst(v)) for k, v in regions.items()}}
    return {"ok": True, "counts": {"total": len(lst(regions))}}

def cached_display(inp):
    profile = inp.get("profile")
    cache = d(inp.get("cache"))
    regs = cache.get(s(profile)) if profile is not None else None
    if regs is not None:
        count = len(lst(regs))
        return {"ok": True, "count": count,
                "display": f"{s(profile)}（{count} 个区域）"}
    return {"ok": True, "count": None,
            "display": or_val(inp.get("display"), profile)}

def list_mfa_devices(inp):
    protected = [s(x) for x in lst(inp.get("protected"))]
    results = d(inp.get("results"))
    entries = []
    for u in lst(inp.get("users")):
        u = d(u)
        uid = u.get("id")
        if s(uid) in protected:
            continue
        for dev in lst(results.get(s(uid))):
            entries.append({"user_id": uid,
                            "name": or_val(u.get("name"), default="?"),
                            "device": dev})
    return {"ok": True, "compartment": inp.get("compartment"),
            "devices": entries}

def fmt_mfa(inp):
    devices = lst(inp.get("devices"))
    if not devices:
        return {"ok": True, "text": "没有任何 MFA TOTP 设备。"}
    lines = [f"🔐 MFA TOTP 设备（{len(devices)} 个）：", ""]
    for e in devices:
        e = d(e)
        dev = d(e.get("device")) if isinstance(e.get("device"), dict) else e
        user = or_val(e.get("name"), dev.get("user"), default="?")
        state = or_val(dev.get("state"), e.get("state"), default="?")
        created = s(or_val(dev.get("created"), e.get("created")))[:10]
        lines.append(f"• {user}：{state}（{created}）")
    return {"ok": True, "text": "\n".join(lines)}

# --- IP / volumes / backups ---
def fmt_ip(inp):
    lines = ["🌐 IP 管理：", "", "保留 IP：", ""]
    reserved = lst(inp.get("reserved"))
    if not reserved:
        lines.append("• 无保留 IP")
    for r in reserved:
        r = d(r)
        bound = "已绑定" if truthy(r.get("assigned")) or \
            truthy(r.get("bound")) else "未绑定"
        lines.append(f"• {or_val(r.get('addr'), r.get('ip'), default='?')}"
                     f"（{or_val(r.get('state'), default='?')}，{bound}）")
    lines += ["", "实例公网 IP：", ""]
    instances = lst(inp.get("instances"))
    if not instances:
        lines.append("• 无实例")
    for i in instances:
        i = d(i)
        lines.append(f"• {or_val(i.get('name'), default='?')}："
                     f"{or_val(i.get('addr'), i.get('ip'), default='无公网 IP')}")
    lines += ["", "换 IP：请在实例列表里选一台实例，点“换 IP”。"]
    return {"ok": True, "text": "\n".join(lines)}

VOLUME_TITLES = {"AVAILABLE": "可用", "TERMINATING": "终止中",
                 "TERMINATED": "已终止"}

def _ordered_volumes(inp):
    ordered = inp.get("ordered")
    if isinstance(ordered, list) and ordered and \
            all(isinstance(x, list) and len(x) == 2 for x in ordered):
        return [(s(k), lst(v)) for k, v in ordered]
    if isinstance(ordered, dict) and ordered:
        return [(k, lst(v)) for k, v in ordered.items()]
    groups = {}
    for v in lst(inp.get("volumes")):
        groups.setdefault(s(or_val(d(v).get("state"), default="?")),
                          []).append(v)
    order = ["AVAILABLE", "TERMINATING", "TERMINATED"]
    keys = [k for k in order if k in groups] + \
        [k for k in groups if k not in order]
    return [(k, groups[k]) for k in keys]

def fmt_volumes(inp):
    volumes = lst(inp.get("volumes"))
    ordered = _ordered_volumes(inp)
    if not volumes and not any(v for _, v in ordered):
        return {"ok": True, "text": "💾 启动盘：\n\n• 无启动盘"}
    counts = d(inp.get("counts"))
    total = inp.get("total")
    lines = ["💾 启动盘：", ""]
    for state, vols in ordered:
        if not vols:
            continue
        title = VOLUME_TITLES.get(state, state)
        count = counts.get(state, len(vols))
        suffix = ""
        if state == "AVAILABLE" and total is not None:
            suffix = f"，共 {s(total)}GB"
        lines.append(f"{title}（{s(count)} 块{suffix}）：")
        for v in vols:
            v = d(v)
            parts = [s(or_val(v.get("name"), default="?")),
                     f"{s(or_val(v.get('size'), v.get('size_gb'), default='?'))}GB",
                     s(or_val(v.get("state"), default="?"))]
            lines.append("• " + " · ".join(parts))
        lines.append("")
    orphans = lst(inp.get("orphans"))
    if orphans:
        gb = sum(num(d(o).get("size")) for o in orphans)
        gb_s = str(int(gb)) if gb == int(gb) else s(gb)
        lines.append(f"⚠️ 孤儿盘 {len(orphans)} 块（共 {gb_s}GB），"
                     "可清理释放额度。")
        lines.append("")
    lines.append("点下面按钮查看详情、扩容或删除。")
    return {"ok": True, "text": "\n".join(lines)}

def fmt_volume(inp):
    v = inp.get("volume")
    if not isinstance(v, dict) or not v:
        return {"ok": True, "text": "启动盘详情：无法解析返回结果。"}
    created = s(v.get("created"))[:19].replace("T", " ")
    lines = ["💾 启动盘详情：", "",
             f"名称：{or_val(v.get('name'), default='?')}",
             f"大小：{s(or_val(v.get('size'), v.get('size_gb'), default='?'))}GB",
             f"状态：{or_val(v.get('state'), default='?')}",
             f"可用域：{or_val(v.get('ad'), default='?')}",
             f"创建时间：{created}"]
    return {"ok": True, "text": "\n".join(lines)}

def backup_time(inp):
    v = s(inp.get("value"))
    text = v[:16].replace("T", " ") if v else "未知时间"
    return {"ok": True, "text": text}

def fmt_backups(inp):
    backups = lst(inp.get("backups"))
    count = inp.get("count")
    count = int(num(count)) if is_num(count) else len(backups)
    limit = inp.get("limit")
    limit = int(num(limit, 5)) if is_num(limit) else 5
    if truthy(inp.get("paid")):
        title = f"💾 启动盘备份（付费不限，共 {count} 个）："
    else:
        full = "，已满" if truthy(inp.get("full")) else ""
        title = f"💾 启动盘备份（免费 {count}/{limit} 个{full}）："
    lines = [title, ""]
    if not backups:
        lines.append("• 暂无备份")
    for b in backups:
        b = d(b)
        t = backup_time({"value": b.get("time")})["text"]
        lines.append(f"• {or_val(b.get('name'), default='?')}："
                     f"{s(or_val(b.get('size'), default='?'))}GB · "
                     f"{or_val(b.get('state'), default='?')} · {t}")
    lines += ["", "点下面按钮恢复（开一台新实例，原机不动）或删除。"]
    return {"ok": True, "text": "\n".join(lines)}

# --- load / log ---
def read_load(inp):
    if stage(inp):
        return {"ok": True, "load": [None, None, None],
                "mem_total_mb": None, "mem_avail_mb": None}
    parts = s(inp.get("load_text")).split()
    load = []
    for i in range(3):
        load.append(parts[i] if i < len(parts) else None)
    total = avail = None
    for line in s(inp.get("meminfo")).splitlines():
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        vals = rest.strip().split()
        if not vals:
            continue
        try:
            kb = int(float(vals[0]))
        except ValueError:
            continue
        if key.strip() == "MemTotal":
            total = kb // 1024
        elif key.strip() == "MemAvailable":
            avail = kb // 1024
    return {"ok": True, "load": load, "mem_total_mb": total,
            "mem_avail_mb": avail}

def fmt_load(inp):
    data = d(inp.get("data")) if isinstance(inp.get("data"), dict) else inp
    load = lst(data.get("load"))
    load_s = "、".join(s(x) for x in load if x is not None) or "?"
    total = data.get("mem_total_mb")
    avail = data.get("mem_avail_mb")
    if is_num(total) and is_num(avail):
        used = int(num(total)) - int(num(avail))
        mem = f"{used}/{int(num(total))} MB"
    else:
        mem = "?"
    return {"ok": True, "text": f"📊 系统负载：{load_s}\n内存已用：{mem}"}

def read_log_tail(inp):
    path = or_val(inp.get("path"), default="mbot.log")
    lines_n = inp.get("lines")
    lines_n = int(num(lines_n, 30)) if is_num(lines_n) else 30
    if stage(inp) == "os":
        return {"ok": True, "path": path, "text": None}
    text = s(inp.get("text"))
    lines = text.splitlines()
    tail = lines[-lines_n:] if lines_n > 0 else []
    return {"ok": True, "path": path, "text": "\n".join(tail)}

# --- keyboards ---
def btn(text, data):
    return {"text": text, "callback_data": data}

def resize_keyboard(inp):
    idx = inp.get("idx")
    rows = [[btn(f"{o} 核 / {m}GB", f"r:{o}:{m}:{s(idx)}")]
            for o, m in [(1, 6), (2, 12), (4, 24)]]
    rows.append([btn("取消", "x")])
    return {"ok": True, "rows": rows}

def volume_keyboard(inp):
    orphan_ids = [s(d(o).get("id")) for o in lst(inp.get("orphans"))]
    counts = d(inp.get("counts"))
    rows = []
    idx = 0
    flat = lst(inp.get("volumes"))
    for state, vols in _ordered_volumes(inp):
        if not vols:
            continue
        title = VOLUME_TITLES.get(state, state)
        count = counts.get(state, len(vols))
        rows.append([btn(f"{title}（{s(count)}）", "v:noop")])
        for v in vols:
            v = d(v)
            pos = flat.index(v) if v in flat else idx
            mark = "🗑️ " if s(v.get("id")) in orphan_ids else ""
            name = or_val(v.get("name"), tail4(v.get("id")))
            rows.append([btn(f"{mark}{name} "
                             f"{s(or_val(v.get('size'), default='?'))}GB",
                             f"v:detail:{pos}")])
            idx += 1
    rows.append([btn("备份", "bb:list"), btn("Oracle", "o:menu")])
    return {"ok": True, "rows": rows}

def volume_actions_keyboard(inp):
    idx = inp.get("idx")
    state = s(inp.get("state")).upper()
    if state in ("TERMINATED", "TERMINATING"):
        return {"ok": True, "rows": [[btn("返回", "o:volumes")]]}
    return {"ok": True, "rows": [
        [btn("扩容", f"v:resize:{s(idx)}"), btn("备份", f"v:backup:{s(idx)}")],
        [btn("删除", f"v:delete:{s(idx)}")],
        [btn("返回", "o:volumes")]]}

def backup_keyboard(inp):
    rows = []
    for i, b in enumerate(lst(inp.get("backups"))):
        b = d(b)
        name = or_val(b.get("name"), tail4(b.get("id")))
        row = []
        if s(b.get("state")).upper() == "AVAILABLE":
            row.append(btn(f"恢复 {name}", f"bb:restore:{i}"))
        row.append(btn(f"删除 {name}", f"bb:delete:{i}"))
        rows.append(row)
    rows.append([btn("多选删除", "bb:ms"), btn("缩容", "bb:shrink")])
    rows.append([btn("设为免费" if truthy(inp.get("paid")) else "设为付费",
                     "bb:paid")])
    rows.append([btn("返回", "o:volumes")])
    return {"ok": True, "rows": rows}

def backup_multi_keyboard(inp):
    prefix = or_val(inp.get("prefix"), default="bb")
    selected = [int(num(x)) for x in lst(inp.get("selected")) if is_num(x)]
    rows = []
    for i, b in enumerate(lst(inp.get("backups"))):
        b = d(b)
        mark = "☑️" if i in selected else "☐"
        name = or_val(b.get("name"), tail4(b.get("id")))
        rows.append([btn(f"{mark} {name}", f"{prefix}:mst:{i}")])
    if selected:
        rows.append([btn("删除所选", f"{prefix}:msdel")])
    rows.append([btn("退出多选", f"{prefix}:mscancel")])
    return {"ok": True, "rows": rows}

def volume_resize_keyboard(inp):
    idx = inp.get("idx")
    rows = [[btn(f"扩到 {size}GB", f"v:volsize:{s(idx)}:{size}")]
            for size in (100, 200)]
    rows.append([btn("取消", "x")])
    return {"ok": True, "rows": rows}

def fmt_boot_preset(inp):
    p = d(inp.get("preset"))
    spec = or_val(inp.get("spec_text"), p.get("spec"), default="?")
    lines = ["🚀 开机配置：", "", f"规格：{spec}",
             f"实例名：{or_val(p.get('display'), default='?')}"]
    models = lst(inp.get("models"))
    if s(p.get("shape")) == "E2" or "E2" in s(spec):
        if models:
            lines.append("目标 CPU：只留 " +
                         "/".join(s(m) for m in models) + "，其余释放")
        else:
            lines.append("目标 CPU：任意")
    else:
        lines.append("目标 CPU：任意")
    ok = truthy(inp.get("ok"))
    reason = s(inp.get("reason"))
    lines.append("")
    lines.append(f"配额预检：{'✅' if ok else '❌'} {reason}".rstrip())
    return {"ok": True, "text": "\n".join(lines)}

def handlers_extra_constants(inp):
    return {"ok": True,
            "presets": {
                "e2": {"shape": "VM.Standard.E2.1.Micro", "ocpus": 1,
                       "memory_gb": 1, "display": "AMD_YYYY-MM-DD"},
                "a1small": {"shape": "VM.Standard.A1.Flex", "ocpus": 1,
                            "memory_gb": 6, "display": "ARM_YYYY-MM-DD"},
                "a1full": {"shape": "VM.Standard.A1.Flex", "ocpus": 4,
                           "memory_gb": 24, "display": "ARM_YYYY-MM-DD"}},
            "log_lines": 30, "log_chars": 3500, "workflow_limit": 10,
            "resize_presets": [[1, 6], [2, 12], [4, 24]],
            "volume_targets": [100, 200],
            "reserved_name": "bot-reserved-ip",
            "batch_actions": {"start": "开机", "stop": "关机",
                              "restart": "重启", "terminate": "删除"},
            "severity": {"error": "❌", "warning": "⚠️", "info": "💡",
                         "ok": "✅"},
            "panel_port": 9527,
            "prompts": {"boot_name": "请输入实例名",
                        "boot_shape": "请选择规格",
                        "boot_confirm": "确认开机？"}}

OPS = {
    "panel_region": panel_region, "panel_cli": panel_cli,
    "unwrap_result": unwrap_result, "tg_reply": tg_reply,
    "tg_edit_progress": tg_edit_progress, "tg_delete_msg": tg_delete_msg,
    "tg_delete_prompts": tg_delete_prompts,
    "tg_track_switch": tg_track_switch,
    "tg_delete_switch": tg_delete_switch,
    "tg_duplicate_switch": tg_duplicate_switch,
    "tg_switch_label": tg_switch_label, "tg_show_menu": tg_show_menu,
    "tg_reply_prompt": tg_reply_prompt,
    "tg_callback_data": tg_callback_data, "load_presets": load_presets,
    "save_preset": save_preset, "update_preset": update_preset,
    "delete_preset": delete_preset,
    "fmt_usage_monthly": fmt_usage_monthly,
    "fmt_usage_totals": fmt_usage_totals,
    "fmt_monthly_costs": fmt_monthly_costs, "get_tenancy": get_tenancy,
    "fmt_tenancy": fmt_tenancy, "fmt_tenancies": fmt_tenancies,
    "list_iam_users": list_iam_users, "fmt_user_list": fmt_user_list,
    "user_button": user_button, "fmt_emails": fmt_emails,
    "list_work_requests": list_work_requests,
    "fmt_work_requests": fmt_work_requests, "list_regions": list_regions,
    "fmt_regions": fmt_regions, "profile_regions": profile_regions,
    "region_counts": region_counts, "cached_display": cached_display,
    "list_mfa_devices": list_mfa_devices, "fmt_mfa": fmt_mfa,
    "fmt_ip": fmt_ip, "fmt_volumes": fmt_volumes,
    "fmt_volume": fmt_volume, "backup_time": backup_time,
    "fmt_backups": fmt_backups, "read_load": read_load,
    "fmt_load": fmt_load, "read_log_tail": read_log_tail,
    "resize_keyboard": resize_keyboard,
    "volume_keyboard": volume_keyboard,
    "volume_actions_keyboard": volume_actions_keyboard,
    "backup_keyboard": backup_keyboard,
    "backup_multi_keyboard": backup_multi_keyboard,
    "volume_resize_keyboard": volume_resize_keyboard,
    "fmt_boot_preset": fmt_boot_preset,
    "handlers_extra_constants": handlers_extra_constants,
}
