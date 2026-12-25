//! Batch66 pure-logic core: web/routes/dns (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
//! Credential presence flags only, never values.
use serde_json::{json, Map, Value};
use std::io::Read;

const CF_CONFIG_FUNCS: [&str; 6] = ["get_configured_client",
    "resolve_credentials", "save_credentials", "clear_credentials",
    "validate_credentials", "mask_email"];
const EXTRACT_FUNCS: [&str; 3] = ["extract_credentials",
    "get_instance_public_ip", "ssh_host_present"];
const MODULE_NOT_READY: &str = "凭据管理模块未就绪";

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
fn err(status: i64, msg: &str) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn ok(body: Value) -> Value { json!({"status": 200, "body": body}) }
fn with_call(mut out: Value, call: Value) -> Value {
    if let Some(o) = out.as_object_mut() { o.insert("call".into(), call); }
    out
}
fn flag_default_true(inp: &Value, k: &str) -> bool {
    // Missing key -> true; explicit null -> false (Python .get(k, True)).
    match inp.get(k) { None => true, Some(v) => truthy(v) }
}
fn flag_null_true(inp: &Value, k: &str) -> bool {
    // Import flags: explicit null also counts as available.
    match inp.get(k) { None => true,
        Some(v) => v.is_null() || truthy(v) }
}

fn op_import_fallbacks(inp: &Value) -> Value {
    let cf_ok = flag_null_true(inp, "cloudflare_ok");
    let cfg_ok = flag_null_true(inp, "cf_config_ok");
    let ex_ok = flag_null_true(inp, "extract_ok");
    let mut cf_config = Map::new();
    for name in CF_CONFIG_FUNCS {
        cf_config.insert(name.into(), if cfg_ok {
            json!(format!("<{name}>"))
        } else { Value::Null });
    }
    let mut extract = Map::new();
    for name in EXTRACT_FUNCS {
        extract.insert(name.into(), if ex_ok {
            json!(format!("<{name}>"))
        } else { Value::Null });
    }
    json!({
        "instance": if flag_null_true(inp, "instance_ok") {
            json!("<instance>") } else { Value::Null },
        "network": if flag_null_true(inp, "network_ok") {
            json!("<network>") } else { Value::Null },
        "cloudflare": {
            "client": if cf_ok { json!("<client>") } else { Value::Null },
            "error": if cf_ok { "<CloudflareError>" }
                     else { "<exception:kind=api>" },
        },
        "cf_config": cf_config,
        "extract": extract,
    })
}

fn valid_cf_id_value(v: &Value) -> bool {
    match v.as_str() {
        Some(t) => t.len() == 32
            && t.bytes().all(|b| b.is_ascii_digit()
                             || (b'a'..=b'f').contains(&b)),
        None => false,
    }
}

fn invalid_id() -> Value { err(400, "无效的 Zone 或记录 ID") }

fn op_get_cf_client(inp: &Value) -> Value {
    if truthy(get(inp, "configured_present")) {
        return json!({"client": "configured", "error": null,
                      "kind": null});
    }
    if !truthy(get(inp, "client_present")) {
        return json!({"client": null,
                      "error": "Cloudflare 客户端未就绪",
                      "kind": "config"});
    }
    json!({"client": "client", "error": null, "kind": null})
}

fn cf_error(kind: &Value) -> Value {
    let (status, msg) = match kind.as_str() {
        Some("config") | Some("auth") =>
            (502, "Cloudflare 未配置或认证失败"),
        Some("not_found") => (404, "DNS 记录或 Zone 不存在"),
        Some("rate_limit") =>
            (429, "Cloudflare 请求过于频繁，请稍后再试"),
        _ => (502, "Cloudflare 调用失败"),
    };
    json!({"status": status,
           "body": {"ok": false, "error": msg, "kind": kind}})
}

fn op_bound_by_ip(inp: &Value) -> Value {
    let available = flag_default_true(inp, "available");
    if !available || truthy(get(inp, "error")) {
        return json!({"bound": {}, "warning": true});
    }
    let mut bound = Map::new();
    if let Some(items) = get(inp, "instances").as_array() {
        for inst in items {
            if !inst.is_object() { continue; }
            let mut ip = get(inst, "ip");
            if !truthy(ip) { ip = get(inst, "public_ip"); }
            if !truthy(ip) { ip = get(inst, "public-ip"); }
            let mut name = get(inst, "name");
            if !truthy(name) { name = get(inst, "display-name"); }
            if let (Some(ip), Some(name)) = (ip.as_str(), name.as_str()) {
                if !ip.is_empty() && !name.is_empty()
                        && !bound.contains_key(ip) {
                    bound.insert(ip.into(), json!(name));
                }
            }
        }
    }
    json!({"bound": bound, "warning": false})
}

