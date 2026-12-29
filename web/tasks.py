#!/usr/bin/env python3
"""后台任务注册表（Web 面板用，线程安全）。

思路与 tgbot/services.py 的 TaskRegistry 一致：抢机等长任务在 daemon
线程里跑，进度通过日志列表跟踪，取消是协作式的（任务循环定期检查
stop_event，Grabber 已支持）。

任务字典字段：id / kind / status / detail / logs / result /
created_at / stop_event。
status：pending / running / done / failed / cancelled。
对外返回的任务视图不含 stop_event（不可 JSON 序列化）。

持久化：任务记录（不含 stop_event）保存到 DATA_DIR/tasks.json；
服务重启时，带抢机规格（grab_spec）的抢机任务按规格恢复重跑，
其余还在跑的任务标记为 cancelled（进程已死，线程不可能还在跑）。
"""

import fcntl
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from oci.boot_swap import BootSwapError, swap_boot_volume

try:
    # Boot-volume shrink backend (delivered by a parallel task): import
    # it when present; until it lands, keep placeholders so the web
    # layer still loads and its tests can run (the runner refuses
    # to start when shrink_boot_volume is None, see _run_bootshrink).
    # 启动盘缩容后端（并行任务交付）：有就导入；没到货时先占位，
    # Web 层照常加载、测试照常跑（shrink_boot_volume 为 None 时
    # _run_bootshrink 拒绝启动，见该函数）。
    from oci.boot_shrink import BootShrinkError, shrink_boot_volume
except ImportError:  # pragma: no cover - 后端模块未就绪时的占位分支
    class BootShrinkError(Exception):
        """占位异常：oci.boot_shrink 未就绪时用，真实实现见该模块。

        属性与真实版一致（rolled_back / old_boot_volume_id /
        new_boot_volume_id / stage），调用方按同款处理。
        """

        def __init__(self, message, rolled_back=False,
                     old_boot_volume_id=None, new_boot_volume_id=None,
                     stage=None):
            super().__init__(message)
            self.rolled_back = rolled_back
            self.old_boot_volume_id = old_boot_volume_id
            self.new_boot_volume_id = new_boot_volume_id
            self.stage = stage

    shrink_boot_volume = None
from oci.client import OCIClient, QuotaExceededError
from oci.images import resolve_region_image_id
from oci.dd_init import (DD_DISABLED_MESSAGE, DD_ENABLED, DD_SSH_PORT,
                         dedupe_ssh_public_keys, is_protected_dd_target,
                         normalize_ssh_port, protected_dd_configured,
                         ssh_public_key_identity,
                         start_dd_trigger_and_init, validate_dd_password,
                         validate_ssh_public_key)
from oci.grabber import GrabCancelledError, Grabber
from oci.network import get_instance_ipv6, get_public_ip, wait_for_public_ip
from tgbot import config as bot_config
from tgbot import task_store
from tgbot.bark import load_bark_config
from tgbot.billing import FREE_SHAPES
from tgbot.cpu_policy import (combined_boot_keys, cpu_filter_applies,
                              get_allowed_cpu_models, get_guard_public_key,
                              make_cpu_check_hook)
from tgbot.handlers_client import run_remote_command
from tgbot.instance_credentials import (delete_pending_credential,
                                       get_ssh_port,
                                       resolve_root_password,
                                       save_credential,
                                       update_credential_ip,
                                       update_credential_ssh_port)
from tgbot.os_version import delete_os_version
from tgbot.watchdog_auto import schedule_auto_install as _schedule_watchdog_auto
from tgbot.notify import (
    fmt_notify_outcome,
    fmt_paid_instance_alert,
    notify_boot_success,
    notify_dd_done,
    notify_dual,
    start_ip_followup,
)
from web import config
from web.routes.cloudreport import clear_cloud_report_cache
from web.routes.quota import clear_quota_cache
from web.security import atomic_write_json

try:
    # APScheduler: cron scheduling for grabber plans (an explicit dependency in requirements.txt; when not installed, plans can still be added/edited/removed, but the scheduler cannot start and validate_cron reports the error explicitly). APScheduler：抢机计划的 cron 调度（requirements.txt 里有显式依赖；未安装时计划仍可增删改，但调度器无法启动，validate_cron 会明确报错）。
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
except ImportError:  # pragma: no cover - 依赖缺失时的降级分支
    BackgroundScheduler = None
    CronTrigger = None

# ================= 抢机计划配置区（改这里） =================
# Full parameters the Grabber needs when a grabber plan fires; the plan itself only stores cron / shape / ocpus / memory_gb / enabled (see GrabberPlanRegistry), and the remaining fields (availability domain / image / subnet / instance name / SSH public key file) prefer the plan's optional fields, falling back to the defaults below. 抢机计划触发时 Grabber 需要的完整参数；计划本身只存 cron / shape / ocpus / memory_gb / enabled（见 GrabberPlanRegistry），其余字段（可用域 / 镜像 / 子网 / 实例名 / SSH 公钥文件）优先取计划里的可选字段，缺了就用下面这些默认值。
# At deploy time fill the real values via env vars (MBOT_PLAN_AD / MBOT_PLAN_IMAGE_ID / MBOT_PLAN_SUBNET_ID / MBOT_PLAN_SSH_KEYS_FILE); do not edit the code. 部署时用环境变量填真实值（MBOT_PLAN_AD / MBOT_PLAN_IMAGE_ID / MBOT_PLAN_SUBNET_ID / MBOT_PLAN_SSH_KEYS_FILE），不改代码。
PLAN_DEFAULTS = {
    # Availability domain (e.g. "xxxx:AP-SINGAPORE-1-AD-1"; see the instance details in the OCI console). 可用域（如 "xxxx:AP-SINGAPORE-1-AD-1"，OCI 控制台实例详情里看）。
    "availability_domain": os.environ.get(
        "MBOT_PLAN_AD", "xxxx:AP-SINGAPORE-1-AD-1"),
    # System image OCID (lookup method in the IMAGE_IDS comment in web/config.py). 系统镜像 OCID（查法见 web/config.py 的 IMAGE_IDS 注释）。
    "image_id": os.environ.get(
        "MBOT_PLAN_IMAGE_ID", "ocid1.image.oc1..xxxxxxxx"),
    # Subnet OCID (see VCN in the OCI console). 子网 OCID（OCI 控制台 VCN 里看）。
    "subnet_id": os.environ.get(
        "MBOT_PLAN_SUBNET_ID", "ocid1.subnet.oc1..xxxxxxxx"),
    # Instance display name (used with the plan id suffix when the plan has no display_name). 实例显示名（计划里没填 display_name 时用它 + 计划 id 后缀）。
    "display_name": "plan-grab",
    # SSH public key file path (source of the instance's authorized_keys content). SSH 公钥文件路径（实例的 authorized_keys 内容来源）。
    "ssh_keys_file": os.environ.get(
        "MBOT_PLAN_SSH_KEYS_FILE", "/path/to/keys.pub"),
    # Target CPU (E2 grabbing filters for 7J13; None for A1 means keep whatever is grabbed). 目标 CPU（E2 抢机筛 7J13 用；A1 填 None 表示抢到就留）。
    "target_cpu": None,
}
# Allowed grab shapes (used by plan validation). 允许的抢机形状（计划校验用）。
PLAN_SHAPES = ("VM.Standard.E2.1.Micro", "VM.Standard.A1.Flex")
# A1.Flex free-tier cap (used by plan validation: ocpus 1-4, memory 1-24 GB). A1.Flex 免费额度上限（计划校验用：ocpus 1-4，内存 1-24GB）。
PLAN_MAX_OCPUS = 4
PLAN_MAX_MEMORY_GB = 24
# The scheduler re-syncs plans from the file every this many seconds (the Telegram bot and the web panel share grabber_plans.json; after the bot changes a plan, the panel scheduler picks it up within 1 minute via this sync, no panel restart needed). 调度器每隔这么多秒重新从文件同步一次计划（Telegram 机器人与 Web 面板共用 grabber_plans.json，机器人侧改了计划后，面板调度器靠这次同步在 1 分钟内跟上，不用重启面板）。
PLAN_SYNC_INTERVAL_SECONDS = 60
# =====================================================

logger = logging.getLogger(__name__)


# ---------------- grab_spec HMAC 验签（S3，2026-11-29 审计） ----------------
# tasks.json 里的 grab_spec 是重启后恢复抢机的唯一依据：它含 root 密码、
# 镜像/子网 OCID 与抢机参数，任何能写 tasks.json 的一方改了它，面板
# 重启后就会按篡改后的规格建机。所以写盘时 HMAC-SHA256 签名，启动/
# 恢复时验签，验签失败拒绝执行并记告警日志，绝不静默执行。
# L1（2026-11-30 审计修补）：本模块不再维护本地实现，直接复用
# tgbot.task_store 的 sign_grab_spec / verify_grab_spec（同一份
# 密钥文件 DATA_DIR/.grab_spec_key，0600）；密钥写失败时抛错，
# 不再退回进程内临时密钥（旧行为会让当次签出的规格重启后验签失败，
# 且两边可能用不同密钥互相验不过）。_grab_spec_key 保留为
# task_store._load_signing_key 的别名（计划签名与旧测试仍用它）。
from tgbot.task_store import (
    _load_signing_key as _grab_spec_key,
    sign_grab_spec,
    verify_grab_spec,
)
_GRAB_SPEC_KEY_FILE = ".grab_spec_key"


# ---------------- grabber_plans.json HMAC 签名（M9，2026-11-30 审计） ----------------
# grabber_plans.json 是调度器建机的依据：能写它的一方改了 shape /
# ocpus / subnet，调度器就会按篡改后的规格建机。所以与 tasks.json
# 的 grab_spec 同款：写盘时 HMAC-SHA256 签名，加载/触发时验签，
# 缺失或篡改拒绝执行并记告警。
# 签名密钥：复用 tasks.json 的 _grab_spec_key 机制（同一份
# DATA_DIR/.grab_spec_key 文件，0600），理由：计划文件与任务文件
# 同属一个信任域（同一 DATA_DIR、同一批读写进程，Bot 与 Web 共用
# 同一份 PLANS 与同一密钥文件），单密钥少一份要管的密钥材料；
# 一旦泄露，两边同属“能写 DATA_DIR 的攻击者已得手”的情形，独立
# 密钥并不能多挡一层。
_PLAN_FILE_VERSION = 1
_PLAN_SIGNATURE_FIELD = "signature"
# 无签名旧文件的迁移（L1，v2.29.2 收紧）：只有文件 mtime 早于
# HMAC 签名功能上线时间（M9，2026-11-30 审计，2026-11-30 00:00 UTC）
# 的裸 list 才算“签名功能上线前写下的合法旧文件”，首次加载时只
# 告警一次并自动重签后继续用；上线之后才出现的裸 list 一律按
# tampered 拒绝——否则能写该文件的一方把信封改写成裸 list 就能让
# 篡改的计划被信任并重新签上名（降级绕过）。注意 mtime 可被写文件
# 方伪造（touch），这道门只防“改写成裸 list 即自动信任”的无条件
# 降级，不替代签名本身；真正的安全边界仍是 HMAC 签名 + 触发时
# _validate_plan_runtime 的 shape/范围/OCID 前缀/ssh_keys_file 重校验。
_LEGACY_PLANS_WARNED = False
# HMAC 签名功能（M9）上线时刻：2026-11-30 00:00（用户时区 CST，
# 即 2026-11-29 16:00 UTC）。审计日期按用户时区记；用 UTC 午夜会
# 把上线当天 CST 白天写下的旧文件也算成“上线后”，切分错误。
_PLAN_SIGNING_CUTOFF = 1795968000


