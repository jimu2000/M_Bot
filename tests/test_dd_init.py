#!/usr/bin/env python3
"""DD 重装 + 初始化流程测试（oci/dd_init.py 与 boot_form 的 DD 分支）。

SSH 全 mock，不连真实机器。密码只用测试用的假值，绝不出现真实凭据。
"""

import gzip
import hashlib
import io
import os
import random
import subprocess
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
    DD_SSH_PORT,
    DD_TRIGGER_SSH_PORT,
    INIT_DONE_PATH,
    INIT_LOG_PATH,
    INIT_SCRIPT_PATH,
    ROOT_LOGIN_CONF,
    HostKeyChangedError,
    _pin_host_key,
    _read_dd_failed_marker,
    _read_dd_progress,
    add_ssh_keys,
    build_dd_script,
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
        # S6：密码经 shlex.quote() 引用（安全字符原样返回，不再手写单引号）。
        import shlex
        self.assertIn("-pwd %s" % shlex.quote(pwd), script)
        self.assertIn('-swap "1024"', script)
        self.assertIn("leitbogioro", script)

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


class TestAddSshKeys(unittest.TestCase):
    """add_ssh_keys：DD 后把公钥补回 authorized_keys。"""

    KEY1 = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMfK2"
            "testkeydataaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa test-key-1")
    KEY2 = ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCtestkeydata"
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa test-key-2")

    def test_empty_keys_no_ssh(self):
        # 空 / None keys 直接返回，不连 SSH。
        with mock.patch("oci.dd_init._ssh_connect") as connect:
            self.assertEqual(add_ssh_keys("1.2.3.4", "pw", []), (0, None))
            self.assertEqual(add_ssh_keys("1.2.3.4", "pw", None), (0, None))
        connect.assert_not_called()

    def test_new_key_appended(self):
        client = _FakeSSHClient(
            {"mkdir -p /root/.ssh": ("ADDED\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            added, err = add_ssh_keys("1.2.3.4", "pw", [self.KEY1])
        self.assertIsNone(err)
        self.assertEqual(added, 1)
        self.assertEqual(len(client.commands), 1)
        cmd = client.commands[0]
        self.assertIn("/root/.ssh/authorized_keys", cmd)
        self.assertIn("test-key-1", cmd)

    def test_existing_key_skipped(self):
        # grep 命中（已存在）时不追加，返回 0。
        client = _FakeSSHClient(
            {"mkdir -p /root/.ssh": ("EXISTS\n", "")})
        with mock.patch("oci.dd_init._ssh_connect",
                        return_value=client):
            added, err = add_ssh_keys("1.2.3.4", "pw", [self.KEY1])
        self.assertIsNone(err)
        self.assertEqual(added, 0)
        self.assertIn("EXISTS", client.commands[0])

    def test_mixed_new_and_existing(self):
        # 两条钥匙：第一条追加、第二条已存在，只计 1 条。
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
            added, err = add_ssh_keys("1.2.3.4", "pw",
                                      [self.KEY1, self.KEY2])
        self.assertIsNone(err)
        self.assertEqual(added, 1)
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
        files, combined, _keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", None)
        remotes = [f["remote"] for f in files]
        self.assertIn("/usr/local/bin/oracle_traffic_ultimate.py", remotes)
        self.assertIn("/usr/local/bin/vps_security_guard.sh", remotes)
        self.assertIn("DD 安全加固", combined)
        self.assertIn("#!/bin/bash\necho hi", combined)
        # Security hardening runs first, then the user's script. 先跑
        # 加固，再跑用户脚本。
        self.assertLess(combined.index("DD 安全加固"),
                        combined.index("#!/bin/bash\necho hi"))

    def test_install_security_false_skips_hardening(self):
        from web.tasks import _dd_security_payload
        files, combined, _keys = _dd_security_payload(
            "#!/bin/bash\necho hi\n", None, install_security=False)
        self.assertEqual(files, [])
        self.assertNotIn("DD 安全加固", combined)
        self.assertEqual(combined, "#!/bin/bash\necho hi")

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
                             tmp_initrd=None):
        """在假根目录实跑抽出的 _dd_installer_files_ok，返回 (ok, reason)。"""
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
            fn = self._extract_installer_check(script, root)
            harness = (fn + "\nif _dd_installer_files_ok; then echo OK;"
                       " else echo \"FAIL:$_dd_files_reason\"; fi\n")
            result = subprocess.run(["/bin/bash", "-c", harness],
                                    capture_output=True, text=True,
                                    timeout=60)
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

    def test_installer_size_bounds_match_constants(self):
        script = build_dd_script("a" * 32)
        self.assertEqual(DD_INSTALLER_MIN_KERNEL_BYTES, 10 * 1024 * 1024)
        self.assertEqual(DD_INSTALLER_MIN_INITRD_BYTES, 10 * 1024 * 1024)
        self.assertIn(str(DD_INSTALLER_MIN_KERNEL_BYTES), script)
        self.assertIn(str(DD_INSTALLER_MIN_INITRD_BYTES), script)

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


if __name__ == "__main__":
    unittest.main()
