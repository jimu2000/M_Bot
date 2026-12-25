#!/usr/bin/env python3
"""Batch72 pure spec: web/routes/boot_backups (VERSION 3.42).
Synthetic profile/backup only. Side effects are markers (call/clear/cache).
"""

TTL = 30
AD_PLACEHOLDER = "xxxx:AP-SINGAPORE-1-AD-1"
SUBNET_PLACEHOLDER = "ocid1.subnet.oc1..xxxxxxxx"
KEYS_PLACEHOLDER = "/path/to/keys.pub"
A1_SHAPE = "VM.Standard.A1.Flex"


def truthy(v):
    return bool(v)


def s(v):
    return v if isinstance(v, str) else ""


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, str):
        return v
    return str(v)


def num(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    return 0


def err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def err_route(stage, text):
    if stage and (stage == "oci" or stage.endswith("_oci")):
        return err(502, "<oci_error:%s>" % (text or ""))
    return err(400, text or "")


def entries(cache):
    return [dict(e) for e in lst(cache) if isinstance(e, dict)]


def key_of(e):
    k = e.get("key")
    return k if isinstance(k, list) else []


def cache_lookup(cache, key, refresh, now):
    if truthy(refresh):
        return None
    for e in entries(cache):
        if key_of(e) == key and num(now) < num(e.get("expires")):
            return e.get("payload")
    return None


def cache_store(cache, key, payload, now):
    expires = num(now) + TTL
    if isinstance(expires, float) and expires == int(expires):
        expires = int(expires)
    kept = [e for e in entries(cache) if key_of(e) != key]
    kept.append({"key": key, "expires": expires, "payload": payload})
    return kept, expires


def prof_of(inp):
    body = d(inp.get("body"))
    return inp.get("profile") or body.get("profile") or inp.get("default")


def clear_boot_cache(inp):
    cache = entries(inp.get("cache"))
    profile = inp.get("profile")
    if profile is None:
        kept = []
    else:
        kept = [e for e in cache
                if not (key_of(e) and key_of(e)[0] == profile)]
    return {"cache": kept, "cleared": len(cache) - len(kept),
            "profile": profile}


def format_backup(inp):
    b = d(inp.get("backup")) if isinstance(inp.get("backup"), dict) else d(inp)
    return {
        "backupId": b.get("backupId") or b.get("id"),
        "displayName": b.get("displayName") or b.get("display-name"),
        "bootVolumeId": b.get("bootVolumeId") or b.get("boot-volume-id"),
        "sizeInGBs": b.get("sizeInGBs") if b.get("sizeInGBs") is not None
                     else b.get("size-in-gbs"),
        "lifecycleState": b.get("lifecycleState") or b.get("lifecycle-state"),
        "sourceType": b.get("sourceType") or b.get("source-type"),
        "type": b.get("type"),
        "timeCreated": b.get("timeCreated") or b.get("time-created"),
        "imageId": b.get("imageId") or b.get("image-id"),
    }


def fmt_backup_time(inp):
    v = inp.get("value")
    if not truthy(v):
        return "未知时间"
    text = v if isinstance(v, str) else py_str(v)
    if len(text) >= 16 and text[10] == "T":
        return text[:10] + " " + text[11:16]
    return text


def _shape_parts(detected):
    if isinstance(detected, dict):
        return (detected.get("shape"), detected.get("ocpus"),
                detected.get("memory"))
    if isinstance(detected, list) and detected:
        return (detected[0],
                detected[1] if len(detected) > 1 else None,
                detected[2] if len(detected) > 2 else None)
    return (None, None, None)


def resolve_restore_shape(inp):
    body_shape = inp.get("body_shape")
    if body_shape is None:
        body_shape = d(inp.get("body")).get("shape")
    if truthy(body_shape) and body_shape != "auto":
        if s(body_shape).endswith(".Flex"):
            return {"shape": body_shape, "ocpus": inp.get("ocpus") or 1,
                    "memory": inp.get("memory") or 6,
                    "call": {"get_source": False}}
        return {"shape": body_shape, "ocpus": None, "memory": None,
                "call": {"get_source": False}}
    shape, ocpus, memory = _shape_parts(inp.get("detected"))
    if not truthy(shape):
        return {"shape": A1_SHAPE, "ocpus": 1, "memory": 6,
                "call": {"get_source": True}}
    if ocpus is None:
        ocpus = inp.get("ocpus")
    if memory is None:
        memory = inp.get("memory")
    if s(shape).endswith(".Flex"):
        ocpus = ocpus or 1
        memory = memory or 6
    return {"shape": shape, "ocpus": ocpus, "memory": memory,
            "call": {"get_source": True}}


def _oldest_out(oldest):
    if not isinstance(oldest, dict) or not oldest:
        return None
    return {"id": oldest.get("id") or oldest.get("backupId"),
            "name": oldest.get("name") or oldest.get("displayName")
                    or oldest.get("display-name"),
            "time_created": oldest.get("time_created")
                            or oldest.get("timeCreated")
                            or oldest.get("time-created")}


def boot_quota_route(inp):
    stage = inp.get("error_stage")
    if stage in ("resolve_value", "resolve_oci"):
        return err_route(stage, inp.get("error_text"))
    prof = prof_of(inp)
    key = [prof, inp.get("region"), "quota"]
    cached = cache_lookup(inp.get("cache"), key, inp.get("refresh"),
                          inp.get("now"))
    if cached is not None:
        return {"status": 200, "body": cached, "cached": True,
                "cache_key": key, "call": {"resolve": True}}
    if stage:
        return err_route(stage, inp.get("error_text"))
    paid = truthy(inp.get("paid"))
    body = {"ok": True, "profile": prof, "paid": paid,
            "count": inp.get("count"),
            "limit": None if paid else inp.get("limit"),
            "full": False if paid else truthy(inp.get("full")),
            "oldest": _oldest_out(inp.get("oldest"))}
    cache, expires = cache_store(inp.get("cache"), key, body, inp.get("now"))
    return {"status": 200, "body": body, "cached": False, "cache_key": key,
            "cache_put": True, "expires": expires, "cache": cache,
            "call": {"resolve": True, "paid": True, "check": True}}


def set_paid_route(inp):
    prof = prof_of(inp)
    stage = inp.get("error_stage")
    if stage:
        return err_route(stage, inp.get("error_text"))
    body = d(inp.get("body"))
    paid = body.get("paid") if "paid" in body else inp.get("paid")
    return {"status": 200,
            "body": {"ok": True, "profile": prof, "paid": truthy(paid)},
            "call": {"resolve": True, "set_paid": truthy(paid)},
            "clear": [prof]}


def delete_backup_batch_route(inp):
    body = d(inp.get("body"))
    ids = body.get("ids") if "ids" in body else inp.get("ids")
    if not truthy(ids):
        return err(400, "未选择要删除的备份")
    stage = inp.get("error_stage")
    if stage in ("resolve_value", "resolve_oci", "value", "oci"):
        return err_route(stage, inp.get("error_text"))
    results = d(inp.get("results"))
    deleted, failed = [], []
    for bid in lst(ids):
        r = d(results.get(bid)) if isinstance(bid, str) else {}
        if r.get("ok") is False or truthy(r.get("error")):
            msg = r.get("sanitized")
            if msg is None:
                msg = inp.get("sanitized")
            if msg is None:
                msg = py_str(r.get("error"))
            failed.append({"id": bid, "error": msg})
        else:
            deleted.append(bid)
    prof = prof_of(inp)
    return {"status": 200,
            "body": {"ok": True, "deleted": deleted, "failed": failed},
            "call": {"resolve": True, "delete": lst(ids)},
            "clear": [prof] if deleted else []}


def list_backups_route(inp):
    stage = inp.get("error_stage")
    if stage in ("resolve_value", "resolve_oci"):
        return err_route(stage, inp.get("error_text"))
    prof = prof_of(inp)
    key = [prof, inp.get("region"), "list"]
    cached = cache_lookup(inp.get("cache"), key, inp.get("refresh"),
                          inp.get("now"))
    if cached is not None:
        return {"status": 200, "body": cached, "cached": True,
                "cache_key": key, "call": {"resolve": True}}
    if stage:
        return err_route(stage, inp.get("error_text"))
    backups = [format_backup({"backup": b}) for b in lst(inp.get("backups"))]
    body = {"ok": True, "profile": prof, "backups": backups}
    cache, expires = cache_store(inp.get("cache"), key, body, inp.get("now"))
    return {"status": 200, "body": body, "cached": False, "cache_key": key,
            "cache_put": True, "expires": expires, "cache": cache,
            "call": {"resolve": True, "list": True}}


def create_backup_route(inp):
    stage = inp.get("error_stage")
    if stage in ("validate_value", "validate_oci"):
        return err_route(stage, inp.get("error_text"))
    if stage in ("resolve_value", "resolve_oci"):
        return err_route(stage, inp.get("error_text"))
    body = d(inp.get("body"))
    prof = prof_of(inp)
    btype = inp.get("validated_type") or body.get("type") or "FULL"
    paid = truthy(inp.get("paid"))
    call = {"validate": True, "resolve": True, "paid": True}
    deleted = None
    if not paid:
        call["quota"] = True
        if truthy(inp.get("full")):
            if btype != "FULL":
                return err(400, "免费备份已满 %s/%s 个，增量备份不能自动删最早备份"
                                "（会断链），请先手动删除不用的备份再创建。"
                           % (py_str(inp.get("count")),
                              py_str(inp.get("limit"))))
            oldest = _oldest_out(inp.get("oldest"))
            if oldest is None:
                return err(400, "免费备份已满，但未找到可删除的最早备份，"
                                "请手动清理。")
            call["delete_oldest"] = oldest.get("id")
            deleted = {"id": oldest.get("id"), "name": oldest.get("name")}
            call["retry_create"] = True
    if stage:
        return err_route(stage, inp.get("error_text"))
    call["create"] = {"volume": body.get("volume") or inp.get("volume"),
                      "display": body.get("display"),
                      "type": btype,
                      "delete": truthy(body.get("delete"))}
    out = {"ok": True, "profile": prof,
           "backup": format_backup({"backup": inp.get("backup")})}
    if deleted is not None:
        out["deleted"] = deleted
    return {"status": 200, "body": out, "call": call, "clear": [prof]}


def delete_backup_route(inp):
    body = d(inp.get("body"))
    confirm = truthy(inp.get("confirm")) or truthy(body.get("confirm"))
    if not confirm:
        return err(400, "删除备份需要确认：请传 confirm=true（query 参数 "
                        "?confirm=true，或 DELETE 请求体 "
                        "{\"confirm\": true}）")
    stage = inp.get("error_stage")
    if stage:
        return err_route(stage, inp.get("error_text"))
    prof = prof_of(inp)
    return {"status": 200,
            "body": {"ok": True, "backup_id": inp.get("id")},
            "call": {"resolve": True, "delete": inp.get("id")},
            "clear": [prof]}


def restore_backup_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("confirm")) and not truthy(inp.get("confirm")):
        return err(400, "从备份恢复需要确认：请求体须含 confirm=true")
    stage = inp.get("error_stage")
    if stage in ("resolve_value", "resolve_oci", "get_value", "get_oci"):
        return err_route(stage, inp.get("error_text"))
    shape, ocpus, memory = _shape_parts(inp.get("shape_tuple"))
    if shape is None:
        shape = body.get("shape")
    if ocpus is None:
        ocpus = body.get("ocpus")
    if memory is None:
        memory = body.get("memory")
    if shape == A1_SHAPE and truthy(inp.get("cap_error")):
        return err(400, py_str(inp.get("cap_error")))
    backup = d(inp.get("backup"))
    boot = backup.get("sizeInGBs") or backup.get("size-in-gbs") or 47
    can_ok = inp.get("can_ok")
    if can_ok is None:
        can_ok = True
    if not truthy(can_ok):
        return err(400, "配额预检不通过：%s" % py_str(inp.get("can_reason")))
    defaults = d(inp.get("defaults"))
    ad = body.get("availability_domain") or defaults.get("ad")
    subnet = body.get("subnet_id") or defaults.get("subnet")
    keys = body.get("keys") or defaults.get("keys")
    if not truthy(ad) or ad == AD_PLACEHOLDER:
        return err(400, "未配置可用域：请在请求里传 availability_domain，"
                        "或在部署环境变量 MBOT_PLAN_AD 里配置。")
    if not truthy(subnet) or subnet == SUBNET_PLACEHOLDER:
        return err(400, "未配置子网：请在请求里传 subnet_id，"
                        "或在部署环境变量 MBOT_PLAN_SUBNET_ID 里配置。")
    if not truthy(keys) or keys == KEYS_PLACEHOLDER:
        keys = ""
    if stage:
        return err_route(stage, inp.get("error_text"))
    display = (body.get("display") or backup.get("displayName")
               or backup.get("display-name") or "backup-restored")
    prof = prof_of(inp)
    result = d(inp.get("result"))
    out = {"ok": True,
           "instance": result.get("instance"),
           "boot_volume": result.get("boot_volume")
                          or result.get("bootVolumeId"),
           "shape": shape, "ocpus": ocpus, "memory": memory}
    return {"status": 200, "body": out,
            "call": {"resolve": True, "get": inp.get("id"),
                     "shape": True,
                     "can_launch": {"shape": shape, "ocpus": ocpus or 0,
                                    "memory": memory or 0, "count": 1,
                                    "boot_gb": boot},
                     "restore": {"backup": inp.get("id"),
                                 "display": display, "shape": shape,
                                 "ocpus": ocpus, "memory": memory,
                                 "availability_domain": ad,
                                 "subnet_id": subnet, "keys": keys,
                                 "assign": body.get("assign")
                                           if "assign" in body else True}},
            "clear": [{"instance": prof, "volumes": prof},
                      "cloudreport", {"quota": prof}]}