def _plans_signature(plans):
    """算一份计划列表的签名（规范 JSON：排序 key、紧凑分隔符）。"""
    canonical = json.dumps(plans, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
    return hmac.new(_grab_spec_key(), canonical.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _sign_plans_envelope(plans):
    """把计划列表包成带签名的信封：{version, plans, signature}。"""
    return {"version": _PLAN_FILE_VERSION,
            "plans": list(plans),
            _PLAN_SIGNATURE_FIELD: _plans_signature(plans)}


def verify_plans_envelope(data):
    """验一个计划文件信封的签名：通过返回 True，否则 False。"""
    if not isinstance(data, dict):
        return False
    if data.get("version") != _PLAN_FILE_VERSION:
        return False
    plans = data.get("plans")
    if not isinstance(plans, list):
        return False
    signature = data.get(_PLAN_SIGNATURE_FIELD)
    if not isinstance(signature, str) or not signature:
        return False
    return hmac.compare_digest(signature, _plans_signature(plans))


# 抢机计划 ssh_keys_file 的敏感目录前缀（解析后的绝对路径命中即拒绝）。
_PLAN_SSH_KEYS_SENSITIVE_PREFIXES = ("/etc/", "/proc/", "/sys/",
                                     "/dev/", "/boot/")
# 有效 SSH 公钥首行的前缀（ssh-keygen / OCI 接受的公钥格式）。
_PLAN_SSH_KEY_LINE_PREFIXES = ("ssh-rsa ", "ssh-ed25519 ", "ssh-ecdsa ",
                               "ecdsa-sha2-", "sk-ssh-ed25519 ",
                               "sk-ecdsa-sha2-")


def _validate_plan_ssh_keys_file(path, *, require_exists=True):
    """校验抢机计划的 ssh_keys_file（M9）。

    触发时 require_exists=True：必须是已存在的 .pub 文件、不在
    系统敏感目录（/etc、/proc、/sys、/dev、/boot、任意 .oci 目录），
    且首行是有效 SSH 公钥——防计划文件被改成指向敏感文件，让
    Grabber 把文件内容当 authorized_keys 写进新实例（外泄）。
    add() 时 require_exists=False：只校验路径形态与敏感目录，
    存在性留给触发时校验（密钥文件可能在计划创建后才配好）。
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("抢机计划的 ssh_keys_file 不能为空")
    path = path.strip()
    if not path.endswith(".pub"):
        raise ValueError(
            "抢机计划的 ssh_keys_file 必须是 .pub 公钥文件路径：%r"
            % path)
    resolved = os.path.realpath(path)
    if "/.oci/" in resolved or resolved.endswith("/.oci"):
        raise ValueError(
            "抢机计划的 ssh_keys_file 不能指向 OCI 配置目录下的文件：%r"
            % path)
    for prefix in _PLAN_SSH_KEYS_SENSITIVE_PREFIXES:
        if resolved == prefix.rstrip("/") or resolved.startswith(prefix):
            raise ValueError(
                "抢机计划的 ssh_keys_file 不在允许的路径下：%r" % path)
    if not require_exists:
        return
    if not os.path.isfile(resolved):
        raise ValueError(
            "抢机计划的 ssh_keys_file 不存在或不是文件：%r" % path)
    if os.path.getsize(resolved) > 64 * 1024:
        raise ValueError(
            "抢机计划的 ssh_keys_file 过大（超过 64KB）：%r" % path)
    try:
        with open(resolved, "r", encoding="utf-8",
                  errors="ignore") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        raise ValueError(
            "抢机计划的 ssh_keys_file 无法读取：%r" % path) from exc
    # C-16（v2.31.2）：逐行校验——以前只检查首行，第二行起的恶意内容
    # 可混进 authorized_keys（再由 add_ssh_keys 拼进 shell 命令）。
    # 空行跳过；每行都必须是严格格式的 SSH 公钥（见
    # oci.dd_init.validate_ssh_public_key，与 add_ssh_keys 同款校验）。
    if not any(line.strip() for line in lines):
        raise ValueError(
            "抢机计划的 ssh_keys_file 内容不是有效的 SSH 公钥"
            "（文件为空）")
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            validate_ssh_public_key(line.strip())
        except ValueError as exc:
            raise ValueError(
                "抢机计划的 ssh_keys_file 第 %d 行不是有效的 SSH 公钥：%s"
                % (lineno, exc)) from exc


class TaskRegistry:
    """后台长任务的注册表：线程安全，支持创建/查询/日志/取消。

    任务记录存在共享文件 tasks.json（tgbot/task_store.py，与机器人
    同一份），每次查询都重新读文件，所以机器人建的任务这里也看得见；
    stop_event 只存内存（本进程的任务才有），对方进程的任务取消时
    走跨进程请求（对方的监听线程收到后置 stop_event）。
    """

    def __init__(self, tasks_file=None):
        self._lock = threading.RLock()
        self._stop_events = {}
        # When tasks_file is empty, read from task_store.tasks_path() each time (follows web.config.DATA_DIR changes, so tests can swap it). tasks_file 为空时每次从 task_store.tasks_path() 读（跟随 web.config.DATA_DIR 的变化，方便测试替换）。
        self._tasks_file = tasks_file

    @property
    def tasks_file(self):
        """共享任务文件路径（每次解析，测试替换 DATA_DIR 后立即生效）。"""
        return self._tasks_file or task_store.tasks_path()

    def recover(self):
        """启动时调用（web/app.create_app）：把本进程上次未结束的任务
        标为已中断；对方进程的任务不动。"""
        task_store.recover_interrupted(self.tasks_file, "web")

    # ---------------- 注册 / 查询 ----------------

    def create(self, kind, detail="", label=None):
        """注册一个任务，返回 ID（如抢机任务 "web-g1"）。初始状态 pending。

        label 是显示用的任务说明（如 "E2.1.Micro（新加坡）·
        AMD_2026-11-24"），任务页用它当第一列，不再直接暴露
        grab 这类内部类型；旧任务没有 label 时前端退回 kind。
        """
        with self._lock:
            record = task_store.create_record(
                self.tasks_file, "web", kind, detail, label)
            self._stop_events[record["id"]] = threading.Event()
            return record["id"]

    def get(self, task_id):
        """取任务的公开视图；不存在返回 None（含机器人建的任务）。"""
        with self._lock:
            record = task_store.get_record(self.tasks_file, task_id)
            if record is None:
                return None
            return task_store.public_record(record)

    def list(self):
        """全部任务的公开视图列表（按注册顺序，含机器人建的任务）。

        内部调用方用（冲突检查/计划去重，只看 kind/status/detail）；
        对外列表接口走 list_summary（摘要+限条数），不要把含
        logs/result 的全量视图直接返给前端轮询。
        """
        with self._lock:
            return [task_store.public_record(record)
                    for record in task_store.load_records(self.tasks_file)]

    def list_summary(self, limit=100):
        """任务摘要列表（最近 limit 条 + 全部运行中）与总条数。

        返回 (summaries, total)；摘要不含 logs/result/grab_spec，
        详情走 get()。见 tgbot.task_store.summary_records。
        """
        with self._lock:
            return task_store.summary_records(self.tasks_file, limit=limit)

    def attach(self, task_id):
        """把共享文件里已有的任务接进本进程（启动恢复抢机用）。

        只补 stop_event（网页版注册表不存内存任务副本）；
        记录不存在返回 False。
        """
        with self._lock:
            if task_id in self._stop_events:
                return True
            if task_store.get_record(self.tasks_file, task_id) is None:
                return False
            self._stop_events[task_id] = threading.Event()
            return True

    def stop_event(self, task_id):
        """取任务的 stop_event（任务循环里检查它）；任务不存在或
        是对方进程的任务时返回 None。"""
        with self._lock:
            return self._stop_events.get(task_id)

    # ---------------- 更新 ----------------

    def _update(self, task_id, **fields):
        """写一条任务更新；磁盘不可用时只记 warning，不抛异常。

        抢机等后台线程在任务进行中持续调 append_log / set_status；
        若共享文件所在的目录被删（如测试清理临时目录）或磁盘出
        问题，写盘失败不能杀死线程、也不能让任务卡在 running。
        返回更新后的记录；任务不存在或写盘失败时返回 None。
        """
        try:
            return task_store.update_record(
                self.tasks_file, task_id, **fields)
        except OSError as exc:
            logger.warning("任务 %s 更新写盘失败（%s），更新丢失：%s",
                           task_id, type(exc).__name__, exc)
            return None

    def append_log(self, task_id, message):
        """往任务日志里追加一条消息（带时间前缀），同时刷新详情为
        最新消息（机器人端任务列表只显示详情）。任务不存在返回 False。"""
        with self._lock:
            record = self._update(task_id, detail=message, log=message)
            return record is not None

    def set_status(self, task_id, status):
        """更新任务状态。任务不存在返回 False。"""
        with self._lock:
            record = self._update(task_id, status=status)
            return record is not None

    def set_result(self, task_id, result):
        """更新任务结果（JSON 可序列化字典）。任务不存在返回 False。"""
        with self._lock:
            record = self._update(task_id, result=result)
            return record is not None

    def cancel(self, task_id):
        """取消任务：本进程的任务置 stop_event 并把状态标为 cancelled；
        对方进程的任务发跨进程取消请求（对方的监听线程执行）。

        返回 True 表示任务存在且在运行中；False 表示任务不存在或已结束。
        """
        with self._lock:
            if task_id in self._stop_events:
                task = task_store.get_record(self.tasks_file, task_id)
                if task is None or task["status"] not in ("pending",
                                                          "running"):
                    return False
                self._stop_events[task_id].set()
                self._update(task_id, status="cancelled",
                             log="任务已取消。")
                return True
            return task_store.request_cancel(self.tasks_file, task_id)

    def delete(self, task_id):
        """删除一条任务记录（只对已结束的任务有效；运行中的任务须先取消）。

        返回 True 表示已删除；False 表示任务不存在或仍在运行中。
        """
        with self._lock:
            record = task_store.get_record(self.tasks_file, task_id)
            if record is None:
                return False
            if record.get("status") in ("pending", "running"):
                return False
            self._stop_events.pop(task_id, None)
            return task_store.delete_record(self.tasks_file, task_id)

    def reset(self):
        """清空全部任务（测试用）。"""
        with self._lock:
            self._stop_events.clear()
            task_store.clear_records(self.tasks_file)


# Global task registry (task records share tasks.json with the bot). 全局任务注册表（任务记录与机器人共用 tasks.json）。
TASKS = TaskRegistry()


# ---------------- 抢机任务 ----------------

def _guard_ssh_keys():
    """guard 公钥列表（传给 oci.dd_init 做第二层身份扣除）。"""
    try:
        guard_pub = get_guard_public_key()
    except Exception:  # noqa: BLE001 - 读不到就空列表
        return []
    return [guard_pub] if guard_pub else []


def _guard_keys_from_payload(dd_keys, dd_user_keys):
    """从 _dd_security_payload 的快照里取 guard 公钥（dd_keys 中
    非用户身份的那部分）。

    派发时绝不再读一次 guard 文件：组装与派发之间 guard 被轮换时，
    二次读取会把新旧两代 guard 同时补进实例 root 授权且不撤销
    旧的。同一快照只带一代。"""
    user_ids = {ssh_public_key_identity(k) for k in (dd_user_keys or [])}
    return [k for k in (dd_keys or [])
            if ssh_public_key_identity(k) not in user_ids]


def _dd_security_payload(user_init_script, ssh_keys_file,
                         install_security=True, ssh_public_keys=None):
    """DD 后安全加固的传文件清单 + 合并后的初始化脚本。

    DD 开时，DD 完成后除了跑用户自己的初始化脚本，还要自动跑安全
    加固（DD 后执行安全脚本，用户 2026-11-28 定）。安全脚本
    scripts/dd_security.sh 先跑（fail2ban 自动识别 SSH 端口、
    unattended-upgrades、流量看门狗、安全守护、自动升级），再跑用户
    自己的脚本。传文件清单里是安全脚本要用的文件（流量看门狗、
    安全守护、自动升级脚本）与 Bark 配置（/root/.traffic_guard_bark，
    从 M_bot_config.conf 的 [bark] 节取 url/key，供看门狗推送用）。
    install_security=False 时（v2.35.0 开关）不传加固文件、不跑
    dd_security.sh，只跑用户自己的初始化脚本；SSH 公钥照常补回
    （DD 会清空 authorized_keys，补公钥是恢复登录能力，不是加固）。
    ssh_public_keys：粘贴 / 生成的公钥内容列表（v2.39.0），与文件
    里的 keys、guard 公钥合并去重后 DD 后补回；每条都用
    validate_ssh_public_key 严格校验，非法行跳过（提交时路由已
    校验过，这里是 DD 路径上的第二道关，不阻断 DD）。
    返回 (files, combined_script, ssh_keys, user_keys)：files 是 upload_files
    要的列表；combined_script 是 DD 初始化脚本；ssh_keys 是要补回
    authorized_keys 的公钥列表（内容公钥 + 用户 keys 文件 + guard 公钥）；
    user_keys 是其中用户自己的公钥列表（不含 guard 公钥），P0-16 关密码
    登录的判断只看它——guard 公钥是面板管理 key（私钥在面板主机上、
    用户手里没有），单独存在时绝不能凭它关密码（v2.43.2 P0-16 guard
    公钥锁死漏洞）。
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    scripts_dir = os.path.join(repo_root, "scripts")
    files = []
    if install_security:
        for name, remote, mode in (
                ("oracle_traffic_guard.py",
                 "/usr/local/bin/oracle_traffic_guard.py", 0o755),
                ("vps_security_guard.sh",
                 "/usr/local/bin/vps_security_guard.sh", 0o755),
                ("mbot_guard_selfheal.sh",
                 "/usr/local/bin/mbot_guard_selfheal.sh", 0o755),
                ("nginx-auto-update.sh",
                 "/usr/local/bin/nginx-auto-update.sh", 0o700),
                ("xray-auto-update.sh",
                 "/usr/local/bin/xray-auto-update.sh", 0o700)):
            local = os.path.join(scripts_dir, name)
            if os.path.isfile(local):
                files.append({"local": local, "remote": remote, "mode": mode})
        # Bark config for the on-instance scripts (traffic watchdog reads it).
        # 实例上脚本用的 Bark 配置（流量看门狗读它）。
        try:
            bark = load_bark_config()
        except Exception:  # noqa: BLE001 - 读不到就跳过，不阻断
            bark = {}
        if bark.get("key"):
            # 实例脚本读 KEY=value 格式（旧 JSON 格式脚本解析不了，
            # DD 后 Bark 推送实际是断的）；与面板安装看门狗同款渲染。
            from tgbot.watchdog import (parse_bark_url,
                                        render_bark_config)
            _server, _device_key = parse_bark_url(bark.get("url") or "")
            if _server and _device_key:
                files.append({
                    "content": render_bark_config(
                        _server, _device_key, bark["key"]),
                    "remote": "/root/.traffic_guard_bark", "mode": 0o600})
                files.append({
                    "content": bark["key"] + "\n",
                    "remote": "/root/.bark_enc_key", "mode": 0o600})
        # mbark 双推凭据（与 Bark 独立）：面板配了 MBARK_SERVER/
        # TOKEN 才 600 下发 /root/.mbark_alerts，实例侧三 guard
        # 据此双推 muse-alerts；未配不下发、Bark 行为不变。
        try:
            from tgbot.mbark import render_mbark_alerts_file
            _mbark_content = render_mbark_alerts_file()
        except Exception:  # noqa: BLE001 - 读不到就跳过，不阻断 DD
            _mbark_content = None
        if _mbark_content:
            files.append({
                "content": _mbark_content,
                "remote": "/root/.mbark_alerts", "mode": 0o600})
    # SSH keys to re-add after DD (DD wipes authorized_keys).
    # DD 后要补回的公钥（用户 keys + guard 公钥）。用户 key 与 guard
    # 公钥分开跟踪：user_keys 只含用户提供的 key（keys 文件 + 粘贴/
    # 生成），guard 公钥单独放 keys 头部；P0-16 关密码登录的判断只看
    # user_keys（v2.43.2 guard 公钥锁死漏洞——以前只看总数，guard
    # 单独存在时也会关密码登录，把没提供 key 的用户锁在门外）。
    keys = []
    user_keys = []
    guard_pub = None
    try:
        guard_pub = get_guard_public_key()
    except Exception:  # noqa: BLE001 - 读不到就跳过
        guard_pub = None
    if guard_pub:
        try:
            guard_pub = validate_ssh_public_key(guard_pub)
            keys.append(guard_pub)
        except ValueError:
            logger.warning("guard 公钥格式无效，DD 后不补回该公钥")
            guard_pub = None
    if ssh_keys_file:
        # keys 文件逐行真解析校验：ecdsa-sha2-*/sk-* 公钥同样收录
        # （旧版只认 ssh- 前缀，ecdsa/sk 被静默丢弃，DD 后用户
        # 密钥登不上）；空行/注释跳过，非法行记 warning 不静默。
        invalid = 0
        try:
            with open(ssh_keys_file, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    try:
                        user_keys.append(validate_ssh_public_key(line))
                    except ValueError:
                        invalid += 1
        except OSError:
            logger.warning("DD 公钥文件读不到：%s", ssh_keys_file)
        if invalid:
            logger.warning("DD 公钥文件 %s 有 %d 行不是合法 SSH 公钥，"
                           "已跳过（不计入用户公钥）",
                           ssh_keys_file, invalid)
    # 粘贴 / 生成的公钥内容（v2.39.0）：逐条严格校验后并入，与文件
    # 里的 keys、guard 公钥合并去重；无内容时这段不产生任何 key，
    # 原有文件流程一字不动。
    for raw in (ssh_public_keys or []):
        try:
            user_keys.append(validate_ssh_public_key(raw))
        except ValueError:
            logger.warning("粘贴的 SSH 公钥格式无效，已跳过"
                           "（不计入用户公钥）")
            continue
    # guard 公钥按 (类型, blob) 身份从 user_keys 扣除：用户把 guard
    # 公钥改注释粘回来/写进 keys 文件时，整行比对认不出、会被当
    # 用户自己的 key 计数并据此关密码登录（锁死）。去重同样按身份。
    guard_identity = (ssh_public_key_identity(guard_pub)
                      if guard_pub else None)
    user_keys = dedupe_ssh_public_keys(user_keys)
    if guard_identity is not None:
        user_keys = [k for k in user_keys
                     if ssh_public_key_identity(k) != guard_identity]
    keys = dedupe_ssh_public_keys(keys + user_keys)
    # Combined init script: security hardening first, then the user's own
    # script (if any). 合并后的初始化脚本：先跑安全加固，再跑用户自己的脚本。
    # install_security=False 时不读 dd_security.sh，只拼用户自己的脚本。
    security_script = ""
    if install_security:
        sec_path = os.path.join(scripts_dir, "dd_security.sh")
        try:
            with open(sec_path, encoding="utf-8") as f:
                security_script = f.read()
        except OSError:
            security_script = ""
    parts = []
    if security_script.strip():
        parts.append(security_script.rstrip("\n"))
    if user_init_script and user_init_script.strip():
        parts.append(user_init_script.rstrip("\n"))
    combined = "\n\n".join(parts) if parts else ""
    return files, combined, keys, user_keys


def image_region(image_id):
    """从镜像 OCID 里解析区域代码。

    ocid1.image.oc1.<region>.<unique> -> <region>（如 us-sanjose-1）。
    占位符（ocid1.image.oc1..xxxxxxxx）或格式不对时返回 None——
    调用方不按区域拦（占位符另有校验），只拦能明确解析出的跨区镜像。
    """
    if not isinstance(image_id, str):
        return None
    parts = image_id.split(".")
    if (len(parts) >= 4 and parts[0] == "ocid1"
            and parts[1] == "image" and parts[2] == "oc1"):
        region = parts[3]
        return region.lower() if region else None
    return None


def validate_image_region(image_id, region):
    """镜像区域与任务区域一致性校验（v2.32.3）。

    OCI 镜像是区域性的：新加坡的镜像 OCID 在圣何塞 launch 会报
    ResourceNotFound（“资源不存在”），抢机白白失败。镜像 OCID 里带
    的区域与任务区域不一致时抛 ValueError（调用方转 400 / 记失败），
    文案里点明镜像是哪个区、任务要哪个区。
    占位符或解析不出的 OCID 不拦（占位符另有校验）。
    """
    img_region = image_region(image_id)
    if img_region is None:
        return
    expected = (region or "").lower()
    if expected and img_region != expected:
        raise ValueError(
            f"镜像是 {img_region} 区的，与所选区域 {expected} 不一致："
            f"请用 {expected} 区的镜像 OCID，或切到 {img_region} 区的"
            "账号/区域再创建。")


def subnet_region(subnet_id):
    """从子网 OCID 里解析区域代码（ocid1.subnet.oc1.<region>.<unique>）。

    占位符或格式不对返回 None，调用方不按区域拦。
    """
    if not isinstance(subnet_id, str):
        return None
    parts = subnet_id.split(".")
    if (len(parts) >= 4 and parts[0] == "ocid1"
            and parts[1] == "subnet" and parts[2] == "oc1"):
        region = parts[3]
        return region.lower() if region else None
    return None


def validate_subnet_region(subnet_id, region):
    """子网区域与任务区域一致性校验（v3.66）。

    子网是区域性的：大阪任务带新加坡子网 launch 会报
    NotAuthorizedOrNotFound（“资源不存在”），且曾被误判 429 限流。
    根源是新区 region plan 缺 subnet_id 时部署默认值回退到主区子网。
    子网 OCID 区域与任务区域不一致时抛 ValueError，提交前拦住并
    点明两区；占位符/解析不出不拦。
    """
    sub_region = subnet_region(subnet_id)
    if sub_region is None:
        return
    expected = (region or "").lower()
    if expected and sub_region != expected:
        raise ValueError(
            f"子网是 {sub_region} 区的，与所选区域 {expected} 不一致："
            f"{expected} 区还没有配置开机子网（region_plans.json 缺 "
            "subnet_id 时会回退主区子网），请先在该区建 VCN/子网并"
            "写入 region_plans.json，或切到已配置的账号/区域再创建。")


# 架构占位符后缀 -> 架构（与 web/routes/create.py 的
# _IMAGE_PLACEHOLDER_SUFFIX 同表；抢机入口收到占位符时同样要
# 按区域解析，见 _resolve_grab_image_id）。
_IMAGE_PLACEHOLDER_SUFFIX = {
    "-aarch64": "aarch64",
    "-x86": "x86_64",
}


def _resolve_grab_image_id(cli, compartment_id, image_id):
    """抢机入口的镜像区域解析（v2.37.0）。

    image_id 是架构占位符（-aarch64 / -x86）时，按 cli.region
    所指的任务区域解析真实镜像 OCID：表里已有同区域镜像直接用，
    表里是另一区镜像或未配置时走 oci/images.py 现查该区域镜像，
    查不到抛 ValueError（不静默回落到异区镜像）。
    不是占位符时返回 None（调用方保留原值，仍由
    validate_image_region 校验真实 OCID 的区域）。
    cli 没有可用的 sdk_list_images（如测试替身）时返回 None，
    保持旧行为。
    """
    if not isinstance(image_id, str):
        return None
    arch = None
    for suffix, candidate in _IMAGE_PLACEHOLDER_SUFFIX.items():
        if image_id.endswith(suffix):
            arch = candidate
            break
    if arch is None:
        return None
    region = (getattr(cli, "region", None) or "").lower()
    if not region or not compartment_id:
        return None
    if not callable(getattr(cli, "sdk_list_images", None)):
        return None
    table_id = config.IMAGE_IDS.get(arch, "")
    if image_region(table_id) == region:
        return table_id
    return resolve_region_image_id(cli, compartment_id, region, arch,
                                   fallback_image_id=table_id)


def _effective_ssh_port(params):
    """开机/DD 的有效 SSH 端口：DD 开时用表单选的端口（默认 DD_SSH_PORT），
    DD 关时实例留在 OCI 默认 22。非法值回落到默认值，不阻断开机。
    该端口会记进实例凭据（连机时优先试它，再回落 22）。"""
    if not params.get("dd"):
        return 22
    try:
        return normalize_ssh_port(params.get("ssh_port"))
    except ValueError:
        return DD_SSH_PORT


def sync_ssh_port_firewall_for_dd(cli, instance_id, new_port,
                                  old_port=None, log=None):
    """DD 前后同步 OCI 防火墙的 SSH 端口（v2.39.0）。

    SSH 端口是单一事实来源，改一处，全跟着变——OCI 安全列表 / NSG
    也要跟着变。调用两次：DD 开始前（old_port=None，只加新端口
    不清理，新端口须在 DD 完成、初始化 SSH 连进来之前生效）；DD
    完成 dd_done 后（old_port=DD 前的旧端口，清理旧规则、只留当前
    端口，避免越开越多）。先判全放通（模块内已有，全放通时跳过）、
    权限不足只返回 warning；任何一步失败都不抛异常、不阻断 DD。
    log 非空时把一行结果写进去（调用方的任务日志）。返回 sync 的
    结果 dict；cli 或实例缺失、同步异常时返回 None。
    """
    if cli is None or not instance_id:
        return None
    try:
        # 懒导入：测试可 patch oci.ssh_firewall.sync_ssh_port_firewall。
        from oci.ssh_firewall import sync_ssh_port_firewall  # noqa: PLC0415
        result = sync_ssh_port_firewall(
            cli, instance_id=instance_id, new_port=new_port,
            old_port=old_port, region=getattr(cli, "region", None))
    except Exception as exc:  # noqa: BLE001 - 防火墙同步绝不阻断 DD
        logger.warning("OCI 防火墙同步异常：%s", exc)
        return None
    status = result.get("status")
    removed = result.get("removed_old") or 0
    skipped = result.get("skipped_all_open") or []
    line = (f"OCI 防火墙 SSH 端口同步：目标 {new_port}，状态 {status}，"
            f"清理旧规则 {removed} 条")
    if skipped:
        line += f"，{len(skipped)} 层已全放通、跳过"
    if result.get("warning"):
        line += f"；{result['warning']}"
    logger.info("%s", line)
    if log is not None:
        try:
            log(line)
        except Exception:  # noqa: BLE001 - 日志失败不影响同步结果
            pass
    return result


class ProtectedInstanceError(ValueError):
    """一键 DD 拒绝：目标是受保护实例（面板本机 .160 / 哨兵 .121）。"""


class InstanceTaskConflict(ValueError):
    """实例已有进行中的 DD / 换 IP 任务，拒绝并发。"""


def _running_blocking_task(registry, instance_id,
                           kinds=("dd", "change-ip")):
    """返回该实例正在跑的 DD / 换 IP 任务 (kind, id)；没有返回 None。

    与 web/routes/instances.py 的 _running_change_ip_task 同款匹配：
    任务 detail/label 里含实例 OCID 即算该实例的任务。
    """
    for task in registry.list():
        if task.get("kind") not in kinds:
            continue
        if task.get("status") not in ("pending", "running"):
            continue
        haystack = f"{task.get('detail') or ''} {task.get('label') or ''}"
        if instance_id in haystack:
            return task.get("kind"), task.get("id")
    return None


def start_instance_dd(registry, cli, instance_id, *, name, public_ip=None,
                      lifecycle_state=None, shape="", region_code=None,
                      root_password=None, token=None, chat_id=None,
                      lang="zh"):
    """一键 DD：已有机子原地重装为 Debian 13（InstallNET）。

    网页 POST /api/instances/{id}/dd 与机器人“一键DD”共用同一入口。
    默认值：Debian 13、密码登录保持开启（P0-16：一键默认不提供用户
    公钥，绝不能关密码登录）、IPv6 关闭、加 guard 公钥、装安全加固。
    root_password 不传时用凭据库里存的那份（触发 SSH 与 DD 后新系统
    共用同一份密码）；两处都没有时抛 ValueError，调用方让用户填写。
    触发连原系统的当前 SSH 端口（凭据库里记的端口，没有记时 22）；
    DD 后新系统用同一端口（没记过时默认 DD_SSH_PORT），凭据库与
    OCI 防火墙随之同步。只起后台线程、立即返回 task_id，进度进任务
    记录与双通道通知（dd_done 走 notify_dd_done，失败走 notify_dual）。
    拒绝时抛：ProtectedInstanceError（受保护实例）、
    InstanceTaskConflict（已有进行中 DD/换 IP 任务）、ValueError
    （DD 禁用 / 无公网 IP / 未运行 / 无密码 / 密码非法）。
    """
    if not DD_ENABLED:
        raise ValueError(DD_DISABLED_MESSAGE)
    if public_ip is None and cli is not None:
        try:
            public_ip = get_public_ip(cli, instance_id)
        except Exception:  # noqa: BLE001 - 取不到 IP 即按无 IP 处理
            public_ip = None
    if not protected_dd_configured():
        # fail-closed：保护名单漏配时绝不放行一键 DD（可能把面板
        # 本机/哨兵 DD 掉且无法自愈）。确无受保护实例时在服务端
        # env 里显式填 MBOT_PROTECTED_DD_IPS=none。
        raise ValueError(
            "受保护实例名单未配置（MBOT_PROTECTED_DD_IPS），一键 DD "
            "已拒绝执行；请在服务端配置受保护实例 IP，确无受保护"
            "实例时填 none 后重试")
    if is_protected_dd_target(public_ip):
        raise ProtectedInstanceError(
            "该实例是受保护实例（面板本机 / 哨兵），绝不能 DD")
    if not public_ip:
        raise ValueError("实例暂无公网 IP，无法 DD")
    if lifecycle_state and lifecycle_state != "RUNNING":
        raise ValueError(f"实例未运行（{lifecycle_state}），无法 DD")
    blocking = _running_blocking_task(registry, instance_id)
    if blocking:
        kind, _task_id = blocking
        raise InstanceTaskConflict(
            "这台实例正在跑"
            f"{'DD' if kind == 'dd' else '换 IP'}任务，请等任务结束后再 DD")
    dd_password = (root_password or "").strip() or resolve_root_password(
        instance_id)
    if not dd_password:
        raise ValueError("凭据库里没有这台的 root 密码，请填写当前 root 密码")
    try:
        validate_dd_password(dd_password)
    except ValueError as exc:
        raise ValueError(f"root 密码不符合 DD 要求：{exc}") from exc
    trigger_port = get_ssh_port(instance_id) or 22
    new_port = get_ssh_port(instance_id) or DD_SSH_PORT
    if region_code is None:
        region_code = getattr(cli, "region", None)
    dd_files, dd_script, dd_keys, dd_user_keys = _dd_security_payload(
        None, None, install_security=True)
    # P0-16：一键 DD 默认不提供用户公钥，disable_password_login 必须
    # False——密码登录保持开启，绝不能关（guard 公钥不算用户 key，
    # dd_user_keys 为空也一样）。
    task_id = registry.create(
        "dd", detail=f"实例 {name} 一键 DD 到 Debian 13",
        label=f"DD · {instance_id}")
    registry.set_status(task_id, "running")
    expected = ("约 10 分钟" if shape == "VM.Standard.A1.Flex"
                else "约 20 分钟")
    registry.append_log(
        task_id,
        f"一键 DD 已开始：{name}（{public_ip}），Debian 13，密码登录"
        f"保持开启，IPv6 关闭，guard 公钥已添加，SSH 端口 {new_port}，"
        f"预计{expected}（ARM 约 10 分钟 / AMD 约 20 分钟）。")

    def _log(message):
        registry.append_log(task_id, message)

    _actual_port = {}

    def _on_event(event_type, message, _name=name, _ip=public_ip):
        if event_type == "dd_ready_port":
            # 已验证的实际连通端口：凭据/防火墙/通知都用它，
            # 不用计划端口（回落端口连通时计划端口未验证）。
            try:
                _actual_port["port"] = int(message)
            except (TypeError, ValueError):
                pass
            return
        if event_type == "dd_cancelled":
            # 取消只停面板侧监控；状态保持 cancelled，不被后续
            # done/failed 事件覆盖，也不发失败通知。
            registry.set_status(task_id, "cancelled")
            _log(message)
            return
        if event_type == "dd_done":
            _port = _actual_port.get("port") or new_port
            delete_os_version(instance_id)
            sync_ssh_port_firewall_for_dd(
                cli, instance_id, _port, old_port=trigger_port,
                log=_log)
            try:
                save_credential(instance_id, dd_password, ip=_ip,
                                instance_name=_name, ssh_port=_port)
            except Exception as exc:  # noqa: BLE001 - 存失败只记日志
                _log(f"root 密码保存失败：{exc}")
            notify_dd_done(token, chat_id, _name, _ip,
                           root_password=dd_password, ssh_port=_port,
                           has_init_script=bool(dd_script), lang=lang)
            registry.set_result(task_id, {
                "instance_id": instance_id, "name": _name,
                "public_ip": _ip, "ssh_port": _port})
        elif event_type == "init_done":
            notify_dual(token, chat_id, "✅ 初始化完成", message)
            registry.set_status(task_id, "done")
            _schedule_watchdog_auto(instance_id, _ip, _name,
                                    region_code, token=token,
                                    chat_id=chat_id)
        elif event_type in ("dd_timeout", "init_timeout",
                            "init_failed", "dd_trigger_failed",
                            "dd_host_key_changed"):
            notify_dual(token, chat_id, "❌ DD 初始化失败", message)
            registry.set_status(task_id, "failed")
            _schedule_watchdog_auto(instance_id, _ip, _name,
                                    region_code, token=token,
                                    chat_id=chat_id)
        _log(message)

    sync_ssh_port_firewall_for_dd(cli, instance_id, new_port, log=_log)
    start_dd_trigger_and_init(
        public_ip, dd_password, dd_script, instance_name=name,
        port=new_port, on_event=_on_event,
        stop_event=registry.stop_event(task_id),
        ssh_keys=dd_keys, user_ssh_keys=dd_user_keys,
        guard_ssh_keys=_guard_keys_from_payload(dd_keys, dd_user_keys), files=dd_files,
        enable_ipv6=False, expected_ipv6=None,
        disable_password_login=False, region=region_code,
        trigger_ssh_port=trigger_port)
    return task_id


def _notify_grab_success(registry, task_id, cli, params, result, notify):
    """抢机成功后的双通道推送（与机器人端 _notify_boot_success 同逻辑）。

    等公网 IP（最长 60 秒）；60 秒还没 IP 就先发通知写"获取中"，
    再起跟进线程后台继续等，IP 一出来补发一条 TG 消息。调
    notify_boot_success 发 TG + Bark；付费形状额外发一条置顶提醒。
    绝不抛异常，通知失败只记进任务日志，不影响任务本身。
    """
    try:
        public_ip = wait_for_public_ip(cli, result.instance_id)
        if not public_ip:
            start_ip_followup(
                lambda: get_public_ip(cli, result.instance_id),
                params.get("display_name") or "?",
                notify.get("token"), notify.get("chat_id"),
                on_ip=lambda ip: update_credential_ip(
                    result.instance_id, ip))
        # DD 前的旧 SSH 端口（凭据库里记的；新实例没有记录时 DD 前是
        # 22）：DD 完成后再调防火墙同步清理旧端口规则时用。注意：下面
        # 的 save_credential 会把端口写成新端口，须先记下来。
        previous_ssh_port = None
        if result.instance_id:
            try:
                previous_ssh_port = get_ssh_port(result.instance_id)
            except Exception:  # noqa: BLE001 - 读不到就当新实例处理
                previous_ssh_port = None
        # 开机成功先把 root 密码按实例存进凭据库（之后 SSH、DD 后登录、
        # DD 后追加 SSH 公钥都靠它；用通知里那份密码，不另生成）。
        # 存失败只记任务日志，不拖垮通知。
        if notify.get("root_password") and result.instance_id:
            try:
                save_credential(
                    result.instance_id, notify["root_password"],
                    ip=public_ip,
                    instance_name=params.get("display_name"),
                    ssh_port=_effective_ssh_port(params))
            except Exception as exc:  # noqa: BLE001 - 存失败不拖垮通知
                registry.append_log(task_id, f"root 密码保存失败：{exc}")
            else:
                # Per-instance credential saved: the pending entry the
                # spec referenced is no longer needed. 密码已按实例存
                # 好，待取回条目可以删了（P0-10）。
                ref = notify.get("credential_ref")
                if ref:
                    delete_pending_credential(ref)
        shape = params.get("shape") or ""
        ocpus = params.get("ocpus") or 1
        memory_gb = params.get("memory_gb")
        if not memory_gb:
            memory_gb = 1 if shape == "VM.Standard.E2.1.Micro" else 6
        instances = [{
            "name": params.get("display_name") or "?",
            "public_ip": public_ip,
            "attempts": result.attempts,
            "elapsed_seconds": result.elapsed_seconds,
        }]
        outcome = notify_boot_success(
            notify.get("token"), notify.get("chat_id"),
            notify.get("profile_label") or "?",
            notify.get("region_label") or "?",
            shape, ocpus, memory_gb,
            params.get("boot_volume_size_gbs"),
            instances,
            # v2.40.0：开机成功通知里带 root 密码明文与 SSH 端口
            # （用户 2026-12-07 明确要求，方便收到通知直接登录；
            # 推翻 2026-11-29 审计 S2“通知绝不带密码明文”的旧规则，
            # 此前这里特意传 None 不带密码）。
            # 密码同时仍存服务端凭据库（上面 save_credential），
            # 一键 SSH 与 DD 登录直接读库。
            root_password=notify.get("root_password"),
            region_code=notify.get("region_code"),
            home_region_code=notify.get("home_region_code"),
            ssh_key_set=bool(params.get("ssh_keys_file")
                             or params.get("ssh_public_key")),
            cpu_unverified=notify.get("cpu_unverified", False),
            cpu_model=getattr(result, "cpu_model", None),
            # DD 开时是表单选的端口，DD 关时是 22；DD 状态行：选了 DD
            # 写“正在 DD”，没选写“可以正常登录了”；语言随用户。
            ssh_port=_effective_ssh_port(params),
            dd=bool(params.get("dd")),
            lang=notify.get("lang") or "zh")
        if outcome.get("errors"):
            registry.append_log(
                task_id,
                "开机成功通知部分失败：" + "; ".join(outcome["errors"]))
        else:
            # A success also leaves a record line: if a push is lost, there is still evidence to check. 成功也要留一行记录：推送丢了才有据可查。
            registry.append_log(task_id, fmt_notify_outcome(outcome))
        if shape not in FREE_SHAPES:
            paid = notify_dual(
                notify.get("token"), notify.get("chat_id"),
                "⚠️ 付费实例提醒",
                fmt_paid_instance_alert(
                    notify.get("profile_label") or "?",
                    notify.get("region_label") or "?",
                    shape, instances),
                group="paid-instance", pin=True)
            if paid.get("errors"):
                registry.append_log(
                    task_id,
                    "付费实例提醒部分失败：" + "; ".join(paid["errors"]))
        # 新建自动安装看门狗（非 DD 立即后台装；DD 等 init_done 后装，
        # 避免装在旧系统上被 DD 清掉。跨区新机器同样适用）。
        if not params.get("dd"):
            _schedule_watchdog_auto(
                result.instance_id, public_ip,
                params.get("display_name"),
                notify.get("region_code") or getattr(cli, "region", None),
                token=notify.get("token"),
                chat_id=notify.get("chat_id"))
        # DD 重装开时：开机成功通知已发，接着起 DD 触发 + 初始化后台任务
        # （先等 Ubuntu 的 SSH 22 通、传 DD 脚本触发 DD，再等 DD 完成
        # 经 SSH 跑初始化脚本；没脚本也跟踪 DD 完成并通知）。
        # 密码先用通知里那份，没有时按实例 OCID 读凭据库里开机时存的那份。
        _dd_password = notify.get("root_password") or \
            resolve_root_password(result.instance_id)
        if params.get("dd") and _dd_password and public_ip and DD_ENABLED:
            name = params.get("display_name") or "?"
            token = notify.get("token")
            chat_id = notify.get("chat_id")
            # DD 后安全加固：传安全文件、补 SSH 公钥、安全脚本 + 用户脚本
            # 一起跑（见 _dd_security_payload）。DD security hardening:
            # upload files, re-add SSH keys, run security + user script.
            # install_security=False（v2.35.0 开关）时只跑用户自己的脚本。
            dd_files, dd_script, dd_keys, dd_user_keys = _dd_security_payload(
                params.get("init_script"), params.get("ssh_keys_file"),
                install_security=params.get("install_security", True),
                ssh_public_keys=(
                    [params.get("ssh_public_key")]
                    if params.get("ssh_public_key") else []))

            _actual_port = {}

            def _on_event(event_type, message, _name=name, _ip=public_ip):
                if event_type == "dd_ready_port":
                    try:
                        _actual_port["port"] = int(message)
                    except (TypeError, ValueError):
                        pass
                    return
                if event_type == "dd_done":
                    _port = (_actual_port.get("port")
                             or _effective_ssh_port(params))
                    # 实际端口写回凭据：回落连通时计划端口未验证，
                    # 详情/卡片/机器人读的记录必须与通知一致。
                    try:
                        update_credential_ssh_port(
                            result.instance_id, _port, ip=_ip,
                            instance_name=_name)
                    except Exception:  # noqa: BLE001 - 写回失败不阻断
                        pass
                    # DD 换了系统：清掉缓存的系统版本，下次打开详情时重新检测。
                    # DD changed the OS: drop the cached OS version so the next detail open re-detects it.
                    delete_os_version(result.instance_id)
                    # DD 完成、新端口已确认可用：清理旧端口的防火墙规则，
                    # 只留当前端口（新实例 DD 前是 22；重装则用凭据库里
                    # 之前记的端口）。
                    sync_ssh_port_firewall_for_dd(
                        cli, result.instance_id, _port,
                        old_port=(previous_ssh_port or 22),
                        log=lambda m: registry.append_log(task_id, m))
                    # v2.40.0：DD 完成通知与开机成功通知同一口径，含
                    # root 密码明文与 SSH 端口（用户 2026-12-07 明确要求，
                    # DD 完成后直接登录）。message 里“有/无初始化脚本”
                    # 的说明由 has_init_script 接着传（dd_script 是合并
                    # 后的脚本：装加固或用户脚本时非空，与 run_dd_init
                    # 的判断一致）。
                    notify_dd_done(token, chat_id, _name, _ip,
                                   root_password=_dd_password,
                                   ssh_port=_port,
                                   has_init_script=bool(dd_script),
                                   lang=notify.get("lang") or "zh")
                elif event_type == "init_done":
                    # init_done 的 message 已含验证结果（密码登录可用与否），
                    # 直接发双通道通知（Telegram + Bark）。
                    notify_dual(token, chat_id, "✅ 初始化完成", message)
                    _schedule_watchdog_auto(
                        result.instance_id, _ip, _name,
                        notify.get("region_code"), token=token,
                        chat_id=chat_id)
                elif event_type == "ipv6_enabled":
                    # 勾选 IPv6 时 DD + 初始化成功后的延时开启已完成。
                    notify_dual(token, chat_id, "✅ IPv6 已开启", message)
                elif event_type == "ipv6_enable_failed":
                    # 延时开启失败：DD 与初始化已成功，只 IPv6 没开起来，
                    # 明确报错，不静默留关。message 本身已以“实例 {名}（{IP}）”
                    # 开头（oci/dd_init.py 各事件消息），直接传，不再拼一遍
                    # 实例前缀（之前拼了会让实例行出现两次）。
                    notify_dual(token, chat_id, "❌ IPv6 开启失败", message)
                elif event_type in ("dd_timeout", "init_timeout",
                                    "init_failed", "dd_trigger_failed",
                                    # v2.41.1：host key 变化停掉 DD 等待时也要
                                    # 推失败通知（之前只记任务日志，用户收不到
                                    # 提醒；web-g34 就是只记了日志没推送）。
                                    "dd_host_key_changed"):
                    # message 本身已以“实例 {名}（{IP}）”开头（oci/dd_init.py
                    # 各事件消息），直接传，不再拼一遍实例前缀（之前拼了会让
                    # 实例行出现两次，用户在 Bark 历史里看到的第三条就是这样）。
                    notify_dual(token, chat_id, "❌ DD 初始化失败", message)
                    _schedule_watchdog_auto(
                        result.instance_id, _ip, _name,
                        notify.get("region_code"), token=token,
                        chat_id=chat_id)
                registry.append_log(task_id, message)

            # DD 开始前先放行新端口（只加不清理）：DD 完成后初始化要经
            # 新端口 SSH，规则须在那之前生效；旧端口规则等 DD 完成
            # （dd_done）确认新端口可用后再清理。
            sync_ssh_port_firewall_for_dd(
                cli, result.instance_id, _effective_ssh_port(params),
                log=lambda m: registry.append_log(task_id, m))
            # v2.41.0：DD 不再靠 user-data 首启触发，先 SSH 触发（等
            # Ubuntu 的 22 通、传 DD 脚本后台跑），成功后再起 watcher。
            # 勾选 IPv6 时：DD 完成后延时开启，拿 VNIC 上已分配的 IPv6
            # 当预期地址核对；读不到时传 None（开启后只核对任一 global
            # 地址，不静默当作已对上）。
            _expected_ipv6 = None
            if params.get("assign_ipv6"):
                _expected_ipv6 = get_instance_ipv6(cli, result.instance_id)
                if not _expected_ipv6:
                    registry.append_log(
                        task_id, "VNIC 上未读到已分配的 IPv6，延时开启时只"
                                "核对任一 global 地址。")
            start_dd_trigger_and_init(public_ip, _dd_password,
                                      dd_script, instance_name=name,
                                      port=_effective_ssh_port(params),
                                      on_event=_on_event,
                                      stop_event=registry.stop_event(task_id),
                                      ssh_keys=dd_keys,
                                      user_ssh_keys=dd_user_keys,
                                      guard_ssh_keys=_guard_keys_from_payload(dd_keys, dd_user_keys),
                                      files=dd_files,
                                      enable_ipv6=bool(params.get("assign_ipv6")),
                                      expected_ipv6=_expected_ipv6,
                                      disable_password_login=params.get(
                                          "disable_password_login", True),
                                      region=notify.get("region_code"))
            registry.append_log(task_id, f"已起 DD 初始化任务：{name}（{public_ip}）")
        elif params.get("dd") and not DD_ENABLED:
            # v2.42.2：DD 全局禁用——恢复的老任务里 dd=True 也不起 DD。
            registry.append_log(
                task_id, f"{DD_DISABLED_MESSAGE}，未起 DD 初始化。")
            _schedule_watchdog_auto(
                result.instance_id, public_ip,
                params.get("display_name"), notify.get("region_code"),
                token=notify.get("token"),
                chat_id=notify.get("chat_id"))
        elif params.get("dd"):
            registry.append_log(task_id, "DD 已开但缺 root 密码或公网 IP，未起 DD 初始化。")
    except Exception as exc:  # noqa: BLE001 - 通知绝不拖垮任务
        registry.append_log(task_id, f"开机成功通知失败：{exc}")


def _notify_grab_failure(registry, task_id, params, notify, reason):
    """抢机失败后的双通道推送（TG + Bark），与成功通知对称（v2.32.3）。

    只在任务标 failed 时发一次（不在每次抢机尝试时发，避免刷屏；
    CPU 不符释放等中间事件本来就不单独通知）。notify 为空
    （抢机计划等内部触发）时不通知，与成功通知一致。
    绝不抛异常，通知失败只记进任务日志，不影响任务本身。
    """
    if not notify:
        return
    try:
        token = notify.get("token")
        chat_id = notify.get("chat_id")
        label = params.get("display_name") or "?"
        shape = params.get("shape") or "?"
        region_label = (notify.get("region_label")
                        or notify.get("region_code") or "?")
        profile_label = notify.get("profile_label") or "?"
        body = (f"实例 {label}（{shape}）\n"
                f"账号 {profile_label} / {region_label}\n"
                f"原因：{reason}")
        outcome = notify_dual(token, chat_id, "❌ 抢机失败", body,
                              group="m-bot")
        if outcome.get("errors"):
            registry.append_log(
                task_id,
                "抢机失败通知部分失败：" + "; ".join(outcome["errors"]))
        else:
            registry.append_log(task_id, fmt_notify_outcome(outcome))
    except Exception as exc:  # noqa: BLE001 - 通知绝不拖垮任务
        registry.append_log(task_id, f"抢机失败通知失败：{exc}")


def _oci_error_code(exc):
    """从 OCI 异常的 raw_output（已脱敏，见 oci/client.py）里提取
    OCI 错误码（如 CannotParseRequest），供任务日志展示。
    v2.37.1：以前任务日志只剩分类文案“OCI 调用失败”，真实错误码
    只在服务端 journal 里，面板上查不到原因；现在把错误码拼进
    任务日志与失败通知，下次失败一眼就能看到根因。"""
    raw = getattr(exc, "raw_output", "") or ""
    match = re.search(r'"code"\s*:\s*"([^"]+)"', raw)
    return match.group(1) if match else None


@contextmanager
def _pasted_ssh_keys_file(ssh_public_key):
    """粘贴 / 生成的公钥内容写进本次任务的临时 .pub 文件（v2.39.0）。

    生命周期：只在 Grabber 启动读 keys 期间存在——combined_boot_keys
    读完、Grabber 拿到路径后，退出上下文立即删除（0o600，系统临时
    目录），绝不留在面板服务器上。内容已由路由层
    validate_ssh_public_key 校验过，这里再严校验一次（计划/恢复等
    内部调用不走路由时也拦得住）；非法时抛 ValueError，任务直接失
    败，不静默回落到文件或无钥匙。无内容时 yield None，调用方沿用
    原来的 ssh_keys_file。
    """
    pasted = (ssh_public_key or "").strip()
    if not pasted:
        yield None
        return
    validated = validate_ssh_public_key(pasted)
    fd, temp_path = tempfile.mkstemp(prefix="mbot-pasted-keys-",
                                     suffix=".pub")
    try:
        os.chmod(temp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(validated + "\n")
        yield temp_path
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


def _run_grabber(registry, task_id, cli, compartment_id, params,
                 notify=None, resume_spec=None):
    """抢机线程体（daemon 线程里跑）。

    进度通过 on_event 回调写进任务日志；结束时更新任务状态与结果。
    线程里任何异常都要落到任务状态，不能静默消失。
    notify 不为空时，抢机成功后双通道推送开机成功通知（TG + Bark，
    含 root 密码；见 _notify_grab_success）。
    target_cpu 非空时按 tgbot/cpu_policy.py 的规则筛 CPU（只留
    配置里的型号，默认 7J13）：开机时把 guard 公钥拼进启动
    SSH keys，Grabber 注入 cpu_check_hook，抢到先 SSH 验 CPU，
    不符释放（永删引导卷）继续抢；guard 密钥未配置时筛不了，
    日志里写明并抢到即留。
    持久化：启动时把完整抢机规格写进共享任务记录（grab_spec），
    抢到后立即更新已抢列表；服务重启后 resume_interrupted_grabs
    按它恢复抢机（resume_spec 传进来时就是恢复启动）。规格写盘
    失败只记日志，不影响抢机本身。
    """
    registry.set_status(task_id, "running")

    # E2 grabs filter by CPU by default: when the caller leaves target_cpu
    # empty, fill it with the allowed models from cpu_policy.json (default
    # 7J13-only), so a panel grab never keeps a wrong-CPU machine.
    # E2 默认筛 CPU：调用方没填 target_cpu 时用 cpu_policy.json 的允许型号
    # （默认只留 7J13）补上，面板抢机不再留错 CPU 的机器。
    if (not params.get("target_cpu")
            and params.get("shape") == "VM.Standard.E2.1.Micro"):
        params = dict(params)
        params["target_cpu"] = get_allowed_cpu_models()

    # "any" is the caller's explicit no-filter choice (the panel CPU
    # dropdown's "什么 CPU 都可以", same as the bot's b:cpu:any).
    # Convert after the E2 default-fill above so the fill doesn't
    # re-apply to an explicit "any".
    # “any”是调用方明确不要筛 CPU（面板 CPU 下拉的“什么 CPU 都可以”，
    # 与机器人 b:cpu:any 一致）。放在 E2 默认补全之后转，避免补全
    # 把明确的 any 又盖回去。
    if params.get("target_cpu") == "any":
        params = dict(params)
        params["target_cpu"] = None

    # Grab spec written to disk (on recovery startup, reuse the spec passed in, do not rebuild it). 抢机规格写盘（恢复启动时沿用传进来的那份，不重建）。
    # S3：写盘前 HMAC 签名（见本模块 sign_grab_spec），恢复时验签。
    if resume_spec is not None:
        spec = resume_spec
    else:
        spec = None
        if registry.tasks_file:
            try:
                spec = task_store.build_grab_spec(
                    cli.profile, cli.region, compartment_id, params,
                    notify)
                sign_grab_spec(spec)
                task_store.update_record(
                    registry.tasks_file, task_id, fields={"grab_spec": spec})
            except Exception as exc:  # noqa: BLE001 - 规格写盘失败不拖垮抢机
                logger.warning("抢机规格写盘失败（任务 %s）：%s",
                               task_id, exc)
                spec = None

    cpu_unverified = False

    def on_event(_event_type, message):
        nonlocal cpu_unverified
        if _event_type in ("cpu_check_failed", "cpu_filter_unavailable"):
            cpu_unverified = True
        registry.append_log(task_id, message)

    # Cross-process cancel listener: when the bot side cancels, the other side writes cancel_requested into a shared file; polling here sets stop_event and the grab loop stops. 跨进程取消监听：机器人端点取消时，对方把 cancel_requested 写进共享文件，这里轮询到后置 stop_event，抢机循环随即停下。
    task_store.start_cancel_watcher(registry.tasks_file, task_id,
                                    registry.stop_event(task_id))

    filtering = bool(params.get("target_cpu"))
    if filtering and not cpu_filter_applies(params.get("shape")):
        # 7J13 筛选只对 E2 生效：A1 ARM 等形状跑这道检查只会白等
        # 约 3 分钟（等公网 IP 60 秒 + SSH 轮询 10 次 × 15 秒），
        # SSH 一旦通了还会把好机器当“CPU 不符”释放掉。
        on_event("cpu_filter_skipped",
                 f"目标 CPU 筛选只对 E2 形状生效，当前形状 "
                 f"{params.get('shape')} 不做 CPU 核对，抢到即留。")
        filtering = False
    try:
        # 粘贴 / 生成的公钥内容优先于文件路径（v2.39.0）：有内容时先
        # 写进本次任务的临时 .pub 文件（_pasted_ssh_keys_file，
        # Grabber 读完即删），再把该路径交给 combined_boot_keys；
        # 无内容时沿用原来的 ssh_keys_file；两者都空就是不用公钥，
        # Grabber 不传 --ssh-authorized-keys-file（只靠 root 密码）。
        with _pasted_ssh_keys_file(
                params.get("ssh_public_key")) as pasted_keys_file, \
                combined_boot_keys(
                    pasted_keys_file or params.get("ssh_keys_file"),
                    include_guard=filtering) as boot_keys:
            if filtering and not boot_keys.guard_included:
                on_event("cpu_filter_unavailable",
                         "未配置 guard 密钥，CPU 筛选未生效，抢到即留。")
                target_cpus = None
                hook = None
            elif filtering:
                target_cpus = get_allowed_cpu_models()
                hook = make_cpu_check_hook(cli, run_remote_command)
            else:
                target_cpus = None
                hook = None
            grabber = Grabber(
                cli, compartment_id,
                params["availability_domain"], params["shape"],
                params["image_id"], params["subnet_id"],
                params["display_name"], boot_keys.path,
                target_cpu=target_cpus,
                on_event=on_event,
                stop_event=registry.stop_event(task_id),
                # 0 means unset (the form default); converted to None, the Grabber uses its default behavior. 0 表示未填（表单默认值），转 None 后 Grabber 用默认行为。
                ocpus=params.get("ocpus") or None,
                memory_gb=params.get("memory_gb") or None,
                boot_volume_size_gbs=params.get("boot_volume_size_gbs"),
                assign_public_ip=params.get("assign_public_ip", True),
                assign_ipv6=params.get("assign_ipv6", False),
                user_data=params.get("user_data") or None,
                min_delay=params.get("min_delay") or None,
                max_delay=params.get("max_delay") or None,
                # 保留 IP（创建时选了才有）：Grabber 收到后建机不分
                # 临时 IP，RUNNING 后立即绑定；绑定失败任务直接失败。
                reserved_ip_id=params.get("reserved_ip_id"),
                reserved_ip_create=params.get("reserved_ip_create",
                                              False))
            if hook is not None:
                grabber.cpu_check_hook = hook
            result = grabber.run()
            # Write the success into the spec immediately after grabbing: if the process dies before marking done, recovery treats it as already fully grabbed and does not grab another one. 抢到后立即把成功写进规格：标 done 之前进程死了，恢复时按已抢满处理，不会重复再抢一台。
            # 进度变更后重签名（签名覆盖 successes，防篡改已抢台数）。
            if spec is not None and registry.tasks_file:
                try:
                    spec["successes"] = [
                        task_store.grab_success_to_dict(result)]
                    sign_grab_spec(spec)
                    task_store.update_record(
                        registry.tasks_file, task_id,
                        fields={"grab_spec": spec})
                except Exception as exc:  # noqa: BLE001 - 写盘失败不拖垮抢机
                    logger.warning("抢机进度写盘失败（任务 %s）：%s",
                                   task_id, exc)
    except GrabCancelledError:
        registry.set_status(task_id, "cancelled")
        registry.append_log(task_id, "抢机已取消。")
        return
    except QuotaExceededError as exc:
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"配额不足，停止抢机：{exc}")
        _notify_grab_failure(registry, task_id, params, notify,
                             f"配额不足：{exc}")
        return
    except Exception as exc:  # noqa: BLE001 - 线程里任何异常都要落到任务状态
        registry.set_status(task_id, "failed")
        reason = str(exc)
        code = _oci_error_code(exc)
        if code:
            reason += f"（OCI 错误码：{code}）"
        registry.append_log(task_id, f"抢机失败：{reason}")
        _notify_grab_failure(registry, task_id, params, notify, reason)
        return
    # Check the cancel flag once more after run() returns normally (a grab cancelled at the exact moment of success does not count as success). run() 正常返回后也检查一次取消标志（抢到瞬间被取消时不算成功）。
    stop_event = registry.stop_event(task_id)
    if stop_event is not None and stop_event.is_set():
        registry.set_status(task_id, "cancelled")
        registry.append_log(task_id, "抢机已取消。")
        return
    registry.set_result(task_id, {
        "instance_id": result.instance_id,
        "attempts": result.attempts,
        "releases": result.releases,
        "elapsed_seconds": round(result.elapsed_seconds, 1),
    })
    registry.append_log(
        task_id,
        f"抢机完成：实例 …{result.instance_id[-4:]}，"
        f"共尝试 {result.attempts} 次，"
        f"释放 {result.releases} 台 CPU 不符，"
        f"总耗时 {result.elapsed_seconds:.0f} 秒。")
    registry.set_status(task_id, "done")
    clear_cloud_report_cache()
    clear_quota_cache()
    if notify:
        notify_with_flag = dict(notify)
        notify_with_flag["cpu_unverified"] = cpu_unverified
        _notify_grab_success(registry, task_id, cli, params, result,
                             notify_with_flag)


def start_grab_task(registry, cli, compartment_id, params,
                    detail_prefix="", notify=None):
    """注册抢机任务并开 daemon 线程跑 Grabber，返回任务 ID。

    params 需含：availability_domain / shape / image_id / subnet_id /
    display_name / ssh_keys_file；可选：ssh_public_key（粘贴 / 生成
    的公钥内容，v2.39.0，非空时优先于 ssh_keys_file，写进本次任务
    的临时 .pub 文件供 Grabber 用，读完即删；两者都空就是不用公钥，
    后端不回退到部署配置）/ target_cpu / ocpus / memory_gb /
    boot_volume_size_gbs / assign_public_ip / assign_ipv6 / min_delay /
    max_delay / user_data（缺了就用 Grabber 的默认值；ocpus / memory_gb /
    min_delay / max_delay 为 0 时按未填处理）。
    detail_prefix：任务 detail 前缀（如抢机计划触发时传 "抢机计划 p1"，
    供触发去重时识别同一计划的在跑任务；为空时不加前缀）。
    notify：双通道通知信息（见 _notify_grab_success），抢机成功后发
    开机成功通知；为 None 时不通知（抢机计划等内部触发不传）。
    失败时同样双通道通知一次（见 _notify_grab_failure）。
    """
    # v2.32.3：镜像区域与任务区域一致性校验（镜像是区域性的，跨区
    # 镜像 launch 会报 ResourceNotFound）。cli.region 即任务区域；
    # 不通过抛 ValueError（网页创建转 400，计划触发记日志不启动）。
    # 这里是网页创建与计划触发共用的入口，守住它两边都拦得住。
    # v2.37.0：params 里还是架构占位符时，先按任务区域解析成该区
    # 的真实镜像（不要留一条只用新加坡镜像的老路）；解析不到抛错，
    # 不静默回落到异区镜像。
    resolved_image = _resolve_grab_image_id(
        cli, compartment_id, params.get("image_id"))
    if resolved_image is not None:
        params = dict(params)
        params["image_id"] = resolved_image
    validate_image_region(params.get("image_id"),
                          getattr(cli, "region", None))
    # v3.66：子网区域同样校验（大阪带新加坡子网的实测教训）。
    validate_subnet_region(params.get("subnet_id"),
                           getattr(cli, "region", None))
    detail = (f"抢机：{params.get('display_name', '?')}"
              f"（{params.get('shape', '?')}）")
    if detail_prefix:
        detail = f"{detail_prefix}：{detail}"
    shape_short = str(params.get("shape", "?")).replace("VM.Standard.", "")
    region_label = (notify or {}).get("region_label")
    if region_label:
        label = (f"{shape_short}（{region_label}）· "
                 f"{params.get('display_name', '?')}")
    else:
        label = f"{shape_short} · {params.get('display_name', '?')}"
    task_id = registry.create("grab", detail=detail, label=label)
    thread = threading.Thread(
        target=_run_grabber,
        args=(registry, task_id, cli, compartment_id, params, notify),
        daemon=True)
    thread.start()
    return task_id


# ---------------- 抢机任务启动恢复 ----------------

def _resume_notify(spec):
    """恢复用的 notify 字典：规格里存的字段 + 现读的 token。

    root 密码从凭据引用现取（task_store.resolve_grab_spec_credentials）；
    取不回时不带密码（通知与 DD 会走凭据库兜底），并记 warning——
    恢复重跑的入口（_relaunch_grab）会在取不回时直接拒绝拉起。
    """
    try:
        _params, notify = task_store.resolve_grab_spec_credentials(spec)
    except ValueError as exc:
        logger.warning("恢复抢机：取回 root 密码失败：%s", exc)
        notify = dict(spec.get("notify") or {})
    notify["token"] = bot_config.TELEGRAM_BOT_TOKEN
    return notify


def _relaunch_grab(registry, record, spec):
    """按规格重新拉起一个抢机线程（启动恢复用）。

    验签失败时不拉起（调用方 resume_interrupted_grabs 已先验过，
    这里再验一次是纵深防御——直接调本函数时也不执行未验签的规格）。
    P0-10：拉起前先把规格里的密码占位符换回真密码（凭据库现取）；
    取不回时任务直接标失败，绝不拿占位符 / 无密码去建机。
    """
    task_id = record["id"]
    if not verify_grab_spec(spec):
        logger.warning(
            "恢复抢机 %s：grab_spec 验签失败，拒绝执行（规格可能被篡改）",
            task_id)
        registry.attach(task_id)
        registry.set_status(task_id, "failed")
        registry.append_log(
            task_id, "重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。")
        return
    try:
        params, notify = task_store.resolve_grab_spec_credentials(spec)
    except ValueError as exc:
        logger.warning("恢复抢机 %s：%s", task_id, exc)
        registry.attach(task_id)
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"重启后恢复抢机失败：{exc}")
        return
    notify["token"] = bot_config.TELEGRAM_BOT_TOKEN
    try:
        cli = OCIClient(profile=spec.get("profile") or "DEFAULT",
                        region=spec.get("region") or "ap-singapore-1")
    except Exception as exc:  # noqa: BLE001 - 账号配不上时任务标失败，不炸启动
        logger.warning("恢复抢机 %s：建 OCI 客户端失败：%s", task_id, exc)
        registry.attach(task_id)
        registry.set_status(task_id, "failed")
        registry.append_log(task_id,
                            f"重启后恢复抢机失败：建 OCI 客户端失败：{exc}")
        return
    registry.attach(task_id)
    registry.append_log(task_id, "🔄 重启后恢复抢机")
    logger.info("恢复抢机 %s：%s", task_id, params.get("display_name"))
    thread = threading.Thread(
        target=_run_grabber,
        args=(registry, task_id, cli, spec.get("compartment_id"),
              dict(params), notify),
        kwargs={"resume_spec": spec},
        daemon=True)
    thread.start()


def _finish_resumed_grab(registry, record, spec, successes):
    """已抢满的恢复任务：标记完成、写结果、后台补发成功通知。

    状态还是 running 说明成功通知还没发出去（线程里的顺序是
    先标 done 再通知），所以这里要补发；补发在后台线程里做
    （等公网 IP 最长 60 秒，不能堵面板启动）。
    """
    task_id = record["id"]
    params = spec["params"]
    result = successes[0]
    registry.set_result(task_id, {
        "instance_id": result.instance_id,
        "attempts": result.attempts,
        "releases": result.releases,
        "elapsed_seconds": round(result.elapsed_seconds, 1),
    })
    registry.append_log(
        task_id,
        f"抢机完成：实例 …{result.instance_id[-4:]}，"
        f"共尝试 {result.attempts} 次，"
        f"释放 {result.releases} 台 CPU 不符，"
        f"总耗时 {result.elapsed_seconds:.0f} 秒。"
        "（服务重启后恢复，抢机已完成）")
    registry.set_status(task_id, "done")

    def _notify_in_background():
        try:
            cli = OCIClient(profile=spec.get("profile") or "DEFAULT",
                            region=spec.get("region") or "ap-singapore-1")
        except Exception as exc:  # noqa: BLE001 - 客户端建不出就不补通知
            logger.warning("恢复抢机 %s：补发通知时建 OCI 客户端失败：%s",
                           task_id, exc)
            return
        _notify_grab_success(registry, task_id, cli, dict(params), result,
                             _resume_notify(spec))

    threading.Thread(target=_notify_in_background, daemon=True).start()


def _acquire_grab_resume_lock(tasks_path):
    """抢“抢机启动恢复”的排他锁（多 worker 防重复拉起）。

    用 fcntl.flock 对锁文件加非阻塞排他锁；拿到返回 True，
    拿不到返回 False。锁文件描述符存在模块级变量里，进程
    不退出就不释放——后启动的 worker 也拿不到，只能跳过。
    锁文件放在任务文件同目录（.grab_resume.lock）。
    拿锁失败或文件系统不支持时返回 False（宁可不恢复，
    也不重复拉起）；单 worker / 测试环境（无 tasks_file）
    不走这里。
    """
    global _GRAB_RESUME_LOCK_FD
    if _GRAB_RESUME_LOCK_FD is not None:
        return True
    lock_path = os.path.join(os.path.dirname(tasks_path),
                             ".grab_resume.lock")
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        logger.warning("抢机恢复锁文件打不开（%s），跳过恢复：%s",
                       lock_path, exc)
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _GRAB_RESUME_LOCK_FD = fd
    return True


# 抢机启动恢复的锁文件描述符（见 _acquire_grab_resume_lock）：
# 拿到锁的 worker 进程持有它直到退出，后启动的 worker 拿不到。
_GRAB_RESUME_LOCK_FD = None


def resume_interrupted_grabs(registry=None):
    """启动恢复（web lifespan 调用，代替 TASKS.recover()）。

    面板进程重启时：本来源还在跑的抢机任务按任务记录里的
    grab_spec 恢复重跑，其余本来源未结束任务按老规矩标为
    已中断；机器人端的任务绝不碰。已抢满台数的任务标记完成
    并补发成功通知；无规格或非本来源的抢机任务不恢复。

    多 worker 注意：uvicorn 以 --workers N 启动时每个 worker
    进程都会跑一遍 lifespan，若都恢复抢机会把同一任务拉起 N
    个重复线程（抢到时可能重复建机）。这里用排他文件锁抢
    “恢复权”：只拿到锁的那个 worker 恢复抢机，锁文件描述符
    保留到进程结束（模块级变量），后启动的 worker 拿不到锁
    就跳过，绝不重复拉起。
    """
    registry = registry or TASKS
    path = registry.tasks_file
    if not path:
        registry.recover()
        return
    if not _acquire_grab_resume_lock(path):
        logger.info("抢机启动恢复：另一 worker 已在恢复，本进程跳过。")
        return
    # P0-10：先把 tasks.json 里残留明文密码的 grab_spec 迁移成凭据
    # 引用格式；迁移失败不阻塞恢复（未迁移的规格恢复时仍兼容旧格式）。
    try:
        task_store.migrate_stored_grab_specs(path)
    except Exception as exc:  # noqa: BLE001 - 迁移失败不阻塞恢复
        logger.warning("grab_spec 明文迁移失败：%s", exc)
    records = task_store.load_records(path)
    resumable = []
    for record in records:
        if record.get("origin", "web") != "web":
            continue
        if record.get("kind") != "grab":
            continue
        if record.get("status") not in ("pending", "running"):
            continue
        spec = record.get("grab_spec")
        if not isinstance(spec, dict) or not spec.get("params"):
            continue
        # S3：启动/恢复任务时对 grab_spec 做 HMAC 验签；验签失败拒绝
        # 执行并记告警日志，任务标为 failed（绝不静默执行被篡改的规格）。
        if not verify_grab_spec(spec):
            logger.warning(
                "恢复抢机 %s：grab_spec 验签失败，拒绝执行（规格可能被篡改）",
                record["id"])
            registry.attach(record["id"])
            registry.set_status(record["id"], "failed")
            registry.append_log(
                record["id"],
                "重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。")
            continue
        resumable.append((record, spec))
    relaunch = []
    for record, spec in resumable:
        count = (spec["params"].get("count", 1) or 1)
        successes = [task_store.grab_success_from_dict(s)
                     for s in spec.get("successes", [])]
        if len(successes) >= count:
            _finish_resumed_grab(registry, record, spec, successes)
        else:
            relaunch.append((record, spec))
    task_store.recover_interrupted(
        path, "web", keep_ids=[r["id"] for r, _ in relaunch])
    for record, spec in relaunch:
        _relaunch_grab(registry, record, spec)


# ---------------- 引导卷恢复（停机换盘，原地恢复） ----------------

# Set of instance OCIDs currently being disk-swapped (only one swap task per instance at a time; the lock is independent from the bot process's lock, so swapping the same machine from both processes at once is the user's responsibility to avoid). 正在换盘的实例 OCID 集合（同一实例同时只允许一个换盘任务；与机器人进程的锁各自独立，跨进程同时换同一台需用户自行避免）。
_BOOTSWAP_RUNNING = set()
_BOOTSWAP_LOCK = threading.Lock()


def _run_bootswap(registry, task_id, cli, compartment_id, instance_id,
                  instance_name, backup_id, backup_name, notify):
    """换盘任务的线程体：跑 swap，进度进任务日志，结果双通道通知。"""
    registry.set_status(task_id, "running")

    def on_step(text):
        registry.append_log(task_id, text)

    try:
        result = swap_boot_volume(cli, compartment_id, instance_id,
                                  backup_id, on_step=on_step)
    except BootSwapError as exc:
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"换盘失败：{exc}")
        if notify:
            body = (f"❌ 实例「{instance_name}」引导卷恢复失败：{exc}\n"
                    + ("已换回旧盘。" if exc.rolled_back
                       else "回滚未完成，请在控制台手动处理。"))
            try:
                notify_dual(notify.get("token"), notify.get("chat_id"),
                            "💾 引导卷恢复失败", body, group="bootswap")
            except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
                registry.append_log(task_id, f"通知发送失败：{notify_exc}")
        return
    except Exception as exc:  # noqa: BLE001 - 线程里任何异常都要落到任务状态
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"换盘失败：{exc}")
        if notify:
            try:
                notify_dual(notify.get("token"), notify.get("chat_id"),
                            "💾 引导卷恢复失败",
                            f"❌ 实例「{instance_name}」引导卷恢复失败：{exc}",
                            group="bootswap")
            except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
                registry.append_log(task_id, f"通知发送失败：{notify_exc}")
        return
    finally:
        with _BOOTSWAP_LOCK:
            _BOOTSWAP_RUNNING.discard(instance_id)
    registry.set_result(task_id, {
        "instance_id": instance_id,
        "old_boot_volume_id": result.get("old_boot_volume_id"),
        "new_boot_volume_id": result.get("new_boot_volume_id"),
        "was_running": result.get("was_running"),
        "old_volume_deleted": result.get("old_volume_deleted"),
    })
    old_tail = (result.get("old_boot_volume_id") or "")[-4:]
    new_tail = (result.get("new_boot_volume_id") or "")[-4:]
    old_note = ("已删除，额度已释放" if result.get("old_volume_deleted")
                else "已拆下，自动删除失败，请手动删除")
    registry.append_log(
        task_id,
        f"换盘成功：新盘 …{new_tail}，旧盘 …{old_tail}（{old_note}）。")
    registry.set_status(task_id, "done")
    clear_cloud_report_cache()
    clear_quota_cache()
    if notify:
        body = (
            f"✅ 实例「{instance_name}」引导卷恢复成功。\n"
            f"备份：{backup_name}\n"
            f"新启动盘：…{new_tail}\n"
            f"旧启动盘：…{old_tail}（{old_note}）\n"
            + ("实例已重新开机。"
               if result.get("was_running") else "实例保持停止状态。"))
        try:
            notify_dual(notify.get("token"), notify.get("chat_id"),
                        "💾 引导卷恢复成功", body, group="bootswap")
        except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
            registry.append_log(task_id, f"通知发送失败：{notify_exc}")


