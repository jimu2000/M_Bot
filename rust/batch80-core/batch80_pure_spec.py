"""Batch80 pure spec: web/routes/instances last (VERSION 3.42 reconstruction).

Synthetic profile/instance/IP only; passwords presence only.
Side effects represented as call/clear markers; no network/file/env/time.
"""
VERSION = "3.42"


def truthy(v):
    return bool(v)


def s(v):
    return v.strip() if isinstance(v, str) else v


def upper(v):
    return v.upper() if isinstance(v, str) else ""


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


def stage_err(inp, call=None, clear=None):
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    text = text if isinstance(text, str) and text else None
    if stage == "value":
        return err(400, text or "参数错误", call, clear)
    if stage == "oci":
        return err(502, "OCI 错误：" + text if text else "OCI 错误", call, clear)
    if stage == "remote":
        return err(502, text or "远程执行失败", call, clear)
    if stage == "watchdog":
        return err(400, text or "看门狗操作失败", call, clear)
    return None


def unwrap(data):
    if isinstance(data, dict) and "data" in data:
        return data.get("data") or {}
    return data or {}


def tail4(iid):
    return str(iid)[-4:] if iid else ""


def detail_name(inp):
    if truthy(inp.get("detail_error")):
        return tail4(inp.get("id"))
    d = unwrap(inp.get("detail"))
    if isinstance(d, dict):
        return d.get("display_name") or d.get("displayName") or d.get("name") \
            or tail4(inp.get("id"))
    return tail4(inp.get("id"))


def volume_of(attachment):
    if isinstance(attachment, dict):
        return attachment.get("volume_id") or attachment.get("boot_volume_id") \
            or attachment.get("volumeId") or attachment.get("id") or attachment
    return attachment


def state_of(item):
    if isinstance(item, dict):
        return upper(item.get("lifecycle_state") or item.get("lifecycleState")
                     or item.get("state") or "")
    return ""


def boot_backups_route(inp):
    call = ["resolve", "attachment"]
    attachment = inp.get("attachment")
    if attachment is None:
        return err(400, "找不到该实例当前挂载的启动盘", call)
    volume = volume_of(attachment)
    call += [f"volume:{volume}", "list_backups"]
    e = stage_err(inp, call)
    if e:
        return e
    backups = inp.get("backups") if isinstance(inp.get("backups"), list) else []
    include_all = truthy(inp.get("include_all"))
    if include_all:
        result = list(backups)
    else:
        result = [b for b in backups if state_of(b) == "AVAILABLE"]
    body = {"ok": True, "volume": volume, "backups": result}
    if not include_all and not result:
        call.append("list_all_backups")
        if truthy(inp.get("all_error")):
            body["all_available_count"] = 0
        else:
            allb = inp.get("all_backups")
            if not isinstance(allb, list):
                allb = backups
            body["all_available_count"] = sum(
                1 for b in allb if state_of(b) == "AVAILABLE")
    return route(200, body, call)


def create_boot_backup_route(inp):
    body_in = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    btype = body_in.get("type") or inp.get("type") or "FULL"
    call = [f"validate_type:{btype}"]
    if truthy(inp.get("type_error")):
        te = inp.get("type_error")
        return err(400, te if isinstance(te, str) else f"备份类型无效：{btype}", call)
    display = body_in.get("display_name") or body_in.get("display") or None
    prof = inp.get("profile") or inp.get("default")
    call += ["resolve", "attachment"]
    attachment = inp.get("attachment")
    if attachment is None:
        return err(400, "找不到该实例当前挂载的启动盘", call)
    volume = volume_of(attachment)
    paid = truthy(inp.get("paid"))
    quota = inp.get("quota") if isinstance(inp.get("quota"), dict) else {}
    count = quota.get("count", 0)
    if count is None:
        count = 0
    limit = quota.get("limit", 5)
    if limit is None:
        limit = 5
    call.append("paid_check")
    if not paid:
        call.append("quota_check")
        full = truthy(quota.get("full")) or (
            isinstance(count, (int, float)) and isinstance(limit, (int, float))
            and limit > 0 and count >= limit)
        if full:
            return err(409, f"备份已满 {count}/{limit} 个（免费额度），"
                            "请先删除旧备份再创建。", call,
                       extra={"full": True, "count": count, "limit": limit})
    call.append(f"create_backup:{volume}:{display}:{btype}")
    e = stage_err(inp, call)
    if e:
        return e
    backup = inp.get("backup")
    if backup is None:
        backup = {"volume_id": volume, "display_name": display, "type": btype}
    chat = inp.get("chat")
    if chat is not None:
        name = detail_name(inp)
        bid = backup.get("id") or backup.get("backup_id") if isinstance(backup, dict) else None
        bname = (backup.get("display_name") or backup.get("displayName")
                 or backup.get("name")) if isinstance(backup, dict) else None
        call.append(f"watch_backup:{bid}:{name}:{bname or '?'}:"
                    f"token_present={truthy(inp.get('token_present'))}:chat={chat}")
    body = {"ok": True, "backup": backup, "profile": prof}
    if not paid:
        body["count"] = count + 1 if isinstance(count, (int, float)) else count
        body["limit"] = limit
    return route(200, body, call)


