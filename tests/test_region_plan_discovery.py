#!/usr/bin/env python3
"""新账号自动识别（2026-01-07）的单元测试：无 region plan 时从 OCI 发现部署值。

覆盖：tgbot/config.py 的 discover_region_plan（可用域/子网/镜像发现
与子网挑选规则）、save_region_plan（只补缺失键的合并回写）、
get_discovered_region_plan（缓存 TTL）与 tgbot/boot_form.py 的
get_deploy_defaults 接入（静态配置优先、缺失才发现、发现失败回退
环境变量）。全部用假 OCI 客户端，不碰真实 OCI。
"""

import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from tgbot import boot_form as bf
from tgbot import config as bot_config

PROFILE = "API_USER_NEW"
REGION = "us-sanjose-1"
COMPARTMENT = "ocid1.tenancy.oc1..testcompartment"


def _ad(name):
    return {"name": name}


def _subnet(subnet_id, ad, display_name, state="AVAILABLE"):
    return {"id": subnet_id, "availability-domain": ad,
            "display-name": display_name, "lifecycle-state": state}


def _image(image_id, display_name):
    return {"id": image_id, "display-name": display_name}


class FakeOCIClient:
    """假 OCI 客户端：记录各发现调用次数，返回预设的 AD/子网/镜像。"""

    def __init__(self, ads=None, subnets=None, images=None):
        self.ads = ads if ads is not None else [
            _ad("test:US-SANJOSE-1-AD-1"),
            _ad("test:US-SANJOSE-1-AD-2")]
        self.subnets = subnets if subnets is not None else [
            _subnet("ocid1.subnet.oc1.us-sanjose-1.only",
                    "test:US-SANJOSE-1-AD-1", "my-vcn-subnet")]
        self.images = images if images is not None else {
            ("Canonical Ubuntu", "24.04"): [
                _image("ocid1.image.oc1.us-sanjose-1.ubu-arm-new",
                       "Canonical-Ubuntu-24.04-aarch64-2026.01.01-0"),
                _image("ocid1.image.oc1.us-sanjose-1.ubu-arm-old",
                       "Canonical-Ubuntu-24.04-aarch64-2025.01.01-0"),
                _image("ocid1.image.oc1.us-sanjose-1.ubu-x86-new",
                       "Canonical-Ubuntu-24.04-x86_64-2026.01.01-0")],
            ("Oracle Linux", None): [
                _image("ocid1.image.oc1.us-sanjose-1.ol-arm",
                       "Oracle-Linux-9.5-aarch64-2026.01.01"),
                _image("ocid1.image.oc1.us-sanjose-1.ol-x86",
                       "Oracle-Linux-9.5-x86_64-2026.01.01")],
        }
        self.calls = {"ads": 0, "subnets": 0, "images": 0}

    def sdk_list_availability_domains(self, compartment_id, region=None):
        self.calls["ads"] += 1
        return list(self.ads)

    def sdk_list_subnets(self, compartment_id, region=None):
        self.calls["subnets"] += 1
        return list(self.subnets)

    def sdk_list_images(self, compartment_id, operating_system=None,
                        operating_system_version=None, region=None):
        self.calls["images"] += 1
        return list(self.images.get(
            (operating_system, operating_system_version), []))


class DiscoveryTestBase(unittest.TestCase):
    """公共准备：临时 region_plans.json + 假 OCI 客户端 + 清空发现缓存。"""

    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8")
        with self._tmp:
            self._tmp.write("{}\n")
        self.plans_path = self._tmp.name
        self.addCleanup(os.unlink, self.plans_path)
        self._plans_patch = patch.object(
            bot_config, "REGION_PLANS_FILE", self.plans_path)
        self._plans_patch.start()
        self.addCleanup(self._plans_patch.stop)
        bot_config._discovered_plans.clear()
        self.addCleanup(bot_config._discovered_plans.clear)

    def _patch_client(self, client):
        p1 = patch.object(bot_config, "get_oci_client",
                          return_value=client)
        p1.start()
        self.addCleanup(p1.stop)
        p2 = patch.object(bot_config, "get_compartment_id",
                          return_value=COMPARTMENT)
        p2.start()
        self.addCleanup(p2.stop)
        return client


