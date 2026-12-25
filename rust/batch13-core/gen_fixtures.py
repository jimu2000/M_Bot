#!/usr/bin/env python3
import json, pathlib
from batch13_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for code in ["ap-singapore-1", "ap-seoul-1", "us-sanjose-1", "us-chicago-1",
             "eu-frankfurt-1", "", None]:
    add(f"region-{code}", "get_region_label", {"code": code})

TASKS = [
    {"id": 1, "label": "抢机甲", "status": "running"},
    {"id": 2, "label": "抢机乙", "status": "pending"},
    {"id": 3, "label": "抢机丙", "status": "failed"},
    {"id": 4, "status": "done"},
    {"id": 5, "label": "", "status": "running"},
    None,
]
for f in ["running", "failed", "success", "all", "bogus", None]:
    add(f"taskkb-{f}", "task_list_keyboard", {"tasks": TASKS, "filter": f})
add("taskkb-empty", "task_list_keyboard", {"tasks": [], "filter": "all"})
add("taskkb-null", "task_list_keyboard", {"tasks": None, "filter": "failed"})

add("profiles", "profile_keyboard",
    {"profiles": ["DEFAULT", "ACCOUNT2", "ACCOUNT3"], "current": "ACCOUNT2",
     "labels": {"DEFAULT": "新加坡主号", "ACCOUNT3": "芝加哥号"}})
add("profiles-empty", "profile_keyboard",
    {"profiles": [], "current": None, "labels": {}})
add("profiles-nolabels", "profile_keyboard",
    {"profiles": ["DEFAULT"], "current": "DEFAULT", "labels": None})
add("profiles-falsy-label", "profile_keyboard",
    {"profiles": ["DEFAULT", "ACCOUNT2"], "current": "",
     "labels": {"DEFAULT": ""}})

REGIONS = [
    {"region-name": "ap-singapore-1", "is-home-region": True},
    {"region-name": "us-sanjose-1", "region-key": "SJC", "is-home-region": False},
    {"region-key": "ap-seoul-1"},
    {},
    None,
]
add("profile-regions", "profile_regions_keyboard",
    {"profile": "DEFAULT", "regions": REGIONS, "current": "ap-singapore-1"})
add("profile-regions-nocurrent", "profile_regions_keyboard",
    {"profile": "ACCOUNT2", "regions": REGIONS, "current": None})
add("profile-regions-empty", "profile_regions_keyboard",
    {"profile": "DEFAULT", "regions": [], "current": "x"})
add("quota-regions", "quota_regions_keyboard",
    {"profile": "DEFAULT", "regions": REGIONS})
add("quota-regions-empty", "quota_regions_keyboard",
    {"profile": "DEFAULT", "regions": None})

add("quota-accounts", "quota_accounts_keyboard",
    {"labels": {"DEFAULT": "新加坡主号", "ACCOUNT2": "圣何塞号"}})
add("quota-accounts-empty", "quota_accounts_keyboard", {"labels": {}})
add("quota-accounts-null", "quota_accounts_keyboard", {"labels": None})

add("zones", "domain_zones_keyboard", {"zones": [
    {"name": "example.com", "id": "zone-fake-1", "status": "active"},
    {"name": "example.org", "id": "zone-fake-2", "status": "pending"},
    {"id": "zone-fake-3"},
    {"name": "", "id": "", "status": ""},
    {},
    None,
]})
add("zones-empty", "domain_zones_keyboard", {"zones": []})

for op in ["cf_config_keyboard", "cf_add_mode_keyboard", "cf_manage_keyboard",
           "cf_delete_confirm_keyboard", "cf_cancel_keyboard",
           "back_to_oracle_keyboard"]:
    add(op, op, {})

add("extract-hosts", "cf_extract_hosts_keyboard", {"hosts": [
    {"display-name": "甲机", "id": "ocid1.instance.oc1..aaaa111111",
     "public-ip": "203.0.113.9"},
    {"id": "ocid1.instance.oc1..bbbb222222", "public-ip": "203.0.113.10"},
    {"id": "xy"},
    {},
    None,
]})
add("extract-hosts-empty", "cf_extract_hosts_keyboard", {"hosts": []})
add("extract-hosts-null", "cf_extract_hosts_keyboard", {"hosts": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
