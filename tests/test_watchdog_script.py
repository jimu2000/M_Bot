#!/usr/bin/env python3
"""看门狗模板脚本（scripts/oracle_traffic_guard.py）测试。

模板是独立脚本（不 import 项目模块），用 importlib 按文件路径加载。
重点：SSH 端口自动识别三路回落、Bark 配置三级读取、熔断命令用识别
出的端口、模板里不能有写死的 Key 与端口。
"""

import importlib.util
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_guard.py")

sys.path.insert(0, ROOT)
from oci.dd_init import DD_SSH_PORT  # noqa: E402 - fake ss 输出里的默认端口


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "oracle_traffic_guard_tpl", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    # Loading runs ip route via get_active_iface, so mock the underlying subprocess.run call. 加载时 get_active_iface 会跑 ip route，mock 掉底层的 subprocess.run 调用。
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            returncode=0, stdout="default via 10.0.0.1 dev eth0\n", stderr="")
        spec.loader.exec_module(module)
    return module


class TestTemplateHasNoSecrets(unittest.TestCase):
    """模板不能含写死的 Key 与端口（公开仓库可直接发）。"""

    def setUp(self):
        with open(SCRIPT_PATH, encoding="utf-8") as f:
            self.text = f.read()

    def test_no_hardcoded_bark_keys(self):
        # A top-level assignment BARK_KEY = "..." / BARK_ENC_KEY = "..." must not appear (env.get("BARK_KEY") in the read logic is a string key name, not an assignment). 顶层赋值 BARK_KEY = "..." / BARK_ENC_KEY = "..." 不许出现（读取逻辑里的 env.get("BARK_KEY") 是字符串键名，不算赋值）。
        self.assertNotRegex(self.text, r"^BARK_KEY\s*=")
        self.assertNotRegex(self.text, r"^BARK_ENC_KEY\s*=")
        self.assertNotRegex(self.text, r"^BARK_SERVER\s*=")

    def test_no_hardcoded_ssh_port(self):
        self.assertNotRegex(self.text, r"^SSH_PORT\s*=")
        # 注释里可以提端口号，但不能是赋值（A comment may mention a port number, but it must not be an assignment）。
        self.assertNotRegex(self.text, r"SSH_PORT\s*=\s*\d+")

    def test_has_auto_detect_marker(self):
        self.assertIn("def detect_ssh_port", self.text)
        self.assertIn("load_bark_settings", self.text)

    def test_no_shell_true_anywhere(self):
        # S6：全文件无 shell=True，所有外部命令走参数数组 run_cmd_argv。
        self.assertNotIn("shell=True", self.text)
        self.assertIn("def run_cmd_argv", self.text)
        self.assertIn('["iptables", "-F", "TRAFFIC_GUARD"]', self.text)
        self.assertIn('["ip6tables", "-F", "TRAFFIC_GUARD"]', self.text)


class TestDetectSshPort(unittest.TestCase):

    def setUp(self):
        self.mod = _load_script()

    def test_ss_listening_port_wins(self):
        ss_out = (f"LISTEN 0 128 0.0.0.0:{DD_SSH_PORT} 0.0.0.0:* "
                  "users:((\"sshd\",pid=123,fd=3))\n")
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(0, ss_out, "")):
            self.assertEqual(self.mod.detect_ssh_port(), DD_SSH_PORT)

    def test_ss_ipv6_line(self):
        ss_out = ("LISTEN 0 128 [::]:2222 [::]:* "
                  "users:((\"sshd\",pid=123,fd=3))\n")
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(0, ss_out, "")):
            self.assertEqual(self.mod.detect_ssh_port(), 2222)

    def test_sshd_config_fallback(self):
        # The run_cmd_argv mock must stay active while detect_ssh_port() runs:
        # it used to be scoped to the temp-file creation block only, so
        # the real `ss` ran on hosts with a live sshd (e.g. .160 on
        # its default port) and its port overrode the fake config's 2222.
        # run_cmd_argv 的 mock 必须在 detect_ssh_port() 执行期间保持生效：
        # 原先它只包在创建临时文件的 with 块里，真正调用时已失效，
        # 有真实 sshd 的机器（如 .160）上真实 ss 结果会盖掉
        # 假配置里的 2222。
        real_open = open
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("# comment\nPort 2222\n")
            conf = f.name
        try:
            def fake_open(path, **kw):
                if path == "/etc/ssh/sshd_config":
                    return real_open(conf, **kw)
                if path.startswith("/etc/ssh/sshd_config.d/"):
                    # 主机隔离（v2.43.6）：.160 的 drop-in
                    # 00-mbot-port.conf 里有真实自定义 Port，
                    # _read_sshd_port_files 读 drop-in 优先，会盖掉
                    # 假主配置的 2222；测试里当作没有 drop-in。
                    raise OSError("no drop-in in test")
                return real_open(path, **kw)

            with patch.object(self.mod, "run_cmd_argv",
                              return_value=(1, "", "")), \
                    patch("builtins.open", side_effect=fake_open):
                self.assertEqual(self.mod.detect_ssh_port(), 2222)
        finally:
            os.unlink(conf)

    def test_default_22(self):
        with patch.object(self.mod, "run_cmd_argv", return_value=(1, "", "")), \
                patch("builtins.open", side_effect=OSError("no file")):
            self.assertEqual(self.mod.detect_ssh_port(), 22)


