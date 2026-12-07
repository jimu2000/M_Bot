#!/usr/bin/env python3
"""引导卷缩容机器人回调的单元测试。

全部用 mock，不碰真实 OCI API，也不调真实的缩容后端
（oci.boot_shrink 尚未落地时，用 sys.modules 注入的假模块代替）。

约定（同 test_tgbot_boot_swap.py）：
  - mock Update/Context：reply_text 用 AsyncMock；user_data / bot_data
    用真实 dict。
  - 白名单：把 tgbot.config.ALLOWED_USER_IDS 临时设为 {TEST_USER_ID}。
  - oci 函数 patch tgbot.handlers_extra 命名空间；get_cli /
    get_compartment 同样 patch 本模块命名空间。
  - 全程走 M_Bot：执行只调 oci.boot_shrink.shrink_boot_volume
    （M_Bot 自家后端，面板路由调的同一个函数），机器人绝不拼 oci
    命令、绝不直接调 OCI REST；SSH 执行器只复用 run_remote_command。
"""

import os
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import config as bot_config
import tgbot.handlers_extra as he
from tgbot.keyboards import instance_actions_keyboard  # noqa: F401  (kept for parity)

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321
TEST_COMPARTMENT = "ocid1.tenancy.oc1..test"

FAKE_OLD_VOL = "ocid1.bootvolume.oc1..testold001"
FAKE_NEW_VOL = "ocid1.bootvolume.oc1..testnew047"
FAKE_BACKUP = "ocid1.bootvolumebackup.oc1..testbackup"
FAKE_INSTANCE = "ocid1.instance.oc1..testtarget"
FAKE_HELPER = "ocid1.instance.oc1..testhelper"
FAKE_ATTACHMENT = "ocid1.bootvolumeattachment.oc1..testxxxx"

FAKE_TARGET = {"id": FAKE_INSTANCE, "display-name": "test-target",
               "shape": "VM.Standard.A1.Flex",
               "lifecycle-state": "STOPPED",
               "time-created": "2026-12-05T10:00:00+00:00"}
FAKE_HELPER_INST = {"id": FAKE_HELPER, "display-name": "test-helper",
                    "shape": "VM.Standard.A1.Flex",
                    "lifecycle-state": "RUNNING",
                    "time-created": "2026-12-05T10:00:00+00:00"}
FAKE_INSTANCES = [FAKE_TARGET, FAKE_HELPER_INST]

FAKE_ATTACHMENT_REC = {"id": FAKE_ATTACHMENT, "boot-volume-id": FAKE_OLD_VOL,
                       "instance-id": FAKE_INSTANCE,
                       "lifecycle-state": "ATTACHED"}
FAKE_OLD_VOLUME = {"id": FAKE_OLD_VOL, "display-name": "test-old-vol",
                   "size-in-gbs": 100, "lifecycle-state": "AVAILABLE",
                   "instance-id": FAKE_INSTANCE}
FAKE_NEW_VOLUME = {"id": FAKE_NEW_VOL, "display-name": "test-new-47gb",
                   "size-in-gbs": 47, "lifecycle-state": "AVAILABLE",
                   "instance-id": None}
FAKE_VOLUMES = [FAKE_OLD_VOLUME, FAKE_NEW_VOLUME]
FAKE_BACKUPS = [
    {"id": FAKE_BACKUP, "display-name": "test-shrink-backup",
     "boot-volume-id": FAKE_OLD_VOL, "size-in-gbs": 100,
     "lifecycle-state": "AVAILABLE", "source-type": "MANUAL",
     "type": "FULL", "time-created": "2026-12-05T09:00:00+00:00"},
]
FAKE_SSH_HOST = {"host": "203.0.113.20", "port": 16789,
                 "username": "root", "key_path": "/root/.ssh/id_ed25519"}


