//! batch55 pure-logic core: web/routes/gfw+hosts (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic fake key/IP/host only. Shadow pool.
use serde_json::{json, Map, Value};
use std::io::Read;

const HOST_FIELDS: [&str; 8] = [
    "name", "host", "port", "username", "auth_type", "key_path", "tags", "notes",
];

fn get<'a>(i: &'a Value, k: &str) -> &'a Value {
    i.get(k).unwrap_or(&Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn text(v: &Value) -> String {
    v.as_str().map(|s| s.trim().to_string()).unwrap_or_default()
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(x) => x.clone(),
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{}.0", f as i64)
                } else {
                    format!("{}", f)
                }
            }
        }
        _ => v.to_string(),
    }
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        _ => py_str(v),
    }
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}

fn notify_chat_id(i: &Value) -> Value {
    if truthy(get(i, "bark_chat_id")) {
        return get(i, "bark_chat_id").clone();
    }
    arr(get(i, "allowed_ids")).into_iter().next().unwrap_or(Value::Null)
}

fn check_summary(i: &Value) -> Value {
    if !truthy(get(i, "token_present")) || !truthy(get(i, "chat_id")) {
        return json!({"run": false, "notify": false});
    }
    let results = arr(get(i, "results"));
    let (title, body) = if results.is_empty() {
        (
            "🛡️ GFW 检查".to_string(),
            "没有可检查的实例（未设置 API Key 或未开启任何实例）。".to_string(),
        )
    } else {
        let mut lines = Vec::new();
        for r in &results {
            let name_v = if truthy(get(r, "name")) {
                get(r, "name")
            } else if truthy(get(r, "instance_id")) {
                get(r, "instance_id")
            } else {
                &Value::Null
            };
            let name = if name_v.is_null() { "?".to_string() } else { py_str(name_v) };
            let detail = if truthy(get(r, "detail")) { py_str(get(r, "detail")) } else { String::new() };
            let changes = if r.get("changes").is_some() { py_str(get(r, "changes")) } else { "0".into() };
            let ip = if truthy(get(r, "ip")) { py_str(get(r, "ip")) } else { String::new() };
            lines.push(match get(r, "status").as_str() {
                Some("healthy") => format!("✅ {}：正常（{}）", name, detail),
                Some("recovered") => format!("🔁 {}：换了 {} 次 IP 已恢复，现 IP {}", name, changes, ip),
                Some("exhausted") => format!("⚠️ {}：换了 {} 次仍被墙，已暂停，下个周期继续", name, changes),
                Some("unknown") => format!("❓ {}：检测无结论（{}）", name, detail),
                Some("error") => format!("❌ {}：{}", name, detail),
                _ => format!("⏭️ {}：{}", name, detail),
            });
        }
        ("🛡️ GFW 检查完成".to_string(), lines.join("\n"))
    };
    json!({"run": true, "notify": {"title": title, "body": body,
           "group": "gfw-check", "chat_id": get(i, "chat_id")}})
}

fn gfw_status(i: &Value) -> Value {
    let cfg = get(i, "cfg");
    let part = |k: &str| {
        let v = get(cfg, k);
        if truthy(v) { v.clone() } else { json!({}) }
    };
    json!({"status": 200, "body": {
        "ok": true, "configured": truthy(get(i, "configured")),
        "key_masked": get(i, "key_masked"),
        "enabled": part("enabled"), "last_check": part("last_check"),
        "interval_minutes": get(i, "interval")}})
}

fn gfw_key_route(i: &Value) -> Value {
    let key = text(get(i, "key"));
    if key.chars().count() < 8 || key.chars().any(|c| c.is_whitespace()) {
        return err(400, json!("API Key 格式不正确（太短或含有空白字符）。"));
    }
    json!({"status": 200, "body": {"ok": true, "key_masked": get(i, "masked")},
           "actions": ["set_key"]})
}

