#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch33_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

A = [{"id": "att-1", "instance-id": "inst-1", "boot-volume-id": "vol-1",
      "lifecycle-state": "ATTACHING"},
     {"id": "att-2", "instance-id": "inst-1", "boot-volume-id": "vol-2",
      "lifecycle-state": "ATTACHED"},
     {"id": "att-3", "instance-id": "inst-2", "boot-volume-id": "vol-3",
      "lifecycle-state": "ATTACHED"}]
add("pick-attached-first", "pick_attachment",
    {"instance_id": "inst-1", "attachments": A})
add("pick-attaching", "pick_attachment",
    {"instance_id": "inst-1", "attachments": [A[0], A[2]]})
add("pick-none", "pick_attachment",
    {"instance_id": "inst-9", "attachments": A})
add("pick-empty", "pick_attachment",
    {"instance_id": "inst-1", "attachments": []})
add("pick-null", "pick_attachment",
    {"instance_id": "inst-1", "attachments": None})
add("pick-detached-only", "pick_attachment",
    {"instance_id": "inst-1", "attachments": [
        {"instance-id": "inst-1", "lifecycle-state": "DETACHED"}]})

add("space-exact", "check_space", {"used": 150, "needed": 50})
add("space-short", "check_space", {"used": 151, "needed": 50})
add("space-zero", "check_space", {"used": 0, "needed": 200})
add("space-over", "check_space", {"used": 210, "needed": 1})
add("space-float", "check_space", {"used": 150.5, "needed": 49.5})
add("space-null", "check_space", {"used": None, "needed": None})

add("wait-done-str", "wait_state_decision",
    {"state": "RUNNING", "targets": "RUNNING", "elapsed": 0, "timeout": 600})
add("wait-done-list", "wait_state_decision",
    {"state": "STOPPED", "targets": ["RUNNING", "STOPPED"],
     "elapsed": 10, "timeout": 600})
add("wait-wait", "wait_state_decision",
    {"state": "STOPPING", "targets": ["STOPPED"], "elapsed": 10,
     "timeout": 600})
add("wait-timeout", "wait_state_decision",
    {"state": "STOPPING", "targets": ["STOPPED", "RUNNING"],
     "elapsed": 600, "timeout": 600})
add("wait-timeout-str", "wait_state_decision",
    {"state": None, "targets": "RUNNING", "elapsed": 601, "timeout": 600})
add("wait-done-at-timeout", "wait_state_decision",
    {"state": "RUNNING", "targets": ["RUNNING"], "elapsed": 999,
     "timeout": 600})

ATT = {"boot-volume-id": "vol-1234", "lifecycle-state": "ATTACHED"}
add("watt-done", "wait_attachment_decision",
    {"attachment": ATT, "boot_id": "vol-1234", "elapsed": 0, "timeout": 300})
add("watt-wait", "wait_attachment_decision",
    {"attachment": None, "boot_id": "vol-1234", "elapsed": 10,
     "timeout": 300})
add("watt-timeout", "wait_attachment_decision",
    {"attachment": None, "boot_id": "vol-1234", "elapsed": 300,
     "timeout": 300})
add("watt-wrong-vol", "wait_attachment_decision",
    {"attachment": ATT, "boot_id": "vol-9999", "elapsed": 10, "timeout": 300})
add("watt-attaching", "wait_attachment_decision",
    {"attachment": {"boot-volume-id": "vol-1234",
                    "lifecycle-state": "ATTACHING"},
     "boot_id": "vol-1234", "elapsed": 10, "timeout": 300})
add("watt-short-id", "wait_attachment_decision",
    {"attachment": None, "boot_id": "v1", "elapsed": 301, "timeout": 300})

def rf(name, **kw):
    base = {"exc": "boom", "attached_id": None, "old_id": "vol-old",
            "new_id": "vol-new", "state": "RUNNING", "was_running": True,
            "cleanup_ok": True}
    base.update(kw)
    add(name, "replace_failed_message", base)
rf("rf-new-attached", attached_id="vol-new")
rf("rf-new-cleanup-fail", attached_id="vol-new", cleanup_ok=False)
rf("rf-rolled-running", attached_id="vol-old")
rf("rf-rolled-stopped", attached_id="vol-old", state="STOPPED",
   was_running=False)
rf("rf-rolled-note", attached_id="vol-old", cleanup_ok=False)
rf("rf-unknown-state", state=None)
rf("rf-unknown-note", state="STOPPING", cleanup_ok=False)
rf("rf-old-wrong-state", attached_id="vol-old", state="STOPPED")
rf("rf-none-ids", attached_id=None, old_id=None, new_id=None)

BK = {"display-name": "bk-1", "lifecycle-state": "AVAILABLE",
      "size-in-gbs": 50, "availability-domain": "AD-1"}
DT = {"display-name": "inst-a", "lifecycle-state": "RUNNING",
      "availability-domain": "AD-2"}
AT = {"boot-volume-id": "vol-old", "lifecycle-state": "ATTACHED"}
def pc(name, **kw):
    base = {"backup": BK, "backup_id": "bk-id-1", "detail": DT,
            "instance_id": "inst-9999", "attachment": AT, "used_gb": 100}
    base.update(kw)
    add(name, "precheck_restore", base)
pc("pc-ok")
pc("pc-ok-stopped", detail=dict(DT, **{"lifecycle-state": "STOPPED"}))
pc("pc-backup-state", backup=dict(BK, **{"lifecycle-state": "CREATING"}))
pc("pc-backup-noname", backup={"lifecycle-state": "FAULTY",
                               "size-in-gbs": 50})
pc("pc-backup-null", backup=None)
pc("pc-detail-state", detail=dict(DT, **{"lifecycle-state": "TERMINATED"}))
pc("pc-detail-null", detail=None)
pc("pc-no-attachment", attachment=None)
pc("pc-space-short", used_gb=160)
pc("pc-space-exact", used_gb=150)
pc("pc-name-fallback", detail={"lifecycle-state": "RUNNING"})
pc("pc-ad-fallback", detail={"display-name": "inst-a",
                             "lifecycle-state": "RUNNING"})
pc("pc-size-missing", backup={"display-name": "bk",
                              "lifecycle-state": "AVAILABLE"}, used_gb=200)
pc("pc-float-space", used_gb=150.5)

add("st-running", "state_timeout_message", {"was_running": True})
add("st-stopped", "state_timeout_message", {"was_running": False})
add("st-null", "state_timeout_message", {"was_running": None})
add("constants", "swap_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
