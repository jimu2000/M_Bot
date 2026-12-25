#!/usr/bin/env python3
"""Generate fixtures.json from batch51_pure_spec (synthetic values only)."""
import json
import pathlib

import batch51_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, name, **inp):
    CASES.append({"op": op, "name": name, "input": inp,
                  "expected": spec.OPS[op](inp)})


SALT = "00112233445566778899aabbccddeeff"
stored1 = spec.hash_format("fake-pass-1", SALT, 1000)
stored_low = spec.hash_format("fake-pass-1", SALT, 999)
stored_edge = "pbkdf2_sha256$600000$" + SALT + "$" + "00" * 32

# hash_format / iterations / rehash / verify
add("hash_format", "basic", password="fake-pass-1", salt_hex=SALT,
    iterations=1000)
add("hash_format", "one-iter", password="x", salt_hex="00ff", iterations=1)
add("hash_format", "unicode-pw", password="假密码", salt_hex=SALT,
    iterations=10)
add("hash_format", "empty-pw", password="", salt_hex=SALT, iterations=10)
add("hash_format", "bad-salt", password="x", salt_hex="zz", iterations=10)
add("hash_format", "odd-salt", password="x", salt_hex="abc", iterations=10)
add("hash_format", "zero-iter-clamp", password="x", salt_hex=SALT,
    iterations=0)
add("hash_format", "str-iter", password="x", salt_hex=SALT,
    iterations=" 25 ")
add("hash_iterations", "ok", stored=stored1)
add("hash_iterations", "none", stored=None)
add("hash_iterations", "empty", stored="")
add("hash_iterations", "wrong-prefix", stored="bcrypt$1000$aa$bb")
add("hash_iterations", "three-parts", stored="pbkdf2_sha256$1000$aa")
add("hash_iterations", "five-parts", stored="pbkdf2_sha256$1000$aa$bb$cc")
add("hash_iterations", "non-int", stored="pbkdf2_sha256$abc$aa$bb")
add("hash_iterations", "underscore", stored="pbkdf2_sha256$1_000$aa$bb")
add("hash_iterations", "negative", stored="pbkdf2_sha256$-5$aa$bb")
add("needs_rehash", "low", stored=stored_low)
add("needs_rehash", "edge-600k", stored=stored_edge)
add("needs_rehash", "unparseable", stored="garbage")
add("needs_rehash", "none", stored=None)
add("verify_password", "ok", password="fake-pass-1", stored=stored1)
add("verify_password", "wrong", password="fake-pass-2", stored=stored1)
add("verify_password", "empty-pw", password="", stored=stored1)
add("verify_password", "no-stored", password="x", stored=None)
add("verify_password", "bad-hex-salt", password="x",
    stored="pbkdf2_sha256$10$zz$" + "00" * 32)
add("verify_password", "bad-hex-hash", password="x",
    stored="pbkdf2_sha256$10$" + SALT + "$zz")
add("verify_password", "uppercase-hash", password="fake-pass-1",
    stored=stored1.upper().replace("PBKDF2_SHA256", "pbkdf2_sha256"))
add("verify_password", "zero-iter", password="x",
    stored="pbkdf2_sha256$0$" + SALT + "$" + "00" * 32)
add("password_version", "int", row_value=3)
add("password_version", "missing", row_value=None)
add("password_version", "str", row_value="7")
add("password_version", "garbage", row_value="x")
add("password_version", "float", row_value=2.9)
add("password_version", "bool", row_value=True)

# purge_cap
recs = [{"id": "a", "expires": 100}, {"id": "b", "expires": 200},
        {"id": "c", "expires": 300}, {"id": "d", "expires": 400}]
