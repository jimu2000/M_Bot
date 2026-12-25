"""Batch98 pure spec: tgbot/handlers_extra last5 TFTP / A1 audit-downscale /
email domains / plans (VERSION 3.52, zh). Synthetic profile/instances;
credentials only as presence flags. Side effects as markers."""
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
def confirm_kb(kind, target=""):
    cb = f"confirm:{kind}:{target}" if target else f"confirm:{kind}"
    return [[btn("✅ 确认", cb), btn("❌ 取消", "o:menu")]]

MINUTES = [15, 30, 60]
TF_KINDS = [("server", "服务器出口 IP"), ("all", "全网 0.0.0.0/0"),
            ("custom", "自定义 CIDR"), ("instance", "实例所在子网")]
TF_LABELS = dict(TF_KINDS)
A1_TARGET_OCPU = 4
A1_TARGET_MEM = 24

# --- TFTP ---
def tftp_operator(inp):
    user = inp.get("user")
    if not isinstance(user, dict):
        return ret("tftp_operator", "tg:?", value="tg:?")
    who = or_val(user.get("username"), user.get("full_name"), user.get("id"),
                 default="?")
    val = f"tg:{s(who)}"
    return ret("tftp_operator", val, value=val)

def tftp_status_lines(inp):
    st = d(inp.get("status"))
    enabled = truthy(st.get("enabled"))
    lines = ["🧱 TFTP 救砖服务",
             f"状态：{'✅ 已开启' if enabled else '⬜ 已关闭'}"]
    if enabled:
        lines.append(f"节点：{s(or_val(st.get('node'), st.get('node_ip'), default='?'))}")
        lines.append(f"到期：{s(or_val(st.get('expires'), st.get('expires_at'), default='?'))}")
        lines.append(f"来源：{s(or_val(st.get('source'), default='?'))}")
        auto = or_val(st.get("auto_off"), st.get("stop_after"), default="?")
        lines.append(f"自动关闭：{s(auto)}")
    missing = lst(st.get("missing"))
    if truthy(st.get("files_ready")) and not missing:
        lines.append("启动文件：✅ 就绪（EFI）")
    elif missing:
        lines.append("⚠️ 启动文件缺失：" + "、".join(s(m) for m in missing))
    else:
        lines.append("⚠️ 启动文件未就绪（EFI）")
    if not truthy(st.get("panel_security")):
        lines.append("⚠️ 面板安全组未放行 UDP 69")
    lines.append("说明：TFTP 使用 UDP 69，开启后仅允许指定来源访问，到期自动关闭。")
    return ret("tftp_status_lines", "\n".join(lines), lines=lines,
               enabled=enabled)

def _minutes_kb(prefix):
    kb = [[btn(f"{m} 分钟", f"{prefix}:{m}") for m in MINUTES]]
    kb.append(back_row("tf:list"))
    return kb

def tftp_minutes_keyboard(inp):
    prefix = s(or_val(inp.get("prefix"), default="tf:on"))
    return ret("tftp_minutes_keyboard", "", keyboard=_minutes_kb(prefix),
               prefix=prefix)

def _normalize(inp, raw, fallback=None):
    n = inp.get("normalized")
    if truthy(n): return s(n)
    return s(or_val(raw, default=fallback))

