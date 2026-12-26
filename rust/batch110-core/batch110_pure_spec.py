#!/usr/bin/env python3
"""Batch110 pure spec: tgbot small modules (VERSION 3.56, zh).

cpu_model/guard_key/ipv6_toggle/menu_tracker/ssh_keygen/backup_watch.
Shadow-pool mirror only. No network/file/env/system-time access; time and
subprocess/SSH results are inputs, side effects are calls/store markers.
Synthetic instances/paths only; credentials appear as presence only.
"""
import copy
import re

CPU_COMMAND = "grep -m1 'model name' /proc/cpuinfo || lscpu"
CPU_TIMEOUT = 20
CPU_CACHE_TTL = 5
GUARD_REL = ".ssh/mbot_guard"
IPV6_WAIT = 10
IPV6_POLL = 1
PROC_ALL = "/proc/sys/net/ipv6/conf/all/disable_ipv6"
PROC_DEFAULT = "/proc/sys/net/ipv6/conf/default/disable_ipv6"
FORBIDDEN = [";", "&&", "||", "|", "`", "$(", "\n", "\r"]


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


def result_of(inp):
    r = inp.get("result")
    if isinstance(r, dict):
        return r
    if isinstance(r, str):
        return {"code": 0, "stdout": r, "stderr": ""}
    out = pick(inp, "output", "stdout")
    if out is not None or "code" in inp or "stderr" in inp:
        return {"code": inp.get("code", 0), "stdout": ss(out),
                "stderr": ss(inp.get("stderr"))}
    return {}


def code_of(r):
    n = num(r.get("code", r.get("exit_status", 0)))
    return int(n) if n is not None else 0


def stdout_of(r):
    return ss(r.get("stdout", r.get("output", "")))


def stderr_of(r):
    return ss(r.get("stderr", ""))


def first_line(text):
    for line in ss(text).splitlines():
        if line.strip():
            return line.strip()
    return ""


def trunc(text, n):
    return ss(text)[:n]


# ---------------- cpu_model ----------------

def parse_model_text(text):
    raw = ss(text)
    if not raw.strip():
        return None
    value = ""
    for line in raw.splitlines():
        if not line.strip():
            continue
        value = line.split(":", 1)[1] if ":" in line else line
        break
    value = value.replace("(R)", " ").replace("(r)", " ")
    value = " ".join(value.split())
    if not value:
        return None
    if "Neoverse-N1" in value:
        return "Ampere Altra"
    words = value.split(" ")
    for i, w in enumerate(words):
        if w == "AMD" and i + 1 < len(words) and words[i + 1] == "EPYC":
            return " ".join(words[i:i + 3])
    for i, w in enumerate(words):
        if w == "Ampere":
            return " ".join(words[i:i + 2])
    for i, w in enumerate(words):
        if w == "Intel":
            return " ".join(words[i:i + 4])
    return value[:40]


def parse_cpu_model(inp):
    text = pick(inp, "text", "output", "stdout")
    model = parse_model_text(text)
    return {"ok": True, "model": model, "value": model,
            "command": CPU_COMMAND, "timeout": CPU_TIMEOUT}


def cache_of(inp):
    c = inp.get("cache")
    if not isinstance(c, dict):
        c = inp.get("state")
    c = dct(c)
    return {"at": num_json(num(c.get("at"))) if num(c.get("at")) is not None else 0,
            "data": copy.deepcopy(dct(c.get("data"))),
            "path": c.get("path") if isinstance(c.get("path"), str) else None}


def cpu_cache_invalidate(inp):
    cache = {"at": 0, "data": {}, "path": None}
    return {"ok": True, "cache": cache, "state": copy.deepcopy(cache),
            "calls": []}


def cpu_cache_load(inp):
    cache = cache_of(inp)
    now = num(inp.get("now")) or 0
    path = ss(pick(inp, "path", "cache_path")) or "cpu_models.json"
    at = num(cache.get("at")) or 0
    if cache.get("path") == path and at and now - at < CPU_CACHE_TTL:
        return {"ok": True, "data": copy.deepcopy(cache["data"]),
                "cache": cache, "source": "memory", "calls": []}
    if estage(inp) in ("read", "other") or truthy(inp.get("read_error")):
        data = {}
    else:
        data = copy.deepcopy(dct(inp.get("data")))
    new_cache = {"at": num_json(now), "data": copy.deepcopy(data),
                 "path": path}
    return {"ok": True, "data": data, "cache": new_cache,
            "source": "file", "calls": [{"call": "read_cache", "path": path}]}


def entry_of(data, ident):
    if not isinstance(data, dict) or not ss(ident):
        return None
    e = data.get(ss(ident))
    if isinstance(e, dict):
        return copy.deepcopy(e)
    if isinstance(e, str) and e:
        return {"model": e}
    return None


