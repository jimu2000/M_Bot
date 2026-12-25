//! Batch105 pure-logic core: tgbot/handlers first (VERSION 3.55, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time is an input, credentials are presence only and never echoed.
use serde_json::{json, Map, Value};
use std::io::Read;

const LIST_TTL: i64 = 30;
const DETAIL_TTL: i64 = 12;
const PAGE_SIZE: usize = 8;
const WELCOME_ZH: &str = "👋 欢迎使用 M-探长\n请选择下面的菜单开始管理你的 Oracle 实例。";
const WELCOME_EN: &str = "👋 Welcome to M-探长\nPick a menu below to manage your Oracle instances.";
const HELP_ZH: &str = "🆘 帮助\n/start 打开主菜单\n/oracle Oracle 菜单\n/instances 实例列表\n/lang 切换语言\n/help 显示本帮助";
const HELP_EN: &str = "🆘 Help\n/start main menu\n/oracle Oracle menu\n/instances instance list\n/lang switch language\n/help this help";
const ORACLE_TITLE_ZH: &str = "☁️ Oracle 菜单（共 {count} 项）";
const ORACLE_TITLE_EN: &str = "☁️ Oracle menu ({count} items)";
const NOT_IMPLEMENTED_ZH: &str = "🚧 该功能尚未实现。";
const NOT_IMPLEMENTED_EN: &str = "🚧 This feature is not implemented yet.";
const INSTANCE_GONE_ZH: &str = "⌛ 实例已过期，请重新打开实例列表。";
const INSTANCE_GONE_EN: &str = "⌛ Instance expired; reopen the instance list.";
const SWITCHED_ZH: &str = "✅ 已切换为中文。";
const SWITCHED_EN: &str = "✅ Language switched to English.";
const MENU_ITEMS: [&str; 12] = ["instances", "boot", "changeip", "users",
    "monitor", "presets", "quota", "tasks", "cost", "domains",
    "firewall", "bark"];

fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    if v.is_boolean() { None } else { v.as_f64() }
}
fn int_like(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else { n.as_f64().map(|f| f as i64) }
        }
        Value::String(t) => {
            let t = t.trim();
            let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
            if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) {
                t.parse::<i64>().ok()
            } else { None }
        }
        _ => None,
    }
}
fn lang_of(inp: &Value) -> &'static str {
    if s(get(inp, "lang")) == "en" { "en" } else { "zh" }
}
fn btn(text: &str, data: &str) -> Value {
    json!({"text": text, "callback_data": data})
}
fn back_kb(lang: &str) -> Value {
    json!([[btn(if lang == "en" { "⬅️ Back" } else { "⬅️ 返回菜单" },
                "o:menu")]])
}
fn fmt_error(err: &Value) -> String {
    let e = s(err);
    format!("❌ {}", if e.is_empty() { "未知错误" } else { e })
}
fn inst_name(inst: &Value) -> String {
    let n = s(get(inst, "display_name"));
    if !n.is_empty() { return n.to_string(); }
    let n = s(get(inst, "name"));
    if !n.is_empty() { return n.to_string(); }
    "?".to_string()
}
fn inst_state(inst: &Value) -> String {
    for k in ["state", "lifecycle_state", "lifecycle-state"] {
        let v = s(get(inst, k));
        if !v.is_empty() { return v.to_string(); }
    }
    String::new()
}
fn main_kb(lang: &str) -> Value {
    if lang == "en" {
        json!([[btn("☁️ Oracle", "o:menu"), btn("🖥️ Instances", "o:instances")],
               [btn("🆘 Help", "o:help"), btn("🌐 中文", "o:lang")]])
    } else {
        json!([[btn("☁️ Oracle 菜单", "o:menu"), btn("🖥️ 实例列表", "o:instances")],
               [btn("🆘 帮助", "o:help"), btn("🌐 English", "o:lang")]])
    }
}
fn menu_label(item: &str, lang: &str) -> &'static str {
    let pair = match item {
        "instances" => ("🖥️ 实例", "🖥️ Instances"),
        "boot" => ("🚀 开机", "🚀 Boot"),
        "changeip" => ("🔁 换 IP", "🔁 Change IP"),
        "users" => ("👥 用户", "👥 Users"),
        "monitor" => ("📡 监控", "📡 Monitor"),
        "presets" => ("⭐ 预设", "⭐ Presets"),
        "quota" => ("📊 额度", "📊 Quota"),
        "tasks" => ("⏰ 任务", "⏰ Tasks"),
        "cost" => ("💰 费用", "💰 Cost"),
        "domains" => ("🌐 域名", "🌐 Domains"),
        "firewall" => ("🛡️ 防火墙", "🛡️ Firewall"),
        _ => ("🔔 Bark", "🔔 Bark"),
    };
    if lang == "en" { pair.1 } else { pair.0 }
}
fn oracle_kb(lang: &str, page: i64, states: &Value) -> Value {
    let page = page.max(0) as usize;
    let states = dict(states);
    let mut rows: Vec<Value> = Vec::new();
    for item in MENU_ITEMS.iter().skip(page * PAGE_SIZE).take(PAGE_SIZE) {
        let mut label = menu_label(item, lang).to_string();
        if let Some(v) = states.get(*item) {
            label = format!("{} {}", if truthy(v) { "✅" } else { "⬜" }, label);
        }
        rows.push(json!([btn(&label, &format!("o:{item}"))]));
    }
    let mut nav: Vec<Value> = Vec::new();
    if page > 0 {
        nav.push(btn(if lang == "zh" { "⬅️ 上一页" } else { "⬅️ Prev" },
                     &format!("o:page:{}", page - 1)));
    }
    if (page + 1) * PAGE_SIZE < MENU_ITEMS.len() {
        nav.push(btn(if lang == "zh" { "下一页 ➡️" } else { "Next ➡️" },
                     &format!("o:page:{}", page + 1)));
    }
    if !nav.is_empty() { rows.push(Value::Array(nav)); }
    rows.push(json!([btn(if lang == "zh" { "🌐 English" } else { "🌐 中文" },
                         "o:lang")]));
    Value::Array(rows)
}
fn oracle_count(inp: &Value) -> i64 {
    let mut count = get(inp, "count").clone();
    if count.is_null() {
        if let Some(items) = get(inp, "items").as_array() {
            count = json!(items.len());
        }
    }
    int_like(&count).unwrap_or(MENU_ITEMS.len() as i64)
}
fn oracle_text(lang: &str, n: i64) -> String {
    if lang == "en" {
        format!("☁️ Oracle menu ({n} items)")
    } else {
        format!("☁️ Oracle 菜单（共 {n} 项）")
    }
}
fn oracle_text_label(inp: &Value, lang: &str) -> String {
    let label = s(get(inp, "label"));
    let text = oracle_text(lang, oracle_count(inp));
    if label.is_empty() { text } else { format!("{label}\n{text}") }
}
fn flag(inp: &Value, k: &str) -> bool {
    // Python: inp.get(k, True) truthiness
    match inp.get(k) { None => true, Some(v) => truthy(v) }
}
fn handled_flag(inp: &Value) -> bool {
    // Python: inp.get("handled", True) is not False
    !matches!(inp.get("handled"), Some(Value::Bool(false)))
}

