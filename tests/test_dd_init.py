#!/usr/bin/env python3
"""DD 重装 + 初始化流程测试（oci/dd_init.py 与 boot_form 的 DD 分支）。

SSH 全 mock，不连真实机器。密码只用测试用的假值，绝不出现真实凭据。
"""

import gzip
import hashlib
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import oci.dd_init as dd_init
from oci.dd_init import (
    DD_DISABLED_MESSAGE,
    DD_FAILED_MARKER_PATH,
    DD_INSTALLER_MIN_INITRD_BYTES,
    DD_INSTALLER_MIN_KERNEL_BYTES,
    DD_INSTALLNET_SHA256,
    DD_SCRIPT_LOG_PATH,
    DD_SCRIPT_PATH,
    DD_SECURITY_DONE_PATH,
    DD_SECURITY_FAILED_PATH,
    DD_SSH_PORT,
    DD_TRIGGER_SSH_PORT,
    INIT_DONE_PATH,
    INIT_LOG_PATH,
    INIT_SCRIPT_PATH,
    ROOT_LOGIN_CONF,
    HostKeyChangedError,
    _drop_host_key,
    _pin_host_key,
    _read_dd_failed_marker,
    _read_dd_progress,
    _require_pinned_fingerprint,
    add_ssh_keys,
    build_dd_script,
    check_dd_security_markers,
    dd_debian_codename,
    dd_installnet_mirror,
    dd_netboot_sums_base,
    disable_password_login_on_host,
    enable_ipv6_delayed,
    rewrite_preseed_ipv6_auto,
    run_dd_init,
    run_init_script,
    start_dd_trigger_and_init,
    trigger_dd_via_ssh,
    validate_dd_password,
    verify_password_login,
    wait_for_dd,
)
from tgbot.boot_form import (
    build_preset,
    build_user_data,
    new_form,
)

DEBIAN13_OS_RELEASE = (
    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n'
    'NAME="Debian GNU/Linux"\n'
    'VERSION_ID="13"\n'
    'VERSION="13 (trixie)"\n'
    'ID=debian\n'
)

UBUNTU_OS_RELEASE = (
    'PRETTY_NAME="Ubuntu 24.04.5 LTS"\n'
    'NAME="Ubuntu"\n'
    'VERSION_ID="24.04"\n'
    'ID=ubuntu\n'
)

# v2.42.2：DD 全局禁用开关——本模块既有测试直接调 build_dd_script /
# trigger_dd_via_ssh / run_dd_init 等入口，默认关会全挂；setUpModule
# 里先开 DD，TestDDDisabled 类内再单独关掉测拒绝行为。
_ORIG_DD_ENABLED = None


def setUpModule():
    global _ORIG_DD_ENABLED
    _ORIG_DD_ENABLED = dd_init.DD_ENABLED
    dd_init.DD_ENABLED = True


def tearDownModule():
    dd_init.DD_ENABLED = _ORIG_DD_ENABLED


class TestDDDisabled(unittest.TestCase):
    """v2.42.2：DD 全局禁用时所有 DD 入口一律拒绝，绝不生成/上传脚本。"""

    def setUp(self):
        self._orig = dd_init.DD_ENABLED
        dd_init.DD_ENABLED = False

    def tearDown(self):
        dd_init.DD_ENABLED = self._orig

    def test_disabled_message(self):
        self.assertEqual(DD_DISABLED_MESSAGE, "DD 已暂停维护，请勿使用")
        self.assertFalse(dd_init.DD_ENABLED)

    def test_build_dd_script_refuses(self):
        with self.assertRaisesRegex(RuntimeError, "DD 已暂停维护"):
            build_dd_script("a" * 32)

    def test_trigger_returns_disabled_without_ssh(self):
        # 拒绝在任何 SSH 之前返回：不连真实机器、不传脚本。
        with mock.patch("oci.dd_init._ssh_connect") as connect:
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        connect.assert_not_called()
        self.assertFalse(ok)
        self.assertIn("DD 已暂停维护", message)

    def test_start_dd_trigger_and_init_refuses(self):
        with self.assertRaisesRegex(RuntimeError, "DD 已暂停维护"):
            start_dd_trigger_and_init("203.0.113.10", "c" * 32, "")

    def test_run_dd_init_refuses(self):
        with self.assertRaisesRegex(RuntimeError, "DD 已暂停维护"):
            run_dd_init("203.0.113.10", "d" * 32, "")

    def test_enable_ipv6_delayed_refuses(self):
        # 延时开启 IPv6 也是 DD 入口：禁用时不连 SSH 直接拒绝。
        with mock.patch("oci.dd_init._ssh_connect") as connect:
            with self.assertRaisesRegex(RuntimeError, "DD 已暂停维护"):
                enable_ipv6_delayed("203.0.113.10", "e" * 32,
                                    sleep=lambda s: None)
        connect.assert_not_called()


class _FakeStdout:
    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text.encode("utf-8")


