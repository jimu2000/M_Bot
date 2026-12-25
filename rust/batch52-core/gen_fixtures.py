#!/usr/bin/env python3
"""Generate fixtures.json from batch52_pure_spec (synthetic values only)."""
import json
import pathlib

import batch52_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, name, **inp):
    CASES.append({"op": op, "name": name, "input": inp,
                  "expected": spec.OPS[op](inp)})


ADMIN = "admin"
BASE = "https://panel.example.com"

# password_matches / validate
add("password_matches", "ok", username=ADMIN, password="fake-pass-1",
    admin_username=ADMIN, admin_hash_present=True, verify_ok=True)
add("password_matches", "empty-pw", username=ADMIN, password="",
    admin_username=ADMIN, admin_hash_present=True, verify_ok=True)
add("password_matches", "wrong-user", username="root", password="x",
    admin_username=ADMIN, admin_hash_present=True, verify_ok=True)
add("password_matches", "no-hash", username=ADMIN, password="x",
    admin_username=ADMIN, admin_hash_present=False, verify_ok=True)
add("password_matches", "verify-fail", username=ADMIN, password="x",
    admin_username=ADMIN, admin_hash_present=True, verify_ok=False)
add("validate_new_password", "ok", password="abcd1234")
add("validate_new_password", "short", password="abc123")
add("validate_new_password", "no-digit", password="abcdefgh")
add("validate_new_password", "no-alpha", password="12345678")
add("validate_new_password", "non-str", password=12345678)
add("validate_new_password", "none", password=None)
add("validate_new_password", "unicode-alpha", password="密码密码密码1a")
add("validate_new_password", "exactly-8", password="a1b2c3d4")

# env_hash_lines
add("env_hash_lines", "replace", lines=["A=1\n", "MBOT_WEB_PASSWORD_HASH='old'\n",
    "B=2\n"], new_hash="pbkdf2_sha256$1$aa$bb", env_file="/srv/app/.env",
    default_env="/srv/default.env")
add("env_hash_lines", "append", lines=["A=1\n"], new_hash="h2",
    env_file=None, default_env="/srv/default.env")
add("env_hash_lines", "duplicate", lines=["MBOT_WEB_PASSWORD_HASH=a\n",
    "MBOT_WEB_PASSWORD_HASH=b\n"], new_hash="h3", env_file="rel.env",
    default_env=None)
add("env_hash_lines", "root-parent", lines=[], new_hash="h4",
    env_file="/.env", default_env=None)
add("env_hash_lines", "empty-lines", lines=[], new_hash="h5",
    env_file="", default_env="d.env")
add("env_hash_lines", "no-newline-keep", lines=["A=1"], new_hash="h6",
    env_file="/x/y.env", default_env=None)

# is_https / cookie
add("is_https", "forwarded", forwarded_proto="https", scheme="http",
    request_present=True)
add("is_https", "forwarded-list", forwarded_proto=" https , http",
    scheme="http", request_present=True)
add("is_https", "forwarded-http", forwarded_proto="http", scheme="https",
    request_present=True)
add("is_https", "scheme", forwarded_proto="", scheme="https",
    request_present=True)
add("is_https", "scheme-http", forwarded_proto=None, scheme="http",
    request_present=True)
add("is_https", "no-request", forwarded_proto="https", scheme="https",
    request_present=False)
add("cookie_decision", "remember", remember=True, remember_days=30,
    session_hours=12, https=True, cookie_name="mbot_session")
add("cookie_decision", "session", remember=False, remember_days=30,
    session_hours=12, https=False, cookie_name="mbot_session")
add("cookie_decision", "fractional", remember=True, remember_days=1.5,
    session_hours=0.5, https=True, cookie_name=None)
add("cookie_decision", "zero", remember=False, remember_days=0,
    session_hours=0, https=False, cookie_name="c")

# captcha / csrf
add("captcha_route", "disabled", enabled=False, allowed=True, retry=0,
    generate_error=None)
add("captcha_route", "rate", enabled=True, allowed=False, retry=42,
    generate_error=None)
add("captcha_route", "full", enabled=True, allowed=True, retry=0,
    generate_error="full")
add("captcha_route", "ok", enabled=True, allowed=True, retry=0,
    generate_error=None)
add("csrf_route", "present", token_present=True)
add("csrf_route", "absent", token_present=False)

# login
LOGIN = dict(captcha_enabled=False, captcha_id=None, captcha_answer=None,
             captcha_ok=False, locked=False, remaining=0, username=ADMIN,
             admin_username=ADMIN, admin_hash_present=True, verify_ok=True,
             needs_rehash=False, rehash_error=None, remember=False,
             password_present=True)
add("login_decision", "ok", **LOGIN)
add("login_decision", "ok-remember-rehash", **{**LOGIN, "remember": True,
    "needs_rehash": True})
