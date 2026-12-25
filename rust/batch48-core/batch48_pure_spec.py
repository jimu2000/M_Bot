"""batch48 pure spec: web/ssh group1 (VERSION 3.42). Synthetic host/fp.

Mirror of leader spec; ambiguities noted in SPEC.md. Pure logic only:
time/random/bytes are inputs, no network/file/env/clock.
"""
import base64
import copy
import hashlib
from urllib.parse import urlparse

ART = "\n".join([
    r"__  __           ____     ___    _____",
    r"|  \/  |         | __ )   / _ \  |_   _|",
    r"| |\/| |         |  _ \  | | | |   | |",
    r"| |  | |         | |_) | | |_| |   | |",
    r"|_|  |_|  _____  |____/   \___/    |_|",
])


def _s(v):
    """Python str() approximation shared with Rust side."""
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


def build_banner(sysinfo):
    lines = ["", "\x1b[1;36m" + ART.strip("\n") + "\x1b[0m",
             "\x1b[1;35mM_Bot · Web SSH\x1b[0m", ""]
    info = []
    if isinstance(sysinfo, str):
        info = [ln.strip() for ln in sysinfo.splitlines() if ln.strip()]
    if info:
        for i, ln in enumerate(info):
            if i == 0:
                lines.append("\x1b[33m" + ln + "\x1b[0m")
            elif i == 1:
                lines.append("\x1b[32m" + ln + "\x1b[0m")
            else:
                lines.append(ln)
    else:
        lines.append("(系统信息获取失败)")
    lines.append("")
    return "\n".join(lines) + "\n"


def session_username(session):
    if session is None:
        return None
    if isinstance(session, str):
        return session
    if isinstance(session, dict):
        return session.get("username")
    return None


def session_owned(entry, username):
    if not isinstance(entry, dict):
        return False
    creator = entry.get("creator")
    if not creator:
        return True
    return creator == username


def ws_origin_allowed(origin, netloc):
    if not isinstance(origin, str) or not origin.strip():
        return True
    try:
        return urlparse(origin.strip()).netloc == netloc
    except Exception:
        return False


def require_auth_decision(session):
    if session is None:
        return [False, 401, "未登录"]
    return [True, session]


def _tickets(tickets):
    return copy.deepcopy(tickets) if isinstance(tickets, dict) else {}


def ticket_create(tickets, ticket, username, now):
    out = _tickets(tickets)
    now_n = _num(now)
    now_v = now_n if now_n is not None else 0
    for k in list(out):
        rec = out[k]
        exp = _num(rec.get("expires")) if isinstance(rec, dict) else None
        if exp is not None and exp <= now_v:
            del out[k]
    out[_s(ticket)] = {"username": username, "expires": now_v + 60}
    return [out, ticket]


def ticket_consume(tickets, ticket, now):
    out = _tickets(tickets)
    if not ticket:
        return [None, out]
    rec = out.pop(_s(ticket), None)
    if not isinstance(rec, dict):
        return [None, out]
    now_n = _num(now)
    now_v = now_n if now_n is not None else 0
    exp = _num(rec.get("expires"))
    if exp is None or exp <= now_v:
        return [None, out]
    return [rec.get("username"), out]


def ws_auth_decision(cookie_session, protocols, sessions, tickets, now):
    if cookie_session:
        return [cookie_session, None, _tickets(tickets)]
    offered = []
    if isinstance(protocols, str):
        offered = [p.strip() for p in protocols.split(",") if p.strip()]
    sess = sessions if isinstance(sessions, dict) else {}
    for proto in offered:
        if proto in sess:
            return [sess[proto], proto, _tickets(tickets)]
    cur = _tickets(tickets)
    for proto in offered:
        if proto.startswith("mbot-ticket-"):
            user, cur = ticket_consume(cur, proto[len("mbot-ticket-"):], now)
            if user:
                return [user, proto, cur]
    return [None, None, cur]


def host_key_error_message(kind, host, port, fp, key_type):
    if kind == "changed":
        return (f"主机密钥已变更：{_s(host)}:{_s(port)}"
                f"（{_s(key_type)} {_s(fp)}），请核对后确认是否替换")
    return (f"未知主机密钥：{_s(host)}:{_s(port)}"
            f"（{_s(key_type)} {_s(fp)}），请核对指纹后确认")


def _bytes(v):
    if not isinstance(v, list):
        return b""
    return bytes((int(x) & 0xFF) if isinstance(x, (int, float)) and not isinstance(x, bool)
                 else (1 if x is True else 0) for x in v)


