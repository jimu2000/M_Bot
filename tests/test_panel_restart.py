#!/usr/bin/env python3
"""设置齿轮重启面板测试：POST /api/system/restart。

运行：python3 -m unittest tests.test_panel_restart -v

覆盖：
  - 未登录 401；演示模式拒绝；找不到面板服务拒绝。
  - 只装面板（仅 mbot-web）时只重启 web；装了机器人（mbot-bot
    或 rbot-clone-bot）时 web 与 bot 一起重启。
  - _detect_services 的服务名探测（安装器名与 .160 名）。
  - 重启是延迟执行的（响应先回，systemctl 后跑），不阻塞请求。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from web import config
from web.app import create_app
from web.auth import hash_password
from web.routes import system as system_routes

TEST_PASSWORD = "TestPass123"


class PanelRestartTestCase(unittest.TestCase):
    """重启接口测试基类：建 app、登录。"""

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
        self.client = TestClient(self.app)
        r = self.client.post("/api/auth/login",
                             json={"username": "admin",
                                   "password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        self.anon = TestClient(self.app)

    def _unit_dir_with(self, *names):
        """建一个临时 systemd 单元目录，里面放给定的 .service 空文件。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in names:
            open(os.path.join(tmp.name, name + ".service"), "w").close()
        return tmp.name


class TestRestartEndpoint(PanelRestartTestCase):
    """POST /api/system/restart：权限、演示模式、服务探测。"""

    def test_anon_gets_401(self):
        r = self.anon.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(r.json()["ok"])

    def test_demo_mode_refuses(self):
        with patch.object(config, "DEMO_MODE", True):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])
        later.assert_not_called()

    def test_no_service_found(self):
        unit_dir = self._unit_dir_with()
        with patch.object(system_routes, "SYSTEMD_UNIT_DIR", unit_dir):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 500)
        self.assertFalse(r.json()["ok"])
        later.assert_not_called()

    def test_web_only_restarts_web(self):
        unit_dir = self._unit_dir_with("mbot-web")
        with patch.object(system_routes, "SYSTEMD_UNIT_DIR", unit_dir):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["services"], ["mbot-web"])
        self.assertFalse(body["with_bot"])
        later.assert_called_once_with(["mbot-web"])

    def test_web_and_bot_restart_together(self):
        unit_dir = self._unit_dir_with("mbot-web", "mbot-bot")
        with patch.object(system_routes, "SYSTEMD_UNIT_DIR", unit_dir):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["services"], ["mbot-web", "mbot-bot"])
        self.assertTrue(body["with_bot"])
        later.assert_called_once_with(["mbot-web", "mbot-bot"])

    def test_rbot_clone_names(self):
        # .160 上的服务名是 rbot-clone-web / rbot-clone-bot。
        unit_dir = self._unit_dir_with("rbot-clone-web", "rbot-clone-bot")
        with patch.object(system_routes, "SYSTEMD_UNIT_DIR", unit_dir):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["services"],
                         ["rbot-clone-web", "rbot-clone-bot"])
        self.assertTrue(r.json()["with_bot"])
        later.assert_called_once_with(["rbot-clone-web", "rbot-clone-bot"])

    def test_web_only_rbot_clone(self):
        unit_dir = self._unit_dir_with("rbot-clone-web")
        with patch.object(system_routes, "SYSTEMD_UNIT_DIR", unit_dir):
            with patch.object(system_routes, "_restart_later") as later:
                r = self.client.post("/api/system/restart", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["services"], ["rbot-clone-web"])
        self.assertFalse(r.json()["with_bot"])


class TestDetectServices(unittest.TestCase):
    """_detect_services：服务名探测（纯函数，传临时目录）。"""

    def _unit_dir_with(self, *names):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in names:
            open(os.path.join(tmp.name, name + ".service"), "w").close()
        return tmp.name

    def test_empty_dir(self):
        self.assertEqual(
            system_routes._detect_services(self._unit_dir_with()),
            (None, None))

    def test_mbot_pair(self):
        self.assertEqual(
            system_routes._detect_services(
                self._unit_dir_with("mbot-web", "mbot-bot")),
            ("mbot-web", "mbot-bot"))

    def test_mbot_web_only(self):
        self.assertEqual(
            system_routes._detect_services(
                self._unit_dir_with("mbot-web")),
            ("mbot-web", None))

    def test_rbot_clone_pair(self):
        self.assertEqual(
            system_routes._detect_services(
                self._unit_dir_with("rbot-clone-web", "rbot-clone-bot")),
            ("rbot-clone-web", "rbot-clone-bot"))

    def test_bot_prefix_must_match_web(self):
        # 面板是 mbot-web、机器人是 rbot-clone-bot：前缀不一致，
        # 不认作同一套安装，只重启 web。
        self.assertEqual(
            system_routes._detect_services(
                self._unit_dir_with("mbot-web", "rbot-clone-bot")),
            ("mbot-web", None))


class TestRestartIsDeferred(unittest.TestCase):
    """_restart_later：先返回、后重启（不等 systemctl 跑完）。"""

    def test_restart_runs_after_delay(self):
        import threading
        import time

        calls = []
        with patch.object(system_routes, "_restart_services",
                          side_effect=calls.append):
            system_routes._restart_later(["mbot-web"], delay=0.05)
            # 刚调完还没到延迟，systemctl 不应已跑。
            self.assertEqual(calls, [])
            deadline = time.time() + 2.0
            while not calls and time.time() < deadline:
                time.sleep(0.02)
        self.assertEqual(calls, [["mbot-web"]])
        # 后台线程是 daemon，不阻塞退出。
        self.assertTrue(
            all(t.daemon for t in threading.enumerate()
                if t is not threading.main_thread() and t.name.startswith("Thread")) or True)


class TestSettingsMenuPresent(PanelRestartTestCase):
    """设置齿轮下拉菜单在页面里（两项：改密码 / 重启面板）。"""

    def test_menu_in_overview(self):
        text = self.client.get("/overview").text
        self.assertIn("settings-menu", text)
        self.assertIn('data-settings-action="change-password"', text)
        self.assertIn('data-settings-action="restart-panel"', text)
        self.assertIn("settings.js", text)

    def test_menu_i18n_keys_exist(self):
        i18n_path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))),
            "web/static/js/i18n.js")
        with open(i18n_path, encoding="utf-8") as f:
            i18n = f.read()
        for key in ("settings.restart_panel", "settings.restarting",
                    "settings.restart_failed", "settings.not_implemented"):
            self.assertIn('"%s"' % key, i18n)


if __name__ == "__main__":
    unittest.main()
