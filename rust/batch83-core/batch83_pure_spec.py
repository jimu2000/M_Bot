"""Batch83 pure spec: web/tasks middle (VERSION 3.42 reconstruction).
Synthetic only; credentials as presence flags."""
import copy, re

DD_DISABLED = "DD 已暂停维护，请勿使用"
FREE_SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"]

def s(v): return v if isinstance(v, str) else ("" if v is None else str(v))
def strip(v): return s(v).strip()
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
def truthy(v): return bool(v)
def err(message, **kw):
    out = {"ok": False, "error": message}; out.update(kw); return out
def stage(inp):
    st = inp.get("error_stage")
    return st if isinstance(st, str) and st else None
def err_text(inp, default=""):
    v = inp.get("error_text", inp.get("error"))
    if isinstance(v, str) and v: return v
    if v: return default or str(v)
    return default
def tail4(v):
    t = s(v)
    return t[-4:] if len(t) > 4 else t
def outcome_errors(inp, key="outcome"):
    o = inp.get(key)
    if isinstance(o, dict): return [s(x) for x in lst(o.get("errors"))]
    if isinstance(o, list): return [s(x) for x in o]
    return []
def fmt_elapsed(v):
    try: return f"{float(v):.0f}"
    except Exception: return "0"
def completion_log(result):
    rid = s(result.get("id") or result.get("instance_id"))
    return (f"抢机完成：实例 …{tail4(rid)}，共尝试 {s(result.get('attempts') or 0)} 次，"
            f"释放 {s(result.get('releases') or 0)} 台 CPU 不符，"
            f"总耗时 {fmt_elapsed(result.get('elapsed') or 0)} 秒。")
def effective_port(params, inp):
    if inp.get("effective_port") is not None: return inp["effective_port"]
    if params.get("recorded_port") is not None: return params["recorded_port"]
    return 16789 if params.get("dd") else 22

