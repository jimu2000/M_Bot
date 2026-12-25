"""batch49 pure spec: web/ssh group2 (VERSION 3.42). Synthetic host/IP/OCID.

Password presence only, never a password value. Pure logic: time is an
input, no network/file/env/clock. Ambiguities noted in SPEC.md.
"""
import copy
import re


def _s(v):
    if isinstance(v, str):
        return v
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e16:
        return f"{v:.1f}"
    return str(v)


def _num(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    return None


def _num0(v):
    n = _num(v)
    return n if n is not None else 0


def _int_approx(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip().replace("_", ""))
        except ValueError:
            return None
    return None


def _bytes(v):
    if isinstance(v, list):
        return bytes((int(x) & 0xFF) if _num(x) is not None else 0 for x in v)
    return b""


def _splitlines_keepends(text):
    if not isinstance(text, str):
        text = _s(text) if text is not None else ""
    return text.splitlines(True)


def normalize_fingerprint(fp):
    if fp is None:
        return ""
    s = _s(fp).strip()
    if s.lower().startswith("sha256:"):
        s = s[len("sha256:"):]
    return s.replace(":", "").replace(" ", "").lower()


def fingerprints_match(a, b):
    return bool(a and b and normalize_fingerprint(a) == normalize_fingerprint(b))


def classify_mismatch():
    return [
        {"code": "reinstall",
         "zh": "主机刚重装 / DD / 换系统，主机密钥重新生成了",
         "en": "Host was reinstalled / DD / OS replaced, host key was regenerated"},
        {"code": "ip_reused",
         "zh": "公网 IP 被回收重分，连到了另一台主机",
         "en": "Public IP was recycled and reassigned to another host"},
        {"code": "mitm",
         "zh": "中间人拦截，正在冒充这台主机",
         "en": "Man-in-the-middle intercepting and impersonating this host"},
    ]


# --- part 1 ---------------------------------------------------------------

def connect_kwargs(host, port, username, key_path, key_exists,
                   password_present):
    if key_path and not key_exists:
        return [False, f"密钥文件不存在：{_s(key_path)}"]
    kwargs = {"hostname": host, "port": port, "username": username,
              "timeout": 10, "banner_timeout": 10}
    if key_path:
        kwargs["key_filename"] = key_path
        kwargs["look_for_keys"] = False
    elif password_present:
        kwargs["password_present"] = True
        kwargs["look_for_keys"] = False
        kwargs["allow_agent"] = False
    return [True, kwargs]


def bad_host_key_decision(got_fp, pinned_fp, expected_fp, console):
    if not got_fp:
        return ["rethrow"]
    if not console and fingerprints_match(got_fp, pinned_fp):
        return ["auto_replace_retry"]
    return ["pending", "changed", expected_fp,
            None if console else classify_mismatch()]


def console_banner():
    return ("已连接到实例串行控制台\n"
            "（实例的串口输出将显示在这里，登录提示出现后输入 root 及密码登录）")


def fetch_sysinfo_text(raw, is_bytes, failed):
    if failed:
        return ""
    if is_bytes:
        return _bytes(raw).decode("utf-8", "replace")
    return _s(raw)


def send_decision(channel_present, data):
    if not channel_present:
        return [False, "SSH 会话未连接"]
    if isinstance(data, list):
        return [True, len(_bytes(data))]
    return [True, len(_s(data).encode("utf-8", "replace"))]


def recv_decision(channel_present, ready, data_len, error):
    if not channel_present or not ready or error:
        return ""
    return data_len


def session_is_active(active, channel_present, closed, transport_present,
                      transport_active, proxy_present, proxy_active):
    if not active or not channel_present or closed:
        return False
    if transport_present and not transport_active:
        return False
    if proxy_present and not proxy_active:
        return False
    return True


def manager_capacity(count):
    if _num0(count) >= 20:
        return [False, "SSH 会话已满（20 个），请先关闭一些"]
    return [True]


def session_record(kind, host, port, username, host_id, creator, banner, now):
    return {"session": True, "host": host, "port": port,
            "username": username, "host_id": host_id, "creator": creator,
            "kind": kind, "created_at": now, "last_active": now,
            "output_buffer": _splitlines_keepends(banner)[-1000:],
            "ws_connected": False, "disconnected_at": None,
            "sftp": None, "sftp_home": None}


def console_reuse_decision(entries, instance_id, creator):
    drops = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        if e.get("kind") != "console" or e.get("host_id") != instance_id:
            continue
        if e.get("active"):
            owned = (not e.get("creator")) or e.get("creator") == creator
            if not owned:
                return [False, 403, "该实例的串行控制台正被另一用户使用",
                        drops]
            return ["reuse", e.get("sid"), drops]
        drops.append(e.get("sid"))
    return ["create", drops]


def list_sessions(entries, username):
    items = [e for e in entries if isinstance(e, dict)] \
        if isinstance(entries, list) else []
    items = sorted(items, key=lambda e: _num0(e.get("created_at")))
    out = []
    for e in items:
        if username is not None:
            owned = (not e.get("creator")) or e.get("creator") == username
            if not owned:
                continue
        out.append({"session_id": e.get("sid"), "host": e.get("host"),
                    "port": e.get("port"), "username": e.get("username"),
                    "host_id": e.get("host_id"),
                    "kind": e.get("kind") or "ssh",
                    "created_at": e.get("created_iso"),
                    "last_active": e.get("last_iso"),
                    "active": bool(e.get("active")),
                    "ws_connected": bool(e.get("ws_connected"))})
    return out


def cleanup_idle(entries, now):
    victims = []
    now = _num0(now)
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        idle = (now - _num0(e.get("last_active"))) / 60
        if idle > 30:
            victims.append(e.get("sid"))
        elif not e.get("ws_connected") and \
                e.get("disconnected_at") is not None:
            grace = (now - _num0(e.get("disconnected_at"))) / 60
            if grace > 5:
                victims.append(e.get("sid"))
            elif not e.get("active"):
                victims.append(e.get("sid"))
        elif not e.get("active"):
            victims.append(e.get("sid"))
    return victims


def append_output(buffer, text):
    buf = list(buffer) if isinstance(buffer, list) else []
    buf.extend(_splitlines_keepends(text))
    return buf[-1000:]


def output_snapshot(buffer, exists):
    if not exists:
        return None
    return "".join(_s(x) for x in buffer) if isinstance(buffer, list) else ""


# --- part 2 ---------------------------------------------------------------

def ticket_response(username, ticket):
    return {"ok": True, "ticket": ticket, "expires_in": 60,
            "username": username or ""}


def confirm_request(host, port, fp, confirmed):
    if not host or not fp:
        return [False, 400, "host 与 fingerprint 必填"]
    if not confirmed:
        return [False, 404,
                "待确认的主机密钥不存在、已过期或指纹不符，请重新连接一次再确认"]
    return [True, {"host": host, "port": port or 22, "fingerprint": fp}]


def expected_request(host, port, fp, source, instance):
    if not host or not fp:
        return [False, 400, "host 与 fingerprint 必填"]
    return [True, {"host": host, "port": port or 22, "fingerprint": fp,
                   "source": source or "manual", "instance": instance}]


def expected_list(data):
    if not isinstance(data, dict):
        return []
    vals = [v for v in data.values() if isinstance(v, dict)]
    return sorted(vals, key=lambda v: (_s(v.get("host") or ""),
                                       _num0(v.get("port"))))


def host_key_response(kind, host, port, fp, key_type, expected, reasons,
                      sanitized):
    changed = kind == "changed"
    content = {"ok": False, "error": sanitized,
               "code": "host_key_changed" if changed else "host_key_unknown",
               "host": host, "port": port, "fingerprint": fp,
               "key_type": key_type}
    if changed:
        content["expected_fingerprint"] = expected
        content["reasons"] = reasons if reasons else classify_mismatch()
    return {"status": 409, "content": content}


def connect_request(body, record, blocked, reason):
    body = body if isinstance(body, dict) else {}
    record = record if isinstance(record, dict) else None
    host_id = body.get("host_id")
    if host_id and record is None:
        return [False, 404, f"主机不存在：{_s(host_id)}"]
    host = body.get("host") or (record.get("host") if record else None)
    if body.get("username"):
        username = body.get("username")
    elif record is not None:
        username = record.get("username")
    else:
        username = "root"
    port = body.get("port") or (record.get("port") if record else None) or 22
    key_path = body.get("key_path") or \
        (record.get("key_path") if record else None)
    if not host or not username:
        return [False, 400, "host 与 username 必填（或提供 host_id）"]
    if body.get("host") and blocked:
        return [False, 400, f"主机被拒绝：{_s(reason)}"]
    return [True, {"host": host, "username": username, "port": port or 22,
                   "key_path": key_path, "host_id": host_id}]


def connect_error(kind, sanitized):
    if kind == "FileNotFound":
        return [400, f"密钥文件不存在：{_s(sanitized)}"]
    if kind == "Auth":
        return [401, "SSH 认证失败：用户名或密码/密钥不正确"]
    return [502, f"SSH 连接失败：{_s(sanitized)}"]


def instance_password_decision(fixed_present, stored_present):
    if fixed_present or stored_present:
        return [True]
    return [False, 400,
            "未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有"
            "保存的 root 密码，无法自动登录；请在连接表单里手动输入密码"]


def instance_attempts(results, recorded_port):
    auth_failed = False
    last = None
    for r in results if isinstance(results, list) else []:
        if not isinstance(r, dict):
            continue
        outcome = r.get("outcome")
        if outcome == "host_key":
            return [409, "host_key", r.get("port")]
        if outcome == "auth":
            auth_failed = True
            last = "SSH 认证失败：root 密码不正确"
        elif outcome == "ssh_error":
            last = f"SSH 连接失败：{_s(r.get('error'))}"
        elif outcome == "success":
            return [True, r.get("port"), recorded_port != r.get("port")]
    if auth_failed:
        status, msg = 401, last or "SSH 认证失败"
    else:
        status, msg = 502, last or "SSH 连接失败"
    if recorded_port is None:
        msg += ("；未记录 SSH 端口（已试公开默认端口与 22），若该机改过"
                "自定义端口，请在实例详情设置 SSH 端口后重试")
    return [status, msg]


_HOST_RE = re.compile(r"^instance-console\.[a-z0-9-]+\.oci\.oraclecloud\.com$")
_OCID_RE = re.compile(r"ocid1\.instance\.oc1\.(?:[a-z0-9-]+\.)?[a-z0-9]+")


def parse_console_command(text):
    if not isinstance(text, str) or not text.strip():
        return [False, "串行控制台连接命令为空"]
    inner = text
    m = re.search(r"ProxyCommand='([^']*)'", text)
    if m:
        inner = m.group(1)
    pm = re.search(r"-p\s+(\d+)", inner)
    port = int(pm.group(1)) if pm else 443
    um = re.search(r"([^\s@]+)@([^\s@]+)", inner)
    if not um:
        return [False, f"无法解析串行控制台连接命令：{text[:80]}"]
    user, host = um.group(1), um.group(2)
    if not _HOST_RE.match(host):
        return [False, f"不是 OCI 串行控制台主机：{host}"]
    om = _OCID_RE.search(text)
    if not om:
        return [False, "串行控制台连接命令里没有实例 OCID，无法直连；"
                       "请用控制台弹窗里新获取的连接命令重试"]
    return [True, {"user": user, "host": host, "port": port,
                   "instance_id": om.group(0)}]


def console_key_path(env_value, home, exists):
    pub = env_value or f"{_s(home)}/.ssh/id_rsa.pub"
    private = pub[:-4] if isinstance(pub, str) and pub.endswith(".pub") \
        else pub
    return private if exists else None


def console_key_candidates(resolved, home, existing):
    cands = []
    if resolved:
        cands.append(resolved)
    cands.append(f"{_s(home)}/.ssh/id_ed25519")
    cands.append(f"{_s(home)}/.ssh/id_rsa")
    seen, out = set(), []
    existing = existing if isinstance(existing, list) else []
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        if c in existing:
            out.append(c)
    return out


def console_error(kind, sanitized):
    if kind == "parse":
        return [400, f"连接串无效：{_s(sanitized)}"]
    if kind == "auth":
        return [401, "串行控制台认证失败：服务端没有注册连接时那把 RSA "
                     "密钥对应的私钥（MBOT_CONSOLE_SSH_KEY_FILE 或 "
                     "~/.ssh/id_ed25519），请检查后重试"]
    return [502, f"串行控制台连接失败：{_s(sanitized)}"]


def session_access(exists, owned, closed, output):
    if not exists:
        return [False, 404, "会话不存在"]
    if not owned:
        return [False, 403, "该会话属于其他用户"]
    if closed:
        return [False, 404, "会话不存在"]
    if output is None:
        return [False, 404, "会话不存在"]
    return [True]


def ws_decision(auth_present, origin_allowed, entry_exists, owned):
    if not auth_present:
        return 4401
    if not origin_allowed:
        return 4403
    if not entry_exists:
        return 4404
    if not owned:
        return 4403
    return "accept"


def ws_message_decision(msg):
    msg = msg if isinstance(msg, dict) else {}
    kind = msg.get("type")
    if kind == "input":
        if msg.get("data"):
            return ["send", msg.get("data")]
        return ["ignore"]
    if kind == "resize":
        cols = _int_approx(msg.get("cols")) \
            if msg.get("cols") is not None else 80
        rows = _int_approx(msg.get("rows")) \
            if msg.get("rows") is not None else 24
        if cols is None or rows is None:
            return ["ignore"]
        return ["resize", cols, rows]
    if kind == "ping":
        return ["pong"]
    return ["ignore"]


def ws_output_payload(data_b64):
    return {"type": "output", "data": data_b64}


def ws_closed_payload():
    return {"type": "closed", "reason": "SSH 会话已断开"}


OPS = {
    "connect_kwargs": lambda i: connect_kwargs(
        i.get("host"), i.get("port"), i.get("username"), i.get("key_path"),
        i.get("key_exists"), i.get("password_present")),
    "bad_host_key_decision": lambda i: bad_host_key_decision(
        i.get("got_fp"), i.get("pinned_fp"), i.get("expected_fp"),
        i.get("console")),
    "console_banner": lambda i: console_banner(),
    "fetch_sysinfo_text": lambda i: fetch_sysinfo_text(
        i.get("raw"), i.get("is_bytes"), i.get("failed")),
    "send_decision": lambda i: send_decision(
        i.get("channel_present"), i.get("data")),
    "recv_decision": lambda i: recv_decision(
        i.get("channel_present"), i.get("ready"), i.get("data_len"),
        i.get("error")),
    "session_is_active": lambda i: session_is_active(
        i.get("active"), i.get("channel_present"), i.get("closed"),
        i.get("transport_present"), i.get("transport_active"),
        i.get("proxy_present"), i.get("proxy_active")),
    "manager_capacity": lambda i: manager_capacity(i.get("count")),
    "session_record": lambda i: session_record(
        i.get("kind"), i.get("host"), i.get("port"), i.get("username"),
        i.get("host_id"), i.get("creator"), i.get("banner"), i.get("now")),
    "console_reuse_decision": lambda i: console_reuse_decision(
        i.get("entries"), i.get("instance_id"), i.get("creator")),
    "list_sessions": lambda i: list_sessions(
        i.get("entries"), i.get("username")),
    "cleanup_idle": lambda i: cleanup_idle(i.get("entries"), i.get("now")),
    "append_output": lambda i: append_output(i.get("buffer"), i.get("text")),
    "output_snapshot": lambda i: output_snapshot(
        i.get("buffer"), i.get("exists")),
    "ticket_response": lambda i: ticket_response(
        i.get("username"), i.get("ticket")),
    "confirm_request": lambda i: confirm_request(
        i.get("host"), i.get("port"), i.get("fp"), i.get("confirmed")),
    "expected_request": lambda i: expected_request(
        i.get("host"), i.get("port"), i.get("fp"), i.get("source"),
        i.get("instance")),
    "expected_list": lambda i: expected_list(i.get("data")),
    "host_key_response": lambda i: host_key_response(
        i.get("kind"), i.get("host"), i.get("port"), i.get("fp"),
        i.get("key_type"), i.get("expected"), i.get("reasons"),
        i.get("sanitized")),
    "connect_request": lambda i: connect_request(
        i.get("body"), i.get("record"), i.get("blocked"), i.get("reason")),
    "connect_error": lambda i: connect_error(
        i.get("kind"), i.get("sanitized")),
    "instance_password_decision": lambda i: instance_password_decision(
        i.get("fixed_present"), i.get("stored_present")),
    "instance_attempts": lambda i: instance_attempts(
        i.get("results"), i.get("recorded_port")),
    "parse_console_command": lambda i: parse_console_command(i.get("text")),
    "console_key_path": lambda i: console_key_path(
        i.get("env_value"), i.get("home"), i.get("exists")),
    "console_key_candidates": lambda i: console_key_candidates(
        i.get("resolved"), i.get("home"), i.get("existing")),
    "console_error": lambda i: console_error(
        i.get("kind"), i.get("sanitized")),
    "session_access": lambda i: session_access(
        i.get("exists"), i.get("owned"), i.get("closed"), i.get("output")),
    "ws_decision": lambda i: ws_decision(
        i.get("auth_present"), i.get("origin_allowed"),
        i.get("entry_exists"), i.get("owned")),
    "ws_message_decision": lambda i: ws_message_decision(i.get("msg")),
    "ws_output_payload": lambda i: ws_output_payload(i.get("data_b64")),
    "ws_closed_payload": lambda i: ws_closed_payload(),
}


def dispatch(op, inp):
    return copy.deepcopy(OPS[op](inp if isinstance(inp, dict) else {}))
