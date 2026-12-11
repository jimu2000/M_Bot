#!/usr/bin/env python3
"""机器人端新功能测试：防火墙一键放行（菜单 48）、A1 跨账号体检
（菜单 49）、邮件域名（菜单 50）。

全部用 mock，不碰真实服务器、真实 OCI 与真实 Telegram。
测试数据只用占位符（203.0.113.x、ocid1...fake），绝不出现真实
IP / OCID / Token。

运行：python3 -m unittest tests.test_tgbot_firewall_a1_email -v
"""

import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import config as bot_config  # noqa: E402
import tgbot.handlers_extra as he  # noqa: E402
from tgbot.keyboards import ORACLE_MENU_ITEMS  # noqa: E402

TEST_USER_ID = 123
TEST_CHAT_ID = 456
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..fake"
FAKE_INSTANCE = "ocid1.instance.oc1..fake1"

FAKE_RUNNING = [
    {"id": FAKE_INSTANCE, "display-name": "ARM_2026-12-10",
     "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
     "public-ip": "203.0.113.10", "time-created": "2026-12-10T00:00:00Z"},
    {"id": "ocid1.instance.oc1..fake2", "display-name": "e2-test",
     "shape": "VM.Standard.E2.1.Micro", "lifecycle-state": "STOPPED",
     "public-ip": None, "time-created": "2026-12-10T00:00:00Z"},
]

FAKE_PREVIEW = {
    "already_allowed": False,
    "target_type": "security_list",
    "target_id": "ocid1.securitylist.oc1..fake",
    "rule": {"protocol": "tcp", "port_min": 8080, "port_max": 8080,
             "source": "0.0.0.0/0", "source-type": "CIDR_BLOCK",
             "description": "M_Bot 一键放行：8080/tcp"},
    "shared_warning": "注意：安全列表 / NSG 是共享的",
}


def make_update(callback_data=None, text=None):
    """mock Update：message 回复与 callback 应答都是 AsyncMock。"""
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
    context.bot.delete_message = AsyncMock()
    context.bot.edit_message_text = AsyncMock()
    return context


def reply_texts(update):
    """该 update 上 reply_text 被调过的所有文本（按顺序）。"""
    return [call.args[0]
            for call in update.effective_message.reply_text.call_args_list]


def reply_markup_of(update, index=-1):
    """该 update 上第 index 次 reply 的 reply_markup。"""
    calls = update.effective_message.reply_text.call_args_list
    if not calls:
        return None
    _args, kwargs = calls[index]
    return kwargs.get("reply_markup")


def button_texts(markup):
    """InlineKeyboardMarkup 里的全部按钮文字。"""
    if markup is None:
        return []
    return [btn.text for row in markup.inline_keyboard for btn in row]


def button_callbacks(markup):
    """InlineKeyboardMarkup 里的全部 callback_data。"""
    if markup is None:
        return []
    return [btn.callback_data for row in markup.inline_keyboard
            for btn in row]


class AllowedUserTestCase(unittest.IsolatedAsyncioTestCase):
    """白名单已设好（TEST_USER_ID 可用）的异步测试基类。"""

    def setUp(self):
        patcher = patch.object(bot_config, "ALLOWED_USER_IDS",
                               {TEST_USER_ID})
        patcher.start()
        self.addCleanup(patcher.stop)


class TestNewMenuItems(unittest.TestCase):
    """菜单 48/49/50 在 ORACLE_MENU_ITEMS 与 _DISPATCH 里。"""

    def test_menu_items_present(self):
        items = dict(ORACLE_MENU_ITEMS)
        self.assertEqual(items["firewall"], "48. 防火墙一键放行")
        self.assertEqual(items["a1audit"], "49. A1 跨账号体检")
        self.assertEqual(items["emaildomains"], "50. 邮件域名")

    def test_dispatch_routes_new_items(self):
        self.assertIs(he._DISPATCH["firewall"], he.handle_firewall)
        self.assertIs(he._DISPATCH["a1audit"], he.handle_a1_audit)
        self.assertIs(he._DISPATCH["emaildomains"],
                      he.handle_email_domains)

    def test_dispatch_returns_true(self):
        async def _fake(update, context):
            return None

        with patch.object(he, "handle_firewall", _fake):
            result = asyncio.run(he.dispatch_oracle_action(
                "firewall", make_update(), make_context()))
        self.assertTrue(result)


