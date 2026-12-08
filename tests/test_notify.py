#!/usr/bin/env python3
"""双通道通知（tgbot/notify.py）与抢机成功推送的单元测试。

Telegram/Bark 的 HTTP 层全部 mock；抢机线程的通知分支用
mock Grabber + mock 通知函数验证，不真抢机。
"""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tgbot import notify as notify_mod
import tgbot.handlers_extra as he
from tgbot.cpu_policy import BootKeys
from tgbot.instance_credentials import get_root_password
from tgbot.services import TaskRegistry
from oci.grabber import GrabResult


class TestSendTelegramMessage(unittest.TestCase):

    def setUp(self):
        # Real-send tests: allow the chat ids used below (the notify
        # entry points refuse chat ids outside ALLOWED_USER_IDS).
        self._allow = patch.object(notify_mod, "ALLOWED_USER_IDS",
                                   {654321, 1})
        self._allow.start()
        self.addCleanup(self._allow.stop)

    def _ok_response(self):
        resp = MagicMock()
        resp.read.return_value = b'{"ok": true, "result": {}}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_success(self):
        captured = {}
        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["data"] = json.loads(req.data.decode("utf-8"))
            return self._ok_response()
        with patch.object(notify_mod.urllib.request, "urlopen",
                          side_effect=fake_urlopen):
            ok, err = notify_mod.send_telegram_message(
                "TOKEN123", 654321, "hello")
        self.assertTrue(ok, err)
        self.assertEqual(
            captured["url"],
            "https://api.telegram.org/botTOKEN123/sendMessage")
        self.assertEqual(captured["data"]["chat_id"], 654321)
        self.assertEqual(captured["data"]["text"], "hello")

    def test_missing_token_or_chat(self):
        ok, err = notify_mod.send_telegram_message("", 1, "x")
        self.assertFalse(ok)
        ok, err = notify_mod.send_telegram_message("T", None, "x")
        self.assertFalse(ok)

    def test_api_not_ok_returns_error(self):
        resp = MagicMock()
        resp.read.return_value = (
            b'{"ok": false, "description": "chat not found"}')
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        with patch.object(notify_mod.urllib.request, "urlopen",
                          return_value=resp):
            ok, err = notify_mod.send_telegram_message("T", 1, "x")
        self.assertFalse(ok)
        self.assertIn("chat not found", err)


class TestFmtBootSuccess(unittest.TestCase):

    def test_single_instance_with_password(self):
        text = notify_mod.fmt_boot_success(
            "新加坡", "首尔", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_2026-11-24", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.9}],
            root_password="pw123", region_code="ap-seoul-1",
            ssh_key_set=True, ssh_port=16789, dd=False)
        self.assertIn("🎉 恭喜，开机成功！", text)
        self.assertIn("账号：新加坡", text)
        self.assertIn("cpu类型：ARM", text)
        self.assertIn("cpu数量：1 核", text)
        self.assertIn("内存大小：6 GB", text)
        self.assertIn("硬盘选择：47 GB", text)
        # v2.40.0（用户 2026-12-07 明确要求，推翻 2026-11-29 审计 S2）：
        # 通知里直接带 root 密码明文与 SSH 端口，方便收到通知直接登录。
        self.assertIn("root密码：pw123", text)
        self.assertIn("SSH端口：16789", text)
        # 没选 DD：通知写“可以正常登录了”。
        self.assertIn("可以正常登录了", text)
        self.assertNotIn("正在 DD", text)
        self.assertIn("公钥：已设置", text)
        self.assertIn("开机数量：第 1/1 个", text)
        self.assertIn("实例：ARM_2026-11-24", text)
        self.assertIn("抢机次数：1 次", text)
        self.assertIn("花费时间：4 秒", text)
        self.assertIn("开机地区：ap-seoul-1（首尔）", text)
        self.assertIn("ip：203.0.113.10", text)
        self.assertIn("注意📢：root密码已在上面给出并已保存到凭据库；"
                      "登录后请立即修改密码", text)

    def test_no_password_no_line(self):
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-11-24", "public_ip": None,
              "attempts": 3, "elapsed_seconds": 120.5}],
            root_password=None)
        self.assertIn("cpu类型：AMD", text)
        self.assertNotIn("root密码", text)
        self.assertNotIn("注意📢", text)
        self.assertIn("公钥：未设置", text)
        self.assertIn("获取中", text)

    def test_default_disk_and_region_fallback(self):
        # An unspecified disk shows "默认"; without a region code, only the display name is shown. 硬盘不指定显示“默认”；没有区域代码时只显示中文名。
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.A1.Flex", 1, 6, None,
            [{"name": "ARM_2026-11-24", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 6.2}])
        self.assertIn("硬盘选择：默认", text)
        self.assertIn("开机地区：新加坡", text)

    def test_batch_lists_each(self):
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_2026-11-24-1", "public_ip": "1.2.3.4",
              "attempts": 1, "elapsed_seconds": 5.0},
             {"name": "ARM_2026-11-24-2", "public_ip": "1.2.3.5",
              "attempts": 2, "elapsed_seconds": 40.0}],
            region_code="ap-singapore-1")
        self.assertIn("第 1/2 个：ARM_2026-11-24-1", text)
        self.assertIn("第 2/2 个：ARM_2026-11-24-2", text)
        self.assertIn("ip：1.2.3.4", text)
        self.assertIn("ip：1.2.3.5", text)
        self.assertIn("开机地区：ap-singapore-1（新加坡）", text)

    def test_cpu_unverified_adds_warning(self):
        text = notify_mod.fmt_boot_success(
            "圣何塞", "圣何塞", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-11-25", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.0}],
            cpu_unverified=True)
        self.assertIn("⚠️ CPU 未验明，请人工核对", text)

    def test_cpu_verified_no_warning(self):
        text = notify_mod.fmt_boot_success(
            "圣何塞", "圣何塞", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-11-25", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertNotIn("CPU 未验明", text)

    def test_cpu_model_shown_when_known(self):
        # 拿到实测型号时 cpu 类型行显示具体型号，不只是 AMD/ARM。
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-11-25", "public_ip": "203.0.113.10",
              "attempts": 379, "elapsed_seconds": 120.0}],
            cpu_model="AMD EPYC 7J13")
        self.assertIn("cpu类型：AMD EPYC 7J13", text)
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_2026-11-25", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.0}],
            cpu_model="Ampere Altra")
        self.assertIn("cpu类型：Ampere Altra", text)

    def test_cpu_model_falls_back_when_unknown(self):
        # 没拿到型号时回落到形状的 AMD/ARM。
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-11-25", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.0}],
            cpu_model=None)
        self.assertIn("cpu类型：AMD", text)


