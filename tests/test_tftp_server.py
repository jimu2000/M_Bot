#!/usr/bin/env python3
"""TFTP 救砖节点开关测试（本地 TFTP 服务，可开可关，不常驻暴露）。

运行：python3 -m unittest tests.test_tftp_server -v

覆盖：
  - TFTP 协议（测试端口，不绑 69）：RRQ octet 能拉到文件且字节一致、
    未知文件回 ERROR 1、WRQ 拒绝（ERROR 4）、非 octet 模式拒绝、
    不在 allowlist 的 IP 回 ERROR 2。
  - 启动文件：缺失时从官方地址下载并缓存（urlopen mock，不碰真网），
    已有文件不再下载。
  - 开关状态机：开→状态 on、前置检查通过（_resolve_tftp_server 经
    本地状态返回节点）；关→状态 off、前置检查恢复原报错；env
    MBOT_TFTP_NODE 开设关清。
  - 防火墙规则：开加（UDP 69，单来源）、关删（mock OCI，规则确实
    消失）；未配面板安全组时开直接报错。
  - API：confirm 缺失报 400；preview 只返回预览、不做任何改动；
    confirm=true 才执行；stop 同款。
  - 自动关：到期 tick 停掉；关联救砖轮次结束 tick 停掉，未结束不停。
  - 来源解析四种齐全：browser / all / server / custom + 实例子网。
  - 本机实测：起服务（测试端口）+ 测试内自带的最小 TFTP 客户端拉文件。

全部 mock，不碰真实 OCI / 网络；占位符只用 203.0.113.x 与
ocid1.*.oc1..xxxxxxxx，不出现真实 OCID / IP。
"""

import io
import json
import os
import socket
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.console_rescue import ConsoleRescueRun
from oci.tftp_server import (
    NETBOOT_DOWNLOAD_URLS,
    TFTPManager,
    TFTPServer,
    ensure_boot_files,
    get_local_tftp_node,
)
from tests.test_web_dns import TEST_PASSWORD
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import tftp as tftp_routes

FAKE_NODE = "203.0.113.53"
FAKE_SOURCE = "203.0.113.0/24"
FAKE_SL = "ocid1.securitylist.oc1.us-sanjose-1.testxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..xxxxxxxx"
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
TEST_PORT = 10669

FAKE_EFI = b"MZ" + b"x" * 5000


def _rrq_packet(filename, mode="octet"):
    return (b"\x00\x01" + filename.encode() + b"\x00"
            + mode.encode() + b"\x00")


