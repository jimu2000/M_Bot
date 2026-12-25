"""Batch84 pure spec: web/tasks last (VERSION 3.42 reconstruction).

Boot-swap/boot-shrink task runners, cron validation, grab-plan registry and
scheduler. Synthetic inputs only; credentials only as presence flags.
Side effects are returned as call/log/print markers, never executed.
"""
import re

CUTOFF = 1795968000
SHAPES = ("E2", "A1")
ARCH = {"A1": "aarch64", "E2": "x86_64"}
EXTRA_KEYS = ("profile", "ad", "image", "subnet", "display",
              "ssh_keys_file", "target_cpu")


def s(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    return str(v)


def truthy(v):
    return bool(v)


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def or_val(*opts, default=None):
    for o in opts:
        if truthy(o):
            return o
    return default


def tail4(v):
    v = s(v)
    return v[-4:] if len(v) > 4 else v


def err(message):
    return {"ok": False, "error": message}


def stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None


def err_text(inp, default=""):
    v = inp.get("error_text", inp.get("error"))
    if isinstance(v, str) and v:
        return v
    if truthy(v):
        return default or s(v)
    return default


def notify_of(inp, title, body, group):
    n = d(inp.get("notify"))
    return {"title": title, "body": body, "group": group,
            "token_present": bool(n.get("token_present")),
            "chat": n.get("chat")}


def _swap_common(inp, kind):
    name = or_val(inp.get("name"), d(inp.get("task")).get("name"), default="?")
    logs = [s(x) for x in lst(inp.get("steps"))]
    calls = [{"call": "set_status", "status": "running"},
             {"call": kind, "compartment": inp.get("compartment"),
              "instance_id": inp.get("id")}]
    return name, logs, calls


def run_bootswap(inp):
    name, logs, calls = _swap_common(inp, "boot_swap")
    calls[1]["backup_id"] = inp.get("backup")
    st = stage(inp)
    if st:
        exc = err_text(inp, "swap failed")
        logs.append(f"换盘失败：{exc}")
        rolled = bool(inp.get("rolled"))
        note = "已换回旧盘。" if rolled else "回滚未完成，请在控制台手动处理。"
        body = f"❌ 实例「{name}」引导卷恢复失败：{exc}\n"
        if st == "bootswap":
            body += note
        notify = notify_of(inp, "💾 引导卷恢复失败", body, "bootswap")
        calls.append({"call": "notify_dual", "group": "bootswap"})
        if truthy(inp.get("notify_error")):
            logs.append(f"通知发送失败：{s(inp.get('notify_error'))}")
        calls.append({"call": "discard_running", "instance_id": inp.get("id")})
        calls.append({"call": "set_status", "status": "failed"})
        return {"ok": False, "status": "failed", "error": exc, "logs": logs,
                "calls": calls, "notify": notify, "rolled": rolled}
    result = d(inp.get("result"))
    old = or_val(result.get("old"), result.get("old_volume_id"), default="")
    new = or_val(result.get("new"), result.get("new_volume_id"), default="")
    deleted = bool(result.get("deleted"))
    note = "已删除，额度已释放" if deleted else "已拆下，自动删除失败，请手动删除"
    logs.append(f"换盘成功：新盘 …{tail4(new)}，旧盘 …{tail4(old)}（{note}）。")
    calls.append({"call": "discard_running", "instance_id": inp.get("id")})
    calls.append({"call": "set_status", "status": "done"})
    calls.append({"call": "clear_cache", "kinds": ["cloud", "quota"]})
    backup_name = or_val(inp.get("backup_name"), inp.get("backup"), default="?")
    was = bool(result.get("was_running", result.get("was")))
    body = (f"✅ 实例「{name}」引导卷恢复成功。\n备份：{backup_name}\n"
            f"新启动盘：…{tail4(new)}\n旧启动盘：…{tail4(old)}（{note}）\n"
            + ("实例已重新开机。" if was else "实例保持停止状态。"))
    notify = notify_of(inp, "💾 引导卷恢复成功", body, "bootswap")
    calls.append({"call": "notify_dual", "group": "bootswap"})
    out_result = {"id": or_val(result.get("id"), inp.get("id")),
                  "old": old, "new": new, "was_running": was,
                  "deleted": deleted}
    return {"ok": True, "status": "done", "logs": logs, "calls": calls,
            "notify": notify, "result": out_result}


def start_bootswap(inp):
    if truthy(inp.get("running_swap")):
        return err("这台实例正在换盘，请等它完成后再试。")
    if truthy(inp.get("running_shrink")):
        return err("这台实例正在缩容，请等它完成后再试。")
    name = or_val(inp.get("name"), default="?")
    task = {"id": or_val(inp.get("task_id"), default="task-1"),
            "kind": "bootswap", "detail": f"引导卷恢复：{name}",
            "status": "pending"}
    return {"ok": True, "task": task,
            "calls": [{"call": "add_running", "instance_id": inp.get("id")},
                      {"call": "create_task", "kind": "bootswap",
                       "detail": task["detail"]},
                      {"call": "start_thread", "daemon": True}]}


def run_bootshrink(inp):
    name, logs, calls = _swap_common(inp, "boot_shrink")
    params = d(inp.get("params"))
    calls[1].update({
        "new_gb": params.get("new_gb", params.get("new")),
        "old_gb": params.get("old_gb", params.get("old")),
        "backup_id": params.get("backup_id", params.get("backup")),
        "helper": params.get("helper"), "runner": params.get("runner"),
        "target_gb": params.get("target_gb", params.get("target")),
        "delete_old": params.get("delete_old", True),
        "delete_backup": params.get("delete_backup", False),
        "ip": params.get("ip"), "port": params.get("port")})
    st = stage(inp)
    backend_missing = inp.get("backend_present") is False
    if st or backend_missing:
        exc = ("后端模块 oci.boot_shrink 未就绪，无法缩容" if backend_missing
               else err_text(inp, "shrink failed"))
        logs.append(f"缩容失败：{exc}")
        rolled = bool(inp.get("rolled"))
        note = "已换回旧盘。" if rolled else "回滚未完成，请在控制台手动处理。"
        body = f"❌ 实例「{name}」启动盘缩容失败：{exc}\n"
        if st == "bootshrink" or backend_missing:
            body += note
        notify = notify_of(inp, "💾 启动盘缩容失败", body, "bootshrink")
        calls.append({"call": "notify_dual", "group": "bootshrink"})
        if truthy(inp.get("notify_error")):
            logs.append(f"通知发送失败：{s(inp.get('notify_error'))}")
        calls.append({"call": "discard_running", "instance_id": inp.get("id")})
        calls.append({"call": "set_status", "status": "failed"})
        return {"ok": False, "status": "failed", "error": exc, "logs": logs,
                "calls": calls, "notify": notify, "rolled": rolled}
    result = d(inp.get("result"))
    old = or_val(result.get("old"), result.get("old_volume_id"), default="")
    new = or_val(result.get("new"), result.get("new_volume_id"), default="")
    deleted = bool(result.get("deleted"))
    target = or_val(result.get("target_gb"), result.get("target"),
                    params.get("target_gb"), params.get("target"), default="?")
    note = "已删除，额度已释放" if deleted else "已拆下，自动删除失败，请手动删除"
    logs.append(f"缩容成功：新盘 …{tail4(new)}（{s(target)}GB），"
                f"旧盘 …{tail4(old)}（{note}）。")
    calls.append({"call": "discard_running", "instance_id": inp.get("id")})
    calls.append({"call": "set_status", "status": "done"})
    calls.append({"call": "clear_cache", "kinds": ["cloud", "quota"]})
    ip = or_val(result.get("ip"), params.get("ip"))
    delete_backup = bool(params.get("delete_backup", False))
    body = (f"✅ 实例「{name}」启动盘缩容成功。\n"
            f"新启动盘：…{tail4(new)}（{s(target)}GB）\n"
            f"旧启动盘：…{tail4(old)}（{note}）")
    if truthy(ip):
        body += f"\n公网 IP：{s(ip)}"
    body += ("\n备份：已按设置在开机验证通过后删除。" if delete_backup
             else "\n备份：已保留。")
    notify = notify_of(inp, "💾 启动盘缩容成功", body, "bootshrink")
    calls.append({"call": "notify_dual", "group": "bootshrink"})
    out_result = {"id": or_val(result.get("id"), inp.get("id")),
                  "old": old, "new": new,
                  "rolled": bool(result.get("rolled")),
                  "deleted": deleted, "ip": ip, "target_gb": target}
    return {"ok": True, "status": "done", "logs": logs, "calls": calls,
            "notify": notify, "result": out_result}


def start_bootshrink(inp):
    if truthy(inp.get("running_shrink")):
        return err("这台实例正在缩容，请等它完成后再试。")
    if truthy(inp.get("running_swap")):
        return err("这台实例正在换盘，请等它完成后再试。")
    name = or_val(inp.get("name"), default="?")
    detail = f"启动盘缩容：{name}"
    if truthy(inp.get("create_error")):
        return {"ok": False, "error": s(inp.get("create_error")),
                "calls": [{"call": "add_running", "instance_id": inp.get("id")},
                          {"call": "create_task", "kind": "bootshrink",
                           "detail": detail},
                          {"call": "discard_running",
                           "instance_id": inp.get("id")}]}
    task = {"id": or_val(inp.get("task_id"), default="task-1"),
            "kind": "bootshrink", "detail": detail, "status": "pending"}
    return {"ok": True, "task": task,
            "calls": [{"call": "add_running", "instance_id": inp.get("id")},
                      {"call": "create_task", "kind": "bootshrink",
                       "detail": detail},
                      {"call": "start_thread", "daemon": True}]}


def _repr(v):
    return repr(v)


def check_cron_interval(inp):
    expr = s(inp.get("expr")).strip()
    if truthy(inp.get("error")):
        return err(f"cron 表达式无效：{_repr(expr)}（{s(inp.get('error'))}）")
    first, second = inp.get("first"), inp.get("second")
    if first is None or second is None:
        return err(f"cron 表达式无效：{_repr(expr)}（算不出下次触发时间）")
    try:
        interval = float(second) - float(first)
    except (TypeError, ValueError):
        return err(f"cron 表达式无效：{_repr(expr)}（算不出下次触发时间）")
    if interval < 300:
        return err(f"cron 间隔过短：{_repr(expr)} 每 {interval:.0f} 秒触发一次，"
                   "最短间隔为 5 分钟")
    return {"ok": True, "expr": expr, "first": first, "second": second,
            "interval": int(interval) if interval == int(interval) else interval}


def validate_cron(inp):
    if inp.get("trigger_present") is False:
        return err("APScheduler 未安装，无法校验 cron 表达式："
                   "请先 pip install apscheduler")
    expr = s(inp.get("expr")).strip()
    if not expr:
        return err('cron 表达式不能为空（标准 5 段，如 "0 2 * * *"）')
    if truthy(inp.get("trigger_error")):
        return err(f"cron 表达式无效：{_repr(expr)}"
                   f"（{s(inp.get('trigger_error'))}）")
    if inp.get("first") is not None or inp.get("second") is not None \
            or truthy(inp.get("interval_error")):
        sub = check_cron_interval({"expr": expr, "first": inp.get("first"),
                                   "second": inp.get("second"),
                                   "error": inp.get("interval_error")})
        if not sub["ok"]:
            return sub
        return {"ok": True, "expr": expr, "interval": sub["interval"]}
    return {"ok": True, "expr": expr}


def plans_persist_path(inp):
    base = s(inp.get("data_dir")).rstrip("/")
    path = f"{base}/grabber_plans.json" if base else "grabber_plans.json"
    return {"ok": True, "path": path}


def load_plans_status(inp):
    st = stage(inp)
    data = inp.get("data")
    if st in ("missing", "os") and data is None and st == "missing":
        return {"ok": True, "plans": [], "status": "missing",
                "warning": None, "count": 0, "calls": []}
    if st in ("corrupt", "value", "os"):
        return {"ok": True, "plans": [], "status": "corrupt",
                "warning": err_text(inp, "plans file corrupt"), "count": 0,
                "calls": [{"call": "warn"}]}
    if isinstance(data, list):
        mtime = inp.get("mtime")
        if mtime is None or (isinstance(mtime, (int, float))
                             and not isinstance(mtime, bool)
                             and mtime >= CUTOFF):
            return {"ok": True, "plans": [], "status": "tampered",
                    "warning": "legacy plans file rejected", "count": 0,
                    "calls": [{"call": "warn"}]}
        plans = [p for p in data if isinstance(p, dict)]
        warning = None
        calls = []
        if not truthy(inp.get("warned")):
            warning = f"migrating {len(plans)} legacy grab plans"
            calls.append({"call": "warn"})
        calls.append({"call": "save_plans"})
        if truthy(inp.get("save_error")):
            warning = s(inp.get("save_error"))
            calls.append({"call": "warn"})
        return {"ok": True, "plans": plans, "status": "legacy",
                "warning": warning, "count": len(plans), "calls": calls}
    if isinstance(data, dict):
        plans = [p for p in lst(data.get("plans")) if isinstance(p, dict)]
        if inp.get("verified") is False or st == "tampered":
            return {"ok": True, "plans": [], "status": "tampered",
                    "warning": "plans signature verification failed",
                    "count": 0, "calls": [{"call": "warn"}]}
        return {"ok": True, "plans": plans, "status": "ok",
                "warning": None, "count": len(plans), "calls": []}
    return {"ok": True, "plans": [], "status": "missing", "warning": None,
            "count": 0, "calls": []}


def load_plans(inp):
    out = load_plans_status(inp)
    return {"ok": True, "plans": out["plans"], "status": out["status"]}


def save_plans(inp):
    plans = [p for p in lst(inp.get("plans")) if isinstance(p, dict)]
    return {"ok": True, "saved": True,
            "envelope": {"version": 1, "plans": plans},
            "calls": [{"call": "atomic_write", "file": "grabber_plans.json"}]}


def list_plans(inp):
    plans = load_plans(inp)["plans"] if "data" in inp else \
        [p for p in lst(inp.get("plans")) if isinstance(p, dict)]
    return {"ok": True, "plans": plans, "count": len(plans)}


def get_plan(inp):
    plans = [p for p in lst(inp.get("plans")) if isinstance(p, dict)]
    for p in plans:
        if p.get("id") == inp.get("id"):
            return {"ok": True, "plan": p}
    return {"ok": True, "plan": None}


def _to_int(v):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"[+-]?\d+", v.strip()):
        return int(v.strip())
    return None


