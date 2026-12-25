//! batch58 pure-logic core: web/routes/bind_domain (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic instance/zone/IP/domain only.
use serde_json::{json, Map, Value};
use std::io::Read;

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
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn err_extra(status: i64, msg: Value, extra: Map<String, Value>) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(false));
    body.insert("error".into(), msg);
    for (k, v) in extra {
        body.insert(k, v);
    }
    json!({"status": status, "body": Value::Object(body)})
}
fn invalid_cf() -> Value {
    let mut e = Map::new();
    e.insert("code".into(), json!("invalid_cf_id"));
    err_extra(400, json!("<invalid_cf_id>"), e)
}
fn oci(text: &Value) -> Value {
    let t = if text.is_null() { String::new() } else { py_str(text) };
    err(502, json!(format!("<oci_error:{}>", t)))
}
fn cf(kind: &str, text: &Value) -> Value {
    let t = if text.is_null() { String::new() } else { py_str(text) };
    let mut e = Map::new();
    e.insert("kind".into(), json!(kind));
    err_extra(502, json!(format!("<cf_error:{}>", t)), e)
}

fn valid_instance_id(v: &Value) -> bool {
    let s = match v.as_str() {
        Some(s) if !s.is_empty() => s,
        _ => return false,
    };
    let chars: Vec<char> = s.chars().collect();
    if chars.len() > 256 {
        return false;
    }
    if !chars[0].is_ascii_alphanumeric() {
        return false;
    }
    chars[1..]
        .iter()
        .all(|c| c.is_ascii_alphanumeric() || *c == '.' || *c == '_' || *c == '-')
}

fn get_client_decision(i: &Value) -> Value {
    if truthy(get(i, "configured_present")) {
        json!({"ok": true, "source": "configured"})
    } else if !truthy(get(i, "fallback_present")) {
        json!({"ok": false, "error_type": "CloudflareError",
               "error": "Cloudflare 客户端未就绪", "kind": "config"})
    } else {
        json!({"ok": true, "source": "fallback"})
    }
}

fn conflict(fqdn: &Value, record: &Value, zone_name: &Value) -> Value {
    let content = record.get("content").cloned().unwrap_or(Value::Null);
    let mut e = Map::new();
    e.insert("exists".into(), json!(true));
    e.insert("fqdn".into(), fqdn.clone());
    e.insert("existing".into(), record.clone());
    e.insert("zone_name".into(), zone_name.clone());
    err_extra(
        409,
        json!(format!(
            "{} 已有一条 A 记录指向 {}，确认覆盖后可更新",
            py_str(fqdn),
            py_str(&content)
        )),
        e,
    )
}

fn bind_route(i: &Value) -> Value {
    let instance_id = get(i, "instance_id");
    if !valid_instance_id(instance_id) {
        return err(400, json!("instance_id 格式不对"));
    }
    let zone_valid = i.get("zone_valid").map(truthy).unwrap_or(true);
    if !zone_valid {
        return invalid_cf();
    }
    let kind = get(i, "error_kind").as_str().unwrap_or("");
    let text = get(i, "error_text");
    if kind == "resolve_value" {
        return err(400, text.clone());
    }
    if kind == "resolve_oci" {
        return oci(text);
    }
    let public_ip = get(i, "public_ip");
    if !truthy(public_ip) {
        return err(400, json!("该实例没有公网 IP，无法绑定域名"));
    }
    let sub_ok = i.get("sub_ok").map(truthy).unwrap_or(true);
    if !sub_ok {
        return err(
            400,
            json!("二级域名格式不对：只允许字母、数字、-、_、.，或单独一个 @"),
        );
    }
    if kind == "client_cf" || kind == "zone_cf" {
        return cf(kind, text);
    }
    let zone = get(i, "zone");
    let zone_name = if zone.is_object() {
        zone.get("name").cloned().unwrap_or(Value::Null)
    } else {
        zone.clone()
    };
    if !truthy(&zone_name) {
        return err(404, json!("Zone 不存在"));
    }
    let mut fqdn = get(i, "fqdn").clone();
    if !truthy(&fqdn) {
        let sub = get(i, "sub");
        let label = if truthy(sub) { sub } else { get(i, "subdomain") };
        fqdn = if label.as_str() == Some("@") {
            zone_name.clone()
        } else {
            json!(format!("{}.{}", py_str(label), py_str(&zone_name)))
        };
    }
    if kind == "bind_cf" {
        return cf(kind, text);
    }
    let action = get(i, "action");
    if action.as_str() == Some("exists_conflict") {
        return conflict(&fqdn, get(i, "record"), &zone_name);
    }
    json!({"status": 200, "body": {"ok": true, "instance_id": instance_id,
           "fqdn": fqdn, "ip": public_ip, "action": action,
           "record": get(i, "record"), "zone_name": zone_name}})
}

