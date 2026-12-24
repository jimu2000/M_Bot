"""Python reference transcribed from M_Bot sources (see SPEC.md):
tgbot/notify.py, tgbot/bark.py, web/auth.py reserve_send,
handlers_extra _is_duplicate_switch, tgbot/monitoring.py cooldown.
Pure decision only; no sending."""
import math


def _chat_id(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and float(v).is_integer():
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            return None
    return None


def _strip_dup_title(title, body):
    if not title:
        return body
    prefix = title + "\n"
    return body[len(prefix):] if body.startswith(prefix) else body


def decide(inp):
    now = inp["now"]
    hour_window, day_window = int(now // 3600), int(now // 86400)
    hour_count = inp.get("hour_count", 0) if inp.get("hour_window", -1) == hour_window else 0
    day_count = inp.get("day_count", 0) if inp.get("day_window", -1) == day_window else 0

    if not inp.get("telegram_token_present") or inp.get("telegram_chat_id") is None:
        tg = ("skip", "not_configured", "not_configured")
    else:
        chat = _chat_id(inp.get("telegram_chat_id"))
        allowed = chat is not None and chat in [
            a for a in (_chat_id(x) for x in inp.get("allowed_chat_ids", []))
            if a is not None]
        tg = ("send", "eligible", "none") if allowed else (
            "skip", "chat_not_whitelisted", "blocked")
    if not inp.get("bark_enabled"):
        bark = ("skip", "not_enabled", "not_configured")
    elif not inp.get("bark_url_present") or inp.get("bark_key_len", 0) != 32:
        bark = ("skip", "not_configured", "not_configured")
    else:
        bark = ("send", "eligible", "none")

    reason, retry = "send", 0
    if not inp.get("triggered", True):
        reason = "not_triggered"
    elif inp.get("trigger_cooldown_seconds", 0) > 0 \
            and inp.get("last_triggered_ts") is not None \
            and now - inp["last_triggered_ts"] < inp["trigger_cooldown_seconds"]:
        reason = "trigger_cooldown"
        retry = max(1, math.ceil(
            inp["trigger_cooldown_seconds"] - (now - inp["last_triggered_ts"])))
    if reason == "send" and inp.get("dedup_window_seconds", 5) > 0 \
            and inp.get("event_key") \
            and inp.get("last_dedup_key") == inp.get("event_key") \
            and inp.get("last_dedup_ts") is not None \
            and now - inp["last_dedup_ts"] < inp.get("dedup_window_seconds", 5):
        reason = "duplicate"
        retry = max(1, math.ceil(
            inp.get("dedup_window_seconds", 5) - (now - inp["last_dedup_ts"])))
    if reason == "send" and inp.get("last_sent_ts") is not None:
        remaining = int(inp.get("cooldown_seconds", 60) - (now - inp["last_sent_ts"]))
        if remaining > 0:
            reason, retry = "cooldown", remaining
    if reason == "send" and hour_count >= inp.get("hourly_limit", 10):
        reason = "hourly_limit"
        retry = max(1, int((hour_window + 1) * 3600 - now) + 1)
    if reason == "send" and day_count >= inp.get("daily_limit", 30):
        reason = "daily_limit"
        retry = max(1, int((day_window + 1) * 86400 - now) + 1)
    if reason == "send" and tg[0] != "send" and bark[0] != "send":
        reason = "no_eligible_channel"
    send = reason == "send"

    def chan(c):
        return {"action": c[0] if send else "skip",
                "reason_code": c[1] if send or c[0] != "send" else "suppressed",
                "error_class": c[2]}

    title, body = inp.get("title", ""), inp.get("body", "")
    return {
        "schema_version": 1, "ok": True,
        "decision": "send" if send else "suppress",
        "reason_code": reason, "retry_after_seconds": retry,
        "channels": {"telegram": chan(tg), "bark": chan(bark)},
        "payload": ({
            "telegram_text": f"{title}\n\n{body}",
            "bark_title": title,
            "bark_body": _strip_dup_title(title, body),
            "bark_group": inp.get("group", "m-bot"),
            "bark_level": "active",
            "pin": bool(inp.get("pin")) and tg[0] == "send",
        } if send else None),
        "reservation": {"consumed": send, "release_on_failure": send},
        "next_state": {
            "last_dedup_key": inp.get("event_key") if send and inp.get("event_key")
            else inp.get("last_dedup_key"),
            "last_dedup_ts": now if send and inp.get("event_key")
            else inp.get("last_dedup_ts"),
            "last_sent_ts": now if send else inp.get("last_sent_ts"),
            "hour_window": hour_window,
            "hour_count": hour_count + (1 if send else 0),
            "day_window": day_window,
            "day_count": day_count + (1 if send else 0),
            "last_triggered_ts": now if send else inp.get("last_triggered_ts"),
        },
    }
