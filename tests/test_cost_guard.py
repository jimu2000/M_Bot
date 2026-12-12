#!/usr/bin/env python3
"""成本熔断（金额止损）测试：配置确认门控、付费判定、触发执行。

全部 mock，不碰真实 OCI：run_cost_guard_check 的 deps 注入假实现，
通知注入收集器。重点覆盖安全规则：默认先降配后删除最新机器、跨天持续识别
新机器、保护机最后只降不删不停、判定不明只报警、删盘只删
孤儿盘、释放 IP 只删未绑定、总开关默认关。
"""

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from tgbot import cost_guard
from tgbot.cost_guard import (
    classify_instances as _classify_instances,
    default_cost_guard,
    load_cost_guard,
    normalize_cost_guard,
    run_cost_guard_check,
    select_stop_targets,
    update_cost_guard,
)

HOME = "ap-singapore-1"
CROSS = "ap-seoul-1"


def classify_instances(items, home_region=HOME):
    return _classify_instances(items, home_region)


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

    def test_defaults_off_paid_only_downscale_delete_order(self):
        cfg = default_cost_guard(PROFILES)
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["check_interval_hours"], 1)
        self.assertEqual(cfg["action"], "alert_stop")
        self.assertEqual(cfg["scope"], "paid_only")
        self.assertEqual(cfg["stop_order"], "downscale_delete")
        self.assertTrue(cfg["protected_last_downscale"])
        self.assertFalse(cfg["release_unbound_ips"])
        self.assertFalse(cfg["delete_excess_volumes"])
        self.assertEqual(cfg["thresholds"],
                         {"DEFAULT": 1.0, "ACCOUNT2": 1.0})

    def test_two_hour_interval_option(self):
        # 每 2 小时档位于每小时与每 6 小时之间；面板下拉、机器人
        # 菜单 52 循环与后端校验共用同一档位表（7200 秒门控）。
        self.assertEqual(cost_guard.COST_GUARD_INTERVALS, (1, 2, 6, 24))
        cfg = update_cost_guard({"check_interval_hours": 2},
                                self.path, PROFILES)
        self.assertEqual(cfg["check_interval_hours"], 2)
        self.assertEqual(
            load_cost_guard(self.path, PROFILES)["check_interval_hours"], 2)
        self.assertEqual(
            cost_guard.public_cost_guard(cfg, ["DEFAULT"])["interval_options"],
            [1, 2, 6, 24])
        due_cfg = dict(cfg, enabled=True, last_checked_at=NOW.isoformat())
        self.assertFalse(cost_guard.cost_guard_due(
            due_cfg, NOW + timedelta(seconds=7199)))
        self.assertTrue(cost_guard.cost_guard_due(
            due_cfg, NOW + timedelta(seconds=7200)))
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "web/templates/monthly_cost.html"),
                  encoding="utf-8") as f:
            html = f.read()
        self.assertLess(html.index('value="1"'), html.index('value="2"'))
        self.assertLess(html.index('value="2"'), html.index('value="6"'))
        with open(os.path.join(root, "web/static/js/i18n.js"),
                  encoding="utf-8") as f:
            i18n = f.read()
        self.assertIn('"cost_guard.interval_2"', i18n)
        self.assertIn("Every 2 hours", i18n)

    def test_enable_requires_acknowledgement(self):
        with self.assertRaises(ValueError):
            update_cost_guard({"enabled": True}, self.path, PROFILES)
        # 默认顺序会删机、保护机最后降配默认开，开启须分别确认。
        with self.assertRaises(ValueError):
            update_cost_guard(
                {"enabled": True, "acknowledged_enable": True},
                self.path, PROFILES)
        with self.assertRaises(ValueError):
            update_cost_guard(
                {"enabled": True, "acknowledged_enable": True,
                 "acknowledged_delete_instances": True},
                self.path, PROFILES)
        self.assertFalse(load_cost_guard(self.path, PROFILES)["enabled"])
        cfg = update_cost_guard(
            {"enabled": True, "acknowledged_enable": True,
             "acknowledged_delete_instances": True,
             "acknowledged_protected_downscale": True},
            self.path, PROFILES)
        self.assertTrue(cfg["enabled"])

    def test_stop_order_options_and_delete_gate(self):
        for order in ("downscale_stop", "stop_direct",
                      "downscale_only"):
            cfg = update_cost_guard(
                {"stop_order": order,
                 "protected_last_downscale": False},
                self.path, PROFILES)
            self.assertEqual(cfg["stop_order"], order)
        with self.assertRaises(ValueError):
            update_cost_guard({"stop_order": "delete_everything"},
                              self.path, PROFILES)
        update_cost_guard(
            {"enabled": True, "stop_order": "downscale_stop",
             "protected_last_downscale": False,
             "acknowledged_enable": True}, self.path, PROFILES)
        with self.assertRaises(ValueError):
            update_cost_guard({"stop_order": "downscale_delete"},
                              self.path, PROFILES)
        cfg = update_cost_guard(
            {"stop_order": "downscale_delete",
             "acknowledged_delete_instances": True},
            self.path, PROFILES)
        self.assertEqual(cfg["stop_order"], "downscale_delete")
        with self.assertRaises(ValueError):
            update_cost_guard({"protected_last_downscale": True},
                              self.path, PROFILES)

    def test_legacy_enabled_config_not_silently_delete(self):
        cfg = normalize_cost_guard(
            {"enabled": True, "action": "alert_stop"}, PROFILES)
        self.assertEqual(cfg["stop_order"], "downscale_stop")
        self.assertFalse(cfg["protected_last_downscale"])
        cfg = normalize_cost_guard({"enabled": False}, PROFILES)
        self.assertEqual(cfg["stop_order"], "downscale_delete")
        self.assertTrue(cfg["protected_last_downscale"])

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
            update_cost_guard({"check_interval_hours": 3},
                              self.path, PROFILES)
        # NaN/Infinity/布尔阈值必须拒绝：NaN 比较恒假会让
        # 熔断静默失效，True 会被 float() 变成 1.0。
        for bad in ("nan", "inf", "-inf", float("nan"),
                    float("inf"), True):
            with self.assertRaises(ValueError):
                update_cost_guard({"thresholds": {"DEFAULT": bad}},
                                  self.path, PROFILES)
        # 存量配置里已有 NaN 阈值时归一化回退默认值。
        cfg = normalize_cost_guard(
            {"thresholds": {"DEFAULT": "nan"}}, PROFILES)
        self.assertEqual(cfg["thresholds"]["DEFAULT"], 1.0)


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
        self.terminated = []
        self.resized = []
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
            "client": lambda profile, region=None: region or HOME,
            "tenancy": lambda profile: "ocid1.tenancy.oc1..x",
            "home_region": lambda profile: HOME,
            "fetch_cost": lambda cli, tid, now=None: (cost, "SGD"),
            "list_regions": lambda cli, tid: sorted(
                {i.get("region") or HOME for i in self.instances}),
            "list_instances": lambda cli, tid, include_shape_config=False:
                [dict(i) for i in self.instances
                 if (i.get("region") or HOME) == cli],
            "attach_ips": lambda cli, items: items,
            "resize": lambda cli, iid, ocpus, mem:
                self.resized.append((iid, ocpus, mem)),
            "stop": lambda cli, iid: self.stopped.append(iid),
            "terminate": lambda cli, iid:
                self.terminated.append(iid),
            "downscale_max_attempts": 1,
            "downscale_retry_delay_seconds": 0,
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

    def test_nonfinite_cost_errors_without_action(self):
        # 异常金额（布尔/NaN/Infinity）只记 error、不降配不停不删。
        for bad in (True, float("nan"), float("inf")):
            self.resized, self.stopped, self.terminated = [], [], []
            self.notices = []
            result = run_cost_guard_check(
                cfg=self.cfg(), now=NOW, force=True,
                deps=self.deps(cost=bad),
                notify=lambda t, b: self.notices.append((t, b)),
                path=self.path)
            self.assertEqual(result["triggered"], [])
            self.assertTrue(result["errors"])
            self.assertEqual(self.resized, [])
            self.assertEqual(self.stopped, [])
            self.assertEqual(self.terminated, [])
            entry = result["config"]["check_log"][-1]
            self.assertEqual(entry["result"], "error")
            self.assertIsNone(entry["cost"])
            # 判定不明只报警不动作：必须主动通知。
            self.assertTrue(any("检查失败" in t
                                for t, _b in self.notices))

    def test_trigger_deletes_only_paid_protected_not_deleted(self):
        # main 4c24g 受保护，extra 1c6g 已到降配下限且仍超额：
        # 默认顺序删除最新合格 extra，保护机本轮不降（删除已回额度）。
        result = self.run_check()
        self.assertEqual(len(result["triggered"]), 1)
        record = result["triggered"][0]
        self.assertEqual(record["round"], 1)
        self.assertEqual([s["name"] for s in record["terminated"]],
                         ["extra"])
        self.assertEqual(self.terminated,
                         ["ocid1.instance.oc1..extra"])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.resized, [])
        self.assertTrue(any("0.25" in body
                            for _title, body in self.notices))
        saved = load_cost_guard(self.path, ["DEFAULT"])
        self.assertEqual(len(saved["records"]), 1)

    def test_alert_only_does_nothing(self):
        result = self.run_check(self.cfg(action="alert_only"))
        self.assertEqual(len(result["triggered"]), 1)
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])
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

    def test_same_cycle_guard_blocks_duplicate(self):
        self.run_check()
        cfg = load_cost_guard(self.path, ["DEFAULT"])
        cfg["last_checked_at"] = (
            NOW - timedelta(hours=2)).isoformat()
        result = run_cost_guard_check(
            cfg=cfg, now=NOW + timedelta(minutes=5), force=False,
            deps=self.deps(),
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        self.assertTrue(result["checked"])
        self.assertEqual(result["triggered"], [])

    def test_continuous_next_day_cost_increase_new_machine(self):
        # 第一天删 extra；第二天金额增加且出现新建机器，重新列
        # 实例识别最新机器并继续删除，不被旧 24 小时冷却挡住。
        self.run_check()
        self.assertEqual(self.terminated,
                         ["ocid1.instance.oc1..extra"])
        cfg = load_cost_guard(self.path, ["DEFAULT"])
        cfg["last_checked_at"] = NOW.isoformat()
        self.instances = [
            inst("main", ocpus=4, mem=24, ip="203.0.113.10"),
            inst("newday", ocpus=1, mem=6,
                 created="2026-12-12T01:00:00Z"),
        ]
        result = run_cost_guard_check(
            cfg=cfg, now=NOW + timedelta(days=1), force=False,
            deps=self.deps(cost=0.40),
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        self.assertEqual(len(result["triggered"]), 1)
        self.assertEqual(result["triggered"][0]["round"], 2)
        self.assertEqual(self.terminated[-1],
                         "ocid1.instance.oc1..newday")

    def test_continuous_same_cost_actionable_not_blocked_24h(self):
        self.run_check()
        cfg = load_cost_guard(self.path, ["DEFAULT"])
        cfg["last_checked_at"] = NOW.isoformat()
        result = run_cost_guard_check(
            cfg=cfg, now=NOW + timedelta(hours=2), force=False,
            deps=self.deps(cost=0.25),
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        # mock 删除不移除实例，仍有合格机器可处理：2 小时后继续
        # 触发，证明没有 24 小时冷却挡住持续止损。
        self.assertEqual(len(result["triggered"]), 1)
        self.assertEqual(result["triggered"][0]["round"], 2)


    def test_downscale_first_resolves_no_delete(self):
        self.instances = [
            inst("main", ocpus=2, mem=12,
                 created="2026-01-01T00:00:00Z"),
            inst("extra", ocpus=4, mem=24,
                 created="2026-06-01T00:00:00Z"),
        ]
        result = self.run_check(self.cfg(protected=[]))
        record = result["triggered"][0]
        self.assertEqual(self.resized,
                         [("ocid1.instance.oc1..extra", 2, 12)])
        self.assertEqual(self.terminated, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(record["downscaled"][0]["from_ocpu"], 4)
        self.assertEqual(record["downscaled"][0]["to_ocpu"], 2)

    def test_downscale_newest_first(self):
        self.instances = [
            inst("old", ocpus=1, mem=6,
                 created="2026-01-01T00:00:00Z"),
            inst("mid", ocpus=4, mem=24,
                 created="2026-03-01T00:00:00Z"),
            inst("newest", ocpus=4, mem=24,
                 created="2026-06-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=[]))
        self.assertEqual(
            [item[0] for item in self.resized],
            ["ocid1.instance.oc1..newest",
             "ocid1.instance.oc1..mid"])
        self.assertEqual(self.terminated, [])

    def test_delete_only_enough_newest(self):
        self.instances = [
            inst("main", ocpus=3, mem=18,
                 created="2026-01-01T00:00:00Z"),
            inst("mid", ocpus=1, mem=6,
                 created="2026-03-01T00:00:00Z"),
            inst("newest", ocpus=1, mem=6,
                 created="2026-06-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=[]))
        self.assertEqual(self.terminated,
                         ["ocid1.instance.oc1..newest"])

    def test_non_flex_and_e2_skip_downscale_delete_excess(self):
        self.instances = [
            inst("e0", shape="VM.Standard.E2.1.Micro", ocpus=1, mem=1,
                 created="2026-01-01T00:00:00Z"),
            inst("e1", shape="VM.Standard.E2.1.Micro", ocpus=1, mem=1,
                 created="2026-02-01T00:00:00Z"),
            inst("e2new", shape="VM.Standard.E2.1.Micro", ocpus=1,
                 mem=1, created="2026-03-01T00:00:00Z"),
            inst("paidflex", shape="VM.Standard3.Flex", ocpus=2, mem=8,
                 created="2026-04-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=[]))
        self.assertEqual(self.resized, [])
        self.assertEqual(
            self.terminated,
            ["ocid1.instance.oc1..paidflex",
             "ocid1.instance.oc1..e2new"])

    def test_downscale_stop_never_terminates(self):
        result = self.run_check(self.cfg(stop_order="downscale_stop"))
        self.assertEqual(self.stopped,
                         ["ocid1.instance.oc1..extra"])
        self.assertEqual(self.terminated, [])
        self.assertEqual(result["triggered"][0]["terminated"], [])

    def test_stop_direct_no_downscale(self):
        self.instances = [
            inst("main", ocpus=2, mem=12,
                 created="2026-01-01T00:00:00Z"),
            inst("extra", ocpus=4, mem=24,
                 created="2026-06-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=[],
                                stop_order="stop_direct"))
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped,
                         ["ocid1.instance.oc1..extra"])
        self.assertEqual(self.terminated, [])

    def test_downscale_only_no_stop_delete(self):
        result = self.run_check(self.cfg(stop_order="downscale_only"))
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])
        self.assertEqual(len(result["triggered"]), 1)

    def test_uncertain_never_deleted_or_protected_downscaled(self):
        mystery = inst("mystery", ocpus=8, mem=48,
                       created="2026-06-01T00:00:00Z")
        mystery["shape-config"] = {}
        self.instances = [
            inst("main", ocpus=4, mem=24,
                 created="2026-01-01T00:00:00Z"),
            mystery,
        ]
        result = self.run_check()
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])
        self.assertEqual(len(result["triggered"][0]["uncertain"]), 1)

    def test_protected_last_downscale_after_nonprotected_exhausted(self):
        # 只有保护主力机且超额：最后底线只降配，永不删/停。
        self.instances = [
            inst("main", ocpus=8, mem=48,
                 created="2026-01-01T00:00:00Z"),
        ]
        result = self.run_check()
        record = result["triggered"][0]
        self.assertEqual(self.resized,
                         [("ocid1.instance.oc1..main", 4, 24)])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])
        self.assertEqual(
            [x["name"] for x in record["protected_downscaled"]],
            ["main"])
        self.assertTrue(any("最后底线" in title
                            for title, _body in self.notices))

    def test_protected_last_option_off_never_downscales_main(self):
        self.instances = [
            inst("main", ocpus=8, mem=48,
                 created="2026-01-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected_last_downscale=False))
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])

    def test_protected_at_minimum_bottom_line_alert_only(self):
        self.instances = [
            inst("main", ocpus=1, mem=6,
                 created="2026-01-01T00:00:00Z"),
        ]
        result = self.run_check()
        record = result["triggered"][0]
        self.assertTrue(record["bottom_line_reached"])
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])

    def test_protected_not_downscaled_when_delete_resolves(self):
        # 删除 extra 已回额度，本轮不立刻降保护主力机。
        self.run_check()
        self.assertEqual(self.resized, [])
        self.assertEqual(self.terminated,
                         ["ocid1.instance.oc1..extra"])

    def test_interval_gate(self):
        cfg = self.cfg(check_interval_hours=6)
        cfg["last_checked_at"] = NOW.isoformat()
        result = run_cost_guard_check(
            cfg=cfg, now=NOW + timedelta(hours=1), force=False,
            deps=self.deps(), notify=lambda t, b: None,
            path=self.path)
        self.assertFalse(result["checked"])
        self.assertEqual(result["skipped"], "not_due")


class CrossRegionClassifyTest(unittest.TestCase):
    def test_cross_a1_e2_paid_tenant_quota_allocation(self):
        items = [
            inst("home-main", ocpus=4, mem=24,
                 created="2026-01-01T00:00:00Z"),
            inst("cross-a1", ocpus=1, mem=6, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
            inst("home-e0", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1, created="2026-01-01T00:00:00Z"),
            inst("home-e1", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1, created="2026-02-01T00:00:00Z"),
            inst("cross-e2", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
        ]
        out = {r["display-name"]: r
               for r in classify_instances(items)}
        # 跨区旧机先占租户免费总量（只收硬盘费），home 新机
        # 4c/24g 放不进剩余额度记超额付费。
        self.assertEqual(out["home-main"]["classification"], "paid")
        self.assertEqual(out["cross-a1"]["classification"], "paid")
        self.assertTrue(out["cross-a1"]["cross_region"])
        self.assertEqual(out["cross-a1"]["billing_kind"],
                         "disk_only")
        self.assertTrue(out["cross-a1"]["compute_free"])
        self.assertIn("只收硬盘费", out["cross-a1"]["reason"])
        self.assertIn("计算在免费额度内免费",
                      out["cross-a1"]["reason"])
        self.assertIn("boot volume is billed",
                      out["cross-a1"]["reason_en"])
        self.assertEqual(out["home-e0"]["classification"], "free")
        self.assertEqual(out["home-e1"]["classification"], "free")
        self.assertEqual(out["cross-e2"]["classification"], "paid")

    def test_home_judgement_unchanged(self):
        out = {r["display-name"]: r for r in classify_instances([
            inst("main", ocpus=4, mem=24,
                 created="2026-01-01T00:00:00Z"),
            inst("extra", ocpus=1, mem=6,
                 created="2026-06-01T00:00:00Z"),
        ])}
        self.assertEqual(out["main"]["classification"], "free")
        self.assertEqual(out["extra"]["classification"], "paid")
        self.assertFalse(out["extra"]["cross_region"])

    def test_missing_home_region_uncertain_never_target(self):
        out = classify_instances([
            inst("a1", ocpus=1, mem=6),
            inst("e2", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1),
            inst("paid", shape="VM.Standard3.Flex"),
        ], home_region=None)
        by_name = {r["display-name"]: r for r in out}
        self.assertEqual(by_name["a1"]["classification"], "uncertain")
        self.assertEqual(by_name["e2"]["classification"], "uncertain")
        self.assertIn("拿不到账号 home 区", by_name["a1"]["reason"])
        # 非免费规格任何区域都收费，不受 home 区缺失影响。
        self.assertEqual(by_name["paid"]["classification"], "paid")
        cfg = default_cost_guard(PROFILES)
        cfg["scope"] = "include_free"
        targets, _skipped, uncertain = select_stop_targets(out, cfg)
        self.assertEqual([r["display-name"] for r in targets],
                         ["paid"])
        self.assertEqual(len(uncertain), 2)

    def test_cross_old_before_home_new_paid_and_group_newest(self):
        cfg = default_cost_guard(PROFILES)
        cfg["scope"] = "include_free"
        classified = classify_instances([
            inst("home-free", ocpus=2, mem=12,
                 created="2026-01-01T00:00:00Z"),
            inst("home-paid-new", ocpus=4, mem=24,
                 created="2026-12-01T00:00:00Z"),
            inst("cross-old", ocpus=1, mem=6, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
            inst("cross-newer", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1, region=CROSS,
                 created="2025-06-01T00:00:00Z"),
        ])
        targets, skipped, _ = select_stop_targets(classified, cfg)
        self.assertEqual(
            [r["display-name"] for r in targets],
            ["cross-newer", "cross-old", "home-paid-new",
             "home-free"])
        self.assertEqual(skipped, [])

    def test_protected_cross_region_still_exempt(self):
        cfg = default_cost_guard(PROFILES)
        cfg["protected"] = ["cross-main"]
        classified = classify_instances([
            inst("cross-main", ocpus=4, mem=24, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
            inst("home-paid", ocpus=8, mem=48,
                 created="2026-06-01T00:00:00Z"),
        ])
        targets, skipped, _ = select_stop_targets(classified, cfg)
        self.assertEqual([r["display-name"] for r in targets],
                         ["home-paid"])
        self.assertEqual([r["display-name"] for r in skipped],
                         ["cross-main"])


class CrossRegionRunTest(unittest.TestCase):
    # 复用 RunCheckTest 的假 deps/配置，不重跑它的全部用例。
    setUp = RunCheckTest.setUp
    tearDown = RunCheckTest.tearDown
    deps = RunCheckTest.deps
    cfg = RunCheckTest.cfg
    run_check = RunCheckTest.run_check

    def test_cross_old_deleted_first_after_downscale(self):
        # 跨区旧 A1 在租户额度内只收硬盘费，降配不省计算费
        # 跳过降配，删除步第一个删它止硬盘费。
        self.instances = [
            inst("home-main", ocpus=2, mem=12,
                 created="2026-01-01T00:00:00Z"),
            inst("home-paid-new", ocpus=4, mem=24,
                 created="2026-12-01T00:00:00Z"),
            inst("cross-old", ocpus=4, mem=24, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
        ]
        result = self.run_check(self.cfg(protected=[]))
        record = result["triggered"][0]
        self.assertEqual(record["home_region"], HOME)
        self.assertEqual(self.terminated,
                         ["ocid1.instance.oc1..cross-old"])
        downscaled = {x["name"]: x for x in record["downscaled"]}
        self.assertNotIn("cross-old", downscaled)
        terminated = record["terminated"][0]
        self.assertIn("跨区", terminated["reason"])
        self.assertEqual(terminated["billing_kind"], "disk_only")
        self.assertTrue(any("跨区付费机器优先删除" in body
                            for _t, body in self.notices))

    def test_cross_at_floor_deleted_even_home_within_quota(self):
        self.instances = [
            inst("home-main", ocpus=4, mem=24,
                 created="2026-01-01T00:00:00Z"),
            inst("cross-small", ocpus=1, mem=6, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
            inst("cross-e2", shape="VM.Standard.E2.1.Micro",
                 ocpus=1, mem=1, region=CROSS,
                 created="2025-02-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=["home-main"]))
        # 跨区组内最新优先：cross-e2 在 cross-small 前。
        self.assertEqual(
            self.terminated,
            ["ocid1.instance.oc1..cross-e2",
             "ocid1.instance.oc1..cross-small"])
        self.assertEqual(self.resized, [])

    def test_cross_stop_order_stops_cross_first(self):
        self.instances = [
            inst("home-paid-new", ocpus=8, mem=48,
                 created="2026-12-01T00:00:00Z"),
            inst("cross-old", ocpus=1, mem=6, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
        ]
        self.run_check(self.cfg(protected=[],
                                stop_order="downscale_stop"))
        self.assertEqual(self.stopped[0],
                         "ocid1.instance.oc1..cross-old")
        self.assertEqual(self.terminated, [])

    def test_protected_cross_never_deleted_or_stopped(self):
        self.instances = [
            inst("cross-main", ocpus=1, mem=6, region=CROSS,
                 created="2025-01-01T00:00:00Z"),
        ]
        result = self.run_check(self.cfg(
            protected=["cross-main"],
            protected_last_downscale=False))
        self.assertEqual(self.terminated, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(
            [x["name"] for x in
             result["triggered"][0]["skipped_protected"]],
            ["cross-main"])

    def test_missing_home_region_alert_only_no_action(self):
        self.instances = [
            inst("cross-a1", ocpus=4, mem=24, region=CROSS),
        ]
        deps = self.deps()
        deps["home_region"] = lambda profile: None
        result = run_cost_guard_check(
            cfg=self.cfg(protected=[]), now=NOW, force=True,
            deps=deps,
            notify=lambda t, b: self.notices.append((t, b)),
            path=self.path)
        self.assertEqual(self.resized, [])
        self.assertEqual(self.stopped, [])
        self.assertEqual(self.terminated, [])
        self.assertEqual(
            len(result["triggered"][0]["uncertain"]), 1)


if __name__ == "__main__":
    unittest.main()
