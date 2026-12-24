"""Regression: CrowdSec install in hardening + watchdog status labels."""
import pathlib
import unittest

from tgbot.watchdog_auto import status_labels

ROOT = pathlib.Path(__file__).resolve().parent.parent


class CrowdSecHardeningTest(unittest.TestCase):
    def test_dd_security_installs_crowdsec(self):
        s = (ROOT / "scripts/dd_security.sh").read_text()
        self.assertIn("ensure_crowdsec", s)
        self.assertIn("install.crowdsec.net", s)
        self.assertIn("crowdsec-firewall-bouncer", s)
        self.assertIn('note_failure "crowdsec-install"', s)

    def test_dd_security_failed_marker_trap(self):
        s = (ROOT / "scripts/dd_security.sh").read_text()
        self.assertIn("trap _dd_security_exit_trap EXIT", s)
        self.assertIn("ufw status numbered", s)
        # UFW cleanup pipeline must not kill script when nothing to delete
        self.assertIn("} || true", s)

    def test_guard_alerts_when_crowdsec_missing(self):
        s = (ROOT / "scripts/vps_security_guard.sh").read_text()
        self.assertIn("check_crowdsec", s)
        self.assertIn("CrowdSec 未安装", s)


class WatchdogLabelTest(unittest.TestCase):
    def test_no_record_explains_reason(self):
        labels = status_labels(None)
        self.assertIn("无自动安装记录", labels["label_zh"])
        self.assertIn("no auto-install record", labels["label_en"])

    def test_enabled_record_label(self):
        labels = status_labels({"state": "enabled"})
        self.assertEqual(labels["label_zh"], "看门狗：已开启")


if __name__ == "__main__":
    unittest.main()
