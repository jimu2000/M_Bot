#!/usr/bin/env python3
"""换 IP 后绑定域名 A 记录自动同步（mock，不碰真实 CF/OCI）。"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tgbot import bind_domain as bd

OLD = "203.0.113.10"
NEW = "203.0.113.20"


class FakeCF:
    def __init__(self, fail_names=()):
        self.zones = [{"id": "z1", "name": "example.com"},
                      {"id": "z2", "name": "example.org"}]
        self.records = {
            "z1": [{"id": "r1", "type": "A", "name": "app.example.com",
                    "content": OLD, "proxied": True, "ttl": 1},
                   {"id": "r2", "type": "A", "name": "other.example.com",
                    "content": "198.51.100.5", "proxied": False,
                    "ttl": 300}],
            "z2": [{"id": "r3", "type": "A", "name": "example.org",
                    "content": OLD, "proxied": False, "ttl": 120}],
        }
        self.fail_names = set(fail_names)
        self.updated = []

    def list_zones(self):
        return self.zones

    def list_dns_records(self, zone_id, type=None, name=None):
        return list(self.records.get(zone_id, []))

    def update_dns_record(self, zone_id, record_id, type, name, content,
                          proxied=False, ttl=1):
        if name in self.fail_names:
            raise bd.CloudflareError("mock update failure")
        self.updated.append((zone_id, record_id, name, content,
                             proxied, ttl))
        for rec in self.records[zone_id]:
            if rec["id"] == record_id:
                rec["content"] = content
        return {"id": record_id, "name": name, "content": content}


class SyncTest(unittest.TestCase):
    def test_updates_all_old_ip_records_preserving_proxied_ttl(self):
        cf = FakeCF()
        res = bd.sync_a_records_to_new_ip(OLD, NEW, client=cf)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(sorted(res["updated"]),
                         ["app.example.com", "example.org"])
        by_name = {u[2]: u for u in cf.updated}
        self.assertTrue(by_name["app.example.com"][4])   # 橙云保留
        self.assertEqual(by_name["example.org"][5], 120)  # TTL 保留
        self.assertNotIn("other.example.com", by_name)

    def test_partial_failure_reported_and_retryable(self):
        cf = FakeCF(fail_names={"app.example.com"})
        res = bd.sync_a_records_to_new_ip(OLD, NEW, client=cf)
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["failed"][0]["name"], "app.example.com")
        cf.fail_names.clear()
        res2 = bd.sync_a_records_to_new_ip(OLD, NEW, client=cf)
        self.assertEqual(res2["status"], "ok")
        self.assertEqual(res2["updated"], ["app.example.com"])

    def test_no_records_and_unchanged(self):
        cf = FakeCF()
        res = bd.sync_a_records_to_new_ip("198.51.100.99", NEW, client=cf)
        self.assertEqual(res["status"], "no_records")
        res = bd.sync_a_records_to_new_ip(OLD, OLD, client=cf)
        self.assertEqual(res["status"], "unchanged")

    def test_not_configured_explicit(self):
        err = bd.CloudflareError("no creds", kind="config")
        with patch.object(bd, "_get_cf_client", side_effect=err):
            res = bd.sync_a_records_to_new_ip(OLD, NEW)
        self.assertEqual(res["status"], "not_configured")
        self.assertEqual(res["failed"], [])

    def test_bind_overwrite_preserves_proxied(self):
        cf = FakeCF()
        action, _ = bd.bind_a_record(cf, "z1", "app.example.com", NEW,
                                     overwrite=True)
        self.assertEqual(action, "updated")
        self.assertTrue(cf.updated[0][4])


if __name__ == "__main__":
    unittest.main()


class CardOsConsistencyTest(unittest.TestCase):
    def test_norm_keeps_os_version(self):
        js = open(os.path.join(os.path.dirname(__file__), "..",
                               "web/static/js/instances.js"),
                  encoding="utf-8").read()
        self.assertIn("osVersion: inst.osVersion", js)
        self.assertIn("card.osVersion = res.os_version", js)

    def test_list_background_refreshes_os_too(self):
        src = open(os.path.join(os.path.dirname(__file__), "..",
                                "web/routes/instances.py"),
                   encoding="utf-8").read()
        self.assertIn("need_os", src)
        self.assertIn("get_os_version(ocid, host, run_remote_command)",
                      src)
