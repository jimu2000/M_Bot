#!/usr/bin/env python3
import json, pathlib
from batch59_pure_spec import OPS, ROUTES
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp, name=None):
    cases.append({"name": name or f"{op}-{len(cases)}", "op": op,
                  "input": inp, "expected": OPS[op](inp)})

for v in ["/srv/app/web/routes/pages.py", "/a/b/c.py", "web/routes/pages.py",
          "/pages.py", "", None, "/srv/app/web/../web/routes/pages.py",
          "/srv//app///web/routes/pages.py"]:
    add("templates_dir", {"module_file": v})
for inp in [{"templates_dir": "/srv/app/web/templates", "text": " 3.42\n",
             "error": None},
            {"templates_dir": "/srv/app/web/templates", "text": "3.42",
             "error": "OSError"},
            {"templates_dir": "/templates", "text": "", "error": None},
            {"templates_dir": None, "text": None, "error": None},
            {"templates_dir": "web/templates", "text": " v1 ", "error": False}]:
    add("read_app_version", inp)
for inp in [
        {"walk_entries": []}, {"walk_entries": None},
        {"walk_entries": [{"dir": "", "files": [
            {"name": "a.css", "content": "body{}", "error": None}]}]},
        {"walk_entries": [{"dir": "css", "files": [
            {"name": "b.css", "content": "b", "error": None},
            {"name": "a.css", "content": "a", "error": None}]}]},
        {"walk_entries": [{"dir": "js", "files": [
            {"name": "app.js", "content": [104, 105], "error": None},
            {"name": "err.js", "content": "x", "error": "OSError"}]},
         {"dir": ".", "files": [{"name": "top.txt", "content": "t",
                                  "error": None}]}]},
        {"walk_entries": [{"dir": "img/", "files": [
            {"name": "logo.png", "content": [137, 80, 78, 71],
             "error": None}]}]},
        {"walk_entries": [{"dir": "x", "files": "nope"}, "junk",
                          {"dir": "y", "files": [42]}]}]:
    add("asset_version", inp)
for inp in [{"title": "概览", "name": "overview.html"},
            {"title": "<b>x</b>", "name": "a&b.html"},
            {"title": None, "name": None}]:
    add("placeholder_html", inp)
for t, u in [("tok", "admin"), ("tok", None), (None, "admin"), ("", ""),
             (0, "admin"), ("tok", "")]:
    add("is_logged_in", {"token": t, "username": u})
    add("current_username", {"token": t, "username": u})

CFG = {"clarity_id": "fakeclarity", "matomo_url": "https://example.com/m",
       "matomo_site_id": 7, "minilytics_site_id": "fake9",
       "textverified_note": "合成备注"}
for inp in [
        {"name": "overview.html", "title": "概览", "username": "admin",
         "app_version": "3.42", "asset_version": "abc123abc123",
         "config": CFG, "context": None},
        {"name": "sub/dir/page.min.html", "title": "T", "username": None,
         "app_version": "", "asset_version": "", "config": None,
         "context": {"title": "覆盖", "extra": 1}},
        {"name": ".hidden", "title": None, "username": "u",
         "app_version": None, "asset_version": None, "config": {},
         "context": "junk"}]:
    add("render_context", inp)
for inp in [
        {"name": "overview.html", "title": "概览",
         "context": {"a": 1}, "render_error": None},
        {"name": "overview.html", "title": "概览",
         "context": {"a": 1}, "render_error": "TemplateNotFound"},
        {"name": None, "title": None, "context": None, "render_error": None}]:
    add("render_decision", inp)
for v in [True, False, None, 1, ""]:
    add("require_login", {"logged_in": v})

add("page_route", {"path": "/", "logged_in": False, "dd_enabled": False,
                   "config": CFG})
add("page_route", {"path": "/", "logged_in": True, "dd_enabled": True,
                   "config": CFG})
add("page_route", {"path": "/login", "logged_in": False, "dd_enabled": False,
                   "config": CFG})
add("page_route", {"path": "/login", "logged_in": True, "dd_enabled": False,
                   "config": None})
for path, _t, _title, _dd in ROUTES:
    add("page_route", {"path": path, "logged_in": True, "dd_enabled": True,
                       "config": CFG})
    add("page_route", {"path": path, "logged_in": False,
                       "dd_enabled": False, "config": CFG})
for path in ["/nope", "", None, "/OVERVIEW", "/overview/"]:
    add("page_route", {"path": path, "logged_in": True, "dd_enabled": False,
                       "config": CFG})
add("page_routes_table", {})
add("pages_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
