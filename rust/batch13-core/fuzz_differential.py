#!/usr/bin/env python3
import json, pathlib, random, subprocess
from batch13_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch13-core"
random.seed(42)
CODES = ["ap-singapore-1", "ap-seoul-1", "us-sanjose-1", "us-chicago-1",
         "eu-frankfurt-1", "", None]
STATUSES = ["running", "pending", "failed", "done", "x", None]
def make(op):
    if op == "get_region_label":
        return {"code": random.choice(CODES)}
    if op == "task_list_keyboard":
        return {"tasks": [random.choice([
                    {"id": random.choice([1, 2, "x9", None]),
                     "label": random.choice(["甲任务", "", None]),
                     "status": random.choice(STATUSES)}, None])
                    for _ in range(random.randint(0, 5))],
                "filter": random.choice(
                    ["running", "failed", "success", "all", "x", None])}
    if op == "profile_keyboard":
        names = random.sample(["DEFAULT", "ACCOUNT2", "ACCOUNT3"],
                              random.randint(0, 3))
        return {"profiles": names,
                "current": random.choice(names + [None, ""]),
                "labels": {n: random.choice(["显示名", "", None])
                           for n in names if random.random() < 0.7}}
    if op in ("profile_regions_keyboard", "quota_regions_keyboard"):
        regions = [{"region-name": random.choice(CODES),
                    "region-key": random.choice(["SIN", "SJC", "", None]),
                    "is-home-region": random.choice([True, False, None])}
                   for _ in range(random.randint(0, 4))]
        inp = {"profile": random.choice(["DEFAULT", "ACCOUNT2"]),
               "regions": regions}
        if op == "profile_regions_keyboard":
            inp["current"] = random.choice(CODES)
        return inp
    if op == "quota_accounts_keyboard":
        names = random.sample(["DEFAULT", "ACCOUNT2", "ACCOUNT3"],
                              random.randint(0, 3))
        return {"labels": {n: f"{n} 显示" for n in names}}
    if op == "domain_zones_keyboard":
        return {"zones": [random.choice([
                    {"name": random.choice(["example.com", "", None]),
                     "id": random.choice(["zone-fake-1", "", None]),
                     "status": random.choice(["active", "pending", "", None])},
                    None]) for _ in range(random.randint(0, 4))]}
    if op == "cf_extract_hosts_keyboard":
        return {"hosts": [random.choice([
                    {"display-name": random.choice(["甲机", "", None]),
                     "id": random.choice(
                         ["ocid1.instance.oc1..aaaa111111", "xy", "", None]),
                     "public-ip": random.choice(["203.0.113.9", "", None])},
                    None]) for _ in range(random.randint(0, 4))]}
    return {}
ops = ["get_region_label", "task_list_keyboard", "profile_keyboard",
       "profile_regions_keyboard", "quota_accounts_keyboard",
       "quota_regions_keyboard", "domain_zones_keyboard",
       "cf_config_keyboard", "cf_add_mode_keyboard", "cf_manage_keyboard",
       "cf_delete_confirm_keyboard", "cf_extract_hosts_keyboard",
       "cf_cancel_keyboard", "back_to_oracle_keyboard"]
fails = total = 0
for _ in range(100):
    for op in ops:
        inp = make(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
            input=json.dumps({"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False))
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "want", expected)
print(f"fuzz {total-fails}/{total} matched")
raise SystemExit(1 if fails else 0)
