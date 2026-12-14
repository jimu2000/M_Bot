#!/usr/bin/env python3
"""grabber.py 的单元测试（mock OCIClient，不碰真实 API）。

运行：python3 -m unittest tests.test_grabber -v
注意：本测试绝不对真实 API 发起 launch / terminate；编排器正在真实抢机，
测试必须与它零干扰。所有 OCI 调用都是 mock。
"""

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import (OCIClient, OCIError, OutOfCapacityError,
                        QuotaExceededError, RateLimitError,
                        _validate_cli_args)
from oci.grabber import (BACKOFF_INITIAL, CREATE_INTERVAL, CREATE_JITTER,
                         GrabOrphanedInstanceError, Grabber,
                         RUN_MAX_ATTEMPTS, RUN_MAX_TOTAL_SECONDS)

# Placeholders (no real OCIDs appear in tests). 占位符（测试里不出现真实 OCID）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_AD = "xxxx:AP-SINGAPORE-1-AD-1"
FAKE_IMAGE = "ocid1.image.oc1.ap-singapore-1.xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1.ap-singapore-1.xxxxxxxx"
FAKE_INSTANCE_A = "ocid1.instance.oc1.ap-singapore-1.aaaaaaaa"
FAKE_INSTANCE_B = "ocid1.instance.oc1.ap-singapore-1.bbbbbbbb"


def _make_grabber(cli=None, **kwargs):
    """造一个用假值（占位符）的 Grabber，cli 默认是 Mock。"""
    params = dict(
        cli=cli if cli is not None else MagicMock(spec=OCIClient),
        compartment_id=FAKE_COMPARTMENT,
        availability_domain=FAKE_AD,
        shape="VM.Standard.E2.1.Micro",
        image_id=FAKE_IMAGE,
        subnet_id=FAKE_SUBNET,
        display_name="test-instance",
        ssh_keys_file="/tmp/fake_keys.pub",
    )
    params.update(kwargs)
    return Grabber(**params)


def _launch_args(cli):
    """从 mock cli 的调用记录里取 launch 命令参数列表（应只调一次）。"""
    calls = [c.args[0] for c in cli.run_text.call_args_list
             if "launch" in c.args[0]]
    assert len(calls) == 1, f"launch 应只调一次，实际 {len(calls)} 次"
    return calls[0]


def _mock_launch_cli(launch_results=None, instances=None,
                     instance_state="TERMINATED"):
    """造一个 mock cli：launch 走 run_text，读接口走 SDK mock。

    launch_results: launch 调用的返回值序列（元素也可以是异常实例）。
    instances: find_existing 用的 sdk_list_instances 返回值（默认 []，
        即无同名实例；每项是 kebab-case 字典，含 id / time-created /
        lifecycle-state）。
    instance_state: get_instance_state 用的状态（sdk_get_instance 返回）。
    """
    cli = MagicMock(spec=OCIClient)
    launch_iter = iter(launch_results or [])

    def dispatch(args, **kwargs):
        if "launch" not in args:
            raise AssertionError(f"未预期的 run_text 调用：{args}")
        result = next(launch_iter)
        if isinstance(result, Exception):
            raise result
        return result

    cli.run_text.side_effect = dispatch
    cli.sdk_list_instances.return_value = (
        [] if instances is None else instances)
    cli.sdk_get_instance.return_value = {"lifecycle-state": instance_state}
    cli.sdk_list_vnics.return_value = []
    # Default quota check: exhausted (available=0), so existing quota tests keep the old stop-at-once behavior; transient tests override this. 默认配额核实结果：已用完（可用 0），已有配额测试保持旧的“立即停抢”行为；误报测试再改写它。
    cli.sdk_get_resource_availability.return_value = {"available": 0,
                                                      "used": 2}
    # Default storage check: no boot volumes, so 200GB free cap is fully free. 默认硬盘核实：没有启动盘，200GB 免费额度全空。
    cli.sdk_list_boot_volumes.return_value = []
    return cli


def _launch_once_with(**kwargs):
    """用给定 Grabber 参数做一次 try_launch_once，返回 (grabber, launch 参数)。"""
    cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
    grabber = _make_grabber(cli=cli, **kwargs)
    grabber.try_launch_once()
    return grabber, _launch_args(cli)


