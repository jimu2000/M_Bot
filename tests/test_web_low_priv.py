#!/usr/bin/env python3
"""低权 Oracle 账号识别的测试。

运行：python3 -m unittest tests.test_web_low_priv -v

覆盖（2026-01-06 审计新增约束：Web 端以后用的 Oracle 账号会换
成低权限账号，等修复好再换）：
  - web/deps.py get_profile_actor_role：调 IAM 组提供的
    oci/iam_authz.resolve_actor_ocid + oci/iam_roles.resolve_actor_role
    识别角色；解析失败时 fail closed 当只读。
  - require_privileged_profile：readonly / bot_api 403 中文报错，
    super_admin / iam_admin 放行。
  - require_admin_profile：只有 super_admin 放行。
  - GET /api/profiles/{profile}/role：前端隐藏/禁用入口用的角色信息。
  - POST /api/create：低权账号建实例 403，错误里不含 OCI 原始错误。

角色判定本身在 oci/iam_roles.py（IAM 组），这里只测 Web 侧调用；
测试里用 mock 盖掉 IAM 组的两个函数，不读真实 OCI 配置。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException
from fastapi.testclient import TestClient

from web import config as web_config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.deps import (
    get_profile_actor_role,
    require_admin_profile,
    require_privileged_profile,
)
from web.tasks import TASKS

TEST_PASSWORD = "LowPriv-Test-123"
FAKE_ACTOR = "ocid1.user.oc1..testactor0001"


class TestGetProfileActorRole(unittest.TestCase):
    """get_profile_actor_role：角色识别与 fail closed。"""

    def test_super_admin_not_low_priv(self):
        with patch("oci.iam_authz.resolve_actor_ocid",
                   return_value=FAKE_ACTOR), \
                patch("oci.iam_roles.resolve_actor_role",
                      return_value="super_admin"):
            info = get_profile_actor_role("DEFAULT")
        self.assertEqual(info["role"], "super_admin")
        self.assertFalse(info["is_low_priv"])
        self.assertTrue(info["actor_known"])

    def test_readonly_is_low_priv(self):
        with patch("oci.iam_authz.resolve_actor_ocid",
                   return_value=FAKE_ACTOR), \
                patch("oci.iam_roles.resolve_actor_role",
                      return_value="readonly"):
            info = get_profile_actor_role("DEFAULT")
        self.assertEqual(info["role"], "readonly")
        self.assertEqual(info["role_label"], "只读用户")
        self.assertTrue(info["is_low_priv"])

    def test_unknown_actor_is_low_priv(self):
        with patch("oci.iam_authz.resolve_actor_ocid",
                   return_value=None), \
                patch("oci.iam_roles.resolve_actor_role",
                      return_value="readonly"):
            info = get_profile_actor_role("DEFAULT")
        self.assertFalse(info["actor_known"])
        self.assertTrue(info["is_low_priv"])

    def test_resolve_failure_fails_closed(self):
        with patch("oci.iam_authz.resolve_actor_ocid",
                   side_effect=RuntimeError("boom")):
            info = get_profile_actor_role("DEFAULT")
        self.assertEqual(info["role"], "readonly")
        self.assertTrue(info["is_low_priv"])
        self.assertFalse(info["actor_known"])


class TestRequireProfileGuards(unittest.TestCase):
    """两个守卫：计算写操作与敏感 IAM 操作。"""

    def _role(self, role):
        return (patch("oci.iam_authz.resolve_actor_ocid",
                      return_value=FAKE_ACTOR),
                patch("oci.iam_roles.resolve_actor_role",
                      return_value=role))

    def test_privileged_guard_blocks_readonly_and_bot(self):
        for role in ("readonly", "bot_api"):
            ocid_p, role_p = self._role(role)
            with ocid_p, role_p:
                with self.assertRaises(HTTPException) as ctx:
                    require_privileged_profile("DEFAULT")
                self.assertEqual(ctx.exception.status_code, 403)
                self.assertIn("权限不足", ctx.exception.detail)
                self.assertNotIn("ocid1.", ctx.exception.detail)

    def test_privileged_guard_allows_admins(self):
        for role in ("super_admin", "iam_admin"):
            ocid_p, role_p = self._role(role)
            with ocid_p, role_p:
                info = require_privileged_profile("DEFAULT")
            self.assertEqual(info["role"], role)

    def test_admin_guard_only_super_admin(self):
        for role in ("iam_admin", "readonly", "bot_api"):
            ocid_p, role_p = self._role(role)
            with ocid_p, role_p:
                with self.assertRaises(HTTPException) as ctx:
                    require_admin_profile("DEFAULT")
                self.assertEqual(ctx.exception.status_code, 403)
                self.assertIn("超级管理员", ctx.exception.detail)
        ocid_p, role_p = self._role("super_admin")
        with ocid_p, role_p:
            info = require_admin_profile("DEFAULT")
        self.assertEqual(info["role"], "super_admin")


class TestProfileRoleEndpoint(unittest.TestCase):
    """GET /api/profiles/{profile}/role + POST /api/create 低权拦截。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patchers = [
            patch.dict(os.environ, {"HOME": self._tmp.name}),
            patch("web.config.DATA_DIR", self._tmp.name),
        ]
        for patcher in self._patchers:
            patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        self.client = TestClient(self.app, raise_server_exceptions=False)
        # P1-14：CSRF 严格模式默认开启，写请求须带同站 Origin，否则
        # 未到路由的权限检查就先被 CSRF 403 拦住。
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": TEST_PASSWORD})
        # 像浏览器一样取与会话绑定的 CSRF token，后续写请求自动带上。
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._tmp.cleanup()

    def _mock_role(self, role):
        ocid_p = patch("oci.iam_authz.resolve_actor_ocid",
                       return_value=FAKE_ACTOR)
        role_p = patch("oci.iam_roles.resolve_actor_role",
                       return_value=role)
        ocid_p.start()
        role_p.start()
        self.addCleanup(ocid_p.stop)
        self.addCleanup(role_p.stop)

    def test_role_endpoint_super_admin(self):
        self._mock_role("super_admin")
        resp = self.client.get("/api/profiles/DEFAULT/role")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["role"], "super_admin")
        self.assertFalse(data["is_low_priv"])
        self.assertNotIn("ocid1.", resp.text)

    def test_role_endpoint_readonly(self):
        self._mock_role("readonly")
        resp = self.client.get("/api/profiles/DEFAULT/role")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["role"], "readonly")
        self.assertTrue(resp.json()["is_low_priv"])

    def test_role_endpoint_unknown_profile(self):
        resp = self.client.get("/api/profiles/NOPE/role")
        self.assertEqual(resp.status_code, 400)

    def test_create_blocked_for_readonly_profile(self):
        self._mock_role("readonly")
        resp = self.client.post("/api/create", json={
            "profile": "DEFAULT",
            "shape": "VM.Standard.E2.1.Micro",
            "image_id": "ocid1.image.oc1..testimage0001",
            "subnet_id": "ocid1.subnet.oc1..testsubnet0001",
            "availability_domain": "AD-1",
            "display_name": "test-low-priv",
        })
        self.assertEqual(resp.status_code, 403, resp.text)
        self.assertIn("权限不足", resp.json().get("error", ""))
        self.assertNotIn("ocid1.", resp.json().get("error", ""))


if __name__ == "__main__":
    unittest.main()
