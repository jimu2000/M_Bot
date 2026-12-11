#!/usr/bin/env python3
"""OCI IAM 高级管理员保护（P0）的单元测试（mock，不碰真实 API）。

覆盖：
  - oci/protected_admins.py：OCID 名单落盘（0600/原子写）、只按 OCID
    判断（重命名/同名绕不过）、列表过滤、调用方权限。
  - oci/iam.py 各写入口的目标守卫与防自我提权（加组/建管理员/
    建低权用户），以及账单/管用户分开授权的 Policy 模板。
  - oci/email.py create_smtp_credential 的目标守卫。
  - web/routes/iam.py：列表过滤、管理端点、低权创建入口。
  - tgbot/handlers_extra.py 菜单 8：列表过滤、详情/确认执行守卫。
  - mcp_server.py：不暴露任何 IAM 工具。

约定：测试数据只用假 OCID/邮箱，绝不出现真实值；受保护名单一律
写进 tempfile 临时目录，并用 MBOT_PROTECTED_ADMINS_FILE 环境变量
指向它，绝不写仓库里的 web/data/protected_admins.json。

运行：python3 -m unittest tests.test_iam_protected_admins -v
"""

import json
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.iam_authz import IamAuthorizationError, authorize_iam_action
from tgbot.confirm import confirm_target_tail, register_pending_confirm
from oci.iam_roles import (
    ROLE_BOT_API,
    ROLE_IAM_ADMIN,
    ROLE_READONLY,
    ROLE_SUPER_ADMIN,
    load_roles,
    remove_role,
    resolve_actor_role,
    save_roles,
    set_role,
)
from oci.protected_admins import (
    PROTECTED_ADMINS_FILE_MODE,
    ProtectedAdminError,
    add_protected_admin_ocid,
    caller_may_manage_admins,
    filter_protected_users,
    is_protected_admin,
    is_valid_user_ocid,
    load_protected_admin_ocids,
    remove_protected_admin_ocid,
    require_not_protected_admin,
    save_protected_admin_ocids,
    short_ocid,
)

# Placeholders (no real OCID in tests). 占位符（测试里不出现真实 OCID）。
PROTECTED = "ocid1.user.oc1..protected0001"
PROTECTED_2 = "ocid1.user.oc1..protected0002"
LOW_PRIV = "ocid1.user.oc1..lowpriv000001"
ORDINARY = "ocid1.user.oc1..ordinary00001"
NEW_USER = "ocid1.user.oc1..newuser00001"
FAKE_TENANCY = "ocid1.tenancy.oc1..testtenant1"
FAKE_GROUP = "ocid1.group.oc1..testgroup01"
FAKE_ADMIN_GROUP = "ocid1.group.oc1..admingroup01"
FAKE_FP = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
FAKE_PUBLIC_PEM = ("-----BEGIN PUBLIC KEY-----\n"
                   "ZmFrZS1wdWJsaWMta2V5LWNvbnRlbnQ=\n"
                   "-----END PUBLIC KEY-----\n")


