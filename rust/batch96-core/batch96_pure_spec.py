"""Batch96 pure spec: tgbot/handlers_extra last3 scheduled jobs first half
(VERSION 3.52, zh). Synthetic profile/instances; credentials only as
presence flags; time is an input. Side effects as markers."""
import copy

def s(v):
    if v is None: return ""
    if isinstance(v, bool): return "True" if v else "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15: return f"{v:.1f}"
    return str(v)
def truthy(v): return bool(v)
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
def or_val(*opts, default=None):
    for o in opts:
        if truthy(o): return o
    return default
def num(v, default=None):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, (int, float)): return v
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
    return default
def fmt2(v):
    n = num(v, 0)
    return f"{float(n):.2f}"
def name_of(item, default="?"):
    item = d(item)
    return s(or_val(item.get("name"), item.get("display_name"), default=default))
def err_stage(inp):
    v = inp.get("error_stage")
    return v if isinstance(v, str) and v else None
def err_text(inp):
    return s(or_val(inp.get("error_text"), inp.get("error"), default=""))
def job(notify=None, logs=None, calls=None, **kw):
    r = {"ok": True, "action": "job", "notify": notify or [],
         "logs": logs or [], "calls": calls or []}
    r.update(kw); return r
def note(chat, text, **kw):
    n = {"chat": chat, "text": text}; n.update(kw); return n
def state_of(inst):
    return s(or_val(d(inst).get("state"), d(inst).get("lifecycle_state"), default="?"))
def public_ip(inst):
    inst = d(inst)
    return s(or_val(inst.get("public-ip"), inst.get("public_ip"), default=""))

# --- check_instances_job ---
def check_instances_job(inp):
    monitor = d(inp.get("monitor"))
    last = copy.deepcopy(d(inp.get("last_states")))
    if not truthy(monitor.get("on")):
        return job(logs=["实例监控未开启，跳过。"], last_states=last,
                   changes=[], started=[], interval_seconds=600)
    chat = monitor.get("chat")
    if not truthy(chat):
        return job(logs=["实例监控未记录通知 chat，跳过。"], last_states=last,
                   changes=[], started=[], interval_seconds=600)
    if err_stage(inp) == "list":
        return job(notify=[note(chat, f"⚠️ 监控检查失败：{err_text(inp) or '查询实例失败'}")],
                   last_states=last, changes=[], started=[], interval_seconds=600)
    notify, logs, calls, changes, started = [], [], [], [], []
    for inst in lst(inp.get("instances")):
        inst = d(inst); iid = s(inst.get("id")); state = state_of(inst)
        prev = last.get(iid)
        if prev is not None and s(prev) != state:
            changes.append({"id": iid, "name": name_of(inst),
                            "prev": s(prev), "state": state})
            notify.append(note(chat, f"🔔 {name_of(inst)}：{s(prev)} → {state}"))
        if iid: last[iid] = state
        if truthy(monitor.get("autostart")) and state.upper() == "STOPPED":
            calls.append({"step": "start", "id": iid})
            if err_stage(inp) == "start":
                notify.append(note(chat, f"⚠️ {name_of(inst)} 自动启动失败：{err_text(inp) or '启动失败'}"))
            else:
                started.append(iid)
                notify.append(note(chat, f"▶️ {name_of(inst)} 已自动启动。"))
    step_errors = d(inp.get("step_errors"))
    for step in ("traffic", "keepalive", "monitor_rules", "cost", "watchdog"):
        call = {"step": step}
        if step in ("traffic", "keepalive"):
            call["skip_ids"] = list(started)
        calls.append(call)
        if truthy(step_errors.get(step)):
            logs.append(f"{step} 检查失败：{s(step_errors.get(step)) if not isinstance(step_errors.get(step), bool) else '失败'}")
    return job(notify=notify, logs=logs, calls=calls, last_states=last,
               changes=changes, started=started, interval_seconds=600)

