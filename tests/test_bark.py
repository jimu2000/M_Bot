#!/usr/bin/env python3
"""Bark 通知模块（tgbot/bark.py）与设置菜单的单元测试。

加密用真实 cryptography/openssl 对照（不发真实请求）；
send_bark 的 HTTP 层全部 mock；设置菜单的配置读写 patch
到内存，不碰真实 bark.json。
"""

import base64
import io
import json
import os
import socket
import ssl
import stat
import string
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from unittest.mock import AsyncMock, MagicMock, patch

from tgbot import bark as bark_mod
from tgbot import config as bot_config
import tgbot.handlers_extra as he

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321
TEST_KEY = "K" * 32
TEST_URL = "https://api.day.app/AbCdEfGh12345678/"
TEST_IV = "Iv1234567890AbCd"


def make_update(callback_data=None, text=None):
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    if text is not None:
        update.effective_message.text = text
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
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
    return context


def reply_text_of(update):
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


class TestEncryptPayload(unittest.TestCase):

    def test_matches_openssl(self):
        """cryptography 加密结果与 openssl 命令行逐字节一致。"""
        payload = json.dumps(
            {"title": "测试", "body": "中文 body", "level": "active",
             "group": "m-bot"}, ensure_ascii=False).encode("utf-8")
        ct, iv = bark_mod.encrypt_payload(payload, TEST_KEY, TEST_IV)
        enc = subprocess.run(
            ["openssl", "enc", "-aes-256-cbc",
             "-K", TEST_KEY.encode().hex(),
             "-iv", TEST_IV.encode().hex()],
            input=payload, capture_output=True)
        self.assertEqual(
            ct, base64.b64encode(enc.stdout).decode("ascii"))
        self.assertEqual(iv, TEST_IV)

    def test_random_iv_is_16_ascii(self):
        ct, iv = bark_mod.encrypt_payload(b"hello", TEST_KEY)
        self.assertEqual(len(iv), 16)
        self.assertTrue(all(c.isascii() and c.isalnum() for c in iv))
        self.assertTrue(ct)

    def test_bad_key_length_raises(self):
        with self.assertRaises(ValueError):
            bark_mod.encrypt_payload(b"hello", "short")
        with self.assertRaises(ValueError):
            bark_mod.encrypt_payload(b"hello", "K" * 31)

    def test_bad_iv_length_raises(self):
        with self.assertRaises(ValueError):
            bark_mod.encrypt_payload(b"hello", TEST_KEY, "short")


class TestGenerateBarkKey(unittest.TestCase):
    """自动生成 Bark Key（v1.12.0）：32 位 hex + 二维码。"""

    def test_length_32_hex(self):
        key = bark_mod.generate_bark_key()
        self.assertEqual(len(key), 32)
        self.assertTrue(all(c in string.hexdigits for c in key))

    def test_unique(self):
        keys = {bark_mod.generate_bark_key() for _ in range(100)}
        self.assertEqual(len(keys), 100)

    def test_usable_as_encrypt_key(self):
        key = bark_mod.generate_bark_key()
        ct, iv = bark_mod.encrypt_payload(b"hello", key)
        self.assertTrue(ct)
        self.assertEqual(len(iv), 16)

    def test_qr_png_is_valid_png(self):
        png = bark_mod.make_key_qr_png("a" * 32)
        self.assertIsNotNone(png)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(png), 100)

    def test_qr_png_differs_per_key(self):
        self.assertNotEqual(bark_mod.make_key_qr_png("a" * 32),
                            bark_mod.make_key_qr_png("b" * 32))

    def test_qr_png_without_segno_returns_none(self):
        with patch.dict(sys.modules, {"segno": None}):
            self.assertIsNone(bark_mod.make_key_qr_png("a" * 32))