fn gfw_instances(i: &Value) -> Value {
    let kind = get(i, "error_kind");
    if kind.as_str() == Some("ValueError") {
        return err(400, get(i, "error_text").clone());
    }
    if truthy(kind) {
        let t = if truthy(get(i, "error_text")) { py_str(get(i, "error_text")) } else { String::new() };
        return err(502, json!(format!("<oci_error:{}>", t)));
    }
    let mut out = Vec::new();
    for inst in arr(get(i, "instances")) {
        if get(&inst, "lifecycle-state").as_str() == Some("RUNNING")
            && truthy(get(&inst, "public-ip"))
        {
            let mut m = Map::new();
            for k in ["id", "display-name", "shape", "public-ip"] {
                m.insert(k.into(), get(&inst, k).clone());
            }
            out.push(Value::Object(m));
        }
    }
    let profile = if truthy(get(i, "profile")) {
        get(i, "profile").clone()
    } else {
        json!("DEFAULT")
    };
    json!({"status": 200, "body": {"ok": true, "profile": profile,
           "region": get(i, "region"), "cli_region": get(i, "cli_region"),
           "instances": out}})
}

fn gfw_toggle(i: &Value) -> Value {
    let body = get(i, "body");
    let instance_id = get(body, "instance_id");
    if !truthy(instance_id) {
        return err(400, json!("缺少 instance_id。"));
    }
    let mut cfg = obj(get(i, "cfg"));
    let mut enabled = obj(cfg.get("enabled").unwrap_or(&Value::Null));
    let on = truthy(get(body, "enabled"));
    enabled.insert(py_str(instance_id), json!(on));
    cfg.insert("enabled".into(), Value::Object(enabled.clone()));
    let or_null = |k: &str| {
        let v = get(body, k);
        if truthy(v) { v.clone() } else { Value::Null }
    };
    json!({"status": 200,
           "body": {"ok": true, "enabled": on},
           "cfg": cfg,
           "call": {"instance_id": instance_id, "profile": or_null("profile"),
                    "region": or_null("region"), "name": or_null("name"),
                    "ip": or_null("ip"), "enabled": on}})
}

fn gfw_check_now(i: &Value) -> Value {
    if !truthy(get(i, "configured")) {
        return err(400, json!("还没设置 RIPE Atlas API Key。"));
    }
    let enabled = get(i, "enabled");
    let any_on = match enabled {
        Value::Object(o) => o.values().any(truthy),
        Value::Array(a) => a.iter().any(truthy),
        v => truthy(v),
    };
    if !any_on {
        return err(400, json!("还没开启任何实例的监控。"));
    }
    json!({"status": 200, "body": {"ok": true, "started": true},
           "actions": ["thread_daemon_start"]})
}

fn hosts_file(i: &Value) -> Value {
    let d = get(i, "data_dir").as_str().unwrap_or("").trim_end_matches('/');
    if d.is_empty() {
        json!("hosts.json")
    } else {
        json!(format!("{}/hosts.json", d))
    }
}

fn clean(data: &Value) -> Map<String, Value> {
    let src = obj(data);
    let mut m = Map::new();
    for k in HOST_FIELDS {
        if let Some(v) = src.get(k) {
            m.insert(k.into(), v.clone());
        }
    }
    m
}

/// Returns Ok(cleaned_after_pop) or Err(message).
fn validate(data: &Map<String, Value>) -> Result<Map<String, Value>, String> {
    let mut data = data.clone();
    let field = |m: &Map<String, Value>, k: &str| m.get(k).cloned().unwrap_or(Value::Null);
    if text(&field(&data, "name")).is_empty() {
        return Err("主机名（name）不能为空".into());
    }
    if text(&field(&data, "host")).is_empty() {
        return Err("主机地址（host）不能为空".into());
    }
    let port = if data.contains_key("port") { field(&data, "port") } else { json!(22) };
    let port_ok = match &port {
        Value::Bool(b) => *b, // True == 1 valid, False == 0 invalid
        Value::Number(n) => n.as_i64().map(|p| (1..=65535).contains(&p)).unwrap_or(false),
        _ => false,
    };
    if !port_ok {
        return Err(format!("端口必须在 1-65535 之间，收到 {}", py_repr(&port)));
    }
    let auth = if data.contains_key("auth_type") {
        field(&data, "auth_type")
    } else {
        json!("password")
    };
    if auth.as_str() != Some("password") && auth.as_str() != Some("key") {
        return Err(format!(
            "auth_type 只能是 password 或 key，收到 {}",
            py_repr(&auth)
        ));
    }
    if auth.as_str() == Some("key") && text(&field(&data, "key_path")).is_empty() {
        return Err("auth_type=key 时必须提供 key_path（密钥文件路径）".into());
    }
    if auth.as_str() == Some("password") {
        data.shift_remove("key_path");
    }
    Ok(data)
}

