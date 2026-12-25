#!/usr/bin/env python3
"""Generate fixtures.json from batch54_pure_spec (synthetic values only)."""
import json
import pathlib

import batch54_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, case_name, **inp):
    CASES.append({"op": op, "name": case_name, "input": inp,
                  "expected": spec.OPS[op](inp)})


KEY32 = "0123456789abcdef0123456789abcdef"
BARK = "https://bark.example.com"
CFG = {"enabled": True, "url": BARK, "key": KEY32}

# summarize_profile
SP = dict(profile="DEFAULT", label="主账号", region="ap-example-1",
          instances=[{"lifecycle-state": "RUNNING"},
                     {"lifecycle-state": "RUNNING"},
                     {"lifecycle-state": "STOPPED"},
                     {"lifecycle-state": "TERMINATED"},
                     {"lifecycle-state": "TERMINATING"}, {}],
          volumes=[{"size-in-gbs": 50}, {"size-in-gbs": 47}, {}],
          a1={"usedOcpu": 3, "capOcpu": 4, "usedMem": 18, "capMem": 24},
          e2={"count": 1, "limit": 2})
add("summarize_profile", "full", **SP)
add("summarize_profile", "empty", profile="P2", label=None, region=None,
    instances=[], volumes=[], a1=None, e2=None)
add("summarize_profile", "float-vol", **{**SP, "volumes": [
    {"size-in-gbs": 47.5}, {"size-in-gbs": "x"}, {"size-in-gbs": True}]})
add("summarize_profile", "none-lists", **{**SP, "instances": None,
    "volumes": None})
add("summarize_profile", "partial-quota", **{**SP, "a1": {"usedOcpu": 1},
    "e2": {}})
add("summarize_profile", "order", **{**SP, "instances": [
    {"lifecycle-state": "STOPPED"}, {"lifecycle-state": "RUNNING"},
    {"lifecycle-state": "STOPPED"}]})

# summarize_one
add("summarize_one", "ok", profile="DEFAULT", label="主", group={"a": 1},
    error_kind=None, error_text=None)
add("summarize_one", "oci", profile="DEFAULT", label="主", group=None,
    error_kind="OCIError", error_text="boom")
add("summarize_one", "value", profile="P2", label=None, group=None,
    error_kind="ValueError", error_text="bad")
add("summarize_one", "other", profile="P2", label=None, group=None,
    error_kind="RuntimeError", error_text="x")
add("summarize_one", "empty-kind", profile="P2", label=None, group=[1],
    error_kind="", error_text=None)

# build_report
add("build_report", "zero", profiles=[], groups=[{"a": 1}], now=1000.9)
add("build_report", "one", profiles=["DEFAULT"], groups=[{"a": 1}], now=1000)
add("build_report", "many", profiles=["A", "B", "C"],
    groups=[{"a": 1}, {"b": 2}, {"c": 3}], now=2000.5)
add("build_report", "none", profiles=None, groups=None, now=None)
add("build_report", "neg-now", profiles=["A"], groups=[], now=-1.5)

# report_route
add("report_route", "cache-hit", refresh=False,
    entry={"expires": 100, "payload": {"groups": []}}, monotonic=50,
    payload={"groups": [1]})
add("report_route", "cache-expired", refresh=False,
    entry={"expires": 100, "payload": {"groups": []}}, monotonic=100,
    payload={"groups": [1]})
add("report_route", "refresh", refresh=True,
    entry={"expires": 100, "payload": {"groups": []}}, monotonic=50,
    payload={"groups": [1]})
add("report_route", "no-entry", refresh=False, entry=None, monotonic=50,
    payload={"groups": []})
add("report_route", "empty-entry", refresh=False, entry={}, monotonic=50,
    payload=None)

# favorites_file / load_favorites
add("favorites_file", "dir", data_dir="/srv/data")
add("favorites_file", "slash", data_dir="/srv/data/")
add("favorites_file", "empty", data_dir="")
add("favorites_file", "none", data_dir=None)
add("load_favorites", "ok", data={"version": 9, "items": [
    {"id": "a", "name": "x"}, {"id": ""}, {"name": "y"}, "junk"]},
    load_error=None)
add("load_favorites", "error", data={"items": [{"id": "a"}]},
    load_error="OSError")
add("load_favorites", "not-dict", data=[1], load_error=None)
add("load_favorites", "items-not-list", data={"items": {}}, load_error=None)
add("load_favorites", "empty", data={"items": []}, load_error=None)

# add_favorite
AF = dict(name="日志", command="tail -f /var/log/app.log", host_id="host-1",
          uuid_hex="abcdef0123456789", items=[])
add("add_favorite", "ok", **AF)
add("add_favorite", "strip", **{**AF, "name": "  日志  ",
    "command": "  ls  ", "host_id": None,
    "items": [{"id": "old"}]})
