"""Batch95 pure spec: tgbot/handlers_extra last2 domain/DNS first half
(VERSION 3.52, zh). Synthetic domains/records; credentials only as
presence flags, never echoed. Side effects as markers."""
import re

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
def btn(text, data): return {"text": text, "callback_data": data}
def back_kb(data="dom:back", text="返回"): return [[btn(text, data)]]
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text,
         "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r
def value(v, **kw):
    r = {"ok": True, "action": "value", "value": v}; r.update(kw); return r
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"), default=default))
def err_kind(inp):
    v = inp.get("error_kind")
    return v if isinstance(v, str) and v else None
def err_text(inp):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=""))
def has_error(inp):
    return bool(err_kind(inp)) or truthy(inp.get("error"))

CF_KINDS = ("config", "auth", "not_found", "rate_limit")
DNS_ADD_TYPES = ["A", "AAAA", "CNAME", "TXT", "MX"]
RECORD_LIMIT = 30
EXPIRED = "❌ 选择已过期，请重新打开菜单。"
PARAM_BAD = "❌ 参数错误，请重新打开菜单。"

def fmt_cf_error_text(kind):
    return {
        "config": "❌ Cloudflare 凭据未配置或配置不完整，请先添加凭据。",
        "auth": "❌ Cloudflare 凭据校验失败（认证错误），请检查后重新添加。",
        "not_found": "❌ Cloudflare 资源不存在（not_found），请刷新后重试。",
        "rate_limit": "❌ Cloudflare 请求过于频繁（rate_limit），请稍后再试。",
    }.get(kind, "❌ Cloudflare 请求失败，请稍后再试。")
def cf_or_plain(inp):
    k = err_kind(inp)
    if k in CF_KINDS or k == "other":
        return fmt_cf_error_text(k)
    return "❌ " + (err_text(inp) or "操作失败，请稍后再试。")

# --- CF client / status ---
def cf_client_state(inp):
    if truthy(inp.get("configured")):
        return value("configured", configured=True, fallback=False,
                     text="✅ Cloudflare 凭据已配置。")
    if truthy(inp.get("fallback")):
        return value("fallback", configured=False, fallback=True,
                     text="⚠️ 使用回落凭据（fallback）。")
    return value("not_ready", configured=False, fallback=False,
                 error_kind="config",
                 text="❌ Cloudflare 凭据未就绪，请先添加凭据。")
def fmt_cf_status(inp):
    if not truthy(inp.get("resolve_present")):
        return reply("🌐 Cloudflare 状态：未就绪。\n请先添加凭据，或从服务器 1.sh 提取。")
    token = truthy(inp.get("token_present")); email = truthy(inp.get("email_present"))
    if not token and not email:
        return reply("🌐 Cloudflare 状态：未配置。\n可手动提取，或添加 Token / Global API Key。")
    mode = "API Token" if token else "Global API Key"
    source = s(inp.get("source"))
    src_label = {"file": "文件", "oci_config": "oci_config",
                 "env": "环境变量"}.get(source, "其他")
    lines = ["🌐 Cloudflare 状态：已配置。", f"方式：{mode}", f"来源：{src_label}"]
    masked = s(inp.get("masked"))
    if email and masked:
        lines.append(f"邮箱：{masked}")
    if source == "file":
        lines.append("说明：文件凭据为回落来源，面板保存后以面板为准。")
    return reply("\n".join(lines))
def fmt_cf_error(inp):
    return reply(fmt_cf_error_text(err_kind(inp) or "other"))

# --- zones / records formatting ---
def fmt_domain_zones_text(zones):
    zones = lst(zones)
    if not zones:
        return "🌐 域名：没有查到任何 Zone。"
    lines = [f"🌐 域名 Zone（共 {len(zones)} 个）："]
    for z in zones:
        z = d(z); status = s(z.get("status"))
        suffix = "" if status == "active" or not status else f"（{status}）"
        lines.append(f"• {name_of(z)}{suffix}")
    lines.append("点下方按钮查看该域名的 DNS 记录。")
    return "\n".join(lines)
