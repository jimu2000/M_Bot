#!/usr/bin/env python3
"""Batch70 pure spec: web/routes/monitor (VERSION 3.42).
Synthetic profile/instance only. Side effects are markers (call/save/dispatch).
"""
import math

ACTIONS = ["notify", "block", "limit"]
DEFAULT_PRESETS = [
    {"name": "200GB 日常提醒（推荐）", "threshold_gb": 200, "action": "notify"},
    {"name": "1TB 轻度使用", "threshold_gb": 1024, "action": "notify"},
    {"name": "5TB 半程预警", "threshold_gb": 5120, "action": "limit"},
    {"name": "9TB 封顶保护（推荐阻断）", "threshold_gb": 9216, "action": "block"},
]
KIND_LABELS = {"traffic_guard": "流量看门狗", "keepalive": "停机保活",
               "auto_stop": "流量自动关机"}
ACTION_LABELS = {"notify": "仅通知", "block": "阻断", "limit": "限速"}


def truthy(v):
    return bool(v)


def s(v):
    return v if isinstance(v, str) else ""


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def parse_float(v):
    """Python float() approximation; returns None on failure."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def num_out(x):
    """int if integral else float (threshold int/float)."""
    if x == int(x) and abs(x) < 1e15:
        return int(x)
    return x


def fmt_gb(x):
    v = num_out(x)
    return "%sGB" % (v,)


def labels_of(inp):
    lab = d(inp.get("labels"))
    kind = dict(KIND_LABELS)
    kind.update(d(lab.get("kind")))
    action = dict(ACTION_LABELS)
    action.update(d(lab.get("action")))
    return kind, action


def clean_presets_list(raw):
    out = []
    for item in lst(raw)[:20]:
        if not isinstance(item, dict):
            continue
        t = parse_float(item.get("threshold_gb", item.get("threshold")))
        if t is None or t <= 0 or math.isnan(t) or math.isinf(t):
            continue
        action = item.get("action") if item.get("action") in ACTIONS else "notify"
        name = s(item.get("name")).strip()[:60] or fmt_gb(t)
        out.append({"name": name, "threshold_gb": num_out(t), "action": action})
    if not out:
        return [dict(p) for p in DEFAULT_PRESETS]
    return out


def clean_presets(inp):
    return {"presets": clean_presets_list(inp.get("raw"))}


def resolve_profile_value(profile, profiles, default):
    profiles = lst(profiles)
    if profile in profiles:
        return profile
    if profile in (None, "", "DEFAULT") and default in profiles:
        return default
    return profile


def resolve_monitor_profile(inp):
    if truthy(inp.get("error")):
        return {"error": inp.get("error"), "reload": True}
    return {"profile": resolve_profile_value(inp.get("profile"), inp.get("profiles"),
                                              inp.get("default_profile")),
            "reload": True}


def dispatch_guard(inp):
    profile = inp.get("profile")
    call = {"list_running": True, "refresh": False, "profile": profile,
            "threshold_gb": inp.get("threshold_gb"), "action": inp.get("action"),
            "notify": truthy(inp.get("notify")), "username": inp.get("username")}
    if truthy(inp.get("error_text")):
        return {"results": [{"profile": profile, "instance_id": None,
                             "instance_name": None, "ok": False,
                             "message": "查实例失败：%s" % (inp.get("error_text"),)}],
                "call": call}
    scope = set(lst(inp.get("instance_ids")))
    instances = [i for i in lst(inp.get("instances")) if isinstance(i, dict)]
    if scope:
        instances = [i for i in instances if i.get("id") in scope]
    if not instances:
        return {"results": [{"profile": profile, "instance_id": None,
                             "instance_name": None, "ok": True,
                             "message": "无运行中实例，配置已保存"}],
                "call": call}
    hosts = d(inp.get("hosts"))
    results_in = d(inp.get("results_input"))
    out = []
    for inst in instances:
        iid = inst.get("id")
        name = inst.get("name") or inst.get("display-name") or iid
        entry = {"profile": profile, "instance_id": iid, "instance_name": name}
        if not truthy(hosts.get(iid)):
            entry.update(ok=False, message="无公网 IP 或未配置 SSH 密钥")
            out.append(entry)
            continue
        r = d(results_in.get(iid))
        if truthy(r.get("error")):
            entry.update(ok=False, message=str(r.get("error"))[:200])
            out.append(entry)
            continue
        out_text = s(r.get("out"))
        err_text = s(r.get("err"))
        ok = r.get("code") == 0 and "APPLIED" in out_text
        if ok:
            msg = "已应用"
        else:
            lines = (err_text or out_text).strip().splitlines()
            msg = lines[-1][:200] if lines else "下发失败"
        entry.update(ok=ok, message=msg)
        out.append(entry)
    return {"results": out, "call": call}


def guard_threshold(guard):
    return guard.get("threshold_gb", guard.get("threshold"))


def traffic_rule_dict(guard, kind_labels, action_labels, normalized_ids=None):
    guard = d(guard)
    action = guard.get("action") or "notify"
    ids = normalized_ids if normalized_ids is not None else lst(guard.get("instance_ids"))
    return {
        "id": "traffic_guard", "kind": "traffic_guard",
        "kind_label": kind_labels.get("traffic_guard"),
        "enabled": truthy(guard.get("enabled")), "name": "流量看门狗",
        "instance_id": None, "threshold_gb": guard_threshold(guard),
        "action": action, "action_label": action_labels.get(action, action),
        "notify": truthy(guard["notify"]) if "notify" in guard else True,
        "instance_ids": list(ids), "last_applied": guard.get("last_applied"),
        "source": "traffic_guard", "warning": None,
    }


def traffic_rule(inp):
    kind_labels, action_labels = labels_of(inp)
    return traffic_rule_dict(inp.get("guard"), kind_labels, action_labels,
                             inp.get("normalized_ids"))


def keepalive_rule_dict(iid, enabled, kind_labels):
    return {
        "id": "keepalive:%s" % (iid,), "kind": "keepalive",
        "kind_label": kind_labels.get("keepalive"),
        "enabled": truthy(enabled),
        "name": "停机保活（…%s）" % (str(iid)[-4:],),
        "instance_id": iid, "threshold_gb": None, "action": None,
        "action_label": None, "notify": None,
        "instance_ids": [iid], "last_applied": None,
        "source": "keepalive", "warning": None,
    }


def keepalive_rule(inp):
    kind_labels, _ = labels_of(inp)
    return keepalive_rule_dict(inp.get("id"), inp.get("enabled"), kind_labels)


def stored_rule_dict(rule, kind_labels, warning=None, fmt_threshold=None):
    rule = d(rule)
    kind = rule.get("kind")
    threshold = guard_threshold(rule)
    if kind == "auto_stop":
        fmt = fmt_threshold
        if fmt is None:
            t = parse_float(threshold)
            fmt = fmt_gb(t) if t is not None else "%sGB" % (threshold,)
        label = "流量超 %s 自动关机" % (fmt,)
    else:
        label = None
    instance = rule.get("instance_id", rule.get("instance"))
    return {
        "id": rule.get("id"), "kind": kind,
        "kind_label": kind_labels.get(kind, kind),
        "enabled": truthy(rule.get("enabled")), "name": rule.get("name"),
        "instance_id": instance, "threshold_gb": threshold,
        "action": None, "action_label": label, "notify": None,
        "instance_ids": [instance] if truthy(instance) else [],
        "last_applied": None, "source": "rules",
        "warning": warning if kind == "auto_stop" else None,
    }


def stored_rule(inp):
    kind_labels, _ = labels_of(inp)
    return stored_rule_dict(inp.get("rule"), kind_labels, inp.get("warning"),
                            inp.get("fmt_threshold"))


def keepalive_enabled(v):
    if isinstance(v, dict):
        return truthy(v.get("enabled"))
    return truthy(v)


def get_rules_dict(inp):
    kind_labels, action_labels = labels_of(inp)
    profile = resolve_profile_value(inp.get("profile"), inp.get("profiles"),
                                    inp.get("default_profile"))
    guard = d(inp.get("guard"))
    keepalive = d(inp.get("keepalive"))
    stored = inp.get("stored")
    stored = lst(stored.get("rules")) if isinstance(stored, dict) else lst(stored)
    if truthy(inp.get("load_error")):
        guard, keepalive, stored = {}, {}, []
    auto_open = any(keepalive_enabled(v) for v in keepalive.values())
    rules = [traffic_rule_dict(guard, kind_labels, action_labels)]
    for iid in sorted(keepalive.keys(), key=lambda x: str(x)):
        rules.append(keepalive_rule_dict(iid, keepalive_enabled(keepalive[iid]),
                                         kind_labels))
    for rule in stored:
        if isinstance(rule, dict) and rule.get("kind") != "auto_stop":
            rules.append(stored_rule_dict(rule, kind_labels))
    action = guard.get("action") or "notify"
    return {
        "profile": profile,
        "monitor_enabled": truthy(guard.get("enabled")) or auto_open,
        "auto_open": auto_open,
        "rules": rules,
        "trafficGuard": {
            "enabled": truthy(guard.get("enabled")),
            "threshold_gb": guard_threshold(guard),
            "action": action,
            "action_label": action_labels.get(action, action),
            "notify": truthy(guard["notify"]) if "notify" in guard else True,
            "instance_ids": list(lst(guard.get("instance_ids"))),
            "last_applied": guard.get("last_applied"),
            "profile": guard.get("profile") or profile or "DEFAULT",
            "presets": clean_presets_list(guard.get("presets")),
        },
    }


def get_rules(inp):
    return get_rules_dict(inp)


def monitor_rules_route(inp):
    body = {"ok": True}
    body.update(get_rules_dict(inp))
    body["ok"] = True
    return {"status": 200, "body": body}


def validate_guard_body(body):
    """Returns (error_response_or_None, action, threshold_float)."""
    action = body.get("action") if body.get("action") is not None else "notify"
    if action not in ACTIONS:
        return ({"status": 400, "body": {"ok": False,
                "error": "action 只能是 notify / block / limit"}}, None, None)
    raw_t = body.get("threshold_gb") if body.get("threshold_gb") is not None else 200
    t = parse_float(raw_t)
    if t is None or t <= 0 or math.isnan(t) or math.isinf(t):
        return ({"status": 400, "body": {"ok": False,
                "error": "threshold_gb 必须是正数"}}, None, None)
    return None, action, t


def counts(results):
    ok_n = sum(1 for r in results if isinstance(r, dict) and truthy(r.get("ok")))
    return ok_n, len(results) - ok_n


def update_guard_route(inp):
    body = d(inp.get("body"))
    err, action, t = validate_guard_body(body)
    if err:
        return err
    kind_labels, action_labels = labels_of(inp)
    guard = d(inp.get("guard"))
    profile = resolve_profile_value(body.get("profile"), inp.get("profiles"),
                                    inp.get("default_profile"))
    saved = inp.get("saved")
    if not isinstance(saved, dict):
        saved = dict(guard)
        saved.update({
            "enabled": truthy(body.get("enabled")),
            "threshold_gb": num_out(t), "action": action,
            "notify": truthy(body["notify"]) if "notify" in body else True,
            "instance_ids": list(lst(body.get("instance_ids"))),
            "profile": profile,
        })
        if body.get("presets") is not None:
            saved["presets"] = clean_presets_list(body.get("presets"))
    results = lst(inp.get("results")) if truthy(saved.get("enabled")) else []
    ok_n, fail_n = counts(results)
    s_action = saved.get("action") or action
    return {
        "status": 200,
        "body": {
            "ok": True, "results": results, "succeeded": ok_n, "failed": fail_n,
            "trafficGuard": {
                "enabled": truthy(saved.get("enabled")),
                "threshold_gb": guard_threshold(saved),
                "action": s_action,
                "action_label": action_labels.get(s_action, s_action),
                "notify": truthy(saved["notify"]) if "notify" in saved else True,
                "instance_ids": list(lst(saved.get("instance_ids"))),
                "last_applied": saved.get("last_applied"),
                "profile": saved.get("profile") or profile or "DEFAULT",
                "presets": clean_presets_list(saved.get("presets")),
            },
        },
        "call": {"resolve_profile": profile, "save": True,
                 "dispatch": truthy(saved.get("enabled")),
                 "username": inp.get("username")},
    }


def apply_all_route(inp):
    body = d(inp.get("body"))
    err, action, t = validate_guard_body(body)
    if err:
        return err
    profiles = lst(inp.get("profiles"))
    guards = d(inp.get("guards"))
    results_by = d(inp.get("results_by_profile"))
    results = []
    dispatched = []
    for profile in profiles:
        guard = d(guards.get(profile))
        saved = dict(guard)
        saved.update({"enabled": truthy(body.get("enabled")),
                      "threshold_gb": num_out(t), "action": action,
                      "notify": truthy(body["notify"]) if "notify" in body else True,
                      "instance_ids": [], "profile": profile})
        if truthy(saved.get("enabled")):
            dispatched.append(profile)
            results.extend(lst(results_by.get(profile)))
    if not results_by and isinstance(inp.get("results"), list):
        results = list(inp["results"])
    ok_n, fail_n = counts(results)
    return {"status": 200,
            "body": {"ok": True, "results": results,
                     "succeeded": ok_n, "failed": fail_n},
            "call": {"reload": True, "profiles": profiles,
                     "dispatch_profiles": dispatched,
                     "username": inp.get("username")}}


def create_rule_route(inp):
    if truthy(inp.get("error_text")):
        return {"status": 400, "body": {"ok": False, "error": inp.get("error_text")}}
    kind_labels, _ = labels_of(inp)
    rule = inp.get("rule")
    if not isinstance(rule, dict):
        body = d(inp.get("body"))
        rule = {"id": None, "kind": body.get("kind"), "name": body.get("name"),
                "instance_id": body.get("instance_id"),
                "threshold_gb": body.get("threshold_gb"),
                "enabled": truthy(body.get("enabled"))}
    return {"status": 201,
            "body": {"ok": True, "rule": stored_rule_dict(rule, kind_labels)},
            "call": {"fields": {k: d(inp.get("body")).get(k) for k in
                                ("kind", "name", "instance_id", "threshold_gb",
                                 "enabled", "ack")}}}


def is_projection(rule_id):
    return rule_id == "traffic_guard" or (
        isinstance(rule_id, str) and rule_id.startswith("keepalive:"))


def update_rule_route(inp):
    rule_id = inp.get("id")
    if is_projection(rule_id):
        return {"status": 400, "body": {"ok": False, "error":
                "流量守护 / 停机保活是已有配置的投影，不能在这里修改，只能开关"}}
    if truthy(inp.get("error_text")):
        return {"status": 400, "body": {"ok": False, "error": inp.get("error_text")}}
    if not isinstance(inp.get("rule"), dict):
        return {"status": 404, "body": {"ok": False,
                "error": "监控规则不存在：%s" % (rule_id,)}}
    kind_labels, _ = labels_of(inp)
    body = d(inp.get("body"))
    fields = {k: body[k] for k in ("kind", "name", "instance_id", "threshold_gb",
                                   "enabled", "ack") if body.get(k) is not None}
    return {"status": 200,
            "body": {"ok": True, "rule": stored_rule_dict(inp["rule"], kind_labels)},
            "call": {"fields": fields}}


def delete_rule_route(inp):
    rule_id = inp.get("id")
    if is_projection(rule_id):
        return {"status": 400, "body": {"ok": False, "error":
                "流量守护 / 停机保活是已有配置的投影，不能删除，只能关闭"}}
    if not truthy(inp.get("deleted")):
        return {"status": 404, "body": {"ok": False,
                "error": "监控规则不存在：%s" % (rule_id,)}}
    return {"status": 200, "body": {"ok": True, "rule_id": rule_id}}


def toggle_rule_route(inp):
    rule_id = inp.get("id")
    body = d(inp.get("body"))
    enabled = truthy(body.get("enabled"))
    kind_labels, action_labels = labels_of(inp)
    if rule_id == "traffic_guard":
        guard = d(inp.get("guard"))
        saved = inp.get("saved_guard")
        if not isinstance(saved, dict):
            saved = dict(guard)
            saved["enabled"] = enabled
        return {"status": 200,
                "body": {"ok": True,
                         "rule": traffic_rule_dict(saved, kind_labels, action_labels)},
                "call": {"save_guard": True, "profile": None}}
    if isinstance(rule_id, str) and rule_id.startswith("keepalive:"):
        instance = rule_id[len("keepalive:"):]
        keepalive = d(inp.get("keepalive"))
        if instance not in keepalive:
            return {"status": 404, "body": {"ok": False,
                    "error": "停机保活实例不存在：%s" % (instance,)}}
        saved_enabled = inp.get("saved_keepalive")
        if saved_enabled is None:
            saved_enabled = enabled
        return {"status": 200,
                "body": {"ok": True,
                         "rule": keepalive_rule_dict(instance, saved_enabled,
                                                     kind_labels)},
                "call": {"save_keepalive": True, "instance_id": instance,
                         "reset_state": bool(enabled)}}
    if truthy(inp.get("error_text")):
        return {"status": 400, "body": {"ok": False, "error": inp.get("error_text")}}
    if not isinstance(inp.get("rule"), dict):
        return {"status": 404, "body": {"ok": False,
                "error": "监控规则不存在：%s" % (rule_id,)}}
    rule = dict(inp["rule"])
    rule["enabled"] = enabled
    return {"status": 200,
            "body": {"ok": True, "rule": stored_rule_dict(rule, kind_labels)},
            "call": {"set_enabled": True, "ack": truthy(body.get("ack"))}}


def monitor_body_defaults(inp):
    return {
        "guard": {"enabled": False, "threshold_gb": 200, "action": "notify",
                  "notify": True, "instance_ids": [], "profile": None,
                  "presets": None},
        "rule": {"kind": None, "name": None, "instance_id": None,
                 "threshold_gb": None, "enabled": False, "ack": False},
        "rule_update": {"kind": None, "name": None, "instance_id": None,
                        "threshold_gb": None, "enabled": None, "ack": None},
        "toggle": {"enabled": None, "ack": False},
        "required": {"rule": ["kind"], "toggle": ["enabled"]},
    }


def monitor_constants(inp):
    return {
        "max_presets": 20, "max_name": 60, "actions": list(ACTIONS),
        "default_presets": [dict(p) for p in DEFAULT_PRESETS],
        "routes": [
            {"method": "GET", "path": "/api/monitor/rules"},
            {"method": "POST", "path": "/api/monitor/guard"},
            {"method": "POST", "path": "/api/monitor/guard/apply-all"},
            {"method": "POST", "path": "/api/monitor/rules"},
            {"method": "PUT", "path": "/api/monitor/rules/{rule_id}"},
            {"method": "DELETE", "path": "/api/monitor/rules/{rule_id}"},
            {"method": "POST", "path": "/api/monitor/rules/{rule_id}/toggle"},
        ],
    }


OPS = {
    "clean_presets": clean_presets,
    "resolve_monitor_profile": resolve_monitor_profile,
    "dispatch_guard": dispatch_guard,
    "traffic_rule": traffic_rule, "keepalive_rule": keepalive_rule,
    "stored_rule": stored_rule, "get_rules": get_rules,
    "monitor_rules_route": monitor_rules_route,
    "update_guard_route": update_guard_route,
    "apply_all_route": apply_all_route,
    "create_rule_route": create_rule_route,
    "update_rule_route": update_rule_route,
    "delete_rule_route": delete_rule_route,
    "toggle_rule_route": toggle_rule_route,
    "monitor_body_defaults": monitor_body_defaults,
    "monitor_constants": monitor_constants,
}
