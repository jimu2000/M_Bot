#!/usr/bin/env python3
"""v2.37.0 F-1：死 TFTP 节点下线。

覆盖：默认无可用节点、netboot_guide() 的 tftp_server/tftp_available、
EFI 命令含 tftp 下载 + 执行 .efi（AMD/ARM）、架构过滤、MBOT_TFTP_NODE
只接受 IP 字面量（域名拒绝）、机器人文本无节点时不印死节点地址、
Web 接口原样透传新字段。

注意：oci.rescue 在 import 时读 MBOT_TFTP_NODE 决定默认节点列表，
改环境变量的用例必须 importlib.reload；用例结束时 reload 回环境
变量的当前状态，不留脏模块状态给别的测试文件。
"""

import importlib
import os
import unittest
from unittest.mock import patch

import oci.rescue
from oci.rescue import NETBOOT_EFI_COMMANDS, netboot_guide
from tgbot.rescue import format_netboot_text

FAKE_INSTANCE = "ocid1.instance.oc1..test237"
# 用户自备节点的测试值：TEST-NET-3 文档保留地址，非真实节点。
USER_NODE_IP = "203.0.113.55"
# 域名示例：通用占位域名，只用来验证“域名一律拒绝”，不是已死节点。
DOMAIN_EXAMPLE = "tftp.example.com"


def _reload_rescue():
    importlib.reload(oci.rescue)
    return oci.rescue


class _ReloadMixin:
    """改环境变量的用例：进出都 reload，保证模块状态跟环境一致。"""

    def reload_with_env(self, env):
        patcher = patch.dict(os.environ, env, clear=False)
        patcher.start()
        # addCleanup 按 LIFO 执行：先注册 reload、后注册 stop，
        # 退出时先恢复环境变量、再 reload，模块状态才干净。
        self.addCleanup(_reload_rescue)
        self.addCleanup(patcher.stop)
        return _reload_rescue()


