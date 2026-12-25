#!/usr/bin/env python3
"""实例路由：列表 / 详情 / 启动 / 停止 / 重启 / 终止 / 批量 / 改名 / 一键 DD /
串行控制台 / 换 IP / IPv6 / 升降配 / 尝试修复。

  - GET /api/instances：列表（面板形状，见 format_instance；只含
    RUNNING 状态实例，每项补上公网 IP，取不到时为 None；每项另含
    缓存的 cpuModel，未检测时为 None，列表返回后后台线程自动补测）。
    各实例的公网 IP 并行取（线程池）；列表结果服务端缓存 30 秒，
    手动刷新时传 refresh=1 绕过缓存；写操作成功后清对应账号的缓存。
  - GET /api/instances/{id}：详情（含公网 IP、内网 IP、IPv6 列表、
    启动盘大小 / OCID / VPU / 状态；附加字段尽力而为，查不到时为 None；
    另含 cpu_model，无缓存且运行中时同步 SSH 检测一次）。
  - POST /api/instances/{id}/cpu-model：强制重新检测 CPU 型号。
  - GET /api/instances/{id}/console：串行控制台连接信息。
  - GET /api/instances/{id}/password：该实例是否保存了SSH连接密码
    （只返回 has_root_password 布尔，绝不返回明文；创建当次除外）。
  - POST /api/instances/batch：批量开机/关机/重启/删除
    （body {action, instance_ids, confirm}，删除必须 confirm=true）。
  - POST /api/instances/{id}/start|stop|restart。
  - POST /api/instances/{id}/terminate：body 必须含 confirm=true 且
    confirm_name 等于实例当前显示名（防误点），另要求
    10 分钟内重新认证过（require_recent_auth）；终止时默认永久删除
    引导卷（terminate_instance 的默认值，不要改）；传
    preserve_boot_volume=true 时保留引导卷（前端“删除（保留启动盘）”
    用，引导卷会占用 200GB 免费额度，之后可在启动盘页面删除）。
  - POST /api/instances/{id}/rename：body {name}，更改实例显示名。
  - POST /api/instances/{id}/dd：一键 DD（body 必须含 confirm=true 且
    confirm_name 等于实例当前显示名；2026-12-09 用户定：只留实例名
    确认，不再另输登录密码重新认证）；
    实例原地重装为 Debian 13，OCID 与 IP 保留不变；默认值：密码登录
    保持开启、IPv6 关闭、加 guard 公钥、装安全加固；异步执行，返回
    task_id；受保护实例（.160 / .121）返回 403，已有进行中 DD / 换
    IP 任务时返回 409。
  - POST /api/instances/{id}/change-ip：换公网 IP（body 须含
    confirm=true；**不要求重新认证**：换 IP 只是断网换地址、可再换
    回来、可逆操作，2026-12-09 用户定免掉；先建新保留 IP，旧 IP
    是保留 IP 时先解绑、绑上新 IP 后再删旧对象，见 change_public_ip；
    返回 {old_ip, new_ip, old_ip_released, task_id}）。
  - POST /api/instances/{id}/ipv6：给主 VNIC 附加一个 IPv6，返回新地址。
  - DELETE /api/instances/{id}/ipv6：删除该实例主 VNIC 的全部 IPv6；
    无 IPv6 时返回 ok + 提示，不报错。
  - POST /api/instances/{id}/resize：升/降配 A1.Flex（body
    {ocpus, memory_gb, confirm}；E2 固定规格拒绝；A1 按免费额度校验
    上限 4 核/24GB；直接 update，OCI 自动重启实例）。
  - POST /api/instances/{id}/repair：尝试修复（检查实例状态/主 VNIC/
    公网 IP，缺失时重新附加临时公网 IP；返回修复报告）。
  - GET /api/instances/{id}/boot-backups：该实例当前启动盘的
    AVAILABLE 备份列表（引导卷恢复的备份选择用；include_all=true
    时返回全部未删除备份，删除历史备份用）。
  - POST /api/instances/{id}/boot-backups：给该实例当前启动盘做
    FULL 备份（免费账号满 5 个时返回 409 提示先删再创建，不自动删）。
  - POST /api/instances/{id}/restore-boot-volume：用备份替换实例的
    启动盘（body {backup_id, confirm}，confirm 必须为 true；停机换盘，
    原地恢复；后台任务跑，返回 task_id，进度在任务页看）。

profile 与 region 通过查询参数传（如 ?profile=ACCOUNT2&region=us-sanjose-1），
默认 DEFAULT 账号的主区。
"""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from oci.boot_backup import (
    check_backup_quota,
    create_boot_volume_backup,
    get_boot_volume_backup,
    list_boot_volume_backups,
    validate_backup_type,
)
from oci.boot_swap import (
    check_boot_volume_space,
    get_boot_volume_attachment,
)
from oci.client import OCIError
from oci.instance import (
    batch_restart,
    batch_start,
    batch_stop,
    batch_terminate,
    get_instance,
    get_serial_console,
    rename_instance,
    resize_instance,
    restart_instance,
    slim_instances,
    start_instance,
    stop_instance,
    terminate_instance,
)
from oci.network import (
    attach_public_ips_bulk,
    change_public_ip,
    create_ipv6,
    delete_ipv6,
    ensure_ipv6_for_instance,
    get_primary_vnic,
    get_public_ip,
    ip_matches_prefix,
    list_ipv6_for_vnic,
    list_vnics,
    repair_instance_ip,
)
from oci.public_ip_ranges import get_oci_segments_with_status
from oci.quota import SHAPE_A1_FLEX, SHAPE_E2_MICRO, check_a1_single_instance_cap
from oci.volume import get_boot_volume, list_boot_volume_attachments
from tgbot import config as bot_config
from tgbot import i18n as bot_i18n
from tgbot.backup_watch import start_backup_watch
from tgbot.bark import load_bark_config
from tgbot.bind_domain import sync_a_records_to_new_ip
from tgbot.notify import notify_dual
from tgbot.cpu_model import (
    cached_cpu_error,
    cached_cpu_model,
    cpu_error_labels,
    delete_cpu_model,
    get_cpu_model,
    host_for_ip,
    load_cpu_models,
)
from tgbot.os_version import (
    cached_os_version,
    delete_os_version,
    get_os_version,
    load_os_versions,
)
from tgbot.instance_credentials import (
    delete_credential, get_root_password, save_credential)
from tgbot.ipv6_toggle import (
    IPv6ToggleError,
    disable_ipv6,
    enable_ipv6,
    probe_ipv6_disabled,
)
from tgbot.handlers_client import (
    RemoteCommandError,
    put_remote_file,
    run_remote_command,
)
from tgbot.monitoring import guard_ensure_vnstat_command
from tgbot.paid_profiles import is_paid_profile
from tgbot.guard_key import guard_key_configured, guard_key_label
from tgbot.watchdog import (
    WatchdogError,
    disable_watchdog,
    fix_network_conflict_command,
    guard_status_label,
    install_watchdog,
    parse_probe_output,
    probe_command,
)
from tgbot.watchdog_auto import (
    get_status as _watchdog_auto_status,
    probe_output_valid as _watchdog_probe_output_valid,
    probe_record_error as _watchdog_probe_record_error,
    probe_record_state as _watchdog_probe_record_state,
    record_probe_failure as _record_watchdog_probe_failure,
    record_status as _record_watchdog_status,
    status_labels as _watchdog_status_labels,
)
from web import config
from web.oci_cache import (
    cached_raw_instances,
    cached_raw_vnic_attachments,
    cached_vnic_public_ips,
)
from web.routes.cloudreport import clear_cloud_report_cache
from web.routes.quota import clear_quota_cache
from web.routes.volumes import clear_volumes_cache
from web.deps import (
    error_response,
    get_current_user,
    oci_error_response,
    require_recent_auth,
    resolve_profile,
)
from tgbot import task_store
from web.tasks import (TASKS, InstanceTaskConflict, ProtectedInstanceError,
                       start_bootswap_task, start_instance_dd)

router = APIRouter()

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Instance list server cache TTL (seconds): each list call runs 1 + N OCI CLI invocations (1 list + 1 list-vnics per instance for the public IP), ~10s serially; repeat visits within 30s return the cache, and a manual refresh (refresh=1) bypasses it. 实例列表服务端缓存 TTL（秒）：列表接口每次要跑 1 + N 次 OCI CLI（1 次 list + 每台实例 1 次 list-vnics 取公网 IP），串行约 10 秒；30 秒内重复访问直接返回缓存，手动刷新（refresh=1）绕过缓存。
INSTANCE_LIST_CACHE_TTL = 30
# =====================================================

# Instance list cache: (profile, state) -> {"expires": monotonic-clock expiry, "payload": response body}. 实例列表缓存：(profile, state) -> {"expires": 单调时钟过期点, "payload": 响应体}。
# Memory only, never written to disk; the panel has a single admin, so no per-user isolation is needed. 只放内存不写盘；面板是单管理员，无需按用户隔离。
_LIST_CACHE = {}
_LIST_CACHE_LOCK = threading.Lock()

# In-flight set for background CPU-model detection: at most one detection thread per instance at a time. CPU 型号后台检测的在途集合：同一台实例同时只跑一个检测线程。
_CPU_FETCH_IN_FLIGHT = set()
_CPU_FETCH_LOCK = threading.Lock()
# Reused two-worker pool for raw instance/VNIC list parallelism; avoids pool
# thread startup and shutdown on every cached list refresh.
_LIST_POOL = ThreadPoolExecutor(max_workers=2,
                                 thread_name_prefix="instance-list")
# Cap on concurrent CPU-model SSH detections (round 7): each detection
# is a Paramiko SSH handshake (crypto-heavy); without a cap, a list
# with N uncached instances fires N handshakes at once, right on top
# of the menu-click burst. At most 2 run at once; the rest wait.
# CPU 型号后台检测的并发上限（第 7 轮）：每次检测都是一次 Paramiko
# SSH 握手（密码学开销大）；不设上限时，N 台未缓存实例会同时起 N 个
# 握手，正好叠在点菜单的突发上。同时最多跑 2 个，其余排队等。
_CPU_FETCH_SEMAPHORE = threading.Semaphore(2)
# Cooldown between detection attempts for one instance (seconds):
# a failed attempt (host unreachable, guard key missing, SSH refused)
# used to be retried on every list call (every 30 s cache expiry),
# stacking SSH attempts onto every menu switch. Now an instance is
# not re-attempted within 60 s of its last attempt. A cached model
# still skips detection entirely (checked before this).
# 同一台实例两次检测尝试之间的冷却（秒）：失败的尝试以前每次列表
# 刷新（每 30 秒缓存过期）都会重试，SSH 握手叠在每次切菜单上；
# 现在 60 秒内不重复尝试。已有缓存型号的仍直接跳过（先检查）。
_CPU_FETCH_COOLDOWN_SECONDS = 60
_CPU_FETCH_LAST_ATTEMPT = {}


