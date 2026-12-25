#!/usr/bin/env python3
"""Batch108 pure spec: tgbot/bot + client_ops (VERSION 3.55, zh).

Shadow-pool mirror only. No network/file/env/system-time access; time and
subprocess results are inputs, side effects are calls/logs markers.
Synthetic services/paths only; credentials appear as presence only.
"""
import re

BOT_COMMANDS = ["start", "help", "oracle", "instances", "lang", "bark",
                "rescue", "domain", "command", "pubkey", "oproxy",
                "uploadapi", "oci", "clearlock", "raninfo", "me", "admin"]
# Callback pattern prefixes in registration order (reconstructed).
CALLBACK_PATTERNS = [
    "o", "i:list", "noop", "i:detail", "i:action", "boot", "bootbackup",
    "c", "raninfo", "cip", "x", "b", "boot:go", "cpu", "load", "edit",
    "del", "delok", "bf", "t", "cancel", "filter", "pr", "p", "q", "r",
    "v", "resize", "volsize", "delete", "backup", "bb:list", "paid",
    "ms", "mst", "msdel", "mscancel", "restore", "shrink", "sh:inst",
    "sh:helper", "sh:newvol", "sh:backup", "sh:toggle-delbackup", "bs",
    "wd", "ib:mst", "ib:msdel", "ib:mscancel", "ipv6:create",
    "ipv6:delete", "ipv6:disable", "ipv6:enable", "ip_create",
    "ip_delete", "u", "domain", "cf", "bd", "dom", "ba:toggle",
    "ba:next", "ba:action", "g", "cg", "mb", "gfw", "k", "s", "bark",
    "em", "fw", "sg", "tf", "a1", "os", "pl", "cl", "cmd", "hk", "pk",
    "px", "ua", "mh", "mc", "rs", "oci", "adm",
]
SERVICES = {"web": "mbot-web", "bot": "mbot-bot"}
KNOWN_STATES = ["active", "inactive", "failed", "activating",
                "deactivating", "unknown"]
ENV_KEYS = ["PATH", "HOME", "LANG", "LC_ALL", "USER", "SHELL", "TERM",
            "TZ"]
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
PINNED_TAG = "v3.7"
PIP_PIN = "26.3"


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def ss(v):
    if v is None:
        return ""
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v.is_integer() and abs(v) < 9e15:
        return str(int(v))
    if isinstance(v, (dict, list)):
        import json
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def num_json(f):
    if f is None:
        return None
    if float(f).is_integer() and abs(f) < 9e15:
        return int(f)
    return f


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def stage(inp):
    return ss(inp.get("error_stage"))


def err_text(inp, default="操作失败"):
    return ss(inp.get("error")) or default


def result_of(inp):
    r = inp.get("result")
    return r if isinstance(r, dict) else {}


def rc_of(r):
    n = num(r.get("returncode", r.get("code", 0)))
    return int(n) if n is not None else 0


def detail_of(r, limit=300):
    return (ss(r.get("stderr")).strip() or ss(r.get("stdout")).strip())[:limit]


def jobs():
    return [
        {"name": "check_instances", "interval": 600, "first": 30},
        {"name": "daily_report", "time": "08:00", "timezone": "Asia/Shanghai"},
        {"name": "ssl_check", "time": "08:30", "timezone": "Asia/Shanghai"},
        {"name": "billing_check", "time": "08:00",
         "timezone": "Asia/Shanghai"},
        {"name": "gfw_check", "first": 60},
        {"name": "inbox_check", "interval": 60, "first": 60},
    ]


def bot_constants(inp):
    return {"ok": True, "monitor_interval": 600, "monitor_minutes": 10,
            "daily_time": "08:00", "ssl_time": "08:30",
            "billing_time": "08:00", "timezone": "Asia/Shanghai",
            "log_level": "INFO", "bootstrap": "sys.path root",
            "commands": BOT_COMMANDS, "command_count": 17, "jobs": jobs()}


def setup_logging(inp):
    log_file = ss(inp.get("log_file")) or "mbot.log"
    level = ss(inp.get("level")).strip().upper()
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        level = "INFO"
    return {"ok": True,
            "calls": ["ensure_dir:700", "basic_config", "set_level:httpx",
                      "set_level:telegram"],
            "log_file": log_file, "level": level,
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
            "encoding": "utf-8", "handlers": ["file", "stdout"],
            "quiet_loggers": {"httpx": "WARNING", "telegram": "WARNING"}}