def fmt_domain_zones(inp):
    return reply(fmt_domain_zones_text(inp.get("zones")))
def is_bound(record, bound):
    record = d(record)
    if isinstance(bound, bool): return bound
    if isinstance(bound, dict):
        return truthy(bound.get(s(record.get("content"))))
    if isinstance(bound, list):
        return s(record.get("content")) in [s(x) for x in bound]
    return False
def record_line(record, bound=None):
    r = d(record)
    line = f"{s(or_val(r.get('type'), default='?'))} {name_of(r)} → {s(or_val(r.get('content'), default='?'))}"
    if truthy(r.get("proxied")): line += " 🟠"
    if is_bound(r, bound): line += " 🔗"
    return line
def fmt_domain_record_line(inp):
    return reply(record_line(inp.get("record"), inp.get("bound")))
def bound_map(instances):
    out = {}
    for inst in lst(instances):
        inst = d(inst)
        if s(inst.get("state")).upper() in ("TERMINATED", "TERMINATING"):
            continue
        ip = or_val(inst.get("public-ip"), inst.get("public_ip"))
        if truthy(ip):
            out[s(ip)] = s(or_val(inst.get("name"), inst.get("id"), default="?"))
    return out
def bound_map_from_instances(inp):
    return value(bound_map(inp.get("instances")))
def bound_map_cached(inp):
    return value(bound_map(inp.get("instances")), cached=True)
def ensure_bound_cached(inp):
    if truthy(inp.get("cached")):
        return value(True, bound=d(inp.get("bound")), calls=[], logs=[])
    if has_error(inp):
        return value(False, bound={}, calls=["list_instances", "attach_public_ip"],
                     logs=["bound_map_refresh_failed"])
    bm = bound_map(inp.get("instances"))
    return value(True, bound=bm, calls=["list_instances", "attach_public_ip", "store:bound_map"], logs=[])
def fmt_domain_records_text(zone, records, limit, bound):
    records = lst(records)
    zname = name_of(zone) if isinstance(zone, dict) else (s(zone) or "?")
    if not records:
        return f"🌐 {zname}：没有 DNS 记录。"
    lim = parse_int(limit, RECORD_LIMIT)
    if lim is None or lim <= 0: lim = RECORD_LIMIT
    shown = records[:lim]
    lines = [f"🌐 {zname} DNS 记录（共 {len(records)} 条）："]
    bound_count = 0
    for r in shown:
        lines.append("• " + record_line(r, bound))
        if s(d(r).get("type")).upper() == "A" and is_bound(r, bound):
            bound_count += 1
    if bound_count:
        lines.append(f"🔗 其中 {bound_count} 条 A 记录绑定本账号实例。")
    if len(records) > lim:
        lines.append(f"还有 {len(records) - lim} 条未显示。")
    return "\n".join(lines)
def fmt_domain_records(inp):
    return reply(fmt_domain_records_text(inp.get("zone"), inp.get("records"),
                                         inp.get("limit"), inp.get("bound")))
def resolve_zone_name(inp):
    zone_id = s(inp.get("zone_id"))
    for z in lst(inp.get("zones")):
        z = d(z)
        if s(z.get("id")) == zone_id and truthy(z.get("name")):
            return value(s(z.get("name")))
    for r in lst(inp.get("records")):
        r = d(r)
        if truthy(r.get("zone_name")):
            return value(s(r.get("zone_name")))
    return value(zone_id)

# --- domain handler ---
def zone_keyboard(zones):
    rows = [[btn(name_of(z), f"dom:zone:{s(d(z).get('id'))}")] for z in lst(zones)]
    rows.append([btn("返回", "o:menu")])
    return rows
def handle_domain(inp):
    if has_error(inp):
        k = err_kind(inp)
        if k in ("config", "auth"):
            kb = [[btn("添加凭据", "cf:add")], [btn("返回", "o:menu")]]
            return reply(fmt_cf_error_text(k), kb, calls=[])
        return reply(cf_or_plain(inp), back_kb("o:menu"), calls=[])
    zones = lst(inp.get("zones"))
    return reply(fmt_domain_zones_text(zones), zone_keyboard(zones),
                 calls=["store:domain_zones"], store={"domain_zones": zones})
