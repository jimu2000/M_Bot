use serde_json::{json, Map, Value};
use std::io::{self, Read};

const GFW_INTERVAL_MIN: i64 = 30;
const REAUTH_TTL: i64 = 300;
const REAUTH_MAX: i64 = 3;

fn s(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(t) => t.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { return i.to_string(); }
            if let Some(u) = n.as_u64() { return u.to_string(); }
            let f = n.as_f64().unwrap_or(0.0);
            if f == f.trunc() && f.abs() < 1e15 { format!("{:.1}", f) }
            else { format!("{}", f) }
        }
        other => other.to_string(),
    }
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn d(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn lst(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn get(m: &Map<String, Value>, k: &str) -> Value { m.get(k).cloned().unwrap_or(Value::Null) }
fn or_val(opts: &[Value]) -> Value {
    for o in opts { if truthy(o) { return o.clone(); } }
    Value::Null
}
fn parse_int(v: &Value, default: Option<i64>) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { Some(u as i64) }
            else { n.as_f64().map(|f| f as i64) }
        }
        Value::String(t) => t.trim().parse::<i64>().ok().or(default),
        _ => default,
    }
}
fn stage(inp: &Map<String, Value>) -> Option<String> {
    match inp.get("error_stage") {
        Some(Value::String(t)) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn err_text(inp: &Map<String, Value>) -> String {
    s(&or_val(&[get(inp, "error_text"), get(inp, "error")]))
}
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn back_kb(data: &str) -> Value { json!([[btn("返回", data)]]) }
fn fmt_error(inp: &Map<String, Value>) -> String {
    let t = err_text(inp);
    format!("❌ {}", if t.is_empty() { "操作失败，请稍后再试。".to_string() } else { t })
}
fn at(items: &Value, idx: i64) -> Option<Value> {
    let items = lst(items);
    if idx >= 0 && (idx as usize) < items.len() { Some(items[idx as usize].clone()) } else { None }
}
fn name_of(item: &Value) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "name"), get(&m, "display_name"), get(&m, "display-name")]);
    if truthy(&v) { s(&v) } else { "?".into() }
}
fn state_of_def(item: &Value, default: &str) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "state"), get(&m, "lifecycle_state"), get(&m, "lifecycle-state")]);
    if truthy(&v) { s(&v) } else { default.to_string() }
}
fn id_of(item: &Value) -> String {
    let m = d(item);
    s(&or_val(&[get(&m, "id"), get(&m, "ocid")]))
}
fn ip_of(item: &Value) -> String {
    let m = d(item);
    s(&or_val(&[get(&m, "public_ip"), get(&m, "public-ip"), get(&m, "ip")]))
}
fn reply(text: String, keyboard: Value) -> Value {
    json!({"ok": true, "action": "reply", "text": text, "keyboard": keyboard})
}
fn reply_kw(text: String, keyboard: Value, kw: Value) -> Value {
    let mut r = d(&reply(text, keyboard));
    for (k, v) in d(&kw) { r.insert(k, v); }
    Value::Object(r)
}
fn parts_of(data: &Value) -> Vec<String> {
    s(data).split(':').map(|x| x.to_string()).collect()
}
fn part_idx(parts: &[String], i: usize) -> i64 {
    if parts.len() > i { parse_int(&Value::String(parts[i].clone()), Some(-1)).unwrap_or(-1) } else { -1 }
}
fn denied_text(inp: &Map<String, Value>) -> String {
    match inp.get("denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        Some(v) if truthy(v) => "❌ 当前账号没有权限执行该操作。".into(),
        _ => String::new(),
    }
}
fn html_escape(t: &str) -> String {
    t.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}
fn with_inp(inp: &Map<String, Value>, k: &str, v: Value) -> Map<String, Value> {
    let mut m = inp.clone(); m.insert(k.into(), v); m
}

