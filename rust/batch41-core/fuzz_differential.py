#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch41_pure_spec import dispatch, AMD64_SPEC, ARM64_SPEC
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch41-core"
random.seed(41)
OPS = ["sftp_address", "arch_file_spec", "shape_arch",
       "verify_file_decision", "is_tcp_failure", "connect_decision",
       "parse_ufw", "system_firewall_decision", "fix_command",
       "missing_ingress_rule", "port_range_covers", "rule_allows_port",
       "is_permission_error", "sftp_constants"]
STRS = ["", " ", "arm64", "AARCH64", "x86_64", "VM.Standard.A1.Flex",
        "VM.Standard.E5.Flex", "VM.Standard.E2.1.Micro",
        "VM.Standard.Optimized3.Flex", "XE5", "E5X", "A1 E3", "junk",
        "Status: active", "Status: inactive",
        "16789/tcp ALLOW Anywhere", "22/tcp ALLOW Anywhere",
        "running", "tcp dport 16789 accept",
        "-A INPUT -p tcp --dport 16789 -j ACCEPT",
        "NotAuthorizedOrNotFound", "NotAuthenticated", "OutOfCapacity"]
VALS = STRS + [None, 0, 1, 42, True, False, 2.5, [], ["a"], {}]
PORTS = [16789, 22, 443, 0, 65535]


def rand_node(depth=0):
    kind = random.choice(
        ["ConnectionRefusedError", "TimeoutError", "ConnectionResetError",
         "ConnectionAbortedError", "OSError", "ValueError",
         "ExceptionGroup", None])
    node = {"kind": kind}
    if kind == "OSError":
        node["errno"] = random.choice(
            [111, 110, 113, 101, 112, 100, 104, 103, 13, None, 111.0])
    if depth < 2 and random.random() < 0.4:
        node["errors"] = {
            k: [rand_node(depth + 1)]
            for k in random.sample(["a", "b", "c"], random.randint(1, 2))}
    return node


def rand_rule():
    rule = {}
    if random.random() < 0.9:
        rule["protocol"] = random.choice(["6", "all", "17", 6, 6.0, None])
    if random.random() < 0.9:
        rule["source"] = random.choice(
            ["0.0.0.0/0", "0.0.0.0", "198.51.100.0/24", "", None])
    if random.random() < 0.7:
        rng = {}
        if random.random() < 0.8:
            rng["min"] = random.choice([0, 22, 16789, "16780", "x", None])
        if random.random() < 0.8:
            rng["max"] = random.choice([22, 16789, 65535, "16799", "y"])
        rule["tcp-options"] = {"destination-port-range": rng}
    return rule


def gen(op):
    if op == "sftp_address":
        return {"host": random.choice(["203.0.113.7", "198.51.100.9", None]),
                "port": random.choice(PORTS + [None]),
                "remote_dir": random.choice([None, "", "/root/sftp-rescue",
                                             "/srv/x"])}
    if op in ("arch_file_spec", "shape_arch"):
        return {"value": random.choice(VALS)}
    if op == "verify_file_decision":
        spec = random.choice([AMD64_SPEC, ARM64_SPEC, None, {}])
        return {"spec": spec,
                "actual_size": random.choice(
                    [1197056, 1198080, 1, None, 1197056.0]),
                "actual_sha": random.choice(
                    [AMD64_SPEC["sha256"], ARM64_SPEC["sha256"], "x", None])}
    if op == "is_tcp_failure":
        return {"chain": [rand_node() for _ in range(random.randint(0, 3))]}
    if op == "connect_decision":
        ports = random.sample(PORTS, random.randint(0, 3))
        results = [{"success": random.choice([True, False]),
                    "tcp": random.choice([True, False]),
                    "error": random.choice(["refused", "timeout", "auth",
                                            None])}
                   for _ in ports]
        return {"host": "203.0.113.7", "ports": ports, "results": results}
    if op == "parse_ufw":
        return {"out": random.choice(VALS), "port": random.choice(PORTS)}
    if op == "system_firewall_decision":
        def entry():
            return {"rc": random.choice([0, 1, None]),
                    "out": random.choice(STRS)}
        return {"port": random.choice(PORTS),
                "results": {k: entry() for k in
                            ["ufw", "firewalld_state", "firewalld_query",
                             "nft", "iptables"]
                            if random.random() < 0.8}}
    if op == "fix_command":
        return {"manager": random.choice(
                    ["ufw", "firewalld", "iptables", "nft", None]),
                "port": random.choice(PORTS)}
    if op == "missing_ingress_rule":
        return {"port": random.choice(PORTS)}
    if op in ("port_range_covers", "rule_allows_port"):
        return {"rule": rand_rule(), "port": random.choice(PORTS)}
    if op == "is_permission_error":
        return {"kind": random.choice(["AuthError", "OCIError", None]),
                "raw": random.choice(STRS),
                "text": random.choice(STRS)}
    return {}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.returncode, p.stdout.strip()[:300],
                  "expected", str(expected)[:300])
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
