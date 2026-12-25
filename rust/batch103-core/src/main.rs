//! Batch103 pure-logic core: handlers_client middle3 (VERSION 3.52, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time is an input, credentials are presence only and never echoed.
use serde_json::{json, Map, Value};
use std::io::Read;

const MAX_UPLOAD: usize = 65536;
const CONFIRM_TTL: f64 = 600.0;
const TARGET: &str = "~/oci_config";

fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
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
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> { v.as_f64() }
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn cancel_kb() -> Value { json!([[btn("❌ 取消", "x")]]) }
fn profile_name(p: &Value) -> String {
    let n = s(get(p, "profile"));
    if !n.is_empty() { return n.to_string(); }
    let n = s(get(p, "name"));
    if !n.is_empty() { return n.to_string(); }
    "?".to_string()
}
fn field(p: &Value, key: &str) -> String {
    let v = s(get(p, key));
    if !v.is_empty() { return v.to_string(); }
    s(get(get(p, "fields"), key)).to_string()
}
fn skipped_names(v: &Value) -> Vec<String> {
    let mut names = Vec::new();
    for item in list(v) {
        if item.is_object() {
            let mut n = s(get(&item, "profile")).to_string();
            if n.is_empty() { n = s(get(&item, "name")).to_string(); }
            if n.is_empty() { n = s(get(&item, "reason")).to_string(); }
            if n.is_empty() { n = "?".to_string(); }
            names.push(n);
        } else if let Some(t) = item.as_str() {
            if !t.is_empty() { names.push(t.to_string()); }
        }
    }
    names
}
fn reply(text: String, keyboard: Value, pending: Value, calls: Vec<&str>) -> Value {
    json!({"ok": true, "calls": calls, "text": text,
           "keyboard": keyboard, "pending": pending})
}

fn uploadapi_command(_inp: &Value) -> Value {
    let text = format!(
        "📤 上传 OCI API 配置\n\n请发送 txt/conf 文件（也支持直接粘贴文本）。\n\
         支持 R-Bot 格式与多 profile；每个 profile 需含五键：\
         user、fingerprint、tenancy、region、key_file。\n\
         可选 [cloudflare] 段。\n配置会写入 {TARGET}；\
         key_file 指向 root 私钥路径，私钥文件请用 scp 自行上传到服务器对应路径。");
    json!({"ok": true, "calls": ["clear_pending"], "text": text,
           "keyboard": cancel_kb(), "pending": {"awaiting_uploadapi": true}})
}

fn build_confirm_text(inp: &Value) -> Value {
    let profiles = list(get(inp, "profiles"));
    let skipped = skipped_names(get(inp, "skipped"));
    let cloudflare = get(inp, "cloudflare");
    let cf_exists = truthy(get(inp, "cf_exists"));
    let mut lines: Vec<String> = Vec::new();
    if !profiles.is_empty() {
        lines.push(format!("📋 待写入 {} 个 profile：", profiles.len()));
        for (i, p) in profiles.iter().enumerate() {
            let region = field(p, "region");
            let mut line = format!("{}. {}（{}）", i + 1, profile_name(p),
                                   if region.is_empty() { "?" } else { &region });
            let mut renamed = s(get(p, "renamed_from")).to_string();
            if renamed.is_empty() {
                renamed = s(get(p, "original_profile")).to_string();
            }
            if !renamed.is_empty() && renamed != profile_name(p) {
                line += &format!("（由 {renamed} 改名）");
            }
            let user = field(p, "user");
            if !user.is_empty() {
                let tail: String = user.chars().rev().take(4)
                    .collect::<Vec<_>>().into_iter().rev().collect();
                line += &format!(" user …{tail}");
            }
            let key_file = field(p, "key_file");
            if !key_file.is_empty() {
                line += &format!(" key_file {key_file}");
                let original = s(get(p, "original_key_file"));
                if !original.is_empty() && original != key_file {
                    line += &format!("（原 {original}）");
                }
            }
            lines.push(line);
        }
    } else {
        lines.push("📋 没有新的 profile。".to_string());
    }
    if truthy(cloudflare) {
        if !profiles.is_empty() { lines.push(String::new()); }
        if cf_exists {
            lines.push("☁️ Cloudflare 凭据已存在，不会覆盖。".to_string());
        } else if !profiles.is_empty() {
            lines.push("☁️ 同时保存 Cloudflare 凭据。".to_string());
        } else {
            lines.push("☁️ 保存 Cloudflare 凭据。".to_string());
        }
    }
    if !skipped.is_empty() {
        lines.push(format!("⚠️ 跳过：{}", skipped.join("、")));
    }
    if !profiles.is_empty() {
        lines.push("🔑 profile 私钥请用 scp 上传到 key_file 路径。".to_string());
    }
    json!({"ok": true, "text": lines.join("\n"), "count": profiles.len()})
}

