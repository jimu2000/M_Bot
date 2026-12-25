#!/usr/bin/env python3
"""batch57 pure-logic spec: web/routes/system+monthly_cost (VERSION 3.42).
Synthetic samples/profile/costs only. Reconstruction from leader spec;
ambiguities noted in SPEC.md. No network/file/env/time (inputs only).
"""
import re


def _num(v, default=0.0):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    return default


def _int(v, default=0):
    if v is None:
        return default
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return int(v)
    try:
        return int(str(v).strip())
    except Exception:
        return default


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _route_error(kind, text):
    if not kind:
        return None
    if kind == "ValueError":
        return _err(400, text)
    return _err(502, "<oci_error:%s>" % ("" if text is None else text))


def cpu_times(line):
    parts = str(line or "").split()
    values = []
    for p in parts[1:]:
        try:
            values.append(int(p))
        except Exception:
            values.append(0)
    total = sum(values)
    idle = 0
    if len(values) > 3:
        idle += values[3]
    if len(values) > 4:
        idle += values[4]
    return [total, idle]


def net_bytes(lines):
    rx = tx = 0
    for line in lines or []:
        s = str(line)
        if ":" not in s:
            continue
        name, rest = s.split(":", 1)
        if name.strip() == "lo":
            continue
        fields = rest.split()
        try:
            rx += int(fields[0])
        except Exception:
            pass
        try:
            tx += int(fields[8])
        except Exception:
            pass
    return [rx, tx]


def meminfo(lines):
    out = {}
    for line in lines or []:
        s = str(line)
        if ":" not in s:
            continue
        key, rest = s.split(":", 1)
        parts = rest.split()
        if not parts:
            continue
        try:
            out[key.strip()] = int(parts[0])
        except Exception:
            out[key.strip()] = 0
    return out


def cpu_model(lines, read_error=None):
    if read_error:
        return "unknown"
    for line in lines or []:
        s = str(line)
        if s.startswith("model name"):
            value = s.partition(":")[2].strip()
            return value or "unknown"
    return "unknown"


def process_rss(lines, error=None):
    if error:
        return 0.0
    for line in lines or []:
        s = str(line)
        if s.startswith("VmRSS:"):
            parts = s.split()
            try:
                kb = int(parts[1])
            except Exception:
                return 0.0
            return round(kb / 1024, 1)
    return 0.0


def uptime_seconds(text, error=None):
    if error:
        return 0
    try:
        return int(float(str(text).split()[0]))
    except Exception:
        return 0


def _cpu_percent(samples):
    s = samples or {}
    c1 = s.get("cpu1") or [0, 0]
    c2 = s.get("cpu2") or [0, 0]
    dt = _num(c2[0] if len(c2) > 0 else 0) - _num(c1[0] if len(c1) > 0 else 0)
    di = _num(c2[1] if len(c2) > 1 else 0) - _num(c1[1] if len(c1) > 1 else 0)
    if dt <= 0:
        return 0.0
    return round(100 * (1 - di / dt), 1)


def _net_rate(samples, interval):
    s = samples or {}
    n1 = s.get("net1") or [0, 0]
    n2 = s.get("net2") or [0, 0]
    iv = _num(interval, 0.1) if interval is not None else 0.1
    if iv == 0:
        iv = 0.1
    rx = int((_num(n2[0] if len(n2) > 0 else 0) - _num(n1[0] if len(n1) > 0 else 0)) / iv)
    tx = int((_num(n2[1] if len(n2) > 1 else 0) - _num(n1[1] if len(n1) > 1 else 0)) / iv)
    return rx, tx


def _mem_parts(mem):
    m = mem or {}
    total = _num(m.get("MemTotal"))
    avail = _num(m.get("MemAvailable"))
    used = total - avail
    percent = round(100 * used / total, 1) if total else 0.0
    return total, avail, used, percent


def _disk_parts(disk):
    d = disk or {}
    total = _num(d.get("total"))
    used = _num(d.get("used"))
    free = _num(d.get("free"))
    percent = round(100 * used / total, 1) if total else 0.0
    return total, used, free, percent


