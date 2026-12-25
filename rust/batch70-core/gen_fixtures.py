#!/usr/bin/env python3
import json, pathlib
from batch70_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

I1 = "ocid1.instance.oc1..aaaaaaa"
I2 = "ocid1.instance.oc1..bbbbbbb"
GUARD = {"enabled": True, "threshold_gb": 200, "action": "block", "notify": False,
         "instance_ids": [I1], "last_applied": "2026-12-25T00:00:00",
         "profile": "P1", "presets": [{"name": "mine", "threshold_gb": 10,
                                       "action": "limit"}]}
STORED = [{"id": "r1", "kind": "auto_stop", "enabled": True, "name": "stopper",
           "instance_id": I1, "threshold_gb": 500},
          {"id": "r2", "kind": "custom", "enabled": False, "name": "watch",
           "instance_id": I2, "threshold_gb": 50}]

for raw in [None, [], "x", [{}], [{"threshold_gb": 0}], [{"threshold_gb": -1}],
            [{"threshold_gb": "nan"}], [{"threshold_gb": "inf"}],
            [{"name": "  a  ", "threshold_gb": 1.5, "action": "bogus"}],
            [{"threshold_gb": "300", "action": "block"}],
            [{"name": "n" * 70, "threshold_gb": 2}],
            [{"name": "", "threshold_gb": 2.5}],
            [{"threshold": 42}],
            [{"threshold_gb": True}],
            [{"threshold_gb": 10}] * 25,
            ["junk", {"threshold_gb": 10}, None]]:
    add("clean_presets", {"raw": raw})
for inp in [{"profile": "P1", "profiles": ["P1", "P2"], "default_profile": "P2"},
            {"profile": None, "profiles": ["P1"], "default_profile": "P1"},
            {"profile": "", "profiles": ["P1"], "default_profile": "P1"},
            {"profile": "DEFAULT", "profiles": ["P1"], "default_profile": "P1"},
            {"profile": "PX", "profiles": ["P1"], "default_profile": "P1"},
            {"profile": None, "profiles": [], "default_profile": "P1"},
            {"profile": "P1", "error": "boom"}]:
    add("resolve_monitor_profile", inp)
INST = [{"id": I1, "name": "web"}, {"id": I2, "display-name": "db"}, {"id": "i3"}]
for inp in [
    {"profile": "P1", "error_text": "conn fail"},
    {"profile": "P1", "instances": []},
    {"profile": "P1", "instances": INST, "instance_ids": ["nope"]},
    {"profile": "P1", "instances": INST, "hosts": {}},
    {"profile": "P1", "instances": INST, "hosts": {I1: "h", I2: "h", "i3": "h"},
     "results_input": {I1: {"code": 0, "out": "done APPLIED"},
                       I2: {"code": 1, "err": "line1\nfailed here"},
                       "i3": {"error": "ssh timeout"}}},
    {"profile": "P1", "instances": INST, "instance_ids": [I2],
     "hosts": {I2: "h"}, "results_input": {I2: {"code": 0, "out": "no marker"}}},
    {"profile": "P1", "instances": [{"id": I1}], "hosts": {I1: "h"},
     "results_input": {I1: {"code": 2, "out": "", "err": ""}}},
    {"profile": "P1", "threshold_gb": 200, "action": "block", "notify": True,
     "username": "op", "instances": [{"id": I1, "name": "web"}],
     "hosts": {I1: "h"}, "results_input": {I1: {"code": 0, "out": "APPLIED"}}},
]:
    add("dispatch_guard", inp)
for inp in [{"guard": GUARD}, {"guard": {}}, {"guard": None},
            {"guard": {"enabled": True}, "normalized_ids": []},
            {"guard": GUARD, "labels": {"kind": {"traffic_guard": "TG"},
                                        "action": {"block": "B!"}}}]:
    add("traffic_rule", inp)
for inp in [{"id": I1, "enabled": True}, {"id": "x", "enabled": False},
            {"id": I2, "enabled": 1}]:
    add("keepalive_rule", inp)
for inp in [{"rule": STORED[0]}, {"rule": STORED[1]},
            {"rule": STORED[0], "warning": "careful", "fmt_threshold": "500GB"},
            {"rule": {}}, {"rule": None},
            {"rule": {"id": "r9", "kind": "auto_stop", "threshold_gb": 1.5}}]:
    add("stored_rule", inp)
