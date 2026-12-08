#!/usr/bin/env python3
"""低权 web 账号与 IAM 安全修复（v2.27.0）的新增测试。

覆盖任务 P0 中上一轮没做完的部分：
  - profile 能力识别（oci/iam_auth.detect_profile_capability）：
    按 OCI 返回的权限/组成员判断，失败时按低权处理（fail-closed）。
  - 账单读与 IAM 管权限分开授权（ACTION_READ_BILLING）。
  - 删除检查 fail-closed：is_last_admin 查询失败/组信息不全抛错；
    删前重查目标用户（verify_user_exists_for_delete）。
  - 核心函数第二道校验：update/delete/reset/key/upload/policy/MFA
    都走 authorize_iam_action，只读与 Bot API 角色拒绝。
  - Web 新端点：PATCH 改用户、POST 加组、DELETE 删 MFA、
    PUT 改 Policy、GET 能力矩阵；低权 profile 明确中文拒绝。
  - MCP 账单工具走同一授权（Bot API 角色拒绝）。
  - Bot“增加低权用户”入口（只读账单）。

运行：python3 -m unittest tests.test_iam_lowpriv -v

约定：全部用假 OCID/邮箱/组名，绝不出现真实值；受保护名单与
角色表写进 tempfile 临时目录，并用 MBOT_PROTECTED_ADMINS_FILE /
MBOT_IAM_ROLES_FILE 环境变量指向它。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.iam_auth import (
    ADMIN_PROFILE_REQUIRED_TEXT,
    InsufficientAdminProfileError,
    detect_profile_capability,
    require_admin_profile_capability,
    require_manage_users_capability,
)
from oci.iam_authz import (
    IamAuthorizationError,
    authorize_billing_read,
    authorize_iam_action,
)
from oci.iam_roles import set_role
from oci.protected_admins import (
    ProtectedAdminError,
    save_protected_admin_ocids,
)

# Placeholders (no real OCID in tests). 占位符（测试里不出现真实 OCID）。
PROTECTED = "ocid1.user.oc1..protected0001"
IAM_ADMIN = "ocid1.user.oc1..iamadmin00001"
READONLY = "ocid1.user.oc1..readonly00001"
BOT_API = "ocid1.user.oc1..botapi0000001"
ORDINARY = "ocid1.user.oc1..ordinary00001"
NEW_USER = "ocid1.user.oc1..newuser00001"
FAKE_TENANCY = "ocid1.tenancy.oc1..testtenant1"
FAKE_GROUP = "ocid1.group.oc1..testgroup01"
FAKE_ADMIN_GROUP = "ocid1.group.oc1..admingroup01"
FAKE_BILLING_GROUP = "ocid1.group.oc1..billinggrp01"
FAKE_USERMGR_GROUP = "ocid1.group.oc1..usermgrgrp01"
FAKE_POLICY = "ocid1.policy.oc1..testpolicy01"
FAKE_FP = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
FAKE_PUBLIC_PEM = ("-----BEGIN PUBLIC KEY-----\n"
                   "ZmFrZS1wdWJsaWMta2V5LWNvbnRlbnQ=\n"
                   "-----END PUBLIC KEY-----\n")


class _FakeCli:
    """mock OCIClient：sdk_* 返回预设值，run() 按命令分发。"""

    def __init__(self):
        self.run_calls = []
        self.groups = []
        self.group_users = {}
        self.users = []
        self.api_keys = []
        self.policies = []
        self.fail_list_users = False
        self.fail_list_groups = False

    def sdk_list_groups(self, tenancy_id, region=None):
        if self.fail_list_groups:
            raise RuntimeError("NotAuthorizedOrNotFound")
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id, region=None):
        return list(self.group_users.get(group_id, []))

    def sdk_list_api_keys(self, user_id, region=None):
        return list(self.api_keys)

    def sdk_list_users(self, compartment_id, region=None):
        if self.fail_list_users:
            raise RuntimeError("NotAuthorizedOrNotFound")
        return list(self.users)

    def run(self, args, timeout=None):
        self.run_calls.append(list(args))
        cmd = args[:3]
        if cmd == ["iam", "user", "create"]:
            return {"data": {"id": NEW_USER,
                             "name": args[args.index("--name") + 1]}}
        if cmd == ["iam", "group", "create"]:
            return {"data": {"id": FAKE_GROUP}}
        if cmd == ["iam", "policy", "list"]:
            return {"data": list(self.policies)}
        if cmd == ["iam", "policy", "create"]:
            return {"data": {"id": FAKE_POLICY}}
        if cmd == ["iam", "policy", "update"]:
            return {"data": {"id": FAKE_POLICY}}
        if cmd == ["iam", "user", "list-groups"]:
            return {"data": []}
        if cmd == ["iam", "group", "add-user"]:
            return None
        if cmd == ["iam", "user", "update"]:
            return {"data": {"id": args[args.index("--user-id") + 1]}}
        if cmd == ["iam", "user", "delete"]:
            return None
        if cmd == ["iam", "user", "api-key"]:
            return {"data": {"fingerprint": FAKE_FP}}
        if cmd == ["iam", "user", "ui-password"]:
            return {"data": {"password": "one-time-password"}}
        if cmd == ["iam", "mfa-totp-device", "delete"]:
            return None
        raise AssertionError(args)


def _env_with(protected, roles):
    """建临时受保护名单 + 角色表，返回 (tmpdir, env_patch)。"""
    tmp = tempfile.TemporaryDirectory()
    list_path = os.path.join(tmp.name, "protected_admins.json")
    save_protected_admin_ocids(set(protected), list_path)
    roles_path = os.path.join(tmp.name, "iam_roles.json")
    for ocid, role in roles.items():
        set_role(ocid, role, path=roles_path)
    env_patch = patch.dict(os.environ, {
        "MBOT_PROTECTED_ADMINS_FILE": list_path,
        "MBOT_IAM_ROLES_FILE": roles_path})
    return tmp, env_patch


class CapabilityTestCase(unittest.TestCase):
    """detect_profile_capability：按 OCI 返回判断，失败按低权处理。"""

    def setUp(self):
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly",
             BOT_API: "bot_api"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    def _cli_with_groups(self, caller, group_names):
        cli = _FakeCli()
        cli.users = [{"id": ORDINARY, "name": "alice"}]
        for name in group_names:
            gid = {"Administrators": FAKE_ADMIN_GROUP,
                   "MBOT_Billing_Readers": FAKE_BILLING_GROUP,
                   "MBOT_User_Managers": FAKE_USERMGR_GROUP}[name]
            cli.groups.append({"id": gid, "name": name})
            cli.group_users[gid] = [{"user-id": caller}]
        return cli

    def test_protected_caller_is_admin(self):
        cli = _FakeCli()
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=PROTECTED)
        self.assertTrue(cap.is_admin_profile)
        self.assertTrue(cap.can_manage_users)
        self.assertTrue(cap.can_read_billing)
        self.assertEqual(cap.source, "protected_list")

    def test_bootstrap_empty_list_is_admin(self):
        # v2.27.2 H1：空名单不再默认放行，只有显式 bootstrap 开关
        # MBOT_PROTECTED_ADMINS_BOOTSTRAP=1 才暂按管理员处理。
        tmp, env = _env_with(set(), {})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ,
                        {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1"}):
            cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                            caller_ocid=IAM_ADMIN)
        self.assertTrue(cap.is_admin_profile)
        self.assertEqual(cap.source, "bootstrap")

    def test_empty_list_without_bootstrap_is_low_priv(self):
        # v2.27.2 H1 回归：名单为空且未开 bootstrap 开关时，
        # detect 一律按低权处理（fail-closed）。
        tmp, env = _env_with(set(), {})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ):
            os.environ.pop("MBOT_PROTECTED_ADMINS_BOOTSTRAP", None)
            cap = detect_profile_capability(_FakeCli(), FAKE_TENANCY,
                                            caller_ocid=IAM_ADMIN)
        self.assertFalse(cap.is_admin_profile)
        self.assertFalse(cap.can_manage_users)
        self.assertFalse(cap.capability_known)

    def test_admin_group_member_is_admin(self):
        cli = self._cli_with_groups(IAM_ADMIN, ["Administrators"])
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=IAM_ADMIN)
        self.assertTrue(cap.is_admin_profile)
        self.assertEqual(cap.source, "admin_group")
        self.assertIn("Administrators", cap.groups)

    def test_user_manager_group_can_manage_users_not_admin(self):
        cli = self._cli_with_groups(IAM_ADMIN, ["MBOT_User_Managers"])
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=IAM_ADMIN)
        self.assertFalse(cap.is_admin_profile)
        self.assertTrue(cap.can_manage_users)
        self.assertFalse(cap.can_read_billing)

    def test_billing_group_can_read_billing_only(self):
        cli = self._cli_with_groups(READONLY, ["MBOT_Billing_Readers"])
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=READONLY)
        self.assertFalse(cap.is_admin_profile)
        self.assertTrue(cap.can_read_billing)
        # v2.27.2 L14：list_users 探测成功（mock 返回列表）只证明
        # 可读，不再直接给 can_manage_users；账单只读组没有管用户
        # 的组身份，所以 can_manage_users 为 False。
        self.assertTrue(cap.can_list_users)
        self.assertFalse(cap.can_manage_users)

    def test_probe_failure_is_low_priv_fail_closed(self):
        cli = _FakeCli()
        cli.fail_list_users = True
        cli.fail_list_groups = True
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=READONLY)
        self.assertFalse(cap.is_admin_profile)
        self.assertFalse(cap.can_manage_users)
        self.assertFalse(cap.can_read_billing)
        with self.assertRaises(InsufficientAdminProfileError) as ctx:
            require_admin_profile_capability(cap)
        self.assertIn("管理员 profile", str(ctx.exception))
        with self.assertRaises(InsufficientAdminProfileError):
            require_manage_users_capability(cap)

    def test_unknown_caller_is_low_priv(self):
        cap = detect_profile_capability(None, FAKE_TENANCY,
                                        caller_ocid=None, profile=None)
        self.assertFalse(cap.capability_known)
        self.assertFalse(cap.is_admin_profile)
        self.assertFalse(cap.can_manage_users)

    def test_to_dict_never_leaks_full_ocid(self):
        cli = _FakeCli()
        cap = detect_profile_capability(cli, FAKE_TENANCY,
                                        caller_ocid=PROTECTED)
        data = cap.to_dict()
        self.assertNotIn(PROTECTED, str(data))
        self.assertEqual(data["caller_ocid_suffix"], PROTECTED[-4:])


class BillingVsIamAuthzTestCase(unittest.TestCase):
    """账单读与 IAM 管权限分开授权（ACTION_READ_BILLING）。"""

    def setUp(self):
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly",
             BOT_API: "bot_api"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_readonly_can_read_billing_not_manage_users(self):
        self.assertEqual(authorize_billing_read(READONLY), "readonly")
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(READONLY, "create_user")
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(READONLY, "delete_user", ORDINARY)
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(READONLY, "manage_policy")

    def test_iam_admin_can_read_billing_and_manage_ordinary(self):
        self.assertEqual(authorize_billing_read(IAM_ADMIN), "iam_admin")
        self.assertEqual(
            authorize_iam_action(IAM_ADMIN, "create_user"), "iam_admin")
        # 但不能建管理员、不能管 Policy、不能管受保护名单/角色。
        for action in ("create_admin", "create_low_priv_user",
                       "create_bot_user", "manage_policy",
                       "manage_protected_list", "manage_roles"):
            with self.assertRaises(IamAuthorizationError, msg=action):
                authorize_iam_action(IAM_ADMIN, action)

    def test_bot_api_cannot_read_billing_or_list_users(self):
        with self.assertRaises(IamAuthorizationError):
            authorize_billing_read(BOT_API)
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(BOT_API, "list_users")
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(BOT_API, "read_billing")

    def test_super_admin_can_do_both(self):
        self.assertEqual(authorize_billing_read(PROTECTED), "super_admin")
        self.assertEqual(
            authorize_iam_action(PROTECTED, "manage_policy"),
            "super_admin")


class FailClosedDeleteTestCase(unittest.TestCase):
    """删除检查 fail-closed：查不到就拒绝，不放行。"""

    def test_is_last_admin_group_missing_raises(self):
        from oci.iam import is_last_admin
        cli = _FakeCli()
        cli.groups = []
        with self.assertRaises(RuntimeError) as ctx:
            is_last_admin(cli, FAKE_TENANCY, ORDINARY)
        self.assertIn("找不到", str(ctx.exception))

    def test_is_last_admin_query_failure_raises(self):
        from oci.iam import is_last_admin
        cli = _FakeCli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]

        def _boom(*args, **kwargs):
            raise RuntimeError("timeout")
        cli.sdk_list_group_users = _boom
        with self.assertRaises(RuntimeError):
            is_last_admin(cli, FAKE_TENANCY, ORDINARY)

    def test_is_last_admin_incomplete_member_raises(self):
        from oci.iam import is_last_admin
        cli = _FakeCli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        cli.group_users = {FAKE_ADMIN_GROUP: [{"id": "ocid1.membership.oc1..xxxx"}]}
        with self.assertRaises(RuntimeError) as ctx:
            is_last_admin(cli, FAKE_TENANCY, ORDINARY)
        self.assertIn("信息不全", str(ctx.exception))

    def test_is_last_admin_happy_paths(self):
        from oci.iam import is_last_admin
        cli = _FakeCli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        cli.group_users = {FAKE_ADMIN_GROUP: [{"user-id": ORDINARY}]}
        self.assertTrue(is_last_admin(cli, FAKE_TENANCY, ORDINARY))
        cli.group_users = {FAKE_ADMIN_GROUP: [{"user-id": ORDINARY},
                                              {"user-id": NEW_USER}]}
        self.assertFalse(is_last_admin(cli, FAKE_TENANCY, ORDINARY))

    def test_verify_user_exists_for_delete(self):
        from oci.iam import verify_user_exists_for_delete
        cli = _FakeCli()
        cli.users = [{"id": ORDINARY, "name": "alice"}]
        found = verify_user_exists_for_delete(cli, FAKE_TENANCY, ORDINARY)
        self.assertEqual(found["name"], "alice")
        with self.assertRaises(RuntimeError):
            verify_user_exists_for_delete(cli, FAKE_TENANCY, NEW_USER)
        cli.fail_list_users = True
        with self.assertRaises(RuntimeError):
            verify_user_exists_for_delete(cli, FAKE_TENANCY, ORDINARY)


class CoreSecondLayerTestCase(unittest.TestCase):
    """核心函数第二道校验：只读 / Bot API 角色直接调函数也被拦。"""

    def setUp(self):
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly",
             BOT_API: "bot_api"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_readonly_cannot_write(self):
        from oci.iam import (
            create_api_key,
            create_or_reset_ui_password,
            create_user,
            delete_api_key,
            delete_mfa_device,
            delete_user,
            update_user,
            upload_api_key,
        )
        cli = _FakeCli()
        cases = [
            (lambda: create_user(cli, FAKE_TENANCY, "u1", "u1@example.com",
                                 caller_ocid=READONLY), "create_user"),
            (lambda: update_user(cli, ORDINARY, description="x",
                                 caller_ocid=READONLY), "update_user"),
            (lambda: delete_user(cli, ORDINARY, caller_ocid=READONLY),
             "delete_user"),
            (lambda: create_or_reset_ui_password(cli, ORDINARY,
                                                 caller_ocid=READONLY),
             "reset_password"),
            (lambda: delete_api_key(cli, ORDINARY, FAKE_FP,
                                   caller_ocid=READONLY), "delete_api_key"),
            (lambda: upload_api_key(cli, ORDINARY, FAKE_PUBLIC_PEM,
                                    caller_ocid=READONLY), "upload_api_key"),
            (lambda: delete_mfa_device(cli, ORDINARY, "device-001",
                                      caller_ocid=READONLY), "delete_mfa"),
        ]
        for fn, name in cases:
            with self.assertRaises(IamAuthorizationError, msg=name):
                fn()
        self.assertEqual(cli.run_calls, [])

    def test_bot_api_cannot_create_user(self):
        from oci.iam import create_user
        with self.assertRaises(IamAuthorizationError):
            create_user(_FakeCli(), FAKE_TENANCY, "u1", "u1@example.com",
                        caller_ocid=BOT_API)

    def test_iam_admin_can_manage_ordinary_not_protected(self):
        from oci.iam import delete_user, update_user
        cli = _FakeCli()
        # M1：delete_user() 内部做删前核实与最后管理员检查，须给
        # tenancy_id 并让 fake CLI 返回目标用户与 Administrators
        # 组成员（目标不是最后一名管理员）。
        cli.users = [{"id": ORDINARY, "name": "alice"}]
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        cli.group_users = {FAKE_ADMIN_GROUP: [
            {"user-id": ORDINARY}, {"user-id": IAM_ADMIN}]}
        delete_user(cli, ORDINARY, caller_ocid=IAM_ADMIN,
                    tenancy_id=FAKE_TENANCY)
        self.assertEqual(cli.run_calls, [
            ["iam", "user", "delete", "--user-id", ORDINARY, "--force"]])
        update_user(cli, ORDINARY, description="x", caller_ocid=IAM_ADMIN)
        with self.assertRaises(ProtectedAdminError):
            delete_user(_FakeCli(), PROTECTED, caller_ocid=IAM_ADMIN)

    def test_create_api_key_still_blocked_for_protected(self):
        from oci.iam import create_api_key
        cli = _FakeCli()
        with self.assertRaises(ProtectedAdminError):
            create_api_key(cli, PROTECTED, caller_ocid=PROTECTED)
        self.assertEqual(cli.run_calls, [])

    def test_add_to_admin_group_super_only(self):
        from oci.iam import add_user_to_group
        # M1（v2.29.2）改预期：无 tenancy 时不再信任传入的组名，
        # 调用方必须传 tenancy_id，且组须在租户组列表里。
        cli = _FakeCli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        with self.assertRaises(IamAuthorizationError):
            add_user_to_group(cli, ORDINARY, FAKE_ADMIN_GROUP,
                              group_name="Administrators",
                              tenancy_id=FAKE_TENANCY,
                              caller_ocid=IAM_ADMIN,
                              protected_ocids=frozenset({PROTECTED}))
        cli2 = _FakeCli()
        cli2.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        add_user_to_group(cli2, ORDINARY, FAKE_ADMIN_GROUP,
                          group_name="Administrators",
                          tenancy_id=FAKE_TENANCY,
                          caller_ocid=PROTECTED,
                          protected_ocids=frozenset({PROTECTED}))
        self.assertEqual(len(cli2.run_calls), 1)

    def test_update_policy_super_only(self):
        from oci.iam import update_policy_statements
        cli = _FakeCli()
        cli.policies = [{"id": FAKE_POLICY, "name": "P1",
                         "statements": [], "version-date": "2026-01-01"}]
        with self.assertRaises(IamAuthorizationError):
            update_policy_statements(cli, FAKE_TENANCY, FAKE_POLICY,
                                     ["Allow group X to manage users in tenancy"],
                                     caller_ocid=IAM_ADMIN,
                                     protected_ocids=frozenset({PROTECTED}))
        result = update_policy_statements(
            cli, FAKE_TENANCY, FAKE_POLICY,
            ["Allow group X to read usage-report in tenancy"],
            caller_ocid=PROTECTED,
            protected_ocids=frozenset({PROTECTED}))
        self.assertEqual(result["policy_id"], FAKE_POLICY)
        self.assertIn(["iam", "policy", "update", "--policy-id",
                       FAKE_POLICY, "--statements",
                       '["Allow group X to read usage-report in tenancy"]',
                       "--version-date", "2026-01-01", "--force"],
                      cli.run_calls)

    def test_create_low_priv_user_super_only(self):
        from oci.iam import create_low_privilege_user
        with self.assertRaises(IamAuthorizationError):
            create_low_privilege_user(_FakeCli(), FAKE_TENANCY, "lp1",
                                      "lp1@example.com",
                                      caller_ocid=IAM_ADMIN,
                                      protected_ocids=frozenset({PROTECTED}))


class LowPrivPolicyDocTestCase(unittest.TestCase):
    """docs/low-priv-policy.md：只有占位符，没有真实值。"""

    def test_template_exists_and_placeholder_only(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "docs", "low-priv-policy.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("MBOT_Billing_Readers", text)
        self.assertIn("read usage-report in tenancy", text)
        self.assertIn("manage users in tenancy", text)
        # Allow 语句里绝不能有提权权限。
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("Allow group"):
                self.assertNotIn("manage groups", stripped, line)
                self.assertNotIn("manage policies", stripped, line)
                self.assertNotIn("manage all-resources", stripped, line)
        # 没有真实形态的 OCID（只有占位符 xxxx）。
        import re
        for ocid in re.findall(r"ocid1\.[A-Za-z0-9._-]+", text):
            self.assertIn("xxxx", ocid, ocid)


# ================= Web 面板新端点 =================

WEB_TEST_PASSWORD = "lowpriv-test-pw-123"

FAKE_USERS_WEB = [
    {"id": PROTECTED, "name": "senior-admin",
     "email": "senior@example.com", "lifecycle-state": "ACTIVE"},
    {"id": ORDINARY, "name": "alice", "email": "alice@example.com",
     "lifecycle-state": "ACTIVE"},
]


class LowPrivWebTestCase(unittest.TestCase):
    """Web 新端点 + 低权 profile 明确拒绝。"""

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
        cls.TestClient = TestClient

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._data_patch.stop()
        cls._data_tmp.cleanup()

    def setUp(self):
        from web.auth import LOGIN_GUARD, SESSIONS
        from web.routes import iam as iam_routes
        self.iam_routes = iam_routes
        LOGIN_GUARD.reset()
        SESSIONS.reset()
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
        # 敏感 IAM 写入口要求 10 分钟内重新认证过；登录后直接做一次。
        resp = self.client.post(
            "/api/auth/reauth",
            json={"password": WEB_TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly",
             BOT_API: "bot_api"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)
        self.caller = IAM_ADMIN
        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self.cli.sdk_list_users.return_value = list(FAKE_USERS_WEB)
        self.cli.sdk_list_groups.return_value = []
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

    def test_capability_endpoint_admin_vs_low_priv(self):
        # 受保护调用方：管理员 profile。
        self.caller = PROTECTED
        resp = self.client.get("/api/iam/capability?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["is_admin_profile"])
        self.assertTrue(data["can_manage_users"])
        self.assertTrue(data["can_read_billing"])
        self.assertNotIn(PROTECTED, resp.text)
        # IAM 低权管理员：不是管理员 profile；v2.27.2 L14：list 成功
        # 不再直接给 can_manage_users，这里把调用方放进
        # MBOT_User_Managers 组（真实管用户账号建时就会进这个组），
        # 能力才算能管普通用户。
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_USERMGR_GROUP, "name": "MBOT_User_Managers"}]
        self.cli.sdk_list_group_users.return_value = [
            {"user-id": IAM_ADMIN}]
        self.caller = IAM_ADMIN
        resp = self.client.get("/api/iam/capability?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["is_admin_profile"])
        self.assertTrue(data["can_manage_users"])
        self.assertEqual(data["role"], "iam_admin")

    def test_update_user_endpoint(self):
        # 只读角色不能改用户。
        self.caller = READONLY
        resp = self.client.patch(
            f"/api/iam/users/{ORDINARY}",
            json={"profile": "DEFAULT", "description": "new"})
        self.assertEqual(resp.status_code, 400)
        # IAM 低权管理员可以改普通用户（v2.27.2 L14：须在
        # MBOT_User_Managers 组里，list 成功本身不够）。
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_USERMGR_GROUP, "name": "MBOT_User_Managers"}]
        self.cli.sdk_list_group_users.return_value = [
            {"user-id": IAM_ADMIN}]
        self.caller = IAM_ADMIN
        with patch.object(self.iam_routes, "update_user",
                          return_value={"id": ORDINARY,
                                        "description": "new"}) as mock_upd:
            resp = self.client.patch(
                f"/api/iam/users/{ORDINARY}",
                json={"profile": "DEFAULT", "description": "new"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["ok"])
        mock_upd.assert_called_once()

    def test_add_to_group_admin_destination_refused_for_iam_admin(self):
        # F1（v2.29.1）：路由层不再信任请求体里的 group_name——真实
        # 组名按 group_id 向 OCI 查，所以这里先把 Administrators 组
        # 放进 mock 组列表；拒绝仍须来自“目标是管理员组”的授权，
        # 而不是“找不到该组”。
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        resp = self.client.post(
            f"/api/iam/users/{ORDINARY}/groups",
            json={"profile": "DEFAULT", "group_id": FAKE_ADMIN_GROUP,
                  "group_name": "Administrators"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Administrators", resp.json()["error"])
        # 普通组可以（v2.27.2 L14：调用方须在 MBOT_User_Managers
        # 组里才算能管用户，这里把 mock 组配好；F1：mock 组列表里
        # 同时要有目标组 MBOT_Billing_Readers，路由按 group_id 查
        # 真实组名时才能找到它）。
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_USERMGR_GROUP, "name": "MBOT_User_Managers"},
            {"id": FAKE_GROUP, "name": "MBOT_Billing_Readers"}]
        self.cli.sdk_list_group_users.return_value = [
            {"user-id": IAM_ADMIN}]
        with patch.object(self.iam_routes, "add_user_to_group",
                          return_value=None) as mock_add:
            resp = self.client.post(
                f"/api/iam/users/{ORDINARY}/groups",
                json={"profile": "DEFAULT", "group_id": FAKE_GROUP,
                      "group_name": "MBOT_Billing_Readers"})
        self.assertEqual(resp.status_code, 200, resp.text)
        mock_add.assert_called_once()

    def test_delete_mfa_endpoint(self):
        self.caller = READONLY
        resp = self.client.delete(
            f"/api/iam/users/{ORDINARY}/mfa/device-001?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.caller = IAM_ADMIN
        with patch.object(self.iam_routes, "delete_mfa_device",
                          return_value=None) as mock_del:
            resp = self.client.delete(
                f"/api/iam/users/{ORDINARY}/mfa/device-001?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200, resp.text)
        mock_del.assert_called_once()

    def test_update_policy_endpoint_super_only(self):
        # IAM 低权管理员不能改 Policy。
        resp = self.client.put(
            f"/api/iam/policies/{FAKE_POLICY}",
            json={"profile": "DEFAULT",
                  "statements": ["Allow group X to read usage-report in tenancy"]})
        self.assertEqual(resp.status_code, 400)
        # 超级管理员可以（mock 掉核心函数）。
        self.caller = PROTECTED
        with patch.object(
                self.iam_routes, "update_policy_statements",
                return_value={"policy_id": FAKE_POLICY,
                              "statements": ["Allow group X to read usage-report in tenancy"],
                              "version_date": "2026-01-01"}) as mock_upd:
            resp = self.client.put(
                f"/api/iam/policies/{FAKE_POLICY}",
                json={"profile": "DEFAULT",
                      "statements": ["Allow group X to read usage-report in tenancy"]})
        self.assertEqual(resp.status_code, 200, resp.text)
        mock_upd.assert_called_once()

    def test_delete_user_last_admin_query_failure_refused(self):
        # is_last_admin 抛错（查询失败）-> 400 明确拒绝，不放行。
        with patch.object(self.iam_routes, "is_last_admin",
                          side_effect=RuntimeError(
                              "无法确认目标用户是否为最后一名管理员")), \
             patch.object(self.iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{ORDINARY}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("无法确认", resp.json()["error"])
        mock_delete.assert_not_called()

    def test_delete_user_missing_from_fresh_list_refused(self):
        # 删前重查：目标不在 OCI 返回的最新列表里 -> 拒绝。
        self.cli.sdk_list_users.return_value = [
            {"id": PROTECTED, "name": "senior-admin"}]
        with patch.object(self.iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{ORDINARY}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        mock_delete.assert_not_called()

    def test_create_admin_role_super_but_profile_low_priv(self):
        # 角色是 super_admin（角色表登记），但 profile 不在受保护名单
        # 且不在 Administrators 组里 -> 能力识别拒绝，明确提示换
        # 管理员 profile（不是静默失败，也不是 OCI 原文）。
        set_role(IAM_ADMIN, "super_admin",
                 path=os.environ["MBOT_IAM_ROLES_FILE"])
        resp = self.client.post("/api/iam/users/admin", json={
            "profile": "DEFAULT", "name": "newadmin",
            "email": "new@example.com", "description": "x",
            "confirm": True})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("管理员 profile", resp.json()["error"])

    def test_create_user_profile_without_manage_users_refused(self):
        # 角色是 iam_admin，但 profile 的 list_users 探测被拒
        # （账单只读账号）-> 明确提示需要管用户权限的账号。
        self.cli.sdk_list_users.side_effect = RuntimeError(
            "NotAuthorizedOrNotFound")
        resp = self.client.post("/api/iam/users", json={
            "profile": "DEFAULT", "name": "u1",
            "email": "u1@example.com", "description": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("管理 IAM 用户权限", resp.json()["error"])


# ================= MCP 账单授权 =================

class McpBillingAuthzTestCase(unittest.TestCase):
    """MCP 账单工具走同一授权：Bot API 角色拒绝。"""

    def setUp(self):
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly",
             BOT_API: "bot_api"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)

    def _quota_ok(self, actor):
        import mcp_server
        with patch.object(mcp_server, "get_profile_user_id",
                          return_value=actor), \
             patch.object(mcp_server.oci_quota_mod, "get_a1_usage",
                          return_value={}), \
             patch.object(mcp_server.oci_quota_mod, "get_e2_usage",
                          return_value={}), \
             patch.object(mcp_server.oci_quota_mod,
                          "get_boot_volume_usage", return_value={}):
            return mcp_server.oci_quota(profile="DEFAULT")

    def test_bot_api_denied_quota(self):
        result = self._quota_ok(BOT_API)
        self.assertFalse(result["ok"])
        self.assertIn("无权", result["error"])

    def test_readonly_allowed_quota(self):
        result = self._quota_ok(READONLY)
        self.assertTrue(result["ok"])

    def test_no_iam_tools_still(self):
        import mcp_server
        names = [tool["name"] for tool in mcp_server.get_tools()]
        self.assertEqual(len(names), 6)
        for name in names:
            self.assertNotIn("iam", name)


# ================= Bot 低权用户入口 =================

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321


def _make_update(callback_data=None, text=None):
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    update.effective_message.text = text
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message = MagicMock()
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def _make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    return context


def _reply_text_of(update):
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


def _callbacks_of(markup):
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard
            for b in row]


class BotLowPrivTestCase(unittest.IsolatedAsyncioTestCase):
    """Bot 菜单 8：低权用户按钮只对超级管理员可见，确认执行走授权。"""

    def setUp(self):
        from tgbot import config as bot_config
        import tgbot.handlers_extra as he
        self.he = he
        self._tmp, self._env = _env_with(
            {PROTECTED},
            {IAM_ADMIN: "iam_admin", READONLY: "readonly"})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)
        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self._cli_patch = patch.object(bot_config, "get_oci_client",
                                       return_value=self.cli)
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)
        self.caller = READONLY
        self._profile_patch = patch.object(
            he, "get_current_profile", return_value="DEFAULT")
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._region_patch = patch.object(
            he, "get_current_region", return_value="ap-singapore-1")
        self._region_patch.start()
        self.addCleanup(self._region_patch.stop)
        self._tenancy_patch = patch.object(
            he, "get_profile_tenancy_id", return_value=FAKE_TENANCY)
        self._tenancy_patch.start()
        self.addCleanup(self._tenancy_patch.stop)
        self._api_user_patch = patch.object(
            he, "get_profile_user_id",
            side_effect=lambda profile="DEFAULT": self.caller)
        self._api_user_patch.start()
        self.addCleanup(self._api_user_patch.stop)

    async def test_lowpriv_button_hidden_from_readonly(self):
        update = _make_update(callback_data="o:users")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=[{"id": ORDINARY, "name": "alice",
                                         "email": "alice@example.com",
                                         "lifecycle-state": "ACTIVE"}]):
            await self.he.handle_users(update, context)
        mock = update.effective_message.reply_text
        _args, kwargs = mock.await_args_list[-1]
        self.assertNotIn("u:addlowpriv",
                         _callbacks_of(kwargs.get("reply_markup")))

    async def test_lowpriv_button_visible_to_super_admin(self):
        self.caller = PROTECTED
        update = _make_update(callback_data="o:users")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=[{"id": ORDINARY, "name": "alice",
                                         "email": "alice@example.com",
                                         "lifecycle-state": "ACTIVE"}]):
            await self.he.handle_users(update, context)
        mock = update.effective_message.reply_text
        _args, kwargs = mock.await_args_list[-1]
        self.assertIn("u:addlowpriv",
                      _callbacks_of(kwargs.get("reply_markup")))

    async def test_confirm_addlowpriv_blocked_for_readonly(self):
        update = _make_update(callback_data="c:addlowpriv:0")
        context = _make_context()
        context.user_data["iam_add_lowpriv_target"] = (
            "DEFAULT", "ap-singapore-1")
        context.user_data["add_lowpriv_user"] = {
            "name": "lp1", "email": "lp1@example.com"}
        with patch.object(
                self.he, "create_low_privilege_user",
                return_value={"groups": []}) as mock_create:
            handled = await self.he.handle_confirm(
                "addlowpriv", "0", update, context)
        self.assertTrue(handled)
        mock_create.assert_not_called()
        self.assertIn("无权", _reply_text_of(update))

    async def test_confirm_addlowpriv_works_for_super_admin(self):
        self.caller = PROTECTED
        update = _make_update(callback_data="c:addlowpriv:0")
        context = _make_context()
        context.user_data["iam_add_lowpriv_target"] = (
            "DEFAULT", "ap-singapore-1")
        context.user_data["add_lowpriv_user"] = {
            "name": "lp1", "email": "lp1@example.com"}
        with patch.object(
                self.he, "create_low_privilege_user",
                return_value={"groups": [
                    {"name": "MBOT_Billing_Readers",
                     "id": FAKE_BILLING_GROUP}],
                    "policies": []}) as mock_create:
            handled = await self.he.handle_confirm(
                "addlowpriv", "0", update, context)
        self.assertTrue(handled)
        mock_create.assert_called_once()
        _args, kwargs = mock_create.call_args
        self.assertTrue(kwargs["allow_billing_read"])
        self.assertFalse(kwargs["allow_manage_users"])
        self.assertIn("只读账单", _reply_text_of(update))


if __name__ == "__main__":
    unittest.main()
