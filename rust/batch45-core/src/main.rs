//! batch45 pure logic core — web/deps (VERSION 3.42), shadow pool.
//! stdin JSON {schema_version:1, op, input} -> stdout {ok, result|error}.
//! No network/file/env/time access; time and state arrive as inputs.
use serde_json::{json, Map, Value};
use std::io::Read;

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|o| o.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}
/// Python == approximation: bool/number numeric equality, deep for
/// arrays/objects.
fn py_eq(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y).all(|(p, q)| py_eq(p, q))
        }
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len()
                && x.iter().all(|(k, v)| y.get(k).map(|w| py_eq(v, w)).unwrap_or(false))
        }
        _ => match (num(a), num(b)) {
            (Some(x), Some(y)) => x == y,
            _ => a == b,
        },
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".to_string(),
        Value::Bool(b) => if *b { "True" } else { "False" }.to_string(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}

fn role_label(role: &Value) -> Value {
    match role.as_str() {
        Some("super_admin") => json!("超级管理员"),
        Some("iam_admin") => json!("IAM 低权限管理员"),
        Some("readonly") => json!("只读用户"),
        Some("bot_api") => json!("Bot API 用户"),
        _ => role.clone(),
    }
}

fn info_label(info: &Value) -> Value {
    let label = field(info, "label");
    if truthy(&label) {
        label
    } else {
        role_label(&field(info, "role"))
    }
}

fn oci_status_of(name: &Value) -> Option<i64> {
    match name.as_str()? {
        "NotFoundError" => Some(404),
        "AuthError" => Some(502),
        "RateLimitError" => Some(429),
        "QuotaExceededError" => Some(409),
        "OutOfCapacityError" => Some(503),
        "OCIError" => Some(502),
        _ => None,
    }
}

fn oci_error_row(name: &Value) -> Option<(i64, &'static str, &'static str)> {
    match name.as_str()? {
        "NotFoundError" => Some((404, "not_found", "请求的资源不存在")),
        "AuthError" => Some((502, "oci_auth_error", "OCI 认证失败（面板配置问题）")),
        "RateLimitError" => Some((429, "oci_rate_limited", "OCI 请求限流，请稍后重试")),
        "QuotaExceededError" => Some((409, "quota_exceeded", "配额不足")),
        "OutOfCapacityError" => {
            Some((503, "out_of_capacity", "该区域暂无容量，请稍后重试"))
        }
        "OCIError" => Some((502, "oci_error", "OCI 调用失败")),
        _ => None,
    }
}

