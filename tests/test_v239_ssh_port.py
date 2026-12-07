#!/usr/bin/env python3
"""v2.39.0：SSH 默认端口改为 16789（公开版脱敏），单一事实来源 DD_SSH_PORT。

覆盖：
- DD 自定义端口透传（build_dd_script / build_user_data / _effective_ssh_port）：
  自定义 2222 用 2222、留空默认 DD_SSH_PORT、非法值回落默认（_effective_ssh_port）
  或抛 ValueError（build_dd_script / build_user_data）。
- 开机端口（build_preset / web CreateBody）：不填默认（preset 存 None，
  下游按 DD_SSH_PORT 处理；CreateBody 默认 None），填了用填的值。
- 探针顺序常量（INSTANCE_SSH_PORTS / SHRINK_SSH_PORTS / SFTP_PORT /
  FIREWALL_PORT == (DD_SSH_PORT, 22) 或 == DD_SSH_PORT）。
- 改端口后识别：两份看门狗脚本的 detect_ssh_port 在模拟环境下读到新端口。
- OCI 防火墙接线：_notify_grab_success 与 handlers_extra._start_dd_init
  的 DD 前（只加不清理）/ dd_done（带 old_port 清理）两次同步。

运行：python3 -m unittest tests.test_v239_ssh_port -v
"""

import importlib.util
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.dd_init import DD_SSH_PORT, build_dd_script  # noqa: E402
from oci.boot_shrink import SHRINK_SSH_PORTS  # noqa: E402
from oci.sftp_rescue import FIREWALL_PORT, SFTP_PORT  # noqa: E402
from tgbot import boot_form as bf  # noqa: E402
from tgbot import config as bot_config  # noqa: E402
from tgbot import client_ops  # noqa: E402
from web.ssh import INSTANCE_SSH_PORTS  # noqa: E402
import web.tasks as wt  # noqa: E402
import tgbot.handlers_extra as he  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_guard.py")
ULTIMATE_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_ultimate.py")

FAKE_IP = "203.0.113.10"
FAKE_INSTANCE = "ocid1.instance.oc1..v239test"
PWD = "a" * 32  # 测试用假密码（build_dd_script 只校验字符集）


class TestDefaultPortConstant(unittest.TestCase):
    """默认值本身：DD_SSH_PORT == 16789（全仓唯一写死该数字的 Python 位置）。"""

    def test_default_port_value(self):
        self.assertEqual(DD_SSH_PORT, 16789)

    def test_probe_order_constants(self):
        # 探针顺序：默认端口先，22 后（与 web/ssh.py、oci/boot_shrink.py 一致）。
        self.assertEqual(INSTANCE_SSH_PORTS,
                         (DD_SSH_PORT, 22))
        self.assertEqual(SHRINK_SSH_PORTS, (DD_SSH_PORT, 22))
        self.assertEqual(SFTP_PORT, DD_SSH_PORT)
        self.assertEqual(FIREWALL_PORT, DD_SSH_PORT)
        self.assertEqual(client_ops.SSH_PORT, DD_SSH_PORT)
        self.assertEqual(bot_config.GUARD_SSH_PORT, DD_SSH_PORT)


class TestSftpPortEnvOverride(unittest.TestCase):
    """MBOT_SFTP_PORT：救援 SFTP 目标机的端口可配（救援机不是默认端口时用）。"""

    def _reload_sftp_rescue(self):
        import oci.sftp_rescue as sr
        importlib.reload(sr)
        return sr

    def tearDown(self):
        os.environ.pop("MBOT_SFTP_PORT", None)
        self._reload_sftp_rescue()
        super().tearDown()

    def test_default_is_dd_ssh_port(self):
        import oci.sftp_rescue as sr
        self.assertEqual(sr.SFTP_PORT, DD_SSH_PORT)
        self.assertEqual(sr.FIREWALL_PORT, DD_SSH_PORT)

    def test_env_override_custom_port(self):
        os.environ["MBOT_SFTP_PORT"] = "2222"
        sr = self._reload_sftp_rescue()
        self.assertEqual(sr.SFTP_PORT, 2222)
        self.assertEqual(sr.FIREWALL_PORT, 2222)

    def test_env_invalid_falls_back(self):
        for bad in ("notaport", "0", "65536", "-1", ""):
            with self.subTest(bad=bad):
                os.environ["MBOT_SFTP_PORT"] = bad
                sr = self._reload_sftp_rescue()
                self.assertEqual(sr.SFTP_PORT, DD_SSH_PORT)
                self.assertEqual(sr.FIREWALL_PORT, DD_SSH_PORT)


