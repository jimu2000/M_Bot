"""v3.65: dd_security.sh hardening completeness (170 audit)."""
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "dd_security.sh"


class DdSecurityHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = SCRIPT.read_text(encoding="utf-8")

    def test_bash_syntax(self):
        subprocess.run(["bash", "-n", str(SCRIPT)], check=True)

    def test_auto_upgrades_periodic_file(self):
        self.assertIn("/etc/apt/apt.conf.d/20auto-upgrades", self.s)
        self.assertIn('APT::Periodic::Update-Package-Lists', self.s)
        self.assertIn('APT::Periodic::Unattended-Upgrade', self.s)

    def test_crowdsec_installed(self):
        self.assertIn("ensure_crowdsec", self.s)
        self.assertIn('note_failure "crowdsec-install"', self.s)

    def test_password_auth_only_with_pubkey_and_optin(self):
        self.assertIn("MBOT_DISABLE_PASSWORD_AUTH", self.s)
        self.assertIn("authorized_keys", self.s)
        self.assertIn("PasswordAuthentication no", self.s)
        self.assertIn('note_failure "ssh-auth-no-pubkey"', self.s)
        # opt-in gate must precede writing the drop-in
        body = self.s[self.s.index("harden_ssh_auth()"):]
        self.assertLess(body.index('MBOT_DISABLE_PASSWORD_AUTH" != "1"'),
                        body.index("PasswordAuthentication no"))

    def test_mbark_missing_alerts_not_silent(self):
        self.assertIn("MBARK_ALERTS_FILE", self.s)
        self.assertIn('note_failure "mbark-alerts-missing"', self.s)
        self.assertIn("MBARK_PUB_TOKEN=", self.s)


if __name__ == "__main__":
    unittest.main()
