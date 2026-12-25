//! batch52 pure-logic core: web/routes/auth (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic values only. Shadow pool.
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
fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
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
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        Value::String(x) => x.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn int_trunc(x: Option<f64>) -> i64 {
    match x {
        Some(f) if f.is_finite() => f as i64,
        _ => 0,
    }
}
fn err(status: i64, msg: String) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}, "actions": []})
}
fn err_extra(status: i64, msg: String, key: &str, val: Value, actions: Value) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(false));
    body.insert("error".into(), json!(msg));
    body.insert(key.into(), val);
    json!({"status": status, "body": body, "actions": actions})
}

fn password_matches(i: &Value) -> bool {
    if !truthy(get(i, "password")) {
        return false;
    }
    get(i, "username") == get(i, "admin_username")
        && truthy(get(i, "admin_hash_present"))
        && truthy(get(i, "verify_ok"))
}

fn validate_new_password(pw: &Value) -> Value {
    let text = match pw.as_str() {
        Some(t) if t.chars().count() >= 8 => t,
        _ => return json!([false, "新密码至少 8 位"]),
    };
    // Python str.isalpha/isdigit approximation (Unicode alphabetic / numeric).
    let alpha = text.chars().any(|c| c.is_alphabetic());
    let digit = text.chars().any(|c| c.is_numeric());
    if !alpha || !digit {
        return json!([false, "新密码必须同时包含字母和数字"]);
    }
    json!([true])
}

