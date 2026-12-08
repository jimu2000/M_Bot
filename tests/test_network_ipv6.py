#!/usr/bin/env python3
"""IPv6 自动开启的单元测试（oci/network.py 的 ensure_* 与
oci/client.py 新增的 VCN/子网/路由表/IGW SDK 方法）。

全部用 mock，不连真实 OCI。写操作（给 VCN/子网加 IPv6 前缀、
改路由表、建 IGW、给 VNIC 分 IPv6）只做 mock 测试与参数检查，
绝不对真实 API 执行。假 OCID / 假 IPv6 前缀均为占位符。
"""

import ipaddress
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import OCIClient, OCIError
from oci.network import (create_ipv6, ensure_ipv6_for_instance,
                         ensure_ipv6_for_subnet)

# Placeholders (no real OCID / prefix in tests). 占位符。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"
FAKE_VNIC = "ocid1.vnic.oc1..xxxxxxxx"
FAKE_VCN = "ocid1.vcn.oc1..xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..xxxxxxxx"
FAKE_RT = "ocid1.routetable.oc1..xxxxxxxx"
FAKE_IGW = "ocid1.internetgateway.oc1..xxxxxxxx"
FAKE_SL = "ocid1.securitylist.oc1..xxxxxxxx"
VCN_56 = "2603:c020:800:100::/56"
VCN_56_B = "2603:c020:800:200::/56"
SUBNET_64_0 = "2603:c020:800:100::/64"
SUBNET_64_1 = "2603:c020:800:101::/64"
SUBNET_64_2 = "2603:c020:800:102::/64"
IPV6_ADDR = "2603:c020:800:100::5"


def _mock_cli():
    """返回一个 mock 的 OCIClient（spec 限定，只能调真实存在的方法）。"""
    return MagicMock(spec=OCIClient)


def _subnet(ipv6_block=None, sl_ids=(FAKE_SL,)):
    return {"id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
            "compartment-id": FAKE_COMPARTMENT,
            "route-table-id": FAKE_RT,
            "security-list-ids": list(sl_ids),
            "cidr-block": "10.0.0.0/24",
            "ipv6-cidr-block": ipv6_block,
            "display-name": "subnet-1"}


def _vcn(blocks):
    return {"id": FAKE_VCN, "ipv6-cidr-blocks": list(blocks),
            "compartment-id": FAKE_COMPARTMENT,
            "display-name": "vcn-1"}


def _route_table(with_v6=False):
    rules = [{"destination": "0.0.0.0/0",
              "destination-type": "CIDR_BLOCK",
              "network-entity-id": FAKE_IGW,
              "route-type": "STATIC"}]
    if with_v6:
        rules.append({"destination": "::/0",
                      "destination-type": "CIDR_BLOCK",
                      "network-entity-id": FAKE_IGW,
                      "route-type": "STATIC"})
    return {"id": FAKE_RT, "route-rules": rules}


def _igw(enabled=True, state="AVAILABLE"):
    return {"id": FAKE_IGW, "lifecycle-state": state,
            "is-enabled": enabled, "vcn-id": FAKE_VCN}


def _security_list(egress=None, ingress=None):
    return {"id": FAKE_SL,
            "egress-security-rules": list(egress or []),
            "ingress-security-rules": list(ingress or [])}


def _ipv6_egress_rule():
    return {"destination": "::/0", "destination-type": "CIDR_BLOCK",
            "protocol": "all", "is-stateless": False}


