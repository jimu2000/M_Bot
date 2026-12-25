//! Batch107 pure-logic core: tgbot/handlers_menu (VERSION 3.55, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time is an input, password is presence/length/classes only.
use serde_json::{json, Map, Value};
use std::io::Read;

const BOT_COMMANDS: [(&str, &str); 17] = [
    ("start", "开始使用"), ("help", "查看帮助"), ("oracle", "Oracle 菜单"),
    ("instances", "实例列表"), ("lang", "切换语言"), ("bark", "Bark 通知"),
    ("rescue", "救援工具"), ("domain", "域名管理"), ("oci", "上传 OCI 配置"),
    ("command", "远程命令"), ("pubkey", "SSH 公钥"), ("uploadapi", "上传 API 配置"),
    ("oproxy", "代理设置"), ("clearlock", "清除登录锁定"),
    ("raninfo", "重置管理员密码"), ("me", "我的信息"), ("admin", "管理菜单"),
];
const SKIPPED: [&str; 8] = ["cancel", "confirm", "back", "menu",
    "status", "version", "restart", "upgrade"];
const PASSWORD_LENGTH: i64 = 20;
const PASSWORD_TTL: f64 = 86400.0;
const UPLOAD_MAX: usize = 65536;
const PENDING_TTL: f64 = 600.0;
const DEFAULT_PASSWORD_FILE: &str = "~/.mbot-admin-password";
const DEFAULT_CONFIG_PATH: &str = "~/oci_config";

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
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    format!("{}", f as i64)
                } else { format!("{}", f) }
            } else { n.to_string() }
        }
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => n.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_json(v: Option<f64>) -> Value {
    match v {
        None => Value::Null,
        Some(f) if f.fract() == 0.0 && f.abs() < 9e15 => json!(f as i64),
        Some(f) => json!(f),
    }
}
fn stage(inp: &Value) -> String { ss(get(inp, "error_stage")) }
fn err_text(inp: &Value, default: &str) -> String {
    let e = ss(get(inp, "error"));
    if e.is_empty() { default.into() } else { e }
}
fn btn(text: &str, data: &str) -> Value {
    json!({"text": text, "callback_data": data})
}
fn cancel_kb() -> Value { json!([[btn("取消", "x")]]) }
fn char_len(t: &str) -> usize { t.chars().count() }

fn handlers_menu_constants(_inp: &Value) -> Value {
    json!({"ok": true,
        "bot_commands": BOT_COMMANDS.iter()
            .map(|(c, d)| json!({"command": c, "description": d}))
            .collect::<Vec<_>>(),
        "bot_command_count": 17,
        "skipped_commands": SKIPPED,
        "skipped_count": 8,
        "password_length": PASSWORD_LENGTH,
        "password_ttl": 86400,
        "reset_action": "resetadminpw",
        "upload_max": 65536,
        "pending_ttl": 600})
}

fn menu_reply(inp: &Value) -> Value {
    let markup = get(inp, "markup");
    json!({"ok": true, "calls": ["menu_tracker_reply"],
        "text": ss(get(inp, "text")),
        "keyboard": if markup.is_array() { markup.clone() } else { json!([]) },
        "parse_mode": if truthy(get(inp, "parse")) {
            get(inp, "parse").clone() } else { Value::Null }})
}

fn pop_keys(state: &Value, keys: &[&str]) -> (Map<String, Value>, Vec<Value>) {
    let mut st = dict(state);
    let mut popped = Vec::new();
    for k in keys {
        if st.remove(*k).is_some() { popped.push(json!(k)); }
    }
    (st, popped)
}

fn clear_oci_pending(inp: &Value) -> Value {
    let (st, popped) = pop_keys(get(inp, "state"),
                                 &["oci_awaiting", "oci_pending"]);
    json!({"ok": true, "calls": ["clear_oci_pending"],
           "popped": popped, "state": st})
}

fn oci_command(inp: &Value) -> Value {
    let (mut st, popped) = pop_keys(get(inp, "state"),
        &["ua_awaiting", "ua_pending", "pending_input"]);
    st.insert("oci_awaiting".into(), json!(true));
    let path = ss(get(inp, "config_path"));
    let path = if path.is_empty() { DEFAULT_CONFIG_PATH.into() } else { path };
    let text = format!("📤 请发送 OCI 配置文件（.ini/.txt/.conf），或直接粘贴配置文本。\n\
        支持 R-Bot 多 profile 格式，每个 profile 需包含五键：user、fingerprint、tenancy、region、key_file；也支持 [cloudflare] 段。\n\
        配置将写入 {}；key_file 指向的私钥需先以 root 身份通过 scp 上传到服务器。\n\
        也可以使用 /uploadapi 上传。", path);
    json!({"ok": true, "calls": ["oci_command"], "popped": popped,
           "state": st, "text": text, "keyboard": cancel_kb()})
}

