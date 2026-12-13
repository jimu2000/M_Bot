#!/usr/bin/env python3
"""启动盘缩容路由：停机实例换小盘（原地缩容）。

M_Bot 独有功能（与引导卷恢复同款后台任务模式，见 web/tasks.py
的 start_bootshrink_task / _run_bootshrink）。

  - POST /api/instances/{id}/shrink-boot-volume：用已从备份恢复出
    的小启动盘替换停机实例的启动盘（body {new_boot_volume_id,
    old_boot_volume_id, backup_id, helper_instance_id,
    target_size_gb, delete_old_volume=true, delete_backup=false,
    confirm}，confirm 必须为 true；后台任务跑，返回 task_id，
    进度在任务页看）。同一实例已有缩容或换盘任务在跑时返回 409。
  - GET /api/instances/{id}/shrink-boot-volume/plan：只读预检，
    返回确认弹窗要的方案（新旧盘大小、辅助机、备份、缩容后新加
    坡启动盘总量等），无副作用。

本流程只处理“实例已停机、无启动盘”的救援场景：实例 RUNNING
时拒绝，请先停机再缩容。

校验说明（2026-12-05 实测）：旧 100GB 盘与新 47GB 盘确实都挂
在辅助机上，但面板的启动盘列表把它们显示成 attached=false——
面板的挂载关系查询没把“启动盘当数据盘挂载”算进去。所以路由
只做轻量校验（实例 STOPPED、备份 AVAILABLE、两盘存在且新盘
大小 == target_size_gb < 旧盘大小、辅助机 RUNNING），“盘是否
真的挂在辅助机上”不由路由查挂载关系判定，交给后台任务里的后
端用 SSH lsblk 核实（找不到对应大小的盘就任务失败并明说）。
plan 端点同样不因挂载查询显示 false 就报错。

全程走 M_Bot 内部调用（自家 oci.* 模块 + SSH runner），不直接
跑 oci CLI / API：路由与后台任务跑在 M_Bot 进程内，OCI 操作经
OCIClient（SDK），辅助机上的核实与修复经 SSH runner。
"""

import logging
import os

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from oci.boot_backup import get_boot_volume_backup
from oci.client import OCIError
from oci.instance import get_instance
from oci.network import get_public_ip
from oci.volume import get_boot_volume, total_boot_volume_gb
from tgbot import config as bot_config
from web import config
from web.deps import (
    error_response,
    get_current_user,
    oci_error_response,
    resolve_profile,
)
from web.routes.cloudreport import clear_cloud_report_cache
from web.routes.instances import (
    _instance_root_password,
    _instance_ssh_runner,
    _notify_chat_id,
    clear_instance_list_cache,
)
from web.routes.quota import clear_quota_cache
from web.routes.volumes import clear_volumes_cache
from web.security import sanitize_error_text
from web.tasks import TASKS, start_bootshrink_task

router = APIRouter()

logger = logging.getLogger(__name__)

# 备份删除的政策文案（plan 与成功通知共用）：备份是安全网，只有
# 开机验证通过后才删，验证没通过不删。
BACKUP_DELETE_NOTE = ("备份是安全网，只有开机验证通过后才删，"
                      "验证没通过不删。")


class ShrinkBootVolumeBody(BaseModel):
    """启动盘缩容请求体：必须 confirm=true。

    delete_old_volume：默认 True，缩容成功后删除旧盘（释放额度）；
    传 False 时旧盘保留（仍占额度，之后可在启动盘页面手动删除）。
    delete_backup：默认 False；传 True 时后端只在开机验证通过后
    才删除该备份（验证没通过不删，备份是安全网）。
    """

    new_boot_volume_id: str = ""
    old_boot_volume_id: str = ""
    backup_id: str = ""
    helper_instance_id: str = ""
    target_size_gb: int = 0
    delete_old_volume: bool = True
    delete_backup: bool = False
    confirm: bool = False


