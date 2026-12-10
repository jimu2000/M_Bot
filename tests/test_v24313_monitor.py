#!/usr/bin/env python3
"""v2.43.13 云监控规则落到实处：持久化规则 CRUD / 开关 / 引擎评估 /
Web API，以及流量守护 notify/block/limit 动作不变的回归。

覆盖：
  - monitor_rules.json 的增删改查与开关（临时 DATA_DIR，不碰真实配置）；
  - 自动关机默认关闭、开启必须明确确认容量风险（缺确认 400/ValueError）；
  - 停机通知只在“上一轮非 STOPPED → 本轮 STOPPED”的跃迁时触发；
  - 自动关机只停 RUNNING 实例、只在流量超阈值且冷却窗口外触发，
    且动作是优雅停机（STOP），绝不终止实例；
  - 流量守护原有的 notify / block / limit 命令与触发逻辑不变；
  - Web API：GET 合并投影与持久化规则、POST/PUT/DELETE/toggle、
    投影规则只能开关不能增删改、未登录 401。

不调真实 OCI API、不发 Telegram 消息；测试用 203.0.113.x 与假 OCID。
"""

import json
import os
import secrets
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from tgbot import config as bot_config
from tgbot import monitoring as mon
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password

FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_INSTANCE_2 = "ocid1.instance.oc1..testyyyy"
FAKE_IP = "203.0.113.10"

# Test password: generated randomly at runtime (no fixed password is ever written in code). 测试密码：运行时随机生成（不在代码里写任何固定口令）。
TEST_PASSWORD = secrets.token_hex(16)


def _inst(instance_id, state, name="instance-a1"):
    return {"id": instance_id, "display-name": name,
            "lifecycle-state": state}


