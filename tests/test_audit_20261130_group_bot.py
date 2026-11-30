#!/usr/bin/env python3
"""v2.29.1 Telegram 机器人组修补回归测试（2026-11-30 审计）。

覆盖：
- H1：无凭据时 DEFAULT 不进列表、空账号保留占位、默认回落主区。
- H2：账号表以 env 文件为准（进程环境变量里的已删账号不复活）、
  reload_profiles() 刷新、切换时拒绝已删账号与占位符账号。
- M1：确认 nonce（目标尾码 + TTL + 单次消费）与确认键盘带尾码。
- M2：L15 删除二次认证（密码通过才执行、输错记日志不执行、
  3 次失败取消、哈希未配置拒绝）。
- M3：待确认主机密钥落盘共享（0600，bot 记的面板可见）。
- M4：未设 allowlist 时切管理员 profile 默认拒绝，低权可切。
- L1：Web 复用 tgbot.task_store 的签名实现（同一函数对象、同一密钥）。
- L2：受保护名单与角色表默认路径跟 MBOT_WEB_DATA_DIR 走。
- L3：handlers_menu.py 的 PBKDF2 注释为 600000 次。
- L4：演示模式下 Bot 危险写操作直接拒绝。

运行：python3 -m unittest tests.test_audit_20261130_group_bot -v
"""

import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import config as bot_config
from tgbot.confirm import (
    CONFIRM_TTL_SECONDS,
    build_confirm_callback,
    confirm_target_tail,
    register_pending_confirm,
    validate_pending_confirm,
)

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321
GROUP_ID = "ocid1.group.oc1..testgroup01"
POLICY_ID = "ocid1.policy.oc1..testpolicy01"
USER_ID = "ocid1.user.oc1..testuser00001"

FAKE_FILE_PROFILES = {
    "ACCOUNT2": {"region": "us-sanjose-1",
                 "tenancy": "ocid1.tenancy.oc1..fake2"},
    "SG1": {"region": "ap-singapore-1",
            "tenancy": "ocid1.tenancy.oc1..fake-sg1"},
}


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


def _all_reply_texts(update):
    mock = update.effective_message.reply_text
    texts = []
    for args, _kwargs in mock.await_args_list:
        if args:
            texts.append(args[0])
    return texts


# ================= H1：死 DEFAULT =================

class H1DeadDefaultTestCase(unittest.TestCase):
    """H1：本地 tgbot/config.py 已有修补（GitHub v2.29.0 漏推），补测试锁定。"""

    def _build(self, file_profiles, env_file_compartments=None):
        with patch.dict(os.environ, {}, clear=True), \
                patch("oci.client.read_oci_config_profiles",
                      return_value=file_profiles), \
                patch.object(bot_config, "_env_file_compartments",
                             return_value=env_file_compartments
                             if env_file_compartments is not None
                             else {}):
            return bot_config._build_profiles()

    def test_no_credentials_no_default(self):
        """配置文件里没有 [DEFAULT]、env 也没配时，DEFAULT 不进列表。"""
        profiles = self._build(FAKE_FILE_PROFILES)
        self.assertNotIn("DEFAULT", profiles)
        self.assertIn("ACCOUNT2", profiles)
        self.assertIn("SG1", profiles)

    def test_placeholder_when_no_accounts(self):
        """一个账号都没有时仍保留占位 DEFAULT（全新安装状态）。"""
        profiles = self._build({})
        self.assertEqual(list(profiles), ["DEFAULT"])
        self.assertEqual(profiles["DEFAULT"]["compartment_id"],
                         bot_config.PLACEHOLDER_COMPARTMENT_ID)

    def test_effective_default_falls_back_to_home_region(self):
        """DEFAULT 不在时默认回落到主区（新加坡）账号。"""
        profiles = self._build(FAKE_FILE_PROFILES)
        self.assertEqual(
            bot_config.effective_default_profile(profiles), "SG1")

    def test_effective_default_sorted_fallback(self):
        profiles = {
            "ZULU": {"region": "us-chicago-1"},
            "ALPHA": {"region": "us-sanjose-1"},
        }
        self.assertEqual(
            bot_config.effective_default_profile(profiles), "ALPHA")


