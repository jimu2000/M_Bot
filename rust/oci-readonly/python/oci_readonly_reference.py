#!/usr/bin/env python3
"""Reference (oracle) for rust/oci-readonly pure logic.

Batch 4 scope: OCI *read-only* external-call preparation/parsing as pure
computation. Rust never sees a private key, never signs, never sends:
Python keeps the key file, performs the RSA signing and the HTTP call,
and falls back to the pure-Python path on any Rust failure.

Ops (bridge envelope: {"schema_version":1,"op":...,"input":{...}}):
  build_request        service/region/method/path/query -> host + target
  signing_material     request line parts -> OCI signing string + keyId
  parse_response       status/headers/body -> category/retry/next-page
  pagination_decision  next-page token state -> continue/stop decision

Every result is a flat dict with ok/op/valid/error plus op fields, so
rust_bridge._RESULT_SPEC can deep-validate it. Invalid input is data,
not an exception: valid=False with a stable machine-readable error code
and empty/neutral fields. Secret material in any string field is
rejected (secret_material_rejected) and never echoed back.
"""
import json
import re

# service -> OCI endpoint host prefix ({prefix}.{region}.oraclecloud.com)
_SERVICES = {
    "compute": "iaas",
    "networking": "iaas",
    "identity": "identity",
    "limits": "limits",
    "objectstorage": "objectstorage",
    "usage": "usageapi",
}

_REGION_RE = re.compile(r"^[a-z]{2,}-[a-z]+(-[a-z]+)?-[0-9]$")
_FINGERPRINT_RE = re.compile(r"^([0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_HOST_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.oraclecloud\.com$")
_DATE_RE = re.compile(
    r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} "
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [0-9]{4} "
    r"[0-9]{2}:[0-9]{2}:[0-9]{2} GMT$")
_ERROR_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

_SECRET_MARKERS = ("PRIVATE KEY", "BEGIN RSA", "BEGIN OPENSSH",
                   "BEGIN EC", "ssh-rsa AAAA", "api_key", "apikey")

# Same order as oci/client.py _ERROR_PATTERNS (first match wins);
# NotAuthorizedOrNotFound must precede NotAuthorized.
_ERROR_PATTERNS = [
    ("Out of host capacity", "capacity"),
    ("OutOfCapacity", "capacity"),
    ("TooManyRequests", "rate_limit"),
    ("LimitExceeded", "quota"),
    ("QuotaExceeded", "quota"),
    ("service limits", "quota"),
    ("NotAuthorizedOrNotFound", "not_found"),
    ("NotAuthenticated", "auth"),
    ("NotAuthorized", "auth"),
    ("NotFound", "not_found"),
    # Bare numerics last: opc-request-id hex can contain "429".
    ("429", "rate_limit"),
    ("404", "not_found"),
]

_UNRESERVED = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PATH_OK = _UNRESERVED | set("/")


def _has_secret(value):
    if isinstance(value, str):
        return any(m in value for m in _SECRET_MARKERS)
    if isinstance(value, dict):
        return any(_has_secret(k) or _has_secret(v)
                   for k, v in value.items())
    if isinstance(value, list):
        return any(_has_secret(v) for v in value)
    return False


def _pct_encode(text, ok_chars):
    out = []
    for byte in text.encode("utf-8"):
        ch = chr(byte)
        if byte < 128 and ch in ok_chars:
            out.append(ch)
        else:
            out.append("%%%02X" % byte)
    return "".join(out)


def _encode_path(path):
    """Percent-encode a path; a valid existing %XX triplet is kept
    (upper-cased), a bare % is encoded to %25."""
    out = []
    i = 0
    while i < len(path):
        ch = path[i]
        if ch == "%" and i + 2 < len(path) + 0 and i + 3 <= len(path) \
                and all(c in "0123456789abcdefABCDEF"
                        for c in path[i + 1:i + 3]):
            out.append("%" + path[i + 1:i + 3].upper())
            i += 3
            continue
        out.append(_pct_encode(ch, _PATH_OK))
        i += 1
    return "".join(out)


def _base(op):
    return {"ok": True, "op": op, "valid": False, "error": ""}


def build_request(inp):
    r = _base("build_request")
    r.update({"host": "", "url_path": "", "canonical_query": "",
              "request_target": ""})
    if _has_secret(inp):
        r["error"] = "secret_material_rejected"
        return r
    service = inp.get("service")
    region = inp.get("region")
    method = inp.get("method")
    path = inp.get("path")
    query = inp.get("query", {})
    if not isinstance(service, str) or service not in _SERVICES:
        r["error"] = "unknown_service"
        return r
    if not isinstance(region, str) or not _REGION_RE.match(region):
        r["error"] = "invalid_region"
        return r
    if method not in ("GET", "HEAD"):
        r["error"] = "method_not_readonly"
        return r
    if not isinstance(path, str) or not path.startswith("/") \
            or "//" in path or ".." in path.split("/") \
            or "\\" in path or any(ord(c) < 0x21 or ord(c) == 0x7F
                                   for c in path) or "?" in path \
            or "#" in path:
        r["error"] = "invalid_path"
        return r
    if not isinstance(query, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in query.items()):
        r["error"] = "invalid_query"
        return r
    host = "%s.%s.oraclecloud.com" % (_SERVICES[service], region)
    url_path = _encode_path(path)
    canonical_query = "&".join(
        "%s=%s" % (_pct_encode(k, _UNRESERVED),
                   _pct_encode(query[k], _UNRESERVED))
        for k in sorted(query))
    r.update({"valid": True, "host": host, "url_path": url_path,
              "canonical_query": canonical_query,
              "request_target": url_path + ("?" + canonical_query
                                             if canonical_query else "")})
    return r