def restore_boot_route(inp):
    body_in = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    iid = inp.get("id")
    if not truthy(body_in.get("confirm")):
        return err(400, "请确认恢复（confirm=true）", [])
    backup_id = s(body_in.get("backup_id") or body_in.get("backup") or "")
    if not backup_id:
        return err(400, "backup_id 不能为空", [])
    call = ["resolve"]
    name = detail_name(inp)
    d = unwrap(inp.get("detail"))
    state = state_of(d) if isinstance(d, dict) else ""
    if state not in ("RUNNING", "STOPPED"):
        return err(400, f"实例当前状态是 {state or '未知'}，"
                        "只有运行中或已停止的实例才能恢复引导卷", call)
    call.append("attachment")
    attachment = inp.get("attachment")
    if attachment is None:
        return err(400, "找不到该实例当前挂载的启动盘", call)
    volume = volume_of(attachment)
    backup = inp.get("backup") if isinstance(inp.get("backup"), dict) else {}
    bvol = backup.get("volume_id") or backup.get("boot_volume_id") \
        or backup.get("volumeId")
    if bvol is not None and bvol != volume:
        return err(400, "该备份不属于这台实例的启动盘", call)
    bstate = state_of(backup)
    if bstate != "AVAILABLE":
        return err(400, f"备份当前状态是 {bstate or '未知'}，"
                        "只有 AVAILABLE 状态的备份才能恢复", call)
    size = backup.get("size_in_gbs")
    if size is None:
        size = backup.get("sizeInGBs")
    if size is None:
        size = backup.get("size", 0)
    space = inp.get("space")
    if isinstance(space, dict) and not truthy(space.get("ok", True)):
        remaining = space.get("remaining")
        if remaining is None:
            remaining = space.get("remaining_gb", 0)
        return err(400, f"启动盘额度不足：还剩 {remaining}GB，新盘需要 {size}GB。"
                        "请先删除不用的启动盘再恢复。", call)
    if space is False:
        return err(400, f"启动盘额度不足：还剩 0GB，新盘需要 {size}GB。"
                        "请先删除不用的启动盘再恢复。", call)
    call.append(f"notify:token_present={truthy(inp.get('token_present'))}"
                f":chat={inp.get('chat')}")
    display = backup.get("display_name") or backup.get("displayName") \
        or backup.get("name") or "?"
    call.append(f"start_restore:{inp.get('compartment')}:{name}:"
                f"{backup_id}:{display}")
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    text = text if isinstance(text, str) and text else None
    if stage == "value":
        status = 409 if text and ("正在换盘" in text or "正在缩容" in text) else 400
        return err(status, text or "参数错误", call)
    e = stage_err(inp, call)
    if e:
        return e
    task_id = inp.get("task_id") or "task-1"
    return route(200, {"ok": True, "id": iid, "task": task_id,
                       "task_id": task_id,
                       "message": "引导卷恢复已开始，进度请在任务页查看"},
                 call, ["list", "volumes", "quota"])


def watchdog_host(inp):
    ip = None if truthy(inp.get("ip_error")) else inp.get("ip")
    host = inp.get("host")
    if isinstance(host, dict):
        host = host.get("host") or host.get("ip")
    return {"host": host or ip or None, "ip": ip}


def labels_of(inp):
    labels = inp.get("labels")
    if isinstance(labels, dict):
        return (labels.get("zh") or labels.get("label_zh") or "看门狗",
                labels.get("en") or labels.get("label_en") or "Watchdog")
    if isinstance(labels, str) and labels:
        return labels, labels
    return "看门狗", "Watchdog"


def guard_of(inp):
    g = inp.get("guard_key")
    if isinstance(g, dict):
        return {"configured": truthy(g.get("configured", True))}
    return {"configured": truthy(g)}


def record_state_date(record):
    if not isinstance(record, dict):
        return None, ""
    state = record.get("state") or record.get("status")
    date = record.get("updated") or record.get("date") or ""
    date = date[:10] if isinstance(date, str) else ""
    return state, date


