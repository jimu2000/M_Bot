"""Batch86 pure spec: tgbot/handlers_extra boot (VERSION 3.52, zh).

Boot form confirm/save, reserved-IP picker, callbacks, presets, input/document,
grabber/DD/notify/resume, CPU toggle, go. Synthetic inputs only; credentials
only as presence flags. Side effects returned as markers (calls/logs/text).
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

def tail4(v):
    v = s(v)
    return v[-4:] if len(v) > 4 else v

def btn(text, data):
    return {"text": text, "callback_data": data}

def form_of(inp):
    return dict(d(or_val(inp.get("form"), inp.get("preset"), default={})))

def shape_short(shape):
    return s(shape).replace("VM.Standard.", "")

def form_text(form):
    lines = ["🚀 开机配置：", "",
             f"规格：{s(or_val(form.get('shape'), default='?'))}",
             f"实例名：{s(or_val(form.get('display_name'), form.get('display'), form.get('name'), default='?'))}"]
    if truthy(form.get("ocpus")) or truthy(form.get("memory_gb")) or truthy(form.get("memory")):
        lines.append(f"配置：{s(or_val(form.get('ocpus'), default=0))} 核 / {s(or_val(form.get('memory_gb'), form.get('memory'), default=0))}GB")
    lines.append(f"数量：{s(or_val(form.get('count'), default=1))}")
    return "\n".join(lines)

def quota_of(inp):
    q = d(inp.get("quota"))
    if stage(inp) == "quota":
        return {"ok": False, "reason": err_text(inp, "配额预检失败")}
    if q:
        return {"ok": truthy(q.get("ok")) if "ok" in q else True,
                "reason": s(q.get("reason"))}
    return None

def summary_text(form, inp):
    text = form_text(form)
    q = quota_of(inp)
    if q is not None:
        mark = "✅" if q["ok"] else "❌"
        text += f"\n配额预检：{mark} {q['reason']}".rstrip()
    return text

def form_keyboard():
    return [[btn("确定开机", "bf:confirm")],
            [btn("保存为快捷开机", "bf:save")],
            [btn("取消", "bf:cancel_input")]]

def confirm_keyboard():
    return [[btn("确定开机", "bf:confirm")],
            [btn("保存为快捷开机", "bf:save")],
            [btn("返回", "bf:back")]]

def password_present(inp, form):
    return bool(truthy(form.get("root_login")) and
                (truthy(form.get("password_present")) or truthy(inp.get("password_present"))))

def idx_from_data(data):
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        return int(data)
    tail = s(data).rsplit(":", 1)[-1]
    v = parse_int(tail, -1)
    return -1 if v is None else v

def preset_at(inp):
    presets = lst(inp.get("presets"))
    idx = idx_from_data(inp.get("data"))
    if idx < 0 or idx >= len(presets):
        return idx, None
    return idx, d(presets[idx])

EXPIRED_FORM = "表单已过期，请重新打开菜单 1（开机）。"
PRESET_GONE = "该配置已不存在，请重新打开菜单 17。"

# --- boot form ---
def handle_boot(inp):
    form = form_of(inp)
    form.pop("editing", None)
    return {"ok": True, "action": "reply", "text": form_text(form),
            "keyboard": form_keyboard(), "form": form}

def edit_boot(inp):
    form = inp.get("form")
    query = inp.get("query")
    if not truthy(form) or not truthy(query):
        return {"ok": True, "edited": False}
    f = d(form)
    out = {"ok": True, "edited": stage(inp) != "edit",
           "answer": s(inp.get("notice")), "alert": truthy(inp.get("alert")),
           "text": form_text(f), "keyboard": form_keyboard(), "form": f}
    return out

def uniquify_names(inp):
    base = s(or_val(inp.get("base"), inp.get("name"), default="instance"))
    count = parse_int(inp.get("count"), 1)
    if count is None:
        count = 1
    existing = set(s(x) for x in lst(inp.get("existing")))
    names = []
    if count <= 1:
        cand = base
        suffix = 2
        while cand in existing:
            cand = f"{base}-{suffix}"
            suffix += 1
        names = [cand]
    else:
        for i in range(1, count + 1):
            cand = f"{base}-{i}"
            suffix = 2
            while cand in existing or cand in names:
                cand = f"{base}-{i}-{suffix}"
                suffix += 1
            names.append(cand)
    return {"ok": True, "names": names}

def _validate_errors(inp):
    errs = [s(e) for e in lst(inp.get("errors")) if truthy(e)]
    return errs

def boot_form_confirm(inp):
    form = form_of(inp)
    deploy = d(inp.get("deploy"))
    region = or_val(inp.get("region"), deploy.get("region"), form.get("region"))
    profile = or_val(inp.get("profile"), deploy.get("profile"), form.get("profile"))
    errs = _validate_errors(inp)
    if errs:
        text = "配置不完整：\n" + "\n".join(f"• {e}" for e in errs)
        return {"ok": True, "action": "reply", "text": text,
                "keyboard": form_keyboard(), "form": form,
                "region": region, "profile": profile}
    if stage(inp) in ("build", "value", "cli"):
        return {"ok": True, "action": "reply",
                "text": f"❌ {err_text(inp, '构建开机配置失败')}",
                "keyboard": form_keyboard(), "form": form,
                "region": region, "profile": profile}
    preset = dict(form)
    preset.setdefault("count", 1)
    return {"ok": True, "action": "confirm", "text": summary_text(form, inp),
            "keyboard": confirm_keyboard(), "form": form, "preset": preset,
            "pending": True, "password_present": password_present(inp, form),
            "quota": quota_of(inp), "region": region, "profile": profile}

def boot_form_save(inp):
    form = form_of(inp)
    errs = _validate_errors(inp)
    if errs:
        text = "配置不完整：\n" + "\n".join(f"• {e}" for e in errs)
        return {"ok": True, "action": "reply", "text": text,
                "keyboard": form_keyboard(), "form": form}
    if stage(inp) in ("build", "value", "cli"):
        return {"ok": True, "action": "reply",
                "text": f"❌ {err_text(inp, '构建开机配置失败')}",
                "keyboard": form_keyboard(), "form": form}
    shape = shape_short(form.get("shape"))
    display = s(or_val(form.get("display_name"), form.get("display"), form.get("name"), default="?"))
    ocpus = s(or_val(form.get("ocpus"), default=0))
    memory = s(or_val(form.get("memory_gb"), form.get("memory"), default=0))
    editing = parse_int(form.get("editing"), None)
    presets = lst(inp.get("presets"))
    saved = dict(form)
    saved.pop("editing", None)
    saved.pop("root_password", None)
    if editing is not None and 0 <= editing < len(presets):
        new_presets = list(presets)
        new_presets[editing] = saved
        text = (f"✏️ 已更新快捷开机配置：{display}（{shape}，{ocpus} 核 / {memory}GB）。\n"
                "菜单 17（快捷开机）里可以一键用它开机。")
        return {"ok": True, "action": "reply", "text": text, "updated": True,
                "presets": new_presets, "keyboard": [[btn("返回", "o:presets")]]}
    text = (f"💾 已保存为快捷开机：{display}（{shape}，{ocpus} 核 / {memory}GB）。\n"
            "菜单 17（快捷开机）里可以一键用它开机。")
    return {"ok": True, "action": "reply", "text": text, "updated": False,
            "presets": presets + [saved], "keyboard": [[btn("返回", "o:presets")]]}

def _unbound(ips):
    out = []
    for ip in lst(ips):
        ip = d(ip)
        if not truthy(ip.get("assigned")) and not truthy(ip.get("bound")):
            out.append(ip)
    return out

def resip_picker(inp):
    form = form_of(inp)
    if stage(inp) is not None:
        return {"ok": True, "action": "reply",
                "text": f"❌ 查保留 IP 失败：{err_text(inp)}",
                "keyboard": [[btn("返回", "bf:resip:back")]], "form": form}
    ips = _unbound(inp.get("ips"))
    if not ips:
        return {"ok": True, "action": "reply", "text": "没有可用的保留 IP。",
                "keyboard": [[btn("返回", "bf:resip:back")]], "form": form, "ips": []}
    region = s(or_val(inp.get("region"), form.get("region"), default="?"))
    lines = [f"选择保留 IP（{region}）："]
    rows = []
    for i, ip in enumerate(ips):
        label = s(or_val(ip.get("address"), ip.get("ip"), ip.get("id"), default="?"))
        name = s(ip.get("name"))
        lines.append(f"• {label}" + (f"（{name}）" if name else ""))
        rows.append([btn(label + (f" {name}" if name else ""), f"bf:resip:{i}")])
    rows.append([btn("返回", "bf:resip:back")])
    return {"ok": True, "action": "reply", "text": "\n".join(lines),
            "keyboard": rows, "form": form, "ips": ips}

def resip_pick(inp):
    form = form_of(inp)
    parts = lst(inp.get("parts"))
    data = s(inp.get("data"))
    tail = s(parts[-1]) if parts else data.rsplit(":", 1)[-1]
    if tail == "back":
        form.pop("resip_ips", None)
        return {"ok": True, "action": "reply", "text": form_text(form),
                "keyboard": form_keyboard(), "form": form}
    idx = parse_int(tail, -1)
    ips = lst(or_val(inp.get("ips"), form.get("resip_ips"), default=[]))
    if idx is None or idx < 0 or idx >= len(ips):
        return {"ok": True, "action": "reply", "text": "该保留 IP 已不存在，请重新选择。",
                "keyboard": [[btn("返回", "bf:resip:back")]], "form": form}
    chosen = d(ips[idx])
    form.pop("resip_ips", None)
    form["public_ip_mode"] = "reserved_existing"
    form["reserved_ip_id"] = chosen.get("id")
    form["reserved_ip_address"] = or_val(chosen.get("address"), chosen.get("ip"))
    form["reserved_ip_name"] = chosen.get("name")
    form["assign_public_ip"] = True
    return {"ok": True, "action": "reply", "text": form_text(form),
            "keyboard": form_keyboard(), "form": form, "chosen": chosen}

def boot_form_callback(inp):
    data = s(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else (parts[0] if parts else "")
    form = inp.get("form")
    pending = d(inp.get("pending"))
    if action == "noop":
        return {"ok": True, "action": "answer", "answer": ""}
    if action == "cancel_input":
        if not truthy(form):
            return {"ok": True, "action": "reply", "text": EXPIRED_FORM, "form": None, "pending": None}
        return {"ok": True, "action": "reply", "text": form_text(d(form)),
                "keyboard": form_keyboard(), "form": d(form), "pending": None}
    if action == "back":
        if not truthy(form):
            return {"ok": True, "action": "reply", "text": EXPIRED_FORM, "form": None}
        return {"ok": True, "action": "reply", "text": form_text(d(form)),
                "keyboard": form_keyboard(), "form": d(form)}
    if not truthy(form) and action not in ("oneclick",):
        return {"ok": True, "action": "reply", "text": EXPIRED_FORM, "form": None}
    f = d(form)
    if action == "oneclick":
        return {"ok": True, "action": "confirm", "text": summary_text(f, inp),
                "keyboard": confirm_keyboard(), "form": f, "pending": True}
    if action in ("confirm", "save"):
        sub = dict(inp)
        sub["form"] = f
        return boot_form_confirm(sub) if action == "confirm" else boot_form_save(sub)
    if action == "script":
        return {"ok": True, "action": "prompt", "pending": {"kind": "boot_script"},
                "text": "请粘贴脚本内容，或上传脚本文件。", "form": f,
                "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]}
    if action == "key":
        kind = parts[2] if len(parts) > 2 else ""
        if kind == "generate":
            keygen = d(inp.get("keygen"))
            f = dict(f)
            f["ssh_public_key"] = keygen.get("public")
            out = {"ok": True, "action": "reply", "text": form_text(f),
                   "keyboard": form_keyboard(), "form": f,
                   "document": {"filename": "id_ed25519",
                                "private_present": truthy(keygen.get("private_present")),
                                "caption": "私钥只显示一次，请立即保存。"},
                   "warnings": []}
            if stage(inp) == "send":
                out["warnings"] = [f"私钥文件发送失败：{err_text(inp)}"]
            return out
        return {"ok": True, "action": "prompt", "pending": {"kind": "boot_sshkey"},
                "text": "请粘贴 SSH 公钥（单行公钥，不要发私钥）。", "form": f,
                "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]}
    if action == "pubip":
        return resip_picker(inp)
    if action == "resip":
        sub = dict(inp)
        sub["parts"] = parts
        return resip_pick(sub)
    if action == "custom":
        kind = parts[2] if len(parts) > 2 else ""
        if not kind:
            return {"ok": True, "action": "answer", "answer": "未知的自定义项。"}
        return {"ok": True, "action": "prompt",
                "pending": {"kind": f"boot_{kind}"},
                "text": f"请输入{kind}：", "form": f,
                "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]}
    if len(parts) < 3 and action not in ("toggle",):
        return {"ok": True, "action": "answer", "answer": "无效的表单操作。"}
    toggle = d(inp.get("toggle"))
    if truthy(toggle.get("changed")):
        return {"ok": True, "action": "edit", "text": form_text(f),
                "keyboard": form_keyboard(), "form": f,
                "notice": s(toggle.get("notice"))}
    return {"ok": True, "action": "answer", "answer": s(toggle.get("notice"))}

def preset_load(inp):
    idx, preset = preset_at(inp)
    if preset is None:
        return {"ok": True, "action": "reply", "text": PRESET_GONE}
    form = dict(preset)
    form.setdefault("count", 1)
    form.setdefault("assign_public_ip", True)
    form.setdefault("ipv6", False)
    form.setdefault("root_login", False)
    if truthy(inp.get("mismatch")):
        return {"ok": True, "action": "reply",
                "text": f"❌ {err_text(inp, '该配置与当前账号/区域不匹配')}", "form": form}
    return {"ok": True, "action": "confirm", "text": summary_text(form, inp),
            "keyboard": confirm_keyboard(), "form": form, "pending": True,
            "password_present": password_present(inp, form), "quota": quota_of(inp)}

def preset_edit(inp):
    idx, preset = preset_at(inp)
    if preset is None:
        return {"ok": True, "action": "reply", "text": PRESET_GONE}
    form = dict(preset)
    form["editing"] = idx
    display = s(or_val(form.get("display_name"), form.get("display"), form.get("name"), default="?"))
    text = (f"✏️ 正在编辑快捷开机配置：{display}\n"
            "改好后点“保存为快捷开机”原地更新，或点“确定开机”直接用改后的配置开机。\n\n"
            + form_text(form))
    return {"ok": True, "action": "reply", "text": text,
            "keyboard": form_keyboard(), "form": form}

def preset_delete(inp):
    idx, preset = preset_at(inp)
    if preset is None:
        return {"ok": True, "action": "reply", "text": PRESET_GONE}
    name = s(or_val(preset.get("display_name"), preset.get("display"), preset.get("name"), default="?"))
    return {"ok": True, "action": "reply",
            "text": f"确认删除快捷开机配置「{name}」？",
            "keyboard": [[btn("确认删除", f"b:delok:{idx}")], [btn("返回", "o:presets")]]}

def preset_delete_confirm(inp):
    idx, preset = preset_at(inp)
    if preset is None:
        return {"ok": True, "action": "reply", "text": PRESET_GONE}
    name = s(or_val(preset.get("display_name"), preset.get("display"), preset.get("name"), default="?"))
    presets = [p for i, p in enumerate(lst(inp.get("presets"))) if i != idx]
    return {"ok": True, "action": "reply",
            "text": f"🗑️ 已删除快捷开机配置「{name}」。",
            "notice": f"🗑️ 已删除快捷开机配置「{name}」。",
            "presets": presets, "keyboard": [[btn("返回", "o:presets")]]}

def boot_form_input(inp):
    form = inp.get("form")
    if not truthy(form):
        return {"ok": True, "action": "reply", "text": EXPIRED_FORM, "form": None}
    f = dict(d(form))
    kind = s(inp.get("kind"))
    text = s(inp.get("text"))
    result = d(inp.get("set_result"))
    if kind == "boot_script" or kind == "script":
        if not text.strip():
            return {"ok": True, "action": "reply", "text": "脚本内容为空，已取消上传。", "form": f}
        if len(text) > 65536:
            return {"ok": True, "action": "reply",
                    "text": f"脚本太长（{len(text)} 字符，上限 65536），已取消上传。", "form": f}
        f["user_script_present"] = True
        f["user_script_name"] = "粘贴的脚本"
        return {"ok": True, "action": "reply", "text": form_text(f),
                "keyboard": form_keyboard(), "form": f, "pending": None}
    if kind == "boot_sshkey" or kind == "sshkey":
        if result and not truthy(result.get("ok")):
            return {"ok": True, "action": "prompt", "pending": {"kind": "boot_sshkey"},
                    "text": f"❌ {s(result.get('error'))}\n请重新粘贴公钥（单行公钥，不要发私钥），或点“❌ 取消”返回表单。",
                    "form": f, "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]}
        f["ssh_public_key"] = text.strip()
        return {"ok": True, "action": "reply", "text": form_text(f),
                "keyboard": form_keyboard(), "form": f, "pending": None}
    field = kind[5:] if kind.startswith("boot_") else kind
    if result and not truthy(result.get("ok")):
        return {"ok": True, "action": "reply",
                "text": f"❌ {s(result.get('error'))}\n请重新点“自定义”再输入。", "form": f}
    if field:
        f[field] = text.strip()
    return {"ok": True, "action": "reply", "text": form_text(f),
            "keyboard": form_keyboard(), "form": f, "pending": None}

def boot_form_document(inp):
    pending = d(inp.get("pending"))
    document = inp.get("document")
    if pending.get("kind") != "boot_script" or not truthy(document):
        return {"ok": True, "action": "ignore"}
    form = inp.get("form")
    if not truthy(form):
        return {"ok": True, "action": "reply", "text": EXPIRED_FORM, "form": None, "pending": None}
    doc = d(document)
    size = num(doc.get("size"), 0)
    if size > 65536:
        return {"ok": True, "action": "reply", "text": "文件太大（上限 64KB），已取消上传。",
                "form": d(form), "pending": None}
    if stage(inp) is not None:
        return {"ok": True, "action": "reply",
                "text": f"❌ 读取文件失败：{err_text(inp)}", "form": d(form), "pending": None}
    f = dict(d(form))
    f["user_script_present"] = True
    f["user_script_name"] = s(or_val(doc.get("filename"), doc.get("name"), default="上传的脚本"))
    return {"ok": True, "action": "reply", "text": form_text(f),
            "keyboard": form_keyboard(), "form": f, "pending": None}

def preset_callback(inp):
    data = s(inp.get("data"))
    key = data.rsplit(":", 1)[-1] if data else ""
    preset = inp.get("preset")
    presets = inp.get("presets")
    if not truthy(preset) and isinstance(presets, dict):
        preset = presets.get(key)
    if not truthy(preset):
        return {"ok": True, "action": "reply", "text": f"未知的开机预设：{key}"}
    form = dict(d(preset))
    return {"ok": True, "action": "confirm", "text": summary_text(form, inp),
            "keyboard": confirm_keyboard(), "form": form, "pending": True,
            "quota": quota_of(inp)}

# --- grabber / DD / notify / resume ---
def _stripped_preset(preset):
    p = dict(d(preset))
    for k in ("root_password", "user_script", "password"):
        p.pop(k, None)
    return p

def boot_run_grabber(inp):
    preset = d(or_val(inp.get("preset"), inp.get("form"), default={}))
    count = parse_int(or_val(inp.get("count"), preset.get("count"), default=1), 1) or 1
    successes = [d(x) for x in lst(inp.get("successes"))]
    logs = []
    calls = ["watcher"]
    filtering = truthy(inp.get("filtering"))
    applies = truthy(inp.get("applies")) if "applies" in inp else True
    if filtering and not applies:
        logs.append(f"目标 CPU 筛选只对 E2 形状生效，当前形状 {s(or_val(preset.get('shape'), default='?'))} 不做 CPU 核对，抢到即留。")
        filtering = False
    boot_keys = d(inp.get("boot_keys"))
    if filtering and not truthy(boot_keys.get("guard")) and not truthy(inp.get("guard_present")):
        logs.append("未配置 guard 密钥，CPU 筛选未生效，抢到即留。")
        filtering = False
    if stage(inp) == "build":
        logs.append(f"抢机规格构建失败：{err_text(inp)}")
    st = stage(inp)
    if st == "cancelled":
        logs.append("抢机已取消。")
        return {"ok": True, "status": "cancelled", "successes": successes,
                "logs": logs, "calls": calls, "filtering": filtering}
    if st == "quota":
        reason = err_text(inp, "配额不足")
        logs.append(f"配额不足，停止抢机：{reason}")
        return {"ok": True, "status": "failed", "reason": reason,
                "successes": successes, "logs": logs, "calls": calls + ["notify_failure"],
                "filtering": filtering}
    if st in ("value", "cli", "send"):
        reason = err_text(inp, "抢机失败")
        logs.append(f"抢机失败：{reason}")
        return {"ok": True, "status": "failed", "reason": reason,
                "successes": successes, "logs": logs, "calls": calls + ["notify_failure"],
                "filtering": filtering}
    base = s(or_val(preset.get("display_name"), preset.get("display"), preset.get("name"), default="instance"))
    results = lst(inp.get("results"))
    i = len(successes)
    while len(successes) < count:
        r = d(results[i]) if i < len(results) else {}
        name = base if count <= 1 else f"{base}-{len(successes) + 1}"
        successes.append({"id": or_val(r.get("id"), default=f"inst-{len(successes) + 1}"),
                          "name": or_val(r.get("name"), default=name),
                          "ip": r.get("ip")})
        i += 1
    attempts = parse_int(inp.get("attempts"), count) or count
    releases = parse_int(inp.get("releases"), 0) or 0
    elapsed = num(inp.get("elapsed"), 0)
    logs.append(f"抢机完成：共尝试 {attempts} 次，释放 {releases} 台 CPU 不符，总耗时 {elapsed:.0f} 秒。")
    calls += ["save_preset", "notify_success"]
    return {"ok": True, "status": "done", "successes": successes,
            "attempts": attempts, "releases": releases, "elapsed": elapsed,
            "logs": logs, "calls": calls, "filtering": filtering,
            "saved_preset": _stripped_preset(preset)}

DD_TITLES = {
    "done": "✅ 初始化完成", "ipv6": "✅ IPv6 已开启",
    "ipv6_failed": "❌ IPv6 开启失败", "timeout": "❌ DD 初始化失败",
    "init_failed": "❌ DD 初始化失败", "trigger": "❌ DD 初始化失败",
    "host": "❌ DD 初始化失败",
}

def boot_start_dd(inp):
    preset = d(or_val(inp.get("preset"), inp.get("form"), default={}))
    logs = []
    if not truthy(preset.get("dd")) and "dd" in preset:
        return {"ok": True, "started": False, "logs": ["未开启 DD，未起 DD 初始化。"], "calls": []}
    if inp.get("enabled") is False:
        return {"ok": True, "started": False,
                "logs": ["DD 已暂停维护，未起 DD 初始化。"], "calls": []}
    instances = [d(x) for x in lst(inp.get("instances"))]
    if not instances and truthy(inp.get("instance")):
        instances = [d(inp.get("instance"))]
    started = []
    for inst in instances:
        name = s(or_val(inst.get("name"), preset.get("display_name"), default="?"))
        ip = or_val(inst.get("ip"), inp.get("ip"))
        pw = truthy(inst.get("password_present")) or truthy(inp.get("password_present")) or truthy(preset.get("password_present"))
        if not truthy(ip) or not pw:
            logs.append(f"DD 已开但缺 root 密码或公网 IP，未起 DD 初始化：{name}")
            continue
        logs.append(f"已起 DD 初始化任务：实例 {name}（{s(ip)}）")
        started.append({"name": name, "ip": ip})
    outcomes = d(inp.get("outcomes"))
    event = s(or_val(inp.get("event"), outcomes.get("event")))
    title = DD_TITLES.get(event)
    calls = ["start_dd"] if started else []
    if title and started:
        calls.append("notify")
    return {"ok": True, "started": bool(started), "instances": started,
            "logs": logs, "calls": calls, "title": title}

def boot_notify_success(inp):
    preset = d(or_val(inp.get("preset"), inp.get("form"), default={}))
    successes = [d(x) for x in lst(inp.get("successes"))]
    logs = []
    calls = []
    ip = or_val(inp.get("ip"), successes[0].get("ip") if successes else None)
    if not truthy(ip):
        calls.append("followup")
        return {"ok": True, "logs": logs, "calls": calls, "ip": None}
    if stage(inp) == "send" and truthy(inp.get("save_error")):
        logs.append(f"root 密码保存失败：{err_text(inp)}")
    outcome = d(inp.get("outcome"))
    errors = [s(e) for e in lst(outcome.get("errors")) if truthy(e)]
    calls.append("boot_notify")
    if errors:
        logs.append("开机成功通知部分失败：" + "; ".join(errors))
    shape = s(preset.get("shape"))
    paid = truthy(inp.get("paid")) or (shape and "E2.1.Micro" not in shape and "A1.Flex" not in shape)
    if paid:
        calls.append("paid_alert")
        perrors = [s(e) for e in lst(d(inp.get("paid_outcome")).get("errors")) if truthy(e)]
        if perrors:
            logs.append("付费实例提醒部分失败：" + "; ".join(perrors))
    if truthy(preset.get("dd")):
        if inp.get("enabled") is False:
            logs.append("DD 已暂停维护，未起 DD 初始化。")
            calls.append("schedule")
        elif not truthy(inp.get("password_present")) and not truthy(preset.get("password_present")):
            logs.append("DD 已开但缺 root 密码或公网 IP，未起 DD 初始化。")
        else:
            calls.append("start_dd")
            event = s(d(inp.get("outcomes")).get("event"))
            if event in DD_TITLES:
                calls.append("notify")
                logs.append(DD_TITLES[event])
    else:
        calls.append("schedule")
    if stage(inp) == "value":
        logs.append(f"开机成功通知失败：{err_text(inp)}")
    return {"ok": True, "logs": logs, "calls": calls, "ip": ip, "paid": bool(paid)}

def boot_resume_notify(inp):
    spec = d(inp.get("spec"))
    notify = d(or_val(inp.get("notify"), spec.get("notify"), default={}))
    if stage(inp) == "value":
        return {"ok": True, "notify": notify, "password_present": False,
                "logs": [f"恢复通知凭据失败：{err_text(inp)}"], "calls": []}
    return {"ok": True, "notify": notify,
            "password_present": truthy(inp.get("password_present")) or truthy(notify.get("password_present")),
            "logs": [], "calls": ["resolve_credentials"]}

def _record_count(inp, spec, successes):
    params = d(or_val(inp.get("params"), spec.get("params"), default={}))
    count = parse_int(or_val(params.get("count"), spec.get("count"), inp.get("count"), default=1), 1) or 1
    return count

def boot_relaunch(inp):
    record = d(inp.get("record"))
    spec = d(inp.get("spec"))
    successes = lst(inp.get("successes"))
    if inp.get("verified") is False:
        return {"ok": True, "status": "failed", "logs": ["重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。"], "calls": ["attach"]}
    if stage(inp) == "value":
        return {"ok": True, "status": "failed", "logs": [f"重启后恢复抢机失败：{err_text(inp)}"], "calls": ["attach"]}
    if stage(inp) == "cli":
        return {"ok": True, "status": "failed", "logs": [f"重启后恢复抢机失败：建 OCI 客户端失败：{err_text(inp)}"], "calls": ["attach"]}
    remaining = max(0, _record_count(inp, spec, successes) - len(successes))
    return {"ok": True, "status": "running", "remaining": remaining,
            "logs": ["🔄 重启后恢复抢机"], "calls": ["attach", "thread"]}

def boot_finish_resumed(inp):
    successes = [d(x) for x in lst(inp.get("successes"))]
    logs = ["抢机完成（服务重启后恢复，抢机已完成）"]
    calls = ["set_result", "background_notify"]
    if stage(inp) == "cli":
        logs.append(f"恢复完成通知失败：{err_text(inp)}")
    return {"ok": True, "status": "done", "result": successes[0] if successes else None,
            "logs": logs, "calls": calls}

def _map_get(m, key, default=None):
    if isinstance(m, dict):
        return m.get(key, default)
    return m if m is not None else default

def boot_resume_grabs(inp):
    if inp.get("lock") is False:
        return {"ok": True, "actions": [], "logs": [], "calls": []}
    logs = []
    if stage(inp) == "value" and truthy(inp.get("migrate_error")):
        logs.append(f"抢机计划迁移失败：{err_text(inp)}")
    actions = []
    for record in lst(inp.get("records")):
        record = d(record)
        if record.get("kind") != "grab":
            continue
        if record.get("status") not in ("pending", "running"):
            continue
        spec = d(record.get("spec"))
        if not spec:
            continue
        rid = record.get("id")
        verified = _map_get(inp.get("verified"), rid, True)
        successes = _map_get(inp.get("successes"), rid, [])
        if not isinstance(successes, list):
            successes = []
        if verified is False:
            logs.append("重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。")
            actions.append({"id": rid, "action": "failed"})
            continue
        count = _record_count(inp, spec, successes)
        actions.append({"id": rid,
                        "action": "finish" if len(successes) >= count else "relaunch"})
    return {"ok": True, "actions": actions, "logs": logs,
            "calls": ["recover"] if actions else []}

def boot_cpu(inp):
    preset = inp.get("preset")
    if not truthy(preset) and not truthy(inp.get("pending")):
        return {"ok": True, "action": "reply", "text": "没有待确认的开机配置。"}
    p = dict(d(or_val(preset, inp.get("form"), default={})))
    data = s(inp.get("data"))
    action = s(or_val(inp.get("action"), data.rsplit(":", 1)[-1]))
    target = lst(p.get("target_cpu"))
    if action and action not in ("cpu", "toggle"):
        if action in target:
            target = [t for t in target if t != action]
        else:
            target = target + [action]
        p["target_cpu"] = target
    edited = stage(inp) != "edit"
    return {"ok": True, "action": "edit" if edited else "reply",
            "text": summary_text(p, inp), "keyboard": confirm_keyboard(),
            "preset": p, "target_cpu": target}

def boot_go(inp):
    preset = inp.get("preset")
    if not truthy(preset) and not truthy(inp.get("pending")):
        return {"ok": True, "action": "reply", "text": "没有待确认的开机配置。"}
    p = dict(d(or_val(preset, inp.get("form"), default={})))
    if truthy(inp.get("mismatch")):
        return {"ok": True, "action": "reply",
                "text": f"❌ {err_text(inp, '该配置与当前账号/区域不匹配')}"}
    count = parse_int(or_val(p.get("count"), inp.get("count"), default=1), 1) or 1
    base = s(or_val(p.get("display_name"), p.get("display"), p.get("name"), default="instance"))
    names = uniquify_names({"base": base, "count": count,
                            "existing": inp.get("existing")})["names"]
    label = "、".join(names)
    text = f"🚀 已开始抢机：{label}"
    pw = truthy(inp.get("password_present")) or truthy(p.get("password_present"))
    if pw:
        text += "\nroot 密码只显示一次，请立即记下并尽快轮换。"
    return {"ok": True, "action": "reply", "text": text, "names": names,
            "task_id": inp.get("task_id"), "pending": None,
            "password_present": pw, "calls": ["thread"]}

OPS = {
    "handle_boot": handle_boot, "edit_boot": edit_boot,
    "uniquify_names": uniquify_names, "boot_form_confirm": boot_form_confirm,
    "boot_form_save": boot_form_save, "resip_picker": resip_picker,
    "resip_pick": resip_pick, "boot_form_callback": boot_form_callback,
    "preset_load": preset_load, "preset_edit": preset_edit,
    "preset_delete": preset_delete,
    "preset_delete_confirm": preset_delete_confirm,
    "boot_form_input": boot_form_input,
    "boot_form_document": boot_form_document,
    "preset_callback": preset_callback, "boot_run_grabber": boot_run_grabber,
    "boot_start_dd": boot_start_dd, "boot_notify_success": boot_notify_success,
    "boot_resume_notify": boot_resume_notify, "boot_relaunch": boot_relaunch,
    "boot_finish_resumed": boot_finish_resumed,
    "boot_resume_grabs": boot_resume_grabs, "boot_cpu": boot_cpu,
    "boot_go": boot_go,
}
