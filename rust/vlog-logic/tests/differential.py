#!/usr/bin/env python3
"""Differential test: Rust vlog-logic vs Python reference semantics.

Paths are parameterized:
  python3 tests/differential.py [--binary PATH] [--reference PATH]
                                [--fixtures PATH]
Environment fallbacks: VLOG_BINARY, VLOG_REFERENCE, VLOG_FIXTURES.
Defaults: ../target/release/vlog-logic, ../python/vlog_reference.py,
./fixtures.json. Exit 1 on mismatch.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=None)
    parser.add_argument("--reference", default=None)
    parser.add_argument("--fixtures", default=None)
    args = parser.parse_args(argv)
    binary = (args.binary or os.environ.get("VLOG_BINARY")
              or os.path.join(HERE, "..", "target", "release", "vlog-logic"))
    reference = (args.reference or os.environ.get("VLOG_REFERENCE")
                 or os.path.join(HERE, "..", "python", "vlog_reference.py"))
    fixtures = (args.fixtures or os.environ.get("VLOG_FIXTURES")
                or os.path.join(HERE, "fixtures.json"))
    return (os.path.abspath(binary), os.path.abspath(reference),
            os.path.abspath(fixtures))


BINARY, REFERENCE, FIXTURES = parse_args(sys.argv[1:])
spec = importlib.util.spec_from_file_location("vlog_reference", REFERENCE)
REF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(REF)

CASES = []


def case(name, request):
    CASES.append((name, dict(request, version=1)))


# version_compare: normal / boundary / abnormal
case("vc-equal", {"op": "version_compare", "a": "3.9", "b": "3.9.0"})
case("vc-v-prefix", {"op": "version_compare", "a": "v0.8.4", "b": "0.8.3"})
case("vc-leading-zeros", {"op": "version_compare", "a": "03.09", "b": "3.10"})
case("vc-major", {"op": "version_compare", "a": "2.0", "b": "10.0"})
case("vc-single", {"op": "version_compare", "a": "1", "b": "1.0.1"})
case("vc-prerelease-lt-release",
     {"op": "version_compare", "a": "1.0.0-rc.1", "b": "1.0.0"})
case("vc-prerelease-num",
     {"op": "version_compare", "a": "1.0.0-alpha.2", "b": "1.0.0-alpha.10"})
case("vc-prerelease-alpha",
     {"op": "version_compare", "a": "1.0.0-alpha", "b": "1.0.0-beta"})
case("vc-prerelease-num-lt-alpha",
     {"op": "version_compare", "a": "1.0.0-1", "b": "1.0.0-alpha"})
case("vc-prerelease-longer",
     {"op": "version_compare", "a": "1.0.0-alpha.1", "b": "1.0.0-alpha"})
case("vc-build-ignored",
     {"op": "version_compare", "a": "1.2.3+build5", "b": "1.2.3"})
case("vc-invalid-a", {"op": "version_compare", "a": "3.x", "b": "3.9"})
case("vc-invalid-empty", {"op": "version_compare", "a": "", "b": "1.0"})
case("vc-invalid-pre", {"op": "version_compare", "a": "1.0-", "b": "1.0"})
# version_check
case("vcheck-update",
     {"op": "version_check", "current": "0.8.3", "latest": "0.8.4"})
case("vcheck-current",
     {"op": "version_check", "current": "v3.9", "latest": "3.9"})
case("vcheck-ahead",
     {"op": "version_check", "current": "3.10", "latest": "3.9"})
case("vcheck-invalid",
     {"op": "version_check", "current": "3.9", "latest": "latest"})
# log_aggregate
case("log-empty", {"op": "log_aggregate", "lines": []})
case("log-blank", {"op": "log_aggregate", "lines": ["", "  ", "\t"]})
case("log-levels", {"op": "log_aggregate", "lines": [
    "2026-12-24 10:00:00 INFO started",
    "2026-12-24 10:00:01 WARNING disk low",
    "2026-12-24 10:00:02 ERROR boom",
    "2026-12-24 10:00:03 FATAL dead",
    "plain line no level",
]})
case("log-repeat-top", {"op": "log_aggregate", "lines": [
    "INFO heartbeat ok", "INFO heartbeat ok", "ERROR heartbeat ok",
    "DEBUG trace x",
]})
case("log-bracket-ts", {"op": "log_aggregate", "lines": [
    "[2026-12-23T23:59:59] INFO before",
    "[2026-12-24T00:00:01] INFO after",
]})
case("log-out-of-order-ts", {"op": "log_aggregate", "lines": [
    "2026-12-24 12:00:00 INFO later first",
    "2026-12-24 09:00:00 INFO earlier second",
]})
case("log-alias-err", {"op": "log_aggregate", "lines": [
    "ERR failed once", "err failed once", "CRITICAL failed once",
]})
case("log-word-boundary", {"op": "log_aggregate", "lines": [
    "myERRORthing happened", "ERRORS everywhere", "real ERROR here",
]})


def expected(req):
    op = req["op"]
    if op == "version_compare":
        return REF.version_compare(req["a"], req["b"])
    if op == "version_check":
        return REF.version_check(req["current"], req["latest"])
    if op == "log_aggregate":
        return REF.log_aggregate(req["lines"])
    raise AssertionError(op)


def main():
    fixtures, failures = [], []
    for name, req in CASES:
        want = expected(req)
        proc = subprocess.run([BINARY], input=json.dumps(req),
                              capture_output=True, text=True, timeout=10)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = {"unparseable_stdout": proc.stdout, "stderr": proc.stderr}
        ok = (proc.returncode == 0 and got.get("ok") is True
              and got.get("version") == 1 and got.get("result") == want)
        fixtures.append({"name": name, "request": req, "expected": want,
                         "rust_ok": ok})
        if not ok:
            failures.append((name, want, got, proc.returncode))
    with open(FIXTURES, "w", encoding="utf-8") as fh:
        json.dump(fixtures, fh, ensure_ascii=False, indent=2)
    print(f"cases={len(CASES)} passed={len(CASES) - len(failures)} "
          f"failed={len(failures)}")
    for name, want, got, rc in failures:
        print(f"FAIL {name} rc={rc}\n  want={json.dumps(want, ensure_ascii=False)}"
              f"\n  got ={json.dumps(got, ensure_ascii=False)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