def _tftp_request(port, packet, source="127.0.0.1", timeout=5):
    """最小 TFTP 客户端：发一个包，按 DATA/ACK 走完一次传输。

    返回 (data_bytes, error_code)：正常取到文件时 error_code 为 None；
    服务端回 ERROR 时 data_bytes 为 b""、error_code 为错误码。
    注意：本机沙箱禁 UDP sendto（EPERM），实网拉文件测试在该环境下
    会跳过；协议逻辑另由 _drive_rrq（FakeSock 直驱服务端）全覆盖。
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((source, 0))
    sock.settimeout(timeout)
    data = b""
    error = None
    try:
        sock.sendto(packet, ("127.0.0.1", port))
        expected_block = 1
        while True:
            resp, _peer = sock.recvfrom(2048)
            opcode = int.from_bytes(resp[:2], "big")
            if opcode == 5:  # ERROR
                error = int.from_bytes(resp[2:4], "big")
                break
            if opcode != 3:  # DATA
                break
            block = int.from_bytes(resp[2:4], "big")
            if block != expected_block:
                break
            chunk = resp[4:]
            data += chunk
            sock.sendto(b"\x00\x04" + block.to_bytes(2, "big"),
                        ("127.0.0.1", port))
            expected_block = (expected_block + 1) % 65536
            if len(chunk) < 512:
                break
    except socket.timeout:
        pass
    finally:
        sock.close()
    return data, error


class _FakeSock:
    """假 UDP socket：直驱服务端 _handle_rrq 用。

    sendto 记下所有发出的包；收到 DATA 包时自动把对应的 ACK 排进
    recvfrom 队列（模拟一个正常客户端），让服务端的分块/等 ACK/
    重传逻辑完整跑起来，不依赖真实 UDP（本机沙箱禁 UDP 发包）。
    """

    def __init__(self):
        self.sent = []  # [(packet, addr)]
        self._recv_queue = []
        self.timeout = None

    def sendto(self, packet, addr):
        self.sent.append((packet, addr))
        if len(packet) >= 4 and int.from_bytes(packet[:2], "big") == 3:
            block = int.from_bytes(packet[2:4], "big")
            self._recv_queue.append(
                (b"\x00\x04" + block.to_bytes(2, "big"), addr))

    def recvfrom(self, _n):
        if self._recv_queue:
            return self._recv_queue.pop(0)
        raise socket.timeout()

    def settimeout(self, value):
        self.timeout = value


def _drive_rrq(server, packet, client_ip="127.0.0.1"):
    """用 FakeSock 直驱一次 RRQ/WRQ（走服务端的真实分发），
    返回 (data_bytes, error_code)。"""
    sock = _FakeSock()
    server._dispatch(sock, (client_ip, 40000), packet)
    data = b""
    error = None
    for sent_packet, _addr in sock.sent:
        opcode = int.from_bytes(sent_packet[:2], "big")
        if opcode == 5:
            error = int.from_bytes(sent_packet[2:4], "big")
            break
        if opcode == 3:
            data += sent_packet[4:]
    return data, error


class _FakeCli:
    """假 OCI CLI：只够安全列表 get/update + 子网/VNIC 读数用。"""

    def __init__(self, sl_rules=None, subnet_cidr="203.0.113.0/24"):
        self.sl = {FAKE_SL: [dict(r) for r in (sl_rules or [])]}
        self.subnet_cidr = subnet_cidr
        self.calls = []
        self.region = "us-sanjose-1"

    def sdk_list_vnics(self, instance_id, compartment_id=None,
                       region=None):
        return [{"id": "ocid1.vnic.oc1..xxxxxxxx",
                 "subnet-id": FAKE_SUBNET, "nsg-ids": [],
                 "is-primary": True}]

    def sdk_get_subnet(self, subnet_id, region=None):
        return {"id": FAKE_SUBNET, "vcn-id": "ocid1.vcn.oc1..xxxxxxxx",
                "cidr-block": self.subnet_cidr,
                "security-list-ids": [FAKE_SL], "nsg-ids": []}

    def run(self, args):
        self.calls.append(list(args))
        if args[:3] == ["network", "security-list", "get"]:
            sl_id = args[args.index("--security-list-id") + 1]
            return {"data": {"id": sl_id, "display-name": sl_id,
                             "ingress-security-rules":
                                 [dict(r) for r in
                                  self.sl.get(sl_id, [])],
                             "egress-security-rules": []}}
        if args[:3] == ["network", "security-list", "update"]:
            sl_id = args[args.index("--security-list-id") + 1]
            rules = json.loads(
                args[args.index("--ingress-security-rules") + 1])
            self.sl[sl_id] = rules
            return {"data": {"id": sl_id}}
        raise AssertionError(f"unexpected cli.run: {args}")

    def sl_rules(self):
        return list(self.sl.get(FAKE_SL, []))


class TftpTestBase(unittest.TestCase):
    """基类：临时 DATA_DIR + 假启动文件 + 假面板安全组。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = self.tmp.name
        env = {
            "MBOT_WEB_DATA_DIR": self.data_dir,
            "MBOT_PANEL_SECURITY_LIST_ID": FAKE_SL,
        }
        self._env = patch.dict(os.environ, env, clear=False)
        self._env.start()
        self.addCleanup(self._env.stop)
        os.environ.pop("MBOT_TFTP_NODE", None)
        self.cli = _FakeCli()
        self.files_dir = os.path.join(self.data_dir, "tftp")
        os.makedirs(self.files_dir, exist_ok=True)
        for name in NETBOOT_DOWNLOAD_URLS:
            with open(os.path.join(self.files_dir, name), "wb") as handle:
                handle.write(FAKE_EFI)
        self.manager = TFTPManager(data_dir=self.data_dir,
                                   port=TEST_PORT)
        self.manager._node_ip_fn = lambda: FAKE_NODE
        self.addCleanup(self._stop_manager_server)

    def _stop_manager_server(self):
        """测试收尾：manager 的服务线程若还开着就停掉（免占测试端口）。"""
        server = getattr(self.manager, "_server", None)
        if server is not None:
            server.stop()

    def _start(self, **overrides):
        kwargs = {"operator": "test", "auto_off_minutes": 30,
                  "allowed_source": FAKE_SOURCE,
                  "allowed_source_kind": "custom",
                  "node_ip": FAKE_NODE, "cli": self.cli}
        kwargs.update(overrides)
        return self.manager.start(**kwargs)