def make_plan(**overrides):
    """拼一份已选好的缩容方案（user_data["bootshrink"] 的形状）。"""
    plan = {
        "instance_id": FAKE_INSTANCE,
        "instance_name": "test-target",
        "instance_state": "STOPPED",
        "old_volume_id": FAKE_OLD_VOL,
        "old_size_gb": 100,
        "helper_id": FAKE_HELPER,
        "helper_name": "test-helper",
        "new_volume_id": FAKE_NEW_VOL,
        "new_volume_name": "test-new-47gb",
        "new_size_gb": 47,
        "backup_id": FAKE_BACKUP,
        "backup_name": "test-shrink-backup",
        "backup_size_gb": 100,
        "backup_state": "AVAILABLE",
        "delete_old_volume": True,
        "delete_backup": False,
    }
    plan.update(overrides)
    return plan


def make_update(callback_data=None):
    """mock Update：effective_message.reply_text 与 callback_query.answer
    都是 AsyncMock。"""
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message = MagicMock()
        query.message.delete = AsyncMock()
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    """mock Context：user_data / bot_data 用真实 dict。"""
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


def callback_datas(markup):
    """把 InlineKeyboardMarkup 里的 callback_data 全取出来。"""
    if markup is None:
        return []
    return [btn.callback_data
            for row in markup.inline_keyboard for btn in row]


class BootShrinkBotTestCase(unittest.IsolatedAsyncioTestCase):
    """基类：白名单 + mock cli/compartment + 清缩容锁。"""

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
        he._BOOTSHRINK_RUNNING.clear()

    def tearDown(self):
        self._allowed.stop()
        self._cli.stop()
        self._compartment.stop()
        he._BOOTSHRINK_RUNNING.clear()


class TestBootShrinkKeyboard(unittest.TestCase):
    """备份列表键盘里有“引导卷缩容”入口。"""

    def test_backup_list_has_shrink_entry(self):
        datas = callback_datas(he.boot_backup_list_keyboard(FAKE_BACKUPS))
        self.assertIn("bb:shrink", datas)

    def test_backup_list_empty_still_has_shrink_entry(self):
        datas = callback_datas(he.boot_backup_list_keyboard([]))
        self.assertIn("bb:shrink", datas)


class TestBootShrinkStart(BootShrinkBotTestCase):
    """boot_shrink_start_callback：选实例。"""

    @patch.object(he, "list_instances", return_value=[])
    async def test_no_instances(self, _mock_list):
        update = make_update("bb:shrink")
        context = make_context()
        await he.boot_shrink_start_callback(update, context)
        self.assertIn("没有已停止的实例", reply_text_of(update))

    @patch.object(he, "list_instances", return_value=[
        FAKE_TARGET, FAKE_HELPER_INST])
    async def test_lists_only_stopped(self, _mock_list):
        update = make_update("bb:shrink")
        context = make_context()
        await he.boot_shrink_start_callback(update, context)
        markup = reply_markup_of(update)
        datas = callback_datas(markup)
        # 只有 STOPPED 的目标列出（下标 0）；RUNNING 的 helper 不列出。
        self.assertIn("sh:inst:0", datas)
        self.assertNotIn("sh:inst:1", datas)
        self.assertIn("test-target", markup.inline_keyboard[0][0].text)


