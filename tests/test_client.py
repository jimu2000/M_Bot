#!/usr/bin/env python3
"""client.py 的单元测试（mock，不碰真实 API）。

运行：python3 -m pytest tests/test_client.py -v
或：   python3 -m unittest tests.test_client -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import (AuthError, NotFoundError, OCIClient, OCIError,
                        OutOfCapacityError, QuotaExceededError,
                        RateLimitError, _proxy_use_time_ok,
                        _safe_oci_config_path, classify_error,
                        read_oci_config_profiles, resolve_oci_config_path,
                        validate_oci_cli_path)
import oci.client as oci_client_mod

# Placeholders (no real OCID in tests). 占位符（测试里不出现真实 OCID）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"


def _completed(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=["oci"], returncode=returncode,
                                       stdout=stdout, stderr=stderr)


class TestClassifyError(unittest.TestCase):
    def test_out_of_capacity(self):
        self.assertIs(classify_error("Out of host capacity"), OutOfCapacityError)

    def test_rate_limit(self):
        self.assertIs(classify_error("TooManyRequests"), RateLimitError)
        self.assertIs(classify_error("HTTP 429"), RateLimitError)

    def test_quota(self):
        self.assertIs(classify_error("LimitExceeded"), QuotaExceededError)
        self.assertIs(classify_error("QuotaExceeded"), QuotaExceededError)
        self.assertIs(classify_error("service limits were exceeded"),
                      QuotaExceededError)

    def test_auth(self):
        self.assertIs(classify_error("NotAuthenticated"), AuthError)
        self.assertIs(classify_error("NotAuthorized"), AuthError)

    def test_not_found(self):
        self.assertIs(classify_error("NotFound"), NotFoundError)

    def test_not_authorized_or_not_found(self):
        # OCI returns NotAuthorizedOrNotFound (404) for a missing resource; it must map to NotFound, not AuthError. OCI 对不存在的资源返回 NotAuthorizedOrNotFound（404），必须判为 NotFound 而不是 AuthError。
        self.assertIs(classify_error('"code": "NotAuthorizedOrNotFound"'),
                      NotFoundError)

    def test_unknown_falls_back_to_base(self):
        self.assertIs(classify_error("something totally different"), OCIError)


class TestOCIClient(unittest.TestCase):
    def setUp(self):
        self.cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")

    @patch("oci.client.subprocess.run")
    def test_run_parses_json(self, mock_run):
        mock_run.return_value = _completed(stdout=json.dumps({"data": [1, 2]}))
        result = self.cli.run(["compute", "instance", "list",
                               "--compartment-id", FAKE_COMPARTMENT])
        self.assertEqual(result, {"data": [1, 2]})

    @patch("oci.client.subprocess.run")
    def test_run_appends_profile_and_region(self, mock_run):
        mock_run.return_value = _completed(stdout="{}")
        self.cli.run(["compute", "instance", "list"])
        cmd = mock_run.call_args[0][0]
        self.assertIn("--profile", cmd)
        self.assertIn("DEFAULT", cmd)
        self.assertIn("--region", cmd)
        self.assertIn("ap-singapore-1", cmd)

    @patch("oci.client.subprocess.run")
    def test_run_sets_suppress_label_warning(self, mock_run):
        mock_run.return_value = _completed(stdout="{}")
        self.cli.run(["compute", "instance", "list"])
        env = mock_run.call_args[1]["env"]
        self.assertEqual(env.get("SUPPRESS_LABEL_WARNING"), "True")

    @patch("oci.client.subprocess.run")
    def test_run_sets_config_file_env(self, mock_run):
        """每次调用都把解析出的配置文件路径传给子进程。"""
        mock_run.return_value = _completed(stdout="{}")
        with patch.object(oci_client_mod, "resolve_oci_config_path",
                          return_value="/root/oci_config"):
            self.cli.run(["compute", "instance", "list"])
        env = mock_run.call_args[1]["env"]
        self.assertEqual(env.get("OCI_CLI_CONFIG_FILE"), "/root/oci_config")

    @patch("oci.client.subprocess.run")
    def test_run_raises_classified_error(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1, stderr="ServiceError: Out of host capacity")
        with self.assertRaises(OutOfCapacityError):
            self.cli.run(["compute", "instance", "launch"])

    @patch("oci.client.subprocess.run")
    def test_run_raises_rate_limit(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1, stderr="ServiceError: TooManyRequests")
        with self.assertRaises(RateLimitError):
            self.cli.run(["compute", "instance", "list"])

    @patch("oci.client.subprocess.run")
    def test_run_raises_quota(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1, stderr="ServiceError: LimitExceeded")
        with self.assertRaises(QuotaExceededError):
            self.cli.run(["compute", "instance", "launch"])

    @patch("oci.client.subprocess.run")
    def test_run_raises_auth(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1, stderr="ServiceError: NotAuthenticated")
        with self.assertRaises(AuthError):
            self.cli.run(["compute", "instance", "list"])

    @patch("oci.client.subprocess.run")
    def test_run_text_returns_raw_stdout(self, mock_run):
        mock_run.return_value = _completed(stdout="ocid1.instance.oc1..yyyy\n")
        result = self.cli.run_text(["compute", "instance", "list",
                                    "--query", "data[0].id", "--raw-output"])
        self.assertEqual(result, "ocid1.instance.oc1..yyyy")

    @patch("oci.client.subprocess.run")
    def test_run_empty_output_returns_none(self, mock_run):
        mock_run.return_value = _completed(stdout="")
        self.assertIsNone(self.cli.run(["compute", "instance", "list"]))

    @patch("oci.client.subprocess.run")
    def test_per_call_profile_region_override(self, mock_run):
        mock_run.return_value = _completed(stdout="{}")
        self.cli.run(["compute", "instance", "list"],
                     profile="ACCOUNT2", region="us-sanjose-1")
        cmd = mock_run.call_args[0][0]
        self.assertIn("ACCOUNT2", cmd)
        self.assertIn("us-sanjose-1", cmd)


class TestResourceAvailability(unittest.TestCase):
    """sdk_get_resource_availability：Limits API 直调，返回可用/已用量。"""

    def setUp(self):
        self.cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")

    def test_returns_available_and_used(self):
        fake_limits = MagicMock()
        fake_limits.get_resource_availability.return_value = SimpleNamespace(
            data=SimpleNamespace(available=2, used=0))
        with patch.object(OCIClient, "_sdk_service_client",
                          return_value=fake_limits) as mock_factory:
            result = self.cli.sdk_get_resource_availability(
                "compute", "standard-e2-micro-core-count",
                FAKE_COMPARTMENT, "xxxx:AP-SINGAPORE-1-AD-1")
        self.assertEqual(result, {"available": 2, "used": 0})
        mock_factory.assert_called_once_with("limits", None)
        fake_limits.get_resource_availability.assert_called_once_with(
            "compute", "standard-e2-micro-core-count", FAKE_COMPARTMENT,
            availability_domain="xxxx:AP-SINGAPORE-1-AD-1")


class TestResolveOciConfigPath(unittest.TestCase):
    """配置文件路径解析（项目根目录 oci_config 优先，旧路径回退）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "oci_config")
        self.legacy = os.path.join(self._tmp.name, "legacy", "config")
        self.sdk = os.path.join(self._tmp.name, "sdk", "config")
        for attr, path in (("OCI_CONFIG_ROOT_PATH", self.root),
                           ("OCI_CONFIG_LEGACY_PATH", self.legacy),
                           ("OCI_CONFIG_SDK_PATH", self.sdk)):
            p = patch.object(oci_client_mod, attr, path)
            p.start()
            self.addCleanup(p.stop)
        self._env = patch.dict(os.environ, {}, clear=False)
        self._env.start()
        self.addCleanup(self._env.stop)
        os.environ.pop("MBOT_OCI_CONFIG_FILE", None)
        os.environ.pop("OCI_CLI_CONFIG_FILE", None)

    def test_mbot_env_var_wins(self):
        with patch.dict(os.environ,
                        {"MBOT_OCI_CONFIG_FILE": "/tmp/custom-config"}):
            self.assertEqual(resolve_oci_config_path(), "/tmp/custom-config")

    def test_official_env_var_second(self):
        with patch.dict(os.environ,
                        {"OCI_CLI_CONFIG_FILE": "/tmp/official-config"}):
            self.assertEqual(resolve_oci_config_path(),
                             "/tmp/official-config")

    def test_root_file_preferred_when_exists(self):
        with open(self.root, "w") as f:
            f.write("[DEFAULT]\n")
        os.makedirs(os.path.dirname(self.legacy), exist_ok=True)
        with open(self.legacy, "w") as f:
            f.write("[DEFAULT]\n")
        self.assertEqual(resolve_oci_config_path(), self.root)

    def test_legacy_fallback_when_root_missing(self):
        os.makedirs(os.path.dirname(self.legacy), exist_ok=True)
        with open(self.legacy, "w") as f:
            f.write("[DEFAULT]\n")
        self.assertEqual(resolve_oci_config_path(), self.legacy)

    def test_sdk_fallback_when_root_and_legacy_missing(self):
        os.makedirs(os.path.dirname(self.sdk), exist_ok=True)
        with open(self.sdk, "w") as f:
            f.write("[DEFAULT]\n")
        self.assertEqual(resolve_oci_config_path(), self.sdk)

    def test_neither_exists_returns_root_path(self):
        self.assertEqual(resolve_oci_config_path(), self.root)

    def test_explicit_config_directory_rejected(self):
        with patch.dict(os.environ,
                        {oci_client_mod.OCI_CONFIG_ENV_VAR: self._tmp.name}):
            with self.assertRaises(ValueError):
                resolve_oci_config_path()

    def test_safe_config_path_accepts_missing_regular_file(self):
        self.assertEqual(
            _safe_oci_config_path("/tmp/missing-oci-config"),
            "/tmp/missing-oci-config")


