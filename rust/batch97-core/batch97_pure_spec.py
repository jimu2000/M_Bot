"""Batch97 pure spec: tgbot/handlers_extra last4 object storage / firewall /
security guard (VERSION 3.52, zh). Synthetic profile/instances; credentials
only as presence flags. Side effects as markers."""
import copy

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
def num(v, default=None):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, (int, float)): return v
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
    return default
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"), default=default))
def err_stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None
def err_text(inp):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=""))
def has_error(inp):
    return bool(err_stage(inp) or truthy(inp.get("error")))
def fmt_error(inp, default="操作失败"):
    return f"❌ {err_text(inp) or default}"
def btn(text, cb): return {"text": text, "callback_data": cb}
def ret(action, text="", keyboard=None, calls=None, logs=None, **kw):
    r = {"ok": True, "action": action, "text": text,
         "keyboard": keyboard or [], "calls": calls or [], "logs": logs or []}
    r.update(kw); return r
def back_row(cb="o:menu", label="⬅️ 返回"): return [btn(label, cb)]
def parse_idx(raw):
    try: return int(s(raw).strip())
    except ValueError: return None
def py_item(items, idx):
    if idx is None or idx < -len(items) or idx >= len(items): return None
    return items[idx]
def strict_item(items, idx):
    if idx is None or idx < 0 or idx >= len(items): return None
    return items[idx]
def public_ip(inst):
    inst = d(inst)
    return s(or_val(inst.get("public-ip"), inst.get("public_ip"), default=""))
def state_of(inst):
    return s(or_val(d(inst).get("state"), d(inst).get("lifecycle_state"), default="?"))
def running(instances):
    return [i for i in lst(instances) if state_of(i).upper() == "RUNNING"]

SERVICES = [{"id": "mbot-web", "label": "WEB 面板"},
            {"id": "mbot-bot", "label": "机器人"}]
FW_KINDS = [("browser", "浏览器当前 IP"), ("all", "全网 0.0.0.0/0"),
            ("server", "服务器出口 IP"), ("custom", "自定义 CIDR")]
FW_LABELS = dict(FW_KINDS)

# --- add_ingress_rule ---
def _rule_port(rule):
    tcp = d(d(rule).get("tcp-options") or d(rule).get("tcp_options"))
    rng = d(tcp.get("destination-port-range") or tcp.get("destination_port_range"))
    lo = num(rng.get("min")); hi = num(rng.get("max"))
    if lo is None or hi is None: return None
    return int(lo), int(hi)
def add_ingress_rule(inp):
    current = inp.get("current")
    if isinstance(current, dict) and isinstance(current.get("data"), dict):
        current = current["data"]
    current = d(current)
    rules = copy.deepcopy(lst(current.get("ingress-security-rules")
                              or current.get("ingress_security_rules")))
    source = s(or_val(inp.get("source"), default="0.0.0.0/0"))
    port_n = num(inp.get("port"))
    if port_n is None or int(port_n) != port_n or not (1 <= int(port_n) <= 65535):
        return ret("add_ingress_rule", "❌ 端口不正确。", added=False, rules=rules)
    port = int(port_n)
    for rule in rules:
        rule = d(rule)
        if s(rule.get("source")) != source: continue
        if s(rule.get("protocol")) != "6": continue
        pr = _rule_port(rule)
        if pr is None: continue
        if pr == (port, port):
            return ret("add_ingress_rule",
                       f"✅ 规则已存在：TCP {port} ← {source}",
                       added=False, already=True, rules=rules)
    rules.append({"source": source, "protocol": "6", "is-stateless": False,
                  "tcp-options": {"destination-port-range":
                                  {"min": port, "max": port}}})
    payload = {"ingress-security-rules": rules}
    calls = [{"step": "update_security_list",
              "security_list_id": inp.get("security_list_id"),
              "json": payload, "force": True}]
    return ret("add_ingress_rule", f"✅ 已添加规则：TCP {port} ← {source}",
               calls=calls, added=True, already=False, rules=rules,
               update=payload)

