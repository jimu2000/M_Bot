//! Batch70 pure-logic core: web/routes/monitor (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const ACTIONS: [&str; 3] = ["notify", "block", "limit"];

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
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value { inp.get(k).unwrap_or(&Value::Null) }
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn bad(msg: &str) -> Value { json!({"status":400,"body":{"ok":false,"error":msg}}) }
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn take_chars(t: &str, n: usize) -> String { t.chars().take(n).collect() }

fn parse_float(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_out(x: f64) -> Value {
    if x == x.trunc() && x.abs() < 1e15 {
        json!(x as i64)
    } else {
        json!(x)
    }
}
fn fmt_gb(x: f64) -> String {
    if x == x.trunc() && x.abs() < 1e15 {
        format!("{}GB", x as i64)
    } else {
        format!("{}GB", x)
    }
}

fn default_presets() -> Value {
    json!([
        {"name":"200GB 日常提醒（推荐）","threshold_gb":200,"action":"notify"},
        {"name":"1TB 轻度使用","threshold_gb":1024,"action":"notify"},
        {"name":"5TB 半程预警","threshold_gb":5120,"action":"limit"},
        {"name":"9TB 封顶保护（推荐阻断）","threshold_gb":9216,"action":"block"}
    ])
}

fn clean_presets_list(raw: &Value) -> Value {
    let mut out: Vec<Value> = Vec::new();
    for item in arr(raw).iter().take(20) {
        if !item.is_object() { continue; }
        let tval = if item.get("threshold_gb").is_some() {
            get(item, "threshold_gb")
        } else {
            get(item, "threshold")
        };
        let t = match parse_float(tval) {
            Some(t) if t > 0.0 && t.is_finite() => t,
            _ => continue,
        };
        let action = if ACTIONS.contains(&s(get(item, "action"))) {
            s(get(item, "action"))
        } else { "notify" };
        let name0 = take_chars(s(get(item, "name")).trim(), 60);
        let name = if name0.is_empty() { fmt_gb(t) } else { name0 };
        out.push(json!({"name":name,"threshold_gb":num_out(t),"action":action}));
    }
    if out.is_empty() { default_presets() } else { Value::Array(out) }
}

fn labels_of(inp: &Value) -> (Map<String, Value>, Map<String, Value>) {
    let mut kind = obj(&json!({"traffic_guard":"流量看门狗","keepalive":"停机保活","auto_stop":"流量自动关机"}));
    let mut action = obj(&json!({"notify":"仅通知","block":"阻断","limit":"限速"}));
    let lab = get(inp, "labels");
    for (k, v) in obj(get(lab, "kind")) { kind.insert(k, v); }
    for (k, v) in obj(get(lab, "action")) { action.insert(k, v); }
    (kind, action)
}
fn label_get(map: &Map<String, Value>, key: &str) -> Value {
    map.get(key).cloned().unwrap_or_else(|| json!(key))
}

fn resolve_profile_value(profile: &Value, profiles: &Value, default: &Value) -> Value {
    let profiles = arr(profiles);
    if profiles.iter().any(|p| p == profile) { return profile.clone(); }
    let is_defaultish = profile.is_null() || profile == &json!("") || profile == &json!("DEFAULT");
    if is_defaultish && profiles.iter().any(|p| p == default) { return default.clone(); }
    profile.clone()
}

fn guard_threshold(guard: &Value) -> Value {
    if guard.get("threshold_gb").is_some() {
        get(guard, "threshold_gb").clone()
    } else {
        get(guard, "threshold").clone()
    }
}
fn notify_of(guard: &Value) -> bool {
    if guard.get("notify").is_some() { truthy(get(guard, "notify")) } else { true }
}

fn traffic_rule_dict(guard: &Value, kind: &Map<String, Value>,
                     action_labels: &Map<String, Value>, normalized: Option<&Value>) -> Value {
    let guard = if guard.is_object() { guard.clone() } else { json!({}) };
    let action = if truthy(get(&guard, "action")) { s(get(&guard, "action")).to_string() }
                 else { "notify".to_string() };
    let ids = match normalized {
        Some(v) => arr(v),
        None => arr(get(&guard, "instance_ids")),
    };
    json!({
        "id":"traffic_guard","kind":"traffic_guard",
        "kind_label":label_get(kind, "traffic_guard"),
        "enabled":truthy(get(&guard, "enabled")),"name":"流量看门狗",
        "instance_id":null,"threshold_gb":guard_threshold(&guard),
        "action":action,"action_label":label_get(action_labels, &action),
        "notify":notify_of(&guard),"instance_ids":ids,
        "last_applied":get(&guard, "last_applied").clone(),
        "source":"traffic_guard","warning":null
    })
}

fn keepalive_rule_dict(iid: &Value, enabled: &Value, kind: &Map<String, Value>) -> Value {
    let id_str = py_str(iid);
    let tail: String = {
        let chars: Vec<char> = id_str.chars().collect();
        let start = chars.len().saturating_sub(4);
        chars[start..].iter().collect()
    };
    json!({
        "id":format!("keepalive:{}", id_str),"kind":"keepalive",
        "kind_label":label_get(kind, "keepalive"),
        "enabled":truthy(enabled),
        "name":format!("停机保活（…{}）", tail),
        "instance_id":iid.clone(),"threshold_gb":null,"action":null,
        "action_label":null,"notify":null,"instance_ids":[iid.clone()],
        "last_applied":null,"source":"keepalive","warning":null
    })
}

fn stored_rule_dict(rule: &Value, kind: &Map<String, Value>,
                    warning: &Value, fmt_threshold: &Value) -> Value {
    let rule = if rule.is_object() { rule.clone() } else { json!({}) };
    let rkind = get(&rule, "kind").clone();
    let threshold = guard_threshold(&rule);
    let label: Value = if rkind == json!("auto_stop") {
        let fmt = if !fmt_threshold.is_null() {
            py_str(fmt_threshold)
        } else {
            match parse_float(&threshold) {
                Some(t) => fmt_gb(t),
                None => format!("{}GB", py_str(&threshold)),
            }
        };
        json!(format!("流量超 {} 自动关机", fmt))
    } else { Value::Null };
    let instance = if rule.get("instance_id").is_some() {
        get(&rule, "instance_id").clone()
    } else { get(&rule, "instance").clone() };
    let ids = if truthy(&instance) { vec![instance.clone()] } else { vec![] };
    json!({
        "id":get(&rule, "id").clone(),"kind":rkind.clone(),
        "kind_label":if rkind.is_string() { label_get(kind, s(&rkind)) } else { rkind.clone() },
        "enabled":truthy(get(&rule, "enabled")),"name":get(&rule, "name").clone(),
        "instance_id":instance,"threshold_gb":threshold,
        "action":null,"action_label":label,"notify":null,
        "instance_ids":ids,"last_applied":null,"source":"rules",
        "warning":if rkind == json!("auto_stop") { warning.clone() } else { Value::Null }
    })
}

fn keepalive_enabled(v: &Value) -> bool {
    if v.is_object() { truthy(get(v, "enabled")) } else { truthy(v) }
}

fn get_rules_dict(inp: &Value) -> Value {
    let (kind, action_labels) = labels_of(inp);
    let profile = resolve_profile_value(get(inp, "profile"), get(inp, "profiles"),
                                        get(inp, "default_profile"));
    let mut guard = if get(inp, "guard").is_object() { get(inp, "guard").clone() } else { json!({}) };
    let mut keepalive = obj(get(inp, "keepalive"));
    let stored_raw = get(inp, "stored");
    let mut stored = if stored_raw.is_object() { arr(get(stored_raw, "rules")) }
                     else { arr(stored_raw) };
    if truthy(get(inp, "load_error")) {
        guard = json!({});
        keepalive = Map::new();
        stored = vec![];
    }
    let auto_open = keepalive.values().any(|v| keepalive_enabled(v));
    let mut rules: Vec<Value> = vec![traffic_rule_dict(&guard, &kind, &action_labels, None)];
    let mut ka_keys: Vec<String> = keepalive.keys().cloned().collect();
    ka_keys.sort();
    for iid in &ka_keys {
        let en = keepalive_enabled(&keepalive[iid]);
        rules.push(keepalive_rule_dict(&json!(iid), &json!(en), &kind));
    }
    for rule in &stored {
        if rule.is_object() && get(rule, "kind") != &json!("auto_stop") {
            rules.push(stored_rule_dict(rule, &kind, &Value::Null, &Value::Null));
        }
    }
    let action = if truthy(get(&guard, "action")) { s(get(&guard, "action")).to_string() }
                 else { "notify".to_string() };
    let tg_profile = if truthy(get(&guard, "profile")) {
        get(&guard, "profile").clone()
    } else if truthy(&profile) { profile.clone() } else { json!("DEFAULT") };
    json!({
        "profile":profile,
        "monitor_enabled":truthy(get(&guard, "enabled")) || auto_open,
        "auto_open":auto_open,
        "rules":rules,
        "trafficGuard":{
            "enabled":truthy(get(&guard, "enabled")),
            "threshold_gb":guard_threshold(&guard),
            "action":action,"action_label":label_get(&action_labels, &action),
            "notify":notify_of(&guard),
            "instance_ids":arr(get(&guard, "instance_ids")),
            "last_applied":get(&guard, "last_applied").clone(),
            "profile":tg_profile,
            "presets":clean_presets_list(get(&guard, "presets"))
        }
    })
}

fn validate_guard_body(body: &Value) -> Result<(String, f64), Value> {
    let action = if get(body, "action").is_null() { "notify".to_string() }
                 else { s(get(body, "action")).to_string() };
    if !ACTIONS.contains(&action.as_str()) {
        return Err(bad("action 只能是 notify / block / limit"));
    }
    let raw_t = if get(body, "threshold_gb").is_null() { json!(200) }
                else { get(body, "threshold_gb").clone() };
    match parse_float(&raw_t) {
        Some(t) if t > 0.0 && t.is_finite() => Ok((action, t)),
        _ => Err(bad("threshold_gb 必须是正数")),
    }
}
fn counts(results: &[Value]) -> (usize, usize) {
    let ok_n = results.iter().filter(|r| r.is_object() && truthy(get(r, "ok"))).count();
    (ok_n, results.len() - ok_n)
}

fn op_clean_presets(inp: &Value) -> Value {
    json!({"presets": clean_presets_list(get(inp, "raw"))})
}
fn op_resolve_profile(inp: &Value) -> Value {
    if truthy(get(inp, "error")) {
        return json!({"error":get(inp, "error").clone(),"reload":true});
    }
    json!({"profile":resolve_profile_value(get(inp, "profile"), get(inp, "profiles"),
                                           get(inp, "default_profile")),"reload":true})
}
fn op_dispatch(inp: &Value) -> Value {
    let profile = get(inp, "profile").clone();
    let call = json!({"list_running":true,"refresh":false,"profile":profile.clone(),
        "threshold_gb":get(inp, "threshold_gb").clone(),
        "action":get(inp, "action").clone(),
        "notify":truthy(get(inp, "notify")),
        "username":get(inp, "username").clone()});
    if truthy(get(inp, "error_text")) {
        return json!({"results":[{"profile":profile,"instance_id":null,
            "instance_name":null,"ok":false,
            "message":format!("查实例失败：{}", py_str(get(inp, "error_text")))}],
            "call":call});
    }
    let scope = arr(get(inp, "instance_ids"));
    let mut instances: Vec<Value> = arr(get(inp, "instances")).into_iter()
        .filter(|i| i.is_object()).collect();
    if !scope.is_empty() {
        instances.retain(|i| scope.iter().any(|x| x == get(i, "id")));
    }
    if instances.is_empty() {
        return json!({"results":[{"profile":profile,"instance_id":null,
            "instance_name":null,"ok":true,"message":"无运行中实例，配置已保存"}],
            "call":call});
    }
    let hosts = obj(get(inp, "hosts"));
    let results_in = obj(get(inp, "results_input"));
    let mut out: Vec<Value> = Vec::new();
    for inst in &instances {
        let iid = get(inst, "id").clone();
        let name = if truthy(get(inst, "name")) { get(inst, "name").clone() }
                   else if truthy(get(inst, "display-name")) { get(inst, "display-name").clone() }
                   else { iid.clone() };
        let mut entry = obj(&json!({"profile":profile.clone(),"instance_id":iid.clone(),
                                    "instance_name":name}));
        let host = hosts.get(s(&iid)).cloned().unwrap_or(Value::Null);
        if !truthy(&host) {
            entry.insert("ok".into(), json!(false));
            entry.insert("message".into(), json!("无公网 IP 或未配置 SSH 密钥"));
            out.push(Value::Object(entry));
            continue;
        }
        let r = results_in.get(s(&iid)).cloned().unwrap_or(json!({}));
        let r = if r.is_object() { r } else { json!({}) };
        if truthy(get(&r, "error")) {
            entry.insert("ok".into(), json!(false));
            entry.insert("message".into(),
                         json!(take_chars(&py_str(get(&r, "error")), 200)));
            out.push(Value::Object(entry));
            continue;
        }
        let out_text = s(get(&r, "out")).to_string();
        let err_text = s(get(&r, "err")).to_string();
        let ok = get(&r, "code") == &json!(0) && out_text.contains("APPLIED");
        let msg = if ok {
            "已应用".to_string()
        } else {
            let text = if !err_text.is_empty() { err_text } else { out_text };
            let trimmed = text.trim();
            if trimmed.is_empty() {
                "下发失败".to_string()
            } else {
                take_chars(trimmed.lines().last().unwrap_or(""), 200)
            }
        };
        entry.insert("ok".into(), json!(ok));
        entry.insert("message".into(), json!(msg));
        out.push(Value::Object(entry));
    }
    json!({"results":out,"call":call})
}
fn op_traffic_rule(inp: &Value) -> Value {
    let (kind, action_labels) = labels_of(inp);
    let normalized = if inp.get("normalized_ids").is_some() && !get(inp, "normalized_ids").is_null() {
        Some(get(inp, "normalized_ids"))
    } else { None };
    traffic_rule_dict(get(inp, "guard"), &kind, &action_labels, normalized)
}
fn op_keepalive_rule(inp: &Value) -> Value {
    let (kind, _) = labels_of(inp);
    keepalive_rule_dict(get(inp, "id"), get(inp, "enabled"), &kind)
}
fn op_stored_rule(inp: &Value) -> Value {
    let (kind, _) = labels_of(inp);
    stored_rule_dict(get(inp, "rule"), &kind, get(inp, "warning"),
                     get(inp, "fmt_threshold"))
}
fn op_get_rules(inp: &Value) -> Value { get_rules_dict(inp) }
fn op_rules_route(inp: &Value) -> Value {
    let mut body = obj(&get_rules_dict(inp));
    body.insert("ok".into(), json!(true));
    // ok first to mirror Python merge order is not required for equality.
    json!({"status":200,"body":Value::Object(body)})
}
fn op_update_guard(inp: &Value) -> Value {
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let (action, t) = match validate_guard_body(&body) {
        Ok(v) => v,
        Err(e) => return e,
    };
    let (_kind, action_labels) = labels_of(inp);
    let guard = if get(inp, "guard").is_object() { get(inp, "guard").clone() } else { json!({}) };
    let profile = resolve_profile_value(get(&body, "profile"), get(inp, "profiles"),
                                        get(inp, "default_profile"));
    let saved = if get(inp, "saved").is_object() {
        get(inp, "saved").clone()
    } else {
        let mut sv = obj(&guard);
        sv.insert("enabled".into(), json!(truthy(get(&body, "enabled"))));
        sv.insert("threshold_gb".into(), num_out(t));
        sv.insert("action".into(), json!(action.clone()));
        sv.insert("notify".into(), json!(notify_of(&body)));
        sv.insert("instance_ids".into(), json!(arr(get(&body, "instance_ids"))));
        sv.insert("profile".into(), profile.clone());
        if !get(&body, "presets").is_null() {
            sv.insert("presets".into(), clean_presets_list(get(&body, "presets")));
        }
        Value::Object(sv)
    };
    let results = if truthy(get(&saved, "enabled")) { arr(get(inp, "results")) } else { vec![] };
    let (ok_n, fail_n) = counts(&results);
    let s_action = if truthy(get(&saved, "action")) {
        s(get(&saved, "action")).to_string()
    } else { action.clone() };
    let tg_profile = if truthy(get(&saved, "profile")) {
        get(&saved, "profile").clone()
    } else if truthy(&profile) { profile.clone() } else { json!("DEFAULT") };
    json!({
        "status":200,
        "body":{"ok":true,"results":results,"succeeded":ok_n,"failed":fail_n,
            "trafficGuard":{
                "enabled":truthy(get(&saved, "enabled")),
                "threshold_gb":guard_threshold(&saved),
                "action":s_action,"action_label":label_get(&action_labels, &s_action),
                "notify":notify_of(&saved),
                "instance_ids":arr(get(&saved, "instance_ids")),
                "last_applied":get(&saved, "last_applied").clone(),
                "profile":tg_profile,
                "presets":clean_presets_list(get(&saved, "presets"))}},
        "call":{"resolve_profile":profile,"save":true,
                "dispatch":truthy(get(&saved, "enabled")),
                "username":get(inp, "username").clone()}
    })
}
fn op_apply_all(inp: &Value) -> Value {
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let (_action, _t) = match validate_guard_body(&body) {
        Ok(v) => v,
        Err(e) => return e,
    };
    let profiles = arr(get(inp, "profiles"));
    let results_by = obj(get(inp, "results_by_profile"));
    let mut results: Vec<Value> = Vec::new();
    let mut dispatched: Vec<Value> = Vec::new();
    for profile in &profiles {
        if truthy(get(&body, "enabled")) {
            dispatched.push(profile.clone());
            if let Some(list) = results_by.get(s(profile)) {
                results.extend(arr(list));
            }
        }
    }
    if results_by.is_empty() && get(inp, "results").is_array() {
        results = arr(get(inp, "results"));
    }
    let (ok_n, fail_n) = counts(&results);
    json!({"status":200,
        "body":{"ok":true,"results":results,"succeeded":ok_n,"failed":fail_n},
        "call":{"reload":true,"profiles":profiles,
                "dispatch_profiles":dispatched,
                "username":get(inp, "username").clone()}})
}
fn op_create_rule(inp: &Value) -> Value {
    if truthy(get(inp, "error_text")) {
        return json!({"status":400,"body":{"ok":false,
            "error":get(inp, "error_text").clone()}});
    }
    let (kind, _) = labels_of(inp);
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let rule = if get(inp, "rule").is_object() {
        get(inp, "rule").clone()
    } else {
        json!({"id":null,"kind":get(&body, "kind").clone(),
               "name":get(&body, "name").clone(),
               "instance_id":get(&body, "instance_id").clone(),
               "threshold_gb":get(&body, "threshold_gb").clone(),
               "enabled":truthy(get(&body, "enabled"))})
    };
    let mut fields = Map::new();
    for k in ["kind", "name", "instance_id", "threshold_gb", "enabled", "ack"] {
        fields.insert(k.into(), get(&body, k).clone());
    }
    json!({"status":201,
        "body":{"ok":true,"rule":stored_rule_dict(&rule, &kind, &Value::Null, &Value::Null)},
        "call":{"fields":Value::Object(fields)}})
}
fn is_projection(id: &Value) -> bool {
    id == &json!("traffic_guard") || s(id).starts_with("keepalive:")
}
fn op_update_rule(inp: &Value) -> Value {
    let rule_id = get(inp, "id").clone();
    if is_projection(&rule_id) {
        return bad("流量守护 / 停机保活是已有配置的投影，不能在这里修改，只能开关");
    }
    if truthy(get(inp, "error_text")) {
        return json!({"status":400,"body":{"ok":false,
            "error":get(inp, "error_text").clone()}});
    }
    if !get(inp, "rule").is_object() {
        return json!({"status":404,"body":{"ok":false,
            "error":format!("监控规则不存在：{}", py_str(&rule_id))}});
    }
    let (kind, _) = labels_of(inp);
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let mut fields = Map::new();
    for k in ["kind", "name", "instance_id", "threshold_gb", "enabled", "ack"] {
        if !get(&body, k).is_null() {
            fields.insert(k.into(), get(&body, k).clone());
        }
    }
    json!({"status":200,
        "body":{"ok":true,
            "rule":stored_rule_dict(get(inp, "rule"), &kind, &Value::Null, &Value::Null)},
        "call":{"fields":Value::Object(fields)}})
}
fn op_delete_rule(inp: &Value) -> Value {
    let rule_id = get(inp, "id").clone();
    if is_projection(&rule_id) {
        return bad("流量守护 / 停机保活是已有配置的投影，不能删除，只能关闭");
    }
    if !truthy(get(inp, "deleted")) {
        return json!({"status":404,"body":{"ok":false,
            "error":format!("监控规则不存在：{}", py_str(&rule_id))}});
    }
    json!({"status":200,"body":{"ok":true,"rule_id":rule_id}})
}
fn op_toggle_rule(inp: &Value) -> Value {
    let rule_id = get(inp, "id").clone();
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let enabled = truthy(get(&body, "enabled"));
    let (kind, action_labels) = labels_of(inp);
    if rule_id == json!("traffic_guard") {
        let guard = if get(inp, "guard").is_object() { get(inp, "guard").clone() } else { json!({}) };
        let saved = if get(inp, "saved_guard").is_object() {
            get(inp, "saved_guard").clone()
        } else {
            let mut sv = obj(&guard);
            sv.insert("enabled".into(), json!(enabled));
            Value::Object(sv)
        };
        return json!({"status":200,
            "body":{"ok":true,"rule":traffic_rule_dict(&saved, &kind, &action_labels, None)},
            "call":{"save_guard":true,"profile":null}});
    }
    if s(&rule_id).starts_with("keepalive:") {
        let instance = s(&rule_id)["keepalive:".len()..].to_string();
        let keepalive = obj(get(inp, "keepalive"));
        if !keepalive.contains_key(&instance) {
            return json!({"status":404,"body":{"ok":false,
                "error":format!("停机保活实例不存在：{}", instance)}});
        }
        let saved_enabled = if get(inp, "saved_keepalive").is_null() {
            json!(enabled)
        } else {
            get(inp, "saved_keepalive").clone()
        };
        return json!({"status":200,
            "body":{"ok":true,"rule":keepalive_rule_dict(&json!(instance), &saved_enabled, &kind)},
            "call":{"save_keepalive":true,"instance_id":instance,
                    "reset_state":enabled}});
    }
    if truthy(get(inp, "error_text")) {
        return json!({"status":400,"body":{"ok":false,
            "error":get(inp, "error_text").clone()}});
    }
    if !get(inp, "rule").is_object() {
        return json!({"status":404,"body":{"ok":false,
            "error":format!("监控规则不存在：{}", py_str(&rule_id))}});
    }
    let mut rule = obj(get(inp, "rule"));
    rule.insert("enabled".into(), json!(enabled));
    json!({"status":200,
        "body":{"ok":true,
            "rule":stored_rule_dict(&Value::Object(rule), &kind, &Value::Null, &Value::Null)},
        "call":{"set_enabled":true,"ack":truthy(get(&body, "ack"))}})
}
fn op_defaults(_inp: &Value) -> Value {
    json!({
        "guard":{"enabled":false,"threshold_gb":200,"action":"notify","notify":true,
                 "instance_ids":[],"profile":null,"presets":null},
        "rule":{"kind":null,"name":null,"instance_id":null,"threshold_gb":null,
                "enabled":false,"ack":false},
        "rule_update":{"kind":null,"name":null,"instance_id":null,"threshold_gb":null,
                       "enabled":null,"ack":null},
        "toggle":{"enabled":null,"ack":false},
        "required":{"rule":["kind"],"toggle":["enabled"]}
    })
}
fn op_constants(_inp: &Value) -> Value {
    json!({
        "max_presets":20,"max_name":60,"actions":["notify","block","limit"],
        "default_presets":default_presets(),
        "routes":[
            {"method":"GET","path":"/api/monitor/rules"},
            {"method":"POST","path":"/api/monitor/guard"},
            {"method":"POST","path":"/api/monitor/guard/apply-all"},
            {"method":"POST","path":"/api/monitor/rules"},
            {"method":"PUT","path":"/api/monitor/rules/{rule_id}"},
            {"method":"DELETE","path":"/api/monitor/rules/{rule_id}"},
            {"method":"POST","path":"/api/monitor/rules/{rule_id}/toggle"}
        ]
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "clean_presets" => op_clean_presets(inp),
        "resolve_monitor_profile" => op_resolve_profile(inp),
        "dispatch_guard" => op_dispatch(inp),
        "traffic_rule" => op_traffic_rule(inp),
        "keepalive_rule" => op_keepalive_rule(inp),
        "stored_rule" => op_stored_rule(inp),
        "get_rules" => op_get_rules(inp),
        "monitor_rules_route" => op_rules_route(inp),
        "update_guard_route" => op_update_guard(inp),
        "apply_all_route" => op_apply_all(inp),
        "create_rule_route" => op_create_rule(inp),
        "update_rule_route" => op_update_rule(inp),
        "delete_rule_route" => op_delete_rule(inp),
        "toggle_rule_route" => op_toggle_rule(inp),
        "monitor_body_defaults" => op_defaults(inp),
        "monitor_constants" => op_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":code,"message":msg}}));
    std::process::exit(1);
}

fn main() {
    let mut text = String::new();
    if std::io::stdin().read_to_string(&mut text).is_err() { fail("bad_json", "read failed"); }
    if text.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if get(&req, "schema_version") != &json!(1) { fail("bad_schema_version", "schema_version must be 1"); }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() { fail("bad_input", "input must be object"); }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"schema_version":1,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_presets_default() {
        let r = dispatch("clean_presets", &json!({"raw":[]})).unwrap();
        assert_eq!(r["presets"].as_array().unwrap().len(), 4);
    }
    #[test]
    fn t_presets_filter() {
        let r = dispatch("clean_presets", &json!({"raw":[
            {"name":" x ","threshold_gb":1.5,"action":"bogus"},
            {"threshold_gb":0},{"threshold_gb":"nan"}]})).unwrap();
        assert_eq!(r["presets"][0]["name"], json!("x"));
        assert_eq!(r["presets"][0]["action"], json!("notify"));
    }
    #[test]
    fn t_update_guard_validate_order() {
        let r = dispatch("update_guard_route",
            &json!({"body":{"action":"bogus","threshold_gb":0}})).unwrap();
        assert_eq!(r["body"]["error"], json!("action 只能是 notify / block / limit"));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("monitor_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 7);
    }
}
