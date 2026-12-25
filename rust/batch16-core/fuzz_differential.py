#!/usr/bin/env python3
"""Randomized differential: Rust vs Python spec, 100 rounds x 10 ops."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch16_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch16-core"
random.seed(20261225)
REGIONS = ["ap-singapore-1", "ap-seoul-1", "us-sanjose-1",
           "us-chicago-1", "eu-frankfurt-1", None, ""]
NAMES = ["DEFAULT", "甲账号", "乙账号", "acct2", "zeta", "alpha"]

def profiles():
    names = random.sample(NAMES, random.randint(0, 4))
    return {n: {"region": random.choice(REGIONS),
                "tenancy": random.choice(
                    ["ocid1.tenancy.oc1..fakeaaaa1111", "", None])}
            for n in names}

def gen(op):
    if op == "resolve_compartment":
        return {"profile": random.choice(NAMES + ["nope", None]),
                "file_profiles": profiles(),
                "env_value": random.choice(
                    ["ocid1.compartment.oc1..fakebbbb2222", "",
                     "ocid1.tenancy.oc1..xxxxxxxx", None])}
    if op == "parse_env_compartments":
        pool = ["MBOT_COMPARTMENT_a=ocid1.compartment.oc1..fake1111",
                "MBOT_COMPARTMENT_b='ocid1.compartment.oc1..fake2222'",
                'MBOT_COMPARTMENT_c="x=y"', "OTHER=z",
                "MBOT_COMPARTMENT_noeq", "MBOT_COMPARTMENT_=",
                "MBOT_COMPARTMENT_d = spaced", "  MBOT_COMPARTMENT_e=v  "]
        return {"lines": [random.choice(pool)
                          for _ in range(random.randint(0, 5))]}
    if op == "effective_default_profile":
        return {"profiles": profiles()}
    if op == "quote_env_value":
        return {"value": random.choice(
            ["", "abc-123", "a b", "it's", "中文", None, 42, 1.5, True,
             "a;b", "x/y.z", "$HOME", "a'b'c"])}
    if op in ("profile_needs_suffix", "profile_display_name",
              "profile_display_name_list"):
        return {"name": random.choice(NAMES + ["不存在"]),
                "profiles": profiles(),
                "region_count": random.choice([None, 0, 1, 2, 3, 2.0])}
    if op == "pick_subnet":
        subs = []
        for i in range(random.randint(0, 4)):
            subs.append({
                "id": f"ocid1.subnet.oc1..fake{i:04d}",
                "display-name": random.choice(
                    ["public-subnet", "private", "PUBLIC-2", "", None]),
                "lifecycle-state": random.choice(
                    ["AVAILABLE", "TERMINATED", "PROVISIONING"])})
        return {"subnets": subs}
    if op == "is_allowed":
        return {"user_id": random.choice([111, 222, "111", None]),
                "allowed": random.choice([[111, 222], [], None, [111]])}
    return {"profile": random.choice(NAMES + ["", None, "不存在"]),
            "profiles": profiles(),
            "default_profile": random.choice(NAMES + [None])}

OPS = ["resolve_compartment", "parse_env_compartments",
       "effective_default_profile", "quote_env_value",
       "profile_needs_suffix", "profile_display_name",
       "profile_display_name_list", "pick_subnet", "is_allowed",
       "get_profile_config"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
