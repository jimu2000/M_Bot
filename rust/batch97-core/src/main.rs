// Batch97 pure logic core: handlers_extra last4 object storage / firewall /
// security guard (VERSION 3.52, zh). Python spec mirror; shadow pool only.
// stdin/stdout JSON, schema_version=1. No network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

type Obj = Map<String, Value>;

fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => {
            if let Some(f) = n.as_f64() {
                if n.is_f64() && f == f.trunc() && f.abs() < 1e15 {
                    return format!("{:.1}", f);
                }
            }
            n.to_string()
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d<'a>(v: Option<&'a Value>) -> Option<&'a Obj> {
    match v { Some(Value::Object(o)) => Some(o), _ => None }
}
fn lst<'a>(v: Option<&'a Value>) -> Vec<&'a Value> {
    match v { Some(Value::Array(a)) => a.iter().collect(), _ => Vec::new() }
}
fn get<'a>(o: Option<&'a Obj>, k: &str) -> Option<&'a Value> { o.and_then(|m| m.get(k)) }
fn or_v<'a>(vals: &[Option<&'a Value>]) -> Option<&'a Value> {
    for v in vals { if truthy(*v) { return *v; } }
    None
}
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    match or_v(vals) { Some(v) => s(Some(v)), None => default.to_string() }
}
fn num(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(t)) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn name_of(item: Option<&Obj>) -> String {
    or_s(&[get(item, "name"), get(item, "display_name")], "?")
}
fn err_stage(inp: &Obj) -> Option<String> {
    match inp.get("error_stage") {
        Some(Value::String(t)) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn err_text(inp: &Obj) -> String { or_s(&[inp.get("error_text"), inp.get("error")], "") }
fn has_error(inp: &Obj) -> bool { err_stage(inp).is_some() || truthy(inp.get("error")) }
fn fmt_error(inp: &Obj, default: &str) -> String {
    let t = err_text(inp);
    format!("❌ {}", if t.is_empty() { default.to_string() } else { t })
}
fn btn(text: String, cb: String) -> Value { json!({"text": text, "callback_data": cb}) }
fn back_row(cb: &str, label: &str) -> Value { json!([btn(label.into(), cb.into())]) }
fn ret(action: &str, text: String, keyboard: Vec<Value>, calls: Vec<Value>,
       logs: Vec<String>, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!(action));
    o.insert("text".into(), json!(text));
    o.insert("keyboard".into(), json!(keyboard));
    o.insert("calls".into(), json!(calls));
    o.insert("logs".into(), json!(logs));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn parse_idx(raw: &str) -> Option<i64> { raw.trim().parse::<i64>().ok() }
fn py_item<'a>(items: &[&'a Value], idx: Option<i64>) -> Option<&'a Value> {
    let i = idx?;
    let len = items.len() as i64;
    if i < -len || i >= len { return None; }
    Some(items[if i < 0 { (len + i) as usize } else { i as usize }])
}
fn strict_item<'a>(items: &[&'a Value], idx: Option<i64>) -> Option<&'a Value> {
    let i = idx?;
    if i < 0 || i >= items.len() as i64 { return None; }
    Some(items[i as usize])
}
fn public_ip(inst: Option<&Obj>) -> String {
    or_s(&[get(inst, "public-ip"), get(inst, "public_ip")], "")
}
fn state_of(inst: Option<&Obj>) -> String {
    or_s(&[get(inst, "state"), get(inst, "lifecycle_state")], "?")
}
fn running<'a>(inp: &'a Obj) -> Vec<&'a Value> {
    lst(inp.get("instances")).into_iter()
        .filter(|i| state_of(d(Some(i))).to_uppercase() == "RUNNING").collect()
}
fn cloned_list(items: &[&Value]) -> Value {
    json!(items.iter().map(|v| (*v).clone()).collect::<Vec<_>>())
}
fn head_chars(t: &str, n: usize) -> String { t.chars().take(n).collect() }
fn tail_chars(t: &str, n: usize) -> String {
    let c: Vec<char> = t.chars().collect();
    let start = c.len().saturating_sub(n);
    c[start..].iter().collect()
}

const SERVICES: [(&str, &str); 2] = [("mbot-web", "WEB 面板"), ("mbot-bot", "机器人")];
const FW_KINDS: [(&str, &str); 4] = [
    ("browser", "浏览器当前 IP"), ("all", "全网 0.0.0.0/0"),
    ("server", "服务器出口 IP"), ("custom", "自定义 CIDR")];
fn fw_label(kind: &str) -> Option<&'static str> {
    FW_KINDS.iter().find(|(k, _)| *k == kind).map(|(_, v)| *v)
}