def start_bootswap_task(registry, cli, compartment_id, instance_id,
                        instance_name, backup_id, backup_name,
                        notify=None):
    """注册换盘任务并开 daemon 线程跑，返回任务 ID。

    同一实例已有换盘或缩容任务在跑时抛 ValueError（调用方应转 409）。
    notify：双通道通知信息 {"token", "chat_id"}，为 None 时不通知。
    """
    with _BOOTSWAP_LOCK:
        if instance_id in _BOOTSWAP_RUNNING:
            raise ValueError("这台实例正在换盘，请等它完成后再试。")
        if instance_id in _BOOTSHRINK_RUNNING:
            raise ValueError("这台实例正在缩容，请等它完成后再试。")
        _BOOTSWAP_RUNNING.add(instance_id)
    task_id = registry.create(
        "bootswap", detail=f"引导卷恢复：{instance_name}")
    thread = threading.Thread(
        target=_run_bootswap,
        args=(registry, task_id, cli, compartment_id, instance_id,
              instance_name, backup_id, backup_name, notify),
        daemon=True)
    thread.start()
    return task_id


# ---------------- 启动盘缩容（停机换小盘，原地缩容） ----------------

# Set of instance OCIDs currently being boot-shrunk (only one shrink
# task per instance at a time; same cross-process caveat as
# _BOOTSWAP_RUNNING: the bot process has its own lock, so shrinking
# the same machine from both processes at once is the user's
# responsibility to avoid). 正在缩容的实例 OCID 集合（同一实例同时
# 只允许一个缩容任务；与 _BOOTSWAP_RUNNING 同款跨进程说明）。
_BOOTSHRINK_RUNNING = set()
_BOOTSHRINK_LOCK = threading.Lock()


