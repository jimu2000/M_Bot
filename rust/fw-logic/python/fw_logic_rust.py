#!/usr/bin/env python3
"""Thin Python wrapper around the fw-logic Rust binary.

Pure logic only: this never touches firewall rules itself. On any
failure (binary missing, timeout, non-zero exit, invalid JSON,
ok=false / schema mismatch) it falls back to the caller-supplied
reference callable, or raises FwLogicError when no fallback is given.
"""
import json
import os
import subprocess

SCHEMA_VERSION = 1
DEFAULT_BINARY = os.environ.get(
    "FW_LOGIC_BINARY",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "target", "release", "fw-logic"))


class FwLogicError(RuntimeError):
    pass


def call_rust(request, *, binary=None, timeout=5.0, fallback=None):
    """Run one op. `request` omits version; it is added here.

    fallback: callable(request_dict) -> result, i.e. the original
    Python reference path. Returns the binary's `result` value.
    """
    payload = dict(request, version=SCHEMA_VERSION)
    try:
        proc = subprocess.run(
            [binary or DEFAULT_BINARY], input=json.dumps(payload),
            capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            raise FwLogicError(
                f"fw-logic exit {proc.returncode}: {proc.stdout.strip()[:300]}")
        reply = json.loads(proc.stdout)
        if reply.get("ok") is not True or reply.get("version") != SCHEMA_VERSION:
            raise FwLogicError(f"fw-logic schema mismatch: {proc.stdout[:300]}")
        return reply["result"]
    except (OSError, subprocess.TimeoutExpired, ValueError, FwLogicError) as exc:
        if fallback is not None:
            return fallback(payload)
        if isinstance(exc, FwLogicError):
            raise
        raise FwLogicError(str(exc)) from exc


def validate_config(fallback=None, **fields):
    return call_rust(dict(fields, op="validate_config"), fallback=fallback)


def fw_diff(current, desired, fallback=None):
    return call_rust({"op": "fw_diff", "current": current, "desired": desired},
                     fallback=fallback)


def ssh_port_candidates(rules, port, old_port=None, source=None, fallback=None):
    request = {"op": "ssh_port_candidates", "rules": rules, "port": port}
    if old_port is not None:
        request["old_port"] = old_port
    if source is not None:
        request["source"] = source
    return call_rust(request, fallback=fallback)


def normalize_rule(rule, fallback=None):
    return call_rust({"op": "normalize_rule", "rule": rule}, fallback=fallback)
