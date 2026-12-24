#!/usr/bin/env python3
"""Differential: Rust binary vs Python reference, full-JSON equality.
Usage: differential.py [path-to-notification-decision]"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import decide  # noqa: E402

NOW = 1766620800.0  # fixed epoch; hour/day windows derived


def base(**kw):
    inp = {
        "schema_version": 1, "now": NOW, "triggered": True,
        "event_key": "boot:inst-1", "title": "Title", "body": "Body",
        "group": "m-bot", "pin": False,
        "telegram_token_present": True, "telegram_chat_id": 12345,
        "allowed_chat_ids": [12345],
        "bark_enabled": True, "bark_url_present": True, "bark_key_len": 32,
        "last_dedup_key": None, "last_dedup_ts": None,
        "last_sent_ts": None, "hour_window": int(NOW // 3600),
        "hour_count": 0, "day_window": int(NOW // 86400), "day_count": 0,
        "last_triggered_ts": None, "trigger_cooldown_seconds": 0,
        "dedup_window_seconds": 5, "cooldown_seconds": 60,
        "hourly_limit": 10, "daily_limit": 30,
    }
    inp.update(kw)
    return inp


CASES = [
    ("both eligible send", base()),
    ("pin with tg", base(pin=True)),
    ("not triggered", base(triggered=False)),
    ("tg token missing, bark sends", base(telegram_token_present=False, pin=True)),
    ("tg chat null, bark sends", base(telegram_chat_id=None)),
    ("tg chat string whitelisted", base(telegram_chat_id="12345")),
    ("tg chat string spaces/+", base(telegram_chat_id=" +12345 ")),
    ("tg not whitelisted, bark sends", base(telegram_chat_id=999)),
    ("empty whitelist denies tg", base(allowed_chat_ids=[])),
    ("bark disabled, tg sends", base(bark_enabled=False)),
    ("bark url missing", base(bark_url_present=False)),
    ("bark key 31", base(bark_key_len=31)),
    ("bark key 33", base(bark_key_len=33)),
    ("neither eligible", base(telegram_token_present=False, bark_enabled=False)),
    ("whitelist blocked + bark off", base(telegram_chat_id=999, bark_enabled=False)),
    ("duplicate within 5s", base(last_dedup_key="boot:inst-1", last_dedup_ts=NOW - 4)),
    ("duplicate at exactly 5s allowed", base(last_dedup_key="boot:inst-1", last_dedup_ts=NOW - 5, cooldown_seconds=0)),
    ("different key not dup", base(last_dedup_key="other", last_dedup_ts=NOW - 1)),
    ("empty event key no dedup", base(event_key="", last_dedup_key="", last_dedup_ts=NOW - 1)),
    ("dedup disabled window 0", base(dedup_window_seconds=0, last_dedup_key="boot:inst-1", last_dedup_ts=NOW - 1)),
    ("cooldown 30s left", base(last_sent_ts=NOW - 30)),
    ("cooldown boundary int trunc allows", base(last_sent_ts=NOW - 59.5)),
    ("cooldown exactly 60 allowed", base(last_sent_ts=NOW - 60)),
    ("hourly at limit", base(hour_count=10)),
    ("hourly over limit", base(hour_count=99)),
    ("hourly stale window resets", base(hour_window=int(NOW // 3600) - 1, hour_count=99)),
    ("daily at limit", base(day_count=30)),
    ("daily stale window resets", base(day_window=int(NOW // 86400) - 1, day_count=99)),
    ("hourly before daily", base(hour_count=10, day_count=30)),
    ("cooldown before hourly", base(last_sent_ts=NOW - 10, hour_count=10)),
    ("duplicate before cooldown", base(last_dedup_key="boot:inst-1", last_dedup_ts=NOW - 1, last_sent_ts=NOW - 10)),
    ("trigger cooldown 24h", base(trigger_cooldown_seconds=86400, last_triggered_ts=NOW - 3600)),
    ("trigger cooldown exactly 24h allowed", base(trigger_cooldown_seconds=86400, last_triggered_ts=NOW - 86400, cooldown_seconds=0)),
    ("trigger cooldown before duplicate", base(trigger_cooldown_seconds=86400, last_triggered_ts=NOW - 1, last_dedup_key="boot:inst-1", last_dedup_ts=NOW - 1)),
    ("bark duplicate title stripped", base(body="Title\nrest")),
    ("bark body equals title kept", base(body="Title")),
    ("empty title/body", base(title="", body="")),
    ("custom group", base(group="alerts")),
    ("custom limits zero hourly", base(hourly_limit=0)),
    ("counts increment on send", base(hour_count=9, day_count=29)),
    ("clock skew dedup future", base(last_dedup_key="boot:inst-1", last_dedup_ts=NOW + 2)),
    ("allowed ids as strings", base(allowed_chat_ids=["111", "12345"])),
]

ERROR_CASES = [
    ("not json", "{oops"),
    ("empty stdin", ""),
    ("wrong schema", json.dumps(base(schema_version=2))),
    ("missing now", json.dumps({k: v for k, v in base().items() if k != "now"})),
    ("negative now", json.dumps(base(now=-1))),
    ("title numeric", json.dumps(base(title=3))),
    ("negative hourly limit", json.dumps(base(hourly_limit=-1))),
    ("top-level array", "[1,2]"),
]


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/notification-decision"
    failures = []
    for name, inp in CASES:
        expected = decide(inp)
        proc = subprocess.run([binary], input=json.dumps(inp),
                              capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            failures.append(f"{name}: exit {proc.returncode} {proc.stderr} {proc.stdout}")
            continue
        got = json.loads(proc.stdout)
        # JSON numbers: 1766620800.0 vs int compare equal in Python.
        if got != expected:
            failures.append(f"{name}:\n  expected={expected}\n  got={got}")
    for name, payload in ERROR_CASES:
        proc = subprocess.run([binary], input=payload,
                              capture_output=True, text=True, timeout=10)
        try:
            got = json.loads(proc.stdout)
        except Exception:
            got = {}
        if proc.returncode == 0 or got.get("ok") is not False or not got.get("error"):
            failures.append(f"error-case {name}: rc={proc.returncode} out={proc.stdout}")
    total = len(CASES) + len(ERROR_CASES)
    print(f"differential: {total - len(failures)}/{total} passed "
          f"({len(CASES)} decision + {len(ERROR_CASES)} error cases)")
    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
