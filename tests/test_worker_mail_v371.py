"""v3.71：收信邮箱改名 Worker邮件、接码平台整体删除（卡+侧边栏外链）、
未配置 Worker 时一键部署 + GitHub 教程引导。"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class WorkerMailRenameTest(unittest.TestCase):
    def test_menu_and_title_renamed(self):
        base = read("web/templates/base.html")
        self.assertIn("Worker邮件", base)
        page = read("web/templates/mailbox.html")
        self.assertIn("Worker邮件", page)
        i18n = read("web/static/js/i18n.js")
        self.assertIn('"nav.mailbox": { zh: "Worker邮件"', i18n)
        self.assertIn('"mailbox.title": { zh: "Worker邮件"', i18n)
        self.assertIn('"53. Worker邮件"', read("tgbot/keyboards.py"))

    def test_sms_platform_removed_entirely(self):
        page = read("web/templates/mailbox.html")
        self.assertNotIn("接码平台", page)
        self.assertNotIn("textverified", page.lower())
        base = read("web/templates/base.html")
        self.assertNotIn("接码", base)
        self.assertNotIn("textverified", base.lower())
        self.assertNotIn("smspool", base.lower())
        i18n = read("web/static/js/i18n.js")
        self.assertNotIn("nav.smspool", i18n)
        self.assertNotIn("nav.textverified", i18n)

    def test_setup_guide_when_unconfigured(self):
        page = read("web/templates/mailbox.html")
        self.assertIn('id="mailbox-setup-guide"', page)
        self.assertIn(
            "https://deploy.workers.cloudflare.com/?url="
            "https://github.com/jimu2000/mail", page)
        self.assertIn("https://github.com/jimu2000/mail", page)
        js = read("web/static/js/mailbox.js")
        self.assertIn("mailbox-setup-guide", js)
        self.assertIn("guide.hidden = !!configData.configured", js)
        i18n = read("web/static/js/i18n.js")
        for key in ("mailbox.setup_title", "mailbox.setup_deploy",
                    "mailbox.setup_tutorial"):
            self.assertIn(key, i18n)


if __name__ == "__main__":
    unittest.main()