def post_init(inp):
    cmds = inp.get("commands")
    names = []
    if isinstance(cmds, list) and cmds:
        for c in cmds:
            if isinstance(c, dict):
                names.append(ss(c.get("command")))
            else:
                names.append(ss(c))
    else:
        names = list(BOT_COMMANDS)
    logs = [f"已设置 {len(names)} 个命令"]
    if truthy(inp.get("warm_error")) or stage(inp) == "warm":
        logs.append("预热 profile 区域失败: " + err_text(inp, "warm failed"))
    return {"ok": True,
            "calls": ["set_my_commands", "create_task:warm_profile_regions"],
            "commands": names, "count": len(names), "logs": logs}


def build_application(inp):
    allowed = lst(inp.get("allowed"))
    if not allowed:
        return {"ok": False, "error_kind": "runtime",
                "error": "管理员白名单为空，拒绝启动",
                "calls": [], "logs": []}
    job_queue = inp.get("job_queue", True)
    logs = []
    job_list = jobs()
    if not truthy(job_queue):
        logs.append("job_queue 缺失，定时任务未注册")
        job_list = []
    return {"ok": True,
            "calls": ["builder", "post_init", "add_handlers", "add_jobs"],
            "token_present": truthy(inp.get("token_present")),
            "concurrent_updates": 4, "allowed": allowed,
            "commands": BOT_COMMANDS, "command_count": 17,
            "callback_patterns": CALLBACK_PATTERNS,
            "callback_count": len(CALLBACK_PATTERNS),
            "text_handlers": [
                {"group": 0, "handler": "handlers_extra"},
                {"group": 1, "handler": "bind_domain"},
                {"group": 2, "handler": "handlers_client"},
                {"group": 3, "handler": "handlers_menu.oci"}],
            "document_handlers": ["handlers_client", "boot", "handlers_menu.oci"],
            "unknown_command": True, "error_handler": True,
            "jobs": job_list, "logs": logs}


def check_proxy(inp):
    if stage(inp) or truthy(inp.get("error")):
        return {"ok": True, "value": True, "proxy": None,
                "logs": ["代理校验失败，继续直连: " +
                         err_text(inp, "proxy invalid")],
                "calls": ["validate_proxy"]}
    r = inp.get("result")
    proxy = ss(r).strip() if isinstance(r, str) else ""
    return {"ok": True, "value": proxy or None, "proxy": proxy or None,
            "logs": [], "calls": ["validate_proxy"]}


def bot_main(inp):
    allowed = lst(inp.get("allowed"))
    st = stage(inp)
    logs, calls = ["setup_logging", "bootstrap"], ["setup_logging", "bootstrap"]
    if st == "guard":
        logs.append("启动守护检查失败: " + err_text(inp, "guard failed"))
    calls.append("check_proxy")
    if not allowed:
        return {"ok": False, "error_kind": "runtime",
                "error": "管理员白名单为空，拒绝启动",
                "calls": calls, "logs": logs}
    calls.append("build_application")
    if st == "cleanup":
        logs.append("清理旧状态失败: " + err_text(inp, "cleanup failed"))
    calls.append("cleanup")
    if st == "audit":
        logs.append("审计初始化失败: " + err_text(inp, "audit failed"))
    calls += ["audit", "resume_tasks"]
    allowed_sorted = sorted(allowed, key=lambda x: (num(x) is None,
                                                    num(x) or 0, ss(x)))
    logs.append("管理员白名单: " + ",".join(ss(x) for x in allowed_sorted))
    calls.append("run_polling")
    return {"ok": True, "calls": calls, "logs": logs,
            "allowed": allowed_sorted,
            "allowed_updates": ["message", "callback_query"]}


def client_ops_constants(inp):
    return {"ok": True, "services": SERVICES, "panel_port": 9527,
            "timeouts": {"service": 60, "git": 120, "pip": 300,
                         "ssh": 30, "ufw": 30},
            "pinned_tag": PINNED_TAG, "pinned_commit_env": "MBOT_PINNED_COMMIT",
            "pip_version": PIP_PIN, "ssh_user": "root",
            "known_states": KNOWN_STATES, "env_keys": ENV_KEYS}


