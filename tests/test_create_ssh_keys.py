#!/usr/bin/env python3
"""创建表单 SSH 公钥三种填法测试（v2.39.0）。

- POST /api/ssh-keys/generate：真 ssh-keygen 生成 ed25519 密钥对
  （可用时用真的，不可用时 mock subprocess）；私钥只随响应返回
  一次，服务端不保存；须登录；ssh-keygen 不存在 / 生成失败报 500。
- 粘贴校验：合法 ed25519 / rsa 通过；垃圾、私钥、多行拒绝
  （后端 validate_ssh_public_key，POST /api/create 报 400）。
- 优先级：粘贴内容优先于文件路径（Grabber 拿到的启动 keys 文件
  里只有粘贴的公钥，没有文件里的）；两者都空就是不用公钥，后端
  不回退到部署配置的 keys 文件（GET /api/create/defaults 即使
  keys 文件存在也不返回路径）。
- DD payload：粘贴的公钥内容与文件里的 keys、guard 公钥合并去重
  后 DD 后补回；临时 .pub 文件 Grabber 读完即删。

测试只用假公钥与临时目录，不碰真实文件与真实凭据。
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.dd_init import validate_ssh_public_key
from oci.grabber import GrabResult
from web import config as web_config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import create as create_routes
from web.tasks import TASKS, _dd_security_payload, _pasted_ssh_keys_file, _run_grabber

TEST_PASSWORD = "test-password-123"

FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_IMAGE = "ocid1.image.oc1..testxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..testxxxx"

# 假公钥（一次性 ssh-keygen 生成的测试密钥对的公钥行，私钥已删；
# base64 体长度合规，能过 validate_ssh_public_key 的严格校验）。
PASTED_KEY = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILtRmZe4zsLNykOjwRi7"
              "yAq/v/+AiMGZ9pwnwcFdgkz7 pasted-key")
FILE_KEY = ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDJZvtVYS8OnYVlzXMILbC"
            "M+rITqYYwbd2e1O75K5ULoZu3u162W+bc/mArDw2noxcFXKAqxSJW928BQ"
            "PELOJDD2RzXOonOO9ZaurwCaNMocYrCfiEV5+7tNGYvzLPm1YWFL2pYND"
            "4PprfGzn+XjX5pm3AdS3/tR2F+ugLiVPGZCCzD/9xEYvgk/4MmnSWyMC"
            "UcG8AiKxT9eITWIFjCALxnZJcZ1enLtJ0mibr+ZrvfCfW2CUCB0dcl0N"
            "J+e7WdNgZiEaNhNRCcpOPPJlXbFIPGWVu85/IicDwHrOLLMaNhRMOJRk"
            "pt63ujkVE9JGQr0ksL9Zi4pnc+n9FgiKB/A8Bh file-key")
GARBAGE = "hello, this is not a public key"
PRIVATE_KEY = ("-----BEGIN OPENSSH PRIVATE KEY-----\n"
               "ZmFrZS1wcml2YXRlLWtleQ==\n"
               "-----END OPENSSH PRIVATE KEY-----")
MULTILINE_KEY = PASTED_KEY + "\n" + FILE_KEY

CREATE_BODY = {
    "shape": "VM.Standard.E2.1.Micro",
    "image_id": FAKE_IMAGE,
    "subnet_id": FAKE_SUBNET,
    "availability_domain": "AD-1",
    "display_name": "test-instance",
    "ssh_keys_file": "/tmp/test-keys.pub",
    "target_cpu": "7J13",
}


class CreateSshKeysTestCase(unittest.TestCase):
    """生成端点 + 粘贴校验 + 优先级 + 不用公钥不回退。"""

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
        # 后台看门狗自动安装线程可能在清理时写状态文件，忽略清理竞态。
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        self._cred_patcher = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._tmp.name, "instance_credentials.json"))
        self._cred_patcher.start()
        # 区域发现隔离到临时目录，不让活发现改写部署默认值。
        self._plans_patcher = patch(
            "tgbot.config.REGION_PLANS_FILE",
            os.path.join(self._tmp.name, "region_plans.json"))
        self._plans_patcher.start()
        self.addCleanup(self._plans_patcher.stop)
        self._discovered_patcher = patch(
            "tgbot.config.get_discovered_region_plan", return_value={})
        self._discovered_patcher.start()
        self.addCleanup(self._discovered_patcher.stop)
        # 主机无关：Web 测试里绝不真的调 OCI SDK。
        for _target in (
                "oci.client.OCIClient.sdk_list_instances",
                "oci.client.OCIClient.sdk_list_boot_volumes",
                "oci.client.OCIClient.sdk_list_vnic_attachments",
                "oci.client.OCIClient.sdk_list_subnets",
                "oci.client.OCIClient.sdk_list_availability_domains",
                "oci.client.OCIClient.sdk_list_images"):
            _p = patch(_target, return_value=[])
            _p.start()
            self.addCleanup(_p.stop)
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        # 创建任务测试测的是抢机/公钥流程本身，不是低权守卫（守卫由
        # IAM 测试覆盖），这里把守卫 mock 成通过（与 test_web_api
        # 的 TestCreateAndTasksApi 同款）。
        self._priv_patch = patch(
            "web.routes.create.require_privileged_profile",
            return_value={"role": "super_admin",
                          "role_label": "超级管理员",
                          "is_low_priv": False, "actor_known": True})
        self._priv_patch.start()
        self.addCleanup(self._priv_patch.stop)
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        # CSRF strict mode: TestClient sends no Origin by default, so
        # every /api/* write would 403; give both clients a same-site
        # Origin like a browser.
        self.client.headers.update({"Origin": "http://testserver"})
        self.anon.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        # 文件路径方式用的 keys 文件（与粘贴的公钥不同一把）。
        self._file_keys_path = os.path.join(self._tmp.name, "keys.pub")
        with open(self._file_keys_path, "w", encoding="utf-8") as f:
            f.write(FILE_KEY + "\n")

    def tearDown(self):
        for thread in threading.enumerate():
            if getattr(thread, "_target", None) is _run_grabber:
                thread.join(timeout=5.0)
        self._data_dir_patcher.stop()
        self._cred_patcher.stop()
        self._tmp.cleanup()

    def _wait_task_status(self, task_id, statuses, timeout=5.0):
        deadline = time.time() + timeout
        task = None
        while time.time() < deadline:
            r = self.client.get(f"/api/tasks/{task_id}")
            task = r.json()["task"]
            if task["status"] in statuses:
                return task
            time.sleep(0.05)
        return task

    def _create(self, **overrides):
        body = dict(CREATE_BODY)
        body.update(overrides)
        return self.client.post("/api/create", json=body)

    # ---- 生成端点 ----

    def test_generate_real_keygen(self):
        """真 ssh-keygen：返回合法 ed25519 公钥 + 私钥，两次结果不同。"""
        r1 = self.client.post("/api/ssh-keys/generate", json={})
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertTrue(d1["ok"])
        self.assertEqual(validate_ssh_public_key(d1["public_key"]),
                         d1["public_key"])
        self.assertTrue(d1["public_key"].startswith("ssh-ed25519 "))
        self.assertTrue(d1["private_key"].startswith(
            "-----BEGIN OPENSSH PRIVATE KEY-----"))
        r2 = self.client.post("/api/ssh-keys/generate", json={})
        self.assertNotEqual(d1["private_key"], r2.json()["private_key"])
        self.assertNotEqual(d1["public_key"], r2.json()["public_key"])

    def test_generate_requires_login(self):
        resp = self.anon.post("/api/ssh-keys/generate", json={})
        self.assertEqual(resp.status_code, 401)

    def test_generate_no_ssh_keygen_500(self):
        """ssh-keygen 不存在报 500 明文（mock which）。"""
        with patch("web.routes.create.shutil.which", return_value=None):
            r = self.client.post("/api/ssh-keys/generate", json={})
        self.assertEqual(r.status_code, 500)
        self.assertIn("ssh-keygen", r.json()["error"])

    def test_generate_keygen_failure_500(self):
        """ssh-keygen 返回非 0（mock subprocess.run）报 500。"""
        with patch.object(create_routes.subprocess, "run",
                          return_value=MagicMock(returncode=1, stdout="",
                                                 stderr="fail")):
            r = self.client.post("/api/ssh-keys/generate", json={})
        self.assertEqual(r.status_code, 500)

    def test_generate_timeout_500(self):
        """ssh-keygen 超时（mock 抛 TimeoutExpired）报 500。"""
        with patch.object(
                create_routes.subprocess, "run",
                side_effect=subprocess.TimeoutExpired("ssh-keygen", 30)):
            r = self.client.post("/api/ssh-keys/generate", json={})
        self.assertEqual(r.status_code, 500)

    # ---- 粘贴校验 ----

    def test_paste_validation_accepts_valid_keys(self):
        self.assertEqual(validate_ssh_public_key(PASTED_KEY), PASTED_KEY)
        self.assertEqual(validate_ssh_public_key(FILE_KEY), FILE_KEY)
        # 首尾空白容忍。
        self.assertEqual(
            validate_ssh_public_key("  " + PASTED_KEY + "  "), PASTED_KEY)

    def test_paste_validation_rejects_garbage_private_multiline(self):
        for bad in (GARBAGE, PRIVATE_KEY, MULTILINE_KEY, "", "ssh-ed25519",
                    "ssh-ed25519 !!!not-base64!!! x"):
            with self.assertRaises(ValueError, msg=bad[:30]):
                validate_ssh_public_key(bad)

    @patch("web.tasks.notify_boot_success",
           return_value={"telegram": True, "bark": False, "errors": []})
    @patch("web.tasks.wait_for_public_ip", return_value="203.0.113.10")
    @patch("web.tasks.Grabber")
    @patch("web.routes.create.can_launch", return_value=(True, "可以创建"))
    def test_create_rejects_invalid_pasted_key(self, mock_can,
                                               mock_grabber_cls, mock_ip,
                                               mock_notify):
        """POST /api/create 粘贴非法公钥报 400，Grabber 不启动。"""
        r = self._create(ssh_public_key=GARBAGE)
        self.assertEqual(r.status_code, 400)
        self.assertIn("SSH 公钥内容无效", r.json()["error"])
        mock_grabber_cls.assert_not_called()

    # ---- 优先级：内容优先于文件 ----

    @patch("web.tasks.notify_boot_success",
           return_value={"telegram": True, "bark": False, "errors": []})
    @patch("web.tasks.wait_for_public_ip", return_value="203.0.113.10")
    @patch("web.tasks.Grabber")
    @patch("web.routes.create.can_launch", return_value=(True, "可以创建"))
    def test_pasted_key_wins_over_file(self, mock_can, mock_grabber_cls,
                                       mock_ip, mock_notify):
        """粘贴内容 + 文件路径同时给：Grabber 启动 keys 里只有粘贴的，
        没有文件里的；临时 .pub 文件在 run() 结束后已删。"""
        seen = {}

        def _capture_run():
            path = mock_grabber_cls.call_args.args[7]
            seen["path"] = path
            with open(path, encoding="utf-8") as f:
                seen["content"] = f.read()
            return GrabResult(instance_id=FAKE_INSTANCE, attempts=1,
                              releases=0, elapsed_seconds=5.0)

        mock_grabber_cls.return_value.run.side_effect = _capture_run
        r = self._create(ssh_public_key=PASTED_KEY,
                         ssh_keys_file=self._file_keys_path)
        self.assertEqual(r.status_code, 200)
        self._wait_task_status(r.json()["task_id"], ("done", "failed"))
        self.assertIn("pasted-key", seen["content"])
        self.assertNotIn("file-key", seen["content"])
        # 临时 .pub 文件 Grabber 读完即删，不留在面板上。
        self.assertFalse(os.path.exists(seen["path"]))
        # 文件里的那把钥匙原文件不动。
        with open(self._file_keys_path, encoding="utf-8") as f:
            self.assertIn("file-key", f.read())

    @patch("web.tasks.notify_boot_success",
           return_value={"telegram": True, "bark": False, "errors": []})
    @patch("web.tasks.wait_for_public_ip", return_value="203.0.113.10")
    @patch("web.tasks.Grabber")
    @patch("web.routes.create.can_launch", return_value=(True, "可以创建"))
    def test_empty_keys_no_fallback(self, mock_can, mock_grabber_cls,
                                    mock_ip, mock_notify):
        """两者都空：Grabber 收到空串（不传 --ssh-authorized-keys-file），
        即使部署配置里有 keys 文件也不回退。"""
        mock_grabber_cls.return_value.run.return_value = GrabResult(
            instance_id=FAKE_INSTANCE, attempts=1, releases=0,
            elapsed_seconds=5.0)
        with patch.dict(os.environ,
                        {"MBOT_PLAN_SSH_KEYS_FILE": self._file_keys_path}):
            r = self._create(ssh_public_key="", ssh_keys_file="")
        self.assertEqual(r.status_code, 200)
        self._wait_task_status(r.json()["task_id"], ("done", "failed"))
        mock_grabber_cls.assert_called_once()
        self.assertEqual(mock_grabber_cls.call_args.args[7], "")

    def test_defaults_never_returns_ssh_keys_file(self):
        """v2.39.0：留空即不用公钥——即使 keys 文件存在，默认值接口
        也不返回路径；可用域/子网仍正常返回。"""
        with patch.dict(os.environ, {
                "MBOT_PLAN_AD": "test:AP-SINGAPORE-1-AD-1",
                "MBOT_PLAN_SUBNET_ID": FAKE_SUBNET,
                "MBOT_PLAN_SSH_KEYS_FILE": self._file_keys_path}):
            r = self.client.get("/api/create/defaults")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["ssh_keys_file"], "")
        self.assertFalse(body["ssh_keys_file_exists"])
        self.assertEqual(body["availability_domain"],
                         "test:AP-SINGAPORE-1-AD-1")
        self.assertEqual(body["subnet_id"], FAKE_SUBNET)

    # ---- 临时 .pub 文件生命周期 ----

    def test_pasted_keys_tempfile_lifecycle(self):
        """有内容：写进 0o600 临时 .pub，退出即删；无内容：yield None；
        非法内容：抛 ValueError，不建文件。"""
        with _pasted_ssh_keys_file(PASTED_KEY) as path:
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), PASTED_KEY)
        self.assertFalse(os.path.exists(path))
        with _pasted_ssh_keys_file("") as path:
            self.assertIsNone(path)
        with _pasted_ssh_keys_file("   ") as path:
            self.assertIsNone(path)
        with self.assertRaises(ValueError):
            with _pasted_ssh_keys_file(GARBAGE):
                pass

    # ---- DD payload ----

    def test_dd_payload_includes_pasted_key(self):
        """DD payload：内容公钥 + 文件里的 keys 合并去重后补回。"""
        _files, _combined, keys, user_keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", self._file_keys_path,
            ssh_public_keys=[PASTED_KEY])
        self.assertIn(PASTED_KEY, keys)
        self.assertIn(FILE_KEY, keys)
        self.assertIn(PASTED_KEY, user_keys)
        self.assertIn(FILE_KEY, user_keys)
        # 同一把钥匙内容与文件重复时只留一条。
        _files, _combined, keys2, user_keys2 = _dd_security_payload(
            None, self._file_keys_path,
            ssh_public_keys=[FILE_KEY, PASTED_KEY, PASTED_KEY])
        self.assertEqual(keys2.count(FILE_KEY), 1)
        self.assertEqual(keys2.count(PASTED_KEY), 1)
        self.assertEqual(user_keys2.count(FILE_KEY), 1)
        self.assertEqual(user_keys2.count(PASTED_KEY), 1)

    def test_dd_payload_no_keys_unchanged(self):
        """无内容、无文件：DD payload 不含用户公钥（原有流程不动）。"""
        _files, _combined, keys, user_keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", None, ssh_public_keys=[])
        self.assertNotIn(PASTED_KEY, keys)
        self.assertNotIn(FILE_KEY, keys)
        self.assertEqual(user_keys, [])
        _files, _combined, keys, user_keys = _dd_security_payload(None, None)
        self.assertNotIn(PASTED_KEY, keys)
        self.assertEqual(user_keys, [])

    def test_dd_payload_user_keys_exclude_guard_key(self):
        """P0-16 guard 公钥锁死漏洞：payload 返回的 user_keys 绝不含
        guard 公钥；只有 guard 时 user_keys 为空，关密码的判断不会
        被 guard 带偏。"""
        guard = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                 "guardkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa guard")
        with patch("web.tasks.get_guard_public_key",
                    return_value=guard):
            _files, _combined, keys, user_keys = _dd_security_payload(
                None, self._file_keys_path,
                ssh_public_keys=[PASTED_KEY])
            self.assertIn(guard, keys)
            self.assertIn(PASTED_KEY, keys)
            self.assertIn(FILE_KEY, keys)
            self.assertNotIn(guard, user_keys)
            self.assertIn(PASTED_KEY, user_keys)
            self.assertIn(FILE_KEY, user_keys)
            _files, _combined, keys, user_keys = _dd_security_payload(
                None, None)
            self.assertEqual(keys, [guard])
            self.assertEqual(user_keys, [])


if __name__ == "__main__":
    unittest.main()
