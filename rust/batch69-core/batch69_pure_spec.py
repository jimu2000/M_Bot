#!/usr/bin/env python3
"""Batch69 pure spec: web/routes/rescue (VERSION 3.42).
Synthetic instance/volume only. Side effects are markers (clear/call).
"""
ACTIONS = ["start", "restore", "delete_volume", "terminate", "rebuild_from_backup"]
AD_PLACEHOLDER = "xxxx:AP-SINGAPORE-1-AD-1"
SUBNET_PLACEHOLDER = "ocid1.subnet.oc1..xxxxxxxx"
KEYS_PLACEHOLDER = "/path/to/keys.pub"
COST_NOTE = "新实例有新的 OCID 与新的公网 IP（旧 IP 不继承），旧实例无法复活，终止旧实例前请确认数据已迁移。"


def truthy(v):
    return bool(v)


def s(v):
    return v if isinstance(v, str) else ""


def strip(v):
    return s(v).strip()


def d(v):
    return v if isinstance(v, dict) else {}


def err(stage, text):
    if stage and stage.endswith("_oci"):
        return {"status": 502, "body": {"ok": False, "error": "<oci_error:%s>" % (text or "")}}
    return {"status": 400, "body": {"ok": False, "error": text}}


def ok(body, **extra):
    out = {"status": 200, "body": body}
    out.update(extra)
    return out


def merge_ok(result):
    body = {"ok": True}
    body.update(d(result))
    body["ok"] = True
    return body


def format_orphan(inp):
    o = d(inp.get("orphan"))
    return {
        "volumeId": o.get("id"), "displayName": o.get("display-name"),
        "sizeInGBs": o.get("size-in-gbs"), "lifecycleState": o.get("lifecycle-state"),
        "availabilityDomain": o.get("availability-domain"),
        "sourceBackupId": o.get("source-backup-id", o.get("sourceBackupId")),
        "id": o.get("id"), "display-name": o.get("display-name"),
        "size-in-gbs": o.get("size-in-gbs"), "lifecycle-state": o.get("lifecycle-state"),
        "availability-domain": o.get("availability-domain"),
    }


def preflight_route(inp):
    q = d(inp.get("query"))
    if not truthy(q.get("instance_id")):
        return {"status": 400, "body": {"ok": False, "error": "缺少 instance_id"}}
    action = q.get("action")
    if action not in ACTIONS:
        return {"status": 400, "body": {"ok": False, "error":
                "未知操作：%s，可选：start、restore、delete_volume、terminate、rebuild_from_backup" % (action,)}}
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    return ok(merge_ok(inp.get("result")),
              call={"instance_id": q.get("instance_id"), "action": action})


def safe_restore_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("confirm")):
        return {"status": 400, "body": {"ok": False, "error": "安全恢复需要确认：请求体须含 confirm=true"}}
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    prof = inp.get("profile") or inp.get("default_profile")
    return ok(merge_ok(inp.get("result")),
              call={"instance_id": body.get("instance_id"), "backup_id": body.get("backup_id"),
                    "allow": truthy(body.get("allow"))},
              clear=[["volumes", prof], ["quota", prof]])


def diskless_plan_route(inp):
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    return ok(merge_ok(inp.get("plan")), call={"instance_id": inp.get("instance_id")})