fn bindings_route(i: &Value) -> Value {
    let payload = get(i, "payload");
    if !payload.is_object() {
        return json!({"status": 200, "body": payload, "passthrough": true});
    }
    let instances = match i.get("instances") {
        Some(v) if !v.is_null() => v.clone(),
        _ => payload.get("instances").cloned().unwrap_or(json!([])),
    };
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    body.insert(
        "profile".into(),
        payload.get("profile").cloned().unwrap_or(Value::Null),
    );
    body.insert(
        "region".into(),
        payload.get("region").cloned().unwrap_or(Value::Null),
    );
    let headers = json!({"Cache-Control": "no-store"});
    let kind = get(i, "error_kind");
    if truthy(kind) {
        let (cf_status, warning) = match kind.as_str().unwrap_or("") {
            "config" => (
                "not_configured",
                "Cloudflare 凭据未配置，查不到绑定关系（不是未绑定），请先在 DNS 管理页配置凭据",
            ),
            "auth" => (
                "auth_error",
                "Cloudflare 认证失败，查不到绑定关系（不是未绑定），请在 DNS 管理页检查凭据",
            ),
            "rate_limit" => (
                "rate_limit",
                "Cloudflare 请求过于频繁，绑定关系暂查不到，请稍后再试",
            ),
            _ => ("error", "Cloudflare 查询失败，绑定关系未知（不是未绑定）"),
        };
        let bindings: Vec<Value> = instances
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|inst| json!({"instance": inst, "domains": []}))
            .collect();
        body.insert("cf_status".into(), json!(cf_status));
        body.insert("warning".into(), json!(warning));
        body.insert("warnings".into(), json!([warning]));
        body.insert("zones_total".into(), json!(0));
        body.insert("zones_scanned".into(), json!(0));
        body.insert("bindings".into(), json!(bindings));
        return json!({"status": 200, "body": Value::Object(body),
                      "headers": headers});
    }
    let result = get(i, "result");
    let empty = Map::new();
    let r = result.as_object().unwrap_or(&empty);
    let warnings = r
        .get("warnings")
        .filter(|v| truthy(v))
        .cloned()
        .unwrap_or(json!([]));
    let cf_status = r
        .get("cf_status")
        .filter(|v| truthy(v))
        .cloned()
        .unwrap_or_else(|| {
            if truthy(&warnings) {
                json!("partial")
            } else {
                json!("ok")
            }
        });
    let warning = warnings
        .as_array()
        .and_then(|a| a.first().cloned())
        .unwrap_or(Value::Null);
    body.insert("cf_status".into(), cf_status);
    body.insert("warning".into(), warning);
    body.insert("warnings".into(), warnings);
    body.insert(
        "zones_total".into(),
        r.get("zones_total").cloned().unwrap_or(json!(0)),
    );
    body.insert(
        "zones_scanned".into(),
        r.get("zones_scanned").cloned().unwrap_or(json!(0)),
    );
    body.insert(
        "bindings".into(),
        r.get("bindings")
            .filter(|v| truthy(v))
            .cloned()
            .unwrap_or(json!([])),
    );
    json!({"status": 200, "body": Value::Object(body), "headers": headers})
}

