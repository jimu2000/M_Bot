use serde_json::{json, Map, Value};
use std::io::{self, Read};

const MAX_DESCRIPTION_LEN: usize = 400;
const MAX_DISPLAY_NAME_LEN: usize = 255;
const DEFAULT_CHANGEIP_RETRIES: i64 = 10;
const MAX_CHANGEIP_RETRIES: i64 = 200;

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
fn parse_float(v: &Value, default: Option<f64>) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64().or(default),
        Value::String(t) => t.trim().parse::<f64>().ok().or(default),
        _ => default,
    }
}
fn fmt_num(v: f64) -> String {
    if v == v.trunc() { format!("{}", v as i64) }
    else {
        let t = format!("{}", v);
        t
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
fn cancel_kb() -> Value { json!([[btn("❌ 取消", "x")]]) }
fn confirm_kb(kind: &str, target: &str) -> Value {
    json!([[btn("✅ 确认", &format!("confirm:{}:{}", kind, target))],
           [btn("❌ 取消", "x")]])
}
fn reply(text: &str, keyboard: Value, extra: Map<String, Value>) -> Value {
    let mut r = Map::new();
    r.insert("ok".into(), json!(true));
    r.insert("action".into(), json!("reply"));
    r.insert("text".into(), json!(text));
    r.insert("keyboard".into(), keyboard);
    for (k, v) in extra { r.insert(k, v); }
    Value::Object(r)
}
fn extra(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}
fn silent(extra_map: Map<String, Value>) -> Value {
    let mut r = Map::new();
    r.insert("ok".into(), json!(true));
    r.insert("action".into(), json!("silent"));
    r.insert("text".into(), json!(""));
    r.insert("keyboard".into(), json!([]));
    for (k, v) in extra_map { r.insert(k, v); }
    Value::Object(r)
}
fn text_of(inp: &Map<String, Value>) -> String {
    s(&or_val(&[get(inp, "text"), get(inp, "value")])).trim().to_string()
}
fn name_of(item: &Value) -> String {
    let m = d(item);
    let v = or_val(&[get(&m, "name"), get(&m, "display_name"), get(&m, "display-name")]);
    if truthy(&v) { s(&v) } else { "?".into() }
}
fn valid_email(text: &str, inp: &Map<String, Value>) -> bool {
    if inp.contains_key("valid") { return truthy(&get(inp, "valid")); }
    if text.contains(char::is_whitespace) { return false; }
    let parts: Vec<&str> = text.split('@').collect();
    parts.len() == 2 && !parts[0].is_empty() && parts[1].contains('.')
        && !parts[1].starts_with('.') && !parts[1].ends_with('.')
}
fn denied_text(inp: &Map<String, Value>) -> String {
    match inp.get("denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        Some(v) if truthy(v) => "❌ 当前账号没有权限执行该操作。".into(),
        _ => String::new(),
    }
}
fn protected_text(name: &str) -> String {
    format!("❌「{}」是受保护的高级管理员账号，不能在 M_Bot 里修改、删除或增删凭据。", name)
}
fn dispatch_kind(kind: &str) -> &'static str {
    match kind {
        "reauth" => "reauth_text_input",
        "guard_threshold" => "guard_threshold_input",
        "ssl_add" | "ssl" => "ssl_text_input",
        "bark_url" => "bark_url_text_input",
        "bark_key" => "bark_key_text_input",
        "gfw_key" => "gfw_key_text_input",
        "email_sender" => "email_sender_input",
        "fw_port" => "fw_port_input",
        "fw_source" => "fw_source_input",
        "tf_cidr" => "tf_cidr_input",
        "em_domain" => "em_domain_input",
        "cf_token" | "cf_key" | "cf_email" => "cf_text_input",
        "dns_name" | "dns_content" => "dns_text_input",
        "rename" => "rename_input",
        "dd_password" => "dd_password_input",
        _ => "unknown_text_input",
    }
}

fn text_input_dispatch(inp: &Map<String, Value>) -> Value {
    let pending = get(inp, "pending");
    if !truthy(&pending) { return silent(extra(vec![("pending", pending)])); }
    if truthy(&get(inp, "bd_zone")) { return silent(extra(vec![("pending", pending)])); }
    let text = text_of(inp);
    let kind = s(&get(&d(&pending), "kind"));
    let calls: Vec<Value> = if truthy(&get(inp, "chat")) {
        vec![json!("delete_prompts")] } else { vec![] };
    if kind.starts_with("boot_") {
        return json!({"ok": true, "action": "boot_form", "text": text,
            "keyboard": [], "pending": null, "kind": kind, "calls": calls});
    }
    json!({"ok": true, "action": "dispatch", "op": dispatch_kind(&kind),
        "text": text, "keyboard": [], "pending": null, "kind": kind,
        "calls": calls})
}

fn reauth_text_input(inp: &Map<String, Value>) -> Value {
    json!({"ok": true, "action": "reauth", "text": "", "keyboard": [],
        "pending": null,
        "password_present": truthy(&get(inp, "password_present")),
        "calls": ["delete_secret_message"]})
}

fn guard_threshold_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let raw = or_val(&[get(inp, "threshold"), json!(text_of(inp))]);
    let threshold = parse_float(&raw, None);
    match threshold {
        None => reply("❌ 阈值必须是正数（GB），请重新输入。", cancel_kb(),
            extra(vec![("pending", json!({"kind": "guard_threshold"})),
                       ("cfg", Value::Object(cfg))])),
        Some(t) if t <= 0.0 => reply("❌ 阈值必须是正数（GB），请重新输入。",
            cancel_kb(),
            extra(vec![("pending", json!({"kind": "guard_threshold"})),
                       ("cfg", Value::Object(cfg))])),
        Some(t) => {
            cfg.insert("threshold".into(),
                if t == t.trunc() { json!(t as i64) } else { json!(t) });
            if truthy(&get(inp, "chat")) {
                cfg.insert("chat".into(), get(inp, "chat"));
            }
            reply(&format!("✅ 流量看门狗阈值已设为 {}GB。", fmt_num(t)),
                back_kb("o:guard"),
                extra(vec![("pending", Value::Null),
                           ("cfg", Value::Object(cfg)),
                           ("calls", json!(["save", "handle_guard"]))]))
        }
    }
}