# ================= H2：账号表以 env 文件为准 =================

class H2EnvFileProfilesTestCase(unittest.TestCase):
    """H2：tgbot 也以 env 文件为准读 MBOT_COMPARTMENT_*。"""

    def test_stale_process_env_does_not_resurrect_deleted(self):
        """进程环境变量里留着已删账号，env 文件里没有——不复活。"""
        with tempfile.TemporaryDirectory() as tmp:
            env_file = os.path.join(tmp, ".rbot-clone.env")
            with open(env_file, "w", encoding="utf-8") as handle:
                handle.write(
                    "MBOT_COMPARTMENT_KEEPED=ocid1.tenancy.oc1..keeped\n")
            file_profiles = {
                "KEEPED": {"region": "ap-singapore-1",
                           "tenancy": "ocid1.tenancy.oc1..keeped"},
            }
            env = {
                # DELETED 只在进程环境变量里（删账号后残留的旧值）。
                "MBOT_COMPARTMENT_DELETED": "ocid1.tenancy.oc1..deleted",
                "MBOT_COMPARTMENT_KEEPED": "ocid1.tenancy.oc1..keeped",
            }
            with patch.dict(os.environ, env, clear=True), \
                    patch("oci.client.read_oci_config_profiles",
                          return_value=file_profiles), \
                    patch("web.config.ENV_FILE", env_file):
                profiles = bot_config._build_profiles()
            self.assertIn("KEEPED", profiles)
            self.assertNotIn("DELETED", profiles)
            self.assertNotIn("DEFAULT", profiles)

    def test_reload_profiles_picks_up_env_file_change(self):
        """reload_profiles() 从磁盘重读，删账号后列表立即更新。"""
        saved_profiles = dict(bot_config.PROFILES)
        saved_default = bot_config.DEFAULT_PROFILE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                env_file = os.path.join(tmp, ".rbot-clone.env")
                with open(env_file, "w", encoding="utf-8") as handle:
                    handle.write(
                        "MBOT_COMPARTMENT_ENVONLY=ocid1.tenancy.oc1..env\n")
                # ENVONLY 只在 env 文件里（不在 oci_config 文件里），
                # 这样删 env 行后重算不会再从 tenancy 推导把它加回来。
                file_profiles = {}
                with patch("oci.client.read_oci_config_profiles",
                          return_value=file_profiles), \
                        patch("web.config.ENV_FILE", env_file):
                    bot_config.reload_profiles()
                    self.assertIn("ENVONLY", bot_config.PROFILES)
                    self.assertEqual(bot_config.DEFAULT_PROFILE, "ENVONLY")
                    # env 文件里删掉 ENVONLY 再 reload，ENVONLY 消失。
                    with open(env_file, "w", encoding="utf-8") as handle:
                        handle.write("")
                    bot_config.reload_profiles()
                    self.assertNotIn("ENVONLY", bot_config.PROFILES)
        finally:
            bot_config.PROFILES.clear()
            bot_config.PROFILES.update(saved_profiles)
            bot_config.DEFAULT_PROFILE = saved_default


class H2SetCurrentProfileTestCase(unittest.TestCase):
    """H2：切换时校验磁盘最新状态 + 拒绝占位符账号。"""

    def _context_with(self, profiles):
        context = SimpleNamespace(user_data={})
        return context

    def test_switch_rejects_deleted_profile(self):
        from tgbot.services import set_current_profile
        profiles = {
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..aaa"},
        }
        context = self._context_with(profiles)
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(bot_config, "PROFILES", profiles), \
                patch.object(bot_config, "_build_profiles",
                             return_value=dict(profiles)), \
                patch("tgbot.services._profile_is_admin",
                      return_value=False):
            with self.assertRaises(ValueError):
                set_current_profile(context, "GONE")
            self.assertNotIn("profile", context.user_data)

    def test_switch_rejects_placeholder_profile(self):
        from tgbot.services import set_current_profile
        profiles = {
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id":
                            bot_config.PLACEHOLDER_COMPARTMENT_ID},
        }
        context = self._context_with(profiles)
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(bot_config, "PROFILES", profiles), \
                patch.object(bot_config, "_build_profiles",
                             return_value=dict(profiles)), \
                patch("tgbot.services._profile_is_admin",
                      return_value=False):
            with self.assertRaises(ValueError):
                set_current_profile(context, "DEFAULT")
            self.assertNotIn("profile", context.user_data)


