// Batch88 pure logic core: tgbot/handlers_extra middle2 (VERSION 3.52, zh).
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
fn dv(v: Option<&Value>) -> Value { Value::Object(d(v)) }
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn or_val(opts: &[Option<&Value>], default: Value) -> Value {
    for o in opts { if truthy(*o) { return (*o).unwrap().clone(); } }
    default
}
fn num(v: Option<&Value>, default: f64) -> f64 {
    match v {
        Some(Value::Bool(b)) => if *b { 1.0 } else { 0.0 },
        Some(Value::Number(n)) => n.as_f64().unwrap_or(default),
        Some(Value::String(x)) => x.trim().parse::<f64>().unwrap_or(default),
        _ => default,
    }
}
fn parse_int(v: Option<&Value>, default: Option<i64>) -> Option<i64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1 } else { 0 }),
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else { n.as_f64().map(|f| f as i64) }
        }
        Some(Value::String(x)) => x.trim().parse::<i64>().ok().or(default),
        _ => default,
    }
}
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn err_text(inp: &Value, default: &str) -> String {
    s(Some(&or_val(&[get(inp, "error_text"), get(inp, "error")], json!(default))))
}
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn back_kb(data: &str) -> Value { json!([[btn("返回", data)]]) }
fn fmt_error(inp: &Value) -> String {
    let e = err_text(inp, "");
    format!("❌ {}", if e.is_empty() { "操作失败，请稍后再试。".to_string() } else { e })
}
fn profile_names(inp: &Value) -> Vec<String> {
    let mut out = vec![];
    for p in lst(get(inp, "profiles")) {
        if let Value::Object(_) = p {
            let n = or_val(&[get(&p, "name"), get(&p, "profile")], json!(""));
            if truthy(Some(&n)) { out.push(s(Some(&n))); }
        } else if truthy(Some(&p)) { out.push(s(Some(&p))); }
    }
    out
}
fn label_of(inp: &Value, profile: &str) -> String {
    let labels = d(get(inp, "labels"));
    s(Some(&or_val(&[labels.get(profile)], json!(profile))))
}
fn count_of(inp: &Value, profile: &str) -> i64 {
    match get(inp, "counts") {
        Some(Value::Object(o)) => parse_int(o.get(profile), Some(0)).unwrap_or(0),
        _ => 0,
    }
}
fn tail_idx(data: Option<&Value>) -> i64 {
    let text = s(data);
    let parts: Vec<&str> = text.split(':').collect();
    match parts.last() {
        Some(p) => parse_int(Some(&json!(p.to_string())), Some(-1)).unwrap_or(-1),
        None => -1,
    }
}
fn at(items: Option<&Value>, idx: i64) -> Option<Value> {
    let items = lst(items);
    if idx >= 0 && (idx as usize) < items.len() {
        Some(items[idx as usize].clone())
    } else { None }
}
fn name_of(item: &Value, default: &str) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("name"), m.get("display_name"),
                      m.get("display-name")], json!(default))))
}
fn state_of(item: &Value, default: &str) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("state"), m.get("lifecycle_state"),
                      m.get("lifecycle-state")], json!(default))))
}
fn id_of(item: &Value) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("id"), m.get("ocid")], json!(""))))
}
fn size_of(item: &Value) -> Value {
    let m = d(Some(item));
    or_val(&[m.get("size"), m.get("size_in_gbs"), m.get("size-in-gbs"),
              m.get("sizeInGBs")], json!(0))
}

fn subscription_handler(inp: &Value) -> Value {
    let names = profile_names(inp);
    if names.is_empty() {
        return json!({"ok": true, "action": "subscription",
            "text": "没有配置任何账号。", "keyboard": back_kb("o:menu"),
            "calls": ["reply"]});
    }
    let results = d(get(inp, "results"));
    let mut sections = vec![];
    for p in &names {
        let label = label_of(inp, p);
        match results.get(p) {
            Some(Value::Object(data)) if !data.is_empty() => {
                let mut body = vec![
                    format!("名称：{}", s(Some(&or_val(&[data.get("name")], json!("?"))))),
                    format!("Home 区域：{}", s(Some(&or_val(
                        &[data.get("home_region"), data.get("home-region")],
                        json!("?")))))];
                if truthy(data.get("description")) {
                    body.push(format!("描述：{}", s(data.get("description"))));
                }
                sections.push(format!("{}\n{}", label, body.join("\n")));
            }
            _ => sections.push(format!("{}\n查询失败。", label)),
        }
    }
    json!({"ok": true, "action": "subscription",
        "text": format!("📄 订阅信息（{} 个账号）：\n\n{}",
                        names.len(), sections.join("\n\n")),
        "keyboard": back_kb("o:menu"), "calls": ["reply"]})
}

fn health_handler(inp: &Value) -> Value {
    let names = profile_names(inp);
    let results = d(get(inp, "results"));
    let errors = d(get(inp, "errors"));
    let mut lines = vec!["🩺 健康检查：".to_string(), String::new()];
    if names.is_empty() { lines.push("没有配置任何账号。".into()); }
    for p in &names {
        let label = label_of(inp, p);
        let data = d(results.get(p));
        let err = or_val(&[errors.get(p), data.get("error")], Value::Null);
        if truthy(Some(&err)) {
            lines.push(format!("• {}：❌ {}", label, s(Some(&err))));
            continue;
        }
        let insts = lst(data.get("instances"));
        let (total, running) = if !insts.is_empty() {
            (insts.len() as i64,
             insts.iter().filter(|i| state_of(i, "").to_uppercase() == "RUNNING").count() as i64)
        } else {
            (parse_int(data.get("total"), Some(count_of(inp, p))).unwrap_or(0),
             parse_int(data.get("running"), Some(0)).unwrap_or(0))
        };
        lines.push(format!("• {}：共 {} 台，运行中 {} 台", label, total, running));
    }
    json!({"ok": true, "action": "health", "text": lines.join("\n"),
        "keyboard": back_kb("o:menu"), "calls": ["reply"]})
}