def _full_subnet_cli(vcn_blocks=(VCN_56,), subnet_ipv6=None,
                     route_with_v6=False, igws=(_igw(),),
                     sl_ids=(FAKE_SL,), sl_egress_with_v6=True,
                     sl_ingress=None):
    """配好一整套读接口的 mock cli（各层状态由参数控制）。

    安全列表走 cli.run（network security-list get/update，与
    oci/ssh_firewall.py 同款调用）：get 返回的 egress 规则由
    sl_egress_with_v6 控制（含 ::/0 则第 4 层跳过，缺则追加）；
    update 回显调用方传的规则（写后复核能看到新规则）。
    默认 sl_egress_with_v6=True——既有测试只测前三层，第 4 层跳过，
    changed 不受影响。"""
    cli = _mock_cli()
    cli.sdk_get_subnet.return_value = _subnet(subnet_ipv6, sl_ids=sl_ids)
    cli.sdk_get_vcn.return_value = _vcn(vcn_blocks)
    cli.sdk_list_subnets.return_value = [_subnet(SUBNET_64_0)]
    cli.sdk_add_ipv6_vcn_cidr.return_value = _vcn([VCN_56])
    cli.sdk_add_ipv6_subnet_cidr.return_value = _subnet(SUBNET_64_2)
    cli.sdk_get_route_table.return_value = _route_table(route_with_v6)
    cli.sdk_list_internet_gateways.return_value = list(igws)
    cli.sdk_create_internet_gateway.return_value = _igw()
    cli.sdk_update_route_table.return_value = _route_table(True)

    def _run(args, **kwargs):
        # 有状态的 mock：update 后再 get 必须看到新规则（写后复核），
        # 否则复核恒失败。
        if list(args[:3]) == ["network", "security-list", "get"]:
            return {"data": _security_list(
                egress=list(_sl_state["egress"]), ingress=sl_ingress)}
        if list(args[:3]) == ["network", "security-list", "update"]:
            idx = list(args).index("--egress-security-rules") + 1
            rules = json.loads(args[idx])
            _sl_state["egress"] = rules
            return {"data": _security_list(
                egress=rules, ingress=sl_ingress)}
        raise AssertionError(f"unexpected cli.run: {args}")

    _sl_state = {"egress": ([_ipv6_egress_rule()]
                            if sl_egress_with_v6 else [])}
    cli.run.side_effect = _run
    return cli


class TestPickFreeIpv6_64(unittest.TestCase):
    def test_first_free_when_none_used(self):
        from oci.network import _pick_free_ipv6_64
        self.assertEqual(
            _pick_free_ipv6_64([VCN_56], set()), SUBNET_64_0)

    def test_skips_used_blocks(self):
        from oci.network import _pick_free_ipv6_64
        self.assertEqual(
            _pick_free_ipv6_64([VCN_56], {SUBNET_64_0, SUBNET_64_1}),
            SUBNET_64_2)

    def test_falls_through_to_next_56_when_first_exhausted(self):
        from oci.network import _pick_free_ipv6_64
        used = {str(s) for s in ipaddress.IPv6Network(VCN_56).subnets(
            new_prefix=64)}
        self.assertEqual(
            _pick_free_ipv6_64([VCN_56, VCN_56_B], used),
            "2603:c020:800:200::/64")

    def test_none_when_all_exhausted_or_invalid(self):
        from oci.network import _pick_free_ipv6_64
        used = {str(s) for s in ipaddress.IPv6Network(VCN_56).subnets(
            new_prefix=64)}
        self.assertIsNone(_pick_free_ipv6_64([VCN_56], used))
        self.assertIsNone(_pick_free_ipv6_64([], set()))
        self.assertIsNone(_pick_free_ipv6_64(["not-an-ipv6"], set()))

    def test_has_ipv6_default_route(self):
        from oci.network import _has_ipv6_default_route
        self.assertFalse(_has_ipv6_default_route([]))
        self.assertFalse(_has_ipv6_default_route(
            [{"destination": "0.0.0.0/0",
              "destination-type": "CIDR_BLOCK"}]))
        self.assertTrue(_has_ipv6_default_route(
            [{"destination": "::/0", "destination-type": "CIDR_BLOCK"}]))


