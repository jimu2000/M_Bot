#!/usr/bin/env python3
"""v2.43.22：巡检端口通用修复 + 区域文案 + 存量网络审计。

公开版不写死任何人的自定义端口：记录端口优先、成功回填、缺失
提示设置、失败冷却、跨区文案、inet dhcp+inet6 static 审计、
旧 ultimate cron 清理。占位 IP/OCID/端口（2222 为任意自定义示例）。
"""

import os
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import instance_credentials as ic  # noqa: E402

FAKE_OCID = "ocid1.instance.oc1..v24322test"
FAKE_IP = "203.0.113.60"
CUSTOM_PORT = 2222


class CredentialPortTests(unittest.TestCase):
    def setUp(self):
        fd, self.tmp_path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.tmp_path)
        self._patch = patch.object(ic, "CREDENTIALS_FILE", self.tmp_path)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self.addCleanup(lambda: os.path.exists(self.tmp_path)
                        and os.unlink(self.tmp_path))

    def test_save_without_port_preserves_recorded_port(self):
        ic.save_credential(FAKE_OCID, "pw-one", ip=FAKE_IP,
                           ssh_port=CUSTOM_PORT)
        # 补密码路径不传端口：不得把记录端口冲掉。
        ic.save_credential(FAKE_OCID, "pw-two")
        self.assertEqual(ic.get_ssh_port(FAKE_OCID), CUSTOM_PORT)
        self.assertEqual(ic.get_credential(FAKE_OCID)["ip"], FAKE_IP)

    def test_update_port_creates_entry_without_password(self):
        self.assertTrue(ic.update_credential_ssh_port(
            FAKE_OCID, CUSTOM_PORT, ip=FAKE_IP))
        self.assertEqual(ic.get_ssh_port(FAKE_OCID), CUSTOM_PORT)
        self.assertIsNone(ic.get_root_password(FAKE_OCID))

    def test_update_port_rejects_invalid(self):
        self.assertFalse(ic.update_credential_ssh_port(FAKE_OCID, 0))
        self.assertFalse(ic.update_credential_ssh_port(FAKE_OCID, 70000))
        self.assertIsNone(ic.get_ssh_port(FAKE_OCID))


class ConnectHostPortTests(unittest.TestCase):
    def _client(self, side_effect=None):
        client = MagicMock()
        if side_effect is not None:
            client.connect.side_effect = side_effect
        return client

    def test_success_backfills_actual_port(self):
        from tgbot import handlers_client as hc
        host = {"host": FAKE_IP, "port": 16789, "username": "root",
                "instance_id": FAKE_OCID, "recorded_ssh_port": None}
        first = self._client(socket.timeout("timed out"))
        second = self._client()
        with patch.object(hc.paramiko, "SSHClient",
                          side_effect=[first, second]), \
                patch("tgbot.instance_credentials."
                      "update_credential_ssh_port") as backfill:
            result = hc._connect_host(host)
        self.assertIs(result, second)
        # 试探顺序：默认端口 -> 22；成功端口 22 回填记录。
        self.assertEqual(first.connect.call_args.kwargs["port"], 16789)
        backfill.assert_called_once_with(FAKE_OCID, 22, ip=FAKE_IP)
        self.assertEqual(host["recorded_ssh_port"], 22)

    def test_recorded_custom_port_tried_first(self):
        from tgbot import handlers_client as hc
        host = {"host": FAKE_IP, "port": CUSTOM_PORT, "username": "root",
                "instance_id": FAKE_OCID,
                "recorded_ssh_port": CUSTOM_PORT}
        client = self._client()
        with patch.object(hc.paramiko, "SSHClient", return_value=client):
            hc._connect_host(host)
        self.assertEqual(client.connect.call_args.kwargs["port"],
                         CUSTOM_PORT)

    def test_missing_record_failure_hints_set_port(self):
        from tgbot import handlers_client as hc
        host = {"host": FAKE_IP, "port": 16789, "username": "root",
                "instance_id": FAKE_OCID, "recorded_ssh_port": None}
        clients = [self._client(socket.timeout("timed out")),
                   self._client(socket.timeout("timed out"))]
        with patch.object(hc.paramiko, "SSHClient", side_effect=clients):
            with self.assertRaises(hc.RemoteCommandError) as ctx:
                hc._connect_host(host)
        self.assertIn("未记录 SSH 端口", str(ctx.exception))
        self.assertIn("实例详情设置", str(ctx.exception))


