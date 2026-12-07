#!/usr/bin/env python3
"""机器人开机表单 SSH 公钥三种方式的单元测试（纯逻辑，不碰 Telegram / OCI）。

覆盖：
  - new_form 默认不用公钥（ssh_key "none"，ssh_public_key None）；
    一键开机 default_amd_form 同样继承该默认值；
  - set_ssh_public_key：合法 ed25519/rsa 通过，垃圾/私钥/多行/空拒绝；
  - validate_form：paste/generate 缺公钥或公钥非法时报错；
  - build_preset：paste/generate 带 ssh_public_key 且不带 ssh_keys_file，
    use 只带 ssh_keys_file，none 两者都不带；
  - form_from_preset 还原（含 ssh_public_key 的预设 -> paste）；
  - fmt_form_text / fmt_boot_form_summary 只显示公钥类型与末 4 位，
    绝不泄露整行公钥；
  - 键盘 key 行有 paste/generate/use/none 四个回调；
  - toggle_option：paste/generate 不改状态不报错，切到 use/none 时
    清掉已设置的公钥内容；
  - tgbot.ssh_keygen.generate_keypair 能生成一对 ed25519 密钥，
    公钥可过严格校验。
"""

import shutil
import unittest
from unittest.mock import patch

from tgbot import boot_form as bf
from tgbot import ssh_keygen

# 测试用真公钥（用 ssh-keygen 现生成的公钥，只含公开部分，可安全进仓库）。
ED25519_KEY = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHune3T/R7MCZVG+Rs1Tr"
               "aAFnLxpWXZ1E4StrGuas4qw test@mbot")
RSA_KEY = ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCw+5CS/urFF9OTWYQPdUm"
           "TUQgkACuqRwgcyqmuTGiEVv+l+8uC9Hrn7jwkzJhTF6Jxqe6zV14PBkdDgC"
           "oeCXlhD1DkGDop52dZI7o+aKKS7Z1b79oEx7vJohiVWzDJxhn05TdlhVkn8"
           "/yLdIFLpVnjtW4fEUCcqNO/EsJLfedPZkMgB1KbfvAQiHMfvjtjiq4tDOr"
           "vhFDsi91H9QO67xi+EDcguyu5snUIwSNJEh5yVGPCqpIBOpvN1vxNQRFYf"
           "2vxTJ1THoWeS9gy92gMxqT92e21p4EdUoiFQV6GOkwOjbuZ2rzfePyN1Hl"
           "u7TlbSVi28YVcMia30JfkVpNYQBKR test@mbot")
FAKE_DEPLOY = {
    "availability_domain": "wgwP:AP-SINGAPORE-1-AD-1",
    "subnet_id": "ocid1.subnet.oc1.ap-singapore-1.ssssss",
    "ssh_keys_file": "/opt/rbot-clone/web/data/ssh_keys.pub",
    "image_aarch64": "ocid1.image.oc1.ap-singapore-1.aaa111",
    "image_x86_64": "ocid1.image.oc1.ap-singapore-1.xxx222",
    "ol_aarch64": "ocid1.image.oc1.ap-singapore-1.ol111",
    "ol_x86_64": "ocid1.image.oc1.ap-singapore-1.ol222",
}


def _filled_form(**overrides):
    """一个填完整的 A1 表单（默认可直接确认），overrides 可改个别字段。"""
    form = bf.new_form()
    form.update({
        "cpu": "arm",
        "os": "ubuntu",
        "ocpus": 1,
        "memory_gb": 6,
        "disk_gb": None,
        "count": 1,
        "delays": [5, 20],
        "root_login": True,
        "public_ip": True,
        "ipv6": False,
        "script": None,
    })
    form.update(overrides)
    return form


