// Batch84 pure logic core: web/tasks last (VERSION 3.42 reconstruction).
// stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const CUTOFF: f64 = 1795968000.0;
const EXTRA_KEYS: [&str; 7] = ["profile", "ad", "image", "subnet", "display",
                               "ssh_keys_file", "target_cpu"];

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e15 { format!("{:.1}", f) }
                else { n.to_string() }
            } else { n.to_string() }
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v { Some(Value::Object(o)) => o.clone(), _ => Map::new() }
}
fn dv(v: Option<&Value>) -> Value { Value::Object(d(v)) }
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn or_val(opts: &[Option<&Value>], default: Value) -> Value {
    for o in opts { if truthy(*o) { return (*o).unwrap().clone(); } }
    default
}
fn or_s(opts: &[Option<&Value>], default: &str) -> String {
    s(Some(&or_val(opts, json!(default))))
}
fn tail4(v: &str) -> String {
    let chars: Vec<char> = v.chars().collect();
    if chars.len() > 4 { chars[chars.len() - 4..].iter().collect() }
    else { v.into() }
}
fn err(message: String) -> Value { json!({"ok": false, "error": message}) }
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn err_text(inp: &Value, default: &str) -> String {
    let v = get(inp, "error_text").or_else(|| get(inp, "error"));
    if let Some(Value::String(x)) = v { if !x.is_empty() { return x.clone(); } }
    if truthy(v) {
        if !default.is_empty() { return default.into(); }
        return s(v);
    }
    default.into()
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(x) => {
            if x.contains('\'') && !x.contains('"') { format!("\"{}\"", x) }
            else { format!("'{}'", x.replace('\\', "\\\\").replace('\'', "\\'")) }
        }
        other => s(Some(other)),
    }
}
fn notify_of(inp: &Value, title: &str, body: &str, group: &str) -> Value {
    let n = dv(get(inp, "notify"));
    json!({"title": title, "body": body, "group": group,
           "token_present": truthy(get(&n, "token_present")),
           "chat": get(&n, "chat").cloned().unwrap_or(Value::Null)})
}
fn swap_name(inp: &Value) -> String {
    let task = dv(get(inp, "task"));
    or_s(&[get(inp, "name"), get(&task, "name")], "?")
}
fn swap_logs(inp: &Value) -> Vec<Value> {
    lst(get(inp, "steps")).iter().map(|x| json!(s(Some(x)))).collect()
}