# --- watchdog_patrol ---
def watchdog_patrol(inp):
    now = num(inp.get("now"), 0); last = num(inp.get("last"))
    chat = inp.get("chat")
    if last is not None and now - last < 3600:
        return job(logs=["看门狗巡检未到间隔（3600 秒），跳过。"],
                   last=last, issues=[], signature="")
    if not truthy(inp.get("guard_present")):
        return job(logs=["看门狗 guard 密钥未配置，跳过巡检。"],
                   last=now, issues=[], signature="")
    notify, logs, calls, issues = [], [], [], []
    by_region = d(inp.get("instances_by_region"))
    probe_results = d(inp.get("probe_results"))
    profiles = lst(inp.get("profiles")) or [{}]
    for prof in profiles:
        prof = d(prof)
        regions = lst(prof.get("regions")) or lst(inp.get("regions")) or \
            [s(or_val(prof.get("region"), d(inp.get("cfg")).get("region"), default=""))]
        for region in regions:
            region = s(region)
            entry = by_region.get(region)
            if isinstance(entry, dict) and truthy(entry.get("error")):
                logs.append(f"看门狗巡检 {region} 查询失败：{s(entry.get('error'))}")
                continue
            if err_stage(inp) in ("list", "attach") and entry is None:
                logs.append(f"看门狗巡检 {region} 查询失败：{err_text(inp) or '查询失败'}")
                continue
            for inst in lst(entry):
                inst = d(inst)
                if state_of(inst).upper() != "RUNNING": continue
                ip = public_ip(inst)
                if not ip: continue
                if truthy(inst.get("protected")): continue
                if "guard_host" in inst and not truthy(inst.get("guard_host")): continue
                if "guard_host_present" in inst and not truthy(inst.get("guard_host_present")): continue
                iid = s(inst.get("id"))
                probe = d(probe_results.get(iid)) or d(inst.get("probe"))
                stage = s(probe.get("error_stage")) or None
                ptext = s(or_val(probe.get("error_text"), probe.get("error"), default=""))
                if truthy(probe.get("host_key_changed")) or stage == "probe":
                    text = (f"⚠️ 看门狗阻断：{name_of(inst)}（{ip}，{region}）"
                            f"主机密钥变更，已阻断自动操作。{ptext}")
                    notify.append(note(chat, text, group="watchdog-patrol", dual=True))
                    issues.append({"id": iid, "name": name_of(inst), "ip": ip,
                                   "region": region, "kind": "host_key_changed",
                                   "network_only": False})
                elif stage or ptext:
                    logs.append(f"看门狗巡检 {name_of(inst)}（{ip}，{region}）探活失败：{ptext or stage}")
                    issues.append({"id": iid, "name": name_of(inst), "ip": ip,
                                   "region": region, "kind": "probe_error",
                                   "network_only": truthy(probe.get("network_only"))})
    records = d(inp.get("records"))
    signature = ",".join(sorted(i["id"] or i["name"] for i in issues))
    if not issues:
        calls.append({"step": "record_watchdog", "enabled": True, "signature": ""})
        return job(notify=notify, logs=logs, calls=calls, last=now,
                   issues=[], signature="")
    if s(records.get("status")) == "installing":
        logs.append("看门狗正在安装，跳过重装。")
        return job(notify=notify, logs=logs, calls=calls, last=now,
                   issues=issues, signature=signature)
    if s(records.get("status")) == "failed":
        updated = num(records.get("updated_at"))
        age = 21600 if updated is None else now - updated
        if age < 21600:
            logs.append("看门狗上次重装失败未满 6 小时，跳过。")
            return job(notify=notify, logs=logs, calls=calls, last=now,
                       issues=issues, signature=signature)
    network_only = all(i["network_only"] for i in issues) or truthy(records.get("network_only"))
    should = inp.get("should_notify")
    should = truthy(should) if should is not None else signature != s(records.get("signature"))
    if should:
        kind_text = "网络修复" if network_only else "自动重装"
        names = "、".join(i["name"] for i in issues)
        notify.append(note(chat, f"⚠️ 看门狗异常：{names}，将{kind_text}。",
                           group="watchdog-patrol", dual=True))
        calls.append({"step": "mark_notified", "signature": signature})
    calls.append({"step": "schedule_reinstall", "signature": signature,
                  "network_only": network_only, "force": not network_only})
    return job(notify=notify, logs=logs, calls=calls, last=now,
               issues=issues, signature=signature)

