#!/usr/bin/env python3
"""Batch117 pure spec: scripts/oracle_traffic_guard (VERSION 3.56, zh).

Synthetic traffic/state/IPs only; Bark credentials are presence flags only.
Side effects are represented as calls/logs markers; time and IV are inputs.
"""
import copy
import json
import math

VERSION = "3.56"
MODE = 0
LIMIT_GIB = 200
RATE_KBIT = 1600
STAGES = [100, 50, 20, 5]
SOUNDS = ["alarm", "bell", "birdsong", "bloom", "calypso", "chime", "choo",
          "descent", "electronic", "fanfare", "glass", "gotosleep", "healthnotification",
          "horn", "ladder", "mailsent", "minuet", "multiwayinvitation", "newmail",
          "newsflash", "noir", "paymentsuccess", "shake", "sherwoodforest", "silence",
          "spell", "suspense", "telegraph", "tiptoes", "typewriters", "update"]
BARK_CONFIG_PATH = "/etc/oracle-traffic-guard/bark.env"
STATE_PATH = "/var/lib/oracle-traffic-guard/state.json"
LOG_PATH = "/var/log/oracle-traffic-guard.log"
CIRCUIT_PATH = "/var/lib/oracle-traffic-guard/circuit.json"
SELFHEAL_PATH = "/usr/local/sbin/oracle-traffic-guard-selfheal.sh"
BARK_SERVER = "https://api.day.app"
HEALTH_ESCALATE = 6
DNS_V4 = ["1.1.1.1", "8.8.8.8"]
DNS_V6 = ["2606:4700:4700::1111", "2001:4860:4860::8888"]
CHAIN = "ORACLE_TRAFFIC_GUARD"
PLACEHOLDERS = ["", "CHANGE_ME", "changeme", "your-device-key", "your_key", "xxx", "TODO"]
IFACE_CANDIDATES = ["eth0", "ens3", "enp0s3", "enp1s0", "ens5", "wlan0"]


def truthy(v):
    return v not in (None, False, 0, 0.0, "", [], {})


def s(v):
    return v if isinstance(v, str) else ""


def strip(v):
    return s(v).strip()


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        t = v.strip()
        try:
            f = float(t)
        except ValueError:
            return None
        if t == "" or "_" in t:
            return None
    else:
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(f) if f == int(f) else f


def integer(v):
    n = num(v)
    return n if isinstance(n, int) else None


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def round_n(x, n):
    p = 10 ** n
    return math.floor(x * p + 0.5) / p


def stage(inp):
    return strip(inp.get("error_stage"))


def err_text(inp, default="error"):
    return strip(inp.get("error")) or default


def civil(epoch):
    days = int(epoch) // 86400
    secs = int(epoch) % 86400
    z = days + 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    day = doy - (153 * mp + 2) // 5 + 1
    month = mp + 3 if mp < 10 else mp - 9
    if month <= 2:
        y += 1
    return y, month, day, secs // 3600, (secs % 3600) // 60, secs % 60


def now_parts(now):
    """Return (iso_string, year, month)."""
    if isinstance(now, dict):
        y = integer(now.get("year")) or 2026
        m = integer(now.get("month")) or 12
        day = integer(now.get("day")) or 25
        hh = integer(now.get("hour")) or 0
        mm = integer(now.get("minute")) or 0
        ss = integer(now.get("second")) or 0
        return ("%04d-%02d-%02d %02d:%02d:%02d" % (y, m, day, hh, mm, ss), y, m)
    n = num(now)
    if n is not None and not isinstance(now, str):
        y, m, day, hh, mm, ss = civil(n)
        return ("%04d-%02d-%02d %02d:%02d:%02d" % (y, m, day, hh, mm, ss), y, m)
    t = strip(now)
    if t:
        y = integer(t[0:4]) or 2026
        m = integer(t[5:7]) or 12
        return (t.replace("T", " ").rstrip("Z"), y, m)
    return ("2026-12-25 00:00:00", 2026, 12)


def valid_ipv4(t):
    parts = t.split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit() or len(p) > 3 or (len(p) > 1 and p[0] == "0"):
            return False
        if int(p) > 255:
            return False
    return True


def valid_ipv6(t):
    if ":" not in t or " " in t:
        return False
    if t.count("::") > 1:
        return False
    body = t
    if "." in t:
        head, _, tail = t.rpartition(":")
        if not valid_ipv4(tail):
            return False
        body = head + ":0:0"
    if "::" in body:
        left, right = body.split("::")
        groups = ([g for g in left.split(":") if g] +
                  [g for g in right.split(":") if g])
        if len(groups) > 7:
            return False
    else:
        groups = body.split(":")
        if len(groups) != 8:
            return False
    for g in groups:
        if not (1 <= len(g) <= 4) or any(c not in "0123456789abcdefABCDEF" for c in g):
            return False
    return True