def _check_shape_range(shape, ocpus_raw, memory_raw, prefix=""):
    if shape not in SHAPES:
        return err(f"{prefix}shape 只能是 E2, A1，收到 {_repr(shape)}"
                   if not prefix else
                   f"抢机计划的 shape 无效：{_repr(shape)}（只允许 E2, A1）")
    ocpus, memory = _to_int(ocpus_raw), _to_int(memory_raw)
    if ocpus is None or memory is None:
        return err(f"{prefix}ocpus / memory_gb 必须是整数")
    if not 1 <= ocpus <= 4:
        return err(f"{prefix}ocpus 必须在 1-4 之间，收到 {ocpus}")
    if not 1 <= memory <= 24:
        return err(f"{prefix}memory_gb 必须在 1-24 之间，收到 {memory}")
    return ocpus, memory


def add_plan(inp):
    cron_inp = {"expr": inp.get("cron"),
                "trigger_present": inp.get("trigger_present"),
                "trigger_error": inp.get("cron_error", inp.get("trigger_error")),
                "first": inp.get("first"), "second": inp.get("second"),
                "interval_error": inp.get("interval_error")}
    checked = validate_cron(cron_inp)
    if not checked["ok"]:
        return checked
    shape = inp.get("shape")
    ranged = _check_shape_range(shape, inp.get("ocpus"),
                                inp.get("memory_gb", inp.get("memory")))
    if isinstance(ranged, dict):
        return ranged
    ocpus, memory = ranged
    extra = d(inp.get("extra"))
    keys = extra.get("ssh_keys_file", inp.get("ssh_keys_file"))
    if keys is not None and truthy(inp.get("keys_error")):
        return err(s(inp.get("keys_error")))
    plans = [p for p in lst(inp.get("plans")) if isinstance(p, dict)]
    max_n = 0
    for p in plans:
        m = re.fullmatch(r"p(\d+)", s(p.get("id")))
        if m:
            max_n = max(max_n, int(m.group(1)))
    plan = {"id": f"p{max_n + 1}", "cron": checked["expr"], "shape": shape,
            "ocpus": ocpus, "memory_gb": memory,
            "enabled": bool(inp.get("enabled", True)),
            "created_at": inp.get("now")}
    for k in EXTRA_KEYS:
        v = extra.get(k, inp.get(k))
        if v is not None:
            plan[k] = v
    plans = plans + [plan]
    return {"ok": True, "plan": plan, "plans": plans,
            "calls": [{"call": "save_plans"}]}