fn action_verb(inp: &Value) -> Value {
    let action = s(get(inp, "action"));
    let lang = lang_of(inp);
    let pair = match action {
        "start" => Some(("开机", "start")),
        "stop" => Some(("关机", "stop")),
        "restart" => Some(("重启", "restart")),
        "terminate" => Some(("删除", "terminate")),
        "delete" => Some(("删除", "delete")),
        "resize" => Some(("调整规格", "resize")),
        "rename" => Some(("改名", "rename")),
        "changeip" => Some(("换 IP", "change IP")),
        "resume" => Some(("恢复", "resume")),
        "boot" => Some(("开机", "boot")),
        _ => None,
    };
    let verb = match pair {
        Some(p) => if lang == "en" { p.1 } else { p.0 },
        None => action,
    };
    json!({"ok": true, "verb": verb,
           "key": format!("instances.verb_{action}"), "lang": lang})
}
fn welcome_text(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true,
           "text": if lang == "en" { WELCOME_EN } else { WELCOME_ZH },
           "lang": lang})
}
fn help_text(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true,
           "text": if lang == "en" { HELP_EN } else { HELP_ZH },
           "lang": lang})
}
fn oracle_menu_text(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let n = oracle_count(inp);
    json!({"ok": true, "text": oracle_text(lang, n), "count": n,
           "lang": lang})
}
fn handlers_constants(_inp: &Value) -> Value {
    json!({"ok": true, "list_ttl": LIST_TTL, "detail_ttl": DETAIL_TTL,
           "page_size": PAGE_SIZE, "menu_items": MENU_ITEMS,
           "welcome_zh": WELCOME_ZH, "welcome_en": WELCOME_EN,
           "help_zh": HELP_ZH, "help_en": HELP_EN,
           "oracle_title_zh": ORACLE_TITLE_ZH,
           "oracle_title_en": ORACLE_TITLE_EN,
           "not_implemented_zh": NOT_IMPLEMENTED_ZH,
           "not_implemented_en": NOT_IMPLEMENTED_EN,
           "instance_gone_zh": INSTANCE_GONE_ZH,
           "instance_gone_en": INSTANCE_GONE_EN,
           "switched_zh": SWITCHED_ZH, "switched_en": SWITCHED_EN})
}
fn dispatch_extra(inp: &Value) -> Value {
    let item = s(get(inp, "item"));
    if !flag(inp, "import_ok") || s(get(inp, "error_stage")) == "import" {
        return json!({"ok": true, "handled": false, "item": item,
                      "calls": [], "logs": ["handlers_extra import failed"]});
    }
    if !flag(inp, "dispatch_exists") {
        return json!({"ok": true, "handled": false, "item": item,
                      "calls": [], "logs": []});
    }
    json!({"ok": true, "handled": handled_flag(inp), "item": item,
           "calls": ["dispatch_oracle_action"], "logs": []})
}
fn handle_confirm_extra(inp: &Value) -> Value {
    let action = s(get(inp, "action"));
    if !flag(inp, "import_ok") || s(get(inp, "error_stage")) == "import" {
        return json!({"ok": true, "handled": false, "action": action,
                      "args": [], "calls": [],
                      "logs": ["handlers_extra import failed"]});
    }
    if !flag(inp, "confirm_exists") {
        return json!({"ok": true, "handled": false, "action": action,
                      "args": [], "calls": [], "logs": []});
    }
    let mut args = vec![json!("query"), json!(action),
                        get(inp, "idx").clone()];
    if truthy(get(inp, "tail")) {
        args.push(get(inp, "tail").clone());
    }
    json!({"ok": true, "handled": handled_flag(inp), "action": action,
           "args": args, "calls": ["handle_confirm"], "logs": []})
}
fn menu_states_safe(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage"));
    if !flag(inp, "import_ok") || !flag(inp, "get_exists")
        || stage == "import" || stage == "other"
        || truthy(get(inp, "error")) {
        return json!({"ok": true, "states": null, "calls": []});
    }
    let states = get(inp, "states");
    json!({"ok": true,
           "states": if states.is_object() { states.clone() }
                     else { Value::Null },
           "calls": ["menu_states"]})
}
fn current_account_label(inp: &Value) -> Value {
    let profile = s(get(inp, "profile"));
    let stage = s(get(inp, "error_stage"));
    if !flag(inp, "import_ok") || stage == "import" || stage == "label" {
        return json!({"ok": true, "label": profile, "profile": profile});
    }
    let mut label = s(get(inp, "label")).to_string();
    if label.is_empty() { label = profile.to_string(); }
    let region = s(get(inp, "region"));
    let home = s(get(inp, "home_region"));
    if stage != "region" && !region.is_empty() && !home.is_empty()
        && region != home {
        let rl = s(get(inp, "region_label"));
        label = format!("{label} · {}",
                        if rl.is_empty() { region } else { rl });
    }
    json!({"ok": true, "label": label, "profile": profile})
}
fn unwrap_data(inp: &Value) -> Value {
    let data = get(inp, "data");
    let value = if let Some(inner) = data.get("data") {
        inner.clone()
    } else if truthy(data) {
        data.clone()
    } else {
        json!({})
    };
    json!({"ok": true, "value": value})
}
fn clear_cache(inp: &Value, kind: &str) -> Value {
    let mut state = dict(get(inp, "state"));
    let gen = int_like(state.get("generation").unwrap_or(&Value::Null))
        .or_else(|| int_like(get(inp, "generation")))
        .unwrap_or(0);
    state.insert("cache".into(), json!({}));
    state.insert("inflight".into(), json!({}));
    state.insert("generation".into(), json!(gen + 1));
    let mut out = json!({"ok": true, "state": state,
        "generation": gen + 1,
        "ttl": if kind == "list" { LIST_TTL } else { DETAIL_TTL },
        "calls": [format!("clear_{kind}_cache")]});
    if kind == "detail" {
        out["id"] = get(inp, "id").clone();
    }
    out
}
fn fetch_list(inp: &Value) -> Value {
    let lang = lang_of(inp);
    if s(get(inp, "error_stage")) == "list" || truthy(get(inp, "error")) {
        let err = if truthy(get(inp, "error")) {
            get(inp, "error")
        } else {
            get(inp, "error_text")
        };
        return json!({"ok": true, "instances": null, "cached": false,
                      "cache": null, "text": fmt_error(err),
                      "keyboard": back_kb(lang),
                      "calls": ["list_instances"]});
    }
    let mut instances = list(get(inp, "instances"));
    let ips = list(get(inp, "ips"));
    for (inst, ip) in instances.iter_mut().zip(ips.iter()) {
        if truthy(ip) {
            if let Some(obj) = inst.as_object_mut() {
                obj.insert("public-ip".into(), ip.clone());
            }
        }
    }
    let label = s(get(inp, "label"));
    let mut head = if lang == "zh" { "🖥️ 实例列表".to_string() }
                   else { "🖥️ Instances".to_string() };
    if !label.is_empty() { head = format!("{head}（{label}）"); }
    let mut lines = vec![if lang == "zh" {
        format!("{head}：共 {} 台", instances.len())
    } else {
        format!("{head}: {}", instances.len())
    }];
    let mut rows: Vec<Value> = Vec::new();
    for (i, inst) in instances.iter().enumerate() {
        let name = inst_name(inst);
        let state = inst_state(inst);
        let mut ip = s(get(inst, "public-ip"));
        if ip.is_empty() { ip = s(get(inst, "public_ip")); }
        let mut line = format!("{}. {name}", i + 1);
        if !state.is_empty() { line = format!("{line} [{state}]"); }
        if !ip.is_empty() { line = format!("{line} {ip}"); }
        lines.push(line);
        rows.push(json!([btn(&name, &format!("i:detail:{i}"))]));
    }
    if instances.is_empty() {
        lines.push(if lang == "zh" { "暂无实例。" } else { "No instances." }
                   .to_string());
    }
    rows.push(json!([btn(if lang == "zh" { "🔄 刷新" } else { "🔄 Refresh" },
                         "i:refresh")]));
    rows.push(back_kb(lang)[0].clone());
    let gen = int_like(get(inp, "generation"));
    let cur = int_like(get(inp, "current_generation"));
    let cached = gen.is_some() && gen == cur;
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let cache = if cached {
        json!({"instances": instances.clone(),
               "expires_at": now + LIST_TTL as f64, "generation": gen})
    } else {
        Value::Null
    };
    json!({"ok": true, "instances": instances, "cached": cached,
           "cache": cache, "text": lines.join("\n"), "keyboard": rows,
           "calls": ["list_instances", "attach_public_ips"]})
}
fn expiry(entry: &Value) -> Option<f64> {
    for k in ["expires_at", "expires", "expiry"] {
        if let Some(n) = num(get(entry, k)) { return Some(n); }
    }
    None
}
fn result_parts(result: &Value) -> (Value, String, Value) {
    if let Some(arr) = result.as_array() {
        return (Value::Array(arr.clone()), String::new(), json!([]));
    }
    let inst = get(result, "instances");
    let instances = if inst.is_array() { inst.clone() } else { Value::Null };
    let kb = get(result, "keyboard");
    (instances, s(get(result, "text")).to_string(),
     if kb.is_array() { kb.clone() } else { json!([]) })
}
fn load_list(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let key = json!([s(get(inp, "profile")), s(get(inp, "region")), lang]);
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let entry = get(inp, "entry");
    if !truthy(get(inp, "refresh")) && entry.is_object()
        && !dict(entry).is_empty() {
        if let Some(exp) = expiry(entry) {
            if now < exp {
                let (instances, text, kb) = result_parts(entry);
                return json!({"ok": true, "key": key, "source": "cache",
                    "instances": instances, "text": text, "keyboard": kb,
                    "store": true,
                    "generation": int_like(get(entry, "generation")),
                    "calls": ["store_instances"]});
            }
        }
    }
    let (instances, text, kb) = result_parts(get(inp, "result"));
    let gen = int_like(get(inp, "generation")).unwrap_or_else(|| {
        int_like(get(entry, "generation")).unwrap_or(0) + 1
    });
    let (calls, source) = if truthy(get(inp, "inflight")) {
        (json!(["shield_inflight"]), "inflight")
    } else {
        (json!(["create_inflight", "shield_inflight", "cleanup_inflight"]),
         "fetch")
    };
    json!({"ok": true, "key": key, "source": source,
           "instances": instances.clone(), "text": text, "keyboard": kb,
           "store": !instances.is_null(), "generation": gen,
           "calls": calls})
}
fn fetch_detail(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage"));
    let detail = get(inp, "detail");
    let ip = get(inp, "ip");
    if stage == "detail" || truthy(get(inp, "detail_error"))
        || detail.is_null() {
        let ip_out = if stage != "other" { ip.clone() } else { Value::Null };
        return json!({"ok": true, "detail": null, "ip": ip_out.clone(),
                      "pair": [null, ip_out], "cached": false,
                      "cache": null, "calls": ["gather_detail"]});
    }
    let gen = int_like(get(inp, "generation"));
    let mut cur = int_like(get(inp, "current_generation"));
    if cur.is_none() { cur = int_like(get(inp, "current")); }
    let cached = gen.is_some() && gen == cur;
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let cache = if cached {
        json!({"detail": detail.clone(), "ip": ip.clone(),
               "expires_at": now + DETAIL_TTL as f64, "generation": gen})
    } else {
        Value::Null
    };
    json!({"ok": true, "detail": detail.clone(), "ip": ip.clone(),
           "pair": [detail.clone(), ip.clone()], "cached": cached,
           "cache": cache, "calls": ["gather_detail"]})
}
fn get_detail(inp: &Value) -> Value {
    let key = json!([s(get(inp, "profile")), s(get(inp, "region")),
                     get(inp, "id").clone()]);
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let entry = get(inp, "entry");
    if entry.is_object() && !dict(entry).is_empty() {
        if let Some(exp) = expiry(entry) {
            if now < exp {
                let detail = get(entry, "detail").clone();
                let ip = get(entry, "ip").clone();
                return json!({"ok": true, "key": key, "source": "cache",
                    "detail": detail.clone(), "ip": ip.clone(),
                    "pair": [detail, ip], "calls": []});
            }
        }
    }
    let result = get(inp, "result");
    let detail = get(result, "detail").clone();
    let ip = get(result, "ip").clone();
    let (calls, source) = if truthy(get(inp, "inflight")) {
        (json!(["shield_inflight"]), "inflight")
    } else {
        (json!(["create_inflight", "shield_inflight", "cleanup_inflight"]),
         "fetch")
    };
    json!({"ok": true, "key": key, "source": source,
           "detail": detail.clone(), "ip": ip.clone(),
           "pair": [detail, ip], "calls": calls})
}
fn start_command(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true, "calls": ["reply"],
           "text": if lang == "en" { WELCOME_EN } else { WELCOME_ZH },
           "keyboard": main_kb(lang), "lang": lang})
}
fn help_command(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true, "calls": ["reply_text"],
           "text": if lang == "en" { HELP_EN } else { HELP_ZH },
           "lang": lang})
}
fn toggle_lang(cur: &str, new: &str) -> &'static str {
    if new == "zh" { "zh" }
    else if new == "en" { "en" }
    else if cur == "zh" { "en" } else { "zh" }
}
fn lang_command(inp: &Value) -> Value {
    let new = toggle_lang(lang_of(inp), s(get(inp, "new_lang")));
    json!({"ok": true, "calls": ["set_lang", "reply"],
           "user_id": get(inp, "user_id").clone(), "lang": new,
           "text": if new == "en" { SWITCHED_EN } else { SWITCHED_ZH },
           "keyboard": main_kb(new)})
}
fn oracle_command(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true, "calls": ["reply"],
           "text": oracle_text_label(inp, lang),
           "keyboard": oracle_kb(lang, 0, get(inp, "states")),
           "page": 0, "lang": lang, "label": s(get(inp, "label"))})
}
fn instances_text_kb(inp: &Value, lang: &str) -> (String, Value) {
    let text = s(get(inp, "text"));
    let text = if text.is_empty() {
        if lang == "zh" { "🖥️ 实例列表" } else { "🖥️ Instances" }.to_string()
    } else {
        text.to_string()
    };
    let kb = get(inp, "keyboard");
    (text, if kb.is_array() { kb.clone() } else { back_kb(lang) })
}
fn instances_command(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let (text, kb) = instances_text_kb(inp, lang);
    json!({"ok": true, "calls": ["load_list", "reply"], "text": text,
           "keyboard": kb, "lang": lang})
}
fn cleanup_switch(inp: &Value) -> Value {
    if !flag(inp, "import_ok") || !flag(inp, "delete_exists")
        || s(get(inp, "error_stage")) == "import" {
        return json!({"ok": true, "calls": [], "delete_ids": []});
    }
    let mut current = get(inp, "current_message_id").clone();
    if current.is_null() { current = get(inp, "current_id").clone(); }
    let mut ids: Vec<Value> = Vec::new();
    let mut candidates = list(get(inp, "message_ids"));
    candidates.push(get(inp, "query_message_id").clone());
    for mid in candidates {
        if !mid.is_null() && mid != current && !ids.contains(&mid) {
            ids.push(mid);
        }
    }
    if get(inp, "chat_id").is_null() { ids.clear(); }
    json!({"ok": true,
           "calls": vec!["delete_message"; ids.len()],
           "delete_ids": ids, "chat_id": get(inp, "chat_id").clone()})
}
fn oracle_menu_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let data = s(get(inp, "data"));
    let parts: Vec<&str> = if data.is_empty() {
        Vec::new()
    } else {
        data.split(':').collect()
    };
    if data == "o:lang" {
        let new = toggle_lang(lang, s(get(inp, "new_lang")));
        return json!({"ok": true, "answer": true, "data": data,
            "calls": ["answer", "clear_cpu_cache", "set_lang",
                      "cleanup_switch", "reply"],
            "lang": new, "page": 0,
            "text": oracle_text_label(inp, new),
            "keyboard": oracle_kb(new, 0, get(inp, "states"))});
    }
    if data == "o:menu" {
        return json!({"ok": true, "answer": true, "data": data,
            "calls": ["answer", "clear_cpu_cache", "cleanup_switch",
                      "reply"],
            "lang": lang, "page": 0,
            "text": oracle_text_label(inp, lang),
            "keyboard": oracle_kb(lang, 0, get(inp, "states"))});
    }
    if parts.len() == 3 && parts[1] == "page" {
        let page = int_like(&json!(parts[2])).unwrap_or(0).max(0);
        return json!({"ok": true, "answer": true, "data": data,
            "calls": ["answer", "clear_cpu_cache", "edit"],
            "lang": lang, "page": page,
            "text": oracle_text_label(inp, lang),
            "keyboard": oracle_kb(lang, page, get(inp, "states"))});
    }
    if data == "o:instances" {
        let (text, kb) = instances_text_kb(inp, lang);
        return json!({"ok": true, "answer": true, "data": data,
            "calls": ["answer", "clear_cpu_cache", "load_list", "edit"],
            "lang": lang, "page": 0, "text": text, "keyboard": kb});
    }
    let item = if parts.len() > 1 { parts[1] } else { "" };
    if !flag(inp, "dispatch_handled") {
        return json!({"ok": true, "answer": true, "data": data,
            "calls": ["answer", "clear_cpu_cache", "dispatch_extra",
                      "reply"],
            "item": item, "handled": false, "lang": lang,
            "text": if lang == "en" { NOT_IMPLEMENTED_EN }
                    else { NOT_IMPLEMENTED_ZH },
            "keyboard": back_kb(lang)});
    }
    json!({"ok": true, "answer": true, "data": data,
           "calls": ["answer", "clear_cpu_cache", "dispatch_extra"],
           "item": item, "handled": true, "lang": lang,
           "text": "", "keyboard": []})
}
fn instance_list_callback(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let (text, kb) = instances_text_kb(inp, lang);
    json!({"ok": true, "answer": true,
           "calls": ["answer", "clear_list_cache", "load_list", "edit"],
           "refresh": true, "lang": lang, "text": text, "keyboard": kb})
}
fn noop_callback(_inp: &Value) -> Value {
    json!({"ok": true, "answer": true, "calls": ["answer"],
           "text": "", "keyboard": []})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "action_verb" => action_verb(inp),
        "welcome_text" => welcome_text(inp),
        "help_text" => help_text(inp),
        "oracle_menu_text" => oracle_menu_text(inp),
        "handlers_constants" => handlers_constants(inp),
        "dispatch_extra" => dispatch_extra(inp),
        "handle_confirm_extra" => handle_confirm_extra(inp),
        "menu_states_safe" => menu_states_safe(inp),
        "current_account_label" => current_account_label(inp),
        "unwrap_data" => unwrap_data(inp),
        "clear_list_cache" => clear_cache(inp, "list"),
        "fetch_list" => fetch_list(inp),
        "load_list" => load_list(inp),
        "clear_detail_cache" => clear_cache(inp, "detail"),
        "fetch_detail" => fetch_detail(inp),
        "get_detail" => get_detail(inp),
        "start_command" => start_command(inp),
        "help_command" => help_command(inp),
        "lang_command" => lang_command(inp),
        "oracle_command" => oracle_command(inp),
        "instances_command" => instances_command(inp),
        "cleanup_switch" => cleanup_switch(inp),
        "oracle_menu_callback" => oracle_menu_callback(inp),
        "instance_list_callback" => instance_list_callback(inp),
        "noop_callback" => noop_callback(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": msg}}));
    std::process::exit(1);
}

fn main() {
    let mut buf = String::new();
    if std::io::stdin().take(1_048_577).read_to_string(&mut buf).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if buf.len() > 1_048_576 {
        fail("bad_input", "stdin exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { Value::Object(Map::new()) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn verb_and_welcome() {
        let r = action_verb(&json!({"action": "terminate"}));
        assert_eq!(s(get(&r, "verb")), "删除");
        let r = welcome_text(&json!({"lang": "en"}));
        assert!(s(get(&r, "text")).contains("Welcome"));
    }
    #[test]
    fn handled_is_not_false() {
        let r = dispatch_extra(&json!({"item": "boot", "handled": null}));
        assert_eq!(get(&r, "handled").as_bool(), Some(true));
        let r = dispatch_extra(&json!({"item": "boot", "handled": false}));
        assert_eq!(get(&r, "handled").as_bool(), Some(false));
    }
    #[test]
    fn list_cache_generation() {
        let r = fetch_list(&json!({"instances": [], "ips": [],
            "generation": 2, "current_generation": 2, "now": 100}));
        assert_eq!(get(&r, "cached").as_bool(), Some(true));
        assert_eq!(num(get(get(&r, "cache"), "expires_at")), Some(130.0));
        let r = fetch_list(&json!({"instances": [], "generation": 1,
            "current_generation": 2, "now": 100}));
        assert_eq!(get(&r, "cached").as_bool(), Some(false));
    }
    #[test]
    fn oracle_page_and_lang() {
        let r = oracle_menu_callback(&json!({"data": "o:page:x"}));
        assert_eq!(get(&r, "page").as_i64(), Some(0));
        let r = lang_command(&json!({"lang": "zh"}));
        assert_eq!(s(get(&r, "lang")), "en");
    }
}
