#!/usr/bin/env python3
import copy, json, pathlib
import batch95_pure_spec as spec
HERE = pathlib.Path(__file__).parent
ZONE = {"id": "zone1", "name": "example.com", "status": "active"}
ZONE2 = {"id": "zone2", "name": "example.org", "status": "pending"}
REC_A = {"id": "rec1", "type": "A", "name": "www.example.com",
         "content": "203.0.113.10", "proxied": True, "zone_id": "zone1"}
REC_AAAA = {"id": "rec2", "type": "AAAA", "name": "www.example.com",
            "content": "2001:db8::10", "zone_id": "zone1"}
REC_TXT = {"id": "rec3", "type": "TXT", "name": "example.com",
           "content": "v=spf1 -all", "zone_id": "zone1"}
RECORDS = [REC_A, REC_AAAA, REC_TXT]
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "AMD_2026-01-01",
        "state": "RUNNING", "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "ARM_2026-01-01",
         "state": "STOPPED", "public_ip": "203.0.113.11"}
INST_TERM = {"id": "ocid1.instance.oc1..aaaaaaa3", "name": "old",
             "state": "TERMINATED", "public-ip": "203.0.113.12"}
INSTANCES = [INST, INST2, INST_TERM]
BOUND = {"203.0.113.10": "AMD_2026-01-01"}
DRAFT = {"zone_id": "zone1", "type": "A", "name": "www.example.com",
         "content": "203.0.113.20"}
