#!/usr/bin/env python3
"""batch113 pure spec: mcp_server (VERSION 3.56 zh), reconstructed from circled spec.

Synthetic requests/instances/regions, fake credentials only. Side effects are
calls/logs markers. Ambiguities are recorded in SPEC.md.
"""
import json
import re

VERSION = "3.56"
SERVER_NAME = "mbot"
SERVER_VERSION = "0.1.0"
PROTOCOL_VERSION = "2024-11-05"
MAX_LINE = 262144
MAX_ARG = 4096
DETAIL_FIELDS = ["id", "name", "state", "shape", "region",
                 "availability_domain", "public_ip", "private_ip",
                 "time_created"]
ENV_PROFILE = "MBOT_MCP_PROFILE"
ENV_REGION = "MBOT_MCP_REGION"
ENV_COMPARTMENT = "MBOT_MCP_COMPARTMENT"
ENV_REGIONS = "MBOT_MCP_REGIONS"
ENV_COMPARTMENTS = "MBOT_MCP_COMPARTMENTS"
DEFAULT_PROFILE = "DEFAULT"
DEFAULT_REGION = "ap-singapore-1"
PLACEHOLDER_COMPARTMENT = "ocid1.compartment.oc1..placeholder"
ROLES = ["admin", "operator", "viewer", "billing"]
CF_NOT_READY = "cloudflare 模块未就绪"

TOOLS = [
    {"name": "list_instances", "description": "列出实例",
     "inputSchema": {"type": "object", "properties": {
         "region": {"type": "string"}, "compartment": {"type": "string"}}},
     "required": [], "handler": "tool_list_instances"},
    {"name": "instance_detail", "description": "查看实例详情",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "region": {"type": "string"},
         "compartment": {"type": "string"}}},
     "required": ["id"], "handler": "tool_instance_detail"},
    {"name": "quota_summary", "description": "查看免费额度汇总",
     "inputSchema": {"type": "object", "properties": {
         "region": {"type": "string"}, "compartment": {"type": "string"}}},
     "required": [], "handler": "tool_quota_summary"},
    {"name": "cf_zones", "description": "列出 Cloudflare 区域",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string"}}},
     "required": [], "handler": "tool_cf_zones"},
    {"name": "cf_dns_records", "description": "列出 Cloudflare DNS 记录",
     "inputSchema": {"type": "object", "properties": {
         "zone": {"type": "string"}, "name": {"type": "string"},
         "type": {"type": "string"}}},
     "required": ["zone"], "handler": "tool_cf_dns"},
    {"name": "health_check", "description": "检查服务状态",
     "inputSchema": {"type": "object", "properties": {}},
     "required": [], "handler": "mcp_health_check"},
]


