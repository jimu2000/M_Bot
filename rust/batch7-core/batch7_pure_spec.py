#!/usr/bin/env python3
"""Reconstructed pure-logic spec: cf_config + guard_key label (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Synthetic fake credentials only.
"""
import re


def default_config():
    return {"api_token": "", "api_key": "", "email": ""}


def _cfg(cfg):
    return cfg if isinstance(cfg, dict) else {}


def cf_configured(cfg):
    cfg = _cfg(cfg)
    if cfg.get("api_token"):
        return True
    return bool(cfg.get("api_key") and cfg.get("email"))


def cf_auth_mode(cfg):
    cfg = _cfg(cfg)
    if cfg.get("api_token"):
        return "token"
    if cfg.get("api_key") and cfg.get("email"):
        return "api_key"
    return None


def mask_cf_email(email):
    if not email or not isinstance(email, str) or "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    if local:
        return f"{local[0]}***@{domain}"
    return f"***@{domain}"


def validate_precheck(client_available, api_token, api_key, email):
    if not client_available:
        return [False, 0, "config"]
    if not api_token and not (api_key and email):
        return [False, 0, "config"]
    return [True, 0, "continue"]


_ASSIGN_RE = re.compile(
    r"""^\s*(?:export\s+)?(CF_Key|CF_Email)\s*=\s*['"]?([^\s'"]+)['"]?\s*$"""
)


def extract_cf_from_script(text):
    out = {"api_key": None, "email": None}
    for line in str(text or "").splitlines():
        m = _ASSIGN_RE.match(line)
        if not m:
            continue
        if m.group(1) == "CF_Key":
            out["api_key"] = m.group(2)
        else:
            out["email"] = m.group(2)
    return out


def guard_key_label(configured, lang):
    if lang == "en":
        return (
            "Guard key: configured (generated locally for this install)"
            if configured
            else "Guard key: not configured"
        )
    return "守护密钥：已配置（本机独立生成）" if configured else "守护密钥：未配置"


def dispatch(op, inp):
    inp = inp or {}
    if op == "default_config":
        return default_config()
    if op == "cf_configured":
        return cf_configured(inp.get("cfg"))
    if op == "cf_auth_mode":
        return cf_auth_mode(inp.get("cfg"))
    if op == "mask_cf_email":
        return mask_cf_email(inp.get("email"))
    if op == "validate_precheck":
        return validate_precheck(
            inp.get("client_available"),
            inp.get("api_token"),
            inp.get("api_key"),
            inp.get("email"),
        )
    if op == "extract_cf_from_script":
        return extract_cf_from_script(inp.get("text"))
    if op == "guard_key_label":
        return guard_key_label(inp.get("configured"), inp.get("lang"))
    raise ValueError(f"unknown op {op}")
