#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch30_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, r in enumerate([{"data": [1, 2]}, {"data": "x"}, {"data": None}, {},
                       [3], "x", None, 5, {"data": []}]):
    add(f"extract-{i}", "extract_list", {"result": r})
for i, e in enumerate(["a@example.com", " a.b+c@sub.example.com ",
                       "a@example", "a@@example.com", "a b@example.com",
                       "@example.com", "a@.com", "a@example.", "", None,
                       42, "a@exam ple.com"]):
    add(f"email-{i}", "is_valid_email", {"email": e})
for i, d in enumerate(["example.com", "mail.example.com", "a-b.example.com",
                       "-bad.example.com", "bad-.example.com", "example",
                       "exa mple.com", "example..com", ".example.com",
                       "example.com.", "", None, "a" * 64 + ".com",
                       "ok." + "b" * 63]):
    add(f"domain-{i}", "is_valid_domain", {"name": d})

add("sender-full", "simplify_sender", {"item": {
    "id": "s1", "email-address": "a@example.com",
    "lifecycle-state": "ACTIVE", "time-created": "2026-01-01", "x": 1}})
add("sender-empty", "simplify_sender", {"item": {}})
add("sender-null", "simplify_sender", {"item": None})
add("domain-full", "simplify_domain", {"item": {
    "id": "dom1", "name": "example.com", "description": "d",
    "lifecycle-state": "ACTIVE", "domain-verification-status": "VERIFIED",
    "is-spf": True, "active-dkim-id": "d1", "time-created": "2026-01-01",
    "extra": 2}})
add("domain-partial", "simplify_domain", {"item": {"name": "example.org"}})
DK = {"id": "d1", "name": "sel", "email-domain-id": "dom1",
      "lifecycle-state": "ACTIVE", "lifecycle-details": "ok",
      "dns-subdomain-name": "sel", "cname-record-value": "sel.example.net",
      "txt-record-value": "v=DKIM1; k=rsa; p=FAKE", "key-length": 2048,
      "is-imported": False, "time-created": "2026-01-01", "extra": 3}
add("dkim-full", "simplify_dkim", {"item": DK})
add("dkim-empty", "simplify_dkim", {"item": {}})

DKIMS = [{"id": "d1", "lifecycle-state": "CREATING"},
         {"id": "d2", "lifecycle-state": "active"},
         {"id": "d3", "lifecycle-state": "ACTIVE"}]
add("active-by-id", "active_dkim",
    {"domain": {"active-dkim-id": "d1"}, "dkims": DKIMS})
add("active-by-state", "active_dkim", {"domain": {}, "dkims": DKIMS})
add("active-id-miss-fallback", "active_dkim",
    {"domain": {"active-dkim-id": "nope"}, "dkims": DKIMS})
add("active-none", "active_dkim",
    {"domain": {}, "dkims": [{"id": "d1", "lifecycle-state": "CREATING"}]})
add("active-empty", "active_dkim", {"domain": None, "dkims": []})
add("active-nondict", "active_dkim",
    {"domain": {}, "dkims": ["x", {"id": "d9",
                                   "lifecycle-state": "ACTIVE"}]})

add("dns-full", "dns_records", {"domain_name": "example.com", "dkim": DK})
add("dns-trailing-dot", "dns_records",
    {"domain_name": " example.com. ", "dkim": DK})
add("dns-cname-only", "dns_records", {"domain_name": "example.com",
    "dkim": {"dns-subdomain-name": "sel",
             "cname-record-value": "sel.example.net"}})
add("dns-txt-only", "dns_records", {"domain_name": "example.com",
    "dkim": {"dns-subdomain-name": "sel", "txt-record-value": "v=DKIM1"}})
add("dns-no-dkim", "dns_records",
    {"domain_name": "example.com", "dkim": None})
add("dns-no-domain", "dns_records", {"domain_name": "", "dkim": DK})
add("dns-empty", "dns_records", {"domain_name": None, "dkim": None})

for i, r in enumerate(["ap-singapore-1", " us-sanjose-1 ", "", None, 42]):
    add(f"smtp-{i}", "smtp_host", {"region": r})

add("ensure-creating", "ensure_dkim_decision",
    {"domain_state": "CREATING", "dkims": DKIMS})
add("ensure-none-state", "ensure_dkim_decision",
    {"domain_state": None, "dkims": []})
add("ensure-active-dkim", "ensure_dkim_decision",
    {"domain_state": "ACTIVE", "dkims": DKIMS})
add("ensure-first-fallback", "ensure_dkim_decision",
    {"domain_state": "active",
     "dkims": [{"id": "d1", "lifecycle-state": "CREATING"}]})
add("ensure-create-new", "ensure_dkim_decision",
    {"domain_state": "ACTIVE", "dkims": []})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
