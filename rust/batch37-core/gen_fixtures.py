#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch37_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

VNICS = [
    {"id": "vnic-1", "display-name": "a", "public-ip": "203.0.113.1",
     "private-ip": "10.0.0.1", "is-primary": False, "extra": "x"},
    {"id": "vnic-2", "display-name": "b", "public-ip": "203.0.113.2",
     "private-ip": "10.0.0.2", "is-primary": True}]
add("vnics", "simplify_vnics", {"items": VNICS})
add("vnics-empty", "simplify_vnics", {"items": []})
add("vnics-nondict", "simplify_vnics", {"items": [None, {"id": "vnic-3"}]})
add("vnics-nonlist", "simplify_vnics", {"items": None})
add("pubip-primary", "public_ip_of", {"vnics": VNICS})
add("pubip-none-primary", "public_ip_of",
    {"vnics": [{"is-primary": False, "public-ip": "203.0.113.1"}]})
add("pubip-primary-noip", "public_ip_of",
    {"vnics": [{"is-primary": True},
               {"is-primary": True, "public-ip": "203.0.113.9"}]})
add("pubip-empty", "public_ip_of", {"vnics": []})

PUBS = [
    {"id": "ip-1", "ip-address": "203.0.113.1", "lifetime": "RESERVED",
     "lifecycle-state": "AVAILABLE", "assigned-entity-id": None,
     "display-name": "r1"},
    {"id": "ip-2", "ip-address": "203.0.113.2", "lifetime": "RESERVED",
     "lifecycle-state": "ASSIGNED", "assigned-entity-id": "vnic-1",
     "display-name": "r2"},
    {"id": "ip-3", "ip-address": "203.0.113.3", "lifetime": "EPHEMERAL",
     "lifecycle-state": "ASSIGNED", "assigned-entity-id": "vnic-2",
     "display-name": "e1"},
    {"id": "ip-4", "lifetime": "reserved", "assigned-entity-id": ""}]
add("publics", "simplify_public_ips", {"items": PUBS})
add("unbound", "unbound_reserved", {"items": PUBS})
add("unbound-empty", "unbound_reserved", {"items": []})
add("privates", "simplify_private_ips", {"items": [
    {"id": "pip-1", "ip-address": "10.0.0.1", "is-primary": True,
     "display-name": "p1", "extra": 1},
    {"id": "pip-2", "ip-address": "10.0.0.2", "is-primary": False}]})

add("primary-hit", "primary_of",
    {"items": VNICS, "kind": "instance", "id_value": "inst-1"})
add("primary-miss-instance", "primary_of",
    {"items": [{"is-primary": False}], "kind": "instance",
     "id_value": "inst-1"})
add("primary-miss-vnic", "primary_of",
    {"items": [], "kind": "vnic", "id_value": "vnic-9"})
add("primary-unknown-kind", "primary_of",
    {"items": [], "kind": "other", "id_value": "inst-2"})

add("ipv6-first", "instance_ipv6",
    {"items": [{"ip-address": ""}, {"ip-address": "2001:db8::1"},
               {"ip-address": "2001:db8::2"}]})
add("ipv6-none", "instance_ipv6", {"items": [None, {}]})
add("ipv6-nonlist", "instance_ipv6", {"items": None})

for i, rules in enumerate([
        [{"destination": "::/0"}],
        [{"destination": "::/0", "destination-type": "CIDR_BLOCK"}],
        [{"destination": "::/0", "destination-type": "SERVICE_CIDR_BLOCK"}],
        [{"destination": "2001:db8::/32"}],
        [{"destination": "::/0", "destination-type": ""}],
        []]):
    add(f"route-{i}", "has_default_ipv6_route", {"rules": rules})
for i, rules in enumerate([
        [{"destination": "::/0", "protocol": "all"}],
        [{"destination": "::/0", "protocol": "0"}],
        [{"destination": "::/0", "protocol": 0}],
        [{"destination": "::/0", "protocol": False}],
        [{"destination": "::/0", "protocol": "6"}],
        [{"destination": "0.0.0.0/0", "protocol": "all"}],
        [{"destination": "::/0"}]]):
    add(f"egress-{i}", "has_ipv6_egress", {"rules": rules})