class TestTftpProtocol(TftpTestBase):
    """TFTP 协议：RRQ / 未知文件 / WRQ / 非 octet / allowlist。

    用 FakeSock 直驱服务端 _handle_rrq（不依赖真实 UDP，本机沙箱禁
    UDP 发包）；另有 test_live_udp_download 做一次实网拉文件冒烟，
    环境不允许时跳过并明说。
    """

    def _server(self, allowlist=("127.0.0.0/8",)):
        return TFTPServer(self.files_dir, allowlist=list(allowlist),
                          port=TEST_PORT)

    def test_rrq_octet_returns_exact_bytes(self):
        """RRQ octet 能拉到文件且字节一致。"""
        server = self._server()
        data, error = _drive_rrq(server, _rrq_packet("netboot.xyz.efi"))
        self.assertIsNone(error)
        self.assertEqual(data, FAKE_EFI)

    def test_rrq_arm_file(self):
        """ARM 启动文件同样能拉到。"""
        server = self._server()
        data, error = _drive_rrq(
            server, _rrq_packet("netboot.xyz-arm64.efi"))
        self.assertIsNone(error)
        self.assertEqual(data, FAKE_EFI)

    def test_rrq_unknown_file_error_1(self):
        """未知文件回 ERROR 1（文件不存在）。"""
        server = self._server()
        data, error = _drive_rrq(server, _rrq_packet("evil.efi"))
        self.assertEqual(error, 1)
        self.assertEqual(data, b"")

    def test_rrq_path_traversal_rejected(self):
        """../ 跳目录不在白名单文件名里，回 ERROR 1。"""
        server = self._server()
        data, error = _drive_rrq(
            server, _rrq_packet("../tftp_state.json"))
        self.assertEqual(error, 1)

    def test_wrq_rejected_error_4(self):
        """WRQ 一律拒绝（ERROR 4，非法操作）。"""
        server = self._server()
        packet = b"\x00\x02evil.efi\x00octet\x00"
        data, error = _drive_rrq(server, packet)
        self.assertEqual(error, 4)

    def test_non_octet_mode_rejected(self):
        """非 octet 模式拒绝（ERROR 4）。"""
        server = self._server()
        data, error = _drive_rrq(
            server, _rrq_packet("netboot.xyz.efi", mode="netascii"))
        self.assertEqual(error, 4)

    def test_non_allowlist_ip_error_2(self):
        """不在 allowlist 的 IP 回 ERROR 2（拒绝访问）。"""
        server = self._server(allowlist=("127.0.0.1/32",))
        data, error = _drive_rrq(
            server, _rrq_packet("netboot.xyz.efi"), client_ip="127.0.0.2")
        self.assertEqual(error, 2)
        self.assertEqual(data, b"")

    def test_allowlist_ip_ok(self):
        """allowlist 里的 IP 能正常拉文件。"""
        server = self._server(allowlist=("127.0.0.1/32",))
        data, error = _drive_rrq(
            server, _rrq_packet("netboot.xyz.efi"), client_ip="127.0.0.1")
        self.assertIsNone(error)
        self.assertEqual(data, FAKE_EFI)

    def test_live_udp_download(self):
        """本机实测：起服务（测试端口）+ 最小 TFTP 客户端实网拉文件。

        本机沙箱禁 UDP sendto（PermissionError）时跳过——协议逻辑
        已由上面 FakeSock 直驱测试全覆盖，部署后在 .160 上再实测。
        """
        server = TFTPServer(self.files_dir,
                            allowlist=["127.0.0.0/8"], port=TEST_PORT)
        server.start()
        self.addCleanup(server.stop)
        try:
            data, error = _tftp_request(
                TEST_PORT, _rrq_packet("netboot.xyz.efi"))
        except PermissionError:
            self.skipTest("本机沙箱禁 UDP 发包，跳过实网拉文件冒烟")
        self.assertIsNone(error)
        self.assertEqual(data, FAKE_EFI)