def tftp_resolve_source(inp):
    pending = d(inp.get("pending"))
    kind = s(or_val(pending.get("kind"), pending.get("source_kind"),
                    inp.get("kind"), default="server"))
    if kind == "all":
        return ret("tftp_resolve_source", "0.0.0.0/0", source="0.0.0.0/0",
                   kind=kind)
    if kind == "custom":
        raw = or_val(pending.get("source"), inp.get("source"))
        if not truthy(raw) and not truthy(inp.get("normalized")):
            return ret("tftp_resolve_source", "❌ 自定义来源为空。",
                       source=None, kind=kind)
        src = _normalize(inp, raw)
        return ret("tftp_resolve_source", src, source=src, kind=kind)
    if kind == "server":
        raw = or_val(inp.get("server_ip"), pending.get("server_ip"))
        if not truthy(raw) and not truthy(inp.get("normalized")):
            return ret("tftp_resolve_source", "❌ 无法获取服务器出口 IP。",
                       source=None, kind=kind)
        src = _normalize(inp, raw)
        if "/" not in src: src = src + "/32"
        return ret("tftp_resolve_source", src, source=src, kind=kind)
    if kind == "instance":
        if not truthy(inp.get("cli_present")):
            return ret("tftp_resolve_source", "❌ OCI CLI 未就绪。",
                       source=None, kind=kind)
        fw = d(inp.get("fw"))
        subnet = d(inp.get("subnet"))
        if not truthy(or_val(fw.get("subnet_id"), pending.get("subnet_id"))):
            return ret("tftp_resolve_source", "❌ 未找到实例子网。",
                       source=None, kind=kind)
        cidr = or_val(subnet.get("cidr-block"), subnet.get("cidr_block"))
        if not truthy(cidr) and not truthy(inp.get("normalized")):
            return ret("tftp_resolve_source", "❌ 子网 CIDR 为空。",
                       source=None, kind=kind)
        src = _normalize(inp, cidr)
        return ret("tftp_resolve_source", src, source=src, kind=kind)
    return ret("tftp_resolve_source", f"❌ 非法来源类型：{kind!r}。",
               source=None, kind=kind)

def handle_tftp(inp):
    st = d(inp.get("status"))
    lines = tftp_status_lines(inp)["lines"]
    if truthy(st.get("enabled")):
        kb = [[btn("🛑 关闭 TFTP", "tf:off")], back_row("o:menu")]
    else:
        kb = [[btn(label, f"tf:kind:{kind}")] for kind, label in TF_KINDS]
        kb.append(back_row("o:menu"))
    return ret("handle_tftp", "\n".join(lines), keyboard=kb,
               enabled=truthy(st.get("enabled")))

