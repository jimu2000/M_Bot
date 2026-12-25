#!/usr/bin/env python3
import json, pathlib
from batch65_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

for e in [True, False, None, "ImportError"]:
    add("mailbox_import_fallback", {"error": e})

CFG = {"worker_url": "https://worker.example.com", "domains": ["example.com"],
       "notify": True, "password_set": True, "configured": True,
       "admin_password": "fake-admin", "password": "fake-pass"}
for cfg in [CFG, {}, None, {"ok": False, "x": 1}, {"password": "x"},
            "nope", {"domains": []}]:
    add("public_payload", {"config": cfg})
    add("get_config_route", {"config": cfg})
add("get_config_route", {"config": CFG, "error_stage": "inbox",
                         "error_text": "读取失败"})
add("get_config_route", {"config": CFG, "error_stage": "other",
                         "error_text": "x"})

for v in [None, "", "example.com", "Example.COM, test.example.org",
          "a.com;b.com，c.com；d.com e.com", ".a.com., A.COM",
          ["a.com, b.com", "c.com", None, "", "A.com"], [], 123, True,
          "  spaced.com  ", "..dots.com.."]:
    add("parse_domains", {"value": v})

for raw in ["123", " 007 ", "abc", "", None, 42, 0, "12a", "-5",
            "  x-1 ", True, 1.5]:
    add("coerce_id", {"raw": raw})

for d in ["example.com", "sub.example.co.uk", ".Example.COM.", "", None,
          "example", "example.c", "-bad.com", "bad-.com", "a..com",
          "exa mple.com", "a" * 64 + ".com", "ok-name.example.com",
          "example.123", "  spaced.com  "]:
    add("clean_domain", {"domain": d})

for a in ["user@example.com", " user+tag@sub.example.com ", "", None,
          "no-at", "a@b@c.com", "a b@example.com", "@example.com",
          "user@", "a" * 65 + "@example.com", "u@x"]:
    add("clean_address", {"address": a})

PAGE = {"results": [{"id": 1}], "total": 9, "has_more": True,
        "limit": 5, "offset": 5}
for page, limit, offset in [(PAGE, 50, 0), ({}, 50, 0), (None, 10, 2),
                            ({"results": None, "total": 0}, 50, 0),
                            ({"limit": 0, "offset": 0, "total": 3}, 50, 7),
                            ("nope", 50, 0)]:
    add("page_payload", {"page": page, "limit": limit, "offset": offset})

SET = {"config": CFG}
for body in [{"worker_url": "https://w.example.com/"},
             {"worker_url": "http://w.example.com///"},
             {"worker_url": "ftp://w.example.com"},
             {"worker_url": ""}, {"worker_url": "  "},
             {"password_present": True}, {"password_present": False},
             {"domains": "a.com, B.com"}, {"domains": ["a.com"]},
             {"domains": None}, {"notify": True}, {"notify": 0},
             {}, {"worker_url": None, "notify": None},
             {"worker_url": "https://w.example.com", "notify": True,
              "domains": "a.com", "password_present": True}]:
    add("set_config_route", {**SET, "body": body})
add("set_config_route", {**SET, "body": {"worker_url": "https://w.example.com"},
                         "blocked": True, "reason": "内网地址"})
add("set_config_route", {**SET, "body": {"worker_url": "https://w.example.com"},
                         "blocked": False, "reason": "x"})
for st in ["update_inbox", "update_value", "public_inbox", "public_value",
           "other"]:
    add("set_config_route", {**SET, "body": {"notify": True},
                             "error_stage": st, "error_text": "保存失败"})

for result in [{"ok": True, "domains": ["a.com"]}, {"ok": False},
               {"ok": False, "error": "密码错误"}, {}, None, "ok",
               {"ok": True, "error": "ignored"}]:
    add("test_route", {"result": result})
add("test_route", {"result": {"ok": True}, "error_stage": "inbox",
                   "error_text": "未就绪"})

for body, result in [({"name": "box", "domain": "example.com"},
                      {"address": "box@example.com"}),
                     ({}, {}), ({"name": "  ", "domain": None}, None),
                     ({"name": "a"}, {"ok": False, "id": 3})]:
    add("create_address_route", {"body": body, "result": result})
add("create_address_route", {"body": {"name": "a"}, "result": None,
                             "error_stage": "inbox",
                             "error_text": "创建失败"})

LIST = {"limit": 50, "offset": 0, "domain": "example.com", "query": "box",
        "configured": True, "page": PAGE}
for inp in [LIST, {**LIST, "configured": False}, {**LIST, "domain": "bad"},
            {**LIST, "domain": None, "query": "  "},
            {**LIST, "domain": ".EXAMPLE.com."},
            {**LIST, "configured": False, "domain": "bad"},
            {**LIST, "error_stage": "page_inbox", "error_text": "拉取失败"},
            {**LIST, "page": None}]:
    add("list_addresses_route", inp)

for i in ["5", "abc", None]:
    add("delete_address_route", {"id": i})
    add("delete_mail_route", {"id": i})
add("delete_address_route", {"id": "5", "error_stage": "inbox",
                             "error_text": "删除失败"})
add("delete_mail_route", {"id": "5", "error_stage": "inbox",
                          "error_text": "删除失败"})

MAILS = {"limit": 50, "offset": 0, "address": "box@example.com",
         "domain": "example.com", "full": False, "configured": True,
         "page": PAGE}
for inp in [MAILS, {**MAILS, "configured": False, "full": True},
            {**MAILS, "address": "bad"}, {**MAILS, "domain": "bad"},
            {**MAILS, "address": None, "domain": None},
            {**MAILS, "error_stage": "page_inbox",
             "error_text": "拉取失败"}]:
    add("list_mails_route", inp)

GET = {"id": "7", "address": "box@example.com", "configured": True,
       "mail": {"id": 7, "subject": "hi"}}
for inp in [GET, {**GET, "configured": False}, {**GET, "address": "bad"},
            {**GET, "address": None}, {**GET, "mail": None}]:
    add("get_mail_route", inp)
for st in ["get_value", "get_notfound", "get_inbox", "other"]:
    add("get_mail_route", {**GET, "error_stage": st,
                           "error_text": "邮件不存在"})

DOMS = {"configured_domains": ["example.com", "b.com"],
        "configured": True,
        "worker_domains": ["b.com", "C.com", "example.com"]}
for inp in [DOMS, {**DOMS, "configured": False},
            {**DOMS, "worker_domains": None},
            {**DOMS, "configured_domains": None},
            {**DOMS, "error_stage": "worker_inbox",
             "error_text": "worker 失败"},
            {**DOMS, "error_stage": "outer_inbox",
             "error_text": "配置失败"},
            {**DOMS, "configured": False, "error_stage": "outer_inbox",
             "error_text": "配置失败"}]:
    add("list_domains_route", inp)

for inp in [{"text": "box@example.com", "png": [137, 80, 78, 71]},
            {"text": "x", "png": None}, {"text": None, "png": []},
            {"text": "x", "png": [1], "error_stage": "inbox",
             "error_text": "生成失败"}]:
    add("qr_route", inp)

add("mailbox_body_defaults", {})
add("mailbox_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
