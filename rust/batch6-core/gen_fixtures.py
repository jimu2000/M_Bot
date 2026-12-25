#!/usr/bin/env python3
import json, pathlib
from batch6_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
C = []
def add(name, op, inp): C.append({"name": name, "op": op, "input": inp, "expected": dispatch(op, inp)})

for i, (shape, oc, mem) in enumerate([
    ("VM.Standard.A1.Flex", 4, 24), ("VM.Standard.E2.1.Micro", 1, 1),
    ("E2.1.Micro", 1, 1), (None, 2, 12), ("", 2, 12),
    ("VM.Standard.E2.1", 1, 1), ("BM.Standard.A1.Flex", 8, 64),
    ("VM.Standard.VM.Standard.A1.Flex", 4, 24), ("VM.Standard.A1.Flex", 1.5, 6.5),
    ("VM.Standard.A1.Flex", "4", "24"),
]):
    add(f"shape-{i}", "fmt_shape_spec", {"shape": shape, "ocpus": oc, "memory": mem})
for i, s in enumerate(["RUNNING", "running", "STOPPED", "TERMINATED", "PROVISIONING", "", None, " stopped "]):
    add(f"igroup-{i}", "instance_group_title", {"state": s})
inst = lambda n, s: {"id": n, "lifecycle-state": s}
add("isort-mixed", "sort_instances_by_group", {"instances": [
    inst("a", "STOPPED"), inst("b", "RUNNING"), inst("c", "TERMINATED"),
    inst("d", "PROVISIONING"), inst("e", "running"), inst("f", "STOPPED")]})
add("isort-empty", "sort_instances_by_group", {"instances": []})
add("isort-none", "sort_instances_by_group", {"instances": None})
add("isort-all-term", "sort_instances_by_group", {"instances": [inst("a", "TERMINATED"), inst("b", "terminated")]})
add("isort-missing", "sort_instances_by_group", {"instances": [{"id": "a"}, inst("b", "RUNNING"), {"id": "c", "lifecycle-state": None}]})
for i, s in enumerate(["AVAILABLE", "available", "TERMINATING", "TERMINATED", "CREATING", "", None]):
    add(f"vgroup-{i}", "volume_group_title", {"state": s})
add("vsort-mixed", "sort_volumes_by_group", {"volumes": [
    inst("a", "TERMINATED"), inst("b", "AVAILABLE"), inst("c", "CREATING"),
    inst("d", "TERMINATING"), inst("e", "available"), inst("f", "TERMINATED")]})
add("vsort-empty", "sort_volumes_by_group", {"volumes": []})
add("vsort-none", "sort_volumes_by_group", {"volumes": None})
for i, sec in enumerate([0, 1, 59, 60, 61, 3599, 3600, 3661, 7200, 86400, 90.9, -1, -61, -3600, -3661, "120", True]):
    add(f"dur-{i}", "fmt_duration", {"seconds": sec})
for i, v in enumerate(["running", "failed", "success", "all", "done", "", None, "RUNNING", 1]):
    add(f"filter-norm-{i}", "normalize_task_filter", {"value": v})
tasks = [{"id": 1, "status": "pending"}, {"id": 2, "status": "running"},
         {"id": 3, "status": "failed"}, {"id": 4, "status": "done"},
         {"id": 5, "status": "cancelled"}, {"id": 6}]
for i, f in enumerate(["all", "failed", "success", "running", "bogus", None]):
    add(f"filter-{i}", "filter_tasks", {"tasks": tasks, "filter": f})
add("filter-empty", "filter_tasks", {"tasks": [], "filter": "all"})
add("filter-none", "filter_tasks", {"tasks": None, "filter": "failed"})

(HERE / "fixtures.json").write_text(json.dumps(C, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(C), "fixtures")
