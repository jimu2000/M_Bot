#!/usr/bin/env python3
"""换 IP 撞段（按目标网段重试）与 Oracle 公网 IP 段自动读取的测试。

运行：python3 -m unittest tests.test_change_ip_prefix -v

覆盖：
  - ip_matches_prefix：CIDR、1–4 段点分前缀、末尾点、非法、空/None；
  - change_public_ip 重试循环：第 2 次命中即停、耗尽返回最后 IP、
    无前缀只换一次、每轮只留一个保留 IP、双作用域删旧 IP、
    max_retries / prefix 校验；
  - ChangeIpBody 校验与换 IP 端点（400 / 参数转发 / dict 与字符串
    返回值兼容）；
  - tgbot/gfw.py 的 changer 返回值兼容（dict 与字符串）；
  - oci/public_ip_ranges：解析过滤（只要 OCI、OSN/OBJECT_STORAGE
    排除、IPv6 跳过、区域过滤、未知区域 []、虚构新区 xx-test-1）、
    缓存行为（新鲜缓存不拉取、过期重拉、拉取失败回落过期缓存、
    无缓存+拉取失败 []）；
  - GET /api/ip-ranges 端点按区域返回段列表。

注意：fetch 一律 mock，不真调 Oracle；缓存路径一律用 tmp 目录，
绝不在 staging 树里生成真实缓存文件。全部占位符，不出现真实
OCID / IP（203.0.113.x 为 TEST-NET-3 文档保留地址）。
"""

import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest.mock import ANY, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from pydantic import ValidationError

from oci.network import change_public_ip, ip_matches_prefix
from oci import public_ip_ranges
from tgbot import gfw
from web import config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes.instances import ChangeIpBody

# Placeholders (no real OCID / IP in tests). 占位符（测试里不出现真实 OCID / IP）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"
FAKE_VNIC = "ocid1.vnic.oc1..xxxxxxxx"
FAKE_PRIVATE_IP = "ocid1.privateip.oc1..xxxxxxxx"
FAKE_OLD_IP = "203.0.113.10"
TEST_PASSWORD = "test-admin-password"

# Oracle 清单 fixture（结构与官方 public_ip_ranges.json 一致；区域名
# 只出现在 fixture 数据里，代码与测试里没有任何写死的区域名清单）。
FIXTURE_RANGES = {
    "last_updated_timestamp": "2026-12-01T00:00:00Z",
    "regions": [
        {"region": "ap-singapore-1",
         "cidrs": [
             {"cidr": "129.150.48.0/20", "tags": ["OCI"]},
             {"cidr": "129.150.32.0/20", "tags": ["OCI", "SOME_OTHER"]},
             {"cidr": "140.238.0.0/16", "tags": ["OSN"]},
             {"cidr": "192.0.2.0/24", "tags": ["OBJECT_STORAGE"]},
             {"cidr": "2603:c020:8000::/48", "tags": ["OCI"]},
         ],
         "ipv6_cidrs": [
             {"cidr": "2603:c020::/32", "tags": ["OCI"]},
         ]},
        {"region": "ap-seoul-1",
         "cidrs": [
             {"cidr": "152.67.0.0/16", "tags": ["OCI"]},
         ],
         "ipv6_cidrs": []},
        # 虚构的新区域：证明 Oracle 新开区无需改代码即可识别。
        {"region": "xx-test-1",
         "cidrs": [
             {"cidr": "203.0.113.0/24", "tags": ["OCI"]},
         ],
         "ipv6_cidrs": []},
    ],
}
FIXTURE_RAW = json.dumps(FIXTURE_RANGES).encode("utf-8")