def subprocess_env(inp):
    env = dct(inp.get("env"))
    out = {}
    for k in ENV_KEYS:
        v = env.get(k)
        if truthy(v):
            out[k] = ss(v)
    out.setdefault("PATH", DEFAULT_PATH)
    home = ss(inp.get("home")).strip() or ss(env.get("HOME")).strip() \
        or "/root"
    out["HOME"] = out.get("HOME") or home
    out.setdefault("LANG", "C.UTF-8")
    return {"ok": True, "env": out, "keys": [k for k in ENV_KEYS if k in out]}


def run_command_spec(inp):
    cmd = [ss(x) for x in lst(inp.get("cmd"))]
    timeout = num(inp.get("timeout"))
    st = stage(inp)
    base = {"cmd": cmd, "capture_output": True, "text": True,
            "env": "subprocess_env",
            "timeout": num_json(timeout) if timeout is not None else None}
    if st in ("file_not_found", "os"):
        return {"ok": False, "error_kind": "file_not_found",
                "error": err_text(inp, "command not found"), **base}
    if st == "timeout":
        return {"ok": False, "error_kind": "timeout",
                "error": err_text(inp, "command timed out"), **base}
    r = result_of(inp)
    return {"ok": True, "returncode": rc_of(r),
            "stdout": ss(r.get("stdout")), "stderr": ss(r.get("stderr")),
            **base}


def pip_install(inp):
    args = [ss(x) for x in lst(inp.get("args"))]
    label = ss(inp.get("label")) or "pip"
    exe = ss(inp.get("executable")) or "python3"
    cmd = [exe, "-m", "pip", "install"] + args
    st = stage(inp)
    if st == "timeout":
        return {"ok": False, "error_kind": "timeout", "cmd": cmd,
                "timeout": 300, "error": f"{label} 超时"}
    if st in ("os", "file_not_found"):
        return {"ok": False, "error_kind": "os", "cmd": cmd, "timeout": 300,
                "error": "无法运行 pip: " + err_text(inp, "pip missing")}
    r = result_of(inp)
    if rc_of(r) != 0:
        return {"ok": False, "error_kind": "runtime", "cmd": cmd,
                "timeout": 300, "returncode": rc_of(r),
                "error": detail_of(r) or f"{label} 失败"}
    return {"ok": True, "cmd": cmd, "timeout": 300, "returncode": 0,
            "error": None}


def service_name(inp):
    s = ss(inp.get("service"))
    return s if s in SERVICES else None


def service_status(inp):
    s = service_name(inp)
    if s is None:
        return {"ok": False, "error_kind": "value",
                "error": f"未知服务: {ss(inp.get('service'))}",
                "state": "unknown"}
    cmd = ["systemctl", "is-active", SERVICES[s]]
    if stage(inp):
        return {"ok": True, "service": s, "unit": SERVICES[s], "cmd": cmd,
                "timeout": 60, "state": "unknown"}
    state = ss(result_of(inp).get("stdout")).strip()
    if state not in KNOWN_STATES:
        state = "unknown"
    return {"ok": True, "service": s, "unit": SERVICES[s], "cmd": cmd,
            "timeout": 60, "state": state}


def restart_service(inp):
    s = service_name(inp)
    if s is None:
        return {"ok": False, "error_kind": "value",
                "error": f"未知服务: {ss(inp.get('service'))}"}
    cmd = ["systemctl", "restart"]
    if s == "bot":
        cmd.append("--no-block")
    cmd.append(SERVICES[s])
    st = stage(inp)
    if st in ("timeout", "os", "file_not_found"):
        return {"ok": False, "error_kind": "runtime", "service": s,
                "cmd": cmd, "timeout": 60,
                "error": err_text(inp, "restart failed")}
    r = result_of(inp)
    if rc_of(r) != 0:
        return {"ok": False, "error_kind": "runtime", "service": s,
                "cmd": cmd, "timeout": 60, "returncode": rc_of(r),
                "error": detail_of(r) or "重启失败"}
    return {"ok": True, "service": s, "cmd": cmd, "timeout": 60,
            "value": None, "error": None}


