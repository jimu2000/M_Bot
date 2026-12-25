"""Batch93 pure spec: tgbot/handlers_extra middle7 A1 health / delete
precheck / confirm entries (VERSION 3.52, zh). Synthetic inputs;
credentials only as presence flags. Side effects as markers."""
DEFAULT_OCPUS = 1
DEFAULT_MEMORY_GB = 6
DEFAULT_BOOT_GB = 47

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
def err_text(inp):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=""))
def fmt_error(inp):
    return "❌ " + (err_text(inp) or "操作失败，请稍后再试。")
def btn(text, data): return {"text": text, "callback_data": data}
def back_kb(data="o:menu", text="返回"): return [[btn(text, data)]]
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text,
         "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"),
                    item.get("display-name"), default=default))
def protected_text(name):
    return f"❌「{name}」是受保护的高级管理员账号，不能在 M_Bot 里修改、删除或增删凭据。"
def denied_text(inp):
    v = inp.get("denied")
    if isinstance(v, str) and v: return v
    return "❌ 当前账号没有权限执行该操作。" if truthy(v) else ""
def tail(v, n=12):
    t = s(v)
    return t[-n:] if len(t) > n else t

# --- A1 health ---
SEV_MARK = {"critical": "🔴", "high": "🔴", "warning": "🟡",
            "medium": "🟡", "info": "🔵", "low": "🔵"}
def fmt_a1_health(inp):
    result = d(inp.get("result"))
    profile = s(or_val(inp.get("profile"), result.get("profile"), default="DEFAULT"))
    suggestions = lst(result.get("suggestions"))
    overall = truthy(result.get("overall_ok")) if "overall_ok" in result else not suggestions
    lines = [f"🩺 A1 体检（{profile}）",
             "✅ 未发现问题。" if overall else "⚠️ 发现以下问题："]
    for item in suggestions:
        item = d(item)
        mark = SEV_MARK.get(s(item.get("severity")).lower(), "•")
        lines.append(f"{mark} {s(item.get('message'))}".rstrip())
    return reply("\n".join(lines), back_kb("o:menu"), profile=profile,
                 overall_ok=overall, count=len(suggestions))
def a1_health_handler(inp):
    if stage(inp) or truthy(inp.get("error")):
        return reply(fmt_error(inp), back_kb("o:menu"), calls=["a1_health_check"])
    r = fmt_a1_health(inp); r["calls"] = ["a1_health_check"]; return r

# --- fresh precheck / locked deletes ---
def fresh_precheck(inp):
    user = d(inp.get("user"))
    if stage(inp):
        return reply("❌ 无法重新确认用户状态，请稍后再试。", back_kb("o:users"),
                     error="无法重新确认", calls=["list_users"])
    fresh = None
    for u in lst(inp.get("fresh_users")):
        if d(u).get("id") == user.get("id") and truthy(user.get("id")):
            fresh = d(u); break
    if fresh is None and "fresh_users" in inp:
        return reply("❌ 该用户已不存在。", back_kb("o:users"),
                     error="已不存在", calls=["list_users"])
    fresh = fresh if fresh is not None else user
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(fresh)), back_kb("o:users"),
                     error="protected", calls=["list_users"])
    if truthy(inp.get("current")):
        display = s(or_val(inp.get("display"), default=name_of(user)))
        return reply(f"❌ 不能删除当前 API 用户「{display}」。", back_kb("o:users"),
                     error="current", calls=["list_users"])
    if truthy(inp.get("last_admin")):
        return reply("❌ 该用户是最后一个管理员，不能删除。", back_kb("o:users"),
                     error="last_admin", calls=["list_users"])
    return {"ok": True, "action": "precheck", "text": "", "keyboard": [],
            "error": None, "user": fresh, "calls": ["list_users"]}
def fresh_precheck_async(inp):
    return {"ok": True, "action": "precheck_async", "text": "", "keyboard": [],
            "calls": ["sync_cli", "tenancy", "fresh_precheck"],
            "user": d(inp.get("user")),
            "current": truthy(inp.get("current")),
            "display": s(or_val(inp.get("display"), default=""))}
