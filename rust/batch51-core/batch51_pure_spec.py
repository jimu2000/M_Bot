#!/usr/bin/env python3
"""batch51 pure-logic spec: web/auth + auth_store uncovered (VERSION 3.42).

Mirror of the leader's interconnect spec (2026-12-25 17:33 CST).
Synthetic password/code/token only. Shadow pool: not deployed, not hooked
into execution. Return shapes / field names marked in SPEC.md are
reconstruction assumptions for the leader to check against the original.
"""
import hashlib
import math

ITERATIONS = 600000
PREFIX = "pbkdf2_sha256"
TABLES = ["sessions", "login_guard", "telegram_codes", "telegram_cooldowns",
          "telegram_send_limits", "magic_tokens", "captchas", "captcha_rate",
          "reauth", "meta"]


def _s(v):
    return v if isinstance(v, str) else ""


def _py_str(v):
    if isinstance(v, str):
        return v
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def _int_like(v):
    """Python int() approximation: bool->1/0, float truncates toward zero,
    str strips and parses [+-]digits (underscores between digits allowed).
    Returns None on failure."""
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return int(v)
    if isinstance(v, str):
        t = v.strip().replace("_", "")
        if not t:
            return None
        sign = 1
        if t[0] in "+-":
            sign = -1 if t[0] == "-" else 1
            t = t[1:]
        if not t or not t.isdigit() or not t.isascii():
            return None
        return sign * int(t)
    return None


