#!/usr/bin/env python3
"""v2.43.7：换 IP 免重新认证 + 重新认证弹框补齐 + 上限 50→200 的测试。

运行：python3 -m unittest tests.test_change_ip_reauth_v2437 -v

覆盖：
  - POST /api/instances/{id}/change-ip：只登录、不重新认证也能换 IP
    （v2.43.7 用户定：换 IP 可逆，免重新认证）。
  - 另一受保护路由（单台终止、批量操作）无新鲜认证时返 403，且响应
    含 code=reauth_required（ReauthRequiredError + app.py handler）。
  - reauth 成功后 10 分钟内终止放行。
  - ChangeIpBody：max_retries=200 合法、201 报 422 级校验错
    （ValidationError）；默认值仍是 10。
  - oci/network.py change_public_ip：max_retries=200 接受，
    201/0 抛 ValueError 且文案含 1–200。
  - 前端断言：app.js 导出 reauthenticate/withReauth、含
    /api/auth/reauth 与 noRedirect、含 reauth_required 判断；
    i18n.js 新键中英齐全、change_ip_retries_invalid 为 1–200；
    instances.js 校验为 200；批量 / 终止 / 换 IP 三个敏感入口仍包
    withReauth，一键 DD 自 2026-12-09 起不再包（只留实例名确认）；
    instances.html max="200"。

测试密码与 token 全是临时值，不碰真实配置；FakeCli 与假 OCID
复用 tests.test_change_ip_prefix（与该文件同款占位值）。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from pydantic import ValidationError

from oci.network import change_public_ip
from tests.test_change_ip_prefix import (
    FAKE_COMPARTMENT,
    FAKE_INSTANCE,
    OLD_EPHEMERAL,
    FakeCli,
)
from web.app import create_app
from web.auth import LOGIN_GUARD, REAUTH, SESSIONS, hash_password
from web.routes.instances import ChangeIpBody

TEST_PASSWORD = "test-admin-password-123"
FAKE_OLD_IP = "198.51.100.1"
FAKE_NEW_IP = "203.0.113.99"
FAKE_NAME = "AMD_2026-12-09"


def _read(rel):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


class ChangeIpReauthTestCase(unittest.TestCase):
    """API 测试基类：建 app、临时 DATA_DIR、只登录（不重新认证）。"""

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
        REAUTH.reset()
        for _target in (
                "oci.client.OCIClient.sdk_list_instances",
                "oci.client.OCIClient.sdk_list_boot_volumes",
                "oci.client.OCIClient.sdk_list_vnic_attachments"):
            _p = patch(_target, return_value=[])
            _p.start()
            self.addCleanup(_p.stop)
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        resp = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _reauth(self):
        resp = self.client.post("/api/auth/reauth",
                                json={"password": TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)

    def _mock_resolve(self):
        _p = patch("web.routes.instances.resolve_profile",
                   return_value=(MagicMock(), FAKE_COMPARTMENT))
        _p.start()
        self.addCleanup(_p.stop)


class TestChangeIpNoReauth(ChangeIpReauthTestCase):
    """换 IP 免重新认证（v2.43.7）：只登录就能换。"""

    def test_change_ip_without_reauth_200(self):
        self._mock_resolve()
        with patch("web.routes.instances.change_public_ip",
                   return_value={"new_ip": FAKE_NEW_IP, "attempts": 1,
                                 "matched": True,
                                 "tried_ips": [FAKE_NEW_IP]}) as mock_change, \
             patch("web.routes.instances.get_public_ip",
                   return_value=FAKE_OLD_IP):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/change-ip",
                json={"confirm": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json().get("ok"))
        self.assertEqual(r.json()["new_ip"], FAKE_NEW_IP)
        mock_change.assert_called_once()

    def test_change_ip_route_has_no_reauth_dependency(self):
        """change_ip 路由源码里不再挂 require_recent_auth；
        终止 / 批量两处仍挂着（防顺手拆错）。"""
        src = _read("web/routes/instances.py")

        def _route_block(pattern):
            start = src.index(pattern)
            end = src.index("@router.", start + 1)
            return src[start:end]

        change_ip = _route_block(
            '@router.post("/api/instances/{instance_id}/change-ip")')
        self.assertNotIn("Depends(require_recent_auth)", change_ip)
        for pattern in (
                '@router.post("/api/instances/batch")',
                '@router.post("/api/instances/{instance_id}/terminate")'):
            self.assertIn("require_recent_auth", _route_block(pattern))

    def test_dd_route_has_no_reauth_dependency(self):
        """一键 DD 路由源码里不再挂 require_recent_auth（2026-12-09 用户定：
        只留实例名确认，不再另输登录密码）；终止 / 批量仍挂着。"""
        src = _read("web/routes/instances.py")

        def _route_block(pattern):
            start = src.index(pattern)
            end = src.index("@router.", start + 1)
            return src[start:end]

        dd = _route_block(
            '@router.post("/api/instances/{instance_id}/dd")')
        self.assertNotIn("Depends(require_recent_auth)", dd)


class TestReauthCode(ChangeIpReauthTestCase):
    """受保护路由无新鲜认证时 403 + code=reauth_required。"""

    def test_terminate_without_reauth_403_with_code(self):
        r = self.client.post(
            f"/api/instances/{FAKE_INSTANCE}/terminate",
            json={"confirm": True, "confirm_name": FAKE_NAME})
        self.assertEqual(r.status_code, 403, r.text)
        body = r.json()
        self.assertEqual(body.get("code"), "reauth_required")
        self.assertIn("重新认证", body.get("error", ""))

    def test_batch_without_reauth_403_with_code(self):
        r = self.client.post(
            "/api/instances/batch",
            json={"action": "terminate", "instance_ids": [FAKE_INSTANCE],
                  "confirm": True})
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(r.json().get("code"), "reauth_required")

    def test_reauth_then_terminate_allowed(self):
        self._reauth()
        self._mock_resolve()
        with patch("web.routes.instances.get_instance",
                   return_value={"display-name": FAKE_NAME}), \
             patch("web.routes.instances.terminate_instance",
                   return_value=None):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/terminate",
                json={"confirm": True, "confirm_name": FAKE_NAME})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json().get("ok"))


class TestMaxRetries200(unittest.TestCase):
    """上限 50→200：边界值与报错文案。"""

    def test_change_ip_body_200_ok_201_rejected(self):
        body = ChangeIpBody(confirm=True, max_retries=200)
        self.assertEqual(body.max_retries, 200)
        # 默认值仍是 10。
        self.assertEqual(ChangeIpBody(confirm=True).max_retries, 10)
        for bad in (0, 201):
            with self.assertRaises(ValidationError, msg=str(bad)):
                ChangeIpBody(confirm=True, max_retries=bad)

    def test_change_public_ip_200_ok_201_and_0_rejected(self):
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_EPHEMERAL))
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                  max_retries=200)
        self.assertEqual(result["new_ip"], "198.51.100.10")
        for bad in (0, 201, -1):
            with self.assertRaises(ValueError, msg=str(bad)) as ctx:
                change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                 max_retries=bad)
            self.assertIn("1–200", str(ctx.exception))


class TestFrontendReauth(unittest.TestCase):
    """前端断言：弹框、i18n、接线、上限（读源码文本，不跑浏览器）。"""

    def test_app_js_exports_reauth_helpers(self):
        src = _read("web/static/js/app.js")
        self.assertIn("reauthenticate: reauthenticate", src)
        self.assertIn("withReauth: withReauth", src)
        self.assertIn("promptPassword: promptPassword", src)
        self.assertIn("/api/auth/reauth", src)
        self.assertIn("noRedirect: true", src)
        self.assertIn("reauth_required", src)
        self.assertIn("function promptPassword", src)
        self.assertIn("function reauthenticate", src)
        self.assertIn("function withReauth", src)

    def test_i18n_reauth_keys_bilingual(self):
        src = _read("web/static/js/i18n.js")
        expected = {
            "app.reauth_title": ("重新认证", "Re-authentication"),
            "app.reauth_hint": ("该操作比较敏感，请重新输入登录密码确认身份。",
                                "This is a sensitive operation. "
                                "Please re-enter your login password "
                                "to confirm."),
            "app.reauth_password_ph": ("登录密码", "Login password"),
            "app.reauth_confirm": ("确认", "Confirm"),
            "app.reauth_failed": ("重新认证失败：{error}",
                                  "Re-authentication failed: {error}"),
            "app.reauth_empty": ("请输入登录密码",
                                 "Please enter your login password"),
        }
        for key, (zh, en) in expected.items():
            self.assertIn('"%s": { zh: "%s", en: "%s" }' % (key, zh, en),
                          src, key)
        self.assertIn(
            '"instances.change_ip_retries_invalid": '
            '{ zh: "重试次数须为 1–200 的整数", '
            'en: "Max attempts must be an integer between 1 and 200" }',
            src)

    def test_instances_js_wraps_sensitive_entries(self):
        src = _read("web/static/js/instances.js")
        # 三个敏感入口（批量、终止、换 IP）仍包 withReauth；一键 DD
        # 自 2026-12-09 起不再包（只留实例名确认）。
        self.assertGreaterEqual(
            src.count("MBot.withReauth(function () {"), 3)
        for url in ("/change-ip", "/terminate", "/dd",
                    "/api/instances/batch"):
            self.assertIn(url, src)
        # 上限校验是 200，旧的 50 不再出现。
        self.assertIn("retries > 200", src)
        self.assertNotIn("retries > 50", src)
        self.assertNotIn("1–50", src)

    def test_instances_html_max_200(self):
        src = _read("web/templates/instances.html")
        self.assertIn('id="change-ip-max-retries" value="10" min="1" '
                      'max="200"', src)
        self.assertNotIn('id="change-ip-max-retries" value="10" min="1" '
                         'max="50"', src)


if __name__ == "__main__":
    unittest.main()