# ================= M1：确认 nonce =================

class M1ConfirmNonceTestCase(unittest.TestCase):
    """M1：确认 nonce（目标尾码 + TTL + 单次消费）。"""

    def test_callback_carries_target_tail(self):
        self.assertEqual(
            build_confirm_callback("delgroup", 0, GROUP_ID),
            f"c:delgroup:0:{confirm_target_tail(GROUP_ID)}")
        self.assertEqual(build_confirm_callback("delgroup", 0),
                         "c:delgroup:0")

    def test_keyboard_carries_tail(self):
        from tgbot.keyboards import confirm_keyboard
        markup = confirm_keyboard("delgroup", 0, target_id=GROUP_ID)
        callbacks = [b.callback_data for row in markup.inline_keyboard
                     for b in row]
        self.assertIn(
            f"c:delgroup:0:{confirm_target_tail(GROUP_ID)}", callbacks)

    def test_validate_happy_path_and_single_use(self):
        context = SimpleNamespace(user_data={})
        register_pending_confirm(context, "delgroup", 0, GROUP_ID)
        ok, error = validate_pending_confirm(
            context, "delgroup", 0, confirm_target_tail(GROUP_ID))
        self.assertTrue(ok)
        self.assertIsNone(error)
        # 重放同一回调：记录已消费，直接拒绝。
        ok, _error = validate_pending_confirm(
            context, "delgroup", 0, confirm_target_tail(GROUP_ID))
        self.assertFalse(ok)

    def test_validate_wrong_tail_rejected(self):
        context = SimpleNamespace(user_data={})
        register_pending_confirm(context, "delgroup", 0, GROUP_ID)
        ok, error = validate_pending_confirm(
            context, "delgroup", 0, "deadbeef")
        self.assertFalse(ok)
        self.assertIn("不一致", error)

    def test_validate_missing_record_rejected(self):
        context = SimpleNamespace(user_data={})
        ok, error = validate_pending_confirm(
            context, "delgroup", 0, confirm_target_tail(GROUP_ID))
        self.assertFalse(ok)
        self.assertIn("过期", error)

    def test_validate_expired_rejected(self):
        context = SimpleNamespace(user_data={})
        register_pending_confirm(context, "delgroup", 0, GROUP_ID)
        context.user_data["pending_confirms"]["delgroup:0"][
            "created_at"] = time.time() - CONFIRM_TTL_SECONDS - 1
        ok, error = validate_pending_confirm(
            context, "delgroup", 0, confirm_target_tail(GROUP_ID))
        self.assertFalse(ok)
        self.assertIn("超时", error)


