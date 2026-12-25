//! Batch75 pure-logic core: web/routes/email (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
//! Password is presence-only, never a value.
use serde_json::{json, Map, Value};
use std::io::Read;

const PROTECTED: &str = "受保护的高级管理员账号不能在 M_Bot 里增删凭据；请在 OCI 控制台操作。";
const SMTP_FAIL: &str = "测试邮件发送失败，请检查发件人是否已验证、SMTP 凭据是否正确";
const SETUP_404: &str = "向导任务不存在（可能已重启面板）";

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
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> String { s(v).trim().to_string() }
fn or_val(a: &Value, b: Value) -> Value {
    if truthy(a) { a.clone() } else { b }
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status":status,"body":{"ok":false,"error":msg}})
}
fn err_s(status: i64, msg: &str) -> Value { err(status, json!(msg)) }
fn ok(status: i64, body: Map<String, Value>) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in body { b.insert(k, v); }
    json!({"status":status,"body":Value::Object(b)})
}
fn body_of(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}
fn profile(inp: &Value) -> Value {
    or_val(get(inp, "profile"), or_val(get(inp, "default"), Value::Null))
}
fn stage_err(inp: &Value, stages: &[&str]) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    if !stages.contains(&stage) { return None; }
    let text = or_val(get(inp, "error_text"), json!(""));
    if stage == "oci" || stage.ends_with("_oci") {
        Some(err_s(502, &format!("<oci_error:{}>", s(&text))))
    } else if stage == "smtp" || stage == "os" {
        Some(err_s(502, SMTP_FAIL))
    } else {
        Some(err(400, text))
    }
}
const RESOLVE_LIST: &[&str] = &["resolve_value", "resolve_oci", "list_value",
    "list_oci", "value", "oci"];
const RESOLVE_CREATE: &[&str] = &["resolve_value", "resolve_oci",
    "create_value", "create_oci", "value", "oci"];
