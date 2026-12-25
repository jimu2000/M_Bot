#!/usr/bin/env python3
import json, pathlib
from batch27_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

def bk(i, state="AVAILABLE", created="2026-01-01T00:00:00Z", **kw):
    d = {"id": f"ocid1.bootvolumebackup.oc1..fake{i:04d}",
         "display-name": f"bk{i}", "boot-volume-id": "ocid1.bootvolume.oc1..fake",
         "size-in-gbs": 47, "lifecycle-state": state, "source-type": "BOOT_VOLUME",
         "type": "FULL", "time-created": created, "image-id": None,
         "extra": "drop"}
    d.update(kw)
    return d

for i, r in enumerate([{"data": [1, 2]}, {"data": None}, {"x": 1}, [1], None,
                       "s", {"data": {"a": 1}, "b": 2}]):
    add(f"extract-{i}", "extract_data", {"result": r})
for i, it in enumerate([bk(1), {}, None, "x", {"id": "a"}, bk(2, **{"image-id": "img"})]):
    add(f"simplify-{i}", "simplify_backup", {"item": it})
for i, s in enumerate(["AVAILABLE", "TERMINATED", "TERMINATING", "terminated",
                       "CREATING", None, ""]):
    add(f"counted-{i}", "is_counted_backup",
        {"backup": {"lifecycle-state": s} if s is not None else {}})
add("counted-nondict", "is_counted_backup", {"backup": None})
for i, (b, st) in enumerate([("myvol", "20260101-1200"), ("", "20260101-1200"),
                             (None, "20260101-1200"), ("  spaced  ", "20260102-0000"),
                             ("   ", "20260102-0000")]):
    add(f"name-{i}", "default_backup_name", {"base": b, "stamp": st})
items = [bk(3, created="2026-01-03T00:00:00Z"), bk(1, created="2026-01-01T00:00:00Z"),
         bk(2, state="TERMINATED", created="2026-01-02T00:00:00Z"),
         bk(4, created=None), bk(5, state="TERMINATING", created="2026-01-01T12:00:00Z")]
add("list-excl", "list_backups", {"items": items, "include_terminated": False})
add("list-incl", "list_backups", {"items": items, "include_terminated": True})
add("list-empty", "list_backups", {"items": [], "include_terminated": False})
add("list-null", "list_backups", {"items": None, "include_terminated": True})
add("list-stable", "list_backups",
    {"items": [bk(1), bk(2), bk(3)], "include_terminated": False})
add("quota-0", "backup_quota", {"items": []})
add("quota-3", "backup_quota", {"items": [bk(i) for i in range(3)]})
add("quota-5", "backup_quota", {"items": [bk(i) for i in range(5)]})
add("quota-6", "backup_quota", {"items": [bk(i) for i in range(6)]})
add("quota-term", "backup_quota",
    {"items": [bk(i) for i in range(4)] + [bk(9, state="TERMINATED")]})
for i, t in enumerate(["FULL", "full", "INCREMENTAL", "incremental", "DIFF",
                       "", None, " FULL "]):
    add(f"type-{i}", "validate_backup_type", {"type": t})
for i, (s, dl) in enumerate([("AVAILABLE", False), ("available", False),
                             ("FAULTY", False), ("TERMINATED", False),
                             ("TERMINATING", False), ("CREATING", False),
                             ("CREATING", True), ("", True), (None, True),
                             ("creating", True)]):
    add(f"wait-{i}", "wait_decision",
        {"state": s, "backup_id": "ocid1.bootvolumebackup.oc1..fake1234",
         "timeout": 600, "deadline_reached": dl})
for i, (e, a, m) in enumerate([("LimitExceeded: x", 0, 5),
                               ("LimitExceeded", 3, 5), ("LimitExceeded", 4, 5),
                               ("LimitExceeded", 0, None), ("OtherError", 0, 5),
                               ("", 0, 5), (None, 0, 5), ("xLimitExceededY", 1, 2)]):
    add(f"retry-{i}", "retry_decision",
        {"error_text": e, "attempt": a, "max_attempts": m})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
