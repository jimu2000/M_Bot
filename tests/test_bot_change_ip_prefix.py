#!/usr/bin/env python3
"""机器人端换 IP 撞段的单元测试（async，全部用 mock）。

覆盖（v2.39.0 撞段，机器人端与面板同步）：
  - 前缀输入解析：合法 CIDR / 段前缀通过、非法保持等待、空 / "-"
    / "跳过" 回到单换确认页；
  - 重试次数解析：默认 10、非法保持等待、越界（1–200 以外）拒绝；
  - 段快捷按钮：有段列表时按钮出现（最多 10 个、已排序），点段按钮
    后 prefix 被置上并进入重试步骤；空列表 / 模块未落地 / 拉取失败
    时无按钮、手动输入照常；
  - 区域不写死：非三主区（eu-frankfurt-1）与虚构新区域
    （xx-newregion-1）同样能列出该区域的段按钮，region 运行时传入；
  - 确认执行：change_public_ip 被调时 prefix / max_retries 正确透传；
    返回 dict 时命中 / 未命中两种文案；字符串返回值兼容单换；
    执行完 pending_changeip 被清理（无论成败）；
  - 手动输入与按钮选择走同一确认路径（段选择 → 次数 → 确认 → 执行）。

共享模块 oci.public_ip_ranges 已落地（get_oci_segments(cache_path,
region)，返回已排序的 IPv4 CIDR 列表，失败返回 []、绝不抛异常）；
测试用注入 sys.modules 的假模块控制其返回值，模块缺失的用例则把
sys.modules 里的对应项置 None 来模拟 import 失败。
"""

import os
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import tgbot.handlers_extra as he
from tgbot import config as bot_config

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321

FAKE_INSTANCE = {"id": "ocid1.instance.oc1..aaaa",
                 "display-name": "test-a1"}
FAKE_SEGMENTS = ["129.150.48.0/24", "140.238.0.0/16", "129.150.1.0/24"]
EXPECTED_CACHE_PATH = os.path.join(he.PROJECT_ROOT, "web", "data",
                                   "oci_ip_ranges.json")


def make_update(text=None, callback_data=None):
    """mock Update：reply_text / query.answer / query.edit_message_text
    都是 AsyncMock；text 非空时模拟用户发的文字消息。"""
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
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    context.bot.edit_message_text = AsyncMock()
    return context


def _last_text(mock):
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[2] if len(args) > 2 else None


def _all_texts(mock):
    return [args[2] for args, _kwargs in mock.await_args_list
            if len(args) > 2]


def _last_markup(mock):
    if not mock.await_args_list:
        return None
    _args, kwargs = mock.await_args_list[-1]
    return kwargs.get("reply_markup")


def _callback_data_list(markup):
    out = []
    if markup is None:
        return out
    for row in markup.inline_keyboard:
        for btn in row:
            out.append(btn.callback_data)
    return out


def _button_texts(markup):
    out = []
    if markup is None:
        return out
    for row in markup.inline_keyboard:
        for btn in row:
            out.append(btn.text)
    return out


class TestIsValidIpPrefix(unittest.TestCase):
    """_is_valid_ip_prefix：两种写法（段前缀 / CIDR）与非法输入。"""

    def test_valid_dotted_prefix(self):
        for prefix in ("129.150.48.", "129.150.48", "129.150", "129.",
                       "129.150.48.1"):
            self.assertTrue(he._is_valid_ip_prefix(prefix), prefix)

    def test_valid_cidr(self):
        for prefix in ("129.150.48.0/24", "10.0.0.0/8"):
            self.assertTrue(he._is_valid_ip_prefix(prefix), prefix)

    def test_invalid(self):
        for prefix in ("abc", "999.1.1.", "129.150.48.0/33",
                       "129.150.48.0/24x", "", "   ", "2001:db8::/32",
                       "129.150.48.0/-1", "129.150.48.0/24/25",
                       "129..150.", "1.2.3.4.5"):
            self.assertFalse(he._is_valid_ip_prefix(prefix), prefix)