def _run_bootshrink(registry, task_id, cli, compartment_id, instance_id,
                    instance_name, params, ssh_runner, notify):
    """缩容任务的线程体：跑 shrink，进度进任务日志，结果双通道通知。

    params：{new_boot_volume_id, old_boot_volume_id, backup_id,
    helper_instance_id, target_size_gb, delete_old_volume,
    delete_backup, expected_public_ip, ssh_port}。delete_backup=True 时后端只
    在开机验证通过后才删备份（验证没通过不删，备份是安全网）。
    ssh_port：第 ⑤ 步 SSH 探测端口（可选；不传时后端按默认端口 → 22 顺序探测，
    默认端口见 oci.dd_init.DD_SSH_PORT；实例记了端口时优先用记的端口）。
    线程里任何异常都要落到任务状态，不能静默消失。
    """
    registry.set_status(task_id, "running")

    def on_step(text):
        registry.append_log(task_id, text)

    try:
        if shrink_boot_volume is None:
            raise RuntimeError(
                "后端模块 oci.boot_shrink 未就绪，无法缩容")
        result = shrink_boot_volume(
            cli, compartment_id, instance_id,
            params["new_boot_volume_id"], params["old_boot_volume_id"],
            params["backup_id"], params["helper_instance_id"],
            ssh_runner, params["target_size_gb"],
            on_step=on_step,
            delete_old_volume=params.get("delete_old_volume", True),
            delete_backup=params.get("delete_backup", False),
            expected_public_ip=params.get("expected_public_ip"),
            ssh_port=params.get("ssh_port"))
    except BootShrinkError as exc:
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"缩容失败：{exc}")
        if notify:
            body = (f"❌ 实例「{instance_name}」启动盘缩容失败：{exc}\n"
                    + ("已换回旧盘。" if getattr(exc, "rolled_back", False)
                       else "回滚未完成，请在控制台手动处理。"))
            try:
                notify_dual(notify.get("token"), notify.get("chat_id"),
                            "💾 启动盘缩容失败", body, group="bootshrink")
            except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
                registry.append_log(task_id, f"通知发送失败：{notify_exc}")
        return
    except Exception as exc:  # noqa: BLE001 - 线程里任何异常都要落到任务状态
        registry.set_status(task_id, "failed")
        registry.append_log(task_id, f"缩容失败：{exc}")
        if notify:
            try:
                notify_dual(notify.get("token"), notify.get("chat_id"),
                            "💾 启动盘缩容失败",
                            f"❌ 实例「{instance_name}」启动盘缩容失败：{exc}",
                            group="bootshrink")
            except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
                registry.append_log(task_id, f"通知发送失败：{notify_exc}")
        return
    finally:
        with _BOOTSHRINK_LOCK:
            _BOOTSHRINK_RUNNING.discard(instance_id)
    result = result or {}
    registry.set_result(task_id, {
        "instance_id": instance_id,
        "old_boot_volume_id": result.get("old_boot_volume_id"),
        "new_boot_volume_id": result.get("new_boot_volume_id"),
        "rolled_back": result.get("rolled_back"),
        "old_volume_deleted": result.get("old_volume_deleted"),
        "public_ip": result.get("public_ip"),
        "target_size_gb": result.get("target_size_gb"),
    })
    old_tail = (result.get("old_boot_volume_id") or "")[-4:]
    new_tail = (result.get("new_boot_volume_id") or "")[-4:]
    target_gb = result.get("target_size_gb") or params.get("target_size_gb")
    old_note = ("已删除，额度已释放" if result.get("old_volume_deleted")
                else "已拆下，自动删除失败，请手动删除")
    registry.append_log(
        task_id,
        f"缩容成功：新盘 …{new_tail}（{target_gb}GB），"
        f"旧盘 …{old_tail}（{old_note}）。")
    registry.set_status(task_id, "done")
    clear_cloud_report_cache()
    clear_quota_cache()
    if notify:
        body = (
            f"✅ 实例「{instance_name}」启动盘缩容成功。\n"
            f"新启动盘：…{new_tail}（{target_gb}GB）\n"
            f"旧启动盘：…{old_tail}（{old_note}）")
        if result.get("public_ip"):
            body += f"\n公网 IP：{result['public_ip']}"
        if params.get("delete_backup"):
            body += "\n备份：已按设置在开机验证通过后删除。"
        else:
            body += "\n备份：已保留。"
        try:
            notify_dual(notify.get("token"), notify.get("chat_id"),
                        "💾 启动盘缩容成功", body, group="bootshrink")
        except Exception as notify_exc:  # noqa: BLE001 - 通知失败只记日志
            registry.append_log(task_id, f"通知发送失败：{notify_exc}")