class MonitorRulesStoreTestCase(unittest.TestCase):
    """规则持久化层：临时 DATA_DIR。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._data_dir = patch.object(bot_config, "DATA_DIR", self._tmp.name)
        self._data_dir.start()
        self.addCleanup(self._data_dir.stop)

    def read_json(self, filename):
        with open(os.path.join(self._tmp.name, filename),
                  encoding="utf-8") as f:
            return json.load(f)


class TestAutoStopDefaultOff(MonitorRulesStoreTestCase):
    """自动关机：默认关闭，开启必须明确确认容量风险。"""

    def test_add_defaults_to_disabled(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200})
        self.assertEqual(rule["id"], "r1")
        self.assertFalse(rule["enabled"])
        self.assertEqual(rule["threshold_gb"], 200)
        self.assertFalse(rule["acknowledged_capacity_risk"])

    def test_add_enabled_without_ack_raises(self):
        with self.assertRaises(ValueError):
            mon.add_monitor_rule(
                {"kind": "auto_stop", "threshold_gb": 200, "enabled": True})

    def test_add_enabled_with_ack_ok(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200, "enabled": True,
             "acknowledged_capacity_risk": True})
        self.assertTrue(rule["enabled"])
        self.assertTrue(rule["acknowledged_capacity_risk"])

    def test_toggle_on_without_ack_raises(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200})
        with self.assertRaises(ValueError):
            mon.set_monitor_rule_enabled(rule["id"], True)
        self.assertFalse(mon.load_monitor_rules()["rules"][0]["enabled"])

    def test_toggle_on_with_ack_ok_and_off_always_ok(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200})
        enabled = mon.set_monitor_rule_enabled(
            rule["id"], True, acknowledged_capacity_risk=True)
        self.assertTrue(enabled["enabled"])
        disabled = mon.set_monitor_rule_enabled(rule["id"], False)
        self.assertFalse(disabled["enabled"])

    def test_update_to_enabled_without_ack_raises(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200})
        with self.assertRaises(ValueError):
            mon.update_monitor_rule(rule["id"], {"enabled": True})

    def test_warning_text_mentions_capacity_reclaim(self):
        self.assertIn("A1", mon.AUTO_STOP_WARNING)
        self.assertIn("回收", mon.AUTO_STOP_WARNING)
        self.assertIn("重新抢机", mon.AUTO_STOP_WARNING)


class TestRuleValidation(MonitorRulesStoreTestCase):
    """规则校验：非法 kind / 阈值 / 实例一律拒绝。"""

    def test_bad_kind_rejected(self):
        with self.assertRaises(ValueError):
            mon.add_monitor_rule({"kind": "traffic_guard"})

    def test_auto_stop_requires_positive_threshold(self):
        for bad in (None, 0, -5, "abc"):
            with self.assertRaises(ValueError, msg=f"threshold={bad!r}"):
                mon.add_monitor_rule(
                    {"kind": "auto_stop", "threshold_gb": bad})

    def test_bad_instance_id_rejected(self):
        with self.assertRaises(ValueError):
            mon.add_monitor_rule(
                {"kind": "stop_notify", "instance_id": "not-an-ocid"})

    def test_stop_notify_needs_no_threshold(self):
        rule = mon.add_monitor_rule({"kind": "stop_notify"})
        self.assertIsNone(rule["threshold_gb"])
        self.assertIsNone(rule["instance_id"])
        self.assertFalse(rule["enabled"])


class TestRuleCrud(MonitorRulesStoreTestCase):
    """增删改查往返：写盘可读回、id 不重用、损坏行丢弃。"""

    def test_crud_roundtrip(self):
        first = mon.add_monitor_rule(
            {"kind": "stop_notify", "instance_id": FAKE_INSTANCE})
        second = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 10,
             "acknowledged_capacity_risk": True})
        self.assertEqual([r["id"] for r in
                          mon.load_monitor_rules()["rules"]],
                         ["r1", "r2"])
        updated = mon.update_monitor_rule(
            first["id"], {"name": "停机就喊我"})
        self.assertEqual(updated["name"], "停机就喊我")
        self.assertEqual(updated["instance_id"], FAKE_INSTANCE)
        self.assertIsNone(mon.update_monitor_rule("r99", {"name": "x"}))
        self.assertTrue(mon.delete_monitor_rule(first["id"]))
        self.assertFalse(mon.delete_monitor_rule(first["id"]))
        third = mon.add_monitor_rule({"kind": "stop_notify"})
        self.assertEqual(third["id"], "r3")  # 删过的 id 不重用
        on_disk = self.read_json(mon.MONITOR_RULES_FILE)
        self.assertEqual([r["id"] for r in on_disk["rules"]],
                         ["r2", "r3"])

    def test_corrupted_file_returns_empty(self):
        path = os.path.join(self._tmp.name, mon.MONITOR_RULES_FILE)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(mon.load_monitor_rules(), {"rules": []})

    def test_corrupted_row_skipped_not_fatal(self):
        path = os.path.join(self._tmp.name, mon.MONITOR_RULES_FILE)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"rules": [
                {"kind": "stop_notify", "id": "r1"},
                {"kind": "nope", "id": "r2"},
                "not-a-dict",
            ]}, f)
        rules = mon.load_monitor_rules()["rules"]
        self.assertEqual([r["id"] for r in rules], ["r1"])


class TestEvaluateRules(unittest.TestCase):
    """规则引擎（纯函数）：停机通知跃迁触发、自动关机条件与冷却。"""

    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)

    def test_stop_notify_only_on_transition_to_stopped(self):
        rule = {"id": "r1", "kind": "stop_notify", "enabled": True,
                "instance_id": None}
        instances = [_inst(FAKE_INSTANCE, "STOPPED")]
        # 首轮（无上一轮状态）只记基线，不通知。
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], instances, {}, now=self.now), [])
        # RUNNING → STOPPED：通知。
        actions = mon.evaluate_monitor_rules(
            [rule], instances, {FAKE_INSTANCE: "RUNNING"}, now=self.now)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action"], "notify_stop")
        self.assertEqual(actions[0]["previous_state"], "RUNNING")
        # 已停（STOPPED → STOPPED）：不重复通知。
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], instances, {FAKE_INSTANCE: "STOPPED"}, now=self.now),
            [])

    def test_stop_notify_instance_filter(self):
        rule = {"id": "r1", "kind": "stop_notify", "enabled": True,
                "instance_id": FAKE_INSTANCE_2}
        instances = [_inst(FAKE_INSTANCE, "STOPPED"),
                     _inst(FAKE_INSTANCE_2, "STOPPED", "instance-e2")]
        actions = mon.evaluate_monitor_rules(
            [rule], instances,
            {FAKE_INSTANCE: "RUNNING", FAKE_INSTANCE_2: "RUNNING"},
            now=self.now)
        self.assertEqual([a["instance_id"] for a in actions],
                         [FAKE_INSTANCE_2])

    def test_stop_notify_disabled_rule_ignored(self):
        rule = {"id": "r1", "kind": "stop_notify", "enabled": False,
                "instance_id": None}
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], [_inst(FAKE_INSTANCE, "STOPPED")],
            {FAKE_INSTANCE: "RUNNING"}, now=self.now), [])

    def test_auto_stop_only_running_over_threshold(self):
        rule = {"id": "r1", "kind": "auto_stop", "enabled": True,
                "instance_id": None, "threshold_gb": 200,
                "last_triggered": None}
        running = _inst(FAKE_INSTANCE, "RUNNING")
        stopped = _inst(FAKE_INSTANCE_2, "STOPPED", "instance-e2")
        # 未超阈值：不触发。
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], [running], {}, used_gb=199.9, now=self.now), [])
        # 流量未知：不触发（不瞎关机）。
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], [running], {}, used_gb=None, now=self.now), [])
        # 超阈值：只停 RUNNING 的那台。
        actions = mon.evaluate_monitor_rules(
            [rule], [running, stopped], {}, used_gb=250.5, now=self.now)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action"], "auto_stop")
        self.assertEqual(actions[0]["instance_id"], FAKE_INSTANCE)
        self.assertEqual(actions[0]["used_gb"], 250.5)

    def test_auto_stop_cooldown_24h(self):
        rule = {"id": "r1", "kind": "auto_stop", "enabled": True,
                "instance_id": None, "threshold_gb": 200,
                "last_triggered": (self.now - timedelta(hours=1)).isoformat()}
        instances = [_inst(FAKE_INSTANCE, "RUNNING")]
        # 1 小时前刚触发过：冷却中，不再触发。
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], instances, {}, used_gb=300, now=self.now), [])
        # 25 小时前触发过：冷却已过，可再次触发。
        rule["last_triggered"] = (
            self.now - timedelta(hours=25)).isoformat()
        self.assertEqual(len(mon.evaluate_monitor_rules(
            [rule], instances, {}, used_gb=300, now=self.now)), 1)

    def test_auto_stop_disabled_rule_ignored(self):
        rule = {"id": "r1", "kind": "auto_stop", "enabled": False,
                "instance_id": None, "threshold_gb": 200,
                "last_triggered": None}
        self.assertEqual(mon.evaluate_monitor_rules(
            [rule], [_inst(FAKE_INSTANCE, "RUNNING")], {}, used_gb=999,
            now=self.now), [])


class TestTrafficGuardUnchanged(unittest.TestCase):
    """流量守护 notify/block/limit 动作不变：断网/限速，不断实例。"""

    def test_block_command_drops_outbound_keeps_ssh(self):
        cmd = mon.guard_block_command()
        self.assertIn("TRAFFIC_GUARD", cmd)
        self.assertIn("DROP", cmd)
        self.assertIn("SSH_PORT", cmd)
        self.assertNotIn("terminate", cmd.lower())
        self.assertNotIn("STOP", cmd)

    def test_limit_command_rate_limits_only(self):
        cmd = mon.guard_limit_command()
        self.assertIn("tc qdisc", cmd)
        self.assertIn(mon.TRAFFIC_GUARD_RATE_LIMIT, cmd)
        self.assertNotIn("DROP", cmd)

    def test_unblock_command_restores(self):
        self.assertIn("GUARD-UNBLOCKED", mon.guard_unblock_command())

    def test_should_trigger_still_requires_enabled_and_threshold(self):
        cfg = mon.default_traffic_guard()
        self.assertFalse(mon.should_trigger_traffic_guard(cfg, 9999))
        cfg["enabled"] = True
        self.assertFalse(mon.should_trigger_traffic_guard(cfg, 199.9))
        self.assertTrue(mon.should_trigger_traffic_guard(cfg, 200))

    def test_actions_still_notify_block_limit_only(self):
        self.assertEqual(mon.TRAFFIC_GUARD_ACTIONS,
                         ("notify", "block", "limit"))


class MonitorRulesApiTestCase(unittest.TestCase):
    """Web API 测试基类：建 app、临时 DATA_DIR、登录辅助方法。"""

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
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._web_data_dir = patch("web.config.DATA_DIR", self._tmp.name)
        self._web_data_dir.start()
        self.addCleanup(self._web_data_dir.stop)
        # tgbot 侧配置（monitor_rules.json / traffic_guard.json /
        # keepalive.json）也指向临时目录，不碰真实数据。
        self._bot_data_dir = patch.object(bot_config, "DATA_DIR",
                                          self._tmp.name)
        self._bot_data_dir.start()
        self.addCleanup(self._bot_data_dir.stop)
        self._guard = patch("web.routes.monitor.load_traffic_guard",
                            return_value={"enabled": False,
                                          "threshold_gb": 200,
                                          "action": "notify",
                                          "last_triggered": None,
                                          "chat_id": None})
        self._guard.start()
        self.addCleanup(self._guard.stop)
        self._keep = patch("web.routes.monitor.load_keepalive",
                           return_value={})
        self._keep.start()
        self.addCleanup(self._keep.stop)
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.anon = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.anon.headers.update({"Origin": "http://testserver"})
        self._login()

    def _login(self):
        r = self.client.post("/api/auth/login",
                             json={"username": "admin",
                                   "password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200)
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r

    def _rules_by_id(self):
        r = self.client.get("/api/monitor/rules")
        self.assertEqual(r.status_code, 200)
        return {rule["id"]: rule for rule in r.json()["rules"]}


class TestMonitorRulesApi(MonitorRulesApiTestCase):
    """GET 合并投影与持久化规则；POST/PUT/DELETE/toggle。"""

    def test_get_merges_projections_and_stored_rules(self):
        mon.add_monitor_rule({"kind": "stop_notify"})
        body = self.client.get("/api/monitor/rules").json()
        self.assertFalse(body["monitorEnabled"])
        self.assertIn("A1", body["autoStopWarning"])
        by_id = {rule["id"]: rule for rule in body["rules"]}
        self.assertEqual(by_id["traffic_guard"]["kind"], "traffic_guard")
        self.assertFalse(by_id["traffic_guard"]["enabled"])
        self.assertEqual(by_id["r1"]["kind"], "stop_notify")
        self.assertEqual(by_id["r1"]["source"], "rules")
        self.assertIsNone(by_id["r1"]["warning"])

    def test_get_auto_stop_rule_carries_warning(self):
        rule = mon.add_monitor_rule(
            {"kind": "auto_stop", "threshold_gb": 200,
             "acknowledged_capacity_risk": True})
        by_id = self._rules_by_id()
        self.assertIn("回收", by_id[rule["id"]]["warning"])
        self.assertIn("200GB", by_id[rule["id"]]["action_label"])

    def test_create_auto_stop_defaults_off(self):
        r = self.client.post("/api/monitor/rules",
                             json={"kind": "auto_stop",
                                   "threshold_gb": 200})
        self.assertEqual(r.status_code, 201)
        self.assertFalse(r.json()["rule"]["enabled"])

    def test_create_auto_stop_enabled_without_ack_400(self):
        r = self.client.post("/api/monitor/rules",
                             json={"kind": "auto_stop", "threshold_gb": 200,
                                   "enabled": True})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_create_auto_stop_enabled_with_ack_201(self):
        r = self.client.post("/api/monitor/rules",
                             json={"kind": "auto_stop", "threshold_gb": 200,
                                   "enabled": True,
                                   "acknowledged_capacity_risk": True})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["rule"]["enabled"])

    def test_create_validation_errors(self):
        for payload in (
                {"kind": "traffic_guard"},
                {"kind": "auto_stop"},
                {"kind": "auto_stop", "threshold_gb": -1},
                {"kind": "stop_notify", "instance_id": "not-an-ocid"}):
            r = self.client.post("/api/monitor/rules", json=payload)
            self.assertEqual(r.status_code, 400, msg=str(payload))

    def test_update_and_toggle_require_ack_for_auto_stop(self):
        created = self.client.post(
            "/api/monitor/rules",
            json={"kind": "auto_stop", "threshold_gb": 200}).json()["rule"]
        rid = created["id"]
        # PUT 改成开启、无确认 -> 400。
        r = self.client.put(f"/api/monitor/rules/{rid}",
                            json={"enabled": True})
        self.assertEqual(r.status_code, 400)
        # PUT 改阈值 -> 200。
        r = self.client.put(f"/api/monitor/rules/{rid}",
                            json={"threshold_gb": 10})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["rule"]["threshold_gb"], 10)
        # toggle 开、无确认 -> 400；有确认 -> 200。
        r = self.client.post(f"/api/monitor/rules/{rid}/toggle",
                             json={"enabled": True})
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/monitor/rules/{rid}/toggle",
                             json={"enabled": True,
                                   "acknowledged_capacity_risk": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["rule"]["enabled"])
        # toggle 关不需要确认。
        r = self.client.post(f"/api/monitor/rules/{rid}/toggle",
                             json={"enabled": False})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["rule"]["enabled"])

    def test_delete_stored_rule(self):
        created = self.client.post(
            "/api/monitor/rules",
            json={"kind": "stop_notify"}).json()["rule"]
        r = self.client.delete(f"/api/monitor/rules/{created['id']}")
        self.assertEqual(r.status_code, 200)
        r = self.client.delete(f"/api/monitor/rules/{created['id']}")
        self.assertEqual(r.status_code, 404)

    def test_projection_rules_cannot_be_created_updated_deleted(self):
        r = self.client.delete("/api/monitor/rules/traffic_guard")
        self.assertEqual(r.status_code, 400)
        r = self.client.put("/api/monitor/rules/traffic_guard",
                            json={"name": "x"})
        self.assertEqual(r.status_code, 400)
        r = self.client.delete(
            f"/api/monitor/rules/keepalive:{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 400)

    def test_toggle_traffic_guard_projection(self):
        with patch("web.routes.monitor.save_traffic_guard",
                   side_effect=lambda cfg: cfg) as save:
            r = self.client.post("/api/monitor/rules/traffic_guard/toggle",
                                 json={"enabled": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["rule"]["enabled"])
        self.assertTrue(save.call_args[0][0]["enabled"])

    def test_toggle_keepalive_projection_resets_failures(self):
        mon.save_keepalive({FAKE_INSTANCE: False})
        mon.save_keepalive_state(
            {"chat_id": 123, "failures": {FAKE_INSTANCE: 3},
             "gave_up": [FAKE_INSTANCE]})
        self._keep.stop()
        try:
            r = self.client.post(
                f"/api/monitor/rules/keepalive:{FAKE_INSTANCE}/toggle",
                json={"enabled": True})
        finally:
            self._keep.start()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["rule"]["enabled"])
        state = mon.load_keepalive_state()
        self.assertEqual(state["failures"], {})
        self.assertEqual(state["gave_up"], [])

    def test_toggle_unknown_rule_404(self):
        r = self.client.post("/api/monitor/rules/r99/toggle",
                             json={"enabled": True})
        self.assertEqual(r.status_code, 404)

    def test_anon_401(self):
        self.assertEqual(
            self.anon.get("/api/monitor/rules").status_code, 401)
        self.assertEqual(
            self.anon.post("/api/monitor/rules",
                           json={"kind": "stop_notify"}).status_code, 401)


class TestMonitorRulesJobStep(unittest.TestCase):
    """引擎接入 check_instances_job 的一步：通知与自动关机只走
    stop_instance（STOP），绝不 terminate。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._data_dir = patch.object(bot_config, "DATA_DIR", self._tmp.name)
        self._data_dir.start()
        self.addCleanup(self._data_dir.stop)

    async def _run_step(self, rules, instances, changes, used_gb):
        from tgbot import handlers_extra

        context = MagicMock()
        context.bot_data = {"monitor": {"chat_id": 123}}
        context.bot.send_message = AsyncMock()
        with patch.object(handlers_extra, "load_monitor_rules",
                          return_value={"rules": rules}), \
            patch.object(handlers_extra, "_fetch_guard_monthly_gb",
                         new=AsyncMock(return_value=(used_gb, "ok"))), \
            patch.object(handlers_extra, "stop_instance") as mock_stop, \
            patch.object(bot_config, "get_oci_client",
                         return_value=MagicMock()), \
            patch.object(handlers_extra, "run_sync",
                         new=AsyncMock(return_value=None)) as mock_run:
            # run_sync is awaited with (func, cli, ...) — return None
            # for stop_instance calls; list_instances is not needed
            # here because instances are passed in.
            mock_run.return_value = None
            await handlers_extra._monitor_rules_step(
                context, instances, changes)
        return context, mock_stop, mock_run

    def test_step_notifies_on_stop_transition(self):
        import asyncio

        rule = {"id": "r1", "kind": "stop_notify", "enabled": True,
                "instance_id": None}
        instances = [_inst(FAKE_INSTANCE, "STOPPED")]
        changes = [(instances[0], "RUNNING", "STOPPED")]
        context, _stop, _run = asyncio.run(
            self._run_step([rule], instances, changes, None))
        context.bot.send_message.assert_called_once()
        text = context.bot.send_message.call_args.kwargs["text"]
        self.assertIn("停机通知", text)
        self.assertIn("STOPPED", text)

    def test_step_auto_stops_running_instance_gracefully(self):
        import asyncio

        rule = {"id": "r1", "kind": "auto_stop", "enabled": True,
                "instance_id": None, "threshold_gb": 200,
                "last_triggered": None,
                "acknowledged_capacity_risk": True}
        instances = [_inst(FAKE_INSTANCE, "RUNNING")]
        context, mock_stop, mock_run = asyncio.run(
            self._run_step([rule], instances, [], 250.0))
        # stop_instance is invoked via run_sync (graceful STOP), never
        # terminate_instance.
        called_funcs = [c.args[0] for c in mock_run.await_args_list]
        from oci.instance import stop_instance, terminate_instance
        self.assertIn(mock_stop, called_funcs)
        self.assertNotIn(terminate_instance, called_funcs)
        # The real stop_instance issues --action STOP (graceful), not
        # SOFTSTOP/terminate.
        fake_cli = MagicMock()
        stop_instance(fake_cli, FAKE_INSTANCE)
        fake_cli.run.assert_called_once_with(
            ["compute", "instance", "action", "--instance-id",
             FAKE_INSTANCE, "--action", "STOP"])
        context.bot.send_message.assert_called_once()
        text = context.bot.send_message.call_args.kwargs["text"]
        self.assertIn("自动关机", text)
        self.assertIn("未删除实例", text)
        # 触发时间已记盘（冷却用）。
        stored = mon.load_monitor_rules()["rules"]
        self.assertEqual(len(stored), 1)
        self.assertIsNotNone(stored[0]["last_triggered"])

    def test_step_skips_when_no_enabled_rules(self):
        import asyncio

        context = MagicMock()
        context.bot_data = {"monitor": {"chat_id": 123}}
        context.bot.send_message = AsyncMock()
        from tgbot import handlers_extra
        asyncio.run(handlers_extra._monitor_rules_step(
            context, [_inst(FAKE_INSTANCE, "RUNNING")], []))
        context.bot.send_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
