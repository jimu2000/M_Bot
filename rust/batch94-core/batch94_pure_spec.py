"""Batch94 pure spec: tgbot/handlers_extra last1 confirm second half
(VERSION 3.52, zh). Synthetic inputs; credentials only as presence
flags (password_present / pem_present), never echoed. Side effects
as markers (calls/text/keyboard)."""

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
def has_error(inp):
    return bool(stage(inp)) or truthy(inp.get("error"))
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
def denied_text(inp, extra=""):
    v = inp.get("denied")
    if isinstance(v, str) and v: return v
    if truthy(v):
        base = "❌ 当前账号没有权限执行该操作。"
        return base + (f"（{extra}）" if extra else "")
    return ""
def cap_text(inp):
    v = inp.get("cap_denied")
    if isinstance(v, str) and v: return v
    return "❌ 当前账号不是管理员，不能执行该操作。" if truthy(v) else ""
EXPIRED = "❌ 选择已过期，请重新打开菜单。"
CANCELLED_SWITCH = "❌ 账号已切换，已取消操作。"
TARGET_BAD = "❌ 确认目标已失效，请重新操作。"
def pick(inp, key):
    idx = parse_int(inp.get("idx"), -1)
    items = lst(inp.get(key))
    if idx is None or idx < 0 or idx >= len(items): return idx, None
    return idx, d(items[idx])
def mismatch(item, inp, pkey="profile", rkey="region",
             cp="current_profile", cr="current_region"):
    item = d(item)
    p, cur_p = item.get(pkey), inp.get(cp)
    r, cur_r = item.get(rkey), inp.get(cr)
    return bool((truthy(p) and truthy(cur_p) and s(p) != s(cur_p)) or
                (truthy(r) and truthy(cur_r) and s(r) != s(cur_r)))
def target_bad(confirmed, expected):
    return not truthy(confirmed) or s(confirmed) != s(expected)

# --- upgrade / ip deletes ---
def confirm_upgrade_run(inp):
    calls = ["reply:开始升级", "upgrade"]
    if has_error(inp):
        return reply("⏳ 正在升级，请稍候…\n" + fmt_error(inp), calls=calls)
    return reply("⏳ 正在升级，请稍候…\n✅ 升级完成，正在重启。", calls=calls)
def confirm_delipv6(inp):
    idx, entry = pick(inp, "entries")
    if entry is None:
        return reply(EXPIRED, back_kb("o:ipv6"), calls=[])
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:ipv6"),
                     calls=[f"delete_ipv6:{s(entry.get('id'))}"])
    return reply(f"✅ 已删除 IPv6 地址「{name_of(entry)}」（{s(entry.get('ip'))}）。",
                 back_kb("o:ipv6"), calls=[f"delete_ipv6:{s(entry.get('id'))}"])
def confirm_delpubip(inp):
    idx, entry = pick(inp, "entries")
    if entry is None:
        return reply(EXPIRED, back_kb("o:pubip"), calls=[])
    if target_bad(inp.get("confirmed"), or_val(entry.get("id"), entry.get("ip"), default="")):
        return reply(TARGET_BAD, back_kb("o:pubip"), calls=[])
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:pubip"),
                     calls=[f"delete_public_ip:{s(entry.get('id'))}"])
    return reply(f"✅ 已删除保留公网 IP {s(entry.get('ip'))}。",
                 back_kb("o:pubip"),
                 calls=[f"delete_public_ip:{s(entry.get('id'))}"])

