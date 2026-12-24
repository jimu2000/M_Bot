#!/usr/bin/env python3
"""Thin wrapper: call Rust vlog-logic, fall back to reference on failure."""
import json
import os
import subprocess

try:
    from vlog_reference import log_aggregate, version_check, version_compare
except ImportError:  # package-style import
    from .vlog_reference import log_aggregate, version_check, version_compare

DEFAULT_BINARY = os.environ.get(
    "VLOG_BINARY",
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "..", "target", "release", "vlog-logic"))


class VlogLogicError(RuntimeError):
    pass


def _call(request, binary=DEFAULT_BINARY, timeout=5):
    proc = subprocess.run([binary], input=json.dumps(request),
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise VlogLogicError(f"vlog-logic rc={proc.returncode}: {proc.stdout}")
    out = json.loads(proc.stdout)
    if out.get("ok") is not True or out.get("version") != 1:
        raise VlogLogicError(f"bad vlog-logic envelope: {out}")
    return out["result"]


def run(request, binary=DEFAULT_BINARY, timeout=5):
    """Run one op; on any Rust-side failure fall back to the reference."""
    try:
        return _call(dict(request, version=1), binary=binary, timeout=timeout)
    except Exception:
        op = request.get("op")
        if op == "version_compare":
            return version_compare(request["a"], request["b"])
        if op == "version_check":
            return version_check(request["current"], request["latest"])
        if op == "log_aggregate":
            return log_aggregate(request["lines"])
        raise