class TestBuildDdScriptPort(unittest.TestCase):
    """build_dd_script：DD 命令里的 -port 跟调用方选的端口走。

    v2.42.2：DD 全局禁用后 build_dd_script 默认抛错；这里测的是
    DD 开时的端口拼接，测试里把开关临时打开。
    """

    def setUp(self):
        self._dd_patch = patch("oci.dd_init.DD_ENABLED", True)
        self._dd_patch.start()

    def tearDown(self):
        self._dd_patch.stop()

    def test_default_port(self):
        script = build_dd_script(PWD)
        self.assertIn(f'-port "{DD_SSH_PORT}"', script)

    def test_custom_port(self):
        script = build_dd_script(PWD, ssh_port=2222)
        self.assertIn('-port "2222"', script)
        self.assertNotIn(f'-port "{DD_SSH_PORT}"', script)

    def test_custom_port_string(self):
        script = build_dd_script(PWD, ssh_port="2222")
        self.assertIn('-port "2222"', script)

    def test_invalid_port_raises(self):
        for bad in ("abc", 0, 70000, -1):
            with self.assertRaises(ValueError, msg=f"ssh_port={bad!r}"):
                build_dd_script(PWD, ssh_port=bad)


class TestBuildUserDataPort(unittest.TestCase):
    """build_user_data（v2.41.0）：DD 时 user-data 是纯密码 cloud-config，
    ssh_port 不再进 user-data（触发时才由 trigger_dd_via_ssh 传给
    build_dd_script）。"""

    def test_dd_returns_password_cloud_config_not_dd_script(self):
        data = bf.build_user_data(PWD, None, dd=True, ssh_port=2222)
        self.assertTrue(data.startswith("#cloud-config"))
        self.assertIn(f"root:{PWD}", data)
        self.assertNotIn("InstallNET.sh", data)
        self.assertNotIn("-port", data)

    def test_dd_ignores_ssh_port_value(self):
        # 端口值（包括非法值）不再影响 user-data：校验移到触发时。
        for port in (2222, None, "", "abc"):
            data = bf.build_user_data(PWD, None, dd=True, ssh_port=port)
            self.assertTrue(data.startswith("#cloud-config"))
            self.assertNotIn("InstallNET.sh", data)

    def test_dd_off_ignores_ssh_port(self):
        # DD 关时 user-data 是 cloud-config，不含 InstallNET，自然也没有 -port。
        data = bf.build_user_data(PWD, None, dd=False, ssh_port=2222)
        self.assertNotIn("InstallNET.sh", data)
        self.assertNotIn("-port", data)


class TestEffectiveSshPort(unittest.TestCase):
    """_effective_ssh_port：DD 开用表单端口（默认 DD_SSH_PORT），DD 关用 22。"""

    def test_dd_no_port_defaults(self):
        self.assertEqual(wt._effective_ssh_port({"dd": True}), DD_SSH_PORT)

    def test_dd_custom_port(self):
        self.assertEqual(
            wt._effective_ssh_port({"dd": True, "ssh_port": 2222}), 2222)
        self.assertEqual(
            wt._effective_ssh_port({"dd": True, "ssh_port": "2222"}), 2222)

    def test_dd_blank_port_defaults(self):
        self.assertEqual(
            wt._effective_ssh_port({"dd": True, "ssh_port": ""}), DD_SSH_PORT)
        self.assertEqual(
            wt._effective_ssh_port({"dd": True, "ssh_port": None}),
            DD_SSH_PORT)

    def test_dd_invalid_port_falls_back_to_default(self):
        # 非法值回落默认，不阻断开机（与 build_dd_script 的抛错不同，
        # 这里是任务入口的兜底）。
        for bad in ("abc", 0, 70000, -1):
            self.assertEqual(
                wt._effective_ssh_port({"dd": True, "ssh_port": bad}),
                DD_SSH_PORT, msg=f"ssh_port={bad!r}")

    def test_dd_off_is_22(self):
        self.assertEqual(wt._effective_ssh_port({"dd": False}), 22)
        self.assertEqual(
            wt._effective_ssh_port({"dd": False, "ssh_port": 2222}), 22)

    def test_bot_and_web_share_one_implementation(self):
        # 机器人端与网页版是同一个函数（handlers_extra 从 web.tasks 导入），
        # 改一处两边一起变。
        self.assertIs(he._effective_ssh_port, wt._effective_ssh_port)


