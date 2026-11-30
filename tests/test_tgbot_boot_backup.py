#!/usr/bin/env python3
"""启动卷备份机器人回调的单元测试（计划 v1.7.0）。

全部用 mock，不碰真实 OCI API。

约定（同 test_tgbot_handlers_extra.py）：
  - mock Update/Context：reply_text / edit_message_text / send_message
    用 AsyncMock；user_data / bot_data 用真实 dict。
  - 白名单：把 tgbot.config.ALLOWED_USER_IDS 临时设为 {TEST_USER_ID}。
  - oci 函数 patch tgbot.handlers_extra 命名空间；get_cli /
    get_compartment 同样 patch 本模块命名空间。
"""

import os
import sys
import unittest
from unittest.mock import ANY, AsyncMock, MagicMock, call, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import config as bot_config
from tgbot.confirm import confirm_target_tail, register_pending_confirm
import tgbot.handlers_extra as he

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321
TEST_COMPARTMENT = "ocid1.tenancy.oc1..test"

FAKE_BV = "ocid1.bootvolume.oc1..testxxxx"
FAKE_BACKUP = "ocid1.bootvolumebackup.oc1..testxxxx"
FAKE_OLD_BACKUP = "ocid1.bootvolumebackup.oc1..oldxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..testxxxx"
FAKE_AD = "FAKE:AP-SINGAPORE-1-AD-1"

FAKE_VOLUMES = [
    {"id": FAKE_BV, "display-name": "my-instance", "size-in-gbs": 50,
     "lifecycle-state": "AVAILABLE", "availability-domain": FAKE_AD},
]

FAKE_BACKUPS = [
    {"id": FAKE_OLD_BACKUP, "display-name": "old-backup",
     "boot-volume-id": FAKE_BV, "size-in-gbs": 47,
     "lifecycle-state": "AVAILABLE", "source-type": "MANUAL",
     "type": "FULL", "time-created": "2026-11-20T10:00:00+00:00"},
    {"id": FAKE_BACKUP, "display-name": "new-backup",
     "boot-volume-id": FAKE_BV, "size-in-gbs": 50,
     "lifecycle-state": "AVAILABLE", "source-type": "MANUAL",
     "type": "FULL", "time-created": "2026-11-23T10:00:00+00:00"},
]

FAKE_PLAN_DEFAULTS = {
    "availability_domain": FAKE_AD,
    "subnet_id": FAKE_SUBNET,
    "ssh_keys_file": "/tmp/test-keys.pub",
}


def make_update(callback_data=None, text=None):
    """mock Update：effective_message.reply_text 与 callback_query.answer
    都是 AsyncMock；text 是用户回复的纯文字。"""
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
        query.edit_message_reply_markup = AsyncMock()
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    """mock Context：user_data / bot_data 用真实 dict，bot.send_message
    用 AsyncMock。"""
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    return context


def reply_text_of(update):
    """取 update 上 reply_text 最后一次调用的文本（没调过返回 None）。"""
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


def reply_markup_of(update):
    """取 update 上 reply_text 最后一次调用的 reply_markup。"""
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    _args, kwargs = mock.await_args_list[-1]
    return kwargs.get("reply_markup")


def edit_text_of(update):
    """取 query.edit_message_text 最后一次调用的文本。"""
    mock = update.callback_query.edit_message_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


def edit_markup_of(update):
    """取 query.edit_message_text 最后一次调用的 reply_markup。"""
    mock = update.callback_query.edit_message_text
    if not mock.await_args_list:
        return None
    _args, kwargs = mock.await_args_list[-1]
    return kwargs.get("reply_markup")


def callback_datas(markup):
    """把 InlineKeyboardMarkup 里的 callback_data 全取出来。"""
    if markup is None:
        return []
    return [btn.callback_data
            for row in markup.inline_keyboard for btn in row]


