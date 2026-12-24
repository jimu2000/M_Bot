#!/usr/bin/env python3
"""邮件历史集成测试（域名/子邮箱/标题/正文/分页）。

核心层 mock tgbot.inbox._urlopen（假 Worker 按 limit/offset
分页，忽略 domain/query 过滤，验证服务端扫描过滤兜底）；
路由层 mock web.routes.mailbox 命名空间函数。
凭据只用占位符，不进夹具真实值。
"""

import json
import os
import sys
import unittest
import urllib.parse
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import inbox

CFG = {
    "worker_url": "https://mail.example.com",
    "admin_password": "placeholder-password",
    "domains": ["example.com", "example.org"],
    "notify_enabled": True,
    "chat_id": None,
    "last_mail_id": 0,
}


class FakeResponse:
    def __init__(self, payload, status=200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self, amt=-1):
        return self._body if amt is None or amt < 0 else self._body[:amt]

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class PagingWorker:
    """假 Worker：只按 limit/offset/address 分页，忽略 domain/query。"""

    def __init__(self, addresses=None, mails=None):
        self.addresses = addresses or []
        self.mails = mails or []
        self.requests = []

    def urlopen(self, req, timeout=None):
        parsed = urllib.parse.urlparse(req.full_url)
        query = {k: v[0] for k, v in
                 urllib.parse.parse_qs(parsed.query).items()}
        self.requests.append((parsed.path, query))
        limit = int(query.get("limit", 50))
        offset = int(query.get("offset", 0))
        if parsed.path == "/admin/address":
            rows = self.addresses
        elif parsed.path == "/admin/mails":
            rows = self.mails
            if query.get("address"):
                rows = [r for r in rows
                        if r["address"] == query["address"]]
        else:
            raise AssertionError(f"未预期请求 {parsed.path}")
        return FakeResponse({"results": rows[offset:offset + limit],
                             "count": len(rows)})


def mail_row(mail_id, address, subject="标题", body="正文内容"):
    return {
        "id": mail_id,
        "source": "sender@example.net",
        "address": address,
        "raw": (f"From: sender@example.net\r\nSubject: {subject}\r\n"
                "Content-Type: text/plain; charset=utf-8\r\n"
                f"\r\n{body}"),
        "metadata": None,
        "created_at": "2026-01-01 00:00:00",
    }


class TestSanitizeAndFull(unittest.TestCase):
    def test_sanitize_strips_script_attrs_and_links(self):
        dirty = ('<p onclick="evil()">hi<script>alert(1)</script>'
                 '<img src="https://x.example/a.png">'
                 '<a href="https://x.example">link</a></p>')
        clean = inbox.sanitize_mail_html(dirty)
        self.assertNotIn("script", clean)
        self.assertNotIn("onclick", clean)
        self.assertNotIn("img", clean)
        self.assertNotIn("href", clean)
        self.assertIn("hi", clean)
        self.assertIn("link", clean)

    def test_normalize_full_html_only(self):
        row = {"id": 1, "address": "a@example.com",
               "source": "s@example.net", "metadata": None,
               "created_at": "",
               "raw": ("Subject: Hi\r\nContent-Type: text/html; "
                       "charset=utf-8\r\n\r\n"
                       "<p>hello</p><script>x</script>")}
        mail = inbox.normalize_mail(row, full=True)
        self.assertEqual(mail["subject"], "Hi")
        self.assertIn("<p>hello</p>", mail["html_sanitized"])
        self.assertNotIn("script", mail["html_sanitized"])

    def test_normalize_full_body_capped(self):
        row = mail_row(2, "a@example.com",
                       body="x" * (inbox.BODY_MAX_LEN + 10))
        mail = inbox.normalize_mail(row, full=True)
        self.assertEqual(len(mail["body_full"]), inbox.BODY_MAX_LEN)
        self.assertTrue(mail["body_truncated"])