def locked_delete_user(inp):
    if truthy(inp.get("error")) or stage(inp):
        msg = err_text(inp) or "删除预检失败。"
        return reply(f"❌ {msg}", back_kb("o:users"), deleted=False,
                     error=msg, calls=["lock", "precheck"])
    return reply("✅ 用户已删除。", back_kb("o:users"), deleted=True, error=None,
                 calls=["lock", "precheck", "delete_user", "caller", "tenancy"])
def _locked_delete(inp, kind, label):
    item = d(inp.get(kind))
    return reply(f"✅ {label}「{name_of(item)}」已删除。", back_kb("o:users"),
                 deleted=True, error=None,
                 calls=["lock", f"delete_{kind}", "tenancy", "caller"],
                 target=s(or_val(item.get("id"), default="")))
def locked_delete_group(inp): return _locked_delete(inp, "group", "组")
def locked_delete_policy(inp): return _locked_delete(inp, "policy", "策略")
def locked_remove(inp):
    user = d(inp.get("user")); group = d(inp.get("group"))
    gname = s(or_val(inp.get("group_name"), group.get("name"), default="")) or None
    return reply(f"✅ 已把「{name_of(user)}」移出组「{gname or '?'}」。",
                 back_kb("o:users"), removed=True, group_name=gname,
                 calls=["lock", "remove_from_group", "tenancy", "caller"])
def confirmed_target(inp):
    confirmed = inp.get("confirmed")
    if not truthy(confirmed):
        return reply("❌ 确认已失效，请重新打开菜单。", back_kb(),
                     error="失效", target=None)
    resolved = s(or_val(inp.get("resolved"), default=""))
    if resolved != s(confirmed):
        return reply("❌ 目标不一致，已取消操作。", back_kb(),
                     error="不一致", target=None)
    return {"ok": True, "action": "target", "text": "", "keyboard": [],
            "error": None, "target": s(confirmed)}

# --- confirm entry / gates ---
def confirm_entry(inp):
    handled = truthy(inp.get("handled"))
    calls = ["confirm_inner"]
    if handled and truthy(inp.get("chat")) and truthy(inp.get("query")):
        calls += ["delete_query_message", "delete_prompts"]
    return {"ok": True, "action": "confirm", "text": "", "keyboard": [],
            "handled": handled, "returned": handled, "calls": calls,
            "confirm_action": s(or_val(inp.get("action"), default="")),
            "idx": parse_int(inp.get("idx"), -1)}
def confirm_gates(inp):
    action = s(or_val(inp.get("action"), default=""))
    idx = parse_int(inp.get("idx"), -1)
    tail_v = s(or_val(inp.get("tail"), default=""))
    if truthy(inp.get("profile_error")):
        return reply(f"❌ {s(inp.get('profile_error'))}", back_kb(),
                     handled=True, gate="profile")
    if "nonce_ok" in inp and not truthy(inp.get("nonce_ok")):
        return reply(f"❌ {s(or_val(inp.get('nonce_error'), default='确认链接已失效，请重新打开菜单。'))}",
                     back_kb(), handled=True, gate="nonce")
    if truthy(inp.get("reauth_required")) and not truthy(inp.get("reauth_valid")):
        pending = {"kind": "reauth", "action": action, "idx": idx,
                   "tail": tail_v, "created": inp.get("now"), "attempts": 0}
        return reply("🔐 该操作需要重新输入管理员密码确认。", back_kb("x", "❌ 取消"),
                     handled=True, gate="reauth", pending=pending)
    if "consume_ok" in inp and not truthy(inp.get("consume_ok")):
        return reply(f"❌ {s(or_val(inp.get('consume_error'), default='确认已失效，请重新打开菜单。'))}",
                     back_kb(), handled=True, gate="consume")
    r = confirmed_target(inp) if "confirmed" in inp else {
        "ok": True, "action": "target", "text": "", "keyboard": [],
        "error": None, "target": tail_v}
    r["handled"] = True; r["gate"] = "ok"; return r
def confirm_resetadminpw(inp):
    return {"ok": True, "action": "execute", "text": "", "keyboard": [],
            "executed": True, "calls": ["reset_admin_password"]}