class TestEnsureBootFiles(unittest.TestCase):
    """启动文件缺失时从官方地址下载并缓存。"""

    def test_download_missing_files(self):
        """缺文件时下载（urlopen mock），两文件都落盘且内容一致。"""
        with tempfile.TemporaryDirectory() as tmp:
            with patch("oci.tftp_server.urllib.request.urlopen") as mock_open:
                mock_open.return_value.__enter__.return_value.read \
                    .return_value = FAKE_EFI
                ready = ensure_boot_files(tmp, download=True)
            self.assertEqual(ready, {name: True for name in
                                     NETBOOT_DOWNLOAD_URLS})
            self.assertEqual(mock_open.call_count, 2)
            for name in NETBOOT_DOWNLOAD_URLS:
                path = os.path.join(tmp, "tftp", name)
                with open(path, "rb") as handle:
                    self.assertEqual(handle.read(), FAKE_EFI)

    def test_no_download_when_ready(self):
        """文件已就绪时不再下载。"""
        with tempfile.TemporaryDirectory() as tmp:
            files_dir = os.path.join(tmp, "tftp")
            os.makedirs(files_dir)
            for name in NETBOOT_DOWNLOAD_URLS:
                with open(os.path.join(files_dir, name), "wb") as handle:
                    handle.write(FAKE_EFI)
            with patch("oci.tftp_server.urllib.request.urlopen") as mock_open:
                ready = ensure_boot_files(tmp, download=True)
            self.assertEqual(ready, {name: True for name in
                                     NETBOOT_DOWNLOAD_URLS})
            mock_open.assert_not_called()

    def test_download_failure_is_explicit(self):
        """下载失败要明确报错（不是静默缺文件）。"""
        with tempfile.TemporaryDirectory() as tmp:
            with patch("oci.tftp_server.urllib.request.urlopen",
                       side_effect=OSError("boom")):
                with self.assertRaises(ValueError) as ctx:
                    ensure_boot_files(tmp, download=True)
            self.assertIn("下载失败", str(ctx.exception))