def _parse_target_size(value):
    """plan 的 target_size_gb（query 字符串）转正整数；非法抛 ValueError。"""
    try:
        size = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("target_size_gb 必须是正整数（GB）")
    if isinstance(size, bool) or size <= 0:
        raise ValueError("target_size_gb 必须是正整数（GB）")
    return size


def _safe_public_ip(cli, instance_id):
    """取实例公网 IP，失败时返回 None（不让单台实例的 IP 查询拖垮流程）。"""
    try:
        return get_public_ip(cli, instance_id)
    except OCIError:
        return None


def _resolve_shrink_inputs(cli, compartment_id, instance_id,
                           new_boot_volume_id, old_boot_volume_id,
                           backup_id, helper_instance_id, target_size_gb,
                           require_stopped):
    """缩容的轻量前置校验（POST 与 plan 共用）。

    查实例 / 备份 / 新旧盘 / 辅助机并校验：实例 STOPPED（仅 POST
    要求，plan 只返回状态不拦）、备份 AVAILABLE、新盘存在且大小
    == target_size_gb < 旧盘大小、辅助机 RUNNING。
    不查挂载关系（见模块 docstring 的实测说明：启动盘当数据盘挂
    在辅助机上时，面板的挂载查询显示 attached=false，会误判）。
    返回解析好的字典；校验不通过抛 ValueError（调用方转 400）。
    """
    detail = get_instance(cli, instance_id)
    if isinstance(detail, dict):
        detail = detail.get("data") or detail
    detail = detail or {}
    name = detail.get("display-name") or instance_id[-4:]
    state = (detail.get("lifecycle-state") or "").upper()
    if require_stopped and state != "STOPPED":
        if state == "RUNNING":
            raise ValueError(
                "实例当前正在运行，请先停止实例再缩容启动盘")
        raise ValueError(
            f"实例当前状态是 {state or '未知'}，只有已停止的实例"
            "才能缩容启动盘")
    backup = get_boot_volume_backup(cli, backup_id)
    if (backup.get("lifecycle-state") or "").upper() != "AVAILABLE":
        raise ValueError(
            f"备份当前状态是 {backup.get('lifecycle-state') or '未知'}，"
            "只有 AVAILABLE 状态的备份才能缩容")
    old_volume = get_boot_volume(cli, old_boot_volume_id) or {}
    new_volume = get_boot_volume(cli, new_boot_volume_id) or {}
    old_size = old_volume.get("size-in-gbs")
    new_size = new_volume.get("size-in-gbs")
    if old_size is None:
        raise ValueError("查不到旧启动盘的大小")
    if new_size is None:
        raise ValueError("查不到新启动盘的大小")
    if new_size != target_size_gb:
        raise ValueError(
            f"新启动盘实际大小是 {new_size}GB，与目标大小 "
            f"{target_size_gb}GB 不符")
    if new_size >= old_size:
        raise ValueError(
            f"新启动盘 {new_size}GB 不比旧启动盘 {old_size}GB 小，"
            "无法缩容")
    helper = get_instance(cli, helper_instance_id)
    if isinstance(helper, dict):
        helper = helper.get("data") or helper
    helper = helper or {}
    helper_name = (helper.get("display-name")
                   or helper_instance_id[-4:])
    helper_state = (helper.get("lifecycle-state") or "").upper()
    if helper_state != "RUNNING":
        raise ValueError(
            f"辅助实例当前状态是 {helper_state or '未知'}，只有运行中"
            "的实例才能作辅助机")
    return {
        "instance_name": name,
        "instance_state": state,
        "backup": backup,
        "old_volume": old_volume,
        "new_volume": new_volume,
        "old_size_gb": old_size,
        "new_size_gb": new_size,
        "helper_name": helper_name,
        "helper_state": helper_state,
    }


