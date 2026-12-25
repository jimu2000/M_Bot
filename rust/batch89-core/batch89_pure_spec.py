"""Batch89 pure spec: tgbot/handlers_extra middle3 (VERSION 3.52, zh).

Bootswap/bootshrink/backup multi-select/IAM front. Synthetic inputs;
credentials only as presence flags. Side effects as markers.
"""
MAX_DESCRIPTION_LEN = 400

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
def size_of(item):
    item = d(item)
    v = or_val(item.get("size_gb"), item.get("sizeInGBs"), item.get("size_in_gbs"), item.get("size"))
    return parse_int(v, 0) if v is not None else 0
def created_of(item):
    item = d(item)
    return s(or_val(item.get("created"), item.get("time_created"), item.get("timeCreated"), default=""))
def tail4(v):
    t = s(v)
    return t[-4:] if len(t) > 4 else t
def confirm_kb(kind, target):
    return [[btn("✅ 确认", f"confirm:{kind}:{target}"), btn("❌ 取消", "x")]]
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text, "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r

# ---- bootswap ----
def bootswap_handler(inp):
    inst = inp.get("inst"); idx = parse_int(inp.get("idx"), 0)
    if not truthy(inst):
        return reply("请先选择一台实例。", back_kb("o:instances"))
    name = name_of(inst); state = state_of(inst).upper()
    if state not in ("RUNNING", "STOPPED"):
        return reply(f"实例当前状态是 {state or '未知'}，只有运行中或已停止的实例才能恢复引导卷。", back_kb("o:instances"))
    st = stage(inp)
    if st == "attachment":
        return reply(fmt_error(inp), back_kb("o:instances"))
    if not truthy(inp.get("attachment")):
        return reply("找不到该实例当前挂载的启动盘", back_kb("o:instances"))
    if st in ("backups", "other", "value"):
        return reply(fmt_error(inp), back_kb("o:instances"))
    backups = [b for b in lst(inp.get("backups")) if state_of(b).upper() == "AVAILABLE"]
    if not backups:
        others = [b for b in lst(inp.get("all_backups")) if truthy(state_of(b))]
        note = f"\n（另有 {len(others)} 个非 AVAILABLE 状态的备份，不能用于恢复。）" if others else ""
        return reply(f"没有可用的引导卷备份，请先在菜单 7（启动盘备份）创建备份。{note}", back_kb("o:instances"))
    rows = []
    for i, b in enumerate(backups):
        created = created_of(b)[:16].replace("T", " ")
        label = f"{name_of(b)} · {size_of(b)}GB" + (f" · {created}" if created else "")
        rows.append([btn(label, f"bs:pick:{i}")])
    rows.append([btn("返回实例", "o:instances")])
    text = (f"💾 引导卷恢复：{name}\n\n流程：停机（如运行中）→ 拆下旧盘 → 挂上备份恢复的新盘 → "
            "按原状态决定是否开机 → 删除旧盘。\n请选择要恢复的备份：")
    return reply(text, rows, store={"backups": backups, "idx": idx})

def bootswap_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    if action != "pick":
        return {"ok": True, "action": "silent"}
    bidx = parse_int(parts[2], -1) if len(parts) > 2 else -1
    backup = at(inp.get("backups"), bidx); inst = inp.get("inst")
    if backup is None or not truthy(inst):
        return reply("选择已过期，请重新打开引导卷恢复。", back_kb("o:instances"))
    text = (f"确认把实例「{name_of(inst)}」的引导卷恢复为备份「{name_of(backup)}」"
            f"（{created_of(backup)[:16].replace('T',' ')}）？\n\n"
            "1. 如实例运行中，先停机\n2. 拆下当前启动盘\n3. 用该备份创建新启动盘并挂载\n"
            "4. 原来运行中则重新开机，原来停止则保持停止\n5. 删除旧启动盘释放额度")
    return reply(text, confirm_kb("bootswap", id_of(backup)),
                 register={"kind": "bootswap", "target": id_of(backup)})

def bootswap_thread(inp):
    inst = d(inp.get("instance")); backup = d(inp.get("backup"))
    name = s(or_val(inp.get("name"), inst.get("name"), default="?"))
    notify = {"group": "bootswap", "token_present": truthy(inp.get("token_present")),
              "chat_present": truthy(inp.get("chat"))}
    st = stage(inp)
    if st:
        exc = err_text(inp) or "换盘失败"
        if st == "bootswap":
            rolled = "已换回旧盘。" if truthy(inp.get("rolled_back")) else "回滚未完成，请在控制台手动处理。"
            body = f"❌ 实例「{name}」引导卷恢复失败：{exc}\n{rolled}"
        else:
            body = f"❌ 实例「{name}」引导卷恢复失败：{exc}\n"
        return {"ok": True, "action": "failed", "logs": [f"换盘失败：{exc}"],
                "notify": dict(notify, title="💾 引导卷恢复失败", body=body),
                "calls": ["swap", "notify", "discard"]}
    result = d(inp.get("result"))
    old = s(or_val(result.get("old"), result.get("old_volume_id"), default=""))
    new = s(or_val(result.get("new"), result.get("new_volume_id"), default=""))
    deleted = truthy(result.get("deleted")); was = truthy(or_val(result.get("was_running"), result.get("was")))
    note = "已删除，额度已释放" if deleted else "已拆下，自动删除失败，请手动删除"
    body = (f"✅ 实例「{name}」引导卷恢复成功。\n备份：{name_of(backup)}\n"
            f"新启动盘：…{tail4(new)}\n旧启动盘：…{tail4(old)}（{note}）\n"
            + ("实例已重新开机。" if was else "实例保持停止状态。"))
    return {"ok": True, "action": "done",
            "logs": [f"换盘成功：新盘 …{tail4(new)}，旧盘 …{tail4(old)}（{note}）。"],
            "notify": dict(notify, title="💾 引导卷恢复成功", body=body),
            "calls": ["swap", "clear_cloud", "clear_quota", "notify", "discard"]}

