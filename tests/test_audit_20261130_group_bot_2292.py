#!/usr/bin/env python3
"""v2.29.2 Telegram 机器人组修补回归测试（2026-01-07 审计，Bot 组）。

覆盖：
- H-1：Web 删账号后 Bot 侧已选账号拒绝操作（get_cli / _get_iam_cli /
  确认入口按磁盘重算校验并清缓存），账号菜单打开前刷新、已删账号
  不再列出。
- H1：删锁 Bot 侧接线——删用户 / 删组 / 删 Policy / 移出组在
  run_sync 线程池任务里持锁（不阻塞事件循环）；两个并发删除只有
  一个能执行。
- M-1：门 4 消费时取回完整 target_id，执行分支按完整值再对一次；
  列表漂移后执行拒绝，正常流程通过。
- M-2：terminate / delvol / delpubip / delbucket / batchterminate /
  delbb / delbbsel / delibbsel 迁入 nonce（过期拒绝、重放拒绝、
  列表漂移拒绝）；其余未迁移的仍在 UNMIGRATED_CONFIRM_ACTIONS。
- M-3：docs/bot-security-boundaries.md 存在并写明 /command 演示
  边界；三处引用指向该文档；/command 不加 DEMO_MODE 拒绝。
- L-1：名单/角色表读失败时 _profile_admin_status 返回 unknown，
  set_current_profile 拒绝切换并明说原因（fail-closed）。
- L-2：接受现状——文档注明三类删除共用 10 分钟二次认证标志。
- L-3：text_input_callback 加 @require_allowed，非白名单用户拒绝。
- L-4：web.ssh 导不进来时的兜底写盘走同一文件锁 + 读时过期过滤。
- L-5：web/ssh.py 兜底 DATA_DIR 与 web/config.py 默认一致。
- L4 遗留：Bot 启动时调一次 validate_effective_oci_proxy，
  非法代理记 error 并拒绝使用，不阻塞启动。

运行：python3 -m unittest tests.test_audit_20261130_group_bot_2292 -v
"""

import asyncio
import inspect
import json
import os
import subprocess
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
    NONCE_REQUIRED_ACTIONS,
    UNMIGRATED_CONFIRM_ACTIONS,
    build_confirm_callback,
    confirm_target_tail,
    register_pending_confirm,
    validate_pending_confirm,
    validate_pending_confirm_with_target,
)

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321
GROUP_A = "ocid1.group.oc1..testgroupA01"
GROUP_B = "ocid1.group.oc1..testgroupB02"
POLICY_ID = "ocid1.policy.oc1..testpolicy01"
USER_A = "ocid1.user.oc1..testuserA0001"
USER_B = "ocid1.user.oc1..testuserB0002"
INST_A = "ocid1.instance.oc1..testinstA01"
INST_B = "ocid1.instance.oc1..testinstB02"
VOL_ID = "ocid1.bootvolume.oc1..testvol0001"
BACKUP_ID = "ocid1.bootvolumebackup.oc1..testbb00001"
FAKE_ADMIN_OCID = "ocid1.user.oc1..fakeadmin01"

# import 时的类 / 函数对象快照（L-6 回归哨兵用）：本文件 v2.29.2
# 版曾用 importlib.reload 在进程内重载共享模块（L-4 重载
# tgbot.handlers_client、L-5 重载 web.ssh）——reload 会新建类对象，
# 导致其他模块 `from ... import` 拿到的旧类失效，全量因此挂了
# 23 个测试（test_tgbot_client_tools 19 个、网关密钥 2 个、
# loopback 2 个；reload 后再重载也恢复不了旧对象，只能不再
# 在进程内 reload）。快照在模块 import 时（任何测试运行前）取，
# 此后任何测试都不应让这些身份变化；L-6 哨兵测的就是这一点。
import tgbot.handlers_client as _hc_for_snapshot  # noqa: E402
import web.ssh as _web_ssh_for_snapshot  # noqa: E402

_HC_REMOTE_COMMAND_ERROR_AT_IMPORT = _hc_for_snapshot.RemoteCommandError
_HC_HANDLE_MEMBALLOON_AT_IMPORT = _hc_for_snapshot.handle_memballoon
_WEB_SSH_UNKNOWN_KEY_ERROR_AT_IMPORT = (
    _web_ssh_for_snapshot.UnknownHostKeyError)
_WEB_SSH_CONFIRMING_POLICY_AT_IMPORT = (
    _web_ssh_for_snapshot.ConfirmingHostKeyPolicy)


def _make_update(callback_data=None, text=None, user_id=TEST_USER_ID):
    update = MagicMock()
    update.effective_user.id = user_id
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


def _patch_allowlist(testcase):
    p = patch.object(bot_config, "ALLOWED_USER_IDS", {TEST_USER_ID})
    p.start()
    testcase.addCleanup(p.stop)


# ================= H-1：已删账号拒绝操作 =================