fn profiles_of(prepared: &Value) -> Vec<Value> {
    for key in ["profiles", "new", "new_profiles"] {
        if let Some(a) = get(prepared, key).as_array() { return a.clone(); }
    }
    Vec::new()
}
fn profile_name(p: &Value) -> String {
    let n = ss(get(p, "profile"));
    let n = if n.is_empty() { ss(get(p, "name")) } else { n };
    if n.is_empty() { "?".into() } else { n }
}
fn skipped_text(skipped: &Value) -> String {
    list(skipped).iter().map(|item| {
        if item.is_object() {
            let n = ss(get(item, "profile"));
            let n = if n.is_empty() { ss(get(item, "name")) } else { n };
            let n = if n.is_empty() { ss(get(item, "reason")) } else { n };
            if n.is_empty() { "?".into() } else { n }
        } else { ss(item) }
    }).collect::<Vec<_>>().join("、")
}

fn handle_oci_text(inp: &Value) -> Value {
    let text = ss(get(inp, "text"));
    let state = get(inp, "state").clone();
    let state = if state.is_object() { state } else { json!({}) };
    if char_len(&text) > UPLOAD_MAX {
        return json!({"ok": true, "calls": [],
            "text": "❌ 配置文本过长（上限 65536 字符）。",
            "keyboard": cancel_kb(), "pending": null, "state": state});
    }
    let parsed = get(inp, "parsed");
    let prepared = get(inp, "prepared");
    let mut perr = ss(get(parsed, "error"));
    if perr.is_empty() && stage(inp) == "value" {
        perr = err_text(inp, "");
    }
    if !perr.is_empty() {
        return json!({"ok": true, "calls": [],
            "text": format!("❌ 配置解析失败：{}", perr),
            "keyboard": cancel_kb(), "pending": null, "state": state});
    }
    let qerr = ss(get(prepared, "error"));
    if !qerr.is_empty() {
        return json!({"ok": true, "calls": [],
            "text": format!("❌ 配置准备失败：{}", qerr),
            "keyboard": cancel_kb(), "pending": null, "state": state});
    }
    let profiles = profiles_of(prepared);
    let cloudflare = truthy(get(prepared, "cloudflare"))
        || truthy(get(parsed, "cloudflare"))
        || truthy(get(inp, "cloudflare"));
    let cf_exists = truthy(get(inp, "cf_exists"));
    let skipped = if get(prepared, "skipped").is_null() {
        get(inp, "skipped").clone()
    } else { get(prepared, "skipped").clone() };
    if profiles.is_empty() && !(cloudflare && !cf_exists) {
        let (st, _) = pop_keys(&state, &["oci_awaiting", "oci_pending"]);
        let mut warn = "⚠️ 没有可导入的新 profile。".to_string();
        let sk = skipped_text(&skipped);
        if !sk.is_empty() {
            warn += &format!("\n已跳过（已存在或需改名）：{}", sk);
        }
        if cloudflare && cf_exists {
            warn += "\nCloudflare 配置已存在，不覆盖。";
        }
        return json!({"ok": true, "calls": ["clear_oci_pending"],
            "text": warn, "keyboard": [], "pending": null, "state": st});
    }
    let pending = json!({"kind": "oci", "profiles": profiles,
        "cloudflare": cloudflare,
        "created_at": num_json(num(get(inp, "now")))});
    let mut st = dict(&state);
    st.insert("oci_pending".into(), pending.clone());
    let profiles = profiles_of(prepared);
    let mut lines = vec![format!("确认导入 {} 个 profile：", profiles.len())];
    for p in &profiles {
        let mut region = ss(get(p, "region"));
        if region.is_empty() {
            region = ss(get(get(p, "fields"), "region"));
        }
        lines.push(format!("• {}{}", profile_name(p),
            if region.is_empty() { String::new() }
            else { format!("（{}）", region) }));
    }
    if cloudflare {
        lines.push(if cf_exists {
            "Cloudflare 配置已存在，不覆盖。".into()
        } else { "同时保存 Cloudflare 配置。".into() });
    }
    let sk = skipped_text(&skipped);
    if !sk.is_empty() { lines.push(format!("已跳过：{}", sk)); }
    json!({"ok": true, "calls": ["store_oci_pending"],
        "text": lines.join("\n"),
        "keyboard": [[btn("确认导入", "oci:confirm")], [btn("取消", "x")]],
        "pending": pending, "state": st})
}