fn rule_port(rule: Option<&Obj>) -> Option<(i64, i64)> {
    let tcp = d(or_v(&[get(rule, "tcp-options"), get(rule, "tcp_options")]));
    let rng = d(or_v(&[get(tcp, "destination-port-range"),
                       get(tcp, "destination_port_range")]));
    let lo = num(get(rng, "min"))?;
    let hi = num(get(rng, "max"))?;
    Some((lo as i64, hi as i64))
}
fn add_ingress_rule(inp: &Obj) -> Value {
    let mut current = d(inp.get("current"));
    if let Some(inner) = d(get(current, "data")) { current = Some(inner); }
    let mut rules: Vec<Value> = lst(or_v(&[
        get(current, "ingress-security-rules"),
        get(current, "ingress_security_rules")]))
        .iter().map(|v| (*v).clone()).collect();
    let source = or_s(&[inp.get("source")], "0.0.0.0/0");
    let port_n = num(inp.get("port"));
    let valid = port_n.map(|p| p == p.trunc() && (1.0..=65535.0).contains(&p))
        .unwrap_or(false);
    if !valid {
        return ret("add_ingress_rule", "❌ 端口不正确。".into(), vec![], vec![],
                   vec![], vec![("added", json!(false)), ("rules", json!(rules))]);
    }
    let port = port_n.unwrap() as i64;
    for rule in &rules {
        let r = d(Some(rule));
        if s(get(r, "source")) != source { continue; }
        if s(get(r, "protocol")) != "6" { continue; }
        if rule_port(r) == Some((port, port)) {
            return ret("add_ingress_rule",
                       format!("✅ 规则已存在：TCP {} ← {}", port, source),
                       vec![], vec![], vec![],
                       vec![("added", json!(false)), ("already", json!(true)),
                            ("rules", json!(rules))]);
        }
    }
    rules.push(json!({"source": source, "protocol": "6", "is-stateless": false,
        "tcp-options": {"destination-port-range": {"min": port, "max": port}}}));
    let payload = json!({"ingress-security-rules": rules});
    let calls = vec![json!({"step": "update_security_list",
        "security_list_id": inp.get("security_list_id").cloned().unwrap_or(Value::Null),
        "json": payload, "force": true})];
    ret("add_ingress_rule", format!("✅ 已添加规则：TCP {} ← {}", port, source),
        vec![], calls, vec![],
        vec![("added", json!(true)), ("already", json!(false)),
             ("rules", payload["ingress-security-rules"].clone()),
             ("update", payload)])
}

