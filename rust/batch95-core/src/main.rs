// Batch95 pure logic core: handlers_extra last2 domain/DNS first half
// (VERSION 3.52, zh). Python spec mirror; shadow pool only.
// stdin/stdout JSON, schema_version=1. No network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

type Obj = Map<String, Value>;
const EXPIRED: &str = "❌ 选择已过期，请重新打开菜单。";
const PARAM_BAD: &str = "❌ 参数错误，请重新打开菜单。";
const RECORD_LIMIT: i64 = 30;
const DNS_ADD_TYPES: [&str; 5] = ["A", "AAAA", "CNAME", "TXT", "MX"];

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
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    for v in vals { if truthy(*v) { return s(*v); } }
    default.to_string()
}
fn parse_int(v: Option<&Value>) -> Option<i64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1 } else { 0 }),
        Some(Value::Number(n)) => Some(n.as_i64().unwrap_or_else(|| n.as_f64().map(|f| f as i64).unwrap_or(0))),
        Some(Value::String(t)) => t.trim().parse::<i64>().ok(),
        _ => None,
    }
}
fn err_kind(inp: &Obj) -> Option<String> {
    match inp.get("error_kind") {
        Some(Value::String(t)) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn err_text(inp: &Obj) -> String { or_s(&[inp.get("error_text"), inp.get("error")], "") }
fn has_error(inp: &Obj) -> bool { err_kind(inp).is_some() || truthy(inp.get("error")) }
fn btn(text: &str, data: &str) -> Value { json!({"text": text, "callback_data": data}) }
fn back_kb(data: &str) -> Value { json!([[btn("返回", data)]]) }
fn reply(text: String, kb: Value, calls: Option<Vec<String>>, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!("reply"));
    o.insert("text".into(), json!(text));
    o.insert("keyboard".into(), kb);
    if let Some(c) = calls { o.insert("calls".into(), json!(c)); }
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn value(v: Value, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!("value"));
    o.insert("value".into(), v);
    for (k, val) in extra { o.insert(k.into(), val); }
    Value::Object(o)
}
fn name_of(item: Option<&Obj>) -> String {
    or_s(&[get(item, "name"), get(item, "display_name")], "?")
}
fn fmt_cf_error_text(kind: &str) -> String {
    match kind {
        "config" => "❌ Cloudflare 凭据未配置或配置不完整，请先添加凭据。".into(),
        "auth" => "❌ Cloudflare 凭据校验失败（认证错误），请检查后重新添加。".into(),
        "not_found" => "❌ Cloudflare 资源不存在（not_found），请刷新后重试。".into(),
        "rate_limit" => "❌ Cloudflare 请求过于频繁（rate_limit），请稍后再试。".into(),
        _ => "❌ Cloudflare 请求失败，请稍后再试。".into(),
    }
}
fn cf_or_plain(inp: &Obj) -> String {
    if let Some(k) = err_kind(inp) {
        return fmt_cf_error_text(&k);
    }
    let t = err_text(inp);
    format!("❌ {}", if t.is_empty() { "操作失败，请稍后再试。".to_string() } else { t })
}

fn cf_client_state(inp: &Obj) -> Value {
    if truthy(inp.get("configured")) {
        return value(json!("configured"), vec![("configured", json!(true)),
            ("fallback", json!(false)), ("text", json!("✅ Cloudflare 凭据已配置。"))]);
    }
    if truthy(inp.get("fallback")) {
        return value(json!("fallback"), vec![("configured", json!(false)),
            ("fallback", json!(true)), ("text", json!("⚠️ 使用回落凭据（fallback）。"))]);
    }
    value(json!("not_ready"), vec![("configured", json!(false)),
        ("fallback", json!(false)), ("error_kind", json!("config")),
        ("text", json!("❌ Cloudflare 凭据未就绪，请先添加凭据。"))])
}
fn fmt_cf_status_text(inp: &Obj) -> String {
    if !truthy(inp.get("resolve_present")) {
        return "🌐 Cloudflare 状态：未就绪。\n请先添加凭据，或从服务器 1.sh 提取。".into();
    }
    let token = truthy(inp.get("token_present"));
    let email = truthy(inp.get("email_present"));
    if !token && !email {
        return "🌐 Cloudflare 状态：未配置。\n可手动提取，或添加 Token / Global API Key。".into();
    }
    let mode = if token { "API Token" } else { "Global API Key" };
    let source = s(inp.get("source"));
    let src_label = match source.as_str() {
        "file" => "文件", "oci_config" => "oci_config", "env" => "环境变量", _ => "其他",
    };
    let mut lines = vec!["🌐 Cloudflare 状态：已配置。".to_string(),
        format!("方式：{}", mode), format!("来源：{}", src_label)];
    let masked = s(inp.get("masked"));
    if email && !masked.is_empty() { lines.push(format!("邮箱：{}", masked)); }
    if source == "file" {
        lines.push("说明：文件凭据为回落来源，面板保存后以面板为准。".into());
    }
    lines.join("\n")
}
fn fmt_cf_status(inp: &Obj) -> Value {
    reply(fmt_cf_status_text(inp), back_kb("dom:back"), None, vec![])
}
fn fmt_cf_error(inp: &Obj) -> Value {
    reply(fmt_cf_error_text(&err_kind(inp).unwrap_or_else(|| "other".into())),
          back_kb("dom:back"), None, vec![])
}
fn fmt_domain_zones_text(zones_v: Option<&Value>) -> String {
    let zones = lst(zones_v);
    if zones.is_empty() { return "🌐 域名：没有查到任何 Zone。".into(); }
    let mut lines = vec![format!("🌐 域名 Zone（共 {} 个）：", zones.len())];
    for z in &zones {
        let zo = d(Some(z));
        let status = s(get(zo, "status"));
        let suffix = if status == "active" || status.is_empty() {
            String::new()
        } else { format!("（{}）", status) };
        lines.push(format!("• {}{}", name_of(zo), suffix));
    }
    lines.push("点下方按钮查看该域名的 DNS 记录。".into());
    lines.join("\n")
}
fn fmt_domain_zones(inp: &Obj) -> Value {
    reply(fmt_domain_zones_text(inp.get("zones")), back_kb("dom:back"), None, vec![])
}
fn is_bound(record: Option<&Obj>, bound: Option<&Value>) -> bool {
    match bound {
        Some(Value::Bool(b)) => *b,
        Some(Value::Object(o)) => truthy(o.get(&s(get(record, "content")))),
        Some(Value::Array(a)) => {
            let c = s(get(record, "content"));
            a.iter().any(|x| s(Some(x)) == c)
        }
        _ => false,
    }
}
fn record_line(record: Option<&Obj>, bound: Option<&Value>) -> String {
    let mut line = format!("{} {} → {}",
        or_s(&[get(record, "type")], "?"), name_of(record),
        or_s(&[get(record, "content")], "?"));
    if truthy(get(record, "proxied")) { line += " 🟠"; }
    if is_bound(record, bound) { line += " 🔗"; }
    line
}
fn fmt_domain_record_line(inp: &Obj) -> Value {
    reply(record_line(d(inp.get("record")), inp.get("bound")),
          back_kb("dom:back"), None, vec![])
}
fn bound_map(instances: Option<&Value>) -> Map<String, Value> {
    let mut out = Map::new();
    for inst in lst(instances) {
        let io = d(Some(inst));
        let state = s(get(io, "state")).to_uppercase();
        if state == "TERMINATED" || state == "TERMINATING" { continue; }
        let ip = or_s(&[get(io, "public-ip"), get(io, "public_ip")], "");
        if !ip.is_empty() {
            out.insert(ip, json!(or_s(&[get(io, "name"), get(io, "id")], "?")));
        }
    }
    out
}
fn bound_map_from_instances(inp: &Obj) -> Value {
    value(Value::Object(bound_map(inp.get("instances"))), vec![])
}
fn bound_map_cached(inp: &Obj) -> Value {
    value(Value::Object(bound_map(inp.get("instances"))), vec![("cached", json!(true))])
}
fn ensure_bound_cached(inp: &Obj) -> Value {
    if truthy(inp.get("cached")) {
        let bound = match inp.get("bound") {
            Some(Value::Object(o)) => Value::Object(o.clone()),
            _ => json!({}),
        };
        return value(json!(true), vec![("bound", bound),
            ("calls", json!(Vec::<String>::new())), ("logs", json!(Vec::<String>::new()))]);
    }
    if has_error(inp) {
        return value(json!(false), vec![("bound", json!({})),
            ("calls", json!(["list_instances", "attach_public_ip"])),
            ("logs", json!(["bound_map_refresh_failed"]))]);
    }
    value(json!(true), vec![("bound", Value::Object(bound_map(inp.get("instances")))),
        ("calls", json!(["list_instances", "attach_public_ip", "store:bound_map"])),
        ("logs", json!(Vec::<String>::new()))])
}
fn fmt_domain_records_text(zone_name: &str, records_v: Option<&Value>,
                           limit_v: Option<&Value>, bound: Option<&Value>) -> String {
    let records = lst(records_v);
    if records.is_empty() { return format!("🌐 {}：没有 DNS 记录。", zone_name); }
    let mut lim = parse_int(limit_v).unwrap_or(RECORD_LIMIT);
    if lim <= 0 { lim = RECORD_LIMIT; }
    let shown = lim as usize;
    let mut lines = vec![format!("🌐 {} DNS 记录（共 {} 条）：", zone_name, records.len())];
    let mut bound_count = 0;
    for r in records.iter().take(shown) {
        let ro = d(Some(r));
        lines.push(format!("• {}", record_line(ro, bound)));
        if s(get(ro, "type")).to_uppercase() == "A" && is_bound(ro, bound) {
            bound_count += 1;
        }
    }
    if bound_count > 0 {
        lines.push(format!("🔗 其中 {} 条 A 记录绑定本账号实例。", bound_count));
    }
    if records.len() > shown {
        lines.push(format!("还有 {} 条未显示。", records.len() - shown));
    }
    lines.join("\n")
}
fn zone_display_name(zone: Option<&Value>, fallback: &str) -> String {
    match zone {
        Some(Value::Object(o)) => name_of(Some(o)),
        Some(v) => { let t = s(Some(v)); if t.is_empty() { fallback.into() } else { t } }
        None => fallback.into(),
    }
}
fn fmt_domain_records(inp: &Obj) -> Value {
    let zname = zone_display_name(inp.get("zone"), "?");
    reply(fmt_domain_records_text(&zname, inp.get("records"), inp.get("limit"),
                                  inp.get("bound")), back_kb("dom:back"), None, vec![])
}
fn resolve_zone_name_str(zones: Option<&Value>, zone_id: &str,
                         records: Option<&Value>) -> String {
    for z in lst(zones) {
        let zo = d(Some(z));
        if s(get(zo, "id")) == zone_id && truthy(get(zo, "name")) {
            return s(get(zo, "name"));
        }
    }
    for r in lst(records) {
        let ro = d(Some(r));
        if truthy(get(ro, "zone_name")) { return s(get(ro, "zone_name")); }
    }
    zone_id.to_string()
}
fn resolve_zone_name(inp: &Obj) -> Value {
    value(json!(resolve_zone_name_str(inp.get("zones"), &s(inp.get("zone_id")),
                                      inp.get("records"))), vec![])
}
fn zone_keyboard(zones_v: Option<&Value>) -> Value {
    let mut rows: Vec<Value> = Vec::new();
    for z in lst(zones_v) {
        let zo = d(Some(z));
        rows.push(json!([btn(&name_of(zo), &format!("dom:zone:{}", s(get(zo, "id"))))]));
    }
    rows.push(json!([btn("返回", "o:menu")]));
    Value::Array(rows)
}
fn handle_domain(inp: &Obj) -> Value {
    if has_error(inp) {
        if let Some(k) = err_kind(inp) {
            if k == "config" || k == "auth" {
                let kb = json!([[btn("添加凭据", "cf:add")], [btn("返回", "o:menu")]]);
                return reply(fmt_cf_error_text(&k), kb, Some(vec![]), vec![]);
            }
        }
        return reply(cf_or_plain(inp), back_kb("o:menu"), Some(vec![]), vec![]);
    }
    let zones = inp.get("zones").cloned().unwrap_or_else(|| json!([]));
    let zones_arr = if zones.is_array() { zones.clone() } else { json!([]) };
    reply(fmt_domain_zones_text(inp.get("zones")), zone_keyboard(inp.get("zones")),
          Some(vec!["store:domain_zones".into()]),
          vec![("store", json!({"domain_zones": zones_arr}))])
}
fn dns_hint_text(rtype: &str) -> String {
    match rtype.to_uppercase().as_str() {
        "A" => "请输入 IPv4 地址，例如 203.0.113.10。".into(),
        "AAAA" => "请输入 IPv6 地址，例如 2001:db8::10。".into(),
        "CNAME" => "请输入目标域名，例如 target.example.com。".into(),
        "TXT" => "请输入 TXT 内容。".into(),
        "MX" => "请输入邮件服务器域名，例如 mail.example.com。".into(),
        _ => "内容不能为空。".into(),
    }
}
fn dns_hint(inp: &Obj) -> Value {
    let t = or_s(&[inp.get("rtype"), inp.get("type")], "");
    reply(dns_hint_text(&t), back_kb("dom:back"), None, vec![])
}

fn valid_ipv4(text: &str) -> bool {
    let parts: Vec<&str> = text.split('.').collect();
    if parts.len() != 4 { return false; }
    for p in parts {
        if p.is_empty() || p.len() > 3 || !p.chars().all(|c| c.is_ascii_digit()) {
            return false;
        }
        if p.len() > 1 && p.starts_with('0') { return false; }
        if p.parse::<i64>().unwrap_or(999) > 255 { return false; }
    }
    true
}
fn valid_ipv6(text: &str) -> bool {
    if text.is_empty() || text.contains('%') { return false; }
    if text.matches("::").count() > 1 { return false; }
    fn group_ok(g: &str) -> bool {
        !g.is_empty() && g.len() <= 4 && g.chars().all(|c| c.is_ascii_hexdigit())
    }
    fn expand(mut groups: Vec<String>) -> Option<Vec<String>> {
        if let Some(last) = groups.last().cloned() {
            if last.contains('.') {
                if !valid_ipv4(&last) { return None; }
                let n = groups.len();
                groups[n - 1] = "0".into();
                groups.push("0".into());
            }
        }
        Some(groups)
    }
    if let Some(pos) = text.find("::") {
        let left = &text[..pos];
        let right = &text[pos + 2..];
        let lg: Vec<String> = if left.is_empty() { vec![] }
            else { left.split(':').map(|x| x.to_string()).collect() };
        let rg: Vec<String> = if right.is_empty() { vec![] }
            else { right.split(':').map(|x| x.to_string()).collect() };
        let lg = match expand(lg) { Some(v) => v, None => return false };
        let rg = match expand(rg) { Some(v) => v, None => return false };
        if lg.len() + rg.len() > 7 { return false; }
        return lg.iter().chain(rg.iter()).all(|g| group_ok(g));
    }
    let groups: Vec<String> = text.split(':').map(|x| x.to_string()).collect();
    let groups = match expand(groups) { Some(v) => v, None => return false };
    groups.len() == 8 && groups.iter().all(|g| group_ok(g))
}
fn validate_name_text(name_raw: &str) -> Option<String> {
    let name = name_raw.trim();
    if name == "@" { return None; }
    if name.is_empty() { return Some("名称不能为空。".into()); }
    if name.chars().count() > 253 { return Some("名称过长（最多 253 字符）。".into()); }
    if name.starts_with('-') || name.starts_with('.') {
        return Some("名称不能以 - 或 . 开头。".into());
    }
    if name.ends_with('.') { return Some("名称不能以 . 结尾。".into()); }
    if !name.chars().all(|c| c.is_ascii_alphanumeric() || "_.*-".contains(c)) {
        return Some("名称只能包含字母、数字、-、_、.、*。".into());
    }
    for label in name.split('.') {
        if label.is_empty() { return Some("名称不能有连续的点。".into()); }
        if label.chars().count() > 63 { return Some("名称每段最多 63 字符。".into()); }
        if label.starts_with('-') || label.ends_with('-') {
            return Some("名称每段不能以 - 开头或结尾。".into());
        }
    }
    None
}
fn validate_dns_name(inp: &Obj) -> Value {
    let err = validate_name_text(&s(inp.get("name")));
    let valid = err.is_none();
    value(match err { Some(e) => json!(e), None => Value::Null },
          vec![("valid", json!(valid))])
}
fn validate_content_text(rtype: &str, content_raw: &str) -> Option<String> {
    let content = content_raw.trim();
    if content.is_empty() { return Some("内容不能为空。".into()); }
    match rtype.to_uppercase().as_str() {
        "A" => if valid_ipv4(content) { None }
               else { Some("A 记录内容必须是合法 IPv4 地址。".into()) },
        "AAAA" => if valid_ipv6(content) { None }
                  else { Some("AAAA 记录内容必须是合法 IPv6 地址。".into()) },
        "CNAME" | "MX" => {
            let target = content.trim_end_matches('.');
            if target == "@" || validate_name_text(target).is_some() {
                Some("目标域名格式不正确。".into())
            } else { None }
        }
        _ => None,
    }
}
fn validate_dns_content(inp: &Obj) -> Value {
    let t = or_s(&[inp.get("rtype"), inp.get("type")], "");
    let err = validate_content_text(&t, &s(inp.get("content")));
    let valid = err.is_none();
    value(match err { Some(e) => json!(e), None => Value::Null },
          vec![("valid", json!(valid))])
}
fn dns_add_summary_text(zone_name: &str, draft: Option<&Obj>) -> String {
    let name = or_s(&[get(draft, "name")], "?");
    let shown = if name == "@" { format!("{}（根域名）", zone_name) } else { name };
    format!("📝 确认添加 DNS 记录？\n域名：{}\n类型：{}\n名称：{}\n内容：{}\nTTL 自动，代理关闭；如需开启代理请到 Cloudflare 面板修改。",
        zone_name, or_s(&[get(draft, "type")], "?"), shown,
        or_s(&[get(draft, "content")], "?"))
}
fn dns_add_summary(inp: &Obj) -> Value {
    let draft = d(inp.get("draft"));
    let fallback = or_s(&[get(draft, "zone_name")], "?");
    let zname = zone_display_name(inp.get("zone"), &fallback);
    reply(dns_add_summary_text(&zname, draft), back_kb("dom:back"), None, vec![])
}
fn records_keyboard(zone_id: &str) -> Value {
    json!([[btn("➕ 添加记录", &format!("dom:add:{}", zone_id)),
            btn("🗑️ 删除记录", &format!("dom:delpick:{}", zone_id))],
           [btn("返回", "dom:back")]])
}
fn bound_value(inp: &Obj) -> Value {
    if inp.contains_key("instances") && !matches!(inp.get("instances"), Some(Value::Null) | None) {
        Value::Object(bound_map(inp.get("instances")))
    } else {
        match inp.get("bound") {
            Some(Value::Object(o)) => Value::Object(o.clone()),
            _ => json!({}),
        }
    }
}
fn show_domain_records(inp: &Obj) -> Value {
    let zone_id = s(inp.get("zone_id"));
    if has_error(inp) {
        return reply(cf_or_plain(inp), back_kb("dom:back"), Some(vec![]), vec![]);
    }
    let records = match inp.get("records") {
        Some(Value::Array(a)) => Value::Array(a.clone()),
        _ => json!([]),
    };
    let bound = bound_value(inp);
    let zname = resolve_zone_name_str(inp.get("zones"), &zone_id, inp.get("records"));
    let zname = if zname.is_empty() { "?".to_string() } else { zname };
    reply(fmt_domain_records_text(&zname, inp.get("records"), inp.get("limit"),
                                  Some(&bound)),
          records_keyboard(&zone_id),
          Some(vec!["store:domain_records".into(), "ensure_bound_map".into()]),
          vec![("store", json!({"zone_id": zone_id, "records": records})),
               ("bound", bound)])
}
fn stored_records_value(stored: Option<&Value>, zone_id: &str) -> Option<Value> {
    let so = d(stored)?;
    if let Some(Value::Array(a)) = so.get("records") {
        if !truthy(so.get("zone_id")) || s(so.get("zone_id")) == zone_id {
            return Some(Value::Array(a.clone()));
        }
        return None;
    }
    match so.get(zone_id) {
        Some(Value::Array(a)) => Some(Value::Array(a.clone())),
        _ => None,
    }
}
fn stored_domain_records(inp: &Obj) -> Value {
    let zone_id = s(inp.get("zone_id"));
    let v = stored_records_value(inp.get("stored"), &zone_id).unwrap_or(Value::Null);
    value(v, vec![("zone_id", json!(zone_id))])
}
fn dns_add_do(inp: &Obj) -> Value {
    let zone_id = s(inp.get("zone_id"));
    let draft = d(inp.get("draft"));
    if zone_id.is_empty() || !truthy(get(draft, "type"))
        || !truthy(get(draft, "name")) || !truthy(get(draft, "content")) {
        return reply(EXPIRED.into(), back_kb("dom:back"),
                     Some(vec!["pop:draft".into()]), vec![]);
    }
    let call = format!("create_record:{}:{}:{}", zone_id,
                       s(get(draft, "type")), s(get(draft, "name")));
    if has_error(inp) {
        return reply(cf_or_plain(inp), back_kb("dom:back"), Some(vec![call]), vec![]);
    }
    let zname = resolve_zone_name_str(inp.get("zones"), &zone_id, inp.get("records"));
    reply(format!("✅ 已添加 {} 记录 {} → {}（{}）。",
                  s(get(draft, "type")), s(get(draft, "name")),
                  s(get(draft, "content")), zname),
          records_keyboard(&zone_id),
          Some(vec![call, "pop:draft".into(), "show_records".into()]), vec![])
}
fn dns_delete_pick(inp: &Obj) -> Value {
    let zone_id = s(inp.get("zone_id"));
    let mut calls: Vec<String> = Vec::new();
    let records_v = match stored_records_value(inp.get("stored"), &zone_id) {
        Some(v) => v,
        None => {
            calls.push("fetch_records".into());
            calls.push("store:domain_records".into());
            match inp.get("records") {
                Some(Value::Array(a)) => Value::Array(a.clone()),
                _ => json!([]),
            }
        }
    };
    if has_error(inp) {
        return reply(cf_or_plain(inp), back_kb("dom:back"), Some(calls), vec![]);
    }
    let zname = resolve_zone_name_str(inp.get("zones"), &zone_id, Some(&records_v));
    let records = lst(Some(&records_v));
    if records.is_empty() {
        return reply(format!("🌐 {}：没有可删除的 DNS 记录。", zname),
                     records_keyboard(&zone_id), Some(calls), vec![]);
    }
    let bound = bound_value(inp);
    let mut rows: Vec<Value> = Vec::new();
    for (i, r) in records.iter().enumerate() {
        rows.push(json!([btn(&format!("🗑️ {}", record_line(d(Some(r)), Some(&bound))),
                             &format!("dom:del:{}:{}", zone_id, i))]));
    }
    rows.push(json!([btn("返回", &format!("dom:zone:{}", zone_id))]));
    calls.push("ensure_bound_map".into());
    reply(format!("🗑️ 选择要删除的记录（{}）：", zname),
          Value::Array(rows), Some(calls), vec![("bound", bound)])
}
fn pick_record(inp: &Obj) -> Option<(usize, Obj)> {
    let records = lst(inp.get("records"));
    let mut idx = parse_int(inp.get("idx"))?;
    if idx < 0 { idx += records.len() as i64; }
    if idx < 0 || idx as usize >= records.len() { return None; }
    let rec = d(Some(records[idx as usize])).cloned().unwrap_or_default();
    Some((idx as usize, rec))
}
fn dns_delete_confirm(inp: &Obj) -> Value {
    let (idx, record) = match pick_record(inp) {
        Some(v) => v,
        None => return reply(EXPIRED.into(), back_kb("dom:back"), Some(vec![]), vec![]),
    };
    let zone_id = or_s(&[inp.get("zone_id"), record.get("zone_id")], "");
    let zname = resolve_zone_name_str(inp.get("zones"), &zone_id, inp.get("records"));
    let bound = bound_value(inp);
    let rtype = s(record.get("type")).to_uppercase();
    let warning = if rtype == "A" && is_bound(Some(&record), Some(&bound)) {
        "⚠️ 该记录绑定本账号实例，删除后域名将无法解析到该实例。"
    } else if rtype == "A" || rtype == "AAAA" {
        "⚠️ 删除后该名称将无法解析。"
    } else { "⚠️ 删除后立即生效。" };
    let kb = json!([[btn("确认删除", &format!("dom:del:yes:{}:{}", zone_id, idx)),
                     btn("取消", &format!("dom:zone:{}", zone_id))]]);
    reply(format!("🗑️ 确认删除 DNS 记录？\n域名：{}\n{}\n{}",
                  zname, record_line(Some(&record), Some(&bound)), warning),
          kb, Some(vec![]), vec![])
}
fn dns_delete_do(inp: &Obj) -> Value {
    let (_idx, record) = match pick_record(inp) {
        Some(v) => v,
        None => return reply(EXPIRED.into(), back_kb("dom:back"), Some(vec![]), vec![]),
    };
    let zone_id = or_s(&[inp.get("zone_id"), record.get("zone_id")], "");
    let call = format!("delete_record:{}", s(record.get("id")));
    if has_error(inp) {
        return reply(cf_or_plain(inp), back_kb("dom:back"), Some(vec![call]), vec![]);
    }
    reply(format!("🗑️ 已删除记录：{}", record_line(Some(&record), None)),
          records_keyboard(&zone_id),
          Some(vec![call, "show_records".into()]), vec![])
}
fn draft_obj(inp: &Obj) -> Obj {
    d(inp.get("draft")).cloned().unwrap_or_default()
}
fn dns_add_name_input(inp: &Obj) -> Value {
    let draft = draft_obj(inp);
    let text = s(inp.get("text")).trim().to_string();
    if !truthy(draft.get("zone_id")) || !truthy(draft.get("type")) {
        return reply(EXPIRED.into(), back_kb("dom:back"),
                     Some(vec!["pop:draft".into()]), vec![]);
    }
    if let Some(err) = validate_name_text(&text) {
        return reply(format!("❌ {}\n请输入记录名称（@ 表示根域名），例如 www。", err),
                     json!([[btn("取消", "dom:back")]]), Some(vec![]),
                     vec![("pending", json!({"kind": "dns_add_name",
                                             "draft": Value::Object(draft)}))]);
    }
    let mut nd = draft.clone();
    nd.insert("name".into(), json!(text));
    let hint = dns_hint_text(&s(nd.get("type")));
    reply(hint, json!([[btn("取消", "dom:back")]]), Some(vec![]),
          vec![("pending", json!({"kind": "dns_add_content",
                                  "draft": Value::Object(nd.clone())})),
               ("draft", Value::Object(nd))])
}
fn dns_add_content_input(inp: &Obj) -> Value {
    let draft = draft_obj(inp);
    let text = s(inp.get("text")).trim().to_string();
    if !truthy(draft.get("zone_id")) || !truthy(draft.get("type"))
        || !truthy(draft.get("name")) {
        return reply(EXPIRED.into(), back_kb("dom:back"),
                     Some(vec!["pop:draft".into()]), vec![]);
    }
    if let Some(err) = validate_content_text(&s(draft.get("type")), &text) {
        return reply(format!("❌ {}\n{}", err, dns_hint_text(&s(draft.get("type")))),
                     json!([[btn("取消", "dom:back")]]), Some(vec![]),
                     vec![("pending", json!({"kind": "dns_add_content",
                                             "draft": Value::Object(draft)}))]);
    }
    let mut nd = draft.clone();
    nd.insert("content".into(), json!(text));
    let zone_id = s(nd.get("zone_id"));
    let zname = resolve_zone_name_str(inp.get("zones"), &zone_id, inp.get("records"));
    let kb = json!([[btn("确认添加", &format!("dom:add:confirm:{}", zone_id)),
                     btn("取消", &format!("dom:zone:{}", zone_id))]]);
    reply(dns_add_summary_text(&zname, Some(&nd)), kb, Some(vec![]),
          vec![("draft", Value::Object(nd))])
}

fn with_fields(inp: &Obj, fields: Vec<(&str, Value)>) -> Obj {
    let mut o = inp.clone();
    for (k, v) in fields { o.insert(k.into(), v); }
    o
}
fn domain_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() < 2 || parts[0] != "dom" {
        return reply(PARAM_BAD.into(), back_kb("o:menu"), Some(vec![]), vec![]);
    }
    match parts[1] {
        "back" if parts.len() == 2 => reply(
            fmt_domain_zones_text(inp.get("zones")), zone_keyboard(inp.get("zones")),
            Some(vec!["handle_domain".into()]), vec![]),
        "zone" if parts.len() == 3 => show_domain_records(
            &with_fields(inp, vec![("zone_id", json!(parts[2]))])),
        "add" if parts.len() == 3 => {
            let zone_id = parts[2];
            let mut rows: Vec<Value> = DNS_ADD_TYPES.iter().map(|t|
                json!([btn(t, &format!("dom:addtype:{}:{}", zone_id, t))])).collect();
            rows.push(json!([btn("返回", &format!("dom:zone:{}", zone_id))]));
            reply("➕ 选择要添加的记录类型：".into(), Value::Array(rows),
                  Some(vec![]), vec![])
        }
        "add" if parts.len() == 4 && parts[2] == "confirm" => dns_add_do(
            &with_fields(inp, vec![("zone_id", json!(parts[3]))])),
        "addtype" if parts.len() == 4 => {
            let zone_id = parts[2];
            let rtype = parts[3].to_uppercase();
            if !DNS_ADD_TYPES.contains(&rtype.as_str()) {
                return reply(PARAM_BAD.into(), back_kb("dom:back"), Some(vec![]), vec![]);
            }
            let draft = json!({"zone_id": zone_id, "type": rtype});
            reply("请输入记录名称（@ 表示根域名），例如 www。".into(),
                  json!([[btn("取消", &format!("dom:zone:{}", zone_id))]]),
                  Some(vec![]),
                  vec![("pending", json!({"kind": "dns_add_name", "draft": draft.clone()})),
                       ("draft", draft)])
        }
        "delpick" if parts.len() == 3 => dns_delete_pick(
            &with_fields(inp, vec![("zone_id", json!(parts[2]))])),
        "del" if parts.len() == 4 => dns_delete_confirm(&with_fields(inp,
            vec![("zone_id", json!(parts[2])), ("idx", json!(parts[3]))])),
        "del" if parts.len() == 5 && parts[2] == "yes" => dns_delete_do(
            &with_fields(inp, vec![("zone_id", json!(parts[3])),
                                   ("idx", json!(parts[4]))])),
        _ => reply(PARAM_BAD.into(), back_kb("dom:back"), Some(vec![]), vec![]),
    }
}
fn delete_secret_message(inp: &Obj) -> Value {
    if !truthy(inp.get("msg_present")) {
        return value(Value::Null, vec![("calls", json!(Vec::<String>::new())),
                                       ("logs", json!(Vec::<String>::new()))]);
    }
    let logs: Vec<String> = if has_error(inp) {
        vec!["delete_secret_failed".into()]
    } else { vec![] };
    value(json!(true), vec![("calls", json!(["delete_message"])), ("logs", json!(logs))])
}
fn cf_extract_pick(inp: &Obj) -> Value {
    if has_error(inp) {
        return reply(cf_or_plain(inp), back_kb("o:menu"), Some(vec![]), vec![]);
    }
    let mut hosts: Vec<Value> = Vec::new();
    for inst in lst(inp.get("instances")) {
        let io = d(Some(inst));
        let ip = or_s(&[get(io, "public-ip"), get(io, "public_ip")], "");
        if s(get(io, "state")).to_uppercase() == "RUNNING" && !ip.is_empty() {
            let mut h = Map::new();
            h.insert("id".into(), get(io, "id").cloned().unwrap_or(Value::Null));
            h.insert("name".into(), get(io, "name").cloned().unwrap_or(Value::Null));
            h.insert("ip".into(), json!(ip));
            hosts.push(Value::Object(h));
        }
    }
    if hosts.is_empty() {
        return reply("❌ 没有运行中且有公网 IP 的实例，请换一台或先开机。".into(),
                     back_kb("o:menu"), Some(vec![]), vec![]);
    }
    let mut rows: Vec<Value> = Vec::new();
    for (i, h) in hosts.iter().enumerate() {
        let ho = d(Some(h));
        rows.push(json!([btn(&format!("{}（{}）", name_of(ho), s(get(ho, "ip"))),
                             &format!("cf:extract:run:{}", i))]));
    }
    rows.push(json!([btn("返回", "cf:manage")]));
    reply("🔑 选择服务器，从其 1.sh 提取 Cloudflare 凭据：".into(),
          Value::Array(rows), Some(vec!["store:cf_hosts".into()]),
          vec![("store", json!({"hosts": hosts}))])
}
fn cf_extract_run(inp: &Obj) -> Value {
    let hosts = lst(inp.get("hosts"));
    let idx = parse_int(inp.get("idx"));
    let host = match idx {
        Some(i) if i >= 0 && (i as usize) < hosts.len() =>
            d(Some(hosts[i as usize])).cloned().unwrap_or_default(),
        _ => return reply("❌ 该服务器不在列表中，请重新选择。".into(),
                          back_kb("cf:manage"), Some(vec![]), vec![]),
    };
    let label = or_s(&[host.get("name"), host.get("ip")], "?");
    if !truthy(inp.get("guard_host")) {
        return reply(format!("❌ 无法连接「{}」：未配置 SSH 密钥。", label),
                     back_kb("cf:manage"), Some(vec![]), vec![]);
    }
    let calls = vec![format!("reply:提取中:{}", label), "extract_cf".to_string()];
    let extract = d(inp.get("extract"));
    if truthy(get(extract, "error")) || has_error(inp) {
        let msg = or_s(&[get(extract, "error")], "");
        let msg = if msg.is_empty() {
            let t = err_text(inp);
            if t.is_empty() { "提取失败".to_string() } else { t }
        } else { msg };
        return reply(format!("⏳ 正在从「{}」提取…\n❌ {}", label, msg),
                     back_kb("cf:manage"), Some(calls), vec![]);
    }
    let validate = match inp.get("validate") {
        None => true,
        Some(v) => truthy(Some(v)),
    };
    if !validate {
        let mut c = calls.clone(); c.push("validate_cf".into());
        return reply(format!("⏳ 正在从「{}」提取…\n❌ 提取到的凭据校验没通过，未保存。", label),
                     back_kb("cf:manage"), Some(c), vec![]);
    }
    let masked = s(inp.get("masked"));
    let masked = if masked.is_empty() { "***".to_string() } else { masked };
    let mut c = calls;
    c.push("validate_cf".into()); c.push("save_cf".into()); c.push("handle_domain".into());
    reply(format!("✅ 已从「{}」提取并保存 Cloudflare 凭据（{}）。", label, masked),
          zone_keyboard(inp.get("zones")), Some(c), vec![])
}
fn cf_callback(inp: &Obj) -> Value {
    let data = s(inp.get("data"));
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() < 2 || parts[0] != "cf" {
        return reply(PARAM_BAD.into(), back_kb("o:menu"), Some(vec![]), vec![]);
    }
    match parts[1] {
        "cancel" => reply("已取消。".into(), back_kb("o:menu"),
                          Some(vec!["pop:pending".into()]), vec![]),
        "manage" if parts.len() == 2 => {
            let kb = json!([[btn("添加凭据", "cf:add"),
                             btn("从服务器提取", "cf:extract:pick")],
                            [btn("删除凭据", "cf:delete"), btn("返回", "o:menu")]]);
            reply(fmt_cf_status_text(inp), kb, Some(vec![]), vec![])
        }
        "add" if parts.len() == 2 => {
            let kb = json!([[btn("API Token", "cf:add:token")],
                            [btn("Global API Key", "cf:add:key")],
                            [btn("返回", "cf:manage")]]);
            reply("🔑 选择添加方式：".into(), kb, Some(vec![]), vec![])
        }
        "add" if parts.len() == 3 && (parts[2] == "token" || parts[2] == "key") => {
            let (kind, prompt) = if parts[2] == "token" {
                ("cf_token", "请发送 Cloudflare API Token（发送后自动删除该消息）。")
            } else {
                ("cf_key", "请发送 Cloudflare Global API Key（发送后自动删除该消息）。")
            };
            reply(prompt.into(), json!([[btn("取消", "cf:cancel")]]), Some(vec![]),
                  vec![("pending", json!({"kind": kind}))])
        }
        "delete" if parts.len() == 2 => {
            let kb = json!([[btn("确认删除", "cf:delete:yes"),
                             btn("取消", "cf:manage")]]);
            reply("🗑️ 确认删除已保存的 Cloudflare 凭据？".into(), kb,
                  Some(vec![]), vec![])
        }
        "delete" if parts.len() == 3 && parts[2] == "yes" => {
            if s(inp.get("source")) == "file" {
                return reply("⚠️ 当前凭据来自文件回落，面板删除不会清除文件凭据。".into(),
                             back_kb("cf:manage"), Some(vec![]), vec![]);
            }
            reply("✅ 已删除 Cloudflare 凭据。".into(), back_kb("cf:manage"),
                  Some(vec!["clear_cf".into()]), vec![])
        }
        "extract" if parts.len() == 3 && parts[2] == "pick" => {
            let ready = match inp.get("extract_ready") {
                None => true, Some(v) => truthy(Some(v)),
            };
            if !ready {
                return reply("❌ 提取功能未就绪。".into(), back_kb("cf:manage"),
                             Some(vec![]), vec![]);
            }
            cf_extract_pick(inp)
        }
        "extract" if parts.len() == 4 && parts[2] == "run" => {
            let ready = match inp.get("extract_ready") {
                None => true, Some(v) => truthy(Some(v)),
            };
            if !ready {
                return reply("❌ 提取功能未就绪。".into(), back_kb("cf:manage"),
                             Some(vec![]), vec![]);
            }
            cf_extract_run(&with_fields(inp, vec![("idx", json!(parts[3]))]))
        }
        _ => reply(PARAM_BAD.into(), back_kb("cf:manage"), Some(vec![]), vec![]),
    }
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "cf_client_state" => cf_client_state(inp),
        "fmt_cf_status" => fmt_cf_status(inp),
        "fmt_cf_error" => fmt_cf_error(inp),
        "fmt_domain_zones" => fmt_domain_zones(inp),
        "fmt_domain_record_line" => fmt_domain_record_line(inp),
        "bound_map_from_instances" => bound_map_from_instances(inp),
        "bound_map_cached" => bound_map_cached(inp),
        "ensure_bound_cached" => ensure_bound_cached(inp),
        "fmt_domain_records" => fmt_domain_records(inp),
        "resolve_zone_name" => resolve_zone_name(inp),
        "handle_domain" => handle_domain(inp),
        "dns_hint" => dns_hint(inp),
        "validate_dns_name" => validate_dns_name(inp),
        "validate_dns_content" => validate_dns_content(inp),
        "dns_add_summary" => dns_add_summary(inp),
        "show_domain_records" => show_domain_records(inp),
        "stored_domain_records" => stored_domain_records(inp),
        "dns_add_do" => dns_add_do(inp),
        "dns_delete_pick" => dns_delete_pick(inp),
        "dns_delete_confirm" => dns_delete_confirm(inp),
        "dns_delete_do" => dns_delete_do(inp),
        "dns_add_name_input" => dns_add_name_input(inp),
        "dns_add_content_input" => dns_add_content_input(inp),
        "domain_callback" => domain_callback(inp),
        "delete_secret_message" => delete_secret_message(inp),
        "cf_extract_pick" => cf_extract_pick(inp),
        "cf_extract_run" => cf_extract_run(inp),
        "cf_callback" => cf_callback(inp),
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
    #[test]
    fn ipv4_checks() {
        assert!(valid_ipv4("203.0.113.10"));
        assert!(!valid_ipv4("999.0.113.10"));
        assert!(!valid_ipv4("01.2.3.4"));
    }
    #[test]
    fn ipv6_checks() {
        assert!(valid_ipv6("2001:db8::10"));
        assert!(valid_ipv6("::1"));
        assert!(!valid_ipv6("2001:db8:::1"));
        assert!(!valid_ipv6("2001:db8::g"));
    }
    #[test]
    fn name_checks() {
        assert!(validate_name_text("@").is_none());
        assert!(validate_name_text("www.example.com").is_none());
        assert!(validate_name_text("-bad.example.com").is_some());
    }
    #[test]
    fn bound_skips_terminated() {
        let inp: Value = json!([{"name": "old", "state": "TERMINATED",
                                 "public-ip": "203.0.113.12"}]);
        assert!(bound_map(Some(&inp)).is_empty());
    }
}