class BootBackupBotTestCase(unittest.IsolatedAsyncioTestCase):
    """基类：白名单 + mock cli/compartment。"""

    def setUp(self):
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self._cli = patch.object(he, "get_cli",
                                 return_value=MagicMock())
        self._cli.start()
        self._compartment = patch.object(he, "get_compartment",
                                         return_value=TEST_COMPARTMENT)
        self._compartment.start()

    def tearDown(self):
        self._allowed.stop()
        self._cli.stop()
        self._compartment.stop()


class TestBackupFormatting(unittest.TestCase):
    """备份列表文案与配额满了提示文案。"""

    def test_fmt_list_full(self):
        text = he.fmt_boot_backup_list(FAKE_BACKUPS, 5, 5, True)
        self.assertIn("5/5", text)
        self.assertIn("已满", text)
        self.assertIn("old-backup", text)
        self.assertIn("new-backup", text)
        self.assertIn("2026-11-20 10:00", text)

    def test_fmt_list_empty(self):
        text = he.fmt_boot_backup_list([], 0, 5, False)
        self.assertIn("0/5", text)
        self.assertIn("暂无备份", text)

    def test_fmt_list_paid(self):
        text = he.fmt_boot_backup_list(FAKE_BACKUPS, 2, 5, False, paid=True)
        self.assertIn("付费账号", text)
        self.assertIn("备份不限 5 个", text)
        self.assertNotIn("免费额度", text)


class TestBackupKeyboards(unittest.TestCase):
    """键盘：磁盘列表加备份入口、磁盘操作加备份按钮、备份列表按钮。"""

    def test_volume_list_keyboard_has_backup_entry(self):
        markup = he.volume_list_keyboard(FAKE_VOLUMES)
        self.assertIn("bb:list", callback_datas(markup))

    def test_volume_actions_keyboard_has_backup_button(self):
        markup = he.volume_actions_keyboard(0)
        self.assertIn("v:backup:0", callback_datas(markup))

    def test_boot_backup_list_keyboard(self):
        markup = he.boot_backup_list_keyboard(FAKE_BACKUPS)
        datas = callback_datas(markup)
        self.assertIn("bb:restore:0", datas)
        self.assertIn("bb:delete:0", datas)
        self.assertIn("bb:restore:1", datas)
        self.assertIn("bb:delete:1", datas)
        self.assertIn("bb:ms", datas)
        self.assertIn("bb:paid", datas)
        self.assertIn("o:volumes", datas)

    def test_boot_backup_list_keyboard_paid_label(self):
        markup = he.boot_backup_list_keyboard(FAKE_BACKUPS, paid=True)
        texts = [b.text for row in markup.inline_keyboard for b in row]
        self.assertIn("🆓 设为免费账号", texts)
        markup2 = he.boot_backup_list_keyboard(FAKE_BACKUPS, paid=False)
        texts2 = [b.text for row in markup2.inline_keyboard for b in row]
        self.assertIn("💳 设为付费账号", texts2)

    def test_boot_backup_list_keyboard_empty_no_multiselect(self):
        markup = he.boot_backup_list_keyboard([])
        datas = callback_datas(markup)
        self.assertNotIn("bb:ms", datas)
        self.assertIn("bb:paid", datas)

    def test_boot_backup_multiselect_keyboard(self):
        markup = he.boot_backup_multiselect_keyboard(FAKE_BACKUPS, {1})
        datas = callback_datas(markup)
        self.assertIn("bb:mst:0", datas)
        self.assertIn("bb:mst:1", datas)
        self.assertIn("bb:msdel", datas)
        self.assertIn("bb:mscancel", datas)
        texts = [b.text for row in markup.inline_keyboard for b in row]
        self.assertIn("☐ old-backup", texts)
        self.assertIn("☑️ new-backup", texts)
        self.assertIn("🗑️ 删除所选（1 个）", texts)

    def test_boot_backup_multiselect_keyboard_none_selected_no_delete(self):
        markup = he.boot_backup_multiselect_keyboard(FAKE_BACKUPS, set())
        datas = callback_datas(markup)
        self.assertNotIn("bb:msdel", datas)
        self.assertIn("bb:mscancel", datas)

    def test_boot_backup_list_keyboard_non_available_no_restore(self):
        creating = [{**FAKE_BACKUPS[0], "lifecycle-state": "CREATING"}]
        markup = he.boot_backup_list_keyboard(creating)
        datas = callback_datas(markup)
        self.assertNotIn("bb:restore:0", datas)
        self.assertIn("bb:delete:0", datas)