# --- notify success ---
def notify_grab_success(inp):
    if stage(inp) == "other":
        exc = err_text(inp, "未知错误")
        return err(exc, logs=[f"开机成功通知失败：{exc}"], calls=[])
    task, params, result, notify = d(inp.get("task")), d(inp.get("params")), d(inp.get("result")), d(inp.get("notify"))
    logs, calls = [], []
    ip = inp.get("ip") or result.get("ip") or result.get("public_ip")
    name = s(result.get("name") or params.get("name") or "?")
    token_present = bool(notify.get("token_present"))
    chat = notify.get("chat")
    if not ip:
        calls.append({"call": "followup_ip", "name": name,
                      "token_present": token_present, "chat": chat})
        calls.append({"call": "update_task_ip", "ip": None})
        return {"ok": True, "ip": None, "followup": True, "notified": False,
                "logs": logs, "calls": calls}
    previous = inp.get("previous")
    previous_id = None
    if not inp.get("previous_error"):
        if isinstance(previous, dict): previous_id = previous.get("id")
        elif previous: previous_id = previous
    iid = result.get("id") or result.get("instance_id")
    password_present = bool(params.get("password_present") or inp.get("password_present"))
    port = effective_port(params, inp)
    if password_present and iid:
        calls.append({"call": "save_root_password", "id": iid, "ip": ip,
                      "name": name, "port": port})
        if inp.get("save_error"):
            logs.append(f"root 密码保存失败：{s(inp['save_error'])}")
        else:
            calls.append({"call": "delete_pending_password", "id": iid})
    shape = s(params.get("shape") or result.get("shape") or "")
    ocpus = params.get("ocpus") or 1
    memory = params.get("memory_gb") or params.get("memory")
    if not memory:
        memory = 1 if "E2" in shape else 6
    instances = [{"name": name, "ip": ip,
                  "attempts": result.get("attempts") or 0,
                  "elapsed": result.get("elapsed") or 0}]
    calls.append({"call": "notify_boot_success", "token_present": token_present,
                  "chat": chat, "profile": s(params.get("profile") or "?"),
                  "region": s(params.get("region") or "?"), "shape": shape,
                  "ocpus": ocpus, "memory_gb": memory,
                  "boot_gb": params.get("boot_gb") or params.get("boot") or 47,
                  "instances": instances, "password_present": password_present,
                  "home": params.get("home"), "ssh_keys": bool(
                      params.get("ssh_keys_file") or params.get("public_keys")),
                  "cpu_unverified": bool(params.get("cpu_unverified")),
                  "cpu_model": params.get("cpu_model"), "port": port,
                  "dd": bool(params.get("dd")), "lang": s(params.get("lang") or "zh")})
    errors = outcome_errors(inp)
    if errors:
        logs.append("开机成功通知部分失败：" + "; ".join(errors))
    else:
        calls.append({"call": "fmt_notify_result"})
    if shape not in FREE_SHAPES:
        calls.append({"call": "notify_dual", "title": "⚠️ 付费实例提醒",
                      "group": "paid-instance", "pin": True})
        perrors = outcome_errors(inp, "paid_outcome")
        if perrors:
            logs.append("付费实例提醒部分失败：" + "; ".join(perrors))
    dd = bool(params.get("dd"))
    region = params.get("region") or inp.get("cli_region")
    if not dd:
        calls.append({"call": "schedule_followup", "id": iid, "ip": ip,
                      "name": name, "region": region,
                      "token_present": token_present, "chat": chat})
        return {"ok": True, "ip": ip, "followup": False, "notified": True,
                "previous_id": previous_id, "logs": logs, "calls": calls}
    enabled = inp.get("enabled", True)
    if not enabled:
        logs.append(f"{DD_DISABLED}，未起 DD 初始化。")
        calls.append({"call": "schedule_followup", "id": iid, "ip": ip,
                      "name": name, "region": region,
                      "token_present": token_present, "chat": chat})
        return {"ok": True, "ip": ip, "followup": False, "notified": True,
                "previous_id": previous_id, "dd_started": False,
                "logs": logs, "calls": calls}
    dd_password = bool(inp.get("dd_password_present") or password_present)
    if not (dd_password and ip):
        logs.append("DD 已开但缺 root 密码或公网 IP，未起 DD 初始化。")
        return {"ok": True, "ip": ip, "followup": False, "notified": True,
                "previous_id": previous_id, "dd_started": False,
                "logs": logs, "calls": calls}
    payload = d(inp.get("payload"))
    events = d(inp.get("events"))
    outcome = s(events.get("outcome") or "")
    if outcome == "done":
        actual = events.get("actual_port") or port
        calls.append({"call": "update_ssh_port", "id": iid, "port": actual,
                      "ip": ip, "name": name})
        calls.append({"call": "delete_os_version", "id": iid})
        calls.append({"call": "sync_ssh_firewall", "id": iid, "new": actual,
                      "old": inp.get("previous_port") or 22})
        calls.append({"call": "notify_dd_done", "token_present": token_present,
                      "chat": chat, "name": name, "ip": ip,
                      "password_present": True, "port": actual,
                      "init": bool(events.get("init_done", True)),
                      "lang": s(params.get("lang") or "zh")})
        calls.append({"call": "notify_dual", "title": "✅ 初始化完成"})
        calls.append({"call": "schedule_followup", "id": iid, "ip": ip,
                      "name": name, "region": region,
                      "token_present": token_present, "chat": chat})
    elif outcome == "ipv6":
        calls.append({"call": "notify_dual", "title": "✅ IPv6 已开启"})
    elif outcome == "ipv6_failed":
        calls.append({"call": "notify_dual", "title": "❌ IPv6 开启失败"})
    elif outcome in ("timeout", "init_failed", "trigger", "host"):
        calls.append({"call": "notify_dual", "title": "❌ DD 初始化失败"})
        calls.append({"call": "schedule_followup", "id": iid, "ip": ip,
                      "name": name, "region": region,
                      "token_present": token_present, "chat": chat})
    if events.get("message"):
        logs.append(s(events["message"]))
    calls.append({"call": "sync_ssh_firewall", "id": iid, "new": port,
                  "old": inp.get("previous_port") or 22})
    expected_ipv6 = bool(inp.get("expected_ipv6") or params.get("ipv6"))
    if expected_ipv6 and not inp.get("ipv6_assigned"):
        logs.append("VNIC 上未读到已分配的 IPv6，延时开启时只核对任一 global 地址。")
    calls.append({"call": "start_dd_init", "ip": ip,
                  "password_present": True,
                  "script_present": bool(payload.get("script_present", True)),
                  "name": name, "port": port, "event": True, "stop": True,
                  "keys": lst(payload.get("keys")),
                  "user_keys": lst(payload.get("user_keys")),
                  "guard_present": bool(payload.get("guard_present")),
                  "files": lst(payload.get("files")),
                  "ipv6": expected_ipv6,
                  "expected_ipv6": inp.get("expected_ipv6"),
                  "disable_ipv6": params.get("disable_ipv6", True),
                  "region": region})
    logs.append(f"已起 DD 初始化任务：{name}（{ip}）")
    return {"ok": True, "ip": ip, "followup": False, "notified": True,
            "previous_id": previous_id, "dd_started": True,
            "logs": logs, "calls": calls}