class ProtectedAdminsModuleTestCase(unittest.TestCase):
    """共享模块：名单落盘与 OCID 判断。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "protected_admins.json")

    def test_missing_file_means_empty_list(self):
        self.assertEqual(load_protected_admin_ocids(self.path), frozenset())
        self.assertFalse(is_protected_admin(PROTECTED,
                                            protected_ocids=frozenset()))

    def test_corrupt_file_means_empty_list(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(load_protected_admin_ocids(self.path), frozenset())

    def test_save_load_roundtrip_and_mode_0600(self):
        saved = save_protected_admin_ocids({PROTECTED, PROTECTED_2},
                                           self.path)
        self.assertEqual(saved, frozenset({PROTECTED, PROTECTED_2}))
        self.assertEqual(load_protected_admin_ocids(self.path), saved)
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, PROTECTED_ADMINS_FILE_MODE)
        # 原子写不留临时文件。
        leftovers = [name for name in os.listdir(self._tmp.name)
                     if name.startswith(".protected_admins.")]
        self.assertEqual(leftovers, [])

    def test_save_rejects_non_user_ocid(self):
        with self.assertRaises(ValueError):
            save_protected_admin_ocids(
                {"ocid1.instance.oc1..notauser"}, self.path)
        with self.assertRaises(ValueError):
            save_protected_admin_ocids({"alice"}, self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_add_remove_helpers(self):
        add_protected_admin_ocid(PROTECTED, self.path)
        self.assertTrue(is_protected_admin(
            PROTECTED, load_protected_admin_ocids(self.path)))
        add_protected_admin_ocid(PROTECTED, self.path)  # 幂等
        self.assertEqual(len(load_protected_admin_ocids(self.path)), 1)
        remove_protected_admin_ocid(PROTECTED, self.path)
        self.assertEqual(load_protected_admin_ocids(self.path), frozenset())

    def test_is_protected_admin_ignores_name(self):
        # 同名不同 OCID 不是受保护账号；改名也绕不过（只认 OCID）。
        ocids = frozenset({PROTECTED})
        self.assertTrue(is_protected_admin(PROTECTED, ocids))
        self.assertFalse(is_protected_admin(ORDINARY, ocids))
        self.assertFalse(is_protected_admin("", ocids))
        self.assertFalse(is_protected_admin(None, ocids))

    def test_short_ocid_never_leaks_full_ocid(self):
        short = short_ocid(PROTECTED)
        self.assertNotIn(PROTECTED, short)
        self.assertTrue(short.endswith(PROTECTED[-4:]))
        self.assertEqual(short_ocid(""), "…????")

    def test_require_not_protected_admin_is_value_error(self):
        with self.assertRaises(ProtectedAdminError):
            require_not_protected_admin(PROTECTED, frozenset({PROTECTED}))
        self.assertIsInstance(ProtectedAdminError("x"), ValueError)
        require_not_protected_admin(ORDINARY, frozenset({PROTECTED}))

    def test_caller_may_manage_admins(self):
        # 显式空名单默认 fail-closed（按损坏名单同等拒绝），不再
        # 是引导期放行；只有测试注入哨兵 allow_empty_bootstrap=True
        # 才沿用旧语义。非空时只有名单里的调用方可以。
        self.assertFalse(caller_may_manage_admins(LOW_PRIV, frozenset()))
        self.assertTrue(caller_may_manage_admins(
            LOW_PRIV, frozenset(), allow_empty_bootstrap=True))
        self.assertTrue(caller_may_manage_admins(
            PROTECTED, frozenset({PROTECTED})))
        self.assertFalse(caller_may_manage_admins(
            LOW_PRIV, frozenset({PROTECTED})))
        self.assertFalse(caller_may_manage_admins(
            None, frozenset({PROTECTED})))


    def test_filter_protected_users(self):
        users = [
            {"id": PROTECTED, "name": "senior-admin"},
            {"id": ORDINARY, "name": "alice"},
            {"id": LOW_PRIV, "name": "api_user"},
        ]
        ocids = frozenset({PROTECTED})
        # 低权调用方看不到受保护账号。
        visible, hidden = filter_protected_users(
            users, caller_ocid=LOW_PRIV, protected_ocids=ocids)
        self.assertEqual([u["id"] for u in visible], [ORDINARY, LOW_PRIV])
        self.assertEqual(hidden, 1)
        # 受保护调用方全量可见。
        visible, hidden = filter_protected_users(
            users, caller_ocid=PROTECTED, protected_ocids=ocids)
        self.assertEqual(len(visible), 3)
        self.assertEqual(hidden, 0)
        # 调用方未知时按非高级管理员处理（fail closed）。
        visible, hidden = filter_protected_users(
            users, caller_ocid=None, protected_ocids=ocids)
        self.assertEqual(len(visible), 2)
        self.assertEqual(hidden, 1)
        # 名单为空时全部可见；不修改传入的列表。
        visible, hidden = filter_protected_users(
            users, caller_ocid=LOW_PRIV, protected_ocids=frozenset())
        self.assertEqual(len(visible), 3)
        self.assertEqual(hidden, 0)
        self.assertEqual(len(users), 3)

    def test_filter_ignores_name_only_match(self):
        # 同名用户（名字与受保护账号相同、OCID 不同）不会被误滤。
        users = [{"id": ORDINARY, "name": "senior-admin"}]
        visible, hidden = filter_protected_users(
            users, caller_ocid=LOW_PRIV,
            protected_ocids=frozenset({PROTECTED}))
        self.assertEqual(len(visible), 1)
        self.assertEqual(hidden, 0)

    def test_is_valid_user_ocid(self):
        self.assertTrue(is_valid_user_ocid(PROTECTED))
        self.assertFalse(is_valid_user_ocid("ocid1.instance.oc1..xxxx"))
        self.assertFalse(is_valid_user_ocid("senior-admin"))
        self.assertFalse(is_valid_user_ocid("ocid1.user.oc1..has space"))



class ExplicitEmptyListFailClosedTestCase(unittest.TestCase):
    """P0-3：显式传入空名单 = 损坏名单同等 fail-closed。

    生产函数收到显式空集时一律拒绝，不再视为引导期放行；测试
    注入走显式哨兵 allow_empty_bootstrap=True（独立入口语义）。
    """

    def test_resolve_actor_role_empty_is_readonly(self):
        self.assertEqual(resolve_actor_role(LOW_PRIV, frozenset()),
                         ROLE_READONLY)
        self.assertEqual(
            resolve_actor_role(LOW_PRIV, frozenset(),
                               allow_empty_bootstrap=True),
            ROLE_SUPER_ADMIN)

    def test_caller_may_manage_admins_empty_is_false(self):
        self.assertFalse(caller_may_manage_admins(LOW_PRIV, frozenset()))
        self.assertTrue(caller_may_manage_admins(
            LOW_PRIV, frozenset(), allow_empty_bootstrap=True))

    def test_authorize_iam_action_empty_refuses_write(self):
        with self.assertRaises(IamAuthorizationError):
            authorize_iam_action(LOW_PRIV, "create_user",
                                 protected_ocids=frozenset())
        self.assertEqual(
            authorize_iam_action(LOW_PRIV, "create_user",
                                 protected_ocids=frozenset(),
                                 allow_empty_bootstrap=True),
            ROLE_SUPER_ADMIN)

    def test_detect_profile_capability_empty_is_low_priv(self):
        from oci.iam_auth import detect_profile_capability
        cap = detect_profile_capability(
            None, FAKE_TENANCY, caller_ocid=LOW_PRIV,
            protected_ocids=frozenset())
        self.assertFalse(cap.is_admin_profile)
        self.assertFalse(cap.capability_known)
        cap = detect_profile_capability(
            None, FAKE_TENANCY, caller_ocid=LOW_PRIV,
            protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertTrue(cap.is_admin_profile)
        self.assertEqual(cap.source, "bootstrap")

    def test_iam_create_user_empty_list_refuses_without_sentinel(self):
        from oci.iam import create_user
        cli = MagicMock()
        cli.run.return_value = {"data": {"id": NEW_USER}}
        with self.assertRaises(IamAuthorizationError):
            create_user(cli, FAKE_TENANCY, "alice", "a@example.com",
                        caller_ocid=LOW_PRIV, protected_ocids=frozenset())
        cli.run.assert_not_called()


class _FakeCli(MagicMock):
    """mock OCIClient：sdk_* 返回预设值，run() 按命令分发。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.run_calls = []
        self.sdk_api_key_calls = []
        self.groups = []
        self.group_users = {}
        self.api_keys = []
        self.policies = []
        self.users = []

    def sdk_list_groups(self, tenancy_id, region=None):
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id, region=None):
        return list(self.group_users.get(group_id, []))

    def sdk_list_api_keys(self, user_id, region=None):
        self.sdk_api_key_calls.append(user_id)
        return list(self.api_keys)

    def sdk_list_users(self, compartment_id, region=None):
        return list(self.users)

    def run(self, args, timeout=None):
        self.run_calls.append(list(args))
        cmd = args[:3]
        if cmd == ["iam", "user", "create"]:
            return {"data": {"id": NEW_USER, "name": args[args.index("--name") + 1]}}
        if cmd == ["iam", "group", "create"]:
            # M1（v2.29.2）：建组后新组要出现在后续的组列表里（生产上
            # SDK list_groups 分页返回全部组，含刚建好的 ACTIVE 组），
            # 否则 add_user_to_group 按组 OCID 解析不到名字会拒绝。
            # 不同组名给不同 OCID（生产上每组各有唯一 OCID；旧的固定
            # FAKE_GROUP 会让两个组撞同一个 id，解析时名字对不上）。
            name = args[args.index("--name") + 1]
            gid = "ocid1.group.oc1..testgroup-%s" % name
            self.groups.append({"id": gid, "name": name})
            return {"data": {"id": gid}}
        if cmd == ["iam", "policy", "list"]:
            return {"data": list(self.policies)}
        if cmd == ["iam", "policy", "create"]:
            return {"data": {"id": "ocid1.policy.oc1..testpolicy01"}}
        if cmd == ["iam", "policy", "update"]:
            return {"data": {"id": "ocid1.policy.oc1..testpolicy01"}}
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
        if cmd == ["iam", "smtp-credential", "create"]:
            return {"data": {"username": "smtp-user",
                             "password": "smtp-password"}}
        raise AssertionError(args)


