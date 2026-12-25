#!/usr/bin/env python3
"""Batch106 pure-logic spec: tgbot/handlers last (VERSION 3.55, zh).

CPU/detail/action/confirm/cancel/error pure logic. Synthetic instances
only; password as presence only. Time is an input. Side effects are
represented as calls/store/keyboard/pending markers.
"""
import copy

CPU_SEMAPHORE = 2
CPU_COOLDOWN_SECONDS = 60
INSTANCE_GONE_ZH = "⌛ 实例已过期，请重新打开实例列表。"
INSTANCE_GONE_EN = "⌛ Instance expired; reopen the instance list."
NOT_IMPLEMENTED_ZH = "🚧 该功能尚未实现。"
NOT_IMPLEMENTED_EN = "🚧 This feature is not implemented yet."
CANCEL_ZH = "已取消。"
CANCEL_EN = "Cancelled."
UNKNOWN_COMMAND_ZH = "❓ 未知命令，发送 /help 查看帮助。"
UNKNOWN_COMMAND_EN = "❓ Unknown command; send /help for help."
MESSAGE_GONE_ZH = "⌛ 原消息已不存在，请重新打开菜单。"
MESSAGE_GONE_EN = "⌛ The original message is gone; reopen the menu."
DETECTING_ZH = "检测中…"
DETECTING_EN = "Detecting…"
DISPATCH_ACTIONS = ["ip", "resize", "rename", "dd", "console", "bootswap",
                    "bootbackup", "bootbackup-del"]
CORE_ACTIONS = ["start", "stop", "restart", "terminate"]
VERBS = {
    "start": ("开机", "start"), "stop": ("关机", "stop"),
    "restart": ("重启", "restart"), "terminate": ("删除", "terminate"),
    "delete": ("删除", "delete"), "resize": ("调整规格", "resize"),
    "rename": ("改名", "rename"), "changeip": ("换 IP", "change IP"),
    "ip": ("换 IP", "change IP"), "resume": ("恢复", "resume"),
    "boot": ("开机", "boot"), "dd": ("DD 重装", "DD reinstall"),
    "console": ("控制台", "console"), "bootswap": ("换启动盘", "swap boot volume"),
    "bootbackup": ("启动盘备份", "boot backup"),
    "bootbackup-del": ("删除启动盘备份", "delete boot backup"),
}


def _s(v):
    return v if isinstance(v, str) else ""


def _list(v):
    return v if isinstance(v, list) else []