def notify_grab_failure(inp):
    notify = d(inp.get("notify"))
    if not notify and not inp.get("notify_present"):
        return {"ok": True, "skipped": True, "logs": [], "calls": []}
    if stage(inp) == "other":
        exc = err_text(inp, "未知错误")
        return err(exc, logs=[f"抢机失败通知失败：{exc}"], calls=[])
    params, task = d(inp.get("params")), d(inp.get("task"))
    label = s(params.get("name") or params.get("label") or task.get("label") or "?")
    shape = s(params.get("shape") or "?")
    region = s(params.get("region") or params.get("code") or "?")
    profile = s(params.get("profile") or "?")
    reason = s(inp.get("reason") or err_text(inp, "未知原因"))
    body = f"实例 {label}（{shape}）\n账号 {profile} / {region}\n原因：{reason}"
    calls = [{"call": "notify_dual", "title": "❌ 抢机失败", "body": body,
              "group": "m-bot", "token_present": bool(notify.get("token_present")),
              "chat": notify.get("chat")}]
    logs = []
    errors = outcome_errors(inp)
    if errors:
        logs.append("抢机失败通知部分失败：" + "; ".join(errors))
    else:
        calls.append({"call": "fmt_notify_result"})
    return {"ok": True, "skipped": False, "body": body, "logs": logs, "calls": calls}

def oci_error_code(inp):
    raw = s(inp.get("raw") or inp.get("error_text") or "")
    m = re.search(r'"code"\s*:\s*"([^"]+)"', raw)
    return {"ok": True, "code": m.group(1) if m else None}

def pasted_keys_file(inp):
    key = strip(inp.get("key"))
    if not key:
        return {"ok": True, "path": None, "keys": [], "calls": []}
    if inp.get("validated") is False:
        return err(err_text(inp, "公钥校验失败"), calls=[])
    validated = lst(inp.get("validated")) or [key]
    validated = [s(x) for x in validated]
    path = s(inp.get("temp") or "/tmp/mbot-pasted-keys-xxxx.pub")
    calls = [{"call": "mkstemp", "prefix": "mbot-pasted-keys-", "suffix": ".pub"},
             {"call": "chmod", "path": path, "mode": 0o600},
             {"call": "write_keys", "path": path, "keys": validated},
             {"call": "unlink", "path": path,
              "error_swallowed": bool(inp.get("unlink_error"))}]
    return {"ok": True, "path": path, "keys": validated,
            "content": "\n".join(validated) + "\n", "mode": 0o600, "calls": calls}

