#!/usr/bin/env python3
"""Batch67 pure spec: web/routes/inspect (VERSION 3.42).

Synthetic instances/schedules only. Side effects are markers.
"""
import re

OCID_PREFIX = "ocid1.instance.oc1."
REPORT_RE = re.compile(r"^[A-Za-z0-9_-]+-\d+\.json$")


def _list(v):
    return v if isinstance(v, list) else []


def _dict(v):
    return v if isinstance(v, dict) else {}


def _s(v):
    return v if isinstance(v, str) else ""


def _repr(v):
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def _join(base, name):
    base = _s(base).rstrip("/")
    return f"{base}/{name}" if base else name


def inspect_paths(inp):
    data = inp.get("data_dir")
    return {"schedules_file": _join(data, "inspect_schedules.json"),
            "reports_dir": _join(data, "inspect_reports")}


def registry_load(inp):
    if inp.get("error"):
        return []
    return inp.get("data") if isinstance(inp.get("data"), list) else []


def registry_save(inp):
    return {"atomic_write": True, "schedules": _list(inp.get("schedules"))}


def registry_list(inp):
    return _list(inp.get("schedules"))


def registry_get(inp):
    for s in _list(inp.get("schedules")):
        if isinstance(s, dict) and s.get("id") == inp.get("id"):
            return s
    return None


def registry_add(inp):
    if inp.get("error_text"):
        return [False, inp["error_text"]]
    targets = inp.get("targets")
    if not isinstance(targets, list) or not targets:
        return [False, 'targets 不能为空（实例 OCID 列表，或 ["all"]）']
    for t in targets:
        if t == "all":
            continue
        if not isinstance(t, str) or not t.startswith(OCID_PREFIX):
            return [False,
                    'targets 里的值必须是实例 OCID 或 "all"，收到 '
                    + _repr(t)]
    schedules = _list(inp.get("schedules"))
    nums = []
    for s in schedules:
        if isinstance(s, dict):
            digits = "".join(c for c in str(s.get("id") or "")
                             if c.isascii() and c.isdigit())
            if digits:
                nums.append(int(digits))
    schedule = {
        "id": f"insp{(max(nums) if nums else 0) + 1}",
        "cron": inp.get("validated_cron") or inp.get("cron"),
        "targets": list(targets),
        "enabled": bool(inp.get("enabled")),
        "created_at": inp.get("now"),
    }
    return [True, schedule, schedules + [schedule], True]


def registry_delete(inp):
    schedules = _list(inp.get("schedules"))
    kept = [s for s in schedules
            if not (isinstance(s, dict) and s.get("id") == inp.get("id"))]
    deleted = len(kept) != len(schedules)
    return [deleted, kept, deleted]


def registry_set_enabled(inp):
    schedules = [dict(s) if isinstance(s, dict) else s
                 for s in _list(inp.get("schedules"))]
    for s in schedules:
        if isinstance(s, dict) and s.get("id") == inp.get("id"):
            s["enabled"] = bool(inp.get("enabled"))
            return [s, schedules, True]
    return [None, schedules, False]


def registry_reset(inp):
    return {"schedules": [], "atomic_write": True, "save": True}


def _inst_field(inst, *keys):
    for k in keys:
        if inst.get(k) is not None:
            return inst.get(k)
    return None


def run_inspection(inp):
    schedule = _dict(inp.get("schedule"))
    targets = schedule.get("targets") or ["all"]
    if not isinstance(targets, list):
        targets = ["all"]
    started = inp.get("started")
    try:
        generated = int(started)
    except (TypeError, ValueError):
        generated = 0
    report = {
        "scheduleId": schedule.get("id"),
        "cron": schedule.get("cron"),
        "startedAt": inp.get("started_iso"),
        "generatedAt": generated,
        "targets": targets,
        "instances": [],
        "volumes": {"count": 0, "totalGB": 0},
        "quota": None,
        "errors": [],
    }
    stage = inp.get("error_stage")
    if stage in ("resolve", "list", "attach"):
        if stage == "attach":
            _fill_instances(report, inp, targets)
        report["errors"].append(
            f"巡检查询失败：{inp.get('sanitized') or ''}")
    else:
        _fill_instances(report, inp, targets)
        live = []
        for v in _list(inp.get("volumes")):
            if not isinstance(v, dict):
                continue
            state = _s(_inst_field(v, "lifecycle-state", "state",
                                   "lifecycleState")).upper()
            if state in ("TERMINATING", "TERMINATED"):
                continue
            live.append(v)
        total = 0
        for v in live:
            size = _inst_field(v, "size-in-gbs", "sizeInGBs", "size")
            if isinstance(size, (int, float)) and not isinstance(size, bool):
                total += size
        report["volumes"] = {"count": len(live), "totalGB": total}
        summary = inp.get("summary")
        if isinstance(summary, dict):
            report["quota"] = summary
            if not summary.get("overallOk"):
                report["errors"].append("免费额度已超限，请检查配额页")
    report["finishedAt"] = inp.get("finished_iso")
    report["ok"] = not report["errors"]
    name = f"{schedule.get('id')}-{generated}.json"
    written = not inp.get("write_error")
    report["reportFile"] = name if written else None
    return {"report": report,
            "write": {"makedirs": True,
                      "file": name if written else None},
            "notify": bool(inp.get("notify"))}


