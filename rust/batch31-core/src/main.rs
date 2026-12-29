//! batch31 pure logic: oci/iam_profile_binding + objectstorage (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const BUCKET_FIELDS: &[&str] = &["name", "time-created",
    "public-access-type", "storage-tier"];
const OBJECT_FIELDS: &[&str] = &["name", "size", "time-created"];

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

/// Python repr() approximation (string quote switching + escapes).
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') {
                '"'
            } else {
                '\''
            };
            let mut out = String::new();
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if c == quote => {
                        out.push('\\');
                        out.push(c);
                    }
                    c if (c as u32) < 0x20 || (c as u32) == 0x7f => {
                        out.push_str(&format!("\\x{:02x}", c as u32));
                    }
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        Value::Array(a) => format!(
            "[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")
        ),
        Value::Object(o) => format!(
            "{{{}}}",
            o.iter()
                .map(|(k, v)| format!("{}: {}", py_repr(&json!(k)), py_repr(v)))
                .collect::<Vec<_>>()
                .join(", ")
        ),
        _ => py_str(v),
    }
}

fn list_of<'a>(v: &'a Value) -> Option<&'a Vec<Value>> {
    v.as_array()
}
fn contains(list: &Value, item: &Value) -> bool {
    list_of(list).map_or(false, |a| a.iter().any(|x| x == item))
}

fn parse_allowlist(value: &Value) -> Value {
    let s = match value.as_str() {
        Some(s) => s,
        None => return Value::Null,
    };
    let items: Vec<Value> = s
        .split(',')
        .map(|p| p.trim())
        .filter(|p| !p.is_empty())
        .map(|p| json!(p))
        .collect();
    if items.is_empty() {
        Value::Null
    } else {
        Value::Array(items)
    }
}

fn bound_profile(default: &Value, allowlist: &Value) -> Value {
    if let Some(a) = list_of(allowlist) {
        if !a.is_empty() {
            if truthy(default) && contains(allowlist, default) {
                return default.clone();
            }
            return a[0].clone();
        }
    }
    if truthy(default) {
        default.clone()
    } else {
        json!("")
    }
}

fn profile_allowed(profile: &Value, configured: &Value,
                   allowlist: &Value) -> bool {
    if !truthy(profile) {
        return true;
    }
    if !allowlist.is_null() {
        return contains(allowlist, profile);
    }
    if !configured.is_null() {
        return contains(configured, profile);
    }
    true
}

fn resolve_profile(requested: &Value, default: &Value,
                   configured: &Value, allowlist: &Value) -> Value {
    if !truthy(requested) {
        return json!([bound_profile(default, allowlist), Value::Null]);
    }
    let s = match requested.as_str() {
        Some(s) => s.trim().to_string(),
        None => py_str(requested).trim().to_string(),
    };
    if !profile_allowed(&json!(s), configured, allowlist) {
        return json!([Value::Null, format!(
            "账号 {} 不在服务端允许的账号白名单内，请使用面板配置的账号。", s)]);
    }
    json!([s, Value::Null])
}

fn extract_data(result: &Value) -> Value {
    match get(result, "data") {
        Some(d) => d.clone(),
        None => result.clone(),
    }
}

fn validate_bucket_name(name: &Value) -> Value {
    let ok = match name.as_str() {
        Some(s) => {
            let b = s.as_bytes();
            !b.is_empty() && b.len() <= 63
                && (b[0].is_ascii_lowercase() || b[0].is_ascii_digit())
                && b[1..].iter().all(|&c| {
                    c.is_ascii_lowercase() || c.is_ascii_digit()
                        || c == b'.' || c == b'-'
                })
        }
        None => false,
    };
    if ok {
        json!([true, name])
    } else {
        json!([false, format!(
            "Bucket 名不合法：{}（1-63 字符，小写字母/数字/点/横线，必须以字母或数字开头）",
            py_repr(name))])
    }
}

fn simplify(item: &Value, fields: &[&str]) -> Value {
    let mut out = Map::new();
    for k in fields {
        out.insert(k.to_string(), field(item, k));
    }
    Value::Object(out)
}

fn namespace_decision(namespace: &Value, fetched: &Value) -> Value {
    if truthy(namespace) {
        return json!([true, namespace]);
    }
    match fetched.as_str() {
        Some(s) if !s.is_empty() => json!([true, s]),
        _ => json!([false, "无法获取对象存储命名空间（SDK 返回异常）"]),
    }
}