class TestEnsureIpv6ForSubnet(unittest.TestCase):
    def test_all_configured_skips_everything(self):
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True)
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertEqual(report["changed"], [])
        self.assertEqual(report["ipv6_cidr_block"], SUBNET_64_0)
        self.assertEqual(report["vcn_ipv6_cidr_block"], VCN_56)
        self.assertIsNone(report["error"])
        cli.sdk_add_ipv6_vcn_cidr.assert_not_called()
        cli.sdk_add_ipv6_subnet_cidr.assert_not_called()
        cli.sdk_update_route_table.assert_not_called()
        cli.sdk_create_internet_gateway.assert_not_called()
        # 第 4 层：安全列表已有 egress ::/0 规则 → 不 update。
        self.assertFalse(any("update" in call.args[0]
                             for call in cli.run.call_args_list))

    def test_security_list_missing_egress_gets_appended(self):
        # 第 4 层：安全列表缺 egress ::/0 → 追加一条，写后复核通过。
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True,
                               sl_egress_with_v6=False)
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["changed"], ["security-list-ipv6"])
        updates = [call for call in cli.run.call_args_list
                   if "update" in call.args[0]]
        self.assertEqual(len(updates), 1)
        args = updates[0].args[0]
        self.assertIn("--security-list-id", args)
        self.assertIn(FAKE_SL, args)
        idx = args.index("--egress-security-rules") + 1
        rules = json.loads(args[idx])
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["destination"], "::/0")
        self.assertEqual(rules[0]["destination-type"], "CIDR_BLOCK")
        self.assertEqual(rules[0]["protocol"], "all")
        self.assertFalse(rules[0]["is-stateless"])
        # update 只动 egress，不碰 ingress。
        self.assertNotIn("--ingress-security-rules", args)

    def test_security_list_keeps_existing_rules(self):
        # 已有 egress 规则原样保留、再追加 ::/0；已有 ingress 规则不动。
        ingress = [{"source": "0.0.0.0/0", "protocol": "6",
                    "tcp-options": {"destination-port-range": {
                        "min": 16789, "max": 16789}}}]
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True,
                               sl_egress_with_v6=False,
                               sl_ingress=ingress)
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"], report["error"])
        self.assertEqual(report["changed"], ["security-list-ipv6"])
        updates = [call for call in cli.run.call_args_list
                   if "update" in call.args[0]]
        self.assertEqual(len(updates), 1)
        args = updates[0].args[0]
        idx = args.index("--egress-security-rules") + 1
        rules = json.loads(args[idx])
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["destination"], "::/0")
        self.assertNotIn("--ingress-security-rules", args)

    def test_no_security_list_skips_with_note(self):
        # 子网未关联安全列表：记 note 跳过（可能走 NSG），不报错。
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True, sl_ids=())
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertEqual(report["changed"], [])
        self.assertTrue(any("未关联安全列表" in n for n in report["notes"]))
        cli.run.assert_not_called()

    def test_security_list_verify_failure_returns_error(self):
        # update 成功、但写后复核仍无 ::/0 规则：进 error，不算已改。
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True,
                               sl_egress_with_v6=False)

        def _run_stale(args, **kwargs):
            if list(args[:3]) == ["network", "security-list", "get"]:
                return {"data": _security_list(egress=[])}
            if list(args[:3]) == ["network", "security-list", "update"]:
                return {"data": _security_list(egress=[])}
            raise AssertionError(f"unexpected cli.run: {args}")

        cli.run.side_effect = _run_stale
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], [])
        self.assertIn("复核失败", report["error"])

    def test_has_ipv6_egress_rule(self):
        from oci.network import _has_ipv6_egress_rule
        self.assertTrue(_has_ipv6_egress_rule(
            [{"destination": "::/0", "protocol": "all"}]))
        self.assertTrue(_has_ipv6_egress_rule(
            [{"destination": "::/0", "protocol": "0"}]))
        self.assertFalse(_has_ipv6_egress_rule(
            [{"destination": "0.0.0.0/0", "protocol": "all"}]))
        self.assertFalse(_has_ipv6_egress_rule(
            [{"destination": "::/0", "protocol": "6"}]))
        self.assertFalse(_has_ipv6_egress_rule([]))
        self.assertFalse(_has_ipv6_egress_rule(None))

    def test_vcn_missing_ipv6_gets_gua_56(self):
        cli = _full_subnet_cli(vcn_blocks=(), subnet_ipv6=SUBNET_64_0,
                               route_with_v6=True)
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertEqual(report["changed"], ["vcn-ipv6"])
        self.assertEqual(report["vcn_ipv6_cidr_block"], VCN_56)
        cli.sdk_add_ipv6_vcn_cidr.assert_called_once_with(
            FAKE_VCN, region=None)
        cli.sdk_add_ipv6_subnet_cidr.assert_not_called()

    def test_subnet_missing_ipv6_picks_free_64(self):
        # VCN /56 里前两个 /64 已被其他子网占用，应取第三个。
        cli = _full_subnet_cli(subnet_ipv6=None, route_with_v6=True)
        cli.sdk_list_subnets.return_value = [
            _subnet(SUBNET_64_0), _subnet(SUBNET_64_1)]
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertIn("subnet-ipv6", report["changed"])
        cli.sdk_add_ipv6_subnet_cidr.assert_called_once_with(
            FAKE_SUBNET, SUBNET_64_2, region=None)
        self.assertEqual(report["ipv6_cidr_block"], SUBNET_64_2)

    def test_route_missing_default_uses_existing_igw(self):
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=False)
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertEqual(report["changed"], ["route-ipv6"])
        cli.sdk_create_internet_gateway.assert_not_called()
        cli.sdk_update_route_table.assert_called_once()
        # update_route_table(rt_id, new_rules, region=None)
        rules = cli.sdk_update_route_table.call_args[0][1]
        # 旧的 IPv4 默认路由必须原样保留，再追加 ::/0。
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0]["destination"], "0.0.0.0/0")
        self.assertEqual(rules[1]["destination"], "::/0")
        self.assertEqual(rules[1]["destination-type"], "CIDR_BLOCK")
        self.assertEqual(rules[1]["network-entity-id"], FAKE_IGW)
        self.assertEqual(rules[1]["route-type"], "STATIC")

    def test_no_igw_creates_one(self):
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=False, igws=[])
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        self.assertEqual(report["changed"],
                         ["internet-gateway", "route-ipv6"])
        cli.sdk_create_internet_gateway.assert_called_once_with(
            FAKE_COMPARTMENT, FAKE_VCN, display_name="igw-ipv6",
            region=None)
        cli.sdk_update_route_table.assert_called_once()

    def test_disabled_igw_is_not_reused(self):
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=False,
                               igws=[_igw(enabled=False)])
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertTrue(report["ok"])
        cli.sdk_create_internet_gateway.assert_called_once()

    def test_subnet_not_found_returns_error(self):
        cli = _mock_cli()
        cli.sdk_get_subnet.return_value = {}
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertFalse(report["ok"])
        self.assertIn("子网不存在", report["error"])
        cli.sdk_get_vcn.assert_not_called()

    def test_64_exhausted_returns_error(self):
        cli = _full_subnet_cli(subnet_ipv6=None, route_with_v6=True)
        used = {str(s) for s in ipaddress.IPv6Network(VCN_56).subnets(
            new_prefix=64)}
        cli.sdk_list_subnets.return_value = [
            dict(_subnet(), **{"ipv6-cidr-block": b}) for b in used]
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], [])
        self.assertIn("已全部被占用", report["error"])
        cli.sdk_add_ipv6_subnet_cidr.assert_not_called()

    def test_midway_failure_keeps_partial_progress(self):
        # 第 1 层已给 VCN 加了 /56，第 2 层抛错：报告要保留已改的层。
        cli = _full_subnet_cli(vcn_blocks=(), subnet_ipv6=None,
                               route_with_v6=True)
        cli.sdk_add_ipv6_subnet_cidr.side_effect = OCIError("boom")
        report = ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        self.assertFalse(report["ok"])
        self.assertEqual(report["changed"], ["vcn-ipv6"])
        self.assertIn("补齐子网 IPv6 失败", report["error"])
        self.assertIn("boom", report["error"])

    def test_uses_subnet_compartment_when_not_passed(self):
        cli = _full_subnet_cli(subnet_ipv6=SUBNET_64_0,
                               route_with_v6=False)
        ensure_ipv6_for_subnet(cli, FAKE_SUBNET)
        cli.sdk_list_internet_gateways.assert_called_once_with(
            FAKE_COMPARTMENT, vcn_id=FAKE_VCN, region=None)


