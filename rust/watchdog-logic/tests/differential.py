#!/usr/bin/env python3
"""Differential tests: Rust watchdog-logic vs Python reference.

Expected values come from python/reference.py (transcribed pure logic
from jimu2000/M_Bot MIT source). Usage:
  python3 tests/differential.py [--binary PATH]
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "python"))
import reference  # noqa: E402

HEALTHY = ("SCRIPT=1\nAUTO=1\nCRON=1\nSYSTEMD=1\nTIMER=1\nDISABLED=0\n"
           "SECURITY=1\nSECURITY_CRON=1\nSECURITY_TIMER=1\nSELFHEAL=1\n"
           "SHA=aaa\nBASE_SHA=aaa\nSECURITY_SHA=bbb\nBASE_SECURITY_SHA=bbb\n"
           "SELFHEAL_SHA=ccc\nBASE_SELFHEAL_SHA=ccc\nMODE=0\nTRIPPED=0\nLIMITED=0\n")
BARK_CFG = {"url": "https://api.day.app/devicekey22charsxx/",
            "key": "a" * 32, "enabled": True}
BASE_TS = 1798070400.0  # 2026-12-24T00:00:00+00:00

CASES = [
    {"op": "parse_bark_url", "url": "https://api.day.app/abc123/"},
    {"op": "parse_bark_url", "url": "https://bark.example.com/mykey"},
    {"op": "parse_bark_url", "url": ""},
    {"op": "parse_bark_url", "url": "https://api.day.app/"},
    {"op": "parse_bark_url", "url": "not-a-url"},
    {"op": "parse_bark_url", "url": "ftp://api.day.app/key"},
    {"op": "parse_bark_url", "url": "https://bark.example.com:8443/k/extra"},
    {"op": "bark_settings_for_install", "bark_cfg": BARK_CFG},
    {"op": "bark_settings_for_install", "bark_cfg": None},
    {"op": "bark_settings_for_install", "bark_cfg": {"url": "", "key": ""}},
    {"op": "bark_settings_for_install",
     "bark_cfg": {"url": "https://api.day.app/k/", "key": "short"}},
    {"op": "validate_watchdog_settings", "settings": BARK_CFG},
    {"op": "validate_watchdog_settings", "settings": {"url": "", "key": ""}},
    {"op": "validate_watchdog_settings",
     "settings": {"url": "https://api.day.app/k/", "key": "x" * 31}},
    {"op": "parse_probe_output", "text": ""},
    {"op": "parse_probe_output",
     "text": "SCRIPT=0\nAUTO=0\nCRON=0\nTRIPPED=0\nLIMITED=0\n"},
    {"op": "parse_probe_output", "text": HEALTHY},
    {"op": "parse_probe_output",
     "text": "SCRIPT=1\nAUTO=0\nCRON=0\nMODE=1\nTRIPPED=0\nLIMITED=0\n"},
    {"op": "parse_probe_output",
     "text": "SCRIPT=1\nAUTO=1\nCRON=1\nMODE=0\nTRIPPED=1\nLIMITED=0\n"},
    {"op": "parse_probe_output",
     "text": "SCRIPT=1\nSHA=x\nBASE_SHA=y\nSECURITY=1\n"},
    {"op": "parse_probe_output",
     "text": "SCRIPT=1\nCRON=1\nDISABLED=1\nNET_DHCP=1\nNET_INET6_STATIC=1\n"},
    {"op": "parse_probe_output",
     "text": "SCRIPT=1\nCRON=1\nSYSTEMD=0\nSECURITY=1\nSECURITY_CRON=1\n"
             "SELFHEAL=1\nAUTO=1\nSHA=a\nBASE_SHA=a\nSECURITY_SHA=b\n"
             "BASE_SECURITY_SHA=b\nSELFHEAL_SHA=c\nBASE_SELFHEAL_SHA=c\n"},
    {"op": "guard_status_label", "status": None},
    {"op": "guard_status_label", "status": {"installed": False}},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": False}},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": True, "mode": 0}},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": True, "mode": 1},
     "lang": "en"},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": True, "tripped": True}},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": True, "limited": True},
     "lang": "en"},
    {"op": "guard_status_label",
     "status": {"installed": True, "enabled": True, "mode": 0,
                "degraded": True}},
    {"op": "guard_status_label", "status": None,
     "auto_state": "installing"},
    {"op": "guard_status_label", "status": None, "auto_state": "failed",
     "auto_error": "ssh timeout"},
    {"op": "parse_extracted_keys",
     "text": "BARK_KEY = \"devkey123\"\nBARK_ENC_KEY = \"enc456\"\n"},
    {"op": "parse_extracted_keys", "text": "BARK_KEY = 'devkey123'\n"},
    {"op": "parse_extracted_keys",
     "text": "BARK_KEY = \"xxxxxxxxx\"\n"
             "BARK_ENC_KEY = \"xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\"\n"},
    {"op": "parse_extracted_keys", "text": ""},
    {"op": "status_labels", "record": {"state": "enabled"}, "probe": None},
    {"op": "status_labels", "record": {"state": "disabled"}, "probe": None},
    {"op": "status_labels",
     "record": {"state": "failed", "error": "boom"}, "probe": None},
    {"op": "status_labels", "record": None, "probe": None},
    {"op": "status_labels", "record": {"state": "installing"},
     "probe": {"installed": True, "enabled": True, "mode": 1}},
    {"op": "should_notify_failure", "record": None, "error": "boom",
     "now_ts": BASE_TS},
    {"op": "should_notify_failure",
     "record": {"notify_signature": "boom",
                "last_notified_at": "2026-12-24T00:00:00+00:00"},
     "error": "boom", "now_ts": BASE_TS + 60},
    {"op": "should_notify_failure",
     "record": {"notify_signature": "boom",
                "last_notified_at": "2026-12-24T00:00:00+00:00"},
     "error": "boom", "now_ts": BASE_TS + 3600},
    {"op": "should_notify_failure",
     "record": {"notify_signature": "boom",
                "last_notified_at": "not-a-date"},
     "error": "boom", "now_ts": BASE_TS + 60},
    {"op": "evaluate_probe", "status": None},
    {"op": "evaluate_probe", "status": {"disabled": True}},
    {"op": "evaluate_probe",
     "status": reference.parse_probe_output(HEALTHY)},
    {"op": "evaluate_probe",
     "status": reference.parse_probe_output("SCRIPT=0\n")},
    {"op": "evaluate_probe",
     "status": reference.parse_probe_output(
         "SCRIPT=1\nSHA=x\nBASE_SHA=y\nNET_DHCP=1\nNET_INET6_STATIC=1\n")},
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=os.environ.get(
        "WATCHDOG_LOGIC_BINARY",
        os.path.join(ROOT, "target", "release", "watchdog-logic")))
    args = parser.parse_args()
    passed = failed = 0
    for i, case in enumerate(CASES):
        expected = reference.run_op(case)
        payload = dict(case, version=1)
        proc = subprocess.run([args.binary], input=json.dumps(payload),
                              capture_output=True, text=True, timeout=10)
        try:
            reply = json.loads(proc.stdout)
            got = reply["result"] if reply.get("ok") else reply
        except ValueError:
            got = {"unparsable": proc.stdout, "stderr": proc.stderr}
        if proc.returncode == 0 and got == expected:
            passed += 1
        else:
            failed += 1
            print(f"FAIL case {i} {case['op']}\n  expected {expected}\n"
                  f"  got      {got} (exit {proc.returncode})")
    print(f"cases={len(CASES)} passed={passed} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