@router.get("/api/instances/{instance_id}/shrink-boot-volume/plan")
def shrink_plan(instance_id: str,
                new_boot_volume_id: str = Query(default=None),
                old_boot_volume_id: str = Query(default=None),
                backup_id: str = Query(default=None),
                helper_instance_id: str = Query(default=None),
                target_size_gb: str = Query(default=None),
                delete_old_volume: bool = Query(default=True),
                delete_backup: bool = Query(default=False),
                profile: str = Query(default=None),
                region: str = Query(default=None),
                username: str = Depends(get_current_user)):
    """缩容方案预检（只读，无副作用）：返回确认弹窗要的方案。

    返回 {ok, instance_id, instance_name, instance_state,
    old_size_gb, new_size_gb, helper_name, backup_name, backup_state,
    backup_size_gb, delete_old_volume, delete_backup, backup_note,
    singapore_total_after_gb}。
    singapore_total_after_gb：缩容完成后新加坡启动盘总量（GB）——
    新旧盘此刻都已存在、都计在当前总量里，所以删旧盘时为
    当前总量 - 旧盘大小，保留旧盘时为当前总量。
    """
    for field_name, value in (
            ("new_boot_volume_id", new_boot_volume_id),
            ("old_boot_volume_id", old_boot_volume_id),
            ("backup_id", backup_id),
            ("helper_instance_id", helper_instance_id)):
        if not (value or "").strip():
            return error_response(f"{field_name} 不能为空",
                                  status_code=400)
    try:
        target = _parse_target_size(target_size_gb)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    try:
        cli, compartment_id = resolve_profile(profile, region)
        resolved = _resolve_shrink_inputs(
            cli, compartment_id, instance_id,
            new_boot_volume_id.strip(), old_boot_volume_id.strip(),
            backup_id.strip(), helper_instance_id.strip(), target,
            require_stopped=False)
        total_now = total_boot_volume_gb(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    backup = resolved["backup"]
    if delete_old_volume:
        total_after = total_now - resolved["old_size_gb"]
    else:
        total_after = total_now
    return {"ok": True,
            "instance_id": instance_id,
            "instance_name": resolved["instance_name"],
            "instance_state": resolved["instance_state"],
            "old_size_gb": resolved["old_size_gb"],
            "new_size_gb": resolved["new_size_gb"],
            "helper_name": resolved["helper_name"],
            "backup_name": backup.get("display-name") or backup.get("id"),
            "backup_state": backup.get("lifecycle-state"),
            "backup_size_gb": backup.get("size-in-gbs"),
            "delete_old_volume": delete_old_volume,
            "delete_backup": delete_backup,
            "backup_note": BACKUP_DELETE_NOTE,
            "singapore_total_after_gb": total_after}


@router.post("/api/instances/{instance_id}/shrink-boot-volume")
def shrink_boot_volume(instance_id: str,
                       body: ShrinkBootVolumeBody,
                       profile: str = Query(default=None),
                       region: str = Query(default=None),
                       username: str = Depends(get_current_user)):
    """停机实例启动盘缩容（原地换小盘）。

    body 必须含 confirm=true 与全部 ID；校验：实例 STOPPED、备份
    AVAILABLE、新盘大小 == target_size_gb < 旧盘大小、辅助机
    RUNNING。校验通过后解析辅助机公网 IP + root 密码、建 SSH
    runner，起后台任务跑缩容，返回 {ok, instance_id, task_id,
    message}，进度在任务页看，完成/失败时双通道通知。同一实例
    已有缩容或换盘任务在跑时返回 409。
    盘是否真的挂在辅助机上由后台任务里的后端用 SSH lsblk 核实
    （见模块 docstring），路由不查挂载关系。
    """
    if not body.confirm:
        return error_response("请确认缩容（confirm=true）",
                              status_code=400)
    for field_name, value in (
            ("new_boot_volume_id", body.new_boot_volume_id),
            ("old_boot_volume_id", body.old_boot_volume_id),
            ("backup_id", body.backup_id),
            ("helper_instance_id", body.helper_instance_id)):
        if not (value or "").strip():
            return error_response(f"{field_name} 不能为空",
                                  status_code=400)
    if (isinstance(body.target_size_gb, bool)
            or not isinstance(body.target_size_gb, int)
            or body.target_size_gb <= 0):
        return error_response("target_size_gb 必须是正整数（GB）",
                              status_code=400)
    try:
        cli, compartment_id = resolve_profile(profile, region)
        resolved = _resolve_shrink_inputs(
            cli, compartment_id, instance_id,
            body.new_boot_volume_id.strip(),
            body.old_boot_volume_id.strip(),
            body.backup_id.strip(),
            body.helper_instance_id.strip(),
            body.target_size_gb,
            require_stopped=True)
        helper_ip = _safe_public_ip(cli, body.helper_instance_id.strip())
        if not helper_ip:
            return error_response("辅助实例暂无公网 IP，无法直连 SSH",
                                  status_code=502)
        # expected_public_ip 必须是目标实例（.66）缩容前的公网 IP，
        # 后端开机后拿它核对 IP 没变；绝不能传辅助机的 IP（否则开机
        # 校验必定 mismatch、还会误触发回滚）。目标停机不释放 IP，
        # 查不到时传 None（后端会自己再取一次，取不到则跳过该校验）。
        target_ip = _safe_public_ip(cli, instance_id)
        password = _instance_root_password(
            body.helper_instance_id.strip())
        # 辅助机可能只允许密钥登录（加固后禁密码，如 .35）：
        # 优先用守护密钥（MBOT_GUARD_SSH_KEY），密码作兜底。
        # 两者都没有才报错；只有密码时走密码，有密钥时先试密钥。
        key_filename = (bot_config.GUARD_SSH_KEY or "").strip()
        if not key_filename:
            for candidate in ("/root/.ssh/rbot_guard",):
                if os.path.exists(candidate):
                    key_filename = candidate
                    break
        if not password and not key_filename:
            return error_response("需先保存辅助实例的 root 密码"
                                  "或配置守护密钥才能直连 SSH",
                                  status_code=400)
        if key_filename:
            ssh_runner = _instance_ssh_runner(
                helper_ip, password, key_filename=key_filename,
                instance_id=body.helper_instance_id.strip())
        else:
            ssh_runner = _instance_ssh_runner(
                helper_ip, password,
                instance_id=body.helper_instance_id.strip())
        # 缩容后开机验证的 SSH 探测端口：传实例记录里存的端口，
        # 后端按统一顺序探测（记录 → 默认端口 → 22）；没记时
        # 传 None，走默认顺序。
        try:
            from tgbot.instance_credentials import get_ssh_port
            recorded_ssh_port = get_ssh_port(instance_id)
        except Exception:
            recorded_ssh_port = None
        params = {
            "new_boot_volume_id": body.new_boot_volume_id.strip(),
            "old_boot_volume_id": body.old_boot_volume_id.strip(),
            "backup_id": body.backup_id.strip(),
            "helper_instance_id": body.helper_instance_id.strip(),
            "target_size_gb": body.target_size_gb,
            "delete_old_volume": body.delete_old_volume,
            "delete_backup": body.delete_backup,
            "expected_public_ip": target_ip,
            "ssh_port": recorded_ssh_port,
        }
        notify = {"token": bot_config.TELEGRAM_BOT_TOKEN,
                  "chat_id": _notify_chat_id()}
        task_id = start_bootshrink_task(
            TASKS, cli, compartment_id, instance_id,
            resolved["instance_name"], params, ssh_runner, notify=notify)
    except ValueError as exc:
        message = sanitize_error_text(str(exc))
        if "正在缩容" in message or "正在换盘" in message:
            return error_response(message, status_code=409)
        return error_response(message, status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    # 缩容任务会新建/替换启动盘并可能删旧盘，启动盘列表与配额缓存要清（30 秒缓存自愈，启动时先清一次）；云报告缓存等任务成功后再清。
    clear_volumes_cache(profile or config.DEFAULT_PROFILE)
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    clear_cloud_report_cache()
    return {"ok": True, "instance_id": instance_id, "task_id": task_id,
            "message": "启动盘缩容已开始，进度请在任务页查看"}