class TestEnsureIpv6ForInstance(unittest.TestCase):
    def _instance_cli(self, ipv6s):
        cli = _mock_cli()
        cli.sdk_list_vnics.return_value = [
            {"id": FAKE_VNIC, "is-primary": True,
             "display-name": "vnic-1"}]
        cli.sdk_list_ipv6s.return_value = ipv6s
        cli.run.return_value = {"data": {"id": "ocid1.ipv6.oc1..xxxx",
                                         "ip-address": IPV6_ADDR}}
        return cli

    def test_existing_ipv6_returned_not_created(self):
        cli = self._instance_cli(
            [{"id": "ocid1.ipv6.oc1..xxxx", "ip-address": IPV6_ADDR,
              "lifecycle-state": "AVAILABLE"}])
        report = ensure_ipv6_for_instance(cli, FAKE_INSTANCE)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ipv6_address"], IPV6_ADDR)
        self.assertFalse(report["created"])
        self.assertEqual(report["vnic_id"], FAKE_VNIC)
        cli.run.assert_not_called()

    def test_no_ipv6_creates_one(self):
        cli = self._instance_cli([])
        report = ensure_ipv6_for_instance(cli, FAKE_INSTANCE)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ipv6_address"], IPV6_ADDR)
        self.assertTrue(report["created"])
        cli.run.assert_called_once_with(
            ["network", "ipv6", "create", "--vnic-id", FAKE_VNIC],
            region=None)

    def test_no_primary_vnic_returns_error(self):
        cli = _mock_cli()
        cli.sdk_list_vnics.return_value = []
        report = ensure_ipv6_for_instance(cli, FAKE_INSTANCE,
                                          timeout_seconds=0,
                                          interval_seconds=0)
        self.assertFalse(report["ok"])
        self.assertIn("没有主 VNIC", report["error"])
        cli.run.assert_not_called()

    def test_waits_for_primary_vnic_then_assigns(self):
        """主 VNIC 晚出现时轮询等待，不是一查不到就放弃（ddtest3 教训：
        创建后 2 秒去查就报“没有主 VNIC”，实例最后一直没拿到 IPv6）。"""
        cli = _mock_cli()
        cli.sdk_list_vnics.side_effect = [
            [],
            [],
            [{"id": FAKE_VNIC, "is-primary": True,
              "display-name": "vnic-1"}],
        ]
        cli.sdk_list_ipv6s.return_value = []
        cli.run.return_value = {"data": {"id": "ocid1.ipv6.oc1..xxxx",
                                         "ip-address": IPV6_ADDR}}
        report = ensure_ipv6_for_instance(cli, FAKE_INSTANCE,
                                          timeout_seconds=30,
                                          interval_seconds=0)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ipv6_address"], IPV6_ADDR)
        self.assertTrue(report["created"])
        self.assertEqual(cli.sdk_list_vnics.call_count, 3)

    def test_create_failure_returns_error(self):
        cli = self._instance_cli([])
        cli.run.side_effect = OCIError("quota exceeded")
        report = ensure_ipv6_for_instance(cli, FAKE_INSTANCE)
        self.assertFalse(report["ok"])
        self.assertIn("给实例分配 IPv6 失败", report["error"])
        self.assertIn("quota exceeded", report["error"])