for inp in [
    {"profile": "P1", "profiles": ["P1"], "guard": GUARD,
     "keepalive": {I1: True, I2: {"enabled": False}}, "stored": STORED},
    {"profile": None, "profiles": ["D"], "default_profile": "D"},
    {"guard": GUARD, "load_error": "db gone", "keepalive": {I1: True},
     "stored": STORED},
    {"guard": "junk", "keepalive": [1], "stored": {"rules": STORED}},
    {"keepalive": {I2: True}},
]:
    add("get_rules", inp)
    add("monitor_rules_route", inp)
for body in [{}, {"action": "bogus"}, {"action": "bogus", "threshold_gb": 0},
             {"threshold_gb": 0}, {"threshold_gb": "nan"},
             {"threshold_gb": "inf"}, {"threshold_gb": "abc"},
             {"enabled": True, "threshold_gb": 1.5, "action": "limit"},
             {"enabled": False, "threshold_gb": 300},
             {"enabled": True, "presets": [{"threshold_gb": 5}]},
             {"enabled": True, "profile": "P2", "instance_ids": [I1]}]:
    add("update_guard_route", {"body": body, "username": "op", "guard": GUARD,
        "profiles": ["P1", "P2"], "default_profile": "P1",
        "results": [{"ok": True}, {"ok": False}]})
add("update_guard_route", {"body": {"enabled": True},
    "saved": {"enabled": True, "threshold_gb": 99, "action": "notify",
              "notify": True, "instance_ids": [], "profile": "PX"},
    "results": [{"ok": True}]})
for inp in [
    {"body": {"action": "bogus"}, "profiles": ["P1"]},
    {"body": {"threshold_gb": -1}, "profiles": ["P1"]},
    {"body": {"enabled": True, "threshold_gb": 100}, "profiles": ["P1", "P2"],
     "guards": {"P1": GUARD}, "results_by_profile": {"P1": [{"ok": True}],
                                                     "P2": [{"ok": False}]}},
    {"body": {"enabled": False}, "profiles": ["P1"],
     "results": [{"ok": True}]},
    {"body": {"enabled": True}, "profiles": []},
]:
    add("apply_all_route", inp)
for inp in [
    {"body": {"kind": "custom", "name": "n", "instance_id": I1,
              "threshold_gb": 10, "enabled": True, "ack": True},
     "rule": {"id": "r5", "kind": "custom", "name": "n", "instance_id": I1,
              "threshold_gb": 10, "enabled": True}},
    {"body": {"kind": "auto_stop"}, "error_text": "bad kind"},
    {"body": {"kind": "custom"}},
]:
    add("create_rule_route", inp)
for inp in [
    {"id": "traffic_guard", "body": {"enabled": False}},
    {"id": "keepalive:" + I1, "body": {}},
    {"id": "r1", "body": {"name": "new", "enabled": None}, "rule": STORED[0]},
    {"id": "r1", "body": {}, "rule": None},
    {"id": "r1", "body": {}, "error_text": "nope", "rule": STORED[0]},
]:
    add("update_rule_route", inp)
for inp in [{"id": "traffic_guard", "deleted": True},
            {"id": "keepalive:" + I1, "deleted": True},
            {"id": "r1", "deleted": True}, {"id": "r1", "deleted": False}]:
    add("delete_rule_route", inp)
for inp in [
    {"id": "traffic_guard", "body": {"enabled": False}, "guard": GUARD},
    {"id": "traffic_guard", "body": {"enabled": True},
     "saved_guard": {"enabled": True, "threshold_gb": 7}},
    {"id": "keepalive:" + I1, "body": {"enabled": True},
     "keepalive": {I1: False}},
    {"id": "keepalive:" + I1, "body": {"enabled": False},
     "keepalive": {I1: True}, "saved_keepalive": False},
    {"id": "keepalive:" + I2, "body": {"enabled": True}, "keepalive": {}},
    {"id": "r2", "body": {"enabled": True, "ack": True}, "rule": STORED[1]},
    {"id": "r2", "body": {"enabled": True}, "rule": None},
    {"id": "r2", "body": {"enabled": True}, "error_text": "ack needed",
     "rule": STORED[1]},
]:
    add("toggle_rule_route", inp)
add("monitor_body_defaults", {})
add("monitor_constants", {})
for n in range(15):
    add("clean_presets", {"raw": [{"name": f"p{n}", "threshold_gb": n + 1}]})
    add("keepalive_rule", {"id": f"inst-{n:04d}", "enabled": n % 2 == 0})
(HERE / "fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
print(len(cases), "fixtures")
