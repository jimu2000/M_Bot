#!/usr/bin/env python3
"""配额路由：免费额度汇总 / 能否再开一台 / A1 配置体检 / A1 配额。

  - GET /api/quota：A1 / E2 / 启动盘三项免费额度汇总。
  - GET /api/quota/a1：A1 配额（面板形状，cap 用免费上限 4 核/24GB）。
  - GET /api/quota/a1-health：A1 配置体检（超限检查 + 降配建议）。
  - GET /api/quota/a1-audit：A1 跨账号体检（全部 OCI profile，
    汇总超配 + 逐账号明细；单个账号失败不影响其他账号）。
  - POST /api/quota/a1-batch-downscale：批量降配（body
    {profile, target_ocpu, target_memory_gb, confirm=true}），
    目标总量在该账号实例间平分；只降配、不删除任何实例，运行中
    实例降配时会重启；无容量时后台自动重试，进度见任务系统，
    完成时通过 Telegram 汇报。
  - POST /api/quota/can-launch：body {shape, ocpus, memory_gb}，
    判断能不能再开一台指定规格的实例。
"""

import logging
import threading
import time

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from oci.a1_audit import (
    DOWNSCALE_DEFAULT_TARGET_MEMORY_GB,
    DOWNSCALE_DEFAULT_TARGET_OCPU,
    audit_all_accounts,
    compute_downscale_plan,
    execute_downscale_plan,
)
from oci.client import OCIError
from oci.instance import resize_instance
from oci.quota import (
    a1_health_check,
    can_launch,
    get_a1_usage,
    get_free_tier_summary,
)
from tgbot import config as bot_config
from tgbot.bark import load_bark_config
from tgbot.notify import notify_dual
from web import config
from web.oci_cache import cached_raw_boot_volumes, cached_raw_instances
from web.deps import (
    error_response,
    get_current_user,
    oci_error_response,
    resolve_profile,
)
from web.security import audit_log

logger = logging.getLogger(__name__)


def _get_tasks():
    """取共享任务注册表（局部导入：web/tasks.py 反向 import 本模块
    的 clear_quota_cache，顶层 import 会循环）。"""
    from web.tasks import TASKS  # noqa: PLC0415 - 避免循环导入
    return TASKS

router = APIRouter()

# ================= 配置区（改这里） =================
# Quota server cache TTL (seconds): each quota call runs several OCI CLI calls (instance list + boot-volume list per call), several seconds serially; repeat visits within 30s return the cache, and a manual refresh (refresh=1) bypasses it. 配额服务端缓存 TTL（秒）：每次配额查询要跑多次 OCI CLI（实例列表 + 启动盘列表），串行几秒；30 秒内重复访问直接返回缓存，手动刷新（refresh=1）绕过缓存。
QUOTA_CACHE_TTL = 30
# =====================================================

# Quota cache: (profile, region, kind[, ...]) -> {"expires": monotonic-clock expiry, "payload": response body}. Memory only, never written to disk; the panel has a single admin, so no per-user isolation is needed. 配额缓存：(profile, region, 种类[, ...]) -> {"expires": 单调时钟过期点, "payload": 响应体}。只放内存不写盘；面板是单管理员，无需按用户隔离。
_QUOTA_CACHE = {}
_QUOTA_CACHE_LOCK = threading.Lock()


def clear_quota_cache(profile=None):
    """清配额缓存：指定 profile 时只清该账号，否则全清。

    配额由实例（RUNNING 数量/规格）与启动盘（总 GB）算出，实例/启动盘
    写操作（启停/终止/改规格/扩容/删盘/抢机完成/备份恢复等）成功后调用，
    避免配额页显示旧用量；单元测试在 setUp 里调用，避免缓存跨测试串数据。

    顺带清 Web 层共享 OCI 数据缓存（web/oci_cache.py）：它存的是同一批
    实例/启动盘原始列表，写操作后同样过期；只清配额响应缓存会漏掉它，
    面板仍会显示旧实例/旧磁盘。
    """
    from web.oci_cache import clear_oci_cache  # noqa: PLC0415 - 避免循环导入
    clear_oci_cache(profile)
    with _QUOTA_CACHE_LOCK:
        if profile is None:
            _QUOTA_CACHE.clear()
        else:
            for key in [k for k in _QUOTA_CACHE if k[0] == profile]:
                del _QUOTA_CACHE[key]


