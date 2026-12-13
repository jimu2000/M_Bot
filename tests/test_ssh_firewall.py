#!/usr/bin/env python3
"""OCI SSH 端口防火墙同步测试（v2.39.0，全部 mock，不碰真实网络与 API）。

运行：python3 -m unittest tests.test_ssh_firewall -v

覆盖：安全列表全放通跳过、缺新端口时安全列表 update + NSG add、
旧端口单端口规则清理（安全列表滤掉 + NSG 按 id remove）、新端口
已放行时不动、update 报权限错时返回 missing_permission_denied、
NSG 全放通但安全列表不是、范围规则与其他来源规则不动、allow_fix
为 False 时只报 missing、不给实例也不给子网时 skipped。
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import AuthError, OCIError
from oci.ssh_firewall import sync_ssh_port_firewall

FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_SUBNET = "ocid1.subnet.oc1..xxxxxxxx"
FAKE_SL = "ocid1.securitylist.oc1..xxxxxxxx"
FAKE_SL2 = "ocid1.securitylist.oc1..yyyyyyyy"
FAKE_NSG = "ocid1.networksecuritygroup.oc1..xxxxxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..xxxxxxxx"

# 测试用端口（与任何真实部署端口无关，仅作新/旧端口参数）。
NEW_PORT = 22222
OLD_PORT = 22022


def _tcp_rule(port, source="0.0.0.0/0", rule_id=None, direction=None):
    rule = {"protocol": "6", "source": source,
            "tcp-options": {"destination-port-range": {"min": port,
                                                       "max": port}}}
    if rule_id is not None:
        rule["id"] = rule_id
    if direction is not None:
        rule["direction"] = direction
    return rule


def _tcp_range_rule(lo, hi, source="0.0.0.0/0", rule_id=None,
                    direction=None):
    rule = {"protocol": "6", "source": source,
            "tcp-options": {"destination-port-range": {"min": lo,
                                                       "max": hi}}}
    if rule_id is not None:
        rule["id"] = rule_id
    if direction is not None:
        rule["direction"] = direction
    return rule


class _FakeCli:
    """假 OCI CLI：run() 按命令返回预设 JSON 并记录调用；安全列表 / NSG
    的规则存在内存里，update/add/remove 真改状态，get/list 读出来。"""

    def __init__(self, sl_rules=None, nsg_rules=None, subnet=None,
                 vnics=None, fail_on=None):
        self.sl_rules = {k: [dict(r) for r in v]
                         for k, v in (sl_rules or {}).items()}
        self.nsg_rules = {k: [dict(r) for r in v]
                          for k, v in (nsg_rules or {}).items()}
        self.subnet = subnet or {
            "security-list-ids": list(self.sl_rules),
            "nsg-ids": list(self.nsg_rules)}
        self.vnics = vnics
        self.fail_on = fail_on or {}
        self.calls = []

    def sdk_list_vnics(self, instance_id, compartment_id=None, region=None):
        return self.vnics or []

    def sdk_get_subnet(self, subnet_id, region=None):
        return dict(self.subnet)

    def run(self, args):
        self.calls.append(list(args))
        for prefix, exc in self.fail_on.items():
            if tuple(args[:len(prefix)]) == tuple(prefix):
                raise exc
        if args[:3] == ["network", "security-list", "get"]:
            sl_id = args[args.index("--security-list-id") + 1]
            return {"data": {"ingress-security-rules":
                             [dict(r) for r in
                              self.sl_rules.get(sl_id, [])]}}
        if args[:3] == ["network", "security-list", "update"]:
            sl_id = args[args.index("--security-list-id") + 1]
            rules = json.loads(
                args[args.index("--ingress-security-rules") + 1])
            self.sl_rules[sl_id] = rules
            return {"data": {"id": sl_id}}
        if args[:4] == ["network", "nsg", "rules", "list"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            return {"data": [dict(r) for r in
                             self.nsg_rules.get(nsg_id, [])]}
        if args[:4] == ["network", "nsg", "rules", "add"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            rules = json.loads(args[args.index("--security-rules") + 1])
            self.nsg_rules.setdefault(nsg_id, []).extend(rules)
            return {"data": rules}
        if args[:4] == ["network", "nsg", "rules", "remove"]:
            nsg_id = args[args.index("--nsg-id") + 1]
            ids = json.loads(args[args.index("--security-rule-ids") + 1])
            self.nsg_rules[nsg_id] = [
                r for r in self.nsg_rules.get(nsg_id, [])
                if r.get("id") not in ids]
            return {"data": {}}
        raise AssertionError(f"unexpected cli.run: {args}")

    def calls_of(self, prefix):
        return [c for c in self.calls if c[:len(prefix)] == list(prefix)]


class SyncSshPortFirewallTest(unittest.TestCase):
    def test_nsg_rules_list_uses_all_pagination(self):
        """NSG 规则列表须带 --all 分页取全，漏页会误判端口未放行。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(NEW_PORT)]},
            nsg_rules={FAKE_NSG: [_tcp_rule(NEW_PORT, rule_id="r1",
                                            direction="INGRESS")]})
        sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        list_calls = cli.calls_of(["network", "nsg", "rules", "list"])
        self.assertTrue(list_calls)
        for call in list_calls:
            self.assertIn("--all", call)

    """sync_ssh_port_firewall：全放通跳过、补新端口、清旧端口、权限降级。"""

    def test_sl_all_open_protocol_all_skips_update(self):
        """a. 安全列表有 protocol "all" 规则 → 全放通，不调 update。"""
        cli = _FakeCli(sl_rules={FAKE_SL: [
            {"protocol": "all", "source": "0.0.0.0/0"}]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "allowed")
        self.assertTrue(result["allowed"])
        self.assertEqual(cli.calls_of(["network", "security-list",
                                       "update"]), [])
        self.assertEqual(result["skipped_all_open"],
                         [{"type": "security_list", "id": FAKE_SL}])
        self.assertFalse(result["fixed"])
        self.assertEqual(result["removed_old"], 0)

    def test_sl_all_open_tcp_range_and_no_options(self):
        """a 补充：TCP 目的端口 1–65535、无 tcp-options 的规则也算全放通。"""
        cli = _FakeCli(sl_rules={
            FAKE_SL: [_tcp_range_rule(1, 65535)],
            FAKE_SL2: [{"protocol": "6", "source": "0.0.0.0/0"}]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "allowed")
        self.assertEqual(cli.calls_of(["network", "security-list",
                                       "update"]), [])
        self.assertEqual(len(result["skipped_all_open"]), 2)

    def test_missing_new_port_adds_sl_and_nsg(self):
        """b. 新端口缺失 → 安全列表 update 被调且新规则在列表里、NSG add 被调。
        走 instance_id，覆盖主 VNIC → 子网的解析。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(22)]},
            nsg_rules={FAKE_NSG: [_tcp_rule(22, rule_id="ssh22-rule")]},
            vnics=[{"id": "ocid1.vnic.oc1..xxxxxxxx", "is-primary": True,
                    "subnet-id": FAKE_SUBNET, "nsg-ids": [FAKE_NSG]}])
        result = sync_ssh_port_firewall(
            cli, instance_id=FAKE_INSTANCE, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "fixed")
        self.assertTrue(result["allowed"])
        self.assertTrue(result["fixed"])
        updates = cli.calls_of(["network", "security-list", "update"])
        self.assertEqual(len(updates), 1)
        self.assertIn("--force", updates[0])
        sent = json.loads(
            updates[0][updates[0].index("--ingress-security-rules") + 1])
        self.assertTrue(any(
            r.get("tcp-options", {}).get("destination-port-range", {})
            .get("min") == NEW_PORT for r in sent))
        self.assertTrue(any(
            r.get("tcp-options", {}).get("destination-port-range", {})
            .get("min") == NEW_PORT for r in cli.sl_rules[FAKE_SL]))
        adds = cli.calls_of(["network", "nsg", "rules", "add"])
        self.assertEqual(len(adds), 1)
        added = json.loads(adds[0][adds[0].index("--security-rules") + 1])
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["direction"], "INGRESS")
        self.assertEqual(added[0]["tcp-options"]
                         ["destination-port-range"]["min"], NEW_PORT)
        self.assertEqual(added[0]["tcp-options"]
                         ["destination-port-range"]["max"], NEW_PORT)

    def test_old_port_rules_removed(self):
        """c. 旧端口单端口规则存在 → 安全列表里被滤掉、NSG remove 被调，
        removed_old 计数正确（安全列表 1 条 + NSG 1 条）。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(OLD_PORT), _tcp_rule(22),
                                _tcp_rule(NEW_PORT)]},
            nsg_rules={FAKE_NSG: [
                _tcp_rule(OLD_PORT, rule_id="old-nsg-rule",
                          direction="INGRESS"),
                _tcp_rule(NEW_PORT, rule_id="new-nsg-rule",
                          direction="INGRESS")]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "fixed")
        self.assertTrue(result["allowed"])
        self.assertEqual(result["removed_old"], 2)
        self.assertEqual(result["security_lists"][0]["removed_old"], 1)
        self.assertEqual(result["nsgs"][0]["removed_old"], 1)
        # 安全列表里旧端口规则已滤掉，其余规则还在。
        remaining = cli.sl_rules[FAKE_SL]
        self.assertFalse(any(
            r.get("tcp-options", {}).get("destination-port-range", {})
            .get("min") == OLD_PORT for r in remaining))
        self.assertEqual(len(remaining), 2)
        # NSG remove 按规则 id 删，只删旧端口那条。
        removes = cli.calls_of(["network", "nsg", "rules", "remove"])
        self.assertEqual(len(removes), 1)
        removed_ids = json.loads(
            removes[0][removes[0].index("--security-rule-ids") + 1])
        self.assertEqual(removed_ids, ["old-nsg-rule"])
        self.assertEqual([r.get("id") for r in cli.nsg_rules[FAKE_NSG]],
                         ["new-nsg-rule"])
        # 新端口本来就放行，不应再调 add。
        self.assertEqual(cli.calls_of(["network", "nsg", "rules", "add"]),
                         [])

    def test_new_port_already_allowed_no_changes(self):
        """d. 新端口已放行 → 不调 update/add/remove。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(NEW_PORT)]},
            nsg_rules={FAKE_NSG: [_tcp_rule(NEW_PORT, rule_id="new-rule",
                                            direction="INGRESS")]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "allowed")
        self.assertTrue(result["allowed"])
        self.assertEqual(cli.calls_of(["network", "security-list",
                                       "update"]), [])
        self.assertEqual(cli.calls_of(["network", "nsg", "rules", "add"]),
                         [])
        self.assertEqual(cli.calls_of(["network", "nsg", "rules",
                                       "remove"]), [])

    def test_update_permission_denied(self):
        """e. update 报 NotAuthorized → missing_permission_denied，不抛异常，
        警告写清缺失的策略语句并附待加规则。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(22)]},
            fail_on={("network", "security-list", "update"):
                     AuthError("NotAuthorizedOrNotFound: not authorized")})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "missing_permission_denied")
        self.assertFalse(result["allowed"])
        self.assertFalse(result["fixed"])
        self.assertIn("manage security-lists", result["warning"])
        self.assertIn("manage network-security-groups", result["warning"])
        self.assertIn(str(NEW_PORT), result["warning"])
        self.assertEqual(result["missing_rule"]["tcp-options"]
                         ["destination-port-range"]["min"], NEW_PORT)

    def test_update_403_permission_denied(self):
        """e 补充：update 报 403 文本错同样判权限不足，不抛异常。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(22)]},
            fail_on={("network", "security-list", "update"):
                     OCIError("Service error 403: Forbidden")})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "missing_permission_denied")
        self.assertFalse(result["allowed"])

    def test_nsg_all_open_sl_fixed(self):
        """f. NSG 全放通但安全列表不是 → 安全列表正常补、NSG 跳过。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [_tcp_rule(22)]},
            nsg_rules={FAKE_NSG: [
                {"protocol": "all", "source": "0.0.0.0/0",
                 "direction": "INGRESS", "id": "all-open-rule"}]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "fixed")
        self.assertTrue(result["allowed"])
        self.assertEqual(len(cli.calls_of(["network", "security-list",
                                           "update"])), 1)
        self.assertTrue(any(
            r.get("tcp-options", {}).get("destination-port-range", {})
            .get("min") == NEW_PORT for r in cli.sl_rules[FAKE_SL]))
        self.assertEqual(cli.calls_of(["network", "nsg", "rules", "add"]),
                         [])
        self.assertEqual(cli.calls_of(["network", "nsg", "rules",
                                       "remove"]), [])
        self.assertEqual(result["skipped_all_open"],
                         [{"type": "nsg", "id": FAKE_NSG}])

    def test_skipped_without_instance_or_subnet(self):
        """不给实例也不给子网 → skipped，明确说明未检查，不调任何 CLI。"""
        cli = _FakeCli(sl_rules={FAKE_SL: [_tcp_rule(NEW_PORT)]})
        result = sync_ssh_port_firewall(
            cli, new_port=NEW_PORT, old_port=OLD_PORT,
            compartment_id=FAKE_COMPARTMENT)
        self.assertFalse(result["checked"])
        self.assertEqual(result["status"], "skipped")
        self.assertIn("未检查", result["warning"])
        self.assertEqual(cli.calls, [])

    def test_old_port_range_and_other_source_rules_kept(self):
        """清理只删本模块形状的单端口规则：旧端口范围规则、其他来源的
        旧端口单端口规则一律不动。"""
        cli = _FakeCli(
            sl_rules={FAKE_SL: [
                _tcp_range_rule(OLD_PORT, OLD_PORT + 1),
                _tcp_rule(OLD_PORT, source="10.0.0.0/8"),
                _tcp_rule(NEW_PORT)]},
            nsg_rules={FAKE_NSG: [
                _tcp_range_rule(OLD_PORT, OLD_PORT + 1,
                                rule_id="old-range-rule",
                                direction="INGRESS"),
                _tcp_rule(NEW_PORT, rule_id="new-rule",
                          direction="INGRESS")]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(result["status"], "allowed")
        self.assertEqual(result["removed_old"], 0)
        self.assertEqual(cli.calls_of(["network", "security-list",
                                       "update"]), [])
        self.assertEqual(cli.calls_of(["network", "nsg", "rules",
                                       "remove"]), [])
        self.assertEqual(len(cli.sl_rules[FAKE_SL]), 3)
        self.assertEqual(len(cli.nsg_rules[FAKE_NSG]), 2)

    def test_missing_without_fix(self):
        """allow_fix 为 False 时只检查不改规则，缺规则返回 missing。"""
        cli = _FakeCli(sl_rules={FAKE_SL: [_tcp_rule(22)]})
        result = sync_ssh_port_firewall(
            cli, subnet_id=FAKE_SUBNET, new_port=NEW_PORT,
            old_port=OLD_PORT, compartment_id=FAKE_COMPARTMENT,
            allow_fix=False)
        self.assertEqual(result["status"], "missing")
        self.assertFalse(result["allowed"])
        self.assertEqual(result["missing_rule"]["tcp-options"]
                         ["destination-port-range"]["min"], NEW_PORT)
        self.assertEqual(cli.calls_of(["network", "security-list",
                                       "update"]), [])
        self.assertEqual(cli.sl_rules[FAKE_SL], [_tcp_rule(22)])


if __name__ == "__main__":
    unittest.main()