fn oci_callback(inp: &Value) -> Value {
    let mut data = ss(get(inp, "query_data"));
    if data.is_empty() { data = ss(get(inp, "data")); }
    let state = get(inp, "state").clone();
    let state = if state.is_object() { state } else { json!({}) };
    if data != "oci:confirm" {
        return json!({"ok": true, "calls": ["query_answer"],
            "text": "参数错误。", "keyboard": [],
            "pending": get(inp, "pending").clone(), "state": state});
    }
    let pending = get(inp, "pending");
    if !pending.is_object() || dict(pending).is_empty() {
        return json!({"ok": true, "calls": ["query_answer"],
            "text": "操作已过期，请重新发送配置。", "keyboard": [],
            "pending": null, "state": state});
    }
    let created = num(get(pending, "created_at"));
    let now = num(get(inp, "now"));
    if let (Some(c), Some(n)) = (created, now) {
        if n - c > PENDING_TTL {
            let (st, _) = pop_keys(&state, &["oci_awaiting", "oci_pending"]);
            return json!({"ok": true,
                "calls": ["query_answer", "clear_oci_pending"],
                "text": "操作已过期（超过 10 分钟），请重新发送配置。",
                "keyboard": [], "pending": null, "state": st});
        }
    }
    let profiles = list(get(pending, "profiles"));
    let cloudflare = truthy(get(pending, "cloudflare"));
    if profiles.is_empty() && !cloudflare {
        return json!({"ok": true, "calls": ["query_answer"],
            "text": "操作已过期，请重新发送配置。", "keyboard": [],
            "pending": null, "state": state});
    }
    let stg = stage(inp);
    let mut calls = vec!["query_answer"];
    if !profiles.is_empty() { calls.push("commit_profiles"); }
    if ["value", "os", "other"].contains(&stg.as_str())
        && !profiles.is_empty() {
        return json!({"ok": true, "calls": calls,
            "text": format!("❌ 配置写入失败：{}", err_text(inp, "操作失败")),
            "keyboard": [], "pending": pending.clone(), "state": state});
    }
    if cloudflare { calls.push("commit_cf"); }
    if stg == "cf" && cloudflare {
        return json!({"ok": true, "calls": calls,
            "text": format!("❌ Cloudflare 配置保存失败：{}",
                            err_text(inp, "操作失败")),
            "keyboard": [], "pending": pending.clone(), "state": state});
    }
    if !profiles.is_empty() { calls.push("add_compartments"); }
    let (st, _) = pop_keys(&state, &["oci_awaiting", "oci_pending"]);
    calls.push("clear_oci_pending");
    let results = get(inp, "results");
    let (names, count): (Vec<String>, usize) = if results.is_array() {
        let r = list(results);
        (r.iter().map(profile_name).collect(), r.len())
    } else {
        (profiles.iter().map(profile_name).collect(), profiles.len())
    };
    let mut lines = vec![format!("✅ 已导入 {} 个 profile{}",
        count,
        if names.is_empty() { "。".into() }
        else { format!("：{}", names.join("、")) })];
    let cf_saved = get(inp, "cf_saved");
    if cf_saved.as_bool() == Some(true) || ss(cf_saved) == "saved" {
        lines.push("Cloudflare 配置已保存。".into());
    } else if ss(cf_saved) == "exists" {
        lines.push("Cloudflare 配置已存在，未覆盖。".into());
    }
    let added = get(inp, "added_vars");
    let mut var_names: Vec<String> = if added.is_object() {
        dict(added).keys().cloned().collect()
    } else {
        list(added).iter().map(ss).collect()
    };
    var_names.sort();
    if stg == "compartments" {
        lines.push(format!("⚠️ 区间变量写入失败：{}",
                           err_text(inp, "操作失败")));
    } else if !var_names.is_empty() {
        lines.push(format!("已写入区间变量：{}", var_names.join("、")));
    }
    lines.push("重启后生效。".into());
    json!({"ok": true, "calls": calls, "text": lines.join("\n"),
           "keyboard": [], "pending": null, "state": st})
}