def diskless_rebuild_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("confirm")):
        return {"status": 400, "body": {"ok": False, "error": "从备份新建实例需要确认：请求体须含 confirm=true"}}
    defaults = d(inp.get("defaults"))
    backup = d(inp.get("backup"))
    ad = body.get("availability_domain") or defaults.get("ad")
    subnet = body.get("subnet_id") or defaults.get("subnet")
    keys = body.get("ssh_keys_file") or defaults.get("keys")
    if not ad or ad == AD_PLACEHOLDER:
        return {"status": 400, "body": {"ok": False, "error":
                "未配置可用域：请在请求里传 availability_domain，或在部署环境变量 MBOT_PLAN_AD 里配置。"}}
    if not subnet or subnet == SUBNET_PLACEHOLDER:
        return {"status": 400, "body": {"ok": False, "error":
                "未配置子网：请在请求里传 subnet_id，或在部署环境变量 MBOT_PLAN_SUBNET_ID 里配置。"}}
    if not keys or keys == KEYS_PLACEHOLDER:
        keys = ""
    shape_tuple = inp.get("shape_tuple") if isinstance(inp.get("shape_tuple"), list) else []
    shape = body.get("shape") or (shape_tuple[0] if len(shape_tuple) > 0 else None) or defaults.get("shape")
    ocpus = body.get("ocpus")
    if ocpus is None:
        ocpus = shape_tuple[1] if len(shape_tuple) > 1 else defaults.get("ocpus")
    memory = body.get("memory_gb")
    if memory is None:
        memory = shape_tuple[2] if len(shape_tuple) > 2 else defaults.get("memory")
    display = body.get("display_name") or backup.get("display-name") or "backup-rescued"
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    prof = inp.get("profile") or inp.get("default_profile")
    result = d(inp.get("result"))
    body_out = {"ok": True, "instance": result.get("instance"),
                "boot_volume": result.get("boot_volume"),
                "shape": result.get("shape", shape), "ocpus": result.get("ocpus", ocpus),
                "memory_gb": result.get("memory_gb", memory), "cost_note": COST_NOTE}
    return ok(body_out,
              call={"backup_id": body.get("backup_id"), "display_name": display,
                    "shape": shape, "ocpus": ocpus, "memory_gb": memory,
                    "availability_domain": ad, "subnet_id": subnet,
                    "ssh_keys_file": keys,
                    "assign_public_ip": body.get("assign_public_ip", True)},
              clear=[["instance", prof], ["volumes", prof], ["quota", prof]])


def orphans_route(inp):
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    found = inp.get("found") if isinstance(inp.get("found"), list) else []
    orphans = [format_orphan({"orphan": o}) for o in found]
    return ok({"ok": True, "profile": inp.get("profile") or inp.get("default_profile"),
               "orphans": orphans, "total_gb": inp.get("total_gb"), "count": len(orphans)})


def _delete(inp, confirm_msg, guarded):
    body = inp.get("body")
    confirm = bool(isinstance(body, dict) and body.get("confirm"))
    allow = bool(isinstance(body, dict) and body.get("allow")) if guarded \
        else (d(body).get("allow"))
    if not confirm:
        return {"status": 400, "body": {"ok": False, "error": confirm_msg}}
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    prof = inp.get("profile") or inp.get("default_profile")
    body_out = {"ok": True, "volume_id": inp.get("volume_id")}
    body_out.update(d(inp.get("result")))
    body_out["ok"] = True
    body_out["volume_id"] = inp.get("volume_id")
    return ok(body_out, call={"volume_id": inp.get("volume_id"), "confirm": True, "allow": allow},
              clear=[["volumes", prof], ["quota", prof]])


def delete_orphan_route(inp):
    return _delete(inp, "删除孤儿盘需要确认：请求体须含 confirm=true", True)


def delete_volume_route(inp):
    return _delete(inp, "删除启动盘需要确认：请求体须含 confirm=true", False)


def delete_check_route(inp):
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    body = {"ok": True, "volume_id": inp.get("volume_id")}
    body.update(d(inp.get("result")))
    body["ok"] = True
    body["volume_id"] = inp.get("volume_id")
    return ok(body, call={"volume_id": inp.get("volume_id")})


def netboot_route(inp):
    if not truthy(inp.get("instance_id")):
        return {"status": 400, "body": {"ok": False, "error": "缺少 instance_id"}}
    body = {"ok": True}
    body.update(d(inp.get("guide")))
    body["ok"] = True
    return ok(body, call={"instance_id": inp.get("instance_id"), "region": inp.get("region"),
                          "tftp": inp.get("tftp")})


def sftp_body_parse(inp):
    if inp.get("validation_error"):
        return {"status": 422, "body": {"ok": False, "error":
                "请求参数错误：body: %s" % (inp.get("validation_error"),)}}
    raw = inp.get("raw")
    if isinstance(raw, str) and not raw.strip():
        return {"status": 200, "body": {}}
    parsed = inp.get("parsed")
    if isinstance(parsed, str):
        if not parsed.strip():
            return {"status": 200, "body": {}}
        parsed = inp.get("second")
    if not isinstance(parsed, dict):
        return {"status": 422, "body": {"ok": False, "error": "请求参数错误：body 须为对象"}}
    return {"status": 200, "body": parsed}