def dct(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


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
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def get(inp, *keys):
    for k in keys:
        if k in inp:
            return inp[k]
    return None


# --- redact (manual scanners, mirrored in Rust) ---

_KV_KEYS = ["api_key", "apikey", "api-key", "password", "passwd",
            "secret", "token"]


_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def _scan_value(text, k, n):
    """Swallow a secret value starting at k; return (resume, replacement).

    A quoted value is swallowed whole (spaces and escaped quotes inside
    included, the quotes themselves re-emitted); an unterminated quote
    swallows to the end. Mid-value quoted segments are swallowed too,
    but a quote that closes an enclosing string (followed by a
    delimiter/closer) ends the value so surrounding structure survives.
    """
    e = k
    first = True
    quote = None
    closed = False
    while e < n:
        c = text[e]
        if c in " \t\r\n,;":
            break
        if c in "\"'":
            if not first and (e + 1 >= n
                              or text[e + 1] in " \t\r\n,;)]}>"):
                break
            q = c
            e += 1
            seg_closed = False
            while e < n:
                if text[e] == "\\" and e + 1 < n:
                    e += 2
                    continue
                if text[e] == q:
                    seg_closed = True
                    e += 1
                    break
                e += 1
            if first:
                quote, closed = q, seg_closed
            first = False
            if not seg_closed:
                break
            continue
        if quote is not None and c in ")]}>":
            break
        e += 1
        first = False
    if quote is not None:
        return e, quote + "[已脱敏]" + (quote if closed else "")
    return e, "[已脱敏]"


def _redact_kv(text):
    out = []
    i = 0
    # ASCII-only fold: str.lower() can change length (e.g. İ -> i̇),
    # which misaligns low[] indices with text[] and skips later secrets.
    low = text.translate(_ASCII_LOWER)
    n = len(text)
    while i < n:
        matched = False
        # bearer <value>
        if low.startswith("bearer", i) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            j = i + 6
            k = j
            while k < n and text[k] in " \t":
                k += 1
            if k > j and k < n and text[k] not in " \t\r\n":
                e, repl = _scan_value(text, k, n)
                out.append(text[i:k] + repl)
                i = e
                matched = True
        if matched:
            continue
        for key in _KV_KEYS:
            if low.startswith(key, i) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                j = i + len(key)
                k = j
                if k < n and text[k] in "\"'":
                    k += 1  # quoted key, e.g. {"password": "..."}
                while k < n and text[k] in " \t":
                    k += 1
                if k < n and text[k] in ":=":
                    k += 1
                    while k < n and text[k] in " \t":
                        k += 1
                    if k < n and text[k] not in " \t\r\n":
                        e, repl = _scan_value(text, k, n)
                        out.append(text[i:k] + repl)
                        i = e
                        matched = True
                        break
        if matched:
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _redact_ocid(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("ocid1.", i):
            e = i + 6
            while e < n and (text[e].isalnum() or text[e] in "._-"):
                e += 1
            if e > i + 6:
                whole = text[i:e]
                out.append("ocid1.…" + whole[-4:])
                i = e
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _is_hex(s):
    return 1 <= len(s) <= 4 and all(c in "0123456789abcdefABCDEF" for c in s)


def _ipv6_match(tok):
    if "::" in tok:
        if tok.count("::") != 1:
            return False
        left, right = tok.split("::")
        lg = left.split(":") if left else []
        rg = right.split(":") if right else []
        if not lg and not rg:
            return False
        if len(lg) + len(rg) > 7:
            return False
        return all(_is_hex(g) for g in lg + rg)
    parts = tok.split(":")
    return len(parts) == 8 and all(_is_hex(g) for g in parts)


def _redact_ipv6(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in "0123456789abcdefABCDEF:" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in ":._-")):
            e = i
            while e < n and text[e] in "0123456789abcdefABCDEF:":
                e += 1
            tok = text[i:e]
            # trim trailing single colon not part of ::
            core = tok
            suffix = ""
            while core.endswith(":") and not core.endswith("::"):
                suffix = ":" + suffix
                core = core[:-1]
            if ":" in core and _ipv6_match(core):
                last = core.rsplit(":", 1)[-1] or "0"
                out.append("2001:db8::" + last + suffix)
                i = e
                continue
            out.append(tok)
            i = e
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _redact_ipv4(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text[i].isdigit() and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "._")):
            e = i
            while e < n and (text[e].isdigit() or text[e] == "."):
                e += 1
            tok = text[i:e]
            core = tok.rstrip(".")
            suffix = tok[len(core):]
            parts = core.split(".")
            if (len(parts) == 4 and all(p.isdigit() and 1 <= len(p) <= 3
                                        and int(p) <= 255 for p in parts)):
                out.append("203.0.113." + parts[3] + suffix)
                i = e
                continue
            out.append(tok)
            i = e
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def redact(text):
    if not text:
        return text
    text = _redact_kv(text)
    text = _redact_ocid(text)
    text = _redact_ipv6(text)
    text = _redact_ipv4(text)
    return text


# --- shared helpers ---

def err_result(kind, error):
    return {"ok": False, "error": "%s: %s" % (kind, redact(ss(error)))}


def value_error(msg):
    return err_result("value_error", msg)


def auth_of(inp):
    auth = dct(inp.get("auth"))
    actor = get(auth, "actor", "user", "id")
    if actor is None:
        actor = get(inp, "actor", "user")
    role = auth.get("role", inp.get("role"))
    return actor, role


def bound_profile(inp):
    bound = get(inp, "bound_profile", "bound", "server_profile")
    if truthy(bound):
        return ss(bound)
    env = dct(inp.get("env"))
    if truthy(env.get(ENV_PROFILE)):
        return ss(env[ENV_PROFILE]).strip() or DEFAULT_PROFILE
    return DEFAULT_PROFILE


def allowlist(env, env_key, default):
    raw = dct(env).get(env_key)
    if raw is None:
        return [default]
    vals = [p.strip() for p in ss(raw).split(",")]
    vals = [v for v in vals if v]
    return vals or [default]


