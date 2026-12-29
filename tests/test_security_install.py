#!/usr/bin/env python3
"""安全防护单独安装入口测试（顶层 Web /security-guard + TG 菜单 54）。

覆盖：未确认不执行、端口传递保持当前连接端口、脚本哈希校验失败
报错、done 标记缺失报失败、probe 解析、导航入口存在、TG 菜单项
存在。全部用 mock，不连真机、不碰真实 OCI / Telegram；测试数据
只用占位符（203.0.113.x、ocid1...fake）。

运行：python3 -m unittest tests.test_security_install -v
"""

import asyncio
import hashlib
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.security_install as si  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_INSTANCE = "ocid1.instance.oc1..fake1"
FAKE_HOST = "203.0.113.10"
FAKE_PASSWORD = "fake-password-123"


def probe_text(done=1, failed=0, cron=1, files=1, baselines=1):
    """拼探测命令输出（与 _PROBE_COMMAND 的 KEY=1/0 格式一致）。"""
    lines = [f"file:{remote}={files}"
             for _name, remote, _mode in si.SUPPORT_FILES]
    lines += [f"done={done}", f"failed={failed}", f"cron={cron}"]
    lines += [f"baseline:{name}={baselines}"
              for name in si.BASELINE_FILES]
    return "\n".join(lines) + "\n"


class FakeChannel:
    def __init__(self, exit_code=0):
        self._exit_code = exit_code

    def recv_exit_status(self):
        return self._exit_code

    def close(self):
        pass


class FakeStream:
    def __init__(self, data=b"", exit_code=0):
        self._data = data
        self.channel = FakeChannel(exit_code)

    def read(self, _size=-1):
        data, self._data = self._data, b""
        return data


class FakeSFTPFile:
    def __init__(self, store, path):
        self._store = store
        self._path = path
        self._chunks = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self._store[self._path] = b"".join(self._chunks)
        return False

    def write(self, content):
        self._chunks.append(content)


class FakeSFTP:
    def __init__(self, store):
        self._store = store
        self.chmods = []

    def open(self, path, _mode):
        return FakeSFTPFile(self._store, path)

    def chmod(self, path, mode):
        self.chmods.append((path, mode))

    def close(self):
        pass


class FakeSSHClient:
    """假 paramiko client：记录命令，按命令类型返回预设结果。"""

    def __init__(self, hash_mismatch=False, bash_n_exit=0,
                 script_exit=0, probe=None):
        self.commands = []
        self.uploaded = {}
        self.hash_mismatch = hash_mismatch
        self.bash_n_exit = bash_n_exit
        self.script_exit = script_exit
        self.probe = probe if probe is not None else probe_text()
        self.closed = False

    def open_sftp(self):
        return FakeSFTP(self.uploaded)

    def exec_command(self, command, timeout=None):
        self.commands.append(command)
        exit_code, out = 0, ""
        if command.startswith("sha256sum "):
            path = command.split(" ", 1)[1].strip("'")
            content = self.uploaded.get(path, b"")
            digest = hashlib.sha256(content).hexdigest()
            if self.hash_mismatch:
                digest = "0" * 64
            out = f"{digest}  {path}\n"
        elif command.startswith("bash -n "):
            exit_code = self.bash_n_exit
            out = "syntax error" if exit_code else ""
        elif "/dd_security.sh " in command:
            exit_code = self.script_exit
            out = f"加固脚本输出（密码不应出现：{FAKE_PASSWORD}）\n"
        elif "file:" in command:  # 只读探测命令
            out = self.probe
        return (FakeStream(), FakeStream(out.encode(), exit_code),
                FakeStream())

    def close(self):
        self.closed = True


def run_install(fake_client, port=2222, protected=False,
                bark_payloads=None):
    """patch 掉目标解析 / 连接 / Bark 后跑 install_security_guard。"""
    with patch.object(
            si, "_resolve_target",
            return_value=(FAKE_HOST, port, FAKE_PASSWORD, protected)), \
            patch.object(si, "_connect_ssh",
                         return_value=(fake_client, port)), \
            patch.object(si, "_bark_payloads",
                         return_value=(bark_payloads or [], "fake-bark",
                                       "fake-mbark")):
        return si.install_security_guard(FAKE_INSTANCE, "DEFAULT",
                                         "ap-singapore-1")


