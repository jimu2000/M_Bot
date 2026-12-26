#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic only)."""
import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch116_pure_spec import OPS

Z = "0123456789abcdef0123456789abcdef"
R = "fedcba9876543210fedcba9876543210"
ZONE = {"id": Z, "name": "example.com", "status": "active", "paused": False,
        "name_servers": ["ada.ns.example.net", "bob.ns.example.net"]}
REC = {"id": R, "type": "A", "name": "www.example.com", "content": "8.8.8.8",
       "proxied": True, "ttl": 1, "zone_id": Z, "created_on": "2026-12-01T00:00:00Z"}

BASE = {
    "cloudflare_constants": {},
    "validate_cf_id": {"value": Z},
    "safe_cf_path": {"path": "zones/%s/dns_records" % Z},
    "cf_api_path": {"template": "zones/{zone_id}/dns_records/{record_id}",
                    "ids": {"zone_id": Z, "record_id": R}},
    "cloudflare_error": {"message": "boom", "kind": "api", "retry_after": None},
    "cloudflare_client_init": {"token_present": True, "key_present": False,
                               "email_present": False, "timeout": 30},
    "cf_http_client": {"existing": None, "headers": {"Authorization": "present"},
                       "timeout": 30},
    "cf_request": {"method": "GET", "path": "zones",
                   "kwargs": {"params": {"page": 1}},
                   "result": {"status": 200, "headers": {},
                              "payload": {"success": True, "result": [ZONE],
                                          "result_info": {"total_pages": 1}},
                              "text": ""}},
    "parse_cf_response": {"status": 200, "headers": {},
                          "payload": {"success": True, "result": ZONE}, "text": ""},
    "list_cf_paged": {"path": "zones", "params": {"status": "active"},
                      "pages": [{"result": [ZONE], "result_info": {"total_pages": 2}},
                                {"result": [dict(ZONE, name="example.org")],
                                 "result_info": {"total_pages": 2}}]},
    "list_cf_zones": {"name": "example.com", "status": "active", "items": [ZONE]},
    "get_cf_zone": {"zone_id": Z, "result": ZONE},
    "list_cf_records": {"zone_id": Z, "type": "A", "name": "www.example.com",
                        "items": [REC]},
    "create_cf_record": {"zone_id": Z, "type": "A", "name": "www.example.com",
                         "content": "8.8.8.8", "proxied": True, "ttl": 1,
                         "result": REC},
    "update_cf_record": {"zone_id": Z, "record_id": R, "type": "A",
                         "name": "www.example.com", "content": "1.1.1.1",
                         "proxied": False, "ttl": 300, "result": REC},
    "delete_cf_record": {"zone_id": Z, "record_id": R},
    "set_cf_proxied": {"zone_id": Z, "record_id": R, "proxied": False,
                       "existing": REC, "result": dict(REC, proxied=False)},
    "validate_cf_fields": {"type": "txt", "name": "example.com", "content": "v=spf1 -all"},
    "close_cf_client": {"client": {"present": True, "has_close": True}},
    "get_cf_client": {"env": {"token_present": True}},
    "public_addresses": {"domain": "example.com",
                         "infos": ["8.8.8.8", "2001:4860:4860::8888"]},
    "ssl_expiry": {"domain": "example.com", "port": 443, "addresses": ["8.8.8.8"],
                   "cert": {"notAfter": "Jan 15 12:00:00 2027 GMT"},
                   "now": "2026-12-25T00:00:00Z"},
}

VARIANTS = [
    {},
    {"error_stage": "http", "error": "connection reset"},
    {"error_stage": "network"},
    {"error_stage": "ssl", "error": "handshake failed"},
    {"error_stage": "json"},
    {"error": "api exploded", "error_kind": "api"},
    {"timeout": 5},
    {"timeout": "12"},
    {"timeout": 0},
    {"timeout": -3},
    {"token_present": False, "key_present": True, "email_present": True},
    {"token_present": False, "key_present": True, "email_present": False},
    {"env": {"key_present": True, "email_present": True}},
    {"proxied": True, "ttl": 60},
    {"ttl": 0},
    {"ttl": "300"},
    {"type": "MX", "content": "mail.example.com"},
    {"type": "BOGUS"},
    {"name": "  padded.example.com  "},
    {"name": ""},
    {"content": ""},
    {"status": 429, "headers": {"Retry-After": "7"},
     "payload": {"success": False, "errors": [{"code": 1015, "message": "slow down"}]}},
    {"status": 401, "payload": {"success": False,
                                "errors": [{"code": 9109, "message": "bad token"}]}},
    {"status": 404, "payload": {"success": False,
                                "errors": [{"code": 7003, "message": "no route"}]}},
    {"status": 500, "payload": {"success": False, "errors": []}, "text": "server said no"},
    {"domain": "-bad.example.com"},
    {"domain": "example.com", "infos": ["192.168.1.1"], "addresses": ["10.0.0.1"]},
    {"domain": "example.com", "infos": [], "addresses": []},
    {"port": 8443},
    {"port": 0},
    {"port": "443"},
    {"now": 1798761600},
    {"cert": {"notAfter": "2027-06-01T00:00:00Z"}},
    {"cert": {}},
    {"items": []},
    {"items": [{"id": Z}]},
    {"pages": []},
    {"pages": [{"result": [], "result_info": {"total_pages": 5}}]},
    {"existing": None},
    {"client": None, "client_present": False, "has_close": False},
]

