import unittest
from tgbot.bind_domain import (safe_unbind, validate_subdomain,
                              domains_for_public_ip,
                              clear_domain_lookup_cache)

class FakeClient:
    def __init__(self, records):
        self.records = records; self.deleted = []
    def get_zone(self, zone_id):
        return {"id": zone_id, "name": "example.com"}
    def list_dns_records(self, zone_id, type=None, name=None):
        return list(self.records)
    def list_zones(self):
        return [{"id": "z1", "name": "example.com"}]
    def delete_dns_record(self, zone_id, record_id):
        self.deleted.append((zone_id, record_id))

REC = {"id": "r1", "type": "A", "name": "app.example.com",
       "content": "1.2.3.4"}

class SafeUnbindTest(unittest.TestCase):
    def test_ok(self):
        c = FakeClient([dict(REC)])
        safe_unbind(c, "z1", "r1", "app.example.com", "1.2.3.4")
        self.assertEqual(c.deleted, [("z1", "r1")])
    def test_name_mismatch_not_deleted(self):
        c = FakeClient([dict(REC)])
        with self.assertRaises(ValueError):
            safe_unbind(c, "z1", "r1", "other.example.com", "1.2.3.4")
        self.assertEqual(c.deleted, [])
    def test_content_cas_mismatch_not_deleted(self):
        c = FakeClient([dict(REC)])
        with self.assertRaises(ValueError):
            safe_unbind(c, "z1", "r1", "app.example.com", "5.6.7.8")
        self.assertEqual(c.deleted, [])
    def test_non_a_not_deleted(self):
        c = FakeClient([dict(REC, type="TXT")])
        with self.assertRaises(ValueError):
            safe_unbind(c, "z1", "r1", "app.example.com", "1.2.3.4")
        self.assertEqual(c.deleted, [])
    def test_missing_type_not_deleted(self):
        r = dict(REC); del r["type"]
        c = FakeClient([r])
        with self.assertRaises(ValueError):
            safe_unbind(c, "z1", "r1", "app.example.com", "1.2.3.4")
        self.assertEqual(c.deleted, [])

class ValidateSubdomainTest(unittest.TestCase):
    def test_strict_labels(self):
        for bad in ["_dmarc", "-app", "app-", "a..b", "a_b", "a" * 64,
                    "app.example-.com", ""]:
            self.assertFalse(validate_subdomain(bad)[0], bad)
        for good in ["@", "app", "a-b.c1", "www"]:
            self.assertTrue(validate_subdomain(good)[0], good)

class CacheProfileTest(unittest.TestCase):
    def test_profile_isolated_and_clear(self):
        clear_domain_lookup_cache()
        c = FakeClient([dict(REC)])
        self.assertEqual(
            domains_for_public_ip("1.2.3.4", client=c, profile="A"),
            ("ok", ["app.example.com"]))
        c.records = []
        # 同 profile 命中缓存；不同 profile 不串
        self.assertEqual(
            domains_for_public_ip("1.2.3.4", client=c, profile="A")[1],
            ["app.example.com"])
        self.assertEqual(
            domains_for_public_ip("1.2.3.4", client=c, profile="B")[1],
            [])
        clear_domain_lookup_cache()
        self.assertEqual(
            domains_for_public_ip("1.2.3.4", client=c, profile="A")[1],
            [])

if __name__ == "__main__":
    unittest.main()
