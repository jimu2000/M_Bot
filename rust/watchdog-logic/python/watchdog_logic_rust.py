#!/usr/bin/env python3
"""Thin Python wrapper around the watchdog-logic Rust binary.

Pure logic only: never installs, notifies or connects anywhere.
On any failure (binary missing, timeout, non-zero exit, invalid
JSON, ok=false / schema mismatch) falls back to the caller-supplied
reference callable, or raises WatchdogLogicError.
"""
import json
import os
import subprocess

SCHEMA_VERSION = 1
DEFAULT_BINARY = os.environ.get(
    "WATCHDOG_LOGIC_BINARY",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                 "target", "release", "watchdog-logic"))


class WatchdogLogicError(RuntimeError):
    pass


def call_rust(request, *, binary=None, timeout=5.0, fallback=None):
    payload = dict(request, version=SCHEMA_VERSION)
    try:
        proc = subprocess.run(
            [binary or DEFAULT_BINARY], input=json.dumps(payload),
            capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            raise WatchdogLogicError(
                f"watchdog-logic exit {proc.returncode}: "
                f"{proc.stdout.strip()[:300]}")
        reply = json.loads(proc.stdout)
        if reply.get("ok") is not True or reply.get("version") != SCHEMA_VERSION:
            raise WatchdogLogicError(
                f"watchdog-logic schema mismatch: {proc.stdout[:300]}")
        return reply["result"]
    except (OSError, subprocess.TimeoutExpired, ValueError,
            WatchdogLogicError) as exc:
        if fallback is not None:
            return fallback(payload)
        if isinstance(exc, WatchdogLogicError):
            raise
        raise WatchdogLogicError(str(exc)) from exc


def parse_bark_url(url, fallback=None):
    return call_rust({"op": "parse_bark_url", "url": url}, fallback=fallback)


def bark_settings_for_install(bark_cfg, fallback=None):
    return call_rust({"op": "bark_settings_for_install", "bark_cfg": bark_cfg},
                     fallback=fallback)


def validate_watchdog_settings(settings, fallback=None):
    return call_rust({"op": "validate_watchdog_settings",
                      "settings": settings}, fallback=fallback)


def parse_probe_output(text, fallback=None):
    return call_rust({"op": "parse_probe_output", "text": text},
                     fallback=fallback)


def guard_status_label(status, lang="zh", auto_state=None, auto_error=None,
                       fallback=None):
    return call_rust({"op": "guard_status_label", "status": status,
                      "lang": lang, "auto_state": auto_state,
                      "auto_error": auto_error}, fallback=fallback)


def parse_extracted_keys(text, fallback=None):
    return call_rust({"op": "parse_extracted_keys", "text": text},
                     fallback=fallback)


def status_labels(record, probe=None, fallback=None):
    return call_rust({"op": "status_labels", "record": record,
                      "probe": probe}, fallback=fallback)


def should_notify_failure(record, error, now_ts=None, fallback=None):
    return call_rust({"op": "should_notify_failure", "record": record,
                      "error": error, "now_ts": now_ts}, fallback=fallback)


def evaluate_probe(status, fallback=None):
    return call_rust({"op": "evaluate_probe", "status": status},
                     fallback=fallback)
