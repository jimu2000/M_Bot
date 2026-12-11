#!/usr/bin/env python3
"""v2.43.21：看门狗密钥自动确认、新建自动安装、定时任务防篡改、
守护密钥本机独立生成。"""

import os
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from unittest import mock

from tgbot import config as bot_config
from tgbot.cpu_model import host_for_ip
from tgbot.guard_key import ensure_guard_ssh_key, guard_key_label
from tgbot.handlers_client import HostKeyPendingError
from tgbot.watchdog import guard_status_label, parse_probe_output
from tgbot.watchdog_auto import (evaluate_probe, get_status,
                                 run_auto_install, status_labels)
from web import ssh as web_ssh

HEALTHY = (
    "SCRIPT=1\nAUTO=1\nCRON=1\nSYSTEMD=1\nTIMER=1\nDISABLED=0\n"
    "SECURITY=1\nSECURITY_CRON=1\nSECURITY_TIMER=1\nSELFHEAL=1\n"
    "SHA=aaa\nBASE_SHA=aaa\nSECURITY_SHA=bbb\nBASE_SECURITY_SHA=bbb\n"
    "SELFHEAL_SHA=ccc\nBASE_SELFHEAL_SHA=ccc\nMODE=0\n")


class FakeKey:
    def get_name(self):
        return "ssh-ed25519"

    def asbytes(self):
        return b"fake-key-bytes"


class TestHostKeyAutoTrust(unittest.TestCase):
    def test_guard_host_carries_auto_trust_flag(self):
        with mock.patch.object(bot_config, "GUARD_SSH_KEY", "/tmp/k"):
            host = host_for_ip("203.0.113.39")
        self.assertTrue(host["auto_trust_unknown_host_key"])

    def test_unknown_auto_recorded_on_guard_path(self):
        policy = web_ssh.ConfirmingHostKeyPolicy(
            "203.0.113.39", 16789, auto_trust_unknown=True)
        with mock.patch.object(web_ssh, "get_expected_host_key",
                               return_value=None), \
                mock.patch.object(web_ssh, "_write_known_host") as write, \
                mock.patch.object(web_ssh, "host_key_fingerprint",
                                  return_value=("SHA256:abc", "aa:bb")):
            policy.missing_host_key(None, "h", FakeKey())
        write.assert_called_once()

    def test_unknown_manual_path_still_blocked(self):
        policy = web_ssh.ConfirmingHostKeyPolicy("203.0.113.39", 16789)
        with mock.patch.object(web_ssh, "get_expected_host_key",
                               return_value=None), \
                mock.patch.object(web_ssh, "_record_pending_host_key"), \
                mock.patch.object(web_ssh, "host_key_fingerprint",
                                  return_value=("SHA256:abc", "aa:bb")):
            with self.assertRaises(web_ssh.UnknownHostKeyError):
                policy.missing_host_key(None, "h", FakeKey())

    def test_expected_mismatch_blocked_even_on_guard_path(self):
        policy = web_ssh.ConfirmingHostKeyPolicy(
            "203.0.113.39", 16789, auto_trust_unknown=True)
        with mock.patch.object(
                web_ssh, "get_expected_host_key",
                return_value={"fingerprint": "SHA256:expected"}), \
                mock.patch.object(web_ssh, "_write_known_host") as write, \
                mock.patch.object(web_ssh, "host_key_fingerprint",
                                  return_value=("SHA256:other", "aa:bb")):
            with self.assertRaises(web_ssh.HostKeyChangedError):
                policy.missing_host_key(None, "h", FakeKey())
        write.assert_not_called()


class TestGuardKey(unittest.TestCase):
    def test_generate_no_overwrite_and_permissions(self):
        # ensure 会回填全局 GUARD_SSH_KEY，测试须恢复，防污染巡检等
        # 依赖“未配置”状态的后续测试。
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(bot_config, "GUARD_SSH_KEY", ""), \
                mock.patch.dict(os.environ, {}, clear=False):
            path = os.path.join(tmp, ".ssh", "mbot_guard")
            configured, generated, _ = ensure_guard_ssh_key(path)
            self.assertTrue(configured)
            self.assertTrue(generated)
            self.assertEqual(
                stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode),
                0o700)
            with open(path, encoding="utf-8") as f:
                first = f.read()
            configured, generated, _ = ensure_guard_ssh_key(path)
            self.assertTrue(configured)
            self.assertFalse(generated)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), first)
            self.assertIn("已配置", guard_key_label("zh"))
            self.assertIn("configured", guard_key_label("en"))


