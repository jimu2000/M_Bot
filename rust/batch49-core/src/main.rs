use serde_json::{json, Map, Value};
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
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}
fn num0(v: &Value) -> f64 {
    num(v).unwrap_or(0.0)
}
fn int_approx(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => n.as_i64().or_else(|| n.as_f64().map(|f| f as i64)),
        Value::String(s) => s.trim().replace('_', "").parse::<i64>().ok(),
        _ => None,
    }
}
fn bytes_of(v: &Value) -> Vec<u8> {
    match v.as_array() {
        Some(a) => a
            .iter()
            .map(|x| num(x).map(|n| (n as i64 & 0xff) as u8).unwrap_or(0))
            .collect(),
        None => Vec::new(),
    }
}
fn splitlines_keepends(text: &str) -> Vec<String> {
    // Python str.splitlines(True) approximation: \n boundaries only.
    let mut out = Vec::new();
    let mut start = 0;
    for (idx, ch) in text.char_indices() {
        if ch == '\n' {
            out.push(text[start..=idx].to_string());
            start = idx + 1;
        }
    }
    if start < text.len() {
        out.push(text[start..].to_string());
    }
    out
}
fn norm_fp(fp: &Value) -> String {
    if fp.is_null() {
        return String::new();
    }
    let s = py_str(fp);
    let s = s.trim();
    let s = if s.to_lowercase().starts_with("sha256:") {
        &s["sha256:".len()..]
    } else {
        s
    };
    s.replace(':', "").replace(' ', "").to_lowercase()
}
fn fp_match(a: &Value, b: &Value) -> bool {
    truthy(a) && truthy(b) && norm_fp(a) == norm_fp(b)
}
fn classify() -> Value {
    json!([
        {"code":"reinstall","zh":"主机刚重装 / DD / 换系统，主机密钥重新生成了","en":"Host was reinstalled / DD / OS replaced, host key was regenerated"},
        {"code":"ip_reused","zh":"公网 IP 被回收重分，连到了另一台主机","en":"Public IP was recycled and reassigned to another host"},
        {"code":"mitm","zh":"中间人拦截，正在冒充这台主机","en":"Man-in-the-middle intercepting and impersonating this host"}
    ])
}
fn owned(e: &Value, username: &Value) -> bool {
    let creator = get(e, "creator");
    !truthy(creator) || creator == username
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "connect_kwargs" => {
            let key = get(i, "key_path");
            if truthy(key) && !truthy(get(i, "key_exists")) {
                json!([false, format!("密钥文件不存在：{}", py_str(key))])
            } else {
                let mut kw = Map::new();
                kw.insert("hostname".into(), get(i, "host").clone());
                kw.insert("port".into(), get(i, "port").clone());
                kw.insert("username".into(), get(i, "username").clone());
                kw.insert("timeout".into(), json!(10));
                kw.insert("banner_timeout".into(), json!(10));
                if truthy(key) {
                    kw.insert("key_filename".into(), key.clone());
                    kw.insert("look_for_keys".into(), json!(false));
                } else if truthy(get(i, "password_present")) {
                    kw.insert("password_present".into(), json!(true));
                    kw.insert("look_for_keys".into(), json!(false));
                    kw.insert("allow_agent".into(), json!(false));
                }
                json!([true, Value::Object(kw)])
            }
        }
        "bad_host_key_decision" => {
            if !truthy(get(i, "got_fp")) {
                json!(["rethrow"])
            } else if !truthy(get(i, "console"))
                && fp_match(get(i, "got_fp"), get(i, "pinned_fp"))
            {
                json!(["auto_replace_retry"])
            } else {
                json!(["pending", "changed", get(i, "expected_fp"),
                       if truthy(get(i, "console")) { Value::Null } else { classify() }])
            }
        }
        "console_banner" => json!(
            "已连接到实例串行控制台\n（实例的串口输出将显示在这里，登录提示出现后输入 root 及密码登录）"
        ),
        "fetch_sysinfo_text" => {
            if truthy(get(i, "failed")) {
                json!("")
            } else if truthy(get(i, "is_bytes")) {
                json!(String::from_utf8_lossy(&bytes_of(get(i, "raw"))).into_owned())
            } else {
                json!(py_str(get(i, "raw")))
            }
        }
        "send_decision" => {
            if !truthy(get(i, "channel_present")) {
                json!([false, "SSH 会话未连接"])
            } else if get(i, "data").is_array() {
                json!([true, bytes_of(get(i, "data")).len()])
            } else {
                json!([true, py_str(get(i, "data")).len()])
            }
        }
        "recv_decision" => {
            if !truthy(get(i, "channel_present"))
                || !truthy(get(i, "ready"))
                || truthy(get(i, "error"))
            {
                json!("")
            } else {
                get(i, "data_len").clone()
            }
        }
        "session_is_active" => json!(
            truthy(get(i, "active"))
                && truthy(get(i, "channel_present"))
                && !truthy(get(i, "closed"))
                && !(truthy(get(i, "transport_present"))
                    && !truthy(get(i, "transport_active")))
                && !(truthy(get(i, "proxy_present"))
                    && !truthy(get(i, "proxy_active")))
        ),
        "manager_capacity" => {
            if num0(get(i, "count")) >= 20.0 {
                json!([false, "SSH 会话已满（20 个），请先关闭一些"])
            } else {
                json!([true])
            }
        }
        "session_record" => {
            let banner = get(i, "banner");
            let text = if banner.is_null() {
                String::new()
            } else {
                py_str(banner)
            };
            let lines = splitlines_keepends(&text);
            let tail: Vec<String> = lines[lines.len().saturating_sub(1000)..].to_vec();
            json!({"session":true,"host":get(i,"host"),"port":get(i,"port"),
                   "username":get(i,"username"),"host_id":get(i,"host_id"),
                   "creator":get(i,"creator"),"kind":get(i,"kind"),
                   "created_at":get(i,"now"),"last_active":get(i,"now"),
                   "output_buffer":tail,"ws_connected":false,
                   "disconnected_at":null,"sftp":null,"sftp_home":null})
        }
        "console_reuse_decision" => {
            let mut drops: Vec<Value> = Vec::new();
            let mut result: Option<Value> = None;
            if let Some(entries) = get(i, "entries").as_array() {
                for e in entries {
                    if !e.is_object()
                        || get(e, "kind") != &json!("console")
                        || get(e, "host_id") != get(i, "instance_id")
                    {
                        continue;
                    }
                    if truthy(get(e, "active")) {
                        result = Some(if owned(e, get(i, "creator")) {
                            json!(["reuse", get(e, "sid"), drops])
                        } else {
                            json!([false, 403, "该实例的串行控制台正被另一用户使用", drops])
                        });
                        break;
                    }
                    drops.push(get(e, "sid").clone());
                }
            }
            result.unwrap_or_else(|| json!(["create", drops]))
        }
        "list_sessions" => {
            let mut items: Vec<Value> = get(i, "entries")
                .as_array()
                .map(|a| a.iter().filter(|e| e.is_object()).cloned().collect())
                .unwrap_or_default();
            items.sort_by(|a, b| {
                num0(get(a, "created_at"))
                    .partial_cmp(&num0(get(b, "created_at")))
                    .unwrap_or(std::cmp::Ordering::Equal)
            });
            let username = get(i, "username");
            let mut out = Vec::new();
            for e in &items {
                if !username.is_null() && !owned(e, username) {
                    continue;
                }
                let kind = get(e, "kind");
                out.push(json!({"session_id":get(e,"sid"),"host":get(e,"host"),
                    "port":get(e,"port"),"username":get(e,"username"),
                    "host_id":get(e,"host_id"),
                    "kind": if truthy(kind) { kind.clone() } else { json!("ssh") },
                    "created_at":get(e,"created_iso"),
                    "last_active":get(e,"last_iso"),
                    "active":truthy(get(e,"active")),
                    "ws_connected":truthy(get(e,"ws_connected"))}));
            }
            Value::Array(out)
        }
        "cleanup_idle" => {
            let now = num0(get(i, "now"));
            let mut victims = Vec::new();
            if let Some(entries) = get(i, "entries").as_array() {
                for e in entries {
                    if !e.is_object() {
                        continue;
                    }
                    let idle = (now - num0(get(e, "last_active"))) / 60.0;
                    let victim = if idle > 30.0 {
                        true
                    } else if !truthy(get(e, "ws_connected"))
                        && !get(e, "disconnected_at").is_null()
                    {
                        (now - num0(get(e, "disconnected_at"))) / 60.0 > 5.0
                            || !truthy(get(e, "active"))
                    } else {
                        !truthy(get(e, "active"))
                    };
                    if victim {
                        victims.push(get(e, "sid").clone());
                    }
                }
            }
            Value::Array(victims)
        }
        "append_output" => {
            let mut buf: Vec<Value> = get(i, "buffer")
                .as_array()
                .cloned()
                .unwrap_or_default();
            let text = get(i, "text");
            let text = if text.is_null() {
                String::new()
            } else {
                py_str(text)
            };
            for ln in splitlines_keepends(&text) {
                buf.push(json!(ln));
            }
            Value::Array(buf[buf.len().saturating_sub(1000)..].to_vec())
        }
        "output_snapshot" => {
            if !truthy(get(i, "exists")) {
                Value::Null
            } else {
                match get(i, "buffer").as_array() {
                    Some(a) => json!(a.iter().map(py_str).collect::<String>()),
                    None => json!(""),
                }
            }
        }
        "ticket_response" => {
            let u = get(i, "username");
            json!({"ok":true,"ticket":get(i,"ticket"),"expires_in":60,
                   "username": if truthy(u) { u.clone() } else { json!("") }})
        }
        "confirm_request" => {
            if !truthy(get(i, "host")) || !truthy(get(i, "fp")) {
                json!([false, 400, "host 与 fingerprint 必填"])
            } else if !truthy(get(i, "confirmed")) {
                json!([false, 404, "待确认的主机密钥不存在、已过期或指纹不符，请重新连接一次再确认"])
            } else {
                let port = get(i, "port");
                json!([true, {"host":get(i,"host"),
                    "port": if truthy(port) { port.clone() } else { json!(22) },
                    "fingerprint":get(i,"fp")}])
            }
        }
        "expected_request" => {
            if !truthy(get(i, "host")) || !truthy(get(i, "fp")) {
                json!([false, 400, "host 与 fingerprint 必填"])
            } else {
                let port = get(i, "port");
                let source = get(i, "source");
                json!([true, {"host":get(i,"host"),
                    "port": if truthy(port) { port.clone() } else { json!(22) },
                    "fingerprint":get(i,"fp"),
                    "source": if truthy(source) { source.clone() } else { json!("manual") },
                    "instance":get(i,"instance")}])
            }
        }
        "expected_list" => match get(i, "data").as_object() {
            Some(o) => {
                let mut vals: Vec<Value> =
                    o.values().filter(|v| v.is_object()).cloned().collect();
                vals.sort_by(|a, b| {
                    let ha = if truthy(get(a, "host")) {
                        py_str(get(a, "host"))
                    } else {
                        String::new()
                    };
                    let hb = if truthy(get(b, "host")) {
                        py_str(get(b, "host"))
                    } else {
                        String::new()
                    };
                    ha.cmp(&hb).then(
                        num0(get(a, "port"))
                            .partial_cmp(&num0(get(b, "port")))
                            .unwrap_or(std::cmp::Ordering::Equal),
                    )
                });
                Value::Array(vals)
            }
            None => json!([]),
        },
        "host_key_response" => {
            let changed = get(i, "kind") == &json!("changed");
            let mut content = Map::new();
            content.insert("ok".into(), json!(false));
            content.insert("error".into(), get(i, "sanitized").clone());
            content.insert(
                "code".into(),
                json!(if changed { "host_key_changed" } else { "host_key_unknown" }),
            );
            content.insert("host".into(), get(i, "host").clone());
            content.insert("port".into(), get(i, "port").clone());
            content.insert("fingerprint".into(), get(i, "fp").clone());
            content.insert("key_type".into(), get(i, "key_type").clone());
            if changed {
                content.insert("expected_fingerprint".into(), get(i, "expected").clone());
                let reasons = get(i, "reasons");
                content.insert(
                    "reasons".into(),
                    if truthy(reasons) { reasons.clone() } else { classify() },
                );
            }
            json!({"status":409,"content":Value::Object(content)})
        }
        "connect_request" => {
            let body = get(i, "body");
            let body = if body.is_object() { body.clone() } else { json!({}) };
            let record = get(i, "record");
            let record = if record.is_object() {
                Some(record.clone())
            } else {
                None
            };
            let host_id = get(&body, "host_id").clone();
            if truthy(&host_id) && record.is_none() {
                json!([false, 404, format!("主机不存在：{}", py_str(&host_id))])
            } else {
                let host = if truthy(get(&body, "host")) {
                    get(&body, "host").clone()
                } else {
                    record.as_ref().map(|r| get(r, "host").clone()).unwrap_or(Value::Null)
                };
                let username = if truthy(get(&body, "username")) {
                    get(&body, "username").clone()
                } else if let Some(r) = &record {
                    get(r, "username").clone()
                } else {
                    json!("root")
                };
                let mut port = get(&body, "port").clone();
                if !truthy(&port) {
                    port = record
                        .as_ref()
                        .map(|r| get(r, "port").clone())
                        .unwrap_or(Value::Null);
                }
                if !truthy(&port) {
                    port = json!(22);
                }
                let mut key_path = get(&body, "key_path").clone();
                if !truthy(&key_path) {
                    key_path = record
                        .as_ref()
                        .map(|r| get(r, "key_path").clone())
                        .unwrap_or(Value::Null);
                }
                if !truthy(&host) || !truthy(&username) {
                    json!([false, 400, "host 与 username 必填（或提供 host_id）"])
                } else if truthy(get(&body, "host")) && truthy(get(i, "blocked")) {
                    json!([false, 400, format!("主机被拒绝：{}", py_str(get(i, "reason")))])
                } else {
                    json!([true, {"host":host,"username":username,"port":port,
                                   "key_path":key_path,"host_id":host_id}])
                }
            }
        }
        "connect_error" => match get(i, "kind").as_str() {
            Some("FileNotFound") => {
                json!([400, format!("密钥文件不存在：{}", py_str(get(i, "sanitized")))])
            }
            Some("Auth") => json!([401, "SSH 认证失败：用户名或密码/密钥不正确"]),
            _ => json!([502, format!("SSH 连接失败：{}", py_str(get(i, "sanitized")))]),
        },
        "instance_password_decision" => {
            if truthy(get(i, "fixed_present")) || truthy(get(i, "stored_present")) {
                json!([true])
            } else {
                json!([false, 400, "未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有保存的 root 密码，无法自动登录；请在连接表单里手动输入密码"])
            }
        }
        "instance_attempts" => {
            let recorded = get(i, "recorded_port").clone();
            let mut auth_failed = false;
            let mut last: Option<String> = None;
            let mut result: Option<Value> = None;
            if let Some(results) = get(i, "results").as_array() {
                for r in results {
                    if !r.is_object() {
                        continue;
                    }
                    match get(r, "outcome").as_str() {
                        Some("host_key") => {
                            result = Some(json!([409, "host_key", get(r, "port")]));
                            break;
                        }
                        Some("auth") => {
                            auth_failed = true;
                            last = Some("SSH 认证失败：root 密码不正确".into());
                        }
                        Some("ssh_error") => {
                            last = Some(format!(
                                "SSH 连接失败：{}",
                                py_str(get(r, "error"))
                            ));
                        }
                        Some("success") => {
                            result = Some(json!([true, get(r, "port"),
                                recorded != *get(r, "port")]));
                            break;
                        }
                        _ => {}
                    }
                }
            }
            match result {
                Some(v) => v,
                None => {
                    let (status, mut msg) = if auth_failed {
                        (401, last.unwrap_or_else(|| "SSH 认证失败".into()))
                    } else {
                        (502, last.unwrap_or_else(|| "SSH 连接失败".into()))
                    };
                    if recorded.is_null() {
                        msg += "；未记录 SSH 端口（已试公开默认端口与 22），若该机改过自定义端口，请在实例详情设置 SSH 端口后重试";
                    }
                    json!([status, msg])
                }
            }
        }
        "parse_console_command" => parse_console(get(i, "text")),
        "console_key_path" => {
            let env = get(i, "env_value");
            let pubkey = if truthy(env) {
                py_str(env)
            } else {
                format!("{}/.ssh/id_rsa.pub", py_str(get(i, "home")))
            };
            let private = pubkey
                .strip_suffix(".pub")
                .map(|s| s.to_string())
                .unwrap_or(pubkey);
            if truthy(get(i, "exists")) {
                json!(private)
            } else {
                Value::Null
            }
        }
        "console_key_candidates" => {
            let mut cands: Vec<String> = Vec::new();
            if truthy(get(i, "resolved")) {
                cands.push(py_str(get(i, "resolved")));
            }
            cands.push(format!("{}/.ssh/id_ed25519", py_str(get(i, "home"))));
            cands.push(format!("{}/.ssh/id_rsa", py_str(get(i, "home"))));
            let existing: Vec<String> = get(i, "existing")
                .as_array()
                .map(|a| a.iter().map(py_str).collect())
                .unwrap_or_default();
            let mut seen: Vec<String> = Vec::new();
            let mut out: Vec<Value> = Vec::new();
            for c in cands {
                if seen.contains(&c) {
                    continue;
                }
                seen.push(c.clone());
                if existing.contains(&c) {
                    out.push(json!(c));
                }
            }
            Value::Array(out)
        }
        "console_error" => match get(i, "kind").as_str() {
            Some("parse") => {
                json!([400, format!("连接串无效：{}", py_str(get(i, "sanitized")))])
            }
            Some("auth") => json!([401, "串行控制台认证失败：服务端没有注册连接时那把 RSA 密钥对应的私钥（MBOT_CONSOLE_SSH_KEY_FILE 或 ~/.ssh/id_ed25519），请检查后重试"]),
            _ => json!([502, format!("串行控制台连接失败：{}", py_str(get(i, "sanitized")))]),
        },
        "session_access" => {
            if !truthy(get(i, "exists")) {
                json!([false, 404, "会话不存在"])
            } else if !truthy(get(i, "owned")) {
                json!([false, 403, "该会话属于其他用户"])
            } else if truthy(get(i, "closed")) {
                json!([false, 404, "会话不存在"])
            } else if get(i, "output").is_null() {
                json!([false, 404, "会话不存在"])
            } else {
                json!([true])
            }
        }
        "ws_decision" => {
            if !truthy(get(i, "auth_present")) {
                json!(4401)
            } else if !truthy(get(i, "origin_allowed")) {
                json!(4403)
            } else if !truthy(get(i, "entry_exists")) {
                json!(4404)
            } else if !truthy(get(i, "owned")) {
                json!(4403)
            } else {
                json!("accept")
            }
        }
        "ws_message_decision" => {
            let msg = get(i, "msg");
            let msg = if msg.is_object() { msg.clone() } else { json!({}) };
            match get(&msg, "type").as_str() {
                Some("input") => {
                    if truthy(get(&msg, "data")) {
                        json!(["send", get(&msg, "data")])
                    } else {
                        json!(["ignore"])
                    }
                }
                Some("resize") => {
                    let cols = if get(&msg, "cols").is_null() {
                        Some(80)
                    } else {
                        int_approx(get(&msg, "cols"))
                    };
                    let rows = if get(&msg, "rows").is_null() {
                        Some(24)
                    } else {
                        int_approx(get(&msg, "rows"))
                    };
                    match (cols, rows) {
                        (Some(c), Some(r)) => json!(["resize", c, r]),
                        _ => json!(["ignore"]),
                    }
                }
                Some("ping") => json!(["pong"]),
                _ => json!(["ignore"]),
            }
        }
        "ws_output_payload" => json!({"type":"output","data":get(i,"data_b64")}),
        "ws_closed_payload" => json!({"type":"closed","reason":"SSH 会话已断开"}),
        _ => return None,
    })
}

