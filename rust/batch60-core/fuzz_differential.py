#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch60_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch60-core"
random.seed(60)
B = [True, False, None]
SL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaabbbbbbbb"
STATUS = [{"enabled": True, "node_ip": "192.0.2.10",
           "allowed_source": "198.51.100.0/24", "target_sl_id": SL,
           "ufw_active": True},
          {"enabled": False}, {}, None]


def gen(op):
    r = random.choice
    if op == "panel_cli":
        return {"region": r(["ap-singapore-1", "us-sanjose-1", "", None,
                             "eu-frankfurt-1"]),
                "profiles": [{"name": "DEFAULT",
                              "region": "ap-singapore-1"},
                             {"name": "ACCOUNT2",
                              "cfg": {"region": "us-sanjose-1"}}, "junk"],
                "missing_error": r(["未配置", None, ""])}
    if op == "instance_subnet":
        return {"instance_id": r(["inst-1", None, "inst-2"]),
                "subnet_id": r(["sub-1", None, ""]),
                "subnet": r([{"cidr-block": "10.0.0.0/24"},
                             {"cidr_block": "10.0.1.0/24"}, {}, None]),
                "normalized": r([None, "10.0.0.0/24", ""])}
    if op == "resolve_source":
        return {"body": {"instance": r(["", "inst-1", " inst-2 ", None]),
                         "kind": r(["", "browser", "all", "server",
                                    "custom", "instance", "bogus", None]),
                         "source": r(["", "192.0.2.0/24", None])},
                "cli_present": r(B), "instance_cidr": "10.0.0.0/24",
                "resolved_source": r([None, "198.51.100.7/32",
                                      "192.0.2.0/24"]),
                "client_ip": r([None, "198.51.100.7"])}
    if op == "tftp_preview":
        return {"node_ip": r(["192.0.2.10", None]),
                "source": r(["0.0.0.0/0", "198.51.100.0/24",
                             "10.0.0.0/24"]),
                "kind": r(["all", "custom", "instance", "browser"]),
                "minutes": r([5, 30, 480]),
                "stop_after": r([None, "2026-12-25T19:00:00"]),
                "ufw": r([True, False, None, "unknown"]),
                "expires_iso": r(["2026-12-25T18:30:00", None]),
                "sl_id": r([SL, None, "short", ""]),
                "shared_warning": r([None, "共用警告", ""])}
    if op == "tftp_status_route":
        return {"status": r(STATUS)}
    if op == "tftp_start_route":
        return {"body": {"minutes": r([5, 30, 480, 4, 481, True, "30",
                                       None, 30.5]),
                         "preview": r(B), "confirm": r(B),
                         "stop_after": r([None, "", " 2026-12-25T19:00:00 "])},
                "node_ip": "192.0.2.10",
                "source": r(["198.51.100.0/24", "0.0.0.0/0"]),
                "kind": r(["custom", "all"]),
                "status": {"enabled": True},
                "error_stage": r([None, "node_value", "instance_value",
                                  "instance_oci", "source_value",
                                  "node_retry_value", "panel_value",
                                  "panel_oci", "start_value",
                                  "start_other"]),
                "error_text": r([None, "合成错误"]),
                "username": "admin",
                "expires_iso": "2026-12-25T18:30:00",
                "ufw": r([True, False, None]),
                "sl_id": r([SL, None]),
                "shared_warning": r([None, "共用警告"])}
    if op == "tftp_stop_route":
        return {"body": {"preview": r(B), "confirm": r(B)},
                "status": r(STATUS),
                "stopped": r([{"enabled": False}, None]),
                "error_text": r([None, "合成错误"]),
                "username": "admin"}
    return {}


fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
