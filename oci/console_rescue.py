#!/usr/bin/env python3
"""半自动救砖：串行控制台步骤机（v2.43.13，Oracle only）。

把 oci/rescue.py 的手动 Netboot 向导变成半自动流程：自动重启 → 抢按
ESC 拦截 UEFI → 进 EFI Shell 配网 → tftp 下载 netboot.xyz → 改 GRUB
进单用户模式。手动向导本身不动，仍是 fallback（见
oci.rescue.netboot_guide 与面板 Netboot 救机向导卡片）。

设计要点（对应 R-Bot v11 gap-report §3 item 1 的功能名与步骤，代码
全部原创，不抄任何来源）：
  - 步骤机：每步有明确状态（pending / running / done / failed /
    stopped / awaiting_confirm / awaiting_manual），UI 轮询展示。
  - 可停：任何时刻调 stop()，当前等待立刻中断，绝不在停止后再跑
    下一步；正在跑的一步标记 stopped，其余步保持 pending。
  - 确认门：reboot（重启实例）与 boot_single_user（改启动参数进单
    用户）两步是 destructive / boot-changing，跑之前必须有用户在
    面板上点「确认继续」（confirm(step, True)）；拒绝则整轮停止，
    绝不执行该步。
  - 手动步：启动菜单里选 EFI Shell、netboot.xyz 菜单导航、GRUB 编辑
    是交互式操作，机器无法可靠代劳——步骤机在终端里等用户操作，
    检测到提示符（Shell>）自动通过，或用户在面板点「已完成，继续」。
  - 可测试：实例操作（instance_ops）与控制台驱动（console_factory）
    全部注入；本模块不依赖 FastAPI / Telegram / paramiko，单元测试
    用假驱动跑完整流程。

控制台驱动协议（duck-typed，Web 层见
web/routes/console_rescue.py 的 _WebConsoleDriver）：
  - send(text)：往控制台写文本（str，含 "\r" 换行 / "\x1b" ESC）。
  - read_output() -> str：迄今为止的控制台输出全文（快照）。
实例操作协议（duck-typed，默认实现见 OCIInstanceOps）：
  - get_instance(instance_id) -> dict（含 lifecycle-state / shape）。
  - has_boot_volume(instance_id) -> bool。
  - reboot(instance_id)：重启实例（OCI RESET）。
"""

import os
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote

from oci.boot_swap import get_boot_volume_attachment
from oci.instance import get_instance as _oci_get_instance
from oci.instance import restart_instance
from oci.rescue import NETBOOT_EFI_FILES, NETBOOT_TFTP_NODES
from oci.rescue import _infer_arch, _parse_tftp_node

ESC = "\x1b"

# 拦截 UEFI 时认的启动输出标记（出现任一即算抢到启动窗口）。
BOOT_MENU_MARKERS = (
    "Press ESC",
    "Press Esc",
    "Boot Manager",
    "UEFI Interactive Shell",
    "EFI Shell",
    "Shell>",
    "Boot Option",
    "Entering Setup",
)
# EFI Shell 已就绪的提示符。
EFI_SHELL_MARKERS = ("Shell>",)
# 配网成功：ping 回包的标记（EFI Shell 的 ping 输出含其中之一）。
PING_OK_MARKERS = (
    "bytes from",
    "Reply from",
    "0% packet loss",
    "0% loss",
)
# netboot.xyz 已启动的标记。
NETBOOT_MARKERS = ("netboot.xyz", "Netboot", "iPXE")

# 步骤定义（按执行顺序）。requires_confirm 的步在执行前停下等用户
# 显式确认；manual 的步在执行中等用户在终端里完成交互操作（或检测
# 到提示符自动通过）。
STEP_DEFS = (
    {"id": "preflight", "requires_confirm": False, "manual": False},
    {"id": "create_console", "requires_confirm": False, "manual": False},
    {"id": "reboot", "requires_confirm": True, "manual": False},
    {"id": "intercept_uefi", "requires_confirm": False, "manual": False},
    {"id": "enter_efi_shell", "requires_confirm": False, "manual": True},
    {"id": "config_network", "requires_confirm": False, "manual": False},
    {"id": "download_netboot", "requires_confirm": False, "manual": False},
    {"id": "boot_single_user", "requires_confirm": True, "manual": True},
)

