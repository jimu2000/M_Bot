#!/usr/bin/env python3
"""TFTP 救砖节点开关 API（本地 TFTP 服务，不常驻暴露）。

底层逻辑在 oci/tftp_server.py；本模块只做 HTTP 接线与“两步确认”：

  - GET /api/rescue/tftp/status：状态、节点 IP、到期时间、允许来源、
    启动文件是否就绪（只读）。
  - POST /api/rescue/tftp/start：开启。body {auto_off_minutes（默认
    30，范围 5–480）、allowed_source_kind / allowed_source /
    instance_id 三选一、stop_after_run_id（可选，关联救砖轮次结束
    自动关）、profile、region、preview、confirm}。
    来源解析：instance_id 给了就用 OCI 查该实例主 VNIC 所在子网
    CIDR；allowed_source 给了按 firewall.resolve_allow_source 解析
    （browser / all / server / custom 四种）；都不给默认 0.0.0.0/0，
    预览里醒目标注全网放行。
    两步确认：preview=true 时只返回预览（节点 IP、来源、到期时间、
    防火墙动作），不做任何改动；confirm=true 时才真正执行；两者都
    不带时报 400（须先看预览再确认）。
  - POST /api/rescue/tftp/stop：关闭。body {preview、confirm}。
    preview=true 时只返回预览（将要收回的防火墙规则等）；confirm=true
    时才真正执行；两者都不带时报 400。

本模块没有任何启动钩子与后台任务；自动关由 TFTPManager 自己的
守护线程做（见 oci/tftp_server.py），web 重启恢复在 web/app.py
的 lifespan 里调 restore_on_startup()。
"""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from oci.firewall import (
    ALLOW_SOURCE_ALL,
    ALLOW_SOURCE_KINDS,
    SHARED_GROUP_WARNING,
    get_server_egress_ip,
    list_firewall_for_instance,
    normalize_source,
    resolve_allow_source,
)
from oci.tftp_server import (
    DEFAULT_AUTO_OFF_MINUTES,
    MAX_AUTO_OFF_MINUTES,
    MIN_AUTO_OFF_MINUTES,
    TFTP_PORT,
    get_manager,
    panel_security_list_id,
)
from web import config
from web.deps import (
    error_response,
    get_client_ip,
    get_current_user,
    oci_error_response,
    resolve_profile,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# 来源种类里“按待救实例子网”不是 firewall.resolve_allow_source 的
# 四种之一，单独处理（见 _resolve_source）。
SOURCE_KIND_INSTANCE = "instance"


def _panel_cli(target_id=None, profile=None):
    """面板安全组对应的 OCIClient（按安全组 OCID 的区域找账号）。

    与 tgbot/handlers_extra.py 的 _get_panel_cli 同款逻辑：面板在
    .160（圣何塞 ACCOUNT2），安全组 OCID 的区域是 us-sanjose-1；
    直接用默认账号会拿新加坡的凭证去改圣何塞的安全组，OCI 会报
    NotFound。未配置安全组或找不到对应账号时抛 ValueError。
    """
    from oci.tftp_server import (
        _panel_security_list_region, _region_of_security_list)
    region = _region_of_security_list(target_id) or \
        _panel_security_list_region()
    if not region:
        from oci.tftp_server import PANEL_SECURITY_LIST_MISSING_ERROR
        raise ValueError(PANEL_SECURITY_LIST_MISSING_ERROR)
    if profile:
        # 只建保存账号的客户端，不串行查所有账号订阅区域；
        # 未订阅时 OCI 调用本身会报错（审查修复）。
        from oci.client import OCIClient
        config.get_profile_config(profile)
        cli = OCIClient(profile=profile, region=region)
        cli._mbot_profile = profile
        return cli
    for name, cfg in config.PROFILES.items():
        if cfg.get("region") == region:
            cli, _compartment = resolve_profile(name, region)
            cli._mbot_profile = name
            return cli
    raise ValueError(
        f"面板安全组在区域 {region}，但面板未配置该区域的账号，"
        "无法自动放行 UDP 69")


def _instance_subnet_cidr(cli, instance_id, compartment_id):
    """某实例主 VNIC 所在子网的 CIDR（作 TFTP 允许来源）。

    用 list_firewall_for_instance 取 subnet_id，再读子网详情的
    cidr-block。实例无 VNIC / 子网无 CIDR 时抛 ValueError。
    """
    fw = list_firewall_for_instance(
        cli, instance_id, compartment_id=compartment_id)
    subnet_id = fw.get("subnet_id")
    if not subnet_id:
        raise ValueError(f"实例 {instance_id} 没有主 VNIC 所在子网")
    subnet = cli.sdk_get_subnet(subnet_id) or {}
    cidr = subnet.get("cidr-block") or subnet.get("cidr_block")
    if not cidr:
        raise ValueError(f"子网 {subnet_id} 没有 CIDR，无法作允许来源")
    return normalize_source(cidr)


def _resolve_source(request, body, cli=None, compartment_id=None):
    """解析本次开启的允许来源（返回 (source_cidr, source_kind)）。

    优先级：instance_id（实例主 VNIC 所在子网 CIDR）>
    allowed_source_kind / allowed_source（firewall 四种）>
    默认 0.0.0.0/0。非法种类 / 缺参数抛 ValueError。
    """
    instance_id = (body.instance_id or "").strip()
    if instance_id:
        if cli is None:
            raise ValueError(
                "按实例子网解析来源需要 OCI 客户端（请确认账号已配置）")
        return (_instance_subnet_cidr(cli, instance_id, compartment_id),
                SOURCE_KIND_INSTANCE)
    kind = (body.allowed_source_kind or "").strip()
    source = (body.allowed_source or "").strip() or None
    if kind and kind not in ALLOW_SOURCE_KINDS:
        raise ValueError(
            f"来源种类非法（只支持 {' / '.join(ALLOW_SOURCE_KINDS)}"
            f" / {SOURCE_KIND_INSTANCE}，收到 {kind!r}）")
    if not kind and not source:
        # 都不给：默认 0.0.0.0/0，预览里醒目标注（见 _preview）。
        return ALLOW_SOURCE_ALL, "all"
    return resolve_allow_source(
        kind or None, source=source,
        client_ip=get_client_ip(request)), (kind or (
            "custom" if source else "browser"))


def _preview(manager, node_ip, source, source_kind, minutes,
             stop_after_run_id, ufw_active):
    """开启预览：节点 IP、来源、到期时间、防火墙动作（不做任何改动）。

    node_ip 取不到时为 None，前端展示“节点 IP 取不到，确认后现取”。
    """
    expires_at = (datetime.now(timezone.utc)
                  + timedelta(minutes=minutes)).isoformat()
    sl_id = panel_security_list_id()
    actions = []
    if sl_id:
        actions.append(
            f"面板安全组（…{sl_id[-8:]}）加 UDP {TFTP_PORT} 入方向规则，"
            f"只放来源 {source}")
    else:
        actions.append("面板安全组未配置：确认后会直接报错，不会放行")
    if ufw_active is True:
        actions.append("本机 UFW：ufw allow 69/udp")
    elif ufw_active is False:
        actions.append("本机 UFW 未启用：只走 OCI 安全列表")
    else:
        actions.append("本机 UFW 状态未知：只走 OCI 安全列表")
    preview = {
        "node_ip": node_ip,
        "allowed_source": source,
        "allowed_source_kind": source_kind,
        "auto_off_minutes": minutes,
        "expires_at": expires_at,
        "stop_after_run_id": stop_after_run_id,
        "firewall_actions": actions,
        "shared_warning": SHARED_GROUP_WARNING,
    }
    if source == ALLOW_SOURCE_ALL:
        preview["wide_open_warning"] = (
            "⚠️ 来源为全部（0.0.0.0/0）：UDP 69 将对全网放行，任何人"
            "都能拉取救砖启动文件，请确认这是你想要的；建议改选"
            "“面板本机出口 IP”或“待救实例子网”。")
    return {"ok": True, "needs_confirm": True, "preview": preview,
            "shared_warning": SHARED_GROUP_WARNING}


class TftpStartBody(BaseModel):
    """开启 TFTP 节点请求体。"""

    auto_off_minutes: int = DEFAULT_AUTO_OFF_MINUTES
    allowed_source_kind: str = ""
    allowed_source: str = ""
    instance_id: str = ""
    stop_after_run_id: str = ""
    profile: str = ""
    region: str = None
    preview: bool = False
    confirm: bool = False


class TftpStopBody(BaseModel):
    """关闭 TFTP 节点请求体。"""

    preview: bool = False
    confirm: bool = False


@router.get("/api/rescue/tftp/status")
def tftp_status(username: str = Depends(get_current_user)):
    """TFTP 节点状态（只读）：开关、节点 IP、到期时间、允许来源、
    启动文件是否就绪、防火墙规则信息、操作历史。"""
    # 带 cli_factory：关闭删规则失败后 tick 能重新取客户端补删。
    manager = get_manager(cli_factory=_panel_cli)
    status = manager.status_dict(readonly=True)
    return {"ok": True, **status}


@router.post("/api/rescue/tftp/start")
def tftp_start(request: Request, body: TftpStartBody,
               username: str = Depends(get_current_user)):
    """开启 TFTP 节点（两步确认：preview 只返回预览，confirm 才执行；
    两者都不带时报 400）。"""
    minutes = body.auto_off_minutes
    if not isinstance(minutes, int) or isinstance(minutes, bool) \
            or not MIN_AUTO_OFF_MINUTES <= minutes \
            <= MAX_AUTO_OFF_MINUTES:
        return error_response(
            f"自动关时长须为 {MIN_AUTO_OFF_MINUTES}–"
            f"{MAX_AUTO_OFF_MINUTES} 的整数分钟，收到 {minutes!r}",
            status_code=400)
    if not body.preview and not body.confirm:
        return error_response(
            "开启 TFTP 节点需要确认：请先带 preview=true 看预览，"
            "再带 confirm=true 确认执行", status_code=400)
    # 带 cli_factory：关闭删规则失败后 tick 能重新取客户端补删。
    manager = get_manager(cli_factory=_panel_cli)
    try:
        node_ip = get_server_egress_ip()
    except ValueError:
        node_ip = None
    # 来源解析：instance_id 需要实例账号的 cli；其余走 resolve。
    instance_id = (body.instance_id or "").strip()
    cli = compartment_id = None
    if instance_id:
        try:
            cli, compartment_id = resolve_profile(
                body.profile or None, body.region)
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
        except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
            return oci_error_response(exc)
    try:
        source, kind = _resolve_source(request, body, cli=cli,
                                       compartment_id=compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if body.preview and not body.confirm:
        return _preview(manager, node_ip, source, kind, minutes,
                        (body.stop_after_run_id or "").strip() or None,
                        manager.ufw_active())
    # 确认执行：节点 IP 预览时取不到就现取一次，仍取不到报错。
    if node_ip is None:
        try:
            node_ip = get_server_egress_ip()
        except ValueError as exc:
            return error_response(
                f"无法获取面板服务器本机出口 IP（节点 IP 定不下来）："
                f"{exc}", status_code=400)
    try:
        panel_cli = _panel_cli()
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - OCI 错误统一转响应
        return oci_error_response(exc)
    try:
        status = manager.start(
            operator=username, auto_off_minutes=minutes,
            allowed_source=source, allowed_source_kind=kind,
            node_ip=node_ip,
            stop_after_run_id=(body.stop_after_run_id or "").strip()
            or None,
            cli=panel_cli)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except Exception as exc:  # noqa: BLE001 - 其他错误统一转 502
        return error_response(f"开启 TFTP 节点失败：{exc}",
                              status_code=502)
    logger.info("TFTP 节点已开启：操作人 %s，节点 %s，来源 %s，%d 分钟后"
                "自动关", username, node_ip, source, minutes)
    return {"ok": True, **status}


@router.post("/api/rescue/tftp/stop")
def tftp_stop(body: TftpStopBody,
              username: str = Depends(get_current_user)):
    """关闭 TFTP 节点（两步确认：preview 只返回预览，confirm 才执行；
    两者都不带时报 400）。未开启时直接返回当前状态。"""
    if not body.preview and not body.confirm:
        return error_response(
            "关闭 TFTP 节点需要确认：请先带 preview=true 看预览，"
            "再带 confirm=true 确认执行", status_code=400)
    # 带 cli_factory：关闭删规则失败后 tick 能重新取客户端补删。
    manager = get_manager(cli_factory=_panel_cli)
    status = manager.status_dict(readonly=True)
    if body.preview and not body.confirm:
        firewall = status.get("firewall") or {}
        actions = []
        if status.get("enabled"):
            actions.append("停止本地 TFTP 服务（UDP 69）")
            if firewall.get("target_id"):
                actions.append(
                    "收回面板安全组（…"
                    f"{str(firewall['target_id'])[-8:]}）上的 UDP 69 "
                    f"规则（来源 {status.get('allowed_source')}）")
            if firewall.get("ufw_applied"):
                actions.append("本机 UFW：ufw delete allow 69/udp")
            actions.append("清除环境变量 MBOT_TFTP_NODE")
        else:
            actions.append("TFTP 节点当前已关闭，无需任何操作")
        return {"ok": True, "needs_confirm": True,
                "preview": {
                    "enabled": status.get("enabled"),
                    "node_ip": status.get("node_ip"),
                    "allowed_source": status.get("allowed_source"),
                    "firewall_actions": actions,
                }}
    if not status.get("enabled"):
        return {"ok": True, "already_off": True, **status}
    try:
        stopped = manager.stop(operator=username, reason="manual")
    except Exception as exc:  # noqa: BLE001 - 其他错误统一转 502
        return error_response(f"关闭 TFTP 节点失败：{exc}",
                              status_code=502)
    logger.info("TFTP 节点已关闭：操作人 %s", username)
    return {"ok": True, **stopped}
