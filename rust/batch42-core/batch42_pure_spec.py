#!/usr/bin/env python3
"""batch42 pure spec: web/security (VERSION 3.42). Synthetic data only."""
import hashlib
import hmac
import ipaddress
import re
import urllib.parse

V4_BLOCKED = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
              "169.254.0.0/16", "127.0.0.0/8", "0.0.0.0/8", "100.64.0.0/10"]
V6_BLOCKED = ["::1/128", "fe80::/10", "fc00::/7"]


def ip_blocked(ip, allow_loopback=False):
    try:
        addr = ipaddress.ip_address(ip)
    except Exception:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if allow_loopback and isinstance(addr, ipaddress.IPv4Address) \
            and addr in ipaddress.ip_network("127.0.0.0/8"):
        return False
    nets = V4_BLOCKED if isinstance(addr, ipaddress.IPv4Address) else V6_BLOCKED
    return any(addr in ipaddress.ip_network(n) for n in nets)


def _resolved_check(host, allow_loopback, fail_closed, resolved, dns_word):
    if resolved is None:
        if fail_closed:
            return [True, f"{dns_word} {host} 解析失败，无法确认目标不是内网地址"]
        return [False, ""]
    for ip in resolved if isinstance(resolved, list) else []:
        if ip_blocked(ip, allow_loopback):
            return [True, f"主机 {host} 解析到内网地址 {ip}，禁止访问"]
    return [False, ""]


def blocked_url(url, allow_loopback=False, fail_closed=True, resolved=None):
    if not url or not isinstance(url, str):
        return [True, "地址为空"]
    try:
        parsed = urllib.parse.urlparse(url.strip())
        host = parsed.hostname
        _ = parsed.port  # invalid port raises here
    except Exception:
        return [True, "地址无法解析"]
    if not host or not host.strip():
        return [True, "地址缺少主机名"]
    host = host.strip().lower()
    if ip_blocked(host, allow_loopback):
        return [True, f"主机 {host} 属于内网段，禁止访问"]
    return _resolved_check(host, allow_loopback, fail_closed, resolved, "域名")


def blocked_host(host, allow_loopback=False, fail_closed=True, resolved=None):
    if not host or not isinstance(host, str) or not host.strip():
        return [True, "主机为空"]
    host = host.strip().lower()
    if ip_blocked(host, allow_loopback):
        return [True, f"主机 {host} 属于内网段，禁止访问"]
    return _resolved_check(host, allow_loopback, fail_closed, resolved, "主机")


def resolve_validated(host, allow_loopback=False, resolved=None):
    if not host or not isinstance(host, str) or not host.strip():
        return [False, "主机为空"]
    host = host.strip().lower()
    if ip_blocked(host, allow_loopback):
        return [False, f"主机 {host} 属于内网段，禁止访问"]
    if resolved is None:
        return [False, f"域名 {host} 解析失败，无法确认目标不是内网地址"]
    out = []
    for ip in resolved if isinstance(resolved, list) else []:
        if ip_blocked(ip, allow_loopback):
            return [False, f"主机 {host} 解析到内网地址 {ip}，禁止访问"]
        if ip not in out:
            out.append(ip)
    if not out:
        return [False, f"域名 {host} 未解析到任何地址"]
    return [True, out]


_OCID_RE = re.compile(r"ocid1\.[a-z0-9_]+\.oc1\.[a-z0-9.\-_]+")
_PATH_RE = re.compile(r"(?<![\w.])/(?:[\w.\-]+/)+[\w.\-]*")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w\-]+(?:\.[\w\-]+)+")


def sanitize_error_text(text):
    if not text:
        return ""
    s = str(text)
    s = _OCID_RE.sub("[OCID]", s)
    s = _PATH_RE.sub("[路径]", s)
    s = _EMAIL_RE.sub("[邮箱]", s)
    return s


def client_ip(direct, forwarded, trusted=None):
    if trusted is None:
        trusted = ["127.0.0.1", "::1"]
    if direct and direct in trusted:
        parts = [p.strip() for p in str(forwarded or "").split(",") if p.strip()]
        if parts:
            return parts[-1]
    return direct or ""


def csrf_token(session, secret):
    if not session:
        return ""
    return hmac.new(str(secret).encode("utf-8"),
                    ("csrf:" + str(session)).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def verify_csrf(session, token, secret):
    if not session or not token:
        return False
    return hmac.compare_digest(str(token), csrf_token(session, secret))


def content_disposition(filename):
    name = str(filename) if filename else "download"
    ascii_name = "".join(
        c if 0x20 <= ord(c) <= 0x7e and c not in '"\\' else "_" for c in name)
    if not ascii_name:
        ascii_name = "download"
    quoted = urllib.parse.quote(name, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"


def audit_line(action, username, detail):
    return f"AUDIT user={username or '-'} action={action} {detail or ''}"


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "ip_blocked":
        return ip_blocked(g("ip"), g("allow_loopback"))
    if op == "blocked_url":
        return blocked_url(g("url"), g("allow_loopback"), g("fail_closed"),
                           g("resolved"))
    if op == "blocked_host":
        return blocked_host(g("host"), g("allow_loopback"), g("fail_closed"),
                            g("resolved"))
    if op == "resolve_validated":
        return resolve_validated(g("host"), g("allow_loopback"), g("resolved"))
    if op == "sanitize_error_text":
        return sanitize_error_text(g("text"))
    if op == "client_ip":
        return client_ip(g("direct"), g("forwarded"), g("trusted"))
    if op == "csrf_token":
        return csrf_token(g("session"), g("secret"))
    if op == "verify_csrf":
        return verify_csrf(g("session"), g("token"), g("secret"))
    if op == "content_disposition":
        return content_disposition(g("filename"))
    if op == "audit_line":
        return audit_line(g("action"), g("username"), g("detail"))
    raise KeyError(op)