def validate_allowlisted(env, env_key, default, value, label):
    """Return (value_or_None, error_dict_or_None)."""
    v = ss(value).strip() if value is not None else ""
    if not v:
        return None, None
    if v not in allowlist(env, env_key, default):
        return None, value_error("%s 不在白名单: %s" % (label, v))
    return v, None


def check_lengths(args):
    for k in sorted(dct(args).keys()):
        v = args[k]
        if isinstance(v, str) and len(v) > MAX_ARG:
            return value_error("参数 %s 过长" % k)
    return None


def authorize(actor, role):
    if not truthy(actor):
        return value_error("缺少调用者身份")
    if role is not None and ss(role) not in ROLES:
        return value_error("未知角色: %s" % ss(role))
    return None


def client_args(inp):
    """Return (client_dict, error_dict)."""
    args = dct(inp.get("args"))
    env = dct(inp.get("env"))
    defaults = dct(inp.get("defaults"))
    region_default = ss(defaults.get("region") or env.get(ENV_REGION)
                        or DEFAULT_REGION)
    region, err = validate_allowlisted(env, ENV_REGIONS, region_default,
                                       args.get("region"), "region")
    if err:
        return None, err
    comp, err = resolve_compartment(inp)
    if err:
        return None, err
    return {"profile": bound_profile(inp),
            "region": region or region_default,
            "compartment": comp}, None


def resolve_compartment(inp):
    args = dct(inp.get("args"))
    env = dct(inp.get("env"))
    defaults = dct(inp.get("defaults"))
    default = ss(defaults.get("compartment") or env.get(ENV_COMPARTMENT)
                 or PLACEHOLDER_COMPARTMENT)
    value = args.get("compartment")
    if value is None:
        value = inp.get("compartment")
    comp, err = validate_allowlisted(env, ENV_COMPARTMENTS, default,
                                     value, "compartment")
    if err:
        return None, err
    return comp or default, None


def stage_error(inp, kinds):
    stage = ss(inp.get("error_stage"))
    if stage in kinds:
        return err_result(kinds[stage],
                          inp.get("error_text") or inp.get("error")
                          or stage)
    return None


# --- ops ---

def op_mcp_constants(inp):
    return {"ok": True, "name": SERVER_NAME, "version": SERVER_VERSION,
            "protocol_version": PROTOCOL_VERSION, "max_line": MAX_LINE,
            "max_arg": MAX_ARG, "detail_fields": list(DETAIL_FIELDS),
            "env_profile": ENV_PROFILE, "env_region": ENV_REGION,
            "env_compartment": ENV_COMPARTMENT,
            "default_profile": DEFAULT_PROFILE,
            "default_region": DEFAULT_REGION,
            "placeholder_compartment": PLACEHOLDER_COMPARTMENT,
            "roles": list(ROLES)}


def op_mcp_import_state(inp):
    oci_ok = inp.get("oci_import_ok", True)
    cf_ok = inp.get("cf_import_ok", True)
    return {"ok": True, "path_inserted": True,
            "oci_available": bool(truthy(oci_ok)),
            "cf_available": bool(truthy(cf_ok)),
            "cf_error": None if truthy(cf_ok)
            else ss(inp.get("cf_error") or CF_NOT_READY)}


def op_server_profile(inp):
    bound = get(inp, "bound_profile", "bound")
    env = dct(inp.get("env"))
    if truthy(bound):
        return {"ok": True, "profile": ss(bound), "source": "bound"}
    if truthy(env.get(ENV_PROFILE)):
        return {"ok": True, "profile": ss(env[ENV_PROFILE]).strip(),
                "source": "env"}
    return {"ok": True, "profile": DEFAULT_PROFILE, "source": "default"}


def op_current_actor(inp):
    user = inp.get("user")
    actor = None
    if isinstance(user, dict):
        actor = get(user, "id", "name", "actor")
    elif truthy(user):
        actor = user
    if actor is None:
        actor = inp.get("actor")
    return {"ok": True, "actor": actor,
            "bound_profile": bound_profile(inp),
            "role": inp.get("role") or dct(user).get("role")}


