#!/usr/bin/env python3
"""防火墙 Web 编辑器（安全列表 / NSG 规则管理，v2.43.13）。

只做 OCI。底层逻辑在 oci/firewall.py；本模块只做 HTTP 接线与
“两步确认”：所有改规则的操作（加规则、删规则、一键放行）都
要求 body 里 confirmed=true；没确认时只返回预览（待加/待删的
规则原文 + 中文摘要 + 共享安全组警告），绝不调任何 OCI 写操作。
前端先拿预览弹确认框（显示将要改动的确切规则），用户点了确认
后才带 confirmed=true 再调一次。

  - GET /api/firewall/instances/{instance_id}?profile=&region=：
    该实例所在子网的安全列表 / NSG 及其入方向规则（只读）。
  - POST /api/firewall/rules：加一条入方向规则。body
    {target_type, target_id, protocol, port_min, port_max, source,
     description, icmp_type, icmp_code, stateless, profile, region,
     confirmed}。未确认时返回 {ok, needs_confirm, preview}。
  - POST /api/firewall/rules/delete：删一条入方向规则。body
    {target_type, target_id, rule_id（NSG 用）, rule（安全列表用：
     与列表里展示的规则同一形状）, profile, region, confirmed}。
    未确认时返回 {ok, needs_confirm, preview}。
  - POST /api/firewall/allow：一键放行。body {instance_id, port,
    source_kind（browser / all / server / custom，默认 browser）、
    source（custom 时填 CIDR；旧前端不传 source_kind 时 source 给了
    按 custom、没给按 browser）, target_type,
    target_id（不传时默认第一个安全列表，没有时第一个 NSG）,
    profile, region, confirmed}。未确认时返回预览（确切规则 +
    是否已放行 + 最终来源 CIDR）；已放行时不再写规则。

本模块没有任何启动钩子与后台任务，绝不自动开端口。
"""

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from oci.firewall import (
    ALLOW_SOURCE_ALL,
    ALLOW_SOURCE_KINDS,
    SHARED_GROUP_WARNING,
    TARGET_NSG,
    TARGET_SECURITY_LIST,
    TARGET_TYPES,
    add_rule,
    allow_port,
    delete_rule,
    describe_rule,
    list_firewall_for_instance,
    list_firewall_for_tenant,
    preview_allow_target,
    normalize_rule,
    preview_allow,
    resolve_allow_source,
    validate_rule_input,
)
from web.deps import (
    error_response,
    get_client_ip,
    get_current_user,
    oci_error_response,
    resolve_profile,
)
from web.local_ufw import (
    add_local_rule,
    delete_local_rule,
    describe_local_rule,
    local_status,
    set_local_enabled,
    validate_rule_input as validate_local_rule,
)

router = APIRouter()


class AddRuleBody(BaseModel):
    target_type: str = ""
    target_id: str = ""
    protocol: str = ""
    port_min: int = None
    port_max: int = None
    source: str = ""
    description: str = ""
    icmp_type: int = None
    icmp_code: int = None
    stateless: bool = False
    profile: str = ""
    region: str = None
    confirmed: bool = False


class DeleteRuleBody(BaseModel):
    target_type: str = ""
    target_id: str = ""
    rule_id: str = None
    rule: dict = None
    profile: str = ""
    region: str = None
    confirmed: bool = False


class AllowBody(BaseModel):
    instance_id: str = ""
    port: int = None
    source: str = None
    # 来源种类：browser（当前浏览器 IP，默认）/ all（全部 0.0.0.0/0）/
    # server（面板服务器本机出口 IP）/ custom（source 里填 CIDR）。
    # 兼容旧前端：source_kind 不传时 source 给了按 custom，没给按 browser。
    source_kind: str = ""
    target_type: str = None
    target_id: str = None
    profile: str = ""
    region: str = None
    confirmed: bool = False


def _target_label(target_type, target_id):
    """预览里目标的中文名（安全列表 / NSG + OCID 后 8 位脱敏）。"""
    kind = "安全列表" if target_type == TARGET_SECURITY_LIST else "NSG"
    tail = (target_id or "")[-8:]
    return f"{kind} …{tail}" if tail else kind


def _preview_response(rule, target_type, target_id):
    """未确认时的统一预览响应：确切规则 + 中文摘要 + 共享警告。"""
    return {"ok": True, "needs_confirm": True,
            "preview": {
                "target_type": target_type,
                "target_id": target_id,
                "target_label": _target_label(target_type, target_id),
                "rule": normalize_rule(rule),
                "summary": describe_rule(rule),
                "shared_warning": SHARED_GROUP_WARNING,
            },
            "shared_warning": SHARED_GROUP_WARNING}


