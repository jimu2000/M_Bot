//! Batch63 pure-logic core: web/routes/boot_shrink (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const BACKUP_NOTE: &str =
    "备份是安全网，只有开机验证通过后才删，验证没通过不删。";
const TARGET_ERR: &str = "target_size_gb 必须是正整数（GB）";
const ID_FIELDS: [&str; 4] = ["new_volume_id", "old_volume_id",
    "backup_id", "helper_instance_id"];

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
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> &str { s(v).trim() }
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{f:.1}")
                } else { format!("{f}") }
            } else { n.to_string() }
        }
        other => other.to_string(),
    }
}
fn fmt_num(v: &Value) -> String {
    if let Some(f) = v.as_f64() {
        if f == f.trunc() && f.abs() < 1e16 {
            return format!("{}", f as i64);
        }
    }
    py_str(v)
}
fn first<'a>(o: &'a Map<String, Value>, keys: &[&str]) -> &'a Value {
    for k in keys {
        if let Some(v) = o.get(*k) {
            if !v.is_null() { return v; }
        }
    }
    &Value::Null
}
fn unwrap(v: &Value) -> Map<String, Value> {
    if let Some(o) = v.as_object() {
        let data = o.get("data").cloned().unwrap_or(Value::Null);
        if truthy(&data) {
            return obj(&data);
        }
        return o.clone();
    }
    Map::new()
}
fn name_of(o: &Map<String, Value>, fallback: &Value) -> Value {
    let name = first(o, &["display-name", "display_name", "name"]);
    if truthy(name) { return name.clone(); }
    let fid = s(fallback);
    let tail: String = fid.chars().rev().take(4)
        .collect::<String>().chars().rev().collect();
    json!(tail)
}
fn state_of(o: &Map<String, Value>) -> String {
    s(first(o, &["lifecycle-state", "lifecycle_state", "state"]))
        .to_uppercase()
}
fn size_of(o: &Map<String, Value>) -> Value {
    first(o, &["size-in-gbs", "size_in_gbs", "size"]).clone()
}
fn parse_target_value(v: &Value) -> Option<i64> {
    let text = py_str(v);
    let t = text.trim();
    // Python int(str): optional sign, digits, single underscores between.
    let body = t.strip_prefix(['+', '-']).unwrap_or(t);
    if body.is_empty() || body.starts_with('_') || body.ends_with('_')
        || body.contains("__")
        || !body.chars().all(|c| c.is_ascii_digit() || c == '_') {
        return None;
    }
    let cleaned: String = t.chars().filter(|c| *c != '_').collect();
    cleaned.parse::<i64>().ok().filter(|n| *n > 0)
}
fn err(status: i64, msg: String) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn oci_err(text: &Value) -> Value {
    err(502, format!("<oci_error:{}>", s(text)))
}
fn resolved_dict(inp: &Value) -> (Map<String, Value>, Option<Value>) {
    let r = get(inp, "resolved");
    if let Some(a) = r.as_array() {
        if a.len() >= 2 {
            if truthy(&a[0]) {
                return (obj(&a[1]), None);
            }
            return (Map::new(), Some(a[1].clone()));
        }
    }
    (obj(r), None)
}
fn stage_error(inp: &Value, stages: &[&str]) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    if stages.contains(&stage) {
        if stage.ends_with("_oci") {
            return Some(oci_err(get(inp, "error_text")));
        }
        return Some(err(400, s(get(inp, "error_text")).into()));
    }
    None
}
fn check_ids(container: &Map<String, Value>)
    -> Result<Map<String, Value>, Value>
{
    let mut ids = Map::new();
    for f in ID_FIELDS {
        let v = container.get(f).cloned().unwrap_or(Value::Null);
        let t = strip(&v);
        if t.is_empty() {
            return Err(err(400, format!("{f} 不能为空")));
        }
        ids.insert(f.into(), json!(t));
    }
    Ok(ids)
}
fn num_eq(a: &Value, b: &Value) -> bool {
    match (a.as_f64(), b.as_f64()) {
        (Some(x), Some(y)) => x == y,
        _ => a == b,
    }
}
fn num_lt(a: &Value, b: &Value) -> bool {
    match (a.as_f64(), b.as_f64()) {
        (Some(x), Some(y)) => x < y,
        _ => false,
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "parse_target" => match parse_target_value(get(inp, "value")) {
            Some(n) => json!([true, n]),
            None => json!([false, TARGET_ERR]),
        },
        "safe_public_ip" => {
            if truthy(get(inp, "error")) {
                Value::Null
            } else {
                get(inp, "ip").clone()
            }
        }
        "resolve_inputs" => {
            let detail = unwrap(get(inp, "detail"));
            let backup = unwrap(get(inp, "backup"));
            let old = unwrap(get(inp, "old"));
            let new = unwrap(get(inp, "new"));
            let helper = unwrap(get(inp, "helper"));
            let target = get(inp, "target").clone();
            let inst_name = name_of(&detail, get(inp, "instance_id"));
            let state = state_of(&detail);
            if truthy(get(inp, "require_stopped")) && state != "STOPPED" {
                if state == "RUNNING" {
                    return Some(json!([false,
                        "实例当前正在运行，请先停止实例再缩容启动盘"]));
                }
                let shown = if state.is_empty() { "未知" } else { &state };
                return Some(json!([false, format!(
                    "实例当前状态是 {shown}，只有已停止的实例才能缩容启动盘")]));
            }
            let backup_raw = first(&backup,
                &["lifecycle-state", "lifecycle_state", "state"]).clone();
            let backup_state = s(&backup_raw).to_uppercase();
            if backup_state != "AVAILABLE" {
                let shown = if truthy(&backup_raw) {
                    py_str(&backup_raw)
                } else { "未知".into() };
                return Some(json!([false, format!(
                    "备份当前状态是 {shown}，只有 AVAILABLE 状态的备份才能缩容")]));
            }
            let old_size = size_of(&old);
            let new_size = size_of(&new);
            if old_size.is_null() {
                return Some(json!([false, "查不到旧启动盘的大小"]));
            }
            if new_size.is_null() {
                return Some(json!([false, "查不到新启动盘的大小"]));
            }
            if !num_eq(&new_size, &target) {
                return Some(json!([false, format!(
                    "新启动盘实际大小是 {}GB，与目标大小 {}GB 不符",
                    fmt_num(&new_size), fmt_num(&target))]));
            }
            if !num_lt(&new_size, &old_size) {
                return Some(json!([false, format!(
                    "新启动盘 {}GB 不比旧启动盘 {}GB 小，无法缩容",
                    fmt_num(&new_size), fmt_num(&old_size))]));
            }
            let helper_name = name_of(&helper, get(inp, "helper_id"));
            let helper_state = state_of(&helper);
            if helper_state != "RUNNING" {
                let shown = if helper_state.is_empty() {
                    "未知"
                } else { &helper_state };
                return Some(json!([false, format!(
                    "辅助实例当前状态是 {shown}，只有运行中的实例才能作辅助机")]));
            }
            json!([true, {
                "instance_name": inst_name, "state": state,
                "backup_name": name_of(&backup, get(inp, "backup_id")),
                "backup_state": backup_state,
                "backup_size_gb": size_of(&backup),
                "old_volume": Value::Object(old),
                "new_volume": Value::Object(new),
                "old_size_gb": old_size, "new_size_gb": new_size,
                "helper_name": helper_name,
                "helper_state": helper_state}])
        }
        "plan_route" => {
            let query = obj(get(inp, "query"));
            let ids = match check_ids(&query) {
                Ok(v) => v,
                Err(e) => return Some(e),
            };
            let target_v = query.get("target_size_gb")
                .cloned().unwrap_or(Value::Null);
            let target = match parse_target_value(&target_v) {
                Some(n) => n,
                None => return Some(err(400, TARGET_ERR.into())),
            };
            if let Some(e) = stage_error(inp,
                &["resolve_value", "resolve_oci", "total_value",
                  "total_oci"]) {
                return Some(e);
            }
            let (resolved, rerr) = resolved_dict(inp);
            if let Some(e) = rerr {
                return Some(err(400, s(&e).into()));
            }
            let delete_old = query.get("delete_old")
                .cloned().unwrap_or(json!(true));
            let delete_backup = query.get("delete_backup")
                .cloned().unwrap_or(json!(false));
            let total = get(inp, "total_now").clone();
            let old_size = resolved.get("old_size_gb")
                .cloned().unwrap_or(Value::Null);
            let total_after = match total.as_f64() {
                Some(t) => {
                    let v = if truthy(&delete_old) {
                        match old_size.as_f64() {
                            Some(o) => t - o,
                            None => return Some(plan_body(inp, &ids, target,
                                &resolved, &delete_old, &delete_backup,
                                total.clone())),
                        }
                    } else { t };
                    if v == v.trunc() && v.abs() < 1e16 {
                        json!(v as i64)
                    } else { json!(v) }
                }
                None => total.clone(),
            };
            plan_body(inp, &ids, target, &resolved, &delete_old,
                      &delete_backup, total_after)
        }
        "shrink_route" => {
            let body = obj(get(inp, "body"));
            let confirm = body.get("confirm").cloned().unwrap_or(Value::Null);
            if !truthy(&confirm) {
                return Some(err(400, "请确认缩容（confirm=true）".into()));
            }
            let ids = match check_ids(&body) {
                Ok(v) => v,
                Err(e) => return Some(e),
            };
            let target_v = body.get("target_size_gb")
                .cloned().unwrap_or(Value::Null);
            let target = target_v.as_i64()
                .filter(|_| !target_v.is_boolean())
                .filter(|n| *n > 0);
            let target = match target {
                Some(n) => n,
                None => return Some(err(400, TARGET_ERR.into())),
            };
            if let Some(e) = stage_error(inp,
                &["resolve_value", "resolve_oci"]) {
                return Some(e);
            }
            let (_resolved, rerr) = resolved_dict(inp);
            if let Some(e) = rerr {
                return Some(err(400, s(&e).into()));
            }
            let helper_ip = get(inp, "helper_ip").clone();
            if !truthy(&helper_ip) {
                return Some(err(502,
                    "辅助实例暂无公网 IP，无法直连 SSH".into()));
            }
            let guard = strip(get(inp, "guard_key")).to_string();
            let mut key_present = !guard.is_empty();
            let mut key_source = if key_present {
                json!("guard_key")
            } else { Value::Null };
            if guard.is_empty() && truthy(get(inp, "key_exists")) {
                key_present = true;
                key_source = json!("/root/.ssh/rbot_guard");
            }
            let password_present = truthy(get(inp, "password_present"));
            if !password_present && !key_present {
                return Some(err(400,
                    "需先保存辅助实例的 root 密码或配置守护密钥才能直连 SSH"
                    .into()));
            }
            let delete_old = body.get("delete_old")
                .cloned().unwrap_or(json!(true));
            let delete_backup = body.get("delete_backup")
                .cloned().unwrap_or(json!(false));
            let runner = json!({
                "helper_ip": helper_ip,
                "password_present": password_present,
                "key_present": key_present, "key_source": key_source,
                "helper_instance_id": ids["helper_instance_id"]});
            let mut params = ids.clone();
            params.insert("target_size_gb".into(), json!(target));
            params.insert("delete_old".into(), json!(truthy(&delete_old)));
            params.insert("delete_backup".into(),
                          json!(truthy(&delete_backup)));
            params.insert("expected_size_gb".into(), json!(target));
            params.insert("target_ip".into(),
                          get(inp, "target_ip").clone());
            params.insert("ssh_port".into(),
                          get(inp, "recorded_port").clone());
            let notify = json!({
                "token_present": truthy(
                    &inp.get("notify_token_present")
                        .cloned().unwrap_or(json!(true))),
                "chat_present": truthy(
                    &inp.get("notify_chat_present")
                        .cloned().unwrap_or(json!(true)))});
            let stage = s(get(inp, "error_stage"));
            if stage == "start_oci" {
                let mut out = obj(&oci_err(get(inp, "error_text")));
                out.insert("runner".into(), runner);
                out.insert("params".into(), Value::Object(params));
                out.insert("notify".into(), notify);
                return Some(Value::Object(out));
            }
            if stage == "start_value" {
                let mut msg = s(get(inp, "sanitized")).to_string();
                if msg.is_empty() {
                    msg = s(get(inp, "error_text")).into();
                }
                let status = if msg.contains("正在缩容")
                    || msg.contains("正在换盘") { 409 } else { 400 };
                let mut out = obj(&err(status, msg));
                out.insert("runner".into(), runner);
                out.insert("params".into(), Value::Object(params));
                out.insert("notify".into(), notify);
                return Some(Value::Object(out));
            }
            let profile_v = if truthy(get(inp, "profile")) {
                get(inp, "profile").clone()
            } else {
                get(inp, "default").clone()
            };
            let profile = py_str(&profile_v);
            json!({"status": 200, "runner": runner,
                   "params": Value::Object(params), "notify": notify,
                   "require_stopped": true,
                   "clear": [format!("instances:{profile}"),
                             format!("volumes:{profile}"),
                             format!("quota:{profile}"), "cloudreport"],
                   "log": {"username": get(inp, "username"),
                           "instance_id": get(inp, "instance_id")},
                   "body": {"ok": true,
                            "instance_id": get(inp, "instance_id"),
                            "task_id": get(inp, "task_id"),
                            "message":
                                "启动盘缩容已开始，进度请在任务页查看"}})
        }
        "shrink_body_defaults" => json!({
            "new_volume_id": "", "old_volume_id": "", "backup_id": "",
            "helper_instance_id": "", "target_size_gb": 0,
            "delete_old": true, "delete_backup": false,
            "confirm": false, "required": []}),
        "shrink_constants" => json!({
            "backup_note": BACKUP_NOTE,
            "guard_key_path": "/root/.ssh/rbot_guard",
            "plan_require_stopped": false,
            "post_require_stopped": true,
            "routes": [
                {"method": "GET",
                 "path": "/api/instances/{instance_id}/boot-shrink/plan"},
                {"method": "POST",
                 "path": "/api/instances/{instance_id}/boot-shrink"}]}),
        _ => return None,
    })
}