// ---- Bark ----
fn bark_cfg(inp: &Map<String, Value>) -> Map<String, Value> { d(&get(inp, "cfg")) }
fn bark_key_len(cfg: &Map<String, Value>) -> i64 {
    if let Some(n) = parse_int(&get(cfg, "key_len"), None) { return n; }
    if truthy(&get(cfg, "key_present")) { 32 } else { 0 }
}
fn bark_configured(cfg: &Map<String, Value>) -> bool {
    if cfg.contains_key("configured") { return truthy(&get(cfg, "configured")); }
    !s(&get(cfg, "url")).is_empty() && bark_key_len(cfg) == 32
}
fn mask_url(url: &str) -> String {
    if let Some(pos) = url.find("://") {
        let (scheme, rest) = url.split_at(pos);
        let rest = &rest[3..];
        if let Some(slash) = rest.find('/') {
            return format!("{}://{}/***", scheme, &rest[..slash]);
        }
    }
    url.to_string()
}
fn bark_kb(enabled: bool, _configured: bool) -> Value {
    json!([[btn(if enabled { "⏸️ 关闭 Bark" } else { "▶️ 开启 Bark" }, "bark:toggle"),
            btn("🧪 测试推送", "bark:test")],
           [btn("🌐 设置地址", "bark:url"), btn("🔑 设置加密钥", "bark:key")],
           [btn("🎲 生成新加密钥", "bark:genkey")],
           [btn("返回", "o:menu")]])
}
fn fmt_bark_text(cfg: &Map<String, Value>) -> String {
    let enabled = truthy(&get(cfg, "enabled"));
    let configured = bark_configured(cfg);
    let url = s(&get(cfg, "url"));
    let key_len = bark_key_len(cfg);
    let mut lines = vec![
        "🔔 Bark 加密通知".to_string(), String::new(),
        format!("开关：{}", if enabled { "已开启" } else { "已关闭" }),
        format!("地址：{}", if url.is_empty() { "未配置".to_string() } else { mask_url(&url) }),
        format!("加密钥：{}", if key_len != 0 { format!("已配置（{} 位）", key_len) } else { "未配置".into() }),
        String::new(),
    ];
    if !configured {
        lines.push("尚未配置 Bark：请填写 Bark 地址与 32 位加密钥。".into());
    } else if enabled {
        lines.push("Bark 加密通知已开启，重要事件会推送到你的设备。".into());
    } else {
        lines.push("Bark 已配置但开关关闭，开启后才会推送。".into());
    }
    lines.join("\n")
}
fn bark_command(inp: &Map<String, Value>) -> Value {
    let cfg = bark_cfg(inp);
    reply_kw(fmt_bark_text(&cfg),
             bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
             json!({"cfg": Value::Object(cfg)}))
}
fn bark_save_error(inp: &Map<String, Value>) -> bool {
    stage(inp).as_deref() == Some("value")
        || (stage(inp).is_none() && !err_text(inp).is_empty() && truthy(&get(inp, "save_error")))
}
fn bark_callback(inp: &Map<String, Value>) -> Value {
    let mut cfg = bark_cfg(inp);
    let parts = parts_of(&get(inp, "data"));
    let action = if parts.len() > 1 { parts[1].clone() } else { String::new() };
    let chat = get(inp, "chat");
    match action.as_str() {
        "url" | "key" => {
            let kind = if action == "url" { "bark_url" } else { "bark_key" };
            let prompt = if action == "url" {
                "请发送 Bark 地址（http:// 或 https:// 开头）。"
            } else { "请发送 32 位加密钥（不会回显）。" };
            reply_kw(prompt.into(), json!([[btn("❌ 取消", "bark:cancel_input")]]),
                     json!({"pending": {"kind": kind}}))
        }
        "genkey" => {
            if parts.len() > 2 && parts[2] == "go" {
                let mut calls: Vec<Value> = vec![];
                if truthy(&get(inp, "user")) {
                    calls.push(json!(format!("audit:{}", s(&get(inp, "user")))));
                }
                if bark_save_error(inp) {
                    let e = err_text(inp);
                    return reply_kw(
                        format!("❌ 保存失败：{}", if e.is_empty() { "请稍后再试。".into() } else { e }),
                        bark_kb(false, false),
                        json!({"cfg": Value::Object(cfg), "calls": calls}));
                }
                cfg.insert("key_len".into(), json!(32));
                cfg.insert("key_present".into(), json!(true));
                cfg.insert("configured".into(), json!(true));
                if !chat.is_null() { cfg.insert("chat".into(), chat.clone()); }
                calls.push(json!("save"));
                if truthy(&get(inp, "qr_present")) && !chat.is_null() {
                    calls.push(json!("photo"));
                }
                let enabled = truthy(&get(&cfg, "enabled"));
                reply_kw("✅ 已生成新的 32 位加密钥（合成，只显示一次，请立即保存；旧钥已失效）。".into(),
                         bark_kb(enabled, true),
                         json!({"cfg": Value::Object(cfg), "calls": calls}))
            } else {
                reply_kw("确认生成新的 32 位加密钥？生成后旧钥立即失效，已配置的设备需换新钥。".into(),
                         json!([[btn("✅ 确认生成", "bark:genkey:go"), btn("❌ 取消", "bark:cancel")]]),
                         json!({"cfg": Value::Object(cfg)}))
            }
        }
        "cancel" => bark_command(inp),
        "cancel_input" => {
            let mut r = d(&bark_command(inp));
            r.insert("calls".into(), json!(["delete_prompts"]));
            r.insert("pending".into(), Value::Null);
            Value::Object(r)
        }
        "test" => {
            let res = d(&get(inp, "test_result"));
            let ok = if res.contains_key("ok") { truthy(&get(&res, "ok")) } else { stage(inp).is_none() };
            let text = if ok {
                "✅ 测试推送已发送，请查看设备是否收到。".to_string()
            } else {
                let e = s(&or_val(&[get(&res, "error"), Value::String(err_text(inp))]));
                format!("❌ 测试推送失败：{}", if e.is_empty() { "请检查 Bark 配置。".into() } else { e })
            };
            reply_kw(text, bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
                     json!({"cfg": Value::Object(cfg)}))
        }
        "toggle" => {
            if !truthy(&get(&cfg, "enabled")) && !bark_configured(&cfg) {
                return reply_kw("还没配齐 Bark 地址与加密钥，先配置后再开启。".into(),
                                bark_kb(false, false), json!({"cfg": Value::Object(cfg)}));
            }
            let enabled = !truthy(&get(&cfg, "enabled"));
            cfg.insert("enabled".into(), json!(enabled));
            if !chat.is_null() { cfg.insert("chat".into(), chat); }
            if bark_save_error(inp) {
                let mut r = d(&bark_command(inp));
                let e = err_text(inp);
                r.insert("text".into(), json!(format!("❌ 保存失败：{}",
                    if e.is_empty() { "请稍后再试。".into() } else { e })));
                return Value::Object(r);
            }
            let mut r = d(&bark_command(&with_inp(inp, "cfg", Value::Object(cfg))));
            r.insert("calls".into(), json!(["save"]));
            Value::Object(r)
        }
        _ => reply_kw("参数错误，请重新打开菜单。".into(),
                      bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
                      json!({"cfg": Value::Object(cfg)})),
    }
}
fn bark_url_input(inp: &Map<String, Value>) -> Value {
    let orig = bark_cfg(inp);
    let mut cfg = orig.clone();
    let text = s(&get(inp, "text")).trim().to_string();
    if !(text.starts_with("http://") || text.starts_with("https://")) {
        return reply_kw("❌ 格式不正确：请发送 http:// 或 https:// 开头的 Bark 地址。".into(),
                        bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
                        json!({"cfg": Value::Object(cfg)}));
    }
    cfg.insert("url".into(), json!(text));
    if !get(inp, "chat").is_null() { cfg.insert("chat".into(), get(inp, "chat")); }
    if bark_configured(&cfg) { cfg.insert("configured".into(), json!(true)); }
    if bark_save_error(inp) {
        let e = err_text(inp);
        return reply_kw(format!("❌ 保存失败：{}", if e.is_empty() { "请稍后再试。".into() } else { e }),
                        bark_kb(truthy(&get(&orig, "enabled")), bark_configured(&orig)),
                        json!({"cfg": Value::Object(orig)}));
    }
    reply_kw(format!("✅ 已保存 Bark 地址：{}", mask_url(&text)),
             bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
             json!({"cfg": Value::Object(cfg), "calls": ["save"]}))
}
fn bark_key_input(inp: &Map<String, Value>) -> Value {
    let orig = bark_cfg(inp);
    let mut cfg = orig.clone();
    let n = parse_int(&get(inp, "text_len"), None)
        .unwrap_or_else(|| s(&get(inp, "text")).trim().chars().count() as i64);
    if n != 32 {
        return reply_kw("❌ 加密钥必须是 32 位，请重新发送。".into(),
                        bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
                        json!({"cfg": Value::Object(cfg)}));
    }
    cfg.insert("key_len".into(), json!(32));
    cfg.insert("key_present".into(), json!(true));
    if !get(inp, "chat").is_null() { cfg.insert("chat".into(), get(inp, "chat")); }
    if bark_configured(&cfg) { cfg.insert("configured".into(), json!(true)); }
    if bark_save_error(inp) {
        let e = err_text(inp);
        return reply_kw(format!("❌ 保存失败：{}", if e.is_empty() { "请稍后再试。".into() } else { e }),
                        bark_kb(truthy(&get(&orig, "enabled")), bark_configured(&orig)),
                        json!({"cfg": Value::Object(orig)}));
    }
    reply_kw("✅ 已保存加密钥（32 位，不回显）。".into(),
             bark_kb(truthy(&get(&cfg, "enabled")), bark_configured(&cfg)),
             json!({"cfg": Value::Object(cfg), "calls": ["save"]}))
}

