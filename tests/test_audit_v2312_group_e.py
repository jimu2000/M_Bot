#!/usr/bin/env python3
"""v2.31.2 审计修复 E 组：安装脚本与 IP 信任（C-11、C-13、C-20b）。

覆盖：
  - C-13 应用层：get_client_ip 取 XFF 最后一条（伪造的首条目不再被
    采信）；带伪造 XFF 首条目请求登录接口，锁定计数落在真实来源 IP 上。
  - C-13 nginx 层：三个面板 vhost 只发 X-Forwarded-For $remote_addr /
    X-Real-IP $remote_addr，不再有 $proxy_add_x_forwarded_for；real_ip
    配置只信 Cloudflare 官方网段；$clientRealIp map 已删除。
  - C-11：cf_api() 凭据走 0600 临时 --config 文件，不上 curl 命令行；
    实际跑一次（mock curl），断言 argv 与 /proc cmdline 里无凭据明文，
    且临时文件事后已删（成功与失败分支都删）。
  - C-20b：nginx default_server 未知 Host return 444；面板域名 vhost
    的 server_name 仍在且排在默认块之后。

凭据说明：测试里用的 Token/Key/邮箱全是运行时随机生成的假值，
不含任何真实凭据。
"""

import os
import re
import secrets
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "install.sh")

# 文档网段（TEST-NET，RFC 5737）：203.0.113.99 是攻击者伪造的首条目，
# 198.51.100.7 是最近的可信反代追加的真实来源 IP。
FORGED_IP = "203.0.113.99"
REAL_IP = "198.51.100.7"

# Cloudflare 官方公布的边缘网段（https://www.cloudflare.com/ips-v4、
# /ips-v6，2026-01-07 核实），install.sh 里的 set_real_ip_from 必须
# 与这份一致。
CF_IPV4_RANGES = (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22",
    "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22",
    "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
)
CF_IPV6_RANGES = (
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
    "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29",
    "2c0f:f248::/32",
)


def _fake_request(direct_ip, xff=None, trusted=None):
    """造一个 get_client_ip 只需要的最小 request：client.host + headers。"""
    headers = {}
    if xff is not None:
        headers["x-forwarded-for"] = xff
    req = SimpleNamespace(client=SimpleNamespace(host=direct_ip),
                          headers=headers)
    return req


def _fn_body(text, start_marker, end_marker):
    """取 install.sh 里一个函数体的文本（按下一个函数名切分，避免
    heredoc 里的 server 块闭合括号干扰）。"""
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    return text[start:end]


class TestGetClientIp(unittest.TestCase):
    """C-13 应用层：XFF 取最后一条。"""

    def test_forged_first_entry_ignored(self):
        from web.security import get_client_ip

        req = _fake_request("127.0.0.1",
                            f"{FORGED_IP}, {REAL_IP}")
        self.assertEqual(get_client_ip(req), REAL_IP)

    def test_single_entry_passthrough(self):
        from web.security import get_client_ip

        req = _fake_request("127.0.0.1", REAL_IP)
        self.assertEqual(get_client_ip(req), REAL_IP)

    def test_trailing_comma_and_blanks_ignored(self):
        from web.security import get_client_ip

        req = _fake_request("127.0.0.1", f"{REAL_IP}, ")
        self.assertEqual(get_client_ip(req), REAL_IP)
        req = _fake_request("127.0.0.1", f" , {REAL_IP}")
        self.assertEqual(get_client_ip(req), REAL_IP)

    def test_no_xff_returns_direct_ip(self):
        from web.security import get_client_ip

        req = _fake_request("127.0.0.1")
        self.assertEqual(get_client_ip(req), "127.0.0.1")

    def test_untrusted_direct_peer_ignores_xff(self):
        from web.security import get_client_ip

        # 直连来源不在可信反代列表里：XFF 再真也不信。
        req = _fake_request("203.0.113.5", f"{FORGED_IP}, {REAL_IP}")
        self.assertEqual(get_client_ip(req), "203.0.113.5")

    def test_explicit_trusted_proxies_param(self):
        from web.security import get_client_ip

        req = _fake_request("10.0.0.9", f"{FORGED_IP}, {REAL_IP}")
        self.assertEqual(
            get_client_ip(req, trusted_proxies=("10.0.0.9",)), REAL_IP)
        self.assertEqual(
            get_client_ip(req, trusted_proxies=("127.0.0.1",)), "10.0.0.9")


