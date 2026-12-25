#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch50_pure_spec import dispatch, OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch50-core"
random.seed(50)
NET = "panel.example.com"


def gen(op):
    r = random.choice
    if op == "security_headers":
        return {"matomo_url": r([None, "", "https://matomo.example.com",
                                  "https://matomo.example.com//"])}
    if op == "csrf_check":
        return {"path": r(["/api/instances", "/api/auth/login",
                           "/api/auth/login/x", "/static/a.js", "/api/x"]),
                "method": r(["POST", "GET", "PUT", "DELETE", "PATCH", "post"]),
                "origin": r([None, "", "https://panel.example.com",
                             "https://evil.example.com", "panel.example.com",
                             "//panel.example.com/x"]),
                "referer": r([None, "https://panel.example.com/p",
                              "https://evil.example.com/p"]),
                "netloc": NET,
                "require_origin": r([True, False]),
                "session_present": r([True, False]),
                "token_valid": r([True, False])}
    if op == "http_error_envelope":
        return {"status": r([400, 403, 404, 500]),
                "detail": r(["错误", None, "x"]),
                "code": r([None, "", "forbidden", 0])}
    if op == "validation_envelope":
        return {"errors": r([[], None,
                             [{"loc": ["body", "port"], "msg": "必须是整数"}],
                             [{"loc": ["body", 0], "msg": "必填"}, {}]]),
                "failed": r([True, False])}
    if op == "startup_decision":
        return {"hash_present": r([True, False]),
                "panel_url": r([None, "", "https://panel.example.com"]),
                "plan_scheduler": r([True, False]),
                "inspect_scheduler": r([True, False])}
    if op == "static_decision":
        return {"static_exists": r([True, False]),
                "favicon_exists": r([True, False])}
    if op == "telegram_request":
        return {"token_present": r([True, False]),
                "chat_id": r([None, 12345, 0]),
                "text": r(["hi", ""]),
                "timeout": r([None, 0, 5])}
    if op == "telegram_send_decision":
        return {"token_present": r([True, False]),
                "chat_id": r([None, 12345, 0]),
                "text": r(["hi", ""]),
                "allowed": r([True, False]),
                "http_status": r([200, 500, 404]),
                "json_ok": r([True, False]),
                "json_is_dict": r([True, False]),
                "timeout": r([None, 5])}
    if op == "telegram_broadcast_count":
        return {"token_present": r([True, False]),
                "user_ids": r([[], [1], [3, 1, 2], None]),
                "results": r([[], [True], [True, False, True]])}
    return {}


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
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