def host_key_fingerprints(raw_bytes, md5_bytes):
    digest = hashlib.sha256(_bytes(raw_bytes)).digest()
    sha = "SHA256:" + base64.b64encode(digest).decode().rstrip("=")
    md5 = ":".join(f"{b:02x}" for b in _bytes(md5_bytes))
    return {"sha256": sha, "md5": md5}


def pending_filter(data, now):
    if not isinstance(data, dict):
        return {}
    now_n = _num(now)
    now_v = now_n if now_n is not None else 0
    out = {}
    for k, rec in data.items():
        if not isinstance(rec, dict):
            continue
        exp = rec.get("expires")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)):
            continue
        if exp > now_v:
            out[k] = copy.deepcopy(rec)
    return out


def pending_record(host, port, key_b64, key_type, fp, md5, now):
    now_n = _num(now)
    now_v = now_n if now_n is not None else 0
    key = f"{_s(host)}:{_s(port)}"
    return [key, {"host": host, "port": port, "key_b64": key_b64,
                  "key_type": key_type, "fingerprint": fp,
                  "md5_fingerprint": md5, "expires": now_v + 600}]


def pending_take(records, host, port, fp, rebuild_ok):
    out = copy.deepcopy(records) if isinstance(records, dict) else {}
    key = f"{_s(host)}:{_s(port)}"
    rec = out.get(key)
    if not isinstance(rec, dict) or rec.get("fingerprint") != fp:
        return [None, out]
    del out[key]
    if not rebuild_ok:
        return [None, out]
    return [rec, out]


def pending_list(records, now):
    if not isinstance(records, dict):
        return []
    now_n = _num(now)
    now_v = now_n if now_n is not None else 0
    out = []
    for k in sorted(records):
        rec = records[k]
        if not isinstance(rec, dict):
            continue
        exp = _num(rec.get("expires"))
        out.append({
            "host": rec.get("host"), "port": rec.get("port"),
            "key_type": rec.get("key_type"),
            "fingerprint": rec.get("fingerprint"),
            "md5_fingerprint": rec.get("md5_fingerprint"),
            "expires_in_seconds": int((exp if exp is not None else 0) - now_v),
        })
    return out


def normalize_fingerprint(fp):
    if fp is None:
        return ""
    s = _s(fp).strip()
    if s.lower().startswith("sha256:"):
        s = s[len("sha256:"):]
    return s.replace(":", "").replace(" ", "").lower()


def fingerprints_match(a, b):
    return bool(a) and bool(b) and normalize_fingerprint(a) == normalize_fingerprint(b)


