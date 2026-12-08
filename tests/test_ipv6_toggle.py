#!/usr/bin/env python3
"""IP 管理弹窗 IPv6 开关的测试（v2.28.0 新功能）。

运行：python3 -m unittest tests.test_ipv6_toggle -v

覆盖：
  - 纯逻辑（tgbot/ipv6_toggle.py）：sysctl 命令构造、/proc 回退分支、
    状态解析、global 地址解析、关闭/开启/探查、开启轮询超时。
  - 跨发行版命令检查：命令字符串里不含发行版专属工具名与路径
    （systemctl / ifup / netplan / NetworkManager / /etc/network 等），
    不写 /etc/sysctl.conf，只用 sysctl / /proc / ip。
  - Web API（POST /api/instances/{id}/ipv6/disable|enable）：演示模式
    假成功、无密码 400、SSH 失败 502（原因可返回，不透堆栈）、
    开启无地址时先走 ensure_ipv6_for_instance、详情 ipv6_disabled 字段。
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot.ipv6_toggle import (
    CHECK_DISABLED_SYSCTL_TEMPLATE,
    DISABLE_IPV6_SYSCTL_TEMPLATE,
    ENABLE_IPV6_SYSCTL_TEMPLATE,
    IP_GLOBAL_ADDR_COMMAND,
    PROC_DISABLE_COMMAND,
    PROC_ENABLE_COMMAND,
    PROC_READ_DISABLED_COMMAND,
    SYSCTL_DETECT_COMMAND,
    IPv6ToggleError,
    _FORBIDDEN_COMMAND_FRAGMENTS,
    disable_ipv6,
    enable_ipv6,
    parse_global_ipv6,
    parse_sysctl_disabled,
    probe_ipv6_disabled,
)

FAKE_IPV6_ADDR = "2603:c024:c021:1d01::1"
FAKE_IP_OUTPUT = (
    "2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 9000\n"
    "    inet6 fe80::1/64 scope link\n"
    f"    inet6 {FAKE_IPV6_ADDR}/64 scope global dynamic mngtmpaddr\n"
    "    inet6 ::1/128 scope host\n")


class FakeRunner:
    """假命令执行器：按命令内容返回预设结果，并记录执行过的命令。

    sysctl_present=True 时探测返回 /sbin/sysctl；False 时探测失败，
    触发 /proc 回退分支。read_value 是读状态命令返回的值（"1"/"0"）。
    ip_output 是 ip -6 addr 命令的输出（None 时按调用次数从
    ip_outputs 列表里取，支持轮询测试）。
    """

    def __init__(self, sysctl_present=True, read_value="1",
                 ip_output=None, ip_outputs=None):
        self.sysctl_present = sysctl_present
        self.read_value = read_value
        self.ip_output = ip_output
        self.ip_outputs = list(ip_outputs or [])
        self.commands = []
        self.fail_commands = {}

    def __call__(self, command):
        self.commands.append(command)
        if command in self.fail_commands:
            return self.fail_commands[command]
        if command == SYSCTL_DETECT_COMMAND:
            if self.sysctl_present:
                return (0, "/sbin/sysctl\n", "")
            return (1, "", "not found")
        if "disable_ipv6=1" in command or "disable_ipv6=0" in command:
            return (0, "", "")
        if "disable_ipv6" in command and ("sysctl -n" in command
                                          or "cat /proc" in command):
            return (0, self.read_value + "\n", "")
        if "ip -6 addr" in command:
            if self.ip_outputs:
                return (0, self.ip_outputs.pop(0), "")
            return (0, self.ip_output or "", "")
        return (0, "", "")


class TestParseHelpers(unittest.TestCase):
    """状态解析与地址解析。"""

    def test_parse_sysctl_disabled(self):
        self.assertTrue(parse_sysctl_disabled("1\n"))
        self.assertTrue(parse_sysctl_disabled("1"))
        self.assertFalse(parse_sysctl_disabled("0\n"))
        self.assertFalse(parse_sysctl_disabled(""))
        self.assertFalse(parse_sysctl_disabled(" 0 "))

    def test_parse_global_ipv6(self):
        self.assertEqual(parse_global_ipv6(FAKE_IP_OUTPUT), FAKE_IPV6_ADDR)
        # Only link-local / loopback: no global address. 只有链路本地与
        # 回环时返回 None。
        self.assertIsNone(parse_global_ipv6(
            "    inet6 fe80::1/64 scope link\n"
            "    inet6 ::1/128 scope host\n"))
        self.assertIsNone(parse_global_ipv6(""))
        self.assertIsNone(parse_global_ipv6(None))


class TestCrossDistroCommands(unittest.TestCase):
    """跨发行版命令检查：只用内核接口与通用工具。"""

    def _all_command_texts(self):
        texts = [
            SYSCTL_DETECT_COMMAND,
            PROC_DISABLE_COMMAND,
            PROC_ENABLE_COMMAND,
            PROC_READ_DISABLED_COMMAND,
            IP_GLOBAL_ADDR_COMMAND,
            DISABLE_IPV6_SYSCTL_TEMPLATE.format(sysctl="/sbin/sysctl"),
            ENABLE_IPV6_SYSCTL_TEMPLATE.format(sysctl="/sbin/sysctl"),
            CHECK_DISABLED_SYSCTL_TEMPLATE.format(sysctl="/sbin/sysctl"),
        ]
        return texts

    def test_no_distro_specific_tools_or_paths(self):
        """命令字符串里不含发行版专属工具名与路径。"""
        for text in self._all_command_texts():
            for fragment in _FORBIDDEN_COMMAND_FRAGMENTS:
                self.assertNotIn(fragment, text,
                                 f"命令含发行版专属片段 {fragment!r}：{text}")

    def test_no_sysctl_conf_write(self):
        """不写 /etc/sysctl.conf（暂时关闭，重启恢复）。"""
        for text in self._all_command_texts():
            self.assertNotIn("sysctl.conf", text)
            self.assertNotIn("/etc/", text)

    def test_absolute_paths_with_path_fallback(self):
        """路径用绝对路径（/sbin/sysctl、/sbin/ip），不存在时回退 PATH。"""
        self.assertIn("/sbin/sysctl", SYSCTL_DETECT_COMMAND)
        self.assertIn("command -v sysctl", SYSCTL_DETECT_COMMAND)
        self.assertIn("/sbin/ip", IP_GLOBAL_ADDR_COMMAND)
        self.assertIn("|| ip -6 addr", IP_GLOBAL_ADDR_COMMAND)

    def test_proc_fallback_writes_kernel_interface(self):
        """sysctl 缺失时回退写 /proc（root 下通用，与发行版无关）。"""
        self.assertIn("/proc/sys/net/ipv6/conf/all/disable_ipv6",
                      PROC_DISABLE_COMMAND)
        self.assertIn("/proc/sys/net/ipv6/conf/default/disable_ipv6",
                      PROC_DISABLE_COMMAND)
        self.assertIn("echo 1 >", PROC_DISABLE_COMMAND)
        self.assertIn("echo 0 >", PROC_ENABLE_COMMAND)
        self.assertIn("cat /proc/sys/net/ipv6/conf/all/disable_ipv6",
                      PROC_READ_DISABLED_COMMAND)


class TestDisableEnableLogic(unittest.TestCase):
    """关闭 / 开启 / 探查逻辑（假执行器）。"""

    def test_disable_sysctl_present(self):
        runner = FakeRunner(sysctl_present=True, read_value="1")
        self.assertTrue(disable_ipv6(runner))
        self.assertIn("/sbin/sysctl -w net.ipv6.conf.all.disable_ipv6=1 "
                      "net.ipv6.conf.default.disable_ipv6=1",
                      runner.commands)
        # No /proc write when sysctl works. sysctl 可用时不走 /proc。
        self.assertFalse(any("/proc/sys" in c for c in runner.commands))

    def test_disable_sysctl_missing_uses_proc_fallback(self):
        """sysctl 缺失时走 /proc 回退分支（echo 1 > ...）。"""
        runner = FakeRunner(sysctl_present=False, read_value="1")
        self.assertTrue(disable_ipv6(runner))
        self.assertIn(PROC_DISABLE_COMMAND, runner.commands)
        self.assertIn(PROC_READ_DISABLED_COMMAND, runner.commands)
        self.assertFalse(any("sysctl -w" in c for c in runner.commands))

    def test_disable_verify_failed_raises(self):
        runner = FakeRunner(sysctl_present=True, read_value="0")
        with self.assertRaises(IPv6ToggleError) as ctx:
            disable_ipv6(runner)
        self.assertIn("校验未通过", str(ctx.exception))

    def test_disable_command_failed_raises(self):
        runner = FakeRunner(sysctl_present=True, read_value="1")
        runner.fail_commands[
            "/sbin/sysctl -w net.ipv6.conf.all.disable_ipv6=1 "
            "net.ipv6.conf.default.disable_ipv6=1"] = (
                1, "", "sysctl: permission denied")
        with self.assertRaises(IPv6ToggleError) as ctx:
            disable_ipv6(runner)
        self.assertIn("permission denied", str(ctx.exception))

    def test_enable_sysctl_present_returns_global_addr(self):
        runner = FakeRunner(sysctl_present=True, ip_output=FAKE_IP_OUTPUT)
        self.assertEqual(enable_ipv6(runner, wait_seconds=0,
                                     poll_interval=0), FAKE_IPV6_ADDR)
        self.assertIn("/sbin/sysctl -w net.ipv6.conf.all.disable_ipv6=0 "
                      "net.ipv6.conf.default.disable_ipv6=0",
                      runner.commands)

    def test_enable_sysctl_missing_uses_proc_fallback(self):
        """sysctl 缺失时开启也走 /proc 回退分支（echo 0 > ...）。"""
        runner = FakeRunner(sysctl_present=False, ip_output=FAKE_IP_OUTPUT)
        self.assertEqual(enable_ipv6(runner, wait_seconds=0,
                                     poll_interval=0), FAKE_IPV6_ADDR)
        self.assertIn(PROC_ENABLE_COMMAND, runner.commands)
        self.assertFalse(any("sysctl -w" in c for c in runner.commands))

    def test_enable_also_enables_per_interface(self):
        """开启只写 all/default 不够：之前 disable 时 all=1 会把各网卡
        自己的 disable_ipv6 也置 1，之后只把 all/default 写回 0，已置
        1 的网卡仍是禁用，地址永远等不来。开启必须把每个网卡的
        disable_ipv6 也写回 0（ddtest3 教训）。"""
        runner = FakeRunner(sysctl_present=True, ip_output=FAKE_IP_OUTPUT)
        self.assertEqual(enable_ipv6(runner, wait_seconds=0,
                                     poll_interval=0), FAKE_IPV6_ADDR)
        self.assertTrue(
            any("for f in /proc/sys/net/ipv6/conf/*/disable_ipv6" in c
                for c in runner.commands),
            runner.commands)

    def test_enable_polls_until_address_appears(self):
        """开启后地址没立刻回来时轮询等待，出现后返回。"""
        runner = FakeRunner(
            sysctl_present=True,
            ip_outputs=["", FAKE_IP_OUTPUT])
        self.assertEqual(enable_ipv6(runner, wait_seconds=5,
                                     poll_interval=0), FAKE_IPV6_ADDR)
        ip_calls = [c for c in runner.commands if "ip -6 addr" in c]
        self.assertEqual(len(ip_calls), 2)

    def test_enable_timeout_reports_honestly(self):
        """超时未出现地址时如实报错，不重启任何网络服务。"""
        runner = FakeRunner(sysctl_present=True, ip_output="")
        with self.assertRaises(IPv6ToggleError) as ctx:
            enable_ipv6(runner, wait_seconds=0, poll_interval=0)
        self.assertIn("地址未自动恢复，请检查实例网络配置",
                      str(ctx.exception))
        for command in runner.commands:
            self.assertNotIn("systemctl", command)
            self.assertNotIn("networking", command)

    def test_probe_disabled_true_false_none(self):
        self.assertTrue(probe_ipv6_disabled(
            FakeRunner(sysctl_present=True, read_value="1")))
        self.assertFalse(probe_ipv6_disabled(
            FakeRunner(sysctl_present=True, read_value="0")))
        runner = FakeRunner(sysctl_present=True, read_value="1")
        runner.fail_commands[
            "/sbin/sysctl -n net.ipv6.conf.all.disable_ipv6"] = (
                1, "", "error")
        self.assertIsNone(probe_ipv6_disabled(runner))
        # sysctl 缺失时探查走 /proc。sysctl 缺失时探查也走 /proc。
        self.assertTrue(probe_ipv6_disabled(
            FakeRunner(sysctl_present=False, read_value="1")))


# ================= Web API =================
# Reuse the TestClient + login scaffolding of test_web_instance_ops.
# 复用 test_web_instance_ops 的 TestClient 与登录脚手架。

from tests.test_web_instance_ops import (  # noqa: E402
    FAKE_A1_DETAIL,
    FAKE_INSTANCE,
    FAKE_IPV6_ADDR,
    FAKE_OLD_IP,
    FAKE_VNIC,
    InstanceOpsTestCase,
)


def _ssh_fake_factory(read_value="1", ip_output=None):
    """_ssh_exec_password 的假实现：按命令内容回包（与 FakeRunner 同款）。"""
    runner = FakeRunner(sysctl_present=True, read_value=read_value,
                        ip_output=ip_output)

    def _fake(host, password, command, timeout=30):
        return runner(command)

    _fake.runner = runner
    return _fake


class TestIpv6ToggleApi(InstanceOpsTestCase):
    """POST /api/instances/{id}/ipv6/disable|enable。"""

    def setUp(self):
        # 父类（test_web_instance_ops.InstanceOpsTestCase）已登录；
        # 补同站 Origin 与会话绑定的 CSRF token，否则严格模式下
        # 写请求会被 403 csrf_origin 拦截。
        super().setUp()
        self.client.headers.update({"Origin": "http://testserver"})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def _post(self, action):
        return self.client.post(
            f"/api/instances/{FAKE_INSTANCE}/ipv6/{action}")

    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password", return_value="")
    @patch.dict(os.environ, {"MBOT_FIXED_ROOT_PASSWORD": ""})
    def test_disable_no_password_400(self, _mock_pw, _mock_resolve,
                                     _mock_ip):
        """没存 root 密码时 400，并明说需先保存密码。"""
        r = self._post("disable")
        self.assertEqual(r.status_code, 400)
        self.assertIn("需先保存 root 密码才能直连 SSH", r.json()["error"])

    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password", return_value="")
    @patch.dict(os.environ, {"MBOT_FIXED_ROOT_PASSWORD": ""})
    def test_enable_no_password_400(self, _mock_pw, _mock_resolve,
                                    _mock_ip):
        r = self._post("enable")
        self.assertEqual(r.status_code, 400)
        self.assertIn("需先保存 root 密码才能直连 SSH", r.json()["error"])

    @patch("web.routes.instances._ssh_exec_password")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    def test_disable_success(self, _mock_pw, _mock_resolve, _mock_ip,
                             mock_ssh):
        """关闭成功：sysctl 置 1 后校验读回 1，返回 disabled=true。"""
        fake = _ssh_fake_factory(read_value="1")
        mock_ssh.side_effect = fake
        r = self._post("disable")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["disabled"])
        self.assertIn("/sbin/sysctl -w net.ipv6.conf.all.disable_ipv6=1",
                      " ".join(fake.runner.commands))

    @patch("web.routes.instances._ssh_exec_password")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    def test_disable_ssh_failure_502_no_traceback(
            self, _mock_pw, _mock_resolve, _mock_ip, mock_ssh):
        """SSH 连不上时 502 返回原因，不把堆栈透给前端。"""
        mock_ssh.side_effect = IPv6ToggleError("SSH 连接失败：timed out")
        r = self._post("disable")
        self.assertEqual(r.status_code, 502)
        body_text = r.text
        self.assertIn("SSH 连接失败", body_text)
        self.assertNotIn("Traceback", body_text)

    @patch("web.routes.instances._ssh_exec_password")
    @patch("web.routes.instances.ensure_ipv6_for_instance",
           return_value={"ok": True, "ipv6_address": FAKE_IPV6_ADDR,
                         "created": False})
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    def test_enable_existing_address_no_realloc(
            self, _mock_pw, _mock_resolve, _mock_ip, mock_ensure,
            mock_ssh):
        """开启：先走 ensure_ipv6_for_instance，已有地址不重复分配。"""
        fake = _ssh_fake_factory(read_value="0", ip_output=FAKE_IP_OUTPUT)
        mock_ssh.side_effect = fake
        r = self._post("enable")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["ipv6"], FAKE_IPV6_ADDR)
        self.assertFalse(body["created"])
        mock_ensure.assert_called_once()

    @patch("web.routes.instances._ssh_exec_password")
    @patch("web.routes.instances.ensure_ipv6_for_instance",
           return_value={"ok": True, "ipv6_address": FAKE_IPV6_ADDR,
                         "created": True})
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    def test_enable_no_address_allocates_first(
            self, _mock_pw, _mock_resolve, _mock_ip, mock_ensure,
            mock_ssh):
        """开启：无地址时先分配（created=true），再 SSH 开启。"""
        fake = _ssh_fake_factory(read_value="0", ip_output=FAKE_IP_OUTPUT)
        mock_ssh.side_effect = fake
        r = self._post("enable")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["created"])
        mock_ensure.assert_called_once()

    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    @patch("web.routes.instances.ensure_ipv6_for_instance",
           return_value={"ok": False, "error": "实例没有主 VNIC"})
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_enable_allocate_failed_502(self, _mock_resolve, _mock_ip,
                                        mock_ensure, _mock_pw):
        """分配失败时 502，不走到 SSH。"""
        r = self._post("enable")
        self.assertEqual(r.status_code, 502)
        self.assertIn("主 VNIC", r.json()["error"])


class TestIpv6DisabledDetailField(InstanceOpsTestCase):
    """GET /api/instances/{id} 的 ipv6_disabled 字段。"""

    @patch("web.routes.instances._ssh_exec_password")
    @patch("web.routes.instances.get_root_password",
           return_value="test-password")
    @patch("web.routes.instances.get_boot_volume",
           return_value={"id": "ocid1.bootvolume.oc1..testxxxx",
                         "size-in-gbs": 47, "vpus-per-gb": 10,
                         "lifecycle-state": "AVAILABLE"})
    @patch("web.routes.instances.list_boot_volume_attachments",
           return_value=[])
    @patch("web.routes.instances.list_ipv6_for_vnic",
           return_value=[{"ip-address": FAKE_IPV6_ADDR}])
    @patch("web.routes.instances.list_vnics",
           return_value=[{"id": FAKE_VNIC, "public-ip": FAKE_OLD_IP,
                          "private-ip": "10.0.0.5", "is-primary": True}])
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.get_instance",
           return_value=FAKE_A1_DETAIL)
    def test_detail_ipv6_disabled_true(self, _mock_get, _mock_ip,
                                       _mock_vnics, _mock_ipv6,
                                       _mock_atts, _mock_vol, _mock_pw,
                                       mock_ssh):
        """云上有地址且系统内已禁用时详情返回 ipv6_disabled=true。"""
        fake = _ssh_fake_factory(read_value="1")
        mock_ssh.side_effect = fake
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["ipv6_addresses"], [FAKE_IPV6_ADDR])
        self.assertTrue(body["ipv6_disabled"])

    @patch("web.routes.instances.get_boot_volume",
           return_value={"id": "ocid1.bootvolume.oc1..testxxxx",
                         "size-in-gbs": 47, "vpus-per-gb": 10,
                         "lifecycle-state": "AVAILABLE"})
    @patch("web.routes.instances.list_boot_volume_attachments",
           return_value=[])
    @patch("web.routes.instances.list_ipv6_for_vnic",
           return_value=[])
    @patch("web.routes.instances.list_vnics",
           return_value=[{"id": FAKE_VNIC, "public-ip": FAKE_OLD_IP,
                          "private-ip": "10.0.0.5", "is-primary": True}])
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_OLD_IP)
    @patch("web.routes.instances.get_instance",
           return_value=FAKE_A1_DETAIL)
    def test_detail_no_ipv6_address_disabled_none(
            self, _mock_get, _mock_ip, _mock_vnics, _mock_ipv6,
            _mock_atts, _mock_vol):
        """云上无地址时不探查，ipv6_disabled 为 None。"""
        r = self.client.get(f"/api/instances/{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["ipv6_addresses"], [])
        self.assertIsNone(body["ipv6_disabled"])


if __name__ == "__main__":
    unittest.main()
