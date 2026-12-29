#!/usr/bin/env python3
"""本地 TFTP 救砖节点（可开关，不常驻暴露）。

半自动救砖（oci/console_rescue.py）与 Netboot 向导（oci/rescue.py）
都需要一个 TFTP 节点供 EFI Shell 下载 netboot.xyz 启动文件；公共
节点已全部实测超时、默认列表为空（v2.37.0）。本模块在面板服务器
本机跑一个最小 TFTP 服务，平时关闭，需要救砖时才由用户在面板 /
机器人端手动开启，到期自动关闭。

安全模型：
  - 只读（RFC 1350 RRQ + octet 模式 + 512 字节块）：WRQ 一律拒绝，
    非 octet 模式拒绝，只供白名单里的两个 netboot 启动文件。
  - 来源限制：只接受 allowlist（CIDR 列表）里的请求方 IP，其余回
    TFTP ERROR（拒绝访问），绝不无限制服务。
  - 开关受控：开时才在面板安全组放行 UDP 69（只放本次允许来源）
    与 UFW 放行 69/udp（UFW 启用时），关时收回；默认 30 分钟自动关。
  - 状态持久化到 DATA_DIR 下的 tftp_state.json；web 重启时按状态
    文件恢复（未到期则恢复服务与 env，已到期保持关闭）。
  - 开关操作记日志（本模块 logger + 状态文件里的 history）。

本模块不依赖 FastAPI / Telegram / paramiko；不引新依赖。
"""

import contextlib
import errno
import fcntl
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import uuid
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from oci.firewall import (
    TARGET_SECURITY_LIST,
    add_rule,
    delete_rule,
    get_server_egress_ip,
    normalize_source,
    rules_equal,
    validate_rule_input,
)

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# TFTP 监听端口（IANA 标准 69；本机跑 web 的是 root，能绑 69）。
# TFTP listen port (IANA standard 69; the panel runs as root and can bind it).
TFTP_PORT = 69
# TFTP 块大小（RFC 1350 标准 512 字节）。
TFTP_BLOCK_SIZE = 512
# netboot 启动文件与官方下载地址（启动时缺文件就从这里下载并缓存）。
NETBOOT_DOWNLOAD_URLS = {
    "netboot.xyz.efi": "https://boot.netboot.xyz/ipxe/netboot.xyz.efi",
    "netboot.xyz-arm64.efi":
        "https://boot.netboot.xyz/ipxe/netboot.xyz-arm64.efi",
}
# 只供这两个文件（与 oci/rescue.py 的 NETBOOT_EFI_FILES 一致）。
NETBOOT_FILES = tuple(NETBOOT_DOWNLOAD_URLS)
# 启动文件下载超时（秒）与最小合理大小（字节，.efi 是 PE 文件，
# 正常几百 KB；太小说明下载到的是错误页面）。
DOWNLOAD_TIMEOUT = 60
DOWNLOAD_MIN_BYTES = 1024
# 开启 TFTP 时在面板安全组上加的规则描述。
TFTP_RULE_DESCRIPTION = "M_Bot TFTP 救砖节点：69/udp"
# 自动关默认时长（分钟）与允许范围。
DEFAULT_AUTO_OFF_MINUTES = 30
MIN_AUTO_OFF_MINUTES = 5
MAX_AUTO_OFF_MINUTES = 480
# 状态文件与启动文件目录名（都在 DATA_DIR 下）。
STATE_FILENAME = "tftp_state.json"
TFTP_DIRNAME = "tftp"
# 状态历史最多保留条数。
MAX_HISTORY = 50
# 未配置面板安全组时的报错（开关须明确报错，不静默跳过）。
PANEL_SECURITY_LIST_MISSING_ERROR = (
    "未配置面板安全组，无法自动放行 UDP 69：请在部署环境变量里配 "
    "MBOT_PANEL_SECURITY_LIST_ID（面板服务器所在子网的安全列表 OCID）"
    "后再开启 TFTP 节点。")
# 面板安全组 OCID 占位符（与 tgbot/handlers_extra.py 一致）。
PANEL_SECURITY_LIST_PLACEHOLDER = "ocid1.securitylist.oc1..xxxxxxxx"
# =====================================================

# TFTP 操作码。
_OP_RRQ = 1
_OP_WRQ = 2
_OP_DATA = 3
_OP_ACK = 4
_OP_ERROR = 5
# TFTP 错误码（RFC 1350）。
_ERR_NOT_DEFINED = 0
_ERR_NOT_FOUND = 1
_ERR_ACCESS_VIOLATION = 2
_ERR_ILLEGAL_OPERATION = 4

# 传输重试：每块等 ACK 的超时（秒）与重发次数。
_ACK_TIMEOUT = 5
_ACK_RETRIES = 3


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value):
    """ISO 时间串 -> datetime；解析不出返回 None。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def data_dir_default():
    """状态与启动文件所在目录（与 web/config.py 的 DATA_DIR 同款
    解析：环境变量 MBOT_WEB_DATA_DIR，默认 ~/workspace/rbot-clone/web/data）。

    oci 层不 import web.config，避免循环依赖；解析规则保持一致。
    """
    return os.path.expanduser(os.environ.get(
        "MBOT_WEB_DATA_DIR", "~/workspace/rbot-clone/web/data"))


def panel_security_list_id():
    """面板安全组 OCID（环境变量 MBOT_PANEL_SECURITY_LIST_ID）。

    未配置或仍是占位符时返回 ""（调用方按“未配置”报错）。
    """
    value = (os.environ.get("MBOT_PANEL_SECURITY_LIST_ID") or "").strip()
    if not value or "xxxxxxxx" in value:
        return ""
    return value


def _region_of_security_list(sl_id):
    parts = (sl_id or "").split(".")
    if len(parts) >= 4 and parts[0] == "ocid1" \
            and parts[1] == "securitylist":
        return parts[3]
    return None


def _panel_security_list_region():
    """从面板安全组 OCID 里解析区域（ocid1.securitylist.oc1.<区域>.<id>）。

    解析不出返回 None。
    """
    sl_id = panel_security_list_id()
    if not sl_id:
        return None
    parts = sl_id.split(".")
    if len(parts) >= 4 and parts[0] == "ocid1" \
            and parts[1] == "securitylist":
        return parts[3]
    return None


def _rust_op(op, payload, python_fn, extract):
    """machine-ops 纯判定双跑入口（桥不可用时纯 Python，见 _WIRING）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("machine-ops", op, payload, python_fn,
                                extract)


def _is_in_allowlist(client_ip, allowlist):
    """请求方 IP 是否在 allowlist（CIDR 字符串列表）里。

    allowlist 为空 = 一个都不放（默认拒绝，最安全）。
    """
    def _py():
        try:
            addr = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
        for entry in allowlist or []:
            try:
                network = ipaddress.ip_network(entry, strict=False)
            except ValueError:
                continue
            if addr in network:
                return True
        return False

    # 纯判定双跑（tftp_allowlist 只消费 allowed）。非字符串
    # 条目（Python ip_network 认 int 等）只走 Python。
    if isinstance(client_ip, str) and (
            allowlist is None
            or (isinstance(allowlist, (list, tuple))
                and all(isinstance(e, str) for e in allowlist))):
        return _rust_op(
            "tftp_allowlist",
            {"client_ip": client_ip,
             "allowlist": list(allowlist or [])},
            _py, lambda r: r["allowed"])
    return _py()