fn op_get_credentials(inp: &Value) -> Value {
    if !flag_default_true(inp, "resolve_present") {
        return ok(json!({"ok": true, "configured": false,
                         "source": null, "auth": null, "email": null}));
    }
    let source = get(inp, "source");
    let auth = if truthy(source) {
        if truthy(get(inp, "token_present")) { json!("token") }
        else { json!("api_key") }
    } else { Value::Null };
    let email = if truthy(get(inp, "email")) {
        get(inp, "masked").clone()
    } else { Value::Null };
    ok(json!({"ok": true, "configured": !source.is_null(),
              "source": source, "auth": auth, "email": email}))
}

fn body_flag(body: &Map<String, Value>, inp: &Value, name: &str) -> bool {
    if let Some(v) = body.get(name) { truthy(v) }
    else { truthy(get(inp, name)) }
}

fn op_save_credentials(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    if !flag_default_true(inp, "validate_present") {
        return err(502, MODULE_NOT_READY);
    }
    let mode = body.get("mode").cloned().unwrap_or(Value::Null);
    let email = body.get("email").map(|v| strip(v)).unwrap_or("");
    let validate = if mode.as_str() == Some("token") {
        if !body_flag(&body, inp, "token_present")
                || body_flag(&body, inp, "token_has_space") {
            return err(400, "Token 不能为空也不能带空格");
        }
        json!({"token_present": true, "key_present": false, "email": ""})
    } else {
        if !body_flag(&body, inp, "key_present")
                || body_flag(&body, inp, "key_has_space") {
            return err(400, "Key 不能为空也不能带空格");
        }
        if !truthy(get(inp, "email_valid")) {
            return err(400, "邮箱格式不对");
        }
        json!({"token_present": false, "key_present": true,
               "email": email})
    };
    if !truthy(get(inp, "ok")) {
        return with_call(
            err(502, "凭据校验没通过（无效或权限不足），没有保存"),
            json!({"validate": validate}));
    }
    let call = json!({"validate": validate.clone(), "save": {
        "mode": mode,
        "token_present": validate["token_present"],
        "key_present": validate["key_present"],
        "email": validate["email"]}});
    with_call(ok(json!({"ok": true, "zones": get(inp, "zones"),
                        "source": "file"})), call)
}

fn op_delete_credentials(inp: &Value) -> Value {
    if !flag_default_true(inp, "resolve_present")
            || !flag_default_true(inp, "clear_present") {
        return err(502, MODULE_NOT_READY);
    }
    let source = get(inp, "source");
    if source.as_str() != Some("file") {
        let suffix = if source.as_str() == Some("oci_config") {
            "（当前用的是 OCI 配置文件 ~/oci_config 里的凭据）"
        } else {
            "（当前用的是环境变量里的凭据）"
        };
        return err(400, &format!("没有已保存的凭据文件{suffix}"));
    }
    with_call(ok(json!({"ok": true})), json!({"clear": true}))
}

fn op_extract_credentials(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    if !flag_default_true(inp, "extract_present")
            || !flag_default_true(inp, "validate_present") {
        return err(502, MODULE_NOT_READY);
    }
    if !flag_default_true(inp, "ip_present")
            || !flag_default_true(inp, "host_present") {
        return err(502, "提取功能未就绪");
    }
    let stage = s(get(inp, "error_stage"));
    if matches!(stage, "client" | "ip" | "client_error" | "ip_error") {
        let mut out = err(502, "查不到该实例的公网 IP，请稍后再试");
        out.as_object_mut().unwrap().insert("log".into(), json!(true));
        return out;
    }
    if !truthy(get(inp, "public_ip")) {
        return err(400, "该实例没有公网 IP");
    }
    let host_result = if inp.get("host_present_result").is_some() {
        get(inp, "host_present_result")
    } else {
        get(inp, "host_result")
    };
    if host_result.is_null() {
        return err(502, "未配置守护 SSH 密钥，面板连不上该服务器");
    }
    if truthy(get(inp, "extract_error")) {
        let mut out = err(502, "提取凭据失败，请稍后再试");
        out.as_object_mut().unwrap()
            .insert("warning".into(), json!(true));
        return out;
    }
    let email = strip(get(inp, "email"));
    let validate = json!({"token_present": false,
        "key_present": truthy(get(inp, "key_present")),
        "email": email});
    let mut call = json!({
        "extract": {
            "instance_id": body.get("instance_id")
                .cloned().unwrap_or(Value::Null),
            "profile": body.get("profile")
                .cloned().unwrap_or(Value::Null),
            "region": body.get("region")
                .cloned().unwrap_or(Value::Null)},
        "validate": validate});
    if !truthy(get(inp, "ok")) {
        return with_call(
            err(502, "提取到的凭据校验没通过（可能已失效），没有保存"),
            call);
    }
    call.as_object_mut().unwrap().insert("save".into(), json!({
        "mode": "key", "token_present": false,
        "key_present": truthy(get(inp, "key_present")),
        "email": email}));
    with_call(ok(json!({"ok": true, "zones": get(inp, "zones"),
                        "source": "file",
                        "email_masked": get(inp, "masked")})), call)
}