STORED = {"zone_id": "zone1", "records": RECORDS}
HOSTS = [{"id": INST["id"], "name": INST["name"], "ip": "203.0.113.10"}]
BASE = {
 "cf_client_state": {"configured": True},
 "fmt_cf_status": {"resolve_present": True, "token_present": True,
                   "source": "env"},
 "fmt_cf_error": {"error_kind": "auth"},
 "fmt_domain_zones": {"zones": [ZONE, ZONE2]},
 "fmt_domain_record_line": {"record": REC_A, "bound": BOUND},
 "bound_map_from_instances": {"instances": INSTANCES},
 "bound_map_cached": {"instances": INSTANCES},
 "ensure_bound_cached": {"cached": False, "instances": INSTANCES},
 "fmt_domain_records": {"zone": ZONE, "records": RECORDS, "bound": BOUND},
 "resolve_zone_name": {"zones": [ZONE, ZONE2], "zone_id": "zone1",
                       "records": RECORDS},
 "handle_domain": {"zones": [ZONE, ZONE2]},
 "dns_hint": {"rtype": "A"},
 "validate_dns_name": {"name": "www.example.com"},
 "validate_dns_content": {"rtype": "A", "content": "203.0.113.10"},
 "dns_add_summary": {"zone": ZONE, "draft": DRAFT},
 "show_domain_records": {"zone_id": "zone1", "records": RECORDS,
                         "zones": [ZONE], "instances": INSTANCES},
 "stored_domain_records": {"stored": STORED, "zone_id": "zone1"},
 "dns_add_do": {"zone_id": "zone1", "draft": DRAFT, "zones": [ZONE]},
 "dns_delete_pick": {"zone_id": "zone1", "stored": STORED,
                     "zones": [ZONE], "instances": INSTANCES},
 "dns_delete_confirm": {"idx": 0, "records": RECORDS, "zones": [ZONE],
                        "instances": INSTANCES},
 "dns_delete_do": {"idx": 0, "records": RECORDS, "zone_id": "zone1"},
 "dns_add_name_input": {"draft": {"zone_id": "zone1", "type": "A"},
                        "text": "www.example.com"},
 "dns_add_content_input": {"draft": {"zone_id": "zone1", "type": "A",
                                     "name": "www.example.com"},
                           "text": "203.0.113.20", "zones": [ZONE]},
 "domain_callback": {"data": "dom:zone:zone1", "records": RECORDS,
                     "zones": [ZONE], "stored": STORED,
                     "instances": INSTANCES, "draft": DRAFT},
 "delete_secret_message": {"msg_present": True},
 "cf_extract_pick": {"instances": INSTANCES},
 "cf_extract_run": {"idx": 0, "hosts": HOSTS, "guard_host": True,
                    "validate": True, "masked": "a***@example.com",
                    "zones": [ZONE]},
 "cf_callback": {"data": "cf:manage", "resolve_present": True,
                 "token_present": True, "source": "env",
                 "extract_ready": True, "instances": INSTANCES,
                 "hosts": HOSTS, "guard_host": True, "validate": True,
                 "masked": "a***@example.com", "zones": [ZONE]},
}
VARIANTS = [
 {}, {"configured": False}, {"configured": False, "fallback": True},
 {"resolve_present": False}, {"token_present": False, "email_present": True,
  "masked": "a***@example.com", "source": "file"},
 {"token_present": False, "email_present": False},
 {"source": "oci_config"}, {"source": "weird"}, {"masked": ""},
 {"error_kind": "config"}, {"error_kind": "not_found"},
 {"error_kind": "rate_limit"}, {"error_kind": "other"},
 {"error": "boom"}, {"zones": []}, {"zones": [ZONE2]},
 {"record": REC_AAAA}, {"record": {}}, {"bound": {}},
 {"bound": True}, {"bound": ["203.0.113.10"]},
 {"instances": []}, {"instances": [INST_TERM]},
 {"cached": True, "bound": BOUND}, {"limit": 2}, {"limit": 0},
 {"limit": "1"}, {"records": []}, {"zone_id": "zone9"},
 {"zone_id": ""}, {"rtype": "AAAA"}, {"rtype": "CNAME"},
 {"rtype": "TXT"}, {"rtype": "MX"}, {"rtype": "SRV"},
 {"name": "@"}, {"name": ""}, {"name": "-bad.example.com"},
 {"name": "bad..example.com"}, {"name": "a" * 64 + ".example.com"},
 {"name": "x" * 254}, {"content": "999.0.113.10"},
 {"content": "2001:db8::1", "rtype": "AAAA"},
 {"content": "2001:db8:::1", "rtype": "AAAA"},
 {"content": "target.example.com.", "rtype": "CNAME"},
 {"content": "", "rtype": "TXT"}, {"draft": {}},
 {"draft": {"zone_id": "zone1", "type": "A", "name": "@",
            "content": "203.0.113.20"}},
 {"stored": None}, {"stored": {"zone2": RECORDS}},
 {"idx": -1}, {"idx": 99}, {"idx": "abc"}, {"idx": "1"},
 {"text": "@"}, {"text": ""}, {"text": "bad name!"},
 {"text": "999.1.1.1"}, {"data": "dom:back"},
 {"data": "dom:add:zone1"}, {"data": "dom:addtype:zone1:AAAA"},
 {"data": "dom:addtype:zone1:SRV"}, {"data": "dom:delpick:zone1"},
 {"data": "dom:del:zone1:0"}, {"data": "dom:del:yes:zone1:0"},
 {"data": "dom:add:confirm:zone1"}, {"data": "dom:nope"},
 {"data": "cf:add"}, {"data": "cf:add:token"}, {"data": "cf:add:key"},
 {"data": "cf:delete"}, {"data": "cf:delete:yes"},
 {"data": "cf:delete:yes", "source": "file"},
 {"data": "cf:extract:pick"}, {"data": "cf:extract:run:0"},
 {"data": "cf:cancel"}, {"data": "cf:nope"},
 {"msg_present": False}, {"guard_host": False},
 {"validate": False}, {"extract": {"error": "ssh failed"}},
 {"extract_ready": False}, {"hosts": []},
]
def main():
    cases = []
    for op, base in BASE.items():
        for i, var in enumerate(VARIANTS):
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(var))
            cases.append({"name": f"{op}#{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))
if __name__ == "__main__":
    main()
