// Batch86 pure logic core: tgbot/handlers_extra boot (VERSION 3.52, zh).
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
fn form_of(inp: &Value) -> Map<String, Value> {
    d(Some(&or_val(&[get(inp, "form"), get(inp, "preset")], json!({}))))
}
fn shape_short(shape: Option<&Value>) -> String {
    s(shape).replace("VM.Standard.", "")
}
fn form_text(form: &Map<String, Value>) -> String {
    let fv = Value::Object(form.clone());
    let mut lines = vec!["🚀 开机配置：".to_string(), String::new(),
        format!("规格：{}", s(Some(&or_val(&[get(&fv, "shape")], json!("?"))))),
        format!("实例名：{}", s(Some(&or_val(&[get(&fv, "display_name"), get(&fv, "display"), get(&fv, "name")], json!("?")))))];
    if truthy(get(&fv, "ocpus")) || truthy(get(&fv, "memory_gb")) || truthy(get(&fv, "memory")) {
        lines.push(format!("配置：{} 核 / {}GB",
            s(Some(&or_val(&[get(&fv, "ocpus")], json!(0)))),
            s(Some(&or_val(&[get(&fv, "memory_gb"), get(&fv, "memory")], json!(0))))));
    }
    lines.push(format!("数量：{}", s(Some(&or_val(&[get(&fv, "count")], json!(1))))));
    lines.join("\n")
}
fn quota_of(inp: &Value) -> Value {
    if stage(inp).as_deref() == Some("quota") {
        return json!({"ok": false, "reason": err_text(inp, "配额预检失败")});
    }
    let q = d(get(inp, "quota"));
    if !q.is_empty() {
        let ok = if q.contains_key("ok") { truthy(q.get("ok")) } else { true };
        return json!({"ok": ok, "reason": s(q.get("reason"))});
    }
    Value::Null
}
fn summary_text(form: &Map<String, Value>, inp: &Value) -> String {
    let mut text = form_text(form);
    let q = quota_of(inp);
    if !q.is_null() {
        let mark = if truthy(q.get("ok")) { "✅" } else { "❌" };
        text += &format!("\n配额预检：{} {}", mark, s(q.get("reason")));
        text = text.trim_end().to_string();
    }
    text
}
fn form_keyboard() -> Value {
    json!([[btn("确定开机", "bf:confirm")], [btn("保存为快捷开机", "bf:save")],
           [btn("取消", "bf:cancel_input")]])
}
fn confirm_keyboard() -> Value {
    json!([[btn("确定开机", "bf:confirm")], [btn("保存为快捷开机", "bf:save")],
           [btn("返回", "bf:back")]])
}
fn password_present(inp: &Value, form: &Map<String, Value>) -> bool {
    truthy(form.get("root_login")) &&
        (truthy(form.get("password_present")) || truthy(get(inp, "password_present")))
}
fn idx_from_data(data: Option<&Value>) -> i64 {
    if let Some(Value::Number(n)) = data {
        if let Some(f) = n.as_f64() { return f as i64; }
    }
    let text = s(data);
    let tail = text.rsplit(':').next().unwrap_or("");
    parse_int(Some(&json!(tail)), Some(-1)).unwrap_or(-1)
}
fn preset_at(inp: &Value) -> (i64, Option<Map<String, Value>>) {
    let presets = lst(get(inp, "presets"));
    let idx = idx_from_data(get(inp, "data"));
    if idx < 0 || idx as usize >= presets.len() { return (idx, None); }
    (idx, Some(d(Some(&presets[idx as usize]))))
}
const EXPIRED_FORM: &str = "表单已过期，请重新打开菜单 1（开机）。";
const PRESET_GONE: &str = "该配置已不存在，请重新打开菜单 17。";