# ---- bootshrink ----
def bootshrink_get(inp):
    return {"ok": True, "plan": d(inp.get("plan"))}
def bootshrink_fmt(inp):
    plan = d(inp.get("plan"))
    old_note = "旧盘：验证通过后删除" if truthy(plan.get("delete_old", True)) else "旧盘：保留（不删除）"
    bak_note = "备份：验证通过后删除" if truthy(plan.get("delete_backup")) else "备份：保留"
    lines = ["💾 启动盘缩容计划", "",
             f"实例：{s(or_val(plan.get('instance_name'), plan.get('name'), default='?'))}",
             f"状态：{s(or_val(plan.get('state'), default='?'))}",
             f"当前启动盘：{parse_int(plan.get('old_size'), 0)}GB",
             f"辅助实例：{s(or_val(plan.get('helper_name'), default='?'))}",
             f"新启动盘：{s(or_val(plan.get('new_name'), default='?'))}（{parse_int(plan.get('new_size'), 0)}GB）",
             f"备份：{s(or_val(plan.get('backup_name'), default='?'))}",
             f"缩容后总占用：{s(or_val(plan.get('total_after'), default='?'))}GB",
             old_note, bak_note,
             "安全网：开机验证失败会自动换回旧盘。"]
    return {"ok": True, "text": "\n".join(lines)}
def bootshrink_keyboard(inp):
    plan = d(inp.get("plan"))
    label = "备份：验证后删除 ✅" if truthy(plan.get("delete_backup")) else "备份：保留 ⬜"
    return {"ok": True, "keyboard": [[btn(label, "sh:toggle")],
            [btn("✅ 确认缩容", "confirm:bootshrink:0"), btn("❌ 取消", "x")]]}
def bootshrink_show(inp):
    plan = dict(d(inp.get("plan")))
    if not truthy(or_val(plan.get("instance_id"), plan.get("instance"))):
        return reply("缩容计划已过期，请重新开始。", back_kb("o:volumes"))
    st = stage(inp)
    total = inp.get("total"); volumes = lst(inp.get("volumes"))
    if st or total is None:
        plan["total_after"] = "?"
    else:
        counted = {id_of(v) for v in volumes}
        after = num(total)
        if truthy(plan.get("delete_old", True)) and s(or_val(plan.get("old_id"), default="")) in counted:
            after -= num(plan.get("old_size"))
        if s(or_val(plan.get("new_id"), default="")) not in counted:
            after += num(plan.get("new_size"))
        plan["total_after"] = int(after) if after == int(after) else after
    fmt = bootshrink_fmt({"plan": plan}); kb = bootshrink_keyboard({"plan": plan})
    return reply(fmt["text"], kb["keyboard"], store={"plan": plan}, plan=plan)
def shrink_start(inp):
    if stage(inp):
        return reply(fmt_error(inp))
    candidates = [i for i in lst(inp.get("instances")) if state_of(i).upper() == "STOPPED"]
    if not candidates:
        return reply("没有已停止的实例。启动盘缩容需要先停机，请先停止目标实例。", back_kb("o:volumes"))
    rows = [[btn(f"{name_of(i)} · {state_of(i).upper()}", f"sh:inst:{n}")] for n, i in enumerate(candidates)]
    rows.append([btn("返回备份", "bb:list")])
    return reply("💾 启动盘缩容\n\n准备：目标实例已停机、有一块更小的空闲启动盘、"
                 "有一份可用备份、有一台运行中的辅助实例。\n请选择要缩容的实例：",
                 rows, store={"shrink_candidates": candidates, "plan": {}})