def sftp_start_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("instance_id")):
        return {"status": 400, "body": {"ok": False, "error": "请先选一台待救实例"}}
    stage = inp.get("error_stage")
    if stage:
        if stage.endswith("_other"):
            return {"status": 502, "body": {"ok": False, "error":
                    "SFTP 启动失败：%s" % (inp.get("error_text"),)}}
        return err(stage, inp.get("error_text"))
    return ok(merge_ok(inp.get("result")),
              call={"instance_id": body.get("instance_id"), "arch": body.get("arch"),
                    "profile": inp.get("profile"), "region": inp.get("region")})


def list_consoles_route(inp):
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    return ok({"ok": True, "connections": inp.get("connections")},
              call={"instance_id": inp.get("instance_id")})


def create_console_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("confirm")):
        return {"status": 400, "body": {"ok": False, "error": "创建控制台连接需要确认：请求体须含 confirm=true"}}
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    return ok({"ok": True, "connection": inp.get("connection")},
              call={"instance_id": body.get("instance_id"), "ssh_key_file": body.get("ssh_key_file")})


def delete_console_route(inp):
    if inp.get("error_stage"):
        return err(inp.get("error_stage"), inp.get("error_text"))
    return ok({"ok": True, "connection_id": inp.get("connection_id")},
              call={"connection_id": inp.get("connection_id")})


def rescue_body_defaults(inp):
    return {
        "safe_restore": {"instance_id": None, "backup_id": None, "confirm": False, "allow": False,
                         "required": ["instance_id", "backup_id"]},
        "rebuild": {"backup_id": None, "display_name": None, "shape": None, "ocpus": None,
                    "memory_gb": None, "availability_domain": None, "subnet_id": None,
                    "ssh_keys_file": None, "assign_public_ip": True, "confirm": False,
                    "required": ["backup_id"]},
        "delete": {"confirm": False, "allow": False},
        "console": {"instance_id": None, "ssh_key_file": None, "confirm": False,
                    "required": ["instance_id"]},
        "sftp": {"instance_id": None, "arch": None},
    }


def rescue_constants(inp):
    return {
        "actions": ACTIONS,
        "placeholders": {"ad": AD_PLACEHOLDER, "subnet": SUBNET_PLACEHOLDER, "keys": KEYS_PLACEHOLDER},
        "cost_note": COST_NOTE,
        "routes": [
            {"method": "GET", "path": "/api/rescue/preflight"},
            {"method": "POST", "path": "/api/rescue/safe-restore"},
            {"method": "GET", "path": "/api/rescue/diskless-plan"},
            {"method": "POST", "path": "/api/rescue/diskless-rebuild"},
            {"method": "GET", "path": "/api/rescue/orphans"},
            {"method": "DELETE", "path": "/api/rescue/orphans/{volume_id}"},
            {"method": "DELETE", "path": "/api/rescue/volumes/{volume_id}"},
            {"method": "GET", "path": "/api/rescue/volumes/{volume_id}/delete-check"},
            {"method": "GET", "path": "/api/rescue/netboot"},
            {"method": "POST", "path": "/api/rescue/sftp/start"},
            {"method": "GET", "path": "/api/rescue/consoles"},
            {"method": "POST", "path": "/api/rescue/consoles"},
            {"method": "DELETE", "path": "/api/rescue/consoles/{connection_id}"},
        ],
        "fixed_before_param": True,
    }


OPS = {
    "format_orphan": format_orphan, "preflight_route": preflight_route,
    "safe_restore_route": safe_restore_route, "diskless_plan_route": diskless_plan_route,
    "diskless_rebuild_route": diskless_rebuild_route, "orphans_route": orphans_route,
    "delete_orphan_route": delete_orphan_route, "delete_volume_route": delete_volume_route,
    "delete_check_route": delete_check_route, "netboot_route": netboot_route,
    "sftp_body_parse": sftp_body_parse, "sftp_start_route": sftp_start_route,
    "list_consoles_route": list_consoles_route, "create_console_route": create_console_route,
    "delete_console_route": delete_console_route,
    "rescue_body_defaults": rescue_body_defaults, "rescue_constants": rescue_constants,
}