def _fill_instances(report, inp, targets):
    wanted = None if "all" in targets else set(targets)
    seen = set()
    out = []
    for inst in _list(inp.get("instances")):
        if not isinstance(inst, dict):
            continue
        iid = inst.get("id")
        if wanted is not None and iid not in wanted:
            continue
        seen.add(iid)
        out.append({
            "id": iid,
            "name": _inst_field(inst, "name", "display-name",
                                "displayName"),
            "state": _inst_field(inst, "state", "lifecycle-state",
                                 "lifecycleState"),
        })
    report["instances"] = out
    if wanted is not None:
        for missing in sorted(wanted - seen, key=lambda x: str(x)):
            report["errors"].append(f"实例不存在或无权查看：{missing}")


def notify_text(inp):
    report = _dict(inp.get("report"))
    instances = _list(report.get("instances"))
    running = sum(1 for i in instances
                  if isinstance(i, dict) and i.get("state") == "RUNNING")
    stopped = sum(1 for i in instances
                  if isinstance(i, dict) and i.get("state") == "STOPPED")
    volumes = _dict(report.get("volumes"))
    status = "✅ 正常" if report.get("ok") else "⚠️ 有问题"
    lines = [
        f"【巡检 {report.get('scheduleId')}】{status}",
        f"实例：{len(instances)} 台（RUNNING {running}，STOPPED {stopped}）",
        f"启动盘：{volumes.get('count') or 0}块，"
        f"{volumes.get('totalGB') or 0}GB",
    ]
    for e in _list(report.get("errors"))[:5]:
        lines.append(f"• {e}")
    return "\n".join(lines)


def list_reports(inp):
    if inp.get("list_error"):
        return []
    limit = inp.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool):
        limit = 20
    contents = _dict(inp.get("contents"))
    out = []
    for name in sorted([n for n in _list(inp.get("names"))
                        if isinstance(n, str)], reverse=True):
        if not REPORT_RE.match(name):
            continue
        content = contents.get(name)
        if not isinstance(content, dict) or content.get("error"):
            continue
        item = dict(content)
        item.setdefault("reportFile", name)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def job_id(inp):
    return f"inspect-{inp.get('id')}"


def run_job(inp):
    schedule = inp.get("schedule")
    if not isinstance(schedule, dict) or not schedule.get("enabled"):
        return {"action": "skip", "print": None}
    if inp.get("error_text"):
        return {"action": "run",
                "print": f"巡检计划 {schedule.get('id')} 触发失败："
                         f"{inp['error_text']}"}
    return {"action": "run", "print": None}


def sync_jobs(inp):
    if not inp.get("scheduler_present"):
        return {"action": "skip", "removed": [], "added": [], "prints": []}
    removed = [j for j in _list(inp.get("jobs"))
               if isinstance(j, str) and j.startswith("inspect-")]
    errors = _dict(inp.get("trigger_errors"))
    added, prints = [], []
    for s in _list(inp.get("schedules")):
        if not isinstance(s, dict) or not s.get("enabled"):
            continue
        sid = s.get("id")
        if sid in errors:
            prints.append(f"巡检计划 {sid} 的 cron 无效，已跳过："
                          f"{_repr(s.get('cron'))}")
            continue
        added.append({"id": f"inspect-{sid}",
                      "trigger": {"cron": s.get("cron")},
                      "args": [sid], "replace_existing": True})
    return {"action": "sync", "removed": removed, "added": added,
            "prints": prints}


