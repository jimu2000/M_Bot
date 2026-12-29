//! batch32 pure logic: oci/volume (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const BOOT_FIELDS: &[&str] = &["id", "display-name", "size-in-gbs",
    "lifecycle-state", "availability-domain", "time-created"];
const VOLUME_FIELDS: &[&str] = &["id", "display-name", "size-in-gbs",
    "lifecycle-state"];
const ATTACH_FIELDS: &[&str] = &["boot-volume-id", "instance-id",
    "lifecycle-state"];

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
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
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
/// Python repr() approximation.
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
            let mut out = String::new();
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if c == quote => { out.push('\\'); out.push(c); }
                    c if (c as u32) < 0x20 || (c as u32) == 0x7f =>
                        out.push_str(&format!("\\x{:02x}", c as u32)),
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, v)| format!("{}: {}", py_repr(&json!(k)), py_repr(v)))
                .collect::<Vec<_>>().join(", ")),
        _ => py_str(v),
    }
}
fn pick(item: &Value, fields: &[&str]) -> Value {
    let mut m = Map::new();
    for k in fields { m.insert(k.to_string(), field(item, k)); }
    Value::Object(m)
}
fn items_of(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}

fn simplify_boot_volume(item: &Value) -> Value {
    let mut out = pick(item, BOOT_FIELDS);
    let m = out.as_object_mut().unwrap();
    if truthy(&field(item, "instance-id")) {
        m.insert("instance-id".into(), field(item, "instance-id"));
    }
    if !field(item, "vpus-per-gb").is_null() {
        m.insert("vpus-per-gb".into(), field(item, "vpus-per-gb"));
    }
    out
}
fn simplify_volumes(items: &Value) -> Value {
    Value::Array(items_of(items).iter()
        .map(|it| pick(it, VOLUME_FIELDS)).collect())
}
fn simplify_attachments(items: &Value, include_id: &Value) -> Value {
    Value::Array(items_of(items).iter().map(|it| {
        let mut row = pick(it, ATTACH_FIELDS);
        if truthy(include_id) {
            row.as_object_mut().unwrap()
                .insert("id".into(), field(it, "id"));
        }
        row
    }).collect())
}
fn orphan_volumes(volumes: &Value, attachments: &Value) -> Value {
    let attached: Vec<Value> = items_of(attachments).iter()
        .filter(|a| matches!(field(a, "lifecycle-state").as_str(),
                             Some("ATTACHED") | Some("ATTACHING")))
        .map(|a| field(a, "boot-volume-id")).collect();
    Value::Array(items_of(volumes).into_iter().filter(|v| {
        field(v, "lifecycle-state").as_str() == Some("AVAILABLE")
            && !attached.contains(&field(v, "id"))
            && !truthy(&field(v, "instance-id"))
    }).collect())
}
fn total_gb(volumes: &Value) -> Value {
    let mut total = 0.0f64;
    let mut all_int = true;
    for v in items_of(volumes) {
        if matches!(field(&v, "lifecycle-state").as_str(),
                    Some("TERMINATING") | Some("TERMINATED")) { continue; }
        match field(&v, "size-in-gbs") {
            Value::Bool(b) => total += if b { 1.0 } else { 0.0 },
            Value::Number(n) => {
                if n.as_i64().is_none() && n.as_u64().is_none() { all_int = false; }
                total += n.as_f64().unwrap_or(0.0);
            }
            _ => {}
        }
    }
    if all_int { json!(total as i64) } else { json!(total) }
}
/// Python int() approximation.
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else {
                let f = n.as_f64()?;
                if f.is_finite() { Some(f.trunc() as i64) } else { None }
            }
        }
        Value::String(s) => {
            let s = s.trim();
            if s.is_empty() { return None; }
            let (sign, rest) = match s.strip_prefix('-') {
                Some(r) => (-1i64, r),
                None => (1, s.strip_prefix('+').unwrap_or(s)),
            };
            if rest.is_empty() || rest.starts_with('_')
                || rest.ends_with('_') || rest.contains("__") { return None; }
            let digits: String = rest.chars().filter(|c| *c != '_').collect();
            if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
                return None;
            }
            digits.parse::<i64>().ok().map(|n| sign * n)
        }
        _ => None,
    }
}
fn validate_resize(size: &Value) -> Value {
    match py_int(size) {
        Some(n) if n > 0 => json!([true, n]),
        _ => json!([false,
            format!("size_in_gbs 必须为正整数，收到 {}", py_repr(size))]),
    }
}
fn validate_vpus(value: &Value) -> Value {
    match py_int(value) {
        None => json!([false,
            format!("vpus_per_gb 必须是整数，收到 {}", py_repr(value))]),
        Some(n) if [10, 20, 30].contains(&n) => json!([true, n]),
        Some(n) => json!([false,
            format!("vpus_per_gb 必须是 (10, 20, 30) 之一，收到 {}", n)]),
    }
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "simplify_boot_volume" => simplify_boot_volume(&f("item")),
        "simplify_volumes" => simplify_volumes(&f("items")),
        "simplify_attachments" =>
            simplify_attachments(&f("items"), &f("include_id")),
        "orphan_volumes" => orphan_volumes(&f("volumes"), &f("attachments")),
        "total_gb" => total_gb(&f("volumes")),
        "validate_resize" => validate_resize(&f("size")),
        "validate_vpus" => validate_vpus(&f("value")),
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
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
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
    fn boot_fields() {
        let r = simplify_boot_volume(&json!({"id": "v1", "vpus-per-gb": 0}));
        assert_eq!(r["vpus-per-gb"], json!(0));
        assert!(r.get("instance-id").is_none());
        let r2 = simplify_boot_volume(&json!({"id": "v1",
            "instance-id": "i1", "vpus-per-gb": null}));
        assert_eq!(r2["instance-id"], json!("i1"));
        assert!(r2.get("vpus-per-gb").is_none());
    }
    #[test]
    fn orphan_and_total() {
        let vols = json!([
            {"id": "v1", "lifecycle-state": "AVAILABLE", "size-in-gbs": 50},
            {"id": "v2", "lifecycle-state": "AVAILABLE", "size-in-gbs": 50},
            {"id": "v3", "lifecycle-state": "TERMINATED", "size-in-gbs": 50}]);
        let atts = json!([{"boot-volume-id": "v1",
                           "lifecycle-state": "ATTACHED"}]);
        let o = orphan_volumes(&vols, &atts);
        assert_eq!(o.as_array().unwrap().len(), 1);
        assert_eq!(o[0]["id"], json!("v2"));
        assert_eq!(total_gb(&vols), json!(100));
    }
    #[test]
    fn resize() {
        assert_eq!(validate_resize(&json!("1_000")), json!([true, 1000]));
        assert_eq!(validate_resize(&json!(50.9)), json!([true, 50]));
        assert_eq!(validate_resize(&json!(true)), json!([true, 1]));
        assert_eq!(validate_resize(&json!(0))[0], json!(false));
        assert_eq!(validate_resize(&json!("_50"))[0], json!(false));
    }
    #[test]
    fn vpus_and_attach() {
        assert_eq!(validate_vpus(&json!(20)), json!([true, 20]));
        assert!(validate_vpus(&json!(15))[1].as_str().unwrap()
            .contains("收到 15"));
        assert_eq!(validate_vpus(&json!("x"))[0], json!(false));
        let a = simplify_attachments(
            &json!([{"id": "a1", "boot-volume-id": "v1"}]), &json!(true));
        assert_eq!(a[0]["id"], json!("a1"));
        let b = simplify_attachments(
            &json!([{"id": "a1", "boot-volume-id": "v1"}]), &json!(false));
        assert!(b[0].get("id").is_none());
    }
}
