#!/usr/bin/env python3
"""SFTP 救机启动文件投递测试（v2.37.0，全部 mock，不碰真实网络与 API）。

运行：python3 -m unittest tests.test_v237_sftp_rescue -v

覆盖：SHA256 / 大小校验失败拒绝、已存在且一致时跳过重传、
arch 识别（ARM→arm64 / AMD→.efi / 形状识别）、系统层防火墙
UFW 已放行 / 缺失补规则两种解析、OCI 层缺失规则且权限不足时
返回警告而非静默成功、SFTP 地址文本格式、顶层串联结构。
"""

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import AuthError
from oci.sftp_rescue import (
    BOOT_FILES,
    FIREWALL_PORT,
    SFTP_HOST,
    SFTP_PORT,
    SFTP_REMOTE_DIR,
    arch_file,
    check_firewall_oci,
    check_firewall_system,
    check_sftp,
    download_boot_files,
    ensure_files_on_121,
    sftp_address_text,
    start_sftp_rescue,
)

FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..xxxxxxxx"
FAKE_SL = "ocid1.securitylist.oc1..xxxxxxxx"
FAKE_NSG = "ocid1.networksecuritygroup.oc1..xxxxxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"

REAL_FILES_DIR = os.path.expanduser(
    "~/workspace/rescue-test-20261206")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


class _FakeConnection:
    """假 SSH/SFTP 连接：remote_files {名字: sha256}，run 按命令回 canned 输出。"""

    def __init__(self, remote_files=None, run_map=None):
        self.remote_files = dict(remote_files or {})
        self.run_map = run_map or {}
        self.put_calls = []
        self.run_calls = []
        self.closed = False

    def run(self, cmd):
        self.run_calls.append(cmd)
        handler = self.run_map.get(cmd)
        if callable(handler):
            return handler()
        if cmd.startswith("mkdir -p"):
            return (0, "", "")
        return (0, "", "")

    def sftp_listdir(self, path):
        return sorted(self.remote_files)

    def remote_sha256(self, path):
        name = os.path.basename(path)
        return self.remote_files.get(name)

    def sftp_put(self, local, remote):
        self.put_calls.append((local, remote))
        with open(local, "rb") as f:
            data = f.read()
        self.remote_files[os.path.basename(remote)] = _sha256_bytes(data)

    def close(self):
        self.closed = True


def _real_downloader(url, dest_path):
    """测试用下载器：从本地备份拷真实文件（SHA256 与大小与线上一致）。"""
    name = os.path.basename(url)
    src = os.path.join(REAL_FILES_DIR, name)
    shutil.copyfile(src, dest_path)


