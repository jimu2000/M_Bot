use serde_json::{json, Map, Value};
use std::io::{self, Read};

const DEFAULT_OCPUS: i64 = 1;
const DEFAULT_MEMORY_GB: i64 = 6;
const DEFAULT_BOOT_GB: i64 = 47;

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
fn fmt_error(inp: &Map<String, Value>) -> String {
    let t = err_text(inp);
    format!("❌ {}", if t.is_empty() { "操作失败，请稍后再试。".to_string() } else { t })
}
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn back_kb(data: &str) -> Value { json!([[btn("返回", data)]]) }
fn back_kb_text(data: &str, text: &str) -> Value { json!([[btn(text, data)]]) }
fn extra(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}
fn reply(text: &str, keyboard: Value, extra_map: Map<String, Value>) -> Value {
    let mut r = Map::new();
    r.insert("ok".into(), json!(true));
    r.insert("action".into(), json!("reply"));
    r.insert("text".into(), json!(text));
    r.insert("keyboard".into(), keyboard);
    for (k, v) in extra_map { r.insert(k, v); }
    Value::Object(r)
}
fn flat(action: &str, extra_map: Map<String, Value>) -> Value {
    let mut r = Map::new();
    r.insert("ok".into(), json!(true));
    r.insert("action".into(), json!(action));
    r.insert("text".into(), json!(""));
    r.insert("keyboard".into(), json!([]));
    for (k, v) in extra_map { r.insert(k, v); }
    Value::Object(r)
}
fn name_of(item: &Value) -> String { name_of_def(item, "?") }
fn name_of_def(item: &Value, default: &str) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "name"), get(&m, "display_name"), get(&m, "display-name")]);
    if truthy(&v) { s(&v) } else { default.into() }
}
fn protected_text(name: &str) -> String {
    format!("❌「{}」是受保护的高级管理员账号，不能在 M_Bot 里修改、删除或增删凭据。", name)
}
fn denied_text(inp: &Map<String, Value>) -> String {
    match inp.get("denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        Some(v) if truthy(v) => "❌ 当前账号没有权限执行该操作。".into(),
        _ => String::new(),
    }
}
fn tail(v: &Value, n: usize) -> String {
    let t = s(v);
    let chars: Vec<char> = t.chars().collect();
    if chars.len() > n { chars[chars.len() - n..].iter().collect() } else { t }
}