add("login_decision", "rehash-error", **{**LOGIN, "needs_rehash": True,
    "rehash_error": "OSError"})
add("login_decision", "wrong-pw", **{**LOGIN, "verify_ok": False})
add("login_decision", "no-password", **{**LOGIN, "password_present": False})
add("login_decision", "locked", **{**LOGIN, "locked": True, "remaining": 300})
add("login_decision", "captcha-missing", **{**LOGIN, "captcha_enabled": True})
add("login_decision", "captcha-no-answer", **{**LOGIN, "captcha_enabled": True,
    "captcha_id": "cid"})
add("login_decision", "captcha-wrong", **{**LOGIN, "captcha_enabled": True,
    "captcha_id": "cid", "captcha_answer": "ab12", "captcha_ok": False})
add("login_decision", "captcha-ok", **{**LOGIN, "captcha_enabled": True,
    "captcha_id": "cid", "captcha_answer": "ab12", "captcha_ok": True})
add("login_decision", "captcha-before-lock", **{**LOGIN,
    "captcha_enabled": True, "locked": True, "remaining": 60})

# panel url / bark / telegram text
add("panel_base_url", "ok", panel_url=BASE)
add("panel_base_url", "trailing-slash", panel_url=BASE + "///")
add("panel_base_url", "spaces", panel_url="  " + BASE + "/  ")
add("panel_base_url", "http", panel_url="http://panel.example.com")
add("panel_base_url", "empty", panel_url="")
add("panel_base_url", "none", panel_url=None)
add("panel_base_url", "no-netloc", panel_url="https://")
add("panel_base_url", "with-path", panel_url=BASE + "/sub")
add("bark_login_message", "basic", code="123456", base_url=BASE,
    magic_token="fake-token")
add("telegram_login_text", "basic", code="123456", base_url=BASE,
    token="fake-token")

# telegram send
TG = dict(base_url=BASE, reserved=True, remaining=0, scope="",
          sent=1, send_error=None)
add("telegram_send_decision", "ok", **TG)
add("telegram_send_decision", "no-base", **{**TG, "base_url": None})
add("telegram_send_decision", "cooldown", **{**TG, "reserved": False,
    "remaining": 30, "scope": "cooldown"})
add("telegram_send_decision", "daily", **{**TG, "reserved": False,
    "remaining": 3600, "scope": "daily"})
add("telegram_send_decision", "hourly-scope", **{**TG, "reserved": False,
    "remaining": 600, "scope": "hourly"})
add("telegram_send_decision", "send-error", **{**TG, "send_error": "boom"})
add("telegram_send_decision", "sent-zero", **{**TG, "sent": 0})
add("telegram_send_decision", "sent-two", **{**TG, "sent": 2})

# verify / magic / logout / me
add("telegram_verify_decision", "ok", verify_ok=True, admin_username=ADMIN)
add("telegram_verify_decision", "fail", verify_ok=False, admin_username=ADMIN)
add("magic_login_decision", "ok", consume_ok=True, admin_username=ADMIN)
add("magic_login_decision", "fail", consume_ok=False, admin_username=ADMIN)
add("logout_decision", "single", token="fake-token", username=ADMIN,
    all_devices=False, body_present=True, cookie_name="mbot_session")
add("logout_decision", "all", token="fake-token", username=ADMIN,
    all_devices=True, body_present=True, cookie_name="mbot_session")
add("logout_decision", "all-no-user", token="fake-token", username=None,
    all_devices=True, body_present=False, cookie_name=None)
add("me_decision", "admin", username=ADMIN)
add("me_decision", "none", username=None)

# reauth
add("reauth_decision", "ok", locked=False, remaining=0, password_ok=True)
add("reauth_decision", "wrong", locked=False, remaining=0, password_ok=False)
add("reauth_decision", "locked", locked=True, remaining=120, password_ok=True)

# change password
CH = dict(locked=False, remaining=0, old_ok=True, new_password="newpass123",
          old_password="oldpass123", env_error=None)
add("change_password_decision", "ok", **CH)
add("change_password_decision", "locked", **{**CH, "locked": True,
    "remaining": 90})
add("change_password_decision", "old-wrong", **{**CH, "old_ok": False})
add("change_password_decision", "new-short", **{**CH, "new_password": "a1"})
add("change_password_decision", "new-no-digit", **{**CH,
    "new_password": "abcdefgh"})
add("change_password_decision", "same", **{**CH, "new_password": "oldpass123"})
add("change_password_decision", "env-error", **{**CH, "env_error": "OSError"})
add("change_password_decision", "validate-before-same", **{**CH,
    "new_password": "oldpass123", "old_password": "oldpass123",
    "env_error": "OSError"})

add("body_defaults", "defaults")
add("auth_route_constants", "constants")

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures")