fn create_host(i: &Value) -> Value {
    let hosts = arr(get(i, "hosts"));
    let mut cleaned = clean(get(i, "data"));
    cleaned.entry("port".to_string()).or_insert(json!(22));
    cleaned.entry("username".to_string()).or_insert(json!("root"));
    cleaned.entry("auth_type".to_string()).or_insert(json!("password"));
    cleaned.entry("tags".to_string()).or_insert(json!([]));
    cleaned.entry("notes".to_string()).or_insert(json!(""));
    match validate(&cleaned) {
        Err(msg) => json!([false, msg, hosts, false]),
        Ok(valid) => {
            let uuid = get(i, "uuid_hex").as_str().unwrap_or("");
            let id: String = uuid.chars().take(12).collect();
            let mut host = Map::new();
            host.insert("id".into(), json!(id));
            host.insert("last_used".into(), Value::Null);
            for (k, v) in valid {
                host.insert(k, v);
            }
            let host = Value::Object(host);
            let mut hosts = hosts;
            hosts.push(host.clone());
            json!([true, host, hosts, true])
        }
    }
}

fn update_host(i: &Value) -> Value {
    let mut hosts = arr(get(i, "hosts"));
    let cleaned = clean(get(i, "data"));
    for idx in 0..hosts.len() {
        if hosts[idx].is_object() && get(&hosts[idx], "id") == get(i, "host_id") {
            let mut merged = obj(&hosts[idx]);
            for (k, v) in &cleaned {
                merged.insert(k.clone(), v.clone());
            }
            if let Err(msg) = validate(&merged) {
                return json!([false, msg, hosts, false]);
            }
            let mut h = obj(&hosts[idx]);
            for (k, v) in &cleaned {
                h.insert(k.clone(), v.clone());
            }
            hosts[idx] = Value::Object(h.clone());
            return json!([true, Value::Object(h), hosts, true]);
        }
    }
    json!([false, Value::Null, hosts, false])
}