class TestLoadBarkSettings(unittest.TestCase):

    def setUp(self):
        self.mod = _load_script()

    def test_env_wins_over_file(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("BARK_SERVER=https://file.example.com\n"
                    "BARK_KEY=file-key\n"
                    "BARK_ENC_KEY=file-enc\n")
            path = f.name
        try:
            server, key, enc = self.mod.load_bark_settings(
                path=path, environ={"BARK_KEY": "env-key",
                                    "BARK_ENC_KEY": "env-enc",
                                    "BARK_SERVER": "https://env.example.com"})
            self.assertEqual((server, key, enc),
                             ("https://env.example.com", "env-key", "env-enc"))
        finally:
            os.unlink(path)

    def test_file_used_when_no_env(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("# comment\nBARK_KEY=file-key\n"
                    "BARK_ENC_KEY=file-enc\n")
            path = f.name
        try:
            server, key, enc = self.mod.load_bark_settings(
                path=path, environ={})
            self.assertEqual((server, key, enc),
                             ("https://api.day.app", "file-key", "file-enc"))
        finally:
            os.unlink(path)

    def test_nothing_configured(self):
        server, key, enc = self.mod.load_bark_settings(
            path="/nonexistent/nope", environ={})
        self.assertEqual((server, key, enc), ("https://api.day.app", "", ""))


class TestTripUsesDetectedPort(unittest.TestCase):
    """熔断的 iptables 逃生门必须放行自动识别出的端口。"""

    def setUp(self):
        self.mod = _load_script()
        # trip 会写熔断状态文件：指到临时目录，不碰真实 /var/lib/...。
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

    def test_trip_rule_uses_detected_port(self):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port", return_value=DD_SSH_PORT), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"):
            self.mod.trip_circuit_breaker("测试")
        # v4 逃生门只有一条 --sport 规则（v6 同款另算）；命令全是参数数组。
        sport_rules = [c for c in commands
                       if c and c[0] == "iptables" and "--sport" in c]
        self.assertEqual(len(sport_rules), 1)
        self.assertEqual(sport_rules[0][sport_rules[0].index("--sport") + 1],
                         str(DD_SSH_PORT))
        self.assertTrue(any(c[-2:] == ["-j", "DROP"] for c in commands))
        # S6：v6 同款规则（lo/ESTABLISHED/SSH sport/ULA/链路本地/DROP）。
        v6 = [c for c in commands if c and c[0] == "ip6tables"]
        self.assertTrue(any("--sport" in c and str(DD_SSH_PORT) in c for c in v6))
        self.assertTrue(any("fc00::/7" in c for c in v6))
        self.assertTrue(any("fe80::/10" in c for c in v6))
        self.assertTrue(any(c[-2:] == ["-j", "DROP"] for c in v6))
        # P1-28：熔断链放行 DNS（udp 53 到 8.8.8.8/1.1.1.1），v6 同款。
        dns_rules = [c for c in commands if c and c[0] == "iptables"
                     and "-p" in c and "udp" in c
                     and "--dport" in c and "53" in c]
        self.assertTrue(any("8.8.8.8" in c for c in dns_rules))
        self.assertTrue(any("1.1.1.1" in c for c in dns_rules))
        v6_dns = [c for c in v6 if "-p" in c and "udp" in c
                  and "--dport" in c and "53" in c]
        self.assertTrue(any("2001:4860:4860::8888" in c for c in v6_dns))
        self.assertTrue(any("2606:4700:4700::1111" in c for c in v6_dns))

    def test_trip_allows_all_bark_api_ips(self):
        # P1-28：api.day.app 解析到的全部地址都放行（每次 trip 前重新解析）。
        import socket as _socket
        fake_info = [
            (_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
             ("203.0.113.1", 443)),
            (_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
             ("203.0.113.2", 443)),
            (_socket.AF_INET6, _socket.SOCK_STREAM, 6, "",
             ("2001:db8::1", 443, 0, 0)),
        ]
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port", return_value=22), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch("socket.getaddrinfo", return_value=fake_info):
            self.mod.trip_circuit_breaker("测试")
        bark_rules = [c for c in commands if c and c[0] == "iptables"
                      and "--dport" in c and "443" in c]
        self.assertTrue(any("203.0.113.1" in c for c in bark_rules))
        self.assertTrue(any("203.0.113.2" in c for c in bark_rules))
        v6_bark = [c for c in commands if c and c[0] == "ip6tables"
                   and "--dport" in c and "443" in c]
        self.assertTrue(any("2001:db8::1" in c for c in v6_bark))

    def test_trip_rule_uses_port_22_when_detected(self):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port", return_value=22), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"):
            self.mod.trip_circuit_breaker("测试")
        self.assertTrue(any("--sport" in c and "22" in c for c in commands))