class TestDefaultNoNodes(unittest.TestCase, _ReloadMixin):
    """默认（无 MBOT_TFTP_NODE）时没有任何默认 TFTP 节点。"""

    def test_default_nodes_empty(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MBOT_TFTP_NODE", None)
            module = _reload_rescue()
            self.addCleanup(_reload_rescue)
            self.assertEqual(module.NETBOOT_TFTP_NODES, [])

    def test_guide_unavailable_without_node(self):
        guide = netboot_guide(FAKE_INSTANCE, region="ap-singapore-1")
        self.assertIsNone(guide["tftp_server"])
        self.assertFalse(guide["tftp_available"])
        self.assertEqual(guide["tftp_nodes"], [])
        self.assertIn("当前无可用 TFTP 节点", guide["tftp_note"])
        self.assertIn("Netboot 向导暂不可用", guide["tftp_note"])
        self.assertIn("SFTP", guide["tftp_note"])
        self.assertIn("安全恢复", guide["tftp_note"])
        self.assertTrue(any("无可用 TFTP 节点" in p
                            for p in guide["prerequisites"]))


class TestEfiCommands(unittest.TestCase):
    """EFI 命令含 tftp 下载 + 执行 .efi，AMD 与 ARM 各一条。"""

    def test_constant_has_both_arch_download_and_run(self):
        self.assertIn("tftp <TFTP节点IP> netboot.xyz.efi",
                      NETBOOT_EFI_COMMANDS)
        self.assertIn("netboot.xyz.efi", NETBOOT_EFI_COMMANDS)
        self.assertIn("tftp <TFTP节点IP> netboot.xyz-arm64.efi",
                      NETBOOT_EFI_COMMANDS)
        self.assertIn("netboot.xyz-arm64.efi", NETBOOT_EFI_COMMANDS)
        # 命令里只有占位符，不写死任何真实节点 IP。
        joined = "\n".join(NETBOOT_EFI_COMMANDS)
        self.assertNotIn("203.0.113.", joined)

    def test_guide_unknown_arch_gives_both_with_note(self):
        guide = netboot_guide(FAKE_INSTANCE)
        self.assertIn("tftp <TFTP节点IP> netboot.xyz.efi",
                      guide["efi_commands"])
        self.assertIn("tftp <TFTP节点IP> netboot.xyz-arm64.efi",
                      guide["efi_commands"])
        self.assertIn("二选一", guide["efi_arch_note"])
        self.assertIn("先按上面的 EFI 命令用 tftp 下载",
                      guide["menu_steps"][0]["text"])

    def test_guide_arm_arch_only_arm64(self):
        guide = netboot_guide(FAKE_INSTANCE, arch="arm")
        joined = "\n".join(guide["efi_commands"])
        self.assertIn("tftp <TFTP节点IP> netboot.xyz-arm64.efi",
                      guide["efi_commands"])
        self.assertIn("netboot.xyz-arm64.efi", guide["efi_commands"])
        self.assertNotIn("netboot.xyz.efi", joined)
        self.assertEqual(guide["efi_arch_note"], "")

    def test_guide_amd_arch_only_amd(self):
        guide = netboot_guide(FAKE_INSTANCE, arch="amd")
        self.assertIn("tftp <TFTP节点IP> netboot.xyz.efi",
                      guide["efi_commands"])
        self.assertNotIn("arm64", "\n".join(guide["efi_commands"]))
        self.assertEqual(guide["efi_arch_note"], "")

    def test_guide_shape_inference(self):
        arm_guide = netboot_guide(FAKE_INSTANCE,
                                  shape="VM.Standard.A1.Flex")
        self.assertIn("netboot.xyz-arm64.efi",
                      "\n".join(arm_guide["efi_commands"]))
        self.assertNotIn("arm64", "\n".join(
            netboot_guide(FAKE_INSTANCE,
                          shape="VM.Standard.E2.1.Micro")
            ["efi_commands"]))


class TestEnvNode(unittest.TestCase, _ReloadMixin):
    """MBOT_TFTP_NODE：合法 IP 可用，域名一律拒绝。"""

    def test_valid_ip_node_is_used(self):
        module = self.reload_with_env({"MBOT_TFTP_NODE": USER_NODE_IP})
        self.assertEqual(module.NETBOOT_TFTP_NODES,
                         [{"label": "自备节点", "host": USER_NODE_IP}])
        guide = module.netboot_guide(FAKE_INSTANCE)
        self.assertTrue(guide["tftp_available"])
        self.assertEqual(guide["tftp_server"], USER_NODE_IP)
        # 有节点时 EFI 命令里的占位符换成真实节点 IP。
        self.assertIn(f"tftp {USER_NODE_IP} netboot.xyz.efi",
                      guide["efi_commands"])
        self.assertNotIn("<TFTP节点IP>",
                         "\n".join(guide["efi_commands"]))

    def test_domain_node_is_rejected(self):
        module = self.reload_with_env(
            {"MBOT_TFTP_NODE": DOMAIN_EXAMPLE})
        self.assertEqual(module.NETBOOT_TFTP_NODES, [])
        guide = module.netboot_guide(FAKE_INSTANCE)
        self.assertIsNone(guide["tftp_server"])
        self.assertFalse(guide["tftp_available"])

    def test_garbage_node_is_rejected(self):
        module = self.reload_with_env(
            {"MBOT_TFTP_NODE": "not an ip at all"})
        self.assertEqual(module.NETBOOT_TFTP_NODES, [])

    def test_tftp_server_param_domain_rejected(self):
        guide = netboot_guide(FAKE_INSTANCE, tftp_server=DOMAIN_EXAMPLE)
        self.assertIsNone(guide["tftp_server"])
        self.assertFalse(guide["tftp_available"])

    def test_tftp_server_param_ip_accepted(self):
        guide = netboot_guide(FAKE_INSTANCE, tftp_server=USER_NODE_IP)
        self.assertTrue(guide["tftp_available"])
        self.assertEqual(guide["tftp_server"], USER_NODE_IP)


class TestBotText(unittest.TestCase, _ReloadMixin):
    """机器人文本：无节点时不印死节点地址，有节点时照常显示。"""

    def test_no_node_text_has_unavailable_note(self):
        text = format_netboot_text(netboot_guide(FAKE_INSTANCE))
        self.assertIn("当前无可用 TFTP 节点", text)
        self.assertIn("Netboot 向导暂不可用", text)
        self.assertIn("tftp <TFTP节点IP> netboot.xyz.efi", text)
        self.assertIn("netboot.xyz-arm64.efi", text)
        self.assertNotIn("203.0.113.10", text)

    def test_with_node_text_shows_node(self):
        module = self.reload_with_env({"MBOT_TFTP_NODE": USER_NODE_IP})
        text = format_netboot_text(module.netboot_guide(FAKE_INSTANCE))
        self.assertIn(f"TFTP 节点：{USER_NODE_IP}", text)
        self.assertNotIn("当前无可用 TFTP 节点", text)


class TestWebPassthrough(unittest.TestCase):
    """Web 接口原样透传 netboot_guide() 的新字段。"""

    def test_endpoint_returns_new_fields(self):
        from web.routes.rescue import netboot_guide_endpoint

        body = netboot_guide_endpoint(instance_id=FAKE_INSTANCE,
                                      region=None, tftp_server=None)
        self.assertTrue(body["ok"])
        self.assertIsNone(body["tftp_server"])
        self.assertFalse(body["tftp_available"])
        self.assertIn("当前无可用 TFTP 节点", body["tftp_note"])
        self.assertIn("tftp <TFTP节点IP> netboot.xyz.efi",
                      body["efi_commands"])


if __name__ == "__main__":
    unittest.main()
