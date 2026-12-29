#!/usr/bin/env python3
"""Differential test: Rust state-file binary vs Python reference below.

The reference re-implements the same pure semantics extracted from
tgbot/_secure_io.py, tgbot/task_store.py, tgbot/instance_credentials.py,
web/auth_store.py, mbot_config.py, tgbot/boot_form.py,
tgbot/handlers_extra.py and tgbot/config.py (see ../README.md).
All fixture values are placeholders; no real credentials/IPs/OCIDs.

Usage: python3 differential.py [path-to-state-file-binary]
Default binary: ../target/release/state-file (build first).
Exit 0 iff every case matches (full result dict for success cases,
error envelope + exit 2 for bad-input cases).
"""
import ipaddress
import itertools
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OPS = [
    "atomic_write_plan", "secure_path_ok", "file_mode_plan",
    "stale_temp_plan", "credential_record_validate",
    "pending_credential_validate", "task_record_validate",
    "auth_record_validate", "preset_validate", "region_plan_validate",
    "config_value_validate",
]
KNOWN_TEMP_PREFIXES = [".mbot-", ".cf-config-", ".task-", ".bark-",
                       ".paid-", ".monitor-", ".mbot-config-"]
STALE_TEMP_PREFIXES = KNOWN_TEMP_PREFIXES[:6]
RESERVED_KEYS = {
    "calls", "logs", "action", "command", "cmd", "shell", "exec",
    "execute", "callback", "subprocess", "system", "eval", "url",
    "root_password", "password", "passwd", "token", "api_key", "apikey",
    "secret", "private_key", "credential", "credentials",
    "authorization", "bearer", "cookie", "key", "grab_spec", "signature",
    "pass_phrase", "passphrase", "client_secret", "session_token",
    "access_token",
}


class BadInput(Exception):
    pass


def result(issues, warnings, extra):
    out = {"ok": True, "valid": not issues, "issues": issues,
           "warnings": warnings}
    out.update(extra)
    return out


def round_ms(x):
    scaled = x * 1000.0
    r = math.floor(scaled + 0.5) if scaled >= 0 else math.ceil(scaled - 0.5)
    return r / 1000.0


def octal(mode):
    return format(mode, "04o") if 0 <= mode <= 0o777 else ""


def has_control(text):
    return any(ord(c) < 0x20 or ord(c) == 0x7F for c in text)


# ---------- envelope / secret scan ----------

def reserved_key(key):
    norm = key.lower().replace("-", "_")
    if norm in RESERVED_KEYS:
        return True
    return not norm.startswith("has_") and norm.endswith(
        ("_password", "_token", "_secret", "_api_key"))


def secret_string(text):
    lower = text.lower()
    if ("private key" in lower or "private_key" in lower
            or "-----begin" in lower or "enc:v1:" in lower):
        return True
    idx = 0
    while True:
        pos = lower.find("bearer", idx)
        if pos < 0:
            break
        j = pos + len("bearer")
        while j < len(lower) and lower[j] in " \t:=\"'":
            j += 1
        k = j
        while k < len(lower) and lower[k] not in " \t\n\r\"',}]":
            k += 1
        if k - j >= 16:
            return True
        idx = pos + len("bearer")
    for kw in ("token", "api_key", "api-key", "apikey", "password",
               "passwd", "secret"):
        idx = 0
        while True:
            pos = lower.find(kw, idx)
            if pos < 0:
                break
            j = pos + len(kw)
            while j < len(lower) and lower[j] in " \t":
                j += 1
            if j < len(lower) and lower[j] in ":=":
                j += 1
                while j < len(lower) and lower[j] in " \t\"'":
                    j += 1
                k = j
                while k < len(lower) and lower[k] not in " \t\n\r\"',}]":
                    k += 1
                if k - j >= 8:
                    return True
            idx = pos + len(kw)
    return False


