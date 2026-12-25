use serde_json::{json, Map, Value};
use std::io::Read;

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
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else { let f = n.as_f64().unwrap_or(0.0);
                   if f.fract() == 0.0 { format!("{:.1}", f) } else { format!("{}", f) } }
        }
        other => other.to_string(),
    }
}
fn or_blank(v: &Value) -> Value {
    if truthy(v) { v.clone() } else { json!("") }
}
fn or_empty_obj(v: &Value) -> Value {
    if truthy(v) { v.clone() } else { json!({}) }
}

fn normalize(data: &Value) -> Value {
    if !data.is_object() {
        return json!({"api_key": "", "enabled": {}, "last_check": {}});
    }
    json!({
        "api_key": or_blank(get(data, "api_key")),
        "enabled": or_empty_obj(get(data, "enabled")),
        "last_check": or_empty_obj(get(data, "last_check")),
    })
}
fn normalize_gfw_config(inp: &Value) -> Value {
    normalize(get(inp, "data"))
}

fn is_gfw_configured(inp: &Value) -> Value {
    let cfg = get(inp, "cfg");
    let key = get(cfg, "api_key");
    let text = if truthy(key) { py_str(key) } else { String::new() };
    json!(!text.trim().is_empty())
}

fn mask_api_key(inp: &Value) -> Value {
    let key = get(inp, "key");
    let text = if truthy(key) { py_str(key) } else { String::new() };
    let k = text.trim();
    let chars: Vec<char> = k.chars().collect();
    if chars.len() <= 10 {
        if chars.is_empty() { json!("未设置") } else { json!("****") }
    } else {
        let head: String = chars[..4].iter().collect();
        let tail: String = chars[chars.len() - 4..].iter().collect();
        json!(format!("{}…{}", head, tail))
    }
}

fn cfg_with_map(cfg: &Value, field: &str) -> Map<String, Value> {
    let mut cfg = normalize(cfg);
    if !cfg[field].is_object() {
        cfg[field] = json!({});
    }
    cfg.as_object().unwrap().clone()
}

fn set_instance_enabled(inp: &Value) -> Value {
    let mut cfg = cfg_with_map(get(inp, "cfg"), "enabled");
    let id = py_str(get(inp, "instance_id"));
    let enabled_map = cfg.get_mut("enabled").unwrap().as_object_mut().unwrap();
    if truthy(get(inp, "enabled")) {
        let pick = |k: &str, fallback: &Value| -> Value {
            let v = get(inp, k);
            if truthy(v) { v.clone() } else { fallback.clone() }
        };
        enabled_map.insert(id, json!({
            "profile": pick("profile", get(inp, "default_profile")),
            "region": pick("region", get(inp, "default_region")),
            "name": pick("name", get(inp, "instance_id")),
            "ip": pick("ip", &json!("")),
        }));
    } else {
        enabled_map.remove(&id);
    }
    Value::Object(cfg)
}

fn record_check(inp: &Value) -> Value {
    let mut cfg = cfg_with_map(get(inp, "cfg"), "last_check");
    let id = py_str(get(inp, "instance_id"));
    let mut entry = match get(inp, "record").as_object() {
        Some(o) => o.clone(),
        None => Map::new(),
    };
    entry.insert("at".into(), get(inp, "at").clone());
    cfg.get_mut("last_check").unwrap().as_object_mut().unwrap()
        .insert(id, Value::Object(entry));
    Value::Object(cfg)
}

fn evaluate_results(inp: &Value) -> Value {
    let mut reported: i64 = 0;
    let mut reachable: i64 = 0;
    if let Some(results) = get(inp, "results").as_array() {
        for entry in results {
            let result = get(entry, "result");
            let packets = match result.as_array() {
                Some(a) if !a.is_empty() => a,
                _ => continue,
            };
            reported += 1;
            if packets.iter().any(|p| p.is_object() && !get(p, "rtt").is_null()) {
                reachable += 1;
            }
        }
    }
    let (verdict, message) = if reported < 3 {
        ("unknown",
         format!("上报探针只有 {} 个（需要至少 3 个），无法判定", reported))
    } else if (reachable as f64) / (reported as f64) < 0.5 {
        ("blocked",
         format!("国内 {} 个探针只有 {} 个能 ping 通", reported, reachable))
    } else {
        ("healthy",
         format!("国内 {} 个探针 {} 个能 ping 通", reported, reachable))
    };
    json!({"verdict": verdict, "reachable": reachable,
           "reported": reported, "message": message})
}

