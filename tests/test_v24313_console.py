#!/usr/bin/env python3
"""半自动救砖测试（v2.43.13）：串行控制台步骤机 + Web API。

运行：python3 -m unittest tests.test_v24313_console -v

覆盖：
  - 步骤机定义：8 步顺序、确认门（reboot / boot_single_user）、手动步。
  - 全流程（mock 控制台 + 实例操作）：确认门拦住 reboot、命令按序
    发送、手动步可由 Shell> 提示符自动通过或由用户点完成、完成时
    全部步骤 done。
  - 停止：确认门前停止不重启；拦截 UEFI 等待中停止不再跑下一步。
  - 确认拒绝：reboot 不执行，整轮停止。
  - 前置检查失败：无 TFTP 节点 / 无启动盘时失败，不建控制台、不重启。
  - 架构未知时 AMD、ARM 启动文件各试一次。
  - Web API：console-open（须确认、返回 terminal_url）、console-auto
    start/status/confirm/manual-done/stop/list、本人可见、须登录。

全部 mock，不碰真实 OCI / 网络；占位符只用 203.0.113.x 与
ocid1.*.oc1..testxxxx，不出现真实 OCID / IP。
"""

import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.console_rescue import ConsoleRescueRun, STEP_DEFS

FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_TFTP = "203.0.113.53"

BOOT_OUTPUT = (
    "Oracle Cloud Infrastructure\n"
    "Press ESC to enter boot menu\n"
    "Boot Manager\n"
)

FAST_TIMEOUTS = {
    "intercept": 5,
    "efi_shell": 5,
    "network": 5,
    "netboot": 5,
    "manual": 5,
    "reboot_wait": 0,
}


class _FakeConsole:
    """假控制台驱动：send 按整条命令查 script 回 canned 输出。"""

    def __init__(self, script=None):
        self.sent = []
        self.output = ""
        self.script = dict(script or {})
        self.session_id = "session-test"
        self.connection_id = "ocid1.instanceconsoleconnection.oc1..testxxxx"

    def send(self, text):
        self.sent.append(text)
        handler = self.script.get(text.strip())
        if handler is not None:
            self.output += handler() if callable(handler) else handler

    def read_output(self):
        return self.output

    def feed(self, text):
        self.output += text


def _default_script(tftp_server=FAKE_TFTP):
    return {
        "FS0:": "FS0:\n",
        "ifconfig -s eth0 dhcp": "eth0: DHCP ...\n",
        "ping 8.8.8.8": "bytes from 8.8.8.8: icmp_seq=1 ttl=64\n",
        f"tftp {tftp_server} netboot.xyz.efi": "tftp: bytes received\n",
        "netboot.xyz.efi": "netboot.xyz ... iPXE ...\n",
        f"tftp {tftp_server} netboot.xyz-arm64.efi":
            "tftp: bytes received\n",
        "netboot.xyz-arm64.efi": "netboot.xyz ... iPXE ...\n",
    }


class _FakeInstanceOps:
    """假实例操作：reboot 时往控制台喂启动输出（模拟重启后串口输出）。"""

    def __init__(self, console=None, state="RUNNING",
                 has_boot_volume=True, shape="VM.Standard.E2.1.Micro",
                 feed_boot=True):
        self.console = console
        self.state = state
        self.has_boot_volume_flag = has_boot_volume
        self.shape = shape
        self.feed_boot = feed_boot
        self.reboots = []

    def get_instance(self, instance_id):
        return {"lifecycle-state": self.state,
                "shape": self.shape,
                "display-name": "test-instance"}

    def has_boot_volume(self, instance_id):
        return self.has_boot_volume_flag

    def reboot(self, instance_id):
        self.reboots.append(instance_id)
        if self.feed_boot and self.console is not None:
            self.console.feed(BOOT_OUTPUT)


def _make_run(console=None, ops=None, **kwargs):
    console = console if console is not None else _FakeConsole(
        _default_script())
    ops = ops if ops is not None else _FakeInstanceOps(console=console)
    factory_calls = []

    def factory():
        factory_calls.append(True)
        return console

    run = ConsoleRescueRun(
        run_id="run-test", instance_id=FAKE_INSTANCE,
        instance_ops=ops, console_factory=factory,
        tftp_server=kwargs.pop("tftp_server", FAKE_TFTP),
        creator="admin",
        timeouts=kwargs.pop("timeouts", dict(FAST_TIMEOUTS)),
        poll_interval=0.01, **kwargs)
    run.factory_calls = factory_calls
    return run, console, ops


