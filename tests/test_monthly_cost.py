#!/usr/bin/env python3
"""“本月消费”菜单（v2.37.3）的单元测试。

覆盖：
- tgbot/billing.collect_monthly_costs：多 item 累加、币种空白回退 SGD、
  超预算判断、费用为 0 正常显示、单账号失败不影响其他账号、订阅区域。
- handlers_extra.fmt_monthly_costs：中英文文案、失败账号单列、按币种合计。
- 菜单接线：47 号在 ORACLE_MENU_ITEMS 里、i18n 标签一致、_DISPATCH 有 handler。
- Web：GET /api/monthly-cost 返回三账号汇总与合计，未登录 401。

OCI 调用全部 mock，不碰真实 API。
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import billing as bill
import tgbot.handlers_extra as he
from tgbot.keyboards import ORACLE_MENU_ITEMS
import tgbot.i18n as bot_i18n


def _usage_cli(items, regions=None):
    """fake OCI client：usage-summary 返回 items，区域订阅返回 regions。"""
    cli = MagicMock()

    def _run(args):
        if args[:2] == ["usage-api", "usage-summary"]:
            return {"data": {"items": items}}
        if args[:2] == ["iam", "region-subscription"]:
            return {"data": [{"region-name": r, "status": "READY"}
                             for r in (regions or [])]}
        raise AssertionError(f"unexpected OCI call: {args}")

    cli.run.side_effect = _run
    return cli


class TestCollectMonthlyCosts(unittest.TestCase):

    def test_sums_items_and_lists_regions(self):
        cli = _usage_cli(
            [{"computed-amount": 0.4, "currency": "SGD"},
             {"computed-amount": 0.35, "currency": "SGD"}],
            regions=["ap-singapore-1", "us-sanjose-1"])
        results = bill.collect_monthly_costs(
            profiles=["P1"], labels={"P1": "新加坡"},
            now=datetime(2026, 12, 6, tzinfo=timezone.utc),
            client_factory=lambda p: (cli, "ocid1.tenancy.oc1..aaa"))
        self.assertEqual(len(results), 1)
        entry = results[0]
        self.assertAlmostEqual(entry["mtd_cost"], 0.75)
        self.assertEqual(entry["currency"], "SGD")
        self.assertEqual(entry["budget"], 1.0)
        self.assertFalse(entry["over_budget"])
        self.assertEqual(entry["regions"],
                         ["ap-singapore-1", "us-sanjose-1"])
        self.assertEqual(entry["month"], "2026-12")
        self.assertNotIn("error", entry)

    def test_zero_cost_is_normal_not_failure(self):
        # 零费用账号：用量 API 返回一个 amount 0.0、currency ' ' 的条目。
        cli = _usage_cli([{"computed-amount": 0.0, "currency": " "}])
        results = bill.collect_monthly_costs(
            profiles=["P1"], labels={"P1": "新加坡"},
            client_factory=lambda p: (cli, "tenancy"))
        entry = results[0]
        self.assertEqual(entry["mtd_cost"], 0.0)
        self.assertEqual(entry["currency"], "SGD")
        self.assertFalse(entry["over_budget"])
        self.assertNotIn("error", entry)

    def test_over_budget(self):
        cli = _usage_cli([{"computed-amount": 1.5, "currency": "SGD"}])
        results = bill.collect_monthly_costs(
            profiles=["P1"], labels={"P1": "新加坡"},
            client_factory=lambda p: (cli, "tenancy"))
        self.assertTrue(results[0]["over_budget"])

    def test_one_account_failure_does_not_block_others(self):
        good = _usage_cli([{"computed-amount": 0.2, "currency": "SGD"}])

        def factory(profile):
            if profile == "BAD":
                raise RuntimeError("usage API boom")
            return good, "tenancy"

        results = bill.collect_monthly_costs(
            profiles=["GOOD", "BAD", "GOOD2"],
            labels={"GOOD": "新加坡", "BAD": "圣何塞", "GOOD2": "芝加哥"},
            client_factory=factory)
        self.assertEqual(len(results), 3)
        self.assertAlmostEqual(results[0]["mtd_cost"], 0.2)
        self.assertIn("error", results[1])
        self.assertIn("boom", results[1]["error"])
        self.assertAlmostEqual(results[2]["mtd_cost"], 0.2)
        self.assertEqual(results[1]["label"], "圣何塞")


class TestFmtMonthlyCosts(unittest.TestCase):

    def _entries(self):
        return [
            {"profile": "A", "label": "新加坡", "month": "2026-12",
             "mtd_cost": 0.0, "currency": "SGD", "budget": 1.0,
             "over_budget": False, "regions": ["ap-singapore-1"]},
            {"profile": "B", "label": "圣何塞", "month": "2026-12",
             "mtd_cost": 1.5, "currency": "SGD", "budget": 1.0,
             "over_budget": True, "regions": ["us-sanjose-1"]},
            {"profile": "C", "label": "芝加哥", "error": "boom"},
        ]

    def test_zh_lines(self):
        text = he.fmt_monthly_costs(self._entries(), lang="zh")
        self.assertIn("本月消费（2026-12，3 个账号）", text)
        self.assertIn("新加坡：0.00 SGD（预算 1.00 SGD） ✅ 未超预算", text)
        self.assertIn("圣何塞：1.50 SGD（预算 1.00 SGD） ⚠️ 已超预算", text)
        self.assertIn("芝加哥：查询失败", text)
        self.assertIn("订阅区域：ap-singapore-1", text)
        self.assertIn("合计：1.50 SGD", text)

    def test_en_lines(self):
        text = he.fmt_monthly_costs(self._entries(), lang="en")
        self.assertIn("This month's cost (2026-12, 3 accounts)", text)
        self.assertIn("Within budget", text)
        self.assertIn("Over budget", text)
        self.assertIn("Grand total: 1.50 SGD", text)

    def test_no_accounts(self):
        self.assertIn("没有配置任何账号",
                      he.fmt_monthly_costs([], lang="zh"))


class TestMonthlyCostMenuWiring(unittest.TestCase):

    def test_menu_item_47(self):
        keys = dict(ORACLE_MENU_ITEMS)
        self.assertEqual(keys["monthly_cost"], "47. 本月消费")
        self.assertEqual(len(ORACLE_MENU_ITEMS), 46)
        # 1-34 不重排：13 仍缺失，46 仍是 Cloudflare 优选 IP。
        self.assertEqual(keys["cfip"], "46. Cloudflare 优选 IP")
        self.assertNotIn("13. profile管理", keys.values())
        entry = bot_i18n.STRINGS["menu.monthly_cost"]
        self.assertEqual(entry["zh"], "47. 本月消费")
        self.assertEqual(entry["en"], "47. This Month's Cost")

    def test_dispatch_has_handler(self):
        self.assertIn("monthly_cost", he._DISPATCH)
        self.assertIs(he._DISPATCH["monthly_cost"], he.handle_monthly_cost)


class TestMonthlyCostWebApi(unittest.TestCase):
    """GET /api/monthly-cost（TestClient + mock 汇总函数）。"""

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
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        self._login_guard.reset()
        self._sessions.reset()
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": "test-password-123"})

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_monthly_cost_summary(self):
        fake = [
            {"profile": "A", "label": "新加坡", "month": "2026-12",
             "mtd_cost": 0.0, "currency": "SGD", "budget": 1.0,
             "over_budget": False, "regions": ["ap-singapore-1"]},
            {"profile": "B", "label": "圣何塞", "month": "2026-12",
             "mtd_cost": 0.5, "currency": "SGD", "budget": 1.0,
             "over_budget": False, "regions": ["us-sanjose-1"]},
            {"profile": "C", "label": "芝加哥", "error": "boom"},
        ]
        with patch("web.routes.monthly_cost.collect_monthly_costs",
                   return_value=fake), \
             patch("web.routes.monthly_cost.get_region_counts",
                   return_value={}):
            r = self.client.get("/api/monthly-cost")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["month"], "2026-12")
        self.assertEqual(body["budget"], 1.0)
        self.assertEqual(len(body["accounts"]), 3)
        self.assertEqual(body["accounts"][0]["mtd_cost"], 0.0)
        self.assertEqual(body["accounts"][2]["error"], "boom")
        self.assertEqual(body["totals"], {"SGD": 0.5})

    def test_monthly_cost_requires_login(self):
        r = self.anon.get("/api/monthly-cost")
        self.assertEqual(r.status_code, 401)

    def test_monthly_cost_page_renders(self):
        r = self.client.get("/monthly-cost")
        self.assertEqual(r.status_code, 200)
        self.assertIn("monthly_cost.js", r.text)
        self.assertIn("本月消费", r.text)


if __name__ == "__main__":
    unittest.main()
