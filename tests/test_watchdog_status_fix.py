#!/usr/bin/env python3
"""watchdog 状态误报修复（审计优先级①②）单测。

覆盖：探针输出校验门、not_installed/tampered/tripped/limited 映射、
回写后 labels 重算与卡片一致、探测失败 last_probe_error 回写与
卡片后缀、成功回写清失败标记。instances.watchdog_status 的接线
（校验不过抛 RemoteCommandError 走失败分支、回写后用新记录算
labels）由下面 simulate_detail_probe 按补丁逻辑同构复刻验证；
仓库内跑：python3 -m pytest tests/test_watchdog_status_fix.py
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot.watchdog_auto import (  # noqa: E402
    get_status, probe_output_valid, probe_record_error, probe_record_state,
    record_probe_failure, record_status, status_labels)


def probe(**kw):
    base = {"installed": True, "enabled": True, "disabled": False,
            "tampered": False, "tripped": False, "limited": False,
            "mode": 0, "degraded": False}
    base.update(kw)
    return base


class ProbeOutputValidTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(probe_output_valid(0, "SCRIPT=1\nCRON=1\n"))
        self.assertTrue(probe_output_valid(0, "SCRIPT=0\n"))

    def test_empty_or_garbage_invalid(self):
        self.assertFalse(probe_output_valid(0, ""))
        self.assertFalse(probe_output_valid(0, None))
        self.assertFalse(probe_output_valid(0, "bash: xxx: not found\n"))

    def test_nonzero_exit_invalid_even_with_marker(self):
        self.assertFalse(probe_output_valid(1, "SCRIPT=1\n"))
        self.assertFalse(probe_output_valid(None, "SCRIPT=1\n"))


class ProbeRecordStateTest(unittest.TestCase):
    def test_not_installed_not_failed(self):
        self.assertEqual(probe_record_state(
            probe(installed=False, enabled=False)), "not_installed")

    def test_tampered_never_enabled(self):
        self.assertEqual(probe_record_state(probe(tampered=True)),
                         "tampered")

    def test_tripped_never_enabled(self):
        self.assertEqual(probe_record_state(probe(tripped=True)), "tripped")

    def test_limited_never_enabled(self):
        self.assertEqual(probe_record_state(probe(limited=True)), "limited")

    def test_disabled_enabled_failed(self):
        self.assertEqual(probe_record_state(
            probe(disabled=True, enabled=False)), "disabled")
        self.assertEqual(probe_record_state(probe()), "enabled")
        self.assertEqual(probe_record_state(probe(enabled=False)),
                         "failed")

    def test_priority_tampered_over_not_installed(self):
        self.assertEqual(probe_record_state(
            probe(installed=False, enabled=False, tampered=True)),
            "tampered")

    def test_record_error(self):
        self.assertIsNone(probe_record_error("enabled"))
        self.assertIsNone(probe_record_error("not_installed"))
        self.assertIn("篡改", probe_record_error("tampered"))
        self.assertIn("熔断", probe_record_error("tripped"))


class StatusLabelsTest(unittest.TestCase):
    def test_card_labels_new_states(self):
        for state, zh in [("not_installed", "未安装"),
                          ("tampered", "篡改"),
                          ("tripped", "熔断"),
                          ("limited", "限速")]:
            labels = status_labels({"state": state, "error": "e"})
            self.assertEqual(labels["state"], state)
            self.assertIn(zh, labels["label_zh"])
            self.assertTrue(labels["label_en"].startswith("Watchdog:"))

    def test_detail_state_from_probe_not_old_record(self):
        # 无记录 + 探针 disabled：详情 state=disabled（旧版为 None）
        labels = status_labels(None, probe(disabled=True, enabled=False))
        self.assertEqual(labels["state"], "disabled")
        # 无记录 + 未安装：详情 not_installed，标签未安装
        labels = status_labels(
            None, probe(installed=False, enabled=False))
        self.assertEqual(labels["state"], "not_installed")
        self.assertIn("未安装", labels["label_zh"])
        # 旧 failed + 探针 enabled：error 不再是旧错误
        labels = status_labels({"state": "failed", "error": "旧错误"},
                               probe())
        self.assertEqual(labels["state"], "enabled")
        self.assertIsNone(labels["error"])

    def test_card_probe_failure_suffix(self):
        record = {"state": "enabled", "error": None,
                  "last_probe_error": "SSH 超时",
                  "last_probe_at": "2026-12-25T01:00:00+00:00"}
        labels = status_labels(record)
        self.assertIn("最近探测失败：2026-12-25", labels["label_zh"])
        self.assertIn("last probe failed: 2026-12-25",
                      labels["label_en"])


class RecordWriteBackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "status.json")

    def tearDown(self):
        self.tmp.cleanup()

    def simulate_detail_probe(self, instance_id, public_ip, code, out,
                              status):
        """同构复刻补丁后 watchdog_status 的校验+回写+重算 labels。"""
        record = get_status(instance_id, public_ip, path=self.path)
        if not probe_output_valid(code, out):
            record_probe_failure(instance_id, public_ip,
                                 error=f"探针输出无效（退出码 {code}）",
                                 path=self.path)
            return None  # 走失败分支，不回写 state
        state = probe_record_state(status)
        new_record = record_status(
            state, instance_id, public_ip,
            error=probe_record_error(state),
            action=(record or {}).get("action"), path=self.path)
        return status_labels(new_record, status)

    def test_invalid_probe_does_not_overwrite_enabled(self):
        record_status("enabled", "i1", "1.2.3.4", action="installed",
                      path=self.path)
        result = self.simulate_detail_probe("i1", "1.2.3.4", 0, "",
                                            probe(installed=False,
                                                  enabled=False))
        self.assertIsNone(result)
        record = get_status("i1", "1.2.3.4", path=self.path)
        self.assertEqual(record["state"], "enabled")
        self.assertIn("探针输出无效", record["last_probe_error"])
        self.assertTrue(record["last_probe_at"])
        # 卡片带最近探测失败后缀
        self.assertIn("最近探测失败",
                      status_labels(record)["label_zh"])

    def test_not_installed_writeback_and_card_detail_agree(self):
        labels = self.simulate_detail_probe(
            "i2", "1.2.3.5", 0, "SCRIPT=0\n",
            probe(installed=False, enabled=False))
        self.assertEqual(labels["state"], "not_installed")
        card = status_labels(get_status("i2", "1.2.3.5", path=self.path))
        self.assertEqual(card["state"], "not_installed")
        self.assertIn("未安装", card["label_zh"])
        self.assertNotIn("自动安装失败", card["label_zh"])

    def test_tampered_writeback_not_enabled(self):
        record_status("enabled", "i3", "1.2.3.6", path=self.path)
        labels = self.simulate_detail_probe(
            "i3", "1.2.3.6", 0, "SCRIPT=1\nCRON=1\n",
            probe(tampered=True))
        self.assertEqual(labels["state"], "tampered")
        card = status_labels(get_status("i3", "1.2.3.6", path=self.path))
        self.assertEqual(card["state"], "tampered")
        self.assertIn("篡改", card["label_zh"])

    def test_probe_failure_keeps_state_and_updated_at(self):
        before = record_status("enabled", "i4", "1.2.3.7",
                               path=self.path)
        after = record_probe_failure("i4", "1.2.3.7", error="SSH 超时",
                                     path=self.path)
        self.assertEqual(after["state"], "enabled")
        self.assertEqual(after["updated_at"], before["updated_at"])
        self.assertEqual(after["last_probe_error"], "SSH 超时")

    def test_probe_failure_no_record_creates_nothing(self):
        self.assertIsNone(record_probe_failure(
            "nope", "9.9.9.9", error="x", path=self.path))
        self.assertIsNone(get_status("nope", "9.9.9.9", path=self.path))

    def test_success_writeback_clears_probe_failure_and_keeps_action(self):
        record_status("enabled", "i5", "1.2.3.8", action="installed",
                      path=self.path)
        record_probe_failure("i5", "1.2.3.8", error="SSH 超时",
                             path=self.path)
        self.simulate_detail_probe("i5", "1.2.3.8", 0, "SCRIPT=1\n",
                                   probe())
        record = get_status("i5", "1.2.3.8", path=self.path)
        self.assertIsNone(record["last_probe_error"])
        self.assertEqual(record["action"], "installed")


if __name__ == "__main__":
    unittest.main()