FAKE_IMAGE_AARCH64 = "ocid1.image.oc1.ap-singapore-1.aaa111"
FAKE_IMAGE_X86_64 = "ocid1.image.oc1.ap-singapore-1.xxx222"
FAKE_OL_AARCH64 = "ocid1.image.oc1.ap-singapore-1.ol111"
FAKE_OL_X86_64 = "ocid1.image.oc1.ap-singapore-1.ol222"
FAKE_DEPLOY = {
    "availability_domain": "wgwP:AP-SINGAPORE-1-AD-1",
    "subnet_id": "ocid1.subnet.oc1.ap-singapore-1.ssssss",
    "ssh_keys_file": "/opt/rbot-clone/web/data/ssh_keys.pub",
    "image_aarch64": FAKE_IMAGE_AARCH64,
    "image_x86_64": FAKE_IMAGE_X86_64,
    "ol_aarch64": FAKE_OL_AARCH64,
    "ol_x86_64": FAKE_OL_X86_64,
}


def _filled_form(**overrides):
    """一个填完整的 A1 表单（默认可直接确认），overrides 可改个别字段。"""
    form = bf.new_form()
    form.update({
        "cpu": "arm",
        "os": "ubuntu",
        "ocpus": 1,
        "memory_gb": 6,
        "disk_gb": None,
        "count": 1,
        "delays": [5, 20],
        "ssh_key": "use",
        "root_login": False,
        "public_ip": True,
        "ipv6": False,
        "script": None,
    })
    form.update(overrides)
    return form


class TestBuildPresetSshPort(unittest.TestCase):
    """build_preset：开机表单的 SSH 端口原样进预设，不填即 None（下游默认）。"""

    def setUp(self):
        self.addCleanup(patch.stopall)
        patch("tgbot.boot_form.IMAGE_IDS", {
            "aarch64": FAKE_IMAGE_AARCH64,
            "x86_64": FAKE_IMAGE_X86_64}).start()
        patch("tgbot.boot_form.OL_IMAGE_IDS", {
            "aarch64": FAKE_OL_AARCH64,
            "x86_64": FAKE_OL_X86_64}).start()

    def test_no_port_is_none(self):
        preset = bf.build_preset(_filled_form(), FAKE_DEPLOY)
        self.assertIsNone(preset["ssh_port"])

    def test_custom_port_passthrough(self):
        preset = bf.build_preset(_filled_form(ssh_port="2222"), FAKE_DEPLOY)
        self.assertEqual(preset["ssh_port"], "2222")
        preset = bf.build_preset(_filled_form(ssh_port=2222), FAKE_DEPLOY)
        self.assertEqual(preset["ssh_port"], 2222)

    def test_invalid_port_rejected(self):
        with self.assertRaises(ValueError):
            bf.build_preset(_filled_form(ssh_port="abc"), FAKE_DEPLOY)
        with self.assertRaises(ValueError):
            bf.build_preset(_filled_form(ssh_port=70000), FAKE_DEPLOY)

    def test_round_trip_through_form(self):
        preset = bf.build_preset(_filled_form(ssh_port="2222"), FAKE_DEPLOY)
        back = bf.form_from_preset(preset)
        self.assertEqual(back["ssh_port"], "2222")
        rebuilt = bf.build_preset(back, FAKE_DEPLOY)
        self.assertEqual(rebuilt["ssh_port"], "2222")


class TestCreateBodySshPort(unittest.TestCase):
    """web CreateBody：ssh_port 不填默认 None，填了透传，非法值报 400 级校验错。"""

    def _body_kwargs(self, **overrides):
        kwargs = {
            "shape": "VM.Standard.E2.1.Micro",
            "image_id": "ocid1.image.oc1..v239",
            "subnet_id": "ocid1.subnet.oc1..v239",
            "availability_domain": "wgwP:AP-SINGAPORE-1-AD-1",
            "display_name": "v239-test",
        }
        kwargs.update(overrides)
        return kwargs

    def test_default_none(self):
        from web.routes.create import CreateBody  # noqa: PLC0415
        self.assertIsNone(CreateBody(**self._body_kwargs()).ssh_port)

    def test_custom_port(self):
        from web.routes.create import CreateBody  # noqa: PLC0415
        self.assertEqual(
            CreateBody(**self._body_kwargs(ssh_port=2222)).ssh_port, 2222)

    def test_invalid_port_rejected(self):
        from pydantic import ValidationError  # noqa: PLC0415
        from web.routes.create import CreateBody  # noqa: PLC0415
        for bad in (0, 65536, -1):
            with self.assertRaises(ValidationError, msg=f"ssh_port={bad}"):
                CreateBody(**self._body_kwargs(ssh_port=bad))


