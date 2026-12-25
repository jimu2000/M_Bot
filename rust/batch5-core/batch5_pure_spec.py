#!/usr/bin/env python3
"""Reconstructed pure-logic spec: keyboards + bark (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Bark fixtures synthetic fake only.
"""
from urllib.parse import urlparse

MENU_PAGE_SIZE = 22
MENU_KEYS = [
    "boot", "ip", "resume", "ipv6", "resize", "instances", "volumes",
    "users", "monitor", "autostart", "openport", "workflows", "clients",
    "health", "autoip", "presets", "subscription", "traffic", "quota",
    "tasks", "load", "memballoon", "memclear", "cost", "mfa", "disable",
    "delapi", "daily", "emails", "restart", "upgrade", "regions", "logs",
    "batch", "a1health", "traffic_guard", "keepalive", "sslwatch",
    "objectstorage", "email", "plans", "bark", "rescue", "oracleping",
    "cfip", "monthly_cost", "firewall", "a1audit", "emaildomains", "tftp",
    "cost_guard", "inbox", "security_guard", "domains",
]

STATE_WORDS = {
    "RUNNING": "运行中",
    "STOPPED": "已停止",
    "TERMINATED": "已终止",
}


def menu_page(page):
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    total_pages = (len(MENU_KEYS) + MENU_PAGE_SIZE - 1) // MENU_PAGE_SIZE
    page = max(0, min(page, total_pages - 1))
    start = page * MENU_PAGE_SIZE
    return {
        "keys": MENU_KEYS[start:start + MENU_PAGE_SIZE],
        "page": page,
        "total_pages": total_pages,
    }


def short_shape(shape):
    if not shape:
        return "?"
    text = str(shape).replace("VM.Standard.", "")
    if not text:
        return "?"
    return text.split(".")[0]


def instance_button_text(inst):
    if not isinstance(inst, dict):
        inst = {}
    name = inst.get("display-name") or str(inst.get("id") or "")[-4:]
    shape = short_shape(inst.get("shape"))
    ip = inst.get("public-ip")
    if ip:
        return f"{name} · {shape} · {ip}"
    state = str(inst.get("state") or "").upper()
    word = STATE_WORDS.get(state, state or "?")
    return f"{name} · {shape} · {word}"


def mask_bark_url(url):
    if not url:
        return "未设置"
    try:
        parsed = urlparse(str(url))
        host = parsed.netloc or parsed.path.strip("/").split("/")[0]
        tail = parsed.path.rstrip("/").split("/")[-1][-4:]
        if tail:
            return f"{parsed.scheme}://{host}/…{tail}"
        return f"{parsed.scheme}://{host}/…"
    except Exception:
        return "…"


def bark_configured(cfg):
    if not isinstance(cfg, dict):
        return False
    key = cfg.get("key")
    return bool(cfg.get("url")) and isinstance(key, str) and len(key) == 32


def dispatch(op, inp):
    inp = inp or {}
    if op == "menu_page":
        return menu_page(inp.get("page"))
    if op == "short_shape":
        return short_shape(inp.get("shape"))
    if op == "instance_button_text":
        return instance_button_text(inp.get("inst"))
    if op == "mask_bark_url":
        return mask_bark_url(inp.get("url"))
    if op == "bark_configured":
        return bark_configured(inp.get("cfg"))
    raise ValueError(f"unknown op {op}")
