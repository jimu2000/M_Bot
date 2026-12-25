#!/usr/bin/env python3
import json, pathlib
from batch64_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

SL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaaslist001"
NSG = "ocid1.networksecuritygroup.oc1.ap-singapore-1.aaaaaaaansg00001"
RULE = {"protocol": "tcp", "port_min": 22, "port_max": 22,
        "source": "192.0.2.0/24", "description": "ssh"}
for t, i in [("security_list", SL), ("nsg", NSG), ("x", NSG),
             ("security_list", ""), ("security_list", None),
             ("nsg", "short"), (None, None)]:
    add("target_label", {"type": t, "id": i})
    add("validate_target", {"type": t, "id": i})
add("validate_target", {"type": " nsg ", "id": " x "})
add("preview_response", {"rule": RULE, "type": "security_list", "id": SL,
                         "normalized": RULE, "summary": "s", "shared": None})
add("preview_response", {"rule": None, "type": "nsg", "id": NSG,
                         "normalized": None, "summary": None,
                         "shared": "共享警告"})
for raw, val, e in [(RULE, RULE, None), ({}, {}, None), (None, None, None),
                    (RULE, None, "校验失败"),
                    ({**RULE, "is_stateless": True, "require_ports": True},
                     RULE, None),
                    ({"protocol": "", "source": ""}, {}, "")]:
    add("rule_from_delete", {"raw": raw, "validated": val, "error_text": e})

LIST = {"instance": "inst-1", "profile": "DEFAULT", "region": "r1",
        "cli_region": "ap-singapore-1",
        "data": {"targets": [{"id": SL}], "region": "data-region"}}
add("firewall_list_route", LIST)
add("firewall_list_route", {**LIST, "cli_region": None})
add("firewall_list_route", {**LIST, "data": None})
for st in ["list_value", "list_oci", "other"]:
    add("firewall_list_route", {**LIST, "error_stage": st,
                                "error_text": "列表失败"})

ADD_BODY = {"target_type": "security_list", "target_id": SL, **RULE,
            "profile": "DEFAULT", "confirmed": False}
ADD = {"body": ADD_BODY, "rule": RULE, "result": {"rule": RULE},
       "summary": "加规则", "shared": None}
add("firewall_add_route", ADD)
add("firewall_add_route", {**ADD, "shared": "共享"})
add("firewall_add_route", {**ADD, "body": {**ADD_BODY, "confirmed": True}})
add("firewall_add_route", {**ADD, "body": {**ADD_BODY, "confirmed": True,
                                            "profile": ""},
                           "result": RULE})
add("firewall_add_route", {**ADD, "body": {**ADD_BODY, "target_type": "x"}})
add("firewall_add_route", {**ADD, "body": {**ADD_BODY, "target_id": " "}})
for st in ["validate_value", "resolve_value", "resolve_oci", "add_value",
           "add_oci"]:
    add("firewall_add_route", {**ADD, "body": {**ADD_BODY, "confirmed": True},
                               "error_stage": st, "error_text": "失败"})
add("firewall_add_route", {**ADD, "normalized": None})

DEL_SL = {"body": {"target_type": "security_list", "target_id": SL,
                   "rule": RULE, "confirmed": False},
          "rule": RULE, "result": RULE, "summary": "删", "shared": None}
add("firewall_delete_route", DEL_SL)
add("firewall_delete_route", {**DEL_SL, "body": {**DEL_SL["body"],
                                                  "confirmed": True}})
add("firewall_delete_route", {**DEL_SL, "error_stage": "validate_value",
                              "error_text": "校验失败"})
for st in ["delete_value", "delete_oci"]:
    add("firewall_delete_route", {**DEL_SL, "body": {**DEL_SL["body"],
                                                      "confirmed": True},
                                  "error_stage": st, "error_text": "失败"})
