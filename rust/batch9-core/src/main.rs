//! M.Bot batch9 pure logic: task_store + _secure_io (VERSION 3.42 mirror).
//! stdin one JSON envelope {schema_version:1, op, input}; stdout one JSON.
//! No network/file/env/time. Errors: nonzero exit, ok=false.
use serde_json::{json, Map, Value};
use std::io::Read;

fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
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
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e16 { format!("{f:.1}") } else { format!("{f}") }
            } else { n.to_string() }
        }
        other => other.to_string(),
    }
}

// ---- redact: three passes mirroring Python regexes ----
fn redact_ocid(text: &str) -> String {
    let mut out = String::new();
    let mut rest = text;
    while let Some(pos) = rest.find("ocid1.") {
        let after = &rest[pos + 6..];
        let len = after.chars().take_while(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
            .map(|c| c.len_utf8()).sum::<usize>();
        if len == 0 {
            out.push_str(&rest[..pos + 6]);
            rest = after;
            continue;
        }
        let m = &rest[pos..pos + 6 + len];
        out.push_str(&rest[..pos]);
        out.push_str("ocid1.…");
        out.push_str(&m[m.len().saturating_sub(4)..]);
        rest = &rest[pos + 6 + len..];
    }
    out.push_str(rest);
    out
}
fn redact_ipv4(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        // try \d+\.\d+\.\d+\.\d+ at i (greedy digits)
        let mut j = i;
        let mut groups = 0;
        loop {
            let start = j;
            while j < chars.len() && chars[j].is_ascii_digit() { j += 1; }
            if j == start { break; }
            groups += 1;
            if groups == 4 { break; }
            if j < chars.len() && chars[j] == '.' { j += 1; } else { break; }
        }
        if groups == 4 {
            out.push_str("203.0.113.x");
            i = j;
        } else {
            out.push(chars[i]);
            i += 1;
        }
    }
    out
}
const KV_KEYS: [&str; 8] = ["api_key", "api-key", "apikey", "password", "passwd", "secret", "bearer", "token"];
fn redact_kv(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let lower: String = text.to_lowercase();
    let lchars: Vec<char> = lower.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        // No word boundary before key (original): my_token=/xtoken= hit token= part.
        let mut matched = false;
        {
            for key in KV_KEYS {
                let klen = key.chars().count();
                if i + klen <= lchars.len()
                    && lchars[i..i + klen].iter().collect::<String>() == key
                {
                    let mut j = i + klen;
                    while j < chars.len() && chars[j].is_whitespace() { j += 1; }
                    if j < chars.len() && (chars[j] == ':' || chars[j] == '=') {
                        j += 1;
                        while j < chars.len() && chars[j].is_whitespace() { j += 1; }
                        if j < chars.len() && (chars[j] == '"' || chars[j] == '\'') { j += 1; }
                        let vstart = j;
                        while j < chars.len()
                            && !chars[j].is_whitespace()
                            && !matches!(chars[j], '"' | '\'' | ',' | '}' | ']')
                        { j += 1; }
                        if j > vstart {
                            out.extend(&chars[i..vstart]);
                            out.push_str("[已脱敏]");
                            i = j;
                            matched = true;
                        }
                    }
                    break;
                }
            }
        }
        if !matched {
            out.push(chars[i]);
            i += 1;
        }
    }
    out
}
fn redact(text: &Value) -> Value {
    if !truthy(Some(text)) {
        return text.clone();
    }
    let t = py_str(text);
    json!(redact_kv(&redact_ipv4(&redact_ocid(&t))))
}

