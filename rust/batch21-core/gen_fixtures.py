#!/usr/bin/env python3
import json, pathlib
from batch21_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

U1 = "ocid1.user.oc1..fakeaaaa1111"
U2 = "ocid1.user.oc1..fakebbbb2222"
DATA = {"regions": [
    {"region": "ap-singapore-1", "cidrs": [
        {"cidr": "203.0.113.0/24", "tags": ["OCI"]},
        {"cidr": "198.51.100.0/24", "tags": ["OCI", "OTHER"]},
        {"cidr": "203.0.113.0/24", "tags": ["OCI"]},
        {"cidr": "2001:db8::/32", "tags": ["OCI"]},
        {"cidr": "192.0.2.0/24", "tags": ["OTHER"]},
        {"cidr": "192.0.2.128/25"},
        {"cidr": 123, "tags": ["OCI"]},
        "junk"]},
    {"region": "ap-singapore-1", "cidrs": [
        {"cidr": "192.0.2.0/24", "tags": ["OCI"]}]},
    {"region": "us-sanjose-1", "cidrs": [
        {"cidr": "192.0.2.0/24", "tags": ["OCI"]}]}]}

add("parse-ok", "parse_public_ip_ranges", {"text": json.dumps(DATA)})
add("parse-bad", "parse_public_ip_ranges", {"text": "not json"})
add("parse-list", "parse_public_ip_ranges", {"text": "[1,2]"})
add("parse-null", "parse_public_ip_ranges", {"text": "null"})
add("parse-nonstring", "parse_public_ip_ranges", {"text": 42})
add("extract-sg", "extract_segments", {"data": DATA, "region": "ap-singapore-1"})
add("extract-sj", "extract_segments", {"data": DATA, "region": "us-sanjose-1"})
add("extract-none", "extract_segments", {"data": DATA, "region": "eu-frankfurt-1"})
add("extract-nondict", "extract_segments", {"data": [1], "region": "ap-singapore-1"})
add("extract-noregions", "extract_segments", {"data": {}, "region": "x"})
add("cache-fresh", "cache_status",
    {"has_cache": True, "parse_ok": True, "mtime": 1700000000, "now": 1700000100})
add("cache-boundary", "cache_status",
    {"has_cache": True, "parse_ok": True, "mtime": 100, "now": 100 + 604800})
add("cache-stale", "cache_status",
    {"has_cache": True, "parse_ok": True, "mtime": 100, "now": 100 + 604801})
add("cache-none", "cache_status",
    {"has_cache": False, "parse_ok": True, "mtime": 100, "now": 100})
add("cache-badparse", "cache_status",
    {"has_cache": True, "parse_ok": False, "mtime": 100, "now": 100})
add("cache-custom-age", "cache_status",
    {"has_cache": True, "parse_ok": True, "mtime": 0, "now": 50, "max_age": 10})
for name, inp in [
    ("load-cache", {"has_cache": True, "parse_ok": True, "mtime": 100, "now": 200,
                    "fetch_ok": True, "fetched_parse_ok": True}),
    ("load-fresh", {"has_cache": True, "parse_ok": True, "mtime": 0, "now": 9999999,
                    "fetch_ok": True, "fetched_parse_ok": True}),
    ("load-stale", {"has_cache": True, "parse_ok": True, "mtime": 0, "now": 9999999,
                    "fetch_ok": False, "fetched_parse_ok": False}),
    ("load-stale-badfetch", {"has_cache": True, "parse_ok": True, "mtime": 0,
                             "now": 9999999, "fetch_ok": True,
                             "fetched_parse_ok": False}),
    ("load-none", {"has_cache": False, "parse_ok": False, "mtime": 0, "now": 50,
                   "fetch_ok": False, "fetched_parse_ok": False}),
    ("load-fresh-nocache", {"has_cache": False, "parse_ok": False, "mtime": 0,
                            "now": 1700000000, "fetch_ok": True,
                            "fetched_parse_ok": True}),
]:
    add(name, "load_decision", inp)