add("add_favorite", "no-name", **{**AF, "name": "  "})
add("add_favorite", "no-command", **{**AF, "command": ""})
add("add_favorite", "both-empty", **{**AF, "name": "", "command": ""})
add("add_favorite", "name-long", **{**AF, "name": "x" * 101})
add("add_favorite", "name-max", **{**AF, "name": "x" * 100})
add("add_favorite", "command-long", **{**AF, "command": "y" * 2001})
add("add_favorite", "command-max", **{**AF, "command": "y" * 2000})
add("add_favorite", "none-items", **{**AF, "items": None, "uuid_hex": None})

# delete_favorite
ITEMS = [{"id": "a"}, {"id": "b"}, {"id": "a"}, "junk"]
add("delete_favorite", "dup", items=ITEMS, favorite_id="a")
add("delete_favorite", "one", items=ITEMS, favorite_id="b")
add("delete_favorite", "missing", items=ITEMS, favorite_id="z")
add("delete_favorite", "empty", items=[], favorite_id="a")
add("delete_favorite", "none-items", items=None, favorite_id="a")

# favorites_routes
add("favorites_routes", "get", kind="GET",
    data={"version": 1, "items": []}, item=None, error=None,
    favorite_id=None, deleted=False)
add("favorites_routes", "post-ok", kind="POST", data=None,
    item={"id": "a"}, error=None, favorite_id=None, deleted=False)
add("favorites_routes", "post-err", kind="POST", data=None, item=None,
    error="收藏名称不能为空", favorite_id=None, deleted=False)
add("favorites_routes", "delete-ok", kind="DELETE", data=None, item=None,
    error=None, favorite_id="a", deleted=True)
add("favorites_routes", "delete-404", kind="DELETE", data=None, item=None,
    error=None, favorite_id="a", deleted=False)
add("favorites_routes", "unknown", kind="PUT", data=None, item=None,
    error=None, favorite_id=None, deleted=False)

# bark_status_payload
add("bark_status_payload", "full", cfg=CFG, configured=True,
    url_masked="https://bark.example.com/***")
add("bark_status_payload", "empty", cfg={}, configured=False, url_masked="")
add("bark_status_payload", "short-key", cfg={"enabled": False, "key": "abc"},
    configured=False, url_masked=None)
add("bark_status_payload", "none-cfg", cfg=None, configured=None,
    url_masked=None)

# bark_config_route
BC = dict(url="", key="", blocked=False, reason=None, cfg=dict(CFG),
          save_error=None)
add("bark_config_route", "both-empty", **BC)
add("bark_config_route", "bad-scheme", **{**BC, "url": "ftp://x.example.com"})
add("bark_config_route", "blocked", **{**BC, "url": BARK, "blocked": True,
    "reason": "metadata"})
add("bark_config_route", "key-short", **{**BC, "key": "abc"})
add("bark_config_route", "key-long", **{**BC, "key": "x" * 33})
add("bark_config_route", "url-only", **{**BC, "url": " https://new.example.com ",
    "cfg": {"enabled": False, "key": KEY32}})
add("bark_config_route", "key-only", **{**BC, "key": KEY32, "cfg": {}})
add("bark_config_route", "both", **{**BC, "url": BARK, "key": KEY32,
    "cfg": {"enabled": True}})
add("bark_config_route", "save-error", **{**BC, "url": BARK,
    "save_error": "disk full"})
add("bark_config_route", "order-scheme-first",
    **{**BC, "url": "ftp://x", "key": "abc"})

# bark_toggle_route
add("bark_toggle_route", "on-unconfigured", enabled=True, cfg={},
    configured=False, save_error=None)
add("bark_toggle_route", "on", enabled=True, cfg=dict(CFG),
    configured=True, save_error=None)
add("bark_toggle_route", "off", enabled=False, cfg=dict(CFG),
    configured=True, save_error=None)
add("bark_toggle_route", "off-unconfigured", enabled=False, cfg={},
    configured=False, save_error=None)
add("bark_toggle_route", "save-error", enabled=True, cfg=dict(CFG),
    configured=True, save_error="read only")

# bark_generate_route
add("bark_generate_route", "ok-qr", cfg=dict(CFG), key=KEY32,
    save_error=None, qr_bytes=[137, 80, 78, 71, 13, 10], user="admin")
add("bark_generate_route", "no-qr", cfg={"url": BARK}, key=KEY32,
    save_error=None, qr_bytes=None, user="admin")
add("bark_generate_route", "empty-qr", cfg={}, key=KEY32, save_error=None,
    qr_bytes=[], user=None)
add("bark_generate_route", "save-error", cfg=dict(CFG), key=KEY32,
    save_error="disk full", qr_bytes=[1, 2], user="admin")
add("bark_generate_route", "qr-pad1", cfg={}, key=KEY32, save_error=None,
    qr_bytes=[255], user="admin")
add("bark_generate_route", "qr-pad2", cfg={}, key=KEY32, save_error=None,
    qr_bytes=[255, 254], user="admin")

# bark_test_route
add("bark_test_route", "unconfigured", configured=False, ok=True, err=None)
add("bark_test_route", "fail", configured=True, ok=False, err="timeout")
add("bark_test_route", "ok", configured=True, ok=True, err=None)

add("route2_body_defaults", "defaults")
add("route2_constants", "constants")

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "fixtures")
