#!/usr/bin/env python3
"""推送前脱敏扫描脚本（scripts/check_desensitize.sh）测试。

只用编造的测试值（假 OCID/假 IP/假邮箱/假私钥体），绝不写真实凭据。
"""

import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_desensitize.sh")

# 编造的 60 位 OCID 后缀（格式像真 OCID，但值是现编的，非真实）。
# 故意运行时拼接：字面量整串若写进本文件，仓库自扫描会把它当真 OCID 拦住。
_OCID_SUFFIX = "abcdefghij1234567890" * 3
FAKE_REAL_OCID = "ocid1.user.oc1.." + _OCID_SUFFIX
FAKE_IP = "45.67.89." + "10"
FAKE_EMAIL = "alice@" + "somewhere-mail.org"
FAKE_KEY_BODY = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5ejAxMjM0NTY3ODkrLw=="


def _run_scan(path):
    return subprocess.run(
        ["bash", SCRIPT, path], capture_output=True, text=True, timeout=60)


class TestDesensitizeScan(unittest.TestCase):

    def _write(self, tmp, name, content):
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def test_real_ocid_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md", f"user={FAKE_REAL_OCID}\n")
            r = _run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("OCID", r.stdout)

    def test_real_ip_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md", f"server: {FAKE_IP}\n")
            r = _run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("IPv4", r.stdout)

    def test_real_email_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md", f"contact {FAKE_EMAIL}\n")
            r = _run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("邮箱", r.stdout)

    def test_real_private_key_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = "\n".join([FAKE_KEY_BODY[:64], FAKE_KEY_BODY[:64]])
            self._write(tmp, "a.txt",
                        f"-----BEGIN PRIVATE KEY-----\n{body}\n"
                        "-----END PRIVATE KEY-----\n")
            r = _run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("私钥头", r.stdout)

    def test_credential_filename_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "id_ed25519.pem", "not a real key\n")
            r = _run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("凭据文件", r.stdout)

    def test_placeholders_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md",
                        "server: 203.0.113.10\n"
                        "user=ocid1.user.oc1..xxxxxxxx\n"
                        "mail: user@example.com\n"
                        "key: aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99\n"
                        "demo: ocid1.instance.oc1..demoinstance0001\n"
                        "test ip: 203.0.113.4\n")
            r = _run_scan(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_fake_pem_fixture_passes(self):
        # 测试夹具 FAKE_PEM：只有头 + 一行短 base64，不算真私钥。
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "t.py",
                        'FAKE_PEM = ("-----BEGIN PRIVATE KEY-----\\n"\n'
                        '            "ZmFrZS1rZXktY29udGVudA==\\n"\n'
                        '            "-----END PRIVATE KEY-----\\n")\n')
            r = _run_scan(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_repo_tree_passes(self):
        # 本地仓库树本身必须通过扫描（docs 已脱敏）。
        r = _run_scan(ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
