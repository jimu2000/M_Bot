#!/usr/bin/env python3
"""收信邮箱模块（tgbot/inbox.py）单元测试。

HTTP 层全部 mock tgbot.inbox._urlopen，不发真实请求；
配置读写 patch 到临时目录，不碰真实 inbox.json。
"""

import base64
import io
import json
import os
import stat
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest.mock import patch

from tgbot import config as bot_config
from tgbot import inbox

TEST_URL = "https://mail.example.com"
TEST_PASSWORD = "test-admin-password"
TEST_CFG = {
    "worker_url": TEST_URL,
    "admin_password": TEST_PASSWORD,
    "domains": ["example.com", "example.org"],
    "notify_enabled": True,
    "chat_id": 123456,
    "last_mail_id": 0,
}


class FakeResponse:
    def __init__(self, payload, status=200):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload)
        self._body = str(payload).encode("utf-8")
        self.status = status

    def read(self, amt=-1):
        if amt is None or amt < 0:
            return self._body
        return self._body[:amt]

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWorker:
    """按 (method, path) 路由的假 Worker，记录每个请求。"""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def urlopen(self, req, timeout=None):
        parsed = urllib.parse.urlparse(req.full_url)
        record = {
            "method": req.get_method(),
            "path": parsed.path,
            "query": urllib.parse.parse_qs(parsed.query),
            "headers": req.headers,
            "timeout": timeout,
            "body": json.loads(req.data.decode("utf-8"))
            if req.data else None,
        }
        self.requests.append(record)
        handler = self.routes.get((record["method"], record["path"]))
        if handler is None:
            raise AssertionError(
                f"未预期的请求：{record['method']} {record['path']}")
        if isinstance(handler, Exception):
            raise handler
        if callable(handler):
            handler = handler(record)
        if isinstance(handler, FakeResponse):
            return handler
        return FakeResponse(handler)