def shrink_pick_instance(inp):
    idx = tail_idx(inp.get("data")); inst = inp.get("inst")
    if not truthy(inst):
        return reply("选择已过期，请重新开始缩容。", back_kb("o:volumes"))
    name = name_of(inst); state = state_of(inst).upper()
    if state != "STOPPED":
        return reply(f"实例当前状态是 {state or '未知'}，只有已停止的实例才能缩容。", back_kb("o:volumes"))
    st = stage(inp)
    if st == "attachment":
        return reply(fmt_error(inp), back_kb("o:volumes"))
    if not truthy(inp.get("attachment")):
        return reply("找不到该实例当前挂载的启动盘", back_kb("o:volumes"))
    if st in ("backups", "other", "value"):
        return reply(fmt_error(inp), back_kb("o:volumes"))
    old = d(inp.get("old_volume"))
    backups = [b for b in lst(inp.get("backups")) if state_of(b).upper() == "AVAILABLE"]
    if not backups:
        return reply("没有可用的引导卷备份，请先在菜单 7（启动盘备份）创建备份。", back_kb("o:volumes"))
    self_id = id_of(inst)
    helpers = [i for i in lst(inp.get("instances")) if state_of(i).upper() == "RUNNING" and id_of(i) != self_id]
    if not helpers:
        return reply("没有运行中的辅助实例，无法缩容。", back_kb("o:volumes"))
    new_volumes = [v for v in lst(inp.get("volumes"))
                   if state_of(v).upper() == "AVAILABLE" and not truthy(d(v).get("attached"))]
    if not new_volumes:
        return reply("没有空闲的启动盘可作为缩容目标盘。", back_kb("o:volumes"))
    plan = {"instance_id": self_id, "instance_name": name, "state": state,
            "old_id": s(or_val(old.get("id"), d(inp.get("attachment")).get("volume_id"), default="")),
            "old_size": size_of(old), "delete_old": True, "delete_backup": False}
    rows = [[btn(name_of(h), f"sh:helper:{n}")] for n, h in enumerate(helpers)]
    rows.append([btn("返回", "sh:start")])
    return reply(f"目标实例：{name}（当前启动盘 {plan['old_size']}GB）\n请选择辅助实例：",
                 rows, store={"plan": plan, "helpers": helpers, "new_volumes": new_volumes, "backups": backups})
def _plan_expired(plan):
    return not truthy(plan)
def shrink_pick_helper(inp):
    plan = dict(d(inp.get("plan")))
    if _plan_expired(plan):
        return reply("缩容计划已过期，请重新开始。", back_kb("o:volumes"))
    helper = at(inp.get("helpers"), tail_idx(inp.get("data")))
    if helper is None:
        return reply("选择已过期，请重新开始缩容。", back_kb("o:volumes"))
    plan["helper_id"] = id_of(helper); plan["helper_name"] = name_of(helper)
    rows = [[btn(f"{name_of(v)} · {size_of(v)}GB", f"sh:newvol:{n}")] for n, v in enumerate(lst(inp.get("new_volumes")))]
    rows.append([btn("返回", "sh:start")])
    return reply(f"辅助实例：{plan['helper_name']}\n请选择缩容目标盘（更小的空闲启动盘）：",
                 rows, store={"plan": plan})
def shrink_pick_newvol(inp):
    plan = dict(d(inp.get("plan")))
    if _plan_expired(plan):
        return reply("缩容计划已过期，请重新开始。", back_kb("o:volumes"))
    vol = at(inp.get("new_volumes"), tail_idx(inp.get("data")))
    if vol is None:
        return reply("选择已过期，请重新开始缩容。", back_kb("o:volumes"))
    plan["new_id"] = id_of(vol); plan["new_name"] = name_of(vol); plan["new_size"] = size_of(vol)
    rows = [[btn(f"{name_of(b)} · {created_of(b)[:16].replace('T',' ')}", f"sh:backup:{n}")]
            for n, b in enumerate(lst(inp.get("backups")))]
    rows.append([btn("返回", "sh:start")])
    return reply(f"目标大小：{plan['new_size']}GB\n请选择用于恢复的备份：", rows, store={"plan": plan})
def shrink_pick_backup(inp):
    plan = dict(d(inp.get("plan")))
    if _plan_expired(plan):
        return reply("缩容计划已过期，请重新开始。", back_kb("o:volumes"))
    backup = at(inp.get("backups"), tail_idx(inp.get("data")))
    if backup is None:
        return reply("选择已过期，请重新开始缩容。", back_kb("o:volumes"))
    plan["backup_id"] = id_of(backup); plan["backup_name"] = name_of(backup)
    plan["backup_size"] = size_of(backup); plan["backup_state"] = state_of(backup).upper()
    show = bootshrink_show({"plan": plan, "total": inp.get("total"), "volumes": inp.get("volumes"),
                            "error_stage": inp.get("error_stage"), "error_text": inp.get("error_text")})
    return show
def shrink_toggle(inp):
    plan = dict(d(inp.get("plan")))
    if _plan_expired(plan):
        return reply("缩容计划已过期，请重新开始。", back_kb("o:volumes"))
    plan["delete_backup"] = not truthy(plan.get("delete_backup"))
    return bootshrink_show({"plan": plan, "total": inp.get("total"), "volumes": inp.get("volumes"),
                            "error_stage": inp.get("error_stage"), "error_text": inp.get("error_text")})
def shrink_runner(inp):
    if not truthy(inp.get("host_present")) and not truthy(inp.get("host")):
        return {"ok": True, "runner": None}
    timeout = inp.get("timeout")
    return {"ok": True, "runner": {"command": s(inp.get("command")),
            "timeout": timeout if timeout is not None else None,
            "host_present": True}}
