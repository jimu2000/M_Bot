#!/usr/bin/env python3
"""web/ssh.py 的测试（mock + WebSocket + 真实回环 SSH 端到端）。

运行：python3 -m unittest discover -s tests -v
或：   python3 -m unittest tests.test_web_ssh -v

测试主机只用 203.0.113.x（TEST-NET-3 文档段）或 127.0.0.1 回环，
绝不出现真实 IP/密码。
"""

import base64
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paramiko
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from oci.dd_init import DD_SSH_PORT
import web.ssh as ssh_module
from web.ssh import (OUTPUT_BUFFER_LINES, SSHSession, SSHSessionManager,
                     WS_TICKET_PROTOCOL_PREFIX, HostKeyChangedError,
                     UnknownHostKeyError, _WS_TICKETS,
                     _FallbackSessionStore, _ws_auth, build_banner,
                     confirm_host_key, consume_ws_ticket, create_ws_ticket,
                     get_host, load_hosts, parse_console_connection_string,
                     router, _record_pending_host_key, _write_known_host)

# Test hosts (documentation range / loopback, not real IPs). 测试用主机（文档段 / 回环，不是真实 IP）。
TEST_HOST = "203.0.113.10"

app = FastAPI()
app.include_router(router)


class _StubSessionStore:
    """测试用认证存储：只有 token=good-token 能登录。"""

    def get(self, token):
        return {"username": "tester"} if token == "good-token" else None


def _make_mock_client(sysinfo=b"Linux testhost 6.1.0 x86_64\n"
                              b" 10:00:00 up 1 day, load average: 0.00\n"):
    """造一个 mock 的 paramiko.SSHClient（实例）与其 shell channel。"""
    client = MagicMock()
    mock_stdout = MagicMock()
    mock_stdout.read.return_value = sysinfo
    mock_stdout.channel.recv_exit_status.return_value = 0
    client.exec_command.return_value = (MagicMock(), mock_stdout, MagicMock())
    channel = MagicMock()
    channel.closed = False
    client.invoke_shell.return_value = channel
    transport = MagicMock()
    transport.is_active.return_value = True
    client.get_transport.return_value = transport
    return client, channel


class TestBuildBanner(unittest.TestCase):
    def test_banner_contains_art_and_sysinfo(self):
        banner = build_banner("Linux testhost 6.1.0\n 10:00 up 1 day\nFilesystem\nMem:")
        self.assertIn("M_Bot", banner)
        self.assertIn("Linux testhost", banner)
        self.assertIn("10:00 up 1 day", banner)

    def test_banner_empty_sysinfo(self):
        banner = build_banner("")
        self.assertIn("M_Bot", banner)
        self.assertIn("系统信息获取失败", banner)


class TestFallbackSessionStore(unittest.TestCase):
    def test_create_get_delete(self):
        store = _FallbackSessionStore()
        token = store.create("alice")
        self.assertEqual(store.get(token)["username"], "alice")
        self.assertIsNone(store.get("不存在的 token"))
        self.assertIsNone(store.get(None))
        store.delete(token)
        self.assertIsNone(store.get(token))


class TestSSHSession(unittest.TestCase):
    def setUp(self):
        # known_hosts goes into a temp directory so the repo is not polluted. known_hosts 写到临时目录，不污染仓库。
        self._tmp = tempfile.TemporaryDirectory()
        self._kh_patch = patch("web.ssh.KNOWN_HOSTS_PATH",
                               Path(self._tmp.name) / "known_hosts")
        self._kh_patch.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._kh_patch.stop)

    def test_connect_password_success(self):
        client, channel = _make_mock_client()
        with patch.object(ssh_module.paramiko, "SSHClient", return_value=client):
            session = SSHSession()
            banner = session.connect(TEST_HOST, 22, "root", password="s3cret")
        self.assertIn("M_Bot", banner)
        self.assertIn("Linux testhost", banner)
        self.assertIs(session.channel, channel)
        self.assertTrue(session.is_active())
        client.connect.assert_called_once()
        kwargs = client.connect.call_args.kwargs
        self.assertEqual(kwargs["hostname"], TEST_HOST)
        self.assertEqual(kwargs["password"], "s3cret")
        self.assertFalse(kwargs["look_for_keys"])

    def test_connect_key_success(self):
        key_file = Path(self._tmp.name) / "id_ed25519"
        key_file.write_text("fake-key")
        client, _ = _make_mock_client()
        with patch.object(ssh_module.paramiko, "SSHClient", return_value=client):
            session = SSHSession()
            session.connect(TEST_HOST, 2222, "root", key_path=str(key_file))
        kwargs = client.connect.call_args.kwargs
        self.assertEqual(kwargs["key_filename"], str(key_file))
        self.assertEqual(kwargs["port"], 2222)

    def test_connect_key_missing_raises(self):
        session = SSHSession()
        with self.assertRaises(FileNotFoundError):
            session.connect(TEST_HOST, 22, "root",
                            key_path="/nonexistent/id_ed25519")

    def test_connect_auth_failure(self):
        client, _ = _make_mock_client()
        client.connect.side_effect = paramiko.AuthenticationException("nope")
        with patch.object(ssh_module.paramiko, "SSHClient", return_value=client):
            session = SSHSession()
            with self.assertRaises(paramiko.AuthenticationException):
                session.connect(TEST_HOST, 22, "root", password="wrong")
        client.close.assert_called()  # On failure the client must be closed, leaving no half-open connection. 失败时 client 要关掉，不留半开连接。
        self.assertFalse(session.is_active())

    def test_connect_banner_failure_does_not_block(self):
        # When exec_command fails (e.g. the server forbids exec), the connection should still succeed and the banner falls back. exec_command 失败（如服务器禁 exec）时连接仍应成功，横幅走兜底。
        client, _ = _make_mock_client()
        client.exec_command.side_effect = paramiko.SSHException("exec 禁用")
        with patch.object(ssh_module.paramiko, "SSHClient", return_value=client):
            session = SSHSession()
            banner = session.connect(TEST_HOST, 22, "root", password="x")
        self.assertIn("系统信息获取失败", banner)
        self.assertTrue(session.is_active())

    def test_send_recv_resize_close(self):
        client, channel = _make_mock_client()
        channel.recv_ready.side_effect = [True, False]
        channel.recv.return_value = b"hello"
        with patch.object(ssh_module.paramiko, "SSHClient", return_value=client):
            session = SSHSession()
            session.connect(TEST_HOST, 22, "root", password="x")
            session.send("ls\n")
            channel.send.assert_called_once_with(b"ls\n")
            self.assertEqual(session.recv(), b"hello")
            self.assertEqual(session.recv(), b"")
            session.resize(120, 40)
            channel.resize_pty.assert_called_once_with(width=120, height=40)
            session.close()
        channel.close.assert_called()
        client.close.assert_called()
        self.assertFalse(session.is_active())

    def test_send_before_connect_raises(self):
        session = SSHSession()
        with self.assertRaises(RuntimeError):
            session.send("ls\n")
        self.assertEqual(session.recv(), b"")
        self.assertFalse(session.is_active())


