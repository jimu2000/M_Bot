#!/usr/bin/env python3
"""Differential test: Rust billing-logic vs spec tgbot/billing.py oracle.

Usage: python3 tests/differential.py [--binary PATH] [--spec PATH]
Env: BILLING_LOGIC_BINARY, BILLING_SPEC.
Cases with "expect_error" must make the oracle raise ValueError and the
Rust binary exit 2 with a matching error message substring.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
from billing_reference import load_billing, run_op  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", default=os.environ.get(
        "BILLING_LOGIC_BINARY",
        os.path.join(ROOT, "target", "release", "billing-logic")))
    ap.add_argument("--spec", default=os.environ.get("BILLING_SPEC"))
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures.json"))
    args = ap.parse_args()

    bill = load_billing(args.spec)
    cases = json.load(open(args.fixtures, encoding="utf-8"))
    passed = failed = 0
    for case in cases:
        req = case["request"]
        proc = subprocess.run(
            [args.binary], input=json.dumps(req).encode(),
            capture_output=True, timeout=10)
        try:
            out = json.loads(proc.stdout.decode())
        except Exception:
            out = {"unparseable": proc.stdout.decode(errors="replace"),
                   "stderr": proc.stderr.decode(errors="replace"),
                   "rc": proc.returncode}
        if case.get("expect_error"):
            try:
                run_op(bill, req)
                oracle_error = None
            except ValueError as exc:
                oracle_error = str(exc)
            message = (out.get("error") or {}).get("message", "")
            ok = (oracle_error is not None
                  and case["expect_error"] in oracle_error
                  and proc.returncode == 2
                  and case["expect_error"] in message)
            if ok:
                passed += 1
            else:
                failed += 1
                print(f"FAIL {case['name']}\n  oracle_error={oracle_error}\n"
                      f"  got={out} rc={proc.returncode}")
            continue
        expected = run_op(bill, req)
        got = out.get("result") if out.get("ok") else out
        if got == expected and proc.returncode == 0:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {case['name']}\n  expected={expected}\n  got={got}")
    print(f"cases={len(cases)} passed={passed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
