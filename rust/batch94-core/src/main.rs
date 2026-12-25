// Batch94 pure logic core: handlers_extra last1 confirm second half
// (VERSION 3.52, zh). Python spec mirror; shadow pool only.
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
fn get<'a>(o: Option<&'a Obj>, k: &str) -> Option<&'a Value> {
    o.and_then(|m| m.get(k))
}
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    for v in vals { if truthy(*v) { return s(*v); } }
    default.to_string()
}
fn parse_int(v: Option<&Value>, default: i64) -> i64 {
    match v {
        Some(Value::Bool(b)) => if *b { 1 } else { 0 },
        Some(Value::Number(n)) => n.as_i64().unwrap_or_else(|| n.as_f64().map(|f| f as i64).unwrap_or(default)),
        Some(Value::String(t)) => t.trim().parse::<i64>().unwrap_or(default),
        _ => default,
    }
}
fn stage(inp: &Obj) -> Option<String> {
    match inp.get("error_stage") {
        Some(Value::String(t)) if !t.is_empty() => Some(t.clone()),
        _ => None,
    }
}
fn err_text(inp: &Obj) -> String {
    or_s(&[inp.get("error_text"), inp.get("error")], "")
}
fn has_error(inp: &Obj) -> bool { stage(inp).is_some() || truthy(inp.get("error")) }
fn fmt_error(inp: &Obj) -> String {
    let t = err_text(inp);
    format!("❌ {}", if t.is_empty() { "操作失败，请稍后再试。".to_string() } else { t })
}
fn back_kb(data: &str) -> Value {
    json!([[{"text": "返回", "callback_data": data}]])
}
fn reply(text: String, kb: Value, calls: Vec<String>, extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!("reply"));
    o.insert("text".into(), json!(text));
    o.insert("keyboard".into(), kb);
    o.insert("calls".into(), json!(calls));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn name_of(item: Option<&Obj>) -> String {
    or_s(&[get(item, "name"), get(item, "display_name"), get(item, "display-name")], "?")
}
fn protected_text(name: &str) -> String {
    format!("❌「{}」是受保护的高级管理员账号，不能在 M_Bot 里修改、删除或增删凭据。", name)
}
fn denied_text(inp: &Obj, extra: &str) -> String {
    match inp.get("denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        v if truthy(v) => {
            let base = "❌ 当前账号没有权限执行该操作。".to_string();
            if extra.is_empty() { base } else { format!("{}（{}）", base, extra) }
        }
        _ => String::new(),
    }
}
fn cap_text(inp: &Obj) -> String {
    match inp.get("cap_denied") {
        Some(Value::String(t)) if !t.is_empty() => t.clone(),
        v if truthy(v) => "❌ 当前账号不是管理员，不能执行该操作。".into(),
        _ => String::new(),
    }
}
const EXPIRED: &str = "❌ 选择已过期，请重新打开菜单。";
const CANCELLED_SWITCH: &str = "❌ 账号已切换，已取消操作。";
const TARGET_BAD: &str = "❌ 确认目标已失效，请重新操作。";
fn pick(inp: &Obj, key: &str) -> Option<Value> {
    let idx = parse_int(inp.get("idx"), -1);
    let items = match inp.get(key) { Some(Value::Array(a)) => a, _ => return None };
    if idx < 0 || idx as usize >= items.len() { return None; }
    let item = &items[idx as usize];
    if item.is_object() { Some(item.clone()) } else { Some(json!({})) }
}
fn mismatch(item: Option<&Obj>, inp: &Obj) -> bool {
    let p = get(item, "profile"); let cp = inp.get("current_profile");
    let r = get(item, "region"); let cr = inp.get("current_region");
    (truthy(p) && truthy(cp) && s(p) != s(cp)) ||
    (truthy(r) && truthy(cr) && s(r) != s(cr))
}
fn target_bad(confirmed: Option<&Value>, expected: &str) -> bool {
    !truthy(confirmed) || s(confirmed) != expected
}
fn users_kb() -> Value { back_kb("o:users") }

