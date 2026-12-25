"""Batch90 pure spec: tgbot/handlers_extra middle4 (VERSION 3.52, zh).

IAM tail / emails / workflows / regions / load / logs / presets /
monitor / traffic guard / keepalive / SSL / Bark. Synthetic inputs;
credentials only as presence flags (Bark key length only).
Side effects as markers.
"""
LOG_TAIL_LINES = 30
LOG_MAX_CHARS = 3500
GUARD_PRESETS = [(200, "200GB 日常提醒（推荐）"), (1024, "1TB 轻度使用"),
                 (5120, "5TB 半程预警"), (9216, "9TB 封顶保护（推荐阻断）")]
GUARD_ACTIONS = ("notify", "block", "limit")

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
def num(v, default=0.0):
    if isinstance(v, bool): return 1.0 if v else 0.0
    if isinstance(v, (int, float)): return float(v)
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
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
def tail_idx(data):
    parts = s(data).split(":")
    return parse_int(parts[-1], -1) if parts else -1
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
def confirm_kb(kind, target):
    return [[btn("✅ 确认", f"confirm:{kind}:{target}"), btn("❌ 取消", "x")]]
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text,
         "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r
def denied_text(inp):
    v = inp.get("denied")
    if isinstance(v, str) and v: return v
    return "❌ 当前账号没有权限执行该操作。" if truthy(v) else ""
def protected_text(name=""):
    return (f"❌ 不能操作受保护的高级管理员账号「{name}」："
            "它不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作。")
def hidden_note(hidden, may):
    n = parse_int(hidden, 0) or 0
    if n <= 0: return ""
    return f"\n（另有 {n} 个受保护账号未显示）" if may else "\n（部分受保护账号未显示）"
def fmt2(v): return f"{num(v):.2f}"

# ---- IAM tail ----
def key_delete(inp):
    idx = parse_int(inp.get("idx"), None)
    if idx is None: idx = tail_idx(inp.get("data"))
    owner = d(inp.get("owner"))
    op = s(or_val(owner.get("profile"), inp.get("stored_profile"), default=""))
    orr = s(or_val(owner.get("region"), inp.get("stored_region"), default=""))
    cp = s(inp.get("current_profile")); cr = s(inp.get("current_region"))
    if (op and cp and op != cp) or (orr and cr and orr != cr):
        return reply("该 API Key 属于其他账号，请先切换账号。", back_kb("o:users"))
    key = at(inp.get("keys"), idx)
    if key is None:
        return reply("该 API Key 不存在，请重新打开用户详情。", back_kb("o:users"))
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(inp.get("user"), "")), back_kb("o:users"))
    dt = denied_text(inp)
    if dt: return reply(dt, back_kb("o:users"))
    if truthy(inp.get("current_key")):
        return reply("不能删除该 API Key：它是当前账号正在签名使用的密钥，删了机器人会立刻失联。请先换 API 密钥。",
                     back_kb("o:users"))
    fp = s(d(key).get("fingerprint"))
    return reply(f"确认删除 API Key「{fp}」？删除后使用该密钥的客户端将无法再调用 OCI API。",
                 confirm_kb("delapikey", fp),
                 register={"kind": "delapikey", "target": fp})

def user_delete(inp):
    user = d(inp.get("user")); name = name_of(user)
    idx = parse_int(inp.get("idx"), 0)
    if truthy(inp.get("protected")):
        return reply(protected_text(name), back_kb("o:users"))
    dt = denied_text(inp)
    if dt: return reply(dt, back_kb("o:users"))
    if truthy(inp.get("current_user")):
        disp = s(or_val(inp.get("display"), name, default=name))
        return reply(f"不能删除该用户：它是当前账号正在使用的 API 用户（{disp}），删了机器人会立刻失联。请先换账号或换 API 密钥。",
                     back_kb("o:users"))
    if stage(inp) == "other" or truthy(inp.get("last_admin")):
        return reply("不能删除该用户：它是租户里最后一个管理员（Administrators 组只剩它一人），删了整个租户就没人能管了。请先把另一个用户加进 Administrators 组，再删除它。",
                     back_kb("o:users"))
    return reply(f"删除用户「{name}」前请完整输入用户名确认：",
                 [[btn("❌ 取消", "x")]],
                 pending={"kind": "deluser", "idx": idx, "name": name})