class TestTryLaunchOnce(unittest.TestCase):
    def test_success_returns_ocid(self):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)

    def test_launch_command_contains_no_retry(self):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        grabber.try_launch_once()
        launch_args = [c.args[0] for c in cli.run_text.call_args_list
                       if "launch" in c.args[0]]
        self.assertEqual(len(launch_args), 1)
        self.assertIn("--no-retry", launch_args[0])
        self.assertIn("--shape", launch_args[0])
        self.assertIn("VM.Standard.E2.1.Micro", launch_args[0])

    def test_existing_instance_reused_without_launch(self):
        created = datetime.now(timezone.utc).isoformat()
        cli = _mock_launch_cli(instances=[{
            "id": FAKE_INSTANCE_A, "time-created": created}])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)
        launch_calls = [c for c in cli.run_text.call_args_list
                        if "launch" in c.args[0]]
        self.assertEqual(launch_calls, [])

    def test_old_same_name_instance_is_not_reused(self):
        created = (datetime.now(timezone.utc)
                   - timedelta(hours=1)).isoformat()
        cli = _mock_launch_cli(
            instances=[{"id": FAKE_INSTANCE_A, "time-created": created}],
            launch_results=[FAKE_INSTANCE_B])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_B)

    def test_missing_created_falls_back_to_old_behavior(self):
        cli = _mock_launch_cli(instances=[{"id": FAKE_INSTANCE_A}])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)

    def test_terminated_same_name_is_not_reused(self):
        # A terminated same-name instance is never reused even when created within 15 minutes: reusing a dead machine turns the grab result into an unusable instance. 已终止的同名实例即使在 15 分钟内创建也不复用：复用死机会把抢机结果变成无法使用的实例。
        created = datetime.now(timezone.utc).isoformat()
        cli = _mock_launch_cli(
            instances=[{"id": FAKE_INSTANCE_A,
                        "time-created": created,
                        "lifecycle-state": "TERMINATED"}],
            launch_results=[FAKE_INSTANCE_B])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_B)

    def test_stopped_same_name_is_not_reused(self):
        created = datetime.now(timezone.utc).isoformat()
        cli = _mock_launch_cli(
            instances=[{"id": FAKE_INSTANCE_A,
                        "time-created": created,
                        "lifecycle-state": "STOPPED"}],
            launch_results=[FAKE_INSTANCE_B])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_B)

    def test_running_same_name_list_shape_is_reused(self):
        created = datetime.now(timezone.utc).isoformat()
        cli = _mock_launch_cli(instances=[{
            "id": FAKE_INSTANCE_A, "time-created": created,
            "lifecycle-state": "RUNNING"}])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)
        launch_calls = [c for c in cli.run_text.call_args_list
                        if "launch" in c.args[0]]
        self.assertEqual(launch_calls, [])

    def test_newest_terminated_but_older_running_is_reused(self):
        now = datetime.now(timezone.utc)
        cli = _mock_launch_cli(instances=[
            {"id": FAKE_INSTANCE_B,
             "time-created": now.isoformat(),
             "lifecycle-state": "TERMINATED"},
            {"id": FAKE_INSTANCE_A,
             "time-created": (now - timedelta(minutes=5)).isoformat(),
             "lifecycle-state": "RUNNING"},
        ])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)

    def test_find_existing_null_returns_none(self):
        cli = _mock_launch_cli(instances=[],
                               launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        self.assertEqual(grabber.try_launch_once(), FAKE_INSTANCE_A)

    def test_out_of_capacity_returns_none(self):
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("Out of host capacity")])
        grabber = _make_grabber(cli=cli)
        self.assertIsNone(grabber.try_launch_once())

    def test_rate_limit_propagates(self):
        cli = _mock_launch_cli(
            launch_results=[RateLimitError("TooManyRequests")])
        grabber = _make_grabber(cli=cli)
        with self.assertRaises(RateLimitError):
            grabber.try_launch_once()

    def test_quota_propagates(self):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        grabber = _make_grabber(cli=cli)
        with self.assertRaises(QuotaExceededError):
            grabber.try_launch_once()


