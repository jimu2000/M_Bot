#!/usr/bin/env python3
"""Differential test: Rust quota-logic vs spec oci/quota.py oracle.

Usage: python3 tests/differential.py [--binary PATH] [--spec PATH]
Env: QUOTA_LOGIC_BINARY, QUOTA_SPEC.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
from quota_reference import load_quota, run_op  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", default=os.environ.get(
        "QUOTA_LOGIC_BINARY",
        os.path.join(ROOT, "target", "release", "quota-logic")))
    # P2-6 self-locating defaults: spec lives at <repo>/oci/quota.py,
    # i.e. three levels up from rust/quota-logic/tests/; --spec/QUOTA_SPEC
    # still override. Missing binary gets a build hint, not a traceback.
    default_spec = os.path.normpath(os.path.join(
        ROOT, "..", "..", "oci", "quota.py"))
    ap.add_argument("--spec", default=os.environ.get(
        "QUOTA_SPEC", default_spec if os.path.isfile(default_spec) else None))
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures.json"))
    args = ap.parse_args()

    if not os.path.isfile(args.binary):
        print(f"missing {args.binary}; build first: "
              f"cargo build --release (in {ROOT})", file=sys.stderr)
        return 2
    quota = load_quota(args.spec)
    cases = json.load(open(args.fixtures, encoding="utf-8"))
    passed = failed = 0
    for case in cases:
        req = case["request"]
        expected = run_op(quota, req)
        proc = subprocess.run(
            [args.binary], input=json.dumps(req).encode(),
            capture_output=True, timeout=10)
        try:
            out = json.loads(proc.stdout.decode())
            got = out["result"] if out.get("ok") else out
        except Exception:
            got = {"unparseable": proc.stdout.decode(errors="replace"),
                   "stderr": proc.stderr.decode(errors="replace"),
                   "rc": proc.returncode}
        if got == expected and proc.returncode == 0:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {case['name']}\n  expected={expected}\n  got={got}")
    print(f"cases={len(cases)} passed={passed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
