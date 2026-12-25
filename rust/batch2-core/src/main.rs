//! Batch2 pure logic core (ipv6 + bind_domain + daily_report), VERSION 3.42.
//! Mirrors batch2_pure_spec.py. stdin/stdout JSON envelope only; no network,
//! file, environment or system-time access. Shadow pool: not wired to
//! execution, Python remains the fallback on any failure.
use serde_json::{json, Map, Value};
use std::io::Read;

const DAILY_REPORT_TEXT_LIMIT: usize = 8000;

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

/// (value or "") as &str: falsy -> "", string -> itself, else bad_input
/// (Python would raise AttributeError on .strip()).
fn or_empty_str<'a>(v: Option<&'a Value>) -> Result<&'a str, String> {
    match v {
        None | Some(Value::Null) => Ok(""),
        Some(Value::String(s)) => Ok(s),
        Some(other) if !truthy(other) => Ok(""),
        Some(_) => Err("expected string or empty".into()),
    }
}

fn parse_sysctl_disabled(output: Option<&Value>) -> Result<Value, String> {
    Ok(json!(or_empty_str(output)?.trim() == "1"))
}

fn is_ws(c: char) -> bool {
    c.is_whitespace()
}

/// Regex: inet6\s+([0-9a-fA-F:]+)/\d+\s+scope\s+global (search).
fn parse_global_ipv6(output: Option<&Value>) -> Result<Value, String> {
    let text = or_empty_str(output)?;
    let chars: Vec<char> = text.chars().collect();
    let needle: Vec<char> = "inet6".chars().collect();
    let mut i = 0;
    while i + needle.len() <= chars.len() {
        if chars[i..i + needle.len()] == needle[..] {
            if let Some(addr) = match_global(&chars, i + needle.len()) {
                return Ok(json!(addr));
            }
        }
        i += 1;
    }
    Ok(Value::Null)
}

fn skip_ws(chars: &[char], mut i: usize) -> Option<usize> {
    let start = i;
    while i < chars.len() && is_ws(chars[i]) {
        i += 1;
    }
    if i == start {
        None
    } else {
        Some(i)
    }
}

fn match_lit(chars: &[char], i: usize, lit: &str) -> Option<usize> {
    let l: Vec<char> = lit.chars().collect();
    if i + l.len() <= chars.len() && chars[i..i + l.len()] == l[..] {
        Some(i + l.len())
    } else {
        None
    }
}

fn match_global(chars: &[char], start: usize) -> Option<String> {
    let mut i = skip_ws(chars, start)?;
    let addr_start = i;
    while i < chars.len() && (chars[i].is_ascii_hexdigit() || chars[i] == ':') {
        i += 1;
    }
    if i == addr_start {
        return None;
    }
    let addr: String = chars[addr_start..i].iter().collect();
    i = match_lit(chars, i, "/")?;
    let digits_start = i;
    while i < chars.len() && chars[i].is_ascii_digit() {
        i += 1;
    }
    if i == digits_start {
        return None;
    }
    i = skip_ws(chars, i)?;
    i = match_lit(chars, i, "scope")?;
    i = skip_ws(chars, i)?;
    match_lit(chars, i, "global")?;
    Some(addr)
}

fn valid_label(label: &str) -> bool {
    let b = label.as_bytes();
    if b.is_empty() || b.len() > 63 {
        return false;
    }
    let alnum = |c: u8| c.is_ascii_lowercase() || c.is_ascii_digit();
    if !alnum(b[0]) || !alnum(b[b.len() - 1]) {
        return false;
    }
    b.iter().all(|&c| alnum(c) || c == b'-')
}

fn validate_subdomain(text: Option<&Value>) -> Result<Value, String> {
    let raw = or_empty_str(text)?;
    let sub = raw.trim().to_lowercase();
    let sub = sub.trim_end_matches('.');
    if sub == "@" {
        return Ok(json!([true, "@"]));
    }
    if sub.is_empty() || sub.chars().count() > 253 {
        return Ok(json!([false, null]));
    }
    // Labels are ASCII-only by regex, so Python's idna encode cannot fail
    // for anything that passes the label check.
    for label in sub.split('.') {
        if !valid_label(label) {
            return Ok(json!([false, null]));
        }
    }
    Ok(json!([true, sub]))
}

fn req_str<'a>(v: Option<&'a Value>, field: &str) -> Result<&'a str, String> {
    match v {
        Some(Value::String(s)) => Ok(s),
        _ => Err(format!("field {field} must be a string")),
    }
}