class ChangeipTestCase(unittest.IsolatedAsyncioTestCase):
    """公共 setUp：白名单放行、mock _reply / run_sync / cli / 实例。"""

    def setUp(self):
        sys.modules.pop("oci.public_ip_ranges", None)
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)

        self.context = make_context()
        self.context.user_data["instances"] = [dict(FAKE_INSTANCE)]
        self.context.user_data["pending_idx"] = "0"

        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self._cli_patch = patch.object(he, "get_cli",
                                       return_value=self.cli)
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)
        self._comp_patch = patch.object(he, "get_compartment",
                                        return_value="ocid1.compartment.oc1..comp")
        self._comp_patch.start()
        self.addCleanup(self._comp_patch.stop)
        self._resolve_patch = patch.object(he, "resolve_instance",
                                           return_value=dict(FAKE_INSTANCE))
        self._resolve_patch.start()
        self.addCleanup(self._resolve_patch.stop)
        self._profile_patch = patch.object(he, "validate_current_profile",
                                           return_value=None)
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)

        self.reply_mock = AsyncMock()
        self._reply_patch = patch.object(he, "_reply", self.reply_mock)
        self._reply_patch.start()
        self.addCleanup(self._reply_patch.stop)
        self.prompt_mock = AsyncMock()
        self._prompt_patch = patch.object(he, "_reply_prompt",
                                          self.prompt_mock)
        self._prompt_patch.start()
        self.addCleanup(self._prompt_patch.stop)

        self.change_result = {"new_ip": "129.150.48.77", "attempts": 1,
                              "matched": True}
        self.change_error = None
        # run_sync(send_bark, ...) 的调用记录（撞中 Bark 断言用）。
        self.bark_calls = []
        self.run_sync_mock = AsyncMock(side_effect=self._fake_run_sync)
        self._run_patch = patch.object(he, "run_sync", self.run_sync_mock)
        self._run_patch.start()
        self.addCleanup(self._run_patch.stop)

        self.tasks = MagicMock()
        self.tasks.register.return_value = "bot-change-ip-1"
        self.tasks.stop_event.return_value = MagicMock()
        self.tasks.tasks_file = None
        self.tasks.get.return_value = None
        self._tasks_patch = patch.object(he, "TASKS", self.tasks)
        self._tasks_patch.start()
        self.addCleanup(self._tasks_patch.stop)

    async def _fake_run_sync(self, func, *args, **kwargs):
        name = getattr(func, "__name__", "")
        if name == "get_public_ip":
            return "1.2.3.4"
        if name == "get_oci_segments":
            return func(*args, **kwargs)
        if name == "send_bark":
            # 撞中 Bark：只记调用，不真发。
            self.bark_calls.append((args, kwargs))
            return (True, "")
        if name == "change_public_ip":
            if self.change_error is not None:
                raise self.change_error
            return self.change_result
        return func(*args, **kwargs)

    def _install_fake_segments(self, segments=None, side_effect=None):
        """往 sys.modules 注入假的 oci.public_ip_ranges 模块。"""
        fake = types.ModuleType("oci.public_ip_ranges")
        mock_fn = MagicMock()
        if side_effect is not None:
            mock_fn.side_effect = side_effect
        else:
            mock_fn.return_value = list(segments or [])
        mock_fn.__name__ = "get_oci_segments"
        fake.get_oci_segments = mock_fn
        sys.modules["oci.public_ip_ranges"] = fake
        self.addCleanup(sys.modules.pop, "oci.public_ip_ranges", None)
        return mock_fn

    def _change_call(self):
        """run_sync 里调 change_public_ip 的那一次调用（args, kwargs）。"""
        for args, kwargs in self.run_sync_mock.await_args_list:
            if args and args[0] is he.change_public_ip:
                return args, kwargs
        return None, None

    async def _send_text(self, text, kind, **pending_extra):
        """模拟用户在 pending_input kind 下发一条文字。"""
        self.context.user_data["pending_input"] = {"kind": kind, "idx": "0"}
        self.context.user_data.update(pending_extra)
        await he.text_input_callback(make_update(text=text), self.context)


