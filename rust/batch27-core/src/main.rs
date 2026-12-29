//! batch27 pure logic: oci/boot_backup (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}

const FIELDS: [&str; 9] = ["id", "display-name", "boot-volume-id",
    "size-in-gbs", "lifecycle-state", "source-type", "type",
    "time-created", "image-id"];

fn extract_data(result: &Value) -> Value {
    if let Some(m) = result.as_object() {
        if let Some(d) = m.get("data") { return d.clone(); }
    }
    result.clone()
}

fn simplify_backup(item: &Value) -> Value {
    let mut m = Map::new();
    for k in FIELDS { m.insert(k.to_string(), field(item, k)); }
    Value::Object(m)
}

fn is_counted(backup: &Value) -> bool {
    !matches!(get(backup, "lifecycle-state").and_then(|v| v.as_str()),
              Some("TERMINATED") | Some("TERMINATING"))
}

fn default_name(base: &Value, stamp: &Value) -> String {
    let b = base.as_str().unwrap_or("").trim();
    let b = if b.is_empty() { "boot-volume" } else { b };
    format!("{}-backup-{}", b, py_str(stamp))
}

fn list_backups(items: &Value, include_terminated: bool) -> Vec<Value> {
    let mut out: Vec<Value> = items.as_array()
        .map(|a| a.iter().map(simplify_backup).collect())
        .unwrap_or_default();
    if !include_terminated { out.retain(is_counted); }
    out.sort_by(|a, b| {
        let ka = match get(a, "time-created") {
            Some(v) if truthy(v) => py_str(v),
            _ => "9999".to_string(),
        };
        let kb = match get(b, "time-created") {
            Some(v) if truthy(v) => py_str(v),
            _ => "9999".to_string(),
        };
        ka.cmp(&kb)
    });
    out
}

fn backup_quota(items: &Value) -> Value {
    let listed: Vec<Value> = list_backups(items, false)
        .into_iter().filter(is_counted).collect();
    let count = listed.len();
    json!({"count": count, "limit": 5, "full": count >= 5,
           "oldest": listed.into_iter().next().unwrap_or(Value::Null)})
}

fn validate_type(t: &Value) -> Value {
    let upper = match t {
        Value::Null => String::new(),
        _ => py_str(t).to_uppercase(),
    };
    // Python: str(t or "").upper() — falsy non-null also empty.
    let upper = if truthy(t) { upper } else { String::new() };
    if upper == "FULL" || upper == "INCREMENTAL" {
        json!([true, upper])
    } else {
        json!([false, format!("备份类型只能是 FULL 或 INCREMENTAL，收到：{}", py_str(t))])
    }
}

fn wait_decision(state: &Value, backup_id: &Value, timeout: &Value,
                 deadline: bool) -> Value {
    let s = if truthy(state) { py_str(state).to_uppercase() } else { String::new() };
    if matches!(s.as_str(), "AVAILABLE" | "FAULTY" | "TERMINATED" | "TERMINATING") {
        return json!([true, s]);
    }
    if deadline {
        let id = py_str(backup_id);
        let tail: String = id.chars().rev().take(4).collect::<Vec<_>>()
            .into_iter().rev().collect();
        return json!([false, format!(
            "等待备份 …{} 可用超时（{} 秒），当前状态：{}",
            tail, py_str(timeout), if s.is_empty() { "未知" } else { &s })]);
    }
    json!(["continue", s])
}

fn retry_decision(error_text: &Value, attempt: &Value, max_attempts: &Value) -> Value {
    let max_a = if max_attempts.is_null() { 5.0 }
                else { max_attempts.as_f64().unwrap_or(5.0) };
    let att = attempt.as_f64().unwrap_or(0.0);
    let text = if truthy(error_text) { py_str(error_text) } else { String::new() };
    if text.contains("LimitExceeded") {
        json!(if att < max_a - 1.0 { "retry" } else { "raise_last" })
    } else {
        json!("raise")
    }
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let g = |k: &str| field(input, k);
    Some(match op {
        "extract_data" => extract_data(&g("result")),
        "simplify_backup" => simplify_backup(&g("item")),
        "is_counted_backup" => json!(is_counted(&g("backup"))),
        "default_backup_name" => json!(default_name(&g("base"), &g("stamp"))),
        "list_backups" => json!(list_backups(&g("items"),
                                             truthy(&g("include_terminated")))),
        "backup_quota" => backup_quota(&g("items")),
        "validate_backup_type" => validate_type(&g("type")),
        "wait_decision" => wait_decision(&g("state"), &g("backup_id"),
                                         &g("timeout"),
                                         truthy(&g("deadline_reached"))),
        "retry_decision" => retry_decision(&g("error_text"), &g("attempt"),
                                           &g("max_attempts")),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if get(&v, "schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false, "error": {"code": "bad_input"}}))
                } else {
                    match dispatch(op, &input) {
                        Some(r) => (0, json!({"schema_version": 1, "op": op, "ok": true, "result": r})),
                        None => (1, json!({"ok": false,
                                           "error": {"code": "unknown_op"}})),
                    }
                }
            }
        }
    };
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn extract_and_simplify() {
        assert_eq!(extract_data(&json!({"data": 1})), json!(1));
        assert_eq!(extract_data(&json!({"x": 1})), json!({"x": 1}));
        let s = simplify_backup(&json!({"id": "a", "extra": 1}));
        assert_eq!(s["id"], json!("a"));
        assert_eq!(s["type"], Value::Null);
        assert!(s.get("extra").is_none());
    }
    #[test]
    fn counted_and_name() {
        assert!(is_counted(&json!({"lifecycle-state": "AVAILABLE"})));
        assert!(!is_counted(&json!({"lifecycle-state": "TERMINATED"})));
        assert!(is_counted(&json!({"lifecycle-state": "terminated"})));
        assert_eq!(default_name(&json!(""), &json!("20260101-1200")),
                   "boot-volume-backup-20260101-1200");
    }
    #[test]
    fn list_and_quota() {
        let items = json!([
            {"id": "b", "lifecycle-state": "AVAILABLE",
             "time-created": "2026-01-02T00:00:00Z"},
            {"id": "a", "lifecycle-state": "TERMINATED",
             "time-created": "2026-01-01T00:00:00Z"}]);
        assert_eq!(list_backups(&items, false).len(), 1);
        assert_eq!(list_backups(&items, true)[0]["id"], json!("a"));
        assert_eq!(backup_quota(&items)["count"], json!(1));
    }
    #[test]
    fn type_wait_retry() {
        assert_eq!(validate_type(&json!("full")), json!([true, "FULL"]));
        assert_eq!(validate_type(&json!("x"))[0], json!(false));
        assert_eq!(wait_decision(&json!("CREATING"), &json!("fake1234"),
                                 &json!(60), false),
                   json!(["continue", "CREATING"]));
        assert_eq!(retry_decision(&json!("LimitExceeded"), &json!(0),
                                  &Value::Null), json!("retry"));
        assert_eq!(retry_decision(&json!("Other"), &json!(0), &json!(5)),
                   json!("raise"));
    }
}
