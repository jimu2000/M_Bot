// Batch98 pure logic core: handlers_extra last5 TFTP / A1 / email domains /
// plans (VERSION 3.52, zh). Python spec mirror; shadow pool only.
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

fn confirm_kb(kind: &str, target: &str) -> Vec<Value> {
    let cb = if target.is_empty() { format!("confirm:{}", kind) }
             else { format!("confirm:{}:{}", kind, target) };
    vec![json!([btn("✅ 确认".into(), cb), btn("❌ 取消".into(), "o:menu".into())])]
}
const MINUTES: [i64; 3] = [15, 30, 60];
const TF_KINDS: [(&str, &str); 4] = [
    ("server", "服务器出口 IP"), ("all", "全网 0.0.0.0/0"),
    ("custom", "自定义 CIDR"), ("instance", "实例所在子网")];
fn tf_label(kind: &str) -> Option<&'static str> {
    TF_KINDS.iter().find(|(k, _)| *k == kind).map(|(_, v)| *v)
}
const A1_TARGET_OCPU: i64 = 4;
const A1_TARGET_MEM: i64 = 24;

fn tftp_operator(inp: &Obj) -> Value {
    let user = d(inp.get("user"));
    if user.is_none() {
        return ret("tftp_operator", "tg:?".into(), vec![], vec![], vec![],
                   vec![("value", json!("tg:?"))]);
    }
    let who = or_s(&[get(user, "username"), get(user, "full_name"),
                     get(user, "id")], "?");
    let val = format!("tg:{}", who);
    ret("tftp_operator", val.clone(), vec![], vec![], vec![],
        vec![("value", json!(val))])
}

