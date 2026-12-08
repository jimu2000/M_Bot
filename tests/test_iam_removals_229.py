#!/usr/bin/env python3
"""v2.29.0 L15 + A3 + A4 回归测试：移出组 / 删 Policy / 删组。

运行：python3 -m unittest tests.test_iam_removals_229 -v

约定：
  - OCI 层用 FakeCLI（绝不真调 OCI），调用方身份显式传入
    （protected_ocids + roles），不依赖磁盘名单状态。
  - Web 路由用 TestClient + mock（沿用 tests/test_web_iam.py 的
    约定：patch web.routes.iam 命名空间里的函数）。
  - 测试数据只用假 OCID，绝不出现真实值。
"""

import json
import os
import socket
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.iam import (
    add_user_to_group,
    delete_group,
    delete_policy,
    list_groups,
    list_policies,
    list_user_groups,
    remove_user_from_group,
)
from oci.iam_authz import IamAuthorizationError
from oci.iam_roles import (
    ROLES_STATUS_CORRUPT,
    ROLES_STATUS_MISSING,
    ROLES_STATUS_PRESENT,
    load_roles,
    load_roles_with_status,
    remove_role,
    set_role,
)
from oci.protected_admins import (
    ProtectedAdminError,
    save_protected_admin_ocids,
)
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import iam as iam_routes

_TENANCY = "ocid1.tenancy.oc1..testtenant1"
_SUPER = "ocid1.user.oc1..testsuper0001"
_IAM_ADMIN = "ocid1.user.oc1..testadmin0001"
_SUPER_BY_ROLE = "ocid1.user.oc1..testadmin0002"
_USER = "ocid1.user.oc1..testuser0001"
_USER2 = "ocid1.user.oc1..testuser0002"
_PROTECTED = frozenset({_SUPER})
_ADMIN_GROUP = {"id": "ocid1.group.oc1..admingrp01",
                "name": "Administrators"}
_DEV_GROUP = {"id": "ocid1.group.oc1..devgrp01",
              "name": "Developers"}
_POLICY = {"id": "ocid1.policy.oc1..testpol01",
           "name": "Test_Policy",
           "statements": ["Allow group Developers to read instances "
                          "in tenancy"]}


class FakeCLI:
    """最小 OCI 假客户端：SDK 组/成员 + CLI run。"""

    def __init__(self, groups=None, group_users=None, policies=None,
                 user_groups=None, fail_members=False):
        self.calls = []
        self.groups = groups if groups is not None else [
            dict(_ADMIN_GROUP), dict(_DEV_GROUP)]
        self.group_users = group_users or {}
        self.policies = policies if policies is not None else [
            dict(_POLICY)]
        self.user_groups = user_groups or {}
        self.fail_members = fail_members

    def sdk_list_groups(self, tenancy_id):
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id):
        if self.fail_members:
            raise RuntimeError("members lookup boom")
        return list(self.group_users.get(group_id, []))

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        cmd = args[:3]
        if cmd == ["iam", "user", "list-groups"]:
            user_id = args[args.index("--user-id") + 1]
            return {"data": list(self.user_groups.get(user_id, []))}
        if cmd == ["iam", "policy", "list"]:
            return {"data": list(self.policies)}
        if cmd in (["iam", "user", "remove-from-group"],
                   ["iam", "group", "add-user"],
                   ["iam", "policy", "delete"],
                   ["iam", "group", "delete"]):
            return {}
        raise AssertionError("unexpected CLI call: %r" % (args,))


def _admin_members(*user_ids):
    return [{"user-id": uid, "id": "ocid1.membership.oc1..m%s" % i}
            for i, uid in enumerate(user_ids)]