fn handle_oci_document(inp: &Value) -> Value {
    let state = get(inp, "state");
    let state_v = if state.is_object() { state.clone() } else { json!({}) };
    let silent = json!({"ok": true, "calls": [], "silent": true,
        "text": "", "keyboard": [], "pending": null, "state": state_v});
    if !truthy(get(state, "oci_awaiting"))
        || truthy(get(state, "ua_awaiting")) {
        return silent;
    }
    let doc = get(inp, "document");
    if !doc.is_object() { return silent; }
    let mut name = ss(get(doc, "file_name"));
    if name.is_empty() { name = ss(get(doc, "name")); }
    let name = name.to_lowercase();
    if !name.is_empty()
        && !(name.ends_with(".txt") || name.ends_with(".conf")
             || name.ends_with(".ini")) {
        return json!({"ok": true, "calls": [], "silent": false,
            "text": "❌ 只支持 .txt/.conf/.ini 配置文件。",
            "keyboard": cancel_kb(), "pending": null, "state": state_v});
    }
    let size = if get(doc, "file_size").is_null() {
        num(get(doc, "size"))
    } else { num(get(doc, "file_size")) };
    let raw = get(inp, "raw");
    let mut raw_len = num(get(inp, "raw_len"));
    if raw_len.is_none() {
        raw_len = match raw {
            Value::String(t) => Some(char_len(t) as f64),
            Value::Array(a) => Some(a.len() as f64),
            _ => None,
        };
    }
    if size.map(|v| v > UPLOAD_MAX as f64).unwrap_or(false)
        || raw_len.map(|v| v > UPLOAD_MAX as f64).unwrap_or(false) {
        return json!({"ok": true, "calls": [], "silent": false,
            "text": "❌ 配置文件过大（上限 65536 字节）。",
            "keyboard": cancel_kb(), "pending": null, "state": state_v});
    }
    if ["decode", "download", "os", "other"].contains(&stage(inp).as_str()) {
        return json!({"ok": true, "calls": [], "silent": false,
            "text": format!("❌ 文件读取失败：{}", err_text(inp, "操作失败")),
            "keyboard": cancel_kb(), "pending": null, "state": state_v});
    }
    let mut sub = dict(inp);
    sub.insert("text".into(), if raw.is_string() {
        raw.clone()
    } else { json!(ss(get(inp, "text"))) });
    let mut out = handle_oci_text(&Value::Object(sub));
    if let Some(o) = out.as_object_mut() {
        o.insert("silent".into(), json!(false));
        let mut calls = vec![json!("download_document"), json!("decode_utf8")];
        calls.extend(list(o.get("calls").unwrap_or(&Value::Null)));
        o.insert("calls".into(), Value::Array(calls));
    }
    out
}

fn handle_oci_text_input(inp: &Value) -> Value {
    let state = get(inp, "state");
    let state_v = if state.is_object() { state.clone() } else { json!({}) };
    if truthy(get(state, "pending_input"))
        || truthy(get(state, "ua_awaiting"))
        || truthy(get(state, "bind_domain_zone"))
        || !truthy(get(state, "oci_awaiting")) {
        return json!({"ok": true, "calls": [], "silent": true, "text": "",
            "keyboard": [], "pending": null, "state": state_v});
    }
    let mut sub = dict(inp);
    let mut text = ss(get(inp, "text"));
    if text.is_empty() { text = ss(get(inp, "message_text")); }
    sub.insert("text".into(), json!(text));
    let mut out = handle_oci_text(&Value::Object(sub));
    if let Some(o) = out.as_object_mut() {
        o.insert("silent".into(), json!(false));
    }
    out
}

fn clear_lockout(inp: &Value) -> Value {
    if stage(inp) == "runtime" {
        return json!({"ok": false, "calls": ["restart_web"],
            "raised": "runtime", "text": "",
            "error": err_text(inp, "restart failed")});
    }
    json!({"ok": true, "calls": ["restart_web"],
           "text": "✅ Web 面板已重启，登录锁定已清除。"})
}

fn clearlock_command(inp: &Value) -> Value {
    let progress = "正在重启 Web 面板…";
    if stage(inp) == "runtime" {
        return json!({"ok": true,
            "calls": ["reply_progress", "restart_web"],
            "progress_text": progress,
            "text": format!("❌ 重启失败：{}",
                            err_text(inp, "restart failed"))});
    }
    let result = ss(get(inp, "result"));
    json!({"ok": true, "calls": ["reply_progress", "restart_web"],
        "progress_text": progress,
        "text": if result.is_empty() {
            "✅ Web 面板已重启，登录锁定已清除。".into()
        } else { result }})
}

fn generate_password_shape(inp: &Value) -> Value {
    let length = num(get(inp, "length"))
        .filter(|v| *v > 0.0).map(|v| v as i64)
        .unwrap_or(PASSWORD_LENGTH);
    let choices = list(get(inp, "choices"));
    let mut attempts = 0i64;
    for choice in &choices {
        attempts += 1;
        if truthy(get(choice, "has_letter"))
            && truthy(get(choice, "has_digit")) {
            let clen = num(get(choice, "length"))
                .map(|v| v as i64).unwrap_or(length);
            return json!({"ok": true, "length": clen,
                "has_letter": true, "has_digit": true,
                "attempts": attempts,
                "alphabet": "ascii_letters+digits",
                "password_present": true});
        }
    }
    json!({"ok": true, "length": length, "has_letter": true,
        "has_digit": true, "attempts": attempts + 1,
        "alphabet": "ascii_letters+digits", "password_present": true})
}