class TestNotifyBootSuccess(unittest.TestCase):

    def test_both_channels(self):
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")) as bark:
            result = notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": "1.2.3.4",
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], [])
        self.assertIn("开机成功", tg.call_args[0][2])
        self.assertEqual(bark.call_args[0][0], "🎉 恭喜，开机成功！")

    def test_both_channels_show_cpu_model(self):
        # TG 与 Bark 用同一份文本，cpu 类型行都显示具体型号。
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")) as bark:
            result = notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-25", "public_ip": "1.2.3.4",
                  "attempts": 379, "elapsed_seconds": 120.0}],
                cpu_model="AMD EPYC 7J13")
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertIn("cpu类型：AMD EPYC 7J13", tg.call_args[0][2])
        self.assertIn("cpu类型：AMD EPYC 7J13", bark.call_args[0][1])
        self.assertEqual(tg.call_args[0][2], bark.call_args[0][1])

    def test_bark_disabled_is_not_an_error(self):
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            result = notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": None,
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertTrue(result["telegram"])
        self.assertFalse(result["bark"])
        self.assertEqual(result["errors"], [])

    def test_telegram_unconfigured_is_not_an_error(self):
        # TG 未配（token/chat_id 缺失）只跳过 TG，Bark 照发，不记错误。
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(False,
                                        "Telegram token 或 chat_id 未配置")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")):
            result = notify_mod.notify_boot_success(
                None, None, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": None,
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertFalse(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], [])

    def test_both_unconfigured_is_silent(self):
        # 两通道都未配：静默跳过，不记错误、不抛异常。
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(False,
                                        "Telegram token 或 chat_id 未配置")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            result = notify_mod.notify_boot_success(
                None, None, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": None,
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertFalse(result["telegram"])
        self.assertFalse(result["bark"])
        self.assertEqual(result["errors"], [])

    def test_telegram_real_failure_is_an_error(self):
        # TG 真实发送失败（如 chat 不存在）仍记进 errors。
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(False, "chat not found")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")):
            result = notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": None,
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertFalse(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], ["Telegram：chat not found"])

    def test_never_raises(self):
        with patch.object(notify_mod, "send_telegram_message",
                          side_effect=RuntimeError("boom")), \
                patch.object(notify_mod, "send_bark",
                             side_effect=RuntimeError("boom")):
            result = notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.E2.1.Micro",
                1, 1, 47,
                [{"name": "AMD_2026-11-24", "public_ip": None,
                  "attempts": 1, "elapsed_seconds": 3.0}])
        self.assertFalse(result["telegram"])
        self.assertFalse(result["bark"])
        self.assertEqual(len(result["errors"]), 2)