# --- monitor_rules_step ---
def monitor_rules_step(inp):
    rules = [d(r) for r in lst(inp.get("rules")) if truthy(d(r).get("enabled", True))]
    chat = inp.get("chat_id")
    if not rules:
        return job(logs=["监控规则未启用，跳过。"], needs_auto_stop=False)
    if not truthy(chat):
        return job(logs=["监控规则未记录通知 chat，跳过。"], needs_auto_stop=False)
    instances = inp.get("instances")
    if instances is None and err_stage(inp) == "list":
        return job(notify=[note(chat, f"⚠️ 监控规则检查失败：{err_text(inp) or '查询实例失败'}")],
                   needs_auto_stop=False)
    notify, logs, calls = [], [], []
    changes = lst(inp.get("changes"))
    if not changes and isinstance(instances, list):
        prev_states = d(inp.get("prev_states"))
        for inst in instances:
            inst = d(inst); iid = s(inst.get("id")); state = state_of(inst)
            prev = prev_states.get(iid)
            if prev is not None and s(prev) != state:
                changes.append({"id": iid, "name": name_of(inst),
                                "prev": s(prev), "state": state})
    for rule in rules:
        if truthy(rule.get("stop_notify", True)):
            for ch in changes:
                ch = d(ch)
                if s(ch.get("state")).upper() == "STOPPED":
                    notify.append(note(chat, f"🔔 {name_of(ch)} 已停止（{s(ch.get('prev'))} → STOPPED）。"))
        used = rule.get("used_gb", inp.get("used_gb"))
        threshold = num(rule.get("threshold_gb", rule.get("threshold")))
        if used is None or threshold is None: continue
        if num(used, 0) < threshold: continue
        rname = s(or_val(rule.get("name"), default="监控规则"))
        if truthy(rule.get("auto_stop")) or s(rule.get("action")) == "auto_stop":
            targets = [s(x) for x in lst(rule.get("instance_ids"))]
            if not targets and isinstance(instances, list):
                targets = [s(d(i).get("id")) for i in instances
                           if state_of(i).upper() == "RUNNING"]
            calls.append({"step": "auto_stop", "rule": rname, "ids": targets})
            if truthy(inp.get("stop_error")) or err_stage(inp) == "other":
                notify.append(note(chat, f"⚠️ {rname} 自动停止失败：{err_text(inp) or s(inp.get('stop_error')) or '停止失败'}"))
            else:
                calls.append({"step": "record_rule", "scope": "all_rules", "rule": rname})
                notify.append(note(chat, f"🛑 {rname} 流量 {fmt2(used)} GB 已达阈值 {s(threshold)} GB，已自动停止。"))
        else:
            notify.append(note(chat, f"⚠️ {rname} 流量 {fmt2(used)} GB 已达阈值 {s(threshold)} GB。"))
    return job(notify=notify, logs=logs, calls=calls, needs_auto_stop=False)

# --- traffic guard ---
def traffic_guard_step(inp):
    calls = []
    for prof in lst(inp.get("profiles")):
        prof = d(prof); pname = s(or_val(prof.get("name"), prof.get("profile"), default="DEFAULT"))
        calls.append({"step": "traffic_guard_profile", "profile": pname,
                      "instances_present": pname == "DEFAULT" and prof.get("instances") is not None})
    return job(calls=calls, profiles=len(calls))

