#!/usr/bin/env python3
"""Reconstructed pure-logic spec: public_ip_ranges + protected_admins
(VERSION 3.42). Mirror of老大 spec text; ambiguities in SPEC.md.
Fake OCID/CIDR fixtures only."""
import json
from datetime import datetime, timezone

DEFAULT_MAX_AGE = 604800
USER_PREFIX = "ocid1.user."


def _num(v, default=0.0):
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    return default


def _max_age(v):
    return DEFAULT_MAX_AGE if v is None else _num(v, DEFAULT_MAX_AGE)


def utc_iso(epoch):
    return datetime.fromtimestamp(int(_num(epoch)), tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S+00:00")


def parse_public_ip_ranges(text):
    try:
        data = json.loads(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def extract_segments(data, region):
    if not isinstance(data, dict):
        return []
    regions = data.get("regions")
    if not isinstance(regions, list):
        return []
    for entry in regions:
        if not isinstance(entry, dict) or entry.get("region") != region:
            continue
        out = set()
        cidrs = entry.get("cidrs")
        if isinstance(cidrs, list):
            for item in cidrs:
                if not isinstance(item, dict):
                    continue
                cidr = item.get("cidr")
                tags = item.get("tags") or []
                if isinstance(cidr, str) and ":" not in cidr and "OCI" in tags:
                    out.add(cidr)
        return sorted(out)
    return []


def cache_status(has_cache, parse_ok, mtime, now, max_age=None):
    if not has_cache or not parse_ok:
        return ["none", None]
    if _num(now) - _num(mtime) <= _max_age(max_age):
        return ["cache", utc_iso(mtime)]
    return ["stale", utc_iso(mtime)]


def load_decision(has_cache, parse_ok, mtime, now, max_age=None,
                  fetch_ok=False, fetched_parse_ok=False):
    if has_cache and parse_ok and _num(now) - _num(mtime) <= _max_age(max_age):
        return ["cache", utc_iso(mtime)]
    if fetch_ok and fetched_parse_ok:
        return ["fresh", utc_iso(now)]
    if has_cache and parse_ok:
        return ["stale", utc_iso(mtime)]
    return ["none", None]


def is_valid_user_ocid(ocid):
    if not isinstance(ocid, str):
        return False
    s = ocid.strip()
    return (s.startswith(USER_PREFIX) and len(s) > len(USER_PREFIX)
            and not any(c.isspace() for c in s))


def short_ocid(ocid):
    if not isinstance(ocid, str) or not ocid:
        return "…????"
    s = ocid.strip()
    return "…" + s[-4:] if len(s) > 4 else "…????"


def parse_protected_admin_list(data, file_missing=False):
    if file_missing:
        return [[], "missing"]
    if isinstance(data, dict):
        if "ocids" not in data or not isinstance(data["ocids"], list):
            return [[], "corrupt"]
        raw = data["ocids"]
    elif isinstance(data, list):
        raw = data
    else:
        return [[], "corrupt"]
    if any(not is_valid_user_ocid(x) for x in raw):
        return [[], "corrupt"]
    return [sorted({x.strip() for x in raw}), "present"]


def bootstrap_allowed(env_value, ocids, status):
    if env_value != "1":
        return False
    if status == "corrupt":
        return False
    if status == "missing":
        return True
    return not ocids


def _strip(v):
    return v.strip() if isinstance(v, str) else ""


def is_protected_admin(ocid, protected):
    s = _strip(ocid)
    if not s:
        return False
    return s in (protected or [])


def require_not_protected(ocid, protected):
    if is_protected_admin(ocid, protected):
        return [False, f"受保护的高级管理员账号（{short_ocid(ocid)}）不能在 M_Bot 里"
                       "修改、删除或增删凭据；请在 OCI 控制台操作，或先由高级管理员"
                       "把它移出受保护名单。"]
    return [True, ""]


def caller_may_manage(caller, protected, status=None, bootstrap=False,
                      allow_empty=False, ocids=None):
    if protected is not None:
        if not protected:
            return bool(allow_empty)
        return _strip(caller) in protected and bool(_strip(caller))
    if status == "corrupt":
        return False
    if ocids:
        return _strip(caller) in ocids and bool(_strip(caller))
    return bool(bootstrap)


def filter_protected_users(users, caller, protected):
    users = users if isinstance(users, list) else []
    if not protected:
        return [users, 0]
    if _strip(caller) and _strip(caller) in protected:
        return [users, 0]
    visible, hidden = [], 0
    for u in users:
        if isinstance(u, dict) and isinstance(u.get("id"), str) \
                and u["id"].strip() in protected:
            hidden += 1
        else:
            visible.append(u)
    return [visible, hidden]


OPS = {
    "parse_public_ip_ranges": lambda i: parse_public_ip_ranges(i.get("text")),
    "extract_segments": lambda i: extract_segments(i.get("data"), i.get("region")),
    "cache_status": lambda i: cache_status(i.get("has_cache"), i.get("parse_ok"),
                                           i.get("mtime"), i.get("now"), i.get("max_age")),
    "load_decision": lambda i: load_decision(
        i.get("has_cache"), i.get("parse_ok"), i.get("mtime"), i.get("now"),
        i.get("max_age"), i.get("fetch_ok"), i.get("fetched_parse_ok")),
    "is_valid_user_ocid": lambda i: is_valid_user_ocid(i.get("ocid")),
    "short_ocid": lambda i: short_ocid(i.get("ocid")),
    "parse_protected_admin_list": lambda i: parse_protected_admin_list(
        i.get("data"), i.get("file_missing")),
    "bootstrap_allowed": lambda i: bootstrap_allowed(
        i.get("env_value"), i.get("ocids"), i.get("status")),
    "is_protected_admin": lambda i: is_protected_admin(i.get("ocid"), i.get("protected")),
    "require_not_protected": lambda i: require_not_protected(
        i.get("ocid"), i.get("protected")),
    "caller_may_manage": lambda i: caller_may_manage(
        i.get("caller"), i.get("protected"), i.get("status"), i.get("bootstrap"),
        i.get("allow_empty"), i.get("ocids")),
    "filter_protected_users": lambda i: filter_protected_users(
        i.get("users"), i.get("caller"), i.get("protected")),
}


def dispatch(op, inp):
    if op not in OPS:
        raise ValueError(f"unknown op {op}")
    return OPS[op](inp if isinstance(inp, dict) else {})