class TestBootShrinkPickInstance(BootShrinkBotTestCase):
    """boot_shrink_pick_instance_callback：查旧盘与候选。"""

    async def test_no_instance(self):
        update = make_update("sh:inst:0")
        context = make_context()
        await he.boot_shrink_pick_instance_callback(update, context)
        self.assertIn("已过期", reply_text_of(update))

    @patch.object(he, "get_boot_volume_attachment", return_value=None)
    async def test_no_attachment(self, _mock_att):
        update = make_update("sh:inst:0")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        self.assertIn("找不到", reply_text_of(update))

    async def test_running_instance_refused(self):
        """列表过期、实例已是 RUNNING 时拒绝（后端同样会拒绝）。"""
        update = make_update("sh:inst:1")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        text = reply_text_of(update)
        self.assertIn("RUNNING", text)
        self.assertIn("请先停止实例", text)

    @patch.object(he, "list_boot_volume_backups", return_value=[])
    @patch.object(he, "get_boot_volume", return_value=FAKE_OLD_VOLUME)
    @patch.object(he, "get_boot_volume_attachment",
                  return_value=FAKE_ATTACHMENT_REC)
    async def test_no_backups(self, _mock_att, _mock_vol, _mock_list):
        update = make_update("sh:inst:0")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        text = reply_text_of(update)
        self.assertIn("还没有可用备份", text)
        self.assertIn("安全网", text)

    @patch.object(he, "list_boot_volumes", return_value=FAKE_VOLUMES)
    @patch.object(he, "list_instances", return_value=[FAKE_TARGET])
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "get_boot_volume", return_value=FAKE_OLD_VOLUME)
    @patch.object(he, "get_boot_volume_attachment",
                  return_value=FAKE_ATTACHMENT_REC)
    async def test_no_helpers(self, _mock_att, _mock_vol, _mock_list,
                              _mock_insts, _mock_vols):
        update = make_update("sh:inst:0")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        self.assertIn("没有其他运行中的实例可作辅助实例",
                      reply_text_of(update))

    @patch.object(he, "list_boot_volumes", return_value=[FAKE_OLD_VOLUME])
    @patch.object(he, "list_instances", return_value=FAKE_INSTANCES)
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "get_boot_volume", return_value=FAKE_OLD_VOLUME)
    @patch.object(he, "get_boot_volume_attachment",
                  return_value=FAKE_ATTACHMENT_REC)
    async def test_no_new_volumes(self, _mock_att, _mock_vol, _mock_list,
                                  _mock_insts, _mock_vols):
        update = make_update("sh:inst:0")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        self.assertIn("没有可用的空闲启动盘", reply_text_of(update))

    @patch.object(he, "list_boot_volumes", return_value=FAKE_VOLUMES)
    @patch.object(he, "list_instances", return_value=FAKE_INSTANCES)
    @patch.object(he, "list_boot_volume_backups",
                  return_value=FAKE_BACKUPS)
    @patch.object(he, "get_boot_volume", return_value=FAKE_OLD_VOLUME)
    @patch.object(he, "get_boot_volume_attachment",
                  return_value=FAKE_ATTACHMENT_REC)
    async def test_lists_helpers_and_stores_plan(self, _mock_att, _mock_vol,
                                                 _mock_list, _mock_insts,
                                                 _mock_vols):
        update = make_update("sh:inst:0")
        context = make_context()
        context.user_data["instances"] = FAKE_INSTANCES
        await he.boot_shrink_pick_instance_callback(update, context)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("sh:helper:0", datas)
        plan = context.user_data["bootshrink"]
        self.assertEqual(plan["old_volume_id"], FAKE_OLD_VOL)
        self.assertEqual(plan["old_size_gb"], 100)
        self.assertFalse(plan["delete_backup"])
        self.assertTrue(plan["delete_old_volume"])
        self.assertEqual(len(context.user_data["bootshrink_backups"]), 1)
        self.assertEqual(len(context.user_data["bootshrink_new_volumes"]), 1)


