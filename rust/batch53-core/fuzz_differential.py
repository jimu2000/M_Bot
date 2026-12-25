#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch53_pure_spec import OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch53-core"
random.seed(53)
B = [True, False]
PROXIES = ["http://127.0.0.1:8080", "https://proxy.example.com:8443",
           "socks5://127.0.0.1:1080", "ftp://127.0.0.1", "", "  ", None,
           " http://127.0.0.1:8080 "]


def gen(op):
    r = random.choice
    if op == "install_error":
        return {"message": r(["boom", "ssh fail", None]),
                "log_tail": r([None, "", "tail"]),
                "checks": r([None, [], ["a"], [{"ok": False}]])}
    if op in ("guard_status", "guard_install"):
        base = {"instance_id": r(["inst-1", " inst-1 ", "", "  ", None]),
                "profile": r(["DEFAULT", "", None]),
                "region": r([None, "ap-example-1"]),
                "result": r([{"installed": True}, {"ok": False}, {}, None]),
                "error": r([None, "boom", {"message": "boom",
                                           "log_tail": "t"}])}
        if op == "guard_install":
            base.update({"confirmed": r(B),
                         "preview": r([{"steps": 2}, None])})
        return base
    if op == "plans_list":
        return {"plans": r([[], [{"id": "p1"}], None])}
    if op == "plan_create":
        return {"body": r([{}, {"cron": "*/5 * * * *", "shape": "S",
                                "ocpus": 1, "memory_gb": 6},
                           {"cron": "0 * * * *", "enabled": False}, None]),
                "plan": r([{"id": "p1"}, None]),
                "error": r([None, "cron 非法"])}
    if op == "plan_delete":
        return {"plan_id": r(["p1", "p9", None]), "deleted": r(B)}
    if op == "plan_toggle":
        return {"plan_id": r(["p1", None]), "enabled": r(B),
                "plan": r([{"id": "p1"}, None])}
    if op == "proxy_file":
        return {"data_dir": r(["/srv/data", "/srv/data/", "/", "", None])}
    if op == "proxy_status":
        return {"env_proxy": r(PROXIES), "file_proxy": r(PROXIES)}
    if op == "proxy_set":
        return {"proxy": r(PROXIES), "blocked": r(B),
                "reason": r([None, "metadata"]),
                "data_dir": r(["/srv/data", None])}
    if op == "proxy_get_route":
        return {"status": r([{"proxy": PROXIES[0], "source": "env"},
                             {"proxy": None, "source": "none"}, None])}
    if op == "proxy_set_route":
        return {"proxy": r(PROXIES),
                "set_error": r([None, "bad scheme"]),
                "status": r([{"proxy": PROXIES[0], "source": "env"},
                             {"proxy": None, "source": "none"}, None])}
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