def valid_ip(t):
    return valid_ipv4(t) or valid_ipv6(t)


def traffic_guard_constants(inp):
    return {"ok": True, "version": VERSION, "mode": MODE, "limit_gib": LIMIT_GIB,
            "rate_kbit": RATE_KBIT, "rate": "%dkbit" % RATE_KBIT, "stages": list(STAGES),
            "sounds": list(SOUNDS), "bark_config_path": BARK_CONFIG_PATH,
            "state_path": STATE_PATH, "log_path": LOG_PATH, "circuit_path": CIRCUIT_PATH,
            "selfheal_path": SELFHEAL_PATH, "bark_server": BARK_SERVER,
            "health_escalate": HEALTH_ESCALATE, "dns_v4": list(DNS_V4),
            "dns_v6": list(DNS_V6), "chain": CHAIN, "calls": [], "logs": []}


def read_bark_config(inp):
    if stage(inp) == "os":
        return {"ok": True, "config": {}, "calls": [["read", BARK_CONFIG_PATH]],
                "logs": ["读取 Bark 配置失败：%s" % err_text(inp)]}
    config = {}
    for line in lst(inp.get("lines")):
        t = strip(line)
        if not t or t.startswith("#") or "=" not in t:
            continue
        key, _, val = t.partition("=")
        key = key.strip()
        val = val.strip().strip("\"'")
        if key:
            config[key] = val
    return {"ok": True, "config": config, "calls": [["read", BARK_CONFIG_PATH]], "logs": []}


def _present(src, name):
    if not isinstance(src, dict):
        return False
    if truthy(src.get(name + "_present")):
        return True
    v = src.get(name)
    return isinstance(v, str) and v.strip() not in PLACEHOLDERS


def load_bark_settings(inp):
    env, file = d(inp.get("env")), d(inp.get("file"))
    server = strip(env.get("server")) or strip(file.get("server")) or BARK_SERVER
    return {"ok": True, "server": server.rstrip("/"),
            "device_present": _present(env, "device") or _present(file, "device"),
            "enc_present": _present(env, "enc") or _present(file, "enc"),
            "group": strip(env.get("group")) or strip(file.get("group")) or "oracle-traffic-guard",
            "calls": [], "logs": []}


def traffic_log(inp):
    ts, _, _ = now_parts(inp.get("now"))
    line = "[%s] %s" % (ts, s(inp.get("msg")))
    logs = []
    if stage(inp) == "os":
        logs = ["写入日志失败：%s" % err_text(inp)]
    return {"ok": True, "line": line,
            "calls": [["print", line], ["append", LOG_PATH, line]], "logs": logs}


def run_command(inp):
    argv = [s(a) for a in lst(inp.get("argv"))]
    if stage(inp) == "os":
        return {"ok": True, "returncode": 127, "stdout": "", "stderr": err_text(inp),
                "calls": [["run", argv]], "logs": []}
    r = d(inp.get("result"))
    return {"ok": True, "returncode": integer(r.get("returncode")) or 0,
            "stdout": strip(r.get("stdout")), "stderr": strip(r.get("stderr")),
            "calls": [["run", argv]], "logs": []}


def safe_iface_name(v):
    t = strip(v)
    if not t or len(t) > 15:
        return ""
    if any(not (c.isascii() and (c.isalnum() or c in "_.-")) for c in t):
        return ""
    if t[0] in ".-":
        return ""
    return t


def safe_iface(inp):
    name = safe_iface_name(inp.get("iface"))
    return {"ok": bool(name), "iface": name or None, "calls": [], "logs": []}


def detect_iface(inp):
    route = s(inp.get("route"))
    exists = [safe_iface_name(x) for x in lst(inp.get("exists"))]
    exists = [x for x in exists if x]
    for line in route.splitlines():
        parts = line.split()
        if parts and parts[0] == "default" and "dev" in parts:
            idx = parts.index("dev")
            if idx + 1 < len(parts):
                name = safe_iface_name(parts[idx + 1])
                if name:
                    return {"ok": True, "iface": name, "source": "route",
                            "calls": [["run", ["ip", "route", "show", "default"]]], "logs": []}
    for cand in IFACE_CANDIDATES:
        if cand in exists:
            return {"ok": True, "iface": cand, "source": "candidate",
                    "calls": [["run", ["ip", "route", "show", "default"]]], "logs": []}
    if exists:
        return {"ok": True, "iface": exists[0], "source": "exists",
                "calls": [["run", ["ip", "route", "show", "default"]]], "logs": []}
    return {"ok": True, "iface": "eth0", "source": "fallback",
            "calls": [["run", ["ip", "route", "show", "default"]]], "logs": []}