fn fmt_bucket_list(inp: &Obj) -> Value {
    let buckets = lst(inp.get("buckets"));
    if buckets.is_empty() {
        return ret("fmt_bucket_list", "🪣 还没有对象存储桶，可在面板创建。".into(),
                   vec![], vec![], vec![], vec![]);
    }
    let mut lines = vec![format!("🪣 对象存储桶（{} 个）", buckets.len())];
    for b in &buckets {
        let b = d(Some(b));
        let created = head_chars(&s(or_v(&[get(b, "created"),
            get(b, "time-created")])), 10);
        let tier = or_s(&[get(b, "tier"), get(b, "storage-tier")], "");
        let extra: Vec<String> = [created, tier].into_iter()
            .filter(|x| !x.is_empty()).collect();
        let mut line = format!("• {}", name_of(b));
        if !extra.is_empty() { line += &format!("（{}）", extra.join(" ")); }
        lines.push(line);
    }
    lines.push("点下方按钮查看对象或删除桶。".into());
    ret("fmt_bucket_list", lines.join("\n"), vec![], vec![], vec![], vec![])
}
fn size_str(v: Option<&Value>) -> String {
    match num(v) {
        None => "0".into(),
        Some(f) if f == 0.0 => "0".into(),
        Some(f) => {
            let is_float = matches!(v, Some(Value::Number(n)) if n.is_f64());
            if is_float && f == f.trunc() && f.abs() < 1e15 {
                format!("{:.1}", f)
            } else if f == f.trunc() && f.abs() < 1e15 {
                format!("{}", f as i64)
            } else { format!("{}", f) }
        }
    }
}
fn fmt_object_list(inp: &Obj) -> Value {
    let bucket = d(inp.get("bucket"));
    let objects = lst(inp.get("objects"));
    let bname = name_of(bucket);
    if objects.is_empty() {
        return ret("fmt_object_list", format!("🪣 {} 里还没有对象。", bname),
                   vec![], vec![], vec![], vec![]);
    }
    let mut total = 0.0f64;
    let mut any_float = false;
    for o in &objects {
        let sz = get(d(Some(o)), "size");
        if matches!(sz, Some(Value::Number(n)) if n.is_f64()) { any_float = true; }
        total += num(sz).unwrap_or(0.0);
    }
    let total_s = if any_float && total == total.trunc() && total.abs() < 1e15 {
        format!("{:.1}", total)
    } else if total == total.trunc() && total.abs() < 1e15 {
        format!("{}", total as i64)
    } else { format!("{}", total) };
    let mut lines = vec![format!("🪣 {}（{} 个对象，共 {} B）",
                                  bname, objects.len(), total_s)];
    for o in &objects {
        let o = d(Some(o));
        lines.push(format!("• {}（{} B）", name_of(o), size_str(get(o, "size"))));
    }
    lines.push("点下方按钮删除对象。".into());
    ret("fmt_object_list", lines.join("\n"), vec![], vec![], vec![], vec![])
}
fn fmt_plan_list(inp: &Obj) -> Value {
    let plans = lst(inp.get("plans"));
    if plans.is_empty() {
        return ret("fmt_plan_list", "⏰ 还没有定时开机计划，可在面板任务页创建。".into(),
                   vec![], vec![], vec![], vec![]);
    }
    let mut lines = vec![format!("⏰ 定时开机计划（{} 个）", plans.len())];
    for p in &plans {
        let p = d(Some(p));
        let mut shape = or_s(&[get(p, "shape")], "?");
        if let Some(rest) = shape.strip_prefix("VM.Standard.") {
            shape = rest.to_string();
        }
        let mark = if truthy(get(p, "enabled")) { "✅" } else { "⏸️" };
        let mem = or_s(&[get(p, "memory_gb"), get(p, "memory"),
                         get(p, "memoryInGBs")], "?");
        lines.push(format!("{} {} {} cron {} {} 核 / {} GB", mark,
            or_s(&[get(p, "id")], "?"), shape,
            or_s(&[get(p, "cron")], "?"),
            or_s(&[get(p, "ocpus")], "?"), mem));
    }
    lines.push("点下方按钮启用/停用或删除计划。".into());
    ret("fmt_plan_list", lines.join("\n"), vec![], vec![], vec![], vec![])
}
fn status_of(inp: &Obj, svc_id: &str) -> String {
    match inp.get("statuses") {
        Some(Value::Object(o)) => {
            let v = o.get(svc_id);
            or_s(&[get(d(v), "state"),
                   match v { Some(Value::String(_)) => v, _ => None }], "unknown")
        }
        Some(Value::Array(_)) => {
            for item in lst(inp.get("statuses")) {
                let item = d(Some(item));
                if or_s(&[get(item, "id"), get(item, "name")], "") == svc_id {
                    return or_s(&[get(item, "state")], "unknown");
                }
            }
            "unknown".into()
        }
        _ => "unknown".into(),
    }
}
fn fmt_client_status(inp: &Obj) -> Value {
    let mut lines = vec!["🧩 客户端服务状态".to_string()];
    for (id, label) in SERVICES {
        let state = status_of(inp, id);
        let mark = if state == "active" { "✅" } else { "❌" };
        lines.push(format!("{} {}：{}", mark, label, state));
    }
    lines.push("点下方按钮重启服务。".into());
    ret("fmt_client_status", lines.join("\n"), vec![], vec![], vec![], vec![])
}

fn bucket_keyboard(inp: &Obj) -> Value {
    let mut rows = Vec::new();
    for (i, b) in lst(inp.get("buckets")).iter().enumerate() {
        let b = d(Some(b));
        let tail = tail_chars(&s(get(b, "id")), 4);
        let name = s(get(b, "name"));
        let label = if !name.is_empty() { name }
            else if !tail.is_empty() { tail } else { "?".into() };
        rows.push(json!([btn(format!("🪣 {}", label), format!("os:objects:{}", i)),
                         btn("🗑️ 删除".into(), format!("os:delbucket:{}", i))]));
    }
    rows.push(back_row("o:menu", "⬅️ 返回"));
    ret("bucket_keyboard", String::new(), rows, vec![], vec![], vec![])
}
fn object_keyboard(inp: &Obj) -> Value {
    let mut rows: Vec<Value> = lst(inp.get("objects")).iter().enumerate()
        .map(|(i, o)| json!([btn(format!("🗑️ {}", name_of(d(Some(o)))),
                                 format!("os:delobj:{}", i))])).collect();
    rows.push(back_row("os:back", "⬅️ 返回"));
    ret("object_keyboard", String::new(), rows, vec![], vec![], vec![])
}
fn plan_keyboard(inp: &Obj) -> Value {
    let mut rows = Vec::new();
    for p in lst(inp.get("plans")) {
        let p = d(Some(p));
        let pid = or_s(&[get(p, "id")], "?");
        let toggle = if truthy(get(p, "enabled")) {
            format!("⏸️ 停用 {}", pid)
        } else { format!("✅ 启用 {}", pid) };
        rows.push(json!([btn(toggle, format!("pl:toggle:{}", pid)),
                         btn("🗑️ 删除".into(), format!("pl:delete:{}", pid))]));
    }
    rows.push(back_row("o:menu", "⬅️ 返回"));
    ret("plan_keyboard", String::new(), rows, vec![], vec![], vec![])
}
fn client_keyboard(_inp: &Obj) -> Value {
    let mut rows: Vec<Value> = SERVICES.iter().enumerate()
        .map(|(i, (_, label))| json!([btn(format!("🔄 重启{}", label),
                                          format!("cl:restart:{}", i))])).collect();
    rows.push(back_row("o:menu", "⬅️ 返回"));
    ret("client_keyboard", String::new(), rows, vec![], vec![], vec![])
}

