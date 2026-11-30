#!/usr/bin/env python3
"""实例初始开机密码接口（GET /api/instances/{id}/password）的测试。

密码只对单台实例显式请求才返回（管理员登录后可用）；列表与详情接口
都不带密码。测试用临时凭据库，不碰真实数据目录。
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from tgbot.instance_credentials import save_credential
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes.instances import format_instance
from web.tasks import TASKS

FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
TEST_PASSWORD = "test-admin-password"


class PasswordApiTestCase(unittest.TestCase):
    """密码接口测试基类：建 app、临时 DATA_DIR、临时凭据库、登录。"""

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
        self._cred_patcher = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._tmp.name, "instance_credentials.json"))
        self._cred_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        resp = self.client.post("/api/auth/login",
                                json={"username": "admin",
                                      "password": TEST_PASSWORD})
        assert resp.status_code == 200, resp.text

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._cred_patcher.stop()
        self._tmp.cleanup()


class TestInstancePasswordApi(PasswordApiTestCase):
    """GET /api/instances/{id}/password。"""

    def test_returns_false_when_no_credential(self):
        # S2: no plaintext, no 404 — the endpoint only reports whether a
        # password is saved. S2：不返明文也不 404，只报是否已存。
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertFalse(r.json()["has_root_password"])
        self.assertNotIn("root_password", r.json())

    def test_returns_true_when_stored_no_plaintext(self):
        # S2: a stored password only flips the boolean; the value itself is
        # never returned. S2：存了密码只翻布尔值，密码本身绝不返回。
        save_credential(FAKE_INSTANCE, "pw-test-123",
                        instance_name="AMD_2026-01-02")
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["has_root_password"])
        self.assertNotIn("root_password", body)
        self.assertNotIn("pw-test-123", json.dumps(body))

    def test_requires_admin_auth(self):
        r = self.anon.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 401)

    def test_detail_response_has_no_password(self):
        # Even with a stored password, the detail API must not leak it.
        # 即使存了密码，详情接口也不能把它带出来。
        save_credential(FAKE_INSTANCE, "pw-test-123",
                        instance_name="AMD_2026-01-02")
        detail = {"id": FAKE_INSTANCE, "display-name": "AMD_2026-01-02",
                  "shape": "VM.Standard.E2.1.Micro",
                  "lifecycle-state": "STOPPED",
                  "availability-domain": "AD-1",
                  "shape-config": {"ocpus": 1, "memory-in-gbs": 1},
                  "time-created": "2026-01-02T10:00:00.000Z"}
        extras = {"private_ip": None, "ipv6_addresses": [],
                  "boot_volume_size_gbs": 47, "boot_volume_id": None,
                  "boot_volume_vpus_per_gb": None,
                  "boot_volume_state": None,
                  "boot_volume_attachment_state": None}
        with patch("web.routes.instances.resolve_profile",
                   return_value=(MagicMock(),
                                 "ocid1.compartment.oc1..test")), \
                patch("web.routes.instances.get_instance",
                      return_value=detail), \
                patch("web.routes.instances._safe_public_ip",
                      return_value=None), \
                patch("web.routes.instances._detail_extras",
                      return_value=extras):
            r = self.client.get(f"/api/instances/{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 200)
        body = json.dumps(r.json())
        self.assertNotIn("root_password", body)
        self.assertNotIn("pw-test-123", body)

    def test_format_instance_has_no_password(self):
        inst = {"id": FAKE_INSTANCE, "display-name": "AMD_2026-01-02",
                "shape": "VM.Standard.E2.1.Micro",
                "lifecycle-state": "RUNNING",
                "time-created": "2026-01-02T10:00:00.000Z",
                "shape-config": {"ocpus": 1, "memory-in-gbs": 1}}
        out = format_instance(inst, "203.0.113.10", "ap-singapore-1")
        self.assertNotIn("root_password", out)
        self.assertNotIn("password", out)


class TestSaveInstancePasswordApi(PasswordApiTestCase):
    """POST /api/instances/{id}/password：卡片密码格填写/修改。"""

    def test_save_then_get_round_trip(self):
        r = self.client.post(
            f"/api/instances/{FAKE_INSTANCE}/password",
            json={"root_password": "pw-old-machine-1"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["has_root_password"])
        self.assertNotIn("root_password", r.json())
        self.assertNotIn("pw-old-machine-1", json.dumps(r.json()))

    def test_overwrite_existing_password(self):
        save_credential(FAKE_INSTANCE, "pw-first",
                        instance_name="AMD_2026-01-02")
        r = self.client.post(
            f"/api/instances/{FAKE_INSTANCE}/password",
            json={"root_password": "pw-second"})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertTrue(r.json()["has_root_password"])
        self.assertNotIn("root_password", r.json())

    def test_empty_password_rejected(self):
        for bad in ("", "   "):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/password",
                json={"root_password": bad})
            self.assertEqual(r.status_code, 400)
            self.assertFalse(r.json()["ok"])

    def test_requires_admin_auth(self):
        r = self.anon.post(
            f"/api/instances/{FAKE_INSTANCE}/password",
            json={"root_password": "pw-x"})
        self.assertEqual(r.status_code, 401)

    def test_demo_mode_refuses(self):
        with patch("web.routes.instances.demo_data.is_demo",
                   return_value=True):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/password",
                json={"root_password": "pw-x"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])


class TestDeleteInstancePasswordApi(PasswordApiTestCase):
    """DELETE /api/instances/{id}/password：卡片密码格删除按钮。

    只删面板与机器人共用凭据库里的条目；VPS 上的 root 密码不动，
    实例本身也不动（后端只删文件条目，不调任何 OCI 接口）。
    默认仍保存密码：新机开机照旧自动存，只删手动点的这一条。
    """

    def test_delete_removes_stored_password(self):
        save_credential(FAKE_INSTANCE, "pw-test-123",
                        instance_name="AMD_2026-01-02")
        r = self.client.delete(
            f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertFalse(r.json()["has_root_password"])

    def test_delete_when_nothing_saved_is_ok(self):
        # Idempotent: deleting a password that was never saved is fine.
        # 幂等：本来就没存过，删也返回成功。
        r = self.client.delete(
            f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])

    def test_requires_admin_auth(self):
        r = self.anon.delete(f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 401)

    def test_demo_mode_refuses(self):
        with patch("web.routes.instances.demo_data.is_demo",
                   return_value=True):
            r = self.client.delete(
                f"/api/instances/{FAKE_INSTANCE}/password")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])


if __name__ == "__main__":
    unittest.main()