def _wait_until(predicate, timeout=10.0, interval=0.02):
    """等 predicate() 为真（超时抛 AssertionError，带最后状态）。"""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    raise AssertionError(f"超时未满足条件：{predicate}")


def _run_in_thread(run):
    thread = threading.Thread(target=run.run, daemon=True)
    thread.start()
    return thread


class TestStepDefinitions(unittest.TestCase):
    """步骤机定义。"""

    def test_eight_steps_in_order(self):
        self.assertEqual(
            [d["id"] for d in STEP_DEFS],
            ["preflight", "create_console", "reboot", "intercept_uefi",
             "enter_efi_shell", "config_network", "download_netboot",
             "boot_single_user"])

    def test_confirm_gates_only_reboot_and_boot_single_user(self):
        gated = [d["id"] for d in STEP_DEFS if d["requires_confirm"]]
        self.assertEqual(gated, ["reboot", "boot_single_user"])

    def test_manual_steps(self):
        manual = [d["id"] for d in STEP_DEFS if d["manual"]]
        self.assertEqual(manual, ["enter_efi_shell", "boot_single_user"])

    def test_status_dict_initial_shape(self):
        run, _, _ = _make_run()
        status = run.status_dict()
        self.assertEqual(status["status"], "created")
        self.assertEqual(status["run_id"], "run-test")
        self.assertEqual(status["instance_id"], FAKE_INSTANCE)
        self.assertEqual(len(status["steps"]), 8)
        self.assertTrue(all(s["status"] == "pending"
                            for s in status["steps"]))
        self.assertEqual(status["log"], [])


class TestHappyPath(unittest.TestCase):
    """全流程：确认门 → 自动步 → 手动步 → 完成。"""

    def test_full_run(self):
        run, console, ops = _make_run()
        thread = _run_in_thread(run)
        try:
            # 确认门：reboot 之前必须先确认，且确认前绝不重启。
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            self.assertEqual(ops.reboots, [])
            self.assertTrue(run.confirm("reboot", True))
            # enter_efi_shell 是手动步：Shell> 未出现时停下等用户。
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "enter_efi_shell")
            self.assertEqual(ops.reboots, [FAKE_INSTANCE])
            self.assertTrue(run.mark_manual_done("enter_efi_shell"))
            # boot_single_user 之前还有一道确认门。
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "boot_single_user")
            self.assertTrue(run.confirm("boot_single_user", True))
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "boot_single_user")
            self.assertTrue(run.mark_manual_done("boot_single_user"))
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(run.status, "done")
            status = run.status_dict()
            self.assertTrue(all(s["status"] == "done"
                                for s in status["steps"]))
            self.assertEqual(run.session_id, "session-test")
            self.assertIn("/terminal?session=session-test",
                          run.terminal_url)
            # 命令按序发出：配网三件套 + tftp 下载 + 执行。
            sent = [s for s in console.sent if s != "\x1b"]
            for expected in ("FS0:\r", "ifconfig -s eth0 dhcp\r",
                             "ping 8.8.8.8\r",
                             f"tftp {FAKE_TFTP} netboot.xyz.efi\r",
                             "netboot.xyz.efi\r"):
                self.assertIn(expected, sent)
            self.assertLess(sent.index("FS0:\r"),
                            sent.index("ping 8.8.8.8\r"))
            self.assertLess(sent.index("ping 8.8.8.8\r"),
                            sent.index("netboot.xyz.efi\r"))
            # 拦截 UEFI：启动输出里已有 Press ESC 标记，直接命中，无需发 ESC。
        finally:
            run.stop()
            thread.join(timeout=5)

    def test_efi_shell_auto_detected_from_prompt(self):
        """enter_efi_shell：控制台出现 Shell> 提示符时自动通过。"""
        run, console, ops = _make_run()
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            self.assertTrue(run.confirm("reboot", True))
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "enter_efi_shell")
            console.feed("Shell> ")
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "boot_single_user",
                        timeout=10)
            self.assertTrue(run.confirm("boot_single_user", True))
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "boot_single_user")
            self.assertTrue(run.mark_manual_done("boot_single_user"))
            thread.join(timeout=10)
            self.assertEqual(run.status, "done")
        finally:
            run.stop()
            thread.join(timeout=5)


