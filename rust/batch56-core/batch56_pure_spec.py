#!/usr/bin/env python3
"""batch56 pure spec: web/routes/objectstorage+batch (VERSION 3.42).

Synthetic profile/bucket/command/host only. Side effects (cache clear,
tmp delete, thread, audit, stop_event) are markers, never performed.
"""
import copy

UPLOAD_LIMIT = 104857600
CHUNK = 1048576
OUTPUT_LIMIT = 20000


def _num(v, default=0):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    return default


def _int(v, default=0):
    return int(_num(v, default))


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _route_error(kind, text):
    """ValueError -> 400 verbatim; OCIError/other -> 502 oci marker."""
    if not kind:
        return None
    if kind == "ValueError":
        return _err(400, text)
    return _err(502, "<oci_error:%s>" % (text if text is not None else ""))


def clear_bucket_cache(i):
    cache = i.get("cache") if isinstance(i.get("cache"), list) else []
    profile = i.get("profile")
    if profile is None:
        return []
    return [k for k in cache
            if not (isinstance(k, list) and k and k[0] == profile)]


def stream_upload(i):
    limit = i.get("limit")
    limit = UPLOAD_LIMIT if limit is None else _int(limit, UPLOAD_LIMIT)
    chunk_size = i.get("chunk_size")
    chunk_size = CHUNK if chunk_size is None else _int(chunk_size, CHUNK)
    error_at = i.get("error_at")
    chunks = i.get("chunks") if isinstance(i.get("chunks"), list) else []
    total = 0
    for idx, chunk in enumerate(chunks):
        if error_at is not None and idx == error_at:
            return {"error": "<stream_error>", "delete_tmp": True,
                    "raise": True, "total": total}
        if isinstance(chunk, str):
            size = len(chunk.encode("utf-8"))
        elif isinstance(chunk, list):
            size = len(chunk)
        elif isinstance(chunk, (int, float)) and not isinstance(chunk, bool):
            size = int(chunk)
        else:
            size = 0
        if size == 0:
            break
        total += size
        if total > limit:
            return {"error": "上传文件超过 %dMB 上限" % (limit // 1048576),
                    "delete_tmp": True, "raise": True, "total": total}
    return {"tmp": "<tmp>", "total": total, "chunk_size": chunk_size,
            "delete_tmp": False}


def buckets_route(i):
    profile_name = i.get("profile") or i.get("default_profile")
    key = [profile_name, i.get("cli_region")]
    entry = i.get("entry") if isinstance(i.get("entry"), dict) else None
    monotonic = _num(i.get("monotonic"))
    if not i.get("refresh") and entry and monotonic < _num(entry.get("expires")):
        return {"status": 200,
                "body": {"ok": True, "profile": profile_name,
                         "buckets": entry.get("buckets")},
                "cached": True, "cache_key": key}
    e = _route_error(i.get("error_kind"), i.get("error_text"))
    if e:
        e["cached"] = False
        e["cache_key"] = key
        return e
    return {"status": 200,
            "body": {"ok": True, "profile": profile_name,
                     "buckets": i.get("buckets")},
            "cached": False, "cache_key": key,
            "cache_expires": monotonic + 30}


def bucket_create_route(i):
    e = _route_error(i.get("error_kind"), i.get("error_text"))
    if e:
        e["clear_cache"] = None
        return e
    return {"status": 201, "body": {"ok": True, "bucket": i.get("bucket")},
            "clear_cache": i.get("profile") or i.get("default_profile"),
            "call": {"name": i.get("name"),
                     "profile": i.get("profile") or i.get("default_profile")}}


def bucket_delete_route(i):
    e = _route_error(i.get("error_kind"), i.get("error_text"))
    if e:
        e["clear_cache"] = None
        return e
    return {"status": 200,
            "body": {"ok": True, "bucket_name": i.get("bucket_name"),
                     "empty": i.get("empty")},
            "clear_cache": i.get("profile") or i.get("default_profile")}


def objects_route(i):
    e = _route_error(i.get("error_kind"), i.get("error_text"))
    if e:
        return e
    return {"status": 200,
            "body": {"ok": True, "bucket_name": i.get("bucket_name"),
                     "objects": i.get("objects")}}


def upload_route(i):
    delete_tmp = bool(i.get("tmp_exists"))
    object_name = i.get("name") or i.get("filename")
    if not object_name:
        r = _err(400, "对象名不能为空（请上传带文件名的文件，或显式传 name 参数）")
        r["delete_tmp"] = delete_tmp
        return r
    kind, text = i.get("error_kind"), i.get("error_text")
    if kind == "ValueError":
        status = 413 if (isinstance(text, str) and "超过" in text
                         and "MB 上限" in text) else 400
        r = _err(status, text)
        r["delete_tmp"] = delete_tmp
        return r
    e = _route_error(kind, text)
    if e:
        e["delete_tmp"] = delete_tmp
        return e
    return {"status": 201,
            "body": {"ok": True, "bucket_name": i.get("bucket_name"),
                     "object_name": object_name, "object": i.get("result")},
            "content_type": i.get("content_type") or None,
            "delete_tmp": delete_tmp}


def object_delete_route(i):
    e = _route_error(i.get("error_kind"), i.get("error_text"))
    if e:
        return e
    return {"status": 200,
            "body": {"ok": True, "bucket_name": i.get("bucket_name"),
                     "object_name": i.get("object_name")}}


def truncate_output(i):
    text = i.get("text")
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    limit = i.get("limit")
    limit = OUTPUT_LIMIT if limit is None else _int(limit, OUTPUT_LIMIT)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…（输出过长，已截断）"


def batch_create(i):
    host_ids = i.get("host_ids") if isinstance(i.get("host_ids"), list) else []
    uuid_hex = i.get("uuid_hex") if isinstance(i.get("uuid_hex"), str) else ""
    return {"id": uuid_hex[:12], "command": i.get("command"),
            "host_ids": list(host_ids), "status": "running",
            "cancel_requested": False, "results": {},
            "created_at": i.get("now"), "stop_event": "<stop_event>"}


def _find_batch(batches, batch_id):
    if isinstance(batches, list):
        for b in batches:
            if isinstance(b, dict) and b.get("id") == batch_id:
                return b
    return None


def _cancel_copy(batch):
    b = copy.deepcopy(batch)
    if b.get("status") == "running":
        b["cancel_requested"] = True
        b["stop_event"] = "<stop_event:set>"
    return b


def batch_get_cancel(i):
    batch = _find_batch(i.get("batches"), i.get("batch_id"))
    if batch is None:
        return None
    if i.get("action") == "cancel":
        return _cancel_copy(batch)
    return copy.deepcopy(batch)


def batch_public_view(i):
    b = i.get("batch") if isinstance(i.get("batch"), dict) else {}
    return {"id": b.get("id"), "command": b.get("command"),
            "host_ids": b.get("host_ids") or [],
            "status": b.get("status"),
            "cancel_requested": bool(b.get("cancel_requested")),
            "results": b.get("results") or {},
            "created_at": b.get("created_at")}


def _cancelled_entry():
    return {"hostName": None, "status": "cancelled", "exit_code": None,
            "stdout": "", "stderr": "", "error": "批量任务已取消"}


def run_batch(i):
    batch = copy.deepcopy(i.get("batch")) if isinstance(i.get("batch"), dict) else {}
    hosts = i.get("hosts") if isinstance(i.get("hosts"), dict) else {}
    outcomes = i.get("outcomes") if isinstance(i.get("outcomes"), dict) else {}
    host_ids = batch.get("host_ids") if isinstance(batch.get("host_ids"), list) else []
    results = batch.get("results") if isinstance(batch.get("results"), dict) else {}
    stop_at = i.get("stop_at")
    stopped = bool(batch.get("cancel_requested"))
    trace = []
    for idx, hid in enumerate(host_ids):
        if stopped or (stop_at is not None and idx == stop_at):
            stopped = True
            for h in host_ids:
                if h not in results:
                    results[h] = _cancelled_entry()
            break
        trace.append(hid)
        if hid not in hosts:
            results[hid] = {"hostName": None, "status": "failed",
                            "exit_code": None, "stdout": "", "stderr": "",
                            "error": "主机不存在（可能已被删除）"}
            continue
        host = hosts[hid]
        name = host.get("name") if isinstance(host, dict) else host
        outcome = outcomes.get(hid) if isinstance(outcomes.get(hid), dict) else {}
        if outcome.get("kind") in ("error", "RemoteCommandError"):
            err = outcome.get("error")
            results[hid] = {"hostName": name, "status": "failed",
                            "exit_code": None, "stdout": "", "stderr": "",
                            "error": "<sanitized:%s>" % (err if err is not None else "")}
        else:
            results[hid] = {
                "hostName": name, "status": "done",
                "exit_code": outcome.get("exit"),
                "stdout": truncate_output({"text": outcome.get("stdout")}),
                "stderr": truncate_output({"text": outcome.get("stderr")}),
                "error": None}
    batch["results"] = results
    batch["status"] = "cancelled" if stopped else "done"
    if stopped:
        batch["cancel_requested"] = True
    return {"batch": batch, "trace": trace}


def _py_repr(v):
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return repr(v)


def batch_exec_route(i):
    if not i.get("available"):
        return _err(503, "批量命令不可用：tgbot 模块未就绪")
    if not i.get("confirm"):
        return _err(400, "批量命令需要确认：请求体须含 confirm=true")
    host_ids = i.get("host_ids") if isinstance(i.get("host_ids"), list) else []
    if not host_ids:
        return _err(400, "请至少选一台主机")
    if len(host_ids) > 20:
        return _err(400, "一次最多选 20 台主机，收到 %d 台" % len(host_ids))
    command = i.get("command") if isinstance(i.get("command"), str) else ""
    if not command.strip():
        return _err(400, "命令不能为空")
    if i.get("blocked"):
        return _err(400, "危险命令，已拒绝执行：%s" % i.get("blocked"))
    missing = i.get("missing") if isinstance(i.get("missing"), list) else []
    if missing:
        return _err(404, "主机不存在：%s" % ", ".join(str(m) for m in missing))
    return {"status": 202,
            "body": {"ok": True, "batchId": i.get("batch_id"),
                     "status": "running", "hosts": len(host_ids)},
            "audit": {"action": "batch_exec", "username": i.get("username"),
                      "detail": "hosts=%d command=%s"
                                % (len(host_ids), _py_repr(command[:200]))},
            "thread": {"daemon": True}}


def batch_get_route(i):
    batch = i.get("batch")
    if not isinstance(batch, dict):
        return _err(404, "批量任务不存在：%s" % i.get("batch_id"))
    return {"status": 200,
            "body": {"ok": True,
                     "batch": batch_public_view({"batch": batch})}}


def batch_cancel_route(i):
    batch = i.get("batch")
    batch_id = i.get("batch_id")
    if batch_id is None and isinstance(batch, dict):
        batch_id = batch.get("id")
    if not isinstance(batch, dict):
        r = _err(404, "批量任务不存在：%s" % batch_id)
        r["audit"] = None
        return r
    updated = _cancel_copy(batch)
    return {"status": 200,
            "body": {"ok": True,
                     "batch": batch_public_view({"batch": updated})},
            "audit": {"action": "batch_cancel", "username": i.get("username"),
                      "detail": "batch_id=%s" % batch_id}}


def batch_import_fallback(i):
    if i.get("import_ok"):
        return {"timeout": "<timeout>", "remote_error": "RemoteCommandError",
                "pattern": "<pattern>", "run": "<run>"}
    return {"timeout": 30, "remote_error": "Exception",
            "pattern": None, "run": None}


def object_batch_body_defaults(i):
    return {"create_bucket": {"name": None, "required": ["name"]},
            "batch_exec": {"host_ids": [], "command": "", "confirm": False}}


def object_batch_constants(i):
    return {"bucket_cache_ttl": 30, "upload_limit": UPLOAD_LIMIT,
            "upload_chunk_size": CHUNK, "batch_max_hosts": 20,
            "batch_output_limit": OUTPUT_LIMIT,
            "routes": [
                {"method": "GET", "path": "/api/objectstorage/buckets"},
                {"method": "POST", "path": "/api/objectstorage/buckets"},
                {"method": "DELETE",
                 "path": "/api/objectstorage/buckets/{bucket_name}"},
                {"method": "GET",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects"},
                {"method": "POST",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects"},
                {"method": "DELETE",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects/{object_name:path}"},
                {"method": "POST", "path": "/api/batch/exec"},
                {"method": "GET", "path": "/api/batch/{batch_id}"},
                {"method": "POST", "path": "/api/batch/{batch_id}/cancel"},
            ]}


OPS = {
    "clear_bucket_cache": clear_bucket_cache,
    "stream_upload": stream_upload,
    "buckets_route": buckets_route,
    "bucket_create_route": bucket_create_route,
    "bucket_delete_route": bucket_delete_route,
    "objects_route": objects_route,
    "upload_route": upload_route,
    "object_delete_route": object_delete_route,
    "truncate_output": truncate_output,
    "batch_create": batch_create,
    "batch_get_cancel": batch_get_cancel,
    "batch_public_view": batch_public_view,
    "run_batch": run_batch,
    "batch_exec_route": batch_exec_route,
    "batch_get_route": batch_get_route,
    "batch_cancel_route": batch_cancel_route,
    "batch_import_fallback": batch_import_fallback,
    "object_batch_body_defaults": object_batch_body_defaults,
    "object_batch_constants": object_batch_constants,
}