class TestBotFirewall(AllowedUserTestCase):
    """菜单 48：防火墙一键放行（机器人端）。"""

    async def test_handle_lists_running_instances_only(self):
        update = make_update()
        with patch.object(he, "list_instances",
                          return_value=FAKE_RUNNING):
            await he.handle_firewall(update, make_context())
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        buttons = button_texts(reply_markup_of(update))
        self.assertIn("ARM_2026-12-10", " ".join(buttons))
        self.assertNotIn("e2-test", " ".join(buttons))
        self.assertIn("fw:inst:0", button_callbacks(reply_markup_of(update)))

    async def test_no_running_instances(self):
        update = make_update()
        with patch.object(he, "list_instances", return_value=[]):
            await he.handle_firewall(update, make_context())
        self.assertIn("没有运行中", reply_texts(update)[0])

    async def test_pick_instance_prompts_port(self):
        update = make_update(callback_data="fw:inst:0")
        context = make_context()
        context.user_data["fw_instances"] = FAKE_RUNNING
        await he.firewall_callback(update, context)
        self.assertEqual(context.user_data["pending_input"]["kind"],
                         "fw_port")
        self.assertIn("端口号", reply_texts(update)[0])

    async def test_port_input_shows_source_kinds(self):
        update = make_update(text="8080")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "ARM_2026-12-10",
            "profile": "DEFAULT", "region": "ap-singapore-1"}
        context.user_data["pending_input"] = {"kind": "fw_port"}
        await he.text_input_callback(update, context)
        texts = button_texts(reply_markup_of(update))
        self.assertIn("当前浏览器 IP", texts)
        self.assertIn("全部（0.0.0.0/0）", texts)
        self.assertIn("本机（面板服务器出口 IP）", texts)
        self.assertIn("IP 段自定义", texts)
        self.assertEqual(context.user_data["pending_fw_allow"]["port"], 8080)

    async def test_bad_port_rejected(self):
        update = make_update(text="70000")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "x"}
        context.user_data["pending_input"] = {"kind": "fw_port"}
        await he.text_input_callback(update, context)
        self.assertIn("1–65535", reply_texts(update)[0])

    async def test_kind_all_shows_preview_with_open_warning(self):
        update = make_update(callback_data="fw:kind:all")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "ARM_2026-12-10",
            "port": 8080, "profile": "DEFAULT",
            "region": "ap-singapore-1"}
        with patch.object(he, "preview_allow",
                          return_value=FAKE_PREVIEW):
            await he.firewall_callback(update, context)
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("0.0.0.0/0", texts[0])
        self.assertIn("对全网放行", texts[0])
        self.assertIn("c:firewallallow:0",
                      button_callbacks(reply_markup_of(update)))

    async def test_kind_server_resolves_egress_ip(self):
        update = make_update(callback_data="fw:kind:server")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "ARM_2026-12-10",
            "port": 8080, "profile": "DEFAULT",
            "region": "ap-singapore-1"}
        preview = dict(FAKE_PREVIEW)
        preview["rule"] = dict(FAKE_PREVIEW["rule"],
                               source="203.0.113.99/32")
        with patch.object(he, "get_server_egress_ip",
                          return_value="203.0.113.99"), \
             patch.object(he, "preview_allow",
                          return_value=preview) as mocked_preview:
            await he.firewall_callback(update, context)
        mocked_preview.assert_called_once()
        self.assertEqual(
            mocked_preview.call_args.kwargs.get("source")
            or mocked_preview.call_args[1].get("source"),
            "203.0.113.99/32")
        self.assertIn("203.0.113.99/32", reply_texts(update)[0])

    async def test_browser_ip_input_validates(self):
        update = make_update(text="not-an-ip")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "x",
            "port": 8080, "source_kind": "browser"}
        context.user_data["pending_input"] = {"kind": "fw_browser_ip"}
        await he.text_input_callback(update, context)
        self.assertIn("❌", reply_texts(update)[0])

    async def test_custom_cidr_input_goes_to_preview(self):
        update = make_update(text="203.0.113.0/24")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "x",
            "port": 8080, "source_kind": "custom"}
        context.user_data["pending_input"] = {"kind": "fw_cidr"}
        preview = dict(FAKE_PREVIEW)
        preview["rule"] = dict(FAKE_PREVIEW["rule"],
                               source="203.0.113.0/24")
        with patch.object(he, "preview_allow", return_value=preview):
            await he.text_input_callback(update, context)
        self.assertIn("203.0.113.0/24", reply_texts(update)[0])

    async def test_confirm_executes_allow(self):
        update = make_update(callback_data="c:firewallallow:0")
        context = make_context()
        context.user_data["pending_fw_allow"] = {
            "instance_id": FAKE_INSTANCE, "instance_name": "x",
            "port": 8080, "source_kind": "all", "source": "0.0.0.0/0",
            "profile": "DEFAULT", "region": "ap-singapore-1"}
        result = {"already_allowed": False,
                  "rule": {"protocol": "tcp", "port_min": 8080,
                           "port_max": 8080, "source": "0.0.0.0/0",
                           "source-type": "CIDR_BLOCK",
                           "description": "M_Bot 一键放行：8080/tcp"}}
        with patch.object(he, "allow_port",
                          return_value=result) as mocked:
            handled = await he.handle_confirm("firewallallow", "0",
                                              update, context)
        self.assertTrue(handled)
        mocked.assert_called_once()
        self.assertIn("已放行", reply_texts(update)[0])
        self.assertNotIn("pending_fw_allow", context.user_data)


