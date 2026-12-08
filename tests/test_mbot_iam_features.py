"""Offline unit tests for M_Bot IAM additions; no real OCI calls.

Converted from ChatGPT's standalone script into a proper unittest module
so it runs under the normal test discovery. The placeholder email
api@example.com stands in for the operator's real address.
"""
import datetime
import json
import os
import tempfile
import unittest

from oci.iam import (
    build_oci_config,
    create_api_key,
    create_bot_permission_user,
    create_or_reset_ui_password,
    get_profile_tenancy_id,
    get_profile_api_fingerprint,
    is_last_admin,
)


_TMP_DIR = None


def setUpModule():
    """把角色表与受保护名单指向临时文件：create_bot_permission_user
    会顺手登记 bot_api 角色（写盘），绝不能写进仓库里的 web/data/。
    v2.27.2 H1：授权层不再因“名单为空”默认放行，写操作测试须显式
    传调用方与受保护名单（见各测试里的 caller_ocid /
    protected_ocids=frozenset(), allow_empty_bootstrap=True），不再依赖磁盘上的名单状态。"""
    global _TMP_DIR
    _TMP_DIR = tempfile.TemporaryDirectory()
    os.environ["MBOT_IAM_ROLES_FILE"] = os.path.join(
        _TMP_DIR.name, "iam_roles.json")
    os.environ["MBOT_PROTECTED_ADMINS_FILE"] = os.path.join(
        _TMP_DIR.name, "protected_admins.json")


# 假管理员调用方（v2.27.2 H1：写操作测试显式传调用方身份，不再
# 靠“空名单默认放行”；protected_ocids=frozenset(), allow_empty_bootstrap=True 是调用方自声明
# 的引导期状态，与磁盘无关）。
_FAKE_ADMIN = "ocid1.user.oc1..testadmin0001"


def tearDownModule():
    os.environ.pop("MBOT_IAM_ROLES_FILE", None)
    os.environ.pop("MBOT_PROTECTED_ADMINS_FILE", None)
    if _TMP_DIR is not None:
        _TMP_DIR.cleanup()


class FakeOCI:
    profile = "DEFAULT"
    region = "ap-singapore-1"

    def __init__(self):
        self.calls = []
        self.public_key_path = None
        self.api_keys = []
        self.groups = []
        self.group_users = {}
        self.policies = []

    def sdk_list_group_users(self, compartment_id, group_id):
        return list(self.group_users.get(group_id, []))

    def sdk_list_api_keys(self, user_id):
        return list(self.api_keys)

    def sdk_list_groups(self, tenancy_id):
        return list(self.groups)

    def sdk_list_users(self, tenancy_id):
        return []

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        cmd = args[:3]
        if cmd == ["iam", "user", "ui-password"]:
            return {"data": {"password": "one-time-password"}}
        if cmd == ["iam", "group", "create"]:
            # M1（v2.29.2）：建组后新组要出现在后续的组列表里（生产上
            # SDK list_groups 分页返回全部组，含刚建好的 ACTIVE 组），
            # 否则 add_user_to_group 按组 OCID 解析不到名字会拒绝。
            name = args[args.index("--name") + 1]
            self.groups.append({"id": "group-ocid", "name": name})
            return {"data": {"id": "group-ocid"}}
        if cmd == ["iam", "user", "create"]:
            assert "--description" in args
            return {"data": {"id": "user-ocid", "name": "api_user",
                             "email": "api@example.com"}}
        if cmd == ["iam", "policy", "list"]:
            return {"data": list(self.policies)}
        if cmd == ["iam", "policy", "create"]:
            return {"data": {"id": "policy-ocid"}}
        if cmd == ["iam", "policy", "update"]:
            return {"data": {"id": "policy-ocid"}}
        if cmd == ["iam", "user", "list-groups"]:
            return {"data": []}
        if cmd == ["iam", "group", "add-user"]:
            return None
        if cmd == ["iam", "user", "api-key"]:
            self.public_key_path = args[args.index("--key-file") + 1]
            assert os.path.exists(self.public_key_path)
            return {"data": {"fingerprint": "aa:bb:cc"}}
        raise AssertionError(args)