fn status_lines(inp: &Obj) -> (Vec<String>, bool) {
    let st = d(inp.get("status"));
    let enabled = truthy(get(st, "enabled"));
    let mut lines = vec!["🧱 TFTP 救砖服务".to_string(),
        format!("状态：{}", if enabled { "✅ 已开启" } else { "⬜ 已关闭" })];
    if enabled {
        lines.push(format!("节点：{}",
            or_s(&[get(st, "node"), get(st, "node_ip")], "?")));
        lines.push(format!("到期：{}",
            or_s(&[get(st, "expires"), get(st, "expires_at")], "?")));
        lines.push(format!("来源：{}", or_s(&[get(st, "source")], "?")));
        lines.push(format!("自动关闭：{}",
            or_s(&[get(st, "auto_off"), get(st, "stop_after")], "?")));
    }
    let missing = lst(get(st, "missing"));
    if truthy(get(st, "files_ready")) && missing.is_empty() {
        lines.push("启动文件：✅ 就绪（EFI）".into());
    } else if !missing.is_empty() {
        let names: Vec<String> = missing.iter().map(|m| s(Some(m))).collect();
        lines.push(format!("⚠️ 启动文件缺失：{}", names.join("、")));
    } else {
        lines.push("⚠️ 启动文件未就绪（EFI）".into());
    }
    if !truthy(get(st, "panel_security")) {
        lines.push("⚠️ 面板安全组未放行 UDP 69".into());
    }
    lines.push("说明：TFTP 使用 UDP 69，开启后仅允许指定来源访问，到期自动关闭。".into());
    (lines, enabled)
}
fn tftp_status_lines(inp: &Obj) -> Value {
    let (lines, enabled) = status_lines(inp);
    ret("tftp_status_lines", lines.join("\n"), vec![], vec![], vec![],
        vec![("lines", json!(lines)), ("enabled", json!(enabled))])
}
fn minutes_kb(prefix: &str) -> Vec<Value> {
    vec![json!(MINUTES.iter().map(|m|
            btn(format!("{} 分钟", m), format!("{}:{}", prefix, m)))
            .collect::<Vec<_>>()),
         back_row("tf:list", "⬅️ 返回")]
}
fn tftp_minutes_keyboard(inp: &Obj) -> Value {
    let prefix = or_s(&[inp.get("prefix")], "tf:on");
    ret("tftp_minutes_keyboard", String::new(), minutes_kb(&prefix),
        vec![], vec![], vec![("prefix", json!(prefix))])
}
fn normalize(inp: &Obj, raw: Option<&Value>) -> String {
    if truthy(inp.get("normalized")) { return s(inp.get("normalized")); }
    s(raw)
}
fn resolve_source(inp: &Obj) -> (Option<String>, String, String) {
    let pending = d(inp.get("pending"));
    let kind = or_s(&[get(pending, "kind"), get(pending, "source_kind"),
                      inp.get("kind")], "server");
    match kind.as_str() {
        "all" => (Some("0.0.0.0/0".into()), "0.0.0.0/0".into(), kind),
        "custom" => {
            let raw = or_v(&[get(pending, "source"), inp.get("source")]);
            if !truthy(raw) && !truthy(inp.get("normalized")) {
                return (None, "❌ 自定义来源为空。".into(), kind);
            }
            let src = normalize(inp, raw);
            (Some(src.clone()), src, kind)
        }
        "server" => {
            let raw = or_v(&[inp.get("server_ip"), get(pending, "server_ip")]);
            if !truthy(raw) && !truthy(inp.get("normalized")) {
                return (None, "❌ 无法获取服务器出口 IP。".into(), kind);
            }
            let mut src = normalize(inp, raw);
            if !src.contains('/') { src.push_str("/32"); }
            (Some(src.clone()), src, kind)
        }
        "instance" => {
            if !truthy(inp.get("cli_present")) {
                return (None, "❌ OCI CLI 未就绪。".into(), kind);
            }
            let fw = d(inp.get("fw"));
            if !truthy(or_v(&[get(fw, "subnet_id"),
                              get(pending, "subnet_id")])) {
                return (None, "❌ 未找到实例子网。".into(), kind);
            }
            let subnet = d(inp.get("subnet"));
            let cidr = or_v(&[get(subnet, "cidr-block"),
                              get(subnet, "cidr_block")]);
            if !truthy(cidr) && !truthy(inp.get("normalized")) {
                return (None, "❌ 子网 CIDR 为空。".into(), kind);
            }
            let src = normalize(inp, cidr);
            (Some(src.clone()), src, kind)
        }
        _ => (None, format!("❌ 非法来源类型：'{}'。", kind), kind),
    }
}
fn tftp_resolve_source(inp: &Obj) -> Value {
    let (source, text, kind) = resolve_source(inp);
    ret("tftp_resolve_source", text, vec![], vec![], vec![],
        vec![("source", source.map(|v| json!(v)).unwrap_or(Value::Null)),
             ("kind", json!(kind))])
}
fn handle_tftp(inp: &Obj) -> Value {
    let (lines, enabled) = status_lines(inp);
    let kb = if enabled {
        vec![json!([btn("🛑 关闭 TFTP".into(), "tf:off".into())]),
             back_row("o:menu", "⬅️ 返回")]
    } else {
        let mut kb: Vec<Value> = TF_KINDS.iter().map(|(k, label)|
            json!([btn(label.to_string(), format!("tf:kind:{}", k))])).collect();
        kb.push(back_row("o:menu", "⬅️ 返回"));
        kb
    };
    ret("handle_tftp", lines.join("\n"), kb, vec![], vec![],
        vec![("enabled", json!(enabled))])
}
fn param_err(action: &str, back: &str, answer: Vec<Value>) -> Value {
    ret(action, "❌ 参数错误，请重新打开菜单。".into(),
        vec![back_row(back, "⬅️ 返回")], answer, vec![], vec![])
}
fn expired_err(action: &str, back: &str, answer: Vec<Value>) -> Value {
    ret(action, "❌ 选择已过期，请重新打开菜单。".into(),
        vec![back_row(back, "⬅️ 返回")], answer, vec![], vec![])
}
fn tftp_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let answer = vec![json!({"step": "answer"})];
    let st = d(inp.get("status"));
    let pending = d(inp.get("pending"));
    if data == "tf:list" {
        let mut r = handle_tftp(inp);
        if let Value::Object(ref mut o) = r {
            o.insert("action".into(), json!("tftp_callback"));
            o.insert("calls".into(), json!(answer));
        }
        return r;
    }
    if data == "tf:off" {
        if !truthy(get(st, "enabled")) {
            return ret("tftp_callback", "TFTP 已关闭。".into(),
                       vec![back_row("tf:list", "⬅️ 返回")], answer, vec![],
                       vec![]);
        }
        let node = or_s(&[get(st, "node"), get(st, "node_ip"),
                          inp.get("node_ip")], "?");
        let source = or_s(&[get(st, "source"), inp.get("source")], "?");
        let text = format!("⚠️ 确认关闭 TFTP？\n节点：{}\n来源：{}\n关闭后救砖客户端将无法通过 TFTP 拉取启动文件。", node, source);
        return ret("tftp_callback", text, confirm_kb("tftpoff", ""),
                   answer, vec![], vec![]);
    }
    if parts.len() == 3 && parts[0] == "tf" && parts[1] == "kind" {
        let kind = parts[2];
        let label = match tf_label(kind) {
            Some(l) => l,
            None => return param_err("tftp_callback", "tf:list", answer),
        };
        let profile = or_s(&[inp.get("profile"), get(pending, "profile")],
                           "DEFAULT");
        let region = or_s(&[inp.get("region"), get(pending, "region")], "");
        if kind == "custom" {
            return ret("tftp_callback",
                "请输入允许访问 TFTP 的 CIDR（如 203.0.113.0/24）：".into(),
                vec![back_row("tf:list", "⬅️ 返回")], answer, vec![],
                vec![("pending", json!({"kind": "tf_cidr",
                     "profile": profile, "region": region}))]);
        }
        if kind == "instance" {
            if has_error(inp) {
                return ret("tftp_callback", fmt_error(inp, "操作失败"),
                           vec![back_row("tf:list", "⬅️ 返回")], answer,
                           vec![], vec![]);
            }
            let run = running(inp);
            if run.is_empty() {
                return ret("tftp_callback", "没有运行中的实例。".into(),
                           vec![back_row("tf:list", "⬅️ 返回")], answer,
                           vec![], vec![]);
            }
            let mut kb: Vec<Value> = run.iter().enumerate().map(|(n, i)| {
                let io = d(Some(i));
                let ip = public_ip(io);
                json!([btn(format!("{}（{}）", name_of(io),
                    if ip.is_empty() { "无公网 IP".to_string() } else { ip }),
                    format!("tf:inst:{}", n))])
            }).collect();
            kb.push(back_row("tf:list", "⬅️ 返回"));
            return ret("tftp_callback", "选择实例（取其所在子网为来源）：".into(),
                       kb, answer, vec![],
                       vec![("store", json!({"tf_instances":
                                             cloned_list(&run)}))]);
        }
        return ret("tftp_callback",
                   format!("来源：{}。选择开启时长：", label),
                   minutes_kb("tf:on"), answer, vec![],
                   vec![("pending", json!({"kind": kind,
                        "profile": profile, "region": region}))]);
    }
    if parts.len() == 3 && parts[0] == "tf" && parts[1] == "inst" {
        let run = running(inp);
        let all = lst(inp.get("instances"));
        let items: Vec<&Value> = if run.is_empty() { all } else { run };
        let inst = match strict_item(&items, parse_idx(parts[2])) {
            Some(i) => d(Some(i)),
            None => return expired_err("tftp_callback", "tf:list", answer),
        };
        let name = name_of(inst);
        let p = json!({"kind": "instance",
            "instance_id": get(inst, "id").cloned().unwrap_or(Value::Null),
            "name": name,
            "profile": or_s(&[inp.get("profile"), get(pending, "profile")],
                            "DEFAULT"),
            "region": or_s(&[inp.get("region"), get(pending, "region")], "")});
        return ret("tftp_callback", format!("实例：{}。选择开启时长：", name),
                   minutes_kb("tf:on"), answer, vec![],
                   vec![("pending", p)]);
    }
    if parts.len() == 3 && parts[0] == "tf" && parts[1] == "on" {
        let minutes = parse_idx(parts[2]);
        if !matches!(minutes, Some(m) if MINUTES.contains(&m)) {
            return expired_err("tftp_callback", "tf:list", answer);
        }
        let minutes = minutes.unwrap();
        let kind = or_s(&[get(pending, "kind"), get(pending, "source_kind")],
                        "server");
        if kind == "custom" && !truthy(or_v(&[get(pending, "source"),
                inp.get("source"), inp.get("normalized")])) {
            return expired_err("tftp_callback", "tf:list", answer);
        }
        let mut p: Obj = pending.cloned().unwrap_or_default();
        p.insert("kind".into(), json!(kind));
        p.insert("minutes".into(), json!(minutes));
        p.insert("auto_off".into(), json!(minutes));
        let mut src_inp = inp.clone();
        src_inp.insert("pending".into(), Value::Object(p.clone()));
        let (source, text, _) = resolve_source(&src_inp);
        let source = match source {
            Some(v) => v,
            None => return ret("tftp_callback", text,
                               vec![back_row("tf:list", "⬅️ 返回")], answer,
                               vec![], vec![("pending", Value::Object(p))]),
        };
        p.insert("source".into(), json!(source));
        let node = or_s(&[inp.get("node_ip"), get(st, "node"),
                          get(st, "node_ip")], "?");
        let mut lines = vec![
            format!("⚠️ 确认开启 TFTP {} 分钟？", minutes),
            format!("节点：{}", node),
            format!("来源：{}（{}）", source,
                    tf_label(&kind).unwrap_or(&kind)),
            "防火墙将放行 UDP 69，到期自动关闭。".to_string()];
        if source == "0.0.0.0/0" {
            lines.push("⚠️ 全网放行：任何 IP 都可访问 TFTP。".into());
        }
        return ret("tftp_callback", lines.join("\n"),
                   confirm_kb("tftpon", ""), answer, vec![],
                   vec![("pending", Value::Object(p))]);
    }
    param_err("tftp_callback", "tf:list", answer)
}

