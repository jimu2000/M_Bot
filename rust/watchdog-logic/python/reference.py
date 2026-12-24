#!/usr/bin/env python3
"""Pure-logic reference for watchdog-logic differential tests.

Transcribed from jimu2000/M_Bot (MIT) tgbot/watchdog.py and
tgbot/watchdog_auto.py at commit 11b5a861, execution/install/
notification/SSH functions stripped. `validate_watchdog_settings`
has no verbatim source function; its semantics are defined in
SPEC.md from bark_settings_for_install's checks.
"""
import re
import time
from datetime import datetime
from urllib.parse import urlparse

NOTIFY_COOLDOWN_SECONDS = 3600


def parse_bark_url(url):
    if not url:
        return None, None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None, None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None, None
    server = f"{parsed.scheme}://{parsed.netloc}"
    device_key = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
    if not device_key:
        return None, None
    return server, device_key


def bark_settings_for_install(bark_cfg):
    cfg = bark_cfg or {}
    server, device_key = parse_bark_url(cfg.get("url") or "")
    enc_key = cfg.get("key") or ""
    if not server or not device_key or len(enc_key) != 32:
        return None
    return server, device_key, enc_key


def validate_watchdog_settings(settings):
    """Defined semantics (SPEC.md): mirror bark_settings_for_install."""
    cfg = settings or {}
    errors = []
    server, device_key = parse_bark_url(cfg.get("url") or "")
    if not server:
        errors.append("bark_url_invalid")
    elif not device_key:
        errors.append("bark_device_key_missing")
    enc_key = cfg.get("key") or ""
    if len(enc_key) != 32:
        errors.append("bark_enc_key_length")
    return {
        "valid": not errors,
        "errors": errors,
        "server": server,
        "device_key": device_key,
        "enc_key_length": len(enc_key),
    }


def parse_probe_output(text):
    status = {
        "installed": False, "auto": False, "enabled": False,
        "mode": None, "tripped": False, "limited": False,
        "cron": False, "timer": False, "systemd_available": False,
        "disabled": False, "security_installed": False,
        "security_cron": False, "security_timer": False,
        "selfheal_installed": False, "integrity_ok": False,
        "tampered": False, "degraded": False, "healthy": False,
        "sha256": "", "security_sha256": "", "selfheal_sha256": "",
        "network_conflict": False, "old_ultimate_cron": False,
    }
    if not text:
        return status
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if "=" in line:
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip()

    def _flag(key):
        return values.get(key) == "1"

    status["installed"] = _flag("SCRIPT")
    status["auto"] = _flag("AUTO")
    status["cron"] = _flag("CRON")
    status["timer"] = _flag("TIMER")
    status["systemd_available"] = _flag("SYSTEMD")
    status["disabled"] = _flag("DISABLED")
    status["security_installed"] = _flag("SECURITY")
    status["security_cron"] = _flag("SECURITY_CRON")
    status["security_timer"] = _flag("SECURITY_TIMER")
    status["selfheal_installed"] = _flag("SELFHEAL")
    status["enabled"] = (status["installed"] and not status["disabled"]
                         and (status["cron"] or status["timer"]))
    pairs = [("SHA", "BASE_SHA", "sha256"),
             ("SECURITY_SHA", "BASE_SECURITY_SHA", "security_sha256"),
             ("SELFHEAL_SHA", "BASE_SELFHEAL_SHA", "selfheal_sha256")]
    integrity = True
    for sha_key, base_key, field in pairs:
        sha = values.get(sha_key) or ""
        base = values.get(base_key) or ""
        status[field] = sha
        if not base or sha != base:
            integrity = False
        if base and sha != base:
            status["tampered"] = True
    status["integrity_ok"] = integrity
    dual_ok = status["cron"] and status["security_cron"] and (
        not status["systemd_available"]
        or (status["timer"] and status["security_timer"]))
    status["degraded"] = bool(
        status["enabled"] and (not dual_ok
                               or not status["systemd_available"]))
    status["healthy"] = bool(
        status["installed"] and status["auto"] and status["enabled"]
        and status["security_installed"] and status["selfheal_installed"]
        and dual_ok and integrity)
    status["old_ultimate_cron"] = _flag("OLD_ULTIMATE_CRON")
    status["network_conflict"] = bool(
        _flag("NET_DHCP") and _flag("NET_INET6_STATIC")) or bool(
        _flag("NET_DHCP") and _flag("NET_NETWORKING_FAILED")
        and not _flag("NET_DHCPCD"))
    mode = values.get("MODE")
    status["mode"] = int(mode) if mode and mode.isdigit() else None
    status["tripped"] = _flag("TRIPPED")
    status["limited"] = _flag("LIMITED")
    return status


