#!/usr/bin/env python3
"""DD 模块高危审计修复回归测试：

- validate_ssh_public_key wire format 真解析（伪造公钥拒绝）；
- guard 公钥按 (类型, blob) 身份从 user_keys 扣除（两层）；
- keys 文件收录 ecdsa/sk 公钥不静默丢弃；
- Debian 13 判定（点版本 / inactive 子串误判）；
- grub 失败回退移到原系统入口；
- 受保护名单未配置时一键 DD fail-closed；
- 取消接线（stop_event 传入 + dd_cancelled 事件）。

只用构造的合法 wire format 测试公钥（非真实凭据），不连真机。
"""

import base64
import os
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci import dd_init
from oci.dd_init import (build_dd_script, protected_dd_configured,
                         ssh_public_key_identity, validate_ssh_public_key)


def _field(data):
    return struct.pack(">I", len(data)) + data


def _key(key_type, *fields, comment="test"):
    blob = base64.b64encode(
        _field(key_type.encode()) + b"".join(_field(f) for f in fields)
    ).decode()
    return f"{key_type} {blob} {comment}"


ED = _key("ssh-ed25519", bytes([1]) * 32, comment="user")
ED2 = _key("ssh-ed25519", bytes([2]) * 32, comment="user2")
GUARD = _key("ssh-ed25519", bytes([3]) * 32, comment="guard")
GUARD_RECOMMENTED = _key("ssh-ed25519", bytes([3]) * 32, comment="mine")
ECDSA_POINT = b"\x04" + bytes.fromhex(
    "6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296"
    "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5")
ECDSA = _key("ecdsa-sha2-nistp256", b"nistp256", ECDSA_POINT)
SK_ED = _key("sk-ssh-ed25519@openssh.com", bytes([7]) * 32, b"ssh:")
SK_EC = _key("sk-ecdsa-sha2-nistp256@openssh.com", b"nistp256",
             ECDSA_POINT, b"ssh:")
RSA = _key("ssh-rsa", b"\x01\x00\x01",
           b"\x00\xc0" + b"\x11" * 254 + b"\x03")


class TestValidateWireFormat(unittest.TestCase):
    def test_valid_all_types(self):
        for key in (ED, ECDSA, SK_ED, SK_EC, RSA):
            self.assertEqual(validate_ssh_public_key(key), key)

    def test_rejects_forged_blob(self):
        for bad in (
                "ssh-ed25519 AAAAAAAAAAAAAAAA",
                "ssh-ed25519 " + "A" * 68,
                # 内嵌算法与声明不符
                ED.replace("ssh-ed25519", "ssh-rsa", 1),
                # ed25519 密钥长度不对
                _key("ssh-ed25519", bytes([1]) * 31),
                _key("ssh-ed25519", bytes(32)),
                # 尾部残留字节
                "ssh-ed25519 " + base64.b64encode(
                    _field(b"ssh-ed25519") + _field(bytes([1]) * 32)
                    + b"junk").decode(),
                # ecdsa 点不在曲线上 / 曲线名不符
                _key("ecdsa-sha2-nistp256", b"nistp256",
                     b"\x04" + bytes([1]) * 64),
                _key("ecdsa-sha2-nistp256", b"nistp384", ECDSA_POINT),
                # sk 缺 application
                _key("sk-ssh-ed25519@openssh.com", bytes([7]) * 32),
                # RSA 偶指数 / 小模数
                _key("ssh-rsa", b"\x02", b"\x00\xc0" + b"\x11" * 254 + b"\x03"),
                _key("ssh-rsa", b"\x01\x00\x01", b"\x00\xc0\x11\x03"),
        ):
            with self.assertRaises(ValueError, msg=bad):
                validate_ssh_public_key(bad)

    def test_identity_ignores_comment(self):
        self.assertEqual(ssh_public_key_identity(GUARD),
                         ssh_public_key_identity(GUARD_RECOMMENTED))
        self.assertNotEqual(ssh_public_key_identity(GUARD),
                            ssh_public_key_identity(ED))
        self.assertIsNone(ssh_public_key_identity("ssh-ed25519 AAAA"))