class TestRun(unittest.TestCase):
    @patch("oci.grabber.time.sleep")
    def test_rate_limit_backoff_doubles(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[RateLimitError("TooManyRequests"),
                            RateLimitError("TooManyRequests"),
                            FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(cli=cli, on_event=lambda e, m: events.append(e))
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 3)
        sleep_seconds = [c.args[0] for c in mock_sleep.call_args_list]
        self.assertEqual(sleep_seconds, [BACKOFF_INITIAL, BACKOFF_INITIAL * 2])
        self.assertEqual(events.count("rate_limited"), 2)
        self.assertIn("done", events)

    @patch("oci.grabber.time.sleep")
    def test_quota_stops_and_emits_event(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        quota_calls = [c for c in on_event.call_args_list
                       if c.args and c.args[0] == "quota"]
        self.assertEqual(len(quota_calls), 1)
        launch_calls = [c for c in cli.run_text.call_args_list
                        if "launch" in c.args[0]]
        self.assertEqual(len(launch_calls), 1)


class TestQuotaVerification(unittest.TestCase):
    """LimitExceeded 先核实再停抢（2026-01-05 新加坡 E2 误报实测：
    launch 报 standard-e2-micro-core-count 超限，但 Limits API 当时
    显示可用 2、已用 0，一次误报不应停掉整轮抢机）。"""

    def _quota_events(self, on_event):
        return [c for c in on_event.call_args_list
                if c.args and c.args[0] == "quota"]

    def _launch_calls(self, cli):
        return [c for c in cli.run_text.call_args_list
                if "launch" in c.args[0]]

    @patch("oci.grabber.time.sleep")
    def test_transient_quota_with_room_keeps_grabbing(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[
            QuotaExceededError("LimitExceeded"),
            QuotaExceededError("LimitExceeded"),
            FAKE_INSTANCE_A])
        cli.sdk_get_resource_availability.return_value = {"available": 2,
                                                          "used": 0}
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(self._quota_events(on_event), [])
        self.assertEqual(len(self._launch_calls(cli)), 3)

    @patch("oci.grabber.time.sleep")
    def test_transient_quota_stops_after_max(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")] * 4)
        cli.sdk_get_resource_availability.return_value = {"available": 2,
                                                          "used": 0}
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 4)
        self.assertEqual(len(self._quota_events(on_event)), 1)

    @patch("oci.grabber.time.sleep")
    def test_quota_exhausted_stops_at_once(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        # 默认 mock 就是 available=0（已用完），直接停抢，只 launch 一次。
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 1)
        self.assertEqual(len(self._quota_events(on_event)), 1)

    @patch("oci.grabber.time.sleep")
    def test_quota_check_failure_stops_at_once(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        cli.sdk_get_resource_availability.side_effect = OCIError(
            "Limits API 不通")
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 1)
        self.assertEqual(len(self._quota_events(on_event)), 1)

    @patch("oci.grabber.time.sleep")
    def test_transient_counter_resets_after_out_of_capacity(
            self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[
            QuotaExceededError("LimitExceeded"),
            OutOfCapacityError("Out of host capacity"),
            QuotaExceededError("LimitExceeded"),
            QuotaExceededError("LimitExceeded"),
            QuotaExceededError("LimitExceeded"),
            FAKE_INSTANCE_A])
        cli.sdk_get_resource_availability.return_value = {"available": 2,
                                                          "used": 0}
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 6)
        self.assertEqual(self._quota_events(on_event), [])

    def _quota_message(self, on_event):
        quota = self._quota_events(on_event)
        self.assertEqual(len(quota), 1)
        return quota[0].args[1]

    def _avail_by_limit(self, table):
        """按配额名返回不同余量的 Limits mock（A1 要分核数/内存两项核实）。"""
        def _dispatch(service, limit_name, compartment_id,
                      availability_domain):
            return table[limit_name]
        return _dispatch

    def _boot_volumes(self, *sizes):
        """造启动盘列表：每项 (大小 GB, 状态)，默认 AVAILABLE。"""
        return [{"lifecycle-state": state, "size-in-gbs": size,
                 "id": f"ocid1.bootvolume.oc1..{i}",
                 "display-name": f"boot-{i}"}
                for i, (size, state) in enumerate(sizes)]

    @patch("oci.grabber.time.sleep")
    def test_a1_all_room_keeps_grabbing(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[
            QuotaExceededError("LimitExceeded"), FAKE_INSTANCE_A])
        cli.sdk_get_resource_availability.side_effect = (
            self._avail_by_limit({
                "standard-a1-core-count": {"available": 10, "used": 3},
                "standard-a1-memory-count": {"available": 100,
                                             "used": 13}}))
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event,
                                shape="VM.Standard.A1.Flex",
                                ocpus=2, memory_gb=12)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(self._quota_events(on_event), [])

    @patch("oci.grabber.time.sleep")
    def test_a1_memory_exhausted_stops_at_once(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        cli.sdk_get_resource_availability.side_effect = (
            self._avail_by_limit({
                "standard-a1-core-count": {"available": 10, "used": 3},
                "standard-a1-memory-count": {"available": 0,
                                             "used": 24}}))
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event,
                                shape="VM.Standard.A1.Flex",
                                ocpus=2, memory_gb=12)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 1)
        self.assertIn("standard-a1-memory-count",
                      self._quota_message(on_event))

    @patch("oci.grabber.time.sleep")
    def test_e2_storage_full_stops_at_once(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        cli.sdk_get_resource_availability.return_value = {"available": 2,
                                                          "used": 0}
        # 已用 190GB，只剩 10GB，不够新启动盘 47GB；已终止的 47GB 盘不占额度。
        cli.sdk_list_boot_volumes.return_value = self._boot_volumes(
            (190, "AVAILABLE"), (47, "TERMINATED"))
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 1)
        self.assertIn("硬盘余量不足", self._quota_message(on_event))

    @patch("oci.grabber.time.sleep")
    def test_e2_storage_exactly_enough_keeps_grabbing(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[
            QuotaExceededError("LimitExceeded"), FAKE_INSTANCE_A])
        cli.sdk_get_resource_availability.return_value = {"available": 2,
                                                          "used": 0}
        # 已用 153GB，余 47GB，刚好够新启动盘 47GB（余量 == 需要量算有余量）。
        cli.sdk_list_boot_volumes.return_value = self._boot_volumes(
            (153, "AVAILABLE"))
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(self._quota_events(on_event), [])

    @patch("oci.grabber.time.sleep")
    def test_unknown_shape_stops_at_once(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[QuotaExceededError("LimitExceeded")])
        cli.sdk_get_resource_availability.return_value = {"available": 99,
                                                          "used": 0}
        on_event = MagicMock()
        grabber = _make_grabber(cli=cli, on_event=on_event,
                                shape="VM.Standard.E3.Flex")
        with self.assertRaises(QuotaExceededError):
            grabber.run()
        self.assertEqual(len(self._launch_calls(cli)), 1)
        self.assertIn("无法核实配额", self._quota_message(on_event))

    @patch("oci.grabber.time.sleep")
    def test_wrong_cpu_terminates_and_continues(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[FAKE_INSTANCE_A, FAKE_INSTANCE_B])
        cli.run.return_value = None
        events = []
        grabber = _make_grabber(cli=cli, target_cpu="7J13",
                                on_event=lambda e, m: events.append(e))
        grabber.cpu_check_hook = MagicMock(
            side_effect=["AMD EPYC 7742", "AMD EPYC 7J13"])
        with patch.object(Grabber, "get_public_ip",
                          return_value="203.0.113.10") as mock_ip:
            result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_B)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.releases, 1)
        self.assertEqual(grabber.cpu_check_hook.call_count, 2)
        self.assertEqual(mock_ip.call_count, 2)
        terminate_calls = [c for c in cli.run.call_args_list
                           if "terminate" in c.args[0]]
        self.assertEqual(len(terminate_calls), 1)
        terminate_args = terminate_calls[0].args[0]
        self.assertIn(FAKE_INSTANCE_A, terminate_args)
        self.assertIn("--preserve-boot-volume", terminate_args)
        self.assertIn("false", terminate_args)
        self.assertIn("--force", terminate_args)
        self.assertIn("wrong_cpu", events)
        self.assertIn("done", events)

    @patch("oci.grabber.time.sleep")
    def test_target_cpu_list_keeps_any_match(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[FAKE_INSTANCE_A, FAKE_INSTANCE_B])
        cli.run.return_value = None
        events = []
        grabber = _make_grabber(cli=cli, target_cpu=["7J13", "7745"],
                                on_event=lambda e, m: events.append(e))
        grabber.cpu_check_hook = MagicMock(
            side_effect=["AMD EPYC 7551", "AMD EPYC 7745"])
        with patch.object(Grabber, "get_public_ip",
                          return_value="203.0.113.10"):
            result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_B)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.releases, 1)
        self.assertEqual(result.cpu_model, "AMD EPYC 7745")
        self.assertIn("wrong_cpu", events)
        self.assertIn("done", events)

    @patch("oci.grabber.time.sleep")
    def test_cpu_check_none_keeps_instance(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(cli=cli, target_cpu=["7J13", "7745"],
                                on_event=lambda e, m: events.append(e))
        grabber.cpu_check_hook = MagicMock(return_value=None)
        with patch.object(Grabber, "get_public_ip",
                          return_value="203.0.113.10"):
            result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(result.releases, 0)
        self.assertIsNone(result.cpu_model)
        self.assertIn("cpu_check_failed", events)
        self.assertIn("done", events)
        terminate_calls = [c for c in cli.run.call_args_list
                           if "terminate" in c.args[0]]
        self.assertEqual(len(terminate_calls), 0)

    @patch("oci.grabber.time.sleep")
    def test_cpu_check_raises_keeps_instance(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(cli=cli, target_cpu="7J13",
                                on_event=lambda e, m: events.append(e))
        grabber.cpu_check_hook = MagicMock(
            side_effect=RuntimeError("ssh boom"))
        with patch.object(Grabber, "get_public_ip",
                          return_value="203.0.113.10"):
            result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.releases, 0)
        self.assertIsNone(result.cpu_model)
        self.assertIn("cpu_check_failed", events)
        self.assertIn("done", events)

    def test_target_cpus_normalized(self):
        self.assertEqual(_make_grabber(target_cpu="7J13").target_cpus,
                         ["7J13"])
        self.assertEqual(
            _make_grabber(target_cpu=["7J13", "7745"]).target_cpus,
            ["7J13", "7745"])
        self.assertEqual(_make_grabber(target_cpu=None).target_cpus, [])
        self.assertEqual(_make_grabber(target_cpu="").target_cpus, [])
        self.assertEqual(_make_grabber().target_cpus, [])

    @patch("oci.grabber.time.sleep")
    def test_no_capacity_retries_then_succeeds(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("Out of host capacity"),
                            FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.releases, 0)
        self.assertGreaterEqual(result.elapsed_seconds, 0)
        self.assertEqual(mock_sleep.call_count, 1)
        wait = mock_sleep.call_args[0][0]
        self.assertGreaterEqual(wait, CREATE_INTERVAL - CREATE_JITTER)
        self.assertLessEqual(wait, CREATE_INTERVAL + CREATE_JITTER)

    @patch("oci.grabber.time.sleep")
    def test_max_attempts_raises(self, mock_sleep):
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("Out of host capacity")] * 5)
        grabber = _make_grabber(cli=cli)
        with self.assertRaises(RuntimeError):
            grabber.run(max_attempts=3)
        launch_calls = [c for c in cli.run_text.call_args_list
                        if "launch" in c.args[0]]
        self.assertEqual(len(launch_calls), 3)


