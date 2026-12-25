"""Batch81 pure spec: web/security_install (VERSION 3.42 reconstruction).
Synthetic only; credentials as presence flags, fake secrets only for scrub.
"""
import copy

SUPPORT = [
    {"name": "vps_security_guard", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard"},
    {"name": "vps_security_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard.sh"},
    {"name": "traffic_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/traffic_guard.sh"},
    {"name": "bark_notify.sh", "mode": 0o700, "remote": "/usr/local/bin/bark_notify.sh"},
    {"name": "security_guard.conf", "mode": 0o700, "remote": "/usr/local/bin/security_guard.conf"},
]
BARK_FILES = [
    {"name": "bark_traffic.conf", "mode": 0o600, "remote": "/root/bark_traffic.conf"},
    {"name": "bark_enc.conf", "mode": 0o600, "remote": "/root/bark_enc.conf"},
]
SCRIPT = "dd_security.sh"
DONE = "/var/log/dd-security.done"
FAILED = "/var/log/dd-security.failed"
BASELINES = ["/var/lib/vps_security_guard/baseline.files",
             "/var/lib/vps_security_guard/baseline.ports",
             "/var/lib/vps_security_guard/baseline.users",
             "/var/lib/vps_security_guard/baseline.cron"]
PERSIST = ["/var/lib/vps_security_guard/persist.state",
           "/var/lib/vps_security_guard/persist.iptables"]
TIMEOUTS = {"connect": 15, "exec": 120, "install": 1800, "guard": 300, "probe": 60}
LOG_LIMIT = 8000

def truthy(v): return bool(v)
def s(v): return v if isinstance(v, str) else ("" if v is None else str(v))
def strip(v): return s(v).strip()
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
def err_text(v, default=""):
    if isinstance(v, str) and v: return v
    if v: return default or str(v)
    return default
def error_obj(message, log="", checks=None):
    return {"ok": False, "error": message, "log_tail": log or "",
            "checks": checks if isinstance(checks, dict) else {}}
def target_of(inp):
    t = d(inp.get("target"))
    host = inp.get("host", t.get("host"))
    recorded = inp.get("recorded", inp.get("recorded_port",
                 t.get("recorded", t.get("recorded_port"))))
    pw = inp.get("password_present", inp.get("has_password",
         t.get("password_present", t.get("has_password"))))
    prot = inp.get("protected", t.get("protected"))
    return host, recorded, bool(pw), bool(prot)

def install_error(inp):
    log = inp.get("log_tail", inp.get("log", ""))
    if isinstance(log, list): log = "\n".join(s(x) for x in log)
    return error_obj(s(inp.get("message", inp.get("error", ""))), s(log),
                     inp.get("checks") if isinstance(inp.get("checks"), dict) else {})

def scrub_secrets(inp):
    text = s(inp.get("text"))
    for sec in lst(inp.get("secrets")):
        if sec: text = text.replace(str(sec), "***")
    return {"ok": True, "text": text}

def scrub_text(text, secrets):
    for sec in secrets or []:
        if sec: text = text.replace(str(sec), "***")
    return text

def install_log_tail(inp):
    lines = inp.get("lines", inp.get("log", ""))
    text = "\n".join(s(x) for x in lines) if isinstance(lines, list) else s(lines)
    if len(text) > LOG_LIMIT:
        text = "…（日志过长，只显示尾部）\n" + text[-LOG_LIMIT:]
    return {"ok": True, "log_tail": scrub_text(text, lst(inp.get("secrets")))}

def log_tail_text(lines, secrets=None):
    text = "\n".join(s(x) for x in lines) if isinstance(lines, list) else s(lines)
    if len(text) > LOG_LIMIT:
        text = "…（日志过长，只显示尾部）\n" + text[-LOG_LIMIT:]
    return scrub_text(text, secrets or [])

def resolve_install_target(inp):
    iid = strip(inp.get("id", inp.get("instance_id")))
    if not iid:
        return error_obj("缺少 instance_id（要装防护的实例）。")
    stage = inp.get("error_stage")
    if inp.get("resolve_error") or stage == "resolve":
        return error_obj(err_text(inp.get("resolve_error") or inp.get("error_text"),
                                  "解析实例失败"))
    if inp.get("host_error") or stage == "host":
        return error_obj("查实例公网 IP 失败：" +
                         err_text(inp.get("host_error") or inp.get("error_text"), "未知错误"))
    fixed = bool(inp.get("fixed_present"))
    recorded = inp.get("recorded", inp.get("recorded_port"))
    password = fixed or bool(inp.get("stored_present"))
    if inp.get("credential_error") or stage == "credential":
        recorded = None
        password = fixed
    host = inp.get("host")
    prot = bool(host and inp.get("protected"))
    target = {"id": iid, "host": host, "profile": inp.get("profile"),
              "region": inp.get("region"), "recorded_port": recorded,
              "password_present": password, "protected": prot}
    return {"ok": True, "target": target, "host": host, "recorded_port": recorded,
            "password_present": password, "protected": prot,
            "call": ["resolve_profile", "public_ip", "recorded_port", "stored_password"]}

def default_ports(recorded, ports=None):
    if isinstance(ports, list) and ports:
        out = []
        for p in ports:
            if p not in out: out.append(p)
        return out
    out = []
    for p in [recorded, 16789, 22]:
        if p and p not in out: out.append(p)
    return out

def install_preview(inp):
    host, recorded, pw, prot = target_of(inp)
    if not host:
        return error_obj("实例暂无公网 IP，无法 SSH 安装安全防护。")
    warnings = []
    if prot:
        warnings.append("该实例是受保护实例（面板本机 / 哨兵）：装防护不会清盘、不会改 SSH 端口，但会装包并改防火墙 / fail2ban 配置，请确认后再执行。")
    if not pw:
        warnings.append("未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有保存的 root 密码，安装将无法 SSH 登录。")
    warnings.append("安装会 apt 装包（fail2ban / UFW / rkhunter 等）并启用 UFW（放行当前 SSH 端口 + 80/443），可能耗时数分钟；SSH 端口保持当前连接端口不变。")
    files = [dict(x) for x in SUPPORT] + [dict(x) for x in BARK_FILES]
    return {"ok": True, "id": inp.get("id", d(inp.get("target")).get("id")),
            "host": host, "profile": inp.get("profile"), "region": inp.get("region"),
            "protected": prot, "has_password": pw, "password_present": pw,
            "recorded_port": recorded,
            "ports": default_ports(recorded, inp.get("ports")),
            "files": files, "warnings": warnings}

def guard_pkey(inp):
    present = bool(inp.get("configured") and inp.get("key_present")
                   and not inp.get("error"))
    return {"ok": True, "configured": bool(inp.get("configured")),
            "present": present, "key_present": present}

def attempt_for(results, idx, port, auth):
    if isinstance(results, dict):
        v = results.get(f"{port}:{auth}", results.get(str(port)))
        return d(v)
    if isinstance(results, list) and idx < len(results):
        return d(results[idx])
    return {}

def connect_install_ssh(inp):
    host, recorded, pw, _ = target_of(inp)
    guard = bool(inp.get("guard_present", inp.get("guard_key_present")))
    auths = (["guard"] if guard else []) + (["password"] if pw else [])
    if not auths:
        return error_obj("无可用 SSH 凭据：守护密钥未配置且无 root 密码。")
    ports = default_ports(recorded, inp.get("ports"))
    results = inp.get("attempt_results")
    attempts, idx = [], 0
    last_auth, last_detail = "", ""
    for port in ports:
        for auth in auths:
            r = attempt_for(results, idx, port, auth); idx += 1
            kind = s(r.get("kind") or r.get("result") or "ok").lower()
            attempts.append({"port": port, "auth": auth, "kind": kind,
                             "timeout": TIMEOUTS["connect"], "user": "root",
                             "look_for_keys": False, "allow_agent": False})
            if kind in ("ok", "success", ""):
                updated = bool(inp.get("id") and recorded != port
                               and not inp.get("update_error"))
                return {"ok": True, "host": host, "port": port, "auth": auth,
                        "client": {"host": host, "port": port, "auth": auth},
                        "attempts": attempts, "updated_port": updated,
                        "call": ["load_known_hosts", "connect"]}
            if kind in ("unknown", "changed"):
                label = "未知" if kind == "unknown" else "已变更"
                fp = s(r.get("fingerprint"))
                kt = s(r.get("key_type") or r.get("type"))
                detail = f"（{kt} {fp}）" if (kt or fp) else "（）"
                e = error_obj(f"主机密钥{label}，已拒绝连接：{s(host)}:{port}{detail}。请先在面板 Web SSH 里连接该实例、核对指纹并确认入库，再重试安装。")
                e["attempts"] = attempts; return e
            if kind in ("bad", "badhost", "bad_host"):
                e = error_obj(f"主机密钥与 known_hosts 里存的不符：{s(host)}:{port}，已拒绝连接。请在面板 Web SSH 里核对指纹后确认替换，再重试安装。")
                e["attempts"] = attempts; return e
            if kind == "auth":
                last_auth = err_text(r.get("error"), "SSH 认证失败：守护密钥与 root 密码均被拒绝")
                continue
            last_detail = "SSH 连接失败：" + err_text(r.get("error"), kind)
            break
    if last_detail:
        msg = last_detail
    else:
        msg = last_auth or "SSH 认证失败"
    if recorded is None:
        msg += "；未记录 SSH 端口（已试公开默认端口与 22），若该机改过自定义端口，请在实例详情设置 SSH 端口后重试"
    e = error_obj(msg); e["attempts"] = attempts; return e

def decode_chunk(c):
    if isinstance(c, list):
        return "".join(chr(b) if isinstance(b, int) and 0 <= b < 128 else "�"
                       for b in c)
    return s(c)

def exec_install_command(inp):
    command = s(inp.get("command"))
    timeout = inp.get("timeout", TIMEOUTS["exec"])
    if inp.get("start_error") or inp.get("error_stage") == "start":
        return error_obj("远端命令启动失败：" +
                         err_text(inp.get("start_error") or inp.get("error_text"), "未知错误"))
    output = "".join(decode_chunk(c) for c in lst(inp.get("chunks")))
    if not lst(inp.get("chunks")) and inp.get("out") is not None:
        output = s(inp.get("out"))
    if inp.get("alive"):
        first = command.split()[0] if command.split() else command
        return error_obj(f"远端命令执行超时（{s(timeout)} 秒），已终止等待：{first}")
    code = -1 if inp.get("exit_error") else inp.get("exit_code")
    if code is None: code = inp.get("code", 0)
    if code is None: code = 0
    return {"ok": True, "code": code, "output": output, "out": output,
            "call": [{"exec": command, "timeout": timeout, "read": 65536}]}

def local_support_bytes(inp):
    name = s(inp.get("name"))
    if inp.get("error") or inp.get("content") is None and not inp.get("content_present"):
        return error_obj(f"本地配套文件缺失，拒绝安装：scripts/{name}（{err_text(inp.get('error'), '不存在')}）")
    content = inp.get("content")
    size = len(content.encode()) if isinstance(content, str) else inp.get("size", 0)
    return {"ok": True, "name": name, "path": f"scripts/{name}",
            "content_present": True, "size": size}

def bark_payloads(inp):
    bark = d(inp.get("bark"))
    if inp.get("load_error"):
        return {"ok": True, "payloads": [], "key_present": False}
    key = bool(inp.get("key_present", bark.get("key_present", bark.get("key"))))
    if not key:
        return {"ok": True, "payloads": [], "key_present": False}
    server = inp.get("server", bark.get("server"))
    device = inp.get("device", bark.get("device", bark.get("device_key")))
    url = s(inp.get("url", bark.get("url")))
    if url and not server:
        server = url.split("/")[2] if "://" in url and len(url.split("/")) > 2 else url
    if not server or not device:
        return {"ok": True, "payloads": [], "key_present": True}
    rendered = d(inp.get("rendered"))
    payloads = []
    for f, kind in zip(BARK_FILES, ["traffic", "enc"]):
        content = rendered.get(kind, rendered.get(f["name"]))
        payloads.append({**f, "content_present": content is not None,
                         "size": len(content.encode()) if isinstance(content, str) else 0,
                         "encode": True})
    return {"ok": True, "payloads": payloads, "key_present": True,
            "server": server, "device_present": True}

def upload_install_files(inp):
    temp = s(inp.get("temp") or "/tmp/mbot-security-xxxxxxxx")
    logs = [s(x) for x in lst(inp.get("log"))]
    results = lst(inp.get("exec_results"))
    uploaded = []
    for i, p in enumerate(lst(inp.get("payloads"))):
        p = d(p); name = s(p.get("name"))
        r = d(results[i]) if i < len(results) else {}
        local = s(p.get("hash") or p.get("local_hash") or p.get("sha256"))
        remote = s(r.get("remote_hash") or (s(r.get("out")).split()[0] if s(r.get("out")).split() else ""))
        code = r.get("code", 0)
        if code or (local and remote != local):
            e = error_obj(f"文件哈希校验失败，拒绝执行：{name}（本地 sha256={local[:16]}…，远端 sha256={remote[:16] if remote else '取不到'}…）",
                          log_tail_text(logs, lst(inp.get("secrets"))))
            e["logs"] = logs; return e
        uploaded.append(name)
        logs.append(f"已上传并校验：{name}（sha256 一致）")
    return {"ok": True, "uploaded": uploaded, "logs": logs,
            "log_tail": log_tail_text(logs, lst(inp.get("secrets"))),
            "call": [{"sftp_put": f"{temp}/{n}"} for n in uploaded]}

def probe_command(inp=None):
    parts = []
    for f in SUPPORT:
        parts.append(f"if [ -f {f['remote']} ]; then echo '{f['name']}=1'; else echo '{f['name']}=0'; fi")
    parts.append(f"if [ -f {DONE} ]; then echo 'done=1'; else echo 'done=0'; fi")
    parts.append(f"if [ -f {FAILED} ]; then echo 'failed=1'; else echo 'failed=0'; fi")
    parts.append("if crontab -l 2>/dev/null | grep -q vps_security_guard; then echo 'cron=1'; else echo 'cron=0'; fi")
    for b in BASELINES:
        parts.append(f"if [ -f {b} ]; then echo 'baseline:{b}=1'; else echo 'baseline:{b}=0'; fi")
    return {"ok": True, "command": "; ".join(parts)}

def parse_probe_output(inp):
    text = inp.get("text", inp.get("out", "")) if isinstance(inp, dict) else inp
    entries = {}
    for line in s(text).splitlines():
        line = line.strip()
        if "=" in line:
            k, _, v = line.partition("=")
            entries[k.strip()] = v.strip() == "1"
    guard = {f["name"]: bool(entries.get(f["name"], entries.get(f["remote"])))
             for f in SUPPORT}
    baselines = {b: bool(entries.get(f"baseline:{b}", entries.get(b)))
                 for b in BASELINES}
    done, failed, cron = bool(entries.get("done")), bool(entries.get("failed")), bool(entries.get("cron"))
    installed = bool(done and cron and guard and all(guard.values()))
    return {"ok": True, "entries": entries, "guard": guard, "baselines": baselines,
            "done": done, "failed": failed, "cron": cron, "installed": installed}

def probe_install_client(inp):
    code = inp.get("code", 0)
    out = s(inp.get("out", inp.get("text", "")))
    if code:
        return error_obj(f"状态探测命令失败（退出码 {code}）：{out.strip()[-500:]}")
    r = parse_probe_output({"text": out})
    r["call"] = [{"exec": "probe", "timeout": TIMEOUTS["probe"]}]
    return r

def probe_install_status(inp):
    host, recorded, pw, prot = target_of(inp)
    if not host:
        return error_obj("实例暂无公网 IP，无法探测。")
    if not pw:
        return error_obj("未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有保存的 root 密码，无法 SSH 探测。")
    checks = inp.get("checks") if isinstance(inp.get("checks"), dict) else None
    if checks is None:
        checks = parse_probe_output({"text": inp.get("out", "")})
    port = inp.get("port", recorded)
    return {"ok": True, "installed": bool(checks.get("installed")),
            "host": host, "port": port, "protected": prot, "checks": checks,
            "call": ["connect", "probe", "close"]}

def install_security(inp):
    if inp.get("running"):
        return error_obj("该实例正在安装安全防护，请等当前安装完成后再试。")
    result = inp.get("result") if isinstance(inp.get("result"), dict) else {"started": True}
    out = {"ok": True, "call": ["lock", "install_locked", "discard"]}
    out.update(copy.deepcopy(result))
    out["ok"] = result.get("ok", True)
    return out

def checks_problems(checks):
    problems = []
    if not checks.get("done"):
        problems.append("完成标记 /var/log/dd-security.done 缺失")
    if checks.get("failed"):
        problems.append("存在失败标记 /var/log/dd-security.failed")
    if not checks.get("cron"):
        problems.append("crontab 里没有 vps_security_guard")
    guard = d(checks.get("guard"))
    missing = [k for k, v in guard.items() if not v]
    if missing:
        problems.append("guard 文件缺失：" + "、".join(missing))
    baselines = d(checks.get("baselines"))
    missing_b = [k for k, v in baselines.items() if not v]
    if missing_b:
        problems.append("持久化基线未重建：" + "、".join(missing_b))
    return problems

def install_security_locked(inp):
    host, recorded, pw, prot = target_of(inp)
    secrets = lst(inp.get("secrets"))
    logs = []
    def fail(msg, checks=None):
        e = error_obj(msg, log_tail_text(logs, secrets), checks or {})
        e["logs"] = logs
        e["call"] = ["cleanup_temp", "close"]
        return e
    if not host:
        return fail("实例暂无公网 IP，无法 SSH 安装安全防护。")
    if inp.get("error_stage") == "upload" or inp.get("upload_error"):
        logs.append(f"目标实例 {host}，准备安装安全防护" + ("（受保护实例）" if prot else ""))
        return fail(err_text(inp.get("upload_error") or inp.get("error_text"),
                             "文件哈希校验失败，拒绝执行"))
    bark = lst(inp.get("bark_payloads"))
    logs.append(f"目标实例 {host}，准备安装安全防护" + ("（受保护实例）" if prot else ""))
    if not bark:
        logs.append("⚠️ 面板未配置 Bark：guard 照常安装，但报警推送发不出，请在 Bark 通知页配置后重装。")
    port = inp.get("port") or recorded or 16789
    temp = s(inp.get("temp") or "/tmp/mbot-security-xxxxxxxx")
    logs.append(f"SSH 已连接 {host}:{port}（端口保持不变）")
    results = lst(inp.get("exec_results"))
    def take(i):
        return d(results[i]) if i < len(results) else {}
    # mkdir, bash-n, install files, dd script, rm baseline, guard refresh
    steps = [
        (f"远端临时目录创建失败：", None),
        ("bash_n", None), ("install_files", None), ("dd", None),
        ("rm_baseline", None), ("guard", None),
    ]
    script = s(inp.get("script") or SCRIPT)
    for i, (step, _) in enumerate(steps):
        r = take(i); code = r.get("code", 0); out = s(r.get("out"))
        if step == "bash_n":
            if code:
                return fail(f"远端 bash -n 语法检查失败，拒绝执行：{script}（{out.strip()[-500:]}）")
            logs.append("bash -n 语法检查通过")
        elif step == "install_files":
            if code:
                return fail(f"配套文件安装失败（退出码 {code}）：{out.strip()[-500:]}")
            msg = "配套文件已安装到 /usr/local/bin/"
            if bark: msg += "，Bark 配置已写入 /root（600）"
            logs.append(msg)
            logs.append(f"开始执行 dd_security.sh {port}（apt 装包可能数分钟，请等待）…")
        elif step == "dd":
            if r.get("timeout") or inp.get("error_stage") == "exec" and code:
                return fail(err_text(r.get("error"), "执行超时") +
                            "。脚本可能仍在远端运行，日志见远端 /var/log/dd-security.log；稍后用状态探测确认是否装完，不要重复点击安装。")
            if out.rstrip(): logs.append(out.rstrip())
            if code:
                return fail(f"dd_security.sh 执行失败（退出码 {code}），详见日志尾部与远端 /var/log/dd-security.log。")
            logs.append("dd_security.sh 执行完成，刷新持久化基线…")
        elif step == "rm_baseline":
            if code:
                return fail(f"旧持久化基线删除失败：{out.strip()[-500:]}")
        elif step == "guard":
            if out.strip(): logs.append(out.rstrip())
        else:
            if code:
                return fail(f"远端临时目录创建失败：{out.strip()[-500:]}")
    checks = inp.get("checks") if isinstance(inp.get("checks"), dict) else None
    if checks is None:
        checks = parse_probe_output({"text": inp.get("probe_out", "")})
    problems = checks_problems(checks)
    if problems:
        return fail("安全防护安装未完成：" + "；".join(problems) +
                    "。详见日志尾部与远端 /var/log/dd-security.log。", checks)
    logs.append("核查通过：done 标记、cron、guard 文件、持久化基线齐全。")
    return {"ok": True, "host": host, "port": port, "protected": prot,
            "logs": logs, "log_tail": log_tail_text(logs, secrets),
            "checks": checks, "temp": temp,
            "call": ["connect", "mkdir", "upload", "bash_n", "install_files",
                     "dd_security", "refresh_baseline", "probe",
                     "cleanup_temp", "close"]}

def security_install_constants(inp=None):
    return {"ok": True, "support": [dict(x) for x in SUPPORT],
            "bark_files": [dict(x) for x in BARK_FILES], "script": SCRIPT,
            "done": DONE, "failed": FAILED, "baselines": list(BASELINES),
            "persist": list(PERSIST), "timeouts": dict(TIMEOUTS),
            "log_limit": LOG_LIMIT}

OPS = {
    "install_error": install_error,
    "scrub_secrets": scrub_secrets,
    "install_log_tail": install_log_tail,
    "resolve_install_target": resolve_install_target,
    "install_preview": install_preview,
    "guard_pkey": guard_pkey,
    "connect_install_ssh": connect_install_ssh,
    "exec_install_command": exec_install_command,
    "local_support_bytes": local_support_bytes,
    "bark_payloads": bark_payloads,
    "upload_install_files": upload_install_files,
    "probe_command": lambda inp: probe_command(inp),
    "parse_probe_output": parse_probe_output,
    "probe_install_client": probe_install_client,
    "probe_install_status": probe_install_status,
    "install_security": install_security,
    "install_security_locked": install_security_locked,
    "security_install_constants": lambda inp: security_install_constants(inp),
}