fn session_ok(admin: &Value) -> Value {
    json!({"status": 200, "body": {"ok": true, "username": admin},
           "actions": [], "cookie": true})
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    let result = match op {
        "password_matches" => json!(password_matches(i)),
        "validate_new_password" => validate_new_password(get(i, "password")),
        "env_hash_lines" => {
            let raw_path = if truthy(get(i, "env_file")) {
                get(i, "env_file").clone()
            } else if truthy(get(i, "default_env")) {
                get(i, "default_env").clone()
            } else {
                json!("")
            };
            let path = if raw_path.is_string() {
                s(&raw_path).to_string()
            } else {
                py_str(&raw_path)
            };
            let parent = match path.rfind('/') {
                Some(0) => "/".to_string(),
                Some(idx) => path[..idx].to_string(),
                None => ".".to_string(),
            };
            let new_line = format!(
                "MBOT_WEB_PASSWORD_HASH='{}'\n",
                py_str(get(i, "new_hash"))
            );
            let mut lines: Vec<Value> = Vec::new();
            let mut replaced = false;
            if let Some(arr) = get(i, "lines").as_array() {
                for line in arr {
                    let text = if line.is_string() {
                        s(line).to_string()
                    } else {
                        py_str(line)
                    };
                    if text.starts_with("MBOT_WEB_PASSWORD_HASH=") {
                        lines.push(json!(new_line));
                        replaced = true;
                    } else {
                        lines.push(json!(text));
                    }
                }
            }
            if !replaced {
                lines.push(json!(new_line));
            }
            json!({"path": path, "parent": parent, "tmp_prefix": ".mbot-env-",
                   "replace": true, "chmod": 384, "lines": lines})
        }
        "is_https" => {
            if !truthy(get(i, "request_present")) {
                json!(false)
            } else {
                let forwarded = s(get(i, "forwarded_proto"))
                    .split(',')
                    .next()
                    .unwrap_or("")
                    .trim()
                    .to_lowercase();
                if !forwarded.is_empty() {
                    json!(forwarded == "https")
                } else {
                    json!(s(get(i, "scheme")) == "https")
                }
            }
        }
        "cookie_decision" => {
            let max_age = if truthy(get(i, "remember")) {
                int_trunc(num(get(i, "remember_days")).map(|d| d * 24.0 * 3600.0))
            } else {
                int_trunc(num(get(i, "session_hours")).map(|h| h * 3600.0))
            };
            let name = if truthy(get(i, "cookie_name")) {
                get(i, "cookie_name").clone()
            } else {
                json!("mbot_session")
            };
            json!({"name": name, "max_age": max_age, "httponly": true,
                   "secure": truthy(get(i, "https")), "samesite": "lax",
                   "path": "/"})
        }
        "captcha_route" => {
            if !truthy(get(i, "enabled")) {
                json!({"status": 200, "body": {"ok": true, "enabled": false},
                       "actions": []})
            } else if !truthy(get(i, "allowed")) {
                let retry = get(i, "retry").clone();
                err_extra(
                    429,
                    format!("取验证码太频繁，请 {} 秒后再试", py_str(&retry)),
                    "retry_after_seconds",
                    retry,
                    json!([]),
                )
            } else if truthy(get(i, "generate_error")) {
                err(503, "验证码服务繁忙，请稍后再试".into())
            } else {
                json!({"status": 200,
                       "body": {"ok": true, "enabled": true,
                                "captchaId": "<captcha_id>", "image": "<image>"},
                       "actions": []})
            }
        }
        "csrf_route" => json!({"status": 200,
            "body": {"ok": true,
                     "csrfToken": if truthy(get(i, "token_present")) {
                         json!("<token>") } else { Value::Null }},
            "actions": []}),
        "login_decision" => {
            if truthy(get(i, "captcha_enabled")) {
                if !truthy(get(i, "captcha_id")) || !truthy(get(i, "captcha_answer")) {
                    return Some(err(400, "请填写图形验证码".into()));
                }
                if !truthy(get(i, "captcha_ok")) {
                    return Some(err(400, "验证码错误或已过期，请刷新验证码重试".into()));
                }
            }
            if truthy(get(i, "locked")) {
                let remaining = get(i, "remaining").clone();
                return Some(err_extra(
                    429,
                    format!("登录失败次数过多，已锁定，{} 秒后重试", py_str(&remaining)),
                    "remaining_seconds",
                    remaining,
                    json!([]),
                ));
            }
            let probe = json!({"username": get(i, "username"),
                               "password": get(i, "password_present"),
                               "admin_username": get(i, "admin_username"),
                               "admin_hash_present": get(i, "admin_hash_present"),
                               "verify_ok": get(i, "verify_ok")});
            if !password_matches(&probe) {
                let mut out = err(401, "用户名或密码错误".into());
                out["actions"] = json!(["record_failure"]);
                return Some(out);
            }
            let mut actions = vec![json!("record_success")];
            if truthy(get(i, "needs_rehash")) {
                actions.push(json!(if truthy(get(i, "rehash_error")) {
                    "rehash_warning"
                } else {
                    "rehash"
                }));
            }
            json!({"status": 200,
                   "body": {"ok": true, "username": get(i, "username")},
                   "actions": actions,
                   "cookie_remember": truthy(get(i, "remember"))})
        }
        "panel_base_url" => {
            let raw = s(get(i, "panel_url")).trim().trim_end_matches('/');
            if raw.is_empty() {
                Value::Null
            } else if let Some(idx) = raw.find("://") {
                let scheme = &raw[..idx];
                let rest = &raw[idx + 3..];
                let netloc = rest
                    .split(|c| c == '/' || c == '?' || c == '#')
                    .next()
                    .unwrap_or("");
                if scheme.to_lowercase() == "https" && !netloc.is_empty() {
                    json!(raw)
                } else {
                    Value::Null
                }
            } else {
                Value::Null
            }
        }
        "bark_login_message" => {
            let url = format!(
                "{}/login#token={}",
                s(get(i, "base_url")),
                py_str(get(i, "magic_token"))
            );
            json!({"title": "M_Bot 面板登录",
                   "body": format!("验证码：{}，5 分钟内有效。\n点这里直接登录：{}",
                                   py_str(get(i, "code")), url),
                   "url": url})
        }
        "telegram_send_decision" => {
            if !truthy(get(i, "base_url")) {
                return Some(err(
                    503,
                    "一键登录链接未配置：请在面板服务器上配置 MBOT_PANEL_URL（https 地址）后再发码".into(),
                ));
            }
            if !truthy(get(i, "reserved")) {
                let remaining = get(i, "remaining").clone();
                let msg = if s(get(i, "scope")) == "cooldown" {
                    format!("发送太频繁，请 {} 秒后再试", py_str(&remaining))
                } else {
                    format!("今日发送次数已达上限，请 {} 秒后再试", py_str(&remaining))
                };
                return Some(err_extra(
                    429,
                    msg,
                    "retry_after_seconds",
                    remaining,
                    json!([]),
                ));
            }
            let revoke = json!(["revoke_code", "revoke_magic", "release"]);
            if truthy(get(i, "send_error")) {
                let mut out = err(500, py_str(get(i, "send_error")));
                out["actions"] = revoke;
                out["raise"] = json!(true);
                return Some(out);
            }
            match num(get(i, "sent")) {
                Some(sent) if sent > 0.0 => json!({"status": 200,
                    "body": {"ok": true, "codeId": "<code_id>",
                             "expiresInSeconds": 300},
                    "actions": ["bark"]}),
                _ => {
                    let mut out = err(
                        503,
                        "Telegram 机器人未配置或发送失败：请检查面板服务器的 MBOT_TELEGRAM_TOKEN 与 MBOT_ALLOWED_USERS".into(),
                    );
                    out["actions"] = revoke;
                    out
                }
            }
        }
        "telegram_login_text" => json!(format!(
            "【M_Bot 面板登录】验证码：{}，5 分钟内有效，请勿告诉他人。如非本人操作请忽略。\n点这里直接登录：{}/login#token={}",
            py_str(get(i, "code")),
            s(get(i, "base_url")),
            py_str(get(i, "token"))
        )),
        "telegram_verify_decision" => {
            if truthy(get(i, "verify_ok")) {
                session_ok(get(i, "admin_username"))
            } else {
                err(401, "验证码错误或已过期，请重新发送".into())
            }
        }
        "magic_login_decision" => {
            if truthy(get(i, "consume_ok")) {
                session_ok(get(i, "admin_username"))
            } else {
                err(401, "登录链接已失效，请重新发送验证码".into())
            }
        }
        "logout_decision" => {
            let first = if truthy(get(i, "all_devices")) && truthy(get(i, "username")) {
                "revoke_user"
            } else {
                "revoke_token"
            };
            let name = if truthy(get(i, "cookie_name")) {
                get(i, "cookie_name").clone()
            } else {
                json!("mbot_session")
            };
            json!({"status": 200, "body": {"ok": true},
                   "actions": [first, "clear_reauth"],
                   "delete_cookie": {"name": name, "path": "/"}})
        }
        "me_decision" => json!({"status": 200,
            "body": {"ok": true, "username": get(i, "username")},
            "actions": []}),
        "reauth_decision" => {
            if truthy(get(i, "locked")) {
                let remaining = get(i, "remaining").clone();
                err_extra(
                    429,
                    format!("重新认证失败次数过多，已锁定，{} 秒后重试", py_str(&remaining)),
                    "remaining_seconds",
                    remaining,
                    json!([]),
                )
            } else if !truthy(get(i, "password_ok")) {
                let mut out = err(401, "密码不正确".into());
                out["actions"] = json!(["record_failure"]);
                out
            } else {
                json!({"status": 200,
                       "body": {"ok": true,
                                "message": "已重新认证，10 分钟内可执行敏感操作",
                                "valid_seconds": 600},
                       "actions": ["record_success", "mark_reauth"]})
            }
        }
        "change_password_decision" => {
            if truthy(get(i, "locked")) {
                let remaining = get(i, "remaining").clone();
                return Some(err_extra(
                    429,
                    format!("改密码失败次数过多，已锁定，{} 秒后重试", py_str(&remaining)),
                    "remaining_seconds",
                    remaining,
                    json!([]),
                ));
            }
            if !truthy(get(i, "old_ok")) {
                let mut out = err(401, "旧密码不正确".into());
                out["actions"] = json!(["record_failure"]);
                return Some(out);
            }
            let actions = json!(["record_success"]);
            let valid = validate_new_password(get(i, "new_password"));
            if valid[0] != json!(true) {
                let mut out = err(400, s(&valid[1]).to_string());
                out["actions"] = actions;
                return Some(out);
            }
            if get(i, "new_password") == get(i, "old_password") {
                let mut out = err(400, "新密码不能与旧密码相同".into());
                out["actions"] = actions;
                return Some(out);
            }
            if truthy(get(i, "env_error")) {
                let mut out = err(500, "写入 env 文件失败，请检查面板服务器权限与磁盘空间".into());
                out["actions"] = actions;
                return Some(out);
            }
            json!({"status": 200,
                   "body": {"ok": true,
                            "message": "密码已更新，全部旧会话已失效；重启 Web 面板服务后生效，重启后请用新密码重新登录"},
                   "actions": ["record_success", "bump_version", "revoke_user",
                               "clear_reauth"]})
        }
        "body_defaults" => json!({
            "login": {"captcha_id": null, "captcha_answer": null, "remember": false},
            "logout": {"all_devices": false},
            "required": {"login": ["username", "password"],
                         "telegram_verify": ["code_id", "code"],
                         "magic_login": ["token"],
                         "reauth": ["password"],
                         "change_password": ["old_password", "new_password"]}}),
        "auth_route_constants" => json!({
            "min_password_length": 8,
            "routes": ["/api/auth/captcha", "/api/auth/csrf-token",
                       "/api/auth/login", "/api/auth/telegram/send-code",
                       "/api/auth/telegram/verify",
                       "/api/auth/telegram/magic-login", "/api/auth/logout",
                       "/api/auth/me", "/api/auth/reauth",
                       "/api/auth/change-password"],
            "telegram_expires": 300, "reauth_valid_seconds": 600}),
        _ => return None,
    };
    Some(result)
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
    fn validate_password_rules() {
        assert_eq!(validate_new_password(&json!("abcd1234")), json!([true]));
        assert_eq!(validate_new_password(&json!("abcdefgh"))[0], json!(false));
        assert_eq!(validate_new_password(&json!("a1"))[0], json!(false));
    }
    #[test]
    fn login_captcha_before_lock() {
        let r = dispatch(
            "login_decision",
            &json!({"captcha_enabled": true, "locked": true, "remaining": 60}),
        )
        .unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn telegram_no_base_no_reserve() {
        let r = dispatch("telegram_send_decision", &json!({"base_url": null})).unwrap();
        assert_eq!(r["status"], json!(503));
        assert_eq!(r["actions"], json!([]));
    }
    #[test]
    fn change_password_env_error_no_bump() {
        let r = dispatch(
            "change_password_decision",
            &json!({"old_ok": true, "new_password": "newpass123",
                    "old_password": "oldpass123", "env_error": "OSError"}),
        )
        .unwrap();
        assert_eq!(r["status"], json!(500));
        assert_eq!(r["actions"], json!(["record_success"]));
    }
}
