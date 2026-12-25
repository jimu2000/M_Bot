//! Batch65 pure-logic core: web/routes/mailbox (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Password presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const NOT_READY: &str = "收信邮箱核心模块未就绪，请稍后再试。";
const NOT_READY_FUNCS: [&str; 13] = ["get_config", "set_config",
    "test_connection", "create_address", "list_addresses", "delete_address",
    "list_mails", "get_mail", "delete_mail", "list_domains", "qr_code",
    "clean_domain", "clean_address"];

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
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn stage_error(inp: &Value, stages: &[&str]) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    if stages.contains(&stage) {
        let status = if stage.ends_with("_notfound") { 404 } else { 400 };
        return Some(err(status, get(inp, "error_text").clone()));
    }
    None
}
fn with_call(mut out: Value, call: Value) -> Value {
    if let Some(o) = out.as_object_mut() { o.insert("call".into(), call); }
    out
}

fn op_import_fallback(inp: &Value) -> Value {
    if !truthy(get(inp, "error")) {
        return json!({"import_ok": true,
            "exceptions": {"InboxError": "<InboxError>",
                           "MailNotFound": "<MailNotFound>"},
            "not_ready_message": null, "public": null,
            "inbox_configured": null, "not_ready_functions": [],
            "exempt_functions": ["load", "public", "configured"]});
    }
    json!({"import_ok": false,
        "exceptions": {"InboxError": "<exception:InboxError>",
                       "MailNotFound": "<subclass:InboxError>"},
        "not_ready_message": NOT_READY,
        "public": {"worker_url": "", "domains": [], "notify": false,
                   "password_set": false, "configured": false},
        "inbox_configured": false,
        "not_ready_functions": NOT_READY_FUNCS,
        "exempt_functions": ["load", "public", "configured"]})
}

fn public_payload(config: &Value) -> Value {
    let mut out = Map::new();
    for (k, v) in obj(config) {
        if k != "admin_password" && k != "password" {
            out.insert(k, v);
        }
    }
    out.insert("ok".into(), json!(true));
    Value::Object(out)
}

fn split_domains(text: &str, parts: &mut Vec<String>) {
    let mut cur = String::new();
    for c in text.chars() {
        if c.is_whitespace() || matches!(c, ',' | ';' | '，' | '；') {
            parts.push(std::mem::take(&mut cur));
        } else {
            cur.push(c);
        }
    }
    parts.push(cur);
}
fn parse_domains(value: &Value) -> Value {
    if value.is_null() { return Value::Null; }
    let mut parts: Vec<String> = Vec::new();
    match value {
        Value::String(t) => split_domains(t, &mut parts),
        Value::Array(items) => {
            for item in items {
                // Python str(item or "") approximation
                let text = if !truthy(item) { String::new() }
                    else if let Some(t) = item.as_str() { t.to_string() }
                    else if let Some(b) = item.as_bool() {
                        if b { "True".into() } else { "False".into() }
                    } else { item.to_string() };
                split_domains(&text, &mut parts);
            }
        }
        _ => return json!([]),
    }
    let mut out: Vec<Value> = Vec::new();
    for part in parts {
        let cleaned = part.trim().trim_matches('.').to_lowercase();
        if !cleaned.is_empty() && !out.contains(&json!(cleaned)) {
            out.push(json!(cleaned));
        }
    }
    Value::Array(out)
}