def emails_handler(inp):
    dt = denied_text(inp)
    if dt: return reply(dt)
    if stage(inp):
        return reply(fmt_error(inp))
    users = inp.get("visible") if isinstance(inp.get("visible"), list) else lst(inp.get("users"))
    emails = [s(d(u).get("email")) for u in users if truthy(d(u).get("email"))]
    if not emails:
        text = "没有查到任何用户邮箱。"
    else:
        text = f"📧 用户邮箱（{len(emails)} 个）：\n\n" + "\n".join(f"• {e}" for e in emails)
    text += hidden_note(inp.get("hidden"), truthy(inp.get("may")))
    return reply(text)

def workflows_handler(inp):
    if stage(inp):
        return reply(fmt_error(inp))
    reqs = lst(inp.get("requests"))
    if not reqs:
        return reply("最近没有工作请求记录。")
    lines = ["🧾 最近工作请求：", ""]
    for r in reqs:
        r = d(r); status = s(or_val(r.get("status"), default="?"))
        mark = "❌" if status.upper() == "FAILED" else "•"
        accepted = s(r.get("accepted"))[:19].replace("T", " ")
        op = s(or_val(r.get("operation"), r.get("op"), default="?"))
        lines.append(f"{mark} {op}：{status}（{accepted}）")
    return reply("\n".join(lines))

def regions_handler(inp):
    if stage(inp):
        return reply(fmt_error(inp))
    regions = lst(inp.get("regions"))
    if not regions:
        return reply("没有查到已订阅区域。")
    lines = [f"🌍 已订阅区域（{len(regions)} 个）：", ""]
    for r in regions:
        r = d(r)
        name = s(or_val(r.get("name"), r.get("region_name"), r.get("key"), default="?"))
        home = "（Home 区域）" if truthy(r.get("is_home")) or truthy(r.get("home")) else ""
        status = s(or_val(r.get("status"), default="?"))
        lines.append(f"• {name}{home}：{status}")
    return reply("\n".join(lines))

def load_handler(inp):
    load = d(inp.get("load"))
    parts = lst(load.get("load"))
    load_s = "、".join(s(p) for p in parts) if parts else "?"
    total, avail = load.get("mem_total_mb"), load.get("mem_avail_mb")
    if total is not None and avail is not None:
        used = parse_int(total, 0) - parse_int(avail, 0)
        mem = f"内存：{used}/{parse_int(total, 0)} MB（可用 {parse_int(avail, 0)} MB）"
    else:
        mem = "内存：?"
    return reply(f"🖥️ 本机负载：{load_s}\n{mem}")

def logs_handler(inp):
    tail = inp.get("tail")
    log_file = s(or_val(inp.get("log_file"), default="mbot.log"))
    if tail is None:
        return reply(f"日志文件不存在：{log_file}")
    text = s(tail)
    if not text.strip():
        return reply(f"日志文件为空：{log_file}")
    lines = text.rstrip("\n").split("\n")[-LOG_TAIL_LINES:]
    body = "\n".join(lines)
    if len(body) > LOG_MAX_CHARS:
        body = "…" + body[-LOG_MAX_CHARS:]
    body = body.replace("`", "'")
    return reply(f"📜 最近日志（尾部 {LOG_TAIL_LINES} 行）：\n```\n{body}\n```",
                 parse_mode="Markdown")

def presets_handler(inp):
    presets = lst(inp.get("presets"))
    notice = s(inp.get("notice"))
    if not presets:
        text = (notice + "\n\n" if notice else "") + "还没有快捷开机配置。先在开机表单里配好，再点“保存为快捷开机”。"
        return reply(text)
    lines = []
    if notice: lines += [notice, ""]
    lines += [f"🚀 快捷开机（{len(presets)} 个配置）：", ""]
    rows = []
    for i, p in enumerate(presets):
        p = d(p)
        shape = s(or_val(p.get("shape"), default="?")).replace("VM.Standard.", "")
        count = parse_int(p.get("count"), 1) or 1
        suffix = f" ×{count}台" if count > 1 else ""
        lines.append(f"• {name_of(p)}：{shape}，{parse_int(p.get('ocpus'), 0)} 核 / "
                     f"{parse_int(p.get('memory_gb'), parse_int(p.get('memory'), 0))}GB{suffix}")
        rows.append([btn(f"▶️ {name_of(p)}", f"b:load:{i}"),
                     btn("✏️ 编辑", f"b:edit:{i}"), btn("🗑️ 删除", f"b:del:{i}")])
    rows.append([btn("返回", "o:menu")])
    return reply("\n".join(lines), rows)

