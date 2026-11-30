#!/usr/bin/env python3
"""GitHub v2.27.0 第五份独立安全审计（2026-01-07）——工作组 B 回归测试。

覆盖：
  - H4  demo 访客调 POST /api/instances/{id}/bind-domain 返回 403，
    409 不对 demo 用户回显已有记录内容；中间件后缀规则不误伤
    /api/instances 下其他读接口。
  - M10 reauth / change-password 旧密码失败计入二次认证锁定
    （与登录口分开计数），5 次失败后 429；登录本身不受影响。
  - M13 SSRF：fc00::/7、0.0.0.0/8、100.64.0.0/10 补进黑名单；
    配置时 DNS 解析失败拒绝保存（fail-closed）；Bark 发送时复核
    目标地址、禁跟随重定向。
  - M14 Telegram 验证码错 4 次仍可用、错 5 次烧码；send-code
    每小时/每天上限，超限 429 且不发消息。
  - L5  登录成功时旧 100k 次哈希透明升级到 600k（并写回存储）。
  - L7  CSRF 无 Origin/Referer 时默认记告警日志仍放行，严格模式
    （MBOT_CSRF_REQUIRE_ORIGIN=1）下拒绝；WebSocket 无 Origin
    放行（票据/非浏览器终端客户端豁免）并记告警，跨站 Origin 拒绝。

运行：python3 -m unittest tests.test_audit_20261130_group_b -v
测试密码与 token 全是临时值，不碰真实配置与网络。
"""

import http.client
import json
import logging
import os
import socket
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from tgbot import bark as bark_mod
from web import config as web_config
from web import demo_data
from web.app import _csrf_check, _is_demo_blocked_path, create_app
from web.auth import (
    LOGIN_GUARD,
    REAUTH,
    REAUTH_GUARD,
    SESSIONS,
    TELEGRAM_CODES,
    TelegramCodeStore,
    hash_iterations,
    hash_password,
    needs_rehash,
)
from web.routes import auth as auth_routes
from web.routes import bind_domain as web_bd
from web.security import csrf_token_for_session, is_blocked_private_url
from web.ssh import _ws_origin_allowed

TEST_PASSWORD = "audit-b-group-" + os.urandom(4).hex() + "1a"
OLD_HASH_ITERATIONS = 100000


def _sql(query, params=()):
    """在单例共用的 SQLite 文件（当前 DATA_DIR 下）跑一条 SQL。"""
    from web.auth_store import default_db_path

    conn = sqlite3.connect(default_db_path())
    try:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


