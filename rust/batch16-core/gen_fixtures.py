#!/usr/bin/env python3
import json, pathlib
from batch16_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

FAKE = "ocid1.tenancy.oc1..fakeaaaa1111"
FAKE2 = "ocid1.compartment.oc1..fakebbbb2222"
FP = {"DEFAULT": {"tenancy": FAKE, "region": "ap-singapore-1"},
      "acct2": {"tenancy": "", "region": "us-sanjose-1"},
      "acct3": {"region": "ap-singapore-1"}}

add("resolve-env", "resolve_compartment",
    {"profile": "DEFAULT", "file_profiles": FP, "env_value": FAKE2})
add("resolve-placeholder", "resolve_compartment",
    {"profile": "DEFAULT", "file_profiles": FP,
     "env_value": "ocid1.tenancy.oc1..xxxxxxxx"})
add("resolve-env-empty", "resolve_compartment",
    {"profile": "DEFAULT", "file_profiles": FP, "env_value": ""})
add("resolve-tenancy-empty", "resolve_compartment",
    {"profile": "acct2", "file_profiles": FP, "env_value": None})
add("resolve-missing", "resolve_compartment",
    {"profile": "nope", "file_profiles": FP, "env_value": None})
add("resolve-no-tenancy-key", "resolve_compartment",
    {"profile": "acct3", "file_profiles": FP, "env_value": None})

add("parse-basic", "parse_env_compartments", {"lines": [
    f"MBOT_COMPARTMENT_DEFAULT={FAKE}",
    f"MBOT_COMPARTMENT_acct2='{FAKE2}'",
    'MBOT_COMPARTMENT_acct3="ocid1.compartment.oc1..fakecccc3333"',
    "OTHER=x", "MBOT_COMPARTMENT_noeq", "MBOT_COMPARTMENT_=empty-name",
    "MBOT_COMPARTMENT_empty=", "  MBOT_COMPARTMENT_spaced = " + FAKE + "  ",
]})
add("parse-overwrite", "parse_env_compartments", {"lines": [
    "MBOT_COMPARTMENT_a=ocid1.compartment.oc1..fake1111",
    "MBOT_COMPARTMENT_a=ocid1.compartment.oc1..fake2222"]})
add("parse-empty", "parse_env_compartments", {"lines": []})
add("parse-eq-in-value", "parse_env_compartments",
    {"lines": ["MBOT_COMPARTMENT_a=x=y=z"]})

add("eff-empty", "effective_default_profile", {"profiles": {}})
add("eff-default", "effective_default_profile", {"profiles": FP})
add("eff-sg", "effective_default_profile", {"profiles": {
    "zeta": {"region": "ap-singapore-1"},
    "alpha": {"region": "ap-singapore-1"},
    "mid": {"region": "us-sanjose-1"}}})
add("eff-sorted", "effective_default_profile", {"profiles": {
    "zeta": {"region": "us-sanjose-1"},
    "alpha": {"region": "us-chicago-1"}}})
add("eff-nondict-cfg", "effective_default_profile",
    {"profiles": {"b": "x", "a": None}})

for i, v in enumerate(["", "abc-DEF_123", "a/b.c:d,e%f+g=h@i",
                       "has space", "it's", "中文值", None, 42, True,
                       "semi;colon", "dollar$sign"]):
    add(f"quote-{i}", "quote_env_value", {"value": v})

PROFILES = {"甲账号": {"region": "ap-singapore-1"},
            "乙账号": {"region": "ap-singapore-1"},
            "丙账号": {"region": "us-sanjose-1"},
            "丁账号": {"region": "eu-frankfurt-1"}}
add("suffix-first", "profile_needs_suffix",
    {"name": "甲账号", "profiles": PROFILES})
add("suffix-second", "profile_needs_suffix",
    {"name": "乙账号", "profiles": PROFILES})
add("suffix-unique", "profile_needs_suffix",
    {"name": "丙账号", "profiles": PROFILES})
add("suffix-missing", "profile_needs_suffix",
    {"name": "不存在", "profiles": PROFILES})

add("display-plain", "profile_display_name",
    {"name": "丙账号", "profiles": PROFILES, "region_count": 1})
add("display-suffix", "profile_display_name",
    {"name": "乙账号", "profiles": PROFILES, "region_count": None})
add("display-count", "profile_display_name",
    {"name": "甲账号", "profiles": PROFILES, "region_count": 3})
add("display-both", "profile_display_name",
    {"name": "乙账号", "profiles": PROFILES, "region_count": 2})
add("display-unknown-region", "profile_display_name",
    {"name": "丁账号", "profiles": PROFILES, "region_count": 0})
add("display-list-count", "profile_display_name_list",
    {"name": "甲账号", "profiles": PROFILES, "region_count": 3})
add("display-list-both", "profile_display_name_list",
    {"name": "乙账号", "profiles": PROFILES, "region_count": 2})
add("display-list-plain", "profile_display_name_list",
    {"name": "丙账号", "profiles": PROFILES, "region_count": 1})

def sn(name, state="AVAILABLE", sid="ocid1.subnet.oc1..fake0001"):
    return {"id": sid, "display-name": name, "lifecycle-state": state}
add("subnet-public", "pick_subnet", {"subnets": [
    sn("private-subnet"), sn("Public Subnet", sid="ocid1.subnet.oc1..fake0002"),
    sn("other")]})
add("subnet-single", "pick_subnet", {"subnets": [sn("only")]})
add("subnet-multi-none", "pick_subnet",
    {"subnets": [sn("a"), sn("b", sid="ocid1.subnet.oc1..fake0002")]})
add("subnet-none-avail", "pick_subnet",
    {"subnets": [sn("public-x", state="TERMINATED")]})
add("subnet-empty", "pick_subnet", {"subnets": []})
add("subnet-nondict", "pick_subnet",
    {"subnets": ["x", sn("solo", sid="ocid1.subnet.oc1..fake0003")]})
add("subnet-public-case", "pick_subnet", {"subnets": [
    sn("a"), sn("PUBLIC-2", sid="ocid1.subnet.oc1..fake0002")]})

add("allowed-yes", "is_allowed", {"user_id": 111, "allowed": [111, 222]})
add("allowed-no", "is_allowed", {"user_id": 333, "allowed": [111, 222]})
add("allowed-empty", "is_allowed", {"user_id": 111, "allowed": []})
add("allowed-none", "is_allowed", {"user_id": 111, "allowed": None})
add("allowed-str", "is_allowed", {"user_id": "111", "allowed": [111]})

add("cfg-hit", "get_profile_config",
    {"profile": "甲账号", "profiles": PROFILES, "default_profile": "丙账号"})
add("cfg-default", "get_profile_config",
    {"profile": "", "profiles": PROFILES, "default_profile": "丙账号"})
add("cfg-unknown", "get_profile_config",
    {"profile": "不存在", "profiles": PROFILES, "default_profile": "丙账号"})
add("cfg-unknown-empty", "get_profile_config",
    {"profile": None, "profiles": {}, "default_profile": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