class TestAutoInstall(unittest.TestCase):
    def test_cross_region_success_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            status_path = os.path.join(tmp, "status.json")
            record = run_auto_install(
                "ocid1.instance.test", "203.0.113.39", "ARM_test",
                "ap-seoul-1", attempts=1,
                install_fn=lambda host: {"action": "installed"},
                host_fn=lambda ip: {"host": ip},
                notify_fn=lambda *a, **k: None,
                status_path=status_path)
            self.assertEqual(record["state"], "enabled")
            self.assertEqual(record["region"], "ap-seoul-1")
            labels = status_labels(get_status(
                "ocid1.instance.test", path=status_path))
            self.assertIn("已开启", labels["label_zh"])
            self.assertIn("enabled", labels["label_en"])

    def test_failure_recorded_with_reason_and_notified(self):
        with tempfile.TemporaryDirectory() as tmp:
            status_path = os.path.join(tmp, "status.json")
            notified = []
            def boom(host):
                raise RuntimeError("SSH 认证失败：守护公钥未装")
            record = run_auto_install(
                "ocid1.instance.test", "203.0.113.40", "ARM_test",
                "ap-seoul-1", attempts=2, interval=0,
                install_fn=boom, host_fn=lambda ip: {"host": ip},
                notify_fn=lambda *a, **k: notified.append(a),
                sleep_fn=lambda _s: None, status_path=status_path)
            self.assertEqual(record["state"], "failed")
            self.assertIn("守护公钥未装", record["error"])
            self.assertEqual(len(notified), 1)
            labels = status_labels(record)
            self.assertIn("自动安装失败", labels["label_zh"])
            self.assertIn("守护公钥未装", labels["label_zh"])

    def test_host_key_changed_fails_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            def changed(host):
                calls.append(1)
                raise HostKeyPendingError(
                    "203.0.113.41", 16789, "SHA256:x", "ssh-ed25519",
                    changed=True)
            record = run_auto_install(
                "ocid1.instance.test", "203.0.113.41", "ARM_test",
                "ap-seoul-1", attempts=5, interval=0,
                install_fn=changed, host_fn=lambda ip: {"host": ip},
                notify_fn=lambda *a, **k: None,
                sleep_fn=lambda _s: None,
                status_path=os.path.join(tmp, "s.json"))
            self.assertEqual(len(calls), 1)
            self.assertIn("主机密钥已变更", record["error"])


class TestProbeAndPatrol(unittest.TestCase):
    def test_healthy(self):
        status = parse_probe_output(HEALTHY)
        self.assertTrue(status["healthy"])
        self.assertEqual(evaluate_probe(status), [])

    def test_cron_deleted_is_issue_and_degraded(self):
        status = parse_probe_output(HEALTHY.replace("CRON=1", "CRON=0"))
        self.assertTrue(status["enabled"])  # timer 还在
        self.assertTrue(status["degraded"])
        self.assertTrue(any("cron" in i for i in evaluate_probe(status)))

    def test_tampered_script_detected(self):
        status = parse_probe_output(HEALTHY.replace("\nSHA=aaa", "\nSHA=evil"))
        self.assertTrue(status["tampered"])
        self.assertIn("被篡改", guard_status_label(status))
        self.assertIn("tampered", guard_status_label(status, "en"))

    def test_not_installed_issue(self):
        status = parse_probe_output("SCRIPT=0\nCRON=0\n")
        self.assertTrue(any("未安装" in i for i in evaluate_probe(status)))

    def test_disabled_by_user_no_issue(self):
        status = parse_probe_output(
            HEALTHY.replace("DISABLED=0", "DISABLED=1")
                   .replace("CRON=1", "CRON=0")
                   .replace("TIMER=1", "TIMER=0"))
        self.assertEqual(evaluate_probe(status), [])


