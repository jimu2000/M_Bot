#!/usr/bin/env python3
"""batch54 pure spec: web/routes/cloudreport+favorites+bark (VERSION 3.42).

Synthetic profile/command/fake Bark address+key only. No IO/network/time;
side effects are markers (cached/save/audit). Shadow pool.
"""
import base64

EXCLUDED = ("TERMINATING", "TERMINATED")
NOT_CONFIGURED = "还没配齐：请先设置 Bark 地址和 32 位加密 Key。"


def _num(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    return 0.0


def _text(v):
    return v.strip() if isinstance(v, str) else ""


def _merged(payload):
    body = dict(payload) if isinstance(payload, dict) else {"result": payload}
    body["ok"] = True
    return body


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def summarize_profile(i):
    instances = i.get("instances") if isinstance(i.get("instances"), list) else []
    by_state, live = {}, 0
    for inst in instances:
        state = inst.get("lifecycle-state") if isinstance(inst, dict) else None
        state = state if isinstance(state, str) and state else (
            str(state) if state else "UNKNOWN")
        by_state[state] = by_state.get(state, 0) + 1
        if state not in EXCLUDED:
            live += 1
    volumes = i.get("volumes") if isinstance(i.get("volumes"), list) else []
    total_gb = 0
    for vol in volumes:
        size = vol.get("size-in-gbs") if isinstance(vol, dict) else None
        total_gb = total_gb + (size if isinstance(size, (int, float))
                                and not isinstance(size, bool) else 0)
    a1 = i.get("a1") if isinstance(i.get("a1"), dict) else {}
    e2 = i.get("e2") if isinstance(i.get("e2"), dict) else {}
    return {
        "profile": i.get("profile"),
        "profileLabel": i.get("label"),
        "region": i.get("region"),
        "instances": {"total": live, "byState": by_state},
        "volumes": {"count": len(volumes), "totalGB": total_gb},
        "quota": {
            "a1": {k: a1.get(k) for k in
                   ("usedOcpu", "capOcpu", "usedMem", "capMem")},
            "e2": {k: e2.get(k) for k in ("count", "limit")},
        },
    }


def summarize_one(i):
    kind = i.get("error_kind")
    if kind in ("OCIError", "ValueError"):
        return {"profile": i.get("profile"), "profileLabel": i.get("label"),
                "error": "<sanitized:%s>" % (i.get("error_text"),)}
    if kind:
        return {"raise": kind}
    return i.get("group")


def build_report(i):
    profiles = i.get("profiles") if isinstance(i.get("profiles"), list) else []
    groups = i.get("groups") if isinstance(i.get("groups"), list) else []
    n = len(profiles)
    return {
        "groups": [] if n == 0 else groups,
        "generatedAtEpochSec": int(_num(i.get("now"))),
        "execution": "empty" if n == 0 else ("single" if n == 1 else "parallel"),
        "max_workers": n if n > 1 else (1 if n == 1 else 0),
    }


def report_route(i):
    entry = i.get("entry") if isinstance(i.get("entry"), dict) else None
    mono = _num(i.get("monotonic"))
    if not i.get("refresh") and entry and mono < _num(entry.get("expires")):
        return {"status": 200, "body": _merged(entry.get("payload")),
                "cached": True}
    return {"status": 200, "body": _merged(i.get("payload")),
            "cached": False, "cache_expires": mono + 60}


def favorites_file(i):
    data_dir = i.get("data_dir")
    base = data_dir.rstrip("/") if isinstance(data_dir, str) else ""
    return (base + "/term_favorites.json") if base else "term_favorites.json"


def load_favorites(i):
    data = i.get("data")
    if i.get("load_error") or not isinstance(data, dict) \
            or not isinstance(data.get("items"), list):
        return {"version": 1, "items": []}
    return {"version": 1,
            "items": [it for it in data["items"]
                      if isinstance(it, dict) and it.get("id")]}


def add_favorite(i):
    name, command = _text(i.get("name")), _text(i.get("command"))
    if not name:
        return [False, "收藏名称不能为空"]
    if not command:
        return [False, "收藏命令不能为空"]
    if len(name) > 100:
        return [False, "收藏名称不能超过 100 个字符"]
    if len(command) > 2000:
        return [False, "收藏命令不能超过 2000 个字符"]
    uuid_hex = i.get("uuid_hex") if isinstance(i.get("uuid_hex"), str) else ""
    item = {"id": uuid_hex[:12], "name": name, "command": command,
            "hostId": i.get("host_id") or ""}
    items = i.get("items") if isinstance(i.get("items"), list) else []
    return [True, item, items + [item], True]


def delete_favorite(i):
    items = i.get("items") if isinstance(i.get("items"), list) else []
    fid = i.get("favorite_id")
    kept = [it for it in items
            if not (isinstance(it, dict) and it.get("id") == fid)]
    deleted = len(kept) != len(items)
    return [deleted, kept, deleted]


def favorites_routes(i):
    kind = i.get("kind")
    if kind == "GET":
        return {"status": 200, "body": _merged(i.get("data"))}
    if kind == "POST":
        if i.get("error"):
            return _err(400, i.get("error"))
        return {"status": 201, "body": {"ok": True, "item": i.get("item")}}
    if kind == "DELETE":
        if not i.get("deleted"):
            return _err(404, "收藏不存在：%s" % (i.get("favorite_id"),))
        return {"status": 200,
                "body": {"ok": True, "id": i.get("favorite_id")}}
    return _err(404, "未知收藏操作：%s" % (kind,))


def _cfg(i):
    return dict(i["cfg"]) if isinstance(i.get("cfg"), dict) else {}


def _key_len(cfg):
    key = cfg.get("key")
    return len(key) if isinstance(key, str) else 0


def _status_body(cfg, configured, url_masked):
    return {"ok": True, "enabled": bool(cfg.get("enabled")),
            "configured": bool(configured), "url_masked": url_masked,
            "key_set": _key_len(cfg) == 32}


def _derived_status(cfg):
    configured = bool(cfg.get("url")) and _key_len(cfg) == 32
    return _status_body(cfg, configured, "<masked>" if cfg.get("url") else "")


def bark_status_payload(i):
    return _status_body(_cfg(i), i.get("configured"), i.get("url_masked"))


def bark_config_route(i):
    url, key = _text(i.get("url")), _text(i.get("key"))
    cfg = _cfg(i)
    if not url and not key:
        return {**_err(400, "请至少填写 Bark 地址或加密 Key。"), "cfg": cfg}
    if url and not (url.startswith("http://") or url.startswith("https://")):
        return {**_err(400, "地址格式不正确：请以 http:// 或 https:// 开头。"),
                "cfg": cfg}
    if url and i.get("blocked"):
        return {**_err(400, "Bark 地址被拒绝：%s" % (i.get("reason"),)),
                "cfg": cfg,
                "check": {"allow_loopback": True, "fail_closed": True}}
    if key and len(key) != 32:
        return {**_err(400, "加密 Key 必须是 32 位（你填的是 %d 位）。"
                       % len(key)), "cfg": cfg}
    if url:
        cfg["url"] = url
    if key:
        cfg["key"] = key
    if i.get("save_error"):
        return {**_err(400, i.get("save_error")), "cfg": cfg}
    return {"status": 200, "body": _derived_status(cfg), "cfg": cfg}


def bark_toggle_route(i):
    cfg = _cfg(i)
    if i.get("enabled") and not i.get("configured"):
        return {**_err(400, NOT_CONFIGURED), "cfg": cfg}
    cfg["enabled"] = bool(i.get("enabled"))
    if i.get("save_error"):
        return {**_err(400, i.get("save_error")), "cfg": cfg}
    return {"status": 200,
            "body": _status_body(cfg, i.get("configured"),
                                 "<masked>" if cfg.get("url") else ""),
            "cfg": cfg}


def bark_generate_route(i):
    cfg = _cfg(i)
    cfg["key"] = i.get("key")
    if i.get("save_error"):
        return {**_err(400, i.get("save_error")), "cfg": cfg,
                "audit": None, "qr_png": None}
    qr = i.get("qr_bytes")
    qr_png = None
    if isinstance(qr, list) and qr:
        raw = bytes((int(_num(b)) & 0xFF) for b in qr)
        qr_png = "data:image/png;base64," + base64.b64encode(raw).decode()
    body = _derived_status(cfg)
    body.update({
        "key": i.get("key"), "one_time": True,
        "notice": "Bark 加密 Key 只显示一次，请立即同步到 Bark App；"
                  "本次响应之后面板不再返回该 Key。",
        "qr_png": qr_png,
    })
    return {"status": 200, "body": body, "cfg": cfg,
            "audit": {"action": "bark_generate_key",
                      "username": i.get("user"),
                      "detail": "Bark 加密 Key 已重新生成（仅本次响应显示一次）"},
            "qr_png": qr_png}


def bark_test_route(i):
    if not i.get("configured"):
        return _err(400, NOT_CONFIGURED)
    if not i.get("ok"):
        return _err(502, "测试推送失败：%s" % (i.get("err"),))
    return {"status": 200, "body": {"ok": True, "sent": True}}


def route2_body_defaults(i):
    return {
        "favorite": {"name": None, "command": None, "hostId": None},
        "favorite_required": ["name", "command"],
        "bark_config": {"url": "", "key": ""},
        "bark_toggle": {"enabled": False},
    }


def route2_constants(i):
    return {
        "cache_seconds": 60,
        "excluded_states": ["TERMINATING", "TERMINATED"],
        "favorites_version": 1,
        "max_name": 100,
        "max_command": 2000,
        "bark_key_length": 32,
        "routes": [
            {"method": "GET", "path": "/api/cloud-report/summary"},
            {"method": "GET", "path": "/api/term-favorites"},
            {"method": "POST", "path": "/api/term-favorites"},
            {"method": "DELETE", "path": "/api/term-favorites/{favorite_id}"},
            {"method": "GET", "path": "/api/bark/status"},
            {"method": "POST", "path": "/api/bark/config"},
            {"method": "POST", "path": "/api/bark/toggle"},
            {"method": "POST", "path": "/api/bark/generate-key"},
            {"method": "POST", "path": "/api/bark/test"},
        ],
    }


OPS = {name: fn for name, fn in list(globals().items())
       if callable(fn) and not name.startswith("_")}