def ensure_boot_files(data_dir=None, download=True):
    """确保两个 netboot 启动文件就绪（DATA_DIR/tftp/ 下）。

    缺文件且 download=True 时从官方地址下载并缓存（下载失败抛
    ValueError，写明是哪个文件、什么错）；download=False 时只报
    缺哪些文件。返回 {文件名: 是否就绪}。
    """
    base = data_dir or data_dir_default()
    files_dir = os.path.join(base, TFTP_DIRNAME)
    os.makedirs(files_dir, exist_ok=True)
    ready = {}
    for name, url in NETBOOT_DOWNLOAD_URLS.items():
        path = os.path.join(files_dir, name)
        if os.path.isfile(path) and os.path.getsize(path) >= DOWNLOAD_MIN_BYTES:
            ready[name] = True
            continue
        if not download:
            ready[name] = False
            continue
        logger.info("TFTP 启动文件缺失，正在下载：%s <- %s", name, url)
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "M_Bot"})
            with urllib.request.urlopen(request,
                                       timeout=DOWNLOAD_TIMEOUT) as resp:
                data = resp.read()
        except Exception as exc:  # noqa: BLE001 - 下载失败要明确报错
            raise ValueError(
                f"TFTP 启动文件下载失败：{name}（{url}）：{exc}，"
                "请检查面板服务器出站网络后重试") from exc
        if len(data) < DOWNLOAD_MIN_BYTES or not data.startswith(b"MZ"):
            raise ValueError(
                f"TFTP 启动文件下载失败：{name} 下到的不是有效的 .efi "
                f"文件（{len(data)} 字节），请检查网络后重试")
        tmp_path = path + ".tmp"
        with open(tmp_path, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, path)
        logger.info("TFTP 启动文件已下载缓存：%s（%d 字节）",
                    name, len(data))
        ready[name] = True
    return ready


class TFTPServer:
    """最小 TFTP 服务端（只读，RFC 1350）。

    只实现 RRQ + octet 模式 + 512 字节块；WRQ、非 octet 模式、
    白名单外文件一律回 TFTP ERROR。来源限制：请求方 IP 必须在
    allowlist（CIDR 列表）里，否则回 ERROR 2（拒绝访问）。

    跑在一个守护线程里（serve_forever），stop() 停掉。port 默认
    69（本机 root 能绑）；测试时传测试端口。
    """

    def __init__(self, files_dir, allowlist=None, port=TFTP_PORT):
        self.files_dir = files_dir
        self.allowlist = [normalize_source(entry)
                          for entry in (allowlist or [])]
        self.port = port
        self._sock = None
        self._thread = None
        self._stop = threading.Event()

    @property
    def running(self):
        """服务线程是否在跑。"""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self):
        """绑定 UDP 端口并起服务线程。已在跑时直接返回。"""
        if self.running:
            return
        self._stop.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", self.port))
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(
            target=self._serve_loop, daemon=True,
            name=f"tftp-server-{self.port}")
        self._thread.start()
        logger.info("TFTP 服务已启动：UDP %d，文件目录 %s，允许来源 %s",
                    self.port, self.files_dir, self.allowlist)

    def stop(self):
        """停服务线程并关 socket。"""
        self._stop.set()
        thread, self._thread = self._thread, None
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if thread is not None:
            thread.join(timeout=5)
        logger.info("TFTP 服务已停止：UDP %d", self.port)

    # ================= 协议处理 =================

    def _error_packet(self, code, message):
        """TFTP ERROR 包：opcode(2) + code(2) + message + NUL。"""
        return (b"\x00\x05" + code.to_bytes(2, "big")
                + message.encode("utf-8", "ignore") + b"\x00")

    def _serve_loop(self):
        """主循环：收包 → 按操作码分发（只处理 RRQ/WRQ，其余忽略）。"""
        sock = self._sock
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            self._dispatch(sock, addr, data)

    def _dispatch(self, sock, addr, data):
        """按操作码分发一个收到的包（主循环与测试共用）。"""
        if not data or len(data) < 4:
            return
        opcode = int.from_bytes(data[:2], "big")
        if opcode == _OP_RRQ:
            self._handle_rrq(sock, addr, data)
        elif opcode == _OP_WRQ:
            sock.sendto(self._error_packet(
                _ERR_ILLEGAL_OPERATION,
                "TFTP 写操作不允许（本节点只读）"), addr)
            logger.warning("TFTP WRQ 已拒绝：%s", addr[0])
        # DATA/ACK/ERROR 包是某次传输里的，不走主循环处理。

    def _handle_rrq(self, sock, addr, data):
        """处理一个 RRQ：来源检查 → 文件名/模式检查 → 分块发送。"""
        client_ip = addr[0]
        try:
            parts = data[2:].split(b"\x00")
            filename = parts[0].decode("utf-8", "ignore")
            mode = parts[1].decode("utf-8", "ignore").lower() \
                if len(parts) > 1 else ""
        except Exception:  # noqa: BLE001 - 畸形包直接拒绝
            sock.sendto(self._error_packet(
                _ERR_ILLEGAL_OPERATION, "请求格式非法"), addr)
            return
        if not _is_in_allowlist(client_ip, self.allowlist):
            sock.sendto(self._error_packet(
                _ERR_ACCESS_VIOLATION,
                "拒绝访问：你的 IP 不在本次 TFTP 允许来源里"), addr)
            logger.warning("TFTP 请求已拒绝（来源不在 allowlist）：%s "
                           "要 %s", client_ip, filename)
            return
        if mode != "octet":
            sock.sendto(self._error_packet(
                _ERR_ILLEGAL_OPERATION,
                "只支持 octet 模式"), addr)
            logger.warning("TFTP 请求已拒绝（非 octet 模式 %r）：%s",
                           mode, client_ip)
            return
        if filename not in NETBOOT_FILES:
            sock.sendto(self._error_packet(
                _ERR_NOT_FOUND, f"文件不存在：{filename}"), addr)
            logger.warning("TFTP 请求已拒绝（未知文件 %r）：%s",
                           filename, client_ip)
            return
        path = os.path.join(self.files_dir, filename)
        try:
            with open(path, "rb") as handle:
                content = handle.read()
        except OSError as exc:
            sock.sendto(self._error_packet(
                _ERR_NOT_FOUND, f"文件不可读：{filename}"), addr)
            logger.warning("TFTP 请求失败（文件不可读 %s）：%s",
                           filename, exc)
            return
        logger.info("TFTP 开始传输：%s -> %s（%d 字节）",
                    filename, client_ip, len(content))
        self._send_file(sock, addr, content)
        logger.info("TFTP 传输结束：%s -> %s", filename, client_ip)

    def _send_file(self, sock, addr, content):
        """按 512 字节块发 DATA，等 ACK；超时重发，超次放弃。"""
        block = 1
        offset = 0
        sock.settimeout(_ACK_TIMEOUT)
        try:
            while True:
                if self._stop.is_set():
                    return
                chunk = content[offset:offset + TFTP_BLOCK_SIZE]
                packet = (b"\x00\x03" + block.to_bytes(2, "big") + chunk)
                acked = False
                for _ in range(_ACK_RETRIES + 1):
                    if self._stop.is_set():
                        return
                    try:
                        sock.sendto(packet, addr)
                        resp, peer = sock.recvfrom(2048)
                    except socket.timeout:
                        continue
                    except OSError:
                        return
                    if peer != addr or len(resp) < 4:
                        continue
                    opcode = int.from_bytes(resp[:2], "big")
                    if opcode == _OP_ACK and int.from_bytes(
                            resp[2:4], "big") == block:
                        acked = True
                        break
                    if opcode == _OP_ERROR:
                        return
                if not acked:
                    logger.warning("TFTP 传输放弃：%s 第 %d 块无 ACK",
                                   addr[0], block)
                    return
                offset += len(chunk)
                if len(chunk) < TFTP_BLOCK_SIZE:
                    return
                block = (block + 1) % 65536
        finally:
            sock.settimeout(0.5)