fn handle_objectstorage(inp: &Obj) -> Value {
    if has_error(inp) {
        return ret("handle_objectstorage", fmt_error(inp, "查询对象存储失败"),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]);
    }
    let buckets = lst(inp.get("buckets"));
    let text = fmt_bucket_list(inp)["text"].as_str().unwrap_or("").to_string();
    let kb = bucket_keyboard(inp)["keyboard"].as_array().cloned().unwrap_or_default();
    ret("handle_objectstorage", text, kb, vec![], vec![],
        vec![("store", json!({"os_buckets": cloned_list(&buckets)}))])
}
fn objectstorage_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let buckets = lst(inp.get("buckets"));
    let objects = lst(inp.get("objects"));
    if data == "os:back" {
        let mut r = handle_objectstorage(inp);
        r["action"] = json!("objectstorage_callback");
        return r;
    }
    if parts.len() != 3 || parts[0] != "os" {
        return ret("objectstorage_callback", "❌ 参数错误，请重新打开菜单。".into(),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]);
    }
    let action = parts[1];
    let idx = parse_idx(parts[2]);
    match action {
        "delobj" => {
            match py_item(&objects, idx) {
                None => ret("objectstorage_callback",
                            "❌ 列表已过期，请重新打开。".into(),
                            vec![back_row("os:back", "⬅️ 返回")], vec![], vec![], vec![]),
                Some(obj) => ret("objectstorage_callback",
                    format!("⚠️ 确定删除对象 {} 吗？此操作不可恢复。",
                            name_of(d(Some(obj)))),
                    vec![json!([btn("✅ 确定删除".into(),
                                     format!("confirm:delobj:{}", idx.unwrap()))]),
                         back_row("os:back", "⬅️ 取消")],
                    vec![json!({"step": "confirm", "kind": "delobj",
                                "target": idx.unwrap()})],
                    vec![], vec![]),
            }
        }
        "objects" => {
            match py_item(&buckets, idx) {
                None => ret("objectstorage_callback",
                            "❌ 列表已过期，请重新打开。".into(),
                            vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]),
                Some(bucket) => {
                    if has_error(inp) {
                        return ret("objectstorage_callback",
                                   fmt_error(inp, "查询对象失败"),
                                   vec![back_row("o:menu", "⬅️ 返回")],
                                   vec![], vec![], vec![]);
                    }
                    let objs: Vec<&Value> = match inp.get("list_result") {
                        Some(Value::Array(_)) => lst(inp.get("list_result")),
                        _ => objects.clone(),
                    };
                    let mut sub = Map::new();
                    sub.insert("bucket".into(), bucket.clone());
                    sub.insert("objects".into(), cloned_list(&objs));
                    let text = fmt_object_list(&sub)["text"].as_str()
                        .unwrap_or("").to_string();
                    let kb = object_keyboard(&sub)["keyboard"].as_array()
                        .cloned().unwrap_or_default();
                    ret("objectstorage_callback", text, kb, vec![], vec![],
                        vec![("store", json!({"os_objects": cloned_list(&objs),
                                              "os_bucket_idx": idx.unwrap()}))])
                }
            }
        }
        "delbucket" => {
            match py_item(&buckets, idx) {
                None => ret("objectstorage_callback",
                            "❌ 列表已过期，请重新打开。".into(),
                            vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]),
                Some(bucket) => {
                    let target = name_of(d(Some(bucket)));
                    ret("objectstorage_callback",
                        format!("⚠️ 确定删除桶 {} 吗？桶内对象会被清空，此操作不可恢复。",
                                target),
                        vec![json!([btn("✅ 确定删除".into(),
                                         format!("confirm:delbucket:{}", idx.unwrap()))]),
                             back_row("o:menu", "⬅️ 取消")],
                        vec![json!({"step": "confirm", "kind": "delbucket",
                                    "target": target}),
                             json!({"step": "register", "kind": "delbucket",
                                    "target": target})],
                        vec![],
                        vec![("register", json!({"kind": "delbucket",
                                                 "target": target}))])
                }
            }
        }
        _ => ret("objectstorage_callback", "❌ 参数错误，请重新打开菜单。".into(),
                 vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]),
    }
}

