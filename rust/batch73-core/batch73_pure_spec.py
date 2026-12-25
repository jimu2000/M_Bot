"""Batch73 pure spec: web/routes/cert (VERSION 3.42). Synthetic only.

Side effects (glob/read/openssl/crypto/subprocess/thread) are inputs/markers.
"""
import math
import posixpath
import re

VERSION = "3.42"
DOMAIN_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
NGINX_RE = re.compile(r"^\s*ssl_certificate\s+([^;\s]+)\s*;", re.MULTILINE)
CN_RE = re.compile(r"(?:^|,)CN=([^,]+)")
NGINX_GLOBS = ["/etc/nginx/conf.d/*.conf", "/etc/nginx/sites-enabled/*",
               "/usr/local/etc/nginx/conf.d/*.conf"]
LEGO_DIRS = ["/etc/lego/certificates", "/root/.lego/certificates"]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _ok(body, status=200):
    return {"status": status, "body": {"ok": True, **body}}


def _valid(domain):
    return (isinstance(domain, str) and bool(domain) and len(domain) <= 253
            and DOMAIN_RE.match(domain) is not None)


def _join(*parts):
    out = ""
    for p in parts:
        if not isinstance(p, str):
            p = "" if p is None else str(p)
        if not out:
            out = p
        elif p.startswith("/"):
            out = p
        else:
            out = out.rstrip("/") + "/" + p if out != "/" else "/" + p
    return out


def _norm(p):
    if not isinstance(p, str):
        p = "" if p is None else str(p)
    return posixpath.normpath(p)


def _within(base, path):
    b = _norm(base)
    p = _norm(path)
    return p == b or p.startswith(b.rstrip("/") + "/")


def _files(inp):
    f = inp.get("files")
    return set(f) if isinstance(f, list) else set()


def valid_domain(inp):
    d = inp.get("domain")
    return {"valid": _valid(d), "domain": d}


def within_dir(inp):
    base, path = inp.get("base"), inp.get("path")
    return {"within": _within(base, path), "base": _norm(base),
            "path": _norm(path), "call": ["normpath"]}


def acme_enabled(inp):
    v = inp.get("isfile", inp.get("enabled"))
    return {"enabled": bool(v), "call": ["isfile:acme.sh"]}


def find_acme_cert(inp):
    domain, home = inp.get("domain"), inp.get("home") or ""
    files = _files(inp)
    if domain:
        if not _valid(domain):
            return {"domain": None, "path": None}
        for sub in (domain, domain + "_ecc"):
            path = _join(home, sub, domain + ".cer")
            if _within(home, path) and path in files:
                return {"domain": domain, "path": path}
        return {"domain": None, "path": None}
    matches = [m for m in (inp.get("matches") or [])
               if isinstance(m, str) and posixpath.basename(m) != "ca.cer"]
    if not matches:
        return {"domain": None, "path": None}
    path = sorted(matches)[0]
    name = posixpath.basename(posixpath.dirname(path))
    if name.endswith("_ecc"):
        name = name[:-4]
    return {"domain": name, "path": path}


def find_certbot_cert(inp):
    domain, live = inp.get("domain"), inp.get("live") or ""
    files = _files(inp)
    if domain:
        if not _valid(domain):
            return {"domain": None, "path": None}
        path = _join(live, domain, "fullchain.pem")
        if not _within(live, path) or path not in files:
            return {"domain": None, "path": None}
        return {"domain": domain, "path": path}
    matches = [m for m in (inp.get("matches") or []) if isinstance(m, str)]
    if not matches:
        return {"domain": None, "path": None}
    path = sorted(matches)[0]
    return {"domain": posixpath.basename(posixpath.dirname(path)),
            "path": path}


def find_lego_cert(inp):
    domain = inp.get("domain")
    dirs = inp.get("dirs") if isinstance(inp.get("dirs"), list) else LEGO_DIRS
    files = _files(inp)
    if domain:
        if not _valid(domain):
            return {"domain": None, "path": None}
        for d in dirs:
            path = _join(d, domain + ".crt")
            if _within(d, path) and path in files:
                return {"domain": domain, "path": path}
        return {"domain": None, "path": None}
    by_dir = inp.get("matches_by_dir") if isinstance(
        inp.get("matches_by_dir"), dict) else {}
    for d in dirs:
        matches = [m for m in (by_dir.get(d) or []) if isinstance(m, str)]
        if matches:
            path = sorted(matches)[0]
            name = posixpath.basename(path)
            if name.endswith(".crt"):
                name = name[:-4]
            return {"domain": name, "path": path}
    return {"domain": None, "path": None}