class TestSSHSessionManager(unittest.TestCase):
    def setUp(self):
        self._session_patch = patch("web.ssh.SSHSession")
        mock_cls = self._session_patch.start()
        self.addCleanup(self._session_patch.stop)
        self.mock_session = mock_cls.return_value
        self.mock_session.connect.return_value = "BANNER\nline2\n"
        self.mock_session.is_active.return_value = True
        self.mgr = SSHSessionManager(start_cleanup_thread=False)

    def test_create_get_list_close(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        entry = self.mgr.get(sid)
        self.assertIs(entry["session"], self.mock_session)
        self.assertEqual(entry["host"], TEST_HOST)
        self.assertEqual("".join(entry["output_buffer"]), "BANNER\nline2\n")
        summaries = self.mgr.list_sessions()
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0]["session_id"], sid)
        self.assertNotIn("session", summaries[0])
        self.assertTrue(self.mgr.close_session(sid))
        self.assertIsNone(self.mgr.get(sid))
        self.assertFalse(self.mgr.close_session(sid))
        self.mock_session.close.assert_called()

    def test_create_session_records_creator(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root",
                                      creator="alice")
        self.assertEqual(self.mgr.get(sid)["creator"], "alice")
        # 不传 creator 的会话不绑定（老记录兼容）。
        sid2 = self.mgr.create_session(TEST_HOST, 22, "root")
        self.assertIsNone(self.mgr.get(sid2)["creator"])

    def test_list_sessions_filters_by_creator(self):
        self.mgr.create_session(TEST_HOST, 22, "root", creator="alice")
        self.mgr.create_session(TEST_HOST, 22, "root", creator="bob")
        self.mgr.create_session(TEST_HOST, 22, "root")
        mine = self.mgr.list_sessions(username="alice")
        self.assertEqual(len(mine), 2)  # 自己的 + 未绑定的老记录
        self.assertTrue(all(
            e.get("creator") in (None, "alice")
            for e in (self.mgr.get(x["session_id"]) for x in mine)))
        self.assertEqual(len(self.mgr.list_sessions()), 3)
        self.assertEqual(len(self.mgr.list_sessions(username="bob")), 2)

    def test_max_sessions(self):
        with patch("web.ssh.MAX_SESSIONS", 1):
            self.mgr.create_session(TEST_HOST, 22, "root", password="x")
            with self.assertRaises(RuntimeError):
                self.mgr.create_session(TEST_HOST, 22, "root", password="x")

    def test_output_buffer_limit(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        for i in range(OUTPUT_BUFFER_LINES + 200):
            self.mgr.append_output(sid, f"line {i}\n")
        entry = self.mgr.get(sid)
        self.assertEqual(len(entry["output_buffer"]), OUTPUT_BUFFER_LINES)
        # The oldest rows are dropped, the newest ones stay. 最旧的行被丢掉，最新的还在。
        self.assertIn(f"line {OUTPUT_BUFFER_LINES + 199}\n",
                      entry["output_buffer"])
        snapshot = self.mgr.snapshot(sid)
        self.assertIn(f"line {OUTPUT_BUFFER_LINES + 199}", snapshot)
        self.assertIsNone(self.mgr.snapshot("不存在的会话"))

    def test_cleanup_idle_timeout(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        entry = self.mgr.get(sid)
        entry["last_active"] = datetime.now(timezone.utc) - timedelta(minutes=31)
        self.assertEqual(self.mgr.cleanup_idle(), 1)
        self.assertIsNone(self.mgr.get(sid))

    def test_cleanup_grace_period(self):
        # WS disconnected for 1 minute with SSH still alive -> keep (for reconnect). WS 断开 1 分钟、SSH 还活着 -> 保留（供重连）。
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        entry = self.mgr.get(sid)
        entry["disconnected_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.assertEqual(self.mgr.cleanup_idle(), 0)
        self.assertIsNotNone(self.mgr.get(sid))
        # WS disconnected for 6 minutes -> close. WS 断开 6 分钟 -> 关闭。
        entry["disconnected_at"] = datetime.now(timezone.utc) - timedelta(minutes=6)
        self.assertEqual(self.mgr.cleanup_idle(), 1)
        self.assertIsNone(self.mgr.get(sid))

    def test_cleanup_dead_ssh_without_ws(self):
        # SSH is already dead and nobody will take over -> no need to wait out the grace period, clean up directly. SSH 已死且无人接管 -> 不用等宽限期，直接清理。
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        entry = self.mgr.get(sid)
        entry["disconnected_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.mock_session.is_active.return_value = False
        self.assertEqual(self.mgr.cleanup_idle(), 1)
        self.assertIsNone(self.mgr.get(sid))

    def test_touch_refreshes_last_active(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        entry = self.mgr.get(sid)
        entry["last_active"] = datetime.now(timezone.utc) - timedelta(minutes=29)
        self.mgr.touch(sid)
        self.assertEqual(self.mgr.cleanup_idle(), 0)

    def test_cleanup_thread_starts_by_default(self):
        mgr = SSHSessionManager()
        try:
            self.assertIsNotNone(mgr._cleanup_thread)
            self.assertTrue(mgr._cleanup_thread.is_alive())
        finally:
            mgr.stop()


class TestConsoleSessionReuse(unittest.TestCase):
    """串行控制台会话按实例幂等（Bug 1）：同一实例第二次创建直接复用
    已活着的会话，不再新开 SSH 连接——OCI 每个控制台连接只允许一个
    SSH 客户端，第二个拨号会把第一个踢掉（"Another ssh client has
    connected."）。"""

    CONSOLE_HOST = "instance-console.ap-singapore-1.oci.oraclecloud.com"
    CONN_OCID = "ocid1.instanceconsoleconnection.oc1..consoletest"
    INST_A = "ocid1.instance.oc1..consoletest-a"
    INST_B = "ocid1.instance.oc1..consoletest-b"

    def setUp(self):
        self._session_patch = patch("web.ssh.SSHSession")
        mock_cls = self._session_patch.start()
        self.addCleanup(self._session_patch.stop)
        self.mock_session = mock_cls.return_value
        self.mock_session.connect.return_value = "BANNER\nline2\n"
        self.mock_session.connect_console.return_value = "CONSOLE BANNER\n"
        self.mock_session.is_active.return_value = True
        self.mgr = SSHSessionManager(start_cleanup_thread=False)

    def _create(self, instance_id):
        return self.mgr.create_console_session(
            self.CONSOLE_HOST, 443, self.CONN_OCID, instance_id)

    def test_reuses_live_session_for_same_instance(self):
        sid1 = self._create(self.INST_A)
        sid2 = self._create(self.INST_A)
        # Same session id, and the SSH dial happened only once.
        # 同一个 session_id，且只拨号一次。
        self.assertEqual(sid1, sid2)
        self.assertEqual(self.mock_session.connect_console.call_count, 1)
        self.assertEqual(len(self.mgr.list_sessions()), 1)
        self.assertEqual(self.mgr.get(sid1)["kind"], "console")

    def test_console_reuse_blocked_for_other_creator(self):
        self.mgr.create_console_session(
            self.CONSOLE_HOST, 443, self.CONN_OCID, self.INST_A,
            creator="alice")
        with self.assertRaises(RuntimeError):
            self.mgr.create_console_session(
                self.CONSOLE_HOST, 443, self.CONN_OCID, self.INST_A,
                creator="bob")
        self.assertEqual(self.mock_session.connect_console.call_count, 1)

    def test_console_reuse_allowed_for_same_creator(self):
        sid1 = self.mgr.create_console_session(
            self.CONSOLE_HOST, 443, self.CONN_OCID, self.INST_A,
            creator="alice")
        sid2 = self.mgr.create_console_session(
            self.CONSOLE_HOST, 443, self.CONN_OCID, self.INST_A,
            creator="alice")
        self.assertEqual(sid1, sid2)
        self.assertEqual(self.mock_session.connect_console.call_count, 1)

    def test_different_instances_create_separate_sessions(self):
        sid_a = self._create(self.INST_A)
        sid_b = self._create(self.INST_B)
        self.assertNotEqual(sid_a, sid_b)
        self.assertEqual(self.mock_session.connect_console.call_count, 2)
        self.assertEqual(len(self.mgr.list_sessions()), 2)

    def test_dead_session_is_replaced(self):
        sid1 = self._create(self.INST_A)
        self.mock_session.is_active.return_value = False
        sid2 = self._create(self.INST_A)
        # Dead session dropped, a fresh dial replaces it.
        # 已死的会话被摘掉，重新拨号建一个。
        self.assertNotEqual(sid1, sid2)
        self.assertEqual(self.mock_session.connect_console.call_count, 2)
        self.assertIsNone(self.mgr.get(sid1))
        self.assertIsNotNone(self.mgr.get(sid2))

    def test_concurrent_double_call_dials_once(self):
        # Two threads racing the same double-click: the lock must serialize
        # them so only one dials and both get the same session id.
        # 两个线程模拟重复点击：锁保证只有一个拨号，两边拿到同一个 session_id。
        def slow_console(*args, **kwargs):
            time.sleep(0.2)
            return "CONSOLE BANNER\n"
        self.mock_session.connect_console.side_effect = slow_console
        results = []

        def _call():
            results.append(self._create(self.INST_A))

        threads = [threading.Thread(target=_call) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.mock_session.connect_console.call_count, 1)
        self.assertEqual(len(self.mgr.list_sessions()), 1)

    def test_regular_session_kind_is_ssh(self):
        sid = self.mgr.create_session(TEST_HOST, 22, "root", password="x")
        self.assertEqual(self.mgr.get(sid)["kind"], "ssh")
        self.assertEqual(self.mgr.list_sessions()[0]["kind"], "ssh")


class TestLoadHosts(unittest.TestCase):
    def test_load_hosts_and_get_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            hosts_file = Path(tmp) / "hosts.json"
            hosts_file.write_text(
                '[{"id": "h1", "name": "测试机", "host": "203.0.113.10",'
                ' "port": 2222, "username": "root"}]', encoding="utf-8")
            with patch("web.ssh.HOSTS_FILE", hosts_file):
                self.assertEqual(len(load_hosts()), 1)
                record = get_host("h1")
                self.assertEqual(record["host"], TEST_HOST)
                self.assertEqual(record["port"], 2222)
                self.assertIsNone(get_host("不存在"))

    def test_load_hosts_missing_file(self):
        with patch("web.ssh.HOSTS_FILE", Path("/nonexistent/hosts.json")):
            self.assertEqual(load_hosts(), [])


class _AuthPatchedTestCase(unittest.TestCase):
    """REST / WS 测试基类：认证走 stub，manager 走 mock。"""

    def setUp(self):
        self._auth_patch = patch("web.ssh.session_store", _StubSessionStore())
        self._auth_patch.start()
        self.addCleanup(self._auth_patch.stop)
        self._mgr_patch = patch("web.ssh.manager")
        self.mock_manager = self._mgr_patch.start()
        self.addCleanup(self._mgr_patch.stop)
        self.client = TestClient(app, raise_server_exceptions=False)

    def _auth_cookies(self):
        return {"mbot_session": "good-token"}


class TestREST(_AuthPatchedTestCase):
    def test_connect_success(self):
        self.mock_manager.create_session.return_value = "sid-1"
        resp = self.client.post(
            "/api/ssh/connect",
            json={"host": TEST_HOST, "port": 2222, "username": "root",
                  "password": "pw"},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"session_id": "sid-1", "host": TEST_HOST,
                                       "username": "root"})
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, 2222, "root", password="pw", key_path=None, host_id=None, creator="tester")

    def test_connect_unauthorized(self):
        resp = self.client.post("/api/ssh/connect",
                                json={"host": TEST_HOST, "username": "root"})
        self.assertEqual(resp.status_code, 401)

    def test_connect_with_host_id(self):
        record = {"id": "h1", "host": TEST_HOST, "port": 2222,
                  "username": "admin", "key_path": "/root/.ssh/id_ed25519"}
        self.mock_manager.create_session.return_value = "sid-2"
        with patch("web.ssh.get_host", return_value=record):
            resp = self.client.post("/api/ssh/connect", json={"host_id": "h1"},
                                    cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, 2222, "admin", password=None,
            key_path="/root/.ssh/id_ed25519", host_id="h1", creator="tester")

    def test_connect_host_id_not_found(self):
        with patch("web.ssh.get_host", return_value=None):
            resp = self.client.post("/api/ssh/connect", json={"host_id": "nope"},
                                    cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 404)

    def test_connect_missing_host(self):
        resp = self.client.post("/api/ssh/connect", json={"username": "root"},
                                cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 400)

    def test_connect_auth_failure(self):
        self.mock_manager.create_session.side_effect = \
            paramiko.AuthenticationException("nope")
        resp = self.client.post(
            "/api/ssh/connect",
            json={"host": TEST_HOST, "username": "root", "password": "bad"},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 401)

    def test_connect_ssh_failure(self):
        self.mock_manager.create_session.side_effect = \
            paramiko.SSHException("refused")
        resp = self.client.post(
            "/api/ssh/connect",
            json={"host": TEST_HOST, "username": "root", "password": "x"},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 502)

    def test_list_sessions(self):
        self.mock_manager.list_sessions.return_value = [
            {"session_id": "sid-1", "host": TEST_HOST}]
        resp = self.client.get("/api/ssh/sessions", cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["total"], 1)

    def test_delete_session(self):
        # 未绑定 creator 的老记录：任何登录用户可操作。
        self.mock_manager.get.return_value = {"creator": None}
        self.mock_manager.close_session.return_value = True
        resp = self.client.delete("/api/ssh/sessions/sid-1",
                                  cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.mock_manager.close_session.return_value = False
        resp = self.client.delete("/api/ssh/sessions/sid-1",
                                  cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 404)

    def test_snapshot(self):
        self.mock_manager.get.return_value = {"creator": None}
        self.mock_manager.snapshot.return_value = "banner\n$ "
        resp = self.client.get("/api/ssh/sessions/sid-1/snapshot",
                               cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["output"], "banner\n$ ")
        self.mock_manager.snapshot.return_value = None
        resp = self.client.get("/api/ssh/sessions/sid-1/snapshot",
                               cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 404)


class TestConnectInstance(_AuthPatchedTestCase):
    """POST /api/ssh/connect-instance：实例卡片 SSH 一键直连。"""

    def setUp(self):
        super().setUp()
        # 隔离凭据库端口记录：成功连接会回填记录端口，记录端口
        # 现在排第一（记录 → 默认 → 22），不隔离会污染后续用例
        # 的试探顺序断言。需要记录端口的用例自行 patch 覆盖。
        for target, kwargs in (
                ("tgbot.instance_credentials.get_ssh_port",
                 {"return_value": None}),
                ("tgbot.instance_credentials.update_credential_ssh_port",
                 {})):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _mock_oci(self, public_ip=TEST_HOST):
        cli = MagicMock()
        resolve_patch = patch("web.deps.resolve_profile",
                              return_value=(cli, "ocid1.compartment.oc1..test"))
        ip_patch = patch("oci.network.get_public_ip", return_value=public_ip)
        resolve_patch.start()
        ip_patch.start()
        self.addCleanup(resolve_patch.stop)
        self.addCleanup(ip_patch.stop)
        return cli

    def _post(self, **body):
        payload = {"instance_id": "ocid1.instance.oc1..test"}
        payload.update(body)
        return self.client.post("/api/ssh/connect-instance", json=payload,
                                cookies=self._auth_cookies())

    def test_success_first_port(self):
        self._mock_oci()
        self.mock_manager.create_session.return_value = "sid-9"
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["session_id"], "sid-9")
        self.assertEqual(resp.json()["port"], DD_SSH_PORT)
        # 密码只在服务端用，绝不返回给前端。
        self.assertNotIn("fixed-pw-test", resp.text)
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, DD_SSH_PORT, "root", password="fixed-pw-test", creator="tester")

    def test_fallback_to_port_22(self):
        self._mock_oci()
        self.mock_manager.create_session.side_effect = [
            paramiko.SSHException("refused"), "sid-9"]
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["port"], 22)
        calls = self.mock_manager.create_session.call_args_list
        self.assertEqual([c.args[1] for c in calls], [DD_SSH_PORT, 22])

    def test_recorded_port_tried_first(self):
        # 实例记录里存了端口（如老实例记的 2222）时先试记的端口，
        # 再试默认端口与 22；记的端口不通才继续往下试。
        self._mock_oci()
        self.mock_manager.create_session.side_effect = [
            paramiko.SSHException("refused"), "sid-9"]
        with patch("tgbot.instance_credentials.get_ssh_port",
                   return_value=2222), \
                patch.dict(os.environ,
                           {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["port"], DD_SSH_PORT)
        calls = self.mock_manager.create_session.call_args_list
        self.assertEqual([c.args[1] for c in calls], [2222, DD_SSH_PORT])

    def test_recorded_port_success(self):
        self._mock_oci()
        self.mock_manager.create_session.return_value = "sid-9"
        with patch("tgbot.instance_credentials.get_ssh_port",
                   return_value=2222), \
                patch.dict(os.environ,
                           {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["port"], 2222)
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, 2222, "root", password="fixed-pw-test",
            creator="tester")

    def test_recorded_port_equals_default_no_duplicate(self):
        # 记的端口就是默认端口时不重复试：默认端口与 22 各一次。
        self._mock_oci()
        self.mock_manager.create_session.side_effect = \
            paramiko.AuthenticationException("nope")
        with patch("tgbot.instance_credentials.get_ssh_port",
                   return_value=DD_SSH_PORT), \
                patch.dict(os.environ,
                           {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(
            self.mock_manager.create_session.call_count, 2)
        calls = self.mock_manager.create_session.call_args_list
        self.assertEqual([c.args[1] for c in calls], [DD_SSH_PORT, 22])

    def test_no_fixed_password(self):
        self._mock_oci()
        with patch.dict(os.environ, {"MBOT_FIXED_ROOT_PASSWORD": ""}):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.mock_manager.create_session.assert_not_called()

    def test_unknown_profile(self):
        self._mock_oci()
        with patch("web.deps.resolve_profile",
                   side_effect=ValueError("未知 profile：NOPE")), \
                patch.dict(os.environ,
                           {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)

    def test_no_public_ip(self):
        self._mock_oci(public_ip=None)
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 502)
        self.mock_manager.create_session.assert_not_called()

    def test_auth_failure_both_ports(self):
        self._mock_oci()
        self.mock_manager.create_session.side_effect = \
            paramiko.AuthenticationException("nope")
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(
            self.mock_manager.create_session.call_count, 2)  # 默认端口与 22 都试过

    def test_stored_password_fallback(self):
        # No fixed password, but the instance has a stored password:
        # one-click SSH must connect with it (server-side only, never
        # returned to the browser). 没固定密码、实例有保存的密码时，
        # 一键 SSH 必须用保存的密码直连（只在服务端用，绝不返回给前端）。
        self._mock_oci()
        self.mock_manager.create_session.return_value = "sid-9"
        with patch.dict(os.environ, {"MBOT_FIXED_ROOT_PASSWORD": ""}), \
                patch("tgbot.instance_credentials.get_root_password",
                      return_value="stored-pw-test"):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["session_id"], "sid-9")
        self.assertNotIn("stored-pw-test", resp.text)
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, DD_SSH_PORT, "root", password="stored-pw-test", creator="tester")

    def test_fixed_password_wins_over_stored(self):
        # Fixed password set: it wins, the stored one is never consulted.
        # 固定密码设了就优先，保存的密码不会被取用。
        self._mock_oci()
        self.mock_manager.create_session.return_value = "sid-9"
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}), \
                patch("tgbot.instance_credentials.get_root_password",
                      return_value="stored-pw-test") as mock_get:
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        mock_get.assert_not_called()
        self.mock_manager.create_session.assert_called_once_with(
            TEST_HOST, DD_SSH_PORT, "root", password="fixed-pw-test", creator="tester")

    def test_unknown_host_key_409(self):
        # First connect to a new host: 409 with code/fingerprint for the
        # frontend confirm dialog (v2.31.1). 首次连新主机：409，带 code
        # 与指纹，供前端弹指纹确认框。
        self._mock_oci()
        self.mock_manager.create_session.side_effect = \
            UnknownHostKeyError(TEST_HOST, DD_SSH_PORT,
                                "SHA256:fakefp", "ecdsa-sha2-nistp256")
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "fixed-pw-test"}):
            resp = self._post()
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertEqual(body["code"], "unknown_host_key")
        self.assertEqual(body["host"], TEST_HOST)
        self.assertEqual(body["port"], DD_SSH_PORT)
        self.assertEqual(body["fingerprint"], "SHA256:fakefp")
        self.assertEqual(body["key_type"], "ecdsa-sha2-nistp256")


