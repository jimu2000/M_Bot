//! Batch106 pure-logic core: tgbot/handlers last (VERSION 3.55, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time is an input, password is presence only and never echoed.
use serde_json::{json, Map, Value};
use std::io::Read;

const CPU_SEMAPHORE: i64 = 2;
const CPU_COOLDOWN_SECONDS: f64 = 60.0;
const INSTANCE_GONE_ZH: &str = "⌛ 实例已过期，请重新打开实例列表。";
const INSTANCE_GONE_EN: &str = "⌛ Instance expired; reopen the instance list.";
const NOT_IMPLEMENTED_ZH: &str = "🚧 该功能尚未实现。";
const NOT_IMPLEMENTED_EN: &str = "🚧 This feature is not implemented yet.";
const CANCEL_ZH: &str = "已取消。";
const CANCEL_EN: &str = "Cancelled.";
const UNKNOWN_COMMAND_ZH: &str = "❓ 未知命令，发送 /help 查看帮助。";
const UNKNOWN_COMMAND_EN: &str = "❓ Unknown command; send /help for help.";
const MESSAGE_GONE_ZH: &str = "⌛ 原消息已不存在，请重新打开菜单。";
const MESSAGE_GONE_EN: &str = "⌛ The original message is gone; reopen the menu.";
const DETECTING_ZH: &str = "检测中…";
const DETECTING_EN: &str = "Detecting…";
const DISPATCH_ACTIONS: [&str; 8] = ["ip", "resize", "rename", "dd",
    "console", "bootswap", "bootbackup", "bootbackup-del"];