class TestBootBackupsCallback(BootBackupBotTestCase):
    """回调 "bb:list"：备份列表 + 免费额度。"""

    @patch.object(he, "check_backup_quota",
                  return_value=(2, 5, False, FAKE_BACKUPS[0]))
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    async def test_list(self, mock_list, mock_quota):
        update = make_update("bb:list")
        context = make_context()
        await he.boot_backups_callback(update, context)
        text = reply_text_of(update)
        self.assertIn("old-backup", text)
        self.assertIn("2/5", text)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("bb:restore:0", datas)
        # The list is stored in user_data; later callbacks retrieve it by index. 列表已存进 user_data，后续回调按下标取回。
        self.assertEqual(context.user_data["boot_backups"], FAKE_BACKUPS)


class TestVolumeBackupCallback(BootBackupBotTestCase):
    """回调 "v:backup:<idx>"：未满直接创建，满了自动删最旧的再建，
    付费账号不限 5 个。"""

    @patch.object(he, "is_paid_profile", return_value=False)
    @patch.object(he, "create_boot_volume_backup",
                  return_value=FAKE_BACKUPS[1])
    @patch.object(he, "check_backup_quota",
                  return_value=(2, 5, False, FAKE_BACKUPS[0]))
    @patch.object(he, "start_backup_watch")
    async def test_backup_when_not_full(self, mock_watch, mock_quota,
                                        mock_create, _mock_paid):
        update = make_update("v:backup:0")
        context = make_context()
        context.user_data["volumes"] = FAKE_VOLUMES
        await he.volume_backup_callback(update, context)
        mock_create.assert_called_once()
        self.assertEqual(mock_create.call_args[0][1], FAKE_BV)
        text = reply_text_of(update)
        self.assertIn("new-backup", text)
        self.assertIn("创建中", text)
        # After a successful creation, start the completion-notice polling. 创建成功后起完成通知轮询。
        mock_watch.assert_called_once()
        self.assertEqual(mock_watch.call_args[0][1], FAKE_BACKUP)

    @patch.object(he, "is_paid_profile", return_value=False)
    @patch.object(he, "create_boot_volume_backup_with_limit_retry",
                  return_value=FAKE_BACKUPS[1])
    @patch.object(he, "delete_boot_volume_backup")
    @patch.object(he, "check_backup_quota",
                  return_value=(5, 5, True, FAKE_BACKUPS[0]))
    @patch.object(he, "start_backup_watch")
    async def test_backup_when_full_auto_deletes_oldest(
            self, mock_watch, mock_quota, mock_delete, mock_create_retry,
            _mock_paid):
        update = make_update("v:backup:0")
        context = make_context()
        context.user_data["volumes"] = FAKE_VOLUMES
        await he.volume_backup_callback(update, context)
        # Delete the oldest backup first, then create with retry; no confirmation popup. 先删最早备份，再带重试创建；不弹确认。
        mock_delete.assert_called_once()
        self.assertEqual(mock_delete.call_args[0][1], FAKE_OLD_BACKUP)
        mock_create_retry.assert_called_once()
        text = reply_text_of(update)
        self.assertIn("已自动删除最早备份", text)
        self.assertIn("old-backup", text)
        self.assertIn("new-backup", text)
        mock_watch.assert_called_once()
        self.assertEqual(mock_watch.call_args[0][1], FAKE_BACKUP)

    @patch.object(he, "is_paid_profile", return_value=True)
    @patch.object(he, "create_boot_volume_backup",
                  return_value=FAKE_BACKUPS[1])
    @patch.object(he, "check_backup_quota")
    @patch.object(he, "start_backup_watch")
    async def test_backup_when_paid_skips_quota(self, mock_watch, mock_quota,
                                               mock_create, _mock_paid):
        update = make_update("v:backup:0")
        context = make_context()
        context.user_data["volumes"] = FAKE_VOLUMES
        await he.volume_backup_callback(update, context)
        mock_quota.assert_not_called()
        mock_create.assert_called_once()
        text = reply_text_of(update)
        self.assertIn("付费账号", text)
        self.assertIn("备份不限 5 个", text)
        mock_watch.assert_called_once()
        self.assertEqual(mock_watch.call_args[0][1], FAKE_BACKUP)

    async def test_backup_volume_expired(self):
        update = make_update("v:backup:0")
        context = make_context()
        await he.volume_backup_callback(update, context)
        self.assertIn("不存在或已过期", reply_text_of(update))


