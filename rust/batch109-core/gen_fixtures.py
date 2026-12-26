#!/usr/bin/env python3
import copy, json, pathlib
import batch109_pure_spec as spec
HERE = pathlib.Path(__file__).parent
ZONE = {"id": "z1", "name": "example.com", "status": "active"}
ZONE2 = {"id": "z2", "name": "example.org", "status": "pending"}
REC = {"id": "r1", "type": "A", "name": "www.example.com",
       "content": "198.51.100.1", "proxied": True, "ttl": 300}
REC2 = {"id": "r2", "type": "A", "name": "api.example.com",
        "content": "203.0.113.10", "proxied": False, "ttl": 1}
INST = {"id": "i1", "display_name": "vm1", "public-ip": "203.0.113.10",
        "lifecycle-state": "RUNNING"}
INST2 = {"id": "i2", "name": "vm2", "public_ip": "203.0.113.11",
         "state": "STOPPED"}
PENDING = {"idx": "0", "ip": "203.0.113.10", "name": "vm1",
           "instance_id": "i1", "zone_id": "z1",
           "zone_name": "example.com", "awaiting_input": True}
RESULT = {"instances": [{**spec.norm_inst(INST),
                         "domains": [{"fqdn": "www.example.com",
                                      "zone_id": "z1",
                                      "zone_name": "example.com",
                                      "record_id": "r1",
                                      "content": "203.0.113.10",
                                      "proxied": True, "ttl": 300}]},
                        {**spec.norm_inst(INST2), "domains": []}],
          "bindings": {"203.0.113.10": [{"fqdn": "www.example.com",
                                          "zone_id": "z1",
                                          "record_id": "r1",
                                          "content": "203.0.113.10"}]},
          "warnings": [], "status": "ok", "scanned": 1}