class TestIpMatchesPrefix(unittest.TestCase):
    def test_empty_or_none_matches_everything(self):
        self.assertTrue(ip_matches_prefix("129.150.48.77", None))
        self.assertTrue(ip_matches_prefix("129.150.48.77", ""))
        self.assertTrue(ip_matches_prefix("129.150.48.77", "   "))

    def test_cidr_hit_and_miss(self):
        self.assertTrue(ip_matches_prefix("129.150.48.77",
                                          "129.150.48.0/24"))
        self.assertFalse(ip_matches_prefix("129.150.49.1",
                                           "129.150.48.0/24"))
        self.assertTrue(ip_matches_prefix("10.0.0.5", "10.0.0.0/8"))
        self.assertFalse(ip_matches_prefix("11.0.0.1", "10.0.0.0/8"))

    def test_dotted_prefix_segments(self):
        self.assertTrue(ip_matches_prefix("129.150.48.77", "129"))
        self.assertTrue(ip_matches_prefix("129.150.48.77", "129.150"))
        self.assertTrue(ip_matches_prefix("129.150.48.77", "129.150.48"))
        self.assertTrue(ip_matches_prefix("129.150.48.77", "129.150.48."))
        self.assertTrue(ip_matches_prefix("129.150.48.77", "129.150.48.77"))
        self.assertFalse(ip_matches_prefix("129.151.1.1", "129.150"))
        self.assertFalse(ip_matches_prefix("129.150.48.78",
                                           "129.150.48.77"))

    def test_invalid_prefix_raises(self):
        for bad in ("999.1", "1.2.3.4.5", "129.150.48.0/33", "abc",
                    "129.150.48.0/", "129.150..48", "129.150.48.0/24/25"):
            with self.assertRaises(ValueError, msg=bad):
                ip_matches_prefix("129.150.48.77", bad)
        with self.assertRaises(ValueError):
            ip_matches_prefix("129.150.48.77", 123)


class FakeCli:
    """有状态的假 OCI 客户端：跟踪保留 IP，断言同一时刻至多一个存在。"""

    def __init__(self, ips_to_hand_out, old_ip=None, old_ip_scope="AD"):
        self.hand_out = list(ips_to_hand_out)
        self.created = []  # [(public_ip_id, ip)] 当前存在的保留 IP
        self.deleted = []
        self.run_calls = []
        self.old_ip = old_ip  # 换 IP 前已绑的旧 IP
        self.old_ip_scope = old_ip_scope  # "AD"（临时）或 "REGION"（保留）
        self._counter = 0

    def sdk_list_vnics(self, instance_id, compartment_id=None):
        return [{"id": FAKE_VNIC, "display-name": "vnic-1",
                 "public-ip": "203.0.113.1", "private-ip": "10.0.0.5",
                 "is-primary": True}]

    def sdk_list_private_ips(self, vnic_id):
        return [{"id": FAKE_PRIVATE_IP, "ip-address": "10.0.0.5",
                 "is-primary": True, "display-name": "primary"}]

    def sdk_get_instance(self, instance_id):
        return {"id": instance_id, "availability-domain": "AD-1"}

    def sdk_list_public_ips(self, compartment_id, availability_domain=None):
        out = []
        if availability_domain is None:
            # REGION 作用域：当前存在的保留 IP。
            for pub_id, ip in self.created:
                out.append({"id": pub_id, "ip-address": ip,
                            "lifetime": "RESERVED",
                            "lifecycle-state": "ASSIGNED",
                            "assigned-entity-id": FAKE_PRIVATE_IP})
            if self.old_ip is not None and self.old_ip_scope == "REGION":
                out.append(dict(self.old_ip, lifetime="RESERVED",
                                **{"assigned-entity-id": FAKE_PRIVATE_IP}))
        else:
            # AD 作用域：旧临时 IP（还在就列出来）。
            if self.old_ip is not None and self.old_ip_scope == "AD":
                out.append(dict(self.old_ip, lifetime="EPHEMERAL",
                                **{"assigned-entity-id": FAKE_PRIVATE_IP}))
        return out

    def run(self, argv):
        self.run_calls.append(list(argv))
        if argv[:3] == ["network", "public-ip", "delete"]:
            pub_id = argv[argv.index("--public-ip-id") + 1]
            self.deleted.append(pub_id)
            self.created = [c for c in self.created if c[0] != pub_id]
            if self.old_ip is not None and self.old_ip["id"] == pub_id:
                self.old_ip = None
            return None
        if argv[:3] == ["network", "public-ip", "create"]:
            self._counter += 1
            ip = self.hand_out.pop(0)
            pub_id = "ocid1.publicip.oc1..new%02d" % self._counter
            self.created.append((pub_id, ip))
            assert len(self.created) <= 1, (
                "同一时刻存在 %d 个保留 IP：%s"
                % (len(self.created), self.created))
            return {"data": {"id": pub_id, "ip-address": ip,
                             "lifetime": "RESERVED"}}
        if argv[:3] == ["network", "public-ip", "update"]:
            return {"data": {
                "id": argv[argv.index("--public-ip-id") + 1],
                "ip-address": self.created[-1][1],
                "lifecycle-state": "ASSIGNED"}}
        raise AssertionError("unexpected cli.run call: %r" % (argv,))


