//! batch22 pure logic: oci/images (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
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

/// Python str() approximation for JSON scalars.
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

/// Python repr() approximation (strings single-quoted).
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        _ => py_str(v),
    }
}

fn ocid_region(v: &Value) -> Option<String> {
    let s = v.as_str()?;
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() < 4 || parts[0] != "ocid1" || parts[1] != "image"
        || parts[2] != "oc1" || parts[3].is_empty() {
        return None;
    }
    Some(parts[3].to_lowercase())
}

fn image_field(item: &Value, names: &[&str]) -> Value {
    if !truthy(item) { return Value::Null; }
    let Some(obj) = item.as_object() else { return Value::Null };
    for name in names {
        if let Some(v) = obj.get(*name) {
            if !v.is_null() { return v.clone(); }
        }
    }
    Value::Null
}

fn arch_from_name(v: &Value) -> Option<&'static str> {
    let low = v.as_str()?.to_lowercase();
    if low.contains("aarch64") || low.contains("arm64") {
        Some("aarch64")
    } else if low.contains("x86_64") || low.contains("amd64") {
        Some("x86_64")
    } else {
        None
    }
}

fn select_region_image(inp: &Value) -> Value {
    let arch_v = inp.get("arch").cloned().unwrap_or(Value::Null);
    let arch = arch_v.as_str().unwrap_or("");
    if arch != "aarch64" && arch != "x86_64" {
        return json!([false, format!(
            "未知的镜像架构：{}（只支持 aarch64 / x86_64）", py_repr(&arch_v))]);
    }
    let region_v = inp.get("region").cloned().unwrap_or(Value::Null);
    if !truthy(&region_v) || py_str(&region_v).trim().is_empty() {
        return json!([false, "未指定区域：无法按区域解析系统镜像"]);
    }
    let region = py_str(&region_v).trim().to_lowercase();
    let os_name = py_str(inp.get("os_name").unwrap_or(&Value::Null));
    let os_version = py_str(inp.get("os_version").unwrap_or(&Value::Null));
    let images = inp.get("images").cloned().unwrap_or(Value::Null);
    let Some(list) = images.as_array() else {
        return json!([false, format!(
            "列出 {} 区的 {} {} 镜像失败：镜像列表返回异常（不是列表）",
            region, os_name, os_version)]);
    };
    let mut candidates: Vec<(String, Value)> = Vec::new();
    for item in list {
        if !item.is_object() { continue; }
        let name = image_field(item, &["display-name", "display_name"]);
        let mut inferred = arch_from_name(&name);
        if inferred.is_none() && arch == "x86_64" { inferred = Some("x86_64"); }
        if inferred != Some(arch) { continue; }
        let id = image_field(item, &["id"]);
        if !truthy(&id) { continue; }
        let created_v = image_field(item, &["time-created", "time_created"]);
        let created = if truthy(&created_v) { py_str(&created_v) } else { String::new() };
        candidates.push((created, id));
    }
    if candidates.is_empty() {
        return json!([false, format!(
            "在 {} 区找不到 {} 架构的 {} {} 镜像：请确认该区域有该系统镜像，或先在 region_plans.json 里给该账号+区域配好镜像 OCID。",
            region, arch, os_name, os_version)]);
    }
    candidates.sort_by(|a, b| a.0.cmp(&b.0)); // stable
    json!([true, candidates.last().unwrap().1])
}

fn resolve_fallback(inp: &Value) -> Value {
    if truthy(inp.get("lookup_ok").unwrap_or(&Value::Null)) {
        return json!([true, inp.get("lookup_value").cloned().unwrap_or(Value::Null)]);
    }
    let fallback = inp.get("fallback_id").and_then(|v| v.as_str())
        .map(|s| s.trim().to_string()).unwrap_or_default();
    let region_v = inp.get("region").cloned().unwrap_or(Value::Null);
    if !fallback.is_empty() && !fallback.contains("xxxxxxxx") {
        if ocid_region(&Value::String(fallback.clone()))
            == Some(py_str(&region_v).to_lowercase()) {
            return json!([true, fallback]);
        }
    }
    let err = py_str(inp.get("lookup_error").unwrap_or(&Value::Null));
    json!([false, format!(
        "{}（fallback 镜像不是 {} 区的有效 OCID，未回落到异区镜像）",
        err, py_str(&region_v))])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    Some(match op {
        "ocid_region" => match ocid_region(&get("image_id")) {
            Some(r) => json!(r), None => Value::Null },
        "image_field" => {
            let names_v = get("names");
            let names: Vec<String> = names_v.as_array().map(|a| a.iter()
                .filter_map(|n| n.as_str().map(|s| s.to_string())).collect())
                .unwrap_or_default();
            let refs: Vec<&str> = names.iter().map(|s| s.as_str()).collect();
            image_field(&get("item"), &refs)
        }
        "arch_from_name" => match arch_from_name(&get("name")) {
            Some(a) => json!(a), None => Value::Null },
        "select_region_image" => select_region_image(inp),
        "resolve_fallback" => resolve_fallback(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (ok, body, code, op_echo) = match parsed {
        Err(_) => (false, json!({"code": "bad_json"}), 1, String::new()),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1, String::new())
            } else {
                let op = v.get("op").and_then(|x| x.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(Value::Null);
                if !inp.is_object() && !inp.is_null() {
                    (false, json!({"code": "bad_input"}), 1, op.to_string())
                } else {
                    match dispatch(op, &inp) {
                        Some(result) => (true, result, 0, op.to_string()),
                        None => (false, json!({"code": "unknown_op"}), 1, op.to_string()),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"schema_version": 1, "op": op_echo, "ok": true, "result": body}));
    } else {
        println!("{}", json!({"schema_version": 1, "ok": false, "error": body}));
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn region_parse() {
        assert_eq!(ocid_region(&json!("ocid1.image.oc1.ap-singapore-1.aaaa")),
                   Some("ap-singapore-1".into()));
        assert_eq!(ocid_region(&json!("ocid1.instance.oc1.x.y")), None);
        assert_eq!(ocid_region(&json!(123)), None);
    }
    #[test]
    fn arch_priority() {
        assert_eq!(arch_from_name(&json!("img-aarch64-x86_64")), Some("aarch64"));
        assert_eq!(arch_from_name(&json!("img-amd64")), Some("x86_64"));
        assert_eq!(arch_from_name(&json!("img")), None);
    }
    #[test]
    fn select_latest() {
        let inp = json!({"images": [
            {"display-name": "Debian-aarch64", "id": "ocid1.image.oc1.r.old",
             "time-created": "2026-01-01"},
            {"display-name": "Debian-aarch64", "id": "ocid1.image.oc1.r.new",
             "time-created": "2026-02-01"}],
            "region": "ap-singapore-1", "arch": "aarch64",
            "os_name": "Debian", "os_version": "13"});
        assert_eq!(select_region_image(&inp),
                   json!([true, "ocid1.image.oc1.r.new"]));
    }
    #[test]
    fn fallback_region_guard() {
        let inp = json!({"lookup_ok": false, "lookup_value": null,
            "lookup_error": "boom", "region": "ap-singapore-1",
            "fallback_id": "ocid1.image.oc1.us-chicago-1.aaaa"});
        let r = resolve_fallback(&inp);
        assert_eq!(r[0], json!(false));
    }
}
