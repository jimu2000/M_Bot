#!/usr/bin/env python3
"""Differential test: Rust cpu-logic vs Python reference semantics.

Paths are parameterized:
  python3 tests/differential.py [--binary PATH] [--reference PATH]
                                [--fixtures PATH]
Environment fallbacks: CPU_LOGIC_BINARY, CPU_LOGIC_REFERENCE,
CPU_LOGIC_FIXTURES. Defaults: ../target/release/cpu-logic,
../python/cpu_reference.py, ./fixtures.json. Exit 1 on mismatch.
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
    binary = (args.binary or os.environ.get("CPU_LOGIC_BINARY")
              or os.path.join(HERE, "..", "target", "release", "cpu-logic"))
    reference = (args.reference or os.environ.get("CPU_LOGIC_REFERENCE")
                 or os.path.join(HERE, "..", "python", "cpu_reference.py"))
    fixtures = (args.fixtures or os.environ.get("CPU_LOGIC_FIXTURES")
                or os.path.join(HERE, "fixtures.json"))
    return (os.path.abspath(binary), os.path.abspath(reference),
            os.path.abspath(fixtures))


BINARY, REFERENCE, FIXTURES = parse_args(sys.argv[1:])
spec = importlib.util.spec_from_file_location("cpu_reference", REFERENCE)
REF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(REF)

CASES = []


def case(name, request):
    CASES.append((name, dict(request, version=1)))


E2 = "VM.Standard.E2.1.Micro"
A1 = "VM.Standard.A1.Flex"
# validate_cpu_config
case("val-ok", {"op": "validate_cpu_config",
                "config": {"allowed_cpu_models": ["7J13", " 7745 ", "7763"]}})
case("val-missing-config", {"op": "validate_cpu_config"})
case("val-null-config", {"op": "validate_cpu_config", "config": None})
case("val-list-config", {"op": "validate_cpu_config", "config": ["7J13"]})
case("val-empty-list", {"op": "validate_cpu_config",
                        "config": {"allowed_cpu_models": []}})
case("val-blank-items", {"op": "validate_cpu_config",
                         "config": {"allowed_cpu_models": ["  ", ""]}})
case("val-not-list", {"op": "validate_cpu_config",
                      "config": {"allowed_cpu_models": "7J13"}})
case("val-missing-key", {"op": "validate_cpu_config", "config": {}})
case("val-int-items", {"op": "validate_cpu_config",
                       "config": {"allowed_cpu_models": [7745, True, None]}})
# cpu_strategy_decide
case("dec-keep-default", {"op": "cpu_strategy_decide", "shape": E2,
                          "model": "AMD EPYC 7J13"})
case("dec-release-7745-default", {"op": "cpu_strategy_decide", "shape": E2,
                                  "model": "AMD EPYC 7745"})
case("dec-keep-custom", {"op": "cpu_strategy_decide", "shape": E2,
                         "model": "AMD EPYC 7745",
                         "allowed_cpu_models": ["7J13", "7745"]})
case("dec-skip-a1", {"op": "cpu_strategy_decide", "shape": A1,
                     "model": "Ampere Altra"})
case("dec-skip-e3", {"op": "cpu_strategy_decide",
                     "shape": "VM.Standard.E3.Flex",
                     "model": "AMD EPYC 7551"})
case("dec-unknown-none", {"op": "cpu_strategy_decide", "shape": E2,
                          "model": None})
case("dec-unknown-empty", {"op": "cpu_strategy_decide", "shape": E2,
                           "model": ""})
case("dec-no-shape", {"op": "cpu_strategy_decide",
                      "model": "AMD EPYC 7551"})
case("dec-cpu-text-amd", {"op": "cpu_strategy_decide", "shape": E2,
                          "cpu_text": "model name\t: AMD EPYC 7J13 64-Core Processor"})
case("dec-cpu-text-ampere", {"op": "cpu_strategy_decide", "shape": A1,
                             "cpu_text": "Model name: Ampere(R) Altra(R)"})
case("dec-cpu-text-neoverse", {"op": "cpu_strategy_decide", "shape": A1,
                               "cpu_text": "model name: Neoverse-N1"})
case("dec-cpu-text-intel", {"op": "cpu_strategy_decide", "shape": E2,
                            "cpu_text": "model name: Intel(R) Xeon(R) Platinum 8375C CPU @ 2.90GHz"})
case("dec-cpu-text-unknown-long",
     {"op": "cpu_strategy_decide", "shape": E2,
      "cpu_text": "model name: Some Very Long Unknown Processor Name That Exceeds Forty"})
case("dec-cpu-text-no-colon", {"op": "cpu_strategy_decide", "shape": E2,
                               "cpu_text": "no colon here",
                               "model": "AMD EPYC 7J13"})
case("dec-empty-allowed-default", {"op": "cpu_strategy_decide", "shape": E2,
                                   "model": "AMD EPYC 7J13",
                                   "allowed_cpu_models": []})
# rank_candidates
case("rank-empty", {"op": "rank_candidates", "candidates": []})
case("rank-missing", {"op": "rank_candidates"})
case("rank-mixed", {"op": "rank_candidates", "candidates": [
    {"id": "rel", "shape": E2, "model": "AMD EPYC 7551"},
    {"id": "keep", "shape": E2, "model": "AMD EPYC 7J13"},
    {"id": "skip", "shape": A1, "model": "Ampere Altra"},
    {"id": "unknown", "shape": E2, "model": None},
]})
case("rank-allowed-order", {"op": "rank_candidates",
                            "allowed_cpu_models": ["7763", "7J13"],
                            "candidates": [
                                {"id": "a", "shape": E2,
                                 "model": "AMD EPYC 7J13"},
                                {"id": "b", "shape": E2,
                                 "model": "AMD EPYC 7763"},
                                {"id": "c", "shape": E2,
                                 "cpu_text": "model name: AMD EPYC 7J13 64-Core Processor"},
                            ]})
case("rank-non-dict", {"op": "rank_candidates",
                       "candidates": ["junk", {"id": 7, "shape": E2,
                                               "model": "AMD EPYC 7J13"}]})
# quota_check
case("quota-ok", {"op": "quota_check", "used": 2, "limit": 4,
                  "requested": 1})
case("quota-exact", {"op": "quota_check", "used": 3, "limit": 4})
case("quota-over", {"op": "quota_check", "used": 4, "limit": 4,
                    "requested": 2})
case("quota-unlimited", {"op": "quota_check", "used": 99})
case("quota-float", {"op": "quota_check", "used": 1.5, "limit": 4,
                     "requested": 0.5})
case("quota-float-over", {"op": "quota_check", "used": 3.5, "limit": 4,
                          "requested": 1})
case("quota-negative", {"op": "quota_check", "used": -1, "limit": 4})
case("quota-not-number", {"op": "quota_check", "used": "2", "limit": 4})
case("quota-bool", {"op": "quota_check", "used": True, "limit": 4})
case("quota-zero-limit", {"op": "quota_check", "used": 0, "limit": 0,
                          "requested": 0})


def expected(req):
    op = req["op"]
    if op == "validate_cpu_config":
        return REF.validate_cpu_config(req.get("config"))
    if op == "cpu_strategy_decide":
        return REF.cpu_strategy_decide(req)
    if op == "rank_candidates":
        return REF.rank_candidates(req)
    if op == "quota_check":
        return REF.quota_check(req)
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
        print(f"FAIL {name} rc={rc}\n  want={json.dumps(want, ensure_ascii=False)}\n"
              f"  got ={json.dumps(got, ensure_ascii=False)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
