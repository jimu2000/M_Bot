#!/usr/bin/env python3
import json, pathlib
from batch58_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

for v in ["inst-1", "a", "A.b_c-9", "a" * 256, "a" * 257, "", None,
          "-bad", ".bad", "_bad", "has space", "slash/x", 123, "实例"]:
    add("valid_instance_id", {"instance_id": v})
for c, f in [(True, True), (True, False), (False, True), (False, False),
             (None, None)]:
    add("get_client_decision", {"configured_present": c, "fallback_present": f})

BIND = {"instance_id": "inst-1", "zone_id": "zonefake1", "subdomain": "www",
        "overwrite": False, "zone_valid": True, "public_ip": "192.0.2.10",
        "sub_ok": True, "sub": "www", "zone": {"name": "example.com"},
        "action": "created", "record": {"id": "recfake1", "content": "192.0.2.10"},
        "error_kind": None, "error_text": None, "fqdn": None}
for mut in [{}, {"action": "updated"}, {"action": "exists_conflict"},
            {"instance_id": "-bad"}, {"instance_id": None},
            {"zone_valid": False}, {"error_kind": "resolve_value",
             "error_text": "合成解析错误"}, {"error_kind": "resolve_oci",
             "error_text": "synthetic oci"}, {"public_ip": None},
            {"public_ip": ""}, {"sub_ok": False},
            {"error_kind": "client_cf", "error_text": "synthetic cf"},
            {"error_kind": "zone_cf", "error_text": "synthetic cf"},
            {"zone": {"name": None}}, {"zone": None}, {"zone": "example.org"},
            {"sub": "@", "subdomain": "@"}, {"sub": None},
            {"fqdn": "given.example.com"},
            {"error_kind": "bind_cf", "error_text": "synthetic cf"},
            {"action": "exists_conflict", "record": None},
            {"overwrite": True, "action": "updated"}]:
    inp = dict(BIND); inp.update(mut); add("bind_route", inp)

for inp in [{"fqdn": "www.example.com",
             "record": {"content": "192.0.2.99"}, "zone_name": "example.com"},
            {"fqdn": "a.example.com", "record": None,
             "zone_name": "example.com"},
            {"fqdn": "b.example.com", "record": {},
             "zone_name": None}]:
    add("conflict_response", inp)

PAY = {"profile": "DEFAULT", "region": "synthetic-region",
       "instances": ["inst-1", "inst-2"]}
for inp in [
    {"payload": PAY, "instances": ["inst-1", "inst-2"],
     "result": {"warnings": [], "zones_total": 2, "zones_scanned": 2,
                "bindings": [{"instance": "inst-1",
                              "domains": ["www.example.com"]}]}},
    {"payload": PAY, "instances": ["inst-1"],
     "result": {"warnings": ["合成警告"], "zones_total": 3,
                "zones_scanned": 1, "bindings": []}},
    {"payload": PAY, "result": {}},
    {"payload": PAY, "result": {"cf_status": "ok", "warnings": ["w1", "w2"]}},
    {"payload": "raw-passthrough"},
    {"payload": None},
    {"payload": [1, 2]},
]:
    add("bindings_route", inp)
for kind in ["config", "auth", "rate_limit", "other", "weird"]:
    add("bindings_route", {"payload": PAY, "instances": ["inst-1"],
                           "error_kind": kind})
add("bindings_route", {"payload": {"profile": "P2"}, "error_kind": "config"})

UN = {"zone_id": "zonefake1", "record_id": "recfake1", "confirm": True,
      "expected_fqdn": "www.example.com", "expected_content": "192.0.2.10",
      "ids_valid": True, "target": {"name": "www.example.com"},
      "error_kind": None, "error_text": None}
for mut in [{}, {"confirm": False}, {"confirm": None},
            {"ids_valid": False}, {"expected_fqdn": None},
            {"expected_content": ""},
            {"error_kind": "resolve_value", "error_text": "合成错误"},
            {"error_kind": "resolve_oci", "error_text": "synthetic oci"},
            {"error_kind": "safe_value"},
            {"error_kind": "cf", "error_text": "synthetic cf"},
            {"target": None}]:
    inp = dict(UN); inp.update(mut); add("unbind_route", inp)

SY = {"instance_id": "inst-1", "old_ip": "192.0.2.1",
      "public_ip": "192.0.2.10", "dns_sync": {"failed": [], "updated": 1},
      "error_kind": None, "error_text": None}
for mut in [{}, {"instance_id": ""}, {"old_ip": "999.1.1.1"},
            {"old_ip": "192.168.001.1"}, {"old_ip": " 192.0.2.1 "},
            {"old_ip": "1.2.3"}, {"old_ip": None}, {"old_ip": "0.0.0.0"},
            {"error_kind": "resolve_value", "error_text": "合成错误"},
            {"error_kind": "resolve_oci", "error_text": "synthetic oci"},
            {"public_ip": None}, {"old_ip": "192.0.2.10"},
            {"dns_sync": {"failed": [{"name": "www.example.com",
                                      "error": "synthetic"}]}},
            {"dns_sync": {"failed": [{"name": "a.example.com", "error": "e1"},
                                     {"name": "b.example.com", "error": "e2"}]}},
            {"dns_sync": [{"name": "x.example.com", "error": "e"}]},
            {"dns_sync": None}]:
    inp = dict(SY); inp.update(mut); add("sync_route", inp)

for c, cl in [(True, True), (False, True), (True, False), (False, False)]:
    add("bind_import_fallback", {"configured_import_ok": c,
                                 "clouds_import_ok": cl})
add("bind_body_defaults", {})
add("bind_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
