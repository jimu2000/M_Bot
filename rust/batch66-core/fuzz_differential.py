#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch66_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch66-core"
random.seed(66)
B = [True, False, None]
ZONE = "a" * 32
REC = "0123456789abcdef" * 2
IDS = [ZONE, REC, "bad", "", None, "A" * 32]
KINDS = ["config", "auth", "not_found", "rate_limit", "api", "", None]
STAGES = [None, "value", "cf", "client", "ip_error", "other"]
ZONES = [{"id": ZONE, "name": "example.com"}]
RECORDS = [{"id": REC, "type": "A", "name": "www",
            "content": "192.0.2.10"},
           {"id": "b" * 32, "type": "cname", "name": "alias",
            "content": "192.0.2.10"},
           {"id": "c" * 32, "type": "A", "name": "api",
            "content": " 192.0.2.12 "}, "junk", None]
INST = [{"ip": "192.0.2.10", "name": "web-1"},
        {"public_ip": "192.0.2.12", "display-name": "web-2"},
        {"ip": "", "name": "x"}, "junk"]


def gen(op):
    r = random.choice
    body = {"mode": r(["token", "key", "weird", None]),
            "token_present": r(B), "key_present": r(B),
            "token_has_space": r(B), "key_has_space": r(B),
            "email": r(["user@example.com", " bad ", "", None]),
            "type": r(["A", "TXT", None]), "name": r(["www", "@", None]),
            "content": r(["192.0.2.10", "hello", None]),
            "proxied": r(B), "ttl": r([1, 120, None]),
            "instance_id": r(["inst-1", None]),
            "profile": r(["DEFAULT", None]),
            "region": r(["ap-singapore-1", None])}
    return {
        "instance_ok": r(B), "network_ok": r(B),
        "cloudflare_ok": r(B), "cf_config_ok": r(B),
        "extract_ok": r(B), "value": r(IDS),
        "configured_present": r(B), "client_present": r(B),
        "kind": r(KINDS), "available": r(B), "instances": r([INST, [], None]),
        "error": r(B), "resolve_present": r(B),
        "token_present": r(B),
        "email": r(["user@example.com", "", None]),
        "source": r(["file", "env", "oci_config", "", None]),
        "masked": r(["u***@example.com", None]),
        "body": body, "validate_present": r(B),
        "token_has_space": r(B), "key_has_space": r(B),
        "email_valid": r(B), "ok": r(B),
        "zones": r([ZONES, [], None]), "clear_present": r(B),
        "extract_present": r(B), "ip_present": r(B),
        "host_present": r(B),
        "public_ip": r(["192.0.2.10", "", None]),
        "host_present_result": r(B),
        "extract_error": r(B), "key_present": r(B),
        "zone_id": r(IDS), "record_id": r(IDS),
        "type": r(["A", None]), "name": r(["www", None]),
        "records": r([RECORDS, [], None]),
        "bound": r([{"192.0.2.10": "web-1"}, {}, None]),
        "record": r([{"id": REC, "type": "A"}, None]),
        "proxied": r(B), "error_stage": r(STAGES),
    }


fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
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
            if fails > 5:
                sys.exit(1)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