# Serial console direct connect (POST /api/ssh/connect-console). 串行控制台直连。
FAKE_CONSOLE_STRING = (
    "ssh -o ProxyCommand='ssh -W %h:%p -p 443 "
    "ocid1.instanceconsoleconnection.oc1..consoletest"
    "@instance-console.ap-singapore-1.oci.oraclecloud.com' "
    "ocid1.instance.oc1..consoletest")
FAKE_CONSOLE_STRING_SIMPLE = (
    "ssh -i /root/.ssh/id_rsa -p 443 "
    "ocid1.instanceconsoleconnection.oc1..consoletest"
    "@instance-console.ap-singapore-1.oci.oraclecloud.com")
# Real OCI OCIDs carry a region (ocid1.instance.oc1.<region>.<id>),
# unlike the region-less fakes above. The parser must accept both.
FAKE_CONSOLE_STRING_REGIONAL = (
    "ssh -o ProxyCommand='ssh -W %h:%p -p 443 "
    "ocid1.instanceconsoleconnection.oc1.ap-singapore-1.aaaaaaaatestconn1"
    "@instance-console.ap-singapore-1.oci.oraclecloud.com' "
    "ocid1.instance.oc1.ap-singapore-1.aaaaaaaatestregional1")


class TestParseConsoleConnectionString(unittest.TestCase):
    """parse_console_connection_string：连接命令 -> (host, port, username, instance_id)。"""

    def test_proxycommand_form(self):
        host, port, username, instance_id = \
            parse_console_connection_string(FAKE_CONSOLE_STRING)
        self.assertEqual(
            host, "instance-console.ap-singapore-1.oci.oraclecloud.com")
        self.assertEqual(port, 443)
        self.assertEqual(
            username, "ocid1.instanceconsoleconnection.oc1..consoletest")
        self.assertEqual(instance_id, "ocid1.instance.oc1..consoletest")

    def test_proxycommand_form_with_regional_ocid(self):
        # Regression (smoke test 2026-01-05): real OCI instance OCIDs
        # carry a region (ocid1.instance.oc1.ap-singapore-1.<id>); the
        # parser must extract it, not reject the string with a 400.
        host, port, username, instance_id = \
            parse_console_connection_string(FAKE_CONSOLE_STRING_REGIONAL)
        self.assertEqual(
            host, "instance-console.ap-singapore-1.oci.oraclecloud.com")
        self.assertEqual(port, 443)
        self.assertEqual(
            username,
            "ocid1.instanceconsoleconnection.oc1.ap-singapore-1.aaaaaaaatestconn1")
        self.assertEqual(
            instance_id,
            "ocid1.instance.oc1.ap-singapore-1.aaaaaaaatestregional1")

    def test_simple_form_without_instance_id_rejected(self):
        # 简单形式里没有实例 OCID，直连无法确定 direct-tcpip 目的地，
        # 明确拒绝（而不是静默连错地方）。
        with self.assertRaises(ValueError):
            parse_console_connection_string(FAKE_CONSOLE_STRING_SIMPLE)

    def test_rejects_non_console_host(self):
        with self.assertRaises(ValueError):
            parse_console_connection_string("ssh root@203.0.113.10")

    def test_rejects_empty(self):
        with self.assertRaises(ValueError):
            parse_console_connection_string("")