fn normalize(record: &Value, now: &Value) -> Value {
    let mut rec = obj(record);
    let defaults: Vec<(&str, Value)> = vec![
        ("kind", json!("?")), ("status", json!("cancelled")), ("detail", json!("")),
        ("label", Value::Null), ("logs", json!([])), ("result", Value::Null),
        ("created_at", now.clone()), ("origin", json!("web")),
        ("cancel_requested", json!(false)),
    ];
    for (k, v) in defaults {
        rec.entry(k.to_string()).or_insert(v);
    }
    Value::Object(rec)
}
fn public_record(record: &Value) -> Value {
    if !truthy(Some(record)) || !record.is_object() {
        return record.clone();
    }
    let mut out = obj(record);
    out.remove("grab_spec");
    if let Some(Value::String(d)) = out.get("detail").cloned() {
        out.insert("detail".into(), redact(&json!(d)));
    }
    if let Some(Value::Array(logs)) = out.get("logs").cloned() {
        let red: Vec<Value> = logs.iter().map(|x| redact(&json!(py_str(x)))).collect();
        out.insert("logs".into(), Value::Array(red));
    }
    Value::Object(out)
}
fn grab_to(result: &Value) -> Value {
    let r = obj(result);
    json!({
        "instance_id": r.get("instance_id").cloned().unwrap_or(Value::Null),
        "attempts": r.get("attempts").cloned().unwrap_or(Value::Null),
        "releases": r.get("releases").cloned().unwrap_or(Value::Null),
        "elapsed_seconds": r.get("elapsed_seconds").cloned().unwrap_or(Value::Null),
        "cpu_model": r.get("cpu_model").cloned().unwrap_or(Value::Null),
    })
}
fn grab_from(data: &Value) -> Value {
    let d = obj(data);
    let pick = |k: &str, def: Value| {
        let v = d.get(k);
        if truthy(v) { v.unwrap().clone() } else { def }
    };
    json!({
        "instance_id": pick("instance_id", json!("")),
        "attempts": pick("attempts", json!(0)),
        "releases": pick("releases", json!(0)),
        "elapsed_seconds": pick("elapsed_seconds", json!(0.0)),
        "cpu_model": d.get("cpu_model").cloned().unwrap_or(Value::Null),
    })
}

fn err(code: &str, msg: &str) -> (String, i32) {
    (json!({"schema_version":1,"ok":false,"error":{"code":code,"message":msg}}).to_string(), 1)
}
fn run(raw: &str) -> (String, i32) {
    let v: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(_) => return err("bad_json", "invalid json"),
    };
    if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = v.get("op").and_then(|x| x.as_str()).unwrap_or("");
    let inp = v.get("input").cloned().unwrap_or(json!({}));
    if !inp.is_object() {
        return err("bad_input", "input must be object");
    }
    let g = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    let result = match op {
        "redact_sensitive_text" => redact(&g("text")),
        "normalize" => normalize(&g("record"), &g("now")),
        "public_record" => public_record(&g("record")),
        "grab_success_to_dict" => grab_to(&g("result")),
        "grab_success_from_dict" => grab_from(&g("data")),
        "stamp" => json!(format!("[{}] {}", py_str(&g("time_text")), py_str(&g("message")))),
        _ => return err("unknown_op", op),
    };
    (json!({"schema_version":1,"ok":true,"result":result}).to_string(), 0)
}
fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        let (out, code) = err("internal", "stdin read failed");
        println!("{out}");
        std::process::exit(code);
    }
    if raw.len() > 1_048_576 {
        let (out, code) = err("bad_input", "stdin exceeds 1MiB");
        println!("{out}");
        std::process::exit(code);
    }
    let (out, code) = run(&raw);
    println!("{out}");
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn redact_order() {
        assert_eq!(redact(&json!("token=ocid1.instance.oc1.x.fake1234")), json!("token=[已脱敏]"));
        assert_eq!(redact(&json!("ip 198.51.100.2")), json!("ip 203.0.113.x"));
        assert_eq!(redact(&json!("my_token=fake")), json!("my_token=[已脱敏]"));
        assert_eq!(redact(&json!("xtoken=fake")), json!("xtoken=[已脱敏]"));
    }
    #[test]
    fn normalize_falsy_kept() {
        let r = normalize(&json!({"kind":""}), &json!(9));
        assert_eq!(r["kind"], json!(""));
        assert_eq!(r["status"], json!("cancelled"));
    }
    #[test]
    fn public_strips_grab_spec() {
        let r = public_record(&json!({"grab_spec":1,"detail":"token=fake"}));
        assert!(r.get("grab_spec").is_none());
        assert_eq!(r["detail"], json!("token=[已脱敏]"));
    }
    #[test]
    fn envelope_errors() {
        assert_eq!(run("nope").1, 1);
        assert!(run(r#"{"schema_version":2,"op":"x","input":{}}"#).0.contains("bad_schema_version"));
        assert!(run(r#"{"schema_version":1,"op":"nope","input":{}}"#).0.contains("unknown_op"));
    }
}
