#!/usr/bin/env python3
"""web/tasks._notify_grab_success 的单元测试。

抢机成功推送的网页版分支：等 IP（wait_for_public_ip）与跟进线程
（start_ip_followup），与机器人端 _notify_boot_success 同逻辑。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.grabber import GrabResult
from tgbot.instance_credentials import get_root_password
from web import tasks as web_tasks


class TestNotifyGrabSuccess(unittest.TestCase):

    def setUp(self):
        # Redirect the instance credential store to a temp file: the
        # notify path saves the root password on success, and tests must
        # not write it to the real data directory. 凭据库指到临时文件：
        # 通知成功后会保存 root 密码，测试不能写真实数据目录。
        self._cred_tmp = tempfile.TemporaryDirectory()
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._cred_tmp.name,
                         "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self.addCleanup(self._cred_tmp.cleanup)
        self.params = {"display_name": "AMD_2026-11-25",
                       "shape": "VM.Standard.E2.1.Micro",
                       "ocpus": 1, "memory_gb": 1,
                       "boot_volume_size_gbs": 47,
                       "ssh_keys_file": "/root/keys.pub"}
        self.notify = {"token": "T", "chat_id": 654321,
                       "profile_label": "圣何塞", "region_label": "圣何塞",
                       "root_password": "pw123",
                       "region_code": "us-sanjose-1"}
        self.result = GrabResult(instance_id="ocid1.instance.oc1..aaa1",
                                 releases=0, attempts=1, elapsed_seconds=3.0)
        self.registry = MagicMock()

    def test_ip_found_no_followup(self):
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value="203.0.113.10") as wait_ip, \
                patch.object(web_tasks, "start_ip_followup") as followup, \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn:
            web_tasks._notify_grab_success(self.registry, "t1", MagicMock(),
                                           self.params, self.result,
                                           self.notify)
        wait_ip.assert_called_once()
        self.assertEqual(wait_ip.call_args[0][1],
                         "ocid1.instance.oc1..aaa1")
        followup.assert_not_called()
        instances = notify_fn.call_args[0][8]
        self.assertEqual(instances[0]["public_ip"], "203.0.113.10")
        # The root password is saved per instance for later SSH / DD
        # logins. 开机成功后 root 密码按实例存好，供之后 SSH / DD 登录。
        self.assertEqual(
            get_root_password("ocid1.instance.oc1..aaa1"), "pw123")

    def test_ip_missing_starts_followup(self):
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value=None), \
                patch.object(web_tasks, "start_ip_followup") as followup, \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn:
            web_tasks._notify_grab_success(self.registry, "t1", MagicMock(),
                                           self.params, self.result,
                                           self.notify)
        instances = notify_fn.call_args[0][8]
        self.assertIsNone(instances[0]["public_ip"])
        followup.assert_called_once()
        args = followup.call_args[0]
        self.assertEqual(args[1], "AMD_2026-11-25")
        self.assertEqual(args[2], "T")
        self.assertEqual(args[3], 654321)

    def test_both_channels_unconfigured_logs_skip_not_failure(self):
        # 两通道都未配：不报“部分失败”，任务日志只留一行跳过摘要。
        from tgbot import notify as notify_mod
        notify = dict(self.notify, token=None, chat_id=None)
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(notify_mod, "send_telegram_message",
                             return_value=(False,
                                           "Telegram token 或 chat_id 未配置")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            web_tasks._notify_grab_success(self.registry, "t1", MagicMock(),
                                           self.params, self.result, notify)
        logs = [c.args[1] for c in self.registry.append_log.call_args_list]
        self.assertFalse(any("部分失败" in line for line in logs))
        self.assertTrue(any("Telegram 未配置，已跳过" in line
                            and "Bark 未配置，已跳过" in line
                            for line in logs))

    def test_telegram_configured_bark_unconfigured_logs_skip(self):
        # TG 已配、只 Bark 未配：TG 照发，日志里是“Telegram 已发送，
        # Bark 未配置，已跳过”，不报“部分失败”。
        from tgbot import notify as notify_mod
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(notify_mod, "send_telegram_message",
                             return_value=(True, "")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            web_tasks._notify_grab_success(self.registry, "t1", MagicMock(),
                                           self.params, self.result,
                                           self.notify)
        logs = [c.args[1] for c in self.registry.append_log.call_args_list]
        self.assertFalse(any("部分失败" in line for line in logs))
        self.assertTrue(any("Telegram 已发送" in line
                            and "Bark 未配置，已跳过" in line
                            for line in logs))


class TestNotifyGrabFailure(unittest.TestCase):
    """抢机失败通知（v2.32.3）：任务标 failed 时双通道推送一次。

    以前只有成功才通知，web-g22/g23/g24 三次失败全静默，用户只
    能自己去面板看。失败通知与成功通知对称：TG + Bark，含任务名与
    失败原因；每个失败任务只发一次（不在每次抢机尝试时发）。
    """

    def setUp(self):
        self._cred_tmp = tempfile.TemporaryDirectory()
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._cred_tmp.name,
                         "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self.addCleanup(self._cred_tmp.cleanup)
        self.params = {"display_name": "AMD_2026-12-03",
                       "shape": "VM.Standard.E2.1.Micro",
                       "availability_domain": "amiO:US-SANJOSE-1-AD-1",
                       "image_id": "ocid1.image.oc1.us-sanjose-1.aaa",
                       "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.aaa",
                       "ocpus": 1, "memory_gb": 1,
                       "target_cpu": "7J13",
                       "ssh_keys_file": "/tmp/user_keys.pub"}
        self.notify = {"token": "T", "chat_id": 654321,
                       "profile_label": "圣何塞", "region_label": "圣何塞",
                       "region_code": "us-sanjose-1"}
        self.registry = MagicMock()
        self.registry.tasks_file = None
        self.stop_event = MagicMock()
        self.stop_event.is_set.return_value = False
        self.registry.stop_event.return_value = self.stop_event

    def _combined_keys(self, guard_included=True):
        from tgbot.cpu_policy import BootKeys
        cm = MagicMock()
        cm.return_value.__enter__.return_value = BootKeys(
            path="/tmp/combined.pub", guard_included=guard_included)
        return cm

    def _run_failing(self, error, notify=None):
        """Grabber.run() 抛错，跑完 _run_grabber，返回 notify_dual mock。"""
        fake = MagicMock()
        fake.run.side_effect = error
        with patch.object(web_tasks, "Grabber",
                          return_value=fake), \
                patch.object(web_tasks, "combined_boot_keys",
                             self._combined_keys(True)), \
                patch.object(web_tasks, "get_allowed_cpu_models",
                             return_value=["7J13"]), \
                patch.object(web_tasks, "make_cpu_check_hook",
                             return_value=MagicMock()), \
                patch.object(web_tasks, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as mock_dual:
            web_tasks._run_grabber(self.registry, "t1", MagicMock(),
                                   "comp", self.params,
                                   notify=notify)
        return mock_dual

    def test_failed_grab_notifies_once_with_label_and_reason(self):
        # ResourceNotFound 式失败（web-g22/23/24 的报错）：任务标 failed，
        # 双通道通知发一次，标题与正文含任务名与失败原因。
        reason = ("oci compute instance launch... 失败：资源不存在。")
        mock_dual = self._run_failing(RuntimeError(reason),
                                      notify=self.notify)
        self.registry.set_status.assert_any_call("t1", "failed")
        mock_dual.assert_called_once()
        args = mock_dual.call_args[0]
        self.assertEqual(args[0], "T")
        self.assertEqual(args[1], 654321)
        self.assertEqual(args[2], "❌ 抢机失败")
        self.assertIn("AMD_2026-12-03", args[3])
        self.assertIn("资源不存在", args[3])
        logs = [c.args[1] for c in self.registry.append_log.call_args_list]
        self.assertTrue(any("通知：Telegram 已发送，Bark 已发送" in line
                            for line in logs))

    def test_failed_grab_without_notify_sends_nothing(self):
        # notify 为空（抢机计划等内部触发）：不通知，与成功通知一致。
        mock_dual = self._run_failing(RuntimeError("boom"), notify=None)
        mock_dual.assert_not_called()
        self.registry.set_status.assert_any_call("t1", "failed")

    def test_quota_failure_notifies_with_quota_reason(self):
        # 配额不足失败：同样通知一次，原因写明配额不足。
        from oci.client import QuotaExceededError
        mock_dual = self._run_failing(
            QuotaExceededError("LimitExceeded"), notify=self.notify)
        self.registry.set_status.assert_any_call("t1", "failed")
        mock_dual.assert_called_once()
        body = mock_dual.call_args[0][3]
        self.assertIn("配额不足", body)

    def test_notify_failure_does_not_break_task(self):
        # 通知本身抛错：只记日志，任务仍标 failed，不崩线程。
        fake = MagicMock()
        fake.run.side_effect = RuntimeError("boom")
        with patch.object(web_tasks, "Grabber",
                          return_value=fake), \
                patch.object(web_tasks, "combined_boot_keys",
                             self._combined_keys(True)), \
                patch.object(web_tasks, "get_allowed_cpu_models",
                             return_value=["7J13"]), \
                patch.object(web_tasks, "make_cpu_check_hook",
                             return_value=MagicMock()), \
                patch.object(web_tasks, "notify_dual",
                             side_effect=RuntimeError("tg down")):
            web_tasks._run_grabber(self.registry, "t1", MagicMock(),
                                   "comp", self.params,
                                   notify=self.notify)
        self.registry.set_status.assert_any_call("t1", "failed")
        logs = [c.args[1] for c in self.registry.append_log.call_args_list]
        self.assertTrue(any("抢机失败通知失败" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