fn verdict_to_blocked(inp: &Value) -> Value {
    let v = get(inp, "verdict");
    let verdict = if v.is_object() { get(v, "verdict") } else { v };
    match verdict.as_str() {
        Some("blocked") => json!(true),
        Some("healthy") => json!(false),
        _ => Value::Null,
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "normalize_gfw_config" => normalize_gfw_config(inp),
        "is_gfw_configured" => is_gfw_configured(inp),
        "mask_api_key" => mask_api_key(inp),
        "set_instance_enabled" => set_instance_enabled(inp),
        "record_check" => record_check(inp),
        "evaluate_results" => evaluate_results(inp),
        "verdict_to_blocked" => verdict_to_blocked(inp),
        _ => return None,
    })
}

fn err(code: &str, msg: &str) -> (i32, String) {
    (1, json!({"schema_version":1,"ok":false,
               "error":{"code":code,"message":msg}}).to_string())
}
fn run(buf: &str) -> (i32, String) {
    let v: Value = match serde_json::from_str(buf) {
        Ok(v) => v,
        Err(_) => return err("bad_json", "invalid json"),
    };
    if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match v.get("op").and_then(|x| x.as_str()) {
        Some(o) => o.to_string(),
        None => return err("bad_input", "op missing"),
    };
    let inp = v.get("input").cloned().unwrap_or(Value::Null);
    if !inp.is_object() && !inp.is_null() {
        return err("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => (0, json!({"schema_version":1,"ok":true,
                                   "result":result}).to_string()),
        None => err("unknown_op", "unknown op"),
    }
}
fn main() {
    let mut buf = String::new();
    if std::io::stdin().read_to_string(&mut buf).is_err() {
        let (code, out) = err("internal", "read stdin failed");
        println!("{}", out);
        std::process::exit(code);
    }
        if buf.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{}", out);
        std::process::exit(code);
    }
    let (code, out) = run(&buf);
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn normalize_and_configured() {
        assert_eq!(normalize_gfw_config(&json!({"data": null})),
                   json!({"api_key":"","enabled":{},"last_check":{}}));
        let inp = json!({"data":{"api_key":"fake-key-1234","extra":1}});
        assert_eq!(normalize_gfw_config(&inp)["api_key"], "fake-key-1234");
        assert_eq!(is_gfw_configured(&json!({"cfg":{"api_key":"  "}})), false);
        assert_eq!(is_gfw_configured(&json!({"cfg":{"api_key":" fake "}})), true);
    }
    #[test]
    fn mask() {
        assert_eq!(mask_api_key(&json!({"key":""})), "未设置");
        assert_eq!(mask_api_key(&json!({"key":"short"})), "****");
        assert_eq!(mask_api_key(&json!({"key":"fake-key-1234567890"})), "fake…7890");
    }
    #[test]
    fn set_and_record() {
        let inp = json!({"cfg":{},"instance_id":"i1","enabled":true,
            "default_profile":"DEFAULT","default_region":"ap-singapore-1"});
        let out = set_instance_enabled(&inp);
        assert_eq!(out["enabled"]["i1"]["name"], "i1");
        assert_eq!(out["enabled"]["i1"]["profile"], "DEFAULT");
        let inp = json!({"cfg":out,"instance_id":"i1","enabled":false});
        assert_eq!(set_instance_enabled(&inp)["enabled"], json!({}));
        let inp = json!({"cfg":{},"instance_id":"i1",
            "record":{"verdict":"healthy"},"at":"2026-12-25 15:00:00"});
        assert_eq!(record_check(&inp)["last_check"]["i1"]["at"],
                   "2026-12-25 15:00:00");
    }
    #[test]
    fn evaluate_and_verdict() {
        let ok = json!({"result":[{"rtt":12}]});
        let bad = json!({"result":[{"rtt":null}]});
        let inp = json!({"results":[ok.clone(),ok.clone(),bad.clone(),bad]});
        assert_eq!(evaluate_results(&inp)["verdict"], "healthy");
        let inp = json!({"results":[ok.clone(),bad.clone(),bad.clone(),bad]});
        assert_eq!(evaluate_results(&inp)["verdict"], "blocked");
        let inp = json!({"results":[ok]});
        assert_eq!(evaluate_results(&inp)["verdict"], "unknown");
        assert_eq!(verdict_to_blocked(&json!({"verdict":"blocked"})), true);
        assert_eq!(verdict_to_blocked(&json!({"verdict":"unknown"})), Value::Null);
    }
}