def shrink_execute(inp):
    plan = d(inp.get("plan"))
    if stage(inp) == "not_available" or truthy(inp.get("import_error")):
        return {"ok": False, "error": "后端模块 oci.boot_shrink 未就绪，无法缩容", "kind": "not_available"}
    args = {"instance": s(or_val(plan.get("instance_id"), default="")),
            "new_volume": s(or_val(plan.get("new_id"), default="")),
            "old_volume": s(or_val(plan.get("old_id"), default="")),
            "backup": s(or_val(plan.get("backup_id"), default="")),
            "helper": s(or_val(plan.get("helper_id"), default="")),
            "runner_present": truthy(inp.get("runner_present")),
            "new_size": parse_int(plan.get("new_size"), 0),
            "delete_old": truthy(plan.get("delete_old", True)),
            "delete_backup": truthy(plan.get("delete_backup")),
            "ssh_port": parse_int(or_val(plan.get("ssh_port"), inp.get("ssh_port")), 0) or None}
    return {"ok": True, "action": "shrink", "args": args, "result": d(inp.get("result"))}
def shrink_thread(inp):
    plan = d(inp.get("plan")); name = s(or_val(plan.get("instance_name"), plan.get("name"), default="?"))
    notify = {"group": "bootshrink", "token_present": truthy(inp.get("token_present")),
              "chat_present": truthy(inp.get("chat"))}
    st = stage(inp)
    if not truthy(inp.get("host_present")) and not truthy(inp.get("host")) and not st:
        body = f"❌ 实例「{name}」启动盘缩容失败：未开始（SSH 不可用）\n"
        return {"ok": True, "action": "failed", "logs": ["缩容失败：未开始（SSH 不可用）"],
                "notify": dict(notify, title="💾 启动盘缩容失败", body=body), "calls": ["notify", "discard"]}
    if st:
        exc = err_text(inp) or "缩容失败"
        if st == "not_available":
            body = f"❌ 实例「{name}」启动盘缩容失败：{exc}\n未开始。"
        elif st == "bootshrink":
            rolled = "已换回旧盘。" if truthy(inp.get("rolled_back")) else "回滚未完成，请在控制台手动处理。"
            body = f"❌ 实例「{name}」启动盘缩容失败：{exc}\n{rolled}"
        else:
            stage_txt = s(inp.get("stage"))
            body = f"❌ 实例「{name}」启动盘缩容失败：{exc}\n" + (f"阶段：{stage_txt}。" if stage_txt else "")
        return {"ok": True, "action": "failed", "logs": [f"缩容失败：{exc}"],
                "notify": dict(notify, title="💾 启动盘缩容失败", body=body),
                "calls": ["shrink", "notify", "discard"]}
    result = d(inp.get("result"))
    new = s(or_val(result.get("new"), result.get("new_volume_id"), plan.get("new_id"), default=""))
    old = s(or_val(result.get("old"), result.get("old_volume_id"), plan.get("old_id"), default=""))
    target = parse_int(or_val(result.get("new_size"), result.get("target_gb"), plan.get("new_size")), 0)
    deleted = truthy(result.get("deleted"))
    if deleted: note = "已删除，额度已释放"
    elif truthy(plan.get("delete_old", True)): note = "已拆下，自动删除失败，请手动删除"
    else: note = "已保留"
    ip = s(or_val(result.get("ip"), inp.get("public_ip"), default=""))
    delete_backup = truthy(or_val(result.get("delete_backup"), plan.get("delete_backup")))
    body = (f"✅ 实例「{name}」启动盘缩容成功。\n新启动盘：…{tail4(new)}（{target}GB）\n"
            f"旧启动盘：…{tail4(old)}（{note}）")
    if ip: body += f"\n公网 IP：{ip}"
    body += "\n备份：已按设置在开机验证通过后删除。" if delete_backup else "\n备份：已保留。"
    return {"ok": True, "action": "done",
            "logs": [f"缩容成功：新盘 …{tail4(new)}（{target}GB），旧盘 …{tail4(old)}（{note}）。"],
            "notify": dict(notify, title="💾 启动盘缩容成功", body=body),
            "calls": ["shrink", "clear_cloud", "clear_quota", "notify", "discard"]}

# ---- backup multi-select ----
def _selected_set(inp):
    sel = inp.get("selected")
    if isinstance(sel, list):
        return sorted({parse_int(x, -1) for x in sel if parse_int(x, -1) >= 0})
    return []
def backup_ms_fmt(inp):
    backups = lst(inp.get("backups")); selected = _selected_set(inp)
    title = s(or_val(inp.get("title"), default="启动卷备份"))
    return {"ok": True, "text": f"{title}（共 {len(backups)} 个，已选 {len(selected)} 个）",
            "selected": selected}
def _ms_keyboard(backups, selected, prefix="bb"):
    rows = []
    for i, b in enumerate(backups):
        mark = "☑️" if i in selected else "☐"
        rows.append([btn(f"{mark} {name_of(b)} · {size_of(b)}GB", f"{prefix}:mst:{i}")])
    if selected:
        rows.append([btn(f"🗑️ 删除所选（{len(selected)}）", f"{prefix}:msdel")])
    rows.append([btn("退出多选", f"{prefix}:mscancel")])
    return rows
