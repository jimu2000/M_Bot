#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import copy
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch45_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch45-core"
random.seed(45)
OPS = ["current_user_decision", "recent_auth_decision", "actor_role_info",
       "require_privileged", "require_admin", "regions_cache_hit",
       "region_codes", "region_counts", "effective_region",
       "validate_region", "client_key", "client_cache_clear",
       "oci_status", "error_response", "sanitized_error_response",
       "oci_error_response"]
ROLES = ["super_admin", "iam_admin", "readonly", "bot_api", "custom",
         None, ""]
REGIONS = ["ap-singapore-1", "us-chicago-1", "ap-seoul-1", None, ""]
KINDS = ["NotFoundError", "AuthError", "RateLimitError",
         "QuotaExceededError", "OutOfCapacityError", "OCIError",
         "SubError", None]
VALUES = [None, 0, 1, False, True, "", "prof-a", [], ["r1"], {"k": 1}]


def rand_info():
    if random.random() < 0.2:
        return copy.deepcopy(random.choice([None, {}, "junk"]))
    info = {"role": random.choice(ROLES)}
    if random.random() < 0.7:
        info["label"] = random.choice(
            ["超级管理员", "只读用户", "", None, "自定义"])
    return info


def rand_cache():
    cache = []
    for _ in range(random.randint(0, 4)):
        cache.append(random.choice([
            {"key": [random.choice(["prof-a", "prof-b", None]),
                     random.choice(REGIONS)], "client": "c"},
            {"nokey": True}, "junk", None]))
    return cache


def gen(op):
    if op == "current_user_decision":
        return {"username": copy.deepcopy(random.choice(VALUES))}
    if op == "recent_auth_decision":
        return {"username": copy.deepcopy(random.choice(VALUES)),
                "fresh": copy.deepcopy(random.choice(VALUES))}
    if op == "actor_role_info":
        return {"role": random.choice(ROLES),
                "actor": copy.deepcopy(random.choice(VALUES)),
                "failed": copy.deepcopy(random.choice(VALUES))}
    if op in ("require_privileged", "require_admin"):
        return {"info": rand_info()}
    if op == "regions_cache_hit":
        return {"regions": random.choice(
                    [None, {}, {"prof-a": ["r1"]}, ["r1"], "x"]),
                "at": random.choice([0, 1000, 1000.5, None, "x"]),
                "now": random.choice([1000, 4599, 4600, 5000, None])}
    if op == "region_codes":
        return {"data": random.choice([
            None, {}, [{"region-name": random.choice(REGIONS)},
                       {"other": 1}, "junk",
                       {"region-name": random.choice(REGIONS)}]])}
    if op == "region_counts":
        return {"regions": random.choice([
            None, {}, {"prof-a": ["r1", "r2"], "prof-b": [],
                       "prof-c": "nope", "prof-d": None}])}
    if op == "effective_region":
        return {"region": random.choice(REGIONS),
                "home": random.choice(REGIONS)}
    if op == "validate_region":
        return {"name": random.choice(["prof-a", None, 1]),
                "region": random.choice(REGIONS),
                "subs": random.choice([None, [], ["ap-singapore-1"],
                                       ["us-chicago-1", "ap-seoul-1"],
                                       {"ap-singapore-1": True}])}
    if op == "client_key":
        return {"name": random.choice(["prof-a", None]),
                "region": random.choice(REGIONS),
                "home": random.choice(REGIONS)}
    if op == "client_cache_clear":
        return {"cache": rand_cache(),
                "profile": random.choice(["prof-a", "prof-b", None, ""])}
    if op in ("oci_status", "oci_error_response"):
        chain = [random.choice(KINDS) for _ in range(random.randint(0, 3))]
        return {"kind": random.choice(KINDS), "chain": chain}
    if op == "error_response":
        return {"message": random.choice(["raw", None]),
                "status": random.choice([None, 0, 400, 403, 500]),
                "extra": random.choice([None, {}, {"code": "x"},
                                        {"ok": True, "error": "覆盖"}]),
                "sanitized": random.choice(["操作失败", "", None])}
    if op == "sanitized_error_response":
        return {"status": random.choice([None, 400, 502]),
                "fallback": random.choice([None, "", "OCI 调用失败"])}
    raise KeyError(op)


def main(rounds=100):
    fails = 0
    total = 0
    for _ in range(rounds):
        for op in OPS:
            inp = gen(op)
            expected = dispatch(op, copy.deepcopy(inp))
            payload = json.dumps(
                {"schema_version": 1, "op": op, "input": inp},
                ensure_ascii=False)
            proc = subprocess.run([str(BIN)], input=payload,
                                  capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(proc.stdout)
            except Exception:
                resp = {}
            if proc.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, payload, proc.stdout.strip(),
                      "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