# ---- monitor states ----
def monitor_state(inp):
    state = dict(d(inp.get("state")))
    state.setdefault("on", False)
    state.setdefault("autostart", False)
    state.setdefault("chat", None)
    return {"ok": True, "state": state}

def daily_state(inp):
    legacy = d(inp.get("legacy")); state = dict(d(inp.get("state")))
    if not state and legacy:
        state = {"on": truthy(legacy.get("on")), "chat": legacy.get("chat")}
    state.setdefault("on", False); state.setdefault("chat", None)
    return {"ok": True, "state": state}

def monitor_toggle(inp):
    state = dict(d(inp.get("state")))
    state["on"] = not truthy(state.get("on"))
    if truthy(inp.get("chat")): state["chat"] = inp.get("chat")
    text = ("✅ 实例状态监控已开启：每 10 分钟检查一次，状态变化时通知。"
            if state["on"] else "⏸️ 实例状态监控已关闭。")
    return reply(text, state=state, states={"monitor": state["on"]})

def autostart_toggle(inp):
    state = dict(d(inp.get("state")))
    state["autostart"] = not truthy(state.get("autostart"))
    if state["autostart"]:
        state["on"] = True
        if truthy(inp.get("chat")): state["chat"] = inp.get("chat")
        text = "✅ 已开启开机自启监控：机器人启动后自动恢复实例状态监控。"
    else:
        text = "⏸️ 已关闭开机自启监控。"
    return reply(text, state=state, states={"autostart": state["autostart"]})

def daily_toggle(inp):
    state = dict(d(inp.get("state") or inp.get("current")))
    state["on"] = not truthy(state.get("on"))
    if truthy(inp.get("chat")): state["chat"] = inp.get("chat")
    legacy = {"on": state["on"], "chat": state.get("chat")}
    text = ("✅ 每日报告已开启：每天 08:00 发送账号用量与实例概况。"
            if state["on"] else "⏸️ 每日报告已关闭。")
    return reply(text, state=state, legacy=legacy,
                 calls=[{"fn": "update_daily", "legacy": legacy}])

def menu_states(inp):
    monitor = d(inp.get("monitor")); guard = d(inp.get("guard"))
    keepalive = d(inp.get("keepalive")); bark = d(inp.get("bark"))
    cost = d(inp.get("cost"))
    ka_instances = keepalive.get("instances")
    if isinstance(ka_instances, list):
        ka_on = len(ka_instances) > 0
    else:
        ka_on = truthy(keepalive.get("enabled"))
    return {"ok": True, "states": {
        "monitor": truthy(monitor.get("on")),
        "autostart": truthy(monitor.get("autostart")),
        "guard": truthy(guard.get("enabled")),
        "keepalive": ka_on,
        "bark": truthy(bark.get("enabled")) and truthy(bark.get("configured")),
        "tftp": inp.get("tftp") is not None,
        "cost": truthy(cost.get("enabled")),
    }}

