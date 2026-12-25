// Batch89 pure logic core: tgbot/handlers_extra middle3 (VERSION 3.52, zh).
// stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;
const MAX_DESCRIPTION_LEN: i64 = 400;
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e15 { format!("{:.1}", f) } else { n.to_string() }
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
            if let Some(i) = n.as_i64() { Some(i) } else { n.as_f64().map(|f| f as i64) }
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
fn back_kb_t(data: &str, text: &str) -> Value { json!([[btn(text, data)]]) }
fn fmt_error(inp: &Value) -> String {
    let e = err_text(inp, "");
    format!("❌ {}", if e.is_empty() { "操作失败，请稍后再试。".to_string() } else { e })
}
fn tail_idx(data: &str) -> i64 {
    let parts: Vec<&str> = data.split(':').collect();
    parse_int(Some(&json!(parts.last().copied().unwrap_or(""))), Some(-1)).unwrap_or(-1)
}
fn at(items: &[Value], idx: i64) -> Option<Value> {
    if idx >= 0 && (idx as usize) < items.len() { Some(items[idx as usize].clone()) } else { None }
}
fn name_of(item: &Value, default: &str) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("name"), m.get("display_name"), m.get("display-name")], json!(default))))
}
fn state_of(item: &Value, default: &str) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("state"), m.get("lifecycle_state"), m.get("lifecycle-state")], json!(default))))
}
fn id_of(item: &Value) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("id"), m.get("ocid")], json!(""))))
}
fn size_of(item: &Value) -> i64 {
    let m = d(Some(item));
    let v = or_val(&[m.get("size_gb"), m.get("sizeInGBs"), m.get("size_in_gbs"), m.get("size")], Value::Null);
    if v.is_null() { 0 } else { parse_int(Some(&v), Some(0)).unwrap_or(0) }
}
fn created_of(item: &Value) -> String {
    let m = d(Some(item));
    s(Some(&or_val(&[m.get("created"), m.get("time_created"), m.get("timeCreated")], json!(""))))
}
fn tail4(v: &str) -> String {
    let chars: Vec<char> = v.chars().collect();
    if chars.len() > 4 { chars[chars.len()-4..].iter().collect() } else { v.to_string() }
}
fn confirm_kb(kind: &str, target: &str) -> Value {
    json!([[btn("✅ 确认", &format!("confirm:{}:{}", kind, target)), btn("❌ 取消", "x")]])
}
fn reply(text: String, keyboard: Value) -> Value {
    json!({"ok": true, "action": "reply", "text": text, "keyboard": keyboard})
}
fn reply_extra(text: String, keyboard: Value, extra: Value) -> Value {
    let mut r = d(Some(&reply(text, keyboard)));
    if let Value::Object(o) = extra { for (k, v) in o { r.insert(k, v); } }
    Value::Object(r)
}
fn trunc(sv: &str, n: usize) -> String { sv.chars().take(n).collect() }

