#!/usr/bin/env python3
"""v2.40.0 测试：开机成功通知含 root 密码、SSH 端口与 DD 状态；
DD 完成通知与开机通知同一口径（也含密码与端口）。

用户 2026-12-07 明确要求（推翻 2026-11-29 审计 S2 的旧规则）：
- 通知里包含 root 密码明文和 SSH 端口号，方便收到通知直接登录；
- 选了 DD 的写“正在 DD”（DD 进行中），没选 DD 的写“可以正常登录了”；
- 通知正文中英双语走 i18n（notify.boot_*）；
- DD 完成后也发一条通知（notify.dd_done_*）：实例名/IP、DD 已完成、
  可以登录了，附 root 密码和 SSH 端口号（与开机通知同一口径；
  DD 完成通知以前就有，见 handlers_extra._start_dd_init 与
  web/tasks._notify_grab_success 的 dd_done 分支，本轮只把正文
  从 notify_dual 换成含密码/端口的 notify_dd_done）。

覆盖：fmt_boot_success 中/英文与 DD 开/关、notify_boot_success
双通道透传、机器人端与网页端两个调用点都传了 ssh_port/dd/lang；
fmt_dd_done 中/英文与有/无初始化脚本、notify_dd_done 双通道透传、
机器人端与网页端 DD 完成回调都调 notify_dd_done 并传密码/端口。
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import notify as notify_mod
import tgbot.handlers_extra as he
from web import tasks as web_tasks


def _inst(name="ARM_2026-12-07", ip="203.0.113.10"):
    return [{"name": name, "public_ip": ip,
             "attempts": 1, "elapsed_seconds": 162.4}]


class TestFmtBootSuccessV240(unittest.TestCase):

    def test_zh_dd_on_has_password_port_and_dd_running(self):
        text = notify_mod.fmt_boot_success(
            "圣何塞", "圣何塞", "VM.Standard.A1.Flex", 3, 12, 47,
            _inst(), root_password="pw-test-123",
            region_code="us-sanjose-1", ssh_port=16789, dd=True)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：16789", text)
        self.assertIn("正在 DD", text)
        self.assertNotIn("可以正常登录了", text)

    def test_zh_dd_off_has_password_port_and_ready(self):
        text = notify_mod.fmt_boot_success(
            "圣何塞", "圣何塞", "VM.Standard.A1.Flex", 3, 12, 47,
            _inst(), root_password="pw-test-123",
            region_code="us-sanjose-1", ssh_port=22, dd=False)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：22", text)
        self.assertIn("可以正常登录了", text)
        self.assertNotIn("正在 DD", text)

    def test_en_dd_on(self):
        text = notify_mod.fmt_boot_success(
            "San Jose", "San Jose", "VM.Standard.A1.Flex", 3, 12, 47,
            _inst(), root_password="pw-test-123",
            region_code="us-sanjose-1", ssh_port=16789, dd=True, lang="en")
        self.assertIn("Root password: pw-test-123", text)
        self.assertIn("SSH port: 16789", text)
        self.assertIn("DD in progress", text)
        self.assertNotIn("You can log in now", text)
        self.assertIn("🎉 Congratulations, boot successful!", text)
        self.assertIn("Region: us-sanjose-1 (San Jose)", text)

    def test_en_dd_off(self):
        text = notify_mod.fmt_boot_success(
            "San Jose", "San Jose", "VM.Standard.A1.Flex", 3, 12, 47,
            _inst(), root_password="pw-test-123",
            region_code="us-sanjose-1", ssh_port=22, dd=False, lang="en")
        self.assertIn("Root password: pw-test-123", text)
        self.assertIn("SSH port: 22", text)
        self.assertIn("You can log in now", text)
        self.assertNotIn("DD in progress", text)

    def test_no_password_no_password_line_but_port_shown(self):
        # 没设密码时不写密码行与提示；端口行只要传了就显示（密钥登录也要端口）。
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.E2.1.Micro", 1, 1, 47,
            [{"name": "AMD_2026-12-07", "public_ip": None,
              "attempts": 3, "elapsed_seconds": 120.5}],
            root_password=None, ssh_port=22, dd=False)
        self.assertNotIn("root密码", text)
        self.assertNotIn("注意📢", text)
        self.assertIn("SSH端口：22", text)
        self.assertIn("可以正常登录了", text)

    def test_multi_instance_dd_line_once(self):
        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_2026-12-07-1", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 5.0},
             {"name": "ARM_2026-12-07-2", "public_ip": "203.0.113.11",
              "attempts": 2, "elapsed_seconds": 40.0}],
            root_password="pw-test-123", region_code="ap-singapore-1",
            ssh_port=16789, dd=True)
        self.assertEqual(text.count("正在 DD"), 1)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：16789", text)


class TestNotifyBootSuccessV240(unittest.TestCase):

    def test_both_channels_get_password_port_dd_lang(self):
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")) as bark:
            result = notify_mod.notify_boot_success(
                "T", 1, "圣何塞", "圣何塞", "VM.Standard.A1.Flex",
                3, 12, 47, _inst(), root_password="pw-test-123",
                region_code="us-sanjose-1", ssh_port=16789, dd=True,
                lang="en")
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], [])
        tg_text = tg.call_args[0][2]
        self.assertIn("Root password: pw-test-123", tg_text)
        self.assertIn("SSH port: 16789", tg_text)
        self.assertIn("DD in progress", tg_text)
        # Bark 标题与正文用同一语言。
        self.assertEqual(bark.call_args[0][0],
                         "🎉 Congratulations, boot successful!")
        self.assertIn("Root password: pw-test-123", bark.call_args[0][1])


class _TempCredFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._tmp.name, "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)


class TestBotNotifyPassesNewParams(_TempCredFile):

    def test_bot_dd_on_passes_port_dd_lang(self):
        from oci.grabber import GrabResult

        preset = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "root_password": "pw-test-123",
                  "dd": True, "ssh_port": 16789, "count": 1}
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "region_code": "us-sanjose-1",
                  "root_password": "pw-test-123", "lang": "en"}
        successes = [GrabResult(
            instance_id="ocid1.instance.oc1..aaa1", releases=0,
            attempts=1, elapsed_seconds=162.4)]
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as notify_fn, \
                patch.object(he, "_start_dd_init"):
            he._notify_boot_success(MagicMock(), preset, successes,
                                    notify, task_id=None)
        kwargs = notify_fn.call_args[1]
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertTrue(kwargs["dd"])
        self.assertEqual(kwargs["lang"], "en")

    def test_bot_dd_off_port_is_22_and_lang_defaults_zh(self):
        from oci.grabber import GrabResult

        preset = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 1,
                  "memory_gb": 6, "boot_volume_size_gbs": 47,
                  "root_password": "pw-test-123",
                  "dd": False, "count": 1}
        # notify 里没 lang：默认中文。
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "新加坡", "region_label": "新加坡",
                  "region_code": "ap-singapore-1",
                  "root_password": "pw-test-123"}
        successes = [GrabResult(
            instance_id="ocid1.instance.oc1..aaa2", releases=0,
            attempts=1, elapsed_seconds=60.0)]
        with patch.object(he, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(he, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as notify_fn:
            he._notify_boot_success(MagicMock(), preset, successes,
                                    notify, task_id=None)
        kwargs = notify_fn.call_args[1]
        self.assertEqual(kwargs["ssh_port"], 22)
        self.assertFalse(kwargs["dd"])
        self.assertEqual(kwargs["lang"], "zh")


class TestWebNotifyPassesNewParams(_TempCredFile):

    def _params(self, dd, ssh_port=None):
        params = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "dd": dd, "install_security": True}
        if ssh_port is not None:
            params["ssh_port"] = ssh_port
        return params

    def _notify(self, lang="zh"):
        return {"token": "T", "chat_id": 1,
                "profile_label": "圣何塞", "region_label": "圣何塞",
                "region_code": "us-sanjose-1",
                "root_password": "pw-test-123", "lang": lang}

    def test_web_dd_off_passes_port_22_dd_false_lang(self):
        result = SimpleNamespace(
            instance_id="ocid1.instance.oc1..aaa1", attempts=1,
            elapsed_seconds=162.4, cpu_model=None)
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as notify_fn:
            web_tasks._notify_grab_success(
                MagicMock(), "t1", MagicMock(),
                self._params(dd=False), result, self._notify(lang="en"))
        kwargs = notify_fn.call_args[1]
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 22)
        self.assertFalse(kwargs["dd"])
        self.assertEqual(kwargs["lang"], "en")

    def test_web_dd_on_passes_chosen_port_dd_true(self):
        result = SimpleNamespace(
            instance_id="ocid1.instance.oc1..aaa1", attempts=1,
            elapsed_seconds=162.4, cpu_model=None)
        with patch.object(web_tasks, "wait_for_public_ip",
                          return_value="203.0.113.10"), \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as notify_fn, \
                patch.object(web_tasks, "_dd_security_payload",
                             return_value=([], "", [], [])), \
                patch.object(web_tasks, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(web_tasks, "start_dd_trigger_and_init",
                             return_value=None):
            web_tasks._notify_grab_success(
                MagicMock(), "t1", MagicMock(),
                self._params(dd=True, ssh_port=16789), result,
                self._notify(lang="zh"))
        kwargs = notify_fn.call_args[1]
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertTrue(kwargs["dd"])
        self.assertEqual(kwargs["lang"], "zh")


class TestFmtDdDoneV240(unittest.TestCase):
    """fmt_dd_done：DD 完成通知正文含实例名/IP、密码、端口、可以登录。"""

    def test_zh_with_init_script(self):
        text = notify_mod.fmt_dd_done(
            "ARM_2026-12-07", "203.0.113.10",
            root_password="pw-test-123", ssh_port=16789,
            has_init_script=True)
        self.assertIn("🔄 DD 完成！", text)
        self.assertIn("实例：ARM_2026-12-07", text)
        self.assertIn("IP：203.0.113.10", text)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：16789", text)
        self.assertIn("可以正常登录了", text)
        self.assertIn("初始化脚本开始执行，完成后会再通知", text)

    def test_zh_no_init_script(self):
        text = notify_mod.fmt_dd_done(
            "ARM_2026-12-07", "203.0.113.10",
            root_password="pw-test-123", ssh_port=16789,
            has_init_script=False)
        self.assertIn("🔄 DD 完成！", text)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：16789", text)
        self.assertIn("可以正常登录了", text)
        self.assertNotIn("初始化脚本", text)

    def test_en_with_init_script(self):
        text = notify_mod.fmt_dd_done(
            "ARM_2026-12-07", "203.0.113.10",
            root_password="pw-test-123", ssh_port=16789,
            has_init_script=True, lang="en")
        self.assertIn("🔄 DD completed!", text)
        self.assertIn("Instance: ARM_2026-12-07", text)
        self.assertIn("IP: 203.0.113.10", text)
        self.assertIn("Root password: pw-test-123", text)
        self.assertIn("SSH port: 16789", text)
        self.assertIn("You can log in now", text)
        self.assertIn("The init script is now running", text)

    def test_no_password_no_password_line_but_port_shown(self):
        # 没设密码时不写密码行；端口行只要传了就显示（密钥登录也要端口）。
        text = notify_mod.fmt_dd_done(
            "ARM_2026-12-07", "203.0.113.10",
            root_password=None, ssh_port=22, has_init_script=False)
        self.assertNotIn("root密码", text)
        self.assertIn("SSH端口：22", text)
        self.assertIn("可以正常登录了", text)


class TestNotifyDdDoneV240(unittest.TestCase):
    """notify_dd_done：TG + Bark 双通道都拿到含密码/端口的正文。"""

    def test_both_channels_get_password_port_lang(self):
        with patch.object(notify_mod, "send_telegram_message",
                          return_value=(True, "")) as tg, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")) as bark:
            result = notify_mod.notify_dd_done(
                "T", 1, "ARM_2026-12-07", "203.0.113.10",
                root_password="pw-test-123", ssh_port=16789,
                has_init_script=True, lang="en")
        self.assertTrue(result["telegram"])
        self.assertTrue(result["bark"])
        self.assertEqual(result["errors"], [])
        tg_text = tg.call_args[0][2]
        self.assertIn("Root password: pw-test-123", tg_text)
        self.assertIn("SSH port: 16789", tg_text)
        self.assertIn("You can log in now", tg_text)
        self.assertIn("The init script is now running", tg_text)
        # Bark 标题与正文用同一语言。
        self.assertEqual(bark.call_args[0][0], "🔄 DD completed!")
        self.assertIn("Root password: pw-test-123", bark.call_args[0][1])


class TestBotDdDonePassesPasswordPort(_TempCredFile):
    """机器人端：_start_dd_init 的 dd_done 回调调 notify_dd_done。"""

    def _run_dd_init(self, dd_script, notify, ssh_port=16789):
        preset = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "root_password": "pw-test-123",
                  "dd": True, "count": 1,
                  "startup_script": "#!/bin/bash\necho hi\n"}
        if ssh_port is not None:
            preset["ssh_port"] = ssh_port
        instances = [{"name": "ARM_2026-12-07",
                      "public_ip": "203.0.113.10",
                      "instance_id": "ocid1.instance.oc1..aaa1"}]
        # v2.42.2：DD 全局禁用后 _start_dd_init 默认拒 DD；这里测的是
        # DD 开时的 dd_done 回调，测试里把开关临时打开。
        with patch.object(he, "DD_ENABLED", True), \
                patch.object(he, "_dd_security_payload",
                             return_value=([], dd_script, [], [])), \
                patch.object(he, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(he, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(he, "notify_dd_done",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dd_done_fn:
            he._start_dd_init(preset, instances, notify,
                              task_id=None, cli=MagicMock())
            on_event = mock_dd.call_args.kwargs["on_event"]
            on_event("dd_done",
                     "实例 ARM_2026-12-07（203.0.113.10）DD 完成，"
                     "Debian 13 已就绪，开始执行初始化脚本。")
        return dd_done_fn

    def test_bot_dd_done_calls_notify_dd_done_with_script(self):
        notify = {"token": "T", "chat_id": 1,
                  "root_password": "pw-test-123", "lang": "en"}
        dd_done_fn = self._run_dd_init("#!/bin/bash\necho init\n", notify)
        dd_done_fn.assert_called_once()
        args, kwargs = dd_done_fn.call_args
        self.assertEqual(args, ("T", 1, "ARM_2026-12-07",
                                "203.0.113.10"))
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertTrue(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "en")

    def test_bot_dd_done_no_script_lang_defaults_zh(self):
        # notify 里没 lang：默认中文；没脚本时 has_init_script 为 False；
        # 没选端口时 DD 端口默认 16789（normalize_ssh_port 空值回落）。
        notify = {"token": "T", "chat_id": 1,
                  "root_password": "pw-test-123"}
        dd_done_fn = self._run_dd_init("", notify, ssh_port=None)
        dd_done_fn.assert_called_once()
        kwargs = dd_done_fn.call_args[1]
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertFalse(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "zh")


class TestWebDdDonePassesPasswordPort(_TempCredFile):
    """网页端：_notify_grab_success 的 dd_done 回调调 notify_dd_done。"""

    def _run_grab_success(self, dd_script, notify, ssh_port=16789):
        params = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "dd": True, "install_security": True}
        if ssh_port is not None:
            params["ssh_port"] = ssh_port
        result = SimpleNamespace(
            instance_id="ocid1.instance.oc1..aaa1", attempts=1,
            elapsed_seconds=162.4, cpu_model=None)
        # v2.42.2：DD 全局禁用后 _notify_grab_success 默认不走 DD 分支；
        # 这里测的是 DD 开时的 dd_done 回调，测试里把开关临时打开。
        with patch.object(web_tasks, "DD_ENABLED", True), \
                patch.object(web_tasks, "wait_for_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}), \
                patch.object(web_tasks, "_dd_security_payload",
                             return_value=([], dd_script, [], [])), \
                patch.object(web_tasks, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(web_tasks, "delete_os_version",
                             return_value=None), \
                patch.object(web_tasks, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(web_tasks, "notify_dd_done",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dd_done_fn:
            web_tasks._notify_grab_success(
                MagicMock(), "t1", MagicMock(), params, result, notify)
            on_event = mock_dd.call_args.kwargs["on_event"]
            on_event("dd_done",
                     "实例 ARM_2026-12-07（203.0.113.10）DD 完成，"
                     "Debian 13 已就绪，开始执行初始化脚本。")
        return dd_done_fn

    def test_web_dd_done_calls_notify_dd_done_with_script(self):
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "region_code": "us-sanjose-1",
                  "root_password": "pw-test-123", "lang": "en"}
        dd_done_fn = self._run_grab_success(
            "#!/bin/bash\necho init\n", notify)
        dd_done_fn.assert_called_once()
        args, kwargs = dd_done_fn.call_args
        self.assertEqual(args, ("T", 1, "ARM_2026-12-07",
                                "203.0.113.10"))
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertTrue(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "en")

    def test_web_dd_done_no_script_lang_defaults_zh(self):
        # notify 里没 lang：默认中文；没脚本时 has_init_script 为 False，
        # 没选端口时 DD 端口默认 16789（_effective_ssh_port 空值回落）。
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "新加坡", "region_label": "新加坡",
                  "region_code": "ap-singapore-1",
                  "root_password": "pw-test-123"}
        dd_done_fn = self._run_grab_success("", notify, ssh_port=None)
        dd_done_fn.assert_called_once()
        kwargs = dd_done_fn.call_args[1]
        self.assertEqual(kwargs["root_password"], "pw-test-123")
        self.assertEqual(kwargs["ssh_port"], 16789)
        self.assertFalse(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "zh")


class TestDdHostKeyChangedNotifiesFailure(_TempCredFile):
    """v2.41.1：host key 变化停掉 DD 等待时也要推失败通知。之前两边
    的 _on_event 都只记任务日志、不推送；web-g34 就是只记了日志，
    用户收不到提醒。"""

    def _bot_on_event(self, notify):
        preset = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "root_password": "pw-test-123",
                  "dd": True, "count": 1,
                  "startup_script": "#!/bin/bash\necho hi\n"}
        instances = [{"name": "ARM_2026-12-07",
                      "public_ip": "203.0.113.10",
                      "instance_id": "ocid1.instance.oc1..aaa1"}]
        with patch.object(he, "DD_ENABLED", True), \
                patch.object(he, "_dd_security_payload",
                             return_value=([], "#!/bin/bash\necho init\n", [], [])), \
                patch.object(he, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(he, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dual_fn:
            he._start_dd_init(preset, instances, notify,
                              task_id=None, cli=MagicMock())
            on_event = mock_dd.call_args.kwargs["on_event"]
            # 事件必须在 patch 生效期间触发（出了 with 块 mock 就撤了）。
            on_event("dd_host_key_changed",
                     "实例 ARM_2026-12-07（203.0.113.10）SSH host key 指纹变化"
                     "（可能中间人攻击），已停止 DD 等待，请人工核查后再试。")
        return dual_fn

    def test_bot_host_key_changed_sends_failure_notice(self):
        notify = {"token": "T", "chat_id": 1,
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._bot_on_event(notify)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[0], "T")
        self.assertEqual(args[1], 1)
        self.assertEqual(args[2], "❌ DD 初始化失败")
        self.assertIn("host key", args[3])

    def _web_on_event(self, notify):
        params = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "dd": True, "install_security": True}
        result = SimpleNamespace(
            instance_id="ocid1.instance.oc1..aaa1", attempts=1,
            elapsed_seconds=162.4, cpu_model=None)
        with patch.object(web_tasks, "DD_ENABLED", True), \
                patch.object(web_tasks, "wait_for_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}), \
                patch.object(web_tasks, "_dd_security_payload",
                             return_value=([], "#!/bin/bash\necho init\n", [], [])), \
                patch.object(web_tasks, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(web_tasks, "delete_os_version",
                             return_value=None), \
                patch.object(web_tasks, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(web_tasks, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dual_fn:
            web_tasks._notify_grab_success(
                MagicMock(), "t1", MagicMock(), params, result, notify)
            on_event = mock_dd.call_args.kwargs["on_event"]
            # 事件必须在 patch 生效期间触发（出了 with 块 mock 就撤了）。
            on_event("dd_host_key_changed",
                     "实例 ARM_2026-12-07（203.0.113.10）SSH host key 指纹变化"
                     "（可能中间人攻击），已停止 DD 等待，请人工核查后再试。")
        return dual_fn

    def test_web_host_key_changed_sends_failure_notice(self):
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "region_code": "us-sanjose-1",
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._web_on_event(notify)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[0], "T")
        self.assertEqual(args[1], 1)
        self.assertEqual(args[2], "❌ DD 初始化失败")
        self.assertIn("host key", args[3])


class TestFailureNoticeNoDoubleInstancePrefix(_TempCredFile):
    """失败通知不再拼两遍实例前缀（2026-12-08）：oci/dd_init.py 的
    各事件 message 本身已以“实例 {名}（{IP}）”开头，_on_event 再拼
    一遍会让实例行出现两次（用户在 Bark 历史里看到的第三条就是
    这样）。现在直接传 message，实例前缀恰一次。"""

    _MSG_FAILED = ("实例 ARM_2026-12-07（203.0.113.10）"
                   "初始化脚本退出码 1。\n[log tail]")
    _MSG_IPV6 = ("实例 ARM_2026-12-07（203.0.113.10）"
                 "延时开启 IPv6 失败：无默认路由。")

    def _bot_on_event(self, notify, event_type, message):
        preset = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "root_password": "pw-test-123",
                  "dd": True, "count": 1,
                  "startup_script": "#!/bin/bash\necho hi\n"}
        instances = [{"name": "ARM_2026-12-07",
                      "public_ip": "203.0.113.10",
                      "instance_id": "ocid1.instance.oc1..aaa1"}]
        with patch.object(he, "DD_ENABLED", True), \
                patch.object(he, "_dd_security_payload",
                             return_value=([], "#!/bin/bash\necho init\n", [], [])), \
                patch.object(he, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(he, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(he, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dual_fn:
            he._start_dd_init(preset, instances, notify,
                              task_id=None, cli=MagicMock())
            on_event = mock_dd.call_args.kwargs["on_event"]
            on_event(event_type, message)
        return dual_fn

    def _web_on_event(self, notify, event_type, message):
        params = {"display_name": "ARM_2026-12-07",
                  "shape": "VM.Standard.A1.Flex", "ocpus": 3,
                  "memory_gb": 12, "boot_volume_size_gbs": 47,
                  "dd": True, "install_security": True}
        result = SimpleNamespace(
            instance_id="ocid1.instance.oc1..aaa1", attempts=1,
            elapsed_seconds=162.4, cpu_model=None)
        with patch.object(web_tasks, "DD_ENABLED", True), \
                patch.object(web_tasks, "wait_for_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(web_tasks, "notify_boot_success",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}), \
                patch.object(web_tasks, "_dd_security_payload",
                             return_value=([], "#!/bin/bash\necho init\n", [], [])), \
                patch.object(web_tasks, "sync_ssh_port_firewall_for_dd",
                             return_value=None), \
                patch.object(web_tasks, "delete_os_version",
                             return_value=None), \
                patch.object(web_tasks, "start_dd_trigger_and_init",
                             return_value=None) as mock_dd, \
                patch.object(web_tasks, "notify_dual",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as dual_fn:
            web_tasks._notify_grab_success(
                MagicMock(), "t1", MagicMock(), params, result, notify)
            on_event = mock_dd.call_args.kwargs["on_event"]
            on_event(event_type, message)
        return dual_fn

    def test_bot_init_failed_body_is_message_itself(self):
        notify = {"token": "T", "chat_id": 1,
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._bot_on_event(notify, "init_failed",
                                     self._MSG_FAILED)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[2], "❌ DD 初始化失败")
        self.assertEqual(args[3], self._MSG_FAILED)
        self.assertEqual(args[3].count("实例 ARM_2026-12-07"), 1)

    def test_bot_ipv6_enable_failed_body_is_message_itself(self):
        notify = {"token": "T", "chat_id": 1,
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._bot_on_event(notify, "ipv6_enable_failed",
                                     self._MSG_IPV6)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[2], "❌ IPv6 开启失败")
        self.assertEqual(args[3], self._MSG_IPV6)
        self.assertEqual(args[3].count("实例 ARM_2026-12-07"), 1)

    def test_web_init_failed_body_is_message_itself(self):
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "region_code": "us-sanjose-1",
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._web_on_event(notify, "init_failed",
                                     self._MSG_FAILED)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[2], "❌ DD 初始化失败")
        self.assertEqual(args[3], self._MSG_FAILED)
        self.assertEqual(args[3].count("实例 ARM_2026-12-07"), 1)

    def test_web_ipv6_enable_failed_body_is_message_itself(self):
        notify = {"token": "T", "chat_id": 1,
                  "profile_label": "圣何塞", "region_label": "圣何塞",
                  "region_code": "us-sanjose-1",
                  "root_password": "pw-test-123", "lang": "zh"}
        dual_fn = self._web_on_event(notify, "ipv6_enable_failed",
                                     self._MSG_IPV6)
        dual_fn.assert_called_once()
        args, _kwargs = dual_fn.call_args
        self.assertEqual(args[2], "❌ IPv6 开启失败")
        self.assertEqual(args[3], self._MSG_IPV6)
        self.assertEqual(args[3].count("实例 ARM_2026-12-07"), 1)


if __name__ == "__main__":
    unittest.main()