fn op_list_zones(inp: &Value) -> Value {
    let kind = get(inp, "kind");
    if truthy(kind) {
        return cf_error(kind);
    }
    ok(json!({"ok": true, "zones": get(inp, "zones")}))
}

fn record_error(inp: &Value) -> Option<Value> {
    match s(get(inp, "error_stage")) {
        "value" => Some(invalid_id()),
        "cf" => Some(cf_error(get(inp, "kind"))),
        _ => None,
    }
}

fn op_list_records(inp: &Value) -> Value {
    let zone = get(inp, "zone_id");
    if !valid_cf_id_value(zone) {
        return invalid_id();
    }
    if let Some(e) = record_error(inp) {
        return e;
    }
    let bound = obj(get(inp, "bound"));
    let records = get(inp, "records");
    let mut out: Vec<Value> = Vec::new();
    if truthy(records) {
        if let Some(items) = records.as_array() {
            for rec in items {
                if !rec.is_object() {
                    out.push(rec.clone());
                    continue;
                }
                let mut item = obj(rec);
                let mut name = Value::Null;
                let rtype = get(rec, "type");
                if let Some(t) = rtype.as_str() {
                    if t.to_uppercase() == "A" {
                        if let Some(content) =
                                get(rec, "content").as_str() {
                            if let Some(v) = bound.get(content.trim()) {
                                name = v.clone();
                            }
                        }
                    }
                }
                item.insert("bound_instance".into(), name);
                out.push(Value::Object(item));
            }
        }
    }
    let call = json!({"list_records": {"zone_id": zone,
        "type": get(inp, "type"), "name": get(inp, "name")}});
    with_call(ok(json!({"ok": true, "zone_id": zone,
                        "records": out})), call)
}

fn record_body(body: &Map<String, Value>) -> Map<String, Value> {
    let mut out = Map::new();
    for k in ["type", "name", "content"] {
        out.insert(k.into(),
                   body.get(k).cloned().unwrap_or(Value::Null));
    }
    out.insert("proxied".into(),
               json!(body.get("proxied").map(truthy).unwrap_or(false)));
    out.insert("ttl".into(),
               body.get("ttl").cloned().unwrap_or(json!(1)));
    out
}

fn op_create_record(inp: &Value) -> Value {
    let zone = get(inp, "zone_id");
    if !valid_cf_id_value(zone) {
        return invalid_id();
    }
    if let Some(e) = record_error(inp) {
        return e;
    }
    let mut call_body = Map::new();
    call_body.insert("zone_id".into(), zone.clone());
    call_body.extend(record_body(&obj(get(inp, "body"))));
    with_call(ok(json!({"ok": true, "zone_id": zone,
                        "record": get(inp, "record")})),
              json!({"create_record": call_body}))
}

fn op_update_record(inp: &Value) -> Value {
    let zone = get(inp, "zone_id");
    let rid = get(inp, "record_id");
    if !valid_cf_id_value(zone) || !valid_cf_id_value(rid) {
        return invalid_id();
    }
    if let Some(e) = record_error(inp) {
        return e;
    }
    let mut call_body = Map::new();
    call_body.insert("zone_id".into(), zone.clone());
    call_body.insert("record_id".into(), rid.clone());
    call_body.extend(record_body(&obj(get(inp, "body"))));
    with_call(ok(json!({"ok": true, "zone_id": zone,
                        "record": get(inp, "record")})),
              json!({"update_record": call_body}))
}

fn op_delete_record(inp: &Value) -> Value {
    let zone = get(inp, "zone_id");
    let rid = get(inp, "record_id");
    if !valid_cf_id_value(zone) || !valid_cf_id_value(rid) {
        return invalid_id();
    }
    if let Some(e) = record_error(inp) {
        return e;
    }
    with_call(ok(json!({"ok": true, "zone_id": zone,
                        "record_id": rid, "deleted": true})),
              json!({"delete_record": {"zone_id": zone,
                                       "record_id": rid}}))
}

fn op_set_proxied(inp: &Value) -> Value {
    let zone = get(inp, "zone_id");
    let rid = get(inp, "record_id");
    if !valid_cf_id_value(zone) || !valid_cf_id_value(rid) {
        return invalid_id();
    }
    if let Some(e) = record_error(inp) {
        return e;
    }
    with_call(ok(json!({"ok": true, "zone_id": zone,
                        "record": get(inp, "record")})),
              json!({"set_proxied": {"zone_id": zone,
                  "record_id": rid,
                  "proxied": truthy(get(inp, "proxied"))}}))
}