class _FakeSFTPFile:
    def __init__(self, store, path):
        self._store = store
        self._path = path
        self._buf = io.StringIO()

    def write(self, data):
        self._buf.write(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._store[self._path] = self._buf.getvalue()
        return False


class _FakeSFTP:
    def __init__(self, store):
        self.store = store
        self.chmod_calls = []

    def file(self, path, mode):
        return _FakeSFTPFile(self.store, path)

    def stat(self, path):
        # v2.42.1：触发侧上传后用 sftp.stat 比大小；替身按已存内容算大小。
        if path not in self.store:
            raise IOError(f"no such file: {path}")
        return SimpleNamespace(
            st_size=len(self.store[path].encode("utf-8")))

    def chmod(self, path, mode):
        self.chmod_calls.append((path, mode))

    def close(self):
        pass


class _FakeSSHClient:
    """Paramiko SSHClient 的替身：exec_command 按命令返回预设输出。"""

    def __init__(self, outputs=None, sftp_store=None):
        # outputs: {命令前缀: (stdout, stderr)}
        self.outputs = outputs or {}
        self.commands = []
        self.sftp = _FakeSFTP(sftp_store if sftp_store is not None else {})
        self.closed = False

    def exec_command(self, command, timeout=None):
        self.commands.append(command)
        for prefix, (out, err) in self.outputs.items():
            if command.startswith(prefix):
                return None, _FakeStdout(out), _FakeStdout(err)
        if command.startswith("sha256sum "):
            # v2.42.1：触发侧上传后用远端 sha256sum 核对内容；替身对已存
            # 内容算真哈希（outputs 里预设了该前缀时以上面的预设为准，
            # 可用错哈希模拟上传损坏）。
            path = command.split(None, 1)[1].strip()
            content = self.sftp.store.get(path, "")
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            return None, _FakeStdout(f"{digest}  {path}\n"), _FakeStdout("")
        return None, _FakeStdout(""), _FakeStdout("")

    def open_sftp(self):
        return self.sftp

    def close(self):
        self.closed = True


class _TruncatingSFTPFile:
    """只存一半内容的 SFTP 文件替身：模拟上传中途截断。"""

    def __init__(self, store, path):
        self._store = store
        self._path = path
        self._buf = io.StringIO()

    def write(self, data):
        self._buf.write(data[:len(data) // 2])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._store[self._path] = self._buf.getvalue()
        return False


class _TruncatingSFTP(_FakeSFTP):
    """上传截断的 SFTP 替身：stat 读到的大小只有实际一半。"""

    def file(self, path, mode):
        return _TruncatingSFTPFile(self.store, path)


class _TruncatingClient(_FakeSSHClient):
    """上传截断的 SSH 替身（v2.42.1 上传校验测试用）。"""

    def __init__(self):
        super().__init__({"test -f /root/mbot-dd.log": ("DD_STARTED\n", "")})
        self.sftp = _TruncatingSFTP(self.sftp.store)


class TestBuildDdScriptSecurity(unittest.TestCase):
    """S6：DD 脚本不再 wget --no-check-certificate，改 curl+SHA256 校验；
    密码严格字符集校验，含注入字符直接拒绝。"""

    def test_no_wget_no_check_certificate(self):
        script = build_dd_script("a" * 32)
        self.assertNotIn("wget", script)
        self.assertNotIn("--no-check-certificate", script)
        self.assertIn("curl -fsSL --proto '=https'", script)
        self.assertIn("sha256sum -c -", script)
        self.assertIn(DD_INSTALLNET_SHA256, script)
        self.assertIn("SHA256 校验失败，拒绝执行", script)

    def test_password_with_quote_rejected(self):
        for bad in ("abc'def", 'abc"def', "abc:def", "abc\ndef",
                    "abc def", "abc;def", "abc$def", "abc`def",
                    "abc\\def", "abc|def", ""):
            with self.assertRaises(ValueError, msg=repr(bad)):
                build_dd_script(bad)

    def test_uuid_password_accepted(self):
        import uuid
        script = build_dd_script(str(uuid.uuid4()))
        self.assertIn("InstallNET.sh", script)

    def test_validate_dd_password_allows_safe_chars(self):
        self.assertEqual(validate_dd_password("Abc-123_456.78"), "Abc-123_456.78")

    def test_password_quoted_with_shlex_quote(self):
        # 密码经 shlex.quote() 引用进 -pwd 参数：UUID 形式（无 shell 含义
        # 字符）时 quote 原样返回，脚本里仍是 -pwd <uuid>。
        import shlex
        pwd = "a1b2c3d4-e5f6-4a7b-8c9d-e0f1a2b3c4d5"
        script = build_dd_script(pwd)
        self.assertIn("-pwd %s" % shlex.quote(pwd), script)
        self.assertNotIn("-pwd '%s'" % pwd, script)


class _FakePKey:
    def __init__(self, fp_bytes):
        self._fp = fp_bytes

    def get_fingerprint(self):
        return self._fp


class TestHostKeyPinning(unittest.TestCase):
    """S6：host key 首次钉住、之后比对，指纹变即抛错。"""

    def test_first_seen_pins(self):
        store = {}
        _pin_host_key(store, "203.0.113.10", _FakePKey(b"\x01\x02\x03"))
        self.assertEqual(store["203.0.113.10"], "010203")

    def test_same_fingerprint_ok(self):
        store = {"203.0.113.10": "010203"}
        _pin_host_key(store, "203.0.113.10", _FakePKey(b"\x01\x02\x03"))

    def test_changed_fingerprint_raises(self):
        store = {"203.0.113.10": "010203"}
        with self.assertRaises(HostKeyChangedError):
            _pin_host_key(store, "203.0.113.10", _FakePKey(b"\x09\x09\x09"))

    def test_expected_fingerprint_mismatch_raises(self):
        with self.assertRaises(HostKeyChangedError):
            _pin_host_key({}, "203.0.113.10", _FakePKey(b"\x01\x02"),
                          expected="aabbcc")

    def test_wait_for_dd_stops_on_host_key_change(self):
        events = []
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=HostKeyChangedError("指纹变了")):
            ok = wait_for_dd("203.0.113.10", "pw", timeout=60,
                             poll_interval=0.01,
                             on_host_key_mismatch=lambda ip: events.append(ip))
        self.assertFalse(ok)
        self.assertEqual(events, ["203.0.113.10"])

    def test_full_flow_emits_host_key_changed_event(self):
        events = []

        def fake_wait(public_ip, password, **kwargs):
            kwargs["on_host_key_mismatch"](public_ip)
            return False

        with mock.patch("oci.dd_init.wait_for_dd",
                        side_effect=fake_wait):
            ok = run_dd_init("203.0.113.10", "pw", "",
                             instance_name="test-1",
                             on_event=lambda t, m: events.append(t))
        self.assertFalse(ok)
        self.assertIn("dd_host_key_changed", events)
        self.assertNotIn("dd_timeout", events)


class _PortKeyFakeClient:
    """模拟一台正在 DD 的实例：22 是旧系统（Ubuntu 指纹），目标端口是
    新系统（Debian 指纹）；目标端口在旧系统被连上后才通（复现 web-g34：
    watcher 先连上 22，Debian 上来后才连上目标端口）。"""

    UBUNTU_FP = b"\x01\x02\x03"
    DEBIAN_FP = b"\x09\x09\x09"

    def __init__(self):
        self.port = None
        self.saw_ubuntu = False
        self.closed = False

    def load_system_host_keys(self):
        pass

    def set_missing_host_key_policy(self, policy):
        pass

    def connect(self, hostname, port, username, password, timeout=None,
                banner_timeout=None, auth_timeout=None, look_for_keys=False,
                allow_agent=False):
        if port == DD_SSH_PORT and not self.saw_ubuntu:
            raise ConnectionRefusedError("16789 not up yet")
        self.port = port
        if port == 22:
            self.saw_ubuntu = True

    def get_transport(self):
        fp = self.UBUNTU_FP if self.port == 22 else self.DEBIAN_FP
        return SimpleNamespace(
            get_remote_server_key=lambda: _FakePKey(fp))

    def close(self):
        self.closed = True


class _ChangingKeyFakeClient:
    """目标端口指纹在两次连接间变了（真中间人情形），22 始终不通。"""

    def __init__(self):
        self.port = None
        self.connects_dd_port = 0
        self.closed = False

    def load_system_host_keys(self):
        pass

    def set_missing_host_key_policy(self, policy):
        pass

    def connect(self, hostname, port, username, password, timeout=None,
                banner_timeout=None, auth_timeout=None, look_for_keys=False,
                allow_agent=False):
        if port == 22:
            raise ConnectionRefusedError("22 down")
        self.port = port
        self.connects_dd_port += 1

    def get_transport(self):
        fp = (b"\x09\x09\x09" if self.connects_dd_port == 1
              else b"\x08\x08\x08")
        return SimpleNamespace(
            get_remote_server_key=lambda: _FakePKey(fp))

    def close(self):
        self.closed = True


def _fake_paramiko_for_dd(client):
    return SimpleNamespace(
        MissingHostKeyPolicy=object,
        RejectPolicy=object,
        SSHClient=lambda: client)


class TestWaitForDdPortScopedPinning(unittest.TestCase):
    """v2.41.1：host key 按 (IP, 端口) 钉住。web-g34 实测：watcher 先
    连上 22（旧系统 Ubuntu 指纹），Debian 上来后连上目标端口（新指纹）
    ——两端指纹不同是重装的正常结果，必须放行；同一端点指纹变了才
    是中间人，必须停。"""

    def test_ubuntu_then_debian_completes(self):
        client = _PortKeyFakeClient()
        store = {}

        def _run_ssh_command(client, command, timeout=30):
            if client.port == 22:
                return UBUNTU_OS_RELEASE, ""
            return DEBIAN13_OS_RELEASE, ""

        with mock.patch("oci.dd_init._load_paramiko",
                        return_value=_fake_paramiko_for_dd(client)), \
                mock.patch("oci.dd_init._run_ssh_command",
                           side_effect=_run_ssh_command):
            ok = wait_for_dd("203.0.113.10", "pw", timeout=60,
                             poll_interval=0.01, host_key_store=store)
        self.assertTrue(ok)
        # 两端各钉各的指纹，键是 (IP, 端口)。
        self.assertEqual(store.get(("203.0.113.10", 22)), "010203")
        self.assertEqual(store.get(("203.0.113.10", DD_SSH_PORT)), "090909")

    def test_same_port_key_change_still_stops(self):
        client = _ChangingKeyFakeClient()
        events = []
        with mock.patch("oci.dd_init._load_paramiko",
                        return_value=_fake_paramiko_for_dd(client)), \
                mock.patch("oci.dd_init._run_ssh_command",
                           return_value=(UBUNTU_OS_RELEASE, "")):
            ok = wait_for_dd("203.0.113.10", "pw", timeout=60,
                             poll_interval=0.01, host_key_store={},
                             on_host_key_mismatch=lambda ip: events.append(ip))
        self.assertFalse(ok)
        self.assertEqual(events, ["203.0.113.10"])


class TestBuildDdScript(unittest.TestCase):
    def test_dd_script_contains_installnet_command(self):
        pwd = "a" * 32  # 测试用假密码
        script = build_dd_script(pwd)
        self.assertTrue(script.startswith("#!/bin/bash"))
        self.assertIn("InstallNET.sh", script)
        self.assertIn("-debian 13", script)
        self.assertIn(f'-port "{DD_SSH_PORT}"', script)
        # IPv6 默认关：安装时一律加 --setipv6 0（新系统以 ipv6.disable=1
        # 启动）与 --networkstack ipv4（preseed 不写 inet6 static 段，
        # 首次启动只有 IPv4）；只加前者不够，static 段照写、首次启动
        # ifup 仍会因协议栈缺失失败并回滚（见 oci/dd_init.py 注释）。
        self.assertIn("--setipv6 0", script)
        self.assertIn("--networkstack ipv4", script)
        self.assertLess(script.index("bash InstallNET.sh"),
                        script.index("--setipv6 0"))
        # 默认（纯 IPv4）不嵌 preseed 改写步骤，也不嵌 initrd 打包步骤。
        self.assertNotIn("preseed IPv6", script)
        self.assertNotIn("rewrite_preseed_ipv6_auto", script)
        self.assertNotIn("cpio", script)
        self.assertNotIn("_dd_repack_initrd", script)
        # S6：密码经 shlex.quote() 引用（安全字符原样返回，不再手写单引号）。
        import shlex
        self.assertIn("-pwd %s" % shlex.quote(pwd), script)
        self.assertIn('-swap "1024"', script)
        self.assertIn("leitbogioro", script)

    def test_enable_ipv6_true_drops_no_ipv6_args_and_adds_rewrite(self):
        # 勾选 IPv6 时：安装命令不加禁 IPv6 开关（BiStack 正常探测），
        # P1 校验通过后多一步 preseed 改写（static→auto，内嵌同一份
        # rewrite_preseed_ipv6_auto 源码）；改不掉时写 DD_FAILED 标记、
        # 重启回原系统（复用 P1 失败回退路径）。
        pwd = "a" * 32
        script = build_dd_script(pwd, enable_ipv6=True)
        self.assertNotIn("--setipv6 0", script)
        self.assertNotIn("--networkstack ipv4", script)
        self.assertIn("bash InstallNET.sh", script)
        # 改写步骤在 InstallNET 命令之后、进安装器的 reboot 之前。
        self.assertLess(script.index("bash InstallNET.sh"),
                        script.index("preseed IPv6"))
        self.assertLess(script.index("preseed IPv6"),
                        script.index("preseed IPv6 rewrite ok"))
        self.assertIn("python3 - /tmp/boot/preseed.cfg <<'PYEOF'", script)
        self.assertIn("rewrite_preseed_ipv6_auto", script)
        self.assertIn("preseed IPv6 static->auto rewrite failed", script)
        self.assertIn(DD_FAILED_MARKER_PATH, script)
        # 五处 sleep 5; reboot：SHA 校验失败、改写成功且 initrd 打包校验
        # 通过进安装器、打包/校验失败回原系统、改写失败回原系统、
        # 安装器校验失败回原系统。
        self.assertEqual(script.count("sleep 5; reboot"), 5)
        # 显式 False 与默认一致。
        self.assertEqual(build_dd_script(pwd, enable_ipv6=False),
                         build_dd_script(pwd))

    def test_enable_ipv6_true_repacks_initrd_and_verifies_preseed(self):
        # v2.43.1 根因修复：InstallNET 在 L4504 已把 /tmp/boot 打进 initrd，
        # 只改磁盘上的 preseed.cfg 安装器看不到（v2.43.0 5 轮 0/5）。改写成功后
        # 必须用 InstallNET 同款命令重新打包、拷回安装器用的位置、再解包校验。
        pwd = "a" * 32
        script = build_dd_script(pwd, enable_ipv6=True)
        # 打包函数存在：InstallNET 同款命令 + 拷回两条路 + 解包校验。
        self.assertIn("_dd_repack_initrd() {", script)
        self.assertIn("find . | cpio -o -H newc | gzip -1", script)
        self.assertIn("> /tmp/initrd.img", script)
        self.assertIn("cp /tmp/initrd.img /boot/initrd.img", script)
        self.assertIn("$HOME/loader/initrd.img", script)
        self.assertIn("gzip -dc /tmp/initrd.img | cpio -id", script)
        self.assertIn("gzip -t /tmp/initrd.img", script)
        self.assertIn("grep -o \"inet6 auto\"", script)
        self.assertIn("repacked initrd preseed still has", script)
        # 缺 cpio/gzip、/tmp/boot 不存在都判失败（fail closed）。
        self.assertIn("cpio not found", script)
        self.assertIn("gzip not found", script)
        self.assertIn("/tmp/boot missing", script)
        # 顺序：改写成功 → 打包 → 校验通过 → 进安装器的 reboot。
        self.assertLess(script.index("preseed IPv6 rewrite ok"),
                        script.index("if _dd_repack_initrd; then"))
        self.assertLess(script.index("if _dd_repack_initrd; then"),
                        script.index("initrd repacked and verified"))
        self.assertLess(script.index("initrd repacked and verified"),
                        script.rindex("sleep 5; reboot"))
        # 打包/校验失败写 DD_FAILED 标记（含具体原因）、清一次性启动项、
        # 重启回原系统；标记必须写到真正的 /root/mbot-dd-failed，不能是
        # 未插值的字面量占位符。
        self.assertIn("initrd repack/verify failed", script)
        self.assertIn(DD_FAILED_MARKER_PATH, script)
        self.assertNotIn("{DD_FAILED_MARKER_PATH}", script)
        self.assertNotIn("{DD_FAILED_MARKER_PREFIX}", script)

    def test_dd_script_uses_given_password_only(self):
        # 密码是调用方传进来的参数；模块里没有任何硬编码密码。
        script = build_dd_script("test-password-123")
        self.assertIn("test-password-123", script)
        # 换一个密码，脚本里的密码也跟着换（证明没有写死）。
        script2 = build_dd_script("another-password-456")
        self.assertIn("another-password-456", script2)
        self.assertNotIn("test-password-123", script2)

    def test_dd_script_reboots_unconditionally(self):
        """InstallNET.sh 上游结尾只打印让手动输 reboot 就 exit 1，
        不自动重启；生成的脚本必须在它后面无条件 reboot，否则 DD
        永远等不到新系统而 30 分钟超时。v2.42.0：reboot 不再紧跟在
        InstallNET 命令同一行（中间多了 GRUB 默认恢复与安装器文件
        校验），但成功路径与校验失败路径都必须以 sleep 5; reboot
        结束，且不能用 && 链（InstallNET 正常走完也 exit 1）。"""
        pwd = "d" * 32
        script = build_dd_script(pwd)
        # DD 命令和最后的 reboot 用分号链起来（InstallNET.sh 正常走完
        # 也 exit 1，用 && 链永远跑不到 reboot，所以必须用 ;，不能用 &&）。
        self.assertNotIn("&& reboot", script)
        self.assertIn("sleep 5; reboot", script)
        # 顺序：InstallNET → GRUB 默认恢复 → 文件校验 → 进安装器的 reboot。
        # 注意第一个 "sleep 5; reboot" 在 SHA 校验失败分支（InstallNET
        # 之前，失败即回原系统），所以这里用最后一个 reboot 断言。
        self.assertLess(script.index("bash InstallNET.sh"),
                        script.index("_dd_restore_grub_default"))
        self.assertLess(script.index("_dd_restore_grub_default"),
                        script.index("_dd_installer_files_ok"))
        self.assertLess(script.index("_dd_installer_files_ok"),
                        script.index("installer files ok, rebooting"))
        self.assertLess(script.index("installer files ok, rebooting"),
                        script.rindex("sleep 5; reboot"))
        # 三处 sleep 5; reboot：SHA 校验失败路径、成功进安装器路径、
        # 安装器校验失败回原系统路径。
        self.assertEqual(script.count("sleep 5; reboot"), 3)


# Case B 的 late_command 样例（InstallNET.sh L2881-2882 的展开形式：
# in-target sed 追加 iface inet6 static + address + netmask + gateway
# + dns-nameservers 五段；$a 后面的制表符在文件里是反斜杠+t）。
_PRESEED_CASE_B = """d-i debian-installer/locale string en_US.UTF-8
d-i netcfg/get_ipaddress string 10.0.0.72
d-i preseed/late_command string in-target sed -i '$aiface enp0s6 inet6 static' /etc/network/interfaces; in-target sed -i '$a\\taddress 2603:c024:c021:1d01:0:b900:1705:d4bf' /etc/network/interfaces; in-target sed -i '$a\\tnetmask 64' /etc/network/interfaces; in-target sed -i '$a\\tgateway fe80::200:17ff:fec0:fdd1' /etc/network/interfaces; in-target sed -i '$a\\tdns-nameservers 2001:4860:4860::8888 2606:4700:4700::1111' /etc/network/interfaces; in-target sh -c 'echo done'
d-i finish-install/reboot_in_progress note
"""


class TestRewritePreseedIpv6Auto(unittest.TestCase):
    """rewrite_preseed_ipv6_auto：把 preseed 里 InstallNET 写的 IPv6
    static 五段追加改成一段 inet6 auto（方案 (b)）；纯文本变换，
    认不出 / 不敢改时一律 refused，调用方按失败处理。"""

    def test_case_b_single_nic_rewritten(self):
        new_text, status, detail = rewrite_preseed_ipv6_auto(_PRESEED_CASE_B)
        self.assertEqual(status, "rewritten", detail)
        self.assertIn("iface enp0s6 inet6 auto", new_text)
        self.assertNotIn("inet6 static", new_text)
        # 只改 IPv6 五段：IPv4 的 netcfg 行与其它行原样不动。
        self.assertIn("d-i netcfg/get_ipaddress string 10.0.0.72",
                      new_text)
        self.assertIn("d-i debian-installer/locale string en_US.UTF-8",
                      new_text)
        self.assertIn("in-target sh -c 'echo done'", new_text)
        self.assertIn("d-i finish-install/reboot_in_progress note",
                      new_text)
        # 五段合成一段：late_command 里 inet6 auto 恰一次。
        late = [ln for ln in new_text.splitlines()
                if "late_command" in ln][0]
        self.assertEqual(late.count("inet6 auto"), 1)

    def test_case_b_tab_variants_rewritten(self):
        # $a 后面的分隔符三种写法都认：真 TAB、空格。
        for sep in ("\t", " "):
            text = _PRESEED_CASE_B.replace("\\t", sep)
            new_text, status, detail = rewrite_preseed_ipv6_auto(text)
            self.assertEqual(status, "rewritten",
                             f"sep={sep!r}: {detail}")
            self.assertIn("iface enp0s6 inet6 auto", new_text)
            self.assertNotIn("inet6 static", new_text)

    def test_case_b_multi_nic_only_ipv6_rewritten(self):
        # 多网卡：late_command 里另有一段 IPv4 dhcp 追加（eth1），只改
        # IPv6 五段，IPv4 追加原样不动。
        late = (
            "d-i preseed/late_command string "
            "in-target sed -i '$aiface eth1 inet dhcp' "
            "/etc/network/interfaces; "
            "in-target sed -i '$aiface enp0s6 inet6 static' "
            "/etc/network/interfaces; "
            "in-target sed -i '$a\\taddress "
            "2603:c024:c021:1d01:0:b900:1705:d4bf' "
            "/etc/network/interfaces; "
            "in-target sed -i '$a\\tnetmask 64' "
            "/etc/network/interfaces; "
            "in-target sed -i '$a\\tgateway fe80::200:17ff:fec0:fdd1' "
            "/etc/network/interfaces; "
            "in-target sed -i '$a\\tdns-nameservers "
            "2001:4860:4860::8888 2606:4700:4700::1111' "
            "/etc/network/interfaces\n")
        new_text, status, detail = rewrite_preseed_ipv6_auto(late)
        self.assertEqual(status, "rewritten", detail)
        self.assertIn("iface eth1 inet dhcp", new_text)
        self.assertIn("iface enp0s6 inet6 auto", new_text)
        self.assertNotIn("inet6 static", new_text)

    def test_ipv4_manual_netcfg_plus_ipv6_static(self):
        # IPv4 手动 netcfg + late_command IPv6 static：只改 IPv6，
        # IPv4 行不动（netcfg 的值不含冒号，不是 Case A）。
        new_text, status, detail = rewrite_preseed_ipv6_auto(_PRESEED_CASE_B)
        self.assertEqual(status, "rewritten", detail)
        self.assertIn("d-i netcfg/get_ipaddress string 10.0.0.72",
                      new_text)

    def test_case_a_refused(self):
        # Case A：d-i netcfg 手动配了 IPv6（static 段由安装器自己写，
        # 改 late_command 够不着）→ 拒绝，原文不动。
        text = _PRESEED_CASE_B.replace(
            "d-i netcfg/get_ipaddress string 10.0.0.72",
            "d-i netcfg/get_ipaddress string 2603:c024:c021:1d01::5")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "refused")
        self.assertEqual(new_text, text)
        self.assertIn("Case A", detail)

    def test_already_auto(self):
        # late_command 里 IPv6 已是 auto 且无 static：无需改动。
        text = _PRESEED_CASE_B.replace(
            "in-target sed -i '$aiface enp0s6 inet6 static' "
            "/etc/network/interfaces; ",
            "in-target sed -i '$aiface enp0s6 inet6 auto' "
            "/etc/network/interfaces; ")
        # 删掉其余四段（auto 只需一段），否则仍含 address 等追加。
        for seg in ("address 2603:c024:c021:1d01:0:b900:1705:d4bf",
                    "netmask 64", "gateway fe80::200:17ff:fec0:fdd1",
                    "dns-nameservers 2001:4860:4860::8888 "
                    "2606:4700:4700::1111"):
            text = text.replace(
                "in-target sed -i '$a\\t%s' /etc/network/interfaces; "
                % seg, "")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "already-auto", detail)
        self.assertEqual(new_text, text)

    def test_no_ipv6_refused(self):
        # late_command 里根本没有 IPv6 段：无可改，拒绝。
        text = ("d-i preseed/late_command string "
                "in-target sh -c 'echo done'\n")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "refused")
        self.assertEqual(new_text, text)

    def test_no_late_command_refused(self):
        text = ("d-i debian-installer/locale string en_US.UTF-8\n"
                "d-i netcfg/get_ipaddress string 10.0.0.72\n")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "refused")
        self.assertEqual(new_text, text)

    def test_multiple_static_refused(self):
        # 多个 inet6 static 段：不敢猜改哪段，拒绝。
        text = _PRESEED_CASE_B.replace(
            "in-target sh -c 'echo done'",
            "in-target sed -i '$aiface eth1 inet6 static' "
            "/etc/network/interfaces; in-target sh -c 'echo done'")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "refused")
        self.assertEqual(new_text, text)

    def test_unrecognized_format_refused(self):
        # 有 static 段但五段追加格式认不出（缺 dns-nameservers 段）：
        # 拒绝，不猜。
        text = _PRESEED_CASE_B.replace(
            "; in-target sed -i '$a\\tdns-nameservers "
            "2001:4860:4860::8888 2606:4700:4700::1111' "
            "/etc/network/interfaces", "")
        new_text, status, detail = rewrite_preseed_ipv6_auto(text)
        self.assertEqual(status, "refused")
        self.assertEqual(new_text, text)


class TestPreseedRewriteScriptEndToEnd(unittest.TestCase):
    """从生成的 DD 脚本里抽出内嵌的 preseed 改写 heredoc，用系统
    Python 对临时 preseed 文件真跑一遍：改写步骤与单元测试测的是
    同一份逻辑（inspect.getsource 取源码），不是两份手写副本。"""

    def _extract_heredoc(self):
        script = build_dd_script("a" * 32, enable_ipv6=True)
        marker = "python3 - /tmp/boot/preseed.cfg <<'PYEOF'"
        start = script.index(marker)
        body_start = script.index("\n", start) + 1
        end = script.index("\nPYEOF", body_start)
        return script[body_start:end]

    def _run_heredoc(self, preseed_text):
        heredoc = self._extract_heredoc()
        with tempfile.TemporaryDirectory() as tmp:
            prog = os.path.join(tmp, "rewrite.py")
            preseed = os.path.join(tmp, "preseed.cfg")
            with open(prog, "w") as f:
                f.write(heredoc)
            with open(preseed, "w") as f:
                f.write(preseed_text)
            proc = subprocess.run(
                [sys.executable, prog, preseed],
                capture_output=True, text=True, timeout=30)
            with open(preseed) as f:
                after = f.read()
        return proc.returncode, proc.stdout + proc.stderr, after

    def test_embedded_script_rewrites_case_b(self):
        rc, out, after = self._run_heredoc(_PRESEED_CASE_B)
        self.assertEqual(rc, 0, out)
        self.assertIn("iface enp0s6 inet6 auto", after)
        self.assertNotIn("inet6 static", after)

    def test_embedded_script_refuses_case_a(self):
        text = _PRESEED_CASE_B.replace(
            "d-i netcfg/get_ipaddress string 10.0.0.72",
            "d-i netcfg/get_ipaddress string 2603:c024:c021:1d01::5")
        rc, out, after = self._run_heredoc(text)
        self.assertEqual(rc, 1, out)
        self.assertEqual(after, text)  # 拒绝时文件原样不动
        self.assertIn("refused", out)