class TestChangeipPrompt(ChangeipTestCase):
    """handle_changeip_prompt：确认按钮 + 段快捷按钮。"""

    async def test_segments_buttons_shown(self):
        mock_fn = self._install_fake_segments(FAKE_SEGMENTS)
        await he.handle_changeip_prompt(make_update(), self.context)
        text = _last_text(self.reply_mock)
        self.assertIn("本区域", text)
        self.assertIn("ap-singapore-1", text)
        markup = _last_markup(self.reply_mock)
        # 段按字符串排序后挂按钮：确认单换 + 3 段 + 取消。
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "cip:0", "cip:1", "cip:2", "x"])
        self.assertEqual(_button_texts(markup)[1:4],
                         ["🎯 129.150.1.0/24", "🎯 129.150.48.0/24",
                          "🎯 140.238.0.0/16"])
        self.assertEqual(self.context.user_data["pending_changeip_segments"],
                         ["129.150.1.0/24", "129.150.48.0/24",
                          "140.238.0.0/16"])
        self.assertEqual(self.context.user_data["pending_changeip"],
                         {"idx": "0"})
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_prefix", "idx": "0"})
        mock_fn.assert_called_once_with(EXPECTED_CACHE_PATH,
                                        "ap-singapore-1")

    async def test_segments_capped_at_10_sorted(self):
        segments = [f"10.0.{n}.0/24" for n in range(12, 0, -1)]
        self._install_fake_segments(segments)
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        callbacks = _callback_data_list(markup)
        self.assertEqual(len(callbacks), 12)  # 确认 + 10 段 + 取消
        self.assertEqual(callbacks[1:11],
                         [f"cip:{n}" for n in range(10)])
        self.assertEqual(
            self.context.user_data["pending_changeip_segments"],
            sorted(segments)[:10])

    async def test_no_segments_no_buttons(self):
        self._install_fake_segments([])
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "x"])
        self.assertNotIn("pending_changeip_segments",
                         self.context.user_data)
        self.assertNotIn("本区域", _last_text(self.reply_mock))

    async def test_segments_module_missing(self):
        # 共享模块尚未落地 / import 失败：无按钮、只走手动输入，流程不堵。
        # sys.modules 里对应项置 None 可模拟 import 失败（ImportError）。
        sys.modules["oci.public_ip_ranges"] = None
        self.addCleanup(sys.modules.pop, "oci.public_ip_ranges", None)
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "x"])
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_prefix", "idx": "0"})

    async def test_segments_fetch_failure(self):
        self._install_fake_segments(
            side_effect=RuntimeError("清单拉取失败"))
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "x"])

    async def test_non_main_region(self):
        # 非三主区（法兰克福）：region 运行时传入，同样列出段按钮。
        self.cli.region = "eu-frankfurt-1"
        mock_fn = self._install_fake_segments(
            ["130.61.0.0/16", "130.61.1.0/24"])
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "cip:0", "cip:1", "x"])
        self.assertIn("eu-frankfurt-1", _last_text(self.reply_mock))
        mock_fn.assert_called_once_with(EXPECTED_CACHE_PATH,
                                        "eu-frankfurt-1")

    async def test_fictional_new_region(self):
        # 虚构新区域：代码里没有任何区域清单/校验，传参即识别。
        self.cli.region = "xx-newregion-1"
        mock_fn = self._install_fake_segments(["192.0.2.0/24"])
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "cip:0", "x"])
        self.assertIn("xx-newregion-1", _last_text(self.reply_mock))
        mock_fn.assert_called_once_with(EXPECTED_CACHE_PATH,
                                        "xx-newregion-1")

    async def test_region_without_segments(self):
        # 区域不在清单里：共享模块返回 []，只走手动输入，不报错。
        self.cli.region = "xx-nowhere-1"
        self._install_fake_segments([])
        await he.handle_changeip_prompt(make_update(), self.context)
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["c:changeip:0", "x"])


