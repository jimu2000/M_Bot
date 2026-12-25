// Batch96 pure logic core: handlers_extra last3 scheduled jobs first half
// (VERSION 3.52, zh). Python spec mirror; shadow pool only.
// stdin/stdout JSON, schema_version=1. No network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

type Obj = Map<String, Value>;

fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => {
            if let Some(f) = n.as_f64() {
                if n.is_f64() && f == f.trunc() && f.abs() < 1e15 {
                    return format!("{:.1}", f);
                }
            }
            n.to_string()
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d<'a>(v: Option<&'a Value>) -> Option<&'a Obj> {
    match v { Some(Value::Object(o)) => Some(o), _ => None }
}
fn lst<'a>(v: Option<&'a Value>) -> Vec<&'a Value> {
    match v { Some(Value::Array(a)) => a.iter().collect(), _ => Vec::new() }
}
fn get<'a>(o: Option<&'a Obj>, k: &str) -> Option<&'a Value> { o.and_then(|m| m.get(k)) }
fn or_v<'a>(vals: &[Option<&'a Value>]) -> Option<&'a Value> {
    for v in vals { if truthy(*v) { return *v; } }
    None
}
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    match or_v(vals) { Some(v) => s(Some(v)), None => default.to_string() }
}
fn num(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(t)) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn fmt2(v: Option<&Value>) -> String { format!("{:.2}", num(v).unwrap_or(0.0)) }
fn name_of(item: Option<&Obj>) -> String {
    or_s(&[get(item, "name"), get(item, "display_name")], "?")
}
fn err_stage(inp: &Obj) -> Option<String> {
    match inp.get("error_stage") {
        Some(Value::String(t)) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn err_text(inp: &Obj) -> String { or_s(&[inp.get("error_text"), inp.get("error")], "") }
fn job(notify: Vec<Value>, logs: Vec<String>, calls: Vec<Value>,
       extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!("job"));
    o.insert("notify".into(), json!(notify));
    o.insert("logs".into(), json!(logs));
    o.insert("calls".into(), json!(calls));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn note(chat: Option<&Value>, text: String, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("chat".into(), chat.cloned().unwrap_or(Value::Null));
    o.insert("text".into(), json!(text));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn state_of(inst: Option<&Obj>) -> String {
    or_s(&[get(inst, "state"), get(inst, "lifecycle_state")], "?")
}
fn public_ip(inst: Option<&Obj>) -> String {
    or_s(&[get(inst, "public-ip"), get(inst, "public_ip")], "")
}
fn is_none(v: Option<&Value>) -> bool { matches!(v, None | Some(Value::Null)) }

fn check_instances_job(inp: &Obj) -> Value {
    let monitor = d(inp.get("monitor"));
    let mut last: Obj = d(inp.get("last_states")).cloned().unwrap_or_default();
    let base_extra = |last: &Obj| vec![
        ("last_states", Value::Object(last.clone())),
        ("changes", json!([])), ("started", json!([])),
        ("interval_seconds", json!(600))];
    if !truthy(get(monitor, "on")) {
        return job(vec![], vec!["实例监控未开启，跳过。".into()], vec![],
                   base_extra(&last));
    }
    let chat = get(monitor, "chat");
    if !truthy(chat) {
        return job(vec![], vec!["实例监控未记录通知 chat，跳过。".into()], vec![],
                   base_extra(&last));
    }
    if err_stage(inp).as_deref() == Some("list") {
        let t = err_text(inp);
        return job(vec![note(chat, format!("⚠️ 监控检查失败：{}",
            if t.is_empty() { "查询实例失败".to_string() } else { t }), vec![])],
            vec![], vec![], base_extra(&last));
    }
    let (mut notify, mut logs, mut calls, mut changes, mut started) =
        (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for inst_v in lst(inp.get("instances")) {
        let inst = d(Some(inst_v));
        let iid = s(get(inst, "id"));
        let state = state_of(inst);
        if let Some(prev) = last.get(&iid).cloned() {
            if s(Some(&prev)) != state {
                changes.push(json!({"id": iid, "name": name_of(inst),
                    "prev": s(Some(&prev)), "state": state}));
                notify.push(note(chat, format!("🔔 {}：{} → {}",
                    name_of(inst), s(Some(&prev)), state), vec![]));
            }
        }
        if !iid.is_empty() { last.insert(iid.clone(), json!(state)); }
        if truthy(get(monitor, "autostart")) && state.to_uppercase() == "STOPPED" {
            calls.push(json!({"step": "start", "id": iid}));
            if err_stage(inp).as_deref() == Some("start") {
                let t = err_text(inp);
                notify.push(note(chat, format!("⚠️ {} 自动启动失败：{}",
                    name_of(inst),
                    if t.is_empty() { "启动失败".to_string() } else { t }), vec![]));
            } else {
                started.push(json!(iid));
                notify.push(note(chat, format!("▶️ {} 已自动启动。", name_of(inst)), vec![]));
            }
        }
    }
    let step_errors = d(inp.get("step_errors"));
    for step in ["traffic", "keepalive", "monitor_rules", "cost", "watchdog"] {
        let mut call = Map::new();
        call.insert("step".into(), json!(step));
        if step == "traffic" || step == "keepalive" {
            call.insert("skip_ids".into(), json!(started));
        }
        calls.push(Value::Object(call));
        let ev = get(step_errors, step);
        if truthy(ev) {
            let txt = match ev {
                Some(Value::Bool(_)) => "失败".to_string(),
                other => s(other),
            };
            logs.push(format!("{} 检查失败：{}", step, txt));
        }
    }
    job(notify, logs, calls, vec![
        ("last_states", Value::Object(last)), ("changes", json!(changes)),
        ("started", json!(started)), ("interval_seconds", json!(600))])
}

fn watchdog_patrol(inp: &Obj) -> Value {
    let now = num(inp.get("now")).unwrap_or(0.0);
    let last = num(inp.get("last"));
    let chat = inp.get("chat");
    let now_v = inp.get("now").cloned().unwrap_or(json!(0));
    if let Some(l) = last {
        if now - l < 3600.0 {
            return job(vec![], vec!["看门狗巡检未到间隔（3600 秒），跳过。".into()],
                vec![], vec![("last", inp.get("last").cloned().unwrap_or(Value::Null)),
                ("issues", json!([])), ("signature", json!(""))]);
        }
    }
    if !truthy(inp.get("guard_present")) {
        return job(vec![], vec!["看门狗 guard 密钥未配置，跳过巡检。".into()],
            vec![], vec![("last", now_v), ("issues", json!([])),
            ("signature", json!(""))]);
    }
    let (mut notify, mut logs, mut calls, mut issues) =
        (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let by_region = d(inp.get("instances_by_region"));
    let probe_results = d(inp.get("probe_results"));
    let mut profiles = lst(inp.get("profiles"));
    if profiles.is_empty() { profiles = vec![&Value::Null]; }
    for prof_v in profiles {
        let prof = d(Some(prof_v));
        let mut regions: Vec<String> = lst(get(prof, "regions")).iter()
            .map(|v| s(Some(v))).collect();
        if regions.is_empty() {
            regions = lst(inp.get("regions")).iter().map(|v| s(Some(v))).collect();
        }
        if regions.is_empty() {
            regions = vec![or_s(&[get(prof, "region"),
                get(d(inp.get("cfg")), "region")], "")];
        }
        for region in regions {
            let entry = get(by_region, &region);
            if let Some(eo) = d(entry) {
                if truthy(eo.get("error")) {
                    logs.push(format!("看门狗巡检 {} 查询失败：{}",
                        region, s(eo.get("error"))));
                    continue;
                }
            }
            if matches!(err_stage(inp).as_deref(), Some("list") | Some("attach"))
                && entry.is_none() {
                let t = err_text(inp);
                logs.push(format!("看门狗巡检 {} 查询失败：{}", region,
                    if t.is_empty() { "查询失败".to_string() } else { t }));
                continue;
            }
            for inst_v in lst(entry) {
                let inst = d(Some(inst_v));
                if state_of(inst).to_uppercase() != "RUNNING" { continue; }
                let ip = public_ip(inst);
                if ip.is_empty() { continue; }
                if truthy(get(inst, "protected")) { continue; }
                if let Some(o) = inst {
                    if o.contains_key("guard_host") && !truthy(o.get("guard_host")) { continue; }
                    if o.contains_key("guard_host_present")
                        && !truthy(o.get("guard_host_present")) { continue; }
                }
                let iid = s(get(inst, "id"));
                let mut probe = d(get(probe_results, &iid));
                if probe.map(|o| o.is_empty()).unwrap_or(true) {
                    probe = d(get(inst, "probe"));
                }
                let stage = s(get(probe, "error_stage"));
                let ptext = or_s(&[get(probe, "error_text"), get(probe, "error")], "");
                if truthy(get(probe, "host_key_changed")) || stage == "probe" {
                    notify.push(note(chat, format!(
                        "⚠️ 看门狗阻断：{}（{}，{}）主机密钥变更，已阻断自动操作。{}",
                        name_of(inst), ip, region, ptext),
                        vec![("group", json!("watchdog-patrol")), ("dual", json!(true))]));
                    issues.push(json!({"id": iid, "name": name_of(inst), "ip": ip,
                        "region": region, "kind": "host_key_changed",
                        "network_only": false}));
                } else if !stage.is_empty() || !ptext.is_empty() {
                    logs.push(format!("看门狗巡检 {}（{}，{}）探活失败：{}",
                        name_of(inst), ip, region,
                        if ptext.is_empty() { stage.clone() } else { ptext }));
                    issues.push(json!({"id": iid, "name": name_of(inst), "ip": ip,
                        "region": region, "kind": "probe_error",
                        "network_only": truthy(get(probe, "network_only"))}));
                }
            }
        }
    }
    let records = d(inp.get("records"));
    let mut sig_parts: Vec<String> = issues.iter().map(|i| {
        let id = s(i.get("id"));
        if id.is_empty() { s(i.get("name")) } else { id }
    }).collect();
    sig_parts.sort();
    let signature = sig_parts.join(",");
    if issues.is_empty() {
        calls.push(json!({"step": "record_watchdog", "enabled": true, "signature": ""}));
        return job(notify, logs, calls, vec![("last", now_v),
            ("issues", json!([])), ("signature", json!(""))]);
    }
    if s(get(records, "status")) == "installing" {
        logs.push("看门狗正在安装，跳过重装。".into());
        return job(notify, logs, calls, vec![("last", now_v),
            ("issues", json!(issues)), ("signature", json!(signature))]);
    }
    if s(get(records, "status")) == "failed" {
        let age = match num(get(records, "updated_at")) {
            None => 21600.0, Some(u) => now - u,
        };
        if age < 21600.0 {
            logs.push("看门狗上次重装失败未满 6 小时，跳过。".into());
            return job(notify, logs, calls, vec![("last", now_v),
                ("issues", json!(issues)), ("signature", json!(signature))]);
        }
    }
    let network_only = issues.iter().all(|i| truthy(i.get("network_only")))
        || truthy(get(records, "network_only"));
    let should = match inp.get("should_notify") {
        None | Some(Value::Null) => signature != s(get(records, "signature")),
        v => truthy(v),
    };
    if should {
        let names: Vec<String> = issues.iter().map(|i| s(i.get("name"))).collect();
        notify.push(note(chat, format!("⚠️ 看门狗异常：{}，将{}。",
            names.join("、"), if network_only { "网络修复" } else { "自动重装" }),
            vec![("group", json!("watchdog-patrol")), ("dual", json!(true))]));
        calls.push(json!({"step": "mark_notified", "signature": signature}));
    }
    calls.push(json!({"step": "schedule_reinstall", "signature": signature,
        "network_only": network_only, "force": !network_only}));
    job(notify, logs, calls, vec![("last", now_v),
        ("issues", json!(issues)), ("signature", json!(signature))])
}

fn monitor_rules_step(inp: &Obj) -> Value {
    let rules: Vec<Option<&Obj>> = lst(inp.get("rules")).iter()
        .map(|v| d(Some(v)))
        .filter(|r| match get(*r, "enabled") { None => true, v => truthy(v) })
        .collect();
    let chat = inp.get("chat_id");
    if rules.is_empty() {
        return job(vec![], vec!["监控规则未启用，跳过。".into()], vec![],
            vec![("needs_auto_stop", json!(false))]);
    }
    if !truthy(chat) {
        return job(vec![], vec!["监控规则未记录通知 chat，跳过。".into()], vec![],
            vec![("needs_auto_stop", json!(false))]);
    }
    let instances = inp.get("instances");
    if is_none(instances) && err_stage(inp).as_deref() == Some("list") {
        let t = err_text(inp);
        return job(vec![note(chat, format!("⚠️ 监控规则检查失败：{}",
            if t.is_empty() { "查询实例失败".to_string() } else { t }), vec![])],
            vec![], vec![], vec![("needs_auto_stop", json!(false))]);
    }
    let (mut notify, logs, mut calls) = (Vec::new(), Vec::new(), Vec::new());
    let mut changes: Vec<Value> = lst(inp.get("changes")).iter()
        .map(|v| (*v).clone()).collect();
    if changes.is_empty() {
        if let Some(Value::Array(arr)) = instances {
            let prev_states = d(inp.get("prev_states"));
            for inst_v in arr {
                let inst = d(Some(inst_v));
                let iid = s(get(inst, "id"));
                let state = state_of(inst);
                if let Some(prev) = get(prev_states, &iid) {
                    if s(Some(prev)) != state {
                        changes.push(json!({"id": iid, "name": name_of(inst),
                            "prev": s(Some(prev)), "state": state}));
                    }
                }
            }
        }
    }
    for rule in rules {
        let stop_notify = match get(rule, "stop_notify") {
            None => true, v => truthy(v),
        };
        if stop_notify {
            for ch in &changes {
                let cho = d(Some(ch));
                if s(get(cho, "state")).to_uppercase() == "STOPPED" {
                    notify.push(note(chat, format!("🔔 {} 已停止（{} → STOPPED）。",
                        name_of(cho), s(get(cho, "prev"))), vec![]));
                }
            }
        }
        let used: Option<&Value> = match rule {
            Some(o) if o.contains_key("used_gb") => o.get("used_gb"),
            _ => inp.get("used_gb"),
        };
        let threshold_v: Option<&Value> = match rule {
            Some(o) if o.contains_key("threshold_gb") => o.get("threshold_gb"),
            _ => get(rule, "threshold"),
        };
        let threshold = num(threshold_v);
        if is_none(used) || threshold.is_none() { continue; }
        let threshold = threshold.unwrap();
        if num(used).unwrap_or(0.0) < threshold { continue; }
        let rname = or_s(&[get(rule, "name")], "监控规则");
        if truthy(get(rule, "auto_stop")) || s(get(rule, "action")) == "auto_stop" {
            let mut targets: Vec<String> = lst(get(rule, "instance_ids")).iter()
                .map(|v| s(Some(v))).collect();
            if targets.is_empty() {
                if let Some(Value::Array(arr)) = instances {
                    targets = arr.iter()
                        .filter(|i| state_of(d(Some(i))).to_uppercase() == "RUNNING")
                        .map(|i| s(get(d(Some(i)), "id"))).collect();
                }
            }
            calls.push(json!({"step": "auto_stop", "rule": rname, "ids": targets}));
            if truthy(inp.get("stop_error")) || err_stage(inp).as_deref() == Some("other") {
                let t = err_text(inp);
                let t = if !t.is_empty() { t } else { s(inp.get("stop_error")) };
                notify.push(note(chat, format!("⚠️ {} 自动停止失败：{}", rname,
                    if t.is_empty() { "停止失败".to_string() } else { t }), vec![]));
            } else {
                calls.push(json!({"step": "record_rule", "scope": "all_rules",
                    "rule": rname}));
                notify.push(note(chat, format!(
                    "🛑 {} 流量 {} GB 已达阈值 {} GB，已自动停止。",
                    rname, fmt2(used), s(threshold_v)), vec![]));
            }
        } else {
            notify.push(note(chat, format!("⚠️ {} 流量 {} GB 已达阈值 {} GB。",
                rname, fmt2(used), s(threshold_v)), vec![]));
        }
    }
    job(notify, logs, calls, vec![("needs_auto_stop", json!(false))])
}

fn traffic_guard_step(inp: &Obj) -> Value {
    let mut calls = Vec::new();
    for prof_v in lst(inp.get("profiles")) {
        let prof = d(Some(prof_v));
        let pname = or_s(&[get(prof, "name"), get(prof, "profile")], "DEFAULT");
        let present = pname == "DEFAULT" && !is_none(get(prof, "instances"));
        calls.push(json!({"step": "traffic_guard_profile", "profile": pname,
            "instances_present": present}));
    }
    let n = calls.len();
    job(vec![], vec![], calls, vec![("profiles", json!(n))])
}

fn traffic_guard_profile(inp: &Obj) -> Value {
    let cfg = d(inp.get("cfg"));
    let profile = or_s(&[inp.get("profile")], "DEFAULT");
    if !truthy(get(cfg, "enabled")) {
        return job(vec![], vec![format!("流量看门狗（{}）未开启，跳过。", profile)],
            vec![], vec![]);
    }
    let chat = or_v(&[get(cfg, "chat"), inp.get("monitor_chat")]);
    let notify_on = match get(cfg, "notify") { None => true, v => truthy(v) };
    if notify_on && !truthy(chat) {
        return job(vec![],
            vec![format!("流量看门狗（{}）未记录通知 chat，跳过。", profile)],
            vec![], vec![]);
    }
    let mut instances: Option<&Value> = inp.get("instances");
    if is_none(instances) && profile != "DEFAULT" {
        if matches!(err_stage(inp).as_deref(), Some("list") | Some("attach")) {
            let t = err_text(inp);
            let notify = if notify_on { vec![note(chat, format!(
                "⚠️ 流量看门狗查实例失败（{}）：{}", profile,
                if t.is_empty() { "查询失败".to_string() } else { t }), vec![])] }
                else { vec![] };
            return job(notify, vec![], vec![], vec![]);
        }
        instances = inp.get("fetched_instances");
    }
    let used: Option<&Value> = if inp.contains_key("used_gb") {
        inp.get("used_gb")
    } else { inp.get("used") };
    let threshold_v: Option<&Value> = match cfg {
        Some(o) if o.contains_key("threshold_gb") => o.get("threshold_gb"),
        _ => get(cfg, "threshold"),
    };
    if is_none(used) {
        let notify = if notify_on { vec![note(chat, format!(
            "⚠️ 流量看门狗检查失败（{}）：用量查询失败。", profile), vec![])] }
            else { vec![] };
        return job(notify, vec![], vec![], vec![]);
    }
    let should = match inp.get("should") { None => true, v => truthy(v) };
    if !should {
        return job(vec![], vec![format!("流量看门狗（{}）未达阈值，跳过。", profile)],
            vec![], vec![]);
    }
    let mut calls = vec![json!({"step": "record_trigger", "profile": profile})];
    let action = or_s(&[get(cfg, "action")], "notify");
    if action == "notify" {
        let notify = if notify_on { vec![note(chat, format!(
            "⚠️ 流量提醒（{}）：已用 {} GB，阈值 {} GB。恢复请到菜单 37。",
            profile, fmt2(used), s(threshold_v)), vec![])] } else { vec![] };
        return job(notify, vec![], calls, vec![]);
    }
    if is_none(instances) {
        if matches!(err_stage(inp).as_deref(), Some("list") | Some("attach")) {
            let t = err_text(inp);
            let notify = if notify_on { vec![note(chat, format!(
                "⚠️ 流量已超阈值（{}），但查实例失败，未能执行：{}", profile,
                if t.is_empty() { "查询失败".to_string() } else { t }), vec![])] }
                else { vec![] };
            return job(notify, vec![], calls, vec![]);
        }
        instances = inp.get("fetched_instances");
    }
    let verb = if action == "block" { "阻断出站" } else { "限速" };
    let scope: Vec<String> = lst(get(cfg, "instance_ids")).iter()
        .map(|v| s(Some(v))).collect();
    let running: Vec<Option<&Obj>> = lst(instances).iter()
        .map(|v| d(Some(v)))
        .filter(|i| state_of(*i).to_uppercase() == "RUNNING"
            && (scope.is_empty() || scope.contains(&s(get(*i, "id")))))
        .collect();
    let run = d(inp.get("run_result"));
    let (ok_names, failed_names): (Vec<String>, Vec<String>) =
        if err_stage(inp).as_deref() == Some("other") || truthy(get(run, "error")) {
            (vec![], running.iter().map(|i| name_of(*i)).collect())
        } else if run.map(|o| !o.is_empty()).unwrap_or(false) {
            (lst(get(run, "ok")).iter().map(|v| s(Some(v))).collect(),
             lst(get(run, "failed")).iter().map(|v| s(Some(v))).collect())
        } else {
            (running.iter().map(|i| name_of(*i)).collect(), vec![])
        };
    calls.push(json!({"step": "guard_run", "action": action,
        "ids": running.iter().map(|i| s(get(*i, "id"))).collect::<Vec<_>>()}));
    let mut lines = vec![format!(
        "🛡️ 流量看门狗（{}）：已用 {} GB，阈值 {} GB，已{}。",
        profile, fmt2(used), s(threshold_v), verb)];
    if running.is_empty() {
        lines.push("无运行中的实例。".into());
    } else {
        if !ok_names.is_empty() {
            lines.push(format!("已执行：{}", ok_names.join("、")));
        }
        if !failed_names.is_empty() {
            lines.push(format!("未执行：{}", failed_names.join("、")));
        }
    }
    lines.push("恢复请到菜单 37。".into());
    let notify = if notify_on {
        vec![note(chat, lines.join("\n"), vec![])]
    } else { vec![] };
    job(notify, vec![], calls, vec![])
}

fn keepalive_step(inp: &Obj) -> Value {
    let cfg = d(inp.get("cfg"));
    let mut state: Obj = d(inp.get("state")).cloned().unwrap_or_default();
    let mut targets: Vec<String> = lst(get(cfg, "targets")).iter()
        .map(|v| s(Some(v))).collect();
    if targets.is_empty() {
        targets = lst(get(cfg, "instance_ids")).iter()
            .map(|v| s(Some(v))).collect();
    }
    let mut failures: Obj = d(state.get("failures")).cloned().unwrap_or_default();
    let mut gave_up: Vec<String> = lst(state.get("gave_up")).iter()
        .map(|v| s(Some(v))).collect();
    if targets.is_empty() {
        return job(vec![], vec!["停机保活未配置目标，跳过。".into()], vec![],
            vec![("state", Value::Object(state)), ("changed", json!(false))]);
    }
    let chat = or_v(&[state.get("chat"), inp.get("monitor_chat")]);
    if !truthy(chat) {
        return job(vec![], vec!["停机保活未记录通知 chat，跳过。".into()], vec![],
            vec![("state", Value::Object(state)), ("changed", json!(false))]);
    }
    let mut skip: Vec<String> = lst(inp.get("skip_ids")).iter()
        .map(|v| s(Some(v))).collect();
    skip.extend(gave_up.iter().cloned());
    let mut todo: Vec<String> = targets.iter()
        .filter(|t| !skip.contains(t)).cloned().collect();
    todo.sort();
    if todo.is_empty() {
        return job(vec![], vec!["停机保活目标均已放弃或跳过。".into()], vec![],
            vec![("state", Value::Object(state)), ("changed", json!(false))]);
    }
    if is_none(inp.get("instances")) {
        let t = err_text(inp);
        return job(vec![note(chat, format!("⚠️ 保活检查失败：{}",
            if t.is_empty() { "查询实例失败".to_string() } else { t }), vec![])],
            vec![], vec![],
            vec![("state", Value::Object(state)), ("changed", json!(false))]);
    }
    let max_fail = num(get(cfg, "max_failures")).unwrap_or(3.0) as i64;
    let max_fail = if max_fail == 0 { 3 } else { max_fail };
    let start_results = d(inp.get("start_results"));
    let (mut notify, mut calls, mut changed) = (Vec::new(), Vec::new(), false);
    for iid in &todo {
        let inst = lst(inp.get("instances")).iter()
            .map(|v| d(Some(v)))
            .find(|i| &s(get(*i, "id")) == iid);
        let inst = match inst { Some(i) => i, None => continue };
        let name = match or_v(&[get(inst, "name"), get(inst, "display_name")]) {
            Some(v) => s(Some(v)),
            None => if iid.is_empty() { "?".to_string() } else {
                let tail: String = iid.chars().rev().take(4)
                    .collect::<String>().chars().rev().collect();
                format!("…{}", tail)
            },
        };
        if state_of(inst).to_uppercase() != "STOPPED" {
            if failures.remove(iid).is_some() {
                changed = true;
                calls.push(json!({"step": "record_success", "id": iid}));
            }
            continue;
        }
        calls.push(json!({"step": "start", "id": iid}));
        let result = d(get(start_results, iid));
        let failed = truthy(get(result, "error"))
            || err_stage(inp).as_deref() == Some("start");
        if failed {
            let count = num(failures.get(iid)).unwrap_or(0.0) as i64 + 1;
            failures.insert(iid.clone(), json!(count));
            changed = true;
            calls.push(json!({"step": "record_failure", "id": iid, "count": count}));
            let etext = {
                let a = s(get(result, "error"));
                let a = if !a.is_empty() { a } else { err_text(inp) };
                if a.is_empty() { "启动失败".to_string() } else { a }
            };
            if count >= max_fail {
                if !gave_up.contains(iid) { gave_up.push(iid.clone()); }
                notify.push(note(chat, format!(
                    "⚠️ {} 保活连续启动失败 {} 次，已放弃自动启动。", name, count),
                    vec![]));
            } else {
                notify.push(note(chat, format!(
                    "⚠️ {} 保活启动失败（第 {} 次）：{}", name, count, etext),
                    vec![]));
            }
        } else {
            failures.remove(iid);
            changed = true;
            calls.push(json!({"step": "record_success", "id": iid}));
            notify.push(note(chat, format!("▶️ {} 已保活启动。", name), vec![]));
        }
    }
    gave_up.sort();
    state.insert("failures".into(), Value::Object(failures));
    state.insert("gave_up".into(), json!(gave_up));
    if changed { calls.push(json!({"step": "save_state"})); }
    job(notify, vec![], calls,
        vec![("state", Value::Object(state)), ("changed", json!(changed))])
}

fn daily_report_job(inp: &Obj) -> Value {
    let daily = d(inp.get("daily"));
    if !truthy(get(daily, "on")) {
        return job(vec![], vec!["每日报告未开启，跳过。".into()], vec![], vec![]);
    }
    let chat = or_v(&[get(daily, "chat"), inp.get("notify_chat")]);
    if !truthy(chat) {
        return job(vec![],
            vec!["每日报告未记录通知 chat，请到菜单 29 开启。".into()],
            vec![json!({"step": "record_daily", "status": "no_chat"})], vec![]);
    }
    let mut calls = Vec::new();
    if !truthy(get(daily, "chat")) && truthy(inp.get("notify_chat")) {
        calls.push(json!({"step": "update_bot_data",
            "daily_chat": inp.get("notify_chat").cloned().unwrap_or(Value::Null)}));
    }
    if err_stage(inp).as_deref() == Some("summary") {
        calls.push(json!({"step": "record_daily", "status": "failed"}));
        let t = err_text(inp);
        return job(vec![], vec![format!("每日报告生成失败：{}",
            if t.is_empty() { "生成失败".to_string() } else { t })], calls, vec![]);
    }
    let summary = d(inp.get("summary"));
    let text = if truthy(get(summary, "text")) {
        s(get(summary, "text"))
    } else {
        let mut lines = vec!["📊 每日报告".to_string()];
        if truthy(get(summary, "monthly")) {
            lines.push(s(get(summary, "monthly")));
        }
        for item in lst(inp.get("items")) {
            if let Some(iobj) = d(Some(item)) {
                lines.push(s(iobj.get("text")));
            } else {
                lines.push(s(Some(item)));
            }
        }
        lines.join("\n")
    };
    let profile = or_s(&[get(summary, "profile"), inp.get("profile")], "DEFAULT");
    if err_stage(inp).as_deref() == Some("send") {
        calls.push(json!({"step": "record_daily", "status": "send_failed",
            "profile": profile}));
        let t = err_text(inp);
        return job(vec![], vec![format!("每日报告发送失败：{}",
            if t.is_empty() { "发送失败".to_string() } else { t })], calls,
            vec![("raised", json!(true))]);
    }
    calls.push(json!({"step": "record_daily", "status": "sent",
        "profile": profile}));
    job(vec![note(chat, text, vec![])], vec![], calls,
        vec![("raised", json!(false))])
}

fn ssl_check_job(inp: &Obj) -> Value {
    let cfg = d(inp.get("cfg"));
    let mut domains: Vec<String> = lst(get(cfg, "domains")).iter()
        .map(|v| s(Some(v))).collect();
    if domains.is_empty() {
        domains = lst(inp.get("domains")).iter().map(|v| s(Some(v))).collect();
    }
    let reminded: Vec<String> = lst(get(cfg, "reminded")).iter()
        .map(|v| s(Some(v))).collect();
    let reminded_sorted = reminded.clone();
    if domains.is_empty() {
        return job(vec![], vec!["SSL 监控未配置域名，跳过。".into()], vec![],
            vec![("reminded", json!(reminded_sorted)), ("changed", json!(false))]);
    }
    let chat = or_v(&[get(cfg, "chat"), inp.get("monitor_chat")]);
    if !truthy(chat) {
        return job(vec![], vec!["SSL 监控未记录通知 chat，跳过。".into()], vec![],
            vec![("reminded", json!(reminded_sorted)), ("changed", json!(false))]);
    }
    let ready = match inp.get("check_ready") { None => true, v => truthy(v) };
    if !ready {
        return job(vec![], vec!["SSL 检查未就绪，跳过。".into()], vec![],
            vec![("reminded", json!(reminded_sorted)), ("changed", json!(false))]);
    }
    let mut by_domain: Vec<(String, Option<&Obj>)> = Vec::new();
    match inp.get("results") {
        Some(Value::Object(o)) => {
            for (k, v) in o { by_domain.push((k.clone(), d(Some(v)))); }
        }
        other => {
            for r in lst(other) {
                by_domain.push((s(get(d(Some(r)), "domain")), d(Some(r))));
            }
        }
    }
    let (mut notify, mut calls, mut changed) = (Vec::new(), Vec::new(), false);
    let mut new_reminded = reminded.clone();
    for domain in &domains {
        let result = by_domain.iter().find(|(k, _)| k == domain)
            .map(|(_, v)| *v).unwrap_or(None);
        if truthy(get(result, "error")) || err_stage(inp).as_deref() == Some("probe") {
            let a = s(get(result, "error"));
            let a = if !a.is_empty() { a } else { err_text(inp) };
            notify.push(note(chat, format!("⚠️ SSL 检查失败：{}：{}", domain,
                if a.is_empty() { "检查失败".to_string() } else { a }), vec![]));
            continue;
        }
        let days = match num(get(result, "days")) {
            None => continue, Some(x) => x as i64,
        };
        let due = days <= 30;
        if due && !new_reminded.contains(domain) {
            let text = if days < 0 {
                format!("🔒 {} 证书已过期（{} 天前）。", domain, -days)
            } else if days == 0 {
                format!("🔒 {} 证书今天到期。", domain)
            } else {
                format!("🔒 {} 证书还有 {} 天到期。", domain, days)
            };
            notify.push(note(chat, text, vec![]));
            new_reminded.push(domain.clone());
            changed = true;
        } else if !due && new_reminded.contains(domain) {
            new_reminded.retain(|x| x != domain);
            changed = true;
        }
    }
    new_reminded.sort();
    if changed {
        calls.push(json!({"step": "save_state", "reminded": new_reminded}));
    }
    job(notify, vec![], calls,
        vec![("reminded", json!(new_reminded)), ("changed", json!(changed))])
}

fn billing_check_job(inp: &Obj) -> Value {
    let outcome = d(inp.get("outcome"));
    let results: Vec<Option<&Obj>> = lst(get(outcome, "results")).iter()
        .map(|v| d(Some(v))).collect();
    let mut calls = vec![json!({"step": "run_billing_check",
        "profiles": results.iter()
            .map(|r| or_s(&[get(*r, "profile")], "DEFAULT")).collect::<Vec<_>>(),
        "stop_paid": true, "manual": false})];
    let (mut logs, mut alerts) = (Vec::new(), Vec::new());
    let mut any_error = false;
    let mut live_ids = Map::new();
    for r in &results {
        if truthy(get(*r, "error")) {
            any_error = true;
            logs.push(format!("账单检查 {} 失败：{}",
                or_s(&[get(*r, "profile")], "DEFAULT"), s(get(*r, "error"))));
        }
        for a in lst(get(*r, "alerts")) { alerts.push(a.clone()); }
        if let Some(o) = d(get(*r, "live_ids")) {
            for (k, v) in o { live_ids.insert(k.clone(), v.clone()); }
        }
    }
    for a in lst(get(outcome, "alerts")) { alerts.push(a.clone()); }
    if !any_error {
        let prune = d(inp.get("prune_result"));
        if truthy(get(prune, "error")) || err_stage(inp).as_deref() == Some("other") {
            let a = s(get(prune, "error"));
            let a = if !a.is_empty() { a } else { err_text(inp) };
            logs.push(format!("账单记录清理失败：{}",
                if a.is_empty() { "清理失败".to_string() } else { a }));
        } else {
            let removed: Vec<Value> = lst(get(prune, "removed")).iter()
                .map(|v| (*v).clone()).collect();
            let n = removed.len();
            calls.push(json!({"step": "prune_records",
                "live_ids": Value::Object(live_ids), "removed": removed}));
            if n > 0 { logs.push(format!("账单记录已清理 {} 条。", n)); }
        }
    } else {
        logs.push("账单检查有失败，跳过记录清理。".into());
    }
    if alerts.is_empty() {
        return job(vec![], logs, calls, vec![("alerts", json!(0))]);
    }
    let chat = inp.get("chat_id");
    if !truthy(chat) {
        logs.push("账单告警未记录通知 chat，跳过发送。".into());
        let n = alerts.len();
        return job(vec![], logs, calls, vec![("alerts", json!(n))]);
    }
    let mut lines = vec!["⚠️ 账单告警".to_string()];
    for a in &alerts {
        if let Some(ao) = d(Some(a)) {
            lines.push(or_s(&[ao.get("text")], &format!("{}：{} {}",
                or_s(&[ao.get("profile")], "DEFAULT"),
                s(ao.get("amount")), s(ao.get("currency"))).trim().to_string()));
        } else {
            lines.push(s(Some(a)));
        }
    }
    for r in &results {
        let pname = or_s(&[get(*r, "profile")], "DEFAULT");
        if truthy(get(*r, "has_paid")) {
            let stopped: Vec<String> = lst(get(*r, "stopped")).iter()
                .map(|v| s(Some(v))).collect();
            let stop_errors: Vec<String> = lst(get(*r, "stop_errors")).iter()
                .map(|v| s(Some(v))).collect();
            let paid_running: Vec<String> = lst(get(*r, "paid_running")).iter()
                .map(|v| s(Some(v))).collect();
            if !stopped.is_empty() {
                lines.push(format!("{} 已停止付费实例：{}", pname, stopped.join("、")));
            }
            if !stop_errors.is_empty() {
                lines.push(format!("{} 停止失败：{}", pname, stop_errors.join("、")));
            }
            if !paid_running.is_empty() {
                lines.push(format!("{} 仍在运行的付费实例：{}",
                    pname, paid_running.join("、")));
            }
        }
    }
    let n = alerts.len();
    job(vec![note(chat, lines.join("\n"),
        vec![("group", json!("oracle-billing")), ("dual", json!(true)),
             ("pin", json!(true))])],
        logs, calls, vec![("alerts", json!(n))])
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "check_instances_job" => check_instances_job(inp),
        "watchdog_patrol" => watchdog_patrol(inp),
        "monitor_rules_step" => monitor_rules_step(inp),
        "traffic_guard_step" => traffic_guard_step(inp),
        "traffic_guard_profile" => traffic_guard_profile(inp),
        "keepalive_step" => keepalive_step(inp),
        "daily_report_job" => daily_report_job(inp),
        "ssl_check_job" => ssl_check_job(inp),
        "billing_check_job" => billing_check_job(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    if raw.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false, "error": {"code": "bad_input",
            "message": "input too large"}}));
        std::process::exit(1);
    }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let req = match parsed {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_json",
                "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        println!("{}", json!({"ok": false, "error": {"code": "bad_schema_version",
            "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = obj.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let inp = match obj.get("input") {
        Some(Value::Object(o)) => o,
        Some(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "input must be object"}}));
            std::process::exit(1);
        }
        None => &empty,
    };
    match dispatch(op, inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "unknown_op",
                "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Obj { v.as_object().unwrap().clone() }
    #[test]
    fn monitor_off_silent() {
        let r = check_instances_job(&inp(json!({"monitor": {"on": false}})));
        assert_eq!(r["notify"].as_array().unwrap().len(), 0);
    }
    #[test]
    fn watchdog_interval() {
        let r = watchdog_patrol(&inp(json!({"now": 100, "last": 99,
            "guard_present": true})));
        assert_eq!(r["issues"].as_array().unwrap().len(), 0);
    }
    #[test]
    fn ssl_due() {
        let r = ssl_check_job(&inp(json!({"cfg": {"domains": ["example.com"],
            "chat": 1}, "results": {"example.com": {"days": 0}}})));
        assert!(r["notify"][0]["text"].as_str().unwrap().contains("今天到期"));
    }
    #[test]
    fn billing_no_alerts() {
        let r = billing_check_job(&inp(json!({"outcome": {"results": []}})));
        assert_eq!(r["alerts"], json!(0));
    }
}