const CORE_ACTIONS: [&str; 4] = ["start", "stop", "restart", "terminate"];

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
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    if v.is_boolean() { None } else { v.as_f64() }
}
fn int_like(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else { n.as_f64().map(|f| f as i64) }
        }
        Value::String(t) => {
            let t = t.trim();
            let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
            if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) {
                t.parse::<i64>().ok()
            } else { None }
        }
        _ => None,
    }
}
fn lang_of(inp: &Value) -> &'static str {
    if s(get(inp, "lang")) == "en" { "en" } else { "zh" }
}
fn btn(text: &str, data: &str) -> Value {
    json!({"text": text, "callback_data": data})
}
fn back_kb(lang: &str) -> Value {
    json!([[btn(if lang == "en" { "⬅️ Back" } else { "⬅️ 返回菜单" },
                "o:menu")]])
}
fn fmt_error(err: &Value) -> String {
    let e = s(err);
    format!("❌ {}", if e.is_empty() { "未知错误" } else { e })
}
fn stage_of(inp: &Value) -> &str { s(get(inp, "error_stage")) }
fn unwrap_data(data: &Value) -> Value {
    if let Some(inner) = data.get("data") {
        if data.is_object() { return inner.clone(); }
    }
    if truthy(data) { data.clone() } else { json!({}) }
}
fn inst_name(inst: &Value) -> String {
    let inst = unwrap_data(inst);
    let n = s(get(&inst, "display_name"));
    if !n.is_empty() { return n.to_string(); }
    let n = s(get(&inst, "name"));
    if !n.is_empty() { return n.to_string(); }
    "?".to_string()
}
fn inst_id(inst: &Value) -> String {
    let inst = unwrap_data(inst);
    s(get(&inst, "id")).to_string()
}
fn inst_state(inst: &Value) -> String {
    let inst = unwrap_data(inst);
    for k in ["state", "lifecycle_state", "lifecycle-state"] {
        let v = s(get(&inst, k));
        if !v.is_empty() { return v.to_string(); }
    }
    "?".to_string()
}
fn inst_ip(inst: &Value) -> String {
    let inst = unwrap_data(inst);
    for k in ["public-ip", "public_ip", "ip"] {
        let v = s(get(&inst, k));
        if !v.is_empty() { return v.to_string(); }
    }
    String::new()
}
fn verb(action: &str, lang: &str) -> String {
    let pair = match action {
        "start" => Some(("开机", "start")),
        "stop" => Some(("关机", "stop")),
        "restart" => Some(("重启", "restart")),
        "terminate" => Some(("删除", "terminate")),
        "delete" => Some(("删除", "delete")),
        "resize" => Some(("调整规格", "resize")),
        "rename" => Some(("改名", "rename")),
        "changeip" | "ip" => Some(("换 IP", "change IP")),
        "resume" => Some(("恢复", "resume")),
        "boot" => Some(("开机", "boot")),
        "dd" => Some(("DD 重装", "DD reinstall")),
        "console" => Some(("控制台", "console")),
        "bootswap" => Some(("换启动盘", "swap boot volume")),
        "bootbackup" => Some(("启动盘备份", "boot backup")),
        "bootbackup-del" => Some(("删除启动盘备份", "delete boot backup")),
        _ => None,
    };
    match pair {
        Some(p) => if lang == "en" { p.1 } else { p.0 }.to_string(),
        None => action.to_string(),
    }
}
fn escape_html(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}
fn actions_kb(lang: &str, idx: i64, state: &str) -> Value {
    let mut rows: Vec<Value> = Vec::new();
    let upper = state.to_uppercase();
    if upper == "RUNNING" {
        rows.push(json!([
            btn(if lang == "zh" { "⏹️ 关机" } else { "⏹️ Stop" },
                &format!("i:action:stop:{idx}")),
            btn(if lang == "zh" { "🔄 重启" } else { "🔄 Restart" },
                &format!("i:action:restart:{idx}"))]));
    } else if upper == "STOPPED" {
        rows.push(json!([
            btn(if lang == "zh" { "▶️ 开机" } else { "▶️ Start" },
                &format!("i:action:start:{idx}"))]));
    }
    rows.push(json!([
        btn(if lang == "zh" { "🗑️ 删除" } else { "🗑️ Terminate" },
            &format!("i:action:terminate:{idx}"))]));
    rows.push(json!([
        btn(if lang == "zh" { "⬅️ 返回列表" } else { "⬅️ Back to list" },
            "i:refresh")]));
    Value::Array(rows)
}
fn confirm_kb(lang: &str, action: &str, idx: i64) -> Value {
    json!([[btn(if lang == "zh" { "✅ 确认" } else { "✅ Confirm" },
                &format!("confirm:{action}:{idx}")),
            btn(if lang == "zh" { "✖️ 取消" } else { "✖️ Cancel" },
                "x:cancel")]])
}
fn domain_names(value: &Value) -> Vec<String> {
    let mut names = Vec::new();
    let items = if value.is_object() {
        list(get(value, "domains"))
    } else {
        list(value)
    };
    for item in items {
        if let Some(name) = item.as_str() {
            if !name.is_empty() { names.push(name.to_string()); }
        } else if item.is_object() {
            let name = s(get(&item, "name"));
            let name = if name.is_empty() { s(get(&item, "domain")) }
                       else { name };
            if !name.is_empty() { names.push(name.to_string()); }
        }
    }
    names
}
fn detail_text(lang: &str, detail: &Value, ip: &str, cpu_display: &str,
               os_version: &str, domains: &[String],
               password_present: bool) -> String {
    let detail = unwrap_data(detail);
    let name = inst_name(&detail);
    let state = inst_state(&detail);
    let shape_raw = s(get(&detail, "shape"));
    let shape = shape_raw.strip_prefix("VM.Standard.").unwrap_or(shape_raw);
    let mut lines: Vec<String> = Vec::new();
    if lang == "en" {
        lines.push(format!("🖥️ {name}"));
        lines.push(format!("State: {state}"));
        if !shape.is_empty() { lines.push(format!("Shape: {shape}")); }
        lines.push(format!("Public IP: {}",
                           if ip.is_empty() { "—" } else { ip }));
        lines.push(format!("CPU: {}",
                           if cpu_display.is_empty() { "unknown" }
                           else { cpu_display }));
        lines.push(format!("OS: {}",
                           if os_version.is_empty() { "unknown" }
                           else { os_version }));
        lines.push(format!("Domains: {}",
                           if domains.is_empty() { "—".to_string() }
                           else { domains.join(", ") }));
        lines.push(format!("Password: {}",
                           if password_present { "set" } else { "not set" }));
    } else {
        lines.push(format!("🖥️ {name}"));
        lines.push(format!("状态：{state}"));
        if !shape.is_empty() { lines.push(format!("规格：{shape}")); }
        lines.push(format!("公网 IP：{}",
                           if ip.is_empty() { "—" } else { ip }));
        lines.push(format!("CPU：{}",
                           if cpu_display.is_empty() { "未知" }
                           else { cpu_display }));
        lines.push(format!("系统：{}",
                           if os_version.is_empty() { "未知" }
                           else { os_version }));
        lines.push(format!("域名：{}",
                           if domains.is_empty() { "—".to_string() }
                           else { domains.join("、") }));
        lines.push(format!("密码：{}",
                           if password_present { "已设置" }
                           else { "未设置" }));
    }
    lines.join("\n")
}
fn parse_callback(data: &str) -> (String, Option<i64>, String) {
    let parts: Vec<&str> = if data.is_empty() {
        Vec::new()
    } else {
        data.split(':').collect()
    };
    let known: Vec<&str> = DISPATCH_ACTIONS.iter().chain(CORE_ACTIONS.iter())
        .chain(["detail", "changeip"].iter()).copied().collect();
    for (i, part) in parts.iter().enumerate() {
        if known.contains(part) {
            let rest = &parts[i + 1..];
            let idx = rest.first()
                .and_then(|v| int_like(&json!(*v)));
            let tail = if rest.len() > 1 { rest[1..].join(":") }
                       else { String::new() };
            return (part.to_string(), idx, tail);
        }
    }
    if parts.len() >= 2 {
        let last_idx = int_like(&json!(parts[parts.len() - 1]));
        let action = if last_idx.is_some() {
            parts[parts.len() - 2]
        } else {
            parts[0]
        };
        return (action.to_string(), last_idx, String::new());
    }
    (String::new(), None, String::new())
}

