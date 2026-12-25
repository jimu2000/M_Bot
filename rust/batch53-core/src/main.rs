//! batch53 pure-logic core: web/routes/security_guard+plans+settings (VERSION 3.42).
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
fn text(v: &Value) -> String {
    if let Some(s) = v.as_str() {
        s.to_string()
    } else if !truthy(v) {
        String::new()
    } else {
        py_str(v)
    }
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn merged(result: &Value) -> Value {
    let mut body = match result.as_object() {
        Some(o) => o.clone(),
        None => {
            let mut m = Map::new();
            m.insert("result".into(), result.clone());
            m
        }
    };
    body.insert("ok".into(), json!(true));
    Value::Object(body)
}
fn install_error(message: &Value, log_tail: &Value, checks: &Value) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(false));
    body.insert("error".into(), message.clone());
    if truthy(log_tail) {
        body.insert("log_tail".into(), log_tail.clone());
    }
    if truthy(checks) {
        body.insert("checks".into(), checks.clone());
    }
    json!({"status": 502, "body": body})
}
fn downstream_error(error: &Value, call: Value) -> Value {
    let mut out = if error.is_object() {
        install_error(get(error, "message"), get(error, "log_tail"), get(error, "checks"))
    } else {
        install_error(error, &Value::Null, &Value::Null)
    };
    out.as_object_mut().unwrap().insert("call".into(), call);
    out
}
fn guard_call(i: &Value, mode: Option<&str>) -> Value {
    let profile = if truthy(get(i, "profile")) {
        get(i, "profile").clone()
    } else {
        Value::Null
    };
    let mut call = json!({"instance_id": get(i, "instance_id"),
                          "profile": profile, "region": get(i, "region")});
    if let Some(m) = mode {
        call.as_object_mut().unwrap().insert("mode".into(), json!(m));
    }
    call
}
fn proxy_file(data_dir: &Value) -> String {
    let base = text(data_dir);
    let base = base.trim_end_matches('/');
    if base.is_empty() {
        "oci_proxy.json".into()
    } else {
        format!("{}/oci_proxy.json", base)
    }
}
fn scheme_ok(proxy: &str) -> bool {
    proxy.starts_with("http://")
        || proxy.starts_with("https://")
        || proxy.starts_with("socks5://")
}