def _num(v):
    """Python float() approximation for JSON values; None on failure."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _hex_bytes(v):
    if not isinstance(v, str) or len(v) % 2:
        return None
    try:
        return bytes.fromhex(v)
    except ValueError:
        return None


# --- password hash -------------------------------------------------------

def hash_format(password, salt_hex, iterations):
    it = ITERATIONS if iterations is None else _int_like(iterations)
    if it is None:
        it = ITERATIONS
    if it < 1:
        it = 1
    salt = _hex_bytes(salt_hex)
    if salt is None:
        salt = b""
    digest = hashlib.pbkdf2_hmac("sha256", _s(password).encode("utf-8"),
                                  salt, it)
    return f"{PREFIX}${it}${_s(salt_hex)}${digest.hex()}"


def _parse_stored(stored):
    if not stored or not isinstance(stored, str):
        return None
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != PREFIX:
        return None
    return parts


def hash_iterations(stored):
    parts = _parse_stored(stored)
    if parts is None:
        return None
    return _int_like(parts[1])


def needs_rehash(stored):
    it = hash_iterations(stored)
    if it is None:
        return False
    return it < ITERATIONS


def verify_password(password, stored):
    if not password or not stored:
        return False
    parts = _parse_stored(stored)
    if parts is None:
        return False
    it = _int_like(parts[1])
    salt = _hex_bytes(parts[2])
    expected = _hex_bytes(parts[3])
    if it is None or it < 1 or salt is None or expected is None:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", _s(password).encode("utf-8"),
                                  salt, it)
    # constant-time compare of the hex forms (case-sensitive)
    import hmac
    return hmac.compare_digest(digest.hex(), parts[3])


def password_version(row_value):
    v = _int_like(row_value)
    return v if v is not None else 0


# --- telegram code / limits ---------------------------------------------

def purge_cap(records, now, max_stored):
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    cap = 1000 if max_stored is None else _int_like(max_stored)
    if cap is None:
        cap = 1000
    recs = [r for r in records if isinstance(r, dict)] \
        if isinstance(records, list) else []

    def expires(r):
        e = _num(r.get("expires"))
        return 0.0 if e is None else e

    deleted = [r.get("id") for r in recs if expires(r) <= now_n]
    keep = [r for r in recs if expires(r) > now_n]
    if len(keep) >= cap:
        excess = len(keep) - cap + 1
        order = sorted(range(len(keep)), key=lambda i: expires(keep[i]))
        drop_idx = set(order[:excess]) if excess > 0 else set()
        deleted += [keep[i].get("id") for i in order[:excess]] \
            if excess > 0 else []
        keep = [r for i, r in enumerate(keep) if i not in drop_idx]
    return [[r.get("id") for r in keep], deleted]


def can_send(last_sent, cooldown, now):
    if last_sent is None:
        return [True, 0]
    cd = 60 if cooldown is None else _num(cooldown)
    cd = 60.0 if cd is None else cd
    last = _num(last_sent)
    now_n = _num(now)
    remaining = int(cd - ((0.0 if now_n is None else now_n)
                          - (0.0 if last is None else last)))
    if remaining <= 0:
        return [True, 0]
    return [False, remaining]


def code_create(code, random_value, code_id, now, expire):
    if code is None:
        rv = _int_like(random_value)
        rv = 0 if rv is None else rv
        code = f"{100000 + (rv % 900000):06d}"
    else:
        code = _py_str(code)
    exp = 300 if expire is None else _num(expire)
    exp = 300.0 if exp is None else exp
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    expires = now_n + exp
    if expires == int(expires):
        expires = int(expires)
    return {"code_id": code_id, "code": code, "expires": expires,
            "failures": 0}


def code_verify(record, code_id, code, now):
    if not code_id or not code:
        return [False, "none", record]
    if not isinstance(record, dict) or not record:
        return [False, "none", record]
    expires = _num(record.get("expires"))
    expires = 0.0 if expires is None else expires
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    if expires <= now_n:
        return [False, "delete", None]
    if record.get("code") == _py_str(code).strip():
        return [True, "delete", None]
    failures = _int_like(record.get("failures"))
    failures = (0 if failures is None else failures) + 1
    if failures >= 5:
        return [False, "delete", None]
    updated = dict(record)
    updated["failures"] = failures
    return [False, "update", updated]


def _windows(now):
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    return now_n, math.floor(now_n / 3600), math.floor(now_n / 86400)


def _row_counts(row, hour, day):
    row = row if isinstance(row, dict) else {}

    def count(window_key, count_key, window):
        if _int_like(row.get(window_key)) != window:
            return 0
        c = _int_like(row.get(count_key))
        return 0 if c is None else c

    return (count("hour_window", "hour_count", hour),
            count("day_window", "day_count", day))


def send_limit(row, now):
    now_n, hour, day = _windows(now)
    hour_count, day_count = _row_counts(row, hour, day)
    if hour_count >= 10:
        retry = max(int((hour + 1) * 3600 - now_n) + 1, 1)
        return [False, retry, "hourly"]
    if day_count >= 30:
        retry = max(int((day + 1) * 86400 - now_n) + 1, 1)
        return [False, retry, "daily"]
    return [True, 0, ""]


def record_send(row, now):
    _, hour, day = _windows(now)
    hour_count, day_count = _row_counts(row, hour, day)
    return {"hour_window": hour, "hour_count": hour_count + 1,
            "day_window": day, "day_count": day_count + 1}


def reserve_send(last_sent, row, cooldown, now):
    ok, remaining = can_send(last_sent, cooldown, now)
    if not ok:
        return [False, remaining, "cooldown", last_sent, row]
    ok, retry, reason = send_limit(row, now)
    if not ok:
        return [False, retry, reason, last_sent, row]
    return [True, 0, "", now, record_send(row, now)]


def release_send(row, now):
    if not isinstance(row, dict):
        return [None, None]
    _, hour, day = _windows(now)
    hour_count, day_count = _row_counts(row, hour, day)
    return [None, {"hour_window": hour,
                   "hour_count": max(hour_count - 1, 0),
                   "day_window": day,
                   "day_count": max(day_count - 1, 0)}]


# --- magic / reauth ------------------------------------------------------

def magic_consume(expires, token, now):
    if not token:
        return [False, False]
    exp = _num(expires)
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    return [exp is not None and exp > now_n, True]


def reauth_hash(token):
    text = _py_str(token) if token else ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def reauth_fresh(token, reauth_at, now, limit):
    if not token or reauth_at is None:
        return False
    lim = 600 if limit is None else _num(limit)
    lim = 600.0 if lim is None else lim
    at = _num(reauth_at)
    if at is None:
        return False
    now_n = _num(now)
    now_n = 0.0 if now_n is None else now_n
    return now_n - at < lim


def main_validate(password, confirm):
    if not password:
        return [False, 1, "密码不能为空。"]
    if password != confirm:
        return [False, 1, "两次密码不一致，请重新运行。"]
    return [True, 0, [
        "生成 Web 面板管理员密码哈希（哈希只显示一次，请妥善保存）",
        "<hash>",
        "把上面这行设为环境变量 MBOT_WEB_PASSWORD_HASH 后再启动面板，例如：",
        "  export MBOT_WEB_PASSWORD_HASH='<上面那行>'",
    ]]


# --- auth_store decisions ------------------------------------------------

def db_path_decision(kind, value, data_dir, uuid_hex):
    if kind is None or kind in ("none", "memory"):
        return {"path": f"file:mbot-auth-{_s(uuid_hex)}?mode=memory&cache=shared",
                "anchor": True, "busy_timeout": 5000}
    if kind in ("callable", "str"):
        return {"path": value, "anchor": False, "busy_timeout": 5000}
    base = _s(data_dir).rstrip("/")
    path = f"{base}/mbot_sessions.db" if base else "mbot_sessions.db"
    return {"path": path, "anchor": False, "busy_timeout": 5000}


def is_memory_path(path):
    p = _s(path)
    return p == ":memory:" or (p.startswith("file:") and "mode=memory" in p)


def schema_decision(session_cols, telegram_cols, is_memory, modes):
    modes = modes if isinstance(modes, dict) else {}
    chmod = []
    if not is_memory:
        for name in ("file", "wal", "shm"):
            entry = modes.get(name)
            if not isinstance(entry, dict) or not entry.get("exists"):
                continue
            mode = _int_like(entry.get("mode"))
            mode = 0 if mode is None else mode
            if mode & 0o777 != 0o600:
                chmod.append(name)
    return {
        "tables": list(TABLES),
        "alter_sessions_password_version": bool(session_cols)
            and "password_version" not in session_cols,
        "alter_telegram_failures": bool(telegram_cols)
            and "failures" not in telegram_cols,
        "chmod": chmod,
    }


def connect_decision(path, schema_done):
    memory = is_memory_path(path)
    return {"uri": memory, "timeout": 5, "busy_timeout": 5000,
            "wal": not memory,
            "synchronous": None if memory else "NORMAL",
            "create_schema": not schema_done}


def transaction_decision(immediate, failed):
    return {"begin": "BEGIN IMMEDIATE" if immediate else "BEGIN",
            "finish": "rollback" if failed else "commit",
            "close": True, "suppress": False}


def auth_constants():
    return {
        "hash_algorithm": "sha256",
        "iterations": ITERATIONS,
        "salt_bytes": 16,
        "prefix": PREFIX,
        "telegram_expire": 300,
        "telegram_cooldown": 60,
        "telegram_max_failures": 5,
        "telegram_hourly_limit": 10,
        "telegram_daily_limit": 30,
        "magic_expire": 300,
        "telegram_max_stored": 1000,
        "magic_max_stored": 1000,
        "reauth_limit": 600,
        "db_filename": "mbot_sessions.db",
        "busy_timeout": 5000,
    }


OPS = {
    "hash_format": lambda i: hash_format(i.get("password"),
                                         i.get("salt_hex"),
                                         i.get("iterations")),
    "hash_iterations": lambda i: hash_iterations(i.get("stored")),
    "needs_rehash": lambda i: needs_rehash(i.get("stored")),
    "verify_password": lambda i: verify_password(i.get("password"),
                                                 i.get("stored")),
    "password_version": lambda i: password_version(i.get("row_value")),
    "purge_cap": lambda i: purge_cap(i.get("records"), i.get("now"),
                                     i.get("max_stored")),
    "can_send": lambda i: can_send(i.get("last_sent"), i.get("cooldown"),
                                   i.get("now")),
    "code_create": lambda i: code_create(i.get("code"),
                                         i.get("random_value"),
                                         i.get("code_id"), i.get("now"),
                                         i.get("expire")),
    "code_verify": lambda i: code_verify(i.get("record"), i.get("code_id"),
                                         i.get("code"), i.get("now")),
    "send_limit": lambda i: send_limit(i.get("row"), i.get("now")),
    "record_send": lambda i: record_send(i.get("row"), i.get("now")),
    "reserve_send": lambda i: reserve_send(i.get("last_sent"), i.get("row"),
                                           i.get("cooldown"), i.get("now")),
    "release_send": lambda i: release_send(i.get("row"), i.get("now")),
    "magic_consume": lambda i: magic_consume(i.get("expires"),
                                             i.get("token"), i.get("now")),
    "reauth_hash": lambda i: reauth_hash(i.get("token")),
    "reauth_fresh": lambda i: reauth_fresh(i.get("token"),
                                           i.get("reauth_at"), i.get("now"),
                                           i.get("limit")),
    "main_validate": lambda i: main_validate(i.get("password"),
                                             i.get("confirm")),
    "db_path_decision": lambda i: db_path_decision(i.get("kind"),
                                                   i.get("value"),
                                                   i.get("data_dir"),
                                                   i.get("uuid_hex")),
    "is_memory_path": lambda i: is_memory_path(i.get("path")),
    "schema_decision": lambda i: schema_decision(i.get("session_cols"),
                                                 i.get("telegram_cols"),
                                                 i.get("is_memory"),
                                                 i.get("modes")),
    "connect_decision": lambda i: connect_decision(i.get("path"),
                                                   i.get("schema_done")),
    "transaction_decision": lambda i: transaction_decision(
        i.get("immediate"), i.get("failed")),
    "auth_constants": lambda i: auth_constants(),
}
