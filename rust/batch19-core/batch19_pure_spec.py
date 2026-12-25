#!/usr/bin/env python3
"""Reconstructed pure-logic spec: dd_init (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Fake IP/password only.
"""
import copy

DEFAULT_SSH_PORT = 16789
FORBIDDEN = set("'\":;|$`\\<>(){}[]!#*?~\n\r\t ")


def parse_protected_dd_env(raw):
    if not isinstance(raw, str):
        return [[], False]
    items = [p.strip() for p in raw.split(",")]
    items = [p for p in items if p]
    if not items:
        return [[], False]
    if len(items) == 1 and items[0].lower() == "none":
        return [[], True]
    return [sorted(set(items)), True]


def is_protected_dd_ip(ip, protected):
    text = ip.strip() if isinstance(ip, str) else ""
    if not isinstance(protected, (list, tuple, set)):
        return False
    return text in protected


def _py_repr(value):
    if isinstance(value, str):
        body = value.replace("\\", "\\\\").replace("'", "\\'")
        body = body.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        return "'" + body + "'"
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


def validate_ssh_port(port):
    if isinstance(port, bool):
        return [False, f"SSH 端口无效：{_py_repr(port)}"]
    try:
        value = int(str(port).strip())
    except (TypeError, ValueError, OverflowError):
        return [False, f"SSH 端口无效：{_py_repr(port)}"]
    if not 1 <= value <= 65535:
        return [False, f"SSH 端口超出范围 1-65535：{_py_repr(port)}"]
    return [True, value]


def normalize_ssh_port(port):
    if port is None or (isinstance(port, str) and not port.strip()):
        return [True, DEFAULT_SSH_PORT]
    return validate_ssh_port(port)


def ssh_ports_to_try(recorded):
    ports = []
    if recorded is not None and not (
            isinstance(recorded, str) and not recorded.strip()):
        ok, value = validate_ssh_port(recorded)
        if ok:
            ports.append(value)
    for p in (DEFAULT_SSH_PORT, 22):
        if p not in ports:
            ports.append(p)
    return ports


def normalize_fingerprint(fp):
    if fp is None:
        return ""
    if isinstance(fp, (list, tuple)):
        try:
            return bytes(fp).hex()
        except (TypeError, ValueError, OverflowError):
            return ""
    return str(fp).replace(":", "").replace(" ", "").lower()


def host_key_label(host, port):
    if port is not None:
        return f"{host}:{port}"
    return str(host)


def pin_host_key(store, host, port, fingerprint, expected):
    label = host_key_label(host, port)
    fp = normalize_fingerprint(fingerprint)
    if not fp:
        return [False, f"主机 {label} 未返回 host key 指纹", store]
    if expected is not None:
        if normalize_fingerprint(expected) != fp:
            return [False,
                    f"主机 {label} 的 host key 指纹与预期不一致 "
                    "（可能中间人攻击），已拒绝连接", store]
        return [True, fp, store]
    if store is None:
        return [True, fp, None]
    if not isinstance(store, dict):
        store = {}
    if label not in store:
        new = copy.deepcopy(store)
        new[label] = fp
        return [True, fp, new]
    old = normalize_fingerprint(store.get(label))
    if old != fp:
        return [False,
                f"主机 {label} 的 host key 指纹变了"
                f"（已钉住 {old[:16]}…，现为 {fp[:16]}…），"
                "可能中间人攻击，已停止轮询", store]
    return [True, fp, store]


def drop_host_key(store, ip, port):
    if not store or not isinstance(store, dict):
        return [False, store]
    key = f"{ip}:{port}"
    if key not in store:
        return [False, store]
    new = copy.deepcopy(store)
    del new[key]
    return [True, new]


def validate_dd_password(password):
    if not isinstance(password, str) or not password:
        return [False, "DD root 密码不能为空"]
    bad = sorted({c for c in password if c in FORBIDDEN})
    if bad:
        return [False,
                f"DD root 密码含不允许的字符（{''.join(bad)}），"
                "请用 UUID 形式密码"]
    if any(ord(c) < 32 or ord(c) == 127 for c in password):
        return [False, "DD root 密码不得含控制字符"]
    return [True, password]


def dispatch(op, inp):
    inp = inp or {}
    if op == "parse_protected_dd_env":
        return parse_protected_dd_env(inp.get("raw"))
    if op == "is_protected_dd_ip":
        return is_protected_dd_ip(inp.get("ip"), inp.get("protected"))
    if op == "validate_ssh_port":
        return validate_ssh_port(inp.get("port"))
    if op == "normalize_ssh_port":
        return normalize_ssh_port(inp.get("port"))
    if op == "ssh_ports_to_try":
        return ssh_ports_to_try(inp.get("recorded"))
    if op == "normalize_fingerprint":
        return normalize_fingerprint(inp.get("fingerprint"))
    if op == "host_key_label":
        return host_key_label(inp.get("host"), inp.get("port"))
    if op == "pin_host_key":
        return pin_host_key(inp.get("store"), inp.get("host"),
                            inp.get("port"), inp.get("fingerprint"),
                            inp.get("expected"))
    if op == "drop_host_key":
        return drop_host_key(inp.get("store"), inp.get("ip"),
                             inp.get("port"))
    if op == "validate_dd_password":
        return validate_dd_password(inp.get("password"))
    raise ValueError(f"unknown op {op}")