// ---- GFW ----
fn gfw_mark(status: &str) -> Option<&'static str> {
    match status {
        "healthy" => Some("✅ 健康"), "recovered" => Some("♻️ 已恢复"),
        "exhausted" => Some("⛔ 已耗尽"), "unknown" => Some("❓ 未知"),
        "error" => Some("❌ 检查失败"), "skipped" => Some("⏭️ 已跳过"),
        _ => None,
    }
}
fn gfw_enabled_map(cfg: &Map<String, Value>) -> Map<String, Value> {
    d(&get(cfg, "enabled"))
}
fn gfw_configured(cfg: &Map<String, Value>) -> bool {
    if cfg.contains_key("configured") { return truthy(&get(cfg, "configured")); }
    truthy(&get(cfg, "key_present")) || parse_int(&get(cfg, "key_len"), Some(0)).unwrap_or(0) > 0
}
fn gfw_line(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let inst = get(inp, "instance");
    let entry = get(&gfw_enabled_map(&cfg), &id_of(&inst));
    if !truthy(&entry) && !truthy(&get(&d(&inst), "gfw_enabled")) {
        return json!({"ok": true, "text": ""});
    }
    let m = d(&inst);
    let status_v = or_val(&[get(&m, "gfw_status"), get(&m, "status")]);
    let status = if truthy(&status_v) { s(&status_v) } else { "unknown".into() };
    let mark = gfw_mark(&status).map(|x| x.to_string()).unwrap_or_else(|| status.clone());
    let detail = s(&or_val(&[get(&m, "gfw_detail"), get(&m, "detail")]));
    let at = s(&or_val(&[get(&m, "gfw_at"), get(&m, "checked_at"), get(&m, "at")]));
    let mut text = format!("• {}：{}", name_of(&inst), mark);
    if !detail.is_empty() { text += &format!("（{}）", detail); }
    if !at.is_empty() {
        let head: String = at.chars().take(16).collect();
        text += &format!("，上次检查 {} UTC", head.replace('T', " "));
    }
    json!({"ok": true, "text": text})
}
fn fmt_gfw(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let instances = lst(&get(inp, "instances"));
    let configured = gfw_configured(&cfg);
    let count = gfw_enabled_map(&cfg).values().filter(|v| truthy(v)).count();
    let mut lines = vec![
        "🌐 GFW 自动换 IP".to_string(), String::new(),
        format!("Key：{}", if configured { "已配置（***）" } else { "未设置" }),
        format!("已开启实例：{} 台", count),
        format!("检查间隔：每 {} 分钟", GFW_INTERVAL_MIN), String::new(),
    ];
    if !configured {
        lines.push("尚未配置 Key：先设置 Key 后才能开启自动检查与换 IP。".into());
    }
    if instances.is_empty() {
        lines.push("没有运行中的实例。".into());
    } else {
        lines.push("点下面按钮开关每台实例的自动检查：".into());
        for inst in &instances {
            let mut sub = Map::new();
            sub.insert("cfg".into(), Value::Object(cfg.clone()));
            sub.insert("instance".into(), inst.clone());
            let line = s(&get(&d(&gfw_line(&sub)), "text"));
            if !line.is_empty() { lines.push(line); }
        }
    }
    json!({"ok": true, "text": lines.join("\n"), "configured": configured, "count": count})
}
fn running_instances(inp: &Map<String, Value>) -> Vec<Value> {
    lst(&get(inp, "instances")).into_iter()
        .filter(|i| state_of_def(i, "").to_uppercase() == "RUNNING" && !ip_of(i).is_empty())
        .collect()
}
fn autoip_keyboard(cfg: &Map<String, Value>, running: &[Value]) -> Value {
    let enabled = gfw_enabled_map(cfg);
    let mut rows: Vec<Value> = vec![];
    for (idx, inst) in running.iter().enumerate() {
        let on = truthy(&get(&enabled, &id_of(inst))) || truthy(&get(&d(inst), "gfw_enabled"));
        rows.push(json!([btn(&format!("{} {}", if on { "✅" } else { "⬜" }, name_of(inst)),
                              &format!("autoip:toggle:{}", idx))]));
    }
    rows.push(json!([btn("🔍 立即检查", "autoip:check"), btn("🔑 设置 Key", "autoip:key")]));
    rows.push(json!([btn("返回", "o:menu")]));
    Value::Array(rows)
}
fn autoip_handler(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let cfg = d(&get(inp, "cfg"));
    let running = running_instances(inp);
    let mut sub = Map::new();
    sub.insert("cfg".into(), Value::Object(cfg.clone()));
    sub.insert("instances".into(), Value::Array(running.clone()));
    reply_kw(s(&get(&d(&fmt_gfw(&sub)), "text")), autoip_keyboard(&cfg, &running),
             json!({"store": {"instances": running, "cfg": cfg}}))
}
fn gfw_notify_chat(inp: &Map<String, Value>) -> Value {
    let mut chat = or_val(&[get(inp, "bark_chat"), get(inp, "monitor_chat"), get(inp, "daily_chat")]);
    if chat.is_null() {
        let allowed = lst(&get(inp, "allowed"));
        chat = allowed.into_iter().next().unwrap_or(Value::Null);
    }
    json!({"ok": true, "chat": chat})
}
fn gfw_thread(inp: &Map<String, Value>) -> Value {
    let results = lst(&get(inp, "results"));
    if results.is_empty() {
        return json!({"ok": true, "text": "没有可检查的实例。", "notify": null, "lines": []});
    }
    let mut lines: Vec<String> = vec![];
    for r in &results {
        let m = d(r);
        let name_v = or_val(&[get(&m, "name"), get(&m, "id")]);
        let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
        let status_v = get(&m, "status");
        let status = if truthy(&status_v) { s(&status_v) } else { "unknown".into() };
        let detail = s(&get(&m, "detail"));
        let line = if status == "healthy" || status == "recovered" {
            let mut line = format!("• {}：{}", name, gfw_mark(&status).unwrap());
            let changes = lst(&get(&m, "changes"));
            if !changes.is_empty() {
                line += &format!("，变更：{}", changes.iter().map(|c| s(c)).collect::<Vec<_>>().join("、"));
            }
            let ip = s(&get(&m, "ip"));
            if !ip.is_empty() { line += &format!("，IP {}", ip); }
            line
        } else if let Some(mark) = gfw_mark(&status) {
            let mut line = format!("• {}：{}", name, mark);
            if !detail.is_empty() { line += &format!("（{}）", detail); }
            line
        } else {
            let mut line = format!("• {}：{}", name, status);
            if !detail.is_empty() { line += &format!("（{}）", detail); }
            line
        };
        lines.push(line);
    }
    let body = lines.join("\n");
    json!({"ok": true, "text": body, "lines": lines,
           "notify": {"title": "🌐 GFW 检查完成", "body": body, "group": "gfw"}})
}
fn gfw_callback(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let parts = parts_of(&get(inp, "data"));
    let action = if parts.len() > 1 { parts[1].clone() } else { String::new() };
    let configured = if inp.contains_key("configured") {
        truthy(&get(inp, "configured"))
    } else { gfw_configured(&cfg) };
    let running = running_instances(inp);
    match action.as_str() {
        "key" => reply_kw("请发送 GFW 检查的 Key（不会回显）。".into(),
                          json!([[btn("❌ 取消", "autoip:cancel_input")]]),
                          json!({"pending": {"kind": "gfw_key"}})),
        "cancel_input" => {
            let mut r = d(&autoip_handler(inp));
            r.insert("calls".into(), json!(["delete_prompts"]));
            r.insert("pending".into(), Value::Null);
            Value::Object(r)
        }
        "check" => {
            if !configured {
                return reply_kw("还没配置 GFW 检查的 Key，先设置 Key 后再检查。".into(),
                                autoip_keyboard(&cfg, &running),
                                json!({"cfg": Value::Object(cfg)}));
            }
            if !gfw_enabled_map(&cfg).values().any(|v| truthy(v)) {
                return reply_kw("还没开启任何实例的 GFW 检查，先点开关开启。".into(),
                                autoip_keyboard(&cfg, &running),
                                json!({"cfg": Value::Object(cfg)}));
            }
            let calls = if get(inp, "chat").is_null() { json!([]) } else { json!(["thread"]) };
            reply_kw("🔍 已开始检查，结果会推送通知。".into(),
                     autoip_keyboard(&cfg, &running),
                     json!({"cfg": Value::Object(cfg), "calls": calls}))
        }
        "toggle" => {
            let idx = part_idx(&parts, 2);
            let inst = if idx >= 0 && (idx as usize) < running.len() {
                Some(running[idx as usize].clone())
            } else { None };
            let inst = match inst {
                Some(i) => i,
                None => return reply_kw("列表已过期，请重新打开 GFW 自动换 IP。".into(),
                                        back_kb("o:menu"), json!({"cfg": Value::Object(cfg)})),
            };
            let mut enabled = gfw_enabled_map(&cfg);
            let iid = id_of(&inst);
            let cur = truthy(&get(&enabled, &iid)) || truthy(&get(&d(&inst), "gfw_enabled"));
            enabled.insert(iid, json!(!cur));
            cfg.insert("enabled".into(), Value::Object(enabled));
            let profile = s(&or_val(&[get(inp, "profile"), get(&cfg, "profile")]));
            let region = s(&or_val(&[get(inp, "region"), get(&cfg, "region")]));
            cfg.insert("profile".into(), json!(profile));
            cfg.insert("region".into(), json!(region));
            cfg.insert("name".into(), json!(name_of(&inst)));
            cfg.insert("ip".into(), json!(ip_of(&inst)));
            let mut r = d(&autoip_handler(&with_inp(inp, "cfg", Value::Object(cfg.clone()))));
            r.insert("cfg".into(), Value::Object(cfg));
            r.insert("calls".into(), json!(["save"]));
            Value::Object(r)
        }
        _ => reply_kw("参数错误，请重新打开菜单。".into(),
                      autoip_keyboard(&cfg, &running),
                      json!({"cfg": Value::Object(cfg)})),
    }
}
fn gfw_key_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let text = s(&get(inp, "text")).trim().to_string();
    let valid = if inp.contains_key("valid") {
        truthy(&get(inp, "valid"))
    } else {
        text.chars().count() >= 8 && !text.chars().any(|c| c.is_whitespace())
    };
    if !valid {
        return reply_kw("❌ Key 格式不正确：至少 8 位且不能含空白，请重新发送。".into(),
                        autoip_keyboard(&cfg, &running_instances(inp)),
                        json!({"cfg": Value::Object(cfg)}));
    }
    cfg.insert("key_present".into(), json!(true));
    cfg.insert("configured".into(), json!(true));
    let masked_v = get(inp, "masked");
    let masked = if truthy(&masked_v) { s(&masked_v) } else { "***".into() };
    reply_kw(format!("✅ 已保存 GFW Key（{}），每 {} 分钟自动检查。", masked, GFW_INTERVAL_MIN),
             autoip_keyboard(&cfg, &running_instances(inp)),
             json!({"cfg": Value::Object(cfg), "calls": ["save"]}))
}
fn gfw_job(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let configured = if inp.contains_key("configured") {
        truthy(&get(inp, "configured"))
    } else { gfw_configured(&cfg) };
    if !configured || !gfw_enabled_map(&cfg).values().any(|v| truthy(v)) {
        return json!({"ok": true, "action": "skip", "text": "", "calls": [], "logs": []});
    }
    if get(inp, "chat").is_null() {
        return json!({"ok": true, "action": "skip", "text": "", "calls": [],
                      "logs": ["warning: GFW 检查无通知 chat，跳过"]});
    }
    json!({"ok": true, "action": "cycle", "text": "", "calls": ["cycle"],
           "notify": {"group": "gfw"}, "logs": []})
}

