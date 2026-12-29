#!/usr/bin/env python3
"""机器人端收信邮箱测试：菜单 53（mb: 回调 + 60 秒轮询推送）。

核心模块 tgbot/inbox.py 的函数全部 mock（patch handlers_extra
命名空间里的名字），不碰真实 Worker、真实 Telegram 与真实 Bark。
测试数据只用占位符（example.com），绝不出现真实域名/密码/Token。

运行：python3 -m unittest tests.test_tgbot_inbox -v
"""

import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import config as bot_config  # noqa: E402
from tgbot import i18n as bot_i18n  # noqa: E402
import tgbot.handlers_extra as he  # noqa: E402
from tgbot.keyboards import ORACLE_MENU_ITEMS  # noqa: E402

TEST_USER_ID = 123
# 私聊 chat_id 与用户 id 相同（通知目标只记录白名单私聊）。
TEST_CHAT_ID = TEST_USER_ID


def make_update(callback_data=None):
    """mock Update：message 回复与 callback 应答都是 AsyncMock。"""
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_chat.type = "private"
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    update.effective_message.reply_photo = AsyncMock()
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message = MagicMock()
        query.message.message_id = 777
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
    context.bot.send_photo = AsyncMock()
    context.bot.delete_message = AsyncMock()
    context.bot.edit_message_text = AsyncMock()
    return context


def reply_texts(update):
    return [call.args[0]
            for call in update.effective_message.reply_text.call_args_list]


def reply_kwargs(update, index=-1):
    calls = update.effective_message.reply_text.call_args_list
    return calls[index][1] if calls else {}


def button_callbacks(markup):
    if markup is None:
        return []
    return [btn.callback_data for row in markup.inline_keyboard
            for btn in row]


def configured_cfg(domains=("mail.example.com",), notify_enabled=True):
    return {"worker_url": "https://inbox.example.com",
            "domains": list(domains),
            "notify_enabled": notify_enabled,
            "password_set": True, "configured": True}


class AllowedUserTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch.object(bot_config, "ALLOWED_USER_IDS",
                               {TEST_USER_ID})
        patcher.start()
        self.addCleanup(patcher.stop)


class TestInboxMenuWiring(unittest.TestCase):
    """菜单 53 在 ORACLE_MENU_ITEMS / i18n / _DISPATCH / bot 注册里。"""

    def test_menu_item_and_i18n(self):
        items = dict(ORACLE_MENU_ITEMS)
        self.assertEqual(items["inbox"], "53. Worker邮件")
        self.assertEqual(len(ORACLE_MENU_ITEMS), 54)
        entry = bot_i18n.STRINGS["menu.inbox"]
        # zh 必须与 keyboards 文字逐字相等。
        self.assertEqual(entry["zh"], items["inbox"])
        self.assertTrue(entry["en"].startswith("53. "))
        inbox_keys = [k for k in bot_i18n.STRINGS
                      if k.startswith("inbox.")]
        self.assertGreater(len(inbox_keys), 10)
        for key in inbox_keys:
            self.assertTrue(bot_i18n.STRINGS[key]["zh"], key)
            self.assertTrue(bot_i18n.STRINGS[key]["en"], key)

    def test_dispatch_routes_inbox(self):
        self.assertIs(he._DISPATCH["inbox"], he.handle_inbox)

        async def _fake(update, context):
            return None

        with patch.object(he, "handle_inbox", _fake):
            result = asyncio.run(he.dispatch_oracle_action(
                "inbox", make_update(), make_context()))
        self.assertTrue(result)

    def test_bot_registers_mb_callback_and_poll_job(self):
        from tgbot import bot as bot_module
        from telegram.ext import CallbackQueryHandler

        with patch.dict(os.environ, {}, clear=True), \
             patch.object(bot_config, "TELEGRAM_BOT_TOKEN",
                          "123456:FAKE-TOKEN"), \
             patch.object(bot_config, "ALLOWED_USER_IDS",
                          {TEST_USER_ID}):
            app = bot_module.build_application()
        patterns = []
        for group in app.handlers.values():
            for handler in group:
                if isinstance(handler, CallbackQueryHandler):
                    patterns.append(str(handler.pattern.pattern))
        self.assertIn("^mb:", patterns)
        jobs = {job.name: job for job in app.job_queue.jobs()}
        self.assertIn("inbox_poll", jobs)
        # APScheduler IntervalTrigger 的 interval 是 timedelta。
        interval = jobs["inbox_poll"].job.trigger.interval
        self.assertEqual(interval.total_seconds(), 60)