fn cpu_deduped(inp: &Value) -> Value {
    let mut inst_id = s(get(inp, "id")).to_string();
    if inst_id.is_empty() {
        inst_id = s(get(inp, "instance_id")).to_string();
    }
    let host = s(get(inp, "host")).to_string();
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let tasks = dict(get(inp, "tasks"));
    let cooldown_in = get(inp, "cooldown").clone();
    let mut cooldown = dict(&cooldown_in);
    if let Some(until) = num(&cooldown_in) {
        cooldown = Map::new();
        if !inst_id.is_empty() {
            cooldown.insert(inst_id.clone(), json!({"until": until}));
        }
    }
    let state = |tasks: &Map<String, Value>,
                 cooldown: &Map<String, Value>| {
        json!({"tasks": Value::Object(tasks.clone()),
               "cooldown": Value::Object(cooldown.clone())})
    };
    if inst_id.is_empty() {
        return json!({"ok": true, "id": inst_id, "host": host,
            "semaphore": CPU_SEMAPHORE, "model": null, "cached": false,
            "deduped": false, "cooldown_until": null, "calls": [],
            "state": state(&tasks, &cooldown)});
    }
    if let Some(task) = tasks.get(&inst_id) {
        if truthy(task) {
            let model = s(get(task, "model"));
            return json!({"ok": true, "id": inst_id, "host": host,
                "semaphore": CPU_SEMAPHORE,
                "model": if model.is_empty() { Value::Null }
                         else { json!(model) },
                "cached": false, "deduped": true, "cooldown_until": null,
                "calls": ["await_task", "cleanup_shield"],
                "state": state(&tasks, &cooldown)});
        }
    }
    let entry = cooldown.get(&inst_id).cloned().unwrap_or(Value::Null);
    let until = num(get(&entry, "until"))
        .or_else(|| num(get(&entry, "expires_at")));
    if let Some(until) = until {
        if now < until {
            let mut model = s(get(&entry, "model")).to_string();
            if model.is_empty() {
                model = s(get(inp, "cached_model")).to_string();
            }
            return json!({"ok": true, "id": inst_id, "host": host,
                "semaphore": CPU_SEMAPHORE,
                "model": if model.is_empty() { Value::Null }
                         else { json!(model) },
                "cached": true, "deduped": false,
                "cooldown_until": until, "calls": [],
                "state": state(&tasks, &cooldown)});
        }
    }
    let stage = stage_of(inp);
    let model = if stage == "detect" || stage == "other" {
        String::new()
    } else {
        s(get(inp, "model")).to_string()
    };
    let (model_v, cooldown_until) = if model.is_empty() {
        let until = now + CPU_COOLDOWN_SECONDS;
        cooldown.insert(inst_id.clone(), json!({"until": until}));
        (Value::Null, json!(until))
    } else {
        cooldown.remove(&inst_id);
        (json!(model), Value::Null)
    };
    json!({"ok": true, "id": inst_id, "host": host,
        "semaphore": CPU_SEMAPHORE, "model": model_v, "cached": false,
        "deduped": false, "cooldown_until": cooldown_until,
        "calls": ["semaphore_acquire", "detect_cpu", "cleanup_shield"],
        "state": state(&tasks, &cooldown)})
}