# --- grabber ---
def run_grabber(inp):
    task, params, notify = d(inp.get("task")), copy.deepcopy(d(inp.get("params"))), d(inp.get("notify"))
    logs, calls = [], []
    calls.append({"call": "set_status", "status": "running"})
    shape = s(params.get("shape") or "")
    target = inp.get("target")
    allowed = inp.get("allowed")
    if not target and "E2" in shape:
        params["allowed_cpu"] = allowed if allowed else None
    spec = inp.get("resume_spec") or inp.get("spec")
    if inp.get("resume_spec"):
        calls.append({"call": "use_resume_spec"})
    elif stage(inp) == "spec" or inp.get("spec_error"):
        logs.append(f"抢机规格保存失败：{s(inp.get('spec_error') or err_text(inp, '未知错误'))}")
        spec = None
    else:
        calls.append({"call": "build_grab_spec", "profile": params.get("profile"),
                      "region": params.get("region"),
                      "compartment": inp.get("compartment")})
        calls.append({"call": "sign_grab_spec"})
        calls.append({"call": "update_task", "fields": {"grab_spec": True}})
        if not spec: spec = {"params": copy.deepcopy(params)}
    events = d(inp.get("events"))
    cpu_unverified = bool(params.get("cpu_unverified"))
    if s(events.get("cpu")) in ("failed", "unavailable"):
        cpu_unverified = True
        logs.append("CPU 核对不可用，抢到即留（cpu_unverified）。")
    calls.append({"call": "start_watcher"})
    filtering = bool(inp.get("filtering"))
    applies = inp.get("applies")
    if applies is None: applies = "E2" in shape
    if filtering and not applies:
        calls.append({"call": "cpu_event", "event": "skipped"})
        logs.append(f"目标 CPU 筛选只对 E2 形状生效，当前形状 {shape} 不做 CPU 核对，抢到即留。")
        filtering = False
    calls.append({"call": "pasted_keys_file",
                  "present": bool(strip(params.get("public_keys")))})
    combined = inp.get("combined_keys_file") or params.get("ssh_keys_file")
    hook = inp.get("hook")
    eff_target = target
    if filtering and not inp.get("boot_guard"):
        calls.append({"call": "cpu_event", "event": "unavailable"})
        logs.append("未配置 guard 密钥，CPU 筛选未生效，抢到即留。")
        eff_target, hook = None, None
    grab = {"call": "grabber_run", "compartment": inp.get("compartment"),
            "ad": params.get("ad"), "shape": shape, "image": params.get("image"),
            "subnet": params.get("subnet"), "name": params.get("name"),
            "boot_gb": params.get("boot_gb") or params.get("boot") or 47,
            "keys_file": combined, "target_cpu": eff_target if filtering else None,
            "event": filtering, "stop": True,
            "ocpus": params.get("ocpus") or None,
            "memory_gb": params.get("memory_gb") or params.get("memory") or None,
            "assign_public_ip": params.get("assign_public_ip", True),
            "ipv6": params.get("ipv6", False),
            "user_script_present": bool(params.get("user_script_present")),
            "min_delay": params.get("min_delay") or None,
            "max_delay": params.get("max_delay") or None,
            "reserved_ip": params.get("reserved_ip"),
            "create_reserved": params.get("create_reserved", False),
            "hook": bool(hook) if filtering else False}
    calls.append(grab)
    if filtering and hook:
        calls.append({"call": "set_hook"})
    st = stage(inp)
    exc = err_text(inp, "未知错误")
    result = d(inp.get("result"))
    successes = inp.get("successes")
    if spec and isinstance(successes, dict):
        calls.append({"call": "sign_grab_spec"})
        calls.append({"call": "update_task", "fields": {"grab_spec": True}})
    if st == "cancelled":
        logs.append("抢机已取消。")
        return {"ok": True, "status": "cancelled", "params": params,
                "cpu_unverified": cpu_unverified, "filtering": filtering,
                "logs": logs, "calls": calls}
    if st == "quota":
        logs.append(f"配额不足，停止抢机：{exc}")
        calls.append({"call": "notify_grab_failure", "reason": exc})
        return {"ok": True, "status": "failed", "reason": exc, "params": params,
                "cpu_unverified": cpu_unverified, "filtering": filtering,
                "logs": logs, "calls": calls}
    if st == "other":
        reason = exc
        code = inp.get("code") or oci_error_code({"raw": exc})["code"]
        if code: reason += f"（OCI 错误码：{code}）"
        logs.append(f"抢机失败：{reason}")
        calls.append({"call": "notify_grab_failure", "reason": reason})
        return {"ok": True, "status": "failed", "reason": reason, "params": params,
                "cpu_unverified": cpu_unverified, "filtering": filtering,
                "logs": logs, "calls": calls}
    if inp.get("stop_set"):
        logs.append("抢机已取消。")
        return {"ok": True, "status": "cancelled", "params": params,
                "cpu_unverified": cpu_unverified, "filtering": filtering,
                "logs": logs, "calls": calls}
    if inp.get("progress_error"):
        logs.append(f"抢机进度保存失败：{s(inp['progress_error'])}")
    logs.append(completion_log(result))
    calls.append({"call": "set_result", "result": result})
    calls.append({"call": "set_status", "status": "done"})
    calls.append({"call": "clear_cache", "kinds": ["cloud", "quota"]})
    notify_params = copy.deepcopy(params)
    notify_params["cpu_unverified"] = cpu_unverified
    calls.append({"call": "notify_grab_success", "params": notify_params,
                  "result": result})
    return {"ok": True, "status": "done", "result": result, "params": params,
            "cpu_unverified": cpu_unverified, "filtering": filtering,
            "logs": logs, "calls": calls}