class TestTftpManager(TftpTestBase):
    """开关状态机：开/关、前置检查、防火墙、自动关。"""

    def test_start_sets_on_env_and_firewall(self):
        """开→状态 on、env 设好、防火墙多一条 UDP 69 规则。"""
        status = self._start()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["node_ip"], FAKE_NODE)
        self.assertEqual(status["allowed_source"], FAKE_SOURCE)
        self.assertEqual(os.environ.get("MBOT_TFTP_NODE"), FAKE_NODE)
        rules = self.cli.sl_rules()
        self.assertEqual(len(rules), 1)
        rule = rules[0]
        self.assertEqual(rule["protocol"], "17")
        self.assertEqual(rule["source"], FAKE_SOURCE)
        self.assertEqual(
            rule["udp-options"]["destination-port-range"],
            {"min": 69, "max": 69})

    def test_preflight_passes_when_on(self):
        """开着时前置检查通过（_resolve_tftp_server 经本地状态返回节点）。"""
        self._start()
        os.environ.pop("MBOT_TFTP_NODE", None)
        self.assertEqual(get_local_tftp_node(), FAKE_NODE)
        run = ConsoleRescueRun("run-1", FAKE_INSTANCE,
                               instance_ops=MagicMock(),
                               console_factory=MagicMock())
        self.assertEqual(run._resolve_tftp_server(), FAKE_NODE)

    def test_preflight_fails_when_off(self):
        """关着时前置检查恢复原样（无节点）。"""
        run = ConsoleRescueRun("run-1", FAKE_INSTANCE,
                               instance_ops=MagicMock(),
                               console_factory=MagicMock())
        self.assertIsNone(run._resolve_tftp_server())

    def test_stop_clears_env_and_firewall(self):
        """关→状态 off、env 清掉、防火墙规则收回。"""
        self._start()
        status = self.manager.stop(operator="test")
        self.assertFalse(status["enabled"])
        self.assertIsNone(status["node_ip"])
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)
        self.assertEqual(self.cli.sl_rules(), [])

    def test_stop_when_off_is_noop(self):
        """本来就关着时关一次不报错。"""
        status = self.manager.stop(operator="test")
        self.assertFalse(status["enabled"])

    def test_start_twice_rejected(self):
        """已开启时再开直接报错（不重复加防火墙规则）。"""
        self._start()
        with self.assertRaises(ValueError):
            self._start()
        self.assertEqual(len(self.cli.sl_rules()), 1)

    def test_start_without_panel_security_list(self):
        """未配面板安全组时开直接报错（不静默跳过），且不设 env。"""
        with patch.dict(os.environ,
                        {"MBOT_PANEL_SECURITY_LIST_ID": ""}):
            with self.assertRaises(ValueError) as ctx:
                self._start()
        self.assertIn("未配置面板安全组", str(ctx.exception))
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)
        self.assertEqual(self.cli.sl_rules(), [])

    def test_start_invalid_minutes(self):
        """自动关时长越界报错（4 与 481 都不行）。"""
        for bad in (4, 481, 0):
            with self.assertRaises(ValueError):
                self._start(auto_off_minutes=bad)

    def test_auto_off_on_expiry(self):
        """到期 tick 停掉：服务停、env 清、防火墙收回。"""
        self._start()
        state_path = os.path.join(self.data_dir, "tftp_state.json")
        with open(state_path, encoding="utf-8") as handle:
            state = json.load(handle)
        state["expires_at"] = "2000-01-01T00:00:00+00:00"
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        self.manager.tick()
        status = self.manager.status_dict()
        self.assertFalse(status["enabled"])
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)
        self.assertEqual(self.cli.sl_rules(), [])

    def test_auto_off_on_run_finished(self):
        """关联救砖轮次结束 tick 停掉；未结束时不停。"""
        self._start(stop_after_run_id="run-9")
        self.manager._run_status_fn = lambda run_id: "running"
        self.manager.tick()
        self.assertTrue(self.manager.status_dict()["enabled"])
        self.manager._run_status_fn = lambda run_id: "done"
        self.manager.tick()
        self.assertFalse(self.manager.status_dict()["enabled"])
        self.assertEqual(self.cli.sl_rules(), [])

    def test_run_missing_does_not_auto_off(self):
        """关联轮次查不到时不自动关（防轮次表还没入库就误关）。"""
        self._start(stop_after_run_id="run-missing")
        self.manager._run_status_fn = lambda run_id: None
        self.manager.tick()
        self.assertTrue(self.manager.status_dict()["enabled"])

    def test_state_persists_and_history(self):
        """状态落盘：开/关历史都记进 tftp_state.json。"""
        self._start()
        self.manager.stop(operator="test")
        with open(os.path.join(self.data_dir, "tftp_state.json"),
                  encoding="utf-8") as handle:
            state = json.load(handle)
        actions = [entry["action"] for entry in state["history"]]
        self.assertIn("start", actions)
        self.assertIn("stop", actions)
        self.assertFalse(state["enabled"])

    def test_restore_on_startup_expired_stays_off(self):
        """重启恢复：已到期保持关闭。"""
        self._start()
        state_path = os.path.join(self.data_dir, "tftp_state.json")
        with open(state_path, encoding="utf-8") as handle:
            state = json.load(handle)
        state["expires_at"] = "2000-01-01T00:00:00+00:00"
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        fresh = TFTPManager(data_dir=self.data_dir, port=TEST_PORT)
        status = fresh.restore_on_startup(cli=self.cli)
        self.assertFalse(status["enabled"])
        self.assertEqual(self.cli.sl_rules(), [])


