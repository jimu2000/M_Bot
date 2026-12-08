#!/usr/bin/env python3
"""ChatGPT v2.30.0 审计（2026-01-07）——工作组 C 回归测试：认证与 Telegram 登录。

覆盖：
  - C-21 Telegram 发码限流竞态：reserve_send() 在同一个 BEGIN
    IMMEDIATE 事务里查冷却 + 查限流 + 预留，发送失败释放预留；
    20 个并发同 IP 发码请求实际发出数不超过限额（冷却期内只发出 1 次）。
  - C-23 过期 Telegram 验证码与 Magic Token 清理与全局上限：
    仿照 web/captcha.py 的 CAPTCHA_MAX_STORED=1000 与 purge 模式，
    create() 时顺手清过期、超限删最旧的；有效码不受影响。
  - C-25 / C-01 原始异常回显：改密码写 env 失败、实例密码保存/
    删除失败时响应为固定文案（不含文件路径/异常原文），原文只进
    服务端日志。
  - C-20a Telegram 一键登录 Host 劫持：链接地址只用配置的
    MBOT_PANEL_URL（合法 https）；为空或非 https 时直接拒绝发码，
    不回落到请求 Host；PANEL_URL 已配置时链接恒用配置值。
  - C-20c token 改 URL fragment：链接为 /login#token=...（查询串
    为空，token 不进 nginx access_log），前端从 location.hash 读
    token 再 POST 消费；fragment 登录全流程仍通。

运行：python3 -m unittest tests.test_audit_20261130_group_c -v
测试密码与 token 全是临时值，不碰真实配置与网络。
"""

import logging
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from web.app import create_app
from web.auth import (
    LOGIN_GUARD,
    MAGIC_LOGIN_TOKENS,
    SESSIONS,
    TELEGRAM_CODES,
    MagicLoginStore,
    TelegramCodeStore,
    hash_password,
)
from web.auth_store import default_db_path

TEST_PASSWORD = "audit-c-group-" + os.urandom(4).hex() + "1a"
PANEL_URL = "https://panel.example.com"


def _sql(query, params=()):
    """在单例共用的 SQLite 文件（当前 DATA_DIR 下）跑一条 SQL。"""
    conn = sqlite3.connect(default_db_path())
    try:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


class _FullAppCase(unittest.TestCase):
    """全量 app 测试基类：建 app、临时 DATA_DIR。"""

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
        TELEGRAM_CODES.reset()
        MAGIC_LOGIN_TOKENS.reset()
        self.client = TestClient(self.app)
        # P1-14：CSRF 严格模式默认开启，写请求须带同站 Origin，否则
        # 未到路由就先被 CSRF 403 拦住。
        self.client.headers.update({"Origin": "http://testserver"})

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _login(self):
        r = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        # 像浏览器一样取与会话绑定的 CSRF token，后续写请求自动带上。
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r


# ---------------- C-21：原子化发码预留（存储层并发） ----------------

