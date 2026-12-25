use serde_json::{json, Map, Value};
use std::cmp::Ordering;
use std::io::Read;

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
fn get<'a>(i: &'a Value, k: &str) -> &'a Value {
    i.get(k).unwrap_or(&Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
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
                    format!("{:.1}", f)
                } else {
                    format!("{}", f)
                }
            }
        }
        other => other.to_string(),
    }
}
fn s_of(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}

/// urllib.parse.urlparse(...).netloc approximation: authority after
/// "scheme://" or leading "//", up to the first '/', '?' or '#'.
/// Anything else (schemeless host/path) has an empty netloc.
fn url_netloc(url: &str) -> String {
    let rest = if let Some(r) = url.strip_prefix("//") {
        r
    } else if let Some(idx) = url.find("://") {
        // scheme must be [a-zA-Z][a-zA-Z0-9+.-]* for urlparse to split it
        let scheme = &url[..idx];
        let valid = !scheme.is_empty()
            && scheme.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false)
            && scheme
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'));
        if !valid {
            return String::new();
        }
        &url[idx + 3..]
    } else {
        return String::new();
    };
    let end = rest
        .find(|c| c == '/' || c == '?' || c == '#')
        .unwrap_or(rest.len());
    rest[..end].to_string()
}

const CSRF_EXEMPT: [&str; 4] = [
    "/api/auth/login",
    "/api/auth/telegram/send-code",
    "/api/auth/telegram/verify",
    "/api/auth/magic-login",
];
const WRITE_METHODS: [&str; 4] = ["POST", "PUT", "PATCH", "DELETE"];
const ROUTERS: [&str; 31] = [
    "auth", "system", "instances", "volumes", "boot_backups", "boot_shrink",
    "rescue", "gfw", "bark", "quota", "monthly_cost", "dns", "bind_domain",
    "create", "hosts", "objectstorage", "email", "mailbox", "plans",
    "profiles", "iam", "batch", "favorites", "firewall", "security_guard",
    "cert", "inspect", "cloudreport", "monitor", "settings", "pages",
];
const OPTIONAL_ROUTERS: [&str; 4] = ["ssh", "console_rescue", "tftp", "sftp"];

fn security_headers(matomo: &Value) -> Value {
    let mut script = vec![
        "'self'".to_string(),
        "https://iooc.eu.org".to_string(),
        "https://www.clarity.ms".to_string(),
        "https://*.clarity.ms".to_string(),
    ];
    let mut connect = vec!["'self'".to_string(), "https://iooc.eu.org".to_string()];
    if truthy(matomo) {
        let m = py_str(matomo).trim_end_matches('/').to_string();
        script.push(m.clone());
        connect.push(m);
    }
    let csp = [
        "default-src 'self'".to_string(),
        format!("script-src {}", script.join(" ")),
        "style-src 'self'".to_string(),
        "style-src-attr 'unsafe-inline'".to_string(),
        "img-src 'self' data: https:".to_string(),
        format!("connect-src {}", connect.join(" ")),
        "font-src 'self'".to_string(),
        "object-src 'none'".to_string(),
        "base-uri 'self'".to_string(),
        "frame-ancestors 'none'".to_string(),
    ]
    .join("; ");
    let mut h = Map::new();
    h.insert("Content-Security-Policy".into(), json!(csp));
    h.insert("X-Frame-Options".into(), json!("DENY"));
    h.insert("X-Content-Type-Options".into(), json!("nosniff"));
    h.insert("Referrer-Policy".into(), json!("no-referrer"));
    Value::Object(h)
}