fn reset_admin_password(inp: &Value) -> Value {
    let pw_file = ss(get(inp, "password_file"));
    let pw_file = if pw_file.is_empty() {
        DEFAULT_PASSWORD_FILE.into() } else { pw_file };
    let admin = ss(get(inp, "admin"));
    let admin = if admin.is_empty() { "admin".into() } else { admin };
    let calls = ["generate_password", "hash_password", "update_env",
                 "makedirs_700", "mkstemp_.mbot-pw-", "write_newline"];
    let stg = stage(inp);
    if ["os", "other", "value"].contains(&stg.as_str()) {
        let mut c: Vec<Value> = calls.iter().map(|x| json!(x)).collect();
        c.push(json!("unlink_tmp"));
        return json!({"ok": false, "calls": c, "raised": stg,
            "file": pw_file, "admin": admin, "password_present": true,
            "error": err_text(inp, "write failed")});
    }
    let mut c: Vec<Value> = calls.iter().map(|x| json!(x)).collect();
    c.push(json!("replace"));
    c.push(json!("chmod_600"));
    let mut env_keys: Vec<String> =
        dict(get(inp, "env")).keys().cloned().collect();
    env_keys.sort();
    json!({"ok": true, "calls": c, "file": pw_file, "admin": admin,
        "password_present": true, "password_length": PASSWORD_LENGTH,
        "hash_present": true, "env_keys": env_keys})
}

fn password_expired(inp: &Value) -> Value {
    let ttl = num(get(inp, "ttl")).filter(|v| *v > 0.0)
        .unwrap_or(PASSWORD_TTL);
    let mtime = num(get(inp, "mtime"));
    let now = num(get(inp, "now"));
    let path = ss(get(inp, "path"));
    let path = if path.is_empty() {
        DEFAULT_PASSWORD_FILE.into() } else { path };
    if mtime.is_none() || ["os", "other"].contains(&stage(inp).as_str()) {
        return json!({"ok": true, "path": path,
                      "ttl": num_json(Some(ttl)), "expired": true});
    }
    let age = now.unwrap_or(0.0) - mtime.unwrap();
    json!({"ok": true, "path": path, "ttl": num_json(Some(ttl)),
           "age": num_json(Some(age)), "expired": age > ttl})
}

fn prune_password_file(inp: &Value) -> Value {
    if !truthy(get(inp, "expired")) {
        return json!({"ok": true, "calls": [], "logs": [],
                      "removed": false});
    }
    let stg = stage(inp);
    if stg == "file_not_found" {
        return json!({"ok": true, "calls": ["unlink"], "logs": [],
                      "removed": false});
    }
    if stg == "os" || stg == "other" {
        return json!({"ok": true, "calls": ["unlink"],
            "logs": [format!("warning: prune password failed: {}",
                             err_text(inp, "操作失败"))],
            "removed": false});
    }
    json!({"ok": true, "calls": ["unlink"],
        "logs": ["info: expired password file removed"], "removed": true})
}

fn discard_password_file(inp: &Value) -> Value {
    let stg = stage(inp);
    if ["file_not_found", "os", "other"].contains(&stg.as_str()) {
        return json!({"ok": true, "calls": ["unlink"], "logs": [],
                      "removed": false});
    }
    json!({"ok": true, "calls": ["unlink"],
        "logs": ["info: password file discarded"], "removed": true})
}

fn read_password_once(inp: &Value) -> Value {
    if truthy(get(inp, "expired")) {
        return json!({"ok": true, "calls": ["prune_password"],
                      "present": false, "value": null});
    }
    if ["os", "other", "decode"].contains(&stage(inp).as_str()) {
        return json!({"ok": true, "calls": ["read_password"],
                      "present": false, "value": null});
    }
    let present = truthy(get(inp, "content_present"));
    json!({"ok": true, "calls": ["read_password", "discard_password"],
        "present": present,
        "value": if present { json!("<present>") } else { Value::Null }})
}

fn expire_password_job(inp: &Value) -> Value {
    let data = get(inp, "data");
    let mut path = ss(get(data, "path"));
    if path.is_empty() { path = ss(get(inp, "path")); }
    if path.is_empty() {
        return json!({"ok": true, "calls": [], "logs": [],
                      "removed": false});
    }
    if num(get(inp, "mtime")).is_none()
        && ["os", "other"].contains(&stage(inp).as_str()) {
        return json!({"ok": true, "calls": [], "logs": [],
                      "removed": false});
    }
    if let (Some(c), Some(n)) =
        (num(get(data, "created")), num(get(inp, "now"))) {
        if (n - c).abs() > 5.0 {
            return json!({"ok": true, "calls": [], "logs": [],
                          "removed": false});
        }
    }
    if stage(inp) == "unlink_os" {
        return json!({"ok": true, "calls": ["unlink"],
            "logs": [format!("warning: expire password failed: {}",
                             err_text(inp, "操作失败"))],
            "removed": false});
    }
    json!({"ok": true, "calls": ["unlink"],
        "logs": ["info: password file expired and removed"],
        "removed": true})
}