class TestGrabberThreadNotify(unittest.TestCase):
    """_run_grabber_thread 的通知分支：成功后调通知，失败不调。"""

    def setUp(self):
        # Redirect the instance credential store to a temp file: the
        # thread saves the root password on success, and tests must not
        # write it to the real data directory. 凭据库指到临时文件：
        # 线程成功后会保存 root 密码，测试不能写真实数据目录。
        self._cred_tmp = tempfile.TemporaryDirectory()
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._cred_tmp.name,
                         "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self.addCleanup(self._cred_tmp.cleanup)
        self.tasks = TaskRegistry()
        self._tasks = patch.object(he, "TASKS", self.tasks)
        self._tasks.start()
        self.addCleanup(self._tasks.stop)
        self.preset = {
            "display_name": "ARM_2026-11-24", "shape": "VM.Standard.A1.Flex",
            "availability_domain": "AD-1", "image_id": "img",
            "subnet_id": "subnet", "ocpus": 1, "memory_gb": 6,
            "count": 1,
        }
        self.notify = {"token": "T", "chat_id": 654321,
                       "profile_label": "新加坡", "region_label": "首尔",
                       "root_password": "pw123"}

    def _fake_grabber(self, result):
        grabber = MagicMock()
        grabber.run.return_value = result
        return grabber

    def test_success_notifies_with_ip(self):
        result = GrabResult(instance_id="ocid1.instance.oc1..aaa1", releases=0,
                            attempts=2, elapsed_seconds=45.0)
        task_id = self.tasks.register("grab")
        with patch.object(he, "Grabber",
                          return_value=self._fake_grabber(result)), \
                patch.object(he, "wait_for_public_ip",
                             return_value="203.0.113.10") as wait_ip, \
                patch.object(he, "start_ip_followup") as followup, \
                patch.object(he, "save_preset"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn:
            he._run_grabber_thread(task_id, MagicMock(), "comp",
                                   self.preset, notify=self.notify)
        self.assertEqual(self.tasks.get(task_id)["status"], "done")
        self.assertTrue(notify_fn.called)
        args = notify_fn.call_args
        self.assertEqual(args[0][0], "T")
        self.assertEqual(args[0][1], 654321)
        self.assertEqual(args[0][2], "新加坡")
        self.assertEqual(args[0][3], "首尔")
        self.assertEqual(args[0][4], "VM.Standard.A1.Flex")
        self.assertEqual(args[0][7], 47)
        instances = args[0][8]
        self.assertEqual(instances[0]["name"], "ARM_2026-11-24")
        self.assertEqual(instances[0]["public_ip"], "203.0.113.10")
        self.assertEqual(instances[0]["attempts"], 2)
        self.assertEqual(args[1]["root_password"], "pw123")
        wait_ip.assert_called_once()
        self.assertEqual(wait_ip.call_args[0][1],
                         "ocid1.instance.oc1..aaa1")
        followup.assert_not_called()

    def test_no_notify_arg_skips_notification(self):
        result = GrabResult(instance_id="ocid1.instance.oc1..aaa1", releases=0,
                            attempts=1, elapsed_seconds=3.0)
        task_id = self.tasks.register("grab")
        with patch.object(he, "Grabber",
                          return_value=self._fake_grabber(result)), \
                patch.object(he, "save_preset"), \
                patch.object(he, "notify_boot_success") as notify_fn:
            he._run_grabber_thread(task_id, MagicMock(), "comp",
                                   self.preset)
        self.assertFalse(notify_fn.called)

    def test_ip_wait_gives_up_starts_followup(self):
        """wait 超时返回 None 时，通知写"获取中"并起跟进线程。

        轮询重试行为本身在 test_network.TestWaitForPublicIp 里测。
        """
        result = GrabResult(instance_id="ocid1.instance.oc1..aaa1", releases=0,
                            attempts=1, elapsed_seconds=3.0)
        task_id = self.tasks.register("grab")
        with patch.object(he, "Grabber",
                          return_value=self._fake_grabber(result)), \
                patch.object(he, "wait_for_public_ip",
                             return_value=None), \
                patch.object(he, "save_preset"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn, \
                patch.object(he, "start_ip_followup") as followup:
            he._run_grabber_thread(task_id, MagicMock(), "comp",
                                   self.preset, notify=self.notify)
        instances = notify_fn.call_args[0][8]
        self.assertIsNone(instances[0]["public_ip"])
        followup.assert_called_once()
        args = followup.call_args[0]
        self.assertEqual(args[1], "ARM_2026-11-24")
        self.assertEqual(args[2], "T")
        self.assertEqual(args[3], 654321)
        # The callback passed to the follow-up thread must bind the right instance id. 传给跟进线程的回调要绑对实例 id。
        with patch.object(he, "get_public_ip",
                          return_value="203.0.113.10") as get_ip:
            self.assertEqual(args[0](), "203.0.113.10")
        get_ip.assert_called_once()
        self.assertEqual(get_ip.call_args[0][1],
                         "ocid1.instance.oc1..aaa1")


class TestBotNotifyBootSuccess(unittest.TestCase):
    """机器人端 _notify_boot_success：双通道（TG + Bark），未配置的通道静默跳过。"""

    def setUp(self):
        self._cred_tmp = tempfile.TemporaryDirectory()
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._cred_tmp.name,
                         "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self.addCleanup(self._cred_tmp.cleanup)
        self.tasks = TaskRegistry()
        self._tasks = patch.object(he, "TASKS", self.tasks)
        self._tasks.start()
        self.addCleanup(self._tasks.stop)
        self.preset = {"display_name": "AMD_2026-11-25",
                       "shape": "VM.Standard.E2.1.Micro",
                       "ocpus": 1, "memory_gb": 1, "count": 1}
        self.notify = {"token": None, "chat_id": None,
                       "profile_label": "新加坡", "region_label": "新加坡",
                       "root_password": "pw123"}

    def test_both_unconfigured_logs_skip_not_failure(self):
        # 两通道都未配：任务日志里是跳过摘要，不报“部分失败”。
        task_id = self.tasks.register("grab")
        result = GrabResult(instance_id="ocid1.instance.oc1..aaa1",
                            releases=0, attempts=1, elapsed_seconds=3.0)
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(notify_mod, "send_telegram_message",
                             return_value=(False,
                                           "Telegram token 或 chat_id 未配置")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            he._notify_boot_success(MagicMock(), self.preset, [result],
                                    self.notify, task_id=task_id)
        logs = self.tasks.get(task_id).get("logs") or []
        self.assertFalse(any("部分失败" in line for line in logs))
        self.assertTrue(any("Telegram 未配置，已跳过" in line
                            and "Bark 未配置，已跳过" in line
                            for line in logs))
        # The root password is still saved per instance for later SSH / DD logins. 密码照常按实例存好，供之后 SSH / DD 登录。
        self.assertEqual(
            get_root_password("ocid1.instance.oc1..aaa1"), "pw123")

    def test_telegram_only_unconfigured_still_sends_bark(self):
        # 只 TG 未配：Bark 照发，日志里是“Telegram 未配置，已跳过，Bark 已发送”。
        task_id = self.tasks.register("grab")
        result = GrabResult(instance_id="ocid1.instance.oc1..aaa1",
                            releases=0, attempts=1, elapsed_seconds=3.0)
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(notify_mod, "send_telegram_message",
                             return_value=(False,
                                           "Telegram token 或 chat_id 未配置")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")):
            he._notify_boot_success(MagicMock(), self.preset, [result],
                                    self.notify, task_id=task_id)
        logs = self.tasks.get(task_id).get("logs") or []
        self.assertFalse(any("部分失败" in line for line in logs))
        self.assertTrue(any("Telegram 未配置，已跳过" in line
                            and "Bark 已发送" in line
                            for line in logs))


class TestGrabberThreadCpuFilter(unittest.TestCase):
    """_run_grabber_thread 的 CPU 筛选注入：合并 keys + hook + 规则列表。"""

    def setUp(self):
        # Redirect the instance credential store to a temp file: the
        # thread saves the root password on success, and tests must not
        # write it to the real data directory. 凭据库指到临时文件：
        # 线程成功后会保存 root 密码，测试不能写真实数据目录。
        self._cred_tmp = tempfile.TemporaryDirectory()
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._cred_tmp.name,
                         "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self.addCleanup(self._cred_tmp.cleanup)
        self.tasks = TaskRegistry()
        self._tasks = patch.object(he, "TASKS", self.tasks)
        self._tasks.start()
        self.addCleanup(self._tasks.stop)
        self.preset = {
            "display_name": "AMD_2026-11-25",
            "shape": "VM.Standard.E2.1.Micro",
            "availability_domain": "AD-1", "image_id": "img",
            "subnet_id": "subnet", "ocpus": 1, "memory_gb": 1,
            "count": 1, "target_cpu": "7J13",
            "ssh_keys_file": "/tmp/user_keys.pub",
        }
        self.result = GrabResult(
            instance_id="ocid1.instance.oc1..aaa1", releases=0,
            attempts=1, elapsed_seconds=3.0)

    def _fake_grabber(self, result):
        grabber = MagicMock()
        grabber.run.return_value = result
        return grabber

    def _combined_keys(self, path, guard_included):
        cm = MagicMock()
        cm.return_value.__enter__.return_value = BootKeys(
            path=path, guard_included=guard_included)
        return cm

    def test_filter_on_injects_hook_and_combined_keys(self):
        fake = self._fake_grabber(self.result)
        hook = MagicMock()
        with patch.object(he, "Grabber",
                          return_value=fake) as mock_grabber_cls, \
                patch.object(he, "combined_boot_keys",
                             self._combined_keys("/tmp/combined.pub",
                                                 True)), \
                patch.object(he, "get_allowed_cpu_models",
                             return_value=["7J13", "7745"]), \
                patch.object(he, "make_cpu_check_hook",
                             return_value=hook) as mock_hook_fn, \
                patch.object(he, "save_preset"):
            task_id = self.tasks.register("grab")
            he._run_grabber_thread(task_id, MagicMock(), "comp", self.preset)
        self.assertEqual(self.tasks.get(task_id)["status"], "done")
        kwargs = mock_grabber_cls.call_args[1]
        self.assertEqual(kwargs["target_cpu"], ["7J13", "7745"])
        self.assertEqual(mock_grabber_cls.call_args[0][7],
                         "/tmp/combined.pub")
        self.assertIs(fake.cpu_check_hook, hook)
        mock_hook_fn.assert_called_once()

    def test_filter_on_no_guard_warns_and_runs_unfiltered(self):
        fake = self._fake_grabber(self.result)
        with patch.object(he, "Grabber",
                          return_value=fake) as mock_grabber_cls, \
                patch.object(he, "combined_boot_keys",
                             self._combined_keys("/tmp/user_keys.pub",
                                                 False)), \
                patch.object(he, "get_allowed_cpu_models",
                             return_value=["7J13", "7745"]), \
                patch.object(he, "make_cpu_check_hook") as mock_hook_fn, \
                patch.object(he, "save_preset"):
            task_id = self.tasks.register("grab")
            he._run_grabber_thread(task_id, MagicMock(), "comp", self.preset)
        kwargs = mock_grabber_cls.call_args[1]
        self.assertIsNone(kwargs["target_cpu"])
        self.assertEqual(mock_grabber_cls.call_args[0][7],
                         "/tmp/user_keys.pub")
        mock_hook_fn.assert_not_called()
        # The warning must stay in the final detail (on_event's one-line detail is overwritten by the success detail). 警告要留在最终详情里（on_event 的单行详情会被成功详情覆盖）。
        self.assertIn("未配置 guard 密钥",
                      self.tasks.get(task_id)["detail"])

    def test_filter_on_no_guard_notify_unverified(self):
        # guard 未配导致验不了 CPU：通知要带 CPU 未验明，不能静默留机。
        fake = self._fake_grabber(self.result)
        notify = {"token": "T", "chat_id": 654321,
                  "profile_label": "新加坡", "region_label": "新加坡",
                  "root_password": "pw" + "123"}
        with patch.object(he, "Grabber",
                          return_value=fake), \
                patch.object(he, "combined_boot_keys",
                             self._combined_keys("/tmp/user_keys.pub",
                                                 False)), \
                patch.object(he, "get_allowed_cpu_models",
                             return_value=["7J13"]), \
                patch.object(he, "make_cpu_check_hook") as mock_hook_fn, \
                patch.object(he, "save_preset"), \
                patch.object(he, "wait_for_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn:
            task_id = self.tasks.register("grab")
            he._run_grabber_thread(task_id, MagicMock(), "comp",
                                   self.preset, notify=notify)
        mock_hook_fn.assert_not_called()
        self.assertTrue(notify_fn.call_args[1]["cpu_unverified"])
        detail = self.tasks.get(task_id)["detail"]
        self.assertIn("未配置 guard 密钥", detail)
        self.assertIn("CPU 未验明", detail)

    def test_filter_off_no_guard_keys_no_hook(self):
        preset = dict(self.preset)
        preset["target_cpu"] = None
        fake = self._fake_grabber(self.result)
        with patch.object(he, "Grabber",
                          return_value=fake) as mock_grabber_cls, \
                patch.object(he, "combined_boot_keys",
                             self._combined_keys("/tmp/user_keys.pub",
                                                 False)) as mock_keys, \
                patch.object(he, "make_cpu_check_hook") as mock_hook_fn, \
                patch.object(he, "save_preset"):
            task_id = self.tasks.register("grab")
            he._run_grabber_thread(task_id, MagicMock(), "comp", preset)
        kwargs = mock_grabber_cls.call_args[1]
        self.assertIsNone(kwargs["target_cpu"])
        mock_hook_fn.assert_not_called()
        self.assertFalse(mock_keys.call_args[1]["include_guard"])

    def test_cpu_check_failed_flag_reaches_notify(self):
        # When the Grabber emits cpu_check_failed, the success notice carries an unverified flag. Grabber 发 cpu_check_failed 事件时，成功通知带未验明标志。
        fake = self._fake_grabber(self.result)
        mock_grabber_cls = MagicMock(return_value=fake)

        def run_side_effect():
            on_event = mock_grabber_cls.call_args[1]["on_event"]
            on_event("cpu_check_failed", "CPU 查不到型号，暂留实例。")
            return self.result

        fake.run.side_effect = run_side_effect
        notify = {"token": "T", "chat_id": 654321,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "root_password": "pw" + "123"}
        with patch.object(he, "Grabber", mock_grabber_cls), \
                patch.object(he, "combined_boot_keys",
                             self._combined_keys("/tmp/combined.pub",
                                                 True)), \
                patch.object(he, "get_allowed_cpu_models",
                             return_value=["7J13", "7745"]), \
                patch.object(he, "make_cpu_check_hook",
                             return_value=MagicMock()), \
                patch.object(he, "wait_for_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(he, "save_preset"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as notify_fn:
            task_id = self.tasks.register("grab")
            he._run_grabber_thread(task_id, MagicMock(), "comp",
                                   self.preset, notify=notify)
        self.assertTrue(notify_fn.call_args[1]["cpu_unverified"])
        self.assertIn("CPU 未验明", self.tasks.get(task_id)["detail"])


class TestSendTelegramMessageFull(unittest.TestCase):
    """send_telegram_message_full 返回 message_id 供置顶用。"""

    def setUp(self):
        self._allow = patch.object(notify_mod, "ALLOWED_USER_IDS",
                                   {654321, 1})
        self._allow.start()
        self.addCleanup(self._allow.stop)

    def _ok_response(self, body):
        resp = MagicMock()
        resp.read.return_value = body
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_success_returns_message_id(self):
        resp = self._ok_response(
            b'{"ok": true, "result": {"message_id": 42}}')
        with patch.object(notify_mod.urllib.request, "urlopen",
                          return_value=resp):
            ok, err, mid = notify_mod.send_telegram_message_full(
                "T", 1, "x")
        self.assertTrue(ok, err)
        self.assertEqual(mid, 42)

    def test_failure_message_id_none(self):
        resp = self._ok_response(
            b'{"ok": false, "description": "chat not found"}')
        with patch.object(notify_mod.urllib.request, "urlopen",
                          return_value=resp):
            ok, err, mid = notify_mod.send_telegram_message_full(
                "T", 1, "x")
        self.assertFalse(ok)
        self.assertIsNone(mid)


class TestPinTelegramMessage(unittest.TestCase):

    def setUp(self):
        self._allow = patch.object(notify_mod, "ALLOWED_USER_IDS",
                                   {654321, 1})
        self._allow.start()
        self.addCleanup(self._allow.stop)

    def _ok_response(self):
        resp = MagicMock()
        resp.read.return_value = b'{"ok": true, "result": true}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_pin_success(self):
        captured = {}
        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["data"] = json.loads(req.data.decode("utf-8"))
            return self._ok_response()
        with patch.object(notify_mod.urllib.request, "urlopen",
                          side_effect=fake_urlopen):
            ok, err = notify_mod.pin_telegram_message("T", 1, 42)
        self.assertTrue(ok, err)
        self.assertEqual(
            captured["url"],
            "https://api.telegram.org/botT/pinChatMessage")
        self.assertEqual(captured["data"]["message_id"], 42)
        self.assertTrue(captured["data"]["disable_notification"])

    def test_pin_missing_message_id(self):
        ok, _err = notify_mod.pin_telegram_message("T", 1, None)
        self.assertFalse(ok)

    def test_pin_api_error(self):
        resp = MagicMock()
        resp.read.return_value = (
            b'{"ok": false, "description": "not enough rights"}')
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        with patch.object(notify_mod.urllib.request, "urlopen",
                          return_value=resp):
            ok, err = notify_mod.pin_telegram_message("T", 1, 42)
        self.assertFalse(ok)
        self.assertIn("not enough rights", err)


class TestNotifyDualPin(unittest.TestCase):
    """notify_dual(pin=True)：发完消息后置顶，置顶失败只记错误。"""

    def test_pin_called_on_success(self):
        with patch.object(notify_mod, "send_telegram_message_full",
                          return_value=(True, "", 42)) as send, \
                patch.object(notify_mod, "pin_telegram_message",
                             return_value=(True, "")) as pin, \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            result = notify_mod.notify_dual("T", 1, "标题", "正文",
                                            pin=True)
        self.assertTrue(result["telegram"])
        self.assertEqual(result["errors"], [])
        pin.assert_called_once_with("T", 1, 42)
        self.assertIn("标题", send.call_args[0][2])

    def test_pin_not_called_without_flag(self):
        with patch.object(notify_mod, "send_telegram_message_full",
                          return_value=(True, "", 42)), \
                patch.object(notify_mod, "pin_telegram_message") as pin, \
                patch.object(notify_mod, "send_bark",
                             return_value=(False, "Bark 推送未开启")):
            notify_mod.notify_dual("T", 1, "标题", "正文")
        pin.assert_not_called()

    def test_pin_failure_recorded_not_fatal(self):
        with patch.object(notify_mod, "send_telegram_message_full",
                          return_value=(True, "", 42)), \
                patch.object(notify_mod, "pin_telegram_message",
                             return_value=(False, "not enough rights")), \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")):
            result = notify_mod.notify_dual("T", 1, "标题", "正文",
                                            pin=True)
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("置顶失败", result["errors"][0])

    def test_telegram_unconfigured_is_not_an_error(self):
        # TG 未配只跳过 TG（不记错误），Bark 照发；pin=True 时也不尝试置顶。
        with patch.object(notify_mod, "send_telegram_message_full",
                          return_value=(False,
                                        "Telegram token 或 chat_id 未配置",
                                        None)) as send, \
                patch.object(notify_mod, "pin_telegram_message") as pin, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")):
            result = notify_mod.notify_dual(None, None, "标题", "正文",
                                            pin=True)
        self.assertFalse(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], [])
        pin.assert_not_called()


class TestFmtPaidInstanceAlert(unittest.TestCase):

    def test_paid_alert_text(self):
        text = notify_mod.fmt_paid_instance_alert(
            "新加坡", "首尔", "VM.Standard.E5.Flex",
            [{"name": "paid-1", "public_ip": "203.0.113.10"},
             {"name": "paid-2", "public_ip": None}])
        self.assertIn("账号：新加坡", text)
        self.assertIn("地区：首尔", text)
        self.assertIn("VM.Standard.E5.Flex", text)
        self.assertIn("不在免费层内", text)
        self.assertIn("paid-1：203.0.113.10", text)
        self.assertIn("paid-2：获取中", text)
        self.assertIn("尽快停止或释放", text)


class TestPaidInstanceHook(unittest.TestCase):
    """_notify_boot_success：付费形状额外发置顶提醒，免费形状不发。"""

    def setUp(self):
        self.preset = {"display_name": "test-1", "count": 1,
                       "shape": "VM.Standard.E5.Flex",
                       "boot_volume_size_gbs": 50}
        self.notify = {"token": "T", "chat_id": 654321,
                       "profile_label": "新加坡", "region_label": "首尔",
                       "root_password": ""}
        self.successes = [GrabResult(
            instance_id="ocid1.instance.oc1..aaa1", releases=0,
            attempts=1, elapsed_seconds=3.0)]

    def test_paid_shape_pins_alert(self):
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}), \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}) as dual:
            he._notify_boot_success(MagicMock(), self.preset,
                                    self.successes, self.notify)
        dual.assert_called_once()
        args, kwargs = dual.call_args
        self.assertEqual(args[0], "T")
        self.assertEqual(args[1], 654321)
        self.assertIn("付费实例提醒", args[2])
        self.assertIn("VM.Standard.E5.Flex", args[3])
        self.assertTrue(kwargs.get("pin"))
        self.assertEqual(kwargs.get("group"), "paid-instance")

    def test_free_shape_no_alert(self):
        self.preset["shape"] = "VM.Standard.A1.Flex"
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": False,
                                           "errors": []}), \
                patch.object(he, "notify_dual") as dual:
            he._notify_boot_success(MagicMock(), self.preset,
                                    self.successes, self.notify)
        dual.assert_not_called()


