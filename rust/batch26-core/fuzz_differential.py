#!/usr/bin/env python3
"""Randomized differential: Python spec vs Rust binary."""
import json, pathlib, random, subprocess
from batch26_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch26-core"
random.seed(20261225)

def inst(i):
    d = {"id": random.choice([f"fake-{i}", "", None]),
         "display_name": random.choice(["A", "B", None, ""]),
         "ocpus": random.choice([0, 1, 2, 3, 4, None]),
         "memory_gb": random.choice([0, 1, 6, 12, 24, None])}
    if random.random() < 0.3:
        d["shape-config"] = {"ocpus": random.choice([1, 2, 4]),
                             "memory-in-gbs": random.choice([6, 12, 24])}
    return d

def gen(op):
    if op == "fmt_num":
        return {"n": random.choice([0, 1, 4.0, 4.5, -2.0, "x", None, True])}
    if op == "audit_account":
        return {"usage": {"ocpu_limit": random.choice([0, 4, None]),
                          "memory_limit_gb": random.choice([0, 24]),
                          "ocpu_used": random.choice([0, 2, 6]),
                          "memory_used_gb": random.choice([0, 6, 30]),
                          "instances": [inst(i) for i in range(random.randint(0, 3))]}}
    if op == "audit_summary":
        return {"accounts": [
            {"ok": random.choice([True, False]), "over": random.choice([True, False]),
             "overOcpu": random.choice([0, 2]), "overMem": random.choice([0, 6]),
             "usedOcpu": random.choice([0, 4]), "usedMem": random.choice([0, 24]),
             "instances": [1] * random.randint(0, 3)}
            for _ in range(random.randint(0, 4))]}
    if op == "normalize_instances":
        return {"instances": [inst(i) for i in range(random.randint(0, 4))]}
    if op == "even_split":
        n = random.randint(0, 5)
        return {"values": [random.randint(0, 24) for _ in range(n)],
                "target": random.randint(0, 30),
                "floors": [random.randint(0, 4) for _ in range(n)],
                "ceilings": [random.choice([4, 24]) for _ in range(n)]}
    if op == "downscale_plan":
        return {"instances": [inst(i) for i in range(random.randint(0, 4))],
                "target_ocpu": random.choice([0, 1, 2, 4, 8, 16, True, 4.0]),
                "target_mem": random.choice([0, 1, 6, 24, 48, 96])}
    return {"result": {"status": random.choice(["done", "cancelled", "x", None]),
                       "done": [{"name": "A"}] * random.randint(0, 2),
                       "failed": [{"name": "B", "error": "e"}] * random.randint(0, 2),
                       "skipped": [{"name": "C"}] * random.randint(0, 2)}}

OPS = ["fmt_num", "audit_account", "audit_summary", "normalize_instances",
       "even_split", "downscale_plan", "format_downscale_report"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"schema_version": 1, "op": op,
                                             "input": inp}, ensure_ascii=False))
        try:
            got = json.loads(p.stdout).get("result")
        except Exception:
            got = None
        if p.returncode != 0 or got != expected:
            fails += 1
            print("FAIL", op, inp, "got", p.stdout.strip(), "want", expected)
print(f"{total - fails}/{total} matched")
raise SystemExit(1 if fails else 0)
