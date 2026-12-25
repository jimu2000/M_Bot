#!/usr/bin/env python3
"""Reconstructed pure-logic spec: instance_credentials (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Fake passwords/IP only, no crypto.
"""
import copy
import re
from datetime import datetime, timezone

DEFAULT_MAX_AGE = 604800


def is_encrypted(value):
    return isinstance(value, str) and value.startswith("enc:v1:")


def validate_root_password_strength(password):
    if not isinstance(password, str):
        password = ""
    if len(password) < 12:
        return [False, f"root 密码太短（{len(password)} 位，至少 12 位）"]
    if (any(not (0x21 <= ord(c) <= 0x7E) for c in password)
            or "`" in password or "\\" in password):
        return [False,
                "root 密码只能用可打印 ASCII 字符（不含空白、反引号、反斜杠）"]
    if not any(c.isalpha() for c in password) or \
            not any(c.isdigit() for c in password):
        return [False, "root 密码至少要同时含字母与数字"]
    return [True, ""]


def names_by_ip(data):
    out = {}
    if not isinstance(data, dict):
        return out
    for entry in data.values():
        if isinstance(entry, dict) and entry.get("ip"):
            out[str(entry["ip"])] = entry.get("instance_name") or ""
    return out


def credential_tail(instance_id):
    return str(instance_id or "?")[-4:]


def valid_port(port):
    try:
        value = int(port)
    except (TypeError, ValueError, OverflowError):
        return None
    if not 1 <= value <= 65535:
        return None
    return value


def _base(data):
    return copy.deepcopy(data) if isinstance(data, dict) else {}


def _old(data, instance_id):
    entry = data.get(instance_id) if isinstance(data, dict) else None
    return entry if isinstance(entry, dict) else {}


def save_credential(data, instance_id, password, ip, name, ssh_port,
                    updated_at):
    if not instance_id or not password:
        return data
    base = _base(data)
    old = _old(base, instance_id)
    port = valid_port(ssh_port)
    if port is None:
        port = valid_port(old.get("ssh_port"))
    base[instance_id] = {
        "ip": ip or old.get("ip") or None,
        "root_password": password,
        "updated_at": updated_at,
        "instance_name": name or old.get("instance_name") or None,
        "ssh_port": port,
    }
    return base


def get_ssh_port(entry):
    if not entry or not isinstance(entry, dict):
        return None
    if entry.get("ssh_port") is None:
        return None
    return valid_port(entry.get("ssh_port"))


def update_ssh_port(data, instance_id, ssh_port, ip, name, updated_at):
    if not instance_id or ssh_port is None:
        return [data, False]
    value = valid_port(ssh_port)
    if value is None:
        return [data, False]
    base = _base(data)
    entry = base.get(instance_id)
    if not isinstance(entry, dict):
        entry = {"ip": ip or None, "root_password": None,
                 "instance_name": name or None}
        base[instance_id] = entry
    if entry.get("ssh_port") == value and not ip:
        return [base, True]
    entry["ssh_port"] = value
    if ip:
        entry["ip"] = ip
    if name:
        entry["instance_name"] = name
    entry["updated_at"] = updated_at
    return [base, True]


def update_ip(data, instance_id, ip, updated_at):
    if not instance_id or not ip or not isinstance(data, dict) \
            or instance_id not in data \
            or not isinstance(data.get(instance_id), dict):
        return data
    base = _base(data)
    base[instance_id]["ip"] = ip
    base[instance_id]["updated_at"] = updated_at
    return base


def delete_credential(data, instance_id):
    if not instance_id or not isinstance(data, dict) \
            or instance_id not in data:
        return data
    base = _base(data)
    del base[instance_id]
    return base


def prune_credentials(data, keep_ids):
    if not isinstance(data, dict):
        return [data, 0]
    keep = set(keep_ids or [])
    base = _base(data)
    deleted = 0
    for key in list(base):
        entry = base[key]
        if key not in keep and not (isinstance(entry, dict)
                                    and entry.get("pending_grab")):
            del base[key]
            deleted += 1
    return [base, deleted]


def pending_key(ref):
    return f"pending:{ref}"


def pending_expired(entry, now_epoch, max_age):
    if not isinstance(entry, dict):
        return False
    updated = entry.get("updated_at")
    if not isinstance(updated, str) or not updated:
        return False
    try:
        created = datetime.fromisoformat(updated.replace("Z", "+00:00")
                                         .replace("z", "+00:00"))
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if max_age is None:
        max_age = DEFAULT_MAX_AGE
    try:
        return float(now_epoch) - created.timestamp() > float(max_age)
    except (TypeError, ValueError, OverflowError):
        return False


def prune_pending(data, now_epoch, max_age):
    if not isinstance(data, dict):
        return [data, 0]
    base = _base(data)
    deleted = 0
    for key in list(base):
        if isinstance(key, str) and key.startswith("pending:") \
                and pending_expired(base[key], now_epoch, max_age):
            del base[key]
            deleted += 1
    return [base, deleted]


def valid_pending_ref(ref):
    return isinstance(ref, str) and \
        re.fullmatch(r"[A-Za-z0-9_-]{8,64}", ref) is not None


def dispatch(op, inp):
    inp = inp or {}
    if op == "is_encrypted":
        return is_encrypted(inp.get("value"))
    if op == "validate_root_password_strength":
        return validate_root_password_strength(inp.get("password"))
    if op == "names_by_ip":
        return names_by_ip(inp.get("data"))
    if op == "credential_tail":
        return credential_tail(inp.get("instance_id"))
    if op == "valid_port":
        return valid_port(inp.get("port"))
    if op == "save_credential":
        return save_credential(inp.get("data"), inp.get("instance_id"),
                               inp.get("password"), inp.get("ip"),
                               inp.get("name"), inp.get("ssh_port"),
                               inp.get("updated_at"))
    if op == "get_ssh_port":
        return get_ssh_port(inp.get("entry"))
    if op == "update_ssh_port":
        return update_ssh_port(inp.get("data"), inp.get("instance_id"),
                               inp.get("ssh_port"), inp.get("ip"),
                               inp.get("name"), inp.get("updated_at"))
    if op == "update_ip":
        return update_ip(inp.get("data"), inp.get("instance_id"),
                         inp.get("ip"), inp.get("updated_at"))
    if op == "delete_credential":
        return delete_credential(inp.get("data"), inp.get("instance_id"))
    if op == "prune_credentials":
        return prune_credentials(inp.get("data"), inp.get("keep_ids"))
    if op == "pending_key":
        return pending_key(inp.get("ref"))
    if op == "pending_expired":
        return pending_expired(inp.get("entry"), inp.get("now_epoch"),
                               inp.get("max_age"))
    if op == "prune_pending":
        return prune_pending(inp.get("data"), inp.get("now_epoch"),
                             inp.get("max_age"))
    if op == "valid_pending_ref":
        return valid_pending_ref(inp.get("ref"))
    raise ValueError(f"unknown op {op}")
