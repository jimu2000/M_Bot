#!/usr/bin/env python3
"""SSH 公钥上传接口测试（POST /api/ssh-keys/upload）。

上传的 .pub 追加（去重）到面板服务器的 keys 文件，创建表单的
SSH 公钥路径指向的就是它。测试只用假公钥与临时目录，不碰真实
文件与真实凭据。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from web import config as web_config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import create as create_routes
from web.tasks import TASKS

TEST_PASSWORD = "test-admin-password"

KEY1 = b"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB test-key-1\n"
KEY2 = b"ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDAERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERERED test-key-2\n"
NOT_A_KEY = b"hello, this is not a public key\n"
PRIVATE_KEY = (b"-----BEGIN OPENSSH PRIVATE KEY-----\n"
               b"ZmFrZS1wcml2YXRlLWtleQ==\n"
               b"-----END OPENSSH PRIVATE KEY-----\n")


class SshKeysUploadTestCase(unittest.TestCase):
    """上传接口：写盘、追加去重、校验、登录。"""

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
        self._home = os.path.join(self._tmp.name, "home")
        os.makedirs(self._home)
        self._keys_path = os.path.join(self._home, "admin_ssh_keys.pub")
        self._patchers = [
            patch.dict(os.environ, {"HOME": self._home}),
            patch.dict("web.routes.create.PLAN_DEFAULTS",
                       {"ssh_keys_file": self._keys_path}),
            patch("web.config.DATA_DIR", self._tmp.name),
        ]
        for patcher in self._patchers:
            patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.anon.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._tmp.cleanup()

    def _upload(self, content, filename="id_ed25519.pub"):
        return self.client.post("/api/ssh-keys/upload",
                                files={"key_file": (filename, content)})

    def _read_keys(self):
        with open(self._keys_path, encoding="utf-8") as f:
            return f.read()

    def test_upload_creates_keys_file(self):
        resp = self._upload(KEY1)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["ssh_keys_file"], self._keys_path)
        self.assertEqual(data["added"], 1)
        self.assertEqual(data["total"], 1)
        self.assertIn("test-key-1", self._read_keys())
        # 权限 0600。
        self.assertEqual(os.stat(self._keys_path).st_mode & 0o777, 0o600)

    def test_upload_appends_and_dedups(self):
        self._upload(KEY1)
        resp = self._upload(KEY1 + KEY2)
        data = resp.json()
        self.assertTrue(data["ok"])
        # KEY1 已在文件里，只新增 KEY2。
        self.assertEqual(data["added"], 1)
        self.assertEqual(data["total"], 2)
        content = self._read_keys()
        self.assertEqual(content.count("test-key-1"), 1)
        self.assertIn("test-key-2", content)

    def test_upload_added_not_negative_with_dup_existing(self):
        # 旧文件已有同一公钥两行不同注释：再上传同一把 added=0，
        # 上传新把 added=1（先对 existing 按身份去重再算）。
        dup = KEY1.replace(b"test-key-1", b"other-comment")
        with open(self._keys_path, "wb") as f:
            f.write(KEY1 + dup)
        resp = self._upload(KEY1)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["added"], 0)
        self.assertEqual(data["total"], 1)
        resp = self._upload(KEY2)
        data = resp.json()
        self.assertEqual(data["added"], 1)
        self.assertEqual(data["total"], 2)

    def test_upload_rejects_non_key(self):
        resp = self._upload(NOT_A_KEY)
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(os.path.exists(self._keys_path))

    def test_upload_rejects_private_key(self):
        resp = self._upload(PRIVATE_KEY)
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(os.path.exists(self._keys_path))

    def test_upload_rejects_oversize(self):
        resp = self._upload(b"ssh-ed25519 " + b"A" * (16 * 1024))
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(os.path.exists(self._keys_path))

    def test_upload_requires_login(self):
        resp = self.anon.post("/api/ssh-keys/upload",
                              files={"key_file": ("id_ed25519.pub", KEY1)})
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(os.path.exists(self._keys_path))

    def test_parse_helpers(self):
        # _parse_ssh_public_keys：合法行提取、去重、私钥拒绝。
        keys, err = create_routes._parse_ssh_public_keys(KEY1 + KEY1)
        self.assertIsNone(err)
        self.assertEqual(len(keys), 1)
        keys, err = create_routes._parse_ssh_public_keys(b"")
        self.assertEqual(keys, [])
        self.assertIsNotNone(err)
        _, err = create_routes._parse_ssh_public_keys(PRIVATE_KEY)
        self.assertIn("私钥", err)


if __name__ == "__main__":
    unittest.main()
