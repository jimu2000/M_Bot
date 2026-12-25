#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch58_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch58-core"
random.seed(58)
B = [True, False]
BIND_ERR = [None, "resolve_value", "resolve_oci", "client_cf", "zone_cf",
            "bind_cf"]
UN_ERR = [None, "resolve_value", "resolve_oci", "safe_value", "cf"]


def gen(op):
    r = random.choice
    if op == "valid_instance_id":
        return {"instance_id": r(["inst-1", "a", "-x", "", None, "a.b_c",
                                  "x" * 300, 42])}
    if op == "get_client_decision":
        return {"configured_present": r(B + [None]),
                "fallback_present": r(B + [None])}
    if op == "bind_route":
        return {"instance_id": r(["inst-1", "-bad", None]),
                "zone_id": "zonefake1", "subdomain": r(["www", "@", "api"]),
                "overwrite": r(B), "zone_valid": r(B),
                "public_ip": r([None, "", "192.0.2.10"]),
                "sub_ok": r(B), "sub": r([None, "www", "@"]),
                "zone": r([None, {"name": "example.com"}, {"name": None},
                           "example.org"]),
                "action": r(["created", "updated", "exists_conflict", None]),
                "record": r([None, {"content": "192.0.2.99"}, {}]),
                "error_kind": r(BIND_ERR),
                "error_text": r([None, "synthetic error"]),
                "fqdn": r([None, "given.example.com"])}
    if op == "conflict_response":
        return {"fqdn": "www.example.com",
                "record": r([None, {}, {"content": "192.0.2.99"}]),
                "zone_name": r([None, "example.com"])}
    if op == "bindings_route":
        return {"payload": r([None, "raw", [1],
                              {"profile": "DEFAULT", "region": "r1",
                               "instances": ["inst-1"]},
                              {"profile": "P2"}]),
                "instances": r([None, [], ["inst-1", "inst-2"]]),
                "result": r([None, {}, {"warnings": ["w"], "zones_total": 2,
                                        "zones_scanned": 1,
                                        "bindings": [{"instance": "inst-1",
                                                      "domains": []}]},
                             {"cf_status": "ok", "warnings": []}]),
                "error_kind": r([None, "config", "auth", "rate_limit",
                                 "other"])}
    if op == "unbind_route":
        return {"zone_id": "zonefake1", "record_id": "recfake1",
                "confirm": r(B + [None]),
                "expected_fqdn": r([None, "", "www.example.com"]),
                "expected_content": r([None, "", "192.0.2.10"]),
                "ids_valid": r(B),
                "target": r([None, {"name": "www.example.com"}, {}]),
                "error_kind": r(UN_ERR),
                "error_text": r([None, "synthetic error"])}
    if op == "sync_route":
        return {"instance_id": r(["inst-1", "", None]),
                "old_ip": r([None, "192.0.2.1", "192.0.2.10", "999.1.1.1",
                             "010.0.0.1", " 192.0.2.1 "]),
                "public_ip": r([None, "192.0.2.10"]),
                "dns_sync": r([None, {"failed": []},
                               {"failed": [{"name": "www.example.com",
                                            "error": "e"}]},
                               [{"name": "a.example.com", "error": "e2"}]]),
                "error_kind": r([None, "resolve_value", "resolve_oci"]),
                "error_text": r([None, "synthetic error"])}
    if op == "bind_import_fallback":
        return {"configured_import_ok": r(B), "clouds_import_ok": r(B)}
    return {}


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
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