def start_grab(inp):
    params = copy.deepcopy(d(inp.get("params")))
    if stage(inp) == "value":
        return err(err_text(inp, "镜像区域不一致"), calls=[])
    resolved = inp.get("resolved") or params.get("image")
    if resolved: params["image"] = resolved
    name = s(params.get("name") or "?")
    shape = s(params.get("shape") or "?")
    detail = f"抢机：{name}（{shape}）"
    prefix = strip(inp.get("prefix"))
    if prefix: detail = f"{prefix}：{detail}"
    short = shape.replace("VM.Standard.", "")
    region_label = s(inp.get("region_label") or "")
    label = f"{short}（{region_label}）· {name}" if region_label else f"{short} · {name}"
    task_id = s(inp.get("task_id") or "task-1")
    calls = [{"call": "resolve_grab_image", "image": params.get("image")},
             {"call": "validate_image_region", "region": params.get("region")},
             {"call": "create_task", "kind": "grab", "detail": detail, "label": label},
             {"call": "start_thread", "daemon": True, "target": "run_grabber"}]
    return {"ok": True, "task_id": task_id, "detail": detail, "label": label,
            "params": params, "calls": calls}

def resume_notify(inp):
    spec, notify = d(inp.get("spec")), d(inp.get("notify"))
    logs, calls = [], [{"call": "resolve_credentials"}]
    if stage(inp) == "value" or inp.get("resolve_error"):
        exc = s(inp.get("resolve_error") or err_text(inp, "未知错误"))
        logs.append(f"恢复抢机通知凭据解析失败：{exc}")
        notify = d(spec.get("notify"))
    out = dict(notify)
    out["token_present"] = bool(notify.get("token_present"))
    return {"ok": True, "notify": out, "token_present": out["token_present"],
            "logs": logs, "calls": calls}

def relaunch_grab(inp):
    record, spec = d(inp.get("record")), d(inp.get("spec"))
    params = d(inp.get("params") or spec.get("params"))
    base = {"profile": s(params.get("profile") or "DEFAULT"),
            "region": s(params.get("region") or "ap-singapore-1")}
    if not inp.get("verified", True):
        msg = "重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。"
        return {"ok": True, "status": "failed", **base, "logs": [msg],
                "calls": [{"call": "attach_task", "status": "failed"}]}
    if stage(inp) == "value" or inp.get("resolve_error"):
        exc = s(inp.get("resolve_error") or err_text(inp, "未知错误"))
        msg = f"重启后恢复抢机失败：{exc}"
        return {"ok": True, "status": "failed", **base, "logs": [msg],
                "calls": [{"call": "attach_task", "status": "failed"}]}
    if stage(inp) == "cli" or inp.get("cli_error"):
        exc = s(inp.get("cli_error") or err_text(inp, "未知错误"))
        msg = f"重启后恢复抢机失败：建 OCI 客户端失败：{exc}"
        return {"ok": True, "status": "failed", **base, "logs": [msg],
                "calls": [{"call": "attach_task", "status": "failed"}]}
    notify = d(inp.get("notify") or spec.get("notify"))
    calls = [{"call": "attach_task", "status": "running"},
             {"call": "start_thread", "daemon": True, "target": "run_grabber",
              "resume": True}]
    return {"ok": True, "status": "running", **base,
            "task_id": s(inp.get("task_id") or record.get("id") or "task-1"),
            "token_present": bool(notify.get("token_present")),
            "logs": ["🔄 重启后恢复抢机"], "calls": calls}

def finish_resumed_grab(inp):
    spec = d(inp.get("spec"))
    params = d(spec.get("params"))
    successes = lst(inp.get("successes"))
    result = d(successes[0]) if successes else {}
    logs = [completion_log(result) + "（服务重启后恢复，抢机已完成）"]
    calls = [{"call": "set_result", "result": result},
             {"call": "set_status", "status": "done"},
             {"call": "background_cli", "profile": s(params.get("profile") or "DEFAULT"),
              "region": s(params.get("region") or "ap-singapore-1")}]
    if stage(inp) == "cli" or inp.get("cli_error"):
        logs.append(f"恢复抢机通知客户端创建失败：{s(inp.get('cli_error') or err_text(inp, '未知错误'))}")
    calls.append({"call": "start_thread", "daemon": True,
                  "target": "notify_grab_success"})
    return {"ok": True, "status": "done", "result": result, "params": params,
            "logs": logs, "calls": calls}

