"""Batch78 pure spec: web/routes/instances first half (VERSION 3.42).

Synthetic only. Side effects are inputs/markers; password presence-only.
"""
VERSION = "3.42"


def _err(status, msg, **extra):
    return {"status": status, "body": {"ok": False, "error": msg}, **extra}


def _ok(body, status=200, **extra):
    return {"status": status, "body": {"ok": True, **body}, **extra}


def _s(v):
    return v if isinstance(v, str) else ""


def _strip(v):
    return v.strip() if isinstance(v, str) else ""


def _arr(v):
    return v if isinstance(v, list) else []


def _obj(v):
    return v if isinstance(v, dict) else {}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _tail4(v):
    return v[-4:] if isinstance(v, str) and v else ""


def _stage(inp, value_default="请求失败", oci_label="OCI"):
    stage = inp.get("error_stage")
    if stage == "value":
        return _err(400, inp.get("error_text") or value_default)
    if stage in ("oci", "other"):
        return _err(502, "%s 错误：%s" % (oci_label,
                                          inp.get("error_text") or ""))
    return None


def _entry_model(entry, key):
    if isinstance(entry, dict):
        return entry.get(key)
    return entry


def _need(inst_id, cpu_models, os_versions):
    cpu = _entry_model(_obj(cpu_models).get(inst_id), "model")
    osv = _entry_model(_obj(os_versions).get(inst_id), "version")
    if isinstance(_obj(os_versions).get(inst_id), dict) and not osv:
        osv = _obj(os_versions)[inst_id].get("osVersion")
    return not cpu, not osv


def _state(inst):
    return inst.get("state") or inst.get("lifecycleState") \
        or inst.get("lifecycle_state") or ""


def _inst_id(inst):
    return inst.get("id") or inst.get("instanceId") \
        or inst.get("instance_id")


def _select(instances, ips, cpu_models, os_versions, now, in_flight,
            last_attempt):
    selected, skipped = [], []
    flying = set(_arr(in_flight))
    last = _obj(last_attempt)
    for inst, ip in zip(_arr(instances), _arr(ips)):
        inst = _obj(inst)
        iid = _inst_id(inst)
        if not iid or not ip or _state(inst) != "RUNNING":
            if iid:
                skipped.append(iid)
            continue
        need_cpu, need_os = _need(iid, cpu_models, os_versions)
        if not need_cpu and not need_os:
            skipped.append(iid)
            continue
        if iid in flying:
            skipped.append(iid)
            continue
        prev = last.get(iid)
        if _num(prev) and _num(now) and now - prev < 60:
            skipped.append(iid)
            continue
        selected.append({"id": iid, "ip": ip, "host": ip,
                         "need_cpu": need_cpu, "need_os": need_os,
                         "worker": True, "semaphore": 2})
    return selected, skipped


def refresh_cpu_models(inp):
    selected, skipped = _select(inp.get("instances"), inp.get("ips"),
                                inp.get("cpu_models"),
                                inp.get("os_versions"), inp.get("now"),
                                inp.get("in_flight"),
                                inp.get("last_attempt"))
    return {"selected": selected, "skipped": skipped,
            "in_flight": [x["id"] for x in selected],
            "call": [{"refresh_cpu_background": [x["id"]
                                                 for x in selected]}]}


def refresh_instance_detail(inp):
    iid, ip = inp.get("id"), inp.get("ip")
    need_cpu, need_os = bool(inp.get("need_cpu")), bool(inp.get("need_os"))
    selected = bool(iid and ip and (need_cpu or need_os))
    if selected and iid in _arr(inp.get("in_flight")):
        selected = False
    last = inp.get("last_attempt")
    if isinstance(last, dict):
        last = last.get(iid)
    if selected and _num(last) and _num(inp.get("now")) \
            and inp["now"] - last < 60:
        selected = False
    return {"selected": selected, "id": iid, "ip": ip, "host": ip,
            "need_cpu": need_cpu, "need_os": need_os,
            "worker": selected, "semaphore": 2,
            "call": [{"refresh_detail": iid}] if selected else []}


