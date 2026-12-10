#!/usr/bin/env python3
"""A1 跨账号体检 + 批量降配（v2.43.13）的单元测试。

运行：~/mbot-test-venv/bin/python -m unittest tests.test_v24313_a1 -v

OCI SDK 与 profile 列表全部 mock，不碰真实 API；降配执行器的
resize 与通知全部注入假函数，不真的改任何实例。
"""

import json
import os
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.a1_audit import (
    audit_account,
    audit_all_accounts,
    compute_downscale_plan,
    execute_downscale_plan,
)
from oci.client import OCIClient, OCIError, OutOfCapacityError

# Placeholders (no real OCIDs / IPs appear in tests). 占位符（测试里不出现真实 OCID / IP）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"


def _a1(inst_id, display_name, ocpus, memory_gb, state="RUNNING"):
    return {
        "id": f"ocid1.instance.oc1..{inst_id}",
        "display-name": display_name,
        "shape": "VM.Standard.A1.Flex",
        "lifecycle-state": state,
        "shape-config": {"ocpus": ocpus, "memory-in-gbs": memory_gb},
    }


def _e2(inst_id, display_name, state="RUNNING"):
    return {
        "id": f"ocid1.instance.oc1..{inst_id}",
        "display-name": display_name,
        "shape": "VM.Standard.E2.1.Micro",
        "lifecycle-state": state,
        "shape-config": {"ocpus": 1, "memory-in-gbs": 1},
    }


def _make_cli(instances):
    """造一个 OCIClient，把 SDK 实例列表换成 mock：返回预设的假数据。"""
    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    cli.sdk_list_instances = (lambda compartment_id, region=None:
                              list(instances))
    return cli


def _panel_instances(usage_instances):
    """把 get_a1_usage 形状的实例转成 compute_downscale_plan 的输入。"""
    return [{
        "id": inst["id"],
        "display_name": inst["display_name"],
        "ocpus": inst["ocpus"],
        "memory_gb": inst["memory_gb"],
    } for inst in usage_instances]


def _body(payload):
    """端点返回值归一化：成功时是 dict，error_response 返回 JSONResponse。"""
    if isinstance(payload, dict):
        return payload
    return json.loads(payload.body.decode("utf-8"))


class TestAuditAccount(unittest.TestCase):
    def test_sums_running_a1_only(self):
        cli = _make_cli([
            _a1("a1-1", "a1-main", 3, 12),
            _a1("a1-2", "a1-small", 1, 6),
            _a1("a1-dead", "a1-terminated", 4, 24, state="TERMINATED"),
            _e2("e2-1", "e2-one"),
        ])
        result = audit_account(cli, FAKE_COMPARTMENT)
        self.assertEqual(result["capOcpu"], 4)
        self.assertEqual(result["capMem"], 24)
        self.assertEqual(result["usedOcpu"], 4)
        self.assertEqual(result["usedMem"], 18)
        self.assertFalse(result["over"])
        self.assertEqual(len(result["instances"]), 2)
        self.assertEqual(result["instances"][0]["name"], "a1-main")
        self.assertEqual(result["instances"][0]["state"], "RUNNING")

    def test_over_provision_math(self):
        cli = _make_cli([
            _a1("a1-1", "a1-main", 4, 24),
            _a1("a1-2", "a1-extra", 2, 12),
        ])
        result = audit_account(cli, FAKE_COMPARTMENT)
        self.assertTrue(result["over"])
        self.assertEqual(result["usedOcpu"], 6)
        self.assertEqual(result["usedMem"], 36)
        self.assertEqual(result["overOcpu"], 2)
        self.assertEqual(result["overMem"], 12)

    def test_no_a1_instances(self):
        cli = _make_cli([_e2("e2-1", "e2-one")])
        result = audit_account(cli, FAKE_COMPARTMENT)
        self.assertFalse(result["over"])
        self.assertEqual(result["usedOcpu"], 0)
        self.assertEqual(result["instances"], [])