class TestLoginLockoutCountsRealIp(unittest.TestCase):
    """C-13 回归：带伪造 XFF 首条目请求登录接口，锁定计数落在真实 IP 上。

    5 次失败用 5 个不同用户名发（只锁 IP 维、不锁用户名维），才能
    单独验证 IP 维的计数落在了哪个 IP 上。
    """

    TEST_PASSWORD = None  # setUpClass 里随机生成，不写固定口令

    @classmethod
    def setUpClass(cls):
        from web.auth import hash_password

        cls.TEST_PASSWORD = secrets.token_urlsafe(16)
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(cls.TEST_PASSWORD))
        cls._hash_patcher.start()
        from web.app import create_app

        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        from web.auth import LOGIN_GUARD, SESSIONS

        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        from fastapi.testclient import TestClient

        self.client = TestClient(self.app)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_lockout_keyed_on_real_ip_not_forged_first_entry(self):
        from web.auth import LOGIN_GUARD

        headers = {"X-Forwarded-For": f"{FORGED_IP}, {REAL_IP}"}
        # TestClient 的直连来源是 "testclient"，把它当作可信反代
        # （模拟本机 nginx），否则 XFF 根本不会被读。
        with patch("web.config.TRUSTED_PROXIES",
                   ("testclient", "127.0.0.1", "::1")):
            for i in range(5):
                r = self.client.post("/api/auth/login", json={
                    "username": f"attacker-{i}",
                    "password": "wrong-password"}, headers=headers)
                self.assertEqual(r.status_code, 401)
            # 锁定计数落在真实来源 IP（XFF 最后一条）上。
            self.assertTrue(LOGIN_GUARD.is_locked("fresh-user", REAL_IP))
            # 伪造的首条目没有被计数：该 IP 未锁定。
            self.assertFalse(LOGIN_GUARD.is_locked("fresh-user", FORGED_IP))
            # 从未失败过的用户名、带同一条伪造 XFF 再登一次：因真实
            # IP 已锁定，应得 429，而不是 401。
            r = self.client.post("/api/auth/login", json={
                "username": "fresh-user",
                "password": "wrong-password"}, headers=headers)
            self.assertEqual(r.status_code, 429)


class TestInstallNginxClientIp(unittest.TestCase):
    """C-13 nginx 层：XFF / X-Real-IP 只发 $remote_addr + real_ip。"""

    @classmethod
    def setUpClass(cls):
        with open(SCRIPT, encoding="utf-8") as f:
            cls.text = f.read()

    def test_xff_and_real_ip_are_remote_addr_only(self):
        # 三个面板 vhost（自签、IP 证书、域名）各发一次。
        self.assertEqual(
            self.text.count(
                "proxy_set_header X-Forwarded-For \\$remote_addr;"), 3)
        self.assertEqual(
            self.text.count(
                "proxy_set_header X-Real-IP \\$remote_addr;"), 3)

    def test_no_forgeable_header_passthrough(self):
        self.assertNotIn("$proxy_add_x_forwarded_for", self.text)
        self.assertNotIn("$clientRealIp", self.text)
        self.assertNotIn("map $http_cf_connecting_ip", self.text)
        self.assertNotIn("$http_cf_connecting_ip", self.text)

    def test_real_ip_trusts_only_cloudflare_ranges(self):
        for cidr in CF_IPV4_RANGES + CF_IPV6_RANGES:
            self.assertIn(f"set_real_ip_from {cidr};", self.text,
                          f"缺 Cloudflare 网段 {cidr}")
        self.assertIn("real_ip_header CF-Connecting-IP;", self.text)
        self.assertEqual(self.text.count("${NGINX_HTTP_MAPS}"), 3,
                         "real_ip 配置所在的 NGINX_HTTP_MAPS 须被三个 "
                         "HTTPS vhost 引用")


