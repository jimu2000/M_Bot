#!/usr/bin/env python3
"""防火墙 Web 编辑器（安全列表 / NSG 规则管理，v2.43.13）测试。

全部 mock，不碰真实 OCI API 与网络。测试数据只用占位符
（203.0.113.x、ocid1...xxxxxxxx），绝不出现真实 IP/OCID。

覆盖：
  - oci.firewall.validate_rule_input：合法规则成形；坏 CIDR/端口/
    协议/ICMP 组合/超长描述一律 ValueError。
  - describe_rule / rules_equal：中文摘要与规则内容比对。
  - list_firewall_for_instance：安全列表 + NSG 入方向规则、共享
    警告、只读（不调任何写操作）。
  - add_rule / delete_rule：安全列表整列表 update、NSG 按 id 增删、
    更新后复核失败抛错、删不存在的规则不写 OCI。
  - preview_allow / allow_port：一键放行只开单端口单来源、已放行
    时幂等不写、目标不在列表里报错。
  - no-auto-open：导入模块、只读调用、预览调用一律不产生任何
    OCI 写操作（update/add/remove）。
  - Web 路由（TestClient + 登录）：列表、加/删/放行的两步确认
    （未确认只返回预览、不写 OCI；确认后才写）、输入校验 400、
    未登录 401、防火墙页面渲染。

运行：python3 -m unittest tests.test_v24313_firewall -v
"""

import ast
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.client import OCIError
from oci.firewall import (
    ALLOW_SOURCE_ALL,
    SHARED_GROUP_WARNING,
    add_rule,
    allow_port,
    delete_rule,
    describe_rule,
    list_firewall_for_instance,
    normalize_rule,
    get_server_egress_ip,
    preview_allow,
    resolve_allow_source,
    rules_equal,
    validate_rule_input,
)
from tests.test_web_dns import TEST_PASSWORD
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import firewall as fw_routes

FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..xxxxxxxx"
FAKE_VCN = "ocid1.vcn.oc1..xxxxxxxx"
FAKE_SL = "ocid1.securitylist.oc1..xxxxxxxx"
FAKE_SL2 = "ocid1.securitylist.oc1..yyyyyyyy"
FAKE_NSG = "ocid1.networksecuritygroup.oc1..xxxxxxxx"
FAKE_VNIC = "ocid1.vnic.oc1..xxxxxxxx"

FAKE_IP = "203.0.113.10"
FAKE_SOURCE = "203.0.113.0/24"


def _tcp_rule(port, source="0.0.0.0/0", description="", rule_id=None,
              direction=None):
    rule = {"protocol": "6", "source": source,
            "source-type": "CIDR_BLOCK",
            "tcp-options": {"destination-port-range": {"min": port,
                                                       "max": port}}}
    if description:
        rule["description"] = description
    if rule_id is not None:
        rule["id"] = rule_id
    if direction is not None:
        rule["direction"] = direction
    return rule


