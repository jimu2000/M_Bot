#!/usr/bin/env python3
import copy, json, pathlib
from batch86_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](copy.deepcopy(inp))})

FORM = {"shape": "VM.Standard.A1.Flex", "display_name": "甲机", "ocpus": 2,
        "memory_gb": 12, "count": 2, "root_login": True,
        "password_present": True, "region": "ap-singapore-1",
        "profile": "DEFAULT"}
E2 = {"shape": "VM.Standard.E2.1.Micro", "display_name": "乙机", "ocpus": 1,
      "memory_gb": 1, "count": 1}
PRESETS = [dict(FORM), dict(E2)]
IPS = [{"id": "ip1", "address": "203.0.113.10", "name": "保留甲"},
       {"id": "ip2", "address": "203.0.113.11", "assigned": True},
       {"id": "ip3", "ip": "203.0.113.12"}]
BASE = {"form": FORM, "preset": FORM, "presets": PRESETS, "ips": IPS,
        "data": "b:load:0", "query": {"id": "q1"}, "notice": "提示",
        "base": "甲机", "count": 2, "existing": ["甲机", "甲机-1"],
        "region": "ap-singapore-1", "profile": "DEFAULT",
        "quota": {"ok": True, "reason": "额度充足"},
        "pending": {"kind": "boot_script"},
        "document": {"filename": "init.sh", "size": 100},
        "kind": "boot_script", "text": "echo hi",
        "instances": [{"id": "inst-1", "name": "甲机", "ip": "203.0.113.20",
                       "password_present": True}],
        "successes": [{"id": "inst-1", "name": "甲机", "ip": "203.0.113.20"}],
        "password_present": True, "ip": "203.0.113.20",
        "spec": {"params": {"count": 2}, "notify": {"chat": 1001}},
        "record": {"id": "t1", "kind": "grab", "status": "running",
                   "spec": {"params": {"count": 2}}},
        "records": [{"id": "t1", "kind": "grab", "status": "running",
                     "spec": {"params": {"count": 2}}},
                    {"id": "t2", "kind": "grab", "status": "done",
                     "spec": {"params": {"count": 1}}},
                    {"id": "t3", "kind": "dd", "status": "running",
                     "spec": {"params": {"count": 1}}}],
        "verified": True, "lock": True, "task_id": "task-1"}

OVERRIDES = [
    {}, {"form": E2, "preset": E2}, {"form": {}, "preset": {}},
    {"form": None, "preset": None, "pending": None},
    {"errors": ["缺镜像", "缺子网"]},
    {"error_stage": "build", "error_text": "镜像无效"},
    {"error_stage": "quota", "error_text": "额度不足"},
    {"error_stage": "value", "error_text": "参数错误"},
    {"error_stage": "cli", "error_text": "客户端失败"},
    {"error_stage": "send", "error_text": "发送失败", "save_error": True},
    {"error_stage": "cancelled"},
    {"data": "bf:confirm"}, {"data": "bf:save"}, {"data": "bf:script"},
    {"data": "bf:key:generate", "keygen": {"public": "ssh-ed25519 AAAA",
                                           "private_present": True}},
    {"data": "bf:custom:display_name"}, {"data": "bf:noop"},
    {"data": "bf:cancel_input"}, {"data": "b:load:9"}, {"data": "b:load:x"},
    {"data": "preset:e2"}, {"presets": [], "data": "b:load:0"},
    {"ips": [], "parts": ["bf", "resip", "back"]},
    {"parts": ["bf", "resip", "0"]}, {"parts": ["bf", "resip", "9"]},
    {"kind": "boot_sshkey", "text": "ssh-ed25519 AAAA",
     "set_result": {"ok": False, "error": "公钥无效"}},
    {"kind": "boot_display_name", "text": "新名"},
    {"text": "", "kind": "boot_script"},
    {"document": {"filename": "big.sh", "size": 70000}},
    {"pending": {"kind": "other"}},
    {"mismatch": True, "error_text": "区域不匹配"},
    {"form": dict(FORM, editing=0)}, {"form": dict(FORM, editing=9)},
    {"count": 1, "existing": []}, {"count": 3, "existing": ["甲机-2"]},
    {"filtering": True, "applies": False},
    {"filtering": True, "applies": True, "boot_keys": {}},
    {"preset": dict(FORM, dd=True), "outcomes": {"event": "done"}},
    {"preset": dict(FORM, dd=True), "enabled": False},
    {"preset": dict(FORM, dd=True), "password_present": False,
     "form": dict(FORM, password_present=False)},
    {"outcome": {"errors": ["TG 失败", "Bark 失败"]}, "paid": True,
     "paid_outcome": {"errors": ["付费提醒失败"]}},
    {"ip": None, "successes": []},
    {"verified": False}, {"lock": False},
    {"successes": [], "attempts": 5, "releases": 2, "elapsed": 61.4},
    {"action": "AMD EPYC", "preset": dict(FORM, target_cpu=["AMD EPYC"])},
    {"toggle": {"changed": True, "notice": "已切换"}, "data": "bf:toggle:x"},
]

for op in OPS:
    for ov in OVERRIDES[:14]:
        inp = copy.deepcopy(BASE)
        inp.update(copy.deepcopy(ov))
        add(op, inp)
    # extra targeted variants rotate through the rest
    for ov in OVERRIDES[14:]:
        inp = copy.deepcopy(BASE)
        inp.update(copy.deepcopy(ov))
        add(op, inp)

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