fn bootswap_handler(inp: &Value) -> Value {
    let inst = get(inp, "inst");
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    if !truthy(inst) { return reply("请先选择一台实例。".into(), back_kb("o:instances")); }
    let instv = inst.unwrap().clone();
    let name = name_of(&instv, "?");
    let state = state_of(&instv, "").to_uppercase();
    if state != "RUNNING" && state != "STOPPED" {
        return reply(format!("实例当前状态是 {}，只有运行中或已停止的实例才能恢复引导卷。",
            if state.is_empty() { "未知".into() } else { state }), back_kb("o:instances"));
    }
    let st = stage(inp);
    if st.as_deref() == Some("attachment") { return reply(fmt_error(inp), back_kb("o:instances")); }
    if !truthy(get(inp, "attachment")) {
        return reply("找不到该实例当前挂载的启动盘".into(), back_kb("o:instances"));
    }
    if matches!(st.as_deref(), Some("backups") | Some("other") | Some("value")) {
        return reply(fmt_error(inp), back_kb("o:instances"));
    }
    let backups: Vec<Value> = lst(get(inp, "backups")).into_iter()
        .filter(|b| state_of(b, "").to_uppercase() == "AVAILABLE").collect();
    if backups.is_empty() {
        let others = lst(get(inp, "all_backups")).into_iter()
            .filter(|b| truthy(Some(&json!(state_of(b, ""))))).count();
        let note = if others > 0 {
            format!("\n（另有 {} 个非 AVAILABLE 状态的备份，不能用于恢复。）", others)
        } else { String::new() };
        return reply(format!("没有可用的引导卷备份，请先在菜单 7（启动盘备份）创建备份。{}", note),
                     back_kb("o:instances"));
    }
    let mut rows: Vec<Value> = vec![];
    for (i, b) in backups.iter().enumerate() {
        let created = trunc(&created_of(b), 16).replace('T', " ");
        let mut label = format!("{} · {}GB", name_of(b, "?"), size_of(b));
        if !created.is_empty() { label += &format!(" · {}", created); }
        rows.push(json!([btn(&label, &format!("bs:pick:{}", i))]));
    }
    rows.push(json!([btn("返回实例", "o:instances")]));
    let text = format!("💾 引导卷恢复：{}\n\n流程：停机（如运行中）→ 拆下旧盘 → 挂上备份恢复的新盘 → 按原状态决定是否开机 → 删除旧盘。\n请选择要恢复的备份：", name);
    reply_extra(text, Value::Array(rows),
        json!({"store": {"backups": backups, "idx": idx}}))
}
fn bootswap_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else { "" };
    if action != "pick" { return json!({"ok": true, "action": "silent"}); }
    let bidx = if parts.len() > 2 { parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1) } else { -1 };
    let backup = at(&lst(get(inp, "backups")), bidx);
    let inst = get(inp, "inst");
    if backup.is_none() || !truthy(inst) {
        return reply("选择已过期，请重新打开引导卷恢复。".into(), back_kb("o:instances"));
    }
    let backup = backup.unwrap();
    let text = format!("确认把实例「{}」的引导卷恢复为备份「{}」（{}）？\n\n1. 如实例运行中，先停机\n2. 拆下当前启动盘\n3. 用该备份创建新启动盘并挂载\n4. 原来运行中则重新开机，原来停止则保持停止\n5. 删除旧启动盘释放额度",
        name_of(inst.unwrap(), "?"), name_of(&backup, "?"),
        trunc(&created_of(&backup), 16).replace('T', " "));
    reply_extra(text, confirm_kb("bootswap", &id_of(&backup)),
        json!({"register": {"kind": "bootswap", "target": id_of(&backup)}}))
}
fn bootswap_thread(inp: &Value) -> Value {
    let inst = dv(get(inp, "instance"));
    let backup = dv(get(inp, "backup"));
    let name = s(Some(&or_val(&[get(inp, "name"), inst.get("name")], json!("?"))));
    let notify = json!({"group": "bootswap", "token_present": truthy(get(inp, "token_present")),
                        "chat_present": truthy(get(inp, "chat"))});
    if let Some(st) = stage(inp) {
        let exc0 = err_text(inp, "");
        let exc = if exc0.is_empty() { "换盘失败".to_string() } else { exc0 };
        let body = if st == "bootswap" {
            let rolled = if truthy(get(inp, "rolled_back")) { "已换回旧盘。" }
                         else { "回滚未完成，请在控制台手动处理。" };
            format!("❌ 实例「{}」引导卷恢复失败：{}\n{}", name, exc, rolled)
        } else { format!("❌ 实例「{}」引导卷恢复失败：{}\n", name, exc) };
        let mut n = d(Some(&notify));
        n.insert("title".into(), json!("💾 引导卷恢复失败"));
        n.insert("body".into(), json!(body));
        return json!({"ok": true, "action": "failed", "logs": [format!("换盘失败：{}", exc)],
                      "notify": Value::Object(n), "calls": ["swap", "notify", "discard"]});
    }
    let result = dv(get(inp, "result"));
    let old = s(Some(&or_val(&[result.get("old"), result.get("old_volume_id")], json!(""))));
    let new = s(Some(&or_val(&[result.get("new"), result.get("new_volume_id")], json!(""))));
    let deleted = truthy(result.get("deleted"));
    let was = truthy(Some(&or_val(&[result.get("was_running"), result.get("was")], Value::Null)));
    let note = if deleted { "已删除，额度已释放" } else { "已拆下，自动删除失败，请手动删除" };
    let body = format!("✅ 实例「{}」引导卷恢复成功。\n备份：{}\n新启动盘：…{}\n旧启动盘：…{}（{}）\n{}",
        name, name_of(&backup, "?"), tail4(&new), tail4(&old), note,
        if was { "实例已重新开机。" } else { "实例保持停止状态。" });
    let mut n = d(Some(&notify));
    n.insert("title".into(), json!("💾 引导卷恢复成功"));
    n.insert("body".into(), json!(body));
    json!({"ok": true, "action": "done",
           "logs": [format!("换盘成功：新盘 …{}，旧盘 …{}（{}）。", tail4(&new), tail4(&old), note)],
           "notify": Value::Object(n),
           "calls": ["swap", "clear_cloud", "clear_quota", "notify", "discard"]})
}
fn plan_of(inp: &Value) -> Map<String, Value> { d(get(inp, "plan")) }
fn plan_get<'a>(plan: &'a Map<String, Value>, k: &str) -> Option<&'a Value> { plan.get(k) }
fn bootshrink_get(inp: &Value) -> Value { json!({"ok": true, "plan": dv(get(inp, "plan"))}) }
fn bootshrink_fmt(inp: &Value) -> Value {
    let plan = plan_of(inp);
    let old_note = match plan_get(&plan, "delete_old") {
        None => "旧盘：验证通过后删除",
        Some(v) => if truthy(Some(v)) { "旧盘：验证通过后删除" } else { "旧盘：保留（不删除）" },
    };
    let bak_note = if truthy(plan_get(&plan, "delete_backup")) {
        "备份：验证通过后删除" } else { "备份：保留" };
    let total = or_val(&[plan_get(&plan, "total_after")], json!("?"));
    let lines = vec![
        "💾 启动盘缩容计划".to_string(), String::new(),
        format!("实例：{}", s(Some(&or_val(&[plan_get(&plan, "instance_name"), plan_get(&plan, "name")], json!("?"))))),
        format!("状态：{}", s(Some(&or_val(&[plan_get(&plan, "state")], json!("?"))))),
        format!("当前启动盘：{}GB", parse_int(plan_get(&plan, "old_size"), Some(0)).unwrap_or(0)),
        format!("辅助实例：{}", s(Some(&or_val(&[plan_get(&plan, "helper_name")], json!("?"))))),
        format!("新启动盘：{}（{}GB）", s(Some(&or_val(&[plan_get(&plan, "new_name")], json!("?")))),
                parse_int(plan_get(&plan, "new_size"), Some(0)).unwrap_or(0)),
        format!("备份：{}", s(Some(&or_val(&[plan_get(&plan, "backup_name")], json!("?"))))),
        format!("缩容后总占用：{}GB", s(Some(&total))),
        old_note.to_string(), bak_note.to_string(),
        "安全网：开机验证失败会自动换回旧盘。".to_string(),
    ];
    json!({"ok": true, "text": lines.join("\n")})
}
fn bootshrink_keyboard(inp: &Value) -> Value {
    let plan = plan_of(inp);
    let label = if truthy(plan_get(&plan, "delete_backup")) {
        "备份：验证后删除 ✅" } else { "备份：保留 ⬜" };
    json!({"ok": true, "keyboard": [[btn(label, "sh:toggle")],
           [btn("✅ 确认缩容", "confirm:bootshrink:0"), btn("❌ 取消", "x")]]})
}
fn bootshrink_show(inp: &Value) -> Value {
    let mut plan = plan_of(inp);
    if !truthy(Some(&or_val(&[plan_get(&plan, "instance_id"), plan_get(&plan, "instance")], Value::Null))) {
        return reply("缩容计划已过期，请重新开始。".into(), back_kb("o:volumes"));
    }
    let total = get(inp, "total");
    if stage(inp).is_some() || total.is_none() || total.unwrap().is_null() {
        plan.insert("total_after".into(), json!("?"));
    } else {
        let volumes = lst(get(inp, "volumes"));
        let counted: Vec<String> = volumes.iter().map(|v| id_of(v)).collect();
        let mut after = num(total, 0.0);
        let delete_old = match plan_get(&plan, "delete_old") {
            None => true, Some(v) => truthy(Some(v)) };
        let old_id = s(Some(&or_val(&[plan_get(&plan, "old_id")], json!(""))));
        if delete_old && counted.contains(&old_id) { after -= num(plan_get(&plan, "old_size"), 0.0); }
        let new_id = s(Some(&or_val(&[plan_get(&plan, "new_id")], json!(""))));
        if !counted.contains(&new_id) { after += num(plan_get(&plan, "new_size"), 0.0); }
        if after == after.trunc() { plan.insert("total_after".into(), json!(after as i64)); }
        else { plan.insert("total_after".into(), json!(after)); }
    }
    let planv = Value::Object(plan.clone());
    let fmt = bootshrink_fmt(&json!({"plan": planv.clone()}));
    let kb = bootshrink_keyboard(&json!({"plan": planv.clone()}));
    reply_extra(s(fmt.get("text")), kb.get("keyboard").unwrap().clone(),
                json!({"store": {"plan": planv.clone()}, "plan": planv}))
}
fn shrink_start(inp: &Value) -> Value {
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let candidates: Vec<Value> = lst(get(inp, "instances")).into_iter()
        .filter(|i| state_of(i, "").to_uppercase() == "STOPPED").collect();
    if candidates.is_empty() {
        return reply("没有已停止的实例。启动盘缩容需要先停机，请先停止目标实例。".into(), back_kb("o:volumes"));
    }
    let mut rows: Vec<Value> = candidates.iter().enumerate().map(|(n, i)|
        json!([btn(&format!("{} · {}", name_of(i, "?"), state_of(i, "").to_uppercase()),
                   &format!("sh:inst:{}", n))])).collect();
    rows.push(json!([btn("返回备份", "bb:list")]));
    reply_extra("💾 启动盘缩容\n\n准备：目标实例已停机、有一块更小的空闲启动盘、有一份可用备份、有一台运行中的辅助实例。\n请选择要缩容的实例：".into(),
        Value::Array(rows), json!({"store": {"shrink_candidates": candidates, "plan": {}}}))
}
fn shrink_pick_instance(inp: &Value) -> Value {
    let inst = get(inp, "inst");
    if !truthy(inst) { return reply("选择已过期，请重新开始缩容。".into(), back_kb("o:volumes")); }
    let instv = inst.unwrap().clone();
    let name = name_of(&instv, "?");
    let state = state_of(&instv, "").to_uppercase();
    if state != "STOPPED" {
        return reply(format!("实例当前状态是 {}，只有已停止的实例才能缩容。",
            if state.is_empty() { "未知".into() } else { state }), back_kb("o:volumes"));
    }
    let st = stage(inp);
    if st.as_deref() == Some("attachment") { return reply(fmt_error(inp), back_kb("o:volumes")); }
    if !truthy(get(inp, "attachment")) {
        return reply("找不到该实例当前挂载的启动盘".into(), back_kb("o:volumes"));
    }
    if matches!(st.as_deref(), Some("backups") | Some("other") | Some("value")) {
        return reply(fmt_error(inp), back_kb("o:volumes"));
    }
    let old = dv(get(inp, "old_volume"));
    let backups: Vec<Value> = lst(get(inp, "backups")).into_iter()
        .filter(|b| state_of(b, "").to_uppercase() == "AVAILABLE").collect();
    if backups.is_empty() {
        return reply("没有可用的引导卷备份，请先在菜单 7（启动盘备份）创建备份。".into(), back_kb("o:volumes"));
    }
    let self_id = id_of(&instv);
    let helpers: Vec<Value> = lst(get(inp, "instances")).into_iter()
        .filter(|i| state_of(i, "").to_uppercase() == "RUNNING" && id_of(i) != self_id).collect();
    if helpers.is_empty() {
        return reply("没有运行中的辅助实例，无法缩容。".into(), back_kb("o:volumes"));
    }
    let new_volumes: Vec<Value> = lst(get(inp, "volumes")).into_iter()
        .filter(|v| state_of(v, "").to_uppercase() == "AVAILABLE"
                && !truthy(d(Some(v)).get("attached"))).collect();
    if new_volumes.is_empty() {
        return reply("没有空闲的启动盘可作为缩容目标盘。".into(), back_kb("o:volumes"));
    }
    let att = dv(get(inp, "attachment"));
    let plan = json!({"instance_id": self_id, "instance_name": name, "state": state,
        "old_id": s(Some(&or_val(&[old.get("id"), att.get("volume_id")], json!("")))),
        "old_size": size_of(&old), "delete_old": true, "delete_backup": false});
    let mut rows: Vec<Value> = helpers.iter().enumerate().map(|(n, h)|
        json!([btn(&name_of(h, "?"), &format!("sh:helper:{}", n))])).collect();
    rows.push(json!([btn("返回", "sh:start")]));
    reply_extra(format!("目标实例：{}（当前启动盘 {}GB）\n请选择辅助实例：", name, size_of(&old)),
        Value::Array(rows),
        json!({"store": {"plan": plan, "helpers": helpers, "new_volumes": new_volumes, "backups": backups}}))
}
fn shrink_pick_helper(inp: &Value) -> Value {
    let mut plan = plan_of(inp);
    if plan.is_empty() { return reply("缩容计划已过期，请重新开始。".into(), back_kb("o:volumes")); }
    let helper = at(&lst(get(inp, "helpers")), tail_idx(&s(get(inp, "data"))));
    if helper.is_none() { return reply("选择已过期，请重新开始缩容。".into(), back_kb("o:volumes")); }
    let helper = helper.unwrap();
    plan.insert("helper_id".into(), json!(id_of(&helper)));
    plan.insert("helper_name".into(), json!(name_of(&helper, "?")));
    let mut rows: Vec<Value> = lst(get(inp, "new_volumes")).iter().enumerate().map(|(n, v)|
        json!([btn(&format!("{} · {}GB", name_of(v, "?"), size_of(v)), &format!("sh:newvol:{}", n))])).collect();
    rows.push(json!([btn("返回", "sh:start")]));
    reply_extra(format!("辅助实例：{}\n请选择缩容目标盘（更小的空闲启动盘）：", name_of(&helper, "?")),
        Value::Array(rows), json!({"store": {"plan": Value::Object(plan)}}))
}
fn shrink_pick_newvol(inp: &Value) -> Value {
    let mut plan = plan_of(inp);
    if plan.is_empty() { return reply("缩容计划已过期，请重新开始。".into(), back_kb("o:volumes")); }
    let vol = at(&lst(get(inp, "new_volumes")), tail_idx(&s(get(inp, "data"))));
    if vol.is_none() { return reply("选择已过期，请重新开始缩容。".into(), back_kb("o:volumes")); }
    let vol = vol.unwrap();
    plan.insert("new_id".into(), json!(id_of(&vol)));
    plan.insert("new_name".into(), json!(name_of(&vol, "?")));
    plan.insert("new_size".into(), json!(size_of(&vol)));
    let mut rows: Vec<Value> = lst(get(inp, "backups")).iter().enumerate().map(|(n, b)|
        json!([btn(&format!("{} · {}", name_of(b, "?"), trunc(&created_of(b), 16).replace('T', " ")),
                   &format!("sh:backup:{}", n))])).collect();
    rows.push(json!([btn("返回", "sh:start")]));
    reply_extra(format!("目标大小：{}GB\n请选择用于恢复的备份：", size_of(&vol)),
        Value::Array(rows), json!({"store": {"plan": Value::Object(plan)}}))
}
fn shrink_pick_backup(inp: &Value) -> Value {
    let mut plan = plan_of(inp);
    if plan.is_empty() { return reply("缩容计划已过期，请重新开始。".into(), back_kb("o:volumes")); }
    let backup = at(&lst(get(inp, "backups")), tail_idx(&s(get(inp, "data"))));
    if backup.is_none() { return reply("选择已过期，请重新开始缩容。".into(), back_kb("o:volumes")); }
    let backup = backup.unwrap();
    plan.insert("backup_id".into(), json!(id_of(&backup)));
    plan.insert("backup_name".into(), json!(name_of(&backup, "?")));
    plan.insert("backup_size".into(), json!(size_of(&backup)));
    plan.insert("backup_state".into(), json!(state_of(&backup, "").to_uppercase()));
    bootshrink_show(&json!({"plan": Value::Object(plan), "total": get(inp, "total").cloned().unwrap_or(Value::Null),
        "volumes": get(inp, "volumes").cloned().unwrap_or(Value::Null),
        "error_stage": get(inp, "error_stage").cloned().unwrap_or(Value::Null),
        "error_text": get(inp, "error_text").cloned().unwrap_or(Value::Null)}))
}
fn shrink_toggle(inp: &Value) -> Value {
    let mut plan = plan_of(inp);
    if plan.is_empty() { return reply("缩容计划已过期，请重新开始。".into(), back_kb("o:volumes")); }
    let cur = truthy(plan_get(&plan, "delete_backup"));
    plan.insert("delete_backup".into(), json!(!cur));
    bootshrink_show(&json!({"plan": Value::Object(plan), "total": get(inp, "total").cloned().unwrap_or(Value::Null),
        "volumes": get(inp, "volumes").cloned().unwrap_or(Value::Null),
        "error_stage": get(inp, "error_stage").cloned().unwrap_or(Value::Null),
        "error_text": get(inp, "error_text").cloned().unwrap_or(Value::Null)}))
}
fn shrink_runner(inp: &Value) -> Value {
    if !truthy(get(inp, "host_present")) && !truthy(get(inp, "host")) {
        return json!({"ok": true, "runner": null});
    }
    json!({"ok": true, "runner": {"command": s(get(inp, "command")),
        "timeout": get(inp, "timeout").cloned().unwrap_or(Value::Null), "host_present": true}})
}
fn shrink_execute(inp: &Value) -> Value {
    let plan = plan_of(inp);
    if stage(inp).as_deref() == Some("not_available") || truthy(get(inp, "import_error")) {
        return json!({"ok": false, "error": "后端模块 oci.boot_shrink 未就绪，无法缩容", "kind": "not_available"});
    }
    let delete_old = match plan_get(&plan, "delete_old") { None => true, Some(v) => truthy(Some(v)) };
    let port = parse_int(Some(&or_val(&[plan_get(&plan, "ssh_port"), get(inp, "ssh_port")], Value::Null)), Some(0)).unwrap_or(0);
    let args = json!({"instance": s(Some(&or_val(&[plan_get(&plan, "instance_id")], json!("")))),
        "new_volume": s(Some(&or_val(&[plan_get(&plan, "new_id")], json!("")))),
        "old_volume": s(Some(&or_val(&[plan_get(&plan, "old_id")], json!("")))),
        "backup": s(Some(&or_val(&[plan_get(&plan, "backup_id")], json!("")))),
        "helper": s(Some(&or_val(&[plan_get(&plan, "helper_id")], json!("")))),
        "runner_present": truthy(get(inp, "runner_present")),
        "new_size": parse_int(plan_get(&plan, "new_size"), Some(0)).unwrap_or(0),
        "delete_old": delete_old, "delete_backup": truthy(plan_get(&plan, "delete_backup")),
        "ssh_port": if port == 0 { Value::Null } else { json!(port) }});
    json!({"ok": true, "action": "shrink", "args": args, "result": dv(get(inp, "result"))})
}
fn shrink_thread(inp: &Value) -> Value {
    let plan = plan_of(inp);
    let name = s(Some(&or_val(&[plan_get(&plan, "instance_name"), plan_get(&plan, "name")], json!("?"))));
    let notify = json!({"group": "bootshrink", "token_present": truthy(get(inp, "token_present")),
                        "chat_present": truthy(get(inp, "chat"))});
    let st = stage(inp);
    let mk_notify = |title: &str, body: String| -> Value {
        let mut n = d(Some(&notify));
        n.insert("title".into(), json!(title));
        n.insert("body".into(), json!(body));
        Value::Object(n)
    };
    if !truthy(get(inp, "host_present")) && !truthy(get(inp, "host")) && st.is_none() {
        let body = format!("❌ 实例「{}」启动盘缩容失败：未开始（SSH 不可用）\n", name);
        return json!({"ok": true, "action": "failed", "logs": ["缩容失败：未开始（SSH 不可用）"],
            "notify": mk_notify("💾 启动盘缩容失败", body), "calls": ["notify", "discard"]});
    }
    if let Some(stv) = st {
        let exc0 = err_text(inp, "");
        let exc = if exc0.is_empty() { "缩容失败".to_string() } else { exc0 };
        let body = if stv == "not_available" {
            format!("❌ 实例「{}」启动盘缩容失败：{}\n未开始。", name, exc)
        } else if stv == "bootshrink" {
            let rolled = if truthy(get(inp, "rolled_back")) { "已换回旧盘。" }
                         else { "回滚未完成，请在控制台手动处理。" };
            format!("❌ 实例「{}」启动盘缩容失败：{}\n{}", name, exc, rolled)
        } else {
            let stage_txt = s(get(inp, "stage"));
            format!("❌ 实例「{}」启动盘缩容失败：{}\n{}", name, exc,
                    if stage_txt.is_empty() { String::new() } else { format!("阶段：{}。", stage_txt) })
        };
        return json!({"ok": true, "action": "failed", "logs": [format!("缩容失败：{}", exc)],
            "notify": mk_notify("💾 启动盘缩容失败", body),
            "calls": ["shrink", "notify", "discard"]});
    }
    let result = dv(get(inp, "result"));
    let new = s(Some(&or_val(&[result.get("new"), result.get("new_volume_id"), plan_get(&plan, "new_id")], json!(""))));
    let old = s(Some(&or_val(&[result.get("old"), result.get("old_volume_id"), plan_get(&plan, "old_id")], json!(""))));
    let target = parse_int(Some(&or_val(&[result.get("new_size"), result.get("target_gb"), plan_get(&plan, "new_size")], Value::Null)), Some(0)).unwrap_or(0);
    let deleted = truthy(result.get("deleted"));
    let delete_old = match plan_get(&plan, "delete_old") { None => true, Some(v) => truthy(Some(v)) };
    let note = if deleted { "已删除，额度已释放" }
               else if delete_old { "已拆下，自动删除失败，请手动删除" } else { "已保留" };
    let ip = s(Some(&or_val(&[result.get("ip"), get(inp, "public_ip")], json!(""))));
    let delete_backup = truthy(Some(&or_val(&[result.get("delete_backup"), plan_get(&plan, "delete_backup")], Value::Null)));
    let mut body = format!("✅ 实例「{}」启动盘缩容成功。\n新启动盘：…{}（{}GB）\n旧启动盘：…{}（{}）",
        name, tail4(&new), target, tail4(&old), note);
    if !ip.is_empty() { body += &format!("\n公网 IP：{}", ip); }
    body += if delete_backup { "\n备份：已按设置在开机验证通过后删除。" } else { "\n备份：已保留。" };
    json!({"ok": true, "action": "done",
        "logs": [format!("缩容成功：新盘 …{}（{}GB），旧盘 …{}（{}）。", tail4(&new), target, tail4(&old), note)],
        "notify": mk_notify("💾 启动盘缩容成功", body),
        "calls": ["shrink", "clear_cloud", "clear_quota", "notify", "discard"]})
}
fn selected_set(inp: &Value) -> Vec<i64> {
    match get(inp, "selected") {
        Some(Value::Array(a)) => {
            let mut out: Vec<i64> = a.iter()
                .map(|x| parse_int(Some(x), Some(-1)).unwrap_or(-1))
                .filter(|x| *x >= 0).collect();
            out.sort(); out.dedup(); out
        }
        _ => vec![],
    }
}
fn backup_ms_fmt(inp: &Value) -> Value {
    let backups = lst(get(inp, "backups"));
    let selected = selected_set(inp);
    let title = s(Some(&or_val(&[get(inp, "title")], json!("启动卷备份"))));
    json!({"ok": true, "text": format!("{}（共 {} 个，已选 {} 个）", title, backups.len(), selected.len()),
           "selected": selected})
}
fn ms_keyboard(backups: &[Value], selected: &[i64]) -> Value {
    let mut rows: Vec<Value> = backups.iter().enumerate().map(|(i, b)| {
        let mark = if selected.contains(&(i as i64)) { "☑️" } else { "☐" };
        json!([btn(&format!("{} {} · {}GB", mark, name_of(b, "?"), size_of(b)),
                   &format!("bb:mst:{}", i))])
    }).collect();
    if !selected.is_empty() {
        rows.push(json!([btn(&format!("🗑️ 删除所选（{}）", selected.len()), "bb:msdel")]));
    }
    rows.push(json!([btn("退出多选", "bb:mscancel")]));
    Value::Array(rows)
}
fn backup_ms(inp: &Value) -> Value {
    let backups = lst(get(inp, "backups"));
    if backups.is_empty() { return json!({"ok": true, "action": "answer", "text": "没有可删除的备份。"}); }
    let fmt = backup_ms_fmt(inp);
    json!({"ok": true, "action": "edit", "text": fmt.get("text").unwrap().clone(),
           "keyboard": ms_keyboard(&backups, &[]), "selected": []})
}
fn backup_mstoggle(inp: &Value) -> Value {
    let backups = lst(get(inp, "backups"));
    let idx = tail_idx(&s(get(inp, "data")));
    if idx < 0 { return json!({"ok": true, "action": "answer", "text": "参数错误，请重新选择。"}); }
    if idx as usize >= backups.len() {
        return json!({"ok": true, "action": "answer", "text": "选择已过期，请重新打开备份列表。"});
    }
    let mut selected = selected_set(inp);
    if selected.contains(&idx) { selected.retain(|x| *x != idx); }
    else { selected.push(idx); selected.sort(); }
    let fmt = backup_ms_fmt(&json!({"backups": backups, "selected": selected,
        "title": get(inp, "title").cloned().unwrap_or(Value::Null)}));
    json!({"ok": true, "action": "edit", "text": fmt.get("text").unwrap().clone(),
           "keyboard": ms_keyboard(&backups, &selected), "selected": selected})
}
fn backup_msdelete(inp: &Value) -> Value {
    let backups = lst(get(inp, "backups"));
    let selected = selected_set(inp);
    if selected.is_empty() { return json!({"ok": true, "action": "answer", "text": "还没选任何备份。"}); }
    let chosen: Vec<&Value> = selected.iter()
        .filter(|i| (**i as usize) < backups.len())
        .map(|i| &backups[*i as usize]).collect();
    if chosen.is_empty() {
        return json!({"ok": true, "action": "answer", "text": "所选备份已过期，请重新选择。"});
    }
    let names: Vec<String> = chosen.iter().map(|b| name_of(b, "?")).collect();
    let ids = chosen.iter().map(|b| id_of(b)).collect::<Vec<_>>().join(",");
    let text = format!("⚠️ 确认删除所选 {} 个备份？\n{}\n删除后无法恢复。",
        chosen.len(), names.iter().map(|n| format!("• {}", n)).collect::<Vec<_>>().join("\n"));
    reply_extra(text, confirm_kb("delbbsel", &ids),
        json!({"register": {"kind": "delbbsel", "target": ids, "names": names, "count": chosen.len()}}))
}
fn backup_mscancel(_inp: &Value) -> Value {
    json!({"ok": true, "action": "edit", "text": "已退出多选。",
           "keyboard": back_kb_t("bb:list", "返回备份列表"), "selected": []})
}
fn iam_cli(inp: &Value) -> Value {
    if stage(inp).as_deref() == Some("value") || truthy(get(inp, "validate_error")) {
        let e = err_text(inp, "");
        return json!({"ok": false, "error": if e.is_empty() { "配置校验失败".into() } else { e }});
    }
    json!({"ok": true, "client": {"profile": s(Some(&or_val(&[get(inp, "profile")], json!("DEFAULT")))),
           "region": s(Some(&or_val(&[get(inp, "region")], json!(""))))}})
}
fn iam_tenancy(inp: &Value) -> Value {
    json!({"ok": true, "tenancy": s(Some(&or_val(&[get(inp, "tenancy"), get(inp, "compartment")], json!("")))),
           "profile": s(Some(&or_val(&[get(inp, "profile")], json!(""))))})
}
fn auth_rows(auth: &Value) -> Vec<Value> {
    let a = d(Some(auth)); let mut rows = vec![];
    let flag = |k: &str, default: bool| match a.get(k) { None => default, Some(v) => truthy(Some(v)) };
    if flag("create_user", true) { rows.push(json!([btn("➕ 创建普通用户", "u:adduser")])); }
    if flag("create_admin", false) { rows.push(json!([btn("👑 创建管理员", "u:addadmin")])); }
    if flag("create_low", false) { rows.push(json!([btn("🔑 创建低权用户", "u:addlowpriv")])); }
    if flag("create_bot", false) { rows.push(json!([btn("🤖 创建 Bot 用户", "u:botuser")])); }
    if flag("delete_group", false) { rows.push(json!([btn("🗑️ 删除组", "u:groups")])); }
    if flag("delete_policy", false) { rows.push(json!([btn("🗑️ 删除 Policy", "u:policies")])); }
    rows
}
fn denied(inp: &Value) -> bool {
    truthy(get(inp, "denied")) || matches!(stage(inp).as_deref(), Some("auth") | Some("protected"))
}
fn denied_reply(inp: &Value) -> Value {
    let e = err_text(inp, "");
    reply(format!("❌ {}", if e.is_empty() { "当前账号没有该操作权限。".into() } else { e }),
          back_kb_t("u:list", "返回云账户"))
}
fn handle_users(inp: &Value) -> Value {
    if denied(inp) {
        let e = err_text(inp, "");
        return reply(format!("❌ {}", if e.is_empty() { "当前账号没有管理 IAM 用户的权限。".into() } else { e }),
                     back_kb("o:menu"));
    }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb("o:menu")); }
    let users = lst(get(inp, "users"));
    let visible = match get(inp, "visible") {
        Some(Value::Array(_)) => lst(get(inp, "visible")), _ => users };
    let hidden = parse_int(get(inp, "hidden"), Some(0)).unwrap_or(0);
    let mut rows: Vec<Value> = visible.iter().enumerate().map(|(i, u)|
        json!([btn(&format!("👤 {}", name_of(u, "?")), &format!("u:detail:{}", i))])).collect();
    rows.extend(auth_rows(&dv(get(inp, "auth"))));
    rows.push(json!([btn("返回 Oracle 菜单", "o:menu")]));
    let note = hidden_note(&json!({"hidden": hidden,
        "may": get(inp, "may").cloned().unwrap_or(Value::Null)}));
    let note = s(note.get("text"));
    let mut text = format!("👥 云账户（{} 个用户）：\n\n点下面按钮查看详情或操作。", visible.len());
    if !note.is_empty() { text += &format!("\n{}", note); }
    reply_extra(text, Value::Array(rows),
        json!({"store": {"users": visible, "profile": s(get(inp, "profile")), "region": s(get(inp, "region"))}}))
}
fn resolve_user(inp: &Value) -> Value {
    if let Some(sp) = get(inp, "stored_profile") {
        if !sp.is_null() && s(Some(sp)) != s(get(inp, "current_profile")) {
            return json!({"ok": true, "user": null});
        }
    }
    if let Some(sr) = get(inp, "stored_region") {
        if !sr.is_null() && s(Some(sr)) != s(get(inp, "current_region")) {
            return json!({"ok": true, "user": null});
        }
    }
    let idx = parse_int(get(inp, "idx"), Some(-1)).unwrap_or(-1);
    json!({"ok": true, "user": at(&lst(get(inp, "users")), idx).unwrap_or(Value::Null)})
}
fn current_api_user(inp: &Value) -> Value {
    let uid = s(get(inp, "user_id"));
    let current = get(inp, "current");
    json!({"ok": true, "current": !uid.is_empty() && current.is_some()
           && !current.unwrap().is_null() && uid == s(current)})
}
fn current_api_key(inp: &Value) -> Value {
    let uid = s(get(inp, "user_id"));
    let fp = s(get(inp, "fingerprint")).trim().to_lowercase();
    if uid.is_empty() || fp.is_empty() { return json!({"ok": true, "current": false}); }
    let cur = current_api_user(&json!({"user_id": uid,
        "current": get(inp, "current_user").cloned().unwrap_or(Value::Null)}));
    if !truthy(cur.get("current")) { return json!({"ok": true, "current": false}); }
    json!({"ok": true, "current": fp == s(get(inp, "current_fp")).trim().to_lowercase()})
}
fn iam_caller(inp: &Value) -> Value {
    json!({"ok": true, "caller": s(Some(&or_val(&[get(inp, "profile_user"), get(inp, "caller")], json!(""))))})
}
fn caller_manage(inp: &Value) -> Value {
    json!({"ok": true, "may": truthy(get(inp, "may")), "caller": s(get(inp, "caller"))})
}
fn hidden_note(inp: &Value) -> Value {
    let hidden = parse_int(get(inp, "hidden"), Some(0)).unwrap_or(0);
    if hidden == 0 { return json!({"ok": true, "text": ""}); }
    if truthy(get(inp, "may")) {
        json!({"ok": true, "text": format!("（另有 {} 个受保护账号已隐藏）", hidden)})
    } else {
        json!({"ok": true, "text": "（部分受保护账号已隐藏）"})
    }
}
fn iam_authorize(inp: &Value) -> Value {
    match stage(inp).as_deref() {
        Some("protected") => json!({"ok": false,
            "error": "受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作。"}),
        Some("auth") => {
            let e = err_text(inp, "");
            json!({"ok": false, "error": if e.is_empty() { "当前账号没有该操作权限。".into() } else { e }})
        }
        Some(_) => {
            let e = err_text(inp, "");
            json!({"ok": false, "error": if e.is_empty() { "授权校验失败".into() } else { e }})
        }
        None => json!({"ok": true, "error": null}),
    }
}
fn admin_capability(inp: &Value) -> Value {
    let cap = get(inp, "capability");
    let is_admin = match cap {
        Some(Value::Object(_)) => truthy(d(cap).get("is_admin")),
        _ => truthy(cap),
    };
    if stage(inp).is_some() || !is_admin {
        json!({"ok": false, "error": "该操作需要管理员 profile（Administrators 组成员，或受保护的高级管理员账号）。"})
    } else { json!({"ok": true, "error": null}) }
}
fn protected_target(inp: &Value) -> Value {
    json!({"ok": true, "protected": truthy(get(inp, "protected")), "user_id": s(get(inp, "user_id"))})
}
fn hidden_caller(inp: &Value) -> Value {
    if !truthy(get(inp, "protected")) { return json!({"ok": true, "hidden": false}); }
    json!({"ok": true, "hidden": !truthy(get(inp, "may"))})
}
fn protected_text(inp: &Value) -> Value {
    json!({"ok": true, "text": format!("❌ 不能操作受保护的高级管理员账号「{}」：请在 OCI 控制台操作。",
        s(Some(&or_val(&[get(inp, "name")], json!("?")))))})
}
fn user_detail(inp: &Value) -> Value {
    let user = dv(get(inp, "user"));
    let mut lines = vec![
        format!("👤 {}", name_of(&user, "?")),
        format!("邮箱：{}", s(Some(&or_val(&[user.get("email")], json!("无邮箱"))))),
        format!("状态：{}", state_of(&user, "?")),
    ];
    if truthy(user.get("description")) {
        lines.push(format!("描述：{}", s(user.get("description"))));
    }
    let created = trunc(&created_of(&user), 19).replace('T', " ");
    if !created.is_empty() { lines.push(format!("创建时间：{}", created)); }
    json!({"ok": true, "text": lines.join("\n")})
}
fn user_keyboard(inp: &Value) -> Value {
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    json!({"ok": true, "keyboard": [
        [btn("✏️ 改描述", &format!("u:desc:{}", idx)), btn("✉️ 改邮箱", &format!("u:email:{}", idx))],
        [btn("🔑 API Key", &format!("u:keys:{}", idx)), btn("➕ 添加 Key", &format!("u:addkey:{}", idx))],
        [btn("📤 上传公钥", &format!("u:upload:{}", idx)), btn("🔄 重置密码", &format!("u:reset:{}", idx))],
        [btn("➖ 移出组", &format!("u:rmgroup:{}", idx)), btn("🗑️ 删除用户", &format!("u:del:{}", idx))],
        [btn("返回云账户", "u:list")],
    ]})
}
fn user_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else { "" };
    let idx = if parts.len() > 2 { parse_int(Some(&json!(parts[2])), Some(-1)).unwrap_or(-1) } else { -1 };
    let is_denied = denied(inp);
    if action == "list" { return json!({"ok": true, "action": "handle_users"}); }
    if action == "groups" || action == "policies" {
        return json!({"ok": true, "action": format!("iam_{}", action)});
    }
    let prompt = match action {
        "adduser" => Some(("create_user", "请输入新用户名与邮箱（空格分隔）：")),
        "addadmin" => Some(("create_admin", "请输入新管理员用户名与邮箱（空格分隔）：")),
        "addlowpriv" => Some(("create_low", "请输入新低权用户名与邮箱（空格分隔）：")),
        _ => None,
    };
    if let Some((kind, text)) = prompt {
        if is_denied { return denied_reply(inp); }
        return reply_extra(text.into(), json!([[btn("❌ 取消", "x")]]),
                           json!({"pending": {"kind": kind}}));
    }
    if action == "botuser" {
        if is_denied { return denied_reply(inp); }
        return reply_extra("确认创建 Bot API 用户？".into(), confirm_kb("createbotuser", "0"),
            json!({"register": {"kind": "createbotuser", "target": "0"}}));
    }
    let user = get(inp, "user");
    if !truthy(user) {
        return reply("该用户不存在，请重新打开云账户。".into(), back_kb_t("u:list", "返回云账户"));
    }
    if truthy(get(inp, "hidden")) {
        return reply("🔒 该账号受保护，只有高级管理员可见。".into(), back_kb_t("u:list", "返回云账户"));
    }
    let userv = user.unwrap().clone();
    let name = name_of(&userv, "?");
    match action {
        "detail" => {
            let detail = user_detail(&json!({"user": userv}));
            let kb = user_keyboard(&json!({"idx": idx}));
            reply(s(detail.get("text")), kb.get("keyboard").unwrap().clone())
        }
        "desc" | "email" => {
            if is_denied { return denied_reply(inp); }
            let kind = if action == "desc" { "user_desc" } else { "user_email" };
            let text = if action == "desc" {
                format!("请输入「{}」的新描述（最长 {} 字符）：", name, MAX_DESCRIPTION_LEN)
            } else { format!("请输入「{}」的新邮箱：", name) };
            reply_extra(text, json!([[btn("❌ 取消", "x")]]),
                        json!({"pending": {"kind": kind, "idx": idx}}))
        }
        "keys" => json!({"ok": true, "action": "user_keys", "idx": idx}),
        "addkey" | "upload" | "reset" => {
            if is_denied { return denied_reply(inp); }
            if action == "reset" {
                reply_extra(format!("确认重置「{}」的控制台密码？临时密码只显示一次。", name),
                    confirm_kb("resetpwd", &idx.to_string()),
                    json!({"register": {"kind": "resetpwd", "target": idx.to_string()}}))
            } else if action == "addkey" {
                reply_extra(format!("确认给「{}」新增 API Key？私钥只显示一次。", name),
                    confirm_kb("createapikey", &idx.to_string()),
                    json!({"register": {"kind": "createapikey", "target": idx.to_string()}}))
            } else {
                reply_extra(format!("请粘贴「{}」的 RSA 公钥（PEM 格式）：", name),
                    json!([[btn("❌ 取消", "x")]]),
                    json!({"pending": {"kind": "upload_key", "idx": idx}}))
            }
        }
        "rmgroup" => json!({"ok": true, "action": "rmgroup_list", "idx": idx}),
        "del" => {
            if is_denied { return denied_reply(inp); }
            reply_extra(format!("⚠️ 确认删除用户「{}」？删除后无法恢复。", name),
                confirm_kb("deluser", &id_of(&userv)),
                json!({"register": {"kind": "deluser", "target": id_of(&userv)}}))
        }
        _ => reply("未知操作，请重新打开云账户。".into(), back_kb_t("u:list", "返回云账户")),
    }
}
fn user_keys(inp: &Value) -> Value {
    let user = dv(get(inp, "user"));
    let name = name_of(&user, "?");
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    if truthy(get(inp, "hidden")) {
        return reply("🔒 受保护的高级管理员账号的 API Key 只有高级管理员可见。".into(),
                     back_kb_t("u:list", "返回云账户"));
    }
    if denied(inp) { return denied_reply(inp); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb_t("u:list", "返回云账户")); }
    let keys = lst(get(inp, "keys"));
    let store = json!({"keys": keys, "user": user, "profile": s(get(inp, "profile")),
                       "region": s(get(inp, "region"))});
    if keys.is_empty() {
        return reply_extra(format!("「{}」还没有 API Key。", name),
            json!([[btn("返回详情", &format!("u:detail:{}", idx))], [btn("返回云账户", "u:list")]]),
            json!({"store": store}));
    }
    let mut lines = vec![format!("🔑 「{}」的 API Key（{} 个）：", name, keys.len()), String::new()];
    let mut rows: Vec<Value> = vec![];
    for (i, k) in keys.iter().enumerate() {
        let km = d(Some(k));
        let fp = s(Some(&or_val(&[km.get("fingerprint")], json!(""))));
        lines.push(format!("• {} · {} · {}", fp, state_of(k, "?"), trunc(&created_of(k), 10)));
        rows.push(json!([btn(&format!("🗑️ {}…", trunc(&fp, 11)), &format!("u:keydel:{}", i))]));
    }
    lines.push(String::new());
    lines.push("点下面按钮删除对应 Key。".into());
    rows.push(json!([btn("返回详情", &format!("u:detail:{}", idx))]));
    rows.push(json!([btn("返回云账户", "u:list")]));
    reply_extra(lines.join("\n"), Value::Array(rows), json!({"store": store}))
}
fn iam_named_list(inp: &Value, kind: &str) -> Value {
    let label = if kind == "groups" { "组" } else { "Policy" };
    if denied(inp) { return denied_reply(inp); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb_t("u:list", "返回云账户")); }
    let items = lst(get(inp, kind));
    let mut store = Map::new();
    store.insert(kind.into(), json!(items));
    store.insert("profile".into(), json!(s(get(inp, "profile"))));
    store.insert("region".into(), json!(s(get(inp, "region"))));
    if items.is_empty() {
        return reply_extra(format!("该租户下没有{}。", label),
            back_kb_t("u:list", "返回云账户"), json!({"store": Value::Object(store)}));
    }
    let prefix = if kind == "groups" { "gdel" } else { "pdel" };
    let mut rows: Vec<Value> = items.iter().enumerate().map(|(i, it)|
        json!([btn(&format!("🗑️ {}", name_of(it, "?")), &format!("u:{}:{}", prefix, i))])).collect();
    rows.push(json!([btn("返回云账户", "u:list")]));
    let mut lines = vec![format!("🗑️ 选择要删除的{}（{} 个）：", label, items.len()), String::new()];
    for (i, it) in items.iter().enumerate() {
        lines.push(format!("{}. {}", i + 1, name_of(it, "?")));
    }
    lines.push(String::new());
    lines.push(format!("⚠️ 删除{}前请确认没有用户/资源仍在依赖它。", label));
    reply_extra(lines.join("\n"), Value::Array(rows), json!({"store": Value::Object(store)}))
}
fn iam_groups(inp: &Value) -> Value { iam_named_list(inp, "groups") }
fn iam_policies(inp: &Value) -> Value { iam_named_list(inp, "policies") }
fn named_delete(inp: &Value, kind: &str) -> Value {
    let label = if kind == "groups" { "组" } else { "Policy" };
    let items = lst(get(inp, kind));
    let idx = parse_int(get(inp, "idx"), Some(-1)).unwrap_or(-1);
    let mismatch = |stored: Option<&Value>, current: Option<&Value>| -> bool {
        match stored { Some(v) if !v.is_null() => s(Some(v)) != s(current), _ => false }
    };
    if mismatch(get(inp, "stored_profile"), get(inp, "current_profile"))
        || mismatch(get(inp, "stored_region"), get(inp, "current_region")) {
        return reply("列表属于其他账号，请重新打开云账户。".into(), back_kb_t("u:list", "返回云账户"));
    }
    let item = at(&items, idx);
    if item.is_none() {
        return reply(format!("该{}不存在，请重新打开列表。", label), back_kb_t("u:list", "返回云账户"));
    }
    if denied(inp) { return denied_reply(inp); }
    let item = item.unwrap();
    let name = name_of(&item, "?");
    if kind == "groups" && name == "Administrators" {
        return reply("Administrators 组不能删除。".into(), back_kb_t("u:list", "返回云账户"));
    }
    let confirm_kind = if kind == "groups" { "delgroup" } else { "delpolicy" };
    reply_extra(format!("⚠️ 确认删除{}「{}」？删除后无法恢复。", label, name),
        confirm_kb(confirm_kind, &id_of(&item)),
        json!({"register": {"kind": confirm_kind, "target": id_of(&item)}}))
}
fn group_delete(inp: &Value) -> Value { named_delete(inp, "groups") }
fn policy_delete(inp: &Value) -> Value { named_delete(inp, "policies") }
fn rmgroup_list(inp: &Value) -> Value {
    let user = dv(get(inp, "user"));
    let name = name_of(&user, "?");
    let idx = parse_int(get(inp, "idx"), Some(0)).unwrap_or(0);
    if truthy(get(inp, "protected")) {
        let t = protected_text(&json!({"name": name}));
        return reply(s(t.get("text")), back_kb_t("u:list", "返回云账户"));
    }
    if denied(inp) { return denied_reply(inp); }
    if stage(inp).is_some() { return reply(fmt_error(inp), back_kb_t("u:list", "返回云账户")); }
    let groups = lst(get(inp, "groups"));
    let store = json!({"groups": groups, "user_id": id_of(&user), "user_name": name, "idx": idx,
                       "profile": s(get(inp, "profile")), "region": s(get(inp, "region"))});
    if groups.is_empty() {
        return reply_extra(format!("「{}」不在任何组里。", name),
            json!([[btn("返回详情", &format!("u:detail:{}", idx))]]), json!({"store": store}));
    }
    let mut rows: Vec<Value> = groups.iter().enumerate().map(|(i, g)|
        json!([btn(&format!("➖ {}", name_of(g, "?")), &format!("u:rmg:{}", i))])).collect();
    rows.push(json!([btn("返回详情", &format!("u:detail:{}", idx))]));
    reply_extra(format!("选择要把「{}」移出的组：\n\n⚠️ 移出 Administrators 组会立刻失去管理员权限。", name),
        Value::Array(rows), json!({"store": store}))
}
fn rmgroup_pick(inp: &Value) -> Value {
    let gidx = parse_int(get(inp, "gidx"), Some(-1)).unwrap_or(-1);
    let target = dv(get(inp, "target"));
    let mismatch = |stored: Option<&Value>, current: Option<&Value>| -> bool {
        match stored { Some(v) if !v.is_null() => s(Some(v)) != s(current), _ => false }
    };
    if mismatch(target.get("profile"), get(inp, "current_profile"))
        || mismatch(target.get("region"), get(inp, "current_region")) {
        return reply("列表属于其他账号，请重新打开云账户。".into(), back_kb_t("u:list", "返回云账户"));
    }
    let group = at(&lst(get(inp, "groups")), gidx);
    if group.is_none() || id_of(group.as_ref().unwrap()).is_empty() {
        return reply("选择已过期，请重新打开移出组列表。".into(), back_kb_t("u:list", "返回云账户"));
    }
    let group = group.unwrap();
    let name = s(Some(&or_val(&[target.get("user_name"), get(inp, "user_name")], json!("?"))));
    if truthy(get(inp, "protected")) {
        let t = protected_text(&json!({"name": name}));
        return reply(s(t.get("text")), back_kb_t("u:list", "返回云账户"));
    }
    if denied(inp) { return denied_reply(inp); }
    let gname = name_of(&group, "");
    if gname == "Administrators" && truthy(get(inp, "current_user")) {
        return reply("不能把当前账号正在使用的 API 用户移出 Administrators 组，移出后机器人会立刻失联。请先换账号或换 API 密钥。".into(),
                     back_kb_t("u:list", "返回云账户"));
    }
    if stage(inp).as_deref() == Some("other") || truthy(get(inp, "last_admin")) {
        return reply("不能移出：它是租户里最后一个管理员，移出后整个租户就没人能管了。请先把另一个用户加进 Administrators 组。".into(),
                     back_kb_t("u:list", "返回云账户"));
    }
    reply_extra(format!("⚠️ 确认把「{}」移出组「{}」？", name, gname),
        confirm_kb("rmgroup", &id_of(&group)),
        json!({"register": {"kind": "rmgroup", "target": id_of(&group)}}))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "bootswap_handler" => bootswap_handler(inp),
        "bootswap_callback" => bootswap_callback(inp),
        "bootswap_thread" => bootswap_thread(inp),
        "bootshrink_get" => bootshrink_get(inp),
        "bootshrink_fmt" => bootshrink_fmt(inp),
        "bootshrink_keyboard" => bootshrink_keyboard(inp),
        "bootshrink_show" => bootshrink_show(inp),
        "shrink_start" => shrink_start(inp),
        "shrink_pick_instance" => shrink_pick_instance(inp),
        "shrink_pick_helper" => shrink_pick_helper(inp),
        "shrink_pick_newvol" => shrink_pick_newvol(inp),
        "shrink_pick_backup" => shrink_pick_backup(inp),
        "shrink_toggle" => shrink_toggle(inp),
        "shrink_runner" => shrink_runner(inp),
        "shrink_execute" => shrink_execute(inp),
        "shrink_thread" => shrink_thread(inp),
        "backup_ms_fmt" => backup_ms_fmt(inp),
        "backup_ms" => backup_ms(inp),
        "backup_mstoggle" => backup_mstoggle(inp),
        "backup_msdelete" => backup_msdelete(inp),
        "backup_mscancel" => backup_mscancel(inp),
        "iam_cli" => iam_cli(inp),
        "iam_tenancy" => iam_tenancy(inp),
        "handle_users" => handle_users(inp),
        "resolve_user" => resolve_user(inp),
        "current_api_user" => current_api_user(inp),
        "current_api_key" => current_api_key(inp),
        "iam_caller" => iam_caller(inp),
        "caller_manage" => caller_manage(inp),
        "hidden_note" => hidden_note(inp),
        "iam_authorize" => iam_authorize(inp),
        "admin_capability" => admin_capability(inp),
        "protected_target" => protected_target(inp),
        "hidden_caller" => hidden_caller(inp),
        "protected_text" => protected_text(inp),
        "user_detail" => user_detail(inp),
        "user_keyboard" => user_keyboard(inp),
        "user_callback" => user_callback(inp),
        "user_keys" => user_keys(inp),
        "iam_groups" => iam_groups(inp),
        "iam_policies" => iam_policies(inp),
        "group_delete" => group_delete(inp),
        "policy_delete" => policy_delete(inp),
        "rmgroup_list" => rmgroup_list(inp),
        "rmgroup_pick" => rmgroup_pick(inp),
        _ => return None,
    })
}
fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().read_to_string(&mut buf);
    if buf.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&buf);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json", "message": "invalid json"}})),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version", "message": "schema_version must be 1"}}))
            } else {
                let op = s(v.get("op"));
                let inp = dv(v.get("input"));
                match dispatch(&op, &inp) {
                    Some(result) => (0, json!({"ok": true, "result": result})),
                    None => (1, json!({"ok": false, "error": {"code": "unknown_op", "message": op}})),
                }
            }
        }
    };
    println!("{}", out.to_string());
    std::process::exit(code);
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn swap_empty() {
        let r = bootswap_handler(&json!({}));
        assert_eq!(r.get("ok"), Some(&json!(true)));
    }
    #[test]
    fn ms_toggle() {
        let r = backup_mstoggle(&json!({"data": "bb:mst:0",
            "backups": [{"id": "b1", "name": "a", "size_gb": 47}], "selected": []}));
        assert_eq!(r.get("selected"), Some(&json!([0])));
    }
    #[test]
    fn current_key() {
        let r = current_api_key(&json!({"user_id": "u1", "fingerprint": " AA ",
            "current_user": "u1", "current_fp": "aa"}));
        assert_eq!(r.get("current"), Some(&json!(true)));
    }
    #[test]
    fn dispatch_unknown() { assert!(dispatch("nope", &json!({})).is_none()); }
}