fn ssl_text_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let raw = or_val(&[get(inp, "domain"), json!(text_of(inp))]);
    let domain = s(&raw).trim().to_lowercase().trim_end_matches('.').to_string();
    let valid = if inp.contains_key("valid") { truthy(&get(inp, "valid")) } else {
        domain.contains('.')
            && domain.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-')
            && domain.chars().next().map(|c| c.is_ascii_alphanumeric()).unwrap_or(false)
            && domain.chars().last().map(|c| c.is_ascii_alphanumeric()).unwrap_or(false)
    };
    if !valid {
        return reply(&format!("❌ 域名格式不正确：{}", domain), back_kb("o:ssl"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    let mut domains: Vec<String> = lst(&get(&cfg, "domains")).iter().map(|x| s(x)).collect();
    if domains.contains(&domain) {
        return reply(&format!("域名 {} 已在监控列表中。", domain), back_kb("o:ssl"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    domains.push(domain.clone());
    cfg.insert("domains".into(), json!(domains));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    reply(&format!("✅ 已添加 SSL 监控域名：{}", domain), back_kb("o:ssl"),
        extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null),
                   ("calls", json!(["save", "handle_ssl"]))]))
}

fn bark_url_text_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let text = text_of(inp);
    if !(text.starts_with("http://") || text.starts_with("https://")) {
        return reply("❌ Bark 地址格式不正确，应以 http:// 或 https:// 开头。",
            back_kb("o:bark"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    cfg.insert("url".into(), json!(text));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    if stage(inp).as_deref() == Some("value") {
        return reply(&fmt_error(inp), back_kb("o:bark"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    let (scheme, rest) = text.split_once("://").unwrap();
    let masked = if rest.contains('/') {
        format!("{}://{}/***", scheme, rest.split('/').next().unwrap())
    } else { text.clone() };
    reply(&format!("✅ Bark 地址已保存：{}", masked), back_kb("o:bark"),
        extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null),
                   ("calls", json!(["save"]))]))
}

fn bark_key_text_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let n = parse_int(&get(inp, "text_len"), None)
        .unwrap_or_else(|| text_of(inp).chars().count() as i64);
    if n != 32 {
        return reply("❌ 加密钥必须是 32 位，请重新输入（不会回显）。",
            back_kb("o:bark"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    cfg.insert("key_len".into(), json!(32));
    cfg.insert("key_present".into(), json!(true));
    if truthy(&get(inp, "chat")) { cfg.insert("chat".into(), get(inp, "chat")); }
    if stage(inp).as_deref() == Some("value") {
        let t = err_text(inp);
        return reply(&format!("❌ 保存失败：{}",
                if t.is_empty() { "请稍后再试。".to_string() } else { t }),
            back_kb("o:bark"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    reply("✅ Bark 加密钥已保存（不会回显）。", back_kb("o:bark"),
        extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null),
                   ("calls", json!(["save"]))]))
}

fn gfw_key_text_input(inp: &Map<String, Value>) -> Value {
    let mut cfg = d(&get(inp, "cfg"));
    let text = text_of(inp);
    if text.chars().count() < 8 || text.chars().any(|c| c.is_whitespace()) {
        return reply("❌ Key 格式不正确：至少 8 位且不能含空白，请重新输入（不会回显）。",
            back_kb("o:autoip"),
            extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null)]));
    }
    cfg.insert("key_present".into(), json!(true));
    cfg.insert("configured".into(), json!(true));
    reply("✅ GFW 检测 Key 已保存，将每 30 分钟自动检查（不会回显）。",
        back_kb("o:autoip"),
        extra(vec![("cfg", Value::Object(cfg)), ("pending", Value::Null),
                   ("calls", json!(["save", "autoip"]))]))
}

fn email_sender_input(inp: &Map<String, Value>) -> Value {
    let text = text_of(inp);
    if !valid_email(&text, inp) {
        return reply(&format!("❌ 邮箱格式不正确：{}", text), back_kb("o:email"),
            extra(vec![("pending", Value::Null)]));
    }
    reply(&format!("确认添加发件人 {}？", text), confirm_kb("createsender", &text),
        extra(vec![("pending", json!({"kind": "createsender", "sender": text})),
                   ("register", json!({"kind": "createsender", "target": text}))]))
}

fn fw_port_input(inp: &Map<String, Value>) -> Value {
    let mut pending = d(&get(inp, "pending"));
    if !truthy(&get(&pending, "instance")) {
        return reply("该操作已过期，请重新打开防火墙菜单。", back_kb("o:menu"),
            extra(vec![("pending", Value::Null)]));
    }
    let raw = or_val(&[get(inp, "port"), json!(text_of(inp))]);
    let port = parse_int(&raw, Some(-1)).unwrap_or(-1);
    if !(1..=65535).contains(&port) {
        return reply("❌ 端口必须是 1–65535 的整数，请重新输入。", cancel_kb(),
            extra(vec![("pending", Value::Object(pending))]));
    }
    pending.insert("port".into(), json!(port));
    let name_v = or_val(&[get(&pending, "name"), get(&pending, "instance")]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    let kb = json!([[btn("🌐 本机出口 IP", "fw:source:browser")],
                    [btn("✏️ 自定义来源", "fw:source:custom")],
                    [btn("❌ 取消", "x")]]);
    reply(&format!("实例 {}，端口 {}，请选择放行来源：", name, port), kb,
        extra(vec![("pending", Value::Object(pending))]))
}

fn fw_source_input(inp: &Map<String, Value>) -> Value {
    let mut pending = d(&get(inp, "pending"));
    let kind = s(&get(inp, "kind"));
    if !truthy(&get(&pending, "instance")) || !truthy(&get(&pending, "port")) {
        return reply("该操作已过期，请重新打开防火墙菜单。", back_kb("o:menu"),
            extra(vec![("pending", Value::Null)]));
    }
    if stage(inp).as_deref() == Some("value") {
        return reply(&fmt_error(inp), cancel_kb(),
            extra(vec![("pending", Value::Object(pending))]));
    }
    let source = s(&or_val(&[get(inp, "source"), get(inp, "client_ip"),
                              json!(text_of(inp))]));
    pending.insert("kind".into(), json!(kind));
    pending.insert("source".into(), json!(source));
    let name_v = or_val(&[get(&pending, "name"), get(&pending, "instance")]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    let inst = s(&get(&pending, "instance"));
    reply(&format!("预览：实例 {} 放行端口 {}，来源 {}。确认添加？",
            name, s(&get(&pending, "port")),
            if source.is_empty() { "任意".to_string() } else { source }),
        confirm_kb("fwrule", &inst),
        extra(vec![("pending", Value::Object(pending)),
                   ("register", json!({"kind": "fwrule", "target": inst}))]))
}

fn tf_cidr_input(inp: &Map<String, Value>) -> Value {
    if stage(inp).as_deref() == Some("value") {
        return reply(&fmt_error(inp), cancel_kb(),
            extra(vec![("pending", json!({"kind": "tf_cidr"}))]));
    }
    let source = s(&or_val(&[get(inp, "source"), json!(text_of(inp))]));
    let pending = json!({"kind": "tftp", "custom": source, "source": source,
        "profile": get(inp, "profile"), "region": get(inp, "region")});
    let kb = json!([[btn("30 分钟", "tf:on:custom:30")],
                    [btn("60 分钟", "tf:on:custom:60")],
                    [btn("❌ 取消", "x")]]);
    reply(&format!("来源 {}，请选择 TFTP 开启时长（分钟）：",
            if source.is_empty() { "任意".to_string() } else { source }),
        kb, extra(vec![("pending", pending)]))
}

fn em_domain_input(inp: &Map<String, Value>) -> Value {
    let text = text_of(inp);
    let domain = d(&get(inp, "domain"));
    let name_v = or_val(&[get(&domain, "name"), json!(text.clone())]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    if inp.contains_key("valid") && !truthy(&get(inp, "valid")) {
        return reply(&format!("❌ 域名格式不正确：{}", text), back_kb("o:email"),
            extra(vec![("pending", Value::Null)]));
    }
    if matches!(stage(inp).as_deref(), Some("value") | Some("other")) {
        return reply(&fmt_error(inp), back_kb("o:email"),
            extra(vec![("pending", Value::Null)]));
    }
    let dkim = d(&get(inp, "dkim"));
    let created = truthy(&get(inp, "created"));
    let records = if truthy(&Value::Object(dkim.clone())) {
        lst(&get(inp, "records")) } else { vec![] };
    let selector_v = or_val(&[get(&dkim, "selector")]);
    let selector = if truthy(&selector_v) { s(&selector_v) } else { "?".into() };
    let mut lines = vec![format!("✅ 域名 {} 已添加，DKIM {}（selector：{}）。",
        name, if created { "新建" } else { "已有" }, selector)];
    for r in &records {
        let r = d(r);
        lines.push(format!("• {} {} {}", s(&get(&r, "type")),
            s(&get(&r, "name")), s(&get(&r, "content"))));
    }
    lines.push("请在菜单 50 查看邮件域名与 DNS 记录。".into());
    reply(&lines.join("\n"), back_kb("o:email"),
        extra(vec![("pending", Value::Null),
                   ("domain", Value::Object(domain)),
                   ("records", Value::Array(records))]))
}

fn user_text_input(inp: &Map<String, Value>) -> Value {
    let kind = s(&get(inp, "kind"));
    let text = text_of(inp);
    let user = get(inp, "user");
    if !truthy(&user) {
        return reply("该用户不存在，请重新打开云账户。", back_kb("o:users"),
            extra(vec![("pending", Value::Null)]));
    }
    let name = name_of(&user);
    if truthy(&get(inp, "protected")) {
        return reply(&protected_text(&name), back_kb("o:users"),
            extra(vec![("pending", Value::Null)]));
    }
    let denied = denied_text(inp);
    match kind.as_str() {
        "desc" => {
            if !denied.is_empty() {
                return reply(&denied, back_kb("o:users"),
                    extra(vec![("pending", Value::Null)]));
            }
            if text.is_empty() {
                return reply("❌ 描述不能为空，请重新输入。", cancel_kb(),
                    extra(vec![("pending", json!({"kind": "user_desc"}))]));
            }
            if text.chars().count() > MAX_DESCRIPTION_LEN {
                return reply(&format!("❌ 描述过长（上限 {} 字符），请重新输入。",
                        MAX_DESCRIPTION_LEN), cancel_kb(),
                    extra(vec![("pending", json!({"kind": "user_desc"}))]));
            }
            reply(&format!("确认把 {} 的描述改为：{}？", name, text),
                confirm_kb("userdesc", &name),
                extra(vec![("pending", json!({"kind": "userdesc", "desc": text})),
                           ("register", json!({"kind": "userdesc", "target": name}))]))
        }
        "email" => {
            if !denied.is_empty() {
                return reply(&denied, back_kb("o:users"),
                    extra(vec![("pending", Value::Null)]));
            }
            if !valid_email(&text, inp) {
                return reply(&format!("❌ 邮箱格式不正确：{}", text), cancel_kb(),
                    extra(vec![("pending", json!({"kind": "user_email"}))]));
            }
            reply(&format!("确认把 {} 的邮箱改为 {}？", name, text),
                confirm_kb("useremail", &name),
                extra(vec![("pending", json!({"kind": "useremail", "email": text})),
                           ("register", json!({"kind": "useremail", "target": name}))]))
        }
        "upload" => {
            if !text.starts_with("-----BEGIN") {
                return reply("❌ 这不是 PEM 公钥格式（应以 -----BEGIN 开头），请重新发送。",
                    cancel_kb(),
                    extra(vec![("pending", json!({"kind": "user_upload"}))]));
            }
            if !denied.is_empty() {
                return reply(&denied, back_kb("o:users"),
                    extra(vec![("pending", Value::Null)]));
            }
            if matches!(stage(inp).as_deref(), Some("value") | Some("other")) {
                return reply(&fmt_error(inp), back_kb("o:users"),
                    extra(vec![("pending", Value::Null)]));
            }
            let key = d(&get(inp, "key"));
            let fp_v = or_val(&[get(&key, "fingerprint")]);
            let fp = if truthy(&fp_v) { s(&fp_v) } else { "?".into() };
            let st_v = or_val(&[get(&key, "state")]);
            let st = if truthy(&st_v) { s(&st_v) } else { "CREATING".into() };
            reply(&format!("✅ API Key 已添加：指纹 {}，状态 {}。", fp, st),
                back_kb("o:users"),
                extra(vec![("pending", Value::Null), ("key_present", json!(true))]))
        }
        "deluser" => {
            if text != name {
                return reply("❌ 输入的用户名与目标不一致，已取消删除。",
                    back_kb("o:users"), extra(vec![("pending", Value::Null)]));
            }
            let uid_v = or_val(&[get(&d(&user), "id"), json!(name.clone())]);
            let uid = s(&uid_v);
            reply(&format!("⚠️ 确认删除用户 {}？此操作不可恢复。", name),
                confirm_kb("deluser", &uid),
                extra(vec![("pending", Value::Null),
                           ("register", json!({"kind": "deluser", "target": uid}))]))
        }
        _ => silent(extra(vec![("pending", Value::Null)])),
    }
}

fn cf_text_input(inp: &Map<String, Value>) -> Value {
    let kind = s(&get(inp, "kind"));
    let text = text_of(inp);
    let mut draft = d(&get(inp, "draft"));
    let kb = back_kb("o:cf");
    match kind.as_str() {
        "token" => {
            if text.is_empty() || text.chars().any(|c| c.is_whitespace()) {
                return reply("❌ Token 不能为空且不能含空白，请重新输入（不会回显）。",
                    cancel_kb(),
                    extra(vec![("pending", json!({"kind": "cf_token"})),
                               ("draft", Value::Object(draft))]));
            }
            if inp.contains_key("valid") && !truthy(&get(inp, "valid")) {
                return reply("❌ Cloudflare 校验没通过，请检查 Token 后重试。", kb,
                    extra(vec![("pending", Value::Null),
                               ("draft", Value::Object(draft))]));
            }
            let zones = lst(&get(inp, "zones"));
            reply(&format!("✅ Cloudflare 已配置，可管理 {} 个 Zone。", zones.len()),
                back_kb("o:dns"),
                extra(vec![("pending", Value::Null),
                           ("draft", Value::Object(draft)),
                           ("zones", Value::Array(zones)),
                           ("calls", json!(["save", "manage_zones"]))]))
        }
        "key" => {
            if text.is_empty() || text.chars().any(|c| c.is_whitespace()) {
                return reply("❌ API Key 不能为空且不能含空白，请重新输入（不会回显）。",
                    cancel_kb(),
                    extra(vec![("pending", json!({"kind": "cf_key"})),
                               ("draft", Value::Object(draft))]));
            }
            draft.insert("key_present".into(), json!(true));
            reply("请发送 Cloudflare 账号邮箱。", cancel_kb(),
                extra(vec![("pending", json!({"kind": "cf_email"})),
                           ("draft", Value::Object(draft))]))
        }
        "email" => {
            if !valid_email(&text, inp) {
                return reply(&format!("❌ 邮箱格式不正确：{}", text), kb,
                    extra(vec![("pending", Value::Null), ("draft", json!({}))]));
            }
            if !truthy(&get(&draft, "key_present")) {
                return reply("会话已过期，请重新配置 Cloudflare。", kb,
                    extra(vec![("pending", Value::Null), ("draft", json!({}))]));
            }
            if inp.contains_key("valid") && !truthy(&get(inp, "valid")) {
                return reply("❌ Cloudflare 校验没通过，请检查邮箱与 Key 后重试。", kb,
                    extra(vec![("pending", Value::Null), ("draft", json!({}))]));
            }
            let zones = lst(&get(inp, "zones"));
            let masked_v = or_val(&[get(inp, "masked")]);
            let masked = if truthy(&masked_v) { s(&masked_v) } else { "***".into() };
            reply(&format!("✅ Cloudflare 已配置（{}），可管理 {} 个 Zone。",
                    masked, zones.len()), back_kb("o:dns"),
                extra(vec![("pending", Value::Null), ("draft", json!({})),
                           ("zones", Value::Array(zones)),
                           ("calls", json!(["save", "manage_zones"]))]))
        }
        _ => silent(extra(vec![("pending", Value::Null),
                                ("draft", Value::Object(draft))])),
    }
}

fn dns_text_input(inp: &Map<String, Value>) -> Value {
    let kind = s(&get(inp, "kind"));
    json!({"ok": true, "action": "dns_input", "kind": kind,
        "text": text_of(inp), "keyboard": [], "pending": null,
        "calls": [format!("dns_{}", if kind.is_empty() { "unknown".to_string() } else { kind })]})
}

fn add_name_email(inp: &Map<String, Value>, confirm_kind: &str, note: &str) -> Value {
    let kind = s(&get(inp, "kind"));
    let text = text_of(inp);
    let mut draft = d(&get(inp, "draft"));
    if kind == "name" {
        let ok = !text.is_empty() && text.chars().all(|c|
            c.is_ascii_alphanumeric() || "._+@-".contains(c));
        if !ok {
            return reply("❌ 用户名只能包含字母、数字与 . _ + @ -，请重新输入。",
                cancel_kb(),
                extra(vec![("pending", json!({"kind": format!("{}_name", confirm_kind)})),
                           ("draft", Value::Object(draft))]));
        }
        draft.insert("name".into(), json!(text));
        return reply(&format!("请发送 {} 的邮箱。", text), cancel_kb(),
            extra(vec![("pending", json!({"kind": format!("{}_email", confirm_kind)})),
                       ("draft", Value::Object(draft))]));
    }
    if !valid_email(&text, inp) {
        return reply(&format!("❌ 邮箱格式不正确：{}", text), back_kb("o:users"),
            extra(vec![("pending", Value::Null), ("draft", json!({}))]));
    }
    draft.insert("email".into(), json!(text));
    let name_v = or_val(&[get(&draft, "name")]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    reply(&format!("确认创建用户 {}（{}）？{}", name, text, note),
        confirm_kb(confirm_kind, &name),
        extra(vec![("pending", Value::Null),
                   ("draft", Value::Object(draft)),
                   ("register", json!({"kind": confirm_kind, "target": name}))]))
}

fn add_lowpriv_input(inp: &Map<String, Value>) -> Value {
    add_name_email(inp, "addlowpriv", "该用户只读账单，不进 Administrators 组。")
}
fn add_user_input(inp: &Map<String, Value>) -> Value {
    add_name_email(inp, "addiamuser", "该用户不进 Administrators 组。")
}

fn add_admin_input(inp: &Map<String, Value>) -> Value {
    let kind = s(&get(inp, "kind"));
    let text = text_of(inp);
    let mut admin = d(&get(inp, "admin"));
    if kind == "name" {
        if text.is_empty() || text.chars().any(|c| c.is_whitespace()) {
            return reply("❌ 用户名不能为空且不能含空白，请重新输入。", cancel_kb(),
                extra(vec![("pending", json!({"kind": "addadmin_name"})),
                           ("admin", Value::Object(admin))]));
        }
        admin.insert("name".into(), json!(text));
        return reply(&format!("请发送 {} 的邮箱。", text), cancel_kb(),
            extra(vec![("pending", json!({"kind": "addadmin_email"})),
                       ("admin", Value::Object(admin))]));
    }
    if !valid_email(&text, inp) {
        return reply(&format!("❌ 邮箱格式不正确：{}", text), cancel_kb(),
            extra(vec![("pending", json!({"kind": "addadmin_email"})),
                       ("admin", Value::Object(admin))]));
    }
    admin.insert("email".into(), json!(text));
    let name_v = or_val(&[get(&admin, "name")]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    reply(&format!("⚠️ 确认创建高级管理员 {}（{}）？将加入 Administrators 组，拥有租户最高权限。",
            name, text), confirm_kb("addadmin", &name),
        extra(vec![("pending", Value::Null),
                   ("admin", Value::Object(admin)),
                   ("register", json!({"kind": "addadmin", "target": name}))]))
}

fn restore_name_input(inp: &Map<String, Value>) -> Value {
    let backup = get(inp, "backup");
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    if !truthy(&backup) {
        return reply("该备份不存在，请重新打开备份列表。", back_kb("o:backups"),
            extra(vec![("pending", Value::Null)]));
    }
    let bname = name_of(&backup);
    let text = text_of(inp);
    let name = if text.to_lowercase() == "默认" || text.to_lowercase() == "default" {
        format!("{}-restored", bname)
    } else if text.is_empty() || text.chars().count() > MAX_DISPLAY_NAME_LEN {
        return reply("已取消恢复。", back_kb("o:backups"),
            extra(vec![("pending", Value::Null)]));
    } else { text };
    reply(&format!("确认从备份 {} 恢复为新实例 {}？", bname, name),
        confirm_kb("restorebb", &idx.to_string()),
        extra(vec![("pending", json!({"kind": "restorebb", "idx": idx, "name": name})),
                   ("register", json!({"kind": "restorebb", "target": idx.to_string()}))]))
}

fn instance_input_guard(inp: &Map<String, Value>) -> Value {
    let inst = get(inp, "inst");
    if !truthy(&inst) {
        return reply("该实例已不存在，请重新打开实例列表。", back_kb("o:instances"),
            extra(vec![("pending", Value::Null), ("name", Value::Null)]));
    }
    json!({"ok": true, "action": "instance_ok", "text": "", "keyboard": [],
        "pending": get(inp, "pending"), "name": name_of(&inst),
        "idx": parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0)})
}

fn changeip_prefix_input(inp: &Map<String, Value>) -> Value {
    let text = text_of(inp);
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    let mut draft = d(&get(inp, "draft"));
    if ["", "-", "跳过", "skip"].contains(&text.to_lowercase().as_str()) {
        draft.insert("idx".into(), json!(idx));
        draft.insert("prefix".into(), Value::Null);
        return reply("不指定网段。请输入最大重试次数（1–200，默认 10，发送 - 用默认）。",
            cancel_kb(),
            extra(vec![("pending", json!({"kind": "changeip_retries", "idx": idx})),
                       ("draft", Value::Object(draft))]));
    }
    if inp.contains_key("valid") && !truthy(&get(inp, "valid")) {
        return reply("❌ 网段前缀格式不正确，请重新输入（或发送 - 跳过）。",
            cancel_kb(),
            extra(vec![("pending", json!({"kind": "changeip_prefix", "idx": idx})),
                       ("draft", Value::Object(draft))]));
    }
    draft.insert("idx".into(), json!(idx));
    draft.insert("prefix".into(), json!(text));
    reply(&format!("目标网段 {}。请输入最大重试次数（1–200，默认 10，发送 - 用默认）。", text),
        cancel_kb(),
        extra(vec![("pending", json!({"kind": "changeip_retries", "idx": idx})),
                   ("draft", Value::Object(draft))]))
}

fn changeip_retries_input(inp: &Map<String, Value>) -> Value {
    let text = text_of(inp);
    let mut draft = d(&get(inp, "draft"));
    let idx_raw = or_val(&[get(inp, "idx"), get(&draft, "idx")]);
    let idx = parse_int(&idx_raw, Some(0)).unwrap_or(0);
    let retries = if text.is_empty() || text == "-" {
        DEFAULT_CHANGEIP_RETRIES
    } else {
        match parse_int(&json!(text), None) {
            Some(r) if (1..=MAX_CHANGEIP_RETRIES).contains(&r) => r,
            _ => return reply(&format!("❌ 重试次数必须是 1–{} 的整数，请重新输入。",
                    MAX_CHANGEIP_RETRIES), cancel_kb(),
                extra(vec![("pending", json!({"kind": "changeip_retries", "idx": idx})),
                           ("draft", Value::Object(draft))])),
        }
    };
    draft.insert("idx".into(), json!(idx));
    draft.insert("max_retries".into(), json!(retries));
    let ip = if matches!(stage(inp).as_deref(), Some("value") | Some("other")) {
        Value::Null } else { get(inp, "current_ip") };
    let name_v = or_val(&[get(inp, "name"), get(&draft, "name")]);
    let name = if truthy(&name_v) { s(&name_v) } else { "?".into() };
    let prefix = get(&draft, "prefix");
    let text_out = format!("实例 {}，当前 IP {}，目标网段 {}，最多重试 {} 次。\n确认更换公网 IP？",
        name,
        if truthy(&ip) { s(&ip) } else { "无公网 IP".into() },
        if truthy(&prefix) { s(&prefix) } else { "任意".into() },
        retries);
    reply(&text_out, confirm_kb("changeip", &idx.to_string()),
        extra(vec![("pending", Value::Null),
                   ("draft", Value::Object(draft)),
                   ("register", json!({"kind": "changeip", "target": idx.to_string()}))]))
}

fn rename_input(inp: &Map<String, Value>) -> Value {
    let text = text_of(inp);
    let idx = parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0);
    if text.is_empty() {
        return reply("❌ 新实例名不能为空，请重新输入。", cancel_kb(),
            extra(vec![("pending", json!({"kind": "rename", "idx": idx}))]));
    }
    if text.chars().count() > MAX_DISPLAY_NAME_LEN {
        return reply(&format!("❌ 实例名过长（上限 {} 字符），请重新输入。",
                MAX_DISPLAY_NAME_LEN), cancel_kb(),
            extra(vec![("pending", json!({"kind": "rename", "idx": idx}))]));
    }
    reply(&format!("确认把实例改名为 {}？", text),
        confirm_kb("rename", &idx.to_string()),
        extra(vec![("pending", json!({"kind": "rename", "idx": idx, "name": text})),
                   ("register", json!({"kind": "rename", "target": idx.to_string()}))]))
}

fn dd_password_input(inp: &Map<String, Value>) -> Value {
    json!({"ok": true, "action": "dd_start", "text": "", "keyboard": [],
        "pending": null,
        "idx": parse_int(&get(inp, "idx"), Some(0)).unwrap_or(0),
        "password_present": truthy(&get(inp, "password_present")),
        "calls": ["dd_start"]})
}

fn unknown_text_input(_inp: &Map<String, Value>) -> Value {
    silent(extra(vec![("pending", Value::Null)]))
}

fn text_input_constants(_inp: &Map<String, Value>) -> Value {
    let mut kinds: Vec<&str> = vec!["reauth", "guard_threshold", "ssl_add", "ssl",
        "bark_url", "bark_key", "gfw_key", "email_sender", "fw_port",
        "fw_source", "tf_cidr", "em_domain", "cf_token", "cf_key",
        "cf_email", "dns_name", "dns_content", "rename", "dd_password"];
    kinds.sort();
    json!({"ok": true, "action": "constants", "text": "", "keyboard": [],
        "max_description_len": MAX_DESCRIPTION_LEN,
        "max_display_name_len": MAX_DISPLAY_NAME_LEN,
        "default_changeip_retries": DEFAULT_CHANGEIP_RETRIES,
        "max_changeip_retries": MAX_CHANGEIP_RETRIES,
        "dispatch_kinds": kinds})
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "text_input_dispatch" => text_input_dispatch(inp),
        "reauth_text_input" => reauth_text_input(inp),
        "guard_threshold_input" => guard_threshold_input(inp),
        "ssl_text_input" => ssl_text_input(inp),
        "bark_url_text_input" => bark_url_text_input(inp),
        "bark_key_text_input" => bark_key_text_input(inp),
        "gfw_key_text_input" => gfw_key_text_input(inp),
        "email_sender_input" => email_sender_input(inp),
        "fw_port_input" => fw_port_input(inp),
        "fw_source_input" => fw_source_input(inp),
        "tf_cidr_input" => tf_cidr_input(inp),
        "em_domain_input" => em_domain_input(inp),
        "user_text_input" => user_text_input(inp),
        "cf_text_input" => cf_text_input(inp),
        "dns_text_input" => dns_text_input(inp),
        "add_lowpriv_input" => add_lowpriv_input(inp),
        "add_user_input" => add_user_input(inp),
        "add_admin_input" => add_admin_input(inp),
        "restore_name_input" => restore_name_input(inp),
        "instance_input_guard" => instance_input_guard(inp),
        "changeip_prefix_input" => changeip_prefix_input(inp),
        "changeip_retries_input" => changeip_retries_input(inp),
        "rename_input" => rename_input(inp),
        "dd_password_input" => dd_password_input(inp),
        "unknown_text_input" => unknown_text_input(inp),
        "text_input_constants" => text_input_constants(inp),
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
        assert!(dispatch("text_input_dispatch", &inp).is_some());
        assert!(dispatch("text_input_constants", &inp).is_some());
        assert!(dispatch("nope", &inp).is_none());
    }
    #[test]
    fn bark_key_not_echoed() {
        let mut inp = Map::new();
        inp.insert("text_len".into(), json!(32));
        let r = bark_key_text_input(&inp);
        assert!(s(&r["text"]).contains("不会回显"));
        assert_eq!(r["cfg"]["key_len"], json!(32));
    }
    #[test]
    fn changeip_retries_bounds() {
        let mut inp = Map::new();
        inp.insert("text".into(), json!("201"));
        assert!(s(&changeip_retries_input(&inp)["text"]).contains("1–200"));
        inp.insert("text".into(), json!("-"));
        assert_eq!(changeip_retries_input(&inp)["draft"]["max_retries"], json!(10));
    }
    #[test]
    fn dispatch_silent_without_pending() {
        let inp = Map::new();
        assert_eq!(text_input_dispatch(&inp)["action"], json!("silent"));
    }
}