class TestTotalTimeoutAndOrphan(unittest.TestCase):
    """P0-7：run() 总时长/总次数上限；实例已建但后续步骤失败时带完整
    OCID 上报并尝试终止（消息与事件里只留末 4 位）。"""

    def _launch_calls(self, cli):
        return [c for c in cli.run_text.call_args_list
                if "launch" in c.args[0]]

    def test_default_caps(self):
        # 默认无限：总时长与次数均不设上限（0），有人半年都开不出来。
        self.assertEqual(RUN_MAX_TOTAL_SECONDS, 0)
        self.assertEqual(RUN_MAX_ATTEMPTS, 0)

    @patch("oci.grabber.time.sleep")
    def test_zero_caps_mean_unlimited(self, mock_sleep):
        # 显式传 0 = 无限，不再第一次检查就 timeout。
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("no capacity")] * 3
            + [FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        result = grabber.run(max_attempts=0, max_total_seconds=0)
        self.assertEqual(result.attempts, 4)

    @patch("oci.grabber.time.sleep")
    def test_total_timeout_stops_before_first_attempt(self, mock_sleep):
        # 正数上限已过期（负时钟推进模拟）：到限即停，launch 不调。
        # 注：0 现表示无限，见 test_zero_caps_mean_unlimited。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(
            cli=cli, on_event=lambda e, m: events.append(e))
        ticks = iter([1000.0, 2000.0])
        with patch("oci.grabber.time.monotonic",
                   side_effect=lambda: next(ticks, 2000.0)), \
                self.assertRaises(RuntimeError) as ctx:
            grabber.run(max_total_seconds=60)
        self.assertIn("总时长", str(ctx.exception))
        self.assertIn("timeout", events)
        self.assertEqual(self._launch_calls(cli), [])

    @patch("oci.grabber.time.sleep")
    def test_total_timeout_mid_run(self, mock_sleep):
        # 时钟走过 deadline：第一轮无容量后，第二轮检查即停，不再 launch。
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("no capacity"),
                            FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(
            cli=cli, on_event=lambda e, m: events.append(e))
        state = {"now": 1000.0}

        def _sleep_and_advance(seconds):
            state["now"] += 3600
            return False

        grabber._sleep = _sleep_and_advance
        with patch("oci.grabber.time.monotonic",
                   side_effect=lambda: state["now"]):
            with self.assertRaises(RuntimeError) as ctx:
                grabber.run(max_total_seconds=60)
        self.assertIn("总时长", str(ctx.exception))
        self.assertIn("timeout", events)
        self.assertEqual(len(self._launch_calls(cli)), 1)

    @patch("oci.grabber.time.sleep")
    def test_default_attempts_cap_applies(self, mock_sleep):
        # 默认次数上限：不传 max_attempts 也按 RUN_MAX_ATTEMPTS 停。
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("no capacity")] * 5)
        grabber = _make_grabber(cli=cli)
        with patch("oci.grabber.RUN_MAX_ATTEMPTS", 2):
            with self.assertRaises(RuntimeError) as ctx:
                grabber.run()
        self.assertIn("最大尝试次数 2", str(ctx.exception))
        self.assertEqual(len(self._launch_calls(cli)), 2)

    @patch("oci.grabber.time.sleep")
    def test_explicit_inf_disables_caps(self, mock_sleep):
        # 传 float("inf") 可关闭上限：3 次后抢到，不受默认上限影响。
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("no capacity"),
                            OutOfCapacityError("no capacity"),
                            FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        result = grabber.run(max_attempts=float("inf"),
                             max_total_seconds=float("inf"))
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertEqual(result.attempts, 3)

    def test_get_public_ip_timeout_carries_full_ocid(self):
        # get_public_ip 超时抛 GrabOrphanedInstanceError：完整 OCID 在
        # .instance_id 上，消息里只有末 4 位。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        with patch("oci.grabber.PUBLIC_IP_MAX_POLLS", 2), \
                patch("oci.grabber.time.sleep"):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.get_public_ip(FAKE_INSTANCE_A)
        err = ctx.exception
        self.assertEqual(err.instance_id, FAKE_INSTANCE_A)
        self.assertNotIn(FAKE_INSTANCE_A, str(err))
        self.assertIn(FAKE_INSTANCE_A[-4:], str(err))

    def test_terminate_timeout_carries_full_ocid(self):
        # terminate 等不到 TERMINATED：同样带完整 OCID，且
        # cleanup_attempted 为 True（终止已下发并等满窗口，不应重试）。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A],
                               instance_state="RUNNING")
        grabber = _make_grabber(cli=cli)
        with patch("oci.grabber.TERMINATE_MAX_POLLS", 2), \
                patch("oci.grabber.time.sleep"):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.terminate_instance(FAKE_INSTANCE_A)
        err = ctx.exception
        self.assertEqual(err.instance_id, FAKE_INSTANCE_A)
        self.assertTrue(err.cleanup_attempted)
        self.assertNotIn(FAKE_INSTANCE_A, str(err))

    @patch("oci.grabber.time.sleep")
    def test_public_ip_timeout_terminates_orphan(self, mock_sleep):
        # run() 里取不到公网 IP：尝试终止该实例，异常带完整 OCID。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        cli.run.return_value = None
        events = []
        grabber = _make_grabber(
            cli=cli, target_cpu="7J13",
            on_event=lambda e, m: events.append((e, m)))
        grabber.cpu_check_hook = MagicMock(return_value="AMD EPYC 7J13")
        with patch.object(
                Grabber, "get_public_ip",
                side_effect=GrabOrphanedInstanceError(
                    "no ip", FAKE_INSTANCE_A)):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.run()
        err = ctx.exception
        self.assertEqual(err.instance_id, FAKE_INSTANCE_A)
        self.assertNotIn(FAKE_INSTANCE_A, str(err))
        terminate_calls = [c for c in cli.run.call_args_list
                           if "terminate" in c.args[0]]
        self.assertEqual(len(terminate_calls), 1)
        self.assertIn(FAKE_INSTANCE_A, terminate_calls[0].args[0])
        self.assertIn("orphan_released", [e for e, _ in events])
        for _e, m in events:
            self.assertNotIn(FAKE_INSTANCE_A, m)

    @patch("oci.grabber.time.sleep")
    def test_orphan_cleanup_failure_alerts(self, mock_sleep):
        # 终止也失败：发 orphan_cleanup_failed 事件，异常仍带完整 OCID。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        cli.run.side_effect = OCIError("terminate boom")
        events = []
        grabber = _make_grabber(
            cli=cli, target_cpu="7J13",
            on_event=lambda e, m: events.append((e, m)))
        grabber.cpu_check_hook = MagicMock(return_value="AMD EPYC 7J13")
        with patch.object(
                Grabber, "get_public_ip",
                side_effect=GrabOrphanedInstanceError(
                    "no ip", FAKE_INSTANCE_A)):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.run()
        self.assertEqual(ctx.exception.instance_id, FAKE_INSTANCE_A)
        self.assertIn("orphan_cleanup_failed", [e for e, _ in events])
        self.assertNotIn("orphan_released", [e for e, _ in events])
        for _e, m in events:
            self.assertNotIn(FAKE_INSTANCE_A, m)

    @patch("oci.grabber.time.sleep")
    def test_wrong_cpu_terminate_failure_carries_ocid(self, mock_sleep):
        # CPU 不符、释放时终止失败：发 terminate_failed 事件，异常带
        # 完整 OCID，且不再继续抢（只 launch 了一次）。
        cli = _mock_launch_cli(
            launch_results=[FAKE_INSTANCE_A, FAKE_INSTANCE_B])
        cli.run.side_effect = OCIError("terminate boom")
        events = []
        grabber = _make_grabber(
            cli=cli, target_cpu="7J13",
            on_event=lambda e, m: events.append((e, m)))
        grabber.cpu_check_hook = MagicMock(return_value="AMD EPYC 7742")
        with patch.object(Grabber, "get_public_ip",
                          return_value="203.0.113.10"):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.run()
        self.assertEqual(ctx.exception.instance_id, FAKE_INSTANCE_A)
        self.assertIn("terminate_failed", [e for e, _ in events])
        self.assertEqual(len(self._launch_calls(cli)), 1)
        for _e, m in events:
            self.assertNotIn(FAKE_INSTANCE_A, m)

    @patch("oci.grabber.time.sleep")
    def test_reserved_ip_bind_failure_terminates_orphan(self, mock_sleep):
        # 保留 IP 绑定失败：同样尝试终止已建实例，异常带完整 OCID。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        cli.run.return_value = None
        events = []
        grabber = _make_grabber(
            cli=cli, reserved_ip_id="ocid1.publicip.oc1..xxxx",
            on_event=lambda e, m: events.append(e))
        with patch("oci.grabber.bind_reserved_ip",
                   side_effect=RuntimeError("bind boom")):
            with self.assertRaises(GrabOrphanedInstanceError) as ctx:
                grabber.run()
        self.assertEqual(ctx.exception.instance_id, FAKE_INSTANCE_A)
        terminate_calls = [c for c in cli.run.call_args_list
                           if "terminate" in c.args[0]]
        self.assertEqual(len(terminate_calls), 1)
        self.assertIn("orphan_released", events)