DEL_NSG = {"body": {"target_type": "nsg", "target_id": NSG,
                    "rule_id": " rule-1 ", "rule": RULE, "confirmed": False},
           "result": {"id": "rule-1"}, "summary": "删", "shared": "共享"}
add("firewall_delete_route", DEL_NSG)
add("firewall_delete_route", {**DEL_NSG, "body": {**DEL_NSG["body"],
                                                   "confirmed": True}})
add("firewall_delete_route", {**DEL_NSG, "body": {**DEL_NSG["body"],
                                                   "rule": {}}})
add("firewall_delete_route", {**DEL_NSG, "body": {**DEL_NSG["body"],
                                                   "rule": {"protocol": "tcp"}}})
add("firewall_delete_route", {**DEL_NSG, "error_stage": "validate_value",
                              "error_text": "x"})
add("firewall_delete_route", {**DEL_NSG, "preview_rule": {"id": "rule-1"}})
add("firewall_delete_route", {**DEL_NSG, "body": {**DEL_NSG["body"],
                                                   "rule_id": " "}})
add("firewall_delete_route", {**DEL_NSG, "body": {**DEL_NSG["body"],
                                                   "target_type": "bad"}})

PREVIEW = {"rule": RULE, "source_kind": "browser",
           "target_type": "security_list", "target_id": SL,
           "already": False, "summary": "放行", "shared_warning": None,
           "normalized": RULE}
ALLOW = {"body": {"instance_id": "inst-1", "port": 22, "source_kind": "",
                  "confirmed": False},
         "client_ip": "192.0.2.10", "source": None, "preview": PREVIEW,
         "result": {"already": False, "rule": RULE}, "summary": "放行",
         "shared": None}
add("firewall_allow_route", ALLOW)
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "confirmed": True}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "source_kind": "all"},
                             "preview": {**PREVIEW, "source_kind": "all"}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "source_kind": "all",
                                                "confirmed": True},
                             "preview": {**PREVIEW, "source_kind": "all"}})
add("firewall_allow_route", {**ALLOW, "preview": {**PREVIEW,
                                                   "already": True},
                             "body": {**ALLOW["body"], "confirmed": True}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "instance_id": " "}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "port": None}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"], "port": 0}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "source_kind": "bad"}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "source": "198.51.100.0/24"},
                             "preview": {**PREVIEW, "source_kind": "custom"},
                             "source": "198.51.100.0/24"})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "source_kind": "server"},
                             "preview": {**PREVIEW, "source_kind": "server"}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "target_type": "nsg"}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "target_id": NSG}})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "target_type": "bad",
                                                "target_id": NSG}})
add("firewall_allow_route", {**ALLOW, "preview": {},
                             "body": {**ALLOW["body"], "target_type": "nsg",
                                      "target_id": NSG}})
for st in ["resolve_value", "preview_value", "preview_oci", "allow_value",
           "allow_oci"]:
    add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                   "confirmed": True},
                                 "error_stage": st, "error_text": "失败"})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "confirmed": True},
                             "result": True})
add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                "confirmed": True},
                             "result": {"already": True}})
add("firewall_body_defaults", {})
add("firewall_constants", {})

for kind in ["browser", "all", "server", "custom", ""]:
    for confirmed in [False, True]:
        add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
            "source_kind": kind, "confirmed": confirmed,
            "source": "198.51.100.0/24" if kind == "custom" else None},
            "preview": {**PREVIEW, "source_kind": kind or "browser"}})
for proto in ["tcp", "udp", "icmp", "all", ""]:
    add("firewall_add_route", {**ADD, "body": {**ADD_BODY,
                                                "protocol": proto}})
    add("rule_from_delete", {"raw": {**RULE, "protocol": proto},
                             "validated": RULE, "error_text": None})
for port in [22, 80, 443, 65535]:
    add("firewall_allow_route", {**ALLOW, "body": {**ALLOW["body"],
                                                    "port": port}})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases))