class TestHandleInbox(AllowedUserTestCase):
    async def test_not_configured_prompts_panel_and_saves_chat_id(self):
        update = make_update()
        cfg = {"worker_url": "", "domains": [], "notify_enabled": False,
               "password_set": False, "configured": False}
        with patch.object(he, "public_config", return_value=cfg), \
             patch.object(he, "update_inbox_config") as mocked_update:
            await he.handle_inbox(update, make_context())
        mocked_update.assert_called_once_with(chat_id=TEST_CHAT_ID)
        self.assertIn("尚未配置", reply_texts(update)[0])
        self.assertIn("面板", reply_texts(update)[0])

    async def test_configured_home_shows_actions(self):
        update = make_update()
        context = make_context()
        with patch.object(he, "public_config",
                          return_value=configured_cfg()), \
             patch.object(he, "update_inbox_config") as mocked_update:
            await he.handle_inbox(update, context)
        mocked_update.assert_called_once_with(chat_id=TEST_CHAT_ID)
        self.assertIn("mail.example.com", reply_texts(update)[0])
        callbacks = button_callbacks(
            reply_kwargs(update).get("reply_markup"))
        for expected in ("mb:new", "mb:mails", "mb:addrs",
                         "mb:toggle_notify", "o:menu"):
            self.assertIn(expected, callbacks)
        self.assertEqual(context.user_data["inbox_domains"],
                         ["mail.example.com"])


class TestInboxCallback(AllowedUserTestCase):
    async def test_new_single_domain_creates_address_code_block(self):
        update = make_update(callback_data="mb:new")
        created = {"address": "abc123@mail.example.com",
                   "address_id": 1}
        with patch.object(he, "public_config",
                          return_value=configured_cfg()), \
             patch.object(he, "create_address",
                          return_value=created) as mocked_create:
            await he.inbox_callback(update, make_context())
        mocked_create.assert_called_once_with(domain="mail.example.com")
        text = reply_texts(update)[0]
        self.assertIn("```\nabc123@mail.example.com\n```", text)
        self.assertEqual(reply_kwargs(update).get("parse_mode"),
                         "Markdown")
        # 附带地址二维码图（扫码复制），PNG 内容 + caption 说明。
        update.effective_message.reply_photo.assert_awaited_once()
        photo_kwargs = (update.effective_message.reply_photo
                        .await_args.kwargs)
        self.assertTrue(
            photo_kwargs["photo"].getvalue().startswith(
                b"\x89PNG\r\n\x1a\n"))
        self.assertIn("abc123@mail.example.com", photo_kwargs["caption"])
        self.assertIn("二维码", photo_kwargs["caption"])

    async def test_new_multi_domain_picks_domain_first(self):
        cfg = configured_cfg(domains=("a.example.com", "b.example.com"))
        update = make_update(callback_data="mb:new")
        context = make_context()
        with patch.object(he, "public_config", return_value=cfg), \
             patch.object(he, "create_address") as mocked_create:
            await he.inbox_callback(update, context)
        mocked_create.assert_not_called()
        callbacks = button_callbacks(
            reply_kwargs(update).get("reply_markup"))
        self.assertIn("mb:new:0", callbacks)
        self.assertIn("mb:new:1", callbacks)

        update2 = make_update(callback_data="mb:new:1")
        created = {"address": "xyz@b.example.com", "address_id": 2}
        with patch.object(he, "create_address",
                          return_value=created) as mocked_create2:
            await he.inbox_callback(update2, context)
        mocked_create2.assert_called_once_with(domain="b.example.com")
        self.assertIn("xyz@b.example.com", reply_texts(update2)[0])

    async def test_recent_mails_code_block_and_sender_subject(self):
        update = make_update(callback_data="mb:mails")
        mails = [{"id": 9, "address": "abc123@mail.example.com",
                  "source": "noreply@service.example.com",
                  "subject": "Your verification code",
                  "code": "654321",
                  "created_at": "2026-12-12T06:00:00Z",
                  "body_preview": "code is 654321"}]
        with patch.object(he, "list_mails",
                          return_value=mails) as mocked:
            await he.inbox_callback(update, make_context())
        mocked.assert_called_once_with(10, 0)
        text = reply_texts(update)[0]
        self.assertIn("```\n654321\n```", text)
        self.assertIn("noreply@service.example.com", text)
        self.assertIn("Your verification code", text)
        self.assertEqual(reply_kwargs(update).get("parse_mode"),
                         "Markdown")
        # 附带最新验证码二维码图。
        update.effective_message.reply_photo.assert_awaited_once()
        photo_kwargs = (update.effective_message.reply_photo
                        .await_args.kwargs)
        self.assertTrue(
            photo_kwargs["photo"].getvalue().startswith(
                b"\x89PNG\r\n\x1a\n"))
        self.assertIn("654321", photo_kwargs["caption"])

    async def test_qr_failure_does_not_block_text(self):
        update = make_update(callback_data="mb:new")
        created = {"address": "abc123@mail.example.com",
                   "address_id": 1}
        with patch.object(he, "public_config",
                          return_value=configured_cfg()), \
             patch.object(he, "create_address", return_value=created), \
             patch.object(he, "qr_png_bytes",
                          side_effect=RuntimeError("segno boom")):
            await he.inbox_callback(update, make_context())
        self.assertIn("abc123@mail.example.com", reply_texts(update)[0])
        update.effective_message.reply_photo.assert_not_awaited()

    async def test_address_list_and_delete_with_confirm(self):
        context = make_context()
        addresses = [{"id": 1, "address": "abc123@mail.example.com"},
                     {"id": 2, "address": "def456@mail.example.com"}]
        update = make_update(callback_data="mb:addrs")
        with patch.object(he, "list_addresses", return_value=addresses):
            await he.inbox_callback(update, context)
        callbacks = button_callbacks(
            reply_kwargs(update).get("reply_markup"))
        self.assertIn("mb:deladdr:0", callbacks)
        self.assertIn("mb:deladdr:1", callbacks)

        # 点删除先出确认页，不直接删。
        update2 = make_update(callback_data="mb:deladdr:1")
        with patch.object(he, "delete_address") as mocked_delete:
            await he.inbox_callback(update2, context)
            mocked_delete.assert_not_called()
        self.assertIn("def456@mail.example.com", reply_texts(update2)[0])
        self.assertIn("mb:deladdr_yes:1", button_callbacks(
            reply_kwargs(update2).get("reply_markup")))

        update3 = make_update(callback_data="mb:deladdr_yes:1")
        with patch.object(he, "delete_address") as mocked_delete:
            await he.inbox_callback(update3, context)
        mocked_delete.assert_called_once_with(2)
        self.assertIn("已删除", reply_texts(update3)[0])

    async def test_toggle_notify(self):
        update = make_update(callback_data="mb:toggle_notify")
        cfg_off = configured_cfg(notify_enabled=False)
        cfg_on = configured_cfg(notify_enabled=True)
        with patch.object(he, "public_config",
                          side_effect=[cfg_off, cfg_on]), \
             patch.object(he, "update_inbox_config") as mocked_update:
            await he.inbox_callback(update, make_context())
        calls = [call.kwargs for call in mocked_update.call_args_list]
        self.assertIn({"notify_enabled": True, "chat_id": TEST_CHAT_ID},
                      calls)
        # 切换后回到主页。
        self.assertIn("Worker邮件", reply_texts(update)[0])


