#!/usr/bin/env python3
"""GitHub v2.27.0 第五份审计（2026-01-07）E 组回归测试。

覆盖：M1 delete_user() 核心函数内做删前核实与最后管理员检查、
M2 list_api_keys() 未知调用方直接拒绝、M3 已存在 Policy 的旧语句
同样校验禁令片段、M6 角色登记失败重试 1 次后把警告带回调用方、
M9 grabber_plans.json HMAC 签名 + 触发时范围/ssh_keys_file 重校验、
L2（Web）签名密钥既存文件读后收紧到 0600。

运行：python3 -m unittest tests.test_audit_20261130_group_e -v
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.iam import (
    _ensure_low_priv_policy,
    create_bot_permission_user,
    create_low_privilege_user,
    delete_user,
    list_api_keys,
)
from web import config as web_config
from web.tasks import (
    PLANS,
    _grab_spec_key,
    _run_plan_job,
    _validate_plan_runtime,
    verify_plans_envelope,
)

FAKE_TENANCY = "ocid1.tenancy.oc1..testtenant1"
ADMIN = "ocid1.user.oc1..admin00001"
ORDINARY = "ocid1.user.oc1..ordinary00001"
OTHER = "ocid1.user.oc1..other00001"
NEW_USER = "ocid1.user.oc1..newuser00001"
ADMIN_GROUP = "ocid1.group.oc1..admingroup01"
BOT_GROUP = "ocid1.group.oc1..botgroup01"
FAKE_POLICY = "ocid1.policy.oc1..testpolicy01"
EMPTY_PROTECTED = frozenset()

SHAPE_A1 = "VM.Standard.A1.Flex"
SHAPE_E2 = "VM.Standard.E2.1.Micro"


class _FakeCli:
    """mock OCIClient：sdk_* 返回预设值，run() 按命令分发。"""

    def __init__(self):
        self.run_calls = []
        self.api_key_calls = []
        self.groups = []
        self.group_users = {}
        self.users = []
        self.api_keys = []
        self.policies = []

    def sdk_list_groups(self, tenancy_id, region=None):
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id, region=None):
        return list(self.group_users.get(group_id, []))

    def sdk_list_api_keys(self, user_id, region=None):
        self.api_key_calls.append(user_id)
        return list(self.api_keys)

    def sdk_list_users(self, compartment_id, region=None):
        return list(self.users)

    def run(self, args, timeout=None):
        self.run_calls.append(list(args))
        cmd = args[:3]
        if cmd == ["iam", "user", "create"]:
            return {"data": {"id": NEW_USER,
                             "name": args[args.index("--name") + 1]}}
        if cmd == ["iam", "group", "create"]:
            # M1（v2.29.2）：建组后新组要出现在后续的组列表里（生产上
            # SDK list_groups 分页返回全部组，含刚建好的 ACTIVE 组），
            # 否则 add_user_to_group 按组 OCID 解析不到名字会拒绝。
            name = args[args.index("--name") + 1]
            self.groups.append({"id": BOT_GROUP, "name": name})
            return {"data": {"id": BOT_GROUP}}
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
        if cmd == ["iam", "user", "delete"]:
            return None
        raise AssertionError(args)


def _cli_with_admin_target(target=ORDINARY, members=(ORDINARY, OTHER)):
    """目标用户在列表里、Administrators 组有 members 的 fake CLI。"""
    cli = _FakeCli()
    cli.users = [{"id": target, "name": "alice"},
                 {"id": OTHER, "name": "bob"}]
    cli.groups = [{"id": ADMIN_GROUP, "name": "Administrators"}]
    cli.group_users = {ADMIN_GROUP: [{"user-id": m} for m in members]}
    return cli


class TestM1DeleteUserCoreChecks(unittest.TestCase):
    """M1：删前核实与最后管理员检查在 delete_user() 内部做。

    注意：以下调用都传 allow_empty_bootstrap=True——P0-3 起显式空
    受保护名单默认 fail-closed（调用方按只读处理），这些用例测的
    是删前核实/最后管理员等核心逻辑、不是授权层，须走测试注入
    入口绕过授权（见 oci/iam_roles.py resolve_actor_role）。"""

    def test_success_when_not_last_admin(self):
        cli = _cli_with_admin_target()
        self.assertIsNone(delete_user(
            cli, ORDINARY, caller_ocid=ADMIN,
            protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True, tenancy_id=FAKE_TENANCY))
        self.assertIn(["iam", "user", "delete", "--user-id", ORDINARY,
                       "--force"], cli.run_calls)

    def test_last_admin_refused_inside_core(self):
        cli = _cli_with_admin_target(members=(ORDINARY,))
        with self.assertRaises(RuntimeError) as ctx:
            delete_user(cli, ORDINARY, caller_ocid=ADMIN,
                        protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True,
                        tenancy_id=FAKE_TENANCY)
        self.assertIn("最后一个管理员", str(ctx.exception))
        self.assertEqual(cli.run_calls, [])

    def test_missing_target_refused_inside_core(self):
        cli = _cli_with_admin_target()
        with self.assertRaises(RuntimeError) as ctx:
            delete_user(cli, "ocid1.user.oc1..gone00001",
                        caller_ocid=ADMIN,
                        protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True,
                        tenancy_id=FAKE_TENANCY)
        self.assertIn("已不存在", str(ctx.exception))
        self.assertEqual(cli.run_calls, [])

    def test_user_list_query_failure_refused(self):
        cli = _cli_with_admin_target()
        # sdk_list_users 抛错（等同查询失败）-> 拒绝删除。
        cli.users = None
        with self.assertRaises(RuntimeError):
            delete_user(cli, ORDINARY, caller_ocid=ADMIN,
                        protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True,
                        tenancy_id=FAKE_TENANCY)
        self.assertEqual(cli.run_calls, [])

    def test_no_tenancy_and_no_profile_refused(self):
        cli = _cli_with_admin_target()
        with self.assertRaises(RuntimeError) as ctx:
            delete_user(cli, ORDINARY, caller_ocid=ADMIN,
                        protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        self.assertIn("无法确认租户", str(ctx.exception))
        self.assertEqual(cli.run_calls, [])

    def test_tenancy_derived_from_profile(self):
        cli = _cli_with_admin_target()
        with patch("oci.iam.get_profile_tenancy_id",
                   return_value=FAKE_TENANCY):
            self.assertIsNone(delete_user(
                cli, ORDINARY, caller_ocid=ADMIN,
                protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True, profile="DEFAULT"))
        self.assertIn(["iam", "user", "delete", "--user-id", ORDINARY,
                       "--force"], cli.run_calls)


class TestM2ListApiKeysUnknownCaller(unittest.TestCase):
    """M2：caller_ocid=None 时直接拒绝，不再跳过全部校验。"""

    def test_missing_caller_rejected_even_for_ordinary_user(self):
        cli = _FakeCli()
        cli.api_keys = [{"fingerprint": "aa:bb",
                         "lifecycle-state": "ACTIVE",
                         "time-created": "2026-01-01T00:00:00Z"}]
        with self.assertRaises(PermissionError):
            list_api_keys(cli, ORDINARY, protected_ocids=EMPTY_PROTECTED)
        # SDK 根本没被调：拒绝发生在任何读取之前。
        self.assertEqual(cli.api_key_calls, [])

    def test_missing_caller_cannot_read_protected_keys(self):
        cli = _FakeCli()
        cli.api_keys = [{"fingerprint": "aa:bb",
                         "lifecycle-state": "ACTIVE",
                         "time-created": "2026-01-01T00:00:00Z"}]
        with self.assertRaises(PermissionError):
            list_api_keys(cli, ADMIN, protected_ocids=frozenset({ADMIN}))

    def test_known_caller_still_works(self):
        cli = _FakeCli()
        cli.api_keys = [{"fingerprint": "aa:bb",
                         "lifecycle-state": "ACTIVE",
                         "time-created": "2026-01-01T00:00:00Z",
                         "key-value": "ssh-rsa SECRET（不应返回）"}]
        result = list_api_keys(cli, ORDINARY, caller_ocid=ADMIN,
                               protected_ocids=EMPTY_PROTECTED)
        self.assertEqual(result, [{"fingerprint": "aa:bb",
                                   "lifecycle-state": "ACTIVE",
                                   "time-created": "2026-01-01T00:00:00Z"}])


class TestM3ExistingPolicyStatementsChecked(unittest.TestCase):
    """M3：已存在 Policy 的旧语句合并前同样校验禁令片段。"""

    def test_ensure_policy_refuses_poisoned_old_statements(self):
        cli = _FakeCli()
        cli.policies = [{
            "id": FAKE_POLICY, "name": "MBOT_Billing_Read_Policy",
            "version-date": "2026-01-01",
            "statements": [
                "Allow group MBOT_Billing_Readers to manage all-resources "
                "in tenancy",
            ],
        }]
        with self.assertRaises(ValueError) as ctx:
            _ensure_low_priv_policy(
                cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
                ["Allow group MBOT_Billing_Readers to read usage-report "
                 "in tenancy"])
        self.assertIn("manage all-resources", str(ctx.exception))
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))

    def test_ensure_policy_keeps_harmless_old_statements(self):
        cli = _FakeCli()
        harmless = ("Allow group MBOT_Billing_Readers to read usage-report "
                    "in tenancy")
        cli.policies = [{
            "id": FAKE_POLICY, "name": "MBOT_Billing_Read_Policy",
            "version-date": "2026-01-01",
            "statements": [harmless],
        }]
        created, merged = _ensure_low_priv_policy(
            cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy", [harmless])
        self.assertFalse(created)
        self.assertEqual(merged, [harmless])
        # 旧语句无害且新语句已在内，无需更新 Policy。
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))

    def test_ensure_policy_merges_harmless_old_with_new(self):
        cli = _FakeCli()
        old = ("Allow group MBOT_Billing_Readers to read usage-report "
               "in tenancy")
        new = ("Allow group MBOT_Billing_Readers to read usage-report "
               "in tenancy")
        cli.policies = [{
            "id": FAKE_POLICY, "name": "MBOT_Billing_Read_Policy",
            "version-date": "2026-01-01",
            "statements": [old],
        }]
        created, merged = _ensure_low_priv_policy(
            cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
            ["Allow group MBOT_Billing_Readers to manage usage-budgets "
             "in tenancy"])
        self.assertFalse(created)
        self.assertIn(old, merged)
        update = next(c for c in cli.run_calls
                      if c[:3] == ["iam", "policy", "update"])
        self.assertIn(old, update[update.index("--statements") + 1])

    def test_bot_user_refuses_poisoned_existing_policy(self):
        # allow_empty_bootstrap=True：原因同 M1（P0-3 fail-closed），
        # 否则授权层先以只读拒绝，测不到 Policy 语句校验。
        cli = _FakeCli()
        cli.groups = [{"id": BOT_GROUP, "name": "Group_for_Api_used"}]
        cli.users = [{"id": NEW_USER, "name": "api_user",
                      "email": "api@example.com"}]
        cli.policies = [{
            "id": FAKE_POLICY, "name": "Api_User_Policy",
            "version-date": "2026-01-01",
            "statements": [
                "Allow group Group_for_Api_used to manage groups "
                "in tenancy",
            ],
        }]
        with self.assertRaises(ValueError) as ctx:
            create_bot_permission_user(
                cli, FAKE_TENANCY, "Group_for_Api_used", "api_user",
                "api@example.com", "Api_User_Policy",
                caller_ocid=ADMIN, protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        self.assertIn("manage groups", str(ctx.exception))
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))


class TestC02LowPrivBlacklistComplete(unittest.TestCase):
    """C-02（2026-01-07 审计跟进）：低权 Policy 黑名单补全 + 空白归一化
    + 白名单制合并。"""

    def _cli_with_old(self, policy_name, old_statements):
        cli = _FakeCli()
        cli.policies = [{
            "id": FAKE_POLICY, "name": policy_name,
            "version-date": "2026-01-01",
            "statements": list(old_statements),
        }]
        return cli

    def test_refuses_manage_identity_providers_old(self):
        cli = self._cli_with_old("MBOT_Billing_Read_Policy", [
            "Allow group MBOT_Billing_Readers to manage identity-providers "
            "in tenancy",
        ])
        with self.assertRaises(ValueError) as ctx:
            _ensure_low_priv_policy(
                cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
                ["Allow group MBOT_Billing_Readers to read usage-report "
                 "in tenancy"])
        self.assertIn("manage identity-providers", str(ctx.exception))
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))

    def test_refuses_multispace_and_tab_manage_groups_old(self):
        for variant in (
                "Allow group MBOT_Billing_Readers to manage   groups "
                "in tenancy",
                "Allow group MBOT_Billing_Readers to manage\tgroups "
                "in tenancy"):
            cli = self._cli_with_old("MBOT_Billing_Read_Policy", [variant])
            with self.assertRaises(ValueError) as ctx:
                _ensure_low_priv_policy(
                    cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
                    ["Allow group MBOT_Billing_Readers to read usage-report "
                     "in tenancy"])
            self.assertIn("manage groups", str(ctx.exception))
            self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                                 for c in cli.run_calls))

    def test_refuses_manage_api_keys_old(self):
        cli = self._cli_with_old("MBOT_Billing_Read_Policy", [
            "Allow group MBOT_Billing_Readers to manage api-keys "
            "in tenancy",
        ])
        with self.assertRaises(ValueError) as ctx:
            _ensure_low_priv_policy(
                cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
                ["Allow group MBOT_Billing_Readers to read usage-report "
                 "in tenancy"])
        self.assertIn("manage api-keys", str(ctx.exception))

    def test_billing_policy_refuses_manage_users_old(self):
        # manage users 只在账单策略上下文里禁：账单策略本意只有
        # read usage-report，旧语句里混入 manage users 必须拒绝。
        cli = self._cli_with_old("MBOT_Billing_Read_Policy", [
            "Allow group MBOT_Billing_Readers to manage users in tenancy",
        ])
        with self.assertRaises(ValueError) as ctx:
            _ensure_low_priv_policy(
                cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy",
                ["Allow group MBOT_Billing_Readers to read usage-report "
                 "in tenancy"])
        self.assertIn("manage users", str(ctx.exception))
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))

    def test_user_manager_policy_still_accepts_manage_users(self):
        # 反向保证：manage users 是用户管理策略自身的预期授予，
        # 正常建低权用户流程不受影响（旧语句原样保留、新语句照常补）。
        expected = ("Allow group MBOT_User_Managers to manage users "
                    "in tenancy")
        cli = self._cli_with_old("MBOT_User_Manager_Policy", [expected])
        created, merged = _ensure_low_priv_policy(
            cli, FAKE_TENANCY, "MBOT_User_Manager_Policy", [expected])
        self.assertFalse(created)
        self.assertEqual(merged, [expected])
        self.assertFalse(any(c[:3] == ["iam", "policy", "update"]
                             for c in cli.run_calls))

    def test_whitelist_drops_unrelated_old_statements(self):
        # 白名单制：不在黑名单里但也不在白名单里的旧语句（如
        # manage instances）不再原样继承，丢弃并告警；read 语句保留。
        read_stmt = ("Allow group MBOT_Billing_Readers to read "
                     "usage-report in tenancy")
        cli = self._cli_with_old("MBOT_Billing_Read_Policy", [
            read_stmt,
            "Allow group MBOT_Billing_Readers to manage instances "
            "in tenancy",
            "Allow group MBOT_Billing_Readers to use virtual-network-family "
            "in tenancy",
        ])
        with self.assertLogs("oci.iam", level="WARNING") as logs:
            created, merged = _ensure_low_priv_policy(
                cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy", [read_stmt])
        self.assertFalse(created)
        self.assertEqual(merged, [read_stmt])
        self.assertTrue(any("丢弃" in line for line in logs.output))
        update = next(c for c in cli.run_calls
                      if c[:3] == ["iam", "policy", "update"])
        written = json.loads(update[update.index("--statements") + 1])
        self.assertEqual(written, [read_stmt])

    def test_whitelist_keeps_inspect_and_usage_budgets(self):
        # inspect 动词与 docstring 记载的合法手工扩展
        # manage usage-budgets 同样保留。
        inspect_stmt = ("Allow group MBOT_Billing_Readers to inspect "
                        "compartments in tenancy")
        budgets_stmt = ("Allow group MBOT_Billing_Readers to manage "
                        "usage-budgets in tenancy")
        read_stmt = ("Allow group MBOT_Billing_Readers to read "
                     "usage-report in tenancy")
        cli = self._cli_with_old("MBOT_Billing_Read_Policy",
                                 [inspect_stmt, budgets_stmt])
        created, merged = _ensure_low_priv_policy(
            cli, FAKE_TENANCY, "MBOT_Billing_Read_Policy", [read_stmt])
        self.assertFalse(created)
        self.assertEqual(merged, [inspect_stmt, budgets_stmt, read_stmt])


class TestM6RoleRegistrationWarning(unittest.TestCase):
    """M6：角色登记失败重试 1 次，仍失败把警告带回返回值。

    注意：以下调用都传 allow_empty_bootstrap=True，原因同 M1
    （P0-3 fail-closed，显式空名单下调用方按只读处理、建用户
    前就被授权拦住，测不到角色登记警告）。"""

    def _bot_cli(self):
        cli = _FakeCli()
        cli.groups = [{"id": BOT_GROUP, "name": "Group_for_Api_used"}]
        cli.users = [{"id": NEW_USER, "name": "api_user",
                      "email": "api@example.com"}]
        return cli

    def test_bot_user_role_failure_returns_warning(self):
        cli = self._bot_cli()
        with patch("oci.iam.set_role",
                   side_effect=OSError("read-only file system")):
            result = create_bot_permission_user(
                cli, FAKE_TENANCY, "Group_for_Api_used", "api_user",
                "api@example.com", "Api_User_Policy",
                caller_ocid=ADMIN, protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        # 用户照常建好，但警告必须带回调用方。
        self.assertEqual(result["user_id"], NEW_USER)
        self.assertIsNotNone(result["role_warning"])
        self.assertIn("角色登记失败", result["role_warning"])
        self.assertIn("只读", result["role_warning"])

    def test_bot_user_role_retry_succeeds(self):
        cli = self._bot_cli()
        with patch("oci.iam.set_role",
                   side_effect=[OSError("transient"), None]) as mock_set:
            result = create_bot_permission_user(
                cli, FAKE_TENANCY, "Group_for_Api_used", "api_user",
                "api@example.com", "Api_User_Policy",
                caller_ocid=ADMIN, protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        self.assertEqual(mock_set.call_count, 2)
        self.assertIsNone(result["role_warning"])

    def test_low_priv_user_role_failure_returns_warning(self):
        cli = _FakeCli()
        with patch("oci.iam.set_role",
                   side_effect=OSError("read-only file system")):
            result = create_low_privilege_user(
                cli, FAKE_TENANCY, "billing-reader", "reader@example.com",
                allow_billing_read=True, allow_manage_users=False,
                caller_ocid=ADMIN, protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        self.assertEqual(result["user_id"], NEW_USER)
        self.assertIsNotNone(result["role_warning"])
        self.assertIn("角色登记失败", result["role_warning"])

    def test_role_success_has_no_warning(self):
        cli = self._bot_cli()
        with patch("oci.iam.set_role", return_value={}):
            result = create_bot_permission_user(
                cli, FAKE_TENANCY, "Group_for_Api_used", "api_user",
                "api@example.com", "Api_User_Policy",
                caller_ocid=ADMIN, protected_ocids=EMPTY_PROTECTED, allow_empty_bootstrap=True)
        self.assertIsNone(result["role_warning"])


class _PlansTempDir(unittest.TestCase):
    """临时 DATA_DIR + 清空计划（与 test_web_plans 同款做法）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._patcher.start()
        PLANS.reset()

    def tearDown(self):
        self._patcher.stop()
        self._tmp.cleanup()

    def _plans_path(self):
        return os.path.join(self._tmp.name, "grabber_plans.json")

    def _pubkey_file(self, name="keys.pub"):
        path = os.path.join(self._tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB test\n")
        return path

    def _valid_plan(self, **overrides):
        plan = {"id": "p1", "cron": "0 2 * * *", "shape": SHAPE_A1,
                "ocpus": 1, "memory_gb": 6, "enabled": True,
                "image_id": "ocid1.image.oc1..fakeimage",
                "subnet_id": "ocid1.subnet.oc1..fakesubnet",
                "ssh_keys_file": self._pubkey_file(),
                "created_at": 0}
        plan.update(overrides)
        return plan


class TestM9PlanSigning(_PlansTempDir):
    """M9：grabber_plans.json 写盘签名、加载验签、旧文件平滑迁移。"""

    def test_saved_file_is_signed_envelope(self):
        PLANS.add("0 2 * * *", SHAPE_A1, 1, 6)
        with open(self._plans_path(), encoding="utf-8") as f:
            stored = json.load(f)
        self.assertEqual(stored["version"], 1)
        self.assertEqual(len(stored["plans"]), 1)
        self.assertTrue(verify_plans_envelope(stored))

    def test_tampered_file_refused(self):
        PLANS.add("0 2 * * *", SHAPE_A1, 1, 6)
        with open(self._plans_path(), encoding="utf-8") as f:
            stored = json.load(f)
        stored["plans"][0]["ocpus"] = 99  # 篡改规格，签名不变
        with open(self._plans_path(), "w", encoding="utf-8") as f:
            json.dump(stored, f)
        plans, status = PLANS._load_with_status()
        self.assertEqual(status, "tampered")
        self.assertEqual(plans, [])
        self.assertEqual(PLANS.list(), [])

    def test_missing_signature_refused(self):
        with open(self._plans_path(), "w", encoding="utf-8") as f:
            json.dump({"version": 1, "plans": [self._valid_plan()]}, f)
        plans, status = PLANS._load_with_status()
        self.assertEqual(status, "tampered")
        self.assertEqual(plans, [])

    def test_legacy_unsigned_file_migrated_and_resigned(self):
        # L1（v2.29.2）改预期并注明原因：裸 list 只有文件 mtime 早于
        # 签名功能上线（2026-01-07）时才算合法旧文件、自动重签；新写
        # 的裸 list 一律按 tampered 拒绝（见下个测试）。这里把文件
        # mtime 拨回签名上线前，仍走 legacy 迁移。
        legacy = [self._valid_plan()]
        with open(self._plans_path(), "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        os.utime(self._plans_path(), (1767225600, 1767225600))  # 2026-01-01
        plans, status = PLANS._load_with_status()
        self.assertEqual(status, "legacy")
        self.assertEqual(len(plans), 1)
        # 首次加载后文件已自动重签：第二次加载验签通过。
        with open(self._plans_path(), encoding="utf-8") as f:
            stored = json.load(f)
        self.assertTrue(verify_plans_envelope(stored))
        plans2, status2 = PLANS._load_with_status()
        self.assertEqual(status2, "ok")
        self.assertEqual(len(plans2), 1)

    def test_fresh_bare_list_is_tampered_not_legacy(self):
        # L1（v2.29.2）：签名上线后才出现的裸 list 是降级篡改——
        # 能写文件的一方把信封改写成裸 list 就能让篡改计划被信任
        # 并重新签上名；现一律按 tampered 拒绝、不重签、不执行。
        legacy = [self._valid_plan()]
        with open(self._plans_path(), "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        plans, status = PLANS._load_with_status()
        self.assertEqual(status, "tampered")
        self.assertEqual(plans, [])
        self.assertEqual(PLANS.list(), [])
        with open(self._plans_path(), encoding="utf-8") as f:
            stored = json.load(f)
        self.assertIsInstance(stored, list)  # 未被重签成信封

    def test_runtime_rejects_tampered_shape(self):
        plan = self._valid_plan(shape="VM.Standard.E5.Flex")
        PLANS._save([plan])
        with patch("web.tasks.start_grab_task") as mock_start, \
             patch("web.tasks.TASKS") as mock_tasks:
            mock_tasks.list.return_value = []
            _run_plan_job("p1")
            mock_start.assert_not_called()

    def test_runtime_rejects_tampered_ocpus(self):
        plan = self._valid_plan(ocpus=99)
        PLANS._save([plan])
        with patch("web.tasks.start_grab_task") as mock_start, \
             patch("web.tasks.TASKS") as mock_tasks:
            mock_tasks.list.return_value = []
            _run_plan_job("p1")
            mock_start.assert_not_called()

    def test_runtime_rejects_sensitive_ssh_keys_file(self):
        plan = self._valid_plan(ssh_keys_file="/etc/passwd.pub")
        PLANS._save([plan])
        with patch("web.tasks.start_grab_task") as mock_start, \
             patch("web.tasks.TASKS") as mock_tasks:
            mock_tasks.list.return_value = []
            _run_plan_job("p1")
            mock_start.assert_not_called()

    def test_runtime_rejects_missing_ssh_keys_file(self):
        plan = self._valid_plan(
            ssh_keys_file=os.path.join(self._tmp.name, "nope.pub"))
        PLANS._save([plan])
        with patch("web.tasks.start_grab_task") as mock_start, \
             patch("web.tasks.TASKS") as mock_tasks:
            mock_tasks.list.return_value = []
            _run_plan_job("p1")
            mock_start.assert_not_called()

    def test_runtime_accepts_valid_plan(self):
        PLANS._save([self._valid_plan()])
        with patch("web.tasks.start_grab_task") as mock_start, \
             patch("web.tasks.TASKS") as mock_tasks:
            mock_tasks.list.return_value = []
            _run_plan_job("p1")
            mock_start.assert_called_once()

    def test_tampered_trigger_records_failed_task(self):
        plan = self._valid_plan()
        PLANS._save([plan])
        with open(self._plans_path(), encoding="utf-8") as f:
            stored = json.load(f)
        stored["plans"][0]["memory_gb"] = 24 * 10  # 篡改，签名失效
        with open(self._plans_path(), "w", encoding="utf-8") as f:
            json.dump(stored, f)
        with patch("web.tasks.start_grab_task") as mock_start:
            _run_plan_job("p1")
            mock_start.assert_not_called()
        from web.tasks import TASKS
        failed = [t for t in TASKS.list()
                  if t.get("status") == "failed"
                  and t.get("kind") == "plan"
                  and "已拒绝执行计划 p1" in (t.get("detail") or "")]
        self.assertTrue(failed, "验签失败的触发应在任务列表里记一条 failed")

    def test_add_rejects_sensitive_ssh_keys_path(self):
        with self.assertRaises(ValueError):
            PLANS.add("0 2 * * *", SHAPE_A1, 1, 6,
                      ssh_keys_file="/etc/ssh/keys.pub")
        with self.assertRaises(ValueError):
            PLANS.add("0 2 * * *", SHAPE_A1, 1, 6,
                      ssh_keys_file="/tmp/keys.txt")
        self.assertEqual(PLANS.list(), [])

    def test_validate_plan_runtime_shape_and_ranges(self):
        params = {"image_id": "ocid1.image.oc1..fakeimage",
                  "subnet_id": "ocid1.subnet.oc1..fakesubnet",
                  "ssh_keys_file": self._pubkey_file()}
        with self.assertRaises(ValueError):
            _validate_plan_runtime(
                {"shape": "VM.Standard.E5.Flex", "ocpus": 1,
                 "memory_gb": 6}, web_config.DEFAULT_PROFILE, params)
        with self.assertRaises(ValueError):
            _validate_plan_runtime(
                {"shape": SHAPE_A1, "ocpus": 99, "memory_gb": 6},
                web_config.DEFAULT_PROFILE, params)
        with self.assertRaises(ValueError):
            _validate_plan_runtime(
                {"shape": SHAPE_A1, "ocpus": 1, "memory_gb": 99},
                web_config.DEFAULT_PROFILE, params)
        # 合法值通过。
        _validate_plan_runtime(
            {"shape": SHAPE_A1, "ocpus": 1, "memory_gb": 6},
            web_config.DEFAULT_PROFILE, params)


class TestL2SigningKeyPermissions(_PlansTempDir):
    """L2（Web）：签名密钥既存文件读后收紧到 0600。"""

    def test_existing_0644_key_file_tightened_on_read(self):
        key_path = os.path.join(self._tmp.name, ".grab_spec_key")
        with open(key_path, "wb") as f:
            f.write(os.urandom(32))
        os.chmod(key_path, 0o644)
        key = _grab_spec_key()
        self.assertEqual(len(key), 32)
        self.assertEqual(os.stat(key_path).st_mode & 0o777, 0o600)

    def test_new_key_file_created_0600(self):
        # setUp 的 PLANS.reset() 已建过一把密钥，先删掉再测生成路径。
        key_path = os.path.join(self._tmp.name, ".grab_spec_key")
        os.unlink(key_path)
        key = _grab_spec_key()
        self.assertEqual(len(key), 32)
        self.assertEqual(os.stat(key_path).st_mode & 0o777, 0o600)
        # 第二次读到同一把密钥（持久化有效）。
        self.assertEqual(_grab_spec_key(), key)


if __name__ == "__main__":
    unittest.main()