def clear_instance_cache(inp):
    cache, profile = _arr(inp.get("cache")), inp.get("profile")
    if profile is None:
        return {"cache": [], "cleared": len(cache), "profile": None}
    kept = [e for e in cache
            if not (isinstance(e, dict) and isinstance(e.get("key"), list)
                    and e["key"] and e["key"][0] == profile)]
    return {"cache": kept, "cleared": len(cache) - len(kept),
            "profile": profile}


def instance_notify_chat(inp):
    bark = inp.get("bark_chat")
    if bark:
        chat = bark
    else:
        allowed = _arr(inp.get("allowed"))
        chat = allowed[0] if allowed else None
    return {"chat": chat}


def unwrap_data(inp):
    data = inp.get("data")
    if isinstance(data, dict) and "data" in data:
        return {"data": data.get("data") or {}}
    return {"data": data or {}}


def _unwrap(data):
    if isinstance(data, dict) and "data" in data:
        return data.get("data") or {}
    return data or {}


def safe_public_ip(inp):
    return {"ip": None if inp.get("error") else inp.get("ip")}


def notify_prefix_change(inp):
    chat = inp.get("chat")
    if chat is None:
        chat = instance_notify_chat(inp)["chat"]
    iid = inp.get("id")
    if not chat or not inp.get("token_present"):
        return {"sent": False, "telegram": False, "bark": False,
                "chat": chat, "name": None, "lang": None,
                "title": None, "body": None, "call": []}
    if inp.get("error_stage") in ("detail",) or inp.get("detail_error"):
        name = _tail4(iid)
    else:
        detail = _obj(_unwrap(inp.get("detail")))
        name = detail.get("displayName") or detail.get("display_name") \
            or detail.get("name") or _tail4(iid)
    if inp.get("error_stage") == "lang" or inp.get("lang_error"):
        lang = "zh"
    else:
        lang = inp.get("lang") or "zh"
    title = inp.get("title") or "🌐 %s 公网 IP 已更换" % name
    if inp.get("body"):
        body = inp["body"]
    else:
        lines = ["实例：%s" % name,
                 "旧 IP：%s" % (inp.get("old") or "—"),
                 "新 IP：%s" % (inp.get("new") or "—"),
                 "尝试次数：%s" % (inp.get("attempts")
                                   if inp.get("attempts") is not None
                                   else "—")]
        if inp.get("prefix"):
            lines.append("前缀：%s" % inp["prefix"])
        body = "\n".join(lines)
    if inp.get("error_stage") in ("notify", "other"):
        return {"sent": False, "telegram": False, "bark": False,
                "chat": chat, "name": name, "lang": lang,
                "title": title, "body": body,
                "call": [{"notify_dual": {"chat": chat, "title": title,
                                          "body": body}}]}
    result = _obj(inp.get("result"))
    telegram = bool(result.get("telegram"))
    bark = bool(result.get("bark"))
    return {"sent": telegram or bark, "telegram": telegram, "bark": bark,
            "chat": chat, "name": name, "lang": lang, "title": title,
            "body": body,
            "call": [{"notify_dual": {"chat": chat, "title": title,
                                      "body": body}}]}