class TestHistoryPaging(unittest.TestCase):
    def run_worker(self, worker, call):
        with patch("tgbot.inbox._urlopen", worker.urlopen):
            return call()

    def test_addresses_domain_scan_and_sanitize(self):
        addresses = [
            {"id": i, "name": f"u{i}@example.com", "mail_count": i,
             "created_at": "", "password": "addr-secret",
             "jwt": "addr-jwt"}
            if i % 2 == 0 else
            {"id": i, "name": f"u{i}@example.org", "mail_count": i,
             "created_at": "", "password": "addr-secret"}
            for i in range(10)]
        worker = PagingWorker(addresses=addresses)
        page = self.run_worker(worker, lambda: inbox.list_addresses_page(
            limit=2, offset=0, domain="example.com", cfg=dict(CFG)))
        self.assertEqual([r["name"] for r in page["results"]],
                         ["u0@example.com", "u2@example.com"])
        self.assertTrue(page["has_more"])
        self.assertNotIn("addr-secret", json.dumps(page))
        self.assertNotIn("addr-jwt", json.dumps(page))
        page2 = self.run_worker(worker, lambda: inbox.list_addresses_page(
            limit=2, offset=4, domain="example.com", cfg=dict(CFG)))
        self.assertEqual([r["name"] for r in page2["results"]],
                         ["u8@example.com"])
        self.assertFalse(page2["has_more"])
        self.assertEqual(page2["total"], 5)

    def test_mails_domain_exact_suffix(self):
        mails = [mail_row(1, "a@example.com"),
                 mail_row(2, "b@evil-example.com"),
                 mail_row(3, "c@example.com.evil.example"),
                 mail_row(4, "d@example.com")]
        worker = PagingWorker(mails=mails)
        page = self.run_worker(worker, lambda: inbox.list_mails_page(
            limit=10, offset=0, domain="example.com", cfg=dict(CFG)))
        self.assertEqual([m["id"] for m in page["results"]], [1, 4])
        self.assertEqual(page["total"], 2)
        self.assertFalse(page["has_more"])

    def test_mails_address_and_domain_mismatch_empty(self):
        worker = PagingWorker(mails=[mail_row(1, "a@example.com")])
        page = self.run_worker(worker, lambda: inbox.list_mails_page(
            address="a@example.org", domain="example.com",
            cfg=dict(CFG)))
        self.assertEqual(page["results"], [])
        self.assertEqual(worker.requests, [])

    def test_get_mail_scans_beyond_first_page(self):
        mails = [mail_row(i, "a@example.com", subject=f"S{i}",
                          body=f"body-{i}") for i in range(250, 0, -1)]
        worker = PagingWorker(mails=mails)
        mail = self.run_worker(worker, lambda: inbox.get_mail(
            1, address="a@example.com", cfg=dict(CFG)))
        self.assertEqual(mail["subject"], "S1")
        self.assertIn("body-1", mail["body_full"])

    def test_get_mail_not_found(self):
        worker = PagingWorker(mails=[mail_row(1, "a@example.com")])
        with self.assertRaises(inbox.MailNotFoundError):
            self.run_worker(worker, lambda: inbox.get_mail(
                999, cfg=dict(CFG)))


class TestHistoryRoutes(unittest.TestCase):
    """路由层：详情/域名/校验/降级（登录鉴权在 test_web_mailbox）。"""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from web.app import create_app
        from web.auth import hash_password
        cls._patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                             hash_password("MailboxTest123"))
        cls._patcher.start()
        cls.app = create_app()
        cls.TestClient = TestClient

    @classmethod
    def tearDownClass(cls):
        cls._patcher.stop()

    def setUp(self):
        from web.auth import LOGIN_GUARD, SESSIONS
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = self.TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": "MailboxTest123"})
        csrf = self.client.get("/api/auth/csrf-token").json()
        if csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = csrf["csrfToken"]
        from web.routes import mailbox as routes
        self.routes = routes

    def test_mail_detail_ok_and_404(self):
        with patch.object(self.routes, "inbox_configured",
                          return_value=True), \
                patch.object(self.routes, "get_mail",
                             return_value={"id": 7, "subject": "Hi",
                                           "body_full": "全文"}) as gm:
            r = self.client.get(
                "/api/mailbox/mails/7?address=a@example.com")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["mail"]["body_full"], "全文")
        gm.assert_called_once_with(7, address="a@example.com")

        with patch.object(self.routes, "inbox_configured",
                          return_value=True), \
                patch.object(
                    self.routes, "get_mail",
                    side_effect=self.routes.MailNotFoundError("不存在")):
            r = self.client.get("/api/mailbox/mails/999")
        self.assertEqual(r.status_code, 404)

    def test_bad_domain_and_address_rejected(self):
        with patch.object(self.routes, "inbox_configured",
                          return_value=True):
            r1 = self.client.get("/api/mailbox/mails?domain=bad_domain!")
            r2 = self.client.get("/api/mailbox/addresses?domain=..")
            r3 = self.client.get("/api/mailbox/mails?address=not-an-addr")
        for r in (r1, r2, r3):
            self.assertEqual(r.status_code, 400)

    def test_domains_fallback_to_configured(self):
        with patch.object(self.routes, "public_config",
                          return_value={"domains": ["example.com"]}), \
                patch.object(self.routes, "inbox_configured",
                             return_value=True), \
                patch.object(
                    self.routes, "fetch_domains",
                    side_effect=self.routes.InboxError("worker down")):
            r = self.client.get("/api/mailbox/domains")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["results"], ["example.com"])

    def test_page_renders_history_controls(self):
        r = self.client.get("/mailbox")
        self.assertEqual(r.status_code, 200)
        for marker in ("mailbox-history-domain",
                       "mailbox-history-address",
                       "btn-load-more-mails",
                       "btn-load-more-addresses"):
            self.assertIn(marker, r.text)


if __name__ == "__main__":
    unittest.main()