def data_of(inp):
    d = inp.get("data")
    if isinstance(d, dict):
        return copy.deepcopy(d)
    c = inp.get("cache")
    if isinstance(c, dict) and isinstance(c.get("data"), dict):
        return copy.deepcopy(c["data"])
    return {}


def cpu_cached_entry(inp):
    data = data_of(inp)
    ident = pick(inp, "id", "instance_id")
    entry = entry_of(data, ident)
    model = ss(entry.get("model")) if entry else ""
    return {"ok": True, "entry": entry, "model": model or None,
            "cached": entry is not None, "data": data}


def checked_at(inp):
    v = pick(inp, "now_iso", "checked_at", "now")
    return v if isinstance(v, (str, int, float)) and not isinstance(v, bool) else None


def cpu_save_model(inp):
    data = data_of(inp)
    ident = ss(pick(inp, "id", "instance_id"))
    model = ss(inp.get("model")).strip()
    if not ident or not model:
        return {"ok": True, "saved": False, "data": data, "entry": None,
                "calls": []}
    entry = entry_of(data, ident) or {}
    entry["model"] = model
    entry.pop("error", None)
    ca = checked_at(inp)
    if ca is not None:
        entry["checked_at"] = ca
    data[ident] = entry
    return {"ok": True, "saved": True, "data": data, "entry": entry,
            "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]}


def cpu_delete_entry(inp):
    data = data_of(inp)
    ident = ss(pick(inp, "id", "instance_id"))
    if estage(inp) in ("read", "write", "other") or not ident \
            or ident not in data:
        return {"ok": True, "deleted": False, "data": data, "calls": []}
    del data[ident]
    return {"ok": True, "deleted": True, "data": data,
            "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]}


def cpu_prune_stale(inp):
    data = data_of(inp)
    keep = [ss(k) for k in lst(inp.get("keep"))]
    stale = [k for k in data if k not in keep]
    if not stale:
        return {"ok": True, "pruned": 0, "stale": [], "data": data,
                "calls": []}
    for k in stale:
        del data[k]
    return {"ok": True, "pruned": len(stale), "stale": stale, "data": data,
            "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]}


def host_for_ip(inp):
    ip = ss(pick(inp, "ip", "host")).strip()
    key_present = truthy(pick(inp, "key_present", "key_exists")) \
        or bool(ss(inp.get("key_path")).strip())
    if not ip or not key_present:
        return {"ok": True, "host": None, "value": None}
    recorded = inp.get("recorded")
    rec_port = None
    if isinstance(recorded, dict):
        rec_port = num(recorded.get("port"))
    elif isinstance(recorded, (int, float, str)) \
            and not isinstance(recorded, bool):
        rec_port = num(recorded)
    port = rec_port or num(inp.get("port")) or 22
    host = {"host": ip, "ip": ip, "port": int(port),
            "id": pick(inp, "id", "instance_id"),
            "recorded": rec_port is not None,
            "username": ss(pick(inp, "user", "username")) or "root",
            "key_present": True, "auto_trust": True}
    return {"ok": True, "host": host, "value": copy.deepcopy(host)}


LABELS = {
    "zh": {"detecting": "检测中…", "unknown": "未知",
           "error": "检测失败", "not_configured": "未配置 SSH 密钥",
           "no_output": "无输出", "model": "CPU 型号"},
    "en": {"detecting": "Detecting…", "unknown": "Unknown",
           "error": "Detection failed",
           "not_configured": "SSH key not configured",
           "no_output": "No output", "model": "CPU model"},
}


def lang_of(inp):
    return "en" if ss(inp.get("lang")) == "en" else "zh"


def cpu_labels(inp):
    lang = lang_of(inp)
    return {"ok": True, "lang": lang, "labels": copy.deepcopy(LABELS[lang]),
            "all": copy.deepcopy(LABELS)}


def fetch_cpu_model(inp):
    lang = lang_of(inp)
    timeout = num(inp.get("timeout"))
    timeout = int(timeout) if timeout and timeout > 0 else CPU_TIMEOUT
    host = inp.get("host")
    if not truthy(host):
        return {"ok": True, "model": None,
                "error": LABELS[lang]["not_configured"],
                "command": CPU_COMMAND, "timeout": timeout, "calls": []}
    stage = estage(inp)
    if stage in ("run", "timeout", "other"):
        detail = ss(inp.get("error")).strip()[:300] or stage
        return {"ok": True, "model": None, "error": detail,
                "command": CPU_COMMAND, "timeout": timeout,
                "calls": [{"call": "run_remote", "command": CPU_COMMAND,
                           "timeout": timeout}]}
    r = result_of(inp)
    calls = [{"call": "run_remote", "command": CPU_COMMAND,
              "timeout": timeout}]
    if code_of(r) != 0:
        detail = first_line(stderr_of(r) or stdout_of(r))[:120]
        return {"ok": True, "model": None,
                "error": detail or LABELS[lang]["error"],
                "command": CPU_COMMAND, "timeout": timeout, "calls": calls}
    model = parse_model_text(stdout_of(r))
    if not model:
        return {"ok": True, "model": None,
                "error": LABELS[lang]["no_output"],
                "command": CPU_COMMAND, "timeout": timeout, "calls": calls}
    return {"ok": True, "model": model, "error": None,
            "command": CPU_COMMAND, "timeout": timeout, "calls": calls}


def cpu_cached_error(inp):
    data = data_of(inp)
    entry = entry_of(data, pick(inp, "id", "instance_id"))
    error = ss(entry.get("error")) if entry else ""
    return {"ok": True, "error": error or None, "entry": entry,
            "cached": bool(error)}


def cpu_save_error(inp):
    data = data_of(inp)
    ident = ss(pick(inp, "id", "instance_id"))
    error = ss(inp.get("error")).strip()
    if not ident or not error:
        return {"ok": True, "saved": False, "data": data, "entry": None,
                "calls": []}
    entry = entry_of(data, ident) or {}
    if ss(entry.get("model")).strip():
        return {"ok": True, "saved": False, "data": data, "entry": entry,
                "calls": []}
    entry["error"] = error[:300]
    ca = checked_at(inp)
    if ca is not None:
        entry["checked_at"] = ca
    data[ident] = entry
    return {"ok": True, "saved": True, "data": data, "entry": entry,
            "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]}


def get_cpu_model(inp):
    data = data_of(inp)
    ident = pick(inp, "id", "instance_id")
    entry = entry_of(data, ident)
    cached_model = ss(entry.get("model")).strip() if entry else ""
    cached_error = ss(entry.get("error")).strip() if entry else ""
    if not truthy(inp.get("force")) and (cached_model or cached_error):
        return {"ok": True, "model": cached_model or None,
                "error": cached_error or None, "source": "cached",
                "data": data, "calls": []}
    fetched = fetch_cpu_model(inp)
    calls = list(fetched["calls"])
    if fetched["model"]:
        saved = cpu_save_model({**inp, "data": data,
                                "model": fetched["model"]})
        return {"ok": True, "model": fetched["model"], "error": None,
                "source": "fetch", "data": saved["data"],
                "calls": calls + saved["calls"]}
    saved = cpu_save_error({**inp, "data": data,
                            "error": fetched["error"] or ""})
    if cached_model:
        return {"ok": True, "model": cached_model,
                "error": fetched["error"], "source": "cached",
                "data": saved["data"], "calls": calls + saved["calls"]}
    return {"ok": True, "model": None, "error": fetched["error"],
            "source": "fetch", "data": saved["data"],
            "calls": calls + saved["calls"]}


# ---------------- guard_key ----------------

def join_path(base, rel):
    base = ss(base).strip().rstrip("/")
    return f"{base}/{rel}" if base else rel


def guard_default_path(inp):
    data_dir = ss(pick(inp, "data_dir", "base_dir")).strip()
    path = join_path(data_dir, GUARD_REL) if data_dir else GUARD_REL
    return {"ok": True, "path": path, "value": path, "relative": GUARD_REL}


def guard_configured(inp):
    path = ss(inp.get("path")).strip()
    is_file = truthy(pick(inp, "is_file", "exists", "configured"))
    configured = bool(path) and is_file if "path" in inp else is_file
    return {"ok": True, "configured": configured, "value": configured,
            "path": path or None}


def guard_label(inp):
    lang = lang_of(inp)
    cfg = guard_configured(inp)["configured"] \
        if ("is_file" in inp or "exists" in inp) \
        else truthy(inp.get("configured"))
    if lang == "en":
        label = "Guard key: configured" if cfg else "Guard key: not configured"
    else:
        label = "Guard 密钥：已配置" if cfg else "Guard 密钥：未配置"
    return {"ok": True, "label": label, "text": label, "configured": cfg,
            "lang": lang}


def parent_of(path):
    p = ss(path).rstrip("/")
    return p.rsplit("/", 1)[0] if "/" in p else "."


def guard_tighten(inp):
    path = ss(inp.get("path")).strip() or GUARD_REL
    calls = [{"call": "chmod", "path": parent_of(path), "mode": "0700"},
             {"call": "chmod", "path": path, "mode": "0600"}]
    if truthy(pick(inp, "pub_exists", "public_exists")):
        calls.append({"call": "chmod", "path": path + ".pub",
                      "mode": "0644"})
    return {"ok": True, "path": path, "calls": calls,
            "modes": {"parent": "0700", "private": "0600",
                      "public": "0644"}}


def expand_home(path, home):
    p = ss(path).strip()
    h = ss(home).strip().rstrip("/")
    if h and (p == "~" or p.startswith("~/")):
        return h + p[1:]
    return p


def guard_ensure(inp):
    home = pick(inp, "home", "data_dir")
    raw_path = ss(inp.get("path")).strip()
    if not raw_path:
        raw_path = join_path(ss(inp.get("data_dir")).strip(), GUARD_REL) \
            if ss(inp.get("data_dir")).strip() else GUARD_REL
    target = expand_home(raw_path, home)
    env = copy.deepcopy(dct(inp.get("env")))
    stage = estage(inp)
    stage_results = dct(inp.get("stage_results"))

    def finish(configured, created, calls, error=None):
        return {"ok": True, "configured": configured, "created": created,
                "value": [configured, created], "path": target,
                "env": env, "error": error, "calls": calls}

    exists = truthy(pick(inp, "exists", "configured", "is_file"))
    if exists:
        calls = []
        if stage in ("write", "other"):
            calls.append({"call": "warning", "stage": "tighten"})
        else:
            calls += guard_tighten({"path": target,
                                    "pub_exists": inp.get("pub_exists")})["calls"]
        env.setdefault("MBOT_GUARD_KEY", target)
        calls.append({"call": "set_config_env", "key": "MBOT_GUARD_KEY",
                      "value": target, "setdefault": True})
        return finish(True, False, calls)
    keygen = pick(inp, "keygen", "keygen_present", "which")
    if not truthy(keygen):
        return finish(False, False, [], "ssh-keygen not found")
    parent = parent_of(target)
    tmp = ss(inp.get("tmp_path")).strip() or parent + "/.mbot_guard.tmp"
    calls = [{"call": "makedirs", "path": parent, "mode": "0700"},
             {"call": "mkstemp", "path": tmp},
             {"call": "close", "path": tmp},
             {"call": "unlink", "path": tmp},
             {"call": "keygen",
              "argv": ["ssh-keygen", "-t", "ed25519", "-N", "",
                       "-C", "mbot-guard", "-f", tmp],
              "timeout": 30, "env": True}]
    kg = dct(stage_results.get("keygen"))
    kg_code = code_of(kg) if kg else 0
    if stage in ("keygen", "timeout", "other") or kg_code != 0:
        detail = (ss(kg.get("stderr")) or err_text(inp, stage))[-200:]
        calls.append({"call": "unlink", "path": tmp, "missing_ok": True})
        calls.append({"call": "unlink", "path": tmp + ".pub",
                      "missing_ok": True})
        return finish(False, False, calls, detail or "keygen failed")
    link_error = ss(pick(inp, "link_error")) or ss(
        dct(stage_results.get("link")).get("error"))
    if link_error == "exists" or stage == "exists":
        calls.append({"call": "link", "src": tmp, "dst": target,
                      "error": "exists"})
        calls += guard_tighten({"path": target,
                                "pub_exists": inp.get("pub_exists")})["calls"]
        calls.append({"call": "unlink", "path": tmp, "missing_ok": True})
        calls.append({"call": "unlink", "path": tmp + ".pub",
                      "missing_ok": True})
        env.setdefault("MBOT_GUARD_KEY", target)
        return finish(True, False, calls)
    if link_error or stage in ("write", "os"):
        calls.append({"call": "unlink", "path": tmp, "missing_ok": True})
        calls.append({"call": "unlink", "path": tmp + ".pub",
                      "missing_ok": True})
        return finish(False, False, calls, link_error or stage)
    calls.append({"call": "link", "src": tmp, "dst": target})
    calls.append({"call": "link", "src": tmp + ".pub",
                  "dst": target + ".pub"})
    calls.append({"call": "unlink", "path": tmp, "missing_ok": True})
    calls.append({"call": "unlink", "path": tmp + ".pub",
                  "missing_ok": True})
    calls += guard_tighten({"path": target, "pub_exists": True})["calls"]
    env.setdefault("MBOT_GUARD_KEY", target)
    calls.append({"call": "set_config_env", "key": "MBOT_GUARD_KEY",
                  "value": target, "setdefault": True})
    calls.append({"call": "info", "message": "guard key created"})
    return finish(True, True, calls)


# ---------------- ipv6_toggle ----------------

def ipv6_constants(inp):
    return {"ok": True,
            "sysctl_candidates": ["/sbin/sysctl", "sysctl"],
            "ip_candidates": ["/sbin/ip", "/usr/sbin/ip", "ip"],
            "detect_command": "command -v sysctl",
            "proc_all": PROC_ALL, "proc_default": PROC_DEFAULT,
            "disable_template": "{sysctl} -w net.ipv6.conf.all.disable_ipv6=1",
            "enable_template": "{sysctl} -w net.ipv6.conf.all.disable_ipv6=0",
            "ifaces_template": "ls /proc/sys/net/ipv6/conf",
            "read_template": "{sysctl} -n net.ipv6.conf.all.disable_ipv6",
            "wait": IPV6_WAIT, "poll": IPV6_POLL,
            "forbidden_fragments": list(FORBIDDEN)}


def detect_sysctl(inp):
    r = result_of(inp)
    if estage(inp) in ("run", "timeout", "other") or code_of(r) != 0:
        return {"ok": True, "sysctl": None, "value": None}
    found = stdout_of(r).strip()
    value = found if found in ("/sbin/sysctl", "sysctl") else None
    return {"ok": True, "sysctl": value, "value": value}


def ipv6_value(inp):
    v = pick(inp, "value", "disabled")
    if v is True:
        return 1
    n = num(v)
    return 1 if n == 1 else 0


def ipv6_set_command(inp):
    sysctl = ss(inp.get("sysctl")).strip() or "sysctl"
    v = ipv6_value(inp)
    command = (f"{sysctl} -w net.ipv6.conf.all.disable_ipv6={v} "
               f"net.ipv6.conf.default.disable_ipv6={v}")
    proc = f"echo {v} > {PROC_ALL} && echo {v} > {PROC_DEFAULT}"
    return {"ok": True, "command": command, "value": command,
            "proc_command": proc, "sysctl": sysctl, "disabled_value": v}


def ipv6_read_command(inp):
    sysctl = ss(inp.get("sysctl")).strip() or "sysctl"
    command = f"{sysctl} -n net.ipv6.conf.all.disable_ipv6"
    return {"ok": True, "command": command, "value": command,
            "proc_command": f"cat {PROC_ALL}", "sysctl": sysctl}


def parse_ipv6_disabled(inp):
    text = ss(pick(inp, "output", "stdout", "text")).strip()
    value = True if text == "1" else False if text == "0" else None
    return {"ok": True, "disabled": value, "value": value}


GLOBAL_RE = re.compile(r"inet6\s+([0-9a-fA-F:]+)(?:/\d+)?\s+scope\s+global")


def parse_global_ipv6(inp):
    text = ss(pick(inp, "output", "stdout", "text"))
    m = GLOBAL_RE.search(text)
    addr = m.group(1) if m else None
    return {"ok": True, "address": addr, "value": addr}


def probe_ipv6_disabled(inp):
    r = result_of(inp)
    if estage(inp) in ("run", "timeout", "other") or code_of(r) != 0:
        return {"ok": True, "disabled": None, "value": None,
                "command": ipv6_read_command(inp)["command"]}
    value = parse_ipv6_disabled({"output": stdout_of(r)})["disabled"]
    return {"ok": True, "disabled": value, "value": value,
            "command": ipv6_read_command(inp)["command"]}


def disable_ipv6(inp):
    command = ipv6_set_command({**inp, "value": 1})["command"]
    r = result_of(inp)
    calls = [{"call": "run", "command": command}]
    if estage(inp) in ("run", "timeout", "other") or code_of(r) != 0:
        detail = first_line(stderr_of(r) or stdout_of(r)) \
            or err_text(inp, "disable failed")
        return {"ok": True, "disabled": False, "value": False,
                "error": detail, "command": command, "calls": calls}
    probe = inp.get("probe")
    if isinstance(probe, dict):
        probe = probe_ipv6_disabled({"result": probe})["disabled"]
    elif probe is None and "probe_result" in inp:
        probe = probe_ipv6_disabled(
            {"result": inp.get("probe_result")})["disabled"]
    calls.append({"call": "probe",
                  "command": ipv6_read_command(inp)["command"]})
    if probe is not True:
        return {"ok": True, "disabled": False, "value": False,
                "error": "IPv6 禁用校验失败", "command": command,
                "calls": calls}
    return {"ok": True, "disabled": True, "value": True, "error": None,
            "command": command, "calls": calls}


def enable_ipv6(inp):
    command = ipv6_set_command({**inp, "value": 0})["command"]
    r = result_of(inp)
    calls = [{"call": "run", "command": command}]
    if estage(inp) in ("run", "timeout", "other") or code_of(r) != 0:
        detail = first_line(stderr_of(r) or stdout_of(r)) \
            or err_text(inp, "enable failed")
        return {"ok": True, "enabled": False, "value": False,
                "address": None, "error": detail, "command": command,
                "calls": calls}
    ifaces = [ss(x) for x in lst(inp.get("ifaces")) if ss(x)]
    for iface in ifaces:
        calls.append({"call": "run",
                      "command": f"{ss(inp.get('sysctl')).strip() or 'sysctl'} "
                                 f"-w net.ipv6.conf.{iface}.disable_ipv6=0"})
    wait = num(inp.get("wait"))
    wait = max(0.0, wait) if wait is not None else float(IPV6_WAIT)
    poll = num(inp.get("poll"))
    poll = poll if poll and poll > 0 else float(IPV6_POLL)
    max_attempts = int(wait // poll) + 1
    polls = lst(pick(inp, "poll_results", "results", "polls"))
    attempts = 0
    for item in polls[:max_attempts]:
        attempts += 1
        if isinstance(item, dict):
            text = stdout_of(item) if code_of(item) == 0 else ""
        else:
            text = ss(item)
        addr = parse_global_ipv6({"output": text})["address"]
        calls.append({"call": "poll_global", "attempt": attempts})
        if addr:
            return {"ok": True, "enabled": True, "value": True,
                    "address": addr, "error": None, "command": command,
                    "attempts": attempts,
                    "elapsed": num_json((attempts - 1) * poll),
                    "calls": calls}
        if attempts < max_attempts:
            calls.append({"call": "sleep", "seconds": num_json(poll)})
    return {"ok": True, "enabled": False, "value": False, "address": None,
            "error": "IPv6 地址未恢复", "command": command,
            "attempts": attempts, "elapsed": num_json(wait),
            "calls": calls}


# ---------------- menu_tracker ----------------

def norm_markup(markup):
    if markup is None:
        return None
    rows = None
    if isinstance(markup, dict):
        inner = markup.get("inline_keyboard")
        if inner is None and isinstance(markup.get("to_dict"), dict):
            inner = markup["to_dict"].get("inline_keyboard")
        rows = inner
    elif isinstance(markup, list):
        rows = markup
    if not isinstance(rows, list) or not rows:
        return None
    out = []
    for row in rows:
        cells = row if isinstance(row, list) else [row]
        norm_row = []
        for cell in cells:
            c = dct(cell)
            norm_row.append({"text": ss(c.get("text")),
                             "callback_data": ss(c.get("callback_data")),
                             "url": ss(c.get("url"))})
        out.append(norm_row)
    return out


def markup_equal(inp):
    old = norm_markup(pick(inp, "old", "old_markup"))
    new = norm_markup(pick(inp, "new", "new_markup", "markup"))
    return {"ok": True, "equal": old == new, "value": old == new,
            "old": old, "new": new}


def safe_edit_message(inp):
    message = dct(inp.get("message"))
    text = ss(inp.get("text"))
    markup = pick(inp, "markup", "reply_markup")
    parse = ss(pick(inp, "parse", "parse_mode")) or "HTML"
    chat_id = pick(inp, "chat_id") or message.get("chat_id") \
        or dct(message.get("chat")).get("id")
    message_id = pick(inp, "message_id") or message.get("message_id") \
        or message.get("id")
    if ss(message.get("text")) == text and markup_equal(
            {"old": message.get("markup", message.get("reply_markup")),
             "new": markup})["equal"]:
        return {"ok": True, "edited": False, "sent": False,
                "raised": False, "error": None, "calls": []}
    stage = estage(inp)
    edit_call = {"call": "edit", "chat_id": chat_id,
                 "message_id": message_id, "text": text,
                 "markup": copy.deepcopy(markup), "parse_mode": parse}
    if stage == "not_modified":
        return {"ok": True, "edited": False, "sent": False,
                "raised": False, "error": None, "calls": [edit_call]}
    if stage == "not_found":
        if chat_id is None:
            return {"ok": True, "edited": False, "sent": False,
                    "raised": False, "error": None, "calls": [edit_call]}
        return {"ok": True, "edited": False, "sent": True,
                "raised": False, "error": None,
                "calls": [edit_call,
                          {"call": "send", "chat_id": chat_id,
                           "text": text,
                           "markup": copy.deepcopy(markup),
                           "parse_mode": parse}]}
    if stage in ("other", "run"):
        return {"ok": True, "edited": False, "sent": False,
                "raised": True, "error": err_text(inp), "calls": [edit_call]}
    return {"ok": True, "edited": True, "sent": False, "raised": False,
            "error": None, "calls": [edit_call]}


def delete_message_safe(inp):
    chat_id = pick(inp, "chat_id", "chat")
    if isinstance(chat_id, dict):
        chat_id = chat_id.get("id")
    message_id = pick(inp, "id", "message_id")
    if chat_id is None or message_id is None:
        return {"ok": True, "deleted": False, "calls": [], "logs": []}
    call = {"call": "delete", "chat_id": chat_id, "message_id": message_id}
    if estage(inp) in ("not_found", "other", "run"):
        return {"ok": True, "deleted": False, "calls": [call],
                "logs": [{"level": "debug", "message": "delete failed"}]}
    return {"ok": True, "deleted": True, "calls": [call], "logs": []}


def live_map(state):
    live = state.get("live")
    if isinstance(live, dict):
        return copy.deepcopy(live)
    live = {}
    if state.get("live_message_id") is not None:
        live[ss(state.get("chat_id"))] = state.get("live_message_id")
    return live


def state_with_live(state, live):
    out = copy.deepcopy(dct(state))
    out["live"] = live
    return out


def delete_live_message(inp):
    state = dct(inp.get("state"))
    chat = ss(pick(inp, "chat_id", "chat"))
    except_id = pick(inp, "except_id", "except", "keep_id")
    live = live_map(state)
    old = live.pop(chat, None) if chat in live else live.pop("", None)
    calls = []
    deleted = None
    if old is not None and old != except_id:
        calls.append({"call": "delete", "chat_id": pick(inp, "chat_id", "chat"),
                      "message_id": old})
        deleted = old
    return {"ok": True, "state": state_with_live(state, live),
            "deleted_id": deleted, "old_id": old, "calls": calls}


def forget_live_message(inp):
    state = dct(inp.get("state"))
    chat = ss(pick(inp, "chat_id", "chat"))
    live = live_map(state)
    old = live.pop(chat, None) if chat in live else live.pop("", None)
    return {"ok": True, "state": state_with_live(state, live),
            "forgotten_id": old, "calls": []}


def menu_reply(inp):
    state = dct(inp.get("state"))
    query = dct(inp.get("query"))
    message = dct(inp.get("message"))
    chat_id = pick(inp, "chat_id", "chat")
    if isinstance(chat_id, dict):
        chat_id = chat_id.get("id")
    if chat_id is None:
        chat_id = dct(message.get("chat")).get("id") or message.get("chat_id")
    text = ss(inp.get("text"))
    markup = pick(inp, "markup", "reply_markup")
    parse = ss(pick(inp, "parse", "parse_mode")) or "HTML"
    calls = []
    tapped = None
    if query:
        calls.append({"call": "answer_query",
                      "query_id": query.get("id")})
        qmsg = dct(query.get("message"))
        tapped = qmsg.get("message_id", qmsg.get("id",
                                                  query.get("message_id")))
    gone = truthy(pick(inp, "message_gone", "gone"))
    sent_id = pick(inp, "sent_id", "sent_message_id")
    if message and not gone:
        calls.append({"call": "reply",
                      "message_id": message.get("message_id",
                                                message.get("id")),
                      "chat_id": chat_id, "text": text,
                      "markup": copy.deepcopy(markup), "parse_mode": parse})
    elif chat_id is not None:
        calls.append({"call": "send", "chat_id": chat_id, "text": text,
                      "markup": copy.deepcopy(markup),
                      "parse_mode": parse})
    else:
        sent_id = None
    if chat_id is not None and tapped is not None and tapped != sent_id:
        calls.append({"call": "delete", "chat_id": chat_id,
                      "message_id": tapped})
    live = live_map(state)
    key = ss(chat_id)
    if truthy(markup) and sent_id is not None and chat_id is not None:
        live[key] = sent_id
    else:
        live.pop(key, None)
    return {"ok": True, "state": state_with_live(state, live),
            "sent_id": sent_id, "tapped_id": tapped, "text": text,
            "markup": copy.deepcopy(markup), "parse_mode": parse,
            "calls": calls}


# ---------------- ssh_keygen / backup_watch ----------------

FAKE_PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISyntheticKeyMaterialOnly mbot"


def ssh_keygen(inp):
    which = pick(inp, "which", "keygen", "keygen_path")
    present = truthy(which) or truthy(inp.get("keygen_present"))
    if not present:
        return {"ok": True, "status": "unavailable", "available": False,
                "public_key": None, "private_present": False,
                "error": "ssh-keygen unavailable", "calls": []}
    stage = estage(inp)
    calls = [{"call": "mkdtemp"},
             {"call": "keygen",
              "argv": ["ssh-keygen", "-t", "ed25519", "-N", "",
                       "-f", "id_ed25519"],
              "check": True, "timeout": 30, "stdin": "devnull",
              "stdout": "pipe", "stderr": "pipe"}]
    if stage in ("timeout", "called", "keygen", "other"):
        calls.append({"call": "rmtree", "ignore_errors": True})
        return {"ok": True, "status": "unavailable", "available": False,
                "public_key": None, "private_present": False,
                "error": err_text(inp, "ssh-keygen unavailable"),
                "calls": calls}
    public = ss(pick(inp, "public_key", "public")).strip() or FAKE_PUB
    if not truthy(pick(inp, "public_present", "public_exists")) \
            and "public_key" not in inp and "public" not in inp:
        public = FAKE_PUB
    private_present = truthy(pick(inp, "private_present", "private_exists"))
    if "private_present" not in inp and "private_exists" not in inp:
        private_present = True
    calls.append({"call": "read_public"})
    calls.append({"call": "rmtree", "ignore_errors": True})
    return {"ok": True, "status": "ok", "available": True,
            "public_key": public, "private_present": private_present,
            "error": None, "calls": calls}


def validate_pasted_key(inp):
    text = ss(pick(inp, "text", "key", "public_key"))
    if estage(inp) == "value":
        return {"ok": True, "valid": False, "value": False,
                "error": err_text(inp, "公钥格式不正确")}
    if "PRIVATE KEY" in text:
        return {"ok": True, "valid": False, "value": False,
                "error": "不能粘贴私钥"}
    if text.strip() and len(text.split()) < 2:
        return {"ok": True, "valid": False, "value": False,
                "error": "公钥格式不正确"}
    return {"ok": True, "valid": True, "value": True, "error": None}


def backup_watch_thread(inp):
    state = inp.get("state")
    lifecycle = ss(state.get("lifecycle_state", state.get("state", ""))) \
        if isinstance(state, dict) else ss(state)
    max_seconds = num(inp.get("max_seconds"))
    max_seconds = max_seconds if max_seconds and max_seconds > 0 else 1800
    minutes = int(max_seconds // 60)
    stage = estage(inp)
    if stage == "timeout":
        text = f"💾 备份超时（{minutes} 分钟）"
        status = "timeout"
    elif stage in ("other", "run"):
        text = "💾 备份状态未知"
        status = "unknown"
    elif lifecycle.upper() == "AVAILABLE":
        text = "💾 备份完成"
        status = "available"
    else:
        text = f"💾 备份失败：{lifecycle or '未知'}"
        status = "failed"
    return {"ok": True, "status": status, "text": text,
            "group": "bootbackup", "dual": True,
            "calls": [{"call": "notify", "group": "bootbackup",
                       "dual": True, "text": text}]}


def start_backup_watch(inp):
    token = truthy(pick(inp, "token_present", "token"))
    chat = pick(inp, "chat_id", "chat")
    ident = pick(inp, "id", "backup_id", "instance_id")
    if not token or chat is None or not ss(ident):
        return {"ok": True, "started": False, "thread": None, "calls": []}
    thread = {"daemon": True, "target": "backup_watch_thread",
              "chat_id": chat, "id": ident}
    return {"ok": True, "started": True, "thread": thread,
            "calls": [{"call": "start_thread", **thread}]}


OPS = {
    "parse_cpu_model": parse_cpu_model,
    "cpu_cache_invalidate": cpu_cache_invalidate,
    "cpu_cache_load": cpu_cache_load,
    "cpu_cached_entry": cpu_cached_entry,
    "cpu_save_model": cpu_save_model,
    "cpu_delete_entry": cpu_delete_entry,
    "cpu_prune_stale": cpu_prune_stale,
    "host_for_ip": host_for_ip,
    "cpu_labels": cpu_labels,
    "fetch_cpu_model": fetch_cpu_model,
    "cpu_cached_error": cpu_cached_error,
    "cpu_save_error": cpu_save_error,
    "get_cpu_model": get_cpu_model,
    "guard_default_path": guard_default_path,
    "guard_configured": guard_configured,
    "guard_label": guard_label,
    "guard_tighten": guard_tighten,
    "guard_ensure": guard_ensure,
    "ipv6_constants": ipv6_constants,
    "detect_sysctl": detect_sysctl,
    "ipv6_set_command": ipv6_set_command,
    "ipv6_read_command": ipv6_read_command,
    "parse_ipv6_disabled": parse_ipv6_disabled,
    "parse_global_ipv6": parse_global_ipv6,
    "probe_ipv6_disabled": probe_ipv6_disabled,
    "disable_ipv6": disable_ipv6,
    "enable_ipv6": enable_ipv6,
    "markup_equal": markup_equal,
    "safe_edit_message": safe_edit_message,
    "delete_message_safe": delete_message_safe,
    "delete_live_message": delete_live_message,
    "forget_live_message": forget_live_message,
    "menu_reply": menu_reply,
    "ssh_keygen": ssh_keygen,
    "validate_pasted_key": validate_pasted_key,
    "backup_watch_thread": backup_watch_thread,
    "start_backup_watch": start_backup_watch,
}
