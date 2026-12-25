"""Batch63 pure spec: web/routes/boot_shrink (VERSION 3.42).

Synthetic instance/volume/backup only; password presence only.
"""
BACKUP_NOTE = "备份是安全网，只有开机验证通过后才删，验证没通过不删。"
ID_FIELDS = ["new_volume_id", "old_volume_id", "backup_id",
             "helper_instance_id"]
TARGET_ERR = "target_size_gb 必须是正整数（GB）"


def truthy(v):
    return bool(v)


def s(v):
    return v if isinstance(v, str) else ""


def strip(v):
    return v.strip() if isinstance(v, str) else ""


def d(v):
    return v if isinstance(v, dict) else {}


def first(obj, keys):
    for k in keys:
        if k in obj and obj[k] is not None:
            return obj[k]
    return None


def unwrap(v):
    if isinstance(v, dict):
        return d(v.get("data") or v)
    return {}


def name_of(obj, fallback_id):
    name = first(obj, ["display-name", "display_name", "name"])
    if truthy(name):
        return name
    fid = fallback_id if isinstance(fallback_id, str) else ""
    return fid[-4:] if fid else ""


def state_of(obj):
    raw = first(obj, ["lifecycle-state", "lifecycle_state", "state"])
    return raw.upper() if isinstance(raw, str) else ""


def size_of(obj):
    return first(obj, ["size-in-gbs", "size_in_gbs", "size"])


def num_eq(a, b):
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return a == b


def num_lt(a, b):
    try:
        return float(a) < float(b)
    except (TypeError, ValueError):
        return False