# --- user desc/email ---
def _user_field(inp, field, value_key, label):
    user = d(inp.get("user")); value = inp.get(value_key)
    if not user or value is None:
        return reply(EXPIRED, back_kb("o:users"), calls=["pop:pending"])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(user)), back_kb("o:users"),
                     calls=["pop:pending"])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=["pop:pending"])
    calls = [f"update_user_{field}:{s(user.get('id'))}", "caller", "pop:pending"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    if field == "description":
        text = f"✅ 已更新用户「{name_of(user)}」的描述。"
    else:
        text = f"✅ 已将用户「{name_of(user)}」的邮箱改为 {s(value)}。"
    return reply(text, back_kb("o:users"), calls=calls)
def confirm_userdesc(inp): return _user_field(inp, "description", "new_desc", "描述")
def confirm_useremail(inp): return _user_field(inp, "email", "new_email", "邮箱")

# --- api key / user / group deletes ---
def confirm_delapikey(inp):
    owner = d(inp.get("owner"))
    if mismatch(owner, inp):
        return reply(CANCELLED_SWITCH, back_kb("o:users"), calls=[])
    idx, key = pick(inp, "keys")
    if key is None or not truthy(owner.get("id")):
        return reply("❌ API 密钥不存在，请重新打开菜单。", back_kb("o:users"), calls=[])
    fp = s(or_val(key.get("fingerprint"), default=""))
    if target_bad(inp.get("confirmed"), fp):
        return reply(TARGET_BAD, back_kb("o:users"), calls=[])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(owner)), back_kb("o:users"), calls=[])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    if truthy(inp.get("current_key")):
        return reply("❌ 不能删除当前正在使用的 API 密钥。", back_kb("o:users"), calls=[])
    calls = [f"delete_api_key:{s(owner.get('id'))}:{fp}", "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    return reply(f"✅ 已删除用户「{name_of(owner)}」的 API 密钥 {fp}。",
                 back_kb("o:users"), calls=calls)
def confirm_deluser(inp):
    user = d(inp.get("user"))
    if not user:
        return reply("❌ 该用户已不存在。", back_kb("o:users"), calls=[])
    if target_bad(inp.get("confirmed"), or_val(user.get("id"), default="")):
        return reply(TARGET_BAD, back_kb("o:users"), calls=[])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(user)), back_kb("o:users"), calls=[])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    pre = inp.get("precheck")
    if pre is not None and truthy(pre):
        text = s(d(pre).get("text")) if isinstance(pre, dict) else s(pre)
        return reply(text or "❌ 删除预检未通过。", back_kb("o:users"),
                     calls=["fresh_precheck"])
    locked = d(inp.get("locked"))
    calls = ["lock", "precheck", f"delete_user:{s(user.get('id'))}", "caller", "tenancy"]
    if truthy(locked.get("error")):
        return reply(f"❌ {s(locked.get('error'))}", back_kb("o:users"), calls=calls)
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    return reply(f"✅ 已删除用户「{name_of(user)}」。", back_kb("o:users"), calls=calls)
def confirm_rmgroup(inp):
    target = d(inp.get("target"))
    if mismatch(target, inp):
        return reply(CANCELLED_SWITCH, back_kb("o:users"), calls=["pop:pending"])
    idx, group = pick(inp, "groups")
    if group is None or not truthy(group.get("id")):
        return reply(EXPIRED, back_kb("o:users"), calls=[])
    if target_bad(inp.get("confirmed"), or_val(target.get("id"), default="")):
        return reply(TARGET_BAD, back_kb("o:users"), calls=[])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(target)), back_kb("o:users"), calls=[])
    gname = s(or_val(group.get("name"), default=""))
    dt = denied_text(inp, gname)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    if gname == "Administrators" and truthy(inp.get("current_user")):
        return reply("❌ 不能将当前 API 用户移出 Administrators 组。",
                     back_kb("o:users"), calls=[])
    calls = ["lock", f"remove_from_group:{s(target.get('id'))}:{s(group.get('id'))}",
             "tenancy", "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    return reply(f"✅ 已将用户「{name_of(target)}」移出组「{gname or '?'}」。",
                 back_kb("o:users"), calls=calls)