fn a1_resolver(inp: &Obj) -> Value {
    let cfg = d(inp.get("cfg"));
    let profile = or_s(&[inp.get("profile"), get(cfg, "profile")], "DEFAULT");
    let compartment = or_v(&[get(cfg, "compartment"),
                             get(cfg, "compartment_id"),
                             inp.get("compartment")])
        .cloned().unwrap_or(Value::Null);
    ret("a1_resolver", profile.clone(), vec![],
        vec![json!({"step": "cli", "profile": profile,
                    "compartment": compartment})], vec![],
        vec![("profile", json!(profile)), ("compartment", compartment)])
}
fn a1_list_instances_args(_inp: &Obj) -> Value {
    ret("a1_list_instances_args", String::new(), vec![],
        vec![json!({"step": "list_instances",
                    "include_shape_config": true})], vec![],
        vec![("args", json!({"include_shape_config": true}))])
}
fn accounts(result: Option<&Obj>) -> Vec<Value> {
    match get(result, "accounts") {
        Some(Value::Array(a)) => a.clone(),
        Some(Value::Object(o)) => o.iter().map(|(k, v)| {
            let mut m = d(Some(v)).cloned().unwrap_or_default();
            m.insert("profile".into(), json!(k));
            Value::Object(m)
        }).collect(),
        _ => Vec::new(),
    }
}
fn acct_label(acct: Option<&Obj>) -> String {
    or_s(&[get(acct, "label"), get(acct, "profileLabel"),
           get(acct, "profile")], "?")
}
fn fmt_a1_audit(inp: &Obj) -> Value {
    let result = d(inp.get("result"));
    let summary = d(get(result, "summary"));
    let total = num(or_v(&[get(summary, "total"), get(result, "total")]))
        .unwrap_or(0.0);
    let over = num(or_v(&[get(summary, "over"), get(result, "over")]))
        .unwrap_or(0.0);
    let fmt_n = |v: f64| if v == v.trunc() && v.abs() < 1e15 {
        format!("{}", v as i64) } else { format!("{}", v) };
    let mut lines = vec![format!("📊 A1 免费额度体检：共 {} 个账号，超额 {} 个",
                                 fmt_n(total), fmt_n(over))];
    for acct_v in accounts(result) {
        let acct = d(Some(&acct_v));
        let label = acct_label(acct);
        let ok = match get(acct, "ok") {
            None => true, Some(v) => truthy(Some(v)) };
        if !ok || truthy(get(acct, "error")) {
            lines.push(format!("• {}：查询失败（{}）", label,
                               or_s(&[get(acct, "error")], "?")));
            continue;
        }
        let used_ocpu = or_s(&[get(acct, "used_ocpu"), get(acct, "ocpu"),
                               get(acct, "used")], "?");
        let cap_ocpu = or_s(&[get(acct, "cap_ocpu"), get(acct, "cap")],
                            &A1_TARGET_OCPU.to_string());
        let used_mem = or_s(&[get(acct, "used_mem"), get(acct, "memory"),
                              get(acct, "mem")], "?");
        let cap_mem = or_s(&[get(acct, "cap_mem")],
                           &A1_TARGET_MEM.to_string());
        let mark = if truthy(get(acct, "over")) { " ⚠️ 超额" } else { "" };
        lines.push(format!("• {}：OCPU {}/{}，内存 {}/{} GB{}",
                           label, used_ocpu, cap_ocpu, used_mem, cap_mem,
                           mark));
    }
    ret("fmt_a1_audit", lines.join("\n"), vec![], vec![], vec![],
        vec![("lines", json!(lines))])
}
fn handle_a1_audit(inp: &Obj) -> Value {
    if has_error(inp) {
        return ret("handle_a1_audit", fmt_error(inp, "操作失败"),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![],
                   vec![]);
    }
    let result = d(inp.get("result"));
    let mut profiles: Vec<String> = lst(inp.get("profiles")).iter()
        .map(|p| s(Some(p))).collect();
    profiles.sort();
    let calls: Vec<Value> = profiles.iter().map(|p|
        json!({"step": "audit", "profile": p, "resolver": p,
               "include_shape_config": true})).collect();
    let mut kb: Vec<Value> = Vec::new();
    for acct_v in accounts(result) {
        let acct = d(Some(&acct_v));
        if truthy(get(acct, "over")) {
            let label = acct_label(acct);
            let prof = or_s(&[get(acct, "profile")], &label);
            kb.push(json!([btn(format!("📉 {} 降配到 {} 核/{} GB", label,
                A1_TARGET_OCPU, A1_TARGET_MEM), format!("a1:down:{}", prof))]));
        }
    }
    kb.push(back_row("o:menu", "⬅️ 返回"));
    let text = fmt_a1_audit(inp)["text"].as_str().unwrap_or("").to_string();
    ret("handle_a1_audit", text, kb, calls, vec![],
        vec![("store", json!({"a1_audit": match inp.get("result") {
             Some(Value::Object(_)) => inp.get("result").unwrap().clone(),
             _ => json!({}) }}))])
}
fn a1_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let answer = vec![json!({"step": "answer"})];
    if parts.len() != 3 || parts[0] != "a1" || parts[1] != "down" {
        return param_err("a1_callback", "o:menu", answer);
    }
    let profile = parts[2];
    let result = d(inp.get("result"));
    let mut acct_found: Option<Value> = None;
    for a in accounts(result) {
        let ao = d(Some(&a));
        if or_s(&[get(ao, "profile"), get(ao, "label"),
                  get(ao, "profileLabel")], "") == profile {
            acct_found = Some(a); break;
        }
    }
    let acct_v = match acct_found {
        Some(a) if truthy(get(d(Some(&a)), "over")) => a,
        _ => return ret("a1_callback", "❌ 选择已过期，请重新体检。".into(),
                        vec![back_row("o:menu", "⬅️ 返回")], answer, vec![],
                        vec![]),
    };
    if has_error(inp) {
        return ret("a1_callback", fmt_error(inp, "操作失败"),
                   vec![back_row("o:menu", "⬅️ 返回")], answer, vec![],
                   vec![]);
    }
    let mut names: std::collections::HashMap<String, String> =
        std::collections::HashMap::new();
    for i in lst(inp.get("raw_instances")) {
        let io = d(Some(i));
        names.insert(s(get(io, "id")),
                     or_s(&[get(io, "display_name"), get(io, "name")], "?"));
    }
    let plan = d(inp.get("plan"));
    let feasible = match get(plan, "feasible") {
        None => true, Some(v) => truthy(Some(v)) };
    if !feasible {
        return ret("a1_callback",
                   format!("❌ {}", or_s(&[get(plan, "reason")],
                                          "方案不可行")),
                   vec![back_row("o:menu", "⬅️ 返回")], answer, vec![],
                   vec![]);
    }
    let actions = lst(get(plan, "actions"));
    if actions.is_empty() {
        return ret("a1_callback", "无需降配，已在免费额度内。".into(),
                   vec![back_row("o:menu", "⬅️ 返回")], answer, vec![],
                   vec![]);
    }
    let label = acct_label(d(Some(&acct_v)));
    let mut lines = vec![format!("📉 {} 降配计划：目标 {} 核/{} GB，共 {} 台",
                                 label, A1_TARGET_OCPU, A1_TARGET_MEM,
                                 actions.len())];
    for act in &actions {
        let ao = d(Some(act));
        let iid = or_s(&[get(ao, "instance_id"), get(ao, "id")], "");
        let nm = {
            let from_act = or_s(&[get(ao, "name")], "");
            if !from_act.is_empty() { from_act }
            else if let Some(v) = names.get(&iid) { v.clone() }
            else if !iid.is_empty() { iid.clone() }
            else { "?".to_string() }
        };
        lines.push(format!("• {}：{} → {}", nm,
            or_s(&[get(ao, "from"), get(ao, "current")], "?"),
            or_s(&[get(ao, "to"), get(ao, "target")], "?")));
    }
    lines.push("只降配、不删除，完成后通知。".into());
    let pending = json!({"profile": profile,
        "plan": match inp.get("plan") {
            Some(Value::Object(_)) => inp.get("plan").unwrap().clone(),
            _ => json!({}) },
        "chat_id": inp.get("chat_id").cloned().unwrap_or(Value::Null)});
    ret("a1_callback", lines.join("\n"), confirm_kb("a1downscale", ""),
        answer, vec![], vec![("pending", pending)])
}
fn run_a1_downscale(inp: &Obj) -> Value {
    let profile = or_s(&[inp.get("profile")], "DEFAULT");
    let plan = match inp.get("plan") {
        Some(Value::Object(_)) => inp.get("plan").unwrap().clone(),
        _ => json!({}) };
    let chat = inp.get("chat_id").cloned().unwrap_or(Value::Null);
    let mut calls = vec![json!({"step": "resize", "profile": profile,
        "plan": plan, "token_present": truthy(inp.get("token_present")),
        "chat_id": chat})];
    let mut logs: Vec<String> = Vec::new();
    let stage = err_stage(inp);
    let notify_err = truthy(inp.get("notify_error"));
    let exec_failed = stage.as_deref() == Some("execute")
        || (has_error(inp) && stage.as_deref() != Some("notify"));
    if exec_failed {
        let t = err_text(inp);
        let exc = if t.is_empty() { "execute failed".to_string() } else { t };
        logs.push(format!("a1 downscale failed {}: {}", profile, exc));
        let text = format!("⚠️ {} A1 降配失败：{}", profile, exc);
        calls.push(json!({"step": "notify", "group": "a1-downscale",
                          "dual": true, "chat_id": chat, "text": text}));
        if notify_err { logs.push("notify failed: NotifyError".into()); }
        return ret("run_a1_downscale", text, vec![], calls, logs, vec![]);
    }
    let text = format!("✅ {} A1 降配完成（只降配、未删除）。", profile);
    calls.push(json!({"step": "notify", "group": "a1-downscale",
                      "dual": true, "chat_id": chat, "text": text}));
    if stage.as_deref() == Some("notify") || notify_err {
        logs.push("notify failed: NotifyError".into());
    }
    ret("run_a1_downscale", text, vec![], calls, logs, vec![])
}

