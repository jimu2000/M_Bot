#!/usr/bin/env python3
"""v2.43.23 跨区计费口径修正测试。

账单实证：首尔跨区 A1 1c6g 数小时只有 Block Storage 约
0.0037 SGD/时、计算/内存费一条没有。A1 计算免费额度按租户
总量算（含跨区）：总量在额度内跨区只收硬盘费，超总量计算+
硬盘收费。跨区机仍有费用、熔断优先删除，绝不判免费。
"""

import os
import tempfile
import unittest
from datetime import datetime, timezone

from tgbot.billing import cross_region_reason
from tgbot.cost_guard import (
    classify_instances,
    default_cost_guard,
    plan_cost_guard_downscale,
    run_cost_guard_check,
    select_stop_targets,
)

HOME = "ap-singapore-1"
CROSS = "ap-seoul-1"
NOW = datetime(2026, 12, 12, 4, 0, tzinfo=timezone.utc)


def inst(name, ocpus=1, mem=6, created="2026-01-01T00:00:00Z",
         region=HOME, shape="VM.Standard.A1.Flex"):
    return {
        "id": f"ocid1.instance.oc1..{name}",
        "display-name": name,
        "shape": shape,
        "lifecycle-state": "RUNNING",
        "time-created": created,
        "region": region,
        "shape-config": {"ocpus": ocpus, "memory-in-gbs": mem},
    }


class CrossRegionBillingKindTest(unittest.TestCase):
    def test_cross_within_total_disk_only_still_paid_priority(self):
        # home 2c12 + 跨区 1c6 = 3c18，总量在 4c24 内。
        out = {r["display-name"]: r for r in classify_instances([
            inst("home-main", ocpus=2, mem=12,
                 created="2026-01-01T00:00:00Z"),
            inst("seoul", ocpus=1, mem=6, region=CROSS,
                 created="2026-12-12T00:05:00Z"),
        ], HOME)}
        self.assertEqual(out["home-main"]["classification"], "free")
        seoul = out["seoul"]
        self.assertEqual(seoul["classification"], "paid")
        self.assertEqual(seoul["billing_kind"], "disk_only")
        self.assertTrue(seoul["compute_free"])
        self.assertIn("只收硬盘费", seoul["reason"])
        self.assertIn("boot volume is billed", seoul["reason_en"])
        # paid_only 范围仍选它为目标且排最前，不逃过熔断。
        cfg = default_cost_guard(["DEFAULT"])
        targets, _s, _u = select_stop_targets(
            list(out.values()), cfg, HOME)
        self.assertEqual([r["display-name"] for r in targets],
                         ["seoul"])
        # 额度内降配不省计算费：不产生降配动作。
        actions = plan_cost_guard_downscale(
            list(out.values()), targets, home_region=HOME)
        self.assertEqual(actions, [])

    def test_cross_over_total_compute_and_disk_downscales(self):
        out = {r["display-name"]: r for r in classify_instances([
            inst("home-main", ocpus=4, mem=24,
                 created="2026-01-01T00:00:00Z"),
            inst("seoul", ocpus=2, mem=12, region=CROSS,
                 created="2026-12-12T00:05:00Z"),
        ], HOME)}
        seoul = out["seoul"]
        self.assertEqual(seoul["classification"], "paid")
        self.assertEqual(seoul["billing_kind"], "compute_and_disk")
        self.assertFalse(seoul["compute_free"])
        self.assertIn("计算+硬盘收费", seoul["reason"])
        cfg = default_cost_guard(["DEFAULT"])
        targets, _s, _u = select_stop_targets(
            list(out.values()), cfg, HOME)
        actions = plan_cost_guard_downscale(
            list(out.values()), targets, home_region=HOME)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["name"], "seoul")
        self.assertEqual(
            (actions[0]["to_ocpu"], actions[0]["to_memory_gb"]),
            (1, 6))

    def test_home_within_quota_free_unchanged(self):
        out = classify_instances(
            [inst("main", ocpus=4, mem=24)], HOME)
        self.assertEqual(out[0]["classification"], "free")

    def test_cross_e2_conservative_uncertain_wording(self):
        zh, en = cross_region_reason(
            "VM.Standard.E2.1.Micro", CROSS, HOME)
        self.assertIn("证据不足", zh)
        self.assertIn("保守按付费", zh)
        self.assertIn("conservatively", en)
        out = classify_instances([inst(
            "cross-e2", shape="VM.Standard.E2.1.Micro",
            region=CROSS)], HOME)
        self.assertEqual(out[0]["classification"], "paid")
        self.assertEqual(out[0]["billing_kind"],
                         "cross_e2_uncertain")


class CheckLogTest(unittest.TestCase):
    def _deps(self, cost, instances=None):
        return {
            "profiles": ["DEFAULT"],
            "tenancy": lambda p: "ocid1.tenancy.oc1..aaa",
            "client": lambda p, region=None: region or HOME,
            "fetch_cost": lambda cli, tenancy, now: (cost, "SGD"),
            "label": lambda p: "新加坡",
            "home_region": lambda p: HOME,
            "list_regions": lambda cli, tenancy: [HOME, CROSS],
            "list_instances": lambda cli, tenancy,
                include_shape_config=False: [
                    dict(i) for i in (instances or [])
                    if i.get("region") == cli],
            "attach_ips": lambda cli, items: items,
            "terminate": lambda cli, iid: None,
            "stop": lambda cli, iid: None,
            "resize": lambda *a, **k: None,
        }

    def _cfg(self):
        cfg = default_cost_guard(["DEFAULT"])
        cfg["enabled"] = True
        cfg["thresholds"] = {"DEFAULT": 0.2557}
        return cfg

    def test_below_threshold_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cost_guard_check(
                cfg=self._cfg(), now=NOW, force=True,
                deps=self._deps(0.2491),
                notify=lambda t, b: None,
                path=os.path.join(tmp, "cost_guard.json"))
        log = result["config"]["check_log"]
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["result"], "below_threshold")
        self.assertEqual(log[0]["cost"], 0.2491)
        self.assertEqual(log[0]["threshold"], 0.2557)

    def test_triggered_logged_with_action(self):
        seoul = inst("seoul", region=CROSS,
                     created="2026-12-12T00:05:00Z")
        deps = self._deps(0.30, instances=[seoul])
        terminated = []
        deps["terminate"] = lambda cli, iid: terminated.append(iid)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cost_guard_check(
                cfg=self._cfg(), now=NOW, force=True, deps=deps,
                notify=lambda t, b: None,
                path=os.path.join(tmp, "cost_guard.json"))
        self.assertEqual(terminated, [seoul["id"]])
        log = result["config"]["check_log"]
        self.assertEqual(log[-1]["result"], "triggered")
        self.assertIn("terminated=1", log[-1]["action"])


if __name__ == "__main__":
    unittest.main()
