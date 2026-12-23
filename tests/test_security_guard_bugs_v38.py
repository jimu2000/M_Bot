import pathlib, re, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
DD = (ROOT/"scripts/dd_security.sh").read_text()
GUARD = (ROOT/"scripts/vps_security_guard.sh").read_text()
class T(unittest.TestCase):
    def test_dd(self):
        for needle in ["20auto-upgrades","APT::Periodic::Unattended-Upgrade",
            "ufw default deny incoming","ssh.socket","mbot-disabled Port",
            "Status: active","99-mbot.conf","FAILURES","note_failure"]:
            self.assertIn(needle, DD)
        # install before ssh port change
        self.assertLess(DD.index("apt_install_with_retry; then"), DD.index("set_ssh_port ||"))
        self.assertNotIn("grep -v 'nginx-auto-update'", DD)
    def test_guard(self):
        # no plaintext title/body in outer json
        self.assertNotRegex(GUARD, r'ciphertext.*title|device_key.*\\"title\\"')
        for needle in ["flock","atomic_write","ALERT_FAILED","is_whitelisted_pid",
            "head -50","lport+0 > 32768","start_time=","-type l",
            "删除型变化一律不自动采纳","rkhunter 检查失败","authorized_keys 变化 sha256="]:
            self.assertIn(needle, GUARD)
        # bark success gates mark/sig
        self.assertNotRegex(GUARD, r'bark_enc [^\n]*\n\s+mark_alerted')
        self.assertNotRegex(GUARD, r'bark_enc [^\n]*\n\s+echo "\$sig"')
if __name__ == "__main__":
    unittest.main()
