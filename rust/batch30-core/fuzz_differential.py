#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch30_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch30-core"
random.seed(30)
OPS = ["extract_list", "is_valid_email", "is_valid_domain",
       "simplify_sender", "simplify_domain", "simplify_dkim",
       "active_dkim", "dns_records", "smtp_host", "ensure_dkim_decision"]
STATES = ["ACTIVE", "active", "CREATING", None, ""]


def dkims():
    return [{"id": f"d{i}", "lifecycle-state": random.choice(STATES),
             "dns-subdomain-name": random.choice(["sel", None, ""]),
             "cname-record-value": random.choice(
                 ["sel.example.net", None]),
             "txt-record-value": random.choice(["v=DKIM1", None])}
            for i in range(random.randint(0, 3))]


def gen(op):
    if op == "extract_list":
        return {"result": random.choice(
            [{"data": [1, 2]}, {"data": "x"}, {}, [1], None, "x"])}
    if op == "is_valid_email":
        return {"email": random.choice(
            ["a@example.com", "a@example", "a b@example.com", "",
             None, "x@y.example.org"])}
    if op == "is_valid_domain":
        return {"name": random.choice(
            ["example.com", "mail.example.com", "-bad.com", "example",
             "", None, "a..b.com"])}
    if op in ("simplify_sender", "simplify_domain", "simplify_dkim"):
        return {"item": random.choice(
            [{}, None, {"id": "x1", "name": "example.com",
                        "lifecycle-state": "ACTIVE", "extra": 1}])}
    if op == "active_dkim":
        return {"domain": random.choice(
                    [{}, {"active-dkim-id": "d0"},
                     {"active-dkim-id": "nope"}, None]),
                "dkims": dkims()}
    if op == "dns_records":
        return {"domain_name": random.choice(
                    ["example.com", "example.com.", "", None]),
                "dkim": random.choice(dkims() + [None, {}])}
    if op == "smtp_host":
        return {"region": random.choice(
            ["ap-singapore-1", "us-sanjose-1", "", None, 42])}
    return {"domain_state": random.choice(STATES + ["FAILED"]),
            "dkims": dkims()}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = dispatch(op, inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} matched")
sys.exit(1 if fails else 0)