def dns_hint_text(rtype):
    return {
        "A": "请输入 IPv4 地址，例如 203.0.113.10。",
        "AAAA": "请输入 IPv6 地址，例如 2001:db8::10。",
        "CNAME": "请输入目标域名，例如 target.example.com。",
        "TXT": "请输入 TXT 内容。",
        "MX": "请输入邮件服务器域名，例如 mail.example.com。",
    }.get(s(rtype).upper(), "内容不能为空。")
def dns_hint(inp):
    return reply(dns_hint_text(inp.get("rtype") or inp.get("type")))

# --- validation (hand-written IP) ---
def valid_ipv4(text):
    parts = text.split(".")
    if len(parts) != 4: return False
    for p in parts:
        if not p or len(p) > 3 or not p.isdigit(): return False
        if len(p) > 1 and p[0] == "0": return False
        if int(p) > 255: return False
    return True
def valid_ipv6(text):
    if not text or "%" in text: return False
    if text.count("::") > 1: return False
    def group_ok(g):
        return 1 <= len(g) <= 4 and all(c in "0123456789abcdefABCDEF" for c in g)
    if "::" in text:
        left, right = text.split("::", 1)
        lg = left.split(":") if left else []
        rg = right.split(":") if right else []
        # embedded ipv4 tail
        for groups in (lg, rg):
            if groups and "." in groups[-1]:
                if not valid_ipv4(groups[-1]): return False
                groups[-1] = "0"; groups.append("0")
        if len(lg) + len(rg) > 7: return False
        return all(group_ok(g) for g in lg + rg)
    groups = text.split(":")
    if groups and "." in groups[-1]:
        if not valid_ipv4(groups[-1]): return False
        groups = groups[:-1] + ["0", "0"]
    return len(groups) == 8 and all(group_ok(g) for g in groups)
_NAME_RE = re.compile(r"^[A-Za-z0-9_.*-]+$")
def validate_name_text(name):
    name = s(name).strip()
    if name == "@": return None
    if not name: return "名称不能为空。"
    if len(name) > 253: return "名称过长（最多 253 字符）。"
    if name[0] in "-.": return "名称不能以 - 或 . 开头。"
    if name.endswith("."): return "名称不能以 . 结尾。"
    if not _NAME_RE.match(name): return "名称只能包含字母、数字、-、_、.、*。"
    for label in name.split("."):
        if not label: return "名称不能有连续的点。"
        if len(label) > 63: return "名称每段最多 63 字符。"
        if label.startswith("-") or label.endswith("-"):
            return "名称每段不能以 - 开头或结尾。"
    return None
def validate_dns_name(inp):
    err = validate_name_text(inp.get("name"))
    return value(err, valid=err is None)
def validate_content_text(rtype, content):
    content = s(content).strip()
    if not content: return "内容不能为空。"
    t = s(rtype).upper()
    if t == "A":
        return None if valid_ipv4(content) else "A 记录内容必须是合法 IPv4 地址。"
    if t == "AAAA":
        return None if valid_ipv6(content) else "AAAA 记录内容必须是合法 IPv6 地址。"
    if t in ("CNAME", "MX"):
        target = content.rstrip(".")
        if target == "@": return "目标域名格式不正确。"
        return None if validate_name_text(target) is None else "目标域名格式不正确。"
    return None
def validate_dns_content(inp):
    err = validate_content_text(inp.get("rtype") or inp.get("type"), inp.get("content"))
    return value(err, valid=err is None)
def dns_add_summary_text(zone, draft):
    draft = d(draft)
    zname = name_of(zone) if isinstance(zone, dict) else (s(zone) or s(draft.get("zone_name")) or "?")
    name = s(draft.get("name")) or "?"
    shown = f"{zname}（根域名）" if name == "@" else name
    return (f"📝 确认添加 DNS 记录？\n域名：{zname}\n"
            f"类型：{s(draft.get('type')) or '?'}\n名称：{shown}\n"
            f"内容：{s(draft.get('content')) or '?'}\n"
            "TTL 自动，代理关闭；如需开启代理请到 Cloudflare 面板修改。")