def delete_plan(inp):
    plans = [p for p in lst(inp.get("plans")) if isinstance(p, dict)]
    kept = [p for p in plans if p.get("id") != inp.get("id")]
    if len(kept) == len(plans):
        return {"ok": True, "deleted": False, "plans": plans, "calls": []}
    return {"ok": True, "deleted": True, "plans": kept,
            "calls": [{"call": "save_plans"}]}


def set_plan_enabled(inp):
    plans = [dict(p) for p in lst(inp.get("plans")) if isinstance(p, dict)]
    for p in plans:
        if p.get("id") == inp.get("id"):
            p["enabled"] = bool(inp.get("enabled"))
            return {"ok": True, "plan": p, "plans": plans,
                    "calls": [{"call": "save_plans"}]}
    return {"ok": True, "plan": None, "plans": plans, "calls": []}


def reset_plans(inp):
    return {"ok": True, "plans": [], "calls": [{"call": "save_plans"}]}


def plan_job_id(inp):
    return {"ok": True, "job_id": f"plan-{s(inp.get('id'))}"}


def plan_params(inp):
    plan, defaults = d(inp.get("plan")), d(inp.get("defaults"))
    pid = s(plan.get("id"))
    display = plan.get("display")
    if not truthy(display):
        base = defaults.get("display")
        display = f"{s(base)}-{pid}" if truthy(base) else f"grab-{pid}"
    params = {}
    for k in ("profile", "region", "ad", "shape", "image", "subnet",
              "ssh_keys_file", "target_cpu"):
        params[k] = or_val(plan.get(k), defaults.get(k))
    params["display"] = display
    params["name"] = display
    params["ocpus"] = plan.get("ocpus")
    params["memory_gb"] = plan.get("memory_gb", plan.get("memory"))
    return {"ok": True, "params": params}