class DownloadVerifyTest(unittest.TestCase):
    """下载校验：SHA256 / 大小不符拒绝，正确文件通过。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sftp-rescue-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sha256_mismatch_rejected(self):
        """内容被篡改（大小对、SHA256 错）→ ValueError，拒绝使用。"""
        spec = BOOT_FILES[0]

        def bad_downloader(url, dest_path):
            with open(dest_path, "wb") as f:
                f.write(b"x" * spec["size"])

        with self.assertRaises(ValueError) as ctx:
            download_boot_files(self.tmp, specs=[spec],
                                downloader=bad_downloader)
        self.assertIn("SHA256", str(ctx.exception))

    def test_size_mismatch_rejected(self):
        """文件未下全（大小错）→ ValueError。"""
        spec = BOOT_FILES[0]

        def short_downloader(url, dest_path):
            with open(dest_path, "wb") as f:
                f.write(b"x" * 100)

        with self.assertRaises(ValueError) as ctx:
            download_boot_files(self.tmp, specs=[spec],
                                downloader=short_downloader)
        self.assertIn("大小不符", str(ctx.exception))

    def test_real_files_verify_ok(self):
        """真实文件（本地备份拷）大小与 SHA256 均通过。"""
        results = download_boot_files(self.tmp, downloader=_real_downloader)
        self.assertEqual(len(results), 2)
        by_name = {r["name"]: r for r in results}
        self.assertEqual(by_name["netboot.xyz.efi"]["size"], 1197056)
        self.assertEqual(by_name["netboot.xyz-arm64.efi"]["size"], 1198080)
        self.assertEqual(by_name["netboot.xyz.efi"]["arch"], "amd64")
        self.assertEqual(by_name["netboot.xyz-arm64.efi"]["arch"], "arm64")

    def test_tiny_spec_success(self):
        """小规格文件走同一校验路径（downloader 注入生效）。"""
        content = b"hello-sftp-rescue"
        spec = {"name": "tiny.efi", "arch": "amd64",
                "size": len(content), "sha256": _sha256_bytes(content)}

        def downloader(url, dest_path):
            with open(dest_path, "wb") as f:
                f.write(content)

        results = download_boot_files(self.tmp, specs=[spec],
                                      downloader=downloader)
        self.assertEqual(results[0]["name"], "tiny.efi")
        # 已存在且校验通过时不重下。
        calls = []
        download_boot_files(self.tmp, specs=[spec],
                            downloader=lambda u, d: calls.append(u))
        self.assertEqual(calls, [])


class ArchTest(unittest.TestCase):
    """arch 识别：ARM→arm64 文件、AMD→.efi 文件、形状识别。"""

    def test_arm_arch_names(self):
        for key in ("arm64", "aarch64", "ARM64"):
            spec = arch_file(key)
            self.assertIsNotNone(spec, key)
            self.assertEqual(spec["name"], "netboot.xyz-arm64.efi")
            self.assertEqual(spec["arch"], "arm64")

    def test_amd_arch_names(self):
        for key in ("amd64", "x86_64", "x64"):
            spec = arch_file(key)
            self.assertIsNotNone(spec, key)
            self.assertEqual(spec["name"], "netboot.xyz.efi")
            self.assertEqual(spec["arch"], "amd64")

    def test_shape_arm(self):
        spec = arch_file("VM.Standard.A1.Flex")
        self.assertIsNotNone(spec)
        self.assertEqual(spec["arch"], "arm64")

    def test_shape_amd(self):
        for shape in ("VM.Standard.E2.1.Micro", "VM.Standard.E5.Flex",
                      "VM.Optimized3.Flex"):
            spec = arch_file(shape)
            self.assertIsNotNone(spec, shape)
            self.assertEqual(spec["arch"], "amd64", shape)

    def test_unknown_returns_none(self):
        self.assertIsNone(arch_file(""))
        self.assertIsNone(arch_file(None))
        self.assertIsNone(arch_file("VM.Standard.Unknown.Flex"))


class EnsureFilesTest(unittest.TestCase):
    """已存在且一致时跳过重传；缺失/损坏才传，传完复核。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sftp-rescue-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_skip_when_remote_matches(self):
        """远端 SHA256 一致 → 不调 put，status=skipped。"""
        remote = {f["name"]: f["sha256"] for f in BOOT_FILES}
        conn = _FakeConnection(remote_files=remote)
        result = ensure_files_on_121(
            local_dir=self.tmp, downloader=_real_downloader, conn=conn)
        self.assertEqual(result["uploaded"], [])
        self.assertEqual(sorted(result["skipped"]),
                         sorted(f["name"] for f in BOOT_FILES))
        self.assertEqual(conn.put_calls, [])
        self.assertTrue(all(f["status"] == "skipped"
                            for f in result["files"]))

    def test_upload_when_missing_then_verify(self):
        """远端没有 → 传，传完复核通过，status=uploaded。"""
        conn = _FakeConnection(remote_files={})
        result = ensure_files_on_121(
            local_dir=self.tmp, downloader=_real_downloader, conn=conn)
        self.assertEqual(sorted(result["uploaded"]),
                         sorted(f["name"] for f in BOOT_FILES))
        self.assertEqual(len(conn.put_calls), 2)
        self.assertTrue(all(f["status"] == "uploaded"
                            for f in result["files"]))

    def test_reupload_when_remote_corrupt(self):
        """远端 SHA256 不符 → 重传。"""
        remote = {"netboot.xyz.efi": BOOT_FILES[0]["sha256"],
                  "netboot.xyz-arm64.efi": "0" * 64}
        conn = _FakeConnection(remote_files=remote)
        result = ensure_files_on_121(
            local_dir=self.tmp, downloader=_real_downloader, conn=conn)
        self.assertEqual(result["uploaded"], ["netboot.xyz-arm64.efi"])
        self.assertEqual(result["skipped"], ["netboot.xyz.efi"])