fn raninfo_command(inp: &Value) -> Value {
    let target = ss(get(inp, "admin"));
    let target = if target.is_empty() { "admin".into() } else { target };
    let callback = ss(get(inp, "callback"));
    let callback = if callback.is_empty() {
        "confirm:resetadminpw:0".into() } else { callback };
    let text = format!("⚠️ 确认重置管理员密码？\n\
        当前会话将失效，需要重新登录。\n\
        新密码将写入服务器文件，可通过 SSH 执行 cat 查看，24 小时后自动删除；取回后请立即修改。\n\
        管理员帐号：{}", target);
    json!({"ok": true, "calls": ["prune_password", "register_confirm"],
        "register": {"action": "resetadminpw", "target": "0"},
        "target": target, "text": text,
        "keyboard": [[btn("确认重置", &callback)], [btn("取消", "x")]]})
}

fn execute_reset_admin(inp: &Value) -> Value {
    let info = get(inp, "info");
    let mut pw_file = ss(get(info, "file"));
    if pw_file.is_empty() { pw_file = ss(get(info, "path")); }
    if pw_file.is_empty() { pw_file = ss(get(inp, "password_file")); }
    if pw_file.is_empty() { pw_file = DEFAULT_PASSWORD_FILE.into(); }
    let mut admin = ss(get(info, "admin"));
    if admin.is_empty() { admin = ss(get(info, "account")); }
    if admin.is_empty() { admin = ss(get(inp, "admin")); }
    if admin.is_empty() { admin = "admin".into(); }
    let stg = stage(inp);
    if stg == "os" || stg == "runtime" {
        return json!({"ok": true, "calls": ["reset_password"], "logs": [],
            "text": format!("❌ 密码重置失败，旧密码保持不变：{}",
                            err_text(inp, "操作失败")),
            "file": pw_file, "admin": admin});
    }
    let job = json!({"run_once_in": 86400, "name": "expire_admin_password",
        "data": {"path": pw_file,
                 "created": num_json(num(get(inp, "now")))}});
    let mut calls = vec!["reset_password", "schedule_expire_job"];
    let mut logs: Vec<Value> = Vec::new();
    if stg == "job" {
        logs.push(json!(format!(
            "warning: schedule expire job failed: {}",
            err_text(inp, "操作失败"))));
    }
    calls.push("notify");
    if stg == "notify" {
        logs.push(json!(format!("error: notify failed: {}",
                                err_text(inp, "操作失败"))));
        return json!({"ok": true, "calls": calls, "logs": logs,
            "job": job,
            "text": "⚠️ 密码已重置，但通知发送失败，Web 面板未重启。",
            "file": pw_file, "admin": admin});
    }
    let notify_text = format!("✅ 管理员密码已重置。\n帐号：{}\n\
        密码文件：`{}`（权限 0600）\n\
        通过 SSH 执行 `cat {}` 取回，取回后文件即删除（retrieved）。",
        admin, pw_file, pw_file);
    calls.push("restart_web");
    if stg == "restart" {
        return json!({"ok": true, "calls": calls, "logs": logs,
            "job": job, "notify_text": notify_text,
            "parse_mode": "Markdown",
            "text": format!("⚠️ 密码已重置，但 Web 面板重启失败：{}",
                            err_text(inp, "操作失败")),
            "file": pw_file, "admin": admin});
    }
    json!({"ok": true, "calls": calls, "logs": logs, "job": job,
        "notify_text": notify_text, "parse_mode": "Markdown",
        "text": "✅ 管理员密码已重置，Web 面板已重启生效。",
        "file": pw_file, "admin": admin})
}

fn raninfo_callback(inp: &Value) -> Value {
    let discarded = truthy(get(inp, "discarded"));
    let via = if truthy(get(inp, "query")) { "edit" } else { "reply" };
    json!({"ok": true,
        "calls": ["query_answer", "discard_password", via],
        "text": if discarded { "✅ 密码文件已删除（阅后即焚）。" }
                else { "ℹ️ 密码文件不存在。" },
        "via": via, "discarded": discarded})
}

fn read_version(inp: &Value) -> Value {
    let content = ss(get(inp, "content")).trim().to_string();
    if ["os", "other"].contains(&stage(inp).as_str()) || content.is_empty() {
        return json!({"ok": true, "version": "未知"});
    }
    json!({"ok": true, "version": content})
}