# --- fmt_* ---
def fmt_bucket_list(inp):
    buckets = lst(inp.get("buckets"))
    if not buckets:
        return ret("fmt_bucket_list", "🪣 还没有对象存储桶，可在面板创建。")
    lines = [f"🪣 对象存储桶（{len(buckets)} 个）"]
    for b in buckets:
        b = d(b)
        created = s(b.get("created") or b.get("time-created"))[:10]
        tier = s(or_val(b.get("tier"), b.get("storage-tier"), default=""))
        extra = " ".join(x for x in (created, tier) if x)
        lines.append(f"• {name_of(b)}" + (f"（{extra}）" if extra else ""))
    lines.append("点下方按钮查看对象或删除桶。")
    return ret("fmt_bucket_list", "\n".join(lines))
def fmt_object_list(inp):
    bucket = d(inp.get("bucket"))
    objects = lst(inp.get("objects"))
    bname = name_of(bucket)
    if not objects:
        return ret("fmt_object_list", f"🪣 {bname} 里还没有对象。")
    total = sum(num(d(o).get("size"), 0) or 0 for o in objects)
    lines = [f"🪣 {bname}（{len(objects)} 个对象，共 {s(total)} B）"]
    for o in objects:
        o = d(o)
        lines.append(f"• {name_of(o)}（{s(num(o.get('size'), 0) or 0)} B）")
    lines.append("点下方按钮删除对象。")
    return ret("fmt_object_list", "\n".join(lines))
def fmt_plan_list(inp):
    plans = lst(inp.get("plans"))
    if not plans:
        return ret("fmt_plan_list", "⏰ 还没有定时开机计划，可在面板任务页创建。")
    lines = [f"⏰ 定时开机计划（{len(plans)} 个）"]
    for p in plans:
        p = d(p)
        shape = s(or_val(p.get("shape"), default="?"))
        if shape.startswith("VM.Standard."): shape = shape[len("VM.Standard."):]
        mark = "✅" if truthy(p.get("enabled")) else "⏸️"
        mem = or_val(p.get("memory_gb"), p.get("memory"), p.get("memoryInGBs"),
                     default="?")
        lines.append(f"{mark} {s(or_val(p.get('id'), default='?'))} {shape} "
                     f"cron {s(or_val(p.get('cron'), default='?'))} "
                     f"{s(or_val(p.get('ocpus'), default='?'))} 核 / {s(mem)} GB")
    lines.append("点下方按钮启用/停用或删除计划。")
    return ret("fmt_plan_list", "\n".join(lines))
def _status_of(statuses, svc_id):
    if isinstance(statuses, dict):
        v = statuses.get(svc_id)
        return s(or_val(d(v).get("state"), v if isinstance(v, str) else None,
                        default="unknown"))
    for item in lst(statuses):
        item = d(item)
        if s(or_val(item.get("id"), item.get("name"), default="")) == svc_id:
            return s(or_val(item.get("state"), default="unknown"))
    return "unknown"
def fmt_client_status(inp):
    statuses = inp.get("statuses")
    lines = ["🧩 客户端服务状态"]
    for svc in SERVICES:
        state = _status_of(statuses, svc["id"])
        mark = "✅" if state == "active" else "❌"
        lines.append(f"{mark} {svc['label']}：{state}")
    lines.append("点下方按钮重启服务。")
    return ret("fmt_client_status", "\n".join(lines))

# --- keyboards ---
def bucket_keyboard(inp):
    rows = []
    for i, b in enumerate(lst(inp.get("buckets"))):
        b = d(b)
        label = s(or_val(b.get("name"), s(b.get("id"))[-4:] or None, default="?"))
        rows.append([btn(f"🪣 {label}", f"os:objects:{i}"),
                     btn("🗑️ 删除", f"os:delbucket:{i}")])
    rows.append(back_row())
    return ret("bucket_keyboard", keyboard=rows)
def object_keyboard(inp):
    rows = [[btn(f"🗑️ {name_of(o)}", f"os:delobj:{i}")]
            for i, o in enumerate(lst(inp.get("objects")))]
    rows.append(back_row("os:back"))
    return ret("object_keyboard", keyboard=rows)