# --- changeip ---
def confirm_changeip(inp):
    inst = inp.get("inst")
    if not truthy(inst):
        return reply("❌ 实例列表已过期，请重新打开菜单。", back_kb(),
                     calls=["gone"])
    inst = d(inst); draft = d(inp.get("draft"))
    prefix = s(or_val(draft.get("prefix"), inp.get("prefix"), default=""))
    retries = parse_int(or_val(draft.get("retries"), draft.get("max_retries"),
                               inp.get("retries"), default=None), 10)
    if retries is None or retries <= 0: retries = 10
    name = name_of(inst)
    old_ip = s(or_val(inst.get("public_ip"), inp.get("old_ip"), default=""))
    calls = ["register_change_ip", "stop_watcher"]
    if truthy(inp.get("progress_msg")):
        calls.append("store_task_progress")
    base = {"name": name, "old_ip": old_ip, "prefix": prefix,
            "retries": retries, "calls": calls}
    stop_kb = [[btn("🛑 停止换 IP", "changeip:stop")]]
    if stage(inp):
        cancelled = truthy(d(inp.get("record")).get("cancelled"))
        text = fmt_error(inp)
        return reply(text, stop_kb, **base, updated="cancelled" if cancelled else "failed",
                     edit=truthy(inp.get("progress_msg")))
    result = inp.get("result")
    dns_names = [s(x) for x in lst(d(inp.get("dns")).get("updated"))]
    if isinstance(result, dict):
        if truthy(result.get("stopped")) or truthy(result.get("cancelled")):
            cur = s(or_val(result.get("current"), result.get("new"), default="?"))
            attempts = parse_int(result.get("attempts"), 0)
            return reply(f"🛑 换 IP 已停止。当前 IP：{cur}（尝试 {attempts} 次）",
                         stop_kb, **base, updated="cancelled",
                         edit=truthy(inp.get("progress_msg")))
        new_ip = s(or_val(result.get("new"), default="?"))
        attempts = parse_int(result.get("attempts"), 1)
        matched = truthy(result.get("matched")) if "matched" in result else True
        hit = bool(prefix) and new_ip.startswith(prefix)
        lines = [f"✅ 换 IP 完成：{old_ip or '—'} → {new_ip}（尝试 {attempts} 次）"]
        if prefix:
            lines.append("🎯 已命中目标前缀。" if (matched and hit) else "⚠️ 未命中目标前缀。")
        if dns_names:
            lines.append("🌐 DNS 已同步：" + "、".join(dns_names))
        bark = {"title": "换 IP 完成", "body": f"{name} {old_ip or '—'} → {new_ip}"}
        return reply("\n".join(lines), stop_kb, **base, updated="done",
                     new_ip=new_ip, attempts=attempts, matched=matched and hit if prefix else matched,
                     bark=bark, edit=truthy(inp.get("progress_msg")))
    if isinstance(result, str) and result:
        return reply(f"✅ 换 IP 完成：{result}", stop_kb, **base,
                     updated="done", new_ip=result)
    # failed / pending retry
    err = err_text(inp)
    lines = [f"❌ 换 IP 未完成：{old_ip or '—'}"]
    if err: lines.append(err)
    if dns_names: lines.append("🌐 DNS 已同步：" + "、".join(dns_names))
    kb = [[btn("🔁 重试换 IP", "changeip:retry")], [btn("返回", "o:menu")]]
    return reply("\n".join(lines), kb, **base, updated="failed",
                 pending={"kind": "changeip", "old_ip": old_ip, "prefix": prefix})

# --- resize / deletes ---
def confirm_resize(inp):
    inst = inp.get("inst"); target = d(inp.get("target"))
    if not truthy(inst) or not truthy(target):
        return reply("❌ 列表已过期，请重新打开菜单。", back_kb(), error="expired")
    ocpus = parse_int(or_val(target.get("ocpus"), default=None), 0)
    memory = parse_int(or_val(target.get("memoryInGBs"), target.get("memory"), default=None), 0)
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["update_shape"])
    return reply(f"✅「{name_of(inst)}」已调整为 {ocpus} OCPU / {memory}GB。",
                 back_kb(), calls=["update_shape"], ocpus=ocpus, memory=memory)