fn fmt_a1_health(inp: &Map<String, Value>) -> Value {
    let result = d(&get(inp, "result"));
    let pv = or_val(&[get(inp, "profile"), get(&result, "profile")]);
    let profile = if truthy(&pv) { s(&pv) } else { "DEFAULT".into() };
    let suggestions = lst(&get(&result, "suggestions"));
    let overall = if result.contains_key("overall_ok") {
        truthy(&get(&result, "overall_ok"))
    } else { suggestions.is_empty() };
    let mut lines = vec![format!("🩺 A1 体检（{}）", profile),
        if overall { "✅ 未发现问题。".into() } else { "⚠️ 发现以下问题：".into() }];
    for item in &suggestions {
        let item = d(item);
        let sev = s(&get(&item, "severity")).to_lowercase();
        let mark = match sev.as_str() {
            "critical" | "high" => "🔴",
            "warning" | "medium" => "🟡",
            "info" | "low" => "🔵",
            _ => "•",
        };
        lines.push(format!("{} {}", mark, s(&get(&item, "message"))).trim_end().to_string());
    }
    reply(&lines.join("\n"), back_kb("o:menu"), extra(vec![
        ("profile", json!(profile)), ("overall_ok", json!(overall)),
        ("count", json!(suggestions.len()))]))
}
fn a1_health_handler(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() || truthy(&get(inp, "error")) {
        return reply(&fmt_error(inp), back_kb("o:menu"),
                     extra(vec![("calls", json!(["a1_health_check"]))]));
    }
    let mut r = fmt_a1_health(inp);
    r.as_object_mut().unwrap().insert("calls".into(), json!(["a1_health_check"]));
    r
}
fn fresh_precheck(inp: &Map<String, Value>) -> Value {
    let user = d(&get(inp, "user"));
    if stage(inp).is_some() {
        return reply("❌ 无法重新确认用户状态，请稍后再试。", back_kb("o:users"),
            extra(vec![("error", json!("无法重新确认")), ("calls", json!(["list_users"]))]));
    }
    let mut fresh: Option<Map<String, Value>> = None;
    for u in lst(&get(inp, "fresh_users")) {
        let um = d(&u);
        if get(&um, "id") == get(&user, "id") && truthy(&get(&user, "id")) {
            fresh = Some(um); break;
        }
    }
    if fresh.is_none() && inp.contains_key("fresh_users") {
        return reply("❌ 该用户已不存在。", back_kb("o:users"),
            extra(vec![("error", json!("已不存在")), ("calls", json!(["list_users"]))]));
    }
    let fresh = fresh.unwrap_or_else(|| user.clone());
    if truthy(&get(inp, "protected")) {
        return reply(&protected_text(&name_of(&Value::Object(fresh))), back_kb("o:users"),
            extra(vec![("error", json!("protected")), ("calls", json!(["list_users"]))]));
    }
    if truthy(&get(inp, "current")) {
        let dv = get(inp, "display");
        let display = if truthy(&dv) { s(&dv) } else { name_of(&Value::Object(user)) };
        return reply(&format!("❌ 不能删除当前 API 用户「{}」。", display), back_kb("o:users"),
            extra(vec![("error", json!("current")), ("calls", json!(["list_users"]))]));
    }
    if truthy(&get(inp, "last_admin")) {
        return reply("❌ 该用户是最后一个管理员，不能删除。", back_kb("o:users"),
            extra(vec![("error", json!("last_admin")), ("calls", json!(["list_users"]))]));
    }
    flat("precheck", extra(vec![("error", Value::Null),
        ("user", Value::Object(fresh)), ("calls", json!(["list_users"]))]))
}
fn fresh_precheck_async(inp: &Map<String, Value>) -> Value {
    flat("precheck_async", extra(vec![
        ("calls", json!(["sync_cli", "tenancy", "fresh_precheck"])),
        ("user", Value::Object(d(&get(inp, "user")))),
        ("current", json!(truthy(&get(inp, "current")))),
        ("display", json!(s(&or_val(&[get(inp, "display")]))))]))
}
fn locked_delete_user(inp: &Map<String, Value>) -> Value {
    if truthy(&get(inp, "error")) || stage(inp).is_some() {
        let et = err_text(inp);
        let msg = if et.is_empty() { "删除预检失败。".to_string() } else { et };
        return reply(&format!("❌ {}", msg), back_kb("o:users"), extra(vec![
            ("deleted", json!(false)), ("error", json!(msg)),
            ("calls", json!(["lock", "precheck"]))]));
    }
    reply("✅ 用户已删除。", back_kb("o:users"), extra(vec![
        ("deleted", json!(true)), ("error", Value::Null),
        ("calls", json!(["lock", "precheck", "delete_user", "caller", "tenancy"]))]))
}
fn locked_delete(inp: &Map<String, Value>, kind: &str, label: &str) -> Value {
    let item = get(inp, kind);
    let im = d(&item);
    reply(&format!("✅ {}「{}」已删除。", label, name_of(&item)), back_kb("o:users"),
        extra(vec![("deleted", json!(true)), ("error", Value::Null),
            ("calls", json!(["lock", format!("delete_{}", kind), "tenancy", "caller"])),
            ("target", json!(s(&or_val(&[get(&im, "id")]))))]))
}
fn locked_remove(inp: &Map<String, Value>) -> Value {
    let user = get(inp, "user");
    let group = d(&get(inp, "group"));
    let gv = or_val(&[get(inp, "group_name"), get(&group, "name")]);
    let gname: Option<String> = if truthy(&gv) { Some(s(&gv)) } else { None };
    reply(&format!("✅ 已把「{}」移出组「{}」。", name_of(&user),
                   gname.clone().unwrap_or_else(|| "?".into())),
        back_kb("o:users"), extra(vec![("removed", json!(true)),
            ("group_name", match &gname { Some(g) => json!(g), None => Value::Null }),
            ("calls", json!(["lock", "remove_from_group", "tenancy", "caller"]))]))
}
fn confirmed_target(inp: &Map<String, Value>) -> Value {
    let confirmed = get(inp, "confirmed");
    if !truthy(&confirmed) {
        return reply("❌ 确认已失效，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("失效")), ("target", Value::Null)]));
    }
    let resolved = s(&or_val(&[get(inp, "resolved")]));
    if resolved != s(&confirmed) {
        return reply("❌ 目标不一致，已取消操作。", back_kb("o:menu"),
            extra(vec![("error", json!("不一致")), ("target", Value::Null)]));
    }
    flat("target", extra(vec![("error", Value::Null), ("target", json!(s(&confirmed)))]))
}
fn confirm_entry(inp: &Map<String, Value>) -> Value {
    let handled = truthy(&get(inp, "handled"));
    let mut calls = vec!["confirm_inner"];
    if handled && truthy(&get(inp, "chat")) && truthy(&get(inp, "query")) {
        calls.push("delete_query_message"); calls.push("delete_prompts");
    }
    flat("confirm", extra(vec![("handled", json!(handled)),
        ("returned", json!(handled)), ("calls", json!(calls)),
        ("confirm_action", json!(s(&or_val(&[get(inp, "action")])))),
        ("idx", json!(parse_int(&get(inp, "idx"), Some(-1)).unwrap()))]))
}
fn confirm_gates(inp: &Map<String, Value>) -> Value {
    let action = s(&or_val(&[get(inp, "action")]));
    let idx = parse_int(&get(inp, "idx"), Some(-1)).unwrap();
    let tail_v = s(&or_val(&[get(inp, "tail")]));
    if truthy(&get(inp, "profile_error")) {
        return reply(&format!("❌ {}", s(&get(inp, "profile_error"))), back_kb("o:menu"),
            extra(vec![("handled", json!(true)), ("gate", json!("profile"))]));
    }
    if inp.contains_key("nonce_ok") && !truthy(&get(inp, "nonce_ok")) {
        let ev = or_val(&[get(inp, "nonce_error")]);
        let msg = if truthy(&ev) { s(&ev) } else { "确认链接已失效，请重新打开菜单。".into() };
        return reply(&format!("❌ {}", msg), back_kb("o:menu"),
            extra(vec![("handled", json!(true)), ("gate", json!("nonce"))]));
    }
    if truthy(&get(inp, "reauth_required")) && !truthy(&get(inp, "reauth_valid")) {
        let pending = json!({"kind": "reauth", "action": action, "idx": idx,
                             "tail": tail_v, "created": get(inp, "now"), "attempts": 0});
        return reply("🔐 该操作需要重新输入管理员密码确认。", back_kb_text("x", "❌ 取消"),
            extra(vec![("handled", json!(true)), ("gate", json!("reauth")),
                       ("pending", pending)]));
    }
    if inp.contains_key("consume_ok") && !truthy(&get(inp, "consume_ok")) {
        let ev = or_val(&[get(inp, "consume_error")]);
        let msg = if truthy(&ev) { s(&ev) } else { "确认已失效，请重新打开菜单。".into() };
        return reply(&format!("❌ {}", msg), back_kb("o:menu"),
            extra(vec![("handled", json!(true)), ("gate", json!("consume"))]));
    }
    let mut r = if inp.contains_key("confirmed") { confirmed_target(inp) } else {
        flat("target", extra(vec![("error", Value::Null), ("target", json!(tail_v))]))
    };
    let o = r.as_object_mut().unwrap();
    o.insert("handled".into(), json!(true));
    o.insert("gate".into(), json!("ok"));
    r
}
fn confirm_resetadminpw(_inp: &Map<String, Value>) -> Value {
    flat("execute", extra(vec![("executed", json!(true)),
        ("calls", json!(["reset_admin_password"]))]))
}
fn confirm_changeip(inp: &Map<String, Value>) -> Value {
    let inst_v = get(inp, "inst");
    if !truthy(&inst_v) {
        return reply("❌ 实例列表已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("calls", json!(["gone"]))]));
    }
    let inst = d(&inst_v);
    let draft = d(&get(inp, "draft"));
    let prefix = s(&or_val(&[get(&draft, "prefix"), get(inp, "prefix")]));
    let rv = or_val(&[get(&draft, "retries"), get(&draft, "max_retries"), get(inp, "retries")]);
    let mut retries = parse_int(&rv, Some(10)).unwrap_or(10);
    if retries <= 0 { retries = 10; }
    let name = name_of(&inst_v);
    let old_ip = s(&or_val(&[get(&inst, "public_ip"), get(inp, "old_ip")]));
    let mut calls = vec!["register_change_ip", "stop_watcher"];
    if truthy(&get(inp, "progress_msg")) { calls.push("store_task_progress"); }
    let base = |more: Vec<(&str, Value)>| -> Map<String, Value> {
        let mut pairs = vec![("name", json!(name)), ("old_ip", json!(old_ip)),
            ("prefix", json!(prefix)), ("retries", json!(retries)),
            ("calls", json!(calls)),
            ("keyboard", json!([[btn("🛑 停止换 IP", "changeip:stop")]]))];
        pairs.extend(more);
        extra(pairs)
    };
    // note: reply() keyboard arg overridden by base keyboard like Python **base
    let kb = json!([[btn("🛑 停止换 IP", "changeip:stop")]]);
    if stage(inp).is_some() {
        let cancelled = truthy(&get(&d(&get(inp, "record")), "cancelled"));
        return reply(&fmt_error(inp), back_kb("o:menu"), base(vec![
            ("updated", json!(if cancelled { "cancelled" } else { "failed" })),
            ("edit", json!(truthy(&get(inp, "progress_msg"))))]));
    }
    let result = get(inp, "result");
    let dns_names: Vec<String> = lst(&get(&d(&get(inp, "dns")), "updated"))
        .iter().map(|x| s(x)).collect();
    if let Value::Object(rm) = &result {
        if truthy(&get(rm, "stopped")) || truthy(&get(rm, "cancelled")) {
            let cv = or_val(&[get(rm, "current"), get(rm, "new")]);
            let cur = if truthy(&cv) { s(&cv) } else { "?".into() };
            let attempts = parse_int(&get(rm, "attempts"), Some(0)).unwrap();
            return reply(&format!("🛑 换 IP 已停止。当前 IP：{}（尝试 {} 次）", cur, attempts),
                back_kb("o:menu"), base(vec![("updated", json!("cancelled")),
                    ("edit", json!(truthy(&get(inp, "progress_msg"))))]));
        }
        let nv = or_val(&[get(rm, "new")]);
        let new_ip = if truthy(&nv) { s(&nv) } else { "?".into() };
        let attempts = parse_int(&get(rm, "attempts"), Some(1)).unwrap();
        let matched = if rm.contains_key("matched") { truthy(&get(rm, "matched")) } else { true };
        let hit = !prefix.is_empty() && new_ip.starts_with(&prefix);
        let old_disp = if old_ip.is_empty() { "—".to_string() } else { old_ip.clone() };
        let mut lines = vec![format!("✅ 换 IP 完成：{} → {}（尝试 {} 次）", old_disp, new_ip, attempts)];
        if !prefix.is_empty() {
            lines.push(if matched && hit { "🎯 已命中目标前缀。".into() }
                       else { "⚠️ 未命中目标前缀。".into() });
        }
        if !dns_names.is_empty() {
            lines.push(format!("🌐 DNS 已同步：{}", dns_names.join("、")));
        }
        let bark = json!({"title": "换 IP 完成",
                          "body": format!("{} {} → {}", name, old_disp, new_ip)});
        let matched_out = if !prefix.is_empty() { matched && hit } else { matched };
        return reply(&lines.join("\n"), back_kb("o:menu"), base(vec![
            ("updated", json!("done")), ("new_ip", json!(new_ip)),
            ("attempts", json!(attempts)), ("matched", json!(matched_out)),
            ("bark", bark), ("edit", json!(truthy(&get(inp, "progress_msg"))))]));
    }
    if let Value::String(rs) = &result {
        if !rs.is_empty() {
            return reply(&format!("✅ 换 IP 完成：{}", rs), back_kb("o:menu"),
                base(vec![("updated", json!("done")), ("new_ip", json!(rs))]));
        }
    }
    let _ = kb;
    let err = err_text(inp);
    let old_disp = if old_ip.is_empty() { "—".to_string() } else { old_ip.clone() };
    let mut lines = vec![format!("❌ 换 IP 未完成：{}", old_disp)];
    if !err.is_empty() { lines.push(err); }
    if !dns_names.is_empty() {
        lines.push(format!("🌐 DNS 已同步：{}", dns_names.join("、")));
    }
    let kb2 = json!([[btn("🔁 重试换 IP", "changeip:retry")], [btn("返回", "o:menu")]]);
    let mut ex = base(vec![("updated", json!("failed")),
        ("pending", json!({"kind": "changeip", "old_ip": old_ip, "prefix": prefix}))]);
    ex.insert("keyboard".into(), kb2.clone());
    reply(&lines.join("\n"), kb2, ex)
}
fn confirm_resize(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    let target = d(&get(inp, "target"));
    if !truthy(&inst) || target.is_empty() {
        return reply("❌ 列表已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("expired"))]));
    }
    let ocpus = parse_int(&or_val(&[get(&target, "ocpus")]), Some(0)).unwrap_or(0);
    let mv = or_val(&[get(&target, "memoryInGBs"), get(&target, "memory")]);
    let memory = parse_int(&mv, Some(0)).unwrap_or(0);
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["update_shape"]))]));
    }
    reply(&format!("✅「{}」已调整为 {} OCPU / {}GB。", name_of(&inst), ocpus, memory),
        back_kb("o:menu"), extra(vec![("calls", json!(["update_shape"])),
            ("ocpus", json!(ocpus)), ("memory", json!(memory))]))
}
fn del_one(inp: &Map<String, Value>, key: &str, label: &str) -> Value {
    let item = get(inp, key);
    if !truthy(&item) {
        return reply(&format!("❌ {}不存在或已过期。", label), back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    if inp.contains_key("confirmed") && !truthy(&get(inp, "confirmed")) {
        return reply("❌ 确认已失效，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("失效"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!([format!("delete_{}", key)]))]));
    }
    reply(&format!("✅ {}「{}」已删除。", label, name_of(&item)), back_kb("o:menu"),
        extra(vec![("calls", json!([format!("delete_{}", key)])),
                   ("deleted", json!(true))]))
}
fn del_sel(inp: &Map<String, Value>, pop_key: &str) -> Value {
    let idx = s(&or_val(&[get(inp, "idx")]));
    let parts: Vec<&str> = idx.split(',').map(|p| p.trim())
        .filter(|p| !p.is_empty()).collect();
    let mut indices: Vec<i64> = Vec::new();
    for p in parts {
        match p.parse::<i64>() {
            Ok(v) => indices.push(v),
            Err(_) => return reply("❌ 参数错误，请重新打开菜单。", back_kb("o:menu"),
                extra(vec![("error", json!("参数"))])),
        }
    }
    let backups = lst(&get(inp, "backups"));
    let results = lst(&get(inp, "results"));
    let mut deleted: Vec<String> = Vec::new();
    let mut failed: Vec<String> = Vec::new();
    for (pos, i) in indices.iter().enumerate() {
        if *i < 0 || (*i as usize) >= backups.len() {
            failed.push(format!("下标 {} 已过期", i)); continue;
        }
        let item = &backups[*i as usize];
        let res = if pos < results.len() { d(&results[pos]) } else { Map::new() };
        if truthy(&get(&res, "error")) || truthy(&get(&res, "failed")) {
            let ev = or_val(&[get(&res, "error")]);
            let msg = if truthy(&ev) { s(&ev) } else { "删除失败".into() };
            failed.push(format!("{}：{}", name_of(item), msg));
        } else {
            deleted.push(name_of(item));
        }
    }
    if deleted.is_empty() && failed.is_empty() {
        return reply("没有删除任何备份。", back_kb("o:menu"), extra(vec![
            ("deleted", json!([])), ("failed", json!([])),
            ("calls", json!([format!("pop_{}", pop_key)]))]));
    }
    let mut lines: Vec<String> = Vec::new();
    if !deleted.is_empty() {
        lines.push(format!("✅ 已删除 {} 个备份：{}", deleted.len(), deleted.join("、")));
    }
    if !failed.is_empty() {
        lines.push(format!("❌ 失败：{}", failed.join("；")));
    }
    reply(&lines.join("\n"), back_kb("o:menu"), extra(vec![
        ("deleted", json!(deleted)), ("failed", json!(failed)),
        ("calls", json!([format!("pop_{}", pop_key), "delete_backups".to_string()]))]))
}
fn confirm_deloldestbb(inp: &Map<String, Value>) -> Value {
    let vol = get(inp, "vol");
    if !truthy(&vol) {
        return reply("❌ 卷不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    let oldest = get(inp, "oldest");
    if !truthy(&oldest) {
        return reply("没有可删除的旧备份。", back_kb("o:menu"),
            extra(vec![("deleted", json!(false))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["delete_oldest", "create_backup"]))]));
    }
    let new = get(inp, "backup");
    reply(&format!("✅ 已删除最旧备份「{}」，新备份「{}」创建中，卷「{}」继续监控。",
                   name_of(&oldest), name_of(&new), name_of(&vol)),
        back_kb("o:menu"), extra(vec![
            ("calls", json!(["delete_oldest", "create_backup", "watch"])),
            ("deleted", json!(true))]))
}
fn confirm_restorebb(inp: &Map<String, Value>) -> Value {
    let backup_v = get(inp, "backup");
    if !truthy(&backup_v) {
        return reply("❌ 备份不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    let backup = d(&backup_v);
    let name = s(&or_val(&[get(inp, "name")]));
    if name.is_empty() {
        return reply("❌ 恢复名称已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    let detected = d(&get(inp, "detected"));
    let sv = or_val(&[get(&detected, "shape"), get(inp, "shape")]);
    let shape = if truthy(&sv) { s(&sv) } else { "VM.Standard.A1.Flex".into() };
    let ov = or_val(&[get(&detected, "ocpus"), get(inp, "ocpus")]);
    let mut ocpus = parse_int(&ov, None);
    let mv = or_val(&[get(&detected, "memory"), get(&detected, "memoryInGBs"), get(inp, "memory")]);
    let mut memory = parse_int(&mv, None);
    if shape.contains("Flex") {
        if ocpus.is_none() { ocpus = Some(DEFAULT_OCPUS); }
        if memory.is_none() { memory = Some(DEFAULT_MEMORY_GB); }
    }
    if stage(inp).as_deref() == Some("capacity") || truthy(&get(inp, "cap_error")) {
        return reply("❌ A1 免费额度不足，无法恢复。", back_kb("o:menu"),
            extra(vec![("error", json!("capacity"))]));
    }
    let can = get(inp, "can");
    if let Value::Object(cm) = &can {
        let ok = if cm.contains_key("ok") { truthy(&get(cm, "ok")) } else { true };
        if !ok {
            let rv = or_val(&[get(cm, "reason")]);
            let reason = if truthy(&rv) { s(&rv) } else { "额度不够".into() };
            return reply(&format!("❌ 配额不足：{}", reason), back_kb("o:menu"),
                extra(vec![("error", json!("quota"))]));
        }
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["can_launch"]))]));
    }
    let ad = s(&or_val(&[get(inp, "ad"), get(inp, "availability_domain")]));
    if ad.is_empty() || ad.contains("占位") || ad == "AD-1-placeholder" {
        return reply("❌ 可用域未配置，无法恢复。", back_kb("o:menu"),
            extra(vec![("error", json!("ad"))]));
    }
    let subnet = s(&or_val(&[get(inp, "subnet")]));
    if subnet.contains("占位") {
        return reply("❌ 子网未配置，无法恢复。", back_kb("o:menu"),
            extra(vec![("error", json!("subnet"))]));
    }
    let mut keys = s(&or_val(&[get(inp, "keys")]));
    if keys.contains("占位") { keys = String::new(); }
    let result = d(&get(inp, "result"));
    let inst_id = or_val(&[get(&result, "id"), get(&result, "instance_id")]);
    let bv = or_val(&[get(&backup, "size"), get(inp, "boot_gb")]);
    let boot_gb = parse_int(&bv, Some(DEFAULT_BOOT_GB)).unwrap_or(DEFAULT_BOOT_GB);
    let public = if inp.contains_key("public") { truthy(&get(inp, "public")) } else { true };
    reply(&format!("✅ 已恢复「{}」（{}），实例 …{}。", name, shape, tail(&inst_id, 12)),
        back_kb("o:menu"), extra(vec![("calls", json!(["restore_backup"])),
            ("shape", json!(shape)),
            ("ocpus", match ocpus { Some(v) => json!(v), None => Value::Null }),
            ("memory", match memory { Some(v) => json!(v), None => Value::Null }),
            ("boot_gb", json!(boot_gb)), ("keys_present", json!(!keys.is_empty())),
            ("public_ip", json!(public))]))
}
fn confirm_bootswap(inp: &Map<String, Value>) -> Value {
    let backups = lst(&get(inp, "backups"));
    let inst = get(inp, "inst");
    let bidx = parse_int(&get(inp, "idx"), Some(-1)).unwrap_or(-1);
    if !truthy(&inst) || bidx < 0 || (bidx as usize) >= backups.len() {
        return reply("❌ 选择已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    let backup = &backups[bidx as usize];
    let space = d(&get(inp, "space"));
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["check_space"]))]));
    }
    if !space.is_empty() {
        let ok = if space.contains_key("ok") { truthy(&get(&space, "ok")) } else { true };
        if !ok {
            let remaining = parse_int(&get(&space, "remaining"), Some(0)).unwrap_or(0);
            let nv = or_val(&[get(&space, "need"), get(&d(backup), "size")]);
            let need = parse_int(&nv, Some(0)).unwrap_or(0);
            return reply(&format!("❌ 硬盘额度不足：剩余 {}GB，需要 {}GB。", remaining, need),
                back_kb("o:menu"), extra(vec![("error", json!("quota"))]));
        }
    }
    if truthy(&get(inp, "running")) {
        return reply("⏳ 正在换盘，请等待完成。", back_kb("o:menu"),
            extra(vec![("running", json!(true))]));
    }
    if truthy(&get(inp, "thread_error")) {
        return reply("❌ 换盘任务启动失败。", back_kb("o:menu"),
            extra(vec![("calls", json!(["discard_running"]))]));
    }
    reply(&format!("🔄 开始换盘：「{}」← 备份「{}」。", name_of(&inst), name_of(backup)),
        back_kb("o:menu"), extra(vec![
            ("calls", json!(["add_running", "start_thread"])),
            ("token_present", json!(truthy(&get(inp, "token_present")))),
            ("chat", get(inp, "chat")), ("daemon", json!(true))]))
}
fn confirm_bootshrink(inp: &Map<String, Value>) -> Value {
    let plan = d(&get(inp, "plan"));
    if !truthy(&get(&plan, "instance_id")) && !truthy(&get(&plan, "instance")) {
        return reply("❌ 缩容计划已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if truthy(&get(inp, "running")) {
        return reply("⏳ 正在缩容，请等待完成。", back_kb("o:menu"),
            extra(vec![("running", json!(true))]));
    }
    let helper = get(inp, "helper");
    if truthy(&get(&plan, "helper_id")) && !truthy(&helper) {
        return reply("❌ 辅助实例记录已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    let hv = or_val(&[get(inp, "ssh_host")]);
    let host: Option<String> = if truthy(&hv) { Some(s(&hv)) } else { None };
    if host.is_none() {
        let ev = or_val(&[get(inp, "ssh_error")]);
        let err = if truthy(&ev) { s(&ev) } else { "未知错误".into() };
        return reply(&format!("❌ 无法连接辅助实例「{}」：{}，缩容未开始。",
                              name_of(&helper), err),
            back_kb("o:menu"), extra(vec![("calls", json!(["discard_running"])),
                                           ("started", json!(false))]));
    }
    if truthy(&get(inp, "thread_error")) {
        return reply("❌ 缩容任务启动失败。", back_kb("o:menu"),
            extra(vec![("calls", json!(["discard_running"]))]));
    }
    let ov = or_val(&[get(&plan, "old_size"), get(&plan, "old_gb")]);
    let old_gb = parse_int(&ov, Some(0)).unwrap_or(0);
    let nv = or_val(&[get(&plan, "new_size"), get(&plan, "new_gb")]);
    let new_gb = parse_int(&nv, Some(0)).unwrap_or(0);
    reply(&format!("🔄 开始缩容：{}GB → {}GB。", old_gb, new_gb), back_kb("o:menu"),
        extra(vec![("calls", json!(["add_running", "start_thread"])),
            ("host", json!(host.unwrap())), ("chat", get(inp, "chat")),
            ("daemon", json!(true))]))
}
fn confirm_delmfa(inp: &Map<String, Value>) -> Value {
    let denied = denied_text(inp);
    if !denied.is_empty() {
        return reply(&denied, back_kb("o:users"), extra(vec![]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:users"),
            extra(vec![("calls", json!(["list_mfa"]))]));
    }
    let devices = lst(&get(inp, "devices"));
    if devices.is_empty() {
        return reply("没有任何 MFA 设备。", back_kb("o:users"),
            extra(vec![("deleted", json!([]))]));
    }
    let results = lst(&get(inp, "results"));
    let mut deleted: Vec<String> = Vec::new();
    let mut failed: Vec<String> = Vec::new();
    for (pos, dev) in devices.iter().enumerate() {
        let res = if pos < results.len() { d(&results[pos]) } else { Map::new() };
        let idv = or_val(&[get(&d(dev), "id")]);
        let def = if truthy(&idv) { s(&idv) } else { "?".into() };
        let label = name_of_def(dev, &def);
        if truthy(&get(&res, "error")) || truthy(&get(&res, "failed")) {
            failed.push(label);
        } else { deleted.push(label); }
    }
    let mut lines = vec![format!("✅ 已删除 {} 个 MFA 设备。", deleted.len())];
    if !failed.is_empty() {
        lines.push(format!("❌ 以下设备删除失败，请手动处理：{}", failed.join("、")));
    }
    reply(&lines.join("\n"), back_kb("o:users"), extra(vec![
        ("deleted", json!(deleted)), ("failed", json!(failed)),
        ("calls", json!(["delete_mfa"]))]))
}
fn confirm_rename(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    let new_name = s(&or_val(&[get(inp, "new_name")]));
    if !truthy(&inst) || new_name.is_empty() {
        return reply("❌ 列表已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("expired"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["rename_instance"]))]));
    }
    reply(&format!("✅ 已改名：「{}」→「{}」。", name_of(&inst), new_name),
        back_kb("o:menu"),
        extra(vec![("calls", json!(["rename_instance", "pop_pending"]))]))
}
fn confirm_dd(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !truthy(&inst) {
        return reply("❌ 实例列表已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("gone"))]));
    }
    if !truthy(&get(inp, "password_present")) {
        return reply(&format!("🔐 DD「{}」需要先输入 root 密码。", name_of(&inst)),
            back_kb_text("x", "❌ 取消"), extra(vec![
                ("pending", json!({"kind": "dd_password",
                    "idx": parse_int(&get(inp, "idx"), Some(-1)).unwrap()})),
                ("need_password", json!(true))]));
    }
    reply(&format!("💿 开始 DD「{}」。", name_of(&inst)), back_kb("o:menu"),
        extra(vec![("calls", json!(["dd_start"])), ("password_present", json!(true))]))
}
fn confirm_batch(inp: &Map<String, Value>) -> Value {
    let raw_action = s(&or_val(&[get(inp, "action")]));
    let action = raw_action.replacen("batch", "", 1);
    let instances = lst(&get(inp, "instances"));
    let mut selected: Vec<i64> = lst(&get(inp, "selected")).iter()
        .map(|x| parse_int(x, Some(-1)).unwrap_or(-1)).collect();
    selected.sort();
    let chosen: Vec<Value> = selected.iter()
        .filter(|i| **i >= 0 && (**i as usize) < instances.len())
        .map(|i| instances[*i as usize].clone()).collect();
    if chosen.is_empty() {
        return reply("❌ 选择已过期，请重新打开菜单。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if action == "terminate" {
        let mut ids: Vec<String> = chosen.iter()
            .map(|c| s(&or_val(&[get(&d(c), "id")]))).collect();
        ids.sort();
        let target = ids.join(",");
        if inp.contains_key("confirmed") && s(&get(inp, "confirmed")) != target {
            return reply("❌ 目标不一致，已取消操作。", back_kb("o:menu"),
                extra(vec![("error", json!("不一致"))]));
        }
    }
    let verb = match action.as_str() {
        "start" => "开机", "stop" => "关机",
        "restart" => "重启", "terminate" => "删除",
        _ => return reply("❌ 未知批量动作。", back_kb("o:menu"),
            extra(vec![("error", json!("unknown"))])),
    };
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!([format!("batch_{}", action)]))]));
    }
    let names: Vec<String> = chosen.iter().map(|c| name_of(c)).collect();
    reply(&format!("✅ 批量{}完成：{}。", verb, names.join("、")), back_kb("o:menu"),
        extra(vec![("calls", json!([format!("batch_{}", action),
                    "pop_selected".to_string(), "pop_pending".to_string()])),
            ("names", json!(names)), ("verb", json!(verb))]))
}
fn confirm_delbucket(inp: &Map<String, Value>) -> Value {
    let buckets = lst(&get(inp, "buckets"));
    let idx = parse_int(&get(inp, "idx"), Some(-1)).unwrap_or(-1);
    if idx < 0 || (idx as usize) >= buckets.len() {
        return reply("❌ 存储桶不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    let bucket = &buckets[idx as usize];
    if inp.contains_key("confirmed") && s(&get(inp, "confirmed")) != name_of(bucket) {
        return reply("❌ 目标不一致，已取消操作。", back_kb("o:menu"),
            extra(vec![("error", json!("不一致"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["delete_bucket"]))]));
    }
    reply(&format!("✅ 存储桶「{}」已删除。", name_of(bucket)), back_kb("o:menu"),
        extra(vec![("calls", json!(["delete_bucket"])), ("deleted", json!(true))]))
}
fn confirm_delobj(inp: &Map<String, Value>) -> Value {
    let buckets = lst(&get(inp, "buckets"));
    let objects = lst(&get(inp, "objects"));
    let bidx = parse_int(&get(inp, "bucket_idx"), Some(-1)).unwrap_or(-1);
    let idx = parse_int(&get(inp, "idx"), Some(-1)).unwrap_or(-1);
    if bidx < 0 || (bidx as usize) >= buckets.len() ||
       idx < 0 || (idx as usize) >= objects.len() {
        return reply("❌ 对象不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    let obj = &objects[idx as usize];
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["delete_object"]))]));
    }
    reply(&format!("✅ 对象「{}」已删除。", name_of(obj)), back_kb("o:menu"),
        extra(vec![("calls", json!(["delete_object"])), ("deleted", json!(true))]))
}
fn confirm_createsender(inp: &Map<String, Value>) -> Value {
    let email = s(&or_val(&[get(inp, "email")]));
    if email.is_empty() {
        return reply("❌ 发件人信息已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["create_sender"]))]));
    }
    reply(&format!("✅ 发件人 {} 已创建，请查收验证邮件。", email), back_kb("o:menu"),
        extra(vec![("calls", json!(["create_sender", "pop_pending"]))]))
}
fn confirm_firewallallow(inp: &Map<String, Value>) -> Value {
    let pending = d(&get(inp, "pending"));
    if !truthy(&get(&pending, "instance")) || !truthy(&get(&pending, "port")) {
        return reply("❌ 防火墙操作已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if stage(inp).as_deref() == Some("value") {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("error", json!("value"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["allow_firewall"]))]));
    }
    let result = d(&get(inp, "result"));
    let port = parse_int(&get(&pending, "port"), Some(0)).unwrap_or(0);
    let sv = or_val(&[get(inp, "source"), get(&pending, "source")]);
    let source = if truthy(&sv) { s(&sv) } else { "0.0.0.0/0".into() };
    let text = if truthy(&get(&result, "already")) {
        format!("✅ 端口 {} 已对 {} 放行（此前已存在）。", port, source)
    } else {
        let dv = or_val(&[get(&result, "describe")]);
        let desc = if truthy(&dv) { s(&dv) } else { "规则已添加".into() };
        format!("✅ 已放行端口 {}（来源 {}）：{}", port, source, desc)
    };
    reply(&text, back_kb("o:menu"), extra(vec![
        ("calls", json!(["allow_firewall", "pop_pending"])),
        ("port", json!(port)), ("source", json!(source))]))
}
fn confirm_tftpon(inp: &Map<String, Value>) -> Value {
    let pending = d(&get(inp, "pending"));
    let mv = or_val(&[get(&pending, "minutes"), get(inp, "minutes")]);
    let minutes = parse_int(&mv, None);
    if !matches!(minutes, Some(10) | Some(30) | Some(60)) {
        return reply("❌ TFTP 操作已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    let minutes = minutes.unwrap();
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["tftp_start"]))]));
    }
    let status = d(&get(inp, "status"));
    let node = s(&or_val(&[get(&status, "node"), get(inp, "node_ip")]));
    let source = s(&or_val(&[get(inp, "source"), get(&pending, "source")]));
    let node_disp = if node.is_empty() { "面板".to_string() } else { node.clone() };
    reply(&format!("✅ TFTP 已开启 {} 分钟（节点 {}，来源 {}）。", minutes, node_disp, source),
        back_kb("o:menu"), extra(vec![
            ("calls", json!(["tftp_start", "pop_pending"])),
            ("minutes", json!(minutes)), ("node", json!(node)),
            ("source", json!(source))]))
}
fn confirm_tftpoff(inp: &Map<String, Value>) -> Value {
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["tftp_stop"]))]));
    }
    let enabled = truthy(&get(&d(&get(inp, "status")), "enabled"));
    if enabled {
        return reply("⚠️ TFTP 仍处于开启状态。", back_kb("o:menu"),
            extra(vec![("calls", json!(["tftp_stop"])), ("enabled", json!(true))]));
    }
    reply("✅ TFTP 已关闭。", back_kb("o:menu"),
        extra(vec![("calls", json!(["tftp_stop"])), ("enabled", json!(false))]))
}
fn confirm_a1downscale(inp: &Map<String, Value>) -> Value {
    let pending = d(&get(inp, "pending"));
    if !truthy(&get(&pending, "profile")) || !truthy(&get(&pending, "actions")) {
        return reply("❌ 降配计划已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if !truthy(&get(inp, "token_present")) || !truthy(&get(inp, "chat")) {
        return reply("❌ 缺少通知配置，降配未开始。", back_kb("o:menu"),
            extra(vec![("started", json!(false))]));
    }
    reply("🔄 开始 A1 降配。", back_kb("o:menu"), extra(vec![
        ("calls", json!(["pop_pending", "start_thread"])),
        ("started", json!(true)), ("token_present", json!(true)),
        ("chat", get(inp, "chat"))]))
}
fn confirm_delemaildomain(inp: &Map<String, Value>) -> Value {
    let pending = d(&get(inp, "pending"));
    let domain = s(&or_val(&[get(&pending, "domain"), get(&pending, "name"),
                             get(&pending, "id")]));
    if domain.is_empty() {
        return reply("❌ 邮件域名操作已过期，请重新操作。", back_kb("o:menu"),
            extra(vec![("error", json!("过期"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["list_email_domains"]))]));
    }
    let domains: Vec<String> = lst(&get(inp, "domains")).iter().map(|x| {
        let xm = d(x);
        let v = or_val(&[get(&xm, "name"), get(&xm, "id"), x.clone()]);
        s(&v)
    }).collect();
    if !domains.is_empty() && !domains.contains(&domain) {
        return reply(&format!("域名 {} 不存在，无需删除。", domain), back_kb("o:menu"),
            extra(vec![("calls", json!(["pop_pending"])), ("deleted", json!(false))]));
    }
    reply(&format!("✅ 邮件域名 {} 已删除。", domain), back_kb("o:menu"),
        extra(vec![("calls", json!(["delete_email_domain", "pop_pending"])),
                   ("deleted", json!(true))]))
}
fn confirm_delplan(inp: &Map<String, Value>) -> Value {
    let idx = s(&or_val(&[get(inp, "idx")]));
    if !truthy(&get(inp, "deleted")) {
        return reply("❌ 计划不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    }
    reply(&format!("✅ 计划 {} 已删除。", idx), back_kb("o:menu"),
        extra(vec![("calls", json!(["delete_plan"]))]))
}
fn confirm_restart(inp: &Map<String, Value>) -> Value {
    let services = lst(&get(inp, "services"));
    let action = s(&or_val(&[get(inp, "action")]));
    let idx = parse_int(&get(inp, "idx"), Some(-1)).unwrap_or(-1);
    let svc_name: String;
    if action == "bot" || (idx == -1 && services.is_empty()) {
        svc_name = "bot".into();
    } else if idx < 0 || (idx as usize) >= services.len() {
        return reply("❌ 服务不存在或已过期。", back_kb("o:menu"),
            extra(vec![("error", json!("不存在"))]));
    } else {
        let svc = &services[idx as usize];
        svc_name = if svc.is_object() { name_of(svc) } else { s(svc) };
    }
    if stage(inp).is_some() {
        return reply(&format!("❌ 重启「{}」失败。", svc_name), back_kb("o:menu"),
            extra(vec![("calls", json!(["restart_service"]))]));
    }
    if svc_name == "bot" {
        return reply("🔄 正在重启机器人…", back_kb("o:menu"),
            extra(vec![("calls", json!(["restart_service"]))]));
    }
    reply(&format!("✅ 服务「{}」已重启。", svc_name), back_kb("o:menu"),
        extra(vec![("calls", json!(["restart_service"]))]))
}
fn confirm_openport(inp: &Map<String, Value>) -> Value {
    let security_id = s(&or_val(&[get(inp, "security_id")]));
    if security_id.is_empty() || security_id.chars().all(|c| c == 'x') {
        return reply("❌ 安全列表未配置，无法开端口。", back_kb("o:menu"),
            extra(vec![("error", json!("未配置"))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["open_port"]))]));
    }
    let port = parse_int(&get(inp, "port"), Some(0)).unwrap_or(0);
    let added = truthy(&get(inp, "added"));
    reply(&format!("✅ 端口 {} 已{}，注意该端口已对外暴露。", port,
                   if added { "新增放行" } else { "存在放行规则" }),
        back_kb("o:menu"), extra(vec![("calls", json!(["open_port"])),
            ("port", json!(port)), ("added", json!(added)),
            ("fallback", json!(!truthy(&get(inp, "panel_cli"))))]))
}
fn confirm_upgrade(inp: &Map<String, Value>) -> Value {
    if !truthy(&get(inp, "is_repo")) {
        return reply("当前不是 git 仓库安装，请手动升级：pip install -U 或 git pull 后重启。",
            back_kb("o:menu"), extra(vec![("manual", json!(true))]));
    }
    if stage(inp).is_some() {
        return reply(&fmt_error(inp), back_kb("o:menu"),
            extra(vec![("calls", json!(["upgrade"]))]));
    }
    let result = d(&get(inp, "result"));
    let tag = s(&or_val(&[get(&result, "tag")]));
    let commit = or_val(&[get(&result, "commit")]);
    let mut text = "✅ 升级完成".to_string();
    if !tag.is_empty() { text += &format!("（{}）", tag); }
    if truthy(&commit) { text += &format!(" commit {}", tail(&commit, 7)); }
    reply(&format!("{}。", text), back_kb("o:menu"),
        extra(vec![("calls", json!(["upgrade"])), ("manual", json!(false))]))
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "a1_health_handler" => a1_health_handler(inp),
        "fmt_a1_health" => fmt_a1_health(inp),
        "fresh_precheck" => fresh_precheck(inp),
        "fresh_precheck_async" => fresh_precheck_async(inp),
        "locked_delete_user" => locked_delete_user(inp),
        "locked_delete_group" => locked_delete(inp, "group", "组"),
        "locked_delete_policy" => locked_delete(inp, "policy", "策略"),
        "locked_remove" => locked_remove(inp),
        "confirmed_target" => confirmed_target(inp),
        "confirm_entry" => confirm_entry(inp),
        "confirm_gates" => confirm_gates(inp),
        "confirm_resetadminpw" => confirm_resetadminpw(inp),
        "confirm_changeip" => confirm_changeip(inp),
        "confirm_resize" => confirm_resize(inp),
        "confirm_delvol" => del_one(inp, "vol", "卷"),
        "confirm_delbb" => del_one(inp, "backup", "备份"),
        "confirm_delbbsel" => del_sel(inp, "selected"),
        "confirm_delibbsel" => del_sel(inp, "ib_selected"),
        "confirm_deloldestbb" => confirm_deloldestbb(inp),
        "confirm_restorebb" => confirm_restorebb(inp),
        "confirm_bootswap" => confirm_bootswap(inp),
        "confirm_bootshrink" => confirm_bootshrink(inp),
        "confirm_delmfa" => confirm_delmfa(inp),
        "confirm_rename" => confirm_rename(inp),
        "confirm_dd" => confirm_dd(inp),
        "confirm_batch" => confirm_batch(inp),
        "confirm_delbucket" => confirm_delbucket(inp),
        "confirm_delobj" => confirm_delobj(inp),
        "confirm_createsender" => confirm_createsender(inp),
        "confirm_firewallallow" => confirm_firewallallow(inp),
        "confirm_tftpon" => confirm_tftpon(inp),
        "confirm_tftpoff" => confirm_tftpoff(inp),
        "confirm_a1downscale" => confirm_a1downscale(inp),
        "confirm_delemaildomain" => confirm_delemaildomain(inp),
        "confirm_delplan" => confirm_delplan(inp),
        "confirm_restart" => confirm_restart(inp),
        "confirm_openport" => confirm_openport(inp),
        "confirm_upgrade" => confirm_upgrade(inp),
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
        fail("bad_json", "invalid JSON");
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
        assert!(dispatch("a1_health_handler", &inp).is_some());
        assert!(dispatch("confirm_upgrade", &inp).is_some());
        assert!(dispatch("nope", &inp).is_none());
    }
    #[test]
    fn fresh_precheck_last_admin() {
        let mut inp = Map::new();
        inp.insert("user".into(), json!({"id": "u1", "name": "api_user"}));
        inp.insert("last_admin".into(), json!(true));
        assert!(s(&fresh_precheck(&inp)["text"]).contains("最后一个管理员"));
    }
    #[test]
    fn changeip_prefix_hit() {
        let mut inp = Map::new();
        inp.insert("inst".into(), json!({"name": "ARM_1", "public_ip": "203.0.113.10"}));
        inp.insert("draft".into(), json!({"prefix": "203.0.113.", "retries": 10}));
        inp.insert("result".into(), json!({"new": "203.0.113.99", "attempts": 3}));
        let r = confirm_changeip(&inp);
        assert_eq!(r["matched"], json!(true));
        assert!(s(&r["text"]).contains("已命中目标前缀"));
    }
    #[test]
    fn gates_reauth_pending() {
        let mut inp = Map::new();
        inp.insert("action".into(), json!("deluser"));
        inp.insert("reauth_required".into(), json!(true));
        assert_eq!(confirm_gates(&inp)["gate"], json!("reauth"));
    }
}