def backup_ms(inp):
    backups = lst(inp.get("backups"))
    if not backups:
        return {"ok": True, "action": "answer", "text": "没有可删除的备份。"}
    fmt = backup_ms_fmt(inp)
    return {"ok": True, "action": "edit", "text": fmt["text"],
            "keyboard": _ms_keyboard(backups, []), "selected": []}
def backup_mstoggle(inp):
    backups = lst(inp.get("backups")); idx = tail_idx(inp.get("data"))
    if idx < 0:
        return {"ok": True, "action": "answer", "text": "参数错误，请重新选择。"}
    if idx >= len(backups):
        return {"ok": True, "action": "answer", "text": "选择已过期，请重新打开备份列表。"}
    selected = _selected_set(inp)
    selected = [x for x in selected if x != idx] if idx in selected else sorted(selected + [idx])
    fmt = backup_ms_fmt({"backups": backups, "selected": selected, "title": inp.get("title")})
    return {"ok": True, "action": "edit", "text": fmt["text"],
            "keyboard": _ms_keyboard(backups, selected), "selected": selected}
def backup_msdelete(inp):
    backups = lst(inp.get("backups")); selected = _selected_set(inp)
    if not selected:
        return {"ok": True, "action": "answer", "text": "还没选任何备份。"}
    chosen = [(i, backups[i]) for i in selected if i < len(backups)]
    if not chosen:
        return {"ok": True, "action": "answer", "text": "所选备份已过期，请重新选择。"}
    names = [name_of(b) for _, b in chosen]
    ids = ",".join(id_of(b) for _, b in chosen)
    text = f"⚠️ 确认删除所选 {len(chosen)} 个备份？\n" + "\n".join(f"• {n}" for n in names) + "\n删除后无法恢复。"
    return reply(text, confirm_kb("delbbsel", ids),
                 register={"kind": "delbbsel", "target": ids, "names": names, "count": len(chosen)})
def backup_mscancel(inp):
    return {"ok": True, "action": "edit", "text": "已退出多选。",
            "keyboard": back_kb("bb:list", "返回备份列表"), "selected": []}

# ---- IAM front ----
def iam_cli(inp):
    if stage(inp) == "value" or truthy(inp.get("validate_error")):
        return {"ok": False, "error": err_text(inp) or "配置校验失败"}
    return {"ok": True, "client": {"profile": s(or_val(inp.get("profile"), default="DEFAULT")),
            "region": s(or_val(inp.get("region"), default=""))}}
def iam_tenancy(inp):
    return {"ok": True, "tenancy": s(or_val(inp.get("tenancy"), inp.get("compartment"), default="")),
            "profile": s(or_val(inp.get("profile"), default=""))}
def _auth_rows(auth):
    auth = d(auth); rows = []
    if truthy(auth.get("create_user", True)): rows.append([btn("➕ 创建普通用户", "u:adduser")])
    if truthy(auth.get("create_admin")): rows.append([btn("👑 创建管理员", "u:addadmin")])
    if truthy(auth.get("create_low")): rows.append([btn("🔑 创建低权用户", "u:addlowpriv")])
    if truthy(auth.get("create_bot")): rows.append([btn("🤖 创建 Bot 用户", "u:botuser")])
    if truthy(auth.get("delete_group")): rows.append([btn("🗑️ 删除组", "u:groups")])
    if truthy(auth.get("delete_policy")): rows.append([btn("🗑️ 删除 Policy", "u:policies")])
    return rows
def handle_users(inp):
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有管理 IAM 用户的权限。"))
    if stage(inp):
        return reply(fmt_error(inp))
    users = lst(inp.get("users")); visible = inp.get("visible")
    visible = lst(visible) if isinstance(visible, list) else users
    hidden = parse_int(inp.get("hidden"), 0)
    rows = [[btn(f"👤 {name_of(u)}", f"u:detail:{i}")] for i, u in enumerate(visible)]
    rows += _auth_rows(inp.get("auth"))
    rows.append([btn("返回 Oracle 菜单", "o:menu")])
    note = hidden_note({"hidden": hidden, "may": inp.get("may")})["text"]
    text = f"👥 云账户（{len(visible)} 个用户）：\n\n点下面按钮查看详情或操作。" + (f"\n{note}" if note else "")
    return reply(text, rows, store={"users": visible, "profile": s(inp.get("profile")),
                                    "region": s(inp.get("region"))})
def resolve_user(inp):
    stored_p, current_p = inp.get("stored_profile"), inp.get("current_profile")
    stored_r, current_r = inp.get("stored_region"), inp.get("current_region")
    if stored_p is not None and s(stored_p) != s(current_p): return {"ok": True, "user": None}
    if stored_r is not None and s(stored_r) != s(current_r): return {"ok": True, "user": None}
    idx = parse_int(inp.get("idx"), -1)
    return {"ok": True, "user": at(inp.get("users"), idx)}
def current_api_user(inp):
    uid = s(inp.get("user_id")); current = inp.get("current")
    return {"ok": True, "current": bool(uid) and current is not None and uid == s(current)}