class TestBootBackupRestoreDeleteCallbacks(BootBackupBotTestCase):
    """回调 "bb:restore:<idx>" / "bb:delete:<idx>"。"""

    async def test_restore_prompts_for_name(self):
        update = make_update("bb:restore:1")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        await he.boot_backup_restore_callback(update, context)
        self.assertEqual(context.user_data["pending_input"],
                         {"kind": "restore_name", "idx": "1"})
        text = reply_text_of(update)
        self.assertIn("new-backup", text)
        self.assertIn("默认", text)

    async def test_restore_rejects_non_available(self):
        creating = [{**FAKE_BACKUPS[0], "lifecycle-state": "CREATING"}]
        update = make_update("bb:restore:0")
        context = make_context()
        context.user_data["boot_backups"] = creating
        await he.boot_backup_restore_callback(update, context)
        self.assertNotIn("pending_input", context.user_data)
        self.assertIn("CREATING", reply_text_of(update))

    async def test_delete_prompts_confirm(self):
        update = make_update("bb:delete:0")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        await he.boot_backup_delete_callback(update, context)
        text = reply_text_of(update)
        self.assertIn("old-backup", text)
        self.assertIn("不可恢复", text)
        datas = callback_datas(reply_markup_of(update))
        # v2.29.2 M-2：删备份确认按钮带目标尾码。
        self.assertTrue(any(d.startswith("c:delbb:0:") for d in datas))