def dns_add_summary(inp):
    return reply(dns_add_summary_text(inp.get("zone"), inp.get("draft")))

# --- records show / stored ---
def records_keyboard(zone_id):
    return [[btn("➕ 添加记录", f"dom:add:{zone_id}"),
             btn("🗑️ 删除记录", f"dom:delpick:{zone_id}")],
            [btn("返回", "dom:back")]]
def zone_name_for(inp, zone_id):
    return resolve_zone_name({"zones": inp.get("zones"), "zone_id": zone_id,
                              "records": inp.get("records")})["value"]
def show_domain_records(inp):
    zone_id = s(inp.get("zone_id"))
    if has_error(inp):
        return reply(cf_or_plain(inp), back_kb(), calls=[])
    records = lst(inp.get("records"))
    bound = bound_map(inp.get("instances")) if inp.get("instances") is not None else d(inp.get("bound"))
    zname = zone_name_for(inp, zone_id)
    return reply(fmt_domain_records_text({"name": zname}, records, inp.get("limit"), bound),
                 records_keyboard(zone_id),
                 calls=["store:domain_records", "ensure_bound_map"],
                 store={"zone_id": zone_id, "records": records}, bound=bound)
def stored_records_value(stored, zone_id):
    stored = d(stored)
    if isinstance(stored.get("records"), list):
        if not truthy(stored.get("zone_id")) or s(stored.get("zone_id")) == s(zone_id):
            return stored.get("records")
        return None
    v = stored.get(s(zone_id))
    return v if isinstance(v, list) else None
def stored_domain_records(inp):
    return value(stored_records_value(inp.get("stored"), inp.get("zone_id")),
                 zone_id=s(inp.get("zone_id")))
def dns_add_do(inp):
    zone_id = s(inp.get("zone_id")); draft = d(inp.get("draft"))
    if (not zone_id or not truthy(draft.get("type")) or not truthy(draft.get("name"))
            or not truthy(draft.get("content"))):
        return reply(EXPIRED, back_kb(), calls=["pop:draft"])
    calls = [f"create_record:{zone_id}:{s(draft.get('type'))}:{s(draft.get('name'))}"]
    if has_error(inp):
        return reply(cf_or_plain(inp), back_kb(), calls=calls)
    zname = zone_name_for(inp, zone_id)
    text = (f"✅ 已添加 {s(draft.get('type'))} 记录 {s(draft.get('name'))} → "
            f"{s(draft.get('content'))}（{zname}）。")
    return reply(text, records_keyboard(zone_id), calls=calls + ["pop:draft", "show_records"])
def dns_delete_pick(inp):
    zone_id = s(inp.get("zone_id"))
    records = stored_records_value(inp.get("stored"), zone_id)
    calls = []
    if records is None:
        records = lst(inp.get("records")); calls.append("fetch_records")
        calls.append("store:domain_records")
    if has_error(inp):
        return reply(cf_or_plain(inp), back_kb(), calls=calls)
    zname = zone_name_for({**inp, "records": records}, zone_id)
    if not records:
        return reply(f"🌐 {zname}：没有可删除的 DNS 记录。", records_keyboard(zone_id),
                     calls=calls)
    bound = bound_map(inp.get("instances")) if inp.get("instances") is not None else d(inp.get("bound"))
    rows = [[btn("🗑️ " + record_line(r, bound), f"dom:del:{zone_id}:{i}")]
            for i, r in enumerate(records)]
    rows.append([btn("返回", f"dom:zone:{zone_id}")])
    return reply(f"🗑️ 选择要删除的记录（{zname}）：", rows,
                 calls=calls + ["ensure_bound_map"], bound=bound)
def pick_record(inp):
    records = lst(inp.get("records"))
    idx = parse_int(inp.get("idx"), None)
    if idx is None: return None, None
    if idx < 0: idx += len(records)
    if idx < 0 or idx >= len(records): return None, None
    return idx, d(records[idx])
