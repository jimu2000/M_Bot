//! batch21 pure logic: public_ip_ranges + protected_admins (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::io::Read;

const DEFAULT_MAX_AGE: f64 = 604800.0;
const USER_PREFIX: &str = "ocid1.user.";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn max_age(v: &Value) -> f64 {
    if v.is_null() { DEFAULT_MAX_AGE } else if v.is_number() || v.is_boolean() {
        num(v)
    } else { DEFAULT_MAX_AGE }
}
fn utc_iso(epoch: f64) -> String {
    // civil-from-days (Howard Hinnant algorithm), seconds truncated toward zero
    let secs = epoch as i64;
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z.rem_euclid(146097);
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}+00:00",
            y, m, d, rem / 3600, (rem % 3600) / 60, rem % 60)
}
fn strip(v: &Value) -> String {
    v.as_str().map(|s| s.trim().to_string()).unwrap_or_default()
}
fn valid_user_ocid(v: &Value) -> bool {
    let Some(s0) = v.as_str() else { return false };
    let s = s0.trim();
    s.starts_with(USER_PREFIX) && s.len() > USER_PREFIX.len()
        && !s.chars().any(|c| c.is_whitespace())
}
fn short_ocid(v: &Value) -> String {
    let Some(s0) = v.as_str() else { return "…????".into() };
    if s0.is_empty() { return "…????".into(); }
    let s = s0.trim();
    let chars: Vec<char> = s.chars().collect();
    if chars.len() > 4 {
        format!("…{}", chars[chars.len() - 4..].iter().collect::<String>())
    } else { "…????".into() }
}
fn in_list(list: &Value, s: &str) -> bool {
    list.as_array().map_or(false, |a| a.iter().any(|x| x.as_str() == Some(s)))
}
fn is_protected(ocid: &Value, protected: &Value) -> bool {
    let s = strip(ocid);
    !s.is_empty() && in_list(protected, &s)
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let get = |k: &str| input.get(k).cloned().unwrap_or(Value::Null);
    Some(match op {
        "parse_public_ip_ranges" => {
            let text = get("text");
            match text.as_str().and_then(|t| serde_json::from_str::<Value>(t).ok()) {
                Some(v @ Value::Object(_)) => v,
                _ => Value::Null,
            }
        }
        "extract_segments" => {
            let data = get("data");
            let region = get("region");
            let mut out: BTreeSet<String> = BTreeSet::new();
            if let Some(regions) = data.get("regions").and_then(|r| r.as_array()) {
                for entry in regions {
                    if !entry.is_object() || entry.get("region") != Some(&region) {
                        continue;
                    }
                    if let Some(cidrs) = entry.get("cidrs").and_then(|c| c.as_array()) {
                        for item in cidrs {
                            if !item.is_object() { continue; }
                            let Some(cidr) = item.get("cidr").and_then(|c| c.as_str())
                                else { continue };
                            if cidr.contains(':') { continue; }
                            let tags = item.get("tags").cloned().unwrap_or(Value::Null);
                            let has = if truthy(&tags) {
                                in_list(&tags, "OCI")
                                    || tags.as_str().map_or(false, |t| t.contains("OCI"))
                            } else { false };
                            if has { out.insert(cidr.to_string()); }
                        }
                    }
                    break;
                }
            }
            json!(out.into_iter().collect::<Vec<_>>())
        }
        "cache_status" => {
            if !truthy(&get("has_cache")) || !truthy(&get("parse_ok")) {
                json!(["none", Value::Null])
            } else if num(&get("now")) - num(&get("mtime")) <= max_age(&get("max_age")) {
                json!(["cache", utc_iso(num(&get("mtime")))])
            } else {
                json!(["stale", utc_iso(num(&get("mtime")))])
            }
        }
        "load_decision" => {
            let (has, ok) = (truthy(&get("has_cache")), truthy(&get("parse_ok")));
            if has && ok && num(&get("now")) - num(&get("mtime")) <= max_age(&get("max_age")) {
                json!(["cache", utc_iso(num(&get("mtime")))])
            } else if truthy(&get("fetch_ok")) && truthy(&get("fetched_parse_ok")) {
                json!(["fresh", utc_iso(num(&get("now")))])
            } else if has && ok {
                json!(["stale", utc_iso(num(&get("mtime")))])
            } else {
                json!(["none", Value::Null])
            }
        }
        "is_valid_user_ocid" => json!(valid_user_ocid(&get("ocid"))),
        "short_ocid" => json!(short_ocid(&get("ocid"))),
        "parse_protected_admin_list" => {
            if truthy(&get("file_missing")) {
                json!([Vec::<String>::new(), "missing"])
            } else {
                let data = get("data");
                let raw: Option<Vec<Value>> = if data.is_object() {
                    data.get("ocids").and_then(|o| o.as_array().cloned())
                } else if data.is_array() {
                    data.as_array().cloned()
                } else { None };
                match raw {
                    Some(items) if items.iter().all(valid_user_ocid) => {
                        let set: BTreeSet<String> =
                            items.iter().map(|x| strip(x)).collect();
                        json!([set.into_iter().collect::<Vec<_>>(), "present"])
                    }
                    _ => json!([Vec::<String>::new(), "corrupt"]),
                }
            }
        }
        "bootstrap_allowed" => {
            let status = get("status");
            json!(get("env_value").as_str() == Some("1")
                && status.as_str() != Some("corrupt")
                && (status.as_str() == Some("missing") || !truthy(&get("ocids"))))
        }
        "is_protected_admin" => json!(is_protected(&get("ocid"), &get("protected"))),
        "require_not_protected" => {
            if is_protected(&get("ocid"), &get("protected")) {
                json!([false, format!(
                    "受保护的高级管理员账号（{}）不能在 M_Bot 里修改、删除或增删凭据；请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。",
                    short_ocid(&get("ocid")))])
            } else {
                json!([true, ""])
            }
        }
        "caller_may_manage" => {
            let protected = get("protected");
            let caller = strip(&get("caller"));
            if !protected.is_null() {
                if !truthy(&protected) {
                    json!(truthy(&get("allow_empty")))
                } else {
                    json!(!caller.is_empty() && in_list(&protected, &caller))
                }
            } else if get("status").as_str() == Some("corrupt") {
                json!(false)
            } else if truthy(&get("ocids")) {
                json!(!caller.is_empty() && in_list(&get("ocids"), &caller))
            } else {
                json!(truthy(&get("bootstrap")))
            }
        }
        "filter_protected_users" => {
            let users = get("users");
            let users: Vec<Value> = users.as_array().cloned().unwrap_or_default();
            let protected = get("protected");
            let caller = strip(&get("caller"));
            if !truthy(&protected)
                || (!caller.is_empty() && in_list(&protected, &caller)) {
                json!([users, 0])
            } else {
                let mut visible = Vec::new();
                let mut hidden = 0;
                for u in users {
                    let hit = u.is_object()
                        && u.get("id").map_or(false, |id| {
                            id.as_str().map_or(false, |s| in_list(&protected, s.trim()))
                        });
                    if hit { hidden += 1; } else { visible.push(u); }
                }
                json!([visible, hidden])
            }
        }
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(req) => {
            if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version"}}))
            } else if !req.get("input").map_or(false, |i| i.is_object()) {
                (1, json!({"ok": false, "error": {"code": "bad_input"}}))
            } else {
                let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
                match dispatch(op, req.get("input").unwrap()) {
                    Some(result) => (0, json!({"schema_version": 1, "op": op, "ok": true, "result": result})),
                    None => (1, json!({"ok": false, "error": {"code": "unknown_op"}})),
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
    fn envelope_ops() {
        assert_eq!(dispatch("short_ocid", &json!({"ocid": "ocid1.user.oc1..aaaa1234"})),
                   Some(json!("…1234")));
        assert_eq!(dispatch("nope", &json!({})), None);
    }
    #[test]
    fn iso_epoch() {
        assert_eq!(utc_iso(0.0), "1970-01-01T00:00:00+00:00");
        assert_eq!(utc_iso(1700000000.0), "2023-11-14T22:13:20+00:00");
    }
    #[test]
    fn valid_ocid() {
        assert!(valid_user_ocid(&json!(" ocid1.user.oc1..fake ")));
        assert!(!valid_user_ocid(&json!("ocid1.user.")));
        assert!(!valid_user_ocid(&json!("ocid1.tenancy.oc1..fake")));
    }
    #[test]
    fn cache_boundary() {
        let r = dispatch("cache_status", &json!({
            "has_cache": true, "parse_ok": true, "mtime": 100, "now": 100 + 604800}));
        assert_eq!(r.unwrap()[0], json!("cache"));
    }
}