def image_region(image):
    parts = s(image).split(".")
    if len(parts) >= 4 and parts[0] == "ocid1" and parts[1] == "image" \
            and parts[2] == "oc1":
        return parts[3].lower() or None
    return None


def resolve_plan_image(inp):
    plan, params = d(inp.get("plan")), d(inp.get("params"))
    if truthy(plan.get("image")):
        return {"ok": True, "image": plan["image"], "source": "plan"}
    default = inp.get("default_image")
    if not truthy(default):
        return {"ok": True, "image": None, "source": None}
    region = s(inp.get("region")).lower()
    img_region = image_region(default)
    if img_region is None or img_region == region:
        return {"ok": True, "image": default, "source": "default"}
    shape = or_val(plan.get("shape"), params.get("shape"))
    if shape not in ARCH:
        return {"ok": True, "image": default, "source": "default"}
    resolved = inp.get("resolved")
    if truthy(resolved):
        return {"ok": True, "image": resolved, "source": "resolved",
                "arch": ARCH[shape]}
    return {"ok": True, "image": default, "source": "default",
            "arch": ARCH[shape]}


def validate_plan_runtime(inp):
    plan, params = d(inp.get("plan")), d(inp.get("params"))
    profile = or_val(inp.get("profile"), plan.get("profile"), default="DEFAULT")
    profiles = inp.get("profiles")
    if isinstance(profiles, list) and profile not in profiles:
        return err(f"抢机计划的账号 {_repr(profile)} 未配置")
    for field, prefix in (("image", "ocid1.image.oc1."),
                          ("subnet", "ocid1.subnet.oc1.")):
        value = or_val(params.get(field), plan.get(field))
        if not (isinstance(value, str) and value.startswith(prefix)):
            return err(f"抢机计划的 {field} 无效：{_repr(value)}"
                       f"（应为 {prefix} 开头的 OCID）")
        if "xxxxxxxx" in value:
            return err(f"抢机计划的 {field} 还是部署占位符，未配置真实值")
    image = or_val(params.get("image"), plan.get("image"))
    region = s(or_val(inp.get("region"), params.get("region"),
                      plan.get("region"), default="")).lower()
    img_region = image_region(image)
    if img_region and region and img_region != region:
        return err(f"镜像是 {img_region} 区的，与所选区域 {region} 不一致："
                   f"请用 {region} 区的镜像 OCID，或切到 {img_region} 区的"
                   "账号/区域再创建。")
    shape = or_val(plan.get("shape"), params.get("shape"))
    ranged = _check_shape_range(
        shape, or_val(plan.get("ocpus"), params.get("ocpus")),
        or_val(plan.get("memory_gb"), params.get("memory_gb")),
        prefix="抢机计划的 ")
    if isinstance(ranged, dict):
        return ranged
    if truthy(inp.get("keys_error")):
        return err(s(inp.get("keys_error")))
    return {"ok": True, "profile": profile, "region": region or None}