def _port_from_lines(lines):
    for line in lst(lines):
        t = strip(line)
        if not t or t.startswith("#"):
            continue
        parts = t.replace("=", " ").split()
        if len(parts) >= 2 and parts[0].lower() == "port" and parts[1].isdigit():
            return int(parts[1])
    return None


def sshd_config_files(inp):
    paths = [s(p) for p in lst(inp.get("paths")) if s(p)]
    lines = d(inp.get("lines"))
    drop = sorted([p for p in paths if "sshd_config.d" in p])
    main = [p for p in paths if "sshd_config.d" not in p]
    ordered = drop + main
    port = None
    for p in ordered:
        port = _port_from_lines(lines.get(p))
        if port:
            break
    return {"ok": True, "files": ordered, "port": port, "calls": [], "logs": []}


def detect_ssh_port(inp):
    for line in s(inp.get("ss")).splitlines():
        parts = line.split()
        if len(parts) >= 3 and "sshd" in line:
            for tok in parts:
                if ":" in tok:
                    tail = tok.rpartition(":")[2]
                    if tail.isdigit():
                        return {"ok": True, "port": int(tail), "source": "ss",
                                "calls": [["run", ["ss", "-tlnp"]]], "logs": []}
    port = _port_from_lines(s(inp.get("sshd_t")).splitlines())
    if port:
        return {"ok": True, "port": port, "source": "sshd_t",
                "calls": [["run", ["ss", "-tlnp"]], ["run", ["sshd", "-T"]]], "logs": []}
    files = sshd_config_files(inp)
    if files["port"]:
        return {"ok": True, "port": files["port"], "source": "file",
                "calls": [["run", ["ss", "-tlnp"]], ["run", ["sshd", "-T"]]], "logs": []}
    return {"ok": True, "port": 22, "source": "default",
            "calls": [["run", ["ss", "-tlnp"]], ["run", ["sshd", "-T"]]], "logs": []}


def _curl_text(results, key):
    v = results.get(key)
    if isinstance(v, dict):
        if truthy(v.get("error")):
            return ""
        return strip(v.get("text")) or strip(v.get("stdout"))
    return strip(v)


def ip_geo_info(inp):
    results = d(inp.get("curl_results"))
    calls = []
    ip = ""
    for key, url in [("ipify", "https://api.ipify.org"),
                     ("ipsb", "https://api.ip.sb/ip"),
                     ("ipsb6", "https://api.ip.sb/ip")]:
        calls.append(["curl", "-4", url] if key != "ipsb6" else ["curl", url])
        text = _curl_text(results, key)
        if valid_ip(text):
            ip = text
            break
    geo = ""
    for key, url in [("geo_ipsb", "https://api.ip.sb/geoip"),
                     ("geo_ipwho", "https://ipwho.is/")]:
        calls.append(["curl", "-4", url] if key == "geo_ipsb" else ["curl", url])
        raw = results.get(key)
        data = raw if isinstance(raw, dict) and ("city" in raw or "country" in raw) else None
        if data is None:
            text = _curl_text(results, key)
            try:
                data = json.loads(text) if text else None
            except ValueError:
                data = None
        if isinstance(data, dict):
            if data.get("success") is False:
                continue
            city, country = strip(data.get("city")), strip(data.get("country"))
            if city and country:
                geo = "%s, %s" % (city, country)
            else:
                geo = city or country
            if geo:
                break
    return {"ok": True, "ip": ip or None, "geo": geo or None, "calls": calls, "logs": []}