class TestHandleConfirmBackup(BootBackupBotTestCase):
    """handle_confirm 的 delbb / deloldestbb / restorebb。"""

    @patch.object(he, "delete_boot_volume_backup")
    async def test_delbb(self, mock_delete):
        # v2.29.2 M-2：删备份须先登记 nonce 并带目标尾码确认。
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        register_pending_confirm(context, "delbb", "0",
                                 FAKE_OLD_BACKUP, "old-backup")
        result = await he.handle_confirm(
            "delbb", "0", update, context,
            confirm_tail=confirm_target_tail(FAKE_OLD_BACKUP))
        self.assertTrue(result)
        mock_delete.assert_called_once()
        self.assertEqual(mock_delete.call_args[0][1], FAKE_OLD_BACKUP)
        self.assertIn("old-backup", reply_text_of(update))

    @patch.object(he, "create_boot_volume_backup_with_limit_retry",
                  return_value=FAKE_BACKUPS[1])
    @patch.object(he, "delete_boot_volume_backup")
    @patch.object(he, "check_backup_quota",
                  return_value=(5, 5, True, FAKE_BACKUPS[0]))
    @patch.object(he, "start_backup_watch")
    async def test_deloldestbb_deletes_first_then_creates(
            self, mock_watch, mock_quota, mock_delete, mock_create):
        update = make_update()
        context = make_context()
        context.user_data["volumes"] = FAKE_VOLUMES
        manager = MagicMock()
        manager.attach_mock(mock_delete, "delete")
        manager.attach_mock(mock_create, "create")
        result = await he.handle_confirm("deloldestbb", "0", update,
                                         context)
        self.assertTrue(result)
        self.assertEqual(
            manager.mock_calls,
            [call.delete(ANY, FAKE_OLD_BACKUP),
             call.create(ANY, FAKE_BV)])
        text = reply_text_of(update)
        self.assertIn("old-backup", text)
        self.assertIn("new-backup", text)
        mock_watch.assert_called_once()
        self.assertEqual(mock_watch.call_args[0][1], FAKE_BACKUP)

    @patch.object(he, "PLAN_DEFAULTS", FAKE_PLAN_DEFAULTS)
    @patch.object(he, "restore_boot_volume_backup")
    @patch.object(he, "can_launch_batch", return_value=(False, "A1 配额不足"))
    @patch.object(he, "get_source_instance_shape",
                  return_value=("VM.Standard.A1.Flex", 2, 12))
    async def test_restorebb_can_launch_blocks(self, mock_shape, mock_can,
                                               mock_restore):
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_restore_name"] = "restored-1"
        result = await he.handle_confirm("restorebb", "1", update, context)
        self.assertTrue(result)
        self.assertIn("配额预检不通过", reply_text_of(update))
        mock_restore.assert_not_called()
        # The boot volume is validated against the backup's actual size (50 GB), not the default 47 GB. 启动盘按备份实际大小（50GB）校验，不是默认 47GB。
        self.assertEqual(
            mock_can.call_args.kwargs.get("boot_volume_size_gbs"), 50)

    @patch.object(he, "PLAN_DEFAULTS", FAKE_PLAN_DEFAULTS)
    @patch.object(he, "restore_boot_volume_backup",
                  return_value={"instance_id": FAKE_INSTANCE,
                                "boot_volume_id": FAKE_BV,
                                "shape": "VM.Standard.A1.Flex",
                                "ocpus": 2, "memory_gb": 12})
    @patch.object(he, "can_launch_batch", return_value=(True, "ok"))
    @patch.object(he, "get_source_instance_shape",
                  return_value=("VM.Standard.A1.Flex", 2, 12))
    async def test_restorebb_success(self, mock_shape, mock_can,
                                     mock_restore):
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_restore_name"] = "restored-1"
        result = await he.handle_confirm("restorebb", "1", update, context)
        self.assertTrue(result)
        kwargs = mock_restore.call_args.kwargs
        self.assertEqual(kwargs["display_name"], "restored-1")
        self.assertEqual(kwargs["shape"], "VM.Standard.A1.Flex")
        self.assertEqual(kwargs["ocpus"], 2)
        self.assertEqual(kwargs["memory_gb"], 12)
        self.assertEqual(kwargs["availability_domain"], FAKE_AD)
        self.assertEqual(kwargs["subnet_id"], FAKE_SUBNET)
        text = reply_text_of(update)
        self.assertIn("恢复成功", text)
        self.assertIn("restored-1", text)

    @patch.object(he, "PLAN_DEFAULTS", FAKE_PLAN_DEFAULTS)
    @patch.object(he, "restore_boot_volume_backup",
                  return_value={"instance_id": FAKE_INSTANCE,
                                "boot_volume_id": FAKE_BV,
                                "shape": "VM.Standard.A1.Flex",
                                "ocpus": 1, "memory_gb": 6})
    @patch.object(he, "can_launch_batch", return_value=(True, "ok"))
    @patch.object(he, "get_source_instance_shape", return_value=None)
    async def test_restorebb_source_unknown_uses_default_a1(
            self, mock_shape, mock_can, mock_restore):
        """来源实例查不到时用默认 A1 1核/6GB。"""
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_restore_name"] = "restored-1"
        result = await he.handle_confirm("restorebb", "1", update, context)
        self.assertTrue(result)
        kwargs = mock_restore.call_args.kwargs
        self.assertEqual(kwargs["shape"], "VM.Standard.A1.Flex")
        self.assertEqual(kwargs["ocpus"], 1)
        self.assertEqual(kwargs["memory_gb"], 6)

    async def test_restorebb_without_pending_name(self):
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        result = await he.handle_confirm("restorebb", "1", update, context)
        self.assertTrue(result)
        self.assertIn("已过期", reply_text_of(update))