def _extras(inp):
    out = {"privateIp": None, "ipv6Addresses": None,
           "ipv6Disabled": None, "bootVolumeId": None,
           "bootVolumeSizeInGBs": None, "bootVolumeVpusPerGB": None,
           "bootVolumeState": None, "bootAttachmentState": None}
    if not inp.get("vnics_error"):
        vnics = [_obj(v) for v in _arr(inp.get("vnics"))]
        primary = None
        for v in vnics:
            if v.get("is-primary") or v.get("isPrimary") or v.get("primary"):
                primary = v
                break
        if primary is None and vnics:
            primary = vnics[0]
        if primary:
            out["privateIp"] = primary.get("private-ip") \
                or primary.get("privateIp") or primary.get("private_ip")
    if not inp.get("ipv6_error") and inp.get("ipv6s") is not None:
        addrs = []
        for item in _arr(inp.get("ipv6s")):
            if isinstance(item, dict):
                addr = item.get("ip-address") or item.get("ipAddress") \
                    or item.get("address")
            else:
                addr = item
            if addr:
                addrs.append(addr)
        out["ipv6Addresses"] = addrs
        out["ipv6Disabled"] = not addrs
    if inp.get("ad") and not inp.get("attachments_error") \
            and not inp.get("volume_error"):
        iid = inp.get("id") or inp.get("instance_id")
        for att in _arr(inp.get("attachments")):
            att = _obj(att)
            att_inst = att.get("instance-id") or att.get("instanceId") \
                or att.get("instance_id")
            if iid and att_inst != iid:
                continue
            volume = _obj(inp.get("volume"))
            out["bootVolumeId"] = volume.get("id") \
                or att.get("volume-id") or att.get("volumeId")
            out["bootVolumeSizeInGBs"] = volume.get("sizeInGBs") \
                if volume.get("sizeInGBs") is not None \
                else volume.get("size")
            out["bootVolumeVpusPerGB"] = volume.get("vpusPerGB") \
                if volume.get("vpusPerGB") is not None \
                else volume.get("vpus")
            out["bootVolumeState"] = volume.get("lifecycleState") \
                or volume.get("state")
            out["bootAttachmentState"] = att.get("lifecycleState") \
                or att.get("state")
            break
    return out


def instance_detail_extras(inp):
    return _extras(inp)


def _format(inst, ip, region, cpu_models, os_versions, watchdog,
            ssh_port, cpu_model=None, os_version=None, cpu_error=None):
    inst = _obj(inst)
    cfg = _obj(inst.get("config") or inst.get("shapeConfig")
               or inst.get("shape_config"))
    iid = _inst_id(inst)
    cpu_entry = _obj(cpu_models).get(iid)
    os_entry = _obj(os_versions).get(iid)
    if cpu_model is None:
        cpu_model = _entry_model(cpu_entry, "model")
    if cpu_error is None and isinstance(cpu_entry, dict):
        cpu_error = cpu_entry.get("error")
    if os_version is None:
        os_version = _entry_model(os_entry, "version")
        if isinstance(os_entry, dict) and not os_version:
            os_version = os_entry.get("osVersion")
    if isinstance(watchdog, dict) and iid in watchdog:
        watchdog = watchdog.get(iid)
    if isinstance(ssh_port, dict) and iid in ssh_port:
        ssh_port = ssh_port.get(iid)
    name = inst.get("name") or inst.get("displayName") \
        or inst.get("display_name")
    state = _state(inst) or None
    created = inst.get("timeCreated") or inst.get("time_created")
    memory = cfg.get("memoryInGBs")
    if memory is None:
        memory = cfg.get("memory_gb")
    if memory is None:
        memory = inst.get("memoryInGBs")
    ocpus = cfg.get("ocpus")
    if ocpus is None:
        ocpus = inst.get("ocpus")
    return {"id": iid, "name": name, "publicIp": ip,
            "shape": inst.get("shape"), "state": state,
            "ocpus": ocpus, "memoryInGBs": memory,
            "region": region or inst.get("region"),
            "timeCreated": created, "cpuModel": cpu_model,
            "cpuError": cpu_error, "osVersion": os_version,
            "watchdog": watchdog, "sshPort": ssh_port,
            "display-name": name, "lifecycle-state": state,
            "time-created": created, "public-ip": ip}


def format_instance(inp):
    return _format(inp.get("inst") or inp.get("instance"), inp.get("ip"),
                   inp.get("region"), inp.get("cpu_models"),
                   inp.get("os_versions"), inp.get("watchdog"),
                   inp.get("ssh_port"), inp.get("cpu_model"),
                   inp.get("os_version"), inp.get("cpu_error"))


def recorded_ssh_port(inp):
    return {"port": None if inp.get("error") else inp.get("port")}


