#!/usr/bin/env python3
"""I 组（实例侧脚本跨发行版审计）新增测试。

覆盖点：
  - scripts/dd_security.sh：无 grep -P、SSH 端口识别含 drop-in、
    装包清单含 cron/iptables/iproute2、unattended-upgrades 与
    fail2ban 的失败不拖垮后续步骤、BBR 模块写 systemd 通用位置。
  - scripts/nginx-auto-update.sh：仓库按 ID 分支（debian/ubuntu）、
    Coraza 包缺失时只升 nginx、gpg 缺失明确报错。
  - scripts/xray-auto-update.sh：无发行版专属假设。
  - scripts/oracle_traffic_guard.py：sshd -T 优先于文件、drop-in
    优先于主文件、纯 IPv6 下 IP/地理仍能查、无 iptables 时熔断
    fail-closed（不写状态、不下 DROP）。
  - scripts/oracle_traffic_ultimate.py：同款镜像修法（drop-in、
    网卡识别、fail-closed）。
  - tgbot/monitoring.py：包管理器按 /etc/os-release 分支、熔断命令
    无 iptables 时报 GUARD-NO-IPTABLES、SSH 端口探测含 sshd -T。
  - tgbot/boot_form.py：cloud-init 里 ssh/sshd 两个服务名都试（回归）。
"""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from oci.dd_init import DD_SSH_PORT

DD_SECURITY = os.path.join(ROOT, "scripts", "dd_security.sh")
NGINX_UPD = os.path.join(ROOT, "scripts", "nginx-auto-update.sh")
XRAY_UPD = os.path.join(ROOT, "scripts", "xray-auto-update.sh")
GUARD_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_guard.py")
ULTIMATE_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_ultimate.py")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _load_py(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            returncode=0, stdout="default via 10.0.0.1 dev eth0\n",
            stderr="")
        spec.loader.exec_module(module)
    return module


def _extract_shell_function(text, name):
    """从 shell 脚本里抠出一个函数定义（到下一个顶层 ^} 为止）。"""
    start = text.index(name + "() {")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


class TestDdSecurityScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(DD_SECURITY)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", DD_SECURITY]).returncode
        self.assertEqual(rc, 0)

    def test_no_grep_pcre(self):
        # grep -P 只在 GNU grep 上有：BusyBox/Alpine 等没有。
        # 只查非注释行（注释里提到“不用 grep -P”是说明文字）。
        code = "\n".join(
            line for line in self.text.splitlines()
            if not line.strip().startswith("#"))
        self.assertNotIn("grep -oP", code)
        self.assertNotRegex(code, r"grep\s+[^|]*-P\b")

    def test_ssh_port_detection_reads_dropins(self):
        self.assertIn("sshd_config.d", self.text)
        self.assertIn("sshd -T", self.text)
        self.assertIn("awk '/sshd/", self.text)

    def test_detect_ssh_port_live_with_stubs(self):
        """真跑 detect_ssh_port：桩 ss/sshd 决定返回值。"""
        fn = _extract_shell_function(self.text, "detect_ssh_port")
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        with open(os.path.join(stub, "ss"), "w") as f:
            f.write("#!/bin/sh\n"
                    f"echo 'LISTEN 0 128 0.0.0.0:{DD_SSH_PORT} 0.0.0.0:* "
                    "users:((\"sshd\",pid=1,fd=3))'\n")
        with open(os.path.join(stub, "sshd"), "w") as f:
            f.write("#!/bin/sh\necho 'port 2222'\n")
        for name in ("ss", "sshd"):
            os.chmod(os.path.join(stub, name), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin")
        # 1. ss 监听端口优先。
        out = subprocess.run(
            ["bash", "-c", fn + "\ndetect_ssh_port"],
            capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), str(DD_SSH_PORT))
        # 2. ss 无输出时 sshd -T 接管。
        with open(os.path.join(stub, "ss"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        out = subprocess.run(
            ["bash", "-c", fn + "\ndetect_ssh_port"],
            capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), "2222")

    def test_install_list_covers_cross_distro_prereqs(self):
        # cron（最小化镜像可能没装，后面 crontab 要用）、iptables
        # （fail2ban 与看门狗熔断）、iproute2（ss/ip/tc）。
        m = re.search(r"apt-get install -y ([^\n]+)", self.text)
        self.assertIsNotNone(m)
        for pkg in ("cron", "iptables", "iproute2", "fail2ban",
                    "unattended-upgrades", "rkhunter", "vnstat"):
            self.assertIn(pkg, m.group(1))

    def test_unattended_upgrades_guarded_and_timers_enabled(self):
        self.assertIn('[ -f "$UUA_CONF" ]', self.text)
        self.assertIn("apt-daily.timer", self.text)
        self.assertIn("apt-daily-upgrade.timer", self.text)
        self.assertIn("systemctl restart unattended-upgrades 2>/dev/null ||",
                      self.text)

    def test_fail2ban_failure_does_not_abort_script(self):
        self.assertIn("systemctl restart fail2ban ||", self.text)

    def test_bbr_module_persisted_to_systemd_location(self):
        self.assertIn("/etc/modules-load.d/mbot-bbr.conf", self.text)
        # 旧的 /etc/modules 只在文件存在时才追加（非 Debian 系不建）。
        self.assertIn('[ -f /etc/modules ]', self.text)

    def test_wait_for_apt_survives_missing_fuser(self):
        self.assertIn("command -v fuser", self.text)


class TestNginxAutoUpdateScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(NGINX_UPD)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", NGINX_UPD]).returncode
        self.assertEqual(rc, 0)

    def test_repo_branches_on_os_id(self):
        # 以前写死 .../packages/mainline/debian，Ubuntu 机器会把 noble
        # 写进 debian 仓库行，apt update 直接 404。
        self.assertIn("https://nginx.org/packages/mainline/debian",
                      self.text)
        self.assertIn("https://nginx.org/packages/mainline/ubuntu",
                      self.text)
        self.assertIn('case "$OS_ID" in', self.text)
        self.assertNotRegex(self.text, r'REPO_URL="https://nginx\.org'
                            r'/packages/mainline/debian"\s*$')

    def test_unsupported_distro_skips_without_writing_repo(self):
        self.assertIn("SKIP: 不支持的发行版", self.text)

    def test_coraza_only_upgraded_when_available(self):
        self.assertIn("apt-cache policy libnginx-mod-http-coraza",
                      self.text)
        self.assertIn("CORAZA_PKGS", self.text)
        self.assertIn("只升级 nginx", self.text)

    def test_missing_gpg_fails_loudly(self):
        self.assertIn("command -v gpg", self.text)


class TestXrayAutoUpdateScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(XRAY_UPD)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", XRAY_UPD]).returncode
        self.assertEqual(rc, 0)

    def test_no_distro_specific_assumptions(self):
        # 只用 curl/unzip|python3/sha256sum/systemctl，全发行版通用。
        self.assertNotIn("apt-get", self.text)
        self.assertNotIn("os-release", self.text)
        self.assertNotIn("grep -oP", self.text)


class TestGuardSshPortDetection(unittest.TestCase):
    """oracle_traffic_guard.py：sshd -T 与 drop-in。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")

    def test_sshd_t_beats_config_file(self):
        def fake_run(argv):
            if argv[0] == "ss":
                return 1, "", ""
            if argv[0] == "sshd":
                return 0, "port 2022\n", ""
            return 1, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            self.assertEqual(self.mod.detect_ssh_port(), 2022)

    def test_dropin_beats_main_config(self):
        real_open = open
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 3333\n")
            dropin = f.name
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 2222\n")
            main = f.name
        try:
            fake_glob = MagicMock()
            fake_glob.glob.return_value = [dropin]

            def fake_open(path, **kw):
                if path == dropin:
                    return real_open(dropin, **kw)
                if path == "/etc/ssh/sshd_config":
                    return real_open(main, **kw)
                return real_open(path, **kw)

            with patch.object(self.mod, "run_cmd_argv",
                              return_value=(1, "", "")), \
                    patch.object(self.mod, "glob", fake_glob), \
                    patch("builtins.open", side_effect=fake_open):
                self.assertEqual(self.mod.detect_ssh_port(), 3333)
        finally:
            os.unlink(dropin)
            os.unlink(main)


class TestGuardIpv6OnlyGeo(unittest.TestCase):
    """oracle_traffic_guard.py：纯 IPv6 主机上 -4 失败要回落。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")

    def test_ip_lookup_falls_back_without_dash4(self):
        calls = []

        def fake_run(argv):
            calls.append(argv)
            if "-4" in argv:
                return 1, "", ""
            if argv[-1] == "https://api.ipify.org":
                return 0, "2001:db8::1", ""
            if "geoip" in argv[-1]:
                return 0, '{"country": "Singapore", "city": "Singapore"}', ""
            return 1, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            ip, geo = self.mod.get_ip_and_geo()
        self.assertEqual(ip, "2001:db8::1")
        self.assertIn("Singapore", geo)
        self.assertTrue(any("-4" not in c for c in calls))


class TestGuardFailClosed(unittest.TestCase):
    """oracle_traffic_guard.py：无 iptables 时熔断拒绝生效。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._dir_patch = patch.object(
            self.mod, "STATE_DIR", self._tmp.name)
        self._dir_patch.start()
        self.addCleanup(self._dir_patch.stop)
        self._state_patch = patch.object(
            self.mod, "CIRCUIT_STATE_FILE",
            os.path.join(self._tmp.name, "circuit_broken"))
        self._state_patch.start()
        self.addCleanup(self._state_patch.stop)

    def test_ensure_chain_false_when_iptables_missing(self):
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(127, "", "not found")):
            self.assertFalse(self.mod.ensure_chain())
            self.assertFalse(self.mod.ensure_chain6())

    def test_ensure_chain_true_when_commands_succeed(self):
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(0, "", "")):
            self.assertTrue(self.mod.ensure_chain())
            self.assertTrue(self.mod.ensure_chain6())

    def test_trip_refuses_without_iptables(self):
        commands = []
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=lambda a: (127, "", "not found")
                          if a[0] in ("iptables", "ip6tables")
                          else (0, "", "")), \
                patch.object(self.mod, "send_bark_notification") as bark:
            result = self.mod.trip_circuit_breaker("测试")
        self.assertFalse(result)
        # 没下任何 DROP，也没写熔断状态文件，不谎报已熔断。
        self.assertFalse(os.path.exists(
            os.path.join(self._tmp.name, "circuit_broken")))
        bark.assert_not_called()

    def test_trip_still_works_with_iptables(self):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port",
                             return_value=DD_SSH_PORT), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"):
            self.assertTrue(self.mod.trip_circuit_breaker("测试"))
        self.assertTrue(any(c[-2:] == ["-j", "DROP"] for c in commands))

    def test_firewall_backend_reports_missing(self):
        with patch("shutil.which", return_value=None):
            self.assertIsNone(self.mod.firewall_backend())
        with patch("shutil.which", return_value="/usr/sbin/iptables"):
            self.assertEqual(self.mod.firewall_backend(), "iptables")

    def test_check_traffic_skips_trip_without_chain(self):
        state_file = os.path.join(self._tmp.name, "state.json")
        with patch.object(self.mod, "STATE_FILE", state_file), \
                patch.object(self.mod, "get_monthly_tx_bytes",
                             return_value=int(250 * (1024 ** 3))), \
                patch.object(self.mod, "OVER_LIMIT_MODE", 0), \
                patch.object(self.mod, "ensure_chain",
                             return_value=False), \
                patch.object(self.mod, "ensure_chain6",
                             return_value=False), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 250.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch.object(self.mod, "trip_circuit_breaker") as trip:
            self.mod.check_traffic()
        trip.assert_not_called()


class TestUltimateMirrorsGuardFixes(unittest.TestCase):
    """oracle_traffic_ultimate.py（DD 实际上传的副本）：同款修法。"""

    def setUp(self):
        self.mod = _load_py(ULTIMATE_PATH, "ultimate_xdistro_tpl")

    def test_dropin_beats_main_config(self):
        real_open = open
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 3333\n")
            dropin = f.name
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 2222\n")
            main = f.name
        try:
            fake_glob = MagicMock()
            fake_glob.glob.return_value = [dropin]

            def fake_run(argv, **kwargs):
                result = MagicMock()
                result.returncode = 1
                result.stdout = ""
                result.stderr = ""
                return result

            def fake_open(path, **kw):
                if path == dropin:
                    return real_open(dropin, **kw)
                if path == "/etc/ssh/sshd_config":
                    return real_open(main, **kw)
                return real_open(path, **kw)

            with patch("subprocess.run", side_effect=fake_run), \
                    patch.object(self.mod, "glob", fake_glob), \
                    patch("builtins.open", side_effect=fake_open):
                self.assertEqual(self.mod._detect_ssh_port(), 3333)
        finally:
            os.unlink(dropin)
            os.unlink(main)

    def test_iface_falls_back_to_eth0_not_ens3(self):
        with patch.object(self.mod, "run_cmd",
                          return_value=(1, "", "")), \
                patch.object(self.mod.os.path, "exists",
                             return_value=False):
            self.assertEqual(self.mod.get_active_iface(), "eth0")

    def test_trip_refuses_without_iptables(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(self.mod, "STATE_DIR", tmp.name), \
                patch.object(self.mod, "CIRCUIT_STATE_FILE",
                             os.path.join(tmp.name, "circuit_broken")), \
                patch.object(self.mod, "run_cmd",
                             return_value=(127, "", "not found")), \
                patch.object(self.mod, "send_bark_notification") as bark:
            self.assertFalse(self.mod.trip_circuit_breaker("测试"))
        self.assertFalse(os.path.exists(
            os.path.join(tmp.name, "circuit_broken")))
        bark.assert_not_called()


class TestMonitoringCrossDistro(unittest.TestCase):

    def test_ensure_vnstat_branches_on_os_release(self):
        from tgbot import monitoring as mon
        cmd = mon.guard_ensure_vnstat_command()
        # 旧断言保留：apt 分支原文一个不少。
        self.assertIn("command -v", cmd)
        self.assertIn("vnstat python3 curl", cmd)
        self.assertIn("exit 0", cmd)
        self.assertIn("DEBIAN_FRONTEND=noninteractive apt-get update", cmd)
        self.assertIn("apt-get install -y vnstat python3 curl", cmd)
        self.assertIn("systemctl enable --now vnstat", cmd)
        # 新分支：按 ID/ID_LIKE 选包管理器，未知发行版明确报错。
        self.assertIn("/etc/os-release", cmd)
        self.assertIn("*debian*)", cmd)
        self.assertIn("dnf install -y vnstat python3 curl", cmd)
        self.assertIn("pacman -Sy --noconfirm vnstat python curl", cmd)
        self.assertIn("zypper --non-interactive install -y", cmd)
        self.assertIn("GUARD-ERROR unsupported-distro", cmd)

    def test_block_command_reports_missing_iptables(self):
        from tgbot import monitoring as mon
        cmd = mon.guard_block_command()
        self.assertIn("GUARD-NO-IPTABLES", cmd)
        self.assertIn("command -v iptables", cmd)
        # 旧断言保留。
        self.assertIn("TRAFFIC_GUARD", cmd)
        self.assertIn('--sport "$SSH_PORT"', cmd)
        self.assertIn('-o "$IF" -j DROP', cmd)
        self.assertIn("GUARD-BLOCKED", cmd)

    def test_ssh_port_detect_uses_sshd_t_and_dropins(self):
        from tgbot import monitoring as mon
        self.assertIn("sshd -T", mon._GUARD_SSH_PORT_DETECT)
        self.assertIn("/etc/ssh/sshd_config.d/*.conf",
                      mon._GUARD_SSH_PORT_DETECT)


class TestBootFormCloudInitDualSshService(unittest.TestCase):
    """cloud-init 的 runcmd 里 ssh/sshd 两个服务名都试（回归）。"""

    def test_reload_tries_both_service_names(self):
        from tgbot import boot_form as bf
        data = bf.build_user_data("Ab1!xxxx", None)
        self.assertIn("systemctl reload ssh || systemctl reload sshd",
                      data)


if __name__ == "__main__":
    unittest.main()