def plan_keyboard(inp):
    rows = []
    for p in lst(inp.get("plans")):
        p = d(p); pid = s(or_val(p.get("id"), default="?"))
        toggle = f"⏸️ 停用 {pid}" if truthy(p.get("enabled")) else f"✅ 启用 {pid}"
        rows.append([btn(toggle, f"pl:toggle:{pid}"),
                     btn("🗑️ 删除", f"pl:delete:{pid}")])
    rows.append(back_row())
    return ret("plan_keyboard", keyboard=rows)
def client_keyboard(inp):
    rows = [[btn(f"🔄 重启{svc['label']}", f"cl:restart:{i}")]
            for i, svc in enumerate(SERVICES)]
    rows.append(back_row())
    return ret("client_keyboard", keyboard=rows)

# --- object storage ---
def handle_objectstorage(inp):
    if has_error(inp):
        return ret("handle_objectstorage", fmt_error(inp, "查询对象存储失败"),
                   keyboard=[back_row()])
    buckets = lst(inp.get("buckets"))
    return ret("handle_objectstorage", fmt_bucket_list(inp)["text"],
               keyboard=bucket_keyboard(inp)["keyboard"],
               store={"os_buckets": copy.deepcopy(buckets)})
def objectstorage_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    buckets = lst(inp.get("buckets")); objects = lst(inp.get("objects"))
    if data == "os:back":
        r = handle_objectstorage(inp); r["action"] = "objectstorage_callback"
        return r
    if len(parts) != 3 or parts[0] != "os":
        return ret("objectstorage_callback", "❌ 参数错误，请重新打开菜单。",
                   keyboard=[back_row()])
    action, idx = parts[1], parse_idx(parts[2])
    if action == "delobj":
        obj = py_item(objects, idx)
        if obj is None:
            return ret("objectstorage_callback", "❌ 列表已过期，请重新打开。",
                       keyboard=[back_row("os:back")])
        return ret("objectstorage_callback",
                   f"⚠️ 确定删除对象 {name_of(obj)} 吗？此操作不可恢复。",
                   keyboard=[[btn("✅ 确定删除", f"confirm:delobj:{idx}")],
                             back_row("os:back", "⬅️ 取消")],
                   calls=[{"step": "confirm", "kind": "delobj", "target": idx}])
    if action == "objects":
        bucket = py_item(buckets, idx)
        if bucket is None:
            return ret("objectstorage_callback", "❌ 列表已过期，请重新打开。",
                       keyboard=[back_row()])
        if has_error(inp):
            return ret("objectstorage_callback", fmt_error(inp, "查询对象失败"),
                       keyboard=[back_row()])
        objs = lst(inp.get("list_result")) if isinstance(inp.get("list_result"), list) else objects
        return ret("objectstorage_callback",
                   fmt_object_list({"bucket": bucket, "objects": objs})["text"],
                   keyboard=object_keyboard({"objects": objs})["keyboard"],
                   store={"os_objects": copy.deepcopy(objs), "os_bucket_idx": idx})
    if action == "delbucket":
        bucket = py_item(buckets, idx)
        if bucket is None:
            return ret("objectstorage_callback", "❌ 列表已过期，请重新打开。",
                       keyboard=[back_row()])
        target = name_of(bucket)
        return ret("objectstorage_callback",
                   f"⚠️ 确定删除桶 {target} 吗？桶内对象会被清空，此操作不可恢复。",
                   keyboard=[[btn("✅ 确定删除", f"confirm:delbucket:{idx}")],
                             back_row("o:menu", "⬅️ 取消")],
                   calls=[{"step": "confirm", "kind": "delbucket",
                           "target": target},
                          {"step": "register", "kind": "delbucket",
                           "target": target}],
                   register={"kind": "delbucket", "target": target})
    return ret("objectstorage_callback", "❌ 参数错误，请重新打开菜单。",
               keyboard=[back_row()])

# --- email / firewall ---
def handle_email_prompt(inp):
    return ret("handle_email_prompt",
               "✉️ 请发送要验证的发件人邮箱地址。\n"
               "验证通过后可在面板配置 SMTP 发信。",
               keyboard=[[btn("⬅️ 取消", "o:menu")]],
               pending={"kind": "email_sender"})
def fw_kind_keyboard(inp=None):
    rows = [[btn(label, f"fw:kind:{kind}")] for kind, label in FW_KINDS]
    rows.append(back_row("fw:list", "⬅️ 返回实例列表"))
    return ret("fw_kind_keyboard", keyboard=rows)
