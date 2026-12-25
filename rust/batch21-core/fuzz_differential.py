#!/usr/bin/env python3
"""Random differential fuzz: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
from batch21_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch21-core"
random.seed(21)
U = ["ocid1.user.oc1..fakeaaaa1111", "ocid1.user.oc1..fakebbbb2222",
     "ocid1.tenancy.oc1..fake", "junk", "", None, 42]
def ocids(): return random.sample(U, random.randint(0, 3))
def gen(op):
    if op == "parse_public_ip_ranges":
        return {"text": random.choice(['{"a":1}', "[]", "x", "null", '{"regions":[]}'])}
    if op == "extract_segments":
        data = {"regions": [{"region": random.choice(["ap-singapore-1", "x"]),
                             "cidrs": [{"cidr": random.choice(
                                 ["203.0.113.0/24", "2001:db8::/32", "192.0.2.0/24"]),
                                 "tags": random.choice([["OCI"], [], None])}
                                 for _ in range(random.randint(0, 4))]}]}
        return {"data": data, "region": random.choice(["ap-singapore-1", "x", None])}
    if op in ("cache_status", "load_decision"):
        m = random.choice([0, 100, 1700000000])
        return {"has_cache": random.choice([True, False]),
                "parse_ok": random.choice([True, False]), "mtime": m,
                "now": m + random.choice([0, 100, 604800, 604801]),
                "max_age": random.choice([None, 10, 604800]),
                "fetch_ok": random.choice([True, False]),
                "fetched_parse_ok": random.choice([True, False])}
    if op in ("is_valid_user_ocid", "short_ocid"):
        return {"ocid": random.choice(U)}
    if op == "parse_protected_admin_list":
        return {"data": random.choice([ocids(), {"ocids": ocids()}, {}, "x", None]),
                "file_missing": random.choice([True, False])}
    if op == "bootstrap_allowed":
        return {"env_value": random.choice(["1", "0", None, 1]),
                "ocids": ocids(),
                "status": random.choice(["missing", "corrupt", "present", None])}
    if op in ("is_protected_admin", "require_not_protected"):
        return {"ocid": random.choice(U), "protected": ocids()}
    if op == "caller_may_manage":
        return {"caller": random.choice(U),
                "protected": random.choice([None, ocids()]),
                "status": random.choice(["missing", "corrupt", "present"]),
                "bootstrap": random.choice([True, False]),
                "allow_empty": random.choice([True, False]), "ocids": ocids()}
    return {"users": [{"id": random.choice(U)} for _ in range(random.randint(0, 4))],
            "caller": random.choice(U), "protected": ocids()}
OPS = ["parse_public_ip_ranges", "extract_segments", "cache_status", "load_decision",
       "is_valid_user_ocid", "short_ocid", "parse_protected_admin_list",
       "bootstrap_allowed", "is_protected_admin", "require_not_protected",
       "caller_may_manage", "filter_protected_users"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op); total += 1
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                                            ensure_ascii=False))
        try: resp = json.loads(p.stdout)
        except Exception: resp = {}
        if p.returncode != 0 or resp.get("result") != dispatch(op, inp):
            fails += 1; print("FAIL", op, inp, p.stdout.strip(), dispatch(op, inp))
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