fn build_result_text(inp: &Value) -> Value {
    let results = list(get(inp, "results"));
    let target_raw = s(get(inp, "target"));
    let target = if target_raw.is_empty() { TARGET } else { target_raw };
    let names: Vec<String> = results.iter().map(profile_name).collect();
    let mut lines = vec![format!(
        "✅ 已写入 {} 个 profile 到 {}：{}", results.len(), target,
        if names.is_empty() { "无".to_string() } else { names.join("、") })];
    let ready: Vec<String> = results.iter()
        .filter(|r| truthy(get(r, "key_ready"))).map(profile_name).collect();
    let not_ready: Vec<String> = results.iter()
        .filter(|r| !truthy(get(r, "key_ready"))).map(profile_name).collect();
    if !ready.is_empty() {
        lines.push(format!("🔑 私钥已就位：{}", ready.join("、")));
    }
    if !not_ready.is_empty() {
        lines.push(format!("🔑 请用 scp 上传私钥：{}", not_ready.join("、")));
    }
    match get(inp, "cf_saved") {
        Value::Bool(true) => lines.push("☁️ Cloudflare 凭据已保存。".to_string()),
        v if s(v) == "saved" => lines.push("☁️ Cloudflare 凭据已保存。".to_string()),
        v if s(v) == "exists" =>
            lines.push("☁️ Cloudflare 凭据已存在，未覆盖。".to_string()),
        _ => {}
    }
    let added_raw = get(inp, "added_vars");
    let mut added: Vec<String> = match added_raw {
        Value::Object(o) => o.keys().cloned().collect(),
        _ => list(added_raw).iter()
            .filter_map(|x| x.as_str().map(|t| t.to_string()))
            .filter(|t| !t.is_empty()).collect(),
    };
    added.sort();
    if !added.is_empty() {
        lines.push(format!("🧩 新增环境变量：{}，重启后可切换 profile。",
                           added.join("、")));
    }
    json!({"ok": true, "text": lines.join("\n"), "count": results.len()})
}

fn handle_uploadapi_text(inp: &Value) -> Value {
    let text = s(get(inp, "text"));
    if text.chars().count() > MAX_UPLOAD {
        return reply("❌ 内容过长（超过 64K），请拆分后重试。".to_string(),
                     cancel_kb(), json!({"awaiting_uploadapi": true}), vec![]);
    }
    let parsed = get(inp, "parsed");
    if truthy(get(parsed, "error")) {
        let e = s(get(parsed, "error"));
        return reply(format!("❌ 配置解析失败：{}",
                             if e.is_empty() { "格式错误" } else { e }),
                     cancel_kb(), json!({"awaiting_uploadapi": true}), vec![]);
    }
    let prepared = get(inp, "prepared");
    if truthy(get(prepared, "error")) {
        let e = s(get(prepared, "error"));
        return reply(format!("❌ 配置准备失败：{}",
                             if e.is_empty() { "格式错误" } else { e }),
                     cancel_kb(), json!({"awaiting_uploadapi": true}), vec![]);
    }
    let mut profiles = list(get(prepared, "profiles"));
    if profiles.is_empty() { profiles = list(get(prepared, "new")); }
    if profiles.is_empty() { profiles = list(get(parsed, "profiles")); }
    let mut skipped = get(prepared, "skipped").clone();
    if !truthy(&skipped) { skipped = get(parsed, "skipped").clone(); }
    let mut cloudflare = get(prepared, "cloudflare").clone();
    if !truthy(&cloudflare) { cloudflare = get(parsed, "cloudflare").clone(); }
    let cf_exists = truthy(get(inp, "cf_exists"));
    if profiles.is_empty() && !(truthy(&cloudflare) && !cf_exists) {
        let mut msg = "⚠️ 没有可写入的新 profile".to_string();
        let names = skipped_names(&skipped);
        if !names.is_empty() {
            msg += &format!("（跳过：{}，可能重名或已存在）", names.join("、"));
        }
        msg += "。";
        return reply(msg, cancel_kb(), json!({}), vec!["pop_awaiting"]);
    }
    let confirm = build_confirm_text(&json!({
        "profiles": profiles, "skipped": skipped,
        "cloudflare": cloudflare, "cf_exists": cf_exists}));
    let pending = json!({"profiles": profiles,
        "cloudflare": if truthy(&cloudflare) { cloudflare } else { Value::Null },
        "created_at": get(inp, "now")});
    reply(s(get(&confirm, "text")).to_string(),
          json!([[btn("✅ 确认写入", "ua:confirm")], [btn("❌ 取消", "x")]]),
          json!({"uploadapi": pending}), vec!["store_pending"])
}