def list_instances_route(inp):
    show_all = _s(inp.get("state")).lower() == "all"
    prof = inp.get("profile") or inp.get("default") or "DEFAULT"
    region = inp.get("region") or inp.get("cli_region")
    key = [prof, region, "all" if show_all else "running"]
    if inp.get("error_stage") == "resolve_value":
        return _err(400, inp.get("error_text") or "未知账号：%s" % prof,
                    cached=False, cache_key=key, call=[])
    cache = _arr(inp.get("cache"))
    if not inp.get("refresh"):
        for entry in cache:
            entry = _obj(entry)
            if entry.get("key") == key and _num(inp.get("now")) \
                    and _num(entry.get("expires")) \
                    and inp["now"] < entry["expires"] \
                    and entry.get("payload") is not None:
                payload = dict(_obj(entry["payload"]))
                instances = []
                for inst in _arr(payload.get("instances")):
                    inst = dict(_obj(inst))
                    iid = inst.get("id")
                    if isinstance(inp.get("watchdog_map"), dict) \
                            and iid in inp["watchdog_map"]:
                        inst["watchdog"] = inp["watchdog_map"][iid]
                    if isinstance(inp.get("port_map"), dict) \
                            and iid in inp["port_map"]:
                        inst["sshPort"] = inp["port_map"][iid]
                    instances.append(inst)
                payload["instances"] = instances
                return {"status": 200, "body": payload, "cached": True,
                        "cache_key": key, "call": []}
    bad = _stage(inp, "未知账号：%s" % prof)
    if bad:
        bad.update({"cached": False, "cache_key": key, "call": []})
        return bad
    raw = [_obj(x) for x in _arr(inp.get("raw"))]
    if show_all:
        filtered = [x for x in raw if _state(x) != "TERMINATED"]
    else:
        filtered = [x for x in raw if _state(x) == "RUNNING"]
    if inp.get("ip_error"):
        ips = _arr(inp.get("fallback_ips") or inp.get("ips"))
    elif inp.get("ips") is not None:
        ips = _arr(inp.get("ips"))
    else:
        ip_map = _obj(inp.get("ip_map"))
        ips = [ip_map.get(_inst_id(x)) for x in filtered]
    instances = []
    for inst, ip in zip(filtered, ips):
        instances.append(_format(inst, ip, region, inp.get("cpu_models"),
                                 inp.get("os_versions"),
                                 inp.get("watchdog_map"),
                                 inp.get("port_map")))
    selected, _ = _select(filtered, ips, inp.get("cpu_models"),
                          inp.get("os_versions"), inp.get("now"),
                          inp.get("in_flight"), inp.get("last_attempt"))
    payload = {"ok": True, "profile": prof, "region": region,
               "instances": instances}
    expires = inp["now"] + 30 if _num(inp.get("now")) else None
    new_cache = [e for e in cache
                 if not (isinstance(e, dict) and e.get("key") == key)]
    new_cache.append({"key": key, "expires": expires, "payload": payload})
    return {"status": 200, "body": payload, "cached": False,
            "cache_key": key, "cache_put": True, "expires": expires,
            "cache": new_cache,
            "call": [{"list_instances": {"profile": prof,
                                         "region": region,
                                         "state": "all" if show_all
                                         else "running"}},
                     {"refresh_cpu_background":
                      [x["id"] for x in selected]}]}


def _ids_of(items):
    out = []
    for item in _arr(items):
        if isinstance(item, dict):
            out.append(item.get("id") or item.get("instanceId"))
        else:
            out.append(item)
    return out


def batch_instances_route(inp):
    body = _obj(inp.get("body"))
    action = body.get("action") or inp.get("action")
    ids = _arr(body.get("ids") if body.get("ids") is not None
               else inp.get("ids"))
    if action not in ("start", "stop", "restart", "terminate"):
        return _err(400, "未知的批量动作：%s（只支持 start/stop/restart/"
                    "terminate）" % action, call=[])
    if not ids:
        return _err(400, "请至少选一台实例", call=[])
    if action == "terminate" and not body.get("confirm"):
        return _err(400, "批量删除需要确认：请求体须含 confirm=true",
                    call=[])
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    if action == "terminate":
        current = _obj(inp.get("current_names"))
        confirm_names = _obj(body.get("confirm_names"))
        for iid in ids:
            if (current.get(iid) or "") != (confirm_names.get(iid) or ""):
                return _err(400, "批量删除：实例名称确认不匹配，"
                            "请刷新后重试", call=[])
    result = _obj(inp.get("result"))
    succeeded = _arr(result.get("succeeded"))
    failed = _arr(result.get("failed"))
    clear = ["instances", "cloudreport", "quota"]
    delete = []
    if action == "terminate":
        clear.append("volumes")
        for iid in _ids_of(succeeded):
            delete.append({"cpu": iid})
            delete.append({"credential": iid})
    return _ok({"action": action, "succeeded": succeeded,
                "failed": failed},
               call=[{"batch": {"action": action, "ids": ids,
                                "profile": inp.get("profile"),
                                "region": inp.get("region")}}],
               clear=clear, delete=delete)