class TestSelfhealScript(unittest.TestCase):
    """真跑 mbot_guard_selfheal.sh（假 crontab/systemctl，临时目录）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.bin_dir = os.path.join(root, "bin")
        self.backup_dir = os.path.join(root, "backup")
        self.state_dir = os.path.join(root, "state")
        self.systemd_dir = os.path.join(root, "systemd")
        for d in (self.bin_dir, self.state_dir, self.systemd_dir):
            os.makedirs(d)
        for name in ("oracle_traffic_guard.py", "vps_security_guard.sh"):
            with open(os.path.join(self.bin_dir, name), "w") as f:
                f.write(f"# official {name}\n")
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(repo, "scripts",
                               "mbot_guard_selfheal.sh")) as f:
            selfheal = f.read()
        self.selfheal_path = os.path.join(
            self.bin_dir, "mbot_guard_selfheal.sh")
        with open(self.selfheal_path, "w") as f:
            f.write(selfheal)
        # 假 crontab：-l 读文件，- 从 stdin 写文件
        self.cron_file = os.path.join(root, "crontab.txt")
        self.fake_crontab = os.path.join(root, "fake-crontab")
        with open(self.fake_crontab, "w") as f:
            f.write("#!/bin/bash\n"
                    f'if [ "$1" = "-l" ]; then cat "{self.cron_file}" '
                    "2>/dev/null || exit 1; "
                    f'else cat > "{self.cron_file}"; fi\n')
        # 假 systemctl：状态文件表示 timer enabled+active
        self.timer_state = os.path.join(root, "timers")
        os.makedirs(self.timer_state)
        self.fake_systemctl = os.path.join(root, "fake-systemctl")
        with open(self.fake_systemctl, "w") as f:
            f.write("#!/bin/bash\n"
                    'case "$1" in\n'
                    '  is-enabled|is-active) '
                    f'[ -f "{self.timer_state}/$3" ] ;;\n'
                    f'  enable) touch "{self.timer_state}/$3" ;;\n'
                    f'  disable) rm -f "{self.timer_state}/$3" ;;\n'
                    "  daemon-reload) true ;;\n"
                    "esac\n")
        os.chmod(self.fake_crontab, 0o755)
        os.chmod(self.fake_systemctl, 0o755)
        self.env = dict(os.environ)
        self.env.update({
            "MBOT_GUARD_BIN_DIR": self.bin_dir,
            "MBOT_GUARD_BACKUP_DIR": self.backup_dir,
            "MBOT_GUARD_STATE_DIR": self.state_dir,
            "MBOT_GUARD_SYSTEMD_DIR": self.systemd_dir,
            "MBOT_GUARD_CRONTAB_CMD": self.fake_crontab,
            "MBOT_GUARD_SYSTEMCTL_CMD": self.fake_systemctl,
            "MBOT_GUARD_SYSTEMD_AVAILABLE": "1",
            "MBOT_GUARD_BARK_CONFIG_FILE": os.path.join(root, "no-bark"),
            "MBOT_WATCHDOG_DISABLED_MARKER": os.path.join(root, "disabled"),
        })

    def tearDown(self):
        # 备份目录 555/文件 444，清理前放开
        subprocess.run(["chmod", "-R", "u+w", self.tmp.name],
                       capture_output=True)
        self.tmp.cleanup()

    def run_selfheal(self, *args):
        return subprocess.run(
            ["/bin/bash", self.selfheal_path, *args],
            capture_output=True, text=True, env=self.env, timeout=60)

    def cron_text(self):
        with open(self.cron_file) as f:
            return f.read()

    def test_install_then_cron_deleted_restored_by_timer_path(self):
        result = self.run_selfheal("--install")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("oracle_traffic_guard.py check", self.cron_text())
        self.assertIn("vps_security_guard.sh", self.cron_text())
        self.assertTrue(os.path.isfile(os.path.join(
            self.timer_state, "mbot-traffic-guard.timer")))
        # 模拟挖矿删掉看门狗 cron 条目，timer 触发自检恢复
        lines = [l for l in self.cron_text().splitlines()
                 if "oracle_traffic_guard" not in l]
        with open(self.cron_file, "w") as f:
            f.write("\n".join(lines) + "\n")
        result = self.run_selfheal()
        self.assertIn("oracle_traffic_guard.py check", self.cron_text())
        self.assertIn("疑似篡改", result.stdout)

    def test_timer_disabled_restored_by_cron_path(self):
        self.run_selfheal("--install")
        os.unlink(os.path.join(self.timer_state,
                               "mbot-security-guard.timer"))
        result = self.run_selfheal()
        self.assertTrue(os.path.isfile(os.path.join(
            self.timer_state, "mbot-security-guard.timer")))
        self.assertIn("疑似篡改", result.stdout)

    def test_tampered_script_restored_from_backup(self):
        self.run_selfheal("--install")
        target = os.path.join(self.bin_dir, "oracle_traffic_guard.py")
        with open(target, "w") as f:
            f.write("# evil miner\n")
        result = self.run_selfheal()
        with open(target) as f:
            self.assertIn("official", f.read())
        self.assertIn("疑似篡改", result.stdout)

    def test_systemd_unavailable_degrades_explicitly(self):
        self.env["MBOT_GUARD_SYSTEMD_AVAILABLE"] = "0"
        result = self.run_selfheal("--install")
        self.assertEqual(result.returncode, 0, result.stdout)
        with open(os.path.join(self.state_dir, "systemd_state")) as f:
            self.assertIn("degraded", f.read())
        self.assertIn("oracle_traffic_guard.py check", self.cron_text())


if __name__ == "__main__":
    unittest.main()


class CpuModelFixTests(unittest.TestCase):
    """CPU 型号：记录端口优先、失败原因显示、密钥变更阻断。"""

    def test_recorded_port_wins(self):
        from tgbot import cpu_model
        with patch.object(cpu_model.bot_config, "GUARD_SSH_KEY",
                          "/tmp/k"), \
                patch("tgbot.instance_credentials.get_ssh_port",
                      return_value=14422):
            host = cpu_model.host_for_ip("203.0.113.50", "ocid1.x")
        self.assertEqual(host["port"], 14422)
        self.assertTrue(host["auto_trust_unknown_host_key"])

    def test_default_port_without_record(self):
        from tgbot import cpu_model
        with patch.object(cpu_model.bot_config, "GUARD_SSH_KEY",
                          "/tmp/k"), \
                patch("tgbot.instance_credentials.get_ssh_port",
                      return_value=None):
            host = cpu_model.host_for_ip("203.0.113.51", "ocid1.y")
        self.assertEqual(host["port"], cpu_model.bot_config.GUARD_SSH_PORT)

    def test_fetch_error_real_reason(self):
        from tgbot.cpu_model import (cpu_error_labels,
                                     fetch_cpu_model_result)
        def boom(host, cmd, timeout=None):
            raise RuntimeError("主机密钥已变更，已阻断：203.0.113.52")
        model, error = fetch_cpu_model_result({"host": "x"}, boom)
        self.assertIsNone(model)
        self.assertIn("主机密钥已变更", error)
        zh, en = cpu_error_labels(error)
        self.assertIn("检测失败", zh)
        self.assertIn("detection failed", en)

    def test_fetch_command_failure_reason(self):
        from tgbot.cpu_model import fetch_cpu_model_result
        model, error = fetch_cpu_model_result(
            {"host": "x"}, lambda h, c, timeout=None: (1, "", "no lscpu"))
        self.assertIsNone(model)
        self.assertIn("exit 1", error)

    def test_bot_detail_shows_cpu_error(self):
        from tgbot.services import fmt_instance_detail
        inst = {"display-name": "ARM_test", "shape": "A1.Flex",
                "lifecycle-state": "RUNNING",
                "availability-domain": "AD-1",
                "time-created": "2026-12-12T00:05:05",
                "shape-config": {"ocpus": 1, "memory-in-gbs": 6}}
        text = fmt_instance_detail(inst, "203.0.113.53", None,
                                   cpu_error="SSH 连不上")
        self.assertIn("检测失败（SSH 连不上）", text)
        text_en = fmt_instance_detail(inst, "203.0.113.53", None,
                                      lang="en", cpu_error="timeout")
        self.assertIn("detection failed (timeout)", text_en)