def current_api_key(inp):
    uid = s(inp.get("user_id")); fp = s(inp.get("fingerprint")).strip().lower()
    if not uid or not fp: return {"ok": True, "current": False}
    if not current_api_user({"user_id": uid, "current": inp.get("current_user")})["current"]:
        return {"ok": True, "current": False}
    return {"ok": True, "current": fp == s(inp.get("current_fp")).strip().lower()}
def iam_caller(inp):
    return {"ok": True, "caller": s(or_val(inp.get("profile_user"), inp.get("caller"), default=""))}
def caller_manage(inp):
    return {"ok": True, "may": truthy(inp.get("may")), "caller": s(inp.get("caller"))}
def hidden_note(inp):
    hidden = parse_int(inp.get("hidden"), 0)
    if not hidden: return {"ok": True, "text": ""}
    if truthy(inp.get("may")): return {"ok": True, "text": f"（另有 {hidden} 个受保护账号已隐藏）"}
    return {"ok": True, "text": "（部分受保护账号已隐藏）"}
def iam_authorize(inp):
    st = stage(inp)
    if st == "protected":
        return {"ok": False, "error": "受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作。"}
    if st == "auth":
        return {"ok": False, "error": err_text(inp) or "当前账号没有该操作权限。"}
    if st:
        return {"ok": False, "error": err_text(inp) or "授权校验失败"}
    return {"ok": True, "error": None}
def admin_capability(inp):
    cap = inp.get("capability")
    is_admin = truthy(d(cap).get("is_admin")) if isinstance(cap, dict) else truthy(cap)
    if stage(inp) or not is_admin:
        return {"ok": False, "error": "该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号）。"}
    return {"ok": True, "error": None}
def protected_target(inp):
    return {"ok": True, "protected": truthy(inp.get("protected")), "user_id": s(inp.get("user_id"))}
def hidden_caller(inp):
    if not truthy(inp.get("protected")): return {"ok": True, "hidden": False}
    return {"ok": True, "hidden": not truthy(inp.get("may"))}
def protected_text(inp):
    return {"ok": True, "text": f"❌ 不能操作受保护的高级管理员账号「{s(or_val(inp.get('name'), default='?'))}」：请在 OCI 控制台操作。"}
def user_detail(inp):
    user = d(inp.get("user"))
    lines = [f"👤 {name_of(user)}", f"邮箱：{s(or_val(user.get('email'), default='无邮箱'))}",
             f"状态：{state_of(user, '?')}"]
    if truthy(user.get("description")): lines.append(f"描述：{s(user.get('description'))}")
    created = created_of(user)[:19].replace("T", " ")
    if created: lines.append(f"创建时间：{created}")
    return {"ok": True, "text": "\n".join(lines)}
def user_keyboard(inp):
    idx = parse_int(inp.get("idx"), 0)
    rows = [[btn("✏️ 改描述", f"u:desc:{idx}"), btn("✉️ 改邮箱", f"u:email:{idx}")],
            [btn("🔑 API Key", f"u:keys:{idx}"), btn("➕ 添加 Key", f"u:addkey:{idx}")],
            [btn("📤 上传公钥", f"u:upload:{idx}"), btn("🔄 重置密码", f"u:reset:{idx}")],
            [btn("➖ 移出组", f"u:rmgroup:{idx}"), btn("🗑️ 删除用户", f"u:del:{idx}")],
            [btn("返回云账户", "u:list")]]
    return {"ok": True, "keyboard": rows}