fn parse_console(text_v: &Value) -> Value {
    let text = match text_v.as_str() {
        Some(s) if !s.trim().is_empty() => s.to_string(),
        _ => return json!([false, "串行控制台连接命令为空"]),
    };
    // ProxyCommand='...' inner
    let inner = match text.find("ProxyCommand='") {
        Some(start) => {
            let rest = &text[start + "ProxyCommand='".len()..];
            match rest.find('\'') {
                Some(end) => rest[..end].to_string(),
                None => text.clone(),
            }
        }
        None => text.clone(),
    };
    // -p <digits>
    let mut port: i64 = 443;
    let chars: Vec<char> = inner.chars().collect();
    let mut idx = 0;
    while idx + 1 < chars.len() {
        if chars[idx] == '-' && chars[idx + 1] == 'p' {
            let mut j = idx + 2;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            let start = j;
            while j < chars.len() && chars[j].is_ascii_digit() {
                j += 1;
            }
            if j > start {
                port = chars[start..j]
                    .iter()
                    .collect::<String>()
                    .parse()
                    .unwrap_or(443);
                break;
            }
        }
        idx += 1;
    }
    // first user@host token: [^\s@]+@[^\s@]+
    let mut user_host: Option<(String, String)> = None;
    for token in inner.split_whitespace() {
        if let Some(at) = token.find('@') {
            let (u, h) = (&token[..at], &token[at + 1..]);
            if !u.is_empty() && !h.is_empty() && !h.contains('@') {
                user_host = Some((u.to_string(), h.to_string()));
                break;
            }
        }
    }
    let (user, host) = match user_host {
        Some(v) => v,
        None => {
            let head: String = text.chars().take(80).collect();
            return json!([false, format!("无法解析串行控制台连接命令：{}", head)]);
        }
    };
    if !valid_console_host(&host) {
        return json!([false, format!("不是 OCI 串行控制台主机：{}", host)]);
    }
    match find_ocid(&text) {
        Some(id) => json!([true, {"user":user,"host":host,"port":port,
                                  "instance_id":id}]),
        None => json!([false, "串行控制台连接命令里没有实例 OCID，无法直连；请用控制台弹窗里新获取的连接命令重试"]),
    }
}

