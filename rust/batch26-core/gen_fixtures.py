#!/usr/bin/env python3
import json, pathlib
from batch26_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, n in enumerate([4.0, 4.5, 0, 0.0, -2.0, "x", None, True, 24]):
    add(f"fmt-{i}", "fmt_num", {"n": n})

U1 = {"ocpu_limit": 4, "memory_limit_gb": 24, "ocpu_used": 6,
      "memory_used_gb": 30,
      "instances": [{"id": "i1", "display_name": "A", "ocpus": 4, "memory_gb": 24},
                    {"id": "i2", "display_name": "B", "ocpus": 2, "memory_gb": 6}]}
add("audit-over", "audit_account", {"usage": U1})
add("audit-ok", "audit_account", {"usage": {"ocpu_limit": 4, "memory_limit_gb": 24,
                                            "ocpu_used": 2, "memory_used_gb": 6,
                                            "instances": []}})
add("audit-empty", "audit_account", {"usage": None})
add("audit-partial", "audit_account", {"usage": {"ocpu_used": 1}})

A_OK = {"ok": True, "over": True, "overOcpu": 2, "overMem": 6,
        "usedOcpu": 6, "usedMem": 30, "instances": [1, 2]}
A_OK2 = {"ok": True, "over": False, "usedOcpu": 2, "usedMem": 6, "instances": [1]}
A_FAIL = {"ok": False, "over": True, "overOcpu": 9, "overMem": 9,
          "usedOcpu": 9, "usedMem": 9, "instances": [1, 2, 3]}
add("summary-mix", "audit_summary", {"accounts": [A_OK, A_OK2, A_FAIL]})
add("summary-empty", "audit_summary", {"accounts": []})
add("summary-none", "audit_summary", {"accounts": None})

add("norm-shape", "normalize_instances", {"instances": [
    {"id": "a", "shape-config": {"ocpus": 2, "memory-in-gbs": 12}}]})
add("norm-name", "normalize_instances", {"instances": [
    {"id": "a", "display_name": "Disp", "name": "N", "ocpus": 1, "memory_gb": 6},
    {"id": "b", "ocpus": 0, "memory_gb": None}, "junk", None]})
add("norm-ocpus-present", "normalize_instances", {"instances": [
    {"id": "a", "ocpus": 3, "memory_gb": 9,
     "shape-config": {"ocpus": 1, "memory-in-gbs": 1}}]})

for i, (vals, t, fl, ce) in enumerate([
        ([4, 4], 4, [1, 1], [4, 4]), ([4, 1], 4, [1, 1], [4, 4]),
        ([4, 4, 4], 5, [1, 1, 1], [4, 4, 4]),
        ([24, 24], 24, [2, 2], [24, 24]),
        ([2, 2], 10, [1, 1], [4, 4]), ([4, 4], 1, [1, 1], [4, 4]),
        ([1], 1, [1], [4]), ([], 0, [], []),
        ([4, 2, 1], 4, [1, 1, 1], [4, 4, 4]),
        ([24, 6], 12, [4, 1], [24, 24])]):
    add(f"split-{i}", "even_split",
        {"values": vals, "target": t, "floors": fl, "ceilings": ce})

def inst(i, o, m):
    return {"id": f"fake-{i}", "display_name": chr(64 + i),
            "ocpus": o, "memory_gb": m}
TWO = [inst(1, 4, 24), inst(2, 4, 24)]
add("plan-two", "downscale_plan",
    {"instances": TWO, "target_ocpu": 4, "target_mem": 24})
add("plan-ocpu-only", "downscale_plan",
    {"instances": TWO, "target_ocpu": 6, "target_mem": 48})
add("plan-mem-only", "downscale_plan",
    {"instances": TWO, "target_ocpu": 8, "target_mem": 30})
add("plan-none", "downscale_plan",
    {"instances": [], "target_ocpu": 4, "target_mem": 24})
add("plan-within", "downscale_plan",
    {"instances": [inst(1, 1, 6)], "target_ocpu": 4, "target_mem": 24})
add("plan-ocpu-small", "downscale_plan",
    {"instances": TWO, "target_ocpu": 1, "target_mem": 24})
add("plan-mem-small", "downscale_plan",
    {"instances": TWO, "target_ocpu": 4, "target_mem": 1})
add("plan-ocpu-big", "downscale_plan",
    {"instances": [inst(1, 4, 24), inst(2, 1, 6)],
     "target_ocpu": 9, "target_mem": 20})
add("plan-mem-big", "downscale_plan",
    {"instances": [inst(1, 4, 24), inst(2, 1, 6)],
     "target_ocpu": 4, "target_mem": 49})
add("plan-mem-floor", "downscale_plan",
    {"instances": TWO, "target_ocpu": 8, "target_mem": 7})
add("plan-bad-type", "downscale_plan",
    {"instances": TWO, "target_ocpu": 4.0, "target_mem": 24})
add("plan-bool", "downscale_plan",
    {"instances": TWO, "target_ocpu": True, "target_mem": 24})
add("plan-zero", "downscale_plan",
    {"instances": TWO, "target_ocpu": 0, "target_mem": 24})
add("plan-unusable", "downscale_plan",
    {"instances": [{"display_name": "X", "ocpus": 4, "memory_gb": 24},
                   {"id": "y", "ocpus": 0, "memory_gb": 24}],
     "target_ocpu": 4, "target_mem": 24})
add("plan-uneven", "downscale_plan",
    {"instances": [inst(1, 4, 24), inst(2, 2, 12), inst(3, 1, 6)],
     "target_ocpu": 4, "target_mem": 24})
add("plan-shape-config", "downscale_plan",
    {"instances": [{"id": "s1", "display_name": "S",
                    "shape-config": {"ocpus": 4, "memory-in-gbs": 24}},
                   inst(2, 4, 24)],
     "target_ocpu": 4, "target_mem": 24})

add("report-done", "format_downscale_report", {"result": {
    "status": "done", "total": 3, "ok": 1,
    "done": [{"name": "A"}], "failed": [{"name": "B", "error": "boom"}],
    "skipped": [{"name": "C"}]}})
add("report-cancelled", "format_downscale_report", {"result": {
    "status": "cancelled", "done": [], "failed": [], "skipped": [{"name": "C"}]}})
add("report-other", "format_downscale_report", {"result": {"status": "running"}})
add("report-none", "format_downscale_report", {"result": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