fn handle_email_prompt(_inp: &Obj) -> Value {
    ret("handle_email_prompt",
        "✉️ 请发送要验证的发件人邮箱地址。\n验证通过后可在面板配置 SMTP 发信。".into(),
        vec![json!([btn("⬅️ 取消".into(), "o:menu".into())])], vec![], vec![],
        vec![("pending", json!({"kind": "email_sender"}))])
}
fn fw_kind_rows() -> Vec<Value> {
    let mut rows: Vec<Value> = FW_KINDS.iter()
        .map(|(k, label)| json!([btn(label.to_string(), format!("fw:kind:{}", k))]))
        .collect();
    rows.push(back_row("fw:list", "⬅️ 返回实例列表"));
    rows
}
fn fw_kind_keyboard(_inp: &Obj) -> Value {
    ret("fw_kind_keyboard", String::new(), fw_kind_rows(), vec![], vec![], vec![])
}
fn fw_source_kinds(_inp: &Obj) -> Value {
    let kinds: Vec<Value> = FW_KINDS.iter()
        .map(|(k, label)| json!({"kind": k, "label": label})).collect();
    ret("fw_source_kinds", "请选择放行来源：".into(), fw_kind_rows(), vec![], vec![],
        vec![("kinds", json!(kinds))])
}
fn handle_firewall(inp: &Obj) -> Value {
    if has_error(inp) {
        return ret("handle_firewall", fmt_error(inp, "查询实例失败"),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![], vec![]);
    }
    let run = running(inp);
    if run.is_empty() {
        return ret("handle_firewall", "🛡️ 没有运行中的实例。".into(),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![],
                   vec![("store", json!({"fw_instances": []}))]);
    }
    let mut rows = Vec::new();
    for (i, inst) in run.iter().enumerate() {
        let inst = d(Some(inst));
        let mut label = or_s(&[get(inst, "name"), get(inst, "id")], "?");
        let ip = public_ip(inst);
        if !ip.is_empty() { label = format!("{}（{}）", label, ip); }
        rows.push(json!([btn(label, format!("fw:inst:{}", i))]));
    }
    rows.push(back_row("o:menu", "⬅️ 返回"));
    ret("handle_firewall", "🛡️ 请选择要开放端口的实例：".into(), rows, vec![], vec![],
        vec![("store", json!({"fw_instances": cloned_list(&run)}))])
}
fn fw_preview(inp: &Obj) -> Value {
    let mut pending: Obj = d(inp.get("pending")).cloned().unwrap_or_default();
    if err_stage(inp).as_deref() == Some("normalize") {
        return ret("fw_preview", fmt_error(inp, "来源格式不正确"),
                   vec![back_row("fw:list", "⬅️ 返回")], vec![], vec![],
                   vec![("pending", Value::Object(pending))]);
    }
    let source = or_s(&[inp.get("normalized"), pending.get("source")], "");
    if !source.is_empty() {
        pending.insert("source".into(), json!(source));
    }
    let preview = d(inp.get("preview"));
    if err_stage(inp).as_deref() == Some("preview")
        || truthy(get(preview, "error")) {
        let t = err_text(inp);
        let t = if t.is_empty() { s(get(preview, "error")) } else { t };
        return ret("fw_preview",
                   format!("❌ {}", if t.is_empty() { "预览失败".into() } else { t }),
                   vec![back_row("fw:list", "⬅️ 返回")], vec![], vec![],
                   vec![("pending", Value::Object(pending))]);
    }
    let kind = s(pending.get("kind"));
    let label = fw_label(&kind).map(|v| v.to_string())
        .unwrap_or_else(|| or_s(&[pending.get("source_label")], "?"));
    let rule = or_s(&[get(preview, "describe"), get(preview, "rule")],
                    &format!("TCP {} ← {}", s(pending.get("port")), source));
    let mut lines = vec![
        format!("实例：{}", or_s(&[pending.get("name"),
                                   pending.get("instance_id")], "?")),
        format!("端口：{}", or_s(&[pending.get("port")], "?")),
        format!("来源：{}（{}）", if source.is_empty() { "?".into() } else { source.clone() }, label),
        format!("规则：{}", rule)];
    if truthy(get(preview, "already")) || truthy(inp.get("already")) {
        lines.push("✅ 该规则已存在，无需重复添加。".into());
        return ret("fw_preview", lines.join("\n"),
                   vec![back_row("fw:list", "⬅️ 返回")], vec![], vec![],
                   vec![("pending", Value::Object(pending)),
                        ("already", json!(true))]);
    }
    if source == "0.0.0.0/0" {
        lines.push("⚠️ 全网放行：任何人都能访问该端口，请确认。".into());
    }
    let warning = or_s(&[get(preview, "shared_warning"),
                         inp.get("shared_warning")], "");
    if !warning.is_empty() { lines.push(warning); }
    lines.push("确定添加这条放行规则吗？".into());
    ret("fw_preview", lines.join("\n"),
        vec![json!([btn("✅ 确定添加".into(), "confirm:firewallallow:0".into())]),
             back_row("fw:list", "⬅️ 取消")],
        vec![json!({"step": "confirm", "kind": "firewallallow", "target": 0})],
        vec![],
        vec![("pending", Value::Object(pending)), ("already", json!(false))])
}
fn firewall_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let mut pending: Obj = d(inp.get("pending")).cloned().unwrap_or_default();
    let answer = vec![json!({"step": "answer"})];
    if data == "fw:list" {
        let mut r = handle_firewall(inp);
        r["action"] = json!("firewall_callback");
        let mut calls = answer;
        calls.extend(r["calls"].as_array().cloned().unwrap_or_default());
        r["calls"] = json!(calls);
        return r;
    }
    if parts.len() == 3 && parts[0] == "fw" && parts[1] == "inst" {
        let instances = lst(inp.get("instances"));
        match strict_item(&instances, parse_idx(parts[2])) {
            None => return ret("firewall_callback",
                               "❌ 列表已过期，请重新打开。".into(),
                               vec![back_row("fw:list", "⬅️ 返回")],
                               answer, vec![], vec![]),
            Some(inst_v) => {
                let inst = d(Some(inst_v));
                let name = or_s(&[get(inst, "name"), get(inst, "id")], "?");
                let mut new_pending = Map::new();
                new_pending.insert("instance_id".into(),
                    get(inst, "id").cloned().unwrap_or(Value::Null));
                new_pending.insert("name".into(), json!(name));
                new_pending.insert("profile".into(),
                    inp.get("profile").cloned().unwrap_or(Value::Null));
                new_pending.insert("region".into(),
                    inp.get("region").cloned().unwrap_or(Value::Null));
                new_pending.insert("kind".into(), json!("fw_port"));
                return ret("firewall_callback",
                           format!("请输入要为 {} 开放的端口（1-65535）：", name),
                           vec![json!([btn("⬅️ 取消".into(), "fw:list".into())])],
                           answer, vec![],
                           vec![("pending", Value::Object(new_pending))]);
            }
        }
    }
    if parts.len() == 3 && parts[0] == "fw" && parts[1] == "kind" {
        let kind = parts[2];
        if !truthy(pending.get("instance_id")) || !truthy(pending.get("port")) {
            return ret("firewall_callback", "❌ 操作已过期，请重新打开。".into(),
                       vec![back_row("fw:list", "⬅️ 返回")], answer, vec![], vec![]);
        }
        if fw_label(kind).is_none() {
            return ret("firewall_callback", "❌ 参数错误，请重新打开菜单。".into(),
                       vec![back_row("fw:list", "⬅️ 返回")], answer, vec![], vec![]);
        }
        pending.insert("source_kind".into(), json!(kind));
        if kind == "browser" || kind == "custom" {
            let (text, pkind) = if kind == "browser" {
                ("请发送浏览器当前公网 IP（将按 /32 放行）：", "fw_browser_ip")
            } else {
                ("请发送自定义来源 CIDR（如 203.0.113.0/24）：", "fw_cidr")
            };
            pending.insert("kind".into(), json!(pkind));
            return ret("firewall_callback", text.into(),
                       vec![json!([btn("⬅️ 取消".into(), "fw:list".into())])],
                       answer, vec![],
                       vec![("pending", Value::Object(pending))]);
        }
        let source = if kind == "server" {
            if err_stage(inp).as_deref() == Some("egress") || has_error(inp) {
                return ret("firewall_callback",
                           fmt_error(inp, "查询服务器出口 IP 失败"),
                           vec![back_row("fw:list", "⬅️ 返回")], answer, vec![],
                           vec![("pending", Value::Object(pending))]);
            }
            let ip = or_s(&[inp.get("server_ip")], "");
            if ip.contains('/') { ip }
            else if ip.is_empty() { ip } else { format!("{}/32", ip) }
        } else { "0.0.0.0/0".to_string() };
        pending.insert("kind".into(), json!(kind));
        let mut sub = inp.clone();
        sub.insert("pending".into(), Value::Object(pending));
        sub.insert("normalized".into(), json!(source));
        let mut r = fw_preview(&sub);
        r["action"] = json!("firewall_callback");
        let mut calls = answer;
        calls.extend(r["calls"].as_array().cloned().unwrap_or_default());
        r["calls"] = json!(calls);
        return r;
    }
    ret("firewall_callback", "❌ 参数错误，请重新打开菜单。".into(),
        vec![back_row("fw:list", "⬅️ 返回")], answer, vec![], vec![])
}