class TestChangeipPrefixInput(ChangeipTestCase):
    """text_input_callback 的 changeip_prefix 分支。"""

    async def test_valid_cidr(self):
        await self._send_text("129.150.48.0/24", "changeip_prefix")
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "129.150.48.0/24")
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_retries", "idx": "0"})
        self.assertIn("129.150.48.0/24", _last_text(self.prompt_mock))

    async def test_valid_dotted_prefix(self):
        await self._send_text("129.150.48.", "changeip_prefix")
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "129.150.48.")
        self.assertEqual(self.context.user_data["pending_input"]["kind"],
                         "changeip_retries")

    async def test_invalid_stays_waiting(self):
        await self._send_text("abc", "changeip_prefix")
        self.assertIn("格式不对", _last_text(self.reply_mock))
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_prefix", "idx": "0"})
        self.assertNotIn("prefix",
                         self.context.user_data.get("pending_changeip", {}))

    async def test_skip_dash_returns_to_confirm(self):
        with patch.object(he, "handle_changeip_prompt",
                          new=AsyncMock()) as prompt:
            await self._send_text("-", "changeip_prefix")
        prompt.assert_awaited_once()
        self.assertNotIn("pending_input", self.context.user_data)

    async def test_skip_word_returns_to_confirm(self):
        with patch.object(he, "handle_changeip_prompt",
                          new=AsyncMock()) as prompt:
            await self._send_text("跳过", "changeip_prefix")
        prompt.assert_awaited_once()
        self.assertNotIn("pending_input", self.context.user_data)


class TestChangeipRetriesInput(ChangeipTestCase):
    """text_input_callback 的 changeip_retries 分支。"""

    def _set_prefix_state(self):
        self.context.user_data["pending_changeip"] = {
            "idx": "0", "prefix": "129.150.48.0/24"}

    async def test_default_empty(self):
        self._set_prefix_state()
        await self._send_text("", "changeip_retries")
        self.assertEqual(
            self.context.user_data["pending_changeip"]["max_retries"], 10)
        self.assertNotIn("pending_input", self.context.user_data)
        text = _last_text(self.reply_mock)
        self.assertIn("129.150.48.0/24", text)
        self.assertIn("10", text)
        self.assertIn("c:changeip:0",
                      _callback_data_list(_last_markup(self.reply_mock)))

    async def test_explicit_number(self):
        self._set_prefix_state()
        await self._send_text("5", "changeip_retries")
        self.assertEqual(
            self.context.user_data["pending_changeip"]["max_retries"], 5)
        self.assertIn("5", _last_text(self.reply_mock))

    async def test_explicit_150_within_new_limit(self):
        # 上限 50→200（v2.43.7）：150 在新上限内须接受，旧上限下会被拒。
        self._set_prefix_state()
        await self._send_text("150", "changeip_retries")
        self.assertEqual(
            self.context.user_data["pending_changeip"]["max_retries"], 150)
        self.assertNotIn("pending_input", self.context.user_data)

    async def test_invalid_stays_waiting(self):
        self._set_prefix_state()
        await self._send_text("abc", "changeip_retries")
        self.assertIn("1–200", _last_text(self.reply_mock))
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_retries", "idx": "0"})
        self.assertNotIn("max_retries",
                         self.context.user_data["pending_changeip"])

    async def test_out_of_range_low(self):
        self._set_prefix_state()
        await self._send_text("0", "changeip_retries")
        self.assertEqual(self.context.user_data["pending_input"]["kind"],
                         "changeip_retries")

    async def test_out_of_range_high(self):
        self._set_prefix_state()
        await self._send_text("201", "changeip_retries")
        self.assertEqual(self.context.user_data["pending_input"]["kind"],
                         "changeip_retries")