def watchdog_status_route(inp):
    call = ["resolve"]
    e = stage_err(inp, call)
    if e and inp.get("error_stage") in ("value", "oci"):
        return e
    call += ["safe_ip", "record", "guard_key", "labels", "host"]
    guard = guard_of(inp)
    zh, en = labels_of(inp)
    record = inp.get("record") if isinstance(inp.get("record"), dict) else None
    state, date = record_state_date(record)
    host = inp.get("host")
    if isinstance(host, dict):
        host = host.get("host") or host.get("ip")
    if not host:
        reason_zh = "未配置 SSH 密钥或无公网 IP"
        reason_en = "no SSH key configured or no public IP"
        if record is not None and state:
            since_zh = f"上次状态（{date}）" if date else "上次状态"
            since_en = f"last state ({date})" if date else "last state"
            label_zh = f"{zh}（未实时探测：{reason_zh}， {since_zh}）"
            label_en = f"{en} (not probed: {reason_en}, {since_en})"
        elif record is not None:
            label_zh = f"{zh}（未实时探测：{reason_zh}）"
            label_en = f"{en} (not probed: {reason_en})"
        else:
            label_zh = f"看门狗：未检测（{reason_zh}，无法实时探测）"
            label_en = f"Watchdog: not checked ({reason_en}; cannot probe)"
        return route(200, {"ok": True, "watchdog": None, "can_probe": False,
                           "guard": guard, "state": state, "error": None,
                           "probe_error": reason_zh, "label_zh": label_zh,
                           "label_en": label_en, "label": label_zh}, call)
    call.append("probe")
    exc = None
    if inp.get("valid") is False:
        exc = f"探针输出无效（退出码 {inp.get('code')}）"
    elif truthy(inp.get("probe_error")):
        pe = inp.get("probe_error")
        exc = pe if isinstance(pe, str) else "探测失败"
        if inp.get("probe_error_kind") not in (None, "remote"):
            call.append(f"warning:{exc}")
    if exc:
        call.append("record_failure")
        if truthy(inp.get("record_error")):
            call.append("warning:record_failure")
        if record is not None and state:
            since_zh = f"上次状态（{date}），" if date else "上次状态，"
            since_en = f"last state ({date}), " if date else "last state, "
            label_zh = f"{zh}（{since_zh}本次探测失败：{exc}）"
            label_en = f"{en} ({since_en}probe failed: {exc})"
        elif record is not None:
            label_zh = f"{zh}（本次探测失败：{exc}）"
            label_en = f"{en} (probe failed: {exc})"
        else:
            label_zh = f"看门狗：未知（{exc}）"
            label_en = f"Watchdog: unknown ({exc})"
        return route(200, {"ok": True, "watchdog": None, "can_probe": True,
                           "guard": guard, "state": state, "error": exc,
                           "probe_error": exc, "label_zh": label_zh,
                           "label_en": label_en, "label": label_zh}, call)
    status = inp.get("status")
    if status is None:
        status = inp.get("probe_state")
    if isinstance(status, str):
        status = {"state": status}
    new_record = inp.get("new_record") or status or record
    call.append("probe_writeback")
    if truthy(inp.get("write_error")):
        call.append("warning:writeback")
    skipped = inp.get("write_result") == "skipped" or truthy(inp.get("skipped"))
    label_zh, label_en = zh, en
    if skipped:
        label_zh = zh + "（实时探测完成，但状态已被更新，未回写）"
        label_en = en + " (probed, but state changed meanwhile; not written back)"
    new_state, _ = record_state_date(status if isinstance(status, dict) else None)
    return route(200, {"ok": True, "watchdog": status, "can_probe": True,
                       "guard": guard, "state": new_state or state,
                       "error": None, "probe_error": None,
                       "skipped": bool(skipped), "new_record": new_record,
                       "label_zh": label_zh, "label_en": label_en,
                       "label": label_zh}, call)


def refresh_cpu_route(inp):
    call = ["resolve"]
    e = stage_err(inp, call)
    if e and inp.get("error_stage") in ("value", "oci"):
        return e
    call.append("host")
    if not inp.get("host"):
        return route(200, {"ok": True, "model": None,
                           "message": "该实例无公网 IP 或未配置 SSH 密钥，无法检测"},
                     call)
    call.append("get_cpu:force")
    model = inp.get("model")
    if not model:
        err_text = inp.get("cpu_error") or inp.get("error_text") \
            or "SSH 连不上该实例"
        return route(200, {"ok": True, "model": None, "error": err_text,
                           "message": f"CPU 型号检测失败：{err_text}"}, call)
    return route(200, {"ok": True, "model": model,
                       "message": f"CPU 型号：{model}"}, call, ["list"])


TOGGLE_MESSAGES = {
    "installed": "看门狗已安装并开启",
    "upgraded": "看门狗已升级到自动识别端口版并开启",
    "enabled": "看门狗已重新开启",
    "already": "看门狗已经是开启状态",
    "repaired": "看门狗已修复并开启（定时任务/脚本已恢复）",
    "disabled": "看门狗已关闭（cron 已摘，熔断/限速已解除）",
    "already_off": "看门狗已经是关闭状态",
}