class M1HandleConfirmNonceTestCase(unittest.IsolatedAsyncioTestCase):
    """M1：handle_confirm 对已迁移的删除确认强制校验 nonce。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        self._allowed_patch = patch.object(
            bot_config, "ALLOWED_USER_IDS", {TEST_USER_ID})
        self._allowed_patch.start()
        self.addCleanup(self._allowed_patch.stop)
        self._profile_patch = patch.object(
            he, "get_current_profile", return_value="DEFAULT")
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._region_patch = patch.object(
            he, "get_current_region", return_value="ap-singapore-1")
        self._region_patch.start()
        self.addCleanup(self._region_patch.stop)

    async def test_delgroup_without_nonce_refused(self):
        update = _make_update(callback_data="c:delgroup:0")
        context = _make_context()
        context.user_data["iam_groups"] = [
            {"id": GROUP_ID, "name": "g1"}]
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context)
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("过期", _reply_text_of(update) or "")

    async def test_delgroup_wrong_tail_refused(self):
        update = _make_update(callback_data="c:delgroup:0")
        context = _make_context()
        context.user_data["iam_groups"] = [
            {"id": GROUP_ID, "name": "g1"}]
        context.user_data["bot_reauth_until"] = time.time() + 600
        register_pending_confirm(context, "delgroup", 0, GROUP_ID)
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context,
                confirm_tail="deadbeef")
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("不一致", _reply_text_of(update) or "")


# ================= M2：二次认证 =================

class M2ReauthTestCase(unittest.IsolatedAsyncioTestCase):
    """M2：L15 删除在确认后、执行前要求面板管理员密码。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        self._allowed_patch = patch.object(
            bot_config, "ALLOWED_USER_IDS", {TEST_USER_ID})
        self._allowed_patch.start()
        self.addCleanup(self._allowed_patch.stop)
        self._profile_patch = patch.object(
            he, "get_current_profile", return_value="DEFAULT")
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._region_patch = patch.object(
            he, "get_current_region", return_value="ap-singapore-1")
        self._region_patch.start()
        self.addCleanup(self._region_patch.stop)
        self._auth_patch = patch.object(
            he, "_authorize_iam", return_value=None)
        self._auth_patch.start()
        self.addCleanup(self._auth_patch.stop)
        self._cap_patch = patch.object(
            he, "_admin_capability_denied_text",
            new=AsyncMock(return_value=None))
        self._cap_patch.start()
        self.addCleanup(self._cap_patch.stop)
        self._cli_patch = patch.object(
            he, "_get_iam_cli", return_value=MagicMock())
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)
        self._tenancy_patch = patch.object(
            he, "_get_iam_tenancy_id",
            return_value="ocid1.tenancy.oc1..fake")
        self._tenancy_patch.start()
        self.addCleanup(self._tenancy_patch.stop)

    def _delgroup_context(self):
        context = _make_context()
        context.user_data["iam_groups"] = [
            {"id": GROUP_ID, "name": "g1"}]
        register_pending_confirm(context, "delgroup", 0, GROUP_ID)
        return context

    async def test_delgroup_without_reauth_prompts_password(self):
        """未二次认证时不执行，只提示输密码并记下待删除请求。"""
        update = _make_update(callback_data="c:delgroup:0")
        context = self._delgroup_context()
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context,
                confirm_tail=confirm_target_tail(GROUP_ID))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertEqual(
            context.user_data["pending_input"]["kind"], "reauth_delete")
        pending = context.user_data["pending_reauth"]
        self.assertEqual(pending["action"], "delgroup")
        self.assertIn("二次认证", _reply_text_of(update) or "")

    async def test_wrong_password_does_not_execute(self):
        """密码输错：不执行、记失败次数、仍可重试。"""
        update = _make_update(text="wrong-password")
        context = self._delgroup_context()
        context.user_data["pending_input"] = {"kind": "reauth_delete"}
        context.user_data["pending_reauth"] = {
            "action": "delgroup", "idx": "0",
            "tail": confirm_target_tail(GROUP_ID),
            "created_at": time.time(), "attempts": 0,
        }
        with patch.object(self.he, "admin_password_hash_configured",
                          return_value=True), \
                patch.object(self.he, "verify_admin_password",
                             return_value=False), \
                patch.object(self.he, "delete_group",
                             return_value=None) as mock_delete:
            await self.he.text_input_callback(update, context)
        mock_delete.assert_not_called()
        self.assertEqual(
            context.user_data["pending_reauth"]["attempts"], 1)
        self.assertEqual(
            context.user_data["pending_input"]["kind"], "reauth_delete")
        self.assertIn("不正确", _reply_text_of(update) or "")

    async def test_three_wrong_passwords_cancel(self):
        """连续输错 3 次取消本次删除。"""
        update = _make_update(text="wrong-password")
        context = self._delgroup_context()
        context.user_data["pending_input"] = {"kind": "reauth_delete"}
        context.user_data["pending_reauth"] = {
            "action": "delgroup", "idx": "0",
            "tail": confirm_target_tail(GROUP_ID),
            "created_at": time.time(), "attempts": 2,
        }
        with patch.object(self.he, "admin_password_hash_configured",
                          return_value=True), \
                patch.object(self.he, "verify_admin_password",
                             return_value=False):
            await self.he.text_input_callback(update, context)
        self.assertNotIn("pending_reauth", context.user_data)
        self.assertIn("已取消", _reply_text_of(update) or "")

    async def test_correct_password_executes_delete(self):
        """密码通过：标记 10 分钟有效并执行删除。"""
        update = _make_update(text="correct-password")
        context = self._delgroup_context()
        context.user_data["pending_input"] = {"kind": "reauth_delete"}
        context.user_data["pending_reauth"] = {
            "action": "delgroup", "idx": "0",
            "tail": confirm_target_tail(GROUP_ID),
            "created_at": time.time(), "attempts": 0,
        }
        with patch.object(self.he, "admin_password_hash_configured",
                          return_value=True), \
                patch.object(self.he, "verify_admin_password",
                             return_value=True), \
                patch.object(self.he, "delete_group",
                             return_value=None) as mock_delete:
            await self.he.text_input_callback(update, context)
        mock_delete.assert_called_once()
        self.assertNotIn("pending_reauth", context.user_data)
        self.assertIn("已删除", " ".join(_all_reply_texts(update)))

    async def test_reauth_valid_window_skips_password(self):
        """通过后 10 分钟内同类删除不再要求密码。"""
        update = _make_update(callback_data="c:delgroup:0")
        context = self._delgroup_context()
        context.user_data["bot_reauth_until"] = time.time() + 600
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context,
                confirm_tail=confirm_target_tail(GROUP_ID))
        self.assertTrue(handled)
        mock_delete.assert_called_once()

    async def test_unconfigured_hash_refuses(self):
        """面板管理员密码哈希未配置时二次认证直接拒绝，不放行。"""
        update = _make_update(text="any-password")
        context = self._delgroup_context()
        context.user_data["pending_input"] = {"kind": "reauth_delete"}
        context.user_data["pending_reauth"] = {
            "action": "delgroup", "idx": "0",
            "tail": confirm_target_tail(GROUP_ID),
            "created_at": time.time(), "attempts": 0,
        }
        with patch.object(self.he, "admin_password_hash_configured",
                          return_value=False), \
                patch.object(self.he, "delete_group",
                             return_value=None) as mock_delete:
            await self.he.text_input_callback(update, context)
        mock_delete.assert_not_called()
        self.assertIn("未配置", _reply_text_of(update) or "")


