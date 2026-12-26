#!/usr/bin/env python3
"""Batch116 pure spec: clouds/cloudflare (VERSION 3.56, zh).

Synthetic zones/records only; credentials are presence flags only.
Side effects are represented as calls markers; time is an input.
"""
import copy

VERSION = "3.56"
API_BASE = "https://api.cloudflare.com/client/v4"
TIMEOUT = 30
PER_PAGE = 50
SSL_TIMEOUT = 10
ENV_NAMES = {"token": "CF_API_TOKEN", "key": "CF_API_KEY", "email": "CF_EMAIL"}
RECORD_TYPES = ["A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA"]
NOT_FOUND_CODES = [7000, 7003, 7007, 7008]
PATH_WHITELIST = ["zones", "zones/{zone_id}", "zones/{zone_id}/dns_records",
                  "zones/{zone_id}/dns_records/{record_id}"]
ID_PATTERN = "^[0-9a-f]{32}$"
ZONE_FIELDS = ["id", "name", "status", "paused", "name_servers"]
RECORD_FIELDS = ["id", "type", "name", "content", "proxied", "ttl", "zone_id", "created_on"]
METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


def truthy(v):
    return v not in (None, False, 0, 0.0, "", [], {})


def s(v):
    return v if isinstance(v, str) else ""


def strip(v):
    return s(v).strip()