def _cache_get(key, refresh):
    """读缓存：refresh 时跳过；命中且未过期返回 payload，否则返回 None。"""
    if refresh:
        return None
    with _QUOTA_CACHE_LOCK:
        entry = _QUOTA_CACHE.get(key)
    if entry and time.monotonic() < entry["expires"]:
        return entry["payload"]
    return None


def _cache_put(key, payload):
    """写缓存（只缓存成功响应，错误不缓存）。"""
    with _QUOTA_CACHE_LOCK:
        _QUOTA_CACHE[key] = {
            "expires": time.monotonic() + QUOTA_CACHE_TTL,
            "payload": payload,
        }


class CanLaunchBody(BaseModel):
    """can-launch 请求体：ocpus / memory_gb 只对 A1.Flex 有意义。"""

    shape: str
    ocpus: int = 0
    memory_gb: int = 0


@router.get("/api/quota")
def quota_summary(profile: str = Query(default=None),
                  region: str = Query(default=None),
                  refresh: bool = Query(default=False),
                  username: str = Depends(get_current_user)):
    """免费额度汇总（A1 / E2 / 启动盘）。

    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        profile_name = profile or config.DEFAULT_PROFILE
        cache_key = (profile_name, cli.region, "summary")
        cached = _cache_get(cache_key, refresh)
        if cached is not None:
            return cached
        summary = get_free_tier_summary(
            cli, compartment_id,
            instances=cached_raw_instances(cli, compartment_id,
                                           refresh=refresh),
            volumes=cached_raw_boot_volumes(cli, compartment_id,
                                            refresh=refresh))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    payload = {"ok": True,
               "profile": profile_name,
               # Display name (home-region display name; the quota page uses it instead of the config key name). 显示名（主区中文名；配额页用它代替配置键名）。
               "profileLabel": config.profile_display_name(profile_name),
               "summary": summary}
    _cache_put(cache_key, payload)
    return payload


def format_a1_quota(usage):
    """把 get_a1_usage 的结果转成 面板形状（阶段 5 工作包 E）。

    {capOcpu, capMem, usedOcpu, usedMem, over, overOcpu, overMem,
     instances: [{id, name, ocpus, memoryInGBs, state}]}。
    cap 用免费上限（4 核/24GB），不要把 cap 显示成当前用量；
    over 为 True 当且仅当 OCPU 或内存任一项超限；overOcpu/overMem
    是超出的量（未超限时为 0）。instances 只含 RUNNING 的 A1 实例
    （get_a1_usage 本来就只统计 RUNNING），state 恒为 "RUNNING"。
    """
    cap_ocpu = usage.get("ocpu_limit") or 0
    cap_mem = usage.get("memory_limit_gb") or 0
    used_ocpu = usage.get("ocpu_used") or 0
    used_mem = usage.get("memory_used_gb") or 0
    over_ocpu = max(0, used_ocpu - cap_ocpu)
    over_mem = max(0, used_mem - cap_mem)
    return {
        "capOcpu": cap_ocpu,
        "capMem": cap_mem,
        "usedOcpu": used_ocpu,
        "usedMem": used_mem,
        "over": over_ocpu > 0 or over_mem > 0,
        "overOcpu": over_ocpu,
        "overMem": over_mem,
        "instances": [{
            "id": inst.get("id"),
            "name": inst.get("display_name"),
            "ocpus": inst.get("ocpus"),
            "memoryInGBs": inst.get("memory_gb"),
            "state": "RUNNING",
        } for inst in usage.get("instances") or []],
    }


@router.get("/api/quota/a1")
def a1_quota(profile: str = Query(default=None),
             region: str = Query(default=None),
             refresh: bool = Query(default=False),
             username: str = Depends(get_current_user)):
    """A1 配额（面板形状：cap 为免费上限 4 核/24GB）。

    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        profile_name = profile or config.DEFAULT_PROFILE
        cache_key = (profile_name, cli.region, "a1")
        cached = _cache_get(cache_key, refresh)
        if cached is not None:
            return cached
        usage = get_a1_usage(
            cli, compartment_id,
            instances=cached_raw_instances(cli, compartment_id,
                                           refresh=refresh))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    payload = {"ok": True,
               "profile": profile_name,
               "a1": format_a1_quota(usage)}
    _cache_put(cache_key, payload)
    return payload