def cpu_models_route(inp):
    models = {}
    for iid, entry in _obj(inp.get("models")).items():
        model = _entry_model(entry, "model")
        if model:
            models[iid] = model
    return _ok({"cpu_models": models, "models": models})


def instance_detail_route(inp):
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    inst = _obj(_unwrap(inp.get("data")))
    iid = inp.get("id") or _inst_id(inst)
    ip = None if inp.get("ip_error") else inp.get("public_ip")
    if isinstance(inp.get("extras"), dict):
        extras = dict(inp["extras"])
    else:
        extras = _extras({**inp, "id": iid})
    cpu_model = inp.get("cpu_model")
    if cpu_model is None:
        cpu_model = _entry_model(_obj(inp.get("cpu_models")).get(iid),
                                 "model")
    os_version = inp.get("os_version")
    if os_version is None:
        entry = _obj(inp.get("os_versions")).get(iid)
        os_version = _entry_model(entry, "version")
        if isinstance(entry, dict) and not os_version:
            os_version = entry.get("osVersion")
    cpu_error = None if cpu_model else inp.get("cpu_error")
    formatted = _format(inst, ip, inp.get("region"),
                        inp.get("cpu_models"), inp.get("os_versions"),
                        inp.get("watchdog"), inp.get("ssh_port"),
                        cpu_model, os_version, cpu_error)
    call = [{"get_instance": {"id": iid,
                              "profile": inp.get("profile"),
                              "region": inp.get("region")}}]
    if _state(inst) == "RUNNING" and ip \
            and (not cpu_model or not os_version):
        call.append({"refresh_detail": iid})
    body = {"instance": formatted, "publicIp": ip,
            "cpuModel": cpu_model, "cpuError": cpu_error,
            "labels": _obj(inp.get("labels")), "osVersion": os_version}
    body.update(extras)
    return _ok(body, call=call)


def get_root_password_route(inp):
    return _ok({"has_password": bool(inp.get("password_present"))})


def save_root_password_route(inp):
    body = _obj(inp.get("body"))
    present = inp.get("password_present")
    if present is None:
        present = body.get("password_present")
    if not present:
        return _err(400, "密码不能为空", call=[])
    if inp.get("error_stage") == "os" or inp.get("error"):
        return _err(500, "保存密码失败，请稍后再试", call=[])
    return _ok({"message": "SSH连接密码已保存"},
               call=[{"save_password": inp.get("id")}])


def delete_root_password_route(inp):
    if inp.get("error_stage") == "os" or inp.get("error"):
        return _err(500, "删除密码失败，请稍后再试", call=[])
    return _ok({"message": "SSH连接密码已删除"},
               call=[{"delete_password": inp.get("id")}])


def instance_action_route(inp):
    action = inp.get("action_name") or inp.get("action") \
        or inp.get("kind")
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    clear = ["instances", "cloudreport", "quota"]
    delete = []
    if action == "terminate":
        delete = [{"cpu": inp.get("id")}, {"os": inp.get("id")},
                  {"credential": inp.get("id")}]
    return _ok({"id": inp.get("id"), "action": action},
               call=[{action or "action": {"id": inp.get("id"),
                                           "profile": inp.get("profile"),
                                           "region": inp.get("region")}}],
               clear=clear, delete=delete)


def instance_console_route(inp):
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    return _ok({"id": inp.get("id"), "console": inp.get("connection")},
               call=[{"console": {"id": inp.get("id"),
                                  "profile": inp.get("profile"),
                                  "region": inp.get("region")}}])