fn coerce_id(raw: &Value) -> Value {
    let text: String = match raw {
        Value::Null => String::new(),
        Value::String(t) => t.trim().to_string(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    };
    let text = text.trim();
    if !text.is_empty() && text.chars().all(|c| c.is_ascii_digit()) {
        if let Ok(n) = text.parse::<i64>() {
            return json!(n);
        }
    }
    json!(text)
}

fn valid_domain(d: &str) -> bool {
    if d.is_empty() || d.chars().count() > 253 { return false; }
    let labels: Vec<&str> = d.split('.').collect();
    if labels.len() < 2 { return false; }
    let tld = labels[labels.len() - 1];
    if tld.len() < 2 || tld.len() > 63
        || !tld.chars().all(|c| c.is_ascii_lowercase()) {
        return false;
    }
    labels[..labels.len() - 1].iter().all(|label| {
        let n = label.len();
        (1..=63).contains(&n)
            && label.chars().all(|c| c.is_ascii_lowercase()
                || c.is_ascii_digit() || c == '-')
            && !label.starts_with('-') && !label.ends_with('-')
    })
}
fn clean_domain(domain: &Value) -> Result<Value, &'static str> {
    let cleaned = strip(domain).to_lowercase();
    let cleaned = cleaned.trim_matches('.');
    if cleaned.is_empty() { return Ok(Value::Null); }
    if !valid_domain(cleaned) { return Err("域名格式不正确。"); }
    Ok(json!(cleaned))
}
fn clean_address(address: &Value) -> Result<Value, &'static str> {
    let cleaned = strip(address);
    if cleaned.is_empty() { return Ok(Value::Null); }
    let parts: Vec<&str> = cleaned.split('@').collect();
    let ok = parts.len() == 2
        && (1..=64).contains(&parts[0].chars().count())
        && (1..=253).contains(&parts[1].chars().count())
        && !cleaned.chars().any(|c| c.is_whitespace());
    if !ok { return Err("邮箱地址格式不正确。"); }
    Ok(json!(cleaned))
}
fn clean_result(r: Result<Value, &'static str>) -> Value {
    match r {
        Ok(v) => json!([true, v]),
        Err(m) => json!([false, m]),
    }
}

fn page_payload(inp: &Value) -> Value {
    let page = obj(get(inp, "page"));
    let pick = |k: &str| -> Value {
        match page.get(k) {
            Some(v) if !v.is_null() => v.clone(),
            _ => get(inp, k).clone(),
        }
    };
    let results = page.get("results").cloned().unwrap_or(Value::Null);
    json!({"ok": true, "configured": true,
        "results": if truthy(&results) { results } else { json!([]) },
        "total": page.get("total").cloned().unwrap_or(Value::Null),
        "has_more": page.get("has_more").map(truthy).unwrap_or(false),
        "limit": pick("limit"), "offset": pick("offset")})
}
fn unconfigured_page(inp: &Value) -> Value {
    json!({"status": 200, "body": {"ok": true, "configured": false,
        "results": [], "total": 0, "has_more": false,
        "limit": get(inp, "limit"), "offset": get(inp, "offset")}})
}

fn op_get_config(inp: &Value) -> Value {
    if let Some(e) = stage_error(inp, &["inbox"]) { return e; }
    json!({"status": 200, "body": public_payload(get(inp, "config"))})
}

fn op_set_config(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let mut kwargs = Map::new();
    let mut call = Map::new();
    if let Some(worker) = body.get("worker_url") {
        if !worker.is_null() {
            let cleaned = strip(worker).trim_end_matches('/');
            if !cleaned.is_empty() {
                if !cleaned.starts_with("http://")
                    && !cleaned.starts_with("https://") {
                    return err(400, json!(
                        "Worker 地址格式不正确：请以 http:// 或 https:// 开头。"));
                }
                call.insert("blocked_check".into(),
                            json!({"fail_closed": true}));
                if truthy(get(inp, "blocked")) {
                    return err(400, json!(format!("Worker 地址被拒绝：{}",
                        match get(inp, "reason") {
                            Value::String(t) => t.clone(),
                            Value::Null => "None".into(),
                            v => v.to_string(),
                        })));
                }
            }
            kwargs.insert("worker_url".into(), json!(cleaned));
        }
    }
    if body.get("password_present").map(truthy).unwrap_or(false) {
        kwargs.insert("password_present".into(), json!(true));
    }
    if let Some(domains) = body.get("domains") {
        if !domains.is_null() {
            kwargs.insert("domains".into(), parse_domains(domains));
        }
    }
    if let Some(notify) = body.get("notify") {
        if !notify.is_null() {
            kwargs.insert("notify".into(), json!(truthy(notify)));
        }
    }
    if kwargs.is_empty() {
        return err(400, json!("没有要保存的修改。"));
    }
    call.insert("update_config".into(), Value::Object(kwargs));
    let call = Value::Object(call);
    if let Some(e) = stage_error(inp, &["update_inbox", "update_value",
                                        "public_inbox", "public_value"]) {
        return with_call(e, call);
    }
    with_call(json!({"status": 200,
                     "body": public_payload(get(inp, "config"))}), call)
}

