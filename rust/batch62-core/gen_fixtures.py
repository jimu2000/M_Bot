#!/usr/bin/env python3
import json, pathlib
from batch62_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

I1 = "ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01"
CONN = {"id": "conn-1", "conn_str": "ssh fake@example.com"}
PARSED = {"host": "instance-console.example.com", "port": 443,
          "instance_id": I1}

for session, inst in [("s1", I1), ("s 2", "a/b c"), (None, None),
                      ("", ""), ("s3", "实例/甲"), (42, True)]:
    add("terminal_url", {"session": session, "instance": inst})
for present, text in [(True, "root\n"), (False, "x"), (None, None),
                      (1, ""), ("", "y")]:
    add("driver_send", {"entry_present": present, "text": text})
for snap in ["boot ok", "", None, 0, "x"]:
    add("driver_read", {"snapshot": snap})
for conn, parsed in [(CONN, PARSED), ({"id": "c2"}, PARSED),
                     ({"id": "c3", "conn_str": ""}, None),
                     (None, PARSED), (CONN, None)]:
    add("console_factory", {"connection": conn, "parsed": parsed,
                            "session_id": "s1", "username": "admin"})

def run(rid, status="running", updated=0, creator="admin"):
    return {"run_id": rid, "instance_id": I1, "status": status,
            "current_step": "boot", "terminal_url": "/terminal?x",
            "created_at": 100, "updated_at": updated,
            "creator": creator}

add("register_run", {"runs": [], "run": run("r1")})
add("register_run", {"runs": [run("r1"), run("r2")],
                     "run": run("r1", "done", 5)})
add("register_run", {"runs": None, "run": run("r9")})
FULL = [run(f"r{i}", "done" if i < 3 else "running", i)
        for i in range(50)]
add("register_run", {"runs": FULL, "run": run("new", updated=99)})
FULL2 = [run(f"r{i}", "failed" if i % 2 else "stopped", 50 - i)
         for i in range(52)]
add("register_run", {"runs": FULL2, "run": run("new2", updated=99)})
FULL3 = [run(f"r{i}", "running", i) for i in range(50)]
add("register_run", {"runs": FULL3, "run": run("new3", updated=99)})
FULL4 = [run(f"r{i}", "done", f"2026-12-01T00:{i:02d}:00")
         for i in range(50)]
add("register_run", {"runs": FULL4, "run": run("new4", updated=99)})
add("register_run", {"runs": FULL, "run": run("r10", "done", 100)})

RUNS = [run("r1", "running", 10), run("r2", "done", 30),
        run("r3", "running", 20, "other"), run("r4", "failed", 30)]
for rid, user in [("r1", "admin"), ("r3", "admin"), ("nope", "admin"),
                  (None, "admin"), ("r2", None)]:
    add("get_run", {"runs": RUNS, "run_id": rid, "username": user})
for r in [RUNS[0], {}, None, {"run_id": "x", "extra": 1}]:
    add("run_summary", {"run": r})
for cli, conn, err in [(True, CONN, None), (False, CONN, None),
                       (True, {"id": None}, None), (True, CONN, "boom"),
                       (None, None, "x"), (True, None, None)]:
    add("cleanup_connection", {"cli_present": cli, "connection": conn,
                               "delete_error": err})

OPEN = {"body": {"instance_id": I1, "confirm": True},
        "profile": "DEFAULT", "region": "ap-singapore-1",
        "username": "admin", "connection": CONN, "parsed": PARSED,
        "session_id": "s1"}
add("console_open_route", OPEN)
add("console_open_route", {**OPEN, "body": {"instance_id": I1}})
add("console_open_route", {**OPEN, "body": None})
for stage in ["resolve_value", "create_value", "parse_value",
              "resolve_oci", "create_oci", "parse_oci", "no_conn",
              "session_hostkey", "session_auth", "session_ssh",
              "session_other"]:
    add("console_open_route", {**OPEN, "error_stage": stage,
                               "error_text": "合成错误"})
add("console_open_route", {**OPEN, "connection": {"id": "c9"}})
add("console_open_route", {**OPEN, "connection": None,
                           "session_id": None})

START = {"body": {"instance_id": I1, "arch": "arm64", "tftp": None},
         "profile": "DEFAULT", "region": "ap-singapore-1",
         "username": "admin", "run_id": "run-123456789",
         "status": {"status": "running", "current_step": "boot"}}
add("auto_start_route", START)
for stage in ["resolve_value", "run_value", "resolve_oci", "run_oci"]:
    add("auto_start_route", {**START, "error_stage": stage,
                             "error_text": "合成错误"})
add("auto_start_route", {**START, "status": None, "run_id": "r1"})
add("auto_start_route", {**START, "body": None})

add("auto_list_route", {"runs": RUNS, "username": "admin"})
add("auto_list_route", {"runs": RUNS, "username": "nobody"})
add("auto_list_route", {"runs": None, "username": "admin"})
for rid in ["r1", "r3", "nope"]:
    add("auto_status_route", {"runs": RUNS, "run_id": rid,
                              "username": "admin",
                              "status": {"status": "running"}})
add("auto_status_route", {"runs": RUNS, "run_id": "r1",
                          "username": "admin", "status": None})
for op in ["auto_confirm_route", "auto_manual_route"]:
    for rid, ok, confirm in [("r1", True, True), ("r1", True, False),
                             ("r1", False, True), ("r3", True, True),
                             ("nope", True, True)]:
        add(op, {"runs": RUNS, "run_id": rid, "username": "admin",
                 "body": {"step": "efi", "confirm": confirm},
                 "confirm_result": ok,
                 "status": {"status": "running"},
                 "run_status": "running", "current_step": "boot"})
for rid in ["r1", "r3", "nope"]:
    add("auto_stop_route", {"runs": RUNS, "run_id": rid,
                            "username": "admin",
                            "status": {"status": "stopped"}})
add("console_body_defaults", {})
add("console_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
