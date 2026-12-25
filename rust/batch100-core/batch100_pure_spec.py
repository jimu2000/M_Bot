"""Batch100 pure spec: tgbot/handlers_client first part SSH host-key
fallback / command execution pure logic (VERSION 3.52, zh).
Synthetic hosts/fingerprints; credentials only as presence; time as input.
Side effects as markers only."""
import base64, copy, hashlib, re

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
def num(v, default=None):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, (int, float)): return v
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
    return default
def btn(text, cb): return {"text": text, "callback_data": cb}
def ret(action, text="", keyboard=None, calls=None, logs=None, **kw):
    r = {"ok": True, "action": action, "text": text,
         "keyboard": keyboard or [], "calls": calls or [], "logs": logs or []}
    r.update(kw); return r
def back_row(cb="o:menu", label="⬅️ 返回"): return [btn(label, cb)]
def parse_idx(raw):
    try: return int(s(raw).strip())
    except ValueError: return None
def py_item(items, idx):
    if idx is None or idx < -len(items) or idx >= len(items): return None
    return items[idx]
def norm_idx(items, idx):
    return idx if idx >= 0 else len(items) + idx
def fmt_error(inp, default="操作失败"):
    return "❌ " + s(or_val(inp.get("error_text"), inp.get("error"),
                            default=default))