class TestRemoveUserFromGroup(unittest.TestCase):
    """oci/iam.remove_user_from_group。"""

    def test_remove_from_normal_group_as_iam_admin_ok(self):
        cli = FakeCLI()
        remove_user_from_group(
            cli, _USER, _DEV_GROUP["id"], group_name="Developers",
            tenancy_id=_TENANCY, caller_ocid=_IAM_ADMIN,
            protected_ocids=_PROTECTED,
            roles={_IAM_ADMIN: "iam_admin"})
        self.assertIn(["iam", "user", "remove-from-group",
                       "--user-id", _USER,
                       "--group-id", _DEV_GROUP["id"]], cli.calls)

    def test_remove_from_admin_group_as_iam_admin_refused(self):
        cli = FakeCLI()
        with self.assertRaises(IamAuthorizationError):
            remove_user_from_group(
                cli, _USER, _ADMIN_GROUP["id"],
                group_name="Administrators",
                tenancy_id=_TENANCY, caller_ocid=_IAM_ADMIN,
                protected_ocids=_PROTECTED,
                roles={_IAM_ADMIN: "iam_admin"})
        self.assertNotIn(["iam", "user", "remove-from-group"],
                         [c[:3] for c in cli.calls])

    def test_remove_last_admin_refused(self):
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_USER)})
        with self.assertRaises(RuntimeError) as ctx:
            remove_user_from_group(
                cli, _USER, _ADMIN_GROUP["id"],
                group_name="Administrators",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertIn("最后一个管理员", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_remove_non_last_admin_ok(self):
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_USER, _USER2)})
        remove_user_from_group(
            cli, _USER, _ADMIN_GROUP["id"],
            group_name="Administrators",
            tenancy_id=_TENANCY, caller_ocid=_SUPER,
            protected_ocids=_PROTECTED)
        self.assertEqual(len(cli.calls), 1)

    def test_remove_protected_target_refused(self):
        cli = FakeCLI()
        with self.assertRaises(ProtectedAdminError):
            remove_user_from_group(
                cli, _SUPER, _DEV_GROUP["id"], group_name="Developers",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_remove_unknown_group_refused(self):
        # 组名没传、tenancy 也没给：无法确认目标组是不是
        # Administrators，直接拒绝（不按普通组放行）。
        cli = FakeCLI()
        with self.assertRaises(ValueError):
            remove_user_from_group(
                cli, _USER, "ocid1.group.oc1..nosuchgrp",
                caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])
        # 组 OCID 不在租户组列表里：同样拒绝。
        with self.assertRaises(ValueError):
            remove_user_from_group(
                cli, _USER, "ocid1.group.oc1..nosuchgrp",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_remove_self_from_admin_group_refused(self):
        # 调用方自己是 super_admin（角色表登记，非受保护名单成员），
        # 把自己移出 Administrators 组会被拒绝（自毁管理入口）。
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_SUPER_BY_ROLE, _USER)})
        with self.assertRaises(ValueError) as ctx:
            remove_user_from_group(
                cli, _SUPER_BY_ROLE, _ADMIN_GROUP["id"],
                group_name="Administrators",
                tenancy_id=_TENANCY, caller_ocid=_SUPER_BY_ROLE,
                protected_ocids=_PROTECTED,
                roles={_SUPER_BY_ROLE: "super_admin"})
        self.assertIn("不能把自己移出", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_remove_resolves_group_name_from_tenancy(self):
        # group_name 没传、给了 tenancy：按组 OCID 查出是
        # Administrators，低权调用方仍被 super_admin 限制拦住
        # （先解析组名再授权，不存在“只传 group_id 绕过”的口子）。
        cli = FakeCLI()
        with self.assertRaises(IamAuthorizationError):
            remove_user_from_group(
                cli, _USER, _ADMIN_GROUP["id"],
                tenancy_id=_TENANCY, caller_ocid=_IAM_ADMIN,
                protected_ocids=_PROTECTED,
                roles={_IAM_ADMIN: "iam_admin"})
        self.assertEqual(cli.calls, [])


class TestDeletePolicy(unittest.TestCase):
    """oci/iam.delete_policy。"""

    def test_delete_as_super_admin_ok(self):
        cli = FakeCLI()
        delete_policy(cli, _TENANCY, _POLICY["id"], caller_ocid=_SUPER,
                      protected_ocids=_PROTECTED)
        self.assertIn(["iam", "policy", "delete",
                       "--policy-id", _POLICY["id"], "--force"],
                      cli.calls)

    def test_delete_missing_policy_refused(self):
        cli = FakeCLI()
        with self.assertRaises(ValueError):
            delete_policy(cli, _TENANCY, "ocid1.policy.oc1..nosuch",
                          caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        # 只做了存在性 list 查询，没有真正调 delete。
        self.assertNotIn(["iam", "policy", "delete"],
                         [c[:3] for c in cli.calls])

    def test_delete_as_iam_admin_refused(self):
        cli = FakeCLI()
        with self.assertRaises(IamAuthorizationError):
            delete_policy(cli, _TENANCY, _POLICY["id"],
                          caller_ocid=_IAM_ADMIN,
                          protected_ocids=_PROTECTED,
                          roles={_IAM_ADMIN: "iam_admin"})
        self.assertEqual(cli.calls, [])


class TestDeleteGroup(unittest.TestCase):
    """oci/iam.delete_group。"""

    def test_delete_empty_group_ok(self):
        cli = FakeCLI(group_users={})
        delete_group(cli, _TENANCY, _DEV_GROUP["id"], caller_ocid=_SUPER,
                     protected_ocids=_PROTECTED)
        self.assertIn(["iam", "group", "delete",
                       "--group-id", _DEV_GROUP["id"], "--force"],
                      cli.calls)

    def test_delete_admin_group_refused(self):
        cli = FakeCLI(group_users={})
        with self.assertRaises(ValueError) as ctx:
            delete_group(cli, _TENANCY, _ADMIN_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertIn("Administrators 组不能", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_delete_nonempty_group_refused(self):
        cli = FakeCLI(group_users={
            _DEV_GROUP["id"]: _admin_members(_USER, _USER2)})
        with self.assertRaises(ValueError) as ctx:
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertIn("还有 2 名成员", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_delete_members_lookup_failure_refused(self):
        # 成员查不到时不按“空组”放行（fail-closed）。
        cli = FakeCLI(fail_members=True)
        with self.assertRaises(RuntimeError):
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_delete_missing_group_refused(self):
        cli = FakeCLI()
        with self.assertRaises(ValueError):
            delete_group(cli, _TENANCY, "ocid1.group.oc1..nosuch",
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_delete_as_iam_admin_refused(self):
        cli = FakeCLI(group_users={})
        with self.assertRaises(IamAuthorizationError):
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_IAM_ADMIN,
                         protected_ocids=_PROTECTED,
                         roles={_IAM_ADMIN: "iam_admin"})
        self.assertEqual(cli.calls, [])


class TestListHelpers(unittest.TestCase):
    """list_groups / list_policies / list_user_groups。"""

    def test_list_groups_and_policies(self):
        cli = FakeCLI()
        self.assertEqual(list_groups(cli, _TENANCY), cli.groups)
        self.assertEqual(list_policies(cli, _TENANCY), cli.policies)

    def test_list_user_groups(self):
        cli = FakeCLI(user_groups={_USER: [dict(_DEV_GROUP)]})
        self.assertEqual(list_user_groups(cli, _USER), [_DEV_GROUP])

    def test_list_user_groups_protected_target_refused(self):
        cli = FakeCLI()
        with self.assertRaises(ProtectedAdminError):
            list_user_groups(cli, _SUPER, protected_ocids=_PROTECTED)


# ================= Web 路由 =================

TEST_PASSWORD = "test-password-123"
FAKE_TENANCY = _TENANCY
FAKE_USER = _USER
FAKE_USER_2 = _USER2


class IamRemovalsApiTestCase(unittest.TestCase):
    """Web IAM L15 路由测试基类（沿用 test_web_iam.py 的约定）。"""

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
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        self.client.post("/api/auth/reauth",
                         json={"password": TEST_PASSWORD})
        # 调用方 FAKE_USER_2 登记进临时受保护名单（超级管理员）。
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
        self.cli.sdk_list_users.return_value = []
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
            iam_routes, "get_profile_user_id", return_value=FAKE_USER_2)
        self._api_user_patch.start()
        self.addCleanup(self._api_user_patch.stop)
        self._fp_patch = patch.object(
            iam_routes, "get_profile_api_fingerprint",
            return_value="00:11:22:33:44:55:66:77:88:99:aa:bb:cc:dd:ee:ff")
        self._fp_patch.start()
        self.addCleanup(self._fp_patch.stop)


class TestListGroupsPoliciesApi(IamRemovalsApiTestCase):
    def test_list_groups(self):
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_DEV_GROUP)]) as mock_list:
            resp = self.client.get("/api/iam/groups?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["groups"][0]["name"], "Developers")
        mock_list.assert_called_once_with(self.cli, FAKE_TENANCY)

    def test_list_policies(self):
        with patch.object(iam_routes, "list_policies",
                          return_value=[dict(_POLICY)]) as mock_list:
            resp = self.client.get("/api/iam/policies?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["policies"][0]["name"], "Test_Policy")
        mock_list.assert_called_once_with(self.cli, FAKE_TENANCY)

    def test_list_user_groups(self):
        with patch.object(
                iam_routes, "list_user_groups",
                return_value=[dict(_DEV_GROUP)]) as mock_list:
            resp = self.client.get(
                "/api/iam/users/%s/groups?profile=DEFAULT" % FAKE_USER)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["groups"][0]["name"], "Developers")
        mock_list.assert_called_once_with(self.cli, FAKE_USER,
                                          caller_ocid=FAKE_USER_2)


class TestRemoveFromGroupApi(IamRemovalsApiTestCase):
    def test_remove_ok(self):
        # F1（v2.29.1）：路由层不再信任查询参数 group_name，一律按
        # group_id 向 OCI 查真实组名；核心函数只收到 group_id
        # （group_name=None，由核心函数按组 OCID 再解析一次）。
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_ADMIN_GROUP),
                                        dict(_DEV_GROUP)]), \
            patch.object(
                iam_routes, "remove_user_from_group",
                return_value={}) as mock_remove:
            resp = self.client.delete(
                "/api/iam/users/%s/groups/%s"
                "?profile=DEFAULT&group_name=Developers"
                % (FAKE_USER, _DEV_GROUP["id"]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        mock_remove.assert_called_once_with(
            self.cli, FAKE_USER, _DEV_GROUP["id"],
            group_name=None, tenancy_id=FAKE_TENANCY,
            caller_ocid=FAKE_USER_2)

    def test_remove_resolves_group_name_when_missing(self):
        # group_name 没传时路由先按组 OCID 查名字再调核心函数；
        # F1（v2.29.1）：核心函数只收到 group_id（group_name=None）。
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_ADMIN_GROUP),
                                        dict(_DEV_GROUP)]), \
            patch.object(iam_routes, "remove_user_from_group",
                         return_value={}) as mock_remove:
            resp = self.client.delete(
                "/api/iam/users/%s/groups/%s?profile=DEFAULT"
                % (FAKE_USER, _DEV_GROUP["id"]))
        self.assertEqual(resp.status_code, 200)
        mock_remove.assert_called_once_with(
            self.cli, FAKE_USER, _DEV_GROUP["id"],
            group_name=None, tenancy_id=FAKE_TENANCY,
            caller_ocid=FAKE_USER_2)

    def test_remove_unknown_group_400(self):
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_DEV_GROUP)]):
            resp = self.client.delete(
                "/api/iam/users/%s/groups/%s?profile=DEFAULT"
                % (FAKE_USER, "ocid1.group.oc1..nosuch"))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("找不到该组", resp.json()["error"])

    def test_remove_protected_target_400(self):
        # 目标是受保护账号（FAKE_USER_2 在名单里）：入口层直接拒绝。
        resp = self.client.delete(
            "/api/iam/users/%s/groups/%s"
            "?profile=DEFAULT&group_name=Developers"
            % (FAKE_USER_2, _DEV_GROUP["id"]))
        self.assertEqual(resp.status_code, 400)

    def test_remove_core_error_400(self):
        # F1（v2.29.1）：路由先按 group_id 向 OCI 查组名（须 mock
        # list_groups），再调核心函数；核心函数抛错仍映射成 400。
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_ADMIN_GROUP),
                                        dict(_DEV_GROUP)]), \
            patch.object(
                iam_routes, "remove_user_from_group",
                side_effect=ValueError("不能把该用户移出")):
            resp = self.client.delete(
                "/api/iam/users/%s/groups/%s"
                "?profile=DEFAULT&group_name=Developers"
                % (FAKE_USER, _DEV_GROUP["id"]))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("不能把该用户移出", resp.json()["error"])