def _refresh_cpu_models_background(instances, ips, cpu_models,
                                   os_versions=None):
    """列表返回后，后台检测未缓存 CPU 型号的运行中实例（不阻塞列表）。

    instances 与 ips 一一对应；只有 RUNNING、有公网 IP、无缓存、
    且不在检测中、且不在 60 秒冷却期内的实例才起线程。检测结果写进
    缓存文件，下次列表（缓存过期或手动刷新后）即可显示。
    并发检测最多 2 个（信号量），其余线程排队等，不会同时起 N 个
    SSH 握手冲 CPU。
    """
    now = time.monotonic()
    for inst, ip in zip(instances, ips):
        instance_id = inst.get("id")
        if not instance_id or not ip:
            continue
        if (inst.get("lifecycle-state") or "") != "RUNNING":
            continue
        need_cpu = not (cpu_models or {}).get(
            instance_id, {}).get("model")
        need_os = not (os_versions or {}).get(
            instance_id, {}).get("version")
        if not need_cpu and not need_os:
            continue
        with _CPU_FETCH_LOCK:
            if instance_id in _CPU_FETCH_IN_FLIGHT:
                continue
            last = _CPU_FETCH_LAST_ATTEMPT.get(instance_id)
            if (last is not None
                    and now - last < _CPU_FETCH_COOLDOWN_SECONDS):
                continue
            _CPU_FETCH_IN_FLIGHT.add(instance_id)
            _CPU_FETCH_LAST_ATTEMPT[instance_id] = now

        def _worker(ocid=instance_id, public_ip=ip,
                    need_cpu=need_cpu, need_os=need_os):
            with _CPU_FETCH_SEMAPHORE:
                try:
                    host = host_for_ip(public_ip, ocid)
                    if need_cpu:
                        get_cpu_model(ocid, host, run_remote_command)
                    if need_os:
                        # OS 与 CPU 同一缓存体系：详情/卡片/机器人
                        # 读同一份 os_versions.json，三处一致。
                        get_os_version(ocid, host, run_remote_command)
                finally:
                    with _CPU_FETCH_LOCK:
                        _CPU_FETCH_IN_FLIGHT.discard(ocid)

        threading.Thread(target=_worker, daemon=True).start()


_DETAIL_FETCH_IN_FLIGHT = set()
_DETAIL_FETCH_LAST_ATTEMPT = {}


def _refresh_detail_background(instance_id, public_ip, need_cpu, need_os):
    """详情页后台补检测 CPU/OS（不阻塞详情接口）。

    未记录 SSH 端口的机器探针要逐个试探端口并等超时，同步检测会让
    详情弹窗整页卡在“加载中…”；改后台线程检测写缓存，下次打开显示。
    同一实例 60 秒冷却、同时只跑一份。
    """
    if not instance_id or not public_ip or not (need_cpu or need_os):
        return
    now = time.monotonic()
    with _CPU_FETCH_LOCK:
        if instance_id in _DETAIL_FETCH_IN_FLIGHT:
            return
        last = _DETAIL_FETCH_LAST_ATTEMPT.get(instance_id)
        if last is not None and now - last < _CPU_FETCH_COOLDOWN_SECONDS:
            return
        _DETAIL_FETCH_IN_FLIGHT.add(instance_id)
        _DETAIL_FETCH_LAST_ATTEMPT[instance_id] = now

    def _worker():
        with _CPU_FETCH_SEMAPHORE:
            try:
                host = host_for_ip(public_ip, instance_id)
                if need_cpu:
                    get_cpu_model(instance_id, host, run_remote_command)
                if need_os:
                    get_os_version(instance_id, host, run_remote_command)
            except Exception:  # noqa: BLE001 - 后台检测失败只留缓存缺失
                pass
            finally:
                with _CPU_FETCH_LOCK:
                    _DETAIL_FETCH_IN_FLIGHT.discard(instance_id)

    threading.Thread(target=_worker, daemon=True).start()


def clear_instance_list_cache(profile=None):
    """清实例列表缓存：指定 profile 时只清该账号，否则全清。

    写操作（启停/重启/终止/批量/改名/一键 DD）成功后调用，避免列表显示旧状态；
    单元测试在 setUp 里调用，避免缓存跨测试串数据。
    """
    with _LIST_CACHE_LOCK:
        if profile is None:
            _LIST_CACHE.clear()
        else:
            for key in [k for k in _LIST_CACHE if k[0] == profile]:
                del _LIST_CACHE[key]


class TerminateBody(BaseModel):
    """终止请求体：必须显式确认。

    preserve_boot_volume 默认 False（永久删除引导卷，保持原有行为）；
    传 True 时保留引导卷（前端“删除（保留启动盘）”用）。
    confirm_name 必须等于实例当前显示名（防误点）。
    """

    confirm: bool = False
    confirm_name: str = ""
    preserve_boot_volume: bool = False


class BatchBody(BaseModel):
    """批量操作请求体：terminate 必须 confirm=true 且名称匹配。"""

    action: str
    instance_ids: list = []
    confirm: bool = False
    confirm_names: dict[str, str] = Field(default_factory=dict)


class RenameBody(BaseModel):
    """改名请求体。"""

    name: str


class RootPasswordBody(BaseModel):
    """保存SSH连接密码请求体（卡片密码格填写/修改用）。"""

    root_password: str


class DdBody(BaseModel):
    """一键 DD 请求体：必须 confirm=true 且 confirm_name 等于实例当前名。

    root_password 可空：空时用凭据库里存的当前 root 密码（触发 SSH
    与 DD 后新系统共用同一份）；凭据库里也没有时必须填写，否则 400。
    填了就用填的值（须过 validate_dd_password）。
    """

    confirm: bool = False
    confirm_name: str = ""
    root_password: str = ""


class RestoreBootVolumeBody(BaseModel):
    """引导卷恢复请求体：必须 confirm=true。"""

    backup_id: str = ""
    confirm: bool = False


class CreateInstanceBootBackupBody(BaseModel):
    """实例启动盘备份请求体（详情弹窗的创建备份确认框用）。

    display_name 不传时后端按“<卷名>-backup-YYYYMMDD-HHMM”自动
    生成；type 为 FULL（默认）或 INCREMENTAL。
    """

    display_name: str = None
    type: str = "FULL"


def _notify_chat_id():
    """通知用的 chat_id：Bark 配置里记的 > 白名单第一个用户 ID。"""
    chat_id = load_bark_config().get("chat_id")
    if not chat_id and bot_config.ALLOWED_USER_IDS:
        chat_id = next(iter(bot_config.ALLOWED_USER_IDS))
    return chat_id


def _notify_changeip_prefix_hit(cli, instance_id, old_ip, new_ip,
                                attempts, prefix):
    """撞中目标段时双通道通知（TG + Bark；网页发起的换 IP）。

    只在 prefix hit 时调（调用方已判定 matched 且 prefix 非空）。
    机器人发起的那路不走本路由（机器人直接调 change_public_ip，
    TG 由进度消息原地编辑覆盖、只补 Bark），所以这里发 TG + Bark
    不会与机器人端的消息重复；同一 hit 只调一次。chat_id / token
    拿不到时静默跳过；发送失败绝不影响换 IP 接口的返回。
    """
    try:
        chat_id = _notify_chat_id()
        token = bot_config.TELEGRAM_BOT_TOKEN
        if chat_id is None or not token:
            return False
        try:
            detail = get_instance(cli, instance_id)
            if isinstance(detail, dict):
                detail = detail.get("data") or detail
            inst_name = (detail or {}).get("display-name") or instance_id[-4:]
        except Exception:  # noqa: BLE001 - 查不到实例名就用 id 尾缀
            inst_name = instance_id[-4:]
        try:
            lang = bot_i18n.get_user_lang(chat_id)
        except Exception:  # noqa: BLE001 - 语言偏好读不到就用中文
            lang = "zh"
        title = bot_i18n.t(lang, "changeip.notify_prefix_hit_title",
                           name=inst_name)
        body = bot_i18n.t(lang, "changeip.notify_prefix_hit_body",
                          old=old_ip or "—", new=new_ip or "—",
                          attempts=attempts, prefix=prefix)
        result = notify_dual(token, chat_id, title, body)
        return bool(result.get("telegram") or result.get("bark"))
    except Exception:  # noqa: BLE001 - 通知绝不拖垮换 IP
        return False


class ChangeIpBody(BaseModel):
    """换 IP 请求体：必须显式确认（旧 IP 立即释放，无法找回）。

    prefix：目标网段（可选），撞段用；max_retries：总尝试次数。
    """

    confirm: bool = False
    prefix: str | None = None
    max_retries: int = Field(default=10, ge=1, le=200)


class ResizeBody(BaseModel):
    """升/降配请求体：目标规格 + 显式确认（改规格时实例会重启）。"""

    ocpus: int
    memory_gb: int
    confirm: bool = False


def _unwrap_instance(data):
    """get_instance 返回的 JSON 可能包一层 {"data": ...}，这里解包。"""
    if isinstance(data, dict) and "data" in data:
        return data["data"] or {}
    return data or {}


def _safe_public_ip(cli, instance_id):
    """取实例公网 IP，失败时返回 None（不让单台实例的 IP 查询拖垮列表）。"""
    try:
        return get_public_ip(cli, instance_id)
    except OCIError:
        return None


def _detail_extras(cli, compartment_id, instance_id, availability_domain):
    """详情页的附加字段：内网 IP / IPv6 地址列表 / 启动盘信息。

    启动盘信息含大小（GB）、OCID、VPU（vpus-per-gb）、状态
    （lifecycle-state）与挂载状态（attachment-state，供前端启动盘
    弹窗与卡片显示“已附加”）。

    全部尽力而为：任一查询失败（包括 OCI CLI 不可用）时该字段为 None，
    不影响详情主体的返回。IPv6 无地址时为空列表（与“查不到”区分）。
    """
    extras = {"private_ip": None, "ipv6_addresses": None,
              "ipv6_disabled": None,
              "boot_volume_size_gbs": None, "boot_volume_id": None,
              "boot_volume_vpus_per_gb": None, "boot_volume_state": None,
              "boot_volume_attachment_state": None}
    try:
        vnics = list_vnics(cli, instance_id)
        primary = next((v for v in vnics if v.get("is-primary")), None)
        if primary is not None:
            extras["private_ip"] = primary.get("private-ip")
            try:
                ipv6s = list_ipv6_for_vnic(cli, primary["id"])
                extras["ipv6_addresses"] = [v.get("ip-address")
                                            for v in ipv6s]
            except Exception:  # noqa: BLE001 - 附加字段失败不影响详情
                pass
    except Exception:  # noqa: BLE001 - 同上
        pass
    try:
        if availability_domain:
            attachments = list_boot_volume_attachments(
                cli, compartment_id, availability_domain)
            for att in attachments:
                if att.get("instance-id") == instance_id:
                    vol = get_boot_volume(cli, att["boot-volume-id"]) or {}
                    extras["boot_volume_size_gbs"] = vol.get("size-in-gbs")
                    extras["boot_volume_id"] = att.get("boot-volume-id")
                    extras["boot_volume_vpus_per_gb"] = vol.get(
                        "vpus-per-gb")
                    extras["boot_volume_state"] = vol.get("lifecycle-state")
                    extras["boot_volume_attachment_state"] = att.get(
                        "lifecycle-state")
                    break
    except Exception:  # noqa: BLE001 - 同上
        pass
    return extras


