"""Batch60 pure spec: web/routes/tftp (VERSION 3.42 mirror).

Synthetic profile/IP/CIDR only. Side effects represented as markers.
"""
WIDE_OPEN = ("⚠️ 来源为全部（0.0.0.0/0）：UDP 69 将对全网放行，任何人都能拉取"
             "救砖启动文件，请确认这是你想要的；建议改选“面板本机出口 IP”"
             "或“待救实例子网”。")
KINDS = ["browser", "all", "server", "custom"]


def s(v):
    return v if isinstance(v, str) else ""


def py_repr(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e16:
        return repr(v)
    return repr(v)


def err(status, message):
    return {"status": status, "body": {"ok": False, "error": message}}


def oci_err(text):
    return {"status": 502,
            "body": {"ok": False, "error": f"<oci_error:{s(text)}>" }}


def panel_cli(inp):
    region = inp.get("region")
    if not region:
        return [False, s(inp.get("missing_error"))]
    for p in inp.get("profiles") or []:
        if not isinstance(p, dict):
            continue
        pregion = p.get("region")
        if pregion is None and isinstance(p.get("cfg"), dict):
            pregion = p["cfg"].get("region")
        if pregion == region:
            return [True, {"name": p.get("name"), "region": region}]
    return [False, f"面板安全组在区域 {region}，但面板未配置该区域的账号，"
                   "无法自动放行 UDP 69"]


def instance_subnet(inp):
    subnet_id = inp.get("subnet_id")
    if not subnet_id:
        return [False, f"实例 {inp.get('instance_id')} 没有主 VNIC 所在子网"]
    subnet = inp.get("subnet") if isinstance(inp.get("subnet"), dict) else {}
    cidr = subnet.get("cidr-block") or subnet.get("cidr_block")
    if not cidr:
        return [False, f"子网 {subnet_id} 没有 CIDR，无法作允许来源"]
    return [True, inp.get("normalized") or cidr]


def resolve_source(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    instance = s(body.get("instance")).strip()
    if instance:
        if not inp.get("cli_present"):
            return [False, "按实例子网解析来源需要 OCI 客户端"
                           "（请确认账号已配置）"]
        return [True, {"source": inp.get("instance_cidr"), "kind": "instance"}]
    kind = s(body.get("kind")).strip()
    source = s(body.get("source")).strip() or None
    if kind and kind not in KINDS:
        return [False, "来源种类非法（只支持 browser / all / server / "
                       f"custom / instance，收到 {py_repr(kind)}）"]
    if not kind and not source:
        return [True, {"source": "0.0.0.0/0", "kind": "all"}]
    if kind == "all":
        return [True, {"source": "0.0.0.0/0", "kind": "all"}]
    resolved = inp.get("resolved_source") or source
    if not resolved and kind in ("browser", ""):
        resolved = inp.get("client_ip")
    return [True, {"source": resolved,
                   "kind": kind or ("custom" if source else "browser")}]


def last8(v):
    return s(v)[-8:]


def preview_body(node_ip, source, kind, minutes, stop_after, ufw,
                 expires_iso, sl_id, shared_warning):
    actions = []
    if sl_id:
        actions.append(f"面板安全组（…{last8(sl_id)}）加 UDP 69 入方向规则，"
                       f"只放来源 {source}")
    else:
        actions.append("面板安全组未配置：确认后会直接报错，不会放行")
    if ufw is True:
        actions.append("本机 UFW：ufw allow 69/udp")
    elif ufw is False:
        actions.append("本机 UFW 未启用：只走 OCI 安全列表")
    else:
        actions.append("本机 UFW 状态未知：只走 OCI 安全列表")
    preview = {"node_ip": node_ip, "allowed_source": source, "kind": kind,
               "auto_off_minutes": minutes, "expires_at": expires_iso,
               "stop_after": stop_after, "firewall_actions": actions,
               "shared_warning": shared_warning}
    if source == "0.0.0.0/0":
        preview["wide_open_warning"] = WIDE_OPEN
    return {"ok": True, "needs_confirm": True, "preview": preview,
            "shared_warning": shared_warning}


def tftp_preview(inp):
    return preview_body(inp.get("node_ip"), inp.get("source"),
                        inp.get("kind"), inp.get("minutes"),
                        inp.get("stop_after"), inp.get("ufw"),
                        inp.get("expires_iso"), inp.get("sl_id"),
                        inp.get("shared_warning"))


def tftp_status_route(inp):
    status = inp.get("status") if isinstance(inp.get("status"), dict) else {}
    return {"status": 200, "body": {"ok": True, **status}}


def tftp_start_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    minutes = body.get("minutes", 30)
    if isinstance(minutes, bool) or not isinstance(minutes, int) \
            or not 5 <= minutes <= 480:
        return err(400, "自动关时长须为 5–480 的整数分钟，"
                        f"收到 {py_repr(minutes)}")
    if not body.get("preview") and not body.get("confirm"):
        return err(400, "开启 TFTP 节点需要确认：请先带 preview=true "
                        "看预览，再带 confirm=true 确认执行")
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    if stage in ("instance_value", "source_value"):
        return err(400, s(text))
    if stage == "instance_oci":
        return oci_err(text)
    node_ip = None if stage == "node_value" else inp.get("node_ip")
    if body.get("preview") and not body.get("confirm"):
        stop_after = s(body.get("stop_after")).strip() or None
        return {"status": 200, "body": preview_body(
            node_ip, inp.get("source"), inp.get("kind"), minutes,
            stop_after, inp.get("ufw"), inp.get("expires_iso"),
            inp.get("sl_id"), inp.get("shared_warning"))}
    if stage == "node_retry_value":
        return err(400, "无法获取面板服务器本机出口 IP"
                        f"（节点 IP 定不下来）：{s(text)}")
    if stage == "panel_value":
        return err(400, s(text))
    if stage == "panel_oci":
        return oci_err(text)
    if stage == "start_value":
        return err(400, s(text))
    if stage == "start_other":
        return err(502, f"开启 TFTP 节点失败：{s(text)}")
    status = inp.get("status") if isinstance(inp.get("status"), dict) else {}
    return {"status": 200, "body": {"ok": True, **status},
            "log": {"action": "tftp_start", "username": inp.get("username"),
                    "minutes": minutes}}


def tftp_stop_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    status = inp.get("status") if isinstance(inp.get("status"), dict) else {}
    if not body.get("preview") and not body.get("confirm"):
        return err(400, "关闭 TFTP 节点需要确认：请先带 preview=true "
                        "看预览，再带 confirm=true 确认执行")
    enabled = bool(status.get("enabled"))
    if body.get("preview") and not body.get("confirm"):
        if enabled:
            actions = ["停止本地 TFTP 服务（UDP 69）"]
            if status.get("target_sl_id"):
                actions.append(
                    f"收回面板安全组（…{last8(status.get('target_sl_id'))}）"
                    f"上的 UDP 69 规则（来源 {status.get('allowed_source')}）")
            if status.get("ufw_active"):
                actions.append("本机 UFW：ufw delete allow 69/udp")
            actions.append("清除环境变量 MBOT_TFTP_NODE")
        else:
            actions = ["TFTP 节点当前已关闭，无需任何操作"]
        preview = {"enabled": enabled, "node_ip": status.get("node_ip"),
                   "allowed_source": status.get("allowed_source"),
                   "actions": actions}
        return {"status": 200,
                "body": {"ok": True, "needs_confirm": True,
                         "preview": preview}}
    if not enabled:
        return {"status": 200,
                "body": {**status, "ok": True, "already_off": True}}
    if inp.get("error_text"):
        return err(502, f"关闭 TFTP 节点失败：{s(inp.get('error_text'))}")
    stopped = inp.get("stopped") if isinstance(inp.get("stopped"), dict) \
        else {}
    return {"status": 200, "body": {"ok": True, **stopped},
            "log": {"action": "tftp_stop", "username": inp.get("username")}}


def tftp_body_defaults(_inp):
    return {"start": {"minutes": 30, "kind": "", "source": "",
                      "instance": "", "stop_after": "", "profile": "",
                      "region": None, "preview": False, "confirm": False},
            "stop": {"preview": False, "confirm": False}}


def tftp_constants(_inp):
    return {"port": 69, "default_minutes": 30, "min_minutes": 5,
            "max_minutes": 480,
            "kinds": ["browser", "all", "server", "custom", "instance"],
            "all_source": "0.0.0.0/0",
            "routes": [{"method": "GET", "path": "/api/tftp/status"},
                       {"method": "POST", "path": "/api/tftp/start"},
                       {"method": "POST", "path": "/api/tftp/stop"}]}


OPS = {
    "panel_cli": panel_cli,
    "instance_subnet": instance_subnet,
    "resolve_source": resolve_source,
    "tftp_preview": tftp_preview,
    "tftp_status_route": tftp_status_route,
    "tftp_start_route": tftp_start_route,
    "tftp_stop_route": tftp_stop_route,
    "tftp_body_defaults": tftp_body_defaults,
    "tftp_constants": tftp_constants,
}
