#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch54_pure_spec import OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch54-core"
random.seed(54)
B = [True, False]
KEY32 = "0123456789abcdef0123456789abcdef"
CFGS = [{}, {"enabled": True, "url": "https://bark.example.com",
             "key": KEY32}, {"enabled": False, "key": "abc"}, None]
STATES = ["RUNNING", "STOPPED", "TERMINATED", "TERMINATING", "", None]


def gen(op):
    r = random.choice
    if op == "summarize_profile":
        return {"profile": r(["DEFAULT", "P2", None]),
                "label": r(["主", None]), "region": r(["ap-example-1", None]),
                "instances": [{"lifecycle-state": r(STATES)}
                              for _ in range(r([0, 1, 3, 6]))],
                "volumes": [{"size-in-gbs": r([47, 50, 47.5, None, "x"])}
                            for _ in range(r([0, 2, 4]))],
                "a1": r([None, {}, {"usedOcpu": 2, "capOcpu": 4}]),
                "e2": r([None, {}, {"count": 1, "limit": 2}])}
    if op == "summarize_one":
        return {"profile": "DEFAULT", "label": r(["主", None]),
                "group": r([{"a": 1}, None, []]),
                "error_kind": r([None, "", "OCIError", "ValueError",
                                 "RuntimeError"]),
                "error_text": r([None, "boom"])}
    if op == "build_report":
        n = r([0, 1, 2, 4])
        return {"profiles": ["P%d" % k for k in range(n)],
                "groups": [{"g": k} for k in range(n)],
                "now": r([0, 1000.9, -3.2, None])}
    if op == "report_route":
        return {"refresh": r(B),
                "entry": r([None, {}, {"expires": 100,
                                        "payload": {"groups": []}}]),
                "monotonic": r([0, 50, 100, 200.5]),
                "payload": r([{"groups": [1]}, None, {"ok": False}])}
    if op == "favorites_file":
        return {"data_dir": r(["/srv/data", "/srv/data/", "", None])}
    if op == "load_favorites":
        return {"data": r([None, [], {}, {"items": []},
                           {"items": [{"id": "a"}, {"id": ""}, "x"]},
                           {"items": {}}]),
                "load_error": r([None, "OSError", "ValueError"])}
    if op == "add_favorite":
        return {"name": r(["日志", "", "  ", "x" * 100, "x" * 101]),
                "command": r(["ls", "", "y" * 2000, "y" * 2001]),
                "host_id": r([None, "", "host-1"]),
                "uuid_hex": r(["abcdef0123456789", "short", None]),
                "items": r([[], [{"id": "old"}], None])}
    if op == "delete_favorite":
        return {"items": r([[], [{"id": "a"}, {"id": "b"}, {"id": "a"}],
                            None]),
                "favorite_id": r(["a", "b", "z", None])}
    if op == "favorites_routes":
        return {"kind": r(["GET", "POST", "DELETE", "PUT"]),
                "data": r([{"version": 1, "items": []}, None]),
                "item": r([{"id": "a"}, None]),
                "error": r([None, "收藏名称不能为空"]),
                "favorite_id": r(["a", None]), "deleted": r(B)}
    if op == "bark_status_payload":
        return {"cfg": r(CFGS), "configured": r(B),
                "url_masked": r(["", "https://bark.example.com/***", None])}
    if op == "bark_config_route":
        return {"url": r(["", "https://bark.example.com", "ftp://x",
                          " http://127.0.0.1:8080 "]),
                "key": r(["", "abc", KEY32, "x" * 33]),
                "blocked": r(B), "reason": r([None, "metadata"]),
                "cfg": r(CFGS), "save_error": r([None, "disk full"])}
    if op == "bark_toggle_route":
        return {"enabled": r(B), "cfg": r(CFGS), "configured": r(B),
                "save_error": r([None, "read only"])}
    if op == "bark_generate_route":
        return {"cfg": r(CFGS), "key": KEY32,
                "save_error": r([None, "disk full"]),
                "qr_bytes": r([None, [], [137, 80, 78, 71],
                               [random.randrange(256) for _ in range(17)]]),
                "user": r(["admin", None])}
    if op == "bark_test_route":
        return {"configured": r(B), "ok": r(B), "err": r([None, "timeout"])}
    return {}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = OPS[op](inp)
        p = subprocess.run(
            [str(BIN)],
            input=json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("ok") is not True \
                or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
