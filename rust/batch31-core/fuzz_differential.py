#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch31_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch31-core"
random.seed(31)
OPS = ["parse_allowlist", "bound_profile", "profile_allowed",
       "resolve_profile", "extract_data", "validate_bucket_name",
       "simplify_bucket", "simplify_object", "namespace_decision",
       "upload_validate"]
PROFILES = ["alpha", "beta", "gamma", "zzz", "", None, " alpha ", "   "]
LISTS = [None, [], ["alpha"], ["alpha", "beta"], ["beta", "gamma"]]


def gen(op):
    if op == "parse_allowlist":
        return {"value": random.choice(
            ["alpha,beta", " a ,, b ", "", None, 7, "solo", ",,"])}
    if op == "bound_profile":
        return {"default": random.choice(PROFILES),
                "allowlist": random.choice(LISTS)}
    if op == "profile_allowed":
        return {"profile": random.choice(PROFILES),
                "configured": random.choice(LISTS),
                "allowlist": random.choice(LISTS)}
    if op == "resolve_profile":
        return {"requested": random.choice(PROFILES),
                "default": random.choice(PROFILES),
                "configured": random.choice(LISTS),
                "allowlist": random.choice(LISTS)}
    if op == "extract_data":
        return {"result": random.choice(
            [{"data": [1]}, {"data": None}, {}, [2], None, "x", 3])}
    if op == "validate_bucket_name":
        return {"name": random.choice(
            ["ok-bucket", "a.b", "-bad", "Bad", "", None, 9, "a'b",
             "x" * 64, "0k", "bad_name"])}
    if op in ("simplify_bucket", "simplify_object"):
        return {"item": random.choice(
            [{}, None, {"name": "b1", "size": 5, "extra": 1,
                        "storage-tier": "Standard"}])}
    if op == "namespace_decision":
        return {"namespace": random.choice(["ns1", "", None]),
                "fetched": random.choice(["ns2", "", None, 3])}
    return {"bucket": random.choice(["ok-bucket", "Bad", None]),
            "object_name": random.choice(["o.txt", "", None, 4]),
            "file_exists": random.choice([True, False]),
            "file_path": random.choice(["/tmp/o.txt", None])}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        want = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        total += 1
        try:
            got = json.loads(p.stdout).get("result")
        except Exception:
            got = None
        if p.returncode != 0 or got != want:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "want", want)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