class TestIpFollowup(unittest.TestCase):
    """start_ip_followup：后台等 IP，出来后补发 TG 消息。"""

    def test_ip_appears_sends_message(self):
        get_ip = MagicMock(side_effect=[None, "203.0.113.10"])
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as send:
            thread = notify_mod.start_ip_followup(
                get_ip, "AMD_2026-11-25", "T", 654321,
                timeout_seconds=5, interval_seconds=0.01)
            self.assertIsNotNone(thread)
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        send.assert_called_once()
        args = send.call_args[0]
        self.assertEqual(args[0], "T")
        self.assertEqual(args[1], 654321)
        self.assertIn("AMD_2026-11-25", args[2])
        self.assertIn("203.0.113.10", args[2])

    def test_timeout_sends_nothing(self):
        get_ip = MagicMock(return_value=None)
        with patch.object(notify_mod, "send_telegram_message") as send:
            thread = notify_mod.start_ip_followup(
                get_ip, "AMD_2026-11-25", "T", 654321,
                timeout_seconds=0.05, interval_seconds=0.01)
            self.assertIsNotNone(thread)
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        send.assert_not_called()

    def test_missing_token_or_chat_no_thread(self):
        get_ip = MagicMock(return_value="203.0.113.10")
        self.assertIsNone(notify_mod.start_ip_followup(
            get_ip, "x", "", 654321))
        self.assertIsNone(notify_mod.start_ip_followup(
            get_ip, "x", "T", None))
        self.assertIsNone(notify_mod.start_ip_followup(
            None, "x", "T", 654321))
        get_ip.assert_not_called()


