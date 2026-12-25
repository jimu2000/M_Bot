#!/usr/bin/env python3
import json, pathlib
from batch12_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

add("main", "main_menu_keyboard", {})
add("batch-action", "batch_action_keyboard", {})
for i, (idx, st) in enumerate([(0, "RUNNING"), (3, "STOPPED"),
                               (1, "PROVISIONING"), (2, None),
                               (5, "running"), (7, "TERMINATED"), (0, "")]):
    add(f"actions-{i}", "instance_actions_keyboard", {"idx": idx, "state": st})
# exact state compare: lowercase gets no stop/start row, no backup rows
add("actions-lowercase-running", "instance_actions_keyboard",
    {"idx": 6, "state": "running"})
add("actions-lowercase-stopped", "instance_actions_keyboard",
    {"idx": 8, "state": "stopped"})

def inst(name=None, id_=None, state=None):
    d = {}
    if name is not None: d["display-name"] = name
    if id_ is not None: d["id"] = id_
    if state is not None: d["lifecycle-state"] = state
    return d

add("select-empty", "batch_select_keyboard", {"instances": [], "selected": []})
add("select-none-sel", "batch_select_keyboard",
    {"instances": [inst("甲", "ocid1.instance.oc1..aaaa1111", "RUNNING"),
                   inst("乙", "ocid1.instance.oc1..bbbb2222", "STOPPED")],
     "selected": []})
add("select-some", "batch_select_keyboard",
    {"instances": [inst("甲", None, "RUNNING"), inst(None, "ocid1..zzzz9999", None),
                   inst("", "ab", "PROVISIONING")],
     "selected": [0, 2]})
add("select-nodict", "batch_select_keyboard",
    {"instances": [None, "x"], "selected": [1]})
add("select-noselected", "batch_select_keyboard",
    {"instances": [inst("甲", None, "RUNNING")], "selected": None})

for i, inp in enumerate([
        {"action": "terminate", "idx": 2},
        {"action": "stop", "idx": 0, "confirm_text": "✅ 确认停止"},
        {"action": "terminate", "idx": 1,
         "target_id": "ocid1.instance.oc1.ap-singapore-1.aaaa1234wxyz"},
        {"action": "dd", "idx": 4, "target_id": "---...---"},
        {"action": "resize", "idx": 3, "confirm_text": "",
         "target_id": "中文abc123"},
        {"action": "start", "idx": 9, "target_id": "a1"}]):
    add(f"confirm-{i}", "confirm_keyboard", inp)

for f in ["running", "failed", "success", "all", "bogus", None]:
    add(f"tasks-empty-{f}", "fmt_task_list", {"tasks": [], "filter": f})
    add(f"tasks-one-{f}", "fmt_task_list",
        {"tasks": [{"id": 7, "label": "抢机甲"}], "filter": f})
add("tasks-multi", "fmt_task_list",
    {"tasks": [{"id": 1, "label": "甲"}, {"id": 2}, {"label": ""},
               {"id": "x9", "label": None}, None], "filter": "all"})
add("tasks-null", "fmt_task_list", {"tasks": None, "filter": "failed"})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
