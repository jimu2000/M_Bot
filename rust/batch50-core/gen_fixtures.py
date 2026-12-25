#!/usr/bin/env python3
import json, pathlib
from batch50_pure_spec import dispatch

CASES = []
def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, m in enumerate([None, "", "https://matomo.example.com",
                       "https://matomo.example.com///",
                       "https://matomo.example.com:8443/"]):
    add(f"headers-{i}", "security_headers", {"matomo_url": m})

NET = "panel.example.com"
def csrf(name, path="/api/instances", method="POST",
         origin="https://panel.example.com", referer=None, netloc=NET,
         require=True, session=True, token=True):
    add(name, "csrf_check", {"path": path, "method": method, "origin": origin,
                             "referer": referer, "netloc": netloc,
                             "require_origin": require,
                             "session_present": session, "token_valid": token})

csrf("csrf-ok")
csrf("csrf-get", method="GET")
csrf("csrf-nonapi", path="/static/app.js")
csrf("csrf-root", path="/")
csrf("csrf-put", method="PUT")
csrf("csrf-patch-bad-token", method="PATCH", token=False)
csrf("csrf-delete-cross", method="DELETE",
     origin="https://evil.example.com")
csrf("csrf-referer-cross", origin=None,
     referer="https://evil.example.com/page")
csrf("csrf-referer-ok", origin="",
     referer="https://panel.example.com/instances")
csrf("csrf-both-empty-require", origin=None, referer="  ")
csrf("csrf-both-empty-warn", origin="", referer=None, require=False)
csrf("csrf-no-session", session=False, token=False)
csrf("csrf-exempt-login", path="/api/auth/login",
     origin="https://evil.example.com", token=False)
csrf("csrf-exempt-login-sub", path="/api/auth/login/extra",
     origin=None, token=False)
csrf("csrf-exempt-send-code", path="/api/auth/telegram/send-code",
     origin=None, token=False)
csrf("csrf-exempt-verify", path="/api/auth/telegram/verify",
     origin=None, token=False)
csrf("csrf-exempt-magic", path="/api/auth/magic-login",
     origin=None, token=False)
csrf("csrf-exempt-prefix-not-sub", path="/api/auth/loginx",
     origin=None, token=False)
csrf("csrf-port-netloc", origin="https://panel.example.com:8443",
     netloc="panel.example.com:8443")
csrf("csrf-port-mismatch", origin="https://panel.example.com:8443")
csrf("csrf-schemeless", origin="panel.example.com")
csrf("csrf-protocol-relative", origin="//panel.example.com/x")
csrf("csrf-lower-method", method="post", token=False)
csrf("csrf-origin-spaces", origin="  https://panel.example.com  ")

for i, args in enumerate([(404, "主机不存在", None), (403, "没有权限", "forbidden"),
                          (500, "内部错误", ""), (400, None, "bad"),
                          (409, "冲突", 0)]):
    add(f"envelope-{i}", "http_error_envelope",
        {"status": args[0], "detail": args[1], "code": args[2]})

add("valid-one", "validation_envelope",
    {"errors": [{"loc": ["body", "port"], "msg": "必须是整数"}],
     "failed": False})
add("valid-multi", "validation_envelope",
    {"errors": [{"loc": ["body", "host"], "msg": "必填"},
                {"loc": ["query", "limit"], "msg": "过大"}],
     "failed": False})
add("valid-empty", "validation_envelope", {"errors": [], "failed": False})
add("valid-failed", "validation_envelope",
    {"errors": [{"loc": ["body"], "msg": "x"}], "failed": True})
add("valid-missing-fields", "validation_envelope",
    {"errors": [{}], "failed": False})
add("valid-int-loc", "validation_envelope",
    {"errors": [{"loc": ["body", 0, "name"], "msg": "必填"}],
     "failed": False})
add("valid-none", "validation_envelope", {"errors": None, "failed": False})

for i, args in enumerate([(False, None, True, True),
                          (True, "https://panel.example.com", True, True),
                          (True, None, False, False),
                          (True, "", True, False),
                          (True, "https://panel.example.com", False, True)]):
    add(f"startup-{i}", "startup_decision",
        {"hash_present": args[0], "panel_url": args[1],
         "plan_scheduler": args[2], "inspect_scheduler": args[3]})

for i, args in enumerate([(True, True), (True, False), (False, True),
                          (False, False)]):
    add(f"static-{i}", "static_decision",
        {"static_exists": args[0], "favicon_exists": args[1]})

add("routers", "router_order", {})
add("meta", "app_meta", {})
add("constants", "app_constants", {})

for i, args in enumerate([(True, 12345, "hello", None),
                          (True, 12345, "hello", 5),
                          (False, 12345, "hello", None),
                          (True, None, "", 0)]):
    add(f"tg-req-{i}", "telegram_request",
        {"token_present": args[0], "chat_id": args[1], "text": args[2],
         "timeout": args[3]})

def tg(name, token=True, chat=12345, text="hi", allowed=True, status=200,
       ok=True, is_dict=True, timeout=None):
    add(name, "telegram_send_decision",
        {"token_present": token, "chat_id": chat, "text": text,
         "allowed": allowed, "http_status": status, "json_ok": ok,
         "json_is_dict": is_dict, "timeout": timeout})

tg("tg-ok")
tg("tg-no-token", token=False)
tg("tg-no-chat", chat=None)
tg("tg-empty-text", text="")
tg("tg-not-allowed", allowed=False)
tg("tg-status-500", status=500)
tg("tg-json-not-ok", ok=False)
tg("tg-json-not-dict", is_dict=False)
tg("tg-chat-zero", chat=0)

for i, args in enumerate([(True, [3, 1, 2], [True, False, True]),
                          (False, [1, 2], [True, True]),
                          (True, [], []),
                          (True, [5], [True]),
                          (True, [2, 1], [True]),
                          (True, None, [True])]):
    add(f"tg-broadcast-{i}", "telegram_broadcast_count",
        {"token_present": args[0], "user_ids": args[1], "results": args[2]})

pathlib.Path(__file__).with_name("fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "cases")