const SG_LABELS: [(&str, &str); 4] = [
    ("done", "安装完成标记"), ("cron", "定时任务"),
    ("guard_files", "守护文件"), ("baselines", "基线")];
fn sg_summary(checks: Option<&Obj>) -> (String, bool) {
    let mut lines = Vec::new();
    for (key, label) in SG_LABELS {
        if let Some(v) = get(checks, key) {
            lines.push(format!("{} {}", if truthy(Some(v)) { "✅" } else { "❌" }, label));
        }
    }
    if let Some(o) = checks {
        for (key, v) in o {
            if !SG_LABELS.iter().any(|(k, _)| k == key) {
                lines.push(format!("{} {}", if truthy(Some(v)) { "✅" } else { "❌" }, key));
            }
        }
    }
    let all_done = checks.map(|o| o.values().all(|v| truthy(Some(v))))
        .unwrap_or(true);
    if lines.is_empty() {
        lines.push(if all_done { "✅ 全部完成".into() } else { "❌ 未完成".into() });
    }
    (lines.join("\n"), all_done)
}
fn sg_checks_summary(inp: &Obj) -> Value {
    let checks = d(inp.get("checks"));
    let (text, all_done) = sg_summary(checks);
    ret("sg_checks_summary", text, vec![], vec![], vec![],
        vec![("checks", checks.map(|o| Value::Object(o.clone()))
                          .unwrap_or_else(|| json!({}))),
             ("all_done", json!(all_done))])
}
fn sg_texts(lang: Option<&Value>) -> (&'static str, &'static str, &'static str, &'static str) {
    if s(lang) == "en" {
        ("🛡️ No running instances.", "🛡️ Security guard: pick an instance:",
         "⬅️ Back to Oracle menu", "❌ List expired, please reopen.")
    } else {
        ("🛡️ 没有运行中的实例。", "🛡️ 安全守护：请选择实例：",
         "⬅️ 返回 Oracle 菜单", "❌ 列表已过期，请重新打开。")
    }
}
fn handle_security_guard(inp: &Obj) -> Value {
    let (no_running, pick, back, _) = sg_texts(inp.get("lang"));
    if has_error(inp) {
        return ret("handle_security_guard", fmt_error(inp, "查询实例失败"),
                   vec![back_row("o:menu", back)], vec![], vec![], vec![]);
    }
    let run = running(inp);
    if run.is_empty() {
        return ret("handle_security_guard", no_running.into(),
                   vec![back_row("o:menu", back)], vec![], vec![],
                   vec![("store", json!({"sg_instances": []}))]);
    }
    let mut rows = Vec::new();
    for (i, inst) in run.iter().enumerate() {
        let inst = d(Some(inst));
        let mut label = or_s(&[get(inst, "name"), get(inst, "id")], "?");
        let ip = public_ip(inst);
        if !ip.is_empty() { label = format!("{}（{}）", label, ip); }
        rows.push(json!([btn(label, format!("sg:inst:{}", i))]));
    }
    rows.push(back_row("o:menu", back));
    ret("handle_security_guard", pick.into(), rows, vec![], vec![],
        vec![("store", json!({"sg_instances": cloned_list(&run)}))])
}
fn security_guard_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let pending: Obj = d(inp.get("pending")).cloned().unwrap_or_default();
    let (_, _, _, expired) = sg_texts(inp.get("lang"));
    let answer = vec![json!({"step": "answer"})];
    if data == "sg:list" {
        let mut r = handle_security_guard(inp);
        r["action"] = json!("security_guard_callback");
        let mut calls = answer;
        calls.extend(r["calls"].as_array().cloned().unwrap_or_default());
        r["calls"] = json!(calls);
        return r;
    }
    if parts.len() == 3 && parts[0] == "sg" && parts[1] == "inst" {
        let instances = lst(inp.get("instances"));
        match strict_item(&instances, parse_idx(parts[2])) {
            None => return ret("security_guard_callback", expired.into(),
                               vec![back_row("sg:list", "⬅️ 返回")],
                               answer, vec![], vec![]),
            Some(inst_v) => {
                let inst = d(Some(inst_v));
                let name = or_s(&[get(inst, "name"), get(inst, "id")], "?");
                let ip = public_ip(inst);
                let mut lines = vec![format!(
                    "🛡️ 确定为 {}（{}）安装安全守护吗？", name,
                    if ip.is_empty() { "?".into() } else { ip })];
                if truthy(inp.get("protected")) || truthy(get(inst, "protected")) {
                    lines.push("⚠️ 这是受保护实例，请确认操作无误。".into());
                }
                let mut new_pending = Map::new();
                new_pending.insert("instance_id".into(),
                    get(inst, "id").cloned().unwrap_or(Value::Null));
                new_pending.insert("name".into(), json!(name));
                new_pending.insert("profile".into(),
                    inp.get("profile").cloned().unwrap_or(Value::Null));
                new_pending.insert("region".into(),
                    inp.get("region").cloned().unwrap_or(Value::Null));
                return ret("security_guard_callback", lines.join("\n"),
                    vec![json!([btn("✅ 开始安装".into(), "sg:go".into())]),
                         back_row("sg:list", "⬅️ 取消")],
                    answer, vec![],
                    vec![("pending", Value::Object(new_pending))]);
            }
        }
    }
    if data == "sg:go" {
        if !truthy(pending.get("instance_id")) {
            return ret("security_guard_callback", expired.into(),
                       vec![back_row("sg:list", "⬅️ 返回")], answer, vec![],
                       vec![("pending", json!({}))]);
        }
        let name = or_s(&[pending.get("name"), pending.get("instance_id")], "?");
        let result = d(inp.get("result"));
        let log_tail = tail_chars(&s(get(result, "log_tail")), 1500);
        if err_stage(inp).as_deref() == Some("security_install") {
            let t = err_text(inp);
            let mut text = format!("❌ {} 安全守护安装失败：{}", name,
                if t.is_empty() { "安装失败".into() } else { t });
            if !log_tail.is_empty() { text += &format!("\n{}", log_tail); }
            return ret("security_guard_callback", head_chars(&text, 4000),
                       vec![back_row("sg:list", "⬅️ 返回")], answer,
                       vec![format!("security install failed: {}", name)],
                       vec![("pending", json!({}))]);
        }
        if has_error(inp) {
            return ret("security_guard_callback", fmt_error(inp, "安装失败"),
                       vec![back_row("sg:list", "⬅️ 返回")], answer, vec![],
                       vec![("pending", json!({}))]);
        }
        let checks = d(get(result, "checks"));
        let (summary, all_done) = sg_summary(checks);
        let host = or_s(&[get(result, "host")], "?");
        let port = or_s(&[get(result, "port")], "?");
        let mut lines = vec![
            format!("⏳ 正在为 {} 安装安全守护…", name),
            format!("✅ {} 安全守护安装完成（{}:{}）", name, host, port),
            summary];
        if !log_tail.is_empty() { lines.push(log_tail); }
        return ret("security_guard_callback",
                   head_chars(&lines.join("\n"), 4000),
                   vec![back_row("sg:list", "⬅️ 返回")], answer, vec![],
                   vec![("pending", json!({})),
                        ("checks", checks.map(|o| Value::Object(o.clone()))
                                      .unwrap_or_else(|| json!({}))),
                        ("all_done", json!(all_done))]);
    }
    ret("security_guard_callback", "❌ 参数错误，请重新打开菜单。".into(),
        vec![back_row("sg:list", "⬅️ 返回")], answer, vec![], vec![])
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "add_ingress_rule" => add_ingress_rule(inp),
        "fmt_bucket_list" => fmt_bucket_list(inp),
        "fmt_object_list" => fmt_object_list(inp),
        "fmt_plan_list" => fmt_plan_list(inp),
        "fmt_client_status" => fmt_client_status(inp),
        "bucket_keyboard" => bucket_keyboard(inp),
        "object_keyboard" => object_keyboard(inp),
        "plan_keyboard" => plan_keyboard(inp),
        "client_keyboard" => client_keyboard(inp),
        "handle_objectstorage" => handle_objectstorage(inp),
        "objectstorage_callback" => objectstorage_callback(inp),
        "handle_email_prompt" => handle_email_prompt(inp),
        "fw_source_kinds" => fw_source_kinds(inp),
        "handle_firewall" => handle_firewall(inp),
        "firewall_callback" => firewall_callback(inp),
        "fw_kind_keyboard" => fw_kind_keyboard(inp),
        "fw_preview" => fw_preview(inp),
        "handle_security_guard" => handle_security_guard(inp),
        "sg_checks_summary" => sg_checks_summary(inp),
        "security_guard_callback" => security_guard_callback(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    if raw.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false, "error": {"code": "bad_input",
            "message": "input too large"}}));
        std::process::exit(1);
    }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let req = match parsed {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_json",
                "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        println!("{}", json!({"ok": false, "error": {"code": "bad_schema_version",
            "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = obj.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let inp = match obj.get("input") {
        Some(Value::Object(o)) => o,
        Some(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "input must be object"}}));
            std::process::exit(1);
        }
        None => &empty,
    };
    match dispatch(op, inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "unknown_op",
                "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Obj { v.as_object().unwrap().clone() }
    #[test]
    fn ingress_dedup() {
        let r = add_ingress_rule(&inp(json!({"port": 443, "source": "0.0.0.0/0",
            "current": {"ingress-security-rules": [{"source": "0.0.0.0/0",
                "protocol": "6", "tcp-options": {"destination-port-range":
                {"min": 443, "max": 443}}}]}})));
        assert_eq!(r["already"], json!(true));
    }
    #[test]
    fn bucket_empty() {
        let r = fmt_bucket_list(&inp(json!({"buckets": []})));
        assert!(r["text"].as_str().unwrap().contains("面板创建"));
    }
    #[test]
    fn fw_all_warns() {
        let r = fw_preview(&inp(json!({"pending": {"name": "a", "port": 443,
            "kind": "all"}, "normalized": "0.0.0.0/0"})));
        assert!(r["text"].as_str().unwrap().contains("全网放行"));
    }
    #[test]
    fn sg_empty_all() {
        let r = sg_checks_summary(&inp(json!({"checks": {}})));
        assert_eq!(r["all_done"], json!(true));
    }
}
