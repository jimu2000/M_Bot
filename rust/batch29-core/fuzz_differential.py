#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch29_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch29-core"
random.seed(29)
OPS = ["validate_rsa_key", "resolve_key_path", "simplify_console_create",
       "simplify_console_list", "rescue_step_defs", "rescue_step_title",
       "marker_match", "rescue_timeouts"]


def maybe(v):
    return random.choice([v, None, "", "fake-" + str(random.randint(0, 9))])


def gen(op):
    if op == "validate_rsa_key":
        return {"text": random.choice([
            "ssh-rsa AAAA fake", "ssh-ed25519 AAAA", "", None,
            "  ssh-rsa BBBB ", "junk", 42])}
    if op == "resolve_key_path":
        return {"explicit": maybe("/tmp/k.pub"),
                "env_value": maybe("/env/k.pub"),
                "home": "/home/fake", "exists": random.choice([True, False])}
    if op == "simplify_console_create":
        return {"created": {"id": maybe("c1"), "fingerprint": maybe("aa"),
                            "extra": 1},
                "detail": random.choice([None, {},
                    {"lifecycle-state": "ACTIVE", "id": None},
                    {"connection-string": "ssh fake"}])}
    if op == "simplify_console_list":
        return {"items": [{"id": f"c{i}", "lifecycle-state":
                           random.choice(["ACTIVE", "CREATING", None])}
                          for i in range(random.randint(0, 4))]}
    if op == "rescue_step_title":
        return {"step": random.choice(
                    ["preflight", "reboot", "boot_single_user", "nope"]),
                "lang": random.choice(["zh", "en", "fr", None])}
    if op == "marker_match":
        return {"kind": random.choice(["boot", "efi", "ping", "netboot", "x"]),
                "text": random.choice([
                    "Shell> ls", "Press ESC now", "0% loss", "iPXE",
                    "plain text", None, "Boot Manager"])}
    return {}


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
