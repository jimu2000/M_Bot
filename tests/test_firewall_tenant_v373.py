#!/usr/bin/env python3
"""v3.73 防火墙页重排：账号|区域|云|本机一行，云自动整个租户。"""
import pathlib
import unittest

from oci.firewall import list_firewall_for_tenant, preview_allow_target

ROOT = pathlib.Path(__file__).resolve().parents[1]


class FakeCli:
    region = "us-sanjose-1"

    def run(self, args):
        key = " ".join(args[:3])
        if key == "network vcn list":
            return {"data": [
                {"id": "vcn1", "display-name": "vcn-a",
                 "lifecycle-state": "AVAILABLE"},
                {"id": "vcn2", "display-name": "vcn-b",
                 "lifecycle-state": "TERMINATED"}]}
        if key == "network security-list list":
            assert "--vcn-id" in args
            return {"data": [{
                "id": "sl1", "display-name": "Default",
                "lifecycle-state": "AVAILABLE",
                "ingress-security-rules": [{
                    "protocol": "6", "source": "0.0.0.0/0",
                    "tcp-options": {"destination-port-range":
                                    {"min": 22, "max": 22}}}]}]}
        if key == "network nsg list":
            return {"data": [{"id": "nsg1", "display-name": "nsg-a",
                              "vcn-id": "vcn1",
                              "lifecycle-state": "AVAILABLE"}]}
        if key == "network nsg rules":
            return {"data": [{
                "id": "r1", "direction": "INGRESS", "protocol": "6",
                "source": "0.0.0.0/0",
                "tcp-options": {"destination-port-range":
                                {"min": 443, "max": 443}}}]}
        if key == "network security-list get":
            return {"data": {"ingress-security-rules": []}}
        raise AssertionError(args)


class TenantFirewallTest(unittest.TestCase):
    def test_tenant_lists_all_without_instance(self):
        data = list_firewall_for_tenant(FakeCli(), compartment_id="comp1")
        self.assertEqual(data["scope"], "tenant")
        self.assertEqual(data["vcns"], 1)
        self.assertEqual(len(data["security_lists"]), 1)
        self.assertEqual(data["security_lists"][0]["vcn_name"], "vcn-a")
        self.assertEqual(len(data["nsgs"]), 1)
        self.assertEqual(
            data["nsgs"][0]["ingress_rules"][0]["port_min"], 443)

    def test_tenant_requires_compartment(self):
        with self.assertRaises(ValueError):
            list_firewall_for_tenant(FakeCli(), compartment_id=None)

    def test_preview_allow_target_no_instance(self):
        prev = preview_allow_target(
            FakeCli(), target_type="security_list", target_id="sl1",
            port=8080, source="203.0.113.10/32")
        self.assertFalse(prev["already_allowed"])
        self.assertEqual(prev["target_id"], "sl1")

    def test_template_one_row_cloud_before_local(self):
        html = (ROOT / "web/templates/firewall.html").read_text()
        self.assertLess(html.index("profile-select"),
                        html.index("region-select"))
        self.assertLess(html.index("region-select"),
                        html.index("fw-tab-cloud"))
        self.assertLess(html.index("fw-tab-cloud"),
                        html.index("fw-tab-local"))
        self.assertLess(html.index("fw-panel-cloud"),
                        html.index("fw-panel-local"))
        self.assertNotIn("选择实例", html)
        self.assertIn("fw-allow-target", html)
        js = (ROOT / "web/static/js/firewall.js").read_text()
        self.assertIn("/api/firewall/tenant", js)
        self.assertNotIn("fw-instance-select", js)


if __name__ == "__main__":
    unittest.main()
