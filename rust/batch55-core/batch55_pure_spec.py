#!/usr/bin/env python3
"""batch55 pure spec: web/routes/gfw+hosts (VERSION 3.42). Synthetic only."""
import copy

HOST_FIELDS = ["name", "host", "port", "username", "auth_type", "key_path",
               "tags", "notes"]


def _d(v):
    return v if isinstance(v, dict) else {}


def _l(v):
    return v if isinstance(v, list) else []


def _s(v):
    return v.strip() if isinstance(v, str) else ""


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def notify_chat_id(i):
    if i.get("bark_chat_id"):
        return i["bark_chat_id"]
    allowed = _l(i.get("allowed_ids"))
    return allowed[0] if allowed else None


def check_summary(i):
    if not i.get("token_present") or not i.get("chat_id"):
        return {"run": False, "notify": False}
    results = _l(i.get("results"))
    if not results:
        title = "🛡️ GFW 检查"
        body = "没有可检查的实例（未设置 API Key 或未开启任何实例）。"
    else:
        title = "🛡️ GFW 检查完成"
        lines = []
        for r in results:
            r = _d(r)
            name = r.get("name") or r.get("instance_id") or "?"
            if not isinstance(name, str):
                name = str(name)
            detail = r.get("detail") or ""
            changes = r.get("changes", 0)
            ip = r.get("ip") or ""
            st = r.get("status")
            if st == "healthy":
                lines.append(f"✅ {name}：正常（{detail}）")
            elif st == "recovered":
                lines.append(f"🔁 {name}：换了 {changes} 次 IP 已恢复，现 IP {ip}")
            elif st == "exhausted":
                lines.append(f"⚠️ {name}：换了 {changes} 次仍被墙，已暂停，下个周期继续")
            elif st == "unknown":
                lines.append(f"❓ {name}：检测无结论（{detail}）")
            elif st == "error":
                lines.append(f"❌ {name}：{detail}")
            else:
                lines.append(f"⏭️ {name}：{detail}")
        body = "\n".join(lines)
    return {"run": True, "notify": {"title": title, "body": body,
                                     "group": "gfw-check",
                                     "chat_id": i.get("chat_id")}}


def gfw_status(i):
    cfg = _d(i.get("cfg"))
    return {"status": 200, "body": {
        "ok": True, "configured": bool(i.get("configured")),
        "key_masked": i.get("key_masked"),
        "enabled": cfg.get("enabled") or {},
        "last_check": cfg.get("last_check") or {},
        "interval_minutes": i.get("interval")}}


def gfw_key_route(i):
    key = _s(i.get("key"))
    if len(key) < 8 or any(c.isspace() for c in key):
        return _err(400, "API Key 格式不正确（太短或含有空白字符）。")
    return {"status": 200, "body": {"ok": True,
                                     "key_masked": i.get("masked")},
            "actions": ["set_key"]}


def gfw_instances(i):
    kind = i.get("error_kind")
    if kind == "ValueError":
        return _err(400, i.get("error_text"))
    if kind:
        return _err(502, f"<oci_error:{i.get('error_text') or ''}>")
    out = []
    for inst in _l(i.get("instances")):
        inst = _d(inst)
        if inst.get("lifecycle-state") == "RUNNING" and inst.get("public-ip"):
            out.append({k: inst.get(k) for k in
                        ("id", "display-name", "shape", "public-ip")})
    return {"status": 200, "body": {
        "ok": True, "profile": i.get("profile") or "DEFAULT",
        "region": i.get("region"), "cli_region": i.get("cli_region"),
        "instances": out}}


def gfw_toggle(i):
    body = _d(i.get("body"))
    instance_id = body.get("instance_id")
    if not instance_id:
        return _err(400, "缺少 instance_id。")
    cfg = copy.deepcopy(_d(i.get("cfg")))
    enabled = cfg.get("enabled") if isinstance(cfg.get("enabled"), dict) else {}
    enabled = dict(enabled)
    enabled[instance_id] = bool(body.get("enabled"))
    cfg["enabled"] = enabled
    call = {"instance_id": instance_id,
            "profile": body.get("profile") or None,
            "region": body.get("region") or None,
            "name": body.get("name") or None,
            "ip": body.get("ip") or None,
            "enabled": bool(body.get("enabled"))}
    return {"status": 200,
            "body": {"ok": True, "enabled": bool(enabled.get(instance_id))},
            "cfg": cfg, "call": call}


def gfw_check_now(i):
    if not i.get("configured"):
        return _err(400, "还没设置 RIPE Atlas API Key。")
    enabled = i.get("enabled")
    if isinstance(enabled, dict):
        any_on = any(enabled.values())
    elif isinstance(enabled, list):
        any_on = any(enabled)
    else:
        any_on = bool(enabled)
    if not any_on:
        return _err(400, "还没开启任何实例的监控。")
    return {"status": 200, "body": {"ok": True, "started": True},
            "actions": ["thread_daemon_start"]}


def hosts_file(i):
    data_dir = i.get("data_dir") if isinstance(i.get("data_dir"), str) else ""
    data_dir = data_dir.rstrip("/")
    return f"{data_dir}/hosts.json" if data_dir else "hosts.json"


def load_hosts(i):
    if i.get("load_error") or not isinstance(i.get("data"), list):
        return []
    return i["data"]