STEP_TITLES = {
    "preflight": {"zh": "前置检查", "en": "Pre-checks"},
    "create_console": {"zh": "创建串行控制台连接并接入终端",
                       "en": "Create console connection and attach"},
    "reboot": {"zh": "重启实例", "en": "Reboot instance"},
    "intercept_uefi": {"zh": "拦截 UEFI（抢按 ESC）",
                       "en": "Intercept UEFI (press ESC)"},
    "enter_efi_shell": {"zh": "进入 EFI Shell",
                        "en": "Enter the EFI Shell"},
    "config_network": {"zh": "EFI Shell 配网（DHCP + 测通）",
                       "en": "Configure network in EFI Shell"},
    "download_netboot": {"zh": "下载并启动 netboot.xyz",
                         "en": "Download and boot netboot.xyz"},
    "boot_single_user": {"zh": "改 GRUB 进单用户模式",
                         "en": "Edit GRUB to boot single-user"},
}

STEP_DESCRIPTIONS = {
    "preflight": {
        "zh": "确认实例运行中/已停止、有启动盘、有可用 TFTP 节点、架构可定。",
        "en": "Check the instance is running/stopped, has a boot volume, "
              "a TFTP node is available, and the architecture is known."},
    "create_console": {
        "zh": "建串行控制台连接（RSA 密钥），接通 Web 终端会话。",
        "en": "Create the serial console connection (RSA key) and attach "
              "the web terminal session."},
    "reboot": {
        "zh": "重启实例（OCI RESET）。需要你确认后才执行。",
        "en": "Reboot the instance (OCI RESET). Runs only after you "
              "confirm."},
    "intercept_uefi": {
        "zh": "重启后在启动窗口内反复发 ESC，抢进启动菜单/UEFI。",
        "en": "Send ESC repeatedly during the boot window to catch the "
              "boot menu / UEFI."},
    "enter_efi_shell": {
        "zh": "在启动菜单里选进入 EFI Shell（终端里手动选；检测到 Shell> "
              "提示符自动通过，或点「已完成，继续」）。",
        "en": "Pick the EFI Shell in the boot menu (do it in the terminal; "
              "auto-passes when the Shell> prompt is seen, or click "
              "\"Done, continue\")."},
    "config_network": {
        "zh": "发 FS0:、ifconfig -s eth0 dhcp、ping 8.8.8.8，确认网络通。",
        "en": "Send FS0:, ifconfig -s eth0 dhcp, ping 8.8.8.8 and verify "
              "the network is up."},
    "download_netboot": {
        "zh": "tftp 下载对应架构的 netboot.xyz 启动文件并执行，等菜单出现。",
        "en": "Download the netboot.xyz boot file for this architecture "
              "over tftp, run it, and wait for its menu."},
    "boot_single_user": {
        "zh": "netboot.xyz 菜单里选系统、GRUB 里加 single 进单用户（终端里"
              "手动操作，改启动参数前需你确认）。",
        "en": "Pick the system in the netboot.xyz menu and add single at "
              "the GRUB prompt to boot single-user (do it in the terminal; "
              "confirm first, this changes boot parameters)."},
}

# 默认超时（秒）。confirm / manual 等待无固定上限，靠 stop() 中断；
# manual 步另有兜底超时，避免无限挂起。
DEFAULT_TIMEOUTS = {
    "intercept": 120,
    "efi_shell": 600,
    "network": 120,
    "netboot": 300,
    "manual": 1800,
    "reboot_wait": 2,
}

RUN_STATUSES = ("created", "running", "awaiting_confirm",
                "awaiting_manual", "done", "failed", "stopped")
STEP_STATUSES = ("pending", "running", "done", "failed", "stopped",
                 "awaiting_confirm", "awaiting_manual", "skipped")


class _Stopped(Exception):
    """run 被 stop() 或确认被拒，中断执行。"""


class _StepFailed(Exception):
    """某一步失败（带给用户看的原因），整轮失败。"""


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