def _del_one(inp, key, label):
    item = inp.get(key)
    if not truthy(item):
        return reply(f"❌ {label}不存在或已过期。", back_kb(), error="不存在")
    if "confirmed" in inp and truthy(inp.get("confirmed")) is False:
        return reply("❌ 确认已失效，请重新打开菜单。", back_kb(), error="失效")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=[f"delete_{key}"])
    return reply(f"✅ {label}「{name_of(item)}」已删除。", back_kb(),
                 calls=[f"delete_{key}"], deleted=True)
def confirm_delvol(inp): return _del_one(inp, "vol", "卷")
def confirm_delbb(inp): return _del_one(inp, "backup", "备份")
def _del_sel(inp, pop_key):
    idx = s(or_val(inp.get("idx"), default=""))
    parts = [p.strip() for p in idx.split(",") if p.strip() != ""]
    indices = []
    for p in parts:
        v = parse_int(p, None)
        if v is None:
            return reply("❌ 参数错误，请重新打开菜单。", back_kb(), error="参数")
        indices.append(v)
    backups = lst(inp.get("backups"))
    results = lst(inp.get("results"))
    deleted, failed = [], []
    for pos, i in enumerate(indices):
        if i < 0 or i >= len(backups):
            failed.append(f"下标 {i} 已过期"); continue
        item = d(backups[i])
        res = d(results[pos]) if pos < len(results) else {}
        if truthy(res.get("error")) or truthy(res.get("failed")):
            failed.append(f"{name_of(item)}：{s(or_val(res.get('error'), default='删除失败'))}")
        else:
            deleted.append(name_of(item))
    if not deleted and not failed:
        return reply("没有删除任何备份。", back_kb(), deleted=[], failed=[],
                     calls=[f"pop_{pop_key}"])
    lines = [f"✅ 已删除 {len(deleted)} 个备份：" + "、".join(deleted)] if deleted else []
    if failed: lines.append("❌ 失败：" + "；".join(failed))
    return reply("\n".join(lines), back_kb(), deleted=deleted, failed=failed,
                 calls=[f"pop_{pop_key}", "delete_backups"])
def confirm_delbbsel(inp): return _del_sel(inp, "selected")
def confirm_delibbsel(inp): return _del_sel(inp, "ib_selected")
def confirm_deloldestbb(inp):
    vol = inp.get("vol")
    if not truthy(vol):
        return reply("❌ 卷不存在或已过期。", back_kb(), error="不存在")
    oldest = inp.get("oldest")
    if not truthy(oldest):
        return reply("没有可删除的旧备份。", back_kb(), deleted=False)
    if stage(inp):
        return reply(fmt_error(inp), back_kb(),
                     calls=["delete_oldest", "create_backup"])
    new = d(inp.get("backup"))
    return reply(f"✅ 已删除最旧备份「{name_of(oldest)}」，新备份「{name_of(new)}」创建中，"
                 f"卷「{name_of(vol)}」继续监控。", back_kb(),
                 calls=["delete_oldest", "create_backup", "watch"], deleted=True)

# --- restore / bootswap / bootshrink confirm ---
def confirm_restorebb(inp):
    backup = inp.get("backup")
    if not truthy(backup):
        return reply("❌ 备份不存在或已过期。", back_kb(), error="不存在")
    backup = d(backup)
    name = s(or_val(inp.get("name"), default=""))
    if not name:
        return reply("❌ 恢复名称已过期，请重新操作。", back_kb(), error="过期")
    detected = d(inp.get("detected"))
    shape = s(or_val(detected.get("shape"), inp.get("shape"),
                     default="VM.Standard.A1.Flex"))
    ocpus = parse_int(or_val(detected.get("ocpus"), inp.get("ocpus"), default=None), None)
    memory = parse_int(or_val(detected.get("memory"), detected.get("memoryInGBs"),
                              inp.get("memory"), default=None), None)
    if "Flex" in shape:
        if ocpus is None: ocpus = DEFAULT_OCPUS
        if memory is None: memory = DEFAULT_MEMORY_GB
    if stage(inp) == "capacity" or truthy(inp.get("cap_error")):
        return reply("❌ A1 免费额度不足，无法恢复。", back_kb(), error="capacity")
    can = inp.get("can")
    if isinstance(can, dict) and not truthy(can.get("ok", True)):
        return reply(f"❌ 配额不足：{s(or_val(can.get('reason'), default='额度不够'))}",
                     back_kb(), error="quota")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["can_launch"])
    ad = s(or_val(inp.get("ad"), inp.get("availability_domain"), default=""))
    if not ad or "占位" in ad or ad in ("AD-1-placeholder",):
        return reply("❌ 可用域未配置，无法恢复。", back_kb(), error="ad")
    subnet = s(or_val(inp.get("subnet"), default=""))
    if "占位" in subnet:
        return reply("❌ 子网未配置，无法恢复。", back_kb(), error="subnet")
    keys = s(or_val(inp.get("keys"), default=""))
    if "占位" in keys: keys = ""
    result = d(inp.get("result"))
    inst_id = s(or_val(result.get("id"), result.get("instance_id"), default=""))
    boot_gb = parse_int(or_val(backup.get("size"), inp.get("boot_gb"), default=None), DEFAULT_BOOT_GB)
    return reply(f"✅ 已恢复「{name}」（{shape}），实例 …{tail(inst_id)}。",
                 back_kb(), calls=["restore_backup"], shape=shape,
                 ocpus=ocpus, memory=memory, boot_gb=boot_gb,
                 keys_present=bool(keys), public_ip=truthy(inp.get("public", True)))
