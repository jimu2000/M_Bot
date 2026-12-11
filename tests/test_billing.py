#!/usr/bin/env python3
"""账单预警（tgbot/billing.py）与每日账单任务的单元测试。

OCI 调用全部 mock；自动停付费实例的分支用 mock 验证，
绝不真停任何实例。
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from tgbot import billing as bill
from tgbot import config as bot_config
import tgbot.handlers_extra as he

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321


def make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    return context


class TestMonthBounds(unittest.TestCase):

    def test_mid_month(self):
        start, end = bill.month_bounds(
            datetime(2026, 11, 24, 15, 30, tzinfo=timezone.utc))
        self.assertEqual(start, datetime(2026, 11, 1, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_december_rollover(self):
        start, end = bill.month_bounds(
            datetime(2026, 12, 31, tzinfo=timezone.utc))
        self.assertEqual(start, datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2027, 1, 1, tzinfo=timezone.utc))

    def test_month_param(self):
        start, end = bill.month_bounds(month="2026-11")
        self.assertEqual(start, datetime(2026, 11, 1, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_month_param_december_rollover(self):
        start, end = bill.month_bounds(month="2026-12")
        self.assertEqual(start, datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(end, datetime(2027, 1, 1, tzinfo=timezone.utc))

    def test_month_param_invalid(self):
        for bad in ("2026-13", "2026-00", "2026-1", "abc", "2026/11"):
            with self.assertRaises(ValueError, msg=bad):
                bill.month_bounds(month=bad)


class TestFetchMtdCost(unittest.TestCase):

    def test_sums_amounts_and_uses_month_bounds(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 13.46, "currency": "SGD"},
            {"computed-amount": 0.5, "currency": "SGD"},
        ]}}
        total, currency = bill.fetch_mtd_cost(
            cli, "ocid1.tenancy.oc1..aaa",
            now=datetime(2026, 11, 24, tzinfo=timezone.utc))
        self.assertAlmostEqual(total, 13.96)
        self.assertEqual(currency, "SGD")
        args = cli.run.call_args[0][0]
        self.assertEqual(args[:3],
                         ["usage-api", "usage-summary",
                          "request-summarized-usages"])
        self.assertIn("2026-11-01T00:00:00Z", args)
        self.assertIn("2026-12-01T00:00:00Z", args)
        self.assertIn("MONTHLY", args)

    def test_empty_items_zero(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": []}}
        total, currency = bill.fetch_mtd_cost(cli, "tenancy")
        self.assertEqual(total, 0.0)
        self.assertEqual(currency, "SGD")

    def test_blank_currency_falls_back_to_sgd(self):
        # Real API behavior: a zero-cost account returns one entry with amount 0.0 and currency ' ' (blank); a blank currency falls back to SGD. 真实 API 实测：零费用账号返回一个 amount 0.0、currency ' ' 的条目，空白币种要回退到 SGD。
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 0.0, "currency": " "},
        ]}}
        total, currency = bill.fetch_mtd_cost(cli, "tenancy")
        self.assertEqual(total, 0.0)
        self.assertEqual(currency, "SGD")

    def test_month_param_uses_that_month_bounds(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 2.0, "currency": "SGD"},
        ]}}
        total, currency = bill.fetch_mtd_cost(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc),
            month="2026-11")
        self.assertAlmostEqual(total, 2.0)
        args = cli.run.call_args[0][0]
        self.assertIn("2026-11-01T00:00:00Z", args)
        self.assertIn("2026-12-01T00:00:00Z", args)
        self.assertIn("MONTHLY", args)


class TestFetchDailyCosts(unittest.TestCase):

    def test_sums_same_day_items_and_fills_zeros(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 0.10,
             "time-usage-started": "2026-12-02T00:00:00Z"},
            {"computed-amount": 0.05,
             "time-usage-started": "2026-12-02T12:00:00Z"},
            {"computed-amount": 0.25,
             "time-usage-started": "2026-12-05T00:00:00Z"},
            {"computed-amount": 0.123456,
             "time-usage-started": "2026-12-04T00:00:00Z"},
        ]}}
        days = bill.fetch_daily_costs(
            cli, "ocid1.tenancy.oc1..aaa",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc))
        self.assertEqual([d["date"] for d in days],
                         ["2026-12-01", "2026-12-02", "2026-12-03",
                          "2026-12-04", "2026-12-05", "2026-12-06"])
        amounts = {d["date"]: d["amount"] for d in days}
        self.assertAlmostEqual(amounts["2026-12-02"], 0.15)
        self.assertAlmostEqual(amounts["2026-12-05"], 0.25)
        self.assertEqual(amounts["2026-12-04"], 0.1235)
        self.assertEqual(amounts["2026-12-01"], 0.0)
        self.assertEqual(amounts["2026-12-03"], 0.0)
        self.assertEqual(amounts["2026-12-06"], 0.0)

    def test_calls_daily_granularity_with_month_bounds(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": []}}
        bill.fetch_daily_costs(
            cli, "tenancy",
            now=datetime(2026, 11, 24, tzinfo=timezone.utc))
        args = cli.run.call_args[0][0]
        self.assertEqual(args[:3],
                         ["usage-api", "usage-summary",
                          "request-summarized-usages"])
        self.assertIn("2026-11-01T00:00:00Z", args)
        self.assertIn("2026-12-01T00:00:00Z", args)
        self.assertIn("DAILY", args)
        self.assertNotIn("MONTHLY", args)

    def test_items_without_date_skipped(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 9.99},
            {"computed-amount": 1.0, "time-usage-started": ""},
            {"computed-amount": 0.2,
             "time-usage-started": "2026-12-03T00:00:00Z"},
        ]}}
        days = bill.fetch_daily_costs(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc))
        amounts = {d["date"]: d["amount"] for d in days}
        self.assertAlmostEqual(amounts["2026-12-03"], 0.2)
        self.assertAlmostEqual(sum(amounts.values()), 0.2)

    def test_empty_items_all_zero(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": []}}
        days = bill.fetch_daily_costs(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc))
        self.assertEqual(len(days), 6)
        self.assertTrue(all(d["amount"] == 0.0 for d in days))

    def test_historical_month_fills_to_month_end(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": [
            {"computed-amount": 0.3,
             "time-usage-started": "2026-11-30T00:00:00Z"},
        ]}}
        days = bill.fetch_daily_costs(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc),
            month="2026-11")
        self.assertEqual(len(days), 30)
        self.assertEqual(days[0]["date"], "2026-11-01")
        self.assertEqual(days[-1]["date"], "2026-11-30")
        self.assertAlmostEqual(days[-1]["amount"], 0.3)

    def test_current_month_param_fills_to_today(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"items": []}}
        days = bill.fetch_daily_costs(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc),
            month="2026-12")
        self.assertEqual(len(days), 6)
        self.assertEqual(days[-1]["date"], "2026-12-06")


class TestFetchInvoices(unittest.TestCase):

    def _cli(self, items):
        cli = MagicMock()
        cli.region = "ap-singapore-1"
        cli.run.return_value = {"data": {"items": items}}
        return cli

    def test_parses_and_flags_unpaid(self):
        cli = self._cli([
            {"invoice-number": "INV-100",
             "time-invoice": "2026-11-15T00:00:00Z",
             "invoice-amount": 0.25,
             "currency": {"currency-code": "SGD"},
             "invoice-status": "CLOSED", "invoice-amount-due": 0,
             "is-paid": False},
            {"invoice-number": "INV-101",
             "time-invoice": "2026-12-05T00:00:00Z",
             "invoice-amount": 0.5,
             "currency": {"currency-code": "SGD"},
             "invoice-status": "OPEN", "invoice-amount-due": 0.5,
             "is-paid": False},
            {"invoice-number": "INV-102",
             "time-invoice": "2026-10-10T00:00:00Z",
             "invoice-amount": 1.0,
             "currency": {"currency-code": "SGD"},
             "invoice-status": "PAST_DUE", "invoice-amount-due": 1.0,
             "is-paid": False},
        ])
        invoices, available = bill.fetch_invoices(
            cli, "tenancy",
            now=datetime(2026, 12, 6, tzinfo=timezone.utc))
        self.assertTrue(available)
        # Newest first. 按日期倒序。
        self.assertEqual([i["invoice_number"] for i in invoices],
                         ["INV-101", "INV-100", "INV-102"])
        self.assertEqual(invoices[0]["date"], "2026-12-05")
        self.assertAlmostEqual(invoices[0]["total_amount"], 0.5)
        self.assertTrue(invoices[0]["unpaid"])   # OPEN
        self.assertFalse(invoices[1]["unpaid"])  # CLOSED + due 0
        self.assertTrue(invoices[2]["unpaid"])   # not PAID + balance > 0
        args = cli.run.call_args[0][0]
        self.assertEqual(args[:4], ["osp-gateway", "invoice-service",
                                   "invoice", "list"])
        self.assertIn("--osp-home-region", args)
        self.assertIn("ap-singapore-1", args)
        self.assertIn("--compartment-id", args)
        self.assertIn("2026-07-01T00:00:00Z", args)
        self.assertIn("2026-12-06T00:00:00Z", args)

    def test_command_missing_returns_empty_not_available(self):
        cli = MagicMock()
        cli.region = "ap-singapore-1"
        cli.run.side_effect = RuntimeError("invoice API unavailable")
        invoices, available = bill.fetch_invoices(cli, "tenancy")
        self.assertEqual(invoices, [])
        self.assertFalse(available)

    def test_camel_case_fields_accepted(self):
        cli = self._cli([
            {"invoiceNumber": "INV-200",
             "timeInvoice": "2026-11-01T00:00:00Z",
             "invoiceAmount": 0.1,
             "currency": {"currencyCode": "SGD"},
             "invoiceStatus": "CLOSED", "invoiceAmountDue": 0,
             "isPaid": True},
        ])
        invoices, available = bill.fetch_invoices(cli, "tenancy")
        self.assertTrue(available)
        self.assertEqual(invoices[0]["invoice_number"], "INV-200")
        self.assertEqual(invoices[0]["date"], "2026-11-01")
        self.assertFalse(invoices[0]["unpaid"])


class TestListSubscribedRegions(unittest.TestCase):

    def test_only_ready_regions(self):
        cli = MagicMock()
        cli.run.return_value = {"data": [
            {"region-name": "ap-singapore-1", "status": "READY"},
            {"region-name": "ap-seoul-1", "status": "READY"},
            {"region-name": "us-ashburn-1", "status": "NOT_SUBSCRIBED"},
        ]}
        self.assertEqual(bill.list_subscribed_regions(cli, "tenancy"),
                         ["ap-singapore-1", "ap-seoul-1"])


class TestCheckAccountBilling(unittest.TestCase):

    def setUp(self):
        self._profiles = patch.object(
            bot_config, "PROFILES",
            {"DEFAULT": {"region": "ap-singapore-1",
                         "compartment_id": "ocid1.tenancy.oc1..aaa"}})
        self._profiles.start()
        self.addCleanup(self._profiles.stop)
        self.cli = MagicMock()
        self._client = patch.object(bot_config, "get_oci_client",
                                    return_value=self.cli)
        self._client.start()
        self.addCleanup(self._client.stop)
        self._cost = patch.object(bill, "fetch_mtd_cost",
                                  return_value=(0.0, "SGD"))
        self._cost.start()
        self.addCleanup(self._cost.stop)
        self._regions = patch.object(bill, "list_subscribed_regions",
                                     return_value=["ap-singapore-1"])
        self._regions.start()
        self.addCleanup(self._regions.stop)

    def _instances(self, *specs):
        """specs: (name, shape, state, ocpus, mem)。"""
        return [{"display-name": name, "id": f"ocid1.instance.oc1..{i}",
                 "shape": shape, "lifecycle-state": state,
                 "shape-config": {"ocpus": ocpus, "memory-in-gbs": mem}}
                for i, (name, shape, state, ocpus, mem) in enumerate(specs)]

    def test_free_shapes_only_no_stop(self):
        insts = self._instances(
            ("web-server-1", "VM.Standard.A1.Flex", "RUNNING", 1, 6),
            ("AMD_2026-11-24", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
            ("old", "VM.Standard.A1.Flex", "STOPPED", 2, 12),
        )
        with patch.object(bill, "list_instances", return_value=insts), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        mock_stop.assert_not_called()
        self.assertEqual(res["stopped"], [])
        self.assertEqual(res["paid_running"], [])
        self.assertEqual(res["a1_ocpus"], 1)
        self.assertEqual(res["a1_mem"], 6)
        self.assertEqual(res["e2_count"], 1)
        self.assertEqual(res["free_over"], [])

    def test_paid_running_is_stopped(self):
        insts = self._instances(
            ("paid-e5", "VM.Standard.E5.Flex", "RUNNING", 2, 16),
            ("free", "VM.Standard.A1.Flex", "RUNNING", 1, 6),
        )
        with patch.object(bill, "list_instances", return_value=insts), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        mock_stop.assert_called_once()
        self.assertEqual(mock_stop.call_args[0][1],
                         "ocid1.instance.oc1..0")
        self.assertEqual(len(res["stopped"]), 1)
        self.assertEqual(res["stopped"][0]["name"], "paid-e5")
        self.assertEqual(len(res["paid_running"]), 1)

    def test_never_stop_names_protected(self):
        insts = self._instances(
            ("web-server-1", "VM.Standard.E5.Flex", "RUNNING", 2, 16),
        )
        with patch.object(bill, "list_instances", return_value=insts), \
                patch.object(bill, "NEVER_STOP_NAMES", {"web-server-1"}), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        mock_stop.assert_not_called()
        self.assertEqual(res["stopped"], [])
        # Still recorded as paid-and-running (visible in the alert), just not stopped. 仍记录为付费运行中（告警里能看到），只是不停。
        self.assertEqual(len(res["paid_running"]), 1)

    def test_stop_failure_recorded(self):
        insts = self._instances(
            ("paid-e5", "VM.Standard.E5.Flex", "RUNNING", 2, 16),
        )
        with patch.object(bill, "list_instances", return_value=insts), \
                patch.object(bill, "stop_instance",
                             side_effect=RuntimeError("api error")):
            res = bill.check_account_billing("DEFAULT")
        self.assertEqual(res["stopped"], [])
        self.assertEqual(len(res["stop_errors"]), 1)
        self.assertEqual(res["stop_errors"][0]["instance"], "paid-e5")

    def test_free_tier_overruns(self):
        insts = self._instances(
            ("a1-1", "VM.Standard.A1.Flex", "RUNNING", 4, 24),
            ("a1-2", "VM.Standard.A1.Flex", "RUNNING", 1, 6),
            ("e2-1", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
            ("e2-2", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
            ("e2-3", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
        )
        with patch.object(bill, "list_instances", return_value=insts), \
                patch.object(bill, "stop_instance"):
            res = bill.check_account_billing("DEFAULT")
        self.assertEqual(len(res["free_over"]), 2)
        self.assertIn("A1 超免费额度", res["free_over"][0])
        self.assertIn("E2.1.Micro 3 台", res["free_over"][1])

    def test_region_list_failure_does_not_abort(self):
        with patch.object(bill, "list_instances",
                          side_effect=RuntimeError("region down")), \
                patch.object(bill, "stop_instance"):
            res = bill.check_account_billing("DEFAULT")
        self.assertEqual(res["instances"][0]["region"], "ap-singapore-1")
        self.assertIn("region down", res["instances"][0]["error"])


    def _cross_region_setup(self, by_region, home="ap-singapore-1"):
        self._profiles.stop()
        self._profiles = patch.object(
            bot_config, "PROFILES",
            {"DEFAULT": {"region": home,
                         "compartment_id": "ocid1.tenancy.oc1..aaa"}})
        self._profiles.start()
        self.addCleanup(self._profiles.stop)
        self._regions.stop()
        self._regions = patch.object(
            bill, "list_subscribed_regions",
            return_value=list(by_region))
        self._regions.start()
        self.addCleanup(self._regions.stop)
        self._client.stop()
        self._client = patch.object(
            bot_config, "get_oci_client",
            side_effect=lambda profile=None, region=None:
                region or home)
        self._client.start()
        self.addCleanup(self._client.stop)
        return patch.object(
            bill, "list_instances",
            side_effect=lambda cli, tenancy: by_region[cli])

    def test_cross_region_a1_e2_paid_auto_stopped_tenant_quota(self):
        by_region = {
            "ap-singapore-1": self._instances(
                ("home-main", "VM.Standard.A1.Flex", "RUNNING", 4, 24),
                ("home-e0", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
                ("home-e1", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
            ),
            "ap-seoul-1": [
                {"display-name": "cross-a1",
                 "id": "ocid1.instance.oc1..crossa1",
                 "shape": "VM.Standard.A1.Flex",
                 "lifecycle-state": "RUNNING",
                 "shape-config": {"ocpus": 1, "memory-in-gbs": 6}},
                {"display-name": "cross-e2",
                 "id": "ocid1.instance.oc1..crosse2",
                 "shape": "VM.Standard.E2.1.Micro",
                 "lifecycle-state": "RUNNING",
                 "shape-config": {"ocpus": 1, "memory-in-gbs": 1}},
            ],
        }
        with self._cross_region_setup(by_region), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        self.assertEqual(
            sorted(c[0][1] for c in mock_stop.call_args_list),
            ["ocid1.instance.oc1..crossa1",
             "ocid1.instance.oc1..crosse2"])
        self.assertEqual(
            sorted(r["name"] for r in res["paid_running"]),
            ["cross-a1", "cross-e2"])
        for rec in res["paid_running"]:
            self.assertTrue(rec["cross_region"])
            self.assertIn("跨区", rec["reason"])
        by_name = {r["name"]: r for r in res["paid_running"]}
        # home 4c/24g 已占满租户总量，跨区 1c/6g 超总量：
        # 计算+硬盘收费。E2 跨区保守判定注明不确定。
        self.assertEqual(by_name["cross-a1"]["billing_kind"],
                         "compute_and_disk")
        self.assertIn("计算+硬盘收费", by_name["cross-a1"]["reason"])
        self.assertEqual(by_name["cross-e2"]["billing_kind"],
                         "cross_e2_uncertain")
        self.assertIn("证据不足", by_name["cross-e2"]["reason"])
        # A1 按租户总量统计（含跨区）：5c/30g 超限；E2 home 2 台。
        self.assertEqual(res["a1_ocpus"], 5)
        self.assertEqual(res["e2_count"], 2)
        self.assertTrue(any("租户总量" in x
                            for x in res["free_over"]))
        alerts = bill.collect_billing_alerts(
            [res], {"DEFAULT": {"mtd_cost": 0.0}})
        self.assertTrue(any("cross-a1" in a and "ap-seoul-1" in a
                            and "跨区" in a for a in alerts))

    def test_cross_region_protected_and_manual_not_stopped(self):
        by_region = {
            "ap-singapore-1": [],
            "ap-seoul-1": [
                {"display-name": "cross-main",
                 "id": "ocid1.instance.oc1..crossmain",
                 "shape": "VM.Standard.A1.Flex",
                 "lifecycle-state": "RUNNING",
                 "shape-config": {"ocpus": 1, "memory-in-gbs": 6}},
            ],
        }
        with self._cross_region_setup(by_region), \
                patch.object(bill, "NEVER_STOP_NAMES",
                             {"cross-main"}), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        mock_stop.assert_not_called()
        self.assertEqual(len(res["paid_running"]), 1)
        alerts = bill.collect_billing_alerts(
            [res], {"DEFAULT": {"mtd_cost": 0.0}})
        self.assertTrue(any("保护名单" in a and "跨区" in a
                            for a in alerts))
        # 网页手动检查只查不动作。
        with self._cross_region_setup(by_region), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT",
                                             stop_paid=False)
        mock_stop.assert_not_called()
        alerts = bill.collect_billing_alerts(
            [res], {"DEFAULT": {"mtd_cost": 0.0}}, manual=True)
        self.assertTrue(any("只查不动作" in a and "跨区" in a
                            for a in alerts))

    def test_missing_home_region_uncertain_alert_only(self):
        by_region = {
            "ap-singapore-1": self._instances(
                ("a1", "VM.Standard.A1.Flex", "RUNNING", 1, 6),
                ("e2", "VM.Standard.E2.1.Micro", "RUNNING", 1, 1),
                ("paid", "VM.Standard.E5.Flex", "RUNNING", 2, 16),
            ),
        }
        with self._cross_region_setup(by_region, home=""), \
                patch.object(bill, "stop_instance") as mock_stop:
            res = bill.check_account_billing("DEFAULT")
        # A1/E2 判定不明绝不停；非免费规格仍自动停。
        mock_stop.assert_called_once()
        self.assertEqual(
            sorted(r["name"] for r in res["uncertain"]),
            ["a1", "e2"])
        self.assertEqual([r["name"] for r in res["paid_running"]],
                         ["paid"])
        alerts = bill.collect_billing_alerts(
            [res], {"DEFAULT": {"mtd_cost": 0.0}})
        self.assertTrue(any("判定不明" in a and "只报警未停机" in a
                            for a in alerts))

    def test_over_budget_flag(self):
        self._cost.stop()
        with patch.object(bill, "fetch_mtd_cost",
                          return_value=(13.46, "SGD")), \
                patch.object(bill, "list_instances", return_value=[]):
            res = bill.check_account_billing("DEFAULT")
        self.assertTrue(res["over_budget"])
        self.assertEqual(res["mtd_cost"], 13.46)


class TestBillingState(unittest.TestCase):

    def test_roundtrip_and_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "billing_state.json")
            self.assertEqual(bill.load_billing_state(path), {})
            state = {"DEFAULT": {"mtd_cost": 13.46,
                                 "checked_at": "2026-11-24T00:00:00Z"}}
            bill.save_billing_state(state, path)
            self.assertEqual(bill.load_billing_state(path), state)
            with open(path, "w", encoding="utf-8") as f:
                f.write("{bad")
            self.assertEqual(bill.load_billing_state(path), {})


class TestCollectBillingAlerts(unittest.TestCase):

    def _res(self, profile="DEFAULT", **kw):
        base = {"profile": profile, "mtd_cost": 0.0, "currency": "SGD",
                "budget": 1.0, "over_budget": False, "stopped": [],
                "stop_errors": [], "free_over": [], "paid_running": []}
        base.update(kw)
        return base

    def test_no_change_no_alerts(self):
        res = [self._res(mtd_cost=0.0)]
        self.assertEqual(
            bill.collect_billing_alerts(
                res, {"DEFAULT": {"mtd_cost": 0.0}}), [])

    def test_first_run_no_prev_no_cost_alert(self):
        # First run with no previous state and zero cost: no alert. 首次运行无上次状态、费用为 0：不告警。
        self.assertEqual(bill.collect_billing_alerts([self._res()], {}), [])

    def test_over_budget_alone_no_alert(self):
        # Over budget but no new charges (a known historical bill): do not alert again. 已超预算但无新增收费（已知历史账单）：不重复告警。
        res = [self._res(mtd_cost=13.46, over_budget=True)]
        self.assertEqual(
            bill.collect_billing_alerts(
                res, {"DEFAULT": {"mtd_cost": 13.46}}), [])

    def test_cost_increase_alert(self):
        res = [self._res(mtd_cost=0.5)]
        alerts = bill.collect_billing_alerts(
            res, {"DEFAULT": {"mtd_cost": 0.2}})
        self.assertEqual(len(alerts), 1)
        self.assertIn("本月费用新增 0.3 SGD", alerts[0])
        self.assertIn("当前 0.50 SGD", alerts[0])
        self.assertIn("预算 1.00 SGD", alerts[0])

    def test_tiny_increase_no_alert(self):
        # An increase <= 0.01 (rounding noise): no alert. 增加 <= 0.01（四舍五入噪声）：不告警。
        res = [self._res(mtd_cost=0.205)]
        self.assertEqual(
            bill.collect_billing_alerts(
                res, {"DEFAULT": {"mtd_cost": 0.2}}), [])

    def test_protected_paid_instance_alert(self):
        res = [self._res(
            paid_running=[{"name": "protected-server",
                           "shape": "VM.Standard.E5.Flex",
                           "region": "ap-singapore-1"}])]
        alerts = bill.collect_billing_alerts(res, {})
        self.assertEqual(len(alerts), 1)
        self.assertIn("在跑但未停（在保护名单）", alerts[0])

    def test_cost_decrease_no_alert(self):
        res = [self._res(mtd_cost=0.1)]
        self.assertEqual(
            bill.collect_billing_alerts(
                res, {"DEFAULT": {"mtd_cost": 0.5}}), [])

    def test_stopped_and_errors_and_over(self):
        res = [self._res(
            stopped=[{"name": "paid-e5", "shape": "VM.Standard.E5.Flex",
                      "region": "ap-singapore-1"}],
            stop_errors=[{"instance": "paid-e4", "error": "api error"}],
            free_over=["A1 超免费额度: 5 OCPU / 30 GB (上限 4 OCPU / 24 GB)"])]
        alerts = bill.collect_billing_alerts(res, {})
        self.assertEqual(len(alerts), 3)
        self.assertIn("已自动停掉付费实例 paid-e5", alerts[0])
        self.assertIn("停付费实例 paid-e4 失败", alerts[1])
        self.assertIn("A1 超免费额度", alerts[2])

    def test_check_error_alert(self):
        res = [{"profile": "DEFAULT", "error": "api down"}]
        alerts = bill.collect_billing_alerts(res, {})
        self.assertEqual(len(alerts), 1)
        self.assertIn("账单检查失败", alerts[0])

    def test_fmt_billing_alerts(self):
        text = bill.fmt_billing_alerts(["a", "b"])
        self.assertIn("Oracle 账单预警", text)
        self.assertIn("• a", text)
        self.assertIn("• b", text)


class TestBillingCheckJob(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self._profiles = patch.object(
            bot_config, "PROFILES",
            {"DEFAULT": {"region": "ap-singapore-1",
                         "compartment_id": "ocid1.tenancy.oc1..aaa"}})
        self._profiles.start()
        self.addCleanup(self._profiles.stop)
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)
        self.saved_state = None
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._data_dir = patch.object(bot_config, "DATA_DIR", self._tmp.name)
        self._data_dir.start()
        self.addCleanup(self._data_dir.stop)

        def _save(state, path=None):
            self.saved_state = state
            return state
        self._save = patch.object(bill, "save_billing_state",
                                  side_effect=_save)
        self._save.start()
        self.addCleanup(self._save.stop)

    async def test_no_alerts_silent_but_saves_state(self):
        res = {"profile": "DEFAULT", "mtd_cost": 0.0, "currency": "SGD",
               "budget": 1.0, "over_budget": False, "stopped": [],
               "stop_errors": [], "free_over": []}
        context = make_context()
        with patch.object(he, "check_account_billing",
                          return_value=res), \
                patch.object(bill, "load_billing_state",
                             return_value={"DEFAULT": {"mtd_cost": 0.0}}), \
                patch.object(he, "notify_dual") as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_not_called()
        self.assertEqual(self.saved_state["DEFAULT"]["mtd_cost"], 0.0)

    async def test_alerts_notify_dual_with_bark_chat_id(self):
        res = {"profile": "DEFAULT", "mtd_cost": 13.46, "currency": "SGD",
               "budget": 1.0, "over_budget": True, "stopped": [],
               "stop_errors": [], "free_over": [], "paid_running": []}
        context = make_context()
        with patch.object(he, "check_account_billing",
                          return_value=res), \
                patch.object(bill, "load_billing_state",
                             return_value={"DEFAULT": {"mtd_cost": 10.0}}), \
                patch.object(he, "load_bark_config",
                             return_value={"chat_id": TEST_CHAT_ID}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_called_once()
        args, kwargs = mock_notify.call_args
        self.assertEqual(args[1], TEST_CHAT_ID)
        self.assertIn("账单预警", args[2])
        self.assertIn("13.46 SGD", args[3])
        self.assertEqual(kwargs.get("group"), "oracle-billing")

    async def test_alerts_fall_back_to_allowed_user(self):
        res = {"profile": "DEFAULT", "mtd_cost": 0.5, "currency": "SGD",
               "budget": 1.0, "over_budget": False, "stopped": [],
               "stop_errors": [], "free_over": []}
        context = make_context()
        with patch.object(he, "check_account_billing",
                          return_value=res), \
                patch.object(bill, "load_billing_state",
                             return_value={"DEFAULT": {"mtd_cost": 0.2}}), \
                patch.object(he, "load_bark_config",
                             return_value={"chat_id": None}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_called_once()
        self.assertEqual(mock_notify.call_args[0][1], TEST_USER_ID)

    async def test_account_error_alerts(self):
        context = make_context()
        with patch.object(he, "check_account_billing",
                          side_effect=RuntimeError("api down")), \
                patch.object(bill, "load_billing_state", return_value={}), \
                patch.object(he, "load_bark_config",
                             return_value={"chat_id": TEST_CHAT_ID}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_called_once()
        self.assertIn("账单检查失败",
                      mock_notify.call_args[0][3])
        # A failed account keeps no fabricated cost; the error snapshot is
        # recorded for the web card and the old cost baseline is preserved
        # when one exists. 检查失败不编造费用；错误快照供网页展示，
        # 有旧费用时保留旧基准。
        self.assertNotIn("mtd_cost", self.saved_state["DEFAULT"])
        self.assertIn("api down", self.saved_state["DEFAULT"]["error"])

    async def test_paid_instance_alert_pins(self):
        res = {"profile": "DEFAULT", "mtd_cost": 13.46, "currency": "SGD",
               "budget": 1.0, "over_budget": True,
               "stopped": [{"name": "paid-e5", "shape": "VM.Standard.E5.Flex",
                            "region": "ap-singapore-1"}],
               "stop_errors": [], "free_over": [],
               "paid_running": [{"name": "paid-e5"}]}
        context = make_context()
        with patch.object(he, "check_account_billing",
                          return_value=res), \
                patch.object(bill, "load_billing_state",
                             return_value={"DEFAULT": {"mtd_cost": 13.46}}), \
                patch.object(he, "load_bark_config",
                             return_value={"chat_id": TEST_CHAT_ID}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_called_once()
        self.assertTrue(mock_notify.call_args[1].get("pin"))

    async def test_fee_only_alert_does_not_pin(self):
        res = {"profile": "DEFAULT", "mtd_cost": 0.5, "currency": "SGD",
               "budget": 1.0, "over_budget": False, "stopped": [],
               "stop_errors": [], "free_over": [], "paid_running": []}
        context = make_context()
        with patch.object(he, "check_account_billing",
                          return_value=res), \
                patch.object(bill, "load_billing_state",
                             return_value={"DEFAULT": {"mtd_cost": 0.2}}), \
                patch.object(he, "load_bark_config",
                             return_value={"chat_id": TEST_CHAT_ID}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as mock_notify:
            await he.billing_check_job(context)
        mock_notify.assert_called_once()
        self.assertFalse(mock_notify.call_args[1].get("pin"))


if __name__ == "__main__":
    unittest.main()
