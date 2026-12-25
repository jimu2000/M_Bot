"""Batch64 pure spec: web/routes/firewall (VERSION 3.42), synthetic only."""
WIDE = "⚠️ 来源为全部（0.0.0.0/0）：该端口将对全网放行，任何人都能访问，请确认这是你想要的。"
KINDS = ["browser", "all", "server", "custom"]


def _s(v):
    return v.strip() if isinstance(v, str) else ""


def _d(v):
    return v if isinstance(v, dict) else {}


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _oci(text):
    return _err(502, f"<oci_error:{text if isinstance(text, str) else ''}>")


def _stage(inp, stages):
    stage, text = inp.get("error_stage"), inp.get("error_text")
    if stage in stages:
        return _oci(text) if stage.endswith("_oci") else _err(400, text)
    return None


def target_label(inp):
    kind = "安全列表" if inp.get("type") == "security_list" else "NSG"
    raw = inp.get("id")
    tail = (raw if isinstance(raw, str) else "")[-8:]
    return f"{kind} …{tail}" if tail else kind


def preview_response(inp):
    rule, shared = inp.get("rule"), inp.get("shared")
    preview = {"target_type": inp.get("type"), "target_id": inp.get("id"),
               "target_label": target_label(inp), "rule": rule,
               "normalized": inp.get("normalized"), "summary": inp.get("summary"),
               "shared_warning": shared}
    return {"status": 200, "body": {"ok": True, "needs_confirm": True,
            "preview": preview, "shared_warning": shared}}


def validate_target(inp):
    t, i = _s(inp.get("type")), _s(inp.get("id"))
    if t not in ("security_list", "nsg"):
        return [False, 400, "target_type 非法（只支持 security_list / nsg）。"]
    if not i:
        return [False, 400, "缺少 target_id（要改规则的安全列表或 NSG）。"]
    return [True, t, i]


def _validate_call(raw, require_default):
    raw = _d(raw)
    return {"protocol": raw.get("protocol") or "",
            "port_min": raw.get("port_min"), "port_max": raw.get("port_max"),
            "source": raw.get("source") or "",
            "description": raw.get("description") or "",
            "icmp_type": raw.get("icmp_type"), "icmp_code": raw.get("icmp_code"),
            "stateless": bool(raw.get("is_stateless")),
            "require_ports": raw.get("require_ports", require_default)}


def rule_from_delete(inp):
    call = _validate_call(inp.get("raw"), False)
    if inp.get("error_text"):
        out = _err(400, inp.get("error_text"))
        out["call"] = call
        return out
    return {"status": 200, "rule": inp.get("validated"), "call": call}


def firewall_list_route(inp):
    e = _stage(inp, ("list_value", "list_oci"))
    if e:
        return e
    body = {"ok": True}
    body.update(_d(inp.get("data")))
    body["profile"] = inp.get("profile")
    body["region"] = inp.get("cli_region") or inp.get("region")
    return {"status": 200, "body": body,
            "call": {"instance_id": inp.get("instance")}}


def _target_from_body(body):
    return validate_target({"type": body.get("target_type"),
                            "id": body.get("target_id")})


def firewall_add_route(inp):
    body = _d(inp.get("body"))
    v = _target_from_body(body)
    if not v[0]:
        return _err(v[1], v[2])
    _, t, i = v
    call = _validate_call(body, True)
    e = _stage(inp, ("validate_value",))
    if e:
        e["call"] = call
        return e
    if not body.get("confirmed"):
        out = preview_response({"rule": inp.get("rule"), "type": t, "id": i,
                                "normalized": inp.get("normalized", inp.get("rule")),
                                "summary": inp.get("summary"),
                                "shared": inp.get("shared")})
        out["call"] = call
        return out
    e = _stage(inp, ("resolve_value", "resolve_oci", "add_value", "add_oci"))
    if e:
        return e
    result = inp.get("result")
    added = result.get("rule") if isinstance(result, dict) else result
    return {"status": 200, "body": {
        "ok": True, "added": added, "target_type": t, "target_id": i,
        "target_label": target_label({"type": t, "id": i}),
        "summary": inp.get("summary"), "shared_warning": inp.get("shared")},
        "call": {"profile": body.get("profile") or None, "validate": call}}


def firewall_delete_route(inp):
    body = _d(inp.get("body"))
    v = _target_from_body(body)
    if not v[0]:
        return _err(v[1], v[2])
    _, t, i = v
    raw = _d(body.get("rule"))
    if t == "security_list":
        e = _stage(inp, ("validate_value",))
        if e:
            e["call"] = _validate_call(raw, False)
            return e
        rule, rule_id, preview = inp.get("rule"), None, inp.get("rule")
    else:
        rule = None
        rule_id = _s(body.get("rule_id"))
        if not rule_id:
            return _err(400, "删除 NSG 规则时必须提供 rule_id。")
        if inp.get("preview_rule") is not None:
            preview = inp.get("preview_rule")
        elif raw.get("protocol") and raw.get("source") and \
                inp.get("error_stage") != "validate_value":
            preview = dict(raw)
            preview["id"] = rule_id
        else:
            preview = {"id": rule_id, "protocol": "all", "source": "",
                       "source-type": "CIDR_BLOCK"}
    if not body.get("confirmed"):
        return preview_response({"rule": preview, "type": t, "id": i,
                                 "normalized": preview,
                                 "summary": inp.get("summary"),
                                 "shared": inp.get("shared")})
    e = _stage(inp, ("delete_value", "delete_oci"))
    if e:
        return e
    return {"status": 200, "body": {
        "ok": True, "removed": inp.get("result"), "target_type": t,
        "target_id": i, "target_label": target_label({"type": t, "id": i}),
        "summary": inp.get("summary"), "describe": preview,
        "shared_warning": inp.get("shared")},
        "call": {"rule": rule, "rule_id": rule_id}}


