//! batch46 pure logic core — web/config (VERSION 3.42), shadow pool.
//! stdin JSON {schema_version:1, op, input} -> stdout {ok, result|error}.
//! No network/file/env/time access; env/lines/state arrive as inputs.
use serde_json::{json, Map, Value};
use std::io::Read;

const PLACEHOLDER: &str = "ocid1.tenancy.oc1..xxxxxxxx";
const DEFAULT_REGION: &str = "ap-singapore-1";
const SECRET_PREFIX: &str = "MBOT_WEB_SECRET=";
const COMPARTMENT_PREFIX: &str = "MBOT_COMPARTMENT_";

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|o| o.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".to_string(),
        Value::Bool(b) => if *b { "True" } else { "False" }.to_string(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}
/// env.get(k) or default, keeping the original JSON value when truthy.
fn env_or(env: &Value, k: &str, default: Value) -> Value {
    let v = field(env, k);
    if truthy(&v) { v } else { default }
}
fn strip_quotes(s: &str) -> &str {
    s.trim_matches(|c| c == '"' || c == '\'')
}

fn env_defaults(env: &Value) -> Value {
    let trusted_raw = env_or(env, "MBOT_TRUSTED_PROXIES",
                             json!("127.0.0.1,::1"));
    let trusted: Vec<Value> = py_str(&trusted_raw)
        .split(',')
        .map(|p| p.trim())
        .filter(|p| !p.is_empty())
        .map(|p| json!(p))
        .collect();
    let mut matomo_url = py_str(&env_or(env, "MBOT_MATOMO_URL", json!("")))
        .trim_end_matches('/')
        .to_string();
    if !matomo_url.is_empty() {
        matomo_url.push('/');
    }
    let panel_url = py_str(&env_or(env, "MBOT_PANEL_URL", json!("")))
        .trim_end_matches('/')
        .to_string();
    let csrf = get(env, "MBOT_CSRF_ENABLED").cloned().unwrap_or(json!("1"));
    json!({
        "admin_user": env_or(env, "MBOT_ADMIN_USER", json!("admin")),
        "admin_note": env_or(env, "MBOT_ADMIN_NOTE", json!("")),
        "admin_password_hash": env_or(env, "MBOT_ADMIN_PASSWORD_HASH", json!("")),
        "clarity_id": env_or(env, "MBOT_CLARITY_ID", json!("")),
        "matomo_site_id": env_or(env, "MBOT_MATOMO_SITE_ID", json!("")),
        "minilytics_id": env_or(env, "MBOT_MINILYTICS_ID", json!("")),
        "panel_name": env_or(env, "MBOT_PANEL_NAME", json!("")),
        "csrf_enabled": csrf != json!("0"),
        "captcha_enabled": field(env, "MBOT_CAPTCHA_ENABLED") == json!("1"),
        "scheduler_enabled": field(env, "MBOT_SCHEDULER_ENABLED") == json!("1"),
        "trusted_proxies": trusted,
        "matomo_url": matomo_url,
        "panel_url": panel_url,
    })
}

fn secret_value(stripped: &str) -> &str {
    strip_quotes(stripped[SECRET_PREFIX.len()..].trim())
}

fn read_secret(lines: &Value) -> Value {
    if let Some(arr) = lines.as_array() {
        for line in arr {
            if let Some(s) = line.as_str() {
                let s = s.trim();
                if s.starts_with(SECRET_PREFIX) {
                    let v = secret_value(s);
                    if !v.is_empty() {
                        return json!(v);
                    }
                }
            }
        }
    }
    json!("")
}

fn persist_secret(lines: &Value, secret: &Value, exists: &Value) -> Value {
    if !truthy(exists) {
        return json!([false, lines.clone()]);
    }
    let empty: Vec<Value> = Vec::new();
    let arr = lines.as_array().unwrap_or(&empty);
    let mut out: Vec<Value> = Vec::new();
    let mut replaced = false;
    for line in arr {
        if let Some(s) = line.as_str() {
            let stripped = s.trim();
            if stripped.starts_with(SECRET_PREFIX) {
                if !secret_value(stripped).is_empty() {
                    return json!([false, lines.clone()]);
                }
                if !replaced {
                    out.push(json!(format!("{}{}", SECRET_PREFIX,
                                           py_str(secret))));
                    replaced = true;
                }
                continue;
            }
        }
        out.push(line.clone());
    }
    if !replaced {
        out.push(json!(format!("{}{}", SECRET_PREFIX, py_str(secret))));
    }
    json!([true, out])
}

