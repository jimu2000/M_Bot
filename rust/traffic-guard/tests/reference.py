#!/usr/bin/env python3
"""Differential-test reference: transcription of the decision logic in
oracle_traffic_guard.py v3.9 check_traffic() + _safe_rate_limit(),
with all I/O (vnstat/iptables/tc/Bark/state file) replaced by the
schema-v1 input dict. Used only to generate expected outputs; the
shipped logic is the Rust binary.
"""
import re


def safe_rate_limit(rate):
    if isinstance(rate, str) and re.fullmatch(r"[0-9]+(kbit|mbit|gbit)", rate):
        return rate
    return "1600kbit"


def decide(inp):
    current_month = inp["current_month"]
    if inp.get("last_month") != current_month:
        notified = []
        prev_streak = 0
    else:
        notified = list(inp.get("notified_stages", []))
        prev_streak = inp.get("vnstat_no_data_streak", 0)

    monthly_tx_gb = inp["monthly_tx_bytes"] / (1024 ** 3)
    limit = inp.get("monthly_limit_gb", 200.0)
    mode = inp.get("over_limit_mode", 0)
    vnstat_ok = inp.get("vnstat_ok", True)
    escalate_after = inp.get("vnstat_no_data_escalate_after", 6) or 6

    if not vnstat_ok:
        streak = prev_streak + 1
        if streak == 1:
            alert = "first"
        elif streak % escalate_after == 0:
            alert = "escalate"
        else:
            alert = "none"
        skip = True
    else:
        streak, alert, skip = 0, "none", False

    over_limit = bool(vnstat_ok and monthly_tx_gb >= limit)
    action = "none"
    if over_limit:
        if mode == 0:
            if not inp.get("chain_ok", True):
                action = "log_chain_unavailable"
            elif not inp.get("circuit_broken", False) and not inp.get(
                    "circuit_broken_v6", False):
                action = "trip_circuit_breaker"
        elif mode == 1:
            if not inp.get("rate_limited", False):
                action = "apply_rate_limit"
        else:
            action = "notify_only"

    stage_alert = None
    for stage in inp.get("stages", []):
        if monthly_tx_gb >= stage["limit_gb"] and stage["limit_gb"] not in notified:
            notified.append(stage["limit_gb"])
            stage_alert = stage
            break

    return {
        "monthly_tx_gb": monthly_tx_gb,
        "over_limit": over_limit,
        "action": action,
        "safe_rate_limit": safe_rate_limit(inp.get("rate_limit", "1600kbit")),
        "vnstat_alert": alert,
        "vnstat_streak": streak,
        "skip_over_limit": skip,
        "stage_alert_limit": stage_alert["limit_gb"] if stage_alert else None,
        "notified_stages": notified,
    }