class TestBootShrinkPickChain(BootShrinkBotTestCase):
    """选辅助实例 -> 选新盘 -> 选备份 -> 方案 + 确认。"""

    def _seed(self, context):
        context.user_data["bootshrink"] = make_plan(
            helper_id=None, helper_name=None, new_volume_id=None,
            new_volume_name=None, new_size_gb=None, backup_id=None,
            backup_name=None, backup_size_gb=None, backup_state=None)
        context.user_data["bootshrink_helpers"] = [FAKE_HELPER_INST]
        context.user_data["bootshrink_new_volumes"] = [FAKE_NEW_VOLUME]
        context.user_data["bootshrink_backups"] = FAKE_BACKUPS

    async def test_pick_helper_expired(self):
        update = make_update("sh:helper:0")
        context = make_context()
        await he.boot_shrink_pick_helper_callback(update, context)
        self.assertIn("已过期", reply_text_of(update))

    async def test_pick_helper_lists_new_volumes(self):
        update = make_update("sh:helper:0")
        context = make_context()
        self._seed(context)
        await he.boot_shrink_pick_helper_callback(update, context)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("sh:newvol:0", datas)
        self.assertEqual(context.user_data["bootshrink"]["helper_id"],
                         FAKE_HELPER)

    async def test_pick_new_volume_lists_backups(self):
        update = make_update("sh:newvol:0")
        context = make_context()
        self._seed(context)
        context.user_data["bootshrink"]["helper_id"] = FAKE_HELPER
        await he.boot_shrink_pick_new_volume_callback(update, context)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("sh:backup:0", datas)
        plan = context.user_data["bootshrink"]
        self.assertEqual(plan["new_size_gb"], 47)

    @patch.object(he, "total_boot_volume_gb", return_value=194)
    @patch.object(he, "list_boot_volumes", return_value=FAKE_VOLUMES)
    async def test_pick_backup_shows_plan(self, _mock_vols, _mock_total):
        update = make_update("sh:backup:0")
        context = make_context()
        self._seed(context)
        context.user_data["bootshrink"]["helper_id"] = FAKE_HELPER
        context.user_data["bootshrink"]["new_volume_id"] = FAKE_NEW_VOL
        context.user_data["bootshrink"]["new_size_gb"] = 47
        await he.boot_shrink_pick_backup_callback(update, context)
        text = reply_text_of(update)
        # 方案里必须有备份名/大小、是否删备份、安全网说明、新加坡总量。
        self.assertIn("test-shrink-backup", text)
        self.assertIn("100 GB", text)
        self.assertIn("47 GB", text)
        self.assertIn("备份处理：保留", text)
        self.assertIn("备份是安全网", text)
        self.assertIn("194 GB → 约 94 GB", text)
        datas = callback_datas(reply_markup_of(update))
        self.assertIn("sh:toggle-delbackup", datas)
        self.assertIn("c:bootshrink:0", datas)

    @patch.object(he, "total_boot_volume_gb", return_value=194)
    @patch.object(he, "list_boot_volumes", return_value=[FAKE_OLD_VOLUME])
    async def test_plan_total_counts_new_volume_when_not_listed(
            self, _mock_vols, _mock_total):
        """新盘还没算进总量时，缩容后总量 = 现在 - 旧盘 + 新盘。"""
        update = make_update("sh:backup:0")
        context = make_context()
        self._seed(context)
        context.user_data["bootshrink"]["helper_id"] = FAKE_HELPER
        context.user_data["bootshrink"]["new_volume_id"] = FAKE_NEW_VOL
        context.user_data["bootshrink"]["new_size_gb"] = 47
        await he.boot_shrink_pick_backup_callback(update, context)
        self.assertIn("194 GB → 约 141 GB", reply_text_of(update))


class TestBootShrinkToggle(BootShrinkBotTestCase):
    """删备份开关：默认保留，点一下切换。"""

    @patch.object(he, "total_boot_volume_gb", return_value=194)
    @patch.object(he, "list_boot_volumes", return_value=FAKE_VOLUMES)
    async def test_toggle_flips_delete_backup(self, _mock_vols, _mock_total):
        update = make_update("sh:toggle-delbackup")
        context = make_context()
        context.user_data["bootshrink"] = make_plan()
        await he.boot_shrink_toggle_delete_backup_callback(update, context)
        plan = context.user_data["bootshrink"]
        self.assertTrue(plan["delete_backup"])
        text = reply_text_of(update)
        self.assertIn("备份处理：验证通过后删除", text)
        self.assertIn("只有开机且服务验证通过后", text)


