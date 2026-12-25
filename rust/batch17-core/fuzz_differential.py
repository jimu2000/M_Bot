#!/usr/bin/env python3
"""Randomized differential: Rust vs Python spec, 100 rounds x 7 ops."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch17_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch17-core"
random.seed(20261225)
KEYS = ["", None, "fake", "1234567890", "12345678901",
        "fake-key-1234567890", "  fake-key-abcdef  ", "   "]
IDS = ["i1", "i2", "甲机", ""]

def cfg():
    return random.choice([
        None, {}, {"api_key": random.choice(KEYS)},
        {"api_key": "fake-key-1234567890",
         "enabled": {"i1": {"profile": "DEFAULT",
                            "region": "ap-singapore-1",
                            "name": "甲机", "ip": "203.0.113.10"}},
         "last_check": {"i1": {"verdict": "healthy", "at": "t0"}},
         "extra": 1},
        {"enabled": None, "last_check": ""}])

def gen(op):
    if op == "normalize_gfw_config":
        return {"data": cfg()}
    if op == "is_gfw_configured":
        return {"cfg": cfg()}
    if op == "mask_api_key":
        return {"key": random.choice(KEYS)}
    if op == "set_instance_enabled":
        return {"cfg": cfg(), "instance_id": random.choice(IDS),
                "enabled": random.choice([True, False]),
                "profile": random.choice(["acct2", "", None]),
                "region": random.choice(["us-sanjose-1", "", None]),
                "name": random.choice(["乙机", "", None]),
                "ip": random.choice(["203.0.113.11", "", None]),
                "default_profile": "DEFAULT",
                "default_region": "ap-singapore-1"}
    if op == "record_check":
        return {"cfg": cfg(), "instance_id": random.choice(IDS),
                "record": random.choice([
                    {"verdict": "blocked", "reachable": 1},
                    {"verdict": "healthy"}, {}, None]),
                "at": random.choice(["2026-12-25 15:00:00", 123, None])}
    if op == "evaluate_results":
        pool = [{"result": [{"rtt": 12}]}, {"result": [{"rtt": None}]},
                {"result": []}, {"result": "x"}, {},
                {"result": [{"rtt": 0}, "x"]}, None]
        return {"results": [random.choice(pool)
                            for _ in range(random.randint(0, 6))]}
    return {"verdict": random.choice(
        ["blocked", "healthy", "unknown", "", None,
         {"verdict": "blocked"}, {"verdict": "healthy"}, {}])}

OPS = ["normalize_gfw_config", "is_gfw_configured", "mask_api_key",
       "set_instance_enabled", "record_check", "evaluate_results",
       "verdict_to_blocked"]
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