OLD_EPHEMERAL = {"id": "ocid1.publicip.oc1..oldip",
                 "ip-address": "203.0.113.1",
                 "lifecycle-state": "ASSIGNED"}
OLD_RESERVED = {"id": "ocid1.publicip.oc1..oldreserved",
                "ip-address": "203.0.113.2",
                "lifecycle-state": "ASSIGNED"}


class TestChangePublicIpPrefix(unittest.TestCase):
    def test_hit_on_second_attempt_stops(self):
        cli = FakeCli(["198.51.100.10", "129.150.48.77"],
                      old_ip=dict(OLD_EPHEMERAL))
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                  prefix="129.150.48.", max_retries=10)
        self.assertEqual(result["new_ip"], "129.150.48.77")
        self.assertEqual(result["attempts"], 2)
        self.assertTrue(result["matched"])
        self.assertEqual(result["tried_ips"],
                         ["198.51.100.10", "129.150.48.77"])
        # 第 2 轮开头删了第 1 轮刚绑的保留 IP。
        self.assertEqual(cli.deleted,
                         ["ocid1.publicip.oc1..oldip",
                          "ocid1.publicip.oc1..new01"])
        self.assertEqual(len([c for c in cli.run_calls
                              if c[:3] == ["network", "public-ip",
                                           "create"]]), 2)

    def test_exhausted_returns_last_ip_without_error(self):
        cli = FakeCli(["198.51.100.10", "198.51.100.11", "198.51.100.12"],
                      old_ip=dict(OLD_EPHEMERAL))
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                  prefix="129.150.48.", max_retries=3)
        self.assertEqual(result["new_ip"], "198.51.100.12")
        self.assertEqual(result["attempts"], 3)
        self.assertFalse(result["matched"])
        self.assertEqual(len(result["tried_ips"]), 3)

    def test_no_prefix_changes_once(self):
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_EPHEMERAL))
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE)
        self.assertEqual(result["new_ip"], "198.51.100.10")
        self.assertEqual(result["attempts"], 1)
        self.assertTrue(result["matched"])
        self.assertEqual(result["tried_ips"], ["198.51.100.10"])
        self.assertEqual(len([c for c in cli.run_calls
                              if c[:3] == ["network", "public-ip",
                                           "create"]]), 1)

    def test_only_one_reserved_ip_alive_at_any_time(self):
        cli = FakeCli(["198.51.100.10", "198.51.100.11",
                       "198.51.100.12", "198.51.100.13"],
                      old_ip=dict(OLD_EPHEMERAL))
        # FakeCli.create 里的 assert 会在任何时刻保留 IP 超过 1 个时炸掉。
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                  prefix="129.150.48.", max_retries=4)
        self.assertFalse(result["matched"])
        self.assertEqual(len(cli.created), 1)  # 最后只剩最后一个
        self.assertEqual(cli.created[0][1], "198.51.100.13")
        # 删掉的：旧临时 IP + 前 3 轮的保留 IP。
        self.assertEqual(len(cli.deleted), 4)

    def test_deletes_bound_ephemeral_ip(self):
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_EPHEMERAL),
                      old_ip_scope="AD")
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE)
        self.assertEqual(result["new_ip"], "198.51.100.10")
        self.assertIn("ocid1.publicip.oc1..oldip", cli.deleted)

    def test_deletes_bound_reserved_ip(self):
        """第 2 次换 IP：已绑的是保留 IP（REGION 作用域），也必须删掉。"""
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_RESERVED),
                      old_ip_scope="REGION")
        result = change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE)
        self.assertEqual(result["new_ip"], "198.51.100.10")
        self.assertIn("ocid1.publicip.oc1..oldreserved", cli.deleted)

    def test_max_retries_validation(self):
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_EPHEMERAL))
        for bad in (0, 51, -1, "10", True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                                 max_retries=bad)
        self.assertEqual(cli.run_calls, [])  # 校验在碰 OCI 前就报错

    def test_invalid_prefix_validation(self):
        cli = FakeCli(["198.51.100.10"], old_ip=dict(OLD_EPHEMERAL))
        with self.assertRaises(ValueError):
            change_public_ip(cli, FAKE_COMPARTMENT, FAKE_INSTANCE,
                             prefix="999.1")
        self.assertEqual(cli.run_calls, [])