def rename_instance_route(inp):
    body = _obj(inp.get("body"))
    name = _strip(body.get("name") if body.get("name") is not None
                  else inp.get("name"))
    if not name:
        return _err(400, "新实例名不能为空", call=[])
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    detail = dict(_obj(_unwrap(inp.get("detail"))))
    original = detail.get("name") or detail.get("displayName") \
        or inp.get("current_name")
    detail["name"] = name
    detail["displayName"] = name
    return _ok({"id": inp.get("id"), "instance": detail},
               call=[{"rename": {"id": inp.get("id"), "name": name,
                                 "original_name": original}}],
               clear=["instances"])


def _current_name(inp):
    current = _obj(_unwrap(inp.get("current")))
    return current.get("name") or current.get("displayName") \
        or current.get("display_name") or inp.get("current_name"), current


def dd_instance_route(inp):
    body = _obj(inp.get("body"))
    if not body.get("confirm"):
        return _err(400, "一键 DD 需要确认：请求体须含 confirm=true",
                    call=[])
    stage = inp.get("error_stage")
    if stage == "resolve_value":
        return _err(400, inp.get("error_text") or "未知账号", call=[])
    name, current = _current_name(inp)
    if (body.get("confirm_name") or "") != (name or ""):
        return _err(400, "确认名与实例当前名不符，请完整输入实例名再确认",
                    call=[])
    if stage == "protected":
        return _err(403, inp.get("error_text") or "该实例受保护，拒绝 DD",
                    call=[])
    if stage == "conflict":
        return _err(409, inp.get("error_text") or "已有 DD 任务在运行",
                    call=[])
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    ip = None if inp.get("ip_error") else inp.get("public_ip")
    password_present = body.get("password_present")
    if password_present is None:
        password_present = inp.get("password_present")
    task_id = inp.get("task_id")
    return _ok({"id": inp.get("id"), "task_id": task_id,
                "task": task_id, "dd": True},
               call=[{"dd_start": {"id": inp.get("id"),
                                   "name": name or inp.get("id"),
                                   "ip": ip,
                                   "state": _state(current) or None,
                                   "shape": current.get("shape") or "",
                                   "password_present":
                                   bool(password_present),
                                   "token_present":
                                   bool(inp.get("token_present")),
                                   "chat": inp.get("chat")}}],
               clear=["instances"])


def terminate_instance_route(inp):
    body = _obj(inp.get("body"))
    if not body.get("confirm"):
        return _err(400, "终止实例需要确认：请求体须含 confirm=true",
                    call=[])
    name, _ = _current_name(inp)
    if (body.get("confirm_name") or "") != (name or ""):
        return _err(400, "确认名与实例当前名不符，请完整输入实例名再确认",
                    call=[])
    bad = _stage(inp, "未知账号")
    if bad:
        bad["call"] = []
        return bad
    preserve = bool(body.get("preserve_boot_volume")
                    if body.get("preserve_boot_volume") is not None
                    else body.get("preserve"))
    return _ok({"id": inp.get("id"), "terminated": True,
                "preserve_boot_volume": preserve},
               call=[{"terminate": {"id": inp.get("id"),
                                    "preserve_boot_volume": preserve}}],
               clear=["instances", "volumes", "cloudreport", "quota"],
               delete=[{"cpu": inp.get("id")},
                       {"credential": inp.get("id")}])


def running_change_ip_task(inp):
    iid = inp.get("id")
    for task in _arr(inp.get("tasks")):
        task = _obj(task)
        if task.get("kind") not in ("change-ip", "change_ip"):
            continue
        if task.get("status") not in ("pending", "running"):
            continue
        text = "%s %s" % (task.get("detail") or "",
                          task.get("label") or "")
        if iid and iid in text:
            return {"task_id": task.get("id")}
    return {"task_id": None}


