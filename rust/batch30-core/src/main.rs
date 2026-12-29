//! batch30 pure logic: oci/email (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const SENDER_FIELDS: &[&str] = &["id", "email-address", "lifecycle-state",
    "time-created"];
const DOMAIN_FIELDS: &[&str] = &["id", "name", "description",
    "lifecycle-state", "domain-verification-status", "is-spf",
    "active-dkim-id", "time-created"];
const DKIM_FIELDS: &[&str] = &["id", "name", "email-domain-id",
    "lifecycle-state", "lifecycle-details", "dns-subdomain-name",
    "cname-record-value", "txt-record-value", "key-length", "is-imported",
    "time-created"];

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
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        other => other.to_string(),
    }
}

fn extract_list(result: &Value) -> Value {
    match result {
        Value::Object(_) => match get(result, "data") {
            Some(Value::Array(_)) => get(result, "data").unwrap().clone(),
            _ => json!([]),
        },
        Value::Array(_) => result.clone(),
        _ => json!([]),
    }
}

fn is_valid_email(email: &Value) -> Value {
    let s = match email.as_str() {
        Some(s) => s.trim(),
        None => return json!(false),
    };
    // [^@\s]+@[^@\s]+\.[^@\s]+ fullmatch
    if s.chars().any(|c| c.is_whitespace()) {
        return json!(false);
    }
    let parts: Vec<&str> = s.split('@').collect();
    if parts.len() != 2 || parts[0].is_empty() || parts[1].is_empty() {
        return json!(false);
    }
    let host = parts[1];
    let ok = host.match_indices('.').any(|(i, _)| {
        i > 0 && i + 1 < host.len()
    });
    json!(ok)
}

fn is_valid_domain(name: &Value) -> Value {
    let s = match name.as_str() {
        Some(s) => s.trim(),
        None => return json!(false),
    };
    if s.is_empty() || s.chars().count() > 253 {
        return json!(false);
    }
    let labels: Vec<&str> = s.split('.').collect();
    if labels.len() < 2 {
        return json!(false);
    }
    let ok = labels.iter().all(|l| {
        let n = l.chars().count();
        (1..=63).contains(&n)
            && l.chars().next().map_or(false, |c| c.is_ascii_alphanumeric())
            && l.chars().last().map_or(false, |c| c.is_ascii_alphanumeric())
            && l.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
    });
    json!(ok)
}

fn simplify(item: &Value, fields: &[&str]) -> Value {
    let mut out = Map::new();
    for f in fields {
        out.insert(f.to_string(), field(item, f));
    }
    Value::Object(out)
}

fn dkim_items(dkims: &Value) -> Vec<Value> {
    match dkims.as_array() {
        Some(a) => a.iter().filter(|d| d.is_object()).cloned().collect(),
        None => Vec::new(),
    }
}
fn state_upper(item: &Value) -> String {
    let v = field(item, "lifecycle-state");
    if v.is_null() { String::new() } else { py_str(&v).to_uppercase() }
}

fn active_dkim(domain: &Value, dkims: &Value) -> Value {
    let items = dkim_items(dkims);
    let active_id = field(domain, "active-dkim-id");
    if truthy(&active_id) {
        for d in &items {
            if field(d, "id") == active_id {
                return d.clone();
            }
        }
    }
    for d in &items {
        if state_upper(d) == "ACTIVE" {
            return d.clone();
        }
    }
    Value::Null
}

fn dns_records(domain_name: &Value, dkim: &Value) -> Value {
    let domain = match domain_name.as_str() {
        Some(s) => s.trim().trim_end_matches('.').to_string(),
        None => String::new(),
    };
    let sub = field(dkim, "dns-subdomain-name");
    let cname = field(dkim, "cname-record-value");
    let txt = field(dkim, "txt-record-value");
    let mut records: Vec<Value> = Vec::new();
    if truthy(&sub) && truthy(&cname) {
        records.push(json!({"type": "CNAME",
            "name": format!("{}.{}", py_str(&sub), domain),
            "content": cname, "purpose": "dkim", "required": true}));
    }
    if truthy(&sub) && truthy(&txt) {
        records.push(json!({"type": "TXT",
            "name": format!("{}.{}", py_str(&sub), domain),
            "content": txt, "purpose": "dkim-txt", "required": true}));
    }
    if !domain.is_empty() {
        records.push(json!({"type": "TXT", "name": domain,
            "content": "v=spf1 include:rp.oracleemaildelivery.com -all",
            "purpose": "spf", "required": true}));
        records.push(json!({"type": "TXT",
            "name": format!("_dmarc.{}", domain),
            "content": format!(
                "v=DMARC1; p=none; rua=mailto:postmaster@{}", domain),
            "purpose": "dmarc", "required": false}));
    }
    Value::Array(records)
}