class TestConsoleKeyDefault(unittest.TestCase):
    """串行控制台密钥默认值三处一致（回归 2026-01-06 的 401）：

    注册连接用的公钥（oci/instance.py get_serial_console）、建连接
    时校验的公钥（oci/console.py resolve_console_key_file）、连接时
    用的私钥（web/ssh.py _console_private_key_path）默认都要走
    ~/.ssh/id_rsa.pub（RSA，OCI 只接受 RSA）。以前 instance.py 与
    ssh.py 默认走 id_ed25519.pub，与 console.py 不一致：连接用 RSA
    注册、连接时却拿 Ed25519 私钥，认证失败报 401。
    """

    def test_private_key_path_defaults_to_rsa(self):
        from web.ssh import _console_private_key_path
        with tempfile.TemporaryDirectory() as home:
            # Fake HOME with only an RSA key pair; no id_ed25519 at all.
            # 临时 HOME 里只放 RSA 密钥对，根本没有 id_ed25519。
            ssh_dir = os.path.join(home, ".ssh")
            os.makedirs(ssh_dir)
            rsa_pub = os.path.join(ssh_dir, "id_rsa.pub")
            rsa_priv = os.path.join(ssh_dir, "id_rsa")
            with open(rsa_pub, "w") as f:
                f.write("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCTest\n")
            with open(rsa_priv, "w") as f:
                f.write("fake-rsa-private-key")
            with patch.dict(os.environ, {"HOME": home}, clear=False):
                os.environ.pop("MBOT_CONSOLE_SSH_KEY_FILE", None)
                self.assertEqual(_console_private_key_path(), rsa_priv)

    def test_private_key_path_prefers_env_var(self):
        from web.ssh import _console_private_key_path
        with tempfile.TemporaryDirectory() as home:
            custom_pub = os.path.join(home, "console_rsa.pub")
            custom_priv = os.path.join(home, "console_rsa")
            with open(custom_pub, "w") as f:
                f.write("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCTest\n")
            with open(custom_priv, "w") as f:
                f.write("fake-rsa-private-key")
            with patch.dict(os.environ, {
                    "MBOT_CONSOLE_SSH_KEY_FILE": custom_pub}):
                self.assertEqual(_console_private_key_path(), custom_priv)

    def test_all_three_defaults_use_rsa(self):
        # Source-level regression check: the three default key paths must
        # all be id_rsa.pub (not id_ed25519.pub). Only the expanduser
        # default-resolution lines count; historical notes mentioning the
        # old default are fine. 源码级回归检查：三处默认密钥路径必须
        # 都是 id_rsa.pub（不是 id_ed25519.pub）。只看 expanduser
        # 默认解析那几行，提到旧默认值的历史注释不算。
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in ("oci/instance.py", "oci/console.py", "web/ssh.py"):
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                src = f.read()
            defaults = [ln for ln in src.splitlines()
                        if "expanduser" in ln and (".pub" in ln)]
            self.assertTrue(
                defaults, f"{rel}: no expanduser default key line found")
            for ln in defaults:
                self.assertIn("id_rsa.pub", ln, f"{rel}: {ln.strip()}")
                self.assertNotIn("id_ed25519.pub", ln,
                                 f"{rel}: {ln.strip()}")