def _ufw_bin():
    """ufw 可执行文件路径。

    面板 web 服务的 PATH 里没有 /usr/sbin（systemd Environment 只放
    venv 与 /usr/local/bin、/usr/bin、/bin），只靠 shutil.which("ufw")
    会找不到已安装的 ufw，导致 _ufw_status_active() 误判“状态未知”、
    69/udp 规则根本没加上（.160 实测：UFW 明明 active，节点照常开，
    但规则没放行、TFTP 拉文件直接超时）。先查 PATH，再回退到
    /usr/sbin/ufw 与 /sbin/ufw；都没有才返回 None。
    """
    found = shutil.which("ufw")
    if found:
        return found
    for cand in ("/usr/sbin/ufw", "/sbin/ufw"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


class TFTPManager:
    """TFTP 开关状态机：状态文件 + 服务 + 防火墙 + UFW + 自动关。

    单例见 get_manager()；测试直接 new TFTPManager（自带临时
    data_dir）。cli_factory：无参返回面板安全组对应的 OCIClient
    （web 路由与机器人端各自提供；测试直接传 cli）。
    """

    def __init__(self, data_dir=None, cli_factory=None,
                 check_interval=30, port=TFTP_PORT):
        self.data_dir = data_dir or data_dir_default()
        self.state_path = os.path.join(self.data_dir, STATE_FILENAME)
        self.files_dir = os.path.join(self.data_dir, TFTP_DIRNAME)
        self.cli_factory = cli_factory
        self.check_interval = check_interval
        self.port = port
        self._server = None
        self._own_node_ip = None  # 本进程起服务时写入 env 的节点 IP
        self._own_session_id = None
        self._panel_cli = None  # 开时用的面板 OCI 客户端（关时收回规则用）
        self._watchdog_thread = None
        self._watchdog_stop = threading.Event()
        self._lock = threading.Lock()
        self._run_status_fn = None  # 测试注入：run_id -> 状态字符串
        self._node_ip_fn = None  # 测试注入：() -> 节点 IP

    # ================= 跨进程锁 =================

    @contextlib.contextmanager
    def _cross_process_lock(self, blocking=True):
        """状态文件跨进程锁（web/bot 两进程共用，审查修复）。

        threading.Lock 只同步本进程；start/stop/tick/restore 在
        两进程并发时会互相覆盖状态、误删对方刚开的规则。所有
        对外操作在 flock 内重读状态再动作。blocking=False 时
        拿不到锁 yield False（tick 跳过本轮，下轮再试）。
        """
        os.makedirs(self.data_dir, exist_ok=True)
        lock_path = os.path.join(self.data_dir, "tftp_state.lock")
        with open(lock_path, "a+", encoding="utf-8") as lock_file:
            flags = fcntl.LOCK_EX
            if not blocking:
                flags |= fcntl.LOCK_NB
            try:
                fcntl.flock(lock_file, flags)
            except BlockingIOError:
                yield False
                return
            try:
                yield True
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

    # ================= 状态文件 =================

    def _default_state(self):
        return {
            "enabled": False,
            "node_ip": None,
            "started_at": None,
            "expires_at": None,
            "auto_off_minutes": None,
            "allowed_source": None,
            "allowed_source_kind": None,
            "stop_after_run_id": None,
            "firewall": None,
            "operator": None,
            "history": [],
        }

    def load_state(self):
        """读状态文件；没有/损坏时返回默认关闭状态（损坏记日志）。"""
        try:
            with open(self.state_path, encoding="utf-8") as handle:
                state = json.load(handle)
            if not isinstance(state, dict):
                raise ValueError("状态文件不是 JSON 对象")
            merged = self._default_state()
            merged.update(state)
            return merged
        except FileNotFoundError:
            return self._default_state()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("TFTP 状态文件损坏，按关闭处理（%s）：%s",
                           self.state_path, exc)
            return self._default_state()

    def _save_state(self, state):
        """原子写状态文件（先写临时文件再替换）。"""
        os.makedirs(self.data_dir, exist_ok=True)
        tmp_path = self.state_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.state_path)

    def _record(self, state, action, operator, detail=""):
        """往状态历史里记一条（最多保留 MAX_HISTORY 条）。"""
        entry = {"ts": _now_iso(), "action": action,
                 "operator": operator or "", "detail": detail or ""}
        history = list(state.get("history") or [])
        history.append(entry)
        state["history"] = history[-MAX_HISTORY:]
        logger.info("TFTP %s（操作人 %s）：%s", action,
                    operator or "-", detail or "")

    # ================= 对外状态 =================

    def status_dict(self, readonly=False):
        """给面板 / 机器人端的状态快照（可 JSON 序列化）。

        enabled 为 True 且已到期时，先做一次到期检查再返回
        （状态文件里的过期开启不会一直谎报开启中）。
        """
        import contextlib
        with (contextlib.nullcontext() if readonly else self._lock), \
                (contextlib.nullcontext() if readonly
                 else self._cross_process_lock()):
            state = self.load_state()
            expired = self._is_expired(state)
            if state.get("enabled") and expired and not readonly:
                state = self._do_stop_locked(
                    state, operator="auto", reason="到期自动关")
            elif not state.get("enabled") and not readonly:
                # 别的进程已经关了（状态 disabled）：本进程还跑着的
                # 服务必须停掉，否则状态显示关、UDP 69 还在供文件
                # （跨进程假关闭）。只停自己的，不动防火墙/状态。
                self._stop_own_server_locked()
                if state.get("firewall"):
                    self._ensure_watchdog_locked()
            ready = {}
            for name in NETBOOT_FILES:
                path = os.path.join(self.files_dir, name)
                ready[name] = (os.path.isfile(path)
                               and os.path.getsize(path)
                               >= DOWNLOAD_MIN_BYTES)
            return {
                "enabled": bool(state.get("enabled")),
                "expired": bool(state.get("enabled") and expired),
                "node_ip": state.get("node_ip"),
                "started_at": state.get("started_at"),
                "expires_at": state.get("expires_at"),
                "auto_off_minutes": state.get("auto_off_minutes"),
                "allowed_source": state.get("allowed_source"),
                "allowed_source_kind": state.get("allowed_source_kind"),
                "stop_after_run_id": state.get("stop_after_run_id"),
                "firewall": state.get("firewall"),
                "firewall_cleanup": state.get("firewall_cleanup"),
                "operator": state.get("operator"),
                "server_running": bool(
                    (_srv := self._server) is not None and _srv.running),
                "server_port": self.port,
                "files_ready": ready,
                "files_dir": self.files_dir,
                "panel_security_list_configured": bool(
                    panel_security_list_id()),
                "history": list(state.get("history") or [])[-10:],
            }

    def _is_expired(self, state):
        """状态是否已到期。

        未开启不算到期；已开启但无 expires_at / 解析不出时视为
        已到期（P1）：开启必须带自动关时间，缺了说明状态损坏或
        被人改过，绝不无限期暴露 UDP 69。
        """
        enabled = bool(state.get("enabled"))
        expires_at = state.get("expires_at")
        now = datetime.now(timezone.utc)

        def _py():
            if not enabled:
                return False
            expires = _parse_iso(expires_at)
            if expires is None:
                return True
            return now >= expires

        # 纯判定双跑（tftp_expired 只消费 expired；now 由 Python
        # 读时钟传入）。Rust ISO 只认生产写出的形态，更宽的
        # fromisoformat 形态只走 Python。
        iso_ok = expires_at is None or (
            isinstance(expires_at, str) and (not expires_at or re.match(
                r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}"
                r"(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)?)?$",
                expires_at)))
        if iso_ok:
            payload = {"enabled": enabled,
                       "expires_at": expires_at,
                       "now_iso": now.isoformat()}
            minutes = state.get("auto_off_minutes")
            if type(minutes) is int:
                payload["auto_off_minutes"] = minutes
            return _rust_op("tftp_expired", payload, _py,
                            lambda r: r["expired"])
        return _py()
    def _stop_own_server_locked(self):
        """只停本进程的 TFTP 服务并清本进程写入的 env（调用方持锁）。

        跨进程关节点时用：状态文件已是 disabled，防火墙/UFW 已由
        执行关闭的那个进程收回，这里绝不重复删规则、绝不回写
        状态文件，只确保本进程不再供文件（假关闭修复）。
        """
        server, self._server = self._server, None
        if server is not None:
            server.stop()
            logger.info("TFTP 状态已关闭，停掉本进程残留的服务")
        node, self._own_node_ip = self._own_node_ip, None
        if node and os.environ.get("MBOT_TFTP_NODE") == node:
            os.environ.pop("MBOT_TFTP_NODE", None)
        self._panel_cli = None

    # ================= UFW =================

    def _ufw_status_text(self):
        """`ufw status` 输出文本；没有 ufw / 执行失败返回 None。"""
        if _ufw_bin() is None:
            return None
        try:
            proc = subprocess.run(
                [_ufw_bin(), "status"], capture_output=True, text=True,
                timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        return (proc.stdout or "") + (proc.stderr or "")

    def _ufw_status_active(self):
        """UFW 是否启用（`ufw status` 含 "Status: active"）。

        没有 ufw 命令 / 执行失败时返回 None（未知）。
        """
        output = self._ufw_status_text()
        if output is None:
            return None
        if "Status: active" in output:
            return True
        if "Status: inactive" in output:
            return False
        return None

    def ufw_active(self):
        """对外：UFW 是否启用（True / False / None 未知）。"""
        return self._ufw_status_active()

    def _cli_for_target(self, target_id=None, profile=None):
        if self.cli_factory is None:
            return None
        try:
            return self.cli_factory(target_id, profile)
        except TypeError:
            pass
        try:
            return self.cli_factory(target_id)
        except TypeError:
            return self.cli_factory()

    def _ufw_apply(self, allow, spec=None):
        """UFW 放行 / 收回 69/udp（尽力而为）。

        返回 (applied, note)：UFW 未启用或无命令时不执行，note 说明
        原因；执行失败记日志、不抛异常（OCI 安全列表才是主防线）。
        """
        active = self._ufw_status_active()
        if active is not True:
            return False, ("UFW 未启用，只走 OCI 安全列表"
                           if active is False else
                           "UFW 状态未知，未改 UFW 规则")
        if allow:
            # 69/udp 原本就全放行时不算本次加的：applied=False，
            # 关时不删原有规则（与 OCI already_existed 同款，P1）。
            # 必须精确匹配（审查修复）：首列恰为 69/udp（169/udp
            # 不算、69/udp (v6) 只覆盖 IPv6 不算）、ALLOW IN、
            # 来源 Anywhere；只放行特定来源的既有规则不覆盖本次
            # 来源，仍须执行 allow（ufw delete allow 69/udp 只删
            # 全放行那条，不误删来源限定规则）。
            status_text = self._ufw_status_text()
            if status_text is None:
                raise ValueError(
                    "UFW 已启用但规则列表读取失败，无法确认放行，"
                    "已中止开启，请重试")
            v6_present = False
            for line in status_text.splitlines():
                f6 = line.split(" # ", 1)[0].split()
                if len(f6) >= 2 and f6[0] == "69/udp" and \
                        "(v6)" in f6[1:3]:
                    v6_present = True
            # 服务只监听 IPv4：只加 IPv4 限定规则（审查修复）
            spec = "v4"
            self._ufw_spec = "v4"
            for line in status_text.splitlines():
                # 普通 status: "69/udp ALLOW Anywhere"（无 IN）；
                # verbose: "69/udp ALLOW IN Anywhere"。两种都认，
                # 但首列恰 69/udp（169/udp、69/udp (v6) 不算）、
                # 来源恰 Anywhere（特定来源不算覆盖）。
                fields = line.split(" # ", 1)[0].split()
                if len(fields) >= 3 and fields[0] == "69/udp" \
                        and fields[1].upper() == "ALLOW":
                    rest = fields[2:]
                    if rest and rest[0].upper() == "IN":
                        rest = rest[1:]
                    if rest and rest[0].lower() == "anywhere" \
                            and len(rest) == 1:
                        return False, "UFW 69/udp 原本已全放行，不重复添加"
        if spec == "v4":
            cmd = [_ufw_bin()] + ([] if allow else ["delete"]) + [
                "allow", "from", "0.0.0.0/0", "to", "any",
                "port", "69", "proto", "udp"]
        else:
            cmd = ([_ufw_bin(), "allow", "69/udp"] if allow else
                   [_ufw_bin(), "delete", "allow", "69/udp"])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("UFW %s 失败：%s", "放行" if allow else "收回",
                           exc)
            return False, f"UFW {'放行' if allow else '收回'}失败：{exc}"
        output = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            logger.warning("UFW %s 失败（退出码 %d）：%s",
                           "放行" if allow else "收回",
                           proc.returncode, output.strip())
            return False, (f"UFW {'放行' if allow else '收回'}失败："
                           f"{output.strip()[:200]}")
        logger.info("UFW 已%s 69/udp", "放行" if allow else "收回")
        return True, f"UFW 已{'放行' if allow else '收回'} 69/udp"

    def _ufw_delete(self, spec=None):
        if spec == "any":
            spec = "v4"  # 历史 any 只删 IPv4，不扩大范围
        """收回 UFW 69/udp，返回是否已确认不存在。

        UFW 未启用/无命令视为无需删（True）；命令执行失败
        返回 False，调用方保留待清理归属重试。
        """
        active = self._ufw_status_active()
        if active is None:
            return False  # 状态未知：保留待清理，不报假成功
        if active is not True:
            return True
        # 全放行规则已不存在时无需删（delete 不存在规则会报错，
        # 不能因此永久待清理）。读取失败同样保留待清理。
        status_text = self._ufw_status_text()
        if status_text is None:
            return False
        present = False
        for line in status_text.splitlines():
            fields = line.split(" # ", 1)[0].split()
            if len(fields) >= 3 and fields[0] == "69/udp" \
                    and fields[1].upper() == "ALLOW":
                rest = fields[2:]
                if rest and rest[0].upper() == "IN":
                    rest = rest[1:]
                if rest and rest[0].lower() == "anywhere":
                    present = True
            if spec != "v4" and len(fields) >= 4 \
                    and fields[0] == "69/udp" and fields[1] == "(v6)" \
                    and fields[2].upper() == "ALLOW":
                present = True
        if not present:
            return True
        applied, _note = self._ufw_apply(allow=False, spec=spec)
        return bool(applied)

    # ================= 防火墙（OCI 安全列表） =================

    def _tftp_rule(self, source):
        """本次 TFTP 的 OCI 入方向规则（UDP 69，单来源）。"""
        return validate_rule_input(
            "udp", port_min=TFTP_PORT, port_max=TFTP_PORT, source=source,
            description=TFTP_RULE_DESCRIPTION)

    def _rule_exists(self, cli, sl_id, rule):
        """面板安全组里是否已有这条规则（有则不重复加）。"""
        try:
            from oci.firewall import _get_security_list
            current = _get_security_list(cli, sl_id)
            if not isinstance(current, dict) or not isinstance(
                    current.get("ingress-security-rules"), list):
                raise ValueError(
                    "安全列表读取结果无效，拒绝整表更新")
            rules = current["ingress-security-rules"]
            return any(rules_equal(r, rule) for r in rules)
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("TFTP 防火墙复核读取失败：%s", exc)
            raise ValueError(
                f"安全列表读取失败，拒绝更新：{exc}") from exc

    def _open_firewall(self, cli, source, target_id=None):
        """在面板安全组上加 UDP 69 规则。返回 firewall 记录 dict。"""
        sl_id = target_id or panel_security_list_id()
        if not sl_id:
            raise ValueError(PANEL_SECURITY_LIST_MISSING_ERROR)
        rule = self._tftp_rule(source)
        if self._rule_exists(cli, sl_id, rule):
            logger.info("TFTP 防火墙规则已存在，不重复添加：%s", source)
            return {"target_type": TARGET_SECURITY_LIST,
                    "target_id": sl_id, "rule": rule,
                    "already_existed": True}
        if self._rule_exists(cli, sl_id, rule):
            return {"target_type": TARGET_SECURITY_LIST,
                    "target_id": sl_id, "rule": rule,
                    "already_existed": True,
                    "profile": getattr(cli, "_mbot_profile", None)}
        try:
            added = add_rule(cli, target_type=TARGET_SECURITY_LIST,
                             target_id=sl_id, rule=rule)
        except Exception as exc:
            # 更新可能已提交但复核失败：把自有归属记录挂到异常
            # 上，start 回滚/待清理保留它，避免下次开启误认
            # 外部既有规则永不收回（审查修复）。
            exc._mbot_firewall_record = {
                "target_type": TARGET_SECURITY_LIST,
                "target_id": sl_id, "rule": rule,
                "already_existed": False,
                "profile": getattr(cli, "_mbot_profile", None)}
            raise
        # add_rule 查重命中（并发下刚被别人加上）同样算已存在，
        # 关闭时不能删掉不属于本次 TFTP 的规则。
        already_existed = bool(
            isinstance(added, dict) and added.get("already_exists"))
        logger.info("TFTP 防火墙规则%s：UDP 69 <- %s（安全列表 …%s）",
                    "已存在，不重复添加" if already_existed else "已添加",
                    source, sl_id[-8:])
        return {"target_type": TARGET_SECURITY_LIST,
                "target_id": sl_id, "rule": rule,
                "already_existed": already_existed,
                "profile": getattr(cli, "_mbot_profile", None)}

    def _close_firewall(self, cli, firewall_record):
        """按记录删 UDP 69 规则。找不到就记日志、不报错。

        already_existed=True 的规则是开启前就存在的（别人/别的
        进程加的），绝不删（P1）：关节点只能收回自己加的那条。
        返回 True 表示规则已确认不存在（删掉/原本不存在/不归
        本次管），False 表示删除失败或无客户端，调用方须保留
        待清理记录重试（审查修复）。
        """
        if not firewall_record:
            return True
        if firewall_record.get("already_existed"):
            logger.info("TFTP 防火墙规则开启前已存在，不删除原规则")
            return True
        rule = firewall_record.get("rule")
        sl_id = firewall_record.get("target_id")
        if not rule or not sl_id:
            return True
        if cli is None:
            logger.warning("TFTP 防火墙收回跳过：无 OCI 客户端（规则 %s "
                           "可能仍在，请人工检查面板安全组）",
                           firewall_record)
            return False
        try:
            delete_rule(cli, target_type=TARGET_SECURITY_LIST,
                        target_id=sl_id, rule=rule)
            logger.info("TFTP 防火墙规则已收回：UDP 69（安全列表 …%s）",
                        sl_id[-8:])
            return True
        except ValueError as exc:
            logger.info("TFTP 防火墙规则收回时未找到（可能已被别人删掉，"
                        "不报错）：%s", exc)
            return True
        except Exception as exc:  # noqa: BLE001 - 收回失败保留记录重试
            logger.warning("TFTP 防火墙规则收回失败（保留待清理记录）：%s",
                           exc)
            return False

    # ================= 开 / 关 =================

    def start(self, operator, auto_off_minutes=DEFAULT_AUTO_OFF_MINUTES,
              allowed_source=None, allowed_source_kind=None,
              node_ip=None, stop_after_run_id=None, cli=None,
              download=True):
        """开启 TFTP 节点。

        流程：校验时长/来源 → 确保启动文件（缺了就下载）→ 定节点 IP
        （面板本机出口 IP）→ 面板安全组放行 UDP 69（未配安全组直接
        报错，不静默跳过）→ UFW 放行（启用时）→ 起服务 → 写 env 与
        状态文件 → 起自动关守护线程。任何一步失败，已做的防火墙改动
        会尽力回滚。已开启时抛 ValueError。
        返回 status_dict()。
        """
        with self._lock, self._cross_process_lock():
            state = self.load_state()
            if state.get("enabled") and not self._is_expired(state):
                raise ValueError(
                    "TFTP 节点已开启（节点 "
                    f"{state.get('node_ip') or '?'}，到期 "
                    f"{state.get('expires_at') or '?'}），请先关闭再重开")
            if state.get("enabled") and self._is_expired(state):
                state = self._do_stop_locked(
                    state, operator="auto", reason="到期自动关")
            if not state.get("enabled"):
                self._stop_own_server_locked()
            minutes = auto_off_minutes
            if not isinstance(minutes, int) or isinstance(minutes, bool) \
                    or not MIN_AUTO_OFF_MINUTES <= minutes \
                    <= MAX_AUTO_OFF_MINUTES:
                raise ValueError(
                    f"自动关时长须为 {MIN_AUTO_OFF_MINUTES}–"
                    f"{MAX_AUTO_OFF_MINUTES} 的整数分钟，收到 {minutes!r}")
            if not allowed_source:
                raise ValueError("开启 TFTP 节点必须指定允许来源")
            source = normalize_source(allowed_source)
            ready = ensure_boot_files(self.data_dir, download=download)
            missing = [name for name, ok in ready.items() if not ok]
            if missing:
                raise ValueError(
                    "TFTP 启动文件未就绪（缺 "
                    + "、".join(missing) + "），下载失败或被禁用，请检查"
                    "面板服务器出站网络后重试")
            node = node_ip or (self._node_ip_fn() if self._node_ip_fn
                               else get_server_egress_ip())
            sl_id = panel_security_list_id()
            if not sl_id:
                raise ValueError(PANEL_SECURITY_LIST_MISSING_ERROR)
            panel_cli = cli
            if panel_cli is None and self.cli_factory is not None:
                panel_cli = self.cli_factory()
            if panel_cli is None:
                raise ValueError(
                    "无法获取面板安全组对应的 OCI 客户端，无法自动放行 "
                    "UDP 69（请确认面板安全组所在区域的账号已配置）")
            firewall_record = None
            server = None
            # 上次关闭删规则失败留下的待清理记录：先补删；同来源
            # 残留规则删不掉时继承自有归属（审查修复），不能被
            # _open_firewall 标成 already_existed 后永久遗留。
            pending_record = state.get("firewall") or {}
            pending_own = None
            if pending_record.get("rule") and not \
                    pending_record.get("already_existed"):
                pending_cli = panel_cli
                if pending_record.get("target_id") != sl_id or \
                        pending_record.get("profile"):
                    try:
                        pending_cli = self._cli_for_target(
                            pending_record.get("target_id"),
                            pending_record.get("profile"))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "TFTP 待清理目标 %s 客户端获取失败：%s",
                            pending_record.get("target_id"), exc)
                        pending_cli = None
                if not self._close_firewall(pending_cli, pending_record):
                    pending_own = pending_record
                else:
                    state["firewall"] = dict(
                        pending_record, already_existed=True)
                    self._save_state(state)
            # UFW 待清理归属继承：上次自己加的 UFW 规则删失败
            # 遗留时，本次即使看到已放行也仍算自有，关闭时再删。
            pending_ufw_own = bool(pending_record.get("ufw_applied"))
            if pending_ufw_own:
                # 先试补删，删掉后本次重新加、归属自然归本次。
                if self._ufw_delete(pending_record.get("ufw_spec")):
                    pending_ufw_own = False
            # 旧清理结果先落盘（审查修复）：本次开启随后失败
            # 回滚时，已完成的旧清理不能被旧记录复活误删。
            if pending_own is not None:
                state["firewall"] = dict(
                    pending_own, ufw_applied=pending_ufw_own)
            elif pending_ufw_own:
                state["firewall"] = dict(
                    pending_record, already_existed=True,
                    ufw_applied=True)
            elif pending_record:
                state["firewall"] = None
            if pending_record:
                self._save_state(state)
            if pending_own is not None and (
                    pending_own.get("rule") != self._tftp_rule(source)
                    or pending_own.get("target_id")
                    != panel_security_list_id()
                    or pending_own.get("target_type")
                    != TARGET_SECURITY_LIST):
                raise ValueError(
                    "上次 TFTP 防火墙规则待清理且删除仍失败，"
                    "请稍后重试开启（避免遗留旧规则）")
            if pending_own is not None and pending_own.get("profile") \
                    and getattr(panel_cli, "_mbot_profile", None) \
                    and pending_own.get("profile") != getattr(
                        panel_cli, "_mbot_profile", None):
                raise ValueError(
                    "上次 TFTP 防火墙规则待清理（账号 "
                    f"{pending_own.get('profile')}）且删除仍失败，"
                    "请稍后重试开启（避免覆盖原归属）")
            try:
                firewall_record = self._open_firewall(panel_cli, source)
                if pending_own is not None and \
                        firewall_record.get("rule") == \
                        pending_own.get("rule") and \
                        firewall_record.get("target_id") == \
                        pending_own.get("target_id"):
                    firewall_record = dict(firewall_record,
                                           already_existed=False)
                ufw_applied, ufw_note = self._ufw_apply(allow=True)
                if not ufw_applied and "失败" in (ufw_note or ""):
                    raise ValueError(ufw_note)
                ufw_added_now = ufw_applied
                if pending_ufw_own:
                    ufw_applied = True
                firewall_record = dict(
                    firewall_record, ufw_applied=ufw_applied,
                    ufw_note=ufw_note,
                    ufw_spec="any" if pending_ufw_own and
                    (pending_record.get("ufw_spec") or "any") == "any"
                    else getattr(self, "_ufw_spec", "any")
                    if ufw_added_now else
                    (pending_record.get("ufw_spec") or "any")
                    if pending_ufw_own else getattr(
                        self, "_ufw_spec", "any"))
                server = TFTPServer(self.files_dir, allowlist=[source],
                                    port=self.port)
                server.start()
            except Exception as exc:
                if server is not None:
                    try:
                        server.stop()
                    except Exception:
                        pass
                    server = None
                if firewall_record is None:
                    firewall_record = getattr(
                        exc, "_mbot_firewall_record", None)
                if firewall_record is not None and pending_ufw_own:
                    firewall_record = dict(
                        firewall_record, ufw_applied=True,
                        ufw_spec=pending_record.get("ufw_spec") or "any")
                if firewall_record is not None:
                    # 回滚结果分别落盘（审查修复）：已成功清理的
                    # 归属清除，仍失败的保留待清理，避免旧记录
                    # 在管理员重建同规则后误删。
                    oci_closed = self._close_firewall(
                        panel_cli, firewall_record)
                    if oci_closed:
                        state["firewall"] = dict(
                            firewall_record, already_existed=True)
                        state["enabled"] = False
                        try:
                            self._save_state(state)
                        except Exception:
                            pass
                    ufw_closed = True
                    if firewall_record.get("ufw_applied"):
                        ufw_closed = self._ufw_delete(
                            firewall_record.get("ufw_spec"))
                    remaining = dict(firewall_record)
                    if oci_closed:
                        remaining["already_existed"] = True
                    if ufw_closed:
                        remaining["ufw_applied"] = False
                    if remaining.get("already_existed") and not \
                            remaining.get("ufw_applied"):
                        state["firewall"] = None
                    else:
                        state["firewall"] = remaining
                    state["enabled"] = False
                    try:
                        self._save_state(state)
                    except Exception:
                        pass
                    if state["firewall"] is not None:
                        self._ensure_watchdog_locked()
                if server is not None:
                    server.stop()
                raise
            now = datetime.now(timezone.utc)
            expires = now + timedelta(minutes=minutes)
            self._server = server
            # 留住开时用的面板客户端：关（手动/到期/轮次结束）时收回
            # 防火墙规则要用它；跨进程关（机器人端关网页端开的节点）
            # 时走 cli_factory。
            self._panel_cli = panel_cli
            session_id = uuid.uuid4().hex
            self._own_session_id = session_id
            state.update({
                "enabled": True,
                "session_id": session_id,
                "node_verified": True,
                "node_ip": node,
                "started_at": now.isoformat(),
                "expires_at": expires.isoformat(),
                "auto_off_minutes": minutes,
                "allowed_source": source,
                "allowed_source_kind": allowed_source_kind or "",
                "stop_after_run_id": stop_after_run_id or None,
                "firewall": firewall_record,
                "operator": operator or "",
            })
            os.environ["MBOT_TFTP_NODE"] = node
            self._own_node_ip = node
            self._restore_pending = False
            self._record(state, "start", operator,
                         f"节点 {node}，来源 {source}，"
                         f"{minutes} 分钟后自动关"
                         + (f"，关联救砖轮次 {stop_after_run_id}"
                            if stop_after_run_id else ""))
            self._save_state(state)
            self._ensure_watchdog_locked()
            return self._status_locked(state)

    def stop(self, operator, reason="manual"):
        """关闭 TFTP 节点：停服务、收回防火墙、清 env。

        未开启时直接返回当前状态（不报错）。防火墙规则找不到时记
        日志、不报错。
        """
        with self._lock, self._cross_process_lock():
            state = self._load_state_checked()
            if state is None:
                raise OSError("TFTP 状态读取失败，请重试关闭")
            if not state.get("enabled"):
                # 状态已关但本进程服务还跑着（别的进程关的）：停掉
                # 自己的，不重复收防火墙（跨进程假关闭，P1）。
                self._stop_own_server_locked()
                if state.get("firewall"):
                    self._ensure_watchdog_locked()
                result = self._status_locked(state)
                result["already_off"] = True
                return result
            state = self._do_stop_locked(state, operator=operator,
                                         reason=reason)
            return self._status_locked(state)

    def _do_stop_locked(self, state, operator, reason, cli=None,
                        auto=False):
        """关的实际执行（调用方须已持锁；不返回 status，只改 state）。

        cli：收回防火墙规则用的面板客户端；不传时用开时留住的那个，
        再没有就走 cli_factory，都没有则只记日志（规则可能仍在）。
        """
        state["enabled"] = False
        _fw = state.get("firewall") or {}
        if _fw and _fw.get("ufw_applied") is None:
            state["firewall_cleanup"] = "manual"
        if auto:
            _srv, self._server = self._server, None
            if _srv is not None:
                _srv.stop()
            _own, self._own_node_ip = self._own_node_ip, None
            if _own and os.environ.get("MBOT_TFTP_NODE") == _own:
                os.environ.pop("MBOT_TFTP_NODE", None)
        self._save_state(state)
        server, self._server = self._server, None
        if server is not None:
            server.stop()
        _own, self._own_node_ip = self._own_node_ip, None
        if _own and os.environ.get("MBOT_TFTP_NODE") == _own:
            os.environ.pop("MBOT_TFTP_NODE", None)
        panel_cli = cli if cli is not None else self._panel_cli
        if panel_cli is None and self.cli_factory is not None:
            try:
                panel_cli = self.cli_factory()
            except Exception as exc:  # noqa: BLE001 - 取不到 cli 只影响收回
                logger.warning("TFTP 关闭时取面板 OCI 客户端失败（防火墙"
                               "规则可能未收回）：%s", exc)
        firewall_before = state.get("firewall") or {}
        closed = self._close_firewall(panel_cli, state.get("firewall"))
        if closed and firewall_before.get("rule"):
            state["firewall"] = dict(firewall_before,
                                     already_existed=True)
            self._save_state(state)
        # 删不掉自己加的规则（无客户端/OCI 删除失败）：保留
        # firewall 记录待清理（审查修复），tick 补删；直接清掉
        # 记录会让 UDP 69 放行永久遗留且无人知晓。
        pending_firewall = None
        if not closed and firewall_before.get("rule") \
                and not firewall_before.get("already_existed"):
            pending_firewall = firewall_before
            logger.warning("TFTP 关闭时防火墙规则未删掉，保留待清理"
                           "记录，tick 将重试")
        self._panel_cli = None
        # UFW 只收回本次真加上的；ufw_applied=False 说明 69/udp
        # 原本就放行，删了就是删原规则（P1）。旧状态记录没这个
        # 字段时按旧行为收回。
        firewall_record = firewall_before
        cleanup = "manual" if state.get(
            "firewall_cleanup") == "manual" else "removed"
        if firewall_record.get("ufw_applied") is None and \
                firewall_before:
            cleanup = "manual"
        if firewall_record.get("ufw_applied") is None:
            logger.warning("TFTP 关闭时 UFW 归属未知（旧记录），"
                           "不登记自动删除，请人工检查 69/udp 规则")
        if firewall_record.get("ufw_applied") is True:
            if self._ufw_delete(firewall_record.get("ufw_spec")):
                if pending_firewall is not None:
                    pending_firewall = dict(pending_firewall,
                                            ufw_applied=False)
            else:
                # UFW 删除失败保留自有归属待清理（审查修复）：
                # OCI 已删时标 already_existed 只重试 UFW。
                base = pending_firewall or dict(firewall_before)
                base["ufw_applied"] = True
                if closed:
                    base["already_existed"] = True
                pending_firewall = base
                logger.warning("TFTP 关闭时 UFW 规则未删掉，保留"
                               "待清理记录，tick 将重试")
        node = state.get("node_ip")
        if node and self._own_node_ip == node and \
                os.environ.get("MBOT_TFTP_NODE") == node:
            os.environ.pop("MBOT_TFTP_NODE", None)
        if self._own_node_ip == node:
            self._own_node_ip = None
        detail = (f"节点 {node or '?'}，原因：{reason}")
        state.update({
            "enabled": False,
            "node_ip": None,
            "started_at": None,
            "expires_at": None,
            "auto_off_minutes": None,
            "allowed_source": None,
            "allowed_source_kind": None,
            "stop_after_run_id": None,
            "firewall": pending_firewall,
            "firewall_cleanup": "pending" if pending_firewall
            else cleanup,
            "operator": operator or "",
        })
        self._record(state, "stop", operator, detail)
        self._save_state(state)
        if pending_firewall is not None:
            self._ensure_watchdog_locked()
        return state

    def _status_locked(self, state):
        """按给定 state 拼 status（调用方须已持锁）。"""
        ready = {}
        for name in NETBOOT_FILES:
            path = os.path.join(self.files_dir, name)
            ready[name] = (os.path.isfile(path)
                           and os.path.getsize(path)
                           >= DOWNLOAD_MIN_BYTES)
        return {
            "enabled": bool(state.get("enabled")),
            "node_ip": state.get("node_ip"),
            "started_at": state.get("started_at"),
            "expires_at": state.get("expires_at"),
            "auto_off_minutes": state.get("auto_off_minutes"),
            "allowed_source": state.get("allowed_source"),
            "allowed_source_kind": state.get("allowed_source_kind"),
            "stop_after_run_id": state.get("stop_after_run_id"),
            "firewall": state.get("firewall"),
                "firewall_cleanup": state.get("firewall_cleanup"),
            "operator": state.get("operator"),
            "server_running": bool(
                self._server is not None and self._server.running),
            "server_port": self.port,
            "files_ready": ready,
            "files_dir": self.files_dir,
            "panel_security_list_configured": bool(
                panel_security_list_id()),
            "history": list(state.get("history") or [])[-10:],
        }

    # ================= 自动关（守护线程） =================

    def _run_finished(self, run_id):
        """关联的救砖轮次是否已结束（done / failed / stopped）。

        轮次不存在或查不到时返回 None（不据此自动关，避免轮次表
        刚建还没入库就误关）。测试可注入 _run_status_fn。
        """
        if not run_id:
            return None
        if self._run_status_fn is not None:
            try:
                status = self._run_status_fn(run_id)
            except Exception:  # noqa: BLE001 - 查不到就不关
                return None
            if status is None:
                return None
            return status in ("done", "failed", "stopped")
        try:
            from web.routes.console_rescue import _RUNS, _RUNS_LOCK
            with _RUNS_LOCK:
                run = _RUNS.get(run_id)
            if run is None:
                return None
            return run.status in ("done", "failed", "stopped")
        except Exception:  # noqa: BLE001 - web 层不可用时不自动关
            return None

    def _retry_pending_firewall_locked(self, state):
        """补删关闭时遗留的防火墙规则（持锁调用）。

        OCI 与 UFW 两项独立尝试、独立保存结果（审查修复）：
        一项失败不阻断另一项；两项都完成才清记录落盘。
        """
        record = state.get("firewall")
        if not record:
            return
        record = dict(record)
        changed = False
        if record.get("ufw_applied"):
            if self._ufw_delete(record.get("ufw_spec")):
                record["ufw_applied"] = False
                state["firewall"] = record
                self._save_state(state)
                changed = True
        oci_pending = bool(record.get("rule")) and not \
            record.get("already_existed")
        if oci_pending:
            panel_cli = self._panel_cli
            if panel_cli is None and self.cli_factory is not None:
                try:
                    panel_cli = self._cli_for_target(
                        record.get("target_id"), record.get("profile"))
                except Exception as exc:  # noqa: BLE001 - 下轮再试
                    logger.warning("TFTP 待清理防火墙取 OCI 客户端失败"
                                   "（保留记录重试）：%s", exc)
                    panel_cli = None
            if panel_cli is not None and \
                    self._close_firewall(panel_cli, record):
                record["already_existed"] = True
                oci_pending = False
                changed = True
        if not oci_pending and not record.get("ufw_applied"):
            state["firewall"] = None
            if state.get("firewall_cleanup") != "manual":
                state["firewall_cleanup"] = "removed"
            self._save_state(state)
            logger.info("TFTP 待清理防火墙规则已补删")
        elif changed:
            state["firewall"] = record
            self._save_state(state)

    def _probe_own_tftp(self):
        """探本机 UDP 端口占用者是否为本节点 TFTP 服务。

        发 WRQ 探针：本服务回 ERROR 且消息含只读标记；无关
        服务无响应或回不同内容时返回 False（审查修复）。
        """
        try:
            with socket.socket(socket.AF_INET,
                               socket.SOCK_DGRAM) as sock:
                sock.settimeout(2)
                sock.sendto(b"\x00\x02mbot-probe\x00octet\x00",
                            ("127.0.0.1", self.port))
                data, _addr = sock.recvfrom(2048)
        except OSError:
            return False
        return len(data) >= 4 and data[:2] == b"\x00\x05" and \
            "只读" in data[4:].decode("utf-8", "ignore")

    def _retry_unverified_locked(self, state):
        """未验证节点有限重试：探占用者或端口释放后重新绑定。"""
        node = state.get("node_ip")
        probed = self._probe_own_tftp()
        if self._is_expired(state):
            return
        if probed:
            state["node_verified"] = True
            self._save_state(state)
            if node and not os.environ.get("MBOT_TFTP_NODE"):
                os.environ["MBOT_TFTP_NODE"] = node
                self._own_node_ip = node
            return
        source = state.get("allowed_source")
        try:
            ensure_boot_files(self.data_dir, download=True)
        except Exception:
            state["node_verified"] = False
            _own, self._own_node_ip = self._own_node_ip, None
            if _own and os.environ.get("MBOT_TFTP_NODE") == _own:
                os.environ.pop("MBOT_TFTP_NODE", None)
            self._save_state(state)
            return
        if self._is_expired(state):
            return
        try:
            server = TFTPServer(
                self.files_dir,
                allowlist=[source] if source else [], port=self.port)
            server.start()
        except OSError:
            state["node_verified"] = False
            _own, self._own_node_ip = self._own_node_ip, None
            if _own and os.environ.get("MBOT_TFTP_NODE") == _own:
                os.environ.pop("MBOT_TFTP_NODE", None)
            self._save_state(state)
            return
        self._server = server
        state["node_verified"] = True
        try:
            self._save_state(state)
        except Exception:
            self._stop_own_server_locked()
            raise
        if node and not os.environ.get("MBOT_TFTP_NODE"):
            os.environ["MBOT_TFTP_NODE"] = node
            self._own_node_ip = node

    def _load_state_checked(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return None

    def tick(self):
        """一次自动关检查（守护线程每 check_interval 秒调一次；
        测试直接调它）：到期或关联轮次结束就自动停。

        状态 disabled 时停掉本进程自己的服务（P1 跨进程假关闭）：
        节点可能是在本进程开的、被别的进程（bot/web）关的，
        状态文件已关但本进程 UDP 69 还在供文件，必须收掉；只停
        自己的服务，不重复删防火墙、不回写状态。
        """
        import contextlib
        stack = contextlib.ExitStack()
        with self._lock:
            try:
                acquired = stack.enter_context(
                    self._cross_process_lock(blocking=False))
            except OSError:
                try:
                    st = self._load_state_checked()
                    if st is not None and (
                            not st.get("enabled")
                            or self._is_expired(st)):
                        self._stop_own_server_locked()
                except Exception:
                    pass
                return
            with stack:
                if not acquired:
                    # 锁被占也不能超期供文件：本进程服务到期先停监听
                    try:
                        st = self.load_state()
                        if not st.get("enabled") or self._is_expired(st):
                            self._stop_own_server_locked()
                    except Exception:
                        pass
                    return
                state = self._load_state_checked()
                if state is None:
                    return
                if not state.get("enabled"):
                    self._stop_own_server_locked()
                    self._retry_pending_firewall_locked(state)
                    return
                if self._is_expired(state):
                    self._do_stop_locked(state, operator="auto",
                                         reason="到期自动关", auto=True)
                    return
                if self._server is not None and self._server.running \
                        and state.get("session_id") and \
                        self._own_session_id != state.get("session_id"):
                    self._stop_own_server_locked()
                run_id = state.get("stop_after_run_id")
                if run_id and self._run_finished(run_id):
                    self._do_stop_locked(
                        state, operator="auto", auto=True,
                        reason=f"关联救砖轮次 {run_id} 已结束，自动关")
                    return
                if not (self._server is not None
                        and self._server.running):
                    if self._server is not None:
                        self._stop_own_server_locked()
                    self._retry_unverified_locked(state)
                run_id = state.get("stop_after_run_id")
                if run_id and self._run_finished(run_id):
                    self._do_stop_locked(
                        state, operator="auto", auto=True,
                        reason=f"关联救砖轮次 {run_id} 已结束，自动关")

    def _watchdog_loop(self):
        """守护线程：每 check_interval 秒检查一次到期/关联轮次。"""
        while not self._watchdog_stop.wait(timeout=self.check_interval):
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - 守护线程不炸
                logger.warning("TFTP 自动关检查异常：%s", exc)

    def _ensure_watchdog_locked(self):
        """起守护线程（只起一次；调用方须已持锁）。"""
        if self._watchdog_thread is not None \
                and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop, daemon=True,
            name="tftp-watchdog")
        self._watchdog_thread.start()

    def ensure_watchdog(self):
        """对外：确保守护线程在跑（web 启动恢复时调）。"""
        with self._lock:
            self._ensure_watchdog_locked()

    # ================= 启动恢复 =================

    def restore_on_startup(self, cli=None):
        """web 重启时恢复：读状态文件，未到期则恢复服务与 env，
        已到期则保持关闭（状态文件改成关闭并记历史）。

        防火墙规则本身在 OCI 侧是持久的，不用重加；只在规则丢了
        且能拿到 cli 时补加。返回 status_dict()。
        """
        with self._lock, self._cross_process_lock():
            state = self.load_state()
            if not state.get("enabled"):
                # 关着也起守护线程：之后别的进程开节点、本进程
                # tick 能在到期时收尾，跨进程关时也能停自己的
                # 残留服务（P1）。
                self._stop_own_server_locked()
                self._ensure_watchdog_locked()
                return self._status_locked(state)
            if self._server is not None and self._server.running:
                self._ensure_watchdog_locked()
                return self._status_locked(state)
            panel_cli = cli
            saved_fw = state.get("firewall") or {}
            if panel_cli is None and self.cli_factory is not None:
                try:
                    panel_cli = self._cli_for_target(
                        saved_fw.get("target_id"),
                        saved_fw.get("profile"))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("TFTP 启动恢复取 OCI 客户端失败"
                                   "（防火墙不复核，服务仍恢复）：%s", exc)
                    panel_cli = None
            if self._is_expired(state):
                state = self._do_stop_locked(
                    state, operator="auto",
                    reason="web 重启时发现已到期，保持关闭",
                    cli=panel_cli)
                return self._status_locked(state)
            source = state.get("allowed_source")
            node = state.get("node_ip")
            try:
                ensure_boot_files(self.data_dir, download=True)
            except ValueError as exc:
                logger.warning("TFTP 启动恢复失败（启动文件不就绪，"
                               "保持关闭）：%s", exc)
                state = self._do_stop_locked(
                    state, operator="auto",
                    reason=f"web 重启时启动文件不就绪，保持关闭：{exc}",
                    cli=panel_cli)
                return self._status_locked(state)
            firewall_record = state.get("firewall") or {}
            if panel_cli is not None and source:
                try:
                    rule = self._tftp_rule(source)
                    saved_target = firewall_record.get("target_id") \
                        or panel_security_list_id()
                    if not self._rule_exists(
                            panel_cli, saved_target, rule):
                        record = self._open_firewall(
                            panel_cli, source, target_id=saved_target)
                        firewall_record = dict(
                            record,
                            ufw_applied=firewall_record.get("ufw_applied"),
                            ufw_note=firewall_record.get("ufw_note"))
                        state["firewall"] = firewall_record
                        try:
                            self._save_state(state)
                        except Exception:
                            self._close_firewall(panel_cli,
                                                 firewall_record)
                            logger.warning(
                                "TFTP 恢复归属保存失败，已回滚新规则"
                                "并停止恢复，请人工检查")
                            raise
                except Exception as exc:  # noqa: BLE001 - 补加失败只记日志
                    logger.warning("TFTP 启动恢复补加防火墙规则失败：%s",
                                   exc)
            if self._is_expired(state):
                state = self._do_stop_locked(
                    state, operator="auto",
                    reason="web 重启时发现已到期，保持关闭",
                    cli=panel_cli)
                return self._status_locked(state)
            try:
                server = TFTPServer(self.files_dir,
                                    allowlist=[source] if source else [],
                                    port=self.port)
                server.start()
                self._server = server
            except OSError as exc:
                if exc.errno == errno.EADDRINUSE:
                    # 端口已被占：大概率是另一个进程（bot）正跑着
                    # 这个节点。绝不能因此把状态改关、删防火墙
                    # （那是把别人开着的节点假关闭，P1）；保持
                    # enabled，起守护线程盯到期/跨进程关闭。
                    verified = self._probe_own_tftp()
                    if self._is_expired(state):
                        state = self._do_stop_locked(
                            state, operator="auto",
                            reason="web 重启时发现已到期，保持关闭",
                            cli=panel_cli)
                        return self._status_locked(state)
                    logger.warning(
                        "TFTP 启动恢复绑定 UDP %d 失败（端口已被占，"
                        "占用者核实%s，保持开启状态）：%s",
                        self.port,
                        "为本节点服务" if verified else "未通过",
                        exc)
                    state["node_verified"] = verified
                    self._panel_cli = panel_cli
                    # 补加后的防火墙归属必须落盘（审查修复）：不存
                    # 的话 stop/tick 读到旧 already_existed=True 会
                    # 跳过删规则，补加的规则永久遗留。
                    self._save_state(state)
                    if node and verified:
                        os.environ["MBOT_TFTP_NODE"] = node
                        self._own_node_ip = node
                    self._ensure_watchdog_locked()
                    return self._status_locked(state)
                logger.warning("TFTP 启动恢复绑定 UDP %d 失败（保持关闭，"
                               "防火墙规则可能仍在）：%s", self.port, exc)
                state = self._do_stop_locked(
                    state, operator="auto",
                    reason=f"web 重启时绑定 UDP {self.port} 失败：{exc}",
                    cli=panel_cli)
                return self._status_locked(state)
            state["node_verified"] = True
            self._own_session_id = state.get("session_id")
            if node:
                os.environ["MBOT_TFTP_NODE"] = node
                self._own_node_ip = node
            self._panel_cli = panel_cli
            self._record(state, "restore", "system",
                         f"web 重启恢复服务：节点 {node}，来源 {source}，"
                         f"到期 {state.get('expires_at')}")
            try:
                self._save_state(state)
            except Exception:
                self._stop_own_server_locked()
                raise
            self._ensure_watchdog_locked()
            return self._status_locked(state)


