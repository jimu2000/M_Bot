#!/usr/bin/env python3
"""GitHub v2.27.0 第五份审计（工作组 A：IAM 认证核心）的回归测试。

覆盖 H1 / H2 / H3 / M4 / M5 / L12 / L13 / L14（v2.27.2）：
  - H1：受保护名单损坏/缺失且无 bootstrap 开关时，角色解析 /
    管理员操作授权 / 能力识别一律拒绝管理员操作；bootstrap 只
    允许显式开关 MBOT_PROTECTED_ADMINS_BOOTSTRAP=1，且名单文件
    一旦存在且非空就不再 bootstrap；损坏时开关也无效。
  - H2：调用方身份只用服务端绑定 profile 解析，请求里的 profile
    只用于选数据账号且必须在白名单内；Bot 切账号同样只允许白名
    单内的；MCP 工具的 profile 由服务端固定。
  - H3：GET /api/iam/users、/api/iam/protected-admins、
    /api/iam/capability 均有角色校验；current_api_user_id 只返
    回末 4 位；受保护名单仅 super_admin 可见。
  - M4：MCP 全部 6 个工具统一走角色校验（实例工具拒绝未知调用
    方，账单/CF 工具拒绝 Bot API 角色）。
  - M5：super_admin 专用的角色管理 API（GET /api/iam/roles 与
    POST /api/iam/roles/set，需 reauth，写操作记审计日志）。
  - L12：非超级管理员看到的 hidden_protected_count 一律为 0。
  - L13：Web 删除在锁内最后一次原子重查（重查变受保护时拒绝删除）。
  - L14：list_users 成功只记 can_list_users，不给 can_manage_users。

约定：全部用假 OCID/邮箱，绝不出现真实值；受保护名单与角色表
写进 tempfile 临时目录，并用 MBOT_PROTECTED_ADMINS_FILE /
MBOT_IAM_ROLES_FILE 环境变量指向它。

运行：python3 -m unittest tests.test_iam_audit_v2272 -v
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.iam_auth import detect_profile_capability
from oci.iam_authz import IamAuthorizationError, authorize_iam_action
from oci.iam_roles import (
    ROLE_READONLY,
    load_roles,
    resolve_actor_role,
    set_role,
)
from oci.protected_admins import (
    LIST_STATUS_CORRUPT,
    LIST_STATUS_MISSING,
    LIST_STATUS_PRESENT,
    caller_may_manage_admins,
    load_protected_admins_with_status,
    save_protected_admin_ocids,
)

PROTECTED = "ocid1.user.oc1..protected0001"
PROTECTED_2 = "ocid1.user.oc1..protected0002"
LOW_PRIV = "ocid1.user.oc1..lowpriv000001"
ORDINARY = "ocid1.user.oc1..ordinary00001"
NEW_USER = "ocid1.user.oc1..newuser00001"
FAKE_TENANCY = "ocid1.tenancy.oc1..testtenant1"
FAKE_GROUP = "ocid1.group.oc1..testgroup01"
FAKE_USERMGR_GROUP = "ocid1.group.oc1..usermgrgrp01"


def _env_for_list(path):
    """只指 MBOT_PROTECTED_ADMINS_FILE（不建角色表文件时角色表
    走默认路径——测试里不依赖它时无所谓；需要角色表时另指）。"""
    return patch.dict(os.environ,
                      {"MBOT_PROTECTED_ADMINS_FILE": path})


class _FakeCli:
    """detect 探测用的最小 mock：list_users 成功、list_groups 为空。"""

    def __init__(self):
        self.users = [{"id": ORDINARY, "name": "alice"}]
        self.groups = []
        self.group_users = {}

    def sdk_list_users(self, compartment_id, region=None):
        return list(self.users)

    def sdk_list_groups(self, tenancy_id, region=None):
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id, region=None):
        return list(self.group_users.get(group_id, []))


class ProtectedListStatusTestCase(unittest.TestCase):
    """H1：名单状态感知（缺失 / 损坏 / 存在）与 bootstrap 开关。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "protected_admins.json")
        self._env_patch = _env_for_list(self.path)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        # 默认：不开 bootstrap 开关。
        self._bootstrap_patch = patch.dict(os.environ)
        self._bootstrap_patch.start()
        os.environ.pop("MBOT_PROTECTED_ADMINS_BOOTSTRAP", None)
        self.addCleanup(self._bootstrap_patch.stop)

    def test_missing_file_status_and_fail_closed(self):
        ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_MISSING)
        self.assertEqual(ocids, frozenset())
        # 缺失且无 bootstrap 开关：三处一律拒绝管理员操作。
        self.assertEqual(resolve_actor_role(LOW_PRIV), ROLE_READONLY)
        self.assertFalse(caller_may_manage_admins(LOW_PRIV))
        cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                        caller_ocid=LOW_PRIV)
        self.assertFalse(cap.is_admin_profile)
        self.assertFalse(cap.can_manage_users)
        self.assertFalse(cap.capability_known)
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(LOW_PRIV, "create_user")

    def test_corrupt_file_status_and_fail_closed_even_with_bootstrap(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        self.assertEqual(ocids, frozenset())
        # 损坏：开关开了也无效，照样拒绝。
        with patch.dict(os.environ,
                        {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1"}):
            self.assertEqual(resolve_actor_role(LOW_PRIV), ROLE_READONLY)
            self.assertFalse(caller_may_manage_admins(LOW_PRIV))
            cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                            caller_ocid=LOW_PRIV)
            self.assertFalse(cap.is_admin_profile)
            with self.assertRaises(IamAuthorizationError):
                authorize_iam_action(LOW_PRIV, "create_user")

    def test_missing_file_with_bootstrap_allows_once(self):
        with patch.dict(os.environ,
                        {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1"}):
            self.assertEqual(resolve_actor_role(LOW_PRIV), "super_admin")
            self.assertTrue(caller_may_manage_admins(LOW_PRIV))
            cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                            caller_ocid=LOW_PRIV)
            self.assertTrue(cap.is_admin_profile)
            self.assertEqual(cap.source, "bootstrap")
            self.assertEqual(
                authorize_iam_action(LOW_PRIV, "create_user"),
                "super_admin")

    def test_present_nonempty_list_closes_bootstrap(self):
        save_protected_admin_ocids({PROTECTED}, self.path)
        ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_PRESENT)
        # 名单一旦非空，bootstrap 自动关闭：开关开了也不放行低权方。
        with patch.dict(os.environ,
                        {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1"}):
            self.assertEqual(resolve_actor_role(LOW_PRIV), ROLE_READONLY)
            self.assertFalse(caller_may_manage_admins(LOW_PRIV))
            cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                            caller_ocid=LOW_PRIV)
            self.assertFalse(cap.is_admin_profile)
            # 名单里的调用方仍是超级管理员。
            self.assertEqual(resolve_actor_role(PROTECTED), "super_admin")

    def test_present_empty_list_with_bootstrap_still_allows(self):
        save_protected_admin_ocids(set(), self.path)
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_PRESENT)
        with patch.dict(os.environ,
                        {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1"}):
            self.assertEqual(resolve_actor_role(LOW_PRIV), "super_admin")


class ProfileBindingTestCase(unittest.TestCase):
    """H2：服务端绑定 profile（纯函数层）。"""

    def test_caller_never_uses_request_profile(self):
        from oci.iam_profile_binding import (
            resolve_data_profile,
            server_bound_profile,
        )
        with patch.dict(os.environ):
            os.environ.pop("MBOT_IAM_PROFILE_ALLOWLIST", None)
            self.assertEqual(server_bound_profile("DEFAULT"), "DEFAULT")
            # 请求 profile 不是白名单问题时照常用作数据账号选择…
            profile, error = resolve_data_profile(
                "ACCOUNT2", "DEFAULT",
                configured_profiles={"DEFAULT", "ACCOUNT2"})
            self.assertIsNone(error)
            self.assertEqual(profile, "ACCOUNT2")
            # …但不在已配置账号里时拒绝。
            _profile, error = resolve_data_profile(
                "NOPE", "DEFAULT",
                configured_profiles={"DEFAULT", "ACCOUNT2"})
            self.assertIsNotNone(error)

    def test_allowlist_limits_data_profile_and_binding(self):
        from oci.iam_profile_binding import (
            resolve_data_profile,
            server_bound_profile,
        )
        with patch.dict(os.environ,
                        {"MBOT_IAM_PROFILE_ALLOWLIST": "API_USER_SG"}):
            self.assertEqual(server_bound_profile("DEFAULT"), "API_USER_SG")
            _profile, error = resolve_data_profile(
                "DEFAULT", "DEFAULT",
                configured_profiles={"DEFAULT", "API_USER_SG"})
            self.assertIsNotNone(error)
            profile, error = resolve_data_profile(
                "API_USER_SG", "DEFAULT",
                configured_profiles={"DEFAULT", "API_USER_SG"})
            self.assertIsNone(error)
            self.assertEqual(profile, "API_USER_SG")


class BotProfileAllowlistTestCase(unittest.TestCase):
    """H2 Bot 端：切账号只允许白名单内的 profile。"""

    def test_switch_rejected_outside_allowlist(self):
        from tgbot import config as bot_config
        from tgbot.services import set_current_profile
        context = SimpleNamespace(user_data={})
        # H2 契约：set_current_profile 切换前按磁盘重算账号表再校验，
        # 只 patch PROFILES 不够——须同时 patch _build_profiles，
        # 否则测试结果随运行机磁盘上的真实账号表而变（本地 ~/.oci/config
        # 仍有 DEFAULT/ACCOUNT2 会过，.160 测试副本已删管理员账号会挂）。
        profiles = {
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..aaa"},
            "ACCOUNT2": {"region": "us-sanjose-1",
                         "compartment_id": "ocid1.tenancy.oc1..bbb"},
        }
        with patch.dict(os.environ,
                        {"MBOT_IAM_PROFILE_ALLOWLIST": "DEFAULT"}), \
                patch.object(bot_config, "PROFILES", profiles), \
                patch.object(bot_config, "_build_profiles",
                             return_value=dict(profiles)):
            with self.assertRaises(ValueError):
                set_current_profile(context, "ACCOUNT2")
            self.assertNotIn("profile", context.user_data)
            # 白名单内的可以切（用真实已配置账号）。
            set_current_profile(context, "DEFAULT")
            self.assertEqual(context.user_data["profile"], "DEFAULT")

    def test_switch_allowed_without_allowlist(self):
        from tgbot.services import set_current_profile
        from tgbot import config as bot_config
        context = SimpleNamespace(user_data={})
        profiles = {
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..aaa"},
            "ACCOUNT2": {"region": "us-sanjose-1",
                         "compartment_id": "ocid1.tenancy.oc1..bbb"},
        }
        with patch.dict(os.environ):
            os.environ.pop("MBOT_IAM_PROFILE_ALLOWLIST", None)
            # 无白名单时允许切到任何已配置账号；测试环境默认只有
            # DEFAULT，故这里把 ACCOUNT2 也补进 PROFILES。
            # H2 契约：同时 patch _build_profiles，否则切换前的磁盘
            # 重算会按运行机真实账号表校验（见 test_switch_rejected_
            # outside_allowlist 注释）。
            with patch.object(bot_config, "PROFILES", profiles), \
                    patch.object(bot_config, "_build_profiles",
                                 return_value=dict(profiles)):
                set_current_profile(context, "ACCOUNT2")
            self.assertEqual(context.user_data["profile"], "ACCOUNT2")


FAKE_USERS_WEB = [
    {"id": PROTECTED, "name": "senior-admin",
     "email": "senior@example.com", "lifecycle-state": "ACTIVE",
     "time-created": "2026-01-01T00:00:00Z"},
    {"id": ORDINARY, "name": "alice", "email": "alice@example.com",
     "lifecycle-state": "ACTIVE", "time-created": "2026-01-02T00:00:00Z"},
]

WEB_TEST_PASSWORD = "audit-v2272-test-pw"


class IamWebAuditTestCase(unittest.TestCase):
    """H2/H3/M5/L12/L13：Web IAM 路由（TestClient + mock OCI）。"""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from web import config as web_config
        from web.app import create_app
        from web.auth import LOGIN_GUARD, SESSIONS, hash_password
        cls._data_tmp = tempfile.TemporaryDirectory()
        cls._data_patch = patch.object(
            web_config, "DATA_DIR", cls._data_tmp.name)
        cls._data_patch.start()
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(WEB_TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()
        cls.LOGIN_GUARD = LOGIN_GUARD
        cls.SESSIONS = SESSIONS
        cls.TestClient = TestClient

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._data_patch.stop()
        cls._data_tmp.cleanup()

    def setUp(self):
        from web.routes import iam as iam_routes
        self.iam_routes = iam_routes
        self.LOGIN_GUARD.reset()
        self.SESSIONS.reset()
        self.client = self.TestClient(self.app)
        # P1-14：CSRF 严格模式默认开启，写请求须带同站 Origin。
        self.client.headers.update({"Origin": "http://testserver"})
        resp = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": WEB_TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        # 像浏览器一样取与会话绑定的 CSRF token，后续写请求自动带上。
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        resp = self.client.post(
            "/api/auth/reauth",
            json={"password": WEB_TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._list_path = os.path.join(self._tmp.name,
                                       "protected_admins.json")
        save_protected_admin_ocids({PROTECTED}, self._list_path)
        self._roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        self._env_patch = patch.dict(
            os.environ,
            {"MBOT_PROTECTED_ADMINS_FILE": self._list_path,
             "MBOT_IAM_ROLES_FILE": self._roles_path})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.caller = LOW_PRIV
        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self.cli.sdk_list_users.return_value = list(FAKE_USERS_WEB)
        self.cli.sdk_list_groups.return_value = []
        self.cli.sdk_list_group_users.return_value = []
        self._cli_patch = patch.object(
            iam_routes, "get_oci_client", return_value=self.cli)
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)
        self._tenancy_patch = patch.object(
            iam_routes, "get_profile_tenancy_id",
            return_value=FAKE_TENANCY)
        self._tenancy_patch.start()
        self.addCleanup(self._tenancy_patch.stop)
        self._api_user_patch = patch.object(
            iam_routes, "get_profile_user_id",
            side_effect=lambda profile="DEFAULT": self.caller)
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

    # ---- H2 ----
    def test_caller_identity_ignores_request_profile(self):
        # _caller_ocid 直接用服务端绑定 profile 解析：即使请求传
        # ACCOUNT2，解析用的 profile 参数仍是绑定值（这里用回显
        # mock 证明：返回的永远是绑定 profile 名，不是请求值）。
        with patch.object(
                self.iam_routes, "get_profile_user_id",
                side_effect=lambda profile="DEFAULT": profile):
            self.assertEqual(
                self.iam_routes._caller_ocid("ACCOUNT2"), "DEFAULT")
            self.assertEqual(
                self.iam_routes._caller_ocid(""), "DEFAULT")

    def test_unknown_data_profile_is_403(self):
        resp = self.client.get("/api/iam/users?profile=NO_SUCH_PROFILE")
        self.assertEqual(resp.status_code, 403)

    def test_bound_low_priv_caller_cannot_write_iam(self):
        # 面板只有低权账号时：绑定默认 profile 后，IAM 写接口正确
        # 表现为低权拒绝（不要把低权账号误判成管理员）。
        resp = self.client.post("/api/iam/users", json={
            "profile": "DEFAULT", "name": "u1",
            "email": "u1@example.com", "description": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("无权", resp.json()["error"])

    # ---- H3 ----
    def test_list_users_requires_list_role(self):
        # Bot API 角色连列表也不许看。
        set_role(LOW_PRIV, "bot_api", path=self._roles_path)
        resp = self.client.get("/api/iam/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        # 只读角色可以看；current_api_user_id 只返回末 4 位；
        # L12：非超级管理员的隐藏数为 0。
        set_role(LOW_PRIV, "readonly", path=self._roles_path)
        resp = self.client.get("/api/iam/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["current_api_user_id"], LOW_PRIV[-4:])
        self.assertNotIn(LOW_PRIV, resp.text)
        self.assertEqual([u["id"] for u in data["users"]], [ORDINARY])
        self.assertEqual(data["hidden_protected_count"], 0)

    def test_protected_admins_only_super_admin(self):
        resp = self.client.get("/api/iam/protected-admins")
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn(PROTECTED, resp.text)
        self.caller = PROTECTED
        resp = self.client.get("/api/iam/protected-admins")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)

    def test_capability_minimal_for_non_super_admin(self):
        # Bot API 角色拒绝。
        set_role(LOW_PRIV, "bot_api", path=self._roles_path)
        resp = self.client.get("/api/iam/capability?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        # IAM 低权管理员可以看，但 groups 被置空（最小必要信息）。
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_USERMGR_GROUP, "name": "MBOT_User_Managers"}]
        self.cli.sdk_list_group_users.return_value = [
            {"user-id": LOW_PRIV}]
        resp = self.client.get("/api/iam/capability?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["groups"], [])
        self.assertEqual(data["role"], "iam_admin")
        self.assertTrue(data["can_manage_users"])

    # ---- M5 ----
    def test_roles_api_super_admin_only(self):
        # 只读调用方：读/写都拒绝。
        resp = self.client.get("/api/iam/roles")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/iam/roles/set", json={
            "ocid": ORDINARY, "role": "iam_admin"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(load_roles(path=self._roles_path)), 0)
        # 超级管理员：读空表、写一条、再改一次（旧角色回显）。
        self.caller = PROTECTED
        resp = self.client.get("/api/iam/roles")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 0)
        with self.assertLogs("web.routes.iam", level="WARNING") as logs:
            resp = self.client.post("/api/iam/roles/set", json={
                "ocid": ORDINARY, "role": "iam_admin"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["old_role"], None)
        self.assertEqual(resp.json()["ocid_suffix"], ORDINARY[-4:])
        self.assertTrue(any("角色变更" in line
                            for line in logs.output))
        resp = self.client.post("/api/iam/roles/set", json={
            "ocid": ORDINARY, "role": "readonly"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["old_role"], "iam_admin")
        resp = self.client.get("/api/iam/roles")
        self.assertEqual(resp.json()["roles"], [
            {"ocid_suffix": ORDINARY[-4:], "role": "readonly",
             "role_label": "只读用户"}])
        self.assertNotIn(ORDINARY, resp.text)

    def test_roles_api_rejects_bad_input_and_protected_target(self):
        self.caller = PROTECTED
        resp = self.client.post("/api/iam/roles/set", json={
            "ocid": "not-an-ocid", "role": "iam_admin"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/iam/roles/set", json={
            "ocid": ORDINARY, "role": "super_user"})
        self.assertEqual(resp.status_code, 400)
        # 受保护账号只能是 super_admin。
        resp = self.client.post("/api/iam/roles/set", json={
            "ocid": PROTECTED, "role": "iam_admin"})
        self.assertEqual(resp.status_code, 400)

    # ---- L13 ----
    def test_delete_final_recheck_inside_lock_refuses(self):
        # 删前最后一次原子重查变受保护 -> 拒绝删除，delete_user 不调用。
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        calls = {"n": 0}

        def _flipping_is_protected(user_id):
            calls["n"] += 1
            return calls["n"] >= 2  # 第一次（入口检查）放行，锁内重查拦住

        with patch.object(self.iam_routes, "is_protected_admin",
                          side_effect=_flipping_is_protected), \
            patch.object(self.iam_routes, "delete_user",
                         return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{ORDINARY}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("受保护", resp.json()["error"])
        mock_delete.assert_not_called()
        self.assertTrue(hasattr(self.iam_routes, "_DELETE_USER_LOCK"))


class McpFixedProfileTestCase(unittest.TestCase):
    """H2/M4：MCP profile 由服务端固定，6 个工具统一走角色校验。"""

    def setUp(self):
        import mcp_server
        self.mcp_server = mcp_server
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        list_path = os.path.join(self._tmp.name, "protected_admins.json")
        save_protected_admin_ocids({PROTECTED}, list_path)
        roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        set_role(LOW_PRIV, "readonly", path=roles_path)
        set_role("ocid1.user.oc1..botapi0000001", "bot_api",
                 path=roles_path)
        self._env_patch = patch.dict(os.environ, {
            "MBOT_PROTECTED_ADMINS_FILE": list_path,
            "MBOT_IAM_ROLES_FILE": roles_path})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.actor = LOW_PRIV
        self._actor_patch = patch.object(
            mcp_server, "get_profile_user_id",
            side_effect=lambda profile="DEFAULT": self.actor)
        self._actor_patch.start()
        self.addCleanup(self._actor_patch.stop)
        self._client_patch = patch.object(mcp_server, "OCIClient")
        self.mock_client_cls = self._client_patch.start()
        self.addCleanup(self._client_patch.stop)
        self.mock_client = self.mock_client_cls.return_value

    def test_caller_profile_argument_is_ignored(self):
        # v2.43.4：MCP 区域白名单未配置时只许默认区域；本用例传
        # us-sanjose-1 验 profile 被忽略，须先把该区域放进白名单，
        # 否则区域校验先拒掉、用例测不到 profile 忽略这一层。
        with patch.dict(os.environ, {"MBOT_OCI_REGION_ALLOWLIST":
                                     "ap-singapore-1,us-sanjose-1"}):
            with patch.object(self.mcp_server.oci_instance, "list_instances",
                              return_value=[]):
                result = self.mcp_server.oci_list_instances(
                    profile="ACCOUNT2", region="us-sanjose-1")
        self.assertTrue(result["ok"])
        # 调用方传 ACCOUNT2，实际建客户端仍用服务端固定 profile。
        self.mock_client_cls.assert_called_once_with(
            profile=self.mcp_server.DEFAULT_PROFILE,
            region="us-sanjose-1")

    def test_unknown_actor_denied_for_instance_tools(self):
        self.actor = None
        with patch.object(self.mcp_server.oci_instance, "list_instances",
                          return_value=[]) as mock_list:
            result = self.mcp_server.oci_list_instances()
        self.assertFalse(result["ok"])
        mock_list.assert_not_called()

    def test_bot_api_denied_for_cf_tools(self):
        self.actor = "ocid1.user.oc1..botapi0000001"
        fake_cf = SimpleNamespace(get_client=lambda: MagicMock())
        with patch.object(self.mcp_server, "cf_module", fake_cf):
            self.assertFalse(self.mcp_server.cf_list_zones()["ok"])
            self.assertFalse(
                self.mcp_server.cf_list_dns_records("zone-x")["ok"])

    def test_readonly_allowed_for_cf_tools(self):
        mock_cf_client = MagicMock()
        mock_cf_client.list_zones.return_value = []
        mock_cf_client.list_dns_records.return_value = []
        fake_cf = SimpleNamespace(get_client=lambda: mock_cf_client)
        with patch.object(self.mcp_server, "cf_module", fake_cf):
            self.assertTrue(self.mcp_server.cf_list_zones()["ok"])
            self.assertTrue(
                self.mcp_server.cf_list_dns_records("zone-x")["ok"])


if __name__ == "__main__":
    unittest.main()
