#!/usr/bin/env python3
"""SSH/救砖模块 P1 审计项回归测试。

覆盖：
  1. web workers 固定 1（scripts/mbot-web-start.sh）；
  2. TFTP 跨进程假关闭：状态 disabled 时 tick 停本进程 server、
     already_existed 不删原规则、无 expires_at 视为到期；
  3. 主机密钥不一致记 pending、confirm 透传写盘结果；
  4. 端口试探顺序统一 记录 → DD_SSH_PORT → 22；
  5. SFTP 救砖仅 TCP 层失败换端口。

全部 mock / 临时目录，占位符只用 203.0.113.x 文档段。
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_HOST = "203.0.113.10"
FAKE_NODE = "203.0.113.53"


class WorkersFixedTest(unittest.TestCase):
    def test_web_workers_fixed_one(self):
        with open(os.path.join(ROOT, "scripts", "mbot-web-start.sh"),
                  encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("WORKERS=1", text)
        self.assertIn('--workers "$WORKERS"', text)
        self.assertNotIn("WORKERS=2", text)
        self.assertNotIn("WORKERS=4", text)


class TftpCrossProcessTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from oci.tftp_server import TFTPManager
        self.manager = TFTPManager(data_dir=self._tmp.name, port=10669)
        self._env_patch = patch.dict(os.environ, {}, clear=False)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        os.environ.pop("MBOT_TFTP_NODE", None)

    def _write_state(self, state):
        with open(os.path.join(self._tmp.name, "tftp_state.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(state, handle)

    def test_tick_disabled_stops_own_server(self):
        """别的进程关了节点（状态 disabled）：tick 停本进程 server
        并清 env，不回写状态、不删防火墙。"""
        fake_server = MagicMock()
        fake_server.running = True
        self.manager._server = fake_server
        self.manager._own_node_ip = FAKE_NODE
        os.environ["MBOT_TFTP_NODE"] = FAKE_NODE
        self._write_state({"enabled": False})
        with patch("oci.tftp_server.delete_rule") as delete_mock:
            self.manager.tick()
        fake_server.stop.assert_called_once()
        self.assertIsNone(self.manager._server)
        self.assertNotIn("MBOT_TFTP_NODE", os.environ)
        delete_mock.assert_not_called()
        with open(os.path.join(self._tmp.name, "tftp_state.json"),
                  encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"enabled": False})

    def test_already_existed_rule_not_deleted(self):
        record = {"target_type": "security-list",
                  "target_id": "ocid1.securitylist.oc1..xxxxxxxx",
                  "rule": {"protocol": "17"},
                  "already_existed": True}
        with patch("oci.tftp_server.delete_rule") as delete_mock:
            self.manager._close_firewall(MagicMock(), record)
        delete_mock.assert_not_called()
        # 自己加的规则（already_existed=False）照常收回。
        record["already_existed"] = False
        with patch("oci.tftp_server.delete_rule") as delete_mock:
            self.manager._close_firewall(MagicMock(), record)
        delete_mock.assert_called_once()

    def test_enabled_without_expires_is_expired(self):
        self.assertTrue(self.manager._is_expired({"enabled": True}))
        self.assertTrue(self.manager._is_expired(
            {"enabled": True, "expires_at": None}))
        self.assertTrue(self.manager._is_expired(
            {"enabled": True, "expires_at": "not-a-date"}))
        self.assertFalse(self.manager._is_expired({"enabled": False}))
        self.assertFalse(self.manager._is_expired(
            {"enabled": True,
             "expires_at": "2999-01-01T00:00:00+00:00"}))

    def test_tick_no_expires_auto_off(self):
        """enabled 但无 expires_at：tick 按到期关掉，不无限期暴露。"""
        fake_server = MagicMock()
        fake_server.running = True
        self.manager._server = fake_server
        self._write_state({
            "enabled": True, "node_ip": FAKE_NODE, "expires_at": None,
            "firewall": None, "history": []})
        with patch.object(self.manager, "_ufw_delete",
                          return_value=True), \
             patch.object(self.manager, "_ufw_apply",
                          return_value=(False, "")):
            self.manager.tick()
        fake_server.stop.assert_called_once()
        self.assertFalse(self.manager.load_state()["enabled"])


class _FakeKey:
    def __init__(self, blob=b"fake-host-key-bytes", name="ssh-ed25519"):
        self._blob = blob
        self._name = name

    def asbytes(self):
        return self._blob

    def get_fingerprint(self):
        return hashlib.md5(self._blob).digest()

    def get_name(self):
        return self._name


class HostKeyPendingConfirmTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._data_patch = patch("web.ssh.DATA_DIR",
                                 Path(self._tmp.name))
        self._kh_patch = patch(
            "web.ssh.KNOWN_HOSTS_PATH",
            Path(self._tmp.name) / "known_hosts")
        self._data_patch.start()
        self._kh_patch.start()
        self.addCleanup(self._data_patch.stop)
        self.addCleanup(self._kh_patch.stop)

    def test_expected_mismatch_records_pending(self):
        from web.ssh import (ConfirmingHostKeyPolicy,
                             HostKeyChangedError, list_pending_host_keys,
                             record_expected_host_key)
        record_expected_host_key(FAKE_HOST, 2222, "SHA256:expected-old",
                                 source="oci-create")
        policy = ConfirmingHostKeyPolicy(FAKE_HOST, 2222)
        with self.assertRaises(HostKeyChangedError) as ctx:
            policy.missing_host_key(None, f"{FAKE_HOST}:2222", _FakeKey())
        pending = list_pending_host_keys()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["host"], FAKE_HOST)
        self.assertEqual(pending[0]["port"], 2222)
        self.assertEqual(pending[0]["fingerprint"],
                         ctx.exception.fingerprint)

    def test_confirm_passes_through_write_result(self):
        import paramiko

        from web.ssh import (_record_pending_host_key, _write_known_host,
                             confirm_host_key, host_key_fingerprint)
        old_key = paramiko.ECDSAKey.generate()
        new_key = paramiko.ECDSAKey.generate()
        self.assertTrue(_write_known_host(FAKE_HOST, 2222, old_key))
        fp, _md5 = host_key_fingerprint(new_key)
        _record_pending_host_key(FAKE_HOST, 2222, new_key)
        # 已有条目且未 force：写盘返回 False，confirm 不得报成功。
        self.assertFalse(confirm_host_key(FAKE_HOST, 2222, fp))
        # pending 已被取走，重新记一条后 force 确认成功并替换。
        _record_pending_host_key(FAKE_HOST, 2222, new_key)
        self.assertTrue(confirm_host_key(FAKE_HOST, 2222, fp,
                                         force=True))
        known = (Path(self._tmp.name) / "known_hosts").read_text(
            encoding="utf-8")
        import base64
        self.assertIn(
            base64.b64encode(new_key.asbytes()).decode("ascii"), known)
        self.assertNotIn(
            base64.b64encode(old_key.asbytes()).decode("ascii"), known)


class SshPortsToTryTest(unittest.TestCase):
    def test_order_recorded_default_22(self):
        from oci.dd_init import DD_SSH_PORT, ssh_ports_to_try
        self.assertEqual(ssh_ports_to_try(2222),
                         (2222, DD_SSH_PORT, 22))
        self.assertEqual(ssh_ports_to_try(None), (DD_SSH_PORT, 22))
        self.assertEqual(ssh_ports_to_try(""), (DD_SSH_PORT, 22))
        # 记录端口就是 22 / 默认端口时去重且记录排第一。
        self.assertEqual(ssh_ports_to_try(22), (22, DD_SSH_PORT))
        self.assertEqual(ssh_ports_to_try(DD_SSH_PORT),
                         (DD_SSH_PORT, 22))
        # 记录损坏不阻断，走默认顺序。
        self.assertEqual(ssh_ports_to_try("bogus"), (DD_SSH_PORT, 22))
        self.assertEqual(ssh_ports_to_try(70000), (DD_SSH_PORT, 22))

    def test_sftp_rescue_recorded_22_first(self):
        from oci.dd_init import DD_SSH_PORT
        from oci.sftp_rescue import resolve_target_ports
        with patch("tgbot.instance_credentials.get_ssh_port",
                   return_value=22):
            self.assertEqual(resolve_target_ports("ocid1.instance.x"),
                             [22, DD_SSH_PORT])


class SftpRescueTcpOnlyTest(unittest.TestCase):
    def test_auth_failure_does_not_switch_port(self):
        import paramiko

        from oci.dd_init import DD_SSH_PORT

        from oci.sftp_rescue import _connect_target
        calls = []

        def factory(host, port, user, key_file):
            calls.append(port)
            raise ValueError("SSH 连接失败：认证失败") from \
                paramiko.AuthenticationException("auth failed")

        with self.assertRaises(ValueError) as ctx:
            _connect_target(factory, FAKE_HOST, [2222, DD_SSH_PORT, 22],
                            "root", None)
        self.assertEqual(calls, [2222])
        self.assertIn("不换端口", str(ctx.exception))

    def test_tcp_failure_switches_port(self):
        from oci.dd_init import DD_SSH_PORT
        from oci.sftp_rescue import _connect_target
        calls = []
        sentinel = object()

        def factory(host, port, user, key_file):
            calls.append(port)
            if port != 22:
                raise ValueError("SSH 连接失败") from \
                    ConnectionRefusedError(111, "Connection refused")
            return sentinel

        conn, port = _connect_target(factory, FAKE_HOST,
                                     [2222, DD_SSH_PORT, 22], "root", None)
        self.assertIs(conn, sentinel)
        self.assertEqual(port, 22)
        self.assertEqual(calls, [2222, DD_SSH_PORT, 22])

    def test_all_tcp_failures_report_ports(self):
        from oci.sftp_rescue import _connect_target

        def factory(host, port, user, key_file):
            raise TimeoutError("timed out")

        with self.assertRaises(ValueError) as ctx:
            _connect_target(factory, FAKE_HOST, [2222, 22],
                            "root", None)
        self.assertIn("2222", str(ctx.exception))


class ReviewFixTest(unittest.TestCase):
    """CodeRabbit 首轮审查修复回归。"""

    def test_non_ssh_banner_not_success(self):
        from oci.boot_shrink import BootShrinkError, wait_for_ssh_port
        calls = []

        def fake(address, timeout=None):
            calls.append(address)
            sock = MagicMock()
            sock.recv.return_value = b"HTTP/1.1 200 OK\r\n"
            return sock

        with patch("oci.boot_shrink.socket.create_connection", fake):
            with self.assertRaises(BootShrinkError):
                wait_for_ssh_port(FAKE_HOST, port=2222,
                                  timeout_seconds=1,
                                  interval_seconds=0.1)
        self.assertIn((FAKE_HOST, 22), calls)

    def test_banner_timeout_does_not_switch_port(self):
        import paramiko

        from oci.sftp_rescue import _connect_target, \
            _is_tcp_connect_failure
        # SSHException 链上挂 TimeoutError 也不算 TCP 建连失败。
        inner = paramiko.SSHException("banner timeout")
        inner.__cause__ = TimeoutError("timed out")
        self.assertFalse(_is_tcp_connect_failure(_wrap(inner)))
        calls = []

        def factory(host, port, user, key_file):
            calls.append(port)
            raise _wrap(inner)

        with self.assertRaises(ValueError):
            _connect_target(factory, FAKE_HOST, [2222, 22],
                            "root", None)
        self.assertEqual(calls, [2222])

    def test_ufw_precise_match(self):
        from oci.tftp_server import TFTPManager
        with tempfile.TemporaryDirectory() as tmp:
            manager = TFTPManager(data_dir=tmp, port=10669)
            cases = [
                ("169/udp ALLOW IN Anywhere\n", False),
                ("69/udp (v6) ALLOW IN Anywhere (v6)\n", False),
                ("69/udp ALLOW IN 203.0.113.9\n", False),
                ("69/udp ALLOW IN Anywhere\n", True),
                ("69/udp ALLOW Anywhere\n", True),
                ("169/udp ALLOW Anywhere\n", False),
                ("69/udp ALLOW 203.0.113.9\n", False),
            ]
            for text, covers in cases:
                with patch.object(manager, "_ufw_status_active",
                                  return_value=True), \
                        patch.object(manager, "_ufw_status_text",
                                     return_value=text), \
                        patch("oci.tftp_server.subprocess.run") as run:
                    run.return_value = MagicMock(
                        returncode=0, stdout="", stderr="")
                    applied, _note = manager._ufw_apply(allow=True)
                if covers:
                    self.assertFalse(applied, text)
                    run.assert_not_called()
                else:
                    self.assertTrue(applied, text)
                    run.assert_called_once()
                    if "(v6)" in text:
                        cmd = run.call_args[0][0]
                        self.assertIn("0.0.0.0/0", cmd)
                        self.assertNotIn("69/udp", cmd)

    def test_ssh_banner_with_preline_and_fragments(self):
        from oci.boot_shrink import wait_for_ssh_port
        chunks = [b"notice\r\nSS", b"H-2.0-test\r\n"]

        def fake(address, timeout=None):
            sock = MagicMock()
            sock.recv.side_effect = lambda n: chunks.pop(0) if chunks else b""
            return sock

        with patch("oci.boot_shrink.socket.create_connection", fake):
            self.assertTrue(wait_for_ssh_port(
                FAKE_HOST, port=2222, timeout_seconds=5,
                interval_seconds=0.1))

    def test_close_firewall_failure_keeps_pending(self):
        from oci.tftp_server import TFTPManager
        with tempfile.TemporaryDirectory() as tmp:
            manager = TFTPManager(data_dir=tmp, port=10669)
            record = {"target_type": "security-list",
                      "target_id": "ocid1.securitylist.oc1..xxxxxxxx",
                      "rule": {"protocol": "17"},
                      "already_existed": False}
            with patch("oci.tftp_server.delete_rule",
                       side_effect=RuntimeError("oci down")):
                self.assertFalse(
                    manager._close_firewall(MagicMock(), record))
            with patch("oci.tftp_server.delete_rule",
                       side_effect=ValueError("not found")):
                self.assertTrue(
                    manager._close_firewall(MagicMock(), record))

    def test_truncated_ssh_banner_not_success(self):
        from oci.boot_shrink import BootShrinkError, wait_for_ssh_port

        def fake(address, timeout=None):
            sock = MagicMock()
            sock.recv.side_effect = [b"SSH-", b""]
            return sock

        with patch("oci.boot_shrink.socket.create_connection", fake):
            with self.assertRaises(BootShrinkError):
                wait_for_ssh_port(FAKE_HOST, port=2222,
                                  timeout_seconds=1,
                                  interval_seconds=0.1)


def _wrap(inner):
    try:
        raise ValueError("SSH 连接失败") from inner
    except ValueError as exc:
        return exc


if __name__ == "__main__":
    unittest.main()
