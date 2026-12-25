#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch65_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch65-core"
random.seed(65)
B = [True, False, None]
STAGE = [None, "inbox", "update_inbox", "update_value", "public_inbox",
         "public_value", "page_inbox", "get_value", "get_notfound",
         "get_inbox", "worker_inbox", "outer_inbox", "other"]
DOMAINS = ["example.com", "sub.example.org", "bad", "", None,
           ".EXAMPLE.com.", "a..com", "x.co"]
ADDRS = ["box@example.com", "bad", "", None, "a@b.co", "a b@c.com"]
CFG = {"worker_url": "https://worker.example.com",
       "domains": ["example.com"], "notify": True, "configured": True,
       "password": "fake", "admin_password": "fake2"}
PAGE = {"results": [{"id": 1}], "total": 3, "has_more": False,
        "limit": 50, "offset": 0}


def gen(op):
    r = random.choice
    body = {"worker_url": r(["https://w.example.com/", "ftp://x", "",
                             None, "http://w.example.com"]),
            "password_present": r(B),
            "domains": r([None, "a.com, b.com", ["c.com"], ""]),
            "notify": r(B), "name": r(["box", "", None]),
            "domain": r(DOMAINS)}
    return {
        "error": r(B), "config": r([CFG, {}, None]),
        "value": r([None, "a.com;b.com", ["c.com", None], "", 5]),
        "raw": r(["12", "abc", "", None, 7, "007"]),
        "domain": r(DOMAINS), "address": r(ADDRS),
        "page": r([PAGE, {}, None]), "limit": r([50, 10, 0]),
        "offset": r([0, 5]), "body": body,
        "blocked": r(B), "reason": r(["内网", None]),
        "result": r([{"ok": True, "id": 1}, {"ok": False},
                     {"ok": False, "error": "失败"}, {}, None]),
        "configured": r(B), "query": r(["box", "", None]),
        "id": r(["5", "abc", None]), "full": r(B),
        "mail": r([{"id": 7}, None]),
        "configured_domains": r([["example.com"], [], None]),
        "worker_domains": r([["b.com", "example.com"], [], None]),
        "text": r(["box@example.com", None]),
        "png": r([[137, 80], None, []]),
        "error_stage": r(STAGE), "error_text": r(["失败", None]),
    }


fails = 0
total = 0
for op in OPS:
    for _ in range(100):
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
            if fails > 5:
                sys.exit(1)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