def user_callback(inp):
    data = s(inp.get("data")); parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    idx = parse_int(parts[2], -1) if len(parts) > 2 else -1
    denied = truthy(inp.get("denied")) or stage(inp) in ("auth", "protected")
    prompts = {"adduser": ("create_user", "请输入新用户名与邮箱（空格分隔）："),
               "addadmin": ("create_admin", "请输入新管理员用户名与邮箱（空格分隔）："),
               "addlowpriv": ("create_low", "请输入新低权用户名与邮箱（空格分隔）：")}
    if action == "list":
        return {"ok": True, "action": "handle_users"}
    if action in ("groups", "policies"):
        return {"ok": True, "action": f"iam_{action}"}
    if action in prompts:
        if denied: return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
        kind, prompt = prompts[action]
        return reply(prompt, [[btn("❌ 取消", "x")]], pending={"kind": kind})
    if action == "botuser":
        if denied: return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
        return reply("确认创建 Bot API 用户？", confirm_kb("createbotuser", "0"),
                     register={"kind": "createbotuser", "target": "0"})
    user = inp.get("user")
    if not truthy(user):
        return reply("该用户不存在，请重新打开云账户。", back_kb("u:list", "返回云账户"))
    if truthy(inp.get("hidden")):
        return reply("🔒 该账号受保护，只有高级管理员可见。", back_kb("u:list", "返回云账户"))
    name = name_of(user)
    if action == "detail":
        return reply(user_detail({"user": user})["text"], user_keyboard({"idx": idx})["keyboard"])
    if action in ("desc", "email"):
        if denied: return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
        kind = "user_desc" if action == "desc" else "user_email"
        prompt = f"请输入「{name}」的新描述（最长 {MAX_DESCRIPTION_LEN} 字符）：" if action == "desc" else f"请输入「{name}」的新邮箱："
        return reply(prompt, [[btn("❌ 取消", "x")]], pending={"kind": kind, "idx": idx})
    if action == "keys":
        return {"ok": True, "action": "user_keys", "idx": idx}
    if action in ("addkey", "upload", "reset"):
        if denied: return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
        if action == "reset":
            return reply(f"确认重置「{name}」的控制台密码？临时密码只显示一次。",
                         confirm_kb("resetpwd", s(idx)), register={"kind": "resetpwd", "target": s(idx)})
        if action == "addkey":
            return reply(f"确认给「{name}」新增 API Key？私钥只显示一次。",
                         confirm_kb("createapikey", s(idx)), register={"kind": "createapikey", "target": s(idx)})
        return reply(f"请粘贴「{name}」的 RSA 公钥（PEM 格式）：", [[btn("❌ 取消", "x")]],
                     pending={"kind": "upload_key", "idx": idx})
    if action == "rmgroup":
        return {"ok": True, "action": "rmgroup_list", "idx": idx}
    if action == "del":
        if denied: return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
        return reply(f"⚠️ 确认删除用户「{name}」？删除后无法恢复。",
                     confirm_kb("deluser", id_of(user)), register={"kind": "deluser", "target": id_of(user)})
    return reply("未知操作，请重新打开云账户。", back_kb("u:list", "返回云账户"))
def user_keys(inp):
    user = d(inp.get("user")); name = name_of(user); idx = parse_int(inp.get("idx"), 0)
    if truthy(inp.get("hidden")):
        return reply("🔒 受保护的高级管理员账号的 API Key 只有高级管理员可见。", back_kb("u:list", "返回云账户"))
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb("u:list", "返回云账户"))
    keys = lst(inp.get("keys"))
    store = {"keys": keys, "user": user, "profile": s(inp.get("profile")), "region": s(inp.get("region"))}
    if not keys:
        return reply(f"「{name}」还没有 API Key。", [[btn("返回详情", f"u:detail:{idx}")],
                     [btn("返回云账户", "u:list")]], store=store)
    lines = [f"🔑 「{name}」的 API Key（{len(keys)} 个）：", ""]
    rows = []
    for i, k in enumerate(keys):
        k = d(k); fp = s(or_val(k.get("fingerprint"), default=""))
        lines.append(f"• {fp} · {state_of(k, '?')} · {created_of(k)[:10]}")
        rows.append([btn(f"🗑️ {fp[:11]}…", f"u:keydel:{i}")])
    lines += ["", "点下面按钮删除对应 Key。"]
    rows += [[btn("返回详情", f"u:detail:{idx}")], [btn("返回云账户", "u:list")]]
    return reply("\n".join(lines), rows, store=store)
def _iam_named_list(inp, kind):
    label = "组" if kind == "groups" else "Policy"
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb("u:list", "返回云账户"))
    items = lst(inp.get(kind))
    store = {kind: items, "profile": s(inp.get("profile")), "region": s(inp.get("region"))}
    if not items:
        return reply(f"该租户下没有{label}。", back_kb("u:list", "返回云账户"), store=store)
    prefix = "gdel" if kind == "groups" else "pdel"
    rows = [[btn(f"🗑️ {name_of(it)}", f"u:{prefix}:{i}")] for i, it in enumerate(items)]
    rows.append([btn("返回云账户", "u:list")])
    lines = [f"🗑️ 选择要删除的{label}（{len(items)} 个）：", ""]
    lines += [f"{i+1}. {name_of(it)}" for i, it in enumerate(items)]
    lines += ["", f"⚠️ 删除{label}前请确认没有用户/资源仍在依赖它。"]
    return reply("\n".join(lines), rows, store=store)
def iam_groups(inp): return _iam_named_list(inp, "groups")
def iam_policies(inp): return _iam_named_list(inp, "policies")
def _named_delete(inp, kind):
    label = "组" if kind == "groups" else "Policy"
    items = lst(inp.get(kind)); idx = parse_int(inp.get("idx"), -1)
    stored_p, current_p = inp.get("stored_profile"), inp.get("current_profile")
    stored_r, current_r = inp.get("stored_region"), inp.get("current_region")
    if (stored_p is not None and s(stored_p) != s(current_p)) or (stored_r is not None and s(stored_r) != s(current_r)):
        return reply("列表属于其他账号，请重新打开云账户。", back_kb("u:list", "返回云账户"))
    item = at(items, idx)
    if item is None:
        return reply(f"该{label}不存在，请重新打开列表。", back_kb("u:list", "返回云账户"))
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
    name = name_of(item)
    if kind == "groups" and name == "Administrators":
        return reply("Administrators 组不能删除。", back_kb("u:list", "返回云账户"))
    confirm_kind = "delgroup" if kind == "groups" else "delpolicy"
    return reply(f"⚠️ 确认删除{label}「{name}」？删除后无法恢复。",
                 confirm_kb(confirm_kind, id_of(item)),
                 register={"kind": confirm_kind, "target": id_of(item)})