class TestDeletePolicyGroupApi(IamRemovalsApiTestCase):
    def test_delete_policy_ok(self):
        with patch.object(iam_routes, "delete_policy",
                          return_value={}) as mock_delete:
            resp = self.client.delete(
                "/api/iam/policies/%s?profile=DEFAULT" % _POLICY["id"])
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        mock_delete.assert_called_once_with(
            self.cli, FAKE_TENANCY, _POLICY["id"],
            caller_ocid=FAKE_USER_2)

    def test_delete_group_ok(self):
        with patch.object(iam_routes, "delete_group",
                          return_value={}) as mock_delete:
            resp = self.client.delete(
                "/api/iam/groups/%s?profile=DEFAULT" % _DEV_GROUP["id"])
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        mock_delete.assert_called_once_with(
            self.cli, FAKE_TENANCY, _DEV_GROUP["id"],
            caller_ocid=FAKE_USER_2)

    def test_delete_policy_as_iam_admin_refused(self):
        # 调用方改成只登记了 iam_admin 的账号：删 Policy 只要
        # super_admin，角色层直接 400。
        roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        set_role(_IAM_ADMIN, "iam_admin", path=roles_path)
        with patch.dict(os.environ,
                        {"MBOT_IAM_ROLES_FILE": roles_path}), \
            patch.object(iam_routes, "get_profile_user_id",
                         return_value=_IAM_ADMIN), \
            patch.object(iam_routes, "delete_policy",
                         side_effect=AssertionError(
                             "低权调用方绝不能调删 Policy")):
            resp = self.client.delete(
                "/api/iam/policies/%s?profile=DEFAULT" % _POLICY["id"])
        self.assertEqual(resp.status_code, 400)

    def test_delete_group_as_iam_admin_refused(self):
        roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        set_role(_IAM_ADMIN, "iam_admin", path=roles_path)
        with patch.dict(os.environ,
                        {"MBOT_IAM_ROLES_FILE": roles_path}), \
            patch.object(iam_routes, "get_profile_user_id",
                         return_value=_IAM_ADMIN), \
            patch.object(iam_routes, "delete_group",
                         side_effect=AssertionError(
                             "低权调用方绝不能调删组")):
            resp = self.client.delete(
                "/api/iam/groups/%s?profile=DEFAULT" % _DEV_GROUP["id"])
        self.assertEqual(resp.status_code, 400)