def mail_row(mail_id, code="483920", metadata=None):
    return {
        "id": mail_id,
        "source": "sender@example.net",
        "address": "abc123@example.com",
        "raw": (
            "From: sender@example.net\r\n"
            "Subject: Login\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"\r\nYour verification code is {code}."),
        "metadata": metadata,
        "created_at": "2026-01-01 00:00:00",
    }


class InboxTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(bot_config, "DATA_DIR", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.config_path = os.path.join(self.tmp.name, "inbox.json")


class TestConfig(InboxTestCase):

    def test_defaults_when_missing(self):
        cfg = inbox.load_inbox_config()
        self.assertEqual(cfg["worker_url"], "")
        self.assertEqual(cfg["admin_password"], "")
        self.assertEqual(cfg["domains"], [])
        self.assertFalse(cfg["notify_enabled"])
        self.assertIsNone(cfg["chat_id"])
        self.assertEqual(cfg["last_mail_id"], 0)
        self.assertFalse(inbox.inbox_configured(cfg))

    def test_save_load_roundtrip_and_mode_0600(self):
        saved = inbox.save_inbox_config(dict(TEST_CFG))
        self.assertEqual(saved["worker_url"], TEST_URL)
        mode = stat.S_IMODE(os.stat(self.config_path).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = inbox.load_inbox_config()
        self.assertEqual(loaded, saved)
        self.assertTrue(inbox.inbox_configured(loaded))

    def test_worker_url_trailing_slash_stripped(self):
        saved = inbox.save_inbox_config(
            {**TEST_CFG, "worker_url": TEST_URL + "/"})
        self.assertEqual(saved["worker_url"], TEST_URL)

    def test_invalid_worker_url_rejected(self):
        with self.assertRaises(inbox.InboxError):
            inbox.save_inbox_config(
                {**TEST_CFG, "worker_url": "mail.example.com"})
        self.assertFalse(os.path.exists(self.config_path))

    def test_update_merges_fields(self):
        inbox.save_inbox_config(dict(TEST_CFG))
        updated = inbox.update_inbox_config(notify_enabled=False,
                                            last_mail_id=42)
        self.assertFalse(updated["notify_enabled"])
        self.assertEqual(updated["last_mail_id"], 42)
        self.assertEqual(updated["admin_password"], TEST_PASSWORD)
        self.assertEqual(inbox.load_inbox_config()["last_mail_id"], 42)

    def test_public_config_never_contains_password(self):
        public = inbox.public_config(dict(TEST_CFG))
        self.assertEqual(
            set(public),
            {"worker_url", "domains", "notify_enabled",
             "password_set", "configured"})
        self.assertTrue(public["password_set"])
        self.assertTrue(public["configured"])
        self.assertNotIn(TEST_PASSWORD, json.dumps(public))

    def test_public_config_unconfigured(self):
        public = inbox.public_config({})
        self.assertFalse(public["password_set"])
        self.assertFalse(public["configured"])


class TestUnconfigured(InboxTestCase):

    def test_api_functions_raise_without_config(self):
        with patch("tgbot.inbox._urlopen") as urlopen:
            for call in (
                    lambda: inbox.create_address(cfg={}),
                    lambda: inbox.list_addresses(cfg={}),
                    lambda: inbox.delete_address(1, cfg={}),
                    lambda: inbox.list_mails(cfg={}),
                    lambda: inbox.delete_mail(1, cfg={}),
                    lambda: inbox.fetch_domains(cfg={}),
                    lambda: inbox.test_connection(cfg={}),
                    lambda: inbox.create_address(
                        cfg={"worker_url": TEST_URL}),
                    lambda: inbox.create_address(
                        cfg={"admin_password": TEST_PASSWORD})):
                with self.assertRaises(inbox.InboxError):
                    call()
            urlopen.assert_not_called()

    def test_poll_silent_when_unconfigured_or_disabled(self):
        with patch("tgbot.inbox._urlopen") as urlopen:
            self.assertEqual(inbox.poll_new_mails(cfg={}), [])
            disabled = {**TEST_CFG, "notify_enabled": False}
            self.assertEqual(inbox.poll_new_mails(cfg=disabled), [])
            urlopen.assert_not_called()


class TestExtractCode(unittest.TestCase):

    def test_metadata_dict_priority(self):
        metadata = {"ai_extract": {"type": "auth_code",
                                   "result": "112233"}}
        self.assertEqual(
            inbox.extract_code("验证码是 999999", metadata), "112233")

    def test_metadata_json_string(self):
        metadata = json.dumps(
            {"ai_extract": {"type": "auth_code", "result": "445566"}})
        self.assertEqual(inbox.extract_code("", metadata), "445566")

    def test_metadata_non_auth_type_falls_back(self):
        metadata = {"ai_extract": {"type": "link",
                                   "result": "https://example.com"}}
        self.assertEqual(
            inbox.extract_code("验证码：778899", metadata), "778899")

    def test_chinese_keyword(self):
        self.assertEqual(
            inbox.extract_code("您的验证码是 483920，10 分钟内有效"),
            "483920")

    def test_code_before_keyword(self):
        self.assertEqual(
            inbox.extract_code("483920 是您的验证码，请勿泄露"),
            "483920")

    def test_english_keyword(self):
        self.assertEqual(
            inbox.extract_code("Your verification code is 902104."),
            "902104")
        self.assertEqual(inbox.extract_code("OTP: 135790"), "135790")

    def test_alphanumeric_code_near_keyword(self):
        self.assertEqual(
            inbox.extract_code("Your code: A3F9K2"), "A3F9K2")

    def test_split_digits_code(self):
        self.assertEqual(
            inbox.extract_code("验证码 123-456"), "123456")

    def test_standalone_six_digits(self):
        self.assertEqual(
            inbox.extract_code("请在页面输入 654321 完成登录"),
            "654321")

    def test_year_and_date_excluded(self):
        self.assertIsNone(inbox.extract_code("Copyright 2026"))
        self.assertIsNone(
            inbox.extract_code("活动日期：2026-12-12，欢迎参加"))
        self.assertEqual(
            inbox.extract_code("2026-12-12 发送，验证码：483920"),
            "483920")

    def test_no_code(self):
        self.assertIsNone(inbox.extract_code("这是一封普通通知邮件"))
        self.assertIsNone(inbox.extract_code(""))
        self.assertIsNone(inbox.extract_code(None))

    def test_random_name(self):
        name = inbox.random_name()
        self.assertEqual(len(name), 10)
        self.assertTrue(name.islower() or name.isdigit())
        self.assertTrue(all(c.islower() or c.isdigit() for c in name))
        self.assertEqual(len(inbox.random_name(6)), 6)


class TestNormalizeMail(unittest.TestCase):

    def test_subject_and_body_from_raw(self):
        subject_b64 = base64.b64encode(
            "登录验证码".encode("utf-8")).decode("ascii")
        row = mail_row(7)
        row["raw"] = (
            "From: sender@example.net\r\n"
            f"Subject: =?utf-8?b?{subject_b64}?=\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n您的验证码是 483920。")
        mail = inbox.normalize_mail(row)
        self.assertEqual(mail["id"], 7)
        self.assertEqual(mail["address"], "abc123@example.com")
        self.assertEqual(mail["source"], "sender@example.net")
        self.assertEqual(mail["subject"], "登录验证码")
        self.assertEqual(mail["code"], "483920")
        self.assertEqual(mail["created_at"], "2026-01-01 00:00:00")
        self.assertIn("483920", mail["body_preview"])

    def test_html_only_body_stripped(self):
        row = mail_row(8)
        row["raw"] = (
            "Subject: Hi\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            "\r\n<html><body><p>Your code is "
            "<b>246810</b></p><script>var x=111111;</script>"
            "</body></html>")
        mail = inbox.normalize_mail(row)
        self.assertEqual(mail["code"], "246810")
        self.assertNotIn("<", mail["body_preview"])
        self.assertNotIn("111111", mail["body_preview"])

    def test_multipart_prefers_plain(self):
        row = mail_row(9)
        row["raw"] = (
            "Subject: Multi\r\n"
            'Content-Type: multipart/alternative; boundary="BB"\r\n'
            "\r\n--BB\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\nplain code 135791\r\n"
            "--BB\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            "\r\n<p>html code 999999</p>\r\n"
            "--BB--\r\n")
        mail = inbox.normalize_mail(row)
        self.assertIn("plain code", mail["body_preview"])
        self.assertEqual(mail["code"], "135791")

    def test_metadata_code_priority_and_preview_truncation(self):
        row = mail_row(10, metadata=json.dumps(
            {"ai_extract": {"type": "auth_code", "result": "102030"}}))
        row["raw"] = ("Subject: Long\r\n"
                      "Content-Type: text/plain; charset=utf-8\r\n"
                      "\r\n" + "x" * 900)
        mail = inbox.normalize_mail(row)
        self.assertEqual(mail["code"], "102030")
        self.assertEqual(len(mail["body_preview"]), 500)

    def test_missing_raw(self):
        mail = inbox.normalize_mail({"id": 3, "raw": None,
                                     "metadata": None})
        self.assertEqual(mail["subject"], "")
        self.assertIsNone(mail["code"])
        self.assertEqual(mail["body_preview"], "")


class TestWorkerApi(InboxTestCase):

    def run_worker(self, routes, call):
        worker = FakeWorker(routes)
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            result = call()
        return result, worker.requests

    def assert_auth_headers(self, request):
        headers = {k.lower(): v for k, v in request["headers"].items()}
        self.assertEqual(headers["x-custom-auth"], TEST_PASSWORD)
        self.assertEqual(headers["x-admin-auth"], TEST_PASSWORD)
        self.assertIn("Mozilla/5.0", headers["user-agent"])
        self.assertEqual(request["timeout"], 15)

    def test_create_address_defaults(self):
        result, requests = self.run_worker(
            {("POST", "/admin/new_address"): {
                "jwt": "secret-jwt", "address": "abc@example.com",
                "password": "addr-password", "address_id": 5}},
            lambda: inbox.create_address(cfg=dict(TEST_CFG)))
        self.assertEqual(result, {"address": "abc@example.com",
                                  "address_id": 5})
        self.assertNotIn("secret-jwt", json.dumps(result))
        self.assertEqual(len(requests), 1)
        self.assert_auth_headers(requests[0])
        body = requests[0]["body"]
        self.assertEqual(body["domain"], "example.com")
        self.assertEqual(len(body["name"]), 10)

    def test_create_address_explicit_and_no_domain(self):
        cfg = {**TEST_CFG, "domains": []}
        _result, requests = self.run_worker(
            {("POST", "/admin/new_address"): {
                "address": "me@example.org", "address_id": 6}},
            lambda: inbox.create_address(name="me", cfg=cfg))
        self.assertEqual(requests[0]["body"], {"name": "me"})

    def test_list_addresses(self):
        rows = [{"id": 1, "name": "abc@example.com",
                 "mail_count": 2, "created_at": "2026-01-01 00:00:00"}]
        result, requests = self.run_worker(
            {("GET", "/admin/address"): {"results": rows, "count": 1}},
            lambda: inbox.list_addresses(limit=50, offset=10,
                                         cfg=dict(TEST_CFG)))
        self.assertEqual(result, [dict(rows[0],
                                       address="abc@example.com")])
        self.assert_auth_headers(requests[0])
        self.assertEqual(requests[0]["query"],
                         {"limit": ["50"], "offset": ["10"]})

    def test_delete_address_and_mail(self):
        result, requests = self.run_worker(
            {("DELETE", "/admin/delete_address/5"): "success",
             ("DELETE", "/admin/mails/9"): {"success": True}},
            lambda: (inbox.delete_address(5, cfg=dict(TEST_CFG)),
                     inbox.delete_mail(9, cfg=dict(TEST_CFG))))
        self.assertEqual(result, (True, True))
        self.assertEqual([r["method"] for r in requests],
                         ["DELETE", "DELETE"])
        for request in requests:
            self.assert_auth_headers(request)

    def test_list_mails_normalizes(self):
        result, requests = self.run_worker(
            {("GET", "/admin/mails"): {
                "results": [mail_row(11)], "count": 1}},
            lambda: inbox.list_mails(
                limit=20, offset=0, address="abc123@example.com",
                cfg=dict(TEST_CFG)))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["code"], "483920")
        self.assertEqual(result[0]["subject"], "Login")
        self.assertEqual(requests[0]["query"]["pagination"], ["simple"])
        self.assertEqual(requests[0]["query"]["address"],
                         ["abc123@example.com"])

    def test_fetch_domains_and_test_connection(self):
        routes = {
            ("GET", "/open_api/settings"): {
                "domains": ["example.com", "example.org"]},
            ("GET", "/admin/address"): {"results": [], "count": 0},
        }
        result, requests = self.run_worker(
            routes, lambda: inbox.test_connection(cfg=dict(TEST_CFG)))
        self.assertEqual(result, {"ok": True,
                                  "domains": ["example.com",
                                              "example.org"]})
        self.assertEqual([r["path"] for r in requests],
                         ["/open_api/settings", "/admin/address"])
        domains, _requests = self.run_worker(
            routes, lambda: inbox.fetch_domains(cfg=dict(TEST_CFG)))
        self.assertEqual(domains, ["example.com", "example.org"])

    def test_http_error_text_without_password(self):
        error = urllib.error.HTTPError(
            TEST_URL + "/admin/address", 401, "Unauthorized", None,
            io.BytesIO(f"bad auth {TEST_PASSWORD}".encode("utf-8")))
        worker = FakeWorker({("GET", "/admin/address"): error})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            with self.assertRaises(inbox.InboxError) as caught:
                inbox.list_addresses(cfg=dict(TEST_CFG))
        self.assertIn("401", str(caught.exception))
        self.assertNotIn(TEST_PASSWORD, str(caught.exception))

    def test_network_error_becomes_inbox_error(self):
        worker = FakeWorker(
            {("GET", "/admin/mails"): urllib.error.URLError("refused")})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            with self.assertRaises(inbox.InboxError):
                inbox.list_mails(cfg=dict(TEST_CFG))


class TestPollNewMails(InboxTestCase):

    def poll_with_rows(self, rows, cfg):
        worker = FakeWorker(
            {("GET", "/admin/mails"): {"results": rows,
                                       "count": len(rows)}})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            return inbox.poll_new_mails(cfg=cfg), worker.requests

    def test_first_poll_only_sets_watermark(self):
        inbox.save_inbox_config(dict(TEST_CFG))
        cfg = inbox.load_inbox_config()
        result, requests = self.poll_with_rows(
            [mail_row(12), mail_row(11)], cfg)
        self.assertEqual(result, [])
        self.assertEqual(requests[0]["query"]["limit"], ["20"])
        self.assertEqual(cfg["last_mail_id"], 12)
        self.assertEqual(
            inbox.load_inbox_config()["last_mail_id"], 12)

    def test_subsequent_poll_returns_new_ascending(self):
        cfg = {**TEST_CFG, "last_mail_id": 11}
        inbox.save_inbox_config(cfg)
        result, _requests = self.poll_with_rows(
            [mail_row(14), mail_row(13), mail_row(11)], dict(cfg))
        self.assertEqual([m["id"] for m in result], [13, 14])
        # 水位不在轮询时推进：推送成功后由调用方逐封推进，
        # 推送失败时下一轮还能再拿到，邮件不被吞。
        self.assertEqual(
            inbox.load_inbox_config()["last_mail_id"], 11)
        inbox.advance_last_mail_id(13)
        inbox.advance_last_mail_id(14)
        self.assertEqual(
            inbox.load_inbox_config()["last_mail_id"], 14)

    def test_no_new_mails_keeps_watermark(self):
        cfg = {**TEST_CFG, "last_mail_id": 14}
        inbox.save_inbox_config(cfg)
        result, _requests = self.poll_with_rows([mail_row(14)], dict(cfg))
        self.assertEqual(result, [])
        self.assertEqual(
            inbox.load_inbox_config()["last_mail_id"], 14)

    def test_poll_from_disk_config(self):
        inbox.save_inbox_config({**TEST_CFG, "last_mail_id": 20})
        worker = FakeWorker(
            {("GET", "/admin/mails"): {"results": [mail_row(21)],
                                       "count": 1}})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            result = inbox.poll_new_mails()
        self.assertEqual([m["id"] for m in result], [21])
        self.assertEqual(
            inbox.load_inbox_config()["last_mail_id"], 20)


class TestWorkerHardening(InboxTestCase):
    """审计高危项：重定向带走鉴权头 / 响应无上限 / 换址水位。"""

    def test_redirect_handler_refuses(self):
        handler = inbox._NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(
            None, None, 302, "Found", {},
            "https://evil.example.com/steal"))

    def test_redirect_response_becomes_inbox_error(self):
        error = urllib.error.HTTPError(
            TEST_URL + "/admin/address", 302, "Found",
            {"Location": "https://evil.example.com/"}, io.BytesIO(b""))
        worker = FakeWorker({("GET", "/admin/address"): error})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            with self.assertRaises(inbox.InboxError) as caught:
                inbox.list_addresses(cfg=dict(TEST_CFG))
        self.assertIn("重定向", str(caught.exception))
        self.assertNotIn(TEST_PASSWORD, str(caught.exception))

    def test_oversized_response_rejected(self):
        worker = FakeWorker(
            {("GET", "/admin/address"): "x" * 4096})
        with patch("tgbot.inbox._urlopen", worker.urlopen), \
                patch.object(inbox, "MAX_RESPONSE_BYTES", 1024):
            with self.assertRaises(inbox.InboxError) as caught:
                inbox.list_addresses(cfg=dict(TEST_CFG))
        self.assertIn("过大", str(caught.exception))

    def test_worker_url_with_credentials_rejected(self):
        with self.assertRaises(inbox.InboxError):
            inbox.save_inbox_config(
                {**TEST_CFG,
                 "worker_url": "https://user:pass@mail.example.com"})

    def test_plain_http_worker_warns_once_not_rejected(self):
        # 存量兼容：非本机 http 不拒绝，但警告明文传输（每主机一次）。
        inbox._PLAIN_HTTP_WARNED.discard("mail.example.com")
        with self.assertLogs("tgbot.inbox", level="WARNING") as logs:
            inbox._validate_worker_url("http://mail.example.com")
            inbox._validate_worker_url("http://mail.example.com")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("明文 http", logs.records[0].getMessage())
        # 本机 http / https 不警告。
        with self.assertNoLogs("tgbot.inbox", level="WARNING"):
            inbox._validate_worker_url("http://127.0.0.1:8787")
            inbox._validate_worker_url("https://mail.example.com")

    def test_worker_url_change_resets_watermark(self):
        inbox.save_inbox_config({**TEST_CFG, "last_mail_id": 99})
        updated = inbox.update_inbox_config(
            worker_url="https://other.example.com")
        self.assertEqual(updated["last_mail_id"], 0)
        # 同址更新（尾斜杠差异不算换址）不重置。
        inbox.update_inbox_config(last_mail_id=7)
        updated = inbox.update_inbox_config(
            worker_url="https://other.example.com/")
        self.assertEqual(updated["last_mail_id"], 7)
        # 显式给水位时以显式值为准。
        updated = inbox.update_inbox_config(
            worker_url=TEST_URL, last_mail_id=42)
        self.assertEqual(updated["last_mail_id"], 42)

    def test_advance_only_forward_and_worker_guard(self):
        inbox.save_inbox_config({**TEST_CFG, "last_mail_id": 10})
        self.assertEqual(inbox.advance_last_mail_id(5), 10)
        self.assertEqual(
            inbox.advance_last_mail_id(
                20, worker_url="https://other.example.com"), 10)
        self.assertEqual(
            inbox.advance_last_mail_id(20, worker_url=TEST_URL), 20)
        self.assertEqual(inbox.load_inbox_config()["last_mail_id"], 20)


class TestPollBurstCatchUp(InboxTestCase):
    """突发 >POLL_LIMIT 封：翻页补拉，不跳过旧的新邮件。"""

    def poll_pages(self, all_ids_desc, cfg):
        def handler(record):
            offset = int(record["query"]["offset"][0])
            limit = int(record["query"]["limit"][0])
            page = all_ids_desc[offset:offset + limit]
            return {"results": [mail_row(i) for i in page],
                    "count": len(all_ids_desc)}
        worker = FakeWorker({("GET", "/admin/mails"): handler})
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            result = inbox.poll_new_mails(cfg=cfg)
        return result, worker.requests

    def test_burst_beyond_one_page_all_returned(self):
        cfg = {**TEST_CFG, "last_mail_id": 100}
        inbox.save_inbox_config(cfg)
        ids_desc = list(range(145, 99, -1))  # 45 封新 + 水位那封
        result, requests = self.poll_pages(ids_desc, dict(cfg))
        self.assertEqual([m["id"] for m in result],
                         list(range(101, 146)))
        self.assertEqual(
            [r["query"]["offset"] for r in requests],
            [["0"], ["20"], ["40"]])

    def test_return_capped_oldest_first(self):
        cfg = {**TEST_CFG, "last_mail_id": 100}
        inbox.save_inbox_config(cfg)
        ids_desc = list(range(220, 99, -1))  # 120 封新
        result, _requests = self.poll_pages(ids_desc, dict(cfg))
        self.assertEqual(len(result), inbox.POLL_MAX_RETURN)
        self.assertEqual(result[0]["id"], 101)
        self.assertEqual(
            result[-1]["id"], 100 + inbox.POLL_MAX_RETURN)


class TestQrPngBytes(unittest.TestCase):
    """qr_png_bytes：地址/验证码 -> 二维码 PNG（扫码复制）。"""

    def test_png_header(self):
        png = inbox.qr_png_bytes("abc123@mail.example.com")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(png), 100)
        code_png = inbox.qr_png_bytes("654321")
        self.assertTrue(code_png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_empty_and_too_long_raise(self):
        for bad in ("", "   ", None, 123456):
            with self.assertRaises(inbox.InboxError):
                inbox.qr_png_bytes(bad)
        with self.assertRaises(inbox.InboxError):
            inbox.qr_png_bytes("x" * (inbox.QR_MAX_LEN + 1))
        # 上限内不抛错。
        self.assertTrue(inbox.qr_png_bytes("x" * inbox.QR_MAX_LEN))


if __name__ == "__main__":
    unittest.main()