class TestJitter(unittest.TestCase):
    def test_interval_within_range(self):
        grabber = _make_grabber()
        for _ in range(200):
            wait = grabber._next_interval()
            self.assertGreaterEqual(wait, CREATE_INTERVAL - CREATE_JITTER)
            self.assertLessEqual(wait, CREATE_INTERVAL + CREATE_JITTER)


class TestCancellation(unittest.TestCase):
    def test_preset_stop_event_cancels_before_launch(self):
        import threading

        from oci.grabber import GrabCancelledError

        stop_event = threading.Event()
        stop_event.set()
        cli = MagicMock(spec=OCIClient)
        events = []
        grabber = _make_grabber(
            cli=cli, stop_event=stop_event,
            on_event=lambda e, m: events.append(e))
        with self.assertRaises(GrabCancelledError):
            grabber.run()
        self.assertEqual(cli.run_text.call_count, 0)
        self.assertIn("cancelled", events)

    @patch("oci.grabber.time.sleep")
    def test_stop_during_run_cancels_after_first_attempt(self, mock_sleep):
        import threading

        from oci.grabber import GrabCancelledError

        stop_event = threading.Event()
        cli = _mock_launch_cli(
            launch_results=[OutOfCapacityError("Out of host capacity")] * 5)

        def on_event(event_type, message):
            if event_type == "attempt":
                stop_event.set()

        grabber = _make_grabber(cli=cli, stop_event=stop_event,
                                on_event=on_event)
        with self.assertRaises(GrabCancelledError):
            grabber.run()
        launch_calls = [c for c in cli.run_text.call_args_list
                        if "launch" in c.args[0]]
        self.assertEqual(len(launch_calls), 1)
        mock_sleep.assert_not_called()

    def test_sleep_returns_immediately_when_stopped(self):
        import threading
        import time as time_module

        stop_event = threading.Event()
        stop_event.set()
        grabber = _make_grabber(stop_event=stop_event)
        started = time_module.monotonic()
        self.assertTrue(grabber._sleep(600))
        self.assertLess(time_module.monotonic() - started, 1.0)

    def test_get_public_ip_cancelled(self):
        import threading

        from oci.grabber import GrabCancelledError

        stop_event = threading.Event()
        stop_event.set()
        cli = _mock_launch_cli()
        grabber = _make_grabber(cli=cli, stop_event=stop_event)
        with self.assertRaises(GrabCancelledError):
            grabber.get_public_ip(FAKE_INSTANCE_A)