# ================= A3：代理保存 DNS 失败直接拒绝 =================

class TestProxySaveFailClosed(unittest.TestCase):
    """v2.29.0 A3：set_proxy() 解析失败时拒绝保存（与 Bark 同款）。"""

    def test_dns_failure_refuses_save(self):
        from web.routes.settings import set_proxy

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch("web.config.DATA_DIR", tmp.name), \
            patch("socket.getaddrinfo",
                  side_effect=socket.gaierror("Name or service not known")):
            with self.assertRaises(ValueError) as ctx:
                set_proxy("http://proxy.example.invalid:8080")
            self.assertIn("解析失败", str(ctx.exception))
        self.assertFalse(
            os.path.exists(os.path.join(tmp.name, "oci_proxy.json")))

    def test_dns_success_still_saves(self):
        from web.routes.settings import set_proxy

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                          ("203.0.113.10", 8080))]
        with patch("web.config.DATA_DIR", tmp.name), \
            patch("socket.getaddrinfo", return_value=fake_addrinfo):
            self.assertEqual(
                set_proxy("http://proxy.example.com:8080"),
                "http://proxy.example.com:8080")
        with open(os.path.join(tmp.name, "oci_proxy.json"),
                  encoding="utf-8") as f:
            self.assertEqual(json.load(f)["proxy"],
                             "http://proxy.example.com:8080")