class TestUfwBin(TftpTestBase):
    """UFW 可执行文件解析：面板 web 服务的 PATH 里没有 /usr/sbin，
    只靠 shutil.which("ufw") 会找不到已装的 ufw（.160 实测：UFW 明明
    active，节点照常开，但 69/udp 规则没加上、拉文件超时）。"""

    def test_finds_usr_sbin_when_not_on_path(self):
        """PATH 里没有 ufw 时回退到 /usr/sbin/ufw。"""
        with patch("oci.tftp_server.shutil.which", return_value=None), \
                patch("oci.tftp_server.os.path.isfile",
                      side_effect=lambda p: p == "/usr/sbin/ufw"), \
                patch("oci.tftp_server.os.access", return_value=True):
            from oci.tftp_server import _ufw_bin
            self.assertEqual(_ufw_bin(), "/usr/sbin/ufw")

    def test_returns_none_when_nowhere(self):
        """PATH 与 /usr/sbin、/sbin 里都没有 ufw 时返回 None。"""
        with patch("oci.tftp_server.shutil.which", return_value=None), \
                patch("oci.tftp_server.os.path.isfile", return_value=False):
            from oci.tftp_server import _ufw_bin
            self.assertIsNone(_ufw_bin())

    def test_status_uses_resolved_path(self):
        """_ufw_status_active 用解析到的路径调 ufw status。"""
        proc = SimpleNamespace(stdout="Status: active\n", stderr="",
                               returncode=0)
        with patch("oci.tftp_server._ufw_bin",
                   return_value="/usr/sbin/ufw"), \
                patch("oci.tftp_server.subprocess.run",
                      return_value=proc) as mock_run:
            self.assertIs(self.manager._ufw_status_active(), True)
            mock_run.assert_called_once()
            self.assertEqual(mock_run.call_args[0][0],
                             ["/usr/sbin/ufw", "status"])

    def test_status_unknown_when_no_ufw(self):
        """没有 ufw 时状态未知（不误判、也不崩）。"""
        with patch("oci.tftp_server._ufw_bin", return_value=None):
            self.assertIsNone(self.manager._ufw_status_active())

    def test_apply_uses_resolved_path(self):
        """_ufw_apply(True) 用解析到的路径放行 69/udp。"""
        status_proc = SimpleNamespace(stdout="Status: active\n", stderr="",
                                      returncode=0)
        allow_proc = SimpleNamespace(stdout="Rule added\n", stderr="",
                                     returncode=0)
        with patch("oci.tftp_server._ufw_bin",
                   return_value="/usr/sbin/ufw"), \
                patch("oci.tftp_server.subprocess.run",
                      side_effect=[status_proc, status_proc,
                                   allow_proc]) as mock_run:
            applied, note = self.manager._ufw_apply(allow=True)
            self.assertTrue(applied)
            self.assertIn("放行", note)
            self.assertEqual(mock_run.call_args[0][0],
                             ["/usr/sbin/ufw", "allow", "from", "0.0.0.0/0",
                              "to", "any", "port", "69",
                              "proto", "udp"])