def scan_secrets(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if reserved_key(k):
                raise BadInput("bad_input: reserved or secret field rejected")
            scan_secrets(v)
    elif isinstance(value, list):
        for v in value:
            scan_secrets(v)
    elif isinstance(value, str) and secret_string(value):
        raise BadInput("bad_input: secret-looking value rejected")


def check_keys(inp, allowed):
    for k in inp:
        if k not in allowed:
            raise BadInput("bad_input: unknown input field")


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def req_str(inp, k):
    v = inp.get(k)
    if not isinstance(v, str):
        raise BadInput(f"bad_input: field '{k}' must be a string")
    return v


def req_bool(inp, k):
    v = inp.get(k)
    if not isinstance(v, bool):
        raise BadInput(f"bad_input: field '{k}' must be a boolean")
    return v


def req_num(inp, k):
    v = inp.get(k)
    if not is_num(v):
        raise BadInput(f"bad_input: field '{k}' must be a number")
    return float(v)


def req_obj(inp, k):
    v = inp.get(k)
    if not isinstance(v, dict):
        raise BadInput(f"bad_input: field '{k}' must be an object")
    return v


def req_arr(inp, k):
    v = inp.get(k)
    if not isinstance(v, list):
        raise BadInput(f"bad_input: field '{k}' must be an array")
    return v


def opt_str(inp, k):
    v = inp.get(k)
    if v is None:
        return None
    if not isinstance(v, str):
        raise BadInput(f"bad_input: field '{k}' must be a string or null")
    return v


def opt_bool(inp, k, default=False):
    v = inp.get(k)
    if v is None:
        return default
    if not isinstance(v, bool):
        raise BadInput(f"bad_input: field '{k}' must be a boolean")
    return v


def opt_num(inp, k):
    v = inp.get(k)
    if v is None:
        return None
    if not is_num(v):
        raise BadInput(f"bad_input: field '{k}' must be a number or null")
    return float(v)


def opt_int(inp, k):
    v = opt_num(inp, k)
    if v is None:
        return None
    if math.isfinite(v) and v == math.trunc(v) and abs(v) <= 9007199254740992:
        return int(v)
    raise BadInput(f"bad_input: field '{k}' must be an integer or null")


def present(inp, k):
    return inp.get(k) is not None


# ---------- shared helpers ----------

def dirname(path):
    trimmed = path.rstrip("/")
    if not trimmed:
        return "/" if path.startswith("/") else ""
    idx = trimmed.rfind("/")
    if idx < 0:
        return ""
    if idx == 0:
        return "/"
    return trimmed[:idx]


def basename(path):
    trimmed = path.rstrip("/")
    idx = trimmed.rfind("/")
    return trimmed if idx < 0 else trimmed[idx + 1:]


def normalize_path(path):
    absolute = path.startswith("/")
    parts = []
    for seg in path.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not absolute:
                parts.append("..")
        else:
            parts.append(seg)
    joined = "/".join(parts)
    if absolute:
        return "/" + joined
    return joined or "."


def normalize_port(value):
    if value is None:
        return None, None
    if is_num(value):
        if not math.isfinite(value) or value != math.trunc(value):
            return None, "ssh_port_invalid"
        if value < 1 or value > 65535:
            return None, "ssh_port_out_of_range"
        return int(value), None
    if isinstance(value, str):
        t = value.strip()
        digits = t[1:] if t[:1] in ("+", "-") else t
        if not digits or not digits.isascii() or not digits.isdigit():
            return None, "ssh_port_invalid"
        if len(digits) > 18:
            return None, "ssh_port_out_of_range"
        parsed = int(t)
    else:
        return None, "ssh_port_invalid"
    if 1 <= parsed <= 65535:
        return parsed, None
    return None, "ssh_port_out_of_range"


def ip_valid(text):
    if "%" in text or any(c.isspace() for c in text):
        return False
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _days_from_civil(y, m, d):
    y = y - 1 if m <= 2 else y
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _days_in_month(y, m):
    if m in (1, 3, 5, 7, 8, 10, 12):
        return 31
    if m in (4, 6, 9, 11):
        return 30
    if m == 2:
        return 29 if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else 28
    return 0


def parse_iso_epoch(text):
    """Same accepted shapes as the Rust parser (fromisoformat subset)."""
    t = text.strip()

    def num2(idx):
        part = t[idx:idx + 2]
        if len(part) != 2 or not part.isascii() or not part.isdigit():
            return None
        return int(part)

    if len(t) < 10 or t[4] != "-" or t[7] != "-":
        return None
    year_hi, year_lo = num2(0), num2(2)
    month, day = num2(5), num2(8)
    if None in (year_hi, year_lo, month, day):
        return None
    year = year_hi * 100 + year_lo
    if not 1 <= month <= 12 or not 1 <= day <= _days_in_month(year, month):
        return None
    epoch = _days_from_civil(year, month, day) * 86400.0
    if len(t) == 10:
        return epoch
    if t[10] not in ("T", " "):
        return None
    hour, minute = num2(11), num2(14)
    if hour is None or minute is None or t[13] != ":":
        return None
    if hour > 23 or minute > 59:
        return None
    idx = 16
    second = 0
    if idx < len(t) and t[idx] == ":":
        second = num2(idx + 1)
        if second is None or second > 59:
            return None
        idx += 3
    frac = 0.0
    if idx < len(t) and t[idx] in ".,":
        start = idx + 1
        end = start
        while end < len(t) and t[end].isascii() and t[end].isdigit():
            end += 1
        if end == start or end - start > 9:
            return None
        frac = float("0." + t[start:end])
        idx = end
    epoch += hour * 3600 + minute * 60 + second + frac
    if idx == len(t):
        return epoch
    if t[idx] in "Zz" and idx + 1 == len(t):
        return epoch
    if t[idx] in "+-":
        sign = 1.0 if t[idx] == "+" else -1.0
        rest = t[idx + 1:]
        if len(rest) == 2:
            oh, om = num2(idx + 1), 0
        elif len(rest) == 4:
            oh, om = num2(idx + 1), num2(idx + 3)
        elif len(rest) == 5 and rest[2] == ":":
            oh, om = num2(idx + 1), num2(idx + 4)
        else:
            return None
        if oh is None or om is None or oh > 23 or om > 59:
            return None
        return epoch - sign * (oh * 3600 + om * 60)
    return None


# ---------- ops ----------

def op_atomic_write_plan(inp):
    check_keys(inp, ["path", "mode", "temp_prefix"])
    path = req_str(inp, "path")
    mode = opt_int(inp, "mode")
    mode = 0o600 if mode is None else mode
    prefix = opt_str(inp, "temp_prefix")
    prefix = ".mbot-" if prefix is None else prefix
    issues, warnings = [], []
    if not path:
        issues.append("path_empty")
    if has_control(path):
        issues.append("path_control_char")
    if len(path) > 1 and path.endswith("/"):
        issues.append("path_trailing_slash")
    base = basename(path)
    if base in ("", ".", ".."):
        issues.append("basename_invalid")
    if not 0 <= mode <= 0o777:
        issues.append("mode_out_of_range")
    else:
        if mode & 0o077:
            issues.append("mode_too_wide")
        if not mode & 0o400:
            warnings.append("mode_no_owner_read")
        if not mode & 0o200:
            warnings.append("mode_no_owner_write")
    if prefix not in KNOWN_TEMP_PREFIXES:
        issues.append("temp_prefix_unknown")
    if path and not path.startswith("/"):
        warnings.append("path_relative")
    parent = dirname(path)
    return result(issues, warnings, {
        "parent": parent, "temp_dir": parent or ".", "basename": base,
        "temp_prefix": prefix, "file_mode": mode,
        "file_mode_octal": octal(mode), "dir_mode": 0o700,
        "dir_mode_octal": "0700", "create_parent": bool(parent),
        "replace": True, "chmod_after_replace": True,
        "temp_name_random": True})


def op_secure_path_ok(inp):
    check_keys(inp, ["path", "allowed_dirs", "require_absolute"])
    path = req_str(inp, "path")
    allowed = req_arr(inp, "allowed_dirs")
    require_absolute = opt_bool(inp, "require_absolute", True)
    issues, warnings = [], []
    if not path:
        issues.append("path_empty")
    if has_control(path):
        issues.append("path_control_char")
    if require_absolute and path and not path.startswith("/"):
        issues.append("path_relative")
    if ".." in path.split("/"):
        warnings.append("path_traversal")
    if not allowed:
        issues.append("allowed_dirs_empty")
    dirs = []
    for idx, entry in enumerate(allowed):
        if not isinstance(entry, str):
            raise BadInput(
                "bad_input: field 'allowed_dirs' must contain strings")
        if not entry:
            issues.append(f"allowed_dir_empty:{idx}")
        if has_control(entry):
            issues.append(f"allowed_dir_control_char:{idx}")
        if require_absolute and entry and not entry.startswith("/"):
            issues.append(f"allowed_dir_relative:{idx}")
        dirs.append(normalize_path(entry))
    normalized = None if (not path or has_control(path)) \
        else normalize_path(path)
    matched = None
    if not issues and normalized is not None:
        for d in dirs:
            if normalized == d or d == "/" \
                    or normalized.startswith(d + "/"):
                matched = d
                break
        if matched is None:
            issues.append("path_not_trusted")
    parent = None
    if normalized is not None:
        p = dirname(normalized)
        parent = p or None
    return result(issues, warnings, {
        "trusted": matched is not None, "normalized_path": normalized,
        "parent": parent, "matched_dir": matched})


def op_file_mode_plan(inp):
    check_keys(inp, ["kind", "exists", "current_mode", "expected_mode"])
    kind = req_str(inp, "kind")
    exists = req_bool(inp, "exists")
    current = opt_int(inp, "current_mode")
    expected = opt_int(inp, "expected_mode")
    if expected is None:
        expected = 0o700 if kind == "dir" else 0o600
    issues, warnings = [], []
    if kind not in ("file", "dir"):
        issues.append("unknown_kind")
    if not 0 <= expected <= 0o777:
        issues.append("expected_mode_out_of_range")
    if current is not None and not 0 <= current <= 0o777:
        issues.append("current_mode_out_of_range")
    if exists and current is None:
        issues.append("current_mode_missing")
    if not exists and current is not None:
        warnings.append("current_mode_present_but_not_exists")
    too_wide = bool(exists and current is not None
                    and 0 <= current <= 0o777 and current & ~expected)
    if issues:
        action = "none"
    elif not exists:
        action = "create"
    elif kind == "dir":
        action = "chmod" if too_wide else "none"
    else:
        action = "none" if current == expected else "chmod"
    if not issues and exists and kind == "dir" and action == "none" \
            and current != expected:
        warnings.append("dir_mode_narrower_than_expected")
    if not issues and exists and kind == "file" and action == "chmod" \
            and not too_wide:
        warnings.append("file_mode_differs_not_wider")
    if issues:
        target = None
    elif action == "none":
        target = current
    else:
        target = expected
    return result(issues, warnings, {
        "kind": kind, "exists": exists, "current_mode": current,
        "expected_mode": expected, "expected_mode_octal": octal(expected),
        "target_mode": target, "action": action, "too_wide": too_wide})


def op_stale_temp_plan(inp):
    check_keys(inp, ["entries", "now", "max_age_seconds", "prefixes"])
    entries = req_arr(inp, "entries")
    now = req_num(inp, "now")
    max_age = opt_num(inp, "max_age_seconds")
    max_age = 86400.0 if max_age is None else max_age
    prefixes = list(STALE_TEMP_PREFIXES)
    if inp.get("prefixes") is not None:
        raw = inp["prefixes"]
        if not isinstance(raw, list):
            raise BadInput(
                "bad_input: field 'prefixes' must be an array or null")
        prefixes = []
        for entry in raw:
            if not isinstance(entry, str):
                raise BadInput(
                    "bad_input: field 'prefixes' must contain strings")
            prefixes.append(entry)
    issues, warnings = [], []
    if not math.isfinite(now) or not math.isfinite(max_age):
        issues.append("non_finite_number")
    if max_age < 0:
        issues.append("max_age_negative")
    cutoff = round_ms(now - max_age)
    remove, removed, seen = [], 0, []
    for entry in entries:
        if not isinstance(entry, dict):
            raise BadInput("bad_input: field 'entries' must contain objects")
        for k in entry:
            if k not in ("name", "mtime", "is_file"):
                raise BadInput("bad_input: unknown entry field")
        name = req_str(entry, "name")
        mtime = req_num(entry, "mtime")
        is_file = req_bool(entry, "is_file")
        if not math.isfinite(mtime) and "non_finite_number" not in issues:
            issues.append("non_finite_number")
        if name in seen:
            if "duplicate_name" not in warnings:
                warnings.append("duplicate_name")
        else:
            seen.append(name)
        if issues:
            continue
        top_level = bool(name) and "/" not in name and name not in (".", "..") \
            and not has_control(name)
        stale_name = name.endswith(".tmp") or any(
            p and name.startswith(p) for p in prefixes)
        if top_level and is_file and stale_name and mtime < cutoff:
            removed += 1
            if name not in remove:
                remove.append(name)
    if issues:
        remove, removed = [], 0
    return result(issues, warnings, {
        "cutoff": cutoff, "remove": remove, "removed_count": removed,
        "keep_count": len(entries) - removed, "total_count": len(entries)})


def op_credential_record_validate(inp):
    check_keys(inp, ["has_password", "password_encrypted", "ip",
                     "instance_name", "ssh_port", "updated_at",
                     "pending_grab", "task_id"])
    has_password = opt_bool(inp, "has_password")
    encrypted = opt_bool(inp, "password_encrypted")
    ip = opt_str(inp, "ip")
    name = opt_str(inp, "instance_name")
    updated_at = opt_str(inp, "updated_at")
    pending = opt_bool(inp, "pending_grab")
    task_id = opt_str(inp, "task_id")
    issues, warnings = [], []
    if encrypted and not has_password:
        issues.append("encrypted_without_password")
    if not has_password:
        state = "absent"
    elif encrypted:
        state = "encrypted"
    else:
        warnings.append("password_plaintext")
        state = "plaintext"
    has_ip = bool(ip)
    if not ip:
        warnings.append("ip_missing")
    elif not ip_valid(ip):
        issues.append("ip_invalid")
    has_name = bool(name)
    if name == "":
        warnings.append("instance_name_empty")
    elif name:
        if has_control(name):
            issues.append("instance_name_control_char")
        if len(name) > 128:
            issues.append("instance_name_too_long")
    port, port_issue = normalize_port(inp.get("ssh_port"))
    if port_issue:
        issues.append(port_issue)
    if not updated_at:
        warnings.append("updated_at_missing")
    elif parse_iso_epoch(updated_at) is None:
        issues.append("updated_at_invalid")
    if pending and not has_password:
        issues.append("pending_without_password")
    if pending and has_ip:
        warnings.append("pending_with_ip")
    if task_id and not pending:
        warnings.append("task_id_without_pending")
    return result(issues, warnings, {
        "normalized_ssh_port": port, "password_state": state,
        "is_pending": pending, "has_ip": has_ip,
        "has_instance_name": has_name})


def op_pending_credential_validate(inp):
    check_keys(inp, ["ref", "updated_at", "now_epoch", "max_age_seconds"])
    ref = req_str(inp, "ref")
    updated_at = opt_str(inp, "updated_at")
    now = req_num(inp, "now_epoch")
    max_age = opt_num(inp, "max_age_seconds")
    max_age = 604800.0 if max_age is None else max_age
    issues, warnings = [], []
    ref_valid = 8 <= len(ref) <= 64 and all(
        c.isascii() and (c.isalnum() or c in "_-") for c in ref)
    if not ref_valid:
        issues.append("ref_invalid")
    if not math.isfinite(now) or not math.isfinite(max_age):
        issues.append("non_finite_number")
    if max_age < 0:
        issues.append("max_age_negative")
    created = None
    if not updated_at:
        warnings.append("updated_at_missing")
    else:
        created = parse_iso_epoch(updated_at)
        if created is None:
            warnings.append("updated_at_unparseable")
    expired, age, expires_at = False, None, None
    if created is not None and not issues:
        age_raw = now - created
        expired = age_raw > max_age
        age = round_ms(age_raw)
        expires_at = round_ms(created + max_age)
    return result(issues, warnings, {
        "ref_valid": ref_valid, "expired": expired, "age_seconds": age,
        "expires_at_epoch": expires_at, "ttl_seconds": max_age})


TASK_STATUSES = ["pending", "running", "done", "failed", "cancelled"]
TASK_TERMINAL = ["done", "failed", "cancelled"]
TASK_SUMMARY_FIELDS = ["id", "kind", "status", "detail", "label",
                       "created_at", "origin", "cancel_requested"]


def op_task_record_validate(inp):
    check_keys(inp, ["id", "kind", "status", "label", "log_count",
                     "has_result", "has_grab_spec", "created_at", "origin",
                     "cancel_requested", "detail_length"])
    issues, warnings = [], []
    task_id = opt_str(inp, "id")
    if not task_id:
        issues.append("id_missing_or_empty")
    id_origin = id_letter = None
    legacy = False

    def parse_tail(tail):
        if len(tail) >= 2 and tail[0].isascii() and tail[0].islower() \
                and tail[1:].isascii() and tail[1:].isdigit():
            return tail[0]
        return None

    if task_id:
        if task_id.startswith("bot-"):
            id_origin, id_letter = "bot", parse_tail(task_id[4:])
        elif task_id.startswith("web-"):
            id_origin, id_letter = "web", parse_tail(task_id[4:])
        else:
            legacy, id_letter = True, parse_tail(task_id)
        if id_letter is None:
            issues.append("id_format_invalid")
            legacy = False
        elif legacy:
            warnings.append("legacy_id")
    if "kind" not in inp:
        warnings.append("kind_defaulted")
        kind = "?"
    else:
        kind = opt_str(inp, "kind")
        if not kind:
            issues.append("kind_empty")
            kind = None
    if id_letter and kind and kind != "?" \
            and kind[0].lower() != id_letter:
        warnings.append("id_kind_mismatch")
    if "status" not in inp:
        warnings.append("status_defaulted")
        status = "cancelled"
    else:
        status = opt_str(inp, "status")
        if status not in TASK_STATUSES:
            issues.append("status_unknown")
            status = None
    if "origin" not in inp:
        origin = "web"
    else:
        origin = opt_str(inp, "origin")
        if origin not in ("bot", "web"):
            issues.append("origin_unknown")
            origin = None
    if id_origin and origin and id_origin != origin:
        warnings.append("id_origin_mismatch")
    if legacy and origin == "bot":
        warnings.append("legacy_id_bot_origin")
    created_at = opt_num(inp, "created_at")
    if created_at is None:
        warnings.append("created_at_missing")
    elif not math.isfinite(created_at) or created_at <= 0:
        issues.append("created_at_invalid")
    log_count = opt_int(inp, "log_count") or 0
    if log_count < 0:
        issues.append("log_count_negative")
    detail_length = opt_int(inp, "detail_length") or 0
    if detail_length < 0:
        issues.append("detail_length_negative")
    label = opt_str(inp, "label")
    if label and len(label) > 500:
        warnings.append("label_over_summary_limit")
    cancel = opt_bool(inp, "cancel_requested")
    is_terminal = status in TASK_TERMINAL
    is_running = status in ("pending", "running")
    if cancel and is_terminal:
        warnings.append("cancel_on_terminal")
    return result(issues, warnings, {
        "normalized_id": task_id or None, "normalized_kind": kind,
        "normalized_status": status, "normalized_origin": origin,
        "is_terminal": is_terminal, "is_running": is_running,
        "cancel_requested": cancel, "log_count": log_count,
        "has_result": opt_bool(inp, "has_result"),
        "has_grab_spec": opt_bool(inp, "has_grab_spec"),
        "created_at": created_at, "summary_fields": TASK_SUMMARY_FIELDS})


# (column, input field, kind, required); kind: secret/str/epoch+/epoch0/count
AUTH_TABLES = {
    "sessions": [("token", "has_token", "secret", True),
                 ("username", "username", "str", True),
                 ("expires", "expires", "epoch+", True),
                 ("password_version", "password_version", "count", False)],
    "login_guard": [("username", "username", "str", True),
                    ("failures", "failures", "count", True),
                    ("locked_until", "locked_until", "epoch0", True),
                    ("lock_level", "lock_level", "count", True)],
    "telegram_codes": [("code_id", "has_code_id", "secret", True),
                       ("code", "has_code", "secret", True),
                       ("expires", "expires", "epoch+", True),
                       ("failures", "failures", "count", True)],
    "telegram_cooldowns": [("client_key", "client_key", "str", True),
                           ("last_sent", "last_sent", "epoch0", True)],
    "telegram_send_limits": [
        ("client_key", "client_key", "str", True),
        ("hour_window", "hour_window", "count", True),
        ("hour_count", "hour_count", "count", True),
        ("day_window", "day_window", "count", True),
        ("day_count", "day_count", "count", True)],
    "magic_tokens": [("token", "has_token", "secret", True),
                     ("expires", "expires", "epoch+", True)],
    "captchas": [("captcha_id", "has_captcha_id", "secret", True),
                 ("answer", "has_answer", "secret", True),
                 ("expires", "expires", "epoch+", True)],
    "captcha_rate": [("client_key", "client_key", "str", True),
                     ("window_start", "window_start", "epoch0", True),
                     ("count", "count", "count", True)],
    "reauth": [("token_hash", "has_token_hash", "secret", True),
               ("reauth_at", "reauth_at", "epoch0", True)],
    "meta": [("key", "has_key", "secret", True),
             ("value", "has_value", "secret", True)],
}
AUTH_INPUT_FIELDS = [
    "has_token", "has_code_id", "has_code", "has_captcha_id", "has_answer",
    "has_token_hash", "has_key", "has_value", "username", "client_key",
    "expires", "failures", "locked_until", "lock_level", "password_version",
    "last_sent", "hour_window", "hour_count", "day_window", "day_count",
    "window_start", "count", "reauth_at"]


def op_auth_record_validate(inp):
    check_keys(inp, ["table", "now_epoch"] + AUTH_INPUT_FIELDS)
    table = req_str(inp, "table")
    now = opt_num(inp, "now_epoch")
    issues, warnings = [], []
    fields = AUTH_TABLES.get(table)
    if fields is None:
        issues.append("unknown_table")
        return result(issues, warnings, {
            "table": table, "required_fields": [], "missing_fields": [],
            "is_expired": None})
    missing = []
    for column, field, kind, required in fields:
        ok = True
        if kind == "secret":
            ok = opt_bool(inp, field)
        elif kind == "str":
            ok = bool(opt_str(inp, field))
        elif kind in ("epoch+", "epoch0"):
            value = opt_num(inp, field)
            if value is None:
                ok = False
            else:
                valid = math.isfinite(value) and (
                    value > 0 if kind == "epoch+" else value >= 0)
                if not valid:
                    issues.append(f"invalid_field:{column}")
        else:  # count
            value = inp.get(field)
            if value is None:
                ok = False
            elif is_num(value):
                if not math.isfinite(value) \
                        or value != math.trunc(value) or value < 0:
                    issues.append(f"invalid_field:{column}")
            else:
                raise BadInput(
                    f"bad_input: field '{field}' must be a number or null")
        if required and not ok:
            missing.append(column)
            issues.append(f"missing_field:{column}")
    own = {field for _, field, _, _ in fields}
    for field in AUTH_INPUT_FIELDS:
        if field in own:
            continue
        value = inp.get(field)
        supplied = value is not None and value is not False \
            and value != ""
        if supplied:
            issues.append(f"unexpected_field:{field}")
    required_fields = [c for c, _, _, req in fields if req]
    expires = opt_num(inp, "expires")
    is_expired = None
    if expires is not None and now is not None \
            and math.isfinite(expires) and math.isfinite(now):
        is_expired = expires <= now
        if is_expired:
            warnings.append("expired")
    if table == "login_guard":
        until = opt_num(inp, "locked_until")
        if until is not None and now is not None and until > now:
            warnings.append("currently_locked")
    return result(issues, warnings, {
        "table": table, "required_fields": required_fields,
        "missing_fields": missing, "is_expired": is_expired})


PRESET_FIELDS = [
    "shape", "ocpus", "memory_gb", "target_cpu", "display_name",
    "image_id", "subnet_id", "availability_domain", "ssh_keys_file",
    "ssh_public_key", "count", "boot_volume_size_gbs", "assign_public_ip",
    "public_ip_mode", "reserved_ip_id", "reserved_ip_create",
    "reserved_ip_address", "reserved_ip_name", "assign_ipv6",
    "startup_script", "root_login", "dd", "install_security",
    "disable_password_login", "ssh_port", "min_delay", "max_delay",
    "cpu", "os", "note", "saved_at"]
SHAPE_A1 = "VM.Standard.A1.Flex"
SHAPE_E2 = "VM.Standard.E2.1.Micro"
PUBLIC_IP_MODES = ["ephemeral", "reserved_existing", "reserved_new"]


def shape_format_ok(shape):
    parts = shape.split(".")
    if len(parts) < 3 or parts[0] not in ("VM", "BM"):
        return False
    if not parts[1] or not (parts[1].isascii() and parts[1].isalnum()):
        return False
    return all(seg and all(c.isascii() and (c.isalnum() or c in "_-")
                           for c in seg) for seg in parts[2:])


def region_format_ok(region):
    parts = region.split("-")
    if len(parts) < 3:
        return False
    head = parts[0]
    if not 2 <= len(head) <= 3 or not (
            head.isascii() and head.isalpha() and head.islower()):
        return False
    last = parts[-1]
    if not last or not (last.isascii() and last.isdigit()):
        return False
    return all(seg and seg.isascii() and seg.isalpha() and seg.islower()
               for seg in parts[1:-1])


def op_preset_validate(inp):
    check_keys(inp, ["preset"])
    preset = req_obj(inp, "preset")
    issues, warnings = [], []
    for key in sorted(preset):
        if key not in PRESET_FIELDS:
            issues.append(f"unknown_field:{key}")
    shape = preset.get("shape") if isinstance(preset.get("shape"), str) \
        else None
    known_shape = shape in (SHAPE_A1, SHAPE_E2)
    raw_shape = preset.get("shape")
    if raw_shape is None or raw_shape == "":
        issues.append("shape_missing")
    elif isinstance(raw_shape, str):
        if not shape_format_ok(raw_shape):
            issues.append("shape_format_invalid")
    else:
        issues.append("shape_invalid")
    for key, cap, cap_code, missing_code, ignored_code in [
            ("ocpus", 4.0, "a1_ocpus_over_free_cap", "ocpus_missing",
             "e2_ocpus_ignored"),
            ("memory_gb", 24.0, "a1_memory_over_free_cap", "memory_missing",
             "e2_memory_ignored")]:
        value = preset.get(key)
        if value is None:
            if shape == SHAPE_A1:
                issues.append(missing_code)
            elif shape != SHAPE_E2:
                warnings.append(missing_code)
        elif is_num(value) and math.isfinite(value) and value > 0:
            if shape == SHAPE_A1 and value > cap:
                issues.append(cap_code)
            if shape == SHAPE_E2 and value != 1:
                warnings.append(ignored_code)
        else:
            issues.append(f"{key}_invalid")
    count = preset.get("count")
    if count is None:
        warnings.append("count_defaulted")
        normalized_count = 1
    elif is_num(count) and math.isfinite(count) \
            and count == math.trunc(count):
        if 1 <= count <= 10:
            normalized_count = int(count)
        else:
            issues.append("count_out_of_range")
            normalized_count = None
    else:
        issues.append("count_invalid")
        normalized_count = None
    disk = preset.get("boot_volume_size_gbs")
    if disk is not None:
        if is_num(disk) and math.isfinite(disk) \
                and disk == math.trunc(disk):
            if not 50 <= disk <= 200:
                issues.append("disk_out_of_range")
        else:
            issues.append("disk_invalid")
    port, port_issue = normalize_port(preset.get("ssh_port"))
    if port_issue:
        issues.append(port_issue)
    delay_values = [None, None]
    for idx, key in enumerate(["min_delay", "max_delay"]):
        value = preset.get(key)
        if value is None:
            continue
        if is_num(value) and math.isfinite(value) \
                and value == math.trunc(value) and 1 <= value <= 3600:
            delay_values[idx] = int(value)
        else:
            issues.append(f"{key}_invalid")
    if (preset.get("min_delay") is not None) \
            != (preset.get("max_delay") is not None):
        warnings.append("delay_pair_incomplete")
    if delay_values[0] is not None and delay_values[1] is not None \
            and delay_values[0] > delay_values[1]:
        issues.append("delay_range_inverted")
    for key in ["display_name", "image_id", "subnet_id",
                "availability_domain", "ssh_keys_file", "ssh_public_key",
                "reserved_ip_id", "reserved_ip_address", "reserved_ip_name",
                "startup_script", "target_cpu", "cpu", "os", "note",
                "saved_at"]:
        value = preset.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            if not value:
                warnings.append(f"empty_field:{key}")
            elif "xxxxxxxx" in value or value == "/path/to/keys.pub":
                issues.append(f"placeholder_field:{key}")
            elif key == "availability_domain" and ":" not in value:
                issues.append("availability_domain_missing_prefix")
        else:
            issues.append(f"invalid_field:{key}")
    for key in ["assign_public_ip", "reserved_ip_create", "assign_ipv6",
                "root_login", "dd", "install_security",
                "disable_password_login"]:
        value = preset.get(key)
        if value is not None and not isinstance(value, bool):
            issues.append(f"invalid_field:{key}")

    def p_str(key):
        value = preset.get(key)
        return value if isinstance(value, str) else None

    def p_nonempty(key):
        return bool(p_str(key))

    def p_bool(key):
        value = preset.get(key)
        return value if isinstance(value, bool) else None

    mode_raw = preset.get("public_ip_mode")
    if mode_raw is None:
        warnings.append("public_ip_mode_defaulted")
        mode = "ephemeral"
    elif isinstance(mode_raw, str) and mode_raw in PUBLIC_IP_MODES:
        mode = mode_raw
    else:
        issues.append("public_ip_mode_invalid")
        mode = None
    if mode is not None:
        if mode == "reserved_existing" and not p_nonempty("reserved_ip_id"):
            issues.append("reserved_ip_id_missing")
        create = p_bool("reserved_ip_create")
        if (mode == "reserved_new" and create is not True) or (
                mode != "reserved_new" and create is True):
            warnings.append("reserved_ip_create_mismatch")
        assign = p_bool("assign_public_ip")
        if assign is not None and assign != (mode == "ephemeral"):
            warnings.append("assign_public_ip_mismatch")
    root_login = p_bool("root_login") or False
    if p_bool("dd") is True and not root_login:
        issues.append("dd_requires_root_login")
    if not root_login and not p_nonempty("ssh_public_key") \
            and not p_nonempty("ssh_keys_file"):
        issues.append("no_login_method")
    cpu = p_str("cpu")
    if cpu and cpu not in ("arm", "amd", "intel") \
            and not shape_format_ok(cpu):
        warnings.append("cpu_unknown")
    os_value = p_str("os")
    if os_value and os_value not in ("ubuntu", "centos") \
            and not os_value.startswith("ocid1.image."):
        warnings.append("os_unknown")
    saved = p_str("saved_at")
    if saved and parse_iso_epoch(saved) is None:
        warnings.append("saved_at_unparseable")
    return result(issues, warnings, {
        "field_count": len(preset), "known_shape": known_shape,
        "normalized_count": normalized_count,
        "normalized_public_ip_mode": mode, "normalized_ssh_port": port,
        "has_image_id": p_nonempty("image_id"),
        "has_subnet_id": p_nonempty("subnet_id"),
        "has_availability_domain": p_nonempty("availability_domain"),
        "has_ssh_public_key": p_nonempty("ssh_public_key"),
        "has_startup_script": p_nonempty("startup_script")})


REGION_PLAN_FIELDS = ["availability_domain", "subnet_id", "image_aarch64",
                      "image_x86_64", "ol_aarch64", "ol_x86_64"]


def ad_region(ad):
    middle = ad.rsplit(":", 1)[-1]
    idx = middle.rfind("-AD-")
    if idx <= 0:
        return None
    return middle[:idx].lower()


def op_region_plan_validate(inp):
    check_keys(inp, ["profile", "region", "plan", "existing"])
    profile = req_str(inp, "profile")
    region = req_str(inp, "region")
    plan = req_obj(inp, "plan")
    existing = inp.get("existing")
    if existing is None:
        existing = {}
    elif not isinstance(existing, dict):
        raise BadInput(
            "bad_input: field 'existing' must be an object or null")
    issues, warnings = [], []
    if not profile:
        issues.append("profile_empty")
    if has_control(profile):
        issues.append("profile_control_char")
    if not region_format_ok(region):
        issues.append("region_format_invalid")
    for key in sorted(plan):
        if key not in REGION_PLAN_FIELDS:
            issues.append(f"unknown_field:{key}")
    for key in sorted(existing):
        if key not in REGION_PLAN_FIELDS:
            issues.append(f"unknown_existing_field:{key}")
    for key in REGION_PLAN_FIELDS:
        value = plan.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            if not value:
                warnings.append(f"empty_field:{key}")
            elif "xxxxxxxx" in value:
                issues.append(f"placeholder_field:{key}")
            elif key == "availability_domain":
                if ":" not in value:
                    issues.append("availability_domain_missing_prefix")
                else:
                    from_ad = ad_region(value)
                    if from_ad and region_format_ok(region) \
                            and from_ad != region:
                        issues.append(
                            "availability_domain_region_mismatch")
        else:
            issues.append(f"invalid_field:{key}")

    def nonempty(mapping, key):
        value = mapping.get(key)
        return isinstance(value, str) and bool(value)

    present_keys = [k for k in REGION_PLAN_FIELDS if nonempty(plan, k)]
    merged, added, kept, missing = [], [], [], []
    for key in REGION_PLAN_FIELDS:
        if nonempty(existing, key):
            kept.append(key)
            merged.append(key)
        elif nonempty(plan, key):
            added.append(key)
            merged.append(key)
        else:
            missing.append(key)
    if "availability_domain" not in merged:
        warnings.append("missing_availability_domain")
    if "subnet_id" not in merged:
        warnings.append("missing_subnet_id")
    has_image = any(k.startswith(("image_", "ol_")) for k in merged)
    if not has_image:
        warnings.append("missing_image")
    complete = "availability_domain" in merged and "subnet_id" in merged \
        and has_image
    return result(issues, warnings, {
        "profile": profile, "region": region, "present_keys": present_keys,
        "merged_keys": merged, "added_keys": added,
        "kept_existing_keys": kept, "missing_keys": missing,
        "complete": complete})


def op_config_value_validate(inp):
    check_keys(inp, ["value", "mode"])
    value = req_str(inp, "value")
    mode = req_str(inp, "mode")
    issues = []
    has_newline = "\n" in value or "\r" in value
    trimmed = value.strip()
    if mode == "clean":
        cleaned = trimmed.replace("\r", "").replace("\n", "")
    elif mode == "single_line":
        if has_newline:
            issues.append("newline_injection")
        cleaned = trimmed
    else:
        issues.append("unknown_mode")
        cleaned = trimmed
    return result(issues, [], {
        "mode": mode, "original_length": len(value),
        "cleaned_length": len(cleaned), "would_change": cleaned != value,
        "has_newline": has_newline,
        "has_surrounding_space": trimmed != value,
        "is_empty_after_clean": not cleaned})


DISPATCH = {
    "atomic_write_plan": op_atomic_write_plan,
    "secure_path_ok": op_secure_path_ok,
    "file_mode_plan": op_file_mode_plan,
    "stale_temp_plan": op_stale_temp_plan,
    "credential_record_validate": op_credential_record_validate,
    "pending_credential_validate": op_pending_credential_validate,
    "task_record_validate": op_task_record_validate,
    "auth_record_validate": op_auth_record_validate,
    "preset_validate": op_preset_validate,
    "region_plan_validate": op_region_plan_validate,
    "config_value_validate": op_config_value_validate,
}


def reference(envelope):
    """Envelope dict -> result dict; raises BadInput for error envelope."""
    if not isinstance(envelope, dict):
        raise BadInput("bad_input: root must be object")
    for k in envelope:
        if k not in ("schema_version", "op", "input"):
            raise BadInput("bad_input: unknown top-level field")
    if envelope.get("schema_version") != 1 \
            or isinstance(envelope.get("schema_version"), bool):
        raise BadInput("bad_input: schema_version must be 1")
    op = envelope.get("op")
    if not isinstance(op, str):
        raise BadInput("bad_input: op must be a string")
    if op not in OPS:
        raise BadInput("bad_input: unknown op")
    inp = envelope.get("input")
    if not isinstance(inp, dict):
        raise BadInput("bad_input: input must be object")
    scan_secrets(inp)
    return DISPATCH[op](inp)


# ---------- cases ----------

def env(op, inp):
    return {"schema_version": 1, "op": op, "input": inp}


def build_cases():
    cases = []

    def add(name, op, inp):
        cases.append((name, env(op, inp)))

    # atomic_write_plan: paths x modes, plus prefixes
    for path, mode in itertools.product(
            ["/data/tasks.json", "tasks.json", "/x.json", "/data/", "",
             "/a/b/c.json", "relative/dir/f.json", "/data/.."],
            [None, 384, 420, 256, 0, 511, 512, -1, 448]):
        inp = {"path": path}
        if mode is not None:
            inp["mode"] = mode
        add(f"atomic:{path}:{mode}", "atomic_write_plan", inp)
    for prefix in [".mbot-", ".cf-config-", ".task-", ".bark-", ".paid-",
                   ".monitor-", ".mbot-config-", ".tmp-", "", "mbot-"]:
        add(f"atomic-prefix:{prefix}", "atomic_write_plan",
            {"path": "/data/f.json", "temp_prefix": prefix})

    # secure_path_ok
    for path in ["/data/web/tasks.json", "/data/web", "/data/web-evil/x",
                 "/data/web/../etc/passwd", "/data/./web/x", "/etc/passwd",
                 "data/web/x", "", "/", "/data/web/sub/dir/f.json"]:
        for allowed in [["/data/web"], ["/data"], ["/"], [],
                        ["/other", "/data/web/"], ["relative"]]:
            add(f"secure:{path}:{allowed}", "secure_path_ok",
                {"path": path, "allowed_dirs": allowed})
    add("secure:relative-allowed", "secure_path_ok",
        {"path": "data/web/x", "allowed_dirs": ["data"],
         "require_absolute": False})
    add("secure:relative-escape", "secure_path_ok",
        {"path": "../etc/passwd", "allowed_dirs": ["data"],
         "require_absolute": False})

    # file_mode_plan
    for kind, exists, current in itertools.product(
            ["file", "dir", "socket"], [True, False],
            [None, 384, 420, 256, 448, 493, 320, 511, 512]):
        inp = {"kind": kind, "exists": exists}
        if current is not None:
            inp["current_mode"] = current
        add(f"mode:{kind}:{exists}:{current}", "file_mode_plan", inp)
    for expected in [384, 448, 420, 0, 512]:
        add(f"mode-expected:{expected}", "file_mode_plan",
            {"kind": "file", "exists": True, "current_mode": 384,
             "expected_mode": expected})

    # stale_temp_plan
    base_entries = [
        {"name": ".mbot-a", "mtime": 100, "is_file": True},
        {"name": ".task-b", "mtime": 999999, "is_file": True},
        {"name": "old.tmp", "mtime": 0, "is_file": True},
        {"name": "keep.json", "mtime": 0, "is_file": True},
        {"name": ".bark-c", "mtime": 0, "is_file": False},
        {"name": "sub/.mbot-d", "mtime": 0, "is_file": True},
        {"name": ".mbot-config-e", "mtime": 0, "is_file": True},
        {"name": ".cf-config-f", "mtime": 13600, "is_file": True},
    ]
    for now, max_age in [(100000, None), (100000, 0), (100000, -1),
                         (13600, 86400), (200000, 3600), (100000.5, 10.25)]:
        inp = {"entries": base_entries, "now": now}
        if max_age is not None:
            inp["max_age_seconds"] = max_age
        add(f"stale:{now}:{max_age}", "stale_temp_plan", inp)
    add("stale:custom-prefixes", "stale_temp_plan",
        {"entries": base_entries, "now": 100000, "prefixes": [".task-"]})
    add("stale:no-prefixes", "stale_temp_plan",
        {"entries": base_entries, "now": 100000, "prefixes": []})
    add("stale:duplicates", "stale_temp_plan",
        {"entries": base_entries + base_entries[:2], "now": 100000})
    add("stale:empty", "stale_temp_plan", {"entries": [], "now": 5})

    # credential_record_validate
    for has_pw, enc, pending in itertools.product(
            [True, False], repeat=3):
        add(f"cred-flags:{has_pw}:{enc}:{pending}",
            "credential_record_validate",
            {"has_password": has_pw, "password_encrypted": enc,
             "pending_grab": pending, "ip": "203.0.113.9",
             "ssh_port": 16789,
             "updated_at": "2026-01-01T00:00:00+00:00"})
    for port in [None, 22, 16789, 1, 65535, 0, 65536, -1, "16789",
                 " 22 ", "+22", "abc", "22.5", 22.5, True, [], ""]:
        add(f"cred-port:{port!r}", "credential_record_validate",
            {"has_password": True, "password_encrypted": True,
             "ssh_port": port})
    for ip in [None, "", "203.0.113.9", "2001:db8::1", "999.1.1.1",
               "host.example", "010.0.0.1", "203.0.113.9/32", "::ffff:203.0.113.9"]:
        add(f"cred-ip:{ip}", "credential_record_validate",
            {"has_password": True, "password_encrypted": True, "ip": ip})
    for updated in [None, "", "2026-01-01T00:00:00Z", "2026-02-29",
                    "2024-02-29T12:00:00", "not-a-date", "2026-13-01"]:
        add(f"cred-updated:{updated}", "credential_record_validate",
            {"has_password": True, "password_encrypted": True,
             "updated_at": updated})

    # pending_credential_validate
    for ref in ["abcd1234", "short", "a" * 64, "a" * 65, "bad ref!",
                "with-dash_and_underscore1", ""]:
        add(f"pending-ref:{ref}", "pending_credential_validate",
            {"ref": ref, "updated_at": "2026-01-01T00:00:00Z",
             "now_epoch": 1767225600})
    for offset in [-1, 0, 3600, 604799, 604800, 604801, 9999999]:
        add(f"pending-age:{offset}", "pending_credential_validate",
            {"ref": "abcd1234", "updated_at": "2026-01-01T00:00:00Z",
             "now_epoch": 1767225600 + offset})
    for updated in [None, "", "garbage", "2026-01-01", "2026-01-01 08:00:00+08:00",
                    "2026-01-01T00:00:00.500Z"]:
        add(f"pending-updated:{updated}", "pending_credential_validate",
            {"ref": "abcd1234", "updated_at": updated,
             "now_epoch": 1767225600 + 100})
    add("pending-custom-ttl", "pending_credential_validate",
        {"ref": "abcd1234", "updated_at": "2026-01-01T00:00:00Z",
         "now_epoch": 1767225600 + 61, "max_age_seconds": 60})

    # task_record_validate
    for task_id, kind, status, origin in [
            ("bot-g1", "grab", "running", "bot"),
            ("web-b2", "boot", "pending", "web"),
            ("g1", "grab", "done", "web"),
            ("g1", "grab", "done", "bot"),
            ("bot-g1", "boot", "running", "web"),
            ("bot-x9", "grab", "failed", "bot"),
            ("", "grab", "running", "bot"),
            ("bot-", "grab", "running", "bot"),
            ("bot-G1", "grab", "running", "bot"),
            ("web-g0", "grab", "cancelled", "web"),
            ("bot-g123", "grab", "weird", "bot"),
            ("bot-g1", "", "running", "bot"),
            ("bot-g1", "grab", "running", "cli")]:
        add(f"task:{task_id}:{kind}:{status}:{origin}",
            "task_record_validate",
            {"id": task_id, "kind": kind, "status": status,
             "origin": origin, "created_at": 1700000000,
             "log_count": 3, "detail_length": 10})
    add("task:defaults", "task_record_validate", {"id": "web-g7"})
    add("task:empty", "task_record_validate", {})
    for status in TASK_STATUSES:
        add(f"task-status:{status}", "task_record_validate",
            {"id": "bot-g1", "kind": "grab", "status": status,
             "origin": "bot", "created_at": 1700000000,
             "cancel_requested": True})
    for created in [None, 0, -5, 1700000000.5]:
        inp = {"id": "bot-g1", "kind": "grab", "status": "done",
               "origin": "bot"}
        if created is not None:
            inp["created_at"] = created
        add(f"task-created:{created}", "task_record_validate", inp)
    add("task:negative-counts", "task_record_validate",
        {"id": "bot-g1", "kind": "grab", "status": "done", "origin": "bot",
         "created_at": 1, "log_count": -1, "detail_length": -2,
         "label": "x" * 501, "has_result": True, "has_grab_spec": True})

    # auth_record_validate: valid row per table + mutations
    valid_auth = {
        "sessions": {"has_token": True, "username": "admin",
                     "expires": 1999999999, "password_version": 2},
        "login_guard": {"username": "admin", "failures": 0,
                        "locked_until": 0, "lock_level": 0},
        "telegram_codes": {"has_code_id": True, "has_code": True,
                           "expires": 1999999999, "failures": 1},
        "telegram_cooldowns": {"client_key": "client-a",
                               "last_sent": 1700000000},
        "telegram_send_limits": {"client_key": "client-a",
                                 "hour_window": 1, "hour_count": 2,
                                 "day_window": 3, "day_count": 4},
        "magic_tokens": {"has_token": True, "expires": 1999999999},
        "captchas": {"has_captcha_id": True, "has_answer": True,
                     "expires": 1999999999},
        "captcha_rate": {"client_key": "client-a",
                         "window_start": 1700000000, "count": 3},
        "reauth": {"has_token_hash": True, "reauth_at": 1700000000},
        "meta": {"has_key": True, "has_value": True},
    }
    for table, fields in valid_auth.items():
        add(f"auth-valid:{table}", "auth_record_validate",
            dict(fields, table=table))
        for drop in fields:
            mutated = {k: v for k, v in fields.items() if k != drop}
            add(f"auth-drop:{table}:{drop}", "auth_record_validate",
                dict(mutated, table=table))
    add("auth:unknown-table", "auth_record_validate",
        {"table": "nope", "has_token": True})
    add("auth:expired", "auth_record_validate",
        {"table": "sessions", "has_token": True, "username": "admin",
         "expires": 100, "now_epoch": 200})
    add("auth:locked", "auth_record_validate",
        {"table": "login_guard", "username": "admin", "failures": 5,
         "locked_until": 999, "lock_level": 2, "now_epoch": 200})
    add("auth:negative-count", "auth_record_validate",
        {"table": "captcha_rate", "client_key": "c",
         "window_start": 1, "count": -1})
    add("auth:fractional-count", "auth_record_validate",
        {"table": "captcha_rate", "client_key": "c",
         "window_start": 1, "count": 1.5})
    add("auth:unexpected", "auth_record_validate",
        {"table": "meta", "has_key": True, "has_value": True,
         "username": "admin", "expires": 123})
    add("auth:zero-expires", "auth_record_validate",
        {"table": "magic_tokens", "has_token": True, "expires": 0})

    # preset_validate
    base_a1 = {"shape": SHAPE_A1, "ocpus": 2, "memory_gb": 12,
               "count": 1, "boot_volume_size_gbs": 100,
               "assign_public_ip": True, "public_ip_mode": "ephemeral",
               "assign_ipv6": False, "root_login": True, "dd": False,
               "install_security": True, "disable_password_login": True,
               "ssh_port": 16789, "min_delay": 20, "max_delay": 20,
               "cpu": "arm", "os": "ubuntu",
               "display_name": "ARM_2026-01-01",
               "image_id": "image-example", "subnet_id": "subnet-example",
               "availability_domain": "xxxx:AP-SINGAPORE-1-AD-1",
               "saved_at": "2026-01-01T00:00:00+00:00"}
    base_e2 = dict(base_a1, shape=SHAPE_E2, ocpus=1, memory_gb=1,
                   cpu="amd", target_cpu="7J13")
    add("preset:a1", "preset_validate", {"preset": base_a1})
    add("preset:e2", "preset_validate", {"preset": base_e2})
    add("preset:empty", "preset_validate", {"preset": {}})
    mutations = [
        ("ocpus", 8), ("ocpus", None), ("memory_gb", 48),
        ("memory_gb", None), ("count", 0), ("count", 11), ("count", None),
        ("count", 1.5), ("boot_volume_size_gbs", 47),
        ("boot_volume_size_gbs", 201), ("boot_volume_size_gbs", None),
        ("ssh_port", 0), ("ssh_port", "16789"), ("ssh_port", None),
        ("min_delay", 0), ("max_delay", 3601), ("min_delay", None),
        ("shape", "VM.Standard.A1"), ("shape", "bogus"), ("shape", None),
        ("shape", "BM.Standard2.52"), ("cpu", "sparc"), ("os", "plan9"),
        ("public_ip_mode", "reserved_existing"),
        ("public_ip_mode", "reserved_new"),
        ("public_ip_mode", "bogus"), ("public_ip_mode", None),
        ("assign_public_ip", False), ("root_login", False),
        ("dd", True), ("image_id", "ocid1.image.oc1..xxxxxxxx"),
        ("availability_domain", "AP-SINGAPORE-1-AD-1"),
        ("ssh_keys_file", "/path/to/keys.pub"),
        ("saved_at", "yesterday"), ("unknown_key", 1),
        ("install_security", "yes"), ("display_name", ""),
        ("startup_script", "#!/bin/sh\necho hi"),
        ("ssh_public_key", "ssh-ed25519 AAAAC3 example"),
    ]
    for key, value in mutations:
        preset = dict(base_a1)
        if value is None:
            preset.pop(key, None)
        else:
            preset[key] = value
        add(f"preset-mut:{key}={value!r}", "preset_validate",
            {"preset": preset})
    reserved = dict(base_a1, public_ip_mode="reserved_existing",
                    assign_public_ip=False, reserved_ip_id="reserved-example",
                    reserved_ip_address="203.0.113.9")
    add("preset:reserved-ok", "preset_validate", {"preset": reserved})
    delay_inv = dict(base_a1, min_delay=100, max_delay=10)
    add("preset:delay-inverted", "preset_validate", {"preset": delay_inv})
    dd_no_root = dict(base_a1, dd=True, root_login=False,
                      ssh_public_key="ssh-ed25519 AAAAC3 example")
    add("preset:dd-no-root", "preset_validate", {"preset": dd_no_root})

    # region_plan_validate
    full_plan = {"availability_domain": "xxxx:AP-SINGAPORE-1-AD-1",
                 "subnet_id": "subnet-example",
                 "image_aarch64": "image-example",
                 "image_x86_64": "image-example",
                 "ol_aarch64": "image-example",
                 "ol_x86_64": "image-example"}
    add("region:full", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1",
         "plan": full_plan})
    add("region:empty-plan", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1", "plan": {}})
    for key in REGION_PLAN_FIELDS:
        plan = {k: v for k, v in full_plan.items() if k != key}
        add(f"region-drop:{key}", "region_plan_validate",
            {"profile": "DEFAULT", "region": "ap-singapore-1",
             "plan": plan})
    add("region:merge-keeps-manual", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1",
         "plan": full_plan, "existing": {"subnet_id": "subnet-manual",
                                         "image_aarch64": ""}})
    add("region:ad-mismatch", "region_plan_validate",
        {"profile": "DEFAULT", "region": "us-sanjose-1",
         "plan": full_plan})
    add("region:ad-no-prefix", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1",
         "plan": dict(full_plan,
                      availability_domain="AP-SINGAPORE-1-AD-1")})
    for region in ["ap-singapore-1", "us-sanjose-1", "eu-frankfurt-1",
                   "ap-tokyo-1", "Singapore", "ap_singapore_1", "",
                   "a-b-1", "abcd-efg-1"]:
        add(f"region-name:{region}", "region_plan_validate",
            {"profile": "DEFAULT", "region": region, "plan": full_plan})
    add("region:unknown-keys", "region_plan_validate",
        {"profile": "", "region": "ap-singapore-1",
         "plan": dict(full_plan, extra="x"),
         "existing": {"other": "y"}})
    add("region:placeholder", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1",
         "plan": dict(full_plan, subnet_id="ocid1.subnet.oc1..xxxxxxxx")})
    add("region:bad-types", "region_plan_validate",
        {"profile": "DEFAULT", "region": "ap-singapore-1",
         "plan": {"subnet_id": 42, "image_aarch64": ""}})

    # config_value_validate
    for value in ["plain", "  padded  ", "a\nb", "a\rb", "", "   ",
                  "tab\tvalue", "x" * 100]:
        for mode in ["clean", "single_line", "bogus"]:
            add(f"config:{value!r}:{mode}", "config_value_validate",
                {"value": value, "mode": mode})

    # error envelopes (reference raises BadInput)
    add("err:unknown-input-field", "atomic_write_plan",
        {"path": "/x", "extra": 1})
    add("err:path-not-string", "atomic_write_plan", {"path": 3})
    add("err:missing-path", "atomic_write_plan", {})
    add("err:reserved-logs", "task_record_validate",
        {"id": "bot-g1", "logs": []})
    add("err:reserved-calls", "task_record_validate",
        {"id": "bot-g1", "calls": []})
    add("err:root-password-key", "credential_record_validate",
        {"root_password": "placeholder"})
    add("err:api-token-key", "preset_validate",
        {"preset": {"shape": SHAPE_A1, "api_token": "placeholder"}})
    add("err:private-key-value", "config_value_validate",
        {"value": "-----BEGIN PRIVATE KEY-----", "mode": "clean"})
    add("err:bearer-long", "config_value_validate",
        {"value": "Bearer abcdefghijklmnop1234", "mode": "clean"})
    add("err:token-assignment", "config_value_validate",
        {"value": "token=abcdefgh1234", "mode": "clean"})
    add("err:enc-prefix", "credential_record_validate",
        {"has_password": True, "instance_name": "enc:v1:placeholder"})
    add("err:auth-count-string", "auth_record_validate",
        {"table": "captcha_rate", "client_key": "c",
         "window_start": 1, "count": "3"})
    add("err:stale-entry-field", "stale_temp_plan",
        {"entries": [{"name": ".mbot-a", "mtime": 1, "is_file": True,
                      "extra": 1}], "now": 10})
    add("err:secure-allowed-not-strings", "secure_path_ok",
        {"path": "/x", "allowed_dirs": [3]})
    cases.append(("err:wrong-schema",
                  {"schema_version": 2, "op": "atomic_write_plan",
                   "input": {"path": "/x"}}))
    cases.append(("err:unknown-op",
                  {"schema_version": 1, "op": "explode", "input": {}}))
    cases.append(("err:missing-input",
                  {"schema_version": 1, "op": "atomic_write_plan"}))
    cases.append(("err:extra-top-level",
                  {"schema_version": 1, "op": "atomic_write_plan",
                   "input": {"path": "/x"}, "extra": 1}))
    cases.append(("err:input-not-object",
                  {"schema_version": 1, "op": "atomic_write_plan",
                   "input": []}))
    return cases