class TestProbeParse(unittest.TestCase):
    def test_all_present_installed(self):
        checks = si.parse_probe_output(probe_text())
        self.assertTrue(checks["installed"])
        self.assertTrue(checks["done_marker"])
        self.assertTrue(checks["cron_vps_security_guard"])
        self.assertTrue(all(checks["guard_files"].values()))
        self.assertTrue(all(checks["baselines"].values()))

    def test_empty_output_not_installed(self):
        checks = si.parse_probe_output("")
        self.assertFalse(checks["installed"])
        self.assertFalse(checks["done_marker"])

    def test_missing_cron_not_installed(self):
        checks = si.parse_probe_output(probe_text(cron=0))
        self.assertFalse(checks["installed"])
        self.assertTrue(checks["done_marker"])


class TestInstallGuard(unittest.TestCase):
    def test_success_keeps_current_port_and_checks(self):
        fake = FakeSSHClient()
        result = run_install(fake, port=2222)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ssh_port"], 2222)
        self.assertTrue(result["checks"]["installed"])
        # 关键：dd_security.sh 第 1 参数是当前连接端口 2222，
        # 不是公开默认端口（否则会把机器 SSH 端口改掉）。
        script_cmds = [c for c in fake.commands
                       if "/dd_security.sh " in c]
        self.assertEqual(len(script_cmds), 1)
        self.assertTrue(script_cmds[0].endswith(" 2222"),
                        script_cmds[0])
        # 基线刷新：删四基线 + persist_sig，再跑一轮 guard。
        rm_cmds = [c for c in fake.commands
                   if c.startswith("rm -f /root/.security_baseline/")]
        self.assertEqual(len(rm_cmds), 1)
        for name in si.BASELINE_FILES:
            self.assertIn(name, rm_cmds[0])
        self.assertIn("persist_sig", rm_cmds[0])
        self.assertIn("/usr/local/bin/vps_security_guard.sh",
                      fake.commands)
        # 密码绝不进日志回报。
        self.assertNotIn(FAKE_PASSWORD, result["log_tail"])
        self.assertTrue(fake.closed)

    def test_hash_mismatch_refuses_to_run(self):
        fake = FakeSSHClient(hash_mismatch=True)
        with self.assertRaises(si.SecurityInstallError) as ctx:
            run_install(fake)
        self.assertIn("哈希校验失败", str(ctx.exception))
        self.assertFalse(any("/dd_security.sh " in c
                             for c in fake.commands))

    def test_bash_n_failure_refuses_to_run(self):
        fake = FakeSSHClient(bash_n_exit=2)
        with self.assertRaises(si.SecurityInstallError) as ctx:
            run_install(fake)
        self.assertIn("bash -n", str(ctx.exception))
        self.assertFalse(any("/dd_security.sh " in c
                             for c in fake.commands))

    def test_script_nonzero_exit_fails(self):
        fake = FakeSSHClient(script_exit=1)
        with self.assertRaises(si.SecurityInstallError) as ctx:
            run_install(fake)
        self.assertIn("执行失败", str(ctx.exception))
        self.assertNotIn(FAKE_PASSWORD, ctx.exception.log_tail)

    def test_missing_done_marker_fails(self):
        fake = FakeSSHClient(probe=probe_text(done=0))
        with self.assertRaises(si.SecurityInstallError) as ctx:
            run_install(fake)
        self.assertIn("done", str(ctx.exception))
        self.assertFalse(ctx.exception.checks["done_marker"])

    def test_missing_cron_fails(self):
        fake = FakeSSHClient(probe=probe_text(cron=0))
        with self.assertRaises(si.SecurityInstallError) as ctx:
            run_install(fake)
        self.assertIn("crontab", str(ctx.exception))

    def test_bark_files_uploaded_600(self):
        fake = FakeSSHClient()
        bark = [(".traffic_guard_bark", "/root/.traffic_guard_bark",
                 0o600, b"BARK_KEY=fake-bark\n"),
                (".bark_enc_key", "/root/.bark_enc_key",
                 0o600, b"fake-bark\n")]
        result = run_install(fake, bark_payloads=bark)
        self.assertTrue(result["checks"]["bark_configured"])
        install_cmds = [c for c in fake.commands
                        if c.startswith("install -m")]
        self.assertEqual(len(install_cmds), 1)
        self.assertIn("install -m 600", install_cmds[0])
        self.assertIn("/root/.traffic_guard_bark", install_cmds[0])
        self.assertNotIn("fake-bark", result["log_tail"])


