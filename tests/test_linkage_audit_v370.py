"""v3.70 上下关联全量审计回归：手填域名/账号/实例/子网/镜像改下拉关联，
重复类别改名。静态断言模板/JS 接线，手填只作显式兜底。"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class LinkageAuditV370(unittest.TestCase):
    def test_create_ad_subnet_are_selects(self):
        html = read("web/templates/create.html")
        self.assertIn('<select id="availability-domain"', html)
        self.assertIn('<select id="subnet-id"', html)
        self.assertIn('id="subnet-id-custom"', html)  # 手动兜底
        js = read("web/static/js/create.js")
        self.assertIn("fillLinkedSelect", js)
        self.assertIn("__manual__", js)

    def test_inspect_targets_dropdown(self):
        self.assertIn('<select id="inspect-targets"', read("web/templates/inspect.html"))
        self.assertIn("/api/instances", read("web/static/js/inspect.js"))

    def test_overview_import_instance(self):
        self.assertIn('id="host-instance-import"', read("web/templates/overview.html"))
        self.assertIn("loadImportInstances", read("web/static/js/overview.js"))

    def test_terminal_instances_in_conn_select(self):
        js = read("web/static/js/terminal.js")
        self.assertIn("inst:", js)
        self.assertIn("/api/instances", js)

    def test_mailbox_and_email_datalists(self):
        self.assertIn('list="mailbox-bound-domains"', read("web/templates/mailbox.html"))
        self.assertIn("bound-domains", read("web/static/js/mailbox.js"))
        self.assertIn('list="email-known-senders"', read("web/templates/email.html"))
        self.assertIn("email-known-senders", read("web/static/js/email.js"))

    def test_dns_firewall_instance_ip_datalists(self):
        self.assertIn('list="dns-instance-ips"', read("web/templates/dns.html"))
        self.assertIn("dns-instance-ips", read("web/static/js/dns.js"))
        self.assertIn('list="fw-instance-ips"', read("web/templates/firewall.html"))
        self.assertIn("fw-instance-ips", read("web/static/js/firewall.js"))

    def test_objectstorage_profile_region(self):
        html = read("web/templates/objectstorage.html")
        self.assertIn('id="profile-select"', html)
        self.assertIn('id="region-select"', html)
        js = read("web/static/js/objectstorage.js")
        self.assertIn("fillProfileSelect", js)
        self.assertIn("scoped(", js)
        # 所有桶/对象接口都带账号区域作用域
        self.assertNotIn('MBot.api("/api/objectstorage', js)

    def test_tasks_plan_profile(self):
        self.assertIn('id="plan-profile"', read("web/templates/tasks.html"))
        self.assertIn("plan-profile", read("web/static/js/tasks.js"))

    def test_duplicate_categories_renamed(self):
        i18n = read("web/static/js/i18n.js")
        for label in ["SSH 主机", "抢机任务", "Cloudflare DNS", "域名绑定",
                      "实例安全守护", "流量看门狗", "OCI 发信", "Worker邮件"]:
            self.assertIn(label, i18n)


if __name__ == "__main__":
    unittest.main()