class OCIInstanceOps:
    """默认实例操作：走真实 OCI 调用（见 oci.instance / oci.boot_swap）。

    cli 是 oci.client.OCIClient，compartment_id 是实例所在 compartment。
    """

    def __init__(self, cli, compartment_id):
        self.cli = cli
        self.compartment_id = compartment_id

    def get_instance(self, instance_id):
        """实例详情（{"lifecycle-state", "shape", ...}）。"""
        result = _oci_get_instance(self.cli, instance_id)
        if isinstance(result, dict) and "data" in result:
            result = result["data"]
        return result or {}

    def has_boot_volume(self, instance_id):
        """实例当前是否挂着启动盘。"""
        return get_boot_volume_attachment(
            self.cli, self.compartment_id, instance_id) is not None

    def reboot(self, instance_id):
        """重启实例（OCI RESET）。"""
        restart_instance(self.cli, instance_id)


class ConsoleRescueRun:
    """一次半自动救砖执行。run() 在调用线程里顺序跑完各步；Web 层
    把它放后台线程跑，UI 轮询 status_dict()。

    用法：
      run = ConsoleRescueRun(run_id, instance_id, instance_ops,
                             console_factory, tftp_server="203.0.113.53")
      threading.Thread(target=run.run, daemon=True).start()
      # 轮询 run.status_dict()；卡在确认门时调
      # run.confirm("reboot", True)；卡在手动步时调
      # run.mark_manual_done("enter_efi_shell")；随时可调 run.stop()。
    """

    def __init__(self, run_id, instance_id, instance_ops, console_factory,
                 tftp_server=None, arch=None, shape=None, creator=None,
                 timeouts=None, poll_interval=0.5):
        self.run_id = run_id
        self.instance_id = instance_id
        self.instance_ops = instance_ops
        self.console_factory = console_factory
        self.tftp_server = tftp_server
        self.arch = arch
        self.shape = shape
        self.creator = creator
        self.timeouts = dict(DEFAULT_TIMEOUTS)
        if timeouts:
            self.timeouts.update(timeouts)
        self.poll_interval = poll_interval
        self.status = "created"
        self.current_step = None
        self.created_at = _now_iso()
        self.updated_at = self.created_at
        self.steps = [{
            "id": step["id"],
            "title": STEP_TITLES[step["id"]]["zh"],
            "title_en": STEP_TITLES[step["id"]]["en"],
            "description": STEP_DESCRIPTIONS[step["id"]]["zh"],
            "description_en": STEP_DESCRIPTIONS[step["id"]]["en"],
            "requires_confirm": step["requires_confirm"],
            "manual": step["manual"],
            "status": "pending",
            "detail": "",
        } for step in STEP_DEFS]
        self.log_lines = []
        self.session_id = None
        self.connection_id = None
        self.terminal_url = None
        self.driver = None
        self.netboot_files = []
        self._stop = threading.Event()
        self._confirm_event = threading.Event()
        self._confirm_result = None
        self._confirm_step = None
        self._manual_event = threading.Event()
        self._manual_step = None
        self._lock = threading.Lock()
        self._output_mark = 0

    # ================= 对外接口 =================

    def log(self, message):
        """记一行日志（带时间，供 UI 展示）。"""
        with self._lock:
            self.log_lines.append(f"[{_now_iso()}] {message}")
            self.updated_at = _now_iso()

    def stop(self):
        """停止：当前等待立刻中断，不再跑下一步。多次调用无害。
        还没开始跑的轮次直接标 stopped。"""
        self._stop.set()
        self._confirm_event.set()
        self._manual_event.set()
        self.log("已停止（用户取消）")
        with self._lock:
            if self.status == "created":
                self.status = "stopped"
                self.updated_at = _now_iso()

    def confirm(self, step_id, approved=True):
        """对正在等确认的步表态。只在 run 停在该步的确认门上时有效，
        否则返回 False（调用方应报 409）。approved=False 等于拒绝，
        整轮停止，该步绝不执行。"""
        with self._lock:
            if self.status != "awaiting_confirm":
                return False
            if self._confirm_step != step_id:
                return False
            self._confirm_result = bool(approved)
            self._confirm_event.set()
            return True

    def mark_manual_done(self, step_id):
        """用户在终端里完成了当前手动步，继续往下走。只在 run 停在
        该步的手动等待上时有效，否则返回 False。"""
        with self._lock:
            if self.status != "awaiting_manual":
                return False
            if self._manual_step != step_id:
                return False
            self._manual_event.set()
            return True

    def status_dict(self):
        """给 UI / API 的完整快照（可 JSON 序列化）。"""
        with self._lock:
            return {
                "run_id": self.run_id,
                "instance_id": self.instance_id,
                "status": self.status,
                "current_step": self.current_step,
                "session_id": self.session_id,
                "connection_id": self.connection_id,
                "terminal_url": self.terminal_url,
                "tftp_server": self.tftp_server,
                "arch": self.arch,
                "netboot_files": list(self.netboot_files),
                "steps": [dict(step) for step in self.steps],
                "log": list(self.log_lines),
                "created_at": self.created_at,
                "updated_at": self.updated_at,
            }

    # ================= 主循环 =================

    def run(self):
        """顺序跑完各步（调用线程执行；Web 层放后台线程）。"""
        if self.status != "created":
            raise RuntimeError(f"该轮救砖已跑过（状态 {self.status}），"
                               "不能重复跑")
        self.status = "running"
        self.log(f"半自动救砖开始（实例 {self.instance_id}）")
        try:
            for step in self.steps:
                if self._stop.is_set():
                    self._finish_stopped()
                    return
                self._run_step(step)
            self.status = "done"
            self.log("半自动救砖完成：已进单用户模式")
        except _Stopped:
            self._finish_stopped()
        except _StepFailed as exc:
            self.status = "failed"
            self.log(f"失败：{exc}")
        except Exception as exc:  # noqa: BLE001 - 兜底：任何意外都记失败，不炸线程
            self.status = "failed"
            self.log(f"失败（未预期错误）：{exc}")
        finally:
            with self._lock:
                self.updated_at = _now_iso()

    def _finish_stopped(self):
        """收尾成 stopped：当前跑着的步标 stopped，其余保持 pending。"""
        self.status = "stopped"
        for step in self.steps:
            if step["status"] in ("running", "awaiting_confirm",
                                  "awaiting_manual"):
                step["status"] = "stopped"
                step["detail"] = "已停止"
        self.log("已停止，未再执行下一步")

    def _step_def(self, step_id):
        return next(d for d in STEP_DEFS if d["id"] == step_id)

    def _set_step(self, step_id, status, detail=""):
        with self._lock:
            for step in self.steps:
                if step["id"] == step_id:
                    step["status"] = status
                    step["detail"] = detail
                    break
            self.updated_at = _now_iso()

    def _run_step(self, step):
        """跑一步：确认门 → 手动等待 → 本体；任何等待都可被 stop 打断。"""
        step_id = step["id"]
        step_def = self._step_def(step_id)
        self.current_step = step_id
        self._set_step(step_id, "running")
        self.log(f"步骤开始：{STEP_TITLES[step_id]['zh']}")
        try:
            if step_def["requires_confirm"]:
                self._wait_confirm(step_id)
            handler = getattr(self, f"_step_{step_id}")
            handler()
            self._set_step(step_id, "done")
            self.log(f"步骤完成：{STEP_TITLES[step_id]['zh']}")
        except _Stopped:
            raise
        except _StepFailed as exc:
            self._set_step(step_id, "failed", str(exc))
            raise

    # ================= 等待原语 =================

    def _check_stop(self):
        if self._stop.is_set():
            raise _Stopped()

    def _sleep(self, seconds):
        """可中断的 sleep（按 poll_interval 切片，stop 立刻返回）。"""
        deadline = time.monotonic() + seconds
        while True:
            self._check_stop()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(self.poll_interval, remaining))

    def _wait_confirm(self, step_id):
        """确认门：停下等用户 confirm()；拒绝则整轮停止。"""
        with self._lock:
            self._confirm_event.clear()
            self._confirm_result = None
            self._confirm_step = step_id
            self.status = "awaiting_confirm"
        self._set_step(step_id, "awaiting_confirm",
                       "等待确认：请在面板上点「确认继续」")
        self.log(f"等待确认：{STEP_TITLES[step_id]['zh']}（确认后才执行）")
        while not self._confirm_event.is_set():
            self._check_stop()
            time.sleep(self.poll_interval)
        with self._lock:
            approved = self._confirm_result
            self._confirm_step = None
            self.status = "running"
        self._set_step(step_id, "running")
        if not approved:
            self.log(f"用户拒绝确认：{STEP_TITLES[step_id]['zh']}，停止")
            raise _Stopped()

    def _wait_manual_or_pattern(self, step_id, patterns, timeout):
        """手动步等待：检测到 patterns 任一自动通过，或用户点
        「已完成，继续」（mark_manual_done）。超时返回 None。"""
        with self._lock:
            self._manual_event.clear()
            self._manual_step = step_id
            self.status = "awaiting_manual"
        self._set_step(step_id, "awaiting_manual",
                       "等待手动操作：请在控制台终端里完成，完成后点"
                       "「已完成，继续」")
        deadline = time.monotonic() + timeout
        try:
            while True:
                self._check_stop()
                if self._manual_event.is_set():
                    return "manual"
                matched = self._search_new(patterns)
                if matched:
                    return matched
                if time.monotonic() >= deadline:
                    return None
                time.sleep(self.poll_interval)
        finally:
            with self._lock:
                self._manual_step = None
                if self.status == "awaiting_manual":
                    self.status = "running"
            self._set_step(step_id, "running")

    def _read_new(self):
        """读控制台新增输出（从上次读到的位置起；快照截断时兜底全读）。"""
        if self.driver is None:
            return ""
        output = self.driver.read_output() or ""
        if self._output_mark > len(output):
            self._output_mark = 0
        new = output[self._output_mark:]
        self._output_mark = len(output)
        return new

    def _search_new(self, patterns):
        """在新增输出里找 patterns，返回命中的那条，否则 None。"""
        new = self._read_new()
        for pattern in patterns:
            if pattern in new:
                return pattern
        return None

    def _wait_for(self, patterns, timeout, send=None, send_interval=None):
        """等 patterns 任一出现在控制台新增输出里；send 给了就每
        send_interval 秒发一次（ESC 抢窗口用）。超时返回 None。"""
        deadline = time.monotonic() + timeout
        last_send = 0.0
        while True:
            self._check_stop()
            matched = self._search_new(patterns)
            if matched:
                return matched
            if time.monotonic() >= deadline:
                return None
            if send is not None:
                now = time.monotonic()
                if now - last_send >= (send_interval or 1.0):
                    send()
                    last_send = now
            time.sleep(self.poll_interval)

    # ================= 各步本体 =================

    def _resolve_tftp_server(self):
        """TFTP 节点：显式传入 > MBOT_TFTP_NODE > 本地 TFTP 开关
        （oci/tftp_server.py 的 get_local_tftp_node，开着就返回面板
        出口 IP）> 配置的默认节点。只接受 IP 字面量（见
        oci.rescue._parse_tftp_node）。"""
        server = _parse_tftp_node(self.tftp_server)
        if server:
            return server
        server = _parse_tftp_node(os.environ.get("MBOT_TFTP_NODE", ""))
        if server:
            return server
        try:
            from oci.tftp_server import get_local_tftp_node
            server = get_local_tftp_node()
        except Exception:  # noqa: BLE001 - 本地开关不可用时走默认节点
            server = None
        if server:
            return server
        if NETBOOT_TFTP_NODES:
            return NETBOOT_TFTP_NODES[0]["host"]
        return None

    def _step_preflight(self):
        detail = self.instance_ops.get_instance(self.instance_id) or {}
        state = detail.get("lifecycle-state")
        if state not in ("RUNNING", "STOPPED"):
            raise _StepFailed(
                f"实例当前状态是 {state or '未知'}，无法救砖（需运行中或"
                "已停止）。")
        if not self.instance_ops.has_boot_volume(self.instance_id):
            raise _StepFailed(
                "实例没有挂载启动盘，原实例无法原地救回，请走无盘救机"
                "（从备份新建实例）。")
        server = self._resolve_tftp_server()
        if not server:
            raise _StepFailed(
                "当前无可用 TFTP 节点，半自动救砖不可用：请先在救机页"
                "开启 TFTP 救砖节点（菜单 51 也可开），或配 "
                "MBOT_TFTP_NODE（自备节点 IP）；也可以用 SFTP 下载"
                "启动文件、走手动 Netboot 向导。")
        self.tftp_server = server
        shape = self.shape or detail.get("shape")
        self.shape = shape
        resolved = _infer_arch(self.arch, shape)
        if resolved:
            self.arch = resolved
            self.netboot_files = [NETBOOT_EFI_FILES[resolved]]
        else:
            # 架构推断不出：下载步按 AMD、ARM 顺序各试一次，哪个出
            # netboot 菜单算哪个。
            self.arch = None
            self.netboot_files = [NETBOOT_EFI_FILES["amd"],
                                  NETBOOT_EFI_FILES["arm"]]
            self.log("未推断出实例架构，下载步将按 AMD、ARM 顺序各试一次")
        self.log(f"前置检查通过：状态 {state}，TFTP 节点 {server}，"
                 f"架构 {self.arch or '未知'}，"
                 f"启动文件 {', '.join(self.netboot_files)}")

    def _step_create_console(self):
        self.driver = self.console_factory()
        if self.driver is None:
            raise _StepFailed("控制台驱动创建失败（未返回驱动）")
        self.session_id = getattr(self.driver, "session_id", None)
        self.connection_id = getattr(self.driver, "connection_id", None)
        if self.session_id:
            label = quote("串行控制台")
            self.terminal_url = (
                f"/terminal?session={self.session_id}"
                f"&console_instance={quote(self.instance_id)}"
                f"&label={label}")
        self._output_mark = 0
        self.log("串行控制台已接通，终端见 terminal_url")

    def _step_reboot(self):
        self.instance_ops.reboot(self.instance_id)
        self.log("已发送重启（OCI RESET），等实例重新启动")
        self._sleep(self.timeouts["reboot_wait"])

    def _step_intercept_uefi(self):
        matched = self._wait_for(
            BOOT_MENU_MARKERS, self.timeouts["intercept"],
            send=lambda: self.driver.send(ESC), send_interval=1.0)
        if not matched:
            raise _StepFailed(
                "未捕获到启动菜单/UEFI（ESC 窗口已过）：请在控制台终端里"
                "手动重启一次并抢按 ESC 进启动菜单，再从面板重新开始"
                "本轮（控制台连接会复用，无需重建）。")
        self.log(f"已拦截启动（命中 {matched!r}），停发 ESC")

    def _step_enter_efi_shell(self):
        result = self._wait_manual_or_pattern(
            "enter_efi_shell", EFI_SHELL_MARKERS,
            self.timeouts["efi_shell"])
        if result is None:
            raise _StepFailed(
                "等待进入 EFI Shell 超时：请在控制台终端的启动菜单里选"
                "进入 EFI Shell，看到 Shell> 提示符后重试。")
        if result == "manual":
            self.log("用户确认已进入 EFI Shell")
        else:
            self.log("已检测到 EFI Shell 提示符（Shell>）")

    def _step_config_network(self):
        self.driver.send("FS0:\r")
        self._sleep(1)
        self.driver.send("ifconfig -s eth0 dhcp\r")
        matched = self._wait_for(
            ("eth0", "DHCP", "IPv4"), self.timeouts["network"])
        if not matched:
            raise _StepFailed(
                "ifconfig -s eth0 dhcp 无回显：请在终端里手动确认网卡名"
                "（ifconfig -s 列出网卡）后重试。")
        self.driver.send("ping 8.8.8.8\r")
        matched = self._wait_for(
            PING_OK_MARKERS, self.timeouts["network"])
        if not matched:
            raise _StepFailed(
                "ping 8.8.8.8 无回包：EFI Shell 网络未通，请检查 DHCP 与"
                "实例所在子网的路由/安全列表。")
        self.log("网络已通（ping 8.8.8.8 有回包）")

    def _step_download_netboot(self):
        last_error = None
        for name in self.netboot_files:
            self.driver.send(f"tftp {self.tftp_server} {name}\r")
            self._sleep(1)
            self.driver.send(f"{name}\r")
            matched = self._wait_for(
                NETBOOT_MARKERS, self.timeouts["netboot"])
            if matched:
                self.log(f"netboot.xyz 已启动（{name}，命中 {matched!r}）")
                return
            last_error = (f"{name} 下载/启动后未见 netboot.xyz 菜单")
            if len(self.netboot_files) > 1:
                self.log(last_error + "，换下一个架构再试")
            else:
                self.log(last_error)
        raise _StepFailed(
            (last_error or "netboot.xyz 未启动")
            + "：请检查 TFTP 节点是否可达（节点上要有对应架构的启动"
            "文件），或走手动向导。")

    def _step_boot_single_user(self):
        result = self._wait_manual_or_pattern(
            "boot_single_user", (), self.timeouts["manual"])
        if result is None:
            raise _StepFailed(
                "等待进单用户模式超时：请在终端里按指引完成 netboot.xyz "
                "菜单选择与 GRUB 编辑，看到单用户 shell 后点「已完成，"
                "继续」。")
        self.log("用户确认已进单用户模式")