class TestInitrdRepackEndToEnd(unittest.TestCase):
    """v2.43.1：改写 → 重新打包 initrd → 解包校验，全流程端到端。

    从生成的 DD 脚本里抽出真实的打包/解包/校验命令（只把 /tmp/boot、
    /tmp/initrd.img、$_dd_verify_dir 换成临时目录路径，命令本身一字不动），
    用系统 cpio/gzip 真跑一遍：证明改写后的 preseed 能进 initrd、且校验
    关卡能拦住没改好的 initrd。cpio 或 gzip 不可用时跳过（目标机 Ubuntu
    自带 cpio，InstallNET 自身 L4504 就用它；本机已装 cpio 2.15）。"""

    def _extract_repack_command(self):
        script = build_dd_script("a" * 32, enable_ipv6=True)
        start = script.index("(cd /tmp/boot && find . | cpio -o -H newc")
        end = script.index(") 2>/dev/null", start)
        return script[start:end + 1]

    def _extract_unpack_command(self):
        script = build_dd_script("a" * 32, enable_ipv6=True)
        start = script.index("(cd \"$_dd_verify_dir\" && gzip -dc "
                             "/tmp/initrd.img")
        end = script.index(") || ", start)
        return script[start:end + 1]

    def _run_bash(self, cmd):
        return subprocess.run(["bash", "-c", cmd], capture_output=True,
                              text=True, timeout=60)

    def _pack_and_unpack(self, bootdir, initrd_path, verifydir):
        # 打包：生成脚本里的原命令，只换路径。
        pack = (self._extract_repack_command()
                .replace("/tmp/boot", bootdir)
                .replace("/tmp/initrd.img", initrd_path))
        proc = self._run_bash(pack)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.getsize(initrd_path) > 0)
        # 解包：生成脚本里的原命令，只换路径。
        unpack = (self._extract_unpack_command()
                  .replace("$_dd_verify_dir", verifydir)
                  .replace("/tmp/initrd.img", initrd_path))
        proc = self._run_bash(unpack)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return os.path.join(verifydir, "preseed.cfg")

    def _verify_preseed(self, preseed_path):
        # 生成脚本里的校验逻辑（只换路径）：无 static 且 auto 恰一次。
        proc = self._run_bash(
            f"grep -q \"inet6 static\" \"{preseed_path}\"")
        self.assertNotEqual(proc.returncode, 0,
                            "initrd 里的 preseed 仍有 inet6 static")
        proc = self._run_bash(
            "_dd_auto_count=\"$(grep -o \"inet6 auto\" "
            f"\"{preseed_path}\" | wc -l | tr -d ' ')\"; "
            "[ \"$_dd_auto_count\" = \"1\" ]")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_rewrite_pack_unpack_verify_roundtrip(self):
        if shutil.which("cpio") is None or shutil.which("gzip") is None:
            self.skipTest("本机无 cpio/gzip，跳过 initrd 打包端到端验证")
        with tempfile.TemporaryDirectory() as tmp:
            bootdir = os.path.join(tmp, "boot")
            os.makedirs(bootdir)
            with open(os.path.join(bootdir, "preseed.cfg"), "w") as f:
                f.write(_PRESEED_CASE_B)
            with open(os.path.join(bootdir, "init"), "w") as f:
                f.write("dummy init content\n")
            # 先跑内嵌改写程序（与 TestPreseedRewriteScriptEndToEnd 同款抽取）。
            script = build_dd_script("a" * 32, enable_ipv6=True)
            marker = "python3 - /tmp/boot/preseed.cfg <<'PYEOF'"
            start = script.index(marker)
            body_start = script.index("\n", start) + 1
            end = script.index("\nPYEOF", body_start)
            prog = os.path.join(tmp, "rewrite.py")
            with open(prog, "w") as f:
                f.write(script[body_start:end])
            proc = subprocess.run(
                [sys.executable, prog, os.path.join(bootdir, "preseed.cfg")],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            # 打包 → 解包 → 校验。
            initrd_path = os.path.join(tmp, "initrd.img")
            verifydir = os.path.join(tmp, "verify")
            os.makedirs(verifydir)
            preseed = self._pack_and_unpack(bootdir, initrd_path, verifydir)
            self.assertTrue(os.path.isfile(preseed))
            self._verify_preseed(preseed)
            with open(preseed) as f:
                self.assertIn("iface enp0s6 inet6 auto", f.read())

    def test_unrewritten_preseed_fails_verify(self):
        # 反例：没改写的 preseed（仍是 static）打包后，校验必须拦住——
        # 这正是 v2.43.0 5 轮 0/5 时安装器实际读到的东西。
        if shutil.which("cpio") is None or shutil.which("gzip") is None:
            self.skipTest("本机无 cpio/gzip，跳过 initrd 打包端到端验证")
        with tempfile.TemporaryDirectory() as tmp:
            bootdir = os.path.join(tmp, "boot")
            os.makedirs(bootdir)
            with open(os.path.join(bootdir, "preseed.cfg"), "w") as f:
                f.write(_PRESEED_CASE_B)  # 不改写，直接打包
            initrd_path = os.path.join(tmp, "initrd.img")
            verifydir = os.path.join(tmp, "verify")
            os.makedirs(verifydir)
            preseed = self._pack_and_unpack(bootdir, initrd_path, verifydir)
            with open(preseed) as f:
                self.assertIn("inet6 static", f.read())
            proc = self._run_bash(
                f"grep -q \"inet6 static\" \"{preseed}\"")
            self.assertEqual(proc.returncode, 0,
                             "未改写的 preseed 应含 inet6 static")


class TestBuildUserDataDd(unittest.TestCase):
    """v2.41.0：DD 时 build_user_data 不再返回 DD 脚本，而是纯密码
    cloud-config（实例先正常启动到 Ubuntu，DD 改由 SSH 触发）。"""

    def test_dd_returns_password_cloud_config_not_dd_script(self):
        pwd = "b" * 32
        init = "#!/bin/bash\necho init\n"
        user_data = build_user_data(pwd, init, dd=True)
        self.assertTrue(user_data.startswith("#cloud-config"))
        self.assertIn(f"root:{pwd}", user_data)
        self.assertIn("ssh_pwauth: true", user_data)
        self.assertIn("disable_root: false", user_data)
        self.assertIn("PermitRootLogin yes", user_data)
        # 不再是 DD 脚本：无 InstallNET、无 -port。
        self.assertNotIn("InstallNET.sh", user_data)
        self.assertNotIn("-port", user_data)
        # 初始化脚本不拼进 user-data（DD 后经 SSH 执行）
        self.assertNotIn("echo init", user_data)

    def test_dd_returns_same_config_as_root_only(self):
        pwd = "b" * 32
        self.assertEqual(build_user_data(pwd, None, dd=True),
                         build_user_data(pwd, None, dd=False))

    def test_dd_requires_root_password(self):
        with self.assertRaises(ValueError):
            build_user_data(None, "#!/bin/bash\necho x\n", dd=True)

    def test_no_dd_unchanged(self):
        pwd = "c" * 32
        user_data = build_user_data(pwd, "#!/bin/bash\necho hi\n", dd=False)
        self.assertIn("echo hi", user_data)
        self.assertNotIn("InstallNET.sh", user_data)


class TestBuildPresetDd(unittest.TestCase):
    FAKE_DEPLOY = {
        "availability_domain": "wgwP:AP-SINGAPORE-1-AD-1",
        "subnet_id": "ocid1.subnet.oc1.ap-singapore-1.ssssss",
        "ssh_keys_file": "/opt/rbot-clone/web/data/ssh_keys.pub",
        "image_aarch64": "ocid1.image.oc1.ap-singapore-1.aaa",
        "image_x86_64": "ocid1.image.oc1.ap-singapore-1.bbb",
        "ol_aarch64": "ocid1.image.oc1.ap-singapore-1.ol111",
        "ol_x86_64": "ocid1.image.oc1.ap-singapore-1.ol222",
    }

    def test_preset_carries_dd_flag(self):
        form = new_form()
        form.update({"cpu": "amd", "os": "ubuntu", "dd": True,
                     "root_login": True})
        preset = build_preset(form, deploy=self.FAKE_DEPLOY)
        self.assertTrue(preset["dd"])

    def test_preset_dd_defaults_off(self):
        form = new_form()
        form.update({"cpu": "amd", "os": "ubuntu"})
        preset = build_preset(form, deploy=self.FAKE_DEPLOY)
        self.assertFalse(preset["dd"])

    def test_dd_requires_root_login(self):
        form = new_form()
        form.update({"cpu": "amd", "os": "ubuntu", "dd": True,
                     "root_login": False})
        with self.assertRaises(ValueError):
            build_preset(form, deploy=self.FAKE_DEPLOY)


class TestWaitForDd(unittest.TestCase):
    def test_debian13_detected(self):
        client = _FakeSSHClient(
            {"cat /etc/os-release": (DEBIAN13_OS_RELEASE, "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            self.assertTrue(wait_for_dd("1.2.3.4", "pw",
                                        sleep=lambda s: None))

    def test_ubuntu_not_counted_as_dd_done(self):
        client = _FakeSSHClient(
            {"cat /etc/os-release": (UBUNTU_OS_RELEASE, "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            self.assertFalse(wait_for_dd("1.2.3.4", "pw", timeout=0.05,
                                         poll_interval=0.01,
                                         sleep=lambda s: None))

    def test_ssh_unreachable_times_out(self):
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=Exception("no route")):
            self.assertFalse(wait_for_dd("1.2.3.4", "pw", timeout=0.05,
                                         poll_interval=0.01,
                                         sleep=lambda s: None))


class TestRunInitScript(unittest.TestCase):
    def test_init_script_uploaded_and_run(self):
        store = {}
        client = _FakeSSHClient({
            f"test -f {INIT_DONE_PATH}": ("0\n", ""),
            f"tail -n 50 {INIT_LOG_PATH}": ("done ok\n", ""),
        }, sftp_store=store)
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, code, log = run_init_script(
                "1.2.3.4", "pw", "#!/bin/bash\necho init\n",
                sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertEqual(code, 0)
        self.assertIn("done ok", log)
        # 脚本已传到实例上且给了执行权限
        self.assertEqual(store[INIT_SCRIPT_PATH], "#!/bin/bash\necho init\n")
        self.assertIn((INIT_SCRIPT_PATH, 0o755), client.sftp.chmod_calls)
        # 以 nohup 后台跑
        self.assertTrue(any("nohup" in c for c in client.commands))

    def test_init_script_reenables_password_login(self):
        # 脚本跑完后强制开回密码登录（不管用户脚本是否关了它），
        # 完成标记仍取用户脚本的退出码。
        store = {}
        client = _FakeSSHClient({
            f"test -f {INIT_DONE_PATH}": ("0\n", ""),
            f"tail -n 50 {INIT_LOG_PATH}": ("done ok\n", ""),
        }, sftp_store=store)
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, code, log = run_init_script(
                "1.2.3.4", "pw", "#!/bin/bash\necho init\n",
                sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertEqual(code, 0)
        cmd = "\n".join(client.commands)
        self.assertIn("PasswordAuthentication yes", cmd)
        self.assertIn("PermitRootLogin yes", cmd)
        self.assertIn(ROOT_LOGIN_CONF, cmd)
        self.assertIn(f"echo $CODE > {INIT_DONE_PATH}", cmd)

    def test_init_script_nonzero_exit(self):
        client = _FakeSSHClient({
            f"test -f {INIT_DONE_PATH}": ("3\n", ""),
            f"tail -n 50 {INIT_LOG_PATH}": ("failed here\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, code, log = run_init_script(
                "1.2.3.4", "pw", "#!/bin/bash\nexit 3\n",
                sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertEqual(code, 3)
        self.assertIn("failed here", log)

    def test_init_script_timeout(self):
        client = _FakeSSHClient(
            {f"test -f {INIT_DONE_PATH}": ("", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, code, log = run_init_script(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                timeout=0.05, poll_interval=0.01,
                sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIsNone(code)


class TestPollIntervalsTightForSpeed(unittest.TestCase):
    def test_dd_wait_and_init_run_poll_10s(self):
        # DD 提速：完成检测的滞后平均是轮询间隔的一半。30 秒轮询时
        # DD 完成与初始化完成各滞后平均 15 秒、合计约 30 秒；改成
        # 10 秒后各滞后平均 5 秒、合计约 10 秒，产品侧整轮省约 20 秒。
        # 每轮只是一次 SSH 连入 + 一条命令，面板负载可忽略。
        self.assertEqual(dd_init.DD_WAIT_POLL_SECONDS, 10)
        self.assertEqual(dd_init.INIT_RUN_POLL_SECONDS, 10)
        # 超时仍放得宽：DD 30 分钟、初始化 60 分钟，不因轮询变密而缩短。
        self.assertEqual(dd_init.DD_WAIT_TIMEOUT_SECONDS, 30 * 60)
        self.assertEqual(dd_init.INIT_RUN_TIMEOUT_SECONDS, 60 * 60)


class TestVerifyPasswordLogin(unittest.TestCase):
    def test_verify_ok(self):
        client = _FakeSSHClient({
            "grep -E": ("ID=debian\nVERSION_ID=\"13\"\nactive\n"
                        "PasswordAuthentication yes\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = verify_password_login("1.2.3.4", "pw")
        self.assertTrue(ok)
        self.assertIn("已验证可用", detail)

    def test_verify_ssh_login_fails(self):
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=Exception("no route")):
            ok, detail = verify_password_login("1.2.3.4", "pw")
        self.assertFalse(ok)
        self.assertIn("登录失败", detail)

    def test_verify_status_mismatch(self):
        # 密码能登，但 drop-in 里没有 PasswordAuthentication yes。
        client = _FakeSSHClient({
            "grep -E": ("ID=debian\nVERSION_ID=\"13\"\nactive\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = verify_password_login("1.2.3.4", "pw")
        self.assertFalse(ok)
        self.assertIn("状态不符", detail)

    def test_verify_no_dropin_ok_when_not_required(self):
        # 没跑初始化脚本时 DD 后的系统里没有 drop-in，但密码登录本身
        # 可用：require_dropin=False 时只看系统与 sshd 状态，照样通过。
        client = _FakeSSHClient({
            "grep -E": ("ID=debian\nVERSION_ID=\"13\"\nactive\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = verify_password_login(
                "1.2.3.4", "pw", require_dropin=False)
        self.assertTrue(ok)
        self.assertIn("已验证可用", detail)


class TestRunDdInit(unittest.TestCase):
    def test_full_flow_emits_events(self):
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "root 密码登录已验证可用，"
                                               "sshd 运行中。")):
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-26",
                                 on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        self.assertIn("dd_done", events)
        self.assertIn("init_done", events)

    def test_full_flow_verify_failed_still_init_done(self):
        # 脚本已成功，验证失败不改 init 结果，但 init_done 里要带提醒。
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(False, "密码 SSH 登录失败：no route")):
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-26",
                                 on_event=lambda t, m: (events.append(t),
                                                        messages.append(m)))
        self.assertTrue(result)
        self.assertIn("init_done", events)
        self.assertIn("验证失败", " ".join(messages))

    def test_dd_timeout_reports_failure(self):
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=False):
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-26",
                                 on_event=lambda t, m: events.append(t))
        self.assertFalse(result)
        self.assertIn("dd_timeout", events)

    def test_no_script_still_tracks_dd_and_notifies(self):
        # 没初始化脚本也要跟踪 DD 完成并通知（2026-11-28 用户要求）：
        # DD 完成后不跑脚本，只验证系统就绪，同样发 dd_done 与 init_done。
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script") as run_script, \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "root 密码登录已验证可用，"
                                               "sshd 运行中。")):
            result = run_dd_init("1.2.3.4", "pw", None,
                                 instance_name="ARM_2026-11-28",
                                 on_event=lambda t, m: (events.append(t),
                                                        messages.append(m)))
        self.assertTrue(result)
        run_script.assert_not_called()
        self.assertIn("dd_done", events)
        self.assertIn("init_done", events)
        self.assertIn("无初始化脚本", " ".join(messages))

    def test_no_script_dd_done_message_differs(self):
        # 有脚本时 dd_done 说“开始执行初始化脚本”，没脚本时说“无初始化脚本”。
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")):
            run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                        instance_name="AMD_2026-11-26",
                        on_event=lambda t, m: messages.append(m))
        self.assertIn("开始执行初始化脚本", " ".join(messages))
        messages.clear()
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")):
            run_dd_init("1.2.3.4", "pw", "",
                        instance_name="ARM_2026-11-28",
                        on_event=lambda t, m: messages.append(m))
        self.assertIn("无初始化脚本", " ".join(messages))
        self.assertNotIn("开始执行初始化脚本", " ".join(messages))

    def test_full_flow_with_ssh_keys_calls_add_ssh_keys(self):
        # 回归：ssh_keys 非空时 run_dd_init 必须调 add_ssh_keys 补公钥，
        # 不能抛 NameError（add_ssh_keys 曾因 def 行丢失而未定义，
        # DD 收尾线程静默死亡、dd_done/init_done 永不触发）。
        # 假 SSH：grep 返回 ADDED（钥匙不存在，追加成功）。
        client = _FakeSSHClient(
            {"mkdir -p /root/.ssh": ("ADDED\n", "")})
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init._ssh_connect",
                           return_value=client):
            result = run_dd_init(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                instance_name="AMD_2026-11-26",
                ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                          "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                          " test-key-1"],
                on_event=lambda t, m: (events.append(t),
                                       messages.append(m)))
        self.assertTrue(result)
        self.assertIn("dd_done", events)
        self.assertIn("init_done", events)
        self.assertIn("已把 1 条 SSH 公钥补回", " ".join(messages))
        self.assertTrue(any("authorized_keys" in c
                            for c in client.commands))

    def test_enable_ipv6_off_by_default(self):
        # 默认不开 IPv6：run_dd_init 不调延时开启。
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.enable_ipv6_delayed") as mock_en:
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-26",
                                 on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        mock_en.assert_not_called()
        self.assertNotIn("ipv6_enabled", events)
        self.assertNotIn("ipv6_enable_failed", events)

    def test_enable_ipv6_true_emits_enabled_event(self):
        # 勾选 IPv6：DD + 初始化成功后延时开启，成功发 ipv6_enabled，
        # 返回仍是 True（DD/初始化已成功）。
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.enable_ipv6_delayed",
                           return_value=(True, "IPv6 已延时开启：地址 "
                                              "2603:c024:c021:1d01::1")) \
                        as mock_en:
            result = run_dd_init(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                instance_name="AMD_2026-11-26",
                enable_ipv6=True,
                expected_ipv6="2603:c024:c021:1d01::1",
                on_event=lambda t, m: (events.append(t),
                                       messages.append(m)))
        self.assertTrue(result)
        mock_en.assert_called_once()
        self.assertEqual(
            mock_en.call_args.kwargs["expected_ipv6"],
            "2603:c024:c021:1d01::1")
        self.assertIn("ipv6_enabled", events)
        self.assertIn("IPv6 已延时开启", " ".join(messages))

    def test_enable_ipv6_failed_still_returns_true(self):
        # 延时开启失败：明确发 ipv6_enable_failed，不改 DD/初始化已
        # 成功的结论（返回仍 True），绝不静默留关。
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.enable_ipv6_delayed",
                           return_value=(False, "延时开启 IPv6 失败："
                                              "重启后未出现 global IPv6 地址")):
            result = run_dd_init(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                instance_name="AMD_2026-11-26",
                enable_ipv6=True,
                on_event=lambda t, m: (events.append(t),
                                       messages.append(m)))
        self.assertTrue(result)
        self.assertIn("ipv6_enable_failed", events)
        self.assertIn("延时开启 IPv6 失败", " ".join(messages))

    def test_enable_ipv6_runs_with_no_init_script(self):
        # 没初始化脚本也走延时开启（DD 完成即开，不依赖脚本）。
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.enable_ipv6_delayed",
                           return_value=(True, "IPv6 已延时开启")) as mock_en:
            result = run_dd_init("1.2.3.4", "pw", None,
                                 instance_name="ARM_2026-11-28",
                                 enable_ipv6=True,
                                 on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        mock_en.assert_called_once()
        self.assertIn("ipv6_enabled", events)

    def test_enable_ipv6_skipped_when_init_fails(self):
        # 初始化失败时不延时开 IPv6（DD 流程已失败，失败已上报）。
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(False, 1, "boom")), \
                mock.patch("oci.dd_init.enable_ipv6_delayed") as mock_en:
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-26",
                                 enable_ipv6=True,
                                 on_event=lambda t, m: events.append(t))
        self.assertFalse(result)
        mock_en.assert_not_called()
        self.assertNotIn("ipv6_enabled", events)


class TestAddSshKeys(unittest.TestCase):
    """add_ssh_keys：DD 后把公钥补回 authorized_keys。"""

    KEY1 = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
            "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa test-key-1")
    KEY2 = ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCtestkeydata"
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa test-key-2")

    def test_empty_keys_no_ssh(self):
        # 空 / None keys 直接返回，不连 SSH。
        with mock.patch("oci.dd_init._ssh_connect") as connect:
            self.assertEqual(add_ssh_keys("1.2.3.4", "pw", []), (0, 0, None))
            self.assertEqual(add_ssh_keys("1.2.3.4", "pw", None),
                             (0, 0, None))
        connect.assert_not_called()

    def test_new_key_appended(self):
        client = _FakeSSHClient(
            {"mkdir -p /root/.ssh": ("ADDED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            added, present, err = add_ssh_keys("1.2.3.4", "pw", [self.KEY1])
        self.assertIsNone(err)
        self.assertEqual(added, 1)
        self.assertEqual(present, 1)
        self.assertEqual(len(client.commands), 1)
        cmd = client.commands[0]
        self.assertIn("/root/.ssh/authorized_keys", cmd)
        self.assertIn("test-key-1", cmd)

    def test_existing_key_skipped(self):
        # grep 命中（已存在）时不追加，新增 0 条、但 present 计 1
        #（P0-16 关密码的判断用 present，不是 added）。
        client = _FakeSSHClient(
            {"mkdir -p /root/.ssh": ("EXISTS\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            added, present, err = add_ssh_keys("1.2.3.4", "pw", [self.KEY1])
        self.assertIsNone(err)
        self.assertEqual(added, 0)
        self.assertEqual(present, 1)
        self.assertIn("EXISTS", client.commands[0])

    def test_mixed_new_and_existing(self):
        # 两条钥匙：第一条追加、第二条已存在，新增只计 1 条、
        # present 计 2 条。
        # 按命令里的 marker 区分（第一条的 base64 前 40 字符）。
        marker1 = self.KEY1.split()[1][:40]

        class _MixedClient(_FakeSSHClient):
            def exec_command(self, command, timeout=None):
                self.commands.append(command)
                if marker1 in command:
                    return None, _FakeStdout("ADDED\n"), _FakeStdout("")
                return None, _FakeStdout("EXISTS\n"), _FakeStdout("")

        client = _MixedClient()
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            added, present, err = add_ssh_keys("1.2.3.4", "pw",
                                               [self.KEY1, self.KEY2])
        self.assertIsNone(err)
        self.assertEqual(added, 1)
        self.assertEqual(present, 2)
        self.assertEqual(len(client.commands), 2)

class TestInstallnetHashOverrideRemoved(unittest.TestCase):
    """M15（2026-11-30 审计）：MBOT_INSTALLNET_SHA256 环境变量覆盖已删除，
    只认钉死的常量——环境变量再也换不掉预期哈希。"""

    def test_env_override_no_longer_applies(self):
        import os

        bogus = "00" * 32
        with mock.patch.dict(os.environ,
                             {"MBOT_INSTALLNET_SHA256": bogus}):
            script = build_dd_script("a" * 32)
        self.assertIn(DD_INSTALLNET_SHA256, script)
        self.assertNotIn(bogus, script)


class TestDdExpectedFingerprint(unittest.TestCase):
    """M15（2026-11-30 审计）：run_dd_init 接受 expected_fingerprint，
    全程只接受该指纹；不传时明确发 dd_host_key_unpinned 告警事件，
    而不是静默 TOFU。"""

    def _run(self, **kwargs):
        events = []
        kwargs.setdefault("on_event", lambda t, m: events.append(t))
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True) as fake_wait, \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")):
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-11-30", **kwargs)
        return result, events, fake_wait

    def test_expected_fingerprint_threaded_to_wait(self):
        result, events, fake_wait = self._run(
            expected_fingerprint="aabbccddeeff")
        self.assertTrue(result)
        self.assertEqual(
            fake_wait.call_args.kwargs.get("expected_fingerprint"),
            "aabbccddeeff")
        self.assertNotIn("dd_host_key_unpinned", events)

    def test_missing_expected_fingerprint_warns(self):
        result, events, _fake_wait = self._run()
        self.assertTrue(result)
        self.assertIn("dd_host_key_unpinned", events)
        self.assertIn("dd_done", events)

    def test_wait_for_dd_passes_expected_fingerprint(self):
        client = _FakeSSHClient(
            {"cat /etc/os-release": (DEBIAN13_OS_RELEASE, "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client) as fake_connect:
            ok = wait_for_dd("203.0.113.10", "pw", timeout=60,
                             poll_interval=0.01,
                             expected_fingerprint="aabbcc")
        self.assertTrue(ok)
        self.assertEqual(
            fake_connect.call_args.kwargs.get("expected_fingerprint"),
            "aabbcc")


class TestDdSecurityPayload(unittest.TestCase):
    """_dd_security_payload 的 install_security 开关（v2.35.0）。

    默认装：传加固文件、合并脚本先跑 dd_security.sh 再跑用户脚本；
    关掉时不传加固文件、不跑 dd_security.sh，只跑用户自己的脚本；
    SSH 公钥两种情况都照常补回（DD 会清空 authorized_keys）。
    """

    def test_default_installs_security(self):
        from web.tasks import _dd_security_payload
        files, combined, _keys, _user_keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", None)
        remotes = [f["remote"] for f in files]
        self.assertIn("/usr/local/bin/oracle_traffic_guard.py", remotes)
        self.assertIn("/usr/local/bin/vps_security_guard.sh", remotes)
        self.assertIn("DD 安全加固", combined)
        self.assertIn("#!/bin/bash\necho hi", combined)
        # Security hardening runs first, then the user's script. 先跑
        # 加固，再跑用户脚本。
        self.assertLess(combined.index("DD 安全加固"),
                        combined.index("#!/bin/bash\necho hi"))

    def test_install_security_false_skips_hardening(self):
        from web.tasks import _dd_security_payload
        files, combined, _keys, _user_keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", None, install_security=False)
        self.assertEqual(files, [])
        self.assertNotIn("DD 安全加固", combined)
        self.assertEqual(combined, "#!/bin/bash\necho hi")

    def test_user_keys_separated_from_guard_key(self):
        # P0-16 guard 公钥锁死漏洞：用户 key 与 guard 公钥分开跟踪。
        # 只有 guard 时 user_keys 为空；有用户 key 时 user_keys 只含
        # 用户的 key，guard 绝不混进去。
        from web.tasks import _dd_security_payload
        guard = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                 "guardkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa guard")
        user = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                "userkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa user")
        with mock.patch("web.tasks.get_guard_public_key",
                        return_value=guard):
            _files, _combined, keys, user_keys = _dd_security_payload(
                None, None, ssh_public_keys=[user])
            self.assertEqual(keys, [guard, user])
            self.assertEqual(user_keys, [user])
            _files, _combined, keys, user_keys = _dd_security_payload(
                None, None)
            self.assertEqual(keys, [guard])
            self.assertEqual(user_keys, [])
        with mock.patch("web.tasks.get_guard_public_key",
                        return_value=None):
            _files, _combined, keys, user_keys = _dd_security_payload(
                None, None, ssh_public_keys=[user])
            self.assertEqual(keys, [user])
            self.assertEqual(user_keys, [user])

class TestTriggerDdViaSsh(unittest.TestCase):
    """trigger_dd_via_ssh（v2.41.0）：等 SSH 22 通，SFTP 传 DD 脚本，
    setsid nohup 后台跑，同一会话确认日志文件已出现。SSH 全 mock。"""

    def _client(self, verify_out="DD_STARTED\n"):
        return _FakeSSHClient(
            {"test -f /root/mbot-dd.log": (verify_out, "")})

    def test_trigger_uploads_script_and_launches_in_background(self):
        pwd = "b" * 32
        client = self._client()
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client) as mock_connect:
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", pwd, sleep=lambda s: None)
        self.assertTrue(ok, message)
        # 触发连的是原系统 22 端口，不是 DD 目标端口。
        self.assertEqual(mock_connect.call_args.args[1],
                         DD_TRIGGER_SSH_PORT)
        self.assertEqual(mock_connect.call_args.args[1], 22)
        # DD 脚本经 SFTP 传到 /root/mbot-dd.sh，0700，内容是
        # build_dd_script 的命令（InstallNET + 默认端口）。
        uploaded = client.sftp.store[DD_SCRIPT_PATH]
        self.assertIn("InstallNET.sh", uploaded)
        self.assertIn(f'-port "{DD_SSH_PORT}"', uploaded)
        self.assertIn(pwd, uploaded)
        # 默认纯 IPv4 安装：含禁 IPv6 开关，不含 preseed 改写步骤。
        self.assertIn("--setipv6 0", uploaded)
        self.assertNotIn("preseed IPv6", uploaded)
        self.assertIn((DD_SCRIPT_PATH, 0o700), client.sftp.chmod_calls)
        # 后台跑：setsid nohup，SSH 不阻塞、断开不打断。
        launch = [c for c in client.commands
                  if c.startswith("setsid nohup bash")]
        self.assertEqual(len(launch), 1)
        self.assertIn(DD_SCRIPT_PATH, launch[0])
        self.assertIn(DD_SCRIPT_LOG_PATH, launch[0])
        # 启动后同一会话确认了一次日志文件。
        self.assertTrue(any(c.startswith("test -f /root/mbot-dd.log")
                            for c in client.commands))

    def test_trigger_custom_port_goes_into_dd_script(self):
        pwd = "b" * 32
        client = self._client()
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, _ = trigger_dd_via_ssh("203.0.113.10", pwd, ssh_port=2222,
                                       sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertIn('-port "2222"',
                      client.sftp.store[DD_SCRIPT_PATH])

    def test_trigger_enable_ipv6_passes_flag_to_dd_script(self):
        # 勾选 IPv6 时触发传的 DD 脚本不加禁 IPv6 开关、含 preseed
        # 改写步骤（static→auto）。
        pwd = "b" * 32
        client = self._client()
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", pwd, enable_ipv6=True,
                sleep=lambda s: None)
        self.assertTrue(ok)
        uploaded = client.sftp.store[DD_SCRIPT_PATH]
        self.assertNotIn("--setipv6 0", uploaded)
        self.assertIn("preseed IPv6", uploaded)
        self.assertIn("rewrite_preseed_ipv6_auto", uploaded)

    def test_trigger_ssh_timeout_returns_false(self):
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=Exception("Connection timed out")):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, timeout=0,
                poll_interval=15, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("超时", message)

    def test_trigger_host_key_change_returns_false(self):
        with mock.patch(
                "oci.dd_init._ssh_connect",
                side_effect=HostKeyChangedError("指纹变了")):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("指纹", message)

    def test_trigger_sftp_open_failure_returns_false(self):
        class _NoSftpClient(_FakeSSHClient):
            def open_sftp(self):
                raise Exception("sftp down")

        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=_NoSftpClient()):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("SFTP", message)

    def test_trigger_verify_failure_returns_false(self):
        # 日志文件没出现、pgrep 也无输出：DD 脚本没启动，返回 False。
        client = self._client(verify_out="")
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("未启动", message)

    def test_trigger_cancelled_returns_false(self):
        import threading
        stop = threading.Event()
        stop.set()
        with mock.patch("oci.dd_init._ssh_connect") as mock_connect:
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, stop_event=stop,
                sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("取消", message)
        mock_connect.assert_not_called()


class TestStartDdTriggerAndInit(unittest.TestCase):
    """start_dd_trigger_and_init（v2.41.0）：daemon 线程里先触发，
    成功后进 run_dd_init；触发失败发 dd_trigger_failed、不进 watcher。"""

    def _run_thread(self, thread):
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive(), "触发线程应在 5 秒内结束")

    def test_trigger_success_starts_watcher(self):
        events = []
        with mock.patch("oci.dd_init.trigger_dd_via_ssh",
                        return_value=(True, "DD 脚本已启动")) as mock_trig, \
                mock.patch("oci.dd_init.run_dd_init",
                           return_value=True) as mock_run:
            thread = start_dd_trigger_and_init(
                "203.0.113.10", "b" * 32, "#!/bin/bash\necho hi\n",
                instance_name="ARM_2026-12-07", port=2222,
                on_event=lambda t, m: events.append(t))
            self._run_thread(thread)
        mock_trig.assert_called_once()
        self.assertEqual(mock_trig.call_args.kwargs["ssh_port"], 2222)
        mock_run.assert_called_once()
        self.assertEqual(mock_run.call_args.args[0], "203.0.113.10")
        self.assertEqual(mock_run.call_args.args[2],
                         "#!/bin/bash\necho hi\n")
        self.assertEqual(mock_run.call_args.kwargs["port"], 2222)
        self.assertIn("dd_triggered", events)
        self.assertNotIn("dd_trigger_failed", events)

    def test_trigger_failure_emits_event_and_skips_watcher(self):
        events = []
        with mock.patch("oci.dd_init.trigger_dd_via_ssh",
                        return_value=(False, "等 SSH 22 超时")) as mock_trig, \
                mock.patch("oci.dd_init.run_dd_init",
                           return_value=True) as mock_run:
            thread = start_dd_trigger_and_init(
                "203.0.113.10", "b" * 32, "",
                instance_name="ARM_2026-12-07",
                on_event=lambda t, m: events.append((t, m)))
            self._run_thread(thread)
        mock_trig.assert_called_once()
        mock_run.assert_not_called()
        self.assertEqual([t for t, _ in events], ["dd_trigger_failed"])
        self.assertIn("超时", events[0][1])

    def test_enable_ipv6_passed_through_to_watcher(self):
        # 勾选 IPv6 时 enable_ipv6 / expected_ipv6 透传给 run_dd_init，
        # 且 enable_ipv6 同时传给 trigger_dd_via_ssh（DD 脚本安装时
        # 不禁 IPv6、并改 preseed 的 inet6 static→auto）。
        with mock.patch("oci.dd_init.trigger_dd_via_ssh",
                        return_value=(True, "DD 脚本已启动")) as mock_trig, \
                mock.patch("oci.dd_init.run_dd_init",
                           return_value=True) as mock_run:
            thread = start_dd_trigger_and_init(
                "203.0.113.10", "b" * 32, "",
                instance_name="ARM_2026-12-07",
                enable_ipv6=True,
                expected_ipv6="2603:c024:c021:1d01::1")
            self._run_thread(thread)
        mock_trig.assert_called_once()
        self.assertTrue(mock_trig.call_args.kwargs["enable_ipv6"])
        mock_run.assert_called_once()
        self.assertTrue(mock_run.call_args.kwargs["enable_ipv6"])
        self.assertEqual(mock_run.call_args.kwargs["expected_ipv6"],
                         "2603:c024:c021:1d01::1")

    def test_enable_ipv6_defaults_off_in_thread_starter(self):
        # 默认不开：不传时透传 False（run_dd_init 里绝不跑开启；
        # trigger 传的 DD 脚本含禁 IPv6 开关）。
        with mock.patch("oci.dd_init.trigger_dd_via_ssh",
                        return_value=(True, "DD 脚本已启动")) as mock_trig, \
                mock.patch("oci.dd_init.run_dd_init",
                           return_value=True) as mock_run:
            thread = start_dd_trigger_and_init(
                "203.0.113.10", "b" * 32, "",
                instance_name="ARM_2026-12-07")
            self._run_thread(thread)
        mock_trig.assert_called_once()
        self.assertFalse(mock_trig.call_args.kwargs["enable_ipv6"])
        mock_run.assert_called_once()
        self.assertFalse(mock_run.call_args.kwargs["enable_ipv6"])
        self.assertIsNone(mock_run.call_args.kwargs["expected_ipv6"])


class TestDdReliabilityV2420(unittest.TestCase):
    """v2.42.0 DD 可靠性修复（2026-12-07 web-g35 根因）：
    P0 GRUB 持久默认恢复、P1 进度上报、P1 安装器文件校验与失败快报。
    SSH 全 mock，脚本生成只做文本断言 + bash -n 语法校验。"""

    def test_grub_default_captured_before_installnet(self):
        # 事前记下原默认项：GRUB_DEFAULT 与 saved_entry 的读取必须在
        # InstallNET 命令之前，恢复逻辑在它之后。
        script = build_dd_script("a" * 32)
        self.assertLess(script.index("GRUB_DEFAULT="),
                        script.index("bash InstallNET.sh"))
        self.assertLess(script.index("bash InstallNET.sh"),
                        script.index("_dd_restore_grub_default"))
        self.assertIn("saved_entry=", script)

    def test_grub_restore_covers_saved_default_and_grub_cfg(self):
        # 恢复分三层：saved_entry（grub2-set-default，grub-* 兜底）、
        # /etc/default/grub 的 GRUB_DEFAULT、grub.cfg 里已烘焙的数字
        # 默认项（只碰数字行，${next_entry} 的一次性启动行不动）。
        script = build_dd_script("a" * 32)
        self.assertIn("grub2-set-default", script)
        self.assertIn("grub-set-default", script)
        self.assertIn("/etc/default/grub", script)
        self.assertIn('set default="${saved_entry}"', script)
        self.assertIn('/boot/grub/grub.cfg', script)
        # 恢复失败不阻断 reboot：恢复块里不出现会退出的写法。
        restore = script[script.index("_dd_restore_grub_default() {"):
                         script.index("_dd_restore_grub_default\n")]
        self.assertNotIn("exit 1", restore)
        self.assertNotIn("set -e", restore)

    def test_grub_restore_does_not_clear_next_entry(self):
        # v2.42.1 修正的前提（审计 §1.5）：Ubuntu 上 InstallNET 走 Debian
        # isGrub1 分支，不调 grub-reboot，根本不存在“一次性 grub2-reboot”
        # 可保留；安装器能启动只因菜单项插到第 0 项且烘焙默认就是 0，
        # P0 恢复在该状态下是无操作。生成脚本里不得再声称保留了一次性
        # 启动。结构上仍要求：恢复函数绝不碰 next_entry（只在安装器
        # 校验失败回原系统的分支里清一次），防止恢复逻辑误删状态。
        script = build_dd_script("a" * 32)
        self.assertNotIn("grub2-reboot", script)
        self.assertNotIn("one-time installer boot kept", script)
        self.assertEqual(script.count("unset next_entry"), 1)
        abort = script.index("installer check FAILED")
        self.assertLess(abort, script.index("unset next_entry"))
        restore = script[script.index("_dd_restore_grub_default() {"):
                         script.index("_dd_restore_grub_default\n")]
        self.assertNotIn("unset next_entry", restore)

    def test_progress_lines_at_each_key_step(self):
        # 每个关键步骤后都有带时间戳的进度行（写进 /root/mbot-dd.log）。
        script = build_dd_script("a" * 32)
        for step in ("curl InstallNET.sh ok", "InstallNET.sh SHA256 ok",
                     "InstallNET exit code:", "GRUB default restored to:",
                     "installer files ok, rebooting into installer"):
            self.assertIn(step, script)
        self.assertIn("_dd_log()", script)

    def test_installer_files_checked_before_reboot(self):
        # reboot 之前校验 /boot/vmlinuz 与 /boot/initrd.img 存在且非空，
        # 且与 /tmp 下载件一致（cmp）；不合格写 DD_FAILED 标记。
        script = build_dd_script("a" * 32)
        self.assertIn("[ -s /boot/vmlinuz ]", script)
        self.assertIn("[ -s /boot/initrd.img ]", script)
        self.assertIn("cmp -s /boot/vmlinuz /tmp/vmlinuz", script)
        self.assertIn("cmp -s /boot/initrd.img /tmp/initrd.img", script)
        self.assertIn(DD_FAILED_MARKER_PATH, script)
        self.assertIn("DD_FAILED:", script)
        # 校验在 reboot 之前：文件校验函数定义在最后一个 reboot 之前，
        # 且“进安装器”的 reboot 在校验通过的分支里。
        self.assertLess(script.index("_dd_installer_files_ok() {"),
                        script.index("installer files ok, rebooting"))
        # 安装器菜单项缺失也算失败（InstallNET 的 GRUB 步骤未完成）。
        self.assertIn("menuentry 'Install ", script)

    def test_stale_failed_marker_cleared_at_start(self):
        # 脚本开头先清上次失败残留的标记（watcher 只认本次运行写的标记）。
        script = build_dd_script("a" * 32)
        self.assertLess(script.index("rm -f " + DD_FAILED_MARKER_PATH),
                        script.index("bash InstallNET.sh"))

    def test_generated_script_is_valid_bash(self):
        # 生成的脚本必须过 bash -n（语法错误会直接让整台机器 DD 失败）。
        import subprocess
        import tempfile
        script = build_dd_script("a" * 32)
        with tempfile.NamedTemporaryFile("w", suffix=".sh",
                                        delete=False) as f:
            f.write(script)
            path = f.name
        try:
            result = subprocess.run(["bash", "-n", path],
                                    capture_output=True, text=True)
        finally:
            import os
            os.unlink(path)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_trigger_reads_progress_before_reboot(self):
        # 触发成功后、实例重启前读回进度行，拼进返回的 message。
        pwd = "b" * 32
        client = _FakeSSHClient({
            "test -f /root/mbot-dd.log": ("DD_STARTED\n", ""),
            "tail -n 5 /root/mbot-dd.log": (
                "[2026-12-07T11:00:00Z] InstallNET.sh SHA256 ok\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", pwd, sleep=lambda s: None)
        self.assertTrue(ok, message)
        self.assertIn("DD 进度：", message)
        self.assertIn("SHA256 ok", message)

    def test_trigger_without_progress_still_ok(self):
        # 读不到进度行也不阻断触发（message 里没有 DD 进度后缀）。
        pwd = "b" * 32
        client = _FakeSSHClient({"test -f /root/mbot-dd.log":
                                 ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", pwd, sleep=lambda s: None)
        self.assertTrue(ok, message)
        self.assertNotIn("DD 进度", message)

    def test_trigger_clears_stale_marker_before_launch(self):
        # 启动脚本前先清掉上次失败残留的标记，且在 setsid 启动之前。
        pwd = "b" * 32
        client = _FakeSSHClient({"test -f /root/mbot-dd.log":
                                 ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", pwd, sleep=lambda s: None)
        self.assertTrue(ok)
        clear = [i for i, c in enumerate(client.commands)
                 if c == f"rm -f {DD_FAILED_MARKER_PATH}"]
        launch = [i for i, c in enumerate(client.commands)
                  if c.startswith("setsid nohup bash")]
        self.assertEqual(len(clear), 1)
        self.assertEqual(len(launch), 1)
        self.assertLess(clear[0], launch[0])

    def test_read_dd_failed_marker_requires_prefix(self):
        # 标记只认 "DD_FAILED:" 开头；别的输出（例如 os-release 文本）
        # 一律按无标记处理，避免把别的命令输出误认成标记。
        class _MarkerClient:
            def __init__(self, out):
                self.out = out

            def exec_command(self, command, timeout=None):
                return None, _FakeStdout(self.out), _FakeStdout("")

        self.assertEqual(
            _read_dd_failed_marker(
                _MarkerClient("DD_FAILED: installer files missing\n")),
            "DD_FAILED: installer files missing")
        self.assertIsNone(
            _read_dd_failed_marker(_MarkerClient(UBUNTU_OS_RELEASE)))
        self.assertIsNone(_read_dd_failed_marker(_MarkerClient("")))

    def test_read_dd_progress_returns_last_line(self):
        # 读进度返回最后一行非空行；读失败返回已读到的最后一行。
        class _LogClient:
            def __init__(self, out):
                self.out = out

            def exec_command(self, command, timeout=None):
                return None, _FakeStdout(self.out), _FakeStdout("")

        self.assertEqual(
            _read_dd_progress(
                _LogClient("[t] curl ok\n[t] InstallNET.sh SHA256 ok\n"),
                sleep=lambda s: None),
            "[t] InstallNET.sh SHA256 ok")
        self.assertEqual(
            _read_dd_progress(_LogClient(""), sleep=lambda s: None), "")

    def test_wait_for_dd_fast_fails_on_marker(self):
        # 22 端口连上旧系统（Ubuntu）且读到 DD 失败标记：立即调
        # on_dd_failed 并返回 False，不等 30 分钟超时。
        failed = []

        class _MarkerClient:
            def close(self):
                pass

        def _fake_run_ssh(client, command, timeout=30):
            if "mbot-dd-failed" in command:
                return "DD_FAILED: installer files missing\n", ""
            return UBUNTU_OS_RELEASE, ""

        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=_MarkerClient()), \
                mock.patch("oci.dd_init._run_ssh_command",
                           side_effect=_fake_run_ssh):
            ok = wait_for_dd("203.0.113.10", "pw", timeout=60,
                             poll_interval=0.01,
                             on_dd_failed=lambda ip, r: failed.append(r))
        self.assertFalse(ok)
        self.assertEqual(failed, ["DD_FAILED: installer files missing"])

    def test_wait_for_dd_no_marker_keeps_waiting(self):
        # 无标记时连不上仍按“还没好”继续等，直到超时才返回 False，
        # on_dd_failed 一次也不调。
        failed = []
        with mock.patch(
                "oci.dd_init._ssh_connect",
                side_effect=ConnectionRefusedError("22 down")):
            ok = wait_for_dd("203.0.113.10", "pw", timeout=0.05,
                             poll_interval=0.01,
                             on_dd_failed=lambda ip, r: failed.append(r))
        self.assertFalse(ok)
        self.assertEqual(failed, [])

    def test_run_dd_init_emits_trigger_failed_not_timeout_on_marker(self):
        # watcher 读到标记：发 dd_trigger_failed（调用方按失败双通道
        # 通知），不发 dd_timeout。
        events = []

        def fake_wait(public_ip, password, **kwargs):
            kwargs["on_dd_failed"](public_ip, "DD_FAILED: installer files")
            return False

        with mock.patch("oci.dd_init.wait_for_dd",
                        side_effect=fake_wait):
            ok = run_dd_init("203.0.113.10", "pw", "",
                             instance_name="test-1",
                             on_event=lambda t, m: events.append(t))
        self.assertFalse(ok)
        self.assertIn("dd_trigger_failed", events)
        self.assertNotIn("dd_timeout", events)


class TestDdReliabilityV2421(unittest.TestCase):
    """v2.42.1 DD 可靠性修复：P1 真实校验（magic/大小/grub 语法）、
    P0 前提修正、触发侧上传校验与旧日志清理。校验函数与 grub 检查块
    从生成的脚本里抽出、在假根目录实跑（不只做文本断言）；触发侧
    SSH 全 mock。"""

    @staticmethod
    def _extract_installer_check(script, root):
        start = script.index("_dd_installer_files_ok() {")
        end = script.index("\n}\n", start) + 3
        fn = script[start:end]
        # 路径重定向到假根目录：先换 /tmp/ 再换 /boot/（顺序反了会把
        # 已换好的 <root>/tmp/ 再换一遍）。
        return fn.replace("/tmp/", root + "/tmp/").replace(
            "/boot/", root + "/boot/")

    def _run_installer_check(self, vmlinuz, initrd, tmp_vmlinuz=None,
                             tmp_initrd=None, tmp_initrd_gz=None,
                             arch="arm64", sums_text=None,
                             sums_path=None):
        """在假根目录实跑抽出的 _dd_installer_files_ok，返回 (ok, reason)。

        tmp_initrd_gz：pristine initrd.gz（/tmp/initrd.img.gz）的内容；
        None 表示与 initrd 相同（InstallNET 刚下载、未被打包改过的那份）；
        False 表示不创建该文件（测 pristine 缺失时 fail-closed）。"""
        script = build_dd_script("a" * 32)
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "boot"))
            os.makedirs(os.path.join(root, "tmp"))
            with open(os.path.join(root, "boot", "vmlinuz"), "wb") as f:
                f.write(vmlinuz)
            with open(os.path.join(root, "boot", "initrd.img"), "wb") as f:
                f.write(initrd)
            if tmp_vmlinuz is not None:
                with open(os.path.join(root, "tmp", "vmlinuz"), "wb") as f:
                    f.write(tmp_vmlinuz)
            if tmp_initrd is not None:
                with open(os.path.join(root, "tmp", "initrd.img"),
                          "wb") as f:
                    f.write(tmp_initrd)
            # v2.43.2 SHA256SUMS 误报修复：initrd 比的是 pristine 件
            # /tmp/initrd.img.gz，不是 /boot/initrd.img（后者已被
            # InstallNET 在 L4504 打包过）。默认 pristine 件与 initrd
            # 内容相同（刚下载、未打包的状态）；False 表示不创建它。
            if tmp_initrd_gz is False:
                pristine = None
            elif tmp_initrd_gz is None:
                pristine = initrd
            else:
                pristine = tmp_initrd_gz
            if pristine is not None:
                with open(os.path.join(root, "tmp", "initrd.img.gz"),
                          "wb") as f:
                    f.write(pristine)
            # v2.43.2 ①：默认给一份与 /boot/vmlinuz 及 pristine
            # /tmp/initrd.img.gz 哈希一致的官方 SHA256SUMS 假文件（格式
            # 与线上一致），让 sums 比对默认放行；想测失败路径时传
            # sums_text（自定义内容）或 sums_path（不存在的路径，此时
            # sums 文件由调用方控制，不自动写）。
            if sums_path is None:
                sums_path = os.path.join(root, "SHA256SUMS")
                if sums_text is None:
                    sums_text = (
                        hashlib.sha256(vmlinuz).hexdigest()
                        + f" ./netboot/debian-installer/{arch}/linux\n"
                        + hashlib.sha256(
                            pristine if pristine is not None else initrd)
                        .hexdigest()
                        + f" ./netboot/debian-installer/{arch}/initrd.gz\n")
                with open(sums_path, "w") as f:
                    f.write(sums_text)
            env = {**os.environ, "DD_NETBOOT_ARCH": arch,
                   "DD_NETBOOT_SUMS_FILE": sums_path}
            fn = self._extract_installer_check(script, root)
            harness = (fn + "\nif _dd_installer_files_ok; then echo OK;"
                       " else echo \"FAIL:$_dd_files_reason\"; fi\n")
            result = subprocess.run(["/bin/bash", "-c", harness],
                                    capture_output=True, text=True,
                                    timeout=60, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            out = result.stdout.strip()
            if out == "OK":
                return True, ""
            self.assertTrue(out.startswith("FAIL:"),
                            f"unexpected harness output: {out!r}")
            return False, out[len("FAIL:"):]

    @staticmethod
    def _arm64_kernel(size):
        data = bytearray(random.randbytes(size))
        data[56:60] = b"ARMd"
        return bytes(data)

    @staticmethod
    def _amd64_kernel(size):
        # bzImage：HdrS 在偏移 514（0x202）。
        data = bytearray(random.randbytes(size))
        data[514:518] = b"HdrS"
        return bytes(data)

    @staticmethod
    def _gzip_bytes(data):
        return gzip.compress(data, compresslevel=1)

    def test_installer_files_valid_kernel_and_initrd_pass(self):
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd, kernel,
                                               initrd)
        self.assertTrue(ok, reason)
        # /tmp 下载件缺失时 cmp 跳过，仍只凭 magic/大小放行。
        ok, reason = self._run_installer_check(kernel, initrd)
        self.assertTrue(ok, reason)

    def test_installer_files_bad_kernel_magic_fails(self):
        bad = bytearray(random.randbytes(11 * 1024 * 1024))
        bad[0:2] = b"\x00\x00"
        bad[56:60] = b"\x00\x00\x00\x00"
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(bytes(bad), initrd)
        self.assertFalse(ok)
        self.assertIn("bad magic", reason)

    def test_installer_files_small_kernel_fails(self):
        # magic 对、但只有 1KB：大小下限必须拦住（错误页/截断下载）。
        kernel = self._arm64_kernel(1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd)
        self.assertFalse(ok)
        self.assertIn("too small", reason)

    def test_installer_files_gzip_wrapped_kernel_passes(self):
        # Debian 内核也可能是 gzip 包裹的 Image：解压后 magic 对即放行。
        kernel = self._gzip_bytes(self._arm64_kernel(11 * 1024 * 1024))
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd, kernel,
                                               initrd)
        self.assertTrue(ok, reason)

    def test_installer_files_initrd_not_gzip_fails(self):
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = random.randbytes(11 * 1024 * 1024)
        ok, reason = self._run_installer_check(kernel, initrd)
        self.assertFalse(ok)
        self.assertIn("not gzip", reason)

    def test_installer_files_truncated_initrd_fails(self):
        # 大小仍过下限的截断 gzip：magic 对，gzip -t 必须拦住。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        full = self._gzip_bytes(random.randbytes(25 * 1024 * 1024))
        initrd = full[:15 * 1024 * 1024]
        ok, reason = self._run_installer_check(kernel, initrd)
        self.assertFalse(ok)
        self.assertIn("gzip integrity", reason)

    def test_installer_files_cmp_still_enforced(self):
        # magic/大小都对，但 /boot 与 /tmp 事后分叉：保留的 cmp 仍拦住。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        other = self._arm64_kernel(11 * 1024 * 1024)
        ok, reason = self._run_installer_check(kernel, initrd, other,
                                               initrd)
        self.assertFalse(ok)
        self.assertIn("differs", reason)

    def test_installer_files_sha256sums_mismatch_fails(self):
        # v2.43.2 ①：sums 里 linux 的哈希与 /boot/vmlinuz 对不上 → 明确报错。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        sums = ("0" * 64 + " ./netboot/debian-installer/arm64/linux\n"
                + hashlib.sha256(initrd).hexdigest()
                + " ./netboot/debian-installer/arm64/initrd.gz\n")
        ok, reason = self._run_installer_check(kernel, initrd,
                                               sums_text=sums)
        self.assertFalse(ok)
        self.assertIn("SHA256 mismatch", reason)

    def test_installer_files_sha256sums_initrd_mismatch_fails(self):
        # v2.43.2 SHA256SUMS 误报修复：比的是 pristine 件
        # /tmp/initrd.img.gz，不是 /boot/initrd.img——sums 里的 initrd.gz
        # 哈希与 pristine 件对不上 → 明确报错（这里 sums 是对的，
        # pristine 件本身是另一份内容）。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        pristine = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        sums = (hashlib.sha256(kernel).hexdigest()
                + " ./netboot/debian-installer/arm64/linux\n"
                + hashlib.sha256(initrd).hexdigest()
                + " ./netboot/debian-installer/arm64/initrd.gz\n")
        ok, reason = self._run_installer_check(
            kernel, initrd, tmp_initrd_gz=pristine, sums_text=sums)
        self.assertFalse(ok)
        self.assertIn("SHA256 mismatch", reason)
        self.assertIn("pristine initrd", reason)

    def test_installer_files_sha256sums_boot_initrd_differs_passes(self):
        # v2.43.2 SHA256SUMS 误报修复的核心回归：/boot/initrd.img 已被
        # InstallNET 在 L4504 打包过（preseed 已打进），与 sums 不一致是
        # 正常的——只要 pristine 件 /tmp/initrd.img.gz 与 sums 一致，
        # P1 就不再假失败（v2.43.2 第 16 轮就是这么误报的）。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        pristine = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        repacked = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        sums = (hashlib.sha256(kernel).hexdigest()
                + " ./netboot/debian-installer/arm64/linux\n"
                + hashlib.sha256(pristine).hexdigest()
                + " ./netboot/debian-installer/arm64/initrd.gz\n")
        ok, reason = self._run_installer_check(
            kernel, repacked, kernel, repacked,
            tmp_initrd_gz=pristine, sums_text=sums)
        self.assertTrue(ok, reason)

    def test_installer_files_sha256sums_pristine_initrd_missing_fails(self):
        # v2.43.2 SHA256SUMS 误报修复：/tmp/initrd.img.gz 缺失或为空即
        # fail-closed，明确报错，不静默跳过、也不回落到 /boot/initrd.img。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(
            kernel, initrd, tmp_initrd_gz=False)
        self.assertFalse(ok)
        self.assertIn("pristine initrd not found", reason)

    def test_installer_files_sha256sums_missing_entry_fails(self):
        # sums 里没有 linux 条目 → 明确报错，不静默跳过。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        sums = (hashlib.sha256(initrd).hexdigest()
                + " ./netboot/debian-installer/arm64/initrd.gz\n")
        ok, reason = self._run_installer_check(kernel, initrd,
                                               sums_text=sums)
        self.assertFalse(ok)
        self.assertIn("no valid entry", reason)

    def test_installer_files_sha256sums_file_missing_fails(self):
        # sums 文件本身不存在（拉不到的等价场景）→ 明确报错。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(
            kernel, initrd, sums_path="/nonexistent/SHA256SUMS")
        self.assertFalse(ok)
        self.assertIn("missing or empty", reason)

    def test_installer_files_sha256sums_empty_file_fails(self):
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd,
                                               sums_text="")
        self.assertFalse(ok)
        self.assertIn("missing or empty", reason)

    def test_installer_files_amd64_kernel_passes(self):
        # v2.43.2 ①：amd64 内核按 bzImage HdrS（偏移 514）校验，sums 按
        # amd64 条目比对；之前只认 ARMd，amd64 到这步必失败。
        kernel = self._amd64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd, kernel,
                                               initrd, arch="amd64")
        self.assertTrue(ok, reason)

    def test_installer_files_amd64_kernel_bad_magic_fails(self):
        bad = bytearray(random.randbytes(11 * 1024 * 1024))
        bad[0:2] = b"\x00\x00"
        bad[514:518] = b"\x00\x00\x00\x00"
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(bytes(bad), initrd,
                                               arch="amd64")
        self.assertFalse(ok)
        self.assertIn("bad magic", reason)

    def test_installer_files_amd64_gzip_wrapped_kernel_passes(self):
        kernel = self._gzip_bytes(self._amd64_kernel(11 * 1024 * 1024))
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        ok, reason = self._run_installer_check(kernel, initrd, kernel,
                                               initrd, arch="amd64")
        self.assertTrue(ok, reason)

    def test_installer_files_arm64_kernel_rejected_under_amd64_sums(self):
        # 架构不对：arm64 内核 + 只有 amd64 条目的 sums → 查不到 arm64
        # 条目，明确报错。
        kernel = self._arm64_kernel(11 * 1024 * 1024)
        initrd = self._gzip_bytes(random.randbytes(11 * 1024 * 1024))
        sums = (hashlib.sha256(kernel).hexdigest()
                + " ./netboot/debian-installer/amd64/linux\n"
                + hashlib.sha256(initrd).hexdigest()
                + " ./netboot/debian-installer/amd64/initrd.gz\n")
        ok, reason = self._run_installer_check(kernel, initrd,
                                               sums_text=sums)
        self.assertFalse(ok)
        self.assertIn("no valid entry", reason)

    def test_installer_size_bounds_match_constants(self):
        script = build_dd_script("a" * 32)
        self.assertEqual(DD_INSTALLER_MIN_KERNEL_BYTES, 10 * 1024 * 1024)
        self.assertEqual(DD_INSTALLER_MIN_INITRD_BYTES, 10 * 1024 * 1024)
        self.assertIn(str(DD_INSTALLER_MIN_KERNEL_BYTES), script)
        self.assertIn(str(DD_INSTALLER_MIN_INITRD_BYTES), script)

    def test_installer_sha256sums_base_and_codename(self):
        # v2.43.2 ①：sums 源与 InstallNET 下载同源，一律 https；代号与
        # DD_VERSION 对应（13 → trixie）。
        self.assertEqual(dd_debian_codename(), "trixie")
        self.assertEqual(
            dd_netboot_sums_base("us-sanjose-1"),
            "https://mirrors.ocf.berkeley.edu/debian")
        self.assertEqual(
            dd_netboot_sums_base("us-ashburn-1"),
            "https://deb.debian.org/debian")
        self.assertEqual(dd_netboot_sums_base(None),
                         "https://deb.debian.org/debian")

    def test_installer_sha256sums_vars_baked_in_script(self):
        # v2.43.2 ①：脚本里烘进 sums base + 代号，sums 校验块在 cmp 之后。
        script = build_dd_script("a" * 32, region="us-sanjose-1")
        self.assertIn(
            'DD_NETBOOT_SUMS_BASE="https://mirrors.ocf.berkeley.edu/debian"',
            script)
        self.assertIn('DD_DEBIAN_CODENAME="trixie"', script)
        self.assertIn("SHA256SUMS", script)
        self.assertIn(
            "dists/${DD_DEBIAN_CODENAME}/main/installer-${_dd_deb_arch}"
            "/current/images/SHA256SUMS", script)
        self.assertLess(script.index("differs from downloaded copy"),
                        script.index("SHA256SUMS download failed"))
        script_default = build_dd_script("a" * 32)
        self.assertIn(
            'DD_NETBOOT_SUMS_BASE="https://deb.debian.org/debian"',
            script_default)

    def test_installer_sha256sums_uses_pristine_initrd(self):
        # v2.43.2 SHA256SUMS 误报修复：initrd 的哈希目标是 pristine 件
        # /tmp/initrd.img.gz，绝不再对 /boot/initrd.img（已被 InstallNET
        # 在 L4504 打包过）算哈希；InstallNET 跑之前先清掉上轮残留的
        # /tmp 下载件，确保 pristine 件是本轮新鲜下载的。
        script = build_dd_script("a" * 32)
        self.assertIn("sha256sum /tmp/initrd.img.gz", script)
        self.assertNotIn("sha256sum /boot/initrd.img", script)
        self.assertIn("sha256sum /boot/vmlinuz", script)
        self.assertIn(
            "rm -f /tmp/initrd.img.gz /tmp/initrd.img /tmp/vmlinuz",
            script)
        self.assertLess(
            script.index(
                "rm -f /tmp/initrd.img.gz /tmp/initrd.img /tmp/vmlinuz"),
            script.index("bash InstallNET.sh"))
        self.assertIn("pristine initrd not found", script)

    @staticmethod
    def _extract_grub_check(script, root):
        start = script.index("_dd_grub_check_ok=1")
        end = script.index("if _dd_installer_files_ok", start)
        block = script[start:end]
        return block.replace("/boot/", root + "/boot/")

    def _run_grub_check(self, grub_cfg, fake_check=None):
        """实跑抽出的 grub 语法校验块，返回 _dd_grub_check_ok 的值。

        fake_check：None 表示 PATH 里没有 grub-script-check（跳过）；
        0/1 表示用假命令代替它（通过/失败）。假命令只验证接线（调了、
        失败翻标志），不验证 grub 自身的语法解析。"""
        script = build_dd_script("a" * 32)
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "boot", "grub"))
            with open(os.path.join(root, "boot", "grub", "grub.cfg"),
                      "w") as f:
                f.write(grub_cfg)
            bindir = os.path.join(root, "bin")
            os.makedirs(bindir)
            env = dict(os.environ)
            if fake_check is None:
                env["PATH"] = bindir
            else:
                with open(os.path.join(bindir, "grub-script-check"),
                          "w") as f:
                    f.write("#!/bin/sh\nexit %d\n" % fake_check)
                os.chmod(os.path.join(bindir, "grub-script-check"), 0o755)
                env["PATH"] = bindir + ":/usr/bin:/bin"
            block = self._extract_grub_check(script, root)
            harness = block + "\necho \"CHECK_OK=$_dd_grub_check_ok\"\n"
            result = subprocess.run(["/bin/bash", "-c", harness],
                                    capture_output=True, text=True,
                                    timeout=60, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            for line in result.stdout.splitlines():
                if line.startswith("CHECK_OK="):
                    return line[len("CHECK_OK="):]
            self.fail(f"no CHECK_OK in output: {result.stdout!r}")

    def test_grub_check_passes_when_script_check_ok(self):
        self.assertEqual(
            self._run_grub_check("menuentry 'Install OS' {\n}\n",
                                 fake_check=0), "1")

    def test_grub_check_fails_when_script_check_fails(self):
        self.assertEqual(
            self._run_grub_check("menuentry 'Install OS' {\n}\n",
                                 fake_check=1), "0")

    def test_grub_check_skipped_without_command(self):
        # 没有 grub-script-check 的系统：跳过，不阻断（仍为 1）。
        self.assertEqual(
            self._run_grub_check("menuentry 'Install OS' {\n}\n",
                                 fake_check=None), "1")

    def test_grub_check_gates_reboot(self):
        # 成功分支必须要求语法校验通过；失败原因文案进失败分支。
        script = build_dd_script("a" * 32)
        self.assertIn("grub-script-check", script)
        self.assertIn("command -v grub-script-check", script)
        self.assertIn('[ "$_dd_grub_check_ok" = "1" ]', script)
        self.assertIn("grub.cfg failed grub-script-check", script)

    def test_trigger_upload_size_mismatch_returns_false(self):
        # 上传截断（远端只有一半）：大小校验失败，不启动、不进确认。
        client = _TruncatingClient()
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("校验失败", message)
        self.assertFalse(any(c.startswith("setsid nohup bash")
                             for c in client.commands))

    def test_trigger_upload_sha256_mismatch_returns_false(self):
        # 大小对、内容错：SHA256 校验失败，不启动。
        client = _FakeSSHClient({
            "sha256sum /root/mbot-dd.sh":
                ("0" * 64 + "  /root/mbot-dd.sh\n", ""),
            "test -f /root/mbot-dd.log": ("DD_STARTED\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("SHA256", message)
        self.assertFalse(any(c.startswith("setsid nohup bash")
                             for c in client.commands))

    def test_trigger_upload_verified_before_launch(self):
        # 正常上传：SHA256 核对过才启动（校验命令在启动之前）。
        client = _FakeSSHClient({"test -f /root/mbot-dd.log":
                                 ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertTrue(ok, message)
        check = [i for i, c in enumerate(client.commands)
                 if c.startswith("sha256sum ")]
        launch = [i for i, c in enumerate(client.commands)
                  if c.startswith("setsid nohup bash")]
        self.assertEqual(len(check), 1)
        self.assertEqual(len(launch), 1)
        self.assertLess(check[0], launch[0])

    def test_trigger_clears_stale_log_before_launch(self):
        # 启动前删旧日志：上一轮残留的日志不再让 test -f 确认误报。
        client = _FakeSSHClient({"test -f /root/mbot-dd.log":
                                 ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertTrue(ok)
        clear = [i for i, c in enumerate(client.commands)
                 if c == f"rm -f {DD_SCRIPT_LOG_PATH}"]
        launch = [i for i, c in enumerate(client.commands)
                  if c.startswith("setsid nohup bash")]
        self.assertEqual(len(clear), 1)
        self.assertEqual(len(launch), 1)
        self.assertLess(clear[0], launch[0])


class TestEnableIpv6Delayed(unittest.TestCase):
    """enable_ipv6_delayed（2026-12-08 IPv6 新策略，方案 (b)）：不改
    grub、不重启；DD 完成、IPv4 SSH 通之后，经 SSH 等 IPv4 就绪
    （地址 + 默认路由）→ 延时几秒 → 核实 global IPv6 地址与 VNIC
    分配一致且有默认路由 → ping6 实测能通 → /etc/gai.conf 写 IPv4
    优先（幂等）；任一步失败明确报错、不静默留关。SSH 全 mock
    （_ssh_connect 打桩），sleep 传 no-op 或记录。"""

    EXPECTED = "2603:c024:c021:1d01:0:b900:1705:d4bf"
    V4_ADDR_OUT = (
        "2: enp0s6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 9000 state UP\n"
        "    inet 10.0.0.72/24 brd 10.0.0.255 scope global dynamic "
        "enp0s6\n"
        "       valid_lft forever preferred_lft forever\n")
    V4_ROUTE_OUT = ("default via 10.0.0.1 dev enp0s6 proto dhcp "
                    "metric 100\n")
    ADDR_OUT = (
        "2: enp0s6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 9000 state UP\n"
        "    inet6 2603:c024:c021:1d01:0:b900:1705:d4bf/64 scope global "
        "dynamic mngtmpaddr noprefixroute\n"
        "       valid_lft forever preferred_lft forever\n")
    ROUTE_OUT = ("default via fe80::200:17ff:fec0:fdd1 dev enp0s6 proto ra "
                 "metric 1024 pref medium\n")
    PING_OK = ("1 packets transmitted, 1 received, 0% packet loss, "
               "time 0ms\n")

    def _client(self, v4_addr=V4_ADDR_OUT, v4_route=V4_ROUTE_OUT,
                v6_addr=ADDR_OUT, v6_route=ROUTE_OUT, ping=PING_OK,
                ping_err="", gai="HAS_PRECEDENCE\n"):
        return _FakeSSHClient({
            "/sbin/ip -4 addr show scope global": (v4_addr, ""),
            "/sbin/ip -4 route show default": (v4_route, ""),
            "/sbin/ip -6 addr show scope global": (v6_addr, ""),
            "/sbin/ip -6 route show default": (v6_route, ""),
            "ping -6 -c 1": (ping, ping_err),
            "grep -q -E '^precedence": (gai, ""),
        })

    def _run(self, client, expected=EXPECTED, timeout=300, sleeps=None):
        sleep = ((lambda s: sleeps.append(s)) if sleeps is not None
                 else (lambda s: None))
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            return enable_ipv6_delayed(
                "203.0.113.10", "b" * 32, expected_ipv6=expected,
                timeout=timeout, sleep=sleep)

    def test_full_flow_verifies_ipv4_then_ipv6_ping_and_gai(self):
        sleeps = []
        client = self._client()
        ok, detail = self._run(client, sleeps=sleeps)
        self.assertTrue(ok, detail)
        self.assertIn("IPv6 已延时开启", detail)
        self.assertIn(self.EXPECTED, detail)
        self.assertIn("IPv4 优先已配置", detail)
        # 触发条件是“IPv4 已通”之后再延时几秒（默认 5 秒），不是固定
        # 死等几分钟；成功路径里只 sleep 这一次延时。
        self.assertEqual(sleeps, [5])
        # 全程不改 grub、不重启：没有 reboot / grub / update-grub 命令。
        joined = "\n".join(client.commands)
        self.assertNotIn("reboot", joined)
        self.assertNotIn("grub", joined)
        self.assertNotIn("update-grub", joined)
        # 顺序：先查 IPv4（地址 + 路由）→ 再查 IPv6 → ping6 → gai.conf。
        self.assertLess(joined.index("ip -4 addr"),
                        joined.index("ip -6 addr"))
        self.assertLess(joined.index("ip -6 addr"),
                        joined.index("ping -6"))
        self.assertLess(joined.index("ping -6"),
                        joined.index("gai.conf"))

    def test_gai_missing_is_appended_once(self):
        # gai.conf 里没有 precedence 行：追加一次，复查到才算成功。
        class _GaiClient(_FakeSSHClient):
            def __init__(inner_self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                inner_self._probes = 0

            def exec_command(inner_self, command, timeout=None):
                if command.startswith("grep -q -E '^precedence"):
                    inner_self._probes += 1
                    state = ("NO_PRECEDENCE\n" if inner_self._probes == 1
                             else "HAS_PRECEDENCE\n")
                    return (None, _FakeStdout(state), _FakeStdout(""))
                return super().exec_command(command, timeout)

        client = _GaiClient({
            "/sbin/ip -4 addr show scope global": (self.V4_ADDR_OUT, ""),
            "/sbin/ip -4 route show default": (self.V4_ROUTE_OUT, ""),
            "/sbin/ip -6 addr show scope global": (self.ADDR_OUT, ""),
            "/sbin/ip -6 route show default": (self.ROUTE_OUT, ""),
            "ping -6 -c 1": (self.PING_OK, ""),
        })
        ok, detail = self._run(client)
        self.assertTrue(ok, detail)
        appends = [c for c in client.commands
                   if ">> /etc/gai.conf" in c]
        self.assertEqual(len(appends), 1)
        self.assertIn("precedence ::ffff:0:0/96", appends[0])

    def test_gai_already_present_not_appended(self):
        # gai.conf 里已有 precedence 行：不动，不重复写。
        client = self._client()
        ok, detail = self._run(client)
        self.assertTrue(ok, detail)
        self.assertFalse(any(">> /etc/gai.conf" in c
                             for c in client.commands))

    def test_ipv4_late_then_ready(self):
        # IPv4 地址迟到两次才出现：等它就绪再走下一步，仍成功。
        class _LateV4Client(_FakeSSHClient):
            def __init__(inner_self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                inner_self._probes = 0

            def exec_command(inner_self, command, timeout=None):
                if command.startswith("/sbin/ip -4 addr"):
                    inner_self._probes += 1
                    if inner_self._probes <= 2:
                        return (None, _FakeStdout(""), _FakeStdout(""))
                return super().exec_command(command, timeout)

        client = _LateV4Client({
            "/sbin/ip -4 addr show scope global": (self.V4_ADDR_OUT, ""),
            "/sbin/ip -4 route show default": (self.V4_ROUTE_OUT, ""),
            "/sbin/ip -6 addr show scope global": (self.ADDR_OUT, ""),
            "/sbin/ip -6 route show default": (self.ROUTE_OUT, ""),
            "ping -6 -c 1": (self.PING_OK, ""),
            "grep -q -E '^precedence": ("HAS_PRECEDENCE\n", ""),
        })
        ok, detail = self._run(client)
        self.assertTrue(ok, detail)

    def test_ipv4_never_ready_fails(self):
        # IPv4 一直未就绪（无 global 地址）：明确报错，不往下走。
        client = self._client(v4_addr="")
        ok, detail = self._run(client, timeout=0)
        self.assertFalse(ok)
        self.assertIn("IPv4 未就绪", detail)
        self.assertFalse(any("ip -6 addr" in c for c in client.commands))

    def test_ipv6_late_then_ready(self):
        # IPv6 地址迟到两次才出现：等它出现，仍成功。
        class _LateV6Client(_FakeSSHClient):
            def __init__(inner_self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                inner_self._probes = 0

            def exec_command(inner_self, command, timeout=None):
                if command.startswith("/sbin/ip -6 addr"):
                    inner_self._probes += 1
                    if inner_self._probes <= 2:
                        return (None, _FakeStdout(""), _FakeStdout(""))
                return super().exec_command(command, timeout)

        client = _LateV6Client({
            "/sbin/ip -4 addr show scope global": (self.V4_ADDR_OUT, ""),
            "/sbin/ip -4 route show default": (self.V4_ROUTE_OUT, ""),
            "/sbin/ip -6 addr show scope global": (self.ADDR_OUT, ""),
            "/sbin/ip -6 route show default": (self.ROUTE_OUT, ""),
            "ping -6 -c 1": (self.PING_OK, ""),
            "grep -q -E '^precedence": ("HAS_PRECEDENCE\n", ""),
        })
        ok, detail = self._run(client)
        self.assertTrue(ok, detail)

    def test_no_expected_ipv6_accepts_any_global(self):
        # 没传预期地址时：任一 global IPv6 + 默认路由即算开启成功。
        ok, detail = self._run(self._client(), expected=None)
        self.assertTrue(ok, detail)
        self.assertIn("IPv6 已延时开启", detail)

    def test_address_mismatch_fails(self):
        # 地址与 VNIC 分配不一致：明确报错，不当作已开。
        other = ("    inet6 2603:c024:c021:1d01:0:b900:1705:dead/64 "
                 "scope global dynamic mngtmpaddr\n")
        ok, detail = self._run(self._client(v6_addr=other), timeout=0)
        self.assertFalse(ok)
        self.assertIn("不一致", detail)

    def test_no_address_after_delay_fails(self):
        # 传了预期地址、一个 global 地址都没出现：报不一致（含
        # “无 global 地址”）；不传预期地址时报“未出现 global IPv6”。
        ok, detail = self._run(self._client(v6_addr=""), timeout=0)
        self.assertFalse(ok)
        self.assertIn("不一致", detail)
        self.assertIn("无 global 地址", detail)

        ok, detail = self._run(self._client(v6_addr=""), expected=None,
                               timeout=0)
        self.assertFalse(ok)
        self.assertIn("未出现 global IPv6", detail)

    def test_no_default_route_fails(self):
        # 地址有了、但无 IPv6 默认路由：同样算失败（网不通）。
        ok, detail = self._run(self._client(v6_route=""), timeout=0)
        self.assertFalse(ok)
        self.assertIn("默认路由", detail)

    def test_ping_failure_fails(self):
        # 地址有了、路由有了、但 ping6 不通：明确报错（可能安全列表
        # 未放行 ::/0 出方向），保持纯 IPv4，不假装已开。
        ping = ("1 packets transmitted, 0 received, 100% packet loss, "
                "time 0ms\n")
        client = self._client(ping=ping)
        ok, detail = self._run(client)
        self.assertFalse(ok)
        self.assertIn("不通", detail)
        self.assertIn("安全列表", detail)
        # ping 不通即失败，不走到 gai.conf 步骤。
        self.assertFalse(any(">> /etc/gai.conf" in c
                             for c in client.commands))

    def test_ping_missing_skips_with_note(self):
        # 本机无 ping6 命令：跳过实测、不因此判失败，结果里注明。
        ok, detail = self._run(self._client(
            ping="", ping_err="bash: ping: command not found\n"))
        self.assertTrue(ok, detail)
        self.assertIn("未实测连通性", detail)

    def test_gai_write_verify_failure(self):
        # 追加后复查仍无 precedence 行：明确报错。
        ok, detail = self._run(self._client(gai="NO_PRECEDENCE\n"))
        self.assertFalse(ok)
        self.assertIn("gai.conf", detail)

    def test_parse_global_ipv4_addresses(self):
        # 只取 scope global 的 inet，返回地址列表。
        from oci.dd_init import _parse_global_ipv4_addresses
        found = _parse_global_ipv4_addresses(self.V4_ADDR_OUT)
        self.assertEqual(found, ["10.0.0.72"])
        self.assertEqual(_parse_global_ipv4_addresses(""), [])

    def test_parse_global_ipv6_addresses(self):
        # 只取 scope global 的 inet6，返回地址列表（调用方再归一化后比对）。
        from oci.dd_init import _normalize_ipv6, _parse_global_ipv6_addresses
        found = _parse_global_ipv6_addresses(self.ADDR_OUT)
        self.assertEqual(found, [self.EXPECTED])
        # 压缩/展开形式归一化后比对：大写全展开的同一地址归一化后与
        # 小写压缩形式相等（c024 本无前导 0，归一化后不变；0C24 → c24）。
        self.assertEqual(
            _normalize_ipv6("2603:0C24:0C21:1D01:0000:B900:1705:D4BF"),
            "2603:c24:c21:1d01:0:b900:1705:d4bf")
        self.assertEqual(_normalize_ipv6(self.EXPECTED), self.EXPECTED)
        self.assertEqual(
            _normalize_ipv6("2603:0C24:0C21:1D01:0000:B900:1705:D4BF"),
            _normalize_ipv6("2603:c24:c21:1d01::b900:1705:d4bf"))
        # link-local 与临时地址不算 global。
        link_local = ("    inet6 fe80::1ff:fe00:1/64 scope link\n"
                      "    inet6 2603:c024:c021:1d01::2/64 scope global "
                      "temporary dynamic\n")
        self.assertEqual(
            _parse_global_ipv6_addresses(link_local),
            ["2603:c024:c021:1d01::2"])


class TestInstallnetMirror(unittest.TestCase):
    """v2.43.2 DD 提速：圣何塞钉 Berkeley 快镜像，其他区域不走。"""

    def test_sanjose_uses_berkeley_mirror(self):
        self.assertEqual(
            dd_installnet_mirror("us-sanjose-1"),
            "http://mirrors.ocf.berkeley.edu/debian")

    def test_other_regions_no_mirror(self):
        for region in ("ap-singapore-1", "us-chicago-1", "eu-frankfurt-1",
                       None, ""):
            self.assertIsNone(dd_installnet_mirror(region), region)

    def test_region_match_is_case_insensitive(self):
        self.assertEqual(
            dd_installnet_mirror("US-SANJOSE-1"),
            "http://mirrors.ocf.berkeley.edu/debian")
        self.assertEqual(
            dd_installnet_mirror(" us-sanjose-1 "),
            "http://mirrors.ocf.berkeley.edu/debian")

    def test_build_dd_script_sanjose_adds_mirror_flag(self):
        script = build_dd_script("c" * 32, region="us-sanjose-1")
        self.assertIn('-mirror "http://mirrors.ocf.berkeley.edu/debian"',
                      script)

    def test_build_dd_script_other_region_no_mirror_flag(self):
        for region in ("ap-singapore-1", None):
            script = build_dd_script("c" * 32, region=region)
            self.assertNotIn("-mirror", script)

    def test_trigger_uploads_script_with_mirror_for_sanjose(self):
        # 触发侧传的 DD 脚本：圣何塞含 -mirror，新加坡不含。
        client = _FakeSSHClient(
            {"test -f /root/mbot-dd.log": ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, region="us-sanjose-1",
                sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertIn('-mirror "http://mirrors.ocf.berkeley.edu/debian"',
                      client.sftp.store[DD_SCRIPT_PATH])
        client2 = _FakeSSHClient(
            {"test -f /root/mbot-dd.log": ("DD_STARTED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client2):
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, region="ap-singapore-1",
                sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertNotIn("-mirror", client2.sftp.store[DD_SCRIPT_PATH])

    def test_thread_starter_passes_region_to_trigger(self):
        with mock.patch("oci.dd_init.trigger_dd_via_ssh",
                        return_value=(True, "DD 脚本已启动")) as mock_trig, \
                mock.patch("oci.dd_init.run_dd_init",
                           return_value=True):
            thread = start_dd_trigger_and_init(
                "203.0.113.10", "b" * 32, "",
                instance_name="ARM_2026-12-08", region="us-sanjose-1")
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive(), "触发线程应在 5 秒内结束")
        self.assertEqual(mock_trig.call_args.kwargs["region"],
                         "us-sanjose-1")


class TestDdRequirePinnedFingerprint(unittest.TestCase):
    """P0-2 (c)：DD_REQUIRE_PINNED_FINGERPRINT=1 时无预期指纹即阻断。"""

    def _run(self, env_value, **kwargs):
        events = []
        kwargs.setdefault("on_event", lambda t, m: events.append(t))
        with mock.patch.dict(
                os.environ,
                {"DD_REQUIRE_PINNED_FINGERPRINT": env_value},
                clear=False), \
                mock.patch("oci.dd_init.wait_for_dd",
                           return_value=True) as fake_wait, \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("unknown", "skip")), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")):
            result = run_dd_init("1.2.3.4", "pw",
                                 "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-12-08", **kwargs)
        return result, events, fake_wait

    def test_env_values(self):
        for value in ("1", "true", "yes", "on", "TRUE", " On "):
            with mock.patch.dict(os.environ,
                                 {"DD_REQUIRE_PINNED_FINGERPRINT": value},
                                 clear=False):
                self.assertTrue(_require_pinned_fingerprint(), value)
        for value in ("0", "false", "no", "off", "", "maybe"):
            with mock.patch.dict(os.environ,
                                 {"DD_REQUIRE_PINNED_FINGERPRINT": value},
                                 clear=False):
                self.assertFalse(_require_pinned_fingerprint(), value)
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ.pop("DD_REQUIRE_PINNED_FINGERPRINT", None)
            self.assertFalse(_require_pinned_fingerprint())

    def test_switch_on_blocks_without_fingerprint(self):
        result, events, fake_wait = self._run("1")
        self.assertFalse(result)
        fake_wait.assert_not_called()
        self.assertIn("dd_fingerprint_required", events)
        self.assertNotIn("dd_done", events)

    def test_switch_on_allows_with_fingerprint(self):
        result, events, fake_wait = self._run(
            "1", expected_fingerprint="aabbccddeeff")
        self.assertTrue(result)
        fake_wait.assert_called_once()
        self.assertEqual(
            fake_wait.call_args.kwargs.get("expected_fingerprint"),
            "aabbccddeeff")
        self.assertNotIn("dd_fingerprint_required", events)

    def test_switch_off_allows_without_fingerprint(self):
        result, events, fake_wait = self._run("0")
        self.assertTrue(result)
        fake_wait.assert_called_once()
        self.assertIn("dd_host_key_unpinned", events)

    def test_trigger_blocked_when_switch_on(self):
        with mock.patch.dict(
                os.environ, {"DD_REQUIRE_PINNED_FINGERPRINT": "1"},
                clear=False), \
                mock.patch("oci.dd_init._ssh_connect") as mock_connect:
            ok, message = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("预期", message)
        mock_connect.assert_not_called()

    def test_trigger_passes_expected_fingerprint(self):
        client = _FakeSSHClient(
            {"test -f /root/mbot-dd.log": ("DD_STARTED\n", "")})
        with mock.patch.dict(
                os.environ, {"DD_REQUIRE_PINNED_FINGERPRINT": "1"},
                clear=False), \
                mock.patch("oci.dd_init._ssh_connect",
                           return_value=client) as mock_connect:
            ok, _ = trigger_dd_via_ssh(
                "203.0.113.10", "b" * 32, sleep=lambda s: None,
                expected_fingerprint="aabbcc")
        self.assertTrue(ok)
        self.assertEqual(
            mock_connect.call_args.kwargs.get("expected_fingerprint"),
            "aabbcc")


class TestDropOldHostKey(unittest.TestCase):
    """P0-2 (a)：DD 成功后清掉钉住表里旧系统的指纹。"""

    def test_drop_removes_only_that_endpoint(self):
        store = {("203.0.113.10", 22): "010203",
                 ("203.0.113.10", DD_SSH_PORT): "090909",
                 ("203.0.113.11", 22): "010203"}
        self.assertTrue(_drop_host_key(store, "203.0.113.10", 22))
        self.assertNotIn(("203.0.113.10", 22), store)
        self.assertEqual(store[("203.0.113.10", DD_SSH_PORT)], "090909")
        self.assertIn(("203.0.113.11", 22), store)

    def test_drop_missing_key_returns_false(self):
        self.assertFalse(_drop_host_key({}, "203.0.113.10", 22))
        self.assertFalse(_drop_host_key(None, "203.0.113.10", 22))

    def test_full_flow_drops_old_system_fingerprint(self):
        # 真实 wait_for_dd（替身 paramiko）：先连上 22 钉住旧系统指纹，
        # 再连上目标端口钉住新系统指纹；DD 成功后补公钥那步拿到的
        # store 里 22 的旧指纹已清、目标端口的新指纹还在；且第二次
        # dd_host_key_unpinned 事件带新指纹、写清“待核对”。
        # 注：真实 wait_for_dd 默认轮询 30 秒，本测试会等一轮。
        events = []
        captured = {}

        def _capture_add_keys(public_ip, password, keys, **kwargs):
            captured["store"] = dict(kwargs.get("host_key_store") or {})
            return 1, 1, None

        client = _PortKeyFakeClient()

        def _fake_run_ssh_command(a_client, command, timeout=30):
            if a_client.port == 22:
                return UBUNTU_OS_RELEASE, ""
            return DEBIAN13_OS_RELEASE, ""

        with mock.patch("oci.dd_init._load_paramiko",
                        return_value=_fake_paramiko_for_dd(client)), \
                mock.patch("oci.dd_init._run_ssh_command",
                           side_effect=_fake_run_ssh_command), \
                mock.patch("oci.dd_init.add_ssh_keys",
                           side_effect=_capture_add_keys), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("unknown", "skip")), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")):
            result = run_dd_init(
                "203.0.113.10", "pw", "#!/bin/bash\necho x\n",
                instance_name="ARM_2026-12-08",
                ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                          "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                          " test-key-1"],
                on_event=lambda t, m: events.append((t, m)))
        self.assertTrue(result)
        store = captured["store"]
        self.assertNotIn(("203.0.113.10", 22), store)
        self.assertEqual(store.get(("203.0.113.10", DD_SSH_PORT)), "090909")
        unpinned = [m for t, m in events if t == "dd_host_key_unpinned"]
        self.assertEqual(len(unpinned), 2)
        self.assertIn("待核对", unpinned[1])
        self.assertIn("09:09:09", unpinned[1])


class TestDisablePasswordLogin(unittest.TestCase):
    """P0-16：DD 完成后关闭密码登录（只留密钥），失败不判 DD 失败。"""

    def test_disable_ok(self):
        client = _FakeSSHClient({
            "sshd -t && echo SSHD_CONFIG_OK": ("SSHD_CONFIG_OK\n", ""),
            "sshd -T 2>/dev/null": ("passwordauthentication no\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = disable_password_login_on_host("1.2.3.4", "pw")
        self.assertTrue(ok, detail)
        self.assertIn("密码登录已关闭", detail)
        joined = "\n".join(client.commands)
        self.assertIn("PasswordAuthentication no", joined)
        self.assertIn("sshd -t", joined)
        self.assertIn("systemctl restart ssh", joined)

    def test_disable_sshd_config_check_fails_rolls_back(self):
        client = _FakeSSHClient({
            "sshd -t && echo SSHD_CONFIG_OK": ("", "bad config"),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = disable_password_login_on_host("1.2.3.4", "pw")
        self.assertFalse(ok)
        self.assertIn("回滚", detail)
        joined = "\n".join(client.commands)
        self.assertIn("PermitRootLogin yes", joined)

    def test_disable_verify_fails(self):
        client = _FakeSSHClient({
            "sshd -t && echo SSHD_CONFIG_OK": ("SSHD_CONFIG_OK\n", ""),
            "sshd -T 2>/dev/null": ("passwordauthentication yes\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            ok, detail = disable_password_login_on_host("1.2.3.4", "pw")
        self.assertFalse(ok)
        self.assertIn("核实不到 no", detail)

    def test_disable_ssh_unreachable(self):
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=Exception("no route")):
            ok, detail = disable_password_login_on_host("1.2.3.4", "pw")
        self.assertFalse(ok)

    def _run_init(self, **kwargs):
        events = []
        messages = []
        kwargs.setdefault(
            "on_event",
            lambda t, m: (events.append(t), messages.append(m)))
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("unknown", "skip")), \
                mock.patch("oci.dd_init.add_ssh_keys",
                           return_value=(1, 1, None)), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")) as mock_disable:
            result = run_dd_init("1.2.3.4", "pw",
                                 "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-12-08", **kwargs)
        return result, events, messages, mock_disable

    def test_run_dd_init_disables_when_keys_added(self):
        user_key = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                    "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                    " test-key-1")
        result, events, messages, mock_disable = self._run_init(
            ssh_keys=[user_key], user_ssh_keys=[user_key])
        self.assertTrue(result)
        mock_disable.assert_called_once()
        self.assertIn("password_login_disabled", events)
        self.assertIn("密码登录已关闭", " ".join(messages))

    def test_run_dd_init_skips_disable_when_only_guard_key(self):
        # P0-16 guard 公钥锁死漏洞：只有 guard 公钥（面板管理 key，
        # 用户手里没有私钥）时，绝不能关密码登录；否则用户既没密码
        # 又没私钥、被锁在门外。
        guard_key = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                     "guardkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                     " guard-key")
        result, events, messages, mock_disable = self._run_init(
            ssh_keys=[guard_key], user_ssh_keys=[])
        self.assertTrue(result)
        mock_disable.assert_not_called()
        self.assertIn("password_login_disable_skipped", events)
        self.assertIn("未关闭密码登录", " ".join(messages))

    def test_run_dd_init_disables_when_user_key_already_present(self):
        # 边界：用户 key 本来就在 authorized_keys 里（add 时报 EXISTS、
        # 新增数为 0），但 key 确实在表里，关密码是安全的。
        user_key = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                    "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                    " test-key-1")
        guard_key = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                     "guardkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                     " guard-key")
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("unknown", "skip")), \
                mock.patch("oci.dd_init.add_ssh_keys",
                           side_effect=[(0, 1, None), (1, 1, None)]), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")) as mock_disable:
            result = run_dd_init(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                instance_name="AMD_2026-12-08",
                ssh_keys=[user_key, guard_key],
                user_ssh_keys=[user_key],
                on_event=lambda t, m: (events.append(t),
                                       messages.append(m)))
        self.assertTrue(result)
        mock_disable.assert_called_once()
        self.assertIn("password_login_disabled", events)
        self.assertIn("密码登录已关闭", " ".join(messages))

    def test_run_dd_init_skips_disable_when_no_keys(self):
        result, events, messages, mock_disable = self._run_init()
        self.assertTrue(result)
        mock_disable.assert_not_called()
        self.assertIn("password_login_disable_skipped", events)
        self.assertIn("未关闭密码登录", " ".join(messages))

    def test_run_dd_init_disable_opt_out(self):
        result, events, _messages, mock_disable = self._run_init(
            ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                      "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                      " test-key-1"],
            disable_password_login=False)
        self.assertTrue(result)
        mock_disable.assert_not_called()
        self.assertNotIn("password_login_disabled", events)
        self.assertNotIn("password_login_disable_skipped", events)

    def test_run_dd_init_disable_failure_still_succeeds(self):
        events = []
        messages = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("unknown", "skip")), \
                mock.patch("oci.dd_init.add_ssh_keys",
                           return_value=(1, 1, None)), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(False, "sshd -t 配置校验不过")):
            result = run_dd_init(
                "1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                instance_name="AMD_2026-12-08",
                ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                          "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                          " test-key-1"],
                user_ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                               "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                               " test-key-1"],
                on_event=lambda t, m: (events.append(t),
                                       messages.append(m)))
        self.assertTrue(result)
        self.assertIn("password_login_disable_failed", events)
        self.assertIn("关闭密码登录失败", " ".join(messages))

    def test_run_dd_init_no_script_disables_too(self):
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.add_ssh_keys",
                           return_value=(1, 1, None)), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")) as mock_disable:
            result = run_dd_init(
                "1.2.3.4", "pw", None,
                instance_name="ARM_2026-12-08",
                ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                          "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                          " test-key-1"],
                user_ssh_keys=["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
                               "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
                               " test-key-1"],
                on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        mock_disable.assert_called_once()
        self.assertIn("password_login_disabled", events)


class TestDdSecurityMarkers(unittest.TestCase):
    """P0-15：dd_security.sh 完成/失败标记核查（标记不存在时跳过）。"""

    def test_done_marker_ok(self):
        client = _FakeSSHClient({
            "test -f /var/log/dd-security.done": ("HAS_DONE\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            status, _detail = check_dd_security_markers("1.2.3.4", "pw")
        self.assertEqual(status, "ok")

    def test_failed_marker_reports_reason(self):
        client = _FakeSSHClient({
            "test -f /var/log/dd-security.done":
                ("HAS_FAILED\napt-get update 失败\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            status, detail = check_dd_security_markers("1.2.3.4", "pw")
        self.assertEqual(status, "failed")
        self.assertIn("apt-get update 失败", detail)

    def test_no_markers_unknown(self):
        client = _FakeSSHClient({})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            status, detail = check_dd_security_markers("1.2.3.4", "pw")
        self.assertEqual(status, "unknown")
        self.assertIn("跳过核查", detail)

    def test_failed_wins_over_done(self):
        client = _FakeSSHClient({
            "test -f /var/log/dd-security.done":
                ("HAS_DONE\nHAS_FAILED\n", ""),
        })
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            status, _detail = check_dd_security_markers("1.2.3.4", "pw")
        self.assertEqual(status, "failed")

    def test_ssh_unreachable_unknown(self):
        with mock.patch("oci.dd_init._ssh_connect",
                        side_effect=Exception("no route")):
            status, _detail = check_dd_security_markers("1.2.3.4", "pw")
        self.assertEqual(status, "unknown")

    def test_run_dd_init_emits_incomplete_but_still_succeeds(self):
        events = []
        with mock.patch("oci.dd_init.wait_for_dd",
                        return_value=True), \
                mock.patch("oci.dd_init.run_init_script",
                           return_value=(True, 0, "ok")), \
                mock.patch("oci.dd_init.verify_password_login",
                           return_value=(True, "ok")), \
                mock.patch("oci.dd_init.check_dd_security_markers",
                           return_value=("failed",
                                         "dd_security.sh 失败标记存在")), \
                mock.patch("oci.dd_init.disable_password_login_on_host",
                           return_value=(True, "ok")):
            result = run_dd_init("1.2.3.4", "pw", "#!/bin/bash\necho x\n",
                                 instance_name="AMD_2026-12-08",
                                 on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        self.assertIn("dd_security_incomplete", events)
        self.assertIn("init_done", events)


if __name__ == "__main__":
    unittest.main()