class TestDiscoverRegionPlan(DiscoveryTestBase):
    def test_single_subnet_discovers_ad_subnet_and_images(self):
        client = self._patch_client(FakeOCIClient())
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertEqual(plan["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")
        self.assertEqual(plan["subnet_id"],
                         "ocid1.subnet.oc1.us-sanjose-1.only")
        # 镜像取每架构最新（列表已倒序，第一条即最新）。
        self.assertEqual(plan["image_aarch64"],
                         "ocid1.image.oc1.us-sanjose-1.ubu-arm-new")
        self.assertEqual(plan["image_x86_64"],
                         "ocid1.image.oc1.us-sanjose-1.ubu-x86-new")
        self.assertEqual(plan["ol_aarch64"],
                         "ocid1.image.oc1.us-sanjose-1.ol-arm")
        self.assertEqual(plan["ol_x86_64"],
                         "ocid1.image.oc1.us-sanjose-1.ol-x86")

    def test_public_subnet_preferred_among_many(self):
        subnets = [
            _subnet("ocid1.subnet.oc1.us-sanjose-1.private",
                    "test:US-SANJOSE-1-AD-2", "Private Subnet-abc"),
            _subnet("ocid1.subnet.oc1.us-sanjose-1.public",
                    "test:US-SANJOSE-1-AD-1", "Public Subnet-abc"),
            _subnet("ocid1.subnet.oc1.us-sanjose-1.other",
                    "test:US-SANJOSE-1-AD-1", "app-subnet"),
        ]
        client = self._patch_client(FakeOCIClient(subnets=subnets))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertEqual(plan["subnet_id"],
                         "ocid1.subnet.oc1.us-sanjose-1.public")
        self.assertEqual(plan["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")

    def test_multiple_non_public_subnets_leave_subnet_empty(self):
        # 多个可用子网且分不出公有子网时不猜：子网留空，AD 仍填第一个。
        subnets = [
            _subnet("ocid1.subnet.oc1.us-sanjose-1.a",
                    "test:US-SANJOSE-1-AD-1", "app-a"),
            _subnet("ocid1.subnet.oc1.us-sanjose-1.b",
                    "test:US-SANJOSE-1-AD-2", "app-b"),
        ]
        client = self._patch_client(FakeOCIClient(subnets=subnets))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertNotIn("subnet_id", plan)
        self.assertEqual(plan["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")

    def test_no_subnets_fills_ad_only(self):
        client = self._patch_client(FakeOCIClient(subnets=[]))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertEqual(plan["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")
        self.assertNotIn("subnet_id", plan)

    def test_terminated_subnets_ignored(self):
        subnets = [
            _subnet("ocid1.subnet.oc1.us-sanjose-1.dead",
                    "test:US-SANJOSE-1-AD-1", "old-subnet",
                    state="TERMINATED"),
        ]
        client = self._patch_client(FakeOCIClient(subnets=subnets))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertNotIn("subnet_id", plan)
        self.assertEqual(plan["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")

    def test_oci_failure_returns_empty_without_raising(self):
        with patch.object(bot_config, "get_oci_client",
                          side_effect=RuntimeError("no network")):
            plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertEqual(plan, {})


class TestSaveRegionPlan(DiscoveryTestBase):
    def test_creates_entry_and_keeps_mode_0600(self):
        merged = bot_config.save_region_plan(
            PROFILE, REGION,
            {"availability_domain": "test:US-SANJOSE-1-AD-1",
             "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.only"})
        self.assertEqual(merged["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")
        with open(self.plans_path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(
            data[PROFILE][REGION]["subnet_id"],
            "ocid1.subnet.oc1.us-sanjose-1.only")
        self.assertEqual(os.stat(self.plans_path).st_mode & 0o777, 0o600)

    def test_never_overwrites_manual_values(self):
        bot_config.save_region_plan(
            PROFILE, REGION,
            {"availability_domain": "manual:US-SANJOSE-1-AD-3",
             "subnet_id": "ocid1.subnet.oc1.manual"})
        merged = bot_config.save_region_plan(
            PROFILE, REGION,
            {"availability_domain": "test:US-SANJOSE-1-AD-1",
             "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.only",
             "image_aarch64": "ocid1.image.oc1.us-sanjose-1.ubu-arm-new"})
        self.assertEqual(merged["availability_domain"],
                         "manual:US-SANJOSE-1-AD-3")
        self.assertEqual(merged["subnet_id"],
                         "ocid1.subnet.oc1.manual")
        # 缺失的键补上。
        self.assertEqual(merged["image_aarch64"],
                         "ocid1.image.oc1.us-sanjose-1.ubu-arm-new")

    def test_preserves_other_profiles(self):
        bot_config.save_region_plan(
            "API_USER_SG", "ap-singapore-1",
            {"availability_domain": "wgwP:AP-SINGAPORE-1-AD-1"})
        bot_config.save_region_plan(
            PROFILE, REGION,
            {"availability_domain": "test:US-SANJOSE-1-AD-1"})
        with open(self.plans_path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertIn("API_USER_SG", data)
        self.assertIn(PROFILE, data)


class TestGetDiscoveredRegionPlanCache(DiscoveryTestBase):
    def test_second_call_uses_cache(self):
        client = self._patch_client(FakeOCIClient())
        first = bot_config.get_discovered_region_plan(PROFILE, REGION)
        second = bot_config.get_discovered_region_plan(PROFILE, REGION)
        self.assertEqual(first, second)
        self.assertEqual(client.calls["ads"], 1)
        self.assertEqual(client.calls["subnets"], 1)

    def test_empty_result_retried_after_short_ttl(self):
        client = self._patch_client(FakeOCIClient(ads=[], subnets=[],
                                                  images={}))
        bot_config.get_discovered_region_plan(PROFILE, REGION)
        # 5 分钟内仍用缓存（空结果不重复调 OCI）。
        bot_config.get_discovered_region_plan(PROFILE, REGION)
        self.assertEqual(client.calls["ads"], 1)
        # 缓存过期后重新发现。
        key = (PROFILE, REGION)
        plan, _at, _ttl = bot_config._discovered_plans[key]
        bot_config._discovered_plans[key] = (
            plan, time.time() - 301, bot_config._DISCOVERY_CACHE_TTL_EMPTY)
        bot_config.get_discovered_region_plan(PROFILE, REGION)
        self.assertEqual(client.calls["ads"], 2)


class TestGetDeployDefaultsDiscovery(DiscoveryTestBase):
    def test_missing_plan_discovers_and_persists(self):
        client = self._patch_client(FakeOCIClient())
        with patch.dict("os.environ", {
                "MBOT_PLAN_AD": "wgwP:AP-SINGAPORE-1-AD-1",
                "MBOT_PLAN_SUBNET_ID":
                    "ocid1.subnet.oc1.ap-singapore-1.s"}):
            deploy = bf.get_deploy_defaults(region=REGION, profile=PROFILE)
        self.assertEqual(deploy["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")
        self.assertEqual(deploy["subnet_id"],
                         "ocid1.subnet.oc1.us-sanjose-1.only")
        self.assertEqual(deploy["image_aarch64"],
                         "ocid1.image.oc1.us-sanjose-1.ubu-arm-new")
        # 发现的值已回写进配置文件。
        saved = bot_config.get_region_plan(PROFILE, REGION)
        self.assertEqual(saved["availability_domain"],
                         "test:US-SANJOSE-1-AD-1")
        self.assertEqual(saved["subnet_id"],
                         "ocid1.subnet.oc1.us-sanjose-1.only")

    def test_static_plan_wins_and_skips_discovery(self):
        bot_config.save_region_plan(
            PROFILE, REGION,
            {"availability_domain": "manual:US-SANJOSE-1-AD-3",
             "subnet_id": "ocid1.subnet.oc1.manual",
             "image_aarch64": "ocid1.image.oc1.manual-arm",
             "image_x86_64": "ocid1.image.oc1.manual-x86",
             "ol_aarch64": "ocid1.image.oc1.manual-ol-arm",
             "ol_x86_64": "ocid1.image.oc1.manual-ol-x86"})
        client = self._patch_client(FakeOCIClient())
        with patch.dict("os.environ", {
                "MBOT_PLAN_AD": "wgwP:AP-SINGAPORE-1-AD-1"}):
            deploy = bf.get_deploy_defaults(region=REGION, profile=PROFILE)
        self.assertEqual(deploy["availability_domain"],
                         "manual:US-SANJOSE-1-AD-3")
        self.assertEqual(client.calls["ads"], 0)
        self.assertEqual(client.calls["subnets"], 0)
        self.assertEqual(client.calls["images"], 0)

    def test_discovery_failure_falls_back_to_env(self):
        with patch.object(bot_config, "get_oci_client",
                          side_effect=RuntimeError("no network")), \
                patch.dict("os.environ", {
                    "MBOT_PLAN_AD": "wgwP:AP-SINGAPORE-1-AD-1",
                    "MBOT_PLAN_SUBNET_ID":
                        "ocid1.subnet.oc1.ap-singapore-1.s"}):
            deploy = bf.get_deploy_defaults(region=REGION, profile=PROFILE)
        self.assertEqual(deploy["availability_domain"],
                         "wgwP:AP-SINGAPORE-1-AD-1")
        self.assertEqual(deploy["subnet_id"],
                         "ocid1.subnet.oc1.ap-singapore-1.s")


if __name__ == "__main__":
    unittest.main()