fn resolve_compartment(name: &Value, file_profiles: &Value,
                       env_value: &Value) -> Value {
    if truthy(env_value) && env_value != &json!(PLACEHOLDER) {
        return env_value.clone();
    }
    if let Some(n) = name.as_str() {
        if let Some(prof) = get(file_profiles, n) {
            let tenancy = field(prof, "tenancy");
            if truthy(&tenancy) {
                return tenancy;
            }
        }
    }
    json!("")
}

fn env_compartments(lines: &Value) -> Value {
    if lines.is_null() {
        return Value::Null;
    }
    let mut result = Map::new();
    if let Some(arr) = lines.as_array() {
        for line in arr {
            if let Some(s) = line.as_str() {
                let s = s.trim();
                if s.starts_with(COMPARTMENT_PREFIX) && s.contains('=') {
                    let rest = &s[COMPARTMENT_PREFIX.len()..];
                    let (name, value) = rest.split_once('=').unwrap();
                    let value = strip_quotes(value.trim());
                    if !name.is_empty() && !value.is_empty() {
                        result.insert(name.to_string(), json!(value));
                    }
                }
            }
        }
    }
    Value::Object(result)
}

fn env_compartments_fallback(env: &Value) -> Value {
    let mut result = Map::new();
    if let Some(obj) = env.as_object() {
        for (k, v) in obj {
            if k.starts_with(COMPARTMENT_PREFIX) && truthy(v) {
                result.insert(k[COMPARTMENT_PREFIX.len()..].to_string(),
                              v.clone());
            }
        }
    }
    Value::Object(result)
}

fn profile_region(profiles: &Value, name: &str) -> Value {
    match get(profiles, name) {
        Some(prof) => field(prof, "region"),
        None => Value::Null,
    }
}

fn sorted_keys(v: &Value) -> Vec<String> {
    let mut keys: Vec<String> = v.as_object()
        .map(|o| o.keys().cloned().collect())
        .unwrap_or_default();
    keys.sort();
    keys
}

fn effective_default_profile(profiles: &Value) -> Value {
    let keys = sorted_keys(profiles);
    if keys.is_empty() {
        return json!("");
    }
    if get(profiles, "DEFAULT").is_some() {
        return json!("DEFAULT");
    }
    for name in &keys {
        if profile_region(profiles, name) == json!(DEFAULT_REGION) {
            return json!(name);
        }
    }
    json!(keys[0])
}

fn legacy_region(name: &str) -> Option<&'static str> {
    match name {
        "ACCOUNT2" => Some("us-sanjose-1"),
        "ACCOUNT3" => Some("us-chicago-1"),
        _ => None,
    }
}

fn build_profiles(file_profiles: &Value, env_comp: &Value) -> Value {
    let resolve = |name: &str| -> Value {
        resolve_compartment(&json!(name), file_profiles,
                            &field(env_comp, name))
    };
    let region_for = |name: &str| -> Value {
        let region = profile_region(file_profiles, name);
        if truthy(&region) {
            region
        } else if let Some(legacy) = legacy_region(name) {
            json!(legacy)
        } else {
            json!(DEFAULT_REGION)
        }
    };
    let mut result = Map::new();
    let env_default = field(env_comp, "DEFAULT");
    if get(file_profiles, "DEFAULT").is_some()
        || (truthy(&env_default) && env_default != json!(PLACEHOLDER))
    {
        let region = profile_region(file_profiles, "DEFAULT");
        let compartment = resolve("DEFAULT");
        result.insert("DEFAULT".into(), json!({
            "region": if truthy(&region) { region }
                      else { json!(DEFAULT_REGION) },
            "compartment_id": if truthy(&compartment) { compartment }
                              else { json!(PLACEHOLDER) },
        }));
    }
    for name in sorted_keys(env_comp) {
        if name == "DEFAULT" {
            continue;
        }
        let compartment = resolve(&name);
        if !truthy(&compartment) {
            continue;
        }
        result.insert(name.clone(), json!({
            "region": region_for(&name),
            "compartment_id": compartment,
        }));
    }
    for name in sorted_keys(file_profiles) {
        if result.contains_key(&name) {
            continue;
        }
        let compartment = resolve(&name);
        if !truthy(&compartment) {
            continue;
        }
        result.insert(name.clone(), json!({
            "region": region_for(&name),
            "compartment_id": compartment,
        }));
    }
    if result.is_empty() {
        result.insert("DEFAULT".into(), json!({
            "region": DEFAULT_REGION,
            "compartment_id": PLACEHOLDER,
        }));
    }
    Value::Object(result)
}