def _patched_images(test_case):
    test_case.addCleanup(patch.stopall)
    patch("tgbot.boot_form.IMAGE_IDS", {
        "aarch64": FAKE_DEPLOY["image_aarch64"],
        "x86_64": FAKE_DEPLOY["image_x86_64"]}).start()
    patch("tgbot.boot_form.OL_IMAGE_IDS", {
        "aarch64": FAKE_DEPLOY["ol_aarch64"],
        "x86_64": FAKE_DEPLOY["ol_x86_64"]}).start()


def _key_callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


class TestNewFormDefaults(unittest.TestCase):
    def test_default_is_no_key(self):
        # 默认不用公钥：三种填法全是可选的，留空即不用公钥、走 root 密码登录。
        form = bf.new_form()
        self.assertEqual(form["ssh_key"], "none")
        self.assertIsNone(form["ssh_public_key"])

    def test_user_form_default_is_no_key(self):
        self.assertEqual(bf.new_user_form()["ssh_key"], "none")

    def test_oneclick_inherits_no_key_default(self):
        # 一键开机（bf:oneclick:amd）不强制指定 ssh_key，走
        # default_amd_form -> new_form 的默认值，即不用公钥。
        form = bf.default_amd_form()
        self.assertEqual(form["ssh_key"], "none")
        self.assertIsNone(form["ssh_public_key"])
        self.assertTrue(form["root_login"])


class TestSetSshPublicKey(unittest.TestCase):
    def test_valid_ed25519(self):
        form = bf.new_form()
        ok, error = bf.set_ssh_public_key(form, ED25519_KEY)
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(form["ssh_key"], "paste")
        self.assertEqual(form["ssh_public_key"], ED25519_KEY)

    def test_valid_rsa(self):
        form = bf.new_form()
        ok, _ = bf.set_ssh_public_key(form, RSA_KEY)
        self.assertTrue(ok)
        self.assertEqual(form["ssh_key"], "paste")

    def test_garbage_rejected(self):
        form = bf.new_form()
        ok, error = bf.set_ssh_public_key(form, "not a key at all")
        self.assertFalse(ok)
        self.assertTrue(error)
        self.assertEqual(form["ssh_key"], "none")
        self.assertIsNone(form["ssh_public_key"])

    def test_private_key_rejected(self):
        form = bf.new_form()
        ok, error = bf.set_ssh_public_key(
            form, "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n"
                  "-----END OPENSSH PRIVATE KEY-----")
        self.assertFalse(ok)
        self.assertIn("私钥", error)
        self.assertEqual(form["ssh_key"], "none")

    def test_multiline_rejected(self):
        form = bf.new_form()
        ok, _ = bf.set_ssh_public_key(
            form, ED25519_KEY + "\n" + ED25519_KEY)
        self.assertFalse(ok)
        self.assertEqual(form["ssh_key"], "none")

    def test_empty_rejected(self):
        form = bf.new_form()
        ok, _ = bf.set_ssh_public_key(form, "   ")
        self.assertFalse(ok)

    def test_trims_surrounding_whitespace(self):
        form = bf.new_form()
        ok, _ = bf.set_ssh_public_key(form, "  " + ED25519_KEY + "\n")
        self.assertTrue(ok)
        self.assertEqual(form["ssh_public_key"], ED25519_KEY)


class TestToggleKeyRow(unittest.TestCase):
    def test_paste_generate_are_actions_not_toggles(self):
        form = bf.new_form()
        changed, notice = bf.toggle_option(form, "key", "paste")
        self.assertFalse(changed)
        self.assertIsNone(notice)
        changed, notice = bf.toggle_option(form, "key", "generate")
        self.assertFalse(changed)
        self.assertIsNone(notice)
        self.assertEqual(form["ssh_key"], "none")

    def test_switching_to_use_or_none_clears_public_key(self):
        form = bf.new_form()
        bf.set_ssh_public_key(form, ED25519_KEY)
        self.assertEqual(form["ssh_key"], "paste")
        changed, _ = bf.toggle_option(form, "key", "use")
        self.assertTrue(changed)
        self.assertEqual(form["ssh_key"], "use")
        self.assertIsNone(form["ssh_public_key"])
        bf.set_ssh_public_key(form, ED25519_KEY)
        changed, _ = bf.toggle_option(form, "key", "none")
        self.assertTrue(changed)
        self.assertEqual(form["ssh_key"], "none")
        self.assertIsNone(form["ssh_public_key"])