class TestConnectConsole(_AuthPatchedTestCase):
    """POST /api/ssh/connect-console：串行控制台直连。"""

    def _post(self, connection_string=FAKE_CONSOLE_STRING, **extra):
        payload = {"connection_string": connection_string}
        payload.update(extra)
        return self.client.post("/api/ssh/connect-console", json=payload,
                                cookies=self._auth_cookies())

    def test_success(self):
        self.mock_manager.create_console_session.return_value = "sid-9"
        with patch("web.ssh._console_private_key_path",
                   return_value=None):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["session_id"], "sid-9")
        self.assertEqual(
            resp.json()["host"],
            "instance-console.ap-singapore-1.oci.oraclecloud.com")
        self.assertEqual(resp.json()["port"], 443)
        self.assertEqual(resp.json()["instance_id"],
                         "ocid1.instance.oc1..consoletest")
        self.mock_manager.create_console_session.assert_called_once_with(
            "instance-console.ap-singapore-1.oci.oraclecloud.com", 443,
            "ocid1.instanceconsoleconnection.oc1..consoletest",
            "ocid1.instance.oc1..consoletest",
            key_path=None, creator="tester")

    def test_bad_connection_string(self):
        resp = self._post(connection_string="ssh root@203.0.113.10")
        self.assertEqual(resp.status_code, 400)
        self.mock_manager.create_console_session.assert_not_called()

    def test_auth_failure(self):
        self.mock_manager.create_console_session.side_effect = \
            paramiko.AuthenticationException("nope")
        with patch("web.ssh._console_private_key_path",
                   return_value=None):
            resp = self._post()
        self.assertEqual(resp.status_code, 401)

    def test_console_key_from_env(self):
        # MBOT_CONSOLE_SSH_KEY_FILE points at a .pub: the private key is
        # the same path without .pub. 环境变量指向 .pub 时，私钥是去掉
        # .pub 的同路径文件。
        with tempfile.TemporaryDirectory() as tmp:
            pub = os.path.join(tmp, "id_rsa.pub")
            priv = os.path.join(tmp, "id_rsa")
            Path(pub).write_text("ssh-rsa AAAA test\n")
            Path(priv).write_text("private\n")
            with patch.dict(os.environ,
                            {"MBOT_CONSOLE_SSH_KEY_FILE": pub}):
                self.assertEqual(ssh_module._console_private_key_path(),
                                 priv)

    def test_unknown_host_key_409(self):
        # First console connect to a new instance: the inner host key is
        # unknown -> 409 with code/fingerprint for the frontend confirm
        # dialog (v2.31.1: the frontend finally handles it). 首次连新
        # 实例的串行控制台：内层主机密钥未知 -> 409，带 code 与指纹，
        # 供前端弹指纹确认框（v2.31.1 之前前端只显示报错、没法确认）。
        self.mock_manager.create_console_session.side_effect = \
            UnknownHostKeyError("ocid1.instance.oc1..consoletest", 22,
                                "SHA256:fakefp", "ecdsa-sha2-nistp256")
        with patch("web.ssh._console_private_key_path",
                   return_value=None):
            resp = self._post()
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertEqual(body["code"], "unknown_host_key")
        self.assertEqual(body["host"], "ocid1.instance.oc1..consoletest")
        self.assertEqual(body["port"], 22)
        self.assertEqual(body["fingerprint"], "SHA256:fakefp")
        self.assertEqual(body["key_type"], "ecdsa-sha2-nistp256")

    def test_host_key_changed_409(self):
        # Saved key changed (reinstall / MITM): 409 host_key_changed
        # with the expected (old) fingerprint. 已存密钥变了：409
        # host_key_changed，带原指纹。
        self.mock_manager.create_console_session.side_effect = \
            HostKeyChangedError("ocid1.instance.oc1..consoletest", 22,
                                "SHA256:newfp", "ecdsa-sha2-nistp256",
                                expected_fingerprint="SHA256:oldfp")
        with patch("web.ssh._console_private_key_path",
                   return_value=None):
            resp = self._post()
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertEqual(body["code"], "host_key_changed")
        self.assertEqual(body["fingerprint"], "SHA256:newfp")
        self.assertEqual(body["expected_fingerprint"], "SHA256:oldfp")

    def test_confirm_then_retry_succeeds(self):
        # Full frontend flow at the HTTP layer: 409 -> confirm the
        # pending fingerprint -> retry connects. 前端完整流程：409 ->
        # 确认待确认指纹 -> 重连成功。临时 DATA_DIR / known_hosts，
        # 不污染仓库的真实文件。
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch("web.ssh.DATA_DIR", tmp_path), \
                    patch("web.ssh.KNOWN_HOSTS_PATH",
                          tmp_path / "known_hosts"):
                key = paramiko.RSAKey.generate(1024)
                fingerprint = _record_pending_host_key(
                    "ocid1.instance.oc1..consoletest", 22, key)
                # Wrong fingerprint is refused. 指纹不对拒绝确认。
                resp = self.client.post(
                    "/api/ssh/known-hosts/confirm",
                    json={"host": "ocid1.instance.oc1..consoletest",
                          "port": 22, "fingerprint": "SHA256:wrong"},
                    cookies=self._auth_cookies())
                self.assertEqual(resp.status_code, 404)
                # Right fingerprint confirms and writes known_hosts.
                # 指纹对了确认入库。
                resp = self.client.post(
                    "/api/ssh/known-hosts/confirm",
                    json={"host": "ocid1.instance.oc1..consoletest",
                          "port": 22, "fingerprint": fingerprint},
                    cookies=self._auth_cookies())
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.json()["ok"])
                self.assertTrue((tmp_path / "known_hosts").exists())
                # Retry now connects. 重连成功。
                self.mock_manager.create_console_session.return_value = \
                    "sid-10"
                with patch("web.ssh._console_private_key_path",
                           return_value=None):
                    resp = self._post()
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["session_id"], "sid-10")


CONSOLE_HOST = "instance-console.ap-singapore-1.oci.oraclecloud.com"
CONSOLE_CONN_OCID = "ocid1.instanceconsoleconnection.oc1..consoletest"
CONSOLE_INSTANCE_OCID = "ocid1.instance.oc1..consoletest"


