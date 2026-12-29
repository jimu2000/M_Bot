#!/usr/bin/env python3
"""Web 面板收信邮箱接口测试：配置（密码永不返回）、未配置降级、
生成地址、邮件列表、页面渲染、i18n 键齐全。

核心模块 tgbot/inbox.py 由另一路实现，这里 mock
web.routes.mailbox 命名空间里的 inbox 函数，不碰真实配置与网络。
"""

import os
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import mailbox as mailbox_routes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_PASSWORD = "MailboxTest123"
FAKE_WORKER = "https://inbox.example.workers.dev"
PUBLIC_CFG = {
    "worker_url": FAKE_WORKER,
    "domains": ["example.com", "mail.example.org"],
    "notify_enabled": True,
    "password_set": True,
    "configured": True,
}
UNCONFIGURED_CFG = {
    "worker_url": "",
    "domains": [],
    "notify_enabled": False,
    "password_set": False,
    "configured": False,
}


class MailboxWebTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def _anon(self):
        anon = TestClient(self.app)
        anon.headers.update({"Origin": "http://testserver"})
        return anon


class TestMailboxAuth(MailboxWebTestCase):
    def test_apis_require_login(self):
        anon = self._anon()
        for method, path in [
                ("get", "/api/mailbox/config"),
                ("post", "/api/mailbox/config"),
                ("post", "/api/mailbox/test"),
                ("get", "/api/mailbox/addresses"),
                ("post", "/api/mailbox/addresses"),
                ("delete", "/api/mailbox/addresses/1"),
                ("get", "/api/mailbox/mails"),
                ("get", "/api/mailbox/mails/1"),
                ("get", "/api/mailbox/domains"),
                ("delete", "/api/mailbox/mails/1"),
                ("get", "/api/mailbox/qr?text=abc123")]:
            r = getattr(anon, method)(path)
            self.assertEqual(r.status_code, 401, f"{method} {path}")

    def test_page_requires_login(self):
        r = self._anon().get("/mailbox", follow_redirects=False)
        self.assertIn(r.status_code, (302, 303, 307))


class TestMailboxConfigApi(MailboxWebTestCase):
    def test_get_config_never_returns_password(self):
        # 即使核心层误把密码塞进 public_config，路由也要剔掉。
        leaky = dict(PUBLIC_CFG, admin_password="s3cret-value")
        with patch.object(mailbox_routes, "public_config",
                          return_value=leaky):
            r = self.client.get("/api/mailbox/config")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["configured"])
        self.assertTrue(body["password_set"])
        self.assertNotIn("admin_password", body)
        self.assertNotIn("s3cret-value", r.text)

    def test_save_config_parses_domains_and_keeps_blank_password(self):
        with patch.object(mailbox_routes, "update_inbox_config") as upd, \
                patch.object(mailbox_routes, "public_config",
                             return_value=PUBLIC_CFG), \
                patch.object(mailbox_routes, "is_blocked_private_url",
                             return_value=(False, "")) as ssrf:
            r = self.client.post("/api/mailbox/config", json={
                "worker_url": FAKE_WORKER + "/",
                "admin_password": "",
                "domains": "Example.com, mail.example.org example.com",
                "notify_enabled": True,
            })
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        ssrf.assert_called_once()
        upd.assert_called_once_with(
            worker_url=FAKE_WORKER,
            domains=["example.com", "mail.example.org"],
            notify_enabled=True)
        # 留空密码不下传（保持不变）。
        self.assertNotIn("admin_password", upd.call_args.kwargs)

    def test_save_config_with_password_and_domain_list(self):
        with patch.object(mailbox_routes, "update_inbox_config") as upd, \
                patch.object(mailbox_routes, "public_config",
                             return_value=PUBLIC_CFG), \
                patch.object(mailbox_routes, "is_blocked_private_url",
                             return_value=(False, "")):
            r = self.client.post("/api/mailbox/config", json={
                "admin_password": "new-pass",
                "domains": ["a.example.com", "b.example.com"],
            })
        self.assertEqual(r.status_code, 200)
        upd.assert_called_once_with(
            admin_password="new-pass",
            domains=["a.example.com", "b.example.com"])

    def test_save_config_rejects_private_worker_url(self):
        # 真实 SSRF 校验：内网字面量 IP 直接拒绝，不下传保存。
        with patch.object(mailbox_routes, "update_inbox_config") as upd:
            r = self.client.post("/api/mailbox/config", json={
                "worker_url": "http://127.0.0.1:8080"})
        self.assertEqual(r.status_code, 400)
        upd.assert_not_called()

    def test_save_config_rejects_bad_scheme(self):
        with patch.object(mailbox_routes, "update_inbox_config") as upd:
            r = self.client.post("/api/mailbox/config", json={
                "worker_url": "inbox.example.workers.dev"})
        self.assertEqual(r.status_code, 400)
        upd.assert_not_called()

    def test_test_connection_ok_and_error(self):
        with patch.object(mailbox_routes, "test_connection",
                          return_value={"ok": True,
                                        "domains": ["example.com"]}):
            r = self.client.post("/api/mailbox/test", json={})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["domains"], ["example.com"])

        with patch.object(
                mailbox_routes, "test_connection",
                side_effect=mailbox_routes.InboxError("连接失败")):
            r = self.client.post("/api/mailbox/test", json={})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])