# ================= A4：损坏的计划文件触发时记失败任务 =================

class TestCorruptPlanRecordsFailure(unittest.TestCase):
    """v2.29.0 A4：grabber_plans.json 损坏时触发同样记一条 failed
    任务（此前只有 tampered 记，corrupt 静默跳过）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        self.addCleanup(self._data_dir_patcher.stop)
        from web.tasks import PLANS
        PLANS.reset()

    def test_corrupt_file_records_failure(self):
        from web.tasks import _run_plan_job

        with open(os.path.join(self._tmp.name, "grabber_plans.json"),
                  "w", encoding="utf-8") as f:
            f.write("{not valid json")
        with patch("web.tasks._record_plan_failure") as mock_record:
            _run_plan_job("p1")
        mock_record.assert_called_once()
        plan_id, message = mock_record.call_args[0]
        self.assertEqual(plan_id, "p1")
        self.assertIn("损坏", message)

    def test_tampered_file_still_records_failure(self):
        from web.tasks import _run_plan_job

        with open(os.path.join(self._tmp.name, "grabber_plans.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"version": 1, "plans": [],
                       "signature": "0" * 64}, f)
        with patch("web.tasks._record_plan_failure") as mock_record:
            _run_plan_job("p1")
        mock_record.assert_called_once()
        self.assertIn("验签失败", mock_record.call_args[0][1])


# ================= v2.29.1 F1：谎报 group_name =================

class TestGroupNameSpoofingCore(unittest.TestCase):
    """F1（v2.29.1）核心函数层：传入的 group_name 只作比对，
    与 OCI 真实组名不一致时直接拒绝，绝不拿传入名做授权判定。"""

    def test_add_admin_group_with_dev_name_refused(self):
        # group_id 是 Administrators 组、group_name 却谎称 Developers：
        # 以前直接拿传入名授权会按普通组放行，现在必须拒绝。
        cli = FakeCLI()
        with self.assertRaises(ValueError) as ctx:
            add_user_to_group(
                cli, _USER, _ADMIN_GROUP["id"], group_name="Developers",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertIn("不一致", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_remove_admin_group_with_dev_name_refused(self):
        cli = FakeCLI()
        with self.assertRaises(ValueError) as ctx:
            remove_user_from_group(
                cli, _USER, _ADMIN_GROUP["id"], group_name="Developers",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertIn("不一致", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_add_missing_group_name_still_resolves_from_oci(self):
        # group_name 缺省时仍按 OCI 解析：管理员组照样拦住低权调用方，
        # 普通组正常放行（解析发生在授权之前）。
        cli = FakeCLI()
        with self.assertRaises(IamAuthorizationError):
            add_user_to_group(
                cli, _USER, _ADMIN_GROUP["id"],
                tenancy_id=_TENANCY, caller_ocid=_IAM_ADMIN,
                protected_ocids=_PROTECTED,
                roles={_IAM_ADMIN: "iam_admin"})
        self.assertEqual(cli.calls, [])
        cli2 = FakeCLI()
        add_user_to_group(
            cli2, _USER, _DEV_GROUP["id"],
            tenancy_id=_TENANCY, caller_ocid=_IAM_ADMIN,
            protected_ocids=_PROTECTED,
            roles={_IAM_ADMIN: "iam_admin"})
        self.assertIn(["iam", "group", "add-user",
                       "--user-id", _USER,
                       "--group-id", _DEV_GROUP["id"]], cli2.calls)

    def test_add_unknown_group_with_tenancy_refused(self):
        # tenancy 能解析但组名确认不了（组不存在）时不按普通组放行。
        cli = FakeCLI()
        with self.assertRaises(ValueError):
            add_user_to_group(
                cli, _USER, "ocid1.group.oc1..nosuchgrp",
                group_name="Developers",
                tenancy_id=_TENANCY, caller_ocid=_SUPER,
                protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])


class TestGroupNameSpoofingApi(IamRemovalsApiTestCase):
    """F1（v2.29.1）路由层：请求传的 group_name 一律被忽略，
    真实组名按 group_id 向 OCI 查；核心函数只收到 group_id。"""

    def test_remove_ignores_lying_query_group_name(self):
        # group_id 是 Administrators 组、查询参数却谎称 Developers：
        # 路由按 OCID 查出真实组名是 Administrators，仍按管理员组
        # 授权（调用方是 super_admin，通过），响应里的组名也是
        # OCI 查出的真实组名。
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_ADMIN_GROUP),
                                        dict(_DEV_GROUP)]), \
            patch.object(iam_routes, "remove_user_from_group",
                         return_value={}) as mock_remove:
            resp = self.client.delete(
                "/api/iam/users/%s/groups/%s"
                "?profile=DEFAULT&group_name=Developers"
                % (FAKE_USER, _ADMIN_GROUP["id"]))
        self.assertEqual(resp.status_code, 200, resp.text)
        mock_remove.assert_called_once_with(
            self.cli, FAKE_USER, _ADMIN_GROUP["id"],
            group_name=None, tenancy_id=FAKE_TENANCY,
            caller_ocid=FAKE_USER_2)
        self.assertEqual(resp.json()["group_name"], "Administrators")

    def test_add_ignores_lying_body_group_name(self):
        with patch.object(iam_routes, "list_groups",
                          return_value=[dict(_ADMIN_GROUP),
                                        dict(_DEV_GROUP)]), \
            patch.object(iam_routes, "add_user_to_group",
                         return_value=None) as mock_add:
            resp = self.client.post(
                "/api/iam/users/%s/groups" % FAKE_USER,
                json={"profile": "DEFAULT",
                      "group_id": _ADMIN_GROUP["id"],
                      "group_name": "Developers"})
        self.assertEqual(resp.status_code, 200, resp.text)
        mock_add.assert_called_once_with(
            self.cli, FAKE_USER, _ADMIN_GROUP["id"],
            group_name=None, tenancy_id=FAKE_TENANCY,
            caller_ocid=FAKE_USER_2)
        self.assertEqual(resp.json()["group_name"], "Administrators")

    def test_add_lying_name_does_not_downgrade_admin_group(self):
        # 低权调用方谎称目标是 Developers 组：路由按 OCID 查出是
        # Administrators，仍按管理员组拒绝（400），绝不按普通组放行。
        roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        set_role(_IAM_ADMIN, "iam_admin", path=roles_path)
        with patch.dict(os.environ,
                        {"MBOT_IAM_ROLES_FILE": roles_path}), \
            patch.object(iam_routes, "get_profile_user_id",
                         return_value=_IAM_ADMIN), \
            patch.object(iam_routes, "list_groups",
                         return_value=[dict(_ADMIN_GROUP),
                                       dict(_DEV_GROUP)]), \
            patch.object(iam_routes, "add_user_to_group",
                         side_effect=AssertionError(
                             "低权调用方绝不能调加组")):
            resp = self.client.post(
                "/api/iam/users/%s/groups" % FAKE_USER,
                json={"profile": "DEFAULT",
                      "group_id": _ADMIN_GROUP["id"],
                      "group_name": "Developers"})
        self.assertEqual(resp.status_code, 400)


# ================= v2.29.1 F2：角色表损坏 =================

class TestCorruptRolesTable(unittest.TestCase):
    """F2（v2.29.1）：角色表文件损坏时 set_role / remove_role
    拒绝写盘，绝不拿损坏文件读出的空表覆盖清空全表。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "iam_roles.json")

    def _write_corrupt(self, content="{not valid json"):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(content)

    def test_load_roles_with_status(self):
        roles, status = load_roles_with_status(path=self.path)
        self.assertEqual((roles, status), ({}, ROLES_STATUS_MISSING))
        set_role(_USER, "iam_admin", path=self.path)
        roles, status = load_roles_with_status(path=self.path)
        self.assertEqual(status, ROLES_STATUS_PRESENT)
        self.assertEqual(roles, {_USER: "iam_admin"})
        self._write_corrupt()
        roles, status = load_roles_with_status(path=self.path)
        self.assertEqual((roles, status), ({}, ROLES_STATUS_CORRUPT))
        # load_roles 仍返回 {}（兼容旧调用），但写盘入口不再用它做依据。
        self.assertEqual(load_roles(path=self.path), {})

    def test_set_role_refuses_corrupt_file(self):
        set_role(_USER, "iam_admin", path=self.path)
        self._write_corrupt()
        with self.assertRaises(ValueError) as ctx:
            set_role(_USER2, "readonly", path=self.path)
        self.assertIn("已损坏", str(ctx.exception))
        # 损坏文件原样保留，没有被空表覆盖。
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{not valid json")

    def test_remove_role_refuses_corrupt_file(self):
        set_role(_USER, "iam_admin", path=self.path)
        self._write_corrupt()
        with self.assertRaises(ValueError) as ctx:
            remove_role(_USER, path=self.path)
        self.assertIn("已损坏", str(ctx.exception))
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{not valid json")

    def test_set_role_missing_file_still_creates(self):
        # 文件缺失 ≠ 损坏：首次登记正常新建文件。
        self.assertEqual(set_role(_USER, "readonly", path=self.path),
                         {_USER: "readonly"})
        self.assertEqual(load_roles(path=self.path),
                         {_USER: "readonly"})


class TestRolesApiCorruptTable(IamRemovalsApiTestCase):
    """F2/F3（v2.29.1）路由层：角色表损坏与写盘失败的异常状态。"""

    def _corrupt_roles_env(self):
        roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        with open(roles_path, "w", encoding="utf-8") as handle:
            handle.write("{not valid json")
        return patch.dict(os.environ,
                          {"MBOT_IAM_ROLES_FILE": roles_path})

    def test_list_roles_corrupt_returns_error_not_empty_table(self):
        # 损坏时明确返回异常状态，绝不把空表当成“没有登记任何角色”。
        with self._corrupt_roles_env():
            resp = self.client.get("/api/iam/roles")
        self.assertEqual(resp.status_code, 500)
        self.assertIn("已损坏", resp.json()["error"])
        self.assertNotIn("roles", resp.json())

    def test_set_role_corrupt_returns_400(self):
        with self._corrupt_roles_env():
            resp = self.client.post("/api/iam/roles/set", json={
                "ocid": FAKE_USER, "role": "iam_admin"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("已损坏", resp.json()["error"])

    def test_set_role_oserror_returns_500(self):
        # F3：save_roles 写盘抛 OSError 时返回 500 友好错误。
        with patch.object(iam_routes, "set_role",
                          side_effect=OSError("disk full")):
            resp = self.client.post("/api/iam/roles/set", json={
                "ocid": FAKE_USER, "role": "iam_admin"})
        self.assertEqual(resp.status_code, 500)
        self.assertIn("写盘", resp.json()["error"])


# ================= v2.29.1 F4：删 Policy / 删组进同一把锁 =================

class TestDeletePolicyGroupLock(IamRemovalsApiTestCase):
    """F4（v2.29.1）：删 Policy / 删组须进 _DELETE_USER_LOCK
    （与删用户 / 移出组同一把锁）。"""

    def _spy_lock(self, entered):
        real_lock = iam_routes._DELETE_USER_LOCK

        class _SpyLock:
            def __enter__(self):
                entered.append(True)
                return real_lock.__enter__()

            def __exit__(self, *exc):
                return real_lock.__exit__(*exc)

        return _SpyLock()

    def test_delete_policy_holds_delete_lock(self):
        entered = []
        with patch.object(iam_routes, "_DELETE_USER_LOCK",
                          self._spy_lock(entered)), \
            patch.object(iam_routes, "delete_policy",
                         return_value={}) as mock_delete:
            resp = self.client.delete(
                "/api/iam/policies/%s?profile=DEFAULT" % _POLICY["id"])
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(entered, "删 Policy 没有进 _DELETE_USER_LOCK")
        mock_delete.assert_called_once()

    def test_delete_group_holds_delete_lock(self):
        entered = []
        with patch.object(iam_routes, "_DELETE_USER_LOCK",
                          self._spy_lock(entered)), \
            patch.object(iam_routes, "delete_group",
                         return_value={}) as mock_delete:
            resp = self.client.delete(
                "/api/iam/groups/%s?profile=DEFAULT" % _DEV_GROUP["id"])
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(entered, "删组没有进 _DELETE_USER_LOCK")
        mock_delete.assert_called_once()


# ================= v2.29.1 F5：跨进程删除锁 =================

class TestDeleteLockCrossProcess(unittest.TestCase):
    """F5（v2.29.1）：_DELETE_USER_LOCK 须是跨进程锁（flock），
    不只是进程内线程锁——多 worker 下另一进程的并发删除也要串行。"""

    def test_lock_blocks_flock_from_another_fd(self):
        import fcntl

        lock = iam_routes._DELETE_USER_LOCK
        with lock:
            fd = os.open(lock._lock_path(), os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)

    def test_lock_file_is_stable(self):
        # 锁文件路径固定在 DATA_DIR 下，永久保留，不随请求删建
        # （删锁文件会破坏其他进程正持有的 flock）。
        lock = iam_routes._DELETE_USER_LOCK
        with lock:
            first = lock._lock_path()
            self.assertTrue(os.path.exists(first))
        with lock:
            self.assertEqual(lock._lock_path(), first)
            self.assertTrue(os.path.exists(first))


if __name__ == "__main__":
    unittest.main()