fn op_test(inp: &Value) -> Value {
    if let Some(e) = stage_error(inp, &["inbox"]) { return e; }
    let result = get(inp, "result");
    if let Some(r) = result.as_object() {
        if !r.get("ok").map(truthy).unwrap_or(false) {
            let msg = r.get("error").cloned().unwrap_or(Value::Null);
            return err(400, if truthy(&msg) { msg } else {
                json!("连接测试失败，请检查 Worker 地址与管理员密码。")
            });
        }
    }
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    for (k, v) in obj(result) { body.insert(k, v); }
    body.insert("ok".into(), json!(true));
    json!({"status": 200, "body": Value::Object(body)})
}

fn op_create_address(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let name = strip(body.get("name").unwrap_or(&Value::Null));
    let domain = strip(body.get("domain").unwrap_or(&Value::Null));
    let call = json!({"create_address": {
        "name": if name.is_empty() { Value::Null } else { json!(name) },
        "domain": if domain.is_empty() { Value::Null }
                  else { json!(domain) }}});
    if let Some(e) = stage_error(inp, &["inbox"]) {
        return with_call(e, call);
    }
    let mut out = Map::new();
    out.insert("ok".into(), json!(true));
    for (k, v) in obj(get(inp, "result")) { out.insert(k, v); }
    out.insert("ok".into(), json!(true));
    with_call(json!({"status": 201, "body": Value::Object(out)}), call)
}

fn op_list_addresses(inp: &Value) -> Value {
    let domain = match clean_domain(get(inp, "domain")) {
        Ok(v) => v,
        Err(m) => return err(400, json!(m)),
    };
    if !truthy(get(inp, "configured")) { return unconfigured_page(inp); }
    let query = strip(get(inp, "query"));
    let call = json!({"list_addresses": {"limit": get(inp, "limit"),
        "offset": get(inp, "offset"), "domain": domain,
        "query": if query.is_empty() { Value::Null } else { json!(query) }}});
    if let Some(e) = stage_error(inp, &["page_inbox"]) {
        return with_call(e, call);
    }
    with_call(json!({"status": 200, "body": page_payload(inp)}), call)
}

fn delete_route(inp: &Value, key: &str) -> Value {
    let mut call = Map::new();
    call.insert(key.into(), coerce_id(get(inp, "id")));
    let call = Value::Object(call);
    if let Some(e) = stage_error(inp, &["inbox"]) {
        return with_call(e, call);
    }
    with_call(json!({"status": 200, "body": {"ok": true}}), call)
}

fn op_list_mails(inp: &Value) -> Value {
    let address = match clean_address(get(inp, "address")) {
        Ok(v) => v,
        Err(m) => return err(400, json!(m)),
    };
    let domain = match clean_domain(get(inp, "domain")) {
        Ok(v) => v,
        Err(m) => return err(400, json!(m)),
    };
    if !truthy(get(inp, "configured")) { return unconfigured_page(inp); }
    let call = json!({"list_mails": {"limit": get(inp, "limit"),
        "offset": get(inp, "offset"), "address": address, "domain": domain,
        "full": truthy(get(inp, "full"))}});
    if let Some(e) = stage_error(inp, &["page_inbox"]) {
        return with_call(e, call);
    }
    with_call(json!({"status": 200, "body": page_payload(inp)}), call)
}

fn op_get_mail(inp: &Value) -> Value {
    let address = match clean_address(get(inp, "address")) {
        Ok(v) => v,
        Err(m) => return err(400, json!(m)),
    };
    if !truthy(get(inp, "configured")) {
        return err(400, json!("收信邮箱还没配置。"));
    }
    let call = json!({"get_mail": {"id": coerce_id(get(inp, "id")),
                                   "address": address}});
    if let Some(e) = stage_error(inp, &["get_value", "get_notfound",
                                        "get_inbox"]) {
        return with_call(e, call);
    }
    with_call(json!({"status": 200, "body": {"ok": true,
        "configured": true, "mail": get(inp, "mail")}}), call)
}

fn op_list_domains(inp: &Value) -> Value {
    if let Some(e) = stage_error(inp, &["outer_inbox"]) { return e; }
    let configured: Vec<Value> = get(inp, "configured_domains")
        .as_array().cloned().unwrap_or_default();
    if !truthy(get(inp, "configured")) {
        return json!({"status": 200, "body": {"ok": true,
            "configured": false, "results": configured}});
    }
    let worker: Vec<Value> =
        if s(get(inp, "error_stage")) == "worker_inbox" {
            Vec::new()
        } else {
            get(inp, "worker_domains").as_array().cloned()
                .unwrap_or_default()
        };
    let mut merged: Vec<Value> = Vec::new();
    for item in configured.into_iter().chain(worker) {
        if !merged.contains(&item) { merged.push(item); }
    }
    json!({"status": 200, "body": {"ok": true, "configured": true,
                                   "results": merged}})
}