def dns_delete_confirm(inp):
    idx, record = pick_record(inp)
    if record is None:
        return reply(EXPIRED, back_kb(), calls=[])
    zone_id = s(or_val(inp.get("zone_id"), record.get("zone_id"), default=""))
    zname = zone_name_for(inp, zone_id)
    bound = bound_map(inp.get("instances")) if inp.get("instances") is not None else d(inp.get("bound"))
    rtype = s(record.get("type")).upper()
    if rtype == "A" and is_bound(record, bound):
        warning = "⚠️ 该记录绑定本账号实例，删除后域名将无法解析到该实例。"
    elif rtype in ("A", "AAAA"):
        warning = "⚠️ 删除后该名称将无法解析。"
    else:
        warning = "⚠️ 删除后立即生效。"
    kb = [[btn("确认删除", f"dom:del:yes:{zone_id}:{idx}"),
           btn("取消", f"dom:zone:{zone_id}")]]
    return reply(f"🗑️ 确认删除 DNS 记录？\n域名：{zname}\n{record_line(record, bound)}\n{warning}",
                 kb, calls=[])
def dns_delete_do(inp):
    idx, record = pick_record(inp)
    if record is None:
        return reply(EXPIRED, back_kb(), calls=[])
    zone_id = s(or_val(inp.get("zone_id"), record.get("zone_id"), default=""))
    calls = [f"delete_record:{s(record.get('id'))}"]
    if has_error(inp):
        return reply(cf_or_plain(inp), back_kb(), calls=calls)
    return reply(f"🗑️ 已删除记录：{record_line(record)}",
                 records_keyboard(zone_id), calls=calls + ["show_records"])

# --- add inputs ---
def dns_add_name_input(inp):
    draft = d(inp.get("draft")); text = s(inp.get("text")).strip()
    if not truthy(draft.get("zone_id")) or not truthy(draft.get("type")):
        return reply(EXPIRED, back_kb(), calls=["pop:draft"])
    err = validate_name_text(text)
    if err:
        return reply(f"❌ {err}\n请输入记录名称（@ 表示根域名），例如 www。",
                     [[btn("取消", "dom:back")]], calls=[],
                     pending={"kind": "dns_add_name", "draft": draft})
    draft = {**draft, "name": text}
    return reply(dns_hint_text(draft.get("type")),
                 [[btn("取消", "dom:back")]], calls=[],
                 pending={"kind": "dns_add_content", "draft": draft}, draft=draft)
def dns_add_content_input(inp):
    draft = d(inp.get("draft")); text = s(inp.get("text")).strip()
    if (not truthy(draft.get("zone_id")) or not truthy(draft.get("type"))
            or not truthy(draft.get("name"))):
        return reply(EXPIRED, back_kb(), calls=["pop:draft"])
    err = validate_content_text(draft.get("type"), text)
    if err:
        return reply(f"❌ {err}\n{dns_hint_text(draft.get('type'))}",
                     [[btn("取消", "dom:back")]], calls=[],
                     pending={"kind": "dns_add_content", "draft": draft})
    draft = {**draft, "content": text}
    zone_id = s(draft.get("zone_id"))
    kb = [[btn("确认添加", f"dom:add:confirm:{zone_id}"),
           btn("取消", f"dom:zone:{zone_id}")]]
    return reply(dns_add_summary_text({"name": zone_name_for(inp, zone_id)}, draft),
                 kb, calls=[], draft=draft)