fn error_response(status: &Value, extra: &Value, sanitized: &Value) -> Value {
    let mut content = Map::new();
    content.insert("ok".into(), json!(false));
    content.insert("error".into(), sanitized.clone());
    if let Some(obj) = extra.as_object() {
        for (k, v) in obj {
            content.insert(k.clone(), v.clone());
        }
    }
    let status = if truthy(status) { status.clone() } else { json!(400) };
    json!({"status": status, "content": Value::Object(content)})
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    let result = match op {
        "current_user_decision" => {
            let username = f("username");
            if !truthy(&username) {
                json!([false, 401, "未登录，请先登录"])
            } else {
                json!([true, username])
            }
        }
        "recent_auth_decision" => {
            let username = f("username");
            if !truthy(&username) {
                json!([false, 401, "未登录，请先登录"])
            } else if !truthy(&f("fresh")) {
                json!([false, 403, {
                    "code": "reauth_required",
                    "detail": "敏感操作需要重新认证：请重新输入登录密码确认身份"
                }])
            } else {
                json!([true, username])
            }
        }
        "actor_role_info" => {
            if truthy(&f("failed")) {
                json!({"role": "readonly", "label": "只读用户",
                       "low_privilege": true, "known": false})
            } else {
                let role = f("role");
                json!({"role": role.clone(), "label": role_label(&role),
                       "low_privilege": role.as_str() != Some("super_admin"),
                       "known": truthy(&f("actor"))})
            }
        }
        "require_privileged" => {
            let info = f("info");
            let role = field(&info, "role");
            if matches!(role.as_str(), Some("readonly") | Some("bot_api")) {
                json!([false, 403, format!(
                    "当前 Oracle 账号权限不足（角色：{}）：该操作需要管理员权限的 Oracle 账号，请切换账号或请管理员授权",
                    py_str(&info_label(&info)))])
            } else {
                json!([true, info])
            }
        }
        "require_admin" => {
            let info = f("info");
            if field(&info, "role").as_str() != Some("super_admin") {
                json!([false, 403, format!(
                    "当前 Oracle 账号权限不足（角色：{}）：该敏感操作只有超级管理员账号可以执行，请切换账号或请管理员授权",
                    py_str(&info_label(&info)))])
            } else {
                json!([true, info])
            }
        }
        "regions_cache_hit" => {
            let hit = truthy(&f("regions"))
                && match (num(&f("at")), num(&f("now"))) {
                    (Some(at), Some(now)) => now - at < 3600.0,
                    _ => false,
                };
            json!(hit)
        }
        "region_codes" => {
            let codes: Vec<Value> = match f("data").as_array() {
                Some(items) => items
                    .iter()
                    .map(|item| field(item, "region-name"))
                    .filter(|name| truthy(name))
                    .collect(),
                None => Vec::new(),
            };
            Value::Array(codes)
        }
        "region_counts" => {
            let mut counts = Map::new();
            if let Some(obj) = f("regions").as_object() {
                for (profile, codes) in obj {
                    let n = codes.as_array().map(|a| a.len()).unwrap_or(0);
                    counts.insert(profile.clone(), json!(n));
                }
            }
            Value::Object(counts)
        }
        "effective_region" => {
            let region = f("region");
            if truthy(&region) { region } else { f("home") }
        }
        "validate_region" => {
            let region = f("region");
            let subs = f("subs");
            let member = match &subs {
                Value::Array(items) => items.iter().any(|s| py_eq(s, &region)),
                Value::Object(obj) => region
                    .as_str()
                    .map(|r| obj.contains_key(r))
                    .unwrap_or(false),
                _ => true, // non-container subs: no rejection (see SPEC)
            };
            if truthy(&region) && truthy(&subs) && !member {
                json!([false, format!("账号 {} 未订阅该区域：{}",
                                       py_str(&f("name")), py_str(&region))])
            } else {
                json!([true, "ok"])
            }
        }
        "client_key" => {
            let region = f("region");
            let region = if truthy(&region) { region } else { f("home") };
            json!([f("name"), region])
        }
        "client_cache_clear" => {
            let profile = f("profile");
            if profile.is_null() {
                json!([])
            } else {
                let kept: Vec<Value> = match f("cache").as_array() {
                    Some(entries) => entries
                        .iter()
                        .filter(|entry| {
                            let key = field(entry, "key");
                            match key.as_array() {
                                Some(parts) if !parts.is_empty() => {
                                    !py_eq(&parts[0], &profile)
                                }
                                _ => true,
                            }
                        })
                        .cloned()
                        .collect(),
                    None => Vec::new(),
                };
                Value::Array(kept)
            }
        }
        "oci_status" => {
            let chain = f("chain");
            let names: Vec<Value> = match chain.as_array() {
                Some(items) if !items.is_empty() => items.clone(),
                _ => vec![f("kind")],
            };
            let status = names
                .iter()
                .find_map(oci_status_of)
                .unwrap_or(502);
            json!(status)
        }
        "error_response" => {
            error_response(&f("status"), &f("extra"), &f("sanitized"))
        }
        "sanitized_error_response" => {
            let fallback = f("fallback");
            let text = if fallback.is_null() {
                json!("操作失败")
            } else {
                fallback
            };
            error_response(&f("status"), &json!({"code": "operation_failed"}),
                           &text)
        }
        "oci_error_response" => {
            let mut row = oci_error_row(&f("kind"));
            if row.is_none() {
                if let Some(items) = f("chain").as_array() {
                    row = items.iter().find_map(oci_error_row);
                }
            }
            let (status, code, message) =
                row.unwrap_or((502, "oci_error", "OCI 调用失败"));
            json!({"status": status,
                   "content": {"ok": false, "error": message, "code": code}})
        }
        "deps_constants" => json!({"region_ttl": 3600, "reauth_max_age": 600}),
        _ => return None,
    };
    Some(result)
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (code, out) = match serde_json::from_str::<Value>(&raw) {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if field(&v, "schema_version") != json!(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = field(&v, "op");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match op.as_str().and_then(|o| dispatch(o, &input)) {
                        Some(r) => (0, json!({"ok": true, "result": r})),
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
    fn auth_decisions() {
        assert_eq!(dispatch("current_user_decision", &json!({"username": ""})).unwrap(),
                   json!([false, 401, "未登录，请先登录"]));
        assert_eq!(dispatch("current_user_decision", &json!({"username": "prof-a"})).unwrap(),
                   json!([true, "prof-a"]));
        let reauth = dispatch("recent_auth_decision",
                              &json!({"username": "prof-a", "fresh": false})).unwrap();
        assert_eq!(reauth[1], json!(403));
        assert_eq!(reauth[2]["code"], json!("reauth_required"));
        assert_eq!(dispatch("recent_auth_decision",
                            &json!({"username": "prof-a", "fresh": true})).unwrap(),
                   json!([true, "prof-a"]));
    }

    #[test]
    fn role_guards() {
        let failed = dispatch("actor_role_info",
                              &json!({"role": "super_admin", "actor": "x",
                                      "failed": true})).unwrap();
        assert_eq!(failed["role"], json!("readonly"));  // fail-closed
        assert_eq!(failed["known"], json!(false));
        let info = dispatch("actor_role_info",
                            &json!({"role": "iam_admin", "actor": "x",
                                    "failed": false})).unwrap();
        assert_eq!(info["label"], json!("IAM 低权限管理员"));
        assert_eq!(info["low_privilege"], json!(true));
        // iam_admin passes privileged, fails admin.
        assert_eq!(dispatch("require_privileged", &json!({"info": info.clone()}))
                       .unwrap()[0], json!(true));
        assert_eq!(dispatch("require_admin", &json!({"info": info})).unwrap()[0],
                   json!(false));
        let readonly = json!({"role": "readonly", "label": "只读用户"});
        assert_eq!(dispatch("require_privileged", &json!({"info": readonly}))
                       .unwrap()[0], json!(false));
    }

    #[test]
    fn regions() {
        assert_eq!(dispatch("regions_cache_hit",
                            &json!({"regions": {"prof-a": ["r1"]}, "at": 1000,
                                    "now": 4599})).unwrap(), json!(true));
        assert_eq!(dispatch("regions_cache_hit",
                            &json!({"regions": {"prof-a": ["r1"]}, "at": 1000,
                                    "now": 4600})).unwrap(), json!(false));
        let codes = dispatch("region_codes", &json!({"data": [
            {"region-name": "ap-singapore-1"}, {"region-name": ""},
            {"other": 1}, "junk", {"region-name": "us-chicago-1"}]})).unwrap();
        assert_eq!(codes, json!(["ap-singapore-1", "us-chicago-1"]));
        assert_eq!(dispatch("validate_region",
                            &json!({"name": "prof-a", "region": "eu-frankfurt-1",
                                    "subs": ["ap-singapore-1"]})).unwrap(),
                   json!([false, "账号 prof-a 未订阅该区域：eu-frankfurt-1"]));
        assert_eq!(dispatch("effective_region",
                            &json!({"region": "", "home": "ap-singapore-1"}))
                       .unwrap(), json!("ap-singapore-1"));
    }

    #[test]
    fn errors_and_cache() {
        // Chain order decides: subclass chain as given.
        assert_eq!(dispatch("oci_status",
                            &json!({"kind": "AuthError",
                                    "chain": ["NotFoundError", "OCIError"]}))
                       .unwrap(), json!(404));
        assert_eq!(dispatch("oci_status",
                            &json!({"kind": "RateLimitError", "chain": []}))
                       .unwrap(), json!(429));
        // Exact kind wins over chain in oci_error_response.
        let resp = dispatch("oci_error_response",
                            &json!({"kind": "QuotaExceededError",
                                    "chain": ["OCIError"]})).unwrap();
        assert_eq!(resp["status"], json!(409));
        assert_eq!(resp["content"]["code"], json!("quota_exceeded"));
        let resp = dispatch("sanitized_error_response",
                            &json!({"status": null, "fallback": null})).unwrap();
        assert_eq!(resp["status"], json!(400));
        assert_eq!(resp["content"]["error"], json!("操作失败"));
        let cache = json!([{"key": ["prof-a", "r1"]}, {"key": ["prof-b", "r1"]}]);
        assert_eq!(dispatch("client_cache_clear",
                            &json!({"cache": cache.clone(), "profile": "prof-a"}))
                       .unwrap().as_array().unwrap().len(), 1);
        assert_eq!(dispatch("client_cache_clear",
                            &json!({"cache": cache, "profile": null})).unwrap(),
                   json!([]));
        assert_eq!(dispatch("client_key",
                            &json!({"name": "prof-a", "region": null,
                                    "home": "ap-singapore-1"})).unwrap(),
                   json!(["prof-a", "ap-singapore-1"]));
    }
}
