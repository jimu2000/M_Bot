"""Batch92 pure spec: tgbot/handlers_extra middle6 text input first
(VERSION 3.52, zh). Synthetic inputs; credentials only as presence
flags; fake public key only. Side effects as markers."""
import re
MAX_DESCRIPTION_LEN = 400
MAX_DISPLAY_NAME_LEN = 255
DEFAULT_CHANGEIP_RETRIES = 10
MAX_CHANGEIP_RETRIES = 200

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
def parse_float(v, default=None):
    if isinstance(v, bool): return 1.0 if v else 0.0
    if isinstance(v, (int, float)): return float(v)
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
    return default
def fmt_num(v):
    f = parse_float(v, 0.0)
    return str(int(f)) if f == int(f) else ("%g" % f)
def stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None
def err_text(inp, default=""):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=default))
def fmt_error(inp):
    return "❌ " + (err_text(inp) or "操作失败，请稍后再试。")
def btn(text, data): return {"text": text, "callback_data": data}
def back_kb(data="o:menu", text="返回"): return [[btn(text, data)]]
def cancel_kb(data="x"): return [[btn("❌ 取消", data)]]
def confirm_kb(kind, target=""):
    return [[btn("✅ 确认", f"confirm:{kind}:{target}")], [btn("❌ 取消", "x")]]
def reply(text, keyboard=None, **kw):
    r = {"ok": True, "action": "reply", "text": text,
         "keyboard": keyboard if keyboard is not None else back_kb()}
    r.update(kw); return r
def silent(**kw):
    r = {"ok": True, "action": "silent", "text": "", "keyboard": []}
    r.update(kw); return r
def text_of(inp): return s(or_val(inp.get("text"), inp.get("value"), default="")).strip()
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"), item.get("display-name"), default=default))
def valid_email(text, inp):
    if "valid" in inp: return truthy(inp.get("valid"))
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text or ""))
def denied_text(inp):
    v = inp.get("denied")
    if isinstance(v, str) and v: return v
    return "❌ 当前账号没有权限执行该操作。" if truthy(v) else ""
def protected_text(name):
    return f"❌「{name}」是受保护的高级管理员账号，不能在 M_Bot 里修改、删除或增删凭据。"

DISPATCH = {
    "reauth": "reauth_text_input", "guard_threshold": "guard_threshold_input",
    "ssl_add": "ssl_text_input", "ssl": "ssl_text_input",
    "bark_url": "bark_url_text_input", "bark_key": "bark_key_text_input",
    "gfw_key": "gfw_key_text_input", "email_sender": "email_sender_input",
    "fw_port": "fw_port_input", "fw_source": "fw_source_input",
    "tf_cidr": "tf_cidr_input", "em_domain": "em_domain_input",
    "cf_token": "cf_text_input", "cf_key": "cf_text_input",
    "cf_email": "cf_text_input", "dns_name": "dns_text_input",
    "dns_content": "dns_text_input", "rename": "rename_input",
    "dd_password": "dd_password_input",
}

def text_input_dispatch(inp):
    pending = inp.get("pending")
    if not truthy(pending): return silent(pending=pending)
    if truthy(inp.get("bd_zone")): return silent(pending=pending)
    text = text_of(inp)
    kind = s(d(pending).get("kind"))
    calls = ["delete_prompts"] if truthy(inp.get("chat")) else []
    if kind.startswith("boot_"):
        return {"ok": True, "action": "boot_form", "text": text, "keyboard": [],
                "pending": None, "kind": kind, "calls": calls}
    op = DISPATCH.get(kind, "unknown_text_input")
    return {"ok": True, "action": "dispatch", "op": op, "text": text,
            "keyboard": [], "pending": None, "kind": kind, "calls": calls}

def reauth_text_input(inp):
    return {"ok": True, "action": "reauth", "text": "", "keyboard": [],
            "pending": None, "password_present": truthy(inp.get("password_present")),
            "calls": ["delete_secret_message"]}

def guard_threshold_input(inp):
    cfg = dict(d(inp.get("cfg")))
    threshold = parse_float(or_val(inp.get("threshold"), text_of(inp), default=None), None)
    if threshold is None or threshold <= 0:
        return reply("❌ 阈值必须是正数（GB），请重新输入。", cancel_kb(),
                     pending={"kind": "guard_threshold"}, cfg=cfg)
    cfg["threshold"] = int(threshold) if threshold == int(threshold) else threshold
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    return reply(f"✅ 流量看门狗阈值已设为 {fmt_num(threshold)}GB。",
                 back_kb("o:guard"), pending=None, cfg=cfg,
                 calls=["save", "handle_guard"])