def health_status(samples=None, mem=None, disk=None, model=None, cores=None,
                  rss=None, uptime=None, now=None, interval=None):
    total, avail, used, mpercent = _mem_parts(mem)
    dtotal, dused, dfree, dpercent = _disk_parts(disk)
    rx, tx = _net_rate(samples, interval)
    return {
        "cpu": {"model": model, "cores": cores or 0,
                "usagePercent": _cpu_percent(samples)},
        "memory": {"totalGB": round(total / 1048576, 1),
                   "usedGB": round(used / 1048576, 1),
                   "availableGB": round(avail / 1048576, 1),
                   "percent": mpercent},
        "disk": {"totalGB": round(dtotal / 1073741824, 1),
                 "usedGB": round(dused / 1073741824, 1),
                 "freeGB": round(dfree / 1073741824, 1),
                 "percent": dpercent},
        "network": {"rxBytesPerSec": rx, "txBytesPerSec": tx},
        "processRssInMB": rss if rss is not None else 0.0,
        "uptimeSeconds": uptime if uptime is not None else 0,
        "sampledAt": _int(now),
    }


def system_status(samples=None, mem=None, disk=None, interval=None):
    total, avail, used, mpercent = _mem_parts(mem)
    dtotal, dused, dfree, dpercent = _disk_parts(disk)
    rx, tx = _net_rate(samples, interval)
    return {
        "cpu_percent": _cpu_percent(samples),
        "memory": {"total_mb": round(total / 1024, 1),
                   "used_mb": round(used / 1024, 1),
                   "available_mb": round(avail / 1024, 1),
                   "percent": mpercent},
        "disk": {"total_gb": round(dtotal / 1073741824, 1),
                 "used_gb": round(dused / 1073741824, 1),
                 "free_gb": round(dfree / 1073741824, 1),
                 "percent": dpercent},
        "network": {"rx_bytes_per_sec": rx, "tx_bytes_per_sec": tx},
    }


def detect_services(unit_dir=None, existing_files=None):
    unit = unit_dir or "/etc/systemd/system"
    existing = set(existing_files or [])
    web = None
    for name in ("mbot-web", "rbot-clone-web"):
        if name + ".service" in existing:
            web = name
            break
    if web is None:
        return {"unit_dir": unit, "web": None, "bot": None}
    prefix = web.rsplit("-", 1)[0]
    bot_name = prefix + "-bot"
    bot = bot_name if bot_name + ".service" in existing else None
    return {"unit_dir": unit, "web": web, "bot": bot}


def restart_decision(web=None, bot=None):
    if not web:
        return _err(500, "找不到面板服务（非 systemd 安装），请手动重启")
    services = [web] + ([bot] if bot else [])
    message = ("正在重启面板与机器人，稍后页面自动刷新" if bot
               else "正在重启面板，稍后页面自动刷新")
    return {"status": 200,
            "body": {"ok": True, "message": message, "with_bot": bool(bot)},
            "services": services, "delay_seconds": 1, "daemon": True,
            "command": ["systemctl", "restart"] + services,
            "check": False, "stdout": "DEVNULL", "stderr": "DEVNULL"}


_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def monthly_route(month=None, refresh=False, now_month=None, entry=None,
                  monotonic=None, accounts=None, budget=None,
                  error_kind=None, error_text=None):
    m = month if month is not None else now_month
    if not isinstance(m, str) or not _MONTH_RE.match(m):
        return _err(400, "month 格式不对：%s，应为 YYYY-MM" % (m,))
    key = "month:" + m
    mono = _num(monotonic)
    if not refresh and entry and mono < _num(entry.get("expires")):
        return {"status": 200, "body": entry.get("payload"),
                "cached": True, "cache_key": key}
    e = _route_error(error_kind, error_text)
    if e:
        return e
    totals = {}
    for acc in accounts or []:
        if not isinstance(acc, dict) or acc.get("error"):
            continue
        currency = acc.get("currency") or "SGD"
        raw = acc.get("mtd_cost") or 0
        try:
            cost = float(raw)
        except Exception:
            cost = 0.0
        totals[currency] = totals.get(currency, 0.0) + cost
    totals = {k: round(v, 4) for k, v in totals.items()}
    payload = {"ok": True, "month": m, "budget": budget,
               "accounts": accounts or [], "totals": totals}
    return {"status": 200, "body": payload, "cached": False,
            "cache_key": key, "cache_expires": mono + 30}


