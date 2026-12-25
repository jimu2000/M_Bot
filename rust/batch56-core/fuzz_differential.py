#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch56_pure_spec import OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch56-core"
random.seed(56)
B = [True, False]
ERR = [None, "ValueError", "OCIError"]
BATCH = {"id": "b1", "command": "uptime", "host_ids": ["h1", "h2"],
         "status": "running", "cancel_requested": False, "results": {},
         "created_at": 1, "stop_event": "<stop_event>"}
BATCH2 = dict(BATCH, id="b2", status="done")


def gen(op):
    r = random.choice
    if op == "clear_bucket_cache":
        return {"cache": r([[], [["DEFAULT", "r1"], ["P2", "r2"]], None]),
                "profile": r([None, "DEFAULT", "P2", "PX"])}
    if op == "stream_upload":
        return {"chunks": [r(["abc", "", "中文", [1, 2], []])
                           for _ in range(r([0, 1, 3]))],
                "limit": r([None, 3, 5, 1048576]),
                "chunk_size": r([None, 1024]),
                "error_at": r([None, 0, 1, 5])}
    if op == "buckets_route":
        return {"profile": r([None, "", "P2"]), "region": r([None, "r1"]),
                "refresh": r(B), "default_profile": "DEFAULT",
                "cli_region": r([None, "r1"]),
                "entry": r([None, {"expires": 100, "buckets": [{"name": "b"}]},
                            {"expires": 10, "buckets": []}]),
                "monotonic": r([0, 50, 100, 50.5]),
                "buckets": r([[], [{"name": "b1"}]]),
                "error_kind": r(ERR), "error_text": r([None, "boom"])}
    if op in ("bucket_create_route", "bucket_delete_route"):
        return {"name": "b1", "bucket_name": "b1", "empty": r([True, False, None]),
                "profile": r([None, "P2"]), "default_profile": "DEFAULT",
                "bucket": r([None, {"name": "b1"}]),
                "error_kind": r(ERR), "error_text": r([None, "boom"])}
    if op == "objects_route":
        return {"bucket_name": "b1", "objects": r([[], [{"name": "o"}]]),
                "error_kind": r(ERR), "error_text": r([None, "boom"])}
    if op == "upload_route":
        return {"bucket_name": "b1", "name": r([None, "", "dir/o.txt"]),
                "filename": r([None, "o.txt"]),
                "content_type": r([None, "", "text/plain"]),
                "result": r([None, {"name": "o"}]),
                "error_kind": r(ERR),
                "error_text": r([None, "bad", "上传文件超过 100MB 上限"]),
                "tmp_exists": r(B)}
    if op == "object_delete_route":
        return {"bucket_name": "b1", "object_name": r(["o", "dir/o.txt"]),
                "error_kind": r(ERR), "error_text": r([None, "boom"])}
    if op == "truncate_output":
        return {"text": r([None, "", "abc", "abcdef", "中文中文", "x" * 50]),
                "limit": r([None, 0, 2, 5, 20000])}
    if op == "batch_create":
        return {"host_ids": r([[], ["h1"], ["h1", "h2"], None]),
                "command": r(["uptime", "", None]),
                "uuid_hex": r(["abcdef0123456789", "abc", None]),
                "now": r([None, 0, 1700000000])}
    if op == "batch_get_cancel":
        return {"batches": r([[], [BATCH], [BATCH, BATCH2]]),
                "batch_id": r(["b1", "b2", "zz"]),
                "action": r(["get", "cancel"])}
    if op == "batch_public_view":
        return {"batch": r([None, BATCH, {"id": "x"}, {}])}
    if op == "run_batch":
        ids = r([[], ["h1"], ["h1", "h2"], ["h1", "zz"], ["h1", "h1", "h2"]])
        return {"batch": dict(BATCH, host_ids=ids,
                              cancel_requested=r(B)),
                "hosts": {"h1": "web", "h2": {"name": "db"}},
                "outcomes": {"h1": {"kind": r(["done", "error"]),
                                    "exit": r([0, 2, None]),
                                    "stdout": r(["ok", "", None]),
                                    "stderr": r(["", "warn"]),
                                    "error": r(["boom", None])},
                             "h2": {"kind": "done", "exit": 0,
                                    "stdout": "ok", "stderr": ""}},
                "stop_at": r([None, 0, 1, 2, 9])}
    if op == "batch_exec_route":
        return {"available": r(B), "confirm": r(B),
                "host_ids": r([[], ["h1"], ["h1", "h2"],
                               ["h%d" % n for n in range(21)]]),
                "command": r(["uptime", "", "  ", "echo 'x'"]),
                "blocked": r([None, "", "rm -rf"]),
                "missing": r([None, [], ["zz"], ["zz", "zz"]]),
                "batch_id": "b1", "username": "admin"}
    if op == "batch_get_route":
        return {"batch": r([None, BATCH]), "batch_id": r(["b1", "zz"])}
    if op == "batch_cancel_route":
        return {"batch": r([None, BATCH, BATCH2]),
                "batch_id": r(["b1", "zz", None]), "username": "admin"}
    if op == "batch_import_fallback":
        return {"import_ok": r(B)}
    return {}


def main():
    ops = sorted(OPS)
    total = fails = 0
    for _ in range(100):
        for op in ops:
            inp = gen(op)
            expected = OPS[op](json.loads(json.dumps(inp)))
            payload = json.dumps({"schema_version": 1, "op": op,
                                  "input": inp}, ensure_ascii=False)
            p = subprocess.run([str(BIN)], input=payload,
                               capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(p.stdout)
            except Exception:
                resp = {}
            if p.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