class TestConnectPortOrder(unittest.TestCase):
    """_connect_ssh 端口顺序：记录 → 公开默认 → 22；密钥问题不重试。"""

    def _fake_paramiko(self, behaviours):
        """behaviours：port -> 异常实例或 None（成功）。"""
        tried = []

        class _Client:
            def load_host_keys(self, _path):
                pass

            def set_missing_host_key_policy(self, _policy):
                pass

            def connect(self, hostname=None, port=None, **_kwargs):
                tried.append(port)
                exc = behaviours.get(port)
                if exc is not None:
                    raise exc

            def close(self):
                pass

        return _Client, tried

    def test_recorded_port_first(self):
        client_cls, tried = self._fake_paramiko({})
        with patch.object(si.paramiko, "SSHClient", client_cls), patch.object(si, "_guard_pkey", return_value=None):
            _client, port = si._connect_ssh(
                FAKE_HOST, 2222, FAKE_PASSWORD)
        self.assertEqual(tried, [2222])
        self.assertEqual(port, 2222)

    def test_fallback_order_default_then_22(self):
        client_cls, tried = self._fake_paramiko(
            {16789: OSError("refused")})
        with patch.object(si.paramiko, "SSHClient", client_cls), patch.object(si, "_guard_pkey", return_value=None):
            _client, port = si._connect_ssh(
                FAKE_HOST, None, FAKE_PASSWORD)
        self.assertEqual(tried, [16789, 22])
        self.assertEqual(port, 22)

    def test_guard_key_tried_first(self):
        seen = []
        class _Client:
            def load_host_keys(self, _p): pass
            def set_missing_host_key_policy(self, _p): pass
            def connect(self, hostname=None, port=None, **kw):
                seen.append(kw)
            def close(self): pass
        sentinel = object()
        with patch.object(si.paramiko, "SSHClient", _Client), \
                patch.object(si, "_guard_pkey", return_value=sentinel):
            si._connect_ssh(FAKE_HOST, 2222, FAKE_PASSWORD)
        self.assertEqual(len(seen), 1)
        self.assertIs(seen[0].get("pkey"), sentinel)
        self.assertNotIn("password", seen[0])

    def test_unknown_host_key_no_retry(self):
        from web.ssh import UnknownHostKeyError
        client_cls, tried = self._fake_paramiko(
            {2222: UnknownHostKeyError(FAKE_HOST, 2222,
                                       "SHA256:fake", "ssh-ed25519")})
        with patch.object(si.paramiko, "SSHClient", client_cls), patch.object(si, "_guard_pkey", return_value=None):
            with self.assertRaises(si.SecurityInstallError) as ctx:
                si._connect_ssh(FAKE_HOST, 2222, FAKE_PASSWORD)
        self.assertEqual(tried, [2222])  # 不换端口重试
        self.assertIn("主机密钥未知", str(ctx.exception))


class TestPreview(unittest.TestCase):
    def test_protected_preview_warns_without_password(self):
        with patch.object(
                si, "_resolve_target",
                return_value=(FAKE_HOST, 2222, FAKE_PASSWORD, True)):
            preview = si.preview_security_install(FAKE_INSTANCE)
        self.assertTrue(preview["protected"])
        self.assertTrue(preview["has_password"])
        self.assertEqual(preview["ports_to_try"][0], 2222)
        self.assertTrue(any("受保护" in w
                            for w in preview["warnings"]))
        self.assertNotIn(FAKE_PASSWORD, str(preview))