fn profile_config(profiles: &Value, profile: &Value,
                  default: &Value) -> Value {
    let name = if truthy(profile) { profile.clone() } else { default.clone() };
    if let Some(n) = name.as_str() {
        if let Some(cfg) = get(profiles, n) {
            return json!([true, cfg.clone()]);
        }
    }
    let keys: Vec<String> = profiles.as_object()
        .map(|o| o.keys().cloned().collect())
        .unwrap_or_default();
    json!([false, format!("未知 profile：{}（已配置：{}）",
                           py_str(&name), keys.join(", "))])
}

fn region_label(region: &Value) -> Value {
    match region.as_str() {
        Some("ap-singapore-1") => json!("新加坡"),
        Some("ap-seoul-1") => json!("首尔"),
        Some("us-sanjose-1") => json!("圣何塞"),
        Some("us-chicago-1") => json!("芝加哥"),
        _ => region.clone(),
    }
}

fn profile_needs_suffix(profiles: &Value, name: &Value) -> bool {
    let name = match name.as_str() {
        Some(n) if get(profiles, n).is_some() => n,
        _ => return false,
    };
    let region = profile_region(profiles, name);
    if let Some(obj) = profiles.as_object() {
        for other in obj.keys() {
            if profile_region(profiles, other) == region {
                return other != name;
            }
        }
    }
    false
}

fn profile_display_name(profiles: &Value, name: &Value,
                        count: &Value) -> Value {
    let region = match name.as_str() {
        Some(n) => profile_region(profiles, n),
        None => Value::Null,
    };
    let mut text = py_str(&region_label(&region));
    if profile_needs_suffix(profiles, name) {
        text += &format!("·{}", py_str(name));
    }
    if let Value::Number(n) = count {
        if n.as_f64().map(|f| f > 1.0).unwrap_or(false) {
            text += &format!("（{} 个区）", n);
        }
    }
    json!(text)
}