def confirm_bootswap(inp):
    backups = lst(inp.get("backups")); inst = inp.get("inst")
    bidx = parse_int(inp.get("idx"), -1)
    if not truthy(inst) or bidx is None or bidx < 0 or bidx >= len(backups):
        return reply("❌ 选择已过期，请重新打开菜单。", back_kb(), error="过期")
    backup = d(backups[bidx]); inst = d(inst)
    space = d(inp.get("space"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["check_space"])
    if space and not truthy(space.get("ok", True)):
        return reply(f"❌ 硬盘额度不足：剩余 {parse_int(space.get('remaining'), 0)}GB，"
                     f"需要 {parse_int(or_val(space.get('need'), backup.get('size'), default=None), 0)}GB。",
                     back_kb(), error="quota")
    if truthy(inp.get("running")):
        return reply("⏳ 正在换盘，请等待完成。", back_kb(), running=True)
    if truthy(inp.get("thread_error")):
        return reply("❌ 换盘任务启动失败。", back_kb(), calls=["discard_running"])
    return reply(f"🔄 开始换盘：「{name_of(inst)}」← 备份「{name_of(backup)}」。",
                 back_kb(), calls=["add_running", "start_thread"],
                 token_present=truthy(inp.get("token_present")),
                 chat=inp.get("chat"), daemon=True)
def confirm_bootshrink(inp):
    plan = d(inp.get("plan"))
    if not truthy(plan.get("instance_id")) and not truthy(plan.get("instance")):
        return reply("❌ 缩容计划已过期，请重新操作。", back_kb(), error="过期")
    if truthy(inp.get("running")):
        return reply("⏳ 正在缩容，请等待完成。", back_kb(), running=True)
    helper = inp.get("helper")
    if truthy(plan.get("helper_id")) and not truthy(helper):
        return reply("❌ 辅助实例记录已过期，请重新操作。", back_kb(), error="过期")
    host = s(or_val(inp.get("ssh_host"), default="")) or None
    if host is None:
        err = s(or_val(inp.get("ssh_error"), default="未知错误"))
        return reply(f"❌ 无法连接辅助实例「{name_of(helper)}」：{err}，缩容未开始。",
                     back_kb(), calls=["discard_running"], started=False)
    if truthy(inp.get("thread_error")):
        return reply("❌ 缩容任务启动失败。", back_kb(), calls=["discard_running"])
    old_gb = parse_int(or_val(plan.get("old_size"), plan.get("old_gb"), default=None), 0)
    new_gb = parse_int(or_val(plan.get("new_size"), plan.get("new_gb"), default=None), 0)
    return reply(f"🔄 开始缩容：{old_gb}GB → {new_gb}GB。", back_kb(),
                 calls=["add_running", "start_thread"], host=host,
                 chat=inp.get("chat"), daemon=True)
def confirm_delmfa(inp):
    if denied_text(inp):
        return reply(denied_text(inp), back_kb("o:users"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=["list_mfa"])
    devices = lst(inp.get("devices"))
    if not devices:
        return reply("没有任何 MFA 设备。", back_kb("o:users"), deleted=[])
    results = lst(inp.get("results"))
    deleted, failed = [], []
    for pos, dev in enumerate(devices):
        dev = d(dev)
        res = d(results[pos]) if pos < len(results) else {}
        label = name_of(dev, s(or_val(dev.get("id"), default="?")))
        if truthy(res.get("error")) or truthy(res.get("failed")):
            failed.append(label)
        else:
            deleted.append(label)
    lines = [f"✅ 已删除 {len(deleted)} 个 MFA 设备。"]
    if failed:
        lines.append("❌ 以下设备删除失败，请手动处理：" + "、".join(failed))
    return reply("\n".join(lines), back_kb("o:users"), deleted=deleted,
                 failed=failed, calls=["delete_mfa"])
def confirm_rename(inp):
    inst = inp.get("inst"); new_name = s(or_val(inp.get("new_name"), default=""))
    if not truthy(inst) or not new_name:
        return reply("❌ 列表已过期，请重新打开菜单。", back_kb(), error="expired")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["rename_instance"])
    return reply(f"✅ 已改名：「{name_of(inst)}」→「{new_name}」。",
                 back_kb(), calls=["rename_instance", "pop_pending"])
def confirm_dd(inp):
    inst = inp.get("inst")
    if not truthy(inst):
        return reply("❌ 实例列表已过期，请重新打开菜单。", back_kb(), error="gone")
    if not truthy(inp.get("password_present")):
        return reply(f"🔐 DD「{name_of(inst)}」需要先输入 root 密码。",
                     back_kb("x", "❌ 取消"),
                     pending={"kind": "dd_password", "idx": parse_int(inp.get("idx"), -1)},
                     need_password=True)
    return reply(f"💿 开始 DD「{name_of(inst)}」。", back_kb(),
                 calls=["dd_start"], password_present=True)
VERBS = {"start": "开机", "stop": "关机", "restart": "重启", "terminate": "删除"}
def confirm_batch(inp):
    action = s(or_val(inp.get("action"), default="")).replace("batch", "", 1)
    instances = lst(inp.get("instances"))
    selected = sorted([parse_int(x, -1) for x in lst(inp.get("selected"))])
    chosen = [d(instances[i]) for i in selected if 0 <= i < len(instances)]
    if not chosen:
        return reply("❌ 选择已过期，请重新打开菜单。", back_kb(), error="过期")
    if action == "terminate":
        ids = sorted(s(or_val(c.get("id"), default="")) for c in chosen)
        target = ",".join(ids)
        if "confirmed" in inp and s(inp.get("confirmed")) != target:
            return reply("❌ 目标不一致，已取消操作。", back_kb(), error="不一致")
    if action not in VERBS:
        return reply("❌ 未知批量动作。", back_kb(), error="unknown")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=[f"batch_{action}"])
    names = [name_of(c) for c in chosen]
    return reply(f"✅ 批量{VERBS[action]}完成：{'、'.join(names)}。",
                 back_kb(), calls=[f"batch_{action}", "pop_selected", "pop_pending"],
                 names=names, verb=VERBS[action])