class TestReadOciConfigProfiles(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "oci_config")

    def test_reads_all_profiles_including_default(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("[DEFAULT]\nregion = ap-singapore-1\n"
                    "tenancy = ocid1.tenancy.oc1..fake\n"
                    "[SG1]\nregion = ap-singapore-1\n")
        profiles = read_oci_config_profiles(self.path)
        self.assertEqual(profiles["DEFAULT"]["region"], "ap-singapore-1")
        self.assertEqual(profiles["SG1"]["region"], "ap-singapore-1")

    def test_missing_file_returns_empty(self):
        self.assertEqual(read_oci_config_profiles(self.path), {})

    def test_broken_file_returns_empty(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("not a config file at all\n")
        self.assertEqual(read_oci_config_profiles(self.path), {})


class TestCliArgValidation(unittest.TestCase):
    """S6：run_raw 入口防选项注入（值不得以 - 开头、flag 必须在白名单）。"""

    def test_normal_args_pass(self):
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch("oci.client.subprocess.run") as mock_run:
            mock_run.return_value = _completed(stdout="{}")
            cli.run(["compute", "instance", "list",
                     "--compartment-id", FAKE_COMPARTMENT])
        cmd = mock_run.call_args[0][0]
        self.assertIn("--compartment-id", cmd)

    def test_launch_args_pass(self):
        # 2026-01-07 回归：S6 白名单漏了抢机/建机/启动盘恢复都在用的
        # --assign-public-ip（值型，true/false）与 --assign-ipv6-ip，
        # 导致抢机每次都报“不允许的 OCI CLI 参数”直接失败。完整
        # launch 参数列表必须过校验。
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch("oci.client.subprocess.run") as mock_run:
            mock_run.return_value = _completed(stdout="{}")
            cli.run(["compute", "instance", "launch",
                     "--compartment-id", FAKE_COMPARTMENT,
                     "--availability-domain", "xxxx:AP-SINGAPORE-1-AD-1",
                     "--shape", "VM.Standard.A1.Flex",
                     "--image-id", "ocid1.image.oc1..test",
                     "--subnet-id", "ocid1.subnet.oc1..test",
                     "--assign-public-ip", "true",
                     "--display-name", "test-instance",
                     "--ssh-authorized-keys-file", "/tmp/fake_keys.pub",
                     "--shape-config", '{"ocpus": 4, "memoryInGBs": 24}',
                     "--boot-volume-size-in-gbs", "100",
                     "--assign-ipv6-ip", "true",
                     "--user-data-file", "/tmp/fake_user_data.sh",
                     "--no-retry", "--query", "data.id", "--raw-output"])
            mock_run.assert_called_once()

    def test_value_starting_with_dash_rejected(self):
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch("oci.client.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                cli.run(["compute", "instance", "launch",
                         "--display-name", "--force"])
            mock_run.assert_not_called()

    def test_unknown_flag_rejected(self):
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch("oci.client.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                cli.run(["compute", "instance", "list", "--evil-flag"])
            mock_run.assert_not_called()

    def test_flag_equals_dash_value_rejected(self):
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch("oci.client.subprocess.run") as mock_run:
            with self.assertRaises(ValueError):
                cli.run(["compute", "instance", "launch",
                         "--display-name=--force"])
            mock_run.assert_not_called()

    def test_empty_args_rejected(self):
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with self.assertRaises(ValueError):
            cli.run_raw([])

    def test_no_check_certificate_removed_from_allowlist(self):
        # M16（2026-01-07 审计）：--no-check-certificate 已从 CLI 白名单
        # 删除，默认传它直接拒绝（测试本身与旧安全契约冲突，改预期：
        # 旧断言只说 DD 脚本里没有它，现补白名单层面的拒绝断言）。
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MBOT_ALLOW_INSECURE_OCI_TLS", None)
            with patch("oci.client.subprocess.run") as mock_run:
                with self.assertRaises(ValueError):
                    cli.run(["compute", "instance", "list",
                             "--no-check-certificate"])
                mock_run.assert_not_called()

    def test_no_check_certificate_env_switch_allows_with_warning(self):
        # M16：确需调试时 MBOT_ALLOW_INSECURE_OCI_TLS=1 显式开启才放行，
        # 且记一条告警日志（审计留痕）。
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        with patch.dict(os.environ,
                        {"MBOT_ALLOW_INSECURE_OCI_TLS": "1"}):
            with patch("oci.client.subprocess.run") as mock_run:
                mock_run.return_value = _completed(stdout="{}")
                with self.assertLogs("oci.client",
                                     level="WARNING") as logs:
                    cli.run(["compute", "instance", "list",
                             "--no-check-certificate"])
                mock_run.assert_called_once()
            self.assertTrue(any("MBOT_ALLOW_INSECURE_OCI_TLS" in line
                                for line in logs.output))

    def test_no_check_certificate_env_other_values_rejected(self):
        # 开关只认 "1"，其余值（"0" / "true" / 空）一律不放行。
        cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        for value in ("0", "true", "", "yes"):
            with self.subTest(value=value):
                with patch.dict(os.environ,
                                {"MBOT_ALLOW_INSECURE_OCI_TLS": value}):
                    with patch("oci.client.subprocess.run") as mock_run:
                        with self.assertRaises(ValueError):
                            cli.run(["compute", "instance", "list",
                                     "--no-check-certificate"])
                        mock_run.assert_not_called()


class TestProxyUrlValidation(unittest.TestCase):
    """S6：代理 URL 结构校验（host/port，拒绝 userinfo）。"""

    def test_valid_proxies_accepted(self):
        from oci.client import validate_proxy_url
        for proxy in ("http://127.0.0.1:7890", "https://127.0.0.1:8080",
                      "socks5://127.0.0.1:1080", "http://127.0.0.1"):
            ok, _ = validate_proxy_url(proxy)
            self.assertTrue(ok, proxy)

    def test_userinfo_rejected(self):
        from oci.client import validate_proxy_url, proxy_env
        ok, reason = validate_proxy_url("http://user:pass@127.0.0.1:8080")
        self.assertFalse(ok)
        self.assertIn("userinfo", reason)
        self.assertEqual(proxy_env("http://user:pass@127.0.0.1:8080"), {})

    def test_bad_port_and_missing_host_rejected(self):
        from oci.client import validate_proxy_url
        self.assertFalse(validate_proxy_url("http://127.0.0.1:99999")[0])
        self.assertFalse(validate_proxy_url("http://:8080")[0])
        self.assertFalse(validate_proxy_url("ftp://127.0.0.1:21")[0])

    def test_invalid_proxy_env_returns_none(self):
        with patch.dict(os.environ,
                        {"MBOT_OCI_PROXY": "http://user:pass@127.0.0.1:8080"}):
            from oci.client import get_oci_proxy
            self.assertIsNone(get_oci_proxy(proxy_file="/nonexistent/x"))

    def test_proxy_default_file_uses_current_deploy_tree(self):
        self.assertTrue(
            oci_client_mod.PROXY_FILE.endswith(
                os.path.join("web", "data", "oci_proxy.json")))
        self.assertEqual(oci_client_mod._PROXY_RECHECK_TTL, 15.0)

    def test_proxy_security_import_failure_is_fail_closed(self):
        real_import = __import__

        def fake_import(name, globals=None, locals=None, fromlist=(),
                         level=0):
            if name == "web.security":
                raise RuntimeError("blocked for test")
            return real_import(name, globals, locals, fromlist, level)

        with patch.object(oci_client_mod, "_PROXY_RECHECK_CACHE", {}), \
             patch("builtins.__import__", side_effect=fake_import):
            self.assertFalse(
                _proxy_use_time_ok("http://127.0.0.1:7890"))


class TestErrorSanitization(unittest.TestCase):
    """S6：run/run_text 对外只给分类文案，原始错误脱敏后进日志/raw_output。"""

    def setUp(self):
        self.cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")

    @patch("oci.client.subprocess.run")
    def test_message_has_no_ocid_or_ip(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1,
            stderr="ServiceError: NotAuthenticated "
                   "tenancy ocid1.tenancy.oc1..xxxxxxxx from 203.0.113.10")
        with self.assertRaises(AuthError) as ctx:
            self.cli.run(["compute", "instance", "list"])
        self.assertNotIn("ocid1.tenancy", str(ctx.exception))
        self.assertNotIn("203.0.113.10", str(ctx.exception))
        self.assertIn("认证失败", str(ctx.exception))
        self.assertNotIn("ocid1.tenancy", ctx.exception.raw_output)
        self.assertNotIn("203.0.113.10", ctx.exception.raw_output)
        # 分类关键字仍在 raw_output 里（调用方靠它做 LimitExceeded 判断）。
        self.assertIn("NotAuthenticated", ctx.exception.raw_output)

    @patch("oci.client.subprocess.run")
    def test_run_text_sanitized_too(self, mock_run):
        mock_run.return_value = _completed(
            returncode=1, stderr="LimitExceeded for ocid1.tenancy.oc1..xxxxxxxx")
        with self.assertRaises(QuotaExceededError) as ctx:
            self.cli.run_text(["compute", "instance", "launch"])
        self.assertNotIn("ocid1.tenancy", str(ctx.exception))
        self.assertIn("LimitExceeded", ctx.exception.raw_output)


class TestOciCliPathValidation(unittest.TestCase):
    """S6：MBOT_OCI_CLI 启动校验（存在、可执行、目录非全局可写）。"""

    def test_missing_path_raises(self):
        from oci.client import validate_oci_cli_path
        with self.assertRaises(ValueError):
            validate_oci_cli_path("/nonexistent/oci")

    def test_world_writable_dir_raises(self):
        from oci.client import validate_oci_cli_path
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d, 0o777)
            fake = os.path.join(d, "oci")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(fake, 0o755)
            with self.assertRaises(ValueError):
                validate_oci_cli_path(fake)

    def test_valid_path_passes(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "oci")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(fake, 0o755)
            self.assertEqual(validate_oci_cli_path(fake),
                             os.path.realpath(fake))

    def test_group_or_other_writable_cli_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "oci")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(fake, 0o775)
            with self.assertRaises(ValueError):
                validate_oci_cli_path(fake)

    def test_explicit_env_missing_cli_fails_fast(self):
        with patch.dict(os.environ, {"MBOT_OCI_CLI": "/nonexistent/oci"}):
            with self.assertRaises(ValueError):
                OCIClient(profile="DEFAULT", region="ap-singapore-1")


class TestSdkLoaderRetry(unittest.TestCase):
    def setUp(self):
        oci_client_mod._SDK = None
        oci_client_mod._SDK_LOAD_ERROR = None
        self.addCleanup(setattr, oci_client_mod, "_SDK", None)
        self.addCleanup(setattr, oci_client_mod, "_SDK_LOAD_ERROR", None)

    def test_import_error_is_not_cached_permanently(self):
        fake_sdk = MagicMock()
        with patch.object(oci_client_mod, "_import_real_sdk",
                          side_effect=[ImportError("missing"), fake_sdk]):
            with self.assertRaises(ImportError):
                oci_client_mod._load_sdk()
            self.assertIs(oci_client_mod._load_sdk(), fake_sdk)


if __name__ == "__main__":
    unittest.main()