class TestConsoleTwoStageFlow(unittest.TestCase):
    """串行控制台两阶段直连（SSHSession.connect_console）：内层 Transport
    开 direct-tcpip 通道，外层 SSHClient 以通道作 socket 再开 shell。
    控制台端点不接受直接的 "session" channel（旧代码的 bug），这里断言
    代理 Transport 上永远只开 direct-tcpip 通道。"""

    def setUp(self):
        # P3（v2.29.2）：网关主机密钥校验要求网关密钥已在 known_hosts
        # 里——测试用临时 known_hosts + 待确认文件目录，并把一把真实
        # RSA 网关密钥预先入库；不污染仓库的真实 known_hosts。
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._kh_patch = patch(
            "web.ssh.KNOWN_HOSTS_PATH",
            Path(self._tmp.name) / "known_hosts")
        self._kh_patch.start()
        self.addCleanup(self._kh_patch.stop)
        self._data_patch = patch("web.ssh.DATA_DIR",
                                 Path(self._tmp.name))
        self._data_patch.start()
        self.addCleanup(self._data_patch.stop)
        self._gateway_key = paramiko.RSAKey.generate(1024)
        _write_known_host(CONSOLE_HOST, 443, self._gateway_key)

    def _mocks(self):
        proxy = MagicMock()
        proxy.is_active.return_value = True
        proxy.get_remote_server_key.return_value = self._gateway_key
        forward = MagicMock()
        forward.closed = False
        proxy.open_channel.return_value = forward
        client = MagicMock()
        shell = MagicMock()
        shell.closed = False
        client.invoke_shell.return_value = shell
        transport = MagicMock()
        transport.is_active.return_value = True
        client.get_transport.return_value = transport
        return proxy, forward, client, shell

    def test_two_stage_flow(self):
        proxy, forward, client, shell = self._mocks()
        fake_pkey = MagicMock()
        with patch.object(ssh_module.paramiko, "Transport",
                          return_value=proxy) as mock_transport, \
                patch.object(ssh_module.paramiko, "SSHClient",
                             return_value=client), \
                patch("web.ssh._load_console_private_key",
                      return_value=fake_pkey):
            session = SSHSession()
            banner = session.connect_console(
                CONSOLE_HOST, 443, CONSOLE_CONN_OCID, CONSOLE_INSTANCE_OCID)
        # Stage 1: inner Transport to the console endpoint, authenticated
        # as the connection OCID. 内层 Transport 连控制台端点，用连接 OCID 认证。
        mock_transport.assert_called_once_with((CONSOLE_HOST, 443))
        proxy.start_client.assert_called_once()
        proxy.auth_publickey.assert_called_once_with(CONSOLE_CONN_OCID,
                                                     fake_pkey)
        # Stage 1 channel: exactly one direct-tcpip channel to the
        # instance OCID:22 — never a "session" channel on the proxy.
        # 内层只开一个 direct-tcpip 转发通道（目的地实例 OCID:22），
        # 绝不在代理 Transport 上开 "session" 通道。
        proxy.open_channel.assert_called_once_with(
            "direct-tcpip", (CONSOLE_INSTANCE_OCID, 22), ("127.0.0.1", 0))
        proxy.invoke_shell.assert_not_called()
        # Stage 2: outer SSHClient uses the forwarded channel as its
        # socket, then opens the shell on the OUTER transport.
        # 外层 SSHClient 以转发通道作 socket，再在外层开 shell。
        client.connect.assert_called_once()
        kwargs = client.connect.call_args.kwargs
        self.assertIs(kwargs["sock"], forward)
        self.assertIs(kwargs["pkey"], fake_pkey)
        self.assertEqual(client.connect.call_args.args[0],
                         CONSOLE_INSTANCE_OCID)
        client.invoke_shell.assert_called_once()
        self.assertIs(session.channel, shell)
        self.assertIs(session.proxy_transport, proxy)
        self.assertTrue(session.is_active())
        self.assertIn("串行控制台", banner)
        # Closing the session closes the proxy transport too.
        # 关会话时一并关掉代理 Transport。
        session.close()
        proxy.close.assert_called_once()
        client.close.assert_called_once()

    def test_no_key_raises_auth(self):
        with patch("web.ssh._load_console_private_key",
                   return_value=None), \
                patch.object(ssh_module.paramiko, "Transport") as transport:
            session = SSHSession()
            with self.assertRaises(paramiko.AuthenticationException):
                session.connect_console(CONSOLE_HOST, 443, CONSOLE_CONN_OCID,
                                        CONSOLE_INSTANCE_OCID)
        transport.assert_not_called()

    def test_proxy_auth_failure_closes_proxy(self):
        proxy, _forward, client, _shell = self._mocks()
        proxy.auth_publickey.side_effect = \
            paramiko.AuthenticationException("bad key")
        with patch.object(ssh_module.paramiko, "Transport",
                          return_value=proxy), \
                patch.object(ssh_module.paramiko, "SSHClient",
                             return_value=client), \
                patch("web.ssh._load_console_private_key",
                      return_value=MagicMock()):
            session = SSHSession()
            with self.assertRaises(paramiko.AuthenticationException):
                session.connect_console(CONSOLE_HOST, 443, CONSOLE_CONN_OCID,
                                        CONSOLE_INSTANCE_OCID)
        proxy.close.assert_called_once()
        client.connect.assert_not_called()
        self.assertFalse(session.is_active())


class TestWebSocket(_AuthPatchedTestCase):
    def _mock_entry(self, recv_side_effect=None):
        mock_session = MagicMock()
        if recv_side_effect is not None:
            mock_session.recv.side_effect = recv_side_effect
        else:
            mock_session.recv.return_value = b""
        mock_session.is_active.return_value = True
        entry = {"session": mock_session, "ws_connected": False,
                 "disconnected_at": None}
        self.mock_manager.get.return_value = entry
        return mock_session, entry

    def test_input_resize_ping(self):
        mock_session, _ = self._mock_entry()
        with self.client.websocket_connect(
                "/ws/ssh/sid-1", cookies=self._auth_cookies()) as ws:
            ws.send_json({"type": "input", "data": "ls\n"})
            ws.send_json({"type": "resize", "cols": 120, "rows": 40})
            ws.send_json({"type": "ping"})
            # Receiving pong proves the first two messages were processed in order. 收到 pong 说明前两条消息已按序处理完。
            self.assertEqual(ws.receive_json(), {"type": "pong"})
        mock_session.send.assert_called_once_with("ls\n")
        mock_session.resize.assert_called_once_with(120, 40)

    def test_output_forwarded_base64(self):
        state = {"n": 0}

        def fake_recv():
            state["n"] += 1
            return b"hello output" if state["n"] == 1 else b""

        self._mock_entry(recv_side_effect=fake_recv)
        with self.client.websocket_connect(
                "/ws/ssh/sid-1", cookies=self._auth_cookies()) as ws:
            msg = ws.receive_json()
        self.assertEqual(msg["type"], "output")
        self.assertEqual(base64.b64decode(msg["data"]), b"hello output")

    def test_unauthorized_closes_4401(self):
        self._mock_entry()
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect("/ws/ssh/sid-1"):
                pass
        self.assertEqual(ctx.exception.code, 4401)

    def test_query_token_rejected_4401(self):
        # v2.27.0：Session Token 不走 URL——?token= 已彻底删除，
        # 只认 HttpOnly Cookie / 子协议 / 一次性票据；带有效 token
        # 的 URL 同样 4401（token 值绝不能出现在 URL 里）。
        self._mock_entry()
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                    "/ws/ssh/sid-1?token=" + "good-token"):
                pass
        self.assertEqual(ctx.exception.code, 4401)

    def test_session_not_found_closes_4404(self):
        self.mock_manager.get.return_value = None
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect("/ws/ssh/nope", cookies=self._auth_cookies()):
                pass
        self.assertEqual(ctx.exception.code, 4404)

    def test_disconnect_keeps_session(self):
        # After the WS disconnects, the session is not destroyed, only its disconnect time is marked (for reconnect within 5 minutes). WS 断开后会话不销毁，只标记断开时间（供 5 分钟内重连）。
        _, entry = self._mock_entry()
        with self.client.websocket_connect("/ws/ssh/sid-1", cookies=self._auth_cookies()):
            self.assertTrue(entry["ws_connected"])
        self.assertFalse(entry["ws_connected"])
        self.assertIsNotNone(entry["disconnected_at"])
        self.mock_manager.close_session.assert_not_called()


# ================= 创建者绑定 / WS Origin / 手动主机内网限制 =================
# 2026-01-06 审计跟进（第四份审计）。

