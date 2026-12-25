#!/usr/bin/env python3
import json, pathlib
from batch60_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

PROFILES = [{"name": "DEFAULT", "region": "ap-singapore-1"},
            {"name": "ACCOUNT2", "region": "us-sanjose-1"},
            {"name": "ACCOUNT3", "cfg": {"region": "us-chicago-1"}},
            "junk", {"name": "NOREG"}]
for region in ["ap-singapore-1", "us-sanjose-1", "us-chicago-1",
               "eu-frankfurt-1", "", None]:
    add("panel_cli", {"region": region, "profiles": PROFILES,
                      "missing_error": "面板安全组未配置区域"})
add("panel_cli", {"region": None, "profiles": [], "missing_error": None})
add("panel_cli", {"region": "ap-singapore-1", "profiles": None,
                  "missing_error": "x"})

for inp in [
        {"instance_id": "inst-1", "subnet_id": "sub-1",
         "subnet": {"cidr-block": "10.0.0.0/24"}, "normalized": None},
        {"instance_id": "inst-1", "subnet_id": "sub-1",
         "subnet": {"cidr_block": "10.0.1.0/24"}, "normalized": "10.0.1.0/24"},
        {"instance_id": "inst-1", "subnet_id": "sub-1",
         "subnet": {"cidr-block": "", "cidr_block": "10.0.2.0/24"},
         "normalized": None},
        {"instance_id": "inst-2", "subnet_id": None, "subnet": {},
         "normalized": None},
        {"instance_id": "inst-2", "subnet_id": "", "subnet": None,
         "normalized": None},
        {"instance_id": "inst-3", "subnet_id": "sub-9", "subnet": {},
         "normalized": None},
        {"instance_id": "inst-3", "subnet_id": "sub-9", "subnet": None,
         "normalized": "10.9.0.0/24"},
        {"instance_id": None, "subnet_id": "sub-1",
         "subnet": {"cidr-block": "192.0.2.0/24"},
         "normalized": "192.0.2.0/24"}]:
    add("instance_subnet", inp)

for body, cli, cidr, resolved, client in [
        ({"instance": "inst-1"}, True, "10.0.0.0/24", None, None),
        ({"instance": " inst-1 "}, False, "10.0.0.0/24", None, None),
        ({"instance": "  ", "kind": "browser"}, True, None,
         "198.51.100.7/32", "198.51.100.7"),
        ({"kind": "browser"}, True, None, None, "198.51.100.8"),
        ({"kind": "all"}, True, None, None, None),
        ({"kind": "all", "source": "192.0.2.0/24"}, True, None,
         "192.0.2.0/24", None),
        ({"kind": "server"}, True, None, "203.0.113.5/32", None),
        ({"kind": "custom", "source": "192.0.2.0/24"}, True, None,
         "192.0.2.0/24", None),
        ({"source": " 192.0.2.0/24 "}, True, None, None, None),
        ({}, True, None, None, None),
        ({"kind": "", "source": ""}, True, None, None, None),
        ({"kind": "instance"}, True, None, None, None),
        ({"kind": "bogus"}, True, None, None, None),
        ({"kind": " browser "}, True, None, "198.51.100.9/32", None),
        (None, True, None, None, None),
        ({"kind": "custom"}, True, None, None, "198.51.100.10")]:
    add("resolve_source", {"body": body, "cli_present": cli,
                           "instance_cidr": cidr,
                           "resolved_source": resolved,
                           "client_ip": client})