class TestBotA1Audit(AllowedUserTestCase):
    """菜单 49：A1 跨账号体检与批量降配（机器人端）。"""

    FAKE_AUDIT = {
        "summary": {"total_accounts": 2, "over_accounts": 1},
        "accounts": [
            {"profile": "DEFAULT", "profileLabel": "新加坡", "ok": True,
             "usedOcpu": 4, "capOcpu": 4, "usedMem": 24, "capMem": 24,
             "over": False, "instances": []},
            {"profile": "ACCOUNT2", "profileLabel": "圣何塞", "ok": True,
             "usedOcpu": 6, "capOcpu": 4, "usedMem": 36, "capMem": 24,
             "over": True, "instances": []},
        ],
    }

    async def test_audit_shows_summary_and_downscale_button(self):
        update = make_update()
        with patch.object(he, "audit_all_accounts",
                          return_value=self.FAKE_AUDIT):
            await he.handle_a1_audit(update, make_context())
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("2 个账号", texts[0])
        self.assertIn("1 个超配", texts[0])
        self.assertIn("圣何塞", texts[0])
        callbacks = button_callbacks(reply_markup_of(update))
        self.assertIn("a1:down:ACCOUNT2", callbacks)
        self.assertNotIn("a1:down:DEFAULT", callbacks)

    async def test_downscale_button_shows_plan_and_confirm(self):
        update = make_update(callback_data="a1:down:ACCOUNT2")
        context = make_context()
        context.user_data["a1_audit"] = self.FAKE_AUDIT
        raw_instances = [
            {"id": "ocid1.instance.oc1..fake1", "display-name": "a1-1",
             "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
             "shape-config": {"ocpus": 4, "memory-in-gbs": 24}},
            {"id": "ocid1.instance.oc1..fake2", "display-name": "a1-2",
             "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
             "shape-config": {"ocpus": 2, "memory-in-gbs": 12}},
        ]
        with patch.object(he, "_a1_audit_resolver",
                          return_value=(MagicMock(), FAKE_COMPARTMENT)), \
             patch.object(he, "_a1_audit_list_instances",
                          return_value=raw_instances):
            await he.a1_audit_callback(update, context)
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("确认批量降配", texts[0])
        self.assertIn("a1-1", texts[0])
        self.assertIn("c:a1downscale:0",
                      button_callbacks(reply_markup_of(update)))
        self.assertEqual(
            context.user_data["pending_a1_downscale"]["profile"],
            "ACCOUNT2")

    async def test_confirm_starts_background_downscale(self):
        update = make_update(callback_data="c:a1downscale:0")
        context = make_context()
        plan = {"feasible": True, "actions": [
            {"instance_id": FAKE_INSTANCE, "name": "a1-1",
             "from_ocpu": 4, "from_memory_gb": 24,
             "to_ocpu": 2, "to_memory_gb": 12}]}
        context.user_data["pending_a1_downscale"] = {
            "profile": "ACCOUNT2", "plan": plan, "chat_id": TEST_CHAT_ID}
        started = {}

        class _FakeThread:
            def __init__(self, target=None, args=(), daemon=None):
                started["target"] = target
                started["args"] = args

            def start(self):
                started["started"] = True

        with patch.object(bot_config, "TELEGRAM_BOT_TOKEN",
                          "123456:FAKE-TOKEN"), \
             patch.object(he.threading, "Thread", _FakeThread):
            handled = await he.handle_confirm("a1downscale", "0",
                                              update, context)
        self.assertTrue(handled)
        self.assertTrue(started.get("started"))
        self.assertEqual(started["args"][0], "ACCOUNT2")
        self.assertIn("已开始", reply_texts(update)[0])
        self.assertIn("Telegram 与 Bark", reply_texts(update)[0])
        self.assertNotIn("pending_a1_downscale", context.user_data)

    def test_run_downscale_bot_notifies_dual(self):
        """后台线程跑完调 notify_dual（TG + Bark），resize 走 bot 的 cli。"""
        plan = {"actions": [
            {"instance_id": FAKE_INSTANCE, "name": "a1-1",
             "from_ocpu": 4, "from_memory_gb": 24,
             "to_ocpu": 2, "to_memory_gb": 12}]}
        notified = {}

        def _fake_execute(plan_arg, resize_fn, notify=None, **kwargs):
            resize_fn(FAKE_INSTANCE, 2, 12)
            if notify is not None:
                notify("📉 A1 批量降配完成", "成功 1 台")

        with patch.object(he, "execute_downscale_plan",
                          side_effect=_fake_execute), \
             patch.object(he, "resize_instance") as mocked_resize, \
             patch.object(he, "notify_dual") as mocked_notify, \
             patch.object(bot_config, "get_oci_client",
                          return_value=MagicMock()):
            he._run_a1_downscale_bot("ACCOUNT2", plan,
                                     "123456:FAKE-TOKEN", TEST_CHAT_ID)
        mocked_resize.assert_called_once()
        mocked_notify.assert_called_once()
        args, kwargs = mocked_notify.call_args
        self.assertEqual(args[0], "123456:FAKE-TOKEN")
        self.assertEqual(args[1], TEST_CHAT_ID)
        self.assertEqual(kwargs.get("group"), "a1-downscale")
        notified["ok"] = True
        self.assertTrue(notified["ok"])