fn unbind_route(i: &Value) -> Value {
    if !truthy(get(i, "confirm")) {
        let mut e = Map::new();
        e.insert("needs_confirm".into(), json!(true));
        return err_extra(
            400,
            json!("解绑需要二次确认：确认后带 confirm=true 再请求"),
            e,
        );
    }
    let ids_valid = i.get("ids_valid").map(truthy).unwrap_or(true);
    if !ids_valid {
        return invalid_cf();
    }
    if !truthy(get(i, "expected_fqdn")) || !truthy(get(i, "expected_content")) {
        return err(
            400,
            json!("解绑须带 expected_fqdn 与 expected_content 回查核对"),
        );
    }
    let kind = get(i, "error_kind").as_str().unwrap_or("");
    let text = get(i, "error_text");
    if kind == "resolve_value" {
        return err(400, text.clone());
    }
    if kind == "resolve_oci" {
        return oci(text);
    }
    if kind == "safe_value" {
        return err(
            404,
            json!("要解绑的 A 记录不存在或已变化（可能已解绑），未删除"),
        );
    }
    if kind == "cf" {
        return cf(kind, text);
    }
    let target = get(i, "target");
    let fqdn = if target.is_object() {
        target.get("name").cloned().unwrap_or(Value::Null)
    } else {
        Value::Null
    };
    json!({"status": 200, "body": {"ok": true, "zone_id": get(i, "zone_id"),
           "record_id": get(i, "record_id"), "fqdn": fqdn, "deleted": true}})
}

fn parse_ipv4(v: &Value) -> Option<String> {
    let s = v.as_str()?.trim();
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 {
        return None;
    }
    let mut out = Vec::new();
    for p in parts {
        if p.is_empty()
            || !p.chars().all(|c| c.is_ascii_digit())
            || (p.len() > 1 && p.starts_with('0'))
        {
            return None;
        }
        let n: u32 = p.parse().ok()?;
        if n > 255 {
            return None;
        }
        out.push(n.to_string());
    }
    Some(out.join("."))
}