class TestBarkConfig(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "bark.json")

    def test_save_load_roundtrip(self):
        cfg = {"url": TEST_URL, "key": TEST_KEY, "enabled": True,
               "chat_id": TEST_CHAT_ID}
        bark_mod.save_bark_config(cfg, self.path)
        loaded = bark_mod.load_bark_config(self.path)
        self.assertEqual(loaded, cfg)

    def test_saved_file_is_0600(self):
        bark_mod.save_bark_config(
            {"url": TEST_URL, "key": TEST_KEY, "enabled": False}, self.path)
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_missing_file_uses_env_defaults(self):
        with patch.dict(os.environ, {"MBOT_BARK_URL": TEST_URL,
                                     "MBOT_BARK_KEY": TEST_KEY}):
            cfg = bark_mod.load_bark_config(self.path)
        self.assertEqual(cfg["url"], TEST_URL)
        self.assertEqual(cfg["key"], TEST_KEY)
        self.assertFalse(cfg["enabled"])
        self.assertIsNone(cfg["chat_id"])

    def test_corrupt_file_returns_defaults(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        cfg = bark_mod.load_bark_config(self.path)
        self.assertEqual(cfg["url"], "")
        self.assertFalse(cfg["enabled"])

    def test_file_values_override_env(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"url": "https://example.com/x/",
                       "key": "E" * 32, "enabled": True}, f)
        with patch.dict(os.environ, {"MBOT_BARK_URL": TEST_URL,
                                     "MBOT_BARK_KEY": TEST_KEY}):
            cfg = bark_mod.load_bark_config(self.path)
        self.assertEqual(cfg["url"], "https://example.com/x/")
        self.assertTrue(cfg["enabled"])

    def test_bark_configured(self):
        self.assertTrue(bark_mod.bark_configured(
            {"url": TEST_URL, "key": TEST_KEY}))
        self.assertFalse(bark_mod.bark_configured(
            {"url": TEST_URL, "key": "short"}))
        self.assertFalse(bark_mod.bark_configured(
            {"url": "", "key": TEST_KEY}))


class TestMaskBarkUrl(unittest.TestCase):

    def test_masks_key_in_path(self):
        masked = bark_mod.mask_bark_url(TEST_URL)
        self.assertIn("api.day.app", masked)
        self.assertNotIn("AbCdEfGh12345678", masked)
        self.assertTrue(masked.endswith("5678"))

    def test_empty_returns_not_set(self):
        self.assertEqual(bark_mod.mask_bark_url(""), "未设置")


