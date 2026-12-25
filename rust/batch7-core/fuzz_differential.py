#!/usr/bin/env python3
"""Random differential fuzz vs Python spec. Synthetic fake credentials only."""
import json, pathlib, random, subprocess, sys
from batch7_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch7-core"
random.seed(20261225)
VALS = [None, "", "fake-token", "fake-key", "a@example.com", 0, 1, True, False, []]
EMAILS = [None, "", "alice@example.com", "@x.example", "nope", "é@x.example", "a@b@c"]
LINES = ["CF_Key=fake-1", "export CF_Email=a@example.com", "CF_Key='fake-2'",
         'CF_Email="b@example.com"', "# CF_Key=x", "OTHER=1", "",
         "export CF_Key = fake-3", "CF_Key=", "echo hi"]
def rnd_cfg():
    return {k: random.choice(VALS) for k in ("api_token", "api_key", "email")}
def rnd_input(op):
    if op == "default_config":
        return {}
    if op in ("cf_configured", "cf_auth_mode"):
        return {"cfg": random.choice([rnd_cfg(), None, {}, "x"])}
    if op == "mask_cf_email":
        return {"email": random.choice(EMAILS)}
    if op == "validate_precheck":
        return {k: random.choice(VALS) for k in
                ("client_available", "api_token", "api_key", "email")}
    if op == "extract_cf_from_script":
        return {"text": "\n".join(random.choice(LINES)
                                  for _ in range(random.randint(0, 5)))}
    return {"configured": random.choice(VALS),
            "lang": random.choice(["zh", "en", None, "fr"])}
OPS = ["default_config", "cf_configured", "cf_auth_mode", "mask_cf_email",
       "validate_precheck", "extract_cf_from_script", "guard_key_label"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = rnd_input(op)
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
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
