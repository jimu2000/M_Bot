#!/usr/bin/env python3
import json, pathlib
from batch84_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

NOTIFY = {"token_present": True, "chat": 1001}
RESULT = {"id": "ocid1.instance.oc1..aaaaaaaafake",
          "old": "ocid1.bootvolume.oc1..oldfake1",
          "new": "ocid1.bootvolume.oc1..newfake2",
          "was_running": True, "deleted": True}
PLAN = {"id": "p1", "cron": "0 2 * * *", "shape": "A1", "ocpus": 1,
        "memory_gb": 6, "enabled": True, "profile": "DEFAULT",
        "region": "ap-singapore-1",
        "image": "ocid1.image.oc1.ap-singapore-1.aaaaaaaafake",
        "subnet": "ocid1.subnet.oc1..aaaaaaaafake"}
PLAN2 = {**PLAN, "id": "p2", "shape": "E2", "ocpus": 1, "memory_gb": 1,
         "enabled": False}
PLANS = [PLAN, PLAN2]

for inp in [{}, {"name": "甲机", "result": RESULT, "notify": NOTIFY,
                 "backup_name": "备份甲", "id": "i1", "backup": "b1"},
            {"name": "甲机", "result": {**RESULT, "deleted": False,
             "was_running": False}, "notify": NOTIFY, "steps": ["step1"]},
            {"result": {}, "notify": {}},
            {"name": "甲", "error_stage": "bootswap", "error_text": "boom",
             "rolled": True, "notify": NOTIFY},
            {"name": "甲", "error_stage": "bootswap", "error_text": "boom",
             "notify": NOTIFY, "notify_error": "bark down"},
            {"name": "甲", "error_stage": "other", "error_text": "boom"},
            {"name": "甲", "error_stage": "other"},
            {"task": {"name": "乙机"}, "result": RESULT}]:
    add("run_bootswap", inp)
for inp in [{}, {"name": "甲", "id": "i1", "task_id": "t9"},
            {"running_swap": True}, {"running_shrink": True},
            {"running_swap": True, "running_shrink": True}]:
    add("start_bootswap", inp)
for inp in [{}, {"name": "甲", "params": {"target_gb": 47, "ip": "203.0.113.10",
             "delete_backup": True},
             "result": {**RESULT, "target_gb": 47}, "notify": NOTIFY},
            {"name": "甲", "params": {"target": 50},
             "result": {**RESULT, "deleted": False}, "notify": NOTIFY},
            {"name": "甲", "backend_present": False, "notify": NOTIFY},
            {"name": "甲", "error_stage": "bootshrink", "error_text": "x",
             "rolled": False, "notify": NOTIFY, "notify_error": "tg"},
            {"name": "甲", "error_stage": "other", "error_text": "x"},
            {"name": "甲", "params": {"new_gb": 47, "old_gb": 100,
             "delete_old": False}, "result": RESULT}]:
    add("run_bootshrink", inp)
for inp in [{}, {"name": "甲", "id": "i1"}, {"running_shrink": True},
            {"running_swap": True}, {"create_error": "db locked"},
            {"running_shrink": True, "create_error": "x"}]:
    add("start_bootshrink", inp)
for inp in [{}, {"expr": "0 2 * * *"}, {"expr": " 0 2 * * * "},
            {"expr": ""}, {"expr": "bad", "trigger_error": "parse fail"},
            {"expr": "0 2 * * *", "trigger_present": False},
            {"expr": "* * * * *", "first": 0, "second": 60},
            {"expr": "0 2 * * *", "first": 0, "second": 86400},
            {"expr": "0 2 * * *", "interval_error": "no next"},
            {"expr": "0 2 * * *", "first": 100}]:
    add("validate_cron", inp)
for inp in [{}, {"expr": "0 2 * * *", "first": 0, "second": 300},
            {"expr": "0 2 * * *", "first": 0, "second": 299},
            {"expr": "0 2 * * *", "first": 0, "second": 299.6},
            {"expr": "x", "error": "bad"}, {"expr": "x", "first": 1},
            {"expr": "x", "first": "a", "second": 2},
            {"expr": "0 2 * * *", "first": 1000, "second": 2000}]:
    add("check_cron_interval", inp)
for inp in [{}, {"data_dir": "/data"}, {"data_dir": "/data/"},
            {"data_dir": ""}]:
    add("plans_persist_path", inp)
for inp in [{}, {"error_stage": "missing"},
            {"error_stage": "corrupt", "error_text": "bad json"},
            {"error_stage": "os"}, {"error_stage": "value"},
            {"data": PLANS, "mtime": 1000},
            {"data": PLANS, "mtime": 1000, "warned": True},
            {"data": PLANS, "mtime": 1000, "save_error": "readonly"},
            {"data": PLANS, "mtime": 1795968000},
            {"data": PLANS},
            {"data": {"version": 1, "plans": PLANS}, "verified": True},
            {"data": {"version": 1, "plans": PLANS}, "verified": False},
            {"data": {"version": 1, "plans": PLANS},
             "error_stage": "tampered"},
            {"data": {"plans": "junk"}}, {"data": "junk"},
            {"data": [PLAN, "junk", 3], "mtime": 5}]:
    add("load_plans_status", inp)
    add("load_plans", inp)