def is_git_repo(inp):
    path = ss(inp.get("path")) or "."
    cmd = ["git", "-C", path, "rev-parse", "--is-inside-work-tree"]
    if stage(inp):
        return {"ok": True, "path": path, "cmd": cmd, "timeout": 120,
                "value": False}
    r = result_of(inp)
    return {"ok": True, "path": path, "cmd": cmd, "timeout": 120,
            "value": rc_of(r) == 0 and
            ss(r.get("stdout")).strip() == "true"}


def git_rev_parse(inp):
    path = ss(inp.get("path")) or "."
    args = [ss(x) for x in lst(inp.get("args"))]
    cmd = ["git", "-C", path, "rev-parse"] + args
    if stage(inp):
        return {"ok": True, "path": path, "cmd": cmd, "timeout": 120,
                "value": None}
    r = result_of(inp)
    if rc_of(r) != 0:
        return {"ok": True, "path": path, "cmd": cmd, "timeout": 120,
                "value": None}
    return {"ok": True, "path": path, "cmd": cmd, "timeout": 120,
            "value": ss(r.get("stdout")).strip() or None}


def verify_pinned_release(inp):
    path = ss(inp.get("path")) or "."
    tag = ss(inp.get("tag")).strip() or PINNED_TAG
    commit = ss(inp.get("commit")).strip()
    head = ss(inp.get("head")).strip()
    tag_head = ss(inp.get("tag_head")).strip()
    logs = []
    if not head or not tag_head or head != tag_head:
        return {"ok": False, "error_kind": "runtime", "path": path,
                "tag": tag,
                "error": "当前提交与固定版本标签不一致，拒绝升级",
                "logs": logs}
    if commit and (tag_head != commit or head != commit):
        return {"ok": False, "error_kind": "runtime", "path": path,
                "tag": tag, "error": "固定提交校验失败，拒绝升级",
                "logs": logs}
    tv = inp.get("tag_verify")
    tv_bad = stage(inp) == "tag_verify" or \
        (isinstance(tv, dict) and rc_of(tv) != 0) or tv is False
    if tv_bad:
        logs.append("标签签名校验失败（继续）: " +
                    err_text(inp, "tag verify failed"))
    return {"ok": True, "path": path, "tag": tag, "value": tag_head,
            "logs": logs,
            "calls": ["git rev-parse HEAD", f"git rev-parse {tag}^{{commit}}",
                      f"git tag -v {tag}"]}


def stage_result(inp, name):
    sr = dct(inp.get("stage_results"))
    v = sr.get(name)
    return v if isinstance(v, dict) else {}


def upgrade_client(inp):
    path = ss(inp.get("path")) or "."
    tag = ss(inp.get("tag")).strip() or PINNED_TAG
    commit = ss(inp.get("commit")).strip()
    calls, logs = [], []

    def fail(kind, error):
        return {"ok": False, "error_kind": kind, "path": path, "tag": tag,
                "error": error, "calls": calls, "logs": logs}

    if inp.get("is_git") is False or stage(inp) == "not_git":
        return fail("value", "不是 git 仓库，无法自动升级")
    for name, label in (("fetch", "拉取代码"), ("checkout", "切换版本")):
        r = stage_result(inp, name)
        st = ss(r.get("error_stage")) or (stage(inp) if name == "fetch"
                                          and stage(inp) in
                                          ("timeout", "os") else "")
        calls.append(f"git {name}")
        if st == "timeout":
            return fail("timeout", f"{label}超时")
        if st in ("os", "file_not_found"):
            return fail("os", f"{label}失败: " +
                        (ss(r.get("error")) or "git missing"))
        if rc_of(r) != 0:
            return fail("runtime", detail_of(r) or f"{label}失败")
        if name == "fetch":
            tag_head = ss(r.get("tag_head") or inp.get("tag_head")).strip()
            if not tag_head:
                return fail("runtime", f"找不到固定版本标签 {tag}，拒绝升级")
            if commit and tag_head != commit:
                return fail("runtime", "固定提交校验失败，拒绝升级")
            calls.append(f"git checkout {tag}")
    calls.append("verify_pinned_release")
    lock = inp.get("lock_content")
    if lock is None:
        lock = stage_result(inp, "lock").get("content")
    if not isinstance(lock, str) or not lock:
        return fail("runtime", "缺少 requirements.lock，拒绝升级")
    if not re.search(r"^pip==26\.3[ \t]", lock, re.M):
        return fail("runtime", "requirements.lock 未固定 pip==26.3，拒绝升级")
    calls += ["pip install --require-hashes -r requirements.lock",
              "pip install --require-hashes -r requirements.txt",
              "restart_service web", "restart_service bot"]
    return {"ok": True, "path": path, "tag": tag, "calls": calls,
            "logs": logs, "text": f"✅ 已升级到 {tag}"}