fn run_bootswap(inp: &Value) -> Value {
    let name = swap_name(inp);
    let mut logs = swap_logs(inp);
    let mut calls = vec![
        json!({"call": "set_status", "status": "running"}),
        json!({"call": "boot_swap",
               "compartment": get(inp, "compartment").cloned().unwrap_or(Value::Null),
               "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null),
               "backup_id": get(inp, "backup").cloned().unwrap_or(Value::Null)})];
    if let Some(st) = stage(inp) {
        let exc = err_text(inp, "swap failed");
        logs.push(json!(format!("换盘失败：{}", exc)));
        let rolled = truthy(get(inp, "rolled"));
        let note = if rolled { "已换回旧盘。" }
                   else { "回滚未完成，请在控制台手动处理。" };
        let mut body = format!("❌ 实例「{}」引导卷恢复失败：{}\n", name, exc);
        if st == "bootswap" { body += note; }
        let notify = notify_of(inp, "💾 引导卷恢复失败", &body, "bootswap");
        calls.push(json!({"call": "notify_dual", "group": "bootswap"}));
        if truthy(get(inp, "notify_error")) {
            logs.push(json!(format!("通知发送失败：{}",
                                    s(get(inp, "notify_error")))));
        }
        calls.push(json!({"call": "discard_running",
                          "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}));
        calls.push(json!({"call": "set_status", "status": "failed"}));
        return json!({"ok": false, "status": "failed", "error": exc,
                      "logs": logs, "calls": calls, "notify": notify,
                      "rolled": rolled});
    }
    let result = dv(get(inp, "result"));
    let old = or_s(&[get(&result, "old"), get(&result, "old_volume_id")], "");
    let new = or_s(&[get(&result, "new"), get(&result, "new_volume_id")], "");
    let deleted = truthy(get(&result, "deleted"));
    let note = if deleted { "已删除，额度已释放" }
               else { "已拆下，自动删除失败，请手动删除" };
    logs.push(json!(format!("换盘成功：新盘 …{}，旧盘 …{}（{}）。",
                            tail4(&new), tail4(&old), note)));
    calls.push(json!({"call": "discard_running",
                      "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}));
    calls.push(json!({"call": "set_status", "status": "done"}));
    calls.push(json!({"call": "clear_cache", "kinds": ["cloud", "quota"]}));
    let backup_name = or_s(&[get(inp, "backup_name"), get(inp, "backup")], "?");
    let was = truthy(get(&result, "was_running")) || truthy(get(&result, "was"));
    let body = format!(
        "✅ 实例「{}」引导卷恢复成功。\n备份：{}\n新启动盘：…{}\n旧启动盘：…{}（{}）\n{}",
        name, backup_name, tail4(&new), tail4(&old), note,
        if was { "实例已重新开机。" } else { "实例保持停止状态。" });
    let notify = notify_of(inp, "💾 引导卷恢复成功", &body, "bootswap");
    calls.push(json!({"call": "notify_dual", "group": "bootswap"}));
    json!({"ok": true, "status": "done", "logs": logs, "calls": calls,
           "notify": notify,
           "result": {"id": or_val(&[get(&result, "id"), get(inp, "id")],
                                    Value::Null),
                      "old": old, "new": new, "was_running": was,
                      "deleted": deleted}})
}

fn start_bootswap(inp: &Value) -> Value {
    if truthy(get(inp, "running_swap")) {
        return err("这台实例正在换盘，请等它完成后再试。".into());
    }
    if truthy(get(inp, "running_shrink")) {
        return err("这台实例正在缩容，请等它完成后再试。".into());
    }
    let name = or_s(&[get(inp, "name")], "?");
    let detail = format!("引导卷恢复：{}", name);
    json!({"ok": true,
           "task": {"id": or_val(&[get(inp, "task_id")], json!("task-1")),
                    "kind": "bootswap", "detail": detail, "status": "pending"},
           "calls": [
               {"call": "add_running",
                "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)},
               {"call": "create_task", "kind": "bootswap", "detail": detail},
               {"call": "start_thread", "daemon": true}]})
}

fn run_bootshrink(inp: &Value) -> Value {
    let name = swap_name(inp);
    let mut logs = swap_logs(inp);
    let params = dv(get(inp, "params"));
    let pick = |keys: &[&str]| -> Value {
        for k in keys {
            if let Some(v) = get(&params, k) { return v.clone(); }
        }
        Value::Null
    };
    let mut calls = vec![
        json!({"call": "set_status", "status": "running"}),
        json!({"call": "boot_shrink",
               "compartment": get(inp, "compartment").cloned().unwrap_or(Value::Null),
               "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null),
               "new_gb": pick(&["new_gb", "new"]),
               "old_gb": pick(&["old_gb", "old"]),
               "backup_id": pick(&["backup_id", "backup"]),
               "helper": pick(&["helper"]), "runner": pick(&["runner"]),
               "target_gb": pick(&["target_gb", "target"]),
               "delete_old": get(&params, "delete_old").cloned().unwrap_or(json!(true)),
               "delete_backup": get(&params, "delete_backup").cloned().unwrap_or(json!(false)),
               "ip": pick(&["ip"]), "port": pick(&["port"])})];
    let st = stage(inp);
    let backend_missing = get(inp, "backend_present") == Some(&json!(false));
    if st.is_some() || backend_missing {
        let exc = if backend_missing {
            "后端模块 oci.boot_shrink 未就绪，无法缩容".to_string()
        } else { err_text(inp, "shrink failed") };
        logs.push(json!(format!("缩容失败：{}", exc)));
        let rolled = truthy(get(inp, "rolled"));
        let note = if rolled { "已换回旧盘。" }
                   else { "回滚未完成，请在控制台手动处理。" };
        let mut body = format!("❌ 实例「{}」启动盘缩容失败：{}\n", name, exc);
        if st.as_deref() == Some("bootshrink") || backend_missing {
            body += note;
        }
        let notify = notify_of(inp, "💾 启动盘缩容失败", &body, "bootshrink");
        calls.push(json!({"call": "notify_dual", "group": "bootshrink"}));
        if truthy(get(inp, "notify_error")) {
            logs.push(json!(format!("通知发送失败：{}",
                                    s(get(inp, "notify_error")))));
        }
        calls.push(json!({"call": "discard_running",
                          "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}));
        calls.push(json!({"call": "set_status", "status": "failed"}));
        return json!({"ok": false, "status": "failed", "error": exc,
                      "logs": logs, "calls": calls, "notify": notify,
                      "rolled": rolled});
    }
    let result = dv(get(inp, "result"));
    let old = or_s(&[get(&result, "old"), get(&result, "old_volume_id")], "");
    let new = or_s(&[get(&result, "new"), get(&result, "new_volume_id")], "");
    let deleted = truthy(get(&result, "deleted"));
    let target = or_val(&[get(&result, "target_gb"), get(&result, "target"),
                           get(&params, "target_gb"), get(&params, "target")],
                          json!("?"));
    let note = if deleted { "已删除，额度已释放" }
               else { "已拆下，自动删除失败，请手动删除" };
    logs.push(json!(format!("缩容成功：新盘 …{}（{}GB），旧盘 …{}（{}）。",
                            tail4(&new), s(Some(&target)), tail4(&old), note)));
    calls.push(json!({"call": "discard_running",
                      "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}));
    calls.push(json!({"call": "set_status", "status": "done"}));
    calls.push(json!({"call": "clear_cache", "kinds": ["cloud", "quota"]}));
    let ip = or_val(&[get(&result, "ip"), get(&params, "ip")], Value::Null);
    let delete_backup = truthy(get(&params, "delete_backup"));
    let mut body = format!(
        "✅ 实例「{}」启动盘缩容成功。\n新启动盘：…{}（{}GB）\n旧启动盘：…{}（{}）",
        name, tail4(&new), s(Some(&target)), tail4(&old), note);
    if truthy(Some(&ip)) { body += &format!("\n公网 IP：{}", s(Some(&ip))); }
    body += if delete_backup { "\n备份：已按设置在开机验证通过后删除。" }
            else { "\n备份：已保留。" };
    let notify = notify_of(inp, "💾 启动盘缩容成功", &body, "bootshrink");
    calls.push(json!({"call": "notify_dual", "group": "bootshrink"}));
    json!({"ok": true, "status": "done", "logs": logs, "calls": calls,
           "notify": notify,
           "result": {"id": or_val(&[get(&result, "id"), get(inp, "id")],
                                    Value::Null),
                      "old": old, "new": new,
                      "rolled": truthy(get(&result, "rolled")),
                      "deleted": deleted, "ip": ip, "target_gb": target}})
}

fn start_bootshrink(inp: &Value) -> Value {
    if truthy(get(inp, "running_shrink")) {
        return err("这台实例正在缩容，请等它完成后再试。".into());
    }
    if truthy(get(inp, "running_swap")) {
        return err("这台实例正在换盘，请等它完成后再试。".into());
    }
    let name = or_s(&[get(inp, "name")], "?");
    let detail = format!("启动盘缩容：{}", name);
    let base_calls = vec![
        json!({"call": "add_running",
               "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}),
        json!({"call": "create_task", "kind": "bootshrink", "detail": detail})];
    if truthy(get(inp, "create_error")) {
        let mut calls = base_calls;
        calls.push(json!({"call": "discard_running",
                          "instance_id": get(inp, "id").cloned().unwrap_or(Value::Null)}));
        return json!({"ok": false,
                      "error": s(get(inp, "create_error")), "calls": calls});
    }
    let mut calls = base_calls;
    calls.push(json!({"call": "start_thread", "daemon": true}));
    json!({"ok": true,
           "task": {"id": or_val(&[get(inp, "task_id")], json!("task-1")),
                    "kind": "bootshrink", "detail": detail,
                    "status": "pending"},
           "calls": calls})
}

fn num(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(x)) => x.trim().parse().ok(),
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        _ => None,
    }
}

fn check_cron_interval(inp: &Value) -> Value {
    let expr = s(get(inp, "expr")).trim().to_string();
    let repr = py_repr(&json!(expr));
    if truthy(get(inp, "error")) {
        return err(format!("cron 表达式无效：{}（{}）", repr,
                           s(get(inp, "error"))));
    }
    let (first, second) = (get(inp, "first"), get(inp, "second"));
    if first.is_none() || first == Some(&Value::Null)
        || second.is_none() || second == Some(&Value::Null) {
        return err(format!("cron 表达式无效：{}（算不出下次触发时间）", repr));
    }
    let (f, sec) = match (num(first), num(second)) {
        (Some(a), Some(b)) => (a, b),
        _ => return err(format!("cron 表达式无效：{}（算不出下次触发时间）",
                                repr)),
    };
    let interval = sec - f;
    if interval < 300.0 {
        return err(format!("cron 间隔过短：{} 每 {:.0} 秒触发一次，\
                            最短间隔为 5 分钟", repr, interval));
    }
    let interval_v = if interval == interval.trunc() {
        json!(interval as i64)
    } else { json!(interval) };
    json!({"ok": true, "expr": expr,
           "first": first.cloned().unwrap_or(Value::Null),
           "second": second.cloned().unwrap_or(Value::Null),
           "interval": interval_v})
}

fn validate_cron(inp: &Value) -> Value {
    if get(inp, "trigger_present") == Some(&json!(false)) {
        return err("APScheduler 未安装，无法校验 cron 表达式：\
                    请先 pip install apscheduler".into());
    }
    let expr = s(get(inp, "expr")).trim().to_string();
    if expr.is_empty() {
        return err("cron 表达式不能为空（标准 5 段，如 \"0 2 * * *\"）".into());
    }
    if truthy(get(inp, "trigger_error")) {
        return err(format!("cron 表达式无效：{}（{}）",
                           py_repr(&json!(expr)),
                           s(get(inp, "trigger_error"))));
    }
    let has_first = matches!(get(inp, "first"), Some(v) if *v != Value::Null);
    let has_second = matches!(get(inp, "second"), Some(v) if *v != Value::Null);
    if has_first || has_second || truthy(get(inp, "interval_error")) {
        let sub = check_cron_interval(&json!({
            "expr": expr,
            "first": get(inp, "first").cloned().unwrap_or(Value::Null),
            "second": get(inp, "second").cloned().unwrap_or(Value::Null),
            "error": get(inp, "interval_error").cloned().unwrap_or(Value::Null)}));
        if sub.get("ok") != Some(&json!(true)) { return sub; }
        return json!({"ok": true, "expr": expr,
                      "interval": sub.get("interval").cloned().unwrap_or(Value::Null)});
    }
    json!({"ok": true, "expr": expr})
}

fn plans_persist_path(inp: &Value) -> Value {
    let base = s(get(inp, "data_dir"));
    let base = base.trim_end_matches('/');
    let path = if base.is_empty() { "grabber_plans.json".to_string() }
               else { format!("{}/grabber_plans.json", base) };
    json!({"ok": true, "path": path})
}

fn plan_dicts(v: Option<&Value>) -> Vec<Value> {
    lst(v).into_iter().filter(|p| p.is_object()).collect()
}

fn load_plans_status(inp: &Value) -> Value {
    let st = stage(inp);
    let data = get(inp, "data");
    if st.as_deref() == Some("missing")
        && matches!(data, None | Some(Value::Null)) {
        return json!({"ok": true, "plans": [], "status": "missing",
                      "warning": Value::Null, "count": 0, "calls": []});
    }
    if matches!(st.as_deref(), Some("corrupt") | Some("value") | Some("os")) {
        return json!({"ok": true, "plans": [], "status": "corrupt",
                      "warning": err_text(inp, "plans file corrupt"),
                      "count": 0, "calls": [{"call": "warn"}]});
    }
    if let Some(Value::Array(_)) = data {
        let mtime = get(inp, "mtime");
        let mtime_num = match mtime {
            Some(Value::Number(n)) => n.as_f64(),
            _ => None,
        };
        if mtime.is_none() || mtime == Some(&Value::Null)
            || mtime_num.map(|m| m >= CUTOFF).unwrap_or(false) {
            return json!({"ok": true, "plans": [], "status": "tampered",
                          "warning": "legacy plans file rejected",
                          "count": 0, "calls": [{"call": "warn"}]});
        }
        let plans = plan_dicts(data);
        let mut warning = Value::Null;
        let mut calls = vec![];
        if !truthy(get(inp, "warned")) {
            warning = json!(format!("migrating {} legacy grab plans",
                                    plans.len()));
            calls.push(json!({"call": "warn"}));
        }
        calls.push(json!({"call": "save_plans"}));
        if truthy(get(inp, "save_error")) {
            warning = json!(s(get(inp, "save_error")));
            calls.push(json!({"call": "warn"}));
        }
        return json!({"ok": true, "count": plans.len(), "plans": plans,
                      "status": "legacy", "warning": warning, "calls": calls});
    }
    if let Some(Value::Object(o)) = data {
        let plans = plan_dicts(o.get("plans"));
        if get(inp, "verified") == Some(&json!(false))
            || st.as_deref() == Some("tampered") {
            return json!({"ok": true, "plans": [], "status": "tampered",
                          "warning": "plans signature verification failed",
                          "count": 0, "calls": [{"call": "warn"}]});
        }
        return json!({"ok": true, "count": plans.len(), "plans": plans,
                      "status": "ok", "warning": Value::Null, "calls": []});
    }
    json!({"ok": true, "plans": [], "status": "missing",
           "warning": Value::Null, "count": 0, "calls": []})
}

fn load_plans(inp: &Value) -> Value {
    let out = load_plans_status(inp);
    json!({"ok": true,
           "plans": out.get("plans").cloned().unwrap_or(json!([])),
           "status": out.get("status").cloned().unwrap_or(Value::Null)})
}

fn save_plans(inp: &Value) -> Value {
    let plans = plan_dicts(get(inp, "plans"));
    json!({"ok": true, "saved": true,
           "envelope": {"version": 1, "plans": plans},
           "calls": [{"call": "atomic_write", "file": "grabber_plans.json"}]})
}

fn list_plans(inp: &Value) -> Value {
    let plans = if inp.get("data").is_some() {
        lst(load_plans(inp).get("plans"))
    } else { plan_dicts(get(inp, "plans")) };
    json!({"ok": true, "count": plans.len(), "plans": plans})
}

fn get_plan(inp: &Value) -> Value {
    for p in plan_dicts(get(inp, "plans")) {
        if p.get("id") == get(inp, "id") {
            return json!({"ok": true, "plan": p});
        }
    }
    json!({"ok": true, "plan": Value::Null})
}

fn to_int(v: Option<&Value>) -> Option<i64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1 } else { 0 }),
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else { n.as_f64().filter(|f| *f == f.trunc()).map(|f| f as i64) }
        }
        Some(Value::String(x)) => x.trim().parse::<i64>().ok(),
        _ => None,
    }
}

fn check_shape_range(shape: &Value, ocpus_raw: Option<&Value>,
                     memory_raw: Option<&Value>, prefix: &str)
                     -> Result<(i64, i64), Value> {
    let shape_s = shape.as_str().unwrap_or("");
    if shape_s != "E2" && shape_s != "A1" {
        return Err(if prefix.is_empty() {
            err(format!("shape 只能是 E2, A1，收到 {}", py_repr(shape)))
        } else {
            err(format!("抢机计划的 shape 无效：{}（只允许 E2, A1）",
                        py_repr(shape)))
        });
    }
    let (ocpus, memory) = match (to_int(ocpus_raw), to_int(memory_raw)) {
        (Some(a), Some(b)) => (a, b),
        _ => return Err(err(format!("{}ocpus / memory_gb 必须是整数",
                                    prefix))),
    };
    if !(1..=4).contains(&ocpus) {
        return Err(err(format!("{}ocpus 必须在 1-4 之间，收到 {}",
                               prefix, ocpus)));
    }
    if !(1..=24).contains(&memory) {
        return Err(err(format!("{}memory_gb 必须在 1-24 之间，收到 {}",
                               prefix, memory)));
    }
    Ok((ocpus, memory))
}

fn add_plan(inp: &Value) -> Value {
    let cron_err = get(inp, "cron_error").or_else(|| get(inp, "trigger_error"));
    let checked = validate_cron(&json!({
        "expr": get(inp, "cron").cloned().unwrap_or(Value::Null),
        "trigger_present": get(inp, "trigger_present").cloned().unwrap_or(Value::Null),
        "trigger_error": cron_err.cloned().unwrap_or(Value::Null),
        "first": get(inp, "first").cloned().unwrap_or(Value::Null),
        "second": get(inp, "second").cloned().unwrap_or(Value::Null),
        "interval_error": get(inp, "interval_error").cloned().unwrap_or(Value::Null)}));
    if checked.get("ok") != Some(&json!(true)) { return checked; }
    let shape = get(inp, "shape").cloned().unwrap_or(Value::Null);
    let memory_raw = get(inp, "memory_gb").or_else(|| get(inp, "memory"));
    let (ocpus, memory) = match check_shape_range(
        &shape, get(inp, "ocpus"), memory_raw, "") {
        Ok(v) => v,
        Err(e) => return e,
    };
    let extra = dv(get(inp, "extra"));
    let keys = get(&extra, "ssh_keys_file")
        .or_else(|| get(inp, "ssh_keys_file"));
    if matches!(keys, Some(v) if *v != Value::Null)
        && truthy(get(inp, "keys_error")) {
        return err(s(get(inp, "keys_error")));
    }
    let mut plans = plan_dicts(get(inp, "plans"));
    let mut max_n: i64 = 0;
    for p in &plans {
        let id = s(p.get("id"));
        if let Some(rest) = id.strip_prefix('p') {
            if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
                if let Ok(n) = rest.parse::<i64>() { max_n = max_n.max(n); }
            }
        }
    }
    let mut plan = Map::new();
    plan.insert("id".into(), json!(format!("p{}", max_n + 1)));
    plan.insert("cron".into(),
                checked.get("expr").cloned().unwrap_or(Value::Null));
    plan.insert("shape".into(), shape);
    plan.insert("ocpus".into(), json!(ocpus));
    plan.insert("memory_gb".into(), json!(memory));
    plan.insert("enabled".into(),
                json!(get(inp, "enabled").map(|v| truthy(Some(v)))
                      .unwrap_or(true)));
    plan.insert("created_at".into(),
                get(inp, "now").cloned().unwrap_or(Value::Null));
    for k in EXTRA_KEYS {
        let v = get(&extra, k).or_else(|| get(inp, k));
        if let Some(v) = v {
            if *v != Value::Null { plan.insert(k.into(), v.clone()); }
        }
    }
    let plan_v = Value::Object(plan);
    plans.push(plan_v.clone());
    json!({"ok": true, "plan": plan_v, "plans": plans,
           "calls": [{"call": "save_plans"}]})
}

fn delete_plan(inp: &Value) -> Value {
    let plans = plan_dicts(get(inp, "plans"));
    let kept: Vec<Value> = plans.iter()
        .filter(|p| p.get("id") != get(inp, "id")).cloned().collect();
    if kept.len() == plans.len() {
        return json!({"ok": true, "deleted": false, "plans": plans,
                      "calls": []});
    }
    json!({"ok": true, "deleted": true, "plans": kept,
           "calls": [{"call": "save_plans"}]})
}

fn set_plan_enabled(inp: &Value) -> Value {
    let mut plans = plan_dicts(get(inp, "plans"));
    for p in plans.iter_mut() {
        if p.get("id") == get(inp, "id") {
            if let Value::Object(o) = p {
                o.insert("enabled".into(),
                         json!(truthy(get(inp, "enabled"))));
            }
            return json!({"ok": true, "plan": p.clone(), "plans": plans,
                          "calls": [{"call": "save_plans"}]});
        }
    }
    json!({"ok": true, "plan": Value::Null, "plans": plans, "calls": []})
}

fn plan_params(inp: &Value) -> Value {
    let plan = dv(get(inp, "plan"));
    let defaults = dv(get(inp, "defaults"));
    let pid = s(get(&plan, "id"));
    let display = if truthy(get(&plan, "display")) {
        s(get(&plan, "display"))
    } else if truthy(get(&defaults, "display")) {
        format!("{}-{}", s(get(&defaults, "display")), pid)
    } else { format!("grab-{}", pid) };
    let mut params = Map::new();
    for k in ["profile", "region", "ad", "shape", "image", "subnet",
              "ssh_keys_file", "target_cpu"] {
        params.insert(k.into(), or_val(
            &[get(&plan, k), get(&defaults, k)], Value::Null));
    }
    params.insert("display".into(), json!(display));
    params.insert("name".into(), json!(display));
    params.insert("ocpus".into(),
                  get(&plan, "ocpus").cloned().unwrap_or(Value::Null));
    params.insert("memory_gb".into(),
                  get(&plan, "memory_gb").or_else(|| get(&plan, "memory"))
                      .cloned().unwrap_or(Value::Null));
    json!({"ok": true, "params": Value::Object(params)})
}

fn image_region(image: &Value) -> Option<String> {
    let text = s(Some(image));
    let parts: Vec<&str> = text.split('.').collect();
    if parts.len() >= 4 && parts[0] == "ocid1" && parts[1] == "image"
        && parts[2] == "oc1" && !parts[3].is_empty() {
        Some(parts[3].to_lowercase())
    } else { None }
}

fn arch_of(shape: &str) -> Option<&'static str> {
    match shape { "A1" => Some("aarch64"), "E2" => Some("x86_64"),
                  _ => None }
}

fn resolve_plan_image(inp: &Value) -> Value {
    let plan = dv(get(inp, "plan"));
    let params = dv(get(inp, "params"));
    if truthy(get(&plan, "image")) {
        return json!({"ok": true, "image": get(&plan, "image").cloned()
                      .unwrap_or(Value::Null), "source": "plan"});
    }
    let default = get(inp, "default_image").cloned().unwrap_or(Value::Null);
    if !truthy(Some(&default)) {
        return json!({"ok": true, "image": Value::Null, "source": Value::Null});
    }
    let region = s(get(inp, "region")).to_lowercase();
    let img_region = image_region(&default);
    if img_region.is_none() || img_region.as_deref() == Some(region.as_str()) {
        return json!({"ok": true, "image": default, "source": "default"});
    }
    let shape = or_s(&[get(&plan, "shape"), get(&params, "shape")], "");
    let arch = match arch_of(&shape) {
        Some(a) => a,
        None => return json!({"ok": true, "image": default,
                              "source": "default"}),
    };
    if truthy(get(inp, "resolved")) {
        return json!({"ok": true,
                      "image": get(inp, "resolved").cloned()
                          .unwrap_or(Value::Null),
                      "source": "resolved", "arch": arch});
    }
    json!({"ok": true, "image": default, "source": "default", "arch": arch})
}

fn validate_plan_runtime(inp: &Value) -> Value {
    let plan = dv(get(inp, "plan"));
    let params = dv(get(inp, "params"));
    let profile = or_val(&[get(inp, "profile"), get(&plan, "profile")],
                         json!("DEFAULT"));
    if let Some(Value::Array(profiles)) = get(inp, "profiles") {
        if !profiles.contains(&profile) {
            return err(format!("抢机计划的账号 {} 未配置",
                               py_repr(&profile)));
        }
    }
    for (field, prefix) in [("image", "ocid1.image.oc1."),
                            ("subnet", "ocid1.subnet.oc1.")] {
        let value = or_val(&[get(&params, field), get(&plan, field)],
                           Value::Null);
        let ok_prefix = matches!(&value, Value::String(x)
                                 if x.starts_with(prefix));
        if !ok_prefix {
            return err(format!("抢机计划的 {} 无效：{}（应为 {} 开头的 OCID）",
                               field, py_repr(&value), prefix));
        }
        if s(Some(&value)).contains("xxxxxxxx") {
            return err(format!("抢机计划的 {} 还是部署占位符，\
                                未配置真实值", field));
        }
    }
    let image = or_val(&[get(&params, "image"), get(&plan, "image")],
                       Value::Null);
    let region = or_s(&[get(inp, "region"), get(&params, "region"),
                        get(&plan, "region")], "").to_lowercase();
    if let Some(img_region) = image_region(&image) {
        if !region.is_empty() && img_region != region {
            return err(format!(
                "镜像是 {} 区的，与所选区域 {} 不一致：请用 {} 区的镜像 \
                 OCID，或切到 {} 区的账号/区域再创建。",
                img_region, region, region, img_region));
        }
    }
    let shape = or_val(&[get(&plan, "shape"), get(&params, "shape")],
                       Value::Null);
    if let Err(e) = check_shape_range(
        &shape,
        Some(&or_val(&[get(&plan, "ocpus"), get(&params, "ocpus")],
                     Value::Null)),
        Some(&or_val(&[get(&plan, "memory_gb"), get(&params, "memory_gb")],
                     Value::Null)),
        "抢机计划的 ") {
        return e;
    }
    if truthy(get(inp, "keys_error")) {
        return err(s(get(inp, "keys_error")));
    }
    json!({"ok": true, "profile": profile,
           "region": if region.is_empty() { Value::Null }
                     else { json!(region) }})
}

fn record_plan_failure(inp: &Value) -> Value {
    let message = s(get(inp, "message"));
    if stage(inp).is_some() {
        return json!({"ok": true, "recorded": false,
                      "warning": err_text(inp, &message),
                      "calls": [{"call": "warn"}]});
    }
    let detail = format!("抢机计划 {}", s(get(inp, "id")));
    json!({"ok": true, "recorded": true,
           "task": {"kind": "plan", "detail": detail, "status": "failed",
                    "log": message},
           "calls": [{"call": "create_task", "kind": "plan",
                      "detail": detail},
                     {"call": "append_log", "message": message},
                     {"call": "set_status", "status": "failed"}]})
}

fn run_plan_job(inp: &Value) -> Value {
    let pid = s(get(inp, "id"));
    let status = get(inp, "status").and_then(|v| v.as_str()).unwrap_or("");
    if status == "tampered" || status == "corrupt" {
        let what = if status == "tampered" { "验签失败" } else { "文件损坏" };
        let message = format!("抢机计划文件{}，已拒绝执行计划 {}。",
                              what, pid);
        return json!({"ok": false, "error": message,
                      "prints": [message],
                      "calls": [{"call": "warn"},
                                {"call": "record_plan_failure", "id": pid,
                                 "message": message}]});
    }
    let mut plan = dv(get(inp, "plan"));
    if plan.as_object().map(|o| o.is_empty()).unwrap_or(true) {
        for p in plan_dicts(get(inp, "plans")) {
            if p.get("id") == get(inp, "id") { plan = p; break; }
        }
    }
    if plan.as_object().map(|o| o.is_empty()).unwrap_or(true) {
        return json!({"ok": true, "skipped": true, "reason": "not_found",
                      "prints": [], "calls": []});
    }
    let enabled = get(&plan, "enabled").map(|v| truthy(Some(v)))
        .unwrap_or(true);
    if !enabled {
        return json!({"ok": true, "skipped": true, "reason": "disabled",
                      "prints": [], "calls": []});
    }
    let marker = format!("抢机计划 {}", pid);
    for t in lst(get(inp, "tasks")) {
        if t.is_object()
            && t.get("kind").and_then(|v| v.as_str()) == Some("grab")
            && matches!(t.get("status").and_then(|v| v.as_str()),
                        Some("pending") | Some("running"))
            && s(t.get("detail")).contains(&marker) {
            return json!({"ok": true, "skipped": true, "reason": "running",
                          "prints": [format!(
                              "抢机计划 {} 已有抢机任务在跑，本次触发跳过。",
                              pid)],
                          "calls": []});
        }
    }
    let cfg = dv(get(inp, "cfg"));
    let profile = or_val(&[get(&plan, "profile")], json!("DEFAULT"));
    let region = or_val(&[get(&cfg, "region"), get(&plan, "region")],
                        Value::Null);
    let params = if truthy(get(inp, "params")) {
        dv(get(inp, "params"))
    } else {
        plan_params(&json!({"plan": plan,
                            "defaults": dv(get(inp, "defaults"))}))
            .get("params").cloned().unwrap_or(json!({}))
    };
    if truthy(get(inp, "error_text")) || stage(inp).is_some() {
        let exc = err_text(inp, "start failed");
        return json!({"ok": false, "error": exc,
                      "prints": [format!("抢机计划 {} 触发失败：{}", pid, exc)],
                      "calls": []});
    }
    json!({"ok": true, "skipped": false, "profile": profile,
           "region": region, "params": params, "prints": [],
           "calls": [{"call": "resolve_cli", "profile": profile,
                      "region": region},
                     {"call": "validate_runtime", "profile": profile},
                     {"call": "start_grab",
                      "compartment": get(&cfg, "compartment").cloned()
                          .unwrap_or(Value::Null),
                      "prefix": marker}]})
}

fn sync_plan_jobs(inp: &Value) -> Value {
    if !truthy(get(inp, "scheduler")) {
        return json!({"ok": true, "skipped": true, "removed": [],
                      "added": [], "prints": [],
                      "jobs": lst(get(inp, "jobs"))});
    }
    let jobs: Vec<String> = lst(get(inp, "jobs")).iter()
        .map(|j| s(Some(j))).collect();
    let removed: Vec<String> = jobs.iter()
        .filter(|j| j.starts_with("plan-")).cloned().collect();
    let kept: Vec<String> = jobs.iter()
        .filter(|j| !j.starts_with("plan-")).cloned().collect();
    let cron_results = dv(get(inp, "cron_results"));
    let mut added: Vec<String> = vec![];
    let mut prints: Vec<Value> = vec![];
    for p in plan_dicts(get(inp, "plans")) {
        let enabled = p.get("enabled").map(|v| truthy(Some(v)))
            .unwrap_or(true);
        if !enabled { continue; }
        let pid = s(p.get("id"));
        if truthy(cron_results.get(&pid)) {
            prints.push(json!(format!(
                "抢机计划 {} 的 cron 无效，已跳过：{}", pid,
                py_repr(p.get("cron").unwrap_or(&Value::Null)))));
            continue;
        }
        added.push(format!("plan-{}", pid));
    }
    let mut new_jobs: Vec<Value> = kept.iter().map(|j| json!(j)).collect();
    new_jobs.extend(added.iter().map(|j| json!(j)));
    let mut calls: Vec<Value> = removed.iter()
        .map(|j| json!({"call": "remove_job", "id": j})).collect();
    calls.extend(added.iter().map(|j| json!(
        {"call": "add_job", "id": j, "replace_existing": true})));
    json!({"ok": true, "skipped": false, "removed": removed,
           "added": added, "prints": prints, "jobs": new_jobs,
           "calls": calls})
}

fn start_plan_scheduler(inp: &Value) -> Value {
    if truthy(get(inp, "scheduler")) {
        return json!({"ok": true,
                      "scheduler": get(inp, "scheduler").cloned()
                          .unwrap_or(Value::Null),
                      "prints": [], "calls": []});
    }
    if get(inp, "background_present") == Some(&json!(false))
        || get(inp, "trigger_present") == Some(&json!(false)) {
        return json!({"ok": true, "scheduler": Value::Null,
                      "prints": ["警告：APScheduler 未安装，抢机计划调度器\
                                  无法启动，请先 pip install apscheduler。"],
                      "calls": []});
    }
    json!({"ok": true, "scheduler": "background", "prints": [],
           "calls": [{"call": "new_scheduler"}, {"call": "sync_jobs"},
                     {"call": "add_job", "id": "plans-refresh",
                      "interval": 60, "replace_existing": true},
                     {"call": "start_scheduler"}]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "run_bootswap" => run_bootswap(inp),
        "start_bootswap" => start_bootswap(inp),
        "run_bootshrink" => run_bootshrink(inp),
        "start_bootshrink" => start_bootshrink(inp),
        "validate_cron" => validate_cron(inp),
        "check_cron_interval" => check_cron_interval(inp),
        "plans_persist_path" => plans_persist_path(inp),
        "load_plans_status" => load_plans_status(inp),
        "load_plans" => load_plans(inp),
        "save_plans" => save_plans(inp),
        "list_plans" => list_plans(inp),
        "get_plan" => get_plan(inp),
        "add_plan" => add_plan(inp),
        "delete_plan" => delete_plan(inp),
        "set_plan_enabled" => set_plan_enabled(inp),
        "reset_plans" => json!({"ok": true, "plans": [],
                                "calls": [{"call": "save_plans"}]}),
        "plan_job_id" => json!({"ok": true,
                                "job_id": format!("plan-{}",
                                                  s(get(inp, "id")))}),
        "plan_params" => plan_params(inp),
        "resolve_plan_image" => resolve_plan_image(inp),
        "validate_plan_runtime" => validate_plan_runtime(inp),
        "record_plan_failure" => record_plan_failure(inp),
        "run_plan_job" => run_plan_job(inp),
        "sync_plan_jobs" => sync_plan_jobs(inp),
        "refresh_plan_scheduler" => json!({"ok": true, "calls": [
            {"call": "acquire_lock"}, {"call": "sync_jobs"}]}),
        "start_plan_scheduler" => start_plan_scheduler(inp),
        "stop_plan_scheduler" => {
            if truthy(get(inp, "scheduler")) {
                json!({"ok": true, "scheduler": Value::Null,
                       "calls": [{"call": "shutdown", "wait": false}]})
            } else {
                json!({"ok": true, "scheduler": Value::Null, "calls": []})
            }
        }
        "tasks2_constants" => json!({
            "ok": true, "job_prefix": "plan-",
            "refresh_job_id": "plans-refresh", "sync_interval": 60,
            "arch": {"A1": "aarch64", "E2": "x86_64"},
            "shapes": ["E2", "A1"], "ocpus_range": [1, 4],
            "memory_range": [1, 24], "cron_min_interval": 300,
            "legacy_cutoff": 1795968000,
            "plans_file": "grabber_plans.json",
            "extra_keys": EXTRA_KEYS}),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
                          "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let inp = req.get("input").cloned().unwrap_or(json!({}));
    if !matches!(inp, Value::Object(_)) {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cron_interval_floor() {
        let out = check_cron_interval(&json!(
            {"expr": "* * * * *", "first": 0, "second": 60}));
        assert_eq!(out["ok"], json!(false));
        let ok = check_cron_interval(&json!(
            {"expr": "0 2 * * *", "first": 0, "second": 86400}));
        assert_eq!(ok["interval"], json!(86400));
    }
    #[test]
    fn plan_id_sequence() {
        let out = add_plan(&json!({"cron": "0 2 * * *", "shape": "A1",
            "ocpus": 1, "memory_gb": 6,
            "plans": [{"id": "p2"}, {"id": "px"}]}));
        assert_eq!(out["plan"]["id"], json!("p3"));
    }
    #[test]
    fn bootswap_failure_body() {
        let out = run_bootswap(&json!({"name": "甲", "error_stage": "bootswap",
            "error_text": "boom", "rolled": true}));
        assert!(out["notify"]["body"].as_str().unwrap()
                .contains("已换回旧盘。"));
    }
    #[test]
    fn legacy_tamper_cutoff() {
        let out = load_plans_status(&json!(
            {"data": [{"id": "p1"}], "mtime": 1795968000}));
        assert_eq!(out["status"], json!("tampered"));
    }
}