for inp in [{}, {"plans": PLANS}, {"plans": "junk"}]:
    add("save_plans", inp)
    add("list_plans", inp)
add("list_plans", {"data": {"plans": PLANS}})
for pid in ["p1", "p2", "p9", None]:
    add("get_plan", {"id": pid, "plans": PLANS})
for inp in [{"cron": "0 2 * * *", "shape": "A1", "ocpus": 1, "memory_gb": 6,
             "plans": PLANS, "now": 100},
            {"cron": "0 3 * * *", "shape": "E2", "ocpus": 1, "memory": 1,
             "enabled": False, "extra": {"profile": "P2", "display": "乙",
             "target_cpu": "Ampere", "junk": 1}},
            {"cron": "", "shape": "A1", "ocpus": 1, "memory_gb": 6},
            {"cron": "bad", "cron_error": "x", "shape": "A1", "ocpus": 1,
             "memory_gb": 6},
            {"cron": "0 2 * * *", "shape": "X9", "ocpus": 1, "memory_gb": 6},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": "x",
             "memory_gb": 6},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 0, "memory_gb": 6},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 5, "memory_gb": 6},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 1, "memory_gb": 0},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 1, "memory_gb": 25},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": "2",
             "memory_gb": "12", "plans": [{"id": "p7"}, {"id": "px"}]},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 1, "memory_gb": 6,
             "extra": {"ssh_keys_file": "/etc/x.pub"},
             "keys_error": "keys file not allowed"},
            {"cron": "0 2 * * *", "shape": "A1", "ocpus": 1.0,
             "memory_gb": 6.5}]:
    add("add_plan", inp)
for pid in ["p1", "p9"]:
    add("delete_plan", {"id": pid, "plans": PLANS})
    add("set_plan_enabled", {"id": pid, "enabled": False, "plans": PLANS})
    add("set_plan_enabled", {"id": pid, "enabled": True, "plans": PLANS})
    add("plan_job_id", {"id": pid})
add("reset_plans", {})
for inp in [{}, {"plan": PLAN}, {"plan": PLAN, "defaults": {"display": "grab",
             "ad": "xxxx:AP-SINGAPORE-1-AD-1"}},
            {"plan": {**PLAN, "display": "自定义"},
             "defaults": {"display": "grab"}},
            {"plan": {"id": "p3", "shape": "E2"},
             "defaults": {"shape": "A1", "target_cpu": "Ampere"}}]:
    add("plan_params", inp)
for inp in [{}, {"plan": PLAN, "region": "ap-singapore-1"},
            {"plan": {k: v for k, v in PLAN.items() if k != "image"},
             "default_image": PLAN["image"], "region": "ap-singapore-1"},
            {"plan": {k: v for k, v in PLAN.items() if k != "image"},
             "default_image": "ocid1.image.oc1.us-ashburn-1.aaaaaaaafake",
             "region": "ap-singapore-1",
             "resolved": "ocid1.image.oc1.ap-singapore-1.bbbbbbbbfake"},
            {"plan": {"shape": "E2"},
             "default_image": "ocid1.image.oc1.us-ashburn-1.aaaaaaaafake",
             "region": "ap-singapore-1"},
            {"plan": {"shape": "X9"},
             "default_image": "ocid1.image.oc1.us-ashburn-1.aaaaaaaafake",
             "region": "ap-singapore-1"},
            {"plan": {}, "default_image": "not-an-ocid",
             "region": "ap-singapore-1"}]:
    add("resolve_plan_image", inp)
for inp in [{"plan": PLAN, "profiles": ["DEFAULT"],
             "region": "ap-singapore-1"},
            {"plan": PLAN, "profiles": ["OTHER"]},
            {"plan": {**PLAN, "image": "bad"}, "profiles": ["DEFAULT"]},
            {"plan": {**PLAN,
             "image": "ocid1.image.oc1.ap-singapore-1.xxxxxxxx"},
             "profiles": ["DEFAULT"]},
            {"plan": {**PLAN, "subnet": "bad"}, "profiles": ["DEFAULT"]},
            {"plan": {**PLAN,
             "subnet": "ocid1.subnet.oc1..xxxxxxxx"},
             "profiles": ["DEFAULT"]},
            {"plan": PLAN, "profiles": ["DEFAULT"], "region": "us-ashburn-1"},
            {"plan": {**PLAN, "shape": "X9"}, "profiles": ["DEFAULT"]},
            {"plan": {**PLAN, "ocpus": "x"}, "profiles": ["DEFAULT"]},
            {"plan": {**PLAN, "ocpus": 9}, "profiles": ["DEFAULT"]},
            {"plan": {**PLAN, "memory_gb": 99}, "profiles": ["DEFAULT"]},
            {"plan": PLAN, "profiles": ["DEFAULT"],
             "keys_error": "keys missing"},
            {"params": {"image": PLAN["image"], "subnet": PLAN["subnet"],
             "shape": "A1", "ocpus": 2, "memory_gb": 12},
             "profile": "P2", "profiles": ["P2"]}]:
    add("validate_plan_runtime", inp)