def tftp_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    answer = [{"step": "answer"}]
    st = d(inp.get("status"))
    pending = d(inp.get("pending"))
    if data == "tf:list":
        r = handle_tftp(inp)
        r["action"] = "tftp_callback"; r["calls"] = answer + r["calls"]
        return r
    if data == "tf:off":
        if not truthy(st.get("enabled")):
            return ret("tftp_callback", "TFTP 已关闭。", calls=answer,
                       keyboard=[back_row("tf:list")])
        node = s(or_val(st.get("node"), st.get("node_ip"), inp.get("node_ip"),
                        default="?"))
        source = s(or_val(st.get("source"), inp.get("source"), default="?"))
        text = (f"⚠️ 确认关闭 TFTP？\n节点：{node}\n来源：{source}\n"
                "关闭后救砖客户端将无法通过 TFTP 拉取启动文件。")
        return ret("tftp_callback", text, calls=answer,
                   keyboard=confirm_kb("tftpoff"))
    if len(parts) == 3 and parts[0] == "tf" and parts[1] == "kind":
        kind = parts[2]
        if kind not in TF_LABELS:
            return ret("tftp_callback", "❌ 参数错误，请重新打开菜单。",
                       calls=answer, keyboard=[back_row("tf:list")])
        profile = s(or_val(inp.get("profile"), pending.get("profile"),
                           default="DEFAULT"))
        region = s(or_val(inp.get("region"), pending.get("region"), default=""))
        if kind == "custom":
            p = {"kind": "custom", "profile": profile, "region": region}
            return ret("tftp_callback", "请输入允许访问 TFTP 的 CIDR（如 203.0.113.0/24）：",
                       calls=answer, keyboard=[back_row("tf:list")],
                       pending={"kind": "tf_cidr", "profile": profile, "region": region})
        if kind == "instance":
            if has_error(inp):
                return ret("tftp_callback", fmt_error(inp), calls=answer,
                           keyboard=[back_row("tf:list")])
            run = running(inp.get("instances"))
            if not run:
                return ret("tftp_callback", "没有运行中的实例。", calls=answer,
                           keyboard=[back_row("tf:list")])
            kb = [[btn(f"{name_of(i)}（{public_ip(i) or '无公网 IP'}）",
                       f"tf:inst:{n}")] for n, i in enumerate(run)]
            kb.append(back_row("tf:list"))
            return ret("tftp_callback", "选择实例（取其所在子网为来源）：",
                       calls=answer, keyboard=kb,
                       store={"tf_instances": copy.deepcopy(run)})
        p = {"kind": kind, "profile": profile, "region": region}
        return ret("tftp_callback",
                   f"来源：{TF_LABELS[kind]}。选择开启时长：",
                   calls=answer, keyboard=_minutes_kb("tf:on"),
                   pending=p)
    if len(parts) == 3 and parts[0] == "tf" and parts[1] == "inst":
        run = running(inp.get("instances")) or lst(inp.get("instances"))
        inst = strict_item(run, parse_idx(parts[2]))
        if inst is None:
            return ret("tftp_callback", "❌ 选择已过期，请重新打开菜单。",
                       calls=answer, keyboard=[back_row("tf:list")])
        inst = d(inst)
        p = {"kind": "instance", "instance_id": inst.get("id"),
             "name": name_of(inst),
             "profile": s(or_val(inp.get("profile"), pending.get("profile"),
                                 default="DEFAULT")),
             "region": s(or_val(inp.get("region"), pending.get("region"),
                                default=""))}
        return ret("tftp_callback",
                   f"实例：{p['name']}。选择开启时长：",
                   calls=answer, keyboard=_minutes_kb("tf:on"), pending=p)
    if len(parts) == 3 and parts[0] == "tf" and parts[1] == "on":
        minutes = parse_idx(parts[2])
        if minutes not in MINUTES:
            return ret("tftp_callback", "❌ 选择已过期，请重新打开菜单。",
                       calls=answer, keyboard=[back_row("tf:list")])
        kind = s(or_val(pending.get("kind"), pending.get("source_kind"),
                        default="server"))
        if kind == "custom" and not truthy(or_val(pending.get("source"),
                                                  inp.get("source"),
                                                  inp.get("normalized"))):
            return ret("tftp_callback", "❌ 选择已过期，请重新打开菜单。",
                       calls=answer, keyboard=[back_row("tf:list")])
        p = dict(pending)
        p["kind"] = kind; p["minutes"] = minutes; p["auto_off"] = minutes
        src_inp = dict(inp); src_inp["pending"] = p
        resolved = tftp_resolve_source(src_inp)
        if resolved.get("source") is None:
            return ret("tftp_callback", resolved["text"], calls=answer,
                       keyboard=[back_row("tf:list")], pending=p)
        source = resolved["source"]
        p["source"] = source
        node = s(or_val(inp.get("node_ip"), st.get("node"), st.get("node_ip"),
                        default="?"))
        lines = [f"⚠️ 确认开启 TFTP {minutes} 分钟？",
                 f"节点：{node}", f"来源：{source}（{TF_LABELS.get(kind, kind)}）",
                 "防火墙将放行 UDP 69，到期自动关闭。"]
        if source == "0.0.0.0/0":
            lines.append("⚠️ 全网放行：任何 IP 都可访问 TFTP。")
        return ret("tftp_callback", "\n".join(lines), calls=answer,
                   keyboard=confirm_kb("tftpon"), pending=p)
    return ret("tftp_callback", "❌ 参数错误，请重新打开菜单。", calls=answer,
               keyboard=[back_row("tf:list")])