class CheckSftpTest(unittest.TestCase):
    """SFTP 连通检查与地址文本。"""

    def test_listdir_ok(self):
        conn = _FakeConnection(
            remote_files={f["name"]: f["sha256"] for f in BOOT_FILES})
        result = check_sftp(conn=conn)
        self.assertTrue(result["reachable"])
        self.assertEqual(result["host"], SFTP_HOST)
        self.assertEqual(result["port"], SFTP_PORT)
        self.assertEqual(result["path"], SFTP_REMOTE_DIR)
        self.assertEqual(result["files"],
                         ["netboot.xyz-arm64.efi", "netboot.xyz.efi"])

    def test_unreachable_returns_error_not_raise(self):
        class _BrokenConn(_FakeConnection):
            def sftp_listdir(self, path):
                raise OSError("Connection refused")

        result = check_sftp(conn=_BrokenConn())
        self.assertFalse(result["reachable"])
        self.assertIn("Connection refused", result["error"])

    def test_address_text_format(self):
        """地址文本格式：sftp://root@<ip>:<port><path>，无凭据。"""
        text = sftp_address_text()
        self.assertEqual(
            text, f"sftp://root@{SFTP_HOST}:{SFTP_PORT}{SFTP_REMOTE_DIR}")
        self.assertNotIn("password", text.lower())
        self.assertTrue(text.startswith("sftp://root@"))


class FirewallSystemTest(unittest.TestCase):
    """系统层防火墙：UFW 已放行 / 缺失补规则两种解析。"""

    def test_ufw_already_allowed(self):
        """UFW 启用且默认端口/tcp 已 ALLOW → allowed，不补规则。"""
        calls = []

        def run(cmd):
            calls.append(cmd)
            if cmd == "ufw status":
                return (0, "Status: active\n\n"
                           f"{SFTP_PORT}/tcp                  ALLOW       Anywhere\n",
                        "")
            return (0, "", "")

        result = check_firewall_system(run=run)
        self.assertEqual(result["manager"], "ufw")
        self.assertTrue(result["allowed"])
        self.assertFalse(result["fixed"])
        self.assertIsNone(result["warning"])
        self.assertEqual(calls, ["ufw status"])

    def test_ufw_missing_then_fixed(self):
        """UFW 启用但缺规则 → 补 `ufw allow`，复核通过 → fixed。"""
        state = {"allowed": False}

        def run(cmd):
            if cmd == "ufw status":
                if state["allowed"]:
                    return (0, "Status: active\n\n"
                               f"{SFTP_PORT}/tcp                  ALLOW       Anywhere\n",
                            "")
                return (0, "Status: active\n\n"
                           "22/tcp                   ALLOW       Anywhere\n",
                        "")
            if cmd == f"ufw allow {SFTP_PORT}/tcp":
                state["allowed"] = True
                return (0, "", "")
            return (0, "", "")

        result = check_firewall_system(run=run)
        self.assertEqual(result["manager"], "ufw")
        self.assertTrue(result["allowed"])
        self.assertTrue(result["fixed"])
        self.assertIsNone(result["warning"])

    def test_ufw_missing_fix_fails_warns(self):
        """补规则命令失败 → allowed=False + 明确警告，不静默成功。"""
        def run(cmd):
            if cmd == "ufw status":
                return (0, "Status: active\n", "")
            if cmd == f"ufw allow {SFTP_PORT}/tcp":
                return (1, "", "ERROR: problem running ufw")
            return (0, "", "")

        result = check_firewall_system(run=run)
        self.assertFalse(result["allowed"])
        self.assertFalse(result["fixed"])
        self.assertIsNotNone(result["warning"])
        self.assertIn(str(SFTP_PORT), result["warning"])

    def test_no_firewall_detected_defaults_allow(self):
        """四层都没规则 → 默认放行，带提示性警告。"""
        def run(cmd):
            if cmd == "ufw status":
                return (0, "Status: inactive\n", "")
            if cmd == "firewall-cmd --state":
                return (1, "", "not running")
            return (0, "", "")

        result = check_firewall_system(run=run)
        self.assertEqual(result["manager"], "none")
        self.assertTrue(result["allowed"])
        self.assertIsNotNone(result["warning"])

    def test_never_uses_systemctl_for_ufw(self):
        """绝不用 `systemctl is-active ufw` 判断 UFW（UFW 不是常驻服务）。"""
        seen = []

        def run(cmd):
            seen.append(cmd)
            return (0, f"Status: active\n{SFTP_PORT}/tcp ALLOW Anywhere\n", "")

        check_firewall_system(run=run)
        self.assertTrue(all("systemctl" not in c for c in seen))