fn handle_boot(inp: &Value) -> Value {
    let mut form = form_of(inp);
    form.remove("editing");
    json!({"ok": true, "action": "reply", "text": form_text(&form),
           "keyboard": form_keyboard(), "form": form})
}
fn edit_boot(inp: &Value) -> Value {
    if !truthy(get(inp, "form")) || !truthy(get(inp, "query")) {
        return json!({"ok": true, "edited": false});
    }
    let f = d(get(inp, "form"));
    json!({"ok": true, "edited": stage(inp).as_deref() != Some("edit"),
           "answer": s(get(inp, "notice")), "alert": truthy(get(inp, "alert")),
           "text": form_text(&f), "keyboard": form_keyboard(), "form": f})
}
fn uniquify_names(inp: &Value) -> Value {
    let base = s(Some(&or_val(&[get(inp, "base"), get(inp, "name")], json!("instance"))));
    let count = parse_int(get(inp, "count"), Some(1)).unwrap_or(1);
    let existing: Vec<String> = lst(get(inp, "existing")).iter().map(|x| s(Some(x))).collect();
    let mut names: Vec<String> = vec![];
    if count <= 1 {
        let mut cand = base.clone();
        let mut suffix = 2;
        while existing.contains(&cand) {
            cand = format!("{}-{}", base, suffix);
            suffix += 1;
        }
        names.push(cand);
    } else {
        for i in 1..=count {
            let mut cand = format!("{}-{}", base, i);
            let mut suffix = 2;
            while existing.contains(&cand) || names.contains(&cand) {
                cand = format!("{}-{}-{}", base, i, suffix);
                suffix += 1;
            }
            names.push(cand);
        }
    }
    json!({"ok": true, "names": names})
}
fn validate_errors(inp: &Value) -> Vec<String> {
    lst(get(inp, "errors")).iter().filter(|e| truthy(Some(e))).map(|e| s(Some(e))).collect()
}
fn boot_form_confirm(inp: &Value) -> Value {
    let form = form_of(inp);
    let deploy = d(get(inp, "deploy"));
    let fv = Value::Object(form.clone());
    let region = or_val(&[get(inp, "region"), deploy.get("region"), get(&fv, "region")], Value::Null);
    let profile = or_val(&[get(inp, "profile"), deploy.get("profile"), get(&fv, "profile")], Value::Null);
    let errs = validate_errors(inp);
    if !errs.is_empty() {
        let text = "配置不完整：\n".to_string() +
            &errs.iter().map(|e| format!("• {}", e)).collect::<Vec<_>>().join("\n");
        return json!({"ok": true, "action": "reply", "text": text,
                      "keyboard": form_keyboard(), "form": form,
                      "region": region, "profile": profile});
    }
    if matches!(stage(inp).as_deref(), Some("build") | Some("value") | Some("cli")) {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ {}", err_text(inp, "构建开机配置失败")),
                      "keyboard": form_keyboard(), "form": form,
                      "region": region, "profile": profile});
    }
    let mut preset = form.clone();
    preset.entry("count".to_string()).or_insert(json!(1));
    json!({"ok": true, "action": "confirm", "text": summary_text(&form, inp),
           "keyboard": confirm_keyboard(), "form": form, "preset": preset,
           "pending": true, "password_present": password_present(inp, &form),
           "quota": quota_of(inp), "region": region, "profile": profile})
}
fn boot_form_save(inp: &Value) -> Value {
    let form = form_of(inp);
    let errs = validate_errors(inp);
    if !errs.is_empty() {
        let text = "配置不完整：\n".to_string() +
            &errs.iter().map(|e| format!("• {}", e)).collect::<Vec<_>>().join("\n");
        return json!({"ok": true, "action": "reply", "text": text,
                      "keyboard": form_keyboard(), "form": form});
    }
    if matches!(stage(inp).as_deref(), Some("build") | Some("value") | Some("cli")) {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ {}", err_text(inp, "构建开机配置失败")),
                      "keyboard": form_keyboard(), "form": form});
    }
    let fv = Value::Object(form.clone());
    let shape = shape_short(get(&fv, "shape"));
    let display = s(Some(&or_val(&[get(&fv, "display_name"), get(&fv, "display"), get(&fv, "name")], json!("?"))));
    let ocpus = s(Some(&or_val(&[get(&fv, "ocpus")], json!(0))));
    let memory = s(Some(&or_val(&[get(&fv, "memory_gb"), get(&fv, "memory")], json!(0))));
    let editing = parse_int(get(&fv, "editing"), None);
    let presets = lst(get(inp, "presets"));
    let mut saved = form.clone();
    saved.remove("editing");
    saved.remove("root_password");
    if let Some(idx) = editing {
        if idx >= 0 && (idx as usize) < presets.len() {
            let mut new_presets = presets.clone();
            new_presets[idx as usize] = Value::Object(saved);
            let text = format!("✏️ 已更新快捷开机配置：{}（{}，{} 核 / {}GB）。\n菜单 17（快捷开机）里可以一键用它开机。",
                               display, shape, ocpus, memory);
            return json!({"ok": true, "action": "reply", "text": text, "updated": true,
                          "presets": new_presets, "keyboard": [[btn("返回", "o:presets")]]});
        }
    }
    let text = format!("💾 已保存为快捷开机：{}（{}，{} 核 / {}GB）。\n菜单 17（快捷开机）里可以一键用它开机。",
                       display, shape, ocpus, memory);
    let mut all = presets;
    all.push(Value::Object(saved));
    json!({"ok": true, "action": "reply", "text": text, "updated": false,
           "presets": all, "keyboard": [[btn("返回", "o:presets")]]})
}
fn unbound(ips: Option<&Value>) -> Vec<Map<String, Value>> {
    lst(ips).iter().map(|x| d(Some(x)))
        .filter(|ip| !truthy(ip.get("assigned")) && !truthy(ip.get("bound")))
        .collect()
}
fn resip_picker(inp: &Value) -> Value {
    let form = form_of(inp);
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ 查保留 IP 失败：{}", err_text(inp, "")),
                      "keyboard": [[btn("返回", "bf:resip:back")]], "form": form});
    }
    let ips = unbound(get(inp, "ips"));
    if ips.is_empty() {
        return json!({"ok": true, "action": "reply", "text": "没有可用的保留 IP。",
                      "keyboard": [[btn("返回", "bf:resip:back")]], "form": form, "ips": []});
    }
    let fv = Value::Object(form.clone());
    let region = s(Some(&or_val(&[get(inp, "region"), get(&fv, "region")], json!("?"))));
    let mut lines = vec![format!("选择保留 IP（{}）：", region)];
    let mut rows: Vec<Value> = vec![];
    for (i, ip) in ips.iter().enumerate() {
        let label = s(Some(&or_val(&[ip.get("address"), ip.get("ip"), ip.get("id")], json!("?"))));
        let name = s(ip.get("name"));
        if name.is_empty() {
            lines.push(format!("• {}", label));
            rows.push(json!([btn(&label, &format!("bf:resip:{}", i))]));
        } else {
            lines.push(format!("• {}（{}）", label, name));
            rows.push(json!([btn(&format!("{} {}", label, name),
                                 &format!("bf:resip:{}", i))]));
        }
    }
    rows.push(json!([btn("返回", "bf:resip:back")]));
    json!({"ok": true, "action": "reply", "text": lines.join("\n"),
           "keyboard": rows, "form": form, "ips": ips})
}
fn resip_pick(inp: &Value) -> Value {
    let mut form = form_of(inp);
    let parts = lst(get(inp, "parts"));
    let data = s(get(inp, "data"));
    let tail = if !parts.is_empty() { s(Some(&parts[parts.len() - 1])) }
               else { data.rsplit(':').next().unwrap_or("").to_string() };
    if tail == "back" {
        form.remove("resip_ips");
        return json!({"ok": true, "action": "reply", "text": form_text(&form),
                      "keyboard": form_keyboard(), "form": form});
    }
    let idx = parse_int(Some(&json!(tail)), Some(-1)).unwrap_or(-1);
    let ips = lst(Some(&or_val(&[get(inp, "ips"), form.get("resip_ips")], json!([]))));
    if idx < 0 || idx as usize >= ips.len() {
        return json!({"ok": true, "action": "reply", "text": "该保留 IP 已不存在，请重新选择。",
                      "keyboard": [[btn("返回", "bf:resip:back")]], "form": form});
    }
    let chosen = d(Some(&ips[idx as usize]));
    form.remove("resip_ips");
    form.insert("public_ip_mode".into(), json!("reserved_existing"));
    form.insert("reserved_ip_id".into(), chosen.get("id").cloned().unwrap_or(Value::Null));
    form.insert("reserved_ip_address".into(),
                or_val(&[chosen.get("address"), chosen.get("ip")], Value::Null));
    form.insert("reserved_ip_name".into(), chosen.get("name").cloned().unwrap_or(Value::Null));
    form.insert("assign_public_ip".into(), json!(true));
    json!({"ok": true, "action": "reply", "text": form_text(&form),
           "keyboard": form_keyboard(), "form": form, "chosen": chosen})
}
fn boot_form_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 { parts[1] } else if !parts.is_empty() { parts[0] } else { "" };
    let form = get(inp, "form");
    if action == "noop" {
        return json!({"ok": true, "action": "answer", "answer": ""});
    }
    if action == "cancel_input" {
        if !truthy(form) {
            return json!({"ok": true, "action": "reply", "text": EXPIRED_FORM,
                          "form": Value::Null, "pending": Value::Null});
        }
        let f = d(form);
        return json!({"ok": true, "action": "reply", "text": form_text(&f),
                      "keyboard": form_keyboard(), "form": f, "pending": Value::Null});
    }
    if action == "back" {
        if !truthy(form) {
            return json!({"ok": true, "action": "reply", "text": EXPIRED_FORM, "form": Value::Null});
        }
        let f = d(form);
        return json!({"ok": true, "action": "reply", "text": form_text(&f),
                      "keyboard": form_keyboard(), "form": f});
    }
    if !truthy(form) && action != "oneclick" {
        return json!({"ok": true, "action": "reply", "text": EXPIRED_FORM, "form": Value::Null});
    }
    let f = d(form);
    if action == "oneclick" {
        return json!({"ok": true, "action": "confirm", "text": summary_text(&f, inp),
                      "keyboard": confirm_keyboard(), "form": f, "pending": true});
    }
    if action == "confirm" || action == "save" {
        let mut sub = d(Some(inp));
        sub.insert("form".into(), Value::Object(f));
        let subv = Value::Object(sub);
        return if action == "confirm" { boot_form_confirm(&subv) } else { boot_form_save(&subv) };
    }
    if action == "script" {
        return json!({"ok": true, "action": "prompt", "pending": {"kind": "boot_script"},
                      "text": "请粘贴脚本内容，或上传脚本文件。", "form": f,
                      "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]});
    }
    if action == "key" {
        let kind = if parts.len() > 2 { parts[2] } else { "" };
        if kind == "generate" {
            let keygen = d(get(inp, "keygen"));
            let mut f2 = f.clone();
            f2.insert("ssh_public_key".into(),
                      keygen.get("public").cloned().unwrap_or(Value::Null));
            let warnings: Vec<String> = if stage(inp).as_deref() == Some("send") {
                vec![format!("私钥文件发送失败：{}", err_text(inp, ""))]
            } else { vec![] };
            return json!({"ok": true, "action": "reply", "text": form_text(&f2),
                          "keyboard": form_keyboard(), "form": f2,
                          "document": {"filename": "id_ed25519",
                                       "private_present": truthy(keygen.get("private_present")),
                                       "caption": "私钥只显示一次，请立即保存。"},
                          "warnings": warnings});
        }
        return json!({"ok": true, "action": "prompt", "pending": {"kind": "boot_sshkey"},
                      "text": "请粘贴 SSH 公钥（单行公钥，不要发私钥）。", "form": f,
                      "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]});
    }
    if action == "pubip" { return resip_picker(inp); }
    if action == "resip" {
        let mut sub = d(Some(inp));
        sub.insert("parts".into(), json!(parts));
        return resip_pick(&Value::Object(sub));
    }
    if action == "custom" {
        let kind = if parts.len() > 2 { parts[2] } else { "" };
        if kind.is_empty() {
            return json!({"ok": true, "action": "answer", "answer": "未知的自定义项。"});
        }
        return json!({"ok": true, "action": "prompt",
                      "pending": {"kind": format!("boot_{}", kind)},
                      "text": format!("请输入{}：", kind), "form": f,
                      "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]});
    }
    if parts.len() < 3 && action != "toggle" {
        return json!({"ok": true, "action": "answer", "answer": "无效的表单操作。"});
    }
    let toggle = d(get(inp, "toggle"));
    if truthy(toggle.get("changed")) {
        return json!({"ok": true, "action": "edit", "text": form_text(&f),
                      "keyboard": form_keyboard(), "form": f,
                      "notice": s(toggle.get("notice"))});
    }
    json!({"ok": true, "action": "answer", "answer": s(toggle.get("notice"))})
}
fn preset_load(inp: &Value) -> Value {
    let (_idx, preset) = preset_at(inp);
    let preset = match preset {
        Some(p) => p,
        None => return json!({"ok": true, "action": "reply", "text": PRESET_GONE}),
    };
    let mut form = preset;
    form.entry("count".to_string()).or_insert(json!(1));
    form.entry("assign_public_ip".to_string()).or_insert(json!(true));
    form.entry("ipv6".to_string()).or_insert(json!(false));
    form.entry("root_login".to_string()).or_insert(json!(false));
    if truthy(get(inp, "mismatch")) {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ {}", err_text(inp, "该配置与当前账号/区域不匹配")),
                      "form": form});
    }
    json!({"ok": true, "action": "confirm", "text": summary_text(&form, inp),
           "keyboard": confirm_keyboard(), "form": form, "pending": true,
           "password_present": password_present(inp, &form), "quota": quota_of(inp)})
}
fn preset_edit(inp: &Value) -> Value {
    let (idx, preset) = preset_at(inp);
    let preset = match preset {
        Some(p) => p,
        None => return json!({"ok": true, "action": "reply", "text": PRESET_GONE}),
    };
    let mut form = preset;
    form.insert("editing".into(), json!(idx));
    let fv = Value::Object(form.clone());
    let display = s(Some(&or_val(&[get(&fv, "display_name"), get(&fv, "display"), get(&fv, "name")], json!("?"))));
    let text = format!("✏️ 正在编辑快捷开机配置：{}\n改好后点“保存为快捷开机”原地更新，或点“确定开机”直接用改后的配置开机。\n\n{}",
                       display, form_text(&form));
    json!({"ok": true, "action": "reply", "text": text,
           "keyboard": form_keyboard(), "form": form})
}
fn preset_name(preset: &Map<String, Value>) -> String {
    s(Some(&or_val(&[preset.get("display_name"), preset.get("display"), preset.get("name")], json!("?"))))
}
fn preset_delete(inp: &Value) -> Value {
    let (idx, preset) = preset_at(inp);
    let preset = match preset {
        Some(p) => p,
        None => return json!({"ok": true, "action": "reply", "text": PRESET_GONE}),
    };
    json!({"ok": true, "action": "reply",
           "text": format!("确认删除快捷开机配置「{}」？", preset_name(&preset)),
           "keyboard": [[btn("确认删除", &format!("b:delok:{}", idx))],
                        [btn("返回", "o:presets")]]})
}
fn preset_delete_confirm(inp: &Value) -> Value {
    let (idx, preset) = preset_at(inp);
    let preset = match preset {
        Some(p) => p,
        None => return json!({"ok": true, "action": "reply", "text": PRESET_GONE}),
    };
    let name = preset_name(&preset);
    let presets: Vec<Value> = lst(get(inp, "presets")).into_iter().enumerate()
        .filter(|(i, _)| *i as i64 != idx).map(|(_, p)| p).collect();
    let notice = format!("🗑️ 已删除快捷开机配置「{}」。", name);
    json!({"ok": true, "action": "reply", "text": notice, "notice": notice,
           "presets": presets, "keyboard": [[btn("返回", "o:presets")]]})
}
fn boot_form_input(inp: &Value) -> Value {
    let form = get(inp, "form");
    if !truthy(form) {
        return json!({"ok": true, "action": "reply", "text": EXPIRED_FORM, "form": Value::Null});
    }
    let mut f = d(form);
    let kind = s(get(inp, "kind"));
    let text = s(get(inp, "text"));
    let result = d(get(inp, "set_result"));
    if kind == "boot_script" || kind == "script" {
        if text.trim().is_empty() {
            return json!({"ok": true, "action": "reply", "text": "脚本内容为空，已取消上传。", "form": f});
        }
        if text.chars().count() > 65536 {
            return json!({"ok": true, "action": "reply",
                          "text": format!("脚本太长（{} 字符，上限 65536），已取消上传。", text.chars().count()),
                          "form": f});
        }
        f.insert("user_script_present".into(), json!(true));
        f.insert("user_script_name".into(), json!("粘贴的脚本"));
        return json!({"ok": true, "action": "reply", "text": form_text(&f),
                      "keyboard": form_keyboard(), "form": f, "pending": Value::Null});
    }
    if kind == "boot_sshkey" || kind == "sshkey" {
        if !result.is_empty() && !truthy(result.get("ok")) {
            return json!({"ok": true, "action": "prompt", "pending": {"kind": "boot_sshkey"},
                          "text": format!("❌ {}\n请重新粘贴公钥（单行公钥，不要发私钥），或点“❌ 取消”返回表单。",
                                          s(result.get("error"))),
                          "form": f, "keyboard": [[btn("❌ 取消", "bf:cancel_input")]]});
        }
        f.insert("ssh_public_key".into(), json!(text.trim()));
        return json!({"ok": true, "action": "reply", "text": form_text(&f),
                      "keyboard": form_keyboard(), "form": f, "pending": Value::Null});
    }
    let field = if let Some(rest) = kind.strip_prefix("boot_") { rest.to_string() } else { kind.clone() };
    if !result.is_empty() && !truthy(result.get("ok")) {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ {}\n请重新点“自定义”再输入。", s(result.get("error"))),
                      "form": f});
    }
    if !field.is_empty() {
        f.insert(field, json!(text.trim()));
    }
    json!({"ok": true, "action": "reply", "text": form_text(&f),
           "keyboard": form_keyboard(), "form": f, "pending": Value::Null})
}
fn boot_form_document(inp: &Value) -> Value {
    let pending = d(get(inp, "pending"));
    let document = get(inp, "document");
    if pending.get("kind").and_then(|v| v.as_str()) != Some("boot_script") || !truthy(document) {
        return json!({"ok": true, "action": "ignore"});
    }
    let form = get(inp, "form");
    if !truthy(form) {
        return json!({"ok": true, "action": "reply", "text": EXPIRED_FORM,
                      "form": Value::Null, "pending": Value::Null});
    }
    let doc = d(document);
    if num(doc.get("size"), 0.0) > 65536.0 {
        return json!({"ok": true, "action": "reply", "text": "文件太大（上限 64KB），已取消上传。",
                      "form": d(form), "pending": Value::Null});
    }
    if stage(inp).is_some() {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ 读取文件失败：{}", err_text(inp, "")),
                      "form": d(form), "pending": Value::Null});
    }
    let mut f = d(form);
    f.insert("user_script_present".into(), json!(true));
    f.insert("user_script_name".into(),
             json!(s(Some(&or_val(&[doc.get("filename"), doc.get("name")], json!("上传的脚本"))))));
    json!({"ok": true, "action": "reply", "text": form_text(&f),
           "keyboard": form_keyboard(), "form": f, "pending": Value::Null})
}
fn preset_callback(inp: &Value) -> Value {
    let data = s(get(inp, "data"));
    let key = if data.is_empty() { String::new() }
              else { data.rsplit(':').next().unwrap_or("").to_string() };
    let mut preset = get(inp, "preset").cloned().unwrap_or(Value::Null);
    if !truthy(Some(&preset)) {
        if let Some(Value::Object(o)) = get(inp, "presets") {
            preset = o.get(&key).cloned().unwrap_or(Value::Null);
        }
    }
    if !truthy(Some(&preset)) {
        return json!({"ok": true, "action": "reply", "text": format!("未知的开机预设：{}", key)});
    }
    let form = d(Some(&preset));
    json!({"ok": true, "action": "confirm", "text": summary_text(&form, inp),
           "keyboard": confirm_keyboard(), "form": form, "pending": true,
           "quota": quota_of(inp)})
}
fn stripped_preset(preset: &Map<String, Value>) -> Map<String, Value> {
    let mut p = preset.clone();
    for k in ["root_password", "user_script", "password"] { p.remove(k); }
    p
}
fn count_of(inp: &Value, preset: &Map<String, Value>) -> i64 {
    let v = or_val(&[get(inp, "count"), preset.get("count")], json!(1));
    let c = parse_int(Some(&v), Some(1)).unwrap_or(1);
    if c == 0 { 1 } else { c }
}
fn boot_run_grabber(inp: &Value) -> Value {
    let preset = d(Some(&or_val(&[get(inp, "preset"), get(inp, "form")], json!({}))));
    let count = count_of(inp, &preset);
    let mut successes: Vec<Map<String, Value>> =
        lst(get(inp, "successes")).iter().map(|x| d(Some(x))).collect();
    let mut logs: Vec<String> = vec![];
    let mut calls: Vec<String> = vec!["watcher".into()];
    let mut filtering = truthy(get(inp, "filtering"));
    let applies = if inp.get("applies").is_some() { truthy(get(inp, "applies")) } else { true };
    if filtering && !applies {
        logs.push(format!("目标 CPU 筛选只对 E2 形状生效，当前形状 {} 不做 CPU 核对，抢到即留。",
                          s(Some(&or_val(&[preset.get("shape")], json!("?"))))));
        filtering = false;
    }
    let boot_keys = d(get(inp, "boot_keys"));
    if filtering && !truthy(boot_keys.get("guard")) && !truthy(get(inp, "guard_present")) {
        logs.push("未配置 guard 密钥，CPU 筛选未生效，抢到即留。".into());
        filtering = false;
    }
    if stage(inp).as_deref() == Some("build") {
        logs.push(format!("抢机规格构建失败：{}", err_text(inp, "")));
    }
    let st = stage(inp);
    if st.as_deref() == Some("cancelled") {
        logs.push("抢机已取消。".into());
        return json!({"ok": true, "status": "cancelled", "successes": successes,
                      "logs": logs, "calls": calls, "filtering": filtering});
    }
    if st.as_deref() == Some("quota") {
        let reason = err_text(inp, "配额不足");
        logs.push(format!("配额不足，停止抢机：{}", reason));
        calls.push("notify_failure".into());
        return json!({"ok": true, "status": "failed", "reason": reason,
                      "successes": successes, "logs": logs, "calls": calls,
                      "filtering": filtering});
    }
    if matches!(st.as_deref(), Some("value") | Some("cli") | Some("send")) {
        let reason = err_text(inp, "抢机失败");
        logs.push(format!("抢机失败：{}", reason));
        calls.push("notify_failure".into());
        return json!({"ok": true, "status": "failed", "reason": reason,
                      "successes": successes, "logs": logs, "calls": calls,
                      "filtering": filtering});
    }
    let base = s(Some(&or_val(&[preset.get("display_name"), preset.get("display"), preset.get("name")],
                               json!("instance"))));
    let results = lst(get(inp, "results"));
    let mut i = successes.len();
    while (successes.len() as i64) < count {
        let r = if i < results.len() { d(Some(&results[i])) } else { Map::new() };
        let name = if count <= 1 { base.clone() }
                   else { format!("{}-{}", base, successes.len() + 1) };
        let mut entry = Map::new();
        entry.insert("id".into(), or_val(&[r.get("id")],
                     json!(format!("inst-{}", successes.len() + 1))));
        entry.insert("name".into(), or_val(&[r.get("name")], json!(name)));
        entry.insert("ip".into(), r.get("ip").cloned().unwrap_or(Value::Null));
        successes.push(entry);
        i += 1;
    }
    let attempts_raw = parse_int(get(inp, "attempts"), Some(count)).unwrap_or(count);
    let attempts = if attempts_raw == 0 { count } else { attempts_raw };
    let releases = parse_int(get(inp, "releases"), Some(0)).unwrap_or(0);
    let elapsed = num(get(inp, "elapsed"), 0.0);
    logs.push(format!("抢机完成：共尝试 {} 次，释放 {} 台 CPU 不符，总耗时 {:.0} 秒。",
                      attempts, releases, elapsed));
    calls.push("save_preset".into());
    calls.push("notify_success".into());
    json!({"ok": true, "status": "done", "successes": successes,
           "attempts": attempts, "releases": releases, "elapsed": elapsed,
           "logs": logs, "calls": calls, "filtering": filtering,
           "saved_preset": stripped_preset(&preset)})
}
fn dd_title(event: &str) -> Option<&'static str> {
    match event {
        "done" => Some("✅ 初始化完成"),
        "ipv6" => Some("✅ IPv6 已开启"),
        "ipv6_failed" => Some("❌ IPv6 开启失败"),
        "timeout" | "init_failed" | "trigger" | "host" => Some("❌ DD 初始化失败"),
        _ => None,
    }
}
fn boot_start_dd(inp: &Value) -> Value {
    let preset = d(Some(&or_val(&[get(inp, "preset"), get(inp, "form")], json!({}))));
    let mut logs: Vec<String> = vec![];
    if preset.contains_key("dd") && !truthy(preset.get("dd")) {
        return json!({"ok": true, "started": false,
                      "logs": ["未开启 DD，未起 DD 初始化。"], "calls": []});
    }
    if get(inp, "enabled") == Some(&json!(false)) {
        return json!({"ok": true, "started": false,
                      "logs": ["DD 已暂停维护，未起 DD 初始化。"], "calls": []});
    }
    let mut instances: Vec<Map<String, Value>> =
        lst(get(inp, "instances")).iter().map(|x| d(Some(x))).collect();
    if instances.is_empty() && truthy(get(inp, "instance")) {
        instances.push(d(get(inp, "instance")));
    }
    let mut started: Vec<Value> = vec![];
    for inst in &instances {
        let name = s(Some(&or_val(&[inst.get("name"), preset.get("display_name")], json!("?"))));
        let ip = or_val(&[inst.get("ip"), get(inp, "ip")], Value::Null);
        let pw = truthy(inst.get("password_present"))
            || truthy(get(inp, "password_present"))
            || truthy(preset.get("password_present"));
        if !truthy(Some(&ip)) || !pw {
            logs.push(format!("DD 已开但缺 root 密码或公网 IP，未起 DD 初始化：{}", name));
            continue;
        }
        logs.push(format!("已起 DD 初始化任务：实例 {}（{}）", name, s(Some(&ip))));
        started.push(json!({"name": name, "ip": ip}));
    }
    let outcomes = d(get(inp, "outcomes"));
    let event = s(Some(&or_val(&[get(inp, "event"), outcomes.get("event")], Value::Null)));
    let title = dd_title(&event);
    let mut calls: Vec<String> = if started.is_empty() { vec![] } else { vec!["start_dd".into()] };
    if title.is_some() && !started.is_empty() { calls.push("notify".into()); }
    json!({"ok": true, "started": !started.is_empty(), "instances": started,
           "logs": logs, "calls": calls,
           "title": title.map(|t| json!(t)).unwrap_or(Value::Null)})
}
fn boot_notify_success(inp: &Value) -> Value {
    let preset = d(Some(&or_val(&[get(inp, "preset"), get(inp, "form")], json!({}))));
    let successes: Vec<Map<String, Value>> =
        lst(get(inp, "successes")).iter().map(|x| d(Some(x))).collect();
    let mut logs: Vec<String> = vec![];
    let mut calls: Vec<String> = vec![];
    let first_ip = successes.first().and_then(|x| x.get("ip"));
    let ip = or_val(&[get(inp, "ip"), first_ip], Value::Null);
    if !truthy(Some(&ip)) {
        calls.push("followup".into());
        return json!({"ok": true, "logs": logs, "calls": calls, "ip": Value::Null});
    }
    if stage(inp).as_deref() == Some("send") && truthy(get(inp, "save_error")) {
        logs.push(format!("root 密码保存失败：{}", err_text(inp, "")));
    }
    let outcome = d(get(inp, "outcome"));
    let errors: Vec<String> = lst(outcome.get("errors")).iter()
        .filter(|e| truthy(Some(e))).map(|e| s(Some(e))).collect();
    calls.push("boot_notify".into());
    if !errors.is_empty() {
        logs.push("开机成功通知部分失败：".to_string() + &errors.join("; "));
    }
    let shape = s(preset.get("shape"));
    let paid = truthy(get(inp, "paid")) ||
        (!shape.is_empty() && !shape.contains("E2.1.Micro") && !shape.contains("A1.Flex"));
    if paid {
        calls.push("paid_alert".into());
        let perrors: Vec<String> = lst(d(get(inp, "paid_outcome")).get("errors")).iter()
            .filter(|e| truthy(Some(e))).map(|e| s(Some(e))).collect();
        if !perrors.is_empty() {
            logs.push("付费实例提醒部分失败：".to_string() + &perrors.join("; "));
        }
    }
    if truthy(preset.get("dd")) {
        if get(inp, "enabled") == Some(&json!(false)) {
            logs.push("DD 已暂停维护，未起 DD 初始化。".into());
            calls.push("schedule".into());
        } else if !truthy(get(inp, "password_present")) && !truthy(preset.get("password_present")) {
            logs.push("DD 已开但缺 root 密码或公网 IP，未起 DD 初始化。".into());
        } else {
            calls.push("start_dd".into());
            let event = s(d(get(inp, "outcomes")).get("event"));
            if let Some(title) = dd_title(&event) {
                calls.push("notify".into());
                logs.push(title.into());
            }
        }
    } else {
        calls.push("schedule".into());
    }
    if stage(inp).as_deref() == Some("value") {
        logs.push(format!("开机成功通知失败：{}", err_text(inp, "")));
    }
    json!({"ok": true, "logs": logs, "calls": calls, "ip": ip, "paid": paid})
}
fn boot_resume_notify(inp: &Value) -> Value {
    let spec = d(get(inp, "spec"));
    let notify = d(Some(&or_val(&[get(inp, "notify"), spec.get("notify")], json!({}))));
    if stage(inp).as_deref() == Some("value") {
        return json!({"ok": true, "notify": notify, "password_present": false,
                      "logs": [format!("恢复通知凭据失败：{}", err_text(inp, ""))],
                      "calls": []});
    }
    json!({"ok": true, "notify": notify,
           "password_present": truthy(get(inp, "password_present")) || truthy(notify.get("password_present")),
           "logs": [], "calls": ["resolve_credentials"]})
}
fn record_count(inp: &Value, spec: &Map<String, Value>) -> i64 {
    let params = d(Some(&or_val(&[get(inp, "params"), spec.get("params")], json!({}))));
    let v = or_val(&[params.get("count"), spec.get("count"), get(inp, "count")], json!(1));
    let c = parse_int(Some(&v), Some(1)).unwrap_or(1);
    if c == 0 { 1 } else { c }
}
fn boot_relaunch(inp: &Value) -> Value {
    let spec = d(get(inp, "spec"));
    let successes = lst(get(inp, "successes"));
    if get(inp, "verified") == Some(&json!(false)) {
        return json!({"ok": true, "status": "failed",
                      "logs": ["重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。"],
                      "calls": ["attach"]});
    }
    if stage(inp).as_deref() == Some("value") {
        return json!({"ok": true, "status": "failed",
                      "logs": [format!("重启后恢复抢机失败：{}", err_text(inp, ""))],
                      "calls": ["attach"]});
    }
    if stage(inp).as_deref() == Some("cli") {
        return json!({"ok": true, "status": "failed",
                      "logs": [format!("重启后恢复抢机失败：建 OCI 客户端失败：{}", err_text(inp, ""))],
                      "calls": ["attach"]});
    }
    let remaining = (record_count(inp, &spec) - successes.len() as i64).max(0);
    json!({"ok": true, "status": "running", "remaining": remaining,
           "logs": ["🔄 重启后恢复抢机"], "calls": ["attach", "thread"]})
}
fn boot_finish_resumed(inp: &Value) -> Value {
    let successes: Vec<Map<String, Value>> =
        lst(get(inp, "successes")).iter().map(|x| d(Some(x))).collect();
    let mut logs = vec!["抢机完成（服务重启后恢复，抢机已完成）".to_string()];
    if stage(inp).as_deref() == Some("cli") {
        logs.push(format!("恢复完成通知失败：{}", err_text(inp, "")));
    }
    json!({"ok": true, "status": "done",
           "result": successes.first().map(|x| json!(x)).unwrap_or(Value::Null),
           "logs": logs, "calls": ["set_result", "background_notify"]})
}
fn map_get(m: Option<&Value>, key: &Value, default: Value) -> Value {
    match m {
        Some(Value::Object(o)) => {
            let k = s(Some(key));
            o.get(&k).cloned().unwrap_or(default)
        }
        Some(v) if !v.is_null() => v.clone(),
        _ => default,
    }
}
fn boot_resume_grabs(inp: &Value) -> Value {
    if get(inp, "lock") == Some(&json!(false)) {
        return json!({"ok": true, "actions": [], "logs": [], "calls": []});
    }
    let mut logs: Vec<String> = vec![];
    if stage(inp).as_deref() == Some("value") && truthy(get(inp, "migrate_error")) {
        logs.push(format!("抢机计划迁移失败：{}", err_text(inp, "")));
    }
    let mut actions: Vec<Value> = vec![];
    for record in lst(get(inp, "records")) {
        let record = d(Some(&record));
        if record.get("kind").and_then(|v| v.as_str()) != Some("grab") { continue; }
        let status = record.get("status").and_then(|v| v.as_str()).unwrap_or("");
        if status != "pending" && status != "running" { continue; }
        let spec = d(record.get("spec"));
        if spec.is_empty() { continue; }
        let rid = record.get("id").cloned().unwrap_or(Value::Null);
        let verified = map_get(get(inp, "verified"), &rid, json!(true));
        let successes_v = map_get(get(inp, "successes"), &rid, json!([]));
        let successes = lst(Some(&successes_v));
        if verified == json!(false) {
            logs.push("重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。".into());
            actions.push(json!({"id": rid, "action": "failed"}));
            continue;
        }
        let count = record_count(inp, &spec);
        actions.push(json!({"id": rid,
                            "action": if successes.len() as i64 >= count { "finish" } else { "relaunch" }}));
    }
    json!({"ok": true, "actions": actions, "logs": logs,
           "calls": if actions.is_empty() { json!([]) } else { json!(["recover"]) }})
}
fn boot_cpu(inp: &Value) -> Value {
    if !truthy(get(inp, "preset")) && !truthy(get(inp, "pending")) {
        return json!({"ok": true, "action": "reply", "text": "没有待确认的开机配置。"});
    }
    let mut p = d(Some(&or_val(&[get(inp, "preset"), get(inp, "form")], json!({}))));
    let data = s(get(inp, "data"));
    let tail = data.rsplit(':').next().unwrap_or("").to_string();
    let action = s(Some(&or_val(&[get(inp, "action")], json!(tail))));
    let mut target = lst(p.get("target_cpu"));
    if !action.is_empty() && action != "cpu" && action != "toggle" {
        if target.contains(&json!(action)) {
            target.retain(|t| *t != json!(action));
        } else {
            target.push(json!(action));
        }
        p.insert("target_cpu".into(), json!(target));
    }
    let edited = stage(inp).as_deref() != Some("edit");
    json!({"ok": true, "action": if edited { "edit" } else { "reply" },
           "text": summary_text(&p, inp), "keyboard": confirm_keyboard(),
           "preset": p, "target_cpu": target})
}
fn boot_go(inp: &Value) -> Value {
    if !truthy(get(inp, "preset")) && !truthy(get(inp, "pending")) {
        return json!({"ok": true, "action": "reply", "text": "没有待确认的开机配置。"});
    }
    let p = d(Some(&or_val(&[get(inp, "preset"), get(inp, "form")], json!({}))));
    if truthy(get(inp, "mismatch")) {
        return json!({"ok": true, "action": "reply",
                      "text": format!("❌ {}", err_text(inp, "该配置与当前账号/区域不匹配"))});
    }
    let count_v = or_val(&[p.get("count"), get(inp, "count")], json!(1));
    let count_raw = parse_int(Some(&count_v), Some(1)).unwrap_or(1);
    let count = if count_raw == 0 { 1 } else { count_raw };
    let base = s(Some(&or_val(&[p.get("display_name"), p.get("display"), p.get("name")],
                               json!("instance"))));
    let names = uniquify_names(&json!({"base": base, "count": count,
                                       "existing": get(inp, "existing").cloned().unwrap_or(Value::Null)}));
    let name_list: Vec<String> = lst(names.get("names")).iter().map(|x| s(Some(x))).collect();
    let mut text = format!("🚀 已开始抢机：{}", name_list.join("、"));
    let pw = truthy(get(inp, "password_present")) || truthy(p.get("password_present"));
    if pw {
        text += "\nroot 密码只显示一次，请立即记下并尽快轮换。";
    }
    json!({"ok": true, "action": "reply", "text": text, "names": name_list,
           "task_id": get(inp, "task_id").cloned().unwrap_or(Value::Null),
           "pending": Value::Null, "password_present": pw, "calls": ["thread"]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "handle_boot" => handle_boot(inp),
        "edit_boot" => edit_boot(inp),
        "uniquify_names" => uniquify_names(inp),
        "boot_form_confirm" => boot_form_confirm(inp),
        "boot_form_save" => boot_form_save(inp),
        "resip_picker" => resip_picker(inp),
        "resip_pick" => resip_pick(inp),
        "boot_form_callback" => boot_form_callback(inp),
        "preset_load" => preset_load(inp),
        "preset_edit" => preset_edit(inp),
        "preset_delete" => preset_delete(inp),
        "preset_delete_confirm" => preset_delete_confirm(inp),
        "boot_form_input" => boot_form_input(inp),
        "boot_form_document" => boot_form_document(inp),
        "preset_callback" => preset_callback(inp),
        "boot_run_grabber" => boot_run_grabber(inp),
        "boot_start_dd" => boot_start_dd(inp),
        "boot_notify_success" => boot_notify_success(inp),
        "boot_resume_notify" => boot_resume_notify(inp),
        "boot_relaunch" => boot_relaunch(inp),
        "boot_finish_resumed" => boot_finish_resumed(inp),
        "boot_resume_grabs" => boot_resume_grabs(inp),
        "boot_cpu" => boot_cpu(inp),
        "boot_go" => boot_go(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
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
    fn uniquify_conflicts() {
        let out = uniquify_names(&json!({"base": "甲机", "count": 2,
                                         "existing": ["甲机-1"]}));
        assert_eq!(out["names"], json!(["甲机-1-2", "甲机-2"]));
    }
    #[test]
    fn preset_gone() {
        let out = preset_load(&json!({"data": "b:load:9", "presets": []}));
        assert_eq!(out["text"], json!("该配置已不存在，请重新打开菜单 17。"));
    }
    #[test]
    fn callback_expired() {
        let out = boot_form_callback(&json!({"data": "bf:confirm"}));
        assert_eq!(out["text"], json!("表单已过期，请重新打开菜单 1（开机）。"));
    }
    #[test]
    fn grabber_done() {
        let out = boot_run_grabber(&json!({"preset": {"count": 2,
            "display_name": "甲机"}, "successes": []}));
        assert_eq!(out["status"], json!("done"));
        assert_eq!(out["successes"].as_array().unwrap().len(), 2);
    }
}