class TestCheckTraffic(unittest.TestCase):

    def setUp(self):
        self.mod = _load_script()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_file = os.path.join(self._tmp.name, "state.json")
        self._state_patch = patch.object(
            self.mod, "STATE_FILE", self.state_file)
        self._state_patch.start()
        self.addCleanup(self._state_patch.stop)
        self._dir_patch = patch.object(
            self.mod, "STATE_DIR", self._tmp.name)
        self._dir_patch.start()
        self.addCleanup(self._dir_patch.stop)

    def _run_check(self, tx_gb, mode=0):
        with patch.object(self.mod, "get_monthly_tx_bytes",
                          return_value=int(tx_gb * (1024 ** 3))), \
                patch.object(self.mod, "OVER_LIMIT_MODE", mode), \
                patch.object(self.mod, "ensure_chain"), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, tx_gb)), \
                patch.object(self.mod, "send_bark_notification") as bark, \
                patch.object(self.mod, "trip_circuit_breaker") as trip, \
                patch.object(self.mod, "apply_rate_limit") as limit, \
                patch.object(self.mod, "is_circuit_broken",
                             return_value=False), \
                patch.object(self.mod, "is_circuit_broken_v6",
                             return_value=False), \
                patch.object(self.mod, "is_rate_limited",
                             return_value=False):
            self.mod.check_traffic()
            return bark, trip, limit

    def test_stage_notification_once_per_month(self):
        bark, _, _ = self._run_check(6.0)
        self.assertEqual(bark.call_count, 1)
        self.assertIn("5GB", bark.call_args.args[0])
        # Running again in the same month: the 5 GB tier was already pushed, so do not push again. 同月再跑：5GB 档已推过，不再推。
        bark2, _, _ = self._run_check(6.0)
        self.assertEqual(bark2.call_count, 0)

    def test_over_limit_trips_in_mode_0(self):
        _bark, trip, limit = self._run_check(250.0, mode=0)
        trip.assert_called_once()
        limit.assert_not_called()

    def test_over_limit_rate_limits_in_mode_1(self):
        _bark, trip, limit = self._run_check(250.0, mode=1)
        limit.assert_called_once()
        trip.assert_not_called()

    def test_under_limit_no_action(self):
        _bark, trip, limit = self._run_check(3.0)
        trip.assert_not_called()
        limit.assert_not_called()


