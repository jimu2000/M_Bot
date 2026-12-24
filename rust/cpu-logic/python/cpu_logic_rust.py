#!/usr/bin/env python3
"""Thin wrapper: call Rust cpu-logic, fall back to reference on failure."""
import json
import os
import subprocess

try:
    from cpu_reference import (cpu_strategy_decide, quota_check,
                               rank_candidates, validate_cpu_config)
except ImportError:  # package-style import
    from .cpu_reference import (cpu_strategy_decide, quota_check,
                                rank_candidates, validate_cpu_config)

DEFAULT_BINARY = os.environ.get(
    "CPU_LOGIC_BINARY",
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "..", "target", "release", "cpu-logic"))


class CpuLogicError(RuntimeError):
    pass


def _call(request, binary=DEFAULT_BINARY, timeout=5):
    proc = subprocess.run([binary], input=json.dumps(request),
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise CpuLogicError(f"cpu-logic rc={proc.returncode}: {proc.stdout}")
    out = json.loads(proc.stdout)
    if out.get("ok") is not True or out.get("version") != 1:
        raise CpuLogicError(f"bad cpu-logic envelope: {out}")
    return out["result"]


def _fallback(request):
    op = request.get("op")
    if op == "validate_cpu_config":
        return validate_cpu_config(request.get("config"))
    if op == "cpu_strategy_decide":
        return cpu_strategy_decide(request)
    if op == "rank_candidates":
        return rank_candidates(request)
    if op == "quota_check":
        return quota_check(request)
    raise CpuLogicError(f"unknown op: {op}")


def run(request, binary=DEFAULT_BINARY, timeout=5):
    """Run one op; on any Rust-side failure fall back to the reference."""
    try:
        return _call(dict(request, version=1), binary=binary, timeout=timeout)
    except Exception:
        return _fallback(request)
