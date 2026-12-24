#!/usr/bin/env python3
"""Differential test: Rust monitoring-logic vs spec tgbot/monitoring.py.

Usage: python3 tests/differential.py [--binary PATH] [--spec PATH]
Env: MONITORING_LOGIC_BINARY, MONITORING_SPEC.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
from monitoring_reference import load_monitoring, run_op  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", default=os.environ.get(
        "MONITORING_LOGIC_BINARY",
        os.path.join(ROOT, "target", "release", "monitoring-logic")))
    ap.add_argument("--spec", default=os.environ.get("MONITORING_SPEC"))
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures.json"))
    args = ap.parse_args()

    mon = load_monitoring(args.spec)
    cases = json.load(open(args.fixtures, encoding="utf-8"))
    passed = failed = 0
    for case in cases:
        req = case["request"]
        expected = run_op(mon, req)
        proc = subprocess.run(
            [args.binary], input=json.dumps(req).encode(),
            capture_output=True, timeout=10)
        try:
            out = json.loads(proc.stdout.decode())
        except Exception:
            out = {"unparseable": proc.stdout.decode(errors="replace"),
                   "stderr": proc.stderr.decode(errors="replace"),
                   "rc": proc.returncode}
        if "__error__" in expected:
            got = {"__error__": out.get("error", {}).get("message")}
            ok = got == expected and proc.returncode == 2
        else:
            got = out.get("result") if out.get("ok") else out
            ok = got == expected and proc.returncode == 0
        if ok:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {case['name']}\n  expected={expected}\n  got={got}"
                  f"\n  rc={proc.returncode}")
    print(f"cases={len(cases)} passed={passed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
