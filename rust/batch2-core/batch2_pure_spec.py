#!/usr/bin/env python3
"""Batch2 pure-logic spec (ipv6 + bind_domain + daily_report), VERSION 3.42.

Reconstructed from the leader's exact spec summary (111-line spec package).
Differential testing is based on this reconstruction; ambiguities are listed
in SPEC.md for verification against the original source.
"""
import re

DAILY_REPORT_TEXT_LIMIT = 8000

_GLOBAL_IPV6_RE = re.compile(r"inet6\s+([0-9a-fA-F:]+)/\d+\s+scope\s+global")
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def parse_sysctl_disabled(output):
    return (output or "").strip() == "1"


def parse_global_ipv6(output):
    m = _GLOBAL_IPV6_RE.search(output or "")
    return m.group(1) if m else None


def validate_subdomain(text):
    sub = (text or "").strip().lower().rstrip(".")
    if sub == "@":
        return (True, "@")
    if not sub or len(sub) > 253:
        return (False, None)
    for label in sub.split("."):
        if not _LABEL_RE.match(label):
            return (False, None)
    try:
        sub.encode("idna")
    except (UnicodeError, ValueError):
        return (False, None)
    return (True, sub)


def build_fqdn(subdomain, zone_name):
    if subdomain == "@":
        return zone_name
    return subdomain + "." + zone_name


def normalize_instance(inst):
    inst = inst or {}
    return {
        "id": inst.get("id"),
        "name": inst.get("name") or inst.get("display-name") or inst.get("id"),
        "public_ip": inst.get("public_ip") or inst.get("publicIp")
        or inst.get("public-ip"),
        "state": inst.get("state") or inst.get("lifecycle-state") or "",
    }


def _clean_chat_id(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n or None


def _clean_text(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    return text[:DAILY_REPORT_TEXT_LIMIT]


def default_daily_report():
    return {
        "on": False,
        "chat_id": None,
        "profile": None,
        "updated_at": None,
        "last_sent_at": None,
        "last_report": None,
        "last_report_at": None,
        "last_preview": None,
        "last_preview_at": None,
        "last_error": None,
        "last_error_at": None,
    }


def _keep_str(value):
    return value if isinstance(value, str) and value else None


def normalize_daily_report(raw):
    if not isinstance(raw, dict):
        return default_daily_report()
    return {
        "on": bool(raw.get("on")),
        "chat_id": _clean_chat_id(raw.get("chat_id")),
        "profile": _keep_str(raw.get("profile")),
        "updated_at": _keep_str(raw.get("updated_at")),
        "last_sent_at": _keep_str(raw.get("last_sent_at")),
        "last_report": _clean_text(raw.get("last_report")),
        "last_report_at": _keep_str(raw.get("last_report_at")),
        "last_preview": _clean_text(raw.get("last_preview")),
        "last_preview_at": _keep_str(raw.get("last_preview_at")),
        "last_error": _clean_text(raw.get("last_error")),
        "last_error_at": _keep_str(raw.get("last_error_at")),
    }


def build_daily_report_text(quota_text, usage_text):
    return "📰 每日报告\n\n" + quota_text + "\n\n" + usage_text


def dispatch(op, inp):
    inp = inp or {}
    if op == "parse_sysctl_disabled":
        return parse_sysctl_disabled(inp.get("output"))
    if op == "parse_global_ipv6":
        return parse_global_ipv6(inp.get("output"))
    if op == "validate_subdomain":
        ok, sub = validate_subdomain(inp.get("text"))
        return [ok, sub]
    if op == "build_fqdn":
        return build_fqdn(inp.get("subdomain"), inp.get("zone_name"))
    if op == "normalize_instance":
        return normalize_instance(inp.get("inst"))
    if op == "clean_chat_id":
        return _clean_chat_id(inp.get("value"))
    if op == "clean_text":
        return _clean_text(inp.get("value"))
    if op == "default_daily_report":
        return default_daily_report()
    if op == "normalize_daily_report":
        return normalize_daily_report(inp.get("raw"))
    if op == "build_daily_report_text":
        return build_daily_report_text(inp.get("quota_text"),
                                       inp.get("usage_text"))
    raise ValueError("unknown op: %s" % op)
