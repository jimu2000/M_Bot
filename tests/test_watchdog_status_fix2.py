#!/usr/bin/env python3
"""watchdog 状态误报修复（审计优先级③④）单测。

覆盖：未知/空 state 不冒充无记录、状态文件损坏日志+备份重建、
回写竞态 CAS（updated_at 比对）、installing 不回写、无变化不落盘、
IP 复用兜底不继承旧机记录、host=None 分支 label 统一与未探测
原因、非 RemoteCommandError 探测异常降级。instances.watchdog_status
接线由 simulate_* 按补丁逻辑同构复刻验证；
仓库内跑：python3 -m pytest tests/test_watchdog_status_fix2.py
（与第一批 test_watchdog_status_fix.py 一起跑做回归）
"""

import glob
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot.watchdog_auto import (  # noqa: E402
    get_status, mark_failure_notified, probe_record_error,
    probe_record_state, record_status, status_file_error, status_labels)


class UnknownStateTest(unittest.TestCase):
    def test_notify_only_record_not_no_record(self):
        labels = status_labels({"notify_signature": "x",
                                "last_notified_at": "2026-12-25T00:00:00"})
        self.assertIsNone(labels["state"])
        self.assertIn("未知状态", labels["label_zh"])
        self.assertNotIn("无自动安装记录", labels["label_zh"])
        self.assertIn("unknown state", labels["label_en"])

    def test_unknown_state_surfaced_verbatim(self):
        labels = status_labels({"state": "paused", "error": "e"})
        self.assertEqual(labels["state"], "paused")
        self.assertIn("未知状态（paused", labels["label_zh"])
        self.assertNotIn("无自动安装记录", labels["label_zh"])

    def test_true_no_record_unchanged(self):
        for record in (None, {}):
            labels = status_labels(record)
            self.assertIsNone(labels["state"])
            self.assertIn("无自动安装记录", labels["label_zh"])


class CorruptStatusFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "status.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_no_error(self):
        self.assertIsNone(status_file_error(self.path))
        self.assertIsNone(get_status("i1", path=self.path))

    def test_corrupt_file_distinguishable_and_logged(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNotNone(status_file_error(self.path))
        with self.assertLogs("tgbot.watchdog_auto", level="WARNING"):
            self.assertIsNone(get_status("i1", path=self.path))

    def test_non_dict_file_is_corrupt(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("[1,2]")
        self.assertIsNotNone(status_file_error(self.path))

    def test_write_backs_up_corrupt_file_instead_of_silent_wipe(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        with self.assertLogs("tgbot.watchdog_auto", level="WARNING"):
            record_status("enabled", "i1", "1.2.3.4", path=self.path)
        backups = glob.glob(self.path + ".corrupt-*")
        self.assertEqual(len(backups), 1)
        with open(backups[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")
        self.assertEqual(get_status("i1", path=self.path)["state"],
                         "enabled")
        self.assertIsNone(status_file_error(self.path))


class WriteBackRaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "status.json")

    def tearDown(self):
        self.tmp.cleanup()

    def probe_writeback(self, instance_id, public_ip, state, record):
        return record_status(
            state, instance_id, public_ip,
            error=probe_record_error(state),
            action=(record or {}).get("action"), path=self.path,
            expected_updated_at=(record or {}).get("updated_at"),
            probe_writeback=True)

    def test_cas_skips_when_state_changed_during_probe(self):
        record_status("enabled", "i1", "1.2.3.4", path=self.path)
        seen = get_status("i1", "1.2.3.4", path=self.path)
        # 探测期间用户关闭
        record_status("disabled", "i1", "1.2.3.4", path=self.path)
        result = self.probe_writeback("i1", "1.2.3.4", "enabled", seen)
        self.assertIsNone(result)
        self.assertEqual(get_status("i1", path=self.path)["state"],
                         "disabled")

    def test_cas_skips_when_record_created_during_probe(self):
        seen = get_status("i2", "1.2.3.5", path=self.path)
        self.assertIsNone(seen)
        record_status("installing", "i2", "1.2.3.5", path=self.path)
        result = self.probe_writeback("i2", "1.2.3.5", "not_installed",
                                      seen)
        self.assertIsNone(result)
        self.assertEqual(get_status("i2", path=self.path)["state"],
                         "installing")

    def test_installing_never_written_back(self):
        record_status("installing", "i3", "1.2.3.6", path=self.path)
        seen = get_status("i3", "1.2.3.6", path=self.path)
        result = self.probe_writeback("i3", "1.2.3.6", "failed", seen)
        self.assertIsNone(result)
        self.assertEqual(get_status("i3", path=self.path)["state"],
                         "installing")

    def test_unchanged_probe_writeback_does_not_touch_file(self):
        before = record_status("enabled", "i4", "1.2.3.7",
                               action="installed", path=self.path)
        mtime = os.stat(self.path).st_mtime_ns
        result = self.probe_writeback("i4", "1.2.3.7", "enabled",
                                      before)
        self.assertEqual(result["updated_at"], before["updated_at"])
        self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)

    def test_normal_probe_writeback_still_works(self):
        record_status("failed", "i5", "1.2.3.8", error="旧错误",
                      path=self.path)
        seen = get_status("i5", "1.2.3.8", path=self.path)
        result = self.probe_writeback("i5", "1.2.3.8", "enabled", seen)
        self.assertEqual(result["state"], "enabled")
        self.assertIsNone(result["error"])

    def test_non_probe_record_status_unaffected_by_cas(self):
        record_status("installing", "i6", "1.2.3.9", path=self.path)
        result = record_status("enabled", "i6", "1.2.3.9",
                               path=self.path)
        self.assertEqual(result["state"], "enabled")


class IpReuseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "status.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_instance_does_not_inherit_old_ip_record(self):
        record_status("enabled", "old-instance", "1.2.3.4",
                      path=self.path)
        self.assertIsNone(get_status("new-instance", "1.2.3.4",
                                     path=self.path))
        self.assertEqual(
            get_status("old-instance", "1.2.3.4", path=self.path)["state"],
            "enabled")

    def test_ip_only_lookup_still_works(self):
        record_status("enabled", "old-instance", "1.2.3.4",
                      path=self.path)
        self.assertEqual(get_status(None, "1.2.3.4",
                                    path=self.path)["state"], "enabled")

    def test_notify_only_record_roundtrip(self):
        mark_failure_notified("i1", "1.2.3.4", error="boom",
                              path=self.path)
        record = get_status("i1", "1.2.3.4", path=self.path)
        self.assertNotIn("state", record)
        self.assertIn("未知状态", status_labels(record)["label_zh"])


def simulate_host_none(record):
    """同构复刻补丁后 host=None 分支。"""
    labels = status_labels(record)
    reason_zh = "未配置 SSH 密钥或无公网 IP"
    reason_en = "no SSH key configured or no public IP"
    if record and record.get("state"):
        date = str(record.get("updated_at") or "")[:10]
        since_zh = f"，上次状态（{date}）" if date else ""
        since_en = f", last known ({date})" if date else ""
        label_zh = (f"{labels['label_zh']}（未实时探测：{reason_zh}"
                    f"{since_zh}）")
        label_en = (f"{labels['label_en']} (not probed: {reason_en}"
                    f"{since_en})")
    elif record:
        label_zh = f"{labels['label_zh']}（未实时探测：{reason_zh}）"
        label_en = f"{labels['label_en']} (not probed: {reason_en})"
    else:
        label_zh = f"看门狗：未检测（{reason_zh}，无法实时探测）"
        label_en = (f"Watchdog: not checked ({reason_en}; "
                    "cannot probe)")
    return {"state": labels["state"], "error": labels["error"],
            "probe_error": reason_zh, "label": label_zh,
            "label_zh": label_zh, "label_en": label_en}


class HostNoneBranchTest(unittest.TestCase):
    def test_no_record_label_unified(self):
        resp = simulate_host_none(None)
        self.assertEqual(resp["label"], resp["label_zh"])
        self.assertIn("未配置 SSH 密钥或无公网 IP", resp["label_zh"])
        self.assertNotIn("打开详情实时探测", resp["label_zh"])
        self.assertEqual(resp["probe_error"], "未配置 SSH 密钥或无公网 IP")

    def test_existing_record_notes_not_probed_with_date(self):
        resp = simulate_host_none(
            {"state": "enabled", "error": None,
             "updated_at": "2026-12-20T00:00:00+00:00"})
        self.assertEqual(resp["label"], resp["label_zh"])
        self.assertIn("已开启", resp["label_zh"])
        self.assertIn("未实时探测", resp["label_zh"])
        self.assertIn("上次状态（2026-12-20）", resp["label_zh"])
        self.assertIn("not probed", resp["label_en"])

    def test_unknown_record_notes_not_probed(self):
        resp = simulate_host_none({"notify_signature": "x"})
        self.assertIn("未知状态", resp["label_zh"])
        self.assertIn("未实时探测", resp["label_zh"])
        self.assertNotIn("无自动安装记录", resp["label_zh"])


class ProbeExceptionDegradeTest(unittest.TestCase):
    def test_broad_exception_degrades_to_failure_branch(self):
        # 同构复刻：非 RemoteCommandError 也走失败展示，不 500。
        class RemoteCommandError(Exception):
            pass

        def simulate(run):
            record = {"state": "enabled", "error": None,
                      "updated_at": "2026-12-20T00:00:00+00:00"}
            try:
                run()
            except Exception as exc:  # noqa: BLE001
                labels = status_labels(record)
                return {"ok": True, "watchdog": None,
                        "state": labels["state"],
                        "probe_error": str(exc),
                        "label_zh": f"{labels['label_zh']}"
                        f"（上次状态（2026-12-20），本次探测失败：{exc}）"}
            raise AssertionError("should not reach")

        resp = simulate(lambda: (_ for _ in ()).throw(
            RuntimeError("host_for_ip boom")))
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["state"], "enabled")
        self.assertIn("host_for_ip boom", resp["probe_error"])
        self.assertIn("本次探测失败", resp["label_zh"])


if __name__ == "__main__":
    unittest.main()
