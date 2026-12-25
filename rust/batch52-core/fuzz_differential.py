#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch52_pure_spec import OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch52-core"
random.seed(52)
B = [True, False]
BASE = "https://panel.example.com"


def gen(op):
    r = random.choice
    if op == "password_matches":
        return {"username": r(["admin", "root", None]), "password": r(["x", "", None]),
                "admin_username": "admin", "admin_hash_present": r(B),
                "verify_ok": r(B)}
    if op == "validate_new_password":
        return {"password": r(["abcd1234", "short1", "abcdefgh", "12345678",
                               "密码密码密码1a", None, 12345678])}
    if op == "env_hash_lines":
        return {"lines": r([[], ["A=1\n"], ["MBOT_WEB_PASSWORD_HASH=a\n", "B=2\n"],
                            ["MBOT_WEB_PASSWORD_HASH=a\n"] * 2]),
                "new_hash": r(["h1", "pbkdf2_sha256$1$aa$bb"]),
                "env_file": r([None, "/srv/.env", "rel.env", "/.env"]),
                "default_env": r([None, "/srv/d.env"])}
    if op == "is_https":
        return {"forwarded_proto": r(["https", "http", "https, http", "", None]),
                "scheme": r(["https", "http", None]), "request_present": r(B)}
    if op == "cookie_decision":
        return {"remember": r(B), "remember_days": r([0, 1, 30, 1.5]),
                "session_hours": r([0, 12, 0.5]), "https": r(B),
                "cookie_name": r(["mbot_session", None])}
    if op == "captcha_route":
        return {"enabled": r(B), "allowed": r(B), "retry": r([0, 42]),
                "generate_error": r([None, "full"])}
    if op == "csrf_route":
        return {"token_present": r(B)}
    if op == "login_decision":
        return {"captcha_enabled": r(B), "captcha_id": r([None, "cid"]),
                "captcha_answer": r([None, "ab12"]), "captcha_ok": r(B),
                "locked": r(B), "remaining": r([0, 60, 300]),
                "username": r(["admin", "root"]), "admin_username": "admin",
                "admin_hash_present": r(B), "verify_ok": r(B),
                "needs_rehash": r(B), "rehash_error": r([None, "OSError"]),
                "remember": r(B), "password_present": r(B)}
    if op == "panel_base_url":
        return {"panel_url": r([BASE, BASE + "/", "http://x.example.com", "",
                                None, "https://", BASE + "/sub"])}
    if op == "bark_login_message":
        return {"code": r(["123456", "000000"]), "base_url": BASE,
                "magic_token": "fake-token"}
    if op == "telegram_send_decision":
        return {"base_url": r([BASE, None, ""]), "reserved": r(B),
                "remaining": r([0, 30, 3600]),
                "scope": r(["cooldown", "daily", "hourly", ""]),
                "sent": r([0, 1, 2]), "send_error": r([None, "boom"])}
    if op == "telegram_login_text":
        return {"code": "123456", "base_url": BASE, "token": "fake-token"}
    if op == "telegram_verify_decision":
        return {"verify_ok": r(B), "admin_username": "admin"}
    if op == "magic_login_decision":
        return {"consume_ok": r(B), "admin_username": "admin"}
    if op == "logout_decision":
        return {"token": "fake-token", "username": r(["admin", None]),
                "all_devices": r(B), "body_present": r(B),
                "cookie_name": r(["mbot_session", None])}
    if op == "me_decision":
        return {"username": r(["admin", None])}
    if op == "reauth_decision":
        return {"locked": r(B), "remaining": r([0, 120]), "password_ok": r(B)}
    if op == "change_password_decision":
        return {"locked": r(B), "remaining": r([0, 90]), "old_ok": r(B),
                "new_password": r(["newpass123", "a1", "abcdefgh",
                                   "oldpass123"]),
                "old_password": "oldpass123",
                "env_error": r([None, "OSError"])}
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