class TestBootShrinkConfirm(BootShrinkBotTestCase):
    """handle_confirm("bootshrink")：SSH 解析 + 锁 + 起后台线程。"""

    async def test_expired_selection(self):
        update = make_update("c:bootshrink:0")
        context = make_context()
        result = await he.handle_confirm("bootshrink", "0", update, context)
        self.assertTrue(result)
        self.assertIn("已过期", reply_text_of(update))

    @patch.object(he, "resolve_instance_ssh_target",
                  return_value=(None, "该实例没有公网 IP，无法 SSH 连接。"))
    async def test_no_ssh_target_reports_clearly(self, _mock_ssh):
        update = make_update("c:bootshrink:0")
        context = make_context()
        context.user_data["bootshrink"] = make_plan()
        context.user_data["bootshrink_helpers"] = [FAKE_HELPER_INST]
        result = await he.handle_confirm("bootshrink", "0", update, context)
        self.assertTrue(result)
        text = reply_text_of(update)
        self.assertIn("无法为辅助实例", text)
        self.assertIn("没有公网 IP", text)
        self.assertIn("缩容未开始", text)
        self.assertNotIn(FAKE_INSTANCE, he._BOOTSHRINK_RUNNING)

    async def test_already_running(self):
        he._BOOTSHRINK_RUNNING.add(FAKE_INSTANCE)
        update = make_update("c:bootshrink:0")
        context = make_context()
        context.user_data["bootshrink"] = make_plan()
        result = await he.handle_confirm("bootshrink", "0", update, context)
        self.assertTrue(result)
        self.assertIn("正在缩容", reply_text_of(update))

    @patch.object(he, "threading")
    @patch.object(he, "resolve_instance_ssh_target",
                  return_value=(FAKE_SSH_HOST, None))
    async def test_starts_thread(self, _mock_ssh, mock_threading):
        update = make_update("c:bootshrink:0")
        context = make_context()
        context.user_data["bootshrink"] = make_plan()
        context.user_data["bootshrink_helpers"] = [FAKE_HELPER_INST]
        result = await he.handle_confirm("bootshrink", "0", update, context)
        self.assertTrue(result)
        self.assertIn("已开始给实例", reply_text_of(update))
        self.assertIn(FAKE_INSTANCE, he._BOOTSHRINK_RUNNING)
        thread_cls = mock_threading.Thread
        thread_cls.assert_called_once()
        self.assertEqual(thread_cls.call_args.kwargs.get("target"),
                         he._bootshrink_thread)
        thread_cls.return_value.start.assert_called_once()
        # 线程参数里带的是方案 dict 与解析出的 SSH 目标。
        args = thread_cls.call_args.kwargs.get("args") or thread_cls.call_args[1].get("args")
        self.assertEqual(args[5]["instance_id"], FAKE_INSTANCE)
        self.assertEqual(args[6], FAKE_SSH_HOST)


class TestBootShrinkSshRunner(unittest.TestCase):
    """SSH 执行器：复用 run_remote_command，不伪造。"""

    def test_none_host_returns_none(self):
        self.assertIsNone(he._build_bootshrink_ssh_runner(None))

    @patch.object(he, "run_remote_command",
                  return_value=(0, "ok\n", ""))
    def test_runner_delegates_to_run_remote_command(self, mock_run):
        runner = he._build_bootshrink_ssh_runner(FAKE_SSH_HOST)
        self.assertEqual(runner("ls /"), (0, "ok\n", ""))
        mock_run.assert_called_once_with(FAKE_SSH_HOST, "ls /")