class _FakeCli:
    """假 OCI CLI：run() 按命令返回预设数据并记录调用；安全列表 /
    NSG 的规则存在内存里，update/add/remove 真改状态，get/list
    读出来。no_persist=True 时 update/add/remove 不改状态（用于
    测更新后复核失败）。"""

    def __init__(self, sl_rules=None, nsg_rules=None, subnet=None,
                 vnics=None, no_persist=False):
        self.sl = {k: {"display-name": f"sl-{k[-4:]}",
                       "ingress": [dict(r) for r in v]}
                   for k, v in (sl_rules or {}).items()}
        self.nsg = {k: {"display-name": f"nsg-{k[-4:]}",
                        "rules": [dict(r) for r in v]}
                    for k, v in (nsg_rules or {}).items()}
        self.subnet = subnet if subnet is not None else {
            "id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
            "security-list-ids": list(self.sl),
            "nsg-ids": list(self.nsg)}
        self.vnics = vnics if vnics is not None else [{
            "id": FAKE_VNIC, "subnet-id": FAKE_SUBNET,
            "nsg-ids": list(self.nsg), "is-primary": True}]
        self.no_persist = no_persist
        self.calls = []
        self.region = "ap-singapore-1"
        self._nsg_seq = 100

    def sdk_list_vnics(self, instance_id, compartment_id=None,
                       region=None):
        return [dict(v) for v in self.vnics]

    def sdk_get_subnet(self, subnet_id, region=None):
        return dict(self.subnet)

    def run(self, args):
        self.calls.append(list(args))
        if args[:3] == ["network", "security-list", "get"]:
            sl_id = args[args.index("--security-list-id") + 1]
            sl = self.sl.get(sl_id, {"display-name": sl_id,
                                     "ingress": []})
            return {"data": {"id": sl_id,
                             "display-name": sl["display-name"],
                             "ingress-security-rules":
                                 [dict(r) for r in sl["ingress"]],
                             "egress-security-rules": []}}
        if args[:3] == ["network", "security-list", "update"]:
            sl_id = args[args.index("--security-list-id") + 1]
            rules = json.loads(
                args[args.index("--ingress-security-rules") + 1])
            if not self.no_persist:
                self.sl.setdefault(sl_id, {"display-name": sl_id,
                                           "ingress": []})
                self.sl[sl_id]["ingress"] = rules
            return {"data": {"id": sl_id}}
        if args[:3] == ["network", "nsg", "get"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            nsg = self.nsg.get(nsg_id, {"display-name": nsg_id,
                                        "rules": []})
            return {"data": {"id": nsg_id,
                             "display-name": nsg["display-name"]}}
        if args[:4] == ["network", "nsg", "rules", "list"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            nsg = self.nsg.get(nsg_id, {"display-name": nsg_id,
                                        "rules": []})
            return {"data": [dict(r) for r in nsg["rules"]]}
        if args[:4] == ["network", "nsg", "rules", "add"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            rules = json.loads(args[args.index("--security-rules") + 1])
            if not self.no_persist:
                nsg = self.nsg.setdefault(
                    nsg_id, {"display-name": nsg_id, "rules": []})
                for rule in rules:
                    self._nsg_seq += 1
                    stored = dict(rule)
                    stored.setdefault("id", f"rule-{self._nsg_seq}")
                    nsg["rules"].append(stored)
            return {"data": rules}
        if args[:4] == ["network", "nsg", "rules", "remove"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            ids = json.loads(args[args.index("--security-rule-ids") + 1])
            if not self.no_persist:
                nsg = self.nsg.get(nsg_id)
                if nsg is not None:
                    nsg["rules"] = [r for r in nsg["rules"]
                                    if r.get("id") not in ids]
            return {"data": {}}
        raise AssertionError(f"unexpected cli.run: {args}")

    def write_calls(self):
        """OCI 写操作调用（security-list update / nsg rules add/remove）。"""
        writes = []
        for call in self.calls:
            if call[:3] == ["network", "security-list", "update"]:
                writes.append(call)
            elif call[:4] in (["network", "nsg", "rules", "add"],
                              ["network", "nsg", "rules", "remove"]):
                writes.append(call)
        return writes


def _default_cli(**kwargs):
    """默认假客户端：一个安全列表（已有 22 端口规则）+ 一个 NSG
    （已有 80 端口规则），都在同一子网。kwargs 可覆盖 sl_rules /
    nsg_rules / subnet / vnics / no_persist。"""
    kwargs.setdefault(
        "sl_rules", {FAKE_SL: [_tcp_rule(22, description="SSH")]})
    kwargs.setdefault(
        "nsg_rules", {FAKE_NSG: [_tcp_rule(80, description="HTTP",
                                          rule_id="rule-1",
                                          direction="INGRESS")]})
    return _FakeCli(**kwargs)


class ValidateRuleTests(unittest.TestCase):
    """validate_rule_input：成形与各类非法输入。"""

    def test_tcp_single_port(self):
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="0.0.0.0/0",
                                   description="SSH")
        self.assertEqual(rule["protocol"], "6")
        self.assertEqual(rule["source"], "0.0.0.0/0")
        self.assertEqual(rule["tcp-options"]["destination-port-range"],
                         {"min": 22, "max": 22})
        self.assertEqual(rule["description"], "SSH")
        self.assertFalse(rule["is-stateless"])

    def test_bare_ip_source_gets_32(self):
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source=FAKE_IP)
        self.assertEqual(rule["source"], f"{FAKE_IP}/32")

    def test_bare_ipv6_source_gets_128(self):
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="2001:db8::1")
        self.assertEqual(rule["source"], "2001:db8::1/128")

    def test_udp_range(self):
        rule = validate_rule_input("UDP", port_min=1000, port_max=2000,
                                   source=FAKE_SOURCE)
        self.assertEqual(rule["protocol"], "17")
        self.assertEqual(rule["udp-options"]["destination-port-range"],
                         {"min": 1000, "max": 2000})

    def test_icmp_type_code(self):
        rule = validate_rule_input("icmp", source="0.0.0.0/0",
                                   icmp_type=8, icmp_code=0)
        self.assertEqual(rule["protocol"], "1")
        self.assertEqual(rule["icmp-options"], {"type": 8, "code": 0})
        self.assertNotIn("tcp-options", rule)

    def test_all_protocol(self):
        rule = validate_rule_input("all", source="0.0.0.0/0")
        self.assertEqual(rule["protocol"], "all")
        self.assertNotIn("tcp-options", rule)

    def test_bad_cidr_rejected(self):
        for bad in ("999.1.1.0/24", "not-an-ip", "203.0.113.0/33",
                    "203.0.113.0/-1", ""):
            with self.assertRaises(ValueError, msg=bad):
                validate_rule_input("tcp", port_min=22, port_max=22,
                                    source=bad)

    def test_bad_port_rejected(self):
        for lo, hi in ((0, 22), (22, 65536), (8080, 80), (22, 22.5)):
            with self.assertRaises(ValueError, msg=f"{lo}-{hi}"):
                validate_rule_input("tcp", port_min=lo, port_max=hi,
                                    source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            validate_rule_input("tcp", source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            validate_rule_input("tcp", port_min=22, source="0.0.0.0/0")

    def test_bad_protocol_rejected(self):
        with self.assertRaises(ValueError):
            validate_rule_input("sctp", port_min=22, port_max=22,
                                source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            validate_rule_input("", port_min=22, port_max=22,
                                source="0.0.0.0/0")

    def test_icmp_with_port_rejected(self):
        with self.assertRaises(ValueError):
            validate_rule_input("icmp", port_min=8, port_max=8,
                                source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            validate_rule_input("icmp", source="0.0.0.0/0",
                                icmp_type=256)
        with self.assertRaises(ValueError):
            validate_rule_input("icmp", source="0.0.0.0/0",
                                icmp_code=-1)

    def test_all_with_port_rejected(self):
        with self.assertRaises(ValueError):
            validate_rule_input("all", port_min=1, port_max=2,
                                source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            validate_rule_input("all", source="0.0.0.0/0",
                                icmp_type=8)

    def test_description_too_long_rejected(self):
        with self.assertRaises(ValueError):
            validate_rule_input("tcp", port_min=22, port_max=22,
                                source="0.0.0.0/0",
                                description="x" * 256)

    def test_stateless_must_be_bool(self):
        with self.assertRaises(ValueError):
            validate_rule_input("tcp", port_min=22, port_max=22,
                                source="0.0.0.0/0", stateless="yes")

    def test_require_ports_false_allows_portless_tcp(self):
        rule = validate_rule_input("tcp", source="0.0.0.0/0",
                                   require_ports=False)
        self.assertEqual(rule["protocol"], "6")
        self.assertNotIn("tcp-options", rule)


class DescribeAndEqualTests(unittest.TestCase):
    """describe_rule 中文摘要；rules_equal 内容比对。"""

    def test_describe_tcp_single(self):
        text = describe_rule(validate_rule_input(
            "tcp", port_min=22, port_max=22, source="0.0.0.0/0",
            description="SSH"))
        self.assertIn("TCP", text)
        self.assertIn("22", text)
        self.assertIn("0.0.0.0/0", text)
        self.assertIn("SSH", text)

    def test_describe_range_and_icmp_and_all(self):
        self.assertIn("1000-2000", describe_rule(validate_rule_input(
            "udp", port_min=1000, port_max=2000,
            source=FAKE_SOURCE)))
        icmp = describe_rule(validate_rule_input(
            "icmp", source="0.0.0.0/0", icmp_type=8, icmp_code=0))
        self.assertIn("ICMP", icmp)
        self.assertIn("8", icmp)
        self.assertIn("全部端口", describe_rule(validate_rule_input(
            "all", source="0.0.0.0/0")))

    def test_rules_equal_ignores_key_order_and_missing_desc(self):
        a = _tcp_rule(22, description="SSH")
        b = {"tcp-options": {"destination-port-range": {"max": 22,
                                                        "min": 22}},
             "source-type": "CIDR_BLOCK", "source": "0.0.0.0/0",
             "protocol": "6", "description": "SSH"}
        self.assertTrue(rules_equal(a, b))
        self.assertTrue(rules_equal(_tcp_rule(22), _tcp_rule(22)))
        self.assertFalse(rules_equal(_tcp_rule(22), _tcp_rule(2222)))
        self.assertFalse(rules_equal(_tcp_rule(22),
                                     _tcp_rule(22, source=FAKE_SOURCE)))

    def test_normalize_rule(self):
        norm = normalize_rule(_tcp_rule(22, description="SSH",
                                        rule_id="rule-9",
                                        direction="INGRESS"))
        self.assertEqual(norm["protocol"], "tcp")
        self.assertEqual((norm["port_min"], norm["port_max"]), (22, 22))
        self.assertEqual(norm["id"], "rule-9")
        self.assertIn("22", norm["summary"])


class ListFirewallTests(unittest.TestCase):
    """list_firewall_for_instance：列表、共享警告、只读。"""

    def test_lists_security_list_and_nsg(self):
        cli = _default_cli()
        data = list_firewall_for_instance(cli, FAKE_INSTANCE,
                                          compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(data["instance_id"], FAKE_INSTANCE)
        self.assertEqual(data["subnet_id"], FAKE_SUBNET)
        self.assertEqual(len(data["security_lists"]), 1)
        self.assertEqual(data["security_lists"][0]["id"], FAKE_SL)
        self.assertEqual(len(data["security_lists"][0]["ingress_rules"]),
                         1)
        self.assertEqual(
            data["security_lists"][0]["ingress_rules"][0]["port_min"], 22)
        self.assertEqual(len(data["nsgs"]), 1)
        self.assertEqual(data["nsgs"][0]["ingress_rules"][0]["port_min"],
                         80)
        self.assertIn("共享", data["shared_warning"])
        self.assertEqual(data["shared_warning"], SHARED_GROUP_WARNING)

    def test_list_is_read_only(self):
        cli = _default_cli()
        list_firewall_for_instance(cli, FAKE_INSTANCE,
                                   compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(cli.write_calls(), [])

    def test_no_vnic_raises(self):
        cli = _default_cli(vnics=[])
        with self.assertRaises(ValueError):
            list_firewall_for_instance(cli, FAKE_INSTANCE,
                                       compartment_id=FAKE_COMPARTMENT)

    def test_vnic_nsg_ids_preferred_over_subnet(self):
        cli = _default_cli(
            vnics=[{"id": FAKE_VNIC, "subnet-id": FAKE_SUBNET,
                    "nsg-ids": [FAKE_NSG], "is-primary": True}],
            subnet={"id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
                    "security-list-ids": [FAKE_SL],
                    "nsg-ids": []})
        data = list_firewall_for_instance(cli, FAKE_INSTANCE)
        self.assertEqual(len(data["nsgs"]), 1)

    def test_subnet_nsg_ids_fallback(self):
        cli = _default_cli(
            vnics=[{"id": FAKE_VNIC, "subnet-id": FAKE_SUBNET,
                    "nsg-ids": [], "is-primary": True}],
            subnet={"id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
                    "security-list-ids": [FAKE_SL],
                    "nsg-ids": [FAKE_NSG]})
        data = list_firewall_for_instance(cli, FAKE_INSTANCE)
        self.assertEqual(len(data["nsgs"]), 1)

    def test_no_targets_returns_empty_lists(self):
        cli = _default_cli(
            subnet={"id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
                    "security-list-ids": [], "nsg-ids": []},
            vnics=[{"id": FAKE_VNIC, "subnet-id": FAKE_SUBNET,
                    "nsg-ids": [], "is-primary": True}])
        data = list_firewall_for_instance(cli, FAKE_INSTANCE)
        self.assertEqual(data["security_lists"], [])
        self.assertEqual(data["nsgs"], [])


class AddDeleteRuleTests(unittest.TestCase):
    """add_rule / delete_rule：增删与复核。"""

    def test_add_to_security_list(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        result = add_rule(cli, target_type="security_list",
                          target_id=FAKE_SL, rule=rule)
        self.assertEqual(result["rule"]["port_min"], 443)
        self.assertEqual(len(cli.write_calls()), 1)
        self.assertEqual(len(cli.sl[FAKE_SL]["ingress"]), 2)

    def test_add_to_nsg_sets_ingress_direction(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        result = add_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                          rule=rule)
        self.assertEqual(result["rule"]["port_min"], 443)
        self.assertIsNotNone(result["rule"]["id"])
        stored = cli.nsg[FAKE_NSG]["rules"][-1]
        self.assertEqual(stored["direction"], "INGRESS")

    def test_add_bad_target_type_no_write(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            add_rule(cli, target_type="firewall", target_id=FAKE_SL,
                     rule=rule)
        self.assertEqual(cli.write_calls(), [])

    def test_add_verify_failure_raises(self):
        cli = _default_cli(no_persist=True)
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        with self.assertRaises(OCIError):
            add_rule(cli, target_type="security_list",
                     target_id=FAKE_SL, rule=rule)

    def test_delete_from_security_list_keeps_others(self):
        cli = _default_cli(sl_rules={
            FAKE_SL: [_tcp_rule(22, description="SSH"),
                      _tcp_rule(80, description="HTTP")]})
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="0.0.0.0/0",
                                   description="SSH")
        result = delete_rule(cli, target_type="security_list",
                             target_id=FAKE_SL, rule=rule)
        self.assertEqual(result["removed"], 1)
        remaining = cli.sl[FAKE_SL]["ingress"]
        self.assertEqual(len(remaining), 1)
        self.assertEqual(
            remaining[0]["tcp-options"]["destination-port-range"]["min"],
            80)

    def test_delete_missing_rule_no_write(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=9999, port_max=9999,
                                   source="0.0.0.0/0")
        with self.assertRaises(ValueError):
            delete_rule(cli, target_type="security_list",
                        target_id=FAKE_SL, rule=rule)
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(len(cli.sl[FAKE_SL]["ingress"]), 1)

    def test_delete_from_nsg_by_id(self):
        cli = _default_cli()
        result = delete_rule(cli, target_type="nsg",
                             target_id=FAKE_NSG, rule_id="rule-1")
        self.assertEqual(result["removed"], 1)
        self.assertEqual(cli.nsg[FAKE_NSG]["rules"], [])

    def test_delete_nsg_without_rule_id(self):
        cli = _default_cli()
        with self.assertRaises(ValueError):
            delete_rule(cli, target_type="nsg", target_id=FAKE_NSG)
        self.assertEqual(cli.write_calls(), [])

    def test_delete_security_list_without_rule(self):
        cli = _default_cli()
        with self.assertRaises(ValueError):
            delete_rule(cli, target_type="security_list",
                        target_id=FAKE_SL)
        self.assertEqual(cli.write_calls(), [])

    def test_delete_portless_tcp_rule(self):
        """无端口范围的 TCP 规则（= 全部 TCP 端口）也能按原样匹配删掉。"""
        cli = _default_cli(sl_rules={
            FAKE_SL: [{"protocol": "6", "source": "0.0.0.0/0",
                       "source-type": "CIDR_BLOCK"}]})
        rule = validate_rule_input("tcp", source="0.0.0.0/0",
                                   require_ports=False)
        result = delete_rule(cli, target_type="security_list",
                             target_id=FAKE_SL, rule=rule)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(cli.sl[FAKE_SL]["ingress"], [])


class FirewallAuditRegressionTests(unittest.TestCase):
    """审计回归：CLI 白名单 / NSG 分页 / 查重 / 只删一条 / ICMPv6。"""

    def test_cli_whitelist_covers_all_cli_run_flags(self):
        """扫描生产代码里 cli.run/run_raw/run_text 字面量 flag，
        必须全在 oci.client 白名单内（漏一个运行时就被校验拒绝，
        如 --security-rule-ids / --egress-security-rules 曾漏）。"""
        from oci.client import (_CLI_BOOL_FLAGS, _CLI_VALUE_FLAGS,
                                _validate_cli_args)
        self.assertIn("--security-rule-ids", _CLI_VALUE_FLAGS)
        self.assertIn("--egress-security-rules", _CLI_VALUE_FLAGS)
        # 两条真实命令形状须过校验（值是 JSON，不以 - 开头）。
        _validate_cli_args(["network", "nsg", "rules", "remove",
                            "--nsg-id", FAKE_NSG,
                            "--security-rule-ids", '["rule-1"]'])
        _validate_cli_args(["network", "security-list", "update",
                            "--security-list-id", FAKE_SL,
                            "--egress-security-rules", "[]", "--force"])
        allowed = _CLI_VALUE_FLAGS | _CLI_BOOL_FLAGS
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))

        def literal_flags(node):
            if isinstance(node, (ast.List, ast.Tuple)):
                for elt in node.elts:
                    yield from literal_flags(elt)
            elif isinstance(node, ast.BinOp) and isinstance(
                    node.op, ast.Add):
                yield from literal_flags(node.left)
                yield from literal_flags(node.right)
            elif isinstance(node, ast.Constant) and isinstance(
                    node.value, str) and node.value.startswith("--"):
                yield node.value.partition("=")[0]

        missing = {}
        for dirname in ("oci", "web", "tgbot", "scripts"):
            for dirpath, _dirs, files in os.walk(
                    os.path.join(root, dirname)):
                if "__pycache__" in dirpath:
                    continue
                for name in files:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, name)
                    with open(path, encoding="utf-8") as fh:
                        tree = ast.parse(fh.read(), filename=path)
                    for node in ast.walk(tree):
                        if not (isinstance(node, ast.Call)
                                and isinstance(node.func,
                                               ast.Attribute)
                                and node.func.attr in (
                                    "run", "run_raw", "run_text")
                                and isinstance(node.func.value,
                                               ast.Name)
                                and node.func.value.id == "cli"
                                and node.args):
                            continue
                        for flag in literal_flags(node.args[0]):
                            if flag not in allowed:
                                missing.setdefault(flag, []).append(
                                    f"{os.path.relpath(path, root)}"
                                    f":{node.lineno}")
        self.assertEqual(missing, {})

    def test_nsg_rules_list_uses_all_pagination(self):
        cli = _default_cli()
        list_firewall_for_instance(cli, FAKE_INSTANCE,
                                   compartment_id=FAKE_COMPARTMENT)
        list_calls = [c for c in cli.calls
                      if c[:4] == ["network", "nsg", "rules", "list"]]
        self.assertTrue(list_calls)
        for call in list_calls:
            self.assertIn("--all", call)

    def test_add_duplicate_security_list_already_exists_no_write(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="0.0.0.0/0",
                                   description="SSH")
        result = add_rule(cli, target_type="security_list",
                          target_id=FAKE_SL, rule=rule)
        self.assertTrue(result["already_exists"])
        self.assertEqual(result["rule"]["port_min"], 22)
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(len(cli.sl[FAKE_SL]["ingress"]), 1)

    def test_add_duplicate_nsg_already_exists_no_write(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=80, port_max=80,
                                   source="0.0.0.0/0",
                                   description="HTTP")
        result = add_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                          rule=rule)
        self.assertTrue(result["already_exists"])
        self.assertEqual(result["rule"]["id"], "rule-1")
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(len(cli.nsg[FAKE_NSG]["rules"]), 1)

    def test_add_new_rule_already_exists_false(self):
        cli = _default_cli()
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        result = add_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                          rule=rule)
        self.assertFalse(result["already_exists"])

    def test_add_nsg_verify_count_failure_raises(self):
        cli = _default_cli(no_persist=True)
        rule = validate_rule_input("tcp", port_min=443, port_max=443,
                                   source="0.0.0.0/0")
        with self.assertRaises(OCIError):
            add_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                     rule=rule)

    def test_delete_security_list_only_one_duplicate(self):
        dup = _tcp_rule(22, description="SSH")
        cli = _default_cli(sl_rules={
            FAKE_SL: [dict(dup), dict(dup),
                      _tcp_rule(80, description="HTTP")]})
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="0.0.0.0/0",
                                   description="SSH")
        result = delete_rule(cli, target_type="security_list",
                             target_id=FAKE_SL, rule=rule)
        self.assertEqual(result["removed"], 1)
        remaining = cli.sl[FAKE_SL]["ingress"]
        self.assertEqual(len(remaining), 2)
        self.assertEqual(
            sum(1 for r in remaining if rules_equal(r, rule)), 1)

    def test_delete_nsg_missing_id_no_write(self):
        cli = _default_cli()
        with self.assertRaises(ValueError):
            delete_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                        rule_id="rule-missing")
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(len(cli.nsg[FAKE_NSG]["rules"]), 1)

    def test_delete_verify_count_failure_raises(self):
        # update/remove 不落盘时条数没 -1，复核必须报错（SL 与 NSG）。
        cli = _default_cli(no_persist=True)
        rule = validate_rule_input("tcp", port_min=22, port_max=22,
                                   source="0.0.0.0/0",
                                   description="SSH")
        with self.assertRaises(OCIError):
            delete_rule(cli, target_type="security_list",
                        target_id=FAKE_SL, rule=rule)
        with self.assertRaises(OCIError):
            delete_rule(cli, target_type="nsg", target_id=FAKE_NSG,
                        rule_id="rule-1")

    def test_icmp_protocol_by_source_family(self):
        v4 = validate_rule_input("icmp", source="0.0.0.0/0",
                                 icmp_type=8, icmp_code=0)
        self.assertEqual(v4["protocol"], "1")
        v6 = validate_rule_input("icmp", source="::/0",
                                 icmp_type=128, icmp_code=0)
        self.assertEqual(v6["protocol"], "58")
        self.assertEqual(v6["source"], "::/0")
        bare_v6 = validate_rule_input("icmp", source="2001:db8::1")
        self.assertEqual(bare_v6["protocol"], "58")
        self.assertEqual(bare_v6["source"], "2001:db8::1/128")
        # 展示层：58 仍是 icmp，摘要写 ICMPv6；与协议 1 不相等。
        norm = normalize_rule(v6)
        self.assertEqual(norm["protocol"], "icmp")
        self.assertEqual(norm["protocol_value"], "58")
        self.assertIn("ICMPv6", describe_rule(v6))
        self.assertFalse(rules_equal(v6, dict(v6, protocol="1")))

    def test_delete_icmpv6_rule_matches_protocol_58(self):
        stored = {"protocol": "58", "source": "::/0",
                  "source-type": "CIDR_BLOCK",
                  "icmp-options": {"type": 128, "code": 0}}
        cli = _default_cli(sl_rules={FAKE_SL: [stored]})
        rule = validate_rule_input("icmp", source="::/0",
                                   icmp_type=128, icmp_code=0)
        result = delete_rule(cli, target_type="security_list",
                             target_id=FAKE_SL, rule=rule)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(cli.sl[FAKE_SL]["ingress"], [])


class AllowPortTests(unittest.TestCase):
    """preview_allow / allow_port：一键放行。"""

    def test_preview_is_read_only(self):
        cli = _default_cli()
        preview = preview_allow(cli, instance_id=FAKE_INSTANCE, port=8080,
                                source=FAKE_IP,
                                compartment_id=FAKE_COMPARTMENT)
        self.assertFalse(preview["already_allowed"])
        self.assertEqual(preview["target_type"], "security_list")
        self.assertEqual(preview["target_id"], FAKE_SL)
        self.assertEqual(preview["rule"]["protocol"], "6")
        self.assertEqual(preview["rule"]["source"], f"{FAKE_IP}/32")
        self.assertEqual(
            preview["rule"]["tcp-options"]["destination-port-range"],
            {"min": 8080, "max": 8080})
        self.assertEqual(cli.write_calls(), [])

    def test_allow_adds_single_port_single_source(self):
        cli = _default_cli()
        result = allow_port(cli, instance_id=FAKE_INSTANCE, port=8080,
                            source=FAKE_IP,
                            compartment_id=FAKE_COMPARTMENT)
        self.assertFalse(result["already_allowed"])
        self.assertEqual(result["target_id"], FAKE_SL)
        added = cli.sl[FAKE_SL]["ingress"][-1]
        self.assertEqual(added["protocol"], "6")
        self.assertEqual(added["source"], f"{FAKE_IP}/32")
        self.assertEqual(
            added["tcp-options"]["destination-port-range"],
            {"min": 8080, "max": 8080})
        self.assertIn("8080", added["description"])

    def test_allow_already_allowed_is_idempotent(self):
        cli = _default_cli()
        result = allow_port(cli, instance_id=FAKE_INSTANCE, port=22,
                            source="0.0.0.0/0",
                            compartment_id=FAKE_COMPARTMENT)
        self.assertTrue(result["already_allowed"])
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(len(cli.sl[FAKE_SL]["ingress"]), 1)

    def test_allow_covered_by_all_open_rule(self):
        cli = _default_cli(sl_rules={
            FAKE_SL: [{"protocol": "all", "source": "0.0.0.0/0",
                       "source-type": "CIDR_BLOCK"}]})
        result = allow_port(cli, instance_id=FAKE_INSTANCE, port=22,
                            source=FAKE_IP,
                            compartment_id=FAKE_COMPARTMENT)
        self.assertTrue(result["already_allowed"])
        self.assertEqual(cli.write_calls(), [])

    def test_allow_explicit_nsg_target(self):
        cli = _default_cli()
        result = allow_port(cli, instance_id=FAKE_INSTANCE, port=8443,
                            source=FAKE_IP, target_type="nsg",
                            target_id=FAKE_NSG,
                            compartment_id=FAKE_COMPARTMENT)
        self.assertFalse(result["already_allowed"])
        self.assertEqual(result["target_type"], "nsg")
        self.assertEqual(len(cli.nsg[FAKE_NSG]["rules"]), 2)

    def test_allow_unknown_target_rejected(self):
        cli = _default_cli()
        with self.assertRaises(ValueError):
            allow_port(cli, instance_id=FAKE_INSTANCE, port=8080,
                       source=FAKE_IP, target_type="nsg",
                       target_id="ocid1.networksecuritygroup.oc1..zzzzzzzz",
                       compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(cli.write_calls(), [])

    def test_allow_bad_port_rejected(self):
        cli = _default_cli()
        for bad in (0, 65536, "8080"):
            with self.assertRaises(ValueError, msg=str(bad)):
                allow_port(cli, instance_id=FAKE_INSTANCE, port=bad,
                           source=FAKE_IP,
                           compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(cli.write_calls(), [])

    def test_allow_no_targets_rejected(self):
        cli = _default_cli(
            subnet={"id": FAKE_SUBNET, "vcn-id": FAKE_VCN,
                    "security-list-ids": [], "nsg-ids": []},
            vnics=[{"id": FAKE_VNIC, "subnet-id": FAKE_SUBNET,
                    "nsg-ids": [], "is-primary": True}])
        with self.assertRaises(ValueError):
            allow_port(cli, instance_id=FAKE_INSTANCE, port=8080,
                       source=FAKE_IP, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(cli.write_calls(), [])


class ResolveAllowSourceTests(unittest.TestCase):
    """resolve_allow_source：一键放行来源四选一。"""

    def test_browser_uses_client_ip(self):
        self.assertEqual(
            resolve_allow_source("browser", client_ip="203.0.113.10"),
            "203.0.113.10/32")

    def test_browser_without_client_ip_400(self):
        with self.assertRaises(ValueError):
            resolve_allow_source("browser", client_ip=None)

    def test_all_is_open_cidr(self):
        self.assertEqual(resolve_allow_source("all"), ALLOW_SOURCE_ALL)

    def test_server_uses_given_ip(self):
        self.assertEqual(
            resolve_allow_source("server", server_ip="203.0.113.99"),
            "203.0.113.99/32")

    def test_server_resolves_egress_ip(self):
        with patch("oci.firewall.get_server_egress_ip",
                   return_value="203.0.113.99"):
            self.assertEqual(resolve_allow_source("server"),
                             "203.0.113.99/32")

    def test_custom_requires_cidr(self):
        with self.assertRaises(ValueError):
            resolve_allow_source("custom", source="")
        self.assertEqual(
            resolve_allow_source("custom", source="203.0.113.0/24"),
            "203.0.113.0/24")

    def test_legacy_no_kind_with_source_is_custom(self):
        self.assertEqual(
            resolve_allow_source(None, source="203.0.113.10"),
            "203.0.113.10/32")

    def test_legacy_no_kind_no_source_is_browser(self):
        self.assertEqual(
            resolve_allow_source(None, client_ip="203.0.113.10"),
            "203.0.113.10/32")

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            resolve_allow_source("bogus", source="203.0.113.0/24")

    def test_get_server_egress_ip_tries_next_service(self):
        """第一个回显服务失败时换下一个；都失败才抛错。"""
        import io

        class _Resp:
            def __init__(self, text):
                self._text = text

            def read(self):
                return self._text.encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        calls = []

        def _urlopen(request, timeout=None):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise OSError("down")
            return _Resp("203.0.113.99\n")

        with patch("oci.firewall.urllib.request.urlopen",
                   side_effect=_urlopen):
            self.assertEqual(get_server_egress_ip(), "203.0.113.99")
        self.assertEqual(len(calls), 2)

        def _urlopen_all_down(request, timeout=None):
            raise OSError("down")

        with patch("oci.firewall.urllib.request.urlopen",
                   side_effect=_urlopen_all_down):
            with self.assertRaises(ValueError):
                get_server_egress_ip()


class NoAutoOpenTests(unittest.TestCase):
    """没有代码路径会在导入 / 只读调用时自动开端口。"""

    def test_read_only_calls_never_write(self):
        cli = _default_cli()
        list_firewall_for_instance(cli, FAKE_INSTANCE,
                                   compartment_id=FAKE_COMPARTMENT)
        preview_allow(cli, instance_id=FAKE_INSTANCE, port=8080,
                      source=FAKE_IP, compartment_id=FAKE_COMPARTMENT)
        validate_rule_input("tcp", port_min=22, port_max=22,
                            source="0.0.0.0/0")
        describe_rule(_tcp_rule(22))
        self.assertEqual(cli.write_calls(), [])
        self.assertEqual(cli.calls, [
            c for c in cli.calls
            if c[:3] != ["network", "security-list", "update"]
            and c[:4] not in (["network", "nsg", "rules", "add"],
                              ["network", "nsg", "rules", "remove"])])


# ================= Web 路由 =================

class WebFirewallTestCase(unittest.TestCase):
    """Web API 测试基类：建 app、登录、mock OCI。"""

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
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.cli = _default_cli()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        self._profile_patch = patch.object(
            fw_routes, "resolve_profile",
            return_value=(self.cli, FAKE_COMPARTMENT))
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)

    def _add_body(self, **overrides):
        body = {"target_type": "security_list", "target_id": FAKE_SL,
                "protocol": "tcp", "port_min": 443, "port_max": 443,
                "source": "0.0.0.0/0", "description": "HTTPS"}
        body.update(overrides)
        return body


class TestWebFirewallList(WebFirewallTestCase):
    """GET /api/firewall/instances/{id}。"""

    def test_list_ok(self):
        r = self.client.get(f"/api/firewall/instances/{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["security_lists"]), 1)
        self.assertEqual(len(body["nsgs"]), 1)
        self.assertEqual(
            body["security_lists"][0]["ingress_rules"][0]["port_min"], 22)
        self.assertIn("共享", body["shared_warning"])

    def test_list_unauthorized(self):
        anon = TestClient(self.app)
        r = anon.get(f"/api/firewall/instances/{FAKE_INSTANCE}")
        self.assertEqual(r.status_code, 401)

    def test_firewall_page_renders(self):
        r = self.client.get("/firewall")
        self.assertEqual(r.status_code, 200)
        self.assertIn("防火墙", r.text)
        self.assertIn("共享", r.text)
        self.assertIn("/static/js/firewall.js", r.text)


class TestWebFirewallAdd(WebFirewallTestCase):
    """POST /api/firewall/rules：两步确认。"""

    def test_preview_without_confirmed_writes_nothing(self):
        r = self.client.post("/api/firewall/rules",
                             json=self._add_body())
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        self.assertIn("443", body["preview"]["summary"])
        self.assertIn("0.0.0.0/0", body["preview"]["summary"])
        self.assertIn("共享", body["preview"]["shared_warning"])
        self.assertEqual(self.cli.write_calls(), [])
        self.assertEqual(len(self.cli.sl[FAKE_SL]["ingress"]), 1)

    def test_confirmed_add_writes(self):
        r = self.client.post("/api/firewall/rules",
                             json=self._add_body(confirmed=True))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["added"]["port_min"], 443)
        self.assertIn("共享", body["shared_warning"])
        self.assertEqual(len(self.cli.write_calls()), 1)
        self.assertEqual(len(self.cli.sl[FAKE_SL]["ingress"]), 2)

    def test_bad_cidr_400_no_write(self):
        r = self.client.post(
            "/api/firewall/rules",
            json=self._add_body(source="999.1.1.0/24", confirmed=True))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])

    def test_bad_port_400_no_write(self):
        r = self.client.post(
            "/api/firewall/rules",
            json=self._add_body(port_min=0, port_max=22, confirmed=True))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])

    def test_bad_protocol_400_no_write(self):
        r = self.client.post(
            "/api/firewall/rules",
            json=self._add_body(protocol="sctp", confirmed=True))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])