# ---- traffic guard ----
def fmt_guard(inp):
    cfg = d(inp.get("cfg"))
    profile = s(or_val(cfg.get("profile"), default="DEFAULT"))
    enabled = truthy(cfg.get("enabled"))
    threshold = num(cfg.get("threshold_gb"), 200.0)
    thr_s = str(int(threshold)) if threshold == int(threshold) else s(threshold)
    action = s(or_val(cfg.get("action"), default="notify"))
    action_label = {"notify": "仅通知", "block": "阻断出站", "limit": "限速"}.get(action, action)
    notify = cfg.get("notify", True)
    ids = lst(cfg.get("instance_ids"))
    scope = f"{len(ids)} 台指定实例" if ids else "全部运行中实例"
    lines = ["🛡️ 流量看门狗", "",
             f"账号：{profile}",
             f"状态：{'✅ 已开启' if enabled else '⬜ 已关闭'}",
             f"阈值：{thr_s} GB/月",
             f"动作：{action_label}",
             f"通知：{'开' if truthy(notify) else '关'}",
             f"范围：{scope}"]
    used = inp.get("used_gb")
    if used is not None:
        note = s(inp.get("used_note"))
        lines.append(f"本月已用：{fmt2(used)} GB" + (f"（{note}）" if note else ""))
    else:
        lines.append("本月已用：" + (s(inp.get("used_note")) or "查询失败"))
    last = s(cfg.get("last_applied"))[:19].replace("T", " ")
    if last: lines.append(f"上次下发：{last}")
    presets = inp.get("presets") if isinstance(inp.get("presets"), list) else \
        [{"threshold_gb": gb, "name": nm} for gb, nm in GUARD_PRESETS]
    lines += ["", "预设："]
    for p in presets:
        p = d(p)
        lines.append(f"• {s(or_val(p.get('threshold_gb'), p.get('gb'), default='?'))}GB {name_of(p, '')}")
    lines += ["", "说明：免费额度出站流量约 10TB/月；200GB 为日常提醒，"
              "9TB 为封顶保护。用量由实例上的 vnstat 统计，模式切换后需重新下发。"]
    return {"ok": True, "text": "\n".join(lines)}

def guard_host(inp):
    ip = inp.get("ip")
    if not truthy(ip):
        ip = d(inp.get("instance")).get("public_ip") or d(inp.get("instance")).get("ip")
    return {"ok": True, "host": ip if truthy(ip) else None}

def _running(instances):
    return [i for i in lst(instances) if state_of(i).upper() == "RUNNING"]

def guard_run(inp):
    command = s(or_val(inp.get("command"), default="status"))
    results = d(inp.get("results"))
    lines = []
    for inst in _running(inp.get("instances")):
        iid = id_of(inst); name = name_of(inst)
        r = d(results.get(iid))
        host = r.get("host", d(inst).get("public_ip") or d(inst).get("ip"))
        if not truthy(host):
            lines.append(f"❌ {name}：无公网 IP 或未配置 SSH 密钥")
            continue
        if truthy(r.get("error")):
            lines.append(f"❌ {name}：{s(r.get('error'))}")
            continue
        code = parse_int(r.get("code"), 0)
        out = s(r.get("out")).strip()
        last = out.splitlines()[-1].strip() if out else ""
        if code == 0 and "GUARD-" in out:
            lines.append(f"✅ {name}：{last or '已应用'}")
        elif code == 0 and last:
            lines.append(f"✅ {name}：{last}")
        else:
            err = s(r.get("err")).strip()
            detail = err.splitlines()[-1].strip() if err else (f"退出码 {code}" if code else "无返回")
            lines.append(f"❌ {name}：{detail}")
    return {"ok": True, "command": command, "lines": lines,
            "text": "\n".join(lines)}

def guard_fetch(inp):
    if not truthy(inp.get("key_present")):
        return {"ok": True, "used_gb": None, "note": "未配置 SSH 密钥"}
    if stage(inp):
        return {"ok": True, "used_gb": None, "note": "查实例失败"}
    cfg = d(inp.get("cfg")); ids = lst(cfg.get("instance_ids"))
    results = d(inp.get("results"))
    total = 0.0; ok_n = 0; fail_n = 0
    for inst in _running(inp.get("instances")):
        iid = id_of(inst)
        if ids and iid not in ids: continue
        r = d(results.get(iid))
        host = r.get("host", d(inst).get("public_ip") or d(inst).get("ip"))
        if not truthy(host) or truthy(r.get("error")) or parse_int(r.get("code"), 0) != 0 \
                or r.get("parsed_gb") is None:
            fail_n += 1; continue
        total += num(r.get("parsed_gb")); ok_n += 1
    if ok_n == 0:
        return {"ok": True, "used_gb": None, "note": "全部实例连不上",
                "reachable": 0, "failed": fail_n}
    note = f"{ok_n} 台可达" + (f"，{fail_n} 台连不上" if fail_n else "")
    return {"ok": True, "used_gb": round(total, 2), "note": note,
            "reachable": ok_n, "failed": fail_n}

