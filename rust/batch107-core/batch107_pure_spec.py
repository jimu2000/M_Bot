"""handlers_menu pure-logic spec (VERSION 3.55, zh). Synthetic only.

Password plaintext never appears: only presence/length/character classes.
Time is an input. Side effects are calls/state/keyboard markers.
"""
import copy

BOT_COMMANDS = [
    ("start", "开始使用"), ("help", "查看帮助"), ("oracle", "Oracle 菜单"),
    ("instances", "实例列表"), ("lang", "切换语言"), ("bark", "Bark 通知"),
    ("rescue", "救援工具"), ("domain", "域名管理"), ("oci", "上传 OCI 配置"),
    ("command", "远程命令"), ("pubkey", "SSH 公钥"), ("uploadapi", "上传 API 配置"),
    ("oproxy", "代理设置"), ("clearlock", "清除登录锁定"),
    ("raninfo", "重置管理员密码"), ("me", "我的信息"), ("admin", "管理菜单"),
]
SKIPPED_COMMANDS = ["cancel", "confirm", "back", "menu",
                    "status", "version", "restart", "upgrade"]
PASSWORD_LENGTH = 20
PASSWORD_TTL = 86400
RESET_ACTION = "resetadminpw"
UPLOAD_MAX = 65536
PENDING_TTL = 600
DEFAULT_PASSWORD_FILE = "~/.mbot-admin-password"
DEFAULT_CONFIG_PATH = "~/oci_config"


def truthy(v):
    return v not in (None, False, 0, 0.0, "", [], {})