fn uploadapi_callback(inp: &Value) -> Value {
    if s(get(inp, "data")) != "ua:confirm" {
        return json!({"ok": true, "handled": false, "calls": [],
            "text": "❌ 参数错误，请重新打开菜单。",
            "keyboard": cancel_kb(), "pending": {}});
    }
    let pending = get(inp, "pending");
    let profiles = list(get(pending, "profiles"));
    let cloudflare = get(pending, "cloudflare");
    if !truthy(pending) || (profiles.is_empty() && !truthy(cloudflare)) {
        return reply("⌛ 上传确认已过期，请重新上传。".to_string(),
                     cancel_kb(), json!({}),
                     vec!["pop_pending", "pop_awaiting"]);
    }
    if let (Some(created), Some(now)) =
        (num(get(pending, "created_at")), num(get(inp, "now"))) {
        if now - created > CONFIRM_TTL {
            return reply("⌛ 确认已过期（超过 10 分钟），请重新上传。".to_string(),
                         cancel_kb(), json!({}),
                         vec!["pop_pending", "pop_awaiting"]);
        }
    }
    let stage = s(get(inp, "error_stage"));
    let err_raw = s(get(inp, "error_text"));
    let err = if err_raw.is_empty() { "未知错误" } else { err_raw };
    let mut calls: Vec<&str> = Vec::new();
    if !profiles.is_empty() {
        calls.push("commit_profiles");
        if stage == "value" || stage == "os" {
            return reply(format!("❌ 写入失败：{err}"), cancel_kb(),
                         json!({"uploadapi": pending}), calls);
        }
    }
    let mut cf_saved = get(inp, "cf_saved").clone();
    if truthy(cloudflare) {
        calls.push("commit_cf");
        if stage == "cf" {
            return reply(format!("❌ Cloudflare 凭据保存失败：{err}"),
                         cancel_kb(), json!({"uploadapi": pending}), calls);
        }
        if cf_saved.is_null() { cf_saved = json!(true); }
    }
    let mut results = list(get(inp, "commit_results"));
    if results.is_empty() { results = list(get(inp, "results")); }
    if !profiles.is_empty() && results.is_empty() {
        results = profiles.iter().map(|p| json!({
            "profile": profile_name(p),
            "key_ready": truthy(get(p, "key_ready"))})).collect();
    }
    if !profiles.is_empty() { calls.push("add_compartments"); }
    let result = build_result_text(&json!({
        "results": results, "added_vars": get(inp, "added_vars"),
        "target": get(inp, "target"), "cf_saved": cf_saved}));
    let mut text = s(get(&result, "text")).to_string();
    if stage == "compartments" {
        text += &format!("\n⚠️ 环境变量写入失败：{err}");
    }
    calls.push("pop_pending");
    calls.push("pop_awaiting");
    reply(text, json!([[btn("⬅️ 返回菜单", "o:menu")]]), json!({}), calls)
}

