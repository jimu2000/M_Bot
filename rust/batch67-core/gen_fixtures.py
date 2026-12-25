#!/usr/bin/env python3
import json, pathlib
from batch67_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []


def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})


OCID1 = "ocid1.instance.oc1..aaaaaaa1"
OCID2 = "ocid1.instance.oc1..aaaaaaa2"
SCHED = [{"id": "insp1", "cron": "0 9 * * *", "targets": ["all"],
          "enabled": True, "created_at": "2026-01-01T00:00:00"},
         {"id": "insp3", "cron": "30 8 * * 1", "targets": [OCID1],
          "enabled": False, "created_at": "2026-01-02T00:00:00"}]

for d in ["/data", "/data/", "", None, "relative/dir"]:
    add("inspect_paths", {"data_dir": d})
for inp in [{"data": SCHED}, {"data": SCHED, "error": "boom"},
            {"data": {"x": 1}}, {"data": None}, {}]:
    add("registry_load", inp)
for inp in [{"schedules": SCHED}, {"schedules": None}, {}]:
    add("registry_save", inp)
    add("registry_list", inp)
for i in ["insp1", "insp3", "insp9", None]:
    add("registry_get", {"schedules": SCHED, "id": i})
add("registry_get", {"schedules": "junk", "id": "insp1"})

for inp in [
        {"schedules": SCHED, "cron": "0 9 * * *",
         "validated_cron": "0 9 * * *", "targets": ["all"],
         "enabled": True, "now": "2026-01-03T00:00:00"},
        {"schedules": [], "cron": "bad", "targets": ["all"],
         "enabled": False, "now": "t", "error_text": "cron 无效"},
        {"schedules": SCHED, "cron": "0 9 * * *", "targets": [],
         "enabled": True, "now": "t"},
        {"schedules": SCHED, "cron": "0 9 * * *", "targets": "all",
         "enabled": True, "now": "t"},
        {"schedules": SCHED, "cron": "0 9 * * *",
         "targets": [OCID1, OCID2], "enabled": 1, "now": "t"},
        {"schedules": SCHED, "cron": "0 9 * * *",
         "targets": ["nope"], "enabled": True, "now": "t"},
        {"schedules": SCHED, "cron": "0 9 * * *",
         "targets": [123], "enabled": True, "now": "t"},
        {"schedules": [{"id": "x9y"}, {"id": None}, "junk"],
         "cron": "0 9 * * *", "targets": ["all", OCID1],
         "enabled": True, "now": "t"},
        {"schedules": SCHED, "cron": "0 9 * * *",
         "validated_cron": "", "targets": ["all"],
         "enabled": None, "now": None}]:
    add("registry_add", inp)

for i in ["insp1", "insp9", None]:
    add("registry_delete", {"schedules": SCHED, "id": i})
    add("registry_set_enabled",
        {"schedules": SCHED, "id": i, "enabled": False})
add("registry_set_enabled",
    {"schedules": SCHED, "id": "insp3", "enabled": True})
add("registry_reset", {})

INST = [{"id": OCID1, "name": "web-1", "state": "RUNNING"},
        {"id": OCID2, "display-name": "web-2",
         "lifecycle-state": "STOPPED"},
        {"id": "ocid1.instance.oc1..aaaaaaa3", "name": "web-3",
         "state": "RUNNING"}, "junk"]
VOLS = [{"lifecycle-state": "AVAILABLE", "size-in-gbs": 47},
        {"lifecycle-state": "TERMINATED", "size-in-gbs": 100},
        {"state": "terminating", "sizeInGBs": 50},
        {"size": 10.5}, "junk"]
SUMMARY = {"a1": {"usedOcpu": 2, "capOcpu": 4, "usedMem": 12,
                  "capMem": 24},
           "e2": {"count": 1, "limit": 2},
           "boot": {"usedGB": 57.5, "limitGB": 200},
           "overallOk": True}
BASE_RUN = {"schedule": SCHED[0], "started": 1767225600.7,
            "started_iso": "2026-01-01T00:00:00",
            "finished_iso": "2026-01-01T00:01:00",
            "instances": INST, "volumes": VOLS, "summary": SUMMARY,
            "notify": True}