def _clean(data):
    data = _d(data)
    return {k: copy.deepcopy(data[k]) for k in HOST_FIELDS if k in data}


def clean_host(i):
    return _clean(i.get("data"))


def _validate(data):
    data = copy.deepcopy(_d(data))
    if not _s(data.get("name")):
        return [False, "主机名（name）不能为空"]
    if not _s(data.get("host")):
        return [False, "主机地址（host）不能为空"]
    port = data.get("port", 22)
    if not isinstance(port, int) or not 1 <= port <= 65535:
        return [False, f"端口必须在 1-65535 之间，收到 {port!r}"]
    auth_type = data.get("auth_type", "password")
    if auth_type not in ("password", "key"):
        return [False, f"auth_type 只能是 password 或 key，收到 {auth_type!r}"]
    if auth_type == "key" and not _s(data.get("key_path")):
        return [False, "auth_type=key 时必须提供 key_path（密钥文件路径）"]
    if auth_type == "password":
        data.pop("key_path", None)
    return [True, data]


def validate_host(i):
    return _validate(i.get("data"))


def _hid(h):
    return h.get("id") if isinstance(h, dict) else None


def get_host_record(i):
    for h in _l(i.get("hosts")):
        if isinstance(h, dict) and h.get("id") == i.get("host_id"):
            return h
    return None


def create_host(i):
    hosts = copy.deepcopy(_l(i.get("hosts")))
    cleaned = _clean(i.get("data"))
    cleaned.setdefault("port", 22)
    cleaned.setdefault("username", "root")
    cleaned.setdefault("auth_type", "password")
    cleaned.setdefault("tags", [])
    cleaned.setdefault("notes", "")
    ok, result = _validate(cleaned)
    if not ok:
        return [False, result, hosts, False]
    uuid_hex = i.get("uuid_hex") if isinstance(i.get("uuid_hex"), str) else ""
    host = {"id": uuid_hex[:12], "last_used": None}
    host.update(result)
    hosts.append(host)
    return [True, host, hosts, True]


def update_host(i):
    hosts = copy.deepcopy(_l(i.get("hosts")))
    cleaned = _clean(i.get("data"))
    for idx, h in enumerate(hosts):
        if isinstance(h, dict) and h.get("id") == i.get("host_id"):
            merged = {**h, **cleaned}
            ok, result = _validate(merged)
            if not ok:
                return [False, result, hosts, False]
            h.update(cleaned)
            hosts[idx] = h
            return [True, h, hosts, True]
    return [False, None, hosts, False]


def delete_host(i):
    hosts = _l(i.get("hosts"))
    kept = [h for h in hosts if _hid(h) != i.get("host_id")]
    deleted = len(kept) != len(hosts)
    return [deleted, kept, deleted]


def mark_used(i):
    hosts = copy.deepcopy(_l(i.get("hosts")))
    for h in hosts:
        if isinstance(h, dict) and h.get("id") == i.get("host_id"):
            h["last_used"] = i.get("now_iso")
            return [True, hosts, True]
    return [False, hosts, False]


def hosts_routes(i):
    kind = i.get("kind")
    if kind == "GET":
        return {"status": 200, "body": {"ok": True, "hosts": i.get("hosts")}}
    if kind == "POST":
        if i.get("error"):
            return _err(400, i["error"])
        return {"status": 201, "body": {"ok": True, "host": i.get("host")}}
    if kind == "PUT":
        if i.get("error"):
            return _err(400, i["error"])
        if i.get("host") is None:
            return _err(404, f"主机不存在：{i.get('host_id')}")
        return {"status": 200, "body": {"ok": True, "host": i.get("host")}}
    if kind == "DELETE":
        if not i.get("deleted"):
            return _err(404, f"主机不存在：{i.get('host_id')}")
        return {"status": 200,
                "body": {"ok": True, "host_id": i.get("host_id")}}
    return _err(404, "未知主机操作")


def gfw_hosts_body_defaults(i):
    return {
        "gfw_key": {"key": ""},
        "gfw_toggle": {"instance_id": "", "profile": "", "region": "",
                       "name": "", "ip": "", "enabled": False},
        "host": {"name": None, "host": None, "port": 22, "username": "root",
                 "auth_type": "password", "key_path": None, "tags": [],
                 "notes": "", "password": None},
        "host_update": {k: None for k in
                        ("name", "host", "port", "username", "auth_type",
                         "key_path", "tags", "notes", "password")},
        "required": {"host": ["name", "host"]}}


def gfw_hosts_constants(i):
    return {
        "host_fields": HOST_FIELDS,
        "auth_types": ["password", "key"],
        "gfw_group": "gfw-check",
        "gfw_min_key_len": 8,
        "routes": [
            {"method": "GET", "path": "/api/gfw/status"},
            {"method": "POST", "path": "/api/gfw/key"},
            {"method": "GET", "path": "/api/gfw/instances"},
            {"method": "POST", "path": "/api/gfw/toggle"},
            {"method": "POST", "path": "/api/gfw/check-now"},
            {"method": "GET", "path": "/api/hosts"},
            {"method": "POST", "path": "/api/hosts"},
            {"method": "PUT", "path": "/api/hosts/{host_id}"},
            {"method": "DELETE", "path": "/api/hosts/{host_id}"}]}


OPS = {name: fn for name, fn in list(globals().items())
       if callable(fn) and not name.startswith("_")}