add("purge_cap", "expired-only", records=recs, now=150, max_stored=1000)
add("purge_cap", "cap-excess", records=recs, now=50, max_stored=3)
add("purge_cap", "cap-exact", records=recs, now=50, max_stored=4)
add("purge_cap", "cap-under", records=recs, now=50, max_stored=5)
add("purge_cap", "all-expired", records=recs, now=400, max_stored=1000)
add("purge_cap", "empty", records=[], now=50, max_stored=1000)
add("purge_cap", "tie-expires",
    records=[{"id": "a", "expires": 200}, {"id": "b", "expires": 200},
             {"id": "c", "expires": 200}], now=50, max_stored=2)
add("purge_cap", "missing-expires", records=[{"id": "a"}], now=50,
    max_stored=1000)
add("purge_cap", "default-cap", records=recs, now=50, max_stored=None)

# can_send / code
add("can_send", "never", last_sent=None, cooldown=None, now=1000)
add("can_send", "cooling", last_sent=1000, cooldown=60, now=1030)
add("can_send", "exactly-done", last_sent=1000, cooldown=60, now=1060)
add("can_send", "sub-second", last_sent=1000, cooldown=60, now=1059.5)
add("can_send", "default-cooldown", last_sent=1000, cooldown=None, now=1030)
add("code_create", "random", code=None, random_value=123456,
    code_id="cid1", now=1000, expire=None)
add("code_create", "random-zero", code=None, random_value=0,
    code_id="cid2", now=1000, expire=300)
add("code_create", "random-max", code=None, random_value=899999,
    code_id="cid3", now=1000, expire=60)
add("code_create", "given", code="654321", random_value=0,
    code_id="cid4", now=1000, expire=None)
rec = {"code_id": "cid1", "code": "223456", "expires": 1300, "failures": 0}
add("code_verify", "ok", record=rec, code_id="cid1", code="223456", now=1100)
add("code_verify", "ok-strip", record=rec, code_id="cid1",
    code=" 223456 ", now=1100)
add("code_verify", "wrong", record=rec, code_id="cid1", code="000000",
    now=1100)
add("code_verify", "wrong-4th", record={**rec, "failures": 3},
    code_id="cid1", code="000000", now=1100)
add("code_verify", "wrong-5th", record={**rec, "failures": 4},
    code_id="cid1", code="000000", now=1100)
add("code_verify", "expired", record=rec, code_id="cid1", code="223456",
    now=1300)
add("code_verify", "no-record", record=None, code_id="cid1", code="223456",
    now=1100)
add("code_verify", "no-id", record=rec, code_id="", code="223456", now=1100)
add("code_verify", "no-code", record=rec, code_id="cid1", code="", now=1100)
add("code_verify", "int-code", record=rec, code_id="cid1", code=223456,
    now=1100)

# send limits: now=90000 -> hour 25, day 1
NOW = 90000
row_ok = {"hour_window": 25, "hour_count": 3, "day_window": 1, "day_count": 5}
row_hour = {**row_ok, "hour_count": 10, "day_count": 10}
row_day = {**row_ok, "hour_count": 2, "day_count": 30}
row_stale = {"hour_window": 24, "hour_count": 99, "day_window": 0,
             "day_count": 99}
add("send_limit", "ok", row=row_ok, now=NOW)
add("send_limit", "hourly", row=row_hour, now=NOW)
add("send_limit", "daily", row=row_day, now=NOW)
add("send_limit", "stale-windows", row=row_stale, now=NOW)
add("send_limit", "no-row", row=None, now=NOW)
add("record_send", "same-window", row=row_ok, now=NOW)
add("record_send", "stale", row=row_stale, now=NOW)
add("record_send", "no-row", row=None, now=NOW)
add("reserve_send", "ok", last_sent=None, row=row_ok, cooldown=60, now=NOW)
add("reserve_send", "cooldown", last_sent=NOW - 10, row=row_ok,
    cooldown=60, now=NOW)
add("reserve_send", "hourly", last_sent=None, row=row_hour, cooldown=60,
    now=NOW)
add("reserve_send", "daily", last_sent=NOW - 3600, row=row_day,
    cooldown=60, now=NOW)