# --- A1 audit / downscale ---
def a1_resolver(inp):
    cfg = d(inp.get("cfg"))
    profile = s(or_val(inp.get("profile"), cfg.get("profile"),
                       default="DEFAULT"))
    compartment = or_val(cfg.get("compartment"), cfg.get("compartment_id"),
                         inp.get("compartment"))
    return ret("a1_resolver", profile, profile=profile,
               compartment=compartment,
               calls=[{"step": "cli", "profile": profile,
                       "compartment": compartment}])

def a1_list_instances_args(inp):
    return ret("a1_list_instances_args", "",
               args={"include_shape_config": True},
               calls=[{"step": "list_instances",
                       "include_shape_config": True}])

def _accounts(result):
    result = d(result)
    accts = result.get("accounts")
    if isinstance(accts, list): return accts
    if isinstance(accts, dict):
        return [{"profile": k, **d(v)} for k, v in accts.items()]
    return []

def fmt_a1_audit(inp):
    result = d(inp.get("result"))
    summary = d(result.get("summary"))
    total = num(or_val(summary.get("total"), result.get("total")), 0)
    over = num(or_val(summary.get("over"), result.get("over")), 0)
    lines = [f"📊 A1 免费额度体检：共 {s(total)} 个账号，超额 {s(over)} 个"]
    for acct in _accounts(result):
        acct = d(acct)
        label = s(or_val(acct.get("label"), acct.get("profileLabel"),
                         acct.get("profile"), default="?"))
        if not truthy(acct.get("ok", True)) or truthy(acct.get("error")):
            lines.append(f"• {label}：查询失败（{s(or_val(acct.get('error'), default='?'))}）")
            continue
        used_ocpu = s(or_val(acct.get("used_ocpu"), acct.get("ocpu"),
                             acct.get("used"), default="?"))
        cap_ocpu = s(or_val(acct.get("cap_ocpu"), acct.get("cap"),
                            default=A1_TARGET_OCPU))
        used_mem = s(or_val(acct.get("used_mem"), acct.get("memory"),
                            acct.get("mem"), default="?"))
        cap_mem = s(or_val(acct.get("cap_mem"), default=A1_TARGET_MEM))
        mark = " ⚠️ 超额" if truthy(acct.get("over")) else ""
        lines.append(f"• {label}：OCPU {used_ocpu}/{cap_ocpu}，"
                     f"内存 {used_mem}/{cap_mem} GB{mark}")
    return ret("fmt_a1_audit", "\n".join(lines), lines=lines)

def handle_a1_audit(inp):
    if has_error(inp):
        return ret("handle_a1_audit", fmt_error(inp),
                   keyboard=[back_row("o:menu")])
    result = d(inp.get("result"))
    profiles = lst(inp.get("profiles"))
    calls = []
    for p in sorted(s(x) for x in profiles):
        calls.append({"step": "audit", "profile": p,
                      "resolver": a1_resolver({"profile": p})["profile"],
                      "include_shape_config": True})
    kb = []
    for acct in _accounts(result):
        acct = d(acct)
        if truthy(acct.get("over")):
            label = s(or_val(acct.get("label"), acct.get("profileLabel"),
                             acct.get("profile"), default="?"))
            kb.append([btn(f"📉 {label} 降配到 {A1_TARGET_OCPU} 核/"
                           f"{A1_TARGET_MEM} GB",
                           f"a1:down:{s(or_val(acct.get('profile'), default=label))}")])
    kb.append(back_row("o:menu"))
    return ret("handle_a1_audit", fmt_a1_audit(inp)["text"], keyboard=kb,
               calls=calls, store={"a1_audit": copy.deepcopy(result)})