class TestPayloadKeysFile(unittest.TestCase):
    def _payload(self, file_text, pasted=None):
        from web.tasks import _dd_security_payload
        with tempfile.NamedTemporaryFile(
                "w", suffix=".pub", delete=False) as f:
            f.write(file_text)
            path = f.name
        self.addCleanup(os.unlink, path)
        with mock.patch("web.tasks.get_guard_public_key",
                        return_value=GUARD):
            return _dd_security_payload(
                None, path, install_security=False,
                ssh_public_keys=pasted)

    def test_ecdsa_sk_collected_not_dropped(self):
        _files, _script, keys, user_keys = self._payload(
            ECDSA + "\n" + SK_ED + "\n" + SK_EC + "\n# comment\n\n")
        self.assertEqual(user_keys, [ECDSA, SK_ED, SK_EC])
        self.assertEqual(keys[0], GUARD)

    def test_guard_recommented_deducted_from_user_keys(self):
        _f, _s, keys, user_keys = self._payload(
            GUARD_RECOMMENTED + "\n" + ED + "\n",
            pasted=[GUARD_RECOMMENTED])
        self.assertEqual(user_keys, [ED])
        self.assertEqual(keys, [GUARD, ED])

    def test_forged_key_not_counted_as_user(self):
        _f, _s, _keys, user_keys = self._payload(
            "ssh-ed25519 AAAAAAAAAAAAAAAA forged\n")
        self.assertEqual(user_keys, [])


class TestDebian13Fields(unittest.TestCase):
    def test_point_version_and_codename(self):
        f = dd_init._parse_os_release_fields
        self.assertTrue(dd_init._is_debian13_fields(
            f('ID=debian\nVERSION_ID="13.1"\n')))
        self.assertTrue(dd_init._is_debian13_fields(
            f("ID=debian\nVERSION_CODENAME=trixie\n")))
        self.assertFalse(dd_init._is_debian13_fields(
            f("ID=ubuntu\nID_LIKE=debian\nVERSION_ID=\"13\"\n")))
        self.assertFalse(dd_init._is_debian13_fields(
            f('ID=debian\nVERSION_ID="12"\n')))


