#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch37_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch37-core"
random.seed(37)
OPS = ["simplify_vnics", "public_ip_of", "simplify_public_ips",
       "unbound_reserved", "simplify_private_ips", "primary_of",
       "instance_ipv6", "has_default_ipv6_route", "has_ipv6_egress",
       "pick_free_64", "ip_matches_prefix", "validate_ipv6_create",
       "attach_public_ips"]
BOOLS = [True, False, None, 1, 0, ""]
IPS4 = ["203.0.113.1", "203.0.113.2", "198.51.100.7", None, ""]
IPS6 = ["2001:db8::1", "2001:db8:0:1::5", "fe80::1", None, ""]


def vnic(i):
    return {"id": f"vnic-{i}", "display-name": f"n{i}",
            "public-ip": random.choice(IPS4),
            "private-ip": f"10.0.0.{i}",
            "is-primary": random.choice(BOOLS)}


def pub(i):
    return {"id": f"ip-{i}", "ip-address": random.choice(IPS4),
            "lifetime": random.choice(["RESERVED", "EPHEMERAL", None]),
            "lifecycle-state": random.choice(["AVAILABLE", "ASSIGNED"]),
            "assigned-entity-id": random.choice([None, "", "vnic-1"]),
            "display-name": f"r{i}"}


def gen(op):
    n = random.randint(0, 4)
    if op in ("simplify_vnics", "primary_of"):
        inp = {"items": [vnic(i) for i in range(n)]}
        if op == "primary_of":
            inp.update(kind=random.choice(["instance", "vnic", "x"]),
                       id_value=random.choice(["inst-1", "vnic-9", None]))
        return inp
    if op == "public_ip_of":
        return {"vnics": [vnic(i) for i in range(n)]}
    if op in ("simplify_public_ips", "unbound_reserved"):
        return {"items": [pub(i) for i in range(n)]}
    if op == "simplify_private_ips":
        return {"items": [{"id": f"pip-{i}",
                           "ip-address": f"10.0.0.{i}",
                           "is-primary": random.choice(BOOLS),
                           "display-name": f"p{i}"} for i in range(n)]}
    if op == "instance_ipv6":
        return {"items": [{"ip-address": random.choice(IPS6)}
                          for _ in range(n)]}
    if op in ("has_default_ipv6_route", "has_ipv6_egress"):
        return {"rules": [{
            "destination": random.choice(
                ["::/0", "0.0.0.0/0", "2001:db8::/32", None]),
            "destination-type": random.choice(
                [None, "", "CIDR_BLOCK", "SERVICE_CIDR_BLOCK"]),
            "protocol": random.choice(
                ["all", "0", 0, False, "6", None, 6])}
            for _ in range(n)]}
    if op == "pick_free_64":
        blocks = ["2001:db8::/64", "2001:db8::/63", "2001:db8:1::/48",
                  "2001:db9::/64", "bad", "203.0.113.0/24",
                  "2001:db8::/65", "::/64", "2001:0db8::/64"]
        return {"vcn_blocks": [random.choice(blocks)
                               for _ in range(random.randint(0, 3))],
                "used_blocks": [random.choice(blocks + ["garbage"])
                                for _ in range(random.randint(0, 3))]}
    if op == "ip_matches_prefix":
        return {"ip": random.choice(
                    IPS4[:3] + IPS6[:3] + ["not-an-ip", "999.1.1.1"]),
                "prefix": random.choice(
                    [None, "", "203", "203.0.113", "203.0.114",
                     "203.0.113.0/24", "2001:db8::/32", "203.0.999",
                     "203.0.abc", "203.0.113.7.1", "999.0.0.0/24",
                     "203.0.113.", 203, True, " 198.51.100 "])}
    if op == "validate_ipv6_create":
        return {"vnic_id": random.choice(["vnic-1", "vnic-2", None]),
                "ip": random.choice(IPS6 + ["203.0.113.1", "bad::g",
                                            "::ffff:192.0.2.1"])}
    instances = [{"id": f"inst-{i}",
                  "lifecycle-state": random.choice(
                      ["RUNNING", "STOPPED", "TERMINATED", "TERMINATING",
                       "terminating", None])} for i in range(n)]
    return {"instances": instances,
            "results": {f"inst-{i}": f"203.0.113.{i}"
                        for i in range(random.randint(0, 4))}}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