def fw_source_kinds(inp):
    return ret("fw_source_kinds", "请选择放行来源：",
               keyboard=fw_kind_keyboard()["keyboard"],
               kinds=[{"kind": k, "label": v} for k, v in FW_KINDS])
def handle_firewall(inp):
    if has_error(inp):
        return ret("handle_firewall", fmt_error(inp, "查询实例失败"),
                   keyboard=[back_row()])
    run = running(inp.get("instances"))
    if not run:
        return ret("handle_firewall", "🛡️ 没有运行中的实例。",
                   keyboard=[back_row()], store={"fw_instances": []})
    rows = []
    for i, inst in enumerate(run):
        label = s(or_val(d(inst).get("name"), d(inst).get("id"), default="?"))
        ip = public_ip(inst)
        if ip: label = f"{label}（{ip}）"
        rows.append([btn(label, f"fw:inst:{i}")])
    rows.append(back_row())
    return ret("handle_firewall", "🛡️ 请选择要开放端口的实例：",
               keyboard=rows, store={"fw_instances": copy.deepcopy(run)})
def fw_preview(inp):
    pending = copy.deepcopy(d(inp.get("pending")))
    if err_stage(inp) == "normalize":
        return ret("fw_preview", fmt_error(inp, "来源格式不正确"),
                   keyboard=[back_row("fw:list")], pending=pending)
    source = s(or_val(inp.get("normalized"), pending.get("source"), default=""))
    if source: pending["source"] = source
    preview = d(inp.get("preview"))
    if err_stage(inp) == "preview" or truthy(preview.get("error")):
        text = err_text(inp) or s(preview.get("error"))
        return ret("fw_preview", f"❌ {text or '预览失败'}",
                   keyboard=[back_row("fw:list")], pending=pending)
    kind = s(pending.get("kind"))
    label = FW_LABELS.get(kind, s(or_val(pending.get("source_label"), default="?")))
    rule = s(or_val(preview.get("describe"), preview.get("rule"),
                    default=f"TCP {s(pending.get('port'))} ← {source}"))
    lines = [f"实例：{s(or_val(pending.get('name'), pending.get('instance_id'), default='?'))}",
             f"端口：{s(or_val(pending.get('port'), default='?'))}",
             f"来源：{source or '?'}（{label}）",
             f"规则：{rule}"]
    if truthy(preview.get("already")) or truthy(inp.get("already")):
        lines.append("✅ 该规则已存在，无需重复添加。")
        return ret("fw_preview", "\n".join(lines),
                   keyboard=[back_row("fw:list")], pending=pending, already=True)
    if source == "0.0.0.0/0":
        lines.append("⚠️ 全网放行：任何人都能访问该端口，请确认。")
    warning = s(or_val(preview.get("shared_warning"), inp.get("shared_warning"),
                       default=""))
    if warning: lines.append(warning)
    lines.append("确定添加这条放行规则吗？")
    return ret("fw_preview", "\n".join(lines),
               keyboard=[[btn("✅ 确定添加", "confirm:firewallallow:0")],
                         back_row("fw:list", "⬅️ 取消")],
               calls=[{"step": "confirm", "kind": "firewallallow", "target": 0}],
               pending=pending, already=False)