class TestGetInstanceIpv6(unittest.TestCase):
    """get_instance_ipv6（只读）：延时开启时拿 VNIC 的 IPv6 当预期地址。"""

    def _instance_cli(self, ipv6s, vnics=None):
        cli = _mock_cli()
        cli.sdk_list_vnics.return_value = (
            vnics if vnics is not None else
            [{"id": FAKE_VNIC, "is-primary": True,
              "display-name": "vnic-1"}])
        cli.sdk_list_ipv6s.return_value = ipv6s
        return cli

    def test_returns_first_ipv6(self):
        from oci.network import get_instance_ipv6
        cli = self._instance_cli(
            [{"id": "ocid1.ipv6.oc1..xxxx", "ip-address": IPV6_ADDR,
              "lifecycle-state": "AVAILABLE"}])
        self.assertEqual(get_instance_ipv6(cli, FAKE_INSTANCE), IPV6_ADDR)

    def test_no_ipv6_returns_none(self):
        from oci.network import get_instance_ipv6
        cli = self._instance_cli([])
        self.assertIsNone(get_instance_ipv6(cli, FAKE_INSTANCE))

    def test_no_primary_vnic_returns_none(self):
        from oci.network import get_instance_ipv6
        cli = self._instance_cli([], vnics=[])
        self.assertIsNone(get_instance_ipv6(cli, FAKE_INSTANCE))

    def test_sdk_error_returns_none(self):
        # 读不到按无地址处理，不抛给调用方。
        from oci.network import get_instance_ipv6
        cli = self._instance_cli([])
        cli.sdk_list_vnics.side_effect = OCIError("boom")
        self.assertIsNone(get_instance_ipv6(cli, FAKE_INSTANCE))