class TestStopAndConfirm(unittest.TestCase):
    """停止与确认拒绝。"""

    def test_stop_before_reboot_runs_nothing_destructive(self):
        run, console, ops = _make_run()
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            run.stop()
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertEqual(run.status, "stopped")
            self.assertEqual(ops.reboots, [])
            status = {s["id"]: s["status"]
                      for s in run.status_dict()["steps"]}
            self.assertEqual(status["preflight"], "done")
            self.assertEqual(status["create_console"], "done")
            self.assertEqual(status["reboot"], "stopped")
            self.assertEqual(status["intercept_uefi"], "pending")
            self.assertEqual(status["boot_single_user"], "pending")
        finally:
            run.stop()
            thread.join(timeout=5)

    def test_confirm_denied_stops_run_without_reboot(self):
        run, console, ops = _make_run()
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            self.assertTrue(run.confirm("reboot", False))
            thread.join(timeout=10)
            self.assertEqual(run.status, "stopped")
            self.assertEqual(ops.reboots, [])
        finally:
            run.stop()
            thread.join(timeout=5)

    def test_confirm_when_not_awaiting_returns_false(self):
        run, _, _ = _make_run()
        self.assertFalse(run.confirm("reboot", True))
        self.assertFalse(run.mark_manual_done("enter_efi_shell"))

    def test_stop_during_intercept_halts_before_next_step(self):
        """拦截 UEFI 等不到启动输出时停止：不再跑下一步，不再发 ESC。"""
        console = _FakeConsole(_default_script())
        ops = _FakeInstanceOps(console=console, feed_boot=False)
        run, console, ops = _make_run(
            console=console, ops=ops,
            timeouts={**FAST_TIMEOUTS, "intercept": 30})
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            self.assertTrue(run.confirm("reboot", True))
            _wait_until(lambda: run.current_step == "intercept_uefi"
                        and run.status == "running")
            # 等不到启动输出时，拦截步会反复发 ESC 抢窗口。
            _wait_until(lambda: "\x1b" in console.sent)
            sent_before = len(console.sent)
            run.stop()
            thread.join(timeout=10)
            self.assertEqual(run.status, "stopped")
            status = {s["id"]: s["status"]
                      for s in run.status_dict()["steps"]}
            self.assertEqual(status["intercept_uefi"], "stopped")
            self.assertEqual(status["enter_efi_shell"], "pending")
            self.assertEqual(status["download_netboot"], "pending")
            # 停止后不再发任何键。
            self.assertEqual(len(console.sent), sent_before)
        finally:
            run.stop()
            thread.join(timeout=5)


class TestPreflightFailures(unittest.TestCase):
    """前置检查失败：不建控制台、不重启。"""

    def test_no_tftp_node_fails_preflight(self):
        run, console, ops = _make_run(tftp_server=None)
        with patch.dict(os.environ, {}, clear=False), \
                patch("oci.console_rescue.NETBOOT_TFTP_NODES", []):
            os.environ.pop("MBOT_TFTP_NODE", None)
            run.run()
        self.assertEqual(run.status, "failed")
        status = {s["id"]: s["status"]
                  for s in run.status_dict()["steps"]}
        self.assertEqual(status["preflight"], "failed")
        self.assertEqual(status["create_console"], "pending")
        self.assertEqual(run.factory_calls, [])
        self.assertEqual(ops.reboots, [])

    def test_no_boot_volume_fails_preflight(self):
        console = _FakeConsole(_default_script())
        ops = _FakeInstanceOps(console=console, has_boot_volume=False)
        run, console, ops = _make_run(console=console, ops=ops)
        run.run()
        self.assertEqual(run.status, "failed")
        status = {s["id"]: s["status"]
                  for s in run.status_dict()["steps"]}
        self.assertEqual(status["preflight"], "failed")
        self.assertIn("无盘救机", run.status_dict()["steps"][0]["detail"])
        self.assertEqual(run.factory_calls, [])
        self.assertEqual(ops.reboots, [])

    def test_stopped_instance_passes_preflight(self):
        console = _FakeConsole(_default_script())
        ops = _FakeInstanceOps(console=console, state="STOPPED")
        run, console, ops = _make_run(console=console, ops=ops)
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            run.stop()
            thread.join(timeout=10)
            self.assertEqual(run.status, "stopped")
        finally:
            run.stop()
            thread.join(timeout=5)


