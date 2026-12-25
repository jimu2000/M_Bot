// Batch85 pure logic core: tgbot/handlers_extra first (VERSION 3.52, zh).
// stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e15 { format!("{:.1}", f) }
                else { n.to_string() }
            } else { n.to_string() }
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v { Some(Value::Object(o)) => o.clone(), _ => Map::new() }
}
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn or_val(opts: &[Option<&Value>], default: Value) -> Value {
    for o in opts { if truthy(*o) { return (*o).unwrap().clone(); } }
    default
}
fn or_s(opts: &[Option<&Value>], default: &str) -> String {
    s(Some(&or_val(opts, json!(default))))
}
fn num(v: Option<&Value>, default: f64) -> f64 {
    match v {
        Some(Value::Bool(b)) => if *b { 1.0 } else { 0.0 },
        Some(Value::Number(n)) => n.as_f64().unwrap_or(default),
        Some(Value::String(x)) => x.trim().parse::<f64>().unwrap_or(default),
        _ => default,
    }
}
fn is_num(v: Option<&Value>) -> bool {
    matches!(v, Some(Value::Number(_)))
}
fn f2(v: Option<&Value>) -> String { format!("{:.2}", num(v, 0.0)) }
fn f2n(x: f64) -> String { format!("{:.2}", x) }
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn unwrap(v: Option<&Value>) -> Value {
    match v {
        Some(Value::Object(o)) if o.contains_key("data") =>
            o.get("data").cloned().unwrap_or(Value::Null),
        Some(x) => x.clone(),
        None => Value::Null,
    }
}
fn tail4(v: &str) -> String {
    let chars: Vec<char> = v.chars().collect();
    if chars.len() > 4 { chars[chars.len() - 4..].iter().collect() }
    else { v.into() }
}
fn chat_of(inp: &Value) -> Value {
    let m = d(get(inp, "message"));
    let mc = m.get("chat").cloned().unwrap_or(Value::Null);
    let mcid = d(Some(&mc)).get("id").cloned().unwrap_or(Value::Null);
    or_val(&[get(inp, "chat"), m.get("chat"), Some(&mcid)], Value::Null)
}
fn msg_id(inp: &Value) -> Value {
    let m = d(get(inp, "message"));
    or_val(&[get(inp, "message_id"), m.get("message_id"), m.get("id")],
           Value::Null)
}
fn text_out(text: String) -> Value { json!({"ok": true, "text": text}) }

fn panel_region(inp: &Value) -> Value {
    let mut region = Value::Null;
    if let Some(Value::String(i)) = get(inp, "id") {
        if !i.contains("xxxxxxxx") {
            let parts: Vec<&str> = i.split('.').collect();
            if parts.len() >= 4 && parts[0] == "ocid1" &&
               parts[1] == "securitylist" {
                region = json!(parts[3]);
            }
        }
    }
    json!({"ok": true, "region": region})
}
fn panel_cli(inp: &Value) -> Value {
    let region = get(inp, "region");
    let mut cli = Value::Null;
    if truthy(region) {
        let mut items = lst(get(inp, "profiles"));
        if let Some(Value::Object(o)) = get(inp, "profiles") {
            items = o.iter().map(|(k, v)| {
                let mut m = d(Some(v));
                m.insert("profile".into(), json!(k));
                Value::Object(m)
            }).collect();
        }
        for p in &items {
            let p = d(Some(p));
            if p.get("region") == region {
                cli = json!({"profile": p.get("profile").cloned()
                             .unwrap_or(Value::Null),
                             "region": region.cloned().unwrap()});
                break;
            }
        }
    }
    json!({"ok": true, "cli": cli})
}
fn unwrap_result(inp: &Value) -> Value {
    json!({"ok": true, "result": unwrap(get(inp, "result"))})
}
fn tg_reply(inp: &Value) -> Value {
    json!({"ok": true, "call": "reply", "chat": chat_of(inp),
           "text": get(inp, "text").cloned().unwrap_or(Value::Null),
           "reply_markup": get(inp, "markup").cloned().unwrap_or(Value::Null),
           "parse_mode": get(inp, "parse_mode").cloned().unwrap_or(Value::Null)})
}
fn tg_edit_progress(inp: &Value) -> Value {
    if !truthy(get(inp, "message")) && msg_id(inp).is_null() {
        return json!({"ok": true, "edited": false});
    }
    if stage(inp).as_deref() == Some("edit") {
        return json!({"ok": true, "edited": false, "debug": true});
    }
    json!({"ok": true, "edited": true, "chat": chat_of(inp),
           "message_id": msg_id(inp),
           "text": get(inp, "text").cloned().unwrap_or(Value::Null),
           "reply_markup": Value::Null})
}
fn tg_delete_msg(inp: &Value) -> Value {
    if !truthy(get(inp, "message")) && msg_id(inp).is_null() {
        return json!({"ok": true, "deleted": false});
    }
    if stage(inp).as_deref() == Some("delete") {
        return json!({"ok": true, "deleted": false, "debug": true});
    }
    json!({"ok": true, "deleted": true, "chat": chat_of(inp),
           "message_id": msg_id(inp)})
}
fn tg_delete_prompts(inp: &Value) -> Value {
    let prompts = lst(get(inp, "prompts"));
    if stage(inp).as_deref() == Some("delete") {
        return json!({"ok": true, "deleted": 0, "prompts": prompts,
                      "debug": true});
    }
    json!({"ok": true, "deleted": prompts.len(), "prompts": []})
}
fn tg_track_switch(inp: &Value) -> Value {
    json!({"ok": true, "tracked": true, "chat": chat_of(inp),
           "message_id": msg_id(inp),
           "kind": get(inp, "kind").cloned().unwrap_or(Value::Null)})
}
fn tg_delete_switch(inp: &Value) -> Value {
    if stage(inp).as_deref() == Some("delete") {
        return json!({"ok": true, "deleted": false, "debug": true});
    }
    json!({"ok": true,
           "deleted": truthy(get(inp, "message")) || !msg_id(inp).is_null(),
           "chat": chat_of(inp), "message_id": msg_id(inp)})
}
fn tg_duplicate_switch(inp: &Value) -> Value {
    let existing = lst(get(inp, "existing"));
    let dup = if !existing.is_empty() {
        existing.contains(&msg_id(inp))
    } else { truthy(get(inp, "duplicate")) };
    json!({"ok": true, "duplicate": dup, "message_id": msg_id(inp)})
}
fn tg_switch_label(inp: &Value) -> Value {
    let kind = s(get(inp, "kind"));
    let mapped = match kind.as_str() {
        "start" => Some(json!("开机")), "stop" => Some(json!("关机")),
        "restart" => Some(json!("重启")), "terminate" => Some(json!("删除")),
        _ => None,
    };
    let label = or_val(&[get(inp, "label"), mapped.as_ref()], json!("切换"));
    json!({"ok": true, "label": label})
}
fn tg_show_menu(inp: &Value) -> Value {
    json!({"ok": true, "call": "show_menu", "chat": chat_of(inp),
           "text": or_val(&[get(inp, "text")], json!("主菜单")),
           "reply_markup": get(inp, "markup").cloned().unwrap_or(Value::Null)})
}
fn tg_reply_prompt(inp: &Value) -> Value {
    json!({"ok": true, "call": "reply_prompt", "chat": chat_of(inp),
           "text": get(inp, "text").cloned().unwrap_or(Value::Null),
           "tracked": true,
           "kind": get(inp, "kind").cloned().unwrap_or(Value::Null)})
}
fn tg_callback_data(inp: &Value) -> Value {
    let data = if truthy(get(inp, "query_present")) {
        match get(inp, "data") {
            Some(Value::String(x)) => x.clone(),
            _ => String::new(),
        }
    } else { String::new() };
    json!({"ok": true, "data": data})
}