def sync_bound_dns(inp):
    if inp.get("error_stage") or inp.get("error_text"):
        result = {"status": "failed", "old_ip": inp.get("old"),
                  "new_ip": inp.get("new"), "updated": [],
                  "failed": [{"name": "*",
                              "error": inp.get("error_text") or ""}]}
        return {"result": result, "logs": [],
                "call": [{"sync_dns": {"old": inp.get("old"),
                                       "new": inp.get("new")}}]}
    result = _obj(inp.get("result"))
    updated = _arr(result.get("updated"))
    failed = _arr(result.get("failed"))
    logs = []
    if updated:
        names = [x.get("name") if isinstance(x, dict) else x
                 for x in updated]
        logs.append("绑定域名已同步到新 IP：" + "、".join(
            str(n) for n in names))
    if failed:
        parts = []
        for item in failed:
            item = _obj(item)
            parts.append("%s：%s" % (item.get("name"),
                                     item.get("error")))
        logs.append("⚠️ 绑定域名同步失败（可重试）：" + "；".join(parts))
    return {"result": result, "logs": logs,
            "call": [{"sync_dns": {"old": inp.get("old"),
                                   "new": inp.get("new")}}]}


def instances_body_defaults(inp):
    return {
        "terminate": {"confirm": False, "confirm_name": "",
                      "preserve_boot_volume": False},
        "batch": {"action": {"required": True}, "ids": [],
                  "confirm": False, "confirm_names": {}},
        "rename": {"name": {"required": True}},
        "root_password": {"password_present": False},
        "dd": {"confirm": False, "confirm_name": "",
               "password_present": False},
        "restore": {"backup_id": "", "confirm": False},
        "create_backup": {"display_name": None, "type": "FULL"},
        "change_ip": {"confirm": False, "prefix": None,
                      "max_attempts": {"default": 10, "min": 1,
                                       "max": 200}},
        "resize": {"ocpus": {"required": True},
                   "memory_gb": {"required": True}, "confirm": False},
    }


def instances_constants(inp):
    return {"version": VERSION, "ttl": 30, "pool": 2, "semaphore": 2,
            "cooldown": 60,
            "reauth": ["batch", "terminate"],
            "routes": [
                {"name": "list", "method": "GET",
                 "path": "/api/instances"},
                {"name": "batch", "method": "POST",
                 "path": "/api/instances/batch"},
                {"name": "cpu", "method": "GET",
                 "path": "/api/instances/cpu-models"},
                {"name": "detail", "method": "GET",
                 "path": "/api/instances/{id}"},
                {"name": "password", "method": "GET",
                 "path": "/api/instances/{id}/root-password"},
                {"name": "action", "method": "POST",
                 "path": "/api/instances/{id}/action"},
                {"name": "console", "method": "GET",
                 "path": "/api/instances/{id}/console"},
                {"name": "rename", "method": "POST",
                 "path": "/api/instances/{id}/rename"},
                {"name": "dd", "method": "POST",
                 "path": "/api/instances/{id}/dd"},
                {"name": "terminate", "method": "DELETE",
                 "path": "/api/instances/{id}"},
            ]}


OPS = {
    "refresh_cpu_models": refresh_cpu_models,
    "refresh_instance_detail": refresh_instance_detail,
    "clear_instance_cache": clear_instance_cache,
    "instance_notify_chat": instance_notify_chat,
    "notify_prefix_change": notify_prefix_change,
    "unwrap_data": unwrap_data,
    "safe_public_ip": safe_public_ip,
    "instance_detail_extras": instance_detail_extras,
    "format_instance": format_instance,
    "recorded_ssh_port": recorded_ssh_port,
    "list_instances_route": list_instances_route,
    "batch_instances_route": batch_instances_route,
    "cpu_models_route": cpu_models_route,
    "instance_detail_route": instance_detail_route,
    "get_root_password_route": get_root_password_route,
    "save_root_password_route": save_root_password_route,
    "delete_root_password_route": delete_root_password_route,
    "instance_action_route": instance_action_route,
    "instance_console_route": instance_console_route,
    "rename_instance_route": rename_instance_route,
    "dd_instance_route": dd_instance_route,
    "terminate_instance_route": terminate_instance_route,
    "running_change_ip_task": running_change_ip_task,
    "sync_bound_dns": sync_bound_dns,
    "instances_body_defaults": instances_body_defaults,
    "instances_constants": instances_constants,
}