def ufw_allow_port(inp):
    port_n = num(inp.get("port"))
    if port_n is None or port_n != int(port_n) or \
            not (1 <= int(port_n) <= 65535):
        return {"ok": False, "error_kind": "value",
                "error": f"端口不合法: {ss(inp.get('port'))}"}
    port = int(port_n)
    host = ss(inp.get("host")).strip()
    user = ss(inp.get("user")).strip() or "root"
    results = lst(inp.get("results"))
    if not host:
        r = results[0] if results and isinstance(results[0], dict) else {}
        st = ss(r.get("error_stage")) or stage(inp)
        cmd = ["ufw", "allow", f"{port}/tcp"]
        if st == "timeout":
            return {"ok": False, "error_kind": "timeout", "cmd": cmd,
                    "timeout": 30, "error": "本机 ufw 执行超时"}
        if st in ("os", "file_not_found"):
            return {"ok": False, "error_kind": "os", "cmd": cmd,
                    "timeout": 30,
                    "error": "无法运行 ufw: " +
                    (ss(r.get("error")) or err_text(inp, "ufw missing"))}
        if rc_of(r) != 0:
            return {"ok": False, "error_kind": "runtime", "cmd": cmd,
                    "timeout": 30, "returncode": rc_of(r),
                    "error": detail_of(r) or "ufw 执行失败"}
        return {"ok": True, "cmd": cmd, "timeout": 30, "port": port,
                "via": "local", "text": f"✅ 已放行 {port}/tcp"}
    ports = []
    for cand in (inp.get("recorded_port", inp.get("ssh_port")),
                 inp.get("default_port", 16789), 22):
        n = num(cand)
        if n is not None and n == int(n) and 1 <= int(n) <= 65535 and \
                int(n) not in ports:
            ports.append(int(n))
    attempts = []
    for i, sp in enumerate(ports):
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
               "-p", str(sp), f"{user}@{host}",
               f"ufw allow {port}/tcp"]
        attempts.append({"ssh_port": sp, "cmd": cmd})
        r = results[i] if i < len(results) and \
            isinstance(results[i], dict) else {}
        st = ss(r.get("error_stage"))
        if st == "timeout" or rc_of(r) == 255:
            continue
        if st in ("os", "file_not_found"):
            return {"ok": False, "error_kind": "runtime", "port": port,
                    "attempts": attempts,
                    "error": ss(r.get("error")) or "无法运行 ssh"}
        if rc_of(r) != 0:
            return {"ok": False, "error_kind": "runtime", "port": port,
                    "attempts": attempts, "returncode": rc_of(r),
                    "error": detail_of(r) or "ufw 执行失败"}
        return {"ok": True, "port": port, "via": "ssh", "ssh_port": sp,
                "attempts": attempts, "text": f"✅ 已放行 {port}/tcp"}
    return {"ok": False, "error_kind": "runtime", "port": port,
            "attempts": attempts,
            "error": "SSH 连接失败，未能放行端口"}


OPS = {
    "bot_constants": bot_constants,
    "setup_logging": setup_logging,
    "post_init": post_init,
    "build_application": build_application,
    "check_proxy": check_proxy,
    "bot_main": bot_main,
    "client_ops_constants": client_ops_constants,
    "subprocess_env": subprocess_env,
    "run_command_spec": run_command_spec,
    "pip_install": pip_install,
    "service_status": service_status,
    "restart_service": restart_service,
    "is_git_repo": is_git_repo,
    "git_rev_parse": git_rev_parse,
    "verify_pinned_release": verify_pinned_release,
    "upgrade_client": upgrade_client,
    "ufw_allow_port": ufw_allow_port,
}