def bark_notify(inp):
    settings = d(inp.get("settings"))
    title, body = s(inp.get("title")), s(inp.get("body"))
    sound = strip(inp.get("sound")) or "alarm"
    if not _present(settings, "device") or not _present(settings, "enc"):
        return {"ok": True, "sent": False, "reason": "missing_credentials",
                "calls": [], "logs": ["Bark 凭据缺失或为占位符，跳过通知"]}
    iv = inp.get("iv")
    iv_hex = strip(iv) if isinstance(iv, str) else ""
    if isinstance(iv, list):
        iv_hex = "".join("%02x" % (integer(x) or 0) for x in iv[:16])
    if len(iv_hex) != 32 or any(c not in "0123456789abcdefABCDEF" for c in iv_hex):
        iv_hex = "0" * 32
    payload = {"title": title, "body": body, "sound": sound,
               "group": strip(settings.get("group")) or "oracle-traffic-guard"}
    server = (strip(settings.get("server")) or BARK_SERVER).rstrip("/")
    calls = [["openssl", "enc", "-aes-256-cbc", "-K", "<enc-key>", "-iv", iv_hex.lower()],
             ["curl", "-X", "POST", server + "/push", "--data-binary", "@-"]]
    if stage(inp) == "network":
        return {"ok": True, "sent": False, "reason": "network", "payload": payload,
                "iv": iv_hex.lower(), "calls": calls,
                "logs": ["Bark 通知失败：%s" % err_text(inp)]}
    openssl = d(inp.get("openssl"))
    cipher = strip(openssl.get("ciphertext")) or "<aes256-cbc-base64>"
    curl = d(inp.get("curl"))
    code = integer(curl.get("code"))
    if code is None:
        text = strip(curl.get("text"))
        try:
            code = integer(d(json.loads(text)).get("code")) if text else None
        except ValueError:
            code = None
    sent = code == 200
    logs = [] if sent else ["Bark 通知失败：code=%s" % (code if code is not None else "unknown")]
    return {"ok": True, "sent": sent, "reason": "ok" if sent else "api",
            "payload": payload, "iv": iv_hex.lower(), "ciphertext": cipher,
            "code": code, "calls": calls, "logs": logs}


def ip_tx_bytes(inp):
    text = s(inp.get("result")) or strip(d(inp.get("result")).get("stdout"))
    lines = text.splitlines()
    value = 0
    for i, line in enumerate(lines):
        if "TX:" in line and i + 1 < len(lines):
            parts = lines[i + 1].split()
            if parts and parts[0].isdigit():
                value = int(parts[0])
            break
    return {"ok": True, "tx_bytes": value,
            "calls": [["run", ["ip", "-s", "link", "show", safe_iface_name(inp.get("iface")) or "eth0"]]],
            "logs": []}


def vnstat_row(inp):
    raw = inp.get("result")
    data = raw if isinstance(raw, dict) else None
    if data is None:
        try:
            data = json.loads(s(raw)) if strip(raw) else None
        except ValueError:
            data = None
    _, year, month = now_parts(inp.get("now"))
    iface = safe_iface_name(inp.get("iface")) or "eth0"
    row = {"found": False, "rx": 0, "tx": 0, "year": year, "month": month, "iface": iface}
    if isinstance(data, dict):
        for item in lst(data.get("interfaces")):
            item = d(item)
            if strip(item.get("name")) != iface:
                continue
            for entry in lst(d(item.get("traffic")).get("month")):
                entry = d(entry)
                date = d(entry.get("date"))
                if integer(date.get("year")) == year and integer(date.get("month")) == month:
                    row = {"found": True, "rx": integer(entry.get("rx")) or 0,
                           "tx": integer(entry.get("tx")) or 0,
                           "year": year, "month": month, "iface": iface}
                    break
            break
    return {"ok": True, "row": row,
            "calls": [["run", ["vnstat", "--json", "-i", iface]]], "logs": []}


def monthly_tx(inp):
    row = d(inp.get("row"))
    tx = integer(row.get("tx")) or 0
    healthy = bool(row.get("found")) and tx > 0
    gib = round_n(tx / float(1024 ** 3), 3) if healthy else 0
    logs = [] if healthy else ["vnstat 数据不健康：found=%s tx=%d" % (bool(row.get("found")), tx)]
    return {"ok": True, "tx_gib": gib, "healthy": healthy, "calls": [], "logs": logs}


def rx_tx(inp):
    row = d(inp.get("row"))
    rx = integer(row.get("rx")) or 0
    tx = integer(row.get("tx")) or 0
    return {"ok": True, "rx_gib": round_n(rx / float(1024 ** 3), 3),
            "tx_gib": round_n(tx / float(1024 ** 3), 3), "calls": [], "logs": []}


def iptables_backend(inp):
    which = d(inp.get("which"))
    v4 = strip(which.get("iptables")) or None
    v6 = strip(which.get("ip6tables")) or None
    logs = []
    if not v4:
        logs.append("未找到 iptables，流量熔断不可用")
    if not v6:
        logs.append("未找到 ip6tables，IPv6 熔断不可用")
    return {"ok": bool(v4), "iptables": v4, "ip6tables": v6, "calls": [], "logs": logs}