fn build_fqdn(inp: &Map<String, Value>) -> Result<Value, String> {
    let sub = req_str(inp.get("subdomain"), "subdomain")?;
    let zone = req_str(inp.get("zone_name"), "zone_name")?;
    if sub == "@" {
        Ok(json!(zone))
    } else {
        Ok(json!(format!("{sub}.{zone}")))
    }
}

fn or_chain<'a>(inst: &'a Map<String, Value>, keys: &[&str]) -> Option<&'a Value> {
    for k in keys {
        if let Some(v) = inst.get(*k) {
            if truthy(v) {
                return Some(v);
            }
        }
    }
    None
}

fn normalize_instance(inst: Option<&Value>) -> Result<Value, String> {
    let empty = Map::new();
    let inst = match inst {
        None | Some(Value::Null) => &empty,
        Some(Value::Object(o)) => o,
        Some(other) if !truthy(other) => &empty,
        Some(_) => return Err("inst must be an object or empty".into()),
    };
    let id = inst.get("id").cloned().unwrap_or(Value::Null);
    let name = or_chain(inst, &["name", "display-name", "id"])
        .cloned()
        .unwrap_or(Value::Null);
    let public_ip = or_chain(inst, &["public_ip", "publicIp", "public-ip"])
        .cloned()
        .unwrap_or(Value::Null);
    let state = or_chain(inst, &["state", "lifecycle-state"])
        .cloned()
        .unwrap_or_else(|| json!(""));
    Ok(json!({"id": id, "name": name, "public_ip": public_ip, "state": state}))
}

/// Python int(value): bool->1/0, float truncates, numeric string parses.
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(i)
            } else if let Some(u) = n.as_u64() {
                i64::try_from(u).ok()
            } else {
                let f = n.as_f64()?;
                if f.is_finite() && f.abs() < 9.223_372_036_854_776e18 {
                    Some(f as i64)
                } else {
                    None
                }
            }
        }
        Value::String(s) => {
            let t = s.trim().replace('_', "");
            if t.is_empty() {
                return None;
            }
            t.parse::<i64>().ok()
        }
        _ => None,
    }
}

fn clean_chat_id(v: Option<&Value>) -> Value {
    match v.and_then(py_int) {
        Some(0) | None => Value::Null,
        Some(n) => json!(n),
    }
}

fn clean_text(v: Option<&Value>) -> Value {
    match v {
        Some(Value::String(s)) => {
            let t = s.trim();
            if t.is_empty() {
                Value::Null
            } else {
                json!(t.chars().take(DAILY_REPORT_TEXT_LIMIT).collect::<String>())
            }
        }
        _ => Value::Null,
    }
}

fn default_daily_report() -> Value {
    json!({
        "on": false, "chat_id": null, "profile": null, "updated_at": null,
        "last_sent_at": null, "last_report": null, "last_report_at": null,
        "last_preview": null, "last_preview_at": null, "last_error": null,
        "last_error_at": null
    })
}

fn keep_str(v: Option<&Value>) -> Value {
    match v {
        Some(Value::String(s)) if !s.is_empty() => json!(s),
        _ => Value::Null,
    }
}

fn normalize_daily_report(raw: Option<&Value>) -> Value {
    let raw = match raw {
        Some(Value::Object(o)) => o,
        _ => return default_daily_report(),
    };
    json!({
        "on": raw.get("on").map(truthy).unwrap_or(false),
        "chat_id": clean_chat_id(raw.get("chat_id")),
        "profile": keep_str(raw.get("profile")),
        "updated_at": keep_str(raw.get("updated_at")),
        "last_sent_at": keep_str(raw.get("last_sent_at")),
        "last_report": clean_text(raw.get("last_report")),
        "last_report_at": keep_str(raw.get("last_report_at")),
        "last_preview": clean_text(raw.get("last_preview")),
        "last_preview_at": keep_str(raw.get("last_preview_at")),
        "last_error": clean_text(raw.get("last_error")),
        "last_error_at": keep_str(raw.get("last_error_at"))
    })
}

