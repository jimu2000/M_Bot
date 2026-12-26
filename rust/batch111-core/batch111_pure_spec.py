#!/usr/bin/env python3
"""Batch111 pure spec: tgbot/watchdog_auto (VERSION 3.56, zh).

Shadow-pool mirror only. No network/file/env/system-time access; time and
install/probe results are inputs, side effects are calls/store markers.
Synthetic instances/state only; credentials/tokens appear as presence only.
"""
import copy
import re

STATUS_FILE = "watchdog_auto_status.json"
NOTIFY_COOLDOWN = 3600
DEFAULT_ATTEMPTS = 3
DEFAULT_INTERVAL = 10


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def ss(v):
    if v is None:
        return ""
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v.is_integer() and abs(v) < 9e15:
        return str(int(v))
    if isinstance(v, (dict, list)):
        import json
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def num_json(v):
    if v is None:
        return None
    if float(v).is_integer() and abs(v) < 9e15:
        return int(v)
    return v


def estage(inp):
    return ss(inp.get("error_stage"))


def err_text(inp, default="操作失败"):
    return ss(inp.get("error")) or default


def pick(inp, *keys):
    for k in keys:
        if k in inp:
            return inp[k]
    return None


def records_of(inp):
    r = pick(inp, "records", "data", "statuses")
    return copy.deepcopy(r) if isinstance(r, dict) else {}


def expand_home(path, home):
    p = ss(path).strip()
    h = ss(home).strip().rstrip("/")
    if p == "~":
        return h or p
    if p.startswith("~/"):
        return (h + p[1:]) if h else p
    return p


def join_path(base, name):
    b = ss(base).strip().rstrip("/")
    if not b:
        return name
    return b + "/" + name