fn load_presets(inp: &Value) -> Value {
    let path = or_val(&[get(inp, "path")], json!("presets.json"));
    if matches!(stage(inp).as_deref(), Some("os") | Some("value")) {
        return json!({"ok": true, "path": path, "presets": []});
    }
    let presets = match get(inp, "data") {
        Some(Value::Array(a)) => Value::Array(a.clone()),
        _ => json!([]),
    };
    json!({"ok": true, "path": path, "presets": presets})
}
fn clean_preset(inp: &Value) -> Value {
    let mut p = d(get(inp, "preset"));
    p.shift_remove("root_password");
    p.insert("saved_at".into(),
             get(inp, "now").cloned().unwrap_or(Value::Null));
    Value::Object(p)
}
fn save_preset(inp: &Value) -> Value {
    let path = or_val(&[get(inp, "path")], json!("presets.json"));
    let mut presets = lst(get(inp, "presets"));
    presets.push(clean_preset(inp));
    json!({"ok": true, "path": path, "presets": presets,
           "atomic": true, "mode": 600})
}
fn idx_of(inp: &Value, len: usize) -> Option<usize> {
    match get(inp, "idx") {
        Some(Value::Number(n)) => {
            let i = n.as_f64()? as i64;
            if i >= 0 && (i as usize) < len { Some(i as usize) } else { None }
        }
        _ => None,
    }
}
fn update_preset(inp: &Value) -> Value {
    let path = or_val(&[get(inp, "path")], json!("presets.json"));
    let mut presets = lst(get(inp, "presets"));
    let i = idx_of(inp, presets.len());
    if let Some(i) = i { presets[i] = clean_preset(inp); }
    json!({"ok": true, "path": path, "presets": presets,
           "atomic": true, "mode": 600, "updated": i.is_some()})
}
fn delete_preset(inp: &Value) -> Value {
    let path = or_val(&[get(inp, "path")], json!("presets.json"));
    let mut presets = lst(get(inp, "presets"));
    let i = idx_of(inp, presets.len());
    if let Some(i) = i { presets.remove(i); }
    json!({"ok": true, "path": path, "presets": presets,
           "atomic": true, "mode": 600, "deleted": i.is_some()})
}