def watchdog_toggle_route(inp):
    body_in = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    enabled = body_in.get("enabled", True)
    if enabled is None:
        enabled = True
    call = ["resolve"]
    e = stage_err(inp, call)
    if e:
        return e
    call.append("host")
    if not inp.get("host"):
        return err(400, "该实例无公网 IP 或未配置 SSH 密钥", call)
    if truthy(enabled):
        call += ["install_watchdog", "bark", "run", "put", "vnstat"]
    else:
        call.append("disable_watchdog")
    result = inp.get("result") if isinstance(inp.get("result"), dict) else {}
    action = result.get("action") or inp.get("action") or (
        "installed" if truthy(enabled) else "disabled")
    ip = None if truthy(inp.get("ip_error")) else (
        inp.get("public_ip") or inp.get("ip"))
    call.append(f"record:{'enabled' if truthy(enabled) else 'disabled'}:{ip}:{action}")
    message = TOGGLE_MESSAGES.get(action, "操作完成")
    if action in ("installed", "upgraded", "enabled") \
            and result.get("test") is False:
        message += "（测试推送没发出去，请检查 Bark 配置）"
    return route(200, {"ok": True, "id": inp.get("id"), "action": action,
                       "message": message}, call)


def get_ssh_port_route(inp):
    return route(200, {"ok": True, "port": inp.get("port")}, ["recorded_port"])


def set_ssh_port_route(inp):
    body_in = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    port = body_in.get("ssh_port", body_in.get("port", inp.get("port")))
    valid = isinstance(port, int) and not isinstance(port, bool) \
        and 1 <= port <= 65535
    if not valid and isinstance(port, float) and port.is_integer() \
            and 1 <= port <= 65535:
        port = int(port)
        valid = True
    if not valid:
        return err(400, "SSH 端口必须是 1–65535 的整数", [])
    call = [f"update_port:{port}"]
    if inp.get("updated") is False:
        return err(500, "保存 SSH 端口失败", call)
    call.append("pin")
    return route(200, {"ok": True, "port": port,
                       "message": f"SSH 端口已记录：{port}"}, call)


def fix_network_route(inp):
    call = ["resolve"]
    e = stage_err(inp, call)
    if e and inp.get("error_stage") in ("value", "oci"):
        return e
    call.append("host")
    if not inp.get("host"):
        return err(400, "该实例无公网 IP 或未配置 SSH 密钥", call)
    call.append("run_fix:timeout=120")
    if inp.get("error_stage") == "remote":
        return stage_err(inp, call)
    code = inp.get("code", 0)
    if code not in (0, None):
        text = inp.get("err") or inp.get("out") or ""
        text = text.strip()[-200:] if isinstance(text, str) else ""
        return err(502, f"修复网络配置失败：{text}", call)
    return route(200, {"ok": True,
                       "message": "网络配置已修复（inet6 auto，原配置已备份），"
                                  "dhcpcd 将常驻续租"}, call)


def instances3_body_defaults(inp):
    return {
        "watchdog": {"enabled": True},
        "ssh_port": {"ssh_port": {"required": True}},
    }


def instances3_constants(inp):
    return {
        "version": VERSION,
        "backup_free_limit": 5,
        "fix_timeout": 120,
        "reauth": [],
        "routes": [
            {"method": "GET", "path": "/api/instances/{id}/boot-backups"},
            {"method": "POST", "path": "/api/instances/{id}/boot-backups"},
            {"method": "POST", "path": "/api/instances/{id}/boot-backups/restore"},
            {"method": "GET", "path": "/api/instances/{id}/watchdog"},
            {"method": "POST", "path": "/api/instances/{id}/watchdog"},
            {"method": "POST", "path": "/api/instances/{id}/cpu/refresh"},
            {"method": "GET", "path": "/api/instances/{id}/ssh-port"},
            {"method": "PUT", "path": "/api/instances/{id}/ssh-port"},
            {"method": "POST", "path": "/api/instances/{id}/fix-network"},
        ],
    }


OPS = {
    "boot_backups_route": boot_backups_route,
    "create_boot_backup_route": create_boot_backup_route,
    "restore_boot_route": restore_boot_route,
    "watchdog_host": watchdog_host,
    "watchdog_status_route": watchdog_status_route,
    "refresh_cpu_route": refresh_cpu_route,
    "watchdog_toggle_route": watchdog_toggle_route,
    "get_ssh_port_route": get_ssh_port_route,
    "set_ssh_port_route": set_ssh_port_route,
    "fix_network_route": fix_network_route,
    "instances3_body_defaults": instances3_body_defaults,
    "instances3_constants": instances3_constants,
}
