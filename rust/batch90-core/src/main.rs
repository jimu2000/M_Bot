use serde_json::{json, Map, Value};
use std::io::{self, Read};

const LOG_TAIL_LINES: usize = 30;
const LOG_MAX_CHARS: usize = 3500;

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
fn d(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn lst(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn get<'a>(m: &'a Map<String, Value>, k: &str) -> Value {
    m.get(k).cloned().unwrap_or(Value::Null)
}
fn or_val(opts: &[Value]) -> Value {
    for o in opts { if truthy(o) { return o.clone(); } }
    Value::Null
}
fn num(v: &Value, default: f64) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(default),
        Value::String(t) => t.trim().parse::<f64>().unwrap_or(default),
        _ => default,
    }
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
fn tail_idx(data: &Value) -> i64 {
    let text = s(data);
    let parts: Vec<&str> = text.split(':').collect();
    parse_int(&Value::String(parts.last().unwrap_or(&"").to_string()), Some(-1)).unwrap_or(-1)
}
fn at(items: &Value, idx: i64) -> Option<Value> {
    let items = lst(items);
    if idx >= 0 && (idx as usize) < items.len() { Some(items[idx as usize].clone()) } else { None }
}
fn name_of(item: &Value) -> String { name_of_def(item, "?") }
fn name_of_def(item: &Value, default: &str) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "name"), get(&m, "display_name"), get(&m, "display-name")]);
    if truthy(&v) { s(&v) } else { default.to_string() }
}
fn state_of(item: &Value) -> String { state_of_def(item, "") }
fn state_of_def(item: &Value, default: &str) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "state"), get(&m, "lifecycle_state"), get(&m, "lifecycle-state")]);
    if truthy(&v) { s(&v) } else { default.to_string() }
}
fn id_of(item: &Value) -> String {
    let m = d(item);
    s(&or_val(&[get(&m, "id"), get(&m, "ocid")]))
}
fn confirm_kb(kind: &str, target: &str) -> Value {
    json!([[btn("✅ 确认", &format!("confirm:{}:{}", kind, target)), btn("❌ 取消", "x")]])
}
fn reply(text: String, keyboard: Value) -> Value {
    json!({"ok": true, "action": "reply", "text": text, "keyboard": keyboard})
}
fn reply_kw(text: String, keyboard: Value, kw: Value) -> Value {
    let mut r = d(&reply(text, keyboard));
    for (k, v) in d(&kw) { r.insert(k, v); }
    Value::Object(r)
}
fn denied_text(inp: &Map<String, Value>) -> String {
    match inp.get("denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        Some(v) if truthy(v) => "❌ 当前账号没有权限执行该操作。".into(),
        _ => String::new(),
    }
}
fn protected_text(name: &str) -> String {
    format!("❌ 不能操作受保护的高级管理员账号「{}」：它不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作。", name)
}
fn hidden_note(hidden: &Value, may: bool) -> String {
    let n = parse_int(hidden, Some(0)).unwrap_or(0);
    if n <= 0 { return String::new(); }
    if may { format!("\n（另有 {} 个受保护账号未显示）", n) }
    else { "\n（部分受保护账号未显示）".into() }
}
fn fmt2(v: &Value) -> String { format!("{:.2}", num(v, 0.0)) }
fn running(instances: &Value) -> Vec<Value> {
    lst(instances).into_iter().filter(|i| state_of(i).to_uppercase() == "RUNNING").collect()
}

// ---- IAM tail ----
fn key_delete(inp: &Map<String, Value>) -> Value {
    let idx = parse_int(&get(inp, "idx"), None).unwrap_or_else(|| tail_idx(&get(inp, "data")));
    let owner = d(&get(inp, "owner"));
    let op = s(&or_val(&[get(&owner, "profile"), get(inp, "stored_profile")]));
    let orr = s(&or_val(&[get(&owner, "region"), get(inp, "stored_region")]));
    let cp = s(&get(inp, "current_profile"));
    let cr = s(&get(inp, "current_region"));
    if (!op.is_empty() && !cp.is_empty() && op != cp)
        || (!orr.is_empty() && !cr.is_empty() && orr != cr) {
        return reply("该 API Key 属于其他账号，请先切换账号。".into(), back_kb("o:users"));
    }
    let key = match at(&get(inp, "keys"), idx) {
        Some(k) => k,
        None => return reply("该 API Key 不存在，请重新打开用户详情。".into(), back_kb("o:users")),
    };
    if truthy(&get(inp, "protected")) {
        return reply(protected_text(&name_of_def(&get(inp, "user"), "")), back_kb("o:users"));
    }
    let dt = denied_text(inp);
    if !dt.is_empty() { return reply(dt, back_kb("o:users")); }
    if truthy(&get(inp, "current_key")) {
        return reply("不能删除该 API Key：它是当前账号正在签名使用的密钥，删了机器人会立刻失联。请先换 API 密钥。".into(), back_kb("o:users"));
    }
    let fp = s(&get(&d(&key), "fingerprint"));
    reply_kw(format!("确认删除 API Key「{}」？删除后使用该密钥的客户端将无法再调用 OCI API。", fp),
             confirm_kb("delapikey", &fp),
             json!({"register": {"kind": "delapikey", "target": fp}}))
}

fn user_delete(inp: &Map<String, Value>) -> Value {
    let user = get(inp, "user");
    let name = name_of(&user);
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    if truthy(&get(inp, "protected")) {
        return reply(protected_text(&name), back_kb("o:users"));
    }
    let dt = denied_text(inp);
    if !dt.is_empty() { return reply(dt, back_kb("o:users")); }
    if truthy(&get(inp, "current_user")) {
        let disp_v = or_val(&[get(inp, "display"), Value::String(name.clone())]);
        let disp = if truthy(&disp_v) { s(&disp_v) } else { name.clone() };
        return reply(format!("不能删除该用户：它是当前账号正在使用的 API 用户（{}），删了机器人会立刻失联。请先换账号或换 API 密钥。", disp), back_kb("o:users"));
    }
    if stage(inp).as_deref() == Some("other") || truthy(&get(inp, "last_admin")) {
        return reply("不能删除该用户：它是租户里最后一个管理员（Administrators 组只剩它一人），删了整个租户就没人能管了。请先把另一个用户加进 Administrators 组，再删除它。".into(), back_kb("o:users"));
    }
    reply_kw(format!("删除用户「{}」前请完整输入用户名确认：", name),
             json!([[btn("❌ 取消", "x")]]),
             json!({"pending": {"kind": "deluser", "idx": idx, "name": name}}))
}