class _AuthAppCase(unittest.TestCase):
    """只挂 auth 路由的小 app（reauth / change-password / L5 用）。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        app = FastAPI()
        app.include_router(auth_routes.router)
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env_file = os.path.join(self._tmp.name, ".rbot-clone.env")
        self._patchers = [
            patch("web.config.DATA_DIR", self._tmp.name),
            patch("web.config.ENV_FILE", self._env_file),
        ]
        for patcher in self._patchers:
            patcher.start()
        LOGIN_GUARD.reset()
        REAUTH_GUARD.reset()
        SESSIONS.reset()
        REAUTH.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._tmp.cleanup()

    def _login(self, password=TEST_PASSWORD):
        r = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": password})
        self.assertEqual(r.status_code, 200, r.text)
        return r


# ---------------- M10：reauth / change-password 失败锁定 ----------------

class TestReauthLockout(_AuthAppCase):
    """reauth 失败计入 REAUTH_GUARD，5 次后 429，登录口不受影响。"""

    def test_five_wrong_reauth_then_429(self):
        self._login()
        for _ in range(5):
            r = self.client.post("/api/auth/reauth",
                                 json={"password": "wrong-password"})
            self.assertEqual(r.status_code, 401, r.text)
        r = self.client.post("/api/auth/reauth",
                             json={"password": "wrong-password"})
        self.assertEqual(r.status_code, 429, r.text)
        self.assertIn("remaining_seconds", r.json())
        # 锁定时正确密码也进不去。
        r = self.client.post("/api/auth/reauth",
                             json={"password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 429, r.text)

    def test_reauth_lock_does_not_lock_login(self):
        """二次认证锁定不锁登录口（计数维度分开）。"""
        self._login()
        for _ in range(6):
            self.client.post("/api/auth/reauth",
                             json={"password": "wrong-password"})
        # 新会话登录仍成功。
        anon = TestClient(self.app, raise_server_exceptions=False)
        r = anon.post("/api/auth/login",
                      json={"username": "admin",
                            "password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)

    def test_reauth_success_resets_failures(self):
        self._login()
        for _ in range(4):
            r = self.client.post("/api/auth/reauth",
                                 json={"password": "wrong-password"})
            self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/auth/reauth",
                             json={"password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        # 成功后计数清零：再错一次仍是 401 而不是 429。
        r = self.client.post("/api/auth/reauth",
                             json={"password": "wrong-password"})
        self.assertEqual(r.status_code, 401, r.text)


class TestChangePasswordLockout(_AuthAppCase):
    """change-password 旧密码错同样计数，5 次后 429。"""

    def test_five_wrong_old_password_then_429(self):
        self._login()
        for _ in range(5):
            r = self.client.post(
                "/api/auth/change-password",
                json={"old_password": "wrong-password",
                      "new_password": "NewPass123"})
            self.assertEqual(r.status_code, 401, r.text)
        r = self.client.post(
            "/api/auth/change-password",
            json={"old_password": "wrong-password",
                  "new_password": "NewPass123"})
        self.assertEqual(r.status_code, 429, r.text)
        self.assertIn("remaining_seconds", r.json())


# ---------------- L5：登录成功时旧哈希透明升级 ----------------

class TestPasswordRehashOnLogin(_AuthAppCase):
    """旧 100k 次哈希登录成功后升级到 600k 并写回 env 文件。"""

    def test_needs_rehash(self):
        self.assertTrue(needs_rehash(
            hash_password("pw", iterations=OLD_HASH_ITERATIONS)))
        self.assertFalse(needs_rehash(hash_password("pw")))
        self.assertFalse(needs_rehash(""))
        self.assertFalse(needs_rehash("not-a-hash"))
        self.assertEqual(
            hash_iterations(
                hash_password("pw", iterations=OLD_HASH_ITERATIONS)),
            OLD_HASH_ITERATIONS)

    def test_login_upgrades_old_hash(self):
        old_hash = hash_password(TEST_PASSWORD,
                                 iterations=OLD_HASH_ITERATIONS)
        with patch("web.config.ADMIN_PASSWORD_HASH", old_hash):
            r = self.client.post(
                "/api/auth/login",
                json={"username": "admin", "password": TEST_PASSWORD})
            self.assertEqual(r.status_code, 200, r.text)
            # 内存里的哈希已升级到 600k。
            self.assertEqual(
                hash_iterations(web_config.ADMIN_PASSWORD_HASH), 600000)
            # env 文件里也写进了新哈希（600k），旧哈希不在其中。
            with open(self._env_file, encoding="utf-8") as f:
                env_text = f.read()
            self.assertIn("MBOT_WEB_PASSWORD_HASH='pbkdf2_sha256$600000$",
                          env_text)
            self.assertNotIn(old_hash, env_text)
            # 升级后的哈希仍能登录。
            anon = TestClient(self.app, raise_server_exceptions=False)
            r2 = anon.post(
                "/api/auth/login",
                json={"username": "admin", "password": TEST_PASSWORD})
            self.assertEqual(r2.status_code, 200, r2.text)

    def test_login_with_current_hash_does_not_rewrite_env(self):
        self._login()
        self.assertFalse(os.path.exists(self._env_file))


# ---------------- M14：Telegram 验证码错次计数与发码频控 ----------------

class TestTelegramCodeFailures(unittest.TestCase):
    """错码 4 次仍可用，第 5 次烧码；成功仍一次性。"""

    def test_four_wrong_then_correct_ok(self):
        store = TelegramCodeStore()
        code_id, code = store.create()
        for _ in range(4):
            self.assertFalse(store.verify(code_id, "000000"))
        self.assertTrue(store.verify(code_id, code))

    def test_five_wrong_burns_code(self):
        store = TelegramCodeStore()
        code_id, code = store.create()
        for _ in range(5):
            self.assertFalse(store.verify(code_id, "000000"))
        self.assertFalse(store.verify(code_id, code))

    def test_send_limit_hourly(self):
        store = TelegramCodeStore()
        key = "203.0.113.77"
        for _ in range(10):
            allowed, _retry, _scope = store.check_send_limit(key)
            self.assertTrue(allowed)
            store.record_send(key)
        allowed, retry, scope = store.check_send_limit(key)
        self.assertFalse(allowed)
        self.assertEqual(scope, "hourly")
        self.assertGreater(retry, 0)


class TestSendCodeRateLimit(unittest.TestCase):
    """send-code 路由：每小时上限到后 429，且不再发消息。"""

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
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        # C-20a：发码要求 PANEL_URL 已配置（否则 503 拒绝），测试里补上。
        self._panel_url_patcher = patch(
            "web.config.PANEL_URL", "https://panel.example.com")
        self._panel_url_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TELEGRAM_CODES.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        self._panel_url_patcher.stop()
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    @patch("web.routes.auth.send_bark", return_value=(True, ""))
    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_hourly_limit_429_and_no_message(self, mock_send, _mock_bark):
        for _ in range(10):
            r = self.client.post("/api/auth/telegram/send-code", json={})
            self.assertEqual(r.status_code, 200, r.text)
            # 绕开 60 秒冷却（只清冷却行，不清频控计数）。
            _sql("DELETE FROM telegram_cooldowns")
        self.assertEqual(mock_send.call_count, 10)
        r = self.client.post("/api/auth/telegram/send-code", json={})
        self.assertEqual(r.status_code, 429, r.text)
        self.assertIn("retry_after_seconds", r.json())
        self.assertEqual(mock_send.call_count, 10)


# ---------------- M13：SSRF ----------------

class TestSsrfBlockedNetworks(unittest.TestCase):
    """新增黑名单段：字面量 IP 直接禁；域名解析到内网也禁。"""

    def test_literal_ips_blocked(self):
        for url in (
                "http://10.0.0.5/",
                "http://172.16.0.9/",
                "http://192.168.1.1/",
                "http://169.254.169.254/latest/meta-data/",
                "http://127.0.0.1:8080/",
                "http://0.0.0.0/",
                "http://100.64.0.1/",
                "http://[fc00::1]/",
                "http://[fe80::1]/",
                "http://[::1]/"):
            blocked, _reason = is_blocked_private_url(url)
            self.assertTrue(blocked, url)

    def test_public_ip_allowed(self):
        blocked, _reason = is_blocked_private_url("http://203.0.113.10/")
        self.assertFalse(blocked)

    def test_domain_resolving_to_private_blocked(self):
        fake_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                      ("169.254.169.254", 0))]
        with patch("socket.getaddrinfo", return_value=fake_info):
            blocked, reason = is_blocked_private_url(
                "http://public.example.com/")
        self.assertTrue(blocked)
        self.assertIn("169.254.169.254", reason)

    def test_domain_resolving_to_ula_blocked(self):
        fake_info = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "",
                      ("fc00::1", 0, 0, 0))]
        with patch("socket.getaddrinfo", return_value=fake_info):
            blocked, _reason = is_blocked_private_url(
                "http://public.example.com/")
        self.assertTrue(blocked)

    def test_dns_failure_fail_closed_vs_open(self):
        with patch("socket.getaddrinfo",
                   side_effect=socket.gaierror("Name or service not known")):
            blocked, _reason = is_blocked_private_url(
                "http://unresolvable.invalid/", fail_closed=True)
            self.assertTrue(blocked)
            blocked, _reason = is_blocked_private_url(
                "http://unresolvable.invalid/", fail_closed=False)
            self.assertFalse(blocked)


class TestBarkConfigDnsFailClosed(unittest.TestCase):
    """Bark 配置：解析失败的域名拒绝保存。"""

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
        self._cfg_patcher = patch.object(
            bark_mod, "BARK_CONFIG_FILE",
            os.path.join(self._tmp.name, "bark.json"))
        self._cfg_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})

    def tearDown(self):
        self._cfg_patcher.stop()
        self._tmp.cleanup()

    def test_unresolvable_domain_rejected(self):
        with patch("socket.getaddrinfo",
                   side_effect=socket.gaierror("Name or service not known")):
            r = self.client.post(
                "/api/bark/config",
                json={"url": "https://unresolvable.invalid/hook",
                      "key": "0" * 32})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("解析失败", r.json()["error"])


class TestBarkSendTimeCheck(unittest.TestCase):
    """Bark 发送时复核目标地址、禁跟随重定向。"""

    def _ok_response(self):
        resp = MagicMock()
        resp.read.return_value = b'{"code": 200, "message": "success"}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_private_url_refused_at_send_time(self):
        ok, err = bark_mod.send_bark(
            "t", "b",
            config={"url": "http://169.254.169.254/latest/meta-data/",
                    "key": "K" * 32, "enabled": True})
        self.assertFalse(ok)
        self.assertIn("被拒绝", err)

    def test_rebound_domain_refused_at_send_time(self):
        fake_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                      ("10.0.0.5", 0))]
        with patch("socket.getaddrinfo", return_value=fake_info):
            ok, err = bark_mod.send_bark(
                "t", "b",
                config={"url": "https://public.example.com/hook",
                        "key": "K" * 32, "enabled": True})
        self.assertFalse(ok)
        self.assertIn("被拒绝", err)

    def _fake_conn(self, status):
        conn = MagicMock()
        resp = MagicMock()
        resp.status = status
        resp.msg = {}
        resp.read.return_value = b'{"code": 200, "message": "success"}'
        conn.getresponse.return_value = resp
        return conn

    def test_redirect_handler_refuses(self):
        # M-5（v2.29.2）：urllib _NoRedirectHandler 已删除，Bark 发送
        # 改走 http.client 的 _open_no_redirect——3xx 直接抛错、不
        # 跟随重定向。本测试改测新实现：302 抛 HTTPError 且只发一次
        # 请求（绝不请求重定向目标）。
        conn = self._fake_conn(302)
        req = urllib.request.Request(
            "http://public.example.com/hook", data=b"a=b", method="POST")
        with patch("web.security.resolve_validated_ips",
                   return_value=["192.0.2.1"]), \
                patch.object(http.client, "HTTPConnection",
                             return_value=conn):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                bark_mod._open_no_redirect(req)
        self.assertEqual(ctx.exception.code, 302)
        self.assertIn("不跟随重定向", str(ctx.exception))
        self.assertEqual(conn.request.call_count, 1)

    def test_open_no_redirect_passes_200_through(self):
        # 非 3xx 正常返回：_PinnedResponse 可读，不抛错。
        conn = self._fake_conn(200)
        req = urllib.request.Request(
            "http://public.example.com/hook", data=b"a=b", method="POST")
        with patch("web.security.resolve_validated_ips",
                   return_value=["192.0.2.1"]), \
                patch.object(http.client, "HTTPConnection",
                             return_value=conn):
            resp = bark_mod._open_no_redirect(req)
        self.assertEqual(
            resp.read(), b'{"code": 200, "message": "success"}')
        self.assertEqual(conn.request.call_count, 1)

    def test_send_uses_no_redirect_opener(self):
        captured = {}

        def fake_open(req, timeout=None):
            captured["url"] = req.full_url
            return self._ok_response()

        with patch.object(bark_mod, "_open_no_redirect",
                          side_effect=fake_open):
            ok, err = bark_mod.send_bark(
                "t", "b",
                config={"url": "https://api.day.app/AbCdEfGh12345678/",
                        "key": "K" * 32, "enabled": True})
        self.assertTrue(ok, err)
        self.assertEqual(captured["url"],
                         "https://api.day.app/AbCdEfGh12345678/")


# ---------------- H4：bind-domain demo 隔离 ----------------

class TestBindDomainDemoBlocked(unittest.TestCase):
    """demo 访客调 bind-domain 返回 403；409 不回显真实 IP。"""

    def test_middleware_suffix_rule(self):
        self.assertTrue(_is_demo_blocked_path(
            "/api/instances/ocid1.instance.oc1..x/bind-domain", "POST"))
        # 不误伤 /api/instances 下其他读接口与写接口。
        self.assertFalse(_is_demo_blocked_path("/api/instances", "GET"))
        self.assertFalse(_is_demo_blocked_path(
            "/api/instances/ocid1.instance.oc1..x", "GET"))
        self.assertFalse(_is_demo_blocked_path(
            "/api/instances/ocid1.instance.oc1..x/start", "POST"))

    def test_route_rejects_demo_before_any_backend_call(self):
        body = web_bd.BindDomainBody(zone_id="zone1", subdomain="www")
        with patch("web.config.DEMO_MODE", True):
            with patch.object(
                    web_bd, "resolve_profile",
                    side_effect=AssertionError("must not be called")):
                resp = web_bd.bind_domain("ocid1.instance.oc1..x", body,
                                          username="demo")
        self.assertEqual(resp.status_code, 403)

    def test_conflict_response_masks_content_for_demo(self):
        record = {"id": "rec1", "name": "www.example.com", "type": "A",
                  "content": "203.0.113.99"}
        with patch("web.config.DEMO_MODE", True):
            resp = web_bd._conflict_response("www.example.com", record,
                                             "example.com")
        self.assertEqual(resp.status_code, 409)
        body = json.loads(resp.body.decode("utf-8"))
        self.assertNotIn("203.0.113.99", resp.body.decode("utf-8"))
        self.assertNotIn("content", body.get("existing", {}))
        with patch("web.config.DEMO_MODE", False):
            resp = web_bd._conflict_response("www.example.com", record,
                                             "example.com")
        body = json.loads(resp.body.decode("utf-8"))
        self.assertIn("203.0.113.99", body["error"])
        self.assertEqual(body["existing"]["content"], "203.0.113.99")


class TestBindDomainDemoHttp(unittest.TestCase):
    """经整站 app：demo 会话调 bind-domain 返回 403。"""

    @classmethod
    def setUpClass(cls):
        cls._demo_patcher = patch("web.config.DEMO_MODE", True)
        cls._demo_patcher.start()
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._demo_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_demo_bind_domain_403_via_app(self):
        with patch.object(
                web_bd, "get_public_ip",
                side_effect=AssertionError("must not call OCI")), \
                patch.object(
                    web_bd, "get_configured_cf_client",
                    side_effect=AssertionError("must not call CF")):
            r = self.client.post(
                "/api/instances/ocid1.instance.oc1..x/bind-domain",
                json={"zone_id": "zone1", "subdomain": "www"})
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(r.json().get("code"), "demo_read_only")


# ---------------- L3：cpu-models demo 分支 ----------------

class TestCpuModelsDemo(unittest.TestCase):
    """演示模式下 cpu-models 只返回模拟实例，不读真实缓存。"""

    @classmethod
    def setUpClass(cls):
        cls._demo_patcher = patch("web.config.DEMO_MODE", True)
        cls._demo_patcher.start()
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._demo_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_demo_cpu_models_only(self):
        fake_real = {"ocid1.instance.oc1..real00000000000000000001":
                     {"model": "AMD EPYC 7J13"}}
        with patch("web.routes.instances.load_cpu_models",
                   return_value=fake_real):
            r = self.client.get("/api/instances/cpu-models")
        self.assertEqual(r.status_code, 200, r.text)
        models = r.json()["cpu_models"]
        self.assertNotIn("ocid1.instance.oc1..real00000000000000000001",
                         models)
        self.assertTrue(models)
        for instance_id in models:
            self.assertIn("demo", instance_id)
        self.assertEqual(models, demo_data.demo_cpu_models())


# ---------------- L7：CSRF / WebSocket 无 Origin 处理 ----------------

class _FakeUrl:
    def __init__(self, path, netloc="testserver"):
        self.path = path
        self.netloc = netloc


class _FakeRequest:
    def __init__(self, method="POST", path="/api/bark/config",
                 origin=None, referer=None, csrf_token=None,
                 session_token=None):
        self.method = method
        self.url = _FakeUrl(path)
        self.headers = {}
        if origin is not None:
            self.headers["origin"] = origin
        if referer is not None:
            self.headers["referer"] = referer
        if csrf_token is not None:
            self.headers["x-csrf-token"] = csrf_token
        self.cookies = {}
        if session_token is not None:
            self.cookies[web_config.SESSION_COOKIE] = session_token


class TestCsrfNoOrigin(unittest.TestCase):
    """无 Origin/Referer：默认记告警日志仍放行；严格模式拒绝。"""

    def test_no_origin_passes_with_warning_by_default(self):
        req = _FakeRequest()
        with patch("web.config.CSRF_REQUIRE_ORIGIN", False):
            with self.assertLogs("web.app", level="WARNING") as logs:
                result = _csrf_check(req)
        self.assertIsNone(result)
        self.assertTrue(any("无 Origin/Referer" in line
                            for line in logs.output))

    def test_no_origin_rejected_in_strict_mode(self):
        req = _FakeRequest()
        with patch("web.config.CSRF_REQUIRE_ORIGIN", True):
            result = _csrf_check(req)
        self.assertIsNotNone(result)
        self.assertEqual(result["status_code"], 403)
        self.assertEqual(result["content"]["code"], "csrf_origin")

    def test_same_site_origin_with_valid_token_passes_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("web.config.DATA_DIR", tmp):
                token = SESSIONS.create("admin")
                try:
                    csrf = csrf_token_for_session(token)
                    req = _FakeRequest(origin="http://testserver",
                                       csrf_token=csrf, session_token=token)
                    with patch("web.config.CSRF_REQUIRE_ORIGIN", True):
                        self.assertIsNone(_csrf_check(req))
                finally:
                    SESSIONS.revoke(token)

    def test_cross_site_origin_rejected(self):
        req = _FakeRequest(origin="https://evil.example.com")
        result = _csrf_check(req)
        self.assertIsNotNone(result)
        self.assertEqual(result["status_code"], 403)

    def test_login_exempt_in_strict_mode(self):
        req = _FakeRequest(path="/api/auth/login")
        with patch("web.config.CSRF_REQUIRE_ORIGIN", True):
            self.assertIsNone(_csrf_check(req))


class TestWsOriginNoOrigin(unittest.TestCase):
    """WebSocket 无 Origin 放行（票据/非浏览器终端豁免）并记告警；
    跨站 Origin 拒绝，同站 Origin 放行。"""

    def _ws(self, origin=None):
        headers = {}
        if origin is not None:
            headers["origin"] = origin
        ws = SimpleNamespace(headers=headers,
                             url=_FakeUrl("/ws/ssh/session-1"))
        return ws

    def test_no_origin_allowed_with_warning(self):
        with self.assertLogs("web.ssh", level="WARNING") as logs:
            self.assertTrue(_ws_origin_allowed(self._ws()))
        self.assertTrue(any("无 Origin" in line for line in logs.output))

    def test_cross_site_origin_rejected(self):
        self.assertFalse(
            _ws_origin_allowed(self._ws("https://evil.example.com")))

    def test_same_site_origin_allowed(self):
        self.assertTrue(
            _ws_origin_allowed(self._ws("http://testserver")))


if __name__ == "__main__":
    unittest.main()