fn csrf_check(i: &Value) -> Value {
    let path = s_of(get(i, "path"));
    let method = s_of(get(i, "method")).to_uppercase();
    if !path.starts_with("/api/") || !WRITE_METHODS.contains(&method.as_str()) {
        return json!([true]);
    }
    for p in CSRF_EXEMPT {
        if path == p || path.starts_with(&format!("{}/", p)) {
            return json!([true]);
        }
    }
    let candidates: Vec<&str> = [s_of(get(i, "origin")), s_of(get(i, "referer"))]
        .iter()
        .map(|c| c.trim())
        .filter(|c| !c.is_empty())
        .collect();
    if candidates.is_empty() {
        if truthy(get(i, "require_origin")) {
            return json!([false, 403, "csrf_origin", "缺少 Origin/Referer，请求已拒绝"]);
        }
        return json!([true, "warn_missing_origin"]);
    }
    let netloc = get(i, "netloc");
    for c in candidates {
        if Value::String(url_netloc(c)) != *netloc {
            return json!([false, 403, "csrf_origin", "跨站请求已拒绝"]);
        }
    }
    if !truthy(get(i, "session_present")) {
        return json!([true]);
    }
    if !truthy(get(i, "token_valid")) {
        return json!([false, 403, "csrf_token", "缺少有效的 CSRF token，请刷新页面重试"]);
    }
    json!([true])
}

fn validation_envelope(i: &Value) -> Value {
    let errors = get(i, "errors");
    let mut details = String::new();
    if !truthy(get(i, "failed")) {
        if let Some(list) = errors.as_array() {
            if !list.is_empty() {
                let parts: Vec<String> = list
                    .iter()
                    .map(|e| {
                        let loc = e.get("loc").cloned().unwrap_or(Value::Null);
                        let loc_parts: Vec<String> = match &loc {
                            Value::Array(a) if !a.is_empty() => {
                                a.iter().map(py_str).collect()
                            }
                            Value::Null => Vec::new(),
                            Value::Array(_) => Vec::new(),
                            other if !truthy(other) => Vec::new(),
                            other => vec![py_str(other)],
                        };
                        let msg = match e.get("msg") {
                            None | Some(Value::Null) => String::new(),
                            Some(m) => py_str(m),
                        };
                        format!("{}: {}", loc_parts.join("."), msg)
                    })
                    .collect();
                details = parts.join("; ");
            }
        }
    }
    if details.is_empty() {
        details = "请求参数错误".to_string();
    }
    json!({"status": 422,
           "content": {"ok": false, "error": format!("请求参数错误：{}", details)}})
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "security_headers" => security_headers(get(i, "matomo_url")),
        "csrf_check" => csrf_check(i),
        "http_error_envelope" => {
            let mut content = Map::new();
            content.insert("ok".into(), json!(false));
            content.insert("error".into(), get(i, "detail").clone());
            if truthy(get(i, "code")) {
                content.insert("code".into(), get(i, "code").clone());
            }
            json!({"status": get(i, "status"), "content": Value::Object(content)})
        }
        "validation_envelope" => validation_envelope(i),
        "startup_decision" => {
            if !truthy(get(i, "hash_present")) {
                json!([false, "未设置管理员密码哈希，拒绝启动。先运行 python3 -m web.auth 生成哈希，再设环境变量 MBOT_WEB_PASSWORD_HASH 后启动。"])
            } else {
                let mut start = Vec::new();
                if truthy(get(i, "plan_scheduler")) {
                    start.push("plan_scheduler");
                }
                if truthy(get(i, "inspect_scheduler")) {
                    start.push("inspect_scheduler");
                }
                json!({
                    "ok": true,
                    "warnings": if truthy(get(i, "panel_url")) { json!([]) } else { json!(["missing_panel_url"]) },
                    "start": start,
                    "shutdown": ["plan_scheduler", "inspect_scheduler", "prewarm"],
                })
            }
        }
        "static_decision" => json!({
            "static": if truthy(get(i, "static_exists")) { "mount_no_cache" } else { "warn_missing" },
            "robots": "User-agent: *\nDisallow: /\n",
            "favicon": if truthy(get(i, "favicon_exists")) { json!("file") } else { json!([404, "not found"]) },
        }),
        "router_order" => json!({"routers": ROUTERS, "optional": OPTIONAL_ROUTERS}),
        "app_meta" => json!({
            "title": "M_Bot Web 面板", "version": "1.2.0",
            "docs_url": null, "redoc_url": null, "openapi_url": null,
        }),
        "telegram_request" => {
            if !truthy(get(i, "token_present")) {
                Value::Null
            } else {
                let timeout = get(i, "timeout");
                json!({
                    "url": "https://api.telegram.org/bot<token>/sendMessage",
                    "timeout": if truthy(timeout) { timeout.clone() } else { json!(10) },
                    "payload": {"chat_id": get(i, "chat_id"), "text": get(i, "text")},
                })
            }
        }
        "telegram_send_decision" => {
            let ok = truthy(get(i, "token_present"))
                && !get(i, "chat_id").is_null()
                && truthy(get(i, "text"))
                && truthy(get(i, "allowed"))
                && get(i, "http_status").as_f64() == Some(200.0)
                && truthy(get(i, "json_is_dict"))
                && truthy(get(i, "json_ok"));
            json!(ok)
        }
        "telegram_broadcast_count" => {
            let ids = get(i, "user_ids");
            if !truthy(get(i, "token_present")) {
                return Some(json!(0));
            }
            match ids.as_array() {
                Some(list) if !list.is_empty() => {
                    let mut sorted = list.clone();
                    sorted.sort_by(|a, b| match (a.as_f64(), b.as_f64()) {
                        (Some(x), Some(y)) => {
                            x.partial_cmp(&y).unwrap_or(Ordering::Equal)
                        }
                        _ => py_str(a).cmp(&py_str(b)),
                    });
                    let results = get(i, "results").as_array().cloned().unwrap_or_default();
                    let count = (0..sorted.len())
                        .filter(|&idx| results.get(idx).map(truthy).unwrap_or(false))
                        .count();
                    json!(count)
                }
                _ => json!(0),
            }
        }
        "app_constants" => json!({
            "csrf_exempt": CSRF_EXEMPT,
            "write_methods": WRITE_METHODS,
            "telegram_base": "https://api.telegram.org",
            "telegram_timeout": 10,
        }),
        _ => return None,
    })
}