class TestTripBarkFirst(unittest.TestCase):
    """S6：熔断先发 Bark 再下 DROP（DROP 后推送通道可能已断）。"""

    def setUp(self):
        self.mod = _load_script()

    def test_bark_sent_before_drop(self):
        events = []

        def fake_run(argv):
            events.append(("cmd", argv))
            return 0, "", ""

        def fake_bark(*args, **kwargs):
            events.append(("bark", None))

        # 状态文件写临时目录（不碰真实 /var/lib/...）。
        events.clear()
        import tempfile as _tf
        with _tf.TemporaryDirectory() as tmp:
            with patch.object(self.mod, "STATE_DIR", tmp), \
                    patch.object(self.mod, "CIRCUIT_STATE_FILE",
                                 os.path.join(tmp, "circuit_broken")), \
                    patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                    patch.object(self.mod, "detect_ssh_port",
                                 return_value=22), \
                    patch.object(self.mod, "get_ip_and_geo",
                                 return_value=("203.0.113.10", "新加坡")), \
                    patch.object(self.mod, "get_monthly_rx_tx_gb",
                                 return_value=(1.0, 2.0)), \
                    patch.object(self.mod, "send_bark_notification",
                                 side_effect=fake_bark), \
                    patch.object(self.mod, "_bark_api_ips",
                                 return_value=([], [])):
                self.mod.trip_circuit_breaker("测试")
        bark_idx = next(i for i, e in enumerate(events) if e[0] == "bark")
        drop_idx = next(i for i, e in enumerate(events)
                        if e[0] == "cmd" and e[1][-2:] == ["-j", "DROP"])
        self.assertLess(bark_idx, drop_idx, "Bark 必须先于 DROP 发出")


class TestCircuitBrokenFeatureRule(unittest.TestCase):
    """S6：is_circuit_broken 只认链尾特征规则（或状态文件），不再只查含 DROP。"""

    def setUp(self):
        self.mod = _load_script()

    def _run_with_listing(self, listing):
        def fake_run(argv):
            if argv[-2:] == ["-S", "TRAFFIC_GUARD"]:
                return 0, listing, ""
            return 0, "", ""
        return fake_run

    def test_drop_not_last_is_not_broken(self):
        listing = ("-P TRAFFIC_GUARD ACCEPT\n"
                   "-A TRAFFIC_GUARD -o lo -j ACCEPT\n"
                   "-A TRAFFIC_GUARD -p tcp --dport 9999 -j DROP\n"
                   "-A TRAFFIC_GUARD -j RETURN\n")
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=self._run_with_listing(listing)), \
                patch.object(self.mod, "IFACE", "eth0"), \
                patch.object(self.mod, "os") as mock_os:
            mock_os.path.exists.return_value = False
            self.assertFalse(self.mod.is_circuit_broken())

    def test_last_rule_is_drop_feature(self):
        listing = ("-A TRAFFIC_GUARD -o lo -j ACCEPT\n"
                   "-A TRAFFIC_GUARD -o eth0 -j DROP\n")
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=self._run_with_listing(listing)), \
                patch.object(self.mod, "IFACE", "eth0"), \
                patch.object(self.mod, "os") as mock_os:
            mock_os.path.exists.return_value = False
            self.assertTrue(self.mod.is_circuit_broken())

    def test_state_file_alone_is_not_broken(self):
        # P1-26：状态文件与链尾规则同时成立才算熔断；只有状态文件
        #（如重启后链已消失）不算熔断，并记告警。
        listing = ("-A TRAFFIC_GUARD -o lo -j ACCEPT\n"
                   "-A TRAFFIC_GUARD -j RETURN\n")
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=self._run_with_listing(listing)), \
                patch.object(self.mod, "IFACE", "eth0"), \
                patch.object(self.mod, "os") as mock_os, \
                patch.object(self.mod, "log_msg") as mock_log:
            mock_os.path.exists.return_value = True
            self.assertFalse(self.mod.is_circuit_broken())
            self.assertTrue(mock_log.called)

    def test_state_file_and_rule_together_is_broken(self):
        listing = ("-A TRAFFIC_GUARD -o lo -j ACCEPT\n"
                   "-A TRAFFIC_GUARD -o eth0 -j DROP\n")
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=self._run_with_listing(listing)), \
                patch.object(self.mod, "IFACE", "eth0"), \
                patch.object(self.mod, "os") as mock_os, \
                patch.object(self.mod, "log_msg") as mock_log:
            mock_os.path.exists.return_value = True
            self.assertTrue(self.mod.is_circuit_broken())
            mock_log.assert_not_called()

    def test_rule_alone_is_broken_with_warning(self):
        # 规则在、状态文件丢了：仍算熔断（以规则为准），但记告警。
        listing = ("-A TRAFFIC_GUARD -o lo -j ACCEPT\n"
                   "-A TRAFFIC_GUARD -o eth0 -j DROP\n")
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=self._run_with_listing(listing)), \
                patch.object(self.mod, "IFACE", "eth0"), \
                patch.object(self.mod, "os") as mock_os, \
                patch.object(self.mod, "log_msg") as mock_log:
            mock_os.path.exists.return_value = False
            self.assertTrue(self.mod.is_circuit_broken())
            self.assertTrue(mock_log.called)