class TestAuditAllAccounts(unittest.TestCase):
    def test_aggregates_over_accounts(self):
        over_cli = _make_cli([_a1("a1-1", "a1-main", 4, 24),
                              _a1("a1-2", "a1-extra", 2, 12)])
        ok_cli = _make_cli([_a1("a1-1", "a1-main", 2, 12)])
        clis = {"ACCT-A": over_cli, "ACCT-B": ok_cli}

        def resolve(name):
            return clis[name], FAKE_COMPARTMENT

        result = audit_all_accounts(["ACCT-A", "ACCT-B"], resolve,
                                    label_fn=lambda n: f"label-{n}")
        summary = result["summary"]
        self.assertEqual(summary["total_accounts"], 2)
        self.assertEqual(summary["audited_accounts"], 2)
        self.assertEqual(summary["failed_accounts"], 0)
        self.assertEqual(summary["over_accounts"], 1)
        self.assertEqual(summary["total_over_ocpu"], 2)
        self.assertEqual(summary["total_over_mem_gb"], 12)
        self.assertEqual(summary["total_used_ocpu"], 8)
        self.assertEqual(summary["total_instances"], 3)
        self.assertEqual(result["accounts"][0]["profileLabel"],
                         "label-ACCT-A")
        self.assertEqual(result["accounts"][0]["region"],
                         "ap-singapore-1")

    def test_one_failing_account_does_not_kill_audit(self):
        ok_cli = _make_cli([_a1("a1-1", "a1-main", 2, 12)])

        def resolve(name):
            if name == "ACCT-BAD":
                raise OCIError("NotAuthenticated")
            return ok_cli, FAKE_COMPARTMENT

        result = audit_all_accounts(["ACCT-BAD", "ACCT-GOOD"], resolve)
        self.assertEqual(result["summary"]["total_accounts"], 2)
        self.assertEqual(result["summary"]["audited_accounts"], 1)
        self.assertEqual(result["summary"]["failed_accounts"], 1)
        self.assertEqual(result["summary"]["over_accounts"], 0)
        self.assertFalse(result["accounts"][0]["ok"])
        self.assertIn("error", result["accounts"][0])
        self.assertTrue(result["accounts"][1]["ok"])

    def test_unknown_profile_error_kept_per_account(self):
        def resolve(name):
            raise ValueError(f"未知账号：{name}")

        result = audit_all_accounts(["NOPE"], resolve)
        self.assertEqual(result["summary"]["failed_accounts"], 1)
        self.assertFalse(result["accounts"][0]["ok"])