class TestValidateFormKey(unittest.TestCase):
    def setUp(self):
        _patched_images(self)

    def test_paste_without_key_errors(self):
        form = _filled_form(ssh_key="paste", ssh_public_key=None)
        errors = bf.validate_form(form, FAKE_DEPLOY)
        self.assertTrue(any("还未设置公钥内容" in e for e in errors))

    def test_generate_without_key_errors(self):
        form = _filled_form(ssh_key="generate", ssh_public_key=None)
        errors = bf.validate_form(form, FAKE_DEPLOY)
        self.assertTrue(any("还未设置公钥内容" in e for e in errors))

    def test_paste_with_invalid_key_errors(self):
        form = _filled_form(ssh_key="paste", ssh_public_key="garbage")
        errors = bf.validate_form(form, FAKE_DEPLOY)
        self.assertTrue(any("公钥" in e for e in errors))

    def test_paste_with_valid_key_passes(self):
        form = _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY)
        self.assertEqual(bf.validate_form(form, FAKE_DEPLOY), [])

    def test_none_without_root_still_errors(self):
        form = _filled_form(ssh_key="none", root_login=False)
        errors = bf.validate_form(form, FAKE_DEPLOY)
        self.assertTrue(any("root" in e for e in errors))


class TestBuildPresetKey(unittest.TestCase):
    def setUp(self):
        _patched_images(self)

    def test_paste_carries_content_not_file(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY),
            FAKE_DEPLOY)
        self.assertEqual(preset["ssh_public_key"], ED25519_KEY)
        self.assertIsNone(preset["ssh_keys_file"])

    def test_generate_carries_content_not_file(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="generate", ssh_public_key=ED25519_KEY),
            FAKE_DEPLOY)
        self.assertEqual(preset["ssh_public_key"], ED25519_KEY)
        self.assertIsNone(preset["ssh_keys_file"])

    def test_use_carries_file_not_content(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="use", ssh_public_key=None), FAKE_DEPLOY)
        self.assertEqual(preset["ssh_keys_file"],
                         FAKE_DEPLOY["ssh_keys_file"])
        self.assertIsNone(preset["ssh_public_key"])

    def test_none_carries_neither(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="none", ssh_public_key=None), FAKE_DEPLOY)
        self.assertIsNone(preset["ssh_keys_file"])
        self.assertIsNone(preset["ssh_public_key"])


class TestFormFromPresetKey(unittest.TestCase):
    def setUp(self):
        _patched_images(self)

    def test_preset_with_content_restores_paste(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY),
            FAKE_DEPLOY)
        back = bf.form_from_preset(preset)
        self.assertEqual(back["ssh_key"], "paste")
        self.assertEqual(back["ssh_public_key"], ED25519_KEY)
        rebuilt = bf.build_preset(back, FAKE_DEPLOY)
        self.assertEqual(rebuilt["ssh_public_key"], ED25519_KEY)

    def test_generated_key_restores_as_set(self):
        # generate 生成的也要能还原：预设里 ssh_public_key 有值即视为已设置。
        preset = bf.build_preset(
            _filled_form(ssh_key="generate", ssh_public_key=ED25519_KEY),
            FAKE_DEPLOY)
        back = bf.form_from_preset(preset)
        self.assertEqual(back["ssh_key"], "paste")
        self.assertEqual(back["ssh_public_key"], ED25519_KEY)

    def test_preset_with_file_restores_use(self):
        preset = bf.build_preset(_filled_form(ssh_key="use"), FAKE_DEPLOY)
        back = bf.form_from_preset(preset)
        self.assertEqual(back["ssh_key"], "use")
        self.assertIsNone(back["ssh_public_key"])

    def test_preset_without_key_info_restores_none(self):
        preset = bf.build_preset(_filled_form(ssh_key="none"), FAKE_DEPLOY)
        back = bf.form_from_preset(preset)
        self.assertEqual(back["ssh_key"], "none")
        self.assertIsNone(back["ssh_public_key"])
        # 旧预设（既无 ssh_public_key 也无 ssh_keys_file）同样默认 none。
        back = bf.form_from_preset({"shape": "VM.Standard.A1.Flex",
                                    "ocpus": 1, "memory_gb": 6,
                                    "image_id": FAKE_DEPLOY["image_aarch64"],
                                    "root_login": True})
        self.assertEqual(back["ssh_key"], "none")