COMMAND_TIMEOUT = 30
CONNECT_TIMEOUT = 10
CHUNK_SIZE = 4000
MAX_TOTAL = 20000
PENDING_TTL = 600
UPLOAD_MAX_BYTES = 64 * 1024
DANGEROUS_PATTERNS = [
    ("rm_rf_root", r"\brm\s+-[a-z]*(?:r[a-z]*f|f[a-z]*r)[a-z]*\s+/(?:\s|$)"),
    ("mkfs", r"\bmkfs(?:\.[a-z0-9]+)?\b"),
    ("dd_device", r"\bdd\b[^|;]*\bof=/dev/"),
    ("shutdown", r"\b(?:shutdown|poweroff|halt)\b"),
    ("reboot", r"\breboot\b"),
    ("fork_bomb", r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:"),
    ("chmod_root", r"\bchmod\s+(?:-R\s+)?0?777\s+/(?:\s|$)"),
    ("chown_root", r"\bchown\s+-R\s+\S+\s+/(?:\s|$)"),
    ("kill_all", r"\bkill(?:all)?\s+-9\s+(?:-1\b|\S)"),
    ("wipe_disk", r"\b(?:wipefs|shred)\b[^|;]*/dev/"),
]
SSH_KEY_TYPES = ["ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256",
                 "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
                 "sk-ssh-ed25519@openssh.com",
                 "sk-ecdsa-sha2-nistp256@openssh.com"]
PROXY_SCHEMES = ["http", "https", "socks5"]
REQUIRED_OCI_KEYS = ["user", "fingerprint", "tenancy", "region", "key_file"]
ALLOWED_OCI_KEYS = REQUIRED_OCI_KEYS + ["pass_phrase", "compartment"]
UPLOAD_EXTENSIONS = [".pem", ".key", ".pub", ".txt", ".json", ".conf"]
PROFILE_REGEX = r"^[A-Za-z0-9_.-]+$"
CLEAR_KEYS = ["cmd_hosts", "cmd_host_idx", "cmd_awaiting", "hk_pending",
              "pending_action", "pending", "draft", "selected"]

def _host_port(inp, host_obj=None):
    host_obj = d(host_obj) or d(inp.get("host"))
    host = s(or_val(host_obj.get("host"), host_obj.get("ip"),
                    host_obj.get("address"),
                    inp.get("host") if isinstance(inp.get("host"), str)
                    else None, default=""))
    port_raw = num(or_val(inp.get("port"), host_obj.get("port"),
                          default=22))
    port = int(port_raw) if port_raw is not None else 22
    return host, port

def _classify_kind(inp):
    kind = s(or_val(inp.get("kind"), inp.get("reason"),
                    inp.get("classification"), default=""))
    if kind in ("reinstall", "ip_reused", "mitm"): return kind
    if truthy(inp.get("reinstall")) or "reinstall" in kind: return "reinstall"
    if truthy(inp.get("ip_reused")) or "reused" in kind: return "ip_reused"
    return "mitm"

CLASSIFY = {
    "reinstall": ("系统重装", "OS reinstall"),
    "ip_reused": ("IP 被其他机器复用", "IP reused by another host"),
    "mitm": ("中间人攻击", "man-in-the-middle attack"),
}

def fallback_classify(inp):
    kind = _classify_kind(inp)
    zh, en = CLASSIFY[kind]
    lang = s(or_val(inp.get("lang"), default="zh"))
    label = en if lang == "en" else zh
    reasons = [CLASSIFY[k][1 if lang == "en" else 0]
               for k in ("reinstall", "ip_reused", "mitm")]
    return ret("fallback_classify", label, kind=kind, label_zh=zh,
               label_en=en, reasons=reasons)

def fallback_unknown_text(inp):
    host, port = _host_port(inp)
    fp = s(or_val(inp.get("fingerprint"), default=""))
    kt = s(or_val(inp.get("key_type"), default=""))
    expected = inp.get("expected")
    text = (f"🔐 首次连接 {host}:{port}\n"
            f"密钥类型：{kt or '?'}\n指纹：{fp or '?'}\n"
            "核对指纹无误后点确认信任。")
    return ret("fallback_unknown_text", text, host=host, port=port,
               fingerprint=fp, key_type=kt, expected=expected,
               changed=False, kind="unknown")

def fallback_changed_text(inp):
    host, port = _host_port(inp)
    fp = s(or_val(inp.get("fingerprint"), default=""))
    kt = s(or_val(inp.get("key_type"), default=""))
    expected = s(or_val(inp.get("expected"), default=""))
    kind = _classify_kind(inp)
    zh, _en = CLASSIFY[kind]
    text = (f"⚠️ 主机密钥已变更 {host}:{port}\n"
            f"密钥类型：{kt or '?'}\n原指纹：{expected or '?'}\n"
            f"新指纹：{fp or '?'}\n可能原因：{zh}\n"
            "请勿直接确认，先核实服务器是否重装或 IP 是否被复用。")
    return ret("fallback_changed_text", text, host=host, port=port,
               fingerprint=fp, key_type=kt,
               expected=expected if expected else None,
               changed=True, kind=kind)

def _raw_bytes(inp):
    raw = inp.get("raw_bytes", inp.get("raw"))
    if isinstance(raw, list):
        return bytes(int(x) & 0xFF for x in raw
                     if isinstance(x, (int, float)) and not isinstance(x, bool))
    if isinstance(raw, str): return raw.encode("utf-8")
    return b""

def fallback_fingerprint(inp):
    raw = _raw_bytes(inp)
    sha = "SHA256:" + base64.b64encode(
        hashlib.sha256(raw).digest()).decode().rstrip("=")
    md5_raw = inp.get("md5_bytes", inp.get("md5"))
    if isinstance(md5_raw, list):
        md5 = ":".join(f"{int(x) & 0xFF:02x}" for x in md5_raw
                       if isinstance(x, (int, float))
                       and not isinstance(x, bool))
    elif isinstance(md5_raw, str) and md5_raw:
        h = md5_raw.replace(":", "").lower()
        md5 = ":".join(h[i:i+2] for i in range(0, len(h) - 1, 2))
    else:
        md5 = ":".join(f"{b:02x}" for b in hashlib.md5(raw).digest())
    return ret("fallback_fingerprint", sha, sha256=sha, md5=md5,
               fingerprint=sha)

def fallback_record_pending(inp):
    now = num(inp.get("now"), 0) or 0
    host, port = _host_port(inp)
    stage = s(or_val(inp.get("error_stage"), default=""))
    records_in = inp.get("records")
    if stage == "read" or truthy(inp.get("read_error")) \
            or not isinstance(records_in, dict):
        records = {}
    else:
        records = {}
        for k, v in records_in.items():
            if isinstance(v, dict) and (num(v.get("expires"), 0) or 0) > now:
                records[s(k)] = copy.deepcopy(v)
    key = f"{host}:{port}"
    expires = now + PENDING_TTL
    if float(expires) == int(expires): expires = int(expires)
    entry = {"host": host, "port": port,
             "key_b64": s(or_val(inp.get("key_b64"), default="")),
             "key_type": s(or_val(inp.get("key_type"), default="")),
             "fingerprint": s(or_val(inp.get("fingerprint"), default="")),
             "md5": s(or_val(inp.get("md5"), default="")),
             "expires": expires}
    records[key] = entry
    written = stage not in ("write", "other")
    calls = [{"call": "flock", "mode": "exclusive"},
             {"call": "write_tmp", "chmod": "600"},
             {"call": "replace"}]
    return ret("fallback_record_pending", entry["fingerprint"],
               calls=calls, records=records, key=key, entry=entry,
               expires=expires, written=written,
               fingerprint=entry["fingerprint"])

def _match(a, b):
    return bool(a) and bool(b) and s(a).rstrip("=") == s(b).rstrip("=")

def fallback_match(inp):
    v = _match(inp.get("a"), inp.get("b"))
    return ret("fallback_match", "True" if v else "False", value=v)

def fallback_expected(inp):
    return ret("fallback_expected", "", value=None, expected=None)

def fallback_write_known(inp):
    host, port = _host_port(inp)
    kt = s(or_val(inp.get("key_type"), default=""))
    key_b64 = s(or_val(inp.get("key_b64"), default=""))
    replace = truthy(inp.get("replace"))
    name = host if port == 22 else f"[{host}]:{port}"
    line = f"{name} {kt} {key_b64}".strip()
    existing = inp.get("existing")
    if isinstance(existing, str):
        lines = existing.splitlines()
    else:
        lines = [s(x) for x in lst(existing)]
    same = [ln for ln in lines
            if ln.split() and ln.split()[0] == name]
    if same and not replace:
        return ret("fallback_write_known", "", written=False, name=name,
                   line=line, lines=lines, content="\n".join(lines))
    if same:
        lines = [ln for ln in lines
                 if not (ln.split() and ln.split()[0] == name)]
    lines.append(line)
    content = "\n".join(lines) + "\n"
    return ret("fallback_write_known", line, written=True, name=name,
               line=line, lines=lines, content=content,
               calls=[{"call": "write_tmp", "chmod": "600"},
                      {"call": "replace"}])

def fallback_policy(inp):
    host, port = _host_port(inp)
    if truthy(inp.get("auto_trust")) or truthy(inp.get("auto")):
        return ret("fallback_policy", "auto_trust",
                   calls=[{"call": "write_known", "host": host,
                           "port": port}],
                   logs=[f"auto-trust host key {host}:{port}"],
                   policy="auto_trust", raised=None)
    return ret("fallback_policy", "manual",
               calls=[{"call": "record_pending", "host": host,
                       "port": port}],
               policy="manual", raised="unknown_hostkey")

def fallback_confirm_pending(inp):
    return ret("fallback_confirm_pending", "False", value=False)

def fallback_list_pending(inp):
    return ret("fallback_list_pending", "", value=[], pending=[])

def handlers_client_constants(inp):
    port_env = inp.get("port_env")
    port = parse_idx(port_env) if port_env is not None else None
    if port is None or not (1 <= port <= 65535): port = 22
    consts = {
        "command_timeout": COMMAND_TIMEOUT,
        "connect_timeout": CONNECT_TIMEOUT,
        "chunk_size": CHUNK_SIZE, "max_total": MAX_TOTAL,
        "dangerous_patterns": [{"name": n, "pattern": p}
                               for n, p in DANGEROUS_PATTERNS],
        "ssh_key_types": list(SSH_KEY_TYPES),
        "proxy_schemes": list(PROXY_SCHEMES),
        "required_oci_keys": list(REQUIRED_OCI_KEYS),
        "allowed_oci_keys": list(ALLOWED_OCI_KEYS),
        "upload_max_bytes": UPLOAD_MAX_BYTES,
        "upload_extensions": list(UPLOAD_EXTENSIONS),
        "pending_ttl": PENDING_TTL,
        "profile_regex": PROFILE_REGEX,
        "memhog_ratio": 0.25, "memhog_sleep_ns": 1000000000,
        "log_path": s(or_val(inp.get("log_path"),
                             default="/var/log/mbot-client.log")),
        "default_user": "root", "default_port": port,
        "port_env_fallback": 22,
        "key_path": s(or_val(inp.get("key_path"),
                             default="~/.ssh/id_ed25519")),
    }
    return ret("handlers_client_constants", "", constants=consts, **consts)

def client_reply_helpers(inp):
    pending = copy.deepcopy(d(inp.get("pending")))
    cleared = []
    for k in CLEAR_KEYS:
        if k in pending:
            cleared.append(k); pending.pop(k, None)
    query = d(inp.get("query"))
    data = s(or_val(inp.get("callback_data"), query.get("data"),
                    inp.get("data"), default=""))
    text = s(or_val(inp.get("text"), default=""))
    kb = inp.get("keyboard") if isinstance(inp.get("keyboard"), list) else []
    return ret("client_reply_helpers", text, keyboard=kb,
               calls=[{"call": "menu_tracker_reply"}],
               callback_data=data, cleared=cleared, pending=pending)

def _hosts_list(inp):
    if truthy(inp.get("error")):
        return []
    data = inp.get("data", inp.get("hosts"))
    if isinstance(data, dict):
        hosts = data.get("hosts")
        return copy.deepcopy(hosts) if isinstance(hosts, list) else []
    if isinstance(data, list): return copy.deepcopy(data)
    return []

def load_hosts(inp):
    hosts = [] if truthy(inp.get("error")) else _hosts_list(inp)
    return ret("load_hosts", "", hosts=hosts, count=len(hosts), value=hosts)

def _find_dangerous(command):
    for name, pat in DANGEROUS_PATTERNS:
        if re.search(pat, command, re.IGNORECASE):
            return name
    return None

def find_dangerous_command(inp):
    cmd = s(or_val(inp.get("command"), default=""))
    name = _find_dangerous(cmd)
    return ret("find_dangerous_command", name or "", value=name,
               dangerous=name, blocked=name is not None)

def _redact(cmd):
    return re.sub(r"(?i)\b(password|passwd|pwd)(\s*[:=]\s*|\s+)(\S+)",
                  r"\1\2***", cmd)

def audit_command(inp):
    user = s(or_val(inp.get("user"), default="root"))
    host, _port = _host_port(inp)
    cmd = s(or_val(inp.get("command"), default=""))
    blocked = truthy(inp.get("blocked"))
    redacted = s(or_val(inp.get("redacted"), default="")) or _redact(cmd)
    verb = "⛔ blocked" if blocked else "▶️ exec"
    log = f"{verb} {user}@{host}: {redacted}"
    return ret("audit_command", log, logs=[log], redacted=redacted,
               blocked=blocked, user=user, host=host)

def _chunk(text, chunk, max_total):
    if not text: return [""], False
    truncated = False
    if max_total and len(text) > max_total:
        text = text[:max_total] + "\n…（输出过长，已截断）"
        truncated = True
    if not chunk or chunk <= 0: chunk = CHUNK_SIZE
    return [text[i:i+chunk] for i in range(0, len(text), chunk)], truncated

def chunk_output(inp):
    text = s(inp.get("text")) if inp.get("text") is not None else ""
    chunk = int(num(inp.get("chunk"), CHUNK_SIZE) or CHUNK_SIZE)
    if chunk <= 0: chunk = CHUNK_SIZE
    max_total = int(num(inp.get("max_total"), MAX_TOTAL) or MAX_TOTAL)
    if max_total <= 0: max_total = MAX_TOTAL
    chunks, truncated = _chunk(text, chunk, max_total)
    return ret("chunk_output", chunks[0] if chunks else "",
               chunks=chunks, value=chunks, truncated=truncated,
               count=len(chunks))

def _pending_text(host, port, fp, kt, expected, changed, inp):
    if changed:
        kind = _classify_kind(inp)
        zh, _en = CLASSIFY[kind]
        reasons = "、".join(CLASSIFY[k][0]
                             for k in ("reinstall", "ip_reused", "mitm"))
        return (f"⚠️ 主机密钥已变更 {host}:{port}\n"
                f"原指纹：{expected or '?'}\n新指纹：{fp or '?'}\n"
                f"可能原因：{reasons}（当前判定：{zh}）\n"
                "不要直接确认，先核实服务器是否重装或 IP 是否被复用。\n"
                "确认无误后再点确认信任。"), kind
    return (f"🔐 首次连接 {host}:{port}\n"
            f"密钥类型：{kt or '?'}\n指纹：{fp or '?'}\n"
            "核对指纹无误后点确认信任。"), "unknown"

def _hk_kb():
    return [[btn("✅ 确认信任", "hk:confirm"), btn("❌ 取消", "x")]]

def hostkey_pending_error(inp):
    host, port = _host_port(inp)
    fp = s(or_val(inp.get("fingerprint"), default=""))
    kt = s(or_val(inp.get("key_type"), default=""))
    expected = s(or_val(inp.get("expected"), default=""))
    changed = truthy(inp.get("changed")) or bool(
        expected and not _match(fp, expected))
    text, kind = _pending_text(host, port, fp, kt, expected, changed, inp)
    exc = {"type": "HostKeyPending", "host": host, "port": port,
           "fingerprint": fp, "key_type": kt,
           "expected": expected or None, "changed": changed,
           "mismatch": changed, "kind": kind}
    return ret("hostkey_pending_error", text, keyboard=_hk_kb(),
               exception=exc, changed=changed, mismatch=changed, kind=kind)

def host_key_pending_text(inp):
    exc = d(inp.get("exc", inp.get("exception", inp)))
    host, port = _host_port(exc)
    fp = s(or_val(exc.get("fingerprint"), default=""))
    kt = s(or_val(exc.get("key_type"), default=""))
    expected = s(or_val(exc.get("expected"), default=""))
    changed = truthy(exc.get("changed"))
    merged = dict(inp); merged.update(exc)
    text, kind = _pending_text(host, port, fp, kt, expected, changed, merged)
    return ret("host_key_pending_text", text, keyboard=_hk_kb(),
               changed=changed, kind=kind)

def host_key_confirm_keyboard(inp):
    return ret("host_key_confirm_keyboard", "", keyboard=_hk_kb(),
               value=_hk_kb())

def new_ssh_client(inp):
    host, port = _host_port(inp)
    auto = truthy(inp.get("auto")) or truthy(inp.get("auto_trust"))
    calls, logs = [], []
    if truthy(inp.get("known_exists")):
        calls.append({"call": "load_host_keys"})
        if truthy(inp.get("load_error")):
            logs.append("load known_hosts failed; continuing")
    policy = "auto_trust" if auto else "manual"
    calls.append({"call": "set_missing_host_key_policy", "policy": policy})
    return ret("new_ssh_client", policy, calls=calls, logs=logs,
               policy=policy, host=host, port=port)

def _attempt_queue(inp, ports):
    results = inp.get("attempt_results")
    if isinstance(results, dict):
        return [d(results.get(str(p), results.get(p))) for p in ports]
    return [d(x) for x in lst(results)]

def connect_host(inp):
    host_obj = d(inp.get("host")) if isinstance(inp.get("host"), dict) else {}
    host, default_port = _host_port(
        inp if not host_obj else {}, host_obj)
    if not host:
        host = s(or_val(inp.get("host"), default=""))
    name = s(or_val(host_obj.get("name"), inp.get("name"), default=host))
    username = s(or_val(host_obj.get("username"), inp.get("username"),
                        default="root"))
    key_path = s(or_val(inp.get("key_path"), host_obj.get("key_path"),
                        default="~/.ssh/id_ed25519"))
    if inp.get("key_exists") is False or host_obj.get("key_exists") is False:
        return ret("connect_host", f"❌ 密钥文件不存在：{key_path}",
                   handled=False, error_stage="auth", host=host,
                   username=username, key_path=key_path)
    recorded = num(or_val(host_obj.get("recorded_port"),
                          host_obj.get("recorded_ssh_port"),
                          host_obj.get("ssh_port"),
                          inp.get("recorded_port"), default=None))
    recorded = int(recorded) if recorded else None
    if isinstance(inp.get("ports"), list):
        ports = []
        for p in inp["ports"]:
            pv = num(p)
            if pv: ports.append(int(pv))
    else:
        ports = []
        for p in (recorded, default_port):
            if p and p not in ports: ports.append(p)
    if not ports:
        return ret("connect_host", "❌ 无可用 SSH 端口", handled=False,
                   error_stage="other", host=host, username=username)
    auto = truthy(inp.get("auto")) or truthy(inp.get("auto_trust"))
    calls = [{"call": "new_ssh_client",
              "policy": "auto_trust" if auto else "manual"}]
    queue = _attempt_queue(inp, ports)
    pinned = s(or_val(inp.get("pinned"), host_obj.get("pinned"),
                      default=""))
    retried = False
    logs = []
    idx = 0
    tried = []
    while idx < len(ports):
        port = ports[idx]
        tried.append(port)
        result = queue.pop(0) if queue else {}
        stage = s(or_val(result.get("error_stage"), result.get("status"),
                         default="success"))
        if stage in ("success", "ok", ""):
            calls.append({"call": "connect", "host": host, "port": port,
                          "username": username, "timeout": CONNECT_TIMEOUT,
                          "banner_timeout": CONNECT_TIMEOUT,
                          "key_filename": key_path,
                          "look_for_keys": False, "allow_agent": False})
            instance = {"host": host, "name": name, "username": username,
                        "port": port}
            updated = bool(recorded and recorded != port)
            if updated:
                calls.append({"call": "backfill_port", "host": host,
                              "port": port})
                if truthy(inp.get("backfill_error")):
                    logs.append("backfill ssh port failed")
            return ret("connect_host", f"✅ 已连接 {name}（{host}:{port}）",
                       calls=calls, logs=logs, handled=True,
                       instance=instance, host=host, port=port,
                       username=username, tried=tried,
                       host_updated=updated)
        if stage in ("unknown", "changed"):
            fp = s(or_val(result.get("fingerprint"), default=""))
            kt = s(or_val(result.get("key_type"), default=""))
            expected = s(or_val(result.get("expected"), default=""))
            changed = stage == "changed"
            merged = dict(inp); merged.update(result)
            text, kind = _pending_text(host, port, fp, kt, expected,
                                       changed, merged)
            calls.append({"call": "record_pending", "host": host,
                          "port": port})
            pending = {"host": host, "port": port, "fingerprint": fp,
                       "key_type": kt, "expected": expected or None,
                       "changed": changed}
            return ret("connect_host", text, keyboard=_hk_kb(), calls=calls,
                       logs=logs, handled=False, pending=pending,
                       error_stage=stage, kind=kind, tried=tried)
        if stage == "bad_host_key":
            got = s(or_val(result.get("got"), result.get("fingerprint"),
                           default=""))
            expected = s(or_val(result.get("expected"), default=""))
            if got and pinned and _match(got, pinned) and not retried:
                retried = True
                calls.append({"call": "write_known", "host": host,
                              "port": port, "replace": True})
                calls.append({"call": "insert_host_key", "host": host,
                              "port": port})
                continue
            if got:
                kt = s(or_val(result.get("key_type"), default=""))
                merged = dict(inp); merged.update(result)
                text, kind = _pending_text(host, port, got, kt, expected,
                                           True, merged)
                calls.append({"call": "record_pending", "host": host,
                              "port": port})
                pending = {"host": host, "port": port, "fingerprint": got,
                           "key_type": kt, "expected": expected or None,
                           "changed": True}
                return ret("connect_host", text, keyboard=_hk_kb(),
                           calls=calls, logs=logs, handled=False,
                           pending=pending, error_stage="changed",
                           kind=kind, tried=tried)
            return ret("connect_host",
                       f"❌ 主机密钥校验失败 {host}:{port}（未取得新指纹）",
                       calls=calls, logs=logs, handled=False,
                       error_stage="changed", tried=tried)
        if stage == "auth":
            return ret("connect_host",
                       f"❌ SSH 认证失败 {username}@{host}:{port}",
                       calls=calls, logs=logs, handled=False,
                       error_stage="auth", tried=tried)
        if stage in ("timeout", "os", "no_valid", "connection"):
            idx += 1
            if idx >= len(ports):
                hint = "" if recorded else \
                    "\n提示：未记录 SSH 端口，可先确认实例 SSH 端口后重试。"
                return ret("connect_host",
                           f"❌ 连接失败 {host}（已试端口 "
                           f"{','.join(str(p) for p in tried)}）{hint}",
                           calls=calls, logs=logs, handled=False,
                           error_stage="timeout", tried=tried)
            continue
        return ret("connect_host",
                   "❌ SSH 连接失败：" + s(or_val(
                       result.get("error_text"), result.get("error"),
                       default=stage)),
                   calls=calls, logs=logs, handled=False,
                   error_stage="ssh", tried=tried)
    return ret("connect_host", "❌ 连接失败", handled=False,
               error_stage="timeout", tried=tried)

def _mode_str(mode):
    if mode is None: return "0644"
    if isinstance(mode, str):
        t = mode.strip()
        return t.zfill(4) if t.isdigit() else t
    mv = int(num(mode, 0o644) or 0o644)
    if mv >= 100 and all(c in "01234567" for c in str(mv)):
        return str(mv).zfill(4)
    return f"{mv:04o}"

def put_remote_file(inp):
    path = s(or_val(inp.get("path"), default=""))
    content = inp.get("content")
    size = len(content.encode("utf-8")) if isinstance(content, str) else \
        int(num(inp.get("size"), 0) or 0)
    mode = _mode_str(inp.get("mode"))
    stage = s(or_val(inp.get("error_stage"), default=""))
    calls = [{"call": "connect"}, {"call": "sftp_open", "path": path},
             {"call": "sftp_write", "bytes": size},
             {"call": "chmod", "path": path, "mode": mode},
             {"call": "sftp_close"}, {"call": "client_close"}]
    if stage == "remote":
        return ret("put_remote_file",
                   s(or_val(inp.get("error_text"), inp.get("error"),
                            default="remote error")),
                   calls=calls, handled=False, error_stage="remote",
                   path=path, mode=mode, bytes=size)
    if stage in ("ssh", "os", "other"):
        return ret("put_remote_file",
                   "❌ SFTP 上传失败：" + s(or_val(
                       inp.get("error_text"), inp.get("error"),
                       default=stage)),
                   calls=calls, handled=False, error_stage=stage,
                   path=path, mode=mode, bytes=size)
    return ret("put_remote_file", f"✅ 已上传 {path}（{size} 字节，{mode}）",
               calls=calls, handled=True, path=path, mode=mode, bytes=size)

def _decode_output(out):
    if isinstance(out, list):
        return bytes(int(x) & 0xFF for x in out
                     if isinstance(x, (int, float))
                     and not isinstance(x, bool)).decode("utf-8", "replace")
    return s(out) if out is not None else ""

def run_remote_command(inp):
    cmd = s(or_val(inp.get("command"), default=""))
    timeout = num(inp.get("timeout"), COMMAND_TIMEOUT) or COMMAND_TIMEOUT
    if float(timeout) == int(timeout): timeout = int(timeout)
    elapsed = num(or_val(inp.get("elapsed"), inp.get("duration"),
                         default=0)) or 0
    stage = s(or_val(inp.get("error_stage"), default=""))
    calls = [{"call": "exec_command", "command": cmd, "timeout": timeout},
             {"call": "poll", "interval": 0.05}]
    if stage in ("auth", "ssh", "other") or elapsed > timeout:
        calls.append({"call": "client_close"})
        if elapsed > timeout and stage not in ("auth", "ssh"):
            return ret("run_remote_command",
                       f"⏰ 命令执行超时（{timeout} 秒）", calls=calls,
                       handled=False, error_stage="timeout",
                       exception="CommandTimeout", timeout=timeout,
                       exit_status=None, output="")
        return ret("run_remote_command",
                   "❌ SSH 执行失败：" + s(or_val(
                       inp.get("error_text"), inp.get("error"),
                       default=stage)),
                   calls=calls, handled=False, error_stage=stage,
                   exit_status=None, output="")
    output = _decode_output(inp.get("output"))
    exit_status = inp.get("exit_status", 0)
    calls.append({"call": "client_close"})
    return ret("run_remote_command", output, calls=calls, handled=True,
               exit_status=exit_status, output=output, timeout=timeout)

def _host_name(host, idx):
    host = d(host)
    return s(or_val(host.get("name"), host.get("host"), host.get("ip"),
                    default=f"主机{idx+1}"))

def host_select_keyboard(inp):
    hosts = lst(inp.get("hosts"))
    kb = [[btn(_host_name(h, i), f"cmd:host:{i}")]
          for i, h in enumerate(hosts)]
    kb.append([btn("❌ 取消", "x")])
    return ret("host_select_keyboard", "", keyboard=kb, value=kb,
               count=len(hosts))

def command_command(inp):
    hosts = lst(inp.get("hosts"))
    if not hosts:
        return ret("command_command",
                   "暂无已保存主机，请先在面板添加主机后再执行命令。",
                   keyboard=[back_row()], hosts=[], store={"cmd_hosts": []},
                   cleared=CLEAR_KEYS)
    lines = ["🖥️ 选择要执行命令的主机："]
    for i, h in enumerate(hosts):
        h = d(h)
        user = s(or_val(h.get("username"), default="root"))
        host, port = _host_port({}, h)
        lines.append(f"{i+1}. {_host_name(h, i)}（{user}@{host}:{port}）")
    kb = host_select_keyboard({"hosts": hosts})["keyboard"]
    return ret("command_command", "\n".join(lines), keyboard=kb,
               hosts=copy.deepcopy(hosts), store={"cmd_hosts": copy.deepcopy(hosts)},
               cleared=CLEAR_KEYS)

def command_host_callback(inp):
    data = s(or_val(inp.get("data"), default=""))
    hosts = lst(inp.get("hosts"))
    parts = data.split(":")
    if data == "cmd:done" or parts[-1:] == ["done"]:
        return ret("command_host_callback", "已结束命令模式。",
                   keyboard=[back_row()], handled=True, cleared=CLEAR_KEYS,
                   pending={})
    if len(parts) != 3 or parts[1] != "host":
        return ret("command_host_callback", "参数错误，请重新打开菜单。",
                   keyboard=[back_row()], handled=False)
    idx = parse_idx(parts[2])
    host = py_item(hosts, idx)
    if host is None:
        return ret("command_host_callback", "主机不存在或列表已过期。",
                   keyboard=[back_row()], handled=False)
    norm = norm_idx(hosts, idx)
    host = d(host)
    name = _host_name(host, norm)
    addr, port = _host_port({}, host)
    warn = ""
    if s(host.get("auth")) == "password" or truthy(host.get("password_present")):
        warn = "\n⚠️ 该主机为密码登录，建议改用密钥或 Web SSH。"
    text = (f"🖥️ {name}（{addr}:{port}）{warn}\n"
            "直接发送要执行的命令；危险命令会被拦截。点完成结束。")
    kb = [[btn("✅ 完成", "cmd:done")]]
    return ret("command_host_callback", text, keyboard=kb, handled=True,
               index=norm, store={"cmd_host_idx": norm, "cmd_awaiting": True},
               pending={"cmd_host_idx": norm, "cmd_awaiting": True})

def hostkey_callback(inp):
    pending = d(inp.get("pending", inp.get("hk_pending")))
    host = s(or_val(pending.get("host"), inp.get("host"), default=""))
    port_raw = num(or_val(pending.get("port"), inp.get("port"), default=22))
    port = int(port_raw) if port_raw else 22
    fp = s(or_val(pending.get("fingerprint"), inp.get("fingerprint"),
                  default=""))
    changed = truthy(pending.get("changed")) or truthy(inp.get("changed"))
    if not host or not fp:
        return ret("hostkey_callback", "确认已过期，请重新连接。",
                   keyboard=[back_row()], handled=False,
                   calls=[{"call": "answer"}])
    ok = inp.get("ok", inp.get("confirm_result", True))
    calls = [{"call": "answer"},
             {"call": "confirm_pending", "host": host, "port": port,
              "force": changed}]
    if not truthy(ok):
        return ret("hostkey_callback", f"❌ 主机密钥确认失败 {host}:{port}",
                   keyboard=[back_row()], calls=calls, handled=False,
                   pending=copy.deepcopy(pending))
    return ret("hostkey_callback", f"✅ 已信任 {host}:{port}",
               keyboard=[back_row()], calls=calls, handled=True,
               pending={}, cleared=["hk_pending"], changed=changed)

def handle_command_text(inp):
    pending = d(inp.get("pending"))
    if truthy(pending.get("hk_pending")) or truthy(inp.get("hk_pending")):
        hk = d(pending.get("hk_pending")) or d(inp.get("hk_pending"))
        merged = dict(inp); merged.update(hk)
        text = host_key_pending_text({"exc": hk, **merged})["text"] \
            if hk else s(or_val(inp.get("pending_text"), default=""))
        return ret("handle_command_text", text, keyboard=_hk_kb(),
                   handled=False, pending=copy.deepcopy(pending),
                   resent=True)
    text_in = s(inp.get("text")) if inp.get("text") is not None else ""
    cmd = text_in.strip()
    if not cmd:
        return ret("handle_command_text", "", handled=False, silent=True)
    hosts = lst(inp.get("hosts"))
    idx_raw = inp.get("idx", pending.get("cmd_host_idx"))
    idx = parse_idx(idx_raw) if not isinstance(idx_raw, int) else idx_raw
    host = py_item(hosts, idx)
    if host is None:
        return ret("handle_command_text", "主机不存在或列表已过期。",
                   keyboard=[back_row()], handled=False, cleared=CLEAR_KEYS,
                   pending={})
    norm = norm_idx(hosts, idx)
    host = d(host)
    name = _host_name(host, norm)
    addr, port = _host_port({}, host)
    user_id = s(or_val(inp.get("user_id"), default=""))
    dangerous = _find_dangerous(cmd)
    if dangerous:
        audit = audit_command({"user": user_id or "root", "host": addr,
                               "command": cmd, "blocked": True})
        return ret("handle_command_text",
                   f"⛔ 危险命令已拦截（{dangerous}）：{cmd}",
                   keyboard=[[btn("✅ 完成", "cmd:done")]], handled=False,
                   logs=audit["logs"], dangerous=dangerous, blocked=True)
    audit = audit_command({"user": user_id or "root", "host": addr,
                           "command": cmd, "blocked": False})
    result = d(inp.get("result"))
    stage = s(or_val(inp.get("error_stage"), result.get("error_stage"),
                     default=""))
    timeout = num(inp.get("timeout"), COMMAND_TIMEOUT) or COMMAND_TIMEOUT
    if float(timeout) == int(timeout): timeout = int(timeout)
    calls = [{"call": "run_remote_command", "host": addr, "port": port,
              "command": cmd, "timeout": timeout}]
    initial = f"⏳ 正在 {name} 执行：{cmd}"
    kb_done = [[btn("✅ 完成", "cmd:done")]]
    if stage == "timeout":
        return ret("handle_command_text",
                   f"⏰ 命令执行超时（{timeout} 秒）：{cmd}",
                   keyboard=kb_done, calls=calls, logs=audit["logs"],
                   handled=False, error_stage="timeout",
                   initial_text=initial)
    if stage in ("unknown", "changed"):
        fp = s(or_val(result.get("fingerprint"), inp.get("fingerprint"),
                      default=""))
        kt = s(or_val(result.get("key_type"), default=""))
        expected = s(or_val(result.get("expected"), default=""))
        changed = stage == "changed"
        merged = dict(inp); merged.update(result)
        text, kind = _pending_text(addr, port, fp, kt, expected, changed,
                                   merged)
        hk = {"host": addr, "port": port, "fingerprint": fp,
              "key_type": kt, "expected": expected or None,
              "changed": changed}
        new_pending = copy.deepcopy(pending)
        new_pending["hk_pending"] = hk
        new_pending["cmd_host_idx"] = norm
        return ret("handle_command_text", text, keyboard=_hk_kb(),
                   calls=calls, logs=audit["logs"], handled=False,
                   error_stage=stage, kind=kind, pending=new_pending,
                   initial_text=initial)
    if stage in ("remote", "auth", "ssh", "other"):
        return ret("handle_command_text",
                   "❌ 执行失败：" + s(or_val(
                       result.get("error_text"), inp.get("error_text"),
                       result.get("error"), default=stage)),
                   keyboard=kb_done, calls=calls, logs=audit["logs"],
                   handled=False, error_stage=stage, initial_text=initial)
    stdout = _decode_output(result.get("stdout")) \
        if result.get("stdout") is not None else ""
    stderr = _decode_output(result.get("stderr")) \
        if result.get("stderr") is not None else ""
    output = _decode_output(result.get("output")) \
        if result.get("output") is not None else ""
    if not output:
        output = stdout + (("\n" if stdout and stderr else "") + stderr)
    exit_status = result.get("exit_status", inp.get("exit_status", 0))
    body = output if output else "（无输出）"
    full = f"🖥️ {name}（{addr}:{port}）\n$ {cmd}\n退出码：{exit_status}\n{body}"
    chunks, truncated = _chunk(full, CHUNK_SIZE, MAX_TOTAL)
    return ret("handle_command_text", full, keyboard=kb_done, calls=calls,
               logs=audit["logs"], handled=True, exit_status=exit_status,
               output=output, chunks=chunks, truncated=truncated,
               initial_text=initial, index=norm)

OPS = {
    "fallback_unknown_text": fallback_unknown_text,
    "fallback_changed_text": fallback_changed_text,
    "fallback_fingerprint": fallback_fingerprint,
    "fallback_record_pending": fallback_record_pending,
    "fallback_match": fallback_match,
    "fallback_expected": fallback_expected,
    "fallback_write_known": fallback_write_known,
    "fallback_policy": fallback_policy,
    "fallback_classify": fallback_classify,
    "fallback_confirm_pending": fallback_confirm_pending,
    "fallback_list_pending": fallback_list_pending,
    "handlers_client_constants": handlers_client_constants,
    "client_reply_helpers": client_reply_helpers,
    "load_hosts": load_hosts,
    "find_dangerous_command": find_dangerous_command,
    "audit_command": audit_command,
    "chunk_output": chunk_output,
    "hostkey_pending_error": hostkey_pending_error,
    "host_key_pending_text": host_key_pending_text,
    "host_key_confirm_keyboard": host_key_confirm_keyboard,
    "new_ssh_client": new_ssh_client,
    "connect_host": connect_host,
    "put_remote_file": put_remote_file,
    "run_remote_command": run_remote_command,
    "host_select_keyboard": host_select_keyboard,
    "command_command": command_command,
    "command_host_callback": command_host_callback,
    "hostkey_callback": hostkey_callback,
    "handle_command_text": handle_command_text,
}