def nginx_cert_paths(inp):
    patterns = inp.get("patterns") if isinstance(
        inp.get("patterns"), list) else NGINX_GLOBS
    confs = inp.get("confs")
    contents = inp.get("contents") if isinstance(
        inp.get("contents"), dict) else {}
    exists = set(inp["exists"]) if isinstance(inp.get("exists"), list) else None
    paths, seen = [], set()
    for pat in patterns:
        if isinstance(confs, dict):
            lst = confs.get(pat) or []
        elif isinstance(confs, list):
            lst = confs
        else:
            lst = []
        for conf in sorted([c for c in lst if isinstance(c, str)]):
            text = contents.get(conf)
            if not isinstance(text, str):
                continue
            for m in NGINX_RE.finditer(text):
                p = m.group(1)
                if p in seen:
                    continue
                seen.add(p)
                if exists is None or p in exists:
                    paths.append(p)
    return {"paths": paths, "patterns": patterns, "call": ["glob", "read"]}


def cert_common_name(inp):
    stage = inp.get("error_stage")
    if inp.get("crypto_available") and stage != "crypto":
        attrs = inp.get("attrs") if isinstance(inp.get("attrs"), list) else []
        if attrs:
            first = attrs[0]
            value = first.get("value") if isinstance(first, dict) else first
            return {"cn": value, "source": "crypto",
                    "call": ["crypto_subject"]}
    call = ["openssl", "x509", "-noout", "-subject", "-nameopt", "RFC2253",
            "timeout=30"]
    if stage in ("os", "subprocess"):
        return {"cn": None, "source": "openssl", "call": call}
    if (inp.get("returncode") or 0) != 0:
        return {"cn": None, "source": "openssl", "call": call}
    m = CN_RE.search(inp.get("stdout") or "")
    return {"cn": m.group(1) if m else None, "source": "openssl",
            "call": call}


def domain_from_cert_path(inp):
    path = inp.get("path") or ""
    parts = path.split("/") if isinstance(path, str) else []
    if "live" in parts:
        idx = parts.index("live")
        if idx + 1 < len(parts) and parts[idx + 1]:
            return {"domain": parts[idx + 1], "source": "live", "call": []}
    base = posixpath.basename(path) if isinstance(path, str) else ""
    if base.endswith(".crt"):
        return {"domain": base[:-4], "source": "basename", "call": []}
    return {"domain": inp.get("cn"), "source": "cn",
            "call": ["common_name"]}


def find_nginx_cert(inp):
    domain = inp.get("domain")
    paths = inp.get("paths") if isinstance(inp.get("paths"), list) else []
    found = inp.get("found_domains")
    for i, path in enumerate(paths):
        if isinstance(found, dict):
            name = found.get(path)
        elif isinstance(found, list) and i < len(found):
            name = found[i]
        else:
            name = None
        if domain and name != domain:
            continue
        return {"domain": name, "path": path}
    return {"domain": None, "path": None}


def find_any_cert(inp):
    results = inp.get("results") if isinstance(inp.get("results"), dict) else {}
    for key, source in (("acme", "acme.sh"), ("certbot", "certbot"),
                        ("lego", "lego"), ("nginx", "nginx")):
        r = results.get(key, inp.get(key))
        if isinstance(r, dict):
            name, path = r.get("domain"), r.get("path")
        elif isinstance(r, list) and len(r) >= 2:
            name, path = r[0], r[1]
        else:
            name, path = None, None
        if path is not None:
            return {"domain": name, "path": path, "source": source}
    return {"domain": None, "path": None, "source": None}


def parse_crypto_cert(inp):
    return {"issuer": inp.get("issuer"),
            "not_before": inp.get("not_before", inp.get("before")),
            "not_after": inp.get("not_after", inp.get("after")),
            "call": ["load_pem_x509_certificate"]}


def _days_from_civil(y, m, d):
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z):
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    return y + (1 if m <= 2 else 0), m, d


def _epoch(y, mo, d, h, mi, s):
    return _days_from_civil(y, mo, d) * 86400 + h * 3600 + mi * 60 + s