fn months_of(inp: &Value) -> i64 {
    if is_num(get(inp, "months")) { num(get(inp, "months"), 3.0) as i64 }
    else { 3 }
}
fn fmt_usage_monthly(inp: &Value) -> Value {
    let items = lst(get(inp, "items"));
    let months = months_of(inp);
    if items.is_empty() {
        return text_out(format!("近 {} 个月没有用量记录。", months));
    }
    let mut groups: Vec<(String, f64, f64, Option<Value>)> = vec![];
    for it in &items {
        let it = d(Some(it));
        let t = s(it.get("time"));
        let month = if t.chars().count() >= 7 {
            t.chars().take(7).collect::<String>()
        } else { "未知".into() };
        let pos = match groups.iter().position(|g| g.0 == month) {
            Some(p) => p,
            None => { groups.push((month, 0.0, 0.0, None));
                      groups.len() - 1 }
        };
        groups[pos].1 += num(it.get("amount"), 0.0);
        if s(it.get("service")).contains("Data Transfer") {
            groups[pos].2 += num(it.get("quantity"), 0.0);
        }
        if groups[pos].3.is_none() && truthy(it.get("currency")) {
            groups[pos].3 = it.get("currency").cloned();
        }
    }
    groups.sort_by(|a, b| a.0.cmp(&b.0));
    let currencies = lst(get(inp, "currencies"));
    let mut lines = vec![format!("📈 近 {} 个月流量与费用：", months),
                         String::new()];
    let mut total = 0.0;
    let mut last_cur = json!("SGD");
    for (month, amount, transfer, cur) in &groups {
        let cur = or_val(&[cur.as_ref(), currencies.first()], json!("SGD"));
        last_cur = cur.clone();
        total += amount;
        lines.push(format!("• {}：费用 {} {}，出站流量 {} GB",
                           month, f2n(*amount), s(Some(&cur)),
                           f2n(*transfer)));
    }
    lines.push(String::new());
    lines.push(format!("合计：{} {}", f2n(total), s(Some(&last_cur))));
    text_out(lines.join("\n"))
}
fn fmt_usage_totals(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    let months = months_of(inp);
    if entries.is_empty() {
        return text_out("没有配置任何账号。".into());
    }
    let currencies = lst(get(inp, "currencies"));
    let mut lines = vec![format!("💰 近 {} 个月总花费（{} 个账号）：",
                                 months, entries.len()), String::new()];
    let mut grand = 0.0;
    let mut last_cur: Option<Value> = None;
    for e in &entries {
        let e = d(Some(e));
        let label = or_s(&[e.get("label"), e.get("profile")], "?");
        if e.get("total").map(|v| v.is_null()).unwrap_or(true) {
            lines.push(format!("• {}：查询失败", label));
            continue;
        }
        let cur = or_val(&[e.get("currency"), currencies.first()],
                         json!("SGD"));
        last_cur = Some(cur.clone());
        grand += num(e.get("total"), 0.0);
        lines.push(format!("• {}：{} {}", label, f2(e.get("total")),
                           s(Some(&cur))).trim_end().to_string());
    }
    lines.push(String::new());
    let cur = or_val(&[last_cur.as_ref(), currencies.first()], json!("SGD"));
    lines.push(format!("合计：{} {}", f2n(grand), s(Some(&cur)))
               .trim_end().to_string());
    text_out(lines.join("\n"))
}
fn fmt_monthly_costs(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    if entries.is_empty() {
        return text_out("没有配置任何账号。".into());
    }
    let mut month = Value::Null;
    for e in &entries {
        let e = d(Some(e));
        if truthy(e.get("month")) {
            month = e.get("month").cloned().unwrap();
            break;
        }
    }
    let month = or_val(&[Some(&month), get(inp, "now_month")], json!("?"));
    let mut lines = vec![format!("💰 本月消费（{}，{} 个账号）：",
                                 s(Some(&month)), entries.len()),
                         String::new()];
    let mut grand = 0.0;
    let mut last_cur: Option<Value> = None;
    for e in &entries {
        let e = d(Some(e));
        let label = or_s(&[e.get("label"), e.get("profile")], "?");
        if truthy(e.get("error")) {
            lines.push(format!("• {}：查询失败", label));
            continue;
        }
        let cur = or_val(&[e.get("currency")], json!("SGD"));
        last_cur = Some(cur.clone());
        let cost = num(e.get("cost"), 0.0);
        grand += cost;
        match e.get("budget") {
            None | Some(Value::Null) =>
                lines.push(format!("• {}：{} {}", label, f2n(cost),
                                   s(Some(&cur)))),
            Some(b) => {
                let status = if cost > num(Some(b), 0.0) {
                    " ⚠️ 已超预算"
                } else { " ✅ 未超预算" };
                lines.push(format!("• {}：{} {}（预算 {}）{}", label,
                                   f2n(cost), s(Some(&cur)), f2(Some(b)),
                                   status));
            }
        }
        let regions = lst(e.get("regions"));
        if !regions.is_empty() {
            lines.push("  订阅区域：".to_string() +
                &regions.iter().map(|r| s(Some(r)))
                    .collect::<Vec<_>>().join("、"));
        }
        if e.contains_key("invoices_available") &&
           !truthy(e.get("invoices_available")) {
            lines.push("  发票：暂无发票记录/不可用".into());
        }
        let invoices = lst(e.get("invoices"));
        if !invoices.is_empty() {
            lines.push("  发票：".into());
            for inv in &invoices {
                let inv = d(Some(inv));
                let unpaid = if truthy(inv.get("unpaid")) {
                    "⚠️ 未缴".to_string()
                } else { or_s(&[inv.get("status")], "—") };
                let icur = or_val(&[inv.get("currency"), Some(&cur)],
                                  json!("SGD"));
                lines.push(format!("  • {} {} {} {} {}", s(inv.get("date")),
                                   s(inv.get("number")),
                                   f2(inv.get("amount")),
                                   s(Some(&icur)), unpaid));
            }
        }
    }
    lines.push(String::new());
    let cur = or_val(&[last_cur.as_ref()], json!("SGD"));
    lines.push(format!("合计：{} {}", f2n(grand), s(Some(&cur))));
    text_out(lines.join("\n"))
}