class TestWebRoutes(unittest.TestCase):
    """Web API：未确认不执行、确认才执行、状态探测、未登录 401。"""

    def _client(self, authenticated=True):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from web.deps import get_current_user
        from web.routes import security_guard as sg_routes

        app = FastAPI()
        app.include_router(sg_routes.router)
        if authenticated:
            app.dependency_overrides[get_current_user] = (
                lambda: "admin")
        return TestClient(app, raise_server_exceptions=False), sg_routes

    def test_unconfirmed_returns_preview_without_installing(self):
        client, sg_routes = self._client()
        preview = {"host": FAKE_HOST, "protected": True,
                   "ports_to_try": [2222], "files": [], "warnings": []}
        with patch.object(sg_routes, "preview_security_install",
                          return_value=preview) as mock_preview, \
                patch.object(sg_routes, "install_security_guard") \
                as mock_install:
            resp = client.post("/api/security-guard/install", json={
                "instance_id": FAKE_INSTANCE, "profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["needs_confirm"])
        self.assertTrue(data["preview"]["protected"])
        mock_preview.assert_called_once()
        mock_install.assert_not_called()

    def test_confirmed_installs_and_returns_log(self):
        client, sg_routes = self._client()
        result = {"ok": True, "host": FAKE_HOST, "ssh_port": 2222,
                  "protected": False, "log_tail": "done",
                  "checks": {"installed": True}}
        with patch.object(sg_routes, "install_security_guard",
                          return_value=result) as mock_install:
            resp = client.post("/api/security-guard/install", json={
                "instance_id": FAKE_INSTANCE, "profile": "DEFAULT",
                "region": "ap-singapore-1", "confirmed": True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["log_tail"], "done")
        mock_install.assert_called_once_with(
            FAKE_INSTANCE, profile="DEFAULT", region="ap-singapore-1")

    def test_install_failure_returns_502_with_log(self):
        client, sg_routes = self._client()
        error = si.SecurityInstallError("装失败", log_tail="tail",
                                        checks={"done_marker": False})
        with patch.object(sg_routes, "install_security_guard",
                          side_effect=error):
            resp = client.post("/api/security-guard/install", json={
                "instance_id": FAKE_INSTANCE, "confirmed": True})
        self.assertEqual(resp.status_code, 502)
        self.assertFalse(resp.json()["ok"])
        self.assertEqual(resp.json()["log_tail"], "tail")

    def test_status_probe(self):
        client, sg_routes = self._client()
        status = {"ok": True, "installed": True, "host": FAKE_HOST,
                  "ssh_port": 2222, "protected": False,
                  "checks": {"installed": True}}
        with patch.object(sg_routes, "probe_security_status",
                          return_value=status):
            resp = client.get("/api/security-guard/status", params={
                "instance_id": FAKE_INSTANCE, "profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["installed"])

    def test_missing_instance_id_400_and_unauth_401(self):
        client, _routes = self._client()
        resp = client.post("/api/security-guard/install",
                           json={"confirmed": True})
        self.assertEqual(resp.status_code, 400)
        anon, _routes = self._client(authenticated=False)
        resp = anon.get("/api/security-guard/status",
                        params={"instance_id": FAKE_INSTANCE})
        self.assertEqual(resp.status_code, 401)


class TestNavAndPage(unittest.TestCase):
    """顶层导航入口 + 页面路由 + i18n 键齐全。"""

    def _read(self, relpath):
        with open(os.path.join(ROOT, relpath), encoding="utf-8") as fh:
            return fh.read()

    def test_nav_entry_next_to_firewall(self):
        base = self._read("web/templates/base.html")
        self.assertIn('href="/security-guard"', base)
        self.assertIn('data-i18n="nav.security_guard"', base)
        self.assertLess(base.index('href="/firewall"'),
                        base.index('href="/security-guard"'))

    def test_page_route_and_template(self):
        from web.routes import pages
        paths = [route.path for route in pages.router.routes]
        self.assertIn("/security-guard", paths)
        template = self._read("web/templates/security_guard.html")
        self.assertIn("sg-instance-select", template)
        self.assertIn("security_guard.js", template)

    def test_web_i18n_keys_bilingual(self):
        i18n = self._read("web/static/js/i18n.js")
        for key in ("nav.security_guard", "security_guard.title",
                    "security_guard.install", "security_guard.probe",
                    "security_guard.confirm_title"):
            self.assertIn(f'"{key}"', i18n)
        self.assertIn('"nav.security_guard": { zh: "实例安全守护", '
                      'en: "Security Guard" }', i18n)


# ---------------- Telegram 菜单 54 ----------------

TEST_USER_ID = 123
FAKE_RUNNING = [
    {"id": FAKE_INSTANCE, "display-name": "ARM_test",
     "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
     "public-ip": FAKE_HOST},
    {"id": "ocid1.instance.oc1..fake2", "display-name": "e2-test",
     "shape": "VM.Standard.E2.1.Micro", "lifecycle-state": "STOPPED",
     "public-ip": None},
]


def make_update(callback_data=None):
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = 456
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message = MagicMock()
        query.message.message_id = 777
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    context.bot.edit_message_text = AsyncMock()
    return context


def reply_texts(update):
    return [call.args[0] for call
            in update.effective_message.reply_text.call_args_list]


def reply_callbacks(update, index=-1):
    calls = update.effective_message.reply_text.call_args_list
    markup = calls[index].kwargs.get("reply_markup")
    if markup is None:
        return []
    return [btn.callback_data for row in markup.inline_keyboard
            for btn in row]


class TestTelegramMenu(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from tgbot import config as bot_config
        patcher = patch.object(bot_config, "ALLOWED_USER_IDS",
                               {TEST_USER_ID})
        patcher.start()
        self.addCleanup(patcher.stop)
        import tgbot.handlers_extra as he
        self.he = he

    def test_menu_item_54_and_dispatch_and_i18n(self):
        from tgbot import i18n as bot_i18n
        from tgbot.keyboards import ORACLE_MENU_ITEMS
        items = dict(ORACLE_MENU_ITEMS)
        self.assertEqual(items["security_guard"], "54. 安全防护")
        self.assertIs(self.he._DISPATCH["security_guard"],
                      self.he.handle_security_guard)
        self.assertEqual(bot_i18n.menu_item_label("security_guard", "zh"),
                         "54. 安全防护")
        self.assertEqual(bot_i18n.menu_item_label("security_guard", "en"),
                         "54. Security Guard")

    async def test_handle_lists_running_only(self):
        update = make_update()
        context = make_context()
        with patch.object(self.he, "list_instances",
                          return_value=FAKE_RUNNING):
            await self.he.handle_security_guard(update, context)
        self.assertIn("sg:inst:0", reply_callbacks(update))
        self.assertEqual(len(context.user_data["sg_instances"]), 1)

    async def test_pick_shows_confirm_without_installing(self):
        update = make_update(callback_data="sg:inst:0")
        context = make_context()
        context.user_data["sg_instances"] = FAKE_RUNNING[:1]
        with patch.object(self.he, "install_security_guard") as mock, \
                patch.object(self.he, "is_protected_dd_target",
                             return_value=True):
            await self.he.security_guard_callback(update, context)
        mock.assert_not_called()  # 二次确认前绝不执行
        self.assertIn("受保护实例", reply_texts(update)[0])
        self.assertIn("sg:go:0", reply_callbacks(update))
        self.assertEqual(context.user_data["pending_sg"]["instance_id"],
                         FAKE_INSTANCE)

    async def test_go_installs_and_reports(self):
        update = make_update(callback_data="sg:go:0")
        context = make_context()
        context.user_data["pending_sg"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "ARM_test",
            "profile": "DEFAULT", "region": "ap-singapore-1"}
        result = {"ok": True, "host": FAKE_HOST, "ssh_port": 2222,
                  "protected": False, "log_tail": "ok-log",
                  "checks": {"done_marker": True,
                             "cron_vps_security_guard": True,
                             "guard_files": {"/x": True},
                             "baselines": {"crontab.txt": True}}}
        with patch.object(self.he, "install_security_guard",
                          return_value=result) as mock:
            await self.he.security_guard_callback(update, context)
        mock.assert_called_once_with(
            FAKE_INSTANCE, profile="DEFAULT", region="ap-singapore-1")
        # 同一回调第二次回复走 bot.send_message（menu_tracker 规则）。
        texts = reply_texts(update) + [
            call.kwargs.get("text", "")
            for call in context.bot.send_message.call_args_list]
        self.assertTrue(any("安装完成" in text for text in texts))
        self.assertNotIn("pending_sg", context.user_data)

    async def test_go_without_pending_does_not_install(self):
        update = make_update(callback_data="sg:go:0")
        context = make_context()
        with patch.object(self.he, "install_security_guard") as mock:
            await self.he.security_guard_callback(update, context)
        mock.assert_not_called()
        self.assertIn("过期", reply_texts(update)[0])


if __name__ == "__main__":
    unittest.main()