def confirm_delbucket(inp):
    buckets = lst(inp.get("buckets")); idx = parse_int(inp.get("idx"), -1)
    if idx is None or idx < 0 or idx >= len(buckets):
        return reply("❌ 存储桶不存在或已过期。", back_kb(), error="不存在")
    bucket = d(buckets[idx])
    if "confirmed" in inp and s(inp.get("confirmed")) != name_of(bucket):
        return reply("❌ 目标不一致，已取消操作。", back_kb(), error="不一致")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["delete_bucket"])
    return reply(f"✅ 存储桶「{name_of(bucket)}」已删除。", back_kb(),
                 calls=["delete_bucket"], deleted=True)
def confirm_delobj(inp):
    buckets = lst(inp.get("buckets")); objects = lst(inp.get("objects"))
    bidx = parse_int(inp.get("bucket_idx"), -1); idx = parse_int(inp.get("idx"), -1)
    if bidx is None or bidx < 0 or bidx >= len(buckets) or \
       idx is None or idx < 0 or idx >= len(objects):
        return reply("❌ 对象不存在或已过期。", back_kb(), error="不存在")
    obj = d(objects[idx])
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["delete_object"])
    return reply(f"✅ 对象「{name_of(obj)}」已删除。", back_kb(),
                 calls=["delete_object"], deleted=True)