def firewall_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    pending = copy.deepcopy(d(inp.get("pending")))
    answer = [{"step": "answer"}]
    if data == "fw:list":
        r = handle_firewall(inp); r["action"] = "firewall_callback"
        r["calls"] = answer + r["calls"]; return r
    if len(parts) == 3 and parts[:2] == ["fw", "inst"]:
        inst = strict_item(lst(inp.get("instances")), parse_idx(parts[2]))
        # instances may be the stored running list; fall back to running filter
        if inst is None:
            return ret("firewall_callback", "❌ 列表已过期，请重新打开。",
                       keyboard=[back_row("fw:list")], calls=answer)
        inst = d(inst)
        new_pending = {"instance_id": inst.get("id"),
                       "name": s(or_val(inst.get("name"), inst.get("id"), default="?")),
                       "profile": inp.get("profile"), "region": inp.get("region")}
        return ret("firewall_callback",
                   f"请输入要为 {new_pending['name']} 开放的端口（1-65535）：",
                   keyboard=[[btn("⬅️ 取消", "fw:list")]], calls=answer,
                   pending=dict(new_pending, kind="fw_port"))
    if len(parts) == 3 and parts[:2] == ["fw", "kind"]:
        kind = parts[2]
        if not truthy(pending.get("instance_id")) or not truthy(pending.get("port")):
            return ret("firewall_callback", "❌ 操作已过期，请重新打开。",
                       keyboard=[back_row("fw:list")], calls=answer)
        if kind not in FW_LABELS:
            return ret("firewall_callback", "❌ 参数错误，请重新打开菜单。",
                       keyboard=[back_row("fw:list")], calls=answer)
        pending["source_kind"] = kind
        if kind == "browser":
            return ret("firewall_callback",
                       "请发送浏览器当前公网 IP（将按 /32 放行）：",
                       keyboard=[[btn("⬅️ 取消", "fw:list")]], calls=answer,
                       pending=dict(pending, kind="fw_browser_ip"))
        if kind == "custom":
            return ret("firewall_callback",
                       "请发送自定义来源 CIDR（如 203.0.113.0/24）：",
                       keyboard=[[btn("⬅️ 取消", "fw:list")]], calls=answer,
                       pending=dict(pending, kind="fw_cidr"))
        if kind == "server":
            if err_stage(inp) == "egress" or has_error(inp):
                return ret("firewall_callback",
                           fmt_error(inp, "查询服务器出口 IP 失败"),
                           keyboard=[back_row("fw:list")], calls=answer,
                           pending=pending)
            ip = s(or_val(inp.get("server_ip"), default=""))
            source = ip if "/" in ip else (f"{ip}/32" if ip else "")
        else:
            source = "0.0.0.0/0"
        pending["kind"] = kind
        r = fw_preview(dict(inp, pending=pending, normalized=source))
        r["action"] = "firewall_callback"; r["calls"] = answer + r["calls"]
        return r
    return ret("firewall_callback", "❌ 参数错误，请重新打开菜单。",
               keyboard=[back_row("fw:list")], calls=answer)

# --- security guard ---
SG_LABELS = [("done", "安装完成标记"), ("cron", "定时任务"),
             ("guard_files", "守护文件"), ("baselines", "基线")]
def sg_checks_summary(inp):
    checks = d(inp.get("checks"))
    lines = []
    for key, label in SG_LABELS:
        if key in checks:
            lines.append(f"{'✅' if truthy(checks.get(key)) else '❌'} {label}")
    for key in checks:
        if key not in dict(SG_LABELS):
            lines.append(f"{'✅' if truthy(checks.get(key)) else '❌'} {key}")
    all_done = all(truthy(v) for v in checks.values())
    if not lines:
        lines = ["✅ 全部完成" if all_done else "❌ 未完成"]
    return ret("sg_checks_summary", "\n".join(lines),
               checks=copy.deepcopy(checks), all_done=all_done)
def _sg_texts(lang):
    if s(lang) == "en":
        return {"no_running": "🛡️ No running instances.",
                "pick": "🛡️ Security guard: pick an instance:",
                "back": "⬅️ Back to Oracle menu",
                "expired": "❌ List expired, please reopen."}
    return {"no_running": "🛡️ 没有运行中的实例。",
            "pick": "🛡️ 安全守护：请选择实例：",
            "back": "⬅️ 返回 Oracle 菜单",
            "expired": "❌ 列表已过期，请重新打开。"}
def handle_security_guard(inp):
    t = _sg_texts(inp.get("lang"))
    if has_error(inp):
        return ret("handle_security_guard", fmt_error(inp, "查询实例失败"),
                   keyboard=[back_row("o:menu", t["back"])])
    run = running(inp.get("instances"))
    if not run:
        return ret("handle_security_guard", t["no_running"],
                   keyboard=[back_row("o:menu", t["back"])],
                   store={"sg_instances": []})
    rows = []
    for i, inst in enumerate(run):
        label = s(or_val(d(inst).get("name"), d(inst).get("id"), default="?"))
        ip = public_ip(inst)
        if ip: label = f"{label}（{ip}）"
        rows.append([btn(label, f"sg:inst:{i}")])
    rows.append(back_row("o:menu", t["back"]))
    return ret("handle_security_guard", t["pick"], keyboard=rows,
               store={"sg_instances": copy.deepcopy(run)})