fn valid_console_host(host: &str) -> bool {
    // ^instance-console\.[a-z0-9-]+\.oci\.oraclecloud\.com$
    let rest = match host.strip_prefix("instance-console.") {
        Some(r) => r,
        None => return false,
    };
    let mid = match rest.strip_suffix(".oci.oraclecloud.com") {
        Some(m) => m,
        None => return false,
    };
    !mid.is_empty()
        && mid
            .chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-')
}

fn find_ocid(text: &str) -> Option<String> {
    // ocid1\.instance\.oc1\.(?:[a-z0-9-]+\.)?[a-z0-9]+
    let prefix = "ocid1.instance.oc1.";
    let start = text.find(prefix)?;
    let rest = &text[start + prefix.len()..];
    let take = |s: &str, allow_dash: bool| -> usize {
        s.chars()
            .take_while(|c| {
                c.is_ascii_lowercase() || c.is_ascii_digit() || (allow_dash && *c == '-')
            })
            .map(|c| c.len_utf8())
            .sum()
    };
    // try region. segment first
    let seg_len = take(rest, true);
    if seg_len > 0 && rest[seg_len..].starts_with('.') {
        let after = &rest[seg_len + 1..];
        let id_len = take(after, false);
        if id_len > 0 {
            return Some(text[start..start + prefix.len() + seg_len + 1 + id_len].to_string());
        }
    }
    let id_len = take(rest, false);
    if id_len > 0 {
        return Some(text[start..start + prefix.len() + id_len].to_string());
    }
    None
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
    fn kwargs_key_missing() {
        let r = dispatch(
            "connect_kwargs",
            &json!({"host":"h","port":22,"username":"root",
                    "key_path":"/fake/key","key_exists":false,
                    "password_present":true}),
        )
        .unwrap();
        assert_eq!(r[0], false);
    }
    #[test]
    fn bad_host_pinned() {
        let r = dispatch(
            "bad_host_key_decision",
            &json!({"got_fp":"SHA256:AbC","pinned_fp":"abc",
                    "expected_fp":null,"console":false}),
        )
        .unwrap();
        assert_eq!(r, json!(["auto_replace_retry"]));
    }
    #[test]
    fn parse_console_ok() {
        let r = dispatch(
            "parse_console_command",
            &json!({"text":"ssh -p 443 ocid1.instance.oc1.ap-singapore-1.fake123@instance-console.ap-singapore-1.oci.oraclecloud.com"}),
        )
        .unwrap();
        assert_eq!(r[0], true);
        assert_eq!(r[1]["port"], 443);
    }
    #[test]
    fn attempts_auth_suffix() {
        let r = dispatch(
            "instance_attempts",
            &json!({"results":[{"port":16789,"outcome":"auth"}],
                    "recorded_port":null}),
        )
        .unwrap();
        assert_eq!(r[0], 401);
        assert!(r[1].as_str().unwrap().contains("未记录 SSH 端口"));
    }
}