def record_plan_failure(inp):
    message = s(inp.get("message"))
    if stage(inp):
        return {"ok": True, "recorded": False,
                "warning": err_text(inp, message),
                "calls": [{"call": "warn"}]}
    detail = f"抢机计划 {s(inp.get('id'))}"
    return {"ok": True, "recorded": True,
            "task": {"kind": "plan", "detail": detail, "status": "failed",
                     "log": message},
            "calls": [{"call": "create_task", "kind": "plan",
                       "detail": detail},
                      {"call": "append_log", "message": message},
                      {"call": "set_status", "status": "failed"}]}


def run_plan_job(inp):
    pid = s(inp.get("id"))
    status = inp.get("status")
    if status in ("tampered", "corrupt"):
        what = "验签失败" if status == "tampered" else "文件损坏"
        message = f"抢机计划文件{what}，已拒绝执行计划 {pid}。"
        return {"ok": False, "error": message, "prints": [message],
                "calls": [{"call": "warn"},
                          {"call": "record_plan_failure", "id": pid,
                           "message": message}]}
    plan = d(inp.get("plan"))
    if not plan:
        for p in lst(inp.get("plans")):
            if isinstance(p, dict) and p.get("id") == inp.get("id"):
                plan = p
                break
    if not plan:
        return {"ok": True, "skipped": True, "reason": "not_found",
                "prints": [], "calls": []}
    if not truthy(plan.get("enabled", True)):
        return {"ok": True, "skipped": True, "reason": "disabled",
                "prints": [], "calls": []}
    marker = f"抢机计划 {pid}"
    for t in lst(inp.get("tasks")):
        if isinstance(t, dict) and t.get("kind") == "grab" \
                and t.get("status") in ("pending", "running") \
                and marker in s(t.get("detail")):
            return {"ok": True, "skipped": True, "reason": "running",
                    "prints": [f"抢机计划 {pid} 已有抢机任务在跑，"
                               "本次触发跳过。"], "calls": []}
    cfg = d(inp.get("cfg"))
    profile = or_val(plan.get("profile"), default="DEFAULT")
    region = or_val(cfg.get("region"), plan.get("region"))
    params = d(inp.get("params")) or plan_params(
        {"plan": plan, "defaults": d(inp.get("defaults"))})["params"]
    if truthy(inp.get("error_text")) or stage(inp):
        exc = err_text(inp, "start failed")
        return {"ok": False, "error": exc,
                "prints": [f"抢机计划 {pid} 触发失败：{exc}"], "calls": []}
    return {"ok": True, "skipped": False, "profile": profile,
            "region": region, "params": params, "prints": [],
            "calls": [{"call": "resolve_cli", "profile": profile,
                       "region": region},
                      {"call": "validate_runtime", "profile": profile},
                      {"call": "start_grab",
                       "compartment": cfg.get("compartment"),
                       "prefix": marker}]}