fn hosts_routes(i: &Value) -> Value {
    match get(i, "kind").as_str() {
        Some("GET") => json!({"status": 200, "body": {"ok": true, "hosts": get(i, "hosts")}}),
        Some("POST") => {
            if truthy(get(i, "error")) {
                err(400, get(i, "error").clone())
            } else {
                json!({"status": 201, "body": {"ok": true, "host": get(i, "host")}})
            }
        }
        Some("PUT") => {
            if truthy(get(i, "error")) {
                err(400, get(i, "error").clone())
            } else if get(i, "host").is_null() {
                err(404, json!(format!("主机不存在：{}", py_str(get(i, "host_id")))))
            } else {
                json!({"status": 200, "body": {"ok": true, "host": get(i, "host")}})
            }
        }
        Some("DELETE") => {
            if !truthy(get(i, "deleted")) {
                err(404, json!(format!("主机不存在：{}", py_str(get(i, "host_id")))))
            } else {
                json!({"status": 200, "body": {"ok": true, "host_id": get(i, "host_id")}})
            }
        }
        _ => err(404, json!("未知主机操作")),
    }
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "notify_chat_id" => notify_chat_id(i),
        "check_summary" => check_summary(i),
        "gfw_status" => gfw_status(i),
        "gfw_key_route" => gfw_key_route(i),
        "gfw_instances" => gfw_instances(i),
        "gfw_toggle" => gfw_toggle(i),
        "gfw_check_now" => gfw_check_now(i),
        "hosts_file" => hosts_file(i),
        "load_hosts" => {
            if truthy(get(i, "load_error")) || !get(i, "data").is_array() {
                json!([])
            } else {
                get(i, "data").clone()
            }
        }
        "clean_host" => Value::Object(clean(get(i, "data"))),
        "validate_host" => match validate(&obj(get(i, "data"))) {
            Ok(m) => json!([true, Value::Object(m)]),
            Err(msg) => json!([false, msg]),
        },
        "get_host_record" => arr(get(i, "hosts"))
            .into_iter()
            .find(|h| h.is_object() && get(h, "id") == get(i, "host_id"))
            .unwrap_or(Value::Null),
        "create_host" => create_host(i),
        "update_host" => update_host(i),
        "delete_host" => {
            let hosts = arr(get(i, "hosts"));
            let kept: Vec<Value> = hosts
                .iter()
                .filter(|h| get(h, "id") != get(i, "host_id"))
                .cloned()
                .collect();
            let deleted = kept.len() != hosts.len();
            json!([deleted, kept, deleted])
        }
        "mark_used" => {
            let mut hosts = arr(get(i, "hosts"));
            for h in hosts.iter_mut() {
                if h.is_object() && get(h, "id") == get(i, "host_id") {
                    h.as_object_mut()
                        .unwrap()
                        .insert("last_used".into(), get(i, "now_iso").clone());
                    return Some(json!([true, hosts, true]));
                }
            }
            json!([false, hosts, false])
        }
        "hosts_routes" => hosts_routes(i),
        "gfw_hosts_body_defaults" => json!({
            "gfw_key": {"key": ""},
            "gfw_toggle": {"instance_id": "", "profile": "", "region": "",
                           "name": "", "ip": "", "enabled": false},
            "host": {"name": null, "host": null, "port": 22, "username": "root",
                     "auth_type": "password", "key_path": null, "tags": [],
                     "notes": "", "password": null},
            "host_update": {"name": null, "host": null, "port": null,
                            "username": null, "auth_type": null,
                            "key_path": null, "tags": null, "notes": null,
                            "password": null},
            "required": {"host": ["name", "host"]},
        }),
        "gfw_hosts_constants" => json!({
            "host_fields": HOST_FIELDS,
            "auth_types": ["password", "key"],
            "gfw_group": "gfw-check",
            "gfw_min_key_len": 8,
            "routes": [
                {"method": "GET", "path": "/api/gfw/status"},
                {"method": "POST", "path": "/api/gfw/key"},
                {"method": "GET", "path": "/api/gfw/instances"},
                {"method": "POST", "path": "/api/gfw/toggle"},
                {"method": "POST", "path": "/api/gfw/check-now"},
                {"method": "GET", "path": "/api/hosts"},
                {"method": "POST", "path": "/api/hosts"},
                {"method": "PUT", "path": "/api/hosts/{host_id}"},
                {"method": "DELETE", "path": "/api/hosts/{host_id}"},
            ],
        }),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (ok, body, code) = match parsed {
        Err(_) => (false, json!({"code": "bad_json"}), 1),
        Ok(v) => {
            if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1)
            } else {
                let op = v.get("op").and_then(|s| s.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(json!({}));
                if !inp.is_object() {
                    (false, json!({"code": "bad_input"}), 1)
                } else {
                    match dispatch(op, &inp) {
                        Some(r) => (true, r, 0),
                        None => (false, json!({"code": "unknown_op"}), 1),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"ok": true, "result": body}));
    } else {
        println!("{}", json!({"ok": false, "error": body}));
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn check_summary_lines() {
        let r = dispatch("check_summary", &json!({"token_present": true, "chat_id": 1,
            "results": [{"status": "healthy", "name": "a", "detail": "ok"}]})).unwrap();
        assert_eq!(r["notify"]["body"], json!("✅ a：正常（ok）"));
    }
    #[test]
    fn validate_password_pops_key_path() {
        let r = dispatch("validate_host", &json!({"data": {
            "name": "w", "host": "h", "auth_type": "password", "key_path": "/k"}})).unwrap();
        assert_eq!(r[0], json!(true));
        assert!(r[1].get("key_path").is_none());
    }
    #[test]
    fn update_keeps_old_key_path() {
        let r = dispatch("update_host", &json!({
            "hosts": [{"id": "x", "name": "d", "host": "h", "auth_type": "key",
                       "key_path": "/k"}],
            "host_id": "x", "data": {"auth_type": "password"}})).unwrap();
        assert_eq!(r[1]["key_path"], json!("/k"));
    }
    #[test]
    fn gfw_key_whitespace() {
        let r = dispatch("gfw_key_route", &json!({"key": "fake key123"})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
}