class TestIamFeatures(unittest.TestCase):
    def test_ui_password_reset(self):
        cli = FakeOCI()
        self.assertEqual(
            create_or_reset_ui_password(cli, "user-ocid",
                                        caller_ocid=_FAKE_ADMIN,
                                        protected_ocids=frozenset(), allow_empty_bootstrap=True),
            "one-time-password")
        pwd_call = next(
            c for c in cli.calls if c[:3] == ["iam", "user", "ui-password"])
        self.assertEqual(
            pwd_call,
            ["iam", "user", "ui-password", "create-or-reset",
             "--user-id", "user-ocid"])

    def test_ui_password_reset_translates_oci_errors(self):
        # OCI 拒绝时不把原始 ServiceError JSON 甩给调用方，翻译成中文。
        class FailingOCI(FakeOCI):
            def __init__(self, message):
                super().__init__()
                self.message = message

            def run(self, args, timeout=None):
                raise RuntimeError(self.message)

        with self.assertRaises(RuntimeError) as ctx:
            create_or_reset_ui_password(
                FailingOCI("ServiceError: NotAuthorizedOrNotFound"),
                "user-ocid", caller_ocid=_FAKE_ADMIN,
                protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertIn("manage users in tenancy", str(ctx.exception))
        with self.assertRaises(RuntimeError) as ctx:
            create_or_reset_ui_password(
                FailingOCI("ServiceError: IdcsConversionError"),
                "user-ocid", caller_ocid=_FAKE_ADMIN,
                protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertIn("ACTIVE", str(ctx.exception))

    def test_build_oci_config(self):
        config = build_oci_config(
            "api_user", "ocid1.user.oc1..testuser0001",
            "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99",
            "ocid1.tenancy.oc1..testtenant1", "ap-singapore-1")
        self.assertEqual(config,
                         "[api_user]\n"
                         "user=ocid1.user.oc1..testuser0001\n"
                         "fingerprint=aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99\n"
                         "key_file=/root/oci_api_key.pem\n"
                         "tenancy=ocid1.tenancy.oc1..testtenant1\n"
                         "region=ap-singapore-1\n")
        with self.assertRaises(ValueError):
            build_oci_config("", "user-ocid", "fp", "tenancy", "region")

    def test_bot_permission_user(self):
        cli = FakeOCI()
        bot = create_bot_permission_user(
            cli, "tenancy-ocid", "Group_for_Api_used", "api_user",
            "api@example.com", "Api_User_Policy",
            caller_ocid=_FAKE_ADMIN, protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(bot["user_id"], "user-ocid")
        self.assertTrue(bot["group_created"])
        self.assertTrue(bot["user_created"])
        self.assertTrue(bot["policy_created"])
        self.assertTrue(
            any(c[:3] == ["iam", "group", "add-user"] for c in cli.calls))
        policy_call = next(c for c in cli.calls
                           if c[:3] == ["iam", "policy", "create"])
        policy_json = policy_call[policy_call.index("--statements") + 1]
        # 2026-11-27 用户决定：Bot 用户不给 manage users（能改别人密码），
        # 只给实例/卷/网络三项。
        # 2026-12-06 用户定：再显式写出安全列表与 NSG 两条（共 5 条；
        # 技术上 virtual-network-family 已含这两项，明着写是有保障）。
        self.assertNotIn("manage users in tenancy", policy_json)
        self.assertNotIn("manage all-resources", policy_json)
        self.assertNotIn("manage groups", policy_json)
        self.assertNotIn("manage policies", policy_json)
        self.assertIn("manage instance-family", policy_json)
        self.assertIn("manage volume-family", policy_json)
        self.assertIn("manage virtual-network-family", policy_json)
        self.assertIn("manage security-lists", policy_json)
        self.assertIn("manage network-security-groups", policy_json)
        self.assertEqual(len(json.loads(policy_json)), 5)

    def test_existing_policy_is_extended_without_losing_old_statements(self):
        cli = FakeOCI()
        cli.policies = [{
            "id": "policy-ocid", "name": "Api_User_Policy",
            "version-date": "2026-01-01",
            "statements": [
                "Allow group Group_for_Api_used to manage instance-family in tenancy",
                "Allow group Group_for_Api_used to manage volume-family in tenancy",
            ],
        }]
        create_bot_permission_user(
            cli, "tenancy-ocid", "Group_for_Api_used", "api_user",
            "api@example.com", "Api_User_Policy",
            caller_ocid=_FAKE_ADMIN, protected_ocids=frozenset(), allow_empty_bootstrap=True)
        update_call = next(c for c in cli.calls
                           if c[:3] == ["iam", "policy", "update"])
        statements = update_call[update_call.index("--statements") + 1]
        self.assertNotIn("manage users in tenancy", statements)
        self.assertNotIn("manage all-resources", statements)
        self.assertNotIn("manage groups", statements)
        self.assertNotIn("manage policies", statements)
        self.assertIn("manage instance-family", statements)
        self.assertIn("manage virtual-network-family", statements)
        # 2026-12-06 用户定：合并时也要把安全列表与 NSG 两条补进去。
        self.assertIn("manage security-lists", statements)
        self.assertIn("manage network-security-groups", statements)
        self.assertIn("--force", update_call)
        # OCI 要求改 statements 时必须同时传 --version-date，
        # 只传其一会报 "both parameters must be specified"。
        # 沿用策略现有的 version-date。
        self.assertEqual(
            update_call[update_call.index("--version-date") + 1],
            "2026-01-01")

    def test_existing_policy_with_old_three_statements_gets_firewall_two(self):
        # 2026-12-06 用户定：已存在同名 Policy 且只有旧三条时，
        # 合并分支必须把 security-lists / network-security-groups
        # 两条补进去（共 5 条），旧语句原样保留、不丢。
        cli = FakeOCI()
        cli.policies = [{
            "id": "policy-ocid", "name": "Api_User_Policy",
            "version-date": "2026-01-01",
            "statements": [
                "Allow group Group_for_Api_used to manage instance-family in tenancy",
                "Allow group Group_for_Api_used to manage volume-family in tenancy",
                "Allow group Group_for_Api_used to manage virtual-network-family in tenancy",
            ],
        }]
        create_bot_permission_user(
            cli, "tenancy-ocid", "Group_for_Api_used", "api_user",
            "api@example.com", "Api_User_Policy",
            caller_ocid=_FAKE_ADMIN, protected_ocids=frozenset(), allow_empty_bootstrap=True)
        update_call = next(c for c in cli.calls
                           if c[:3] == ["iam", "policy", "update"])
        merged = json.loads(
            update_call[update_call.index("--statements") + 1])
        self.assertEqual(len(merged), 5)
        self.assertIn("Allow group Group_for_Api_used to manage "
                      "security-lists in tenancy", merged)
        self.assertIn("Allow group Group_for_Api_used to manage "
                      "network-security-groups in tenancy", merged)
        # 旧三条原样保留在前，新增两条追加在后。
        self.assertEqual(merged[:3], cli.policies[0]["statements"])
        for forbidden in ("manage users in tenancy",
                          "manage all-resources",
                          "manage groups", "manage policies"):
            self.assertNotIn(forbidden, " ".join(merged))

    def test_policy_update_without_version_date_uses_today(self):
        # 2026-11-27 真机：Api_User_Policy 的 version-date 是 null，
        # 旧代码只传 --statements，OCI 直接拒绝整个更新。
        cli = FakeOCI()
        cli.policies = [{
            "id": "policy-ocid", "name": "Api_User_Policy",
            "version-date": None,
            "statements": [
                "Allow group Group_for_Api_used to manage instance-family in tenancy",
            ],
        }]
        create_bot_permission_user(
            cli, "tenancy-ocid", "Group_for_Api_used", "api_user",
            "api@example.com", "Api_User_Policy",
            caller_ocid=_FAKE_ADMIN, protected_ocids=frozenset(), allow_empty_bootstrap=True)
        update_call = next(c for c in cli.calls
                           if c[:3] == ["iam", "policy", "update"])
        self.assertEqual(
            update_call[update_call.index("--version-date") + 1],
            datetime.date.today().isoformat())
        self.assertIn("--force", update_call)

    def test_api_key_generation_and_limit(self):
        cli = FakeOCI()
        key = create_api_key(cli, "user-ocid", caller_ocid=_FAKE_ADMIN,
                             protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertEqual(key["fingerprint"], "aa:bb:cc")
        self.assertTrue(key["private_key_pem"].startswith(b"-----BEGIN"))
        self.assertTrue(cli.public_key_path)
        self.assertFalse(os.path.exists(cli.public_key_path))
        cli.api_keys = [{"fingerprint": str(i)} for i in range(3)]
        with self.assertRaises(ValueError) as ctx:
            create_api_key(cli, "user-ocid", caller_ocid=_FAKE_ADMIN,
                           protected_ocids=frozenset(), allow_empty_bootstrap=True)
        self.assertIn("3 个", str(ctx.exception))

    def test_profile_lookup_without_reading_key(self):
        # Profile identity fields are read without touching the
        # private-key path.
        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as cfg:
            cfg.write("[DEFAULT]\nuser=user-ocid\nfingerprint=AA:BB:CC\n"
                      "tenancy=tenancy-ocid\nkey_file=/not/read/private.pem\n")
            cfg.flush()
            self.assertEqual(
                get_profile_tenancy_id("DEFAULT", cfg.name),
                "tenancy-ocid")
            self.assertEqual(
                get_profile_api_fingerprint("DEFAULT", cfg.name),
                "aa:bb:cc")

    def test_is_last_admin(self):
        cli = FakeOCI()
        cli.groups = [{"name": "Administrators", "id": "group-ocid"}]
        # 组里只剩目标用户一人 -> 是最后一个管理员。
        # sdk_list_group_users 返回成员关系，user-id 才是用户 OCID。
        cli.group_users = {"group-ocid": [{"user-id": "user-ocid"}]}
        self.assertTrue(is_last_admin(cli, "tenancy-ocid", "user-ocid"))
        # 组里还有其他成员 -> 不是最后一个。
        cli.group_users = {"group-ocid": [{"user-id": "user-ocid"},
                                          {"user-id": "other-ocid"}]}
        self.assertFalse(is_last_admin(cli, "tenancy-ocid", "user-ocid"))
        # 目标用户不在 Administrators 组里 -> 不是管理员。
        cli.group_users = {"group-ocid": [{"user-id": "other-ocid"}]}
        self.assertFalse(is_last_admin(cli, "tenancy-ocid", "user-ocid"))
        # v2.27.0 fail-closed：没有 Administrators 组 -> 查不到管理员
        # 状态，一律拒绝（抛错），不再按“不是最后管理员”放行。
        cli.groups = []
        with self.assertRaises(RuntimeError):
            is_last_admin(cli, "tenancy-ocid", "user-ocid")


if __name__ == "__main__":
    unittest.main()