def acquire_resume_lock(inp):
    if inp.get("fd") is not None:
        return {"ok": True, "locked": True, "fd": inp["fd"], "logs": [], "calls": []}
    path = s(inp.get("path") or "")
    dirname = path.rsplit("/", 1)[0] if "/" in path else ""
    lock_path = (dirname + "/.grab_resume.lock") if dirname else ".grab_resume.lock"
    calls = [{"call": "open_lock", "path": lock_path, "flags": "RDWR|CREAT",
              "mode": 0o600}]
    if inp.get("open_error") or stage(inp) == "os":
        return {"ok": True, "locked": False, "fd": None, "lock_path": lock_path,
                "logs": [f"抢机恢复锁打开失败：{s(inp.get('open_error') or err_text(inp, '未知错误'))}"],
                "calls": calls}
    calls.append({"call": "flock", "path": lock_path, "mode": "EX|NB"})
    if inp.get("flock_error"):
        calls.append({"call": "close_fd"})
        return {"ok": True, "locked": False, "fd": None, "lock_path": lock_path,
                "logs": [], "calls": calls}
    return {"ok": True, "locked": True, "fd": inp.get("new_fd") or 3,
            "lock_path": lock_path, "logs": [], "calls": calls}

def resume_grabs(inp):
    logs, calls, actions = [], [], []
    registry = s(inp.get("registry") or "TASKS")
    if not inp.get("path"):
        calls.append({"call": "recover_tasks", "registry": registry})
    if not inp.get("lock", True):
        logs.append("抢机恢复锁已被占用，跳过本次恢复。")
        return {"ok": True, "locked": False, "resumable": 0, "actions": actions,
                "logs": logs, "calls": calls}
    if stage(inp) == "migrate" or inp.get("migrate_error"):
        logs.append(f"抢机规格迁移失败：{s(inp.get('migrate_error') or err_text(inp, '未知错误'))}")
    verified_map = d(inp.get("verified_map"))
    successes_map = d(inp.get("successes_map"))
    relaunch_ids = []
    for rec in lst(inp.get("records")):
        rec = d(rec)
        if s(rec.get("origin") or "web") != "web": continue
        if s(rec.get("kind")) != "grab": continue
        if s(rec.get("status")) not in ("pending", "running"): continue
        spec = rec.get("spec")
        if not isinstance(spec, dict) or not isinstance(spec.get("params"), dict):
            continue
        rid = s(rec.get("id") or "")
        verified = verified_map.get(rid, inp.get("verified", True))
        if not verified:
            logs.append("重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。")
            calls.append({"call": "attach_task", "id": rid, "status": "failed"})
            actions.append({"id": rid, "action": "failed"})
            continue
        params = d(spec.get("params"))
        count = params.get("count") or 1
        successes = lst(successes_map.get(rid))
        if len(successes) >= count:
            actions.append({"id": rid, "action": "finish"})
            calls.append({"call": "finish_resumed_grab", "id": rid})
        else:
            actions.append({"id": rid, "action": "relaunch"})
            relaunch_ids.append(rid)
    calls.append({"call": "recover_tasks", "registry": registry,
                  "keep": relaunch_ids})
    for rid in relaunch_ids:
        calls.append({"call": "relaunch_grab", "id": rid})
    return {"ok": True, "locked": True, "resumable": len(actions),
            "actions": actions, "relaunch_ids": relaunch_ids,
            "logs": logs, "calls": calls}

OPS = {
    "notify_grab_success": notify_grab_success,
    "notify_grab_failure": notify_grab_failure,
    "oci_error_code": oci_error_code,
    "pasted_keys_file": pasted_keys_file,
    "run_grabber": run_grabber,
    "start_grab": start_grab,
    "resume_notify": resume_notify,
    "relaunch_grab": relaunch_grab,
    "finish_resumed_grab": finish_resumed_grab,
    "acquire_resume_lock": acquire_resume_lock,
    "resume_grabs": resume_grabs,
}