fn op_defaults() -> Value {
    json!({
        "record": {"type": null, "name": null, "content": null,
                   "proxied": false, "ttl": 1,
                   "required": ["type", "name", "content"],
                   "types": ["A", "AAAA", "CNAME", "TXT", "MX"]},
        "proxied": {"proxied": null, "required": ["proxied"]},
        "credentials": {"mode": null, "token_present": false,
                        "key_present": false, "email": null,
                        "required": ["mode"],
                        "modes": ["token", "key"]},
        "extract": {"instance_id": null, "profile": null,
                    "region": null, "required": ["instance_id"]},
    })
}

fn op_constants() -> Value {
    json!({
        "cf_id_pattern": "^[0-9a-f]{32}$",
        "record_types": ["A", "AAAA", "CNAME", "TXT", "MX"],
        "credential_modes": ["token", "key"],
        "cf_errors": {
            "config": {"status": 502,
                       "message": "Cloudflare 未配置或认证失败"},
            "auth": {"status": 502,
                     "message": "Cloudflare 未配置或认证失败"},
            "not_found": {"status": 404,
                          "message": "DNS 记录或 Zone 不存在"},
            "rate_limit": {"status": 429,
                "message": "Cloudflare 请求过于频繁，请稍后再试"},
            "default": {"status": 502,
                        "message": "Cloudflare 调用失败"},
        },
        "routes": [
            {"method": "GET", "path": "/api/dns/credentials"},
            {"method": "POST", "path": "/api/dns/credentials"},
            {"method": "DELETE", "path": "/api/dns/credentials"},
            {"method": "POST",
             "path": "/api/dns/credentials/extract"},
            {"method": "GET", "path": "/api/dns/zones"},
            {"method": "GET",
             "path": "/api/dns/zones/{zone_id}/records"},
            {"method": "POST",
             "path": "/api/dns/zones/{zone_id}/records"},
            {"method": "PUT",
             "path": "/api/dns/zones/{zone_id}/records/{record_id}"},
            {"method": "DELETE",
             "path": "/api/dns/zones/{zone_id}/records/{record_id}"},
            {"method": "POST",
             "path": "/api/dns/zones/{zone_id}/records/{record_id}/proxied"},
        ],
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "dns_import_fallbacks" => op_import_fallbacks(inp),
        "valid_cf_id" => json!(valid_cf_id_value(get(inp, "value"))),
        "invalid_cf_id" => invalid_id(),
        "get_cf_client" => op_get_cf_client(inp),
        "cf_error_response" => cf_error(get(inp, "kind")),
        "bound_by_ip" => op_bound_by_ip(inp),
        "get_credentials_route" => op_get_credentials(inp),
        "save_credentials_route" => op_save_credentials(inp),
        "delete_credentials_route" => op_delete_credentials(inp),
        "extract_credentials_route" => op_extract_credentials(inp),
        "list_zones_route" => op_list_zones(inp),
        "list_records_route" => op_list_records(inp),
        "create_record_route" => op_create_record(inp),
        "update_record_route" => op_update_record(inp),
        "delete_record_route" => op_delete_record(inp),
        "set_proxied_route" => op_set_proxied(inp),
        "dns_body_defaults" => op_defaults(),
        "dns_constants" => op_constants(),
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
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {
                    "code": "bad_schema_version",
                    "message": "schema_version must be 1"}}))
            } else {
                let op = s(v.get("op").unwrap_or(&Value::Null)).to_string();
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
    fn cf_id() {
        assert!(valid_cf_id_value(&json!("a".repeat(32))));
        assert!(!valid_cf_id_value(&json!("A".repeat(32))));
        assert!(!valid_cf_id_value(&json!("a".repeat(31))));
        assert!(!valid_cf_id_value(&Value::Null));
    }
    #[test]
    fn cf_errors() {
        assert_eq!(cf_error(&json!("not_found"))["status"], json!(404));
        assert_eq!(cf_error(&json!("rate_limit"))["status"], json!(429));
        assert_eq!(cf_error(&json!("api"))["status"], json!(502));
    }
    #[test]
    fn bound_first_wins() {
        let out = op_bound_by_ip(&json!({"available": true,
            "instances": [{"ip": "192.0.2.1", "name": "a"},
                          {"ip": "192.0.2.1", "name": "b"}]}));
        assert_eq!(out["bound"]["192.0.2.1"], json!("a"));
    }
    #[test]
    fn defaults() {
        assert_eq!(op_defaults()["record"]["ttl"], json!(1));
        assert_eq!(op_constants()["record_types"][0], json!("A"));
    }
}
