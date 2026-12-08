#!/usr/bin/env python3
"""OCI 抢机循环：反复尝试创建实例，直到抢到为止。

原创实现，参考 ~/workspace/oracle-billing/e2_provision_orchestrator.py 里
已验证的流程编写。

流程要点（已验证）：
  - 创建用 `oci compute instance launch --no-retry`（OCI CLI 默认内部重试会把
    单次调用拖到约 110 秒，加 --no-retry 后约 5.6 秒）。
  - 创建前先按显示名查已有实例，防某次创建成功但响应丢失导致重复建。
  - 无容量（OutOfCapacityError）时等 interval +/- jitter 再试（默认 25 +/- 5 秒，
    也可在构造时用 min_delay/max_delay 指定区间，见 Grabber.__init__）。
  - 429 限流（RateLimitError）时指数退避：60 -> 120 -> 240 -> 480 -> 600 秒上限。
  - 配额不足（QuotaExceededError）时先核实再停抢：按形状分开核实——
    E2.1.Micro（AMD）核实 standard-e2-micro-core-count，A1.Flex（ARM）
    核实 standard-a1-core-count 与 standard-a1-memory-count（都走
    Limits API）；硬盘走额度页算法，现算未删启动盘总量对照 200GB
    免费上限（Limits API 的 total-storage-gb 是 61TB 服务上限，
    不是免费额度，不能用它核实硬盘）。三项都有余量时视为 OCI 侧
    同步延迟误报，继续抢（连续误报超上限才停）；任一项真用完或
    核实失败时停下并通知。
  - 抢到后如设了 target_cpu（单个子串或子串列表），用 cpu_check_hook
    查 CPU 型号；型号不在列表里就终止实例（--preserve-boot-volume
    false 永久删引导卷）+ 通知 + 继续抢；查不到型号（hook 返回
    None 或抛异常）时暂留实例不释放，通知里写明请人工核对。
  - run() 默认有总时长上限（RUN_MAX_TOTAL_SECONDS，12 小时）与最多
    尝试次数上限（RUN_MAX_ATTEMPTS，1440 次），到限即停并记 timeout
    事件；两者都可在 run() 调用时覆盖，传 float("inf") 关闭某项上限。
  - 实例已建但后续步骤（保留 IP 绑定、取公网 IP、CPU 不符释放）失败
    时，先尝试终止该实例（终止失败发 orphan_cleanup_failed 事件告警），
    随后抛 GrabOrphanedInstanceError：消息里只写 OCID 末 4 位，完整
    OCID 在异常的 .instance_id 上，供调用方写入任务记录。
  - Flex 形状（如 VM.Standard.A1.Flex）可用 ocpus/memory_gb 指定核数内存，
    以 --shape-config '{"ocpus":N,"memoryInGBs":M}' 传给 launch；固定规格形状
    （如 VM.Standard.E2.1.Micro）永远不传 shape-config。
  - 启动脚本（user_data）写进临时文件后以 --user-data-file 传给 launch；
    任务结束（run() 返回或抛异常）时自动删除临时文件。

OCI CLI 参数探查结论（CLI 3.96.3，`oci compute instance launch --help`）：
  - --shape-config：支持（COMPLEX TYPE，传 JSON 字符串）。
  - --boot-volume-size-in-gbs：支持（INTEGER）。
  - --assign-public-ip：支持（BOOLEAN）。
  - --assign-ipv6：不存在；IPv6 分配的实际参数名是 --assign-ipv6-ip
    （BOOLEAN，子网须支持 IPv6），assign_ipv6=True 时传它。
  - --user-data-file：支持（FILENAME，cloud-init 脚本/配置文件的路径）。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（~/oci_config，旧部署回退 ~/.oci/config）与 key_file
    完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID 一律用占位符，绝不写进代码。
  - 通知通过 on_event 回调交给调用方（Bark / Telegram 等），模块本身不依赖
    任何通知渠道；SSH 查 CPU 通过 cpu_check_hook 注入，模块本身不依赖 SSH。

用法示例（占位符）：
    from oci.client import OCIClient
    from oci.grabber import Grabber, TARGET_CPU

    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    grabber = Grabber(
        cli, compartment_id="ocid1.tenancy.oc1..xxxxxxxx",
        availability_domain="xxxx:AP-SINGAPORE-1-AD-1",
        shape="VM.Standard.E2.1.Micro",
        image_id="ocid1.image.oc1.ap-singapore-1.xxxxxxxx",
        subnet_id="ocid1.subnet.oc1.ap-singapore-1.xxxxxxxx",
        display_name="my-instance",
        ssh_keys_file="/path/to/keys.pub",
        target_cpu=TARGET_CPU,
        on_event=lambda event, msg: print(event, msg),
    )
    grabber.cpu_check_hook = lambda instance_id, ip: "AMD EPYC 7J13"
    result = grabber.run()
    print(result.instance_id, result.attempts, result.releases)

    A1.Flex 指定核数内存 + 启动脚本的示例：
    grabber = Grabber(
        cli, compartment_id="ocid1.tenancy.oc1..xxxxxxxx",
        availability_domain="xxxx:AP-SINGAPORE-1-AD-1",
        shape="VM.Standard.A1.Flex",
        image_id="ocid1.image.oc1.ap-singapore-1.xxxxxxxx",
        subnet_id="ocid1.subnet.oc1.ap-singapore-1.xxxxxxxx",
        display_name="a1-instance",
        ssh_keys_file="/path/to/keys.pub",
        ocpus=4, memory_gb=24, boot_volume_size_gbs=100,
        assign_public_ip=True, assign_ipv6=False,
        user_data="#!/bin/bash\necho hello",
        min_delay=20, max_delay=50,
    )
"""

import json
import os
import random
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from oci.client import OCIError, OutOfCapacityError, QuotaExceededError, RateLimitError
from oci.network import (bind_reserved_ip, ensure_ipv6_for_instance,
                         ensure_ipv6_for_subnet)
from oci.quota import get_boot_volume_usage