// ---- MFA ----
fn mfa_handler(inp: &Map<String, Value>) -> Value {
    let dt = denied_text(inp);
    if !dt.is_empty() { return reply(dt, back_kb("o:users")); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:users")); }
    let devices = lst(&get(inp, "devices"));
    if devices.is_empty() { return reply("没有任何 MFA TOTP 设备。".into(), back_kb("o:users")); }
    let mut lines = vec![format!("🔐 MFA TOTP 设备（{} 个）：", devices.len()), String::new()];
    for dev in &devices {
        let m = d(dev);
        let name_v = or_val(&[get(&m, "user_name"), get(&m, "name")]);
        let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
        let state_v = get(&m, "state");
        let state = if truthy(&state_v) { s(&state_v) } else { "?".into() };
        let created = s(&get(&m, "created"));
        let mut line = format!("• {}：{}", name, state);
        if !created.is_empty() {
            line += &format!("，创建于 {}", created.chars().take(10).collect::<String>());
        }
        lines.push(line);
    }
    lines.push(String::new());
    lines.push("⚠️ 删除 MFA 设备后，该用户将无法用 TOTP 登录，请确认。".into());
    let ids = devices.iter().map(|x| id_of(x)).collect::<Vec<_>>().join(",");
    reply_kw(lines.join("\n"),
             json!([[btn("✅ 确认删除", &format!("confirm:delmfa:{}", ids)), btn("❌ 取消", "x")]]),
             json!({"register": {"kind": "delmfa", "target": ids}}))
}

// ---- batch ----
fn selected_list(inp: &Map<String, Value>) -> Vec<i64> {
    match inp.get("selected") {
        Some(Value::Object(m)) => {
            let mut v: Vec<i64> = m.iter().filter(|(_, val)| truthy(val))
                .map(|(k, _)| parse_int(&Value::String(k.clone()), Some(-1)).unwrap_or(-1)).collect();
            v.sort();
            v
        }
        _ => {
            let mut v: Vec<i64> = lst(&get(inp, "selected")).iter()
                .map(|x| parse_int(x, Some(-1)).unwrap_or(-1)).collect();
            v.sort(); v.dedup(); v
        }
    }
}
fn batch_text(inp: &Map<String, Value>) -> Value {
    let n = selected_list(inp).len();
    json!({"ok": true, "count": n, "text": format!("已选 {} 台实例，点下面按钮批量操作。", n)})
}
fn batch_keyboard(instances: &[Value], selected: &[i64]) -> Value {
    let mut rows: Vec<Value> = vec![];
    for (idx, inst) in instances.iter().enumerate() {
        let mark = if selected.contains(&(idx as i64)) { "☑️" } else { "☐" };
        rows.push(json!([btn(&format!("{} {}", mark, name_of(inst)),
                              &format!("batch:toggle:{}", idx))]));
    }
    rows.push(json!([btn("下一步 ▶️", "batch:next")]));
    rows.push(json!([btn("返回", "o:menu")]));
    Value::Array(rows)
}
fn batch_handler(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let instances = lst(&get(inp, "instances"));
    if instances.is_empty() { return reply("没有实例。".into(), back_kb("o:menu")); }
    let mut sub = Map::new();
    sub.insert("selected".into(), json!([]));
    reply_kw(s(&get(&d(&batch_text(&sub)), "text")), batch_keyboard(&instances, &[]),
             json!({"store": {"instances": instances, "selected": []}}))
}
fn batch_toggle(inp: &Map<String, Value>) -> Value {
    let instances = lst(&get(inp, "instances"));
    let parts = parts_of(&get(inp, "data"));
    let idx = part_idx(&parts, 2);
    let calls = if truthy(&get(inp, "query")) { json!(["answer"]) } else { json!([]) };
    if at(&Value::Array(instances.clone()), idx).is_none() {
        return reply_kw("该实例不存在，请重新打开批量操作。".into(), back_kb("o:menu"),
                        json!({"calls": calls}));
    }
    let mut selected = selected_list(inp);
    if selected.contains(&idx) { selected.retain(|x| *x != idx); }
    else { selected.push(idx); selected.sort(); }
    let action = if truthy(&get(&d(&get(inp, "query")), "message")) && !truthy(&get(inp, "edit_error")) {
        "edit"
    } else { "reply" };
    let mut sub = Map::new();
    sub.insert("selected".into(), json!(selected));
    reply_kw(s(&get(&d(&batch_text(&sub)), "text")), batch_keyboard(&instances, &selected),
             json!({"action": action, "selected": selected, "calls": calls,
                    "store": {"instances": instances, "selected": selected}}))
}
fn resolve_selected(inp: &Map<String, Value>) -> Vec<(i64, Value)> {
    let instances = lst(&get(inp, "instances"));
    selected_list(inp).into_iter()
        .filter(|i| *i >= 0 && (*i as usize) < instances.len())
        .map(|i| (i, instances[i as usize].clone())).collect()
}
fn batch_next(inp: &Map<String, Value>) -> Value {
    let instances = lst(&get(inp, "instances"));
    if selected_list(inp).is_empty() {
        return reply("请先选至少一台实例。".into(), batch_keyboard(&instances, &[]));
    }
    let chosen = resolve_selected(inp);
    if chosen.is_empty() {
        return reply("所选实例已过期，请重新打开批量操作。".into(), back_kb("o:menu"));
    }
    let names = chosen.iter().map(|(_, i)| name_of(i)).collect::<Vec<_>>().join("、");
    let rows = json!([[btn("▶️ 开机", "batch:action:start"), btn("⏸️ 关机", "batch:action:stop")],
                      [btn("🔄 重启", "batch:action:restart"), btn("🗑️ 删除", "batch:action:terminate")],
                      [btn("返回", "batch:back")]]);
    reply_kw(format!("已选 {} 台：{}\n请选择批量动作：", chosen.len(), names), rows,
             json!({"selected": chosen.iter().map(|(i, _)| *i).collect::<Vec<_>>()}))
}
fn batch_verb(action: &str) -> Option<&'static str> {
    match action {
        "start" => Some("开机"), "stop" => Some("关机"),
        "restart" => Some("重启"), "terminate" => Some("删除"),
        _ => None,
    }
}
fn batch_action(inp: &Map<String, Value>) -> Value {
    let parts = parts_of(&get(inp, "data"));
    let action = if parts.len() > 2 { parts[2].clone() } else { String::new() };
    let verb = match batch_verb(&action) {
        Some(v) => v,
        None => return reply("未知的批量动作，请重新选择。".into(), back_kb("o:menu")),
    };
    let chosen = resolve_selected(inp);
    if chosen.is_empty() {
        return reply("所选实例已过期，请重新打开批量操作。".into(), back_kb("o:menu"));
    }
    let names = chosen.iter().map(|(_, i)| html_escape(&name_of(i))).collect::<Vec<_>>().join("、");
    let mut ids: Vec<String> = chosen.iter().map(|(_, i)| id_of(i)).collect();
    ids.sort();
    let ids = ids.join(",");
    let kind = if action == "terminate" { "batchterminate".to_string() } else { format!("batch{}", action) };
    let warn = if action == "terminate" { "\n⚠️ 删除不可恢复，请确认。" } else { "" };
    reply_kw(format!("确认批量{} {} 台实例：{}？{}", verb, chosen.len(), names, warn),
             json!([[btn("✅ 确认", &format!("confirm:{}:{}", kind, ids)), btn("❌ 取消", "x")]]),
             json!({"register": {"kind": kind, "target": ids},
                    "pending": {"kind": "batch_action", "action": action},
                    "parse_mode": "HTML"}))
}
fn batch_result(inp: &Map<String, Value>) -> Value {
    let verb_v = get(inp, "verb");
    let verb = if truthy(&verb_v) { s(&verb_v) }
        else { batch_verb(&s(&get(inp, "action"))).unwrap_or("操作").to_string() };
    let result = d(&get(inp, "result"));
    let succeeded = lst(&get(&result, "succeeded"));
    let failed = lst(&get(&result, "failed"));
    let mut lines = vec![format!("批量{}完成：成功 {} 台，失败 {} 台。",
                                  verb, succeeded.len(), failed.len())];
    for item in &succeeded {
        lines.push(format!("✅ {}", if item.is_object() { name_of(item) } else { s(item) }));
    }
    for item in &failed {
        if item.is_object() {
            let e = s(&get(&d(item), "error"));
            lines.push(format!("❌ {}：{}", name_of(item), if e.is_empty() { "?".into() } else { e }));
        } else {
            lines.push(format!("❌ {}：?", s(item)));
        }
    }
    json!({"ok": true, "text": lines.join("\n"),
           "succeeded": succeeded.len(), "failed": failed.len()})
}