def format_instance(inst, public_ip, region, cpu_models=None,
                    os_versions=None):
    """把 list_instances 的条目转成 面板形状（阶段 5 工作包 E）。

    新形状（camelCase 字段）：
    {id, name, publicIp, shape, state, ocpus, memoryInGBs, region,
     timeCreated, cpuModel, osVersion}。ocpus / memoryInGBs 取自 shape-config
    （list_instances 需带 include_shape_config=True，否则为 None）。
    cpuModel 是缓存的 CPU 型号（如 "AMD EPYC 7J13"），未检测时为
    None（列表只读缓存不 SSH，后台检测线程会补上）。osVersion 是缓存
    的系统版本（如 "Debian 13.8"），未检测时为 None（同样只读缓存）。

    过渡期双写旧字段（display-name / lifecycle-state / time-created /
    public-ip），前端已改消费新字段，新字段是契约，旧字段后续可删。
    """
    cfg = inst.get("shape-config") or {}
    state = inst.get("lifecycle-state") or ""
    cpu_entry = (cpu_models or {}).get(inst.get("id")) or {}
    os_entry = (os_versions or {}).get(inst.get("id")) or {}
    return {
        "id": inst.get("id"),
        "name": inst.get("display-name"),
        "publicIp": public_ip,
        "shape": inst.get("shape"),
        "state": state,
        "ocpus": cfg.get("ocpus"),
        "memoryInGBs": cfg.get("memory-in-gbs"),
        "region": region,
        "timeCreated": inst.get("time-created"),
        "cpuModel": cpu_entry.get("model"),
        "cpuModelError": cpu_entry.get("error"),
        "osVersion": os_entry.get("version"),
        # Watchdog auto-install status (card row; read-only status file,
        # no per-card SSH probe). 看门狗自动安装状态（卡片行；只读状态
        # 文件，不为每张卡片同步 SSH 探针）。
        "watchdog": _watchdog_status_labels(
            _watchdog_auto_status(inst.get("id"), public_ip)),
        # SSH 端口号（卡片/详情显示；记录优先，缺失 None 显示未记录）。
        "sshPort": _recorded_ssh_port(inst.get("id")),
        # Old fields (written alongside during the transition). 旧字段（过渡期双写）。
        "display-name": inst.get("display-name"),
        "lifecycle-state": state,
        "time-created": inst.get("time-created"),
        "public-ip": public_ip,
    }


def _recorded_ssh_port(instance_id):
    """凭据记录的 SSH 端口；无记录返回 None（显示未记录/默认）。"""
    try:
        from tgbot.instance_credentials import get_ssh_port
        return get_ssh_port(instance_id)
    except Exception:  # noqa: BLE001 - 读不到按未记录显示
        return None


@router.get("/api/instances")
def list_all(profile: str = Query(default=None),
             region: str = Query(default=None),
             state: str = Query(default="running"),
             refresh: bool = Query(default=False),
             username: str = Depends(get_current_user)):
    """列出该账号指定区域下的实例（面板形状，每项补公网 IP）。

    region 不传时用该 profile 的主区；传了则列该订阅区域的实例。
    state=running（默认）：只含 RUNNING 状态实例。
    state=all：含全部非 TERMINATED 实例（RUNNING/STOPPED/STOPPING 等），
    用于从面板启动已停实例；TERMINATED 的实例始终不含。
    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    """
    show_all = (state or "").lower() == "all"
    try:
        cli, compartment_id = resolve_profile(profile, region)
        profile_name = profile or config.DEFAULT_PROFILE
        cache_key = (profile_name, cli.region,
                     "all" if show_all else "running")
        if not refresh:
            with _LIST_CACHE_LOCK:
                entry = _LIST_CACHE.get(cache_key)
            if entry and time.monotonic() < entry["expires"]:
                payload = dict(entry["payload"])
                payload["instances"] = [
                    {**inst, "watchdog": _watchdog_status_labels(
                        _watchdog_auto_status(inst.get("id"),
                                              inst.get("publicIp"))),
                     "sshPort": _recorded_ssh_port(inst.get("id"))}
                    for inst in entry["payload"].get("instances") or []]
                return payload
        # 实例列表与 VNIC 挂载列表相互独立（都只依赖 compartment），
        # 强制刷新时并行取，省一次网络往返的墙钟（第 2 轮）。两者
        # 都走单飞缓存；任一失败时异常按原样抛给外层 OCIError 处理。
        # 注意：无运行中实例时也会多取一次挂载列表（结果进 30 秒
        # 共享缓存，下次复用），换一次并行省下的墙钟。
        fut_raw = _LIST_POOL.submit(cached_raw_instances,
                                    cli, compartment_id, refresh=refresh)
        fut_att = _LIST_POOL.submit(cached_raw_vnic_attachments,
                                    cli, compartment_id, refresh=refresh)
        raw = slim_instances(fut_raw.result(),
                             include_shape_config=True)
        attachments = fut_att.result()
        filtered = []
        for inst in raw:
            inst_state = inst.get("lifecycle-state") or ""
            if show_all:
                if inst_state == "TERMINATED":
                    continue
            elif inst_state != "RUNNING":
                continue
            filtered.append(inst)
        # 批量取各实例的公网 IP。VNIC 公网 IP 映射走共享缓存
        # （第 7 轮）：命中时 0 次 SDK 调用；缓存路径本身失败
        # （OCI 报错等）时回退到直调 SDK 的旧路径（其内部仍有逐台
        # 回退），列表页不因此报错。挂载列表上面已并行取过，这里
        # 直接复用，不再重复调 cached_raw_vnic_attachments。
        if filtered:
            try:
                ip_map = cached_vnic_public_ips(
                    cli, compartment_id, refresh=refresh)
                ips = attach_public_ips_bulk(
                    cli, filtered, compartment_id,
                    attachments=attachments, ip_map=ip_map)
            except Exception as exc:  # noqa: BLE001 - 回退旧路径
                logger.warning("VNIC 缓存路径失败，回退直调：%s", exc)
                ips = attach_public_ips_bulk(cli, filtered, compartment_id)
        else:
            ips = []
        cpu_models = load_cpu_models()
        os_versions = load_os_versions()
        instances = [format_instance(inst, ip, cli.region, cpu_models,
                                     os_versions)
                     for inst, ip in zip(filtered, ips)]
        _refresh_cpu_models_background(filtered, ips, cpu_models,
                                       os_versions)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    payload = {"ok": True, "profile": profile_name, "region": cli.region,
               "instances": instances}
    with _LIST_CACHE_LOCK:
        _LIST_CACHE[cache_key] = {
            "expires": time.monotonic() + INSTANCE_LIST_CACHE_TTL,
            "payload": payload,
        }
    return payload