class TestGeoHttpsAndBarkPush(unittest.TestCase):
    """S6：地理接口走 HTTPS + IP 校验；Bark 走 /push JSON body（Key 不在 URL/argv）。"""

    def setUp(self):
        self.mod = _load_script()

    def test_geo_uses_https_and_validates_ip(self):
        calls = []

        def fake_argv(argv):
            calls.append(argv)
            if "geoip" in argv[-1]:
                return 0, '{"country": "Singapore", "city": "Singapore"}', ""
            if "api.ipify.org" in argv[-1]:
                return 0, "not-an-ip", ""
            if "ip.sb" in argv[-1]:
                return 0, "203.0.113.10", ""
            return 1, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_argv):
            ip, geo = self.mod.get_ip_and_geo()
        self.assertEqual(ip, "203.0.113.10")
        self.assertIn("Singapore", geo)
        for argv in calls:
            self.assertTrue(argv[-1].startswith("https://"),
                            f"地理/IP 接口必须走 HTTPS：{argv[-1]}")
            self.assertNotIn("ip-api.com", argv[-1])

    def test_bark_posts_to_push_with_key_in_body(self):
        import json as _json
        seen = []

        def fake_run(argv, **kwargs):
            seen.append((argv, kwargs.get("input")))
            if argv and argv[0] == "openssl":
                result = MagicMock()
                result.returncode = 0
                result.stdout = b"cipher-bytes"
                result.stderr = b""
                return result
            result = MagicMock()
            result.returncode = 0
            result.stdout = '{"code":200}'
            result.stderr = ""
            return result

        with patch.object(self.mod, "load_bark_settings",
                          return_value=("https://api.day.app", "dev-key-xxx",
                                        "e" * 32)), \
                patch("subprocess.run", side_effect=fake_run):
            self.mod.send_bark_notification("标题", "正文")
        curl_calls = [c for c in seen if c[0] and c[0][0] == "curl"]
        self.assertEqual(len(curl_calls), 1)
        argv, body = curl_calls[0]
        self.assertIn("https://api.day.app/push", argv)
        self.assertFalse(any("dev-key-xxx" in a for a in argv),
                         "Bark Key 不得出现在 argv 里")
        payload = _json.loads(body.decode())
        self.assertEqual(payload["device_key"], "dev-key-xxx")
        self.assertIn("ciphertext", payload)
        self.assertIn("iv", payload)