class TestRestoreNameInput(BootBackupBotTestCase):
    """text_input_callback 的 "restore_name" 分支。"""

    async def test_default_name(self):
        update = make_update(text="默认")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_input"] = {"kind": "restore_name",
                                              "idx": "1"}
        await he.text_input_callback(update, context)
        self.assertEqual(context.user_data["pending_restore_name"],
                         "new-backup-restored")
        self.assertNotIn("pending_input", context.user_data)
        text = reply_text_of(update)
        self.assertIn("new-backup-restored", text)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("c:restorebb:1", datas)

    async def test_custom_name(self):
        update = make_update(text="my-restored")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_input"] = {"kind": "restore_name",
                                              "idx": "0"}
        await he.text_input_callback(update, context)
        self.assertEqual(context.user_data["pending_restore_name"],
                         "my-restored")
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("c:restorebb:0", datas)

    async def test_name_too_long(self):
        update = make_update(text="x" * 256)
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["pending_input"] = {"kind": "restore_name",
                                              "idx": "0"}
        await he.text_input_callback(update, context)
        self.assertNotIn("pending_restore_name", context.user_data)
        self.assertIn("不能超过", reply_text_of(update))

    async def test_backup_expired(self):
        update = make_update(text="my-restored")
        context = make_context()
        context.user_data["pending_input"] = {"kind": "restore_name",
                                              "idx": "0"}
        await he.text_input_callback(update, context)
        self.assertIn("不存在或已过期", reply_text_of(update))


class TestBootBackupPaidCallback(BootBackupBotTestCase):
    """回调 "bb:paid"：切换付费/免费标记，就地刷新列表。"""

    @patch.object(he, "check_backup_quota",
                  return_value=(2, 5, False, FAKE_BACKUPS[0]))
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "set_paid_profile", return_value=True)
    @patch.object(he, "is_paid_profile", side_effect=[False, True])
    async def test_toggle_to_paid(self, mock_is_paid, mock_set,
                                  _mock_list, _mock_quota):
        update = make_update("bb:paid")
        context = make_context()
        await he.boot_backup_paid_callback(update, context)
        mock_set.assert_called_once()
        self.assertTrue(mock_set.call_args[0][1])
        self.assertIn("付费账号", edit_text_of(update))

    @patch.object(he, "check_backup_quota",
                  return_value=(2, 5, False, FAKE_BACKUPS[0]))
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "set_paid_profile", return_value=False)
    @patch.object(he, "is_paid_profile", side_effect=[True, False])
    async def test_toggle_to_free(self, mock_is_paid, mock_set,
                                  _mock_list, _mock_quota):
        update = make_update("bb:paid")
        context = make_context()
        await he.boot_backup_paid_callback(update, context)
        self.assertFalse(mock_set.call_args[0][1])
        self.assertIn("免费额度", edit_text_of(update))