@router.post("/api/instances/batch")
def batch(body: BatchBody,
          profile: str = Query(default=None),
          region: str = Query(default=None),
          username: str = Depends(get_current_user),
          _recent: str = Depends(require_recent_auth)):
    """批量操作：action 为 start/stop/restart/terminate 之一。

    terminate 必须 confirm=true，默认永久删除各实例的引导卷。
    返回每台实例的成功/失败汇总。
    """
    if body.action not in ("start", "stop", "restart", "terminate"):
        return error_response(
            f"未知的批量动作：{body.action}"
            "（只支持 start/stop/restart/terminate）",
            status_code=400)
    if not body.instance_ids:
        return error_response("请至少选一台实例", status_code=400)
    if body.action == "terminate" and not body.confirm:
        return error_response("批量删除需要确认：请求体须含 confirm=true",
                              status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        if body.action == "terminate":
            for instance_id in body.instance_ids:
                current = _unwrap_instance(get_instance(cli, instance_id))
                current_name = current.get("display-name") or ""
                if body.confirm_names.get(instance_id, "") != current_name:
                    return error_response(
                        "批量删除：实例名称确认不匹配，请刷新后重试",
                        status_code=400)
        # Call the module-level imported function directly (do not pre-build a dict), so tests can patch it. 直接调模块级导入的函数（不要预建成 dict），测试才能 patch。
        if body.action == "start":
            result = batch_start(cli, body.instance_ids)
        elif body.action == "stop":
            result = batch_stop(cli, body.instance_ids)
        elif body.action == "restart":
            result = batch_restart(cli, body.instance_ids)
        else:
            result = batch_terminate(cli, body.instance_ids)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    clear_cloud_report_cache()
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    if body.action == "terminate":
        # Batch terminate permanently deletes boot volumes by default, so the boot-volume list cache must be cleared too. 批量终止默认永删引导卷，启动盘列表缓存也要清。
        clear_volumes_cache(profile or config.DEFAULT_PROFILE)
        for instance_id in result["succeeded"]:
            delete_cpu_model(instance_id)
            delete_credential(instance_id)
    return {"ok": True, "action": body.action,
            "succeeded": result["succeeded"], "failed": result["failed"]}


@router.get("/api/instances/cpu-models")
def cpu_models(username: str = Depends(get_current_user)):
    """只读 CPU 型号缓存（轻量，不调 OCI）。

    实例页 5 秒后的延迟补拉用这个接口，不再重拉整个实例列表
    （原来带 refresh=1 的全量重拉要再跑一遍 OCI 查询，3–5 秒）。
    返回 {instance_id: model}，无缓存的实例不在其中，前端按
    “未检测”显示。缓存是按实例 OCID 存的全局文件，与账号无关。
    """
    models = load_cpu_models()
    return {"ok": True,
            "cpu_models": {iid: (entry or {}).get("model")
                           for iid, entry in models.items()
                           if (entry or {}).get("model")}}


@router.get("/api/instances/{instance_id}")
def detail(instance_id: str,
           profile: str = Query(default=None),
           region: str = Query(default=None),
           username: str = Depends(get_current_user)):
    """查单个实例详情（含公网 IP、内网 IP、IPv6 列表、启动盘大小）。

    另含 cpu_model 与 os_version：缓存的 CPU 型号与系统版本；无缓存
    时后台 SSH 补检测（不阻塞详情返回），本次为 None。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        data = get_instance(cli, instance_id)
        detail_data = _unwrap_instance(data)
        public_ip = _safe_public_ip(cli, instance_id)
        extras = _detail_extras(cli, compartment_id, instance_id,
                                detail_data.get("availability-domain"))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    cpu_model = cached_cpu_model(instance_id)
    os_version = cached_os_version(instance_id)
    if detail_data.get("lifecycle-state") == "RUNNING" and public_ip:
        # Never probe SSH synchronously here: an unrecorded-port host
        # burns a connect timeout per candidate port and the whole
        # detail modal sits on "loading". Cached values return at
        # once; misses refresh in the background for the next open.
        # 详情接口绝不同步 SSH 探查：未记录端口的机器每个候选端口
        # 都要等连接超时，整页详情会卡在“加载中…”；缓存值立即返回，
        # 缺失的后台补检测，下次打开显示。
        _refresh_detail_background(instance_id, public_ip,
                                   cpu_model is None, os_version is None)
    # ipv6_disabled stays None here (no synchronous SSH probe, see
    # above); the cell renders the cloud addresses without it.
    # ipv6_disabled 在此保持 None（不同步 SSH 探查，见上），
    # 前端按云上地址直接渲染。
    _cpu_err = None if cpu_model else cached_cpu_error(instance_id)
    _cpu_zh, _cpu_en = cpu_error_labels(_cpu_err)
    return {"ok": True, "instance": detail_data, "public_ip": public_ip,
            "cpu_model": cpu_model, "cpu_model_error": _cpu_err,
            "cpu_model_label_zh": _cpu_zh, "cpu_model_label_en": _cpu_en,
            "os_version": os_version,
            "private_ip": extras["private_ip"],
            "ipv6_addresses": extras["ipv6_addresses"],
            "ipv6_disabled": extras.get("ipv6_disabled"),
            "boot_volume_size_gbs": extras["boot_volume_size_gbs"],
            "boot_volume_id": extras["boot_volume_id"],
            "boot_volume_vpus_per_gb": extras["boot_volume_vpus_per_gb"],
            "boot_volume_state": extras["boot_volume_state"],
            "boot_volume_attachment_state":
                extras["boot_volume_attachment_state"]}


@router.get("/api/instances/{instance_id}/password")
def instance_root_password(instance_id: str,
                           username: str = Depends(get_current_user)):
    """查一台实例是否保存了SSH连接密码（只返回布尔，不返明文）。

    2026-11-29 审计（S2）：旧接口直接返回明文密码，任何能调接口的
    会话都能批量拉走全部实例密码；现只返回 has_root_password。
    密码只在创建当次随创建响应返回一次（见 web/routes/create.py），
    之后一律不经网络回显；一键 SSH 与 DD 登录直接读服务端凭据库。
    没存密码时 has_root_password=false（前端显示“未保存”）。
    固定密码 MBOT_FIXED_ROOT_PASSWORD 不在这里返回（只返回按实例
    存的那份）。
    """
    return {"ok": True,
            "has_root_password": bool(get_root_password(instance_id))}


@router.post("/api/instances/{instance_id}/password")
def save_instance_root_password(instance_id: str, body: RootPasswordBody,
                                username: str = Depends(get_current_user)):
    """保存一台实例的SSH连接密码（卡片密码格填写/修改用）。

    写进服务端凭据库（tgbot/instance_credentials.py，文件 0600），
    之后一键 SSH（/api/ssh/connect-instance）与 DD 步骤就能用它直连。
    v2.23.0 之前开机、无存密码的老机器靠这个补密码实现 SSH 救机。
    空密码拒绝。
    """
    password = (body.root_password or "").strip()
    if not password:
        return error_response("密码不能为空", status_code=400)
    try:
        save_credential(instance_id, password)
    except OSError:
        # C-01：异常原文只进服务端日志，不返回给前端（原文可含
        # 凭据库文件路径与系统错误细节）。
        logger.exception("保存实例密码失败：instance_id=%s", instance_id)
        return error_response("保存密码失败，请稍后再试", status_code=500)
    return {"ok": True, "message": "SSH连接密码已保存"}


@router.delete("/api/instances/{instance_id}/password")
def delete_instance_root_password(instance_id: str,
                                  username: str = Depends(get_current_user)):
    """删除一台实例保存的SSH连接密码（卡片密码格删除按钮用）。

    只删服务端凭据库（tgbot/instance_credentials.py，文件 0600，
    Web 与机器人共用同一份）里的条目；VPS 上的 root 密码不动，
    实例本身也不动。删后一键 SSH 与救机不再有密码可用，需重新
    补填（默认仍保存密码：新机开机照旧自动存，只删手动点的这一条）。
    条目本来就不存在时也返回成功（幂等）。
    """
    try:
        delete_credential(instance_id)
    except OSError:
        # C-01：异常原文只进服务端日志，不返回给前端。
        logger.exception("删除实例密码失败：instance_id=%s", instance_id)
        return error_response("删除密码失败，请稍后再试", status_code=500)
    return {"ok": True, "message": "SSH连接密码已删除"}


def _action(instance_id, profile, func, action_name, region=None):
    """启动/停止/重启的公共逻辑。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        func(cli, instance_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    clear_cloud_report_cache()
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    if action_name == "terminate":
        delete_cpu_model(instance_id)
        delete_os_version(instance_id)
        delete_credential(instance_id)
    return {"ok": True, "instance_id": instance_id, "action": action_name}


@router.post("/api/instances/{instance_id}/start")
def start(instance_id: str,
          profile: str = Query(default=None),
          region: str = Query(default=None),
          username: str = Depends(get_current_user)):
    """启动实例。"""
    return _action(instance_id, profile, start_instance, "start",
                   region=region)


@router.post("/api/instances/{instance_id}/stop")
def stop(instance_id: str,
         profile: str = Query(default=None),
         region: str = Query(default=None),
         username: str = Depends(get_current_user)):
    """停止实例。"""
    return _action(instance_id, profile, stop_instance, "stop",
                   region=region)


@router.post("/api/instances/{instance_id}/restart")
def restart(instance_id: str,
            profile: str = Query(default=None),
            region: str = Query(default=None),
            username: str = Depends(get_current_user)):
    """重启实例。"""
    return _action(instance_id, profile, restart_instance, "restart",
                   region=region)


@router.get("/api/instances/{instance_id}/console")
def console(instance_id: str,
            profile: str = Query(default=None),
            region: str = Query(default=None),
            username: str = Depends(get_current_user)):
    """获取串行控制台连接信息（含 ssh 连接命令与指纹）。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        connection = get_serial_console(cli, instance_id,
                                        compartment_id=_compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "instance_id": instance_id, "console": connection}


@router.post("/api/instances/{instance_id}/rename")
def rename(instance_id: str,
           body: RenameBody,
           profile: str = Query(default=None),
           region: str = Query(default=None),
           username: str = Depends(get_current_user)):
    """更改实例显示名（新名字不能为空，见 rename_instance 的校验）。"""
    if not (body.name or "").strip():
        return error_response("新实例名不能为空", status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        detail = rename_instance(cli, instance_id, body.name)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "instance": detail}


@router.post("/api/instances/{instance_id}/dd")
def dd(instance_id: str,
       body: DdBody,
       profile: str = Query(default=None),
       region: str = Query(default=None),
       username: str = Depends(get_current_user)):
    """一键 DD：实例原地重装为 Debian 13（InstallNET），确认只留实例名。

    必须 confirm=true 且 confirm_name 等于实例当前显示名（防误点）；
    2026-12-09 用户定：不再要求 10 分钟内重新认证（require_recent_auth
    已去掉，点“确认 DD”后直接执行）。默认值：Debian 13、密码登录保持开启
    （P0-16：一键默认不提供用户公钥，绝不能关）、IPv6 关闭、加 guard
    公钥、装安全加固；实例 OCID 与公网 IP 保持不变，只清系统盘。
    异步执行：建 dd 任务后立即返回 task_id，进度在任务页看，DD 完成
    与失败走双通道通知（见 web/tasks.py 的 start_instance_dd）。
    受保护实例（面板本机 .160 / 哨兵 .121）返回 403；实例已有进行中
    的 DD / 换 IP 任务时返回 409。
    """
    if not body.confirm:
        return error_response("一键 DD 需要确认：请求体须含 confirm=true",
                              status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        current = get_instance(cli, instance_id)
        detail = (current.get("data") if isinstance(current, dict)
                  and "data" in current else current) or {}
        current_name = detail.get("display-name")
        if body.confirm_name != current_name:
            return error_response(
                "确认名与实例当前名不符，请完整输入实例名再确认",
                status_code=400)
        public_ip = _safe_public_ip(cli, instance_id)
        task_id = start_instance_dd(
            TASKS, cli, instance_id, name=current_name or instance_id,
            public_ip=public_ip,
            lifecycle_state=detail.get("lifecycle-state"),
            shape=detail.get("shape") or "",
            root_password=(body.root_password or None),
            token=bot_config.TELEGRAM_BOT_TOKEN,
            chat_id=_notify_chat_id())
    except ProtectedInstanceError as exc:
        return error_response(str(exc), status_code=403)
    except InstanceTaskConflict as exc:
        return error_response(str(exc), status_code=409)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "task_id": task_id,
            "action": "dd"}


@router.post("/api/instances/{instance_id}/terminate")
def terminate(instance_id: str,
              body: TerminateBody,
              profile: str = Query(default=None),
              region: str = Query(default=None),
              username: str = Depends(get_current_user),
              _reauth: str = Depends(require_recent_auth)):
    """终止实例（必须 confirm=true 且 confirm_name 等于实例当前显示名，
    与一键 DD 同款确认；另要求 10 分钟内重新认证过）。

    默认永久删除引导卷，不留着扣钱；preserve_boot_volume=true 时
    保留引导卷（前端“删除（保留启动盘）”用）：引导卷会变成孤儿盘，
    占用 200GB 免费额度，之后可在启动盘页面删除。
    """
    if not body.confirm:
        return error_response("终止实例需要确认：请求体须含 confirm=true",
                              status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        current = get_instance(cli, instance_id)
        detail = (current.get("data") if isinstance(current, dict)
                  and "data" in current else current) or {}
        current_name = detail.get("display-name")
        if body.confirm_name != current_name:
            return error_response(
                "确认名与实例当前名不符，请完整输入实例名再确认",
                status_code=400)
        # Default preserve_boot_volume=False: terminating permanently deletes the boot volume. 默认 preserve_boot_volume=False：终止时永久删除引导卷。
        terminate_instance(cli, instance_id,
                           preserve_boot_volume=body.preserve_boot_volume)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    # Terminate permanently deletes the boot volume by default (keeping it leaves an orphan volume), so the boot-volume list cache must be cleared too. 终止默认永删引导卷（保留时变孤儿盘），启动盘列表缓存也要清。
    clear_volumes_cache(profile or config.DEFAULT_PROFILE)
    clear_cloud_report_cache()
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    delete_cpu_model(instance_id)
    delete_credential(instance_id)
    return {"ok": True, "instance_id": instance_id, "action": "terminate",
            "preserve_boot_volume": body.preserve_boot_volume}


def _running_change_ip_task(instance_id):
    """返回该实例正在跑的换 IP 任务 ID；同一实例不允许并发换 IP。"""
    for task in TASKS.list():
        if task.get("kind") != "change-ip":
            continue
        if task.get("status") not in ("pending", "running"):
            continue
        haystack = f"{task.get('detail') or ''} {task.get('label') or ''}"
        if instance_id in haystack:
            return task.get("id")
    return None


def _sync_dns_after_change_ip(task_id, old_ip, new_ip):
    """换 IP 成功后同步绑定域名 A 记录到新 IP；失败明确记日志。

    返回 sync_a_records_to_new_ip 的结果 dict；同步失败不回滚换 IP
    （旧 IP 已释放），但结果带 failed 明细，前端据此报错并可调用
    POST /api/instances/{id}/sync-domain-dns 重试。
    """
    try:
        dns_sync = sync_a_records_to_new_ip(old_ip, new_ip)
    except Exception as exc:  # noqa: BLE001 - 明确回报，不静默
        dns_sync = {"status": "failed", "old_ip": old_ip,
                    "new_ip": new_ip, "updated": [],
                    "failed": [{"name": "*", "error": str(exc)}]}
    if dns_sync.get("updated"):
        TASKS.append_log(
            task_id,
            "绑定域名已同步到新 IP："
            + "、".join(dns_sync["updated"]))
    if dns_sync.get("failed"):
        TASKS.append_log(
            task_id,
            "⚠️ 绑定域名同步失败（可重试）："
            + "；".join(f"{f.get('name')}：{f.get('error')}"
                        for f in dns_sync["failed"]))
    return dns_sync


@router.post("/api/instances/{instance_id}/change-ip")
def change_ip(instance_id: str,
              body: ChangeIpBody,
              profile: str = Query(default=None),
              region: str = Query(default=None),
              username: str = Depends(get_current_user)):
    """换公网 IP（必须 confirm=true；不要求重新认证）。

    2026-12-09 用户定：换 IP 免重新认证——换 IP 只是断网换地址、
    可再换回来，不像删机删盘不可逆；面板唯一管理员要顺手。
    批量终止 / 单台终止仍要求 10 分钟内重新认证过
    （require_recent_auth，见 batch / terminate）；一键 DD 自 2026-12-09 起
    不再要求重新认证（只留实例名确认，见 dd）。

    复用 oci/network.py 的 change_public_ip：先建新保留 IP，旧 IP
    是保留 IP 时先解绑回池、绑上新 IP 成功后再删旧对象（绑失败可
    绑回旧 IP），是临时 IP 时只能先删再绑（OCI 不提供临时 IP 解绑）。
    删旧 IP 之前先把旧 IP 的 OCID/地址写进持久任务记录（tasks.json，
    见本路由建的 change-ip 任务）。prefix 给了就按目标网段重试撞段
    （最多 max_retries 次总尝试）；耗尽未命中也不报错，返回最后一次的
    新 IP（matched=False）；old_ip_released 只在旧 IP 对象确实已被
    删掉时才为 True。返回 {old_ip, new_ip, attempts, matched, prefix,
    old_ip_released, task_id}；换 IP 后指向旧 IP 的 DNS/反代需同步更新。
    """
    if not body.confirm:
        return error_response("换 IP 需要确认：请求体须含 confirm=true",
                              status_code=400)
    prefix = (body.prefix or "").strip() or None
    if prefix:
        try:
            # 哑地址只触发前缀本身的格式检查，非法报 400。
            ip_matches_prefix("0.0.0.0", prefix)
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
    running_task = _running_change_ip_task(instance_id)
    if running_task:
        return error_response(
            "这台实例正在更换公网 IP，请等任务结束或先停止该任务。",
            status_code=409)
    # 持久任务记录：删旧 IP 之前，旧 IP 的 OCID/地址先写进这条任务
    # 的日志（tasks.json，任务页可见），供失败回查与手动恢复。
    task_id = TASKS.create(
        "change-ip", detail=f"实例 {instance_id} 换公网 IP",
        label=f"换 IP · {instance_id}")
    TASKS.set_status(task_id, "running")
    stop_event = TASKS.stop_event(task_id)
    # 跨进程取消监听：机器人端点停止时，对方把 cancel_requested 写进
    # 共享文件，这里轮询到后置 stop_event，循环在轮次边界停下
    # （与抢机循环同一机制，见 web/tasks.py 的 _run_grabber）。
    task_store.start_cancel_watcher(TASKS.tasks_file, task_id, stop_event)

    def _record_old_ip(info):
        TASKS.append_log(
            task_id,
            f"换 IP 前旧公网 IP：{info.get('ip_address')}（OCID："
            f"{info.get('public_ip_id')}，{info.get('lifetime')}），"
            "删前已记录")

    try:
        cli, compartment_id = resolve_profile(profile, region)
        old_ip = _safe_public_ip(cli, instance_id)
        # 默认值不传参（保持旧调用形状）；给了 prefix / 改了次数才传。
        change_kwargs = {"on_old_ip_record": _record_old_ip,
                         "stop_event": stop_event}
        if prefix:
            change_kwargs["prefix"] = prefix
        if body.max_retries != 10:
            change_kwargs["max_retries"] = body.max_retries
        result = change_public_ip(cli, compartment_id, instance_id,
                                  **change_kwargs)
    except ValueError as exc:
        record = TASKS.get(task_id)
        if record is None or record.get("status") != "cancelled":
            TASKS.set_status(task_id, "failed")
        TASKS.append_log(task_id, f"换 IP 失败：{exc}")
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        record = TASKS.get(task_id)
        if record is None or record.get("status") != "cancelled":
            TASKS.set_status(task_id, "failed")
        TASKS.append_log(task_id, f"换 IP 失败：{exc}")
        return oci_error_response(exc)
    except RuntimeError as exc:
        record = TASKS.get(task_id)
        if record is None or record.get("status") != "cancelled":
            TASKS.set_status(task_id, "failed")
        TASKS.append_log(task_id, f"换 IP 失败：{exc}")
        return error_response(str(exc), status_code=502)
    if isinstance(result, dict):
        new_ip = result.get("new_ip")
        attempts = result.get("attempts", 1)
        matched = result.get("matched", True)
        old_ip_released = bool(result.get("old_ip_released"))
        old_ip_note = result.get("old_ip_released_note") or ""
    else:  # 旧版/假实现返回字符串时兼容。
        new_ip, attempts, matched = result, 1, True
        old_ip_released, old_ip_note = False, ""
    if isinstance(result, dict) and (result.get("stopped")
                                     or result.get("cancelled")):
        # 停止不是失败：任务标 cancelled，接口返回成功并带 stopped /
        # cancelled，当前 IP 保留、不回滚、不删当前绑定 IP。
        current_ip = result.get("new_ip") or old_ip
        TASKS.append_log(
            task_id,
            f"换 IP 已在轮次之间停止；保留当前 IP {current_ip}，"
            "不回滚旧 IP，也不删除当前绑定 IP。")
        dns_sync = _sync_dns_after_change_ip(
            task_id, old_ip, current_ip)
        TASKS.set_status(task_id, "cancelled")
        TASKS.set_result(task_id, {
            "instance_id": instance_id, "old_ip": old_ip,
            "dns_sync": dns_sync,
            "new_ip": current_ip, "current_ip": current_ip,
            "attempts": attempts, "matched": False,
            "old_ip_released": old_ip_released, "stopped": True,
            "cancelled": True})
        clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
        return {"ok": True, "instance_id": instance_id,
                "task_id": task_id, "stopped": True, "cancelled": True,
                "old_ip": old_ip, "new_ip": current_ip,
                "attempts": attempts, "matched": False,
                "dns_sync": dns_sync,
                "old_ip_released": old_ip_released}
    dns_sync = _sync_dns_after_change_ip(task_id, old_ip, new_ip)
    TASKS.append_log(
        task_id,
        f"换 IP 完成：{old_ip} -> {new_ip}（{attempts} 次尝试，"
        f"命中目标网段：{matched}；旧 IP 已释放：{old_ip_released}"
        + (f"；{old_ip_note}" if old_ip_note else ""))
    TASKS.set_status(task_id, "done")
    TASKS.set_result(task_id, {"instance_id": instance_id,
                               "old_ip": old_ip, "new_ip": new_ip,
                               "attempts": attempts, "matched": matched,
                               "old_ip_released": old_ip_released,
                               "dns_sync": dns_sync,
                               "stopped": False, "cancelled": False})
    if matched and prefix:
        # 撞中目标段：双通道通知（TG + Bark；网页端 toast 由确认流程
        # 发，不在这里重复）。未撞中、失败、停止不发。
        _notify_changeip_prefix_hit(cli, instance_id, old_ip, new_ip,
                                    attempts, prefix)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id,
            "old_ip": old_ip, "new_ip": new_ip,
            "attempts": attempts, "matched": matched,
            "prefix": prefix, "old_ip_released": old_ip_released,
            "dns_sync": dns_sync,
            "stopped": False, "cancelled": False,
            "task_id": task_id}


@router.get("/api/ip-ranges")
def list_ip_ranges(profile: str = Query(default=None),
                   region: str = Query(default=None),
                   username: str = Depends(get_current_user)):
    """Oracle 公网 IP 段清单（换 IP 撞段下拉框用）。

    按请求的 profile/region（或账号的区域）过滤，只返回该区域 tags 含
    "OCI" 的 IPv4 CIDR。区域名运行时传入、从官方清单的 regions 数组里
    动态读，不写死任何区域清单；清单里没有该区域时 segments 为 []，
    前端回落手动输入。返回 {ok, region, segments, source, updated_at}；
    segments 为空或拉取失败也不报错（source 说明情况）。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        region_name = region or getattr(cli, "region", None)
        if not region_name:
            region_name = config.get_region(profile)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    cache_path = os.path.join(config.DATA_DIR, "oci_ip_ranges.json")
    result = get_oci_segments_with_status(cache_path, region_name)
    return {"ok": True, "region": region_name,
            "segments": result["segments"], "source": result["source"],
            "updated_at": result["updated_at"]}


# ================= IPv6 系统内开关（暂时关闭 / 开启） =================
# Cloud assignment is untouched: these endpoints only flip the guest's
# runtime sysctl (or /proc fallback). 云上分配不动：这两个接口只改
# 实例内的运行时 sysctl（或 /proc 回退）。

def _instance_root_password(instance_id):
    """取一台实例的 root 密码：凭据库优先，固定密码兜底。

    密码只在服务端内存里用，绝不返回前端、不记日志。
    """
    password = ""
    try:
        password = get_root_password(instance_id) or ""
    except Exception:
        password = ""
    if not password:
        password = os.environ.get("MBOT_FIXED_ROOT_PASSWORD", "").strip()
    return password


_PINNED_SSH_PORTS = {}


def _ssh_exec_password(host, password, command, timeout=30,
                       key_filename=None, instance_id=None):
    """用 root 密码或密钥 SSH 进实例执行一条命令，返回 (exit_code, stdout, stderr)。

    主机密钥用 web/ssh.py 的 ConfirmingHostKeyPolicy（未知密钥不自动
    信任，抛错让用户先在 Web SSH 里确认指纹；绝不用 AutoAddPolicy）。
    端口顺序统一口径（P1）：实例记录端口（instance_id 给了时查
    凭据库）→ 默认端口（DD / 加固脚本改的端口）→ 22（OCI 默认），
    与一键 SSH（/api/ssh/connect-instance）同款顺序。失败抛
    IPv6ToggleError（原因可直接返回前端，不含堆栈、不含密码）。

    认证顺序：key_filename 给了且文件存在时先试密钥（很多加固过的
    实例只允许密钥登录、禁了密码，如 .35），再试密码。TCP 层失败
    （端口不通）时同端口的另一认证方式也会一样失败，直接换下一端口；
    认证失败（方法不被允许/密码不对）时换下一认证方式再试。
    """
    import paramiko

    from web.ssh import (
        ConfirmingHostKeyPolicy,
        HostKeyChangedError,
        UnknownHostKeyError,
    )
    from oci.dd_init import ssh_ports_to_try

    recorded_port = _PINNED_SSH_PORTS.get(instance_id) if instance_id else None
    if instance_id and recorded_port is None:
        try:
            from tgbot.instance_credentials import get_ssh_port

            recorded_port = get_ssh_port(instance_id)
            if recorded_port:
                _PINNED_SSH_PORTS[instance_id] = recorded_port
        except Exception:  # noqa: BLE001 - 拿不到记录端口走默认顺序
            recorded_port = None
    ports = ssh_ports_to_try(recorded_port)
    from web.security import sanitize_error_text

    attempts = []
    if key_filename and os.path.exists(key_filename):
        attempts.append(("密钥", {"key_filename": key_filename,
                                  "look_for_keys": False,
                                  "allow_agent": False}))
    if password:
        attempts.append(("密码", {"password": password,
                                  "look_for_keys": False,
                                  "allow_agent": False}))
    if not attempts:
        raise IPv6ToggleError("SSH 认证失败：未提供密码或密钥")

    last_error = None
    last_auth_error = None
    auth_failed = False
    for port in ports:
        for label, auth_kwargs in attempts:
            client = paramiko.SSHClient()
            command_sent = False
            try:
                try:
                    from web.ssh import KNOWN_HOSTS_PATH
                    if KNOWN_HOSTS_PATH.exists():
                        client.load_host_keys(str(KNOWN_HOSTS_PATH))
                except Exception:
                    pass
                client.set_missing_host_key_policy(
                    ConfirmingHostKeyPolicy(host, port))
                client.connect(hostname=host, port=port, username="root",
                               timeout=timeout, banner_timeout=timeout,
                               **auth_kwargs)
                try:
                    command_sent = True
                    _stdin, stdout, stderr = client.exec_command(
                        command, timeout=timeout)
                    try:
                        exit_code = stdout.channel.recv_exit_status()
                    except Exception:
                        exit_code = 0
                    out = stdout.read()
                    err = stderr.read()
                    return (exit_code,
                            out.decode("utf-8", errors="replace")
                            if isinstance(out, bytes) else str(out),
                            err.decode("utf-8", errors="replace")
                            if isinstance(err, bytes) else str(err))
                finally:
                    try:
                        client.close()
                    except Exception:
                        pass
            except (UnknownHostKeyError, HostKeyChangedError) as exc:
                raise IPv6ToggleError(
                    f"主机密钥未确认（{sanitize_error_text(str(exc))}），"
                    "请先在 Web SSH 里确认该实例的主机密钥指纹后再试")
            except paramiko.AuthenticationException:
                # 认证失败是真问题（方法不被允许/密码不对），优先于
                # 之后端口的 TCP 失败展示，不让“22 端口不通”掩盖它。
                auth_failed = True
                last_auth_error = f"SSH 认证失败：{label}认证未通过"
                last_error = last_auth_error
            except paramiko.BadHostKeyException as exc:
                # 已存主机密钥变了（辅助机重装/换过主机密钥，如 .35）：
                # paramiko 在认证前就抛，绝不能当成普通连接失败
                # （否则会误导去查 22 端口）。记待确认并明说新指纹，
                # 让用户在面板 Web SSH 里核对确认后再试。
                got_key = exc.args[1] if len(exc.args) > 1 else None
                fingerprint = ""
                if got_key is not None:
                    try:
                        from web.ssh import (
                            _record_pending_host_key,
                            host_key_fingerprint,
                        )
                        fingerprint, _md5 = host_key_fingerprint(got_key)
                        _record_pending_host_key(host, port, got_key)
                    except Exception:
                        fingerprint = ""
                raise IPv6ToggleError(
                    f"主机密钥已变更（{host}:{port}，"
                    f"新指纹 {fingerprint}），请先在面板 Web SSH 里"
                    "核对指纹并确认替换后再试")
            except (paramiko.SSHException, OSError) as exc:
                if command_sent:
                    raise IPv6ToggleError(
                        "SSH 命令已发出但读取结果失败（"
                        f"{sanitize_error_text(str(exc))}），"
                        "为避免重复执行已停止换端口重试")
                last_error = (f"SSH 连接失败："
                              f"{sanitize_error_text(str(exc))}")
                # TCP 层失败：同端口的另一认证方式也会一样失败，
                # 直接换下一端口。
                break
            finally:
                try:
                    client.close()
                except Exception:
                    pass
    if auth_failed:
        raise IPv6ToggleError(last_auth_error or last_error
                              or "SSH 认证失败")
    raise IPv6ToggleError(last_error or "SSH 连接失败")


def _instance_ssh_runner(public_ip, password, key_filename=None,
                         instance_id=None):
    """给 tgbot.ipv6_toggle 用的命令执行器：run_command(cmd) 闭包。

    key_filename / instance_id 只在给了时才传下去（保持旧调用的
    签名兼容，旧 mock 只认 (host, password, command) 时不会炸）。
    instance_id 给了时端口顺序为记录端口 → 默认端口 → 22（P1）。"""

    def _run(command):
        kwargs = {}
        if key_filename:
            kwargs["key_filename"] = key_filename
        if instance_id:
            kwargs["instance_id"] = instance_id
        return _ssh_exec_password(public_ip, password, command, **kwargs)

    return _run


@router.post("/api/instances/{instance_id}/ipv6")
def add_ipv6(instance_id: str,
             profile: str = Query(default=None),
             region: str = Query(default=None),
             username: str = Depends(get_current_user)):
    """给实例主 VNIC 附加一个 IPv6，返回新地址。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        vnic = get_primary_vnic(cli, instance_id)
        created = create_ipv6(cli, vnic["id"]) or {}
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id,
            "ipv6": created.get("ip-address")}


@router.delete("/api/instances/{instance_id}/ipv6")
def delete_all_ipv6(instance_id: str,
                    profile: str = Query(default=None),
                    region: str = Query(default=None),
                    username: str = Depends(get_current_user)):
    """删除实例主 VNIC 的全部 IPv6。

    无 IPv6 时返回 ok + 提示，不报错。本接口一次删全部（与面板“删除 IPv6”按钮语义一致）。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        vnic = get_primary_vnic(cli, instance_id)
        ipv6s = list_ipv6_for_vnic(cli, vnic["id"])
        if not ipv6s:
            return {"ok": True, "instance_id": instance_id, "deleted": [],
                    "message": "该实例没有 IPv6，无需删除"}
        deleted = []
        for entry in ipv6s:
            delete_ipv6(cli, entry["id"])
            deleted.append(entry.get("ip-address"))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "deleted": deleted}


@router.post("/api/instances/{instance_id}/ipv6/disable")
def disable_instance_ipv6(instance_id: str,
                          profile: str = Query(default=None),
                          region: str = Query(default=None),
                          username: str = Depends(get_current_user)):
    """系统内暂时关闭 IPv6（不删云上地址，重启后恢复）。

    SSH 进实例跑运行时 sysctl（all+default disable_ipv6=1，不写
    /etc/sysctl.conf；sysctl 缺失时回退写 /proc，见
    tgbot/ipv6_toggle.py），执行后校验读回 1。云上的 IPv6 分配
    原样保留。没存 root 密码时 400；SSH 连不上时 502 返回原因，
    不透堆栈。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        public_ip = _safe_public_ip(cli, instance_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    if not public_ip:
        return error_response("实例暂无公网 IP，无法直连 SSH",
                              status_code=502)
    password = _instance_root_password(instance_id)
    if not password:
        return error_response("需先保存 root 密码才能直连 SSH",
                              status_code=400)
    try:
        disable_ipv6(_instance_ssh_runner(public_ip, password,
                                          instance_id=instance_id))
    except IPv6ToggleError as exc:
        return error_response(str(exc), status_code=502)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "disabled": True}


@router.post("/api/instances/{instance_id}/ipv6/enable")
def enable_instance_ipv6(instance_id: str,
                         profile: str = Query(default=None),
                         region: str = Query(default=None),
                         username: str = Depends(get_current_user)):
    """系统内开启 IPv6。

    云上无地址时先走 ensure_ipv6_for_instance（与“附加 IPv6”同款：
    查主 VNIC 已有地址直接用，没有则分配一个）；再 SSH 跑运行时
    sysctl（all+default disable_ipv6=0；sysctl 缺失时回退写 /proc），
    轮询等待 global 地址出现后返回地址。超时未出现时 502 如实返回，
    不重启任何发行版的网络服务。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        public_ip = _safe_public_ip(cli, instance_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    if not public_ip:
        return error_response("实例暂无公网 IP，无法直连 SSH",
                              status_code=502)
    password = _instance_root_password(instance_id)
    if not password:
        return error_response("需先保存 root 密码才能直连 SSH",
                              status_code=400)
    report = ensure_ipv6_for_instance(cli, instance_id,
                                      compartment_id=compartment_id)
    if not report.get("ok"):
        return error_response(report.get("error") or "分配 IPv6 失败",
                              status_code=502)
    try:
        address = enable_ipv6(_instance_ssh_runner(public_ip, password,
                                                   instance_id=instance_id))
    except IPv6ToggleError as exc:
        return error_response(str(exc), status_code=502)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "ipv6": address,
            "created": bool(report.get("created"))}


@router.post("/api/instances/{instance_id}/resize")
def resize(instance_id: str,
           body: ResizeBody,
           profile: str = Query(default=None),
           region: str = Query(default=None),
           username: str = Depends(get_current_user)):
    """升/降配 A1.Flex 实例（必须 confirm=true；改规格时实例会重启）。

    只支持 VM.Standard.A1.Flex（E2.1.Micro 是固定规格）；A1 按免费额度
    校验单台上限 4 核/24GB（与创建页同一校验，见
    oci/quota.py 的 check_a1_single_instance_cap）。
    """
    if not body.confirm:
        return error_response("升/降配需要确认：请求体须含 confirm=true",
                              status_code=400)
    if body.ocpus < 1 or body.memory_gb < 1:
        return error_response("OCPU 与内存都必须大于 0", status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        detail_data = _unwrap_instance(get_instance(cli, instance_id))
        shape = detail_data.get("shape") or ""
        if shape == SHAPE_E2_MICRO:
            return error_response(
                "E2.1.Micro 是固定规格（1 核 / 1GB），不支持升/降配",
                status_code=400)
        if shape != SHAPE_A1_FLEX:
            return error_response(
                f"规格 {shape} 不支持升/降配，只支持 A1.Flex",
                status_code=400)
        cap_error = check_a1_single_instance_cap(body.ocpus,
                                                 body.memory_gb)
        if cap_error:
            return error_response(cap_error, status_code=400)
        resize_instance(cli, instance_id, body.ocpus, body.memory_gb)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    # Resizing changes the instance shape, so the A1 quota usage changes too. 改规格会改变实例形状，A1 配额用量也变了。
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id,
            "ocpus": body.ocpus, "memory_gb": body.memory_gb,
            "message": "改规格已提交，实例可能会重启，请稍后查看状态"}


@router.post("/api/instances/{instance_id}/repair")
def repair(instance_id: str,
           profile: str = Query(default=None),
           region: str = Query(default=None),
           username: str = Depends(get_current_user)):
    """尝试修复实例的公网 IP（保守：只检查 + 补缺失的公网 IP 附加）。

    返回修复报告 {state, public_ip, repaired, new_ip, checks}；
    公网 IP 正常时不做任何改动。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        report = repair_instance_ip(cli, compartment_id, instance_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "report": report}


@router.get("/api/instances/{instance_id}/boot-backups")
def boot_backups(instance_id: str,
                 profile: str = Query(default=None),
                 region: str = Query(default=None),
                 include_all: bool = Query(default=False),
                 username: str = Depends(get_current_user)):
    """该实例当前启动盘的备份列表。

    默认只返回 AVAILABLE 备份（引导卷恢复的备份选择用）；
    include_all=true 时返回全部未删除备份（删除历史备份用）。

    返回 {ok, boot_volume_id, backups}；backups 每项是精简字典
    （id / display-name / size-in-gbs / lifecycle-state / time-created）。
    默认模式下 backups 为空时另含 other_available_count（账号里其他
    启动盘的可用备份数，供前端提示用：删盘不会删备份，旧备份还在）。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        attachment = get_boot_volume_attachment(cli, compartment_id,
                                                instance_id)
        if attachment is None:
            return error_response("找不到该实例当前挂载的启动盘",
                                  status_code=400)
        boot_volume_id = attachment.get("boot-volume-id")
        backups = list_boot_volume_backups(cli, compartment_id,
                                           boot_volume_id=boot_volume_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    if not include_all:
        backups = [b for b in backups
                   if (b.get("lifecycle-state") or "").upper()
                   == "AVAILABLE"]
    result = {"ok": True, "boot_volume_id": boot_volume_id,
              "backups": backups}
    if not include_all and not backups:
        # When the current disk has no usable backup, also count usable backups of other disks in the account (e.g. backups of the old disk from before a swap), so the frontend can explain clearly in the prompt and the user does not think deleting the disk also deleted the backups. A failed lookup counts as 0 and does not affect the main flow. 当前盘没可用备份时，顺便数一下账号里别的盘的可用备份（比如换盘前旧盘的备份），前端在提示里说明白，免得用户以为删盘把备份也删了。查不到就当 0，不影响主流程。
        try:
            all_backups = list_boot_volume_backups(cli, compartment_id)
            result["other_available_count"] = sum(
                1 for b in all_backups
                if (b.get("lifecycle-state") or "").upper() == "AVAILABLE")
        except Exception:  # noqa: BLE001 - 查不到旧备份也不影响主流程
            result["other_available_count"] = 0
    return result


@router.post("/api/instances/{instance_id}/boot-backups")
def create_boot_backup(instance_id: str,
                       body: CreateInstanceBootBackupBody = None,
                       profile: str = Query(default=None),
                       region: str = Query(default=None),
                       username: str = Depends(get_current_user)):
    """给该实例当前启动盘做备份（默认 FULL 全量）。

    body 可带 display_name（不传时后端按“<卷名>-backup-YYYYMMDD-HHMM”
    自动生成）与 type（FULL 或 INCREMENTAL，默认 FULL）。
    付费账号直接创建；免费账号满 5 个时返回 409（不自动删最早备份，
    提示先删除再创建，前端弹出删除历史备份弹窗），响应里带
    full/count/limit；未满直接创建。
    """
    try:
        backup_type = validate_backup_type(
            (body.type if body else None) or "FULL")
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    display_name = (body.display_name if body else None) or None
    try:
        cli, compartment_id = resolve_profile(profile, region)
        prof = profile or config.DEFAULT_PROFILE
        attachment = get_boot_volume_attachment(cli, compartment_id,
                                                instance_id)
        if attachment is None:
            return error_response("找不到该实例当前挂载的启动盘",
                                  status_code=400)
        paid = is_paid_profile(prof)
        count = limit = 0
        if not paid:
            count, limit, full, _oldest = check_backup_quota(
                cli, compartment_id)
            if full:
                return error_response(
                    f"备份已满 {count}/{limit} 个（免费额度），"
                    "请先删除旧备份再创建。",
                    status_code=409,
                    extra={"full": True, "count": count, "limit": limit})
        backup = create_boot_volume_backup(
            cli, attachment.get("boot-volume-id"), display_name,
            backup_type)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    # After a backup is created successfully, start a background thread: once the backup is AVAILABLE, notify via both channels (same as the bot-side creation point; silently skipped when chat_id is unavailable). 备份创建成功后起后台线程：等备份 AVAILABLE 后双通道通知（与机器人端创建点同款；chat_id 拿不到时静默跳过）。
    chat_id = _notify_chat_id()
    if chat_id is not None:
        try:
            detail = get_instance(cli, instance_id)
            if isinstance(detail, dict):
                detail = detail.get("data") or detail
            inst_name = (detail or {}).get("display-name") or instance_id[-4:]
        except Exception:  # noqa: BLE001 - 查不到实例名就用 id 尾缀
            inst_name = instance_id[-4:]
        start_backup_watch(cli, backup["id"], inst_name,
                           backup.get("display-name") or "?",
                           bot_config.TELEGRAM_BOT_TOKEN, chat_id)
    result = {"ok": True, "backup": backup}
    if not paid:
        result["count"] = count + 1
        result["limit"] = limit
    return result


@router.post("/api/instances/{instance_id}/restore-boot-volume")
def restore_boot_volume(instance_id: str,
                        body: RestoreBootVolumeBody,
                        profile: str = Query(default=None),
                        region: str = Query(default=None),
                        username: str = Depends(get_current_user)):
    """用备份替换实例的启动盘（停机换盘，原地恢复）。

    body 必须含 confirm=true 且 backup_id。校验：实例是 RUNNING 或
    STOPPED、备份属于该实例当前启动盘且 AVAILABLE、启动盘额度够放
    新盘。校验通过后起后台任务跑换盘，返回 {ok, task_id}，进度在
    任务页看，完成/失败时双通道通知。同一实例已有换盘任务在跑时
    返回 409。
    """
    if not body.confirm:
        return error_response("请确认恢复（confirm=true）",
                              status_code=400)
    if not (body.backup_id or "").strip():
        return error_response("backup_id 不能为空", status_code=400)
    try:
        cli, compartment_id = resolve_profile(profile, region)
        detail = get_instance(cli, instance_id)
        if isinstance(detail, dict):
            detail = detail.get("data") or detail
        name = (detail or {}).get("display-name") or instance_id[-4:]
        state = ((detail or {}).get("lifecycle-state") or "").upper()
        if state not in ("RUNNING", "STOPPED"):
            return error_response(
                f"实例当前状态是 {state or '未知'}，只有运行中或已停止的"
                "实例才能恢复引导卷", status_code=400)
        attachment = get_boot_volume_attachment(cli, compartment_id,
                                                instance_id)
        if attachment is None:
            return error_response("找不到该实例当前挂载的启动盘",
                                  status_code=400)
        backup = get_boot_volume_backup(cli, body.backup_id.strip())
        if backup.get("boot-volume-id") != attachment.get("boot-volume-id"):
            return error_response("该备份不属于这台实例的启动盘",
                                  status_code=400)
        if (backup.get("lifecycle-state") or "").upper() != "AVAILABLE":
            return error_response(
                f"备份当前状态是 {backup.get('lifecycle-state') or '未知'}，"
                "只有 AVAILABLE 状态的备份才能恢复", status_code=400)
        ok, remaining = check_boot_volume_space(
            cli, compartment_id, backup.get("size-in-gbs") or 0)
        if not ok:
            return error_response(
                f"启动盘额度不足：还剩 {remaining}GB，"
                f"新盘需要 {backup.get('size-in-gbs')}GB。"
                "请先删除不用的启动盘再恢复。", status_code=400)
        notify = {"token": bot_config.TELEGRAM_BOT_TOKEN,
                  "chat_id": _notify_chat_id()}
        task_id = start_bootswap_task(
            TASKS, cli, compartment_id, instance_id, name,
            backup["id"], backup.get("display-name") or "?",
            notify=notify)
    except ValueError as exc:
        message = str(exc)
        if "正在换盘" in message or "正在缩容" in message:
            return error_response(message, status_code=409)
        return error_response(message, status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    # A swap task creates a new boot volume and deletes the old one (the 30s cache heals itself; clear it once at startup). 换盘任务会新建一块启动盘并删旧盘（30 秒缓存自愈，启动时先清一次）。
    clear_volumes_cache(profile or config.DEFAULT_PROFILE)
    clear_quota_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "instance_id": instance_id, "task_id": task_id,
            "message": "引导卷恢复已开始，进度请在任务页查看"}


class WatchdogBody(BaseModel):
    """看门狗开关请求体：enabled=true 开启，false 关闭。"""

    enabled: bool = True


def _watchdog_host(cli, instance_id):
    """看门狗 SSH 主机记录（实例公网 IP + 专用密钥）。

    未配 MBOT_GUARD_SSH_KEY 或实例无公网 IP 时返回 None。
    """
    return host_for_ip(_safe_public_ip(cli, instance_id), instance_id)


@router.get("/api/instances/{instance_id}/watchdog")
def watchdog_status(instance_id: str,
                    profile: str = Query(default=None),
                    region: str = Query(default=None),
                    username: str = Depends(get_current_user)):
    """查一台实例的流量看门狗状态（与机器人菜单 19 同款）。

    返回 {ok, watchdog: {installed, auto, enabled, mode, tripped,
    limited}, label}；SSH 连不上或未配密钥时返回 ok + watchdog=None
    与原因，不报错（前端只展示）。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    public_ip = _safe_public_ip(cli, instance_id)
    record = _watchdog_auto_status(instance_id, public_ip)
    guard_key = {"configured": guard_key_configured(),
                 "label_zh": guard_key_label("zh"),
                 "label_en": guard_key_label("en")}
    host = host_for_ip(public_ip, instance_id)
    if host is None:
        # 未探测分支与探测失败分支统一：label=label_zh，有记录拼
        # 未探测原因+上次状态日期，无记录明确无法探测（不再出现
        # label 与 label_zh 矛盾、或承诺打开详情实时探测）。
        labels = _watchdog_status_labels(record)
        reason_zh = "未配置 SSH 密钥或无公网 IP"
        reason_en = "no SSH key configured or no public IP"
        if record and record.get("state"):
            date = str(record.get("updated_at") or "")[:10]
            since_zh = f"，上次状态（{date}）" if date else ""
            since_en = f", last known ({date})" if date else ""
            label_zh = (f"{labels['label_zh']}（未实时探测：{reason_zh}"
                        f"{since_zh}）")
            label_en = (f"{labels['label_en']} (not probed: {reason_en}"
                        f"{since_en})")
        elif record:
            label_zh = f"{labels['label_zh']}（未实时探测：{reason_zh}）"
            label_en = f"{labels['label_en']} (not probed: {reason_en})"
        else:
            label_zh = f"看门狗：未检测（{reason_zh}，无法实时探测）"
            label_en = (f"Watchdog: not checked ({reason_en}; "
                        "cannot probe)")
        return {"ok": True, "watchdog": None, "can_toggle": False,
                "guard_key": guard_key, "state": labels["state"],
                "error": labels["error"], "probe_error": reason_zh,
                "label": label_zh, "label_zh": label_zh,
                "label_en": label_en}
    try:
        code, out, _err = run_remote_command(host, probe_command())
        if not _watchdog_probe_output_valid(code, out):
            # 空/截断/垃圾输出不可信：按探测失败处理，
            # 不回写覆盖已有记录（原 enabled 不会被打成 failed）。
            raise RemoteCommandError(
                f"探针输出无效（退出码 {code}）")
        status = parse_probe_output(out)
    except Exception as exc:  # noqa: BLE001 - 探测段降级展示，不 500
        if not isinstance(exc, RemoteCommandError):
            logger.warning("看门狗探测异常：%s", instance_id,
                           exc_info=True)
        # 失败回写 last_probe_error 供卡片提示（不动 state）；
        # 回写失败只打日志，不影响本次展示。
        try:
            _record_watchdog_probe_failure(instance_id, public_ip,
                                           error=str(exc))
        except Exception:  # noqa: BLE001 - 回写失败不影响展示
            logger.warning("看门狗探测失败回写失败：%s", instance_id,
                           exc_info=True)
        labels = _watchdog_status_labels(record)
        if record and record.get("state"):
            # 探不到时显示上次状态 + 状态日期 + 明确原因，不误报未检测。
            date = str(record.get("updated_at") or "")[:10]
            since_zh = f"上次状态（{date}），" if date else "上次状态，"
            since_en = f"last known ({date}), " if date else "last known, "
            label_zh = (f"{labels['label_zh']}（{since_zh}"
                        f"本次探测失败：{exc}）")
            label_en = (f"{labels['label_en']} ({since_en}"
                        f"probe failed: {exc})")
        elif record:
            # 有记录无 state（未知状态）：保留未知标签拼失败原因，
            # 不拼成「无自动安装记录…本次探测失败」自相矛盾。
            label_zh = f"{labels['label_zh']}（本次探测失败：{exc}）"
            label_en = f"{labels['label_en']} (probe failed: {exc})"
        else:
            label_zh = f"看门狗：未知（{exc}）"
            label_en = f"Watchdog: unknown ({exc})"
        return {"ok": True, "watchdog": None, "can_toggle": True,
                "guard_key": guard_key, "state": labels["state"],
                "error": labels["error"], "probe_error": str(exc),
                "label": label_zh,
                "label_zh": label_zh, "label_en": label_en}
    # 实时探测成功即回写记录：存量机器（如主出口）无自动安装记录时，
    # 卡片/详情下次直接显示真实状态，不再长期“未检测”。
    # state 按探针细粒度回写（未安装/篡改/熔断/限速不压扁），
    # 保留原 action；回写后用新记录重算 labels，详情与卡片一致。
    probe_state = _watchdog_probe_record_state(status)
    new_record = record
    skipped = False
    try:
        # CAS 回写：探测期间状态已被更新/installing 中则跳过，
        # 不回滚新状态；无变化时 record_status 不落盘。
        result = _record_watchdog_status(
            probe_state,
            instance_id, public_ip,
            error=_watchdog_probe_record_error(probe_state),
            action=(record or {}).get("action"),
            expected_updated_at=(record or {}).get("updated_at"),
            probe_writeback=True)
        if result is None:
            skipped = True
            new_record = _watchdog_auto_status(instance_id,
                                               public_ip) or record
        else:
            new_record = result
    except Exception:  # noqa: BLE001 - 回写失败不影响本次展示
        logger.warning("看门狗探测回写失败：%s", instance_id,
                       exc_info=True)
    if skipped:
        # 详情与卡片一致显示最新记录，探针原始结果仍在 watchdog 字段。
        labels = _watchdog_status_labels(new_record)
        label_zh = (f"{labels['label_zh']}"
                    "（实时探测完成，但状态已被更新，未回写）")
        label_en = (f"{labels['label_en']} (probed, but state changed "
                    "meanwhile; not written back)")
        return {"ok": True, "watchdog": status, "can_toggle": True,
                "guard_key": guard_key, **labels, "label": label_zh,
                "label_zh": label_zh, "label_en": label_en}
    labels = _watchdog_status_labels(new_record, status)
    return {"ok": True, "watchdog": status, "can_toggle": True,
            "guard_key": guard_key, **labels,
            "label": labels["label_zh"]}


@router.post("/api/instances/{instance_id}/cpu-model")
def refresh_cpu_model(instance_id: str,
                      profile: str = Query(default=None),
                      region: str = Query(default=None),
                      username: str = Depends(get_current_user)):
    """强制重新检测一台实例的 CPU 型号（详情弹窗“重新检测”按钮用）。

    返回 {ok, cpu_model, message}；SSH 失败时 cpu_model 为 None
    并附原因（不报错，前端只展示）。检测成功后清列表缓存，
    下次打开列表即显示新型号。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    host = _watchdog_host(cli, instance_id)
    if host is None:
        return {"ok": True, "cpu_model": None,
                "message": "该实例无公网 IP 或未配置 SSH 密钥，无法检测"}
    model = get_cpu_model(instance_id, host, run_remote_command,
                          force=True)
    if model is None:
        _err = cached_cpu_error(instance_id) or "SSH 连不上该实例"
        return {"ok": True, "cpu_model": None, "cpu_model_error": _err,
                "message": f"CPU 型号检测失败：{_err}"}
    clear_instance_list_cache(profile or config.DEFAULT_PROFILE)
    return {"ok": True, "cpu_model": model,
            "message": f"CPU 型号：{model}"}


@router.post("/api/instances/{instance_id}/watchdog")
def watchdog_toggle(instance_id: str,
                    body: WatchdogBody,
                    profile: str = Query(default=None),
                    region: str = Query(default=None),
                    username: str = Depends(get_current_user)):
    """开关一台实例的流量看门狗（与机器人菜单 19 同款逻辑）。

    enabled=true：安装并开启（传脚本 + 写 Bark 配置 + 挂 cron +
    测试推送）；false：摘 cron + 解除熔断/限速。安装可能耗时几分钟
    （新机要装 vnstat），前端请显示等待提示。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    host = _watchdog_host(cli, instance_id)
    if host is None:
        return error_response("该实例无公网 IP 或未配置 SSH 密钥",
                              status_code=400)
    try:
        if body.enabled:
            result = install_watchdog(host, load_bark_config(),
                                      run_remote_command, put_remote_file,
                                      guard_ensure_vnstat_command())
        else:
            result = disable_watchdog(host, run_remote_command)
    except WatchdogError as exc:
        return error_response(str(exc), status_code=400)
    except RemoteCommandError as exc:
        return error_response(str(exc), status_code=502)
    messages = {
        "installed": "看门狗已安装并开启",
        "upgraded": "看门狗已升级到自动识别端口版并开启",
        "enabled": "看门狗已重新开启",
        "already": "看门狗已经是开启状态",
        "repaired": "看门狗已修复并开启（定时任务/脚本已恢复）",
        "disabled": "看门狗已关闭（cron 已摘，熔断/限速已解除）",
        "already_off": "看门狗已经是关闭状态",
    }
    _record_watchdog_status(
        "enabled" if body.enabled else "disabled", instance_id,
        _safe_public_ip(cli, instance_id), action=result.get("action"))
    message = messages.get(result.get("action"), "操作完成")
    if result.get("action") in ("installed", "upgraded", "enabled") \
            and not result.get("test_ok"):
        message += "（测试推送没发出去，请检查 Bark 配置）"
    return {"ok": True, "instance_id": instance_id,
            "action": result.get("action"), "message": message}


class SshPortBody(BaseModel):
    """设置实例 SSH 端口请求体（自定义端口存量机器补记）。"""

    ssh_port: int


@router.get("/api/instances/{instance_id}/ssh-port")
def get_instance_ssh_port(instance_id: str,
                          username: str = Depends(get_current_user)):
    """查一台实例记录的 SSH 端口；未记录返回 ssh_port=None。"""
    from tgbot.instance_credentials import get_ssh_port
    return {"ok": True, "ssh_port": get_ssh_port(instance_id)}


@router.post("/api/instances/{instance_id}/ssh-port")
def set_instance_ssh_port(instance_id: str, body: SshPortBody,
                          username: str = Depends(get_current_user)):
    """设置一台实例的 SSH 端口记录（详情/卡片入口）。

    每位用户改的自定义端口只存自己的凭据记录，巡检/看门狗/CPU
    检测按记录端口优先试探；不盲扫端口段。
    """
    from tgbot.instance_credentials import update_credential_ssh_port
    if not 1 <= body.ssh_port <= 65535:
        return error_response("SSH 端口必须是 1–65535 的整数",
                              status_code=400)
    if not update_credential_ssh_port(instance_id, body.ssh_port):
        return error_response("保存 SSH 端口失败", status_code=500)
    _PINNED_SSH_PORTS[instance_id] = body.ssh_port
    return {"ok": True, "ssh_port": body.ssh_port,
            "message": f"SSH 端口已记录：{body.ssh_port}"}


@router.post("/api/instances/{instance_id}/fix-network")
def fix_instance_network(instance_id: str,
                         profile: str = Query(default=None),
                         region: str = Query(default=None),
                         username: str = Depends(get_current_user)):
    """一键修 inet dhcp + inet6 static 网络冲突（详情按钮）。

    改前备份 interfaces，把 inet6 static 改 inet6 auto（通畅优先
    不保静态），重启 networking 并拉起 dhcpcd；改后复查探针。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    host = _watchdog_host(cli, instance_id)
    if host is None:
        return error_response("该实例无公网 IP 或未配置 SSH 密钥",
                              status_code=400)
    try:
        code, out, err = run_remote_command(
            host, fix_network_conflict_command(), timeout=120)
    except RemoteCommandError as exc:
        return error_response(str(exc), status_code=502)
    if code != 0:
        return error_response(
            f"修复网络配置失败：{(err or out or '').strip()[-200:]}",
            status_code=502)
    return {"ok": True, "message": "网络配置已修复（inet6 auto，"
            "原配置已备份），dhcpcd 将常驻续租"}