fn get_tenancy(inp: &Value) -> Value {
    let data = unwrap(get(inp, "result"));
    let tenancy = if data.is_object() { data } else { json!({}) };
    json!({"ok": true,
           "compartment": get(inp, "compartment").cloned()
               .unwrap_or(Value::Null),
           "tenancy": tenancy})
}
fn fmt_tenancy(inp: &Value) -> Value {
    let data = get(inp, "data");
    let empty = match data {
        Some(Value::Object(o)) => o.is_empty(),
        _ => true,
    };
    if empty {
        return text_out("订阅信息：无法解析返回结果。".into());
    }
    let data = d(data);
    let mut lines = vec!["📄 订阅信息：".to_string(), String::new(),
        format!("名称：{}", or_s(&[data.get("name")], "?")),
        format!("Home 区域：{}",
                or_s(&[data.get("home_region"), data.get("home")], "?"))];
    if truthy(data.get("description")) {
        lines.push(format!("描述：{}", s(data.get("description"))));
    }
    text_out(lines.join("\n"))
}
fn fmt_tenancies(inp: &Value) -> Value {
    let entries = lst(get(inp, "entries"));
    if entries.is_empty() {
        return text_out("没有配置任何账号。".into());
    }
    let mut sections = vec![format!("📄 订阅信息（{} 个账号）：",
                                    entries.len())];
    for e in &entries {
        let e = d(Some(e));
        let label = or_s(&[e.get("label"), e.get("profile")], "?");
        let empty = match e.get("data") {
            Some(Value::Object(o)) => o.is_empty(),
            _ => true,
        };
        let body = if empty {
            "查询失败。".to_string()
        } else {
            let full = fmt_tenancy(&json!({"data": e.get("data").cloned()
                                           .unwrap_or(Value::Null)}));
            let t = full["text"].as_str().unwrap_or("");
            t.split('\n').skip(2).collect::<Vec<_>>().join("\n")
        };
        sections.push(format!("{}\n{}", label, body));
    }
    text_out(sections.join("\n\n"))
}
fn list_result(inp: &Value) -> Vec<Value> {
    match unwrap(get(inp, "result")) {
        Value::Array(a) => a,
        _ => vec![],
    }
}
fn list_iam_users(inp: &Value) -> Value {
    json!({"ok": true,
           "compartment": get(inp, "compartment").cloned()
               .unwrap_or(Value::Null),
           "users": list_result(inp)})
}
fn fmt_user_list(inp: &Value) -> Value {
    let users = lst(get(inp, "users"));
    if users.is_empty() {
        return text_out("该租户下没有 IAM 用户。".into());
    }
    text_out(format!("👥 云账户（{} 个用户）：\n\n点下面按钮查看详情或操作。",
                     users.len()))
}
fn user_button(inp: &Value) -> Value {
    let u = d(get(inp, "user"));
    let name = or_s(&[u.get("name")], "?");
    let state = or_s(&[u.get("state")], "ACTIVE");
    let text = match state.as_str() {
        "ACTIVE" => format!("👤 {}", name),
        "INACTIVE" => format!("👤 {} · 已停用", name),
        _ => format!("👤 {} · {}", name, state),
    };
    text_out(text)
}
fn fmt_emails(inp: &Value) -> Value {
    let emails: Vec<String> = lst(get(inp, "users")).iter()
        .filter(|u| truthy(d(Some(u)).get("email")))
        .map(|u| s(d(Some(u)).get("email"))).collect();
    if emails.is_empty() {
        return text_out("没有查到任何用户邮箱。".into());
    }
    let mut lines = vec![format!("📧 用户邮箱（{} 个）：", emails.len()),
                         String::new()];
    lines.extend(emails.iter().map(|e| format!("• {}", e)));
    text_out(lines.join("\n"))
}
fn list_work_requests(inp: &Value) -> Value {
    let limit = if is_num(get(inp, "limit")) {
        num(get(inp, "limit"), 10.0) as i64
    } else { 10 };
    let reqs = list_result(inp);
    let sliced: Vec<Value> = if limit >= 0 {
        reqs.into_iter().take(limit as usize).collect()
    } else { vec![] };
    json!({"ok": true,
           "compartment": get(inp, "compartment").cloned()
               .unwrap_or(Value::Null),
           "limit": limit, "requests": sliced})
}
fn fmt_work_requests(inp: &Value) -> Value {
    let reqs = lst(get(inp, "requests"));
    if reqs.is_empty() {
        return text_out("最近没有工作请求记录。".into());
    }
    let mut lines = vec!["🛠 最近工作请求：".to_string(), String::new()];
    for r in &reqs {
        let r = d(Some(r));
        let status = or_s(&[r.get("status")], "?");
        let mark = if status == "FAILED" { "❌" } else { "•" };
        let accepted: String = s(r.get("accepted")).chars().take(19)
            .collect::<String>().replace('T', " ");
        lines.push(format!("{} {}：{}（{}）", mark,
                           or_s(&[r.get("op"), r.get("operation")], "?"),
                           status, accepted));
    }
    text_out(lines.join("\n"))
}
fn list_regions(inp: &Value) -> Value {
    json!({"ok": true,
           "compartment": get(inp, "compartment").cloned()
               .unwrap_or(Value::Null),
           "regions": list_result(inp)})
}
fn fmt_regions(inp: &Value) -> Value {
    let regions = lst(get(inp, "regions"));
    if regions.is_empty() {
        return text_out("没有查到已订阅区域。".into());
    }
    let mut lines = vec!["🌍 已订阅区域：".to_string(), String::new()];
    for r in &regions {
        let r = d(Some(r));
        let name = or_s(&[r.get("name"), r.get("key")], "?");
        let home = if truthy(r.get("home")) || truthy(r.get("is_home")) {
            "（Home 区域）"
        } else { "" };
        lines.push(format!("• {}{}：{}", name, home,
                           or_s(&[r.get("status")], "?")));
    }
    text_out(lines.join("\n"))
}
fn profile_regions(inp: &Value) -> Value {
    let cache = d(get(inp, "cache"));
    let at = get(inp, "cache_at");
    let now = get(inp, "now");
    if !cache.is_empty() && is_num(at) && is_num(now) &&
       num(now, 0.0) - num(at, 0.0) < 3600.0 {
        let mut regions = Map::new();
        for (k, v) in &cache {
            regions.insert(k.clone(), Value::Array(lst(Some(v))));
        }
        return json!({"ok": true, "regions": regions, "cached": true,
                      "cache_at": at.cloned().unwrap_or(Value::Null)});
    }
    let results = d(get(inp, "results"));
    let mut regions = Map::new();
    for p in lst(get(inp, "profiles")) {
        let name = if p.is_object() {
            s(d(Some(&p)).get("profile"))
        } else { s(Some(&p)) };
        if let Some(Value::Array(a)) = results.get(&name) {
            regions.insert(name, Value::Array(a.clone()));
        }
    }
    json!({"ok": true, "regions": regions, "cached": false,
           "cache_at": now.cloned().unwrap_or(Value::Null)})
}
fn region_counts(inp: &Value) -> Value {
    match get(inp, "regions") {
        Some(Value::Object(o)) => {
            let mut counts = Map::new();
            for (k, v) in o {
                counts.insert(k.clone(), json!(lst(Some(v)).len()));
            }
            json!({"ok": true, "counts": counts})
        }
        other => json!({"ok": true,
                        "counts": {"total": lst(other).len()}}),
    }
}
fn cached_display(inp: &Value) -> Value {
    let profile = get(inp, "profile");
    let cache = d(get(inp, "cache"));
    let regs = if profile.is_some() && !profile.unwrap().is_null() {
        cache.get(&s(profile))
    } else { None };
    if let Some(regs) = regs {
        let count = lst(Some(regs)).len();
        return json!({"ok": true, "count": count,
                      "display": format!("{}（{} 个区域）",
                                         s(profile), count)});
    }
    json!({"ok": true, "count": Value::Null,
           "display": or_val(&[get(inp, "display"), profile],
                             Value::Null)})
}
fn list_mfa_devices(inp: &Value) -> Value {
    let protected: Vec<String> = lst(get(inp, "protected")).iter()
        .map(|x| s(Some(x))).collect();
    let results = d(get(inp, "results"));
    let mut entries = vec![];
    for u in lst(get(inp, "users")) {
        let u = d(Some(&u));
        let uid = u.get("id").cloned().unwrap_or(Value::Null);
        if protected.contains(&s(Some(&uid))) { continue; }
        for dev in lst(results.get(&s(Some(&uid)))) {
            entries.push(json!({"user_id": uid,
                                "name": or_s(&[u.get("name")], "?"),
                                "device": dev}));
        }
    }
    json!({"ok": true,
           "compartment": get(inp, "compartment").cloned()
               .unwrap_or(Value::Null),
           "devices": entries})
}
fn fmt_mfa(inp: &Value) -> Value {
    let devices = lst(get(inp, "devices"));
    if devices.is_empty() {
        return text_out("没有任何 MFA TOTP 设备。".into());
    }
    let mut lines = vec![format!("🔐 MFA TOTP 设备（{} 个）：",
                                 devices.len()), String::new()];
    for e in &devices {
        let e = d(Some(e));
        let dev = if e.get("device").map(|v| v.is_object()).unwrap_or(false) {
            d(e.get("device"))
        } else { e.clone() };
        let user = or_s(&[e.get("name"), dev.get("user")], "?");
        let state = or_s(&[dev.get("state"), e.get("state")], "?");
        let created: String = s(Some(&or_val(
            &[dev.get("created"), e.get("created")], Value::Null)))
            .chars().take(10).collect();
        lines.push(format!("• {}：{}（{}）", user, state, created));
    }
    text_out(lines.join("\n"))
}