fn domain_label(dom: Option<&Obj>) -> String {
    or_s(&[get(dom, "name"), get(dom, "domain"), get(dom, "id")], "?")
}
fn handle_email_domains(inp: &Obj) -> Value {
    if has_error(inp) {
        return ret("handle_email_domains", fmt_error(inp, "操作失败"),
                   vec![back_row("o:menu", "⬅️ 返回")], vec![], vec![],
                   vec![]);
    }
    let domains = lst(inp.get("domains"));
    let mut kb = vec![json!([btn("➕ 新增域名".into(), "em:new".into())])];
    for (n, dom) in domains.iter().enumerate() {
        kb.push(json!([btn(domain_label(d(Some(dom))),
                           format!("em:detail:{}", n))]));
    }
    kb.push(back_row("o:menu", "⬅️ 返回"));
    let text = if domains.is_empty() {
        "📧 暂无邮件域名，点「新增域名」添加。".to_string()
    } else {
        format!("📧 邮件域名（{} 个）\n点下方按钮查看 DKIM 状态或删除。",
                domains.len())
    };
    ret("handle_email_domains", text, kb, vec![], vec![],
        vec![("store", json!({"em_domains": cloned_list(&domains)}))])
}
fn email_domains_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    let answer = vec![json!({"step": "answer"})];
    let domains = lst(inp.get("domains"));
    if data == "em:list" {
        let mut r = handle_email_domains(inp);
        if let Value::Object(ref mut o) = r {
            o.insert("action".into(), json!("email_domains_callback"));
            o.insert("calls".into(), json!(answer));
        }
        return r;
    }
    if data == "em:new" {
        return ret("email_domains_callback",
                   "请输入要添加的邮件域名（如 example.com）：".into(),
                   vec![back_row("em:list", "⬅️ 返回")], answer, vec![],
                   vec![("pending", json!({"kind": "em_domain"}))]);
    }
    if parts.len() == 3 && parts[0] == "em"
        && (parts[1] == "detail" || parts[1] == "del") {
        let dom_v = match strict_item(&domains, parse_idx(parts[2])) {
            Some(v) => v.clone(),
            None => return expired_err("email_domains_callback", "em:list",
                                       answer),
        };
        let dom = d(Some(&dom_v));
        let name = domain_label(dom);
        if parts[1] == "del" {
            let pending = json!({
                "id": get(dom, "id").cloned().unwrap_or(Value::Null),
                "name": name});
            return ret("email_domains_callback",
                format!("⚠️ 确认删除邮件域名 {}？DKIM 与发件配置将一并失效。",
                        name),
                confirm_kb("delemaildomain", ""), answer, vec![],
                vec![("pending", pending)]);
        }
        if has_error(inp) {
            return ret("email_domains_callback",
                       fmt_error(inp, "操作失败"),
                       vec![back_row("em:list", "⬅️ 返回")], answer, vec![],
                       vec![]);
        }
        let status = d(inp.get("status"));
        let active = truthy(or_v(&[get(status, "active"),
                                   get(dom, "active")]));
        let dkims = lst(or_v(&[get(status, "dkims"), get(dom, "dkims")]));
        let mut lines = vec![format!("📧 {}", name),
            format!("状态：{}", if active { "✅ 已生效" } else { "⬜ 未生效" })];
        if dkims.is_empty() {
            lines.push("• DKIM：无（未生效）".into());
        } else {
            for dk in &dkims {
                let dko = d(Some(dk));
                lines.push(format!("• DKIM selector {}：{}",
                    or_s(&[get(dko, "selector"), get(dko, "name")], "无"),
                    or_s(&[get(dko, "state"), get(dko, "status")], "无")));
            }
        }
        let kb = vec![
            json!([btn("🗑️ 删除域名".into(),
                       format!("em:del:{}", parts[2]))]),
            back_row("em:list", "⬅️ 返回")];
        return ret("email_domains_callback", lines.join("\n"), kb, answer,
                   vec![], vec![]);
    }
    param_err("email_domains_callback", "em:list", answer)
}

