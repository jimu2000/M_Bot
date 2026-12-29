#!/usr/bin/env python3
"""Differential test: Rust oci-readonly vs Python reference oracle.

Usage: python3 tests/differential.py [--binary PATH]
Env: OCI_READONLY_BINARY.
Also checks the error envelope (bad JSON / unknown op / >1MiB stdin).
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
from oci_readonly_reference import run_op  # noqa: E402


def run(binary, payload):
    proc = subprocess.run([binary], input=payload, capture_output=True,
                          timeout=10)
    return proc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", default=os.environ.get(
        "OCI_READONLY_BINARY",
        os.path.join(ROOT, "target", "release", "oci-readonly")))
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures.json"))
    args = ap.parse_args()
    cases = json.load(open(args.fixtures, encoding="utf-8"))
    passed = failed = 0
    for case in cases:
        req = case["request"]
        expected = run_op(req)
        proc = run(args.binary, json.dumps(req).encode())
        try:
            out = json.loads(proc.stdout.decode())
            got = out["result"] if out.get("ok") else out
        except Exception:
            got = {"unparseable": proc.stdout.decode(errors="replace"),
                   "rc": proc.returncode}
        if got == expected and proc.returncode == 0:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {case['name']}\n  expected={expected}\n  got={got}")
    # error envelope: 3 cases, exit 2 + ok=false
    env_cases = [
        b"not json",
        json.dumps({"schema_version": 1, "op": "nope",
                    "input": {}}).encode(),
        b"x" * (1024 * 1024 + 1),
    ]
    env_passed = 0
    for payload in env_cases:
        proc = run(args.binary, payload)
        try:
            out = json.loads(proc.stdout.decode())
            if proc.returncode == 2 and out.get("ok") is False \
                    and "code" in out.get("error", {}):
                env_passed += 1
        except Exception:
            pass
    print(f"cases={len(cases)} passed={passed} failed={failed} "
          f"envelope={env_passed}/{len(env_cases)}")
    return 1 if failed or env_passed != len(env_cases) else 0


if __name__ == "__main__":
    sys.exit(main())