def account_labels(profiles=None, labels=None, counts=None):
    labels = labels or {}
    counts = counts or {}
    billing, monthly = [], []
    for name in profiles or []:
        label = labels.get(name, name)
        billing.append({"name": name, "label": label})
        monthly.append({"name": name, "label": label,
                        "counts": counts.get(name)})
    return {"billing": billing, "monthly": monthly}


def _ok_merge(report):
    body = {"ok": True}
    if isinstance(report, dict):
        body.update(report)
    return {"status": 200, "body": body}


def billing_report_route(report=None):
    return _ok_merge(report)


def billing_check_route(outcome=None):
    o = outcome or {}
    body = {"ok": True, "manual": True, "stop_paid": False,
            "alerts": o.get("alerts") or []}
    report = o.get("report")
    if isinstance(report, dict):
        body.update(report)
    return {"status": 200, "body": body, "manual": True, "stop_paid": False}


def daily_status_route(report=None):
    return _ok_merge(report)


def daily_update_route(on=None, current_chat_id=None, bark_chat_id=None,
                       allowed_ids=None, state_report=None):
    fields = {"on": bool(on)}
    if on and not current_chat_id:
        chat = bark_chat_id
        if not chat and allowed_ids:
            chat = allowed_ids[0]
        if chat:
            fields["chat_id"] = chat
    out = _ok_merge(state_report)
    out["fields"] = fields
    return out


def daily_preview_route(default_profile=None, profiles=None, text=None,
                        error_kind=None, error_text=None, state_report=None):
    profiles = profiles or []
    if default_profile in profiles:
        profile = default_profile
    elif profiles:
        profile = profiles[0]
    else:
        profile = default_profile
    if error_kind == "OCIError":
        out = _err(502, "<oci_error:%s>" % ("" if error_text is None else error_text))
        out["record"] = {"error": True, "profile": profile}
        return out
    if error_kind:
        out = _err(502, "每日报告预览生成失败：%s" % (error_text,))
        out["record"] = {"error": True, "profile": profile}
        return out
    body = {"ok": True}
    if isinstance(state_report, dict):
        body.update(state_report)
    body.update({"profile": profile, "text": text,
                 "summary": "<summary>", "items": "<items>"})
    return {"status": 200, "body": body,
            "record": {"preview": True, "profile": profile}}


def cost_guard_status_route(report=None):
    return _ok_merge(report)


def cost_guard_update_route(body=None, error=None, cfg_report=None):
    fields = {k: v for k, v in (body or {}).items() if v is not None}
    if error:
        return _err(400, error)
    out = _ok_merge(cfg_report)
    out["fields"] = fields
    return out


def cost_guard_check_route(result=None, report=None):
    r = result or {}
    body = {"ok": True, "checked": r.get("checked"), "skipped": r.get("skipped"),
            "triggered": r.get("triggered"), "errors": r.get("errors")}
    if isinstance(report, dict):
        body.update(report)
    return {"status": 200, "body": body, "force": True}


_COST_GUARD_FIELDS = ["enabled", "threshold", "check_interval_minutes",
                      "include_free", "mode", "protect_last_downscale",
                      "release_unbound_ips", "delete_orphan_volumes", "notify"]
_ACK_FIELDS = ["delete_instances", "delete_volumes", "release_ips",
               "downscale_protected", "cross_region_delete", "stop_paid"]


