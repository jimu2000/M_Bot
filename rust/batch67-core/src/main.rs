//! Batch67 pure-logic core: web/routes/inspect (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
use serde_json::{json, Map, Value};
use std::io::Read;

const OCID_PREFIX: &str = "ocid1.instance.oc1.";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }

fn py_repr(v: &Value) -> String {
    match v {
        Value::String(t) => format!("'{}'",
            t.replace('\\', "\\\\").replace('\'', "\\'")),
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        other => other.to_string(),
    }
}
fn join_path(base: &Value, name: &str) -> String {
    let b = s(base).trim_end_matches('/');
    if b.is_empty() { name.into() } else { format!("{b}/{name}") }
}

fn op_paths(inp: &Value) -> Value {
    json!({"schedules_file": join_path(get(inp, "data_dir"),
                                       "inspect_schedules.json"),
           "reports_dir": join_path(get(inp, "data_dir"),
                                    "inspect_reports")})
}
fn op_load(inp: &Value) -> Value {
    if truthy(get(inp, "error")) { return json!([]); }
    if get(inp, "data").is_array() { get(inp, "data").clone() }
    else { json!([]) }
}
fn op_save(inp: &Value) -> Value {
    json!({"atomic_write": true, "schedules": arr(get(inp, "schedules"))})
}
fn op_list(inp: &Value) -> Value { json!(arr(get(inp, "schedules"))) }
fn op_get(inp: &Value) -> Value {
    for sc in arr(get(inp, "schedules")) {
        if sc.is_object() && get(&sc, "id") == get(inp, "id") {
            return sc;
        }
    }
    Value::Null
}
fn op_add(inp: &Value) -> Value {
    if truthy(get(inp, "error_text")) {
        return json!([false, get(inp, "error_text")]);
    }
    let targets = get(inp, "targets");
    if !targets.is_array() || arr(targets).is_empty() {
        return json!([false,
            "targets 不能为空（实例 OCID 列表，或 [\"all\"]）"]);
    }
    for t in arr(targets) {
        if t == json!("all") { continue; }
        if !t.is_string() || !s(&t).starts_with(OCID_PREFIX) {
            return json!([false, format!(
                "targets 里的值必须是实例 OCID 或 \"all\"，收到 {}",
                py_repr(&t))]);
        }
    }
    let schedules = arr(get(inp, "schedules"));
    let mut max_n: i64 = 0;
    for sc in &schedules {
        if sc.is_object() {
            let id = get(sc, "id");
            let text = if id.is_null() { String::new() }
                       else if id.is_string() { s(id).into() }
                       else { id.to_string() };
            let digits: String = text.chars()
                .filter(|c| c.is_ascii_digit()).collect();
            if let Ok(n) = digits.parse::<i64>() {
                if n > max_n { max_n = n; }
            }
        }
    }
    let cron = if truthy(get(inp, "validated_cron")) {
        get(inp, "validated_cron").clone()
    } else { get(inp, "cron").clone() };
    let schedule = json!({
        "id": format!("insp{}", max_n + 1),
        "cron": cron,
        "targets": targets.clone(),
        "enabled": truthy(get(inp, "enabled")),
        "created_at": get(inp, "now").clone(),
    });
    let mut next = schedules;
    next.push(schedule.clone());
    json!([true, schedule, next, true])
}
fn op_delete(inp: &Value) -> Value {
    let schedules = arr(get(inp, "schedules"));
    let kept: Vec<Value> = schedules.iter().filter(|sc| {
        !(sc.is_object() && get(sc, "id") == get(inp, "id"))
    }).cloned().collect();
    let deleted = kept.len() != schedules.len();
    json!([deleted, kept, deleted])
}
fn op_set_enabled(inp: &Value) -> Value {
    let mut schedules = arr(get(inp, "schedules"));
    for sc in schedules.iter_mut() {
        if sc.is_object() && get(sc, "id") == get(inp, "id") {
            if let Some(o) = sc.as_object_mut() {
                o.insert("enabled".into(),
                         json!(truthy(get(inp, "enabled"))));
            }
            return json!([sc.clone(), schedules, true]);
        }
    }
    json!([Value::Null, schedules, false])
}
fn field<'a>(inst: &'a Value, keys: &[&str]) -> &'a Value {
    for k in keys {
        let v = get(inst, k);
        if !v.is_null() { return v; }
    }
    &Value::Null
}
fn fill_instances(report: &mut Map<String, Value>, inp: &Value,
                  targets: &[Value]) {
    let all = targets.iter().any(|t| t == &json!("all"));
    let mut seen: Vec<Value> = Vec::new();
    let mut out: Vec<Value> = Vec::new();
    for inst in arr(get(inp, "instances")) {
        if !inst.is_object() { continue; }
        let iid = get(&inst, "id").clone();
        if !all && !targets.contains(&iid) { continue; }
        seen.push(iid.clone());
        out.push(json!({
            "id": iid,
            "name": field(&inst, &["name", "display-name",
                                   "displayName"]).clone(),
            "state": field(&inst, &["state", "lifecycle-state",
                                    "lifecycleState"]).clone(),
        }));
    }
    report.insert("instances".into(), json!(out));
    if !all {
        let mut missing: Vec<Value> = targets.iter()
            .filter(|t| !seen.contains(t)).cloned().collect();
        missing.sort_by_key(|v| {
            if v.is_string() { s(v).to_string() } else { v.to_string() }
        });
        let mut errors = arr(report.get("errors")
                             .unwrap_or(&Value::Null));
        for m in missing {
            let text = if m.is_string() { s(&m).to_string() }
                       else { m.to_string() };
            errors.push(json!(format!("实例不存在或无权查看：{text}")));
        }
        report.insert("errors".into(), json!(errors));
    }
}
fn op_run_inspection(inp: &Value) -> Value {
    let schedule = obj(get(inp, "schedule"));
    let sched = Value::Object(schedule);
    let mut targets = arr(get(&sched, "targets"));
    if targets.is_empty() { targets = vec![json!("all")]; }
    let generated = get(inp, "started").as_f64()
        .map(|x| x as i64).unwrap_or(0);
    let mut report = Map::new();
    report.insert("scheduleId".into(), get(&sched, "id").clone());
    report.insert("cron".into(), get(&sched, "cron").clone());
    report.insert("startedAt".into(), get(inp, "started_iso").clone());
    report.insert("generatedAt".into(), json!(generated));
    report.insert("targets".into(), json!(targets));
    report.insert("instances".into(), json!([]));
    report.insert("volumes".into(),
                  json!({"count": 0, "totalGB": 0}));
    report.insert("quota".into(), Value::Null);
    report.insert("errors".into(), json!([]));
    let stage = s(get(inp, "error_stage")).to_string();
    if ["resolve", "list", "attach"].contains(&stage.as_str()) {
        if stage == "attach" {
            fill_instances(&mut report, inp, &targets);
        }
        let mut errors = arr(report.get("errors")
                             .unwrap_or(&Value::Null));
        errors.push(json!(format!("巡检查询失败：{}",
                                  s(get(inp, "sanitized")))));
        report.insert("errors".into(), json!(errors));
    } else {
        fill_instances(&mut report, inp, &targets);
        let mut count = 0i64;
        let mut total = json!(0);
        for v in arr(get(inp, "volumes")) {
            if !v.is_object() { continue; }
            let state = s(field(&v, &["lifecycle-state", "state",
                                      "lifecycleState"]))
                .to_uppercase();
            if state == "TERMINATING" || state == "TERMINATED" {
                continue;
            }
            count += 1;
            let size = field(&v, &["size-in-gbs", "sizeInGBs", "size"]);
            if let Some(n) = size.as_f64() {
                if size.is_i64() || size.is_u64() {
                    if total.is_i64() {
                        total = json!(total.as_i64().unwrap()
                                      + n as i64);
                    } else {
                        total = json!(total.as_f64().unwrap() + n);
                    }
                } else {
                    total = json!(total.as_f64().unwrap() + n);
                }
            }
        }
        report.insert("volumes".into(),
                      json!({"count": count, "totalGB": total}));
        let summary = get(inp, "summary");
        if summary.is_object() {
            report.insert("quota".into(), summary.clone());
            if !truthy(get(summary, "overallOk")) {
                let mut errors = arr(report.get("errors")
                                     .unwrap_or(&Value::Null));
                errors.push(json!("免费额度已超限，请检查配额页"));
                report.insert("errors".into(), json!(errors));
            }
        }
    }
    report.insert("finishedAt".into(),
                  get(inp, "finished_iso").clone());
    let ok = arr(report.get("errors").unwrap_or(&Value::Null)).is_empty();
    report.insert("ok".into(), json!(ok));
    let sid = get(&sched, "id");
    let sid_text = if sid.is_string() { s(sid).to_string() }
                   else if sid.is_null() { "None".into() }
                   else { sid.to_string() };
    let name = format!("{sid_text}-{generated}.json");
    let written = !truthy(get(inp, "write_error"));
    report.insert("reportFile".into(),
                  if written { json!(name) } else { Value::Null });
    json!({"report": Value::Object(report),
           "write": {"makedirs": true,
                     "file": if written { json!(name) }
                             else { Value::Null }},
           "notify": truthy(get(inp, "notify"))})
}
fn num_text(v: &Value) -> String {
    if !truthy(v) { return "0".into(); }
    if v.is_string() { return s(v).into(); }
    v.to_string()
}
fn op_notify_text(inp: &Value) -> Value {
    let report = get(inp, "report");
    let instances = arr(get(report, "instances"));
    let running = instances.iter().filter(|i| {
        i.is_object() && get(i, "state") == &json!("RUNNING")
    }).count();
    let stopped = instances.iter().filter(|i| {
        i.is_object() && get(i, "state") == &json!("STOPPED")
    }).count();
    let volumes = get(report, "volumes");
    let status = if truthy(get(report, "ok")) { "✅ 正常" }
                 else { "⚠️ 有问题" };
    let sid = get(report, "scheduleId");
    let sid_text = if sid.is_string() { s(sid).to_string() }
                   else if sid.is_null() { "None".into() }
                   else { sid.to_string() };
    let mut lines = vec![
        format!("【巡检 {sid_text}】{status}"),
        format!("实例：{} 台（RUNNING {running}，STOPPED {stopped}）",
                instances.len()),
        format!("启动盘：{}块，{}GB",
                num_text(get(volumes, "count")),
                num_text(get(volumes, "totalGB"))),
    ];
    for e in arr(get(report, "errors")).iter().take(5) {
        let text = if e.is_string() { s(e).to_string() }
                   else { e.to_string() };
        lines.push(format!("• {text}"));
    }
    json!(lines.join("\n"))
}
fn report_name_ok(name: &str) -> bool {
    let Some(stem) = name.strip_suffix(".json") else {
        return false;
    };
    let Some(pos) = stem.rfind('-') else { return false; };
    let (head, tail) = stem.split_at(pos);
    let digits = &tail[1..];
    !head.is_empty()
        && head.chars().all(|c| c.is_ascii_alphanumeric()
                            || c == '_' || c == '-')
        && !digits.is_empty()
        && digits.chars().all(|c| c.is_ascii_digit())
}
fn op_list_reports(inp: &Value) -> Value {
    if truthy(get(inp, "list_error")) { return json!([]); }
    let limit = get(inp, "limit").as_i64().unwrap_or(20);
    let contents = obj(get(inp, "contents"));
    let mut names: Vec<String> = arr(get(inp, "names")).iter()
        .filter_map(|n| n.as_str().map(|t| t.to_string())).collect();
    names.sort();
    names.reverse();
    let mut out: Vec<Value> = Vec::new();
    for name in names {
        if !report_name_ok(&name) { continue; }
        let content = contents.get(&name).cloned()
            .unwrap_or(Value::Null);
        if !content.is_object() || truthy(get(&content, "error")) {
            continue;
        }
        let mut item = obj(&content);
        item.entry("reportFile".to_string())
            .or_insert_with(|| json!(name));
        out.push(Value::Object(item));
        if out.len() as i64 >= limit { break; }
    }
    json!(out)
}
fn op_job_id(inp: &Value) -> Value {
    let id = get(inp, "id");
    let text = if id.is_string() { s(id).to_string() }
               else if id.is_null() { "None".into() }
               else { id.to_string() };
    json!(format!("inspect-{text}"))
}
fn op_run_job(inp: &Value) -> Value {
    let schedule = get(inp, "schedule");
    if !schedule.is_object() || !truthy(get(schedule, "enabled")) {
        return json!({"action": "skip", "print": Value::Null});
    }
    if truthy(get(inp, "error_text")) {
        let sid = get(schedule, "id");
        let text = if sid.is_string() { s(sid).to_string() }
                   else { sid.to_string() };
        return json!({"action": "run", "print": format!(
            "巡检计划 {text} 触发失败：{}", s(get(inp, "error_text")))});
    }
    json!({"action": "run", "print": Value::Null})
}
fn op_sync_jobs(inp: &Value) -> Value {
    if !truthy(get(inp, "scheduler_present")) {
        return json!({"action": "skip", "removed": [],
                      "added": [], "prints": []});
    }
    let removed: Vec<Value> = arr(get(inp, "jobs")).into_iter()
        .filter(|j| j.is_string() && s(j).starts_with("inspect-"))
        .collect();
    let errors = obj(get(inp, "trigger_errors"));
    let mut added: Vec<Value> = Vec::new();
    let mut prints: Vec<Value> = Vec::new();
    for sc in arr(get(inp, "schedules")) {
        if !sc.is_object() || !truthy(get(&sc, "enabled")) { continue; }
        let sid = get(&sc, "id").clone();
        let key = if sid.is_string() { s(&sid).to_string() }
                  else { sid.to_string() };
        if errors.contains_key(&key) {
            prints.push(json!(format!(
                "巡检计划 {key} 的 cron 无效，已跳过：{}",
                py_repr(get(&sc, "cron")))));
            continue;
        }
        added.push(json!({
            "id": format!("inspect-{key}"),
            "trigger": {"cron": get(&sc, "cron").clone()},
            "args": [sid],
            "replace_existing": true,
        }));
    }
    json!({"action": "sync", "removed": removed,
           "added": added, "prints": prints})
}
fn op_start_scheduler(inp: &Value) -> Value {
    if truthy(get(inp, "existing")) {
        return json!({"scheduler": "<existing>", "created": false,
                      "sync": false, "refresh_job": Value::Null,
                      "start": false, "print": Value::Null});
    }
    if !truthy(get(inp, "deps_present")) {
        return json!({"scheduler": Value::Null, "created": false,
                      "sync": false, "refresh_job": Value::Null,
                      "start": false,
                      "print": "警告：APScheduler 未安装，巡检调度器无法启动，请先 pip install apscheduler。"});
    }
    json!({"scheduler": "<new>", "created": true, "sync": true,
           "refresh_job": {"id": "inspect-refresh", "interval": 60,
                           "replace_existing": true},
           "start": true, "print": Value::Null})
}
fn route(status: i64, body: Value) -> Value {
    json!({"status": status, "body": body})
}
fn with_extra(mut out: Value, key: &str, val: Value) -> Value {
    if let Some(o) = out.as_object_mut() { o.insert(key.into(), val); }
    out
}
fn not_found(inp: &Value) -> Value {
    let id = get(inp, "id");
    let text = if id.is_string() { s(id).to_string() }
               else if id.is_null() { "None".into() }
               else { id.to_string() };
    route(404, json!({"ok": false,
                      "error": format!("巡检计划不存在：{text}")}))
}
fn op_create_route(inp: &Value) -> Value {
    let body = get(inp, "body");
    let enabled = match body.get("enabled") {
        None => true, Some(v) => truthy(v),
    };
    let call = json!({"cron": get(body, "cron").clone(),
                      "targets": get(body, "targets").clone(),
                      "enabled": enabled});
    if truthy(get(inp, "error_text")) {
        let out = route(400, json!({"ok": false,
            "error": get(inp, "error_text").clone()}));
        return with_extra(with_extra(out, "call", call),
                          "refresh", json!(false));
    }
    let out = route(201, json!({"ok": true,
        "schedule": get(inp, "schedule").clone()}));
    with_extra(with_extra(out, "call", call), "refresh", json!(true))
}
fn op_delete_route(inp: &Value) -> Value {
    if !truthy(get(inp, "deleted")) {
        return with_extra(not_found(inp), "refresh", json!(false));
    }
    with_extra(route(200, json!({"ok": true,
                                 "id": get(inp, "id").clone()})),
               "refresh", json!(true))
}
fn op_run_route(inp: &Value) -> Value {
    let schedule = get(inp, "schedule");
    if !schedule.is_object() {
        return with_extra(not_found(inp), "thread", Value::Null);
    }
    let out = route(202, json!({"ok": true,
        "id": get(inp, "id").clone(), "status": "running"}));
    with_extra(out, "thread", json!({"daemon": true,
        "target": "run_inspection",
        "schedule_id": get(schedule, "id").clone()}))
}
fn op_defaults() -> Value {
    json!({"schedule": {"cron": Value::Null, "targets": [],
                        "enabled": true},
           "required": {"schedule": ["cron"]}})
}
fn op_constants() -> Value {
    json!({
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
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "inspect_paths" => op_paths(inp),
        "registry_load" => op_load(inp),
        "registry_save" => op_save(inp),
        "registry_list" => op_list(inp),
        "registry_get" => op_get(inp),
        "registry_add" => op_add(inp),
        "registry_delete" => op_delete(inp),
        "registry_set_enabled" => op_set_enabled(inp),
        "registry_reset" => json!({"schedules": [],
                                   "atomic_write": true, "save": true}),
        "run_inspection" => op_run_inspection(inp),
        "notify_text" => op_notify_text(inp),
        "list_reports" => op_list_reports(inp),
        "job_id" => op_job_id(inp),
        "run_job" => op_run_job(inp),
        "sync_jobs" => op_sync_jobs(inp),
        "refresh_scheduler" => json!({"lock": true, "sync": true}),
        "start_scheduler" => op_start_scheduler(inp),
        "stop_scheduler" => json!({
            "shutdown": truthy(get(inp, "existing")),
            "wait": false, "scheduler": Value::Null}),
        "inspect_list_route" => route(200, json!({"ok": true,
            "schedules": arr(get(inp, "schedules"))})),
        "inspect_create_route" => op_create_route(inp),
        "inspect_delete_route" => op_delete_route(inp),
        "inspect_run_route" => op_run_route(inp),
        "inspect_reports_route" => route(200, json!({"ok": true,
            "reports": arr(get(inp, "reports")).into_iter()
                .take(20).collect::<Vec<_>>(), "limit": 20})),
        "inspect_body_defaults" => op_defaults(),
        "inspect_constants" => op_constants(),
        _ => return None,
    })
}