class TestGrubRollbackScript(unittest.TestCase):
    def test_failure_branches_roll_back(self):
        for enable_ipv6 in (False, True):
            script = build_dd_script(
                "123e4567-e89b-12d3-a456-426614174000",
                enable_ipv6=enable_ipv6)
            self.assertIn("_dd_rollback_to_original() {", script)
            self.assertNotIn("DD_ORIG_DEFAULT + _dd_shift", script)
            # 定义 1 处 + 失败分支调用（ipv6 两处 + 主失败一处）
            self.assertGreaterEqual(
                script.count("_dd_rollback_to_original"),
                4 if enable_ipv6 else 2)

    def test_rollback_locates_original_entry(self):
        # 安装项追加（grub2）不后移、前插累积（grub1 重试）后移多位：
        # 按非安装项顺序定位原入口，不固定 +1。
        import subprocess
        script = build_dd_script("123e4567-e89b-12d3-a456-426614174000")
        i = script.find("_dd_rollback_to_original() {")
        fn = script[i:script.find("\n}\n", i) + 3]
        cases = [
            # (grub.cfg, 原默认, 期望回退默认)
            ("set default=\"0\"\nmenuentry 'Ubuntu' {\n}\n"
             "menuentry 'Install OS' {\n}\n", "0", "0"),
            ("set default=\"0\"\nmenuentry 'Install OS' {\n}\n"
             "menuentry 'Ubuntu' {\n}\n", "0", "1"),
            ("set default=\"0\"\nmenuentry 'Install OS' {\n}\n"
             "menuentry 'Install OS' {\n}\n"
             "menuentry 'Ubuntu' {\n}\n", "0", "2"),
        ]
        for cfg, orig, want in cases:
            with tempfile.TemporaryDirectory() as d:
                f = os.path.join(d, "grub.cfg")
                with open(f, "w", encoding="utf-8") as fh:
                    fh.write(cfg)
                run = (fn + f"\nDD_ORIG_DEFAULT={orig}\n"
                       f"DD_GRUB_CFGS={f}\n"
                       "_dd_log() { :; }\n_dd_rollback_to_original\n"
                       f"cat {f}\n")
                out = subprocess.run(["bash", "-c", run],
                                     capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn(f'set default="{want}"', out.stdout)


class TestProtectedFailClosed(unittest.TestCase):
    def test_unconfigured_vs_none_sentinel(self):
        with mock.patch.object(dd_init, "PROTECTED_DD_PUBLIC_IPS",
                               frozenset()), \
                mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(protected_dd_configured())
        with mock.patch.object(dd_init, "PROTECTED_DD_PUBLIC_IPS",
                               frozenset()), \
                mock.patch.dict(os.environ,
                                {"MBOT_PROTECTED_DD_IPS": "none"}):
            self.assertTrue(protected_dd_configured())
            self.assertFalse(
                dd_init.is_protected_dd_target("203.0.113.9"))




class TestDdInitGuardDeductionAndCancel(unittest.TestCase):
    def test_guard_recommented_not_user_key_in_run_dd_init(self):
        events = []
        added = []

        def fake_add(_ip, _pw, keys, **_kw):
            added.append(list(keys))
            return len(keys), len(keys), None

        with mock.patch.object(dd_init, "wait_for_dd", return_value=True), \
                mock.patch.object(dd_init, "verify_password_login",
                                  return_value=(True, "ok")), \
                mock.patch.object(dd_init, "add_ssh_keys",
                                  side_effect=fake_add), \
                mock.patch.object(
                    dd_init, "disable_password_login_on_host") as disable:
            result = dd_init.run_dd_init(
                "203.0.113.9", "pw", None, instance_name="t",
                ssh_keys=[GUARD, GUARD_RECOMMENTED],
                user_ssh_keys=[GUARD_RECOMMENTED],
                guard_ssh_keys=[GUARD],
                on_event=lambda t, m: events.append(t))
        self.assertTrue(result)
        # user 列表扣除后为空，只补 guard 一把（身份去重）
        self.assertEqual(added, [[GUARD]])
        disable.assert_not_called()
        self.assertIn("password_login_disable_skipped", events)

    def test_cancel_emits_dd_cancelled_not_timeout(self):
        import threading
        stop = threading.Event()
        stop.set()
        events = []
        with mock.patch.object(dd_init, "wait_for_dd", return_value=False):
            result = dd_init.run_dd_init(
                "203.0.113.9", "pw", None, instance_name="t",
                stop_event=stop,
                on_event=lambda t, m: events.append(t))
        self.assertFalse(result)
        self.assertIn("dd_cancelled", events)
        self.assertNotIn("dd_timeout", events)


class TestCodeRabbitRound1(unittest.TestCase):
    """CodeRabbit PR#7 审查修复回归。"""

    def test_fallback_port_used_for_init_steps(self):
        # 目标端口 2222 未通、回落默认端口连通：补钥/验证走实际端口。
        ports = []
        events = []

        def fake_wait(_ip, _pw, **kw):
            kw["ready_port_out"][:] = [dd_init.DD_SSH_PORT]
            return True

        def fake_add(_ip, _pw, keys, **kw):
            ports.append(kw.get("port"))
            return len(keys), len(keys), None

        def fake_verify(_ip, _pw, **kw):
            ports.append(kw.get("port"))
            return True, "ok"

        with mock.patch.object(dd_init, "wait_for_dd",
                               side_effect=fake_wait), \
                mock.patch.object(dd_init, "verify_password_login",
                                  side_effect=fake_verify), \
                mock.patch.object(dd_init, "add_ssh_keys",
                                  side_effect=fake_add):
            result = dd_init.run_dd_init(
                "203.0.113.9", "pw", None, instance_name="t", port=2222,
                user_ssh_keys=[ED],
                disable_password_login=False,
                on_event=lambda ty, m: events.append((ty, m)))
        self.assertTrue(result)
        self.assertEqual(ports, [dd_init.DD_SSH_PORT] * 2)
        self.assertTrue(any("实际端口" in m for _ty, m in events))

    def test_add_ssh_keys_marker_is_full_identity(self):
        # 不同 nistp256 公钥前缀相同，去重 marker 必须是完整身份。
        cmds = []
        client = mock.MagicMock()
        with mock.patch.object(dd_init, "_ssh_connect",
                               return_value=client), \
                mock.patch.object(
                    dd_init, "_run_ssh_command",
                    side_effect=lambda c, cmd, timeout=30: (
                        cmds.append(cmd) or ("ADDED\n", ""))):
            added, present, err = dd_init.add_ssh_keys(
                "203.0.113.9", "pw", [ECDSA])
        self.assertEqual((added, present, err), (1, 1, None))
        identity = " ".join(ECDSA.split()[:2])
        self.assertIn(f"grep -Fq '{identity} '", cmds[0])
        self.assertIn(f"grep -Fxq '{identity}'", cmds[0])

    def test_cancel_after_unconfirmed_trigger_wording(self):
        # 启动可能已执行但确认失败后取消：不得声称未下发。
        import threading
        stop = threading.Event()
        stop.set()
        events = []
        with mock.patch.object(
                dd_init, "trigger_dd_via_ssh",
                return_value=(False, "DD 触发失败：确认 DD 是否启动失败：x")), \
                mock.patch.object(dd_init, "ensure_dd_enabled"):
            thread = dd_init.start_dd_trigger_and_init(
                "203.0.113.9", "pw", None, instance_name="t",
                stop_event=stop,
                on_event=lambda ty, m: events.append((ty, m)))
            thread.join(timeout=5)
        msgs = [m for ty, m in events if ty == "dd_cancelled"]
        self.assertEqual(len(msgs), 1)
        self.assertIn("可能", msgs[0])
        self.assertNotIn("未向实例下发", msgs[0])
    def test_fallback_22_keeps_new_host_key_and_emits_ready_port(self):
        # 回落到 22 时 22 上是新系统指纹，绝不能清；实际端口发事件。
        events = []

        def fake_wait(_ip, _pw, **kw):
            kw["ready_port_out"][:] = [22]
            return True

        with mock.patch.object(dd_init, "wait_for_dd",
                               side_effect=fake_wait), \
                mock.patch.object(dd_init, "verify_password_login",
                                  return_value=(True, "ok")), \
                mock.patch.object(dd_init, "_drop_host_key") as drop:
            result = dd_init.run_dd_init(
                "203.0.113.9", "pw", None, instance_name="t", port=2222,
                disable_password_login=False,
                on_event=lambda ty, m: events.append((ty, m)))
        self.assertTrue(result)
        drop.assert_not_called()
        self.assertIn(("dd_ready_port", "22"), events)

    def test_guard_snapshot_from_payload(self):
        from web.tasks import _guard_keys_from_payload
        # dd_keys 快照含旧 guard，派发只取快照里那一代。
        self.assertEqual(
            _guard_keys_from_payload([GUARD, ED], [ED]), [GUARD])
        self.assertEqual(_guard_keys_from_payload([ED], [ED]), [])

    def test_batch_dd_actual_port_bound_per_instance(self):
        # 批量 DD 闭包晚绑定：_actual_port 必须默认参数绑定本轮字典，
        # 否则 A/B 交错事件会串用实际端口同步防火墙。
        src = pathlib.Path(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "tgbot", "handlers_extra.py").read_text(encoding="utf-8")
        self.assertIn("_actual_port=_actual_port", src)



if __name__ == "__main__":
    unittest.main()