def _ensure(inp, tool):
    results = [integer(x) for x in lst(inp.get("results"))]
    results = [x if x is not None else 0 for x in results]
    calls = [[tool, "-N", CHAIN], [tool, "-C", "OUTPUT", "-j", CHAIN]]
    check_rc = results[1] if len(results) > 1 else 1
    if check_rc == 0:
        return {"ok": True, "ensured": True, "calls": calls, "logs": []}
    calls.append([tool, "-I", "OUTPUT", "1", "-j", CHAIN])
    insert_rc = results[2] if len(results) > 2 else 0
    ensured = insert_rc == 0
    logs = [] if ensured else ["插入 %s OUTPUT 跳转失败 rc=%d" % (tool, insert_rc)]
    return {"ok": ensured, "ensured": ensured, "calls": calls, "logs": logs}


def ensure_chain(inp):
    return _ensure(inp, "iptables")


def ensure_chain6(inp):
    return _ensure(inp, "ip6tables")


def circuit_chain_last(inp):
    lines = [strip(x) for x in s(inp.get("rule")).splitlines() if strip(x)]
    last = lines[-1] if lines else ""
    return {"ok": True, "last": last or None,
            "is_drop": last.endswith("-j DROP"), "calls": [], "logs": []}


def circuit_chain_broken(inp):
    state = d(inp.get("state"))
    last = circuit_chain_last(inp)
    tripped = bool(state.get("tripped"))
    broken = tripped != last["is_drop"]
    logs = []
    if broken:
        logs.append("熔断状态与规则不一致：state_tripped=%s rule_drop=%s，以规则为准"
                    % (tripped, last["is_drop"]))
    return {"ok": True, "broken": broken, "tripped": last["is_drop"],
            "state_tripped": tripped, "last": last["last"], "calls": [], "logs": logs}


def save_rules(inp):
    which = d(inp.get("which"))
    tool = strip(inp.get("tool")) or "iptables"
    if not strip(which.get(tool)):
        return {"ok": False, "saved": False, "calls": [],
                "logs": ["未找到 %s-save，跳过保存规则" % tool]}
    r = d(inp.get("result"))
    rc = integer(r.get("returncode")) or 0
    saved = rc == 0
    logs = [] if saved else ["保存 %s 规则失败 rc=%d %s" % (tool, rc, strip(r.get("stderr")))]
    return {"ok": saved, "saved": saved,
            "calls": [["run", [tool + "-save"]]], "logs": logs}


def bark_server_ips(inp):
    if stage(inp) == "network":
        return {"ok": True, "ips": [], "calls": [["getaddrinfo", "api.day.app"]],
                "logs": ["解析 Bark 服务器 IP 失败：%s" % err_text(inp)]}
    ips = []
    for item in lst(inp.get("infos")):
        ip = strip(item) or strip(d(item).get("address"))
        if valid_ip(ip) and ip not in ips:
            ips.append(ip)
    return {"ok": True, "ips": ips, "calls": [["getaddrinfo", "api.day.app"]], "logs": []}


