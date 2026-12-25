#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch34_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

I = [{"id": "inst-1", "display-name": "inst-a",
      "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
      "time-created": "2026-01-01T00:00:00Z", "extra": "drop",
      "shape-config": {"ocpus": 2, "memory-in-gbs": 12}},
     {"id": "inst-2", "display-name": "inst-b",
      "shape": "VM.Standard.E2.1.Micro", "lifecycle-state": "STOPPED"}]
add("slim-basic", "slim_instances", {"items": I, "include_shape": False})
add("slim-shape", "slim_instances", {"items": I, "include_shape": True})
add("slim-empty", "slim_instances", {"items": [], "include_shape": True})
add("slim-null", "slim_instances", {"items": None, "include_shape": None})
add("slim-nondict", "slim_instances",
    {"items": [None, "x", 3], "include_shape": 1})
add("slim-truthy-str", "slim_instances",
    {"items": I, "include_shape": "yes"})

add("state-data", "state_of",
    {"result": {"data": {"lifecycle-state": "STOPPED"}}})
add("state-plain", "state_of", {"result": {"lifecycle-state": "RUNNING"}})
add("state-null", "state_of", {"result": None})
add("state-empty", "state_of", {"result": {}})
add("state-data-null", "state_of", {"result": {"data": None}})
add("state-data-str", "state_of", {"result": {"data": "RUNNING"}})
add("state-nested-data", "state_of",
    {"result": {"data": {"data": {"lifecycle-state": "X"}}}})

add("rename-ok", "validate_rename", {"name": "inst-a"})
add("rename-strip", "validate_rename", {"name": "  inst-a  "})
add("rename-empty", "validate_rename", {"name": ""})
add("rename-blank", "validate_rename", {"name": "   "})
add("rename-null", "validate_rename", {"name": None})
add("rename-255", "validate_rename", {"name": "x" * 255})
add("rename-256", "validate_rename", {"name": "x" * 256})
add("rename-num", "validate_rename", {"name": 123})
add("rename-zero", "validate_rename", {"name": 0})
add("rename-unicode", "validate_rename", {"name": " 实例甲 "})

add("resize-ok", "validate_resize", {"ocpus": 2, "memory": 12})
add("resize-1-6", "validate_resize", {"ocpus": 1, "memory": 6})
add("resize-ocpu0", "validate_resize", {"ocpus": 0, "memory": 12})
add("resize-ocpu-neg", "validate_resize", {"ocpus": -1, "memory": 12})
add("resize-ocpu-bool", "validate_resize", {"ocpus": True, "memory": 12})
add("resize-ocpu-float", "validate_resize", {"ocpus": 2.0, "memory": 12})
add("resize-ocpu-str", "validate_resize", {"ocpus": "2", "memory": 12})
add("resize-mem0", "validate_resize", {"ocpus": 2, "memory": 0})
add("resize-mem-bool", "validate_resize", {"ocpus": 2, "memory": False})
add("resize-mem-float", "validate_resize", {"ocpus": 2, "memory": 12.5})
add("resize-null", "validate_resize", {"ocpus": None, "memory": None})

add("summary-mixed", "batch_summary", {"results": [
    {"id": "inst-1", "error": None}, {"id": "inst-2", "error": "boom"},
    {"id": "inst-3"}, {"id": "inst-4", "error": ""}]})
add("summary-empty", "batch_summary", {"results": []})
add("summary-null", "batch_summary", {"results": None})
add("summary-all-fail", "batch_summary", {"results": [
    {"id": "inst-1", "error": "e1"}, {"id": "inst-2", "error": "e2"}]})
add("summary-nondict", "batch_summary", {"results": [None, "x"]})

add("find-hit", "find_by_name", {"items": I, "name": "inst-b"})
add("find-first", "find_by_name", {"items": I + [dict(I[0], id="inst-9")],
                                   "name": "inst-a"})
add("find-miss", "find_by_name", {"items": I, "name": "inst-z"})
add("find-case", "find_by_name", {"items": I, "name": "INST-A"})
add("find-null-items", "find_by_name", {"items": None, "name": "inst-a"})
add("find-null-name", "find_by_name",
    {"items": [{"id": "inst-1"}], "name": None})

L = {"ad": "AD-1", "compartment": "comp-1", "shape": "VM.Standard.A1.Flex",
     "image": "img-1", "subnet": "sub-1", "name": "inst-a",
     "keys_file": "/tmp/k.pub", "assign_public": True, "no_retry": False}
add("launch-public", "launch_args", L)
add("launch-private-retry", "launch_args",
    dict(L, assign_public=False, no_retry=True))
add("launch-truthy", "launch_args", dict(L, assign_public=1, no_retry="y"))
add("launch-nulls", "launch_args",
    {k: None for k in L})

for act in ("start", "stop", "restart"):
    add(f"action-{act}", "action_args",
        {"instance_id": "inst-1", "action": act, "preserve": False})
add("action-terminate-keep", "action_args",
    {"instance_id": "inst-1", "action": "terminate", "preserve": True})
add("action-terminate-drop", "action_args",
    {"instance_id": "inst-1", "action": "terminate", "preserve": False})
add("action-unknown", "action_args",
    {"instance_id": "inst-1", "action": "pause", "preserve": False})
add("action-upper", "action_args",
    {"instance_id": "inst-1", "action": "START", "preserve": False})
add("action-null", "action_args",
    {"instance_id": None, "action": None, "preserve": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