def _int_approx(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        t = v.strip().replace("_", "")
        try:
            return int(t)
        except ValueError:
            return None
    return None


def expected_host_record(host, port, fp, source, instance, now):
    if not host or not fp:
        return [False, "host 与 fingerprint 必填"]
    return [True, {"host": host, "port": _int_approx(port),
                   "fingerprint": fp, "source": source or "manual",
                   "instance": instance, "created_at": now}]


def classify_mismatch(reinstalled):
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


def known_hosts_name(host, port):
    if _int_approx(port) == 22:
        return _s(host)
    return f"[{_s(host)}]:{_s(port)}"


def known_hosts_write(lines, name, key_type, key_b64, replace):
    cur = list(lines) if isinstance(lines, list) else []
    new_line = f"{_s(name)} {_s(key_type)} {_s(key_b64)}\n"
    hits = []
    for i, ln in enumerate(cur):
        if isinstance(ln, str) and ln.strip():
            parts = ln.strip().split()
            if parts and parts[0] == name:
                hits.append(i)
    if hits and not replace:
        return [False, cur]
    if hits:
        cur = [ln for i, ln in enumerate(cur) if i not in set(hits)]
    cur.append(new_line)
    return [True, cur]


def confirm_host_decision(taken, written, expected_fp, record_fp):
    if not taken:
        return [False]
    if not written:
        return [False]
    if expected_fp and not fingerprints_match(expected_fp, record_fp):
        return [True, "clear_expected"]
    return [True]


def gateway_host_decision(stored, actual_name, actual_b64, first_fp):
    entries = stored if isinstance(stored, list) else []
    for e in entries:
        if isinstance(e, dict) and e.get("name") == actual_name \
                and e.get("b64") == actual_b64:
            return ["pass"]
    if entries:
        return ["changed", first_fp]
    return ["unknown"]


def missing_host_decision(expected_fp, fp, auto_trust):
    if expected_fp:
        if fingerprints_match(expected_fp, fp):
            return ["auto_write"]
        return ["pending", "changed", "reasons"]
    if auto_trust:
        return ["auto_write"]
    return ["pending", "unknown"]


def hosts_parse(data, exists):
    if not exists:
        return []
    if isinstance(data, dict):
        hosts = data.get("hosts")
        return copy.deepcopy(hosts) if isinstance(hosts, list) else []
    if isinstance(data, list):
        return copy.deepcopy(data)
    return []


def get_host(hosts, host_id):
    if not isinstance(hosts, list):
        return None
    for rec in hosts:
        rid = rec.get("id") if isinstance(rec, dict) else None
        if _s(rid) == _s(host_id):
            return copy.deepcopy(rec)
    return None


def ssh_constants():
    return {"connect_timeout": 10, "banner_timeout": 10,
            "buffer_lines": 1000, "max_sessions": 20, "idle_minutes": 30,
            "grace_seconds": 5, "cleanup_interval": 60,
            "poll_interval": 0.02, "ticket_ttl": 60,
            "ticket_prefix": "mbot-ticket-", "pending_ttl": 600,
            "banner_command": "uname -a; uptime; df -h /; free -h",
            "cookie_name": "mbot_session"}


OPS = {
    "build_banner": lambda i: build_banner(i.get("sysinfo")),
    "session_username": lambda i: session_username(i.get("session")),
    "session_owned": lambda i: session_owned(i.get("entry"), i.get("username")),
    "ws_origin_allowed": lambda i: ws_origin_allowed(i.get("origin"), i.get("netloc")),
    "require_auth_decision": lambda i: require_auth_decision(i.get("session")),
    "ticket_create": lambda i: ticket_create(i.get("tickets"), i.get("ticket"),
                                             i.get("username"), i.get("now")),
    "ticket_consume": lambda i: ticket_consume(i.get("tickets"), i.get("ticket"),
                                               i.get("now")),
    "ws_auth_decision": lambda i: ws_auth_decision(
        i.get("cookie_session"), i.get("protocols"), i.get("sessions"),
        i.get("tickets"), i.get("now")),
    "host_key_error_message": lambda i: host_key_error_message(
        i.get("kind"), i.get("host"), i.get("port"), i.get("fp"),
        i.get("key_type")),
    "host_key_fingerprints": lambda i: host_key_fingerprints(
        i.get("raw_bytes"), i.get("md5_bytes")),
    "pending_filter": lambda i: pending_filter(i.get("data"), i.get("now")),
    "pending_record": lambda i: pending_record(
        i.get("host"), i.get("port"), i.get("key_b64"), i.get("key_type"),
        i.get("fp"), i.get("md5"), i.get("now")),
    "pending_take": lambda i: pending_take(
        i.get("records"), i.get("host"), i.get("port"), i.get("fp"),
        i.get("rebuild_ok")),
    "pending_list": lambda i: pending_list(i.get("records"), i.get("now")),
    "normalize_fingerprint": lambda i: normalize_fingerprint(i.get("fp")),
    "fingerprints_match": lambda i: fingerprints_match(i.get("a"), i.get("b")),
    "expected_host_record": lambda i: expected_host_record(
        i.get("host"), i.get("port"), i.get("fp"), i.get("source"),
        i.get("instance"), i.get("now")),
    "classify_mismatch": lambda i: classify_mismatch(i.get("reinstalled")),
    "known_hosts_name": lambda i: known_hosts_name(i.get("host"), i.get("port")),
    "known_hosts_write": lambda i: known_hosts_write(
        i.get("lines"), i.get("name"), i.get("key_type"), i.get("key_b64"),
        i.get("replace")),
    "confirm_host_decision": lambda i: confirm_host_decision(
        i.get("taken"), i.get("written"), i.get("expected_fp"),
        i.get("record_fp")),
    "gateway_host_decision": lambda i: gateway_host_decision(
        i.get("stored"), i.get("actual_name"), i.get("actual_b64"),
        i.get("first_fp")),
    "missing_host_decision": lambda i: missing_host_decision(
        i.get("expected_fp"), i.get("fp"), i.get("auto_trust")),
    "hosts_parse": lambda i: hosts_parse(i.get("data"), i.get("exists")),
    "get_host": lambda i: get_host(i.get("hosts"), i.get("id")),
    "ssh_constants": lambda i: ssh_constants(),
}


def dispatch(op, inp):
    return OPS[op](inp if isinstance(inp, dict) else {})