def confirm_createsender(inp):
    email = s(or_val(inp.get("email"), default=""))
    if not email:
        return reply("❌ 发件人信息已过期，请重新操作。", back_kb(), error="过期")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["create_sender"])
    return reply(f"✅ 发件人 {email} 已创建，请查收验证邮件。", back_kb(),
                 calls=["create_sender", "pop_pending"])
def confirm_firewallallow(inp):
    pending = d(inp.get("pending"))
    if not truthy(pending.get("instance")) or not truthy(pending.get("port")):
        return reply("❌ 防火墙操作已过期，请重新操作。", back_kb(), error="过期")
    if stage(inp) == "value":
        return reply(fmt_error(inp), back_kb(), error="value")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["allow_firewall"])
    result = d(inp.get("result"))
    port = parse_int(pending.get("port"), 0)
    source = s(or_val(inp.get("source"), pending.get("source"), default="0.0.0.0/0"))
    if truthy(result.get("already")):
        text = f"✅ 端口 {port} 已对 {source} 放行（此前已存在）。"
    else:
        text = f"✅ 已放行端口 {port}（来源 {source}）：{s(or_val(result.get('describe'), default='规则已添加'))}"
    return reply(text, back_kb(), calls=["allow_firewall", "pop_pending"],
                 port=port, source=source)
def confirm_tftpon(inp):
    pending = d(inp.get("pending"))
    minutes = parse_int(or_val(pending.get("minutes"), inp.get("minutes"), default=None), None)
    if minutes not in (10, 30, 60):
        return reply("❌ TFTP 操作已过期，请重新操作。", back_kb(), error="过期")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["tftp_start"])
    status = d(inp.get("status"))
    node = s(or_val(status.get("node"), inp.get("node_ip"), default=""))
    source = s(or_val(inp.get("source"), pending.get("source"), default=""))
    return reply(f"✅ TFTP 已开启 {minutes} 分钟（节点 {node or '面板'}，来源 {source}）。",
                 back_kb(), calls=["tftp_start", "pop_pending"],
                 minutes=minutes, node=node, source=source)
def confirm_tftpoff(inp):
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["tftp_stop"])
    enabled = truthy(d(inp.get("status")).get("enabled"))
    if enabled:
        return reply("⚠️ TFTP 仍处于开启状态。", back_kb(),
                     calls=["tftp_stop"], enabled=True)
    return reply("✅ TFTP 已关闭。", back_kb(), calls=["tftp_stop"], enabled=False)
def confirm_a1downscale(inp):
    pending = d(inp.get("pending"))
    if not truthy(pending.get("profile")) or not truthy(pending.get("actions")):
        return reply("❌ 降配计划已过期，请重新操作。", back_kb(), error="过期")
    if not truthy(inp.get("token_present")) or not truthy(inp.get("chat")):
        return reply("❌ 缺少通知配置，降配未开始。", back_kb(), started=False)
    return reply("🔄 开始 A1 降配。", back_kb(),
                 calls=["pop_pending", "start_thread"], started=True,
                 token_present=True, chat=inp.get("chat"))
def confirm_delemaildomain(inp):
    pending = d(inp.get("pending"))
    domain = s(or_val(pending.get("domain"), pending.get("name"),
                      pending.get("id"), default=""))
    if not domain:
        return reply("❌ 邮件域名操作已过期，请重新操作。", back_kb(), error="过期")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["list_email_domains"])
    domains = [s(or_val(d(x).get("name"), d(x).get("id"), x, default=""))
               for x in lst(inp.get("domains"))]
    if domains and domain not in domains:
        return reply(f"域名 {domain} 不存在，无需删除。", back_kb(),
                     calls=["pop_pending"], deleted=False)
    return reply(f"✅ 邮件域名 {domain} 已删除。", back_kb(),
                 calls=["delete_email_domain", "pop_pending"], deleted=True)
