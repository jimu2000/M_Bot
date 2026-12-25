#!/usr/bin/env python3
import json, pathlib
from batch17_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

CFG = {"api_key": "fake-key-1234567890",
       "enabled": {"i1": {"profile": "DEFAULT", "region": "ap-singapore-1",
                          "name": "甲机", "ip": "203.0.113.10"}},
       "last_check": {}}

add("norm-none", "normalize_gfw_config", {"data": None})
add("norm-list", "normalize_gfw_config", {"data": [1]})
add("norm-full", "normalize_gfw_config", {"data": dict(CFG, extra=1)})
add("norm-falsy", "normalize_gfw_config",
    {"data": {"api_key": "", "enabled": None, "last_check": 0}})
add("norm-partial", "normalize_gfw_config", {"data": {"api_key": "fake"}})
add("norm-nondict-enabled", "normalize_gfw_config",
    {"data": {"enabled": "x"}})

add("conf-yes", "is_gfw_configured", {"cfg": CFG})
add("conf-blank", "is_gfw_configured", {"cfg": {"api_key": "   "}})
add("conf-missing", "is_gfw_configured", {"cfg": {}})
add("conf-none", "is_gfw_configured", {"cfg": None})

add("mask-empty", "mask_api_key", {"key": ""})
add("mask-none", "mask_api_key", {"key": None})
add("mask-short", "mask_api_key", {"key": "fake123"})
add("mask-ten", "mask_api_key", {"key": "1234567890"})
add("mask-eleven", "mask_api_key", {"key": "12345678901"})
add("mask-long", "mask_api_key", {"key": "fake-key-1234567890"})
add("mask-spaces", "mask_api_key", {"key": "  fake-key-1234567890  "})

add("set-enable-full", "set_instance_enabled",
    {"cfg": CFG, "instance_id": "i2", "enabled": True, "profile": "acct2",
     "region": "us-sanjose-1", "name": "乙机", "ip": "203.0.113.11",
     "default_profile": "DEFAULT", "default_region": "ap-singapore-1"})
add("set-enable-defaults", "set_instance_enabled",
    {"cfg": {}, "instance_id": "i2", "enabled": True, "profile": "",
     "region": None, "name": "", "ip": None,
     "default_profile": "DEFAULT", "default_region": "ap-singapore-1"})
add("set-disable", "set_instance_enabled",
    {"cfg": CFG, "instance_id": "i1", "enabled": False})
add("set-disable-missing", "set_instance_enabled",
    {"cfg": CFG, "instance_id": "nope", "enabled": False})
add("set-cfg-none", "set_instance_enabled",
    {"cfg": None, "instance_id": "i9", "enabled": True,
     "default_profile": "DEFAULT", "default_region": "ap-singapore-1"})

add("record-basic", "record_check",
    {"cfg": CFG, "instance_id": "i1",
     "record": {"verdict": "healthy", "reachable": 3, "reported": 4},
     "at": "2026-12-25 15:00:00"})
add("record-overwrite-at", "record_check",
    {"cfg": {}, "instance_id": "i1", "record": {"at": "old"},
     "at": "2026-12-25 16:00:00"})
add("record-nondict", "record_check",
    {"cfg": None, "instance_id": "i1", "record": None, "at": 123})

OK = {"result": [{"rtt": 12}, {"rtt": None}]}
BAD = {"result": [{"rtt": None}]}
add("eval-healthy", "evaluate_results", {"results": [OK, OK, OK, BAD]})
add("eval-half", "evaluate_results", {"results": [OK, OK, BAD, BAD]})
add("eval-blocked", "evaluate_results", {"results": [OK, BAD, BAD, BAD]})
add("eval-unknown-2", "evaluate_results", {"results": [OK, BAD]})
add("eval-empty", "evaluate_results", {"results": []})
add("eval-skips", "evaluate_results",
    {"results": [{"result": []}, {"result": "x"}, {}, None, OK, OK, OK]})
add("eval-rtt-zero", "evaluate_results",
    {"results": [{"result": [{"rtt": 0}]}] * 3})
add("eval-nondict-packet", "evaluate_results",
    {"results": [{"result": ["x", 1]}] * 3})

add("verdict-blocked", "verdict_to_blocked", {"verdict": "blocked"})
add("verdict-healthy", "verdict_to_blocked", {"verdict": "healthy"})
add("verdict-unknown", "verdict_to_blocked", {"verdict": "unknown"})
add("verdict-dict", "verdict_to_blocked", {"verdict": {"verdict": "blocked"}})
add("verdict-none", "verdict_to_blocked", {"verdict": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