fn confirm_upgrade_run(inp: &Obj) -> Value {
    let calls = vec!["reply:开始升级".into(), "upgrade".into()];
    if has_error(inp) {
        reply(format!("⏳ 正在升级，请稍候…\n{}", fmt_error(inp)), back_kb("o:menu"), calls, vec![])
    } else {
        reply("⏳ 正在升级，请稍候…\n✅ 升级完成，正在重启。".into(), back_kb("o:menu"), calls, vec![])
    }
}
fn confirm_delipv6(inp: &Obj) -> Value {
    let entry = pick(inp, "entries");
    let Some(entry) = entry else {
        return reply(EXPIRED.into(), back_kb("o:ipv6"), vec![], vec![]);
    };
    let e = d(Some(&entry));
    let calls = vec![format!("delete_ipv6:{}", s(get(e, "id")))];
    if has_error(inp) {
        reply(fmt_error(inp), back_kb("o:ipv6"), calls, vec![])
    } else {
        reply(format!("✅ 已删除 IPv6 地址「{}」（{}）。", name_of(e), s(get(e, "ip"))),
              back_kb("o:ipv6"), calls, vec![])
    }
}
fn confirm_delpubip(inp: &Obj) -> Value {
    let entry = pick(inp, "entries");
    let Some(entry) = entry else {
        return reply(EXPIRED.into(), back_kb("o:pubip"), vec![], vec![]);
    };
    let e = d(Some(&entry));
    let expected = or_s(&[get(e, "id"), get(e, "ip")], "");
    if target_bad(inp.get("confirmed"), &expected) {
        return reply(TARGET_BAD.into(), back_kb("o:pubip"), vec![], vec![]);
    }
    let calls = vec![format!("delete_public_ip:{}", s(get(e, "id")))];
    if has_error(inp) {
        reply(fmt_error(inp), back_kb("o:pubip"), calls, vec![])
    } else {
        reply(format!("✅ 已删除保留公网 IP {}。", s(get(e, "ip"))),
              back_kb("o:pubip"), calls, vec![])
    }
}
fn user_field(inp: &Obj, field: &str, value_key: &str) -> Value {
    let user = d(inp.get("user"));
    let value = inp.get(value_key);
    if user.is_none() || user.map(|u| u.is_empty()).unwrap_or(true) || value.is_none() || matches!(value, Some(Value::Null)) {
        // Python: not user (empty dict falsy) or value is None
        if !(user.map(|u| !u.is_empty()).unwrap_or(false) && value.is_some() && !matches!(value, Some(Value::Null))) {
            return reply(EXPIRED.into(), users_kb(), vec!["pop:pending".into()], vec![]);
        }
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(user)), users_kb(), vec!["pop:pending".into()], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() {
        return reply(dt, users_kb(), vec!["pop:pending".into()], vec![]);
    }
    let calls = vec![format!("update_user_{}:{}", field, s(get(user, "id"))),
                     "caller".into(), "pop:pending".into()];
    if has_error(inp) {
        return reply(fmt_error(inp), users_kb(), calls, vec![]);
    }
    let text = if field == "description" {
        format!("✅ 已更新用户「{}」的描述。", name_of(user))
    } else {
        format!("✅ 已将用户「{}」的邮箱改为 {}。", name_of(user), s(value))
    };
    reply(text, users_kb(), calls, vec![])
}
fn confirm_delapikey(inp: &Obj) -> Value {
    let owner = d(inp.get("owner"));
    if mismatch(owner, inp) {
        return reply(CANCELLED_SWITCH.into(), users_kb(), vec![], vec![]);
    }
    let key = pick(inp, "keys");
    if key.is_none() || !truthy(get(owner, "id")) {
        return reply("❌ API 密钥不存在，请重新打开菜单。".into(), users_kb(), vec![], vec![]);
    }
    let key = key.unwrap(); let k = d(Some(&key));
    let fp = or_s(&[get(k, "fingerprint")], "");
    if target_bad(inp.get("confirmed"), &fp) {
        return reply(TARGET_BAD.into(), users_kb(), vec![], vec![]);
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(owner)), users_kb(), vec![], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    if truthy(inp.get("current_key")) {
        return reply("❌ 不能删除当前正在使用的 API 密钥。".into(), users_kb(), vec![], vec![]);
    }
    let calls = vec![format!("delete_api_key:{}:{}", s(get(owner, "id")), fp), "caller".into()];
    if has_error(inp) {
        reply(fmt_error(inp), users_kb(), calls, vec![])
    } else {
        reply(format!("✅ 已删除用户「{}」的 API 密钥 {}。", name_of(owner), fp),
              users_kb(), calls, vec![])
    }
}
fn confirm_deluser(inp: &Obj) -> Value {
    let user = d(inp.get("user"));
    if user.map(|u| u.is_empty()).unwrap_or(true) {
        return reply("❌ 该用户已不存在。".into(), users_kb(), vec![], vec![]);
    }
    let expected = or_s(&[get(user, "id")], "");
    if target_bad(inp.get("confirmed"), &expected) {
        return reply(TARGET_BAD.into(), users_kb(), vec![], vec![]);
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(user)), users_kb(), vec![], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    if let Some(pre) = inp.get("precheck") {
        if truthy(Some(pre)) {
            let text = match pre {
                Value::Object(o) => s(o.get("text")),
                other => s(Some(other)),
            };
            let text = if text.is_empty() { "❌ 删除预检未通过。".to_string() } else { text };
            return reply(text, users_kb(), vec!["fresh_precheck".into()], vec![]);
        }
    }
    let locked = d(inp.get("locked"));
    let calls = vec!["lock".into(), "precheck".into(),
                     format!("delete_user:{}", s(get(user, "id"))),
                     "caller".into(), "tenancy".into()];
    if truthy(get(locked, "error")) {
        return reply(format!("❌ {}", s(get(locked, "error"))), users_kb(), calls, vec![]);
    }
    if has_error(inp) {
        reply(fmt_error(inp), users_kb(), calls, vec![])
    } else {
        reply(format!("✅ 已删除用户「{}」。", name_of(user)), users_kb(), calls, vec![])
    }
}
fn confirm_rmgroup(inp: &Obj) -> Value {
    let target = d(inp.get("target"));
    if mismatch(target, inp) {
        return reply(CANCELLED_SWITCH.into(), users_kb(), vec!["pop:pending".into()], vec![]);
    }
    let group = pick(inp, "groups");
    if group.is_none() || !truthy(group.as_ref().and_then(|g| get(d(Some(g)), "id"))) {
        return reply(EXPIRED.into(), users_kb(), vec![], vec![]);
    }
    let group = group.unwrap(); let g = d(Some(&group));
    let expected = or_s(&[get(target, "id")], "");
    if target_bad(inp.get("confirmed"), &expected) {
        return reply(TARGET_BAD.into(), users_kb(), vec![], vec![]);
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(target)), users_kb(), vec![], vec![]);
    }
    let gname = or_s(&[get(g, "name")], "");
    let dt = denied_text(inp, &gname);
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    if gname == "Administrators" && truthy(inp.get("current_user")) {
        return reply("❌ 不能将当前 API 用户移出 Administrators 组。".into(), users_kb(), vec![], vec![]);
    }
    let calls = vec!["lock".into(),
                     format!("remove_from_group:{}:{}", s(get(target, "id")), s(get(g, "id"))),
                     "tenancy".into(), "caller".into()];
    if has_error(inp) {
        reply(fmt_error(inp), users_kb(), calls, vec![])
    } else {
        let shown = if gname.is_empty() { "?".to_string() } else { gname };
        reply(format!("✅ 已将用户「{}」移出组「{}」。", name_of(target), shown),
              users_kb(), calls, vec![])
    }
}
fn del_group_policy(inp: &Obj, key: &str, label: &str, verb: &str) -> Value {
    let mut stored = Map::new();
    if let Some(v) = inp.get("stored_profile") { stored.insert("profile".into(), v.clone()); }
    if let Some(v) = inp.get("stored_region") { stored.insert("region".into(), v.clone()); }
    if mismatch(Some(&stored), inp) {
        return reply(CANCELLED_SWITCH.into(), users_kb(), vec![], vec![]);
    }
    let item = pick(inp, key);
    let Some(item) = item else {
        return reply(format!("❌ 该{}已不存在。", label), users_kb(), vec![], vec![]);
    };
    let it = d(Some(&item));
    let expected = or_s(&[get(it, "id")], "");
    if target_bad(inp.get("confirmed"), &expected) {
        return reply(TARGET_BAD.into(), users_kb(), vec![], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    if key == "groups" && s(get(it, "name")) == "Administrators" {
        return reply("❌ Administrators 组不能删除。".into(), users_kb(), vec![], vec![]);
    }
    let ct = cap_text(inp);
    if !ct.is_empty() { return reply(ct, users_kb(), vec![], vec![]); }
    let calls = vec!["lock".into(), format!("delete_{}:{}", verb, s(get(it, "id"))),
                     "tenancy".into(), "caller".into()];
    if has_error(inp) {
        reply(fmt_error(inp), users_kb(), calls, vec![])
    } else {
        reply(format!("✅ 已删除{}「{}」。", label, name_of(it)), users_kb(), calls, vec![])
    }
}
fn add_user_gate(inp: &Obj) -> Option<Value> {
    let target = d(inp.get("target"));
    if target.map(|t| t.is_empty()).unwrap_or(true) || mismatch(target, inp) {
        return Some(reply(CANCELLED_SWITCH.into(), users_kb(),
                          vec!["pop:target".into(), "pop:draft".into()], vec![]));
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() {
        return Some(reply(dt, users_kb(), vec!["pop:target".into()], vec![]));
    }
    None
}
fn confirm_addiamuser(inp: &Obj) -> Value {
    if let Some(g) = add_user_gate(inp) { return g; }
    let draft = d(inp.get("draft"));
    let name = s(get(draft, "name")); let email = s(get(draft, "email"));
    if name.is_empty() || email.is_empty() {
        return reply(EXPIRED.into(), users_kb(),
                     vec!["pop:target".into(), "pop:draft".into()], vec![]);
    }
    let calls = vec!["pop:target".into(), "pop:draft".into(),
                     format!("create_user:{}:{}:{}", or_s(&[inp.get("tenancy")], ""), name, email),
                     "caller".into()];
    if has_error(inp) {
        reply(fmt_error(inp), users_kb(), calls, vec![])
    } else {
        reply(format!("✅ 已创建用户「{}」（{}）。\n未加入 Administrators 组，也未授予额外权限；请通知用户查收邮箱完成首次登录设置。", name, email),
              users_kb(), calls, vec![])
    }
}
fn confirm_addlowpriv(inp: &Obj) -> Value {
    if let Some(g) = add_user_gate(inp) { return g; }
    let ct = cap_text(inp);
    if !ct.is_empty() {
        return reply(ct, users_kb(), vec!["pop:target".into()], vec![]);
    }
    let draft = d(inp.get("draft"));
    let name = s(get(draft, "name")); let email = s(get(draft, "email"));
    if name.is_empty() || email.is_empty() {
        return reply(EXPIRED.into(), users_kb(),
                     vec!["pop:target".into(), "pop:draft".into()], vec![]);
    }
    let calls = vec!["pop:target".into(), "pop:draft".into(),
                     format!("create_lowpriv_user:{}:{}:billing=True:manage=False", name, email),
                     "caller".into()];
    if has_error(inp) {
        return reply(fmt_error(inp), users_kb(), calls, vec![]);
    }
    let result = d(inp.get("result"));
    let groups: Vec<String> = match get(result, "groups") {
        Some(Value::Array(a)) => a.iter().map(|g| match g {
            Value::Object(_) => name_of(d(Some(g))),
            other => s(Some(other)),
        }).collect(),
        _ => vec![],
    };
    let mut lines = vec![
        format!("✅ 已创建低权用户「{}」（{}）。", name, email),
        "权限：只读账单，不能管理实例；请通知用户查收邮箱完成首次登录设置。".to_string(),
    ];
    if !groups.is_empty() { lines.push(format!("已加入组：{}", groups.join("、"))); }
    if truthy(get(result, "role_warning")) {
        lines.push("⚠️ 该用户角色权限与预期不完全一致，请在控制台复核。".into());
    }
    reply(lines.join("\n"), users_kb(), calls, vec![])
}
fn confirm_resetpwd(inp: &Obj) -> Value {
    let user = d(inp.get("user"));
    if user.map(|u| u.is_empty()).unwrap_or(true) {
        return reply("❌ 用户列表已过期，请重新打开菜单。".into(), users_kb(), vec![], vec![]);
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(user)), users_kb(), vec![], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    let calls = vec![format!("reset_password:{}", s(get(user, "id"))), "caller".into()];
    if has_error(inp) {
        return reply(fmt_error(inp), users_kb(), calls, vec![]);
    }
    let text = if truthy(inp.get("password_present")) {
        format!("🔐 已重置用户「{}」的密码。一次性密码已通过安全通道发送，请立即保存，勿转发。", name_of(user))
    } else {
        format!("✅ 已为用户「{}」发送密码重置邮件，请通知用户通过邮件链接设置新密码。", name_of(user))
    };
    reply(text, users_kb(), calls, vec![])
}
fn config_block(user_id: &str, fp: &str, tenancy: &str, region: &str) -> String {
    format!("```ini\n[DEFAULT]\nuser={}\nfingerprint={}\nkey_file=oci_api_key.pem\ntenancy={}\nregion={}\n```",
            user_id, fp, tenancy, region)
}
fn confirm_createapikey(inp: &Obj) -> Value {
    let user = d(inp.get("user"));
    if user.map(|u| u.is_empty()).unwrap_or(true) {
        return reply("❌ 该用户已不存在。".into(), users_kb(), vec![], vec![]);
    }
    if truthy(inp.get("protected")) {
        return reply(protected_text(&name_of(user)), users_kb(), vec![], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec![], vec![]); }
    let key = d(inp.get("key_data"));
    let fp = or_s(&[get(key, "fingerprint")], "");
    let mut calls = vec![format!("create_api_key:{}", s(get(user, "id"))), "caller".into()];
    let mut logs: Vec<String> = vec![];
    if has_error(inp) {
        if !fp.is_empty() {
            calls.push(format!("rollback_delete_api_key:{}:{}", s(get(user, "id")), fp));
            if truthy(inp.get("rollback_error")) { logs.push("rollback_delete_api_key_failed".into()); }
        }
        let label = if stage(inp).as_deref() == Some("deliver") { "交付" } else { "创建" };
        let msg = err_text(inp);
        let msg = if msg.is_empty() { "操作失败，请稍后再试。".to_string() } else { msg };
        return reply(format!("❌ {} API 密钥失败：{}", label, msg), users_kb(), calls,
                     vec![("logs", json!(logs))]);
    }
    calls.push("send_document:oci_api_key.pem".into());
    calls.push("caption:API 私钥，请妥善保存".into());
    let state = or_s(&[get(key, "state")], "CREATING");
    let text = format!("✅ 已为用户「{}」创建 API 密钥。\n指纹：{}\n状态：{}\n配置：\n{}",
                       name_of(user), fp, state,
                       config_block(&s(get(user, "id")), &fp,
                                    &or_s(&[inp.get("tenancy")], ""),
                                    &or_s(&[inp.get("region")], "")));
    reply(text, users_kb(), calls,
          vec![("logs", json!(logs)), ("parse_mode", json!("Markdown"))])
}
const BOT_PERMISSIONS: [&str; 5] = ["读取实例与网络", "读取账单与用量", "管理实例启停",
                                    "管理启动盘备份", "读取 IAM 用户与组"];
fn confirm_createbotuser(inp: &Obj) -> Value {
    let target = d(inp.get("target"));
    if target.map(|t| t.is_empty()).unwrap_or(true) || mismatch(target, inp) {
        return reply(CANCELLED_SWITCH.into(), users_kb(), vec!["pop:target".into()], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec!["pop:target".into()], vec![]); }
    let ct = cap_text(inp);
    if !ct.is_empty() { return reply(ct, users_kb(), vec!["pop:target".into()], vec![]); }
    let result = d(inp.get("result")); let key = d(inp.get("key_data"));
    let fp = or_s(&[get(key, "fingerprint")], "");
    let profile = or_s(&[inp.get("profile"), get(target, "profile")], "DEFAULT");
    let region = or_s(&[inp.get("region"), get(target, "region")], "");
    let mut calls: Vec<String> = ["pop:target", "create_group:api_user", "create_user:api_user",
        "create_policy:api_user", "caller", "create_api_key:api_user"]
        .iter().map(|x| x.to_string()).collect();
    let mut logs: Vec<String> = vec![];
    if has_error(inp) {
        let msg = err_text(inp);
        let msg = if msg.is_empty() { "操作失败，请稍后再试。".to_string() } else { msg };
        if stage(inp).as_deref() == Some("deliver") {
            if !fp.is_empty() { calls.push(format!("rollback_delete_api_key:api_user:{}", fp)); }
            calls.push("rollback_delete_user:api_user".into());
            if truthy(inp.get("rollback_error")) { logs.push("rollback_failed".into()); }
            return reply(format!("❌ 交付 Bot 用户凭据失败，已回滚：{}", msg), users_kb(), calls,
                         vec![("logs", json!(logs))]);
        }
        return reply(format!("❌ 创建 Bot 用户失败，部分资源可能已创建，请在控制台检查：{}", msg),
                     users_kb(), calls, vec![("logs", json!(logs))]);
    }
    calls.push("send_document:oci_api_key.pem".into());
    calls.push("caption:Bot API 私钥，请妥善保存".into());
    let state = or_s(&[get(key, "state")], "CREATING");
    let group = or_s(&[get(result, "group")], "api_user");
    let policy = or_s(&[get(result, "policy")], "api_user");
    let mut lines = vec![
        format!("✅ 已创建 Bot 用户（profile：{}）。", profile),
        format!("组：{}\n策略：{}\n指纹：{}\n状态：{}", group, policy, fp, state),
        format!("权限：\n{}", BOT_PERMISSIONS.iter().map(|p| format!("- {}", p)).collect::<Vec<_>>().join("\n")),
        format!("配置：\n{}", config_block(&or_s(&[get(result, "user_id")], "api_user"), &fp,
                                           &or_s(&[inp.get("tenancy")], ""), &region)),
    ];
    if truthy(get(result, "role_warning")) {
        lines.push("⚠️ Bot 用户角色权限与预期不完全一致，请在控制台复核。".into());
    }
    reply(lines.join("\n"), users_kb(), calls,
          vec![("logs", json!(logs)), ("parse_mode", json!("Markdown"))])
}
fn confirm_addadmin(inp: &Obj) -> Value {
    let admin = d(inp.get("admin"));
    let name = s(get(admin, "name")); let email = s(get(admin, "email"));
    if name.is_empty() || email.is_empty() {
        return reply(EXPIRED.into(), users_kb(), vec!["pop:admin".into()], vec![]);
    }
    let dt = denied_text(inp, "");
    if !dt.is_empty() { return reply(dt, users_kb(), vec!["pop:admin".into()], vec![]); }
    let ct = cap_text(inp);
    if !ct.is_empty() { return reply(ct, users_kb(), vec!["pop:admin".into()], vec![]); }
    let mut calls = vec!["pop:admin".into(),
                         format!("create_user:{}:{}:{}", or_s(&[inp.get("tenancy")], ""), name, email),
                         "caller".into()];
    let st = stage(inp);
    if st.as_deref() == Some("create") ||
       (has_error(inp) && st.as_deref() != Some("group") && st.as_deref() != Some("add_group")) {
        return reply(fmt_error(inp), users_kb(), calls, vec![]);
    }
    let user = d(inp.get("user"));
    let uid = or_s(&[get(user, "id"), inp.get("user_id")], "");
    calls.push("find_group:Administrators".into());
    let msg = err_text(inp);
    let msg = if msg.is_empty() { "操作失败，请稍后再试。".to_string() } else { msg };
    if st.as_deref() == Some("group") {
        return reply(format!("⚠️ 已创建用户「{}」，但查询 Administrators 组失败：{}", name, msg),
                     users_kb(), calls, vec![("user_id", json!(uid))]);
    }
    let gid = inp.get("group_id");
    if !truthy(gid) {
        return reply(format!("⚠️ 已创建用户「{}」，但找不到 Administrators 组，请在控制台手动加入。", name),
                     users_kb(), calls, vec![("user_id", json!(uid))]);
    }
    calls.push(format!("add_user_to_group:{}:{}", uid, s(gid)));
    if st.as_deref() == Some("add_group") {
        return reply(format!("⚠️ 已创建用户「{}」，但加入 Administrators 组失败：{}", name, msg),
                     users_kb(), calls, vec![("user_id", json!(uid))]);
    }
    reply(format!("✅ 已创建管理员「{}」（{}）并加入 Administrators 组。密码未设置，请通知用户查收邮箱完成首次登录设置。", name, email),
          users_kb(), calls, vec![("user_id", json!(uid))])
}
fn unknown_confirm(_inp: &Obj) -> Value {
    json!({"ok": false, "action": "unknown", "handled": false,
           "text": "", "keyboard": [], "calls": []})
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "confirm_upgrade_run" => confirm_upgrade_run(inp),
        "confirm_delipv6" => confirm_delipv6(inp),
        "confirm_delpubip" => confirm_delpubip(inp),
        "confirm_userdesc" => user_field(inp, "description", "new_desc"),
        "confirm_useremail" => user_field(inp, "email", "new_email"),
        "confirm_delapikey" => confirm_delapikey(inp),
        "confirm_deluser" => confirm_deluser(inp),
        "confirm_rmgroup" => confirm_rmgroup(inp),
        "confirm_delgroup" => del_group_policy(inp, "groups", "组", "group"),
        "confirm_delpolicy" => del_group_policy(inp, "policies", "策略", "policy"),
        "confirm_addiamuser" => confirm_addiamuser(inp),
        "confirm_addlowpriv" => confirm_addlowpriv(inp),
        "confirm_resetpwd" => confirm_resetpwd(inp),
        "confirm_createapikey" => confirm_createapikey(inp),
        "confirm_createbotuser" => confirm_createbotuser(inp),
        "confirm_addadmin" => confirm_addadmin(inp),
        "unknown_confirm" => unknown_confirm(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
    std::process::exit(1);
}
fn main() {
    let mut raw = String::new();
    if io::stdin().read_to_string(&mut raw).is_err() { fail("bad_json", "read failed"); }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let parsed: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    let obj = match parsed.as_object() {
        Some(o) => o.clone(),
        None => fail("bad_input", "envelope must be object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match obj.get("op") { Some(Value::String(t)) => t.clone(), _ => fail("bad_input", "op required") };
    let input = match obj.get("input") {
        Some(Value::Object(o)) => o.clone(),
        _ => fail("bad_input", "input must be object"),
    };
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Obj { v.as_object().unwrap().clone() }
    #[test]
    fn upgrade_ok() {
        let r = dispatch("confirm_upgrade_run", &inp(json!({}))).unwrap();
        assert!(r["text"].as_str().unwrap().contains("升级完成"));
    }
    #[test]
    fn deluser_protected() {
        let r = dispatch("confirm_deluser", &inp(json!({
            "user": {"id": "u1", "name": "admin"}, "confirmed": "u1",
            "protected": true}))).unwrap();
        assert!(r["text"].as_str().unwrap().contains("受保护"));
    }
    #[test]
    fn createapikey_config() {
        let r = dispatch("confirm_createapikey", &inp(json!({
            "user": {"id": "u1", "name": "api_user"},
            "key_data": {"fingerprint": "aa:bb"},
            "tenancy": "t1", "region": "ap-singapore-1"}))).unwrap();
        assert!(r["text"].as_str().unwrap().contains("key_file=oci_api_key.pem"));
        assert_eq!(r["parse_mode"], json!("Markdown"));
    }
    #[test]
    fn unknown_is_false() {
        let r = dispatch("unknown_confirm", &inp(json!({}))).unwrap();
        assert_eq!(r["handled"], json!(false));
        assert!(dispatch("nope", &inp(json!({}))).is_none());
    }
}