def sync_plan_jobs(inp):
    if not truthy(inp.get("scheduler")):
        return {"ok": True, "skipped": True, "removed": [], "added": [],
                "prints": [], "jobs": lst(inp.get("jobs"))}
    jobs = [s(j) for j in lst(inp.get("jobs"))]
    removed = [j for j in jobs if j.startswith("plan-")]
    kept = [j for j in jobs if not j.startswith("plan-")]
    cron_results = d(inp.get("cron_results"))
    added, prints = [], []
    for p in lst(inp.get("plans")):
        if not isinstance(p, dict) or not truthy(p.get("enabled", True)):
            continue
        pid = s(p.get("id"))
        cron_err = cron_results.get(pid)
        if truthy(cron_err):
            prints.append(f"抢机计划 {pid} 的 cron 无效，已跳过："
                          f"{_repr(p.get('cron'))}")
            continue
        added.append(f"plan-{pid}")
    return {"ok": True, "skipped": False, "removed": removed,
            "added": added, "prints": prints, "jobs": kept + added,
            "calls": [{"call": "remove_job", "id": j} for j in removed] +
                     [{"call": "add_job", "id": j, "replace_existing": True}
                      for j in added]}


def refresh_plan_scheduler(inp):
    return {"ok": True, "calls": [{"call": "acquire_lock"},
                                  {"call": "sync_jobs"}]}