class TestMailboxAddressesAndMails(MailboxWebTestCase):
    def test_unconfigured_lists_degrade(self):
        with patch.object(mailbox_routes, "inbox_configured",
                          return_value=False), \
                patch.object(mailbox_routes,
                             "list_addresses_page") as la, \
                patch.object(mailbox_routes, "list_mails_page") as lm:
            r1 = self.client.get("/api/mailbox/addresses")
            r2 = self.client.get("/api/mailbox/mails")
        for r in (r1, r2):
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
            self.assertFalse(r.json()["configured"])
            self.assertEqual(r.json()["results"], [])
        la.assert_not_called()
        lm.assert_not_called()

    def test_create_address_201(self):
        with patch.object(
                mailbox_routes, "create_address",
                return_value={"address": "abc123@example.com",
                              "address_id": 7}) as create:
            r = self.client.post("/api/mailbox/addresses",
                                 json={"name": "", "domain": "example.com"})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["address"], "abc123@example.com")
        self.assertEqual(r.json()["address_id"], 7)
        create.assert_called_once_with(name=None, domain="example.com")

    def test_create_address_error_400(self):
        with patch.object(
                mailbox_routes, "create_address",
                side_effect=mailbox_routes.InboxError("未配置")):
            r = self.client.post("/api/mailbox/addresses", json={})
        self.assertEqual(r.status_code, 400)

    def test_list_addresses_and_mails(self):
        mails = [{"id": 1, "address": "abc123@example.com",
                  "source": "noreply@svc.example", "subject": "验证码",
                  "code": "123456", "created_at": "2026-12-12 06:00:00",
                  "body_preview": "你的验证码是 123456"}]
        with patch.object(mailbox_routes, "inbox_configured",
                          return_value=True), \
                patch.object(
                    mailbox_routes, "list_addresses_page",
                    return_value={"results": [{"id": 7,
                                               "address":
                                               "abc123@example.com"}],
                                  "total": 1, "has_more": False,
                                  "limit": 10, "offset": 5}) as la, \
                patch.object(
                    mailbox_routes, "list_mails_page",
                    return_value={"results": mails, "total": 1,
                                  "has_more": False, "limit": 20,
                                  "offset": 0}) as lm:
            r1 = self.client.get("/api/mailbox/addresses?limit=10&offset=5")
            r2 = self.client.get(
                "/api/mailbox/mails?limit=20&address=abc123@example.com")
        self.assertEqual(r1.json()["results"][0]["address"],
                         "abc123@example.com")
        la.assert_called_once_with(10, 5, domain=None, query=None)
        self.assertEqual(r1.json()["total"], 1)
        self.assertFalse(r1.json()["has_more"])
        self.assertEqual(r2.json()["results"][0]["code"], "123456")
        lm.assert_called_once_with(20, 0,
                                   address="abc123@example.com",
                                   domain=None, full=False)

    def test_delete_address_and_mail(self):
        with patch.object(mailbox_routes, "delete_address") as da, \
                patch.object(mailbox_routes, "delete_mail") as dm:
            r1 = self.client.delete("/api/mailbox/addresses/7")
            r2 = self.client.delete("/api/mailbox/mails/1")
        self.assertTrue(r1.json()["ok"])
        self.assertTrue(r2.json()["ok"])
        da.assert_called_once_with(7)
        dm.assert_called_once_with(1)


class TestMailboxQr(MailboxWebTestCase):
    """GET /api/mailbox/qr：登录后返回二维码 PNG，超长拒绝。"""

    def test_qr_png_200(self):
        r = self.client.get("/api/mailbox/qr",
                            params={"text": "abc123@mail.example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(
            r.headers["content-type"].startswith("image/png"))
        self.assertTrue(r.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("no-store", r.headers.get("cache-control", ""))

    def test_qr_code_png_200(self):
        r = self.client.get("/api/mailbox/qr", params={"text": "654321"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_qr_too_long_and_empty_rejected(self):
        r = self.client.get("/api/mailbox/qr",
                            params={"text": "x" * 513})
        self.assertEqual(r.status_code, 422)
        r = self.client.get("/api/mailbox/qr", params={"text": ""})
        self.assertEqual(r.status_code, 422)


class TestMailboxPage(MailboxWebTestCase):
    def test_page_renders(self):
        r = self.client.get("/mailbox")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Worker邮件", r.text)
        self.assertIn("/static/js/mailbox.js", r.text)
        self.assertIn('data-page="mailbox" class="active"', r.text)
        self.assertIn('data-i18n="nav.mailbox"', r.text)
        self.assertIn("btn-gen-mailbox-address", r.text)
        self.assertIn('type="password" id="mailbox-admin-password"', r.text)
        self.assertIn('id="mailbox-generated-qr"', r.text)
        self.assertIn('data-i18n-alt="mailbox.qr_address_alt"', r.text)

    def test_i18n_keys_complete(self):
        def read(*parts):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
                return f.read()

        template = read("web", "templates", "mailbox.html")
        base = read("web", "templates", "base.html")
        js = read("web", "static", "js", "mailbox.js")
        i18n = read("web", "static", "js", "i18n.js")

        keys = set(re.findall(r'data-i18n(?:-placeholder)?="((?:mailbox|nav)\.[\w]+)"',
                              template + base))
        keys |= set(re.findall(r'\bt\("((?:mailbox|nav)\.[\w]+)"', js))
        self.assertIn("nav.mailbox", keys)
        self.assertGreater(len(keys), 40)
        for key in sorted(keys):
            self.assertRegex(
                i18n, r'"%s": \{ zh: ".+", en: ".+" \}' % re.escape(key),
                f"i18n 缺双语键 {key}")


if __name__ == "__main__":
    unittest.main()