fn handle_document(inp: &Value) -> Value {
    let silent = json!({"ok": true, "silent": true, "calls": [], "text": "",
                        "keyboard": [], "pending": {}});
    if !truthy(get(inp, "awaiting")) { return silent; }
    let document = get(inp, "document");
    if !document.is_object() { return silent; }
    let name = s(get(document, "file_name")).to_lowercase();
    if !name.is_empty()
        && ![".txt", ".conf", ".ini"].iter().any(|e| name.ends_with(e)) {
        return reply("❌ 只支持 txt/conf/ini 文件，请重新发送。".to_string(),
                     cancel_kb(), json!({"awaiting_uploadapi": true}), vec![]);
    }
    let raw = get(inp, "raw");
    let mut raw_len = num(get(inp, "raw_len"));
    if raw_len.is_none() {
        if let Some(t) = raw.as_str() { raw_len = Some(t.chars().count() as f64); }
    }
    let size = num(get(document, "file_size"));
    if size.map(|x| x > MAX_UPLOAD as f64).unwrap_or(false)
        || raw_len.map(|x| x > MAX_UPLOAD as f64).unwrap_or(false) {
        return reply("❌ 文件过长（超过 64K），请拆分后重试。".to_string(),
                     cancel_kb(), json!({"awaiting_uploadapi": true}), vec![]);
    }
    let stage = s(get(inp, "error_stage"));
    if ["decode", "download", "other"].contains(&stage) {
        return reply("❌ 文件读取失败，请确认是 UTF-8 文本后重试。".to_string(),
                     cancel_kb(), json!({"awaiting_uploadapi": true}),
                     vec!["download_document"]);
    }
    let mut sub = inp.clone();
    if let Value::Object(ref mut o) = sub {
        let text = if raw.is_string() { raw.clone() }
                   else { get(inp, "text").clone() };
        o.insert("text".to_string(), text);
    }
    let mut out = handle_uploadapi_text(&sub);
    if let Value::Object(ref mut o) = out {
        let mut calls = vec![json!("download_document")];
        calls.extend(list(o.get("calls").unwrap_or(&Value::Null)));
        o.insert("calls".to_string(), Value::Array(calls));
    }
    out
}

fn handle_text_input_dispatch(inp: &Value) -> Value {
    let state = get(inp, "state");
    let silent = json!({"ok": true, "silent": true, "dispatch": null, "text": ""});
    if truthy(get(state, "pending_input")) { return silent; }
    if truthy(get(state, "bind_domain_zone")) || truthy(get(state, "bd_zone")) {
        return silent;
    }
    let mut text = s(get(inp, "message_text")).to_string();
    if text.is_empty() { text = s(get(inp, "text")).to_string(); }
    for (flag, name) in [("cmd_awaiting", "command"), ("pk_awaiting", "pubkey"),
                         ("px_awaiting", "proxy"), ("ua_awaiting", "uploadapi")] {
        if truthy(get(state, flag))
            || truthy(get(state, &format!("{name}_awaiting"))) {
            return json!({"ok": true, "silent": false,
                          "dispatch": name, "text": text});
        }
    }
    silent
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "uploadapi_command" => uploadapi_command(inp),
        "build_confirm_text" => build_confirm_text(inp),
        "build_result_text" => build_result_text(inp),
        "handle_uploadapi_text" => handle_uploadapi_text(inp),
        "uploadapi_callback" => uploadapi_callback(inp),
        "handle_document" => handle_document(inp),
        "handle_text_input_dispatch" => handle_text_input_dispatch(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": msg}}));
    std::process::exit(1);
}

fn main() {
    let mut buf = String::new();
    if std::io::stdin().take(1_048_577).read_to_string(&mut buf).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if buf.len() > 1_048_576 {
        fail("bad_input", "stdin exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { Value::Object(Map::new()) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn command_text() {
        let r = uploadapi_command(&json!({}));
        assert!(s(get(&r, "text")).contains("~/oci_config"));
    }
    #[test]
    fn confirm_cf_exists() {
        let r = build_confirm_text(&json!({"profiles": [],
            "cloudflare": {"token_present": true}, "cf_exists": true}));
        assert!(s(get(&r, "text")).contains("不会覆盖"));
    }
    #[test]
    fn callback_expired() {
        let r = uploadapi_callback(&json!({"data": "ua:confirm",
            "pending": {"profiles": [{"profile": "A"}], "created_at": 0},
            "now": 601}));
        assert!(s(get(&r, "text")).contains("10 分钟"));
    }
    #[test]
    fn dispatch_order() {
        let r = handle_text_input_dispatch(&json!({
            "state": {"ua_awaiting": true, "cmd_awaiting": true},
            "message_text": "x"}));
        assert_eq!(s(get(&r, "dispatch")), "command");
    }
}