def boot_body_defaults(inp):
    return {
        "create": {"volume": {"required": True}, "display": None,
                   "type": "FULL", "delete": False},
        "paid": {"paid": {"required": True}},
        "batch": {"ids": {"required": True}},
        "restore": {"display": None, "shape": None, "ocpus": None,
                    "memory": None, "availability_domain": None,
                    "subnet_id": None, "keys": None, "assign": True,
                    "confirm": False},
        "delete": {"confirm": False},
    }


def boot_constants(inp):
    return {
        "ttl": TTL,
        "placeholders": {"ad": AD_PLACEHOLDER, "subnet": SUBNET_PLACEHOLDER,
                         "keys": KEYS_PLACEHOLDER},
        "auto_shape": {"shape": A1_SHAPE, "ocpus": 1, "memory": 6},
        "boot_gb_default": 47,
        "fixed_before_param": ["quota", "paid", "delete-batch"],
        "routes": [
            {"name": "quota", "method": "GET",
             "path": "/api/boot-backups/quota"},
            {"name": "paid", "method": "POST",
             "path": "/api/boot-backups/paid"},
            {"name": "delete-batch", "method": "POST",
             "path": "/api/boot-backups/delete-batch"},
            {"name": "list", "method": "GET", "path": "/api/boot-backups"},
            {"name": "create", "method": "POST",
             "path": "/api/boot-backups"},
            {"name": "delete", "method": "DELETE",
             "path": "/api/boot-backups/{backup_id}"},
            {"name": "restore", "method": "POST",
             "path": "/api/boot-backups/{backup_id}/restore"},
        ],
    }


OPS = {
    "clear_boot_cache": clear_boot_cache,
    "format_backup": format_backup,
    "fmt_backup_time": fmt_backup_time,
    "resolve_restore_shape": resolve_restore_shape,
    "boot_quota_route": boot_quota_route,
    "set_paid_route": set_paid_route,
    "delete_backup_batch_route": delete_backup_batch_route,
    "list_backups_route": list_backups_route,
    "create_backup_route": create_backup_route,
    "delete_backup_route": delete_backup_route,
    "restore_backup_route": restore_backup_route,
    "boot_body_defaults": boot_body_defaults,
    "boot_constants": boot_constants,
}
