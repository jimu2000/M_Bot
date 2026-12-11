#!/usr/bin/env python3
"""成本熔断（金额止损）测试：配置确认门控、付费判定、触发执行。

全部 mock，不碰真实 OCI：run_cost_guard_check 的 deps 注入假实现，
通知注入收集器。重点覆盖安全规则：保护名单永不停、判定不明只
报警、删盘只删孤儿盘、释放 IP 只删未绑定、默认全关。
"""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from tgbot import cost_guard
from tgbot.cost_guard import (
    classify_instances,
    default_cost_guard,
    load_cost_guard,
    run_cost_guard_check,
    select_stop_targets,
    update_cost_guard,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
PROFILES = ["DEFAULT", "ACCOUNT2"]


def inst(name, shape="VM.Standard.A1.Flex", state="RUNNING",
         ocpus=1, mem=6, created="2026-01-01T00:00:00Z",
         region="ap-singapore-1", ip=None, iid=None):
    rec = {
        "id": iid or f"ocid1.instance.oc1..{name}",
        "display-name": name,
        "shape": shape,
        "lifecycle-state": state,
        "time-created": created,
        "region": region,
        "shape-config": {"ocpus": ocpus, "memory-in-gbs": mem},
    }
    if ip:
        rec["public-ip"] = ip
    return rec


class ConfigGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "cost_guard.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_off_paid_only_no_delete(self):
        cfg = default_cost_guard(PROFILES)
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["check_interval_hours"], 1)
        self.assertEqual(cfg["action"], "alert_stop")
        self.assertEqual(cfg["scope"], "paid_only")
        self.assertFalse(cfg["release_unbound_ips"])
        self.assertFalse(cfg["delete_excess_volumes"])
        self.assertEqual(cfg["thresholds"],
                         {"DEFAULT": 1.0, "ACCOUNT2": 1.0})

    def test_enable_requires_acknowledgement(self):
        with self.assertRaises(ValueError):
            update_cost_guard({"enabled": True}, self.path, PROFILES)
        self.assertFalse(load_cost_guard(self.path, PROFILES)["enabled"])
        cfg = update_cost_guard(
            {"enabled": True, "acknowledged_enable": True},
            self.path, PROFILES)
        self.assertTrue(cfg["enabled"])

    def test_include_free_requires_capacity_ack(self):
        with self.assertRaises(ValueError):
            update_cost_guard({"scope": "include_free"},
                              self.path, PROFILES)
        cfg = update_cost_guard(
            {"scope": "include_free",
             "acknowledged_capacity_risk": True}, self.path, PROFILES)
        self.assertEqual(cfg["scope"], "include_free")

    def test_delete_depths_require_separate_ack(self):
        with self.assertRaises(ValueError):
            update_cost_guard({"release_unbound_ips": True},
                              self.path, PROFILES)
        with self.assertRaises(ValueError):
            update_cost_guard({"delete_excess_volumes": True},
                              self.path, PROFILES)
        cfg = update_cost_guard(
            {"release_unbound_ips": True,
             "acknowledged_release_ips": True,
             "delete_excess_volumes": True,
             "acknowledged_delete_volumes": True},
            self.path, PROFILES)
        self.assertTrue(cfg["release_unbound_ips"])
        self.assertTrue(cfg["delete_excess_volumes"])

    def test_thresholds_per_profile_and_validation(self):
        cfg = update_cost_guard({"thresholds": {"DEFAULT": 0.01}},
                                self.path, PROFILES)
        self.assertEqual(cfg["thresholds"]["DEFAULT"], 0.01)
        self.assertEqual(cfg["thresholds"]["ACCOUNT2"], 1.0)
        with self.assertRaises(ValueError):
            update_cost_guard({"thresholds": {"DEFAULT": 0}},
                              self.path, PROFILES)
        with self.assertRaises(ValueError):
            update_cost_guard({"thresholds": {"NOPE": 1}},
                              self.path, PROFILES)
        with self.assertRaises(ValueError):
            update_cost_guard({"check_interval_hours": 2},
                              self.path, PROFILES)