def start_bootshrink_task(registry, cli, compartment_id, instance_id,
                          instance_name, params, ssh_runner, notify=None):
    """注册缩容任务并开 daemon 线程跑，返回任务 ID。

    params：{new_boot_volume_id, old_boot_volume_id, backup_id,
    helper_instance_id, target_size_gb, delete_old_volume,
    delete_backup, expected_public_ip}；delete_backup 默认 False
    （备份是安全网，只在开机验证通过后才删）。
    同一实例已有缩容或换盘任务在跑时抛 ValueError（调用方应转 409）。
    notify：双通道通知信息 {"token", "chat_id"}，为 None 时不通知。
    """
    with _BOOTSHRINK_LOCK:
        if instance_id in _BOOTSHRINK_RUNNING:
            raise ValueError("这台实例正在缩容，请等它完成后再试。")
        if instance_id in _BOOTSWAP_RUNNING:
            raise ValueError("这台实例正在换盘，请等它完成后再试。")
        _BOOTSHRINK_RUNNING.add(instance_id)
    try:
        task_id = registry.create(
            "bootshrink", detail=f"启动盘缩容：{instance_name}")
    except Exception:
        with _BOOTSHRINK_LOCK:
            _BOOTSHRINK_RUNNING.discard(instance_id)
        raise
    thread = threading.Thread(
        target=_run_bootshrink,
        args=(registry, task_id, cli, compartment_id, instance_id,
              instance_name, params, ssh_runner, notify),
        daemon=True)
    thread.start()
    return task_id