class TestReserveSendConcurrency(unittest.TestCase):
    """reserve_send()：20 个并发同 key 预留，只有一个能拿到。"""

    def test_twenty_concurrent_reserves_only_one_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = TelegramCodeStore(db_path=db_path)
            barrier = threading.Barrier(20)
            results = []

            def _try_reserve():
                barrier.wait(timeout=30)
                results.append(store.reserve_send("203.0.113.99")[0])

            threads = [threading.Thread(target=_try_reserve)
                       for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)
            self.assertEqual(len(results), 20)
            self.assertEqual(results.count(True), 1)
            self.assertEqual(results.count(False), 19)
            # 预留成功的那一次已记好冷却与计数：再预留仍是冷却拒绝，
            # 小时计数恰好为 1（没有多记、没有漏记）。
            ok, _remaining, scope = store.reserve_send("203.0.113.99")
            self.assertFalse(ok)
            self.assertEqual(scope, "cooldown")
            rows = sqlite3.connect(db_path).execute(
                "SELECT hour_count FROM telegram_send_limits "
                "WHERE client_key=?", ("203.0.113.99",)).fetchall()
            self.assertEqual(rows, [(1,)])

    def test_release_send_frees_cooldown_and_quota(self):
        """预留后释放：冷却清掉、计数减回，可立即再发。"""
        with tempfile.TemporaryDirectory() as tmp:
            store = TelegramCodeStore(db_path=os.path.join(tmp, "auth.db"))
            ok, _, _ = store.reserve_send("203.0.113.98")
            self.assertTrue(ok)
            can, _ = store.can_send("203.0.113.98")
            self.assertFalse(can)
            store.release_send("203.0.113.98")
            can, _ = store.can_send("203.0.113.98")
            self.assertTrue(can)
            allowed, _, _ = store.check_send_limit("203.0.113.98")
            self.assertTrue(allowed)
            rows = sqlite3.connect(
                os.path.join(tmp, "auth.db")).execute(
                "SELECT hour_count, day_count FROM telegram_send_limits "
                "WHERE client_key=?", ("203.0.113.98",)).fetchall()
            self.assertEqual(rows, [(0, 0)])
            # 释放后能再次预留成功。
            ok, _, _ = store.reserve_send("203.0.113.98")
            self.assertTrue(ok)

    def test_reserve_respects_hourly_limit(self):
        """小时上限到后预留拒绝（scope=hourly），不写冷却。"""
        with tempfile.TemporaryDirectory() as tmp:
            store = TelegramCodeStore(db_path=os.path.join(tmp, "auth.db"))
            key = "203.0.113.97"
            for _ in range(10):
                store.record_send(key)
            ok, retry, scope = store.reserve_send(key)
            self.assertFalse(ok)
            self.assertEqual(scope, "hourly")
            self.assertGreater(retry, 0)


# ---------------- C-23：过期清理与全局上限 ----------------

class TestTelegramCodeCleanupAndCap(unittest.TestCase):
    """TelegramCodeStore：过期清理 + 全局上限，有效码不受影响。"""

    def _insert_codes(self, db_path, expired, valid):
        conn = sqlite3.connect(db_path)
        try:
            now = time.time()
            for i in range(expired):
                conn.execute(
                    "INSERT INTO telegram_codes (code_id, code, expires) "
                    "VALUES (?,?,?)",
                    (f"expired-{i}", "123456", now - 10))
            for i in range(valid):
                conn.execute(
                    "INSERT INTO telegram_codes (code_id, code, expires) "
                    "VALUES (?,?,?)",
                    (f"valid-{i}", "654321", now + 300))
            conn.commit()
        finally:
            conn.close()

    def _count(self, db_path):
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM telegram_codes").fetchone()[0]
        finally:
            conn.close()

    def test_cleanup_expired_keeps_valid_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = TelegramCodeStore(db_path=db_path)
            store.cleanup_expired()  # 建表
            self._insert_codes(db_path, expired=1500, valid=3)
            self.assertEqual(self._count(db_path), 1503)
            removed = store.cleanup_expired()
            self.assertEqual(removed, 1500)
            self.assertEqual(self._count(db_path), 3)
            # 有效码不受影响：仍能校验通过。
            self.assertTrue(store.verify("valid-0", "654321"))
            self.assertEqual(self._count(db_path), 2)

    def test_create_purges_expired_without_explicit_cleanup(self):
        """create() 顺手清过期：写入大量过期码后直接 create，过期
        条目被清掉、只剩新码。"""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = TelegramCodeStore(db_path=db_path)
            store.cleanup_expired()  # 建表
            self._insert_codes(db_path, expired=1500, valid=0)
            code_id, code = store.create()
            self.assertEqual(self._count(db_path), 1)
            self.assertTrue(store.verify(code_id, code))

    def test_create_enforces_cap_evicting_oldest(self):
        """超限时删最旧的：max_stored=5 时连建 7 条，只剩 5 条，
        最新一条可用、最早一条已被删。"""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = TelegramCodeStore(db_path=db_path, max_stored=5)
            created = [store.create() for _ in range(7)]
            self.assertEqual(self._count(db_path), 5)
            first_id, first_code = created[0]
            last_id, last_code = created[-1]
            self.assertFalse(store.verify(first_id, first_code))
            self.assertTrue(store.verify(last_id, last_code))


