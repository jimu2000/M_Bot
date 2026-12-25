#!/usr/bin/env python3
"""Batch68 pure spec: web/routes/quota (VERSION 3.42).

Synthetic profile/instance only; token presence only, never a value.
Side effects are markers only (cached/cache_key/call/audit/thread/clear).
"""
TTL = 30


def truthy(v):
    return bool(v)


def num(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    return 0.0


def py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def entries(cache):
    return cache if isinstance(cache, list) else []


def key_of(entry):
    if isinstance(entry, dict) and isinstance(entry.get("key"), list):
        return entry["key"]
    return None


def clear_quota_cache(inp):
    profile = inp.get("profile")
    kept = []
    for e in entries(inp.get("cache")):
        if profile is None:
            continue
        k = key_of(e)
        if k and k[0] == profile:
            continue
        kept.append(e)
    return {"clear_oci_cache": profile, "cache": kept}


def quota_cache_get(inp):
    if truthy(inp.get("refresh")):
        return None
    key = inp.get("key")
    now = num(inp.get("now"))
    for e in entries(inp.get("cache")):
        if key_of(e) == key and isinstance(e, dict) \
                and now < num(e.get("expires")):
            return e.get("payload")
    return None


def quota_cache_put(inp):
    key = inp.get("key")
    expires = num(inp.get("now")) + TTL
    if expires == int(expires):
        expires = int(expires)
    kept = [e for e in entries(inp.get("cache")) if key_of(e) != key]
    kept.append({"key": key, "expires": expires,
                 "payload": inp.get("payload")})
    return {"cache": kept, "expires": expires, "ttl": TTL}


def err_route(stage, text):
    if stage and stage.endswith("_oci"):
        return {"status": 502,
                "body": {"ok": False,
                         "error": f"<oci_error:{text or ''}>"}}
    return {"status": 400,
            "body": {"ok": False, "error": text or ""}}


def _route(inp, kind, payload_fn, call):
    profile_name = inp.get("profile") or inp.get("default")
    region = inp.get("cli_region") or inp.get("region")
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    if stage in ("resolve_value", "resolve_oci"):
        return err_route(stage, text)
    key = [profile_name, region, kind]
    cached = inp.get("cached")
    if cached is not None:
        return {"status": 200, "body": cached, "cached": True,
                "cache_key": key}
    if stage:
        return err_route(stage, text)
    body = payload_fn(profile_name)
    return {"status": 200, "body": body, "cached": False,
            "cache_key": key, "cache_put": True, "call": call}


def quota_summary_route(inp):
    refresh = truthy(inp.get("refresh"))
    return _route(
        inp, "summary",
        lambda p: {"ok": True, "profile": p,
                   "profileLabel": inp.get("label"),
                   "summary": inp.get("summary")},
        {"instances_refresh": refresh, "volumes_refresh": refresh})


def _or0(v):
    return v if truthy(v) else 0


def format_a1(inp):
    usage = inp.get("usage") if isinstance(inp.get("usage"), dict) else {}
    cap_ocpu = _or0(usage.get("cap_ocpu", usage.get("capOcpu")))
    used_ocpu = _or0(usage.get("used_ocpu", usage.get("usedOcpu")))
    cap_mem = _or0(usage.get("cap_mem", usage.get("capMem")))
    used_mem = _or0(usage.get("used_mem", usage.get("usedMem")))
    over_ocpu = max(0.0, num(used_ocpu) - num(cap_ocpu))
    over_mem = max(0.0, num(used_mem) - num(cap_mem))
    if over_ocpu == int(over_ocpu):
        over_ocpu = int(over_ocpu)
    if over_mem == int(over_mem):
        over_mem = int(over_mem)
    instances = []
    raw = usage.get("instances")
    for inst in raw if isinstance(raw, list) else []:
        if not isinstance(inst, dict):
            continue
        instances.append({
            "id": inst.get("id"),
            "name": inst.get("name") or inst.get("display_name")
                    or inst.get("display-name"),
            "ocpus": _or0(inst.get("ocpus")),
            "memoryInGBs": _or0(inst.get("memoryInGBs")
                                or inst.get("memory_gb")
                                or inst.get("memory-in-gbs")),
            "state": inst.get("state") or inst.get("lifecycle-state")
                     or "RUNNING",
        })
    return {"capOcpu": cap_ocpu, "usedOcpu": used_ocpu,
            "overOcpu": over_ocpu, "capMem": cap_mem,
            "usedMem": used_mem, "overMem": over_mem,
            "over": bool(over_ocpu > 0 or over_mem > 0),
            "instances": instances}


def a1_route(inp):
    refresh = truthy(inp.get("refresh"))
    return _route(
        inp, "a1",
        lambda p: {"ok": True, "profile": p,
                   "a1": format_a1({"usage": inp.get("usage")})},
        {"instances_refresh": refresh})


def a1_health_route(inp):
    refresh = truthy(inp.get("refresh"))
    health = inp.get("health", inp.get("result"))
    return _route(
        inp, "a1-health",
        lambda p: {"ok": True, "profile": p, "health": health},
        {"instances_refresh": refresh})


def audit_helpers(inp):
    return {"resolve_profile": inp.get("profile"),
            "instances": {"cached": True,
                          "refresh": truthy(inp.get("refresh"))}}


def notify_downscale(inp):
    allowed = inp.get("allowed")
    chat = inp.get("bark_chat") or (
        allowed[0] if isinstance(allowed, list) and allowed else None)
    if not truthy(inp.get("token_present")) or not truthy(chat):
        return {"sent": False, "skipped": True, "chat_id": chat,
                "group": "a1-downscale"}
    error = inp.get("error")
    warning = None
    if truthy(error):
        warning = error if isinstance(error, str) else "Exception"
    return {"sent": not truthy(error), "skipped": False,
            "chat_id": chat, "group": "a1-downscale",
            "title": inp.get("title"), "body": inp.get("body"),
            "warning": warning}


def run_downscale(inp):
    label = inp.get("label")
    stage = inp.get("error_stage")
    if stage:
        exc = inp.get("error_text") or ""
        return {
            "task_id": inp.get("task_id"), "profile": inp.get("profile"),
            "append_log": [f"批量降配启动失败：{exc}"],
            "status": "failed",
            "result": {"status": "failed", "total": 0, "success": 0,
                       "fail": 0, "skipped": 0, "done": [],
                       "failed": [{"name": label, "error": exc}],
                       "skipped": []},
            "notify": {"title": "⚠️ A1 批量降配未开始",
                       "body": f"账号 {py_str(label)}：连接失败（{exc}），"
                               "未降配任何实例。",
                       "group": "a1-downscale"},
        }
    result = inp.get("result") if isinstance(inp.get("result"), dict) \
        else {}
    return {
        "task_id": inp.get("task_id"), "profile": inp.get("profile"),
        "append_log": [], "plan": inp.get("plan"),
        "status": result.get("status") or "done",
        "result": result, "clear_cache": inp.get("profile"),
        "execute": {"progress": True, "notify": True,
                    "stop_event": True},
        "set_result": True,
    }


def a1_audit_route(inp):
    cached = inp.get("cached")
    if cached is not None:
        return {"status": 200, "body": cached, "cached": True,
                "cache_key": ["a1-audit"]}
    profiles = inp.get("profiles")
    names = sorted(py_str(p) for p in profiles) \
        if isinstance(profiles, list) else []
    result = inp.get("result") if isinstance(inp.get("result"), dict) \
        else {}
    body = {"ok": True, "summary": result.get("summary"),
            "accounts": result.get("accounts")}
    return {"status": 200, "body": body, "cached": False,
            "cache_key": ["a1-audit"], "cache_put": True,
            "call": {"profiles": names, "resolver": "resolve_profile",
                     "label": True,
                     "instances_refresh": truthy(inp.get("refresh"))}}


def batch_downscale_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}

    def bad(msg):
        return {"status": 400, "body": {"ok": False, "error": msg}}

    if not truthy(body.get("confirm")):
        return bad("批量降配需要确认：请求体须含 confirm=true"
                   "（降配会重启运行中的实例）")
    profile = body.get("profile") or inp.get("default")
    profiles = inp.get("profiles")
    if not isinstance(profiles, list) or profile not in profiles:
        return bad(f"未知账号：{py_str(profile)}")
    ocpu = body.get("target_ocpu")
    if ocpu is None:
        ocpu = 4
    memory = body.get("target_memory")
    if memory is None:
        memory = 24
    if num(ocpu) < 1 or num(memory) < 1:
        return bad("目标 OCPU 与目标内存都必须大于 0")
    if num(memory) < num(ocpu):
        return bad("目标内存（GB）不能小于目标 OCPU 数"
                   "（A1.Flex 要求每台内存 GB 数不小于其 OCPU 数）")
    stage = inp.get("error_stage")
    if stage:
        return err_route(stage, inp.get("error_text"))
    plan = inp.get("plan") if isinstance(inp.get("plan"), dict) else {}
    reason = plan.get("reason") or ""
    if not truthy(plan.get("feasible")):
        return bad(reason)
    actions = plan.get("actions")
    actions = actions if isinstance(actions, list) else []
    if not actions:
        return {"status": 200,
                "body": {"ok": True, "task": None, "profile": profile,
                         "plan": plan, "message": reason}}
    label = inp.get("label") or profile
    n = len(actions)
    audit = {"action": "a1_batch_downscale",
             "username": inp.get("username"),
             "detail": f"{py_str(profile)}（{py_str(label)}）{n} 台 A1 "
                       f"降配到 {py_str(ocpu)} 核/{py_str(memory)}GB"
                       "（只降配、不删除）"}
    create = {"type": "a1_batch_downscale",
              "detail": f"A1 批量降配（{py_str(label)}）：{n} 台 → "
                        f"{py_str(ocpu)} 核/{py_str(memory)}GB",
              "label": f"A1 批量降配（{py_str(label)}）"}
    return {"status": 200, "audit": audit, "create": create,
            "thread": {"daemon": True},
            "body": {"ok": True, "task": inp.get("task_id"),
                     "profile": profile, "plan": plan,
                     "message": "批量降配已开始：运行中实例降配时会重启；"
                                "只降配、不删除任何实例；容量不足时后台"
                                "自动重试，完成后通过 Telegram 与 Bark "
                                "通知。进度见任务页。"}}