def _sl_get_response(rules):
    return {"data": {"ingress-security-rules": rules}}


def _nsg_rules_response(rules):
    return {"data": rules}


class FirewallOciTest(unittest.TestCase):
    """OCI 层防火墙：缺失规则 + 权限不足 → 警告而非静默成功。"""

    def _cli_missing_rule(self, update_error=None):
        cli = MagicMock()
        cli.sdk_list_vnics.return_value = [{
            "id": "ocid1.vnic.oc1..xxxxxxxx",
            "is-primary": True,
            "subnet-id": FAKE_SUBNET,
            "nsg-ids": [],
        }]
        cli.sdk_get_subnet.return_value = {
            "security-list-ids": [FAKE_SL]}
        ssh_only = [{"protocol": "6", "source": "0.0.0.0/0",
                     "tcp-options": {"destination-port-range":
                                     {"min": 22, "max": 22}}}]

        def run(args):
            if args[:3] == ["network", "security-list", "get"]:
                return _sl_get_response(ssh_only)
            if args[:3] == ["network", "security-list", "update"]:
                if update_error is not None:
                    raise update_error
                return {"data": {"id": FAKE_SL}}
            raise AssertionError(f"unexpected cli.run: {args}")

        cli.run.side_effect = run
        return cli

    def test_missing_rule_permission_denied_warns(self):
        """缺默认端口规则、补规则报 NotAuthorized → 明确警告 + 缺失规则，
        不静默成功。"""
        cli = self._cli_missing_rule(
            update_error=AuthError("NotAuthorized: not authorized"))
        result = check_firewall_oci(cli, FAKE_COMPARTMENT,
                                    instance_id=FAKE_INSTANCE)
        self.assertTrue(result["checked"])
        self.assertEqual(result["status"], "missing_permission_denied")
        self.assertFalse(result["allowed"])
        self.assertFalse(result["fixed"])
        self.assertIsNotNone(result["missing_rule"])
        self.assertEqual(result["missing_rule"]["tcp-options"]
                         ["destination-port-range"]["min"], FIREWALL_PORT)
        self.assertIn("权限不", result["warning"])
        self.assertIn(str(FIREWALL_PORT), result["warning"])

    def test_allowed_rule_ok(self):
        """安全列表已有默认端口/tcp 入方向规则 → allowed，无警告。"""
        cli = MagicMock()
        cli.sdk_list_vnics.return_value = [{
            "id": "ocid1.vnic.oc1..xxxxxxxx",
            "is-primary": True,
            "subnet-id": FAKE_SUBNET,
            "nsg-ids": [],
        }]
        cli.sdk_get_subnet.return_value = {
            "security-list-ids": [FAKE_SL]}
        rules = [{"protocol": "6", "source": "0.0.0.0/0",
                  "tcp-options": {"destination-port-range":
                                  {"min": FIREWALL_PORT,
                                  "max": FIREWALL_PORT}}}]
        cli.run.return_value = _sl_get_response(rules)
        result = check_firewall_oci(cli, FAKE_COMPARTMENT,
                                    instance_id=FAKE_INSTANCE)
        self.assertEqual(result["status"], "allowed")
        self.assertTrue(result["allowed"])
        self.assertIsNone(result["warning"])

    def test_skipped_without_instance_or_subnet(self):
        """不给实例也不给子网 → skipped，明确说明未检查。"""
        cli = MagicMock()
        result = check_firewall_oci(cli, FAKE_COMPARTMENT)
        self.assertFalse(result["checked"])
        self.assertEqual(result["status"], "skipped")
        self.assertIn("未检查", result["warning"])
        cli.run.assert_not_called()

    def test_subnet_id_direct(self):
        """直接传 subnet_id 时不查 VNIC。"""
        cli = self._cli_missing_rule(
            update_error=AuthError("NotAuthorized"))
        result = check_firewall_oci(cli, FAKE_COMPARTMENT,
                                    subnet_id=FAKE_SUBNET)
        self.assertEqual(result["status"], "missing_permission_denied")
        cli.sdk_list_vnics.assert_not_called()