def a1_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    answer = [{"step": "answer"}]
    if len(parts) != 3 or parts[0] != "a1" or parts[1] != "down":
        return ret("a1_callback", "❌ 参数错误，请重新打开菜单。",
                   calls=answer, keyboard=[back_row("o:menu")])
    profile = parts[2]
    acct = None
    for a in _accounts(inp.get("result")):
        a = d(a)
        if s(or_val(a.get("profile"), a.get("label"),
                    a.get("profileLabel"))) == profile:
            acct = a; break
    if acct is None or not truthy(acct.get("over")):
        return ret("a1_callback", "❌ 选择已过期，请重新体检。",
                   calls=answer, keyboard=[back_row("o:menu")])
    if has_error(inp):
        return ret("a1_callback", fmt_error(inp), calls=answer,
                   keyboard=[back_row("o:menu")])
    raw = lst(inp.get("raw_instances"))
    names = {s(d(i).get("id")): s(or_val(d(i).get("display_name"),
                                         d(i).get("name"), default="?"))
             for i in raw}
    plan = d(inp.get("plan"))
    if not truthy(plan.get("feasible", True)):
        reason = s(or_val(plan.get("reason"), default="方案不可行"))
        return ret("a1_callback", f"❌ {reason}", calls=answer,
                   keyboard=[back_row("o:menu")])
    actions = lst(plan.get("actions"))
    if not actions:
        return ret("a1_callback", "无需降配，已在免费额度内。",
                   calls=answer, keyboard=[back_row("o:menu")])
    label = s(or_val(acct.get("label"), acct.get("profileLabel"),
                     acct.get("profile"), default="?"))
    lines = [f"📉 {label} 降配计划：目标 {A1_TARGET_OCPU} 核/"
             f"{A1_TARGET_MEM} GB，共 {len(actions)} 台"]
    for act in actions:
        act = d(act)
        iid = s(or_val(act.get("instance_id"), act.get("id"), default=""))
        nm = s(or_val(act.get("name"), names.get(iid), iid, default="?"))
        frm = s(or_val(act.get("from"), act.get("current"), default="?"))
        to = s(or_val(act.get("to"), act.get("target"), default="?"))
        lines.append(f"• {nm}：{frm} → {to}")
    lines.append("只降配、不删除，完成后通知。")
    pending = {"profile": profile, "plan": copy.deepcopy(plan),
               "chat_id": inp.get("chat_id")}
    return ret("a1_callback", "\n".join(lines), calls=answer,
               keyboard=confirm_kb("a1downscale"), pending=pending)

def run_a1_downscale(inp):
    profile = s(or_val(inp.get("profile"), default="DEFAULT"))
    plan = d(inp.get("plan"))
    logs = []
    calls = [{"step": "resize", "profile": profile,
              "plan": copy.deepcopy(plan),
              "token_present": truthy(inp.get("token_present")),
              "chat_id": inp.get("chat_id")}]
    stage = err_stage(inp)
    notify_err = truthy(inp.get("notify_error"))
    if stage == "execute" or (has_error(inp) and stage not in ("notify",)):
        exc = err_text(inp) or "execute failed"
        logs.append(f"a1 downscale failed {profile}: {exc}")
        calls.append({"step": "notify", "group": "a1-downscale",
                      "dual": True, "chat_id": inp.get("chat_id"),
                      "text": f"⚠️ {profile} A1 降配失败：{exc}"})
        if notify_err:
            logs.append("notify failed: NotifyError")
        return ret("run_a1_downscale",
                   f"⚠️ {profile} A1 降配失败：{exc}",
                   calls=calls, logs=logs)
    text = f"✅ {profile} A1 降配完成（只降配、未删除）。"
    calls.append({"step": "notify", "group": "a1-downscale", "dual": True,
                  "chat_id": inp.get("chat_id"), "text": text})
    if stage == "notify" or notify_err:
        logs.append("notify failed: NotifyError")
    return ret("run_a1_downscale", text, calls=calls, logs=logs)