fn merge_ok(value: &Value, extra: Map<String, Value>) -> Value {
    let mut body = Map::new();
    match value {
        Value::Object(o) => { for (k, v) in o { body.insert(k.clone(), v.clone()); } }
        Value::Null => {}
        other => { body.insert("result".into(), other.clone()); }
    }
    for (k, v) in extra { body.insert(k, v); }
    ok(200, body)
}
fn send_call(inp: &Value, body: &Map<String, Value>) -> Value {
    let b = Value::Object(body.clone());
    json!(["effective_region", {"smtp_host": get(inp, "host")},
        {"send": {"username": get(&b, "username"),
                  "password_present": truthy(get(&b, "password_present")),
                  "sender": get(&b, "sender"),
                  "recipient": get(&b, "recipient"),
                  "subject": or_val(get(&b, "subject"), Value::Null),
                  "body": or_val(get(&b, "body"), Value::Null)}}])
}
fn public_task(task: &Value) -> Value {
    let mut m = obj(task);
    m.remove("smtp_password");
    Value::Object(m)
}
fn valid_domain(domain: &str) -> bool {
    if domain.is_empty() || domain.chars().count() > 253
        || domain.contains(' ') || !domain.contains('.') {
        return false;
    }
    domain.split('.').all(|label| {
        !label.is_empty() && !label.starts_with('-') && !label.ends_with('-')
            && label.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "list_senders_route" => {
            if let Some(e) = stage_err(inp, RESOLVE_LIST) { return Some(e); }
            ok(200, body_of(vec![("profile", profile(inp)),
                ("senders", json!(arr(get(inp, "senders")))),
                ("call", json!(["resolve", "list_senders"]))]))
        }
        "create_sender_route" => {
            if let Some(e) = stage_err(inp, RESOLVE_CREATE) { return Some(e); }
            let body = obj(get(inp, "body"));
            ok(201, body_of(vec![
                ("sender", Value::Object(obj(get(inp, "sender")))),
                ("call", json!(["resolve", {"create_sender": {
                    "email": body.get("email").cloned().unwrap_or(Value::Null),
                    "region": get(inp, "region")}}]))]))
        }
        "list_email_users_route" => {
            if let Some(e) = stage_err(inp, RESOLVE_LIST) { return Some(e); }
            let users = if get(inp, "visible").is_array() {
                arr(get(inp, "visible"))
            } else { arr(get(inp, "users")) };
            let hidden = get(inp, "hidden");
            let mut hidden_n: i64 = match hidden {
                Value::Array(a) => a.len() as i64,
                Value::Number(n) => n.as_f64().unwrap_or(0.0) as i64,
                _ => 0,
            };
            if s(get(inp, "role")) != "super_admin" { hidden_n = 0; }
            let caller = or_val(get(inp, "caller"), profile(inp));
            ok(200, body_of(vec![("profile", profile(inp)),
                ("users", json!(users)),
                ("hidden_protected_count", json!(hidden_n)),
                ("call", json!(["resolve", "list_users",
                                {"filter": {"caller": caller}}]))]))
        }
        "create_smtp_route" => {
            if truthy(get(inp, "protected")) {
                return Some(err_s(400, PROTECTED));
            }
            let body = obj(get(inp, "body"));
            let b = Value::Object(body.clone());
            let caller = or_val(get(inp, "caller"), profile(inp));
            let auth = json!({"authorize": {"caller": caller,
                "action": "action_create_smtp_credential",
                "user": get(&b, "user"), "profile": profile(inp)}});
            if s(get(inp, "error_stage")) == "authorize"
                || truthy(get(inp, "authorize_error")) {
                let text = or_val(get(inp, "error_text"),
                                  or_val(get(inp, "authorize_error"), json!("")));
                return Some(err(400, text));
            }
            if let Some(e) = stage_err(inp, RESOLVE_CREATE) { return Some(e); }
            let mut cred = obj(get(inp, "credential"));
            cred.remove("smtp_password");
            cred.remove("password");
            let present = truthy(get(inp, "credential_present"))
                || truthy(get(inp, "credential"));
            ok(201, body_of(vec![("credential", Value::Object(cred)),
                ("credential_present", json!(present)),
                ("call", json!([auth, "resolve",
                    {"create_smtp_credential": {"user": get(&b, "user"),
                        "description": or_val(get(&b, "description"),
                                              json!("mbot"))}}]))]))
        }
        "list_email_domains_route" => {
            if let Some(e) = stage_err(inp, RESOLVE_LIST) { return Some(e); }
            ok(200, body_of(vec![("profile", profile(inp)),
                ("domains", json!(arr(get(inp, "domains")))),
                ("call", json!(["resolve", "list_domains"]))]))
        }
        "create_email_domain_route" => {
            if let Some(e) = stage_err(inp, RESOLVE_CREATE) { return Some(e); }
            let body = obj(get(inp, "body"));
            let b = Value::Object(body);
            let name = strip(get(&b, "name"));
            let desc = or_val(get(&b, "description"), Value::Null);
            let domain = if get(inp, "domain").is_object() {
                get(inp, "domain").clone()
            } else {
                json!({"name": name, "description": desc})
            };
            ok(201, body_of(vec![("domain", domain),
                ("call", json!(["resolve", {"create_domain":
                    {"name": name, "description": desc}}]))]))
        }
        "get_email_domain_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "get_value", "get_oci", "value", "oci"]) { return Some(e); }
            ok(200, body_of(vec![
                ("domain", Value::Object(obj(get(inp, "domain")))),
                ("call", json!(["resolve", {"get_domain": get(inp, "id")}]))]))
        }
        "delete_email_domain_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "delete_value", "delete_oci", "value", "oci"]) {
                return Some(e);
            }
            ok(200, body_of(vec![("domain_id", get(inp, "id").clone()),
                ("deleted", json!(true)),
                ("call", json!(["resolve",
                                {"delete_domain": get(inp, "id")}]))]))
        }
        "get_dkim_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "get_value", "get_oci", "value", "oci"]) { return Some(e); }
            merge_ok(get(inp, "status"), body_of(vec![("call",
                json!(["resolve", {"get_dkim": get(inp, "id")}]))]))
        }
        "repair_dkim_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "repair_value", "repair_oci", "value", "oci"]) {
                return Some(e);
            }
            merge_ok(get(inp, "result"), body_of(vec![("call",
                json!(["resolve", {"repair_dkim": get(inp, "id")}]))]))
        }
        "email_dns_records_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "get_value", "get_oci", "ensure_value", "ensure_oci",
                "records_value", "records_oci", "value", "oci"]) {
                return Some(e);
            }
            let domain = get(inp, "domain").clone();
            let name = if domain.is_object() {
                get(&domain, "name").clone()
            } else { domain.clone() };
            ok(200, body_of(vec![("domain", domain),
                ("dkim", get(inp, "dkim").clone()),
                ("created", json!(truthy(get(inp, "created")))),
                ("records", json!(arr(get(inp, "records")))),
                ("call", json!(["resolve", {"get_domain": get(inp, "id")},
                    {"ensure_dkim": get(inp, "id")},
                    {"dns_records": name}]))]))
        }
        "email_test_send_route" => {
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "effective_value", "effective_oci", "host_value", "host_oci",
                "send_value", "value", "oci", "smtp", "os"]) {
                return Some(e);
            }
            let body = obj(get(inp, "body"));
            merge_ok(get(inp, "result"),
                     body_of(vec![("call", send_call(inp, &body))]))
        }
        "cf_configured" => json!({"configured": !truthy(get(inp, "error")),
                                  "call": ["get_cf_client"]}),
        "find_cf_zone" => {
            let domain = strip(get(inp, "domain")).to_lowercase();
            let mut best: Option<Value> = None;
            let mut best_name = String::new();
            for zone in arr(get(inp, "zones")) {
                if !zone.is_object() { continue; }
                let name = strip(get(&zone, "name")).to_lowercase();
                if name.is_empty() || domain.is_empty() { continue; }
                if (domain == name || domain.ends_with(&format!(".{}", name)))
                    && name.len() > best_name.len() {
                    best = Some(zone);
                    best_name = name;
                }
            }
            json!({"zone_id": best.as_ref().map(|z| get(z, "id").clone())
                       .unwrap_or(Value::Null),
                   "matched_name": if best_name.is_empty() { Value::Null }
                       else { json!(best_name) }})
        }
        "apply_cf_dns" => {
            let zone_id = get(inp, "zone_id").clone();
            if !truthy(&zone_id) {
                return Some(json!({"ok": false,
                    "error": format!("Cloudflare 里没有管辖 {} 的 Zone",
                                     s(get(inp, "domain"))),
                    "applied": [], "failed": [], "zone_id": null,
                    "call": []}));
            }
            let results = obj(get(inp, "results"));
            let (mut applied, mut failed, mut call) = (vec![], vec![], vec![]);
            for (i, rec) in arr(get(inp, "records")).iter().enumerate() {
                if !rec.is_object() || !truthy(get(rec, "required")) {
                    continue;
                }
                call.push(json!({"create_dns_record": {"zone_id": zone_id,
                    "type": get(rec, "type"), "name": get(rec, "name"),
                    "content": get(rec, "content"), "proxied": false,
                    "ttl": 1}}));
                let mut res = results.get(&i.to_string()).cloned()
                    .unwrap_or(Value::Null);
                if res.is_null() {
                    if let Some(n) = get(rec, "name").as_str() {
                        res = results.get(n).cloned().unwrap_or(Value::Null);
                    }
                }
                let (is_ok, created) = match &res {
                    Value::Object(o) => (
                        truthy(o.get("ok").unwrap_or(&json!(true))),
                        o.get("created").cloned().unwrap_or(Value::Null)),
                    Value::Bool(b) => (*b, Value::Null),
                    _ => (true, Value::Null),
                };
                if is_ok {
                    applied.push(json!({"record": rec, "created": created}));
                } else {
                    failed.push(json!({"record": rec,
                        "error": "创建失败（可能已存在同名记录）"}));
                }
            }
            json!({"ok": true, "applied": applied, "failed": failed,
                   "zone_id": zone_id, "call": call})
        }
        "public_setup_task" => json!({"task": public_task(get(inp, "task"))}),
        "setup_start_route" => {
            let body = obj(get(inp, "body"));
            let b = Value::Object(body);
            let domain = strip(get(&b, "domain"));
            let valid = if get(inp, "valid").is_null() {
                valid_domain(&domain)
            } else { truthy(get(inp, "valid")) };
            if !valid {
                return Some(err_s(400,
                    &format!("域名格式不正确：'{}'", domain)));
            }
            if let Some(e) = stage_err(inp, RESOLVE_CREATE) { return Some(e); }
            let created = get(inp, "created").clone();
            let mut domain_id = if created.is_object() {
                get(&created, "id").clone()
            } else { created };
            if domain_id.is_null() {
                domain_id = get(&b, "domain_id").clone();
            }
            let task_id = or_val(get(inp, "task_id"), json!("setup-task"));
            let task = json!({"id": task_id, "domain": domain,
                "domain_id": domain_id, "profile": profile(inp),
                "region": get(inp, "region"), "step": "dkim_records",
                "detail": or_val(get(inp, "detail"), json!("")),
                "dkim": null, "records": [],
                "cf_configured": truthy(get(inp, "cf_configured")),
                "dns_applied": null, "verified": null, "test": null});
            ok(201, body_of(vec![("task", public_task(&task)),
                ("call", json!(["resolve", {"create_domain": {"name": domain}},
                                {"store_task": task_id}]))]))
        }
        "setup_get_route" => {
            if !get(inp, "task").is_object() {
                return Some(err_s(404, SETUP_404));
            }
            ok(200, body_of(vec![("task", public_task(get(inp, "task")))]))
        }
        "setup_continue_route" => {
            if !get(inp, "task").is_object() {
                return Some(err_s(404, SETUP_404));
            }
            let mut task = obj(get(inp, "task"));
            let step = s(task.get("step").unwrap_or(&Value::Null)).to_string();
            if step == "done" {
                return Some(ok(200, body_of(vec![
                    ("task", public_task(&Value::Object(task))),
                    ("message", json!("向导已完成"))])));
            }
            let body = obj(get(inp, "body"));
            let b = Value::Object(body.clone());
            let resolve = json!({"resolve": {
                "profile": task.get("profile").cloned().unwrap_or(Value::Null),
                "region": task.get("region").cloned().unwrap_or(Value::Null)}});
            let stage = s(get(inp, "error_stage")).to_string();
            let text = s(get(inp, "error_text")).to_string();
            if step == "dkim_records"
                && (stage == "ensure_value" || stage == "value")
                && text.contains("还在创建中") {
                let did = task.get("domain_id").cloned().unwrap_or(Value::Null);
                return Some(ok(200, body_of(vec![
                    ("task", public_task(&Value::Object(task))),
                    ("message", json!(text)),
                    ("call", json!([resolve, {"ensure_dkim": did}]))])));
            }
            if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                "ensure_value", "ensure_oci", "records_value", "records_oci",
                "apply_value", "apply_oci", "status_value", "status_oci",
                "effective_value", "effective_oci", "host_value", "host_oci",
                "send_value", "value", "oci", "smtp", "os"]) {
                return Some(e);
            }
            let did = task.get("domain_id").cloned().unwrap_or(Value::Null);
            let tdomain = task.get("domain").cloned().unwrap_or(Value::Null);
            match step.as_str() {
                "dkim_records" => {
                    let records = arr(get(inp, "records"));
                    task.insert("dkim".into(), get(inp, "dkim").clone());
                    task.insert("dkim_created".into(),
                                json!(truthy(get(inp, "created"))));
                    task.insert("records".into(), json!(records));
                    let cf = truthy(get(inp, "cf_configured"));
                    task.insert("cf_configured".into(), json!(cf));
                    task.insert("step".into(), json!("dns"));
                    ok(200, body_of(vec![
                        ("task", public_task(&Value::Object(task))),
                        ("records", json!(records)),
                        ("cf_configured", json!(cf)),
                        ("call", json!([resolve, {"ensure_dkim": did},
                                        {"dns_records": tdomain}]))]))
                }
                "dns" => {
                    let records = match task.get("records") {
                        Some(Value::Array(a)) => a.clone(),
                        _ => arr(get(inp, "records")),
                    };
                    let mode_raw = strip(get(&b, "mode"));
                    let mode = if mode_raw.is_empty() {
                        "manual".to_string()
                    } else { mode_raw.to_lowercase() };
                    if mode == "auto" {
                        let cf = if get(inp, "cf_configured").is_null() {
                            task.get("cf_configured").cloned()
                                .unwrap_or(Value::Null)
                        } else { get(inp, "cf_configured").clone() };
                        if !truthy(&cf) {
                            return Some(ok(200, body_of(vec![
                                ("task", public_task(&Value::Object(task))),
                                ("records", json!(records)),
                                ("cf_configured", json!(false)),
                                ("message", json!(
                                    "Cloudflare 未配置，请按记录清单手工配置 DNS")),
                                ("call", json!([resolve]))])));
                        }
                        let applied = get(inp, "applied").clone();
                        task.insert("dns_applied".into(), applied.clone());
                        task.insert("step".into(), json!("verify"));
                        ok(200, body_of(vec![
                            ("task", public_task(&Value::Object(task))),
                            ("applied", applied),
                            ("call", json!([resolve, {"apply_dns": {
                                "domain": tdomain, "records": records}}]))]))
                    } else {
                        task.insert("step".into(), json!("verify"));
                        ok(200, body_of(vec![
                            ("task", public_task(&Value::Object(task))),
                            ("records", json!(records)),
                            ("message", json!(
                                "请按记录清单手工配置 DNS，配好后继续验证")),
                            ("call", json!([resolve]))]))
                    }
                }
                "verify" => {
                    let status = get(inp, "status").clone();
                    let d_raw = or_val(get(&status, "domain_state"),
                        or_val(get(&status, "domain"),
                               get(&status, "state").clone()));
                    let k_raw = or_val(get(&status, "dkim_state"),
                        or_val(get(&status, "dkim"),
                               get(&status, "dkim_status").clone()));
                    let d_state = strip(&d_raw).to_uppercase();
                    let k_state = strip(&k_raw).to_uppercase();
                    let verified = d_state == "ACTIVE" && k_state == "ACTIVE";
                    let st = json!({"domain": d_state, "dkim": k_state,
                                    "verified": verified});
                    task.insert("verified".into(), json!(verified));
                    task.insert("status".into(), st.clone());
                    if verified {
                        task.insert("step".into(), json!("test_send"));
                    }
                    ok(200, body_of(vec![
                        ("task", public_task(&Value::Object(task))),
                        ("verified", json!(verified)), ("status", st),
                        ("call", json!([resolve, {"domain_status": did},
                                        {"dkim_status": did}]))]))
                }
                "test_send" => {
                    let result = get(inp, "result").clone();
                    task.insert("test".into(), result.clone());
                    task.insert("step".into(), json!("done"));
                    let mut call = vec![resolve];
                    if let Value::Array(a) = send_call(inp, &body) {
                        call.extend(a);
                    }
                    ok(200, body_of(vec![
                        ("task", public_task(&Value::Object(task))),
                        ("result", result), ("call", json!(call))]))
                }
                _ => err_s(400, &format!("未知的向导步骤：{}", step)),
            }
        }
        "email_body_defaults" => json!({
            "sender": {"email": {"required": true}},
            "smtp": {"user": {"required": true}, "description": "mbot"},
            "domain": {"name": {"required": true}, "description": ""},
            "test": {"sender": {"required": true},
                     "recipient": {"required": true},
                     "username": {"required": true},
                     "password_present": {"required": true},
                     "subject": "", "body": ""},
            "setup_start": {"domain": {"required": true}},
            "setup_continue": {"mode": "manual", "sender": "",
                               "recipient": "", "username": "",
                               "password_present": false, "subject": "",
                               "body": ""}}),
        "email_constants" => json!({"version": "3.42",
            "steps": ["dkim_records", "dns", "verify", "test_send", "done"],
            "routes": [
                {"method":"GET","path":"/api/email/senders"},
                {"method":"POST","path":"/api/email/senders"},
                {"method":"GET","path":"/api/email/users"},
                {"method":"POST","path":"/api/email/smtp-credentials"},
                {"method":"GET","path":"/api/email/domains"},
                {"method":"POST","path":"/api/email/domains"},
                {"method":"GET","path":"/api/email/domains/{id}"},
                {"method":"DELETE","path":"/api/email/domains/{id}"},
                {"method":"GET","path":"/api/email/domains/{id}/dkim"},
                {"method":"POST","path":"/api/email/domains/{id}/dkim/repair"},
                {"method":"GET","path":"/api/email/domains/{id}/dns-records"},
                {"method":"POST","path":"/api/email/test-send"},
                {"method":"POST","path":"/api/email/setup"},
                {"method":"GET","path":"/api/email/setup/{id}"},
                {"method":"POST","path":"/api/email/setup/{id}/continue"}]}),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,
                          "error":{"code":code,"message":msg}}));
    std::process::exit(1);
}