class TestLaunchOptions(unittest.TestCase):
    """launch 命令的可选参数构造（阶段 3b：shape-config 等接入）。"""

    def test_a1_flex_shape_config(self):
        # A1.Flex + ocpus=4/memory_gb=24: launch includes --shape-config, and the parsed JSON has ocpus=4, memoryInGBs=24 (note the memoryInGBs casing). A1.Flex + ocpus=4/memory_gb=24 时 launch 含 --shape-config，JSON 解析后 ocpus=4、memoryInGBs=24（注意 memoryInGBs 的大小写）。
        _, args = _launch_once_with(shape="VM.Standard.A1.Flex",
                                    ocpus=4, memory_gb=24)
        self.assertIn("--shape-config", args)
        value = args[args.index("--shape-config") + 1]
        config = json.loads(value)
        self.assertEqual(config, {"ocpus": 4, "memoryInGBs": 24})

    def test_e2_never_gets_shape_config(self):
        _, args = _launch_once_with(shape="VM.Standard.E2.1.Micro",
                                    ocpus=4, memory_gb=24)
        self.assertNotIn("--shape-config", args)

    def test_flex_shape_config_requires_both_values(self):
        _, args = _launch_once_with(shape="VM.Standard.A1.Flex",
                                    ocpus=4, memory_gb=None)
        self.assertNotIn("--shape-config", args)

    def test_boot_volume_size(self):
        _, args = _launch_once_with(boot_volume_size_gbs=100)
        self.assertIn("--boot-volume-size-in-gbs", args)
        self.assertEqual(args[args.index("--boot-volume-size-in-gbs") + 1],
                         "100")

    def test_boot_volume_size_default_absent(self):
        _, args = _launch_once_with()
        self.assertNotIn("--boot-volume-size-in-gbs", args)

    def test_assign_public_ip_false(self):
        _, args = _launch_once_with(assign_public_ip=False)
        self.assertEqual(args[args.index("--assign-public-ip") + 1], "false")

    def test_assign_public_ip_default_true(self):
        _, args = _launch_once_with()
        self.assertEqual(args[args.index("--assign-public-ip") + 1], "true")

    def test_assign_ipv6_true(self):
        # Note: OCI CLI 3.96.3 has no --assign-ipv6 flag; the actual flag for IPv6 assignment is --assign-ipv6-ip (verified with `oci compute instance launch --help`), so the implementation passes --assign-ipv6-ip. 注意：OCI CLI 3.96.3 没有 --assign-ipv6 参数，IPv6 分配的实际参数名是 --assign-ipv6-ip（`oci compute instance launch --help` 实测），所以实现传的是 --assign-ipv6-ip。
        _, args = _launch_once_with(assign_ipv6=True)
        self.assertIn("--assign-ipv6-ip", args)
        self.assertEqual(args[args.index("--assign-ipv6-ip") + 1], "true")
        self.assertNotIn("--assign-ipv6", args)

    def test_full_launch_args_pass_cli_validation(self):
        # 2026-01-07 回归：S6 白名单漏了 --assign-public-ip 与
        # --assign-ipv6-ip，抢机每次都在 _validate_cli_args 里抛
        # ValueError、一次也没真正发到 OCI。Grabber 拼出的参数必须
        # 原样过白名单校验（全选项都开时也一样）。
        _, args = _launch_once_with(
            shape="VM.Standard.A1.Flex", ocpus=4, memory_gb=24,
            assign_public_ip=True, assign_ipv6=True,
            boot_volume_size_gbs=100)
        _validate_cli_args(args)  # 不抛错即通过

    def test_assign_ipv6_default_false(self):
        _, args = _launch_once_with()
        self.assertNotIn("--assign-ipv6-ip", args)

    def test_user_data_file_content(self):
        script = "#!/bin/bash\necho hello\n"
        grabber, args = _launch_once_with(user_data=script)
        try:
            self.assertIn("--user-data-file", args)
            path = args[args.index("--user-data-file") + 1]
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), script)
        finally:
            grabber.cleanup()

    def test_user_data_empty_absent(self):
        for empty in ("", None):
            _, args = _launch_once_with(user_data=empty)
            self.assertNotIn("--user-data-file", args)

    def test_no_ssh_keys_file_omits_parameter(self):
        _, args = _launch_once_with(ssh_keys_file=None)
        self.assertNotIn("--ssh-authorized-keys-file", args)

    def test_empty_ssh_keys_file_omits_parameter(self):
        _, args = _launch_once_with(ssh_keys_file="")
        self.assertNotIn("--ssh-authorized-keys-file", args)

    def test_ssh_keys_file_present_by_default(self):
        _, args = _launch_once_with()
        self.assertIn("--ssh-authorized-keys-file", args)
        self.assertEqual(
            args[args.index("--ssh-authorized-keys-file") + 1],
            "/tmp/fake_keys.pub")

    @patch("oci.grabber.time.sleep")
    def test_run_cleans_up_user_data_file(self, mock_sleep):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli, user_data="#!/bin/bash\necho hi\n")
        path = grabber._ensure_user_data_file()
        self.assertTrue(os.path.exists(path))
        grabber.run()
        self.assertFalse(os.path.exists(path))
        self.assertIsNone(grabber._user_data_file)