# --- callbacks ---
def domain_callback(inp):
    parts = s(inp.get("data")).split(":")
    if len(parts) < 2 or parts[0] != "dom":
        return reply(PARAM_BAD, back_kb("o:menu"), calls=[])
    action = parts[1]
    if action == "back" and len(parts) == 2:
        return reply(fmt_domain_zones_text(inp.get("zones")),
                     zone_keyboard(inp.get("zones")), calls=["handle_domain"])
    if action == "zone" and len(parts) == 3:
        return show_domain_records({**inp, "zone_id": parts[2]})
    if action == "add" and len(parts) == 3:
        zone_id = parts[2]
        rows = [[btn(t, f"dom:addtype:{zone_id}:{t}")] for t in DNS_ADD_TYPES]
        rows.append([btn("返回", f"dom:zone:{zone_id}")])
        return reply("➕ 选择要添加的记录类型：", rows, calls=[])
    if action == "add" and len(parts) == 4 and parts[2] == "confirm":
        return dns_add_do({**inp, "zone_id": parts[3]})
    if action == "addtype" and len(parts) == 4:
        zone_id, rtype = parts[2], parts[3].upper()
        if rtype not in DNS_ADD_TYPES:
            return reply(PARAM_BAD, back_kb(), calls=[])
        draft = {"zone_id": zone_id, "type": rtype}
        return reply("请输入记录名称（@ 表示根域名），例如 www。",
                     [[btn("取消", f"dom:zone:{zone_id}")]], calls=[],
                     pending={"kind": "dns_add_name", "draft": draft}, draft=draft)
    if action == "delpick" and len(parts) == 3:
        return dns_delete_pick({**inp, "zone_id": parts[2]})
    if action == "del" and len(parts) == 4:
        return dns_delete_confirm({**inp, "zone_id": parts[2], "idx": parts[3]})
    if action == "del" and len(parts) == 5 and parts[2] == "yes":
        return dns_delete_do({**inp, "zone_id": parts[3], "idx": parts[4]})
    return reply(PARAM_BAD, back_kb(), calls=[])
def delete_secret_message(inp):
    if not truthy(inp.get("msg_present")):
        return value(None, calls=[], logs=[])
    logs = ["delete_secret_failed"] if has_error(inp) else []
    return value(True, calls=["delete_message"], logs=logs)
def cf_extract_pick(inp):
    if has_error(inp):
        return reply(cf_or_plain(inp), back_kb("o:menu"), calls=[])
    hosts = []
    for inst in lst(inp.get("instances")):
        inst = d(inst)
        ip = or_val(inst.get("public-ip"), inst.get("public_ip"))
        if s(inst.get("state")).upper() == "RUNNING" and truthy(ip):
            hosts.append({"id": inst.get("id"), "name": inst.get("name"), "ip": ip})
    if not hosts:
        return reply("❌ 没有运行中且有公网 IP 的实例，请换一台或先开机。",
                     back_kb("o:menu"), calls=[])
    rows = [[btn(f"{name_of(h)}（{s(h.get('ip'))}）", f"cf:extract:run:{i}")]
            for i, h in enumerate(hosts)]
    rows.append([btn("返回", "cf:manage")])
    return reply("🔑 选择服务器，从其 1.sh 提取 Cloudflare 凭据：", rows,
                 calls=["store:cf_hosts"], store={"hosts": hosts})
def cf_extract_run(inp):
    hosts = lst(inp.get("hosts"))
    idx = parse_int(inp.get("idx"), None)
    if idx is None or idx < 0 or idx >= len(hosts):
        return reply("❌ 该服务器不在列表中，请重新选择。", back_kb("cf:manage"), calls=[])
    host = d(hosts[idx])
    label = s(or_val(host.get("name"), host.get("ip"), default="?"))
    if not truthy(inp.get("guard_host")):
        return reply(f"❌ 无法连接「{label}」：未配置 SSH 密钥。", back_kb("cf:manage"), calls=[])
    calls = [f"reply:提取中:{label}", "extract_cf"]
    extract = d(inp.get("extract"))
    if truthy(extract.get("error")) or has_error(inp):
        msg = s(or_val(extract.get("error"), err_text(inp), default="提取失败"))
        return reply(f"⏳ 正在从「{label}」提取…\n❌ {msg}", back_kb("cf:manage"), calls=calls)
    if not truthy(inp.get("validate", True)):
        return reply(f"⏳ 正在从「{label}」提取…\n❌ 提取到的凭据校验没通过，未保存。",
                     back_kb("cf:manage"), calls=calls + ["validate_cf"])
    masked = s(inp.get("masked")) or "***"
    return reply(f"✅ 已从「{label}」提取并保存 Cloudflare 凭据（{masked}）。",
                 zone_keyboard(inp.get("zones")), calls=calls + ["validate_cf", "save_cf", "handle_domain"])