fn inst_state(inst: &Value) -> String {
    let mut st = ss(get(inst, "state"));
    if st.is_empty() { st = ss(get(inst, "lifecycle_state")); }
    if st.is_empty() { st = ss(get(inst, "lifecycle-state")); }
    st
}

fn count_running(inp: &Value) -> Value {
    let instances = list(get(inp, "instances"));
    json!({"ok": true,
        "running": instances.iter()
            .filter(|i| inst_state(i) == "RUNNING").count(),
        "total": instances.len()})
}

fn me_command(inp: &Value) -> Value {
    let user = get(inp, "user");
    let version = ss(get(inp, "version")).trim().to_string();
    let profiles = list(get(inp, "profiles"));
    let counts = get(inp, "counts");
    let labels: Vec<String> = profiles.iter().map(|p| {
        let mut l = ss(get(p, "label"));
        if l.is_empty() { l = ss(get(p, "profile")); }
        if l.is_empty() { l = ss(get(p, "name")); }
        if l.is_empty() { "?".into() } else { l }
    }).collect();
    let username = ss(get(user, "username"));
    let uid = ss(get(user, "id"));
    let mut lines = vec![
        format!("版本：{}", if !version.is_empty() && version != "未知" {
            format!("v{}", version) } else { "未知".into() }),
        format!("ID：{}", if uid.is_empty() { "?".into() } else { uid }),
        format!("用户名：{}", if username.is_empty() {
            "未设置".into() } else { format!("@{}", username) }),
        format!("账号数：{}", profiles.len()),
    ];
    if !labels.is_empty() {
        lines.push(format!("账号：{}", labels.join("、")));
    }
    for label in &labels {
        let entry = get(counts, label);
        if entry.is_object() && truthy(get(entry, "error")) {
            lines.push(format!("{}：查询失败（{}）", label,
                               ss(get(entry, "error"))));
        } else if entry.is_object() {
            lines.push(format!("{}：RUNNING {}", label,
                num(get(entry, "running")).unwrap_or(0.0) as i64));
        } else if !entry.is_null() {
            lines.push(format!("{}：RUNNING {}", label,
                num(entry).unwrap_or(0.0) as i64));
        }
    }
    json!({"ok": true, "calls": ["reply"], "text": lines.join("\n"),
           "labels": labels, "account_count": profiles.len()})
}

fn admin_keyboard(_inp: &Value) -> Value {
    json!({"ok": true, "keyboard": [
        [btn("状态", "admin:status"), btn("版本", "admin:version")],
        [btn("重启 Web 面板", "admin:restart-web")],
        [btn("重启机器人", "admin:restart-bot")],
        [btn("取消", "x")]]})
}

fn menu_confirm_keyboard(inp: &Value) -> Value {
    let text = ss(get(inp, "text"));
    json!({"ok": true, "keyboard": [
        [btn(if text.is_empty() { "确认" } else { &text },
             &ss(get(inp, "data")))],
        [btn("取消", "x")]]})
}

fn admin_command(inp: &Value) -> Value {
    json!({"ok": true, "calls": ["reply"], "text": "🛠 管理菜单",
           "keyboard": get(&admin_keyboard(inp), "keyboard").clone()})
}