fn fmt_ip(inp: &Value) -> Value {
    let mut lines = vec!["🌐 IP 管理：".to_string(), String::new(),
                         "保留 IP：".into(), String::new()];
    let reserved = lst(get(inp, "reserved"));
    if reserved.is_empty() { lines.push("• 无保留 IP".into()); }
    for r in &reserved {
        let r = d(Some(r));
        let bound = if truthy(r.get("assigned")) || truthy(r.get("bound")) {
            "已绑定"
        } else { "未绑定" };
        lines.push(format!("• {}（{}，{}）",
                           or_s(&[r.get("addr"), r.get("ip")], "?"),
                           or_s(&[r.get("state")], "?"), bound));
    }
    lines.push(String::new());
    lines.push("实例公网 IP：".into());
    lines.push(String::new());
    let instances = lst(get(inp, "instances"));
    if instances.is_empty() { lines.push("• 无实例".into()); }
    for i in &instances {
        let i = d(Some(i));
        lines.push(format!("• {}：{}", or_s(&[i.get("name")], "?"),
                           or_s(&[i.get("addr"), i.get("ip")],
                                "无公网 IP")));
    }
    lines.push(String::new());
    lines.push("换 IP：请在实例列表里选一台实例，点“换 IP”。".into());
    text_out(lines.join("\n"))
}
fn volume_title(state: &str) -> String {
    match state {
        "AVAILABLE" => "可用".into(),
        "TERMINATING" => "终止中".into(),
        "TERMINATED" => "已终止".into(),
        other => other.into(),
    }
}
fn ordered_volumes(inp: &Value) -> Vec<(String, Vec<Value>)> {
    match get(inp, "ordered") {
        Some(Value::Array(a)) if !a.is_empty() &&
            a.iter().all(|x| matches!(x, Value::Array(p) if p.len() == 2)) => {
            return a.iter().map(|x| {
                let p = lst(Some(x));
                (s(p.first()), lst(p.get(1)))
            }).collect();
        }
        Some(Value::Object(o)) if !o.is_empty() => {
            return o.iter().map(|(k, v)| (k.clone(), lst(Some(v))))
                .collect();
        }
        _ => {}
    }
    let mut groups: Vec<(String, Vec<Value>)> = vec![];
    for v in lst(get(inp, "volumes")) {
        let vm = d(Some(&v));
        let state = or_s(&[vm.get("state")], "?");
        match groups.iter_mut().find(|g| g.0 == state) {
            Some(g) => g.1.push(v),
            None => groups.push((state, vec![v])),
        }
    }
    let order = ["AVAILABLE", "TERMINATING", "TERMINATED"];
    let mut out: Vec<(String, Vec<Value>)> = vec![];
    for k in order {
        if let Some(p) = groups.iter().position(|g| g.0 == k) {
            out.push(groups.remove(p));
        }
    }
    out.extend(groups);
    out
}
fn fmt_volumes(inp: &Value) -> Value {
    let volumes = lst(get(inp, "volumes"));
    let ordered = ordered_volumes(inp);
    if volumes.is_empty() && ordered.iter().all(|(_, v)| v.is_empty()) {
        return text_out("💾 启动盘：\n\n• 无启动盘".into());
    }
    let counts = d(get(inp, "counts"));
    let total = get(inp, "total");
    let mut lines = vec!["💾 启动盘：".to_string(), String::new()];
    for (state, vols) in &ordered {
        if vols.is_empty() { continue; }
        let count = counts.get(state).cloned()
            .unwrap_or(json!(vols.len()));
        let suffix = if state == "AVAILABLE" &&
            total.map(|v| !v.is_null()).unwrap_or(false) {
            format!("，共 {}GB", s(total))
        } else { String::new() };
        lines.push(format!("{}（{} 块{}）：", volume_title(state),
                           s(Some(&count)), suffix));
        for v in vols {
            let v = d(Some(v));
            let size = or_val(&[v.get("size"), v.get("size_gb")],
                              json!("?"));
            lines.push(format!("• {} · {}GB · {}",
                               or_s(&[v.get("name")], "?"),
                               s(Some(&size)),
                               or_s(&[v.get("state")], "?")));
        }
        lines.push(String::new());
    }
    let orphans = lst(get(inp, "orphans"));
    if !orphans.is_empty() {
        let gb: f64 = orphans.iter()
            .map(|o| num(d(Some(o)).get("size"), 0.0)).sum();
        let gb_s = if gb == gb.trunc() {
            format!("{}", gb as i64)
        } else { s(Some(&json!(gb))) };
        lines.push(format!("⚠️ 孤儿盘 {} 块（共 {}GB），可清理释放额度。",
                           orphans.len(), gb_s));
        lines.push(String::new());
    }
    lines.push("点下面按钮查看详情、扩容或删除。".into());
    text_out(lines.join("\n"))
}
fn fmt_volume(inp: &Value) -> Value {
    let empty = match get(inp, "volume") {
        Some(Value::Object(o)) => o.is_empty(),
        _ => true,
    };
    if empty {
        return text_out("启动盘详情：无法解析返回结果。".into());
    }
    let v = d(get(inp, "volume"));
    let created: String = s(v.get("created")).chars().take(19)
        .collect::<String>().replace('T', " ");
    let size = or_val(&[v.get("size"), v.get("size_gb")], json!("?"));
    text_out(vec!["💾 启动盘详情：".to_string(), String::new(),
        format!("名称：{}", or_s(&[v.get("name")], "?")),
        format!("大小：{}GB", s(Some(&size))),
        format!("状态：{}", or_s(&[v.get("state")], "?")),
        format!("可用域：{}", or_s(&[v.get("ad")], "?")),
        format!("创建时间：{}", created)].join("\n"))
}
fn backup_time(inp: &Value) -> Value {
    let v = s(get(inp, "value"));
    let text = if v.is_empty() {
        "未知时间".to_string()
    } else {
        v.chars().take(16).collect::<String>().replace('T', " ")
    };
    text_out(text)
}
fn fmt_backups(inp: &Value) -> Value {
    let backups = lst(get(inp, "backups"));
    let count = if is_num(get(inp, "count")) {
        num(get(inp, "count"), 0.0) as i64
    } else { backups.len() as i64 };
    let limit = if is_num(get(inp, "limit")) {
        num(get(inp, "limit"), 5.0) as i64
    } else { 5 };
    let title = if truthy(get(inp, "paid")) {
        format!("💾 启动盘备份（付费不限，共 {} 个）：", count)
    } else {
        let full = if truthy(get(inp, "full")) { "，已满" } else { "" };
        format!("💾 启动盘备份（免费 {}/{} 个{}）：", count, limit, full)
    };
    let mut lines = vec![title, String::new()];
    if backups.is_empty() { lines.push("• 暂无备份".into()); }
    for b in &backups {
        let b = d(Some(b));
        let t = backup_time(&json!({"value": b.get("time").cloned()
                                    .unwrap_or(Value::Null)}));
        lines.push(format!("• {}：{}GB · {} · {}",
                           or_s(&[b.get("name")], "?"),
                           s(Some(&or_val(&[b.get("size")], json!("?")))),
                           or_s(&[b.get("state")], "?"),
                           t["text"].as_str().unwrap_or("")));
    }
    lines.push(String::new());
    lines.push("点下面按钮恢复（开一台新实例，原机不动）或删除。".into());
    text_out(lines.join("\n"))
}