def _load_script(path, name):
    """按文件路径加载一份独立脚本（不 import 项目模块）。"""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    return spec, module


class TestWatchdogDetectNewPort(unittest.TestCase):
    """改端口后识别：看门狗脚本在模拟环境下读到新默认端口。

    模拟的是“DD/加固后 sshd 已监听新端口”的机器：ss 输出里 sshd
    在 DD_SSH_PORT 上，detect 必须返回 DD_SSH_PORT 而不是写死的旧端口。
    Shell 版 oracle_traffic_ultimate.py 的同款识别由
    test_cross_distro_instance_scripts 覆盖（桩 ss/sshd 真跑 detect）。
    """

    def test_guard_script_reads_ss_listening_port(self):
        spec, mod = _load_script(GUARD_PATH, "guard_tpl_v239")
        ss_out = (f"LISTEN 0 128 0.0.0.0:{DD_SSH_PORT} 0.0.0.0:* "
                  "users:((\"sshd\",pid=123,fd=3))\n")
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout="default via 10.0.0.1 dev eth0\n", stderr="")
            spec.loader.exec_module(mod)
        with patch.object(mod, "run_cmd_argv",
                          return_value=(0, ss_out, "")):
            self.assertEqual(mod.detect_ssh_port(), DD_SSH_PORT)

    def test_guard_script_falls_back_to_sshd_dash_T(self):
        spec, mod = _load_script(GUARD_PATH, "guard_tpl_v239_b")
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout="default via 10.0.0.1 dev eth0\n", stderr="")
            spec.loader.exec_module(mod)

        def fake_run(argv):
            if argv[:1] == ["ss"]:
                return (1, "", "")
            if argv[:1] == ["sshd"]:
                return (0, f"port {DD_SSH_PORT}\n", "")
            return (1, "", "")

        with patch.object(mod, "run_cmd_argv", side_effect=fake_run):
            self.assertEqual(mod.detect_ssh_port(), DD_SSH_PORT)

    def test_ultimate_script_module_port_is_detected(self):
        # oracle_traffic_ultimate.py 是 cron 每 10 分钟拉起的一次性进程，
        # 模块导入即本次运行的检测：桩 ss 报新端口时 SSH_PORT 就是新端口。
        spec, mod = _load_script(ULTIMATE_PATH, "ultimate_tpl_v239")

        def fake_run(argv, **kwargs):
            result = MagicMock()
            if argv[:1] == ["ss"]:
                result.returncode = 0
                result.stdout = (
                    f"LISTEN 0 128 0.0.0.0:{DD_SSH_PORT} 0.0.0.0:* "
                    "users:((\"sshd\",pid=123,fd=3))\n")
                result.stderr = ""
            elif argv[:1] == ["ip"]:
                result.returncode = 0
                result.stdout = "default via 10.0.0.1 dev eth0\n"
                result.stderr = ""
            else:
                result.returncode = 1
                result.stdout = ""
                result.stderr = ""
            return result

        with patch("subprocess.run", side_effect=fake_run):
            spec.loader.exec_module(mod)
            detected = mod._detect_ssh_port()
        self.assertEqual(mod.SSH_PORT, DD_SSH_PORT)
        self.assertEqual(detected, DD_SSH_PORT)


class _FakeRegistry:
    """web.tasks._notify_grab_success 要的 registry（只记 append_log）。"""

    def __init__(self):
        self.logs = []

    def append_log(self, task_id, message):
        self.logs.append((task_id, message))