class TestDelayRange(unittest.TestCase):
    """min_delay/max_delay 到 interval/jitter 的映射。"""

    def test_custom_delay_range(self):
        grabber = _make_grabber(min_delay=20, max_delay=50)
        self.assertEqual(grabber._interval, 35)
        self.assertEqual(grabber._jitter, 15)
        for _ in range(200):
            wait = grabber._next_interval()
            self.assertGreaterEqual(wait, 20)
            self.assertLessEqual(wait, 50)

    def test_default_delay_unchanged(self):
        grabber = _make_grabber()
        self.assertEqual(grabber._interval, CREATE_INTERVAL)
        self.assertEqual(grabber._jitter, CREATE_JITTER)

    def test_partial_delay_falls_back_to_default(self):
        for kwargs in ({"min_delay": 20}, {"max_delay": 50},
                       {"min_delay": 20, "max_delay": 0}):
            grabber = _make_grabber(**kwargs)
            self.assertEqual(grabber._interval, CREATE_INTERVAL)
            self.assertEqual(grabber._jitter, CREATE_JITTER)

    def test_min_greater_than_max_raises(self):
        with self.assertRaises(ValueError):
            _make_grabber(min_delay=50, max_delay=20)


class TestIpv6Wiring(unittest.TestCase):
    """IPv6 自动开启接线：assign_ipv6 时抢机前补齐子网、抢到后补 VNIC。

    ensure 函数本身在 tests/test_network_ipv6.py 里测；这里只测
    Grabber 是否在正确时机调用它们、以及补齐失败时抢机不停。
    """

    def _run_ok(self, assign_ipv6, subnet_report=None, inst_report=None):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(
            cli=cli, assign_ipv6=assign_ipv6,
            on_event=lambda e, m: events.append(e))
        subnet_report = subnet_report if subnet_report is not None else {
            "ok": True, "subnet_id": FAKE_SUBNET,
            "changed": ["subnet-ipv6"], "notes": ["子网已补 /64"]}
        inst_report = inst_report if inst_report is not None else {
            "ok": True, "instance_id": FAKE_INSTANCE_A,
            "ipv6_address": "2001:db8::1", "created": True}
        with patch("oci.grabber.ensure_ipv6_for_subnet",
                   return_value=subnet_report) as mock_subnet, \
                patch("oci.grabber.ensure_ipv6_for_instance",
                      return_value=inst_report) as mock_inst:
            result = grabber.run()
        return result, events, mock_subnet, mock_inst

    @patch("oci.grabber.time.sleep")
    def test_ipv6_on_ensures_subnet_before_launch(self, _sleep):
        result, events, mock_subnet, mock_inst = self._run_ok(True)
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        # 子网补齐只调一次，且发生在 launch 之前（mock 的调用顺序：
        # subnet ensure 在 launch 的 run_text 之前）。
        self.assertEqual(mock_subnet.call_count, 1)
        args, kwargs = mock_subnet.call_args
        self.assertEqual(args[1], FAKE_SUBNET)
        self.assertEqual(kwargs.get("compartment_id"), FAKE_COMPARTMENT)
        # 抢到后给实例补 IPv6。
        self.assertEqual(mock_inst.call_count, 1)
        self.assertEqual(mock_inst.call_args.args[1], FAKE_INSTANCE_A)
        self.assertIn("ipv6_setup", events)

    @patch("oci.grabber.time.sleep")
    def test_ipv6_off_calls_neither(self, _sleep):
        result, _events, mock_subnet, mock_inst = self._run_ok(False)
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        mock_subnet.assert_not_called()
        mock_inst.assert_not_called()

    @patch("oci.grabber.time.sleep")
    def test_ipv6_subnet_setup_failure_does_not_stop_grab(self, _sleep):
        result, events, mock_subnet, mock_inst = self._run_ok(
            True, subnet_report={"ok": False, "error": "VCN 无权限",
                                 "changed": [], "notes": []})
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertIn("ipv6_setup_failed", events)
        # 子网补齐失败也不影响抢到后的 VNIC 补齐尝试。
        self.assertEqual(mock_inst.call_count, 1)

    @patch("oci.grabber.time.sleep")
    def test_ipv6_instance_setup_failure_does_not_fail_grab(self, _sleep):
        result, events, _mock_subnet, mock_inst = self._run_ok(
            True, inst_report={"ok": False, "error": "VNIC 无 IPv6",
                               "created": False})
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        self.assertIn("ipv6_setup_failed", events)