class TestInstallDefaultServer(unittest.TestCase):
    """C-20b：nginx default_server 拒绝未知 Host。"""

    @classmethod
    def setUpClass(cls):
        with open(SCRIPT, encoding="utf-8") as f:
            cls.text = f.read()

    def test_default_server_returns_444(self):
        self.assertIn("nginx_default_server_block() {", self.text)
        helper = _fn_body(self.text, "nginx_default_server_block() {",
                          "write_nginx_selfsigned() {")
        self.assertIn("ssl default_server;", helper)
        self.assertIn("listen 80 default_server;", helper)
        self.assertIn("return 444;", helper)

    def test_domain_vhost_keeps_server_name_after_default(self):
        body = _fn_body(self.text, "write_nginx_domain_https() {",
                        "write_nginx_lego_domain() {")
        self.assertIn("server_name ${domain};", body)
        self.assertIn(
            '$(nginx_default_server_block "$port" "$crt" "$key")', body)
        self.assertLess(body.index("default_server"),
                        body.index("server_name ${domain};"),
                        "默认块必须排在面板 vhost 之前才是默认")

    def test_ip_vhost_keeps_server_name_after_default(self):
        body = _fn_body(self.text, "write_nginx_lego_ip() {",
                        "write_nginx_domain_https() {")
        self.assertIn("server_name ${ip};", body)
        self.assertIn(
            '$(nginx_default_server_block "$port" "$crt" "$key")', body)
        self.assertLess(body.index("default_server"),
                        body.index("server_name ${ip};"))

    def test_acme_vhost_has_http_default(self):
        body = _fn_body(self.text, "write_nginx_acme_vhost() {",
                        "write_nginx_lego_ip() {")
        self.assertIn("$(nginx_default_server_block)", body)
        self.assertIn("server_name ${name};", body)
        self.assertLess(body.index("$(nginx_default_server_block)"),
                        body.index("server_name ${name};"))

    def test_selfsigned_vhost_has_no_default_block(self):
        # 自签 vhost 的 server_name _ 按设计接受任意 Host（IP 访问没有
        # 已知主机名），加 ssl 默认块会把所有请求（包括合法 IP 访问）
        # 都 444 掉；且它是 80 端口被占时的回落路径，不能再绑 80。
        body = _fn_body(self.text, "write_nginx_selfsigned() {",
                        "write_nginx_domain() {")
        self.assertNotIn("nginx_default_server_block", body)
        self.assertNotIn("default_server", body)
        self.assertIn("server_name _;", body)


_FAKE_CURL = """#!/bin/bash
# mock curl：记 argv 与自身 /proc cmdline，快照 --config 文件，然后按
# FAKE_CURL_EXIT 决定成功/失败。绝不把凭据打到 stdout。
{
  printf 'ARGV-BEGIN\\n'
  printf '%s\\n' "$@"
  printf 'ARGV-END\\n'
} >> "$FAKE_CURL_LOGDIR/argv.log"
tr '\\0' '\\n' < "/proc/$$/cmdline" >> "$FAKE_CURL_LOGDIR/cmdline.log"
prev=""
for a in "$@"; do
  if [ "$prev" = "--config" ]; then
    printf '%s\\n' "$a" >> "$FAKE_CURL_LOGDIR/config_paths.log"
    stat -c '%a' "$a" >> "$FAKE_CURL_LOGDIR/config_modes.log" 2>/dev/null \\
      || printf 'missing\\n' >> "$FAKE_CURL_LOGDIR/config_modes.log"
    cp "$a" "$FAKE_CURL_LOGDIR/config_copy" 2>/dev/null || true
  fi
  prev="$a"
done
if [ "${FAKE_CURL_EXIT:-0}" = "0" ]; then
  printf '{"success":true,"result":[]}'
fi
exit "${FAKE_CURL_EXIT:-0}"
"""

_DRIVER = """#!/bin/bash
source "$1"
cf_api GET "/zones?name=example.com"
"""