# ---------------- 抢机计划（定时抢机） ----------------

def validate_cron(expr):
    """校验 cron 表达式是否合法（标准 5 段 crontab，如 "0 2 * * *"）。

    用 APScheduler 自身的 CronTrigger.from_crontab 校验（croniter 未装，
    不引入新依赖）。合法返回去掉首尾空白的表达式；非法抛 ValueError
    （带 APScheduler 的原始报错原因）。
    APScheduler 未安装时直接抛 ValueError 提示安装依赖。

    间隔下限（2026-11-29 审计）：两次触发间隔 < 5 分钟直接拒绝。
    每分钟抢机等于对 OCI 做高频轮询，既容易撞上 OCI 限流，也会让
    误配的计划在后台不停建机；5 分钟是抢机场景的合理下限。
    """
    if CronTrigger is None:
        raise ValueError(
            "APScheduler 未安装，无法校验 cron 表达式："
            "请先 pip install apscheduler")
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("cron 表达式不能为空（标准 5 段，如 \"0 2 * * *\"）")
    expr = expr.strip()
    try:
        trigger = CronTrigger.from_crontab(expr)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"cron 表达式无效：{expr!r}（{exc}）")
    _check_cron_min_interval(trigger, expr)
    return expr


def _check_cron_min_interval(trigger, expr):
    """两次触发间隔 < 5 分钟时抛 ValueError（validate_cron 内部用）。"""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    try:
        first = trigger.get_next_fire_time(None, now)
        second = trigger.get_next_fire_time(first, first) if first else None
    except Exception as exc:  # noqa: BLE001 - 算不出间隔时按非法处理
        raise ValueError(f"cron 表达式无效：{expr!r}（{exc}）")
    if first is None or second is None:
        raise ValueError(f"cron 表达式无效：{expr!r}（算不出下次触发时间）")
    interval = (second - first).total_seconds()
    if interval < 5 * 60:
        raise ValueError(
            f"cron 间隔过短：{expr!r} 每 {interval:.0f} 秒触发一次，"
            "最短间隔为 5 分钟")