EXTRA = {
    "validate_cf_id": [{"value": v} for v in
                       ["", Z.upper(), Z[:-1], Z + "0", None, 123, "g" * 32, " " + Z]],
    "safe_cf_path": [{"path": p} for p in
                     ["zones", "/zones", "zones/" + Z, "zones/" + Z + "/dns_records/" + R,
                      "zones/" + Z.upper(), "accounts", "zones//dns_records",
                      "zones/" + Z + "/dns_records?x=1", "", None, "zones/" + Z + "/settings"]],
    "cf_api_path": [{"template": t, "ids": i} for t, i in
                    [("zones", {}), ("zones/{zone_id}", {"zone_id": Z}),
                     ("zones/{zone_id}", {}), ("zones/{zone_id}", {"zone_id": "nope"}),
                     ("accounts/{zone_id}", {"zone_id": Z}),
                     ("zones/{zone_id}/dns_records", {"zone_id": Z, "extra": "bad"})]],
    "parse_cf_response": [
        {"status": s, "headers": {}, "payload": p, "text": t} for s, p, t in [
            (200, {"success": True, "result": [1, 2]}, ""),
            (201, {"success": True, "result": {"id": R}}, ""),
            (200, {"success": False, "errors": [{"code": 7000, "message": "nf"}]}, ""),
            (403, {"success": False, "errors": [{"code": 9109, "message": "denied"}]}, ""),
            (404, {"success": False, "errors": []}, "missing"),
            (502, None, "x" * 600),
            (429, {"success": False, "errors": []}, ""),
        ]],
    "list_cf_paged": [
        {"path": "zones", "params": {}, "pages": pages} for pages in [
            [[ZONE]], [{"result": [ZONE], "result_info": {"total_pages": 1}}, {"result": [ZONE]}],
            [{"error": "page failed", "error_kind": "network"}],
            [{"result": "nope"}], [None], [{"result": [ZONE]}],
        ]],
    "public_addresses": [{"domain": d, "infos": infos} for d, infos in [
        ("example.com", ["127.0.0.1"]), ("example.com", ["::1"]),
        ("example.com", ["fe80::1"]), ("example.com", ["fd00::1"]),
        ("example.com", ["224.0.0.1"]), ("example.com", ["0.0.0.0"]),
        ("example.com", ["203.0.113.9"]), ("example.com", ["8.8.8.8", "8.8.8.8"]),
        ("EXAMPLE.com.", ["1.1.1.1"]), ("a/b.example.com", ["8.8.8.8"]),
        ("user@example.com", ["8.8.8.8"]), ("", ["8.8.8.8"]),
        ("example.com", [{"address": "9.9.9.9"}]),
        ("example.com", [[2, 1, 6, "", ["9.9.9.9", 443]]]),
        ("example.com", ["not-an-ip"]), ("example.com", ["::ffff:8.8.8.8"]),
    ]],
    "ssl_expiry": [
        {"domain": "example.com", "port": p, "addresses": ["8.8.8.8"],
         "cert": {"notAfter": na}, "now": now}
        for p, na, now in [
            (443, "Dec 25 00:00:00 2026 GMT", "2026-12-25T00:00:00Z"),
            (443, "Dec 24 00:00:00 2026 GMT", "2026-12-25T12:00:00Z"),
            (65535, "Jan  5 01:02:03 2028 GMT", 1798761600),
            (65536, "Jan 15 12:00:00 2027 GMT", "2026-12-25T00:00:00Z"),
            (443, "garbage", "2026-12-25T00:00:00Z"),
            (443, "2027-02-29T00:00:00Z", "2026-12-25T00:00:00Z"),
        ]],
    "validate_cf_fields": [{"type": t, "name": "example.com", "content": "x"}
                           for t in ["A", "aaaa", "CNAME", "TXT", "MX", "NS", "SRV", "CAA", "PTR", ""]],
}


def main():
    cases = []
    for op in OPS:
        inputs = [copy.deepcopy(BASE[op])]
        for variant in VARIANTS:
            merged = copy.deepcopy(BASE[op])
            merged.update(copy.deepcopy(variant))
            inputs.append(merged)
        for extra in EXTRA.get(op, []):
            merged = copy.deepcopy(BASE[op])
            merged.update(copy.deepcopy(extra))
            inputs.append(merged)
        for i, inp in enumerate(inputs):
            cases.append({"name": "%s#%d" % (op, i), "op": op, "input": inp,
                          "expected": OPS[op](copy.deepcopy(inp))})
    out = pathlib.Path(__file__).parent / "fixtures.json"
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")


if __name__ == "__main__":
    main()