def refresh_scheduler(inp):
    return {"lock": True, "sync": True}


def start_scheduler(inp):
    if inp.get("existing"):
        return {"scheduler": "<existing>", "created": False,
                "sync": False, "refresh_job": None, "start": False,
                "print": None}
    if not inp.get("deps_present"):
        return {"scheduler": None, "created": False, "sync": False,
                "refresh_job": None, "start": False,
                "print": "警告：APScheduler 未安装，巡检调度器无法启动，"
                         "请先 pip install apscheduler。"}
    return {"scheduler": "<new>", "created": True, "sync": True,
            "refresh_job": {"id": "inspect-refresh", "interval": 60,
                            "replace_existing": True},
            "start": True, "print": None}


def stop_scheduler(inp):
    return {"shutdown": bool(inp.get("existing")), "wait": False,
            "scheduler": None}


def _route(status, body, **extra):
    out = {"status": status, "body": body}
    out.update(extra)
    return out


def inspect_list_route(inp):
    return _route(200, {"ok": True,
                        "schedules": _list(inp.get("schedules"))})


def inspect_create_route(inp):
    body = _dict(inp.get("body"))
    call = {"cron": body.get("cron"), "targets": body.get("targets"),
            "enabled": bool(body.get("enabled", True))}
    if inp.get("error_text"):
        return _route(400, {"ok": False, "error": inp["error_text"]},
                      call=call, refresh=False)
    return _route(201, {"ok": True, "schedule": inp.get("schedule")},
                  call=call, refresh=True)


def inspect_delete_route(inp):
    if not inp.get("deleted"):
        return _route(404, {"ok": False,
                            "error": f"巡检计划不存在：{inp.get('id')}"},
                      refresh=False)
    return _route(200, {"ok": True, "id": inp.get("id")}, refresh=True)


def inspect_run_route(inp):
    if not isinstance(inp.get("schedule"), dict):
        return _route(404, {"ok": False,
                            "error": f"巡检计划不存在：{inp.get('id')}"},
                      thread=None)
    return _route(202, {"ok": True, "id": inp.get("id"),
                        "status": "running"},
                  thread={"daemon": True, "target": "run_inspection",
                          "schedule_id": inp["schedule"].get("id")})


def inspect_reports_route(inp):
    return _route(200, {"ok": True,
                        "reports": _list(inp.get("reports"))[:20],
                        "limit": 20})


def inspect_body_defaults(inp):
    return {"schedule": {"cron": None, "targets": [], "enabled": True},
            "required": {"schedule": ["cron"]}}


def inspect_constants(inp):
    return {
        "env": "MBOT_ENABLE_INSPECT_SCHEDULER=1",
        "sync_interval_seconds": 60,
        "reports_limit": 20,
        "ocid_prefix": OCID_PREFIX,
        "job_prefix": "inspect-",
        "refresh_job_id": "inspect-refresh",
        "schedules_file": "inspect_schedules.json",
        "reports_dir": "inspect_reports",
        "routes": [
            {"method": "GET", "path": "/api/inspect/schedules"},
            {"method": "POST", "path": "/api/inspect/schedules"},
            {"method": "DELETE",
             "path": "/api/inspect/schedules/{schedule_id}"},
            {"method": "POST",
             "path": "/api/inspect/schedules/{schedule_id}/run"},
            {"method": "GET", "path": "/api/inspect/reports"},
        ],
    }


OPS = {
    "inspect_paths": inspect_paths,
    "registry_load": registry_load,
    "registry_save": registry_save,
    "registry_list": registry_list,
    "registry_get": registry_get,
    "registry_add": registry_add,
    "registry_delete": registry_delete,
    "registry_set_enabled": registry_set_enabled,
    "registry_reset": registry_reset,
    "run_inspection": run_inspection,
    "notify_text": notify_text,
    "list_reports": list_reports,
    "job_id": job_id,
    "run_job": run_job,
    "sync_jobs": sync_jobs,
    "refresh_scheduler": refresh_scheduler,
    "start_scheduler": start_scheduler,
    "stop_scheduler": stop_scheduler,
    "inspect_list_route": inspect_list_route,
    "inspect_create_route": inspect_create_route,
    "inspect_delete_route": inspect_delete_route,
    "inspect_run_route": inspect_run_route,
    "inspect_reports_route": inspect_reports_route,
    "inspect_body_defaults": inspect_body_defaults,
    "inspect_constants": inspect_constants,
}
