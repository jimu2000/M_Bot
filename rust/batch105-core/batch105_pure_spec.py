#!/usr/bin/env python3
"""Batch105 pure-logic spec: tgbot/handlers first (VERSION 3.55, zh).

Text/menu-state/cache/command pure logic. Synthetic instances only;
credentials as presence only. Time is an input. Side effects are
represented as calls/store/keyboard markers.
"""
import copy

LIST_TTL = 30
DETAIL_TTL = 12
PAGE_SIZE = 8

WELCOME_ZH = "👋 欢迎使用 M-探长\n请选择下面的菜单开始管理你的 Oracle 实例。"
WELCOME_EN = "👋 Welcome to M-探长\nPick a menu below to manage your Oracle instances."
HELP_ZH = ("🆘 帮助\n/start 打开主菜单\n/oracle Oracle 菜单\n"
           "/instances 实例列表\n/lang 切换语言\n/help 显示本帮助")
HELP_EN = ("🆘 Help\n/start main menu\n/oracle Oracle menu\n"
           "/instances instance list\n/lang switch language\n/help this help")
ORACLE_TITLE_ZH = "☁️ Oracle 菜单（共 {count} 项）"
ORACLE_TITLE_EN = "☁️ Oracle menu ({count} items)"
NOT_IMPLEMENTED_ZH = "🚧 该功能尚未实现。"
NOT_IMPLEMENTED_EN = "🚧 This feature is not implemented yet."
INSTANCE_GONE_ZH = "⌛ 实例已过期，请重新打开实例列表。"
INSTANCE_GONE_EN = "⌛ Instance expired; reopen the instance list."
SWITCHED_ZH = "✅ 已切换为中文。"
SWITCHED_EN = "✅ Language switched to English."

VERBS = {
    "start": ("开机", "start"), "stop": ("关机", "stop"),
    "restart": ("重启", "restart"), "terminate": ("删除", "terminate"),
    "delete": ("删除", "delete"), "resize": ("调整规格", "resize"),
    "rename": ("改名", "rename"), "changeip": ("换 IP", "change IP"),
    "resume": ("恢复", "resume"), "boot": ("开机", "boot"),
}
MENU_ITEMS = ["instances", "boot", "changeip", "users", "monitor",
              "presets", "quota", "tasks", "cost", "domains",
              "firewall", "bark"]