class TestSendBark(unittest.TestCase):

    def _ok_response(self):
        resp = MagicMock()
        resp.read.return_value = b'{"code": 200, "message": "success"}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_disabled_returns_error(self):
        ok, err = bark_mod.send_bark(
            "t", "b", config={"url": TEST_URL, "key": TEST_KEY,
                             "enabled": False})
        self.assertFalse(ok)
        self.assertIn("未开启", err)

    def test_unconfigured_returns_error(self):
        ok, err = bark_mod.send_bark(
            "t", "b", config={"url": "", "key": "", "enabled": True})
        self.assertFalse(ok)
        self.assertIn("未配置", err)

    def test_success_posts_ciphertext_and_iv(self):
        captured = {}
        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["data"] = req.data.decode("ascii")
            return self._ok_response()
        with patch.object(bark_mod, "_open_no_redirect",
                          side_effect=fake_urlopen):
            ok, err = bark_mod.send_bark(
                "标题", "正文", config={"url": TEST_URL, "key": TEST_KEY,
                                       "enabled": True})
        self.assertTrue(ok, err)
        self.assertEqual(captured["url"], TEST_URL)
        self.assertIn("ciphertext=", captured["data"])
        self.assertIn("iv=", captured["data"])
        # The ciphertext must not contain the plaintext title / body / Key. 密文里不能出现明文标题/正文/Key。
        self.assertNotIn("标题", captured["data"])
        self.assertNotIn("正文", captured["data"])
        self.assertNotIn(TEST_KEY, captured["data"])

    def test_url_included_in_payload_when_passed(self):
        """传 url 时 payload 里带 url（点通知打开该链接）。"""
        login_url = "https://panel.example.com/login?token=" + "abc123"
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                "t", "b", url=login_url,
                config={"url": TEST_URL, "key": TEST_KEY, "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertEqual(payload["url"], login_url)
        self.assertEqual(payload["title"], "t")
        self.assertEqual(payload["body"], "b")
        self.assertEqual(payload["group"], bark_mod.BARK_GROUP)

    def test_url_absent_from_payload_when_not_passed(self):
        """不传 url 时 payload 里不含 url 键（现有调用行为不变）。"""
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                "t", "b", config={"url": TEST_URL, "key": TEST_KEY,
                                  "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertNotIn("url", payload)

    def test_copy_included_in_payload_when_passed(self):
        """传 copy 时 payload 带 copy（长按通知复制验证码）。"""
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                "t", "b", copy="654321",
                config={"url": TEST_URL, "key": TEST_KEY, "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertEqual(payload["copy"], "654321")

    def test_copy_absent_from_payload_when_not_passed(self):
        """不传 copy 时 payload 不含 copy 键（现有调用行为不变）。"""
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                "t", "b", config={"url": TEST_URL, "key": TEST_KEY,
                                  "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertNotIn("copy", payload)

    def test_payload_body_drops_duplicate_title_line(self):
        """Bark payload：body 首行恰等于 title 时去掉该行（真跑验证）。
        2026-12-08 用户在 Bark 历史里看到开机成功、DD 完成两条的
        标题都出现两次，就是 body 首行与 title 字段重复。"""
        title = "🎉 恭喜，开机成功！"
        body = title + "\n账号：圣何塞\ncpu类型：ARM"
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                title, body, config={"url": TEST_URL, "key": TEST_KEY,
                                     "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertEqual(payload["title"], title)
        self.assertEqual(payload["body"], "账号：圣何塞\ncpu类型：ARM")
        self.assertNotIn(title, payload["body"])

    def test_payload_body_unchanged_when_first_line_differs(self):
        """首行不是标题时 payload 原样不动（登录码路径不受影响）。"""
        title = "M_Bot 面板登录"
        body = "验证码：123456，5 分钟内有效。\n点这里直接登录：https://x/"
        with patch.object(bark_mod, "encrypt_payload",
                          return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            ok, err = bark_mod.send_bark(
                title, body, config={"url": TEST_URL, "key": TEST_KEY,
                                     "enabled": True})
        self.assertTrue(ok, err)
        payload = json.loads(mock_enc.call_args[0][0].decode("utf-8"))
        self.assertEqual(payload["title"], title)
        self.assertEqual(payload["body"], body)

    def test_non_200_code_returns_error(self):
        resp = MagicMock()
        resp.read.return_value = b'{"code": 400, "message": "bad key"}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        with patch.object(bark_mod, "_open_no_redirect",
                          return_value=resp):
            ok, err = bark_mod.send_bark(
                "t", "b", config={"url": TEST_URL, "key": TEST_KEY,
                                 "enabled": True})
        self.assertFalse(ok)
        self.assertIn("400", err)

    def test_test_push_ignores_switch(self):
        with patch.object(bark_mod, "_open_no_redirect",
                          return_value=self._ok_response()):
            ok, err = bark_mod.send_bark_test(
                config={"url": TEST_URL, "key": TEST_KEY, "enabled": False})
        self.assertTrue(ok, err)

    def test_test_push_requires_config(self):
        ok, err = bark_mod.send_bark_test(
            config={"url": "", "key": "", "enabled": False})
        self.assertFalse(ok)
        self.assertIn("未配置", err)


class TestStripDuplicateTitle(unittest.TestCase):
    """_strip_duplicate_title：Bark body 首行恰等于 title 时去掉该行。"""

    def test_strips_first_line_when_it_equals_title(self):
        body = bark_mod._strip_duplicate_title(
            "🎉 恭喜，开机成功！",
            "🎉 恭喜，开机成功！\n账号：圣何塞\ncpu类型：ARM")
        self.assertEqual(body, "账号：圣何塞\ncpu类型：ARM")

    def test_leaves_body_alone_when_first_line_differs(self):
        body = bark_mod._strip_duplicate_title(
            "M_Bot 面板登录",
            "验证码：123456，5 分钟内有效。\n点这里直接登录：https://x/")
        self.assertEqual(
            body, "验证码：123456，5 分钟内有效。\n点这里直接登录：https://x/")

    def test_leaves_body_alone_when_body_equals_title(self):
        # body 只有标题本身：不动，不留空正文。
        self.assertEqual(
            bark_mod._strip_duplicate_title("标题", "标题"), "标题")

    def test_title_with_colon_not_stripped(self):
        # 首行是标题 + 全角冒号（GFW 汇总正文的写法）：不是恰等于，不动。
        body = bark_mod._strip_duplicate_title(
            "🛡️ GFW 检查完成", "🛡️ GFW 检查完成：\n\n✅ 实例：正常")
        self.assertEqual(body, "🛡️ GFW 检查完成：\n\n✅ 实例：正常")

    def test_empty_title_or_non_string_body_unchanged(self):
        self.assertEqual(
            bark_mod._strip_duplicate_title("", "标题\n正文"),
            "标题\n正文")
        self.assertIsNone(
            bark_mod._strip_duplicate_title("标题", None))


class _FakeSocket:
    """http.client 可用的假 socket：记下发出的字节，makefile 吐出
    预设的 HTTP 响应（v2.32.4 回归测试用，不做真实网络）。"""

    def __init__(self, response_bytes):
        self._response_bytes = response_bytes
        self.sent = b""

    def makefile(self, mode, *args, **kwargs):
        return io.BytesIO(self._response_bytes)

    def sendall(self, data):
        self.sent += data

    def setsockopt(self, *args):
        pass

    def settimeout(self, *args):
        pass

    def close(self):
        pass


class TestOpenNoRedirectHttps(unittest.TestCase):
    """v2.32.4 回归测试：HTTPS 分支必须真的构造出连接。

    v2.29.2 的 bug：server_hostname 传给了 HTTPSConnection 构造器，
    构造器不接受该参数，每次 Bark 发送都在构造时抛 TypeError。
    旧测试没抓到——TestSendBark 全程 patch 掉 _open_no_redirect，
    test_audit_20261130_group_b 只测了 http 分支（MagicMock 假连接）。
    本组测试走真实 _PinnedHTTPSConnection + 真实 http.client 的
    request/getresponse，只在 socket/TLS 层用假对象。
    """

    def test_https_connection_constructor_rejects_server_hostname(self):
        """先立规矩：标准库 HTTPSConnection 构造器确实不接受
        server_hostname（这就是 v2.29.2 的 bug 根源）。"""
        with self.assertRaises(TypeError):
            import http.client
            http.client.HTTPSConnection(
                "192.0.2.1", 443, timeout=5,
                context=ssl.create_default_context(),
                server_hostname="api.day.app")

    def test_pinned_connection_tcp_to_ip_tls_sni_to_domain(self):
        """_PinnedHTTPSConnection：TCP 打钉死的 IP，TLS SNI 用原域名。"""
        mock_context = MagicMock()
        wrapped = MagicMock()
        mock_context.wrap_socket.return_value = wrapped
        raw_sock = MagicMock()
        with patch("tgbot.bark.socket.create_connection",
                   return_value=raw_sock) as mock_create:
            conn = bark_mod._PinnedHTTPSConnection(
                "192.0.2.1", 443, timeout=5, context=mock_context,
                server_hostname="api.day.app")
            conn.connect()
        # TCP 连的是钉死的 IP，不是域名（DNS 重绑定翻转不到连接目标）。
        mock_create.assert_called_once_with(("192.0.2.1", 443), 5, None)
        # TLS 握手的 SNI/证书校验用原域名。
        mock_context.wrap_socket.assert_called_once_with(
            raw_sock, server_hostname="api.day.app")
        self.assertIs(conn.sock, wrapped)

    def test_open_no_redirect_https_end_to_end(self):
        """_open_no_redirect 的 https 全程：构造成功、请求发出、
        响应读回；且 TCP 走 IP、SNI 走域名、Host 头走域名。"""
        body = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Connection: close\r\n\r\n"
                b'{"code": 200, "message": "success"}')
        raw_sock = _FakeSocket(body)
        tls_sock = _FakeSocket(body)
        mock_context = MagicMock()
        mock_context.wrap_socket.return_value = tls_sock
        req = urllib.request.Request(
            "https://api.day.app/AbCdEfGh12345678/",
            data=b"ciphertext=xx&iv=yy", method="POST")
        with patch("web.security.resolve_validated_ips",
                   return_value=["192.0.2.1"]), \
                patch("tgbot.bark.socket.create_connection",
                      return_value=raw_sock) as mock_create, \
                patch("tgbot.bark.ssl.create_default_context",
                      return_value=mock_context):
            resp = bark_mod._open_no_redirect(req)
            result = resp.read()
            resp.close()
        mock_create.assert_called_once_with(("192.0.2.1", 443), 15, None)
        mock_context.wrap_socket.assert_called_once_with(
            raw_sock, server_hostname="api.day.app")
        self.assertEqual(
            result, b'{"code": 200, "message": "success"}')
        sent = tls_sock.sent.decode("ascii")
        self.assertIn("POST /AbCdEfGh12345678/ HTTP/1.1", sent)
        self.assertIn("Host: api.day.app", sent)
        self.assertIn("ciphertext=xx&iv=yy", sent)

    def test_open_no_redirect_https_redirect_refused(self):
        """https 分支同样不跟随重定向（3xx 抛 HTTPError）。"""
        body = (b"HTTP/1.1 302 Found\r\nLocation: https://evil.example.com/"
                b"\r\nConnection: close\r\n\r\n")
        raw_sock = _FakeSocket(body)
        tls_sock = _FakeSocket(body)
        mock_context = MagicMock()
        mock_context.wrap_socket.return_value = tls_sock
        req = urllib.request.Request(
            "https://api.day.app/AbCdEfGh12345678/",
            data=b"a=b", method="POST")
        with patch("web.security.resolve_validated_ips",
                   return_value=["192.0.2.1"]), \
                patch("tgbot.bark.socket.create_connection",
                      return_value=raw_sock), \
                patch("tgbot.bark.ssl.create_default_context",
                      return_value=mock_context):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                bark_mod._open_no_redirect(req)
        self.assertEqual(ctx.exception.code, 302)
        self.assertIn("不跟随重定向", str(ctx.exception))
        # 只发了一次请求，绝不请求重定向目标。
        self.assertEqual(tls_sock.sent.count(b"POST "), 1)


class TestFmtBarkSettings(unittest.TestCase):

    def test_unconfigured(self):
        text = he.fmt_bark_settings({"url": "", "key": "", "enabled": False})
        self.assertIn("已关闭", text)
        self.assertIn("未设置", text)
        self.assertIn("先设置", text)

    def test_configured_disabled(self):
        text = he.fmt_bark_settings({"url": TEST_URL, "key": TEST_KEY,
                                     "enabled": False})
        self.assertIn("已关闭", text)
        self.assertIn("api.day.app", text)
        self.assertNotIn(TEST_KEY, text)
        self.assertNotIn("AbCdEfGh12345678", text)
        self.assertIn("打开开关", text)

    def test_enabled(self):
        text = he.fmt_bark_settings({"url": TEST_URL, "key": TEST_KEY,
                                     "enabled": True})
        self.assertIn("已开启", text)
        self.assertIn("同时推到 Bark 和 Telegram", text)


class BarkHandlerTestCase(unittest.IsolatedAsyncioTestCase):
    """设置菜单 handler 测试：配置读写 patch 到内存。"""

    def setUp(self):
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)
        self.cfg = {"url": "", "key": "", "enabled": False, "chat_id": None}
        self._load = patch.object(
            he, "load_bark_config",
            side_effect=lambda: dict(self.cfg))
        self._load.start()
        self.addCleanup(self._load.stop)
        self._save = patch.object(
            he, "save_bark_config",
            side_effect=lambda c, path=None: self.cfg.update(c))
        self._save.start()
        self.addCleanup(self._save.stop)
        self._prompts = patch.object(
            he, "_delete_tracked_prompts", new=AsyncMock())
        self._prompts.start()
        self.addCleanup(self._prompts.stop)


class TestBarkCallback(BarkHandlerTestCase):

    async def test_url_prompt_sets_pending_input(self):
        update = make_update("bark:url")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertEqual(context.user_data.get("pending_input"),
                         {"kind": "bark_url"})
        self.assertIn("Bark 推送地址", reply_text_of(update))

    async def test_key_prompt_sets_pending_input(self):
        update = make_update("bark:key")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertEqual(context.user_data.get("pending_input"),
                         {"kind": "bark_key"})
        self.assertIn("32 位", reply_text_of(update))

    async def test_test_push_success(self):
        update = make_update("bark:test")
        context = make_context()
        with patch.object(he, "send_bark_test", return_value=(True, "")):
            await he.bark_callback(update, context)
        self.assertIn("已发出", reply_text_of(update))

    async def test_test_push_failure(self):
        update = make_update("bark:test")
        context = make_context()
        with patch.object(he, "send_bark_test",
                          return_value=(False, "Bark 地址或加密 Key 未配置")):
            await he.bark_callback(update, context)
        self.assertIn("失败", reply_text_of(update))

    async def test_toggle_without_config_refused(self):
        update = make_update("bark:toggle")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertIn("还没配齐", reply_text_of(update))
        self.assertFalse(self.cfg["enabled"])

    async def test_toggle_with_config_flips(self):
        self.cfg.update({"url": TEST_URL, "key": TEST_KEY})
        update = make_update("bark:toggle")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertTrue(self.cfg["enabled"])
        self.assertIn("已开启", reply_text_of(update))
        update2 = make_update("bark:toggle")
        await he.bark_callback(update2, context)
        self.assertFalse(self.cfg["enabled"])

    async def test_cancel_input_clears_pending(self):
        update = make_update("bark:cancel_input")
        context = make_context()
        context.user_data["pending_input"] = {"kind": "bark_url"}
        await he.bark_callback(update, context)
        self.assertNotIn("pending_input", context.user_data)
        self.assertIn("Bark 通知设置", reply_text_of(update))

    async def test_genkey_shows_confirmation(self):
        update = make_update("bark:genkey")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertIn("确定生成新的", reply_text_of(update))
        self.assertEqual(self.cfg["key"], "")  # Only shows the confirmation page; the config is unchanged. 只出确认页，不改配置。
        kwargs = update.effective_message.reply_text.await_args_list[-1][1]
        markup = kwargs.get("reply_markup")
        callbacks = [b.callback_data for row in markup.inline_keyboard
                     for b in row]
        self.assertIn("bark:genkey:go", callbacks)
        self.assertIn("bark:genkey:cancel", callbacks)

    async def test_genkey_go_saves_and_shows_key_once(self):
        update = make_update("bark:genkey:go")
        context = make_context()
        context.bot.send_photo = AsyncMock()
        await he.bark_callback(update, context)
        key = self.cfg["key"]
        self.assertEqual(len(key), 32)
        text = reply_text_of(update)
        self.assertIn(key, text)  # Only shown this once. 只显示这一次。
        self.assertIn("扫", text)
        context.bot.send_photo.assert_awaited_once()
        photo_kwargs = context.bot.send_photo.await_args[1]
        self.assertEqual(photo_kwargs["chat_id"], TEST_CHAT_ID)
        self.assertTrue(photo_kwargs["photo"].getvalue().startswith(
            b"\x89PNG"))

    async def test_genkey_go_photo_failure_still_shows_key(self):
        update = make_update("bark:genkey:go")
        context = make_context()
        context.bot.send_photo = AsyncMock(
            side_effect=RuntimeError("boom"))
        await he.bark_callback(update, context)
        self.assertEqual(len(self.cfg["key"]), 32)
        self.assertIn(self.cfg["key"], reply_text_of(update))

    async def test_genkey_cancel_returns_to_settings(self):
        update = make_update("bark:genkey:cancel")
        context = make_context()
        await he.bark_callback(update, context)
        self.assertIn("Bark 通知设置", reply_text_of(update))
        self.assertEqual(self.cfg["key"], "")


class TestBarkInputHandlers(BarkHandlerTestCase):

    async def test_url_input_valid_saves(self):
        update = make_update(text=TEST_URL)
        context = make_context()
        await he._handle_bark_url_input(update, context, TEST_URL)
        self.assertEqual(self.cfg["url"], TEST_URL)
        self.assertIn("已保存", reply_text_of(update))
        self.assertNotIn("AbCdEfGh12345678", reply_text_of(update))

    async def test_url_input_invalid_rejected(self):
        update = make_update(text="not-a-url")
        context = make_context()
        await he._handle_bark_url_input(update, context, "not-a-url")
        self.assertEqual(self.cfg["url"], "")
        self.assertIn("格式不正确", reply_text_of(update))

    async def test_key_input_valid_saves_without_echo(self):
        update = make_update(text=TEST_KEY)
        context = make_context()
        await he._handle_bark_key_input(update, context, TEST_KEY)
        self.assertEqual(self.cfg["key"], TEST_KEY)
        self.assertIn("已保存", reply_text_of(update))
        self.assertNotIn(TEST_KEY, reply_text_of(update))

    async def test_key_input_wrong_length_rejected(self):
        update = make_update(text="short")
        context = make_context()
        await he._handle_bark_key_input(update, context, "short")
        self.assertEqual(self.cfg["key"], "")
        self.assertIn("32 位", reply_text_of(update))

    async def test_handle_bark_shows_settings(self):
        self.cfg.update({"url": TEST_URL, "key": TEST_KEY, "enabled": True})
        update = make_update("o:bark")
        context = make_context()
        await he.handle_bark(update, context)
        text = reply_text_of(update)
        self.assertIn("Bark 通知设置", text)
        self.assertIn("已开启", text)

    async def test_dispatch_bark_returns_true(self):
        update = make_update("o:bark")
        context = make_context()
        self.assertTrue(await he.dispatch_oracle_action("bark", update,
                                                         context))

    async def test_menu_states_bark(self):
        self.cfg.update({"url": TEST_URL, "key": TEST_KEY, "enabled": True})
        context = make_context()
        with patch.object(he, "load_traffic_guard", return_value={}), \
                patch.object(he, "load_keepalive", return_value={}):
            states = he.get_menu_states(context)
        self.assertTrue(states["bark"])
        self.cfg["enabled"] = False
        with patch.object(he, "load_traffic_guard", return_value={}), \
                patch.object(he, "load_keepalive", return_value={}):
            states = he.get_menu_states(context)
        self.assertFalse(states["bark"])


if __name__ == "__main__":
    unittest.main()