fn smtp_host(region: &Value) -> Value {
    match region.as_str() {
        Some(s) if !s.is_empty() => json!([true,
            format!("smtp.email.{}.oci.oraclecloud.com", s.trim())]),
        _ => json!([false, "region 不能为空"]),
    }
}

fn ensure_dkim_decision(domain_state: &Value, dkims: &Value) -> Value {
    let state = if domain_state.is_null() { String::new() }
        else { py_str(domain_state).to_uppercase() };
    if state != "ACTIVE" {
        return json!([false,
            format!("域名还在创建中（状态：{}），请稍后再试", state)]);
    }
    let items = dkim_items(dkims);
    for d in &items {
        if state_upper(d) == "ACTIVE" {
            return json!([true, d, false]);
        }
    }
    if let Some(first) = items.first() {
        return json!([true, first, false]);
    }
    json!([true, Value::Null, true])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "extract_list" => extract_list(&field(inp, "result")),
        "is_valid_email" => is_valid_email(&field(inp, "email")),
        "is_valid_domain" => is_valid_domain(&field(inp, "name")),
        "simplify_sender" => simplify(&field(inp, "item"), SENDER_FIELDS),
        "simplify_domain" => simplify(&field(inp, "item"), DOMAIN_FIELDS),
        "simplify_dkim" => simplify(&field(inp, "item"), DKIM_FIELDS),
        "active_dkim" => active_dkim(&field(inp, "domain"),
                                     &field(inp, "dkims")),
        "dns_records" => dns_records(&field(inp, "domain_name"),
                                     &field(inp, "dkim")),
        "smtp_host" => smtp_host(&field(inp, "region")),
        "ensure_dkim_decision" => ensure_dkim_decision(
            &field(inp, "domain_state"), &field(inp, "dkims")),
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
        Ok(v) => {
            if get(&v, "schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match dispatch(op, &input) {
                        Some(r) => (0, json!({"schema_version": 1, "op": op, "ok": true, "result": r})),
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
    fn email_domain() {
        assert_eq!(is_valid_email(&json!("a@example.com")), json!(true));
        assert_eq!(is_valid_email(&json!("a@example")), json!(false));
        assert_eq!(is_valid_email(&json!("a b@example.com")), json!(false));
        assert_eq!(is_valid_domain(&json!("mail.example.com")),
                   json!(true));
        assert_eq!(is_valid_domain(&json!("-bad.example.com")),
                   json!(false));
        assert_eq!(is_valid_domain(&json!("example")), json!(false));
    }
    #[test]
    fn extract_and_simplify() {
        assert_eq!(extract_list(&json!({"data": [1]})), json!([1]));
        assert_eq!(extract_list(&json!({"data": "x"})), json!([]));
        assert_eq!(extract_list(&json!([2])), json!([2]));
        let s = simplify(&json!({"id": "s1", "extra": 1}), SENDER_FIELDS);
        assert_eq!(s["id"], json!("s1"));
        assert_eq!(s["email-address"], Value::Null);
    }
    #[test]
    fn dkim_and_dns() {
        let dkims = json!([{"id": "d1", "lifecycle-state": "CREATING"},
                           {"id": "d2", "lifecycle-state": "ACTIVE"}]);
        assert_eq!(active_dkim(&json!({}), &dkims)["id"], json!("d2"));
        assert_eq!(active_dkim(&json!({"active-dkim-id": "d1"}),
                               &dkims)["id"], json!("d1"));
        let recs = dns_records(&json!("example.com."),
            &json!({"dns-subdomain-name": "sel",
                    "cname-record-value": "sel.example.net"}));
        assert_eq!(recs.as_array().unwrap().len(), 3);
        assert_eq!(recs[0]["name"], json!("sel.example.com"));
    }
    #[test]
    fn smtp_and_ensure() {
        assert_eq!(smtp_host(&json!("ap-singapore-1"))[1],
            json!("smtp.email.ap-singapore-1.oci.oraclecloud.com"));
        assert_eq!(smtp_host(&Value::Null)[0], json!(false));
        assert_eq!(ensure_dkim_decision(&json!("CREATING"),
            &json!([]))[0], json!(false));
        assert_eq!(ensure_dkim_decision(&json!("ACTIVE"),
            &json!([])), json!([true, Value::Null, true]));
    }
}
