#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch64_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch64-core"
random.seed(64)
B = [True, False, None]
STAGE = [None, "validate_value", "resolve_value", "resolve_oci",
         "add_value", "add_oci", "delete_value", "delete_oci",
         "preview_value", "preview_oci", "allow_value", "allow_oci",
         "list_value", "list_oci", "other"]
SL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaaslist001"
NSG = "ocid1.networksecuritygroup.oc1.ap-singapore-1.aaaaaaaansg00001"


def rule(r):
    return {"protocol": r(["tcp", "udp", "", None]),
            "port_min": r([22, None, 0]), "port_max": r([22, None]),
            "source": r(["192.0.2.0/24", "", None]),
            "description": r(["ssh", "", None]),
            "icmp_type": r([8, None]), "icmp_code": r([0, None]),
            "is_stateless": r(B)}


def gen(op):
    r = random.choice
    body = {"target_type": r(["security_list", "nsg", "bad", "", None]),
            "target_id": r([SL, NSG, "", None]), **rule(r),
            "profile": r(["DEFAULT", "", None]),
            "confirmed": r(B), "rule_id": r(["rule-1", "", None]),
            "rule": rule(r), "instance_id": r(["inst-1", "", None]),
            "port": r([22, 0, None]),
            "source_kind": r(["browser", "all", "server", "custom", "",
                              "bad", None])}
    preview = {"rule": rule(r),
               "source_kind": r(["browser", "all", "server", "custom", None]),
               "target_type": r(["security_list", "nsg", None]),
               "target_id": r([SL, NSG, None]), "already": r(B),
               "summary": r(["s", None]),
               "shared_warning": r([None, "共享"]),
               "normalized": rule(r)}
    common = {"body": body, "rule": rule(r), "preview": preview,
              "preview_rule": r([None, {"id": "rule-1"}, rule(r)]),
              "result": r([rule(r), {"rule": rule(r)},
                           {"already": True}, True, False, None]),
              "summary": r(["s", None]), "shared": r([None, "共享"]),
              "error_stage": r(STAGE), "error_text": r(["失败", "", None]),
              "client_ip": r(["192.0.2.10", None]),
              "source": r([None, "192.0.2.0/24", "0.0.0.0/0"])}
    if op == "target_label" or op == "validate_target":
        return {"type": r(["security_list", "nsg", "bad", None, " nsg "]),
                "id": r([SL, NSG, "", None, "short", " x "])}
    if op == "preview_response":
        return {"rule": rule(r), "type": r(["security_list", "nsg", None]),
                "id": r([SL, NSG, None]), "normalized": rule(r),
                "summary": r(["s", None]), "shared": r([None, "共享"])}
    if op == "rule_from_delete":
        return {"raw": r([rule(r), {}, None]), "validated": rule(r),
                "error_text": r([None, "", "失败"])}
    if op == "firewall_list_route":
        return {"instance": r(["inst-1", None]),
                "profile": r(["DEFAULT", None]),
                "region": r(["r1", None]),
                "cli_region": r(["ap-singapore-1", None, ""]),
                "data": r([{"targets": []}, {}, None]),
                "error_stage": r(STAGE), "error_text": "失败"}
    return common


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