FAKE_PUBLIC_IP = "ocid1.publicip.oc1..xxxxxxxx"
FAKE_RESERVED_IP = "203.0.113.10"  # TEST-NET-3, a documentation-reserved address, not a real IP. TEST-NET-3，文档保留地址，非真实 IP。


class TestGrabberReservedIp(unittest.TestCase):
    """创建时选保留 IP：建机不分临时 IP，RUNNING 后立即绑定。"""

    def test_reserved_ip_launch_uses_no_public_ip(self):
        # Even when the caller passes assign_public_ip=True, a
        # reserved-IP grab forces it to False (an ephemeral IP would
        # waste a free public-IP slot and give DD/notify the wrong IP).
        # 选了保留 IP 时不管调用方传什么，launch 一律不分临时 IP。
        _grabber, args = _launch_once_with(
            reserved_ip_id=FAKE_PUBLIC_IP, assign_public_ip=True)
        idx = args.index("--assign-public-ip")
        self.assertEqual(args[idx + 1], "false")

    def test_ephemeral_launch_still_assigns_public_ip(self):
        _grabber, args = _launch_once_with()
        idx = args.index("--assign-public-ip")
        self.assertEqual(args[idx + 1], "true")

    @patch("oci.grabber.bind_reserved_ip", return_value=FAKE_RESERVED_IP)
    def test_reserved_ip_bound_after_launch(self, mock_bind):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(
            cli=cli, reserved_ip_id=FAKE_PUBLIC_IP,
            on_event=lambda event, msg: events.append(event))
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        mock_bind.assert_called_once_with(
            cli, FAKE_COMPARTMENT, FAKE_INSTANCE_A,
            reserved_ip_id=FAKE_PUBLIC_IP, display_name=None)
        self.assertIn("reserved_ip_bound", events)

    @patch("oci.grabber.bind_reserved_ip", return_value=FAKE_RESERVED_IP)
    def test_reserved_ip_create_passes_display_name(self, mock_bind):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli, reserved_ip_create=True)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        mock_bind.assert_called_once_with(
            cli, FAKE_COMPARTMENT, FAKE_INSTANCE_A,
            reserved_ip_id=None, display_name="test-instance-ip")

    @patch("oci.grabber.bind_reserved_ip",
           side_effect=ValueError("保留 IP 203.0.113.10 已被绑定到其他实例"))
    def test_bind_failure_fails_grab_without_fallback(self, mock_bind):
        # Bind failure fails the task outright with a clear reason —
        # never silently fall back to an ephemeral IP.
        # 绑定失败任务直接报错写明原因，绝不静默回落到临时 IP。
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        events = []
        grabber = _make_grabber(
            cli=cli, reserved_ip_id=FAKE_PUBLIC_IP,
            on_event=lambda event, msg: events.append(event))
        with self.assertRaises(RuntimeError) as ctx:
            grabber.run()
        self.assertIn("保留 IP 绑定失败", str(ctx.exception))
        self.assertIn("已被绑定到其他实例", str(ctx.exception))
        self.assertIn("reserved_ip_bind_failed", events)

    @patch("oci.grabber.bind_reserved_ip", return_value=FAKE_RESERVED_IP)
    def test_ephemeral_does_not_bind(self, mock_bind):
        cli = _mock_launch_cli(launch_results=[FAKE_INSTANCE_A])
        grabber = _make_grabber(cli=cli)
        result = grabber.run()
        self.assertEqual(result.instance_id, FAKE_INSTANCE_A)
        mock_bind.assert_not_called()


if __name__ == "__main__":
    unittest.main()