class TestComputeDownscalePlan(unittest.TestCase):
    def test_noop_when_already_within_target(self):
        instances = [{"id": "ocid1.instance.oc1..a1-1",
                      "display_name": "a1-main", "ocpus": 2,
                      "memory_gb": 12}]
        plan = compute_downscale_plan(instances, 4, 24)
        self.assertTrue(plan["feasible"])
        self.assertEqual(plan["actions"], [])

    def test_even_split_only_lowers(self):
        instances = [
            {"id": "ocid1.instance.oc1..a1-1", "display_name": "a1-main",
             "ocpus": 4, "memory_gb": 24},
            {"id": "ocid1.instance.oc1..a1-2", "display_name": "a1-small",
             "ocpus": 2, "memory_gb": 12},
        ]
        plan = compute_downscale_plan(instances, 4, 24)
        self.assertTrue(plan["feasible"])
        # 4 核/24GB 在两台间平分：2 核/12GB 各一台；小实例本来就
        # 是 2 核/12GB，只动大实例。
        self.assertEqual(len(plan["actions"]), 1)
        action = plan["actions"][0]
        self.assertEqual(action["instance_id"],
                         "ocid1.instance.oc1..a1-1")
        self.assertEqual(action["from_ocpu"], 4)
        self.assertEqual(action["to_ocpu"], 2)
        self.assertEqual(action["from_memory_gb"], 24)
        self.assertEqual(action["to_memory_gb"], 12)
        self.assertEqual(plan["after_ocpu"], 4)
        self.assertEqual(plan["after_memory_gb"], 24)

    def test_never_raises_and_never_deletes(self):
        """方案只含 resize 动作：to 恒 <= from，且实例一台不少。"""
        instances = [
            {"id": "ocid1.instance.oc1..a1-1", "display_name": "a1-main",
             "ocpus": 4, "memory_gb": 24},
            {"id": "ocid1.instance.oc1..a1-2", "display_name": "a1-mid",
             "ocpus": 2, "memory_gb": 12},
            {"id": "ocid1.instance.oc1..a1-3", "display_name": "a1-small",
             "ocpus": 1, "memory_gb": 6},
        ]
        plan = compute_downscale_plan(instances, 4, 24)
        self.assertTrue(plan["feasible"])
        self.assertEqual(plan["instances"], 3)
        for action in plan["actions"]:
            self.assertLessEqual(action["to_ocpu"], action["from_ocpu"])
            self.assertLessEqual(action["to_memory_gb"],
                                 action["from_memory_gb"])
            self.assertGreaterEqual(action["to_ocpu"], 1)
            self.assertGreaterEqual(action["to_memory_gb"],
                                    action["to_ocpu"])
            self.assertNotIn("delete", action)
            self.assertNotIn("terminate", action)
        self.assertLessEqual(plan["after_ocpu"], 4)
        self.assertLessEqual(plan["after_memory_gb"], 24)
        # 平分后总量应尽量贴近目标（4 核/24GB），不是过度降配。
        self.assertEqual(plan["after_ocpu"], 4)
        self.assertEqual(plan["after_memory_gb"], 24)

    def test_infeasible_target_below_instance_count(self):
        instances = [
            {"id": "ocid1.instance.oc1..a1-1", "display_name": "a1-main",
             "ocpus": 2, "memory_gb": 12},
            {"id": "ocid1.instance.oc1..a1-2", "display_name": "a1-small",
             "ocpus": 2, "memory_gb": 12},
            {"id": "ocid1.instance.oc1..a1-3", "display_name": "a1-tiny",
             "ocpus": 1, "memory_gb": 6},
        ]
        plan = compute_downscale_plan(instances, 2, 24)
        self.assertFalse(plan["feasible"])
        self.assertEqual(plan["actions"], [])
        self.assertIn("1 核", plan["reason"])
        plan = compute_downscale_plan(instances, 4, 2)
        self.assertFalse(plan["feasible"])
        self.assertIn("1GB", plan["reason"])

    def test_infeasible_target_above_single_instance_cap(self):
        # 单台 8 核（已超免费上限），目标 6 核：总量 6 仍超单台上限 4 核。
        instances = [{"id": "ocid1.instance.oc1..a1-1",
                      "display_name": "a1-main", "ocpus": 8,
                      "memory_gb": 24}]
        plan = compute_downscale_plan(instances, 6, 24)
        self.assertFalse(plan["feasible"])
        self.assertIn("4 核", plan["reason"])

    def test_infeasible_memory_below_ocpu_floor(self):
        instances = [
            {"id": "ocid1.instance.oc1..a1-1", "display_name": "a1-main",
             "ocpus": 4, "memory_gb": 24},
            {"id": "ocid1.instance.oc1..a1-2", "display_name": "a1-small",
             "ocpus": 2, "memory_gb": 12},
        ]
        # 目标 4 核/3GB：降配后两台至少需要 4GB 内存（内存 >= OCPU）。
        plan = compute_downscale_plan(instances, 4, 3)
        self.assertFalse(plan["feasible"])
        self.assertIn("内存", plan["reason"])

    def test_invalid_targets_raise(self):
        instances = [{"id": "ocid1.instance.oc1..a1-1",
                      "display_name": "a1-main", "ocpus": 2,
                      "memory_gb": 12}]
        with self.assertRaises(ValueError):
            compute_downscale_plan(instances, 0, 24)
        with self.assertRaises(ValueError):
            compute_downscale_plan(instances, "4", 24)

    def test_empty_instances_noop(self):
        plan = compute_downscale_plan([], 4, 24)
        self.assertTrue(plan["feasible"])
        self.assertEqual(plan["actions"], [])
        self.assertEqual(plan["instances"], 0)