class TestCreatorBindingAndOrigin(_AuthPatchedTestCase):
    def _entry_owned_by(self, creator):
        mock_session = MagicMock()
        mock_session.recv.return_value = b""
        mock_session.is_active.return_value = True
        entry = {"session": mock_session, "ws_connected": False,
                 "disconnected_at": None, "creator": creator}
        self.mock_manager.get.return_value = entry
        return entry

    def test_list_passes_caller_username(self):
        self.mock_manager.list_sessions.return_value = []
        resp = self.client.get("/api/ssh/sessions",
                               cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.mock_manager.list_sessions.assert_called_once_with(
            username="tester")

    def test_delete_other_users_session_forbidden(self):
        self._entry_owned_by("bob")
        resp = self.client.delete("/api/ssh/sessions/sid-1",
                                  cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 403)
        self.mock_manager.close_session.assert_not_called()

    def test_delete_own_session_ok(self):
        self._entry_owned_by("tester")
        self.mock_manager.close_session.return_value = True
        resp = self.client.delete("/api/ssh/sessions/sid-1",
                                  cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.mock_manager.close_session.assert_called_once_with("sid-1")

    def test_delete_unbound_session_ok(self):
        # 没记 creator 的老记录视为未绑定，任何登录用户可操作。
        self._entry_owned_by(None)
        self.mock_manager.close_session.return_value = True
        resp = self.client.delete("/api/ssh/sessions/sid-1",
                                  cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)

    def test_snapshot_other_users_session_forbidden(self):
        self._entry_owned_by("bob")
        resp = self.client.get("/api/ssh/sessions/sid-1/snapshot",
                               cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 403)
        self.mock_manager.snapshot.assert_not_called()

    def test_snapshot_own_session_ok(self):
        self._entry_owned_by("tester")
        self.mock_manager.snapshot.return_value = "out"
        resp = self.client.get("/api/ssh/sessions/sid-1/snapshot",
                               cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["output"], "out")

    def test_ws_other_users_session_closes_4403(self):
        self._entry_owned_by("bob")
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                    "/ws/ssh/sid-1", cookies=self._auth_cookies()):
                pass
        self.assertEqual(ctx.exception.code, 4403)

    def test_ws_cross_site_origin_closes_4403(self):
        self._entry_owned_by(None)
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                    "/ws/ssh/sid-1", cookies=self._auth_cookies(),
                    headers={"Origin": "https://evil.example.com"}):
                pass
        self.assertEqual(ctx.exception.code, 4403)

    def test_ws_same_site_origin_ok(self):
        self._entry_owned_by(None)
        with self.client.websocket_connect(
                "/ws/ssh/sid-1", cookies=self._auth_cookies(),
                headers={"Origin": "http://testserver"}) as ws:
            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json(), {"type": "pong"})

    def test_ws_no_origin_ok(self):
        # 不带 Origin 的非浏览器客户端放行（见 _ws_origin_allowed）。
        self._entry_owned_by(None)
        with self.client.websocket_connect(
                "/ws/ssh/sid-1", cookies=self._auth_cookies()) as ws:
            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json(), {"type": "pong"})

    def test_manual_connect_private_host_rejected(self):
        for host in ("192.168.1.10", "10.0.0.5", "172.16.0.9",
                     "169.254.169.254"):
            resp = self.client.post(
                "/api/ssh/connect",
                json={"host": host, "username": "root"},
                cookies=self._auth_cookies())
            self.assertEqual(resp.status_code, 400, host)
        self.mock_manager.create_session.assert_not_called()

    def test_manual_connect_loopback_allowed(self):
        self.mock_manager.create_session.return_value = "sid-1"
        resp = self.client.post(
            "/api/ssh/connect",
            json={"host": "127.0.0.1", "username": "root"},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.mock_manager.create_session.assert_called_once()
        args = self.mock_manager.create_session.call_args.args
        self.assertEqual(args[0], "127.0.0.1")

    def test_manual_connect_public_host_allowed(self):
        self.mock_manager.create_session.return_value = "sid-1"
        resp = self.client.post(
            "/api/ssh/connect",
            json={"host": "203.0.113.10", "username": "root"},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)


# ================= 真实回环 SSH 端到端测试 =================

class _LoopbackServer(paramiko.ServerInterface):
    """进程内最小 SSH 服务器：密码认证 + exec + shell 回显。"""

    def __init__(self):
        self.exec_event = threading.Event()
        self.shell_event = threading.Event()

    def check_auth_password(self, username, password):
        if username == "testuser" and password == "testpass":
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        self.exec_event.set()
        return True

    def check_channel_pty_request(self, channel, term, width, height,
                                  pixelwidth, pixelheight, modes):
        return True

    def check_channel_shell_request(self, channel):
        self.shell_event.set()
        return True


class TestLoopbackSSH(unittest.TestCase):
    """真实 SSH 协议回环测试：paramiko 起服务器，SSHSession 真连它。

    不依赖系统 sshd，只用 127.0.0.1 随机高端口。
    """

    @classmethod
    def setUpClass(cls):
        cls.host_key = paramiko.RSAKey.generate(1024)
        cls.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cls.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        cls.sock.bind(("127.0.0.1", 0))
        cls.sock.listen(5)
        cls.sock.settimeout(0.5)
        cls.port = cls.sock.getsockname()[1]
        cls.stop_event = threading.Event()
        cls.thread = threading.Thread(target=cls._serve, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.stop_event.set()
        cls.thread.join(timeout=15)
        cls.sock.close()

    @classmethod
    def _serve(cls):
        while not cls.stop_event.is_set():
            try:
                conn, _ = cls.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            transport = paramiko.Transport(conn)
            transport.add_server_key(cls.host_key)
            server = _LoopbackServer()
            try:
                transport.start_server(server=server)
            except Exception:
                transport.close()
                continue
            # First channel: exec (the system-info command for the welcome banner). 第一个 channel：exec（欢迎横幅的系统信息命令）。
            chan = transport.accept(timeout=3)
            if chan is None:
                transport.close()
                continue
            server.exec_event.wait(timeout=5)
            try:
                chan.send(b"Linux testhost 6.1.0 x86_64 GNU/Linux\n")
                chan.send(b" 10:00:00 up 1 day, 1 user, load average: 0.00\n")
                chan.send(b"Filesystem Size Used Avail Use% Mounted on\n"
                          b"/dev/vda1 35G 18G 15G 54% /\n")
                chan.send(b"Mem: 7.8Gi 2.3Gi 1.8Gi 32Mi 4.2Gi 5.5Gi\n")
                chan.send_exit_status(0)
            except Exception:
                pass
            finally:
                try:
                    chan.close()
                except Exception:
                    pass
            if not transport.is_active():
                transport.close()
                continue
            # Second channel: an interactive shell that echoes back everything received. 第二个 channel：交互 shell，回显收到的所有数据。
            chan2 = transport.accept(timeout=3)
            if chan2 is not None:
                server.shell_event.wait(timeout=5)
                chan2.settimeout(5)
                try:
                    while not cls.stop_event.is_set():
                        try:
                            data = chan2.recv(1024)
                        except socket.timeout:
                            break
                        if not data:
                            break
                        chan2.send(data)
                except (EOFError, OSError):
                    pass
                finally:
                    try:
                        chan2.close()
                    except Exception:
                        pass
            transport.close()

    def test_loopback_connect_banner_and_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            known_hosts = Path(tmp) / "known_hosts"
            # DATA_DIR 也指到临时目录：首次连接记的待确认记录（含真实
            # 主机密钥指纹）不能落进仓库的 web/data/——否则下一轮全量
            # 的脱敏扫描会扫到上轮残留的指纹（v2.29.2 全量 2 个失败
            # 就是这么来的：2292 轮 loopback 测试在 confirm 前报错，
            # pending 记录滞留真实 web/data/，2292b 轮脱敏先跑就命中）。
            with patch("web.ssh.KNOWN_HOSTS_PATH", known_hosts), \
                    patch("web.ssh.DATA_DIR", Path(tmp)):
                session = SSHSession()
                # First connect must refuse the unknown host key and report
                # its fingerprint; only after confirming does it connect.
                # 首次连接须因未知主机密钥拒绝并报出指纹，确认后才能连上。
                with self.assertRaises(UnknownHostKeyError) as ctx:
                    session.connect("127.0.0.1", self.port,
                                    "testuser", password="wrong-pw")
                self.assertTrue(confirm_host_key(
                    "127.0.0.1", self.port, ctx.exception.fingerprint))
                banner = session.connect("127.0.0.1", self.port,
                                         "testuser", password="testpass")
                try:
                    self.assertIn("M_Bot", banner)
                    self.assertIn("Linux testhost", banner)
                    self.assertIn("up 1 day", banner)
                    self.assertTrue(session.is_active())
                    self.assertTrue(known_hosts.exists())
                    session.send("echo hello\r")
                    out = b""
                    deadline = time.time() + 5
                    while time.time() < deadline and b"hello" not in out:
                        out += session.recv()
                        time.sleep(0.05)
                    self.assertIn(b"hello", out)
                finally:
                    session.close()
                self.assertFalse(session.is_active())

    def test_loopback_wrong_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            # DATA_DIR 同样指到临时目录（理由同上一个测试：待确认记录
            # 含真实主机密钥指纹，不得落进仓库的 web/data/）。
            with patch("web.ssh.KNOWN_HOSTS_PATH", Path(tmp) / "known_hosts"), \
                    patch("web.ssh.DATA_DIR", Path(tmp)):
                session = SSHSession()
                # Confirm the host key first so the test exercises auth,
                # not the unknown-host-key refusal. 先确认主机密钥，
                # 这样测到的是认证失败而不是未知密钥拒绝。
                with self.assertRaises(UnknownHostKeyError) as ctx:
                    session.connect("127.0.0.1", self.port,
                                    "testuser", password="wrong-pw")
                self.assertTrue(confirm_host_key(
                    "127.0.0.1", self.port, ctx.exception.fingerprint))
                with self.assertRaises(paramiko.AuthenticationException):
                    session.connect("127.0.0.1", self.port,
                                    "testuser", password="wrong")


class _FakeKnownHostKey:
    """_write_known_host 测试用的假主机密钥。"""

    def __init__(self, raw=b"\x01\x02\x03\x04", name="ssh-ed25519"):
        self._raw = raw
        self._name = name

    def get_name(self):
        return self._name

    def asbytes(self):
        return self._raw


class TestWriteKnownHost(unittest.TestCase):
    """L1（2026-01-07 审计）：known_hosts 写盘用 mkstemp（随机名、0600），
    chmod 在 replace 之前、失败抛错不静默吞。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._kh = Path(self._tmp.name) / "known_hosts"
        self._patch = patch("web.ssh.KNOWN_HOSTS_PATH", self._kh)
        self._patch.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._patch.stop)

    def test_writes_with_0600_and_no_temp_leftovers(self):
        self.assertTrue(_write_known_host(TEST_HOST, 22,
                                          _FakeKnownHostKey()))
        self.assertTrue(self._kh.exists())
        mode = stat.S_IMODE(os.stat(self._kh).st_mode)
        self.assertEqual(mode, 0o600)
        content = self._kh.read_text(encoding="utf-8")
        self.assertIn(TEST_HOST + " ssh-ed25519 ", content)
        leftovers = [n for n in os.listdir(self._tmp.name)
                     if n.endswith(".tmp") or n.startswith(".known-hosts-")]
        self.assertEqual(leftovers, [])

    def test_replace_replaces_old_entry(self):
        _write_known_host(TEST_HOST, 22, _FakeKnownHostKey(b"\x01\x01"))
        self.assertTrue(_write_known_host(
            TEST_HOST, 22, _FakeKnownHostKey(b"\x02\x02"), replace=True))
        lines = self._kh.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(base64.b64encode(b"\x02\x02").decode("ascii"),
                      lines[0])

    def test_chmod_failure_raises_and_keeps_old_file(self):
        _write_known_host(TEST_HOST, 22, _FakeKnownHostKey(b"\x01\x01"))
        before = self._kh.read_text(encoding="utf-8")
        with patch("os.chmod", side_effect=OSError("nope")):
            with self.assertRaises(OSError):
                _write_known_host(TEST_HOST, 22,
                                  _FakeKnownHostKey(b"\x02\x02"),
                                  replace=True)
        # 原文件原样不动，也不留临时文件。
        self.assertEqual(self._kh.read_text(encoding="utf-8"), before)
        leftovers = [n for n in os.listdir(self._tmp.name)
                     if n.endswith(".tmp") or n.startswith(".known-hosts-")]
        self.assertEqual(leftovers, [])


class TestWriteKnownHostConcurrent(unittest.TestCase):
    """C-09（2026-01-07 审计跟进）：known_hosts 读—改—写全程 flock，
    并发确认两个主机不再丢记录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._kh = Path(self._tmp.name) / "known_hosts"
        self._patch = patch("web.ssh.KNOWN_HOSTS_PATH", self._kh)
        self._patch.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._patch.stop)

    def test_concurrent_confirms_keep_both_records(self):
        errors = []
        rounds = 10

        def _write(barrier, round_no, side):
            try:
                barrier.wait(timeout=10)
                _write_known_host(
                    f"203.0.113.{100 + round_no * 2 + side}", 22,
                    _FakeKnownHostKey(bytes([round_no, side])))
            except Exception as exc:  # noqa: BLE001 - 汇总到主线程断言
                errors.append(exc)

        for round_no in range(rounds):
            barrier = threading.Barrier(2)
            workers = [
                threading.Thread(target=_write,
                                 args=(barrier, round_no, 0)),
                threading.Thread(target=_write,
                                 args=(barrier, round_no, 1)),
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=10)
        self.assertEqual(errors, [])
        lines = self._kh.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), rounds * 2)
        hosts = {line.split(" ", 1)[0] for line in lines}
        self.assertEqual(len(hosts), rounds * 2)