# ================= 配置区（改这里） =================
# Grab poll interval (seconds): wait this long before retrying when there is no capacity. One API call takes ~6s + ~2s of checks, so a full round is ~30s. 抢机轮询间隔（秒）：无容量时等这么久再试。API 约 6 秒 + 检查约 2 秒，整轮约 30 秒。
CREATE_INTERVAL = 25
# Grab jitter range (seconds): the actual interval is CREATE_INTERVAL +/- CREATE_JITTER, i.e. 20-30s random, so a fixed rhythm does not get rate-limited. 抢机抖动范围（秒）：实际间隔为 CREATE_INTERVAL +/- CREATE_JITTER，即 20~30 秒随机，避免固定节律被限流。
CREATE_JITTER = 5
# Initial wait (seconds) for 429 rate-limit exponential backoff, doubling each time. 429 限流指数退避的初始等待（秒），每次翻倍。
BACKOFF_INITIAL = 60
# Cap (seconds) for 429 rate-limit exponential backoff. 429 限流指数退避的上限（秒）。
BACKOFF_MAX = 600
# Default target CPU model (for E2 grabbing: keep only AMD EPYC 7J13). 默认目标 CPU 型号（E2 抢机用：只留 AMD EPYC 7J13 的）。
TARGET_CPU = "7J13"
# Wait for public IP assignment: max polls x interval seconds (default 30 x 20s = 10 minutes). 等公网 IP 分配：最多查多少次、每次间隔多少秒（默认 30 次 x 20 秒 = 10 分钟）。
PUBLIC_IP_MAX_POLLS = 30
PUBLIC_IP_POLL_INTERVAL = 20
# Wait for instance termination: max polls x interval seconds (default 40 x 15s = 10 minutes). 等实例终止：最多查多少次、每次间隔多少秒（默认 40 次 x 15 秒 = 10 分钟）。
TERMINATE_MAX_POLLS = 40
TERMINATE_POLL_INTERVAL = 15
# Anti-duplicate-build window (seconds): a same-name instance only counts as "last build succeeded but the response was lost" when created within this window (default 15 minutes). Instance names are now date-format (AMD_YYYY-MM-DD), so a same-name old instance was built earlier and must not be mistaken for the new one. 防重复建的时间窗（秒）：同名实例只有在最近这么久内创建的才算“上次创建成功但响应丢失”（默认 15 分钟）。实例名改成日期格式（AMD_YYYY-MM-DD）后，同名旧实例是之前建的，不能误当新开的。
DEDUP_WINDOW_SECONDS = 900
# Anti-duplicate-build only recognizes "live" instances: a TERMINATED / STOPPED / TERMINATING same-name instance is not "last build succeeded but response lost"; reusing it would return a dead machine as a successful grab (a real case: a test machine terminated within 15 minutes was reused in round two, and backup creation then failed with "boot volume already Terminated"). When the state cannot be read, stay conservative as before (treat it as live; do not risk a duplicate build). 防重复建只认“活着”的实例：已终止 / 停止 / 删除中的同名实例不是“上次创建成功但响应丢失”，复用它会把一台死机当成抢机成功返回（实测：第二轮验证复用了 15 分钟内被终止的测试机，导致备份创建报“启动卷已是 Terminated”）。状态查不到时按旧行为保守处理（认作活着，不冒险重复建）。
DEDUP_LIVE_STATES = frozenset({"RUNNING", "PROVISIONING", "STARTING"})
# Shape -> [(Limits service, limit name, need)] for the compute part of quota verification. need is an int (fixed amount) or the name of a Grabber attribute holding this launch's amount (None counts as 1). Only shapes whose limits were verified against the live Limits API are listed; an unlisted shape keeps the old behavior (stop at once). 形状 -> [（Limits 服务名，配额名，需要量）]，核实计算配额用的部分：需要量是整数（固定量）或 Grabber 属性名（本次要用的量，None 按 1 算）。只列已在真实 Limits API 上核实过的形状（2026-11-28 新加坡实测：e2-micro-core-count 可用 2，a1-core-count 可用 247，a1-memory-count 可用 1653），未列出的形状保持旧行为（立即停抢）。
SHAPE_COMPUTE_QUOTA_LIMITS = {
    "VM.Standard.E2.1.Micro": [
        ("compute", "standard-e2-micro-core-count", 1),
    ],
    "VM.Standard.A1.Flex": [
        ("compute", "standard-a1-core-count", "ocpus"),
        ("compute", "standard-a1-memory-count", "memory_gb"),
    ],
}
# Max consecutive transient LimitExceeded errors (quota check still shows room) before giving up. 连续几次“核实有余量但仍报超限”后放弃（防无限循环）。
QUOTA_TRANSIENT_MAX = 3
# New reserved IP created at boot time gets this suffix on the instance display name (e.g. ARM_2026-12-08-ip), so the IP is traceable to its instance in the OCI console. 开机时新建保留 IP 的显示名后缀（实例名 + 该后缀，如 ARM_2026-12-08-ip），控制台里能一眼看出这个 IP 属于哪台实例。
RESERVED_IP_DISPLAY_NAME_SUFFIX = "-ip"
# Default total time cap (seconds) for one run() call: 12 hours. A grab loop with no cap can run for days behind 429 backoff (up to 600s each); the cap stops it with a clear "timeout" event. Pass max_total_seconds=float("inf") to run() to disable it. 单次 run() 的默认总时长上限（秒）：12 小时。没有上限的抢机循环会在 429 退避（单次最长 600 秒）下跑数天；到限即停并记 timeout 事件。run() 传 max_total_seconds=float("inf") 可关闭。
RUN_MAX_TOTAL_SECONDS = 12 * 3600
# Default max attempts for one run() call: 1440 (about 12 hours at the ~30s minimum round time). Second guard next to the time cap. 单次 run() 的默认最多尝试次数：1440（按每轮最短约 30 秒算，约 12 小时），总时长上限之外的第二道防线。
RUN_MAX_ATTEMPTS = 1440
# =====================================================


