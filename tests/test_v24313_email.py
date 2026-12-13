#!/usr/bin/env python3
"""Email 域名全套（v2.43.13）的单元测试与路由测试。

运行：python3 -m unittest tests.test_v24313_email -v

约定：
  - oci/email.py 的函数只 mock OCIClient（sdk_* 方法），不碰真实 API。
  - 路由测试用 TestClient + mock resolve_profile / CF 客户端，
    与 tests/test_web_dns.py 的约定一致。
  - 测试数据只用文档保留值（example.com、203.0.113.x、占位 OCID），
    绝不出现真实 OCID / IP / 密码；SMTP 密码只用假占位符。
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.email import (
    dkim_dns_records,
    ensure_dkim,
    get_dkim_status,
    is_valid_domain,
    list_dkims,
    list_email_domains,
    create_email_domain,
    delete_email_domain,
    get_email_domain,
    repair_dkim,
    send_test_email,
    smtp_host_for_region,
)
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import email as email_routes
from web.routes.dns import CloudflareError

TEST_PASSWORD = "test-password-123"

# Placeholders (no real OCID / password in tests). 占位符（测试里不出现真实 OCID / 密码）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_DOMAIN_ID = "ocid1.emaildomain.oc1..xxxxxxxx"
FAKE_DKIM_ID = "ocid1.dkim.oc1..xxxxxxxx"
FAKE_DKIM_ID_2 = "ocid1.dkim.oc1..yyyyyyyy"
FAKE_PASSWORD = "fake-smtp-password-placeholder"
FAKE_ZONE_ID = "0123456789abcdef0123456789abcdef"

FAKE_DOMAIN = {
    "id": FAKE_DOMAIN_ID,
    "name": "example.com",
    "description": None,
    "lifecycle-state": "ACTIVE",
    "domain-verification-status": "DOMAINID",
    "is-spf": True,
    "active-dkim-id": FAKE_DKIM_ID,
    "time-created": "2026-11-20T00:00:00Z",
}

FAKE_DKIM = {
    "id": FAKE_DKIM_ID,
    "name": "mbot-a1b2c3d4",
    "email-domain-id": FAKE_DOMAIN_ID,
    "lifecycle-state": "ACTIVE",
    "lifecycle-details": None,
    "dns-subdomain-name": "mbot-a1b2c3d4._domainkey",
    "cname-record-value": "mbot-a1b2c3d4.dkim.ap-singapore-1.oci.oraclecloud.com",
    "txt-record-value": None,
    "key-length": 2048,
    "is-imported": False,
    "time-created": "2026-11-20T00:00:00Z",
}

FAKE_DKIM_OLD = dict(FAKE_DKIM, id=FAKE_DKIM_ID_2, name="mbot-old00000",
                     **{"lifecycle-state": "NEEDS_ATTENTION"})


def _mock_cli():
    """造一个带 sdk_* 返回值的 mock OCIClient。"""
    cli = MagicMock()
    cli.sdk_list_email_domains.return_value = [dict(FAKE_DOMAIN)]
    cli.sdk_get_email_domain.return_value = dict(FAKE_DOMAIN)
    cli.sdk_create_email_domain.return_value = dict(FAKE_DOMAIN)
    cli.sdk_list_dkims.return_value = [dict(FAKE_DKIM)]
    cli.sdk_create_dkim.return_value = dict(FAKE_DKIM)
    return cli


class TestIsValidDomain(unittest.TestCase):
    def test_valid(self):
        for good in ("example.com", "mail.example.co.uk",
                     "a-b.example-domain.org", "x1.y2"):
            self.assertTrue(is_valid_domain(good), good)

    def test_invalid(self):
        for bad in ("", "example", "exa mple.com", "-bad.example.com",
                    "bad-.example.com", ".example.com", "example.com.",
                    "a..b.com", None, 123, "a" * 254):
            self.assertFalse(is_valid_domain(bad), bad)

    def test_strips_whitespace(self):
        self.assertTrue(is_valid_domain("  example.com  "))


class TestListEmailDomains(unittest.TestCase):
    def test_returns_simplified_list(self):
        cli = _mock_cli()
        cli.sdk_list_email_domains.return_value = [
            dict(FAKE_DOMAIN, description="extra",
                 **{"compartment-id": FAKE_COMPARTMENT})]
        result = list_email_domains(cli, FAKE_COMPARTMENT)
        self.assertEqual(result, [dict(FAKE_DOMAIN,
                                       description="extra")])
        cli.sdk_list_email_domains.assert_called_once_with(
            FAKE_COMPARTMENT)

    def test_empty(self):
        cli = _mock_cli()
        cli.sdk_list_email_domains.return_value = []
        self.assertEqual(list_email_domains(cli, FAKE_COMPARTMENT), [])


class TestGetEmailDomain(unittest.TestCase):
    def test_simplified(self):
        cli = _mock_cli()
        result = get_email_domain(cli, FAKE_DOMAIN_ID)
        self.assertEqual(result, FAKE_DOMAIN)
        cli.sdk_get_email_domain.assert_called_once_with(FAKE_DOMAIN_ID)


class TestCreateEmailDomain(unittest.TestCase):
    def test_calls_sdk_with_name(self):
        cli = _mock_cli()
        result = create_email_domain(cli, FAKE_COMPARTMENT,
                                     "example.com")
        self.assertEqual(result["id"], FAKE_DOMAIN_ID)
        cli.sdk_create_email_domain.assert_called_once_with(
            FAKE_COMPARTMENT, "example.com", description=None)

    def test_strips_whitespace(self):
        cli = _mock_cli()
        create_email_domain(cli, FAKE_COMPARTMENT, "  example.com ")
        args = cli.sdk_create_email_domain.call_args[0]
        self.assertEqual(args[1], "example.com")

    def test_invalid_domain_rejected(self):
        cli = _mock_cli()
        for bad in ("", "example", "a b.com"):
            with self.assertRaises(ValueError, msg=bad):
                create_email_domain(cli, FAKE_COMPARTMENT, bad)
        cli.sdk_create_email_domain.assert_not_called()


class TestDeleteEmailDomain(unittest.TestCase):
    def test_calls_sdk(self):
        cli = _mock_cli()
        delete_email_domain(cli, FAKE_DOMAIN_ID)
        cli.sdk_delete_email_domain.assert_called_once_with(FAKE_DOMAIN_ID)

    def test_deletes_dkims_first(self):
        # OCI 要求先删光 DKIM 才能删域名：删域名时先删 DKIM 再删域名。
        cli = _mock_cli()
        delete_email_domain(cli, FAKE_DOMAIN_ID)
        cli.sdk_delete_dkim.assert_called_once_with(FAKE_DKIM_ID)
        cli.sdk_delete_email_domain.assert_called_once_with(FAKE_DOMAIN_ID)

    def test_no_dkims_skips_dkim_delete(self):
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = []
        delete_email_domain(cli, FAKE_DOMAIN_ID)
        cli.sdk_delete_dkim.assert_not_called()
        cli.sdk_delete_email_domain.assert_called_once_with(FAKE_DOMAIN_ID)

    def test_deleting_dkim_skipped(self):
        # 已在 DELETING 的 DKIM 不重复删（再删会 404），直接删域名。
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = [
            dict(FAKE_DKIM, **{"lifecycle-state": "DELETING"})]
        delete_email_domain(cli, FAKE_DOMAIN_ID)
        cli.sdk_delete_dkim.assert_not_called()
        cli.sdk_delete_email_domain.assert_called_once_with(FAKE_DOMAIN_ID)

    def test_dkim_still_deleting_raises_retry_hint(self):
        # DKIM 异步删除还没完时删域名会 409：明说稍后重试，别丢裸 409。
        from oci.client import OCIError
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = []
        cli.sdk_delete_email_domain.side_effect = OCIError(
            "oci email domain delete 失败：OCI 调用失败。",
            raw_output="Conflict 1 DKIM resource(s) refer to this "
                       "email domain 409")
        with self.assertRaises(ValueError) as ctx:
            delete_email_domain(cli, FAKE_DOMAIN_ID)
        self.assertIn("稍后重试", str(ctx.exception))

    def test_empty_id_rejected(self):
        cli = _mock_cli()
        for bad in ("", None):
            with self.assertRaises(ValueError, msg=bad):
                delete_email_domain(cli, bad)
        cli.sdk_delete_email_domain.assert_not_called()


class TestListDkims(unittest.TestCase):
    def test_returns_simplified_list(self):
        cli = _mock_cli()
        result = list_dkims(cli, FAKE_DOMAIN_ID)
        self.assertEqual(result, [FAKE_DKIM])
        cli.sdk_list_dkims.assert_called_once_with(FAKE_DOMAIN_ID)


class TestGetDkimStatus(unittest.TestCase):
    def test_active_matches_domain_active_id(self):
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = [dict(FAKE_DKIM_OLD),
                                           dict(FAKE_DKIM)]
        status = get_dkim_status(cli, FAKE_DOMAIN_ID)
        self.assertEqual(status["domain"], FAKE_DOMAIN)
        self.assertEqual(len(status["dkims"]), 2)
        self.assertEqual(status["active_dkim"]["id"], FAKE_DKIM_ID)

    def test_active_falls_back_to_first_active(self):
        cli = _mock_cli()
        domain = dict(FAKE_DOMAIN, **{"active-dkim-id": None})
        cli.sdk_get_email_domain.return_value = domain
        status = get_dkim_status(cli, FAKE_DOMAIN_ID)
        self.assertEqual(status["active_dkim"]["id"], FAKE_DKIM_ID)

    def test_no_dkim(self):
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = []
        status = get_dkim_status(cli, FAKE_DOMAIN_ID)
        self.assertEqual(status["dkims"], [])
        self.assertIsNone(status["active_dkim"])


class TestDkimDnsRecords(unittest.TestCase):
    def test_records(self):
        records = dkim_dns_records("example.com", FAKE_DKIM)
        by_purpose = {r["purpose"]: r for r in records}
        self.assertEqual(by_purpose["dkim"]["type"], "CNAME")
        self.assertEqual(by_purpose["dkim"]["name"],
                         "mbot-a1b2c3d4._domainkey.example.com")
        self.assertEqual(by_purpose["dkim"]["content"],
                         "mbot-a1b2c3d4.dkim.ap-singapore-1."
                         "oci.oraclecloud.com")
        self.assertTrue(by_purpose["dkim"]["required"])
        self.assertEqual(by_purpose["spf"]["type"], "TXT")
        self.assertEqual(by_purpose["spf"]["name"], "example.com")
        self.assertIn("rp.oracleemaildelivery.com",
                      by_purpose["spf"]["content"])
        self.assertTrue(by_purpose["spf"]["required"])
        self.assertEqual(by_purpose["dmarc"]["name"],
                         "_dmarc.example.com")
        self.assertFalse(by_purpose["dmarc"]["required"])

    def test_no_dkim_value_no_cname(self):
        records = dkim_dns_records("example.com", {})
        purposes = {r["purpose"] for r in records}
        self.assertNotIn("dkim", purposes)
        self.assertIn("spf", purposes)
        self.assertIn("dmarc", purposes)

    def test_txt_record_value_included(self):
        dkim = dict(FAKE_DKIM,
                    **{"txt-record-value": "v=DKIM1; k=rsa; p=FAKEKEY"})
        records = dkim_dns_records("example.com", dkim)
        by_purpose = {r["purpose"]: r for r in records}
        self.assertEqual(by_purpose["dkim-txt"]["type"], "TXT")
        self.assertEqual(by_purpose["dkim-txt"]["content"],
                         "v=DKIM1; k=rsa; p=FAKEKEY")


class TestEnsureDkim(unittest.TestCase):
    def test_existing_active_reused(self):
        cli = _mock_cli()
        dkim, created = ensure_dkim(cli, FAKE_DOMAIN_ID)
        self.assertEqual(dkim["id"], FAKE_DKIM_ID)
        self.assertFalse(created)
        cli.sdk_create_dkim.assert_not_called()

    def test_none_existing_creates_one(self):
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = []
        dkim, created = ensure_dkim(cli, FAKE_DOMAIN_ID)
        self.assertTrue(created)
        cli.sdk_create_dkim.assert_called_once()
        args = cli.sdk_create_dkim.call_args[0]
        self.assertEqual(args[0], FAKE_DOMAIN_ID)
        self.assertTrue(args[1].startswith("mbot-"))

    def test_creating_domain_rejected_with_hint(self):
        # 域名刚创建还在 CREATING 时 OCI 会 409 拒绝建 DKIM：明说稍后再试。
        cli = _mock_cli()
        cli.sdk_get_email_domain.return_value = dict(
            FAKE_DOMAIN, **{"lifecycle-state": "CREATING"})
        with self.assertRaises(ValueError) as ctx:
            ensure_dkim(cli, FAKE_DOMAIN_ID)
        self.assertIn("还在创建中", str(ctx.exception))
        cli.sdk_create_dkim.assert_not_called()


class TestRepairDkim(unittest.TestCase):
    def test_deletes_old_and_creates_new(self):
        cli = _mock_cli()
        cli.sdk_list_dkims.return_value = [dict(FAKE_DKIM_OLD),
                                           dict(FAKE_DKIM)]
        result = repair_dkim(cli, FAKE_DOMAIN_ID)
        self.assertEqual(cli.sdk_delete_dkim.call_count, 2)
        deleted = {c[0][0]
                   for c in cli.sdk_delete_dkim.call_args_list}
        self.assertEqual(deleted, {FAKE_DKIM_ID, FAKE_DKIM_ID_2})
        cli.sdk_create_dkim.assert_called_once()
        self.assertEqual(result["dkim"]["id"], FAKE_DKIM_ID)
        purposes = {r["purpose"] for r in result["dns_records"]}
        self.assertIn("dkim", purposes)
        self.assertIn("spf", purposes)


class TestSmtpHostForRegion(unittest.TestCase):
    def test_host(self):
        self.assertEqual(
            smtp_host_for_region("ap-singapore-1"),
            "smtp.email.ap-singapore-1.oci.oraclecloud.com")

    def test_empty_region_rejected(self):
        for bad in ("", None):
            with self.assertRaises(ValueError, msg=bad):
                smtp_host_for_region(bad)


class _FakeSMTP:
    """send_test_email 用的假 SMTP：记录调用，不联网。"""

    instances = []

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.tls = False
        self.tls_context = None
        self.login_args = None
        self.sent = None
        type(self).instances.append(self)

    def starttls(self, context=None):
        self.tls = True
        self.tls_context = context

    def login(self, username, password):
        self.login_args = (username, password)

    def send_message(self, msg):
        self.sent = msg

    def quit(self):
        pass


class TestSendTestEmail(unittest.TestCase):
    def setUp(self):
        _FakeSMTP.instances.clear()

    def test_sends_via_starttls(self):
        result = send_test_email(
            "smtp.email.ap-singapore-1.oci.oraclecloud.com",
            "ocid1.user.oc1..xxxxxxxx", FAKE_PASSWORD,
            "noreply@example.com", "you@example.com",
            smtp_factory=_FakeSMTP)
        self.assertTrue(result["sent"])
        self.assertEqual(result["from"], "noreply@example.com")
        self.assertEqual(result["to"], "you@example.com")
        # 密码绝不能出现在返回值里。
        self.assertNotIn(FAKE_PASSWORD, str(result))
        smtp = _FakeSMTP.instances[-1]
        self.assertEqual(smtp.host,
                         "smtp.email.ap-singapore-1.oci.oraclecloud.com")
        self.assertEqual(smtp.port, 587)
        self.assertTrue(smtp.tls)
        # STARTTLS 必须带校验证书的默认 SSL 上下文，防中间人。
        self.assertIsNotNone(smtp.tls_context)
        self.assertTrue(smtp.tls_context.check_hostname)
        self.assertEqual(smtp.login_args[0], "ocid1.user.oc1..xxxxxxxx")
        self.assertEqual(smtp.login_args[1], FAKE_PASSWORD)
        self.assertEqual(smtp.sent["From"], "noreply@example.com")
        self.assertEqual(smtp.sent["To"], "you@example.com")

    def test_invalid_addresses_rejected(self):
        for sender, recipient in (("bad", "you@example.com"),
                                  ("noreply@example.com", "bad")):
            with self.assertRaises(ValueError):
                send_test_email("smtp.email.ap-singapore-1."
                                "oci.oraclecloud.com",
                                "user", FAKE_PASSWORD, sender, recipient,
                                smtp_factory=_FakeSMTP)
        self.assertEqual(_FakeSMTP.instances, [])

    def test_missing_credentials_rejected(self):
        with self.assertRaises(ValueError):
            send_test_email("smtp.email.ap-singapore-1."
                            "oci.oraclecloud.com",
                            "user", "", "noreply@example.com",
                            "you@example.com", smtp_factory=_FakeSMTP)
        self.assertEqual(_FakeSMTP.instances, [])


# ================= 路由测试 =================

class EmailApiTestCase(unittest.TestCase):
    """Email API 路由测试基类：建 app、登录、mock OCI 与 CF。"""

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
        email_routes._SETUP_TASKS.clear()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self._login()

        self.cli = _mock_cli()
        self._oci_patch = patch.object(
            email_routes, "resolve_profile",
            return_value=(self.cli, FAKE_COMPARTMENT))
        self._oci_patch.start()
        self.addCleanup(self._oci_patch.stop)
        self._region_patch = patch.object(
            email_routes, "effective_region",
            return_value="ap-singapore-1")
        self._region_patch.start()
        self.addCleanup(self._region_patch.stop)

        self.cf = MagicMock()
        self.cf.list_zones.return_value = [
            {"id": FAKE_ZONE_ID, "name": "example.com",
             "status": "active"}]
        self.cf.create_dns_record.return_value = {
            "id": "ffeeddccbbaa99887766554433221100", "type": "CNAME",
            "name": "mbot-a1b2c3d4._domainkey.example.com",
            "content": "mbot-a1b2c3d4.dkim.ap-singapore-1."
                       "oci.oraclecloud.com",
            "proxied": False, "ttl": 1}
        self._cf_patch = patch.object(email_routes, "_get_cf_client",
                                      return_value=self.cf)
        self._cf_patch.start()
        self.addCleanup(self._cf_patch.stop)

    def _login(self, username="admin", password=TEST_PASSWORD):
        r = self.client.post("/api/auth/login",
                             json={"username": username,
                                   "password": password})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r


class TestDomainRoutes(EmailApiTestCase):
    def test_list_domains(self):
        r = self.client.get("/api/email/domains")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["domains"]), 1)
        self.assertEqual(body["domains"][0]["name"], "example.com")

    def test_create_domain(self):
        r = self.client.post("/api/email/domains",
                             json={"name": "example.com"})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["domain"]["id"], FAKE_DOMAIN_ID)
        self.cli.sdk_create_email_domain.assert_called_once_with(
            FAKE_COMPARTMENT, "example.com", description=None)

    def test_create_domain_invalid(self):
        r = self.client.post("/api/email/domains",
                             json={"name": "not-a-domain"})
        self.assertEqual(r.status_code, 400)
        self.cli.sdk_create_email_domain.assert_not_called()

    def test_get_domain(self):
        r = self.client.get(f"/api/email/domains/{FAKE_DOMAIN_ID}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["domain"]["name"], "example.com")

    def test_delete_domain(self):
        r = self.client.delete(f"/api/email/domains/{FAKE_DOMAIN_ID}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["deleted"])
        self.cli.sdk_delete_email_domain.assert_called_once_with(
            FAKE_DOMAIN_ID)

    def test_dkim_status(self):
        r = self.client.get(
            f"/api/email/domains/{FAKE_DOMAIN_ID}/dkim")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["active_dkim"]["id"], FAKE_DKIM_ID)
        self.assertEqual(len(body["dkims"]), 1)

    def test_dkim_repair(self):
        r = self.client.post(
            f"/api/email/domains/{FAKE_DOMAIN_ID}/dkim/repair", json={})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["dkim"]["id"], FAKE_DKIM_ID)
        purposes = {rec["purpose"] for rec in body["dns_records"]}
        self.assertIn("dkim", purposes)
        self.assertIn("spf", purposes)
        self.cli.sdk_delete_dkim.assert_called_once_with(FAKE_DKIM_ID)
        self.cli.sdk_create_dkim.assert_called_once()

    def test_dns_records(self):
        r = self.client.get(
            f"/api/email/domains/{FAKE_DOMAIN_ID}/dns-records")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["domain"]["name"], "example.com")
        self.assertEqual(body["dkim"]["id"], FAKE_DKIM_ID)
        # 已有 ACTIVE 的 DKIM，不应新建。
        self.cli.sdk_create_dkim.assert_not_called()
        names = {rec["name"] for rec in body["dns_records"]}
        self.assertIn("mbot-a1b2c3d4._domainkey.example.com", names)
        self.assertIn("example.com", names)

    def test_dns_records_creates_dkim_when_missing(self):
        self.cli.sdk_list_dkims.return_value = []
        r = self.client.get(
            f"/api/email/domains/{FAKE_DOMAIN_ID}/dns-records")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["dkim_created"])
        self.cli.sdk_create_dkim.assert_called_once()


class TestTestSendRoute(EmailApiTestCase):
    def test_test_send_ok(self):
        with patch.object(email_routes, "send_test_email",
                          return_value={"sent": True,
                                        "smtp_host": "smtp.email."
                                        "ap-singapore-1."
                                        "oci.oraclecloud.com",
                                        "from": "noreply@example.com",
                                        "to": "you@example.com"}) as m:
            r = self.client.post("/api/email/test-send", json={
                "sender": "noreply@example.com",
                "recipient": "you@example.com",
                "smtp_username": "ocid1.user.oc1..xxxxxxxx",
                "smtp_password": FAKE_PASSWORD})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertTrue(r.json()["sent"])
        # 密码不出现在响应里。
        self.assertNotIn(FAKE_PASSWORD, r.text)
        args = m.call_args[0]
        self.assertEqual(
            args[0], "smtp.email.ap-singapore-1.oci.oraclecloud.com")
        self.assertEqual(args[3], "noreply@example.com")

    def test_test_send_invalid_recipient(self):
        r = self.client.post("/api/email/test-send", json={
            "sender": "noreply@example.com",
            "recipient": "bad",
            "smtp_username": "ocid1.user.oc1..xxxxxxxx",
            "smtp_password": FAKE_PASSWORD})
        self.assertEqual(r.status_code, 400)


class TestSetupWizard(EmailApiTestCase):
    def _start(self, domain="example.com"):
        r = self.client.post("/api/email/setup/start",
                             json={"domain": domain})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["task"]

    def test_full_flow_manual_dns(self):
        task = self._start()
        self.assertEqual(task["step"], "dkim_records")
        self.assertEqual(task["domain_id"], FAKE_DOMAIN_ID)
        task_id = task["task_id"]

        # 第 2 步：DKIM 记录。
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue", json={})
        self.assertEqual(r.status_code, 200, r.text)
        task = r.json()["task"]
        self.assertEqual(task["step"], "dns")
        self.assertTrue(r.json()["cf_configured"])
        names = {rec["name"] for rec in r.json()["dns_records"]}
        self.assertIn("mbot-a1b2c3d4._domainkey.example.com", names)

        # 第 3 步：手工配 DNS。
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue",
            json={"mode": "manual"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["task"]["step"], "verify")
        self.cf.create_dns_record.assert_not_called()

        # 第 4 步：验证通过（域名与 DKIM 都是 ACTIVE）。
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["verified"])
        self.assertEqual(r.json()["task"]["step"], "test_send")

        # 第 5 步：测试发送。
        with patch.object(email_routes, "send_test_email",
                          return_value={"sent": True}) as m:
            r = self.client.post(
                f"/api/email/setup/{task_id}/continue", json={
                    "sender": "noreply@example.com",
                    "recipient": "you@example.com",
                    "smtp_username": "ocid1.user.oc1..xxxxxxxx",
                    "smtp_password": FAKE_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["task"]["step"], "done")
        self.assertTrue(r.json()["task"]["test_send"]["sent"])
        m.assert_called_once()
        # 任务里绝不存 SMTP 密码。
        self.assertNotIn(FAKE_PASSWORD, str(r.json()["task"]))

        # 完成后继续调用直接返回 done。
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue", json={})
        self.assertEqual(r.json()["task"]["step"], "done")

    def test_auto_dns_creates_cf_records(self):
        task = self._start()
        task_id = task["task_id"]
        self.client.post(f"/api/email/setup/{task_id}/continue",
                         json={})
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue",
            json={"mode": "auto"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["task"]["step"], "verify")
        applied = r.json()["dns_applied"]
        self.assertEqual(applied["zone_id"], FAKE_ZONE_ID)
        # 只建 required 的记录：DKIM CNAME + SPF，DMARC 不自动建。
        created_types = [(a["record"]["type"], a["record"]["purpose"])
                         for a in applied["applied"]]
        self.assertIn(("CNAME", "dkim"), created_types)
        self.assertIn(("TXT", "spf"), created_types)
        self.assertNotIn(("TXT", "dmarc"), created_types)
        self.assertEqual(self.cf.create_dns_record.call_count, 2)

    def test_auto_dns_without_cf_falls_back_to_manual(self):
        err = CloudflareError("mock cloudflare failure")
        err.kind = "config"
        self._cf_patch.stop()
        self.addCleanup(self._cf_patch.start)
        with patch.object(email_routes, "_get_cf_client",
                          side_effect=err):
            task = self._start()
            task_id = task["task_id"]
            r = self.client.post(
                f"/api/email/setup/{task_id}/continue", json={})
            self.assertFalse(r.json()["cf_configured"])
            self.assertEqual(r.json()["task"]["step"], "dns")
            # auto 模式未配 CF：不报错，返回记录清单，停在 dns 步。
            r = self.client.post(
                f"/api/email/setup/{task_id}/continue",
                json={"mode": "auto"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertFalse(r.json()["cf_configured"])
            self.assertEqual(r.json()["task"]["step"], "dns")
            self.assertIn("dns_records", r.json())

    def test_verify_not_ready_stays(self):
        # 域名还在 CREATING 时 dkim_records 步不停 400：留在本步可重试。
        domain = dict(FAKE_DOMAIN, **{"lifecycle-state": "CREATING"})
        self.cli.sdk_get_email_domain.return_value = domain
        dkim = dict(FAKE_DKIM, **{"lifecycle-state": "CREATING"})
        self.cli.sdk_list_dkims.return_value = [dkim]
        task = self._start()
        task_id = task["task_id"]
        r = self.client.post(f"/api/email/setup/{task_id}/continue",
                             json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["task"]["step"], "dkim_records")
        self.assertIn("还在创建中", r.json().get("message", ""))
        # 域名 ACTIVE、DKIM 还在 CREATING 时：走到 verify，验证不通过停住。
        self.cli.sdk_get_email_domain.return_value = dict(FAKE_DOMAIN)
        self.client.post(f"/api/email/setup/{task_id}/continue",
                         json={})
        self.client.post(f"/api/email/setup/{task_id}/continue",
                         json={"mode": "manual"})
        r = self.client.post(
            f"/api/email/setup/{task_id}/continue", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["verified"])
        # 未通过时停在 verify 步，可重试。
        self.assertEqual(r.json()["task"]["step"], "verify")

    def test_start_invalid_domain(self):
        r = self.client.post("/api/email/setup/start",
                             json={"domain": "not-a-domain"})
        self.assertEqual(r.status_code, 400)
        self.cli.sdk_create_email_domain.assert_not_called()

    def test_unknown_task_404(self):
        r = self.client.get("/api/email/setup/" + "0" * 32)
        self.assertEqual(r.status_code, 404)
        r = self.client.post("/api/email/setup/" + "0" * 32 + "/continue",
                             json={})
        self.assertEqual(r.status_code, 404)

    def test_get_task(self):
        task = self._start()
        r = self.client.get(f"/api/email/setup/{task['task_id']}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["task"]["domain"], "example.com")


class TestFindCfZone(unittest.TestCase):
    def test_exact_and_parent_match(self):
        cf = MagicMock()
        cf.list_zones.return_value = [
            {"id": "a" * 32, "name": "example.com"},
            {"id": "b" * 32, "name": "example.org"}]
        self.assertEqual(
            email_routes._find_cf_zone_id(cf, "example.com"), "a" * 32)
        self.assertEqual(
            email_routes._find_cf_zone_id(cf, "mail.example.com"),
            "a" * 32)
        self.assertIsNone(
            email_routes._find_cf_zone_id(cf, "other.net"))

    def test_longest_match_wins(self):
        cf = MagicMock()
        cf.list_zones.return_value = [
            {"id": "a" * 32, "name": "example.com"},
            {"id": "b" * 32, "name": "mail.example.com"}]
        self.assertEqual(
            email_routes._find_cf_zone_id(cf, "mail.example.com"),
            "b" * 32)


if __name__ == "__main__":
    unittest.main()