MENU_LABELS = {
    "instances": ("🖥️ 实例", "🖥️ Instances"), "boot": ("🚀 开机", "🚀 Boot"),
    "changeip": ("🔁 换 IP", "🔁 Change IP"), "users": ("👥 用户", "👥 Users"),
    "monitor": ("📡 监控", "📡 Monitor"), "presets": ("⭐ 预设", "⭐ Presets"),
    "quota": ("📊 额度", "📊 Quota"), "tasks": ("⏰ 任务", "⏰ Tasks"),
    "cost": ("💰 费用", "💰 Cost"), "domains": ("🌐 域名", "🌐 Domains"),
    "firewall": ("🛡️ 防火墙", "🛡️ Firewall"), "bark": ("🔔 Bark", "🔔 Bark"),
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


def _inst_name(inst):
    inst = _dict(inst)
    return _s(inst.get("display_name")) or _s(inst.get("name")) or "?"


def _inst_state(inst):
    inst = _dict(inst)
    return (_s(inst.get("state")) or _s(inst.get("lifecycle_state"))
            or _s(inst.get("lifecycle-state")))


def _main_kb(lang):
    if lang == "en":
        return [[_btn("☁️ Oracle", "o:menu"), _btn("🖥️ Instances", "o:instances")],
                [_btn("🆘 Help", "o:help"), _btn("🌐 中文", "o:lang")]]
    return [[_btn("☁️ Oracle 菜单", "o:menu"), _btn("🖥️ 实例列表", "o:instances")],
            [_btn("🆘 帮助", "o:help"), _btn("🌐 English", "o:lang")]]


def _oracle_kb(lang, page, states):
    states = _dict(states)
    page = max(0, page)
    chunk = MENU_ITEMS[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    rows = []
    for item in chunk:
        label = MENU_LABELS[item][1 if lang == "en" else 0]
        if item in states:
            label = ("✅ " if states[item] else "⬜ ") + label
        rows.append([_btn(label, "o:" + item)])
    nav = []
    if page > 0:
        nav.append(_btn("⬅️ 上一页" if lang == "zh" else "⬅️ Prev",
                        f"o:page:{page - 1}"))
    if (page + 1) * PAGE_SIZE < len(MENU_ITEMS):
        nav.append(_btn("下一页 ➡️" if lang == "zh" else "Next ➡️",
                        f"o:page:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([_btn("🌐 English" if lang == "zh" else "🌐 中文", "o:lang")])
    return rows


def _oracle_text(lang, count):
    n = _int_like(count)
    if n is None:
        n = len(MENU_ITEMS)
    tpl = ORACLE_TITLE_EN if lang == "en" else ORACLE_TITLE_ZH
    return tpl.format(count=n)


def action_verb(inp):
    action = _s(inp.get("action"))
    lang = _lang(inp)
    pair = VERBS.get(action)
    verb = pair[1 if lang == "en" else 0] if pair else action
    return {"ok": True, "verb": verb, "key": "instances.verb_" + action,
            "lang": lang}


def welcome_text(inp):
    lang = _lang(inp)
    return {"ok": True, "text": WELCOME_EN if lang == "en" else WELCOME_ZH,
            "lang": lang}


def help_text(inp):
    lang = _lang(inp)
    return {"ok": True, "text": HELP_EN if lang == "en" else HELP_ZH,
            "lang": lang}


def oracle_menu_text(inp):
    lang = _lang(inp)
    count = inp.get("count")
    if count is None and isinstance(inp.get("items"), list):
        count = len(inp["items"])
    n = _int_like(count)
    if n is None:
        n = len(MENU_ITEMS)
    return {"ok": True, "text": _oracle_text(lang, n), "count": n,
            "lang": lang}


def handlers_constants(inp):
    return {"ok": True, "list_ttl": LIST_TTL, "detail_ttl": DETAIL_TTL,
            "page_size": PAGE_SIZE, "menu_items": list(MENU_ITEMS),
            "welcome_zh": WELCOME_ZH, "welcome_en": WELCOME_EN,
            "help_zh": HELP_ZH, "help_en": HELP_EN,
            "oracle_title_zh": ORACLE_TITLE_ZH,
            "oracle_title_en": ORACLE_TITLE_EN,
            "not_implemented_zh": NOT_IMPLEMENTED_ZH,
            "not_implemented_en": NOT_IMPLEMENTED_EN,
            "instance_gone_zh": INSTANCE_GONE_ZH,
            "instance_gone_en": INSTANCE_GONE_EN,
            "switched_zh": SWITCHED_ZH, "switched_en": SWITCHED_EN}


def dispatch_extra(inp):
    item = _s(inp.get("item"))
    if not inp.get("import_ok", True) or _s(inp.get("error_stage")) == "import":
        return {"ok": True, "handled": False, "item": item,
                "calls": [], "logs": ["handlers_extra import failed"]}
    if not inp.get("dispatch_exists", True):
        return {"ok": True, "handled": False, "item": item,
                "calls": [], "logs": []}
    handled = inp.get("handled", True) is not False
    return {"ok": True, "handled": handled, "item": item,
            "calls": ["dispatch_oracle_action"], "logs": []}


def handle_confirm_extra(inp):
    action = _s(inp.get("action"))
    idx = inp.get("idx")
    tail = inp.get("tail")
    if not inp.get("import_ok", True) or _s(inp.get("error_stage")) == "import":
        return {"ok": True, "handled": False, "action": action,
                "args": [], "calls": [],
                "logs": ["handlers_extra import failed"]}
    if not inp.get("confirm_exists", True):
        return {"ok": True, "handled": False, "action": action,
                "args": [], "calls": [], "logs": []}
    args = ["query", action, copy.deepcopy(idx)]
    if tail:
        args.append(copy.deepcopy(tail))
    handled = inp.get("handled", True) is not False
    return {"ok": True, "handled": handled, "action": action,
            "args": args, "calls": ["handle_confirm"], "logs": []}


def menu_states_safe(inp):
    if (not inp.get("import_ok", True)
            or not inp.get("get_exists", True)
            or _s(inp.get("error_stage")) in ("import", "other")
            or inp.get("error")):
        return {"ok": True, "states": None, "calls": []}
    states = inp.get("states")
    return {"ok": True,
            "states": copy.deepcopy(states) if isinstance(states, dict) else None,
            "calls": ["menu_states"]}


def current_account_label(inp):
    profile = _s(inp.get("profile"))
    stage = _s(inp.get("error_stage"))
    if not inp.get("import_ok", True) or stage in ("import", "label"):
        return {"ok": True, "label": profile, "profile": profile}
    label = _s(inp.get("label")) or profile
    region = _s(inp.get("region"))
    home = _s(inp.get("home_region"))
    if stage != "region" and region and home and region != home:
        label = label + " · " + (_s(inp.get("region_label")) or region)
    return {"ok": True, "label": label, "profile": profile}


def unwrap_data(inp):
    data = inp.get("data")
    if isinstance(data, dict) and "data" in data:
        value = copy.deepcopy(data["data"])
    elif data:
        value = copy.deepcopy(data)
    else:
        value = {}
    return {"ok": True, "value": value}


def _clear_cache(inp, kind):
    state = copy.deepcopy(_dict(inp.get("state")))
    gen = _int_like(state.get("generation"))
    if gen is None:
        gen = _int_like(inp.get("generation")) or 0
    state["cache"] = {}
    state["inflight"] = {}
    state["generation"] = gen + 1
    out = {"ok": True, "state": state, "generation": gen + 1,
           "ttl": LIST_TTL if kind == "list" else DETAIL_TTL,
           "calls": [f"clear_{kind}_cache"]}
    if kind == "detail":
        out["id"] = copy.deepcopy(inp.get("id"))
    return out


def clear_list_cache(inp):
    return _clear_cache(inp, "list")


def clear_detail_cache(inp):
    return _clear_cache(inp, "detail")


def fetch_list(inp):
    lang = _lang(inp)
    if _s(inp.get("error_stage")) == "list" or inp.get("error"):
        return {"ok": True, "instances": None, "cached": False,
                "cache": None,
                "text": _fmt_error(inp.get("error") or inp.get("error_text")),
                "keyboard": _back_kb(lang), "calls": ["list_instances"]}
    instances = copy.deepcopy(_list(inp.get("instances")))
    ips = _list(inp.get("ips"))
    for inst, ip in zip(instances, ips):
        if isinstance(inst, dict) and ip:
            inst["public-ip"] = copy.deepcopy(ip)
    label = _s(inp.get("label"))
    head = "🖥️ 实例列表" if lang == "zh" else "🖥️ Instances"
    if label:
        head += f"（{label}）"
    lines = [f"{head}：共 {len(instances)} 台" if lang == "zh"
             else f"{head}: {len(instances)}"]
    rows = []
    for i, inst in enumerate(instances):
        name = _inst_name(inst)
        state = _inst_state(inst)
        ip = _s(_dict(inst).get("public-ip")) or _s(_dict(inst).get("public_ip"))
        line = f"{i + 1}. {name}"
        if state:
            line += f" [{state}]"
        if ip:
            line += f" {ip}"
        lines.append(line)
        rows.append([_btn(name, f"i:detail:{i}")])
    if not instances:
        lines.append("暂无实例。" if lang == "zh" else "No instances.")
    rows.append([_btn("🔄 刷新" if lang == "zh" else "🔄 Refresh",
                      "i:refresh")])
    rows.append(_back_kb(lang)[0])
    gen = _int_like(inp.get("generation"))
    cur = _int_like(inp.get("current_generation"))
    cached = gen is not None and cur is not None and gen == cur
    now = _num(inp.get("now")) or 0
    cache = ({"instances": copy.deepcopy(instances),
              "expires_at": now + LIST_TTL, "generation": gen}
             if cached else None)
    return {"ok": True, "instances": instances, "cached": cached,
            "cache": cache, "text": "\n".join(lines), "keyboard": rows,
            "calls": ["list_instances", "attach_public_ips"]}


def _expiry(entry):
    entry = _dict(entry)
    for k in ("expires_at", "expires", "expiry"):
        n = _num(entry.get(k))
        if n is not None:
            return n
    return None


def _result_parts(result):
    if isinstance(result, list):
        return copy.deepcopy(result), "", []
    result = _dict(result)
    inst = result.get("instances")
    return (copy.deepcopy(inst) if isinstance(inst, list) else None,
            _s(result.get("text")),
            copy.deepcopy(result.get("keyboard"))
            if isinstance(result.get("keyboard"), list) else [])


def load_list(inp):
    lang = _lang(inp)
    key = [_s(inp.get("profile")), _s(inp.get("region")), lang]
    now = _num(inp.get("now")) or 0
    entry = _dict(inp.get("entry"))
    exp = _expiry(entry)
    if not inp.get("refresh") and entry and exp is not None and now < exp:
        instances, text, kb = _result_parts(entry)
        return {"ok": True, "key": key, "source": "cache",
                "instances": instances, "text": text, "keyboard": kb,
                "store": True, "generation": _int_like(entry.get("generation")),
                "calls": ["store_instances"]}
    instances, text, kb = _result_parts(inp.get("result"))
    gen = _int_like(inp.get("generation"))
    if gen is None:
        gen = (_int_like(entry.get("generation")) or 0) + 1
    if inp.get("inflight"):
        calls = ["shield_inflight"]
        source = "inflight"
    else:
        calls = ["create_inflight", "shield_inflight", "cleanup_inflight"]
        source = "fetch"
    return {"ok": True, "key": key, "source": source,
            "instances": instances, "text": text, "keyboard": kb,
            "store": instances is not None, "generation": gen,
            "calls": calls}


def fetch_detail(inp):
    stage = _s(inp.get("error_stage"))
    detail = inp.get("detail")
    ip = inp.get("ip")
    if stage == "detail" or inp.get("detail_error") or detail is None:
        return {"ok": True, "detail": None,
                "ip": copy.deepcopy(ip) if stage != "other" else None,
                "pair": [None, copy.deepcopy(ip) if stage != "other" else None],
                "cached": False, "cache": None,
                "calls": ["gather_detail"]}
    gen = _int_like(inp.get("generation"))
    cur = _int_like(inp.get("current_generation"))
    if cur is None:
        cur = _int_like(inp.get("current"))
    cached = gen is not None and cur is not None and gen == cur
    now = _num(inp.get("now")) or 0
    cache = ({"detail": copy.deepcopy(detail), "ip": copy.deepcopy(ip),
              "expires_at": now + DETAIL_TTL, "generation": gen}
             if cached else None)
    return {"ok": True, "detail": copy.deepcopy(detail),
            "ip": copy.deepcopy(ip),
            "pair": [copy.deepcopy(detail), copy.deepcopy(ip)],
            "cached": cached, "cache": cache, "calls": ["gather_detail"]}


def get_detail(inp):
    key = [_s(inp.get("profile")), _s(inp.get("region")),
           copy.deepcopy(inp.get("id"))]
    now = _num(inp.get("now")) or 0
    entry = _dict(inp.get("entry"))
    exp = _expiry(entry)
    if entry and exp is not None and now < exp:
        detail = copy.deepcopy(entry.get("detail"))
        ip = copy.deepcopy(entry.get("ip"))
        return {"ok": True, "key": key, "source": "cache",
                "detail": detail, "ip": ip, "pair": [detail, ip],
                "calls": []}
    result = _dict(inp.get("result"))
    detail = copy.deepcopy(result.get("detail"))
    ip = copy.deepcopy(result.get("ip"))
    if inp.get("inflight"):
        calls, source = ["shield_inflight"], "inflight"
    else:
        calls = ["create_inflight", "shield_inflight", "cleanup_inflight"]
        source = "fetch"
    return {"ok": True, "key": key, "source": source, "detail": detail,
            "ip": ip, "pair": [detail, ip], "calls": calls}


def start_command(inp):
    lang = _lang(inp)
    return {"ok": True, "calls": ["reply"],
            "text": WELCOME_EN if lang == "en" else WELCOME_ZH,
            "keyboard": _main_kb(lang), "lang": lang}


def help_command(inp):
    lang = _lang(inp)
    return {"ok": True, "calls": ["reply_text"],
            "text": HELP_EN if lang == "en" else HELP_ZH, "lang": lang}


def lang_command(inp):
    cur = _lang(inp)
    new = _s(inp.get("new_lang"))
    if new not in ("zh", "en"):
        new = "en" if cur == "zh" else "zh"
    return {"ok": True, "calls": ["set_lang", "reply"],
            "user_id": copy.deepcopy(inp.get("user_id")),
            "lang": new,
            "text": SWITCHED_EN if new == "en" else SWITCHED_ZH,
            "keyboard": _main_kb(new)}


def oracle_command(inp):
    lang = _lang(inp)
    label = _s(inp.get("label"))
    text = _oracle_text(lang, inp.get("count"))
    if label:
        text = f"{label}\n{text}"
    return {"ok": True, "calls": ["reply"], "text": text,
            "keyboard": _oracle_kb(lang, 0, inp.get("states")),
            "page": 0, "lang": lang, "label": label}


def instances_command(inp):
    lang = _lang(inp)
    text = _s(inp.get("text"))
    kb = inp.get("keyboard")
    return {"ok": True, "calls": ["load_list", "reply"],
            "text": text or ("🖥️ 实例列表" if lang == "zh" else "🖥️ Instances"),
            "keyboard": copy.deepcopy(kb) if isinstance(kb, list)
            else _back_kb(lang),
            "lang": lang}


def cleanup_switch(inp):
    if not inp.get("import_ok", True) or not inp.get("delete_exists", True) \
            or _s(inp.get("error_stage")) == "import":
        return {"ok": True, "calls": [], "delete_ids": []}
    current = inp.get("current_message_id")
    if current is None:
        current = inp.get("current_id")
    ids = []
    for mid in _list(inp.get("message_ids")) + [inp.get("query_message_id")]:
        if mid is not None and mid != current and mid not in ids:
            ids.append(copy.deepcopy(mid))
    if inp.get("chat_id") is None:
        ids = []
    return {"ok": True,
            "calls": ["delete_message"] * len(ids),
            "delete_ids": ids, "chat_id": copy.deepcopy(inp.get("chat_id"))}


def oracle_menu_callback(inp):
    lang = _lang(inp)
    data = _s(inp.get("data"))
    parts = data.split(":") if data else []
    base = {"ok": True, "answer": True, "data": data}
    if data == "o:lang":
        new = _s(inp.get("new_lang"))
        if new not in ("zh", "en"):
            new = "en" if lang == "zh" else "zh"
        label = _s(inp.get("label"))
        text = _oracle_text(new, inp.get("count"))
        if label:
            text = f"{label}\n{text}"
        return {**base, "calls": ["answer", "clear_cpu_cache", "set_lang",
                                  "cleanup_switch", "reply"],
                "lang": new, "page": 0, "text": text,
                "keyboard": _oracle_kb(new, 0, inp.get("states"))}
    if data == "o:menu":
        label = _s(inp.get("label"))
        text = _oracle_text(lang, inp.get("count"))
        if label:
            text = f"{label}\n{text}"
        return {**base, "calls": ["answer", "clear_cpu_cache",
                                  "cleanup_switch", "reply"],
                "lang": lang, "page": 0, "text": text,
                "keyboard": _oracle_kb(lang, 0, inp.get("states"))}
    if len(parts) == 3 and parts[1] == "page":
        page = _int_like(parts[2])
        if page is None:
            page = 0
        page = max(0, page)
        label = _s(inp.get("label"))
        text = _oracle_text(lang, inp.get("count"))
        if label:
            text = f"{label}\n{text}"
        return {**base, "calls": ["answer", "clear_cpu_cache", "edit"],
                "lang": lang, "page": page, "text": text,
                "keyboard": _oracle_kb(lang, page, inp.get("states"))}
    if data == "o:instances":
        kb = inp.get("keyboard")
        return {**base, "calls": ["answer", "clear_cpu_cache",
                                  "load_list", "edit"],
                "lang": lang, "page": 0,
                "text": _s(inp.get("text")) or
                ("🖥️ 实例列表" if lang == "zh" else "🖥️ Instances"),
                "keyboard": copy.deepcopy(kb) if isinstance(kb, list)
                else _back_kb(lang)}
    item = parts[1] if len(parts) > 1 else ""
    if not inp.get("dispatch_handled", True):
        return {**base, "calls": ["answer", "clear_cpu_cache",
                                  "dispatch_extra", "reply"],
                "item": item, "handled": False, "lang": lang,
                "text": NOT_IMPLEMENTED_EN if lang == "en"
                else NOT_IMPLEMENTED_ZH,
                "keyboard": _back_kb(lang)}
    return {**base, "calls": ["answer", "clear_cpu_cache",
                              "dispatch_extra"],
            "item": item, "handled": True, "lang": lang,
            "text": "", "keyboard": []}


def instance_list_callback(inp):
    lang = _lang(inp)
    kb = inp.get("keyboard")
    return {"ok": True, "answer": True,
            "calls": ["answer", "clear_list_cache", "load_list", "edit"],
            "refresh": True, "lang": lang,
            "text": _s(inp.get("text")) or
            ("🖥️ 实例列表" if lang == "zh" else "🖥️ Instances"),
            "keyboard": copy.deepcopy(kb) if isinstance(kb, list)
            else _back_kb(lang)}


def noop_callback(inp):
    return {"ok": True, "answer": True, "calls": ["answer"],
            "text": "", "keyboard": []}


OPS = {
    "action_verb": action_verb,
    "welcome_text": welcome_text,
    "help_text": help_text,
    "oracle_menu_text": oracle_menu_text,
    "handlers_constants": handlers_constants,
    "dispatch_extra": dispatch_extra,
    "handle_confirm_extra": handle_confirm_extra,
    "menu_states_safe": menu_states_safe,
    "current_account_label": current_account_label,
    "unwrap_data": unwrap_data,
    "clear_list_cache": clear_list_cache,
    "fetch_list": fetch_list,
    "load_list": load_list,
    "clear_detail_cache": clear_detail_cache,
    "fetch_detail": fetch_detail,
    "get_detail": get_detail,
    "start_command": start_command,
    "help_command": help_command,
    "lang_command": lang_command,
    "oracle_command": oracle_command,
    "instances_command": instances_command,
    "cleanup_switch": cleanup_switch,
    "oracle_menu_callback": oracle_menu_callback,
    "instance_list_callback": instance_list_callback,
    "noop_callback": noop_callback,
}