# --- email domains ---
def handle_email_domains(inp):
    if has_error(inp):
        return ret("handle_email_domains", fmt_error(inp),
                   keyboard=[back_row("o:menu")])
    domains = lst(inp.get("domains"))
    kb = [[btn("➕ 新增域名", "em:new")]]
    for n, dom in enumerate(domains):
        dom = d(dom)
        label = s(or_val(dom.get("name"), dom.get("domain"), dom.get("id"),
                         default="?"))
        kb.append([btn(label, f"em:detail:{n}")])
    kb.append(back_row("o:menu"))
    if domains:
        text = f"📧 邮件域名（{len(domains)} 个）\n点下方按钮查看 DKIM 状态或删除。"
    else:
        text = "📧 暂无邮件域名，点「新增域名」添加。"
    return ret("handle_email_domains", text, keyboard=kb,
               store={"em_domains": copy.deepcopy(domains)})

def email_domains_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    answer = [{"step": "answer"}]
    domains = lst(inp.get("domains"))
    if data == "em:list":
        r = handle_email_domains(inp)
        r["action"] = "email_domains_callback"
        r["calls"] = answer + r["calls"]
        return r
    if data == "em:new":
        return ret("email_domains_callback",
                   "请输入要添加的邮件域名（如 example.com）：",
                   calls=answer, keyboard=[back_row("em:list")],
                   pending={"kind": "em_domain"})
    if len(parts) == 3 and parts[0] == "em" and parts[1] in ("detail", "del"):
        dom = strict_item(domains, parse_idx(parts[2]))
        if dom is None:
            return ret("email_domains_callback", "❌ 选择已过期，请重新打开菜单。",
                       calls=answer, keyboard=[back_row("em:list")])
        dom = d(dom)
        name = s(or_val(dom.get("name"), dom.get("domain"), dom.get("id"),
                        default="?"))
        if parts[1] == "del":
            pending = {"id": dom.get("id"), "name": name}
            return ret("email_domains_callback",
                       f"⚠️ 确认删除邮件域名 {name}？DKIM 与发件配置将一并失效。",
                       calls=answer, keyboard=confirm_kb("delemaildomain"),
                       pending=pending)
        if has_error(inp):
            return ret("email_domains_callback", fmt_error(inp),
                       calls=answer, keyboard=[back_row("em:list")])
        status = d(inp.get("status"))
        active = truthy(or_val(status.get("active"), dom.get("active")))
        dkims = lst(or_val(status.get("dkims"), dom.get("dkims")))
        lines = [f"📧 {name}",
                 f"状态：{'✅ 已生效' if active else '⬜ 未生效'}"]
        if dkims:
            for dk in dkims:
                dk = d(dk)
                sel = s(or_val(dk.get("selector"), dk.get("name"),
                               default="无"))
                st = s(or_val(dk.get("state"), dk.get("status"),
                              default="无"))
                lines.append(f"• DKIM selector {sel}：{st}")
        else:
            lines.append("• DKIM：无（未生效）")
        kb = [[btn("🗑️ 删除域名", f"em:del:{parts[2]}")],
              back_row("em:list")]
        return ret("email_domains_callback", "\n".join(lines), calls=answer,
                   keyboard=kb)
    return ret("email_domains_callback", "❌ 参数错误，请重新打开菜单。",
               calls=answer, keyboard=[back_row("em:list")])

# --- plans ---
def _fmt_plans(plans):
    if not plans:
        return "🗓️ 还没有定时开机计划，可在面板任务页创建。"
    lines = [f"🗓️ 定时开机计划（{len(plans)} 个）"]
    for p in plans:
        p = d(p)
        shape = s(or_val(p.get("shape"), default="?"))
        if shape.startswith("VM.Standard."):
            shape = shape[len("VM.Standard."):]
        mark = "✅" if truthy(p.get("enabled")) else "⏸️"
        mem = or_val(p.get("memory_gb"), p.get("memory"),
                     p.get("memoryInGBs"), default="?")
        lines.append(f"{mark} {s(or_val(p.get('id'), default='?'))} "
                     f"{shape} cron={s(or_val(p.get('cron'), default='?'))} "
                     f"{s(or_val(p.get('ocpus'), default='?'))} 核/"
                     f"{s(mem)} GB")
    lines.append("点下方按钮启用/停用或删除。")
    return "\n".join(lines)