def _del_group_policy(inp, key, label, verb):
    stored = {"profile": inp.get("stored_profile"), "region": inp.get("stored_region")}
    if mismatch(stored, inp):
        return reply(CANCELLED_SWITCH, back_kb("o:users"), calls=[])
    idx, item = pick(inp, key)
    if item is None:
        return reply(f"❌ 该{label}已不存在。", back_kb("o:users"), calls=[])
    if target_bad(inp.get("confirmed"), or_val(item.get("id"), default="")):
        return reply(TARGET_BAD, back_kb("o:users"), calls=[])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    if key == "groups" and s(item.get("name")) == "Administrators":
        return reply("❌ Administrators 组不能删除。", back_kb("o:users"), calls=[])
    ct = cap_text(inp)
    if ct:
        return reply(ct, back_kb("o:users"), calls=[])
    calls = ["lock", f"delete_{verb}:{s(item.get('id'))}", "tenancy", "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    return reply(f"✅ 已删除{label}「{name_of(item)}」。", back_kb("o:users"), calls=calls)
def confirm_delgroup(inp): return _del_group_policy(inp, "groups", "组", "group")
def confirm_delpolicy(inp): return _del_group_policy(inp, "policies", "策略", "policy")

# --- add users ---
def _add_user_gate(inp):
    target = d(inp.get("target"))
    if not target or mismatch(target, inp):
        return reply(CANCELLED_SWITCH, back_kb("o:users"),
                     calls=["pop:target", "pop:draft"])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=["pop:target"])
    return None
def confirm_addiamuser(inp):
    gate = _add_user_gate(inp)
    if gate: return gate
    draft = d(inp.get("draft"))
    name, email = s(draft.get("name")), s(draft.get("email"))
    if not name or not email:
        return reply(EXPIRED, back_kb("o:users"), calls=["pop:target", "pop:draft"])
    calls = ["pop:target", "pop:draft",
             f"create_user:{s(or_val(inp.get('tenancy'), default=''))}:{name}:{email}",
             "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    return reply(f"✅ 已创建用户「{name}」（{email}）。\n"
                 "未加入 Administrators 组，也未授予额外权限；"
                 "请通知用户查收邮箱完成首次登录设置。",
                 back_kb("o:users"), calls=calls)
def confirm_addlowpriv(inp):
    gate = _add_user_gate(inp)
    if gate: return gate
    ct = cap_text(inp)
    if ct:
        return reply(ct, back_kb("o:users"), calls=["pop:target"])
    draft = d(inp.get("draft"))
    name, email = s(draft.get("name")), s(draft.get("email"))
    if not name or not email:
        return reply(EXPIRED, back_kb("o:users"), calls=["pop:target", "pop:draft"])
    calls = ["pop:target", "pop:draft",
             f"create_lowpriv_user:{name}:{email}:billing=True:manage=False", "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    result = d(inp.get("result"))
    groups = [name_of(g) if isinstance(g, dict) else s(g)
              for g in lst(result.get("groups"))]
    lines = [f"✅ 已创建低权用户「{name}」（{email}）。",
             "权限：只读账单，不能管理实例；请通知用户查收邮箱完成首次登录设置。"]
    if groups:
        lines.append("已加入组：" + "、".join(groups))
    if truthy(result.get("role_warning")):
        lines.append("⚠️ 该用户角色权限与预期不完全一致，请在控制台复核。")
    return reply("\n".join(lines), back_kb("o:users"), calls=calls)

# --- reset password / create api key / bot user / admin ---
def confirm_resetpwd(inp):
    user = d(inp.get("user"))
    if not user:
        return reply("❌ 用户列表已过期，请重新打开菜单。", back_kb("o:users"), calls=[])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(user)), back_kb("o:users"), calls=[])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    calls = [f"reset_password:{s(user.get('id'))}", "caller"]
    if has_error(inp):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    if truthy(inp.get("password_present")):
        text = (f"🔐 已重置用户「{name_of(user)}」的密码。"
                "一次性密码已通过安全通道发送，请立即保存，勿转发。")
    else:
        text = (f"✅ 已为用户「{name_of(user)}」发送密码重置邮件，"
                "请通知用户通过邮件链接设置新密码。")
    return reply(text, back_kb("o:users"), calls=calls)
