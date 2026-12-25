#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/email (VERSION 3.42).
Mirror of老大 spec text; ambiguities noted in SPEC.md. example.com only.
"""
import re

SENDER_FIELDS = ["id", "email-address", "lifecycle-state", "time-created"]
DOMAIN_FIELDS = ["id", "name", "description", "lifecycle-state",
                 "domain-verification-status", "is-spf", "active-dkim-id",
                 "time-created"]
DKIM_FIELDS = ["id", "name", "email-domain-id", "lifecycle-state",
               "lifecycle-details", "dns-subdomain-name",
               "cname-record-value", "txt-record-value", "key-length",
               "is-imported", "time-created"]

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
LABEL_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")


def extract_list(result):
    if isinstance(result, dict):
        data = result.get("data")
        return data if isinstance(data, list) else []
    if isinstance(result, list):
        return result
    return []


def is_valid_email(email):
    if not isinstance(email, str):
        return False
    return EMAIL_RE.fullmatch(email.strip()) is not None


def is_valid_domain(name):
    if not isinstance(name, str):
        return False
    s = name.strip()
    if not s or len(s) > 253:
        return False
    labels = s.split(".")
    if len(labels) < 2:
        return False
    return all(1 <= len(l) <= 63 and LABEL_RE.fullmatch(l) for l in labels)


def _simplify(item, fields):
    item = item if isinstance(item, dict) else {}
    return {f: item.get(f) for f in fields}


def simplify_sender(item):
    return _simplify(item, SENDER_FIELDS)


def simplify_domain(item):
    return _simplify(item, DOMAIN_FIELDS)


def simplify_dkim(item):
    return _simplify(item, DKIM_FIELDS)


def _dkims(dkims):
    return [d for d in dkims if isinstance(d, dict)] \
        if isinstance(dkims, list) else []


def active_dkim(domain, dkims):
    items = _dkims(dkims)
    active_id = domain.get("active-dkim-id") \
        if isinstance(domain, dict) else None
    if active_id:
        for d in items:
            if d.get("id") == active_id:
                return d
    for d in items:
        if str(d.get("lifecycle-state") or "").upper() == "ACTIVE":
            return d
    return None


def dns_records(domain_name, dkim):
    domain = domain_name.strip().rstrip(".") \
        if isinstance(domain_name, str) else ""
    dkim = dkim if isinstance(dkim, dict) else {}
    sub = dkim.get("dns-subdomain-name")
    cname = dkim.get("cname-record-value")
    txt = dkim.get("txt-record-value")
    records = []
    if sub and cname:
        records.append({"type": "CNAME", "name": f"{sub}.{domain}",
                        "content": cname, "purpose": "dkim",
                        "required": True})
    if sub and txt:
        records.append({"type": "TXT", "name": f"{sub}.{domain}",
                        "content": txt, "purpose": "dkim-txt",
                        "required": True})
    if domain:
        records.append({
            "type": "TXT", "name": domain,
            "content": "v=spf1 include:rp.oracleemaildelivery.com -all",
            "purpose": "spf", "required": True})
        records.append({
            "type": "TXT", "name": f"_dmarc.{domain}",
            "content": f"v=DMARC1; p=none; rua=mailto:postmaster@{domain}",
            "purpose": "dmarc", "required": False})
    return records


def smtp_host(region):
    if not region or not isinstance(region, str):
        return [False, "region 不能为空"]
    return [True, f"smtp.email.{region.strip()}.oci.oraclecloud.com"]


def ensure_dkim_decision(domain_state, dkims):
    state = str(domain_state or "").upper()
    if state != "ACTIVE":
        return [False, f"域名还在创建中（状态：{state}），请稍后再试"]
    items = _dkims(dkims)
    for d in items:
        if str(d.get("lifecycle-state") or "").upper() == "ACTIVE":
            return [True, d, False]
    if items:
        return [True, items[0], False]
    return [True, None, True]


def dispatch(op, inp):
    if op == "extract_list":
        return extract_list(inp.get("result"))
    if op == "is_valid_email":
        return is_valid_email(inp.get("email"))
    if op == "is_valid_domain":
        return is_valid_domain(inp.get("name"))
    if op == "simplify_sender":
        return simplify_sender(inp.get("item"))
    if op == "simplify_domain":
        return simplify_domain(inp.get("item"))
    if op == "simplify_dkim":
        return simplify_dkim(inp.get("item"))
    if op == "active_dkim":
        return active_dkim(inp.get("domain"), inp.get("dkims"))
    if op == "dns_records":
        return dns_records(inp.get("domain_name"), inp.get("dkim"))
    if op == "smtp_host":
        return smtp_host(inp.get("region"))
    if op == "ensure_dkim_decision":
        return ensure_dkim_decision(inp.get("domain_state"),
                                     inp.get("dkims"))
    raise ValueError(f"unknown op {op}")