class TestBootBackupMultiselect(BootBackupBotTestCase):
    """多选删除：进入模式 / 勾选 / 确认 / 退出 / 批量执行。"""

    async def test_enter_multiselect(self):
        update = make_update("bb:ms")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        await he.boot_backup_multiselect_callback(update, context)
        self.assertEqual(context.user_data["bb_ms_selected"], set())
        self.assertIn("多选删除", edit_text_of(update))
        datas = callback_datas(edit_markup_of(update))
        self.assertIn("bb:mst:0", datas)
        self.assertIn("bb:mscancel", datas)
        self.assertNotIn("bb:msdel", datas)

    async def test_enter_multiselect_no_backups(self):
        update = make_update("bb:ms")
        context = make_context()
        context.user_data["boot_backups"] = []
        await he.boot_backup_multiselect_callback(update, context)
        update.callback_query.answer.assert_awaited_once()

    async def test_toggle_select_and_deselect(self):
        update = make_update("bb:mst:1")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["bb_ms_selected"] = set()
        await he.boot_backup_mstoggle_callback(update, context)
        self.assertEqual(context.user_data["bb_ms_selected"], {1})
        self.assertIn("已选 1 个", edit_text_of(update))
        self.assertIn("bb:msdel",
                      callback_datas(edit_markup_of(update)))
        await he.boot_backup_mstoggle_callback(update, context)
        self.assertEqual(context.user_data["bb_ms_selected"], set())
        self.assertNotIn("bb:msdel",
                         callback_datas(edit_markup_of(update)))

    async def test_toggle_out_of_range(self):
        update = make_update("bb:mst:9")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        await he.boot_backup_mstoggle_callback(update, context)
        update.callback_query.answer.assert_awaited_once()

    async def test_msdelete_confirm(self):
        update = make_update("bb:msdel")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["bb_ms_selected"] = {0, 1}
        await he.boot_backup_msdelete_callback(update, context)
        text = reply_text_of(update)
        self.assertIn("删除 2 个备份", text)
        self.assertIn("old-backup", text)
        self.assertIn("new-backup", text)
        # v2.29.2 M-2：多选删备份确认按钮带目标尾码。
        self.assertTrue(any(
            d.startswith("c:delbbsel:0,1:")
            for d in callback_datas(reply_markup_of(update))))

    async def test_msdelete_nothing_selected(self):
        update = make_update("bb:msdel")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["bb_ms_selected"] = set()
        await he.boot_backup_msdelete_callback(update, context)
        update.callback_query.answer.assert_awaited_once()

    @patch.object(he, "check_backup_quota",
                  return_value=(2, 5, False, FAKE_BACKUPS[0]))
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "is_paid_profile", return_value=False)
    async def test_mscancel_restores_normal_list(
            self, _mock_paid, _mock_list, _mock_quota):
        update = make_update("bb:mscancel")
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["bb_ms_selected"] = {0}
        await he.boot_backup_mscancel_callback(update, context)
        self.assertNotIn("bb_ms_selected", context.user_data)
        self.assertIn("免费额度", edit_text_of(update))
        self.assertIn("bb:restore:0",
                      callback_datas(edit_markup_of(update)))

    @patch.object(he, "delete_boot_volume_backup")
    async def test_delbbsel_deletes_all(self, mock_delete):
        # v2.29.2 M-2：多选删备份须先登记 nonce（完整目标串）并带尾码。
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        context.user_data["bb_ms_selected"] = {0, 1}
        target_ids = ",".join([FAKE_OLD_BACKUP, FAKE_BACKUP])
        register_pending_confirm(context, "delbbsel", "0,1",
                                 target_ids, "2 个备份")
        result = await he.handle_confirm(
            "delbbsel", "0,1", update, context,
            confirm_tail=confirm_target_tail(target_ids))
        self.assertTrue(result)
        self.assertEqual(mock_delete.call_count, 2)
        self.assertNotIn("bb_ms_selected", context.user_data)
        text = reply_text_of(update)
        self.assertIn("已删除 2 个备份", text)
        self.assertIn("old-backup", text)
        self.assertIn("new-backup", text)

    @patch.object(he, "delete_boot_volume_backup",
                  side_effect=[None, RuntimeError("boom")])
    async def test_delbbsel_partial_failure(self, mock_delete):
        # v2.29.2 M-2：同 test_delbbsel_deletes_all，先登记 nonce。
        update = make_update()
        context = make_context()
        context.user_data["boot_backups"] = FAKE_BACKUPS
        target_ids = ",".join([FAKE_OLD_BACKUP, FAKE_BACKUP])
        register_pending_confirm(context, "delbbsel", "0,1",
                                 target_ids, "2 个备份")
        result = await he.handle_confirm(
            "delbbsel", "0,1", update, context,
            confirm_tail=confirm_target_tail(target_ids))
        self.assertTrue(result)
        text = reply_text_of(update)
        self.assertIn("已删除 1 个备份", text)
        self.assertIn("1 个删除失败", text)


if __name__ == "__main__":
    unittest.main()