# ================= M3：待确认主机密钥落盘 =================

class M3PendingHostKeyTestCase(unittest.TestCase):
    """M3：待确认记录落盘共享（0600，带 TTL），bot 与 web 共见。"""

    def test_record_visible_after_memory_cleared(self):
        import paramiko
        import web.ssh as web_ssh
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.object(web_ssh, "DATA_DIR", tmp_path):
                key = paramiko.RSAKey.generate(1024)
                fingerprint = web_ssh._record_pending_host_key(
                    "203.0.113.10", 22, key)
                # 模拟另一个进程：内存 dict 清空后仍能从文件里看到。
                web_ssh._PENDING_HOST_KEYS.clear()
                pending = web_ssh.list_pending_host_keys()
                self.assertEqual(len(pending), 1)
                self.assertEqual(pending[0]["fingerprint"], fingerprint)
                self.assertEqual(pending[0]["host"], "203.0.113.10")
                # 文件本身 0600。
                mode = stat.S_IMODE(os.stat(
                    tmp_path / "pending_host_keys.json").st_mode)
                self.assertEqual(mode, 0o600)
                # 指纹不符取不到；指纹相符一次取走，第二次取不到。
                self.assertIsNone(web_ssh._take_pending_host_key(
                    "203.0.113.10", 22, "SHA256:doesnotmatch"))
                record = web_ssh._take_pending_host_key(
                    "203.0.113.10", 22, fingerprint)
                self.assertIsNotNone(record)
                self.assertEqual(record["fingerprint"], fingerprint)
                self.assertIsNone(web_ssh._take_pending_host_key(
                    "203.0.113.10", 22, fingerprint))

    def test_expired_record_not_listed(self):
        import paramiko
        import web.ssh as web_ssh
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.object(web_ssh, "DATA_DIR", tmp_path), \
                    patch.object(web_ssh, "PENDING_HOST_KEY_TTL_SECONDS",
                                 -1):
                key = paramiko.RSAKey.generate(1024)
                web_ssh._record_pending_host_key("203.0.113.11", 22, key)
                self.assertEqual(web_ssh.list_pending_host_keys(), [])