fn main() {
    let mut input = String::new();
    let _ = std::io::stdin().read_to_string(&mut input);
    if input.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&input);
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
    fn csp_matomo_appended() {
        let r = dispatch(
            "security_headers",
            &json!({"matomo_url": "https://matomo.example.com/"}),
        )
        .unwrap();
        let csp = r["Content-Security-Policy"].as_str().unwrap();
        assert!(csp.contains("script-src 'self' https://iooc.eu.org https://www.clarity.ms https://*.clarity.ms https://matomo.example.com;"));
        assert!(csp.contains("connect-src 'self' https://iooc.eu.org https://matomo.example.com;"));
    }
    #[test]
    fn csrf_cross_site_rejected() {
        let r = dispatch(
            "csrf_check",
            &json!({"path": "/api/instances", "method": "POST",
                    "origin": "https://evil.example.com", "referer": null,
                    "netloc": "panel.example.com", "require_origin": true,
                    "session_present": true, "token_valid": true}),
        )
        .unwrap();
        assert_eq!(r[2], "csrf_origin");
    }
    #[test]
    fn csrf_exempt_login() {
        let r = dispatch(
            "csrf_check",
            &json!({"path": "/api/auth/login", "method": "POST",
                    "origin": null, "referer": null,
                    "netloc": "panel.example.com", "require_origin": true,
                    "session_present": false, "token_valid": false}),
        )
        .unwrap();
        assert_eq!(r, json!([true]));
    }
    #[test]
    fn telegram_send_gates() {
        let base = json!({"token_present": true, "chat_id": 1, "text": "hi",
                          "allowed": true, "http_status": 200,
                          "json_ok": true, "json_is_dict": true,
                          "timeout": null});
        assert_eq!(dispatch("telegram_send_decision", &base).unwrap(), json!(true));
        let mut no_token = base.clone();
        no_token["token_present"] = json!(false);
        assert_eq!(
            dispatch("telegram_send_decision", &no_token).unwrap(),
            json!(false)
        );
    }
}