def op_allowlist_values(inp):
    env = dct(inp.get("env"))
    key = ss(inp.get("env_key") or inp.get("key") or ENV_REGIONS)
    default = ss(inp.get("default") or DEFAULT_REGION)
    return {"ok": True, "env_key": key,
            "values": allowlist(env, key, default)}


def op_validate_allowlisted(inp):
    env = dct(inp.get("env"))
    key = ss(inp.get("env_key") or inp.get("key") or ENV_REGIONS)
    default = ss(inp.get("default") or DEFAULT_REGION)
    label = ss(inp.get("label") or key)
    value, err = validate_allowlisted(env, key, default,
                                      inp.get("value"), label)
    if err:
        return err
    return {"ok": True, "value": value}


def op_authorize_resource(inp):
    actor, role = auth_of(inp)
    err = authorize(actor, role)
    if err:
        return err
    return {"ok": True, "actor": actor, "role": role}


def op_make_client_args(inp):
    err = check_lengths(dct(inp.get("args")))
    if err:
        return err
    client, err = client_args(inp)
    if err:
        return err
    return {"ok": True, **client,
            "calls": [{"call": "make_client", "profile": client["profile"],
                       "region": client["region"]}]}


def op_resolve_compartment_arg(inp):
    comp, err = resolve_compartment(inp)
    if err:
        return err
    return {"ok": True, "compartment": comp}


def op_unwrap_mcp_data(inp):
    data = inp.get("data")
    if isinstance(data, dict) and "data" in data:
        return {"ok": True, "value": data["data"]}
    return {"ok": True, "value": data}


def op_redact_mcp_text(inp):
    text = inp.get("text")
    if not text:
        return {"ok": True, "text": text if isinstance(text, str) else ss(text)}
    return {"ok": True, "text": redact(ss(text))}


def op_check_arg_length(inp):
    value = get(inp, "value", "arg", "text")
    label = ss(inp.get("label") or "参数")
    if isinstance(value, str) and len(value) > MAX_ARG:
        return value_error("%s 过长" % label)
    return {"ok": True,
            "length": len(value) if isinstance(value, str) else 0}


def op_tool_error_result(inp):
    kind = ss(inp.get("kind") or "error")
    return err_result(kind, inp.get("error_text") or inp.get("error") or "")


def _pre_tool(inp, billing=False):
    err = check_lengths(dct(inp.get("args")))
    if err:
        return None, err
    actor, role = auth_of(inp)
    err = authorize(actor, role)
    if err:
        return None, err
    if billing:
        err = _billing_check(inp, actor)
        if err:
            return None, err
    client, err = client_args(inp)
    if err:
        return None, err
    return client, None


def _billing_check(inp, actor):
    profile = dct(inp.get("args")).get("profile")
    if truthy(profile) and ss(profile) != bound_profile(inp):
        return value_error("profile 与绑定账号不一致")
    return None


def op_tool_list_instances(inp):
    client, err = _pre_tool(inp)
    if err:
        return err
    err = stage_error(inp, {"oci": "oci_error", "value": "value_error",
                            "other": "oci_error"})
    if err:
        return err
    items = []
    for it in lst(inp.get("items")):
        d = dct(it)
        items.append({
            "id": d.get("id"),
            "name": d.get("name") or d.get("display_name"),
            "state": d.get("state") or d.get("lifecycle_state")
                     or d.get("lifecycle-state"),
            "shape": d.get("shape"),
            "region": d.get("region") or client["region"],
        })
    return {"ok": True, **client, "count": len(items), "instances": items,
            "calls": [{"call": "list_instances",
                       "compartment": client["compartment"]}]}


def op_tool_instance_detail(inp):
    args = dct(inp.get("args"))
    iid = get(inp, "id", "instance_id") or args.get("id") \
        or args.get("instance_id")
    if not truthy(iid) or not ss(iid).strip():
        return value_error("缺少实例 id")
    if isinstance(iid, str) and len(iid) > MAX_ARG:
        return value_error("参数 id 过长")
    client, err = _pre_tool(inp)
    if err:
        return err
    err = stage_error(inp, {"oci": "oci_error", "value": "value_error",
                            "other": "oci_error"})
    if err:
        return err
    data = inp.get("data")
    if isinstance(data, dict) and "data" in data:
        data = data["data"]
    if not isinstance(data, dict):
        return err_result("oci_error", "实例详情格式异常")
    detail = {k: data[k] for k in DETAIL_FIELDS if k in data}
    return {"ok": True, **client, "instance": detail,
            "calls": [{"call": "get_instance", "id": ss(iid)}]}