class TestChangeipSegmentCallback(ChangeipTestCase):
    """changeip_segment_callback：点段按钮选 prefix。"""

    def _set_segment_state(self):
        self.context.user_data["pending_changeip"] = {"idx": "0"}
        self.context.user_data["pending_changeip_segments"] = [
            "129.150.1.0/24", "129.150.48.0/24", "140.238.0.0/16"]
        self.context.user_data["pending_input"] = {
            "kind": "changeip_prefix", "idx": "0"}

    async def test_pick_segment(self):
        self._set_segment_state()
        await he.changeip_segment_callback(
            make_update(callback_data="cip:1"), self.context)
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "129.150.48.0/24")
        self.assertEqual(self.context.user_data["pending_input"],
                         {"kind": "changeip_retries", "idx": "0"})
        self.assertIn("129.150.48.0/24", _last_text(self.prompt_mock))

    async def test_pick_first_and_last(self):
        self._set_segment_state()
        await he.changeip_segment_callback(
            make_update(callback_data="cip:0"), self.context)
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "129.150.1.0/24")
        self._set_segment_state()
        await he.changeip_segment_callback(
            make_update(callback_data="cip:2"), self.context)
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "140.238.0.0/16")

    async def test_expired_index(self):
        self._set_segment_state()
        await he.changeip_segment_callback(
            make_update(callback_data="cip:99"), self.context)
        self.assertIn("已过期", _last_text(self.reply_mock))
        self.assertNotIn("prefix",
                         self.context.user_data["pending_changeip"])
        self.assertEqual(self.context.user_data["pending_input"]["kind"],
                         "changeip_prefix")

    async def test_bad_data(self):
        self._set_segment_state()
        await he.changeip_segment_callback(
            make_update(callback_data="cip:x"), self.context)
        self.assertIn("已过期", _last_text(self.reply_mock))
        self.assertNotIn("prefix",
                         self.context.user_data["pending_changeip"])

    async def test_no_segments_stored(self):
        self.context.user_data["pending_changeip"] = {"idx": "0"}
        await he.changeip_segment_callback(
            make_update(callback_data="cip:0"), self.context)
        self.assertIn("已过期", _last_text(self.reply_mock))