def group_delete(inp): return _named_delete(inp, "groups")
def policy_delete(inp): return _named_delete(inp, "policies")
def rmgroup_list(inp):
    user = d(inp.get("user")); name = name_of(user); idx = parse_int(inp.get("idx"), 0)
    if truthy(inp.get("protected")):
        return reply(protected_text({"name": name})["text"], back_kb("u:list", "返回云账户"))
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
    if stage(inp):
        return reply(fmt_error(inp), back_kb("u:list", "返回云账户"))
    groups = lst(inp.get("groups"))
    store = {"groups": groups, "user_id": id_of(user), "user_name": name, "idx": idx,
             "profile": s(inp.get("profile")), "region": s(inp.get("region"))}
    if not groups:
        return reply(f"「{name}」不在任何组里。", [[btn("返回详情", f"u:detail:{idx}")]], store=store)
    rows = [[btn(f"➖ {name_of(g)}", f"u:rmg:{i}")] for i, g in enumerate(groups)]
    rows.append([btn("返回详情", f"u:detail:{idx}")])
    return reply(f"选择要把「{name}」移出的组：\n\n⚠️ 移出 Administrators 组会立刻失去管理员权限。",
                 rows, store=store)
def rmgroup_pick(inp):
    gidx = parse_int(inp.get("gidx"), -1)
    target = d(inp.get("target"))
    if (target.get("profile") is not None and s(target.get("profile")) != s(inp.get("current_profile"))) or \
       (target.get("region") is not None and s(target.get("region")) != s(inp.get("current_region"))):
        return reply("列表属于其他账号，请重新打开云账户。", back_kb("u:list", "返回云账户"))
    group = at(inp.get("groups"), gidx)
    if group is None or not id_of(group):
        return reply("选择已过期，请重新打开移出组列表。", back_kb("u:list", "返回云账户"))
    name = s(or_val(target.get("user_name"), inp.get("user_name"), default="?"))
    if truthy(inp.get("protected")):
        return reply(protected_text({"name": name})["text"], back_kb("u:list", "返回云账户"))
    if truthy(inp.get("denied")) or stage(inp) in ("auth", "protected"):
        return reply("❌ " + (err_text(inp) or "当前账号没有该操作权限。"), back_kb("u:list", "返回云账户"))
    gname = name_of(group, "")
    if gname == "Administrators" and truthy(inp.get("current_user")):
        return reply("不能把当前账号正在使用的 API 用户移出 Administrators 组，移出后机器人会立刻失联。请先换账号或换 API 密钥。",
                     back_kb("u:list", "返回云账户"))
    if stage(inp) == "other" or truthy(inp.get("last_admin")):
        return reply("不能移出：它是租户里最后一个管理员，移出后整个租户就没人能管了。请先把另一个用户加进 Administrators 组。",
                     back_kb("u:list", "返回云账户"))
    return reply(f"⚠️ 确认把「{name}」移出组「{gname}」？",
                 confirm_kb("rmgroup", id_of(group)),
                 register={"kind": "rmgroup", "target": id_of(group)})

OPS = {
 "bootswap_handler": bootswap_handler, "bootswap_callback": bootswap_callback,
 "bootswap_thread": bootswap_thread, "bootshrink_get": bootshrink_get,
 "bootshrink_fmt": bootshrink_fmt, "bootshrink_keyboard": bootshrink_keyboard,
 "bootshrink_show": bootshrink_show, "shrink_start": shrink_start,
 "shrink_pick_instance": shrink_pick_instance, "shrink_pick_helper": shrink_pick_helper,
 "shrink_pick_newvol": shrink_pick_newvol, "shrink_pick_backup": shrink_pick_backup,
 "shrink_toggle": shrink_toggle, "shrink_runner": shrink_runner,
 "shrink_execute": shrink_execute, "shrink_thread": shrink_thread,
 "backup_ms_fmt": backup_ms_fmt, "backup_ms": backup_ms,
 "backup_mstoggle": backup_mstoggle, "backup_msdelete": backup_msdelete,
 "backup_mscancel": backup_mscancel, "iam_cli": iam_cli, "iam_tenancy": iam_tenancy,
 "handle_users": handle_users, "resolve_user": resolve_user,
 "current_api_user": current_api_user, "current_api_key": current_api_key,
 "iam_caller": iam_caller, "caller_manage": caller_manage, "hidden_note": hidden_note,
 "iam_authorize": iam_authorize, "admin_capability": admin_capability,
 "protected_target": protected_target, "hidden_caller": hidden_caller,
 "protected_text": protected_text, "user_detail": user_detail,
 "user_keyboard": user_keyboard, "user_callback": user_callback, "user_keys": user_keys,
 "iam_groups": iam_groups, "iam_policies": iam_policies, "group_delete": group_delete,
 "policy_delete": policy_delete, "rmgroup_list": rmgroup_list, "rmgroup_pick": rmgroup_pick,
}
def dispatch(op, inp):
    return OPS[op](d(inp))