def _validate_target(body_target_type, body_target_id):
    """校验目标类型与 id（空值 / 非法类型报 400）。"""
    target_type = (body_target_type or "").strip()
    target_id = (body_target_id or "").strip()
    if target_type not in TARGET_TYPES:
        return None, None, error_response(
            "target_type 非法（只支持 security_list / nsg）。",
            status_code=400)
    if not target_id:
        return None, None, error_response(
            "缺少 target_id（要改规则的安全列表或 NSG）。",
            status_code=400)
    return target_type, target_id, None


def _rule_from_delete_body(body):
    """把删除请求的 rule dict 转成 OCI 规则。

    返回 (rule, None)；校验失败返回 (None, error_response)。
    """
    raw = body.rule or {}
    try:
        return validate_rule_input(
            raw.get("protocol") or "", port_min=raw.get("port_min"),
            port_max=raw.get("port_max"), source=raw.get("source"),
            description=raw.get("description"),
            icmp_type=raw.get("icmp_type"), icmp_code=raw.get("icmp_code"),
            stateless=bool(raw.get("is_stateless")),
            # 删除是按列表原样匹配：已有规则可能没有端口范围
            # （TCP/UDP 无 tcp/udp-options = 全部端口），不能强制要求填端口。
            require_ports=False), None
    except ValueError as exc:
        return None, error_response(str(exc), status_code=400)