class TestMagicTokenCleanupAndCap(unittest.TestCase):
    """MagicLoginStore：过期清理 + 全局上限，有效 token 不受影响。"""

    def _insert_tokens(self, db_path, expired, valid):
        conn = sqlite3.connect(db_path)
        try:
            now = time.time()
            for i in range(expired):
                conn.execute(
                    "INSERT INTO magic_tokens (token, expires) "
                    "VALUES (?,?)",
                    (f"expired-token-{i}", now - 10))
            for i in range(valid):
                conn.execute(
                    "INSERT INTO magic_tokens (token, expires) "
                    "VALUES (?,?)",
                    (f"valid-token-{i}", now + 300))
            conn.commit()
        finally:
            conn.close()

    def _count(self, db_path):
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM magic_tokens").fetchone()[0]
        finally:
            conn.close()

    def test_cleanup_expired_keeps_valid_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = MagicLoginStore(db_path=db_path)
            store.cleanup_expired()  # 建表
            self._insert_tokens(db_path, expired=1200, valid=2)
            self.assertEqual(self._count(db_path), 1202)
            removed = store.cleanup_expired()
            self.assertEqual(removed, 1200)
            self.assertEqual(self._count(db_path), 2)
            self.assertTrue(store.consume("valid-token-0"))
            self.assertEqual(self._count(db_path), 1)

    def test_create_purges_expired_without_explicit_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = MagicLoginStore(db_path=db_path)
            store.cleanup_expired()  # 建表
            self._insert_tokens(db_path, expired=1200, valid=0)
            token = store.create()
            self.assertEqual(self._count(db_path), 1)
            self.assertTrue(store.consume(token))

    def test_create_enforces_cap_evicting_oldest(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "auth.db")
            store = MagicLoginStore(db_path=db_path, max_stored=3)
            tokens = [store.create() for _ in range(5)]
            self.assertEqual(self._count(db_path), 3)
            self.assertFalse(store.consume(tokens[0]))
            self.assertTrue(store.consume(tokens[-1]))


# ---------------- C-20a：PANEL_URL 未配置/不合法时拒绝发码 ----------------

class TestSendCodePanelUrl(_FullAppCase):
    """telegram_send_code 只认配置的 https PANEL_URL，绝不回落 Host。"""

    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_empty_panel_url_rejects_forged_host(self, mock_send):
        """PANEL_URL 为空 + 伪造 Host：拒绝，不发码、不生成链接。"""
        with patch("web.config.PANEL_URL", ""):
            r = self.client.post("/api/auth/telegram/send-code", json={},
                                 headers={"Host": "evil.example.com"})
        self.assertEqual(r.status_code, 503, r.text)
        self.assertIn("MBOT_PANEL_URL", r.json()["error"])
        mock_send.assert_not_called()
        self.assertEqual(_sql("SELECT COUNT(*) FROM telegram_codes"),
                         [(0,)])
        self.assertEqual(_sql("SELECT COUNT(*) FROM magic_tokens"),
                         [(0,)])
        self.assertEqual(_sql("SELECT COUNT(*) FROM telegram_cooldowns"),
                         [(0,)])

    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_http_panel_url_rejected(self, mock_send):
        """PANEL_URL 是 http（不是 https）：同样拒绝。"""
        with patch("web.config.PANEL_URL", "http://panel.example.com"):
            r = self.client.post("/api/auth/telegram/send-code", json={},
                                 headers={"Host": "evil.example.com"})
        self.assertEqual(r.status_code, 503, r.text)
        mock_send.assert_not_called()

    @patch("web.routes.auth.send_bark", return_value=(True, ""))
    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_configured_panel_url_ignores_forged_host(self, mock_send,
                                                      _mock_bark):
        """PANEL_URL 已配置时链接恒用配置值，伪造 Host 被无视。"""
        with patch("web.config.PANEL_URL", PANEL_URL):
            r = self.client.post("/api/auth/telegram/send-code", json={},
                                 headers={"Host": "evil.example.com"})
        self.assertEqual(r.status_code, 200, r.text)
        text = mock_send.call_args[0][0]
        self.assertIn(PANEL_URL + "/login#token=", text)
        self.assertNotIn("evil.example.com", text)

    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_panel_url_trailing_slash_no_double_slash(self, mock_send):
        """PANEL_URL 末尾带斜杠时链接不出现双斜杠。"""
        with patch("web.config.PANEL_URL", PANEL_URL + "/"):
            r = self.client.post("/api/auth/telegram/send-code", json={})
        self.assertEqual(r.status_code, 200, r.text)
        text = mock_send.call_args[0][0]
        self.assertIn(PANEL_URL + "/login#token=", text)
        self.assertNotIn("panel.example.com//login", text)