def parse_ts(v):
    """Epoch seconds from number or ISO-ish string; None if unparseable."""
    n = num(v)
    if n is not None and not isinstance(v, str):
        return n
    s = ss(v).strip()
    if not s:
        return None
    if n is not None and re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
        return n
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", s)
    if not m:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", s)
        if not m:
            return None
        y, mo, d = (int(x) for x in m.groups())
        hh = mm = sec = 0
    else:
        y, mo, d, hh, mm, sec = (int(x) for x in m.groups())
    if not (1 <= mo <= 12 and 1 <= d <= 31 and hh <= 23 and mm <= 59 and sec <= 60):
        return None
    # days since epoch (Howard Hinnant algorithm), UTC-naive
    yy = y - (1 if mo <= 2 else 0)
    era = (yy if yy >= 0 else yy - 399) // 400
    yoe = yy - era * 400
    mp = (mo + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    days = era * 146097 + doe - 719468
    return float(days * 86400 + hh * 3600 + mm * 60 + sec)


def stamp14(v):
    s = ss(v)
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 14:
        return digits[:14]
    if len(digits) == 8:
        return digits + "000000"
    return "19700101000000"


# ---------------------------------------------------------------- status path
def watchdog_status_path(inp):
    home = pick(inp, "home", "home_dir")
    env = dct(inp.get("env"))
    override = pick(inp, "override", "status_path", "path")
    if not truthy(override):
        override = pick(env, "MBOT_WATCHDOG_AUTO_STATUS",
                        "MBOT_WATCHDOG_AUTO_STATUS_PATH")
    if truthy(override):
        p = expand_home(override, home)
        if not p.endswith(".json"):
            p = join_path(p, STATUS_FILE)
        return {"ok": True, "path": p, "source": "override", "calls": []}
    env_dir = env.get("MBOT_WEB_DATA_DIR")
    if truthy(env_dir):
        return {"ok": True,
                "path": join_path(expand_home(env_dir, home), STATUS_FILE),
                "source": "env", "calls": []}
    data_dir = pick(inp, "data_dir", "web_data_dir")
    if truthy(data_dir):
        return {"ok": True,
                "path": join_path(expand_home(data_dir, home), STATUS_FILE),
                "source": "web_data_dir", "calls": []}
    base = expand_home("~/workspace/rbot-clone/web/data", home)
    return {"ok": True, "path": join_path(base, STATUS_FILE),
            "source": "fallback", "calls": []}


def load_all_status(inp):
    stage = estage(inp)
    if stage == "file_not_found":
        return {"ok": True, "records": {}, "logs": [], "calls": []}
    if stage in ("os", "value", "other"):
        return {"ok": True, "records": {},
                "logs": [{"level": "warning",
                          "message": "watchdog 状态文件读取失败: "
                                     + err_text(inp, stage)}],
                "calls": []}
    data = inp.get("data")
    if data is None:
        data = inp.get("records")
    if data is None:
        return {"ok": True, "records": {}, "logs": [], "calls": []}
    if not isinstance(data, dict):
        return {"ok": True, "records": {},
                "logs": [{"level": "warning",
                          "message": "watchdog 状态文件格式异常，已忽略"}],
                "calls": []}
    return {"ok": True, "records": copy.deepcopy(data), "logs": [],
            "calls": []}


def status_file_error(inp):
    stage = estage(inp)
    if stage == "file_not_found":
        return {"ok": True, "value": None, "calls": []}
    if stage in ("os", "value", "other"):
        return {"ok": True, "value": err_text(inp, stage), "calls": []}
    data = inp.get("data")
    if data is None:
        data = inp.get("records")
    if data is not None and not isinstance(data, dict):
        return {"ok": True, "value": "状态文件格式异常", "calls": []}
    return {"ok": True, "value": None, "calls": []}


def load_status_for_write(inp):
    stage = estage(inp)
    data = inp.get("data")
    if data is None:
        data = inp.get("records")
    if stage == "file_not_found":
        return {"ok": True, "records": {}, "backup_path": None,
                "logs": [], "calls": []}
    bad = stage in ("os", "value", "other") or \
        (data is not None and not isinstance(data, dict))
    if not bad:
        return {"ok": True,
                "records": copy.deepcopy(data) if isinstance(data, dict) else {},
                "backup_path": None, "logs": [], "calls": []}
    path = ss(pick(inp, "path", "status_path")) or STATUS_FILE
    backup = path + ".corrupt-" + stamp14(pick(inp, "now", "now_iso"))
    calls = [{"call": "replace_file", "from": path, "to": backup}]
    logs = [{"level": "warning",
             "message": "watchdog 状态文件损坏，已备份为 " + backup}]
    if truthy(inp.get("backup_error")) or stage == "backup":
        logs.append({"level": "warning",
                     "message": "watchdog 状态文件备份失败: "
                                + ss(inp.get("backup_error"))})
    return {"ok": True, "records": {}, "backup_path": backup,
            "logs": logs, "calls": calls}


# ------------------------------------------------------------------- records
def watchdog_key(inp):
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    if ident:
        return {"ok": True, "value": ident, "calls": []}
    if ip:
        return {"ok": True, "value": "ip:" + ip, "calls": []}
    return {"ok": True, "value": None, "calls": []}


def _key_of(ident, ip):
    if ident:
        return ident
    if ip:
        return "ip:" + ip
    return None


def _owner(rec):
    return ss(pick(rec, "id", "instance_id")).strip()


def _rec_ip(rec):
    return ss(pick(rec, "public_ip", "ip", "public-ip")).strip()


def _matches(rec, ident, ip):
    if not isinstance(rec, dict):
        return False
    owner = _owner(rec)
    if owner and ident and owner != ident:
        return False
    if ip and _rec_ip(rec) == ip:
        return True
    if ident and owner == ident:
        return True
    return False


def record_matches(inp):
    rec = inp.get("record")
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    return {"ok": True, "value": _matches(rec, ident, ip), "calls": []}


def _find(records, ident, ip):
    for cand in (ident, ("ip:" + ip) if ip else ""):
        if cand and isinstance(records.get(cand), dict) and \
                _matches(records[cand], ident, ip):
            return cand, records[cand]
    for k, rec in records.items():
        if isinstance(rec, dict) and _matches(rec, ident, ip):
            return k, rec
    return None, None


def find_watchdog_record(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    k, rec = _find(records, ident, ip)
    return {"ok": True, "key": k,
            "value": copy.deepcopy(rec) if rec is not None else None,
            "calls": []}


def get_watchdog_status(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    k, rec = _find(records, ident, ip)
    return {"ok": True, "key": k,
            "value": copy.deepcopy(rec) if rec is not None else None,
            "calls": []}


def record_watchdog_status(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    key = _key_of(ident, ip)
    if key is None:
        return {"ok": True, "value": None, "key": None,
                "records": records, "calls": []}
    found_key, existing = _find(records, ident, ip)
    existing = existing if isinstance(existing, dict) else {}
    probe = truthy(inp.get("probe"))
    state = ss(inp.get("state")).strip()
    if probe and ss(existing.get("state")).strip() == "installing":
        return {"ok": True, "value": None, "key": found_key or key,
                "records": records, "calls": []}
    if "expected" in inp or "expected_updated_at" in inp:
        expected = pick(inp, "expected_updated_at", "expected")
        if ss(expected) != "UNSET" and \
                ss(existing.get("updated_at")) != ss(expected):
            return {"ok": True, "value": None, "key": found_key or key,
                    "records": records, "calls": []}
    error = ss(inp.get("error")) if "error" in inp else ss(existing.get("error"))
    if probe and existing and ss(existing.get("state")).strip() == state \
            and ss(existing.get("error")) == error \
            and not truthy(existing.get("last_probe_error")):
        return {"ok": True, "value": copy.deepcopy(existing),
                "key": found_key or key, "records": records, "calls": []}
    merged = copy.deepcopy(existing)
    if ident:
        merged["id"] = ident
    if ip:
        merged["public_ip"] = ip
    for field in ("name", "region"):
        if truthy(inp.get(field)):
            merged[field] = inp[field]
    if state:
        merged["state"] = state
    merged["error"] = error
    if "action" in inp:
        merged["action"] = inp.get("action")
    merged["last_probe_error"] = None
    now_iso = pick(inp, "now_iso", "now")
    if truthy(now_iso):
        merged["updated_at"] = now_iso
    store_key = found_key or key
    records[store_key] = merged
    calls = [{"call": "makedirs", "mode": "0700"},
             {"call": "flock"},
             {"call": "atomic_write", "key": store_key}]
    return {"ok": True, "value": copy.deepcopy(merged), "key": store_key,
            "records": records, "calls": calls}


# --------------------------------------------------------------------- probe
def probe_output_valid(inp):
    result = inp.get("result") if isinstance(inp.get("result"), dict) else {}
    code = num(pick(inp, "code") if "code" in inp else result.get("code"))
    out = pick(inp, "output", "stdout")
    if out is None:
        out = result.get("stdout")
    valid = code == 0 and any(
        line.strip().startswith("SCRIPT=") for line in ss(out).splitlines())
    return {"ok": True, "value": bool(valid), "calls": []}


def _probe_state(status):
    if isinstance(status, str):
        s = status.strip().lower().replace(" ", "_").replace("-", "_")
        if s in ("tampered", "not_installed", "tripped", "limited",
                 "disabled", "enabled", "failed", "installing"):
            return s
        return "unknown" if s else "unknown"
    st = dct(status)
    if truthy(st.get("tampered")) or st.get("integrity_ok") is False:
        return "tampered"
    if st.get("installed") is False:
        return "not_installed"
    if truthy(st.get("tripped")):
        return "tripped"
    if truthy(st.get("limited")):
        return "limited"
    if truthy(st.get("disabled")) or st.get("enabled") is False and \
            "enabled" in st and not truthy(st.get("failed")):
        # explicit disabled flag wins; enabled=False alone handled below
        if truthy(st.get("disabled")):
            return "disabled"
    if truthy(st.get("enabled")):
        return "enabled"
    if truthy(st.get("failed")) or truthy(st.get("error")):
        return "failed"
    if "enabled" in st and st.get("enabled") is False:
        return "disabled"
    state = ss(st.get("state")).strip().lower()
    if state in ("tampered", "not_installed", "tripped", "limited",
                  "disabled", "enabled", "failed", "installing"):
        return state
    return "unknown"


def probe_state(inp):
    status = pick(inp, "status", "probe", "state")
    return {"ok": True, "value": _probe_state(status), "calls": []}


PROBE_ERRORS = {
    "tampered": ("安全守护完整性校验失败", "Watchdog integrity check failed"),
    "tripped": ("安全守护已触发熔断", "Watchdog circuit breaker tripped"),
    "limited": ("安全守护处于限流状态", "Watchdog is rate limited"),
    "failed": ("安全守护检查失败", "Watchdog check failed"),
}


def probe_state_error(inp):
    state = ss(pick(inp, "state", "probe_state")).strip().lower()
    if state not in PROBE_ERRORS and inp.get("status") is not None:
        state = _probe_state(inp.get("status"))
    pair = PROBE_ERRORS.get(state)
    lang = ss(inp.get("lang")).strip().lower()
    value = None
    if pair:
        value = pair[1] if lang == "en" else pair[0]
    return {"ok": True, "value": value, "state": state, "calls": []}


def record_probe_failure(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    key = _key_of(ident, ip)
    if key is None:
        return {"ok": True, "value": None, "key": None,
                "records": records, "calls": []}
    found_key, existing = _find(records, ident, ip)
    if existing is None:
        if key not in records:
            return {"ok": True, "value": None, "key": key,
                    "records": records, "calls": []}
        found_key, existing = key, records[key]
    merged = copy.deepcopy(existing)
    merged["last_probe_error"] = ss(inp.get("error"))
    now_iso = pick(inp, "now_iso", "now")
    if truthy(now_iso):
        merged["last_probe_at"] = now_iso
    records[found_key] = merged
    return {"ok": True, "value": copy.deepcopy(merged), "key": found_key,
            "records": records,
            "calls": [{"call": "flock"},
                      {"call": "atomic_write", "key": found_key}]}


STATE_LABELS = {
    "enabled": ("已启用", "Enabled"),
    "disabled": ("已禁用", "Disabled"),
    "installing": ("安装中", "Installing"),
    "failed": ("安装失败", "Install failed"),
    "tampered": ("完整性异常", "Tampered"),
    "tripped": ("已熔断", "Tripped"),
    "limited": ("限流中", "Limited"),
    "not_installed": ("未安装", "Not installed"),
    "unknown": ("未知", "Unknown"),
}


def watchdog_labels(inp):
    record = inp.get("record")
    probe = inp.get("probe")
    guard_labels = dct(inp.get("guard_labels"))
    if record is None and probe is None:
        return {"ok": True, "state": None, "error": None, "suffix": "",
                "zh": "安全守护：无记录", "en": "Watchdog: no record",
                "calls": []}
    rec = dct(record)
    if probe is not None:
        state = _probe_state(probe)
    else:
        state = ss(rec.get("state")).strip().lower()
        if state not in STATE_LABELS:
            state = "unknown" if state else "unknown"
    error = ss(pick(inp, "error")) or ss(rec.get("error")) or \
        ss(rec.get("last_probe_error"))
    if not error:
        pair = PROBE_ERRORS.get(state)
        error = pair[0] if pair else ""
    if state == "installing" and error and probe is not None and \
            _probe_state(probe) == "failed":
        state = "failed"
    zh_label, en_label = STATE_LABELS.get(state, STATE_LABELS["unknown"])
    custom = guard_labels.get(state)
    if isinstance(custom, dict):
        zh_label = ss(custom.get("zh")) or zh_label
        en_label = ss(custom.get("en")) or en_label
    elif truthy(custom):
        zh_label = ss(custom)
    last = ss(pick(rec, "last_probe_at", "updated_at"))[:10]
    suffix = (" · " + last) if last else ""
    zh = "安全守护：" + zh_label
    en = "Watchdog: " + en_label
    if error:
        zh += "（" + error + "）"
        en += " (" + error + ")"
    zh += suffix
    en += suffix
    return {"ok": True, "state": state, "error": error or None,
            "suffix": suffix, "zh": zh, "en": en, "calls": []}


def should_notify_watchdog(inp):
    record = inp.get("record")
    error = ss(inp.get("error"))
    if not isinstance(record, dict) or not record:
        return {"ok": True, "value": True, "calls": []}
    if ss(record.get("notify_signature")) != error:
        return {"ok": True, "value": True, "calls": []}
    last = parse_ts(pick(record, "notify_at", "last_notify_at"))
    now = parse_ts(pick(inp, "now_ts", "now", "now_iso"))
    if last is None or now is None:
        return {"ok": True, "value": True, "calls": []}
    return {"ok": True, "value": bool(now - last >= NOTIFY_COOLDOWN),
            "calls": []}


def mark_watchdog_notified(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    key = _key_of(ident, ip)
    if key is None:
        return {"ok": True, "value": None, "key": None,
                "records": records, "calls": []}
    found_key, existing = _find(records, ident, ip)
    merged = copy.deepcopy(existing) if isinstance(existing, dict) else {}
    if ident:
        merged["id"] = ident
    if ip:
        merged["public_ip"] = ip
    merged["notify_signature"] = ss(inp.get("error"))
    now_iso = pick(inp, "now_iso", "now")
    if truthy(now_iso):
        merged["notify_at"] = now_iso
    store_key = found_key or key
    records[store_key] = merged
    return {"ok": True, "value": copy.deepcopy(merged), "key": store_key,
            "records": records,
            "calls": [{"call": "flock"},
                      {"call": "atomic_write", "key": store_key}]}


def evaluate_watchdog_status(inp):
    status = pick(inp, "status", "probe", "state")
    if status is None or status == {} or status == "":
        return {"ok": True, "issues": [], "state": "unknown", "calls": []}
    state = _probe_state(status)
    if state == "disabled":
        return {"ok": True, "issues": [], "state": state, "calls": []}
    st = dct(status)
    issues = []
    if state == "not_installed":
        issues.append("安全守护未安装")
    if state == "tampered":
        issues.append("安全守护完整性基线异常")
    if st.get("cron_ok") is False or st.get("cron") is False:
        issues.append("安全守护 cron 未配置")
    if st.get("security_ok") is False:
        issues.append("安全守护安全检查未通过")
    if st.get("systemd_timers_ok") is False or \
            st.get("systemd_timers") is False:
        issues.append("安全守护 systemd 定时器未配置")
    if st.get("selfheal_ok") is False or st.get("selfheal") is False:
        issues.append("安全守护自愈未启用")
    if truthy(st.get("network_conflict")):
        issues.append("安全守护网络规则冲突")
    return {"ok": True, "issues": issues, "state": state, "calls": []}


# ------------------------------------------------------------------- install
def default_watchdog_install(inp):
    host = inp.get("host")
    calls = [{"call": "bark_config"},
             {"call": "put_watchdog_files"},
             {"call": "run_install_script"},
             {"call": "install_vnstat"}]
    return {"ok": True, "host_present": host is not None,
            "steps": ["bark_config", "put_watchdog_files",
                      "run_install_script", "install_vnstat"],
            "calls": calls}


def default_watchdog_notify(inp):
    title = ss(inp.get("title"))
    body = ss(inp.get("body"))
    token_present = truthy(pick(inp, "token_present", "token"))
    chat = pick(inp, "chat_id", "chat")
    channels = []
    calls = []
    if token_present and chat is not None and ss(chat) != "":
        channels.append("telegram")
        calls.append({"call": "notify", "channel": "telegram",
                      "group": "watchdog-auto", "dual": True,
                      "title": title, "body": body})
    if truthy(pick(inp, "bark_configured", "bark")):
        channels.append("bark")
        calls.append({"call": "notify", "channel": "bark",
                      "group": "watchdog-auto", "dual": True,
                      "title": title, "body": body})
    return {"ok": True, "channels": channels, "group": "watchdog-auto",
            "dual": True, "calls": calls}


def run_watchdog_install(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    name = ss(inp.get("name")).strip() or ident or ip or "?"
    region = ss(inp.get("region")).strip()
    attempts_in = num(inp.get("attempts"))
    attempts = int(attempts_in) if attempts_in is not None else DEFAULT_ATTEMPTS
    attempts = max(1, attempts)
    interval = num(inp.get("interval"))
    interval = DEFAULT_INTERVAL if interval is None else interval
    calls = [{"call": "record_status", "state": "installing"}]
    logs = []
    host_missing = "host" in inp and inp.get("host") is None
    host = inp.get("host")
    if isinstance(host, dict) and truthy(host.get("type_error")):
        calls.append({"call": "install_host", "args": 1})
    results = lst(inp.get("results"))
    success = False
    error = ""
    used = 0
    if host_missing:
        used = 1
        error = "无可用 SSH 主机"
    else:
        for i in range(attempts):
            used = i + 1
            res = results[i] if i < len(results) else {}
            res = res if isinstance(res, dict) else {"ok": truthy(res)}
            stage = ss(res.get("error_stage"))
            if truthy(res.get("ok")) or (not stage and not res.get("error")):
                success = True
                error = ""
                break
            error = ss(res.get("error")) or stage or "安装失败"
            if stage in ("hostkey", "watchdog", "bark", "notify"):
                break
            if i + 1 < attempts:
                calls.append({"call": "sleep", "seconds": num_json(interval)})
    now_iso = pick(inp, "now_iso", "now")
    if success:
        calls.append({"call": "record_status", "state": "enabled",
                      "action": "install"})
        return {"ok": True, "state": "enabled", "attempts_used": used,
                "error": None, "notify_text": None, "records": records,
                "logs": logs, "calls": calls}
    calls.append({"call": "record_status", "state": "failed",
                  "error": error})
    # cooldown gate via existing record
    found_key, existing = _find(records, ident, ip)
    gate = should_notify_watchdog(
        {"record": existing, "error": error,
         "now_ts": pick(inp, "now_ts", "now", "now_iso")})
    notify_text = None
    if gate["value"]:
        notify_text = "⚠️ 安全守护重装失败：" + name
        if ip:
            notify_text += "（" + ip + "）"
        if region:
            notify_text += " · " + region
        notify_text += "\n" + error
        calls.append({"call": "mark_notified", "error": error})
        calls.append({"call": "notify", "group": "watchdog-auto",
                      "dual": True, "text": notify_text})
        if estage(inp) == "notify" or truthy(inp.get("notify_error")):
            logs.append({"level": "warning",
                         "message": "watchdog 失败通知发送失败: "
                                    + ss(inp.get("notify_error"))})
    else:
        calls.append({"call": "notify_cooldown_skip"})
    return {"ok": True, "state": "failed", "attempts_used": used,
            "error": error, "notify_text": notify_text,
            "records": records, "logs": logs, "calls": calls}


def schedule_watchdog_install(inp):
    records = records_of(inp)
    ident = ss(pick(inp, "id", "instance_id")).strip()
    ip = ss(pick(inp, "ip", "public_ip", "public-ip")).strip()
    key = _key_of(ident, ip)
    force = truthy(inp.get("force"))
    existing = inp.get("existing")
    if not isinstance(existing, dict):
        _, existing = _find(records, ident, ip)
    in_flight = [ss(x) for x in lst(inp.get("in_flight"))]
    if not force and isinstance(existing, dict) and \
            ss(existing.get("state")).strip() == "enabled" and \
            (not ip or _rec_ip(existing) == ip):
        return {"ok": True, "scheduled": False, "reason": "enabled",
                "key": key, "in_flight": in_flight, "records": records,
                "calls": []}
    if key is None or not ip:
        calls = []
        if key is not None:
            calls.append({"call": "record_status", "state": "failed",
                          "error": "无公网 IP"})
            rec = copy.deepcopy(existing) if isinstance(existing, dict) else {}
            if ident:
                rec["id"] = ident
            rec["state"] = "failed"
            rec["error"] = "无公网 IP"
            records[key] = rec
        return {"ok": True, "scheduled": False, "reason": "no_ip",
                "key": key, "in_flight": in_flight, "records": records,
                "calls": calls}
    if key in in_flight or ip in in_flight:
        return {"ok": True, "scheduled": False, "reason": "in_flight",
                "key": key, "in_flight": in_flight, "records": records,
                "calls": []}
    thread_name = "watchdog-auto-" + key[:24]
    calls = [{"call": "in_flight_add", "key": key},
             {"call": "record_status", "state": "installing"},
             {"call": "start_thread", "daemon": True, "name": thread_name,
              "target": "run_watchdog_install"},
             {"call": "in_flight_discard", "key": key}]
    return {"ok": True, "scheduled": True, "reason": None, "key": key,
            "thread": {"daemon": True, "name": thread_name},
            "in_flight": in_flight, "records": records, "calls": calls}


OPS = {
    "watchdog_status_path": watchdog_status_path,
    "load_all_status": load_all_status,
    "status_file_error": status_file_error,
    "load_status_for_write": load_status_for_write,
    "watchdog_key": watchdog_key,
    "record_watchdog_status": record_watchdog_status,
    "record_matches": record_matches,
    "find_watchdog_record": find_watchdog_record,
    "get_watchdog_status": get_watchdog_status,
    "probe_output_valid": probe_output_valid,
    "probe_state": probe_state,
    "probe_state_error": probe_state_error,
    "record_probe_failure": record_probe_failure,
    "watchdog_labels": watchdog_labels,
    "should_notify_watchdog": should_notify_watchdog,
    "mark_watchdog_notified": mark_watchdog_notified,
    "evaluate_watchdog_status": evaluate_watchdog_status,
    "default_watchdog_install": default_watchdog_install,
    "default_watchdog_notify": default_watchdog_notify,
    "run_watchdog_install": run_watchdog_install,
    "schedule_watchdog_install": schedule_watchdog_install,
}