@router.get("/api/quota/a1-health")
def a1_health(profile: str = Query(default=None),
              region: str = Query(default=None),
              refresh: bool = Query(default=False),
              username: str = Depends(get_current_user)):
    """A1 配置体检：超限检查 + 降配建议 + 启动盘检查。

    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        profile_name = profile or config.DEFAULT_PROFILE
        cache_key = (profile_name, cli.region, "a1-health")
        cached = _cache_get(cache_key, refresh)
        if cached is not None:
            return cached
        result = a1_health_check(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    payload = {"ok": True,
               "profile": profile_name,
               "health": result}
    _cache_put(cache_key, payload)
    return payload


class BatchDownscaleBody(BaseModel):
    """批量降配请求体：目标总量 + 必须 confirm=true。"""

    profile: str = ""
    target_ocpu: int = DOWNSCALE_DEFAULT_TARGET_OCPU
    target_memory_gb: int = DOWNSCALE_DEFAULT_TARGET_MEMORY_GB
    confirm: bool = False


def _audit_resolver(profile_name):
    """跨账号体检用的 resolve：返回 (cli, compartment_id)。"""
    return resolve_profile(profile_name)


def _audit_instances(cli, compartment_id, refresh=False):
    """跨账号体检用的实例列表（走 Web 层共享 OCI 缓存）。"""
    return cached_raw_instances(cli, compartment_id, refresh=refresh)


def _notify_a1_downscale(title, body):
    """批量降配的 Telegram（+Bark 双通道）汇报。

    Token 与 chat_id 的取法与 web/routes/gfw.py 的 _notify_chat_id
    一致（Bark 配置里记的 chat_id > 白名单第一个用户 ID）；未配
    置时静默跳过，不抛异常（后台线程里不能抛）。
    """
    try:
        token = bot_config.TELEGRAM_BOT_TOKEN
        chat_id = load_bark_config().get("chat_id")
        if not chat_id and bot_config.ALLOWED_USER_IDS:
            chat_id = next(iter(bot_config.ALLOWED_USER_IDS))
        if not token or not chat_id:
            return
        notify_dual(token, chat_id, title, body, group="a1-downscale")
    except Exception as exc:  # noqa: BLE001 - 通知失败只记日志
        logger.warning("A1 批量降配通知发送失败：%s",
                       type(exc).__name__)


def _run_a1_downscale(task_id, profile, plan):
    """批量降配后台线程体：逐台执行方案，进度写任务日志，结束汇报。

    任务状态与结果进共享任务系统（/api/tasks/{id} 可查进度，
    任务页也看得见）；完成/失败/取消都发一次 Telegram 与 Bark 双通道汇报。
    """
    profile_label = config.profile_display_name(profile)
    try:
        cli, _compartment_id = resolve_profile(profile)
    except (ValueError, OCIError) as exc:
        _get_tasks().append_log(task_id, f"批量降配启动失败：{exc}")
        _get_tasks().set_status(task_id, "failed")
        _get_tasks().set_result(task_id, {"status": "failed", "total": 0,
                                   "success_count": 0, "fail_count": 0,
                                   "skipped_count": 0, "done": [],
                                   "failed": [{"name": profile_label,
                                               "error": str(exc)}],
                                   "skipped": []})
        _notify_a1_downscale(
            "⚠️ A1 批量降配未开始",
            f"账号 {profile_label}：连接失败（{exc}），未降配任何实例。")
        return

    def _resize(instance_id, ocpus, memory_gb):
        resize_instance(cli, instance_id, ocpus, memory_gb)
        # 改规格会改变 A1 配额用量，清掉该账号的配额缓存。
        clear_quota_cache(profile)

    result = execute_downscale_plan(
        plan, _resize,
        progress=lambda msg: _get_tasks().append_log(task_id, msg),
        notify=_notify_a1_downscale,
        stop_event=_get_tasks().stop_event(task_id))
    _get_tasks().set_result(task_id, result)
    _get_tasks().set_status(task_id, result["status"])


@router.get("/api/quota/a1-audit")
def a1_audit(refresh: bool = Query(default=False),
             username: str = Depends(get_current_user)):
    """A1 跨账号体检：遍历全部 OCI profile，汇总超配 + 逐账号明细。

    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    单个账号查失败时该账号记 ok=False + error，不影响其他账号。
    """
    cache_key = ("a1-audit",)
    cached = _cache_get(cache_key, refresh)
    if cached is not None:
        return cached
    result = audit_all_accounts(
        sorted(config.PROFILES), _audit_resolver,
        label_fn=config.profile_display_name,
        list_instances_fn=lambda cli, compartment_id: _audit_instances(
            cli, compartment_id, refresh=refresh))
    payload = {"ok": True, "summary": result["summary"],
               "accounts": result["accounts"]}
    _cache_put(cache_key, payload)
    return payload


@router.post("/api/quota/a1-batch-downscale")
def a1_batch_downscale(body: BatchDownscaleBody,
                       username: str = Depends(get_current_user)):
    """批量降配：把指定账号的 A1 总量降到目标值（只降配、不删除）。

    目标总量在该账号运行中的 A1 实例间平分；已在目标内时直接
    返回、无需降配。降配在后台线程里逐台执行（运行中实例会重启，
    无容量时自动重试），接口立即返回 task_id，进度查
    GET /api/tasks/{task_id}，完成时通过 Telegram 汇报。
    """
    if not body.confirm:
        return error_response(
            "批量降配需要确认：请求体须含 confirm=true"
            "（降配会重启运行中的实例）", status_code=400)
    profile = body.profile or config.DEFAULT_PROFILE
    if profile not in config.PROFILES:
        return error_response(f"未知账号：{profile}", status_code=400)
    if body.target_ocpu < 1 or body.target_memory_gb < 1:
        return error_response("目标 OCPU 与目标内存都必须大于 0",
                              status_code=400)
    if body.target_memory_gb < body.target_ocpu:
        return error_response(
            "目标内存（GB）不能小于目标 OCPU 数"
            "（A1.Flex 要求每台内存 GB 数不小于其 OCPU 数）",
            status_code=400)
    try:
        cli, compartment_id = resolve_profile(profile)
        usage = get_a1_usage(
            cli, compartment_id,
            instances=cached_raw_instances(cli, compartment_id,
                                           refresh=True))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    try:
        plan = compute_downscale_plan(usage.get("instances") or [],
                                      body.target_ocpu,
                                      body.target_memory_gb)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if not plan["feasible"]:
        return error_response(plan["reason"], status_code=400)
    if not plan["actions"]:
        return {"ok": True, "task_id": None, "profile": profile,
                "plan": plan, "message": plan["reason"]}
    profile_label = config.profile_display_name(profile)
    audit_log("a1_batch_downscale", username,
              f"{profile}（{profile_label}）{len(plan['actions'])} 台 "
              f"A1 降配到 {body.target_ocpu} 核/"
              f"{body.target_memory_gb}GB（只降配、不删除）")
    task_id = _get_tasks().create(
        "a1-batch-downscale",
        detail=f"A1 批量降配（{profile_label}）："
               f"{len(plan['actions'])} 台 → {body.target_ocpu} 核/"
               f"{body.target_memory_gb}GB",
        label=f"A1 批量降配（{profile_label}）")
    thread = threading.Thread(target=_run_a1_downscale,
                              args=(task_id, profile, plan), daemon=True)
    thread.start()
    return {"ok": True, "task_id": task_id, "profile": profile,
            "plan": plan,
            "message": ("批量降配已开始：运行中实例降配时会重启；"
                        "只降配、不删除任何实例；容量不足时后台自动"
                        "重试，完成后通过 Telegram 与 Bark 通知。进度见任务页。")}


@router.post("/api/quota/can-launch")
def can_launch_endpoint(body: CanLaunchBody,
                        profile: str = Query(default=None),
                        region: str = Query(default=None),
                        refresh: bool = Query(default=False),
                        username: str = Depends(get_current_user)):
    """判断能不能再开一台指定规格的实例（不通过时返回原因）。

    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        profile_name = profile or config.DEFAULT_PROFILE
        cache_key = (profile_name, cli.region, "can-launch",
                     body.shape, body.ocpus, body.memory_gb)
        cached = _cache_get(cache_key, refresh)
        if cached is not None:
            return cached
        ok, reason = can_launch(cli, compartment_id, body.shape,
                                ocpus=body.ocpus, memory_gb=body.memory_gb)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    payload = {"ok": True, "can_launch": ok, "reason": reason}
    _cache_put(cache_key, payload)
    return payload