def cf_callback(inp):
    parts = s(inp.get("data")).split(":")
    if len(parts) < 2 or parts[0] != "cf":
        return reply(PARAM_BAD, back_kb("o:menu"), calls=[])
    action = parts[1]
    if action == "cancel":
        return reply("已取消。", back_kb("o:menu"), calls=["pop:pending"])
    if action == "manage" and len(parts) == 2:
        kb = [[btn("添加凭据", "cf:add"), btn("从服务器提取", "cf:extract:pick")],
              [btn("删除凭据", "cf:delete"), btn("返回", "o:menu")]]
        status = fmt_cf_status(inp)["text"]
        return reply(status, kb, calls=[])
    if action == "add" and len(parts) == 2:
        kb = [[btn("API Token", "cf:add:token")],
              [btn("Global API Key", "cf:add:key")],
              [btn("返回", "cf:manage")]]
        return reply("🔑 选择添加方式：", kb, calls=[])
    if action == "add" and len(parts) == 3 and parts[2] in ("token", "key"):
        kind = "cf_token" if parts[2] == "token" else "cf_key"
        prompt = ("请发送 Cloudflare API Token（发送后自动删除该消息）。" if parts[2] == "token"
                  else "请发送 Cloudflare Global API Key（发送后自动删除该消息）。")
        return reply(prompt, [[btn("取消", "cf:cancel")]], calls=[],
                     pending={"kind": kind})
    if action == "delete" and len(parts) == 2:
        kb = [[btn("确认删除", "cf:delete:yes"), btn("取消", "cf:manage")]]
        return reply("🗑️ 确认删除已保存的 Cloudflare 凭据？", kb, calls=[])
    if action == "delete" and len(parts) == 3 and parts[2] == "yes":
        if s(inp.get("source")) == "file":
            return reply("⚠️ 当前凭据来自文件回落，面板删除不会清除文件凭据。",
                         back_kb("cf:manage"), calls=[])
        return reply("✅ 已删除 Cloudflare 凭据。", back_kb("cf:manage"),
                     calls=["clear_cf"])
    if action == "extract" and len(parts) == 3 and parts[2] == "pick":
        if not truthy(inp.get("extract_ready", True)):
            return reply("❌ 提取功能未就绪。", back_kb("cf:manage"), calls=[])
        return cf_extract_pick(inp)
    if action == "extract" and len(parts) == 4 and parts[2] == "run":
        if not truthy(inp.get("extract_ready", True)):
            return reply("❌ 提取功能未就绪。", back_kb("cf:manage"), calls=[])
        return cf_extract_run({**inp, "idx": parts[3]})
    return reply(PARAM_BAD, back_kb("cf:manage"), calls=[])

OPS = {
 "cf_client_state": cf_client_state, "fmt_cf_status": fmt_cf_status,
 "fmt_cf_error": fmt_cf_error, "fmt_domain_zones": fmt_domain_zones,
 "fmt_domain_record_line": fmt_domain_record_line,
 "bound_map_from_instances": bound_map_from_instances,
 "bound_map_cached": bound_map_cached, "ensure_bound_cached": ensure_bound_cached,
 "fmt_domain_records": fmt_domain_records, "resolve_zone_name": resolve_zone_name,
 "handle_domain": handle_domain, "dns_hint": dns_hint,
 "validate_dns_name": validate_dns_name,
 "validate_dns_content": validate_dns_content,
 "dns_add_summary": dns_add_summary, "show_domain_records": show_domain_records,
 "stored_domain_records": stored_domain_records, "dns_add_do": dns_add_do,
 "dns_delete_pick": dns_delete_pick, "dns_delete_confirm": dns_delete_confirm,
 "dns_delete_do": dns_delete_do, "dns_add_name_input": dns_add_name_input,
 "dns_add_content_input": dns_add_content_input,
 "domain_callback": domain_callback,
 "delete_secret_message": delete_secret_message,
 "cf_extract_pick": cf_extract_pick, "cf_extract_run": cf_extract_run,
 "cf_callback": cf_callback,
}