def security_guard_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    pending = copy.deepcopy(d(inp.get("pending")))
    t = _sg_texts(inp.get("lang"))
    answer = [{"step": "answer"}]
    if data == "sg:list":
        r = handle_security_guard(inp); r["action"] = "security_guard_callback"
        r["calls"] = answer + r["calls"]; return r
    if len(parts) == 3 and parts[:2] == ["sg", "inst"]:
        inst = strict_item(lst(inp.get("instances")), parse_idx(parts[2]))
        if inst is None:
            return ret("security_guard_callback", t["expired"],
                       keyboard=[back_row("sg:list")], calls=answer)
        inst = d(inst)
        name = s(or_val(inst.get("name"), inst.get("id"), default="?"))
        new_pending = {"instance_id": inst.get("id"), "name": name,
                       "profile": inp.get("profile"), "region": inp.get("region")}
        lines = [f"🛡️ 确定为 {name}（{public_ip(inst) or '?'}）安装安全守护吗？"]
        if truthy(inp.get("protected")) or truthy(inst.get("protected")):
            lines.append("⚠️ 这是受保护实例，请确认操作无误。")
        return ret("security_guard_callback", "\n".join(lines),
                   keyboard=[[btn("✅ 开始安装", "sg:go")],
                             back_row("sg:list", "⬅️ 取消")],
                   calls=answer, pending=new_pending)
    if data == "sg:go":
        if not truthy(pending.get("instance_id")):
            return ret("security_guard_callback", t["expired"],
                       keyboard=[back_row("sg:list")], calls=answer, pending={})
        name = s(or_val(pending.get("name"), pending.get("instance_id"), default="?"))
        result = d(inp.get("result"))
        log_tail = s(result.get("log_tail"))[-1500:]
        if err_stage(inp) == "security_install":
            text = f"❌ {name} 安全守护安装失败：{err_text(inp) or '安装失败'}"
            if log_tail: text += f"\n{log_tail}"
            return ret("security_guard_callback", text[:4000],
                       keyboard=[back_row("sg:list")], calls=answer, pending={},
                       logs=[f"security install failed: {name}"])
        if has_error(inp):
            return ret("security_guard_callback", fmt_error(inp, "安装失败"),
                       keyboard=[back_row("sg:list")], calls=answer, pending={})
        checks = d(result.get("checks"))
        summary = sg_checks_summary({"checks": checks})
        host = s(or_val(result.get("host"), default="?"))
        port = s(or_val(result.get("port"), default="?"))
        lines = [f"⏳ 正在为 {name} 安装安全守护…",
                 f"✅ {name} 安全守护安装完成（{host}:{port}）",
                 summary["text"]]
        if log_tail: lines.append(log_tail)
        return ret("security_guard_callback", "\n".join(lines)[:4000],
                   keyboard=[back_row("sg:list")], calls=answer, pending={},
                   checks=checks, all_done=summary["all_done"])
    return ret("security_guard_callback", "❌ 参数错误，请重新打开菜单。",
               keyboard=[back_row("sg:list")], calls=answer)

OPS = {
    "add_ingress_rule": add_ingress_rule,
    "fmt_bucket_list": fmt_bucket_list,
    "fmt_object_list": fmt_object_list,
    "fmt_plan_list": fmt_plan_list,
    "fmt_client_status": fmt_client_status,
    "bucket_keyboard": bucket_keyboard,
    "object_keyboard": object_keyboard,
    "plan_keyboard": plan_keyboard,
    "client_keyboard": client_keyboard,
    "handle_objectstorage": handle_objectstorage,
    "objectstorage_callback": objectstorage_callback,
    "handle_email_prompt": handle_email_prompt,
    "fw_source_kinds": fw_source_kinds,
    "handle_firewall": handle_firewall,
    "firewall_callback": firewall_callback,
    "fw_kind_keyboard": fw_kind_keyboard,
    "fw_preview": fw_preview,
    "handle_security_guard": handle_security_guard,
    "sg_checks_summary": sg_checks_summary,
    "security_guard_callback": security_guard_callback,
}
