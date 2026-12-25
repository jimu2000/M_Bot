#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import copy
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch44_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch44-core"
random.seed(44)
OPS = ["make_key", "cache_get", "cache_put", "cache_clear",
       "cached_decision", "prewarm_due", "prewarm_success_count",
       "vnic_ids", "vnic_mapping", "singleflight_decision",
       "cache_constants"]
PROFILES = ["prof-a", "prof-b", "", None]
KINDS = ["instances", "boot_volumes", "vnic_attachments",
         "vnic_public_ips", "unknown"]
VALUES = [None, 0, False, "", [], [1, 2], {"id": "inst-1"}, "text"]


def rand_key():
    return [random.choice(PROFILES), random.choice(["ap-singapore-1", "r"]),
            random.choice(["comp-fake", "comp-fake2"]),
            random.choice(KINDS)]


def rand_cache():
    cache = []
    for _ in range(random.randint(0, 4)):
        cache.append({
            "key": rand_key(),
            "expires": random.choice([900, 1000, 1010, 1030, 2000, None]),
            "value": copy.deepcopy(random.choice(VALUES)),
            "cli": random.choice([None, ["compute", "instance", "list"], []]),
            "compartment_id": random.choice(["comp-fake", None])})
    return cache


def gen(op):
    if op == "make_key":
        return {"profile": random.choice(PROFILES),
                "region": random.choice(["ap-singapore-1", None]),
                "compartment": random.choice(["comp-fake", None]),
                "kind": random.choice(KINDS)}
    if op in ("cache_get", "cached_decision"):
        return {"cache": rand_cache(), "key": rand_key(),
                "refresh": random.choice([True, False, None, 1]),
                "now": random.choice([950, 1000, 1010, 1030])}
    if op == "cache_put":
        return {"cache": rand_cache(), "key": rand_key(),
                "value": copy.deepcopy(random.choice(VALUES)),
                "cli": random.choice([None, ["compute", "instance", "list"]]),
                "compartment": random.choice(["comp-fake", None]),
                "now": random.choice([1000, 1000.5, 2000])}
    if op == "cache_clear":
        return {"cache": rand_cache(),
                "profile": random.choice(PROFILES + ["prof-z"])}
    if op == "prewarm_due":
        return {"cache": rand_cache(),
                "now": random.choice([950, 1000, 1020, 2000])}
    if op == "prewarm_success_count":
        return {"results": [{"kind": random.choice(KINDS),
                             "success": random.choice([True, False, 1, None])}
                            for _ in range(random.randint(0, 5))]}
    if op == "vnic_ids":
        return {"attachments": [
            {"vnic-id": random.choice(["vnic-1", "vnic-2", "", None])}
            for _ in range(random.randint(0, 5))]}
    if op == "vnic_mapping":
        ids = [random.choice(["vnic-1", "vnic-2", "vnic-3"])
               for _ in range(random.randint(0, 4))]
        return {"ids": ids, "results": [
            {"success": random.choice([True, False]),
             "vnic": random.choice([None, {},
                                    {"is-primary": random.choice([True, 1, 0]),
                                     "public-ip": random.choice(
                                         ["203.0.113.7", None])}])}
            for _ in range(random.randint(0, 4))]}
    if op == "singleflight_decision":
        return {"inflight": [rand_key() for _ in range(random.randint(0, 3))],
                "key": rand_key()}
    return {}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, copy.deepcopy(inp))
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("ok") is not True \
                or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, payload, p.returncode, p.stdout.strip(),
                  "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