fn web_config_constants() -> Value {
    json!({
        "host": "127.0.0.1",
        "port": 9527,
        "lockout_threshold": 5,
        "lockout_base_minutes": 1,
        "lockout_max_minutes": 30,
        "session_hours": 12,
        "remember_days": 30,
        "cookie_name": "mbot_session",
        "default_region": DEFAULT_REGION,
        "placeholder": PLACEHOLDER,
        "legacy_regions": {
            "ACCOUNT2": "us-sanjose-1",
            "ACCOUNT3": "us-chicago-1",
        },
        "region_labels": {
            "ap-singapore-1": "新加坡",
            "ap-seoul-1": "首尔",
            "us-sanjose-1": "圣何塞",
            "us-chicago-1": "芝加哥",
        },
    })
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    let result = match op {
        "env_defaults" => env_defaults(&f("env")),
        "read_secret" => read_secret(&f("lines")),
        "persist_secret" => {
            persist_secret(&f("lines"), &f("secret"), &f("exists"))
        }
        "resolve_compartment" => resolve_compartment(
            &f("name"), &f("file_profiles"), &f("env_value")),
        "env_compartments" => env_compartments(&f("lines")),
        "env_compartments_fallback" => env_compartments_fallback(&f("env")),
        "effective_default_profile" => effective_default_profile(&f("profiles")),
        "build_profiles" => {
            build_profiles(&f("file_profiles"), &f("env_compartments"))
        }
        "profile_config" => {
            profile_config(&f("profiles"), &f("profile"), &f("default"))
        }
        "region_label" => region_label(&f("region")),
        "profile_needs_suffix" => {
            json!(profile_needs_suffix(&f("profiles"), &f("name")))
        }
        "profile_display_name" => {
            profile_display_name(&f("profiles"), &f("name"), &f("count"))
        }
        "web_config_constants" => web_config_constants(),
        _ => return None,
    };
    Some(result)
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (code, out) = match serde_json::from_str::<Value>(&raw) {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if field(&v, "schema_version") != json!(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = field(&v, "op");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match op.as_str().and_then(|o| dispatch(o, &input)) {
                        Some(r) => (0, json!({"ok": true, "result": r})),
                        None => (1, json!({"ok": false,
                                           "error": {"code": "unknown_op"}})),
                    }
                }
            }
        }
    };
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn env_switches() {
        let d = dispatch("env_defaults", &json!({"env": {}})).unwrap();
        assert_eq!(d["admin_user"], json!("admin"));
        assert_eq!(d["csrf_enabled"], json!(true));
        assert_eq!(d["captcha_enabled"], json!(false));
        assert_eq!(d["trusted_proxies"], json!(["127.0.0.1", "::1"]));
        let d = dispatch("env_defaults", &json!({"env": {
            "MBOT_CSRF_ENABLED": "0", "MBOT_CAPTCHA_ENABLED": "1",
            "MBOT_MATOMO_URL": "https://example.invalid/matomo",
            "MBOT_PANEL_URL": "https://example.invalid/panel///"}})).unwrap();
        assert_eq!(d["csrf_enabled"], json!(false));
        assert_eq!(d["captcha_enabled"], json!(true));
        assert_eq!(d["matomo_url"],
                   json!("https://example.invalid/matomo/"));
        assert_eq!(d["panel_url"], json!("https://example.invalid/panel"));
    }

    #[test]
    fn secret_lines() {
        assert_eq!(dispatch("read_secret", &json!({"lines": [
            "MBOT_WEB_SECRET=", "MBOT_WEB_SECRET='fake-secret'"]})).unwrap(),
            json!("fake-secret"));
        assert_eq!(dispatch("read_secret",
                            &json!({"lines": ["MBOT_WEB_SECRET"]})).unwrap(),
                   json!(""));
        // Non-empty existing secret: persist refuses, lines unchanged.
        let lines = json!(["MBOT_WEB_SECRET=fake-old"]);
        assert_eq!(dispatch("persist_secret", &json!({
            "lines": lines.clone(), "secret": "fake-new",
            "exists": true})).unwrap(), json!([false, lines]));
        assert_eq!(dispatch("persist_secret", &json!({
            "lines": ["MBOT_WEB_SECRET=", "MBOT_WEB_SECRET="],
            "secret": "fake-new", "exists": true})).unwrap(),
            json!([true, ["MBOT_WEB_SECRET=fake-new"]]));
    }

    #[test]
    fn profiles_build() {
        // Placeholder env DEFAULT alone: falls back to synthetic DEFAULT.
        let built = dispatch("build_profiles", &json!({
            "file_profiles": {},
            "env_compartments": {"DEFAULT": PLACEHOLDER}})).unwrap();
        assert_eq!(built["DEFAULT"]["compartment_id"], json!(PLACEHOLDER));
        // Legacy region for ACCOUNT2 from env.
        let built = dispatch("build_profiles", &json!({
            "file_profiles": {},
            "env_compartments": {"ACCOUNT2": "comp-fake-2"}})).unwrap();
        assert_eq!(built["ACCOUNT2"]["region"], json!("us-sanjose-1"));
        assert_eq!(dispatch("effective_default_profile", &json!({
            "profiles": {"prof-b": {"region": "us-chicago-1"},
                         "prof-a": {"region": "ap-singapore-1"}}})).unwrap(),
            json!("prof-a"));
        assert_eq!(dispatch("profile_config", &json!({
            "profiles": {"prof-a": {"region": "ap-singapore-1"}},
            "profile": "prof-z", "default": "prof-a"})).unwrap(),
            json!([false, "未知 profile：prof-z（已配置：prof-a）"]));
    }

    #[test]
    fn labels_and_display() {
        assert_eq!(dispatch("region_label",
                            &json!({"region": "ap-seoul-1"})).unwrap(),
                   json!("首尔"));
        let profiles = json!({
            "prof-a": {"region": "ap-singapore-1"},
            "prof-b": {"region": "ap-singapore-1"}});
        assert_eq!(dispatch("profile_needs_suffix", &json!({
            "profiles": profiles.clone(), "name": "prof-a"})).unwrap(),
            json!(false));
        assert_eq!(dispatch("profile_display_name", &json!({
            "profiles": profiles, "name": "prof-b", "count": 2})).unwrap(),
            json!("新加坡·prof-b（2 个区）"));
        assert_eq!(dispatch("env_compartments",
                            &json!({"lines": null})).unwrap(),
                   Value::Null);
    }
}