def _config_block(user_id, fp, tenancy, region):
    return ("```ini\n[DEFAULT]\n"
            f"user={user_id}\nfingerprint={fp}\nkey_file=oci_api_key.pem\n"
            f"tenancy={tenancy}\nregion={region}\n```")
def confirm_createapikey(inp):
    user = d(inp.get("user"))
    if not user:
        return reply("❌ 该用户已不存在。", back_kb("o:users"), calls=[])
    if truthy(inp.get("protected")):
        return reply(protected_text(name_of(user)), back_kb("o:users"), calls=[])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=[])
    key = d(inp.get("key_data"))
    fp = s(or_val(key.get("fingerprint"), default=""))
    calls = [f"create_api_key:{s(user.get('id'))}", "caller"]
    logs = []
    if has_error(inp):
        if fp:
            calls.append(f"rollback_delete_api_key:{s(user.get('id'))}:{fp}")
            if truthy(inp.get("rollback_error")):
                logs.append("rollback_delete_api_key_failed")
        label = "交付" if stage(inp) == "deliver" else "创建"
        return reply(f"❌ {label} API 密钥失败：" + (err_text(inp) or "操作失败，请稍后再试。"),
                     back_kb("o:users"), calls=calls, logs=logs)
    calls += ["send_document:oci_api_key.pem", "caption:API 私钥，请妥善保存"]
    state = s(or_val(key.get("state"), default="CREATING"))
    text = (f"✅ 已为用户「{name_of(user)}」创建 API 密钥。\n"
            f"指纹：{fp}\n状态：{state}\n配置：\n" +
            _config_block(s(user.get("id")), fp,
                          s(or_val(inp.get("tenancy"), default="")),
                          s(or_val(inp.get("region"), default=""))))
    return reply(text, back_kb("o:users"), calls=calls, logs=logs,
                 parse_mode="Markdown")
BOT_PERMISSIONS = ["读取实例与网络", "读取账单与用量", "管理实例启停",
                   "管理启动盘备份", "读取 IAM 用户与组"]
def confirm_createbotuser(inp):
    target = d(inp.get("target"))
    if not target or mismatch(target, inp):
        return reply(CANCELLED_SWITCH, back_kb("o:users"), calls=["pop:target"])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=["pop:target"])
    ct = cap_text(inp)
    if ct:
        return reply(ct, back_kb("o:users"), calls=["pop:target"])
    result = d(inp.get("result")); key = d(inp.get("key_data"))
    fp = s(or_val(key.get("fingerprint"), default=""))
    profile = s(or_val(inp.get("profile"), target.get("profile"), default="DEFAULT"))
    region = s(or_val(inp.get("region"), target.get("region"), default=""))
    calls = ["pop:target", "create_group:api_user", "create_user:api_user",
             "create_policy:api_user", "caller", "create_api_key:api_user"]
    logs = []
    if has_error(inp):
        if stage(inp) == "deliver":
            if fp:
                calls.append(f"rollback_delete_api_key:api_user:{fp}")
            calls.append("rollback_delete_user:api_user")
            if truthy(inp.get("rollback_error")):
                logs.append("rollback_failed")
            return reply("❌ 交付 Bot 用户凭据失败，已回滚：" +
                         (err_text(inp) or "操作失败，请稍后再试。"),
                         back_kb("o:users"), calls=calls, logs=logs)
        return reply("❌ 创建 Bot 用户失败，部分资源可能已创建，请在控制台检查：" +
                     (err_text(inp) or "操作失败，请稍后再试。"),
                     back_kb("o:users"), calls=calls, logs=logs)
    calls += ["send_document:oci_api_key.pem", "caption:Bot API 私钥，请妥善保存"]
    state = s(or_val(key.get("state"), default="CREATING"))
    group = s(or_val(result.get("group"), default="api_user"))
    policy = s(or_val(result.get("policy"), default="api_user"))
    lines = [f"✅ 已创建 Bot 用户（profile：{profile}）。",
             f"组：{group}\n策略：{policy}\n指纹：{fp}\n状态：{state}",
             "权限：\n" + "\n".join(f"- {p}" for p in BOT_PERMISSIONS),
             "配置：\n" + _config_block(
                 s(or_val(result.get("user_id"), default="api_user")), fp,
                 s(or_val(inp.get("tenancy"), default="")), region)]
    if truthy(result.get("role_warning")):
        lines.append("⚠️ Bot 用户角色权限与预期不完全一致，请在控制台复核。")
    return reply("\n".join(lines), back_kb("o:users"), calls=calls, logs=logs,
                 parse_mode="Markdown")