fn main() {
    let mut text = String::new();
    let _ = std::io::stdin().read_to_string(&mut text);
    if text.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&text);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false,
            "error": {"code": "bad_json", "message": "invalid json"}})),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64())
                != Some(1) {
                (1, json!({"ok": false, "error": {
                    "code": "bad_schema_version",
                    "message": "schema_version must be 1"}}))
            } else {
                let op = s(v.get("op").unwrap_or(&Value::Null))
                    .to_string();
                let inp = v.get("input").cloned().unwrap_or(json!({}));
                if !inp.is_object() {
                    (1, json!({"ok": false, "error": {
                        "code": "bad_input",
                        "message": "input must be object"}}))
                } else {
                    match dispatch(&op, &inp) {
                        Some(result) => (0, json!({"ok": true,
                            "result": result})),
                        None => (1, json!({"ok": false, "error": {
                            "code": "unknown_op", "message": op}})),
                    }
                }
            }
        }
    };
    println!("{}", serde_json::to_string(&out).unwrap());
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn add_id_sequence() {
        let out = op_add(&json!({"schedules": [{"id": "insp2"}],
            "cron": "0 9 * * *", "targets": ["all"],
            "enabled": true, "now": "t"}));
        assert_eq!(out[1]["id"], json!("insp3"));
    }
    #[test]
    fn add_rejects_bad_target() {
        let out = op_add(&json!({"targets": ["nope"]}));
        assert_eq!(out[0], json!(false));
    }
    #[test]
    fn report_name() {
        assert!(report_name_ok("insp1-123.json"));
        assert!(!report_name_ok("insp1.json"));
        assert!(!report_name_ok("../x-1.json"));
    }
    #[test]
    fn constants() {
        assert_eq!(op_constants()["reports_limit"], json!(20));
        assert_eq!(op_defaults()["schedule"]["enabled"], json!(true));
    }
}
