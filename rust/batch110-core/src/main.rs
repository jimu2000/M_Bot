//! Batch110 pure-logic core: tgbot small modules (VERSION 3.56, zh).
//! cpu_model/guard_key/ipv6_toggle/menu_tracker/ssh_keygen/backup_watch.
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time and subprocess/SSH results are inputs, credentials presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const CPU_COMMAND: &str = "grep -m1 'model name' /proc/cpuinfo || lscpu";
const CPU_TIMEOUT: i64 = 20;
const CPU_CACHE_TTL: f64 = 5.0;
const GUARD_REL: &str = ".ssh/mbot_guard";
const IPV6_WAIT: f64 = 10.0;
const IPV6_POLL: f64 = 1.0;
const PROC_ALL: &str = "/proc/sys/net/ipv6/conf/all/disable_ipv6";
const PROC_DEFAULT: &str = "/proc/sys/net/ipv6/conf/default/disable_ipv6";
const FAKE_PUB: &str =
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISyntheticKeyMaterialOnly mbot";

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
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    format!("{}", f as i64)
                } else {
                    format!("{}", f)
                }
            } else {
                n.to_string()
            }
        }
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn has(v: &Value, k: &str) -> bool {
    v.get(k).is_some()
}
fn pick<'a>(v: &'a Value, keys: &[&str]) -> &'a Value {
    for k in keys {
        if let Some(x) = v.get(k) {
            return x;
        }
    }
    &Value::Null
}
fn list(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => n.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_json(v: Option<f64>) -> Value {
    match v {
        None => Value::Null,
        Some(f) if f.fract() == 0.0 && f.abs() < 9e15 => json!(f as i64),
        Some(f) => json!(f),
    }
}
fn estage(inp: &Value) -> String {
    ss(get(inp, "error_stage"))
}
fn err_text(inp: &Value, default: &str) -> String {
    let e = ss(get(inp, "error"));
    if e.is_empty() { default.into() } else { e }
}
fn result_of(inp: &Value) -> Map<String, Value> {
    let r = get(inp, "result");
    if r.is_object() {
        return dict(r);
    }
    if r.is_string() {
        let mut m = Map::new();
        m.insert("code".into(), json!(0));
        m.insert("stdout".into(), r.clone());
        m.insert("stderr".into(), json!(""));
        return m;
    }
    let out = pick(inp, &["output", "stdout"]);
    if !out.is_null() || has(inp, "code") || has(inp, "stderr") {
        let mut m = Map::new();
        m.insert(
            "code".into(),
            if has(inp, "code") { get(inp, "code").clone() } else { json!(0) },
        );
        m.insert("stdout".into(), json!(ss(out)));
        m.insert("stderr".into(), json!(ss(get(inp, "stderr"))));
        return m;
    }
    Map::new()
}
fn code_of(r: &Map<String, Value>) -> i64 {
    let v = r.get("code").or_else(|| r.get("exit_status"));
    match v {
        Some(x) => num(x).map(|n| n as i64).unwrap_or(0),
        None => 0,
    }
}
fn stdout_of(r: &Map<String, Value>) -> String {
    match r.get("stdout").or_else(|| r.get("output")) {
        Some(v) => ss(v),
        None => String::new(),
    }
}
fn stderr_of(r: &Map<String, Value>) -> String {
    r.get("stderr").map(|v| ss(v)).unwrap_or_default()
}
fn first_line(text: &str) -> String {
    for line in text.lines() {
        if !line.trim().is_empty() {
            return line.trim().to_string();
        }
    }
    String::new()
}
fn trunc(text: &str, n: usize) -> String {
    text.chars().take(n).collect()
}
fn tail_chars(text: &str, n: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= n {
        text.to_string()
    } else {
        chars[chars.len() - n..].iter().collect()
    }
}

// ---------------- cpu_model ----------------

fn parse_model_text(text: &str) -> Option<String> {
    if text.trim().is_empty() {
        return None;
    }
    let mut value = String::new();
    for line in text.lines() {
        if line.trim().is_empty() {
            continue;
        }
        value = match line.split_once(':') {
            Some((_, rest)) => rest.to_string(),
            None => line.to_string(),
        };
        break;
    }
    let value = value.replace("(R)", " ").replace("(r)", " ");
    let value = value.split_whitespace().collect::<Vec<_>>().join(" ");
    if value.is_empty() {
        return None;
    }
    if value.contains("Neoverse-N1") {
        return Some("Ampere Altra".into());
    }
    let words: Vec<&str> = value.split(' ').collect();
    for i in 0..words.len() {
        if words[i] == "AMD" && i + 1 < words.len() && words[i + 1] == "EPYC" {
            return Some(words[i..usize::min(i + 3, words.len())].join(" "));
        }
    }
    for i in 0..words.len() {
        if words[i] == "Ampere" {
            return Some(words[i..usize::min(i + 2, words.len())].join(" "));
        }
    }
    for i in 0..words.len() {
        if words[i] == "Intel" {
            return Some(words[i..usize::min(i + 4, words.len())].join(" "));
        }
    }
    Some(trunc(&value, 40))
}

fn parse_cpu_model(inp: &Value) -> Value {
    let text = ss(pick(inp, &["text", "output", "stdout"]));
    let model = parse_model_text(&text);
    json!({"ok": true, "model": model, "value": model,
        "command": CPU_COMMAND, "timeout": CPU_TIMEOUT})
}

fn cache_of(inp: &Value) -> Value {
    let mut c = get(inp, "cache");
    if !c.is_object() {
        c = get(inp, "state");
    }
    let c = dict(c);
    let at = match c.get("at") {
        Some(v) => match num(v) {
            Some(n) => num_json(Some(n)),
            None => json!(0),
        },
        None => json!(0),
    };
    let data = match c.get("data") {
        Some(v) if v.is_object() => v.clone(),
        _ => json!({}),
    };
    let path = match c.get("path") {
        Some(Value::String(s)) => json!(s),
        _ => Value::Null,
    };
    json!({"at": at, "data": data, "path": path})
}

fn cpu_cache_invalidate(_inp: &Value) -> Value {
    let cache = json!({"at": 0, "data": {}, "path": null});
    json!({"ok": true, "cache": cache, "state": cache, "calls": []})
}

fn cpu_cache_load(inp: &Value) -> Value {
    let cache = cache_of(inp);
    let now = num(get(inp, "now")).unwrap_or(0.0);
    let mut path = ss(pick(inp, &["path", "cache_path"]));
    if path.is_empty() {
        path = "cpu_models.json".into();
    }
    let at = num(get(&cache, "at")).unwrap_or(0.0);
    if ss(get(&cache, "path")) == path
        && get(&cache, "path").is_string()
        && at != 0.0
        && now - at < CPU_CACHE_TTL
    {
        return json!({"ok": true, "data": get(&cache, "data").clone(),
            "cache": cache, "source": "memory", "calls": []});
    }
    let stage = estage(inp);
    let data = if stage == "read" || stage == "other"
        || truthy(get(inp, "read_error"))
    {
        json!({})
    } else if get(inp, "data").is_object() {
        get(inp, "data").clone()
    } else {
        json!({})
    };
    let new_cache = json!({"at": num_json(Some(now)), "data": data,
        "path": path});
    json!({"ok": true, "data": data, "cache": new_cache,
        "source": "file",
        "calls": [{"call": "read_cache", "path": path}]})
}

fn entry_of(data: &Map<String, Value>, ident: &Value) -> Option<Value> {
    let key = ss(ident);
    if key.is_empty() {
        return None;
    }
    match data.get(&key) {
        Some(v) if v.is_object() => Some(v.clone()),
        Some(Value::String(s)) if !s.is_empty() => {
            Some(json!({"model": s}))
        }
        _ => None,
    }
}

fn data_of(inp: &Value) -> Map<String, Value> {
    if get(inp, "data").is_object() {
        return dict(get(inp, "data"));
    }
    let c = get(inp, "cache");
    if c.is_object() && get(c, "data").is_object() {
        return dict(get(c, "data"));
    }
    Map::new()
}

fn cpu_cached_entry(inp: &Value) -> Value {
    let data = data_of(inp);
    let entry = entry_of(&data, pick(inp, &["id", "instance_id"]));
    let model = entry
        .as_ref()
        .map(|e| ss(get(e, "model")))
        .unwrap_or_default();
    json!({"ok": true, "entry": entry,
        "model": if model.is_empty() { Value::Null } else { json!(model) },
        "cached": entry.is_some(), "data": Value::Object(data)})
}

fn checked_at(inp: &Value) -> Value {
    let v = pick(inp, &["now_iso", "checked_at", "now"]);
    match v {
        Value::String(_) | Value::Number(_) => v.clone(),
        _ => Value::Null,
    }
}

fn cpu_save_model(inp: &Value) -> Value {
    let mut data = data_of(inp);
    let ident = ss(pick(inp, &["id", "instance_id"]));
    let model = ss(get(inp, "model")).trim().to_string();
    if ident.is_empty() || model.is_empty() {
        return json!({"ok": true, "saved": false,
            "data": Value::Object(data), "entry": null, "calls": []});
    }
    let mut entry = match entry_of(&data, &json!(ident)) {
        Some(e) => dict(&e),
        None => Map::new(),
    };
    entry.insert("model".into(), json!(model));
    entry.remove("error");
    let ca = checked_at(inp);
    if !ca.is_null() {
        entry.insert("checked_at".into(), ca);
    }
    data.insert(ident, Value::Object(entry.clone()));
    json!({"ok": true, "saved": true, "data": Value::Object(data),
        "entry": Value::Object(entry),
        "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]})
}

fn cpu_delete_entry(inp: &Value) -> Value {
    let mut data = data_of(inp);
    let ident = ss(pick(inp, &["id", "instance_id"]));
    let stage = estage(inp);
    if stage == "read" || stage == "write" || stage == "other"
        || ident.is_empty() || !data.contains_key(&ident)
    {
        return json!({"ok": true, "deleted": false,
            "data": Value::Object(data), "calls": []});
    }
    data.remove(&ident);
    json!({"ok": true, "deleted": true, "data": Value::Object(data),
        "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]})
}

fn cpu_prune_stale(inp: &Value) -> Value {
    let mut data = data_of(inp);
    let keep: Vec<String> = list(get(inp, "keep")).iter().map(|k| ss(k)).collect();
    let stale: Vec<String> = data
        .keys()
        .filter(|k| !keep.contains(k))
        .cloned()
        .collect();
    if stale.is_empty() {
        return json!({"ok": true, "pruned": 0, "stale": [],
            "data": Value::Object(data), "calls": []});
    }
    for k in &stale {
        data.remove(k);
    }
    json!({"ok": true, "pruned": stale.len(), "stale": stale,
        "data": Value::Object(data),
        "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]})
}

fn host_for_ip(inp: &Value) -> Value {
    let ip = ss(pick(inp, &["ip", "host"])).trim().to_string();
    let key_present = truthy(pick(inp, &["key_present", "key_exists"]))
        || !ss(get(inp, "key_path")).trim().is_empty();
    if ip.is_empty() || !key_present {
        return json!({"ok": true, "host": null, "value": null});
    }
    let recorded = get(inp, "recorded");
    let rec_port = if recorded.is_object() {
        num(get(recorded, "port"))
    } else if recorded.is_number() || recorded.is_string() {
        num(recorded)
    } else {
        None
    };
    let port = rec_port
        .filter(|p| *p != 0.0)
        .or_else(|| num(get(inp, "port")).filter(|p| *p != 0.0))
        .unwrap_or(22.0);
    let username = ss(pick(inp, &["user", "username"]));
    let host = json!({"host": ip, "ip": ip, "port": port as i64,
        "id": pick(inp, &["id", "instance_id"]).clone(),
        "recorded": rec_port.is_some(),
        "username": if username.is_empty() { "root".into() } else { username },
        "key_present": true, "auto_trust": true});
    json!({"ok": true, "host": host, "value": host})
}

fn labels(lang: &str) -> Value {
    if lang == "en" {
        json!({"detecting": "Detecting…", "unknown": "Unknown",
            "error": "Detection failed",
            "not_configured": "SSH key not configured",
            "no_output": "No output", "model": "CPU model"})
    } else {
        json!({"detecting": "检测中…", "unknown": "未知",
            "error": "检测失败", "not_configured": "未配置 SSH 密钥",
            "no_output": "无输出", "model": "CPU 型号"})
    }
}
fn lang_of(inp: &Value) -> &'static str {
    if ss(get(inp, "lang")) == "en" { "en" } else { "zh" }
}

fn cpu_labels(inp: &Value) -> Value {
    let lang = lang_of(inp);
    json!({"ok": true, "lang": lang, "labels": labels(lang),
        "all": {"zh": labels("zh"), "en": labels("en")}})
}

fn fetch_cpu_model(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let t = num(get(inp, "timeout"));
    let timeout = match t {
        Some(n) if n > 0.0 => n as i64,
        _ => CPU_TIMEOUT,
    };
    if !truthy(get(inp, "host")) {
        return json!({"ok": true, "model": null,
            "error": get(&labels(lang), "not_configured").clone(),
            "command": CPU_COMMAND, "timeout": timeout, "calls": []});
    }
    let stage = estage(inp);
    let call = json!({"call": "run_remote", "command": CPU_COMMAND,
        "timeout": timeout});
    if stage == "run" || stage == "timeout" || stage == "other" {
        let mut detail = trunc(ss(get(inp, "error")).trim(), 300);
        if detail.is_empty() {
            detail = stage;
        }
        return json!({"ok": true, "model": null, "error": detail,
            "command": CPU_COMMAND, "timeout": timeout, "calls": [call]});
    }
    let r = result_of(inp);
    if code_of(&r) != 0 {
        let mut detail = trunc(&first_line(&{
            let e = stderr_of(&r);
            if e.is_empty() { stdout_of(&r) } else { e }
        }), 120);
        if detail.is_empty() {
            detail = ss(get(&labels(lang), "error"));
        }
        return json!({"ok": true, "model": null, "error": detail,
            "command": CPU_COMMAND, "timeout": timeout, "calls": [call]});
    }
    match parse_model_text(&stdout_of(&r)) {
        None => json!({"ok": true, "model": null,
            "error": get(&labels(lang), "no_output").clone(),
            "command": CPU_COMMAND, "timeout": timeout, "calls": [call]}),
        Some(model) => json!({"ok": true, "model": model, "error": null,
            "command": CPU_COMMAND, "timeout": timeout, "calls": [call]}),
    }
}

fn cpu_cached_error(inp: &Value) -> Value {
    let data = data_of(inp);
    let entry = entry_of(&data, pick(inp, &["id", "instance_id"]));
    let error = entry
        .as_ref()
        .map(|e| ss(get(e, "error")))
        .unwrap_or_default();
    json!({"ok": true,
        "error": if error.is_empty() { Value::Null } else { json!(error) },
        "entry": entry, "cached": !error.is_empty()})
}

fn cpu_save_error(inp: &Value) -> Value {
    let mut data = data_of(inp);
    let ident = ss(pick(inp, &["id", "instance_id"]));
    let error = ss(get(inp, "error")).trim().to_string();
    if ident.is_empty() || error.is_empty() {
        return json!({"ok": true, "saved": false,
            "data": Value::Object(data), "entry": null, "calls": []});
    }
    let mut entry = match entry_of(&data, &json!(ident)) {
        Some(e) => dict(&e),
        None => Map::new(),
    };
    let existing_model = entry
        .get("model")
        .map(|v| ss(v).trim().to_string())
        .unwrap_or_default();
    if !existing_model.is_empty() {
        return json!({"ok": true, "saved": false,
            "data": Value::Object(data),
            "entry": Value::Object(entry), "calls": []});
    }
    entry.insert("error".into(), json!(trunc(&error, 300)));
    let ca = checked_at(inp);
    if !ca.is_null() {
        entry.insert("checked_at".into(), ca);
    }
    data.insert(ident, Value::Object(entry.clone()));
    json!({"ok": true, "saved": true, "data": Value::Object(data),
        "entry": Value::Object(entry),
        "calls": [{"call": "atomic_write"}, {"call": "invalidate"}]})
}

fn with_data(inp: &Value, data: &Map<String, Value>) -> Value {
    let mut m = dict(inp);
    m.insert("data".into(), Value::Object(data.clone()));
    Value::Object(m)
}

fn get_cpu_model(inp: &Value) -> Value {
    let data = data_of(inp);
    let entry = entry_of(&data, pick(inp, &["id", "instance_id"]));
    let cached_model = entry
        .as_ref()
        .map(|e| ss(get(e, "model")).trim().to_string())
        .unwrap_or_default();
    let cached_error = entry
        .as_ref()
        .map(|e| ss(get(e, "error")).trim().to_string())
        .unwrap_or_default();
    if !truthy(get(inp, "force"))
        && (!cached_model.is_empty() || !cached_error.is_empty())
    {
        return json!({"ok": true,
            "model": if cached_model.is_empty() { Value::Null } else { json!(cached_model) },
            "error": if cached_error.is_empty() { Value::Null } else { json!(cached_error) },
            "source": "cached", "data": Value::Object(data), "calls": []});
    }
    let fetched = fetch_cpu_model(inp);
    let mut calls = list(get(&fetched, "calls"));
    if truthy(get(&fetched, "model")) {
        let mut sub = dict(&with_data(inp, &data));
        sub.insert("model".into(), get(&fetched, "model").clone());
        let saved = cpu_save_model(&Value::Object(sub));
        calls.extend(list(get(&saved, "calls")));
        return json!({"ok": true, "model": get(&fetched, "model").clone(),
            "error": null, "source": "fetch",
            "data": get(&saved, "data").clone(), "calls": calls});
    }
    let mut sub = dict(&with_data(inp, &data));
    sub.insert(
        "error".into(),
        json!(ss(get(&fetched, "error"))),
    );
    let saved = cpu_save_error(&Value::Object(sub));
    calls.extend(list(get(&saved, "calls")));
    if !cached_model.is_empty() {
        return json!({"ok": true, "model": cached_model,
            "error": get(&fetched, "error").clone(), "source": "cached",
            "data": get(&saved, "data").clone(), "calls": calls});
    }
    json!({"ok": true, "model": null,
        "error": get(&fetched, "error").clone(), "source": "fetch",
        "data": get(&saved, "data").clone(), "calls": calls})
}

// ---------------- guard_key ----------------

fn join_path(base: &str, rel: &str) -> String {
    let base = base.trim().trim_end_matches('/');
    if base.is_empty() {
        rel.to_string()
    } else {
        format!("{}/{}", base, rel)
    }
}

fn guard_default_path(inp: &Value) -> Value {
    let data_dir = ss(pick(inp, &["data_dir", "base_dir"]));
    let path = if data_dir.trim().is_empty() {
        GUARD_REL.to_string()
    } else {
        join_path(&data_dir, GUARD_REL)
    };
    json!({"ok": true, "path": path, "value": path, "relative": GUARD_REL})
}

fn guard_configured(inp: &Value) -> Value {
    let path = ss(get(inp, "path")).trim().to_string();
    let is_file = truthy(pick(inp, &["is_file", "exists", "configured"]));
    let configured = if has(inp, "path") {
        !path.is_empty() && is_file
    } else {
        is_file
    };
    json!({"ok": true, "configured": configured, "value": configured,
        "path": if path.is_empty() { Value::Null } else { json!(path) }})
}

fn guard_label(inp: &Value) -> Value {
    let lang = lang_of(inp);
    let cfg = if has(inp, "is_file") || has(inp, "exists") {
        guard_configured(inp)["configured"].as_bool().unwrap_or(false)
    } else {
        truthy(get(inp, "configured"))
    };
    let label = match (lang, cfg) {
        ("en", true) => "Guard key: configured",
        ("en", false) => "Guard key: not configured",
        (_, true) => "Guard 密钥：已配置",
        (_, false) => "Guard 密钥：未配置",
    };
    json!({"ok": true, "label": label, "text": label,
        "configured": cfg, "lang": lang})
}

fn parent_of(path: &str) -> String {
    let p = path.trim_end_matches('/');
    match p.rfind('/') {
        Some(i) => p[..i].to_string(),
        None => ".".into(),
    }
}

fn tighten_calls(path: &str, pub_exists: bool) -> Vec<Value> {
    let mut calls = vec![
        json!({"call": "chmod", "path": parent_of(path), "mode": "0700"}),
        json!({"call": "chmod", "path": path, "mode": "0600"}),
    ];
    if pub_exists {
        calls.push(json!({"call": "chmod",
            "path": format!("{}.pub", path), "mode": "0644"}));
    }
    calls
}

fn guard_tighten(inp: &Value) -> Value {
    let mut path = ss(get(inp, "path")).trim().to_string();
    if path.is_empty() {
        path = GUARD_REL.into();
    }
    let pub_exists = truthy(pick(inp, &["pub_exists", "public_exists"]));
    json!({"ok": true, "path": path,
        "calls": tighten_calls(&path, pub_exists),
        "modes": {"parent": "0700", "private": "0600", "public": "0644"}})
}

fn expand_home(path: &str, home: &Value) -> String {
    let p = path.trim().to_string();
    let h = ss(home).trim().trim_end_matches('/').to_string();
    if !h.is_empty() && (p == "~" || p.starts_with("~/")) {
        format!("{}{}", h, &p[1..])
    } else {
        p
    }
}

fn guard_ensure(inp: &Value) -> Value {
    let home = pick(inp, &["home", "data_dir"]).clone();
    let mut raw_path = ss(get(inp, "path")).trim().to_string();
    if raw_path.is_empty() {
        let dd = ss(get(inp, "data_dir"));
        raw_path = if dd.trim().is_empty() {
            GUARD_REL.into()
        } else {
            join_path(&dd, GUARD_REL)
        };
    }
    let target = expand_home(&raw_path, &home);
    let mut env = dict(get(inp, "env"));
    let stage = estage(inp);
    let stage_results = dict(get(inp, "stage_results"));
    let finish = |configured: bool,
                  created: bool,
                  calls: Vec<Value>,
                  error: Value,
                  env: &Map<String, Value>| {
        json!({"ok": true, "configured": configured, "created": created,
            "value": [configured, created], "path": target,
            "env": Value::Object(env.clone()), "error": error,
            "calls": calls})
    };
    let exists = truthy(pick(inp, &["exists", "configured", "is_file"]));
    if exists {
        let mut calls = Vec::new();
        if stage == "write" || stage == "other" {
            calls.push(json!({"call": "warning", "stage": "tighten"}));
        } else {
            calls.extend(tighten_calls(
                &target,
                truthy(get(inp, "pub_exists")),
            ));
        }
        env.entry("MBOT_GUARD_KEY".to_string())
            .or_insert_with(|| json!(target));
        calls.push(json!({"call": "set_config_env",
            "key": "MBOT_GUARD_KEY", "value": target, "setdefault": true}));
        return finish(true, false, calls, Value::Null, &env);
    }
    let keygen = pick(inp, &["keygen", "keygen_present", "which"]);
    if !truthy(keygen) {
        return finish(false, false, vec![], json!("ssh-keygen not found"), &env);
    }
    let parent = parent_of(&target);
    let mut tmp = ss(get(inp, "tmp_path")).trim().to_string();
    if tmp.is_empty() {
        tmp = format!("{}/.mbot_guard.tmp", parent);
    }
    let mut calls = vec![
        json!({"call": "makedirs", "path": parent, "mode": "0700"}),
        json!({"call": "mkstemp", "path": tmp}),
        json!({"call": "close", "path": tmp}),
        json!({"call": "unlink", "path": tmp}),
        json!({"call": "keygen",
            "argv": ["ssh-keygen", "-t", "ed25519", "-N", "",
                     "-C", "mbot-guard", "-f", tmp],
            "timeout": 30, "env": true}),
    ];
    let kg = match stage_results.get("keygen") {
        Some(v) => dict(v),
        None => Map::new(),
    };
    let kg_code = if kg.is_empty() { 0 } else { code_of(&kg) };
    let unlink_tmp = |calls: &mut Vec<Value>, tmp: &str| {
        calls.push(json!({"call": "unlink", "path": tmp,
            "missing_ok": true}));
        calls.push(json!({"call": "unlink",
            "path": format!("{}.pub", tmp), "missing_ok": true}));
    };
    if stage == "keygen" || stage == "timeout" || stage == "other"
        || kg_code != 0
    {
        let stderr = ss(kg.get("stderr").unwrap_or(&Value::Null));
        let detail = if !stderr.is_empty() {
            tail_chars(&stderr, 200)
        } else {
            tail_chars(&err_text(inp, &stage), 200)
        };
        unlink_tmp(&mut calls, &tmp);
        let error = if detail.is_empty() {
            "keygen failed".to_string()
        } else {
            detail
        };
        return finish(false, false, calls, json!(error), &env);
    }
    let mut link_error = ss(get(inp, "link_error"));
    if link_error.is_empty() {
        if let Some(link) = stage_results.get("link") {
            link_error = ss(get(link, "error"));
        }
    }
    if link_error == "exists" || stage == "exists" {
        calls.push(json!({"call": "link", "src": tmp, "dst": target,
            "error": "exists"}));
        calls.extend(tighten_calls(&target, truthy(get(inp, "pub_exists"))));
        unlink_tmp(&mut calls, &tmp);
        env.entry("MBOT_GUARD_KEY".to_string())
            .or_insert_with(|| json!(target));
        return finish(true, false, calls, Value::Null, &env);
    }
    if !link_error.is_empty() || stage == "write" || stage == "os" {
        unlink_tmp(&mut calls, &tmp);
        let error = if link_error.is_empty() { stage } else { link_error };
        return finish(false, false, calls, json!(error), &env);
    }
    calls.push(json!({"call": "link", "src": tmp, "dst": target}));
    calls.push(json!({"call": "link", "src": format!("{}.pub", tmp),
        "dst": format!("{}.pub", target)}));
    unlink_tmp(&mut calls, &tmp);
    calls.extend(tighten_calls(&target, true));
    env.entry("MBOT_GUARD_KEY".to_string())
        .or_insert_with(|| json!(target));
    calls.push(json!({"call": "set_config_env", "key": "MBOT_GUARD_KEY",
        "value": target, "setdefault": true}));
    calls.push(json!({"call": "info", "message": "guard key created"}));
    finish(true, true, calls, Value::Null, &env)
}

// ---------------- ipv6_toggle ----------------

fn ipv6_constants(_inp: &Value) -> Value {
    json!({"ok": true,
        "sysctl_candidates": ["/sbin/sysctl", "sysctl"],
        "ip_candidates": ["/sbin/ip", "/usr/sbin/ip", "ip"],
        "detect_command": "command -v sysctl",
        "proc_all": PROC_ALL, "proc_default": PROC_DEFAULT,
        "disable_template": "{sysctl} -w net.ipv6.conf.all.disable_ipv6=1",
        "enable_template": "{sysctl} -w net.ipv6.conf.all.disable_ipv6=0",
        "ifaces_template": "ls /proc/sys/net/ipv6/conf",
        "read_template": "{sysctl} -n net.ipv6.conf.all.disable_ipv6",
        "wait": 10, "poll": 1,
        "forbidden_fragments": [";", "&&", "||", "|", "`", "$(", "\n", "\r"]})
}

fn detect_sysctl(inp: &Value) -> Value {
    let r = result_of(inp);
    let stage = estage(inp);
    if stage == "run" || stage == "timeout" || stage == "other"
        || code_of(&r) != 0
    {
        return json!({"ok": true, "sysctl": null, "value": null});
    }
    let found = stdout_of(&r).trim().to_string();
    let value = if found == "/sbin/sysctl" || found == "sysctl" {
        json!(found)
    } else {
        Value::Null
    };
    json!({"ok": true, "sysctl": value, "value": value})
}

fn ipv6_value(inp: &Value) -> i64 {
    let v = pick(inp, &["value", "disabled"]);
    if v.as_bool() == Some(true) {
        return 1;
    }
    if num(v) == Some(1.0) { 1 } else { 0 }
}

fn sysctl_of(inp: &Value) -> String {
    let s = ss(get(inp, "sysctl")).trim().to_string();
    if s.is_empty() { "sysctl".into() } else { s }
}

fn ipv6_set_command(inp: &Value) -> Value {
    let sysctl = sysctl_of(inp);
    let v = ipv6_value(inp);
    let command = format!(
        "{} -w net.ipv6.conf.all.disable_ipv6={} net.ipv6.conf.default.disable_ipv6={}",
        sysctl, v, v
    );
    let proc = format!("echo {} > {} && echo {} > {}", v, PROC_ALL, v, PROC_DEFAULT);
    json!({"ok": true, "command": command, "value": command,
        "proc_command": proc, "sysctl": sysctl, "disabled_value": v})
}

fn ipv6_read_command(inp: &Value) -> Value {
    let sysctl = sysctl_of(inp);
    let command = format!("{} -n net.ipv6.conf.all.disable_ipv6", sysctl);
    json!({"ok": true, "command": command, "value": command,
        "proc_command": format!("cat {}", PROC_ALL), "sysctl": sysctl})
}

fn parse_disabled_text(text: &str) -> Value {
    match text.trim() {
        "1" => json!(true),
        "0" => json!(false),
        _ => Value::Null,
    }
}

fn parse_ipv6_disabled(inp: &Value) -> Value {
    let text = ss(pick(inp, &["output", "stdout", "text"]));
    let value = parse_disabled_text(&text);
    json!({"ok": true, "disabled": value, "value": value})
}

fn parse_global_text(text: &str) -> Option<String> {
    for part in text.split("inet6") {
        let part = part.trim_start();
        if part.is_empty() {
            continue;
        }
        let mut tokens = part.split_whitespace();
        let addr_token = match tokens.next() {
            Some(t) => t,
            None => continue,
        };
        let addr = addr_token.split('/').next().unwrap_or("");
        let rest: Vec<&str> = tokens.collect();
        let scope_global = rest.windows(2).any(|w| w[0] == "scope" && w[1] == "global");
        if scope_global
            && !addr.is_empty()
            && addr.chars().all(|c| c.is_ascii_hexdigit() || c == ':')
        {
            return Some(addr.to_string());
        }
    }
    None
}

fn parse_global_ipv6(inp: &Value) -> Value {
    let text = ss(pick(inp, &["output", "stdout", "text"]));
    let addr = parse_global_text(&text);
    json!({"ok": true, "address": addr, "value": addr})
}

fn probe_ipv6_disabled(inp: &Value) -> Value {
    let r = result_of(inp);
    let stage = estage(inp);
    let command = ss(get(&ipv6_read_command(inp), "command"));
    if stage == "run" || stage == "timeout" || stage == "other"
        || code_of(&r) != 0
    {
        return json!({"ok": true, "disabled": null, "value": null,
            "command": command});
    }
    let value = parse_disabled_text(&stdout_of(&r));
    json!({"ok": true, "disabled": value, "value": value,
        "command": command})
}

fn disable_ipv6(inp: &Value) -> Value {
    let mut sub = dict(inp);
    sub.insert("value".into(), json!(1));
    let command = ss(get(&ipv6_set_command(&Value::Object(sub)), "command"));
    let r = result_of(inp);
    let mut calls = vec![json!({"call": "run", "command": command})];
    let stage = estage(inp);
    if stage == "run" || stage == "timeout" || stage == "other"
        || code_of(&r) != 0
    {
        let stderr = stderr_of(&r);
        let stdout = stdout_of(&r);
        let mut detail =
            first_line(if stderr.is_empty() { &stdout } else { &stderr });
        if detail.is_empty() {
            detail = err_text(inp, "disable failed");
        }
        return json!({"ok": true, "disabled": false, "value": false,
            "error": detail, "command": command, "calls": calls});
    }
    let probe_raw = get(inp, "probe");
    let probe: Value = if probe_raw.is_object() {
        let mut m = Map::new();
        m.insert("result".into(), probe_raw.clone());
        get(&probe_ipv6_disabled(&Value::Object(m)), "disabled").clone()
    } else if probe_raw.is_null() && has(inp, "probe_result") {
        let mut m = Map::new();
        m.insert("result".into(), get(inp, "probe_result").clone());
        get(&probe_ipv6_disabled(&Value::Object(m)), "disabled").clone()
    } else {
        probe_raw.clone()
    };
    calls.push(json!({"call": "probe",
        "command": ss(get(&ipv6_read_command(inp), "command"))}));
    if probe.as_bool() != Some(true) {
        return json!({"ok": true, "disabled": false, "value": false,
            "error": "IPv6 禁用校验失败", "command": command,
            "calls": calls});
    }
    json!({"ok": true, "disabled": true, "value": true, "error": null,
        "command": command, "calls": calls})
}

fn enable_ipv6(inp: &Value) -> Value {
    let mut sub = dict(inp);
    sub.insert("value".into(), json!(0));
    let command = ss(get(&ipv6_set_command(&Value::Object(sub)), "command"));
    let r = result_of(inp);
    let mut calls = vec![json!({"call": "run", "command": command})];
    let stage = estage(inp);
    if stage == "run" || stage == "timeout" || stage == "other"
        || code_of(&r) != 0
    {
        let stderr = stderr_of(&r);
        let stdout = stdout_of(&r);
        let mut detail =
            first_line(if stderr.is_empty() { &stdout } else { &stderr });
        if detail.is_empty() {
            detail = err_text(inp, "enable failed");
        }
        return json!({"ok": true, "enabled": false, "value": false,
            "address": null, "error": detail, "command": command,
            "calls": calls});
    }
    let sysctl = sysctl_of(inp);
    for iface in list(get(inp, "ifaces")) {
        let name = ss(&iface);
        if !name.is_empty() {
            calls.push(json!({"call": "run", "command": format!(
                "{} -w net.ipv6.conf.{}.disable_ipv6=0", sysctl, name)}));
        }
    }
    let wait = match num(get(inp, "wait")) {
        Some(n) => n.max(0.0),
        None => IPV6_WAIT,
    };
    let poll = match num(get(inp, "poll")) {
        Some(n) if n > 0.0 => n,
        _ => IPV6_POLL,
    };
    let max_attempts = (wait / poll).floor() as usize + 1;
    let polls = list(pick(inp, &["poll_results", "results", "polls"]));
    let mut attempts = 0usize;
    for item in polls.iter().take(max_attempts) {
        attempts += 1;
        let text = if item.is_object() {
            let m = dict(item);
            if code_of(&m) == 0 { stdout_of(&m) } else { String::new() }
        } else {
            ss(item)
        };
        let addr = parse_global_text(&text);
        calls.push(json!({"call": "poll_global", "attempt": attempts}));
        if let Some(addr) = addr {
            return json!({"ok": true, "enabled": true, "value": true,
                "address": addr, "error": null, "command": command,
                "attempts": attempts,
                "elapsed": num_json(Some((attempts - 1) as f64 * poll)),
                "calls": calls});
        }
        if attempts < max_attempts {
            calls.push(json!({"call": "sleep",
                "seconds": num_json(Some(poll))}));
        }
    }
    json!({"ok": true, "enabled": false, "value": false, "address": null,
        "error": "IPv6 地址未恢复", "command": command,
        "attempts": attempts, "elapsed": num_json(Some(wait)),
        "calls": calls})
}

// ---------------- menu_tracker ----------------

fn norm_markup(markup: &Value) -> Value {
    if markup.is_null() {
        return Value::Null;
    }
    let rows: Option<Vec<Value>> = if markup.is_object() {
        let inner = get(markup, "inline_keyboard");
        if !inner.is_null() {
            inner.as_array().cloned()
        } else if get(markup, "to_dict").is_object() {
            get(get(markup, "to_dict"), "inline_keyboard")
                .as_array()
                .cloned()
        } else {
            None
        }
    } else if markup.is_array() {
        markup.as_array().cloned()
    } else {
        None
    };
    let rows = match rows {
        Some(r) if !r.is_empty() => r,
        _ => return Value::Null,
    };
    let out: Vec<Value> = rows
        .iter()
        .map(|row| {
            let cells: Vec<Value> = if row.is_array() {
                list(row)
            } else {
                vec![row.clone()]
            };
            let norm_row: Vec<Value> = cells
                .iter()
                .map(|cell| {
                    let c = dict(cell);
                    json!({"text": ss(c.get("text").unwrap_or(&Value::Null)),
                        "callback_data": ss(c.get("callback_data").unwrap_or(&Value::Null)),
                        "url": ss(c.get("url").unwrap_or(&Value::Null))})
                })
                .collect();
            Value::Array(norm_row)
        })
        .collect();
    Value::Array(out)
}

fn markup_equal(inp: &Value) -> Value {
    let old = norm_markup(pick(inp, &["old", "old_markup"]));
    let new = norm_markup(pick(inp, &["new", "new_markup", "markup"]));
    let equal = old == new;
    json!({"ok": true, "equal": equal, "value": equal,
        "old": old, "new": new})
}

fn safe_edit_message(inp: &Value) -> Value {
    let message = dict(get(inp, "message"));
    let text = ss(get(inp, "text"));
    let markup = pick(inp, &["markup", "reply_markup"]).clone();
    let mut parse = ss(pick(inp, &["parse", "parse_mode"]));
    if parse.is_empty() {
        parse = "HTML".into();
    }
    let chat_id = {
        let v = pick(inp, &["chat_id"]);
        if !v.is_null() {
            v.clone()
        } else if let Some(v) = message.get("chat_id") {
            v.clone()
        } else {
            let chat = message.get("chat").cloned().unwrap_or(Value::Null);
            get(&chat, "id").clone()
        }
    };
    let message_id = {
        let v = pick(inp, &["message_id"]);
        if !v.is_null() {
            v.clone()
        } else if let Some(v) = message.get("message_id") {
            v.clone()
        } else {
            message.get("id").cloned().unwrap_or(Value::Null)
        }
    };
    let old_markup = message
        .get("markup")
        .or_else(|| message.get("reply_markup"))
        .cloned()
        .unwrap_or(Value::Null);
    let msg_text = message
        .get("text")
        .map(|v| ss(v))
        .unwrap_or_default();
    let mut eq_inp = Map::new();
    eq_inp.insert("old".into(), old_markup);
    eq_inp.insert("new".into(), markup.clone());
    let equal = markup_equal(&Value::Object(eq_inp))["equal"]
        .as_bool()
        .unwrap_or(false);
    if msg_text == text && equal {
        return json!({"ok": true, "edited": false, "sent": false,
            "raised": false, "error": null, "calls": []});
    }
    let stage = estage(inp);
    let edit_call = json!({"call": "edit", "chat_id": chat_id,
        "message_id": message_id, "text": text, "markup": markup,
        "parse_mode": parse});
    if stage == "not_modified" {
        return json!({"ok": true, "edited": false, "sent": false,
            "raised": false, "error": null, "calls": [edit_call]});
    }
    if stage == "not_found" {
        if chat_id.is_null() {
            return json!({"ok": true, "edited": false, "sent": false,
                "raised": false, "error": null, "calls": [edit_call]});
        }
        let send_call = json!({"call": "send", "chat_id": chat_id,
            "text": text, "markup": markup, "parse_mode": parse});
        return json!({"ok": true, "edited": false, "sent": true,
            "raised": false, "error": null,
            "calls": [edit_call, send_call]});
    }
    if stage == "other" || stage == "run" {
        return json!({"ok": true, "edited": false, "sent": false,
            "raised": true, "error": err_text(inp, "操作失败"),
            "calls": [edit_call]});
    }
    json!({"ok": true, "edited": true, "sent": false, "raised": false,
        "error": null, "calls": [edit_call]})
}

fn delete_message_safe(inp: &Value) -> Value {
    let mut chat_id = pick(inp, &["chat_id", "chat"]).clone();
    if chat_id.is_object() {
        chat_id = get(&chat_id, "id").clone();
    }
    let message_id = pick(inp, &["id", "message_id"]).clone();
    if chat_id.is_null() || message_id.is_null() {
        return json!({"ok": true, "deleted": false, "calls": [], "logs": []});
    }
    let call = json!({"call": "delete", "chat_id": chat_id,
        "message_id": message_id});
    let stage = estage(inp);
    if stage == "not_found" || stage == "other" || stage == "run" {
        return json!({"ok": true, "deleted": false, "calls": [call],
            "logs": [{"level": "debug", "message": "delete failed"}]});
    }
    json!({"ok": true, "deleted": true, "calls": [call], "logs": []})
}

fn live_map(state: &Map<String, Value>) -> Map<String, Value> {
    if let Some(live) = state.get("live") {
        if live.is_object() {
            return dict(live);
        }
    }
    let mut live = Map::new();
    if let Some(mid) = state.get("live_message_id") {
        if !mid.is_null() {
            let key = state
                .get("chat_id")
                .map(|v| ss(v))
                .unwrap_or_default();
            live.insert(key, mid.clone());
        }
    }
    live
}

fn state_with_live(
    state: &Map<String, Value>,
    live: Map<String, Value>,
) -> Value {
    let mut out = state.clone();
    out.insert("live".into(), Value::Object(live));
    Value::Object(out)
}

fn delete_live_message(inp: &Value) -> Value {
    let state = dict(get(inp, "state"));
    let chat_raw = pick(inp, &["chat_id", "chat"]).clone();
    let chat = ss(&chat_raw);
    let except_id = pick(inp, &["except_id", "except", "keep_id"]).clone();
    let mut live = live_map(&state);
    let old = if live.contains_key(&chat) {
        live.remove(&chat)
    } else {
        live.remove("")
    };
    let mut calls = Vec::new();
    let mut deleted = Value::Null;
    if let Some(old_id) = &old {
        if *old_id != except_id {
            calls.push(json!({"call": "delete", "chat_id": chat_raw,
                "message_id": old_id}));
            deleted = old_id.clone();
        }
    }
    json!({"ok": true, "state": state_with_live(&state, live),
        "deleted_id": deleted,
        "old_id": old.unwrap_or(Value::Null), "calls": calls})
}

fn forget_live_message(inp: &Value) -> Value {
    let state = dict(get(inp, "state"));
    let chat = ss(pick(inp, &["chat_id", "chat"]));
    let mut live = live_map(&state);
    let old = if live.contains_key(&chat) {
        live.remove(&chat)
    } else {
        live.remove("")
    };
    json!({"ok": true, "state": state_with_live(&state, live),
        "forgotten_id": old.unwrap_or(Value::Null), "calls": []})
}

fn menu_reply(inp: &Value) -> Value {
    let state = dict(get(inp, "state"));
    let query = dict(get(inp, "query"));
    let message = dict(get(inp, "message"));
    let mut chat_id = pick(inp, &["chat_id", "chat"]).clone();
    if chat_id.is_object() {
        chat_id = get(&chat_id, "id").clone();
    }
    if chat_id.is_null() {
        let chat = message.get("chat").cloned().unwrap_or(Value::Null);
        chat_id = get(&chat, "id").clone();
        if chat_id.is_null() {
            chat_id = message
                .get("chat_id")
                .cloned()
                .unwrap_or(Value::Null);
        }
    }
    let text = ss(get(inp, "text"));
    let markup = pick(inp, &["markup", "reply_markup"]).clone();
    let mut parse = ss(pick(inp, &["parse", "parse_mode"]));
    if parse.is_empty() {
        parse = "HTML".into();
    }
    let mut calls = Vec::new();
    let mut tapped = Value::Null;
    if !query.is_empty() {
        calls.push(json!({"call": "answer_query",
            "query_id": query.get("id").cloned().unwrap_or(Value::Null)}));
        let qmsg = query.get("message").cloned().unwrap_or(Value::Null);
        let qmsg = dict(&qmsg);
        tapped = qmsg
            .get("message_id")
            .or_else(|| qmsg.get("id"))
            .or_else(|| query.get("message_id"))
            .cloned()
            .unwrap_or(Value::Null);
    }
    let gone = truthy(pick(inp, &["message_gone", "gone"]));
    let mut sent_id = pick(inp, &["sent_id", "sent_message_id"]).clone();
    if !message.is_empty() && !gone {
        let mid = message
            .get("message_id")
            .or_else(|| message.get("id"))
            .cloned()
            .unwrap_or(Value::Null);
        calls.push(json!({"call": "reply", "message_id": mid,
            "chat_id": chat_id, "text": text, "markup": markup,
            "parse_mode": parse}));
    } else if !chat_id.is_null() {
        calls.push(json!({"call": "send", "chat_id": chat_id,
            "text": text, "markup": markup, "parse_mode": parse}));
    } else {
        sent_id = Value::Null;
    }
    if !chat_id.is_null() && !tapped.is_null() && tapped != sent_id {
        calls.push(json!({"call": "delete", "chat_id": chat_id,
            "message_id": tapped}));
    }
    let mut live = live_map(&state);
    let key = ss(&chat_id);
    if truthy(&markup) && !sent_id.is_null() && !chat_id.is_null() {
        live.insert(key, sent_id.clone());
    } else {
        live.remove(&key);
    }
    json!({"ok": true, "state": state_with_live(&state, live),
        "sent_id": sent_id, "tapped_id": tapped, "text": text,
        "markup": markup, "parse_mode": parse, "calls": calls})
}

// ---------------- ssh_keygen / backup_watch ----------------

fn ssh_keygen(inp: &Value) -> Value {
    let which = pick(inp, &["which", "keygen", "keygen_path"]);
    let present = truthy(which) || truthy(get(inp, "keygen_present"));
    if !present {
        return json!({"ok": true, "status": "unavailable",
            "available": false, "public_key": null,
            "private_present": false,
            "error": "ssh-keygen unavailable", "calls": []});
    }
    let stage = estage(inp);
    let mut calls = vec![
        json!({"call": "mkdtemp"}),
        json!({"call": "keygen",
            "argv": ["ssh-keygen", "-t", "ed25519", "-N", "",
                     "-f", "id_ed25519"],
            "check": true, "timeout": 30, "stdin": "devnull",
            "stdout": "pipe", "stderr": "pipe"}),
    ];
    if stage == "timeout" || stage == "called" || stage == "keygen"
        || stage == "other"
    {
        calls.push(json!({"call": "rmtree", "ignore_errors": true}));
        return json!({"ok": true, "status": "unavailable",
            "available": false, "public_key": null,
            "private_present": false,
            "error": err_text(inp, "ssh-keygen unavailable"),
            "calls": calls});
    }
    let mut public = ss(pick(inp, &["public_key", "public"]))
        .trim()
        .to_string();
    if public.is_empty() {
        public = FAKE_PUB.into();
    }
    let private_present = if has(inp, "private_present")
        || has(inp, "private_exists")
    {
        truthy(pick(inp, &["private_present", "private_exists"]))
    } else {
        true
    };
    calls.push(json!({"call": "read_public"}));
    calls.push(json!({"call": "rmtree", "ignore_errors": true}));
    json!({"ok": true, "status": "ok", "available": true,
        "public_key": public, "private_present": private_present,
        "error": null, "calls": calls})
}

fn validate_pasted_key(inp: &Value) -> Value {
    let text = ss(pick(inp, &["text", "key", "public_key"]));
    if estage(inp) == "value" {
        return json!({"ok": true, "valid": false, "value": false,
            "error": err_text(inp, "公钥格式不正确")});
    }
    if text.contains("PRIVATE KEY") {
        return json!({"ok": true, "valid": false, "value": false,
            "error": "不能粘贴私钥"});
    }
    if !text.trim().is_empty() && text.split_whitespace().count() < 2 {
        return json!({"ok": true, "valid": false, "value": false,
            "error": "公钥格式不正确"});
    }
    json!({"ok": true, "valid": true, "value": true, "error": null})
}

fn backup_watch_thread(inp: &Value) -> Value {
    let state = get(inp, "state");
    let lifecycle = if state.is_object() {
        let v = pick(state, &["lifecycle_state", "state"]);
        ss(v)
    } else {
        ss(state)
    };
    let max_seconds = match num(get(inp, "max_seconds")) {
        Some(n) if n > 0.0 => n,
        _ => 1800.0,
    };
    let minutes = (max_seconds / 60.0).floor() as i64;
    let stage = estage(inp);
    let (status, text) = if stage == "timeout" {
        ("timeout", format!("💾 备份超时（{} 分钟）", minutes))
    } else if stage == "other" || stage == "run" {
        ("unknown", "💾 备份状态未知".to_string())
    } else if lifecycle.to_uppercase() == "AVAILABLE" {
        ("available", "💾 备份完成".to_string())
    } else {
        let shown = if lifecycle.is_empty() {
            "未知".to_string()
        } else {
            lifecycle.clone()
        };
        ("failed", format!("💾 备份失败：{}", shown))
    };
    json!({"ok": true, "status": status, "text": text,
        "group": "bootbackup", "dual": true,
        "calls": [{"call": "notify", "group": "bootbackup",
                   "dual": true, "text": text}]})
}

fn start_backup_watch(inp: &Value) -> Value {
    let token = truthy(pick(inp, &["token_present", "token"]));
    let chat = pick(inp, &["chat_id", "chat"]).clone();
    let ident = pick(inp, &["id", "backup_id", "instance_id"]).clone();
    if !token || chat.is_null() || ss(&ident).is_empty() {
        return json!({"ok": true, "started": false, "thread": null,
            "calls": []});
    }
    let thread = json!({"daemon": true,
        "target": "backup_watch_thread", "chat_id": chat, "id": ident});
    let mut call = dict(&thread);
    call.insert("call".into(), json!("start_thread"));
    json!({"ok": true, "started": true, "thread": thread,
        "calls": [Value::Object(call)]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "parse_cpu_model" => parse_cpu_model(inp),
        "cpu_cache_invalidate" => cpu_cache_invalidate(inp),
        "cpu_cache_load" => cpu_cache_load(inp),
        "cpu_cached_entry" => cpu_cached_entry(inp),
        "cpu_save_model" => cpu_save_model(inp),
        "cpu_delete_entry" => cpu_delete_entry(inp),
        "cpu_prune_stale" => cpu_prune_stale(inp),
        "host_for_ip" => host_for_ip(inp),
        "cpu_labels" => cpu_labels(inp),
        "fetch_cpu_model" => fetch_cpu_model(inp),
        "cpu_cached_error" => cpu_cached_error(inp),
        "cpu_save_error" => cpu_save_error(inp),
        "get_cpu_model" => get_cpu_model(inp),
        "guard_default_path" => guard_default_path(inp),
        "guard_configured" => guard_configured(inp),
        "guard_label" => guard_label(inp),
        "guard_tighten" => guard_tighten(inp),
        "guard_ensure" => guard_ensure(inp),
        "ipv6_constants" => ipv6_constants(inp),
        "detect_sysctl" => detect_sysctl(inp),
        "ipv6_set_command" => ipv6_set_command(inp),
        "ipv6_read_command" => ipv6_read_command(inp),
        "parse_ipv6_disabled" => parse_ipv6_disabled(inp),
        "parse_global_ipv6" => parse_global_ipv6(inp),
        "probe_ipv6_disabled" => probe_ipv6_disabled(inp),
        "disable_ipv6" => disable_ipv6(inp),
        "enable_ipv6" => enable_ipv6(inp),
        "markup_equal" => markup_equal(inp),
        "safe_edit_message" => safe_edit_message(inp),
        "delete_message_safe" => delete_message_safe(inp),
        "delete_live_message" => delete_live_message(inp),
        "forget_live_message" => forget_live_message(inp),
        "menu_reply" => menu_reply(inp),
        "ssh_keygen" => ssh_keygen(inp),
        "validate_pasted_key" => validate_pasted_key(inp),
        "backup_watch_thread" => backup_watch_thread(inp),
        "start_backup_watch" => start_backup_watch(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!(
        "{}",
        json!({"ok": false, "error": {"code": code, "message": message}})
    );
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    let mut buf = [0u8; 8192];
    let mut stdin = std::io::stdin().lock();
    loop {
        match stdin.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                raw.push_str(&String::from_utf8_lossy(&buf[..n]));
                if raw.len() > 1024 * 1024 {
                    fail("bad_input", "input exceeds 1MiB");
                }
            }
            Err(_) => fail("bad_json", "cannot read stdin"),
        }
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(get(&req, "op"));
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { json!({}) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn parse_models() {
        let r = parse_cpu_model(&json!({"text":
            "model name : AMD EPYC 7763 64-Core Processor"}));
        assert_eq!(ss(get(&r, "model")), "AMD EPYC 7763");
        let r = parse_cpu_model(&json!({"text":
            "Model name: Intel(R) Xeon(R) Platinum 8480+ CPU"}));
        assert_eq!(ss(get(&r, "model")), "Intel Xeon Platinum 8480+");
        let r = parse_cpu_model(&json!({"text": "Neoverse-N1"}));
        assert_eq!(ss(get(&r, "model")), "Ampere Altra");
        let r = parse_cpu_model(&json!({"text": ""}));
        assert!(get(&r, "model").is_null());
    }
    #[test]
    fn cache_and_prune() {
        let r = cpu_cache_load(&json!({"cache": {"at": 999,
            "data": {"i1": {"model": "AMD EPYC 7763"}},
            "path": "cpu_models.json"}, "now": 1000}));
        assert_eq!(ss(get(&r, "source")), "memory");
        let r = cpu_prune_stale(&json!({"data": {"i1": {}, "i2": {}},
            "keep": ["i1"]}));
        assert_eq!(get(&r, "pruned").as_i64(), Some(1));
    }
    #[test]
    fn guard_and_ipv6() {
        let r = guard_ensure(&json!({"path": "/data/.ssh/mbot_guard",
            "exists": true}));
        assert_eq!(get(&r, "value"), &json!([true, false]));
        let r = parse_global_ipv6(&json!({"output":
            "inet6 fe80::1/64 scope link\n inet6 2001:db8::1/64 scope global"}));
        assert_eq!(ss(get(&r, "address")), "2001:db8::1");
        let r = detect_sysctl(&json!({"result":
            {"code": 0, "stdout": "/usr/sbin/sysctl"}}));
        assert!(get(&r, "sysctl").is_null());
    }
    #[test]
    fn menu_and_backup() {
        let r = markup_equal(&json!({"old": {"inline_keyboard":
            [[{"text": "A", "callback_data": "x"}]]},
            "new": [[{"text": "A", "callback_data": "x"}]]}));
        assert_eq!(get(&r, "equal").as_bool(), Some(true));
        let r = backup_watch_thread(&json!({"state": "AVAILABLE"}));
        assert_eq!(ss(get(&r, "status")), "available");
        let r = start_backup_watch(&json!({"token_present": true,
            "chat_id": 1, "id": "b1"}));
        assert_eq!(get(&r, "started").as_bool(), Some(true));
    }
}