class H1DeletedProfileTestCase(unittest.TestCase):
    """H-1：当前 profile 已被 Web 删掉时，Bot 侧拒绝操作并清缓存。"""

    def setUp(self):
        # validate_current_profile 内部调 reload_profiles()，会改全局
        # PROFILES / DEFAULT_PROFILE / _OCI_CLIENTS；每个用例结束
        # 后恢复，避免污染同进程里的其他测试。
        self._profiles_snapshot = dict(bot_config.PROFILES)
        self._default_snapshot = bot_config.DEFAULT_PROFILE
        self._clients_snapshot = dict(bot_config._OCI_CLIENTS)
        self.addCleanup(self._restore_globals)

    def _restore_globals(self):
        bot_config.PROFILES.clear()
        bot_config.PROFILES.update(self._profiles_snapshot)
        bot_config.DEFAULT_PROFILE = self._default_snapshot
        bot_config._OCI_CLIENTS.clear()
        bot_config._OCI_CLIENTS.update(self._clients_snapshot)

    def _fresh_without(self, profile):
        return {"SG1": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..fake-sg1"}}

    def test_validate_current_profile_deleted(self):
        from tgbot import services
        context = SimpleNamespace(user_data={"profile": "DEFAULT",
                                             "region": "ap-singapore-1"})
        bot_config._OCI_CLIENTS[("DEFAULT", "ap-singapore-1")] = MagicMock()
        self.addCleanup(bot_config._OCI_CLIENTS.clear)
        with patch.object(bot_config, "_build_profiles",
                          side_effect=[self._fresh_without("DEFAULT"),
                                       self._fresh_without("DEFAULT")]):
            error = services.validate_current_profile(context)
        self.assertIsNotNone(error)
        self.assertIn("已被删除", error)
        self.assertNotIn("profile", context.user_data)
        self.assertNotIn(("DEFAULT", "ap-singapore-1"),
                         bot_config._OCI_CLIENTS)

    def test_validate_current_profile_ok(self):
        from tgbot import services
        context = SimpleNamespace(user_data={"profile": "SG1"})
        with patch.object(
                bot_config, "_build_profiles",
                return_value=self._fresh_without("SG1")):
            self.assertIsNone(services.validate_current_profile(context))
        self.assertEqual(context.user_data["profile"], "SG1")

    def test_validate_rebuild_failure_does_not_block(self):
        from tgbot import services
        context = SimpleNamespace(user_data={"profile": "SG1"})
        with patch.object(bot_config, "_build_profiles",
                          side_effect=OSError("disk hiccup")):
            self.assertIsNone(services.validate_current_profile(context))

    def test_get_cli_refuses_deleted_profile(self):
        from tgbot import services
        context = SimpleNamespace(user_data={"profile": "DEFAULT"})
        with patch.object(bot_config, "_build_profiles",
                          side_effect=[self._fresh_without("DEFAULT"),
                                       self._fresh_without("DEFAULT")]):
            with self.assertRaises(ValueError) as cm:
                services.get_cli(context)
        self.assertIn("已被删除", str(cm.exception))

    def test_reload_profiles_drops_deleted_account(self):
        """账号菜单刷新：reload 后已删账号不再出现在 PROFILES 里。"""
        original = dict(bot_config.PROFILES)
        original_default = bot_config.DEFAULT_PROFILE
        self.addCleanup(lambda: (
            bot_config.PROFILES.clear(),
            bot_config.PROFILES.update(original),
            setattr(bot_config, "DEFAULT_PROFILE", original_default)))
        bot_config.PROFILES.clear()
        bot_config.PROFILES.update({
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..fake"},
            "SG1": {"region": "ap-singapore-1",
                    "compartment_id": "ocid1.tenancy.oc1..fake-sg1"},
        })
        with patch.object(
                bot_config, "_build_profiles",
                return_value={"SG1": {"region": "ap-singapore-1",
                                      "compartment_id":
                                      "ocid1.tenancy.oc1..fake-sg1"}}):
            bot_config.reload_profiles()
        self.assertNotIn("DEFAULT", bot_config.PROFILES)
        self.assertIn("SG1", bot_config.PROFILES)


# ================= H1：删锁 Bot 侧接线 =================

class H1DeleteLockTestCase(unittest.IsolatedAsyncioTestCase):
    """H1：删锁在 run_sync 线程池任务里持锁；并发删除只一个成功。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from web import config as web_config
        self._data_patch = patch.object(web_config, "DATA_DIR", self._tmp.name)
        self._data_patch.start()
        self.addCleanup(self._data_patch.stop)

    def test_locked_delete_user_happy_path(self):
        user = {"id": USER_A, "name": "alice"}
        with patch.object(self.he, "list_users",
                          return_value=[dict(user)]), \
                patch.object(self.he, "is_last_admin",
                             return_value=False), \
                patch.object(self.he, "_is_protected_target",
                             return_value=False), \
                patch.object(self.he, "delete_user",
                             return_value=None) as mock_delete:
            error, deleted = self.he._locked_delete_user(
                MagicMock(), "ocid1.tenancy.oc1..fake", user, False,
                "新加坡", "ocid1.user.oc1..caller")
        self.assertIsNone(error)
        self.assertTrue(deleted)
        mock_delete.assert_called_once()
        self.assertEqual(mock_delete.call_args[0][1], USER_A)

    def test_locked_delete_user_precheck_inside_lock(self):
        """锁内重查不通过时不删（目标已被删）。"""
        user = {"id": USER_A, "name": "alice"}
        with patch.object(self.he, "list_users", return_value=[]), \
                patch.object(self.he, "delete_user",
                             return_value=None) as mock_delete:
            error, deleted = self.he._locked_delete_user(
                MagicMock(), "ocid1.tenancy.oc1..fake", user, False,
                "新加坡", "ocid1.user.oc1..caller")
        self.assertFalse(deleted)
        self.assertIn("已不存在", error)
        mock_delete.assert_not_called()

    def test_concurrent_locked_delete_user_only_one_succeeds(self):
        """两个并发删同一个最后管理员：只有一个能删（锁内重查串行）。"""
        user = {"id": USER_A, "name": "alice"}
        calls = {"list": 0}
        list_lock = threading.Lock()
        deleted_ids = []
        delete_lock = threading.Lock()

        def fake_list_users(_cli, _tenancy):
            with list_lock:
                calls["list"] += 1
                # 第一次重查看到目标还在；之后目标已被删。
                return [dict(user)] if calls["list"] == 1 else []

        def fake_delete_user(_cli, user_id, **_kwargs):
            with delete_lock:
                deleted_ids.append(user_id)
            time.sleep(0.2)

        results = []
        errors = []

        def run_one():
            try:
                results.append(self.he._locked_delete_user(
                    MagicMock(), "ocid1.tenancy.oc1..fake", user,
                    False, "新加坡", "ocid1.user.oc1..caller"))
            except Exception as exc:  # noqa: BLE001 - 记下来再断言
                errors.append(exc)

        with patch.object(self.he, "list_users",
                          side_effect=fake_list_users), \
                patch.object(self.he, "is_last_admin",
                             return_value=False), \
                patch.object(self.he, "_is_protected_target",
                             return_value=False), \
                patch.object(self.he, "delete_user",
                             side_effect=fake_delete_user):
            threads = [threading.Thread(target=run_one) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(deleted_ids), 1)
        self.assertEqual(sum(1 for _e, d in results if d), 1)

    def test_concurrent_locked_delete_group_serialized(self):
        """两个并发删组：锁内临界区不重叠（delete_group 内最大并发 1）。"""
        concurrent = {"current": 0, "max": 0}
        guard = threading.Lock()

        def fake_delete_group(_cli, _tenancy, _group_id, **_kwargs):
            with guard:
                concurrent["current"] += 1
                concurrent["max"] = max(concurrent["max"],
                                        concurrent["current"])
            time.sleep(0.15)
            with guard:
                concurrent["current"] -= 1

        results = []

        def run_one():
            self.he._locked_delete_group(
                MagicMock(), "ocid1.tenancy.oc1..fake", GROUP_A,
                "ocid1.user.oc1..caller")
            results.append(True)

        with patch.object(self.he, "delete_group",
                          side_effect=fake_delete_group):
            threads = [threading.Thread(target=run_one) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
        self.assertEqual(len(results), 2)
        self.assertEqual(concurrent["max"], 1)

    async def test_handle_confirm_deluser_uses_locked_delete(self):
        """handle_confirm(deluser) 走 _locked_delete_user，成功只删一次。"""
        _patch_allowlist(self)
        context = _make_context()
        context.user_data["iam_users"] = [
            {"id": USER_A, "name": "alice"},
            {"id": USER_B, "name": "bob"},
        ]
        register_pending_confirm(context, "deluser", "1", USER_B, "bob")
        update = _make_update(
            callback_data="c:deluser:1:" + confirm_target_tail(USER_B))
        with patch.object(self.he, "validate_current_profile",
                          return_value=None), \
                patch.object(self.he, "_authorize_iam",
                             return_value=None), \
                patch.object(self.he, "_is_protected_target",
                             return_value=False), \
                patch.object(self.he, "_fresh_delete_precheck",
                             new=AsyncMock(return_value=None)), \
                patch.object(self.he, "list_users",
                             return_value=[{"id": USER_B, "name": "bob"}]), \
                patch.object(self.he, "is_last_admin",
                             return_value=False), \
                patch.object(self.he, "_is_current_api_user",
                             return_value=False), \
                patch.object(self.he, "delete_user",
                             return_value=None) as mock_delete, \
                patch.object(self.he, "_reply",
                             new=AsyncMock(return_value=None)) as mock_reply:
            handled = await self.he.handle_confirm(
                "deluser", "1", update, context,
                confirm_tail=confirm_target_tail(USER_B))
        self.assertTrue(handled)
        mock_delete.assert_called_once()
        self.assertEqual(mock_delete.call_args[0][1], USER_B)


# ================= M-1：执行分支再对一次完整目标 =================

class M1TargetRecheckTestCase(unittest.TestCase):
    """M-1：门 4 消费时取回完整 target_id；执行分支按完整值比对。"""

    def test_with_target_returns_target_id(self):
        context = SimpleNamespace(user_data={})
        register_pending_confirm(context, "delgroup", 0, GROUP_A)
        ok, error, target = validate_pending_confirm_with_target(
            context, "delgroup", 0, confirm_target_tail(GROUP_A))
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(target, GROUP_A)
        # 单次消费：重放拒绝。
        ok, _error, target = validate_pending_confirm_with_target(
            context, "delgroup", 0, confirm_target_tail(GROUP_A))
        self.assertFalse(ok)
        self.assertIsNone(target)

    def test_old_wrapper_still_two_tuple(self):
        """旧 validate_pending_confirm 保持 (ok, error) 两元组。"""
        context = SimpleNamespace(user_data={})
        register_pending_confirm(context, "delgroup", 0, GROUP_A)
        result = validate_pending_confirm(
            context, "delgroup", 0, confirm_target_tail(GROUP_A))
        self.assertEqual(len(result), 2)
        self.assertTrue(result[0])


class M1HandleConfirmDriftTestCase(unittest.IsolatedAsyncioTestCase):
    """M-1：列表漂移后执行拒绝；正常流程通过。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        _patch_allowlist(self)
        self._profile_patch = patch.object(
            he, "validate_current_profile", return_value=None)
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._reply_patch = patch.object(
            he, "_reply", new=AsyncMock(return_value=None))
        self._reply_patch.start()
        self.addCleanup(self._reply_patch.stop)

    def _delgroup_context(self, group_id):
        context = _make_context()
        context.user_data["iam_groups"] = [
            {"id": group_id, "name": "g1"}]
        context.user_data["bot_reauth_until"] = time.time() + 600
        register_pending_confirm(context, "delgroup", 0, GROUP_A, "g1")
        return context

    async def test_delgroup_drift_rejected(self):
        """确认时是 GROUP_A，执行时 idx 0 已指向 GROUP_B → 拒绝。"""
        context = self._delgroup_context(GROUP_B)
        update = _make_update(
            callback_data="c:delgroup:0:" + confirm_target_tail(GROUP_A))
        with patch.object(self.he, "delete_group",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context,
                confirm_tail=confirm_target_tail(GROUP_A))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        # _reply(update, context, text)：文本是第 3 个位置参数。
        texts = [c.args[2] for c in self.he._reply.await_args_list
                 if len(c.args) > 2]
        self.assertTrue(any("不一致" in t for t in texts))

    async def test_delgroup_normal_passes(self):
        context = self._delgroup_context(GROUP_A)
        update = _make_update(
            callback_data="c:delgroup:0:" + confirm_target_tail(GROUP_A))
        with patch.object(self.he, "_authorize_iam",
                          return_value=None), \
                patch.object(self.he, "_admin_capability_denied_text",
                             new=AsyncMock(return_value=None)), \
                patch.object(self.he, "delete_group",
                             return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delgroup", "0", update, context,
                confirm_tail=confirm_target_tail(GROUP_A))
        self.assertTrue(handled)
        mock_delete.assert_called_once()

    async def test_deluser_drift_rejected(self):
        """确认时是 USER_A，执行时 idx 0 已指向 USER_B → 拒绝删除。"""
        context = _make_context()
        context.user_data["iam_users"] = [
            {"id": USER_B, "name": "bob"}]
        register_pending_confirm(context, "deluser", "0", USER_A, "alice")
        update = _make_update(
            callback_data="c:deluser:0:" + confirm_target_tail(USER_A))
        with patch.object(self.he, "_fresh_delete_precheck",
                          new=AsyncMock(return_value=None)), \
                patch.object(self.he, "delete_user",
                             return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "deluser", "0", update, context,
                confirm_tail=confirm_target_tail(USER_A))
        self.assertTrue(handled)
        mock_delete.assert_not_called()
        # _reply(update, context, text)：文本是第 3 个位置参数。
        texts = [c.args[2] for c in self.he._reply.await_args_list
                 if len(c.args) > 2]
        self.assertTrue(any("不一致" in t for t in texts))


# ================= M-2：高风险确认点迁入 nonce =================

class M2NonceMigrationTestCase(unittest.TestCase):
    """M-2：已迁的 action 在 NONCE_REQUIRED 里，其余仍在未迁移表里。"""

    def test_migrated_actions_required(self):
        for action in ("terminate", "delvol", "delpubip", "delbucket",
                       "batchterminate", "delbb", "delbbsel", "delibbsel"):
            self.assertIn(action, NONCE_REQUIRED_ACTIONS)
            self.assertNotIn(action, UNMIGRATED_CONFIRM_ACTIONS)

    def test_still_unmigrated_listed(self):
        for action in ("start", "stop", "restart", "changeip", "resize",
                       "reinstall", "delipv6", "delobj", "delplan",
                       "delmfa", "createapikey", "resetpwd", "restartbot",
                       "upgrade"):
            self.assertIn(action, UNMIGRATED_CONFIRM_ACTIONS)
            self.assertNotIn(action, NONCE_REQUIRED_ACTIONS)


class M2TerminateTestCase(unittest.IsolatedAsyncioTestCase):
    """M-2 terminate：发起登记 + 按钮带尾码；过期/重放/漂移拒绝。"""

    def setUp(self):
        import tgbot.handlers as h
        self.h = h
        _patch_allowlist(self)
        self._profile_patch = patch.object(
            h, "validate_current_profile", return_value=None)
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._edit_patch = patch(
            "tgbot.menu_tracker.safe_edit", new=AsyncMock())
        self._edit_patch.start()
        self.addCleanup(self._edit_patch.stop)

    def _context(self, inst_id=INST_A):
        context = _make_context()
        context.user_data["instances"] = [
            {"id": inst_id, "display-name": "vm-a"}]
        return context

    async def test_initiation_registers_nonce_and_tail(self):
        update = _make_update(callback_data="i:terminate:0")
        context = self._context()
        with patch.object(self.h, "resolve_instance",
                          return_value={"id": INST_A,
                                        "display-name": "vm-a"}):
            await self.h.instance_action_callback(update, context)
        record = context.user_data["pending_confirms"]["terminate:0"]
        self.assertEqual(record["target_id"], INST_A)
        from tgbot.menu_tracker import safe_edit
        _args, kwargs = safe_edit.await_args_list[-1]
        markup = kwargs.get("reply_markup")
        callbacks = [b.callback_data for row in markup.inline_keyboard
                     for b in row]
        self.assertIn(
            f"c:terminate:0:{confirm_target_tail(INST_A)}", callbacks)

    async def _run_confirm(self, context, tail):
        update = _make_update(
            callback_data=f"c:terminate:0:{tail}" if tail else "c:terminate:0")
        with patch.object(self.h, "terminate_instance",
                          return_value=None) as mock_term, \
                patch.object(self.h, "clear_instance_list_cache"), \
                patch.object(self.h, "clear_instance_detail_cache"), \
                patch.object(self.h, "delete_cpu_model"), \
                patch.object(self.h, "delete_credential"), \
                patch.object(self.h, "get_cli", return_value=MagicMock()):
            await self.h.confirm_callback(update, context)
        return mock_term

    async def test_execute_happy_path(self):
        context = self._context()
        register_pending_confirm(context, "terminate", "0", INST_A, "vm-a")
        mock_term = await self._run_confirm(
            context, confirm_target_tail(INST_A))
        mock_term.assert_called_once()

    async def test_execute_replay_rejected(self):
        context = self._context()
        register_pending_confirm(context, "terminate", "0", INST_A, "vm-a")
        tail = confirm_target_tail(INST_A)
        mock_term = await self._run_confirm(context, tail)
        mock_term.assert_called_once()
        mock_term2 = await self._run_confirm(context, tail)
        mock_term2.assert_not_called()

    async def test_execute_expired_rejected(self):
        context = self._context()
        register_pending_confirm(context, "terminate", "0", INST_A, "vm-a")
        context.user_data["pending_confirms"]["terminate:0"][
            "created_at"] = time.time() - CONFIRM_TTL_SECONDS - 1
        mock_term = await self._run_confirm(
            context, confirm_target_tail(INST_A))
        mock_term.assert_not_called()

    async def test_execute_drift_rejected(self):
        """确认时是 INST_A，执行时 idx 0 已指向 INST_B → 拒绝。"""
        context = self._context(inst_id=INST_B)
        register_pending_confirm(context, "terminate", "0", INST_A, "vm-a")
        mock_term = await self._run_confirm(
            context, confirm_target_tail(INST_A))
        mock_term.assert_not_called()

    async def test_execute_without_nonce_rejected(self):
        """旧格式回调（无记录、无尾码）直接拒绝，不再按旧行为放行。"""
        context = self._context()
        mock_term = await self._run_confirm(context, None)
        mock_term.assert_not_called()


class M2OtherActionsTestCase(unittest.IsolatedAsyncioTestCase):
    """M-2 其余已迁 action：发起登记 + 执行时过期/重放/漂移拒绝。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        _patch_allowlist(self)
        self._profile_patch = patch.object(
            he, "validate_current_profile", return_value=None)
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)
        self._reply_patch = patch.object(
            he, "_reply", new=AsyncMock(return_value=None))
        self._reply_patch.start()
        self.addCleanup(self._reply_patch.stop)

    async def test_delvol_initiation_registers(self):
        context = _make_context()
        context.user_data["volumes"] = [
            {"id": VOL_ID, "display-name": "disk-a",
             "lifecycle-state": "AVAILABLE", "size-in-gbs": 50}]
        update = _make_update(callback_data="v:delete:0")
        await self.he.volume_delete_callback(update, context)
        record = context.user_data["pending_confirms"]["delvol:0"]
        self.assertEqual(record["target_id"], VOL_ID)
        _args, kwargs = self.he._reply.await_args_list[-1]
        markup = kwargs.get("reply_markup")
        callbacks = [b.callback_data for row in markup.inline_keyboard
                     for b in row]
        self.assertIn(f"c:delvol:0:{confirm_target_tail(VOL_ID)}",
                      callbacks)

    async def test_delvol_drift_rejected(self):
        context = _make_context()
        context.user_data["volumes"] = [
            {"id": "ocid1.bootvolume.oc1..othervol01",
             "display-name": "disk-b"}]
        register_pending_confirm(context, "delvol", "0", VOL_ID, "disk-a")
        update = _make_update(
            callback_data="c:delvol:0:" + confirm_target_tail(VOL_ID))
        with patch.object(self.he, "delete_boot_volume",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delvol", "0", update, context,
                confirm_tail=confirm_target_tail(VOL_ID))
        self.assertTrue(handled)
        mock_delete.assert_not_called()

    async def test_delbb_expired_rejected(self):
        context = _make_context()
        context.user_data["boot_backups"] = [
            {"id": BACKUP_ID, "display-name": "bb-a"}]
        register_pending_confirm(context, "delbb", "0", BACKUP_ID, "bb-a")
        context.user_data["pending_confirms"]["delbb:0"][
            "created_at"] = time.time() - CONFIRM_TTL_SECONDS - 1
        update = _make_update(
            callback_data="c:delbb:0:" + confirm_target_tail(BACKUP_ID))
        with patch.object(self.he, "delete_boot_volume_backup",
                          return_value=None) as mock_delete:
            handled = await self.he.handle_confirm(
                "delbb", "0", update, context,
                confirm_tail=confirm_target_tail(BACKUP_ID))
        self.assertTrue(handled)
        mock_delete.assert_not_called()

    async def test_delpubip_replay_rejected(self):
        context = _make_context()
        context.user_data["ip_reserved"] = [
            {"id": "ocid1.publicip.oc1..testip0001", "ip": "203.0.113.4"}]
        register_pending_confirm(
            context, "delpubip", 0, "ocid1.publicip.oc1..testip0001",
            "203.0.113.4")
        tail = confirm_target_tail("ocid1.publicip.oc1..testip0001")
        update = _make_update(callback_data=f"c:delpubip:0:{tail}")
        with patch.object(self.he, "delete_public_ip",
                          return_value=None) as mock_delete, \
                patch.object(self.he, "get_cli", return_value=MagicMock()):
            handled = await self.he.handle_confirm(
                "delpubip", 0, update, context, confirm_tail=tail)
            self.assertTrue(handled)
            mock_delete.assert_called_once()
            handled2 = await self.he.handle_confirm(
                "delpubip", 0, update, context, confirm_tail=tail)
            self.assertTrue(handled2)
            mock_delete.assert_called_once()

    async def test_batchterminate_drift_rejected(self):
        context = _make_context()
        context.user_data["instances"] = [
            {"id": INST_A, "display-name": "vm-a"},
            {"id": INST_B, "display-name": "vm-b"},
        ]
        context.user_data["batch_selected"] = {0, 1}
        # 发起时选中两台；执行前选中集合被改成只剩 INST_B。
        register_pending_confirm(
            context, "batchterminate", 0,
            ",".join(sorted([INST_A, INST_B])), "2 台实例")
        context.user_data["batch_selected"] = {1}
        update = _make_update(callback_data="c:batchterminate:0")
        tail = confirm_target_tail(",".join(sorted([INST_A, INST_B])))
        with patch.object(self.he, "batch_terminate",
                          return_value={"succeeded": [],
                                        "failed": []}) as mock_batch:
            handled = await self.he.handle_confirm(
                "batchterminate", 0, update, context, confirm_tail=tail)
        self.assertTrue(handled)
        mock_batch.assert_not_called()

    async def test_delbucket_initiation_registers(self):
        context = _make_context()
        context.user_data["os_buckets"] = [{"name": "bucket-a"}]
        update = _make_update(callback_data="os:delbucket:0")
        await self.he.objectstorage_callback(update, context)
        record = context.user_data["pending_confirms"]["delbucket:0"]
        self.assertEqual(record["target_id"], "bucket-a")


# ================= M-3：边界文档 =================

class M3BoundaryDocTestCase(unittest.TestCase):
    """M-3：边界文档存在、写明 /command 演示边界；三处引用有效。"""

    @property
    def _doc(self):
        root = Path(__file__).resolve().parent.parent
        return (root / "docs" / "bot-security-boundaries.md").read_text(
            encoding="utf-8")

    def test_doc_exists_and_states_command_boundary(self):
        text = self._doc
        self.assertIn("演示模式白名单用户仍可经 /command 拿到", text)
        self.assertIn("已保存主机", text)
        self.assertIn("root shell", text)
        self.assertIn("演示部署不得把白名单给不可信用户", text)

    def test_three_references_point_to_doc(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("tgbot/config.py", "tgbot/services.py",
                    "CHANGELOG.md"):
            content = (root / rel).read_text(encoding="utf-8")
            self.assertIn("docs/bot-security-boundaries.md", content,
                          f"{rel} 未引用边界文档")

    def test_command_entries_have_no_demo_rejection(self):
        """不给 /command 加 DEMO_MODE 拒绝（产品决策未定）：三处入口
        均无 DEMO 检查。"""
        import tgbot.handlers_client as hc
        for fn in (hc.command_command, hc.command_host_callback,
                   hc._handle_command_text):
            source = inspect.getsource(fn)
            self.assertNotIn("DEMO_MODE", source)
            self.assertNotIn("demo_write_blocked", source)


# ================= L-1：名单/角色表读失败 fail-closed =================

class L1AdminStatusTestCase(unittest.TestCase):
    """L-1：读失败时无法定性，set_current_profile 拒绝切换并明说原因。"""

    def setUp(self):
        from tgbot import services
        self.services = services
        self._profiles = {
            "DEFAULT": {"region": "ap-singapore-1",
                        "compartment_id": "ocid1.tenancy.oc1..fake"},
        }
        self._dict_patch = patch.dict(bot_config.PROFILES,
                                      self._profiles, clear=True)
        self._dict_patch.start()
        self.addCleanup(self._dict_patch.stop)
        self._build_patch = patch.object(
            bot_config, "_build_profiles", return_value=dict(self._profiles))
        self._build_patch.start()
        self.addCleanup(self._build_patch.stop)
        self._allow_patch = patch(
            "oci.iam_profile_binding.parse_profile_allowlist",
            return_value=None)
        self._allow_patch.start()
        self.addCleanup(self._allow_patch.stop)

    def test_protected_list_failure_is_unknown(self):
        with patch("oci.iam.get_profile_user_id",
                   return_value=FAKE_ADMIN_OCID), \
                patch("oci.protected_admins.is_protected_admin",
                      side_effect=OSError("corrupt")):
            status, reason = self.services._profile_admin_status("DEFAULT")
        self.assertEqual(status, "unknown")
        self.assertIn("受保护名单", reason)

    def test_roles_table_failure_is_unknown(self):
        with patch("oci.iam.get_profile_user_id",
                   return_value=FAKE_ADMIN_OCID), \
                patch("oci.protected_admins.is_protected_admin",
                      return_value=False), \
                patch("oci.iam_roles.load_roles",
                      side_effect=OSError("corrupt")):
            status, reason = self.services._profile_admin_status("DEFAULT")
        self.assertEqual(status, "unknown")
        self.assertIn("角色表", reason)

    def test_set_current_profile_refuses_when_unknown(self):
        context = SimpleNamespace(user_data={})
        with patch("oci.iam.get_profile_user_id",
                   return_value=FAKE_ADMIN_OCID), \
                patch("oci.protected_admins.is_protected_admin",
                      side_effect=OSError("corrupt")):
            with self.assertRaises(ValueError) as cm:
                self.services.set_current_profile(context, "DEFAULT")
        self.assertIn("无法判定是否为管理员", str(cm.exception))
        self.assertNotIn("profile", context.user_data)

    def test_low_priv_still_switches(self):
        context = SimpleNamespace(user_data={})
        with patch("oci.iam.get_profile_user_id",
                   return_value=FAKE_ADMIN_OCID), \
                patch("oci.protected_admins.is_protected_admin",
                      return_value=False), \
                patch("oci.iam_roles.load_roles", return_value={}):
            self.services.set_current_profile(context, "DEFAULT")
        self.assertEqual(context.user_data["profile"], "DEFAULT")

    def test_admin_still_refused(self):
        context = SimpleNamespace(user_data={})
        with patch("oci.iam.get_profile_user_id",
                   return_value=FAKE_ADMIN_OCID), \
                patch("oci.protected_admins.is_protected_admin",
                      return_value=True):
            with self.assertRaises(ValueError) as cm:
                self.services.set_current_profile(context, "DEFAULT")
        self.assertIn("管理员账号", str(cm.exception))


# ================= L-2：接受现状（文档注明） =================

class L2ReauthScopeTestCase(unittest.TestCase):
    """L-2：不改代码；边界文档注明三类删除共用 10 分钟二次认证标志。"""

    def test_doc_records_accepted_status_quo(self):
        root = Path(__file__).resolve().parent.parent
        text = (root / "docs" / "bot-security-boundaries.md").read_text(
            encoding="utf-8")
        self.assertIn("L-2", text)
        self.assertIn("接受现状", text)
        self.assertIn("同类删除", text)


# ================= L-3：text_input_callback 白名单 =================

class L3TextInputAllowedTestCase(unittest.IsolatedAsyncioTestCase):
    """L-3：text_input_callback 补 @require_allowed。"""

    def setUp(self):
        import tgbot.handlers_extra as he
        self.he = he
        _patch_allowlist(self)

    async def test_non_allowlisted_user_rejected(self):
        update = _make_update(text="secret", user_id=999999)
        context = _make_context()
        context.user_data["pending_input"] = {"kind": "reauth_delete"}
        context.user_data["pending_reauth"] = {
            "action": "delgroup", "idx": "0", "tail": None,
            "created_at": time.time(), "attempts": 0,
        }
        await self.he.text_input_callback(update, context)
        # 未被处理：待输入状态原样保留，未走到密码校验。
        self.assertEqual(
            context.user_data["pending_input"]["kind"], "reauth_delete")
        self.assertIn("pending_reauth", context.user_data)


# ================= L-4：兜底写盘加锁 + 过期过滤 =================

# L-4 子进程脚本：web.ssh 换成缺失导出名的空模块后 import
# handlers_client，使其走 except 分支定义兜底函数；与旧版
# _reload_with_broken_web_ssh 同款触发条件，但 reload 在子进程里
# 发生——父进程的 tgbot.handlers_client / web.ssh 类对象原样不动
# （旧版在进程内 importlib.reload，v2.29.2 全量因此挂了 23 个
# 测试；reload 后再重载也恢复不了旧类对象，只能隔离到子进程）。
# MBOT_WEB_DATA_DIR 由父测试经环境变量指到临时目录，兜底写盘
# 走该目录（兜底函数在调用时读环境变量）。
_FALLBACK_CHILD_SCRIPT = r"""
import sys
from types import ModuleType

sys.modules["web.ssh"] = ModuleType("web.ssh")
import tgbot.handlers_client as hc


class _FakeKey:
    def asbytes(self):
        return b"\x11" * 32

    def get_name(self):
        return "ssh-ed25519"

    def get_fingerprint(self):
        return b"\x22" * 16


mode = sys.argv[1]
if mode == "single":
    hc._record_pending_host_key("new.example", 14422, _FakeKey())
    print("RECORDED")
elif mode == "concurrent":
    import threading
    errors = []

    def record(i):
        try:
            hc._record_pending_host_key(f"h{i}.example", 22, _FakeKey())
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = [threading.Thread(target=record, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not errors, errors
    print("RECORDED-10")
else:
    raise SystemExit(f"unknown mode: {mode}")
"""


class L4FallbackPendingKeyTestCase(unittest.TestCase):
    """L-4：web.ssh 导不进来时，兜底 _record_pending_host_key 走同一
    文件锁 + 读时丢弃过期条目。

    回归说明（v2.29.2）：兜底分支的验证必须在子进程里跑。旧版在
    本进程用 importlib.reload 重载 handlers_client，reload 会新建
    RemoteCommandError 等类对象，导致其他测试模块 `from
    tgbot.handlers_client import RemoteCommandError` 拿到的旧类失效，
    全量 23 个失败的根因就是它（见 L-6 哨兵）。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _run_fallback_child(self, mode):
        """在子进程里跑兜底分支：父进程模块对象不受影响。"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, MBOT_WEB_DATA_DIR=self._tmp.name)
        proc = subprocess.run(
            [sys.executable, "-c", _FALLBACK_CHILD_SCRIPT, mode],
            capture_output=True, text=True, env=env, cwd=root,
            timeout=120)
        self.assertEqual(proc.returncode, 0,
                         f"子进程失败：{proc.stdout}\n{proc.stderr}")
        return proc.stdout

    def test_fallback_writes_with_lock_and_prunes_expired(self):
        path = Path(self._tmp.name) / "pending_host_keys.json"
        path.write_text(json.dumps({
            "old.example:22": {
                "host": "old.example", "port": 22,
                "key_b64": "AAAA", "key_type": "ssh-ed25519",
                "fingerprint": "SHA256:old", "md5_fingerprint": "00:00",
                "expires": time.time() - 100,
            },
            "keep.example:22": {
                "host": "keep.example", "port": 22,
                "key_b64": "AAAA", "key_type": "ssh-ed25519",
                "fingerprint": "SHA256:keep", "md5_fingerprint": "00:00",
                "expires": time.time() + 600,
            },
        }), encoding="utf-8")
        out = self._run_fallback_child("single")
        self.assertIn("RECORDED", out)
        records = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("old.example:22", records)
        self.assertIn("keep.example:22", records)
        self.assertIn("new.example:14422", records)
        self.assertEqual(records["new.example:14422"]["port"], 14422)

    def test_fallback_concurrent_writes_no_loss(self):
        path = Path(self._tmp.name) / "pending_host_keys.json"
        out = self._run_fallback_child("concurrent")
        self.assertIn("RECORDED-10", out)
        records = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(records), 10)


# ================= L-5：web/ssh.py 兜底 DATA_DIR =================

# L-5 子进程脚本：web.config 换成空模块后 import web.ssh——
# web/ssh.py 里 `from web import config` 拿到的 stub 没有 DATA_DIR，
# 触发 except 分支用兜底 DATA_DIR；与旧版 reload 同款触发条件，
# 但 reload 在子进程里发生，不污染父进程的 web.ssh 类对象。
_L5_CHILD_SCRIPT = r"""
import sys
from types import ModuleType

sys.modules["web.config"] = ModuleType("web.config")
import web.ssh as web_ssh
print(str(web_ssh.DATA_DIR))
"""


class L5WebSshFallbackDataDirTestCase(unittest.TestCase):
    """L-5：web.config 导入失败时，web.ssh 的兜底 DATA_DIR 与
    web/config.py 默认一致（MBOT_WEB_DATA_DIR 优先）。

    回归说明（v2.29.2）：兜底验证必须在子进程里跑。旧版在本进程
    用 importlib.reload 重载 web.ssh，reload 会新建
    UnknownHostKeyError / ConfirmingHostKeyPolicy 等类对象，导致
    其他测试模块 `from web.ssh import ...` 拿到的旧类失效，是
    全量 23 个失败的根因之一（见 L-6 哨兵）。
    """

    def test_fallback_matches_web_config_default(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = dict(os.environ, MBOT_WEB_DATA_DIR=tmp.name)
        proc = subprocess.run(
            [sys.executable, "-c", _L5_CHILD_SCRIPT],
            capture_output=True, text=True, env=env, cwd=root,
            timeout=120)
        self.assertEqual(proc.returncode, 0,
                         f"子进程失败：{proc.stdout}\n{proc.stderr}")
        self.assertEqual(proc.stdout.strip(), tmp.name)


# ================= L-6：禁止进程内重载共享模块（回归哨兵） =================

class L6NoReloadPollutionTestCase(unittest.TestCase):
    """L-6（v2.29.2 回归哨兵）：L-4/L-5 跑完后，共享模块的类 /
    函数对象必须还是模块 import 时的那批——任何进程内
    importlib.reload 都会新建类对象，让其他模块 `from ... import`
    拿到的旧类失效（v2.29.2 全量 23 个失败的根因）。

    本类按字母序排在 L-5 之后、M-1 之前，故跑在 L-4/L-5 后面；
    若将来有人把 L-4/L-5 改回进程内 reload，本测试即失败。
    """

    def test_shared_module_identities_unchanged(self):
        import tgbot.handlers_client as hc
        import web.ssh as web_ssh

        self.assertIs(hc.RemoteCommandError,
                      _HC_REMOTE_COMMAND_ERROR_AT_IMPORT)
        self.assertIs(hc.handle_memballoon,
                      _HC_HANDLE_MEMBALLOON_AT_IMPORT)
        self.assertIs(web_ssh.UnknownHostKeyError,
                      _WEB_SSH_UNKNOWN_KEY_ERROR_AT_IMPORT)
        self.assertIs(web_ssh.ConfirmingHostKeyPolicy,
                      _WEB_SSH_CONFIRMING_POLICY_AT_IMPORT)


# ================= L4 遗留：Bot 启动代理校验 =================

class BotStartupProxyTestCase(unittest.TestCase):
    """L4 遗留：Bot 启动时调一次 validate_effective_oci_proxy。"""

    def test_blocked_proxy_reported_not_blocking(self):
        import tgbot.bot as bot_module
        with patch("oci.client.validate_effective_oci_proxy",
                   return_value=(False, "http://127.0.0.1:8080",
                                 "指向内网段")):
            ok, proxy, reason = bot_module.check_startup_oci_proxy()
        self.assertFalse(ok)
        self.assertEqual(proxy, "http://127.0.0.1:8080")
        self.assertIn("内网", reason)

    def test_no_proxy_ok(self):
        import tgbot.bot as bot_module
        with patch("oci.client.validate_effective_oci_proxy",
                   return_value=(True, None, "")):
            ok, proxy, reason = bot_module.check_startup_oci_proxy()
        self.assertTrue(ok)
        self.assertIsNone(proxy)

    def test_check_failure_does_not_block_startup(self):
        import tgbot.bot as bot_module
        with patch("oci.client.validate_effective_oci_proxy",
                   side_effect=RuntimeError("boom")):
            ok, _proxy, _reason = bot_module.check_startup_oci_proxy()
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