class IamCoreGuardTestCase(unittest.TestCase):
    """oci/iam.py 各写入口：目标是受保护账号时拒绝（只按 OCID）。"""

    def setUp(self):
        from oci.iam import (
            create_api_key,
            create_or_reset_ui_password,
            delete_api_key,
            delete_user,
            update_user,
            upload_api_key,
        )
        self.fns = {
            "update_user": update_user,
            "delete_user": delete_user,
            "delete_api_key": delete_api_key,
            "create_or_reset_ui_password": create_or_reset_ui_password,
            "upload_api_key": upload_api_key,
            "create_api_key": create_api_key,
        }
        self.protected = frozenset({PROTECTED})

    def _cli(self):
        return _FakeCli()

    def test_update_delete_reset_key_all_blocked_for_protected(self):
        cases = [
            ("update_user", (PROTECTED,), {"description": "x"}),
            ("delete_user", (PROTECTED,), {}),
            ("delete_api_key", (PROTECTED, FAKE_FP), {}),
            ("create_or_reset_ui_password", (PROTECTED,), {}),
            ("upload_api_key", (PROTECTED, FAKE_PUBLIC_PEM), {}),
        ]
        for name, args, kwargs in cases:
            cli = self._cli()
            with self.assertRaises(ProtectedAdminError, msg=name):
                self.fns[name](cli, *args, protected_ocids=self.protected,
                               **kwargs)
            self.assertEqual(cli.run_calls, [])

    def test_create_api_key_blocked_before_keygen(self):
        from oci.iam import create_api_key
        cli = self._cli()
        with self.assertRaises(ProtectedAdminError):
            create_api_key(cli, PROTECTED, protected_ocids=self.protected)
        # 密钥还没生成就拦住：sdk_list_api_keys 都没被调。
        self.assertEqual(cli.sdk_api_key_calls, [])

    def test_same_name_different_ocid_is_not_protected(self):
        # “重命名/同名”场景：与受保护账号同名的普通用户（OCID 不同）
        # 可以正常删改；保护只认 OCID。
        # （v2.27.0：核心函数先走统一授权，这里用超级管理员调用方，
        # 测的是“保护只认 OCID”本身，不是角色拒绝。）
        from oci.iam import delete_user, update_user
        cli = self._cli()
        # M1：delete_user() 内部做删前核实与最后管理员检查，须给
        # tenancy_id 并让 fake CLI 返回目标用户与 Administrators
        # 组成员（目标不是最后一名管理员）。
        cli.users = [{"id": ORDINARY, "name": "alice"},
                     {"id": PROTECTED, "name": "senior-admin"}]
        admin_group = "ocid1.group.oc1..admingroup01"
        cli.groups = [{"id": admin_group, "name": "Administrators"}]
        cli.group_users = {admin_group: [
            {"user-id": ORDINARY}, {"user-id": PROTECTED}]}
        delete_user(cli, ORDINARY, protected_ocids=self.protected,
                    caller_ocid=PROTECTED, tenancy_id=FAKE_TENANCY)
        self.assertEqual(cli.run_calls, [
            ["iam", "user", "delete", "--user-id", ORDINARY, "--force"]])
        cli2 = self._cli()
        update_user(cli2, ORDINARY, description="renamed",
                    protected_ocids=self.protected,
                    caller_ocid=PROTECTED)
        self.assertIn(["iam", "user", "update", "--user-id", ORDINARY,
                       "--description", "renamed", "--force"],
                      cli2.run_calls)

    def test_rename_by_delete_and_recreate_is_blocked_at_delete(self):
        # OCI 没有改用户名接口，“改名”只能删了重建；删被拦住，
        # 重建拿到的是新 OCID——旧名单保护的是旧 OCID，新用户不受保护。
        from oci.iam import create_user, delete_user
        cli = self._cli()
        with self.assertRaises(ProtectedAdminError):
            delete_user(cli, PROTECTED, protected_ocids=self.protected)
        # v2.27.2 H1：名单缺失且无 bootstrap 开关时调用方按只读
        # 处理，不再默认放行；这里显式用受保护调用方创建（测的
        # 是“重建拿到新 OCID、不受旧名单保护”本身）。
        created = create_user(cli, FAKE_TENANCY, "senior-admin",
                              "senior@example.com",
                              caller_ocid=PROTECTED,
                              protected_ocids=self.protected)
        self.assertEqual(created["id"], NEW_USER)
        self.assertFalse(is_protected_admin(
            NEW_USER, protected_ocids=self.protected))

    def test_list_api_keys_caller_aware(self):
        from oci.iam import list_api_keys
        cli = self._cli()
        cli.api_keys = [{"fingerprint": FAKE_FP, "lifecycle-state": "ACTIVE",
                         "time-created": "2026-01-01T00:00:00Z"}]
        # 低权调用方看不到受保护账号的 Key。
        with self.assertRaises(ProtectedAdminError):
            list_api_keys(cli, PROTECTED, caller_ocid=LOW_PRIV,
                          protected_ocids=self.protected)
        # 受保护调用方可以看；不传 caller 时不再兼容旧行为，
        # M2：未知调用方直接拒绝（PermissionError）。
        self.assertEqual(len(list_api_keys(
            cli, PROTECTED, caller_ocid=PROTECTED,
            protected_ocids=self.protected)), 1)
        with self.assertRaises(PermissionError):
            list_api_keys(cli, PROTECTED)

    def test_add_user_to_group_admin_destination(self):
        from oci.iam import add_user_to_group
        # 低权调用方把别人加进 Administrators 组 -> 拒绝（防自我提权；
        # 角色拒绝统一抛 IamAuthorizationError，目标保护才抛
        # ProtectedAdminError）。
        # M1（v2.29.2）改预期：无 tenancy 时不再信任传入的组名，
        # 各分支一律传 tenancy_id，且组须在租户组列表里（生产上
        # SDK 分页返回全部组）。
        cli = self._cli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        with self.assertRaises(IamAuthorizationError):
            add_user_to_group(cli, ORDINARY, FAKE_ADMIN_GROUP,
                              group_name="Administrators",
                              tenancy_id=FAKE_TENANCY,
                              caller_ocid=LOW_PRIV,
                              protected_ocids=self.protected)
        self.assertEqual(cli.run_calls, [])
        # 受保护调用方可以加。
        cli2 = self._cli()
        cli2.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        add_user_to_group(cli2, ORDINARY, FAKE_ADMIN_GROUP,
                          group_name="Administrators",
                          tenancy_id=FAKE_TENANCY,
                          caller_ocid=PROTECTED,
                          protected_ocids=self.protected)
        self.assertEqual(len(cli2.run_calls), 1)
        # v2.27.0：非管理员组也不是“谁都可以加”——只读角色没有任何
        # IAM 写操作，加组同样拒绝（统一授权 add_to_group）。
        cli3 = self._cli()
        cli3.groups = [{"id": FAKE_GROUP, "name": "MBOT_Billing_Readers"}]
        with self.assertRaises(IamAuthorizationError):
            add_user_to_group(cli3, ORDINARY, FAKE_GROUP,
                              group_name="MBOT_Billing_Readers",
                              tenancy_id=FAKE_TENANCY,
                              caller_ocid=LOW_PRIV,
                              protected_ocids=self.protected,
                              roles={LOW_PRIV: "readonly"})
        self.assertEqual(cli3.run_calls, [])
        # IAM 低权管理员可以把普通用户加进非管理员组。
        cli3b = self._cli()
        cli3b.groups = [{"id": FAKE_GROUP, "name": "MBOT_Billing_Readers"}]
        add_user_to_group(cli3b, ORDINARY, FAKE_GROUP,
                          group_name="MBOT_Billing_Readers",
                          tenancy_id=FAKE_TENANCY,
                          caller_ocid=LOW_PRIV,
                          protected_ocids=self.protected,
                          roles={LOW_PRIV: "iam_admin"})
        self.assertEqual(len(cli3b.run_calls), 1)
        # 目标是受保护账号时，任何组都不行。
        cli4 = self._cli()
        cli4.groups = [{"id": FAKE_GROUP, "name": "MBOT_Billing_Readers"}]
        with self.assertRaises(ProtectedAdminError):
            add_user_to_group(cli4, PROTECTED, FAKE_GROUP,
                              group_name="MBOT_Billing_Readers",
                              tenancy_id=FAKE_TENANCY,
                              caller_ocid=PROTECTED,
                              protected_ocids=self.protected)
        # 名单非空但给不出组名时 fail closed（用 iam_admin 调用方，
        # 让授权先通过，走到“无法确认目标组”分支）。
        # M1（v2.29.2）改预期：拒绝点从旧的“名单非空时 ProtectedAdminError”
        # 提前到组名解析一步——tenancy 与 group_name 都没给就无法确认
        # 目标组是不是 Administrators，直接抛 ValueError 拒绝，
        # 仍是 fail-closed，只是异常类型变了（都是 400）。
        cli5 = self._cli()
        with self.assertRaises(ValueError):
            add_user_to_group(cli5, ORDINARY, FAKE_GROUP,
                              caller_ocid=LOW_PRIV,
                              protected_ocids=self.protected,
                              roles={LOW_PRIV: "iam_admin"})

    def test_add_user_to_group_resolves_name_by_tenancy(self):
        # 没传 group_name 但给了 tenancy_id 时，按组 OCID 查名字判定。
        from oci.iam import add_user_to_group
        cli = self._cli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        with self.assertRaises(IamAuthorizationError):
            add_user_to_group(cli, ORDINARY, FAKE_ADMIN_GROUP,
                              tenancy_id=FAKE_TENANCY,
                              caller_ocid=LOW_PRIV,
                              protected_ocids=self.protected)
        cli2 = self._cli()
        cli2.groups = [{"id": FAKE_GROUP, "name": "MBOT_Billing_Readers"}]
        add_user_to_group(cli2, ORDINARY, FAKE_GROUP,
                          tenancy_id=FAKE_TENANCY,
                          caller_ocid=LOW_PRIV,
                          protected_ocids=self.protected,
                          roles={LOW_PRIV: "iam_admin"})
        self.assertEqual(len(cli2.run_calls), 1)

    def test_create_user_in_admin_group_caller_gate(self):
        from oci.iam import create_user_in_admin_group
        cli = self._cli()
        cli.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        # 低权调用方建管理员 -> 在创建用户之前就拒绝（角色拒绝）。
        with self.assertRaises(IamAuthorizationError):
            create_user_in_admin_group(cli, FAKE_TENANCY, "newadmin",
                                       "new@example.com",
                                       caller_ocid=LOW_PRIV,
                                       protected_ocids=self.protected)
        self.assertEqual(cli.run_calls, [])
        # 受保护调用方可以建；名单为空（引导期）也可以建。
        cli2 = self._cli()
        cli2.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        result = create_user_in_admin_group(
            cli2, FAKE_TENANCY, "newadmin", "new@example.com",
            caller_ocid=PROTECTED, protected_ocids=self.protected)
        self.assertEqual(result["user"]["id"], NEW_USER)
        self.assertEqual(result["group_id"], FAKE_ADMIN_GROUP)
        cli3 = self._cli()
        cli3.groups = [{"id": FAKE_ADMIN_GROUP, "name": "Administrators"}]
        result = create_user_in_admin_group(
            cli3, FAKE_TENANCY, "newadmin", "new@example.com",
            protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(result["user"]["id"], NEW_USER)

    def test_create_bot_permission_user_refuses_admin_group(self):
        from oci.iam import create_bot_permission_user
        cli = self._cli()
        with self.assertRaises(ValueError):
            create_bot_permission_user(cli, FAKE_TENANCY, "Administrators",
                                       "api_user", "api@example.com",
                                       "Api_User_Policy")
        with self.assertRaises(ValueError):
            create_bot_permission_user(cli, FAKE_TENANCY, "administrators",
                                       "api_user", "api@example.com",
                                       "Api_User_Policy")
        self.assertEqual(cli.run_calls, [])

    def test_policy_templates_split_billing_and_user_mgmt(self):
        from oci.iam import (
            FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS,
            billing_read_policy_statements,
            user_manager_policy_statements,
        )
        billing = billing_read_policy_statements("MBOT_Billing_Readers")
        self.assertEqual(
            billing,
            ["Allow group MBOT_Billing_Readers "
             "to read usage-report in tenancy",
             "Allow group MBOT_Billing_Readers "
             "to inspect invoices in tenancy"])
        self.assertNotIn("manage users", billing[0])
        mgr = user_manager_policy_statements("MBOT_User_Managers")
        self.assertEqual(
            mgr,
            ["Allow group MBOT_User_Managers to manage users in tenancy"])
        for stmt in billing + mgr:
            for fragment in FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS:
                self.assertNotIn(fragment.lower(), stmt.lower())
        with self.assertRaises(ValueError):
            billing_read_policy_statements("Administrators")
        with self.assertRaises(ValueError):
            user_manager_policy_statements("Administrators")

    def test_create_low_privilege_user(self):
        from oci.iam import create_low_privilege_user
        # 只读账单：只进账单组，绝不进 Administrators。
        cli = self._cli()
        result = create_low_privilege_user(
            cli, FAKE_TENANCY, "billing-reader", "br@example.com",
            allow_billing_read=True, allow_manage_users=False,
            protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(result["user_id"], NEW_USER)
        self.assertTrue(result["billing_read"])
        self.assertFalse(result["manage_users"])
        self.assertEqual([g["name"] for g in result["groups"]],
                         ["MBOT_Billing_Readers"])
        self.assertEqual(result["policies"][0]["statements"],
                         ["Allow group MBOT_Billing_Readers "
                          "to read usage-report in tenancy",
                          "Allow group MBOT_Billing_Readers "
                          "to inspect invoices in tenancy"])
        group_names = [c for c in cli.run_calls
                       if c[:3] == ["iam", "group", "add-user"]]
        self.assertEqual(len(group_names), 1)
        # 两种授权都开：两个组、两条策略。
        cli2 = self._cli()
        result2 = create_low_privilege_user(
            cli2, FAKE_TENANCY, "user-manager", "um@example.com",
            allow_billing_read=True, allow_manage_users=True,
            protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(len(result2["groups"]), 2)
        self.assertEqual(len(result2["policies"]), 2)
        # 两种都不开 -> 拒绝；组名写成 Administrators -> 拒绝。
        with self.assertRaises(ValueError):
            create_low_privilege_user(
                cli2, FAKE_TENANCY, "nobody", "n@example.com",
                allow_billing_read=False, allow_manage_users=False,
                protected_ocids=frozenset(), allow_empty_bootstrap=True)
        with self.assertRaises(ValueError):
            create_low_privilege_user(
                cli2, FAKE_TENANCY, "sneaky", "s@example.com",
                allow_billing_read=True, allow_manage_users=False,
                billing_group_name="Administrators",
                protected_ocids=frozenset(), allow_empty_bootstrap=True)
        # 已存在同名用户时复用，不重建；邮箱不一致时拒绝。
        cli3 = self._cli()
        cli3.users = [{"id": ORDINARY, "name": "reuse-me",
                       "email": "reuse@example.com"}]
        result3 = create_low_privilege_user(
            cli3, FAKE_TENANCY, "reuse-me", "reuse@example.com",
            allow_billing_read=True, allow_manage_users=False,
            protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(result3["user_id"], ORDINARY)
        self.assertNotIn(["iam", "user", "create"], [c[:3] for c in cli3.run_calls])
        cli4 = self._cli()
        cli4.users = [{"id": ORDINARY, "name": "reuse-me",
                       "email": "other@example.com"}]
        with self.assertRaises(ValueError):
            create_low_privilege_user(
                cli4, FAKE_TENANCY, "reuse-me", "reuse@example.com",
                allow_billing_read=True, allow_manage_users=False,
                protected_ocids=frozenset(), allow_empty_bootstrap=True)

    def test_create_smtp_credential_blocked_for_protected(self):
        from oci.email import create_smtp_credential
        cli = self._cli()
        with self.assertRaises(ProtectedAdminError):
            create_smtp_credential(cli, PROTECTED,
                                   protected_ocids=self.protected)
        self.assertEqual(cli.run_calls, [])
        create_smtp_credential(cli, ORDINARY,
                               protected_ocids=self.protected)
        self.assertIn(["iam", "smtp-credential", "create",
                       "--user-id", ORDINARY,
                       "--description", "mbot"], cli.run_calls)


# ================= Web 面板 =================

FAKE_USERS_WEB = [
    {"id": PROTECTED, "name": "senior-admin",
     "email": "senior@example.com", "lifecycle-state": "ACTIVE",
     "time-created": "2026-01-01T00:00:00Z"},
    {"id": ORDINARY, "name": "alice", "email": "alice@example.com",
     "lifecycle-state": "ACTIVE", "time-created": "2026-01-02T00:00:00Z"},
]

WEB_TEST_PASSWORD = "protected-test-pw-123"


class ProtectedIamWebTestCase(unittest.TestCase):
    """web/routes/iam.py：列表过滤、管理端点、低权创建入口。"""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from web import config as web_config
        from web.app import create_app
        from web.auth import LOGIN_GUARD, SESSIONS, hash_password
        # 认证状态隔离（既有脚手架抖动说明，不是我改出来的）：
        # SESSIONS/LOGIN_GUARD 共用 web/data/mbot_sessions.db 这个
        # SQLite 文件；不隔离时别的测试文件/进程留下的锁定/会话状态
        # 会让登录后立刻 401（test_web_iam 未改也一样抖）。
        # auth_store 的设计就是让测试 patch DATA_DIR 走临时库。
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
        # 敏感 IAM 写入口要求 10 分钟内重新认证过；登录后直接做一次。
        resp = self.client.post(
            "/api/auth/reauth",
            json={"password": WEB_TEST_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.text)
        # 受保护名单写进临时文件（绝不写仓库里的 web/data/ 下）。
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
        # 默认调用方是低权用户；个别测试再改成受保护调用方。
        self.caller = LOW_PRIV
        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self.cli.sdk_list_users.return_value = list(FAKE_USERS_WEB)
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

    def test_list_hides_protected_from_low_priv_caller(self):
        resp = self.client.get("/api/iam/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual([u["id"] for u in data["users"]], [ORDINARY])
        # v2.27.2 L12：非超级管理员看到的隐藏数一律为 0（不泄露
        # 受保护账号的存在与数量）；列表本身仍已过滤。
        self.assertEqual(data["hidden_protected_count"], 0)
        # 响应里绝不能出现受保护账号的完整 OCID。
        self.assertNotIn(PROTECTED, resp.text)

    def test_list_shows_all_to_protected_caller(self):
        self.caller = PROTECTED
        resp = self.client.get("/api/iam/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["users"]), 2)
        self.assertEqual(data["hidden_protected_count"], 0)

    def test_delete_protected_refused(self):
        with patch.object(self.iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{PROTECTED}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("受保护", resp.json()["error"])
        mock_delete.assert_not_called()

    def test_delete_ordinary_still_works(self):
        # v2.27.0：删除先走统一授权 delete_user，只读角色不能删；
        # 这里把调用方登记为 IAM 低权管理员，测的是删除流程本身。
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        with patch.object(self.iam_routes, "delete_user",
                          return_value=None) as mock_delete:
            resp = self.client.delete(
                f"/api/iam/users/{ORDINARY}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        # M1：入口层同时把 tenancy_id 传给核心函数做删前核实。
        mock_delete.assert_called_once_with(
            self.cli, ORDINARY, caller_ocid=LOW_PRIV,
            tenancy_id=FAKE_TENANCY)

    def test_create_admin_refused_for_low_priv_caller(self):
        # 2026-01-06 审计跟进：建管理员已迁到独立接口
        # POST /api/iam/users/admin（普通入口不再建管理员）。
        with patch.object(
                self.iam_routes, "create_user_in_admin_group",
                return_value={"user": {"id": NEW_USER},
                              "group_id": FAKE_ADMIN_GROUP,
                              "group_error": None}) as mock_create:
            resp = self.client.post("/api/iam/users/admin", json={
                "profile": "DEFAULT", "name": "newadmin",
                "email": "new@example.com", "description": "x",
                "confirm": True})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("高级管理员", resp.json()["error"])
        mock_create.assert_not_called()

    def test_create_admin_allowed_for_protected_caller(self):
        self.caller = PROTECTED
        created = {"id": NEW_USER, "name": "newadmin",
                   "email": "new@example.com"}
        with patch.object(
                self.iam_routes, "create_user_in_admin_group",
                return_value={"user": created,
                              "group_id": FAKE_ADMIN_GROUP,
                              "group_error": None}) as mock_create:
            resp = self.client.post("/api/iam/users/admin", json={
                "profile": "DEFAULT", "name": "newadmin",
                "email": "new@example.com", "description": "x",
                "confirm": True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_create.assert_called_once_with(
            self.cli, FAKE_TENANCY, "newadmin", "new@example.com", "x",
            caller_ocid=PROTECTED)

    def test_create_plain_user_allowed_for_low_priv_caller(self):
        # 2026-01-06 审计跟进：普通入口只建无组用户，不再建管理员，
        # 低权调用方也可以用（无组用户没有任何权限，威胁不到受保护
        # 管理员；调用方的 manage users 权限由 OCI 本身校验）。
        # v2.27.0：普通入口先走统一授权 create_user，只读角色不能建；
        # 这里把调用方登记为 IAM 低权管理员（这才是“低权调用方”的
        # 含义），测的是“普通入口不建管理员”本身。
        # v2.27.2 L14：list 成功不再直接给 can_manage_users；调用方
        # 的 profile 须在 MBOT_User_Managers 组里才算能管用户，
        # 这里把 mock 组配好（真实低权管用户账号建时就会进这个组）。
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        self.cli.sdk_list_groups.return_value = [
            {"id": FAKE_GROUP, "name": "MBOT_User_Managers"}]
        self.cli.sdk_list_group_users.return_value = [
            {"user-id": LOW_PRIV}]
        created = {"id": NEW_USER, "name": "plainuser",
                   "email": "plain@example.com"}
        with patch.object(
                self.iam_routes, "create_user",
                return_value=created) as mock_create, \
            patch.object(
                self.iam_routes, "create_user_in_admin_group",
                side_effect=AssertionError(
                    "普通入口绝不能调 create_user_in_admin_group")):
            resp = self.client.post("/api/iam/users", json={
                "profile": "DEFAULT", "name": "plainuser",
                "email": "plain@example.com", "description": "x"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertFalse(resp.json()["admin_group"])
        # v2.27.0：入口层把调用方 OCID 传给核心函数（第二道校验）。
        mock_create.assert_called_once_with(
            self.cli, FAKE_TENANCY, "plainuser",
            "plain@example.com", "x", caller_ocid=LOW_PRIV)

    def test_reset_password_protected_refused(self):
        with patch.object(
                self.iam_routes, "create_or_reset_ui_password",
                return_value="one-time-password") as mock_reset:
            resp = self.client.post(
                f"/api/iam/users/{PROTECTED}/reset-password",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("受保护", resp.json()["error"])
        mock_reset.assert_not_called()

    def test_create_key_protected_refused(self):
        with patch.object(
                self.iam_routes, "create_api_key",
                return_value={"fingerprint": FAKE_FP,
                              "private_key_pem": b"fake",
                              "lifecycle_state": "ACTIVE"}) as mock_key:
            resp = self.client.post(
                f"/api/iam/users/{PROTECTED}/keys",
                json={"profile": "DEFAULT"})
        self.assertEqual(resp.status_code, 400)
        mock_key.assert_not_called()

    def test_low_privilege_create_endpoint(self):
        # v2.27.0：建低权用户只允许超级管理员（统一授权
        # create_low_priv_user）+ 管理员 profile；这里用受保护调用方，
        # 测的是 billing_read / manage_users 两个开关的透传。
        self.caller = PROTECTED
        result = {"user": {"id": NEW_USER, "name": "billing-reader"},
                  "user_id": NEW_USER,
                  "groups": [{"name": "MBOT_Billing_Readers",
                              "id": FAKE_GROUP}],
                  "policies": [{"name": "MBOT_Billing_Read_Policy",
                                "created": True,
                                "statements": [
                                    "Allow group MBOT_Billing_Readers "
                                    "to read usage-report in tenancy"]}],
                  "billing_read": True, "manage_users": False}
        with patch.object(
                self.iam_routes, "create_low_privilege_user",
                return_value=result) as mock_create:
            resp = self.client.post("/api/iam/users/low-privilege", json={
                "profile": "DEFAULT", "name": "billing-reader",
                "email": "br@example.com", "billing_read": True,
                "manage_users": False})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["billing_read"])
        self.assertFalse(data["manage_users"])
        mock_create.assert_called_once()
        _args, kwargs = mock_create.call_args
        self.assertTrue(kwargs["allow_billing_read"])
        self.assertFalse(kwargs["allow_manage_users"])

    def test_protected_admins_endpoints_masked(self):
        # v2.27.2 H3：受保护名单仅超级管理员可见；低权调用方 GET
        # 返回 403（不泄露名单是否存在、有几人）。
        resp = self.client.get("/api/iam/protected-admins")
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn(PROTECTED, resp.text)
        # 低权调用方不能登记。
        resp = self.client.post("/api/iam/protected-admins",
                                json={"profile": "DEFAULT",
                                      "ocid": PROTECTED_2})
        self.assertEqual(resp.status_code, 400)
        # 受保护调用方可以登记；非法 OCID 拒绝。
        self.caller = PROTECTED
        # GET：只返回末 4 位。
        resp = self.client.get("/api/iam/protected-admins")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["protected_admins"],
                         [{"ocid_suffix": PROTECTED[-4:]}])
        self.assertNotIn(PROTECTED, resp.text)
        resp = self.client.post("/api/iam/protected-admins",
                                json={"profile": "DEFAULT",
                                      "ocid": "not-an-ocid"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/iam/protected-admins",
                                json={"profile": "DEFAULT",
                                      "ocid": PROTECTED_2})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 2)
        self.assertEqual(resp.json()["ocid_suffix"], PROTECTED_2[-4:])
        # 移除一个可以；移除最后一个拒绝。
        resp = self.client.delete(
            f"/api/iam/protected-admins/{PROTECTED_2}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)
        resp = self.client.delete(
            f"/api/iam/protected-admins/{PROTECTED}?profile=DEFAULT")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("最后一个", resp.json()["error"])

    def test_protected_admins_seed_current(self):
        self.caller = PROTECTED
        resp = self.client.post("/api/iam/protected-admins",
                                json={"profile": "DEFAULT",
                                      "seed_current": True})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)  # 已在名单里，幂等


class ProtectedEmailWebTestCase(ProtectedIamWebTestCase):
    """web/routes/email.py：SMTP 凭据入口与用户列表过滤。"""

    def test_smtp_credential_protected_refused(self):
        from web.routes import email as email_routes
        with patch.object(email_routes, "create_smtp_credential",
                          return_value={"username": "u",
                                        "password": "p"}) as mock_create:
            resp = self.client.post(
                "/api/email/smtp-credentials",
                json={"user_id": PROTECTED, "description": "mbot"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("受保护", resp.json()["error"])
        mock_create.assert_not_called()

    def test_smtp_credential_readonly_refused_by_role(self):
        # 角色层（v2.27.0）：只读账号无权建 SMTP 凭据——受保护目标
        # 检查通过（目标是普通用户），角色授权仍拒绝，OCI 不调用。
        from web.routes import email as email_routes
        set_role(LOW_PRIV, "readonly", path=self._roles_path)
        with patch.object(email_routes, "create_smtp_credential",
                          return_value={"username": "u",
                                        "password": "p"}) as mock_create, \
                patch.object(email_routes, "get_profile_user_id",
                             return_value=LOW_PRIV):
            resp = self.client.post(
                "/api/email/smtp-credentials",
                json={"user_id": ORDINARY, "description": "mbot"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("无权", resp.json()["error"])
        mock_create.assert_not_called()

    def test_smtp_credential_iam_admin_allowed(self):
        # IAM 低权管理员在角色矩阵里可以建普通用户的 SMTP 凭据。
        from web.routes import email as email_routes
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        with patch.object(email_routes, "create_smtp_credential",
                          return_value={"username": "u",
                                        "password": "p"}) as mock_create, \
                patch.object(email_routes, "get_profile_user_id",
                             return_value=LOW_PRIV):
            resp = self.client.post(
                "/api/email/smtp-credentials",
                json={"user_id": ORDINARY, "description": "mbot"})
        self.assertEqual(resp.status_code, 201, resp.text)
        mock_create.assert_called_once()

    def test_email_users_list_hides_protected(self):
        from web.routes import email as email_routes
        cli = MagicMock()
        with patch.object(email_routes, "resolve_profile",
                          return_value=(cli, FAKE_TENANCY)), \
             patch.object(email_routes, "list_iam_users",
                          return_value=list(FAKE_USERS_WEB)), \
             patch.object(email_routes, "get_profile_user_id",
                          return_value=LOW_PRIV):
            resp = self.client.get("/api/email/users?profile=DEFAULT")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual([u["id"] for u in data["users"]], [ORDINARY])
        # v2.27.2 L12：非超级管理员看到的隐藏数一律为 0。
        self.assertEqual(data["hidden_protected_count"], 0)


# ================= Telegram 机器人（菜单 8） =================

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321

FAKE_USERS_BOT = [
    {"id": PROTECTED, "name": "senior-admin",
     "email": "senior@example.com", "lifecycle-state": "ACTIVE",
     "time-created": "2026-01-01T00:00:00Z"},
    {"id": ORDINARY, "name": "alice", "email": "alice@example.com",
     "lifecycle-state": "ACTIVE", "time-created": "2026-01-02T00:00:00Z"},
]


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


def _reply_markup_of(update):
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    _args, kwargs = mock.await_args_list[-1]
    return kwargs.get("reply_markup")


def _callbacks_of(markup):
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard
            for b in row]


def _button_texts_of(markup):
    if markup is None:
        return []
    return [b.text for row in markup.inline_keyboard for b in row]


class ProtectedIamBotTestCase(unittest.IsolatedAsyncioTestCase):
    """tgbot/handlers_extra.py 菜单 8：列表过滤与执行守卫。"""

    def setUp(self):
        from tgbot import config as bot_config
        import tgbot.handlers_extra as he
        self.he = he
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
        self.caller = LOW_PRIV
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

    def _iam_context(self):
        context = _make_context()
        context.user_data["iam_users"] = list(FAKE_USERS_BOT)
        context.user_data["iam_users_profile"] = "DEFAULT"
        context.user_data["iam_users_region"] = "ap-singapore-1"
        return context

    async def test_menu8_hides_protected_from_low_priv(self):
        update = _make_update(callback_data="o:users")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)):
            await self.he.handle_users(update, context)
        text = _reply_text_of(update)
        # 用户名只在按钮上（fmt_user_list 正文只有人数），断言按钮文本。
        self.assertIn("1 个用户", text)
        # L12（2026-01-07 第五份审计）：非管理员看到的隐藏提示不带
        # 数字，不泄露受保护账号的数量。
        self.assertIn("部分高级管理员账号已隐藏", text)
        self.assertNotIn("1 个高级管理员账号已隐藏", text)
        button_texts = _button_texts_of(_reply_markup_of(update))
        self.assertTrue(any("alice" in t for t in button_texts))
        self.assertFalse(any("senior-admin" in t for t in button_texts))
        # 存进 user_data 的也是过滤后的列表。
        self.assertEqual([u["id"] for u in
                          context.user_data["iam_users"]], [ORDINARY])
        # 低权调用方看不到新建管理员按钮，也看不到 Bot 用户创建按钮
        # （L11：按钮只对有权限的角色渲染，与回调层校验条件一致）。
        callbacks = _callbacks_of(_reply_markup_of(update))
        self.assertNotIn("u:adduser", callbacks)
        self.assertNotIn("u:add", callbacks)
        self.assertNotIn("u:botuser", callbacks)

    async def test_menu8_shows_all_to_protected_caller(self):
        self.caller = PROTECTED
        update = _make_update(callback_data="o:users")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)):
            await self.he.handle_users(update, context)
        text = _reply_text_of(update)
        self.assertIn("2 个用户", text)
        self.assertNotIn("已隐藏", text)
        button_texts = _button_texts_of(_reply_markup_of(update))
        self.assertTrue(any("alice" in t for t in button_texts))
        self.assertTrue(any("senior-admin" in t for t in button_texts))
        callbacks = _callbacks_of(_reply_markup_of(update))
        self.assertIn("u:adduser", callbacks)
        self.assertIn("u:add", callbacks)

    async def test_menu8_botuser_visible_to_super_admin(self):
        """L11：超级管理员仍能看到“创建 Bot API 权限用户”按钮。"""
        self.caller = PROTECTED
        update = _make_update(callback_data="o:users")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)):
            await self.he.handle_users(update, context)
        callbacks = _callbacks_of(_reply_markup_of(update))
        self.assertIn("u:botuser", callbacks)

    def test_hidden_note_shows_count_to_admin(self):
        """L12：能管管理员的调用方仍看到隐藏数量。"""
        with patch.object(self.he, "_caller_may_manage_admins",
                          return_value=True):
            note = self.he._hidden_protected_note(_make_context(), 3)
        self.assertIn("3 个高级管理员账号已隐藏", note)

    def test_hidden_note_hides_count_from_non_admin(self):
        """L12：非管理员看到的提示不带数字。"""
        with patch.object(self.he, "_caller_may_manage_admins",
                          return_value=False):
            note = self.he._hidden_protected_note(_make_context(), 3)
        self.assertIn("部分高级管理员账号已隐藏", note)
        self.assertNotIn("3", note)

    def test_hidden_note_empty_when_none_hidden(self):
        self.assertEqual(
            self.he._hidden_protected_note(_make_context(), 0), "")

    async def test_emails_hidden_note_without_count_for_low_priv(self):
        """L12：邮箱列表里非管理员看到的隐藏提示也不带数字。"""
        update = _make_update(callback_data="o:emails")
        context = _make_context()
        with patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)):
            await self.he.handle_emails(update, context)
        text = _reply_text_of(update)
        self.assertIn("部分高级管理员账号已隐藏", text)
        self.assertNotIn("1 个高级管理员账号已隐藏", text)

    async def test_confirm_deluser_final_recheck_blocks_when_target_vanishes(self):
        """L13：第一次重查目标还在、紧贴删除的最后一次重查发现目标
        已消失时，以最后一次结果为准，拒绝删除。"""
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        update = _make_update(callback_data="c:deluser:1")
        context = self._iam_context()
        # v2.29.1 M1 新契约：删除确认须先登记 nonce 并带目标尾码，
        # 否则 handle_confirm 直接拒绝（下面三处 deluser 测试同理）。
        register_pending_confirm(context, "deluser", "1", ORDINARY)
        with patch.object(self.he, "is_last_admin",
                          return_value=False), \
             patch.object(self.he, "delete_user",
                          return_value=None) as mock_delete, \
             patch.object(self.he, "list_users",
                          side_effect=[list(FAKE_USERS_BOT),
                                       [u for u in FAKE_USERS_BOT
                                        if u["id"] != ORDINARY]]):
            handled = await self.he.handle_confirm(
                "deluser", "1", update, context,
                confirm_tail=confirm_target_tail(ORDINARY))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("已不存在", _reply_text_of(update))

    async def test_confirm_deluser_final_recheck_blocks_when_newly_protected(self):
        """L13：最后一次重查发现目标刚被加进受保护名单时，以最后一次
        结果为准，拒绝删除。"""
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        update = _make_update(callback_data="c:deluser:1")
        context = self._iam_context()
        register_pending_confirm(context, "deluser", "1", ORDINARY)
        with patch.object(self.he, "is_last_admin",
                          return_value=False), \
             patch.object(self.he, "delete_user",
                          return_value=None) as mock_delete, \
             patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)), \
             patch.object(self.he, "_is_protected_target",
                          side_effect=[False, False, True]):
            handled = await self.he.handle_confirm(
                "deluser", "1", update, context,
                confirm_tail=confirm_target_tail(ORDINARY))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("受保护", _reply_text_of(update))

    async def test_user_detail_hidden_from_low_priv(self):
        update = _make_update(callback_data="u:detail:0")
        context = self._iam_context()
        await self.he.user_callback(update, context)
        self.assertIn("仅高级管理员可见", _reply_text_of(update))

    async def test_user_detail_visible_to_protected(self):
        self.caller = PROTECTED
        update = _make_update(callback_data="u:detail:0")
        context = self._iam_context()
        await self.he.user_callback(update, context)
        self.assertIn("senior-admin", _reply_text_of(update))

    async def test_confirm_deluser_blocked_for_protected(self):
        update = _make_update(callback_data="c:deluser:0")
        context = self._iam_context()
        register_pending_confirm(context, "deluser", "0", PROTECTED)
        with patch.object(self.he, "is_last_admin",
                          return_value=False), \
             patch.object(self.he, "delete_user",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "deluser", "0", update, context,
                confirm_tail=confirm_target_tail(PROTECTED))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("受保护", _reply_text_of(update))

    async def test_confirm_deluser_works_for_ordinary(self):
        # v2.27.0：删除先走统一授权 delete_user，只读角色不能删；
        # 这里把调用方登记为 IAM 低权管理员，测的是删除流程本身
        # （删前重查目标 + 最后管理员检查 + 确认执行）。
        set_role(LOW_PRIV, "iam_admin", path=self._roles_path)
        update = _make_update(callback_data="c:deluser:1")
        context = self._iam_context()
        register_pending_confirm(context, "deluser", "1", ORDINARY)
        with patch.object(self.he, "is_last_admin",
                          return_value=False), \
             patch.object(self.he, "delete_user",
                          return_value=None) as mock_delete, \
             patch.object(self.he, "list_users",
                          return_value=list(FAKE_USERS_BOT)):
            handled = await self.he.handle_confirm(
                "deluser", "1", update, context,
                confirm_tail=confirm_target_tail(ORDINARY))
        self.assertTrue(handled)
        mock_delete.assert_called_once()
        self.assertIn("已删除", _reply_text_of(update))

    async def test_confirm_resetpwd_blocked_for_protected(self):
        update = _make_update(callback_data="c:resetpwd:0")
        context = self._iam_context()
        with patch.object(
                self.he, "create_or_reset_ui_password",
                return_value="one-time-password") as mock_reset:
            handled = await self.he.handle_confirm(
                "resetpwd", "0", update, context)
        self.assertTrue(handled)
        mock_reset.assert_not_called()
        self.assertIn("受保护", _reply_text_of(update))

    async def test_confirm_userdesc_blocked_for_protected(self):
        update = _make_update(callback_data="c:userdesc:0")
        context = self._iam_context()
        context.user_data["pending_user_desc"] = "new description"
        with patch.object(self.he, "update_user",
                          return_value={}) as mock_update:
            handled = await self.he.handle_confirm(
                "userdesc", "0", update, context)
        self.assertTrue(handled)
        mock_update.assert_not_called()
        self.assertIn("受保护", _reply_text_of(update))

    async def test_confirm_addadmin_blocked_for_low_priv(self):
        update = _make_update(callback_data="c:addadmin:0")
        context = _make_context()
        context.user_data["add_admin"] = {"name": "newadmin",
                                          "email": "new@example.com"}
        with patch.object(self.he, "create_user",
                          return_value={"id": NEW_USER}) as mock_create:
            handled = await self.he.handle_confirm(
                "addadmin", "0", update, context)
        self.assertTrue(handled)
        mock_create.assert_not_called()
        self.assertIn("高级管理员", _reply_text_of(update))

    async def test_confirm_addiamuser_blocked_for_low_priv(self):
        # v2.27.0：普通用户创建走统一授权 create_user，只读角色拒绝。
        # （旧测试 mock 的是 create_user_in_admin_group，但 Bot 端
        # 普通入口调的是 create_user——旧 mock 目标不存在，测试本身
        # 在基线就是 ERROR；这里按现实现修正。）
        update = _make_update(callback_data="c:addiamuser:0")
        context = _make_context()
        context.user_data["iam_add_user_target"] = (
            "DEFAULT", "ap-singapore-1")
        context.user_data["add_iam_user"] = {"name": "u1",
                                            "email": "u1@example.com"}
        with patch.object(
                self.he, "create_user",
                return_value={"id": NEW_USER}) as mock_create:
            handled = await self.he.handle_confirm(
                "addiamuser", "0", update, context)
        self.assertTrue(handled)
        mock_create.assert_not_called()
        self.assertIn("超级管理员", _reply_text_of(update))


# ================= MFA 设备 =================

class MfaGuardTestCase(unittest.TestCase):
    """MFA 设备删除也走同一校验（批量清除不能拆高级管理员的第二道锁）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "protected_admins.json")
        save_protected_admin_ocids({PROTECTED}, self.path)
        self._env_patch = patch.dict(
            os.environ, {"MBOT_PROTECTED_ADMINS_FILE": self.path,
                         "MBOT_IAM_ROLES_FILE": os.path.join(
                             self._tmp.name, "iam_roles.json")})
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

    def test_delete_mfa_device_blocked_for_protected(self):
        import tgbot.handlers_extra as he
        cli = MagicMock()
        # （v2.27.0：delete_mfa_device 先走统一授权，这里用超级管理
        # 员调用方，测的是“目标保护”本身，不是角色拒绝。）
        with self.assertRaises(ProtectedAdminError):
            he.delete_mfa_device(cli, PROTECTED, "device-001",
                                 caller_ocid=PROTECTED)
        cli.run.assert_not_called()
        he.delete_mfa_device(cli, ORDINARY, "device-001",
                             caller_ocid=PROTECTED)
        cli.run.assert_called_once_with(
            ["iam", "mfa-totp-device", "delete", "--user-id", ORDINARY,
             "--mfa-totp-device-id", "device-001", "--force"])

    def test_list_mfa_devices_skips_protected(self):
        import tgbot.handlers_extra as he
        cli = MagicMock()
        cli.run.return_value = {"data": [{"id": "device-001",
                                           "lifecycle-state": "ACTIVE"}]}
        users = [{"id": PROTECTED, "name": "senior-admin"},
                 {"id": ORDINARY, "name": "alice"}]
        with patch.object(he, "list_users", return_value=users):
            devices = he.list_mfa_devices(cli, FAKE_TENANCY)
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["user_id"], ORDINARY)
        called_user_ids = []
        for call in cli.run.call_args_list:
            args = call[0][0]
            called_user_ids.append(args[args.index("--user-id") + 1])
        self.assertNotIn(PROTECTED, called_user_ids)


# ================= MCP =================

class McpNoIamToolsTestCase(unittest.TestCase):
    """mcp_server.py 不暴露任何 IAM 工具（无绕过入口）。"""

    def test_no_iam_tools_exposed(self):
        from mcp_server import get_tools
        names = [tool["name"] for tool in get_tools()]
        self.assertEqual(sorted(names), sorted([
            "oci_list_instances", "oci_instance_detail", "oci_quota",
            "oci_free_tier_summary", "cf_list_zones",
            "cf_list_dns_records",
        ]))
        for name in names:
            self.assertNotIn("iam", name)
            self.assertNotIn("user", name)


if __name__ == "__main__":
    unittest.main()