fn clear_cpu_pending(inp: &Value) -> Value {
    let mut state = dict(get(inp, "state"));
    let pending = state.remove("_cpu_pending_msg").unwrap_or(Value::Null);
    json!({"ok": true, "cleared": !pending.is_null(),
           "pending_message_id": pending, "calls": [],
           "state": Value::Object(state)})
}

fn refresh_cpu_later(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let stage = stage_of(inp);
    let mut detail = get(inp, "detail").clone();
    if !detail.is_object() {
        detail = get(inp, "inst").clone();
    }
    let mut ip = s(get(inp, "ip")).to_string();
    if ip.is_empty() { ip = inst_ip(&detail); }
    let idx = int_like(get(inp, "idx")).unwrap_or(0);
    let mut state = dict(get(inp, "state"));
    let mut pending = get(inp, "pending").clone();
    if pending.is_null() {
        pending = state.get("_cpu_pending_msg").cloned()
            .unwrap_or(Value::Null);
    }
    let message_id = get(inp, "message_id").clone();
    let model = if stage == "model" {
        String::new()
    } else {
        s(get(inp, "model")).to_string()
    };
    let os_version = if stage == "os" {
        let v = s(get(inp, "os_cached"));
        if v.is_empty() { s(get(inp, "cached_os")).to_string() }
        else { v.to_string() }
    } else {
        let v = s(get(inp, "os_version"));
        if v.is_empty() { s(get(inp, "os_cached")).to_string() }
        else { v.to_string() }
    };
    let mut domains = domain_names(get(inp, "domains"));
    if domains.is_empty() {
        domains = domain_names(get(inp, "domain"));
    }
    let password_present = truthy(get(inp, "password_present"));
    let base = |edited: bool, stale: bool, raised: bool, text: String,
                keyboard: Value, calls: Value,
                state: &Map<String, Value>| {
        json!({"ok": true, "lang": lang, "idx": idx,
            "model": if model.is_empty() { Value::Null }
                     else { json!(model) },
            "os_version": os_version, "domains": domains,
            "password_present": password_present,
            "cpu_error": model.is_empty(), "cached": model.is_empty(),
            "parse_mode": "HTML", "edited": edited, "stale": stale,
            "raised": raised, "text": text, "keyboard": keyboard,
            "calls": calls, "state": Value::Object(state.clone())})
    };
    if !pending.is_null() && !message_id.is_null() && pending != message_id {
        return base(false, true, false, String::new(), json!([]),
                    json!([]), &state);
    }
    state.remove("_cpu_pending_msg");
    let text = detail_text(lang, &detail, &ip, &model, &os_version,
                           &domains, password_present);
    let keyboard = actions_kb(lang, idx, &inst_state(&detail));
    if stage == "bad_request" {
        let err = s(get(inp, "error")).to_lowercase();
        let swallowed = err.contains("not modified")
            || err.contains("not found");
        return base(false, false, !swallowed, text, keyboard,
                    json!(["edit"]), &state);
    }
    base(true, false, false, text, keyboard, json!(["edit"]), &state)
}

