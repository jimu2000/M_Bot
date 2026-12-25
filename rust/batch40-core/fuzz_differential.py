#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch40_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch40-core"
random.seed(40)
OPS = ["panel_security_list_id", "panel_region", "in_allowlist",
       "error_packet", "dispatch_packet", "rrq_decision", "data_packets",
       "default_state", "merge_state", "record_history", "is_expired",
       "ufw_active", "ufw_already_allowed", "tftp_constants"]
STRS = ["", " ", "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaafake",
        "ocid1.securitylist.oc1..xxxxxxxx", "ocid1.subnet.oc1.x.y",
        "203.0.113.7", "198.51.100.7", "2001:db8::5", "fe80::1%eth0",
        "junk", "Status: active", "Status: inactive",
        "69/udp ALLOW Anywhere", "69/udp DENY Anywhere"]
VALS = STRS + [None, 0, 1, 42, True, False, 2.5, [], ["a"], {}]
IPS = ["203.0.113.7", "203.0.114.7", "198.51.100.7", "2001:db8::5",
       "2001:db8:1::5", "fe80::1%eth0", "999.0.0.1", "010.0.0.1", None, 42]
NETS = ["203.0.113.0/24", "203.0.113.7", "203.0.113.0/255.255.255.0",
        "2001:db8::/64", "0.0.0.0/0", "junk", "203.0.113.0/33", None, 42]
ISOS = ["2026-12-25T00:00:00Z", "2026-12-25T08:00:00+08:00",
        "2026-12-24 23:00:00", "2026-12-25T00:00:00.500Z",
        "2026-02-29T00:00:00Z", "2024-02-29T12:00:00Z", "junk", None,
        "2026-12-25", "2026-13-01T00:00:00Z"]


def rand_bytes(n=None):
    return [random.randint(0, 255)
            for _ in range(n if n is not None else random.randint(0, 20))]


def gen(op):
    if op in ("panel_security_list_id", "panel_region"):
        return {"value": random.choice(VALS)}
    if op == "in_allowlist":
        return {"ip": random.choice(IPS),
                "allowlist": random.choice(
                    [[random.choice(NETS) for _ in range(random.randint(0, 3))],
                     None, "x"])}
    if op == "error_packet":
        return {"code": random.choice([0, 1, 4, 255, 65535, 65536, -1, None]),
                "message": random.choice(STRS)}
    if op == "dispatch_packet":
        head = random.choice([[0, 1], [0, 2], [0, 3], [0, 4], [1, 0], []])
        return {"data": random.choice([head + rand_bytes(), None, "x"])}
    if op == "rrq_decision":
        name = random.choice([b"netboot.xyz.efi", b"netboot.xyz-arm64.efi",
                              b"evil.efi", b"", b"\xff\xfe"])
        mode = random.choice([b"octet", b"OCTET", b"netascii", b""])
        data = [0, 1] + list(name) + [0] + list(mode) + [0]
        return {"data": data, "client_ip": random.choice(IPS),
                "allowlist": [random.choice(NETS)
                              for _ in range(random.randint(0, 2))],
                "file_exists": random.choice([True, False, None, 1])}
    if op == "data_packets":
        n = random.choice([0, 1, 3, 511, 512, 513, 1024, 1500])
        return {"content": random.choice([rand_bytes(n), None, "x"])}
    if op in ("default_state", "tftp_constants"):
        return {}
    if op == "merge_state":
        return {"state": random.choice(
            [{"enabled": True, "node_ip": "203.0.113.1", "extra": [1]},
             {}, None, "x", 42, {"history": [{"ts": 1}]}])}
    if op == "record_history":
        hist = random.choice([[], [{"ts": i} for i in range(49)],
                              [{"ts": i} for i in range(55)], "ab",
                              {"a": 1}, None, 42])
        return {"state": random.choice(
                    [{"enabled": True, "history": hist}, {}, None]),
                "action": random.choice(STRS),
                "operator": random.choice(VALS),
                "detail": random.choice(VALS),
                "ts": random.choice(VALS)}
    if op == "is_expired":
        return {"state": random.choice(
                    [{"enabled": random.choice([True, False, 1, None]),
                      "expires_at": random.choice(ISOS)}, {}, None]),
                "now_epoch": random.choice(
                    [1798156800, 1798156799, 1798156800.5, 0, None, "x"])}
    return {"text": random.choice(VALS)}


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