def firewall_allow_route(inp):
    body = _d(inp.get("body"))
    if not _s(body.get("instance_id")):
        return _err(400, "缺少 instance_id。")
    if body.get("port") is None:
        return _err(400, "缺少 port（要放行的端口）。")
    kind = _s(body.get("source_kind"))
    if kind and kind not in KINDS:
        return _err(400, "source_kind 非法（只支持 browser / all / server / custom）。")
    e = _stage(inp, ("resolve_value",))
    if e:
        return e
    source_in = _s(body.get("source")) or None
    kind_final = kind or ("custom" if source_in else "browser")
    resolved = inp.get("source")
    if not resolved:
        resolved = {"all": "0.0.0.0/0", "browser": inp.get("client_ip"),
                    "custom": source_in, "server": "<server_ip>"}[kind_final]
    t = _s(body.get("target_type")) or None
    i = _s(body.get("target_id")) or None
    if bool(t) != bool(i):
        return _err(400, "target_type 与 target_id 须同时提供或同时不提供。")
    if t and t not in ("security_list", "nsg"):
        return _err(400, "target_type 非法（只支持 security_list / nsg）。")
    e = _stage(inp, ("preview_value", "preview_oci"))
    if e:
        return e
    preview = _d(inp.get("preview"))
    rule = preview.get("rule")
    kind_final = preview.get("source_kind") or kind_final
    t = preview.get("target_type") or t
    i = preview.get("target_id") or i
    already = bool(preview.get("already"))
    summary = preview.get("summary", inp.get("summary"))
    shared = preview.get("shared_warning", inp.get("shared"))
    wide = WIDE if resolved == "0.0.0.0/0" else None
    if not body.get("confirmed"):
        out = preview_response({"rule": rule, "type": t, "id": i,
                                "normalized": preview.get("normalized", rule),
                                "summary": summary, "shared": shared})
        for box in (out["body"]["preview"], out["body"]):
            box["already"] = already
            box["source_kind"] = kind_final
            box["resolved_source"] = resolved
            if wide:
                box["wide_open_warning"] = wide
        return out
    base = {"ok": True, "target_type": t, "target_id": i,
            "target_label": target_label({"type": t, "id": i}),
            "summary": summary, "source_kind": kind_final,
            "resolved_source": resolved, "shared_warning": shared}
    if already:
        base.update({"already": True, "rule": rule})
        return {"status": 200, "body": base, "write": False}
    e = _stage(inp, ("allow_value", "allow_oci"))
    if e:
        return e
    result = inp.get("result")
    if isinstance(result, dict):
        base.update({"already": bool(result.get("already")),
                     "rule": result.get("rule", result)})
    else:
        base.update({"already": bool(result), "rule": rule})
    return {"status": 200, "body": base, "write": True}


def firewall_body_defaults(inp):
    return {
        "add": {"target_type": "", "target_id": "", "protocol": "",
                "source": "", "description": "", "profile": "",
                "port_min": None, "port_max": None, "icmp_type": None,
                "icmp_code": None, "region": None, "is_stateless": False,
                "confirmed": False},
        "delete": {"target_type": "", "target_id": "", "profile": "",
                   "rule_id": None, "rule": None, "region": None,
                   "confirmed": False},
        "allow": {"instance_id": "", "source_kind": "", "profile": "",
                  "port": None, "source": None, "target_type": None,
                  "target_id": None, "region": None, "confirmed": False},
        "required": []}


def firewall_constants(inp):
    return {"targets": ["security_list", "nsg"], "kinds": KINDS,
            "all_source": "0.0.0.0/0", "wide_open_warning": WIDE,
            "routes": [
                {"method": "GET", "path": "/api/firewall/list"},
                {"method": "POST", "path": "/api/firewall/add"},
                {"method": "POST", "path": "/api/firewall/delete"},
                {"method": "POST", "path": "/api/firewall/allow"}]}


OPS = {
    "target_label": target_label,
    "preview_response": preview_response,
    "validate_target": validate_target,
    "rule_from_delete": rule_from_delete,
    "firewall_list_route": firewall_list_route,
    "firewall_add_route": firewall_add_route,
    "firewall_delete_route": firewall_delete_route,
    "firewall_allow_route": firewall_allow_route,
    "firewall_body_defaults": firewall_body_defaults,
    "firewall_constants": firewall_constants,
}