class TestWsTicketExpiryCleanup(unittest.TestCase):
    """C-10（2026-01-07 审计跟进）：create_ws_ticket() 惰性清理过期票据。"""

    def setUp(self):
        _WS_TICKETS.clear()
        self.addCleanup(_WS_TICKETS.clear)

    def test_expired_ticket_cleaned_on_next_create(self):
        with patch("web.ssh.WS_TICKET_TTL_SECONDS", 0.05):
            old = create_ws_ticket("old-user")
            time.sleep(0.12)
            new = create_ws_ticket("new-user")
        self.assertNotIn(old, _WS_TICKETS)
        self.assertIn(new, _WS_TICKETS)
        self.assertEqual(_WS_TICKETS[new]["username"], "new-user")

    def test_unexpired_tickets_survive_next_create(self):
        first = create_ws_ticket("user-a")
        second = create_ws_ticket("user-b")
        self.assertIn(first, _WS_TICKETS)
        self.assertIn(second, _WS_TICKETS)

    def test_manually_expired_entry_cleaned_on_next_create(self):
        old = create_ws_ticket("old-user")
        _WS_TICKETS[old]["expires"] = time.time() - 1
        create_ws_ticket("new-user")
        self.assertNotIn(old, _WS_TICKETS)


class TestWsTicketSubprotocol(_AuthPatchedTestCase):
    """L4（2026-01-07 审计）：WebSocket 一次性票据改走
    Sec-WebSocket-Protocol 子协议（mbot-ticket-<票据>），不再走 URL。"""

    def _mock_entry(self, recv_side_effect=None):
        mock_session = MagicMock()
        if recv_side_effect is not None:
            mock_session.recv.side_effect = recv_side_effect
        else:
            mock_session.recv.return_value = b""
        mock_session.is_active.return_value = True
        entry = {"session": mock_session, "ws_connected": False,
                 "disconnected_at": None}
        self.mock_manager.get.return_value = entry
        return mock_session, entry

    def _fake_ws(self, protocols=None, query=None):
        return SimpleNamespace(
            cookies={},
            headers={"sec-websocket-protocol": protocols or ""},
            query_params=query or {})

    def test_ticket_subprotocol_authenticates_and_consumes(self):
        ticket = create_ws_ticket("tester")
        proto = WS_TICKET_PROTOCOL_PREFIX + ticket
        session, echoed = _ws_auth(self._fake_ws(protocols=proto))
        self.assertEqual(session, "tester")
        self.assertEqual(echoed, proto)
        # 一次有效：同一票据再用即失效。
        session2, _ = _ws_auth(self._fake_ws(protocols=proto))
        self.assertIsNone(session2)

    def test_ticket_in_url_is_ignored_and_not_consumed(self):
        ticket = create_ws_ticket("tester")
        session, _ = _ws_auth(
            self._fake_ws(query={"ticket": ticket}))
        self.assertIsNone(session)
        # URL 里的票据没被消费：之后走子协议仍能用（证明 URL 路径已死）。
        self.assertEqual(consume_ws_ticket(ticket), "tester")

    def test_session_token_subprotocol_still_echoed(self):
        session, echoed = _ws_auth(
            self._fake_ws(protocols="good-token"))
        self.assertEqual(session, {"username": "tester"})
        self.assertEqual(echoed, "good-token")

    def test_ticket_via_subprotocol_end_to_end(self):
        mock_session, _ = self._mock_entry()
        resp = self.client.post("/api/ssh/ticket",
                                cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        ticket = resp.json()["ticket"]
        proto = WS_TICKET_PROTOCOL_PREFIX + ticket
        with self.client.websocket_connect(
                "/ws/ssh/sid-1", subprotocols=[proto]) as ws:
            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json(), {"type": "pong"})

    def test_ticket_in_url_end_to_end_rejected_4401(self):
        self._mock_entry()
        resp = self.client.post("/api/ssh/ticket",
                                cookies=self._auth_cookies())
        ticket = resp.json()["ticket"]
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                    "/ws/ssh/sid-1?ticket=" + ticket):
                pass
        self.assertEqual(ctx.exception.code, 4401)


if __name__ == "__main__":
    unittest.main()