class TestInboxPollJob(AllowedUserTestCase):
    async def test_poll_pushes_code_dual_channel(self):
        mails = [{"id": 9, "address": "abc123@mail.example.com",
                  "source": "noreply@service.example.com",
                  "subject": "Your verification code",
                  "code": "654321",
                  "created_at": "2026-12-12T06:00:00Z",
                  "body_preview": "code is 654321"}]
        with patch.object(he, "poll_new_mails", return_value=mails), \
             patch.object(he, "load_inbox_config",
                          return_value={"chat_id": TEST_CHAT_ID,
                                        "notify_enabled": True}), \
             patch.object(bot_config, "TELEGRAM_BOT_TOKEN",
                          "123456:FAKE-TOKEN"), \
             patch.object(he, "send_telegram_message",
                          return_value=(True, "")) as mocked_tg, \
             patch.object(he, "send_bark",
                          return_value=(True, "")) as mocked_bark, \
             patch.object(he, "advance_last_mail_id") as mocked_advance:
            context = make_context()
            await he.inbox_poll_job(context)
        mocked_tg.assert_called_once()
        args, kwargs = mocked_tg.call_args
        self.assertEqual(args[0], "123456:FAKE-TOKEN")
        self.assertEqual(args[1], TEST_CHAT_ID)
        self.assertIn("验证码 654321 · abc123@mail.example.com", args[2])
        self.assertIn("```\n654321\n```", args[2])
        self.assertEqual(kwargs.get("parse_mode"), "Markdown")
        mocked_bark.assert_called_once()
        bark_args, bark_kwargs = mocked_bark.call_args
        self.assertEqual(
            bark_args[0], "验证码 654321 · abc123@mail.example.com")
        self.assertIn("noreply@service.example.com", bark_args[1])
        self.assertIn("Your verification code", bark_args[1])
        self.assertEqual(bark_kwargs.get("group"), "inbox")
        # Bark 带 copy=验证码（长按通知复制）。
        self.assertEqual(bark_kwargs.get("copy"), "654321")
        # TG 文本后附验证码二维码图。
        context.bot.send_photo.assert_awaited_once()
        photo_kwargs = context.bot.send_photo.await_args.kwargs
        self.assertEqual(photo_kwargs["chat_id"], TEST_CHAT_ID)
        self.assertTrue(
            photo_kwargs["photo"].getvalue().startswith(
                b"\x89PNG\r\n\x1a\n"))
        self.assertIn("654321", photo_kwargs["caption"])
        # 水位推送成功后才推进。
        mocked_advance.assert_called_once_with(9, worker_url=None)

    async def test_poll_no_new_mail_silent(self):
        with patch.object(he, "poll_new_mails", return_value=[]), \
             patch.object(he, "send_telegram_message") as mocked_tg, \
             patch.object(he, "send_bark") as mocked_bark:
            await he.inbox_poll_job(make_context())
        mocked_tg.assert_not_called()
        mocked_bark.assert_not_called()

    async def test_group_chat_id_never_gets_tg_or_photo(self):
        """配置里是群 chat_id（旧劫持残留）：TG 文本与二维码图
        都不发，只走 Bark；Bark 成功照样推进水位。"""
        mails = [{"id": 9, "address": "abc123@mail.example.com",
                  "source": "noreply@service.example.com",
                  "subject": "Your verification code",
                  "code": "654321", "body_preview": ""}]
        with patch.object(he, "poll_new_mails", return_value=mails), \
             patch.object(he, "load_inbox_config",
                          return_value={"chat_id": -100999,
                                        "notify_enabled": True}), \
             patch.object(he, "send_telegram_message") as mocked_tg, \
             patch.object(he, "send_bark",
                          return_value=(True, "")) as mocked_bark, \
             patch.object(he, "advance_last_mail_id") as mocked_advance:
            context = make_context()
            await he.inbox_poll_job(context)
        mocked_tg.assert_not_called()
        context.bot.send_photo.assert_not_awaited()
        mocked_bark.assert_called_once()
        mocked_advance.assert_called_once_with(9, worker_url=None)

    async def test_dual_channel_failure_keeps_watermark(self):
        """双通道都失败：不推进水位、不推后面的邮件，下一轮重试。"""
        mails = [{"id": 9, "address": "a@mail.example.com",
                  "code": "111111", "body_preview": ""},
                 {"id": 10, "address": "a@mail.example.com",
                  "code": "222222", "body_preview": ""}]
        with patch.object(he, "poll_new_mails", return_value=mails), \
             patch.object(he, "load_inbox_config",
                          return_value={"chat_id": TEST_CHAT_ID,
                                        "notify_enabled": True}), \
             patch.object(bot_config, "TELEGRAM_BOT_TOKEN",
                          "123456:FAKE-TOKEN"), \
             patch.object(he, "send_telegram_message",
                          return_value=(False, "boom")) as mocked_tg, \
             patch.object(he, "send_bark",
                          return_value=(False, "off")) as mocked_bark, \
             patch.object(he, "advance_last_mail_id") as mocked_advance:
            await he.inbox_poll_job(make_context())
        mocked_advance.assert_not_called()
        # 只尝试了第一封（Markdown + 纯文本各一次），第二封没推。
        self.assertEqual(mocked_tg.call_count, 2)
        mocked_bark.assert_called_once()