class TestResolveSource(unittest.TestCase):
    """来源解析四种齐全（路由层 _resolve_source）。"""

    def _body(self, **overrides):
        body = SimpleNamespace(
            instance_id="", allowed_source_kind="",
            allowed_source="", profile="", region=None)
        for key, value in overrides.items():
            setattr(body, key, value)
        return body

    def _request(self, client_ip):
        return SimpleNamespace(
            client=SimpleNamespace(host=client_ip), headers={})

    def test_browser(self):
        """browser：取请求方 IP 补 /32。"""
        source, kind = tftp_routes._resolve_source(
            self._request("203.0.113.9"),
            self._body(allowed_source_kind="browser"))
        self.assertEqual(source, "203.0.113.9/32")
        self.assertEqual(kind, "browser")

    def test_all(self):
        """all：0.0.0.0/0。"""
        source, kind = tftp_routes._resolve_source(
            self._request("203.0.113.9"),
            self._body(allowed_source_kind="all"))
        self.assertEqual(source, "0.0.0.0/0")

    def test_server(self):
        """server：面板本机出口 IP（mock，不碰真网）。

        注意：resolve_allow_source 内部调的是 oci.firewall 模块里的
        get_server_egress_ip，须 patch 那一边。
        """
        with patch("oci.firewall.get_server_egress_ip",
                   return_value=FAKE_NODE):
            source, kind = tftp_routes._resolve_source(
                self._request("203.0.113.9"),
                self._body(allowed_source_kind="server"))
        self.assertEqual(source, FAKE_NODE + "/32")

    def test_custom(self):
        """custom：用户填的 CIDR 原样校验。"""
        source, kind = tftp_routes._resolve_source(
            self._request("203.0.113.9"),
            self._body(allowed_source_kind="custom",
                       allowed_source="203.0.113.0/24"))
        self.assertEqual(source, "203.0.113.0/24")

    def test_default_is_all(self):
        """都不给时默认 0.0.0.0/0。"""
        source, kind = tftp_routes._resolve_source(
            self._request("203.0.113.9"), self._body())
        self.assertEqual(source, "0.0.0.0/0")
        self.assertEqual(kind, "all")

    def test_instance_subnet(self):
        """instance_id：查该实例主 VNIC 所在子网 CIDR。"""
        cli = _FakeCli()
        source, kind = tftp_routes._resolve_source(
            self._request("203.0.113.9"),
            self._body(instance_id=FAKE_INSTANCE),
            cli=cli, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(source, "203.0.113.0/24")
        self.assertEqual(kind, "instance")

    def test_bad_kind(self):
        """非法种类报 ValueError。"""
        with self.assertRaises(ValueError):
            tftp_routes._resolve_source(
                self._request("203.0.113.9"),
                self._body(allowed_source_kind="nope"))


class WebTftpTestCase(unittest.TestCase):
    """Web API 测试基类：建 app、登录、mock 面板 CLI 与节点 IP。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = self.tmp.name
        self._env = patch.dict(os.environ, {
            "MBOT_WEB_DATA_DIR": self.data_dir,
            "MBOT_PANEL_SECURITY_LIST_ID": FAKE_SL}, clear=False)
        self._env.start()
        self.addCleanup(self._env.stop)
        os.environ.pop("MBOT_TFTP_NODE", None)
        self.cli = _FakeCli()
        files_dir = os.path.join(self.data_dir, "tftp")
        os.makedirs(files_dir, exist_ok=True)
        for name in NETBOOT_DOWNLOAD_URLS:
            with open(os.path.join(files_dir, name), "wb") as handle:
                handle.write(FAKE_EFI)
        self.manager = TFTPManager(data_dir=self.data_dir,
                                   port=TEST_PORT)
        self.manager._node_ip_fn = lambda: FAKE_NODE
        self.addCleanup(self._stop_manager_server)
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        self._mgr_patch = patch.object(
            tftp_routes, "get_manager", return_value=self.manager)
        self._mgr_patch.start()
        self.addCleanup(self._mgr_patch.stop)
        self._egress_patch = patch.object(
            tftp_routes, "get_server_egress_ip", return_value=FAKE_NODE)
        self._egress_patch.start()
        self.addCleanup(self._egress_patch.stop)
        # resolve_allow_source 内部调 oci.firewall 的 get_server_egress_ip，
        # server 来源预览也要 mock 掉，否则会走真网。
        self._egress_fw_patch = patch(
            "oci.firewall.get_server_egress_ip", return_value=FAKE_NODE)
        self._egress_fw_patch.start()
        self.addCleanup(self._egress_fw_patch.stop)
        self._panel_patch = patch.object(
            tftp_routes, "_panel_cli", return_value=self.cli)
        self._panel_patch.start()
        self.addCleanup(self._panel_patch.stop)
        self._profile_patch = patch.object(
            tftp_routes, "resolve_profile",
            return_value=(self.cli, FAKE_COMPARTMENT))
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)

    def _stop_manager_server(self):
        """测试收尾：manager 的服务线程若还开着就停掉（免占测试端口）。"""
        server = getattr(self.manager, "_server", None)
        if server is not None:
            server.stop()


class TestWebTftpStatus(WebTftpTestCase):
    """GET /api/rescue/tftp/status。"""

    def test_status_off_by_default(self):
        r = self.client.get("/api/rescue/tftp/status")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["enabled"])
        self.assertTrue(body["files_ready"]["netboot.xyz.efi"])
        self.assertTrue(body["panel_security_list_configured"])

    def test_status_requires_login(self):
        anon = TestClient(self.app)
        r = anon.get("/api/rescue/tftp/status")
        self.assertEqual(r.status_code, 401)


class TestWebTftpStart(WebTftpTestCase):
    """POST /api/rescue/tftp/start：两步确认。"""

    def test_confirm_missing_400(self):
        """confirm 缺失报 400（既不 preview 也不 confirm）。"""
        r = self.client.post("/api/rescue/tftp/start", json={})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])
        self.assertFalse(self.manager.status_dict()["enabled"])

    def test_preview_only_no_side_effect(self):
        """preview 只返回预览：不设 env、不加防火墙规则、不起服务。"""
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 30, "allowed_source_kind": "server",
            "preview": True})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        preview = body["preview"]
        self.assertEqual(preview["node_ip"], FAKE_NODE)
        self.assertEqual(preview["allowed_source"], FAKE_NODE + "/32")
        self.assertEqual(preview["auto_off_minutes"], 30)
        self.assertTrue(preview["firewall_actions"])
        self.assertFalse(self.manager.status_dict()["enabled"])
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)
        self.assertEqual(self.cli.sl_rules(), [])

    def test_preview_all_warns_wide_open(self):
        """默认（都不给）来源是 0.0.0.0/0，预览里醒目标注。"""
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 30, "preview": True})
        self.assertEqual(r.status_code, 200)
        preview = r.json()["preview"]
        self.assertEqual(preview["allowed_source"], "0.0.0.0/0")
        self.assertIn("0.0.0.0/0", preview["wide_open_warning"])

    def test_preview_instance_source(self):
        """instance_id 时预览来源是该实例子网 CIDR。"""
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 30, "instance_id": FAKE_INSTANCE,
            "preview": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["preview"]["allowed_source"],
                         "203.0.113.0/24")

    def test_confirm_executes(self):
        """confirm=true 才真正执行：状态 on、防火墙已加。"""
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 30, "allowed_source_kind": "custom",
            "allowed_source": FAKE_SOURCE, "confirm": True})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["enabled"])
        self.assertEqual(body["node_ip"], FAKE_NODE)
        self.assertEqual(len(self.cli.sl_rules()), 1)

    def test_bad_minutes_400(self):
        """自动关时长越界报 400。"""
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 999, "confirm": True})
        self.assertEqual(r.status_code, 400)


class TestWebTftpStop(WebTftpTestCase):
    """POST /api/rescue/tftp/stop：两步确认 + 收回。"""

    def _open(self):
        r = self.client.post("/api/rescue/tftp/start", json={
            "auto_off_minutes": 30, "allowed_source_kind": "custom",
            "allowed_source": FAKE_SOURCE, "confirm": True})
        self.assertEqual(r.status_code, 200)

    def test_confirm_missing_400(self):
        """confirm 缺失报 400。"""
        r = self.client.post("/api/rescue/tftp/stop", json={})
        self.assertEqual(r.status_code, 400)

    def test_stop_preview_then_confirm(self):
        """preview 不收回，confirm 才收回防火墙规则。"""
        self._open()
        self.assertEqual(len(self.cli.sl_rules()), 1)
        r = self.client.post("/api/rescue/tftp/stop",
                             json={"preview": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["needs_confirm"])
        self.assertEqual(len(self.cli.sl_rules()), 1)
        r = self.client.post("/api/rescue/tftp/stop",
                             json={"confirm": True})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["enabled"])
        self.assertEqual(self.cli.sl_rules(), [])
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)

    def test_stop_when_off_ok(self):
        """本来就关着时 confirm 关闭直接返回已关闭。"""
        r = self.client.post("/api/rescue/tftp/stop",
                             json={"confirm": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get("already_off"))


if __name__ == "__main__":
    unittest.main()
