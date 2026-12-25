#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch62_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch62-core"
random.seed(62)
B = [True, False, None]
I = ["ocid1.instance.oc1.ap-singapore-1.aaaaaaaainstance01", None, "",
     "a/b c"]
STAGE = [None, "resolve_value", "create_value", "parse_value",
         "resolve_oci", "create_oci", "parse_oci", "no_conn",
         "session_hostkey", "session_auth", "session_ssh",
         "session_other", "run_value", "run_oci"]


def run_entry(r):
    return {"run_id": r(["r1", "r2", "r3", None]),
            "instance_id": r(I),
            "status": r(["running", "done", "failed", "stopped",
                         "waiting"]),
            "current_step": r(["boot", "efi", None]),
            "terminal_url": r(["/terminal?x", None]),
            "created_at": r([0, 100]),
            "updated_at": r([0, 10, 20, 30]),
            "creator": r(["admin", "other", None])}


def runs(r):
    n = r([0, 1, 3, 49, 50, 52])
    return [run_entry(r) for _ in range(n)]


def gen(op):
    r = random.choice
    conn = {"id": r(["conn-1", None, ""]),
            "conn_str": r(["ssh fake@example.com", "", None])}
    if op == "terminal_url":
        return {"session": r(["s1", None, "", "a b"]),
                "instance": r(I)}
    if op == "driver_send":
        return {"entry_present": r(B + [1, ""]), "text": r(["x", None])}
    if op == "driver_read":
        return {"snapshot": r(["boot", "", None, 0])}
    if op == "console_factory":
        return {"connection": conn,
                "parsed": {"host": r(["h.example.com", None]),
                           "port": r([443, None]),
                           "instance_id": r(I)},
                "session_id": r(["s1", None]),
                "username": r(["admin", None])}
    if op == "register_run":
        return {"runs": runs(r), "run": run_entry(r)}
    if op in ("get_run", "auto_status_route", "auto_stop_route"):
        return {"runs": runs(r), "run_id": r(["r1", "r2", "nope", None]),
                "username": r(["admin", "other", None]),
                "status": r([{"status": "running"}, None, {}])}
    if op == "run_summary":
        return {"run": r([run_entry(r), {}, None])}
    if op == "cleanup_connection":
        return {"cli_present": r(B), "connection": conn,
                "delete_error": r([None, "boom", ""])}
    if op == "console_open_route":
        return {"body": {"instance_id": r(I), "confirm": r(B)},
                "profile": r(["DEFAULT", None]),
                "region": r(["ap-singapore-1", None]),
                "username": "admin", "connection": conn,
                "parsed": None, "session_id": r(["s1", None]),
                "error_stage": r(STAGE),
                "error_text": r(["合成错误", None, ""])}
    if op == "auto_start_route":
        return {"body": {"instance_id": r(I), "arch": r(["arm64", None]),
                         "tftp": None},
                "profile": "DEFAULT", "region": None,
                "username": "admin",
                "run_id": r(["run-123456789", "r1", None]),
                "status": r([{"status": "running"}, None]),
                "error_stage": r(STAGE),
                "error_text": r(["合成错误", None])}
    if op == "auto_list_route":
        return {"runs": runs(r), "username": r(["admin", "other", None])}
    if op in ("auto_confirm_route", "auto_manual_route"):
        return {"runs": runs(r), "run_id": r(["r1", "r2", "nope"]),
                "username": r(["admin", "other"]),
                "body": {"step": r(["efi", "boot", None]),
                         "confirm": r(B)},
                "confirm_result": r(B),
                "status": r([{"status": "running"}, None]),
                "run_status": r(["running", None]),
                "current_step": r(["boot", None])}
    return {}


fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        expected = OPS[op](json.loads(json.dumps(inp)))
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op,
                              "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
            if fails > 5:
                sys.exit(1)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