def _guard_kb(cfg):
    enabled = truthy(cfg.get("enabled"))
    rows = [[btn("⏸️ 关闭看门狗" if enabled else "▶️ 开启看门狗", "g:toggle"),
             btn("🔔 通知" + ("开" if truthy(cfg.get("notify", True)) else "关"), "g:notify")],
            [btn("动作：仅通知", "g:action:notify"), btn("动作：限速", "g:action:limit"),
             btn("动作：阻断", "g:action:block")],
            [btn("自定义阈值", "g:custom"), btn("选择范围", "g:scope")],
            [btn("立即下发", "g:apply"), btn("解除阻断/限速", "g:unblock")],
            [btn("返回", "o:menu")]]
    return rows

def handle_guard(inp):
    cfg = d(inp.get("cfg"))
    used = d(inp.get("used")) if isinstance(inp.get("used"), dict) else {}
    text = fmt_guard({"cfg": cfg, "used_gb": used.get("used_gb", inp.get("used_gb")),
                      "used_note": used.get("note", inp.get("used_note")),
                      "presets": inp.get("presets")})["text"]
    return reply(text, _guard_kb(cfg), cfg=cfg)

def guard_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    cfg = dict(d(inp.get("cfg")))
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    action = parts[1] if len(parts) > 1 else ""
    def done(**kw):
        r = handle_guard({"cfg": cfg, "used": inp.get("used")})
        r.update(kw); r["cfg"] = cfg
        r.setdefault("calls", [{"fn": "save_guard", "cfg": cfg}])
        return r
    if action == "toggle":
        cfg["enabled"] = not truthy(cfg.get("enabled")); return done()
    if action == "notify":
        cfg["notify"] = not truthy(cfg.get("notify", True)); return done()
    if action == "action":
        picked = parts[2] if len(parts) > 2 else ""
        if picked in GUARD_ACTIONS:
            cfg["action"] = picked
        else:
            cur = s(or_val(cfg.get("action"), default="notify"))
            i = GUARD_ACTIONS.index(cur) if cur in GUARD_ACTIONS else -1
            cfg["action"] = GUARD_ACTIONS[(i + 1) % len(GUARD_ACTIONS)]
        return done()
    if action == "custom":
        return reply("请输入流量阈值（GB，正数）：", [[btn("❌ 取消", "x")]],
                     pending={"kind": "guard_threshold"}, cfg=cfg)
    if action == "scope":
        sub = parts[2] if len(parts) > 2 else ""
        if sub == "all":
            cfg["instance_ids"] = []; return done()
        if sub:
            idx = parse_int(sub, -1)
            scope_ids = lst(inp.get("scope_ids") or inp.get("instances"))
            target = at(scope_ids, idx)
            if target is None:
                return reply("列表已过期，请重新打开流量看门狗。", _guard_kb(cfg), cfg=cfg)
            tid = id_of(target) if isinstance(target, dict) else s(target)
            ids = list(lst(cfg.get("instance_ids")))
            if tid in ids: ids.remove(tid)
            else: ids.append(tid)
            cfg["instance_ids"] = ids; return done()
        if stage(inp):
            return reply(fmt_error(inp), _guard_kb(cfg), cfg=cfg)
        ids = lst(cfg.get("instance_ids"))
        rows = [[btn("全部运行中实例", "g:scope:all")]]
        for i, inst in enumerate(lst(inp.get("instances"))):
            mark = "☑️" if id_of(inst) in ids else "☐"
            rows.append([btn(f"{mark} {name_of(inst)}", f"g:scope:{i}")])
        rows.append([btn("返回", "g:back")])
        cur = f"当前范围：{len(ids)} 台指定实例" if ids else "当前范围：全部运行中实例"
        return reply(cur, rows, cfg=cfg,
                     store={"ids": [id_of(i) for i in lst(inp.get("instances"))]})
    if action == "back":
        return done()
    if action == "threshold":
        val = num(parts[2], 0) if len(parts) > 2 else 0
        if val <= 0:
            return reply("参数错误，请重新打开菜单。", _guard_kb(cfg), cfg=cfg)
        cfg["threshold_gb"] = int(val) if val == int(val) else val
        return done()
    if action in ("apply", "unblock"):
        return {"ok": True, "action": action, "cfg": cfg,
                "calls": [{"fn": "save_guard", "cfg": cfg}]}
    return reply("参数错误，请重新打开菜单。", _guard_kb(cfg), cfg=cfg)

