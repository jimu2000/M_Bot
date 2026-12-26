//! Batch111 pure-logic core: tgbot/watchdog_auto (VERSION 3.56, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time and install/probe results are inputs, credentials presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const STATUS_FILE: &str = "watchdog_auto_status.json";
const NOTIFY_COOLDOWN: f64 = 3600.0;
const DEFAULT_ATTEMPTS: i64 = 3;
const DEFAULT_INTERVAL: f64 = 10.0;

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
fn records_of(inp: &Value) -> Map<String, Value> {
    dict(pick(inp, &["records", "data", "statuses"]))
}
fn expand_home(path: &Value, home: &Value) -> String {
    let p = ss(path).trim().to_string();
    let h = ss(home).trim().trim_end_matches('/').to_string();
    if p == "~" {
        return if h.is_empty() { p } else { h };
    }
    if let Some(rest) = p.strip_prefix("~/") {
        if !h.is_empty() {
            return format!("{}/{}", h, rest);
        }
    }
    p
}
fn join_path(base: &str, name: &str) -> String {
    let b = base.trim().trim_end_matches('/');
    if b.is_empty() {
        name.to_string()
    } else {
        format!("{}/{}", b, name)
    }
}
fn parse_ts(v: &Value) -> Option<f64> {
    if !v.is_string() {
        if let Some(n) = num(v) {
            return Some(n);
        }
    }
    let s = ss(v).trim().to_string();
    if s.is_empty() {
        return None;
    }
    if let Ok(n) = s.parse::<f64>() {
        // plain number string (reject inf/nan spellings python float accepts
        // only via fullmatch digits; keep finite check)
        if n.is_finite() && s.chars().all(|c| c.is_ascii_digit() || "+-.".contains(c)) {
            return Some(n);
        }
    }
    let digits: Vec<i64> = {
        let parts: Vec<&str> = s.split(|c: char| !c.is_ascii_digit()).collect();
        let mut out = Vec::new();
        for p in parts {
            if !p.is_empty() {
                out.push(p.parse::<i64>().ok()?);
            }
        }
        out
    };
    // require ISO shape YYYY-MM-DD[THH:MM:SS]
    let b = s.as_bytes();
    if b.len() < 10 || b[4] != b'-' || b[7] != b'-' {
        return None;
    }
    if digits.len() != 3 && digits.len() < 6 {
        return None;
    }
    let (y, mo, d) = (digits[0], digits[1], digits[2]);
    let (hh, mm, sec) = if digits.len() >= 6 {
        if b.len() < 19 || (b[10] != b'T' && b[10] != b' ') || b[13] != b':' || b[16] != b':' {
            return None;
        }
        (digits[3], digits[4], digits[5])
    } else {
        (0, 0, 0)
    };
    if !(1..=12).contains(&mo) || !(1..=31).contains(&d) || hh > 23 || mm > 59 || sec > 60 {
        return None;
    }
    let yy = if mo <= 2 { y - 1 } else { y };
    let era = if yy >= 0 { yy } else { yy - 399 } / 400;
    let yoe = yy - era * 400;
    let mp = (mo + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146097 + doe - 719468;
    Some((days * 86400 + hh * 3600 + mm * 60 + sec) as f64)
}
fn stamp14(v: &Value) -> String {
    let digits: String = ss(v).chars().filter(|c| c.is_ascii_digit()).collect();
    if digits.len() >= 14 {
        digits[..14].to_string()
    } else if digits.len() == 8 {
        format!("{}000000", digits)
    } else {
        "19700101000000".to_string()
    }
}

fn watchdog_status_path(inp: &Value) -> Value {
    let home = pick(inp, &["home", "home_dir"]).clone();
    let env = dict(get(inp, "env"));
    let envv = Value::Object(env);
    let mut override_v = pick(inp, &["override", "status_path", "path"]).clone();
    if !truthy(&override_v) {
        override_v = pick(&envv, &["MBOT_WATCHDOG_AUTO_STATUS", "MBOT_WATCHDOG_AUTO_STATUS_PATH"]).clone();
    }
    if truthy(&override_v) {
        let mut p = expand_home(&override_v, &home);
        if !p.ends_with(".json") {
            p = join_path(&p, STATUS_FILE);
        }
        return json!({"ok": true, "path": p, "source": "override", "calls": []});
    }
    let env_dir = get(&envv, "MBOT_WEB_DATA_DIR").clone();
    if truthy(&env_dir) {
        return json!({"ok": true, "path": join_path(&expand_home(&env_dir, &home), STATUS_FILE), "source": "env", "calls": []});
    }
    let data_dir = pick(inp, &["data_dir", "web_data_dir"]).clone();
    if truthy(&data_dir) {
        return json!({"ok": true, "path": join_path(&expand_home(&data_dir, &home), STATUS_FILE), "source": "web_data_dir", "calls": []});
    }
    let base = expand_home(&json!("~/workspace/rbot-clone/web/data"), &home);
    json!({"ok": true, "path": join_path(&base, STATUS_FILE), "source": "fallback", "calls": []})
}

fn data_of(inp: &Value) -> Value {
    let d = get(inp, "data");
    if !d.is_null() {
        d.clone()
    } else {
        get(inp, "records").clone()
    }
}

fn load_all_status(inp: &Value) -> Value {
    let stage = estage(inp);
    if stage == "file_not_found" {
        return json!({"ok": true, "records": {}, "logs": [], "calls": []});
    }
    if ["os", "value", "other"].contains(&stage.as_str()) {
        return json!({"ok": true, "records": {}, "logs": [{"level": "warning", "message": format!("watchdog 状态文件读取失败: {}", err_text(inp, &stage))}], "calls": []});
    }
    let data = data_of(inp);
    if data.is_null() {
        return json!({"ok": true, "records": {}, "logs": [], "calls": []});
    }
    if !data.is_object() {
        return json!({"ok": true, "records": {}, "logs": [{"level": "warning", "message": "watchdog 状态文件格式异常，已忽略"}], "calls": []});
    }
    json!({"ok": true, "records": data, "logs": [], "calls": []})
}

fn status_file_error(inp: &Value) -> Value {
    let stage = estage(inp);
    if stage == "file_not_found" {
        return json!({"ok": true, "value": null, "calls": []});
    }
    if ["os", "value", "other"].contains(&stage.as_str()) {
        return json!({"ok": true, "value": err_text(inp, &stage), "calls": []});
    }
    let data = data_of(inp);
    if !data.is_null() && !data.is_object() {
        return json!({"ok": true, "value": "状态文件格式异常", "calls": []});
    }
    json!({"ok": true, "value": null, "calls": []})
}

fn load_status_for_write(inp: &Value) -> Value {
    let stage = estage(inp);
    let data = data_of(inp);
    if stage == "file_not_found" {
        return json!({"ok": true, "records": {}, "backup_path": null, "logs": [], "calls": []});
    }
    let bad = ["os", "value", "other"].contains(&stage.as_str())
        || (!data.is_null() && !data.is_object());
    if !bad {
        let records = if data.is_object() { data } else { json!({}) };
        return json!({"ok": true, "records": records, "backup_path": null, "logs": [], "calls": []});
    }
    let mut path = ss(pick(inp, &["path", "status_path"]));
    if path.is_empty() {
        path = STATUS_FILE.to_string();
    }
    let backup = format!("{}.corrupt-{}", path, stamp14(pick(inp, &["now", "now_iso"])));
    let calls = json!([{"call": "replace_file", "from": path, "to": backup}]);
    let mut logs = vec![json!({"level": "warning", "message": format!("watchdog 状态文件损坏，已备份为 {}", backup)})];
    if truthy(get(inp, "backup_error")) || stage == "backup" {
        logs.push(json!({"level": "warning", "message": format!("watchdog 状态文件备份失败: {}", ss(get(inp, "backup_error")))}));
    }
    json!({"ok": true, "records": {}, "backup_path": backup, "logs": logs, "calls": calls})
}

fn ident_ip(inp: &Value) -> (String, String) {
    (
        ss(pick(inp, &["id", "instance_id"])).trim().to_string(),
        ss(pick(inp, &["ip", "public_ip", "public-ip"])).trim().to_string(),
    )
}
fn key_of(ident: &str, ip: &str) -> Option<String> {
    if !ident.is_empty() {
        Some(ident.to_string())
    } else if !ip.is_empty() {
        Some(format!("ip:{}", ip))
    } else {
        None
    }
}
fn watchdog_key(inp: &Value) -> Value {
    let (ident, ip) = ident_ip(inp);
    json!({"ok": true, "value": key_of(&ident, &ip), "calls": []})
}
fn owner_of(rec: &Map<String, Value>) -> String {
    let v = Value::Object(rec.clone());
    ss(pick(&v, &["id", "instance_id"])).trim().to_string()
}
fn rec_ip(rec: &Map<String, Value>) -> String {
    let v = Value::Object(rec.clone());
    ss(pick(&v, &["public_ip", "ip", "public-ip"])).trim().to_string()
}
fn matches(rec: &Value, ident: &str, ip: &str) -> bool {
    if !rec.is_object() {
        return false;
    }
    let m = dict(rec);
    let owner = owner_of(&m);
    if !owner.is_empty() && !ident.is_empty() && owner != ident {
        return false;
    }
    if !ip.is_empty() && rec_ip(&m) == ip {
        return true;
    }
    if !ident.is_empty() && owner == ident {
        return true;
    }
    false
}
fn record_matches(inp: &Value) -> Value {
    let (ident, ip) = ident_ip(inp);
    json!({"ok": true, "value": matches(get(inp, "record"), &ident, &ip), "calls": []})
}
fn find_record(records: &Map<String, Value>, ident: &str, ip: &str) -> (Option<String>, Option<Value>) {
    let mut cands: Vec<String> = Vec::new();
    if !ident.is_empty() {
        cands.push(ident.to_string());
    }
    if !ip.is_empty() {
        cands.push(format!("ip:{}", ip));
    }
    for cand in &cands {
        if let Some(rec) = records.get(cand) {
            if rec.is_object() && matches(rec, ident, ip) {
                return (Some(cand.clone()), Some(rec.clone()));
            }
        }
    }
    for (k, rec) in records {
        if rec.is_object() && matches(rec, ident, ip) {
            return (Some(k.clone()), Some(rec.clone()));
        }
    }
    (None, None)
}
fn find_watchdog_record(inp: &Value) -> Value {
    let records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let (k, rec) = find_record(&records, &ident, &ip);
    json!({"ok": true, "key": k, "value": rec, "calls": []})
}

fn record_watchdog_status(inp: &Value) -> Value {
    let mut records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let key = key_of(&ident, &ip);
    if key.is_none() {
        return json!({"ok": true, "value": null, "key": null, "records": records, "calls": []});
    }
    let key = key.unwrap();
    let (found_key, existing_v) = find_record(&records, &ident, &ip);
    let existing = existing_v.as_ref().map(|v| dict(v)).unwrap_or_default();
    let probe = truthy(get(inp, "probe"));
    let state = ss(get(inp, "state")).trim().to_string();
    let ex_state = ss(existing.get("state").unwrap_or(&Value::Null)).trim().to_string();
    if probe && ex_state == "installing" {
        return json!({"ok": true, "value": null, "key": found_key.clone().unwrap_or(key), "records": records, "calls": []});
    }
    if has(inp, "expected") || has(inp, "expected_updated_at") {
        let expected = pick(inp, &["expected_updated_at", "expected"]);
        if ss(expected) != "UNSET"
            && ss(existing.get("updated_at").unwrap_or(&Value::Null)) != ss(expected)
        {
            return json!({"ok": true, "value": null, "key": found_key.clone().unwrap_or(key), "records": records, "calls": []});
        }
    }
    let error = if has(inp, "error") {
        ss(get(inp, "error"))
    } else {
        ss(existing.get("error").unwrap_or(&Value::Null))
    };
    if probe
        && !existing.is_empty()
        && ex_state == state
        && ss(existing.get("error").unwrap_or(&Value::Null)) == error
        && !truthy(existing.get("last_probe_error").unwrap_or(&Value::Null))
    {
        return json!({"ok": true, "value": Value::Object(existing), "key": found_key.clone().unwrap_or(key), "records": records, "calls": []});
    }
    let mut merged = existing.clone();
    if !ident.is_empty() {
        merged.insert("id".into(), json!(ident));
    }
    if !ip.is_empty() {
        merged.insert("public_ip".into(), json!(ip));
    }
    for field in ["name", "region"] {
        if truthy(get(inp, field)) {
            merged.insert(field.into(), get(inp, field).clone());
        }
    }
    if !state.is_empty() {
        merged.insert("state".into(), json!(state));
    }
    merged.insert("error".into(), json!(error));
    if has(inp, "action") {
        merged.insert("action".into(), get(inp, "action").clone());
    }
    merged.insert("last_probe_error".into(), Value::Null);
    let now_iso = pick(inp, &["now_iso", "now"]).clone();
    if truthy(&now_iso) {
        merged.insert("updated_at".into(), now_iso);
    }
    let store_key = found_key.unwrap_or(key);
    records.insert(store_key.clone(), Value::Object(merged.clone()));
    json!({"ok": true, "value": Value::Object(merged), "key": store_key, "records": records,
           "calls": [{"call": "makedirs", "mode": "0700"}, {"call": "flock"}, {"call": "atomic_write", "key": store_key}]})
}

fn probe_output_valid(inp: &Value) -> Value {
    let result = dict(get(inp, "result"));
    let code_v = if has(inp, "code") {
        get(inp, "code").clone()
    } else {
        result.get("code").cloned().unwrap_or(Value::Null)
    };
    let code = num(&code_v);
    let mut out = pick(inp, &["output", "stdout"]).clone();
    if out.is_null() {
        out = result.get("stdout").cloned().unwrap_or(Value::Null);
    }
    let valid = code == Some(0.0)
        && ss(&out).lines().any(|l| l.trim().starts_with("SCRIPT="));
    json!({"ok": true, "value": valid, "calls": []})
}

fn probe_state_of(status: &Value) -> String {
    if let Some(s) = status.as_str() {
        let norm = s.trim().to_lowercase().replace(' ', "_").replace('-', "_");
        if ["tampered", "not_installed", "tripped", "limited", "disabled", "enabled", "failed", "installing"].contains(&norm.as_str()) {
            return norm;
        }
        return "unknown".to_string();
    }
    let st = dict(status);
    let g = |k: &str| st.get(k).cloned().unwrap_or(Value::Null);
    if truthy(&g("tampered")) || g("integrity_ok") == json!(false) {
        return "tampered".into();
    }
    if g("installed") == json!(false) {
        return "not_installed".into();
    }
    if truthy(&g("tripped")) {
        return "tripped".into();
    }
    if truthy(&g("limited")) {
        return "limited".into();
    }
    if truthy(&g("disabled")) {
        return "disabled".into();
    }
    if truthy(&g("enabled")) {
        return "enabled".into();
    }
    if truthy(&g("failed")) || truthy(&g("error")) {
        return "failed".into();
    }
    if st.contains_key("enabled") && g("enabled") == json!(false) {
        return "disabled".into();
    }
    let state = ss(&g("state")).trim().to_lowercase();
    if ["tampered", "not_installed", "tripped", "limited", "disabled", "enabled", "failed", "installing"].contains(&state.as_str()) {
        return state;
    }
    "unknown".into()
}
fn probe_state(inp: &Value) -> Value {
    let status = pick(inp, &["status", "probe", "state"]).clone();
    json!({"ok": true, "value": probe_state_of(&status), "calls": []})
}
fn probe_error_pair(state: &str) -> Option<(&'static str, &'static str)> {
    match state {
        "tampered" => Some(("安全守护完整性校验失败", "Watchdog integrity check failed")),
        "tripped" => Some(("安全守护已触发熔断", "Watchdog circuit breaker tripped")),
        "limited" => Some(("安全守护处于限流状态", "Watchdog is rate limited")),
        "failed" => Some(("安全守护检查失败", "Watchdog check failed")),
        _ => None,
    }
}
fn probe_state_error(inp: &Value) -> Value {
    let mut state = ss(pick(inp, &["state", "probe_state"])).trim().to_lowercase();
    if probe_error_pair(&state).is_none() && !get(inp, "status").is_null() {
        state = probe_state_of(get(inp, "status"));
    }
    let lang = ss(get(inp, "lang")).trim().to_lowercase();
    let value = probe_error_pair(&state).map(|p| if lang == "en" { p.1 } else { p.0 });
    json!({"ok": true, "value": value, "state": state, "calls": []})
}

fn record_probe_failure(inp: &Value) -> Value {
    let mut records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let key = key_of(&ident, &ip);
    if key.is_none() {
        return json!({"ok": true, "value": null, "key": null, "records": records, "calls": []});
    }
    let key = key.unwrap();
    let (found_key, existing) = find_record(&records, &ident, &ip);
    let (found_key, existing) = match existing {
        Some(e) => (found_key.unwrap(), e),
        None => {
            if !records.contains_key(&key) {
                return json!({"ok": true, "value": null, "key": key, "records": records, "calls": []});
            }
            (key.clone(), records[&key].clone())
        }
    };
    let mut merged = dict(&existing);
    merged.insert("last_probe_error".into(), json!(ss(get(inp, "error"))));
    let now_iso = pick(inp, &["now_iso", "now"]).clone();
    if truthy(&now_iso) {
        merged.insert("last_probe_at".into(), now_iso);
    }
    records.insert(found_key.clone(), Value::Object(merged.clone()));
    json!({"ok": true, "value": Value::Object(merged), "key": found_key, "records": records,
           "calls": [{"call": "flock"}, {"call": "atomic_write", "key": found_key}]})
}

fn state_labels(state: &str) -> (&'static str, &'static str) {
    match state {
        "enabled" => ("已启用", "Enabled"),
        "disabled" => ("已禁用", "Disabled"),
        "installing" => ("安装中", "Installing"),
        "failed" => ("安装失败", "Install failed"),
        "tampered" => ("完整性异常", "Tampered"),
        "tripped" => ("已熔断", "Tripped"),
        "limited" => ("限流中", "Limited"),
        "not_installed" => ("未安装", "Not installed"),
        _ => ("未知", "Unknown"),
    }
}
fn watchdog_labels(inp: &Value) -> Value {
    let record = get(inp, "record").clone();
    let probe = get(inp, "probe").clone();
    if record.is_null() && probe.is_null() {
        return json!({"ok": true, "state": null, "error": null, "suffix": "",
                      "zh": "安全守护：无记录", "en": "Watchdog: no record", "calls": []});
    }
    let rec = dict(&record);
    let state = if !probe.is_null() {
        probe_state_of(&probe)
    } else {
        let s = ss(rec.get("state").unwrap_or(&Value::Null)).trim().to_lowercase();
        if ["enabled", "disabled", "installing", "failed", "tampered", "tripped", "limited", "not_installed", "unknown"].contains(&s.as_str()) {
            s
        } else {
            "unknown".to_string()
        }
    };
    let mut error = ss(get(inp, "error"));
    if error.is_empty() {
        error = ss(rec.get("error").unwrap_or(&Value::Null));
    }
    if error.is_empty() {
        error = ss(rec.get("last_probe_error").unwrap_or(&Value::Null));
    }
    if error.is_empty() {
        if let Some(p) = probe_error_pair(&state) {
            error = p.0.to_string();
        }
    }
    let (mut zh_label, mut en_label) = {
        let (a, b) = state_labels(&state);
        (a.to_string(), b.to_string())
    };
    let guard_labels = dict(get(inp, "guard_labels"));
    if let Some(custom) = guard_labels.get(&state) {
        if custom.is_object() {
            let cz = ss(get(custom, "zh"));
            if !cz.is_empty() {
                zh_label = cz;
            }
            let ce = ss(get(custom, "en"));
            if !ce.is_empty() {
                en_label = ce;
            }
        } else if truthy(custom) {
            zh_label = ss(custom);
        }
    }
    let rec_v = Value::Object(rec.clone());
    let last_full = ss(pick(&rec_v, &["last_probe_at", "updated_at"]));
    let last: String = last_full.chars().take(10).collect();
    let suffix = if last.is_empty() { String::new() } else { format!(" · {}", last) };
    let mut zh = format!("安全守护：{}", zh_label);
    let mut en = format!("Watchdog: {}", en_label);
    if !error.is_empty() {
        zh += &format!("（{}）", error);
        en += &format!(" ({})", error);
    }
    zh += &suffix;
    en += &suffix;
    json!({"ok": true, "state": state, "error": if error.is_empty() { Value::Null } else { json!(error) },
           "suffix": suffix, "zh": zh, "en": en, "calls": []})
}

fn should_notify_value(record: &Value, error: &str, now_v: &Value) -> bool {
    if !record.is_object() || dict(record).is_empty() {
        return true;
    }
    if ss(get(record, "notify_signature")) != error {
        return true;
    }
    let last = parse_ts(pick(record, &["notify_at", "last_notify_at"]));
    let now = parse_ts(now_v);
    match (last, now) {
        (Some(l), Some(n)) => n - l >= NOTIFY_COOLDOWN,
        _ => true,
    }
}
fn should_notify_watchdog(inp: &Value) -> Value {
    let v = should_notify_value(
        get(inp, "record"),
        &ss(get(inp, "error")),
        pick(inp, &["now_ts", "now", "now_iso"]),
    );
    json!({"ok": true, "value": v, "calls": []})
}

fn mark_watchdog_notified(inp: &Value) -> Value {
    let mut records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let key = key_of(&ident, &ip);
    if key.is_none() {
        return json!({"ok": true, "value": null, "key": null, "records": records, "calls": []});
    }
    let key = key.unwrap();
    let (found_key, existing) = find_record(&records, &ident, &ip);
    let mut merged = existing.as_ref().map(|v| dict(v)).unwrap_or_default();
    if !ident.is_empty() {
        merged.insert("id".into(), json!(ident));
    }
    if !ip.is_empty() {
        merged.insert("public_ip".into(), json!(ip));
    }
    merged.insert("notify_signature".into(), json!(ss(get(inp, "error"))));
    let now_iso = pick(inp, &["now_iso", "now"]).clone();
    if truthy(&now_iso) {
        merged.insert("notify_at".into(), now_iso);
    }
    let store_key = found_key.unwrap_or(key);
    records.insert(store_key.clone(), Value::Object(merged.clone()));
    json!({"ok": true, "value": Value::Object(merged), "key": store_key, "records": records,
           "calls": [{"call": "flock"}, {"call": "atomic_write", "key": store_key}]})
}

fn evaluate_watchdog_status(inp: &Value) -> Value {
    let status = pick(inp, &["status", "probe", "state"]).clone();
    if status.is_null() || status == json!({}) || status == json!("") {
        return json!({"ok": true, "issues": [], "state": "unknown", "calls": []});
    }
    let state = probe_state_of(&status);
    if state == "disabled" {
        return json!({"ok": true, "issues": [], "state": state, "calls": []});
    }
    let st = dict(&status);
    let g = |k: &str| st.get(k).cloned().unwrap_or(Value::Null);
    let mut issues: Vec<&str> = Vec::new();
    if state == "not_installed" {
        issues.push("安全守护未安装");
    }
    if state == "tampered" {
        issues.push("安全守护完整性基线异常");
    }
    if g("cron_ok") == json!(false) || g("cron") == json!(false) {
        issues.push("安全守护 cron 未配置");
    }
    if g("security_ok") == json!(false) {
        issues.push("安全守护安全检查未通过");
    }
    if g("systemd_timers_ok") == json!(false) || g("systemd_timers") == json!(false) {
        issues.push("安全守护 systemd 定时器未配置");
    }
    if g("selfheal_ok") == json!(false) || g("selfheal") == json!(false) {
        issues.push("安全守护自愈未启用");
    }
    if truthy(&g("network_conflict")) {
        issues.push("安全守护网络规则冲突");
    }
    json!({"ok": true, "issues": issues, "state": state, "calls": []})
}

fn default_watchdog_install(inp: &Value) -> Value {
    json!({"ok": true, "host_present": !get(inp, "host").is_null(),
           "steps": ["bark_config", "put_watchdog_files", "run_install_script", "install_vnstat"],
           "calls": [{"call": "bark_config"}, {"call": "put_watchdog_files"},
                     {"call": "run_install_script"}, {"call": "install_vnstat"}]})
}

fn default_watchdog_notify(inp: &Value) -> Value {
    let title = ss(get(inp, "title"));
    let body = ss(get(inp, "body"));
    let token_present = truthy(pick(inp, &["token_present", "token"]));
    let chat = pick(inp, &["chat_id", "chat"]).clone();
    let mut channels: Vec<&str> = Vec::new();
    let mut calls: Vec<Value> = Vec::new();
    if token_present && !chat.is_null() && !ss(&chat).is_empty() {
        channels.push("telegram");
        calls.push(json!({"call": "notify", "channel": "telegram", "group": "watchdog-auto", "dual": true, "title": title, "body": body}));
    }
    if truthy(pick(inp, &["bark_configured", "bark"])) {
        channels.push("bark");
        calls.push(json!({"call": "notify", "channel": "bark", "group": "watchdog-auto", "dual": true, "title": title, "body": body}));
    }
    json!({"ok": true, "channels": channels, "group": "watchdog-auto", "dual": true, "calls": calls})
}

fn run_watchdog_install(inp: &Value) -> Value {
    let records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let mut name = ss(get(inp, "name")).trim().to_string();
    if name.is_empty() {
        name = if !ident.is_empty() { ident.clone() } else if !ip.is_empty() { ip.clone() } else { "?".into() };
    }
    let region = ss(get(inp, "region")).trim().to_string();
    let attempts = num(get(inp, "attempts")).map(|n| n as i64).unwrap_or(DEFAULT_ATTEMPTS).max(1);
    let interval = num(get(inp, "interval")).unwrap_or(DEFAULT_INTERVAL);
    let mut calls: Vec<Value> = vec![json!({"call": "record_status", "state": "installing"})];
    let mut logs: Vec<Value> = Vec::new();
    let host_missing = has(inp, "host") && get(inp, "host").is_null();
    let host = get(inp, "host").clone();
    if host.is_object() && truthy(get(&host, "type_error")) {
        calls.push(json!({"call": "install_host", "args": 1}));
    }
    let results = list(get(inp, "results"));
    let mut success = false;
    let mut error = String::new();
    let mut used: i64 = 0;
    if host_missing {
        used = 1;
        error = "无可用 SSH 主机".into();
    } else {
        for i in 0..attempts {
            used = i + 1;
            let res_raw = results.get(i as usize).cloned().unwrap_or(json!({}));
            let res = if res_raw.is_object() {
                res_raw
            } else {
                json!({"ok": truthy(&res_raw)})
            };
            let stage = ss(get(&res, "error_stage"));
            if truthy(get(&res, "ok")) || (stage.is_empty() && !truthy(get(&res, "error"))) {
                success = true;
                error = String::new();
                break;
            }
            error = ss(get(&res, "error"));
            if error.is_empty() {
                error = if stage.is_empty() { "安装失败".into() } else { stage.clone() };
            }
            if ["hostkey", "watchdog", "bark", "notify"].contains(&stage.as_str()) {
                break;
            }
            if i + 1 < attempts {
                calls.push(json!({"call": "sleep", "seconds": num_json(Some(interval))}));
            }
        }
    }
    if success {
        calls.push(json!({"call": "record_status", "state": "enabled", "action": "install"}));
        return json!({"ok": true, "state": "enabled", "attempts_used": used, "error": null,
                      "notify_text": null, "records": records, "logs": logs, "calls": calls});
    }
    calls.push(json!({"call": "record_status", "state": "failed", "error": error}));
    let (_, existing) = find_record(&records, &ident, &ip);
    let existing_v = existing.unwrap_or(Value::Null);
    let gate = should_notify_value(&existing_v, &error, pick(inp, &["now_ts", "now", "now_iso"]));
    let mut notify_text: Option<String> = None;
    if gate {
        let mut text = format!("⚠️ 安全守护重装失败：{}", name);
        if !ip.is_empty() {
            text += &format!("（{}）", ip);
        }
        if !region.is_empty() {
            text += &format!(" · {}", region);
        }
        text += &format!("\n{}", error);
        calls.push(json!({"call": "mark_notified", "error": error}));
        calls.push(json!({"call": "notify", "group": "watchdog-auto", "dual": true, "text": text}));
        notify_text = Some(text);
        if estage(inp) == "notify" || truthy(get(inp, "notify_error")) {
            logs.push(json!({"level": "warning", "message": format!("watchdog 失败通知发送失败: {}", ss(get(inp, "notify_error")))}));
        }
    } else {
        calls.push(json!({"call": "notify_cooldown_skip"}));
    }
    json!({"ok": true, "state": "failed", "attempts_used": used, "error": error,
           "notify_text": notify_text, "records": records, "logs": logs, "calls": calls})
}

fn schedule_watchdog_install(inp: &Value) -> Value {
    let mut records = records_of(inp);
    let (ident, ip) = ident_ip(inp);
    let key = key_of(&ident, &ip);
    let force = truthy(get(inp, "force"));
    let mut existing = get(inp, "existing").clone();
    if !existing.is_object() {
        let (_, found) = find_record(&records, &ident, &ip);
        existing = found.unwrap_or(Value::Null);
    }
    let in_flight: Vec<String> = list(get(inp, "in_flight")).iter().map(|x| ss(x)).collect();
    if !force
        && existing.is_object()
        && ss(get(&existing, "state")).trim() == "enabled"
        && (ip.is_empty() || rec_ip(&dict(&existing)) == ip)
    {
        return json!({"ok": true, "scheduled": false, "reason": "enabled", "key": key,
                      "in_flight": in_flight, "records": records, "calls": []});
    }
    if key.is_none() || ip.is_empty() {
        let mut calls: Vec<Value> = Vec::new();
        if let Some(k) = &key {
            calls.push(json!({"call": "record_status", "state": "failed", "error": "无公网 IP"}));
            let mut rec = if existing.is_object() { dict(&existing) } else { Map::new() };
            if !ident.is_empty() {
                rec.insert("id".into(), json!(ident));
            }
            rec.insert("state".into(), json!("failed"));
            rec.insert("error".into(), json!("无公网 IP"));
            records.insert(k.clone(), Value::Object(rec));
        }
        return json!({"ok": true, "scheduled": false, "reason": "no_ip", "key": key,
                      "in_flight": in_flight, "records": records, "calls": calls});
    }
    let key = key.unwrap();
    if in_flight.contains(&key) || in_flight.contains(&ip) {
        return json!({"ok": true, "scheduled": false, "reason": "in_flight", "key": key,
                      "in_flight": in_flight, "records": records, "calls": []});
    }
    let key24: String = key.chars().take(24).collect();
    let thread_name = format!("watchdog-auto-{}", key24);
    let calls = json!([
        {"call": "in_flight_add", "key": key},
        {"call": "record_status", "state": "installing"},
        {"call": "start_thread", "daemon": true, "name": thread_name, "target": "run_watchdog_install"},
        {"call": "in_flight_discard", "key": key}
    ]);
    json!({"ok": true, "scheduled": true, "reason": null, "key": key,
           "thread": {"daemon": true, "name": thread_name},
           "in_flight": in_flight, "records": records, "calls": calls})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "watchdog_status_path" => watchdog_status_path(inp),
        "load_all_status" => load_all_status(inp),
        "status_file_error" => status_file_error(inp),
        "load_status_for_write" => load_status_for_write(inp),
        "watchdog_key" => watchdog_key(inp),
        "record_watchdog_status" => record_watchdog_status(inp),
        "record_matches" => record_matches(inp),
        "find_watchdog_record" => find_watchdog_record(inp),
        "get_watchdog_status" => find_watchdog_record(inp),
        "probe_output_valid" => probe_output_valid(inp),
        "probe_state" => probe_state(inp),
        "probe_state_error" => probe_state_error(inp),
        "record_probe_failure" => record_probe_failure(inp),
        "watchdog_labels" => watchdog_labels(inp),
        "should_notify_watchdog" => should_notify_watchdog(inp),
        "mark_watchdog_notified" => mark_watchdog_notified(inp),
        "evaluate_watchdog_status" => evaluate_watchdog_status(inp),
        "default_watchdog_install" => default_watchdog_install(inp),
        "default_watchdog_notify" => default_watchdog_notify(inp),
        "run_watchdog_install" => run_watchdog_install(inp),
        "schedule_watchdog_install" => schedule_watchdog_install(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    let mut buf = [0u8; 8192];
    loop {
        match std::io::stdin().read(&mut buf) {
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
    fn path_and_key() {
        let r = watchdog_status_path(&json!({"env": {"MBOT_WEB_DATA_DIR": "/data/web"}}));
        assert_eq!(ss(get(&r, "path")), "/data/web/watchdog_auto_status.json");
        let r = watchdog_key(&json!({"ip": "203.0.113.10"}));
        assert_eq!(ss(get(&r, "value")), "ip:203.0.113.10");
        let r = watchdog_key(&json!({}));
        assert!(get(&r, "value").is_null());
    }
    #[test]
    fn probe_and_evaluate() {
        let r = probe_output_valid(&json!({"code": 0, "output": "SCRIPT=/opt/wd.sh"}));
        assert_eq!(get(&r, "value").as_bool(), Some(true));
        let r = probe_state(&json!({"status": {"tampered": true, "enabled": true}}));
        assert_eq!(ss(get(&r, "value")), "tampered");
        let r = evaluate_watchdog_status(&json!({"status": {"disabled": true}}));
        assert_eq!(list(get(&r, "issues")).len(), 0);
    }
    #[test]
    fn notify_cooldown() {
        let rec = json!({"notify_signature": "boom", "notify_at": "2026-12-25T00:00:00"});
        let r = should_notify_watchdog(&json!({"record": rec, "error": "boom", "now_ts": "2026-12-25T00:30:00"}));
        assert_eq!(get(&r, "value").as_bool(), Some(false));
        let r = should_notify_watchdog(&json!({"record": rec, "error": "boom", "now_ts": "2026-12-25T01:00:00"}));
        assert_eq!(get(&r, "value").as_bool(), Some(true));
    }
    #[test]
    fn install_and_schedule() {
        let r = run_watchdog_install(&json!({"id": "i1", "ip": "203.0.113.10",
            "results": [{"error_stage": "other", "error": "ssh"}, {"ok": true}]}));
        assert_eq!(ss(get(&r, "state")), "enabled");
        assert_eq!(get(&r, "attempts_used").as_i64(), Some(2));
        let r = schedule_watchdog_install(&json!({"id": "i1", "ip": "203.0.113.10",
            "existing": {"id": "i1", "public_ip": "203.0.113.10", "state": "enabled"}}));
        assert_eq!(get(&r, "scheduled").as_bool(), Some(false));
    }
}
