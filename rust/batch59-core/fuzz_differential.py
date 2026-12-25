#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch59_pure_spec import OPS, ROUTES
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch59-core"
random.seed(59)
B = [True, False, None]
PATHS = ["/", "/login", "/nope", "", None] + [p for p, *_ in ROUTES]
CFG = {"clarity_id": "fake", "matomo_url": "https://example.com",
       "matomo_site_id": 3, "minilytics_site_id": None,
       "textverified_note": "n"}


def gen(op):
    r = random.choice
    if op == "templates_dir":
        return {"module_file": r(["/a/b/c.py", "x/y.py", "/p.py", "", None,
                                  "/a/../b/c.py"])}
    if op == "read_app_version":
        return {"templates_dir": r(["/a/web/templates", "/templates", None]),
                "text": r([" 3.42 ", "", None, "v9"]),
                "error": r([None, "OSError", False])}
    if op == "asset_version":
        files = [{"name": r(["a.css", "b.js", "c.txt"]),
                  "content": r(["x", "hello", [1, 2, 255], None, ""]),
                  "error": r([None, "OSError"])}
                 for _ in range(r([0, 1, 3]))]
        return {"walk_entries": [{"dir": r(["", ".", "css", "js/"]),
                                  "files": files}]}
    if op == "placeholder_html":
        return {"title": r(["概览", "<x>", None, ""]),
                "name": r(["a.html", None, "b&c.html"])}
    if op in ("is_logged_in", "current_username"):
        return {"token": r(["tok", "", None, 0]),
                "username": r(["admin", "", None])}
    if op == "render_context":
        return {"name": r(["overview.html", "a/b.min.html", ".hidden", None]),
                "title": r(["概览", None]), "username": r(["admin", None]),
                "app_version": "3.42", "asset_version": "abc",
                "config": r([CFG, None, {}]),
                "context": r([None, {"extra": 1}, {"title": "覆"}])}
    if op == "render_decision":
        return {"name": r(["a.html", None]), "title": r(["T", None]),
                "context": r([None, {"a": 1}]),
                "render_error": r([None, "Boom", False])}
    if op == "require_login":
        return {"logged_in": r(B + [1, ""])}
    if op == "page_route":
        return {"path": r(PATHS), "logged_in": r(B),
                "dd_enabled": r(B), "config": r([CFG, None])}
    return {}


fails = total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        expected = OPS[op](inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