_MANAGERS = {}
_MANAGERS_LOCK = threading.Lock()


def get_manager(data_dir=None, cli_factory=None):
    """取 TFTPManager 单例（按 data_dir 区分；测试用新 TFTPManager）。"""
    key = data_dir or data_dir_default()
    with _MANAGERS_LOCK:
        manager = _MANAGERS.get(key)
        if manager is None:
            manager = TFTPManager(data_dir=key,
                                  cli_factory=cli_factory)
            _MANAGERS[key] = manager
        elif cli_factory is not None:
            manager.cli_factory = cli_factory
        return manager


def get_local_tftp_node(data_dir=None):
    """本地 TFTP 节点 IP（开着且未到期时返回节点 IP，否则 None）。

    供 oci/console_rescue.py 的前置检查与 oci/rescue.py 的向导用：
    显式传入 > env MBOT_TFTP_NODE > 本地 TFTP 状态 > 默认节点列表。
    只读状态文件，不起服务、不改任何东西。
    """
    manager = get_manager(data_dir=data_dir)
    if getattr(manager, "_restore_pending", False):
        return None
    state = manager.load_state()
    if not state.get("enabled"):
        return None
    if manager._is_expired(state):
        return None
    if state.get("node_verified") is False:
        return None  # 占用者未核实为本节点，不发布给救砖流程
    node = state.get("node_ip")
    if not node:
        return None
    try:
        ipaddress.ip_address(node)
    except ValueError:
        return None
    return node