class TestChangeIpBody(unittest.TestCase):
    def test_defaults(self):
        body = ChangeIpBody(confirm=True)
        self.assertIsNone(body.prefix)
        self.assertEqual(body.max_retries, 10)

    def test_max_retries_out_of_range(self):
        for bad in (0, 51):
            with self.assertRaises(ValidationError, msg=str(bad)):
                ChangeIpBody(confirm=True, max_retries=bad)


class ChangeIpWebTestCase(unittest.TestCase):
    """API 测试基类：建 app、临时 DATA_DIR、登录（同 test_web_instance_ops 模式）。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        for _target in (
                "oci.client.OCIClient.sdk_list_instances",
                "oci.client.OCIClient.sdk_list_boot_volumes",
                "oci.client.OCIClient.sdk_list_vnic_attachments"):
            _p = patch(_target, return_value=[])
            _p.start()
            self.addCleanup(_p.stop)
        self.client = TestClient(self.app)
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _mock_resolve(self):
        """resolve_profile 打成假的（不碰真实 OCI 配置）。"""
        _p = patch("web.routes.instances.resolve_profile",
                   return_value=(MagicMock(), FAKE_COMPARTMENT))
        _p.start()
        self.addCleanup(_p.stop)


class TestChangeIpEndpoint(ChangeIpWebTestCase):
    """POST /api/instances/{id}/change-ip：撞段参数与返回值。"""

    def test_invalid_prefix_400(self):
        self._mock_resolve()
        with patch("web.routes.instances.change_public_ip") as mock_change, \
             patch("web.routes.instances.get_public_ip",
                   return_value=FAKE_OLD_IP):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/change-ip",
                json={"confirm": True, "prefix": "999.1"})
        self.assertEqual(r.status_code, 400)
        mock_change.assert_not_called()

    def test_prefix_forwarded_and_dict_unwrapped(self):
        self._mock_resolve()
        with patch("web.routes.instances.change_public_ip",
                   return_value={"new_ip": "129.150.48.77", "attempts": 2,
                                 "matched": True,
                                 "tried_ips": ["198.51.100.10",
                                               "129.150.48.77"]}) as mock_change, \
             patch("web.routes.instances.get_public_ip",
                   return_value=FAKE_OLD_IP):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/change-ip",
                json={"confirm": True, "prefix": "129.150.48.0/24",
                      "max_retries": 5})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["old_ip"], FAKE_OLD_IP)
        self.assertEqual(body["new_ip"], "129.150.48.77")
        self.assertEqual(body["attempts"], 2)
        self.assertTrue(body["matched"])
        self.assertEqual(body["prefix"], "129.150.48.0/24")
        mock_change.assert_called_once_with(
            ANY, ANY, FAKE_INSTANCE, prefix="129.150.48.0/24",
            max_retries=5)

    def test_default_body_keeps_old_call_shape(self):
        self._mock_resolve()
        with patch("web.routes.instances.change_public_ip",
                   return_value={"new_ip": "203.0.113.99", "attempts": 1,
                                 "matched": True,
                                 "tried_ips": ["203.0.113.99"]}) as mock_change, \
             patch("web.routes.instances.get_public_ip",
                   return_value=FAKE_OLD_IP):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/change-ip",
                json={"confirm": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["new_ip"], "203.0.113.99")
        mock_change.assert_called_once_with(ANY, ANY, FAKE_INSTANCE)

    def test_string_return_still_works(self):
        self._mock_resolve()
        with patch("web.routes.instances.change_public_ip",
                   return_value="203.0.113.99") as mock_change, \
             patch("web.routes.instances.get_public_ip",
                   return_value=FAKE_OLD_IP):
            r = self.client.post(
                f"/api/instances/{FAKE_INSTANCE}/change-ip",
                json={"confirm": True})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["new_ip"], "203.0.113.99")
        self.assertEqual(body["attempts"], 1)
        self.assertTrue(body["matched"])

    def test_max_retries_out_of_range_422(self):
        self._mock_resolve()
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/change-ip",
                             json={"confirm": True, "max_retries": 51})
        self.assertEqual(r.status_code, 422)


class TestGfwChangerCompat(unittest.TestCase):
    """tgbot/gfw.py：changer 返回 dict 与字符串都兼容。"""

    def setUp(self):
        self.notes = []
        self.instance = {"id": "i1", "display-name": "web",
                         "public-ip": "1.1.1.1"}

    def _notify(self, title, body):
        self.notes.append((title, body))

    def _blocked_then_healthy(self, key, ip):
        if ip == "1.1.1.1":
            return {"blocked": True, "detail": "国内 5 个探针 0 个能 ping 通"}
        return {"blocked": False, "detail": "国内 5 个探针 5 个能 ping 通"}

    def test_dict_changer(self):
        changer = MagicMock(return_value={
            "new_ip": "2.2.2.2", "attempts": 1, "matched": True,
            "tried_ips": ["2.2.2.2"]})
        out = gfw.run_instance_cycle(
            MagicMock(), "comp", self.instance, "KEY", self._notify,
            checker=self._blocked_then_healthy, changer=changer)
        self.assertEqual(out["status"], "recovered")
        self.assertEqual(out["ip"], "2.2.2.2")
        self.assertIn("2.2.2.2", self.notes[0][1])

    def test_string_changer(self):
        changer = MagicMock(return_value="2.2.2.2")
        out = gfw.run_instance_cycle(
            MagicMock(), "comp", self.instance, "KEY", self._notify,
            checker=self._blocked_then_healthy, changer=changer)
        self.assertEqual(out["status"], "recovered")
        self.assertEqual(out["ip"], "2.2.2.2")
        self.assertIn("2.2.2.2", self.notes[0][1])


class TestOciSegments(unittest.TestCase):
    """oci/public_ip_ranges：解析过滤与缓存行为（fetch 一律 mock）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache_path = os.path.join(self._tmp.name, "oci_ip_ranges.json")

    def tearDown(self):
        self._tmp.cleanup()

    def _write_cache(self, raw, age_seconds=0):
        with open(self.cache_path, "wb") as f:
            f.write(raw)
        old = time.time() - age_seconds
        os.utime(self.cache_path, (old, old))

    def test_parsing_filters(self):
        """只要 OCI、OSN/OBJECT_STORAGE 排除、IPv6 跳过、排序。"""
        self._write_cache(FIXTURE_RAW)
        with patch.object(public_ip_ranges, "_fetch_raw") as mock_fetch:
            segments = public_ip_ranges.get_oci_segments(
                self.cache_path, "ap-singapore-1")
        mock_fetch.assert_not_called()  # 新鲜缓存不拉取
        self.assertEqual(segments,
                         ["129.150.32.0/20", "129.150.48.0/20"])

    def test_region_filter(self):
        self._write_cache(FIXTURE_RAW)
        segments = public_ip_ranges.get_oci_segments(
            self.cache_path, "ap-seoul-1")
        self.assertEqual(segments, ["152.67.0.0/16"])

    def test_unknown_region_empty(self):
        self._write_cache(FIXTURE_RAW)
        self.assertEqual(public_ip_ranges.get_oci_segments(
            self.cache_path, "eu-frankfurt-1"), [])

    def test_fictitious_new_region(self):
        """虚构新区 xx-test-1：Oracle 新开区无需改代码即可识别。"""
        self._write_cache(FIXTURE_RAW)
        self.assertEqual(public_ip_ranges.get_oci_segments(
            self.cache_path, "xx-test-1"), ["203.0.113.0/24"])

    def test_expired_cache_refetches(self):
        self._write_cache(b'{"regions": []}', age_seconds=8 * 24 * 3600)
        with patch.object(public_ip_ranges, "_fetch_raw",
                          return_value=FIXTURE_RAW) as mock_fetch:
            result = public_ip_ranges.get_oci_segments_with_status(
                self.cache_path, "ap-seoul-1")
        mock_fetch.assert_called_once()
        self.assertEqual(result["source"], "fresh")
        self.assertEqual(result["segments"], ["152.67.0.0/16"])
        self.assertIsNotNone(result["updated_at"])
        # 拉取成功后缓存被刷新，下次直接读缓存不再拉取。
        with open(self.cache_path, "rb") as f:
            self.assertEqual(f.read(), FIXTURE_RAW)
        with patch.object(public_ip_ranges, "_fetch_raw") as mock_fetch2:
            again = public_ip_ranges.get_oci_segments(
                self.cache_path, "ap-seoul-1")
        mock_fetch2.assert_not_called()
        self.assertEqual(again, ["152.67.0.0/16"])

    def test_fetch_failure_falls_back_to_stale_cache(self):
        self._write_cache(FIXTURE_RAW, age_seconds=8 * 24 * 3600)
        with patch.object(
                public_ip_ranges, "_fetch_raw",
                side_effect=urllib.error.URLError("boom")):
            result = public_ip_ranges.get_oci_segments_with_status(
                self.cache_path, "ap-singapore-1")
        self.assertEqual(result["source"], "stale")
        self.assertEqual(result["segments"],
                         ["129.150.32.0/20", "129.150.48.0/20"])
        self.assertIsNotNone(result["updated_at"])

    def test_no_cache_and_fetch_failure_returns_empty(self):
        with patch.object(
                public_ip_ranges, "_fetch_raw",
                side_effect=urllib.error.URLError("boom")):
            result = public_ip_ranges.get_oci_segments_with_status(
                self.cache_path, "ap-singapore-1")
            plain = public_ip_ranges.get_oci_segments(
                self.cache_path, "ap-singapore-1")
        self.assertEqual(result, {"segments": [], "source": "none",
                                  "updated_at": None})
        self.assertEqual(plain, [])

    def test_cache_status(self):
        self.assertEqual(
            public_ip_ranges.get_cache_status(self.cache_path),
            {"source": "none", "updated_at": None})
        self._write_cache(FIXTURE_RAW)
        status = public_ip_ranges.get_cache_status(self.cache_path)
        self.assertEqual(status["source"], "cache")
        self.assertIsNotNone(status["updated_at"])
        self._write_cache(FIXTURE_RAW, age_seconds=8 * 24 * 3600)
        self.assertEqual(
            public_ip_ranges.get_cache_status(
                self.cache_path)["source"], "stale")