def _plan_kb(plans):
    kb = []
    for p in plans:
        p = d(p)
        pid = s(or_val(p.get("id"), default="?"))
        label = "停用" if truthy(p.get("enabled")) else "启用"
        kb.append([btn(f"{label} {pid}", f"pl:toggle:{pid}"),
                   btn(f"🗑️ {pid}", f"pl:delete:{pid}")])
    kb.append(back_row("o:menu"))
    return kb

def handle_plans(inp):
    plans = lst(inp.get("plans"))
    return ret("handle_plans", _fmt_plans(plans), keyboard=_plan_kb(plans),
               store={"plans": copy.deepcopy(plans)})

def plan_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":", 2)
    answer = [{"step": "answer"}]
    if len(parts) != 3 or parts[0] != "pl":
        return ret("plan_callback", "❌ 参数错误，请重新打开菜单。",
                   calls=answer, keyboard=[back_row("o:menu")])
    action, pid = parts[1], parts[2]
    plan = inp.get("plan")
    if not isinstance(plan, dict):
        for p in lst(inp.get("plans")):
            if s(d(p).get("id")) == pid:
                plan = p; break
    if not isinstance(plan, dict):
        return ret("plan_callback", "❌ 计划不存在，请重新打开菜单。",
                   calls=answer, keyboard=[back_row("o:menu")])
    plan = d(plan)
    if action == "toggle":
        new_enabled = not truthy(plan.get("enabled"))
        updated = inp.get("updated")
        plans = lst(updated) if isinstance(updated, list) else [dict(plan, enabled=new_enabled)]
        calls = answer + [{"step": "set_enabled", "id": pid,
                           "enabled": new_enabled}]
        state = "已启用" if new_enabled else "已停用"
        return ret("plan_callback",
                   f"✅ 计划 {pid} {state}。\n" + _fmt_plans(plans),
                   calls=calls, keyboard=_plan_kb(plans),
                   enabled=new_enabled)
    if action == "delete":
        shape = s(or_val(plan.get("shape"), default="?"))
        if shape.startswith("VM.Standard."):
            shape = shape[len("VM.Standard."):]
        mem = or_val(plan.get("memory_gb"), plan.get("memory"),
                     plan.get("memoryInGBs"), default="?")
        text = (f"⚠️ 确认删除计划 {pid}？\n{shape} "
                f"cron={s(or_val(plan.get('cron'), default='?'))} "
                f"{s(or_val(plan.get('ocpus'), default='?'))} 核/{s(mem)} GB")
        return ret("plan_callback", text, calls=answer,
                   keyboard=confirm_kb("delplan", pid),
                   register={"kind": "delplan", "target": pid})
    return ret("plan_callback", "❌ 参数错误，请重新打开菜单。",
               calls=answer, keyboard=[back_row("o:menu")])

OPS = {
    "tftp_operator": tftp_operator,
    "tftp_status_lines": tftp_status_lines,
    "tftp_minutes_keyboard": tftp_minutes_keyboard,
    "tftp_resolve_source": tftp_resolve_source,
    "handle_tftp": handle_tftp,
    "tftp_callback": tftp_callback,
    "a1_resolver": a1_resolver,
    "a1_list_instances_args": a1_list_instances_args,
    "fmt_a1_audit": fmt_a1_audit,
    "handle_a1_audit": handle_a1_audit,
    "a1_callback": a1_callback,
    "run_a1_downscale": run_a1_downscale,
    "handle_email_domains": handle_email_domains,
    "email_domains_callback": email_domains_callback,
    "handle_plans": handle_plans,
    "plan_callback": plan_callback,
}