class TestClientIpv6SdkMethods(unittest.TestCase):
    """client.py 新增的 VCN/子网/路由表/IGW SDK 方法（mock 服务客户端）。"""

    def setUp(self):
        self.cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
        self.svc = MagicMock()
        patcher = patch.object(OCIClient, "_sdk_service_client",
                               return_value=self.svc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _resp(self, data):
        return SimpleNamespace(data=data)

    def test_sdk_get_vcn(self):
        self.svc.get_vcn.return_value = self._resp(_vcn([VCN_56]))
        result = self.cli.sdk_get_vcn(FAKE_VCN)
        self.assertEqual(result["ipv6-cidr-blocks"], [VCN_56])
        self.svc.get_vcn.assert_called_once_with(FAKE_VCN)

    def test_sdk_get_subnet_and_route_table(self):
        self.svc.get_subnet.return_value = self._resp(_subnet())
        self.assertEqual(self.cli.sdk_get_subnet(FAKE_SUBNET)["id"],
                         FAKE_SUBNET)
        self.svc.get_route_table.return_value = self._resp(
            _route_table())
        self.assertEqual(
            self.cli.sdk_get_route_table(FAKE_RT)["route-rules"][0]
            ["destination"], "0.0.0.0/0")

    def test_sdk_list_subnets_filters_by_vcn(self):
        with patch.object(OCIClient, "_sdk_paginate",
                          return_value=[_subnet()]) as mock_page:
            result = self.cli.sdk_list_subnets(FAKE_COMPARTMENT,
                                               vcn_id=FAKE_VCN)
        self.assertEqual(len(result), 1)
        mock_page.assert_called_once_with(
            "network subnet list", self.svc.list_subnets,
            FAKE_COMPARTMENT, vcn_id=FAKE_VCN)

    def test_sdk_list_internet_gateways(self):
        with patch.object(OCIClient, "_sdk_paginate",
                          return_value=[_igw()]) as mock_page:
            result = self.cli.sdk_list_internet_gateways(
                FAKE_COMPARTMENT, vcn_id=FAKE_VCN)
        self.assertEqual(result[0]["id"], FAKE_IGW)
        mock_page.assert_called_once_with(
            "network internet-gateway list",
            self.svc.list_internet_gateways,
            FAKE_COMPARTMENT, vcn_id=FAKE_VCN)

    def test_sdk_add_ipv6_vcn_cidr_requests_gua_and_refreshes(self):
        self.svc.add_ipv6_vcn_cidr.return_value = self._resp(None)
        self.svc.get_vcn.return_value = self._resp(_vcn([VCN_56]))
        result = self.cli.sdk_add_ipv6_vcn_cidr(FAKE_VCN)
        self.assertEqual(result["ipv6-cidr-blocks"], [VCN_56])
        _, kwargs = self.svc.add_ipv6_vcn_cidr.call_args
        details = kwargs["add_vcn_ipv6_cidr_details"]
        self.assertTrue(details.is_oracle_gua_allocation_enabled)
        self.svc.get_vcn.assert_called_once_with(FAKE_VCN)

    def test_sdk_add_ipv6_subnet_cidr(self):
        self.svc.add_ipv6_subnet_cidr.return_value = self._resp(None)
        self.svc.get_subnet.return_value = self._resp(
            _subnet(SUBNET_64_2))
        result = self.cli.sdk_add_ipv6_subnet_cidr(FAKE_SUBNET,
                                                   SUBNET_64_2)
        self.assertEqual(result["ipv6-cidr-block"], SUBNET_64_2)
        _, kwargs = self.svc.add_ipv6_subnet_cidr.call_args
        details = kwargs["add_subnet_ipv6_cidr_details"]
        self.assertEqual(details.ipv6_cidr_block, SUBNET_64_2)

    def test_sdk_update_route_table_converts_rules(self):
        self.svc.update_route_table.return_value = self._resp(
            _route_table(True))
        rules = _route_table(True)["route-rules"]
        result = self.cli.sdk_update_route_table(FAKE_RT, rules)
        self.assertEqual(len(result["route-rules"]), 2)
        _, details = self.svc.update_route_table.call_args[0]
        self.assertEqual(details.route_rules[0].destination, "0.0.0.0/0")
        self.assertEqual(details.route_rules[0].destination_type,
                         "CIDR_BLOCK")
        self.assertEqual(details.route_rules[1].destination, "::/0")
        self.assertEqual(details.route_rules[1].network_entity_id,
                         FAKE_IGW)
        self.assertEqual(details.route_rules[1].route_type, "STATIC")

    def test_sdk_create_internet_gateway(self):
        self.svc.create_internet_gateway.return_value = self._resp(
            _igw())
        result = self.cli.sdk_create_internet_gateway(
            FAKE_COMPARTMENT, FAKE_VCN)
        self.assertEqual(result["id"], FAKE_IGW)
        (details,), _ = self.svc.create_internet_gateway.call_args
        self.assertEqual(details.compartment_id, FAKE_COMPARTMENT)
        self.assertEqual(details.vcn_id, FAKE_VCN)
        self.assertTrue(details.is_enabled)
        self.assertEqual(details.display_name, "igw-ipv6")


class TestCreateIpv6Validation(unittest.TestCase):
    """S6：create_ipv6 的 ip_address 先过 ipaddress.IPv6Address() 校验。"""

    def test_valid_ipv6_passes_to_cli(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"ip-address": IPV6_ADDR}}
        result = create_ipv6(cli, FAKE_VNIC, ip_address=IPV6_ADDR)
        self.assertEqual(result["ip-address"], IPV6_ADDR)
        args = cli.run.call_args[0][0]
        self.assertIn("--ip-address", args)
        self.assertIn(IPV6_ADDR, args)

    def test_invalid_ipv6_rejected_before_cli(self):
        cli = MagicMock()
        for bad in ("not-an-ip", "192.168.1.1", "2603::zzz",
                    "2603:c020:800:100::5/129"):
            with self.assertRaises(ValueError, msg=bad):
                create_ipv6(cli, FAKE_VNIC, ip_address=bad)
        cli.run.assert_not_called()

    def test_no_address_lets_oci_assign(self):
        cli = MagicMock()
        cli.run.return_value = {"data": {"ip-address": IPV6_ADDR}}
        result = create_ipv6(cli, FAKE_VNIC)
        self.assertEqual(result["ip-address"], IPV6_ADDR)
        self.assertNotIn("--ip-address", cli.run.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
