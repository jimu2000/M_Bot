"""Batch82 pure spec: web/tasks first half (VERSION 3.42 reconstruction).
Synthetic only; credentials as presence flags, fake signing key only."""
import copy, hashlib, hmac, json

SUPPORT = [
    {"name": "vps_security_guard", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard"},
    {"name": "vps_security_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard.sh"},
    {"name": "traffic_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/traffic_guard.sh"},
    {"name": "bark_notify.sh", "mode": 0o700, "remote": "/usr/local/bin/bark_notify.sh"},
    {"name": "security_guard.conf", "mode": 0o700, "remote": "/usr/local/bin/security_guard.conf"},
]
KEY_PREFIXES = ["ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
                "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com"]
BLOCKED_PREFIXES = ["/etc/", "/proc/", "/sys/", "/dev/", "/boot/"]
PLAN_DEFAULTS = {"shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory_gb": 6,
                 "boot_gb": 47, "ssh_keys_file": "", "region": "",
                 "compartment": "ocid1.compartment.oc1..xxxxxxxx"}
CUTOFF = 1795968000
DD_DISABLED = "DD 已暂停维护，请勿使用"

def s(v): return v if isinstance(v, str) else ("" if v is None else str(v))
def strip(v): return s(v).strip()
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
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
def repr_s(v): return "'" + s(v).replace("\\", "\\\\").replace("'", "\\'") + "'"

# --- plans signing ---
def canonical(plans):
    return json.dumps(plans, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
def signing_key(inp):
    if inp.get("key_present") is False: return None
    k = inp.get("key")
    return k if isinstance(k, str) and k else "fake-signing-key"
def plans_signature(inp):
    plans = inp.get("plans")
    if not isinstance(plans, list): plans = []
    key = signing_key(inp)
    canon = canonical(plans)
    sig = None
    if key is not None:
        sig = hmac.new(key.encode(), canon.encode(), hashlib.sha256).hexdigest()
    return {"ok": True, "canonical": canon, "signature": sig,
            "key_present": key is not None}
def sign_plans_envelope(inp):
    plans = inp.get("plans")
    if not isinstance(plans, list): plans = []
    sig = plans_signature({**inp, "plans": plans})["signature"]
    return {"ok": True, "envelope": {"version": 1, "plans": copy.deepcopy(plans),
                                     "signature": sig}}
def verify_plans_envelope(inp):
    data = inp.get("data", inp.get("envelope"))
    if not isinstance(data, dict):
        return {"ok": True, "valid": False, "reason": "not_dict"}
    if data.get("version") != 1:
        return {"ok": True, "valid": False, "reason": "bad_version"}
    if not isinstance(data.get("plans"), list):
        return {"ok": True, "valid": False, "reason": "bad_plans"}
    sig = data.get("signature")
    if not isinstance(sig, str) or not sig:
        return {"ok": True, "valid": False, "reason": "bad_signature"}
    expected = inp.get("expected")
    if not isinstance(expected, str) or not expected:
        expected = plans_signature({**inp, "plans": data["plans"]})["signature"]
    valid = expected is not None and hmac.compare_digest(sig, expected)
    return {"ok": True, "valid": bool(valid),
            "reason": None if valid else "mismatch"}

def valid_key_line(line, valid_map=None):
    if isinstance(valid_map, dict) and line in valid_map:
        return bool(valid_map[line])
    parts = line.split()
    return len(parts) >= 2 and parts[0] in KEY_PREFIXES and len(parts[1]) >= 8

def validate_keys_file(inp):
    path = strip(inp.get("path"))
    if not path:
        return err("抢机计划的 ssh_keys_file 不能为空")
    if not path.endswith(".pub"):
        return err(f"抢机计划的 ssh_keys_file 必须是 .pub 公钥文件路径：{repr_s(path)}")
    resolved = strip(inp.get("resolved")) or path
    if "/.oci/" in resolved or resolved.endswith("/.oci"):
        return err(f"抢机计划的 ssh_keys_file 不能指向 OCI 配置目录下的文件：{repr_s(resolved)}")
    for p in BLOCKED_PREFIXES:
        if resolved == p.rstrip("/") or resolved.startswith(p):
            return err(f"抢机计划的 ssh_keys_file 不在允许的路径下：{repr_s(resolved)}")
    if not inp.get("require", True):
        return {"ok": True, "path": path, "resolved": resolved, "keys": [],
                "checked": False}
    if not inp.get("exists", True):
        return err(f"抢机计划的 ssh_keys_file 不存在或不是文件：{repr_s(resolved)}")
    size = inp.get("size")
    if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 65536:
        return err(f"抢机计划的 ssh_keys_file 过大（超过 64KB）：{repr_s(resolved)}")
    if stage(inp) == "os" or inp.get("read_error"):
        return err(f"抢机计划的 ssh_keys_file 无法读取：{repr_s(resolved)}")
    lines = lst(inp.get("lines"))
    keys = []
    line_errors = d(inp.get("line_errors"))
    for i, raw in enumerate(lines, 1):
        line = strip(raw)
        if not line: continue
        exc = line_errors.get(str(i), line_errors.get(i))
        if exc:
            return err(f"抢机计划的 ssh_keys_file 第 {i} 行不是有效的 SSH 公钥：{s(exc)}")
        if not valid_key_line(line, inp.get("valid_map")):
            return err(f"抢机计划的 ssh_keys_file 第 {i} 行不是有效的 SSH 公钥："
                       "不支持的公钥类型或格式")
        keys.append(line)
    if not keys:
        return err("抢机计划的 ssh_keys_file 内容不是有效的 SSH 公钥（文件为空）")
    return {"ok": True, "path": path, "resolved": resolved, "keys": keys,
            "checked": True}

# --- task registry ---
def public(rec):
    if not isinstance(rec, dict): return None
    return {k: copy.deepcopy(v) for k, v in rec.items()
            if k != "stop_event" and not k.startswith("_")}
def task_registry_init(inp):
    return {"ok": True, "file": inp.get("file") or None, "stop_events": {},
            "records": [], "call": ["lock"]}
def tasks_file_path(inp):
    return {"ok": True, "file": inp.get("file") or inp.get("store_path") or None}
def recover_tasks(inp):
    return {"ok": True, "file": inp.get("file") or inp.get("store_path") or None,
            "call": ["recover:web"]}
def create_task(inp):
    rec = d(inp.get("record"))
    task = {
        "id": rec.get("id", inp.get("task_id", inp.get("id", "task-1"))),
        "kind": rec.get("kind", inp.get("kind", "")),
        "detail": rec.get("detail", inp.get("detail", "")),
        "label": rec.get("label", inp.get("label", "")),
        "status": rec.get("status", "pending"),
        "log": copy.deepcopy(rec.get("log", [])),
        "result": copy.deepcopy(rec.get("result")),
    }
    return {"ok": True, "task": task, "id": task["id"],
            "call": ["create:web", "stop_event"]}
def get_task(inp):
    rec = inp.get("record")
    return {"ok": True, "task": public(rec) if isinstance(rec, dict) else None}
def list_tasks(inp):
    return {"ok": True, "tasks": [public(r) for r in lst(inp.get("records"))
                                  if isinstance(r, dict)]}
def attach_stop_event(inp):
    if inp.get("has_stop"):
        return {"ok": True, "attached": True, "stop_event": True}
    if not isinstance(inp.get("record"), dict):
        return {"ok": True, "attached": False, "stop_event": False}
    return {"ok": True, "attached": True, "stop_event": True}
def get_stop_event(inp):
    events = d(inp.get("events"))
    tid = inp.get("id")
    return {"ok": True, "id": tid,
            "stop_event": bool(events.get(tid)) if tid is not None else False}
def update_task(inp):
    rec = inp.get("record")
    if stage(inp) == "os" or inp.get("error"):
        return {"ok": True, "task": None, "warning": err_text(inp, "os error")}
    if not isinstance(rec, dict):
        return {"ok": True, "task": None, "warning": None}
    task = public(rec)
    for k, v in d(inp.get("fields")).items():
        task[k] = copy.deepcopy(v)
    return {"ok": True, "task": task, "warning": None}
def _set_field(inp, field):
    rec = inp.get("record")
    if not isinstance(rec, dict):
        return {"ok": True, "updated": False, "task": None}
    task = public(rec)
    if field == "log":
        log = task.get("log") if isinstance(task.get("log"), list) else []
        log = list(log) + [copy.deepcopy(inp.get("value"))]
        task["log"] = log
    else:
        task[field] = copy.deepcopy(inp.get("value"))
    return {"ok": True, "updated": True, "task": task}
def append_task_log(inp): return _set_field(inp, "log")
def set_task_status(inp): return _set_field(inp, "status")
def set_task_result(inp): return _set_field(inp, "result")
def cancel_task(inp):
    rec = inp.get("record")
    if inp.get("has_stop"):
        if not isinstance(rec, dict) or rec.get("status") not in ("pending", "running"):
            return {"ok": True, "cancelled": False,
                    "task": public(rec) if isinstance(rec, dict) else None}
        task = public(rec); task["status"] = "cancelled"
        log = task.get("log") if isinstance(task.get("log"), list) else []
        task["log"] = list(log) + ["任务已取消。"]
        return {"ok": True, "cancelled": True, "task": task}
    return {"ok": True, "cancelled": bool(inp.get("request_result")),
            "task": public(rec) if isinstance(rec, dict) else None,
            "call": ["request_cancel"]}
def delete_task(inp):
    rec = inp.get("record")
    if not isinstance(rec, dict):
        return {"ok": True, "deleted": False}
    if rec.get("status") in ("pending", "running"):
        return {"ok": True, "deleted": False}
    return {"ok": True, "deleted": bool(inp.get("delete_result", True)),
            "call": ["pop", "delete"]}
def reset_tasks(inp):
    return {"ok": True, "stop_events": {}, "records": [],
            "call": ["stop_clear", "records_clear"]}

# --- guard keys / dd payload ---
def identity(key):
    parts = strip(key).split()
    return " ".join(parts[:2]) if len(parts) >= 2 else strip(key)
def guard_keys(inp):
    if inp.get("error") or stage(inp) == "os":
        return {"ok": True, "keys": []}
    pub = strip(inp.get("pub", inp.get("guard")))
    return {"ok": True, "keys": [pub] if pub else []}
def guard_from_payload(inp):
    user_ids = {identity(k) for k in lst(inp.get("user_keys"))}
    for ident in lst(inp.get("identities")):
        user_ids.add(s(ident))
    guard = [strip(k) for k in lst(inp.get("keys"))
             if strip(k) and identity(k) not in user_ids]
    return {"ok": True, "guard_keys": guard}
def dd_payload(inp):
    warnings = []
    files = []
    if inp.get("install", True):
        existing = inp.get("existing")
        for f in SUPPORT:
            if existing is None or f["name"] in lst(existing):
                files.append({**f, "content_present": True})
    bark = d(inp.get("bark"))
    if inp.get("bark_error"):
        bark = {}
    if bark.get("key_present") and bark.get("server") and bark.get("device"):
        files.append({"name": "bark_traffic.conf", "mode": 0o600,
                      "remote": "/root/bark_traffic.conf", "content_present": True})
        files.append({"name": "bark_enc.conf", "mode": 0o600,
                      "remote": "/root/bark_enc.conf", "content_present": True})
    user_keys = []
    guard = None
    if inp.get("guard_error"):
        warnings.append("guard 公钥读取失败，已忽略")
    else:
        g = strip(inp.get("guard"))
        if g:
            if inp.get("guard_valid", True) and valid_key_line(g, inp.get("valid_map")):
                guard = g
            else:
                warnings.append("guard 公钥校验失败，已忽略")
    if inp.get("file_error") or stage(inp) == "os":
        warnings.append("ssh_keys_file 读取失败，已忽略")
    else:
        invalid = 0
        for raw in lst(inp.get("file_lines")):
            line = strip(raw)
            if not line or line.startswith("#"): continue
            if valid_key_line(line, inp.get("valid_map")):
                user_keys.append(line)
            else:
                invalid += 1
        if invalid:
            warnings.append(f"ssh_keys_file 有 {invalid} 行不是有效的 SSH 公钥，已忽略")
    for raw in lst(inp.get("public_keys")):
        line = strip(raw)
        if not line: continue
        if valid_key_line(line, inp.get("valid_map")):
            user_keys.append(line)
        else:
            warnings.append("有一条公钥校验失败，已忽略")
    if guard:
        gid = identity(guard)
        user_keys = [k for k in user_keys if identity(k) != gid]
    seen, deduped_user = set(), []
    for k in user_keys:
        if identity(k) not in seen:
            seen.add(identity(k)); deduped_user.append(k)
    keys = ([guard] if guard else []) + deduped_user
    parts = []
    sec = strip(inp.get("security_script")) if inp.get("install", True) else ""
    if sec: parts.append(sec.rstrip("\n"))
    user_script = strip(inp.get("user_script"))
    if user_script: parts.append(user_script)
    return {"ok": True, "files": files, "combined_script": "\n\n".join(parts),
            "keys": keys, "user_keys": deduped_user, "guard": guard,
            "warnings": warnings}

# --- image / port / firewall ---
def image_region(inp):
    iid = inp.get("id", inp.get("image_id"))
    region = None
    if isinstance(iid, str):
        parts = iid.split(".")
        if len(parts) >= 4 and parts[0] == "ocid1" and parts[1] == "image" \
                and parts[2] == "oc1" and parts[3]:
            region = parts[3].lower()
    return {"ok": True, "region": region}
def validate_image_region(inp):
    img = image_region(inp)["region"]
    expected = strip(inp.get("region")).lower()
    if img and expected and img != expected:
        return err(f"镜像是 {img} 区的，与所选区域 {expected} 不一致："
                   f"请用 {expected} 区的镜像 OCID，或切到 {img} 区的账号/区域再创建。")
    return {"ok": True, "region": img, "expected": expected or None}
def resolve_grab_image(inp):
    iid = inp.get("id", inp.get("image_id"))
    arch = None
    if isinstance(iid, str):
        if iid.endswith("-aarch64"): arch = "aarch64"
        elif iid.endswith("-x86"): arch = "x86_64"
    if arch is None:
        return {"ok": True, "image_id": iid if isinstance(iid, str) else None,
                "arch": None}
    region = strip(inp.get("cli_region", inp.get("region"))).lower()
    if not region or not inp.get("compartment", True) \
            or inp.get("callable") is False:
        return {"ok": True, "image_id": None, "arch": arch}
    table = d(inp.get("table"))
    table_id = table.get(arch) or ""
    if table_id and image_region({"id": table_id})["region"] == region:
        return {"ok": True, "image_id": table_id, "arch": arch}
    resolved = inp.get("resolved")
    return {"ok": True, "image_id": resolved if resolved else (table_id or None),
            "arch": arch}
def effective_dd_port(inp):
    params = d(inp.get("params"))
    if not params.get("dd", inp.get("dd")):
        return {"ok": True, "port": 22}
    if inp.get("error"):
        return {"ok": True, "port": 16789}
    normalized = inp.get("normalized", params.get("port"))
    return {"ok": True, "port": normalized if isinstance(normalized, int)
            and not isinstance(normalized, bool) else 16789}
def sync_ssh_firewall(inp):
    if not inp.get("cli_present", True) or not inp.get("id"):
        return {"ok": True, "result": None, "line": None}
    if inp.get("error") or stage(inp) in ("value", "os"):
        return {"ok": True, "result": None,
                "warning": err_text(inp, "sync failed"), "line": None}
    result = d(inp.get("result"))
    new = inp.get("new")
    status = result.get("status") or "ok"
    removed = result.get("removed") or 0
    skipped = lst(result.get("skipped"))
    line = (f"OCI 防火墙 SSH 端口同步：目标 {new}，状态 {status}，"
            f"清理旧规则 {removed} 条")
    if skipped:
        line += f"，{len(skipped)} 层已全放通、跳过"
    if result.get("warning"):
        line += f"；{s(result['warning'])}"
    return {"ok": True, "result": copy.deepcopy(result), "line": line,
            "log": line if inp.get("log", True) else None}
def running_blocking_task(inp):
    kinds = lst(inp.get("kinds")) or ["dd", "change-ip"]
    tid = inp.get("id")
    for t in lst(inp.get("tasks")):
        if not isinstance(t, dict): continue
        if t.get("kind") not in kinds: continue
        if t.get("status") not in ("pending", "running"): continue
        hay = s(t.get("detail")) + " " + s(t.get("label"))
        if tid and s(tid) in hay:
            return {"ok": True, "blocking": {"kind": t.get("kind"),
                                             "id": t.get("id")}}
    return {"ok": True, "blocking": None}

def start_dd(inp):
    if not inp.get("enabled", True):
        return err(DD_DISABLED, status=400)
    ip = inp.get("ip")
    if not ip and inp.get("ip_error"):
        ip = None
    if not inp.get("configured", True):
        return err("受保护实例名单未配置（MBOT_PROTECTED_DD_IPS），一键 DD 已拒绝执行；"
                   "请在服务端配置受保护实例 IP，确无受保护实例时填 none 后重试",
                   status=400)
    if ip and inp.get("protected"):
        return err("该实例是受保护实例（面板本机 / 哨兵），绝不能 DD", status=403)
    if not ip:
        return err("实例暂无公网 IP，无法 DD", status=400)
    state = inp.get("state")
    if state and state != "RUNNING":
        return err(f"实例未运行（{state}），无法 DD", status=400)
    blocking = inp.get("blocking")
    if blocking:
        kind = d(blocking).get("kind", "dd") if isinstance(blocking, dict) else "dd"
        label = "DD" if kind in ("dd", "", None) else "换 IP"
        return err(f"这台实例正在跑{label}任务，请等任务结束后再 DD", status=409)
    if not inp.get("password_present") and not inp.get("stored_present"):
        return err("凭据库里没有这台的 root 密码，请填写当前 root 密码", status=400)
    if inp.get("password_error"):
        return err(f"root 密码不符合 DD 要求：{err_text(inp, s(inp['password_error']))}",
                   status=400)
    recorded = inp.get("recorded")
    trigger = recorded if isinstance(recorded, int) and not isinstance(recorded, bool) else 22
    new_port = recorded if isinstance(recorded, int) and not isinstance(recorded, bool) else 16789
    name = s(inp.get("name")) or s(inp.get("id"))
    shape = s(inp.get("shape"))
    expected = "约 10 分钟" if "A1" in shape else "约 20 分钟"
    log = [f"一键 DD 已开始：{name}（{ip}），Debian 13，密码登录保持开启，IPv6 关闭，"
           f"guard 公钥已添加，SSH 端口 {new_port}，预计{expected}"
           "（ARM 约 10 分钟 / AMD 约 20 分钟）。"]
    events = d(inp.get("events"))
    outcome = events.get("outcome", inp.get("outcome", "done"))
    actual = events.get("actual_port", inp.get("actual_port")) or new_port
    payload = d(inp.get("payload"))
    result = {"id": inp.get("id"), "name": name, "ip": ip, "port": actual}
    call = ["create:dd", "start_dd"]
    if outcome == "cancelled":
        status = "cancelled"; log.append("任务已取消。")
    elif outcome in ("timeout", "init_failed", "trigger", "host"):
        status = "failed"
        log.append(events.get("message") or "❌ DD 初始化失败")
        call += ["notify:dual", "schedule"]
    else:
        status = "done"
        if events.get("save_error"):
            log.append(f"root 密码保存失败：{s(events['save_error'])}")
        log.append("✅ 初始化完成")
        call += ["delete_os", "sync_firewall", "save_password",
                 "notify:dual", "schedule"]
    task = {"id": inp.get("task_id", "task-1"), "kind": "dd",
            "detail": f"实例 {name} 一键 DD 到 Debian 13",
            "label": f"DD · {inp.get('id')}", "status": status,
            "log": log, "result": result}
    return {"ok": True, "task": task, "id": task["id"], "status": status,
            "result": result, "log": log, "trigger_port": trigger,
            "new_port": new_port, "expected": expected,
            "payload_keys": sorted(payload.keys()), "call": call,
            "notify": {"token_present": bool(inp.get("token_present")),
                       "chat": inp.get("chat"), "lang": inp.get("lang") or "zh",
                       "password_present": True,
                       "init": outcome == "done"}}

def tasks_constants(inp):
    return {"ok": True, "version": 1, "plan_defaults": dict(PLAN_DEFAULTS),
            "shapes": ["VM.Standard.E2.1.Micro", "VM.Standard.A1.Flex"],
            "max_ocpus": 4, "max_memory_gb": 24, "sync_interval": 60,
            "cutoff": CUTOFF, "blocked_prefixes": list(BLOCKED_PREFIXES),
            "key_prefixes": list(KEY_PREFIXES),
            "placeholder_suffixes": ["-aarch64", "-x86"],
            "dd_disabled_message": DD_DISABLED,
            "support": [dict(x) for x in SUPPORT]}

OPS = {
    "plans_signature": plans_signature,
    "sign_plans_envelope": sign_plans_envelope,
    "verify_plans_envelope": verify_plans_envelope,
    "validate_keys_file": validate_keys_file,
    "task_registry_init": task_registry_init,
    "tasks_file_path": tasks_file_path,
    "recover_tasks": recover_tasks,
    "create_task": create_task,
    "get_task": get_task,
    "list_tasks": list_tasks,
    "attach_stop_event": attach_stop_event,
    "get_stop_event": get_stop_event,
    "update_task": update_task,
    "append_task_log": append_task_log,
    "set_task_status": set_task_status,
    "set_task_result": set_task_result,
    "cancel_task": cancel_task,
    "delete_task": delete_task,
    "reset_tasks": reset_tasks,
    "guard_keys": guard_keys,
    "guard_from_payload": guard_from_payload,
    "dd_payload": dd_payload,
    "image_region": image_region,
    "validate_image_region": validate_image_region,
    "resolve_grab_image": resolve_grab_image,
    "effective_dd_port": effective_dd_port,
    "sync_ssh_firewall": sync_ssh_firewall,
    "running_blocking_task": running_blocking_task,
    "start_dd": start_dd,
    "tasks_constants": tasks_constants,
}