fn read_load(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "load": [Value::Null, Value::Null,
                                           Value::Null],
                      "mem_total_mb": Value::Null,
                      "mem_avail_mb": Value::Null});
    }
    let parts: Vec<String> = s(get(inp, "load_text"))
        .split_whitespace().map(|x| x.to_string()).collect();
    let load: Vec<Value> = (0..3).map(|i| match parts.get(i) {
        Some(p) => json!(p),
        None => Value::Null,
    }).collect();
    let mut total = Value::Null;
    let mut avail = Value::Null;
    for line in s(get(inp, "meminfo")).lines() {
        let Some((key, rest)) = line.split_once(':') else { continue };
        let Some(first) = rest.trim().split_whitespace().next()
            else { continue };
        let Ok(kb) = first.parse::<f64>() else { continue };
        let mb = (kb as i64) / 1024;
        match key.trim() {
            "MemTotal" => total = json!(mb),
            "MemAvailable" => avail = json!(mb),
            _ => {}
        }
    }
    json!({"ok": true, "load": load, "mem_total_mb": total,
           "mem_avail_mb": avail})
}
fn fmt_load(inp: &Value) -> Value {
    let data = if get(inp, "data").map(|v| v.is_object())
        .unwrap_or(false) {
        d(get(inp, "data"))
    } else {
        match inp { Value::Object(o) => o.clone(), _ => Map::new() }
    };
    let load: Vec<String> = lst(data.get("load")).iter()
        .filter(|x| !x.is_null()).map(|x| s(Some(x))).collect();
    let load_s = if load.is_empty() { "?".into() }
                 else { load.join("、") };
    let total = data.get("mem_total_mb");
    let avail = data.get("mem_avail_mb");
    let mem = if is_num(total) && is_num(avail) {
        format!("{}/{} MB", num(total, 0.0) as i64 - num(avail, 0.0) as i64,
                num(total, 0.0) as i64)
    } else { "?".into() };
    text_out(format!("📊 系统负载：{}\n内存已用：{}", load_s, mem))
}
fn read_log_tail(inp: &Value) -> Value {
    let path = or_val(&[get(inp, "path")], json!("mbot.log"));
    let lines_n = if is_num(get(inp, "lines")) {
        num(get(inp, "lines"), 30.0) as i64
    } else { 30 };
    if stage(inp).as_deref() == Some("os") {
        return json!({"ok": true, "path": path, "text": Value::Null});
    }
    let text = s(get(inp, "text"));
    let lines: Vec<&str> = text.lines().collect();
    let tail: Vec<&str> = if lines_n > 0 {
        let start = lines.len().saturating_sub(lines_n as usize);
        lines[start..].to_vec()
    } else { vec![] };
    json!({"ok": true, "path": path, "text": tail.join("\n")})
}