class GrabberPlanRegistry:
    """抢机计划注册表：存 DATA_DIR/grabber_plans.json。

    计划字段：id / cron / shape / ocpus / memory_gb / enabled，
    外加可选字段 profile / availability_domain / image_id / subnet_id /
    display_name / ssh_keys_file / target_cpu（缺了就用 PLAN_DEFAULTS）。

    注意：本注册表不做内存缓存，每次操作都重新读文件——Telegram
    机器人与 Web 面板是两个进程，共用同一个计划文件，读文件才能
    互相看到对方的修改（hosts.py 的 hosts.json 也是这个模式）。
    """

    def _persist_path(self):
        """计划文件路径（每次都从 config 读 DATA_DIR，方便测试替换）。"""
        return os.path.join(config.DATA_DIR, "grabber_plans.json")

    def _load_with_status(self):
        """读计划文件，返回 (plans, status)。

        status：ok（验签通过）/ legacy（签名上线前写下的无签名旧文件，
        已告警一次并自动重签）/ tampered（信封缺失或验签失败，或签名
        上线后出现的裸 list，拒绝加载）/ corrupt（JSON 损坏或结构异常）/
        missing（文件不存在）。
        篡改与损坏时返回 []（fail-closed：调度器不执行来路不明的计划）。
        """
        global _LEGACY_PLANS_WARNED
        try:
            with open(self._persist_path(), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return [], "missing"
        except (OSError, ValueError):
            logger.warning("grabber_plans.json 读取失败（损坏或不可读），"
                           "已拒绝加载全部计划。")
            return [], "corrupt"
        if isinstance(data, list):
            # L1（v2.29.2）：裸 list 只在文件 mtime 早于签名功能上线
            # 时间时才算合法旧文件、告警一次并自动重签；签名上线后
            # 才出现的裸 list 是降级篡改，按 tampered 拒绝、不重签。
            try:
                mtime = os.path.getmtime(self._persist_path())
            except OSError:
                mtime = None
            if mtime is None or mtime >= _PLAN_SIGNING_CUTOFF:
                logger.warning(
                    "grabber_plans.json 是无签名的裸 list，且文件修改"
                    "时间不在签名功能上线（2026-11-30）之前，按篡改"
                    "处理，已拒绝加载全部计划。")
                return [], "tampered"
            plans = [p for p in data if isinstance(p, dict)]
            if not _LEGACY_PLANS_WARNED:
                _LEGACY_PLANS_WARNED = True
                logger.warning(
                    "grabber_plans.json 是无签名的旧文件（共 %d 条计划），"
                    "已自动重签纳入签名保护；请确认文件未被篡改。",
                    len(plans))
            try:
                self._save(plans)
            except OSError:
                logger.warning("grabber_plans.json 旧文件自动重签写盘失败，"
                               "本次仍按旧内容执行，下次加载会再次尝试重签。")
            return plans, "legacy"
        if not verify_plans_envelope(data):
            logger.warning(
                "grabber_plans.json 验签失败（缺失签名或内容被篡改），"
                "已拒绝加载全部计划。")
            return [], "tampered"
        plans = [p for p in data["plans"] if isinstance(p, dict)]
        return plans, "ok"

    def _load(self):
        """读计划文件，返回计划列表；验签失败/损坏/不存在返回 []。"""
        plans, _status = self._load_with_status()
        return plans

    def _save(self, plans):
        """把计划列表写回文件（带 HMAC 签名的信封；flock + 临时文件
        + os.replace + 0600，见 web/security.py atomic_write_json；
        防并发写丢与权限窗口）。"""
        atomic_write_json(self._persist_path(),
                          _sign_plans_envelope(plans))

    def list(self):
        """全部计划（按添加顺序）。"""
        return self._load()

    def get(self, plan_id):
        """按 id 取计划；不存在返回 None。"""
        for plan in self._load():
            if plan.get("id") == plan_id:
                return plan
        return None

    def add(self, cron, shape, ocpus, memory_gb, enabled=True, **extra):
        """新增一条计划，返回完整计划字典。

        cron 非法、shape 不在 PLAN_SHAPES 里、ocpus/memory_gb 超出
        免费额度范围时抛 ValueError。extra 里的可选字段原样存入
        （只保留白名单字段，其余丢弃）。
        """
        cron = validate_cron(cron)
        if shape not in PLAN_SHAPES:
            raise ValueError(
                f"shape 只能是 {', '.join(PLAN_SHAPES)}，收到 {shape!r}")
        try:
            ocpus = int(ocpus)
            memory_gb = int(memory_gb)
        except (TypeError, ValueError) as exc:
            raise ValueError("ocpus / memory_gb 必须是整数") from exc
        if not 1 <= ocpus <= PLAN_MAX_OCPUS:
            raise ValueError(
                f"ocpus 必须在 1-{PLAN_MAX_OCPUS} 之间，收到 {ocpus}")
        if not 1 <= memory_gb <= PLAN_MAX_MEMORY_GB:
            raise ValueError(
                f"memory_gb 必须在 1-{PLAN_MAX_MEMORY_GB} 之间，"
                f"收到 {memory_gb}")
        if extra.get("ssh_keys_file") is not None:
            # M9：建计划时先校验路径形态与敏感目录（存在性与公钥内容
            # 留给触发时校验，密钥文件可能在计划创建后才配好）。
            _validate_plan_ssh_keys_file(extra["ssh_keys_file"],
                                         require_exists=False)
        plans = self._load()
        # id = the largest numeric suffix among existing plans + 1 (a deleted plan's id is never reused). id 按已有计划的最大数字后缀 +1（删过计划也不会重用 id）。
        max_num = 0
        for plan in plans:
            digits = "".join(ch for ch in str(plan.get("id", ""))
                             if ch.isdigit())
            if digits:
                max_num = max(max_num, int(digits))
        plan = {
            "id": f"p{max_num + 1}",
            "cron": cron,
            "shape": shape,
            "ocpus": ocpus,
            "memory_gb": memory_gb,
            "enabled": bool(enabled),
            "created_at": time.time(),
        }
        for key in ("profile", "availability_domain", "image_id",
                    "subnet_id", "display_name", "ssh_keys_file",
                    "target_cpu"):
            if extra.get(key) is not None:
                plan[key] = extra[key]
        plans.append(plan)
        self._save(plans)
        return plan

    def delete(self, plan_id):
        """删除计划；不存在返回 False。"""
        plans = self._load()
        kept = [p for p in plans if p.get("id") != plan_id]
        if len(kept) == len(plans):
            return False
        self._save(kept)
        return True

    def set_enabled(self, plan_id, enabled):
        """开关计划；不存在返回 None，否则返回更新后的计划字典。"""
        plans = self._load()
        for plan in plans:
            if plan.get("id") == plan_id:
                plan["enabled"] = bool(enabled)
                self._save(plans)
                return plan
        return None

    def reset(self):
        """清空全部计划（测试用）。"""
        self._save([])


# Global grabber-plan registry (shared within one process; multi-process sync goes through the file). 全局抢机计划注册表（单进程内共享；多进程靠文件同步）。
PLANS = GrabberPlanRegistry()


# ---------------- 抢机计划调度器（APScheduler） ----------------

_scheduler = None
_scheduler_lock = threading.Lock()
# Prefix for plan job ids (sync only touches jobs with this prefix, never plans-refresh). 计划 job 的 id 前缀（同步时只动带此前缀的 job，不动 plans-refresh）。
_PLAN_JOB_PREFIX = "plan-"
# Id of the periodic sync job (re-reads plans from the file every minute and syncs the job list). 定时同步 job 的 id（每分钟从文件重读计划，同步 job 列表）。
_PLANS_REFRESH_JOB_ID = "plans-refresh"


def _plan_job_id(plan_id):
    """某计划在调度器里的 job id。"""
    return f"{_PLAN_JOB_PREFIX}{plan_id}"


def _plan_grab_params(plan):
    """把计划转成 start_grab_task 需要的 params（缺的字段补默认值）。

    display_name 没填时用 PLAN_DEFAULTS 的 display_name + 计划 id，
    避免多条计划抢出的实例重名。
    """
    display_name = plan.get("display_name") or (
        f"{PLAN_DEFAULTS['display_name']}-{plan['id']}")
    params = {
        "availability_domain": plan.get("availability_domain")
                               or PLAN_DEFAULTS["availability_domain"],
        "shape": plan["shape"],
        "image_id": plan.get("image_id") or PLAN_DEFAULTS["image_id"],
        "subnet_id": plan.get("subnet_id") or PLAN_DEFAULTS["subnet_id"],
        "display_name": display_name,
        "ssh_keys_file": plan.get("ssh_keys_file")
                         or PLAN_DEFAULTS["ssh_keys_file"],
        "target_cpu": plan.get("target_cpu", PLAN_DEFAULTS["target_cpu"]),
        "ocpus": plan.get("ocpus"),
        "memory_gb": plan.get("memory_gb"),
    }
    return params


# 形状 -> 镜像架构（计划触发时 PLAN_DEFAULTS 跨区解析用；与
# web/routes/create.py 的 _SHAPE_ARCH 同表）。
_PLAN_SHAPE_ARCH = {
    "VM.Standard.A1.Flex": "aarch64",
    "VM.Standard.E2.1.Micro": "x86_64",
}


def _resolve_plan_image(cli, compartment_id, plan, params, plan_region):
    """计划触发时的镜像区域解析（v2.37.0）。

    计划没填 image_id 时 params 里的镜像来自 PLAN_DEFAULTS（主区
    默认值）：若它是另一区的真实 OCID，按计划区域现查该区域镜像
    （oci/images.py），查不到抛 ValueError（触发失败，不启动抢机，
    不静默回落到异区镜像）。计划显式填了 image_id 时不动它，
    仍由 _validate_plan_runtime 的 validate_image_region 校验；
    PLAN_DEFAULTS 还是占位符（未配置）时也不动，仍由
    _validate_plan_runtime 按占位符拒绝。
    """
    if plan.get("image_id"):
        return
    default_image = PLAN_DEFAULTS.get("image_id") or ""
    default_region = image_region(default_image)
    if default_region is None or default_region == (plan_region or ""):
        return
    arch = _PLAN_SHAPE_ARCH.get(plan.get("shape"))
    if arch is None:
        return
    params["image_id"] = resolve_region_image_id(
        cli, compartment_id, plan_region, arch,
        fallback_image_id=default_image)


def _validate_plan_runtime(plan, profile, params):
    """计划触发时的重校验（S3，2026-11-29 审计；M9，2026-11-30 审计）：

      - profile 必须属于已配置账号（config.PROFILES）；
      - image_id / subnet_id 必须是非占位符的有效 OCID 形状
        （ocid1.image.oc1.. / ocid1.subnet.oc1..，且不是部署占位符
        "ocid1.*.oc1..xxxxxxxx"）；
      - shape / ocpus / memory_gb 做与 add() 相同的范围校验
        （只允许 PLAN_SHAPES 里的两个免费形状，ocpus 1-4、
        memory_gb 1-24GB）——防计划文件被改后按篡改规格建机；
      - ssh_keys_file 必须是已存在的 .pub 公钥文件且不在系统
        敏感目录（见 _validate_plan_ssh_keys_file）；
      - 租户归属：image/subnet 的 compartment 归属由 OCI 在实际
        launch 时强制校验（OCI 对不属于该租户的资源返回
        NotAuthorized/NotFound，任务失败且不建机）；本函数做触发前
        的结构校验，拦住占位符与错配的 profile，避免无效触发。

    不通过抛 ValueError（调用方捕获后只打印，不让调度器线程崩掉）。
    """
    if profile not in config.PROFILES:
        raise ValueError(f"抢机计划的账号 {profile!r} 未配置")
    for field, prefix in (("image_id", "ocid1.image.oc1.."),
                          ("subnet_id", "ocid1.subnet.oc1..")):
        value = params.get(field) or ""
        if not isinstance(value, str) or not value.startswith(prefix):
            raise ValueError(
                f"抢机计划的 {field} 无效：{value!r}（应为 {prefix} 开头的 OCID）")
        if value.endswith("xxxxxxxx") or "xxxxxxxx" in value:
            raise ValueError(
                f"抢机计划的 {field} 还是部署占位符，未配置真实值")
    # v2.32.3：镜像区域与任务区域一致性校验（镜像是区域性的，跨区
    # 镜像 launch 会报 ResourceNotFound）。计划的区域取 profile 的主区。
    validate_image_region(params.get("image_id"),
                          config.get_profile_config(profile)["region"])
    if plan.get("shape") not in PLAN_SHAPES:
        raise ValueError(
            f"抢机计划的 shape 无效：{plan.get('shape')!r}"
            f"（只允许 {', '.join(PLAN_SHAPES)}）")
    try:
        ocpus = int(plan.get("ocpus"))
        memory_gb = int(plan.get("memory_gb"))
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "抢机计划的 ocpus / memory_gb 必须是整数") from exc
    if not 1 <= ocpus <= PLAN_MAX_OCPUS:
        raise ValueError(
            f"抢机计划的 ocpus 必须在 1-{PLAN_MAX_OCPUS} 之间，"
            f"收到 {ocpus}")
    if not 1 <= memory_gb <= PLAN_MAX_MEMORY_GB:
        raise ValueError(
            f"抢机计划的 memory_gb 必须在 1-{PLAN_MAX_MEMORY_GB} 之间，"
            f"收到 {memory_gb}")
    _validate_plan_ssh_keys_file(params.get("ssh_keys_file"),
                                 require_exists=True)