for i, v in enumerate([U1, f"  {U1}  ", "ocid1.user.", "ocid1.tenancy.oc1..fake",
                       "ocid1.user.oc1..has space", "", None, 42]):
    add(f"valid-{i}", "is_valid_user_ocid", {"ocid": v})
for i, v in enumerate([U1, "abc", "abcde", "", None, 42, "  abcde  "]):
    add(f"short-{i}", "short_ocid", {"ocid": v})
add("prot-dict", "parse_protected_admin_list",
    {"data": {"ocids": [U2, U1, U2]}, "file_missing": False})
add("prot-list", "parse_protected_admin_list", {"data": [U1]})
add("prot-missing", "parse_protected_admin_list",
    {"data": {"ocids": [U1]}, "file_missing": True})
add("prot-noocids", "parse_protected_admin_list", {"data": {}})
add("prot-ocids-nolist", "parse_protected_admin_list", {"data": {"ocids": U1}})
add("prot-bad-item", "parse_protected_admin_list", {"data": [U1, "junk"]})
add("prot-scalar", "parse_protected_admin_list", {"data": "junk"})
add("prot-empty", "parse_protected_admin_list", {"data": []})
for name, inp in [
    ("boot-missing", {"env_value": "1", "ocids": [], "status": "missing"}),
    ("boot-corrupt", {"env_value": "1", "ocids": [], "status": "corrupt"}),
    ("boot-present-empty", {"env_value": "1", "ocids": [], "status": "present"}),
    ("boot-present-full", {"env_value": "1", "ocids": [U1], "status": "present"}),
    ("boot-env-off", {"env_value": "0", "ocids": [], "status": "missing"}),
    ("boot-env-int", {"env_value": 1, "ocids": [], "status": "missing"}),
]:
    add(name, "bootstrap_allowed", inp)
add("isprot-yes", "is_protected_admin", {"ocid": f" {U1} ", "protected": [U1, U2]})
add("isprot-no", "is_protected_admin", {"ocid": U1, "protected": [U2]})
add("isprot-empty", "is_protected_admin", {"ocid": "  ", "protected": [""]})
add("require-blocked", "require_not_protected", {"ocid": U1, "protected": [U1]})
add("require-ok", "require_not_protected", {"ocid": U1, "protected": [U2]})
for name, inp in [
    ("caller-in", {"caller": U1, "protected": [U1]}),
    ("caller-out", {"caller": U1, "protected": [U2]}),
    ("caller-empty-allow", {"caller": U1, "protected": [], "allow_empty": True}),
    ("caller-empty-deny", {"caller": U1, "protected": [], "allow_empty": False}),
    ("caller-none-corrupt", {"caller": U1, "protected": None, "status": "corrupt",
                             "ocids": [U1], "bootstrap": True}),
    ("caller-none-ocids", {"caller": U1, "protected": None, "status": "present",
                           "ocids": [U1]}),
    ("caller-none-boot", {"caller": U1, "protected": None, "status": "missing",
                          "ocids": [], "bootstrap": True}),
    ("caller-none-noboot", {"caller": U1, "protected": None, "status": "present",
                            "ocids": [], "bootstrap": False}),
]:
    add(name, "caller_may_manage", inp)
USERS = [{"id": U1, "name": "a"}, {"id": U2, "name": "b"}, {"name": "c"}, "junk"]
add("filter-hide", "filter_protected_users",
    {"users": USERS, "caller": U2, "protected": [U1]})
add("filter-caller-protected", "filter_protected_users",
    {"users": USERS, "caller": U1, "protected": [U1]})
add("filter-empty-protected", "filter_protected_users",
    {"users": USERS, "caller": U2, "protected": []})
add("filter-none-protected", "filter_protected_users",
    {"users": USERS, "caller": U2, "protected": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(cases)} fixtures")
