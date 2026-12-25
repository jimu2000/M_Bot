"""Batch79 pure spec: web/routes/instances middle (VERSION 3.42 reconstruction).

Synthetic profile/instance/IP only; passwords/keys presence only.
Side effects represented as call/clear markers; no network/file/env/time.
"""
VERSION = "3.42"


def truthy(v):
    return bool(v)


def s(v):
    return v.strip() if isinstance(v, str) else v


def route(status, body, call=None, clear=None):
    r = {"status": status, "body": body}
    if call is not None:
        r["call"] = call
    if clear is not None:
        r["clear"] = clear
    return r


def err(status, msg, call=None, clear=None, extra=None):
    body = {"ok": False, "error": msg}
    if extra:
        body.update(extra)
    return route(status, body, call, clear)


def oci_err(inp, call=None):
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    if stage == "value":
        return err(400, text if isinstance(text, str) and text else "参数错误", call)
    if stage == "oci":
        return err(502, "OCI 错误：" + text if isinstance(text, str) and text
                   else "OCI 错误", call)
    if stage == "runtime":
        return err(502, text if isinstance(text, str) and text else "运行错误", call)
    if stage == "toggle":
        return err(502, text if isinstance(text, str) and text else "SSH 执行失败", call)
    return None


def unwrap(data):
    if isinstance(data, dict) and "data" in data:
        return data.get("data") or {}
    return data or {}


def change_ip_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    iid = inp.get("id")
    if not truthy(body.get("confirm")):
        return err(400, "换 IP 需要确认：请求体须含 confirm=true", [])
    prefix = s(body.get("prefix")) or None
    if prefix and truthy(inp.get("prefix_error")):
        pe = inp.get("prefix_error")
        return err(400, pe if isinstance(pe, str) else
                   f"目标 IP 前缀无效：{prefix}", ["prefix_matches:0.0.0.0"])
    call = []
    if prefix:
        call.append("prefix_matches:0.0.0.0")
    if truthy(inp.get("running")):
        return err(409, "这台实例正在更换公网 IP，请等任务结束或先停止该任务。", call)
    task_id = inp.get("task_id") or "task-1"
    call += ["create_task:change-ip", f"detail:实例 {iid} 换公网 IP",
             f"label:换 IP · {iid}", "watcher:running_stop",
             "resolve", "safe_public_ip"]
    old = inp.get("old_ip")
    lifetime = inp.get("old_lifetime") or inp.get("lifetime") or "EPHEMERAL"
    logs = []
    if old:
        logs.append(f"换 IP 前旧公网 IP：{old}（OCID：{iid}，{lifetime}），删前已记录")
    call.append("record_old_ip")
    call.append("stop_watcher")
    if prefix:
        call.append(f"prefix:{prefix}")
    max_attempts = body.get("max_attempts", body.get("max", 10))
    if max_attempts != 10:
        call.append(f"max_attempts:{max_attempts}")
    call.append("change_ip")
    stage = inp.get("error_stage")
    if stage in ("value", "oci", "runtime"):
        text = inp.get("error_text")
        msg = text if isinstance(text, str) and text else "换 IP 失败"
        if inp.get("record_status") != "cancelled":
            logs.append(f"换 IP 失败：{msg}")
        status = 502 if stage == "runtime" else 400
        return err(status, msg, call, extra={
            "id": iid, "task_id": task_id, "task": task_id, "logs": logs,
            "old_ip": old, "status_text": "failed"})
    result = inp.get("result")
    if isinstance(result, dict):
        new = result.get("new") or result.get("new_ip") or result.get("ip")
        attempts = result.get("attempts", 1)
        if attempts is None:
            attempts = 1
        matched = result.get("matched", True)
        if matched is None:
            matched = True
        released = bool(result.get("released"))
        note = result.get("note") or ""
        stopped = bool(result.get("stopped"))
        cancelled = bool(result.get("cancelled"))
    elif isinstance(result, str):
        new, attempts, matched, released, note = result, 1, True, False, ""
        stopped = cancelled = False
    else:
        new, attempts, matched, released, note = None, 1, True, False, ""
        stopped = cancelled = False
    dns = inp.get("dns_sync") if isinstance(inp.get("dns_sync"), dict) \
        else {"updated": [], "failed": []}
    if stopped or cancelled:
        current = new or old
        logs.append(f"换 IP 已在轮次之间停止；保留当前 IP {current}，"
                    "不回滚旧 IP，也不删除当前绑定 IP。")
        call.append("sync_dns:cancelled")
        task_result = {"id": iid, "old_ip": old, "dns_sync": dns,
                       "new_ip": new, "current_ip": current,
                       "attempts": attempts, "matched": False,
                       "released": released, "stopped": stopped,
                       "cancelled": cancelled}
        return route(200, {"ok": True, "id": iid, "task_id": task_id,
                           "task": task_id, "stopped": stopped,
                           "cancelled": cancelled, "old_ip": old,
                           "new_ip": new, "current_ip": current,
                           "attempts": attempts, "matched": False,
                           "dns_sync": dns, "released": released,
                           "logs": logs, "result": task_result},
                     call, ["list"])
    call.append("sync_dns")
    log = (f"换 IP 完成：{old} -> {new}（{attempts} 次尝试，"
           f"命中目标网段：{matched}；旧 IP 已释放：{released}")
    if note:
        log += f"；{note}"
    logs.append(log)
    if matched and prefix:
        call.append("notify_prefix")
    task_result = {"id": iid, "old_ip": old, "new_ip": new,
                   "attempts": attempts, "matched": matched,
                   "prefix": prefix, "released": released,
                   "dns_sync": dns, "stopped": False, "cancelled": False}
    return route(200, {"ok": True, "id": iid, "task_id": task_id,
                       "task": task_id, "old_ip": old, "new_ip": new,
                       "attempts": attempts, "matched": matched,
                       "prefix": prefix, "released": released,
                       "dns_sync": dns, "stopped": False,
                       "cancelled": False, "logs": logs,
                       "result": task_result}, call, ["list"])