RAW_CASES = [
    ("raw:bad-json", "{nope", False),
    ("raw:empty", "", False),
    ("raw:array-root", "[]", False),
    ("raw:oversize", " " * (1024 * 1024 + 1), False),
    ("raw:trailing", '{"schema_version":1,"op":"atomic_write_plan",'
     '"input":{"path":"/x"}} extra', False),
]


def has_forbidden_keys(value):
    if isinstance(value, dict):
        return any(k in ("calls", "logs") or has_forbidden_keys(v)
                   for k, v in value.items())
    if isinstance(value, list):
        return any(has_forbidden_keys(v) for v in value)
    return False


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        ROOT, "target", "release", "state-file")
    if not os.path.isfile(binary):
        print(f"missing {binary}; build first: "
              f"cargo build --release (in {ROOT})", file=sys.stderr)
        return 2
    cases = build_cases()
    bad = 0
    for name, envelope in cases:
        try:
            expected = reference(envelope)
            expect_error = False
        except BadInput:
            expected, expect_error = None, True
        proc = subprocess.run([binary], input=json.dumps(envelope),
                              capture_output=True, text=True, timeout=10)
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            print(f"FAIL {name}: stdout not JSON: {proc.stdout!r}")
            bad += 1
            continue
        if expect_error:
            ok = proc.returncode == 2 and out.get("ok") is False \
                and out.get("schema_version") == 1 \
                and str(out.get("error", "")).startswith("bad_input")
            if not ok:
                print(f"FAIL {name}: expected error envelope exit 2, "
                      f"got rc={proc.returncode} out={out}")
                bad += 1
            continue
        if proc.returncode != 0 or out.get("ok") is not True \
                or out.get("schema_version") != 1 \
                or out.get("op") != envelope["op"]:
            print(f"FAIL {name}: bad envelope rc={proc.returncode} {out}")
            bad += 1
            continue
        if has_forbidden_keys(out["result"]):
            print(f"FAIL {name}: result contains calls/logs key")
            bad += 1
            continue
        if out["result"] != expected:
            print(f"FAIL {name}:\n  rust={json.dumps(out['result'], sort_keys=True)}"
                  f"\n  ref ={json.dumps(expected, sort_keys=True)}")
            bad += 1
    for name, text, expect_ok in RAW_CASES:
        proc = subprocess.run([binary], input=text, capture_output=True,
                              text=True, timeout=10)
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            print(f"FAIL {name}: stdout not JSON")
            bad += 1
            continue
        ok = (proc.returncode == 0) == expect_ok and (
            expect_ok or (out.get("ok") is False
                          and proc.returncode == 2))
        if not ok:
            print(f"FAIL {name}: rc={proc.returncode} out={out}")
            bad += 1
    total = len(cases) + len(RAW_CASES)
    print(f"differential {total - bad}/{total} passed "
          f"({len(cases)} envelope cases + {len(RAW_CASES)} raw)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