fn main() {
    let mut text = String::new();
    if std::io::stdin().read_to_string(&mut text).is_err() {
        fail("bad_json", "read failed");
    }
    if text.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if get(&req, "schema_version") != &json!(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!(
            "{}", json!({"schema_version":1,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_zone() {
        let r = dispatch("find_cf_zone", &json!({"domain":"mail.sub.example.com",
            "zones":[{"id":"z1","name":"example.com"},
                     {"id":"z2","name":"sub.example.com"}]})).unwrap();
        assert_eq!(r["zone_id"], json!("z2"));
        let r = dispatch("find_cf_zone", &json!({"domain":"badexample.com",
            "zones":[{"id":"z1","name":"example.com"}]})).unwrap();
        assert_eq!(r["zone_id"], Value::Null);
    }
    #[test]
    fn t_smtp_protected() {
        let r = dispatch("create_smtp_route",
            &json!({"body":{"user":"root"},"protected":true})).unwrap();
        assert_eq!(r["status"], json!(400));
        let r = dispatch("create_smtp_route",
            &json!({"body":{"user":"api_user"},
                    "credential":{"id":"c1","smtp_password":"FAKE"}})).unwrap();
        assert_eq!(r["status"], json!(201));
        assert!(r["body"]["credential"].get("smtp_password").is_none());
    }
    #[test]
    fn t_setup_flow() {
        let task = json!({"id":"t1","domain":"example.com","domain_id":"dom1",
                          "profile":"DEFAULT","step":"verify"});
        let r = dispatch("setup_continue_route", &json!({"task":task,
            "status":{"domain_state":"ACTIVE","dkim_state":"ACTIVE"}})).unwrap();
        assert_eq!(r["body"]["task"]["step"], json!("test_send"));
        let r = dispatch("setup_continue_route",
            &json!({"task":null})).unwrap();
        assert_eq!(r["status"], json!(404));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("email_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 15);
        assert_eq!(r["steps"].as_array().unwrap().len(), 5);
    }
}
