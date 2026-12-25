#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch38_pure_spec import dispatch, VALUE_ARGS, BOOL_ARGS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch38-core"
random.seed(38)
OPS = ["validate_cli_args", "sanitize_error", "classified_message",
       "classify_error", "validate_proxy", "snake_to_kebab",
       "proxy_env_decision"]
BOOLS = [True, False, None, 1, 0, ""]


def gen(op):
    if op == "validate_cli_args":
        pool = (["compute", "instance", "list", "comp-1", "x", "",
                 "--all", "--json", "--json=true", "--json=-x",
                 "--name", "--name=foo", "--name=", "--name=-foo",
                 "--limit", "-1", "--evil", "--no-check-certificate",
                 "--no-check-certificate=-x", "-", "--", 42, None, True]
                + sorted(VALUE_ARGS)[:8] + sorted(BOOL_ARGS))
        return {"args": [random.choice(pool)
                         for _ in range(random.randint(0, 6))],
                "allow_insecure": random.choice(BOOLS)}
    if op in ("sanitize_error", "classify_error"):
        frags = ["ocid1.fake.aaaa1111", "OCID1.FAKE.BBBB", "203.0.113.9",
                 "999.1.1.1", "1.2.3.4444", "Bearer faketoken123",
                 "bearer  tok-1", "429", "LimitExceeded", "NotFound",
                 "NotAuthorizedOrNotFound", "service limits", "plain",
                 "Out of host capacity", "404", "ocid1.", "Bearerabc"]
        text = " ".join(random.choice(frags)
                        for _ in range(random.randint(0, 4)))
        return {"text": random.choice([text, None, ""])}
    if op == "classified_message":
        return {"name": random.choice(
            ["OutOfCapacityError", "RateLimitError", "QuotaExceededError",
             "AuthError", "NotFoundError", "OCIError", "X", None, 3])}
    if op == "validate_proxy":
        return {"proxy": random.choice([
            "http://203.0.113.1:8080", "https://proxy.example.com",
            "socks5://[2001:db8::1]:1080", "http://user@203.0.113.1",
            "http://:fakepass@203.0.113.1", "http://@203.0.113.1:80",
            "http://:8080", "http://", "ftp://203.0.113.1",
            "HTTP://203.0.113.1", "http://203.0.113.1:0",
            "http://203.0.113.1:65536", "http://203.0.113.1:abc",
            "http://203.0.113.1:", " http://203.0.113.1:3128 ",
            "", None, 8080, "http://203.0.113.1:80:90"])}
    if op == "snake_to_kebab":
        def val(depth):
            if depth <= 0:
                return random.choice([1, "a_b", None, True, 2.5])
            kind = random.choice(["dict", "list", "scalar"])
            if kind == "dict":
                keys = ["a_b", "a-b", "x", "display_name", "size_in_gbs"]
                return {random.choice(keys): val(depth - 1)
                        for _ in range(random.randint(0, 3))}
            if kind == "list":
                return [val(depth - 1) for _ in range(random.randint(0, 3))]
            return val(0)
        return {"value": val(3)}
    return {"proxy": random.choice(
                ["http://203.0.113.1:8080", " http://x:1 ", "", None]),
            "valid": random.choice(BOOLS),
            "use_ok": random.choice(BOOLS)}


def main(rounds=100):
    fails = total = 0
    for _ in range(rounds):
        for op in OPS:
            inp = gen(op)
            expected = dispatch(op, inp)
            payload = json.dumps({"schema_version": 1, "op": op,
                                  "input": inp}, ensure_ascii=False)
            p = subprocess.run([str(BIN)], input=payload,
                               capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(p.stdout)
            except Exception:
                resp = {}
            if p.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, inp, "got", p.stdout.strip(),
                      "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