for inp in [BASE_RUN,
            {**BASE_RUN, "schedule": SCHED[1]},
            {**BASE_RUN, "schedule": {"id": "insp5", "cron": "0 9 * * *",
                                      "targets": [OCID1, OCID2,
                                                  "ocid1.instance.oc1..missing"]}},
            {**BASE_RUN, "summary": {**SUMMARY, "overallOk": False}},
            {**BASE_RUN, "summary": None},
            {**BASE_RUN, "error_stage": "resolve",
             "sanitized": "boom"},
            {**BASE_RUN, "error_stage": "list", "sanitized": "boom"},
            {**BASE_RUN, "error_stage": "attach",
             "sanitized": "boom"},
            {**BASE_RUN, "write_error": "disk full", "notify": False},
            {**BASE_RUN, "schedule": {}, "started": "bad",
             "instances": None, "volumes": None}]:
    add("run_inspection", inp)

REPORT = {"scheduleId": "insp1", "ok": True,
          "instances": [{"state": "RUNNING"}, {"state": "STOPPED"},
                        {"state": "RUNNING"}, {"state": "STARTING"}],
          "volumes": {"count": 2, "totalGB": 57.5}, "errors": []}
for inp in [{"report": REPORT},
            {"report": {**REPORT, "ok": False,
                        "errors": [f"e{i}" for i in range(7)]}},
            {"report": {}}, {"report": None}, {}]:
    add("notify_text", inp)

NAMES = ["insp1-100.json", "insp1-200.json", "insp2-150.json",
         "bad.json", "insp3-abc.json", "../insp4-1.json",
         "insp5-300.json"]
CONTENTS = {"insp1-100.json": {"ok": True},
            "insp1-200.json": {"ok": False, "reportFile": "custom.json"},
            "insp2-150.json": {"error": "bad json"},
            "insp5-300.json": {"ok": True}}
for inp in [{"names": NAMES, "contents": CONTENTS},
            {"names": NAMES, "contents": CONTENTS, "limit": 2},
            {"names": NAMES, "contents": CONTENTS,
             "list_error": "no dir"},
            {"names": [], "contents": {}},
            {"names": None, "contents": None, "limit": "x"}]:
    add("list_reports", inp)

for i in ["insp1", "", None, 5]:
    add("job_id", {"id": i})
for inp in [{"schedule": SCHED[0]},
            {"schedule": SCHED[0], "error_text": "boom"},
            {"schedule": SCHED[1]}, {"schedule": None}, {}]:
    add("run_job", inp)

for inp in [
        {"scheduler_present": True,
         "jobs": ["inspect-insp1", "inspect-refresh", "other"],
         "schedules": SCHED},
        {"scheduler_present": False, "jobs": ["inspect-insp1"],
         "schedules": SCHED},
        {"scheduler_present": True, "jobs": [],
         "schedules": SCHED, "trigger_errors": {"insp1": "ValueError"}},
        {"scheduler_present": True, "jobs": None,
         "schedules": None}]:
    add("sync_jobs", inp)
add("refresh_scheduler", {})
for inp in [{"existing": True, "deps_present": False},
            {"existing": False, "deps_present": False},
            {"existing": False, "deps_present": True}, {}]:
    add("start_scheduler", inp)
for inp in [{"existing": True}, {"existing": False}, {}]:
    add("stop_scheduler", inp)

add("inspect_list_route", {"schedules": SCHED})
add("inspect_list_route", {"schedules": None})
for inp in [{"body": {"cron": "0 9 * * *", "targets": ["all"],
                      "enabled": True}, "schedule": SCHED[0]},
            {"body": {"cron": "bad"}, "error_text": "cron 无效"},
            {"body": {}, "schedule": None}]:
    add("inspect_create_route", inp)
for inp in [{"id": "insp1", "deleted": True},
            {"id": "insp9", "deleted": False}]:
    add("inspect_delete_route", inp)
for inp in [{"id": "insp1", "schedule": SCHED[0]},
            {"id": "insp9", "schedule": None}]:
    add("inspect_run_route", inp)
add("inspect_reports_route",
    {"reports": [{"reportFile": f"insp1-{i}.json"}
                 for i in range(25)]})
add("inspect_reports_route", {"reports": None})
add("inspect_body_defaults", {})
add("inspect_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
