#!/usr/bin/env python3
"""Differential test: Rust binary vs fixtures.json (Python spec expected).

Usage:
  python3 run_differential.py [path-to-binary] [path-to-fixtures.json]
Defaults: target/release/mbot-cost-guard-core and ./fixtures.json (fallback ../fixtures.json)
Each case is sent as one schema_version=1 envelope on stdin; result must
equal expected exactly (reason/reason_en full text), reason_substrings
must all appear. Also checks error envelopes (bad_json,
bad_schema_version, unknown_op) exit nonzero with ok=false.
"""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
BIN = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
    HERE / "target" / "release" / "mbot-cost-guard-core"
FIXTURES = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else \
    (HERE / "fixtures.json") if (HERE / "fixtures.json").exists() else (HERE.parent / "fixtures.json")


def run_binary(payload: str):
    proc = subprocess.run(
        [str(BIN)], input=payload, capture_output=True, text=True,
        timeout=30)
    return proc.returncode, proc.stdout, proc.stderr


def strip_record(value):
    if isinstance(value, dict):
        return {k: strip_record(v) for k, v in value.items()
                if k != "_record"}
    if isinstance(value, list):
        return [strip_record(v) for v in value]
    return value


def reasons(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("reason", "reason_en") and isinstance(v, str):
                out.append(v)
            else:
                reasons(v, out)
    elif isinstance(value, list):
        for v in value:
            reasons(v, out)
    return out


def main():
    if not BIN.exists():
        print(f"binary not found: {BIN} (build with: cargo build --release)")
        return 2
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    failed = 0
    for case in data["cases"]:
        req = {"schema_version": 1, "op": case["op"], "input": case["input"]}
        code, stdout, stderr = run_binary(json.dumps(req, ensure_ascii=False))
        ok = code == 0
        result = None
        try:
            resp = json.loads(stdout)
            ok = ok and resp.get("schema_version") == 1 and resp.get("ok") is True
            result = resp.get("result")
        except (ValueError, AttributeError):
            ok = False
        if ok and strip_record(result) != strip_record(case["expected"]):
            ok = False
        if ok:
            joined = "\n".join(reasons(result, []))
            for sub in case.get("reason_substrings", []):
                if sub not in joined:
                    ok = False
                    print(f"FAIL {case['id']}: missing reason substring {sub!r}")
        if not ok:
            failed += 1
            print(f"FAIL {case['id']} ({case['category']}/{case['op']}) exit={code}")
            print("  expected:", json.dumps(
                strip_record(case["expected"]), ensure_ascii=False)[:800])
            print("  actual:  ", json.dumps(
                strip_record(result), ensure_ascii=False)[:800])
            if stderr.strip():
                print("  stderr:", stderr.strip()[:400])
        else:
            print(f"ok   {case['id']} ({case['category']}/{case['op']})")
    total = len(data["cases"])
    print(f"{total - failed}/{total} passed")

    # Error envelope checks (not part of the 32).
    error_cases = [
        ("bad_json", "not json{"),
        ("bad_schema_version",
         json.dumps({"schema_version": 2, "op": "classify_instances",
                     "input": {}})),
        ("unknown_op",
         json.dumps({"schema_version": 1, "op": "nope", "input": {}})),
    ]
    err_failed = 0
    for want_code, payload in error_cases:
        code, stdout, _ = run_binary(payload)
        try:
            resp = json.loads(stdout)
            good = (code != 0 and resp.get("ok") is False
                    and resp.get("error", {}).get("code") == want_code)
        except ValueError:
            good = False
        print(f"{'ok  ' if good else 'FAIL'} error-envelope {want_code} exit={code}")
        if not good:
            err_failed += 1
            print("  stdout:", stdout[:400])
    print(f"error envelopes: {len(error_cases) - err_failed}/{len(error_cases)} passed")
    return 1 if (failed or err_failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