def op_authorize_billing(inp):
    actor, role = auth_of(inp)
    err = authorize(actor, role)
    if err:
        return err
    err = _billing_check(inp, actor)
    if err:
        return err
    return {"ok": True, "actor": actor,
            "profile": bound_profile(inp)}


def op_tool_quota_summary(inp):
    client, err = _pre_tool(inp, billing=True)
    if err:
        return err
    err = stage_error(inp, {"oci": "oci_error", "value": "value_error",
                            "other": "oci_error"})
    if err:
        return err
    results = dct(inp.get("results"))
    a1 = results.get("a1") or {}
    e2 = results.get("e2") or {}
    boot = results.get("boot") or {}
    summary = results.get("summary")
    if not isinstance(summary, dict):
        summary = {"a1": a1, "e2": e2, "boot": boot}
    return {"ok": True, **client, "a1": a1, "e2": e2, "boot": boot,
            "summary": summary,
            "calls": [{"call": "quota_summary",
                       "compartment": client["compartment"]}]}


def _cf_pre(inp):
    if not truthy(inp.get("module_present", True)):
        return None, err_result("cf_error", CF_NOT_READY)
    client, err = _pre_tool(inp, billing=True)
    if err:
        return None, err
    err = stage_error(inp, {"cf": "cf_error", "value": "value_error",
                            "other": "cf_error"})
    if err:
        return None, err
    return client, None


def op_tool_cf_zones(inp):
    client, err = _cf_pre(inp)
    if err:
        return err
    results = dct(inp.get("results"))
    zones = []
    for z in lst(results.get("zones") or inp.get("zones")):
        d = dct(z)
        zones.append({"id": d.get("id"), "name": d.get("name"),
                      "status": d.get("status")})
    name = dct(inp.get("args")).get("name")
    return {"ok": True, "profile": client["profile"],
            "name": name if truthy(name) else None,
            "count": len(zones), "zones": zones}


def op_tool_cf_dns(inp):
    args = dct(inp.get("args"))
    zone = args.get("zone") or inp.get("zone")
    if not truthy(zone) or not ss(zone).strip():
        return value_error("缺少 zone")
    client, err = _cf_pre(inp)
    if err:
        return err
    results = dct(inp.get("results"))
    records = []
    for r in lst(results.get("records") or inp.get("records")):
        d = dct(r)
        records.append({"type": d.get("type"), "name": d.get("name"),
                        "content": d.get("content"),
                        "proxied": bool(truthy(d.get("proxied"))),
                        "ttl": d.get("ttl") or 1})
    name = args.get("name")
    rtype = args.get("type")
    return {"ok": True, "profile": client["profile"], "zone": ss(zone),
            "name": name if truthy(name) else None,
            "type": rtype if truthy(rtype) else None,
            "count": len(records), "records": records}


def op_mcp_tool_defs(inp):
    return {"ok": True, "count": len(TOOLS),
            "tools": json.loads(json.dumps(TOOLS))}


def op_get_mcp_tools(inp):
    return {"ok": True, "count": len(TOOLS), "tools": [
        {"name": t["name"], "description": t["description"],
         "inputSchema": t["inputSchema"]} for t in TOOLS]}


def op_rpc_error_response(inp):
    return {"jsonrpc": "2.0", "id": inp.get("id"),
            "error": {"code": inp.get("code") if isinstance(inp.get("code"), int) else -32603,
                      "message": redact(ss(inp.get("message") or "error"))}}


def op_rpc_result_response(inp):
    return {"jsonrpc": "2.0", "id": inp.get("id"),
            "result": inp.get("result")}


def _rpc_err(code, message, rid=None):
    return {"jsonrpc": "2.0", "id": rid,
            "error": {"code": code, "message": redact(ss(message))}}


def _call_tool(params, result, error_stage):
    if not isinstance(params, dict):
        return {"rpc_error": {"code": -32602, "message": "params 必须是对象"}}
    name = params.get("name")
    handlers = {t["name"]: t["handler"] for t in TOOLS}
    if not truthy(name) or ss(name) not in handlers:
        return {"rpc_error": {"code": -32602,
                              "message": "未知工具: %s" % ss(name)}}
    arguments = params.get("arguments", {})
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return {"rpc_error": {"code": -32602,
                              "message": "arguments 必须是对象"}}
    if error_stage == "type":
        return {"rpc_error": {"code": -32602, "message": "参数类型错误"}}
    if not isinstance(result, dict):
        result = {"ok": True, "value": result}
    text = redact(json.dumps(result, ensure_ascii=False))
    return {"content": [{"type": "text", "text": text}],
            "isError": not result.get("ok", True)}