def signing_material(inp):
    r = _base("signing_material")
    r.update({"key_id": "", "headers": "", "signing_string": ""})
    if _has_secret(inp):
        r["error"] = "secret_material_rejected"
        return r
    method = inp.get("method")
    target = inp.get("request_target")
    host = inp.get("host")
    date = inp.get("date")
    tenancy = inp.get("tenancy_id")
    user = inp.get("user_id")
    fingerprint = inp.get("fingerprint")
    opc_id = inp.get("opc_request_id", "")
    if method not in ("GET", "HEAD"):
        r["error"] = "method_not_readonly"
        return r
    if not isinstance(target, str) or not target.startswith("/") \
            or any(ord(c) < 0x21 or ord(c) == 0x7F for c in target):
        r["error"] = "invalid_request_target"
        return r
    if not isinstance(host, str) or not _HOST_RE.match(host):
        r["error"] = "invalid_host"
        return r
    if not isinstance(date, str) or not _DATE_RE.match(date):
        r["error"] = "invalid_date"
        return r
    if not isinstance(tenancy, str) or not _ID_RE.match(tenancy) \
            or not isinstance(user, str) or not _ID_RE.match(user):
        r["error"] = "invalid_key_id_part"
        return r
    if not isinstance(fingerprint, str) \
            or not _FINGERPRINT_RE.match(fingerprint):
        r["error"] = "invalid_fingerprint"
        return r
    if not isinstance(opc_id, str) or any(
            ord(c) < 0x21 or ord(c) == 0x7F for c in opc_id):
        r["error"] = "invalid_opc_request_id"
        return r
    headers = "(request-target) host date"
    lines = ["(request-target): %s %s" % (method.lower(), target),
             "host: " + host,
             "date: " + date]
    if opc_id:
        headers += " opc-request-id"
        lines.append("opc-request-id: " + opc_id)
    r.update({"valid": True,
              "key_id": "%s/%s/%s" % (tenancy, user, fingerprint),
              "headers": headers,
              "signing_string": "\n".join(lines)})
    return r


def parse_response(inp):
    r = _base("parse_response")
    r.update({"category": "error", "retryable": False, "request_id": "",
              "next_page": "", "item_count": -1, "error_code": ""})
    status = inp.get("status")
    headers = inp.get("headers", {})
    body = inp.get("body", "")
    if isinstance(status, bool) or not isinstance(status, int) \
            or not (status == 0 or 100 <= status <= 599):
        r["error"] = "invalid_status"
        return r
    if not isinstance(headers, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in headers.items()):
        r["error"] = "invalid_headers"
        return r
    if not isinstance(body, str):
        r["error"] = "invalid_body"
        return r
    lower = {k.lower(): v for k, v in headers.items()}
    r["valid"] = True
    r["request_id"] = lower.get("opc-request-id", "")
    r["next_page"] = lower.get("opc-next-page", "")
    doc = None
    if body.strip():
        try:
            doc = json.loads(body)
        except ValueError:
            doc = None
    if isinstance(doc, list):
        r["item_count"] = len(doc)
    elif isinstance(doc, dict) and isinstance(doc.get("items"), list):
        r["item_count"] = len(doc["items"])
    if 200 <= status <= 299:
        r["category"] = "ok"
        return r
    code = ""
    message = ""
    if isinstance(doc, dict):
        if isinstance(doc.get("code"), str):
            code = doc["code"]
        if isinstance(doc.get("message"), str):
            message = doc["message"]
    if not code and not message and body.strip() and doc is None:
        message = body
    if code and _ERROR_CODE_RE.match(code):
        r["error_code"] = code
    text = " ".join(p for p in (code, message,
                                str(status) if status else "") if p)
    for pattern, category in _ERROR_PATTERNS:
        if pattern in text:
            r["category"] = category
            break
    r["retryable"] = r["category"] in ("capacity", "rate_limit") \
        or (r["category"] == "error" and 500 <= status <= 599)
    return r


def pagination_decision(inp):
    r = _base("pagination_decision")
    r.update({"action": "stop", "reason": ""})
    next_page = inp.get("next_page", "")
    page = inp.get("page")
    max_pages = inp.get("max_pages")
    seen = inp.get("seen_tokens", [])
    if not isinstance(next_page, str) \
            or isinstance(page, bool) or not isinstance(page, int) \
            or isinstance(max_pages, bool) \
            or not isinstance(max_pages, int) \
            or page < 1 or max_pages < 1 \
            or not isinstance(seen, list) \
            or any(not isinstance(t, str) for t in seen):
        r["error"] = "invalid_pagination_input"
        r["reason"] = "invalid_input"
        return r
    r["valid"] = True
    if not next_page:
        r["reason"] = "no_next_page"
    elif next_page in seen:
        r["reason"] = "token_loop"
    elif page >= max_pages:
        r["reason"] = "max_pages_reached"
    else:
        r["action"] = "continue"
        r["reason"] = "has_next_page"
    return r


_OPS = {
    "build_request": build_request,
    "signing_material": signing_material,
    "parse_response": parse_response,
    "pagination_decision": pagination_decision,
}


def run_op(request):
    """request = bridge envelope; returns the result dict."""
    op = request.get("op")
    inp = request.get("input")
    if op not in _OPS or not isinstance(inp, dict):
        return {"ok": False, "op": op if isinstance(op, str) else "",
                "valid": False, "error": "unknown_op"}
    return _OPS[op](inp)