def traffic_guard_profile(inp):
    cfg = d(inp.get("cfg"))
    profile = s(or_val(inp.get("profile"), default="DEFAULT"))
    if not truthy(cfg.get("enabled")):
        return job(logs=[f"流量看门狗（{profile}）未开启，跳过。"])
    chat = or_val(cfg.get("chat"), inp.get("monitor_chat"))
    notify_on = cfg.get("notify", True)
    if truthy(notify_on) and not truthy(chat):
        return job(logs=[f"流量看门狗（{profile}）未记录通知 chat，跳过。"])
    instances = inp.get("instances")
    if instances is None and profile != "DEFAULT":
        if err_stage(inp) in ("list", "attach"):
            notify = [note(chat, f"⚠️ 流量看门狗查实例失败（{profile}）：{err_text(inp) or '查询失败'}")] if truthy(notify_on) else []
            return job(notify=notify, logs=[])
        instances = lst(inp.get("fetched_instances"))
    used = inp.get("used_gb", inp.get("used"))
    threshold = cfg.get("threshold_gb", cfg.get("threshold"))
    if used is None:
        notify = [note(chat, f"⚠️ 流量看门狗检查失败（{profile}）：用量查询失败。")] if truthy(notify_on) else []
        return job(notify=notify)
    if not truthy(inp.get("should", True)):
        return job(logs=[f"流量看门狗（{profile}）未达阈值，跳过。"])
    calls = [{"step": "record_trigger", "profile": profile}]
    action = s(or_val(cfg.get("action"), default="notify"))
    if action == "notify":
        notify = [note(chat, f"⚠️ 流量提醒（{profile}）：已用 {fmt2(used)} GB，阈值 {s(threshold)} GB。恢复请到菜单 37。")] if truthy(notify_on) else []
        return job(notify=notify, calls=calls)
    if instances is None:
        if err_stage(inp) in ("list", "attach"):
            notify = [note(chat, f"⚠️ 流量已超阈值（{profile}），但查实例失败，未能执行：{err_text(inp) or '查询失败'}")] if truthy(notify_on) else []
            return job(notify=notify, calls=calls)
        instances = lst(inp.get("fetched_instances"))
    verb = "阻断出站" if action == "block" else "限速"
    scope = [s(x) for x in lst(cfg.get("instance_ids"))]
    running = [d(i) for i in lst(instances) if state_of(i).upper() == "RUNNING"
               and (not scope or s(d(i).get("id")) in scope)]
    run = d(inp.get("run_result"))
    if err_stage(inp) == "other" or truthy(run.get("error")):
        ok_names, failed_names = [], [name_of(i) for i in running]
    elif run:
        ok_names = [s(x) for x in lst(run.get("ok"))]
        failed_names = [s(x) for x in lst(run.get("failed"))]
    else:
        ok_names, failed_names = [name_of(i) for i in running], []
    calls.append({"step": "guard_run", "action": action,
                  "ids": [s(i.get("id")) for i in running]})
    lines = [f"🛡️ 流量看门狗（{profile}）：已用 {fmt2(used)} GB，阈值 {s(threshold)} GB，已{verb}。"]
    if not running:
        lines.append("无运行中的实例。")
    else:
        if ok_names: lines.append(f"已执行：{'、'.join(ok_names)}")
        if failed_names: lines.append(f"未执行：{'、'.join(failed_names)}")
    lines.append("恢复请到菜单 37。")
    notify = [note(chat, "\n".join(lines))] if truthy(notify_on) else []
    return job(notify=notify, calls=calls)

# --- keepalive_step ---
def keepalive_step(inp):
    cfg = d(inp.get("cfg")); state = copy.deepcopy(d(inp.get("state")))
    targets = [s(x) for x in lst(cfg.get("targets")) or lst(cfg.get("instance_ids"))]
    failures = copy.deepcopy(d(state.get("failures")))
    gave_up = [s(x) for x in lst(state.get("gave_up"))]
    if not targets:
        return job(logs=["停机保活未配置目标，跳过。"], state=state, changed=False)
    chat = or_val(state.get("chat"), inp.get("monitor_chat"))
    if not truthy(chat):
        return job(logs=["停机保活未记录通知 chat，跳过。"], state=state, changed=False)
    skip = set(s(x) for x in lst(inp.get("skip_ids"))) | set(gave_up)
    todo = sorted(t for t in targets if t not in skip)
    if not todo:
        return job(logs=["停机保活目标均已放弃或跳过。"], state=state, changed=False)
    instances = inp.get("instances")
    if instances is None:
        return job(notify=[note(chat, f"⚠️ 保活检查失败：{err_text(inp) or '查询实例失败'}")],
                   state=state, changed=False)
    by_id = {s(d(i).get("id")): d(i) for i in lst(instances)}
    max_fail = int(num(cfg.get("max_failures"), 3) or 3)
    start_results = d(inp.get("start_results"))
    notify, calls, changed = [], [], False
    for iid in todo:
        inst = by_id.get(iid)
        if inst is None: continue
        name = name_of(inst, default=f"…{iid[-4:]}" if iid else "?")
        if state_of(inst).upper() != "STOPPED":
            if iid in failures:
                failures.pop(iid); changed = True
                calls.append({"step": "record_success", "id": iid})
            continue
        calls.append({"step": "start", "id": iid})
        result = d(start_results.get(iid))
        failed = truthy(result.get("error")) or err_stage(inp) == "start"
        if failed:
            count = int(num(failures.get(iid), 0) or 0) + 1
            failures[iid] = count; changed = True
            calls.append({"step": "record_failure", "id": iid, "count": count})
            etext = s(result.get("error")) or err_text(inp) or "启动失败"
            if count >= max_fail:
                if iid not in gave_up: gave_up.append(iid)
                notify.append(note(chat, f"⚠️ {name} 保活连续启动失败 {count} 次，已放弃自动启动。"))
            else:
                notify.append(note(chat, f"⚠️ {name} 保活启动失败（第 {count} 次）：{etext}"))
        else:
            if iid in failures: failures.pop(iid)
            changed = True
            calls.append({"step": "record_success", "id": iid})
            notify.append(note(chat, f"▶️ {name} 已保活启动。"))
    state["failures"] = failures; state["gave_up"] = sorted(gave_up)
    if changed:
        calls.append({"step": "save_state"})
    return job(notify=notify, calls=calls, state=state, changed=changed)

