#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import copy
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch43_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch43-core"
random.seed(43)
OPS = ["answer_from_indices", "captcha_svg", "create_decision",
       "verify_decision", "rate_decision", "cleanup_captchas",
       "cleanup_rate", "captcha_constants"]
ANSWERS = ["AbC", "xYz9", "23456", "", None, 123, "QwErTy"]
IDS = ["a", "b", "c", "", None, "id-fake"]


def captcha_records():
    recs = {}
    for rid in random.sample(["a", "b", "c", "d"], random.randint(0, 4)):
        recs[rid] = {"answer": random.choice(ANSWERS),
                     "expires": random.choice([100, 500, 1000, 100.5, None])}
    return recs


def rate_records():
    recs = {}
    for key in random.sample(["203.0.113.7", "198.51.100.9", "k", ""],
                             random.randint(0, 4)):
        recs[key] = {"window_start": random.choice([900, 940, 1000, 1030]),
                     "count": random.choice([1, 3, 19, 20, 25])}
    return recs


def gen(op):
    if op == "answer_from_indices":
        return {"indices": [random.randint(-70, 120)
                            for _ in range(random.randint(0, 7))],
                "length": random.choice([None, 0, 1, 5, 8, -1])}
    if op == "captcha_svg":
        return {"answer": random.choice(["Ab3Xy", "Z", "", "23456", "<&>"]),
                "randoms": [random.randint(-20, 320)
                            for _ in range(random.randint(0, 40))]}
    if op == "create_decision":
        return {"records": captcha_records(),
                "now": random.choice([50, 100, 500, 1000]),
                "expire_seconds": random.choice([None, 60, 300, 0]),
                "max_stored": random.choice([None, 0, 1, 2, 1000]),
                "new_id": random.choice(IDS),
                "answer": random.choice(ANSWERS)}
    if op == "verify_decision":
        return {"records": captcha_records(),
                "captcha_id": random.choice(IDS),
                "answer": random.choice(ANSWERS + ["abc", "XYZ9"]),
                "now": random.choice([50, 100, 500, 1000])}
    if op == "rate_decision":
        return {"records": rate_records(),
                "key": random.choice(["203.0.113.7", "k", "", None]),
                "now": random.choice([960, 1000, 1030, 1060, 1061]),
                "limit": random.choice([None, 1, 20]),
                "window": random.choice([None, 60, 120])}
    if op == "cleanup_captchas":
        return {"records": captcha_records(),
                "now": random.choice([50, 100, 500, 1000])}
    if op == "cleanup_rate":
        return {"records": rate_records(),
                "now": random.choice([960, 1000, 1060]),
                "window": random.choice([None, 60, 200])}
    return {}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = dispatch(op, copy.deepcopy(inp))
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