fn plan_body(inp: &Value, ids: &Map<String, Value>, target: i64,
             resolved: &Map<String, Value>, delete_old: &Value,
             delete_backup: &Value, total_after: Value) -> Value {
    let backup_name = resolved.get("backup_name")
        .cloned().unwrap_or(Value::Null);
    let backup_name = if truthy(&backup_name) {
        backup_name
    } else {
        ids["backup_id"].clone()
    };
    let mut call = ids.clone();
    call.insert("target_size_gb".into(), json!(target));
    json!({"status": 200, "require_stopped": false,
           "call": Value::Object(call),
           "body": {"ok": true,
                    "instance_id": get(inp, "instance_id"),
                    "instance_name": resolved.get("instance_name")
                        .cloned().unwrap_or(Value::Null),
                    "state": resolved.get("state")
                        .cloned().unwrap_or(Value::Null),
                    "old_size_gb": resolved.get("old_size_gb")
                        .cloned().unwrap_or(Value::Null),
                    "new_size_gb": resolved.get("new_size_gb")
                        .cloned().unwrap_or(Value::Null),
                    "helper_name": resolved.get("helper_name")
                        .cloned().unwrap_or(Value::Null),
                    "backup_name": backup_name,
                    "backup_state": resolved.get("backup_state")
                        .cloned().unwrap_or(Value::Null),
                    "backup_size_gb": resolved.get("backup_size_gb")
                        .cloned().unwrap_or(Value::Null),
                    "delete_old": truthy(delete_old),
                    "delete_backup": truthy(delete_backup),
                    "backup_note": BACKUP_NOTE,
                    "singapore_total_after_gb": total_after}})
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
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let inp = req.get("input").cloned().unwrap_or_else(|| json!({}));
    if !inp.is_object() {
        fail("bad_input", "input must be an object");
    }
    match dispatch(op, &inp) {
        Some(result) => println!("{}", json!({"ok": true,
                                              "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parse_target_cases() {
        assert_eq!(dispatch("parse_target", &json!({"value": " 47 "}))
            .unwrap(), json!([true, 47]));
        assert_eq!(dispatch("parse_target", &json!({"value": "0"}))
            .unwrap()[0], json!(false));
    }
    #[test]
    fn resolve_running_blocked() {
        let v = dispatch("resolve_inputs", &json!({
            "instance_id": "i1",
            "detail": {"lifecycle-state": "RUNNING"},
            "require_stopped": true})).unwrap();
        assert_eq!(v[0], json!(false));
    }
    #[test]
    fn shrink_needs_confirm() {
        let v = dispatch("shrink_route",
            &json!({"body": {"confirm": false}})).unwrap();
        assert_eq!(v["status"], json!(400));
    }
    #[test]
    fn plan_total_after() {
        let v = dispatch("plan_route", &json!({
            "instance_id": "i1",
            "query": {"new_volume_id": "n", "old_volume_id": "o",
                      "backup_id": "b", "helper_instance_id": "h",
                      "target_size_gb": 47, "delete_old": true},
            "total_now": 141,
            "resolved": {"old_size_gb": 100, "new_size_gb": 47}}))
            .unwrap();
        assert_eq!(v["body"]["singapore_total_after_gb"], json!(41));
    }
}