@dataclass
class GrabResult:
    """抢机完成后的结果（含统计，供调用方通知时用，如“共尝试 N 次，总耗时 T”）。"""

    instance_id: str  # OCID of the finally kept instance. 最终保留的实例 OCID。
    attempts: int  # Attempt count (including the attempt that directly reused a same-name instance). 尝试次数（含直接复用同名实例的那次）。
    releases: int  # Instances released for the wrong CPU. 因 CPU 不对而释放的实例数。
    elapsed_seconds: float  # Total time (seconds) from run() start until the grab. 从 run() 开始到抢到的总耗时（秒）。
    cpu_model: str | None = None  # CPU model measured by the guard SSH check (e.g. "AMD EPYC 7J13"); None when unverified. 抢机时 guard SSH 实测的 CPU 型号（如 "AMD EPYC 7J13"），未验明时为 None。


class GrabCancelledError(RuntimeError):
    """抢机被用户取消（stop_event 置位）。"""


class GrabOrphanedInstanceError(RuntimeError):
    """实例已创建、但后续步骤失败：异常本身带完整 OCID。

    str(exc) 里只写 OCID 末 4 位（日志/通知脱敏）；完整 OCID 存在
    .instance_id 上，供调用方写入任务记录（任务记录存完整 OCID，
    日志里仍只留末 4 位）。cleanup_attempted 表示终止清理是否已经
    尝试过——尝试过就不再自动重试，避免一次失败拖出第二个 10 分钟
    等待窗口。
    """

    def __init__(self, message, instance_id, cleanup_attempted=False):
        super().__init__(message)
        self.instance_id = instance_id
        self.cleanup_attempted = cleanup_attempted