class TestKeyDisplayNoLeak(unittest.TestCase):
    def setUp(self):
        _patched_images(self)

    def test_form_text_hides_full_key(self):
        form = _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY)
        text = bf.fmt_form_text(form)
        self.assertNotIn(ED25519_KEY, text)
        self.assertNotIn(ED25519_KEY.split()[1], text)
        self.assertIn("已设置（ssh-ed25519", text)
        self.assertIn("…s4qw", text)

    def test_summary_hides_full_key(self):
        preset = bf.build_preset(
            _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY),
            FAKE_DEPLOY)
        text = bf.fmt_boot_form_summary(preset, True, "可以创建")
        self.assertNotIn(ED25519_KEY, text)
        self.assertNotIn(ED25519_KEY.split()[1], text)
        self.assertIn("已设置（ssh-ed25519", text)

    def test_summary_use_and_none(self):
        preset = bf.build_preset(_filled_form(ssh_key="use"), FAKE_DEPLOY)
        self.assertIn("使用机器人公钥",
                      bf.fmt_boot_form_summary(preset, True, "可以创建"))
        preset = bf.build_preset(_filled_form(ssh_key="none"), FAKE_DEPLOY)
        self.assertIn("不用公钥",
                      bf.fmt_boot_form_summary(preset, True, "可以创建"))

    def test_keyboard_has_four_key_options(self):
        form = bf.new_form()
        callbacks = _key_callbacks(bf.boot_form_keyboard(form))
        for cb in ("bf:key:paste", "bf:key:generate", "bf:key:use",
                   "bf:key:none"):
            self.assertIn(cb, callbacks)
        texts = [b.text for row in bf.boot_form_keyboard(form).inline_keyboard
                 for b in row]
        self.assertIn("✅ 不使用", texts)
        form = _filled_form(ssh_key="paste", ssh_public_key=ED25519_KEY)
        texts = [b.text for row in bf.boot_form_keyboard(form).inline_keyboard
                 for b in row]
        self.assertIn("✅ 粘贴公钥", texts)


@unittest.skipIf(shutil.which("ssh-keygen") is None, "系统没有 ssh-keygen")
class TestSshKeygen(unittest.TestCase):
    def test_generate_keypair(self):
        public_key, private_key = ssh_keygen.generate_keypair()
        self.assertTrue(public_key.startswith("ssh-ed25519 "))
        self.assertTrue(private_key.startswith(
            "-----BEGIN OPENSSH PRIVATE KEY-----"))
        ok, error = ssh_keygen.validate_pasted_key(public_key)
        self.assertTrue(ok)
        self.assertIsNone(error)
        # 生成的公钥也能经表单入口写入。
        form = bf.new_form()
        ok, _ = bf.set_ssh_public_key(form, public_key)
        self.assertTrue(ok)
        self.assertEqual(form["ssh_key"], "paste")

    def test_validate_pasted_key(self):
        ok, _ = ssh_keygen.validate_pasted_key(ED25519_KEY)
        self.assertTrue(ok)
        ok, error = ssh_keygen.validate_pasted_key("garbage")
        self.assertFalse(ok)
        self.assertTrue(error)


if __name__ == "__main__":
    unittest.main()