class TestChangeipConfirm(ChangeipTestCase):
    """_handle_confirm_inner 的 changeip 分支：执行与清理。"""

    async def _confirm(self):
        await he._handle_confirm_inner("changeip", "0", make_update(),
                                       self.context)

    async def test_prefix_hit(self):
        self.context.user_data["pending_changeip"] = {
            "idx": "0", "prefix": "129.150.48.0/24", "max_retries": 5}
        self.change_result = {"new_ip": "129.150.48.77", "attempts": 3,
                              "matched": True,
                              "old_ip": "203.0.113.10"}
        await self._confirm()
        _args, kwargs = self._change_call()
        self.assertEqual(kwargs.get("prefix"), "129.150.48.0/24")
        self.assertEqual(kwargs.get("max_retries"), 5)
        self.assertIn("stop_event", kwargs)
        self.tasks.register.assert_called_once_with(
            "change-ip", detail=f"实例 {FAKE_INSTANCE['id']} 换公网 IP",
            label=f"换 IP · {FAKE_INSTANCE['id']}")
        texts = _all_texts(self.reply_mock)
        self.assertTrue(any("正在更换" in t and "最多 5 次" in t
                            for t in texts))
        # 进行中消息挂「⛔ 停止更换」按钮（复用任务取消回调）。
        markup = _last_markup(self.reply_mock)
        self.assertEqual(_callback_data_list(markup),
                         ["t:cancel:bot-change-ip-1"])
        self.assertTrue(any("停止更换" in t for t in _button_texts(markup)))
        # 结果原地编辑进行中消息，不新发一条。
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("已撞中目标段", e_kwargs["text"])
        self.assertIn("129.150.48.77", e_kwargs["text"])
        self.assertIsNone(e_kwargs["reply_markup"])
        self.assertNotIn("pending_changeip", self.context.user_data)
        # 撞中：TG 由原地编辑覆盖，只补一条 Bark（双通道另一路），
        # 同一 hit 只发一次，含实例名、旧 IP → 新 IP、尝试次数。
        self.assertEqual(len(self.bark_calls), 1)
        (title, body), _kw = self.bark_calls[0]
        self.assertIn("test-a1", title)
        self.assertIn("已撞中目标段", title)
        self.assertIn("203.0.113.10", body)
        self.assertIn(self.change_result["new_ip"], body)
        self.assertIn("3", body)

    async def test_prefix_miss(self):
        self.context.user_data["pending_changeip"] = {
            "idx": "0", "prefix": "129.150.48.0/24", "max_retries": 10}
        self.change_result = {"new_ip": "140.238.9.9", "attempts": 10,
                              "matched": False}
        await self._confirm()
        texts = _all_texts(self.reply_mock)
        self.assertTrue(any("正在更换" in t for t in texts))
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("仍未撞中", e_kwargs["text"])
        self.assertIn("129.150.48.0/24", e_kwargs["text"])
        self.assertIn("140.238.9.9", e_kwargs["text"])
        self.assertNotIn("pending_changeip", self.context.user_data)
        # 未撞中不发 Bark。
        self.assertEqual(self.bark_calls, [])

    async def test_stopped_result_marks_cancelled(self):
        self.context.user_data["pending_changeip"] = {
            "idx": "0", "prefix": "203.0.113.0/24", "max_retries": 5}
        self.change_result = {"new_ip": "1.2.3.4", "attempts": 2,
                              "matched": False, "stopped": True,
                              "cancelled": True}
        await self._confirm()
        self.tasks.update.assert_any_call(
            "bot-change-ip-1", status="cancelled",
            detail="换 IP 已在轮次之间停止，当前 IP 保留。")
        # 停止结果原地编辑进行中消息（带当前 IP 与已尝试次数），
        # 不新发一条“已停止”消息。
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("已停止更换", e_kwargs["text"])
        self.assertIn("1.2.3.4", e_kwargs["text"])
        self.assertIn("2", e_kwargs["text"])
        self.assertNotIn("pending_changeip", self.context.user_data)

    async def test_single_change_unchanged(self):
        # 直接点确认单换：没有 pending_changeip，行为与原来一致。
        self.context.user_data.pop("pending_changeip", None)
        self.change_result = {"new_ip": "8.8.8.8", "attempts": 1,
                              "matched": True}
        await self._confirm()
        _args, kwargs = self._change_call()
        self.assertIsNone(kwargs.get("prefix"))
        self.assertEqual(kwargs.get("max_retries"), 10)
        texts = _all_texts(self.reply_mock)
        self.assertEqual(len(texts), 1)
        self.assertIn("正在更换", texts[0])
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("已换 IP", e_kwargs["text"])
        self.assertIn("8.8.8.8", e_kwargs["text"])
        self.assertNotIn("pending_changeip", self.context.user_data)
        # 单换（无目标段）不发 Bark。
        self.assertEqual(self.bark_calls, [])

    async def test_string_result_compat(self):
        # 旧版核心返回纯字符串：当单换结果兼容。
        self.context.user_data.pop("pending_changeip", None)
        self.change_result = "9.9.9.9"
        await self._confirm()
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("9.9.9.9", e_kwargs["text"])
        self.assertIn("已换 IP", e_kwargs["text"])

    async def test_failure_clears_pending(self):
        self.context.user_data["pending_changeip"] = {
            "idx": "0", "prefix": "129.150.48.0/24", "max_retries": 3}
        self.change_error = RuntimeError("OCI boom")
        await self._confirm()
        self.assertNotIn("pending_changeip", self.context.user_data)
        self.assertTrue(self.reply_mock.await_count >= 1)

    async def test_cancel_callback_skips_reply_for_tracked_progress(self):
        # 点「⛔ 停止更换」：任务取消成功且本聊天有进行中消息时，
        # 不再另发一条“已取消”；换 IP 流程会在停下后原地编辑那条消息。
        self.tasks.get.return_value = {
            "kind": "change-ip", "label": "换 IP · x"}
        self.tasks.cancel.return_value = True
        self.context.user_data["changeip_progress"] = {
            "task_id": "bot-change-ip-1", "chat_id": 1, "message_id": 7}
        await he.task_cancel_callback(
            make_update(callback_data="t:cancel:bot-change-ip-1"),
            self.context)
        self.tasks.cancel.assert_called_once_with("bot-change-ip-1")
        self.reply_mock.assert_not_awaited()

    async def test_cancel_callback_replies_without_progress(self):
        # 没有进行中消息可编辑时（网页发起的换 IP），照常发一条确认。
        self.tasks.get.return_value = {
            "kind": "change-ip", "label": "换 IP · x"}
        self.tasks.cancel.return_value = True
        await he.task_cancel_callback(
            make_update(callback_data="t:cancel:bot-change-ip-1"),
            self.context)
        self.assertIn("已取消", _last_text(self.reply_mock))

    async def test_cancel_callback_not_running_for_changeip(self):
        # 换 IP 任务已结束时再点停止：回“没有正在进行的换 IP”。
        self.tasks.get.return_value = {
            "kind": "change-ip", "label": "换 IP · x"}
        self.tasks.cancel.return_value = False
        await he.task_cancel_callback(
            make_update(callback_data="t:cancel:bot-change-ip-1"),
            self.context)
        self.assertIn("没有正在进行的换 IP", _last_text(self.reply_mock))


