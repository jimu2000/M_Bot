#!/usr/bin/env python3
"""Thin wrapper: call Rust hostinfo-logic, fall back to reference."""
import json
import os
import subprocess

try:
    from hostinfo_reference import handle
except ImportError:  # package-style import
    from .hostinfo_reference import handle

DEFAULT_BINARY = os.environ.get(
    "HOSTINFO_LOGIC_BINARY",
    os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 "..", "target", "release", "hostinfo-logic"))


class HostinfoLogicError(RuntimeError):
    pass


def _call(request, binary=DEFAULT_BINARY, timeout=5):
    proc = subprocess.run([binary], input=json.dumps(request),
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise HostinfoLogicError(
            f"hostinfo-logic rc={proc.returncode}: {proc.stdout}")
    out = json.loads(proc.stdout)
    if out.get("ok") is not True or out.get("version") != 1:
        raise HostinfoLogicError(f"bad hostinfo-logic envelope: {out}")
    return out["result"]


def run(request, binary=DEFAULT_BINARY, timeout=5):
    """Run one op; on any Rust-side failure fall back to the reference."""
    try:
        return _call(dict(request, version=1), binary=binary, timeout=timeout)
    except Exception:
        return handle(request)