fn shape_short(p: Option<&Obj>) -> String {
    let shape = or_s(&[get(p, "shape")], "?");
    shape.strip_prefix("VM.Standard.").map(|v| v.to_string())
        .unwrap_or(shape)
}
fn plan_mem(p: Option<&Obj>) -> String {
    or_s(&[get(p, "memory_gb"), get(p, "memory"),
           get(p, "memoryInGBs")], "?")
}
fn fmt_plans(plans: &[&Value]) -> String {
    if plans.is_empty() {
        return "🗓️ 还没有定时开机计划，可在面板任务页创建。".into();
    }
    let mut lines = vec![format!("🗓️ 定时开机计划（{} 个）", plans.len())];
    for p in plans {
        let po = d(Some(p));
        lines.push(format!("{} {} {} cron={} {} 核/{} GB",
            if truthy(get(po, "enabled")) { "✅" } else { "⏸️" },
            or_s(&[get(po, "id")], "?"), shape_short(po),
            or_s(&[get(po, "cron")], "?"),
            or_s(&[get(po, "ocpus")], "?"), plan_mem(po)));
    }
    lines.push("点下方按钮启用/停用或删除。".into());
    lines.join("\n")
}
fn plan_kb(plans: &[&Value]) -> Vec<Value> {
    let mut kb: Vec<Value> = plans.iter().map(|p| {
        let po = d(Some(p));
        let pid = or_s(&[get(po, "id")], "?");
        let label = if truthy(get(po, "enabled")) { "停用" } else { "启用" };
        json!([btn(format!("{} {}", label, pid),
                   format!("pl:toggle:{}", pid)),
               btn(format!("🗑️ {}", pid), format!("pl:delete:{}", pid))])
    }).collect();
    kb.push(back_row("o:menu", "⬅️ 返回"));
    kb
}
fn handle_plans(inp: &Obj) -> Value {
    let plans = lst(inp.get("plans"));
    ret("handle_plans", fmt_plans(&plans), plan_kb(&plans), vec![], vec![],
        vec![("store", json!({"plans": cloned_list(&plans)}))])
}
fn plan_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.splitn(3, ':').collect();
    let answer = vec![json!({"step": "answer"})];
    if parts.len() != 3 || parts[0] != "pl" {
        return param_err("plan_callback", "o:menu", answer);
    }
    let (action, pid) = (parts[1], parts[2]);
    let mut plan_v: Option<Value> = match inp.get("plan") {
        Some(Value::Object(_)) => inp.get("plan").cloned(),
        _ => None,
    };
    if plan_v.is_none() {
        for p in lst(inp.get("plans")) {
            if s(get(d(Some(p)), "id")) == pid {
                plan_v = Some(p.clone()); break;
            }
        }
    }
    let plan_v = match plan_v {
        Some(v) => v,
        None => return ret("plan_callback",
                           "❌ 计划不存在，请重新打开菜单。".into(),
                           vec![back_row("o:menu", "⬅️ 返回")], answer,
                           vec![], vec![]),
    };
    let plan = d(Some(&plan_v));
    if action == "toggle" {
        let new_enabled = !truthy(get(plan, "enabled"));
        let updated_owned: Vec<Value> = match inp.get("updated") {
            Some(Value::Array(a)) => a.clone(),
            _ => {
                let mut m = plan.cloned().unwrap_or_default();
                m.insert("enabled".into(), json!(new_enabled));
                vec![Value::Object(m)]
            }
        };
        let plans: Vec<&Value> = updated_owned.iter().collect();
        let mut calls = answer;
        calls.push(json!({"step": "set_enabled", "id": pid,
                          "enabled": new_enabled}));
        let state = if new_enabled { "已启用" } else { "已停用" };
        return ret("plan_callback",
                   format!("✅ 计划 {} {}。\n{}", pid, state,
                           fmt_plans(&plans)),
                   plan_kb(&plans), calls, vec![],
                   vec![("enabled", json!(new_enabled))]);
    }
    if action == "delete" {
        let text = format!("⚠️ 确认删除计划 {}？\n{} cron={} {} 核/{} GB",
                           pid, shape_short(plan),
                           or_s(&[get(plan, "cron")], "?"),
                           or_s(&[get(plan, "ocpus")], "?"),
                           plan_mem(plan));
        return ret("plan_callback", text, confirm_kb("delplan", pid),
                   answer, vec![],
                   vec![("register", json!({"kind": "delplan",
                                            "target": pid}))]);
    }
    param_err("plan_callback", "o:menu", answer)
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "tftp_operator" => tftp_operator(inp),
        "tftp_status_lines" => tftp_status_lines(inp),
        "tftp_minutes_keyboard" => tftp_minutes_keyboard(inp),
        "tftp_resolve_source" => tftp_resolve_source(inp),
        "handle_tftp" => handle_tftp(inp),
        "tftp_callback" => tftp_callback(inp),
        "a1_resolver" => a1_resolver(inp),
        "a1_list_instances_args" => a1_list_instances_args(inp),
        "fmt_a1_audit" => fmt_a1_audit(inp),
        "handle_a1_audit" => handle_a1_audit(inp),
        "a1_callback" => a1_callback(inp),
        "run_a1_downscale" => run_a1_downscale(inp),
        "handle_email_domains" => handle_email_domains(inp),
        "email_domains_callback" => email_domains_callback(inp),
        "handle_plans" => handle_plans(inp),
        "plan_callback" => plan_callback(inp),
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
    fn operator_fallback() {
        let r = tftp_operator(&inp(json!({"user": {"id": 7}})));
        assert_eq!(r["value"], json!("tg:7"));
    }
    #[test]
    fn resolve_all() {
        let r = tftp_resolve_source(&inp(json!({"pending": {"kind": "all"}})));
        assert_eq!(r["source"], json!("0.0.0.0/0"));
    }
    #[test]
    fn audit_over() {
        let r = fmt_a1_audit(&inp(json!({"result": {"summary": {"total": 1, "over": 1},
            "accounts": [{"profile": "DEFAULT", "over": true, "used_ocpu": 6}]}})));
        assert!(r["text"].as_str().unwrap().contains("超额"));
    }
    #[test]
    fn plan_toggle() {
        let r = plan_callback(&inp(json!({"data": "pl:toggle:plan-1",
            "plan": {"id": "plan-1", "enabled": true}})));
        assert_eq!(r["enabled"], json!(false));
    }
}