class TestBotEmailDomains(AllowedUserTestCase):
    """菜单 50：邮件域名管理（机器人端）。"""

    FAKE_DOMAINS = [
        {"id": "ocid1.emaildomain.oc1..fake1", "name": "mail.example.com",
         "lifecycle-state": "ACTIVE"},
    ]

    async def test_handle_lists_domains(self):
        update = make_update()
        with patch.object(he, "list_email_domains",
                          return_value=self.FAKE_DOMAINS):
            await he.handle_email_domains(update, make_context())
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("共 1 个域名", texts[0])
        buttons = button_texts(reply_markup_of(update))
        self.assertIn("📧 mail.example.com", buttons)
        callbacks = button_callbacks(reply_markup_of(update))
        self.assertIn("em:new", callbacks)
        self.assertIn("em:detail:0", callbacks)

    async def test_detail_shows_dkim_status(self):
        update = make_update(callback_data="em:detail:0")
        context = make_context()
        context.user_data["em_domains"] = self.FAKE_DOMAINS
        status = {"domain": self.FAKE_DOMAINS[0],
                  "dkims": [{"id": "d1", "selector": "mbot-ab12cd34",
                             "lifecycle-state": "ACTIVE"}],
                  "active_dkim": {"id": "d1", "selector": "mbot-ab12cd34",
                                  "lifecycle-state": "ACTIVE"}}
        with patch.object(he, "get_dkim_status", return_value=status):
            await he.email_domains_callback(update, context)
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("mbot-ab12cd34", texts[0])
        self.assertIn("em:del:0",
                      button_callbacks(reply_markup_of(update)))

    async def test_new_domain_creates_dkim_and_shows_dns(self):
        update = make_update(text="mail.example.com")
        context = make_context()
        context.user_data["pending_input"] = {"kind": "em_domain"}
        dkim = {"id": "d1", "name": "mbot-ab12cd34",
                "lifecycle-state": "ACTIVE",
                "dns-subdomain-name": "mbot-ab12cd34._domainkey",
                "cname-record-value": "mbot-ab12cd34.dkim.example.com",
                "txt-record-value": ""}
        with patch.object(he, "create_email_domain",
                          return_value=self.FAKE_DOMAINS[0]), \
             patch.object(he, "ensure_dkim",
                          return_value=(dkim, True)):
            await he.text_input_callback(update, context)
        texts = reply_texts(update)
        self.assertEqual(len(texts), 1)
        self.assertIn("已创建", texts[0])
        self.assertIn("选择器 mbot-ab12cd34", texts[0])
        self.assertIn("mbot-ab12cd34", texts[0])
        self.assertIn("CNAME", texts[0])

    async def test_bad_domain_rejected(self):
        update = make_update(text="not a domain!!")
        context = make_context()
        context.user_data["pending_input"] = {"kind": "em_domain"}
        await he.text_input_callback(update, context)
        self.assertIn("域名格式不对", reply_texts(update)[0])

    async def test_confirm_deletes_domain(self):
        update = make_update(callback_data="c:delemaildomain:0")
        context = make_context()
        context.user_data["em_domains"] = self.FAKE_DOMAINS
        context.user_data["pending_email_domain"] = {
            "domain_id": "ocid1.emaildomain.oc1..fake1",
            "name": "mail.example.com"}
        with patch.object(he, "list_email_domains",
                          return_value=self.FAKE_DOMAINS), \
             patch.object(he, "delete_email_domain") as mocked_delete:
            handled = await he.handle_confirm("delemaildomain", "0",
                                              update, context)
        self.assertTrue(handled)
        mocked_delete.assert_called_once()
        self.assertIn("已删除", reply_texts(update)[0])
        self.assertNotIn("pending_email_domain", context.user_data)

    async def test_delete_missing_domain_skips(self):
        update = make_update(callback_data="c:delemaildomain:0")
        context = make_context()
        context.user_data["pending_email_domain"] = {
            "domain_id": "ocid1.emaildomain.oc1..fake1",
            "name": "mail.example.com"}
        with patch.object(he, "list_email_domains", return_value=[]), \
             patch.object(he, "delete_email_domain") as mocked_delete:
            handled = await he.handle_confirm("delemaildomain", "0",
                                              update, context)
        self.assertTrue(handled)
        mocked_delete.assert_not_called()
        self.assertIn("已不存在", reply_texts(update)[0])


if __name__ == "__main__":
    unittest.main()
