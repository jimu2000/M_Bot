#!/usr/bin/env python3
"""Random differential fuzz vs Python spec."""
import copy, json, pathlib, random, subprocess, sys
from batch5_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target/release/mbot-batch5-core"
rng = random.Random(20261225)
SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", "BM.Standard.E5.Flex",
          "", None, "custom.x", "VM.Standard.", "A1"]
STATES = ["RUNNING", "stopped", "TERMINATED", "PROVISIONING", "", None]
URLS = ["https://api.day.app/fakeKey123456", "http://192.0.2.1:8080/abcdefgh",
        "", None, "https://h/", "api.day.app/key12345",
        "https://user:pass@h.example/xyz98765?a=b", "/only/path1234",
        "https://[::1]/abcd1234", "https://[bad/abcd"]
fails = total = 0
for i in range(100):
    inst = {"display-name": rng.choice(["vm1", "", None]),
            "id": rng.choice(["ocid1.instance.oc1..abcdef123456", "xy", None]),
            "shape": rng.choice(SHAPES),
            "public-ip": rng.choice(["203.0.113.9", "", None]),
            "state": rng.choice(STATES)}
    cases = [
        ("menu_page", {"page": rng.choice([0, 1, 2, 3, -2, 99, None, "2"])}),
        ("short_shape", {"shape": rng.choice(SHAPES)}),
        ("instance_button_text", {"inst": inst}),
        ("mask_bark_url", {"url": rng.choice(URLS)}),
        ("bark_configured", {"cfg": {"url": rng.choice(["https://x", "", None]),
                                      "key": "a" * rng.choice([0, 31, 32, 33])}}),
    ]
    for op, inp in cases:
        total += 1
        expected = dispatch(op, copy.deepcopy(inp))
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