class Grabber:
    """抢机循环：反复 launch，直到抢到符合要求的实例。"""

    def __init__(self, cli, compartment_id, availability_domain, shape,
                 image_id, subnet_id, display_name, ssh_keys_file,
                 target_cpu=None, on_event=None, stop_event=None,
                 ocpus=None, memory_gb=None, boot_volume_size_gbs=None,
                 assign_public_ip=True, assign_ipv6=False, user_data=None,
                 min_delay=None, max_delay=None,
                 reserved_ip_id=None, reserved_ip_create=False):
        """参数：
        cli: OCIClient 实例（认证由 OCI CLI 自己处理）。
        compartment_id / availability_domain / shape / image_id / subnet_id:
            创建实例所需的 OCID / AD / 形状（调用方传真实值，不要写进本文件）。
        display_name: 实例显示名；创建前按它查已有实例，防重复建。
        ssh_keys_file: SSH 公钥文件路径（传给 --ssh-authorized-keys-file）。
            None / 空字符串时不传该参数（不用公钥时配合 root 密码登录，
            见 tgbot/boot_form.py 的 root 登录选项；OCI launch 本身不强制
            要求 SSH 公钥）。
        target_cpu: 目标 CPU 型号子串（如 "7J13"），或子串列表（如
            ["7J13", "7745"]，含任一子串即留）。None / 空表示不查
            CPU、抢到就留。实际列表存在 self.target_cpus 里。
        on_event: 可选回调 on_event(event_type, message)，事件类型：
            "attempt"（每次尝试）、"launched"（抢到）、"wrong_cpu"（CPU 不对已释放）、
            "rate_limited"（429 退避）、"quota"（配额不足停下）、"done"（完成）、
            "cancelled"（被取消）。
        stop_event: 可选 threading.Event，置位后 run() 在下一次循环检查时
            抛 GrabCancelledError 停下（Telegram 任务取消用）。不传则不可取消。
        ocpus / memory_gb: Flex 形状（如 VM.Standard.A1.Flex）的核数与内存
            （GB），两者都传时 launch 加 --shape-config
            '{"ocpus":N,"memoryInGBs":M}'；固定规格形状（如 E2.1.Micro）
            即使传了也忽略，永远不传 shape-config。缺一不可，缺一个就不传。
        boot_volume_size_gbs: 引导卷大小（GB），传了则 launch 加
            --boot-volume-size-in-gbs；None 表示用 OCI 默认值。
        assign_public_ip: 是否分配公网 IP（默认 True），launch 的
            --assign-public-ip 按此值传 "true"/"false"。
        assign_ipv6: 是否分配 IPv6 地址（默认 False）。True 时 launch 加
            --assign-ipv6-ip true（CLI 3.96.3 的实际参数名是
            --assign-ipv6-ip，没有 --assign-ipv6；子网须支持 IPv6）。
        user_data: 启动脚本内容（字符串，cloud-init 脚本）。非空时写进
            临时文件后以 --user-data-file 传给 launch；空字符串/None 时不传。
            临时文件由 run() 结束时自动删除；只调 try_launch_once 时调用方
            可调 cleanup() 手动删除。
        min_delay / max_delay: 抢机延迟区间（秒），两者都传且都 > 0 时
            interval=(min+max)/2、jitter=(max-min)/2；否则用模块常量
            CREATE_INTERVAL / CREATE_JITTER（默认 25 +/- 5 秒）。
            min > max 时抛 ValueError。
        reserved_ip_id: 用已有的保留 IP 的 OCID（创建时“使用已有保留
            IP”）。传了时建机不分配临时 IP（assign_public_ip 强制为
            False），实例 RUNNING 后立即把该保留 IP 绑到主 VNIC（见
            _bind_reserved_ip）；绑定失败时 run() 直接抛错，绝不静默
            回落到临时 IP。
        reserved_ip_create: 新建一个保留 IP 并使用（创建时“新建保留
            IP”）。True 时同样不分配临时 IP、RUNNING 后新建并绑定；
            显示名为实例名 + RESERVED_IP_DISPLAY_NAME_SUFFIX。
            与 reserved_ip_id 二选一，同时传时 reserved_ip_id 优先。
        """
        self.cli = cli
        self.compartment_id = compartment_id
        self.availability_domain = availability_domain
        self.shape = shape
        self.image_id = image_id
        self.subnet_id = subnet_id
        self.display_name = display_name
        self.ssh_keys_file = ssh_keys_file
        self.target_cpu = target_cpu
        # Normalize to a list: a string becomes a single-element list, empty entries are dropped; the original value is kept for compatibility. 归一成列表：字符串变单元素列表，列表去空；原值保留作兼容。
        if isinstance(target_cpu, str):
            self.target_cpus = [target_cpu] if target_cpu else []
        else:
            self.target_cpus = [t for t in (target_cpu or []) if t]
        self.on_event = on_event
        self.stop_event = stop_event
        self.ocpus = ocpus
        self.memory_gb = memory_gb
        self.boot_volume_size_gbs = boot_volume_size_gbs
        # 选了保留 IP 时建机一定不分配临时 IP：不管调用方传的
        # assign_public_ip 是什么，这里都强制为 False（临时 IP 一旦
        # 分配就占一个免费公网 IP 额度，还会让通知/DD 拿到错的 IP）。
        self.reserved_ip_id = reserved_ip_id
        self.reserved_ip_create = bool(reserved_ip_create)
        if self.reserved_ip_id or self.reserved_ip_create:
            self.assign_public_ip = False
        else:
            self.assign_public_ip = assign_public_ip
        self.assign_ipv6 = assign_ipv6
        self.user_data = user_data
        # Grab delay range: used only when both values are given and > 0; otherwise the module-constant defaults apply. 抢机延迟区间：都传且都 > 0 时按区间算，否则用模块常量默认值。
        if min_delay and max_delay:
            if min_delay > max_delay:
                raise ValueError(
                    f"min_delay（{min_delay}）不能大于 max_delay（{max_delay}）")
            self._interval = (min_delay + max_delay) / 2
            self._jitter = (max_delay - min_delay) / 2
        else:
            self._interval = CREATE_INTERVAL
            self._jitter = CREATE_JITTER
        # Boot-script temp file path (created lazily, see _ensure_user_data_file). 启动脚本临时文件路径（惰性创建，见 _ensure_user_data_file）。
        self._user_data_file = None
        # Injectable CPU check hook, signature cpu_check_hook(instance_id, public_ip) -> str | None, returning the CPU model string (e.g. "AMD EPYC 7J13"), or None when unknowable (run() keeps the instance for now on None). Default None (no CPU check). 可注入的 CPU 检查函数，签名 cpu_check_hook(instance_id, public_ip) -> str | None，返回 CPU 型号字符串（如 "AMD EPYC 7J13"），查不到返回 None（run() 收到 None 时暂留实例）。默认 None（不查 CPU）。
        # The SSH-based CPU check logic is provided by the caller (tgbot/cpu_policy.py make_cpu_check_hook); this module itself does not depend on SSH. SSH 查 CPU 的逻辑由调用方提供（tgbot/cpu_policy.py 的 make_cpu_check_hook），模块本身不依赖 SSH。
        self.cpu_check_hook = None

    # ---------------- 内部小工具 ----------------

    def _emit(self, event_type, message):
        """调 on_event 回调（没设回调时静默跳过）。"""
        if self.on_event is not None:
            self.on_event(event_type, message)

    def _ensure_ipv6_subnet(self):
        """抢机前把子网的 IPv6 补齐（VCN /56 → 子网 /64 → 路由表 ::/0）。

        只在 assign_ipv6 时调。已配好的层自动跳过；失败时发
        ipv6_setup_failed 事件、不抛异常（抢机继续，实例照常建，
        只是可能拿不到 IPv6；launch 失败时 OCI 会报具体原因）。
        """
        try:
            report = ensure_ipv6_for_subnet(
                self.cli, self.subnet_id,
                compartment_id=self.compartment_id)
        except Exception as exc:  # noqa: BLE001 - 补齐失败不杀抢机
            self._emit("ipv6_setup_failed", f"IPv6 配置补齐失败：{exc}")
            return
        if not report.get("ok"):
            self._emit("ipv6_setup_failed",
                       f"IPv6 配置补齐失败：{report.get('error')}")
            return
        for note in report.get("notes") or []:
            self._emit("ipv6_setup", note)

    def _ensure_ipv6_instance(self, instance_id):
        """抢到后给实例主 VNIC 补一个 IPv6（launch 没分到时才补）。

        只在 assign_ipv6 时调。已有 IPv6 时直接返回；失败时发
        ipv6_setup_failed 事件、不抛异常（实例已建好，只缺 IPv6，
        事后还能从实例页手动附加）。
        """
        try:
            report = ensure_ipv6_for_instance(
                self.cli, instance_id,
                compartment_id=self.compartment_id)
        except Exception as exc:  # noqa: BLE001 - 补齐失败不杀抢机
            self._emit("ipv6_setup_failed",
                       f"实例 IPv6 分配失败：{exc}")
            return
        if not report.get("ok"):
            self._emit("ipv6_setup_failed",
                       f"实例 IPv6 分配失败：{report.get('error')}")
            return
        if report.get("created"):
            self._emit("ipv6_setup",
                       f"已给实例分配 IPv6：{report.get('ipv6_address')}")

    def _bind_reserved_ip(self, instance_id):
        """抢到后把保留 IP 绑到实例主 VNIC（创建时选了保留 IP 才调）。

        reserved_ip_id 传了：绑那个已有的保留 IP；reserved_ip_create
        为 True：新建一个（显示名 = 实例名 + 后缀）再绑。绑定失败时
        发 reserved_ip_bind_failed 事件并抛 RuntimeError，run() 直接
        失败——绝不静默回落到临时 IP（用户以为用了保留 IP、实际却是
        临时 IP 是最坏的结果）。成功时发 reserved_ip_bound 事件并
        返回绑上的 IP 地址。
        """
        try:
            address = bind_reserved_ip(
                self.cli, self.compartment_id, instance_id,
                reserved_ip_id=self.reserved_ip_id,
                display_name=(f"{self.display_name}"
                              f"{RESERVED_IP_DISPLAY_NAME_SUFFIX}"
                              if self.reserved_ip_create else None))
        except Exception as exc:  # noqa: BLE001 - 绑定失败即任务失败
            self._emit("reserved_ip_bind_failed",
                       f"保留 IP 绑定失败：{exc}")
            raise RuntimeError(f"保留 IP 绑定失败：{exc}") from exc
        self._emit("reserved_ip_bound",
                   f"保留 IP {address} 已绑定到实例。")
        return address

    def _next_interval(self):
        """下一次重试前的等待秒数：实例的 interval +/- jitter。

        默认 25 +/- 5 秒；构造时传了 min_delay/max_delay 时按区间算。
        """
        return self._interval + random.uniform(-self._jitter, self._jitter)

    def _ensure_user_data_file(self):
        """user_data 非空时确保临时文件已建好，返回路径；空时返回 None。

        文件只建一次（多次 launch 共用），run() 结束时由 cleanup() 删除；
        cleanup() 后再调会重新创建（run() 可重复调用）。文件被外部
        删掉时也重建（2026-11-24 实问：/tmp 里的 user-data 文件被
        误删后，抢机每次 launch 都因文件不存在失败，却一直不重建）。
        """
        if not self.user_data:
            return None
        if (self._user_data_file is None
                or not os.path.exists(self._user_data_file)):
            with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", prefix="mbot-user-data-",
                    suffix=".sh", delete=False) as f:
                f.write(self.user_data)
                self._user_data_file = f.name
        return self._user_data_file

    def cleanup(self):
        """删除启动脚本临时文件（如果有）。run() 结束时自动调。"""
        if self._user_data_file is not None:
            try:
                os.unlink(self._user_data_file)
            except OSError:
                pass
            self._user_data_file = None

    def _sleep(self, seconds):
        """可中断的等待：stop_event 置位时立即返回 True，否则等满返回 False。

        取消后调用方应在下一次循环检查点抛 GrabCancelledError。
        """
        if self.stop_event is not None:
            return self.stop_event.wait(seconds)
        time.sleep(seconds)
        return False

    def _check_cancelled(self):
        """stop_event 置位时发 cancelled 事件并抛 GrabCancelledError。"""
        if self.stop_event is not None and self.stop_event.is_set():
            self._emit("cancelled", "抢机已取消。")
            raise GrabCancelledError("抢机已被用户取消")

    # ---------------- OCI 查询 ----------------

    def find_existing(self, now=None):
        """按显示名查已有实例，防某次创建成功但响应丢失导致重复建。

        只有在 DEDUP_WINDOW_SECONDS（默认 15 分钟）内创建的同名实例
        才算“上次创建成功但响应丢失”，返回它的 OCID；更早的同名实例
        是之前建的，返回 None（调用方正常新建）。只认活着的实例
        （RUNNING / PROVISIONING / STARTING）：已终止、已停止或删除
        中的同名实例一律不认——复用一台死机会把抢机结果变成一台
        无法使用的实例（2026-11-24 首尔实测教训）。
        查不到创建时间或时间解析失败时按旧行为处理（有同名活着的
        实例就返回 OCID，不冒险重复建）。
        now 供测试注入（aware datetime，未传则取当前 UTC 时间）。
        """
        items = self.cli.sdk_list_instances(
            self.compartment_id,
            display_name=self.display_name) or []
        candidates = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if not item.get("id"):
                continue
            state = (item.get("lifecycle-state") or "").upper()
            # State is known and not in the live set: a dead machine, do not accept it. 状态明确且不在活着的集合里：死机，不认。
            if state and state not in DEDUP_LIVE_STATES:
                continue
            candidates.append(item)
        if not candidates:
            return None

        def _created_at(item):
            try:
                created = datetime.fromisoformat(
                    str(item.get("time-created")).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                return None
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            return created

        # Take the newest one; entries whose creation time cannot be parsed sort first (keep the old behavior: do not risk a duplicate build, accept it as the last-created instance). 取最新的一个；创建时间解析不了的排最前（沿用旧行为：不冒险重复建，直接认作上次创建的实例）。
        dated = [(_created_at(item), item) for item in candidates]
        dated.sort(key=lambda pair: (
            pair[0] is None,
            pair[0] or datetime.min.replace(tzinfo=timezone.utc)))
        created_at, newest = dated[-1]
        if created_at is None:
            return newest.get("id")
        now = now or datetime.now(timezone.utc)
        age = (now - created_at).total_seconds()
        if 0 <= age <= DEDUP_WINDOW_SECONDS:
            return newest.get("id")
        return None

    def get_public_ip(self, instance_id):
        """轮询取实例的公网 IP（刚创建时可能还没分配），超时抛
        GrabOrphanedInstanceError（带完整 OCID，供调用方记录与清理）。

        取消（stop_event 置位）时抛 GrabCancelledError。
        """
        for _ in range(PUBLIC_IP_MAX_POLLS):
            vnics = self.cli.sdk_list_vnics(
                instance_id, compartment_id=self.compartment_id) or []
            for vnic in vnics:
                if vnic.get("is-primary") and vnic.get("public-ip"):
                    return vnic["public-ip"]
            if self._sleep(PUBLIC_IP_POLL_INTERVAL):
                raise GrabCancelledError("等公网 IP 时抢机被取消")
        raise GrabOrphanedInstanceError(
            f"实例已创建但 {PUBLIC_IP_MAX_POLLS * PUBLIC_IP_POLL_INTERVAL // 60} "
            f"分钟未取到公网 IP：…{instance_id[-4:]}", instance_id)

    def get_instance_state(self, instance_id):
        """查实例生命周期状态（如 RUNNING / TERMINATED），查不到返回 ""。"""
        try:
            detail = self.cli.sdk_get_instance(instance_id) or {}
            return detail.get("lifecycle-state") or ""
        except OCIError:
            return ""

    # ---------------- 创建 / 终止 ----------------

    def _build_launch_args(self):
        """构造 launch 命令参数列表（不含开头的 oci，由 OCIClient 补）。

        可选参数按构造时的值决定是否出现：
          - ssh_keys_file 为 None/空时不传 --ssh-authorized-keys-file
            （不用公钥时配合 root 密码登录）。
          - Flex 形状（shape 以 .Flex 结尾）且 ocpus/memory_gb 都传了：
            --shape-config '{"ocpus":N,"memoryInGBs":M}'；固定规格形状
            （如 E2.1.Micro）永远不传。
          - boot_volume_size_gbs 传了：--boot-volume-size-in-gbs N。
          - --assign-public-ip 按 assign_public_ip 传 "true"/"false"。
          - assign_ipv6=True：--assign-ipv6-ip true（CLI 3.96.3 的实际
            参数名，没有 --assign-ipv6）。
          - user_data 非空：--user-data-file <临时文件路径>。
        """
        args = [
            "compute", "instance", "launch",
            "--compartment-id", self.compartment_id,
            "--availability-domain", self.availability_domain,
            "--shape", self.shape, "--image-id", self.image_id,
            "--subnet-id", self.subnet_id,
            "--assign-public-ip",
            "true" if self.assign_public_ip else "false",
            "--display-name", self.display_name,
        ]
        # When no public key is given (ssh_keys_file is None/empty), do not pass the parameter; OCI launch does not require an SSH public key, and root password login gets into the instance. 不用公钥时（ssh_keys_file 为 None/空）不传该参数；OCI launch 本身不强制要求 SSH 公钥，配合 root 密码登录即可进实例。
        if self.ssh_keys_file:
            args += ["--ssh-authorized-keys-file", self.ssh_keys_file]
        if (self.shape.endswith(".Flex") and self.ocpus is not None
                and self.memory_gb is not None):
            shape_config = json.dumps({"ocpus": self.ocpus,
                                       "memoryInGBs": self.memory_gb})
            args += ["--shape-config", shape_config]
        if self.boot_volume_size_gbs is not None:
            args += ["--boot-volume-size-in-gbs",
                     str(self.boot_volume_size_gbs)]
        if self.assign_ipv6:
            args += ["--assign-ipv6-ip", "true"]
        user_data_file = self._ensure_user_data_file()
        if user_data_file is not None:
            args += ["--user-data-file", user_data_file]
        args += ["--no-retry", "--query", "data.id", "--raw-output"]
        return args

    def try_launch_once(self):
        """单次创建尝试。

        先查同名实例（find_existing），有就直接返回它的 OCID（不重复建）；
        没有则 launch（--no-retry，避免 OCI CLI 内部重试把单次调用拖到约 110 秒）。
        成功返回实例 OCID；无容量（OutOfCapacityError）返回 None；
        限流（RateLimitError）/ 配额不足（QuotaExceededError）等往上抛，由 run() 处理。
        """
        existing = self.find_existing()
        if existing:
            return existing
        try:
            out = self.cli.run_text(self._build_launch_args())
        except OutOfCapacityError:
            return None
        if out and out.startswith("ocid1.instance"):
            return out
        raise OCIError(f"launch 返回了非预期的输出：{str(out)[:200]}")

    def terminate_instance(self, instance_id):
        """终止实例并永久删除引导卷（--preserve-boot-volume false），等到 TERMINATED。

        注意：引导卷永久删除，不留着扣钱；删除后无法恢复。
        终止调用失败或等不到 TERMINATED 时抛
        GrabOrphanedInstanceError（带完整 OCID，供调用方记录与告警）；
        等不到 TERMINATED 说明终止已下发并等满整个窗口，cleanup_attempted
        为 True（调用方不应立即再等一个窗口重试）。
        """
        try:
            self.cli.run(
                ["compute", "instance", "terminate", "--instance-id", instance_id,
                 "--preserve-boot-volume", "false", "--force"])
        except Exception as exc:  # noqa: BLE001 - 终止调用失败也要带 OCID 上报
            raise GrabOrphanedInstanceError(
                f"终止实例 …{instance_id[-4:]} 调用失败：{exc}",
                instance_id) from exc
        for _ in range(TERMINATE_MAX_POLLS):
            if self.get_instance_state(instance_id) in ("TERMINATED", ""):
                return
            time.sleep(TERMINATE_POLL_INTERVAL)
        raise GrabOrphanedInstanceError(
            f"终止实例后 {TERMINATE_MAX_POLLS * TERMINATE_POLL_INTERVAL // 60} "
            f"分钟未到 TERMINATED 状态：…{instance_id[-4:]}",
            instance_id, cleanup_attempted=True)

    def _cleanup_orphan(self, instance_id, reason):
        """实例已建但后续步骤失败时的兜底：尝试终止它，避免留孤儿机。

        终止成功发 orphan_released 事件；终止失败发
        orphan_cleanup_failed 事件并返回 False（调用方随后抛出的异常
        里带完整 OCID，供任务记录）。事件消息里只写 OCID 末 4 位。
        """
        try:
            self.terminate_instance(instance_id)
        except Exception as exc:  # noqa: BLE001 - 清理失败只告警，不掩盖原始异常
            self._emit("orphan_cleanup_failed",
                       f"实例 …{instance_id[-4:]}（{reason}）尝试终止失败："
                       f"{exc}，实例可能仍在 RUNNING，请人工处理"
                       "（完整 OCID 见抛出的异常记录）。")
            return False
        self._emit("orphan_released",
                   f"实例 …{instance_id[-4:]}（{reason}）已尝试终止。")
        return True

    # ---------------- 主循环 ----------------

    def run(self, max_attempts=None, max_total_seconds=None):
        """抢机主循环，直到抢到符合要求的实例，返回 GrabResult（含统计）。

        max_attempts: 最多尝试次数（None 表示用默认上限
            RUN_MAX_ATTEMPTS；float("inf") 表示不设次数上限）。
        max_total_seconds: 总时长上限（秒，None 表示用默认上限
            RUN_MAX_TOTAL_SECONDS，即 12 小时；float("inf") 表示不设
            时长上限）。到限即停并记 timeout 事件、抛 RuntimeError。
        达到 max_attempts 仍没抢到时抛 RuntimeError。
        实例已建但后续步骤（保留 IP 绑定、取公网 IP、CPU 不符释放）
        失败时，run() 先尝试终止该实例（终止失败发
        orphan_cleanup_failed 事件告警），随后抛
        GrabOrphanedInstanceError：消息里只写 OCID 末 4 位，完整
        OCID 在异常的 .instance_id 上，供调用方写入任务记录。
        配额不足时先按形状核实三项额度（A1 核数+内存 / E2 核数 +
        启动盘硬盘）：三项都有余量视为 OCI 侧同步延迟误报，继续抢
        （连续误报达 QUOTA_TRANSIENT_MAX 次才停）；任一项真用完或
        核实失败时调 on_event("quota") 后抛 QuotaExceededError 停下。
        无论正常返回还是抛异常，结束时都删除启动脚本临时文件（cleanup）。
        """
        if max_attempts is None:
            max_attempts = RUN_MAX_ATTEMPTS
        if max_total_seconds is None:
            max_total_seconds = RUN_MAX_TOTAL_SECONDS
        try:
            return self._run_loop(max_attempts, max_total_seconds)
        finally:
            self.cleanup()

    def _quota_checks(self):
        """本次抢机形状要核实的额度清单。

        返回 [(kind, service, limit_name, need, unit)]：kind 为 "limits"
        时走 Limits API，为 "storage" 时走额度页算法（现算未删启动盘
        总量，对照 200GB 免费上限）。未列出的形状返回 []，表示无法
        核实（调用方按旧行为立即停抢）。
        """
        compute = SHAPE_COMPUTE_QUOTA_LIMITS.get(self.shape)
        if compute is None:
            return []
        checks = []
        for service, limit_name, need in compute:
            if isinstance(need, str):
                need = getattr(self, need) or 1
            checks.append(("limits", service, limit_name, need,
                           "核" if "core-count" in limit_name else "GB"))
        # 硬盘：所有形状都要新建启动盘（未指定大小时 OCI 默认 47GB）。
        checks.append(("storage", "block-storage", "boot-volume-gb",
                       self.boot_volume_size_gbs or 47, "GB"))
        return checks

    def _verify_quota(self):
        """核实配额是否真用完。

        返回 (ok, detail)：ok 为 True 当且仅当清单里每一项核实都有
        余量（计算配额看 Limits API 的 available，硬盘看 200GB 免费
        上限减去现算已用盘量）；形状未列出或任一核实调用失败时 ok
        为 False。detail 是每项的核实数字拼成的说明，供通知里写明
        到底哪项真用完了。
        """
        checks = self._quota_checks()
        if not checks:
            return False, f"形状 {self.shape} 未列入可核实清单，无法核实配额"
        lines = []
        for kind, service, limit_name, need, unit in checks:
            if kind == "storage":
                try:
                    usage = get_boot_volume_usage(
                        self.cli, self.compartment_id)
                except Exception as exc:  # noqa: BLE001 - 核实失败时按真用完处理
                    return False, f"硬盘额度核实失败：{exc}"
                used = usage["used_gb"]
                limit = usage["limit_gb"]
                avail = limit - used
                lines.append(f"硬盘：已用 {used}GB / 上限 {limit}GB，"
                             f"余 {avail}GB，需 {need}GB")
                if avail < need:
                    return False, "；".join(lines) + "；硬盘余量不足"
                continue
            try:
                ra = self.cli.sdk_get_resource_availability(
                    service, limit_name, self.compartment_id,
                    self.availability_domain)
            except Exception as exc:  # noqa: BLE001 - 核实失败时按真用完处理
                return False, f"{limit_name} 核实失败：{exc}"
            avail = ra.get("available") or 0
            lines.append(f"{limit_name}：余 {avail}{unit}，"
                         f"已用 {ra.get('used')}{unit}，需 {need}{unit}")
            if avail < need:
                return False, "；".join(lines) + f"；{limit_name} 已用完"
        return True, "；".join(lines)

    def _run_loop(self, max_attempts, max_total_seconds):
        """run() 的循环体（抽出来以便 run() 用 try/finally 做清理）。"""
        if self.assign_ipv6:
            # IPv6 开时先把子网的 IPv6 补齐（VCN /56 → 子网 /64 →
            # 路由表 ::/0），否则 launch 的 --assign-ipv6-ip 会因
            # 子网不支持 IPv6 而拿不到地址。已配好的层自动跳过；
            # 补不齐只记事件、不停抢机（实例照常建，只是可能没 IPv6）。
            self._ensure_ipv6_subnet()
        started = time.monotonic()
        deadline = (None if max_total_seconds is None else
                    started + max_total_seconds)
        attempts = 0
        releases = 0
        backoff = BACKOFF_INITIAL
        quota_transient = 0
        while True:
            self._check_cancelled()
            if deadline is not None and time.monotonic() >= deadline:
                self._emit(
                    "timeout",
                    f"抢机总时长已达上限 {max_total_seconds / 3600:.1f} 小时"
                    f"（共尝试 {attempts} 次），停止抢机。")
                raise RuntimeError(
                    f"抢机总时长已达上限 {max_total_seconds / 3600:.1f} 小时"
                    f"（共尝试 {attempts} 次），停止抢机")
            if max_attempts is not None and attempts >= max_attempts:
                raise RuntimeError(
                    f"达到最大尝试次数 {max_attempts}，仍未抢到 {self.shape} 实例")
            attempts += 1
            self._emit("attempt",
                       f"第 {attempts} 次尝试创建 {self.shape}（{self.display_name}）...")
            try:
                instance_id = self.try_launch_once()
            except RateLimitError as exc:
                # 429 rate limit: exponential backoff, do not hammer. 429 限流：指数退避，不要硬刷。
                quota_transient = 0
                self._emit("rate_limited",
                           f"遇到 429 限流，退避 {backoff} 秒后再试。{exc}")
                self._sleep(backoff)
                backoff = min(backoff * 2, BACKOFF_MAX)
                continue
            except QuotaExceededError as exc:
                # QuotaExceeded is not always real exhaustion: OCI's quota counter can lag (2026-11-28 Singapore E2: launch reported standard-e2-micro-core-count exceeded while the Limits API showed available=2, used=0), and one false alarm must not kill a grab that has been retrying for hours. So verify all three quotas for this shape first (compute limits via the Limits API, boot-volume storage against the 200GB free cap using live volume totals); keep retrying while every check shows room, and stop only when a quota is really used up, the check fails, or the false alarms repeat QUOTA_TRANSIENT_MAX times in a row. 配额不足不一定是真用完：OCI 配额计数偶有同步延迟（2026-11-28 新加坡 E2 实测：launch 报 standard-e2-micro-core-count 超限，但 Limits API 当时显示可用 2、已用 0），一次误报不应直接停掉整轮抢机。本形状的三项额度（计算配额走 Limits API，硬盘按 200GB 免费上限现算未删盘量）先全部核实：都有余量就继续抢，连续误报达上限、任一项真用完或核实失败时才停下。
                ok, detail = self._verify_quota()
                if ok and quota_transient < QUOTA_TRANSIENT_MAX:
                    quota_transient += 1
                    self._emit(
                        "attempt",
                        f"第 {attempts} 次报配额不足，但核实三项额度仍有余量"
                        f"（{detail}），疑似 OCI 侧同步延迟，继续抢机。")
                    self._sleep(self._next_interval())
                    continue
                self._emit("quota", f"配额不足，停止抢机：{exc}（核实：{detail}）")
                raise
            backoff = BACKOFF_INITIAL
            quota_transient = 0
            if instance_id is None:
                wait = self._next_interval()
                self._emit("attempt",
                           f"第 {attempts} 次失败（无容量），{wait:.0f} 秒后重试。")
                self._sleep(wait)
                continue
            self._emit("launched", f"抢到了！实例 {instance_id[-4:]}")
            try:
                if self.reserved_ip_id or self.reserved_ip_create:
                    # 保留 IP 绑定必须放在 CPU 检查之前：CPU 检查要调
                    # get_public_ip() 取 IP 再 SSH，绑完这里取到的就是
                    # 保留 IP；绑在检查之后，检查会等一个永远不会来的
                    # 临时 IP（10 分钟后超时）或拿到错的 IP。绑定失败
                    # 直接抛错（见 _bind_reserved_ip），任务失败，不回落。
                    self._bind_reserved_ip(instance_id)
                cpu_model = None
                if self.target_cpus and self.cpu_check_hook is not None:
                    public_ip = self.get_public_ip(instance_id)
                    try:
                        cpu = self.cpu_check_hook(instance_id, public_ip)
                        check_error = None
                    except Exception as exc:  # noqa: BLE001 - 检查本身失败不杀抢机
                        cpu = None
                        check_error = str(exc)
                    if cpu is None:
                        # CPU model unknowable: do not release an unverified machine; keep it for now and flag it for manual review. 查不到型号：不释放没验明的机器，暂留并提醒人工核对。
                        reason = (f"检查出错（{check_error}）" if check_error
                                  else "查不到型号")
                        self._emit("cpu_check_failed",
                                   f"CPU {reason}，暂留实例，请人工核对。")
                    elif not any(t in cpu for t in self.target_cpus):
                        self._emit("wrong_cpu",
                                   f"CPU 是 {cpu}（不在 "
                                   f"{'、'.join(self.target_cpus)} 里），"
                                   f"释放实例并永久删除引导卷，继续抢。")
                        try:
                            self.terminate_instance(instance_id)
                        except Exception as exc:  # noqa: BLE001 - 释放失败即孤儿机，带 OCID 上报
                            self._emit(
                                "terminate_failed",
                                f"CPU 不符的实例 …{instance_id[-4:]} "
                                f"终止失败：{exc}，实例可能仍在 RUNNING，"
                                "请人工处理（完整 OCID 见异常记录）。")
                            raise GrabOrphanedInstanceError(
                                f"CPU 不符的实例 …{instance_id[-4:]} "
                                f"终止失败，实例可能仍在 RUNNING：{exc}",
                                instance_id,
                                cleanup_attempted=True) from exc
                        releases += 1
                        continue
                    cpu_model = cpu
                if self.assign_ipv6:
                    # CPU 已验明、实例要留：主 VNIC 还没 IPv6 时补一个
                    #（launch 的 --assign-ipv6-ip 正常已分到，补齐只是兜底）。
                    self._ensure_ipv6_instance(instance_id)
            except GrabCancelledError:
                raise
            except GrabOrphanedInstanceError as exc:
                # The instance was already created; try to terminate it
                # before giving up, unless a terminate was already
                # attempted for it. 实例已建：先尝试终止再放弃；
                # 已尝试过终止的不再重试（避免再等一个窗口）。
                if not exc.cleanup_attempted:
                    self._cleanup_orphan(instance_id, "后续步骤失败")
                raise
            except Exception as exc:  # noqa: BLE001 - 后续步骤失败先清孤儿机再上报
                self._cleanup_orphan(instance_id, "后续步骤失败")
                raise GrabOrphanedInstanceError(
                    f"实例 …{instance_id[-4:]} 已创建但后续步骤失败：{exc}",
                    instance_id, cleanup_attempted=True) from exc
            elapsed = time.monotonic() - started
            done = (f"抢机完成：实例 {instance_id[-4:]}，共尝试 {attempts} 次，"
                    f"累计释放 {releases} 台 CPU 不符，总耗时 {elapsed:.0f} 秒。")
            if cpu_model:
                done += f" CPU 型号：{cpu_model}。"
            self._emit("done", done)
            return GrabResult(instance_id=instance_id, attempts=attempts,
                              releases=releases, elapsed_seconds=elapsed,
                              cpu_model=cpu_model)