# --- daily_report_job ---
def daily_report_job(inp):
    daily = d(inp.get("daily"))
    if not truthy(daily.get("on")):
        return job(logs=["每日报告未开启，跳过。"])
    chat = or_val(daily.get("chat"), inp.get("notify_chat"))
    if not truthy(chat):
        return job(logs=["每日报告未记录通知 chat，请到菜单 29 开启。"],
                   calls=[{"step": "record_daily", "status": "no_chat"}])
    calls = []
    if not truthy(daily.get("chat")) and truthy(inp.get("notify_chat")):
        calls.append({"step": "update_bot_data", "daily_chat": inp.get("notify_chat")})
    if err_stage(inp) == "summary":
        calls.append({"step": "record_daily", "status": "failed"})
        return job(logs=[f"每日报告生成失败：{err_text(inp) or '生成失败'}"],
                   calls=calls)
    summary = d(inp.get("summary"))
    if truthy(summary.get("text")):
        text = s(summary.get("text"))
    else:
        lines = ["📊 每日报告"]
        if truthy(summary.get("monthly")):
            lines.append(s(summary.get("monthly")))
        for item in lst(inp.get("items")):
            lines.append(s(d(item).get("text")) if isinstance(item, dict) else s(item))
        text = "\n".join(lines)
    profile = s(or_val(summary.get("profile"), inp.get("profile"), default="DEFAULT"))
    if err_stage(inp) == "send":
        calls.append({"step": "record_daily", "status": "send_failed",
                      "profile": profile})
        return job(logs=[f"每日报告发送失败：{err_text(inp) or '发送失败'}"],
                   calls=calls, raised=True)
    calls.append({"step": "record_daily", "status": "sent", "profile": profile})
    return job(notify=[note(chat, text)], calls=calls, raised=False)

# --- ssl_check_job ---
def ssl_check_job(inp):
    cfg = d(inp.get("cfg"))
    domains = [s(x) for x in lst(cfg.get("domains")) or lst(inp.get("domains"))]
    reminded = [s(x) for x in lst(cfg.get("reminded"))]
    if not domains:
        return job(logs=["SSL 监控未配置域名，跳过。"], reminded=reminded, changed=False)
    chat = or_val(cfg.get("chat"), inp.get("monitor_chat"))
    if not truthy(chat):
        return job(logs=["SSL 监控未记录通知 chat，跳过。"], reminded=reminded, changed=False)
    if not truthy(inp.get("check_ready", True)):
        return job(logs=["SSL 检查未就绪，跳过。"], reminded=reminded, changed=False)
    results = inp.get("results")
    by_domain = {}
    if isinstance(results, dict):
        by_domain = {s(k): d(v) for k, v in results.items()}
    else:
        for r in lst(results):
            by_domain[s(d(r).get("domain"))] = d(r)
    notify, calls, changed = [], [], False
    new_reminded = list(reminded)
    for domain in domains:
        result = by_domain.get(domain, {})
        if truthy(result.get("error")) or err_stage(inp) == "probe":
            notify.append(note(chat, f"⚠️ SSL 检查失败：{domain}：{s(result.get('error')) or err_text(inp) or '检查失败'}"))
            continue
        days = num(result.get("days"))
        if days is None: continue
        days = int(days)
        due = days <= 30
        if due and domain not in new_reminded:
            if days < 0:
                text = f"🔒 {domain} 证书已过期（{-days} 天前）。"
            elif days == 0:
                text = f"🔒 {domain} 证书今天到期。"
            else:
                text = f"🔒 {domain} 证书还有 {days} 天到期。"
            notify.append(note(chat, text))
            new_reminded.append(domain); changed = True
        elif not due and domain in new_reminded:
            new_reminded.remove(domain); changed = True
    if changed:
        calls.append({"step": "save_state", "reminded": sorted(new_reminded)})
    return job(notify=notify, calls=calls, reminded=sorted(new_reminded),
               changed=changed)

