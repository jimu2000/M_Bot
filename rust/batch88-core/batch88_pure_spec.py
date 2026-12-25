"""Batch88 pure spec: tgbot/handlers_extra middle2 (VERSION 3.52, zh).

Subscription/health/tasks/profiles/change-ip/IP/IPv6/resume/resize/
volumes/backups. Synthetic inputs only; credentials only as presence
flags. Side effects returned as markers (calls/logs/text/keyboard/store).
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

def back_kb(data="o:menu", text="返回"):
    return [[btn(text, data)]]

def fmt_error(inp):
    return "❌ " + (err_text(inp) or "操作失败，请稍后再试。")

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

def tail_idx(data):
    parts = s(data).split(":")
    return parse_int(parts[-1], -1) if parts else -1

def at(items, idx):
    items = lst(items)
    if isinstance(idx, int) and 0 <= idx < len(items):
        return items[idx]
    return None

def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"),
                    item.get("display-name"), default=default))

def state_of(item, default=""):
    item = d(item)
    return s(or_val(item.get("state"), item.get("lifecycle_state"),
                    item.get("lifecycle-state"), default=default))

def id_of(item):
    item = d(item)
    return s(or_val(item.get("id"), item.get("ocid"), default=""))

def size_of(item):
    item = d(item)
    return or_val(item.get("size"), item.get("size_in_gbs"),
                  item.get("size-in-gbs"), item.get("sizeInGBs"), default=0)

# --- subscription / health / tasks / profiles ---

def subscription_handler(inp):
    names = profile_names(inp)
    if not names:
        return {"ok": True, "action": "subscription",
                "text": "没有配置任何账号。", "keyboard": back_kb(),
                "calls": ["reply"]}
    results = d(inp.get("results"))
    sections = []
    for p in names:
        data = results.get(p)
        label = label_of(inp, p)
        if not isinstance(data, dict) or not data:
            sections.append(f"{label}\n查询失败。")
            continue
        body = [f"名称：{s(or_val(data.get('name'), default='?'))}",
                f"Home 区域：{s(or_val(data.get('home_region'), data.get('home-region'), default='?'))}"]
        if truthy(data.get("description")):
            body.append(f"描述：{s(data.get('description'))}")
        sections.append(label + "\n" + "\n".join(body))
    text = f"📄 订阅信息（{len(names)} 个账号）：\n\n" + "\n\n".join(sections)
    return {"ok": True, "action": "subscription", "text": text,
            "keyboard": back_kb(), "calls": ["reply"]}

def health_handler(inp):
    names = profile_names(inp)
    results = d(inp.get("results"))
    errors = d(inp.get("errors"))
    lines = ["🩺 健康检查：", ""]
    if not names:
        lines.append("没有配置任何账号。")
    for p in names:
        label = label_of(inp, p)
        err = or_val(errors.get(p),
                     d(results.get(p)).get("error") if isinstance(results.get(p), dict) else None)
        if truthy(err):
            lines.append(f"• {label}：❌ {s(err)}")
            continue
        data = d(results.get(p))
        insts = lst(data.get("instances"))
        if insts:
            total = len(insts)
            running = sum(1 for i in insts
                          if state_of(i).upper() == "RUNNING")
        else:
            total = parse_int(data.get("total"), count_of(inp, p))
            running = parse_int(data.get("running"), 0)
        lines.append(f"• {label}：共 {total} 台，运行中 {running} 台")
    return {"ok": True, "action": "health", "text": "\n".join(lines),
            "keyboard": back_kb(), "calls": ["reply"]}

FILTERS = ["running", "all", "done", "failed", "cancelled"]

def normalize_filter(v):
    v = s(v).strip().lower()
    return v if v in FILTERS else "running"

def task_filter(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    if len(parts) >= 3 and truthy(parts[2]):
        return {"ok": True, "filter": normalize_filter(parts[2])}
    return {"ok": True,
            "filter": normalize_filter(or_val(inp.get("filter"),
                                              default="running"))}

def task_matches(task, flt):
    st = s(d(task).get("status")).lower()
    if flt == "all":
        return True
    if flt == "running":
        return st in ("pending", "running")
    if flt == "done":
        return st in ("done", "completed", "success")
    if flt == "failed":
        return st in ("failed", "error")
    return st in ("cancelled", "canceled")

def handle_tasks(inp):
    flt = task_filter(inp)["filter"]
    tasks = lst(or_val(inp.get("all"), inp.get("tasks"), default=[]))
    shown = [t for t in tasks if task_matches(t, flt)]
    lines = [f"📋 任务（{flt}）：", ""]
    if not shown:
        lines.append("暂无任务。")
    for t in shown:
        t = d(t)
        label = s(or_val(t.get("label"), t.get("detail"), t.get("id"),
                         default="?"))
        lines.append(f"• {label}：{s(or_val(t.get('status'), default='?'))}")
    rows = [[btn(f, f"t:filter:{f}") for f in FILTERS]]
    for t in shown:
        t = d(t)
        if task_matches(t, "running") and truthy(t.get("id")):
            rows.append([btn(f"取消 {s(or_val(t.get('label'), t.get('id')))}",
                             f"t:cancel:{s(t.get('id'))}")])
    rows.append([btn("返回", "o:menu")])
    return {"ok": True, "action": "tasks", "filter": flt,
            "text": "\n".join(lines), "keyboard": rows,
            "tasks": shown, "calls": ["reply"]}

def task_filter_callback(inp):
    out = handle_tasks(inp)
    out["calls"] = ["answer", "reply"]
    return out

def task_cancel_callback(inp):
    data = s(inp.get("data"))
    tid = data.split(":")[-1] if data else ""
    task = d(inp.get("task"))
    kind = s(or_val(task.get("kind"), default=""))
    label = s(or_val(task.get("label"), default=tid))
    if truthy(inp.get("cancelled")):
        if kind == "change-ip" and truthy(inp.get("progress")):
            return {"ok": True, "action": "silent", "id": tid,
                    "label": label, "text": "", "calls": ["answer"]}
        return {"ok": True, "action": "cancelled", "id": tid,
                "label": label, "text": "任务已取消。",
                "calls": ["answer", "edit"]}
    if kind == "change-ip":
        return {"ok": True, "action": "not_running", "id": tid,
                "label": label, "text": "该换 IP 任务未在运行。",
                "calls": ["answer"]}
    return {"ok": True, "action": "cancel_failed", "id": tid,
            "label": label, "text": "取消任务失败。", "calls": ["answer"]}

def profiles_keyboard(inp, current):
    rows = []
    for p in profile_names(inp):
        mark = "✅ " if p == current else ""
        rows.append([btn(f"{mark}{label_of(inp, p)}（{count_of(inp, p)} 区）",
                         f"p:switch:{p}")])
    rows.append([btn("返回", "o:menu")])
    return rows

def handle_profiles(inp):
    logs = []
    if truthy(inp.get("reload_error")):
        logs.append(f"warning: {s(inp.get('reload_error'))}")
    current = s(or_val(inp.get("current"), inp.get("current_profile"),
                       default="DEFAULT"))
    region = s(or_val(inp.get("current_region"), inp.get("region"),
                      default=""))
    home = s(or_val(inp.get("home"), inp.get("home_region"), default=""))
    label = label_of(inp, current)
    text = f"👤 当前账号：{label}"
    if region and home and region != home:
        text += f"（区域 {region}）"
    elif region:
        text += f"（{region}）"
    text += "\n请选择要切换的账号："
    calls = []
    if truthy(inp.get("chat")):
        calls.append("delete_switch")
    if truthy(inp.get("query")):
        calls.append("answer")
        calls.append("reply" if truthy(inp.get("edit_error")) else "edit")
    else:
        calls.append("reply")
    calls.append("track")
    return {"ok": True, "action": "profiles", "current": current,
            "text": text, "keyboard": profiles_keyboard(inp, current),
            "calls": calls, "logs": logs}

def region_list(inp):
    out = []
    for r in lst(inp.get("regions")):
        if isinstance(r, dict):
            code = s(or_val(r.get("code"), r.get("region"), r.get("name"),
                            default=""))
            name = s(or_val(r.get("name"), default=code))
        else:
            code = s(r)
            name = code
        if code:
            out.append({"code": code, "name": name})
    return out

def switched_result(inp, profile, region, home=""):
    label = label_of(inp, profile)
    if home and region == home:
        text = f"✅ 已切换到 {label}（Home 区域 {region}）"
    elif region:
        text = f"✅ 已切换到 {label}（区域 {region}）"
    else:
        text = f"✅ 已切换到 {label}"
    return {"ok": True, "action": "switched", "profile": profile,
            "region": region or None, "text": text,
            "keyboard": profiles_keyboard(inp, profile),
            "calls": ["answer", "edit", "track"]}

def profile_callback(inp):
    if truthy(inp.get("duplicate")):
        return {"ok": True, "action": "duplicate", "text": "",
                "calls": ["answer"]}
    data = s(inp.get("data"))
    name = data.split(":")[-1] if ":" in data else data
    name = name.strip()
    if stage(inp) == "value" or truthy(inp.get("config_error")):
        return {"ok": True, "action": "switch_failed", "profile": name,
                "text": "❌ 切换失败：" + (err_text(inp) or "配置错误"),
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    regions = region_list(inp)
    if len(regions) > 1:
        current_profile = s(or_val(inp.get("current_profile"),
                                   inp.get("current"), default=""))
        current_region = s(or_val(inp.get("current_region"), default=""))
        rows = []
        for r in regions:
            mark = "✅ " if (name == current_profile
                             and r["code"] == current_region) else ""
            rows.append([btn(f"{mark}{r['name']}",
                             f"p:region:{name}:{r['code']}")])
        rows.append([btn("返回", "o:profiles")])
        calls = ["answer",
                 "reply" if truthy(inp.get("edit_error")) else "edit",
                 "track"]
        return {"ok": True, "action": "choose_region", "profile": name,
                "text": f"请选择 {label_of(inp, name)} 的区域：",
                "keyboard": rows, "calls": calls}
    if truthy(inp.get("set_error")):
        return {"ok": True, "action": "switch_failed", "profile": name,
                "text": "❌ 切换失败：" + s(inp.get("set_error")),
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    region = regions[0]["code"] if regions else s(or_val(inp.get("region"),
                                                         default=""))
    return switched_result(inp, name, region,
                           s(or_val(inp.get("home"), default="")))

def profile_region_callback(inp):
    if truthy(inp.get("duplicate")):
        return {"ok": True, "action": "duplicate", "text": "",
                "calls": ["answer"]}
    parts = s(inp.get("data")).split(":")
    if len(parts) != 3:
        return {"ok": True, "action": "invalid_region",
                "text": "区域参数无效，请重新选择。", "keyboard": back_kb(),
                "calls": ["answer", "reply"]}
    profile, region = parts[1], parts[2]
    codes = [r["code"] for r in region_list(inp)]
    if codes and region not in codes:
        return {"ok": True, "action": "region_not_subscribed",
                "profile": profile, "region": region,
                "text": "该区域尚未订阅，请重新选择。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    if truthy(inp.get("set_error")):
        return {"ok": True, "action": "switch_failed", "profile": profile,
                "region": region,
                "text": "❌ 切换失败：" + s(inp.get("set_error")),
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    home = s(or_val(inp.get("home"), inp.get("home_region"), default=""))
    return switched_result(inp, profile, region, home)

# --- change-ip / IP / IPv6 ---

def ip_ranges_path(inp):
    root = s(inp.get("root")).rstrip("/")
    path = (root + "/" if root else "") + "web/data/oci_ip_ranges.json"
    return {"ok": True, "path": path}

def oci_segments(inp):
    region = or_val(inp.get("region"), default=None)
    if stage(inp) == "value":
        return {"ok": True, "region": None, "segments": []}
    if stage(inp) in ("other", "toggle"):
        return {"ok": True, "region": region, "segments": []}
    segs = sorted(s(x) for x in lst(inp.get("segments")) if truthy(x))
    return {"ok": True, "region": region, "segments": segs}

def changeip_keyboard(inp):
    idx = parse_int(inp.get("idx"), 0)
    rows = [[btn("✅ 确认换 IP", f"cip:go:{idx}")]]
    for n, seg in enumerate(lst(inp.get("segments"))[:10]):
        rows.append([btn(f"🎯 {s(seg)}", f"cip:{n}")])
    rows.append([btn("取消", "x")])
    return {"ok": True, "keyboard": rows}

def valid_ip_prefix(inp):
    prefix = s(inp.get("prefix")).strip()
    valid = False
    if prefix and ":" not in prefix:
        if "/" in prefix:
            addr, _, bits = prefix.partition("/")
            parts = addr.split(".")
            b = parse_int(bits, -1)
            valid = (len(parts) == 4 and 0 <= b <= 32 and all(
                p.isdigit() and 0 <= int(p) <= 255 for p in parts))
        else:
            core = prefix[:-1] if prefix.endswith(".") else prefix
            parts = core.split(".")
            valid = (1 <= len(parts) <= 4 and all(
                p.isdigit() and 0 <= int(p) <= 255 for p in parts))
    if valid and truthy(inp.get("core_error")):
        valid = False
    return {"ok": True, "prefix": prefix or None, "valid": valid}

def changeip_prompt(inp):
    idx = parse_int(inp.get("idx"), 0)
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        inst = at(inp.get("instances"), idx)
    if not isinstance(inst, dict):
        return {"ok": True, "action": "pick_first",
                "text": "请先选择一台实例。", "keyboard": back_kb(),
                "pending": None, "store": None, "calls": ["reply"]}
    ip = or_val(inp.get("current_ip"), inst.get("ip"),
                inst.get("public_ip"), default=None)
    if stage(inp):
        ip = None
    segments = [s(x) for x in lst(inp.get("segments"))[:10]]
    region = s(or_val(inp.get("region"), default=""))
    text = (f"确认换 IP？\n实例：{name_of(inst)}\n"
            f"当前 IP：{s(ip) if ip else '无公网 IP'}\n"
            "请输入目标网段前缀（如 203.0.113.），或点下面网段；"
            "直接确认则随机换。")
    if segments:
        text += f"\n（{region or '?'} 常见网段见下）"
    return {"ok": True, "action": "prompt", "idx": idx, "text": text,
            "keyboard": changeip_keyboard({"idx": idx,
                                           "segments": segments})["keyboard"],
            "pending": {"idx": idx, "input": "changeip_prefix"},
            "store": segments if segments else None,
            "calls": ["reply"]}

def changeip_segment(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    n = parse_int(parts[1], -1) if len(parts) == 2 else -1
    segments = lst(or_val(inp.get("segments"),
                          d(inp.get("draft")).get("segments"), default=[]))
    seg = at(segments, n)
    if seg is None:
        return {"ok": True, "action": "segment_expired",
                "text": "网段已过期，请重新打开。", "keyboard": back_kb(),
                "pending": None, "calls": ["answer", "reply"]}
    draft = d(inp.get("draft"))
    idx = parse_int(or_val(inp.get("idx"), draft.get("idx")), 0)
    retries = parse_int(or_val(inp.get("retries"), draft.get("retries")), 10)
    return {"ok": True, "action": "segment", "prefix": s(seg),
            "text": f"已选网段 {s(seg)}，请输入重试次数（默认 10，最大 200），或直接确认。",
            "keyboard": [[btn("✅ 确认换 IP", f"cip:go:{idx}")],
                         [btn("取消", "x")]],
            "pending": {"idx": idx, "input": "changeip_retries",
                        "prefix": s(seg), "retries": retries},
            "calls": ["answer", "reply"]}

def fmt_ip_text(reserved, instances, ips):
    lines = ["🌐 IP 管理：", "", "保留 IP："]
    if not reserved:
        lines.append("• 无保留 IP")
    for r in reserved:
        r = d(r)
        addr = s(or_val(r.get("address"), r.get("ip"), default="?"))
        state = s(or_val(r.get("state"), r.get("lifecycle_state"),
                         default="?"))
        bound = truthy(or_val(r.get("bound"), r.get("assigned"),
                              r.get("instance_id"), default=False))
        lines.append(f"• {addr}（{state}，{'已绑定' if bound else '未绑定'}）")
    lines += ["", "实例公网 IP："]
    running = [i for i in instances if state_of(i).upper() == "RUNNING"]
    if not running:
        lines.append("• 无实例")
    for i in running:
        i = d(i)
        addr = or_val(i.get("ip"), i.get("public_ip"), ips.get(id_of(i)),
                      default=None)
        lines.append(f"• {name_of(i)}：{s(addr) if addr else '无公网 IP'}")
    lines += ["", "换 IP：请在实例列表里选一台实例，点“换 IP”。"]
    return "\n".join(lines)

def handle_ip(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "store": [], "calls": ["reply"]}
    reserved = lst(inp.get("reserved"))
    instances = lst(inp.get("instances"))
    ips = d(inp.get("ips"))
    deletable = [r for r in reserved
                 if state_of(r).upper() == "AVAILABLE"
                 and not truthy(or_val(d(r).get("bound"),
                                       d(r).get("assigned"),
                                       d(r).get("instance_id"),
                                       default=False))]
    rows = [[btn("➕ 创建保留 IP", "ip_create")]]
    for n, r in enumerate(deletable):
        addr = s(or_val(d(r).get("address"), d(r).get("ip"), default="?"))
        rows.append([btn(f"🗑️ 删除 {addr}", f"ip_delete:{n}")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    return {"ok": True, "action": "ip",
            "text": fmt_ip_text(reserved, instances, ips),
            "keyboard": rows, "store": deletable, "calls": ["reply"]}

def ip_create(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb("ip:list"), "calls": ["reply"]}
    result = d(inp.get("result"))
    ip = s(or_val(result.get("ip"), result.get("address"),
                  inp.get("ip"), default="?"))
    return {"ok": True, "action": "created", "ip": ip,
            "text": f"✅ 已创建保留 IP：{ip}\n⚠️ 保留 IP 是计费资源，不用了请及时删除。",
            "keyboard": back_kb("ip:list"),
            "calls": ["create_reserved_ip", "reply"]}

def confirm_result(kind, target, text, back="o:menu"):
    return {"ok": True, "action": "confirm", "kind": kind,
            "target": target, "text": text,
            "keyboard": [[btn("确认删除", f"confirm:{kind}:{target}")],
                         [btn("取消", back)]],
            "register": {"kind": kind, "target": target},
            "calls": ["reply"]}

def ip_delete(inp):
    idx = tail_idx(inp.get("data"))
    entry = at(inp.get("entries"), idx)
    if entry is None:
        return {"ok": True, "action": "expired",
                "text": "目标已过期，请重新打开 IP 管理。",
                "keyboard": back_kb("ip:list"), "calls": ["answer", "reply"]}
    addr = s(or_val(d(entry).get("address"), d(entry).get("ip"),
                    default="?"))
    return confirm_result("delpubip", id_of(entry) or addr,
                          f"确认删除保留 IP {addr}？删除后不可恢复。",
                          "ip:list")

def ipv6_entries(inp):
    results = d(inp.get("results"))
    errors = d(inp.get("errors"))
    targets, entries, lines = [], [], ["🌐 IPv6 管理：", ""]
    running = [i for i in lst(inp.get("instances"))
               if state_of(i).upper() == "RUNNING"]
    if not running:
        lines.append("没有运行中的实例。")
    for i in running:
        i = d(i)
        name = name_of(i)
        err = errors.get(id_of(i))
        if truthy(err):
            lines.append(f"• {name}：❌ {s(err)}")
            continue
        data = d(results.get(id_of(i)))
        vnic = or_val(i.get("vnic_id"), data.get("vnic_id"),
                      d(data.get("vnic")).get("id"), default=None)
        if not truthy(vnic) and i.get("has_vnic") is False:
            lines.append(f"• {name}：无主 VNIC")
            continue
        target = {"name": name, "vnic_id": vnic, "instance_id": id_of(i),
                  "public_ip": or_val(i.get("ip"), i.get("public_ip"),
                                      default=None)}
        targets.append(target)
        addrs = lst(or_val(i.get("ipv6s"), data.get("ipv6s"), default=[]))
        if not addrs:
            lines.append(f"• {name}：无 IPv6")
        else:
            shown = []
            for a in addrs:
                addr = s(or_val(d(a).get("address"), d(a).get("ip"),
                                a if isinstance(a, str) else None,
                                default="?"))
                shown.append(addr)
                entries.append({"id": s(or_val(d(a).get("id"),
                                               default=addr)),
                                "address": addr, "name": name,
                                "vnic_id": vnic})
            lines.append(f"• {name}：{', '.join(shown)}")
    return targets, entries, lines

def handle_ipv6(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "store": {"targets": [],
                                                 "entries": []},
                "calls": ["reply"]}
    targets, entries, lines = ipv6_entries(inp)
    rows = []
    for n, t in enumerate(targets):
        rows.append([btn(f"➕ {t['name']} 分配 IPv6", f"v6:create:{n}"),
                     btn(f"关闭 {t['name']}", f"v6:disable:{n}"),
                     btn(f"开启 {t['name']}", f"v6:enable:{n}")])
    for n, e in enumerate(entries):
        rows.append([btn(f"🗑️ 删除 {e['address']}", f"v6:delete:{n}")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    return {"ok": True, "action": "ipv6", "text": "\n".join(lines),
            "keyboard": rows,
            "store": {"targets": targets, "entries": entries},
            "calls": ["reply"]}

def ipv6_create(inp):
    idx = tail_idx(inp.get("data"))
    target = at(inp.get("targets"), idx)
    if target is None:
        return {"ok": True, "action": "expired",
                "text": "目标已过期，请重新打开 IPv6 管理。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "calls": ["reply"]}
    created = d(inp.get("created"))
    addr = s(or_val(created.get("address"), created.get("ip"),
                    inp.get("address"), default="?"))
    return {"ok": True, "action": "created", "address": addr,
            "text": f"✅ {name_of(target)} 已分配 IPv6：{addr}",
            "keyboard": back_kb(), "calls": ["create_ipv6", "reply"]}

def ipv6_delete(inp):
    idx = tail_idx(inp.get("data"))
    entry = at(inp.get("entries"), idx)
    if entry is None:
        return {"ok": True, "action": "expired",
                "text": "目标已过期，请重新打开 IPv6 管理。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    addr = s(or_val(d(entry).get("address"), d(entry).get("ip"),
                    default="?"))
    return confirm_result("delipv6", id_of(entry) or addr,
                          f"确认删除 IPv6 {addr}？删除后不可恢复。")

def ipv6_target(inp):
    idx = tail_idx(inp.get("data"))
    target = at(inp.get("targets"), idx)
    if target is None:
        return {"ok": True, "target": None, "host": None, "expired": True}
    host = or_val(inp.get("host"), d(target).get("public_ip"),
                  d(target).get("ip"), default=None)
    return {"ok": True, "target": target, "host": host, "expired": False}

def ipv6_gate(inp):
    target = inp.get("target")
    if not isinstance(target, dict):
        got = ipv6_target(inp)
        target, host = got["target"], got["host"]
    else:
        host = or_val(inp.get("host"), target.get("public_ip"),
                      target.get("ip"), default=None)
    if target is None:
        return None, None, {"ok": True, "action": "expired",
                            "text": "目标已过期，请重新打开 IPv6 管理。",
                            "keyboard": back_kb(),
                            "calls": ["answer", "reply"]}
    if not truthy(host):
        return target, host, {"ok": True, "action": "no_host",
                              "text": "⚠️ 这台没有公网 IP，无法直连 SSH。",
                              "keyboard": back_kb(), "calls": ["reply"]}
    return target, host, None

def ipv6_disable(inp):
    target, host, gate = ipv6_gate(inp)
    if gate:
        return gate
    if stage(inp) == "toggle":
        return {"ok": True, "action": "error",
                "text": "❌ 关闭 IPv6 失败：" + (err_text(inp) or "未知错误"),
                "keyboard": back_kb(), "calls": ["reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "calls": ["reply"]}
    return {"ok": True, "action": "disabled", "host": host,
            "text": "✅ 已暂时关闭 IPv6（重启后恢复，云端地址保留）。",
            "keyboard": back_kb(), "calls": ["disable_ipv6", "reply"]}

def ipv6_enable(inp):
    target, host, gate = ipv6_gate(inp)
    if gate:
        return gate
    if stage(inp) and stage(inp) != "toggle":
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "calls": ["reply"]}
    report = d(inp.get("report"))
    if report and not truthy(report.get("ok", True)):
        return {"ok": True, "action": "error",
                "text": "❌ 分配 IPv6 失败：" + s(or_val(report.get("error"),
                                                         default="未知错误")),
                "keyboard": back_kb(), "calls": ["reply"]}
    if stage(inp) == "toggle":
        return {"ok": True, "action": "error",
                "text": "❌ 开启 IPv6 失败：" + (err_text(inp) or "未知错误"),
                "keyboard": back_kb(), "calls": ["reply"]}
    addr = s(or_val(inp.get("address"), report.get("address"),
                    default="?"))
    return {"ok": True, "action": "enabled", "host": host,
            "address": addr, "text": f"✅ 已开启 IPv6：{addr}",
            "keyboard": back_kb(), "calls": ["enable_ipv6", "reply"]}

# --- resume / resize / volumes / backups ---

def handle_resume(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "store": [], "calls": ["reply"]}
    stopped = [i for i in lst(inp.get("instances"))
               if state_of(i).upper() == "STOPPED"]
    if not stopped:
        return {"ok": True, "action": "empty",
                "text": "没有被暂停（STOPPED）的实例。",
                "keyboard": back_kb(), "store": [], "calls": ["reply"]}
    label = s(or_val(inp.get("label"), default=""))
    lines = ["⏸️ 已暂停实例：" + (f"（{label}）" if label else ""), ""]
    rows = []
    for n, i in enumerate(stopped):
        lines.append(f"• {name_of(i)}（{state_of(i, 'STOPPED')}）")
        rows.append([btn(f"▶️ 恢复 {name_of(i)}", f"r:resume:{n}")])
    rows.append([btn("返回", "o:menu")])
    return {"ok": True, "action": "resume", "text": "\n".join(lines),
            "keyboard": rows, "store": stopped, "calls": ["reply"]}

RESIZE_PRESETS = [(1, 6), (2, 12), (4, 24)]

def handle_resize(inp):
    idx = parse_int(inp.get("idx"), 0)
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        inst = at(inp.get("instances"), idx)
    if not isinstance(inst, dict):
        return {"ok": True, "action": "pick_first",
                "text": "请先选择一台实例。", "keyboard": back_kb(),
                "calls": ["reply"]}
    shape = s(or_val(inst.get("shape"), default=""))
    name = name_of(inst)
    if "E2" in shape:
        return {"ok": True, "action": "unsupported",
                "text": f"{name} 是 E2.1.Micro 固定规格，不支持升/降配。",
                "keyboard": back_kb(), "calls": ["reply"]}
    if "A1" not in shape:
        return {"ok": True, "action": "unsupported",
                "text": f"规格 {shape or '?'} 不支持升/降配，只支持 A1.Flex。",
                "keyboard": back_kb(), "calls": ["reply"]}
    full = d(inp.get("full"))
    cfg = d(or_val(full.get("shape-config"), full.get("shape_config"),
                   full.get("data"), default={}))
    ocpus = or_val(inst.get("ocpus"), cfg.get("ocpus"), default=None)
    memory = or_val(inst.get("memory"), inst.get("memory_gb"),
                    cfg.get("memory"), cfg.get("memory_gb"), default=None)
    if stage(inp):
        ocpus = or_val(inst.get("ocpus"), default=None)
        memory = or_val(inst.get("memory"), default=None)
    current = (f"{s(ocpus)} 核 / {s(memory)}GB"
               if ocpus is not None and memory is not None else "未知")
    rows = [[btn(f"{o} 核 / {m}GB", f"r:{o}:{m}:{idx}")]
            for o, m in RESIZE_PRESETS]
    rows.append([btn("取消", "x")])
    return {"ok": True, "action": "resize", "idx": idx,
            "text": f"{name} 当前规格：{current}\n请选择目标规格（升/降配会重启实例）：",
            "keyboard": rows, "calls": ["reply"]}

def resize_preset(inp):
    parts = s(inp.get("data")).split(":")
    ocpus = parse_int(parts[-3], None) if len(parts) >= 3 else None
    memory = parse_int(parts[-2], None) if len(parts) >= 3 else None
    idx = parse_int(parts[-1], None) if len(parts) >= 3 else None
    if ocpus is None or memory is None or idx is None or len(parts) != 4:
        return {"ok": True, "action": "bad_params",
                "text": "参数错误，请重新选择。", "keyboard": back_kb(),
                "pending": None, "calls": ["answer", "reply"]}
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        inst = at(inp.get("instances"), idx)
    if not isinstance(inst, dict):
        return {"ok": True, "action": "instance_gone",
                "text": "该实例已不存在，请刷新列表。",
                "keyboard": back_kb(), "pending": None,
                "calls": ["answer", "reply"]}
    return {"ok": True, "action": "confirm", "idx": idx,
            "text": f"确认把 {name_of(inst)} 升/降配到 {ocpus} 核 / {memory}GB？实例会重启。",
            "keyboard": [[btn("确认", "confirm:resize")],
                         [btn("取消", "x")]],
            "pending": {"target": [ocpus, memory], "idx": idx},
            "calls": ["answer", "reply"]}

def fmt_volumes_text(volumes, orphans, total):
    if not volumes:
        return "💾 启动盘：\n\n• 无启动盘"
    lines = ["💾 启动盘：", ""]
    for v in volumes:
        v = d(v)
        lines.append(f"• {name_of(v)} · {s(size_of(v))}GB · "
                     f"{state_of(v, '?')}")
    if orphans:
        gb = sum(num(size_of(o)) for o in orphans)
        gb_s = str(int(gb)) if gb == int(gb) else s(gb)
        lines += ["", f"⚠️ 孤儿盘 {len(orphans)} 块（共 {gb_s}GB），"
                      "可清理释放额度。"]
    if total is not None:
        lines += ["", f"合计：{s(total)}GB"]
    lines += ["", "点下面按钮查看详情、扩容或删除。"]
    return "\n".join(lines)

def volumes_keyboard(volumes, orphan_ids):
    rows = []
    for n, v in enumerate(volumes):
        mark = "🗑️ " if id_of(v) in orphan_ids else ""
        rows.append([btn(f"{mark}{name_of(v)} {s(size_of(v))}GB",
                         f"v:detail:{n}")])
    rows.append([btn("备份", "bb:list")])
    rows.append([btn("Oracle 菜单", "o:menu")])
    return rows

def handle_volumes(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "store": [], "calls": ["reply"]}
    volumes = [v for v in lst(inp.get("volumes"))
               if state_of(v).upper() not in ("TERMINATED", "TERMINATING")]
    orphans = lst(inp.get("orphans"))
    orphan_ids = [id_of(o) for o in orphans]
    return {"ok": True, "action": "volumes",
            "text": fmt_volumes_text(volumes, orphans, inp.get("total")),
            "keyboard": volumes_keyboard(volumes, orphan_ids),
            "store": volumes, "calls": ["reply"]}

def vol_at(inp):
    idx = parse_int(inp.get("idx"), None)
    if idx is None:
        idx = tail_idx(inp.get("data"))
    vol = inp.get("vol")
    if not isinstance(vol, dict):
        vol = at(inp.get("volumes"), idx)
    return idx, vol if isinstance(vol, dict) else None

def volume_actions(idx, state):
    if s(state).upper() in ("TERMINATED", "TERMINATING"):
        return [[btn("返回", "o:volumes")]]
    return [[btn("扩容", f"v:resize:{idx}"),
             btn("备份", f"v:backup:{idx}"),
             btn("删除", f"v:delete:{idx}")],
            [btn("返回", "o:volumes")]]

def volume_detail(inp):
    idx, vol = vol_at(inp)
    if vol is None:
        return {"ok": True, "action": "gone",
                "text": "该启动盘不存在，请刷新列表。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb("o:volumes"), "calls": ["reply"]}
    detail = d(inp.get("detail"))
    state = s(or_val(detail.get("state"), detail.get("lifecycle_state"),
                     default=state_of(vol, "?")))
    created = s(or_val(vol.get("created"), vol.get("time_created"),
                       default=""))[:19].replace("T", " ")
    lines = ["💾 启动盘详情：", "", f"名称：{name_of(vol)}",
             f"大小：{s(size_of(vol))}GB", f"状态：{state}",
             f"可用域：{s(or_val(vol.get('ad'), vol.get('availability_domain'), default='?'))}"]
    if created:
        lines.append(f"创建时间：{created}")
    return {"ok": True, "action": "detail", "idx": idx, "state": state,
            "text": "\n".join(lines),
            "keyboard": volume_actions(idx, state), "calls": ["reply"]}

def volume_resize(inp):
    idx, vol = vol_at(inp)
    if vol is None:
        return {"ok": True, "action": "gone",
                "text": "该启动盘不存在，请刷新列表。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    if state_of(vol).upper() in ("TERMINATED", "TERMINATING"):
        return {"ok": True, "action": "deleted",
                "text": "该启动盘已删除，无法操作。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    rows = [[btn(f"扩到 {t}GB", f"v:volsize:{idx}:{t}")]
            for t in (100, 200)]
    rows.append([btn("取消", "x")])
    return {"ok": True, "action": "resize", "idx": idx,
            "text": f"{name_of(vol)} 当前 {s(size_of(vol))}GB，"
                    "启动盘只能扩容不能缩容，请选目标大小：",
            "keyboard": rows, "calls": ["reply"]}

def volume_size(inp):
    parts = s(inp.get("data")).split(":")
    idx = parse_int(parts[-2], None) if len(parts) >= 2 else None
    target = parse_int(parts[-1], None) if len(parts) >= 2 else None
    if len(parts) != 4 or idx is None or target is None:
        return {"ok": True, "action": "bad_params",
                "text": "参数错误，请重新选择。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    vol = inp.get("vol")
    if not isinstance(vol, dict):
        vol = at(inp.get("volumes"), idx)
    if not isinstance(vol, dict):
        return {"ok": True, "action": "gone",
                "text": "该启动盘不存在，请刷新列表。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    current = num(size_of(vol))
    if target <= current:
        cur = str(int(current)) if current == int(current) else s(current)
        return {"ok": True, "action": "too_small",
                "text": f"目标大小必须大于当前大小（{cur}GB），启动盘只能扩容。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb("o:volumes"), "calls": ["reply"]}
    return {"ok": True, "action": "resized", "idx": idx, "size": target,
            "text": f"✅ 已扩容到 {target}GB，请在实例内执行 resize2fs"
                    "（或 xfs_growfs）扩文件系统。",
            "keyboard": back_kb("o:volumes"),
            "calls": ["resize_volume", "reply"]}

def volume_delete(inp):
    idx, vol = vol_at(inp)
    if vol is None:
        return {"ok": True, "action": "gone",
                "text": "该启动盘不存在，请刷新列表。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    if state_of(vol).upper() in ("TERMINATED", "TERMINATING"):
        return {"ok": True, "action": "deleted",
                "text": "该启动盘已删除，无法操作。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    return confirm_result("delvol", id_of(vol) or s(idx),
                          f"⚠️ 确认删除启动盘 {name_of(vol)}"
                          f"（{s(size_of(vol))}GB）？删除后不可恢复。",
                          "o:volumes")

def backup_time(v):
    t = s(v)
    if len(t) >= 16 and t[10] == "T":
        return t[:10] + " " + t[11:16]
    return t or "未知时间"

def fmt_backups_text(backups, quota, paid):
    quota = d(quota)
    count = parse_int(or_val(quota.get("count"), default=len(backups)),
                      len(backups))
    limit = parse_int(or_val(quota.get("limit"), default=5), 5)
    if paid:
        title = f"💾 启动盘备份（付费，不限数量，共 {count} 个）："
    else:
        full = truthy(quota.get("full")) or count >= limit
        title = (f"💾 启动盘备份（免费 {count}/{limit}"
                 f"{'，已满' if full else ''}）：")
    lines = [title, ""]
    if not backups:
        lines.append("暂无备份。")
    for b in backups:
        b = d(b)
        lines.append(f"• {name_of(b)} · {s(size_of(b))}GB · "
                     f"{state_of(b, '?')} · "
                     f"{backup_time(or_val(b.get('time_created'), b.get('created')))}")
    lines += ["", "点下面按钮恢复（开一台新实例，原机不动）或删除。"]
    return "\n".join(lines)

def backups_keyboard(backups, paid):
    rows = []
    for n, b in enumerate(backups):
        label = name_of(b, id_of(b)[-4:] or "?")
        row = []
        if state_of(b).upper() == "AVAILABLE":
            row.append(btn(f"恢复 {label}", f"bb:restore:{n}"))
        row.append(btn(f"删除 {label}", f"bb:delete:{n}"))
        rows.append(row)
    if len(backups) > 1:
        rows.append([btn("多选删除", "bb:ms")])
    rows.append([btn("缩容", "bb:shrink")])
    rows.append([btn("设为免费备份" if paid else "设为付费备份",
                     "bb:paid")])
    rows.append([btn("返回", "o:volumes")])
    return rows

def boot_backups_handler(inp):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb("o:volumes"), "store": [],
                "calls": ["reply"]}
    backups = lst(inp.get("backups"))
    paid = truthy(inp.get("paid"))
    return {"ok": True, "action": "backups", "paid": paid,
            "text": fmt_backups_text(backups, inp.get("quota"), paid),
            "keyboard": backups_keyboard(backups, paid),
            "store": backups, "calls": ["reply"]}

def edit_backups(inp):
    out = boot_backups_handler(inp)
    out["action"] = "edit_backups" if out["action"] == "backups" else out["action"]
    out["selected"] = []
    out["calls"] = ["edit"]
    return out

def backup_paid_toggle(inp):
    paid = not truthy(inp.get("paid"))
    backups = lst(inp.get("backups"))
    return {"ok": True, "action": "paid_toggle", "paid": paid,
            "profile": or_val(inp.get("profile"), default=None),
            "answer": "已设为付费备份" if paid else "已设为免费备份",
            "text": fmt_backups_text(backups, inp.get("quota"), paid),
            "keyboard": backups_keyboard(backups, paid),
            "calls": ["set_paid", "answer", "edit"]}

def start_backup_watch(inp):
    backup = d(inp.get("backup"))
    bid = id_of(backup)
    if not truthy(inp.get("chat")) or not bid:
        return {"ok": True, "action": "skip", "watch": None, "calls": []}
    watch = {"backup_id": bid,
             "name": s(or_val(inp.get("name"), backup.get("display_name"),
                              backup.get("name"), default="?")),
             "token_present": truthy(inp.get("token_present")),
             "chat": inp.get("chat")}
    return {"ok": True, "action": "watch", "watch": watch,
            "calls": ["watch_backup"]}

def create_backup_result(inp, paid, quota, deleted_oldest=None):
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb("bb:list"), "calls": ["reply"]}
    backup = d(inp.get("backup"))
    quota = d(quota)
    count = parse_int(quota.get("count"), 0)
    limit = parse_int(or_val(quota.get("limit"), default=5), 5)
    if paid:
        text = "✅ 备份已创建（付费，不限数量）。"
    elif deleted_oldest:
        text = (f"✅ 备份已创建（已删除最旧备份 {deleted_oldest}，"
                f"免费 {count}/{limit}）。")
    else:
        text = f"✅ 备份已创建（免费 {count + 1}/{limit}）。"
    watch = start_backup_watch(inp)
    calls = ["create_backup"]
    if watch["watch"]:
        calls.append("watch_backup")
    calls.append("reply")
    return {"ok": True, "action": "created", "backup": backup,
            "text": text, "keyboard": back_kb("bb:list"),
            "watch": watch["watch"], "calls": calls}

def volume_backup(inp):
    idx, vol = vol_at(inp)
    if vol is None:
        return {"ok": True, "action": "gone",
                "text": "该启动盘不存在，请刷新列表。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    if state_of(vol).upper() in ("TERMINATED", "TERMINATING"):
        return {"ok": True, "action": "deleted",
                "text": "该启动盘已删除，无法操作。",
                "keyboard": back_kb("o:volumes"),
                "calls": ["answer", "reply"]}
    paid = truthy(inp.get("paid"))
    quota = d(inp.get("quota"))
    if paid:
        return create_backup_result(inp, True, quota)
    count = parse_int(quota.get("count"), 0)
    limit = parse_int(or_val(quota.get("limit"), default=5), 5)
    full = truthy(quota.get("full")) or count >= limit
    if full:
        oldest = inp.get("oldest")
        if not isinstance(oldest, dict):
            return {"ok": True, "action": "full",
                    "text": "免费备份已满，且未找到可删除的最旧备份，"
                            "请先手动清理再创建。",
                    "keyboard": back_kb("bb:list"),
                    "calls": ["answer", "reply"]}
        out = create_backup_result(inp, False, quota,
                                   name_of(oldest))
        if out["action"] == "created":
            out["calls"] = ["delete_oldest"] + out["calls"]
            out["deleted_oldest"] = name_of(oldest)
        return out
    return create_backup_result(inp, False, quota)

def backup_at(inp):
    idx = parse_int(inp.get("idx"), None)
    if idx is None:
        idx = tail_idx(inp.get("data"))
    backup = inp.get("backup")
    if not isinstance(backup, dict):
        backup = at(inp.get("backups"), idx)
    return idx, backup if isinstance(backup, dict) else None

def backup_restore(inp):
    idx, backup = backup_at(inp)
    if backup is None:
        return {"ok": True, "action": "gone",
                "text": "该备份不存在，请刷新列表。",
                "keyboard": back_kb("bb:list"),
                "calls": ["answer", "reply"]}
    state = state_of(backup, "未知")
    if state.upper() != "AVAILABLE":
        return {"ok": True, "action": "bad_state",
                "text": f"备份当前状态是 {state}，只有 AVAILABLE "
                        "状态的备份才能恢复。",
                "keyboard": back_kb("bb:list"),
                "calls": ["answer", "reply"]}
    default_name = name_of(backup) + "-restored"
    return {"ok": True, "action": "prompt", "idx": idx,
            "text": "恢复将开一台新实例（A1.Flex 1 核 / 6GB，原机不动）。\n"
                    f"请输入新实例名（默认 {default_name}）：",
            "keyboard": [[btn("取消", "x")]],
            "pending": {"input": "restore_name", "idx": idx,
                        "default_name": default_name},
            "calls": ["answer", "reply"]}

def backup_delete(inp):
    idx, backup = backup_at(inp)
    if backup is None:
        return {"ok": True, "action": "gone",
                "text": "该备份不存在，请刷新列表。",
                "keyboard": back_kb("bb:list"),
                "calls": ["answer", "reply"]}
    return confirm_result("delbb", id_of(backup) or s(idx),
                          f"⚠️ 确认删除备份 {name_of(backup)}？"
                          "删除后不可恢复。", "bb:list")

def instance_backup(inp):
    idx = parse_int(inp.get("idx"), 0)
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        inst = at(inp.get("instances"), idx)
    if not isinstance(inst, dict):
        return {"ok": True, "action": "instance_gone",
                "text": "该实例已不存在，请刷新列表。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "calls": ["reply"]}
    attachment = inp.get("attachment")
    if not isinstance(attachment, dict) or not attachment:
        return {"ok": True, "action": "no_boot",
                "text": "找不到该实例当前挂载的启动盘。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    paid = truthy(inp.get("paid"))
    quota = d(inp.get("quota"))
    count = parse_int(quota.get("count"), 0)
    limit = parse_int(or_val(quota.get("limit"), default=5), 5)
    full = truthy(quota.get("full")) or count >= limit
    if not paid and full:
        return {"ok": True, "action": "full",
                "text": f"免费备份已满（{count}/{limit}），"
                        "请先删除历史备份再创建。",
                "keyboard": [[btn("删除历史备份", "bb:list")],
                             [btn("返回详情", f"i:detail:{idx}")]],
                "calls": ["answer", "reply"]}
    return create_backup_result(inp, paid, quota)

def multi_text(backups, selected, title):
    lines = [title or "🗑️ 选择要删除的备份：", ""]
    if not backups:
        lines.append("还没有备份。")
    for n, b in enumerate(backups):
        mark = "☑️" if n in selected else "☐"
        lines.append(f"{mark} {name_of(d(b))} · {s(size_of(d(b)))}GB")
    return "\n".join(lines)

def multi_keyboard(backups, selected, prefix="ib"):
    rows = []
    for n, b in enumerate(backups):
        mark = "☑️" if n in selected else "☐"
        rows.append([btn(f"{mark} {name_of(d(b))}",
                         f"{prefix}:mst:{n}")])
    if selected:
        rows.append([btn("删除所选", f"{prefix}:msdel")])
    rows.append([btn("退出多选", f"{prefix}:mscancel")])
    return rows

def instance_backup_delete_list(inp):
    idx = parse_int(inp.get("idx"), 0)
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        inst = at(inp.get("instances"), idx)
    if not isinstance(inst, dict):
        return {"ok": True, "action": "instance_gone",
                "text": "该实例已不存在，请刷新列表。",
                "keyboard": back_kb(), "store": None,
                "calls": ["answer", "reply"]}
    if stage(inp):
        return {"ok": True, "action": "error", "text": fmt_error(inp),
                "keyboard": back_kb(), "store": None, "calls": ["reply"]}
    attachment = inp.get("attachment")
    if not isinstance(attachment, dict) or not attachment:
        return {"ok": True, "action": "no_boot",
                "text": "找不到该实例当前挂载的启动盘。",
                "keyboard": back_kb(), "store": None,
                "calls": ["answer", "reply"]}
    backups = lst(inp.get("backups"))
    title = f"🗑️ {name_of(inst)} 的备份（点选要删除的）："
    if not backups:
        return {"ok": True, "action": "empty", "text": "还没有备份。",
                "keyboard": back_kb(), "store": {"backups": [],
                                                 "idx": idx,
                                                 "title": title,
                                                 "selected": []},
                "calls": ["reply"]}
    return {"ok": True, "action": "multi",
            "text": multi_text(backups, [], title),
            "keyboard": multi_keyboard(backups, []),
            "store": {"backups": backups, "idx": idx, "title": title,
                      "selected": []},
            "calls": ["reply"]}

def selected_list(inp):
    out = []
    for x in lst(inp.get("selected")):
        n = parse_int(x, None)
        if n is not None and n not in out:
            out.append(n)
    return sorted(out)

def instance_backup_toggle(inp):
    parts = s(inp.get("data")).split(":")
    idx = parse_int(parts[-1], None) if parts else None
    if idx is None:
        return {"ok": True, "action": "bad_params",
                "text": "参数错误，请重新选择。", "keyboard": back_kb(),
                "selected": selected_list(inp),
                "calls": ["answer", "reply"]}
    backups = lst(inp.get("backups"))
    if not (0 <= idx < len(backups)):
        return {"ok": True, "action": "expired",
                "text": "所选备份已过期，请刷新列表。",
                "keyboard": back_kb(), "selected": selected_list(inp),
                "calls": ["answer", "reply"]}
    selected = selected_list(inp)
    if idx in selected:
        selected.remove(idx)
    else:
        selected.append(idx)
        selected.sort()
    title = s(or_val(inp.get("title"), default=""))
    return {"ok": True, "action": "toggle", "selected": selected,
            "text": multi_text(backups, selected, title),
            "keyboard": multi_keyboard(backups, selected),
            "calls": ["answer", "edit"]}

def instance_backup_msdelete(inp):
    selected = selected_list(inp)
    backups = lst(inp.get("backups"))
    if not selected:
        return {"ok": True, "action": "none_selected",
                "text": "还没选要删除的备份。", "keyboard": back_kb(),
                "calls": ["answer"]}
    chosen = [(n, backups[n]) for n in selected if 0 <= n < len(backups)]
    if not chosen:
        return {"ok": True, "action": "expired",
                "text": "所选备份已过期，请刷新列表。",
                "keyboard": back_kb(), "calls": ["answer", "reply"]}
    ids = [id_of(d(b)) or s(n) for n, b in chosen]
    names = [name_of(d(b)) for _, b in chosen]
    out = confirm_result("delibbsel", ",".join(ids),
                         f"⚠️ 确认删除所选 {len(chosen)} 个备份"
                         f"（{'、'.join(names)}）？删除后不可恢复。",
                         "bb:list")
    out["ids"] = ids
    out["names"] = names
    out["count"] = len(chosen)
    return out

def instance_backup_mscancel(inp):
    idx = parse_int(inp.get("idx"), 0)
    return {"ok": True, "action": "mscancel", "selected": [],
            "text": "已退出多选。",
            "keyboard": [[btn("实例详情", f"i:detail:{idx}")],
                         [btn("备份列表", "bb:list")]],
            "calls": ["answer", "edit"]}

def handlers_extra2_constants(inp):
    return {"ok": True, "version": "3.52",
            "changeip": {"retries": 10, "max_retries": 200,
                         "segment_buttons": 10},
            "resize_presets": [[o, m] for o, m in RESIZE_PRESETS],
            "volume_targets": [100, 200], "backup_free_limit": 5,
            "reserved_name": "bot-reserved-ip"}

OPS = {
    "subscription_handler": subscription_handler,
    "health_handler": health_handler,
    "task_filter": task_filter,
    "handle_tasks": handle_tasks,
    "task_filter_callback": task_filter_callback,
    "task_cancel_callback": task_cancel_callback,
    "handle_profiles": handle_profiles,
    "profile_callback": profile_callback,
    "profile_region_callback": profile_region_callback,
    "ip_ranges_path": ip_ranges_path,
    "oci_segments": oci_segments,
    "changeip_keyboard": changeip_keyboard,
    "valid_ip_prefix": valid_ip_prefix,
    "changeip_prompt": changeip_prompt,
    "changeip_segment": changeip_segment,
    "handle_ip": handle_ip,
    "ip_create": ip_create,
    "ip_delete": ip_delete,
    "handle_ipv6": handle_ipv6,
    "ipv6_create": ipv6_create,
    "ipv6_delete": ipv6_delete,
    "ipv6_target": ipv6_target,
    "ipv6_disable": ipv6_disable,
    "ipv6_enable": ipv6_enable,
    "handle_resume": handle_resume,
    "handle_resize": handle_resize,
    "resize_preset": resize_preset,
    "handle_volumes": handle_volumes,
    "volume_detail": volume_detail,
    "volume_resize": volume_resize,
    "volume_size": volume_size,
    "volume_delete": volume_delete,
    "boot_backups_handler": boot_backups_handler,
    "edit_backups": edit_backups,
    "backup_paid_toggle": backup_paid_toggle,
    "start_backup_watch": start_backup_watch,
    "volume_backup": volume_backup,
    "backup_restore": backup_restore,
    "backup_delete": backup_delete,
    "instance_backup": instance_backup,
    "instance_backup_delete_list": instance_backup_delete_list,
    "instance_backup_toggle": instance_backup_toggle,
    "instance_backup_msdelete": instance_backup_msdelete,
    "instance_backup_mscancel": instance_backup_mscancel,
    "handlers_extra2_constants": handlers_extra2_constants,
}
