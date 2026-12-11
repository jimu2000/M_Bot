#!/usr/bin/env python3
"""账单预警 / 每日报告网页展示与 bot 同步测试（v2.43.18）。

覆盖：旧 billing_state.json 兼容、告警历史、手动检查只查不动作、
失败账号保留费用基准、每日报告旧 bot_data 迁移与 web/bot 同步、
网页 API 鉴权与读写。OCI 全部 mock，绝不真停实例。
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from tgbot import billing as bill
from tgbot import config as bot_config
from tgbot import daily_report as daily
import tgbot.handlers_extra as he
from web import config as web_config

TEST_CHAT_ID = 654321
FAKE_SUMMARY = {
    "a1": {"ocpu_used": 1, "ocpu_limit": 4, "ocpu_remaining": 3,
           "memory_used_gb": 6, "memory_limit_gb": 24,
           "memory_remaining_gb": 18, "instances": []},
    "e2": {"count": 0, "limit": 2, "remaining": 2, "instances": []},
    "boot_volume": {"used_gb": 47, "limit_gb": 200,
                    "remaining_gb": 153, "volumes": []},
    "overall_ok": True,
}


def _result(profile="DEFAULT", **kw):
    base = {"profile": profile, "mtd_cost": 0.5, "currency": "SGD",
            "budget": 1.0, "over_budget": False, "stopped": [],
            "stop_errors": [], "free_over": [], "paid_running": [],
            "instances": []}
    base.update(kw)
    return base


class TestBillingReportState(unittest.TestCase):

    def test_public_report_compat_old_state(self):
        state = {"DEFAULT": {"mtd_cost": 0.2457,
                             "checked_at": "2026-12-11T00:00:00+00:00"}}
        report = bill.public_billing_report(
            state, profiles=["DEFAULT"], labels={"DEFAULT": "新加坡"})
        self.assertEqual(report["schedule_time"], "08:00")
        self.assertEqual(report["timezone"], "Asia/Shanghai")
        self.assertEqual(report["last_checked_at"],
                         "2026-12-11T00:00:00+00:00")
        acct = report["accounts"][0]
        self.assertEqual(acct["label"], "新加坡")
        self.assertEqual(acct["mtd_cost"], 0.2457)
        self.assertIsNone(acct["delta"])
        self.assertEqual(acct["status"], "ok")
        self.assertEqual(report["alerts"], [])

    def test_manual_check_read_only_records_history_and_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "billing_state.json")
            bill.save_billing_state(
                {"DEFAULT": {"mtd_cost": 0.2,
                             "checked_at": "2026-12-10T00:00:00+00:00"}},
                path)
            seen = {}

            def check(profile, now=None, stop_paid=True):
                seen["stop_paid"] = stop_paid
                return _result(paid_running=[{
                    "name": "paid-e5", "shape": "VM.Standard.E5.Flex",
                    "region": "ap-singapore-1"}])

            outcome = bill.run_billing_check(
                profiles=["DEFAULT"], labels={"DEFAULT": "新加坡"},
                now=datetime(2026, 12, 11, tzinfo=timezone.utc),
                stop_paid=False, manual=True, check_fn=check, path=path)
            self.assertFalse(seen["stop_paid"])
            self.assertTrue(any("手动检查只查不动作" in alert
                                for alert in outcome["alerts"]))
            self.assertTrue(any("本月费用新增" in alert
                                for alert in outcome["alerts"]))
            saved = bill.load_billing_state(path)
            self.assertEqual(saved["DEFAULT"]["previous_cost"], 0.2)
            self.assertEqual(saved["DEFAULT"]["delta"], 0.3)
            self.assertEqual(saved["DEFAULT"]["source"], "manual")
            self.assertEqual(len(saved["_meta"]["alerts"]), 2)
            report = outcome["report"]
            self.assertEqual(report["accounts"][0]["status"], "alert")
            self.assertEqual(len(report["alerts"]), 2)
            # 网页最近告警倒序：最新一条在最前。
            self.assertEqual(report["alerts"][0]["kind"], "cost_increase")

    def test_failed_account_keeps_old_cost_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "billing_state.json")
            bill.save_billing_state(
                {"DEFAULT": {"mtd_cost": 0.2,
                             "checked_at": "2026-12-10T00:00:00+00:00"}},
                path)
            outcome = bill.run_billing_check(
                profiles=["DEFAULT"],
                now=datetime(2026, 12, 11, tzinfo=timezone.utc),
                check_fn=lambda profile, now=None, stop_paid=True: {
                    "profile": profile, "error": "api down"},
                path=path)
            saved = bill.load_billing_state(path)
            self.assertEqual(saved["DEFAULT"]["mtd_cost"], 0.2)
            self.assertEqual(saved["DEFAULT"]["error"], "api down")
            self.assertEqual(
                outcome["report"]["accounts"][0]["status"], "error")
            self.assertEqual(outcome["alert_records"][0]["kind"],
                             "check_failed")

    def test_alert_history_capped_at_50(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "billing_state.json")
            old_alerts = [{"at": "2026-12-01T00:00:00+00:00",
                           "profile": "DEFAULT", "label": "新加坡",
                           "kind": "cost_increase",
                           "message": f"old-{i}"} for i in range(50)]
            bill.save_billing_state({
                "DEFAULT": {"mtd_cost": 0.2},
                "_meta": {"alerts": old_alerts}}, path)
            bill.run_billing_check(
                profiles=["DEFAULT"],
                check_fn=lambda profile, now=None, stop_paid=True:
                _result(mtd_cost=0.5),
                path=path)
            history = bill.load_billing_state(path)["_meta"]["alerts"]
            self.assertEqual(len(history), 50)
            self.assertEqual(history[0]["message"], "old-1")
            self.assertIn("本月费用新增", history[-1]["message"])


class TestDailyReportSharedState(unittest.TestCase):

    def test_legacy_migration_and_web_off_not_resurrected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "daily_report.json")
            legacy = {"on": True, "chat_id": TEST_CHAT_ID}
            state = daily.load_daily_report_state(
                path, legacy_state=legacy)
            self.assertTrue(state["on"])
            self.assertEqual(state["chat_id"], TEST_CHAT_ID)
            self.assertTrue(os.path.exists(path))
            daily.update_daily_report({"on": False}, path=path)
            # 网页关掉后，旧 bot_data 镜像仍是 on 也不能把开关复活。
            state = daily.load_daily_report_state(
                path, legacy_state=legacy)
            self.assertFalse(state["on"])
            self.assertEqual(state["chat_id"], TEST_CHAT_ID)

    def test_public_hides_chat_id_and_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "daily_report.json")
            daily.update_daily_report(
                {"on": True, "chat_id": TEST_CHAT_ID}, path=path)
            state = daily.record_daily_report_preview(
                "📰 每日报告\n预览", profile="DEFAULT", path=path)
            public = daily.public_daily_report(state)
            self.assertTrue(public["on"])
            self.assertTrue(public["has_chat_id"])
            self.assertNotIn("chat_id", public)
            self.assertIn("预览", public["preview"])
            self.assertEqual(public["schedule_time"], "08:00")


class TestDailyReportBotSync(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = patch.object(bot_config, "DATA_DIR", self._tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        allowed = patch.object(bot_config, "ALLOWED_USER_IDS", {123456})
        allowed.start()
        self.addCleanup(allowed.stop)

    async def test_menu29_and_shared_file_sync_both_ways(self):
        update = MagicMock()
        update.effective_user.id = 123456
        update.effective_chat.id = TEST_CHAT_ID
        update.effective_message.reply_text = AsyncMock()
        context = MagicMock()
        context.bot_data = {"daily_report": {"on": True,
                                             "chat_id": TEST_CHAT_ID}}
        # 旧 bot_data 开着：首次读迁移到共享文件。
        state = he._daily_state(context)
        self.assertTrue(state["on"])
        self.assertTrue(daily.load_daily_report_state()["on"])
        # 网页关掉后，菜单 29 读到关，再点一次重新开启。
        daily.update_daily_report({"on": False})
        await he.handle_daily(update, context)
        self.assertTrue(daily.load_daily_report_state()["on"])
        self.assertTrue(context.bot_data["daily_report"]["on"])
        self.assertEqual(
            daily.load_daily_report_state()["chat_id"], TEST_CHAT_ID)

    async def test_daily_job_records_latest_report(self):
        context = MagicMock()
        context.bot_data = {"daily_report": {"on": True,
                                             "chat_id": TEST_CHAT_ID}}
        context.bot = MagicMock()
        context.bot.send_message = AsyncMock()
        items = [{"computed-amount": 2.5, "currency": "SGD"}]
        with patch.object(he, "get_free_tier_summary",
                          return_value=FAKE_SUMMARY), \
                patch.object(he, "fetch_usage_summary",
                             return_value=items):
            await he.daily_report_job(context)
        context.bot.send_message.assert_awaited_once()
        public = daily.public_daily_report()
        self.assertIn("每日报告", public["preview"])
        self.assertIn("2.50 SGD", public["preview"])
        self.assertIsNotNone(public["last_sent_at"])


class TestBillingDailyReportWebApi(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from web.app import create_app
        from web.auth import LOGIN_GUARD, SESSIONS, hash_password
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password("test-password-123"))
        cls._hash_patcher.start()
        cls.app = create_app()
        cls._login_guard = LOGIN_GUARD
        cls._sessions = SESSIONS

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        from fastapi.testclient import TestClient
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for target, value in (
                ("web.config.DATA_DIR", self._tmp.name),
                ("tgbot.config.DATA_DIR", self._tmp.name)):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        profiles = {"DEFAULT": {"region": "ap-singapore-1",
                                "compartment_id": "ocid1.tenancy.oc1..aaa"}}
        for target, value in (
                ("web.config.PROFILES", profiles),
                ("web.config.DEFAULT_PROFILE", "DEFAULT")):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self._login_guard.reset()
        self._sessions.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.anon = TestClient(self.app)
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": "test-password-123"})
        csrf = self.client.get("/api/auth/csrf-token").json()
        if csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = csrf["csrfToken"]

    def test_requires_login(self):
        for method, url in (("get", "/api/billing-report"),
                            ("post", "/api/billing-report/check"),
                            ("get", "/api/daily-report"),
                            ("put", "/api/daily-report"),
                            ("post", "/api/daily-report/preview")):
            if method == "get":
                r = self.anon.get(url)
            else:
                r = getattr(self.anon, method)(url, json={"on": True})
            # 写请求未登录时可能先被 CSRF 拦 403；读请求应为 401。
            self.assertIn(r.status_code, (401, 403), url)

    def test_billing_report_and_manual_check_read_only(self):
        path = os.path.join(self._tmp.name, "billing_state.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"DEFAULT": {
                "mtd_cost": 0.2457,
                "checked_at": "2026-12-11T00:00:00+00:00"}}, f)
        r = self.client.get("/api/billing-report")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["accounts"][0]["mtd_cost"], 0.2457)
        self.assertEqual(body["alerts"], [])

        fake_outcome = {
            "alerts": [],
            "report": bill.public_billing_report(
                {"DEFAULT": {"mtd_cost": 0.2457,
                             "checked_at": "2026-12-11T01:00:00+00:00"}},
                profiles=["DEFAULT"])}
        with patch("web.routes.monthly_cost.run_billing_check",
                   return_value=fake_outcome) as mock_run:
            r = self.client.post("/api/billing-report/check", json={})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["stop_paid"])
        self.assertTrue(r.json()["manual"])
        self.assertFalse(mock_run.call_args[1]["stop_paid"])
        self.assertTrue(mock_run.call_args[1]["manual"])

    def test_daily_report_toggle_and_preview(self):
        r = self.client.get("/api/daily-report")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["on"])
        self.assertIsNone(r.json()["preview"])

        with patch("web.routes.monthly_cost.load_bark_config",
                   return_value={"chat_id": TEST_CHAT_ID}):
            r = self.client.put("/api/daily-report", json={"on": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["on"])
        self.assertTrue(r.json()["has_chat_id"])
        self.assertNotIn("chat_id", r.json())
        self.assertTrue(daily.load_daily_report_state()["on"])

        items = [{"computed-amount": 2.5, "currency": "SGD"}]
        with patch("web.routes.monthly_cost.get_oci_client",
                   return_value=MagicMock()), \
                patch("web.routes.monthly_cost.get_free_tier_summary",
                      return_value=FAKE_SUMMARY), \
                patch("web.routes.monthly_cost.fetch_usage_summary",
                      return_value=items):
            r = self.client.post("/api/daily-report/preview", json={})
        self.assertEqual(r.status_code, 200)
        self.assertIn("每日报告", r.json()["preview"])
        self.assertIn("2.50 SGD", r.json()["preview"])
        # 预览不改开关。
        self.assertTrue(r.json()["on"])

        r = self.client.put("/api/daily-report", json={"on": False})
        self.assertFalse(r.json()["on"])
        self.assertFalse(daily.load_daily_report_state()["on"])

    def test_monthly_cost_page_has_report_cards(self):
        r = self.client.get("/monthly-cost")
        self.assertEqual(r.status_code, 200)
        self.assertIn("billing-report-card", r.text)
        self.assertIn("daily-report-card", r.text)
        self.assertIn("账单预警", r.text)
        self.assertIn("每日报告", r.text)


if __name__ == "__main__":
    unittest.main()