def guard_apply(inp):
    cfg = d(inp.get("cfg")); results = d(inp.get("results"))
    lines = []; calls = []
    for prof in lst(inp.get("profiles")):
        prof = d(prof); pname = s(or_val(prof.get("name"), prof.get("profile"), default="?"))
        calls.append({"fn": "update_guard", "profile": pname,
                      "enabled": truthy(cfg.get("enabled")),
                      "threshold_gb": cfg.get("threshold_gb"),
                      "action": cfg.get("action"),
                      "notify": cfg.get("notify", True), "instance_ids": []})
        r = d(results.get(pname))
        if truthy(r.get("error")):
            lines.append(f"❌ {pname}：查实例失败：{s(r.get('error'))}"); continue
        running = _running(r.get("instances") or prof.get("instances"))
        if not running:
            lines.append(f"✅ {pname}：无运行中实例，配置已保存"); continue
        run = guard_run({"command": "apply", "instances": running,
                         "results": d(r.get("run_results"))})
        lines.append(f"【{pname}】")
        lines += run["lines"]
    text = "\n".join(lines) if lines else "没有配置任何账号。"
    return reply(text, _guard_kb(cfg), cfg=cfg, calls=calls)

def guard_unblock(inp):
    if stage(inp):
        return reply(fmt_error(inp))
    instances = _running(inp.get("instances"))
    if not instances:
        return reply("没有运行中的实例。")
    run = guard_run({"command": "unblock", "instances": instances,
                     "results": d(inp.get("results"))})
    ok_names, fail_names = [], []
    for inst, line in zip(instances, run["lines"]):
        (ok_names if line.startswith("✅") else fail_names).append(name_of(inst))
    lines = []
    if ok_names: lines.append("✅ 已解除：" + "、".join(ok_names))
    if fail_names: lines.append("❌ 未解除：" + "、".join(fail_names))
    return reply("\n".join(lines), _guard_kb(d(inp.get("cfg"))))

# ---- keepalive ----
def fmt_keepalive(inp):
    instances = lst(inp.get("instances")); cfg = d(inp.get("cfg"))
    state = d(inp.get("state"))
    enabled_ids = lst(cfg.get("instances") or cfg.get("instance_ids"))
    gave_up = lst(state.get("gave_up")); failures = d(state.get("failures"))
    lines = ["💓 停机保活", "", "被停机的实例会自动重新开机（连续失败多次后放弃）。", ""]
    if not instances:
        lines.append("没有实例。")
        return {"ok": True, "text": "\n".join(lines)}
    for inst in instances:
        iid = id_of(inst); name = name_of(inst)
        status = state_of(inst, "?")
        mark = "✅" if iid in enabled_ids else "⬜"
        line = f"{mark} {name}：{status}"
        if iid in gave_up:
            line += "（已放弃自动开机）"
        n = parse_int(failures.get(iid), 0) or 0
        if n: line += f"（连续失败 {n} 次）"
        lines.append(line)
    return {"ok": True, "text": "\n".join(lines)}

def keepalive_menu(inp):
    instances = lst(inp.get("instances")); cfg = d(inp.get("cfg"))
    enabled_ids = lst(cfg.get("instances") or cfg.get("instance_ids"))
    rows = []
    for i, inst in enumerate(instances):
        mark = "✅" if id_of(inst) in enabled_ids else "⬜"
        rows.append([btn(f"{mark} {name_of(inst)}", f"ka:toggle:{i}")])
    rows.append([btn("返回", "o:menu")])
    return reply(fmt_keepalive(inp)["text"], rows)

def handle_keepalive(inp):
    if stage(inp):
        return reply(fmt_error(inp))
    return keepalive_menu(inp)

