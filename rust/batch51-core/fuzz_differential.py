#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch51_pure_spec import OPS, hash_format

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch51-core"
random.seed(51)
SALT = "00112233445566778899aabbccddeeff"
STORED = [hash_format("fake-pass-1", SALT, 10), None, "", "garbage",
          "pbkdf2_sha256$10$" + SALT + "$" + "00" * 32,
          "pbkdf2_sha256$abc$aa$bb", "bcrypt$10$aa$bb"]
ROW = [None, {}, {"hour_window": 25, "hour_count": 3, "day_window": 1,
                  "day_count": 5},
       {"hour_window": 25, "hour_count": 10, "day_window": 1,
        "day_count": 30},
       {"hour_window": 0, "hour_count": 99, "day_window": 0,
        "day_count": 99}]


def gen(op):
    r = random.choice
    now = r([90000, 1000, 0, 123456.7])
    if op == "hash_format":
        return {"password": r(["fake-a", "", "假密码", None]),
                "salt_hex": r([SALT, "00ff", "zz", "", None]),
                "iterations": r([1, 10, 100, 0, "25", "x"])}
    if op in ("hash_iterations", "needs_rehash"):
        return {"stored": r(STORED)}
    if op == "verify_password":
        return {"password": r(["fake-pass-1", "wrong", "", None]),
                "stored": r(STORED)}
    if op == "password_version":
        return {"row_value": r([None, 0, 3, "7", "x", 2.9, True])}
    if op == "purge_cap":
        recs = [{"id": f"r{i}", "expires": r([100, 200, 300, 90000])}
                for i in range(r([0, 1, 3, 5]))]
        return {"records": recs, "now": r([50, 150, 250]),
                "max_stored": r([None, 1, 2, 3, 1000])}
    if op == "can_send":
        return {"last_sent": r([None, 1000, 90000]),
                "cooldown": r([None, 60, 0, 30]), "now": now}
    if op == "code_create":
        return {"code": r([None, "654321", 123456]),
                "random_value": r([0, 1, 123456, 899999]),
                "code_id": r(["cid", "", None]), "now": now,
                "expire": r([None, 300, 60])}
    if op == "code_verify":
        return {"record": r([None, {},
                             {"code_id": "cid", "code": "223456",
                              "expires": 999999,
                              "failures": r([0, 3, 4, 9])},
                             {"code_id": "cid", "code": "223456",
                              "expires": 10, "failures": 0}]),
                "code_id": r(["cid", "", None]),
                "code": r(["223456", "000000", "", 223456, None]),
                "now": now}
    if op in ("send_limit", "record_send", "release_send"):
        return {"row": r(ROW), "now": now}
    if op == "reserve_send":
        return {"last_sent": r([None, 89990, 80000]), "row": r(ROW),
                "cooldown": r([None, 60]), "now": now}
    if op == "magic_consume":
        return {"expires": r([None, 10, 999999]),
                "token": r(["fake-token", "", None]), "now": now}
    if op == "reauth_hash":
        return {"token": r(["fake-token", "", None, 123])}
    if op == "reauth_fresh":
        return {"token": r(["t", "", None]),
                "reauth_at": r([None, 1000, 89900, "x"]),
                "now": now, "limit": r([None, 60, 600])}
    if op == "main_validate":
        return {"password": r(["fake-a", "", None]),
                "confirm": r(["fake-a", "fake-b", ""])}
    if op == "db_path_decision":
        return {"kind": r([None, "none", "memory", "callable", "str",
                           "default"]),
                "value": r([None, "/tmp/fake.db", ":memory:"]),
                "data_dir": r(["/tmp/fake-data", "/tmp/fake-data/", ""]),
                "uuid_hex": r(["abc123", "", None])}
    if op == "is_memory_path":
        return {"path": r([":memory:", "file:x?mode=memory", "file:/tmp/x",
                           "/tmp/mode=memory.db", "", None])}
    if op == "schema_decision":
        return {"session_cols": r([None, [], ["id"],
                                   ["id", "password_version"]]),
                "telegram_cols": r([None, [], ["id"], ["id", "failures"]]),
                "is_memory": r([True, False]),
                "modes": r([None, {},
                            {"file": {"exists": True, "mode": 0o644},
                             "wal": {"exists": True, "mode": 0o600},
                             "shm": {"exists": False, "mode": 0o777}}])}
    if op == "connect_decision":
        return {"path": r([":memory:", "/tmp/fake.db", None]),
                "schema_done": r([True, False])}
    if op == "transaction_decision":
        return {"immediate": r([True, False]), "failed": r([True, False])}
    return {}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