class TestNotifyGrabSuccessFirewallSync(unittest.TestCase):
    """web _notify_grab_success：DD 前只加新端口，dd_done 再带 old_port 清理。"""

    def _run(self, params, previous_port=22):
        registry = _FakeRegistry()
        cli = MagicMock()
        cli.region = "ap-singapore-1"
        result = SimpleNamespace(instance_id=FAKE_INSTANCE, attempts=1,
                                 elapsed_seconds=3, cpu_model=None)
        notify = {"token": "tok", "chat_id": 1, "root_password": "pw",
                  "profile_label": "P", "region_label": "SG",
                  "region_code": "ap-singapore-1"}
        sync_calls = []

        def fake_sync(*args, **kwargs):
            sync_calls.append((args, kwargs))
            return {"status": "ok", "removed_old": 0, "skipped_all_open": []}

        with patch("web.tasks.DD_ENABLED", True), \
                patch("web.tasks.wait_for_public_ip",
                      return_value=FAKE_IP), \
                patch("web.tasks.get_ssh_port",
                      return_value=previous_port), \
                patch("web.tasks.save_credential") as mock_save, \
                patch("web.tasks.notify_boot_success",
                      return_value={"telegram": True, "bark": True,
                                    "errors": []}), \
                patch("web.tasks._dd_security_payload",
                      return_value=([], "#!/bin/bash\necho hi\n", [])), \
                patch("web.tasks.resolve_root_password",
                      return_value="pw"), \
                patch("web.tasks.notify_dual") as mock_dual, \
                patch("web.tasks.notify_dd_done",
                      return_value={"telegram": True, "bark": True,
                                    "errors": []}) as mock_dd_done, \
                patch("web.tasks.delete_os_version") as mock_delete, \
                patch("web.tasks.start_dd_trigger_and_init") as mock_start, \
                patch("oci.ssh_firewall.sync_ssh_port_firewall",
                      side_effect=fake_sync):
            wt._notify_grab_success(registry, "task-1", cli, params,
                                    result, notify)
            # dd_done 回调必须在 patch 上下文内触发：回调里调的
            # sync_ssh_port_firewall_for_dd 是懒导入，上下文退出后
            # mock 失效，第二次同步就记不到了。
            sync_before = list(sync_calls)
            on_event = mock_start.call_args.kwargs["on_event"]
            on_event("dd_done", "DD 完成")
            return {
                "registry": registry, "sync_before": sync_before,
                "sync_after": list(sync_calls),
                "mock_save": mock_save, "mock_dual": mock_dual,
                "mock_dd_done": mock_dd_done,
                "mock_delete": mock_delete, "mock_start": mock_start,
            }

    def test_custom_port_sync_before_and_after_dd(self):
        params = {"dd": True, "ssh_port": 2222, "display_name": "test-1",
                  "shape": "VM.Standard.E2.1.Micro", "ocpus": 1,
                  "memory_gb": 1, "boot_volume_size_gbs": None}
        out = self._run(params, previous_port=22)
        # DD 开始前：只加新端口，不清理（old_port=None）。
        self.assertEqual(len(out["sync_before"]), 1)
        _args, kwargs = out["sync_before"][0]
        self.assertEqual(kwargs["instance_id"], FAKE_INSTANCE)
        self.assertEqual(kwargs["new_port"], 2222)
        self.assertIsNone(kwargs["old_port"])
        # DD 初始化用自定义端口起，凭据里记的也是自定义端口。
        out["mock_start"].assert_called_once()
        self.assertEqual(out["mock_start"].call_args.kwargs["port"], 2222)
        self.assertEqual(
            out["mock_save"].call_args.kwargs["ssh_port"], 2222)
        # dd_done：新端口已确认可用，清理 DD 前的旧端口（22）。
        self.assertEqual(len(out["sync_after"]), 2)
        _args, kwargs = out["sync_after"][1]
        self.assertEqual(kwargs["new_port"], 2222)
        self.assertEqual(kwargs["old_port"], 22)
        out["mock_delete"].assert_called_once_with(FAKE_INSTANCE)
        # v2.40.0：dd_done 不再走 notify_dual“🔄 DD 完成”，改走
        # notify_dd_done（与开机通知同一口径，含 root 密码与 SSH 端口）。
        out["mock_dd_done"].assert_called_once()
        _args, kwargs = out["mock_dd_done"].call_args
        self.assertEqual(kwargs["root_password"], "pw")
        self.assertEqual(kwargs["ssh_port"], 2222)
        self.assertTrue(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "zh")

    def test_default_port_sync_before_and_after_dd(self):
        params = {"dd": True, "display_name": "test-1",
                  "shape": "VM.Standard.E2.1.Micro", "ocpus": 1,
                  "memory_gb": 1, "boot_volume_size_gbs": None}
        out = self._run(params, previous_port=22)
        _args, kwargs = out["sync_before"][0]
        self.assertEqual(kwargs["new_port"], DD_SSH_PORT)
        self.assertIsNone(kwargs["old_port"])
        _args, kwargs = out["sync_after"][1]
        self.assertEqual(kwargs["new_port"], DD_SSH_PORT)
        self.assertEqual(kwargs["old_port"], 22)