SL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaabbbbbbbb"
for inp in [
        {"node_ip": "192.0.2.10", "source": "198.51.100.0/24",
         "kind": "custom", "minutes": 30, "stop_after": None, "ufw": True,
         "expires_iso": "2026-12-25T18:30:00", "sl_id": SL,
         "shared_warning": None},
        {"node_ip": "192.0.2.10", "source": "0.0.0.0/0", "kind": "all",
         "minutes": 5, "stop_after": "2026-12-25T19:00:00", "ufw": False,
         "expires_iso": "2026-12-25T18:05:00", "sl_id": SL,
         "shared_warning": "安全组被多实例共用"},
        {"node_ip": None, "source": "10.0.0.0/24", "kind": "instance",
         "minutes": 480, "stop_after": None, "ufw": None,
         "expires_iso": None, "sl_id": None, "shared_warning": None},
        {"node_ip": "192.0.2.11", "source": "198.51.100.7/32",
         "kind": "browser", "minutes": 60, "stop_after": None,
         "ufw": "unknown", "expires_iso": "2026-12-25T19:00:00",
         "sl_id": "short", "shared_warning": ""},
        {"node_ip": "192.0.2.12", "source": "203.0.113.5/32",
         "kind": "server", "minutes": 30, "stop_after": None, "ufw": False,
         "expires_iso": "2026-12-25T18:30:00", "sl_id": "",
         "shared_warning": None}]:
    add("tftp_preview", inp)

for status in [{"enabled": True, "node_ip": "192.0.2.10",
                "allowed_source": "198.51.100.0/24"},
               {"enabled": False}, {}, None,
               {"enabled": True, "ok": False}]:
    add("tftp_status_route", {"status": status})

BASE_START = {"node_ip": "192.0.2.10", "source": "198.51.100.0/24",
              "kind": "custom", "status": {"enabled": True,
              "node_ip": "192.0.2.10"}, "error_stage": None,
              "error_text": None, "username": "admin",
              "expires_iso": "2026-12-25T18:30:00", "ufw": True,
              "sl_id": SL, "shared_warning": None}
for body in [{"minutes": 30, "preview": True},
             {"minutes": 30, "confirm": True},
             {"minutes": 30, "preview": True, "confirm": True},
             {"minutes": 5, "preview": True, "stop_after": " 2026-12-25T19:00:00 "},
             {"minutes": 480, "confirm": True},
             {"preview": True},
             {"minutes": 4, "preview": True},
             {"minutes": 481, "confirm": True},
             {"minutes": True, "preview": True},
             {"minutes": "30", "preview": True},
             {"minutes": None, "preview": True},
             {"minutes": 30.5, "preview": True},
             {"minutes": 30},
             {"minutes": 30, "preview": False, "confirm": False}]:
    add("tftp_start_route", {**BASE_START, "body": body})
for stage in ["node_value", "instance_value", "instance_oci",
              "source_value", "node_retry_value", "panel_value",
              "panel_oci", "start_value", "start_other"]:
    for body in [{"minutes": 30, "preview": True},
                 {"minutes": 30, "confirm": True}]:
        add("tftp_start_route", {**BASE_START, "body": body,
                                 "error_stage": stage,
                                 "error_text": "合成错误"})
add("tftp_start_route", {**BASE_START,
                         "body": {"minutes": 30, "preview": True},
                         "source": "0.0.0.0/0", "kind": "all",
                         "ufw": False, "sl_id": None})

STATUS_ON = {"enabled": True, "node_ip": "192.0.2.10",
             "allowed_source": "198.51.100.0/24", "target_sl_id": SL,
             "ufw_active": True}
for body, status, stopped, err_text in [
        ({"preview": True}, STATUS_ON, None, None),
        ({"preview": True}, {**STATUS_ON, "target_sl_id": None}, None, None),
        ({"preview": True}, {**STATUS_ON, "ufw_active": False}, None, None),
        ({"preview": True}, {"enabled": False, "node_ip": None,
                             "allowed_source": None}, None, None),
        ({"confirm": True}, STATUS_ON, {"enabled": False}, None),
        ({"confirm": True}, {"enabled": False}, None, None),
        ({"confirm": True}, STATUS_ON, None, "合成错误"),
        ({"preview": True, "confirm": True}, STATUS_ON,
         {"enabled": False}, None),
        ({}, STATUS_ON, None, None),
        ({"preview": False, "confirm": False},
         {"enabled": False}, None, None)]:
    add("tftp_stop_route", {"body": body, "status": status,
                            "stopped": stopped, "error_text": err_text,
                            "username": "admin"})

add("tftp_body_defaults", {})
add("tftp_constants", {})

assert len(cases) >= 80, len(cases)
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
