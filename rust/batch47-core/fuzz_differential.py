#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import copy
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch47_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch47-core"
random.seed(47)
OPS = ["is_within", "safe_path", "validate_real_path", "parent_join_path",
       "reject_symlink", "is_text_file", "entry_decision",
       "sftp_error_response", "entry_info", "sort_entries",
       "upload_id_valid", "total_chunks", "received_bytes",
       "upload_progress", "stale_decision", "upload_owner_decision",
       "init_upload_validate", "chunk_validate", "request_validate"]
PATHS = ["/home/fake", "/home/fake/a", "/home/fake/a/b.txt", "/etc",
         "/", "//home/fake", "a/b", "../etc", "./a", "a/../b", "",
         None, "/home/fake2/x", "a\x00b", ".", ".."]
MODES = [0, 0o100644, 0o40755, 0o120777, 0o100600, 0o777, None, True,
         0o140777, 0o60660, 0o104755]
VALUES = [None, 0, 1, False, True, "", "x"]
UID = "0123456789abcdef0123456789abcdef"
NAMES = ["a.txt", "b.MD", "Makefile", "x.tar.gz", ".env", "dir/a.py",
         "a.", "", None, "photo.png", "script.sh"]


def rand_parts():
    return [{"index": random.randint(-1, 3),
             "size": random.choice([0, 10, 1048576, 5]),
             "exists": random.choice([True, False])}
            for _ in range(random.randint(0, 4))]


def gen(op):
    if op == "is_within":
        return {"home": random.choice(PATHS), "path": random.choice(PATHS)}
    if op == "safe_path":
        return {"home": random.choice(PATHS),
                "requested": random.choice(PATHS)}
    if op == "validate_real_path":
        return {"home": random.choice(PATHS), "real": random.choice(PATHS)}
    if op == "parent_join_path":
        return {"home": "/home/fake",
                "real_parent": random.choice(PATHS),
                "safe": random.choice(PATHS)}
    if op == "reject_symlink":
        return {"mode": random.choice(MODES),
                "errno": random.choice([None, 2, 13, 5, 0])}
    if op == "is_text_file":
        return {"filename": random.choice(NAMES)}
    if op == "entry_decision":
        return {"exists": random.choice(VALUES),
                "owned": random.choice(VALUES),
                "username_given": random.choice(VALUES)}
    if op == "sftp_error_response":
        return {"kind": random.choice(
                    ["PermissionError", "FileNotFoundError", "OSError",
                     "SSHException", "ValueError", None]),
                "errno": random.choice([None, 2, 13, 39, 17, 5]),
                "action": random.choice(["读取", "删除", "创建"]),
                "sanitized": random.choice(["denied", "io", ""])}
    if op == "entry_info":
        return {"attr": {"name": random.choice(NAMES),
                         "size": random.choice([0, 12, None]),
                         "mtime": random.choice([0, 99, None]),
                         "mode": random.choice(MODES)},
                "target_mode": random.choice(MODES),
                "real": random.choice(PATHS),
                "home": "/home/fake",
                "stat_failed": random.choice([True, False]),
                "normalize_failed": random.choice([True, False])}
    if op == "sort_entries":
        return {"entries": [
            {"name": random.choice(["b.txt", "A.txt", "c-dir", "D-dir"]),
             "is_dir": random.choice([True, False])}
            for _ in range(random.randint(0, 5))]}
    if op == "upload_id_valid":
        return {"id": random.choice([UID, UID.upper(), "abc", None, ""])}
    if op == "total_chunks":
        return {"size": random.choice(
            [0, 1, 1048576, 1048577, -1, None, 2097152])}
    if op == "received_bytes":
        return {"parts": rand_parts()}
    if op == "upload_progress":
        return {"id": UID,
                "meta": {"filename": "a.bin",
                         "size": random.choice([0, 10, 2000, 2097152])},
                "parts": rand_parts()}
    if op == "stale_decision":
        return {"name": random.choice([UID, "nope"]),
                "created": random.choice([None, 0, 100000, 150000]),
                "mtime": random.choice([0, 100000, 150000]),
                "now": 200000}
    if op == "upload_owner_decision":
        return {"meta": random.choice(
                    [None, {"sessionId": "sess-fake"},
                     {"sessionId": "other"}, {}]),
                "session": "sess-fake"}
    if op == "init_upload_validate":
        return {"filename": random.choice(NAMES + ["dir/", ".."]),
                "size": random.choice([None, 0, 10, 104857600, 104857601])}
    if op == "chunk_validate":
        return {"total": random.choice([10, 1048576, 1048586, 0]),
                "index": random.randint(-1, 2),
                "data_len": random.choice([0, 9, 10, 11, 1048576])}
    if op == "request_validate":
        return {"kind": random.choice(
                    ["mkdir", "delete", "rename", "download", "read",
                     "write", "upload", "other"]),
                "home": "/home/fake",
                "safe": random.choice(["/home/fake", "/home/fake/a", ""]),
                "name": random.choice(["newdir", "a/b", "", ".", ".."]),
                "filename": random.choice(NAMES),
                "size": random.choice([0, 10, 1048577, 104857601, None]),
                "content_len": random.choice([0, 10, 1048577]),
                "is_dir": random.choice([True, False])}
    raise KeyError(op)


def main(rounds=100):
    fails = 0
    total = 0
    for _ in range(rounds):
        for op in OPS:
            inp = gen(op)
            expected = dispatch(op, copy.deepcopy(inp))
            payload = json.dumps(
                {"schema_version": 1, "op": op, "input": inp},
                ensure_ascii=False)
            proc = subprocess.run([str(BIN)], input=payload,
                                  capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(proc.stdout)
            except Exception:
                resp = {}
            if proc.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, payload, proc.stdout.strip(),
                      "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