fn upload_validate(bucket: &Value, object_name: &Value,
                   file_exists: &Value, file_path: &Value) -> Value {
    let v = validate_bucket_name(bucket);
    if v[0] == json!(false) {
        return v;
    }
    match object_name.as_str() {
        Some(s) if !s.is_empty() => {}
        _ => return json!([false, "对象名不能为空"]),
    }
    if !truthy(file_exists) {
        return json!([false,
            format!("上传文件不存在：{}", py_str(file_path))]);
    }
    json!([true, "ok"])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "parse_allowlist" => parse_allowlist(&field(inp, "value")),
        "bound_profile" => bound_profile(&field(inp, "default"),
                                         &field(inp, "allowlist")),
        "profile_allowed" => json!(profile_allowed(
            &field(inp, "profile"), &field(inp, "configured"),
            &field(inp, "allowlist"))),
        "resolve_profile" => resolve_profile(
            &field(inp, "requested"), &field(inp, "default"),
            &field(inp, "configured"), &field(inp, "allowlist")),
        "extract_data" => extract_data(&field(inp, "result")),
        "validate_bucket_name" => validate_bucket_name(&field(inp, "name")),
        "simplify_bucket" => simplify(&field(inp, "item"), BUCKET_FIELDS),
        "simplify_object" => simplify(&field(inp, "item"), OBJECT_FIELDS),
        "namespace_decision" => namespace_decision(
            &field(inp, "namespace"), &field(inp, "fetched")),
        "upload_validate" => upload_validate(
            &field(inp, "bucket"), &field(inp, "object_name"),
            &field(inp, "file_exists"), &field(inp, "file_path")),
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
    fn allowlist_and_bound() {
        assert_eq!(parse_allowlist(&json!("a, b ,,c")), json!(["a", "b", "c"]));
        assert_eq!(parse_allowlist(&json!(" , ")), Value::Null);
        assert_eq!(parse_allowlist(&Value::Null), Value::Null);
        assert_eq!(bound_profile(&json!("b"), &json!(["a", "b"])), json!("b"));
        assert_eq!(bound_profile(&json!("x"), &json!(["a", "b"])), json!("a"));
        assert_eq!(bound_profile(&Value::Null, &Value::Null), json!(""));
    }
    #[test]
    fn allowed_and_resolve() {
        assert!(profile_allowed(&json!(""), &json!(["a"]), &Value::Null));
        assert!(!profile_allowed(&json!("x"), &json!(["a"]), &Value::Null));
        assert!(profile_allowed(&json!("x"), &Value::Null, &Value::Null));
        assert_eq!(resolve_profile(&json!("  "), &json!("d"),
                                   &json!(["a"]), &Value::Null),
                   json!(["", Value::Null]));
        assert_eq!(resolve_profile(&json!("x"), &json!("d"),
                                   &json!(["a"]), &Value::Null)[0],
                   Value::Null);
    }
    #[test]
    fn bucket_and_repr() {
        assert_eq!(validate_bucket_name(&json!("a.b-c1"))[0], json!(true));
        assert_eq!(validate_bucket_name(&json!("-bad"))[0], json!(false));
        assert_eq!(validate_bucket_name(&json!("Bad"))[0], json!(false));
        assert!(validate_bucket_name(&json!("a'b"))[1]
            .as_str().unwrap().contains("\"a'b\""));
        assert!(validate_bucket_name(&Value::Null)[1]
            .as_str().unwrap().contains("None"));
    }
    #[test]
    fn namespace_and_upload() {
        assert_eq!(namespace_decision(&Value::Null, &json!("ns1")),
                   json!([true, "ns1"]));
        assert_eq!(namespace_decision(&Value::Null, &json!(""))[0],
                   json!(false));
        assert_eq!(upload_validate(&json!("ok-bucket"), &json!("o.txt"),
                                   &json!(true), &json!("/tmp/o.txt")),
                   json!([true, "ok"]));
        assert_eq!(upload_validate(&json!("ok-bucket"), &json!(""),
                                   &json!(true), &json!("/tmp/o.txt"))[1],
                   json!("对象名不能为空"));
        assert_eq!(extract_data(&json!({"data": 5})), json!(5));
        assert_eq!(extract_data(&json!({"x": 1})), json!({"x": 1}));
    }
}