def op_call_mcp_tool(inp):
    return _call_tool(inp.get("params"), inp.get("result"),
                      ss(inp.get("error_stage")))


def _handle(request, result, error_stage):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_err(-32600, "无效请求", None)
    rid = request.get("id")
    method = request.get("method")
    if not isinstance(method, str):
        return _rpc_err(-32600, "无效请求", rid)
    if method.startswith("notifications/"):
        return None
    if error_stage == "rpc":
        return _rpc_err(-32603, "内部错误", rid)
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME,
                           "version": SERVER_VERSION}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid,
                "result": {"tools": op_get_mcp_tools({})["tools"]}}
    if method == "tools/call":
        called = _call_tool(request.get("params"), result, error_stage)
        if "rpc_error" in called:
            e = called["rpc_error"]
            return _rpc_err(e["code"], e["message"], rid)
        return {"jsonrpc": "2.0", "id": rid, "result": called}
    if error_stage == "other":
        return _rpc_err(-32603, "内部错误", rid)
    return _rpc_err(-32601, "未知方法: %s" % method, rid)


def op_handle_rpc_request(inp):
    return {"response": _handle(inp.get("request"), inp.get("result"),
                                ss(inp.get("error_stage")))}


def op_serve_rpc_lines(inp):
    lines = lst(inp.get("lines"))
    results = lst(inp.get("results"))
    out = []
    ri = 0
    for line in lines:
        if isinstance(line, dict):
            request = line
            raw = json.dumps(line, ensure_ascii=False)
        else:
            raw = ss(line)
            if not raw.strip():
                continue
            if len(raw.encode("utf-8")) > MAX_LINE:
                out.append(json.dumps(_rpc_err(-32700, "请求过长"),
                                      ensure_ascii=False))
                continue
            try:
                request = json.loads(raw)
            except Exception:
                out.append(json.dumps(_rpc_err(-32700, "解析错误"),
                                      ensure_ascii=False))
                continue
        result = None
        if isinstance(request, dict) and request.get("method") == "tools/call":
            if ri < len(results):
                result = results[ri]
                ri += 1
        resp = _handle(request, result, "")
        if resp is None:
            continue
        out.append(json.dumps(resp, ensure_ascii=False))
    return {"ok": True, "output_lines": out, "flushed": True, "eof": True}


def op_mcp_main(inp):
    return {"ok": True, "transport": "stdio",
            "calls": [{"call": "serve"}]}


OPS = {
    "mcp_constants": op_mcp_constants,
    "mcp_import_state": op_mcp_import_state,
    "server_profile": op_server_profile,
    "current_actor": op_current_actor,
    "allowlist_values": op_allowlist_values,
    "validate_allowlisted": op_validate_allowlisted,
    "authorize_resource": op_authorize_resource,
    "make_client_args": op_make_client_args,
    "resolve_compartment_arg": op_resolve_compartment_arg,
    "unwrap_mcp_data": op_unwrap_mcp_data,
    "redact_mcp_text": op_redact_mcp_text,
    "check_arg_length": op_check_arg_length,
    "tool_error_result": op_tool_error_result,
    "tool_list_instances": op_tool_list_instances,
    "tool_instance_detail": op_tool_instance_detail,
    "authorize_billing": op_authorize_billing,
    "tool_quota_summary": op_tool_quota_summary,
    "tool_cf_zones": op_tool_cf_zones,
    "tool_cf_dns": op_tool_cf_dns,
    "mcp_tool_defs": op_mcp_tool_defs,
    "get_mcp_tools": op_get_mcp_tools,
    "rpc_error_response": op_rpc_error_response,
    "rpc_result_response": op_rpc_result_response,
    "call_mcp_tool": op_call_mcp_tool,
    "handle_rpc_request": op_handle_rpc_request,
    "serve_rpc_lines": op_serve_rpc_lines,
    "mcp_main": op_mcp_main,
}