BASE = {
 "validate_subdomain": {"text": "www"},
 "build_fqdn": {"sub": "www", "zone": "example.com"},
 "find_existing_record": {"records": [REC, REC2],
                          "fqdn": "www.example.com"},
 "bind_record": {"existing": None, "ip": "203.0.113.10",
                 "fqdn": "www.example.com", "zone_id": "z1"},
 "safe_unbind": {"zone": ZONE, "records": [REC], "record_id": "r1",
                 "expected_fqdn": "www.example.com",
                 "expected_content": "198.51.100.1"},
 "sync_records": {"old": "198.51.100.1", "new": "203.0.113.10",
                  "zones": [ZONE],
                  "records_by_zone": {"z1": [REC]},
                  "update_results": [{}], "attempts": 2},
 "normalize_bind_instance": {"inst": INST},
 "collect_bindings": {"instances": [INST, INST2], "zones": [ZONE, ZONE2],
                      "records_by_zone": {"z1": [REC2], "z2": []}},
 "domains_for_ip": {"ip": "203.0.113.10", "profile": "DEFAULT",
                    "now": 1000, "generation": 1,
                    "current_generation": 1,
                    "result": {"domains": [{"fqdn": "www.example.com"}],
                               "warnings": []}},
 "clear_bind_cache": {"state": {"generation": 3, "cache": {"a": 1}}},
 "get_cf_client": {"configured": True, "fallback": False},
 "cf_error_text": {"error_kind": "auth", "lang": "zh"},
 "bind_reply_helpers": {"mode": "zones", "zones": [ZONE, ZONE2],
                        "idx": 0},
 "bind_start": {"idx": 0, "inst": INST, "zones": [ZONE, ZONE2]},
 "bind_pick_zone": {"pending": {"idx": "0", "ip": "203.0.113.10",
                                "name": "vm1"},
                    "zones": [ZONE, ZONE2], "idx": 0, "zidx": 1},
 "bind_overwrite": {"pending": {**PENDING, "fqdn": "www.example.com",
                                "existing": REC,
                                "existing_id": "r1",
                                "existing_content": "198.51.100.1"}},
 "bind_retry_keyboard": {},
 "bind_resync": {"pending": {"old": "198.51.100.1",
                             "new": "203.0.113.10"},
                 "result": {"status": "ok",
                            "updated": [{"name": "www.example.com"}],
                            "failed": [], "errors": []}},
 "bind_callback": {"data": "bd:zone:0:1", "pending": PENDING},
 "bind_text_input": {"pending": PENDING, "text": "www",
                     "records": [REC2]},
 "fetch_bind_instances": {"instances": [INST, INST2]},
 "bind_overview": {"result": RESULT, "status": "ok", "lang": "zh"},
 "handle_domains": {"instances": [INST, INST2], "result": RESULT},
 "bind_detail": {"result": RESULT, "idx": 0, "status": "ok"},
 "bind_unbind_confirm": {"result": RESULT, "idx": 0, "didx": 0},
 "bind_unbind_yes": {"pending": {"zone_id": "z1", "record_id": "r1",
                                 "fqdn": "www.example.com",
                                 "content": "203.0.113.10"},
                     "records": [{**REC, "content": "203.0.113.10"}]},
 "domains_callback": {"data": "dom:inst:0"},
}
VARIANTS = [
 {},
 {"error_kind": "config", "error": "no creds"},
 {"error_kind": "auth", "error": "bad auth"},
 {"error_kind": "not_found", "error": "missing"},
 {"error_kind": "rate_limit", "error": "slow down"},
 {"error_kind": "other", "error": "boom"},
 {"error_stage": "fetch", "error": "fetch failed"},
 {"error_stage": "collect", "error": "collect failed"},
 {"error_stage": "other", "error": "other failed"},
 {"error_stage": "client", "error": "client failed"},
 {"error_stage": "zones", "error": "zones failed"},
 {"text": "@"}, {"text": " WWW.Example. "}, {"text": "-bad"},
 {"text": "bad-"}, {"text": "a_b"}, {"text": ""}, {"text": "a" * 64},
 {"text": "ok-name.example"}, {"sub": "@"}, {"sub": ""},
 {"zone": "EXAMPLE.org."}, {"fqdn": "API.example.com."},
 {"fqdn": "nope.example.com"}, {"records": []},
 {"records": [{"id": "r9", "type": "AAAA", "name": "www.example.com",
               "content": "::1"}]},
 {"existing": REC}, {"existing": {**REC, "content": "203.0.113.10"}},
 {"existing": REC, "overwrite": True}, {"ip": ""},
 {"ip": " 203.0.113.99 "}, {"proxied": True, "ttl": 120},
 {"updated": {"id": "r1", "name": "www.example.com",
              "content": "203.0.113.10"}},
 {"created": {"id": "r7", "name": "www.example.com",
              "content": "203.0.113.10"}},
 {"record_id": "r2"}, {"record_id": "nope"}, {"record_id": ""},
 {"expected_fqdn": "other.example.com"},
 {"expected_content": "203.0.113.10"},
 {"expected_zone_id": "z9"}, {"zone": {"id": "z9", "name": "x.example"}},
 {"old": ""}, {"old": "203.0.113.10"}, {"new": ""},
 {"zones": []}, {"zones": [{"name": "noid.example"}]},
 {"records_by_zone": {"z1": {"error": "zone boom"}}},
 {"records_by_zone": {"z1": []}},
 {"update_results": [{"error": "upd boom"}, {}]},
 {"update_results": [{"error": "a"}, {"error": "b"}]},
 {"attempts": 1}, {"attempts": 0}, {"attempts": "3"},
 {"zones_error": True},
 {"inst": None}, {"inst": {}}, {"inst": INST2},
 {"inst": {"id": "i9", "state": "TERMINATED"}},
 {"instances": []},
 {"instances": [{**INST, "lifecycle-state": "TERMINATING"}, INST2]},
 {"max_zones": 1}, {"max_zones": 0}, {"max_workers": 1},
 {"max_workers": 99},
 {"cache": {"DEFAULT/203.0.113.10": {"domains": [{"fqdn": "x.example"}],
                                      "warnings": [], "status": "ok",
                                      "expires_at": 2000}}},
 {"cache": {"DEFAULT/203.0.113.10": {"domains": [], "warnings": ["w"],
                                      "status": "partial",
                                      "expires": 500}}},
 {"now": 5000}, {"generation": 2}, {"current_generation": 9},
 {"result": {"domains": [], "warnings": ["warn"]}},
 {"result": [{"fqdn": "list.example.com"}]}, {"result": None},
 {"profile": "ACCOUNT2"}, {"ip": "  "},
 {"state": {}}, {"generation": 7},
 {"configured": False, "fallback": True},
 {"configured": False, "fallback": False},
 {"lang": "en"}, {"kind": "rate_limit"},
 {"mode": "cancel"}, {"mode": "overwrite", "fqdn": "www.example.com",
                       "existing_content": "198.51.100.1"},
 {"mode": "clear_pending"}, {"mode": "clear_zones"},
 {"mode": "bogus"}, {"idx": 1}, {"idx": 9}, {"idx": -1},
 {"idx": "x"}, {"zidx": 0}, {"zidx": 9}, {"zidx": -1},
 {"pending": None}, {"pending": {}},
 {"pending": {**PENDING, "existing": REC, "fqdn": "www.example.com"}},
 {"pending": {"old": "198.51.100.1", "new": "203.0.113.10"}},
 {"data": "bd:start:0"}, {"data": "bd:start:x"}, {"data": "bd:resync"},
 {"data": "bd:overwrite"}, {"data": "bd:cancel"}, {"data": "bd:bogus"},
 {"data": "dom:list"}, {"data": "dom:unbind:0:0"},
 {"data": "dom:unbind:x:y"}, {"data": "dom:unbind_yes"},
 {"data": "dom:bogus"}, {"data": ""},
 {"status": "partial"}, {"status": "error", "error": "query boom"},
 {"status": "not_configured"},
 {"result": {**RESULT, "warnings": ["w1"],
             "status": "partial"}},
 {"result": {"instances": [], "bindings": {}, "warnings": []}},
 {"didx": 9}, {"didx": -1},
]

def main():
    cases, seen = [], set()
    for op, base in BASE.items():
        inputs = []
        for v in VARIANTS:
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(v))
            inputs.append(inp)
        for i, v in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(v))
            inp.update(copy.deepcopy(VARIANTS[(i + 23) % len(VARIANTS)]))
            inputs.append(inp)
        for inp in inputs:
            key = (op, json.dumps(inp, sort_keys=True, ensure_ascii=False,
                                  default=str))
            if key in seen:
                continue
            seen.add(key)
            cases.append({"name": f"{op}-{len(cases)}", "op": op,
                          "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))

if __name__ == "__main__":
    main()