fn detail_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let data = s(get(inp, "data")).to_string();
    let (_action, parsed_idx, _tail) = parse_callback(&data);
    let mut idx = parsed_idx.or_else(|| int_like(get(inp, "idx")));
    let inst = get(inp, "inst").clone();
    let gone_text = if lang == "en" { INSTANCE_GONE_EN }
                    else { INSTANCE_GONE_ZH };
    if !inst.is_object() || dict(&inst).is_empty() {
        return json!({"ok": true, "answer": true, "data": data, "idx": idx,
            "gone": true, "text": gone_text, "keyboard": back_kb(lang),
            "calls": ["answer", "edit"], "lang": lang});
    }
    let idx_v = idx.unwrap_or(0);
    idx = Some(idx_v);
    let stage = stage_of(inp);
    let pair = get(inp, "pair").clone();
    let mut detail = Value::Null;
    let mut pair_ip = String::new();
    if pair.is_object() {
        detail = get(&pair, "detail").clone();
        pair_ip = s(get(&pair, "ip")).to_string();
    } else if let Some(items) = pair.as_array() {
        if !items.is_empty() {
            detail = items[0].clone();
            if items.len() > 1 { pair_ip = s(&items[1]).to_string(); }
        }
    }
    if detail.is_null() {
        detail = get(inp, "detail").clone();
    }
    if (stage == "detail" || stage == "other")
        && !get(inp, "detail_error").is_null() {
        return json!({"ok": true, "answer": true, "data": data, "idx": idx,
            "gone": false, "text": fmt_error(get(inp, "detail_error")),
            "keyboard": back_kb(lang), "calls": ["answer", "edit"],
            "lang": lang});
    }
    if !detail.is_object() || dict(&detail).is_empty() {
        detail = inst.clone();
    }
    let mut ip = pair_ip;
    if ip.is_empty() { ip = s(get(inp, "ip")).to_string(); }
    if ip.is_empty() { ip = inst_ip(&inst); }
    if stage == "ip" { ip = String::new(); }
    let (domains, domain_unknown) = if stage == "domain" {
        (Vec::new(), true)
    } else {
        let mut names = domain_names(get(inp, "domain"));
        if names.is_empty() {
            names = domain_names(get(inp, "domains"));
        }
        (names, false)
    };
    let state_name = inst_state(&detail);
    let cpu_cached = get(inp, "cpu_cached").clone();
    let mut model = String::new();
    if let Some(m) = cpu_cached.as_str() {
        model = m.to_string();
    } else if cpu_cached.is_object() {
        model = s(get(&cpu_cached, "model")).to_string();
    }
    if model.is_empty() {
        model = s(get(inp, "cpu_model")).to_string();
    }
    if model.is_empty() {
        model = s(get(&detail, "cpu_model")).to_string();
    }
    let host = s(get(inp, "host"));
    let pending_cpu = state_name.to_uppercase() == "RUNNING"
        && !ip.is_empty() && !truthy(&cpu_cached) && !host.is_empty();
    let display = if pending_cpu {
        if lang == "en" { DETECTING_EN } else { DETECTING_ZH }.to_string()
    } else {
        model.clone()
    };
    let os_version = {
        let v = s(get(inp, "os_cached"));
        if v.is_empty() { s(get(inp, "os_version")).to_string() }
        else { v.to_string() }
    };
    let password_present = truthy(get(inp, "password_present"));
    let text = detail_text(lang, &detail, &ip, &display, &os_version,
                           &domains, password_present);
    let mut message_id = get(inp, "message_id").clone();
    if message_id.is_null() {
        message_id = get(inp, "pending_message_id").clone();
    }
    let pending_refresh = pending_cpu && !message_id.is_null();
    let calls = if pending_refresh {
        json!(["answer", "edit", "create_refresh_task"])
    } else {
        json!(["answer", "edit"])
    };
    json!({"ok": true, "answer": true, "data": data, "idx": idx,
        "gone": false, "text": text,
        "keyboard": actions_kb(lang, idx_v, &state_name),
        "calls": calls, "lang": lang, "state": state_name, "ip": ip,
        "domains": domains, "domain_unknown": domain_unknown,
        "cpu": {"model": if model.is_empty() { Value::Null }
                          else { json!(model) },
                "cached": truthy(&cpu_cached), "pending": pending_cpu,
                "display": display,
                "error": model.is_empty() && !pending_cpu},
        "os_version": os_version, "password_present": password_present,
        "parse_mode": "HTML", "pending_refresh": pending_refresh,
        "pending_message_id": if pending_refresh { message_id }
                               else { Value::Null }})
}