class TestBootShrinkThread(unittest.TestCase):
    """_bootshrink_thread：成功/失败通知 + 锁释放。"""

    def setUp(self):
        he._BOOTSHRINK_RUNNING.clear()
        he._BOOTSHRINK_RUNNING.add(FAKE_INSTANCE)
        self._fake_mod = types.ModuleType("oci.boot_shrink")
        # 假后端按真实返回形状：{old/new_boot_volume_id, rolled_back,
        # old_volume_deleted, backup_deleted, public_ip, target_size_gb}。
        # BootShrinkError 用真实类（假模块只替掉执行函数，不替错误类型）。
        from oci.boot_shrink import BootShrinkError as _RealBootShrinkError
        self._fake_mod.BootShrinkError = _RealBootShrinkError
        self._fake_shrink = MagicMock(return_value={
            "old_boot_volume_id": FAKE_OLD_VOL,
            "new_boot_volume_id": FAKE_NEW_VOL,
            "rolled_back": False,
            "old_volume_deleted": True,
            "backup_deleted": False,
            "public_ip": "203.0.113.99",
            "target_size_gb": 47})
        self._fake_mod.shrink_boot_volume = self._fake_shrink
        sys.modules["oci.boot_shrink"] = self._fake_mod

    def tearDown(self):
        he._BOOTSHRINK_RUNNING.clear()
        sys.modules.pop("oci.boot_shrink", None)

    @patch.object(he, "notify_dual")
    @patch.object(he, "get_public_ip", return_value="203.0.113.99")
    @patch.object(bot_config, "get_oci_client", return_value=MagicMock())
    def test_success(self, _mock_cli, _mock_ip, mock_notify):
        he._bootshrink_thread("token", TEST_CHAT_ID, "DEFAULT",
                              "ap-singapore-1", TEST_COMPARTMENT,
                              make_plan(), FAKE_SSH_HOST)
        self.assertNotIn(FAKE_INSTANCE, he._BOOTSHRINK_RUNNING)
        titles = [c.args[2] for c in mock_notify.call_args_list]
        self.assertIn("📉 引导卷缩容成功", titles)
        body = mock_notify.call_args_list[-1].args[3]
        self.assertIn("47 GB", body)
        self.assertIn("203.0.113.99", body)
        self.assertIn("已删除，额度已释放", body)
        self.assertIn("备份：已保留", body)
        self.assertIn("实例已重新开机并通过验证", body)
        # 执行调的是 M_Bot 自家后端，位置参数按真实签名：
        # cli, compartment, instance, new, old, backup, helper,
        # ssh_runner, target_size_gb；开关走关键字。
        args = self._fake_shrink.call_args.args
        self.assertEqual(args[2], FAKE_INSTANCE)
        self.assertEqual(args[3], FAKE_NEW_VOL)
        self.assertEqual(args[4], FAKE_OLD_VOL)
        self.assertEqual(args[5], FAKE_BACKUP)
        self.assertEqual(args[6], FAKE_HELPER)
        self.assertTrue(callable(args[7]))
        self.assertEqual(args[8], 47)
        kwargs = self._fake_shrink.call_args.kwargs
        self.assertTrue(kwargs["delete_old_volume"])
        self.assertFalse(kwargs["delete_backup"])
        self.assertTrue(callable(kwargs["on_step"]))

    @patch.object(he, "notify_dual")
    @patch.object(bot_config, "get_oci_client", return_value=MagicMock())
    def test_backend_not_deployed(self, _mock_cli, mock_notify):
        """oci.boot_shrink 不存在时明确报“后端尚未部署”，不伪造执行。

        sys.modules 里塞 None 让 import 直接报 ImportError（真实模块
        已落地时也不能让测试偷偷调到真后端）。
        """
        with patch.dict(sys.modules, {"oci.boot_shrink": None}):
            he._bootshrink_thread("token", TEST_CHAT_ID, "DEFAULT",
                                  "ap-singapore-1", TEST_COMPARTMENT,
                                  make_plan(), FAKE_SSH_HOST)
        self.assertNotIn(FAKE_INSTANCE, he._BOOTSHRINK_RUNNING)
        body = mock_notify.call_args_list[-1].args[3]
        self.assertIn("后端尚未部署", body)
        self.assertIn("缩容未开始", body)
        self.assertFalse(self._fake_shrink.called)

    @patch.object(he, "notify_dual")
    @patch.object(bot_config, "get_oci_client", return_value=MagicMock())
    def test_failure_reports_stage_and_rollback(self, _mock_cli,
                                                mock_notify):
        from oci.boot_shrink import BootShrinkError
        self._fake_shrink.side_effect = BootShrinkError(
            "换盘失败", stage="replace", rolled_back=True)
        he._bootshrink_thread("token", TEST_CHAT_ID, "DEFAULT",
                              "ap-singapore-1", TEST_COMPARTMENT,
                              make_plan(), FAKE_SSH_HOST)
        self.assertNotIn(FAKE_INSTANCE, he._BOOTSHRINK_RUNNING)
        body = mock_notify.call_args_list[-1].args[3]
        self.assertIn("失败阶段：replace", body)
        self.assertIn("已回滚到缩容前状态", body)

    @patch.object(he, "notify_dual")
    @patch.object(bot_config, "get_oci_client", return_value=MagicMock())
    def test_failure_without_rollback_flag(self, _mock_cli, mock_notify):
        self._fake_shrink.side_effect = RuntimeError("boom")
        he._bootshrink_thread("token", TEST_CHAT_ID, "DEFAULT",
                              "ap-singapore-1", TEST_COMPARTMENT,
                              make_plan(), FAKE_SSH_HOST)
        body = mock_notify.call_args_list[-1].args[3]
        self.assertIn("boom", body)
        self.assertNotIn("失败阶段", body)
        self.assertNotIn("已回滚", body)


if __name__ == "__main__":
    unittest.main()