class TestStartDdInitFirewallSync(unittest.TestCase):
    """机器人端 _start_dd_init：同款 DD 前/后两次防火墙同步。"""

    def _run(self, preset, previous_ports=None):
        sync_calls = []
        start_calls = []

        def fake_sync(*args, **kwargs):
            sync_calls.append((args, kwargs))

        def fake_start(*args, **kwargs):
            start_calls.append((args, kwargs))

        instances = [{"name": "t1", "public_ip": FAKE_IP,
                      "instance_id": FAKE_INSTANCE}]
        notify = {"token": "tok", "chat_id": 1}
        with patch.object(he, "DD_ENABLED", True), \
                patch.object(he, "sync_ssh_port_firewall_for_dd",
                             side_effect=fake_sync), \
                patch.object(he, "start_dd_trigger_and_init",
                             side_effect=fake_start), \
                patch.object(he, "_dd_security_payload",
                             return_value=([], "script", [])), \
                patch.object(he, "resolve_root_password",
                             return_value="pw"), \
                patch.object(he, "notify_dual") as mock_dual, \
                patch.object(he, "notify_dd_done",
                             return_value={"telegram": True, "bark": True,
                                           "errors": []}) as mock_dd_done:
            he._start_dd_init(preset, instances, notify, task_id=None,
                              cli=MagicMock(), previous_ports=previous_ports)
            # 见 web 侧同款注释：dd_done 回调要在 patch 上下文内触发。
            sync_before = list(sync_calls)
            on_event = start_calls[0][1]["on_event"]
            on_event("dd_done", "DD 完成")
            return {"sync_before": sync_before,
                    "sync_after": list(sync_calls),
                    "start_calls": start_calls, "mock_dual": mock_dual,
                    "mock_dd_done": mock_dd_done}

    def test_custom_port_sync_before_and_after_dd(self):
        preset = {"dd": True, "root_password": "pw-uuid",
                  "startup_script": None, "ssh_port": 2222,
                  "install_security": False}
        out = self._run(preset, previous_ports={FAKE_INSTANCE: 22})
        self.assertEqual(len(out["sync_before"]), 1)
        args, kwargs = out["sync_before"][0]
        self.assertEqual(args[1], FAKE_INSTANCE)
        self.assertEqual(args[2], 2222)
        self.assertIsNone(kwargs.get("old_port"))
        self.assertEqual(len(out["start_calls"]), 1)
        self.assertEqual(out["start_calls"][0][1]["port"], 2222)
        self.assertEqual(len(out["sync_after"]), 2)
        args, kwargs = out["sync_after"][1]
        self.assertEqual(args[2], 2222)
        self.assertEqual(kwargs["old_port"], 22)
        # v2.40.0：dd_done 不再走 notify_dual“🔄 DD 完成”，改走
        # notify_dd_done（与开机通知同一口径，含 root 密码与 SSH 端口）。
        out["mock_dd_done"].assert_called_once()
        _args, kwargs = out["mock_dd_done"].call_args
        self.assertEqual(kwargs["root_password"], "pw-uuid")
        self.assertEqual(kwargs["ssh_port"], 2222)
        self.assertTrue(kwargs["has_init_script"])
        self.assertEqual(kwargs["lang"], "zh")

    def test_default_port_and_no_previous_ports(self):
        preset = {"dd": True, "root_password": "pw-uuid",
                  "startup_script": None, "install_security": False}
        out = self._run(preset, previous_ports=None)
        args, _kwargs = out["sync_before"][0]
        self.assertEqual(args[2], DD_SSH_PORT)
        self.assertEqual(out["start_calls"][0][1]["port"], DD_SSH_PORT)
        _args, kwargs = out["sync_after"][1]
        self.assertEqual(kwargs["old_port"], 22)


if __name__ == "__main__":
    unittest.main()