def keepalive_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    if len(parts) != 3 or parts[1] != "toggle":
        return reply("参数错误，请重新打开菜单。")
    inst = inp.get("inst")
    if not truthy(inst):
        inst = at(inp.get("instances"), parse_int(parts[2], -1))
    if not truthy(inst):
        return reply("该实例不存在，请重新打开停机保活。")
    cfg = dict(d(inp.get("cfg")))
    ids = list(lst(cfg.get("instances") or cfg.get("instance_ids")))
    iid = id_of(inst)
    if iid in ids: ids.remove(iid)
    else: ids.append(iid)
    cfg["instances"] = ids
    state = dict(d(inp.get("state")))
    state["failures"] = {}
    state["gave_up"] = [g for g in lst(state.get("gave_up")) if g != iid]
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    menu = keepalive_menu({"instances": inp.get("instances") or [inst],
                           "cfg": cfg, "state": state})
    menu["cfg"] = cfg; menu["state"] = state
    menu["calls"] = [{"fn": "save_keepalive", "cfg": cfg},
                     {"fn": "reset_keepalive_state", "instance": iid}]
    return menu

# ---- SSL ----
def fmt_ssl(inp):
    results = inp.get("results")
    items = []
    if isinstance(results, dict):
        items = [{"domain": k, "days": v} for k, v in results.items()]
    else:
        items = lst(results)
    lines = ["🔒 SSL 证书到期监控", ""]
    if not items:
        lines.append("未监控任何域名。点“添加域名”开始监控。")
        return {"ok": True, "text": "\n".join(lines)}
    for r in items:
        r = d(r); domain = s(or_val(r.get("domain"), default="?"))
        days = r.get("days")
        if days is None:
            lines.append(f"❓ {domain}：检查失败"); continue
        days = parse_int(days, 0)
        if days < 0: lines.append(f"❌ {domain}：已过期 {-days} 天")
        elif days == 0: lines.append(f"⚠️ {domain}：今天到期")
        elif days <= 1: lines.append(f"⚠️ {domain}：还有 {days} 天到期")
        elif days <= 7: lines.append(f"⚠️ {domain}：还有 {days} 天")
        elif days <= 14: lines.append(f"🟡 {domain}：还有 {days} 天")
        elif days <= 30: lines.append(f"🟢 {domain}：还有 {days} 天")
        else: lines.append(f"✅ {domain}：还有 {days} 天")
    return {"ok": True, "text": "\n".join(lines)}

def _ssl_kb(domains):
    rows = [[btn("➕ 添加域名", "ssl:add"), btn("🔄 刷新", "ssl:refresh")]]
    for i, dom in enumerate(lst(domains)):
        rows.append([btn(f"🗑️ {s(dom)}", f"ssl:del:{i}")])
    rows.append([btn("返回", "o:menu")])
    return rows

def handle_ssl(inp):
    domains = lst(inp.get("domains"))
    results = inp.get("results")
    if not truthy(inp.get("checker_present", True)):
        results = [{"domain": s(dom), "days": None} for dom in domains]
    elif stage(inp):
        results = [{"domain": s(dom), "days": None} for dom in domains]
    return reply(fmt_ssl({"results": results})["text"], _ssl_kb(domains),
                 domains=domains)

def ssl_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    cfg = dict(d(inp.get("cfg"))); domains = list(lst(cfg.get("domains")))
    action = parts[1] if len(parts) > 1 else ""
    if action == "add":
        return reply("请输入要监控的域名（如 example.com）：",
                     [[btn("❌ 取消", "ssl:add_cancel")]],
                     pending={"kind": "ssl_domain"}, cfg=cfg)
    if action == "add_cancel":
        r = handle_ssl({"domains": domains, "results": inp.get("results")})
        r["cfg"] = cfg
        r["calls"] = [{"fn": "delete_prompts", "chat": inp.get("chat")}]
        return r
    if action == "del":
        idx = parse_int(parts[2], -1) if len(parts) > 2 else -1
        if 0 <= idx < len(domains):
            removed = domains.pop(idx)
            reminded = dict(d(cfg.get("reminded"))); reminded.pop(s(removed), None)
            cfg["domains"] = domains; cfg["reminded"] = reminded
            if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
        r = handle_ssl({"domains": domains, "results": inp.get("results")})
        r["cfg"] = cfg
        r["calls"] = [{"fn": "save_ssl", "cfg": cfg}]
        return r
    if action == "refresh":
        r = handle_ssl({"domains": domains, "results": inp.get("results")})
        r["cfg"] = cfg; return r
    return reply("参数错误，请重新打开菜单。", _ssl_kb(domains), cfg=cfg)

