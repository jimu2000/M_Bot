#!/usr/bin/env python3
"""DD 重装 + 初始化流程测试（oci/dd_init.py 与 boot_form 的 DD 分支）。

SSH 全 mock，不连真实机器。密码只用测试用的假值，绝不出现真实凭据。
"""

import io
import unittest
from unittest import mock

from oci.dd_init import (
    DD_INSTALLNET_SHA256,
    DD_SSH_PORT,
    INIT_DONE_PATH,
    INIT_LOG_PATH,
    INIT_SCRIPT_PATH,
    ROOT_LOGIN_CONF,
    HostKeyChangedError,
    _pin_host_key,
    add_ssh_keys,
    build_dd_script,
    run_dd_init,
    run_init_script,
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
        return None, _FakeStdout(""), _FakeStdout("")

    def open_sftp(self):
        return self.sftp

    def close(self):
        self.closed = True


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
        永远等不到新系统而 30 分钟超时。"""
        pwd = "d" * 32
        script = build_dd_script(pwd)
        # DD 命令和最后的 reboot 连成一条命令，用分号链起来
        #（InstallNET.sh 正常走完也 exit 1，用 && 链永远跑不到
        # reboot，所以必须用 ;，不能用 &&）。
        installnet_pos = script.index("bash InstallNET.sh")
        installnet_line = script[installnet_pos:].split("\n")[0]
        self.assertIn("; sleep 5; reboot", installnet_line)
        self.assertNotIn("&& reboot", installnet_line)


class TestBuildUserDataDd(unittest.TestCase):
    def test_dd_returns_dd_script_not_startup_script(self):
        pwd = "b" * 32
        init = "#!/bin/bash\necho init\n"
        user_data = build_user_data(pwd, init, dd=True)
        self.assertIn("InstallNET.sh", user_data)
        self.assertIn("-debian 13", user_data)
        # 初始化脚本不拼进 user-data（DD 后经 SSH 执行）
        self.assertNotIn("echo init", user_data)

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

    def test_install_security_false_no_user_script(self):
        from web.tasks import _dd_security_payload
        files, combined, _keys = _dd_security_payload(
            None, None, install_security=False)
        self.assertEqual(files, [])
        self.assertEqual(combined, "")


if __name__ == "__main__":
    unittest.main()
