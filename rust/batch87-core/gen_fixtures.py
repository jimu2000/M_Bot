#!/usr/bin/env python3
import copy, json, pathlib
from batch87_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](copy.deepcopy(inp))})

ENTRIES = [
    {"id": "inst-1", "name": "甲机", "ip": "203.0.113.20", "city": "新加坡",
     "rx": 10.5, "tx": 20.25, "guard_enabled": True, "ssh_port": 16789,
     "guard_status": "运行中"},
    {"id": "inst-2", "name": "乙机", "ip": "203.0.113.21", "rx": None,
     "tx": None, "error": "vnstat 无本月数据", "conflict": True},
    {"id": "inst-3", "name": "丙机", "ip": None, "error": "无公网 IP"}]
MAILS = [
    {"id": 1, "address": "a@example.com", "source": "发件甲",
     "subject": "验证码", "code": "123456", "time": "2026-12-25T10:00:00",
     "preview": "您的验证码"},
    {"id": 2, "address": "b@example.com", "source": "发件乙",
     "subject": "通知", "preview": "正文预览"}]
ADDRS = [{"id": "addr-1", "address": "a@example.com"},
         {"id": "addr-2", "name": "b", "domain": "example.com"}]
BASE = {
    "profiles": ["DEFAULT", "B"], "counts": {"DEFAULT": 2, "B": 1},
    "labels": {"DEFAULT": "主账号", "B": "备用账号"},
    "profile": "DEFAULT", "region": "ap-singapore-1",
    "regions": [{"code": "ap-singapore-1", "name": "新加坡"},
                {"code": "us-ashburn-1", "name": "阿什本"}],
    "cfg": {"region": "ap-singapore-1", "enabled": True,
            "interval_hours": 1, "action": "alert_stop",
            "scope": "paid_only", "stop_mode": "downscale_delete",
            "protected_last": True, "thresholds": {"DEFAULT": 1.0},
            "domains": ["example.com", "mail.example.com"],
            "notify_enabled": True, "chat": 1001, "configured": True},
    "summary": {"A1 核数": "3/4", "内存": "13/24GB"},
    "entries": ENTRIES, "guard_label": "看门狗：已开启",
    "instances": [{"id": "inst-1", "name": "甲机", "state": "RUNNING",
                   "ip": "203.0.113.20"},
                  {"id": "inst-2", "name": "乙机", "state": "RUNNING",
                   "ip": "203.0.113.21"},
                  {"id": "inst-3", "name": "丙机", "state": "STOPPED",
                   "ip": "203.0.113.22"}],
    "results": {"inst-1": {"code": 0, "rx": 10.5, "tx": 20.25},
                "inst-2": {"code": 1, "stderr": "vnstat: not found",
                           "install_ok": True,
                           "retry": {"code": 0, "rx": 1, "tx": 2}}},
    "guard_key_present": True, "data": "q:list", "months": 3,
    "now_month": "2026-12", "env_count": 2, "chat": 1001, "user": 1001,
    "allowed": [1001], "private": True, "type": "private",
    "domains": ["example.com", "mail.example.com"],
    "result": {"address": "new@example.com", "action": "installed",
               "test": True, "checked": True, "count": 2,
               "details": [{"label": "主账号", "cost": 0.5,
                            "currency": "SGD"}],
               "items": MAILS},
    "item": {"id": "addr-1", "address": "a@example.com"},
    "text": "123456", "message": True, "caption": "123456",
    "enabled": True, "mails": MAILS, "addresses": ADDRS,
    "domain": "example.com", "configured": True, "notify_chat": 1001,
    "stderr": "vnstat: command not found", "host": "203.0.113.20",
    "fresh": ENTRIES, "displays": {"DEFAULT": "主账号"},
}
# cost entries reuse results list shape via overrides below
OVERRIDES = [
    {}, {"data": "q:acct:DEFAULT"}, {"data": "q:acct:B"},
    {"data": "q:region:DEFAULT:us-ashburn-1"}, {"data": "q:bad"},
    {"regions": [{"code": "ap-singapore-1", "name": "新加坡"}]},
    {"regions": []}, {"profile": "NOPE"}, {"profiles": []},
    {"entries": []}, {"entries": ENTRIES[:1]},
    {"error_stage": "value", "error_text": "查询失败"},
    {"error_stage": "remote", "error_text": "SSH 失败"},
    {"error_stage": "watchdog", "error_text": "看门狗失败"},
    {"error_stage": "inbox", "error_text": "收信失败"},
    {"error_stage": "qr", "error_text": "二维码失败"},
    {"data": "wd:toggle:0"}, {"data": "wd:toggle:1"},
    {"data": "wd:fixnet:1"}, {"data": "wd:toggle:9"},
    {"result": {"action": "disabled", "test": False}},
    {"refresh_error": True}, {"fresh": None},
    {"results": [{"label": "主账号", "total": 1.5, "currency": "SGD"},
                 {"label": "备用账号", "total": None}],
     "entries": [{"label": "主账号", "cost": 2.5, "budget": 1.0,
                  "currency": "SGD", "regions": ["新加坡"],
                  "invoices": [{"date": "2026-12-01", "number": "INV-1",
                                "amount": 2.5, "unpaid": True}]},
                 {"label": "备用账号", "error": True}]},
    {"cfg": {"enabled": False, "domains": "example.com, mail.example.com",
             "notify_enabled": False}},
    {"data": "cg:toggle"}, {"data": "cg:yes:enable"},
    {"data": "cg:interval"}, {"data": "cg:order"},
    {"data": "cg:scope"}, {"data": "cg:threshold:0"},
    {"data": "cg:threshold:9"}, {"data": "cg:check"},
    {"data": "cg:bad"}, {"check_result": {"checked": False}},
    {"check_result": {"checked": True, "count": 1,
                      "details": [{"label": "主账号", "cost": 0.5}]}},
    {"data": "mb:menu"}, {"data": "mb:new"}, {"data": "mb:new:1"},
    {"data": "mb:new:9"}, {"data": "mb:mails"}, {"data": "mb:addrs"},
    {"data": "mb:deladdr:0"}, {"data": "mb:deladdr_yes:0"},
    {"data": "mb:deladdr:9"}, {"data": "mb:toggle_notify"},
    {"data": "mb:bad"}, {"private": False}, {"configured": False},
    {"mails": []}, {"addresses": []}, {"domains": ["example.com"]},
    {"domains": []}, {"chat": 2002}, {"allowed": [2002]},
    {"tg_results": {"1": False}, "bark_results": {"1": False}},
    {"advance_error": True}, {"poll_error": True,
     "error_stage": "inbox", "error_text": "轮询失败"},
    {"item": "x@example.com"}, {"item": {"name": "x"}},
    {"text": "`code`"}, {"text": ""}, {"message": False},
    {"summary": "A1 3/4 核"}, {"summary": None}, {"multi": True},
    {"guard_key_present": False},
    {"instances": [{"id": "inst-9", "name": "丁机", "state": "RUNNING"}]},
]
for op in OPS:
    for ov in OVERRIDES:
        inp = copy.deepcopy(BASE)
        inp.update(copy.deepcopy(ov))
        add(op, inp)
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