def ssl_text_input(inp):
    cfg = dict(d(inp.get("cfg")))
    domain = s(or_val(inp.get("domain"), text_of(inp), default="")).strip().lower().rstrip(".")
    valid = truthy(inp.get("valid")) if "valid" in inp else bool(
        re.match(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$", domain)) and "." in domain
    if not valid:
        return reply(f"❌ 域名格式不正确：{domain}", back_kb("o:ssl"), cfg=cfg, pending=None)
    domains = [s(x) for x in lst(cfg.get("domains"))]
    if domain in domains:
        return reply(f"域名 {domain} 已在监控列表中。", back_kb("o:ssl"), cfg=cfg, pending=None)
    domains.append(domain); cfg["domains"] = domains
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    return reply(f"✅ 已添加 SSL 监控域名：{domain}", back_kb("o:ssl"),
                 cfg=cfg, pending=None, calls=["save", "handle_ssl"])

def bark_url_text_input(inp):
    cfg = dict(d(inp.get("cfg"))); text = text_of(inp)
    if not (text.startswith("http://") or text.startswith("https://")):
        return reply("❌ Bark 地址格式不正确，应以 http:// 或 https:// 开头。",
                     back_kb("o:bark"), cfg=cfg, pending=None)
    cfg["url"] = text
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    if stage(inp) == "value":
        return reply(fmt_error(inp), back_kb("o:bark"), cfg=cfg, pending=None)
    masked = text.split("://", 1)[0] + "://" + text.split("://", 1)[1].split("/", 1)[0] + "/***" \
        if "/" in text.split("://", 1)[1] else text
    return reply(f"✅ Bark 地址已保存：{masked}", back_kb("o:bark"),
                 cfg=cfg, pending=None, calls=["save"])

def bark_key_text_input(inp):
    cfg = dict(d(inp.get("cfg")))
    n = parse_int(inp.get("text_len"), None)
    if n is None: n = len(text_of(inp))
    if n != 32:
        return reply("❌ 加密钥必须是 32 位，请重新输入（不会回显）。",
                     back_kb("o:bark"), cfg=cfg, pending=None)
    cfg["key_len"] = 32; cfg["key_present"] = True
    if truthy(inp.get("chat")): cfg["chat"] = inp.get("chat")
    if stage(inp) == "value":
        return reply("❌ 保存失败：" + (err_text(inp) or "请稍后再试。"),
                     back_kb("o:bark"), cfg=cfg, pending=None)
    return reply("✅ Bark 加密钥已保存（不会回显）。", back_kb("o:bark"),
                 cfg=cfg, pending=None, calls=["save"])

def gfw_key_text_input(inp):
    cfg = dict(d(inp.get("cfg"))); text = text_of(inp)
    if len(text) < 8 or any(c.isspace() for c in text):
        return reply("❌ Key 格式不正确：至少 8 位且不能含空白，请重新输入（不会回显）。",
                     back_kb("o:autoip"), cfg=cfg, pending=None)
    cfg["key_present"] = True; cfg["configured"] = True
    return reply("✅ GFW 检测 Key 已保存，将每 30 分钟自动检查（不会回显）。",
                 back_kb("o:autoip"), cfg=cfg, pending=None, calls=["save", "autoip"])

def email_sender_input(inp):
    text = text_of(inp)
    if not valid_email(text, inp):
        return reply(f"❌ 邮箱格式不正确：{text}", back_kb("o:email"), pending=None)
    return reply(f"确认添加发件人 {text}？", confirm_kb("createsender", text),
                 pending={"kind": "createsender", "sender": text},
                 register={"kind": "createsender", "target": text})

def fw_port_input(inp):
    pending = dict(d(inp.get("pending")))
    if not truthy(pending.get("instance")):
        return reply("该操作已过期，请重新打开防火墙菜单。", back_kb(), pending=None)
    port = parse_int(or_val(inp.get("port"), text_of(inp), default=None), -1)
    if port is None or not (1 <= port <= 65535):
        return reply("❌ 端口必须是 1–65535 的整数，请重新输入。", cancel_kb(),
                     pending=pending)
    pending["port"] = port
    name = s(or_val(pending.get("name"), pending.get("instance"), default="?"))
    kb = [[btn("🌐 本机出口 IP", "fw:source:browser")],
          [btn("✏️ 自定义来源", "fw:source:custom")], [btn("❌ 取消", "x")]]
    return reply(f"实例 {name}，端口 {port}，请选择放行来源：", kb, pending=pending)

def fw_source_input(inp):
    pending = dict(d(inp.get("pending"))); kind = s(inp.get("kind"))
    if not truthy(pending.get("instance")) or not truthy(pending.get("port")):
        return reply("该操作已过期，请重新打开防火墙菜单。", back_kb(), pending=None)
    if stage(inp) == "value":
        return reply(fmt_error(inp), cancel_kb(), pending=pending)
    source = s(or_val(inp.get("source"), inp.get("client_ip"), text_of(inp), default=""))
    pending["kind"] = kind; pending["source"] = source
    name = s(or_val(pending.get("name"), pending.get("instance"), default="?"))
    return reply(f"预览：实例 {name} 放行端口 {pending.get('port')}，来源 {source or '任意'}。确认添加？",
                 confirm_kb("fwrule", s(pending.get("instance"))), pending=pending,
                 register={"kind": "fwrule", "target": s(pending.get("instance"))})

def tf_cidr_input(inp):
    if stage(inp) == "value":
        return reply(fmt_error(inp), cancel_kb(),
                     pending={"kind": "tf_cidr"})
    source = s(or_val(inp.get("source"), text_of(inp), default=""))
    pending = {"kind": "tftp", "custom": source, "source": source,
               "profile": inp.get("profile"), "region": inp.get("region")}
    kb = [[btn("30 分钟", "tf:on:custom:30")], [btn("60 分钟", "tf:on:custom:60")],
          [btn("❌ 取消", "x")]]
    return reply(f"来源 {source or '任意'}，请选择 TFTP 开启时长（分钟）：", kb,
                 pending=pending)

def em_domain_input(inp):
    text = text_of(inp)
    domain = d(inp.get("domain"))
    name = s(or_val(domain.get("name"), text, default="?"))
    if "valid" in inp and not truthy(inp.get("valid")):
        return reply(f"❌ 域名格式不正确：{text}", back_kb("o:email"), pending=None)
    if stage(inp) in ("value", "other"):
        return reply(fmt_error(inp), back_kb("o:email"), pending=None)
    dkim = d(inp.get("dkim")); created = truthy(inp.get("created"))
    records = lst(inp.get("records")) if truthy(dkim) else []
    lines = [f"✅ 域名 {name} 已添加，DKIM {'新建' if created else '已有'}"
             f"（selector：{s(or_val(dkim.get('selector'), default='?'))}）。"]
    for r in records:
        r = d(r)
        lines.append(f"• {s(r.get('type'))} {s(r.get('name'))} {s(r.get('content'))}")
    lines.append("请在菜单 50 查看邮件域名与 DNS 记录。")
    return reply("\n".join(lines), back_kb("o:email"), pending=None,
                 domain=domain, records=records)

def user_text_input(inp):
    kind = s(inp.get("kind")); text = text_of(inp); user = inp.get("user")
    if not truthy(user):
        return reply("该用户不存在，请重新打开云账户。", back_kb("o:users"), pending=None)
    name = name_of(user)
    if truthy(inp.get("protected")):
        return reply(protected_text(name), back_kb("o:users"), pending=None)
    denied = denied_text(inp)
    if kind == "desc":
        if denied: return reply(denied, back_kb("o:users"), pending=None)
        if not text: return reply("❌ 描述不能为空，请重新输入。", cancel_kb(),
                                   pending={"kind": "user_desc"})
        if len(text) > MAX_DESCRIPTION_LEN:
            return reply(f"❌ 描述过长（上限 {MAX_DESCRIPTION_LEN} 字符），请重新输入。",
                         cancel_kb(), pending={"kind": "user_desc"})
        return reply(f"确认把 {name} 的描述改为：{text}？",
                     confirm_kb("userdesc", name),
                     pending={"kind": "userdesc", "desc": text},
                     register={"kind": "userdesc", "target": name})
    if kind == "email":
        if denied: return reply(denied, back_kb("o:users"), pending=None)
        if not valid_email(text, inp):
            return reply(f"❌ 邮箱格式不正确：{text}", cancel_kb(),
                         pending={"kind": "user_email"})
        return reply(f"确认把 {name} 的邮箱改为 {text}？",
                     confirm_kb("useremail", name),
                     pending={"kind": "useremail", "email": text},
                     register={"kind": "useremail", "target": name})
    if kind == "upload":
        if not text.startswith("-----BEGIN"):
            return reply("❌ 这不是 PEM 公钥格式（应以 -----BEGIN 开头），请重新发送。",
                         cancel_kb(), pending={"kind": "user_upload"})
        if denied: return reply(denied, back_kb("o:users"), pending=None)
        if stage(inp) in ("value", "other"):
            return reply(fmt_error(inp), back_kb("o:users"), pending=None)
        key = d(inp.get("key"))
        return reply(f"✅ API Key 已添加：指纹 {s(or_val(key.get('fingerprint'), default='?'))}，"
                     f"状态 {s(or_val(key.get('state'), default='CREATING'))}。",
                     back_kb("o:users"), pending=None, key_present=True)
    if kind == "deluser":
        if text != name:
            return reply("❌ 输入的用户名与目标不一致，已取消删除。",
                         back_kb("o:users"), pending=None)
        uid = s(or_val(d(user).get("id"), name, default=name))
        return reply(f"⚠️ 确认删除用户 {name}？此操作不可恢复。",
                     confirm_kb("deluser", uid), pending=None,
                     register={"kind": "deluser", "target": uid})
    return silent(pending=None)

def cf_text_input(inp):
    kind = s(inp.get("kind")); text = text_of(inp); draft = dict(d(inp.get("draft")))
    kb = back_kb("o:cf")
    if kind == "token":
        if not text or any(c.isspace() for c in text):
            return reply("❌ Token 不能为空且不能含空白，请重新输入（不会回显）。",
                         cancel_kb(), pending={"kind": "cf_token"}, draft=draft)
        if "valid" in inp and not truthy(inp.get("valid")):
            return reply("❌ Cloudflare 校验没通过，请检查 Token 后重试。", kb,
                         pending=None, draft=draft)
        zones = lst(inp.get("zones"))
        return reply(f"✅ Cloudflare 已配置，可管理 {len(zones)} 个 Zone。",
                     back_kb("o:dns"), pending=None, draft=draft, zones=zones,
                     calls=["save", "manage_zones"])
    if kind == "key":
        if not text or any(c.isspace() for c in text):
            return reply("❌ API Key 不能为空且不能含空白，请重新输入（不会回显）。",
                         cancel_kb(), pending={"kind": "cf_key"}, draft=draft)
        draft["key_present"] = True
        return reply("请发送 Cloudflare 账号邮箱。", cancel_kb(),
                     pending={"kind": "cf_email"}, draft=draft)
    if kind == "email":
        if not valid_email(text, inp):
            return reply(f"❌ 邮箱格式不正确：{text}", kb, pending=None, draft={})
        if not truthy(draft.get("key_present")):
            return reply("会话已过期，请重新配置 Cloudflare。", kb, pending=None, draft={})
        if "valid" in inp and not truthy(inp.get("valid")):
            return reply("❌ Cloudflare 校验没通过，请检查邮箱与 Key 后重试。", kb,
                         pending=None, draft={})
        zones = lst(inp.get("zones"))
        masked = s(or_val(inp.get("masked"), default="***"))
        return reply(f"✅ Cloudflare 已配置（{masked}），可管理 {len(zones)} 个 Zone。",
                     back_kb("o:dns"), pending=None, draft={}, zones=zones,
                     calls=["save", "manage_zones"])
    return silent(pending=None, draft=draft)

def dns_text_input(inp):
    kind = s(inp.get("kind")); text = text_of(inp)
    return {"ok": True, "action": "dns_input", "kind": kind, "text": text,
            "keyboard": [], "pending": None, "calls": ["dns_" + (kind or "unknown")]}

def _add_name_email(inp, confirm_kind, note):
    kind = s(inp.get("kind")); text = text_of(inp); draft = dict(d(inp.get("draft")))
    if kind == "name":
        if not text or not re.match(r"^[A-Za-z0-9._+@-]+$", text):
            return reply("❌ 用户名只能包含字母、数字与 . _ + @ -，请重新输入。",
                         cancel_kb(), pending={"kind": confirm_kind + "_name"}, draft=draft)
        draft["name"] = text
        return reply(f"请发送 {text} 的邮箱。", cancel_kb(),
                     pending={"kind": confirm_kind + "_email"}, draft=draft)
    if not valid_email(text, inp):
        return reply(f"❌ 邮箱格式不正确：{text}", back_kb("o:users"),
                     pending=None, draft={})
    draft["email"] = text
    name = s(or_val(draft.get("name"), default="?"))
    return reply(f"确认创建用户 {name}（{text}）？{note}",
                 confirm_kb(confirm_kind, name), pending=None, draft=draft,
                 register={"kind": confirm_kind, "target": name})

def add_lowpriv_input(inp):
    return _add_name_email(inp, "addlowpriv", "该用户只读账单，不进 Administrators 组。")
def add_user_input(inp):
    return _add_name_email(inp, "addiamuser", "该用户不进 Administrators 组。")

def add_admin_input(inp):
    kind = s(inp.get("kind")); text = text_of(inp); admin = dict(d(inp.get("admin")))
    if kind == "name":
        if not text or any(c.isspace() for c in text):
            return reply("❌ 用户名不能为空且不能含空白，请重新输入。", cancel_kb(),
                         pending={"kind": "addadmin_name"}, admin=admin)
        admin["name"] = text
        return reply(f"请发送 {text} 的邮箱。", cancel_kb(),
                     pending={"kind": "addadmin_email"}, admin=admin)
    if not valid_email(text, inp):
        return reply(f"❌ 邮箱格式不正确：{text}", cancel_kb(),
                     pending={"kind": "addadmin_email"}, admin=admin)
    admin["email"] = text
    name = s(or_val(admin.get("name"), default="?"))
    return reply(f"⚠️ 确认创建高级管理员 {name}（{text}）？将加入 Administrators 组，拥有租户最高权限。",
                 confirm_kb("addadmin", name), pending=None, admin=admin,
                 register={"kind": "addadmin", "target": name})

def restore_name_input(inp):
    backup = inp.get("backup"); idx = parse_int(inp.get("idx"), 0) or 0
    if not truthy(backup):
        return reply("该备份不存在，请重新打开备份列表。", back_kb("o:backups"), pending=None)
    bname = name_of(backup)
    text = text_of(inp)
    if text.lower() in ("默认", "default"):
        name = bname + "-restored"
    elif not text or len(text) > MAX_DISPLAY_NAME_LEN:
        return reply("已取消恢复。", back_kb("o:backups"), pending=None)
    else:
        name = text
    return reply(f"确认从备份 {bname} 恢复为新实例 {name}？",
                 confirm_kb("restorebb", str(idx)),
                 pending={"kind": "restorebb", "idx": idx, "name": name},
                 register={"kind": "restorebb", "target": str(idx)})

def instance_input_guard(inp):
    inst = inp.get("inst")
    if not truthy(inst):
        return reply("该实例已不存在，请重新打开实例列表。", back_kb("o:instances"),
                     pending=None, name=None)
    return {"ok": True, "action": "instance_ok", "text": "", "keyboard": [],
            "pending": inp.get("pending"), "name": name_of(inst),
            "idx": parse_int(inp.get("idx"), 0) or 0}

def changeip_prefix_input(inp):
    text = text_of(inp); idx = parse_int(inp.get("idx"), 0) or 0
    draft = dict(d(inp.get("draft")))
    if text.lower() in ("", "-", "跳过", "skip"):
        draft["idx"] = idx; draft["prefix"] = None
        return reply("不指定网段。请输入最大重试次数（1–200，默认 10，发送 - 用默认）。",
                     cancel_kb(), pending={"kind": "changeip_retries", "idx": idx},
                     draft=draft)
    if "valid" in inp and not truthy(inp.get("valid")):
        return reply("❌ 网段前缀格式不正确，请重新输入（或发送 - 跳过）。",
                     cancel_kb(), pending={"kind": "changeip_prefix", "idx": idx},
                     draft=draft)
    draft["idx"] = idx; draft["prefix"] = text
    return reply(f"目标网段 {text}。请输入最大重试次数（1–200，默认 10，发送 - 用默认）。",
                 cancel_kb(), pending={"kind": "changeip_retries", "idx": idx},
                 draft=draft)

def changeip_retries_input(inp):
    text = text_of(inp); draft = dict(d(inp.get("draft")))
    idx = parse_int(or_val(inp.get("idx"), draft.get("idx"), default=0), 0) or 0
    if text in ("", "-"):
        retries = DEFAULT_CHANGEIP_RETRIES
    else:
        retries = parse_int(text, None)
        if retries is None or not (1 <= retries <= MAX_CHANGEIP_RETRIES):
            return reply(f"❌ 重试次数必须是 1–{MAX_CHANGEIP_RETRIES} 的整数，请重新输入。",
                         cancel_kb(), pending={"kind": "changeip_retries", "idx": idx},
                         draft=draft)
    draft["idx"] = idx; draft["max_retries"] = retries
    ip = None if stage(inp) in ("value", "other") else inp.get("current_ip")
    name = s(or_val(inp.get("name"), draft.get("name"), default="?"))
    prefix = draft.get("prefix")
    lines = [f"实例 {name}，当前 IP {s(ip) if truthy(ip) else '无公网 IP'}，"
             f"目标网段 {s(prefix) if truthy(prefix) else '任意'}，最多重试 {retries} 次。",
             "确认更换公网 IP？"]
    return reply("\n".join(lines), confirm_kb("changeip", str(idx)),
                 pending=None, draft=draft,
                 register={"kind": "changeip", "target": str(idx)})

def rename_input(inp):
    text = text_of(inp); idx = parse_int(inp.get("idx"), 0) or 0
    if not text:
        return reply("❌ 新实例名不能为空，请重新输入。", cancel_kb(),
                     pending={"kind": "rename", "idx": idx})
    if len(text) > MAX_DISPLAY_NAME_LEN:
        return reply(f"❌ 实例名过长（上限 {MAX_DISPLAY_NAME_LEN} 字符），请重新输入。",
                     cancel_kb(), pending={"kind": "rename", "idx": idx})
    return reply(f"确认把实例改名为 {text}？", confirm_kb("rename", str(idx)),
                 pending={"kind": "rename", "idx": idx, "name": text},
                 register={"kind": "rename", "target": str(idx)})

def dd_password_input(inp):
    idx = parse_int(inp.get("idx"), 0) or 0
    return {"ok": True, "action": "dd_start", "text": "", "keyboard": [],
            "pending": None, "idx": idx,
            "password_present": truthy(inp.get("password_present")),
            "calls": ["dd_start"]}

def unknown_text_input(inp):
    return silent(pending=None)

def text_input_constants(inp):
    return {"ok": True, "action": "constants", "text": "", "keyboard": [],
            "max_description_len": MAX_DESCRIPTION_LEN,
            "max_display_name_len": MAX_DISPLAY_NAME_LEN,
            "default_changeip_retries": DEFAULT_CHANGEIP_RETRIES,
            "max_changeip_retries": MAX_CHANGEIP_RETRIES,
            "dispatch_kinds": sorted(DISPATCH.keys())}

OPS = {
    "text_input_dispatch": text_input_dispatch,
    "reauth_text_input": reauth_text_input,
    "guard_threshold_input": guard_threshold_input,
    "ssl_text_input": ssl_text_input,
    "bark_url_text_input": bark_url_text_input,
    "bark_key_text_input": bark_key_text_input,
    "gfw_key_text_input": gfw_key_text_input,
    "email_sender_input": email_sender_input,
    "fw_port_input": fw_port_input,
    "fw_source_input": fw_source_input,
    "tf_cidr_input": tf_cidr_input,
    "em_domain_input": em_domain_input,
    "user_text_input": user_text_input,
    "cf_text_input": cf_text_input,
    "dns_text_input": dns_text_input,
    "add_lowpriv_input": add_lowpriv_input,
    "add_user_input": add_user_input,
    "add_admin_input": add_admin_input,
    "restore_name_input": restore_name_input,
    "instance_input_guard": instance_input_guard,
    "changeip_prefix_input": changeip_prefix_input,
    "changeip_retries_input": changeip_retries_input,
    "rename_input": rename_input,
    "dd_password_input": dd_password_input,
    "unknown_text_input": unknown_text_input,
    "text_input_constants": text_input_constants,
}

def dispatch(op, inp):
    return OPS[op](inp if isinstance(inp, dict) else {})