def _iso_from_epoch(epoch):
    epoch = int(epoch)
    days, rem = divmod(epoch, 86400)
    y, mo, d = _civil_from_days(days)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (
        y, mo, d, rem // 3600, (rem % 3600) // 60, rem % 60)


def _parse_openssl_date(text):
    if not isinstance(text, str):
        return None
    parts = text.split()
    if len(parts) != 5 or parts[0] not in MONTHS:
        return None
    try:
        day = int(parts[1])
        h, mi, s = (int(x) for x in parts[2].split(":"))
        year = int(parts[3])
    except ValueError:
        return None
    if not (1 <= day <= 31 and 0 <= h <= 23 and 0 <= mi <= 59
            and 0 <= s <= 60):
        return None
    return _iso_from_epoch(_epoch(year, MONTHS[parts[0]], day, h, mi, s))


def parse_openssl_cert(inp):
    if (inp.get("returncode") or 0) != 0:
        return {"parsed": None, "call": ["openssl", "x509", "-noout"]}
    fields = {}
    for line in (inp.get("stdout") or "").splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            fields[k.strip()] = v.strip()
    supplied = inp.get("parsed_dates") if isinstance(
        inp.get("parsed_dates"), dict) else {}
    before = supplied.get("not_before", supplied.get("notBefore")) or \
        _parse_openssl_date(fields.get("notBefore"))
    after = supplied.get("not_after", supplied.get("notAfter")) or \
        _parse_openssl_date(fields.get("notAfter"))
    if before is None or after is None:
        return {"parsed": None, "call": ["openssl", "x509", "-noout"]}
    return {"parsed": {"issuer": fields.get("issuer") or "",
                       "not_before": before, "not_after": after},
            "call": ["openssl", "x509", "-noout"]}


def parse_cert(inp):
    stage = inp.get("error_stage")
    if (inp.get("crypto_available") and stage != "crypto"
            and inp.get("crypto_result") is not None):
        return {"parsed": inp.get("crypto_result"), "source": "crypto",
                "call": ["load_pem_x509_certificate"]}
    if stage in ("os", "subprocess"):
        return {"parsed": None, "source": "openssl",
                "call": ["openssl", "x509", "-noout"]}
    return {"parsed": inp.get("openssl_result"), "source": "openssl",
            "call": ["openssl", "x509", "-noout"]}


def cert_iso(inp):
    dt = inp.get("dt", inp.get("epoch", inp.get("value")))
    if isinstance(dt, bool):
        iso = None
    elif isinstance(dt, (int, float)):
        iso = _iso_from_epoch(dt)
    elif isinstance(dt, dict):
        iso = _iso_from_epoch(_epoch(
            int(dt.get("year") or 1970), int(dt.get("month") or 1),
            int(dt.get("day") or 1), int(dt.get("hour") or 0),
            int(dt.get("minute") or 0), int(dt.get("second") or 0)))
    elif isinstance(dt, str) and len(dt) >= 19 and dt[4] == "-" \
            and dt[7] == "-" and dt[10] in "T ":
        iso = dt[:10] + "T" + dt[11:19] + "Z"
    else:
        iso = None
    return {"iso": iso, "call": ["iso"]}


def _iso_epoch(text):
    if not isinstance(text, str) or len(text) < 19:
        return None
    try:
        return _epoch(int(text[0:4]), int(text[5:7]), int(text[8:10]),
                      int(text[11:13]), int(text[14:16]), int(text[17:19]))
    except ValueError:
        return None


def cert_status(inp):
    resolved = inp.get("domain") or inp.get("default_domain") or None
    found = inp.get("found") if isinstance(inp.get("found"), dict) else {}
    path = found.get("path")
    domain = resolved or found.get("domain") or None
    base = {"domain": domain, "path": path,
            "acme_enabled": bool(inp.get("acme_enabled")),
            "issuer": None, "not_before": None, "not_after": None,
            "hours_remaining": None, "status": "none", "source": None}
    if path is None:
        return base
    parsed = inp.get("parsed") if isinstance(inp.get("parsed"), dict) else None
    if parsed is None:
        base["source"] = found.get("source")
        return base
    before = inp.get("before_iso") or parsed.get(
        "not_before", parsed.get("before"))
    after = inp.get("after_iso") or parsed.get(
        "not_after", parsed.get("after"))
    after_epoch = inp.get("after_epoch")
    if after_epoch is None:
        after_epoch = parsed.get("after_epoch")
    if after_epoch is None:
        after_epoch = _iso_epoch(after)
    now = inp.get("now_epoch") or 0
    hours = None
    if isinstance(after_epoch, (int, float)) and not isinstance(
            after_epoch, bool):
        hours = math.floor((after_epoch - now) / 3600)
    if hours is None:
        status = "none"
    elif hours < 0:
        status = "expired"
    elif hours < 168:
        status = "expiring"
    else:
        status = "valid"
    return {"domain": domain, "path": path,
            "acme_enabled": bool(inp.get("acme_enabled")),
            "issuer": parsed.get("issuer"), "not_before": before,
            "not_after": after, "hours_remaining": hours,
            "status": status, "source": found.get("source")}


def renew_registry_create(inp):
    tasks = [dict(t) for t in (inp.get("tasks") or []) if isinstance(t, dict)]
    task_id = inp.get("task_id") or "task-%d" % (len(tasks) + 1)
    task = {"id": task_id, "domain": inp.get("domain"), "status": "running",
            "output": "", "error": None, "started_at": inp.get("now"),
            "finished_at": None}
    tasks = [t for t in tasks if t.get("id") != task_id] + [task]
    return {"task": task, "tasks": tasks, "call": ["token_urlsafe"]}


def renew_registry_get(inp):
    task = None
    for t in (inp.get("tasks") or []):
        if isinstance(t, dict) and t.get("id") == inp.get("id"):
            task = t
    return {"task": task}


def renew_registry_reset(inp):
    tasks = inp.get("tasks") or []
    return {"tasks": [], "cleared": len(tasks) if isinstance(tasks, list)
            else 0, "call": ["clear"]}


def run_renew(inp):
    task = dict(inp.get("task")) if isinstance(inp.get("task"), dict) else {}
    task.setdefault("output", "")
    task.setdefault("error", None)
    cmd = [inp.get("acme_sh") or "acme.sh", "--renew", "-d",
           task.get("domain")]
    stage = inp.get("error_stage")
    if stage == "timeout":
        task.update(status="failed", error="续期超时（超过 300 秒）",
                    finished_at=inp.get("now"))
    elif stage == "os":
        task.update(status="failed",
                    error="无法执行 acme.sh：%s" % (inp.get("error_text")
                                                    or ""),
                    finished_at=inp.get("now"))
    else:
        task["output"] = ((inp.get("stdout") or "")
                          + (inp.get("stderr") or ""))[:10000]
        task["finished_at"] = inp.get("now")
        code = inp.get("returncode") or 0
        if code == 0:
            task.update(status="done", error=None)
        else:
            task.update(status="failed",
                        error="acme.sh 续期失败（退出码 %s）" % code)
    return {"task": task, "call": ["run"] + cmd, "timeout": 300}


def cert_status_route(inp):
    domain = inp.get("domain")
    if domain and not (isinstance(domain, str)
                       and DOMAIN_RE.match(domain)):
        return _err(400, "域名格式非法：%s" % domain)
    payload = inp.get("payload") if isinstance(inp.get("payload"), dict) else {}
    return _ok(payload)


def cert_renew_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    if not body.get("confirm"):
        return _err(400, "续期证书需要确认：请求体须含 confirm=true")
    domain = body.get("domain") or inp.get("default_domain") or None
    if domain is not None and not _valid(domain):
        return _err(400, "域名格式非法：%s" % domain)
    found = inp.get("found_domain")
    if found is None:
        return _err(404, "没有可续期的证书（请先确认域名与证书路径）")
    if not (isinstance(found, str) and DOMAIN_RE.match(found)):
        return _err(400, "域名格式非法：%s" % found)
    if not inp.get("acme_enabled"):
        return _err(503, "acme.sh 不可用（未找到可执行文件）")
    task = dict(inp.get("task")) if isinstance(inp.get("task"), dict) else {}
    task.setdefault("id", "task-1")
    task["domain"] = found
    task["status"] = "running"
    out = _ok({"taskId": task["id"], "domain": found, "status": "running"},
              status=202)
    out["task"] = task
    out["call"] = ["registry_create", "thread_daemon"]
    return out


def cert_renew_status_route(inp):
    task = inp.get("task")
    if task is None:
        return _err(404, "续期任务不存在：%s" % inp.get("id"))
    return _ok({"task": task})


def cert_body_defaults(inp):
    return {"domain": None, "confirm": False, "required": []}


def cert_constants(inp):
    return {"version": VERSION, "renew_timeout": 300, "expiring_hours": 168,
            "output_limit": 10000, "domain_max_length": 253,
            "nginx_globs": NGINX_GLOBS, "lego_dirs": LEGO_DIRS,
            "routes": [
                {"method": "GET", "path": "/api/cert/status"},
                {"method": "POST", "path": "/api/cert/renew"},
                {"method": "GET", "path": "/api/cert/renew/{task_id}"}]}


OPS = {
    "valid_domain": valid_domain,
    "within_dir": within_dir,
    "acme_enabled": acme_enabled,
    "find_acme_cert": find_acme_cert,
    "find_certbot_cert": find_certbot_cert,
    "find_lego_cert": find_lego_cert,
    "nginx_cert_paths": nginx_cert_paths,
    "cert_common_name": cert_common_name,
    "domain_from_cert_path": domain_from_cert_path,
    "find_nginx_cert": find_nginx_cert,
    "find_any_cert": find_any_cert,
    "parse_crypto_cert": parse_crypto_cert,
    "parse_openssl_cert": parse_openssl_cert,
    "parse_cert": parse_cert,
    "cert_iso": cert_iso,
    "cert_status": cert_status,
    "renew_registry_create": renew_registry_create,
    "renew_registry_get": renew_registry_get,
    "renew_registry_reset": renew_registry_reset,
    "run_renew": run_renew,
    "cert_status_route": cert_status_route,
    "cert_renew_route": cert_renew_route,
    "cert_renew_status_route": cert_renew_status_route,
    "cert_body_defaults": cert_body_defaults,
    "cert_constants": cert_constants,
}