def system_monthly_body_defaults():
    cg = {k: None for k in _COST_GUARD_FIELDS}
    cg["acknowledged"] = {k: False for k in _ACK_FIELDS}
    return {"daily_report": {"on": None}, "required": {"daily_report": ["on"]},
            "cost_guard": cg}


def system_monthly_constants():
    return {
        "sample_interval": 0.1,
        "unit_dir": "/etc/systemd/system",
        "web_services": ["mbot-web", "rbot-clone-web"],
        "bot_services": ["mbot-bot", "rbot-clone-bot"],
        "restart_delay_seconds": 1,
        "monthly_cache_seconds": 30,
        "budget": "<budget>",
        "routes": [
            {"method": "GET", "path": "/api/system"},
            {"method": "GET", "path": "/api/system/health"},
            {"method": "POST", "path": "/api/system/restart"},
            {"method": "GET", "path": "/api/monthly-cost"},
            {"method": "GET", "path": "/api/monthly-cost/billing-report"},
            {"method": "POST", "path": "/api/monthly-cost/billing-report/check"},
            {"method": "GET", "path": "/api/monthly-cost/daily-report"},
            {"method": "POST", "path": "/api/monthly-cost/daily-report"},
            {"method": "POST", "path": "/api/monthly-cost/daily-report/preview"},
            {"method": "GET", "path": "/api/monthly-cost/cost-guard"},
            {"method": "POST", "path": "/api/monthly-cost/cost-guard"},
            {"method": "POST", "path": "/api/monthly-cost/cost-guard/check"},
        ],
    }


OPS = {
    "cpu_times": lambda i: cpu_times(i.get("line")),
    "net_bytes": lambda i: net_bytes(i.get("lines")),
    "meminfo": lambda i: meminfo(i.get("lines")),
    "cpu_model": lambda i: cpu_model(i.get("lines"), i.get("read_error")),
    "process_rss": lambda i: process_rss(i.get("lines"), i.get("error")),
    "uptime_seconds": lambda i: uptime_seconds(i.get("text"), i.get("error")),
    "health_status": lambda i: health_status(
        i.get("samples"), i.get("mem"), i.get("disk"), i.get("model"),
        i.get("cores"), i.get("rss"), i.get("uptime"), i.get("now"),
        i.get("interval")),
    "system_status": lambda i: system_status(
        i.get("samples"), i.get("mem"), i.get("disk"), i.get("interval")),
    "detect_services": lambda i: detect_services(i.get("unit_dir"),
                                                 i.get("existing_files")),
    "restart_decision": lambda i: restart_decision(i.get("web"), i.get("bot")),
    "monthly_route": lambda i: monthly_route(
        i.get("month"), i.get("refresh"), i.get("now_month"), i.get("entry"),
        i.get("monotonic"), i.get("accounts"), i.get("budget"),
        i.get("error_kind"), i.get("error_text")),
    "account_labels": lambda i: account_labels(i.get("profiles"),
                                               i.get("labels"), i.get("counts")),
    "billing_report_route": lambda i: billing_report_route(i.get("report")),
    "billing_check_route": lambda i: billing_check_route(i.get("outcome")),
    "daily_status_route": lambda i: daily_status_route(i.get("report")),
    "daily_update_route": lambda i: daily_update_route(
        i.get("on"), i.get("current_chat_id"), i.get("bark_chat_id"),
        i.get("allowed_ids"), i.get("state_report")),
    "daily_preview_route": lambda i: daily_preview_route(
        i.get("default_profile"), i.get("profiles"), i.get("text"),
        i.get("error_kind"), i.get("error_text"), i.get("state_report")),
    "cost_guard_status_route": lambda i: cost_guard_status_route(i.get("report")),
    "cost_guard_update_route": lambda i: cost_guard_update_route(
        i.get("body"), i.get("error"), i.get("cfg_report")),
    "cost_guard_check_route": lambda i: cost_guard_check_route(
        i.get("result"), i.get("report")),
    "system_monthly_body_defaults": lambda i: system_monthly_body_defaults(),
    "system_monthly_constants": lambda i: system_monthly_constants(),
}