class TestGroupChatNoHijack(AllowedUserTestCase):
    """群聊菜单 53 只提示去私聊：不记录群 chat_id、不展示
    邮件/验证码/二维码、不生成/删除地址、不切通知开关。"""

    async def test_group_menu_does_not_record_chat_id(self):
        update = make_update()
        update.effective_chat.id = -100999
        update.effective_chat.type = "supergroup"
        with patch.object(he, "public_config",
                          return_value=configured_cfg()) as mocked_cfg, \
             patch.object(he, "update_inbox_config") as mocked_update:
            await he.handle_inbox(update, make_context())
        mocked_update.assert_not_called()
        mocked_cfg.assert_not_called()
        reply = update.effective_message.reply_text.call_args
        self.assertIn("私聊", reply.args[0])

    async def test_group_toggle_notify_keeps_chat_id(self):
        update = make_update(callback_data="mb:toggle_notify")
        update.effective_chat.id = -100999
        update.effective_chat.type = "group"
        with patch.object(he, "public_config",
                          return_value=configured_cfg()) as mocked_cfg, \
             patch.object(he, "update_inbox_config") as mocked_update:
            await he.inbox_callback(update, make_context())
        mocked_update.assert_not_called()
        mocked_cfg.assert_not_called()
        reply = update.effective_message.reply_text.call_args
        self.assertIn("私聊", reply.args[0])

    async def test_group_mails_callback_shows_nothing(self):
        update = make_update(callback_data="mb:mails")
        update.effective_chat.id = -100999
        update.effective_chat.type = "supergroup"
        with patch.object(he, "list_mails") as mocked_mails:
            await he.inbox_callback(update, make_context())
        mocked_mails.assert_not_called()
        reply = update.effective_message.reply_text.call_args
        self.assertIn("私聊", reply.args[0])
        update.effective_message.reply_photo.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