class TestVnstatHealth(unittest.TestCase):
    """S6：vnstat 无当月数据时告警 + 保守回落，status 报告数据源健康。"""

    def setUp(self):
        self.mod = _load_script()

    def test_no_month_row_returns_zero_and_marks_unhealthy(self):
        import json as _json
        calls = []

        def fake_run(argv):
            calls.append(argv)
            if argv and argv[0] == "vnstat":
                data = {"interfaces": [{"name": self.mod.IFACE,
                                        "traffic": {"month": []}}]}
                return 0, _json.dumps(data), ""
            if argv[:3] == ["ip", "-s", "link"]:
                return 0, "TX: bytes\n    123456 0 0 0 0 0 0 0", ""
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            tx = self.mod.get_monthly_tx_bytes()
        # P0-13：无当月数据返回 0、不熔断；绝不用网卡累计 TX 回落
        #（累计值早已超过 200GB 的机器上，回落等于第一次 check 就误熔断）。
        self.assertEqual(tx, 0)
        self.assertFalse(self.mod.VNSTAT_HEALTH["ok"])
        self.assertFalse(any(argv[:3] == ["ip", "-s", "link"]
                            for argv in calls),
                         "无数据时不得用 ip 累计 TX 回落")

    def test_month_row_ok(self):
        import json as _json
        now = self.mod.datetime.now()
        data = {"interfaces": [{"name": self.mod.IFACE,
                                "traffic": {"month": [
                                    {"date": {"year": now.year,
                                              "month": now.month},
                                     "rx": 1000, "tx": 2000}]}}]}

        def fake_run(argv):
            return 0, _json.dumps(data), ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            self.assertEqual(self.mod.get_monthly_tx_bytes(), 2000)
            rx, tx = self.mod.get_monthly_rx_tx_gb()
            self.assertAlmostEqual(tx, 2000 / (1024 ** 3))
        self.assertTrue(self.mod.VNSTAT_HEALTH["ok"])


class TestVnstatNoDataSkipsTrip(unittest.TestCase):
    """P0-13：vnstat 无当月数据时只告警、不熔断（不回落累计 TX）。"""

    def setUp(self):
        self.mod = _load_script()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_file = os.path.join(self._tmp.name, "state.json")
        self._state_patch = patch.object(
            self.mod, "STATE_FILE", self.state_file)
        self._state_patch.start()
        self.addCleanup(self._state_patch.stop)
        self._dir_patch = patch.object(
            self.mod, "STATE_DIR", self._tmp.name)
        self._dir_patch.start()
        self.addCleanup(self._dir_patch.stop)

    def _run_check_unhealthy(self, tx_gb=250.0, prestate=None):
        import json as _json
        if prestate is not None:
            with open(self.state_file, "w", encoding="utf-8") as f:
                _json.dump(prestate, f)
        with patch.object(self.mod, "get_monthly_tx_bytes",
                          return_value=int(tx_gb * (1024 ** 3))), \
                patch.object(self.mod, "VNSTAT_HEALTH",
                             {"ok": False,
                              "detail": "vnstat 无当月数据，未用累计 TX 回落"}), \
                patch.object(self.mod, "OVER_LIMIT_MODE", 0), \
                patch.object(self.mod, "ensure_chain"), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, tx_gb)), \
                patch.object(self.mod, "send_bark_notification") as bark, \
                patch.object(self.mod, "trip_circuit_breaker") as trip, \
                patch.object(self.mod, "apply_rate_limit") as limit, \
                patch.object(self.mod, "is_circuit_broken",
                             return_value=False), \
                patch.object(self.mod, "is_circuit_broken_v6",
                             return_value=False), \
                patch.object(self.mod, "is_rate_limited",
                             return_value=False):
            self.mod.check_traffic()
            return bark, trip, limit

    def _read_state(self):
        import json as _json
        with open(self.state_file, encoding="utf-8") as f:
            return _json.load(f)

    def test_unhealthy_skips_trip_even_over_limit(self):
        # 即使当月值（被 mock 成）250GB 已超限，数据源不健康时也不熔断、
        # 不限速，只发 Bark 告警（mock 的 250GB 还会触发一条阶梯预警，
        # 所以按标题断言，不按总次数）；计数记 1。
        bark, trip, limit = self._run_check_unhealthy(250.0)
        trip.assert_not_called()
        limit.assert_not_called()
        titles = [c.args[0] for c in bark.call_args_list]
        self.assertIn("VPS 流量数据源异常：vnstat 无数据", titles)
        self.assertEqual(self._read_state()["vnstat_no_data_streak"], 1)

    def test_streak_escalates_after_six(self):
        # 连续第 6 次仍无数据：升级告警（标题含“持续异常”）。
        month = self.mod.datetime.now().strftime("%Y-%m")
        bark, trip, _limit = self._run_check_unhealthy(
            250.0, prestate={"last_month": month,
                             "notified_stages": [],
                             "vnstat_no_data_streak": 5})
        trip.assert_not_called()
        titles = [c.args[0] for c in bark.call_args_list]
        self.assertIn("VPS 流量数据源持续异常", titles)
        self.assertEqual(self._read_state()["vnstat_no_data_streak"], 6)

    def test_streak_resets_when_healthy_again(self):
        # 数据恢复后计数清零（下次无数据从 1 重新计）。
        import json as _json
        month = self.mod.datetime.now().strftime("%Y-%m")
        with open(self.state_file, "w", encoding="utf-8") as f:
            _json.dump({"last_month": month, "notified_stages": [],
                        "vnstat_no_data_streak": 5}, f)
        with patch.object(self.mod, "get_monthly_tx_bytes",
                          return_value=int(3.0 * (1024 ** 3))), \
                patch.object(self.mod, "VNSTAT_HEALTH",
                             {"ok": True, "detail": "正常"}), \
                patch.object(self.mod, "OVER_LIMIT_MODE", 0), \
                patch.object(self.mod, "ensure_chain"), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 3.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch.object(self.mod, "trip_circuit_breaker"), \
                patch.object(self.mod, "apply_rate_limit"), \
                patch.object(self.mod, "is_circuit_broken",
                             return_value=False), \
                patch.object(self.mod, "is_circuit_broken_v6",
                             return_value=False), \
                patch.object(self.mod, "is_rate_limited",
                             return_value=False):
            self.mod.check_traffic()
        self.assertEqual(self._read_state()["vnstat_no_data_streak"], 0)