def ssl_input(inp):
    raw = s(or_val(inp.get("domain"), inp.get("text"), default=""))
    domain = raw.strip().lower().rstrip(".")
    valid = inp.get("valid")
    if valid is None:
        valid = bool(domain) and "." in domain and " " not in domain and \
            all(part and all(c.isalnum() or c == "-" for c in part)
                for part in domain.split("."))
    cfg = dict(d(inp.get("cfg"))); domains = list(lst(cfg.get("domains")))
    if not truthy(valid):
        return reply(f"域名格式不正确：{raw}", _ssl_kb(domains), cfg=cfg)
    if domain in domains:
        return reply(f"域名 {domain} 已在监控列表中。", _ssl_kb(domains), cfg=cfg)
    domains.append(domain); cfg["domains"] = domains
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    r = handle_ssl({"domains": domains, "results": inp.get("results")})
    r["cfg"] = cfg
    r["calls"] = [{"fn": "save_ssl", "cfg": cfg}]
    return r

# ---- Bark ----
def fmt_bark(inp):
    cfg = d(inp.get("cfg"))
    enabled = truthy(cfg.get("enabled"))
    url = s(cfg.get("url"))
    key_len = parse_int(cfg.get("key_len"), 0) or 0
    if not key_len and truthy(cfg.get("key_present")): key_len = 32
    configured = truthy(cfg.get("configured")) or bool(url and key_len)
    lines = ["🔔 Bark 通知", "",
             f"开关：{'✅ 已开启' if enabled else '⬜ 已关闭'}",
             f"地址：{url or '未配置'}",
             f"加密钥：{'已配置（' + str(key_len) + ' 位）' if key_len else '未配置'}",
             ""]
    if not configured:
        lines.append("尚未配置 Bark：请在设置页填写 Bark 地址与 32 位加密钥。")
    elif enabled:
        lines.append("Bark 加密通知已开启，重要事件会推送到你的设备。")
    else:
        lines.append("Bark 已配置但开关关闭，开启后才会推送。")
    return {"ok": True, "text": "\n".join(lines), "configured": configured}

def handle_bark(inp):
    cfg = d(inp.get("cfg"))
    enabled = truthy(cfg.get("enabled"))
    rows = [[btn("⏸️ 关闭 Bark" if enabled else "▶️ 开启 Bark", "bark:toggle"),
             btn("🧪 测试推送", "bark:test")],
            [btn("返回", "o:menu")]]
    return reply(fmt_bark(inp)["text"], rows, cfg=cfg)

OPS = {
    "key_delete": key_delete, "user_delete": user_delete,
    "emails_handler": emails_handler, "workflows_handler": workflows_handler,
    "regions_handler": regions_handler, "load_handler": load_handler,
    "logs_handler": logs_handler, "presets_handler": presets_handler,
    "monitor_state": monitor_state, "daily_state": daily_state,
    "monitor_toggle": monitor_toggle, "autostart_toggle": autostart_toggle,
    "daily_toggle": daily_toggle, "menu_states": menu_states,
    "fmt_guard": fmt_guard, "guard_host": guard_host,
    "guard_run": guard_run, "guard_fetch": guard_fetch,
    "handle_guard": handle_guard, "guard_callback": guard_callback,
    "guard_apply": guard_apply, "guard_unblock": guard_unblock,
    "fmt_keepalive": fmt_keepalive, "keepalive_menu": keepalive_menu,
    "handle_keepalive": handle_keepalive,
    "keepalive_callback": keepalive_callback, "fmt_ssl": fmt_ssl,
    "handle_ssl": handle_ssl, "ssl_callback": ssl_callback,
    "ssl_input": ssl_input, "fmt_bark": fmt_bark, "handle_bark": handle_bark,
}

def dispatch(op, inp):
    return OPS[op](inp if isinstance(inp, dict) else {})