def num(v):
    """Normalized number or None (bool excluded, numeric strings accepted)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        t = v.strip()
        try:
            f = float(t)
        except ValueError:
            return None
        if t == "" or "_" in t:
            return None
    else:
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(f) if f == int(f) else f


def integer(v):
    n = num(v)
    return n if isinstance(n, int) else None


def err(message, kind="api", retry_after=None):
    return {"message": message, "kind": kind or "api", "retry_after": retry_after}


def cf_fail(message, kind="api", retry_after=None, calls=None):
    return {"ok": False, "error": err(message, kind, retry_after), "calls": calls or []}


def value_fail(message, calls=None):
    return {"ok": False, "error_type": "ValueError", "message": message, "calls": calls or []}


def valid_id(v):
    return isinstance(v, str) and len(v) == 32 and all(c in "0123456789abcdef" for c in v)


def check_path(path):
    """Return normalized path or None. Whitelist shapes only."""
    if not isinstance(path, str):
        return None
    p = path.strip()
    if p.startswith("/"):
        p = p[1:]
    if not p or any(c in p for c in "?#\\ \t\r\n"):
        return None
    parts = p.split("/")
    if any(part == "" for part in parts):
        return None
    if parts[0] != "zones":
        return None
    if len(parts) == 1:
        return p
    if not valid_id(parts[1]):
        return None
    if len(parts) == 2:
        return p
    if parts[2] != "dns_records":
        return None
    if len(parts) == 3:
        return p
    if len(parts) == 4 and valid_id(parts[3]):
        return p
    return None


def zone_map(z):
    z = z if isinstance(z, dict) else {}
    ns = z.get("name_servers")
    return {"id": s(z.get("id")), "name": s(z.get("name")), "status": s(z.get("status")),
            "paused": truthy(z.get("paused")),
            "name_servers": copy.deepcopy(ns) if isinstance(ns, list) else []}


def record_map(r):
    r = r if isinstance(r, dict) else {}
    ttl = integer(r.get("ttl"))
    return {"id": s(r.get("id")), "type": s(r.get("type")), "name": s(r.get("name")),
            "content": s(r.get("content")), "proxied": truthy(r.get("proxied")),
            "ttl": ttl if ttl is not None else 1, "zone_id": s(r.get("zone_id")),
            "created_on": s(r.get("created_on"))}


def unwrap_result(result):
    if isinstance(result, dict) and "result" in result:
        return result["result"]
    return result


def error_from_input(inp, calls=None):
    """Explicit simulated error (error string / error_stage) or None."""
    stage = s(inp.get("error_stage"))
    message = strip(inp.get("error")) if isinstance(inp.get("error"), str) else ""
    if stage == "http" or stage == "network":
        return cf_fail(message or "network error", "network", calls=calls)
    if stage == "ssl":
        return cf_fail(message or "SSL error", "network", calls=calls)
    if message:
        kind = s(inp.get("error_kind")) or "api"
        return cf_fail(message, kind, calls=calls)
    return None


def fields_check(rtype, name, content):
    t = strip(rtype).upper()
    if t not in RECORD_TYPES:
        return None, "unsupported record type; allowed: " + ", ".join(sorted(RECORD_TYPES))
    n = strip(name)
    if not n:
        return None, "name is required"
    c = strip(content)
    if not c:
        return None, "content is required"
    return {"type": t, "name": n, "content": c}, None


def ttl_check(v):
    if v is None:
        return 1
    t = integer(v)
    if t is None or t <= 0:
        return None
    return t


# --- ops -------------------------------------------------------------------

def cloudflare_constants(inp):
    return {"ok": True, "version": VERSION, "api_base": API_BASE, "timeout": TIMEOUT,
            "per_page": PER_PAGE, "ssl_timeout": SSL_TIMEOUT, "env_names": dict(ENV_NAMES),
            "id_pattern": ID_PATTERN, "path_whitelist": list(PATH_WHITELIST),
            "record_types": list(RECORD_TYPES), "not_found_codes": list(NOT_FOUND_CODES),
            "zone_fields": list(ZONE_FIELDS), "record_fields": list(RECORD_FIELDS)}


def validate_cf_id(inp):
    v = inp.get("value", inp.get("id"))
    if valid_id(v):
        return {"ok": True, "value": v}
    return value_fail("invalid Cloudflare id")


def safe_cf_path(inp):
    p = check_path(inp.get("path"))
    if p is None:
        return value_fail("invalid Cloudflare API path")
    return {"ok": True, "path": p}


def cf_api_path(inp):
    template = strip(inp.get("template"))
    ids = inp.get("ids") if isinstance(inp.get("ids"), dict) else {}
    if template not in PATH_WHITELIST:
        return value_fail("invalid Cloudflare API path template")
    for key, val in ids.items():
        if not valid_id(val):
            return value_fail("invalid Cloudflare id")
    out = template
    for name in ("zone_id", "record_id"):
        token = "{" + name + "}"
        if token in out:
            if name not in ids:
                return value_fail("invalid Cloudflare id")
            out = out.replace(token, ids[name])
    if check_path(out) is None:
        return value_fail("invalid Cloudflare API path")
    return {"ok": True, "path": out}


def cloudflare_error(inp):
    message = s(inp.get("message"))
    kind = strip(inp.get("kind")) or "api"
    retry = num(inp.get("retry_after"))
    return {"ok": True, "error": err(message, kind, retry), "text": message}


def _presence(inp, name):
    if truthy(inp.get(name + "_present")):
        return True
    env = inp.get("env") if isinstance(inp.get("env"), dict) else {}
    return truthy(env.get(name + "_present")) or truthy(env.get(name))


def _timeout(v):
    n = num(v)
    return n if n is not None and n > 0 else TIMEOUT


def cloudflare_client_init(inp):
    token = _presence(inp, "token")
    key = _presence(inp, "key")
    email = _presence(inp, "email")
    timeout = _timeout(inp.get("timeout"))
    if token:
        mode, headers = "bearer", ["Authorization"]
    elif key and email:
        mode, headers = "x-auth", ["X-Auth-Key", "X-Auth-Email"]
    else:
        return {"ok": False, "error": err("Cloudflare credentials not configured", "config"),
                "auth_mode": None, "headers": [], "timeout": timeout,
                "http_client": None, "lazy": True, "calls": []}
    return {"ok": True, "auth_mode": mode, "headers": headers, "timeout": timeout,
            "http_client": None, "lazy": True, "calls": []}


def cf_http_client(inp):
    timeout = _timeout(inp.get("timeout"))
    if truthy(inp.get("existing")):
        return {"ok": True, "created": False, "client": "existing", "timeout": timeout,
                "header_names": [], "calls": []}
    if inp.get("httpx_present") is False:
        return cf_fail("httpx is not installed", "config")
    headers = inp.get("headers")
    names = list(headers.keys()) if isinstance(headers, dict) else []
    return {"ok": True, "created": True, "client": "httpx", "timeout": timeout,
            "header_names": names, "calls": [{"call": "httpx.Client", "timeout": timeout}]}


def parse_cf_response(inp):
    status = integer(inp.get("status"))
    if status is None:
        status = 0
    headers = inp.get("headers") if isinstance(inp.get("headers"), dict) else {}
    payload = inp.get("payload")
    if s(inp.get("error_stage")) == "json" or not isinstance(payload, dict):
        payload = {}
    text = s(inp.get("text"))
    errors = payload.get("errors") if isinstance(payload.get("errors"), list) else []
    codes, messages = [], []
    for e in errors:
        if isinstance(e, dict):
            c = integer(e.get("code"))
            if c is not None:
                codes.append(c)
            if isinstance(e.get("message"), str) and e["message"]:
                messages.append(e["message"])
    if payload.get("success") is True and 200 <= status < 300:
        info = payload.get("result_info")
        return {"ok": True, "status": status, "result": copy.deepcopy(payload.get("result")),
                "result_info": copy.deepcopy(info) if isinstance(info, dict) else None,
                "payload": copy.deepcopy(payload), "calls": []}
    retry = None
    if status == 429:
        kind = "rate_limit"
        raw = headers.get("Retry-After", headers.get("retry-after"))
        retry = num(raw)
    elif status in (401, 403):
        kind = "auth"
    elif status == 404 or any(c in NOT_FOUND_CODES for c in codes):
        kind = "not_found"
    else:
        kind = "api"
    message = messages[0] if messages else (text[:500] if text else
                                           "Cloudflare API error (%d)" % status)
    return {"ok": False, "status": status, "error": err(message, kind, retry),
            "codes": codes, "calls": []}


def cf_request(inp):
    method = strip(inp.get("method")).upper() or "GET"
    if method not in METHODS:
        return value_fail("invalid HTTP method")
    path = check_path(inp.get("path"))
    if path is None:
        return value_fail("invalid Cloudflare API path")
    kwargs = inp.get("kwargs") if isinstance(inp.get("kwargs"), dict) else {}
    call = {"call": "request", "method": method, "url": API_BASE + "/" + path,
            "params": copy.deepcopy(kwargs.get("params")) if isinstance(kwargs.get("params"), dict) else None,
            "json": copy.deepcopy(kwargs.get("json")) if isinstance(kwargs.get("json"), dict) else None}
    fail = error_from_input(inp, calls=[call])
    if fail:
        return fail
    result = inp.get("result")
    if isinstance(result, dict) and "status" in result:
        parsed = parse_cf_response({"status": result.get("status"),
                                    "headers": result.get("headers"),
                                    "payload": result.get("payload"),
                                    "text": result.get("text"),
                                    "error_stage": inp.get("error_stage")})
        parsed["calls"] = [call]
        return parsed
    return {"ok": True, "result": copy.deepcopy(result), "calls": [call]}


def list_cf_paged(inp):
    path = check_path(inp.get("path"))
    if path is None:
        return value_fail("invalid Cloudflare API path")
    params = inp.get("params") if isinstance(inp.get("params"), dict) else {}
    pages = inp.get("pages") if isinstance(inp.get("pages"), list) else []
    items, calls = [], []
    fail = error_from_input(inp)
    if fail and s(inp.get("error_stage")) in ("http", "network", "ssl"):
        fail["calls"] = [{"call": "request", "method": "GET", "path": path,
                          "params": dict(params, page=1, per_page=PER_PAGE)}]
        fail["items"] = []
        return fail
    fetched = 0
    for idx, page in enumerate(pages, start=1):
        call_params = dict(params)
        call_params["page"] = idx
        call_params["per_page"] = PER_PAGE
        calls.append({"call": "request", "method": "GET", "path": path, "params": call_params})
        fetched = idx
        if isinstance(page, dict) and isinstance(page.get("error"), str) and page["error"]:
            kind = s(page.get("error_kind")) or "api"
            return {"ok": False, "error": err(page["error"], kind), "items": items,
                    "pages_fetched": fetched, "calls": calls}
        if isinstance(page, list):
            result, total = page, None
        elif isinstance(page, dict):
            result = page.get("result")
            info = page.get("result_info") if isinstance(page.get("result_info"), dict) else {}
            total = integer(info.get("total_pages"))
        else:
            result, total = None, None
        if not isinstance(result, list) or not result:
            break
        items.extend(copy.deepcopy(result))
        if total is not None and idx >= total:
            break
    return {"ok": True, "items": items, "pages_fetched": fetched, "calls": calls}


def list_cf_zones(inp):
    params = {}
    for key in ("name", "status"):
        if inp.get(key) is not None:
            params[key] = copy.deepcopy(inp[key])
    calls = [{"call": "list_paged", "path": "zones", "params": params}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        fail["zones"] = []
        return fail
    items = inp.get("items") if isinstance(inp.get("items"), list) else []
    return {"ok": True, "params": params, "zones": [zone_map(z) for z in items], "calls": calls}


def get_cf_zone(inp):
    zid = inp.get("zone_id", inp.get("id"))
    if not valid_id(zid):
        return value_fail("invalid Cloudflare id")
    calls = [{"call": "request", "method": "GET", "path": "zones/" + zid}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        return fail
    return {"ok": True, "zone": zone_map(unwrap_result(inp.get("result"))), "calls": calls}


def list_cf_records(inp):
    zid = inp.get("zone_id", inp.get("id"))
    if not valid_id(zid):
        return value_fail("invalid Cloudflare id")
    params = {}
    for key in ("type", "name"):
        if inp.get(key) is not None:
            params[key] = copy.deepcopy(inp[key])
    path = "zones/%s/dns_records" % zid
    calls = [{"call": "list_paged", "path": path, "params": params}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        fail["records"] = []
        return fail
    items = inp.get("items") if isinstance(inp.get("items"), list) else []
    return {"ok": True, "params": params, "records": [record_map(r) for r in items], "calls": calls}


def _record_write(inp, method, path):
    fields, problem = fields_check(inp.get("type"), inp.get("name"), inp.get("content"))
    if problem:
        return value_fail(problem)
    ttl = ttl_check(inp.get("ttl"))
    if ttl is None:
        return value_fail("invalid ttl")
    body = dict(fields)
    body["proxied"] = truthy(inp.get("proxied"))
    body["ttl"] = ttl
    calls = [{"call": "request", "method": method, "path": path, "json": body}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        return fail
    return {"ok": True, "record": record_map(unwrap_result(inp.get("result"))), "calls": calls}


def create_cf_record(inp):
    zid = inp.get("zone_id")
    if not valid_id(zid):
        return value_fail("invalid Cloudflare id")
    return _record_write(inp, "POST", "zones/%s/dns_records" % zid)


def update_cf_record(inp):
    zid, rid = inp.get("zone_id"), inp.get("record_id")
    if not valid_id(zid) or not valid_id(rid):
        return value_fail("invalid Cloudflare id")
    return _record_write(inp, "PUT", "zones/%s/dns_records/%s" % (zid, rid))


def delete_cf_record(inp):
    zid, rid = inp.get("zone_id"), inp.get("record_id")
    if not valid_id(zid) or not valid_id(rid):
        return value_fail("invalid Cloudflare id")
    path = "zones/%s/dns_records/%s" % (zid, rid)
    calls = [{"call": "request", "method": "DELETE", "path": path}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        return fail
    return {"ok": True, "result": True, "calls": calls}


def set_cf_proxied(inp):
    zid, rid = inp.get("zone_id"), inp.get("record_id")
    if not valid_id(zid) or not valid_id(rid):
        return value_fail("invalid Cloudflare id")
    path = "zones/%s/dns_records/%s" % (zid, rid)
    existing = inp.get("existing")
    calls = [{"call": "request", "method": "GET", "path": path}]
    fail = error_from_input(inp, calls=calls)
    if fail:
        return fail
    if not isinstance(existing, dict):
        return cf_fail("record not found", "not_found", calls=calls)
    fields, problem = fields_check(existing.get("type"), existing.get("name"),
                                   existing.get("content"))
    if problem:
        return value_fail(problem, calls=calls)
    ttl = ttl_check(existing.get("ttl"))
    if ttl is None:
        ttl = 1
    body = dict(fields)
    body["proxied"] = truthy(inp.get("proxied"))
    body["ttl"] = ttl
    calls.append({"call": "request", "method": "PUT", "path": path, "json": body})
    return {"ok": True, "record": record_map(unwrap_result(inp.get("result"))), "calls": calls}


def validate_cf_fields(inp):
    fields, problem = fields_check(inp.get("type"), inp.get("name"), inp.get("content"))
    if problem:
        return value_fail(problem)
    return {"ok": True, "fields": fields}


def close_cf_client(inp):
    client = inp.get("client")
    has_close = truthy(inp.get("has_close"))
    present = truthy(inp.get("client_present"))
    if isinstance(client, dict):
        present = present or truthy(client.get("present")) or truthy(client.get("has_close"))
        has_close = has_close or truthy(client.get("has_close"))
    elif truthy(client):
        present = True
    calls = [{"call": "close"}] if present and has_close else []
    return {"ok": True, "closed": bool(calls), "client": None, "calls": calls}


def get_cf_client(inp):
    result = cloudflare_client_init(inp)
    result["source"] = "env"
    return result


# --- addresses / ssl --------------------------------------------------------

def parse_ipv4(text):
    parts = text.split(".")
    if len(parts) != 4:
        return None
    out = []
    for part in parts:
        if not part or len(part) > 3 or not part.isdigit():
            return None
        if len(part) > 1 and part[0] == "0":
            return None
        v = int(part)
        if v > 255:
            return None
        out.append(v)
    return out


def parse_ipv6(text):
    t = text.lower()
    if "%" in t:
        return None
    if t.count("::") > 1:
        return None
    if "." in t:  # embedded ipv4 tail
        head, _, tail = t.rpartition(":")
        v4 = parse_ipv4(tail)
        if v4 is None or not head:
            return None
        t = head + ":%x:%x" % ((v4[0] << 8) | v4[1], (v4[2] << 8) | v4[3])
    if "::" in t:
        left, right = t.split("::")
        lg = left.split(":") if left else []
        rg = right.split(":") if right else []
        if len(lg) + len(rg) > 7:
            return None
        groups = lg + ["0"] * (8 - len(lg) - len(rg)) + rg
    else:
        groups = t.split(":")
        if len(groups) != 8:
            return None
    out = []
    for g in groups:
        if not g or len(g) > 4 or any(c not in "0123456789abcdef" for c in g):
            return None
        out.append(int(g, 16))
    return out


def ipv4_non_public(o):
    a, b = o[0], o[1]
    if o == [0, 0, 0, 0] or a == 127 or a == 10 or a == 0:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    if a == 169 and b == 254:
        return True
    if 224 <= a <= 239 or a >= 240:
        return True
    if a == 192 and b == 0 and o[2] in (0, 2):
        return not (o[2] == 0 and o[3] in (9, 10))
    if a == 198 and b == 51 and o[2] == 100:
        return True
    if a == 203 and b == 0 and o[2] == 113:
        return True
    if a == 198 and b in (18, 19):
        return True
    return False


def ipv6_non_public(g):
    if all(x == 0 for x in g):
        return True
    if g[:7] == [0] * 7 and g[7] == 1:
        return True
    if g[0] & 0xFFC0 == 0xFE80:  # fe80::/10
        return True
    if g[0] & 0xFE00 == 0xFC00:  # fc00::/7
        return True
    if g[0] & 0xFF00 == 0xFF00:  # multicast
        return True
    if g[0] == 0x2001 and g[1] == 0x0DB8:  # documentation
        return True
    if g[:4] == [0x0100, 0, 0, 0]:  # 100::/64 discard
        return True
    if g[:5] == [0] * 5 and g[5] == 0xFFFF:  # ::ffff:0:0/96 reserved per ipaddress
        return True
    if g[0] == 0x2001 and g[1] < 0x0200 and not (g[1] in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31)):
        return True
    return False


def address_non_public(text):
    v4 = parse_ipv4(text)
    if v4 is not None:
        return ipv4_non_public(v4)
    v6 = parse_ipv6(text)
    if v6 is not None:
        return ipv6_non_public(v6)
    return None  # unparseable


def valid_domain(domain):
    d = strip(domain).lower()
    if d.endswith("."):
        d = d[:-1]
    if not d or "/" in d or "@" in d or d.startswith("-") or " " in d or ".." in d:
        return None
    for label in d.split("."):
        if not label or label.startswith("-") or label.endswith("-"):
            return None
        if any(not (c.isascii() and (c.isalnum() or c == "-")) for c in label):
            return None
    return d


def extract_addresses(infos):
    out = []
    if not isinstance(infos, list):
        return out
    for item in infos:
        addr = None
        if isinstance(item, str):
            addr = item
        elif isinstance(item, dict):
            addr = item.get("address", item.get("ip"))
        elif isinstance(item, list) and len(item) >= 5 and isinstance(item[4], list) and item[4]:
            addr = item[4][0]
        if isinstance(addr, str) and addr.strip():
            a = addr.strip()
            if a not in out:
                out.append(a)
    return out


def public_addresses(inp):
    domain = valid_domain(inp.get("domain"))
    if domain is None:
        return cf_fail("invalid domain", "api")
    infos = inp.get("infos", inp.get("addresses"))
    if s(inp.get("error_stage")) in ("network", "gaierror") or strip(inp.get("error")):
        return cf_fail(strip(inp.get("error")) or "DNS resolution failed", "network")
    addresses = extract_addresses(infos)
    if not addresses:
        return cf_fail("DNS resolution failed", "network")
    for addr in addresses:
        bad = address_non_public(addr)
        if bad is None or bad:
            return cf_fail("domain resolves to a non-public address", "network")
    return {"ok": True, "domain": domain, "addresses": addresses, "calls": []}


MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def days_from_civil(y, m, d):
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def civil_from_days(z):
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


def valid_date(y, m, d):
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return False
    return civil_from_days(days_from_civil(y, m, d)) == (y, m, d)


def parse_time_value(v):
    """Epoch seconds or None. Accepts number, ISO, cert notAfter format."""
    n = num(v)
    if n is not None and not isinstance(v, str):
        return int(n)
    if not isinstance(v, str):
        return None
    t = " ".join(v.strip().split())
    if not t:
        return None
    parts = t.split(" ")
    if len(parts) == 5 and parts[0] in MONTHS:  # Jan 15 12:00:00 2027 GMT
        mon = MONTHS[parts[0]]
        if not parts[1].isdigit() or not parts[3].isdigit():
            return None
        day, year = int(parts[1]), int(parts[3])
        hms = parts[2].split(":")
        if len(hms) != 3 or not all(x.isdigit() for x in hms):
            return None
        hh, mm, ss = (int(x) for x in hms)
        if not valid_date(year, mon, day) or hh > 23 or mm > 59 or ss > 60:
            return None
        return days_from_civil(year, mon, day) * 86400 + hh * 3600 + mm * 60 + ss
    iso = t.replace("T", " ")
    offset = 0
    if iso.endswith("Z"):
        iso = iso[:-1]
    elif len(iso) > 6 and iso[-3] == ":" and iso[-6] in "+-":
        sign = 1 if iso[-6] == "+" else -1
        oh, om = iso[-5:-3], iso[-2:]
        if not (oh.isdigit() and om.isdigit()):
            return None
        offset = sign * (int(oh) * 3600 + int(om) * 60)
        iso = iso[:-6]
    seg = iso.split(" ")
    date = seg[0].split("-")
    if len(date) != 3 or not all(x.isdigit() for x in date):
        return None
    year, mon, day = (int(x) for x in date)
    hh = mm = ss = 0
    if len(seg) == 2:
        hms = seg[1].split(":")
        if len(hms) not in (2, 3) or not all(x.isdigit() for x in hms):
            return None
        hh, mm = int(hms[0]), int(hms[1])
        ss = int(hms[2]) if len(hms) == 3 else 0
    elif len(seg) != 1:
        return None
    if not valid_date(year, mon, day) or hh > 23 or mm > 59 or ss > 60:
        return None
    return days_from_civil(year, mon, day) * 86400 + hh * 3600 + mm * 60 + ss - offset


def iso_utc(ts):
    days, rem = divmod(ts, 86400)
    y, m, d = civil_from_days(days)
    hh, rem = divmod(rem, 3600)
    mm, ss = divmod(rem, 60)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (y, m, d, hh, mm, ss)


def ssl_expiry(inp):
    port_raw = inp.get("port", 443)
    if isinstance(port_raw, bool) or not isinstance(port_raw, int):
        if isinstance(port_raw, float) and port_raw == int(port_raw):
            port_raw = int(port_raw)
        else:
            return cf_fail("invalid port", "api")
    port = port_raw
    if not 1 <= port <= 65535:
        return cf_fail("invalid port", "api")
    pub = public_addresses(inp)
    if not pub["ok"]:
        return pub
    domain, addresses = pub["domain"], pub["addresses"]
    calls = [{"call": "create_connection", "address": addresses[0], "port": port,
              "timeout": SSL_TIMEOUT},
             {"call": "wrap_socket", "server_hostname": domain}]
    if s(inp.get("error_stage")) in ("ssl", "network", "os") or strip(inp.get("error")):
        return cf_fail(strip(inp.get("error")) or "SSL connection failed", "network", calls=calls)
    cert = inp.get("cert") if isinstance(inp.get("cert"), dict) else {}
    not_after = cert.get("notAfter", cert.get("not_after"))
    expiry = parse_time_value(not_after) if isinstance(not_after, str) else None
    if expiry is None:
        return cf_fail("invalid certificate expiry", "api", calls=calls)
    now = parse_time_value(inp.get("now")) if inp.get("now") is not None else None
    days_left = None
    if now is not None:
        diff = expiry - now
        days_left = diff // 86400 if diff >= 0 else -((-diff + 86399) // 86400)
    return {"ok": True, "domain": domain, "port": port, "addresses": addresses,
            "expires_at": iso_utc(expiry), "days_left": days_left, "calls": calls}


OPS = {
    "cloudflare_constants": cloudflare_constants,
    "validate_cf_id": validate_cf_id,
    "safe_cf_path": safe_cf_path,
    "cf_api_path": cf_api_path,
    "cloudflare_error": cloudflare_error,
    "cloudflare_client_init": cloudflare_client_init,
    "cf_http_client": cf_http_client,
    "cf_request": cf_request,
    "parse_cf_response": parse_cf_response,
    "list_cf_paged": list_cf_paged,
    "list_cf_zones": list_cf_zones,
    "get_cf_zone": get_cf_zone,
    "list_cf_records": list_cf_records,
    "create_cf_record": create_cf_record,
    "update_cf_record": update_cf_record,
    "delete_cf_record": delete_cf_record,
    "set_cf_proxied": set_cf_proxied,
    "validate_cf_fields": validate_cf_fields,
    "close_cf_client": close_cf_client,
    "get_cf_client": get_cf_client,
    "public_addresses": public_addresses,
    "ssl_expiry": ssl_expiry,
}
