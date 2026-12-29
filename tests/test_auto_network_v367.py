#!/usr/bin/env python3
"""新区自动建网络（v3.67）测试：无 VCN/子网时自动建全套并回写。

覆盖 tgbot/config.py 的 ensure_region_network 与
discover_region_plan 接入：全新建（VCN/IGW/路由/安全列表/子网）、
幂等复用、半成品补齐、多子网不猜、开关关闭、建网失败回退。
全部用假 OCI 客户端，不碰真实 OCI。
"""

import os
import tempfile
import unittest
from unittest.mock import patch

from tgbot import config as bot_config

PROFILE = "API_USER_NEW"
REGION = "ap-osaka-1"
COMPARTMENT = "ocid1.tenancy.oc1..testcompartment"


class FakeNetworkClient:
    """假 OCI 客户端：内存里维护 VCN/IGW/路由/安全列表/子网状态。"""

    def __init__(self, vcns=None, subnets=None, fail_create_vcn=False):
        self.vcns = vcns or []
        self.subnets = subnets or []
        self.igws = []
        self.route_rules = []
        self.ingress = [{
            "source": "0.0.0.0/0", "protocol": "6",
            "is-stateless": False,
            "tcp-options": {"destination-port-range":
                            {"min": 22, "max": 22}}}]
        self.egress = [{"destination": "0.0.0.0/0", "protocol": "all",
                        "is-stateless": False}]
        self.fail_create_vcn = fail_create_vcn
        self.created = []

    # 发现用
    def sdk_list_availability_domains(self, compartment_id, region=None):
        return [{"name": "test:AP-OSAKA-1-AD-1"}]

    def sdk_list_subnets(self, compartment_id, vcn_id=None, region=None):
        return [dict(s) for s in self.subnets
                if vcn_id is None or s.get("vcn-id") == vcn_id]

    def sdk_list_images(self, compartment_id, operating_system=None,
                        operating_system_version=None, region=None):
        return []

    # 自动建网用
    def sdk_list_vcns(self, compartment_id, region=None):
        return [dict(v) for v in self.vcns]

    def sdk_create_vcn(self, compartment_id, cidr_block=None,
                       display_name=None, dns_label=None, region=None):
        if self.fail_create_vcn:
            raise RuntimeError("NotAuthorized")
        self.created.append("vcn")
        vcn = {"id": "ocid1.vcn.oc1.ap-osaka-1.mbot",
               "display-name": display_name,
               "lifecycle-state": "AVAILABLE",
               "cidr-blocks": [cidr_block],
               "default-route-table-id": "ocid1.routetable.oc1.rt",
               "default-security-list-id": "ocid1.securitylist.oc1.sl"}
        self.vcns.append(vcn)
        return dict(vcn)

    def sdk_get_vcn(self, vcn_id, region=None):
        return dict(next(v for v in self.vcns if v["id"] == vcn_id))

    def sdk_list_internet_gateways(self, compartment_id, vcn_id=None,
                                   region=None):
        return [dict(g) for g in self.igws]

    def sdk_create_internet_gateway(self, compartment_id, vcn_id,
                                    display_name=None, region=None):
        self.created.append("igw")
        igw = {"id": "ocid1.internetgateway.oc1.igw",
               "display-name": display_name,
               "lifecycle-state": "AVAILABLE", "is-enabled": True,
               "vcn-id": vcn_id}
        self.igws.append(igw)
        return dict(igw)

    def sdk_get_route_table(self, rt_id, region=None):
        return {"id": rt_id, "route-rules": list(self.route_rules)}

    def sdk_update_route_table(self, rt_id, rules, region=None):
        self.created.append("route")
        self.route_rules = list(rules)
        return {"id": rt_id, "route-rules": list(rules)}

    def sdk_get_security_list(self, sl_id, region=None):
        return {"id": sl_id,
                "ingress-security-rules": list(self.ingress),
                "egress-security-rules": list(self.egress)}

    def sdk_update_security_list(self, sl_id, ingress, egress,
                                 region=None):
        self.created.append("security-list")
        self.ingress, self.egress = list(ingress), list(egress)
        return {"id": sl_id}

    def sdk_create_subnet(self, compartment_id, vcn_id, cidr_block=None,
                          display_name=None, dns_label=None,
                          route_table_id=None, security_list_ids=None,
                          region=None):
        self.created.append("subnet")
        subnet = {"id": "ocid1.subnet.oc1.ap-osaka-1.mbotpub",
                  "display-name": display_name,
                  "lifecycle-state": "AVAILABLE",
                  "cidr-block": cidr_block, "vcn-id": vcn_id,
                  "route-table-id": route_table_id,
                  "security-list-ids": list(security_list_ids or [])}
        self.subnets.append(subnet)
        return dict(subnet)

    def sdk_get_subnet(self, subnet_id, region=None):
        return dict(next(s for s in self.subnets
                         if s["id"] == subnet_id))


class AutoNetworkTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8")
        with self._tmp:
            self._tmp.write("{}\n")
        self.addCleanup(os.unlink, self._tmp.name)
        p = patch.object(bot_config, "REGION_PLANS_FILE", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        bot_config._discovered_plans.clear()
        self.addCleanup(bot_config._discovered_plans.clear)

    def _patch_client(self, client):
        for name, value in (("get_oci_client", client),
                            ("get_compartment_id", COMPARTMENT)):
            p = patch.object(bot_config, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        return client


class TestAutoCreateNetwork(AutoNetworkTestBase):
    def test_new_region_creates_full_stack_and_persists(self):
        client = self._patch_client(FakeNetworkClient())
        plan = bot_config.get_discovered_region_plan(PROFILE, REGION)
        self.assertEqual(plan["subnet_id"],
                         "ocid1.subnet.oc1.ap-osaka-1.mbotpub")
        self.assertEqual(plan["availability_domain"],
                         "test:AP-OSAKA-1-AD-1")
        self.assertEqual(client.created,
                         ["vcn", "igw", "route", "security-list",
                          "subnet"])
        # 路由 0.0.0.0/0 → IGW；安全列表放行 SSH 端口且保留原 22。
        self.assertEqual(client.route_rules[0]["destination"],
                         "0.0.0.0/0")
        ports = {(r["tcp-options"]["destination-port-range"]["min"])
                 for r in client.ingress}
        self.assertIn(22, ports)
        self.assertIn(bot_config.GUARD_SSH_PORT, ports)
        # 回写 region_plans.json。
        saved = bot_config.get_region_plan(PROFILE, REGION)
        self.assertEqual(saved["subnet_id"], plan["subnet_id"])

    def test_idempotent_second_discovery_creates_nothing(self):
        client = self._patch_client(FakeNetworkClient())
        first = bot_config.discover_region_plan(PROFILE, REGION)
        created_once = list(client.created)
        second = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertEqual(first["subnet_id"], second["subnet_id"])
        self.assertEqual(client.created, created_once)

    def test_partial_stack_reuses_vcn_and_fills_gaps(self):
        vcn = {"id": "ocid1.vcn.oc1.ap-osaka-1.mbot",
               "display-name": "mbot-vcn",
               "lifecycle-state": "AVAILABLE",
               "cidr-blocks": ["10.0.0.0/16"],
               "default-route-table-id": "ocid1.routetable.oc1.rt",
               "default-security-list-id": "ocid1.securitylist.oc1.sl"}
        client = self._patch_client(FakeNetworkClient(vcns=[vcn]))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertIn("subnet_id", plan)
        self.assertNotIn("vcn", client.created)
        self.assertIn("subnet", client.created)

    def test_multiple_ambiguous_subnets_do_not_create(self):
        subnets = [
            {"id": "ocid1.subnet.oc1.a", "display-name": "app-a",
             "lifecycle-state": "AVAILABLE",
             "availability-domain": "test:AP-OSAKA-1-AD-1"},
            {"id": "ocid1.subnet.oc1.b", "display-name": "app-b",
             "lifecycle-state": "AVAILABLE",
             "availability-domain": "test:AP-OSAKA-1-AD-1"},
        ]
        client = self._patch_client(FakeNetworkClient(subnets=subnets))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertNotIn("subnet_id", plan)
        self.assertEqual(client.created, [])

    def test_opt_out_env_disables_creation(self):
        client = self._patch_client(FakeNetworkClient())
        with patch.dict(os.environ,
                        {"MBOT_AUTO_CREATE_NETWORK": "0"}):
            plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertNotIn("subnet_id", plan)
        self.assertEqual(plan["availability_domain"],
                         "test:AP-OSAKA-1-AD-1")
        self.assertEqual(client.created, [])

    def test_create_failure_falls_back_to_ad_only(self):
        client = self._patch_client(
            FakeNetworkClient(fail_create_vcn=True))
        plan = bot_config.discover_region_plan(PROFILE, REGION)
        self.assertNotIn("subnet_id", plan)
        self.assertEqual(plan["availability_domain"],
                         "test:AP-OSAKA-1-AD-1")


if __name__ == "__main__":
    unittest.main()