class ClassifyTest(unittest.TestCase):
    def test_non_free_shape_is_paid(self):
        out = classify_instances([inst("paid1", shape="VM.Standard3.Flex")])
        self.assertEqual(out[0]["classification"], "paid")

    def test_a1_within_quota_free_excess_paid_by_creation(self):
        main = inst("main", ocpus=4, mem=24,
                    created="2026-01-01T00:00:00Z")
        extra = inst("extra", ocpus=1, mem=6,
                     created="2026-06-01T00:00:00Z")
        out = {r["display-name"]: r
               for r in classify_instances([extra, main])}
        self.assertEqual(out["main"]["classification"], "free")
        self.assertEqual(out["extra"]["classification"], "paid")

    def test_a1_single_oversize_paid(self):
        out = classify_instances([inst("big", ocpus=8, mem=48)])
        self.assertEqual(out[0]["classification"], "paid")

    def test_a1_missing_shape_config_uncertain(self):
        rec = inst("mystery")
        rec["shape-config"] = {}
        out = classify_instances([rec])
        self.assertEqual(out[0]["classification"], "uncertain")

    def test_e2_third_is_paid(self):
        items = [inst(f"e{i}", shape="VM.Standard.E2.1.Micro",
                      ocpus=1, mem=1,
                      created=f"2026-0{i + 1}-01T00:00:00Z")
                 for i in range(3)]
        out = classify_instances(items)
        self.assertEqual([r["classification"] for r in out],
                         ["free", "free", "paid"])

    def test_stopped_not_classified(self):
        out = classify_instances([inst("off", state="STOPPED",
                                       shape="VM.Standard3.Flex")])
        self.assertEqual(out[0]["classification"], "not_running")

    def test_protected_never_targeted(self):
        cfg = default_cost_guard(PROFILES)
        cfg["protected"] = ["main"]
        cfg["scope"] = "include_free"
        classified = classify_instances([
            inst("main", ocpus=4, mem=24),
            inst("extra", ocpus=1, mem=6,
                 created="2026-06-01T00:00:00Z"),
        ])
        targets, skipped, _ = select_stop_targets(classified, cfg)
        self.assertEqual([r["display-name"] for r in targets], ["extra"])
        self.assertEqual([r["display-name"] for r in skipped], ["main"])

    def test_env_protected_ip_never_targeted(self):
        cfg = default_cost_guard(PROFILES)
        classified = classify_instances([
            inst("paidmain", shape="VM.Standard3.Flex",
                 ip="203.0.113.10")])
        with mock.patch.dict(os.environ,
                             {"MBOT_PROTECTED_DD_IPS": "203.0.113.10"}):
            targets, skipped, _ = select_stop_targets(classified, cfg)
        self.assertEqual(targets, [])
        self.assertEqual(len(skipped), 1)


class RunCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "cost_guard.json")
        self.stopped = []
        self.deleted_ips = []
        self.deleted_vols = []
        self.notices = []
        self.instances = [
            inst("main", ocpus=4, mem=24, ip="203.0.113.10"),
            inst("extra", ocpus=1, mem=6,
                 created="2026-06-01T00:00:00Z"),
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def deps(self, cost=0.25):
        return {
            "profiles": ["DEFAULT"],
            "label": lambda name: "新加坡",
            "client": lambda profile, region=None: object(),
            "tenancy": lambda profile: "ocid1.tenancy.oc1..x",
            "fetch_cost": lambda cli, tid, now=None: (cost, "SGD"),
            "list_regions": lambda cli, tid: ["ap-singapore-1"],
            "list_instances": lambda cli, tid, include_shape_config=False:
                [dict(i) for i in self.instances],
            "attach_ips": lambda cli, items: items,
            "stop": lambda cli, iid: self.stopped.append(iid),
            "list_unbound_ips": lambda cli, tid: [
                {"id": "ip1", "ip-address": "203.0.113.99"}],
            "delete_ip": lambda cli, iid: self.deleted_ips.append(iid),
            "total_boot_gb": lambda cli, tid: 247,
            "list_orphan_volumes": lambda cli, tid: [
                {"id": "vol1", "display-name": "orphan",
                 "size-in-gbs": 47}],
            "delete_volume": lambda cli, vid:
                self.deleted_vols.append(vid),
        }

    def cfg(self, **over):
        cfg = default_cost_guard(["DEFAULT"])
        cfg["enabled"] = True
        cfg["thresholds"] = {"DEFAULT": 0.01}
        cfg["protected"] = ["main"]
        cfg.update(over)
        return cfg

    def run_check(self, cfg=None, **kw):
        return run_cost_guard_check(
            cfg=cfg or self.cfg(), now=NOW, force=True,
            deps=self.deps(), notify=lambda t, b:
            self.notices.append((t, b)), path=self.path, **kw)

    def test_disabled_never_checks(self):
        result = self.run_check(self.cfg(enabled=False))
        self.assertFalse(result["checked"])
        self.assertEqual(self.stopped, [])

    def test_under_threshold_no_trigger(self):
        result = run_cost_guard_check(
            cfg=self.cfg(thresholds={"DEFAULT": 1.0}), now=NOW,
            force=True, deps=self.deps(cost=0.25),
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        self.assertTrue(result["checked"])
        self.assertEqual(result["triggered"], [])
        self.assertEqual(self.notices, [])

    def test_trigger_stops_only_paid_protected_skipped(self):
        result = self.run_check()
        self.assertEqual(len(result["triggered"]), 1)
        record = result["triggered"][0]
        self.assertEqual([s["name"] for s in record["stopped"]],
                         ["extra"])
        self.assertEqual(self.stopped,
                         ["ocid1.instance.oc1..extra"])
        self.assertEqual(len(self.notices), 1)
        self.assertIn("0.25", self.notices[0][1])
        saved = load_cost_guard(self.path, ["DEFAULT"])
        self.assertEqual(len(saved["records"]), 1)

    def test_alert_only_stops_nothing(self):
        result = self.run_check(self.cfg(action="alert_only"))
        self.assertEqual(len(result["triggered"]), 1)
        self.assertEqual(self.stopped, [])
        self.assertEqual(len(self.notices), 1)

    def test_depth_off_by_default(self):
        self.run_check()
        self.assertEqual(self.deleted_ips, [])
        self.assertEqual(self.deleted_vols, [])

    def test_depth_opt_in_releases_and_deletes_orphans(self):
        result = self.run_check(self.cfg(
            release_unbound_ips=True, delete_excess_volumes=True))
        record = result["triggered"][0]
        self.assertEqual(self.deleted_ips, ["ip1"])
        self.assertEqual(self.deleted_vols, ["vol1"])
        self.assertEqual(len(record["released_ips"]), 1)
        self.assertEqual(len(record["deleted_volumes"]), 1)

    def test_cooldown_blocks_repeat_without_force(self):
        self.run_check()
        cfg = load_cost_guard(self.path, ["DEFAULT"])
        cfg["last_checked_at"] = (
            NOW - timedelta(hours=2)).isoformat()
        result = run_cost_guard_check(
            cfg=cfg, now=NOW, force=False, deps=self.deps(),
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        self.assertTrue(result["checked"])
        self.assertEqual(result["triggered"], [])

    def test_interval_gate(self):
        cfg = self.cfg(check_interval_hours=6)
        cfg["last_checked_at"] = NOW.isoformat()
        result = run_cost_guard_check(
            cfg=cfg, now=NOW + timedelta(hours=1), force=False,
            deps=self.deps(), notify=lambda t, b: None,
            path=self.path)
        self.assertFalse(result["checked"])
        self.assertEqual(result["skipped"], "not_due")


if __name__ == "__main__":
    unittest.main()