add("release_send", "decrement", row=row_ok, now=NOW)
add("release_send", "floor-zero",
    row={**row_ok, "hour_count": 0, "day_count": 0}, now=NOW)
add("release_send", "stale", row=row_stale, now=NOW)
add("release_send", "no-row", row=None, now=NOW)

# magic / reauth / main
add("magic_consume", "valid", expires=2000, token="fake-token", now=1000)
add("magic_consume", "expired", expires=1000, token="fake-token", now=1000)
add("magic_consume", "no-token", expires=2000, token="", now=1000)
add("magic_consume", "no-expires", expires=None, token="fake-token",
    now=1000)
add("reauth_hash", "token", token="fake-token")
add("reauth_hash", "empty", token="")
add("reauth_hash", "none", token=None)
add("reauth_fresh", "fresh", token="t", reauth_at=1000, now=1500,
    limit=None)
add("reauth_fresh", "edge", token="t", reauth_at=1000, now=1600, limit=None)
add("reauth_fresh", "no-token", token="", reauth_at=1000, now=1100,
    limit=None)
add("reauth_fresh", "no-record", token="t", reauth_at=None, now=1100,
    limit=None)
add("reauth_fresh", "custom-limit", token="t", reauth_at=1000, now=1030,
    limit=60)
add("main_validate", "empty", password="", confirm="")
add("main_validate", "mismatch", password="fake-a", confirm="fake-b")
add("main_validate", "ok", password="fake-a", confirm="fake-a")

# db path / memory / schema / connect / transaction
add("db_path_decision", "none-kind", kind=None, value=None,
    data_dir="/tmp/fake-data", uuid_hex="abc123")
add("db_path_decision", "memory-kind", kind="memory", value=None,
    data_dir="/tmp/fake-data", uuid_hex="abc123")
add("db_path_decision", "callable", kind="callable",
    value="/tmp/fake-data/custom.db", data_dir="/tmp/fake-data",
    uuid_hex="abc123")
add("db_path_decision", "str", kind="str", value=":memory:",
    data_dir="/tmp/fake-data", uuid_hex="abc123")
add("db_path_decision", "default", kind="default", value=None,
    data_dir="/tmp/fake-data/", uuid_hex="abc123")
add("db_path_decision", "default-no-dir", kind="default", value=None,
    data_dir="", uuid_hex="abc123")
add("is_memory_path", "memory", path=":memory:")
add("is_memory_path", "uri", path="file:mbot-auth-x?mode=memory&cache=shared")
add("is_memory_path", "file-no-mode", path="file:/tmp/fake.db")
add("is_memory_path", "plain", path="/tmp/fake.db")
add("is_memory_path", "mode-in-plain", path="/tmp/mode=memory.db")
modes_bad = {"file": {"exists": True, "mode": 0o644},
             "wal": {"exists": True, "mode": 0o600},
             "shm": {"exists": False, "mode": 0o644}}
add("schema_decision", "alters-and-chmod",
    session_cols=["id", "username"], telegram_cols=["id"],
    is_memory=False, modes=modes_bad)
add("schema_decision", "up-to-date",
    session_cols=["id", "password_version"],
    telegram_cols=["id", "failures"], is_memory=False,
    modes={"file": {"exists": True, "mode": 0o600}})
add("schema_decision", "memory-no-chmod", session_cols=[],
    telegram_cols=[], is_memory=True, modes=modes_bad)
add("schema_decision", "no-cols", session_cols=None, telegram_cols=None,
    is_memory=False, modes=None)
add("connect_decision", "file-new", path="/tmp/fake.db", schema_done=False)
add("connect_decision", "file-done", path="/tmp/fake.db", schema_done=True)
add("connect_decision", "memory", path=":memory:", schema_done=False)
add("transaction_decision", "immediate-commit", immediate=True, failed=False)
add("transaction_decision", "plain-rollback", immediate=False, failed=True)
add("auth_constants", "all")

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures")