def ip_ranges_route(inp):
    region = inp.get("region") or inp.get("cli_region") or inp.get("config_region")
    call = ["resolve", "cache:oci_ip_ranges.json"]
    if inp.get("error_stage") == "value" or (
            inp.get("error_text") and inp.get("error_stage")):
        return err(400, inp.get("error_text") or "参数错误", call)
    result = inp.get("result") if isinstance(inp.get("result"), dict) else {}
    segments = result.get("segments", inp.get("segments")) or []
    return route(200, {"ok": True, "region": region, "segments": segments,
                       "source": result.get("source", inp.get("source")),
                       "updated": result.get("updated", inp.get("updated")),
                       "status": result.get("status", inp.get("status"))}, call)


def root_password_value(inp):
    if truthy(inp.get("stored_error")):
        return {"present": False, "source": None}
    if truthy(inp.get("stored_present")):
        return {"present": True, "source": "stored"}
    if truthy(inp.get("fixed_present")):
        return {"present": True, "source": "fixed"}
    return {"present": False, "source": None}


def _decode(v):
    if isinstance(v, list):
        try:
            return bytes(v).decode("utf-8", "replace")
        except Exception:
            return ""
    if v is None:
        return ""
    return v if isinstance(v, str) else str(v)


def ssh_exec(inp):
    iid = inp.get("id")
    pinned = inp.get("pinned")
    if iid and pinned is None and not truthy(inp.get("recorded_error")):
        pinned = inp.get("recorded")
    if truthy(inp.get("recorded_error")) and inp.get("pinned") is None:
        pinned = None
    ports = inp.get("ports") if isinstance(inp.get("ports"), list) and inp.get("ports") \
        else [16789]
    auths = []
    key_present = truthy(inp.get("key_present"))
    key_exists = inp.get("key_exists")
    if key_present and (key_exists is None or truthy(key_exists)):
        auths.append("key")
    if truthy(inp.get("password_present")):
        auths.append("password")
    base = {"pinned": pinned, "host": inp.get("host"),
            "command": inp.get("command"),
            "timeout": inp.get("timeout") or 30,
            "known_hosts": inp.get("known_hosts")}
    if not auths:
        return {**base, "ok": False, "kind": "toggle", "code": None,
                "out": "", "err": "",
                "error": "SSH 认证失败：未提供密码或密钥", "attempts": []}
    results = inp.get("attempt_results") if isinstance(
        inp.get("attempt_results"), list) else []
    attempts = []
    last = None
    last_auth = None
    auth_failed = False
    idx = 0
    for port in ports:
        break_port = False
        for auth in auths:
            r = results[idx] if idx < len(results) and isinstance(results[idx], dict) else {}
            idx += 1
            attempts.append({"port": port, "auth": auth,
                             "look_for_keys": False, "allow_agent": False,
                             "user": "root"})
            kind = r.get("kind") or "ok"
            sanitized = r.get("sanitized") or r.get("error") or ""
            if kind == "ok":
                code = 0 if truthy(r.get("code_error")) else r.get("code", 0)
                return {**base, "ok": True, "kind": "ok", "code": code,
                        "out": _decode(r.get("out")), "err": _decode(r.get("err")),
                        "error": None, "attempts": attempts}
            if kind in ("unknown", "changed"):
                return {**base, "ok": False, "kind": "toggle", "code": None,
                        "out": "", "err": "",
                        "error": f"主机密钥未确认（{sanitized}），请先在 Web SSH 里"
                                 "确认该实例的主机密钥指纹后再试",
                        "attempts": attempts}
            if kind == "auth":
                auth_failed = True
                label = r.get("label") or ("密钥" if auth == "key" else "密码")
                last_auth = f"SSH 认证失败：{label}认证未通过"
                last = last_auth
                continue
            if kind == "badhost":
                fp = r.get("fingerprint") or ""
                if truthy(r.get("record_error")):
                    fp = ""
                return {**base, "ok": False, "kind": "toggle", "code": None,
                        "out": "", "err": "",
                        "error": f"主机密钥已变更（{inp.get('host')}:{port}，"
                                 f"新指纹 {fp}），请先在面板 Web SSH 里核对指纹"
                                 "并确认替换后再试",
                        "attempts": attempts}
            # ssh / os
            if truthy(r.get("command_sent")):
                return {**base, "ok": False, "kind": "toggle", "code": None,
                        "out": "", "err": "",
                        "error": f"SSH 命令已发出但读取结果失败（{sanitized}），"
                                 "为避免重复执行已停止换端口重试",
                        "attempts": attempts}
            last = f"SSH 连接失败：{sanitized}"
            break_port = True
            break
        if break_port:
            continue
    if auth_failed:
        msg = last_auth or last or "SSH 认证失败"
    else:
        msg = last or "SSH 连接失败"
    return {**base, "ok": False, "kind": "toggle", "code": None,
            "out": "", "err": "", "error": msg, "attempts": attempts}