fn btn(text: String, data: String) -> Value {
    json!({"text": text, "callback_data": data})
}
fn resize_keyboard(inp: &Value) -> Value {
    let idx = s(get(inp, "idx"));
    let mut rows: Vec<Value> = [(1, 6), (2, 12), (4, 24)].iter()
        .map(|(o, m)| json!([btn(format!("{} 核 / {}GB", o, m),
                                 format!("r:{}:{}:{}", o, m, idx))]))
        .collect();
    rows.push(json!([btn("取消".into(), "x".into())]));
    json!({"ok": true, "rows": rows})
}
fn volume_keyboard(inp: &Value) -> Value {
    let orphan_ids: Vec<String> = lst(get(inp, "orphans")).iter()
        .map(|o| s(d(Some(o)).get("id"))).collect();
    let counts = d(get(inp, "counts"));
    let flat = lst(get(inp, "volumes"));
    let mut rows = vec![];
    let mut idx = 0usize;
    for (state, vols) in ordered_volumes(inp) {
        if vols.is_empty() { continue; }
        let count = counts.get(&state).cloned()
            .unwrap_or(json!(vols.len()));
        rows.push(json!([btn(format!("{}（{}）", volume_title(&state),
                                     s(Some(&count))),
                             "v:noop".into())]));
        for v in &vols {
            let pos = flat.iter().position(|x| x == v).unwrap_or(idx);
            let vm = d(Some(v));
            let mark = if orphan_ids.contains(&s(vm.get("id"))) {
                "🗑️ "
            } else { "" };
            let name = or_val(&[vm.get("name")],
                              json!(tail4(&s(vm.get("id")))));
            rows.push(json!([btn(
                format!("{}{} {}GB", mark, s(Some(&name)),
                        s(Some(&or_val(&[vm.get("size")], json!("?"))))),
                format!("v:detail:{}", pos))]));
            idx += 1;
        }
    }
    rows.push(json!([btn("备份".into(), "bb:list".into()),
                     btn("Oracle".into(), "o:menu".into())]));
    json!({"ok": true, "rows": rows})
}
fn volume_actions_keyboard(inp: &Value) -> Value {
    let idx = s(get(inp, "idx"));
    let state = s(get(inp, "state")).to_uppercase();
    if state == "TERMINATED" || state == "TERMINATING" {
        return json!({"ok": true,
                      "rows": [[btn("返回".into(), "o:volumes".into())]]});
    }
    json!({"ok": true, "rows": [
        [btn("扩容".into(), format!("v:resize:{}", idx)),
         btn("备份".into(), format!("v:backup:{}", idx))],
        [btn("删除".into(), format!("v:delete:{}", idx))],
        [btn("返回".into(), "o:volumes".into())]]})
}
fn backup_keyboard(inp: &Value) -> Value {
    let mut rows = vec![];
    for (i, b) in lst(get(inp, "backups")).iter().enumerate() {
        let b = d(Some(b));
        let name = or_val(&[b.get("name")],
                          json!(tail4(&s(b.get("id")))));
        let mut row = vec![];
        if s(b.get("state")).to_uppercase() == "AVAILABLE" {
            row.push(btn(format!("恢复 {}", s(Some(&name))),
                         format!("bb:restore:{}", i)));
        }
        row.push(btn(format!("删除 {}", s(Some(&name))),
                     format!("bb:delete:{}", i)));
        rows.push(Value::Array(row));
    }
    rows.push(json!([btn("多选删除".into(), "bb:ms".into()),
                     btn("缩容".into(), "bb:shrink".into())]));
    rows.push(json!([btn(
        if truthy(get(inp, "paid")) { "设为免费" } else { "设为付费" }
            .into(), "bb:paid".into())]));
    rows.push(json!([btn("返回".into(), "o:volumes".into())]));
    json!({"ok": true, "rows": rows})
}
fn backup_multi_keyboard(inp: &Value) -> Value {
    let prefix = or_s(&[get(inp, "prefix")], "bb");
    let selected: Vec<i64> = lst(get(inp, "selected")).iter()
        .filter(|x| is_num(Some(x)))
        .map(|x| num(Some(x), 0.0) as i64).collect();
    let mut rows = vec![];
    for (i, b) in lst(get(inp, "backups")).iter().enumerate() {
        let b = d(Some(b));
        let mark = if selected.contains(&(i as i64)) { "☑️" } else { "☐" };
        let name = or_val(&[b.get("name")],
                          json!(tail4(&s(b.get("id")))));
        rows.push(json!([btn(format!("{} {}", mark, s(Some(&name))),
                             format!("{}:mst:{}", prefix, i))]));
    }
    if !selected.is_empty() {
        rows.push(json!([btn("删除所选".into(),
                             format!("{}:msdel", prefix))]));
    }
    rows.push(json!([btn("退出多选".into(),
                         format!("{}:mscancel", prefix))]));
    json!({"ok": true, "rows": rows})
}
fn volume_resize_keyboard(inp: &Value) -> Value {
    let idx = s(get(inp, "idx"));
    let mut rows: Vec<Value> = [100, 200].iter()
        .map(|size| json!([btn(format!("扩到 {}GB", size),
                               format!("v:volsize:{}:{}", idx, size))]))
        .collect();
    rows.push(json!([btn("取消".into(), "x".into())]));
    json!({"ok": true, "rows": rows})
}
fn fmt_boot_preset(inp: &Value) -> Value {
    let p = d(get(inp, "preset"));
    let spec = or_s(&[get(inp, "spec_text"), p.get("spec")], "?");
    let mut lines = vec!["🚀 开机配置：".to_string(), String::new(),
        format!("规格：{}", spec),
        format!("实例名：{}", or_s(&[p.get("display")], "?"))];
    let models = lst(get(inp, "models"));
    if s(p.get("shape")) == "E2" || spec.contains("E2") {
        if !models.is_empty() {
            lines.push("目标 CPU：只留 ".to_string() +
                &models.iter().map(|m| s(Some(m)))
                    .collect::<Vec<_>>().join("/") + "，其余释放");
        } else {
            lines.push("目标 CPU：任意".into());
        }
    } else {
        lines.push("目标 CPU：任意".into());
    }
    let ok = truthy(get(inp, "ok"));
    let reason = s(get(inp, "reason"));
    lines.push(String::new());
    lines.push(format!("配额预检：{} {}", if ok { "✅" } else { "❌" },
                       reason).trim_end().to_string());
    text_out(lines.join("\n"))
}
fn handlers_extra_constants(_inp: &Value) -> Value {
    json!({"ok": true,
        "presets": {
            "e2": {"shape": "VM.Standard.E2.1.Micro", "ocpus": 1,
                   "memory_gb": 1, "display": "AMD_YYYY-MM-DD"},
            "a1small": {"shape": "VM.Standard.A1.Flex", "ocpus": 1,
                        "memory_gb": 6, "display": "ARM_YYYY-MM-DD"},
            "a1full": {"shape": "VM.Standard.A1.Flex", "ocpus": 4,
                       "memory_gb": 24, "display": "ARM_YYYY-MM-DD"}},
        "log_lines": 30, "log_chars": 3500, "workflow_limit": 10,
        "resize_presets": [[1, 6], [2, 12], [4, 24]],
        "volume_targets": [100, 200],
        "reserved_name": "bot-reserved-ip",
        "batch_actions": {"start": "开机", "stop": "关机",
                          "restart": "重启", "terminate": "删除"},
        "severity": {"error": "❌", "warning": "⚠️", "info": "💡",
                     "ok": "✅"},
        "panel_port": 9527,
        "prompts": {"boot_name": "请输入实例名",
                    "boot_shape": "请选择规格",
                    "boot_confirm": "确认开机？"}})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "panel_region" => panel_region(inp),
        "panel_cli" => panel_cli(inp),
        "unwrap_result" => unwrap_result(inp),
        "tg_reply" => tg_reply(inp),
        "tg_edit_progress" => tg_edit_progress(inp),
        "tg_delete_msg" => tg_delete_msg(inp),
        "tg_delete_prompts" => tg_delete_prompts(inp),
        "tg_track_switch" => tg_track_switch(inp),
        "tg_delete_switch" => tg_delete_switch(inp),
        "tg_duplicate_switch" => tg_duplicate_switch(inp),
        "tg_switch_label" => tg_switch_label(inp),
        "tg_show_menu" => tg_show_menu(inp),
        "tg_reply_prompt" => tg_reply_prompt(inp),
        "tg_callback_data" => tg_callback_data(inp),
        "load_presets" => load_presets(inp),
        "save_preset" => save_preset(inp),
        "update_preset" => update_preset(inp),
        "delete_preset" => delete_preset(inp),
        "fmt_usage_monthly" => fmt_usage_monthly(inp),
        "fmt_usage_totals" => fmt_usage_totals(inp),
        "fmt_monthly_costs" => fmt_monthly_costs(inp),
        "get_tenancy" => get_tenancy(inp),
        "fmt_tenancy" => fmt_tenancy(inp),
        "fmt_tenancies" => fmt_tenancies(inp),
        "list_iam_users" => list_iam_users(inp),
        "fmt_user_list" => fmt_user_list(inp),
        "user_button" => user_button(inp),
        "fmt_emails" => fmt_emails(inp),
        "list_work_requests" => list_work_requests(inp),
        "fmt_work_requests" => fmt_work_requests(inp),
        "list_regions" => list_regions(inp),
        "fmt_regions" => fmt_regions(inp),
        "profile_regions" => profile_regions(inp),
        "region_counts" => region_counts(inp),
        "cached_display" => cached_display(inp),
        "list_mfa_devices" => list_mfa_devices(inp),
        "fmt_mfa" => fmt_mfa(inp),
        "fmt_ip" => fmt_ip(inp),
        "fmt_volumes" => fmt_volumes(inp),
        "fmt_volume" => fmt_volume(inp),
        "backup_time" => backup_time(inp),
        "fmt_backups" => fmt_backups(inp),
        "read_load" => read_load(inp),
        "fmt_load" => fmt_load(inp),
        "read_log_tail" => read_log_tail(inp),
        "resize_keyboard" => resize_keyboard(inp),
        "volume_keyboard" => volume_keyboard(inp),
        "volume_actions_keyboard" => volume_actions_keyboard(inp),
        "backup_keyboard" => backup_keyboard(inp),
        "backup_multi_keyboard" => backup_multi_keyboard(inp),
        "volume_resize_keyboard" => volume_resize_keyboard(inp),
        "fmt_boot_preset" => fmt_boot_preset(inp),
        "handlers_extra_constants" => handlers_extra_constants(inp),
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
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let inp = req.get("input").cloned().unwrap_or(json!({}));
    if !matches!(inp, Value::Object(_)) {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn panel_region_parse() {
        let out = panel_region(&json!(
            {"id": "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaafake"}));
        assert_eq!(out["region"], json!("ap-singapore-1"));
        let bad = panel_region(&json!(
            {"id": "ocid1.securitylist.oc1..xxxxxxxx"}));
        assert_eq!(bad["region"], Value::Null);
    }
    #[test]
    fn preset_strips_password() {
        let out = save_preset(&json!(
            {"preset": {"name": "甲", "root_password": "fake"},
             "presets": [], "now": 1}));
        assert!(out["presets"][0].get("root_password").is_none());
        assert_eq!(out["presets"][0]["saved_at"], json!(1));
    }
    #[test]
    fn usage_monthly_groups() {
        let out = fmt_usage_monthly(&json!({"items": [
            {"time": "2026-12-01", "amount": 1.5, "currency": "SGD",
             "service": "Data Transfer", "quantity": 2.25}]}));
        assert!(out["text"].as_str().unwrap().contains("2026-12"));
    }
    #[test]
    fn backup_keyboard_states() {
        let out = backup_keyboard(&json!({"backups": [
            {"name": "甲", "state": "AVAILABLE"},
            {"name": "乙", "state": "CREATING"}], "paid": false}));
        assert_eq!(out["rows"][0].as_array().unwrap().len(), 2);
        assert_eq!(out["rows"][1].as_array().unwrap().len(), 1);
    }
}