class TestIpRangesEndpoint(ChangeIpWebTestCase):
    """GET /api/ip-ranges：按区域返回段列表。"""

    def test_returns_segments_for_region(self):
        self._mock_resolve()
        with patch.object(public_ip_ranges, "_fetch_raw",
                          return_value=FIXTURE_RAW):
            r = self.client.get("/api/ip-ranges?region=ap-seoul-1")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["region"], "ap-seoul-1")
        self.assertEqual(body["segments"], ["152.67.0.0/16"])
        self.assertEqual(body["source"], "fresh")
        self.assertIsNotNone(body["updated_at"])

    def test_fictitious_new_region(self):
        """虚构新区直接透传给模块，不报错、能读出段。"""
        self._mock_resolve()
        with patch.object(public_ip_ranges, "_fetch_raw",
                          return_value=FIXTURE_RAW):
            r = self.client.get("/api/ip-ranges?region=xx-test-1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["segments"], ["203.0.113.0/24"])

    def test_unknown_region_empty_no_error(self):
        self._mock_resolve()
        with patch.object(public_ip_ranges, "_fetch_raw",
                          return_value=FIXTURE_RAW):
            r = self.client.get("/api/ip-ranges?region=eu-frankfurt-1")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["segments"], [])
        self.assertEqual(body["source"], "fresh")

    def test_fetch_failure_returns_empty_no_error(self):
        self._mock_resolve()
        with patch.object(
                public_ip_ranges, "_fetch_raw",
                side_effect=urllib.error.URLError("boom")):
            r = self.client.get("/api/ip-ranges?region=ap-singapore-1")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["segments"], [])
        self.assertEqual(body["source"], "none")
        self.assertIsNone(body["updated_at"])


if __name__ == "__main__":
    unittest.main()