class TestExecuteDownscalePlan(unittest.TestCase):
    def _plan(self):
        return {
            "feasible": True,
            "actions": [
                {"instance_id": "ocid1.instance.oc1..a1-1",
                 "name": "a1-main", "from_ocpu": 4, "from_memory_gb": 24,
                 "to_ocpu": 2, "to_memory_gb": 12},
                {"instance_id": "ocid1.instance.oc1..a1-2",
                 "name": "a1-small", "from_ocpu": 2, "from_memory_gb": 12,
                 "to_ocpu": 1, "to_memory_gb": 6},
            ],
        }

    def test_success_and_notify(self):
        calls = []
        progresses = []
        notified = {}

        def resize(instance_id, ocpus, memory_gb):
            calls.append((instance_id, ocpus, memory_gb))

        result = execute_downscale_plan(
            self._plan(), resize,
            progress=progresses.append,
            notify=lambda t, b: notified.update(title=t, body=b),
            sleep_fn=lambda s: None)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["success_count"], 2)
        self.assertEqual(result["fail_count"], 0)
        self.assertEqual(calls, [
            ("ocid1.instance.oc1..a1-1", 2, 12),
            ("ocid1.instance.oc1..a1-2", 1, 6)])
        self.assertTrue(progresses)
        self.assertIn("a1-main", notified["body"])
        self.assertIn("只降配", notified["body"])
        self.assertNotIn("ocid1.instance.oc1..a1-1", notified["body"])

    def test_out_of_capacity_retries_then_succeeds(self):
        attempts = {"n": 0}
        delays = []

        def resize(instance_id, ocpus, memory_gb):
            attempts["n"] += 1
            if attempts["n"] <= 2:
                raise OutOfCapacityError("Out of host capacity")

        result = execute_downscale_plan(
            {"feasible": True, "actions": [self._plan()["actions"][0]]},
            resize, max_attempts=5, retry_delay_seconds=30,
            sleep_fn=delays.append)
        self.assertEqual(result["status"], "done")
        self.assertEqual(attempts["n"], 3)
        self.assertEqual(delays, [30, 30])

    def test_out_of_capacity_exhausted_marks_failed(self):
        attempts = {"n": 0}

        def resize(instance_id, ocpus, memory_gb):
            attempts["n"] += 1
            raise OutOfCapacityError("Out of host capacity")

        result = execute_downscale_plan(
            {"feasible": True, "actions": [self._plan()["actions"][0]]},
            resize, max_attempts=3, retry_delay_seconds=5,
            sleep_fn=lambda s: None)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["fail_count"], 1)
        self.assertEqual(attempts["n"], 3)
        self.assertIn("无容量", result["failed"][0]["error"])

    def test_non_retryable_error_does_not_block_next_instance(self):
        calls = []

        def resize(instance_id, ocpus, memory_gb):
            calls.append(instance_id)
            if instance_id.endswith("a1-1"):
                raise OCIError("LimitExceeded")

        result = execute_downscale_plan(
            self._plan(), resize, sleep_fn=lambda s: None)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["success_count"], 1)
        self.assertEqual(result["fail_count"], 1)
        self.assertEqual(result["done"], ["a1-small"])
        # 限流/配额类错误只试一次，不重试。
        self.assertEqual(len(calls), 2)

    def test_stop_event_cancels_remaining(self):
        stop_event = threading.Event()
        stop_event.set()
        calls = []
        notified = {}

        result = execute_downscale_plan(
            self._plan(), lambda *a: calls.append(a),
            notify=lambda t, b: notified.update(title=t, body=b),
            stop_event=stop_event, sleep_fn=lambda s: None)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(calls, [])
        self.assertEqual(result["skipped_count"], 2)
        self.assertIn("取消", notified["title"])