fn op_qr(inp: &Value) -> Value {
    if let Some(e) = stage_error(inp, &["inbox"]) { return e; }
    json!({"status": 200,
        "headers": {"Content-Type": "image/png",
                    "Cache-Control": "private, no-store"},
        "body": {"ok": true, "text": get(inp, "text"),
                 "png": if truthy(get(inp, "png")) {
                     json!("<png_bytes>") } else { Value::Null }}})
}

fn op_defaults() -> Value {
    json!({"config": {"worker_url": null, "password": null,
                      "domains": null, "notify": null},
        "address": {"name": null, "domain": null},
        "query": {"limit": 50, "limit_min": 1, "limit_max": 200,
                  "offset": 0, "offset_min": 0, "query_max_length": 128},
        "qr": {"text_min_length": 1, "text_max_length": 512},
        "required": {"config": [], "address": []}})
}

fn op_constants() -> Value {
    json!({"routes": [
            {"method": "GET", "path": "/api/mailbox/config"},
            {"method": "POST", "path": "/api/mailbox/config"},
            {"method": "POST", "path": "/api/mailbox/test"},
            {"method": "GET", "path": "/api/mailbox/addresses"},
            {"method": "POST", "path": "/api/mailbox/addresses"},
            {"method": "DELETE",
             "path": "/api/mailbox/addresses/{address_id}"},
            {"method": "GET", "path": "/api/mailbox/mails"},
            {"method": "GET", "path": "/api/mailbox/mails/{mail_id}"},
            {"method": "DELETE", "path": "/api/mailbox/mails/{mail_id}"},
            {"method": "GET", "path": "/api/mailbox/domains"},
            {"method": "GET", "path": "/api/mailbox/qr"}],
        "query_limit_default": 50, "query_limit_min": 1,
        "query_limit_max": 200, "query_offset_default": 0,
        "query_max_length": 128, "qr_text_min_length": 1,
        "qr_text_max_length": 512, "unconfigured_degrade": true,
        "not_ready_message": NOT_READY})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "mailbox_import_fallback" => op_import_fallback(inp),
        "public_payload" => public_payload(get(inp, "config")),
        "parse_domains" => parse_domains(get(inp, "value")),
        "coerce_id" => coerce_id(get(inp, "raw")),
        "clean_domain" => clean_result(clean_domain(get(inp, "domain"))),
        "clean_address" => clean_result(clean_address(get(inp, "address"))),
        "page_payload" => page_payload(inp),
        "get_config_route" => op_get_config(inp),
        "set_config_route" => op_set_config(inp),
        "test_route" => op_test(inp),
        "create_address_route" => op_create_address(inp),
        "list_addresses_route" => op_list_addresses(inp),
        "delete_address_route" => delete_route(inp, "delete_address"),
        "list_mails_route" => op_list_mails(inp),
        "get_mail_route" => op_get_mail(inp),
        "delete_mail_route" => delete_route(inp, "delete_mail"),
        "list_domains_route" => op_list_domains(inp),
        "qr_route" => op_qr(inp),
        "mailbox_body_defaults" => op_defaults(),
        "mailbox_constants" => op_constants(),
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
    fn clean() {
        assert_eq!(clean_domain(&json!(".Example.COM.")),
                   Ok(json!("example.com")));
        assert!(clean_domain(&json!("bad")).is_err());
        assert_eq!(clean_address(&json!("a@example.com")),
                   Ok(json!("a@example.com")));
    }
    #[test]
    fn parse() {
        assert_eq!(parse_domains(&json!("a.com, B.com；a.com")),
                   json!(["a.com", "b.com"]));
        assert_eq!(parse_domains(&Value::Null), Value::Null);
    }
    #[test]
    fn public_strips_password() {
        let out = public_payload(&json!({"password": "x", "a": 1}));
        assert_eq!(out, json!({"a": 1, "ok": true}));
    }
    #[test]
    fn defaults() {
        assert_eq!(op_defaults()["query"]["limit"], json!(50));
    }
}
