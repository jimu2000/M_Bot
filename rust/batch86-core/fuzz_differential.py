#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch86_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch86-core"
random.seed(86)
FORM = {"shape": "VM.Standard.A1.Flex", "display_name": "甲机", "ocpus": 2,
        "memory_gb": 12, "count": 2, "root_login": True,
        "password_present": True, "region": "ap-singapore-1"}
E2 = {"shape": "VM.Standard.E2.1.Micro", "display_name": "乙机", "count": 1,
      "dd": True}
PRESETS = [FORM, E2]
IPS = [{"id": "ip1", "address": "203.0.113.10", "name": "保留甲"},
       {"id": "ip2", "address": "203.0.113.11", "assigned": True}]

def gen(op):
    r = random.choice
    return {
        "form": r([FORM, E2, {}, None, dict(FORM, editing=0),
                   dict(FORM, editing=9), dict(FORM, dd=True)]),
        "preset": r([FORM, E2, {}, None, dict(FORM, dd=True),
                     dict(FORM, target_cpu=["AMD EPYC"])]),
        "presets": r([PRESETS, [], None, {"e2": E2}]),
        "ips": r([IPS, [], None]),
        "parts": r([["bf", "resip", "0"], ["bf", "resip", "back"],
                    ["bf", "resip", "9"], [], None]),
        "data": r(["bf:confirm", "bf:save", "bf:script", "bf:key",
                   "bf:key:generate", "bf:custom:display_name", "bf:noop",
                   "bf:cancel_input", "bf:back", "bf:oneclick", "bf:pubip",
                   "bf:resip:0", "bf:toggle:x", "b:load:0", "b:load:9",
                   "b:load:x", "preset:e2", "", None, 0]),
        "query": r([{"id": "q1"}, None, {}]),
        "notice": r(["提示", "", None]), "alert": r([True, False]),
        "base": r(["甲机", "乙机", "", None]), "count": r([1, 2, 3, 0, None]),
        "existing": r([["甲机"], ["甲机-1", "甲机-2"], [], None]),
        "region": r(["ap-singapore-1", "us-ashburn-1", "", None]),
        "profile": r(["DEFAULT", "B", None]),
        "deploy": r([{"region": "ap-singapore-1", "profile": "DEFAULT"},
                     {}, None]),
        "errors": r([["缺镜像"], [], None]),
        "quota": r([{"ok": True, "reason": "额度充足"},
                    {"ok": False, "reason": "额度不足"}, {}, None]),
        "pending": r([{"kind": "boot_script"}, {"kind": "other"}, True,
                      None]),
        "document": r([{"filename": "init.sh", "size": 100},
                       {"filename": "big.sh", "size": 70000}, None]),
        "kind": r(["boot_script", "boot_sshkey", "boot_display_name",
                   "script", None]),
        "text": r(["echo hi", "", "ssh-ed25519 AAAA", None]),
        "set_result": r([{"ok": True}, {"ok": False, "error": "无效"},
                         None]),
        "keygen": r([{"public": "ssh-ed25519 AAAA",
                      "private_present": True}, {}, None]),
        "toggle": r([{"changed": True, "notice": "已切换"},
                     {"changed": False, "notice": "未变"}, None]),
        "mismatch": r([True, False]),
        "instances": r([[{"id": "inst-1", "name": "甲机",
                          "ip": "203.0.113.20", "password_present": True}],
                        [{"name": "乙机"}], [], None]),
        "successes": r([[{"id": "inst-1", "name": "甲机",
                          "ip": "203.0.113.20"}], [], None]),
        "results": r([[{"id": "inst-9", "ip": "203.0.113.21"}], [], None]),
        "password_present": r([True, False]),
        "ip": r(["203.0.113.20", None, ""]),
        "enabled": r([True, False, None]),
        "filtering": r([True, False]), "applies": r([True, False]),
        "boot_keys": r([{"guard": True}, {}, None]),
        "attempts": r([5, 1, None]), "releases": r([2, 0, None]),
        "elapsed": r([61.4, 0, None]),
        "outcome": r([{"errors": ["TG 失败"]}, {"errors": []}, None]),
        "paid": r([True, False]),
        "paid_outcome": r([{"errors": ["付费失败"]}, None]),
        "outcomes": r([{"event": "done"}, {"event": "timeout"},
                       {"event": "ipv6"}, None]),
        "save_error": r([True, False]),
        "spec": r([{"params": {"count": 2}, "notify": {"chat": 1001}},
                   {}, None]),
        "notify": r([{"chat": 1001}, {}, None]),
        "record": r([{"id": "t1", "kind": "grab", "status": "running",
                      "spec": {"params": {"count": 2}}}, {}, None]),
        "records": r([[{"id": "t1", "kind": "grab", "status": "running",
                        "spec": {"params": {"count": 2}}},
                       {"id": "t2", "kind": "grab", "status": "done",
                        "spec": {"params": {"count": 1}}}], [], None]),
        "verified": r([True, False, {"t1": False}, None]),
        "lock": r([True, False, None]),
        "migrate_error": r([True, False]),
        "action": r(["AMD EPYC", "cpu", None]),
        "task_id": r(["task-1", None]),
        "error_stage": r([None, "build", "quota", "value", "cli", "send",
                          "cancelled", "edit"]),
        "error_text": r(["出错了", "", None]),
    }

fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            if fails <= 5:
                print("FAIL", op, json.dumps(inp, ensure_ascii=False),
                      p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
