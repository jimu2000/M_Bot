#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/boot_backup (VERSION 3.42).
Mirror of老大 spec text; ambiguities noted in SPEC.md. Fake backups only.
"""

FIELDS = ["id", "display-name", "boot-volume-id", "size-in-gbs",
          "lifecycle-state", "source-type", "type", "time-created",
          "image-id"]


def extract_data(result):
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def simplify_backup(item):
    d = item if isinstance(item, dict) else {}
    return {k: d.get(k) for k in FIELDS}


def is_counted_backup(backup):
    d = backup if isinstance(backup, dict) else {}
    return d.get("lifecycle-state") not in ("TERMINATED", "TERMINATING")


def default_backup_name(base, stamp):
    b = (base if isinstance(base, str) else "").strip() or "boot-volume"
    return f"{b}-backup-{stamp}"


def list_backups(items, include_terminated):
    out = [simplify_backup(it) for it in (items or [])]
    if not include_terminated:
        out = [b for b in out if is_counted_backup(b)]
    out.sort(key=lambda b: str(b.get("time-created") or "9999"))
    return out


def backup_quota(items):
    listed = [b for b in list_backups(items, False) if is_counted_backup(b)]
    return {"count": len(listed), "limit": 5, "full": len(listed) >= 5,
            "oldest": listed[0] if listed else None}


def validate_backup_type(t):
    upper = str(t or "").upper()
    if upper in ("FULL", "INCREMENTAL"):
        return [True, upper]
    return [False, f"备份类型只能是 FULL 或 INCREMENTAL，收到：{t}"]


def wait_decision(state, backup_id, timeout, deadline_reached):
    s = str(state or "").upper()
    if s in ("AVAILABLE", "FAULTY", "TERMINATED", "TERMINATING"):
        return [True, s]
    if deadline_reached:
        tail = str(backup_id)[-4:]
        return [False, f"等待备份 …{tail} 可用超时（{timeout} 秒），"
                       f"当前状态：{s or '未知'}"]
    return ["continue", s]


def retry_decision(error_text, attempt, max_attempts):
    max_a = 5 if max_attempts is None else max_attempts
    if "LimitExceeded" in str(error_text or ""):
        return "retry" if attempt < max_a - 1 else "raise_last"
    return "raise"


def dispatch(op, inp):
    if op == "extract_data":
        return extract_data(inp.get("result"))
    if op == "simplify_backup":
        return simplify_backup(inp.get("item"))
    if op == "is_counted_backup":
        return is_counted_backup(inp.get("backup"))
    if op == "default_backup_name":
        return default_backup_name(inp.get("base"), inp.get("stamp"))
    if op == "list_backups":
        return list_backups(inp.get("items"), inp.get("include_terminated"))
    if op == "backup_quota":
        return backup_quota(inp.get("items"))
    if op == "validate_backup_type":
        return validate_backup_type(inp.get("type"))
    if op == "wait_decision":
        return wait_decision(inp.get("state"), inp.get("backup_id"),
                             inp.get("timeout"), inp.get("deadline_reached"))
    if op == "retry_decision":
        return retry_decision(inp.get("error_text"), inp.get("attempt"),
                              inp.get("max_attempts"))
    raise ValueError(f"unknown op {op}")
