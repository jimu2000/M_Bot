"""v3.69：发件域名自动下拉已绑定域名（CF ∪ 收信域 ∪ OCI）。"""
import pathlib
import unittest
from unittest.mock import patch

from web.routes import email as email_routes

ROOT = pathlib.Path(__file__).resolve().parent.parent


class MergeBoundDomainsTest(unittest.TestCase):
    def test_merge_dedupe_sources_sort(self):
        out = email_routes.merge_bound_domains(
            ["Example.com", "cf-only.example.org", "bad_domain!"],
            ["example.com", "mail.example.net"],
            ["example.com", "oci.example.com"])
        self.assertEqual([d["name"] for d in out],
                         ["cf-only.example.org", "example.com",
                          "mail.example.net", "oci.example.com"])
        ex = [d for d in out if d["name"] == "example.com"][0]
        self.assertEqual(ex["sources"], ["cloudflare", "mailbox", "oci"])

    def test_empty_sources(self):
        self.assertEqual(email_routes.merge_bound_domains([], [], []), [])
        self.assertEqual(
            email_routes.merge_bound_domains(None, [None, ""], None), [])

    def test_route_degrades_per_source(self):
        with patch.object(email_routes, "_cf_zone_domains",
                          return_value=["a.example.com"]), \
             patch.object(email_routes, "_mailbox_domains",
                          return_value=["b.example.com"]), \
             patch.object(email_routes, "resolve_profile",
                          side_effect=RuntimeError("oci down")):
            out = email_routes.list_bound_domains(username="admin")
        self.assertTrue(out["ok"])
        self.assertEqual(out["results"],
                         ["a.example.com", "b.example.com"])


class FrontendDropdownTest(unittest.TestCase):
    def test_template_selects_and_nav_rename(self):
        html = (ROOT / "web/templates/email.html").read_text()
        self.assertIn('<select id="wizard-domain"', html)
        self.assertIn('<select id="domain-name"', html)
        self.assertIn('id="wizard-domain-custom"', html)
        base = (ROOT / "web/templates/base.html").read_text()
        self.assertIn("OCI 发信", base)
        js = (ROOT / "web/static/js/email.js").read_text()
        self.assertIn("/api/email/bound-domains", js)
        self.assertIn("renderBoundDomains", js)


if __name__ == "__main__":
    unittest.main()