for inp in [{}, {"id": "p1", "message": "boom"},
            {"id": "p1", "message": "boom", "error_stage": "os",
             "error_text": "disk"}]:
    add("record_plan_failure", inp)
for inp in [{}, {"id": "p1", "status": "tampered"},
            {"id": "p1", "status": "corrupt"},
            {"id": "p9", "plans": PLANS},
            {"id": "p2", "plans": PLANS},
            {"id": "p1", "plans": PLANS,
             "tasks": [{"kind": "grab", "status": "running",
                        "detail": "抢机计划 p1：甲"}]},
            {"id": "p1", "plans": PLANS,
             "tasks": [{"kind": "grab", "status": "done",
                        "detail": "抢机计划 p1"}],
             "cfg": {"region": "ap-singapore-1", "compartment": "c1"}},
            {"id": "p1", "plan": PLAN, "error_text": "no capacity"},
            {"id": "p1", "plan": {**PLAN, "enabled": False}}]:
    add("run_plan_job", inp)
for inp in [{}, {"scheduler": "bg", "jobs": ["plan-p0", "other"],
             "plans": PLANS},
            {"scheduler": "bg", "jobs": [], "plans": PLANS,
             "cron_results": {"p1": "bad cron"}},
            {"scheduler": None, "jobs": ["plan-p1"], "plans": PLANS}]:
    add("sync_plan_jobs", inp)
add("refresh_plan_scheduler", {})
for inp in [{}, {"scheduler": "bg"}, {"background_present": False},
            {"trigger_present": False}]:
    add("start_plan_scheduler", inp)
for inp in [{}, {"scheduler": "bg"}]:
    add("stop_plan_scheduler", inp)
add("tasks2_constants", {})

# Combinatorial sweep to exceed 260 cases with synthetic variations.
for i, shape in enumerate(["A1", "E2", "X9", "", None]):
    for ocpus in [0, 1, 4, 5, "2", None]:
        add("add_plan", {"cron": "0 2 * * *", "shape": shape,
                         "ocpus": ocpus, "memory_gb": 6, "plans": PLANS})
for memory in [0, 1, 24, 25, "x", None]:
    add("add_plan", {"cron": "0 2 * * *", "shape": "A1", "ocpus": 1,
                     "memory_gb": memory})
for first, second in [(0, 0), (0, 299), (0, 300), (0, 3600), (100, 50),
                      (0, 86400.5)]:
    add("check_cron_interval", {"expr": "0 2 * * *", "first": first,
                                "second": second})
for st in ["bootswap", "other", "value", None]:
    for rolled in [True, False]:
        add("run_bootswap", {"name": "甲", "error_stage": st,
                             "error_text": "e", "rolled": rolled,
                             "notify": NOTIFY})
        add("run_bootshrink", {"name": "甲", "error_stage":
                               "bootshrink" if st == "bootswap" else st,
                               "error_text": "e", "rolled": rolled,
                               "notify": NOTIFY})
for deleted in [True, False]:
    for was in [True, False]:
        add("run_bootswap", {"name": "甲", "notify": NOTIFY,
                             "result": {**RESULT, "deleted": deleted,
                                        "was_running": was}})
for mtime in [None, 0, 1000, 1795967999, 1795968000, 2000000000]:
    add("load_plans_status", {"data": PLANS, "mtime": mtime})
    add("load_plans_status", {"data": PLANS, "mtime": mtime,
                              "warned": True})
for status in ["tampered", "corrupt", "ok", None]:
    add("run_plan_job", {"id": "p1", "status": status, "plans": PLANS})
for enabled in [True, False, None]:
    add("sync_plan_jobs", {"scheduler": "bg", "jobs": ["plan-p1", "x"],
                           "plans": [{**PLAN, "enabled": enabled}]})
    add("set_plan_enabled", {"id": "p1", "enabled": enabled, "plans": PLANS})

for i in range(12):
    add("add_plan", {"cron": f"{i} 2 * * *", "shape": "A1" if i % 2 else "E2",
                     "ocpus": 1 + i % 4, "memory_gb": 1 + i,
                     "plans": PLANS, "now": 1000 + i,
                     "extra": {"display": f"机{i}", "profile": "DEFAULT"}})
    add("validate_cron", {"expr": f"{i} 2 * * *", "first": 0,
                          "second": 3600 * (i + 1)})
    add("get_plan", {"id": f"p{i}", "plans": PLANS})
    add("delete_plan", {"id": f"p{i}", "plans": PLANS})
    add("plan_job_id", {"id": f"p{i}"})
    add("run_plan_job", {"id": f"p{i}", "plans": PLANS,
                         "cfg": {"region": "ap-singapore-1"}})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