class TestSegmentToConfirmFlow(ChangeipTestCase):
    """手动输入与按钮选择走同一确认路径：段选择 → 次数 → 确认 → 执行。"""

    async def test_button_flow_reaches_same_confirm(self):
        self.context.user_data["pending_changeip"] = {"idx": "0"}
        self.context.user_data["pending_changeip_segments"] = [
            "129.150.48.0/24", "140.238.0.0/16"]
        self.context.user_data["pending_input"] = {
            "kind": "changeip_prefix", "idx": "0"}
        # 1. 点段按钮选 prefix。
        await he.changeip_segment_callback(
            make_update(callback_data="cip:0"), self.context)
        self.assertEqual(
            self.context.user_data["pending_changeip"]["prefix"],
            "129.150.48.0/24")
        # 2. 回复重试次数 3，进带参数的确认。
        await self._send_text("3", "changeip_retries",
                              pending_changeip=self.context.user_data[
                                  "pending_changeip"])
        self.assertEqual(
            self.context.user_data["pending_changeip"]["max_retries"], 3)
        markup = _last_markup(self.reply_mock)
        self.assertIn("c:changeip:0", _callback_data_list(markup))
        # 3. 点确认执行：参数透传，命中后清理。
        self.change_result = {"new_ip": "129.150.48.55", "attempts": 2,
                              "matched": True}
        await he._handle_confirm_inner("changeip", "0", make_update(),
                                       self.context)
        _args, kwargs = self._change_call()
        self.assertEqual(kwargs.get("prefix"), "129.150.48.0/24")
        self.assertEqual(kwargs.get("max_retries"), 3)
        edit = self.context.bot.edit_message_text
        edit.assert_awaited_once()
        _e_args, e_kwargs = edit.await_args
        self.assertIn("已撞中目标段", e_kwargs["text"])
        self.assertNotIn("pending_changeip", self.context.user_data)


if __name__ == "__main__":
    unittest.main()
