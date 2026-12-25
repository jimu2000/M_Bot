#!/usr/bin/env python3
"""Reconstructed pure-logic spec: gfw (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Fake keys only.
"""
import copy


def normalize_gfw_config(data):
    if not isinstance(data, dict):
        return {"api_key": "", "enabled": {}, "last_check": {}}
    return {
        "api_key": data.get("api_key") or "",
        "enabled": data.get("enabled") or {},
        "last_check": data.get("last_check") or {},
    }


def is_gfw_configured(cfg):
    if not isinstance(cfg, dict):
        cfg = {}
    return bool(str(cfg.get("api_key") or "").strip())


def mask_api_key(key):
    k = str(key or "").strip()
    if len(k) <= 10:
        return "****" if k else "未设置"
    return k[:4] + "…" + k[-4:]


def set_instance_enabled(cfg, instance_id, enabled, profile, region, name,
                         ip, default_profile, default_region):
    cfg = normalize_gfw_config(copy.deepcopy(cfg))
    if not isinstance(cfg["enabled"], dict):
        cfg["enabled"] = {}
    if enabled:
        cfg["enabled"][instance_id] = {
            "profile": profile or default_profile,
            "region": region or default_region,
            "name": name or instance_id,
            "ip": ip or "",
        }
    else:
        cfg["enabled"].pop(instance_id, None)
    return cfg


def record_check(cfg, instance_id, record, at):
    cfg = normalize_gfw_config(copy.deepcopy(cfg))
    if not isinstance(cfg["last_check"], dict):
        cfg["last_check"] = {}
    entry = dict(record) if isinstance(record, dict) else {}
    entry["at"] = at
    cfg["last_check"][instance_id] = entry
    return cfg


def evaluate_results(results):
    reported = 0
    reachable = 0
    for entry in results or []:
        result = entry.get("result") if isinstance(entry, dict) else None
        if not isinstance(result, list) or not result:
            continue
        reported += 1
        if any(isinstance(p, dict) and p.get("rtt") is not None
               for p in result):
            reachable += 1
    if reported < 3:
        verdict = "unknown"
        message = f"上报探针只有 {reported} 个（需要至少 3 个），无法判定"
    elif reachable / reported < 0.5:
        verdict = "blocked"
        message = f"国内 {reported} 个探针只有 {reachable} 个能 ping 通"
    else:
        verdict = "healthy"
        message = f"国内 {reported} 个探针 {reachable} 个能 ping 通"
    return {"verdict": verdict, "reachable": reachable,
            "reported": reported, "message": message}


def verdict_to_blocked(verdict):
    if isinstance(verdict, dict):
        verdict = verdict.get("verdict")
    if verdict == "blocked":
        return True
    if verdict == "healthy":
        return False
    return None


def dispatch(op, inp):
    inp = inp or {}
    if op == "normalize_gfw_config":
        return normalize_gfw_config(inp.get("data"))
    if op == "is_gfw_configured":
        return is_gfw_configured(inp.get("cfg"))
    if op == "mask_api_key":
        return mask_api_key(inp.get("key"))
    if op == "set_instance_enabled":
        return set_instance_enabled(
            inp.get("cfg"), inp.get("instance_id"), inp.get("enabled"),
            inp.get("profile"), inp.get("region"), inp.get("name"),
            inp.get("ip"), inp.get("default_profile"),
            inp.get("default_region"))
    if op == "record_check":
        return record_check(inp.get("cfg"), inp.get("instance_id"),
                            inp.get("record"), inp.get("at"))
    if op == "evaluate_results":
        return evaluate_results(inp.get("results"))
    if op == "verdict_to_blocked":
        return verdict_to_blocked(inp.get("verdict"))
    raise ValueError(f"unknown op {op}")