class TestUnknownArch(unittest.TestCase):
    """架构推断不出：AMD、ARM 启动文件各试一次。"""

    def test_tries_both_files(self):
        script = _default_script()
        # AMD 的执行无回显（模拟下错文件），ARM 的出 netboot 菜单。
        script["netboot.xyz.efi"] = ""
        console = _FakeConsole(script)
        ops = _FakeInstanceOps(console=console, shape="")
        run, console, ops = _make_run(
            console=console, ops=ops,
            timeouts={**FAST_TIMEOUTS, "netboot": 1})
        thread = _run_in_thread(run)
        try:
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "reboot")
            self.assertTrue(run.confirm("reboot", True))
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "enter_efi_shell")
            self.assertTrue(run.mark_manual_done("enter_efi_shell"))
            _wait_until(lambda: run.status == "awaiting_confirm"
                        and run.current_step == "boot_single_user",
                        timeout=15)
            self.assertIn(f"tftp {FAKE_TFTP} netboot.xyz-arm64.efi\r",
                          console.sent)
            self.assertTrue(run.confirm("boot_single_user", True))
            _wait_until(lambda: run.status == "awaiting_manual"
                        and run.current_step == "boot_single_user")
            self.assertTrue(run.mark_manual_done("boot_single_user"))
            thread.join(timeout=10)
            self.assertEqual(run.status, "done")
        finally:
            run.stop()
            thread.join(timeout=5)


# ================= Web API 测试 =================

from fastapi.testclient import TestClient  # noqa: E402

from web import config  # noqa: E402
from web.app import create_app  # noqa: E402
from web.auth import LOGIN_GUARD, SESSIONS, hash_password  # noqa: E402
import web.routes.console_rescue as console_rescue_routes  # noqa: E402

TEST_PASSWORD = "test-console-rescue-password"

FAKE_CONNECTION_STRING = (
    "ssh -o ProxyCommand='ssh -W %h:%p -p 443 "
    "ocid1.instanceconsoleconnection.oc1..testxxxx"
    "@instance-console.ap-singapore-1.oci.oraclecloud.com' "
    "ocid1.instance.oc1..testxxxx")