def ssh_runner(inp):
    sub = dict(inp)
    sub["host"] = inp.get("ip") or inp.get("host")
    if "key_present" not in sub and "key" in sub:
        sub["key_present"] = truthy(sub.get("key"))
    result = ssh_exec(sub)
    kwargs = {}
    if truthy(inp.get("key_present")) or truthy(inp.get("key")):
        kwargs["key_present"] = True
    if inp.get("id"):
        kwargs["id"] = inp.get("id")
    result = {**result, "kwargs": kwargs, "call": ["ssh_exec"]}
    return result


def add_ipv6_route(inp):
    call = ["resolve", "primary_vnic", "create_ipv6"]
    e = oci_err(inp, call)
    if e:
        return e
    created = inp.get("created")
    if isinstance(created, dict):
        ip = created.get("ip-address") or created.get("ip_address") or created.get("ipv6")
    else:
        ip = created
    return route(200, {"ok": True, "id": inp.get("id"), "ipv6": ip,
                       "vnic": inp.get("vnic")}, call, ["list"])


def delete_ipv6_route(inp):
    call = ["resolve", "primary_vnic", "list_ipv6"]
    e = oci_err(inp, call)
    if e:
        return e
    ipv6s = inp.get("ipv6s") if isinstance(inp.get("ipv6s"), list) else []
    if not ipv6s:
        return route(200, {"ok": True, "id": inp.get("id"), "deleted": [],
                           "message": "该实例没有 IPv6，无需删除"},
                     call, ["list"])
    deleted = []
    for item in ipv6s:
        if isinstance(item, dict):
            ip = item.get("ip-address") or item.get("ip_address") or item.get("ipv6")
        else:
            ip = item
        deleted.append(ip)
        call.append(f"delete_ipv6:{ip}")
    return route(200, {"ok": True, "id": inp.get("id"), "deleted": deleted},
                 call, ["list"])


def _ssh_gate(inp, call):
    e = oci_err(inp, call) if inp.get("error_stage") in ("value", "oci") else None
    if e:
        return e
    if not truthy(inp.get("public_ip")):
        return err(502, "实例暂无公网 IP，无法直连 SSH", call)
    if not truthy(inp.get("password_present")):
        return err(400, "需先保存 root 密码才能直连 SSH", call)
    return None