def _record_plan_failure(plan_id, message):
    """计划触发被拒时在任务列表里记一条 failed 任务（M9）。

    验签失败 / 触发校验失败都没有抢机任务可记；单独建一条
    plan 任务标 failed，让面板上看得到“计划被拦住了”，而不是
    静默跳过。写盘失败只记日志，不让调度器线程崩掉。
    """
    try:
        task_id = TASKS.create("plan", detail=message)
        TASKS.append_log(task_id, message)
        TASKS.set_status(task_id, "failed")
    except Exception as exc:  # noqa: BLE001 - 记失败任务本身不能崩调度器
        logger.warning("抢机计划 %s 的失败任务记录写盘失败：%s",
                       plan_id, type(exc).__name__)


def _run_plan_job(plan_id):
    """计划触发时的回调：复用 start_grab_task 启动抢机任务。

    由 APScheduler 在调度器线程里调用。计划被删/被停用、或同一计划
    已有抢机任务在跑时直接跳过（不重复抢机）。异常只记到任务日志
    体系外：这里没有任务可记，打印到标准输出供 systemd 日志查看。
    触发前重校验 profile / image_id / subnet_id（见
    _validate_plan_runtime），不通过不启动抢机。
    M9：计划文件验签失败时拒绝执行并记一条 failed 任务（不静默跳过）。
    v2.29.0 A4：文件损坏（corrupt）时同样记一条 failed 任务——
    此前只有 tampered 记任务，corrupt 时 plan 查不到直接静默
    跳过，面板上看不到“计划被拦住了”。
    """
    plans, status = PLANS._load_with_status()
    if status in ("tampered", "corrupt"):
        message = (("抢机计划文件验签失败（缺失签名或内容被篡改），"
                    if status == "tampered"
                    else "抢机计划文件损坏（JSON 损坏或结构异常），")
                   + f"已拒绝执行计划 {plan_id}。")
        logger.warning(message)
        print(message)
        _record_plan_failure(plan_id, message)
        return
    plan = next((p for p in plans if p.get("id") == plan_id), None)
    if plan is None or not plan.get("enabled"):
        return
    marker = f"抢机计划 {plan_id}"
    for task in TASKS.list():
        if (task.get("kind") == "grab"
                and task.get("status") in ("pending", "running")
                and marker in (task.get("detail") or "")):
            print(f"抢机计划 {plan_id} 已有抢机任务在跑，本次触发跳过。")
            return
    try:
        profile = plan.get("profile") or config.DEFAULT_PROFILE
        cfg = config.get_profile_config(profile)
        cli = OCIClient(profile=profile, region=cfg["region"])
        params = _plan_grab_params(plan)
        # v2.37.0：PLAN_DEFAULTS 的镜像是主区默认值，计划区域与之
        # 不符时按计划区域现查镜像（不要留一条只用新加坡镜像的老路）。
        _resolve_plan_image(cli, cfg["compartment_id"], plan, params,
                            cfg["region"])
        _validate_plan_runtime(plan, profile, params)
        # The detail prefix carries the plan id, so the dedup check above can recognize a running task of the same plan. detail 前缀带计划 id，供上面的去重判断识别同一计划的在跑任务。
        start_grab_task(TASKS, cli, cfg["compartment_id"], params,
                        detail_prefix=marker)
    except Exception as exc:  # noqa: BLE001 - 调度器线程里异常不能外泄
        print(f"抢机计划 {plan_id} 触发失败：{exc}")


def _sync_plan_jobs_locked():
    """按当前计划文件同步调度器里的计划 job（调用方需持有锁）。

    只动 id 带 plan- 前缀的 job（plans-refresh 同步 job 本身不动）。
    启用的计划各注册一个 cron job；停用/删除的计划 job 被移除。
    """
    if _scheduler is None:
        return
    for job in _scheduler.get_jobs():
        if job.id.startswith(_PLAN_JOB_PREFIX):
            _scheduler.remove_job(job.id)
    for plan in PLANS.list():
        if not plan.get("enabled"):
            continue
        try:
            # validate_cron 同时校验合法性与最短间隔（<5 分钟跳过）。
            trigger = CronTrigger.from_crontab(
                validate_cron(plan["cron"]))
        except (ValueError, TypeError, KeyError):
            # When the plan file is hand-edited into a broken state, skip that plan instead of crashing the scheduler. 计划文件被手工改坏时跳过该计划，不让调度器崩掉。
            print(f"抢机计划 {plan.get('id')} 的 cron 无效，已跳过："
                  f"{plan.get('cron')!r}")
            continue
        _scheduler.add_job(_run_plan_job, trigger=trigger,
                           args=[plan["id"]],
                           id=_plan_job_id(plan["id"]),
                           replace_existing=True)


def refresh_plan_scheduler():
    """按当前计划文件重新同步调度器里的 job（增/删/开关计划后调用）。

    调度器未启动时什么都不做。
    """
    with _scheduler_lock:
        _sync_plan_jobs_locked()


def start_plan_scheduler():
    """启动抢机计划调度器（幂等，重复调用返回同一个调度器）。

    按当前启用的计划注册 cron job，另注册一个每分钟的同步 job
    （Telegram 机器人改了计划文件后，面板调度器 1 分钟内跟上）。
    APScheduler 未安装时打印警告并返回 None。
    """
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None:
            return _scheduler
        if BackgroundScheduler is None or CronTrigger is None:
            print("警告：APScheduler 未安装，抢机计划调度器无法启动，"
                  "请先 pip install apscheduler。")
            return None
        _scheduler = BackgroundScheduler()
        _sync_plan_jobs_locked()
        _scheduler.add_job(
            refresh_plan_scheduler, "interval",
            seconds=PLAN_SYNC_INTERVAL_SECONDS,
            id=_PLANS_REFRESH_JOB_ID, replace_existing=True)
        _scheduler.start()
        return _scheduler


def stop_plan_scheduler():
    """停止抢机计划调度器（面板关闭与测试用）。"""
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None:
            _scheduler.shutdown(wait=False)
            _scheduler = None
