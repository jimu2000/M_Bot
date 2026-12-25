//! M.Bot batch7 pure logic core: cf_config + guard_key label (VERSION 3.42).
//! stdin one schema_version=1 JSON envelope, stdout one JSON object.
//! No network/file/env/time. Synthetic fake credentials only in fixtures.
use serde_json::{json, Map, Value};
use std::io::Read;

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}

fn cfg_get<'a>(cfg: Option<&'a Value>, key: &str) -> Option<&'a Value> {
    cfg.and_then(|c| c.as_object()).and_then(|o| o.get(key))
}

fn cf_configured(cfg: Option<&Value>) -> bool {
    truthy(cfg_get(cfg, "api_token"))
        || (truthy(cfg_get(cfg, "api_key")) && truthy(cfg_get(cfg, "email")))
}

fn cf_auth_mode(cfg: Option<&Value>) -> Value {
    if truthy(cfg_get(cfg, "api_token")) {
        json!("token")
    } else if truthy(cfg_get(cfg, "api_key")) && truthy(cfg_get(cfg, "email")) {
        json!("api_key")
    } else {
        Value::Null
    }
}

fn mask_cf_email(email: Option<&Value>) -> String {
    let s = match email {
        Some(Value::String(s)) if !s.is_empty() && s.contains('@') => s,
        _ => return "***".to_string(),
    };
    let (local, domain) = s.split_once('@').unwrap();
    match local.chars().next() {
        Some(c) => format!("{c}***@{domain}"),
        None => format!("***@{domain}"),
    }
}

fn validate_precheck(inp: &Map<String, Value>) -> Value {
    let ok = truthy(inp.get("client_available"))
        && (truthy(inp.get("api_token"))
            || (truthy(inp.get("api_key")) && truthy(inp.get("email"))));
    if ok {
        json!([true, 0, "continue"])
    } else {
        json!([false, 0, "config"])
    }
}

/// Mirror of Python regex:
/// ^\s*(?:export\s+)?(CF_Key|CF_Email)\s*=\s*['"]?([^\s'"]+)['"]?\s*$
fn parse_assign(line: &str) -> Option<(&'static str, String)> {
    let mut rest = line.trim_start();
    if let Some(r) = rest.strip_prefix("export") {
        if r.starts_with(|c: char| c.is_whitespace()) {
            rest = r.trim_start();
        }
    }
    let (name, after) = if let Some(r) = rest.strip_prefix("CF_Key") {
        ("CF_Key", r)
    } else if let Some(r) = rest.strip_prefix("CF_Email") {
        ("CF_Email", r)
    } else {
        return None;
    };
    let after = after.trim_start().strip_prefix('=')?.trim_start();
    let after = after.strip_prefix(['\'', '"']).unwrap_or(after);
    let end = after
        .find(|c: char| c.is_whitespace() || c == '\'' || c == '"')
        .unwrap_or(after.len());
    if end == 0 {
        return None;
    }
    let value = &after[..end];
    let mut tail = &after[end..];
    tail = tail.strip_prefix(['\'', '"']).unwrap_or(tail);
    if !tail.trim().is_empty() {
        return None;
    }
    Some((name, value.to_string()))
}

fn extract_cf_from_script(text: Option<&Value>) -> Value {
    let mut api_key = Value::Null;
    let mut email = Value::Null;
    if let Some(Value::String(s)) = text {
        for line in s.lines() {
            if let Some((name, value)) = parse_assign(line) {
                if name == "CF_Key" {
                    api_key = json!(value);
                } else {
                    email = json!(value);
                }
            }
        }
    }
    json!({"api_key": api_key, "email": email})
}

fn guard_key_label(inp: &Map<String, Value>) -> &'static str {
    let configured = truthy(inp.get("configured"));
    let en = matches!(inp.get("lang"), Some(Value::String(s)) if s == "en");
    match (en, configured) {
        (true, true) => "Guard key: configured (generated locally for this install)",
        (true, false) => "Guard key: not configured",
        (false, true) => "守护密钥：已配置（本机独立生成）",
        (false, false) => "守护密钥：未配置",
    }
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "default_config" => json!({"api_token": "", "api_key": "", "email": ""}),
        "cf_configured" => json!(cf_configured(inp.get("cfg"))),
        "cf_auth_mode" => cf_auth_mode(inp.get("cfg")),
        "mask_cf_email" => json!(mask_cf_email(inp.get("email"))),
        "validate_precheck" => validate_precheck(inp),
        "extract_cf_from_script" => extract_cf_from_script(inp.get("text")),
        "guard_key_label" => json!(guard_key_label(inp)),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!(
        "{}",
        json!({"schema_version": 1, "ok": false,
               "error": {"code": code, "message": msg}})
    );
    std::process::exit(1);
}

fn main() {
    let mut buf = String::new();
    if std::io::stdin().read_to_string(&mut buf).is_err() {
        fail("bad_json", "stdin read failed");
    }
    if buf.len() > 1_048_576 {
        fail("bad_input", "stdin exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(e) => fail("bad_json", &e.to_string()),
    };
    let obj = match req.as_object() {
        Some(o) => o,
        None => fail("bad_input", "request must be object"),
    };
    if obj.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match obj.get("op").and_then(|v| v.as_str()) {
        Some(s) => s.to_string(),
        None => fail("bad_input", "op required"),
    };
    let empty = Map::new();
    let inp = match obj.get("input") {
        None | Some(Value::Null) => &empty,
        Some(Value::Object(m)) => m,
        Some(_) => fail("bad_input", "input must be object"),
    };
    match dispatch(&op, inp) {
        Some(result) => println!(
            "{}",
            json!({"schema_version": 1, "ok": true, "result": result})
        ),
        None => fail("unknown_op", &format!("unknown op {op}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn configured_modes() {
        assert!(cf_configured(Some(&json!({"api_token": "fake"}))));
        assert!(cf_configured(Some(&json!({"api_key": "k", "email": "e"}))));
        assert!(!cf_configured(Some(&json!({"api_key": "k"}))));
        assert_eq!(cf_auth_mode(Some(&json!({"api_key": "k", "email": "e"}))), json!("api_key"));
        assert_eq!(cf_auth_mode(None), Value::Null);
    }

    #[test]
    fn mask_email() {
        assert_eq!(mask_cf_email(Some(&json!("alice@example.com"))), "a***@example.com");
        assert_eq!(mask_cf_email(Some(&json!("@example.com"))), "***@example.com");
        assert_eq!(mask_cf_email(Some(&json!("nope"))), "***");
    }

    #[test]
    fn extract_script() {
        let v = extract_cf_from_script(Some(&json!(
            "export CF_Key='fake-1'\nCF_Key=fake-2\nCF_Email=a@example.com\n"
        )));
        assert_eq!(v, json!({"api_key": "fake-2", "email": "a@example.com"}));
    }

    #[test]
    fn guard_label() {
        let mut m = Map::new();
        m.insert("configured".into(), json!(true));
        m.insert("lang".into(), json!("en"));
        assert!(guard_key_label(&m).starts_with("Guard key: configured"));
        m.insert("lang".into(), json!("zh"));
        assert!(guard_key_label(&m).starts_with("守护密钥"));
    }
}