# ================= M4：白名单默认拒绝管理员 =================

class M4AdminProfileDefaultDenyTestCase(unittest.TestCase):
    """M4：未设 allowlist 时切管理员 profile 默认拒绝，低权可切。"""

    def test_admin_profile_denied_without_allowlist(self):
        from tgbot.services import set_current_profile
        profiles = {
            "ADMINP": {"region": "ap-singapore-1",
                       "compartment_id": "ocid1.tenancy.oc1..aaa"},
        }
        context = SimpleNamespace(user_data={})
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(bot_config, "PROFILES", profiles), \
                patch("tgbot.services._profile_admin_status",
                      return_value=("admin", "")):
            with self.assertRaises(ValueError) as ctx:
                set_current_profile(context, "ADMINP")
            self.assertIn("allowlist", str(ctx.exception))
            self.assertNotIn("profile", context.user_data)

    def test_low_priv_profile_allowed_without_allowlist(self):
        from tgbot.services import set_current_profile
        profiles = {
            "LOWP": {"region": "ap-singapore-1",
                     "compartment_id": "ocid1.tenancy.oc1..aaa"},
        }
        context = SimpleNamespace(user_data={})
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(bot_config, "PROFILES", profiles), \
                patch.object(bot_config, "_build_profiles",
                             return_value=dict(profiles)), \
                patch("tgbot.services._profile_admin_status",
                      return_value=("not_admin", "")):
            set_current_profile(context, "LOWP")
            self.assertEqual(context.user_data["profile"], "LOWP")


# ================= L1：签名密钥统一实现 =================