def _dict(v):
    return v if isinstance(v, dict) else {}


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int_like(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        t = v.strip()
        if t and t.lstrip("+-").isdigit() and t.lstrip("+-"):
            try:
                return int(t)
            except ValueError:
                return None
    return None


def _lang(inp):
    return "en" if _s(inp.get("lang")) == "en" else "zh"


def _btn(text, data):
    return {"text": text, "callback_data": data}


def _back_kb(lang="zh"):
    return [[_btn("⬅️ Back" if lang == "en" else "⬅️ 返回菜单", "o:menu")]]


def _fmt_error(err):
    return "❌ " + (_s(err) or "未知错误")


def _stage(inp):
    return _s(inp.get("error_stage"))


def _unwrap(data):
    if isinstance(data, dict) and "data" in data:
        return data.get("data")
    return data if data else {}


def _inst_name(inst):
    inst = _dict(_unwrap(inst))
    return _s(inst.get("display_name")) or _s(inst.get("name")) or "?"


def _inst_id(inst):
    inst = _dict(_unwrap(inst))
    return _s(inst.get("id"))


def _inst_state(inst):
    inst = _dict(_unwrap(inst))
    return (_s(inst.get("state")) or _s(inst.get("lifecycle_state"))
            or _s(inst.get("lifecycle-state")) or "?")


def _inst_ip(inst):
    inst = _dict(_unwrap(inst))
    return (_s(inst.get("public-ip")) or _s(inst.get("public_ip"))
            or _s(inst.get("ip")))


def _verb(action, lang):
    pair = VERBS.get(action)
    if pair is None:
        return action
    return pair[1] if lang == "en" else pair[0]


def _escape_html(text):
    # html.escape(..., quote=False)
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _actions_kb(lang, idx, state):
    idx = _int_like(idx)
    if idx is None:
        idx = 0
    rows = []
    upper = _s(state).upper()
    if upper == "RUNNING":
        rows.append([_btn("⏹️ 关机" if lang == "zh" else "⏹️ Stop",
                          f"i:action:stop:{idx}"),
                     _btn("🔄 重启" if lang == "zh" else "🔄 Restart",
                          f"i:action:restart:{idx}")])
    elif upper == "STOPPED":
        rows.append([_btn("▶️ 开机" if lang == "zh" else "▶️ Start",
                          f"i:action:start:{idx}")])
    rows.append([_btn("🗑️ 删除" if lang == "zh" else "🗑️ Terminate",
                      f"i:action:terminate:{idx}")])
    rows.append([_btn("⬅️ 返回列表" if lang == "zh" else "⬅️ Back to list",
                      "i:refresh")])
    return rows


def _confirm_kb(lang, action, idx):
    idx = _int_like(idx)
    if idx is None:
        idx = 0
    return [[_btn("✅ 确认" if lang == "zh" else "✅ Confirm",
                  f"confirm:{action}:{idx}"),
             _btn("✖️ 取消" if lang == "zh" else "✖️ Cancel", "x:cancel")]]


def _domain_names(value):
    names = []
    if isinstance(value, dict):
        value = value.get("domains")
    for item in _list(value):
        if isinstance(item, str) and item:
            names.append(item)
        elif isinstance(item, dict):
            name = _s(item.get("name")) or _s(item.get("domain"))
            if name:
                names.append(name)
    return names


def _detail_text(lang, detail, ip, cpu_display, os_version, domains,
                 password_present):
    detail = _dict(_unwrap(detail))
    name = _inst_name(detail)
    state = _inst_state(detail)
    shape = _s(detail.get("shape"))
    if shape.startswith("VM.Standard."):
        shape = shape[len("VM.Standard."):]
    if lang == "en":
        lines = [f"🖥️ {name}", f"State: {state}"]
        if shape:
            lines.append(f"Shape: {shape}")
        lines.append(f"Public IP: {ip or '—'}")
        lines.append(f"CPU: {cpu_display or 'unknown'}")
        lines.append(f"OS: {os_version or 'unknown'}")
        lines.append("Domains: " + (", ".join(domains) if domains else "—"))
        lines.append("Password: " + ("set" if password_present else "not set"))
    else:
        lines = [f"🖥️ {name}", f"状态：{state}"]
        if shape:
            lines.append(f"规格：{shape}")
        lines.append(f"公网 IP：{ip or '—'}")
        lines.append(f"CPU：{cpu_display or '未知'}")
        lines.append(f"系统：{os_version or '未知'}")
        lines.append("域名：" + ("、".join(domains) if domains else "—"))
        lines.append("密码：" + ("已设置" if password_present else "未设置"))
    return "\n".join(lines)


def _parse_callback(data):
    """Return (action, idx, tail) from flexible callback formats.

    Accepted shapes (assumed, see SPEC): i:detail:<idx>,
    i:action:<action>:<idx>, confirm:<action>:<idx>[:<tail>],
    <action>:<idx>[:<tail>].
    """
    parts = data.split(":") if data else []
    known = DISPATCH_ACTIONS + CORE_ACTIONS + ["detail", "changeip"]
    action = ""
    idx = None
    tail = ""
    for i, part in enumerate(parts):
        if part in known:
            action = part
            rest = parts[i + 1:]
            if rest:
                idx = _int_like(rest[0])
                if len(rest) > 1:
                    tail = ":".join(rest[1:])
            break
    if not action and len(parts) >= 2:
        action = parts[-2] if _int_like(parts[-1]) is not None else parts[0]
        idx = _int_like(parts[-1])
    return action, idx, tail


def cpu_deduped(inp):
    inst_id = _s(inp.get("id")) or _s(inp.get("instance_id"))
    host = _s(inp.get("host"))
    now = _num(inp.get("now"))
    if now is None:
        now = 0
    tasks = copy.deepcopy(_dict(inp.get("tasks")))
    cooldown_in = inp.get("cooldown")
    cooldown = copy.deepcopy(_dict(cooldown_in))
    if _num(cooldown_in) is not None:
        cooldown = {inst_id: {"until": cooldown_in}} if inst_id else {}
    base = {"ok": True, "id": inst_id, "host": host,
            "semaphore": CPU_SEMAPHORE}
    if not inst_id:
        return {**base, "model": None, "cached": False, "deduped": False,
                "cooldown_until": None, "calls": [],
                "state": {"tasks": tasks, "cooldown": cooldown}}
    task = tasks.get(inst_id)
    if task:
        model = _s(_dict(task).get("model")) or None
        return {**base, "model": model, "cached": False, "deduped": True,
                "cooldown_until": None,
                "calls": ["await_task", "cleanup_shield"],
                "state": {"tasks": tasks, "cooldown": cooldown}}
    entry = _dict(cooldown.get(inst_id))
    until = _num(entry.get("until"))
    if until is None:
        until = _num(entry.get("expires_at"))
    if until is not None and now < until:
        model = (_s(entry.get("model")) or _s(inp.get("cached_model"))
                 or None)
        return {**base, "model": model, "cached": True, "deduped": False,
                "cooldown_until": until, "calls": [],
                "state": {"tasks": tasks, "cooldown": cooldown}}
    calls = ["semaphore_acquire", "detect_cpu", "cleanup_shield"]
    if _stage(inp) in ("detect", "other"):
        model = None
    else:
        model = _s(inp.get("model")) or None
    if model is None:
        cooldown_until = now + CPU_COOLDOWN_SECONDS
        cooldown[inst_id] = {"until": cooldown_until}
    else:
        cooldown_until = None
        cooldown.pop(inst_id, None)
    return {**base, "model": model, "cached": False, "deduped": False,
            "cooldown_until": cooldown_until, "calls": calls,
            "state": {"tasks": tasks, "cooldown": cooldown}}


def clear_cpu_pending(inp):
    state = copy.deepcopy(_dict(inp.get("state")))
    pending = state.pop("_cpu_pending_msg", None)
    return {"ok": True, "cleared": pending is not None,
            "pending_message_id": copy.deepcopy(pending),
            "calls": [], "state": state}


def refresh_cpu_later(inp):
    lang = _lang(inp)
    stage = _stage(inp)
    detail = inp.get("detail")
    if not isinstance(detail, dict):
        detail = inp.get("inst")
    ip = _s(inp.get("ip")) or _inst_ip(detail)
    idx = _int_like(inp.get("idx"))
    if idx is None:
        idx = 0
    state = copy.deepcopy(_dict(inp.get("state")))
    pending = inp.get("pending")
    if pending is None:
        pending = state.get("_cpu_pending_msg")
    message_id = inp.get("message_id")
    model = None if stage == "model" else (_s(inp.get("model")) or None)
    if stage == "os":
        os_version = _s(inp.get("os_cached")) or _s(inp.get("cached_os"))
    else:
        os_version = _s(inp.get("os_version")) or _s(inp.get("os_cached"))
    domains = _domain_names(inp.get("domains"))
    if not domains:
        domains = _domain_names(inp.get("domain"))
    password_present = bool(inp.get("password_present"))
    base = {"ok": True, "lang": lang, "idx": idx, "model": model,
            "os_version": os_version, "domains": domains,
            "password_present": password_present,
            "cpu_error": model is None, "cached": model is None,
            "parse_mode": "HTML"}
    if pending is not None and message_id is not None and pending != message_id:
        return {**base, "edited": False, "stale": True, "raised": False,
                "text": "", "keyboard": [], "calls": [],
                "state": state}
    state.pop("_cpu_pending_msg", None)
    text = _detail_text(lang, detail, ip, model or "", os_version, domains,
                        password_present)
    keyboard = _actions_kb(lang, idx, _inst_state(detail))
    if stage == "bad_request":
        err = _s(inp.get("error")).lower()
        if "not modified" in err or "not found" in err:
            return {**base, "edited": False, "stale": False,
                    "raised": False, "text": text, "keyboard": keyboard,
                    "calls": ["edit"], "state": state}
        return {**base, "edited": False, "stale": False, "raised": True,
                "text": text, "keyboard": keyboard, "calls": ["edit"],
                "state": state}
    return {**base, "edited": True, "stale": False, "raised": False,
            "text": text, "keyboard": keyboard, "calls": ["edit"],
            "state": state}


def detail_callback(inp):
    lang = _lang(inp)
    data = _s(inp.get("data"))
    _action, idx, _tail = _parse_callback(data)
    if idx is None:
        idx = _int_like(inp.get("idx"))
    inst = inp.get("inst")
    gone_text = INSTANCE_GONE_EN if lang == "en" else INSTANCE_GONE_ZH
    if not isinstance(inst, dict) or not inst:
        return {"ok": True, "answer": True, "data": data, "idx": idx,
                "gone": True, "text": gone_text, "keyboard": _back_kb(lang),
                "calls": ["answer", "edit"], "lang": lang}
    if idx is None:
        idx = 0
    stage = _stage(inp)
    pair = inp.get("pair")
    detail = None
    pair_ip = ""
    if isinstance(pair, dict):
        detail = pair.get("detail")
        pair_ip = _s(pair.get("ip"))
    elif isinstance(pair, list) and pair:
        detail = pair[0]
        if len(pair) > 1:
            pair_ip = _s(pair[1])
    if detail is None:
        detail = inp.get("detail")
    if stage in ("detail", "other") and inp.get("detail_error") is not None:
        return {"ok": True, "answer": True, "data": data, "idx": idx,
                "gone": False, "text": _fmt_error(inp.get("detail_error")),
                "keyboard": _back_kb(lang),
                "calls": ["answer", "edit"], "lang": lang}
    if not isinstance(detail, dict) or not detail:
        detail = inst
    ip = pair_ip or _s(inp.get("ip")) or _inst_ip(inst)
    if stage == "ip":
        ip = ""
    if stage == "domain":
        domains = []
        domain_unknown = True
    else:
        domains = _domain_names(inp.get("domain"))
        if not domains:
            domains = _domain_names(inp.get("domains"))
        domain_unknown = False
    state_name = _inst_state(detail)
    cpu_cached = inp.get("cpu_cached")
    model = ""
    if isinstance(cpu_cached, str):
        model = cpu_cached
    elif isinstance(cpu_cached, dict):
        model = _s(cpu_cached.get("model"))
    if not model:
        model = _s(inp.get("cpu_model")) or _s(_dict(detail).get("cpu_model"))
    host = _s(inp.get("host"))
    pending_cpu = (state_name.upper() == "RUNNING" and bool(ip)
                   and not cpu_cached and bool(host))
    if pending_cpu:
        display = DETECTING_EN if lang == "en" else DETECTING_ZH
    else:
        display = model
    os_version = _s(inp.get("os_cached")) or _s(inp.get("os_version"))
    password_present = bool(inp.get("password_present"))
    text = _detail_text(lang, detail, ip, display, os_version, domains,
                        password_present)
    message_id = inp.get("message_id")
    if message_id is None:
        message_id = inp.get("pending_message_id")
    pending_refresh = bool(pending_cpu and message_id is not None)
    calls = ["answer", "edit"]
    if pending_refresh:
        calls = ["answer", "edit", "create_refresh_task"]
    return {"ok": True, "answer": True, "data": data, "idx": idx,
            "gone": False, "text": text,
            "keyboard": _actions_kb(lang, idx, state_name),
            "calls": calls, "lang": lang, "state": state_name, "ip": ip,
            "domains": domains, "domain_unknown": domain_unknown,
            "cpu": {"model": model or None, "cached": bool(cpu_cached),
                    "pending": pending_cpu, "display": display,
                    "error": not model and not pending_cpu},
            "os_version": os_version,
            "password_present": password_present, "parse_mode": "HTML",
            "pending_refresh": pending_refresh,
            "pending_message_id": copy.deepcopy(message_id)
            if pending_refresh else None}


def action_callback(inp):
    lang = _lang(inp)
    data = _s(inp.get("data"))
    action, idx, _tail = _parse_callback(data)
    if not action:
        action = _s(inp.get("action"))
    if idx is None:
        idx = _int_like(inp.get("idx"))
    if idx is None:
        idx = 0
    inst = inp.get("inst")
    gone_text = INSTANCE_GONE_EN if lang == "en" else INSTANCE_GONE_ZH
    not_impl = NOT_IMPLEMENTED_EN if lang == "en" else NOT_IMPLEMENTED_ZH
    base = {"ok": True, "answer": True, "data": data, "action": action,
            "idx": idx, "lang": lang}
    if not isinstance(inst, dict) or not inst:
        return {**base, "gone": True, "name": "", "item": "",
                "handled": False, "text": gone_text,
                "keyboard": _back_kb(lang),
                "calls": ["answer", "clear_cpu_pending", "edit"],
                "register": None, "pending_idx": None}
    name = _s(_dict(_unwrap(inst)).get("display_name")) \
        or _s(_dict(_unwrap(inst)).get("name"))
    if not name:
        inst_id = _inst_id(inst)
        name = inst_id[-4:] if inst_id else "?"
    if action in DISPATCH_ACTIONS:
        item = "changeip" if action == "ip" else action
        handled = bool(inp.get("dispatch_handled", True))
        if not handled:
            return {**base, "gone": False, "name": name, "item": item,
                    "handled": False, "text": not_impl,
                    "keyboard": _back_kb(lang),
                    "calls": ["answer", "clear_cpu_pending",
                              "dispatch_extra", "edit"],
                    "register": None, "pending_idx": idx}
        return {**base, "gone": False, "name": name, "item": item,
                "handled": True, "text": "", "keyboard": [],
                "calls": ["answer", "clear_cpu_pending", "dispatch_extra"],
                "register": None, "pending_idx": idx}
    if action not in CORE_ACTIONS:
        return {**base, "gone": False, "name": name, "item": action,
                "handled": False, "text": not_impl,
                "keyboard": _back_kb(lang),
                "calls": ["answer", "clear_cpu_pending", "edit"],
                "register": None, "pending_idx": None}
    verb = _verb(action, lang)
    if action == "terminate":
        escaped = _escape_html(name)
        if lang == "en":
            text = (f"⚠️ Terminate instance <b>{escaped}</b>?\n"
                    "This cannot be undone.")
        else:
            text = f"⚠️ 确认删除实例 <b>{escaped}</b>？\n此操作不可恢复。"
        return {**base, "gone": False, "name": name, "item": action,
                "handled": True, "text": text,
                "keyboard": _confirm_kb(lang, action, idx),
                "calls": ["answer", "clear_cpu_pending",
                          "register_confirm", "edit"],
                "register": {"kind": "terminate",
                             "target": _inst_id(inst)},
                "pending_idx": None, "parse_mode": "HTML"}
    if lang == "en":
        text = f"Confirm {verb} instance {name}?"
    else:
        text = f"确认{verb}实例 {name}？"
    return {**base, "gone": False, "name": name, "item": action,
            "handled": True, "text": text,
            "keyboard": _confirm_kb(lang, action, idx),
            "calls": ["answer", "clear_cpu_pending", "edit"],
            "register": None, "pending_idx": None}


def confirm_callback(inp):
    lang = _lang(inp)
    data = _s(inp.get("data"))
    action, idx, tail = _parse_callback(data)
    if not action:
        action = _s(inp.get("action"))
    if idx is None:
        idx = _int_like(inp.get("idx"))
    if idx is None:
        idx = 0
    if not tail:
        tail = _s(inp.get("tail"))
    stage = _stage(inp)
    inst = inp.get("inst")
    gone_text = INSTANCE_GONE_EN if lang == "en" else INSTANCE_GONE_ZH
    not_impl = NOT_IMPLEMENTED_EN if lang == "en" else NOT_IMPLEMENTED_ZH
    verb = _verb(action, lang)
    base = {"ok": True, "answer": True, "data": data, "action": action,
            "idx": idx, "tail": tail, "verb": verb, "lang": lang}
    if action not in CORE_ACTIONS:
        handled = bool(inp.get("extra_handled", True))
        if not handled:
            return {**base, "gone": False, "name": "", "handled": False,
                    "text": not_impl, "keyboard": _back_kb(lang),
                    "calls": ["answer", "handle_confirm_extra", "edit"],
                    "cleared": []}
        return {**base, "gone": False,
                "name": _inst_name(inst) if isinstance(inst, dict) else "",
                "handled": True, "text": "", "keyboard": [],
                "calls": ["answer", "handle_confirm_extra"],
                "cleared": []}
    if not isinstance(inst, dict) or not inst:
        return {**base, "gone": True, "name": "", "handled": False,
                "text": gone_text, "keyboard": _back_kb(lang),
                "calls": ["answer", "edit"], "cleared": []}
    name = _inst_name(inst)
    profile_error = inp.get("profile_error")
    if profile_error or stage == "profile":
        err = profile_error if isinstance(profile_error, str) \
            else inp.get("error")
        return {**base, "gone": False, "name": name, "handled": False,
                "text": _fmt_error(err), "keyboard": _back_kb(lang),
                "calls": ["answer", "edit"], "cleared": []}
    if action == "terminate":
        validate = inp.get("validate", True)
        validate_ok = validate
        validate_error = inp.get("validate_error") or inp.get("error")
        confirmed_id = _s(inp.get("confirmed_id")) \
            or _s(inp.get("confirmed"))
        if isinstance(validate, dict):
            validate_ok = validate.get("ok", True)
            validate_error = validate.get("error") or validate_error
            confirmed_id = confirmed_id or _s(validate.get("confirmed_id")) \
                or _s(validate.get("target"))
        if stage == "validate":
            validate_ok = False
        if not validate_ok:
            return {**base, "gone": False, "name": name, "handled": False,
                    "text": _fmt_error(validate_error),
                    "keyboard": _back_kb(lang),
                    "calls": ["answer", "edit"], "cleared": []}
        if not confirmed_id and tail:
            confirmed_id = tail
        if confirmed_id and confirmed_id != _inst_id(inst):
            text = ("❌ Target mismatch; reopen the instance list."
                    if lang == "en" else "❌ 目标不一致，请重新打开实例列表。")
            return {**base, "gone": False, "name": name, "handled": False,
                    "text": text, "keyboard": _back_kb(lang),
                    "calls": ["answer", "edit"], "cleared": []}
    if stage in ("dispatch", "other"):
        return {**base, "gone": False, "name": name, "handled": False,
                "text": _fmt_error(inp.get("error")),
                "keyboard": _back_kb(lang),
                "calls": ["answer", "dispatch_action", "edit"],
                "cleared": []}
    calls = ["answer", "dispatch_action", "clear_list_cache",
             "clear_detail_cache"]
    cleared = ["list", "detail"]
    if action == "terminate":
        calls += ["delete_cpu_cache", "delete_credential"]
        cleared += ["cpu", "credential"]
        text = (f"✅ Instance {name} terminated." if lang == "en"
                else f"✅ 实例 {name} 已删除。")
    else:
        text = (f"✅ {verb} done: {name}" if lang == "en"
                else f"✅ 已{verb}：{name}")
    calls.append("edit")
    return {**base, "gone": False, "name": name, "handled": True,
            "text": text, "keyboard": _back_kb(lang), "calls": calls,
            "cleared": cleared}


def cancel_callback(inp):
    lang = _lang(inp)
    return {"ok": True, "answer": True,
            "text": CANCEL_EN if lang == "en" else CANCEL_ZH,
            "keyboard": [], "calls": ["answer", "edit", "forget_live"],
            "lang": lang}


def unknown_command(inp):
    lang = _lang(inp)
    return {"ok": True,
            "text": UNKNOWN_COMMAND_EN if lang == "en"
            else UNKNOWN_COMMAND_ZH,
            "keyboard": [], "calls": ["reply"], "lang": lang}


def error_handler(inp):
    lang = _lang(inp)
    stage = _stage(inp)
    err = _s(inp.get("error")).lower()
    chat = inp.get("chat")
    message = inp.get("message")
    notify_error = bool(inp.get("notify_error"))
    base = {"ok": True, "lang": lang}
    if stage == "not_modified" or "not modified" in err \
            or "query is too old" in err or "query too old" in err:
        return {**base, "action": "debug", "text": "", "keyboard": [],
                "calls": [], "logs": ["debug"], "swallowed": False}
    if stage == "message_gone" or "message to edit not found" in err \
            or "message not found" in err:
        text = MESSAGE_GONE_EN if lang == "en" else MESSAGE_GONE_ZH
        if chat:
            return {**base, "action": "send", "text": text, "keyboard": [],
                    "calls": ["send_message"], "logs": ["warning"],
                    "swallowed": notify_error}
        return {**base, "action": "none", "text": text, "keyboard": [],
                "calls": [], "logs": ["warning"], "swallowed": False}
    text = _fmt_error(inp.get("error"))
    if message:
        return {**base, "action": "reply", "text": text, "keyboard": [],
                "calls": ["reply"], "logs": ["exception"],
                "swallowed": notify_error}
    return {**base, "action": "none", "text": text, "keyboard": [],
            "calls": [], "logs": ["exception"], "swallowed": False}


OPS = {
    "cpu_deduped": cpu_deduped,
    "clear_cpu_pending": clear_cpu_pending,
    "refresh_cpu_later": refresh_cpu_later,
    "detail_callback": detail_callback,
    "action_callback": action_callback,
    "confirm_callback": confirm_callback,
    "cancel_callback": cancel_callback,
    "unknown_command": unknown_command,
    "error_handler": error_handler,
}
