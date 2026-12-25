#!/usr/bin/env python3
"""Reconstructed Python spec: task_store + _secure_io pure logic (VERSION 3.42).

Synthetic fake OCID/IP/token shapes only in fixtures.
Ambiguities documented in SPEC.md.
"""
import copy
import re

_OCID_RE = re.compile(r"ocid1\.[A-Za-z0-9._-]+")
_IPV4_RE = re.compile(r"\d+\.\d+\.\d+\.\d+")
_KV_RE = re.compile(
    r"(?i)(token|api_key|api-key|apikey|password|passwd|secret|bearer)"
    r"(\s*[:=]\s*[\"']?)([^\s\"',}\]]+)")


def redact_sensitive_text(text):
    if not text:
        return text
    if not isinstance(text, str):
        text = str(text)
    text = _OCID_RE.sub(lambda m: "ocid1.…" + m.group(0)[-4:], text)
    text = _IPV4_RE.sub("203.0.113.x", text)
    text = _KV_RE.sub(lambda m: m.group(1) + m.group(2) + "[已脱敏]", text)
    return text


def normalize(record, now):
    rec = dict(record) if isinstance(record, dict) else {}
    defaults = {
        "kind": "?", "status": "cancelled", "detail": "", "label": None,
        "logs": [], "result": None, "created_at": now, "origin": "web",
        "cancel_requested": False,
    }
    for key, value in defaults.items():
        if key not in rec:
            rec[key] = copy.deepcopy(value)
    return rec


def public_record(record):
    if not record:
        return record
    if not isinstance(record, dict):
        return record
    out = dict(record)
    out.pop("grab_spec", None)
    if isinstance(out.get("detail"), str):
        out["detail"] = redact_sensitive_text(out["detail"])
    if isinstance(out.get("logs"), list):
        out["logs"] = [redact_sensitive_text(str(x)) for x in out["logs"]]
    return out


def grab_success_to_dict(result):
    r = result if isinstance(result, dict) else {}
    return {
        "instance_id": r.get("instance_id"),
        "attempts": r.get("attempts"),
        "releases": r.get("releases"),
        "elapsed_seconds": r.get("elapsed_seconds"),
        "cpu_model": r.get("cpu_model"),
    }


def grab_success_from_dict(data):
    d = data if isinstance(data, dict) else {}
    return {
        "instance_id": d.get("instance_id") or "",
        "attempts": d.get("attempts") or 0,
        "releases": d.get("releases") or 0,
        "elapsed_seconds": d.get("elapsed_seconds") or 0.0,
        "cpu_model": d.get("cpu_model"),
    }


def stamp(message, time_text):
    return f"[{time_text}] {message}"


def dispatch(op, inp):
    inp = inp if isinstance(inp, dict) else {}
    if op == "redact_sensitive_text":
        return redact_sensitive_text(inp.get("text"))
    if op == "normalize":
        return normalize(inp.get("record"), inp.get("now"))
    if op == "public_record":
        return public_record(inp.get("record"))
    if op == "grab_success_to_dict":
        return grab_success_to_dict(inp.get("result"))
    if op == "grab_success_from_dict":
        return grab_success_from_dict(inp.get("data"))
    if op == "stamp":
        return stamp(inp.get("message"), inp.get("time_text"))
    raise ValueError(op)