fn action_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let data = s(get(inp, "data")).to_string();
    let (mut action, parsed_idx, _tail) = parse_callback(&data);
    if action.is_empty() {
        action = s(get(inp, "action")).to_string();
    }
    let idx = parsed_idx
        .or_else(|| int_like(get(inp, "idx"))).unwrap_or(0);
    let inst = get(inp, "inst").clone();
    let gone_text = if lang == "en" { INSTANCE_GONE_EN }
                    else { INSTANCE_GONE_ZH };
    let not_impl = if lang == "en" { NOT_IMPLEMENTED_EN }
                   else { NOT_IMPLEMENTED_ZH };
    if !inst.is_object() || dict(&inst).is_empty() {
        return json!({"ok": true, "answer": true, "data": data,
            "action": action, "idx": idx, "lang": lang, "gone": true,
            "name": "", "item": "", "handled": false, "text": gone_text,
            "keyboard": back_kb(lang),
            "calls": ["answer", "clear_cpu_pending", "edit"],
            "register": null, "pending_idx": null});
    }
    let unwrapped = unwrap_data(&inst);
    let mut name = s(get(&unwrapped, "display_name")).to_string();
    if name.is_empty() {
        name = s(get(&unwrapped, "name")).to_string();
    }
    if name.is_empty() {
        let id = inst_id(&inst);
        name = if id.is_empty() {
            "?".to_string()
        } else {
            id.chars().skip(id.chars().count().saturating_sub(4)).collect()
        };
    }
    if DISPATCH_ACTIONS.contains(&action.as_str()) {
        let item = if action == "ip" { "changeip" } else { &action };
        let handled = match inp.get("dispatch_handled") {
            None => true,
            Some(v) => truthy(v),
        };
        if !handled {
            return json!({"ok": true, "answer": true, "data": data,
                "action": action, "idx": idx, "lang": lang, "gone": false,
                "name": name, "item": item, "handled": false,
                "text": not_impl, "keyboard": back_kb(lang),
                "calls": ["answer", "clear_cpu_pending",
                          "dispatch_extra", "edit"],
                "register": null, "pending_idx": idx});
        }
        return json!({"ok": true, "answer": true, "data": data,
            "action": action, "idx": idx, "lang": lang, "gone": false,
            "name": name, "item": item, "handled": true, "text": "",
            "keyboard": [],
            "calls": ["answer", "clear_cpu_pending", "dispatch_extra"],
            "register": null, "pending_idx": idx});
    }
    if !CORE_ACTIONS.contains(&action.as_str()) {
        return json!({"ok": true, "answer": true, "data": data,
            "action": action, "idx": idx, "lang": lang, "gone": false,
            "name": name, "item": action, "handled": false,
            "text": not_impl, "keyboard": back_kb(lang),
            "calls": ["answer", "clear_cpu_pending", "edit"],
            "register": null, "pending_idx": null});
    }
    let verb_text = verb(&action, lang);
    if action == "terminate" {
        let escaped = escape_html(&name);
        let text = if lang == "en" {
            format!("⚠️ Terminate instance <b>{escaped}</b>?\n\
                     This cannot be undone.")
        } else {
            format!("⚠️ 确认删除实例 <b>{escaped}</b>？\n此操作不可恢复。")
        };
        return json!({"ok": true, "answer": true, "data": data,
            "action": action, "idx": idx, "lang": lang, "gone": false,
            "name": name, "item": action, "handled": true, "text": text,
            "keyboard": confirm_kb(lang, &action, idx),
            "calls": ["answer", "clear_cpu_pending", "register_confirm",
                      "edit"],
            "register": {"kind": "terminate", "target": inst_id(&inst)},
            "pending_idx": null, "parse_mode": "HTML"});
    }
    let text = if lang == "en" {
        format!("Confirm {verb_text} instance {name}?")
    } else {
        format!("确认{verb_text}实例 {name}？")
    };
    json!({"ok": true, "answer": true, "data": data, "action": action,
        "idx": idx, "lang": lang, "gone": false, "name": name,
        "item": action, "handled": true, "text": text,
        "keyboard": confirm_kb(lang, &action, idx),
        "calls": ["answer", "clear_cpu_pending", "edit"],
        "register": null, "pending_idx": null})
}