class TestCfApiCredentialHandling(unittest.TestCase):
    """C-11：cf_api() 凭据不进 curl 命令行，走 0600 临时 --config 文件。"""

    @classmethod
    def setUpClass(cls):
        with open(SCRIPT, encoding="utf-8") as f:
            cls.text = f.read()
        fn = _fn_body(cls.text, "cf_api() {", "public_ip() {")
        cls.cf_api_fn = fn

    def test_cf_api_uses_config_file_not_argv_headers(self):
        fn = self.cf_api_fn
        self.assertIn("mktemp", fn)
        self.assertIn('--config "$cfg"', fn)
        self.assertIn("chmod 600", fn)
        self.assertIn('rm -f "$cfg"', fn)
        self.assertNotIn("auth=(-H", fn)
        self.assertNotIn('"-H" "Authorization', fn)
        self.assertNotIn('"-H" "X-Auth-Key', fn)
        # 凭据仍要真的发出去（只是换了通道）：config 文件里写 header。
        self.assertIn('header = "Authorization: Bearer %s"', fn)
        self.assertIn('header = "X-Auth-Key: %s"', fn)

    def _run_cf_api(self, tmp, extra_env):
        """用 mock curl 实际跑一次 cf_api，返回（进程结果，日志目录）。"""
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "curl"), "w",
                  encoding="utf-8") as f:
            f.write(_FAKE_CURL)
        os.chmod(os.path.join(bindir, "curl"), 0o755)
        logdir = os.path.join(tmp, "logs")
        os.makedirs(logdir)
        fn_path = os.path.join(tmp, "cf_api.sh")
        with open(fn_path, "w", encoding="utf-8") as f:
            f.write(self.cf_api_fn)
        driver = os.path.join(tmp, "driver.sh")
        with open(driver, "w", encoding="utf-8") as f:
            f.write(_DRIVER)
        env = dict(os.environ)
        env["PATH"] = bindir + ":" + env["PATH"]
        env["FAKE_CURL_LOGDIR"] = logdir
        env.update(extra_env)
        result = subprocess.run(["bash", driver, fn_path],
                                capture_output=True, text=True,
                                env=env, timeout=30)
        return result, logdir

    def _read(self, logdir, name):
        path = os.path.join(logdir, name)
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def _assert_no_leak_and_config_removed(self, logdir, *secrets_):
        argv = self._read(logdir, "argv.log")
        cmdline = self._read(logdir, "cmdline.log")
        for secret in secrets_:
            self.assertNotIn(secret, argv, "凭据出现在 curl 命令行参数里")
            self.assertNotIn(secret, cmdline,
                             "凭据出现在 /proc cmdline 快照里")
        paths = [p for p in
                 self._read(logdir, "config_paths.log").splitlines() if p]
        self.assertEqual(len(paths), 1, "cf_api 应恰好传一个 --config 文件")
        modes = self._read(logdir, "config_modes.log").splitlines()
        self.assertEqual(modes, ["600"], "临时 config 文件必须是 0600")
        self.assertFalse(os.path.exists(paths[0]),
                         "cf_api 跑完后临时 config 文件必须已删")

    def test_token_branch_no_credential_in_proc(self):
        token = "CFTESTTOKEN-" + secrets.token_hex(16)
        with tempfile.TemporaryDirectory() as tmp:
            env = {"CF_API_TOKEN": token,
                   "CF_EMAIL": "", "CF_API_KEY": "",
                   "FAKE_CURL_EXIT": "0"}
            result, logdir = self._run_cf_api(tmp, env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"success":true', result.stdout)
            self._assert_no_leak_and_config_removed(logdir, token)
            # 凭据确实经 config 文件发出去了（不是没发）。
            self.assertIn(f"Authorization: Bearer {token}",
                          self._read(logdir, "config_copy"))

    def test_key_email_branch_no_credential_in_proc(self):
        key = "CFTESTKEY-" + secrets.token_hex(16)
        with tempfile.TemporaryDirectory() as tmp:
            env = {"CF_EMAIL": "cf-test@example.com",
                   "CF_API_KEY": key,
                   "FAKE_CURL_EXIT": "0"}
            # _run_cf_api 从 os.environ 继承：先确保父环境无 Token，
            # 否则会走 Token 分支而不是 Key+Email 分支。
            old = os.environ.pop("CF_API_TOKEN", None)
            try:
                result, logdir = self._run_cf_api(tmp, env)
            finally:
                if old is not None:
                    os.environ["CF_API_TOKEN"] = old
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"success":true', result.stdout)
            self._assert_no_leak_and_config_removed(logdir, key)
            copy = self._read(logdir, "config_copy")
            self.assertIn(f"X-Auth-Key: {key}", copy)
            self.assertIn("X-Auth-Email: cf-test@example.com", copy)

    def test_config_file_removed_when_curl_fails(self):
        token = "CFTESTTOKEN-" + secrets.token_hex(16)
        with tempfile.TemporaryDirectory() as tmp:
            env = {"CF_API_TOKEN": token,
                   "CF_EMAIL": "", "CF_API_KEY": "",
                   "FAKE_CURL_EXIT": "1"}
            result, logdir = self._run_cf_api(tmp, env)
            self.assertEqual(result.stdout, "")
            self._assert_no_leak_and_config_removed(logdir, token)


if __name__ == "__main__":
    unittest.main()