def confirm_addadmin(inp):
    admin = d(inp.get("admin"))
    name, email = s(admin.get("name")), s(admin.get("email"))
    if not name or not email:
        return reply(EXPIRED, back_kb("o:users"), calls=["pop:admin"])
    dt = denied_text(inp)
    if dt:
        return reply(dt, back_kb("o:users"), calls=["pop:admin"])
    ct = cap_text(inp)
    if ct:
        return reply(ct, back_kb("o:users"), calls=["pop:admin"])
    calls = ["pop:admin",
             f"create_user:{s(or_val(inp.get('tenancy'), default=''))}:{name}:{email}",
             "caller"]
    st = stage(inp)
    if st == "create" or (has_error(inp) and st not in ("group", "add_group")):
        return reply(fmt_error(inp), back_kb("o:users"), calls=calls)
    user = d(inp.get("user"))
    uid = s(or_val(user.get("id"), inp.get("user_id"), default=""))
    calls.append(f"find_group:Administrators")
    if st == "group":
        return reply(f"⚠️ 已创建用户「{name}」，但查询 Administrators 组失败："
                     + (err_text(inp) or "操作失败，请稍后再试。"),
                     back_kb("o:users"), calls=calls, user_id=uid)
    gid = inp.get("group_id")
    if not truthy(gid):
        return reply(f"⚠️ 已创建用户「{name}」，但找不到 Administrators 组，"
                     "请在控制台手动加入。", back_kb("o:users"),
                     calls=calls, user_id=uid)
    calls.append(f"add_user_to_group:{uid}:{s(gid)}")
    if st == "add_group":
        return reply(f"⚠️ 已创建用户「{name}」，但加入 Administrators 组失败："
                     + (err_text(inp) or "操作失败，请稍后再试。"),
                     back_kb("o:users"), calls=calls, user_id=uid)
    return reply(f"✅ 已创建管理员「{name}」（{email}）并加入 Administrators 组。"
                 "密码未设置，请通知用户查收邮箱完成首次登录设置。",
                 back_kb("o:users"), calls=calls, user_id=uid)
def unknown_confirm(inp):
    return {"ok": False, "action": "unknown", "handled": False,
            "text": "", "keyboard": [], "calls": []}

OPS = {
    "confirm_upgrade_run": confirm_upgrade_run,
    "confirm_delipv6": confirm_delipv6,
    "confirm_delpubip": confirm_delpubip,
    "confirm_userdesc": confirm_userdesc,
    "confirm_useremail": confirm_useremail,
    "confirm_delapikey": confirm_delapikey,
    "confirm_deluser": confirm_deluser,
    "confirm_rmgroup": confirm_rmgroup,
    "confirm_delgroup": confirm_delgroup,
    "confirm_delpolicy": confirm_delpolicy,
    "confirm_addiamuser": confirm_addiamuser,
    "confirm_addlowpriv": confirm_addlowpriv,
    "confirm_resetpwd": confirm_resetpwd,
    "confirm_createapikey": confirm_createapikey,
    "confirm_createbotuser": confirm_createbotuser,
    "confirm_addadmin": confirm_addadmin,
    "unknown_confirm": unknown_confirm,
}