fn confirm_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let data = s(get(inp, "data")).to_string();
    let (mut action, parsed_idx, mut tail) = parse_callback(&data);
    if action.is_empty() {
        action = s(get(inp, "action")).to_string();
    }
    let idx = parsed_idx
        .or_else(|| int_like(get(inp, "idx"))).unwrap_or(0);
    if tail.is_empty() {
        tail = s(get(inp, "tail")).to_string();
    }
    let stage = stage_of(inp);
    let inst = get(inp, "inst").clone();
    let gone_text = if lang == "en" { INSTANCE_GONE_EN }
                    else { INSTANCE_GONE_ZH };
    let not_impl = if lang == "en" { NOT_IMPLEMENTED_EN }
                   else { NOT_IMPLEMENTED_ZH };
    let verb_text = verb(&action, lang);
    let base = |gone: bool, name: String, handled: bool, text: String,
                keyboard: Value, calls: Value, cleared: Value| {
        json!({"ok": true, "answer": true, "data": data, "action": action,
            "idx": idx, "tail": tail, "verb": verb_text, "lang": lang,
            "gone": gone, "name": name, "handled": handled, "text": text,
            "keyboard": keyboard, "calls": calls, "cleared": cleared})
    };
    if !CORE_ACTIONS.contains(&action.as_str()) {
        let handled = match inp.get("extra_handled") {
            None => true,
            Some(v) => truthy(v),
        };
        if !handled {
            return base(false, String::new(), false, not_impl.to_string(),
                        back_kb(lang),
                        json!(["answer", "handle_confirm_extra", "edit"]),
                        json!([]));
        }
        let name = if inst.is_object() { inst_name(&inst) }
                   else { String::new() };
        return base(false, name, true, String::new(), json!([]),
                    json!(["answer", "handle_confirm_extra"]), json!([]));
    }
    if !inst.is_object() || dict(&inst).is_empty() {
        return base(true, String::new(), false, gone_text.to_string(),
                    back_kb(lang), json!(["answer", "edit"]), json!([]));
    }
    let name = inst_name(&inst);
    let profile_error = get(inp, "profile_error").clone();
    if truthy(&profile_error) || stage == "profile" {
        let err = if profile_error.is_string() {
            profile_error.clone()
        } else {
            get(inp, "error").clone()
        };
        return base(false, name, false, fmt_error(&err), back_kb(lang),
                    json!(["answer", "edit"]), json!([]));
    }
    if action == "terminate" {
        let validate = match inp.get("validate") {
            None => json!(true),
            Some(v) => v.clone(),
        };
        let mut validate_ok = validate.clone();
        let mut validate_error = get(inp, "validate_error").clone();
        if !truthy(&validate_error) {
            validate_error = get(inp, "error").clone();
        }
        let mut confirmed_id = s(get(inp, "confirmed_id")).to_string();
        if confirmed_id.is_empty() {
            confirmed_id = s(get(inp, "confirmed")).to_string();
        }
        if validate.is_object() {
            validate_ok = match validate.get("ok") {
                None => json!(true),
                Some(v) => v.clone(),
            };
            if truthy(get(&validate, "error")) {
                validate_error = get(&validate, "error").clone();
            }
            if confirmed_id.is_empty() {
                confirmed_id = s(get(&validate, "confirmed_id")).to_string();
            }
            if confirmed_id.is_empty() {
                confirmed_id = s(get(&validate, "target")).to_string();
            }
        }
        if stage == "validate" {
            validate_ok = json!(false);
        }
        if !truthy(&validate_ok) {
            return base(false, name, false, fmt_error(&validate_error),
                        back_kb(lang), json!(["answer", "edit"]),
                        json!([]));
        }
        if confirmed_id.is_empty() && !tail.is_empty() {
            confirmed_id = tail.clone();
        }
        if !confirmed_id.is_empty() && confirmed_id != inst_id(&inst) {
            let text = if lang == "en" {
                "❌ Target mismatch; reopen the instance list."
            } else {
                "❌ 目标不一致，请重新打开实例列表。"
            };
            return base(false, name, false, text.to_string(),
                        back_kb(lang), json!(["answer", "edit"]),
                        json!([]));
        }
    }
    if stage == "dispatch" || stage == "other" {
        return base(false, name, false, fmt_error(get(inp, "error")),
                    back_kb(lang),
                    json!(["answer", "dispatch_action", "edit"]),
                    json!([]));
    }
    let mut calls = vec!["answer", "dispatch_action", "clear_list_cache",
                         "clear_detail_cache"];
    let mut cleared = vec!["list", "detail"];
    let text = if action == "terminate" {
        calls.push("delete_cpu_cache");
        calls.push("delete_credential");
        cleared.push("cpu");
        cleared.push("credential");
        if lang == "en" {
            format!("✅ Instance {name} terminated.")
        } else {
            format!("✅ 实例 {name} 已删除。")
        }
    } else if lang == "en" {
        format!("✅ {verb_text} done: {name}")
    } else {
        format!("✅ 已{verb_text}：{name}")
    };
    calls.push("edit");
    base(false, name, true, text, back_kb(lang), json!(calls),
         json!(cleared))
}

fn cancel_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true, "answer": true,
           "text": if lang == "en" { CANCEL_EN } else { CANCEL_ZH },
           "keyboard": [], "calls": ["answer", "edit", "forget_live"],
           "lang": lang})
}