class NotifyCooldownTests(unittest.TestCase):
    def test_same_signature_cooldown(self):
        from tgbot.watchdog_auto import should_notify_failure
        now = time.time()
        from datetime import datetime, timezone
        record = {"notify_signature": "boom",
                  "last_notified_at": datetime.fromtimestamp(
                      now - 60, timezone.utc).isoformat()}
        self.assertFalse(should_notify_failure(record, "boom", now))
        self.assertTrue(should_notify_failure(record, "other", now))
        old = {"notify_signature": "boom",
               "last_notified_at": datetime.fromtimestamp(
                   now - 7200, timezone.utc).isoformat()}
        self.assertTrue(should_notify_failure(old, "boom", now))


class RegionNotifyTests(unittest.TestCase):
    def _fmt(self, **kw):
        from tgbot.notify import fmt_boot_success
        return fmt_boot_success(
            "新加坡", "首尔", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_X", "public_ip": FAKE_IP, "attempts": 1,
              "elapsed_seconds": 60}],
            region_code="ap-seoul-1", **kw)

    def test_cross_region_annotated(self):
        text = self._fmt(home_region_code="ap-singapore-1")
        self.assertIn("home 区 ap-singapore-1", text)
        self.assertIn("ap-seoul-1", text)
        self.assertIn("跨区", text)

    def test_same_region_not_cross(self):
        text = self._fmt(home_region_code="ap-seoul-1")
        self.assertNotIn("跨区", text)


class NetworkAuditTests(unittest.TestCase):
    def test_conflict_detected(self):
        from tgbot.watchdog import parse_probe_output
        from tgbot.watchdog_auto import evaluate_probe
        status = parse_probe_output(
            "SCRIPT=1\nAUTO=1\nCRON=1\nSECURITY=1\nSECURITY_CRON=1\n"
            "SELFHEAL=1\nNET_DHCP=1\nNET_INET6_STATIC=1\n")
        self.assertTrue(status["network_conflict"])
        self.assertTrue(any("网络配置冲突" in i
                            for i in evaluate_probe(status)))

    def test_dual_static_not_conflict(self):
        from tgbot.watchdog import parse_probe_output
        status = parse_probe_output(
            "NET_DHCP=0\nNET_INET6_STATIC=1\n"
            "NET_NETWORKING_FAILED=0\nNET_DHCPCD=0\n")
        self.assertFalse(status["network_conflict"])

    def test_fix_command_backs_up_and_rewrites_auto(self):
        from tgbot.watchdog import fix_network_conflict_command
        cmd = fix_network_conflict_command()
        self.assertIn("interfaces.bak-", cmd)
        self.assertIn("inet6 auto", cmd)

    def test_install_cleans_old_ultimate_cron(self):
        from tgbot.watchdog import add_cron_command
        self.assertIn("oracle_traffic_ultimate", add_cron_command())


if __name__ == "__main__":
    unittest.main()


class SshPortDisplayTests(CredentialPortTests):
    def test_detail_edit_save_and_card_payload(self):
        from web.routes.instances import (
            SshPortBody, _recorded_ssh_port, get_instance_ssh_port,
            set_instance_ssh_port)
        self.assertIsNone(get_instance_ssh_port(FAKE_OCID)["ssh_port"])
        result = set_instance_ssh_port(
            FAKE_OCID, SshPortBody(ssh_port=CUSTOM_PORT))
        self.assertTrue(result["ok"])
        self.assertEqual(get_instance_ssh_port(FAKE_OCID)["ssh_port"],
                         CUSTOM_PORT)
        # 卡片 payload 同源读记录端口。
        self.assertEqual(_recorded_ssh_port(FAKE_OCID), CUSTOM_PORT)
        bad = set_instance_ssh_port(FAKE_OCID, SshPortBody(ssh_port=0))
        self.assertEqual(bad.status_code, 400)