const FILTERS: [&str; 5] = ["running", "all", "done", "failed", "cancelled"];
fn normalize_filter(v: Option<&Value>) -> String {
    let v = s(v).trim().to_lowercase();
    if FILTERS.contains(&v.as_str()) { v } else { "running".into() }
}
fn task_filter(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() >= 3 && !parts[2].is_empty() {
        return json!({"ok": true,
            "filter": normalize_filter(Some(&json!(parts[2])))});
    }
    let f = or_val(&[get(inp, "filter")], json!("running"));
    json!({"ok": true, "filter": normalize_filter(Some(&f))})
}
fn task_matches(task: &Value, flt: &str) -> bool {
    let st = s(d(Some(task)).get("status")).to_lowercase();
    match flt {
        "all" => true,
        "running" => st == "pending" || st == "running",
        "done" => ["done", "completed", "success"].contains(&st.as_str()),
        "failed" => st == "failed" || st == "error",
        _ => st == "cancelled" || st == "canceled",
    }
}
fn handle_tasks(inp: &Value) -> Value {
    let flt = task_filter(inp)["filter"].as_str().unwrap_or("running").to_string();
    let tasks_v = or_val(&[get(inp, "all"), get(inp, "tasks")], json!([]));
    let tasks = lst(Some(&tasks_v));
    let shown: Vec<Value> = tasks.iter().filter(|t| task_matches(t, &flt)).cloned().collect();
    let mut lines = vec![format!("📋 任务（{}）：", flt), String::new()];
    if shown.is_empty() { lines.push("暂无任务。".into()); }
    for t in &shown {
        let m = d(Some(t));
        let label = or_val(&[m.get("label"), m.get("detail"), m.get("id")], json!("?"));
        lines.push(format!("• {}：{}", s(Some(&label)),
            s(Some(&or_val(&[m.get("status")], json!("?"))))));
    }
    let mut rows = vec![FILTERS.iter().map(|f| btn(f, &format!("t:filter:{}", f))).collect::<Vec<_>>()];
    for t in &shown {
        let m = d(Some(t));
        if task_matches(t, "running") && truthy(m.get("id")) {
            let label = or_val(&[m.get("label"), m.get("id")], json!(""));
            rows.push(vec![btn(&format!("取消 {}", s(Some(&label))),
                               &format!("t:cancel:{}", s(m.get("id"))))]);
        }
    }
    rows.push(vec![btn("返回", "o:menu")]);
    json!({"ok": true, "action": "tasks", "filter": flt,
        "text": lines.join("\n"), "keyboard": rows, "tasks": shown,
        "calls": ["reply"]})
}
fn task_filter_callback(inp: &Value) -> Value {
    let mut out = handle_tasks(inp);
    out["calls"] = json!(["answer", "reply"]);
    out
}
fn task_cancel_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let tid = data.split(':').last().unwrap_or("").to_string();
    let task = d(get(inp, "task"));
    let kind = s(Some(&or_val(&[task.get("kind")], json!(""))));
    let label = s(Some(&or_val(&[task.get("label")], json!(tid.clone()))));
    if truthy(get(inp, "cancelled")) {
        if kind == "change-ip" && truthy(get(inp, "progress")) {
            return json!({"ok": true, "action": "silent", "id": tid,
                "label": label, "text": "", "calls": ["answer"]});
        }
        return json!({"ok": true, "action": "cancelled", "id": tid,
            "label": label, "text": "任务已取消。",
            "calls": ["answer", "edit"]});
    }
    if kind == "change-ip" {
        return json!({"ok": true, "action": "not_running", "id": tid,
            "label": label, "text": "该换 IP 任务未在运行。",
            "calls": ["answer"]});
    }
    json!({"ok": true, "action": "cancel_failed", "id": tid,
        "label": label, "text": "取消任务失败。", "calls": ["answer"]})
}
fn profiles_keyboard(inp: &Value, current: &str) -> Value {
    let mut rows = vec![];
    for p in profile_names(inp) {
        let mark = if p == current { "✅ " } else { "" };
        rows.push(vec![btn(&format!("{}{}（{} 区）", mark,
            label_of(inp, &p), count_of(inp, &p)),
            &format!("p:switch:{}", p))]);
    }
    rows.push(vec![btn("返回", "o:menu")]);
    json!(rows)
}
fn handle_profiles(inp: &Value) -> Value {
    let mut logs = vec![];
    if truthy(get(inp, "reload_error")) {
        logs.push(format!("warning: {}", s(get(inp, "reload_error"))));
    }
    let current = s(Some(&or_val(&[get(inp, "current"),
        get(inp, "current_profile")], json!("DEFAULT"))));
    let region = s(Some(&or_val(&[get(inp, "current_region"),
        get(inp, "region")], json!(""))));
    let home = s(Some(&or_val(&[get(inp, "home"),
        get(inp, "home_region")], json!(""))));
    let mut text = format!("👤 当前账号：{}", label_of(inp, &current));
    if !region.is_empty() && !home.is_empty() && region != home {
        text += &format!("（区域 {}）", region);
    } else if !region.is_empty() {
        text += &format!("（{}）", region);
    }
    text += "\n请选择要切换的账号：";
    let mut calls = vec![];
    if truthy(get(inp, "chat")) { calls.push("delete_switch"); }
    if truthy(get(inp, "query")) {
        calls.push("answer");
        calls.push(if truthy(get(inp, "edit_error")) { "reply" } else { "edit" });
    } else { calls.push("reply"); }
    calls.push("track");
    json!({"ok": true, "action": "profiles", "current": current,
        "text": text, "keyboard": profiles_keyboard(inp, &current),
        "calls": calls, "logs": logs})
}
fn region_list(inp: &Value) -> Vec<(String, String)> {
    let mut out = vec![];
    for r in lst(get(inp, "regions")) {
        let (code, name) = if let Value::Object(_) = r {
            let m = d(Some(&r));
            let code = s(Some(&or_val(&[m.get("code"), m.get("region"),
                m.get("name")], json!(""))));
            let name = s(Some(&or_val(&[m.get("name")], json!(code.clone()))));
            (code, name)
        } else { (s(Some(&r)), s(Some(&r))) };
        if !code.is_empty() { out.push((code, name)); }
    }
    out
}
fn switched_result(inp: &Value, profile: &str, region: &str, home: &str) -> Value {
    let label = label_of(inp, profile);
    let text = if !home.is_empty() && region == home {
        format!("✅ 已切换到 {}（Home 区域 {}）", label, region)
    } else if !region.is_empty() {
        format!("✅ 已切换到 {}（区域 {}）", label, region)
    } else { format!("✅ 已切换到 {}", label) };
    json!({"ok": true, "action": "switched", "profile": profile,
        "region": if region.is_empty() { Value::Null } else { json!(region) },
        "text": text, "keyboard": profiles_keyboard(inp, profile),
        "calls": ["answer", "edit", "track"]})
}
fn profile_callback(inp: &Value) -> Value {
    if truthy(get(inp, "duplicate")) {
        return json!({"ok": true, "action": "duplicate", "text": "",
            "calls": ["answer"]});
    }
    let data = s(get(inp, "data"));
    let name = if data.contains(':') {
        data.split(':').last().unwrap_or("").trim().to_string()
    } else { data.trim().to_string() };
    if stage(inp).as_deref() == Some("value") || truthy(get(inp, "config_error")) {
        let e = err_text(inp, "");
        return json!({"ok": true, "action": "switch_failed",
            "profile": name,
            "text": format!("❌ 切换失败：{}",
                if e.is_empty() { "配置错误".to_string() } else { e }),
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    let regions = region_list(inp);
    if regions.len() > 1 {
        let cp = s(Some(&or_val(&[get(inp, "current_profile"),
            get(inp, "current")], json!(""))));
        let cr = s(Some(&or_val(&[get(inp, "current_region")], json!(""))));
        let mut rows = vec![];
        for (code, rname) in &regions {
            let mark = if name == cp && *code == cr { "✅ " } else { "" };
            rows.push(vec![btn(&format!("{}{}", mark, rname),
                &format!("p:region:{}:{}", name, code))]);
        }
        rows.push(vec![btn("返回", "o:profiles")]);
        return json!({"ok": true, "action": "choose_region",
            "profile": name,
            "text": format!("请选择 {} 的区域：", label_of(inp, &name)),
            "keyboard": rows,
            "calls": ["answer",
                if truthy(get(inp, "edit_error")) { "reply" } else { "edit" },
                "track"]});
    }
    if truthy(get(inp, "set_error")) {
        return json!({"ok": true, "action": "switch_failed",
            "profile": name,
            "text": format!("❌ 切换失败：{}", s(get(inp, "set_error"))),
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    let region = if !regions.is_empty() { regions[0].0.clone() }
        else { s(Some(&or_val(&[get(inp, "region")], json!("")))) };
    let home = s(Some(&or_val(&[get(inp, "home")], json!(""))));
    switched_result(inp, &name, &region, &home)
}
fn profile_region_callback(inp: &Value) -> Value {
    if truthy(get(inp, "duplicate")) {
        return json!({"ok": true, "action": "duplicate", "text": "",
            "calls": ["answer"]});
    }
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() != 3 {
        return json!({"ok": true, "action": "invalid_region",
            "text": "区域参数无效，请重新选择。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    let (profile, region) = (parts[1], parts[2]);
    let codes: Vec<String> = region_list(inp).into_iter().map(|r| r.0).collect();
    if !codes.is_empty() && !codes.iter().any(|c| c == region) {
        return json!({"ok": true, "action": "region_not_subscribed",
            "profile": profile, "region": region,
            "text": "该区域尚未订阅，请重新选择。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    if truthy(get(inp, "set_error")) {
        return json!({"ok": true, "action": "switch_failed",
            "profile": profile, "region": region,
            "text": format!("❌ 切换失败：{}", s(get(inp, "set_error"))),
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    let home = s(Some(&or_val(&[get(inp, "home"),
        get(inp, "home_region")], json!(""))));
    switched_result(inp, profile, region, &home)
}

fn ip_ranges_path(inp: &Value) -> Value {
    let root = s(get(inp, "root"));
    let root = root.trim_end_matches('/');
    let path = if root.is_empty() {
        "web/data/oci_ip_ranges.json".to_string()
    } else { format!("{}/web/data/oci_ip_ranges.json", root) };
    json!({"ok": true, "path": path})
}
fn oci_segments(inp: &Value) -> Value {
    let region = or_val(&[get(inp, "region")], Value::Null);
    match stage(inp).as_deref() {
        Some("value") => json!({"ok": true, "region": Value::Null,
            "segments": []}),
        Some("other") | Some("toggle") => json!({"ok": true,
            "region": region, "segments": []}),
        _ => {
            let mut segs: Vec<String> = lst(get(inp, "segments")).iter()
                .filter(|x| truthy(Some(x))).map(|x| s(Some(x))).collect();
            segs.sort();
            json!({"ok": true, "region": region, "segments": segs})
        }
    }
}
fn changeip_keyboard(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    let mut rows = vec![vec![btn("✅ 确认换 IP", &format!("cip:go:{}", idx))]];
    for (n, seg) in lst(get(inp, "segments")).iter().take(10).enumerate() {
        rows.push(vec![btn(&format!("🎯 {}", s(Some(seg))),
                           &format!("cip:{}", n))]);
    }
    rows.push(vec![btn("取消", "x")]);
    json!({"ok": true, "keyboard": rows})
}
fn valid_ip_prefix(inp: &Value) -> Value {
    let prefix = s(get(inp, "prefix")).trim().to_string();
    let mut valid = false;
    if !prefix.is_empty() && !prefix.contains(':') {
        if prefix.contains('/') {
            let (addr, bits) = prefix.split_once('/').unwrap();
            let parts: Vec<&str> = addr.split('.').collect();
            let b = parse_int(Some(&json!(bits)), Some(-1)).unwrap_or(-1);
            valid = parts.len() == 4 && (0..=32).contains(&b) && parts.iter()
                .all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit())
                    && p.parse::<i64>().map(|v| (0..=255).contains(&v)).unwrap_or(false));
        } else {
            let core = prefix.strip_suffix('.').unwrap_or(&prefix);
            let parts: Vec<&str> = core.split('.').collect();
            valid = (1..=4).contains(&parts.len()) && parts.iter()
                .all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit())
                    && p.parse::<i64>().map(|v| (0..=255).contains(&v)).unwrap_or(false));
        }
    }
    if valid && truthy(get(inp, "core_error")) { valid = false; }
    json!({"ok": true,
        "prefix": if prefix.is_empty() { Value::Null } else { json!(prefix) },
        "valid": valid})
}
fn changeip_prompt(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    let mut inst = get(inp, "inst").cloned();
    if !matches!(inst, Some(Value::Object(_))) {
        inst = at(get(inp, "instances"), idx);
    }
    let inst = match inst {
        Some(v @ Value::Object(_)) => v,
        _ => return json!({"ok": true, "action": "pick_first",
            "text": "请先选择一台实例。", "keyboard": back_kb("o:menu"),
            "pending": Value::Null, "store": Value::Null,
            "calls": ["reply"]}),
    };
    let m = d(Some(&inst));
    let mut ip = or_val(&[get(inp, "current_ip"), m.get("ip"),
        m.get("public_ip")], Value::Null);
    if stage(inp).is_some() { ip = Value::Null; }
    let segments: Vec<String> = lst(get(inp, "segments")).iter().take(10)
        .map(|x| s(Some(x))).collect();
    let region = s(Some(&or_val(&[get(inp, "region")], json!(""))));
    let mut text = format!("确认换 IP？\n实例：{}\n当前 IP：{}\n请输入目标网段前缀（如 203.0.113.），或点下面网段；直接确认则随机换。",
        name_of(&inst, "?"),
        if truthy(Some(&ip)) { s(Some(&ip)) } else { "无公网 IP".into() });
    if !segments.is_empty() {
        text += &format!("\n（{} 常见网段见下）",
            if region.is_empty() { "?".to_string() } else { region });
    }
    let kb = changeip_keyboard(&json!({"idx": idx, "segments": segments}));
    json!({"ok": true, "action": "prompt", "idx": idx, "text": text,
        "keyboard": kb["keyboard"],
        "pending": {"idx": idx, "input": "changeip_prefix"},
        "store": if segments.is_empty() { Value::Null } else { json!(segments) },
        "calls": ["reply"]})
}
fn changeip_segment(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let n = if parts.len() == 2 {
        parse_int(Some(&json!(parts[1])), Some(-1)).unwrap_or(-1)
    } else { -1 };
    let draft = d(get(inp, "draft"));
    let segs_v = or_val(&[get(inp, "segments"), draft.get("segments")],
                        json!([]));
    let seg = at(Some(&segs_v), n);
    let seg = match seg {
        Some(v) => v,
        None => return json!({"ok": true, "action": "segment_expired",
            "text": "网段已过期，请重新打开。",
            "keyboard": back_kb("o:menu"), "pending": Value::Null,
            "calls": ["answer", "reply"]}),
    };
    let idx_v = or_val(&[get(inp, "idx"), draft.get("idx")], Value::Null);
    let idx = parse_int(Some(&idx_v), Some(0)).unwrap_or(0);
    let ret_v = or_val(&[get(inp, "retries"), draft.get("retries")],
                       Value::Null);
    let retries = parse_int(Some(&ret_v), Some(10)).unwrap_or(10);
    json!({"ok": true, "action": "segment", "prefix": s(Some(&seg)),
        "text": format!("已选网段 {}，请输入重试次数（默认 10，最大 200），或直接确认。",
                        s(Some(&seg))),
        "keyboard": [[btn("✅ 确认换 IP", &format!("cip:go:{}", idx))],
                     [btn("取消", "x")]],
        "pending": {"idx": idx, "input": "changeip_retries",
                    "prefix": s(Some(&seg)), "retries": retries},
        "calls": ["answer", "reply"]})
}
fn fmt_ip_text(reserved: &[Value], instances: &[Value],
               ips: &Map<String, Value>) -> String {
    let mut lines = vec!["🌐 IP 管理：".to_string(), String::new(),
                         "保留 IP：".to_string()];
    if reserved.is_empty() { lines.push("• 无保留 IP".into()); }
    for r in reserved {
        let m = d(Some(r));
        let addr = s(Some(&or_val(&[m.get("address"), m.get("ip")], json!("?"))));
        let state = s(Some(&or_val(&[m.get("state"),
            m.get("lifecycle_state")], json!("?"))));
        let bound = truthy(Some(&or_val(&[m.get("bound"), m.get("assigned"),
            m.get("instance_id")], json!(false))));
        lines.push(format!("• {}（{}，{}）", addr, state,
            if bound { "已绑定" } else { "未绑定" }));
    }
    lines.push(String::new());
    lines.push("实例公网 IP：".into());
    let running: Vec<&Value> = instances.iter()
        .filter(|i| state_of(i, "").to_uppercase() == "RUNNING").collect();
    if running.is_empty() { lines.push("• 无实例".into()); }
    for i in running {
        let m = d(Some(i));
        let addr = or_val(&[m.get("ip"), m.get("public_ip"),
            ips.get(&id_of(i))], Value::Null);
        lines.push(format!("• {}：{}", name_of(i, "?"),
            if truthy(Some(&addr)) { s(Some(&addr)) }
            else { "无公网 IP".into() }));
    }
    lines.push(String::new());
    lines.push("换 IP：请在实例列表里选一台实例，点“换 IP”。".into());
    lines.join("\n")
}
fn handle_ip(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "store": [], "calls": ["reply"]});
    }
    let reserved = lst(get(inp, "reserved"));
    let instances = lst(get(inp, "instances"));
    let ips = d(get(inp, "ips"));
    let deletable: Vec<Value> = reserved.iter().filter(|r| {
        let m = d(Some(r));
        state_of(r, "").to_uppercase() == "AVAILABLE"
            && !truthy(Some(&or_val(&[m.get("bound"), m.get("assigned"),
                m.get("instance_id")], json!(false))))
    }).cloned().collect();
    let mut rows = vec![vec![btn("➕ 创建保留 IP", "ip_create")]];
    for (n, r) in deletable.iter().enumerate() {
        let m = d(Some(r));
        let addr = s(Some(&or_val(&[m.get("address"), m.get("ip")], json!("?"))));
        rows.push(vec![btn(&format!("🗑️ 删除 {}", addr),
                           &format!("ip_delete:{}", n))]);
    }
    rows.push(vec![btn("Oracle 菜单", "o:menu")]);
    json!({"ok": true, "action": "ip",
        "text": fmt_ip_text(&reserved, &instances, &ips),
        "keyboard": rows, "store": deletable, "calls": ["reply"]})
}
fn ip_create(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("ip:list"),
            "calls": ["reply"]});
    }
    let result = d(get(inp, "result"));
    let ip = s(Some(&or_val(&[result.get("ip"), result.get("address"),
        get(inp, "ip")], json!("?"))));
    json!({"ok": true, "action": "created", "ip": ip,
        "text": format!("✅ 已创建保留 IP：{}\n⚠️ 保留 IP 是计费资源，不用了请及时删除。", ip),
        "keyboard": back_kb("ip:list"),
        "calls": ["create_reserved_ip", "reply"]})
}
fn confirm_result(kind: &str, target: &str, text: String, back: &str) -> Value {
    json!({"ok": true, "action": "confirm", "kind": kind,
        "target": target, "text": text,
        "keyboard": [[btn("确认删除", &format!("confirm:{}:{}", kind, target))],
                     [btn("取消", back)]],
        "register": {"kind": kind, "target": target},
        "calls": ["reply"]})
}
fn ip_delete(inp: &Value) -> Value {
    let idx = tail_idx(get(inp, "data"));
    match at(get(inp, "entries"), idx) {
        None => json!({"ok": true, "action": "expired",
            "text": "目标已过期，请重新打开 IP 管理。",
            "keyboard": back_kb("ip:list"), "calls": ["answer", "reply"]}),
        Some(entry) => {
            let m = d(Some(&entry));
            let addr = s(Some(&or_val(&[m.get("address"), m.get("ip")],
                                      json!("?"))));
            let target = { let id = id_of(&entry);
                if id.is_empty() { addr.clone() } else { id } };
            confirm_result("delpubip", &target,
                format!("确认删除保留 IP {}？删除后不可恢复。", addr),
                "ip:list")
        }
    }
}
fn ipv6_entries(inp: &Value) -> (Vec<Value>, Vec<Value>, Vec<String>) {
    let results = d(get(inp, "results"));
    let errors = d(get(inp, "errors"));
    let mut targets = vec![];
    let mut entries = vec![];
    let mut lines = vec!["🌐 IPv6 管理：".to_string(), String::new()];
    let running: Vec<Value> = lst(get(inp, "instances")).into_iter()
        .filter(|i| state_of(i, "").to_uppercase() == "RUNNING").collect();
    if running.is_empty() { lines.push("没有运行中的实例。".into()); }
    for i in &running {
        let m = d(Some(i));
        let name = name_of(i, "?");
        if let Some(err) = errors.get(&id_of(i)) {
            if truthy(Some(err)) {
                lines.push(format!("• {}：❌ {}", name, s(Some(err))));
                continue;
            }
        }
        let data = d(results.get(&id_of(i)));
        let vnic_obj = d(data.get("vnic"));
        let vnic = or_val(&[m.get("vnic_id"), data.get("vnic_id"),
            vnic_obj.get("id")], Value::Null);
        if !truthy(Some(&vnic)) && m.get("has_vnic") == Some(&json!(false)) {
            lines.push(format!("• {}：无主 VNIC", name));
            continue;
        }
        targets.push(json!({"name": name, "vnic_id": vnic,
            "instance_id": id_of(i),
            "public_ip": or_val(&[m.get("ip"), m.get("public_ip")],
                                Value::Null)}));
        let addrs_v = or_val(&[m.get("ipv6s"), data.get("ipv6s")], json!([]));
        let addrs = lst(Some(&addrs_v));
        if addrs.is_empty() {
            lines.push(format!("• {}：无 IPv6", name));
        } else {
            let mut shown = vec![];
            for a in &addrs {
                let am = d(Some(a));
                let addr = s(Some(&or_val(&[am.get("address"), am.get("ip"),
                    if a.is_string() { Some(a) } else { None }],
                    json!("?"))));
                shown.push(addr.clone());
                entries.push(json!({
                    "id": s(Some(&or_val(&[am.get("id")], json!(addr.clone())))),
                    "address": addr, "name": name,
                    "vnic_id": targets.last().unwrap()["vnic_id"].clone()}));
            }
            lines.push(format!("• {}：{}", name, shown.join(", ")));
        }
    }
    (targets, entries, lines)
}
fn handle_ipv6(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "store": {"targets": [], "entries": []}, "calls": ["reply"]});
    }
    let (targets, entries, lines) = ipv6_entries(inp);
    let mut rows = vec![];
    for (n, t) in targets.iter().enumerate() {
        let name = s(d(Some(t)).get("name"));
        rows.push(vec![
            btn(&format!("➕ {} 分配 IPv6", name), &format!("v6:create:{}", n)),
            btn(&format!("关闭 {}", name), &format!("v6:disable:{}", n)),
            btn(&format!("开启 {}", name), &format!("v6:enable:{}", n))]);
    }
    for (n, e) in entries.iter().enumerate() {
        rows.push(vec![btn(&format!("🗑️ 删除 {}",
            s(d(Some(e)).get("address"))), &format!("v6:delete:{}", n))]);
    }
    rows.push(vec![btn("Oracle 菜单", "o:menu")]);
    json!({"ok": true, "action": "ipv6", "text": lines.join("\n"),
        "keyboard": rows,
        "store": {"targets": targets, "entries": entries},
        "calls": ["reply"]})
}
fn ipv6_create(inp: &Value) -> Value {
    let idx = tail_idx(get(inp, "data"));
    let target = match at(get(inp, "targets"), idx) {
        Some(t) => t,
        None => return json!({"ok": true, "action": "expired",
            "text": "目标已过期，请重新打开 IPv6 管理。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]}),
    };
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "calls": ["reply"]});
    }
    let created = d(get(inp, "created"));
    let addr = s(Some(&or_val(&[created.get("address"), created.get("ip"),
        get(inp, "address")], json!("?"))));
    json!({"ok": true, "action": "created", "address": addr,
        "text": format!("✅ {} 已分配 IPv6：{}", name_of(&target, "?"), addr),
        "keyboard": back_kb("o:menu"), "calls": ["create_ipv6", "reply"]})
}
fn ipv6_delete(inp: &Value) -> Value {
    let idx = tail_idx(get(inp, "data"));
    match at(get(inp, "entries"), idx) {
        None => json!({"ok": true, "action": "expired",
            "text": "目标已过期，请重新打开 IPv6 管理。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]}),
        Some(entry) => {
            let m = d(Some(&entry));
            let addr = s(Some(&or_val(&[m.get("address"), m.get("ip")],
                                      json!("?"))));
            let target = { let id = id_of(&entry);
                if id.is_empty() { addr.clone() } else { id } };
            confirm_result("delipv6", &target,
                format!("确认删除 IPv6 {}？删除后不可恢复。", addr),
                "o:menu")
        }
    }
}
fn ipv6_target(inp: &Value) -> Value {
    let idx = tail_idx(get(inp, "data"));
    match at(get(inp, "targets"), idx) {
        None => json!({"ok": true, "target": Value::Null,
            "host": Value::Null, "expired": true}),
        Some(target) => {
            let m = d(Some(&target));
            let host = or_val(&[get(inp, "host"), m.get("public_ip"),
                m.get("ip")], Value::Null);
            json!({"ok": true, "target": target, "host": host,
                "expired": false})
        }
    }
}
fn ipv6_gate(inp: &Value) -> (Option<Value>, Value, Option<Value>) {
    let (target, host) = match get(inp, "target") {
        Some(t @ Value::Object(_)) => {
            let m = d(Some(t));
            (Some(t.clone()),
             or_val(&[get(inp, "host"), m.get("public_ip"), m.get("ip")],
                    Value::Null))
        }
        _ => {
            let got = ipv6_target(inp);
            let t = if got["target"].is_null() { None }
                    else { Some(got["target"].clone()) };
            (t, got["host"].clone())
        }
    };
    if target.is_none() {
        return (None, host, Some(json!({"ok": true, "action": "expired",
            "text": "目标已过期，请重新打开 IPv6 管理。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]})));
    }
    if !truthy(Some(&host)) {
        return (target, host, Some(json!({"ok": true, "action": "no_host",
            "text": "⚠️ 这台没有公网 IP，无法直连 SSH。",
            "keyboard": back_kb("o:menu"), "calls": ["reply"]})));
    }
    (target, host, None)
}
fn ipv6_disable(inp: &Value) -> Value {
    let (_t, host, gate) = ipv6_gate(inp);
    if let Some(g) = gate { return g; }
    if stage(inp).as_deref() == Some("toggle") {
        let e = err_text(inp, "");
        return json!({"ok": true, "action": "error",
            "text": format!("❌ 关闭 IPv6 失败：{}",
                if e.is_empty() { "未知错误".to_string() } else { e }),
            "keyboard": back_kb("o:menu"), "calls": ["reply"]});
    }
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "calls": ["reply"]});
    }
    json!({"ok": true, "action": "disabled", "host": host,
        "text": "✅ 已暂时关闭 IPv6（重启后恢复，云端地址保留）。",
        "keyboard": back_kb("o:menu"), "calls": ["disable_ipv6", "reply"]})
}
fn ipv6_enable(inp: &Value) -> Value {
    let (_t, host, gate) = ipv6_gate(inp);
    if let Some(g) = gate { return g; }
    if stage(inp).is_some() && stage(inp).as_deref() != Some("toggle") {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "calls": ["reply"]});
    }
    let report = d(get(inp, "report"));
    if !report.is_empty()
        && matches!(report.get("ok"), Some(v) if !truthy(Some(v))) {
        return json!({"ok": true, "action": "error",
            "text": format!("❌ 分配 IPv6 失败：{}",
                s(Some(&or_val(&[report.get("error")], json!("未知错误"))))),
            "keyboard": back_kb("o:menu"), "calls": ["reply"]});
    }
    if stage(inp).as_deref() == Some("toggle") {
        let e = err_text(inp, "");
        return json!({"ok": true, "action": "error",
            "text": format!("❌ 开启 IPv6 失败：{}",
                if e.is_empty() { "未知错误".to_string() } else { e }),
            "keyboard": back_kb("o:menu"), "calls": ["reply"]});
    }
    let addr = s(Some(&or_val(&[get(inp, "address"),
        report.get("address")], json!("?"))));
    json!({"ok": true, "action": "enabled", "host": host,
        "address": addr, "text": format!("✅ 已开启 IPv6：{}", addr),
        "keyboard": back_kb("o:menu"), "calls": ["enable_ipv6", "reply"]})
}

fn handle_resume(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "store": [], "calls": ["reply"]});
    }
    let stopped: Vec<Value> = lst(get(inp, "instances")).into_iter()
        .filter(|i| state_of(i, "").to_uppercase() == "STOPPED").collect();
    if stopped.is_empty() {
        return json!({"ok": true, "action": "empty",
            "text": "没有被暂停（STOPPED）的实例。",
            "keyboard": back_kb("o:menu"), "store": [],
            "calls": ["reply"]});
    }
    let label = s(Some(&or_val(&[get(inp, "label")], json!(""))));
    let mut lines = vec![format!("⏸️ 已暂停实例：{}",
        if label.is_empty() { String::new() }
        else { format!("（{}）", label) }), String::new()];
    let mut rows = vec![];
    for (n, i) in stopped.iter().enumerate() {
        lines.push(format!("• {}（{}）", name_of(i, "?"),
                           state_of(i, "STOPPED")));
        rows.push(vec![btn(&format!("▶️ 恢复 {}", name_of(i, "?")),
                           &format!("r:resume:{}", n))]);
    }
    rows.push(vec![btn("返回", "o:menu")]);
    json!({"ok": true, "action": "resume", "text": lines.join("\n"),
        "keyboard": rows, "store": stopped, "calls": ["reply"]})
}
const RESIZE_PRESETS: [(i64, i64); 3] = [(1, 6), (2, 12), (4, 24)];
fn inst_at(inp: &Value, idx: i64) -> Option<Value> {
    match get(inp, "inst") {
        Some(v @ Value::Object(_)) => Some(v.clone()),
        _ => at(get(inp, "instances"), idx)
            .filter(|v| matches!(v, Value::Object(_))),
    }
}
fn handle_resize(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    let inst = match inst_at(inp, idx) {
        Some(v) => v,
        None => return json!({"ok": true, "action": "pick_first",
            "text": "请先选择一台实例。", "keyboard": back_kb("o:menu"),
            "calls": ["reply"]}),
    };
    let m = d(Some(&inst));
    let shape = s(Some(&or_val(&[m.get("shape")], json!(""))));
    let name = name_of(&inst, "?");
    if shape.contains("E2") {
        return json!({"ok": true, "action": "unsupported",
            "text": format!("{} 是 E2.1.Micro 固定规格，不支持升/降配。", name),
            "keyboard": back_kb("o:menu"), "calls": ["reply"]});
    }
    if !shape.contains("A1") {
        return json!({"ok": true, "action": "unsupported",
            "text": format!("规格 {} 不支持升/降配，只支持 A1.Flex。",
                if shape.is_empty() { "?".to_string() } else { shape }),
            "keyboard": back_kb("o:menu"), "calls": ["reply"]});
    }
    let full = d(get(inp, "full"));
    let cfg_v = or_val(&[full.get("shape-config"), full.get("shape_config"),
        full.get("data")], json!({}));
    let cfg = d(Some(&cfg_v));
    let mut ocpus = or_val(&[m.get("ocpus"), cfg.get("ocpus")], Value::Null);
    let mut memory = or_val(&[m.get("memory"), m.get("memory_gb"),
        cfg.get("memory"), cfg.get("memory_gb")], Value::Null);
    if stage(inp).is_some() {
        ocpus = or_val(&[m.get("ocpus")], Value::Null);
        memory = or_val(&[m.get("memory")], Value::Null);
    }
    let current = if !ocpus.is_null() && !memory.is_null() {
        format!("{} 核 / {}GB", s(Some(&ocpus)), s(Some(&memory)))
    } else { "未知".into() };
    let mut rows: Vec<Vec<Value>> = RESIZE_PRESETS.iter().map(|(o, mm)| {
        vec![btn(&format!("{} 核 / {}GB", o, mm),
                 &format!("r:{}:{}:{}", o, mm, idx))]
    }).collect();
    rows.push(vec![btn("取消", "x")]);
    json!({"ok": true, "action": "resize", "idx": idx,
        "text": format!("{} 当前规格：{}\n请选择目标规格（升/降配会重启实例）：",
                        name, current),
        "keyboard": rows, "calls": ["reply"]})
}
fn resize_preset(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let parse = |i: usize| -> Option<i64> {
        if parts.len() >= 3 {
            parse_int(Some(&json!(parts[parts.len() - 3 + i])), None)
        } else { None }
    };
    let (ocpus, memory, idx) = (parse(0), parse(1), parse(2));
    if ocpus.is_none() || memory.is_none() || idx.is_none()
        || parts.len() != 4 {
        return json!({"ok": true, "action": "bad_params",
            "text": "参数错误，请重新选择。",
            "keyboard": back_kb("o:menu"), "pending": Value::Null,
            "calls": ["answer", "reply"]});
    }
    let (ocpus, memory, idx) = (ocpus.unwrap(), memory.unwrap(), idx.unwrap());
    let inst = match inst_at(inp, idx) {
        Some(v) => v,
        None => return json!({"ok": true, "action": "instance_gone",
            "text": "该实例已不存在，请刷新列表。",
            "keyboard": back_kb("o:menu"), "pending": Value::Null,
            "calls": ["answer", "reply"]}),
    };
    json!({"ok": true, "action": "confirm", "idx": idx,
        "text": format!("确认把 {} 升/降配到 {} 核 / {}GB？实例会重启。",
                        name_of(&inst, "?"), ocpus, memory),
        "keyboard": [[btn("确认", "confirm:resize")], [btn("取消", "x")]],
        "pending": {"target": [ocpus, memory], "idx": idx},
        "calls": ["answer", "reply"]})
}
fn fmt_volumes_text(volumes: &[Value], orphans: &[Value],
                    total: Option<&Value>) -> String {
    if volumes.is_empty() { return "💾 启动盘：\n\n• 无启动盘".into(); }
    let mut lines = vec!["💾 启动盘：".to_string(), String::new()];
    for v in volumes {
        lines.push(format!("• {} · {}GB · {}", name_of(v, "?"),
            s(Some(&size_of(v))), state_of(v, "?")));
    }
    if !orphans.is_empty() {
        let gb: f64 = orphans.iter().map(|o| num(Some(&size_of(o)), 0.0)).sum();
        let gb_s = if gb == gb.trunc() { format!("{}", gb as i64) }
                   else { s(Some(&json!(gb))) };
        lines.push(String::new());
        lines.push(format!("⚠️ 孤儿盘 {} 块（共 {}GB），可清理释放额度。",
                           orphans.len(), gb_s));
    }
    if let Some(t) = total {
        if !t.is_null() {
            lines.push(String::new());
            lines.push(format!("合计：{}GB", s(Some(t))));
        }
    }
    lines.push(String::new());
    lines.push("点下面按钮查看详情、扩容或删除。".into());
    lines.join("\n")
}
fn volumes_keyboard(volumes: &[Value], orphan_ids: &[String]) -> Value {
    let mut rows = vec![];
    for (n, v) in volumes.iter().enumerate() {
        let mark = if orphan_ids.contains(&id_of(v)) { "🗑️ " } else { "" };
        rows.push(vec![btn(&format!("{}{} {}GB", mark, name_of(v, "?"),
            s(Some(&size_of(v)))), &format!("v:detail:{}", n))]);
    }
    rows.push(vec![btn("备份", "bb:list")]);
    rows.push(vec![btn("Oracle 菜单", "o:menu")]);
    json!(rows)
}
fn handle_volumes(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "store": [], "calls": ["reply"]});
    }
    let volumes: Vec<Value> = lst(get(inp, "volumes")).into_iter()
        .filter(|v| !["TERMINATED", "TERMINATING"]
            .contains(&state_of(v, "").to_uppercase().as_str())).collect();
    let orphans = lst(get(inp, "orphans"));
    let orphan_ids: Vec<String> = orphans.iter().map(|o| id_of(o)).collect();
    json!({"ok": true, "action": "volumes",
        "text": fmt_volumes_text(&volumes, &orphans, get(inp, "total")),
        "keyboard": volumes_keyboard(&volumes, &orphan_ids),
        "store": volumes, "calls": ["reply"]})
}
fn vol_at(inp: &Value) -> (i64, Option<Value>) {
    let idx = match parse_int(get(inp, "idx"), None) {
        Some(i) => i,
        None => tail_idx(get(inp, "data")),
    };
    let vol = match get(inp, "vol") {
        Some(v @ Value::Object(_)) => Some(v.clone()),
        _ => at(get(inp, "volumes"), idx)
            .filter(|v| matches!(v, Value::Object(_))),
    };
    (idx, vol)
}
fn volume_actions(idx: i64, state: &str) -> Value {
    if ["TERMINATED", "TERMINATING"].contains(&state.to_uppercase().as_str()) {
        return json!([[btn("返回", "o:volumes")]]);
    }
    json!([[btn("扩容", &format!("v:resize:{}", idx)),
            btn("备份", &format!("v:backup:{}", idx)),
            btn("删除", &format!("v:delete:{}", idx))],
           [btn("返回", "o:volumes")]])
}
fn gone_vol(action: &str, text: &str, back: &str) -> Value {
    json!({"ok": true, "action": action, "text": text,
        "keyboard": back_kb(back), "calls": ["answer", "reply"]})
}
fn volume_detail(inp: &Value) -> Value {
    let (idx, vol) = vol_at(inp);
    let vol = match vol {
        Some(v) => v,
        None => return gone_vol("gone", "该启动盘不存在，请刷新列表。",
                                "o:volumes"),
    };
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:volumes"),
            "calls": ["reply"]});
    }
    let detail = d(get(inp, "detail"));
    let state = s(Some(&or_val(&[detail.get("state"),
        detail.get("lifecycle_state")], json!(state_of(&vol, "?")))));
    let m = d(Some(&vol));
    let created_raw = s(Some(&or_val(&[m.get("created"),
        m.get("time_created")], json!(""))));
    let created: String = created_raw.chars().take(19).collect::<String>()
        .replace('T', " ");
    let mut lines = vec!["💾 启动盘详情：".to_string(), String::new(),
        format!("名称：{}", name_of(&vol, "?")),
        format!("大小：{}GB", s(Some(&size_of(&vol)))),
        format!("状态：{}", state),
        format!("可用域：{}", s(Some(&or_val(&[m.get("ad"),
            m.get("availability_domain")], json!("?")))))];
    if !created.is_empty() {
        lines.push(format!("创建时间：{}", created));
    }
    json!({"ok": true, "action": "detail", "idx": idx, "state": state,
        "text": lines.join("\n"),
        "keyboard": volume_actions(idx, &state), "calls": ["reply"]})
}
fn volume_resize(inp: &Value) -> Value {
    let (idx, vol) = vol_at(inp);
    let vol = match vol {
        Some(v) => v,
        None => return gone_vol("gone", "该启动盘不存在，请刷新列表。",
                                "o:volumes"),
    };
    if ["TERMINATED", "TERMINATING"]
        .contains(&state_of(&vol, "").to_uppercase().as_str()) {
        return gone_vol("deleted", "该启动盘已删除，无法操作。",
                        "o:volumes");
    }
    let mut rows: Vec<Vec<Value>> = [100, 200].iter().map(|t| {
        vec![btn(&format!("扩到 {}GB", t),
                 &format!("v:volsize:{}:{}", idx, t))]
    }).collect();
    rows.push(vec![btn("取消", "x")]);
    json!({"ok": true, "action": "resize", "idx": idx,
        "text": format!("{} 当前 {}GB，启动盘只能扩容不能缩容，请选目标大小：",
                        name_of(&vol, "?"), s(Some(&size_of(&vol)))),
        "keyboard": rows, "calls": ["reply"]})
}
fn volume_size(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let idx = if parts.len() >= 2 {
        parse_int(Some(&json!(parts[parts.len() - 2])), None)
    } else { None };
    let target = if parts.len() >= 2 {
        parse_int(Some(&json!(parts[parts.len() - 1])), None)
    } else { None };
    if parts.len() != 4 || idx.is_none() || target.is_none() {
        return gone_vol("bad_params", "参数错误，请重新选择。", "o:volumes");
    }
    let (idx, target) = (idx.unwrap(), target.unwrap());
    let vol = match get(inp, "vol") {
        Some(v @ Value::Object(_)) => Some(v.clone()),
        _ => at(get(inp, "volumes"), idx)
            .filter(|v| matches!(v, Value::Object(_))),
    };
    let vol = match vol {
        Some(v) => v,
        None => return gone_vol("gone", "该启动盘不存在，请刷新列表。",
                                "o:volumes"),
    };
    let current = num(Some(&size_of(&vol)), 0.0);
    if (target as f64) <= current {
        let cur = if current == current.trunc() {
            format!("{}", current as i64)
        } else { s(Some(&json!(current))) };
        return gone_vol("too_small",
            &format!("目标大小必须大于当前大小（{}GB），启动盘只能扩容。", cur),
            "o:volumes");
    }
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:volumes"),
            "calls": ["reply"]});
    }
    json!({"ok": true, "action": "resized", "idx": idx, "size": target,
        "text": format!("✅ 已扩容到 {}GB，请在实例内执行 resize2fs（或 xfs_growfs）扩文件系统。", target),
        "keyboard": back_kb("o:volumes"),
        "calls": ["resize_volume", "reply"]})
}
fn volume_delete(inp: &Value) -> Value {
    let (idx, vol) = vol_at(inp);
    let vol = match vol {
        Some(v) => v,
        None => return gone_vol("gone", "该启动盘不存在，请刷新列表。",
                                "o:volumes"),
    };
    if ["TERMINATED", "TERMINATING"]
        .contains(&state_of(&vol, "").to_uppercase().as_str()) {
        return gone_vol("deleted", "该启动盘已删除，无法操作。",
                        "o:volumes");
    }
    let target = { let id = id_of(&vol);
        if id.is_empty() { idx.to_string() } else { id } };
    confirm_result("delvol", &target,
        format!("⚠️ 确认删除启动盘 {}（{}GB）？删除后不可恢复。",
                name_of(&vol, "?"), s(Some(&size_of(&vol)))),
        "o:volumes")
}
fn backup_time(v: Option<&Value>) -> String {
    let t = s(v);
    let chars: Vec<char> = t.chars().collect();
    if chars.len() >= 16 && chars[10] == 'T' {
        format!("{} {}", chars[..10].iter().collect::<String>(),
                chars[11..16].iter().collect::<String>())
    } else if t.is_empty() { "未知时间".into() } else { t }
}
fn fmt_backups_text(backups: &[Value], quota: Option<&Value>,
                    paid: bool) -> String {
    let quota = d(quota);
    let count_v = or_val(&[quota.get("count")], json!(backups.len()));
    let count = parse_int(Some(&count_v), Some(backups.len() as i64))
        .unwrap_or(backups.len() as i64);
    let limit_v = or_val(&[quota.get("limit")], json!(5));
    let limit = parse_int(Some(&limit_v), Some(5)).unwrap_or(5);
    let title = if paid {
        format!("💾 启动盘备份（付费，不限数量，共 {} 个）：", count)
    } else {
        let full = truthy(quota.get("full")) || count >= limit;
        format!("💾 启动盘备份（免费 {}/{}{}）：", count, limit,
                if full { "，已满" } else { "" })
    };
    let mut lines = vec![title, String::new()];
    if backups.is_empty() { lines.push("暂无备份。".into()); }
    for b in backups {
        let m = d(Some(b));
        let when = or_val(&[m.get("time_created"), m.get("created")],
                          Value::Null);
        lines.push(format!("• {} · {}GB · {} · {}", name_of(b, "?"),
            s(Some(&size_of(b))), state_of(b, "?"),
            backup_time(Some(&when))));
    }
    lines.push(String::new());
    lines.push("点下面按钮恢复（开一台新实例，原机不动）或删除。".into());
    lines.join("\n")
}
fn backups_keyboard(backups: &[Value], paid: bool) -> Value {
    let mut rows = vec![];
    for (n, b) in backups.iter().enumerate() {
        let id = id_of(b);
        let tail: String = id.chars().rev().take(4).collect::<String>()
            .chars().rev().collect();
        let label = name_of(b, if tail.is_empty() { "?" } else { &tail });
        let mut row = vec![];
        if state_of(b, "").to_uppercase() == "AVAILABLE" {
            row.push(btn(&format!("恢复 {}", label),
                         &format!("bb:restore:{}", n)));
        }
        row.push(btn(&format!("删除 {}", label),
                     &format!("bb:delete:{}", n)));
        rows.push(row);
    }
    if backups.len() > 1 {
        rows.push(vec![btn("多选删除", "bb:ms")]);
    }
    rows.push(vec![btn("缩容", "bb:shrink")]);
    rows.push(vec![btn(if paid { "设为免费备份" } else { "设为付费备份" },
                       "bb:paid")]);
    rows.push(vec![btn("返回", "o:volumes")]);
    json!(rows)
}
fn boot_backups_handler(inp: &Value) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:volumes"),
            "store": [], "calls": ["reply"]});
    }
    let backups = lst(get(inp, "backups"));
    let paid = truthy(get(inp, "paid"));
    json!({"ok": true, "action": "backups", "paid": paid,
        "text": fmt_backups_text(&backups, get(inp, "quota"), paid),
        "keyboard": backups_keyboard(&backups, paid),
        "store": backups, "calls": ["reply"]})
}
fn edit_backups(inp: &Value) -> Value {
    let mut out = boot_backups_handler(inp);
    if out["action"] == json!("backups") {
        out["action"] = json!("edit_backups");
    }
    out["selected"] = json!([]);
    out["calls"] = json!(["edit"]);
    out
}
fn backup_paid_toggle(inp: &Value) -> Value {
    let paid = !truthy(get(inp, "paid"));
    let backups = lst(get(inp, "backups"));
    json!({"ok": true, "action": "paid_toggle", "paid": paid,
        "profile": or_val(&[get(inp, "profile")], Value::Null),
        "answer": if paid { "已设为付费备份" } else { "已设为免费备份" },
        "text": fmt_backups_text(&backups, get(inp, "quota"), paid),
        "keyboard": backups_keyboard(&backups, paid),
        "calls": ["set_paid", "answer", "edit"]})
}
fn start_backup_watch(inp: &Value) -> Value {
    let backup = dv(get(inp, "backup"));
    let bid = id_of(&backup);
    if !truthy(get(inp, "chat")) || bid.is_empty() {
        return json!({"ok": true, "action": "skip",
            "watch": Value::Null, "calls": []});
    }
    let m = d(Some(&backup));
    let watch = json!({"backup_id": bid,
        "name": s(Some(&or_val(&[get(inp, "name"),
            m.get("display_name"), m.get("name")], json!("?")))),
        "token_present": truthy(get(inp, "token_present")),
        "chat": get(inp, "chat").cloned().unwrap_or(Value::Null)});
    json!({"ok": true, "action": "watch", "watch": watch,
        "calls": ["watch_backup"]})
}
fn create_backup_result(inp: &Value, paid: bool,
                        quota: &Map<String, Value>,
                        deleted_oldest: Option<&str>) -> Value {
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("bb:list"),
            "calls": ["reply"]});
    }
    let backup = dv(get(inp, "backup"));
    let count = parse_int(quota.get("count"), Some(0)).unwrap_or(0);
    let limit_v = or_val(&[quota.get("limit")], json!(5));
    let limit = parse_int(Some(&limit_v), Some(5)).unwrap_or(5);
    let text = if paid {
        "✅ 备份已创建（付费，不限数量）。".to_string()
    } else if let Some(old) = deleted_oldest {
        format!("✅ 备份已创建（已删除最旧备份 {}，免费 {}/{}）。",
                old, count, limit)
    } else {
        format!("✅ 备份已创建（免费 {}/{}）。", count + 1, limit)
    };
    let watch = start_backup_watch(inp);
    let mut calls = vec!["create_backup"];
    if !watch["watch"].is_null() { calls.push("watch_backup"); }
    calls.push("reply");
    json!({"ok": true, "action": "created", "backup": backup,
        "text": text, "keyboard": back_kb("bb:list"),
        "watch": watch["watch"].clone(), "calls": calls})
}
fn volume_backup(inp: &Value) -> Value {
    let (_idx, vol) = vol_at(inp);
    let vol = match vol {
        Some(v) => v,
        None => return gone_vol("gone", "该启动盘不存在，请刷新列表。",
                                "o:volumes"),
    };
    if ["TERMINATED", "TERMINATING"]
        .contains(&state_of(&vol, "").to_uppercase().as_str()) {
        return gone_vol("deleted", "该启动盘已删除，无法操作。",
                        "o:volumes");
    }
    let paid = truthy(get(inp, "paid"));
    let quota = d(get(inp, "quota"));
    if paid { return create_backup_result(inp, true, &quota, None); }
    let count = parse_int(quota.get("count"), Some(0)).unwrap_or(0);
    let limit_v = or_val(&[quota.get("limit")], json!(5));
    let limit = parse_int(Some(&limit_v), Some(5)).unwrap_or(5);
    let full = truthy(quota.get("full")) || count >= limit;
    if full {
        match get(inp, "oldest") {
            Some(old @ Value::Object(_)) => {
                let old_name = name_of(old, "?");
                let mut out = create_backup_result(inp, false, &quota,
                                                   Some(&old_name));
                if out["action"] == json!("created") {
                    let mut calls = vec![json!("delete_oldest")];
                    calls.extend(lst(Some(&out["calls"])));
                    out["calls"] = json!(calls);
                    out["deleted_oldest"] = json!(old_name);
                }
                out
            }
            _ => json!({"ok": true, "action": "full",
                "text": "免费备份已满，且未找到可删除的最旧备份，请先手动清理再创建。",
                "keyboard": back_kb("bb:list"),
                "calls": ["answer", "reply"]}),
        }
    } else {
        create_backup_result(inp, false, &quota, None)
    }
}
fn backup_at(inp: &Value) -> (i64, Option<Value>) {
    let idx = match parse_int(get(inp, "idx"), None) {
        Some(i) => i,
        None => tail_idx(get(inp, "data")),
    };
    let backup = match get(inp, "backup") {
        Some(v @ Value::Object(_)) => Some(v.clone()),
        _ => at(get(inp, "backups"), idx)
            .filter(|v| matches!(v, Value::Object(_))),
    };
    (idx, backup)
}
fn backup_restore(inp: &Value) -> Value {
    let (idx, backup) = backup_at(inp);
    let backup = match backup {
        Some(v) => v,
        None => return gone_vol("gone", "该备份不存在，请刷新列表。",
                                "bb:list"),
    };
    let state = state_of(&backup, "未知");
    if state.to_uppercase() != "AVAILABLE" {
        return gone_vol("bad_state",
            &format!("备份当前状态是 {}，只有 AVAILABLE 状态的备份才能恢复。",
                     state), "bb:list");
    }
    let default_name = format!("{}-restored", name_of(&backup, "?"));
    json!({"ok": true, "action": "prompt", "idx": idx,
        "text": format!("恢复将开一台新实例（A1.Flex 1 核 / 6GB，原机不动）。\n请输入新实例名（默认 {}）：",
                        default_name),
        "keyboard": [[btn("取消", "x")]],
        "pending": {"input": "restore_name", "idx": idx,
                    "default_name": default_name},
        "calls": ["answer", "reply"]})
}
fn backup_delete(inp: &Value) -> Value {
    let (idx, backup) = backup_at(inp);
    let backup = match backup {
        Some(v) => v,
        None => return gone_vol("gone", "该备份不存在，请刷新列表。",
                                "bb:list"),
    };
    let target = { let id = id_of(&backup);
        if id.is_empty() { idx.to_string() } else { id } };
    confirm_result("delbb", &target,
        format!("⚠️ 确认删除备份 {}？删除后不可恢复。",
                name_of(&backup, "?")), "bb:list")
}
fn instance_backup(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    let inst = match inst_at(inp, idx) {
        Some(v) => v,
        None => return json!({"ok": true, "action": "instance_gone",
            "text": "该实例已不存在，请刷新列表。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]}),
    };
    let _ = inst;
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "calls": ["reply"]});
    }
    match get(inp, "attachment") {
        Some(Value::Object(o)) if !o.is_empty() => {}
        _ => return json!({"ok": true, "action": "no_boot",
            "text": "找不到该实例当前挂载的启动盘。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]}),
    }
    let paid = truthy(get(inp, "paid"));
    let quota = d(get(inp, "quota"));
    let count = parse_int(quota.get("count"), Some(0)).unwrap_or(0);
    let limit_v = or_val(&[quota.get("limit")], json!(5));
    let limit = parse_int(Some(&limit_v), Some(5)).unwrap_or(5);
    let full = truthy(quota.get("full")) || count >= limit;
    if !paid && full {
        return json!({"ok": true, "action": "full",
            "text": format!("免费备份已满（{}/{}），请先删除历史备份再创建。",
                            count, limit),
            "keyboard": [[btn("删除历史备份", "bb:list")],
                         [btn("返回详情", &format!("i:detail:{}", idx))]],
            "calls": ["answer", "reply"]});
    }
    create_backup_result(inp, paid, &quota, None)
}
fn multi_text(backups: &[Value], selected: &[i64], title: &str) -> String {
    let mut lines = vec![
        if title.is_empty() { "🗑️ 选择要删除的备份：".to_string() }
        else { title.to_string() }, String::new()];
    if backups.is_empty() { lines.push("还没有备份。".into()); }
    for (n, b) in backups.iter().enumerate() {
        let mark = if selected.contains(&(n as i64)) { "☑️" } else { "☐" };
        lines.push(format!("{} {} · {}GB", mark, name_of(b, "?"),
                           s(Some(&size_of(b)))));
    }
    lines.join("\n")
}
fn multi_keyboard(backups: &[Value], selected: &[i64]) -> Value {
    let mut rows = vec![];
    for (n, b) in backups.iter().enumerate() {
        let mark = if selected.contains(&(n as i64)) { "☑️" } else { "☐" };
        rows.push(vec![btn(&format!("{} {}", mark, name_of(b, "?")),
                           &format!("ib:mst:{}", n))]);
    }
    if !selected.is_empty() {
        rows.push(vec![btn("删除所选", "ib:msdel")]);
    }
    rows.push(vec![btn("退出多选", "ib:mscancel")]);
    json!(rows)
}
fn instance_backup_delete_list(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    let inst = match inst_at(inp, idx) {
        Some(v) => v,
        None => return json!({"ok": true, "action": "instance_gone",
            "text": "该实例已不存在，请刷新列表。",
            "keyboard": back_kb("o:menu"), "store": Value::Null,
            "calls": ["answer", "reply"]}),
    };
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "error",
            "text": fmt_error(inp), "keyboard": back_kb("o:menu"),
            "store": Value::Null, "calls": ["reply"]});
    }
    match get(inp, "attachment") {
        Some(Value::Object(o)) if !o.is_empty() => {}
        _ => return json!({"ok": true, "action": "no_boot",
            "text": "找不到该实例当前挂载的启动盘。",
            "keyboard": back_kb("o:menu"), "store": Value::Null,
            "calls": ["answer", "reply"]}),
    }
    let backups = lst(get(inp, "backups"));
    let title = format!("🗑️ {} 的备份（点选要删除的）：",
                        name_of(&inst, "?"));
    if backups.is_empty() {
        return json!({"ok": true, "action": "empty",
            "text": "还没有备份。", "keyboard": back_kb("o:menu"),
            "store": {"backups": [], "idx": idx, "title": title,
                      "selected": []},
            "calls": ["reply"]});
    }
    json!({"ok": true, "action": "multi",
        "text": multi_text(&backups, &[], &title),
        "keyboard": multi_keyboard(&backups, &[]),
        "store": {"backups": backups, "idx": idx, "title": title,
                  "selected": []},
        "calls": ["reply"]})
}
fn selected_list(inp: &Value) -> Vec<i64> {
    let mut out: Vec<i64> = vec![];
    for x in lst(get(inp, "selected")) {
        if let Some(n) = parse_int(Some(&x), None) {
            if !out.contains(&n) { out.push(n); }
        }
    }
    out.sort();
    out
}
fn instance_backup_toggle(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let idx = parts.last()
        .and_then(|p| parse_int(Some(&json!(p.to_string())), None));
    let idx = match idx {
        Some(i) => i,
        None => return json!({"ok": true, "action": "bad_params",
            "text": "参数错误，请重新选择。",
            "keyboard": back_kb("o:menu"),
            "selected": selected_list(inp),
            "calls": ["answer", "reply"]}),
    };
    let backups = lst(get(inp, "backups"));
    if idx < 0 || idx as usize >= backups.len() {
        return json!({"ok": true, "action": "expired",
            "text": "所选备份已过期，请刷新列表。",
            "keyboard": back_kb("o:menu"),
            "selected": selected_list(inp),
            "calls": ["answer", "reply"]});
    }
    let mut selected = selected_list(inp);
    if selected.contains(&idx) {
        selected.retain(|x| *x != idx);
    } else {
        selected.push(idx);
        selected.sort();
    }
    let title = s(Some(&or_val(&[get(inp, "title")], json!(""))));
    json!({"ok": true, "action": "toggle", "selected": selected,
        "text": multi_text(&backups, &selected, &title),
        "keyboard": multi_keyboard(&backups, &selected),
        "calls": ["answer", "edit"]})
}
fn instance_backup_msdelete(inp: &Value) -> Value {
    let selected = selected_list(inp);
    let backups = lst(get(inp, "backups"));
    if selected.is_empty() {
        return json!({"ok": true, "action": "none_selected",
            "text": "还没选要删除的备份。",
            "keyboard": back_kb("o:menu"), "calls": ["answer"]});
    }
    let chosen: Vec<(i64, Value)> = selected.iter()
        .filter(|n| **n >= 0 && (**n as usize) < backups.len())
        .map(|n| (*n, backups[*n as usize].clone())).collect();
    if chosen.is_empty() {
        return json!({"ok": true, "action": "expired",
            "text": "所选备份已过期，请刷新列表。",
            "keyboard": back_kb("o:menu"), "calls": ["answer", "reply"]});
    }
    let ids: Vec<String> = chosen.iter().map(|(n, b)| {
        let id = id_of(b);
        if id.is_empty() { n.to_string() } else { id }
    }).collect();
    let names: Vec<String> = chosen.iter()
        .map(|(_, b)| name_of(b, "?")).collect();
    let mut out = confirm_result("delibbsel", &ids.join(","),
        format!("⚠️ 确认删除所选 {} 个备份（{}）？删除后不可恢复。",
                chosen.len(), names.join("、")), "bb:list");
    out["ids"] = json!(ids);
    out["names"] = json!(names);
    out["count"] = json!(chosen.len());
    out
}
fn instance_backup_mscancel(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    json!({"ok": true, "action": "mscancel", "selected": [],
        "text": "已退出多选。",
        "keyboard": [[btn("实例详情", &format!("i:detail:{}", idx))],
                     [btn("备份列表", "bb:list")]],
        "calls": ["answer", "edit"]})
}
fn handlers_extra2_constants(_inp: &Value) -> Value {
    json!({"ok": true, "version": "3.52",
        "changeip": {"retries": 10, "max_retries": 200,
                     "segment_buttons": 10},
        "resize_presets": [[1, 6], [2, 12], [4, 24]],
        "volume_targets": [100, 200], "backup_free_limit": 5,
        "reserved_name": "bot-reserved-ip"})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "subscription_handler" => subscription_handler(inp),
        "health_handler" => health_handler(inp),
        "task_filter" => task_filter(inp),
        "handle_tasks" => handle_tasks(inp),
        "task_filter_callback" => task_filter_callback(inp),
        "task_cancel_callback" => task_cancel_callback(inp),
        "handle_profiles" => handle_profiles(inp),
        "profile_callback" => profile_callback(inp),
        "profile_region_callback" => profile_region_callback(inp),
        "ip_ranges_path" => ip_ranges_path(inp),
        "oci_segments" => oci_segments(inp),
        "changeip_keyboard" => changeip_keyboard(inp),
        "valid_ip_prefix" => valid_ip_prefix(inp),
        "changeip_prompt" => changeip_prompt(inp),
        "changeip_segment" => changeip_segment(inp),
        "handle_ip" => handle_ip(inp),
        "ip_create" => ip_create(inp),
        "ip_delete" => ip_delete(inp),
        "handle_ipv6" => handle_ipv6(inp),
        "ipv6_create" => ipv6_create(inp),
        "ipv6_delete" => ipv6_delete(inp),
        "ipv6_target" => ipv6_target(inp),
        "ipv6_disable" => ipv6_disable(inp),
        "ipv6_enable" => ipv6_enable(inp),
        "handle_resume" => handle_resume(inp),
        "handle_resize" => handle_resize(inp),
        "resize_preset" => resize_preset(inp),
        "handle_volumes" => handle_volumes(inp),
        "volume_detail" => volume_detail(inp),
        "volume_resize" => volume_resize(inp),
        "volume_size" => volume_size(inp),
        "volume_delete" => volume_delete(inp),
        "boot_backups_handler" => boot_backups_handler(inp),
        "edit_backups" => edit_backups(inp),
        "backup_paid_toggle" => backup_paid_toggle(inp),
        "start_backup_watch" => start_backup_watch(inp),
        "volume_backup" => volume_backup(inp),
        "backup_restore" => backup_restore(inp),
        "backup_delete" => backup_delete(inp),
        "instance_backup" => instance_backup(inp),
        "instance_backup_delete_list" => instance_backup_delete_list(inp),
        "instance_backup_toggle" => instance_backup_toggle(inp),
        "instance_backup_msdelete" => instance_backup_msdelete(inp),
        "instance_backup_mscancel" => instance_backup_mscancel(inp),
        "handlers_extra2_constants" => handlers_extra2_constants(inp),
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
    fn prefix_valid() {
        let out = valid_ip_prefix(&json!({"prefix": "203.0.113."}));
        assert_eq!(out["valid"], json!(true));
    }
    #[test]
    fn prefix_bad() {
        let out = valid_ip_prefix(&json!({"prefix": "999.1"}));
        assert_eq!(out["valid"], json!(false));
    }
    #[test]
    fn task_filter_parse() {
        let out = task_filter(&json!({"data": "t:filter:done"}));
        assert_eq!(out["filter"], json!("done"));
    }
    #[test]
    fn constants_changeip() {
        let out = handlers_extra2_constants(&json!({}));
        assert_eq!(out["changeip"]["max_retries"], json!(200));
    }
}