def confirm_delplan(inp):
    idx = s(or_val(inp.get("idx"), default=""))
    if not truthy(inp.get("deleted")):
        return reply("❌ 计划不存在或已过期。", back_kb(), error="不存在")
    return reply(f"✅ 计划 {idx} 已删除。", back_kb(), calls=["delete_plan"])
def confirm_restart(inp):
    services = lst(inp.get("services"))
    action = s(or_val(inp.get("action"), default=""))
    idx = parse_int(inp.get("idx"), -1)
    if action == "bot" or idx == -1 and not services:
        svc_name = "bot"
    elif idx is None or idx < 0 or idx >= len(services):
        return reply("❌ 服务不存在或已过期。", back_kb(), error="不存在")
    else:
        svc_name = name_of(services[idx], s(services[idx]) if not isinstance(services[idx], dict) else "?")
    if stage(inp):
        return reply(f"❌ 重启「{svc_name}」失败。", back_kb(),
                     calls=["restart_service"])
    if svc_name == "bot":
        return reply("🔄 正在重启机器人…", back_kb(), calls=["restart_service"])
    return reply(f"✅ 服务「{svc_name}」已重启。", back_kb(),
                 calls=["restart_service"])
def confirm_openport(inp):
    security_id = s(or_val(inp.get("security_id"), default=""))
    if not security_id or set(security_id) == {"x"}:
        return reply("❌ 安全列表未配置，无法开端口。", back_kb(), error="未配置")
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["open_port"])
    port = parse_int(inp.get("port"), 0)
    added = truthy(inp.get("added"))
    return reply(f"✅ 端口 {port} 已{'新增放行' if added else '存在放行规则'}，注意该端口已对外暴露。",
                 back_kb(), calls=["open_port"], port=port, added=added,
                 fallback=not truthy(inp.get("panel_cli")))
def confirm_upgrade(inp):
    if not truthy(inp.get("is_repo")):
        return reply("当前不是 git 仓库安装，请手动升级：pip install -U 或 git pull 后重启。",
                     back_kb(), manual=True)
    if stage(inp):
        return reply(fmt_error(inp), back_kb(), calls=["upgrade"])
    result = d(inp.get("result"))
    tag = s(or_val(result.get("tag"), default=""))
    commit = s(or_val(result.get("commit"), default=""))
    text = "✅ 升级完成"
    if tag: text += f"（{tag}）"
    if commit: text += f" commit {tail(commit, 7)}"
    return reply(text + "。", back_kb(), calls=["upgrade"], manual=False)

OPS = {
 "a1_health_handler": a1_health_handler, "fmt_a1_health": fmt_a1_health,
 "fresh_precheck": fresh_precheck, "fresh_precheck_async": fresh_precheck_async,
 "locked_delete_user": locked_delete_user,
 "locked_delete_group": locked_delete_group,
 "locked_delete_policy": locked_delete_policy, "locked_remove": locked_remove,
 "confirmed_target": confirmed_target, "confirm_entry": confirm_entry,
 "confirm_gates": confirm_gates, "confirm_resetadminpw": confirm_resetadminpw,
 "confirm_changeip": confirm_changeip, "confirm_resize": confirm_resize,
 "confirm_delvol": confirm_delvol, "confirm_delbb": confirm_delbb,
 "confirm_delbbsel": confirm_delbbsel, "confirm_delibbsel": confirm_delibbsel,
 "confirm_deloldestbb": confirm_deloldestbb,
 "confirm_restorebb": confirm_restorebb, "confirm_bootswap": confirm_bootswap,
 "confirm_bootshrink": confirm_bootshrink, "confirm_delmfa": confirm_delmfa,
 "confirm_rename": confirm_rename, "confirm_dd": confirm_dd,
 "confirm_batch": confirm_batch, "confirm_delbucket": confirm_delbucket,
 "confirm_delobj": confirm_delobj, "confirm_createsender": confirm_createsender,
 "confirm_firewallallow": confirm_firewallallow,
 "confirm_tftpon": confirm_tftpon, "confirm_tftpoff": confirm_tftpoff,
 "confirm_a1downscale": confirm_a1downscale,
 "confirm_delemaildomain": confirm_delemaildomain,
 "confirm_delplan": confirm_delplan, "confirm_restart": confirm_restart,
 "confirm_openport": confirm_openport, "confirm_upgrade": confirm_upgrade,
}