fn admin_callback(inp: &Value) -> Value {
    let data = ss(get(inp, "data"));
    let version = ss(get(inp, "version")).trim().to_string();
    let version = if version.is_empty() { "未知".into() } else { version };
    let kb = get(&admin_keyboard(inp), "keyboard").clone();
    match data.as_str() {
        "admin:status" => {
            let web = ss(get(inp, "web_state"));
            let bot = ss(get(inp, "bot_state"));
            json!({"ok": true, "calls": ["query_answer"],
                "text": format!("版本：{}\nWeb 面板：{}\n机器人：{}",
                    version,
                    if web.is_empty() { "unknown".into() } else { web },
                    if bot.is_empty() { "unknown".into() } else { bot }),
                "keyboard": kb})
        }
        "admin:version" => json!({"ok": true, "calls": ["query_answer"],
            "text": format!("当前版本：{}", version), "keyboard": kb}),
        "admin:restart-web" => json!({"ok": true,
            "calls": ["query_answer"], "text": "⚠️ 确认重启 Web 面板？",
            "keyboard": get(&menu_confirm_keyboard(
                &json!({"data": "admin:confirm-web", "text": "确认重启"})),
                "keyboard").clone()}),
        "admin:restart-bot" => json!({"ok": true,
            "calls": ["query_answer"], "text": "⚠️ 确认重启机器人？",
            "keyboard": get(&menu_confirm_keyboard(
                &json!({"data": "admin:confirm-bot", "text": "确认重启"})),
                "keyboard").clone()}),
        "admin:confirm-web" => {
            if stage(inp) == "runtime" {
                json!({"ok": true,
                    "calls": ["query_answer", "restart_web"],
                    "progress_text": "正在重启 Web 面板…",
                    "text": format!("❌ 重启失败：{}",
                                    err_text(inp, "restart failed")),
                    "keyboard": kb})
            } else {
                json!({"ok": true,
                    "calls": ["query_answer", "restart_web"],
                    "progress_text": "正在重启 Web 面板…",
                    "text": "✅ Web 面板已重启。", "keyboard": kb})
            }
        }
        "admin:confirm-bot" => {
            if stage(inp) == "runtime" {
                json!({"ok": true,
                    "calls": ["query_answer", "reply_progress",
                              "restart_bot"],
                    "progress_text": "正在重启机器人…",
                    "text": format!("❌ 重启失败：{}",
                                    err_text(inp, "restart failed")),
                    "keyboard": kb})
            } else {
                json!({"ok": true,
                    "calls": ["query_answer", "reply_progress",
                              "restart_bot"],
                    "progress_text": "正在重启机器人…",
                    "text": "✅ 重启命令已发出。", "keyboard": kb})
            }
        }
        _ => json!({"ok": true, "calls": ["query_answer"],
                    "text": "参数错误。", "keyboard": kb}),
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "handlers_menu_constants" => handlers_menu_constants(inp),
        "menu_reply" => menu_reply(inp),
        "clear_oci_pending" => clear_oci_pending(inp),
        "oci_command" => oci_command(inp),
        "handle_oci_text" => handle_oci_text(inp),
        "oci_callback" => oci_callback(inp),
        "handle_oci_document" => handle_oci_document(inp),
        "handle_oci_text_input" => handle_oci_text_input(inp),
        "clear_lockout" => clear_lockout(inp),
        "clearlock_command" => clearlock_command(inp),
        "generate_password_shape" => generate_password_shape(inp),
        "reset_admin_password" => reset_admin_password(inp),
        "password_expired" => password_expired(inp),
        "prune_password_file" => prune_password_file(inp),
        "discard_password_file" => discard_password_file(inp),
        "read_password_once" => read_password_once(inp),
        "expire_password_job" => expire_password_job(inp),
        "raninfo_command" => raninfo_command(inp),
        "execute_reset_admin" => execute_reset_admin(inp),
        "raninfo_callback" => raninfo_callback(inp),
        "read_version" => read_version(inp),
        "count_running" => count_running(inp),
        "me_command" => me_command(inp),
        "admin_keyboard" => admin_keyboard(inp),
        "menu_confirm_keyboard" => menu_confirm_keyboard(inp),
        "admin_command" => admin_command(inp),
        "admin_callback" => admin_callback(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    let mut buf = [0u8; 8192];
    let mut stdin = std::io::stdin().lock();
    loop {
        match stdin.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                raw.push_str(&String::from_utf8_lossy(&buf[..n]));
                if raw.len() > 1024 * 1024 {
                    fail("bad_input", "input exceeds 1MiB");
                }
            }
            Err(_) => fail("bad_json", "cannot read stdin"),
        }
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(get(&req, "op"));
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { json!({}) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn constants_counts() {
        let r = handlers_menu_constants(&json!({}));
        assert_eq!(get(&r, "bot_command_count").as_i64(), Some(17));
        assert_eq!(get(&r, "skipped_count").as_i64(), Some(8));
    }
    #[test]
    fn oci_pending_expiry() {
        let r = oci_callback(&json!({"query_data": "oci:confirm",
            "pending": {"profiles": [{"profile": "A"}],
                        "created_at": 0},
            "now": 601}));
        assert!(ss(get(&r, "text")).contains("10 分钟"));
    }
    #[test]
    fn password_shape_no_plaintext() {
        let r = generate_password_shape(&json!({"choices": [
            {"length": 20, "has_letter": true, "has_digit": false},
            {"length": 20, "has_letter": true, "has_digit": true}]}));
        assert_eq!(get(&r, "attempts").as_i64(), Some(2));
        assert!(get(&r, "password").is_null());
    }
    #[test]
    fn admin_and_me() {
        let r = admin_callback(&json!({"data": "admin:confirm-bot"}));
        assert!(ss(get(&r, "text")).contains("命令已发出"));
        let r = me_command(&json!({"user": {"id": 1, "username": "vega"},
            "version": "3.55",
            "profiles": [{"label": "DEFAULT"}],
            "counts": {"DEFAULT": 2}}));
        assert!(ss(get(&r, "text")).contains("RUNNING 2"));
    }
}