add("egress-protocol-false", "has_ipv6_egress",
    {"rules": [{"destination": "::/0", "protocol": False}]})

for i, (vcn, used) in enumerate([
        (["2001:db8::/64"], []),
        (["2001:db8::/63"], ["2001:db8::/64"]),
        (["2001:db8::/63"], ["2001:0db8:0000:0000::/64",
                              "2001:db8:0:1::/64"]),
        (["2001:db8::/64"], ["2001:db8::/64"]),
        (["bad", "203.0.113.0/24", "2001:db8::/65", "2001:db9::/64"], []),
        (["2001:db8::1/64"], []),
        (["2001:db8:1::/48"], ["2001:db8:1::/64", "garbage"]),
        ([], []),
        (["::/64"], []),
        (["2001:db8::/62"], ["2001:db8::/64", "2001:db8:0:1::/64",
                              "2001:db8:0:2::/64"])]):
    add(f"pick64-{i}", "pick_free_64",
        {"vcn_blocks": vcn, "used_blocks": used})

for i, (ip, prefix) in enumerate([
        ("203.0.113.7", None),
        ("203.0.113.7", ""),
        ("203.0.113.7", "  "),
        ("203.0.113.7", "203"),
        ("203.0.113.7", "203.0.113"),
        ("203.0.113.7", "203.0.114"),
        ("203.0.113.7", "203.0.113."),
        ("203.0.113.7", "203.0.113.7"),
        ("203.0.113.7", "203.0.113.0/24"),
        ("203.0.114.7", "203.0.113.0/24"),
        ("203.0.113.7", "203.0.113.99/24"),
        ("2001:db8::1", "2001:db8::/32"),
        ("2001:db9::1", "2001:db8::/32"),
        ("2001:db8::1", "203.0.113.0/24"),
        ("203.0.113.7", "2001:db8::/32"),
        ("203.0.113.7", "203.0.999"),
        ("203.0.113.7", "203.0.abc"),
        ("203.0.113.7", "203.0.113.7.1"),
        ("203.0.113.7", "999.0.0.0/24"),
        ("203.0.113.7", "203.0.113.0/33"),
        ("not-an-ip", "203.0.113"),
        ("not-an-ip", "203.0.113.0/24"),
        ("2001:db8::1", "203.0"),
        ("203.0.113.7", 203),
        ("203.0.113.7", True),
        ("203.0.113.7", ["203"]),
        ("203.0.113.7", " 203.0.113 "),
        ("203.0.113.7", "203.0.113.0/255.255.255.0"),
        ("203.0.113.7", "0203.0.113")]):
    add(f"prefix-{i}", "ip_matches_prefix", {"ip": ip, "prefix": prefix})

for i, (vnic, ip) in enumerate([
        ("vnic-1", "2001:db8::5"),
        ("vnic-1", None),
        ("vnic-1", ""),
        ("vnic-1", "203.0.113.1"),
        ("vnic-1", "2001:db8::g"),
        ("vnic-1", "::ffff:192.0.2.1"),
        ("vnic-1", "fe80::1%eth0")]):
    add(f"v6create-{i}", "validate_ipv6_create",
        {"vnic_id": vnic, "ip": ip})

add("attach", "attach_public_ips", {
    "instances": [
        {"id": "inst-1", "lifecycle-state": "RUNNING",
         "display-name": "a"},
        {"id": "inst-2", "lifecycle-state": "TERMINATED"},
        {"id": "inst-3", "lifecycle-state": "terminating"},
        {"id": "inst-4", "lifecycle-state": "STOPPED",
         "public-ip": "203.0.113.99"},
        {"lifecycle-state": "RUNNING"},
        {"id": "inst-5", "lifecycle-state": "PROVISIONING"}],
    "results": {"inst-1": "203.0.113.1", "inst-2": "203.0.113.2",
                "inst-4": "203.0.113.4"}})
add("attach-empty", "attach_public_ips",
    {"instances": [], "results": {}})
add("attach-nonmap", "attach_public_ips", {
    "instances": [{"id": "inst-1", "lifecycle-state": "RUNNING"}],
    "results": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(cases)} fixtures")