fn emails_handler(inp: &Map<String, Value>) -> Value {
    let dt = denied_text(inp);
    if !dt.is_empty() { return reply(dt, back_kb("o:menu")); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let users = if get(inp, "visible").is_array() { lst(&get(inp, "visible")) }
                else { lst(&get(inp, "users")) };
    let emails: Vec<String> = users.iter()
        .filter(|u| truthy(&get(&d(u), "email")))
        .map(|u| s(&get(&d(u), "email"))).collect();
    let mut text = if emails.is_empty() {
        "没有查到任何用户邮箱。".to_string()
    } else {
        format!("📧 用户邮箱（{} 个）：\n\n{}", emails.len(),
                emails.iter().map(|e| format!("• {}", e)).collect::<Vec<_>>().join("\n"))
    };
    text += &hidden_note(&get(inp, "hidden"), truthy(&get(inp, "may")));
    reply(text, back_kb("o:menu"))
}

fn workflows_handler(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let reqs = lst(&get(inp, "requests"));
    if reqs.is_empty() { return reply("最近没有工作请求记录。".into(), back_kb("o:menu")); }
    let mut lines = vec!["🧾 最近工作请求：".to_string(), String::new()];
    for r in &reqs {
        let r = d(r);
        let status_v = or_val(&[get(&r, "status")]);
        let status = if truthy(&status_v) { s(&status_v) } else { "?".into() };
        let mark = if status.to_uppercase() == "FAILED" { "❌" } else { "•" };
        let accepted: String = s(&get(&r, "accepted")).chars().take(19).collect::<String>().replace('T', " ");
        let op_v = or_val(&[get(&r, "operation"), get(&r, "op")]);
        let op = if truthy(&op_v) { s(&op_v) } else { "?".into() };
        lines.push(format!("{} {}：{}（{}）", mark, op, status, accepted));
    }
    reply(lines.join("\n"), back_kb("o:menu"))
}

fn regions_handler(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let regions = lst(&get(inp, "regions"));
    if regions.is_empty() { return reply("没有查到已订阅区域。".into(), back_kb("o:menu")); }
    let mut lines = vec![format!("🌍 已订阅区域（{} 个）：", regions.len()), String::new()];
    for r in &regions {
        let r = d(r);
        let name_v = or_val(&[get(&r, "name"), get(&r, "region_name"), get(&r, "key")]);
        let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
        let home = if truthy(&get(&r, "is_home")) || truthy(&get(&r, "home")) { "（Home 区域）" } else { "" };
        let status_v = or_val(&[get(&r, "status")]);
        let status = if truthy(&status_v) { s(&status_v) } else { "?".into() };
        lines.push(format!("• {}{}：{}", name, home, status));
    }
    reply(lines.join("\n"), back_kb("o:menu"))
}

fn load_handler(inp: &Map<String, Value>) -> Value {
    let load = d(&get(inp, "load"));
    let parts = lst(&get(&load, "load"));
    let load_s = if parts.is_empty() { "?".to_string() }
                 else { parts.iter().map(|p| s(p)).collect::<Vec<_>>().join("、") };
    let total = get(&load, "mem_total_mb");
    let avail = get(&load, "mem_avail_mb");
    let mem = if !total.is_null() && !avail.is_null() {
        let t = parse_int(&total, Some(0)).unwrap_or(0);
        let a = parse_int(&avail, Some(0)).unwrap_or(0);
        format!("内存：{}/{} MB（可用 {} MB）", t - a, t, a)
    } else { "内存：?".to_string() };
    reply(format!("🖥️ 本机负载：{}\n{}", load_s, mem), back_kb("o:menu"))
}

fn logs_handler(inp: &Map<String, Value>) -> Value {
    let tail = get(inp, "tail");
    let lf_v = or_val(&[get(inp, "log_file")]);
    let log_file = if truthy(&lf_v) { s(&lf_v) } else { "mbot.log".into() };
    if tail.is_null() {
        return reply(format!("日志文件不存在：{}", log_file), back_kb("o:menu"));
    }
    let text = s(&tail);
    if text.trim().is_empty() {
        return reply(format!("日志文件为空：{}", log_file), back_kb("o:menu"));
    }
    let trimmed = text.trim_end_matches('\n');
    let all: Vec<&str> = trimmed.split('\n').collect();
    let start = all.len().saturating_sub(LOG_TAIL_LINES);
    let mut body = all[start..].join("\n");
    if body.chars().count() > LOG_MAX_CHARS {
        let tail_chars: String = body.chars().skip(body.chars().count() - LOG_MAX_CHARS).collect();
        body = format!("…{}", tail_chars);
    }
    body = body.replace('`', "'");
    reply_kw(format!("📜 最近日志（尾部 {} 行）：\n```\n{}\n```", LOG_TAIL_LINES, body),
             back_kb("o:menu"), json!({"parse_mode": "Markdown"}))
}

fn presets_handler(inp: &Map<String, Value>) -> Value {
    let presets = lst(&get(inp, "presets"));
    let notice = s(&get(inp, "notice"));
    if presets.is_empty() {
        let prefix = if notice.is_empty() { String::new() } else { format!("{}\n\n", notice) };
        return reply(format!("{}还没有快捷开机配置。先在开机表单里配好，再点“保存为快捷开机”。", prefix), back_kb("o:menu"));
    }
    let mut lines: Vec<String> = Vec::new();
    if !notice.is_empty() { lines.push(notice); lines.push(String::new()); }
    lines.push(format!("🚀 快捷开机（{} 个配置）：", presets.len()));
    lines.push(String::new());
    let mut rows: Vec<Value> = Vec::new();
    for (i, p) in presets.iter().enumerate() {
        let p = d(p);
        let shape_v = or_val(&[get(&p, "shape")]);
        let shape = if truthy(&shape_v) { s(&shape_v) } else { "?".into() }
            .replace("VM.Standard.", "");
        let count = parse_int(&get(&p, "count"), Some(1)).unwrap_or(1);
        let count = if count == 0 { 1 } else { count };
        let suffix = if count > 1 { format!(" ×{}台", count) } else { String::new() };
        let mem = parse_int(&get(&p, "memory_gb"),
                    Some(parse_int(&get(&p, "memory"), Some(0)).unwrap_or(0))).unwrap_or(0);
        lines.push(format!("• {}：{}，{} 核 / {}GB{}", name_of(&Value::Object(p.clone())),
                           shape, parse_int(&get(&p, "ocpus"), Some(0)).unwrap_or(0), mem, suffix));
        rows.push(json!([btn(&format!("▶️ {}", name_of(&Value::Object(p.clone()))), &format!("b:load:{}", i)),
                         btn("✏️ 编辑", &format!("b:edit:{}", i)),
                         btn("🗑️ 删除", &format!("b:del:{}", i))]));
    }
    rows.push(json!([btn("返回", "o:menu")]));
    reply(lines.join("\n"), Value::Array(rows))
}

// ---- monitor states ----
fn monitor_state(inp: &Map<String, Value>) -> Value {
    let mut state = d(&get(inp, "state"));
    if !state.contains_key("on") { state.insert("on".into(), json!(false)); }
    if !state.contains_key("autostart") { state.insert("autostart".into(), json!(false)); }
    if !state.contains_key("chat") { state.insert("chat".into(), Value::Null); }
    json!({"ok": true, "state": Value::Object(state)})
}
fn daily_state(inp: &Map<String, Value>) -> Value {
    let legacy = d(&get(inp, "legacy"));
    let mut state = d(&get(inp, "state"));
    if state.is_empty() && !legacy.is_empty() {
        state.insert("on".into(), json!(truthy(&get(&legacy, "on"))));
        state.insert("chat".into(), get(&legacy, "chat"));
    }
    if !state.contains_key("on") { state.insert("on".into(), json!(false)); }
    if !state.contains_key("chat") { state.insert("chat".into(), Value::Null); }
    json!({"ok": true, "state": Value::Object(state)})
}
fn monitor_toggle(inp: &Map<String, Value>) -> Value {
    let mut state = d(&get(inp, "state"));
    let on = !truthy(&get(&state, "on"));
    state.insert("on".into(), json!(on));
    if truthy(&get(inp, "chat")) { state.insert("chat".into(), get(inp, "chat")); }
    let text = if on { "✅ 实例状态监控已开启：每 10 分钟检查一次，状态变化时通知。" }
               else { "⏸️ 实例状态监控已关闭。" };
    reply_kw(text.into(), back_kb("o:menu"),
             json!({"state": Value::Object(state), "states": {"monitor": on}}))
}
fn autostart_toggle(inp: &Map<String, Value>) -> Value {
    let mut state = d(&get(inp, "state"));
    let auto = !truthy(&get(&state, "autostart"));
    state.insert("autostart".into(), json!(auto));
    let text = if auto {
        state.insert("on".into(), json!(true));
        if truthy(&get(inp, "chat")) { state.insert("chat".into(), get(inp, "chat")); }
        "✅ 已开启开机自启监控：机器人启动后自动恢复实例状态监控。"
    } else { "⏸️ 已关闭开机自启监控。" };
    reply_kw(text.into(), back_kb("o:menu"),
             json!({"state": Value::Object(state), "states": {"autostart": auto}}))
}
fn daily_toggle(inp: &Map<String, Value>) -> Value {
    let base = if truthy(&get(inp, "state")) { get(inp, "state") } else { get(inp, "current") };
    let mut state = d(&base);
    let on = !truthy(&get(&state, "on"));
    state.insert("on".into(), json!(on));
    if truthy(&get(inp, "chat")) { state.insert("chat".into(), get(inp, "chat")); }
    let legacy = json!({"on": on, "chat": get(&state, "chat")});
    let text = if on { "✅ 每日报告已开启：每天 08:00 发送账号用量与实例概况。" }
               else { "⏸️ 每日报告已关闭。" };
    reply_kw(text.into(), back_kb("o:menu"),
             json!({"state": Value::Object(state), "legacy": legacy.clone(),
                    "calls": [{"fn": "update_daily", "legacy": legacy}]}))
}
fn menu_states(inp: &Map<String, Value>) -> Value {
    let monitor = d(&get(inp, "monitor"));
    let guard = d(&get(inp, "guard"));
    let keepalive = d(&get(inp, "keepalive"));
    let bark = d(&get(inp, "bark"));
    let cost = d(&get(inp, "cost"));
    let ka_on = match keepalive.get("instances") {
        Some(Value::Array(a)) => !a.is_empty(),
        _ => truthy(&get(&keepalive, "enabled")),
    };
    json!({"ok": true, "states": {
        "monitor": truthy(&get(&monitor, "on")),
        "autostart": truthy(&get(&monitor, "autostart")),
        "guard": truthy(&get(&guard, "enabled")),
        "keepalive": ka_on,
        "bark": truthy(&get(&bark, "enabled")) && truthy(&get(&bark, "configured")),
        "tftp": !get(inp, "tftp").is_null(),
        "cost": truthy(&get(&cost, "enabled")),
    }})
}

// ---- traffic guard ----
fn fmt_guard(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let profile_v = or_val(&[get(&cfg, "profile")]);
    let profile = if truthy(&profile_v) { s(&profile_v) } else { "DEFAULT".into() };
    let enabled = truthy(&get(&cfg, "enabled"));
    let threshold = num(&get(&cfg, "threshold_gb"), 200.0);
    let thr_s = if threshold == threshold.trunc() { format!("{}", threshold as i64) }
                else { s(&json!(threshold)) };
    let action_v = or_val(&[get(&cfg, "action")]);
    let action = if truthy(&action_v) { s(&action_v) } else { "notify".into() };
    let action_label = match action.as_str() {
        "notify" => "仅通知", "block" => "阻断出站", "limit" => "限速", other => other,
    };
    let notify = cfg.get("notify").cloned().unwrap_or(json!(true));
    let ids = lst(&get(&cfg, "instance_ids"));
    let scope = if ids.is_empty() { "全部运行中实例".to_string() }
                else { format!("{} 台指定实例", ids.len()) };
    let mut lines = vec![
        "🛡️ 流量看门狗".to_string(), String::new(),
        format!("账号：{}", profile),
        format!("状态：{}", if enabled { "✅ 已开启" } else { "⬜ 已关闭" }),
        format!("阈值：{} GB/月", thr_s),
        format!("动作：{}", action_label),
        format!("通知：{}", if truthy(&notify) { "开" } else { "关" }),
        format!("范围：{}", scope),
    ];
    let used = get(inp, "used_gb");
    if !used.is_null() {
        let note = s(&get(inp, "used_note"));
        lines.push(format!("本月已用：{} GB{}", fmt2(&used),
                           if note.is_empty() { String::new() } else { format!("（{}）", note) }));
    } else {
        let note = s(&get(inp, "used_note"));
        lines.push(format!("本月已用：{}", if note.is_empty() { "查询失败".into() } else { note }));
    }
    let last: String = s(&get(&cfg, "last_applied")).chars().take(19).collect::<String>().replace('T', " ");
    if !last.is_empty() { lines.push(format!("上次下发：{}", last)); }
    let presets: Vec<Value> = if get(inp, "presets").is_array() {
        lst(&get(inp, "presets"))
    } else {
        vec![json!({"threshold_gb": 200, "name": "200GB 日常提醒（推荐）"}),
             json!({"threshold_gb": 1024, "name": "1TB 轻度使用"}),
             json!({"threshold_gb": 5120, "name": "5TB 半程预警"}),
             json!({"threshold_gb": 9216, "name": "9TB 封顶保护（推荐阻断）"})]
    };
    lines.push(String::new());
    lines.push("预设：".into());
    for p in &presets {
        let p = d(p);
        let gb_v = or_val(&[get(&p, "threshold_gb"), get(&p, "gb")]);
        let gb = if truthy(&gb_v) { s(&gb_v) } else { "?".into() };
        lines.push(format!("• {}GB {}", gb, name_of_def(&Value::Object(p), "")));
    }
    lines.push(String::new());
    lines.push("说明：免费额度出站流量约 10TB/月；200GB 为日常提醒，9TB 为封顶保护。用量由实例上的 vnstat 统计，模式切换后需重新下发。".into());
    json!({"ok": true, "text": lines.join("\n")})
}

fn guard_host(inp: &Map<String, Value>) -> Value {
    let mut ip = get(inp, "ip");
    if !truthy(&ip) {
        let inst = d(&get(inp, "instance"));
        ip = or_val(&[get(&inst, "public_ip"), get(&inst, "ip")]);
    }
    json!({"ok": true, "host": if truthy(&ip) { ip } else { Value::Null }})
}

fn guard_run(inp: &Map<String, Value>) -> Value {
    let cmd_v = or_val(&[get(inp, "command")]);
    let command = if truthy(&cmd_v) { s(&cmd_v) } else { "status".into() };
    let results = d(&get(inp, "results"));
    let mut lines: Vec<String> = Vec::new();
    for inst in running(&get(inp, "instances")) {
        let iid = id_of(&inst);
        let name = name_of(&inst);
        let r = d(&get(&results, &iid));
        let host = if r.contains_key("host") { get(&r, "host") }
                   else { or_val(&[get(&d(&inst), "public_ip"), get(&d(&inst), "ip")]) };
        if !truthy(&host) {
            lines.push(format!("❌ {}：无公网 IP 或未配置 SSH 密钥", name));
            continue;
        }
        if truthy(&get(&r, "error")) {
            lines.push(format!("❌ {}：{}", name, s(&get(&r, "error"))));
            continue;
        }
        let code = parse_int(&get(&r, "code"), Some(0)).unwrap_or(0);
        let out = s(&get(&r, "out"));
        let out = out.trim();
        let last = out.lines().last().map(|l| l.trim().to_string()).unwrap_or_default();
        if code == 0 && out.contains("GUARD-") {
            lines.push(format!("✅ {}：{}", name, if last.is_empty() { "已应用".into() } else { last }));
        } else if code == 0 && !last.is_empty() {
            lines.push(format!("✅ {}：{}", name, last));
        } else {
            let err = s(&get(&r, "err"));
            let err = err.trim();
            let detail = if !err.is_empty() {
                err.lines().last().map(|l| l.trim().to_string()).unwrap_or_default()
            } else if code != 0 { format!("退出码 {}", code) }
            else { "无返回".into() };
            lines.push(format!("❌ {}：{}", name, detail));
        }
    }
    json!({"ok": true, "command": command, "lines": lines, "text": lines.join("\n")})
}

fn guard_fetch(inp: &Map<String, Value>) -> Value {
    if !truthy(&get(inp, "key_present")) {
        return json!({"ok": true, "used_gb": Value::Null, "note": "未配置 SSH 密钥"});
    }
    if stage(inp).is_some() {
        return json!({"ok": true, "used_gb": Value::Null, "note": "查实例失败"});
    }
    let cfg = d(&get(inp, "cfg"));
    let ids: Vec<String> = lst(&get(&cfg, "instance_ids")).iter().map(|v| s(v)).collect();
    let results = d(&get(inp, "results"));
    let mut total = 0.0f64;
    let mut ok_n = 0i64;
    let mut fail_n = 0i64;
    for inst in running(&get(inp, "instances")) {
        let iid = id_of(&inst);
        if !ids.is_empty() && !ids.contains(&iid) { continue; }
        let r = d(&get(&results, &iid));
        let host = if r.contains_key("host") { get(&r, "host") }
                   else { or_val(&[get(&d(&inst), "public_ip"), get(&d(&inst), "ip")]) };
        if !truthy(&host) || truthy(&get(&r, "error"))
            || parse_int(&get(&r, "code"), Some(0)).unwrap_or(0) != 0
            || get(&r, "parsed_gb").is_null() {
            fail_n += 1; continue;
        }
        total += num(&get(&r, "parsed_gb"), 0.0);
        ok_n += 1;
    }
    if ok_n == 0 {
        return json!({"ok": true, "used_gb": Value::Null, "note": "全部实例连不上",
                      "reachable": 0, "failed": fail_n});
    }
    let note = format!("{} 台可达{}", ok_n,
                       if fail_n > 0 { format!("，{} 台连不上", fail_n) } else { String::new() });
    let rounded = (total * 100.0).round() / 100.0;
    json!({"ok": true, "used_gb": rounded, "note": note,
           "reachable": ok_n, "failed": fail_n})
}

fn guard_kb(cfg: &Map<String, Value>) -> Value {
    let enabled = truthy(&get(cfg, "enabled"));
    let notify = cfg.get("notify").cloned().unwrap_or(json!(true));
    json!([
        [btn(if enabled { "⏸️ 关闭看门狗" } else { "▶️ 开启看门狗" }, "g:toggle"),
         btn(&format!("🔔 通知{}", if truthy(&notify) { "开" } else { "关" }), "g:notify")],
        [btn("动作：仅通知", "g:action:notify"), btn("动作：限速", "g:action:limit"),
         btn("动作：阻断", "g:action:block")],
        [btn("自定义阈值", "g:custom"), btn("选择范围", "g:scope")],
        [btn("立即下发", "g:apply"), btn("解除阻断/限速", "g:unblock")],
        [btn("返回", "o:menu")]
    ])
}

fn handle_guard(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let used = if get(inp, "used").is_object() { d(&get(inp, "used")) } else { Map::new() };
    let used_gb = if used.contains_key("used_gb") { get(&used, "used_gb") } else { get(inp, "used_gb") };
    let used_note = if used.contains_key("note") { get(&used, "note") } else { get(inp, "used_note") };
    let mut fin = Map::new();
    fin.insert("cfg".into(), Value::Object(cfg.clone()));
    fin.insert("used_gb".into(), used_gb);
    fin.insert("used_note".into(), used_note);
    fin.insert("presets".into(), get(inp, "presets"));
    let text = s(&get(&d(&fmt_guard(&fin)), "text"));
    reply_kw(text, guard_kb(&cfg), json!({"cfg": Value::Object(cfg)}))
}

fn guard_callback(inp: &Map<String, Value>) -> Value {
    let data = s(&get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let mut cfg = d(&get(inp, "cfg"));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    let action = if parts.len() > 1 { parts[1] } else { "" };
    let done = |cfg: Map<String, Value>, inp: &Map<String, Value>| -> Value {
        let mut hin = Map::new();
        hin.insert("cfg".into(), Value::Object(cfg.clone()));
        hin.insert("used".into(), get(inp, "used"));
        let mut r = d(&handle_guard(&hin));
        r.insert("cfg".into(), Value::Object(cfg.clone()));
        if !r.contains_key("calls") { r.insert("calls".into(), json!([{"fn": "save_guard", "cfg": Value::Object(cfg)}])); }
        Value::Object(r)
    };
    match action {
        "toggle" => {
            let v = !truthy(&get(&cfg, "enabled"));
            cfg.insert("enabled".into(), json!(v));
            done(cfg, inp)
        }
        "notify" => {
            let cur = cfg.get("notify").cloned().unwrap_or(json!(true));
            cfg.insert("notify".into(), json!(!truthy(&cur)));
            done(cfg, inp)
        }
        "action" => {
            let picked = if parts.len() > 2 { parts[2] } else { "" };
            let actions = ["notify", "block", "limit"];
            if actions.contains(&picked) {
                cfg.insert("action".into(), json!(picked));
            } else {
                let cur_v = or_val(&[get(&cfg, "action")]);
                let cur = if truthy(&cur_v) { s(&cur_v) } else { "notify".into() };
                let i = actions.iter().position(|a| *a == cur).map(|p| p as i64).unwrap_or(-1);
                cfg.insert("action".into(), json!(actions[((i + 1) % 3) as usize]));
            }
            done(cfg, inp)
        }
        "custom" => reply_kw("请输入流量阈值（GB，正数）：".into(),
                             json!([[btn("❌ 取消", "x")]]),
                             json!({"pending": {"kind": "guard_threshold"},
                                    "cfg": Value::Object(cfg)})),
        "scope" => {
            let sub = if parts.len() > 2 { parts[2] } else { "" };
            if sub == "all" {
                cfg.insert("instance_ids".into(), json!([]));
                return done(cfg, inp);
            }
            if !sub.is_empty() {
                let idx = parse_int(&json!(sub), Some(-1)).unwrap_or(-1);
                let scope_src = if truthy(&get(inp, "scope_ids")) { get(inp, "scope_ids") }
                                else { get(inp, "instances") };
                let target = at(&scope_src, idx);
                if target.is_none() {
                    return reply_kw("列表已过期，请重新打开流量看门狗。".into(),
                                    guard_kb(&cfg), json!({"cfg": Value::Object(cfg)}));
                }
                let target = target.unwrap();
                let tid = if target.is_object() { id_of(&target) } else { s(&target) };
                let mut ids: Vec<Value> = lst(&get(&cfg, "instance_ids"));
                if let Some(pos) = ids.iter().position(|v| s(v) == tid) {
                    ids.remove(pos);
                } else {
                    ids.push(json!(tid));
                }
                cfg.insert("instance_ids".into(), Value::Array(ids));
                return done(cfg, inp);
            }
            if stage(inp).is_some() {
                return reply_kw(fmt_error(inp), guard_kb(&cfg),
                                json!({"cfg": Value::Object(cfg)}));
            }
            let ids: Vec<String> = lst(&get(&cfg, "instance_ids")).iter().map(|v| s(v)).collect();
            let mut rows: Vec<Value> = vec![json!([btn("全部运行中实例", "g:scope:all")])];
            for (i, inst) in lst(&get(inp, "instances")).iter().enumerate() {
                let mark = if ids.contains(&id_of(inst)) { "☑️" } else { "☐" };
                rows.push(json!([btn(&format!("{} {}", mark, name_of(inst)),
                                     &format!("g:scope:{}", i))]));
            }
            rows.push(json!([btn("返回", "g:back")]));
            let cur = if ids.is_empty() { "当前范围：全部运行中实例".to_string() }
                      else { format!("当前范围：{} 台指定实例", ids.len()) };
            let store_ids: Vec<Value> = lst(&get(inp, "instances")).iter()
                .map(|i| json!(id_of(i))).collect();
            reply_kw(cur, Value::Array(rows),
                     json!({"cfg": Value::Object(cfg), "store": {"ids": store_ids}}))
        }
        "back" => done(cfg, inp),
        "threshold" => {
            let val = if parts.len() > 2 { num(&json!(parts[2]), 0.0) } else { 0.0 };
            if val <= 0.0 {
                return reply_kw("参数错误，请重新打开菜单。".into(), guard_kb(&cfg),
                                json!({"cfg": Value::Object(cfg)}));
            }
            if val == val.trunc() {
                cfg.insert("threshold_gb".into(), json!(val as i64));
            } else {
                cfg.insert("threshold_gb".into(), json!(val));
            }
            done(cfg, inp)
        }
        "apply" | "unblock" => json!({"ok": true, "action": action,
            "cfg": Value::Object(cfg.clone()),
            "calls": [{"fn": "save_guard", "cfg": Value::Object(cfg)}]}),
        _ => reply_kw("参数错误，请重新打开菜单。".into(), guard_kb(&cfg),
                      json!({"cfg": Value::Object(cfg)})),
    }
}

fn guard_apply(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let results = d(&get(inp, "results"));
    let mut lines: Vec<String> = Vec::new();
    let mut calls: Vec<Value> = Vec::new();
    for prof in lst(&get(inp, "profiles")) {
        let prof = d(&prof);
        let pname_v = or_val(&[get(&prof, "name"), get(&prof, "profile")]);
        let pname = if truthy(&pname_v) { s(&pname_v) } else { "?".into() };
        calls.push(json!({"fn": "update_guard", "profile": pname,
            "enabled": truthy(&get(&cfg, "enabled")),
            "threshold_gb": get(&cfg, "threshold_gb"),
            "action": get(&cfg, "action"),
            "notify": cfg.get("notify").cloned().unwrap_or(json!(true)),
            "instance_ids": []}));
        let r = d(&get(&results, &pname));
        if truthy(&get(&r, "error")) {
            lines.push(format!("❌ {}：查实例失败：{}", pname, s(&get(&r, "error"))));
            continue;
        }
        let inst_src = if truthy(&get(&r, "instances")) { get(&r, "instances") }
                       else { get(&prof, "instances") };
        let run_insts = running(&inst_src);
        if run_insts.is_empty() {
            lines.push(format!("✅ {}：无运行中实例，配置已保存", pname));
            continue;
        }
        let mut rin = Map::new();
        rin.insert("command".into(), json!("apply"));
        rin.insert("instances".into(), Value::Array(run_insts));
        rin.insert("results".into(), get(&r, "run_results"));
        let run = guard_run(&rin);
        lines.push(format!("【{}】", pname));
        for l in lst(&get(&d(&run), "lines")) { lines.push(s(&l)); }
    }
    let text = if lines.is_empty() { "没有配置任何账号。".to_string() } else { lines.join("\n") };
    reply_kw(text, guard_kb(&cfg),
             json!({"cfg": Value::Object(cfg), "calls": calls}))
}

fn guard_unblock(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let instances = running(&get(inp, "instances"));
    if instances.is_empty() {
        return reply("没有运行中的实例。".into(), back_kb("o:menu"));
    }
    let mut rin = Map::new();
    rin.insert("command".into(), json!("unblock"));
    rin.insert("instances".into(), Value::Array(instances.clone()));
    rin.insert("results".into(), get(inp, "results"));
    let run = guard_run(&rin);
    let run_lines = lst(&get(&d(&run), "lines"));
    let mut ok_names: Vec<String> = Vec::new();
    let mut fail_names: Vec<String> = Vec::new();
    for (inst, line) in instances.iter().zip(run_lines.iter()) {
        if s(line).starts_with("✅") { ok_names.push(name_of(inst)); }
        else { fail_names.push(name_of(inst)); }
    }
    let mut lines: Vec<String> = Vec::new();
    if !ok_names.is_empty() { lines.push(format!("✅ 已解除：{}", ok_names.join("、"))); }
    if !fail_names.is_empty() { lines.push(format!("❌ 未解除：{}", fail_names.join("、"))); }
    reply(lines.join("\n"), guard_kb(&d(&get(inp, "cfg"))))
}

// ---- keepalive ----
fn fmt_keepalive(inp: &Map<String, Value>) -> Value {
    let instances = lst(&get(inp, "instances"));
    let cfg = d(&get(inp, "cfg"));
    let state = d(&get(inp, "state"));
    let enabled_src = if truthy(&get(&cfg, "instances")) { get(&cfg, "instances") }
                      else { get(&cfg, "instance_ids") };
    let enabled_ids: Vec<String> = lst(&enabled_src).iter().map(|v| s(v)).collect();
    let gave_up: Vec<String> = lst(&get(&state, "gave_up")).iter().map(|v| s(v)).collect();
    let failures = d(&get(&state, "failures"));
    let mut lines = vec!["💓 停机保活".to_string(), String::new(),
                         "被停机的实例会自动重新开机（连续失败多次后放弃）。".to_string(),
                         String::new()];
    if instances.is_empty() {
        lines.push("没有实例。".into());
        return json!({"ok": true, "text": lines.join("\n")});
    }
    for inst in &instances {
        let iid = id_of(inst);
        let status = state_of_def(inst, "?");
        let mark = if enabled_ids.contains(&iid) { "✅" } else { "⬜" };
        let mut line = format!("{} {}：{}", mark, name_of(inst), status);
        if gave_up.contains(&iid) { line += "（已放弃自动开机）"; }
        let n = parse_int(&get(&failures, &iid), Some(0)).unwrap_or(0);
        if n != 0 { line += &format!("（连续失败 {} 次）", n); }
        lines.push(line);
    }
    json!({"ok": true, "text": lines.join("\n")})
}

fn keepalive_menu(inp: &Map<String, Value>) -> Value {
    let instances = lst(&get(inp, "instances"));
    let cfg = d(&get(inp, "cfg"));
    let enabled_src = if truthy(&get(&cfg, "instances")) { get(&cfg, "instances") }
                      else { get(&cfg, "instance_ids") };
    let enabled_ids: Vec<String> = lst(&enabled_src).iter().map(|v| s(v)).collect();
    let mut rows: Vec<Value> = Vec::new();
    for (i, inst) in instances.iter().enumerate() {
        let mark = if enabled_ids.contains(&id_of(inst)) { "✅" } else { "⬜" };
        rows.push(json!([btn(&format!("{} {}", mark, name_of(inst)),
                             &format!("ka:toggle:{}", i))]));
    }
    rows.push(json!([btn("返回", "o:menu")]));
    let text = s(&get(&d(&fmt_keepalive(inp)), "text"));
    reply(text, Value::Array(rows))
}

fn handle_keepalive(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    keepalive_menu(inp)
}

fn keepalive_callback(inp: &Map<String, Value>) -> Value {
    let data = s(&get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() != 3 || parts[1] != "toggle" {
        return reply("参数错误，请重新打开菜单。".into(), back_kb("o:menu"));
    }
    let mut inst = get(inp, "inst");
    if !truthy(&inst) {
        inst = at(&get(inp, "instances"),
                  parse_int(&json!(parts[2]), Some(-1)).unwrap_or(-1))
               .unwrap_or(Value::Null);
    }
    if !truthy(&inst) {
        return reply("该实例不存在，请重新打开停机保活。".into(), back_kb("o:menu"));
    }
    let mut cfg = d(&get(inp, "cfg"));
    let ids_src = if truthy(&get(&cfg, "instances")) { get(&cfg, "instances") }
                  else { get(&cfg, "instance_ids") };
    let mut ids: Vec<Value> = lst(&ids_src);
    let iid = id_of(&inst);
    if let Some(pos) = ids.iter().position(|v| s(v) == iid) {
        ids.remove(pos);
    } else {
        ids.push(json!(iid));
    }
    cfg.insert("instances".into(), Value::Array(ids));
    let mut state = d(&get(inp, "state"));
    state.insert("failures".into(), json!({}));
    let gave: Vec<Value> = lst(&get(&state, "gave_up")).into_iter()
        .filter(|g| s(g) != iid).collect();
    state.insert("gave_up".into(), Value::Array(gave));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    let mut min = Map::new();
    let insts = if truthy(&get(inp, "instances")) { get(inp, "instances") }
                else { json!([inst]) };
    min.insert("instances".into(), insts);
    min.insert("cfg".into(), Value::Object(cfg.clone()));
    min.insert("state".into(), Value::Object(state.clone()));
    let mut menu = d(&keepalive_menu(&min));
    menu.insert("cfg".into(), Value::Object(cfg.clone()));
    menu.insert("state".into(), Value::Object(state));
    menu.insert("calls".into(), json!([
        {"fn": "save_keepalive", "cfg": Value::Object(cfg)},
        {"fn": "reset_keepalive_state", "instance": iid}]));
    Value::Object(menu)
}

// ---- SSL ----
fn fmt_ssl(inp: &Map<String, Value>) -> Value {
    let results = get(inp, "results");
    let items: Vec<Value> = if let Value::Object(o) = &results {
        o.iter().map(|(k, v)| json!({"domain": k, "days": v})).collect()
    } else { lst(&results) };
    let mut lines = vec!["🔒 SSL 证书到期监控".to_string(), String::new()];
    if items.is_empty() {
        lines.push("未监控任何域名。点“添加域名”开始监控。".into());
        return json!({"ok": true, "text": lines.join("\n")});
    }
    for r in &items {
        let r = d(r);
        let dom_v = or_val(&[get(&r, "domain")]);
        let domain = if truthy(&dom_v) { s(&dom_v) } else { "?".into() };
        let days_v = get(&r, "days");
        if days_v.is_null() {
            lines.push(format!("❓ {}：检查失败", domain));
            continue;
        }
        let days = parse_int(&days_v, Some(0)).unwrap_or(0);
        if days < 0 { lines.push(format!("❌ {}：已过期 {} 天", domain, -days)); }
        else if days == 0 { lines.push(format!("⚠️ {}：今天到期", domain)); }
        else if days <= 1 { lines.push(format!("⚠️ {}：还有 {} 天到期", domain, days)); }
        else if days <= 7 { lines.push(format!("⚠️ {}：还有 {} 天", domain, days)); }
        else if days <= 14 { lines.push(format!("🟡 {}：还有 {} 天", domain, days)); }
        else if days <= 30 { lines.push(format!("🟢 {}：还有 {} 天", domain, days)); }
        else { lines.push(format!("✅ {}：还有 {} 天", domain, days)); }
    }
    json!({"ok": true, "text": lines.join("\n")})
}

fn ssl_kb(domains: &[Value]) -> Value {
    let mut rows: Vec<Value> = vec![json!([btn("➕ 添加域名", "ssl:add"),
                                           btn("🔄 刷新", "ssl:refresh")])];
    for (i, dom) in domains.iter().enumerate() {
        rows.push(json!([btn(&format!("🗑️ {}", s(dom)), &format!("ssl:del:{}", i))]));
    }
    rows.push(json!([btn("返回", "o:menu")]));
    Value::Array(rows)
}

fn handle_ssl(inp: &Map<String, Value>) -> Value {
    let domains = lst(&get(inp, "domains"));
    let checker = inp.get("checker_present").cloned().unwrap_or(json!(true));
    let results = if !truthy(&checker) || stage(inp).is_some() {
        Value::Array(domains.iter()
            .map(|dom| json!({"domain": s(dom), "days": Value::Null})).collect())
    } else { get(inp, "results") };
    let mut fin = Map::new();
    fin.insert("results".into(), results);
    let text = s(&get(&d(&fmt_ssl(&fin)), "text"));
    reply_kw(text, ssl_kb(&domains), json!({"domains": domains}))
}

fn ssl_callback(inp: &Map<String, Value>) -> Value {
    let data = s(&get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let mut cfg = d(&get(inp, "cfg"));
    let mut domains: Vec<Value> = lst(&get(&cfg, "domains"));
    let action = if parts.len() > 1 { parts[1] } else { "" };
    match action {
        "add" => reply_kw("请输入要监控的域名（如 example.com）：".into(),
                          json!([[btn("❌ 取消", "ssl:add_cancel")]]),
                          json!({"pending": {"kind": "ssl_domain"},
                                 "cfg": Value::Object(cfg)})),
        "add_cancel" => {
            let mut hin = Map::new();
            hin.insert("domains".into(), Value::Array(domains));
            hin.insert("results".into(), get(inp, "results"));
            let mut r = d(&handle_ssl(&hin));
            r.insert("cfg".into(), Value::Object(cfg));
            r.insert("calls".into(), json!([{"fn": "delete_prompts",
                                             "chat": get(inp, "chat")}]));
            Value::Object(r)
        }
        "del" => {
            let idx = if parts.len() > 2 {
                parse_int(&json!(parts[2]), Some(-1)).unwrap_or(-1)
            } else { -1 };
            if idx >= 0 && (idx as usize) < domains.len() {
                let removed = domains.remove(idx as usize);
                let mut reminded = d(&get(&cfg, "reminded"));
                reminded.remove(&s(&removed));
                cfg.insert("domains".into(), Value::Array(domains.clone()));
                cfg.insert("reminded".into(), Value::Object(reminded));
                if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
            }
            let mut hin = Map::new();
            hin.insert("domains".into(), Value::Array(domains));
            hin.insert("results".into(), get(inp, "results"));
            let mut r = d(&handle_ssl(&hin));
            r.insert("cfg".into(), Value::Object(cfg.clone()));
            r.insert("calls".into(), json!([{"fn": "save_ssl",
                                             "cfg": Value::Object(cfg)}]));
            Value::Object(r)
        }
        "refresh" => {
            let mut hin = Map::new();
            hin.insert("domains".into(), Value::Array(domains));
            hin.insert("results".into(), get(inp, "results"));
            let mut r = d(&handle_ssl(&hin));
            r.insert("cfg".into(), Value::Object(cfg));
            Value::Object(r)
        }
        _ => reply_kw("参数错误，请重新打开菜单。".into(), ssl_kb(&domains),
                      json!({"cfg": Value::Object(cfg)})),
    }
}

fn ssl_input(inp: &Map<String, Value>) -> Value {
    let raw_v = or_val(&[get(inp, "domain"), get(inp, "text")]);
    let raw = s(&raw_v);
    let domain = raw.trim().to_lowercase().trim_end_matches('.').to_string();
    let valid = match inp.get("valid") {
        Some(v) if !v.is_null() => truthy(v),
        _ => !domain.is_empty() && domain.contains('.') && !domain.contains(' ')
            && domain.split('.').all(|part| !part.is_empty()
                && part.chars().all(|c| c.is_alphanumeric() || c == '-')),
    };
    let mut cfg = d(&get(inp, "cfg"));
    let mut domains: Vec<Value> = lst(&get(&cfg, "domains"));
    if !valid {
        return reply_kw(format!("域名格式不正确：{}", raw), ssl_kb(&domains),
                        json!({"cfg": Value::Object(cfg)}));
    }
    if domains.iter().any(|v| s(v) == domain) {
        return reply_kw(format!("域名 {} 已在监控列表中。", domain), ssl_kb(&domains),
                        json!({"cfg": Value::Object(cfg)}));
    }
    domains.push(json!(domain));
    cfg.insert("domains".into(), Value::Array(domains.clone()));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    let mut hin = Map::new();
    hin.insert("domains".into(), Value::Array(domains));
    hin.insert("results".into(), get(inp, "results"));
    let mut r = d(&handle_ssl(&hin));
    r.insert("cfg".into(), Value::Object(cfg.clone()));
    r.insert("calls".into(), json!([{"fn": "save_ssl", "cfg": Value::Object(cfg)}]));
    Value::Object(r)
}

// ---- Bark ----
fn fmt_bark(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let enabled = truthy(&get(&cfg, "enabled"));
    let url = s(&get(&cfg, "url"));
    let mut key_len = parse_int(&get(&cfg, "key_len"), Some(0)).unwrap_or(0);
    if key_len == 0 && truthy(&get(&cfg, "key_present")) { key_len = 32; }
    let configured = truthy(&get(&cfg, "configured")) || (!url.is_empty() && key_len != 0);
    let mut lines = vec![
        "🔔 Bark 通知".to_string(), String::new(),
        format!("开关：{}", if enabled { "✅ 已开启" } else { "⬜ 已关闭" }),
        format!("地址：{}", if url.is_empty() { "未配置".into() } else { url }),
        format!("加密钥：{}", if key_len != 0 {
            format!("已配置（{} 位）", key_len)
        } else { "未配置".into() }),
        String::new(),
    ];
    if !configured {
        lines.push("尚未配置 Bark：请在设置页填写 Bark 地址与 32 位加密钥。".into());
    } else if enabled {
        lines.push("Bark 加密通知已开启，重要事件会推送到你的设备。".into());
    } else {
        lines.push("Bark 已配置但开关关闭，开启后才会推送。".into());
    }
    json!({"ok": true, "text": lines.join("\n"), "configured": configured})
}

fn handle_bark(inp: &Map<String, Value>) -> Value {
    let cfg = d(&get(inp, "cfg"));
    let enabled = truthy(&get(&cfg, "enabled"));
    let rows = json!([
        [btn(if enabled { "⏸️ 关闭 Bark" } else { "▶️ 开启 Bark" }, "bark:toggle"),
         btn("🧪 测试推送", "bark:test")],
        [btn("返回", "o:menu")]
    ]);
    let text = s(&get(&d(&fmt_bark(inp)), "text"));
    reply_kw(text, rows, json!({"cfg": Value::Object(cfg)}))
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "key_delete" => key_delete(inp),
        "user_delete" => user_delete(inp),
        "emails_handler" => emails_handler(inp),
        "workflows_handler" => workflows_handler(inp),
        "regions_handler" => regions_handler(inp),
        "load_handler" => load_handler(inp),
        "logs_handler" => logs_handler(inp),
        "presets_handler" => presets_handler(inp),
        "monitor_state" => monitor_state(inp),
        "daily_state" => daily_state(inp),
        "monitor_toggle" => monitor_toggle(inp),
        "autostart_toggle" => autostart_toggle(inp),
        "daily_toggle" => daily_toggle(inp),
        "menu_states" => menu_states(inp),
        "fmt_guard" => fmt_guard(inp),
        "guard_host" => guard_host(inp),
        "guard_run" => guard_run(inp),
        "guard_fetch" => guard_fetch(inp),
        "handle_guard" => handle_guard(inp),
        "guard_callback" => guard_callback(inp),
        "guard_apply" => guard_apply(inp),
        "guard_unblock" => guard_unblock(inp),
        "fmt_keepalive" => fmt_keepalive(inp),
        "keepalive_menu" => keepalive_menu(inp),
        "handle_keepalive" => handle_keepalive(inp),
        "keepalive_callback" => keepalive_callback(inp),
        "fmt_ssl" => fmt_ssl(inp),
        "handle_ssl" => handle_ssl(inp),
        "ssl_callback" => ssl_callback(inp),
        "ssl_input" => ssl_input(inp),
        "fmt_bark" => fmt_bark(inp),
        "handle_bark" => handle_bark(inp),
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
        assert!(dispatch("fmt_bark", &inp).is_some());
        assert!(dispatch("nope", &inp).is_none());
    }
    #[test]
    fn bark_key_length_only() {
        let mut inp = Map::new();
        inp.insert("cfg".into(), json!({"enabled": true, "url": "https://api.day.app", "key_len": 32}));
        let r = fmt_bark(&inp);
        assert_eq!(r["configured"], json!(true));
    }
    #[test]
    fn guard_threshold_text() {
        let mut inp = Map::new();
        inp.insert("cfg".into(), json!({"enabled": true, "threshold_gb": 200}));
        let r = fmt_guard(&inp);
        assert!(s(&r["text"]).contains("200 GB/月"));
    }
    #[test]
    fn ssl_days() {
        let mut inp = Map::new();
        inp.insert("results".into(), json!([{"domain": "example.com", "days": 0}]));
        let r = fmt_ssl(&inp);
        assert!(s(&r["text"]).contains("今天到期"));
    }
}