# --- billing_check_job ---
def billing_check_job(inp):
    outcome = d(inp.get("outcome"))
    results = [d(r) for r in lst(outcome.get("results"))]
    calls = [{"step": "run_billing_check",
              "profiles": [s(or_val(r.get("profile"), default="DEFAULT")) for r in results],
              "stop_paid": True, "manual": False}]
    logs, alerts = [], []
    any_error = False
    live_ids = {}
    for r in results:
        if truthy(r.get("error")):
            any_error = True
            logs.append(f"账单检查 {s(or_val(r.get('profile'), default='DEFAULT'))} 失败：{s(r.get('error'))}")
        alerts.extend(lst(r.get("alerts")))
        if isinstance(r.get("live_ids"), dict):
            live_ids.update(r.get("live_ids"))
    alerts.extend(lst(outcome.get("alerts")))
    if not any_error:
        prune = d(inp.get("prune_result"))
        if truthy(prune.get("error")) or err_stage(inp) == "other":
            logs.append(f"账单记录清理失败：{s(prune.get('error')) or err_text(inp) or '清理失败'}")
        else:
            removed = lst(prune.get("removed"))
            calls.append({"step": "prune_records", "live_ids": live_ids,
                          "removed": removed})
            if removed:
                logs.append(f"账单记录已清理 {len(removed)} 条。")
    else:
        logs.append("账单检查有失败，跳过记录清理。")
    if not alerts:
        return job(logs=logs, calls=calls, alerts=0)
    chat = inp.get("chat_id")
    if not truthy(chat):
        logs.append("账单告警未记录通知 chat，跳过发送。")
        return job(logs=logs, calls=calls, alerts=len(alerts))
    lines = ["⚠️ 账单告警"]
    for a in alerts:
        if isinstance(a, dict):
            lines.append(s(or_val(a.get("text"), default=
                f"{s(or_val(a.get('profile'), default='DEFAULT'))}：{s(a.get('amount'))} {s(a.get('currency'))}".strip())))
        else:
            lines.append(s(a))
    for r in results:
        pname = s(or_val(r.get("profile"), default="DEFAULT"))
        if truthy(r.get("has_paid")):
            stopped = [s(x) for x in lst(r.get("stopped"))]
            stop_errors = [s(x) for x in lst(r.get("stop_errors"))]
            paid_running = [s(x) for x in lst(r.get("paid_running"))]
            if stopped: lines.append(f"{pname} 已停止付费实例：{'、'.join(stopped)}")
            if stop_errors: lines.append(f"{pname} 停止失败：{'、'.join(stop_errors)}")
            if paid_running: lines.append(f"{pname} 仍在运行的付费实例：{'、'.join(paid_running)}")
    return job(notify=[note(chat, "\n".join(lines), group="oracle-billing",
                            dual=True, pin=True)],
               logs=logs, calls=calls, alerts=len(alerts))

OPS = {
    "check_instances_job": check_instances_job,
    "watchdog_patrol": watchdog_patrol,
    "monitor_rules_step": monitor_rules_step,
    "traffic_guard_step": traffic_guard_step,
    "traffic_guard_profile": traffic_guard_profile,
    "keepalive_step": keepalive_step,
    "daily_report_job": daily_report_job,
    "ssl_check_job": ssl_check_job,
    "billing_check_job": billing_check_job,
}