fn unknown_command(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true,
           "text": if lang == "en" { UNKNOWN_COMMAND_EN }
                   else { UNKNOWN_COMMAND_ZH },
           "keyboard": [], "calls": ["reply"], "lang": lang})
}

fn error_handler(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let stage = stage_of(inp);
    let err = s(get(inp, "error")).to_lowercase();
    let chat = get(inp, "chat").clone();
    let message = get(inp, "message").clone();
    let notify_error = truthy(get(inp, "notify_error"));
    if stage == "not_modified" || err.contains("not modified")
        || err.contains("query is too old") || err.contains("query too old") {
        return json!({"ok": true, "lang": lang, "action": "debug",
            "text": "", "keyboard": [], "calls": [], "logs": ["debug"],
            "swallowed": false});
    }
    if stage == "message_gone" || err.contains("message to edit not found")
        || err.contains("message not found") {
        let text = if lang == "en" { MESSAGE_GONE_EN }
                   else { MESSAGE_GONE_ZH };
        if truthy(&chat) {
            return json!({"ok": true, "lang": lang, "action": "send",
                "text": text, "keyboard": [], "calls": ["send_message"],
                "logs": ["warning"], "swallowed": notify_error});
        }
        return json!({"ok": true, "lang": lang, "action": "none",
            "text": text, "keyboard": [], "calls": [],
            "logs": ["warning"], "swallowed": false});
    }
    let text = fmt_error(get(inp, "error"));
    if truthy(&message) {
        return json!({"ok": true, "lang": lang, "action": "reply",
            "text": text, "keyboard": [], "calls": ["reply"],
            "logs": ["exception"], "swallowed": notify_error});
    }
    json!({"ok": true, "lang": lang, "action": "none", "text": text,
        "keyboard": [], "calls": [], "logs": ["exception"],
        "swallowed": false})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "cpu_deduped" => cpu_deduped(inp),
        "clear_cpu_pending" => clear_cpu_pending(inp),
        "refresh_cpu_later" => refresh_cpu_later(inp),
        "detail_callback" => detail_callback(inp),
        "action_callback" => action_callback(inp),
        "confirm_callback" => confirm_callback(inp),
        "cancel_callback" => cancel_callback(inp),
        "unknown_command" => unknown_command(inp),
        "error_handler" => error_handler(inp),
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
    fn cpu_cooldown_and_dedup() {
        let r = cpu_deduped(&json!({"id": "i1", "now": 100,
            "model": null}));
        assert_eq!(num(get(&r, "cooldown_until")), Some(160.0));
        let r = cpu_deduped(&json!({"id": "i1", "now": 100,
            "tasks": {"i1": {"model": "EPYC"}}}));
        assert_eq!(get(&r, "deduped").as_bool(), Some(true));
        assert_eq!(s(get(&r, "model")), "EPYC");
    }
    #[test]
    fn detail_pending_cpu() {
        let r = detail_callback(&json!({"data": "i:detail:0",
            "inst": {"id": "i1", "display_name": "ARM_1",
                     "state": "RUNNING", "public-ip": "203.0.113.10"},
            "host": "203.0.113.10", "message_id": 7}));
        assert_eq!(get(&r, "pending_refresh").as_bool(), Some(true));
        assert_eq!(s(get(get(&r, "cpu"), "display")), DETECTING_ZH);
    }
    #[test]
    fn terminate_escape_and_confirm() {
        let r = action_callback(&json!({"data": "i:action:terminate:0",
            "inst": {"id": "i1", "display_name": "a<b>&c"}}));
        assert!(s(get(&r, "text")).contains("a&lt;b&gt;&amp;c"));
        let r = confirm_callback(&json!({"data": "confirm:terminate:0",
            "inst": {"id": "i1", "display_name": "ARM_1"},
            "confirmed_id": "other"}));
        assert_eq!(get(&r, "handled").as_bool(), Some(false));
    }
    #[test]
    fn error_handler_branches() {
        let r = error_handler(&json!({"error": "message is not modified",
            "message": {"id": 1}}));
        assert_eq!(s(get(&r, "action")), "debug");
        let r = error_handler(&json!({"error_stage": "message_gone",
            "chat": {"id": 42}, "notify_error": true}));
        assert_eq!(s(get(&r, "action")), "send");
        assert_eq!(get(&r, "swallowed").as_bool(), Some(true));
    }
}