fn sync_route(i: &Value) -> Value {
    let instance_id = get(i, "instance_id");
    if !valid_instance_id(instance_id) {
        return err(400, json!("instance_id 格式不对"));
    }
    let old = match parse_ipv4(get(i, "old_ip")) {
        Some(v) => v,
        None => return err(400, json!("old_ip 不是合法 IPv4 地址")),
    };
    let kind = get(i, "error_kind").as_str().unwrap_or("");
    let text = get(i, "error_text");
    if kind == "resolve_value" {
        return err(400, text.clone());
    }
    if kind == "resolve_oci" {
        return oci(text);
    }
    let public_ip = get(i, "public_ip");
    if !truthy(public_ip) {
        return err(400, json!("该实例没有公网 IP，无法同步域名"));
    }
    if public_ip.as_str() == Some(old.as_str()) {
        return err(400, json!("old_ip 与当前公网 IP 相同，无需同步"));
    }
    let dns_sync = get(i, "dns_sync");
    let failed: Vec<Value> = if dns_sync.is_object() {
        dns_sync
            .get("failed")
            .and_then(|v| v.as_array().cloned())
            .unwrap_or_default()
    } else if dns_sync.is_array() {
        dns_sync.as_array().cloned().unwrap_or_default()
    } else {
        Vec::new()
    };
    if !failed.is_empty() {
        let detail = failed
            .iter()
            .map(|f| {
                let name = f.get("name").cloned().unwrap_or(Value::Null);
                let error = f.get("error").cloned().unwrap_or(Value::Null);
                format!("{}：{}", py_str(&name), py_str(&error))
            })
            .collect::<Vec<_>>()
            .join("；");
        let mut e = Map::new();
        e.insert("dns_sync".into(), dns_sync.clone());
        let mut r = err_extra(502, json!(format!("绑定域名同步仍失败：{}", detail)), e);
        r.as_object_mut()
            .unwrap()
            .insert("clear_cache".into(), json!(true));
        return r;
    }
    json!({"status": 200, "clear_cache": true,
           "body": {"ok": true, "instance_id": instance_id, "ip": public_ip,
                    "dns_sync": dns_sync}})
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "valid_instance_id" => json!(valid_instance_id(get(i, "instance_id"))),
        "get_client_decision" => get_client_decision(i),
        "bind_route" => bind_route(i),
        "conflict_response" => conflict(
            get(i, "fqdn"),
            get(i, "record"),
            get(i, "zone_name"),
        ),
        "bindings_route" => bindings_route(i),
        "unbind_route" => unbind_route(i),
        "sync_route" => sync_route(i),
        "bind_import_fallback" => json!({
            "configured_client": if truthy(get(i, "configured_import_ok")) {
                json!("<configured_client>") } else { Value::Null },
            "get_client": if truthy(get(i, "clouds_import_ok")) {
                json!("<get_client>") } else { Value::Null },
            "cloudflare_error_kind": if truthy(get(i, "clouds_import_ok")) {
                json!("<kind>") } else { json!("api") },
        }),
        "bind_body_defaults" => json!({
            "bind": {"zone_id": null, "subdomain": null, "overwrite": false,
                     "required": ["zone_id", "subdomain"]},
            "sync": {"old_ip": null, "required": ["old_ip"]},
            "unbind": {"confirm": false, "expected_fqdn": null,
                       "expected_content": null, "profile": null,
                       "region": null},
        }),
        "bind_constants" => json!({
            "instance_id_pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$",
            "routes": [
                {"method": "POST",
                 "path": "/api/instances/{instance_id}/bind-domain"},
                {"method": "GET", "path": "/api/domains/bindings"},
                {"method": "DELETE",
                 "path": "/api/domains/bindings/{zone_id}/{record_id}"},
                {"method": "POST",
                 "path": "/api/instances/{instance_id}/sync-domain-dns"},
            ],
            "list_state": "all",
            "list_refresh": false,
        }),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (ok, body, code) = match serde_json::from_str::<Value>(&raw) {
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
    fn instance_id_pattern() {
        assert!(valid_instance_id(&json!("inst-1")));
        assert!(!valid_instance_id(&json!("-bad")));
        assert!(!valid_instance_id(&Value::Null));
        assert!(valid_instance_id(&json!("a".repeat(256))));
        assert!(!valid_instance_id(&json!("a".repeat(257))));
    }
    #[test]
    fn bind_conflict_and_success() {
        let base = json!({"instance_id": "inst-1", "zone_valid": true,
            "public_ip": "192.0.2.10", "sub_ok": true, "sub": "www",
            "zone": {"name": "example.com"}, "action": "created"});
        let r = dispatch("bind_route", &base).unwrap();
        assert_eq!(r["body"]["fqdn"], json!("www.example.com"));
        let mut c = base.clone();
        c["action"] = json!("exists_conflict");
        c["record"] = json!({"content": "192.0.2.99"});
        let r = dispatch("bind_route", &c).unwrap();
        assert_eq!(r["status"], json!(409));
        assert_eq!(r["body"]["exists"], json!(true));
    }
    #[test]
    fn bindings_cf_error_keeps_instances() {
        let r = dispatch(
            "bindings_route",
            &json!({"payload": {"profile": "DEFAULT", "region": "r"},
                    "instances": ["inst-1"], "error_kind": "config"}),
        )
        .unwrap();
        assert_eq!(r["body"]["cf_status"], json!("not_configured"));
        assert_eq!(r["body"]["bindings"][0]["domains"], json!([]));
        assert_eq!(r["headers"]["Cache-Control"], json!("no-store"));
    }
    #[test]
    fn sync_ipv4_strict() {
        assert_eq!(parse_ipv4(&json!("192.0.2.1")).unwrap(), "192.0.2.1");
        assert!(parse_ipv4(&json!("192.168.001.1")).is_none());
        let r = dispatch(
            "sync_route",
            &json!({"instance_id": "inst-1", "old_ip": "192.0.2.10",
                    "public_ip": "192.0.2.10"}),
        )
        .unwrap();
        assert_eq!(r["status"], json!(400));
    }
}
