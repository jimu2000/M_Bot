#!/usr/bin/env python3
"""重新认证（敏感操作二次确认）的测试。

运行：python3 -m unittest tests.test_web_reauth -v

覆盖：
  - web/auth.py ReauthStore：mark / is_fresh / clear / 过期 / 空 token；
    token 本身绝不入库（只存 SHA256）。
  - POST /api/auth/reauth：未登录 401、错密码 401、对密码 200；
    认证后 10 分钟内敏感入口放行，登出重登后须重新认证。
  - web/deps.py require_recent_auth：未认证的会话调敏感入口 403。

测试密码与 token 全是临时值，不碰真实配置。
"""

import hashlib
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from web import config as web_config
from web.auth import LOGIN_GUARD, REAUTH, SESSIONS, ReauthStore, hash_password
from web.deps import require_recent_auth
from web.routes import auth as auth_routes

TEST_PASSWORD = "Reauth-Test-123"


class TestReauthStore(unittest.TestCase):
    """ReauthStore 单元测试（隔离临时库）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "auth.db")
        self.store = ReauthStore(db_path=self.db_path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_mark_then_fresh(self):
        self.store.mark("session-token-1")
        self.assertTrue(self.store.is_fresh("session-token-1"))

    def test_unknown_token_not_fresh(self):
        self.assertFalse(self.store.is_fresh("no-such-token"))

    def test_empty_token_not_fresh(self):
        self.store.mark("")
        self.assertFalse(self.store.is_fresh(""))
        self.assertFalse(self.store.is_fresh(None))

    def test_expired_not_fresh(self):
        self.store.mark("tok")
        self.assertTrue(self.store.is_fresh("tok", max_age_seconds=3600))
        self.assertFalse(self.store.is_fresh("tok", max_age_seconds=0))
        # 过去的时间戳：直接改库，把 reauth_at 推回 11 分钟前。
        token_hash = hashlib.sha256(b"tok").hexdigest()
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE reauth SET reauth_at=? WHERE token_hash=?",
                     (time.time() - 11 * 60, token_hash))
        conn.commit()
        conn.close()
        self.assertFalse(self.store.is_fresh("tok"))

    def test_clear(self):
        self.store.mark("tok")
        self.assertTrue(self.store.is_fresh("tok"))
        self.store.clear("tok")
        self.assertFalse(self.store.is_fresh("tok"))

    def test_token_never_stored_in_plaintext(self):
        self.store.mark("super-secret-session-token")
        conn = sqlite3.connect(self.db_path)
        rows = conn.execute("SELECT token_hash FROM reauth").fetchall()
        conn.close()
        self.assertEqual(len(rows), 1)
        self.assertNotIn("super-secret-session-token", rows[0][0])
        self.assertEqual(
            rows[0][0],
            hashlib.sha256(b"super-secret-session-token").hexdigest())


class TestReauthEndpoint(unittest.TestCase):
    """POST /api/auth/reauth + require_recent_auth 端到端。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        app = FastAPI()
        app.include_router(auth_routes.router)

        @app.get("/probe/sensitive")
        def probe(username: str = Depends(require_recent_auth)):
            return {"ok": True, "username": username}

        cls.app = app

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patchers = [
            patch("web.config.DATA_DIR", self._tmp.name),
        ]
        for patcher in self._patchers:
            patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        REAUTH.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.anon = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._tmp.cleanup()

    def _login(self):
        resp = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp

    def test_reauth_requires_login(self):
        resp = self.anon.post("/api/auth/reauth",
                              json={"password": TEST_PASSWORD})
        self.assertEqual(resp.status_code, 401)

    def test_reauth_wrong_password_401(self):
        self._login()
        resp = self.client.post("/api/auth/reauth",
                                json={"password": "wrong-password"})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(
            self.client.get("/probe/sensitive").status_code, 403)

    def test_reauth_then_sensitive_allowed(self):
        self._login()
        # 未重新认证：敏感入口 403。
        self.assertEqual(
            self.client.get("/probe/sensitive").status_code, 403)
        resp = self.client.post("/api/auth/reauth",
                                json={"password": TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json().get("ok"))
        # 重新认证后：敏感入口放行。
        probe = self.client.get("/probe/sensitive")
        self.assertEqual(probe.status_code, 200, probe.text)
        self.assertEqual(probe.json().get("username"), "admin")

    def test_logout_clears_reauth(self):
        self._login()
        self.client.post("/api/auth/reauth",
                         json={"password": TEST_PASSWORD})
        self.assertEqual(
            self.client.get("/probe/sensitive").status_code, 200)
        self.client.post("/api/auth/logout", json={})
        # 重新登录是新会话：须再次认证。
        self._login()
        self.assertEqual(
            self.client.get("/probe/sensitive").status_code, 403)


if __name__ == "__main__":
    unittest.main()