class ConsoleWebTestCase(unittest.TestCase):
    """API 测试基类：建 app、登录（同 test_web_rescue 模式）。"""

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
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        console_rescue_routes._RUNS.clear()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self._login()

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()
        console_rescue_routes._RUNS.clear()

    def _login(self, username="admin", password=None):
        r = self.client.post("/api/auth/login",
                             json={"username": username,
                                   "password": password or TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r

    def _resolve(self):
        return patch("web.routes.console_rescue.resolve_profile",
                     return_value=(MagicMock(), "ocid1.compartment.oc1..x"))


class TestConsoleOpenApi(ConsoleWebTestCase):
    """POST /api/rescue/console-open。"""

    def test_requires_confirm(self):
        with self._resolve():
            r = self.client.post("/api/rescue/console-open",
                                 json={"instance_id": FAKE_INSTANCE,
                                       "confirm": False})
            self.assertEqual(r.status_code, 400)
            self.assertIn("确认", r.json()["error"])

    def test_ok_returns_terminal_url(self):
        with self._resolve(), \
                patch("web.routes.console_rescue.rescue_create_console",
                      return_value={
                          "id": "ocid1.instanceconsoleconnection.oc1..testxxxx",  # noqa: E501
                          "connection-string": FAKE_CONNECTION_STRING,
                          "lifecycle-state": "ACTIVE"}), \
                patch.object(console_rescue_routes.web_ssh,
                             "_console_private_key_path",
                             return_value="/tmp/fake-rsa"), \
                patch.object(console_rescue_routes.web_ssh, "manager") \
                as mock_manager:
            mock_manager.create_console_session.return_value = "session-abc"
            r = self.client.post("/api/rescue/console-open",
                                 json={"instance_id": FAKE_INSTANCE,
                                       "confirm": True})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["session_id"], "session-abc")
            self.assertTrue(body["terminal_url"].startswith(
                "/terminal?session=session-abc"))
            self.assertIn("console_instance=", body["terminal_url"])

    def _open_with_session_outcome(self, session_outcome):
        """建连接成功、会话按 session_outcome 走：返回
        (response, mock_delete_console)。"""
        import paramiko
        from web.ssh import UnknownHostKeyError
        outcomes = {
            "ok": "session-abc",
            "unknown_host_key": UnknownHostKeyError(
                "203.0.113.10", 443, "SHA256:fakefp", "ssh-rsa"),
            "auth": paramiko.AuthenticationException(),
            "ssh": paramiko.SSHException("boom"),
        }
        outcome = outcomes[session_outcome]
        with self._resolve(), \
                patch("web.routes.console_rescue.rescue_create_console",
                      return_value={
                          "id": "ocid1.instanceconsoleconnection.oc1..testxxxx",  # noqa: E501
                          "connection-string": FAKE_CONNECTION_STRING,
                          "lifecycle-state": "ACTIVE"}), \
                patch("web.routes.console_rescue.rescue_delete_console") \
                as mock_delete, \
                patch.object(console_rescue_routes.web_ssh,
                             "_console_private_key_path",
                             return_value="/tmp/fake-rsa"), \
                patch.object(console_rescue_routes.web_ssh, "manager") \
                as mock_manager:
            if isinstance(outcome, Exception):
                mock_manager.create_console_session.side_effect = outcome
            else:
                mock_manager.create_console_session.return_value = outcome
            r = self.client.post("/api/rescue/console-open",
                                 json={"instance_id": FAKE_INSTANCE,
                                       "confirm": True})
            return r, mock_delete

    def test_host_key_failure_cleans_up_connection(self):
        """会话抛 UnknownHostKeyError → 409，且删掉刚建的 OCI 连接
        （幂等修复：不留孤儿连接，重试不再 502）。"""
        r, mock_delete = self._open_with_session_outcome(
            "unknown_host_key")
        self.assertEqual(r.status_code, 409)
        mock_delete.assert_called_once()
        args, _ = mock_delete.call_args
        self.assertEqual(
            args[1], "ocid1.instanceconsoleconnection.oc1..testxxxx")

    def test_auth_failure_cleans_up_connection(self):
        r, mock_delete = self._open_with_session_outcome("auth")
        self.assertEqual(r.status_code, 401)
        mock_delete.assert_called_once()
        args, _ = mock_delete.call_args
        self.assertEqual(
            args[1], "ocid1.instanceconsoleconnection.oc1..testxxxx")

    def test_ssh_failure_cleans_up_connection(self):
        r, mock_delete = self._open_with_session_outcome("ssh")
        self.assertEqual(r.status_code, 502)
        mock_delete.assert_called_once()
        args, _ = mock_delete.call_args
        self.assertEqual(
            args[1], "ocid1.instanceconsoleconnection.oc1..testxxxx")

    def test_success_does_not_delete_connection(self):
        r, mock_delete = self._open_with_session_outcome("ok")
        self.assertEqual(r.status_code, 200)
        mock_delete.assert_not_called()

    def test_create_console_failure_does_not_delete(self):
        """rescue_create_console 本身抛错 → 还没建好连接，不调删除，
        按原路径返回 502。"""
        from oci.client import OCIError
        with self._resolve(), \
                patch("web.routes.console_rescue.rescue_create_console",
                      side_effect=OCIError("boom")), \
                patch("web.routes.console_rescue.rescue_delete_console") \
                as mock_delete:
            r = self.client.post("/api/rescue/console-open",
                                 json={"instance_id": FAKE_INSTANCE,
                                       "confirm": True})
            self.assertEqual(r.status_code, 502)
            mock_delete.assert_not_called()

    def test_cleanup_failure_does_not_mask_original_error(self):
        """删除本身失败 → 只记日志，原始 409 不变。"""
        import paramiko
        from web.ssh import UnknownHostKeyError
        with self._resolve(), \
                patch("web.routes.console_rescue.rescue_create_console",
                      return_value={
                          "id": "ocid1.instanceconsoleconnection.oc1..testxxxx",  # noqa: E501
                          "connection-string": FAKE_CONNECTION_STRING,
                          "lifecycle-state": "ACTIVE"}), \
                patch("web.routes.console_rescue.rescue_delete_console",
                      side_effect=Exception("delete boom")), \
                patch.object(console_rescue_routes.web_ssh,
                             "_console_private_key_path",
                             return_value="/tmp/fake-rsa"), \
                patch.object(console_rescue_routes.web_ssh, "manager") \
                as mock_manager:
            mock_manager.create_console_session.side_effect = \
                UnknownHostKeyError("203.0.113.10", 443,
                                    "SHA256:fakefp", "ssh-rsa")
            r = self.client.post("/api/rescue/console-open",
                                 json={"instance_id": FAKE_INSTANCE,
                                       "confirm": True})
            self.assertEqual(r.status_code, 409)

    def test_requires_login(self):
        self.client.cookies.clear()
        r = self.client.post("/api/rescue/console-open",
                             json={"instance_id": FAKE_INSTANCE,
                                   "confirm": True})
        self.assertEqual(r.status_code, 401)


class TestConsoleAutoApi(ConsoleWebTestCase):
    """半自动救砖 API：start / status / confirm / manual-done / stop。"""

    def _fake_run_dict(self, run_id="run-1", status="created"):
        return {
            "run_id": run_id,
            "instance_id": FAKE_INSTANCE,
            "status": status,
            "current_step": None,
            "session_id": None,
            "connection_id": None,
            "terminal_url": None,
            "tftp_server": FAKE_TFTP,
            "arch": "amd",
            "netboot_files": ["netboot.xyz.efi"],
            "steps": [],
            "log": [],
            "created_at": "2026-12-10T00:00:00+00:00",
            "updated_at": "2026-12-10T00:00:00+00:00",
        }

    def test_start_returns_run_id(self):
        mock_run = MagicMock()
        mock_run.run_id = "run-1"
        mock_run.creator = "admin"
        mock_run.status = "created"
        mock_run.current_step = None
        mock_run.terminal_url = None
        mock_run.created_at = "2026-12-10T00:00:00+00:00"
        mock_run.updated_at = "2026-12-10T00:00:00+00:00"
        mock_run.status_dict.return_value = self._fake_run_dict()
        with self._resolve(), \
                patch("web.routes.console_rescue.ConsoleRescueRun",
                      return_value=mock_run):
            r = self.client.post("/api/rescue/console-auto/start",
                                 json={"instance_id": FAKE_INSTANCE})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["run_id"], "run-1")
            mock_run.run.assert_called_once()

    def test_status_confirm_manual_stop_flow(self):
        """真轮次（未开始）：status 200；confirm/manual-done 不在门上
        时 409；stop 后状态 stopped。"""
        run, _, _ = _make_run()
        console_rescue_routes._register_run(run)
        r = self.client.get("/api/rescue/console-auto/run-test")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "created")
        r = self.client.post("/api/rescue/console-auto/run-test/confirm",
                             json={"step": "reboot", "confirm": True})
        self.assertEqual(r.status_code, 409)
        r = self.client.post(
            "/api/rescue/console-auto/run-test/manual-done",
            json={"step": "enter_efi_shell"})
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/api/rescue/console-auto/run-test/stop",
                             json={})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "stopped")

    def test_list_and_ownership(self):
        run, _, _ = _make_run()
        console_rescue_routes._register_run(run)
        other_run, _, _ = _make_run()
        other_run.run_id = "run-other"
        other_run.creator = "someone-else"
        console_rescue_routes._register_run(other_run)
        r = self.client.get("/api/rescue/console-auto")
        self.assertEqual(r.status_code, 200)
        ids = [x["run_id"] for x in r.json()["runs"]]
        self.assertIn("run-test", ids)
        self.assertNotIn("run-other", ids)
        r = self.client.get("/api/rescue/console-auto/run-other")
        self.assertEqual(r.status_code, 403)
        r = self.client.get("/api/rescue/console-auto/run-missing")
        self.assertEqual(r.status_code, 404)

    def test_requires_login(self):
        self.client.cookies.clear()
        r = self.client.get("/api/rescue/console-auto")
        self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