class TestNotifyBarkDedup(unittest.TestCase):
    """通知标题去重（2026-12-08）：Bark 收到的 body 首行不再是标题，
    Telegram 文本仍含标题一次。真跑验证：走真实 notify_* + 真实
    send_bark，只桩 Bark 的加密/HTTP 层与配置，分开核对 title 与 body。"""

    _BARK_URL = "https://api.day.app/AbCdEfGh12345678/"
    _BARK_KEY = "K" * 32

    def _ok_response(self):
        resp = MagicMock()
        resp.read.return_value = b'{"code": 200, "message": "success"}'
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def _bark_payload(self, mock_enc):
        return json.loads(mock_enc.call_args[0][0].decode("utf-8"))

    def test_boot_success_bark_body_drops_title_telegram_keeps_it(self):
        from tgbot import bark as bark_mod
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(bark_mod, "load_bark_config",
                             return_value={"url": self._BARK_URL,
                                         "key": self._BARK_KEY,
                                         "enabled": True}), \
                patch.object(bark_mod, "encrypt_payload",
                             return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            result = notify_mod.notify_boot_success(
                "T", 1, "圣何塞", "圣何塞", "VM.Standard.A1.Flex",
                1, 6, 47,
                [{"name": "ARM_2026-12-07", "public_ip": "203.0.113.10",
                  "attempts": 1, "elapsed_seconds": 7.0}],
                root_password="pw-test-123", ssh_port=16789, dd=True)
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        tg_text = tg.call_args[0][2]
        self.assertEqual(tg_text.count("🎉 恭喜，开机成功！"), 1)
        payload = self._bark_payload(mock_enc)
        self.assertEqual(payload["title"], "🎉 恭喜，开机成功！")
        self.assertFalse(
            payload["body"].startswith("🎉 恭喜，开机成功！"))
        self.assertEqual(payload["body"].split("\n")[0], "账号：圣何塞")

    def test_dd_done_bark_body_drops_title_telegram_keeps_it(self):
        from tgbot import bark as bark_mod
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(bark_mod, "load_bark_config",
                             return_value={"url": self._BARK_URL,
                                         "key": self._BARK_KEY,
                                         "enabled": True}), \
                patch.object(bark_mod, "encrypt_payload",
                             return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            result = notify_mod.notify_dd_done(
                "T", 1, "ARM_2026-12-07", "203.0.113.10",
                root_password="pw-test-123", ssh_port=16789,
                has_init_script=True)
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        tg_text = tg.call_args[0][2]
        self.assertEqual(tg_text.count("🔄 DD 完成！"), 1)
        payload = self._bark_payload(mock_enc)
        self.assertEqual(payload["title"], "🔄 DD 完成！")
        self.assertFalse(payload["body"].startswith("🔄 DD 完成！"))
        self.assertEqual(payload["body"].split("\n")[0],
                         "实例：ARM_2026-12-07")

    def test_notify_dual_init_failed_body_has_instance_prefix_once(self):
        # 失败通知走 notify_dual：事件 message 本身已以“实例 …”开头，
        # 调用方不再拼一遍前缀；Bark body 里实例前缀恰一次，TG 文本里
        # 标题也恰一次。
        from tgbot import bark as bark_mod
        message = ("实例 ARM_2026-12-07（203.0.113.10）"
                   "初始化脚本退出码 1。")
        with patch.object(notify_mod, "send_telegram_message_full",
                          return_value=(True, "", 123)) as tg, \
                patch.object(bark_mod, "load_bark_config",
                             return_value={"url": self._BARK_URL,
                                         "key": self._BARK_KEY,
                                         "enabled": True}), \
                patch.object(bark_mod, "encrypt_payload",
                             return_value=("ct", "iv")) as mock_enc, \
                patch.object(bark_mod, "_open_no_redirect",
                             return_value=self._ok_response()):
            result = notify_mod.notify_dual(
                "T", 1, "❌ DD 初始化失败", message)
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        tg_text = tg.call_args[0][2]
        self.assertEqual(tg_text.count("❌ DD 初始化失败"), 1)
        self.assertEqual(tg_text.count("实例 ARM_2026-12-07"), 1)
        payload = self._bark_payload(mock_enc)
        self.assertEqual(payload["title"], "❌ DD 初始化失败")
        self.assertEqual(payload["body"], message)
        self.assertEqual(payload["body"].count("实例 ARM_2026-12-07"), 1)


if __name__ == "__main__":
    unittest.main()