def can_launch_route(inp):
    body = inp.get("body") if isinstance(inp.get("body"), dict) else {}
    profile_name = inp.get("profile") or inp.get("default")
    region = inp.get("cli_region") or inp.get("region")
    memory = body.get("memory_gb", body.get("memory"))
    key = [profile_name, region, "can-launch", body.get("shape"),
           body.get("ocpus"), memory]
    stage = inp.get("error_stage")
    if stage in ("resolve_value", "resolve_oci"):
        return err_route(stage, inp.get("error_text"))
    cached = inp.get("cached")
    if cached is not None:
        return {"status": 200, "body": cached, "cached": True,
                "cache_key": key}
    if stage:
        return err_route(stage, inp.get("error_text"))
    can = inp.get("can_launch", inp.get("ok"))
    body_out = {"ok": True, "can_launch": truthy(can),
                "reason": inp.get("reason")}
    return {"status": 200, "body": body_out, "cached": False,
            "cache_key": key, "cache_put": True,
            "call": {"can_launch": True,
                     "refresh": truthy(inp.get("refresh"))}}


def quota_body_defaults(inp):
    return {
        "can_launch": {"shape": None, "ocpus": 0, "memory_gb": 0,
                       "required": ["shape"]},
        "batch_downscale": {"profile": "", "target_ocpu": 4,
                            "target_memory": 24, "confirm": False},
    }


def quota_constants(inp):
    return {
        "ttl": TTL,
        "routes": [
            {"method": "GET", "path": "/api/quota/summary"},
            {"method": "GET", "path": "/api/quota/a1"},
            {"method": "GET", "path": "/api/quota/a1/health"},
            {"method": "GET", "path": "/api/quota/a1/audit"},
            {"method": "POST", "path": "/api/quota/a1/batch-downscale"},
            {"method": "POST", "path": "/api/quota/can-launch"},
        ],
    }


OPS = {
    "clear_quota_cache": clear_quota_cache,
    "quota_cache_get": quota_cache_get,
    "quota_cache_put": quota_cache_put,
    "quota_summary_route": quota_summary_route,
    "format_a1": format_a1,
    "a1_route": a1_route,
    "a1_health_route": a1_health_route,
    "audit_helpers": audit_helpers,
    "notify_downscale": notify_downscale,
    "run_downscale": run_downscale,
    "a1_audit_route": a1_audit_route,
    "batch_downscale_route": batch_downscale_route,
    "can_launch_route": can_launch_route,
    "quota_body_defaults": quota_body_defaults,
    "quota_constants": quota_constants,
}