class FakeTasks:
    """web.tasks.TaskRegistry 的轻量替身（只记调用）。"""

    def __init__(self):
        self.logs = []
        self.statuses = []
        self.results = {}
        self.created = []

    def create(self, kind, detail="", label=None):
        self.created.append((kind, detail, label))
        return "web-g99"

    def append_log(self, task_id, message):
        self.logs.append((task_id, message))
        return True

    def set_status(self, task_id, status):
        self.statuses.append((task_id, status))
        return True

    def set_result(self, task_id, result):
        self.results[task_id] = result
        return True

    def stop_event(self, task_id):
        return None


class TestQuotaRoutes(unittest.TestCase):
    """路由层：直接调端点函数（不走 TestClient），mock resolve 与 TASKS。"""

    def setUp(self):
        from web.routes.quota import clear_quota_cache
        clear_quota_cache()
        self._patches = []
        self.fake_tasks = FakeTasks()
        self._patch("web.routes.quota._get_tasks",
                    lambda: self.fake_tasks)
        self._patch("web.config.PROFILES",
                    {"ACCT-A": {"region": "ap-singapore-1",
                                "compartment_id": FAKE_COMPARTMENT},
                     "ACCT-B": {"region": "ap-singapore-1",
                                "compartment_id": FAKE_COMPARTMENT}})

    def tearDown(self):
        for p in self._patches:
            p.stop()
        from web.routes.quota import clear_quota_cache
        clear_quota_cache()

    def _patch(self, target, value):
        p = patch(target, value)
        p.start()
        self._patches.append(p)
        return p

    def _fake_resolve(self, mapping):
        def resolve(name):
            cli, instances = mapping[name]
            return cli, FAKE_COMPARTMENT
        return resolve

    def test_audit_endpoint_returns_summary_and_accounts(self):
        from web.routes import quota as quota_mod
        over_cli = _make_cli([_a1("a1-1", "a1-main", 4, 24),
                              _a1("a1-2", "a1-extra", 2, 12)])
        ok_cli = _make_cli([_a1("a1-1", "a1-main", 2, 12)])
        clis = {"ACCT-A": over_cli, "ACCT-B": ok_cli}
        self._patch("web.routes.quota.resolve_profile",
                    lambda name, region=None: (clis[name],
                                               FAKE_COMPARTMENT))
        self._patch("web.routes.quota.cached_raw_instances",
                    lambda cli, compartment_id, refresh=False:
                    list(cli.sdk_list_instances(compartment_id)))
        self._patch("web.config.profile_display_name",
                    lambda name, region_count=None: f"label-{name}")

        payload = quota_mod.a1_audit(username="admin")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["total_accounts"], 2)
        self.assertEqual(payload["summary"]["over_accounts"], 1)
        self.assertEqual(payload["summary"]["total_over_ocpu"], 2)
        self.assertEqual(len(payload["accounts"]), 2)
        self.assertEqual(payload["accounts"][0]["profile"], "ACCT-A")

    def test_downscale_requires_confirm(self):
        from web.routes import quota as quota_mod
        body = quota_mod.BatchDownscaleBody(
            profile="ACCT-A", target_ocpu=4, target_memory_gb=24,
            confirm=False)
        payload = _body(quota_mod.a1_batch_downscale(body, username="admin"))
        self.assertFalse(payload["ok"])
        self.assertIn("confirm=true", payload["error"])

    def test_downscale_rejects_unknown_profile(self):
        from web.routes import quota as quota_mod
        body = quota_mod.BatchDownscaleBody(
            profile="NOPE", target_ocpu=4, target_memory_gb=24,
            confirm=True)
        payload = _body(quota_mod.a1_batch_downscale(body, username="admin"))
        self.assertFalse(payload["ok"])
        self.assertIn("未知账号", payload["error"])

    def test_downscale_infeasible_returns_reason(self):
        from web.routes import quota as quota_mod
        cli = _make_cli([_a1("a1-1", "a1-main", 2, 12),
                         _a1("a1-2", "a1-small", 2, 12),
                         _a1("a1-3", "a1-tiny", 1, 6)])
        self._patch("web.routes.quota.resolve_profile",
                    lambda name, region=None: (cli, FAKE_COMPARTMENT))
        self._patch("web.routes.quota.cached_raw_instances",
                    lambda cli, compartment_id, refresh=False:
                    list(cli.sdk_list_instances(compartment_id)))
        body = quota_mod.BatchDownscaleBody(
            profile="ACCT-A", target_ocpu=2, target_memory_gb=24,
            confirm=True)
        payload = _body(quota_mod.a1_batch_downscale(body, username="admin"))
        self.assertFalse(payload["ok"])
        self.assertIn("1 核", payload["error"])

    def test_downscale_noop_when_within_target(self):
        from web.routes import quota as quota_mod
        cli = _make_cli([_a1("a1-1", "a1-main", 2, 12)])
        self._patch("web.routes.quota.resolve_profile",
                    lambda name, region=None: (cli, FAKE_COMPARTMENT))
        self._patch("web.routes.quota.cached_raw_instances",
                    lambda cli, compartment_id, refresh=False:
                    list(cli.sdk_list_instances(compartment_id)))
        body = quota_mod.BatchDownscaleBody(
            profile="ACCT-A", target_ocpu=4, target_memory_gb=24,
            confirm=True)
        payload = quota_mod.a1_batch_downscale(body, username="admin")
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["task_id"])
        self.assertEqual(payload["plan"]["actions"], [])
        self.assertEqual(self.fake_tasks.created, [])

    def test_downscale_starts_background_task(self):
        from web.routes import quota as quota_mod
        cli = _make_cli([_a1("a1-1", "a1-main", 4, 24),
                         _a1("a1-2", "a1-extra", 2, 12)])
        self._patch("web.routes.quota.resolve_profile",
                    lambda name, region=None: (cli, FAKE_COMPARTMENT))
        self._patch("web.routes.quota.cached_raw_instances",
                    lambda cli, compartment_id, refresh=False:
                    list(cli.sdk_list_instances(compartment_id)))
        thread_mock = MagicMock()
        self._patch("threading.Thread", thread_mock)
        body = quota_mod.BatchDownscaleBody(
            profile="ACCT-A", target_ocpu=4, target_memory_gb=24,
            confirm=True)
        payload = quota_mod.a1_batch_downscale(body, username="admin")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["task_id"], "web-g99")
        self.assertEqual(len(payload["plan"]["actions"]), 1)
        self.assertIn("只降配", payload["message"])
        self.assertIn("重启", payload["message"])
        thread_mock.assert_called_once()
        thread_mock.return_value.start.assert_called_once()
        self.assertEqual(len(self.fake_tasks.created), 1)
        self.assertEqual(self.fake_tasks.created[0][0],
                         "a1-batch-downscale")

    def test_downscale_worker_runs_plan_and_notifies(self):
        from web.routes import quota as quota_mod
        cli = _make_cli([_a1("a1-1", "a1-main", 4, 24),
                         _a1("a1-2", "a1-extra", 2, 12)])
        self._patch("web.routes.quota.resolve_profile",
                    lambda name, region=None: (cli, FAKE_COMPARTMENT))
        resized = []
        self._patch("web.routes.quota.resize_instance",
                    lambda c, iid, ocpus, mem: resized.append(
                        (iid, ocpus, mem)))
        notified = {}
        self._patch("web.routes.quota._notify_a1_downscale",
                    lambda t, b: notified.update(title=t, body=b))
        plan = compute_downscale_plan(
            _panel_instances([
                {"display_name": "a1-main", "ocpus": 4, "memory_gb": 24,
                 "id": "ocid1.instance.oc1..a1-1"},
                {"display_name": "a1-extra", "ocpus": 2, "memory_gb": 12,
                 "id": "ocid1.instance.oc1..a1-2"},
            ]), 4, 24)
        quota_mod._run_a1_downscale("web-g99", "ACCT-A", plan)
        self.assertEqual(resized, [("ocid1.instance.oc1..a1-1", 2, 12)])
        self.assertEqual(self.fake_tasks.statuses, [("web-g99", "done")])
        self.assertEqual(
            self.fake_tasks.results["web-g99"]["success_count"], 1)
        self.assertIn("a1-main", notified["body"])


if __name__ == "__main__":
    unittest.main()
