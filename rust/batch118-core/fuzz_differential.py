#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import copy, json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch118_pure_spec import OPS
from gen_fixtures import BASE, VARIANTS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "rust" / "target" / "release" / "mbot-batch118-core"
random.seed(118)
fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = copy.deepcopy(BASE[op])
        for _ in range(random.randint(0, 3)):
            inp.update(copy.deepcopy(random.choice(VARIANTS)))
        total += 1
        expected = OPS[op](copy.deepcopy(inp))
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            if fails <= 5:
                print("FAIL", op, json.dumps(inp, ensure_ascii=False),
                      p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