// ---- rename / DD / console / reauth ----
fn rename_handler(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() { return reply("请先选一台实例。".into(), back_kb("o:instances")); }
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    reply_kw(format!("当前实例名：{}\n请发送新实例名。", name_of(&inst)),
             json!([[btn("❌ 取消", "x")]]),
             json!({"pending": {"kind": "rename", "idx": idx}}))
}
fn dd_start_handler(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() {
        return reply("该实例已不存在，请刷新列表。".into(), back_kb("o:instances"));
    }
    let name = name_of(&inst);
    match stage(inp).as_deref() {
        Some("protected") => return reply(
            format!("❌ 实例「{}」是受保护实例（面板本机 / 哨兵），绝不能 DD。", name),
            back_kb("o:instances")),
        Some("conflict") => return reply(
            format!("❌ 实例「{}」正在跑 DD/换 IP 任务，请等任务结束后再 DD。", name),
            back_kb("o:instances")),
        Some(_) => return reply(fmt_error(inp), back_kb("o:instances")),
        None => {}
    }
    reply_kw(format!("🚀 一键 DD 已开始：{}（{}，{}），Debian 13，密码登录保持开启，IPv6 关闭。",
                     name, state_of_def(&inst, "?"), s(&get(&d(&inst), "shape"))),
             back_kb("o:instances"),
             json!({"task": d(&get(inp, "task")), "calls": ["start_dd"],
                    "password_present": truthy(&get(inp, "password_present"))}))
}
fn dd_prompt(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() { return reply("请先选一台实例。".into(), back_kb("o:instances")); }
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    reply(format!("确认对实例「{}」一键 DD 到 Debian 13？系统盘会被重装，数据将丢失，密码登录保持开启，IPv6 关闭。",
                  name_of(&inst)),
          json!([[btn("✅ 确认 DD", &format!("dd:go:{}", idx)), btn("❌ 取消", "x")]]))
}
fn fmt_console(inp: &Map<String, Value>) -> Value {
    let name_v = get(inp, "name");
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    let console = d(&get(inp, "console"));
    let lang_v = get(inp, "lang");
    let lang = if truthy(&lang_v) { s(&lang_v) } else { "zh".into() };
    let command = s(&or_val(&[get(&console, "command"), get(&console, "connection")]));
    let mut lines = vec![format!("🖥️ 控制台连接：{}", name), String::new()];
    lines.push(if !command.is_empty() { command }
               else if lang == "en" { "No console command available.".into() }
               else { "暂无控制台连接命令。".into() });
    let state = s(&get(&console, "state"));
    if !state.is_empty() { lines.push(format!("状态：{}", state)); }
    let fp = s(&get(&console, "fingerprint"));
    if !fp.is_empty() { lines.push(format!("指纹：{}", fp)); }
    lines.push(String::new());
    lines.push(if lang != "en" {
        "提示：控制台连接有时效，过期后重新打开本页获取。".into()
    } else {
        "Hint: console connections expire; reopen this page to refresh.".into()
    });
    json!({"ok": true, "text": lines.join("\n")})
}
fn console_handler(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() { return reply("请先选一台实例。".into(), back_kb("o:instances")); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:instances")); }
    let mut sub = Map::new();
    sub.insert("name".into(), json!(name_of(&inst)));
    sub.insert("console".into(), get(inp, "console"));
    sub.insert("lang".into(), get(inp, "lang"));
    reply(s(&get(&d(&fmt_console(&sub)), "text")), back_kb("o:instances"))
}
fn reauth_input(inp: &Map<String, Value>) -> Value {
    let pending = d(&get(inp, "pending"));
    let action = s(&get(&pending, "action"));
    if pending.is_empty() || action.is_empty() {
        return reply_kw("确认已过期，请重新操作。".into(), back_kb("o:menu"),
                        json!({"pending": null}));
    }
    let ttl = parse_int(&get(inp, "ttl"), Some(REAUTH_TTL)).unwrap_or(REAUTH_TTL);
    let ttl = if ttl == 0 { REAUTH_TTL } else { ttl };
    let max_try = parse_int(&get(inp, "max_attempts"), Some(REAUTH_MAX)).unwrap_or(REAUTH_MAX);
    let max_try = if max_try == 0 { REAUTH_MAX } else { max_try };
    let now = parse_int(&get(inp, "now"), Some(0)).unwrap_or(0);
    let created = parse_int(&get(&pending, "created"), Some(0)).unwrap_or(0);
    if now - created > ttl {
        return reply_kw("确认已超时，请重新操作。".into(), back_kb("o:menu"),
                        json!({"pending": null}));
    }
    if !truthy(&get(inp, "hash_configured")) {
        return reply_kw("⚠️ 未配置管理员密码哈希，无法二次确认。".into(), back_kb("o:menu"),
                        json!({"pending": null,
                               "logs": ["warning: reauth hash not configured"]}));
    }
    let idx = match parse_int(&get(&pending, "idx"), None) {
        Some(i) => i,
        None => {
            let tail = action.rsplit(':').next().unwrap_or("");
            parse_int(&Value::String(tail.to_string()), Some(-1)).unwrap_or(-1)
        }
    };
    if truthy(&get(inp, "valid")) {
        return reply_kw("✅ 已确认，正在执行。".into(), back_kb("o:menu"),
                        json!({"pending": null,
                               "confirm": {"action": action, "idx": idx},
                               "calls": ["mark", "log", "confirm"]}));
    }
    let attempts = parse_int(&get(&pending, "attempts"), Some(0)).unwrap_or(0) + 1;
    if attempts >= max_try {
        return reply_kw(format!("❌ 密码输错 {} 次，已取消本次操作。", max_try),
                        back_kb("o:menu"),
                        json!({"pending": null, "attempts": attempts,
                               "logs": ["warning: reauth failed"]}));
    }
    let mut new_pending = pending.clone();
    new_pending.insert("attempts".into(), json!(attempts));
    reply_kw(format!("❌ 密码不正确，还可重试 {} 次，请重新输入管理员密码。", max_try - attempts),
             json!([[btn("❌ 取消", "x")]]),
             json!({"pending": Value::Object(new_pending), "attempts": attempts,
                    "logs": ["warning: reauth failed"]}))
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "bark_command" => bark_command(inp),
        "bark_callback" => bark_callback(inp),
        "bark_url_input" => bark_url_input(inp),
        "bark_key_input" => bark_key_input(inp),
        "gfw_line" => gfw_line(inp),
        "fmt_gfw" => fmt_gfw(inp),
        "autoip_handler" => autoip_handler(inp),
        "gfw_notify_chat" => gfw_notify_chat(inp),
        "gfw_thread" => gfw_thread(inp),
        "gfw_callback" => gfw_callback(inp),
        "gfw_key_input" => gfw_key_input(inp),
        "gfw_job" => gfw_job(inp),
        "mfa_handler" => mfa_handler(inp),
        "batch_text" => batch_text(inp),
        "batch_handler" => batch_handler(inp),
        "batch_toggle" => batch_toggle(inp),
        "batch_next" => batch_next(inp),
        "batch_action" => batch_action(inp),
        "batch_result" => batch_result(inp),
        "rename_handler" => rename_handler(inp),
        "dd_start_handler" => dd_start_handler(inp),
        "dd_prompt" => dd_prompt(inp),
        "console_handler" => console_handler(inp),
        "fmt_console" => fmt_console(inp),
        "reauth_input" => reauth_input(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let parsed: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    let obj = match parsed.as_object() {
        Some(o) => o.clone(),
        None => fail("bad_input", "envelope must be an object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match obj.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op must be a string"),
    };
    let input = obj.get("input").cloned().unwrap_or(json!({}));
    let inp = match input.as_object() {
        Some(o) => o.clone(),
        None => fail("bad_input", "input must be an object"),
    };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn envelope_ops_exist() {
        let inp = Map::new();
        assert!(dispatch("bark_command", &inp).is_some());
        assert!(dispatch("reauth_input", &inp).is_some());
        assert!(dispatch("nope", &inp).is_none());
    }
    #[test]
    fn bark_key_not_echoed() {
        let mut inp = Map::new();
        inp.insert("text_len".into(), json!(32));
        inp.insert("cfg".into(), json!({"enabled": true, "url": "https://api.day.app"}));
        let r = bark_key_input(&inp);
        assert!(s(&r["text"]).contains("不回显"));
        assert_eq!(r["cfg"]["key_len"], json!(32));
    }
    #[test]
    fn gfw_job_skips_unconfigured() {
        let inp = Map::new();
        assert_eq!(gfw_job(&inp)["action"], json!("skip"));
    }
    #[test]
    fn reauth_attempts() {
        let mut inp = Map::new();
        inp.insert("pending".into(), json!({"action": "deluser:2", "created": 100, "attempts": 2}));
        inp.insert("now".into(), json!(120));
        inp.insert("hash_configured".into(), json!(true));
        inp.insert("valid".into(), json!(false));
        let r = reauth_input(&inp);
        assert!(s(&r["text"]).contains("输错 3 次"));
    }
}