class TestTripPersistence(unittest.TestCase):
    """P1-26：熔断/解除后 netfilter-persistent save 落盘。"""

    def setUp(self):
        self.mod = _load_script()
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

    def _trip(self, which):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port", return_value=22), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch("shutil.which", return_value=which):
            self.assertTrue(self.mod.trip_circuit_breaker("测试"))
        return commands

    def test_trip_saves_rules_when_tool_present(self):
        commands = self._trip("/usr/sbin/netfilter-persistent")
        self.assertIn(["netfilter-persistent", "save"], commands)

    def test_trip_warns_when_tool_missing(self):
        with patch.object(self.mod, "log_msg") as mock_log, \
                patch.object(self.mod, "run_cmd_argv",
                             return_value=(0, "", "")), \
                patch.object(self.mod, "detect_ssh_port", return_value=22), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch("shutil.which", return_value=None):
            self.assertTrue(self.mod.trip_circuit_breaker("测试"))
        logged = " ".join(c[0][0] for c in mock_log.call_args_list)
        self.assertIn("netfilter-persistent", logged)

    def test_reset_saves_rules_too(self):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch("shutil.which",
                      return_value="/usr/sbin/netfilter-persistent"):
            self.mod.reset_circuit_breaker()
        self.assertIn(["netfilter-persistent", "save"], commands)


class TestNoUltimateReferences(unittest.TestCase):
    """P0-14：ultimate.py 已删，生产代码里不得再有对它的引用。

    例外：tgbot/watchdog.py 安装看门狗时清理旧 ultimate cron 的
    grep -v 引用（v2.43.22）是删除旧任务、不是运行它，允许。

    CHANGELOG.md / CHANGELOG.en.md 是历史记录（删文件前的版本里它
    确实存在），不列入；tests/ 也不列入——那里的出现是 assertNotIn
    这类“确认已删”的断言本身。
    """

    def test_no_ultimate_references_anywhere(self):
        hits = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames
                           if d not in (".git", "__pycache__", "tests")]
            for name in filenames:
                if name in ("CHANGELOG.md", "CHANGELOG.en.md"):
                    continue
                path = os.path.join(dirpath, name)
                try:
                    with open(path, encoding="utf-8",
                              errors="strict") as f:
                        text = f.read()
                except (UnicodeDecodeError, OSError):
                    continue
                if "oracle_traffic_ultimate" in text:
                    rel = os.path.relpath(path, ROOT)
                    if rel != os.path.join("tgbot", "watchdog.py"):
                        hits.append(rel)
        self.assertEqual(hits, [])
        self.assertFalse(os.path.exists(
            os.path.join(ROOT, "scripts", "oracle_traffic_ultimate.py")))


if __name__ == "__main__":
    unittest.main()