def disable_ipv6_route(inp):
    call = ["resolve", "safe_public_ip"]
    gate = _ssh_gate(inp, call)
    if gate:
        return gate
    call.append("disable_ipv6_runner")
    if inp.get("error_stage") == "toggle":
        return err(502, inp.get("error_text") or "SSH 执行失败", call)
    return route(200, {"ok": True, "id": inp.get("id"), "disabled": True},
                 call, ["list"])


def enable_ipv6_route(inp):
    call = ["resolve", "safe_public_ip"]
    gate = _ssh_gate(inp, call)
    if gate:
        return gate
    call.append("ensure_ipv6")
    report = inp.get("report") if isinstance(inp.get("report"), dict) else {}
    if report and not truthy(report.get("ok", True)):
        return err(502, report.get("error") or "分配 IPv6 失败", call)
    call.append("enable_ipv6_runner")
    if inp.get("error_stage") == "toggle":
        return err(502, inp.get("error_text") or "SSH 执行失败", call)
    address = inp.get("address") or report.get("address") or report.get("ipv6")
    created = report.get("created", inp.get("created"))
    return route(200, {"ok": True, "id": inp.get("id"), "ipv6": address,
                       "created": bool(created)}, call, ["list"])


def resize_instance_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    if not truthy(body.get("confirm")):
        return err(400, "升/降配需要确认：请求体须含 confirm=true", [])
    ocpus = body.get("ocpus", inp.get("ocpus"))
    memory = body.get("memory_gb", body.get("memory", inp.get("memory_gb")))
    def lt1(v):
        return not isinstance(v, (int, float)) or isinstance(v, bool) or v < 1
    if lt1(ocpus) or lt1(memory):
        return err(400, "OCPU 与内存都必须大于 0", [])
    call = ["resolve", "get_instance"]
    detail = unwrap(inp.get("detail"))
    shape = detail.get("shape") or "" if isinstance(detail, dict) else ""
    if shape == "VM.Standard.E2.1.Micro":
        return err(400, "E2.1.Micro 是固定规格（1 核 / 1GB），不支持升/降配", call)
    if "A1.Flex" not in str(shape):
        return err(400, f"规格 {shape} 不支持升/降配，只支持 A1.Flex", call)
    if truthy(inp.get("cap_error")):
        ce = inp.get("cap_error")
        return err(400, ce if isinstance(ce, str) else "配额不足", call)
    call.append("resize")
    e = oci_err(inp, call)
    if e:
        return e
    return route(200, {"ok": True, "id": inp.get("id"), "ocpus": ocpus,
                       "memory_gb": memory,
                       "message": "改规格已提交，实例可能会重启，请稍后查看状态"},
                 call, ["list", "quota"])


def repair_instance_route(inp):
    call = ["resolve", "repair"]
    e = oci_err(inp, call)
    if e:
        return e
    return route(200, {"ok": True, "id": inp.get("id"),
                       "report": inp.get("report")}, call, ["list"])


def instances2_constants(inp):
    return {
        "version": VERSION,
        "change_ip_max_attempts": 10,
        "ssh_timeout": 30,
        "shapes": ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"],
        "reauth": [],
        "routes": [
            {"method": "POST", "path": "/api/instances/{id}/change-ip"},
            {"method": "GET", "path": "/api/instances/ip-ranges"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6"},
            {"method": "DELETE", "path": "/api/instances/{id}/ipv6"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6/disable"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6/enable"},
            {"method": "POST", "path": "/api/instances/{id}/resize"},
            {"method": "POST", "path": "/api/instances/{id}/repair"},
        ],
    }


OPS = {
    "change_ip_route": change_ip_route,
    "ip_ranges_route": ip_ranges_route,
    "root_password_value": root_password_value,
    "ssh_exec": ssh_exec,
    "ssh_runner": ssh_runner,
    "add_ipv6_route": add_ipv6_route,
    "delete_ipv6_route": delete_ipv6_route,
    "disable_ipv6_route": disable_ipv6_route,
    "enable_ipv6_route": enable_ipv6_route,
    "resize_instance_route": resize_instance_route,
    "repair_instance_route": repair_instance_route,
    "instances2_constants": instances2_constants,
}