class StartSftpRescueTest(unittest.TestCase):
    """顶层串联：返回结构化结果，Web 与 Bot 共用。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sftp-rescue-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_full_flow_mocked(self):
        """全流程 mock：文件已备、SFTP 通、系统层无防火墙、
        OCI 层因当前账号下无 .121 而 skipped。"""
        def run(cmd):
            if cmd == "ufw status":
                return (0, "Status: inactive\n", "")
            if cmd == "firewall-cmd --state":
                return (1, "", "not running")
            if cmd.startswith("mkdir -p"):
                return (0, "", "")
            return (0, "", "")

        conn = _FakeConnection(remote_files={}, run_map={})
        conn.run = run
        cli = MagicMock()
        cli.sdk_list_instances.return_value = []
        result = start_sftp_rescue(
            cli=cli, compartment_id=FAKE_COMPARTMENT,
            downloader=_real_downloader,
            ssh_client_factory=lambda h, p, u, k: conn,
            local_dir=self.tmp)
        self.assertEqual(len(result["files"]), 2)
        for f in result["files"]:
            self.assertEqual(set(f), {"name", "sha256", "size", "arch"})
        self.assertEqual(sorted(result["transfer"]["uploaded"]),
                         sorted(["netboot.xyz-arm64.efi",
                                 "netboot.xyz.efi"]))
        self.assertEqual(result["sftp"]["host"], SFTP_HOST)
        self.assertEqual(result["sftp"]["port"], SFTP_PORT)
        self.assertEqual(result["sftp"]["address_text"],
                         sftp_address_text())
        self.assertEqual(result["firewall"]["system"]["manager"], "none")
        self.assertTrue(result["firewall"]["system"]["allowed"])
        self.assertEqual(result["firewall"]["oci"]["status"], "skipped")
        self.assertTrue(conn.closed)

    def test_arch_from_instance_shape(self):
        """instance_id 给了 → 按形状只备一个文件（ARM 实例只要 arm64）。"""
        conn = _FakeConnection(remote_files={})
        cli = MagicMock()
        cli.sdk_get_instance.return_value = {"shape": "VM.Standard.A1.Flex"}
        cli.sdk_list_instances.return_value = []
        result = start_sftp_rescue(
            cli=cli, compartment_id=FAKE_COMPARTMENT,
            instance_id=FAKE_INSTANCE,
            downloader=_real_downloader,
            ssh_client_factory=lambda h, p, u, k: conn,
            local_dir=self.tmp)
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(result["files"][0]["arch"], "arm64")
        self.assertEqual(result["files"][0]["name"],
                         "netboot.xyz-arm64.efi")


if __name__ == "__main__":
    unittest.main()