const PLAN_FIELDS: [&str; 12] = [
    "cron", "shape", "ocpus", "memory_gb", "enabled", "profile",
    "availability_domain", "image_id", "subnet_id", "display_name",
    "ssh_keys_file", "target_cpu",
];

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    let result = match op {
        "install_error" => install_error(
            get(i, "message"), get(i, "log_tail"), get(i, "checks")),
        "guard_status" => {
            if text(get(i, "instance_id")).trim().is_empty() {
                let mut o = err(400, json!("缺少 instance_id（要探测的实例）。"));
                o.as_object_mut().unwrap().insert("call".into(), Value::Null);
                o
            } else {
                let call = guard_call(i, None);
                if truthy(get(i, "error")) {
                    downstream_error(get(i, "error"), call)
                } else {
                    json!({"status": 200, "body": merged(get(i, "result")),
                           "call": call})
                }
            }
        }
        "guard_install" => {
            if text(get(i, "instance_id")).trim().is_empty() {
                let mut o = err(400, json!("缺少 instance_id（要装防护的实例）。"));
                o.as_object_mut().unwrap().insert("call".into(), Value::Null);
                o
            } else {
                let confirmed = truthy(get(i, "confirmed"));
                let call = guard_call(
                    i, Some(if confirmed { "install" } else { "preview" }));
                if truthy(get(i, "error")) {
                    downstream_error(get(i, "error"), call)
                } else if !confirmed {
                    json!({"status": 200,
                           "body": {"ok": true, "needs_confirm": true,
                                    "preview": get(i, "preview")},
                           "call": call})
                } else {
                    json!({"status": 200, "body": merged(get(i, "result")),
                           "call": call})
                }
            }
        }
        "plans_list" => json!({"status": 200,
                               "body": {"ok": true, "plans": get(i, "plans")}}),
        "plan_create" => {
            let body = get(i, "body");
            let mut call = Map::new();
            for f in PLAN_FIELDS {
                let v = if body.is_object() && body.get(f).is_some() {
                    get(body, f).clone()
                } else if f == "enabled" {
                    json!(true)
                } else {
                    Value::Null
                };
                call.insert(f.into(), v);
            }
            if truthy(get(i, "error")) {
                let mut o = err(400, get(i, "error").clone());
                let m = o.as_object_mut().unwrap();
                m.insert("refresh".into(), json!(false));
                m.insert("call".into(), Value::Object(call));
                o
            } else {
                json!({"status": 201, "refresh": true,
                       "body": {"ok": true, "plan": get(i, "plan")},
                       "call": call})
            }
        }
        "plan_delete" => {
            if !truthy(get(i, "deleted")) {
                let mut o = err(404, json!(format!(
                    "抢机计划不存在：{}", py_str(get(i, "plan_id")))));
                o.as_object_mut().unwrap()
                    .insert("refresh".into(), json!(false));
                o
            } else {
                json!({"status": 200, "refresh": true,
                       "body": {"ok": true, "plan_id": get(i, "plan_id")}})
            }
        }
        "plan_toggle" => {
            let call = json!({"plan_id": get(i, "plan_id"),
                              "enabled": get(i, "enabled")});
            if get(i, "plan").is_null() {
                let mut o = err(404, json!(format!(
                    "抢机计划不存在：{}", py_str(get(i, "plan_id")))));
                let m = o.as_object_mut().unwrap();
                m.insert("refresh".into(), json!(false));
                m.insert("call".into(), call);
                o
            } else {
                json!({"status": 200, "refresh": true,
                       "body": {"ok": true, "plan": get(i, "plan")},
                       "call": call})
            }
        }
        "proxy_file" => json!(proxy_file(get(i, "data_dir"))),
        "proxy_status" => {
            let env = text(get(i, "env_proxy"));
            let env = env.trim();
            if !env.is_empty() && scheme_ok(env) {
                json!({"proxy": env, "source": "env"})
            } else if truthy(get(i, "file_proxy")) {
                json!({"proxy": get(i, "file_proxy"), "source": "file"})
            } else {
                json!({"proxy": null, "source": "none"})
            }
        }
        "proxy_set" => {
            let raw = text(get(i, "proxy"));
            let proxy = raw.trim();
            if !proxy.is_empty() && !scheme_ok(proxy) {
                json!([false, "代理地址必须以 http://、https:// 或 socks5:// 开头"])
            } else if !proxy.is_empty() && truthy(get(i, "blocked")) {
                json!([false, format!("代理地址被拒绝：{}",
                                       py_str(get(i, "reason")))])
            } else {
                let check = if proxy.is_empty() {
                    Value::Null
                } else {
                    json!({"allow_loopback": true, "fail_closed": true})
                };
                json!({"ok": true, "proxy": proxy,
                       "file": proxy_file(get(i, "data_dir")),
                       "content": {"proxy": proxy}, "atomic": true,
                       "chmod": 384, "clear": proxy.is_empty(),
                       "check": check})
            }
        }
        "proxy_get_route" => {
            let status = if get(i, "status").is_object() {
                get(i, "status").clone()
            } else {
                json!({})
            };
            json!({"status": 200, "body": merged(&status)})
        }
        "proxy_set_route" => {
            if truthy(get(i, "set_error")) {
                err(400, get(i, "set_error").clone())
            } else {
                let status = get(i, "status");
                let raw = text(get(i, "proxy"));
                let proxy = raw.trim();
                let mut message = "代理已更新，立即生效".to_string();
                if get(status, "source").as_str() == Some("env") {
                    message.push_str("（注意：环境变量 MBOT_OCI_PROXY 已设置且优先级更高，当前实际生效的仍是环境变量里的代理）");
                }
                json!({"status": 200,
                       "body": {"ok": true,
                                "proxy": if proxy.is_empty() {
                                    Value::Null
                                } else {
                                    json!(proxy)
                                },
                                "source": get(status, "source"),
                                "effectiveProxy": get(status, "proxy"),
                                "message": message}})
            }
        }
        "route_body_defaults" => json!({
            "install": {"instance_id": "", "profile": "", "region": null,
                        "confirmed": false},
            "plan": {"cron": null, "shape": null, "ocpus": null,
                     "memory_gb": null, "enabled": true, "profile": null,
                     "availability_domain": null, "image_id": null,
                     "subnet_id": null, "display_name": null,
                     "ssh_keys_file": null, "target_cpu": null},
            "plan_required": ["cron", "shape", "ocpus", "memory_gb"],
            "toggle": {"enabled": null},
            "toggle_required": ["enabled"],
            "oci_proxy": {"proxy": ""}}),
        "route_constants" => json!({
            "routes": [
                {"method": "GET", "path": "/api/security-guard/status"},
                {"method": "POST", "path": "/api/security-guard/install"},
                {"method": "GET", "path": "/api/plans"},
                {"method": "POST", "path": "/api/plans"},
                {"method": "DELETE", "path": "/api/plans/{plan_id}"},
                {"method": "POST", "path": "/api/plans/{plan_id}/toggle"},
                {"method": "GET", "path": "/api/settings/oci-proxy"},
                {"method": "POST", "path": "/api/settings/oci-proxy"}],
            "plan_create_status": 201,
            "proxy_schemes": ["http://", "https://", "socks5://"],
            "proxy_file": "oci_proxy.json",
            "proxy_chmod": 384}),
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
    fn guard_status_missing_id() {
        let r = dispatch("guard_status", &json!({"instance_id": "  "})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn guard_install_preview() {
        let r = dispatch("guard_install", &json!({
            "instance_id": "inst-1", "confirmed": false,
            "preview": {"steps": 3}})).unwrap();
        assert_eq!(r["body"]["needs_confirm"], json!(true));
        assert_eq!(r["call"]["mode"], json!("preview"));
    }
    #[test]
    fn proxy_env_priority() {
        let r = dispatch("proxy_status", &json!({
            "env_proxy": " http://127.0.0.1:8080 ",
            "file_proxy": "socks5://127.0.0.1:1080"})).unwrap();
        assert_eq!(r["source"], json!("env"));
    }
    #[test]
    fn proxy_set_blocked() {
        let r = dispatch("proxy_set", &json!({
            "proxy": "http://169.254.169.254", "blocked": true,
            "reason": "metadata", "data_dir": "/srv/data"})).unwrap();
        assert_eq!(r[0], json!(false));
    }
}