def start_plan_scheduler(inp):
    if truthy(inp.get("scheduler")):
        return {"ok": True, "scheduler": inp["scheduler"], "prints": [],
                "calls": []}
    if inp.get("background_present") is False \
            or inp.get("trigger_present") is False:
        return {"ok": True, "scheduler": None,
                "prints": ["警告：APScheduler 未安装，抢机计划调度器无法启动，"
                           "请先 pip install apscheduler。"], "calls": []}
    return {"ok": True, "scheduler": "background", "prints": [],
            "calls": [{"call": "new_scheduler"}, {"call": "sync_jobs"},
                      {"call": "add_job", "id": "plans-refresh",
                       "interval": 60, "replace_existing": True},
                      {"call": "start_scheduler"}]}


def stop_plan_scheduler(inp):
    if truthy(inp.get("scheduler")):
        return {"ok": True, "scheduler": None,
                "calls": [{"call": "shutdown", "wait": False}]}
    return {"ok": True, "scheduler": None, "calls": []}


def tasks2_constants(inp):
    return {"ok": True, "job_prefix": "plan-",
            "refresh_job_id": "plans-refresh", "sync_interval": 60,
            "arch": dict(ARCH), "shapes": list(SHAPES),
            "ocpus_range": [1, 4], "memory_range": [1, 24],
            "cron_min_interval": 300, "legacy_cutoff": CUTOFF,
            "plans_file": "grabber_plans.json",
            "extra_keys": list(EXTRA_KEYS)}


OPS = {
    "run_bootswap": run_bootswap,
    "start_bootswap": start_bootswap,
    "run_bootshrink": run_bootshrink,
    "start_bootshrink": start_bootshrink,
    "validate_cron": validate_cron,
    "check_cron_interval": check_cron_interval,
    "plans_persist_path": plans_persist_path,
    "load_plans_status": load_plans_status,
    "load_plans": load_plans,
    "save_plans": save_plans,
    "list_plans": list_plans,
    "get_plan": get_plan,
    "add_plan": add_plan,
    "delete_plan": delete_plan,
    "set_plan_enabled": set_plan_enabled,
    "reset_plans": reset_plans,
    "plan_job_id": plan_job_id,
    "plan_params": plan_params,
    "resolve_plan_image": resolve_plan_image,
    "validate_plan_runtime": validate_plan_runtime,
    "record_plan_failure": record_plan_failure,
    "run_plan_job": run_plan_job,
    "sync_plan_jobs": sync_plan_jobs,
    "refresh_plan_scheduler": refresh_plan_scheduler,
    "start_plan_scheduler": start_plan_scheduler,
    "stop_plan_scheduler": stop_plan_scheduler,
    "tasks2_constants": tasks2_constants,
}