def fmt_num(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def parse_target_value(value):
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def parse_target(inp):
    n = parse_target_value(inp.get("value"))
    return [True, n] if n is not None else [False, TARGET_ERR]


def safe_public_ip(inp):
    return None if truthy(inp.get("error")) else inp.get("ip")


def resolve_inputs(inp):
    detail = unwrap(inp.get("detail"))
    backup = unwrap(inp.get("backup"))
    old = unwrap(inp.get("old"))
    new = unwrap(inp.get("new"))
    helper = unwrap(inp.get("helper"))
    target = inp.get("target")
    inst_name = name_of(detail, inp.get("instance_id"))
    state = state_of(detail)
    if truthy(inp.get("require_stopped")) and state != "STOPPED":
        if state == "RUNNING":
            return [False, "实例当前正在运行，请先停止实例再缩容启动盘"]
        return [False, f"实例当前状态是 {state or '未知'}，"
                       "只有已停止的实例才能缩容启动盘"]
    backup_raw = first(backup, ["lifecycle-state", "lifecycle_state",
                                "state"])
    backup_state = backup_raw.upper() if isinstance(backup_raw, str) else ""
    if backup_state != "AVAILABLE":
        shown = backup_raw if truthy(backup_raw) else "未知"
        return [False, f"备份当前状态是 {shown}，"
                       "只有 AVAILABLE 状态的备份才能缩容"]
    old_size, new_size = size_of(old), size_of(new)
    if old_size is None:
        return [False, "查不到旧启动盘的大小"]
    if new_size is None:
        return [False, "查不到新启动盘的大小"]
    if not num_eq(new_size, target):
        return [False, f"新启动盘实际大小是 {fmt_num(new_size)}GB，"
                       f"与目标大小 {fmt_num(target)}GB 不符"]
    if not num_lt(new_size, old_size):
        return [False, f"新启动盘 {fmt_num(new_size)}GB 不比旧启动盘 "
                       f"{fmt_num(old_size)}GB 小，无法缩容"]
    helper_name = name_of(helper, inp.get("helper_id"))
    helper_state = state_of(helper)
    if helper_state != "RUNNING":
        return [False, f"辅助实例当前状态是 {helper_state or '未知'}，"
                       "只有运行中的实例才能作辅助机"]
    return [True, {
        "instance_name": inst_name, "state": state,
        "backup_name": name_of(backup, inp.get("backup_id")),
        "backup_state": backup_state, "backup_size_gb": size_of(backup),
        "old_volume": old, "new_volume": new,
        "old_size_gb": old_size, "new_size_gb": new_size,
        "helper_name": helper_name, "helper_state": helper_state,
    }]


def err(status, msg, **extra):
    out = {"status": status, "body": {"ok": False, "error": msg}}
    out.update(extra)
    return out


def oci_err(text, **extra):
    return err(502, f"<oci_error:{s(text)}>", **extra)


def resolved_dict(inp):
    r = inp.get("resolved")
    if isinstance(r, list) and len(r) >= 2:
        return r[1] if r[0] else None, (None if r[0] else r[1])
    return (r if isinstance(r, dict) else {}), None


def stage_error(inp, stages):
    stage = inp.get("error_stage")
    if stage in stages:
        if stage.endswith("_oci"):
            return oci_err(inp.get("error_text"))
        return err(400, s(inp.get("error_text")))
    return None


def check_ids(container):
    ids = {}
    for f in ID_FIELDS:
        v = strip(container.get(f))
        if not v:
            return None, err(400, f"{f} 不能为空")
        ids[f] = v
    return ids, None


def plan_route(inp):
    query = d(inp.get("query"))
    ids, bad = check_ids(query)
    if bad:
        return bad
    target = parse_target_value(query.get("target_size_gb"))
    if target is None:
        return err(400, TARGET_ERR)
    bad = stage_error(inp, {"resolve_value", "resolve_oci",
                            "total_value", "total_oci"})
    if bad:
        return bad
    resolved, rerr = resolved_dict(inp)
    if rerr is not None:
        return err(400, s(rerr))
    delete_old = query.get("delete_old", True)
    delete_backup = query.get("delete_backup", False)
    total = inp.get("total_now")
    try:
        total_after = float(total) - float(resolved.get("old_size_gb")) \
            if truthy(delete_old) else float(total)
        if total_after.is_integer():
            total_after = int(total_after)
    except (TypeError, ValueError):
        total_after = total
    return {"status": 200, "require_stopped": False, "call": {
        **ids, "target_size_gb": target}, "body": {
        "ok": True, "instance_id": inp.get("instance_id"),
        "instance_name": resolved.get("instance_name"),
        "state": resolved.get("state"),
        "old_size_gb": resolved.get("old_size_gb"),
        "new_size_gb": resolved.get("new_size_gb"),
        "helper_name": resolved.get("helper_name"),
        "backup_name": resolved.get("backup_name") or ids["backup_id"],
        "backup_state": resolved.get("backup_state"),
        "backup_size_gb": resolved.get("backup_size_gb"),
        "delete_old": truthy(delete_old),
        "delete_backup": truthy(delete_backup),
        "backup_note": BACKUP_NOTE,
        "singapore_total_after_gb": total_after}}


def shrink_route(inp):
    body = d(inp.get("body"))
    if not truthy(body.get("confirm")):
        return err(400, "请确认缩容（confirm=true）")
    ids, bad = check_ids(body)
    if bad:
        return bad
    target = body.get("target_size_gb")
    if isinstance(target, bool) or not isinstance(target, int) \
            or target <= 0:
        return err(400, TARGET_ERR)
    bad = stage_error(inp, {"resolve_value", "resolve_oci"})
    if bad:
        return bad
    resolved, rerr = resolved_dict(inp)
    if rerr is not None:
        return err(400, s(rerr))
    helper_ip = inp.get("helper_ip")
    if not truthy(helper_ip):
        return err(502, "辅助实例暂无公网 IP，无法直连 SSH")
    guard = strip(inp.get("guard_key"))
    key_present = bool(guard)
    key_source = "guard_key" if guard else None
    if not guard and truthy(inp.get("key_exists")):
        key_present, key_source = True, "/root/.ssh/rbot_guard"
    password_present = truthy(inp.get("password_present"))
    if not password_present and not key_present:
        return err(400, "需先保存辅助实例的 root 密码或配置守护密钥"
                        "才能直连 SSH")
    delete_old = body.get("delete_old", True)
    delete_backup = body.get("delete_backup", False)
    runner = {"helper_ip": helper_ip,
              "password_present": password_present,
              "key_present": key_present, "key_source": key_source,
              "helper_instance_id": ids["helper_instance_id"]}
    params = {**ids, "target_size_gb": target,
              "delete_old": truthy(delete_old),
              "delete_backup": truthy(delete_backup),
              "expected_size_gb": target,
              "target_ip": inp.get("target_ip"),
              "ssh_port": inp.get("recorded_port")}
    notify = {"token_present": truthy(inp.get("notify_token_present", True)),
              "chat_present": truthy(inp.get("notify_chat_present", True))}
    stage = inp.get("error_stage")
    if stage == "start_oci":
        return oci_err(inp.get("error_text"), runner=runner,
                       params=params, notify=notify)
    if stage == "start_value":
        msg = s(inp.get("sanitized")) or s(inp.get("error_text"))
        status = 409 if ("正在缩容" in msg or "正在换盘" in msg) else 400
        return err(status, msg, runner=runner, params=params,
                   notify=notify)
    profile = inp.get("profile") or inp.get("default")
    return {"status": 200, "runner": runner, "params": params,
            "notify": notify, "require_stopped": True,
            "clear": [f"instances:{profile}", f"volumes:{profile}",
                      f"quota:{profile}", "cloudreport"],
            "log": {"username": inp.get("username"),
                    "instance_id": inp.get("instance_id")},
            "body": {"ok": True, "instance_id": inp.get("instance_id"),
                     "task_id": inp.get("task_id"),
                     "message": "启动盘缩容已开始，进度请在任务页查看"}}


def shrink_body_defaults(inp):
    return {"new_volume_id": "", "old_volume_id": "", "backup_id": "",
            "helper_instance_id": "", "target_size_gb": 0,
            "delete_old": True, "delete_backup": False, "confirm": False,
            "required": []}


def shrink_constants(inp):
    return {"backup_note": BACKUP_NOTE,
            "guard_key_path": "/root/.ssh/rbot_guard",
            "plan_require_stopped": False,
            "post_require_stopped": True,
            "routes": [
                {"method": "GET",
                 "path": "/api/instances/{instance_id}/boot-shrink/plan"},
                {"method": "POST",
                 "path": "/api/instances/{instance_id}/boot-shrink"}]}


OPS = {
    "parse_target": parse_target,
    "safe_public_ip": safe_public_ip,
    "resolve_inputs": resolve_inputs,
    "plan_route": plan_route,
    "shrink_route": shrink_route,
    "shrink_body_defaults": shrink_body_defaults,
    "shrink_constants": shrink_constants,
}