def _trip_rules(ssh_port, bark_ips):
    v4 = [["-A", CHAIN, "-o", "lo", "-j", "RETURN"],
          ["-A", CHAIN, "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "RETURN"],
          ["-A", CHAIN, "-p", "tcp", "--sport", str(ssh_port), "-j", "RETURN"],
          ["-A", CHAIN, "-d", "10.0.0.0/8", "-j", "RETURN"],
          ["-A", CHAIN, "-d", "172.16.0.0/12", "-j", "RETURN"],
          ["-A", CHAIN, "-d", "192.168.0.0/16", "-j", "RETURN"]]
    for dns in DNS_V4:
        v4.append(["-A", CHAIN, "-d", dns, "-p", "udp", "--dport", "53", "-j", "RETURN"])
        v4.append(["-A", CHAIN, "-d", dns, "-p", "tcp", "--dport", "53", "-j", "RETURN"])
    for ip in bark_ips:
        if valid_ipv4(ip):
            v4.append(["-A", CHAIN, "-d", ip, "-p", "tcp", "--dport", "443", "-j", "RETURN"])
    v4.append(["-A", CHAIN, "-j", "DROP"])
    v6 = [["-A", CHAIN, "-o", "lo", "-j", "RETURN"],
          ["-A", CHAIN, "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "RETURN"],
          ["-A", CHAIN, "-p", "tcp", "--sport", str(ssh_port), "-j", "RETURN"],
          ["-A", CHAIN, "-d", "fc00::/7", "-j", "RETURN"],
          ["-A", CHAIN, "-d", "fe80::/10", "-j", "RETURN"]]
    for dns in DNS_V6:
        v6.append(["-A", CHAIN, "-d", dns, "-p", "udp", "--dport", "53", "-j", "RETURN"])
        v6.append(["-A", CHAIN, "-d", dns, "-p", "tcp", "--dport", "53", "-j", "RETURN"])
    for ip in bark_ips:
        if valid_ipv6(ip):
            v6.append(["-A", CHAIN, "-d", ip, "-p", "tcp", "--dport", "443", "-j", "RETURN"])
    v6.append(["-A", CHAIN, "-j", "DROP"])
    return v4, v6


def trip_circuit(inp):
    state = copy.deepcopy(d(inp.get("state")))
    results = d(inp.get("results"))
    backend = iptables_backend({"which": results.get("which") or inp.get("which")})
    logs = list(backend["logs"])
    calls = []
    ensure4 = _ensure({"results": results.get("ensure_v4")}, "iptables")
    calls += ensure4["calls"]
    if not backend["iptables"] or not ensure4["ensured"]:
        logs += ensure4["logs"]
        return {"ok": False, "tripped": False, "state": state, "calls": calls, "logs": logs}
    ensure6 = _ensure({"results": results.get("ensure_v6")}, "ip6tables")
    calls += ensure6["calls"]
    v6_ok = bool(backend["ip6tables"]) and ensure6["ensured"]
    if not v6_ok:
        logs.append("IPv6 熔断不可用，仅熔断 IPv4")
        logs += ensure6["logs"]
    ssh_port = integer(inp.get("ssh_port")) or 22
    bark_ips = bark_server_ips({"infos": inp.get("bark_ips")})["ips"]
    rx = num(inp.get("rx_gib")) or 0
    tx = num(inp.get("tx_gib")) or 0
    reason = strip(inp.get("reason")) or "流量超限"
    body = ("%s\nIP：%s\n位置：%s\n本月流量 RX %.3f GiB / TX %.3f GiB，SSH 端口 %d 仍可连入"
            % (reason, strip(inp.get("ip")) or "未知", strip(inp.get("geo")) or "未知",
               float(rx), float(tx), ssh_port))
    calls.append(["bark_notify", "⚠️ 流量熔断", body, "alarm"])
    v4_rules, v6_rules = _trip_rules(ssh_port, bark_ips)
    for rule in v4_rules:
        calls.append(["iptables"] + rule)
    if v6_ok:
        for rule in v6_rules:
            calls.append(["ip6tables"] + rule)
    ts, year, month = now_parts(inp.get("now"))
    state.update({"tripped": True, "reason": reason, "tripped_at": ts,
                  "month": "%04d-%02d" % (year, month)})
    calls.append(["write_json", CIRCUIT_PATH, copy.deepcopy(state)])
    calls.append(["save_rules", "iptables"])
    if v6_ok:
        calls.append(["save_rules", "ip6tables"])
    logs.append("流量熔断已触发：%s" % reason)
    return {"ok": True, "tripped": True, "v6_tripped": v6_ok, "state": state,
            "rules_v4": v4_rules, "rules_v6": v6_rules if v6_ok else [],
            "bark_body": body, "calls": calls, "logs": logs}


def reset_circuit(inp):
    calls = [["iptables", "-F", CHAIN], ["ip6tables", "-F", CHAIN],
             ["iptables", "-A", CHAIN, "-j", "RETURN"],
             ["ip6tables", "-A", CHAIN, "-j", "RETURN"],
             ["unlink", CIRCUIT_PATH], ["save_rules", "iptables"],
             ["save_rules", "ip6tables"]]
    logs = ["流量熔断已解除"]
    if stage(inp) == "os":
        logs.append("删除熔断状态文件失败：%s" % err_text(inp))
    return {"ok": True, "reset": True,
            "state": {"tripped": False, "limited": False}, "calls": calls, "logs": logs}


def rate_limited(inp):
    text = s(inp.get("result")) or strip(d(inp.get("result")).get("stdout"))
    limited = "tbf" in text
    return {"ok": True, "limited": limited,
            "calls": [["run", ["tc", "qdisc", "show", "dev",
                                safe_iface_name(inp.get("iface")) or "eth0"]]], "logs": []}


def safe_rate(inp):
    t = strip(inp.get("value")).lower().replace(" ", "")
    ok = False
    for unit in ("kbit", "mbit", "gbit"):
        if t.endswith(unit) and t[:-len(unit)].isdigit() and int(t[:-len(unit)]) > 0:
            ok = True
    return {"ok": True, "rate": t if ok else "%dkbit" % RATE_KBIT,
            "valid": ok, "calls": [], "logs": []}


def apply_rate_limit(inp):
    iface = safe_iface_name(inp.get("iface")) or "eth0"
    rate = safe_rate({"value": inp.get("rate")})["rate"]
    results = [integer(x) for x in lst(inp.get("results"))]
    add_rc = results[1] if len(results) > 1 else (results[0] if results else 0)
    if add_rc is None:
        add_rc = 0
    calls = [["tc", "qdisc", "del", "dev", iface, "root"],
             ["tc", "qdisc", "add", "dev", iface, "root", "tbf", "rate", rate,
              "burst", "32kb", "latency", "400ms"]]
    geo = d(inp.get("ip_geo"))
    rx_tx_v = d(inp.get("rx_tx"))
    if add_rc != 0:
        calls.append(["bark_notify", "⚠️ 流量限速失败",
                      "tc 限速失败 rc=%d" % add_rc, "alarm"])
        return {"ok": False, "limited": False, "rate": rate, "calls": calls,
                "logs": ["应用流量限速失败 rc=%d" % add_rc]}
    body = ("已限速至 %s\nIP：%s\n位置：%s\n本月流量 RX %.3f GiB / TX %.3f GiB"
            % (rate, strip(geo.get("ip")) or "未知", strip(geo.get("geo")) or "未知",
               float(num(rx_tx_v.get("rx_gib")) or 0), float(num(rx_tx_v.get("tx_gib")) or 0)))
    calls.append(["bark_notify", "⚠️ 流量限速", body, "alarm"])
    return {"ok": True, "limited": True, "rate": rate, "bark_body": body,
            "calls": calls, "logs": ["流量已限速至 %s" % rate]}


def reset_rate_limit(inp):
    iface = safe_iface_name(inp.get("iface")) or "eth0"
    return {"ok": True, "limited": False,
            "calls": [["tc", "qdisc", "del", "dev", iface, "root"]],
            "logs": ["流量限速已解除"]}


def run_selfheal(inp):
    if not truthy(inp.get("exists")):
        return {"ok": True, "ran": False, "calls": [],
                "logs": ["自愈脚本不存在，跳过：%s" % SELFHEAL_PATH]}
    r = d(inp.get("result"))
    rc = integer(r.get("returncode")) or 0
    logs = []
    if stage(inp) == "os" or rc != 0:
        logs.append("自愈脚本执行失败 rc=%d %s" % (rc, err_text(inp, strip(r.get("stderr")))))
    return {"ok": rc == 0 and stage(inp) != "os", "ran": True, "returncode": rc,
            "calls": [["run", ["bash", SELFHEAL_PATH], "timeout", 120]], "logs": logs}


def traffic_check(inp):
    state = copy.deepcopy(d(inp.get("state")))
    ts, year, month = now_parts(inp.get("now"))
    month_key = "%04d-%02d" % (year, month)
    calls = [["run_selfheal"], ["ensure_chain"], ["ensure_chain6"]]
    logs = []
    if state.get("month") != month_key:
        state = {"month": month_key, "notified_stages": [], "health_streak": 0,
                 "tripped": False, "limited": False}
        logs.append("新月份，重置流量状态：%s" % month_key)
    notified = [integer(x) for x in lst(state.get("notified_stages"))]
    notified = [x for x in notified if x is not None]
    streak = integer(state.get("health_streak")) or 0
    tx = float(num(inp.get("tx_gib")) or 0)
    rx = float(num(inp.get("rx_gib")) or 0)
    limit = float(num(inp.get("limit_gib")) or LIMIT_GIB)
    mode = integer(inp.get("mode"))
    if mode is None:
        mode = MODE
    healthy = truthy(inp.get("health"))
    actions = []
    if not healthy:
        streak += 1
        logs.append("流量数据不健康，连续 %d 次" % streak)
        if streak == 1 or streak >= HEALTH_ESCALATE:
            calls.append(["bark_notify", "⚠️ 流量监控异常",
                          "vnstat 数据不健康，连续 %d 次" % streak, "alarm"])
            actions.append("health_bark")
    else:
        streak = 0
        pct = round_n(tx / limit * 100 if limit > 0 else 0, 1)
        if tx >= limit and not state.get("tripped") and not state.get("limited"):
            geo = d(inp.get("ip_geo"))
            if mode == 0:
                calls.append(["trip_circuit", "本月流量 %.3f GiB 已达上限 %.3f GiB" % (tx, limit)])
                state["tripped"] = True
                actions.append("trip")
            elif mode == 1:
                calls.append(["apply_rate_limit", "%dkbit" % RATE_KBIT])
                state["limited"] = True
                actions.append("rate_limit")
            else:
                calls.append(["bark_notify", "⚠️ 流量超限",
                              "本月流量 %.3f GiB 已达上限 %.3f GiB（IP %s，%s）"
                              % (tx, limit, strip(geo.get("ip")) or "未知",
                                 strip(geo.get("geo")) or "未知"), "alarm"])
                actions.append("notify_only")
        else:
            for st in STAGES:
                if pct >= st and st not in notified:
                    notified.append(st)
                    calls.append(["bark_notify", "流量提醒",
                                  "本月流量已达上限的 %d%%（%.3f / %.3f GiB）" % (st, tx, limit),
                                  "bell"])
                    actions.append("stage_%d" % st)
                    break
    if truthy(inp.get("broken")):
        logs.append("检测到熔断链状态不一致，以规则为准")
        state["tripped"] = bool(inp.get("chain_tripped"))
    state["notified_stages"] = sorted(notified, reverse=True)
    state["health_streak"] = streak
    state["tx_gib"] = round_n(tx, 3)
    state["rx_gib"] = round_n(rx, 3)
    state["healthy"] = healthy
    state["checked_at"] = ts
    calls.append(["write_json", STATE_PATH, copy.deepcopy(state)])
    return {"ok": True, "state": state, "actions": actions,
            "percent": round_n(tx / limit * 100 if limit > 0 else 0, 1),
            "calls": calls, "logs": logs}


def traffic_status(inp):
    state = d(inp.get("state"))
    tx = float(num(state.get("tx_gib")) or 0)
    rx = float(num(state.get("rx_gib")) or 0)
    limit = float(num(inp.get("limit_gib")) or LIMIT_GIB)
    pct = round_n(tx / limit * 100 if limit > 0 else 0, 1)
    lines = ["月份：%s" % (strip(state.get("month")) or "未知"),
             "本月流量：RX %.3f GiB / TX %.3f GiB" % (rx, tx),
             "上限：%.3f GiB（已用 %.1f%%）" % (limit, pct),
             "熔断：%s" % ("已触发" if state.get("tripped") else "未触发"),
             "限速：%s" % ("已限速" if state.get("limited") else "未限速"),
             "健康：%s" % ("正常" if state.get("healthy") else "异常"),
             "已通知阶段：%s" % (", ".join(str(x) for x in lst(state.get("notified_stages"))) or "无")]
    return {"ok": True, "lines": lines, "text": "\n".join(lines), "calls": [], "logs": []}


def traffic_main(inp):
    args = [strip(a) for a in lst(inp.get("args"))]
    cmd = args[0] if args and args[0] in ("status", "test", "trip", "reset", "check") else "check"
    calls = {"status": [["traffic_status"]],
             "test": [["bark_notify", "流量守护测试", "测试通知", "bell"]],
             "trip": [["trip_circuit", "手动触发"]],
             "reset": [["reset_circuit"], ["reset_rate_limit"]],
             "check": [["traffic_check"]]}[cmd]
    return {"ok": True, "command": cmd, "calls": calls, "logs": []}


OPS = {
    "traffic_guard_constants": traffic_guard_constants,
    "read_bark_config": read_bark_config,
    "load_bark_settings": load_bark_settings,
    "traffic_log": traffic_log,
    "run_command": run_command,
    "safe_iface": safe_iface,
    "detect_iface": detect_iface,
    "sshd_config_files": sshd_config_files,
    "detect_ssh_port": detect_ssh_port,
    "ip_geo_info": ip_geo_info,
    "bark_notify": bark_notify,
    "ip_tx_bytes": ip_tx_bytes,
    "vnstat_month_row": vnstat_row,
    "monthly_tx_gib": monthly_tx,
    "rx_tx_gib": rx_tx,
    "iptables_backend": iptables_backend,
    "ensure_circuit_chain": ensure_chain,
    "ensure_circuit_chain6": ensure_chain6,
    "circuit_chain_last": circuit_chain_last,
    "circuit_chain_broken": circuit_chain_broken,
    "save_iptables_rules": save_rules,
    "bark_server_ips": bark_server_ips,
    "trip_circuit": trip_circuit,
    "reset_circuit": reset_circuit,
    "rate_limited": rate_limited,
    "safe_rate_value": safe_rate,
    "apply_rate_limit": apply_rate_limit,
    "reset_rate_limit": reset_rate_limit,
    "run_selfheal": run_selfheal,
    "traffic_check": traffic_check,
    "traffic_status": traffic_status,
    "traffic_main": traffic_main,
}