fn build_daily_report_text(inp: &Map<String, Value>) -> Result<Value, String> {
    let quota = req_str(inp.get("quota_text"), "quota_text")?;
    let usage = req_str(inp.get("usage_text"), "usage_text")?;
    Ok(json!(format!("📰 每日报告\n\n{quota}\n\n{usage}")))
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Result<Value, (String, String)> {
    let bad = |e: String| ("bad_input".to_string(), e);
    match op {
        "parse_sysctl_disabled" => parse_sysctl_disabled(inp.get("output")).map_err(bad),
        "parse_global_ipv6" => parse_global_ipv6(inp.get("output")).map_err(bad),
        "validate_subdomain" => validate_subdomain(inp.get("text")).map_err(bad),
        "build_fqdn" => build_fqdn(inp).map_err(bad),
        "normalize_instance" => normalize_instance(inp.get("inst")).map_err(bad),
        "clean_chat_id" => Ok(clean_chat_id(inp.get("value"))),
        "clean_text" => Ok(clean_text(inp.get("value"))),
        "default_daily_report" => Ok(default_daily_report()),
        "normalize_daily_report" => Ok(normalize_daily_report(inp.get("raw"))),
        "build_daily_report_text" => build_daily_report_text(inp).map_err(bad),
        _ => Err(("unknown_op".into(), format!("unknown op: {op}"))),
    }
}

fn run(input: &str) -> (Value, i32) {
    let err = |code: &str, msg: String| {
        (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": code, "message": msg}}),
            1,
        )
    };
    let req: Value = match serde_json::from_str(input) {
        Ok(v) => v,
        Err(e) => return err("bad_json", e.to_string()),
    };
    if req.get("schema_version").and_then(Value::as_i64) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1".into());
    }
    let op = match req.get("op").and_then(Value::as_str) {
        Some(o) => o.to_string(),
        None => return err("bad_input", "op must be a string".into()),
    };
    let empty = Map::new();
    let inp = match req.get("input") {
        None | Some(Value::Null) => &empty,
        Some(Value::Object(o)) => o,
        Some(_) => return err("bad_input", "input must be an object".into()),
    };
    match dispatch(&op, inp) {
        Ok(result) => (json!({"schema_version": 1, "ok": true, "result": result}), 0),
        Err((code, msg)) => err(&code, msg),
    }
}

fn main() {
    let mut input = String::new();
    let (out, code) = match std::io::Read::take(std::io::stdin(), 1_048_577)
        .read_to_string(&mut input)
    {
        Ok(_) if input.len() > 1_048_576 => (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "bad_input",
                             "message": "stdin exceeds 1MiB"}}),
            1,
        ),
        Ok(_) => run(&input),
        Err(e) => (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "internal", "message": e.to_string()}}),
            1,
        ),
    };
    println!("{out}");
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sysctl_and_ipv6() {
        assert_eq!(parse_sysctl_disabled(Some(&json!(" 1\n"))).unwrap(), json!(true));
        assert_eq!(parse_sysctl_disabled(None).unwrap(), json!(false));
        assert_eq!(
            parse_global_ipv6(Some(&json!("inet6 fe80::1/64 scope link\ninet6 2001:db8::1/64 scope global"))).unwrap(),
            json!("2001:db8::1")
        );
        assert_eq!(parse_global_ipv6(Some(&json!("none"))).unwrap(), Value::Null);
    }

    #[test]
    fn subdomain_and_fqdn() {
        assert_eq!(validate_subdomain(Some(&json!("@"))).unwrap(), json!([true, "@"]));
        assert_eq!(validate_subdomain(Some(&json!("WWW."))).unwrap(), json!([true, "www"]));
        assert_eq!(validate_subdomain(Some(&json!("-bad"))).unwrap(), json!([false, null]));
        let mut inp = Map::new();
        inp.insert("subdomain".into(), json!("@"));
        inp.insert("zone_name".into(), json!("example.com"));
        assert_eq!(build_fqdn(&inp).unwrap(), json!("example.com"));
    }

    #[test]
    fn instance_and_chat_id() {
        let inst = json!({"id": "i1", "display-name": "db", "publicIp": "203.0.113.2"});
        let out = normalize_instance(Some(&inst)).unwrap();
        assert_eq!(out["name"], json!("db"));
        assert_eq!(out["state"], json!(""));
        assert_eq!(clean_chat_id(Some(&json!(true))), json!(1));
        assert_eq!(clean_chat_id(Some(&json!(0))), Value::Null);
        assert_eq!(clean_chat_id(Some(&json!(" 42 "))), json!(42));
        assert_eq!(clean_chat_id(Some(&json!(3.9))), json!(3));
    }

    #[test]
    fn daily_report() {
        assert_eq!(normalize_daily_report(Some(&json!("x"))), default_daily_report());
        let out = normalize_daily_report(Some(&json!({"on": 1, "chat_id": "7", "profile": "", "last_error": " boom "})));
        assert_eq!(out["on"], json!(true));
        assert_eq!(out["chat_id"], json!(7));
        assert_eq!(out["profile"], Value::Null);
        assert_eq!(out["last_error"], json!("boom"));
        let mut inp = Map::new();
        inp.insert("quota_text".into(), json!("q"));
        inp.insert("usage_text".into(), json!("u"));
        assert_eq!(build_daily_report_text(&inp).unwrap(), json!("📰 每日报告\n\nq\n\nu"));
    }
}