def guard_status_label(status, lang="zh", auto_state=None, auto_error=None):
    en = lang == "en"
    if auto_state == "installing" and not (status or {}).get("enabled"):
        return ("Watchdog: auto-installing…" if en
                else "看门狗：自动安装中…")
    if auto_state == "failed" and not (status or {}).get("enabled"):
        reason = (auto_error or "").strip()
        if en:
            return f"Watchdog: auto-install failed ({reason})" if reason \
                else "Watchdog: auto-install failed"
        return f"看门狗：自动安装失败（{reason}）" if reason \
            else "看门狗：自动安装失败"
    if not status:
        return ("Watchdog: unknown (SSH unreachable)" if en
                else "看门狗：未知（SSH 连不上）")
    if status.get("tampered"):
        return ("Watchdog: script tampered (hash mismatch), reinstall "
                "advised" if en else "看门狗：脚本被篡改（哈希不一致），请一键重装")
    if not status.get("installed"):
        return "Watchdog: not installed" if en else "看门狗：未安装"
    if status.get("tripped"):
        return ("Watchdog: circuit breaker tripped!" if en
                else "看门狗：已熔断断网！")
    if status.get("limited"):
        return "Watchdog: rate-limiting" if en else "看门狗：限速中"
    if status.get("disabled"):
        return ("Watchdog: disabled by user" if en
                else "看门狗：已关闭（用户主动关闭）")
    if not status.get("enabled"):
        return ("Watchdog: installed, not enabled" if en
                else "看门狗：已安装，未开启")
    mode = status.get("mode")
    if en:
        mode_text = ("block mode" if mode == 0 else
                     "rate-limit mode" if mode == 1 else "enabled")
        label = f"Watchdog: enabled ({mode_text})"
        if status.get("degraded"):
            label += ", degraded trigger (cron/timer incomplete)"
        return label
    mode_text = "阻断模式" if mode == 0 else (
        "限速模式" if mode == 1 else "已开启")
    label = f"看门狗：已开启（{mode_text}）"
    if status.get("degraded"):
        label += "，触发降级（cron/timer 不全）"
    return label


_KEY_LINE_RE = re.compile(r"^BARK_(?:ENC_)?KEY\s*=\s*[\"']([^\"']+)[\"']")


def parse_extracted_keys(text):
    device_key, enc_key = "", ""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("BARK_ENC_KEY"):
            match = _KEY_LINE_RE.match(line)
            if match:
                enc_key = match.group(1)
        elif line.startswith("BARK_KEY"):
            match = _KEY_LINE_RE.match(line)
            if match:
                device_key = match.group(1)
    if device_key in ("xxxxxxxxx", "xxxxxxxx"):
        device_key = ""
    if enc_key == "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx":
        enc_key = ""
    return device_key, enc_key


def status_labels(record, probe=None):
    state = (record or {}).get("state")
    error = (record or {}).get("error")
    if probe is not None:
        return {
            "state": ("enabled" if probe.get("enabled") else state),
            "label_zh": guard_status_label(probe, "zh", state, error),
            "label_en": guard_status_label(probe, "en", state, error),
            "error": error,
        }
    if state == "enabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已开启", "label_en": "Watchdog: enabled"}
    if state == "disabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已关闭（用户主动关闭）",
                "label_en": "Watchdog: disabled by user"}
    if state in ("installing", "failed"):
        return {"state": state, "error": error,
                "label_zh": guard_status_label(None, "zh", state, error),
                "label_en": guard_status_label(None, "en", state, error)}
    return {"state": None, "error": None,
            "label_zh": "看门狗：未检测", "label_en": "Watchdog: not checked"}


def should_notify_failure(record, error, now_ts=None):
    if not record:
        return True
    if record.get("notify_signature") != (error or ""):
        return True
    last = record.get("last_notified_at")
    if not last:
        return True
    try:
        last_ts = datetime.fromisoformat(last).timestamp()
    except (ValueError, TypeError):
        return True
    now_ts = time.time() if now_ts is None else now_ts
    return now_ts - last_ts >= NOTIFY_COOLDOWN_SECONDS


def evaluate_probe(status):
    if not status or status.get("disabled"):
        return []
    issues = []
    if not status.get("installed"):
        issues.append("流量看门狗未安装")
    if status.get("tampered"):
        issues.append("守卫脚本哈希与基线不一致（疑似被篡改）")
    elif status.get("installed") and not status.get("integrity_ok"):
        issues.append("守卫脚本完整性基线缺失")
    if status.get("installed") and not status.get("cron"):
        issues.append("流量看门狗 cron 条目缺失")
    if not status.get("security_installed"):
        issues.append("安全守护未安装")
    elif not status.get("security_cron"):
        issues.append("安全守护 cron 条目缺失")
    if status.get("systemd_available"):
        if status.get("installed") and not status.get("timer"):
            issues.append("流量看门狗 systemd timer 未启用")
        if status.get("security_installed") \
                and not status.get("security_timer"):
            issues.append("安全守护 systemd timer 未启用")
    if not status.get("selfheal_installed"):
        issues.append("防篡改自愈脚本未安装")
    if status.get("network_conflict"):
        issues.append(
            "网络配置冲突（inet dhcp + inet6 static，DHCP 租约到期"
            "会失联）：可在实例详情一键改 inet6 auto")
    return issues


def run_op(request):
    """Dispatch one schema-v1 request dict to the reference result."""
    op = request["op"]
    if op == "parse_bark_url":
        server, device_key = parse_bark_url(request.get("url"))
        return {"server": server, "device_key": device_key}
    if op == "bark_settings_for_install":
        settings = bark_settings_for_install(request.get("bark_cfg"))
        if settings is None:
            return {"settings": None}
        server, device_key, enc_key = settings
        return {"settings": {"server": server, "device_key": device_key,
                             "enc_key": enc_key}}
    if op == "validate_watchdog_settings":
        return validate_watchdog_settings(request.get("settings"))
    if op == "parse_probe_output":
        return parse_probe_output(request.get("text"))
    if op == "guard_status_label":
        return {"label": guard_status_label(
            request.get("status"), request.get("lang") or "zh",
            request.get("auto_state"), request.get("auto_error"))}
    if op == "parse_extracted_keys":
        device_key, enc_key = parse_extracted_keys(request.get("text"))
        return {"device_key": device_key, "enc_key": enc_key}
    if op == "status_labels":
        return status_labels(request.get("record"), request.get("probe"))
    if op == "should_notify_failure":
        return {"should_notify": should_notify_failure(
            request.get("record"), request.get("error"),
            request.get("now_ts"))}
    if op == "evaluate_probe":
        return {"issues": evaluate_probe(request.get("status"))}
    raise ValueError(f"unknown op {op}")