# ---------------- C-21：API 层 20 并发同 IP 发码 ----------------

class TestSendCodeConcurrencyApi(_FullAppCase):
    """20 个并发同 IP 发码请求，实际发出数不超过限额（冷却期内 1 次）。"""

    def setUp(self):
        super().setUp()
        self._panel_url_patcher = patch("web.config.PANEL_URL", PANEL_URL)
        self._panel_url_patcher.start()

    def tearDown(self):
        self._panel_url_patcher.stop()
        super().tearDown()

    @patch("web.routes.auth.send_bark", return_value=(True, ""))
    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_twenty_concurrent_same_ip_only_one_sent(self, mock_send,
                                                     _mock_bark):
        barrier = threading.Barrier(20)
        statuses = []

        def _post():
            client = TestClient(self.app)
            barrier.wait(timeout=30)
            r = client.post("/api/auth/telegram/send-code", json={})
            statuses.append(r.status_code)

        threads = [threading.Thread(target=_post) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertEqual(len(statuses), 20)
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(statuses.count(429), 19)
        self.assertEqual(mock_send.call_count, 1)

    @patch("web.routes.auth.send_to_allowed_users", return_value=0)
    def test_send_failure_releases_reservation(self, mock_send):
        """发送失败（发给 0 人）时释放预留：立即再发仍是 503 而不是 429，
        且冷却与频控计数都未占用。"""
        r1 = self.client.post("/api/auth/telegram/send-code", json={})
        self.assertEqual(r1.status_code, 503, r1.text)
        r2 = self.client.post("/api/auth/telegram/send-code", json={})
        self.assertEqual(r2.status_code, 503, r2.text)
        self.assertEqual(_sql("SELECT COUNT(*) FROM telegram_cooldowns"),
                         [(0,)])
        rows = _sql("SELECT hour_count, day_count "
                    "FROM telegram_send_limits")
        self.assertEqual(rows, [(0, 0)])
        self.assertEqual(_sql("SELECT COUNT(*) FROM telegram_codes"),
                         [(0,)])
        self.assertEqual(_sql("SELECT COUNT(*) FROM magic_tokens"),
                         [(0,)])


# ---------------- C-20c：fragment 链接登录全流程 ----------------

class TestFragmentMagicLogin(_FullAppCase):
    """一键登录链接用 /login#token=...，全流程仍通，token 不进查询串。"""

    def setUp(self):
        super().setUp()
        self._panel_url_patcher = patch("web.config.PANEL_URL", PANEL_URL)
        self._panel_url_patcher.start()

    def tearDown(self):
        self._panel_url_patcher.stop()
        super().tearDown()

    @patch("web.routes.auth.send_bark", return_value=(True, ""))
    @patch("web.routes.auth.send_to_allowed_users", return_value=1)
    def test_fragment_link_full_login_flow(self, mock_send, mock_bark):
        r = self.client.post("/api/auth/telegram/send-code", json={})
        self.assertEqual(r.status_code, 200, r.text)
        text = mock_send.call_args[0][0]
        self.assertIn("/login#token=", text)
        self.assertNotIn("/login?token=", text)
        link = re.search(r"https?://\S+", text).group(0)
        parsed = urlparse(link)
        # token 只在 fragment 里：查询串为空——服务器收到的请求行
        # 与 nginx access_log 里都没有 token。
        self.assertEqual(parsed.query, "")
        self.assertTrue(parsed.fragment.startswith("token="))
        self.assertNotIn("token=", link.split("#")[0])
        token = parsed.fragment.split("token=", 1)[1]
        # Bark 的 url 与 Telegram 链接是同一个 fragment 链接。
        self.assertEqual(mock_bark.call_args.kwargs["url"], link)
        # 用 fragment 里的 token 走 magic-login 全链路登录成功。
        r = self.client.post("/api/auth/telegram/magic-login",
                             json={"token": token})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.get("/api/auth/me")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["username"], "admin")

    def test_login_js_reads_token_from_hash(self):
        """前端 login.js 从 location.hash 读 token，不再读 search。"""
        js_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "web", "static", "js", "login.js")
        with open(js_path, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("window.location.hash", js)
        self.assertIn("#token=", js)
        start = js.index("async function tryMagicLogin()")
        end = js.index("document.addEventListener", start)
        self.assertNotIn("location.search", js[start:end])


# ---------------- C-25：改密码失败不回显原始异常 ----------------

class TestChangePasswordErrorMasking(_FullAppCase):
    """change-password 写 env 失败：响应固定文案，原文只进日志。"""

    def test_oserror_response_fixed_text_log_has_detail(self):
        self._login()
        fake_path = "/tmp/fake-secret-dir-9x7q/.rbot-clone.env"
        with patch("web.routes.auth.update_password_hash_in_env_file",
                   side_effect=OSError(
                       f"{fake_path}: Permission denied")), \
                self.assertLogs("web.routes.auth", level="ERROR") as logs:
            r = self.client.post(
                "/api/auth/change-password",
                json={"old_password": TEST_PASSWORD,
                      "new_password": "Newpass123"})
        self.assertEqual(r.status_code, 500, r.text)
        body = r.json()["error"]
        self.assertEqual(body, "写入 env 文件失败，请检查面板服务器权限与磁盘空间")
        self.assertNotIn("fake-secret-dir-9x7q", body)
        self.assertNotIn("Permission denied", body)
        log_text = "\n".join(logs.output)
        self.assertIn("fake-secret-dir-9x7q", log_text)


# ---------------- C-01：实例密码保存/删除失败不回显原始异常 ----------------

class TestInstancePasswordErrorMasking(_FullAppCase):
    """实例密码保存/删除失败：响应固定文案，原文只进日志。"""

    FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"

    def test_save_password_oserror_fixed_text(self):
        self._login()
        fake_path = "/srv/fake-secret-dir-9x7q/credentials.json"
        with patch("web.routes.instances.save_credential",
                   side_effect=OSError(
                       f"{fake_path}: Permission denied")), \
                self.assertLogs("web.routes.instances",
                                level="ERROR") as logs:
            r = self.client.post(
                f"/api/instances/{self.FAKE_INSTANCE}/password",
                json={"root_password": "pw-test-123"})
        self.assertEqual(r.status_code, 500, r.text)
        body = r.json()["error"]
        self.assertEqual(body, "保存密码失败，请稍后再试")
        self.assertNotIn("fake-secret-dir-9x7q", body)
        self.assertNotIn("Permission denied", body)
        self.assertIn("fake-secret-dir-9x7q", "\n".join(logs.output))

    def test_delete_password_oserror_fixed_text(self):
        self._login()
        fake_path = "/srv/fake-secret-dir-9x7q/credentials.json"
        with patch("web.routes.instances.delete_credential",
                   side_effect=OSError(
                       f"{fake_path}: Permission denied")), \
                self.assertLogs("web.routes.instances",
                                level="ERROR") as logs:
            r = self.client.delete(
                f"/api/instances/{self.FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 500, r.text)
        body = r.json()["error"]
        self.assertEqual(body, "删除密码失败，请稍后再试")
        self.assertNotIn("fake-secret-dir-9x7q", body)
        self.assertNotIn("Permission denied", body)
        self.assertIn("fake-secret-dir-9x7q", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