def s(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return int(f) if f.is_integer() else f
    return None


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def btn(text, data):
    return {"text": text, "callback_data": data}


CANCEL_ROW = [btn("取消", "x")]


def stage(inp):
    return s(inp.get("error_stage"))


def err_text(inp, default="操作失败"):
    return s(inp.get("error")) or default


def handlers_menu_constants(inp):
    return {"ok": True,
            "bot_commands": [{"command": c, "description": d}
                             for c, d in BOT_COMMANDS],
            "bot_command_count": len(BOT_COMMANDS),
            "skipped_commands": list(SKIPPED_COMMANDS),
            "skipped_count": len(SKIPPED_COMMANDS),
            "password_length": PASSWORD_LENGTH,
            "password_ttl": PASSWORD_TTL,
            "reset_action": RESET_ACTION,
            "upload_max": UPLOAD_MAX,
            "pending_ttl": PENDING_TTL}


def menu_reply(inp):
    markup = inp.get("markup")
    return {"ok": True, "calls": ["menu_tracker_reply"],
            "text": s(inp.get("text")),
            "keyboard": markup if isinstance(markup, list) else [],
            "parse_mode": inp.get("parse") if truthy(inp.get("parse")) else None}


def clear_oci_pending(inp):
    state = copy.deepcopy(dct(inp.get("state")))
    popped = [k for k in ("oci_awaiting", "oci_pending") if k in state]
    for k in popped:
        state.pop(k, None)
    return {"ok": True, "calls": ["clear_oci_pending"],
            "popped": popped, "state": state}


def oci_command(inp):
    state = copy.deepcopy(dct(inp.get("state")))
    popped = [k for k in ("ua_awaiting", "ua_pending", "pending_input")
              if k in state]
    for k in popped:
        state.pop(k, None)
    state["oci_awaiting"] = True
    path = s(inp.get("config_path")) or DEFAULT_CONFIG_PATH
    text = ("📤 请发送 OCI 配置文件（.ini/.txt/.conf），或直接粘贴配置文本。\n"
            "支持 R-Bot 多 profile 格式，每个 profile 需包含五键："
            "user、fingerprint、tenancy、region、key_file；"
            "也支持 [cloudflare] 段。\n"
            f"配置将写入 {path}；key_file 指向的私钥需先以 root 身份"
            "通过 scp 上传到服务器。\n"
            "也可以使用 /uploadapi 上传。")
    return {"ok": True, "calls": ["oci_command"], "popped": popped,
            "state": state, "text": text, "keyboard": [list(CANCEL_ROW)]}


def _profiles_of(prepared):
    p = dct(prepared)
    for key in ("profiles", "new", "new_profiles"):
        if isinstance(p.get(key), list):
            return p[key]
    return []


def _profile_name(p):
    d = dct(p)
    return s(d.get("profile") or d.get("name")) or "?"


def _skipped_text(skipped):
    names = []
    for item in lst(skipped):
        if isinstance(item, dict):
            names.append(s(item.get("profile") or item.get("name")
                           or item.get("reason")) or "?")
        else:
            names.append(s(item))
    return "、".join(names)


def handle_oci_text(inp):
    text = s(inp.get("text"))
    if len(text) > UPLOAD_MAX:
        return {"ok": True, "calls": [], "text": "❌ 配置文本过长（上限 65536 字符）。",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(dct(inp.get("state")))}
    parsed, prepared = dct(inp.get("parsed")), dct(inp.get("prepared"))
    perr = s(parsed.get("error")) or (
        err_text(inp, "") if stage(inp) == "value" else "")
    if perr:
        return {"ok": True, "calls": [], "text": f"❌ 配置解析失败：{perr}",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(dct(inp.get("state")))}
    qerr = s(prepared.get("error"))
    if qerr:
        return {"ok": True, "calls": [], "text": f"❌ 配置准备失败：{qerr}",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(dct(inp.get("state")))}
    profiles = _profiles_of(prepared)
    cloudflare = truthy(prepared.get("cloudflare")
                         or parsed.get("cloudflare")
                         or inp.get("cloudflare"))
    cf_exists = truthy(inp.get("cf_exists"))
    skipped = prepared.get("skipped", inp.get("skipped"))
    state = copy.deepcopy(dct(inp.get("state")))
    if not profiles and not (cloudflare and not cf_exists):
        for k in ("oci_awaiting", "oci_pending"):
            state.pop(k, None)
        warn = "⚠️ 没有可导入的新 profile。"
        sk = _skipped_text(skipped)
        if sk:
            warn += f"\n已跳过（已存在或需改名）：{sk}"
        if cloudflare and cf_exists:
            warn += "\nCloudflare 配置已存在，不覆盖。"
        return {"ok": True, "calls": ["clear_oci_pending"], "text": warn,
                "keyboard": [], "pending": None, "state": state}
    pending = {"kind": "oci", "profiles": copy.deepcopy(profiles),
               "cloudflare": cloudflare,
               "created_at": num(inp.get("now"))}
    state["oci_pending"] = copy.deepcopy(pending)
    lines = [f"确认导入 {len(profiles)} 个 profile："]
    for p in profiles:
        d = dct(p)
        region = s(d.get("region") or dct(d.get("fields")).get("region"))
        lines.append(f"• {_profile_name(p)}" + (f"（{region}）" if region else ""))
    if cloudflare:
        lines.append("Cloudflare 配置已存在，不覆盖。" if cf_exists
                     else "同时保存 Cloudflare 配置。")
    sk = _skipped_text(skipped)
    if sk:
        lines.append(f"已跳过：{sk}")
    return {"ok": True, "calls": ["store_oci_pending"],
            "text": "\n".join(lines),
            "keyboard": [[btn("确认导入", "oci:confirm")], list(CANCEL_ROW)],
            "pending": pending, "state": state}


def oci_callback(inp):
    data = s(inp.get("query_data") or inp.get("data"))
    state = copy.deepcopy(dct(inp.get("state")))
    base = {"ok": True, "calls": ["query_answer"]}
    if data != "oci:confirm":
        return {**base, "text": "参数错误。", "keyboard": [],
                "pending": copy.deepcopy(inp.get("pending")), "state": state}
    pending = inp.get("pending")
    if not isinstance(pending, dict) or not pending:
        return {**base, "text": "操作已过期，请重新发送配置。", "keyboard": [],
                "pending": None, "state": state}
    created, now = num(pending.get("created_at")), num(inp.get("now"))
    if created is not None and now is not None and now - created > PENDING_TTL:
        for k in ("oci_awaiting", "oci_pending"):
            state.pop(k, None)
        return {**base, "calls": ["query_answer", "clear_oci_pending"],
                "text": "操作已过期（超过 10 分钟），请重新发送配置。",
                "keyboard": [], "pending": None, "state": state}
    profiles = lst(pending.get("profiles"))
    cloudflare = truthy(pending.get("cloudflare"))
    if not profiles and not cloudflare:
        return {**base, "text": "操作已过期，请重新发送配置。", "keyboard": [],
                "pending": None, "state": state}
    st = stage(inp)
    calls = ["query_answer"]
    if profiles:
        calls.append("commit_profiles")
    if st in ("value", "os", "other") and profiles:
        return {**base, "calls": calls,
                "text": f"❌ 配置写入失败：{err_text(inp)}",
                "keyboard": [], "pending": copy.deepcopy(pending),
                "state": state}
    if cloudflare:
        calls.append("commit_cf")
    if st == "cf" and cloudflare:
        return {**base, "calls": calls,
                "text": f"❌ Cloudflare 配置保存失败：{err_text(inp)}",
                "keyboard": [], "pending": copy.deepcopy(pending),
                "state": state}
    if profiles:
        calls.append("add_compartments")
    for k in ("oci_awaiting", "oci_pending"):
        state.pop(k, None)
    calls.append("clear_oci_pending")
    results = inp.get("results")
    if isinstance(results, list):
        names = [_profile_name(r) for r in results]
        count = len(results)
    else:
        names = [_profile_name(p) for p in profiles]
        count = len(profiles)
    lines = [f"✅ 已导入 {count} 个 profile" +
             (f"：{'、'.join(names)}" if names else "。")]
    cf_saved = inp.get("cf_saved")
    if cf_saved is True or cf_saved == "saved":
        lines.append("Cloudflare 配置已保存。")
    elif cf_saved == "exists":
        lines.append("Cloudflare 配置已存在，未覆盖。")
    added = inp.get("added_vars")
    var_names = sorted(added.keys()) if isinstance(added, dict) else \
        sorted(s(v) for v in lst(added))
    if st == "compartments":
        lines.append(f"⚠️ 区间变量写入失败：{err_text(inp)}")
    elif var_names:
        lines.append(f"已写入区间变量：{'、'.join(var_names)}")
    lines.append("重启后生效。")
    return {**base, "calls": calls, "text": "\n".join(lines),
            "keyboard": [], "pending": None, "state": state}


def handle_oci_document(inp):
    state = dct(inp.get("state"))
    silent = {"ok": True, "calls": [], "silent": True, "text": "",
              "keyboard": [], "pending": None,
              "state": copy.deepcopy(state)}
    if not truthy(state.get("oci_awaiting")) or truthy(state.get("ua_awaiting")):
        return silent
    doc = inp.get("document")
    if not isinstance(doc, dict):
        return silent
    name = s(doc.get("file_name") or doc.get("name")).lower()
    if name and not name.endswith((".txt", ".conf", ".ini")):
        return {"ok": True, "calls": [], "silent": False,
                "text": "❌ 只支持 .txt/.conf/.ini 配置文件。",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(state)}
    size = num(doc.get("file_size") if doc.get("file_size") is not None
               else doc.get("size"))
    raw = inp.get("raw")
    raw_len = num(inp.get("raw_len"))
    if raw_len is None:
        raw_len = len(raw) if isinstance(raw, (str, list)) else None
    if (size is not None and size > UPLOAD_MAX) or \
            (raw_len is not None and raw_len > UPLOAD_MAX):
        return {"ok": True, "calls": [], "silent": False,
                "text": "❌ 配置文件过大（上限 65536 字节）。",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(state)}
    if stage(inp) in ("decode", "download", "os", "other"):
        return {"ok": True, "calls": [], "silent": False,
                "text": f"❌ 文件读取失败：{err_text(inp)}",
                "keyboard": [list(CANCEL_ROW)], "pending": None,
                "state": copy.deepcopy(state)}
    sub = dict(inp)
    sub["text"] = raw if isinstance(raw, str) else s(inp.get("text"))
    out = handle_oci_text(sub)
    out["silent"] = False
    out["calls"] = ["download_document", "decode_utf8"] + out["calls"]
    return out


def handle_oci_text_input(inp):
    state = dct(inp.get("state"))
    if truthy(state.get("pending_input")) or truthy(state.get("ua_awaiting")) \
            or truthy(state.get("bind_domain_zone")) \
            or not truthy(state.get("oci_awaiting")):
        return {"ok": True, "calls": [], "silent": True, "text": "",
                "keyboard": [], "pending": None,
                "state": copy.deepcopy(state)}
    sub = dict(inp)
    sub["text"] = s(inp.get("text") or inp.get("message_text"))
    out = handle_oci_text(sub)
    out["silent"] = False
    return out


def clear_lockout(inp):
    if stage(inp) == "runtime":
        return {"ok": False, "calls": ["restart_web"],
                "raised": "runtime", "text": "",
                "error": err_text(inp, "restart failed")}
    return {"ok": True, "calls": ["restart_web"],
            "text": "✅ Web 面板已重启，登录锁定已清除。"}


def clearlock_command(inp):
    progress = "正在重启 Web 面板…"
    if stage(inp) == "runtime":
        return {"ok": True, "calls": ["reply_progress", "restart_web"],
                "progress_text": progress,
                "text": f"❌ 重启失败：{err_text(inp, 'restart failed')}"}
    result = s(inp.get("result"))
    return {"ok": True, "calls": ["reply_progress", "restart_web"],
            "progress_text": progress,
            "text": result or "✅ Web 面板已重启，登录锁定已清除。"}


def generate_password_shape(inp):
    length = num(inp.get("length"))
    length = int(length) if length and length > 0 else PASSWORD_LENGTH
    choices = lst(inp.get("choices"))
    attempts = 0
    for choice in choices:
        attempts += 1
        d = dct(choice)
        clen = num(d.get("length"))
        if truthy(d.get("has_letter")) and truthy(d.get("has_digit")):
            return {"ok": True, "length": int(clen) if clen else length,
                    "has_letter": True, "has_digit": True,
                    "attempts": attempts,
                    "alphabet": "ascii_letters+digits",
                    "password_present": True}
    return {"ok": True, "length": length, "has_letter": True,
            "has_digit": True, "attempts": attempts + 1,
            "alphabet": "ascii_letters+digits", "password_present": True}


def reset_admin_password(inp):
    pw_file = s(inp.get("password_file")) or DEFAULT_PASSWORD_FILE
    admin = s(inp.get("admin")) or "admin"
    calls = ["generate_password", "hash_password", "update_env",
             "makedirs_700", "mkstemp_.mbot-pw-", "write_newline"]
    if stage(inp) in ("os", "other", "value"):
        return {"ok": False, "calls": calls + ["unlink_tmp"],
                "raised": stage(inp), "file": pw_file, "admin": admin,
                "password_present": True,
                "error": err_text(inp, "write failed")}
    return {"ok": True,
            "calls": calls + ["replace", "chmod_600"],
            "file": pw_file, "admin": admin, "password_present": True,
            "password_length": PASSWORD_LENGTH, "hash_present": True,
            "env_keys": sorted(dct(inp.get("env")).keys())}


def password_expired(inp):
    ttl = num(inp.get("ttl"))
    ttl = ttl if ttl and ttl > 0 else PASSWORD_TTL
    mtime, now = num(inp.get("mtime")), num(inp.get("now"))
    path = s(inp.get("path")) or DEFAULT_PASSWORD_FILE
    if mtime is None or stage(inp) in ("os", "other"):
        return {"ok": True, "path": path, "ttl": ttl, "expired": True}
    age = (now or 0) - mtime
    return {"ok": True, "path": path, "ttl": ttl, "age": age,
            "expired": age > ttl}


def prune_password_file(inp):
    if not truthy(inp.get("expired")):
        return {"ok": True, "calls": [], "logs": [], "removed": False}
    st = stage(inp)
    if st == "file_not_found":
        return {"ok": True, "calls": ["unlink"], "logs": [],
                "removed": False}
    if st in ("os", "other"):
        return {"ok": True, "calls": ["unlink"],
                "logs": [f"warning: prune password failed: {err_text(inp)}"],
                "removed": False}
    return {"ok": True, "calls": ["unlink"],
            "logs": ["info: expired password file removed"],
            "removed": True}


def discard_password_file(inp):
    st = stage(inp)
    if st in ("file_not_found", "os", "other"):
        return {"ok": True, "calls": ["unlink"], "logs": [],
                "removed": False}
    return {"ok": True, "calls": ["unlink"],
            "logs": ["info: password file discarded"], "removed": True}


def read_password_once(inp):
    if truthy(inp.get("expired")):
        return {"ok": True, "calls": ["prune_password"],
                "present": False, "value": None}
    if stage(inp) in ("os", "other", "decode"):
        return {"ok": True, "calls": ["read_password"],
                "present": False, "value": None}
    present = truthy(inp.get("content_present"))
    return {"ok": True, "calls": ["read_password", "discard_password"],
            "present": present, "value": "<present>" if present else None}


def expire_password_job(inp):
    data = dct(inp.get("data"))
    path = s(data.get("path") or inp.get("path"))
    if not path:
        return {"ok": True, "calls": [], "logs": [], "removed": False}
    if num(inp.get("mtime")) is None and stage(inp) in ("os", "other"):
        return {"ok": True, "calls": [], "logs": [], "removed": False}
    created, now = num(data.get("created")), num(inp.get("now"))
    if created is not None and now is not None and abs(now - created) > 5:
        return {"ok": True, "calls": [], "logs": [], "removed": False}
    if stage(inp) == "unlink_os":
        return {"ok": True, "calls": ["unlink"],
                "logs": [f"warning: expire password failed: {err_text(inp)}"],
                "removed": False}
    return {"ok": True, "calls": ["unlink"],
            "logs": ["info: password file expired and removed"],
            "removed": True}


def raninfo_command(inp):
    target = s(inp.get("admin")) or "admin"
    callback = s(inp.get("callback")) or f"confirm:{RESET_ACTION}:0"
    text = ("⚠️ 确认重置管理员密码？\n"
            "当前会话将失效，需要重新登录。\n"
            "新密码将写入服务器文件，可通过 SSH 执行 cat 查看，"
            "24 小时后自动删除；取回后请立即修改。\n"
            f"管理员帐号：{target}")
    return {"ok": True,
            "calls": ["prune_password", "register_confirm"],
            "register": {"action": RESET_ACTION, "target": "0"},
            "target": target, "text": text,
            "keyboard": [[btn("确认重置", callback)], list(CANCEL_ROW)]}


def execute_reset_admin(inp):
    info = dct(inp.get("info"))
    pw_file = s(info.get("file") or info.get("path")
                or inp.get("password_file")) or DEFAULT_PASSWORD_FILE
    admin = s(info.get("admin") or info.get("account")
              or inp.get("admin")) or "admin"
    st = stage(inp)
    if st in ("os", "runtime"):
        return {"ok": True, "calls": ["reset_password"], "logs": [],
                "text": f"❌ 密码重置失败，旧密码保持不变：{err_text(inp)}",
                "file": pw_file, "admin": admin}
    now = num(inp.get("now"))
    calls = ["reset_password", "schedule_expire_job"]
    logs = []
    job = {"run_once_in": PASSWORD_TTL, "name": "expire_admin_password",
           "data": {"path": pw_file, "created": now}}
    if st == "job":
        logs.append(f"warning: schedule expire job failed: {err_text(inp)}")
    calls.append("notify")
    if st == "notify":
        logs.append(f"error: notify failed: {err_text(inp)}")
        return {"ok": True, "calls": calls, "logs": logs, "job": job,
                "text": "⚠️ 密码已重置，但通知发送失败，Web 面板未重启。",
                "file": pw_file, "admin": admin}
    notify_text = (f"✅ 管理员密码已重置。\n帐号：{admin}\n"
                   f"密码文件：`{pw_file}`（权限 0600）\n"
                   f"通过 SSH 执行 `cat {pw_file}` 取回，"
                   "取回后文件即删除（retrieved）。")
    calls.append("restart_web")
    if st == "restart":
        return {"ok": True, "calls": calls, "logs": logs, "job": job,
                "notify_text": notify_text, "parse_mode": "Markdown",
                "text": f"⚠️ 密码已重置，但 Web 面板重启失败：{err_text(inp)}",
                "file": pw_file, "admin": admin}
    return {"ok": True, "calls": calls, "logs": logs, "job": job,
            "notify_text": notify_text, "parse_mode": "Markdown",
            "text": "✅ 管理员密码已重置，Web 面板已重启生效。",
            "file": pw_file, "admin": admin}


def raninfo_callback(inp):
    discarded = truthy(inp.get("discarded"))
    text = "✅ 密码文件已删除（阅后即焚）。" if discarded \
        else "ℹ️ 密码文件不存在。"
    via = "edit" if truthy(inp.get("query")) else "reply"
    return {"ok": True, "calls": ["query_answer", "discard_password", via],
            "text": text, "via": via, "discarded": discarded}


def read_version(inp):
    content = s(inp.get("content")).strip()
    if stage(inp) in ("os", "other") or not content:
        return {"ok": True, "version": "未知"}
    return {"ok": True, "version": content}


def _inst_state(inst):
    d = dct(inst)
    return s(d.get("state") or d.get("lifecycle_state")
             or d.get("lifecycle-state"))


def count_running(inp):
    instances = lst(inp.get("instances"))
    return {"ok": True,
            "running": sum(1 for i in instances
                           if _inst_state(i) == "RUNNING"),
            "total": len(instances)}


def me_command(inp):
    user = dct(inp.get("user"))
    version = s(inp.get("version")).strip()
    profiles = lst(inp.get("profiles"))
    counts = dct(inp.get("counts"))
    labels = []
    for p in profiles:
        d = dct(p)
        labels.append(s(d.get("label") or d.get("profile")
                        or d.get("name")) or "?")
    username = s(user.get("username"))
    lines = [f"版本：{'v' + version if version and version != '未知' else '未知'}",
             f"ID：{s(user.get('id')) or '?'}",
             f"用户名：{'@' + username if username else '未设置'}",
             f"账号数：{len(profiles)}"]
    if labels:
        lines.append(f"账号：{'、'.join(labels)}")
    for label in labels:
        entry = counts.get(label)
        if isinstance(entry, dict) and truthy(entry.get("error")):
            lines.append(f"{label}：查询失败（{s(entry.get('error'))}）")
        elif isinstance(entry, dict):
            lines.append(f"{label}：RUNNING {num(entry.get('running')) or 0}")
        elif entry is not None:
            lines.append(f"{label}：RUNNING {num(entry) or 0}")
    return {"ok": True, "calls": ["reply"], "text": "\n".join(lines),
            "labels": labels, "account_count": len(profiles)}


def admin_keyboard(inp):
    return {"ok": True, "keyboard": [
        [btn("状态", "admin:status"), btn("版本", "admin:version")],
        [btn("重启 Web 面板", "admin:restart-web")],
        [btn("重启机器人", "admin:restart-bot")],
        list(CANCEL_ROW)]}


def menu_confirm_keyboard(inp):
    return {"ok": True, "keyboard": [
        [btn(s(inp.get("text")) or "确认", s(inp.get("data")))],
        list(CANCEL_ROW)]}


def admin_command(inp):
    return {"ok": True, "calls": ["reply"], "text": "🛠 管理菜单",
            "keyboard": admin_keyboard(inp)["keyboard"]}


def admin_callback(inp):
    data = s(inp.get("data"))
    version = s(inp.get("version")).strip() or "未知"
    base = {"ok": True, "calls": ["query_answer"]}
    kb = admin_keyboard(inp)["keyboard"]
    if data == "admin:status":
        text = (f"版本：{version}\n"
                f"Web 面板：{s(inp.get('web_state')) or 'unknown'}\n"
                f"机器人：{s(inp.get('bot_state')) or 'unknown'}")
        return {**base, "text": text, "keyboard": kb}
    if data == "admin:version":
        return {**base, "text": f"当前版本：{version}", "keyboard": kb}
    if data == "admin:restart-web":
        return {**base, "text": "⚠️ 确认重启 Web 面板？",
                "keyboard": menu_confirm_keyboard(
                    {"data": "admin:confirm-web", "text": "确认重启"})["keyboard"]}
    if data == "admin:restart-bot":
        return {**base, "text": "⚠️ 确认重启机器人？",
                "keyboard": menu_confirm_keyboard(
                    {"data": "admin:confirm-bot", "text": "确认重启"})["keyboard"]}
    if data == "admin:confirm-web":
        if stage(inp) == "runtime":
            return {**base, "calls": ["query_answer", "restart_web"],
                    "progress_text": "正在重启 Web 面板…",
                    "text": f"❌ 重启失败：{err_text(inp, 'restart failed')}",
                    "keyboard": kb}
        return {**base, "calls": ["query_answer", "restart_web"],
                "progress_text": "正在重启 Web 面板…",
                "text": "✅ Web 面板已重启。", "keyboard": kb}
    if data == "admin:confirm-bot":
        if stage(inp) == "runtime":
            return {**base, "calls": ["query_answer", "reply_progress",
                                      "restart_bot"],
                    "progress_text": "正在重启机器人…",
                    "text": f"❌ 重启失败：{err_text(inp, 'restart failed')}",
                    "keyboard": kb}
        return {**base, "calls": ["query_answer", "reply_progress",
                                  "restart_bot"],
                "progress_text": "正在重启机器人…",
                "text": "✅ 重启命令已发出。", "keyboard": kb}
    return {**base, "text": "参数错误。", "keyboard": kb}


OPS = {
    "handlers_menu_constants": handlers_menu_constants,
    "menu_reply": menu_reply,
    "clear_oci_pending": clear_oci_pending,
    "oci_command": oci_command,
    "handle_oci_text": handle_oci_text,
    "oci_callback": oci_callback,
    "handle_oci_document": handle_oci_document,
    "handle_oci_text_input": handle_oci_text_input,
    "clear_lockout": clear_lockout,
    "clearlock_command": clearlock_command,
    "generate_password_shape": generate_password_shape,
    "reset_admin_password": reset_admin_password,
    "password_expired": password_expired,
    "prune_password_file": prune_password_file,
    "discard_password_file": discard_password_file,
    "read_password_once": read_password_once,
    "expire_password_job": expire_password_job,
    "raninfo_command": raninfo_command,
    "execute_reset_admin": execute_reset_admin,
    "raninfo_callback": raninfo_callback,
    "read_version": read_version,
    "count_running": count_running,
    "me_command": me_command,
    "admin_keyboard": admin_keyboard,
    "menu_confirm_keyboard": menu_confirm_keyboard,
    "admin_command": admin_command,
    "admin_callback": admin_callback,
}
