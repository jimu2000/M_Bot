#!/usr/bin/env python3
"""Web 面板 IAM 用户管理 API 的测试（TestClient + mock OCI/IAM）。

运行：python3 -m unittest tests.test_web_iam -v

约定：
  - IAM 函数 mock：patch web.routes.iam 命名空间里的 get_oci_client、
    get_profile_tenancy_id、get_profile_user_id、
    get_profile_api_fingerprint 与 oci.iam 的 create_user、
    create_bot_permission_user、create_api_key、delete_user、
    list_api_keys、delete_api_key、create_or_reset_ui_password、
    is_last_admin（iam.py 用 from-import，与 handlers_extra 的测试
    约定一致）。
  - 测试数据只用假 OCID/邮箱，绝不出现真实值。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.protected_admins import save_protected_admin_ocids
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import iam as iam_routes

TEST_PASSWORD = "test-pass-123"

FAKE_TENANCY = "ocid1.tenancy.oc1..testtenant1"
FAKE_USER = "ocid1.user.oc1..testuser0001"
FAKE_USER_2 = "ocid1.user.oc1..testuser0002"
FAKE_FINGERPRINT = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"

FAKE_USERS = [
    {"id": FAKE_USER, "name": "alice", "email": "alice@example.com",
     "lifecycle-state": "ACTIVE", "time-created": "2026-01-01T00:00:00Z"},
    {"id": FAKE_USER_2, "name": "bob", "email": "bob@example.com",
     "lifecycle-state": "ACTIVE", "time-created": "2026-01-02T00:00:00Z"},
]

FAKE_KEYS = [
    {"fingerprint": FAKE_FINGERPRINT, "lifecycle-state": "ACTIVE",
     "time-created": "2026-01-01T00:00:00Z"},
]

FAKE_PEM = ("-----BEGIN PRIVATE KEY-----\n"
            "ZmFrZS1rZXktY29udGVudA==\n"
            "-----END PRIVATE KEY-----\n")

FAKE_PUBLIC_PEM = ("-----BEGIN PUBLIC KEY-----\n"
                   "ZmFrZS1wdWJsaWMta2V5LWNvbnRlbnQ=\n"
                   "-----END PUBLIC KEY-----\n")


class IamApiTestCase(unittest.TestCase):
    """IAM API 测试基类：建 app、登录、mock OCI/IAM。"""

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
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        # P1-14：CSRF 严格模式默认开启，写请求须带同站 Origin。
        self.client.headers.update({"Origin": "http://testserver"})
        self.anon.headers.update({"Origin": "http://testserver"})
        self._login()
        # 敏感 IAM 写入口要求 10 分钟内重新认证过；基类登录后直接做一次，
        # 否则全部写测试都会被 require_recent_auth 以 403 拦下。
        self.client.post("/api/auth/reauth",
                         json={"password": TEST_PASSWORD})
        # v2.27.2 H1：名单缺失/损坏且无 bootstrap 开关时，调用方
        # 一律按只读处理（fail-closed），本文件的写测试此前靠
        # “空名单默认超级管理员”通过；现在把调用方 FAKE_USER_2
        # 登记进临时受保护名单（绝不写仓库里的 web/data/ 下），
        # 调用方仍是超级管理员，测的是各入口流程本身。
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._list_path = os.path.join(self._tmp.name,
                                       "protected_admins.json")
        save_protected_admin_ocids({FAKE_USER_2}, self._list_path)
        self._env_patch = patch.dict(
            os.environ,
            {"MBOT_PROTECTED_ADMINS_FILE": self._list_path})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self.cli.sdk_list_users.return_value = list(FAKE_USERS)
        self._cli_patch = patch.object(
            iam_routes, "get_oci_client", return_value=self.cli)
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)
        self._tenancy_patch = patch.object(
            iam_routes, "get_profile_tenancy_id",
            return_value=FAKE_TENANCY)
        self._tenancy_patch.start()
        self.addCleanup(self._tenancy_patch.stop)
        # 默认：目标用户不是当前 API 用户、不是最后一个管理员。
        self._api_user_patch = patch.object(
            iam_routes, "get_profile_user_id", return_value=FAKE_USER_2)
        self._api_user_patch.start()
        self.addCleanup(self._api_user_patch.stop)
        self._fp_patch = patch.object(
            iam_routes, "get_profile_api_fingerprint",
            return_value="00:11:22:33:44:55:66:77:88:99:aa:bb:cc:dd:ee:ff")
        self._fp_patch.start()
        self.addCleanup(self._fp_patch.stop)
        self._last_admin_patch = patch.object(
            iam_routes, "is_last_admin", return_value=False)
        self._last_admin_patch.start()
        self.addCleanup(self._last_admin_patch.stop)

    def _login(self, username="admin", password=None):
        if password is None:
            password = TEST_PASSWORD
        r = self.client.post("/api/auth/login",
                             json={"username": username,
                                   "password": password})
        if r.status_code == 200:
            # 像浏览器一样取与会话绑定的 CSRF token，后续写请求自动带上
            #（P1-14：CSRF 严格模式默认开启）。
            _csrf = self.client.get("/api/auth/csrf-token").json()
            if _csrf.get("csrfToken"):
                self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r


class TestListUsers(IamApiTestCase):
    def test_list_users(self):
        resp = self.client.get("/api/iam/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["users"]), 2)
        self.assertEqual(data["users"][0]["name"], "alice")
        # 返回当前 API 用户信息供审计使用；前端不据此隐藏重置按钮。
        # v2.27.2 H3：完整 OCID 不出响应，只返回末 4 位。
        self.assertEqual(data["current_api_user_id"], FAKE_USER_2[-4:])
        self.cli.sdk_list_users.assert_called_once_with(FAKE_TENANCY)

    def test_list_users_requires_login(self):
        resp = self.anon.get("/api/iam/users", follow_redirects=False)
        self.assertEqual(resp.status_code, 401)


class TestCreateUser(IamApiTestCase):
    def test_create_user(self):
        # 2026-01-06 审计跟进：普通入口只建用户，不加任何组——绝不
        # 再调 create_user_in_admin_group。
        created = dict(FAKE_USERS[0], name="carol",
                       email="carol@example.com")
        with patch.object(
                iam_routes, "create_user",
                return_value=created) as mock_create, \
            patch.object(
                iam_routes, "create_user_in_admin_group",
                side_effect=AssertionError(
                    "普通入口绝不能调 create_user_in_admin_group")):
            resp = self.client.post("/api/iam/users", json={
                "profile": "DEFAULT", "name": "carol",
                "email": "carol@example.com", "description": "test"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["user"]["name"], "carol")
        # 新用户不进任何组，无任何权限。
        self.assertFalse(resp.json()["admin_group"])
        self.assertIn("note", resp.json())
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_create.assert_called_once_with(
            self.cli, FAKE_TENANCY, "carol", "carol@example.com", "test",
            caller_ocid=FAKE_USER_2)

    def test_create_user_missing_fields(self):
        resp = self.client.post("/api/iam/users", json={
            "profile": "DEFAULT", "name": "", "email": ""})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("不能为空", resp.json()["error"])


class TestCreateAdmin(IamApiTestCase):
    """POST /api/iam/users/admin：新建高级管理员（独立接口）。"""

    def test_create_admin(self):
        created = dict(FAKE_USERS[0], name="carol",
                       email="carol@example.com")
        with patch.object(
                iam_routes, "create_user_in_admin_group",
                return_value={"user": created,
                              "group_id": "ocid1.group.oc1..bbbb",
                              "group_error": None}) as mock_create:
            resp = self.client.post("/api/iam/users/admin", json={
                "profile": "DEFAULT", "name": "carol",
                "email": "carol@example.com", "description": "test",
                "confirm": True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["user"]["name"], "carol")
        self.assertTrue(resp.json()["admin_group"])
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_create.assert_called_once_with(
            self.cli, FAKE_TENANCY, "carol", "carol@example.com", "test",
            caller_ocid=FAKE_USER_2)

    def test_create_admin_requires_confirm(self):
        """不显式确认 confirm=true 时拒绝，不调 OCI。"""
        with patch.object(
                iam_routes, "create_user_in_admin_group",
                side_effect=AssertionError(
                    "未确认时绝不能调建管理员")) as mock_create:
            resp = self.client.post("/api/iam/users/admin", json={
                "profile": "DEFAULT", "name": "carol",
                "email": "carol@example.com", "description": "test"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("确认", resp.json()["error"])
        mock_create.assert_not_called()

    def test_create_admin_group_add_failed_still_returns_user(self):
        """加组失败时用户已创建，响应带 group_error 如实说明。"""
        created = dict(FAKE_USERS[0], name="carol",
                       email="carol@example.com")
        with patch.object(
                iam_routes, "create_user_in_admin_group",
                return_value={"user": created, "group_id": None,
                              "group_error": "租户下找不到 Administrators 组"}):
            resp = self.client.post("/api/iam/users/admin", json={
                "profile": "DEFAULT", "name": "carol",
                "email": "carol@example.com", "description": "test",
                "confirm": True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertFalse(resp.json()["admin_group"])
        self.assertIn("Administrators", resp.json()["group_error"])


class TestCreateBotUser(IamApiTestCase):
    def test_create_bot_user_returns_pem_once(self):
        bot_result = {"user_id": FAKE_USER, "group_created": False,
                      "policy_created": False}
        key_result = {"fingerprint": FAKE_FINGERPRINT,
                      "private_key_pem": FAKE_PEM.encode("utf-8"),
                      "lifecycle_state": "ACTIVE"}
        with patch.object(iam_routes, "create_bot_permission_user",
                          return_value=bot_result), \
             patch.object(iam_routes, "create_api_key",
                          return_value=key_result):
            resp = self.client.post("/api/iam/users/bot",
                                    json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["user_name"], "api_user")
        self.assertEqual(data["private_key_pem"], FAKE_PEM)
        self.assertEqual(data["key"]["fingerprint"], FAKE_FINGERPRINT)
        # 新建用户随私钥一起返回 OCI 配置文件，可直接粘贴到添加租户。
        config = data["oci_config"]
        self.assertIn("[api_user]", config)
        self.assertIn("user=" + FAKE_USER, config)
        self.assertIn("fingerprint=" + FAKE_FINGERPRINT, config)
        self.assertIn("key_file=/root/oci_api_key.pem", config)
        self.assertIn("tenancy=" + FAKE_TENANCY, config)
        self.assertIn("region=ap-singapore-1", config)


class TestDeleteUser(IamApiTestCase):
    def test_delete_user(self):
        with patch.object(iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{FAKE_USER}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）；
        # M1：同时把 tenancy_id 传给核心函数做删前核实。
        mock_delete.assert_called_once_with(self.cli, FAKE_USER,
                                            caller_ocid=FAKE_USER_2,
                                            tenancy_id=FAKE_TENANCY)

    def test_delete_user_refuses_current_api_user(self):
        # 目标用户就是当前 profile 的 API 用户 -> 拒绝。
        # v2.27.2 H1：调用方 FAKE_USER 不在受保护名单里时授权层
        # 会先以只读拒绝；这里把授权 mock 成通过，测的是“禁删
        # 当前 API 用户”这道 guard 本身。
        with patch.object(iam_routes, "get_profile_user_id",
                          return_value=FAKE_USER), \
             patch.object(iam_routes, "authorize_iam_action",
                          return_value="super_admin"), \
             patch.object(iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{FAKE_USER}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("API 用户", resp.json()["error"])
        mock_delete.assert_not_called()

    def test_delete_user_refuses_last_admin(self):
        # 目标用户是 Administrators 组最后一个成员 -> 拒绝。
        with patch.object(iam_routes, "is_last_admin",
                          return_value=True), \
             patch.object(iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{FAKE_USER}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("最后一个管理员", resp.json()["error"])
        mock_delete.assert_not_called()


class TestApiKeys(IamApiTestCase):
    def test_list_keys(self):
        with patch.object(iam_routes, "list_api_keys",
                          return_value=list(FAKE_KEYS)):
            resp = self.client.get(
                f"/api/iam/users/{FAKE_USER}/keys?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["keys"]), 1)
        self.assertEqual(data["keys"][0]["fingerprint"], FAKE_FINGERPRINT)

    def test_create_key_returns_pem_once(self):
        key_result = {"fingerprint": FAKE_FINGERPRINT,
                      "private_key_pem": FAKE_PEM.encode("utf-8"),
                      "lifecycle_state": "ACTIVE"}
        with patch.object(iam_routes, "create_api_key",
                          return_value=key_result):
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/keys",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["private_key_pem"], FAKE_PEM)
        self.assertEqual(data["key"]["fingerprint"], FAKE_FINGERPRINT)
        # 新增 Key 随私钥一起返回 OCI 配置文件，段名用 IAM 用户名。
        config = data["oci_config"]
        self.assertIn("[alice]", config)
        self.assertIn("user=" + FAKE_USER, config)
        self.assertIn("fingerprint=" + FAKE_FINGERPRINT, config)
        self.assertIn("tenancy=" + FAKE_TENANCY, config)
        self.assertIn("region=ap-singapore-1", config)

    def test_delete_key(self):
        with patch.object(iam_routes, "delete_api_key",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{FAKE_USER}/keys/{FAKE_FINGERPRINT}"
                "?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_delete.assert_called_once_with(
            self.cli, FAKE_USER, FAKE_FINGERPRINT,
            caller_ocid=FAKE_USER_2)

    def test_delete_key_refuses_current_api_key(self):
        # 目标 Key 就是当前 profile 正在用的密钥 -> 拒绝。
        # v2.27.2 H1：调用方 FAKE_USER 不在受保护名单里时授权层
        # 会先以只读拒绝；这里把授权 mock 成通过，测的是“禁删
        # 当前签名密钥”这道 guard 本身。
        with patch.object(iam_routes, "get_profile_user_id",
                          return_value=FAKE_USER), \
             patch.object(iam_routes, "get_profile_api_fingerprint",
                          return_value=FAKE_FINGERPRINT), \
             patch.object(iam_routes, "authorize_iam_action",
                          return_value="super_admin"), \
             patch.object(iam_routes, "delete_api_key",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{FAKE_USER}/keys/{FAKE_FINGERPRINT}"
                "?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("API Key", resp.json()["error"])
        mock_delete.assert_not_called()


class TestUploadUserKey(IamApiTestCase):
    def test_upload_key_success(self):
        key_result = {"fingerprint": FAKE_FINGERPRINT,
                      "lifecycle_state": "ACTIVE"}
        with patch.object(iam_routes, "upload_api_key",
                          return_value=key_result) as mock_upload:
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/keys/upload",
                json={"profile": "DEFAULT",
                      "public_key": FAKE_PUBLIC_PEM})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["key"]["fingerprint"], FAKE_FINGERPRINT)
        # 端点先 strip 再传给 upload_api_key，末尾换行已被去掉。
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_upload.assert_called_once_with(
            self.cli, FAKE_USER, FAKE_PUBLIC_PEM.strip(),
            caller_ocid=FAKE_USER_2)

    def test_upload_key_empty_rejected(self):
        resp = self.client.post(
            f"/api/iam/users/{FAKE_USER}/keys/upload",
            json={"profile": "DEFAULT", "public_key": "  "})
        self.assertEqual(resp.status_code, 400)

    def test_upload_key_invalid_pem_rejected(self):
        with patch.object(iam_routes, "upload_api_key",
                          side_effect=ValueError("公钥必须是 PEM 格式")):
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/keys/upload",
                json={"profile": "DEFAULT", "public_key": "not a pem"})
        self.assertEqual(resp.status_code, 400)

    def test_upload_key_requires_login(self):
        resp = self.anon.post(
            f"/api/iam/users/{FAKE_USER}/keys/upload",
            json={"profile": "DEFAULT", "public_key": FAKE_PUBLIC_PEM},
            follow_redirects=False)
        self.assertEqual(resp.status_code, 401)


class TestResetPassword(IamApiTestCase):
    def test_reset_password(self):
        with patch.object(iam_routes, "create_or_reset_ui_password",
                          return_value="TempPass123!") as mock_reset:
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/reset-password",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["password"], "TempPass123!")
        mock_reset.assert_called_once_with(
            self.cli, FAKE_USER, caller_ocid=FAKE_USER_2)

    def test_reset_password_allows_current_api_user_to_reach_oci(self):
        # 面板不再按当前 API 用户身份过滤；实际结果交给 OCI。
        # v2.27.2 H1：调用方 FAKE_USER 不在受保护名单里时授权层
        # 会先以只读拒绝；这里把授权 mock 成通过，测的是“重置
        # 自己密码不被面板预先拦截”本身。
        with patch.object(iam_routes, "get_profile_user_id",
                          return_value=FAKE_USER), \
             patch.object(iam_routes, "authorize_iam_action",
                          return_value="super_admin"), \
             patch.object(iam_routes, "create_or_reset_ui_password",
                          return_value="TempPass123!") as mock_reset:
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/reset-password",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["password"], "TempPass123!")
        # 该测试把 get_profile_user_id  mock 成 FAKE_USER，所以
        # caller_ocid 是 FAKE_USER（不是默认的 FAKE_USER_2）。
        mock_reset.assert_called_once_with(
            self.cli, FAKE_USER, caller_ocid=FAKE_USER)

    def test_reset_password_allows_console_disabled_user_to_reach_oci(self):
        # 面板不预检 capabilities；OCI 返回成功/失败由实际服务决定。
        disabled = dict(FAKE_USERS[0])
        disabled["capabilities"] = {"can-use-console-password": False}
        self.cli.sdk_list_users.return_value = [disabled, FAKE_USERS[1]]
        with patch.object(iam_routes, "create_or_reset_ui_password",
                          return_value="TempPass123!") as mock_reset:
            resp = self.client.post(
                f"/api/iam/users/{FAKE_USER}/reset-password",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 200)
        mock_reset.assert_called_once_with(
            self.cli, FAKE_USER, caller_ocid=FAKE_USER_2)


class TestAccountsPageIamSection(IamApiTestCase):
    def test_accounts_page_has_iam_section(self):
        resp = self.client.get("/accounts")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("IAM 用户管理", resp.text)
        self.assertIn("iam-profile", resp.text)
        self.assertIn("iam-users", resp.text)


if __name__ == "__main__":
    unittest.main()