class TestWebFirewallDelete(WebFirewallTestCase):
    """POST /api/firewall/rules/delete：两步确认。"""

    def _delete_body(self, **overrides):
        body = {"target_type": "security_list", "target_id": FAKE_SL,
                "rule": {"protocol": "tcp", "port_min": 22, "port_max": 22,
                         "source": "0.0.0.0/0", "description": "SSH",
                         "is_stateless": False}}
        body.update(overrides)
        return body

    def test_preview_without_confirmed_writes_nothing(self):
        r = self.client.post("/api/firewall/rules/delete",
                             json=self._delete_body())
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        self.assertIn("22", body["preview"]["summary"])
        self.assertIn("共享", body["preview"]["shared_warning"])
        self.assertEqual(self.cli.write_calls(), [])
        self.assertEqual(len(self.cli.sl[FAKE_SL]["ingress"]), 1)

    def test_confirmed_delete_writes(self):
        r = self.client.post("/api/firewall/rules/delete",
                             json=self._delete_body(confirmed=True))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["removed"], 1)
        self.assertEqual(self.cli.sl[FAKE_SL]["ingress"], [])

    def test_delete_nsg_by_id(self):
        r = self.client.post(
            "/api/firewall/rules/delete",
            json={"target_type": "nsg", "target_id": FAKE_NSG,
                  "rule_id": "rule-1",
                  "rule": {"protocol": "tcp", "port_min": 80,
                           "port_max": 80, "source": "0.0.0.0/0",
                           "description": "HTTP", "is_stateless": False},
                  "confirmed": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(self.cli.nsg[FAKE_NSG]["rules"], [])

    def test_delete_missing_rule_400_no_write(self):
        body = self._delete_body(confirmed=True)
        body["rule"]["port_min"] = 9999
        body["rule"]["port_max"] = 9999
        r = self.client.post("/api/firewall/rules/delete", json=body)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])