@router.get("/api/firewall/instances/{instance_id}")
def firewall_list(instance_id: str,
                  profile: str = Query(default=None),
                  region: str = Query(default=None),
                  user: str = Depends(get_current_user)):
    """某实例所在子网的安全列表 / NSG 及其入方向规则（只读）。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        data = list_firewall_for_instance(
            cli, instance_id, compartment_id=compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    return {"ok": True, "profile": profile, "region": cli.region, **data}


@router.get("/api/firewall/tenant")
def firewall_tenant(profile: str = Query(default=None),
                    region: str = Query(default=None),
                    user: str = Depends(get_current_user)):
    """整个租户全部安全列表 / NSG 及入方向规则（只读，不用选实例）。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        data = list_firewall_for_tenant(
            cli, compartment_id=compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001
        return oci_error_response(exc)
    return {"ok": True, "profile": profile, "region": cli.region, **data}


@router.post("/api/firewall/rules")
def firewall_add_rule(body: AddRuleBody,
                      user: str = Depends(get_current_user)):
    """加一条入方向规则（两步确认：未确认只返回预览，不写规则）。"""
    target_type, target_id, err = _validate_target(body.target_type,
                                                   body.target_id)
    if err is not None:
        return err
    try:
        rule = validate_rule_input(
            body.protocol, port_min=body.port_min, port_max=body.port_max,
            source=body.source, description=body.description,
            icmp_type=body.icmp_type, icmp_code=body.icmp_code,
            stateless=body.stateless)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if not body.confirmed:
        return _preview_response(rule, target_type, target_id)
    try:
        cli, _compartment_id = resolve_profile(body.profile or None,
                                               body.region)
        result = add_rule(cli, target_type=target_type,
                          target_id=target_id, rule=rule)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    return {"ok": True, "added": result["rule"],
            "target_type": target_type, "target_id": target_id,
            "summary": describe_rule(rule),
            "shared_warning": SHARED_GROUP_WARNING}


@router.post("/api/firewall/rules/delete")
def firewall_delete_rule(body: DeleteRuleBody,
                         user: str = Depends(get_current_user)):
    """删一条入方向规则（两步确认：未确认只返回预览，不写规则）。"""
    target_type, target_id, err = _validate_target(body.target_type,
                                                   body.target_id)
    if err is not None:
        return err
    if target_type == TARGET_SECURITY_LIST:
        rule, err = _rule_from_delete_body(body)
        if err is not None:
            return err
        rule_id = None
        preview_rule = rule
    else:
        rule = None
        rule_id = (body.rule_id or "").strip()
        if not rule_id:
            return error_response("删除 NSG 规则时必须提供 rule_id。",
                                  status_code=400)
        # 预览需要一条可展示的规则：用请求里带的 rule（前端从列表里
        # 原样回传）；没带时只展示 rule_id。
        raw = body.rule or {}
        preview_rule = None
        if raw.get("protocol") and raw.get("source"):
            try:
                preview_rule = validate_rule_input(
                    raw.get("protocol") or "",
                    port_min=raw.get("port_min"),
                    port_max=raw.get("port_max"),
                    source=raw.get("source"),
                    description=raw.get("description"),
                    icmp_type=raw.get("icmp_type"),
                    icmp_code=raw.get("icmp_code"),
                    stateless=bool(raw.get("is_stateless")),
                    require_ports=False)
                preview_rule = dict(preview_rule, id=rule_id)
            except ValueError:
                preview_rule = None
        if preview_rule is None:
            preview_rule = {"id": rule_id, "protocol": "all",
                            "source": "", "source-type": "CIDR_BLOCK"}
    if not body.confirmed:
        return _preview_response(preview_rule, target_type, target_id)
    try:
        cli, _compartment_id = resolve_profile(body.profile or None,
                                               body.region)
        result = delete_rule(cli, target_type=target_type,
                             target_id=target_id, rule=rule,
                             rule_id=rule_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    return {"ok": True, "removed": result["removed"],
            "target_type": target_type, "target_id": target_id,
            "summary": describe_rule(preview_rule),
            "shared_warning": SHARED_GROUP_WARNING}


@router.post("/api/firewall/allow")
def firewall_allow(request: Request, body: AllowBody,
                   user: str = Depends(get_current_user)):
    """一键放行：只开一个 TCP 端口、只放一个来源（两步确认）。

    来源四选一（source_kind）：browser（当前访问本面板的浏览器 IP，
    /32）、all（全部 0.0.0.0/0）、server（面板服务器本机出口 IP，
    /32）、custom（body.source 里填 CIDR）。source_kind 不传时兼容
    旧行为：source 给了按 custom，没给按 browser。port 必填。
    未确认时返回预览（确切规则 + 是否已放行 + 最终来源 CIDR）；选
    all 时预览里带醒目的全网放行警告。已放行时确认后也不再写规则。
    """
    instance_id = (body.instance_id or "").strip()
    # 租户模式：不选实例、直接给 target_type/target_id 也可一键放行。
    if not instance_id and not ((body.target_type or "").strip()
                                and (body.target_id or "").strip()):
        return error_response(
            "缺少 instance_id（或租户模式的 target_type/target_id）。",
            status_code=400)
    if body.port is None:
        return error_response("缺少 port（要放行的端口）。",
                              status_code=400)
    source_kind = (body.source_kind or "").strip()
    if source_kind and source_kind not in ALLOW_SOURCE_KINDS:
        return error_response(
            f"source_kind 非法（只支持 {' / '.join(ALLOW_SOURCE_KINDS)}）。",
            status_code=400)
    try:
        source = resolve_allow_source(
            source_kind or None,
            source=(body.source or "").strip() or None,
            client_ip=get_client_ip(request))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if not source_kind:
        source_kind = ("custom" if (body.source or "").strip()
                       else "browser")
    target_type = (body.target_type or "").strip() or None
    target_id = (body.target_id or "").strip() or None
    if (target_type is None) != (target_id is None):
        return error_response(
            "target_type 与 target_id 须同时提供或同时不提供。",
            status_code=400)
    if target_type is not None and target_type not in TARGET_TYPES:
        return error_response(
            "target_type 非法（只支持 security_list / nsg）。",
            status_code=400)
    try:
        cli, compartment_id = resolve_profile(body.profile or None,
                                              body.region)
        # 预览与执行共用 preview_allow（只读）：定目标、建确切规则、
        # 判是否已放行；预览里展示的规则就是确认后要加的那条。
        if instance_id:
            preview = preview_allow(
                cli, instance_id=instance_id, port=body.port,
                source=source, target_type=target_type,
                target_id=target_id, compartment_id=compartment_id)
        else:
            preview = preview_allow_target(
                cli, target_type=target_type, target_id=target_id,
                port=body.port, source=source)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    rule = preview["rule"]
    kind = preview["target_type"]
    target_id = preview["target_id"]
    already = preview["already_allowed"]
    wide_open_warning = (
        "⚠️ 来源为全部（0.0.0.0/0）：该端口将对全网放行，任何人都能"
        "访问，请确认这是你想要的。" if source == ALLOW_SOURCE_ALL
        else None)
    if not body.confirmed:
        resp = _preview_response(rule, kind, target_id)
        resp["preview"]["already_allowed"] = already
        resp["preview"]["source_kind"] = source_kind
        resp["preview"]["resolved_source"] = source
        if wide_open_warning:
            resp["preview"]["wide_open_warning"] = wide_open_warning
        resp["already_allowed"] = already
        resp["source_kind"] = source_kind
        resp["resolved_source"] = source
        if wide_open_warning:
            resp["wide_open_warning"] = wide_open_warning
        return resp
    if already:
        return {"ok": True, "already_allowed": True,
                "target_type": kind, "target_id": target_id,
                "rule": preview["existing_rule"],
                "summary": describe_rule(rule),
                "source_kind": source_kind,
                "resolved_source": source,
                "shared_warning": SHARED_GROUP_WARNING}
    try:
        result = allow_port(cli, instance_id=instance_id or None, port=body.port,
                            source=source, target_type=kind,
                            target_id=target_id,
                            compartment_id=compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    return {"ok": True, "already_allowed": result["already_allowed"],
            "target_type": kind, "target_id": target_id,
            "rule": result["rule"],
            "summary": describe_rule(rule),
            "source_kind": source_kind,
            "resolved_source": source,
            "shared_warning": SHARED_GROUP_WARNING}


# ================= 本机防火墙（UFW，面板所在机器） =================
# 与上方 OCI 安全列表 / NSG（云层）并列：云层放行了、本机 UFW 没
# 放行一样不通。写操作同样两步确认；防锁死守卫在 web/local_ufw.py。


class LocalRuleBody(BaseModel):
    action: str = "allow"
    port: int = None
    port_max: int = None
    protocol: str = "tcp"
    source: str = ""
    comment: str = ""
    confirmed: bool = False


class LocalDeleteBody(BaseModel):
    spec: dict = None
    confirmed: bool = False


class LocalStateBody(BaseModel):
    enabled: bool = True
    confirmed: bool = False


def _local_preview(summary):
    return {"ok": True, "needs_confirm": True,
            "preview": {"summary": summary,
                        "shared_warning": "本机 UFW 改动立即生效于面板"
                        "所在机器；删错放行规则可能锁死 SSH / 面板。"},
            "shared_warning": "本机 UFW 改动立即生效。"}


@router.get("/api/firewall/local")
def firewall_local_status(user: str = Depends(get_current_user)):
    """本机 UFW 状态与规则列表（只读）。"""
    try:
        return {"ok": True, **local_status()}
    except Exception as exc:  # noqa: BLE001
        return error_response(str(exc), status_code=500)


@router.post("/api/firewall/local/rules")
def firewall_local_add(body: LocalRuleBody,
                       user: str = Depends(get_current_user)):
    """加一条本机 UFW 规则（两步确认）。"""
    try:
        spec = validate_local_rule(body.action, port=body.port,
                                   protocol=body.protocol,
                                   source=body.source,
                                   comment=body.comment,
                                   port_max=body.port_max)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if not body.confirmed:
        return _local_preview(describe_local_rule(spec))
    try:
        output = add_local_rule(spec)
    except Exception as exc:  # noqa: BLE001
        return error_response(str(exc), status_code=500)
    return {"ok": True, "summary": describe_local_rule(spec),
            "output": output, **local_status()}


@router.post("/api/firewall/local/rules/delete")
def firewall_local_delete(body: LocalDeleteBody,
                          user: str = Depends(get_current_user)):
    """删一条本机 UFW 规则（两步确认；spec 来自列表、服务端重校验）。"""
    raw = body.spec or {}
    try:
        if raw.get("port") is None:
            # 整段拒绝类（Anywhere 目标）：只校验 action/source
            spec = validate_local_rule(raw.get("action") or "",
                                       port=1, protocol="any",
                                       source=raw.get("source") or "")
            spec = {**spec, "port": None, "port_max": None}
        else:
            spec = validate_local_rule(
                raw.get("action") or "", port=raw.get("port"),
                protocol=raw.get("protocol") or "tcp",
                source=raw.get("source") or "",
                port_max=raw.get("port_max"))
        spec["v6"] = bool(raw.get("v6"))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if not body.confirmed:
        return _local_preview("删除" + describe_local_rule(spec))
    try:
        output = delete_local_rule(spec)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001
        return error_response(str(exc), status_code=500)
    return {"ok": True, "summary": describe_local_rule(spec),
            "output": output, **local_status()}


@router.post("/api/firewall/local/state")
def firewall_local_state(body: LocalStateBody,
                         user: str = Depends(get_current_user)):
    """启用 / 停用本机 UFW（两步确认；无放行规则时拒绝启用防锁死）。"""
    summary = ("启用本机 UFW（默认入站策略随现有配置）" if body.enabled
               else "停用本机 UFW（本机端口将只剩云层防火墙拦截）")
    if not body.confirmed:
        return _local_preview(summary)
    try:
        output = set_local_enabled(body.enabled)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001
        return error_response(str(exc), status_code=500)
    return {"ok": True, "summary": summary, "output": output,
            **local_status()}