class L1SharedSigningKeyTestCase(unittest.TestCase):
    """L1：Web 复用 tgbot.task_store 的签名实现，不再自带一套。"""

    def test_web_reuses_task_store_sign_functions(self):
        import web.tasks as web_tasks
        from tgbot import task_store
        self.assertIs(web_tasks.sign_grab_spec,
                      task_store.sign_grab_spec)
        self.assertIs(web_tasks.verify_grab_spec,
                      task_store.verify_grab_spec)
        self.assertFalse(hasattr(web_tasks, "_grab_spec_signature"))

    def test_sign_verify_roundtrip_same_key(self):
        import web.tasks as web_tasks
        from tgbot import task_store
        from web import config as web_config
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(web_config, "DATA_DIR", tmp):
                spec = {"profile": "DEFAULT", "params": {"count": 1}}
                web_tasks.sign_grab_spec(spec)
                self.assertTrue(task_store.verify_grab_spec(spec))
                spec["params"]["count"] = 2
                self.assertFalse(task_store.verify_grab_spec(spec))

    def test_concurrent_key_generation_same_key(self):
        from tgbot import task_store
        from web import config as web_config
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(web_config, "DATA_DIR", tmp):
                results = []

                def _load():
                    results.append(task_store._load_signing_key())

                threads = [threading.Thread(target=_load)
                           for _ in range(4)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                self.assertEqual(len(results), 4)
                self.assertEqual(len(set(results)), 1)
                key_path = os.path.join(tmp, ".grab_spec_key")
                self.assertEqual(
                    stat.S_IMODE(os.stat(key_path).st_mode), 0o600)


# ================= L2：默认路径跟 DATA_DIR =================

class L2DefaultPathsTestCase(unittest.TestCase):
    """L2：受保护名单与角色表默认路径优先取 web.config.DATA_DIR。"""

    def test_paths_follow_web_data_dir(self):
        from oci import iam_roles, protected_admins
        from web import config as web_config
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(web_config, "DATA_DIR", tmp), \
                    patch.dict(os.environ, {}, clear=True):
                os.environ.pop("MBOT_PROTECTED_ADMINS_FILE", None)
                os.environ.pop("MBOT_IAM_ROLES_FILE", None)
                self.assertEqual(
                    protected_admins.default_protected_admins_path(),
                    os.path.join(tmp, "protected_admins.json"))
                self.assertEqual(
                    iam_roles.default_iam_roles_path(),
                    os.path.join(tmp, "iam_roles.json"))

    def test_env_override_still_wins(self):
        from oci import iam_roles, protected_admins
        with tempfile.TemporaryDirectory() as tmp:
            custom = os.path.join(tmp, "custom.json")
            with patch.dict(os.environ, {
                    "MBOT_PROTECTED_ADMINS_FILE": custom,
                    "MBOT_IAM_ROLES_FILE": custom}):
                self.assertEqual(
                    protected_admins.default_protected_admins_path(),
                    custom)
                self.assertEqual(
                    iam_roles.default_iam_roles_path(), custom)


# ================= L3：PBKDF2 注释 =================

class L3Pbkdf2CommentTestCase(unittest.TestCase):
    """L3：handlers_menu.py 的 PBKDF2 注释写 600000 次，与实现一致。"""

    def test_comment_says_600000(self):
        import inspect
        import tgbot.handlers_menu as handlers_menu
        source = inspect.getsource(handlers_menu.reset_admin_password)
        self.assertIn("600000", source)
        self.assertNotIn("100000", source)


# ================= L4：Bot 演示模式 =================

class L4DemoModeTestCase(unittest.TestCase):
    """L4：演示模式下 Bot 危险写操作直接拒绝。"""

    def test_demo_write_blocked(self):
        with patch.object(bot_config, "DEMO_MODE", True):
            self.assertIsNotNone(
                bot_config.demo_write_blocked("terminate"))
            self.assertIsNotNone(
                bot_config.demo_write_blocked("delgroup"))
            self.assertIsNotNone(
                bot_config.demo_write_blocked("deluser"))
        with patch.object(bot_config, "DEMO_MODE", False):
            self.assertIsNone(bot_config.demo_write_blocked("terminate"))


class L4DemoModeAsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """L4：演示模式下 handle_confirm 与开机确认均拒绝执行。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        self._allowed_patch = patch.object(
            bot_config, "ALLOWED_USER_IDS", {TEST_USER_ID})
        self._allowed_patch.start()
        self.addCleanup(self._allowed_patch.stop)
        self._demo_patch = patch.object(bot_config, "DEMO_MODE", True)
        self._demo_patch.start()
        self.addCleanup(self._demo_patch.stop)

    async def test_handle_confirm_delgroup_blocked_in_demo(self):
        update = _make_update(callback_data="c:delgroup:0")
        context = _make_context()
        context.user_data["iam_groups"] = [
            {"id": GROUP_ID, "name": "g1"}]
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context)
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        self.assertIn("演示模式", _reply_text_of(update) or "")

    async def test_boot_go_blocked_in_demo(self):
        update = _make_update(callback_data="b:go")
        context = _make_context()
        context.user_data["pending_boot"] = {
            "display_name": "AMD_2026-11-30", "shape": "VM.Standard.A1.Flex"}
        with patch.object(self.he, "TASKS") as mock_tasks:
            await self.he.boot_go_callback(update, context)
        mock_tasks.register.assert_not_called()
        self.assertIn("演示模式", _reply_text_of(update) or "")


if __name__ == "__main__":
    unittest.main()