class TestWebFirewallAllow(WebFirewallTestCase):
    """POST /api/firewall/allow：一键放行两步确认。"""

    def _allow_body(self, **overrides):
        body = {"instance_id": FAKE_INSTANCE, "port": 8080,
                "source": f"{FAKE_IP}/32"}
        body.update(overrides)
        return body

    def test_preview_without_confirmed_writes_nothing(self):
        r = self.client.post("/api/firewall/allow",
                             json=self._allow_body())
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        self.assertIn("8080", body["preview"]["summary"])
        self.assertIn(f"{FAKE_IP}/32", body["preview"]["summary"])
        self.assertFalse(body["already_allowed"])
        self.assertIn("共享", body["preview"]["shared_warning"])
        self.assertEqual(self.cli.write_calls(), [])

    def test_confirmed_allow_writes_once(self):
        r = self.client.post("/api/firewall/allow",
                             json=self._allow_body(confirmed=True))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["already_allowed"])
        self.assertEqual(body["rule"]["port_min"], 8080)
        self.assertEqual(len(self.cli.sl[FAKE_SL]["ingress"]), 2)

    def test_second_allow_is_already_allowed(self):
        self.client.post("/api/firewall/allow",
                         json=self._allow_body(confirmed=True))
        writes = len(self.cli.write_calls())
        r = self.client.post("/api/firewall/allow",
                             json=self._allow_body(confirmed=True))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["already_allowed"])
        self.assertEqual(len(self.cli.write_calls()), writes)
        self.assertEqual(len(self.cli.sl[FAKE_SL]["ingress"]), 2)

    def test_allow_default_source_uses_client_ip(self):
        with patch.object(fw_routes, "get_client_ip",
                          return_value=FAKE_IP):
            r = self.client.post(
                "/api/firewall/allow",
                json={"instance_id": FAKE_INSTANCE, "port": 8080})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        self.assertIn(f"{FAKE_IP}/32", body["preview"]["summary"])

    def test_allow_bad_port_400_no_write(self):
        r = self.client.post(
            "/api/firewall/allow",
            json=self._allow_body(port=70000, confirmed=True))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])

    def test_allow_source_kind_all_preview_warns(self):
        r = self.client.post(
            "/api/firewall/allow",
            json={"instance_id": FAKE_INSTANCE, "port": 8080,
                  "source_kind": "all"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["needs_confirm"])
        self.assertEqual(body["source_kind"], "all")
        self.assertEqual(body["resolved_source"], "0.0.0.0/0")
        self.assertIn("0.0.0.0/0", body["preview"]["summary"])
        self.assertIn("全网", body["preview"]["wide_open_warning"])
        self.assertEqual(self.cli.write_calls(), [])

    def test_allow_source_kind_all_confirmed_writes_open_rule(self):
        r = self.client.post(
            "/api/firewall/allow",
            json={"instance_id": FAKE_INSTANCE, "port": 8080,
                  "source_kind": "all", "confirmed": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["rule"]["source"], "0.0.0.0/0")
        self.assertEqual(r.json()["resolved_source"], "0.0.0.0/0")

    def test_allow_source_kind_server_resolves_egress_ip(self):
        with patch("oci.firewall.get_server_egress_ip",
                   return_value="203.0.113.99"):
            r = self.client.post(
                "/api/firewall/allow",
                json={"instance_id": FAKE_INSTANCE, "port": 8080,
                      "source_kind": "server"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["source_kind"], "server")
        self.assertEqual(body["resolved_source"], "203.0.113.99/32")
        self.assertIn("203.0.113.99/32", body["preview"]["summary"])

    def test_allow_source_kind_custom_requires_cidr(self):
        r = self.client.post(
            "/api/firewall/allow",
            json={"instance_id": FAKE_INSTANCE, "port": 8080,
                  "source_kind": "custom"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])

    def test_allow_source_kind_custom_preview(self):
        r = self.client.post(
            "/api/firewall/allow",
            json={"instance_id": FAKE_INSTANCE, "port": 8080,
                  "source_kind": "custom", "source": "203.0.113.0/24"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["source_kind"], "custom")
        self.assertEqual(body["resolved_source"], "203.0.113.0/24")

    def test_allow_source_kind_browser_explicit(self):
        with patch.object(fw_routes, "get_client_ip",
                          return_value=FAKE_IP):
            r = self.client.post(
                "/api/firewall/allow",
                json={"instance_id": FAKE_INSTANCE, "port": 8080,
                      "source_kind": "browser"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["source_kind"], "browser")
        self.assertEqual(body["resolved_source"], f"{FAKE_IP}/32")

    def test_allow_source_kind_invalid_400(self):
        r = self.client.post(
            "/api/firewall/allow",
            json={"instance_id": FAKE_INSTANCE, "port": 8080,
                  "source_kind": "bogus"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.write_calls(), [])

    def test_allow_unauthorized(self):
        anon = TestClient(self.app)
        anon.headers.update({"Origin": "http://testserver"})
        r = anon.post("/api/firewall/allow",
                      json=self._allow_body(confirmed=True))
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.cli.write_calls(), [])


if __name__ == "__main__":
    unittest.main()
