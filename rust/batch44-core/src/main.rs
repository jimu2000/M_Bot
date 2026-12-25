//! batch44 pure logic: web/oci_cache (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Time is an input.
use serde_json::{json, Map, Value};
use std::io::Read;

const TTL: i64 = 30;
const PREWARM_AHEAD: f64 = 10.0;
const KINDS: [&str; 4] = ["instances", "boot_volumes",
                          "vnic_attachments", "vnic_public_ips"];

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
/// Python == approximation: bool/number compare numerically (1 == True == 1.0),
/// arrays elementwise, objects by key set + values, else strict.
fn py_eq(a: &Value, b: &Value) -> bool {
    let num = |v: &Value| -> Option<f64> {
        match v {
            Value::Bool(x) => Some(if *x { 1.0 } else { 0.0 }),
            Value::Number(n) => n.as_f64(),
            _ => None,
        }
    };
    if let (Some(x), Some(y)) = (num(a), num(b)) {
        return x == y;
    }
    match (a, b) {
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y).all(|(p, q)| py_eq(p, q))
        }
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| {
                y.get(k).map_or(false, |w| py_eq(v, w))
            })
        }
        _ => a == b,
    }
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}
fn entries(cache: &Value) -> Vec<Value> {
    cache.as_array().cloned().unwrap_or_default()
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, x)| format!("{}: {}",
                py_repr(&Value::String(k.clone())), py_repr(x)))
             .collect::<Vec<_>>().join(", ")),
    }
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
            let mut out = String::new();
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if c == quote => { out.push('\\'); out.push(c); }
                    c if (c as u32) < 0x20 || (c as u32) == 0x7f =>
                        out.push_str(&format!("\\x{:02x}", c as u32)),
                    c => out.push(c),
                }
            }
            out.push(quote);
            out
        }
        other => py_str(other),
    }
}

fn cache_get(cache: &Value, key: &Value, refresh: &Value, now: &Value) -> Value {
    if truthy(refresh) {
        return Value::Null;
    }
    let now_n = num(now);
    for entry in entries(cache) {
        if entry.is_object() && truthy(&entry) && py_eq(&field(&entry, "key"), key) {
            let exp = num(&field(&entry, "expires"));
            if let (Some(n), Some(e)) = (now_n, exp) {
                if n < e {
                    return field(&entry, "value");
                }
            }
            return Value::Null;
        }
    }
    Value::Null
}

fn cache_put(inp: &Value) -> Value {
    let mut list = entries(&field(inp, "cache"));
    let key = field(inp, "key");
    let now = field(inp, "now");
    let expires = match now.as_i64() {
        Some(i) => json!(i + TTL),
        None => json!(num(&now).unwrap_or(0.0) + TTL as f64),
    };
    let mut entry = Map::new();
    entry.insert("key".into(), key.clone());
    entry.insert("expires".into(), expires);
    entry.insert("value".into(), field(inp, "value"));
    entry.insert("cli".into(), field(inp, "cli"));
    entry.insert("compartment_id".into(), field(inp, "compartment"));
    let new_entry = Value::Object(entry);
    for slot in list.iter_mut() {
        if slot.is_object() && py_eq(&field(slot, "key"), &key) {
            *slot = new_entry;
            return Value::Array(list);
        }
    }
    list.push(new_entry);
    Value::Array(list)
}

fn cache_clear(cache: &Value, profile: &Value) -> Value {
    if profile.is_null() {
        return json!([]);
    }
    let kept: Vec<Value> = entries(cache).into_iter().filter(|entry| {
        let key = field(entry, "key");
        match key.as_array() {
            Some(parts) if entry.is_object() && !parts.is_empty() => {
                !py_eq(&parts[0], profile)
            }
            _ => true,
        }
    }).collect();
    Value::Array(kept)
}

fn prewarm_due(cache: &Value, now: &Value) -> Value {
    let now_n = num(now);
    let mut due = Vec::new();
    for entry in entries(cache) {
        if !entry.is_object() {
            continue;
        }
        let exp = num(&field(&entry, "expires"));
        if !field(&entry, "cli").is_null() {
            if let (Some(e), Some(n)) = (exp, now_n) {
                if e - n <= PREWARM_AHEAD {
                    due.push(json!({"key": field(&entry, "key"),
                                    "cli": field(&entry, "cli"),
                                    "compartment_id": field(&entry, "compartment_id")}));
                }
            }
        }
    }
    Value::Array(due)
}

fn vnic_mapping(ids: &Value, results: &Value) -> Value {
    let id_list = ids.as_array().cloned().unwrap_or_default();
    let res_list = results.as_array().cloned().unwrap_or_default();
    let mut map = Map::new();
    for (vid, result) in id_list.iter().zip(res_list.iter()) {
        let name = match vid {
            Value::String(s) => s.clone(),
            other => py_str(other),
        };
        let value = if result.is_object() && truthy(&field(result, "success")) {
            let vnic = field(result, "vnic");
            let vnic = if truthy(&vnic) && vnic.is_object() {
                vnic
            } else {
                json!({})
            };
            json!({"is-primary": truthy(&field(&vnic, "is-primary")),
                   "public-ip": field(&vnic, "public-ip")})
        } else {
            json!({"is-primary": false, "public-ip": null})
        };
        map.insert(name, value);
    }
    Value::Object(map)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "make_key" => json!([field(inp, "profile"), field(inp, "region"),
                             field(inp, "compartment"), field(inp, "kind")]),
        "cache_get" => cache_get(&field(inp, "cache"), &field(inp, "key"),
                                 &field(inp, "refresh"), &field(inp, "now")),
        "cache_put" => cache_put(inp),
        "cache_clear" => cache_clear(&field(inp, "cache"), &field(inp, "profile")),
        "cached_decision" => {
            let value = cache_get(&field(inp, "cache"), &field(inp, "key"),
                                  &field(inp, "refresh"), &field(inp, "now"));
            if value.is_null() { json!(["load"]) } else { json!(["hit", value]) }
        }
        "prewarm_due" => prewarm_due(&field(inp, "cache"), &field(inp, "now")),
        "prewarm_success_count" => {
            let mut count = 0;
            if let Some(items) = field(inp, "results").as_array() {
                for item in items {
                    let kind = field(item, "kind");
                    if item.is_object()
                        && kind.as_str().map_or(false, |k| KINDS.contains(&k))
                        && truthy(&field(item, "success")) {
                        count += 1;
                    }
                }
            }
            json!(count)
        }
        "vnic_ids" => {
            let mut ids: Vec<Value> = Vec::new();
            if let Some(items) = field(inp, "attachments").as_array() {
                for item in items {
                    if item.is_object() {
                        let vid = field(item, "vnic-id");
                        if truthy(&vid) && !ids.iter().any(|x| py_eq(x, &vid)) {
                            ids.push(vid);
                        }
                    }
                }
            }
            Value::Array(ids)
        }
        "vnic_mapping" => vnic_mapping(&field(inp, "ids"), &field(inp, "results")),
        "singleflight_decision" => {
            let mut inflight = field(inp, "inflight")
                .as_array().cloned().unwrap_or_default();
            let key = field(inp, "key");
            if inflight.iter().any(|x| py_eq(x, &key)) {
                json!(["waiter", inflight])
            } else {
                inflight.push(key);
                json!(["leader", inflight])
            }
        }
        "cache_constants" => json!({"ttl": TTL, "prewarm_interval": 10,
                                    "prewarm_ahead": 10, "workers": 5,
                                    "kinds": KINDS}),
        _ => return None,
    })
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

    fn entry(key: Value, expires: Value, value: Value) -> Value {
        json!({"key": key, "expires": expires, "value": value,
               "cli": ["compute", "instance", "list"],
               "compartment_id": "comp-fake"})
    }

    #[test]
    fn get_put_clear() {
        let key = json!(["prof-a", "ap-singapore-1", "comp-fake", "instances"]);
        let cache = json!([entry(key.clone(), json!(1030), json!([1, 2]))]);
        assert_eq!(cache_get(&cache, &key, &json!(false), &json!(1000)),
                   json!([1, 2]));
        assert_eq!(cache_get(&cache, &key, &json!(true), &json!(1000)),
                   Value::Null);  // refresh forces miss
        assert_eq!(cache_get(&cache, &key, &json!(false), &json!(1030)),
                   Value::Null);  // now == expires is expired
        let put = cache_put(&json!({"cache": cache, "key": key, "value": 0,
            "cli": null, "compartment": "comp-fake", "now": 2000}));
        assert_eq!(put.as_array().unwrap().len(), 1);  // overwrite in place
        assert_eq!(put[0]["expires"], json!(2030));
        assert_eq!(put[0]["value"], json!(0));
        // Falsy cached value is still a hit for cached_decision.
        let hit = dispatch("cached_decision", &json!({"cache": put,
            "key": ["prof-a", "ap-singapore-1", "comp-fake", "instances"],
            "refresh": false, "now": 2010})).unwrap();
        assert_eq!(hit, json!(["hit", 0]));
        assert_eq!(cache_clear(&put, &json!(null)), json!([]));
        assert_eq!(cache_clear(&put, &json!("prof-a")), json!([]));
        assert_eq!(cache_clear(&put, &json!("prof-b")).as_array().unwrap().len(), 1);
    }

    #[test]
    fn prewarm() {
        let cache = json!([
            entry(json!(["p", "r", "c", "instances"]), json!(1010), json!(1)),
            entry(json!(["p", "r", "c", "boot_volumes"]), json!(1011), json!(2)),
            {"key": ["p", "r", "c", "vnic_attachments"], "expires": 900,
             "value": 3, "cli": null, "compartment_id": "comp-fake"}]);
        let due = prewarm_due(&cache, &json!(1000));
        // expires-now == 10 due; 11 not; cli None never; expired would be due.
        assert_eq!(due.as_array().unwrap().len(), 1);
        assert_eq!(due[0]["key"][3], json!("instances"));
        let count = dispatch("prewarm_success_count", &json!({"results": [
            {"kind": "instances", "success": true},
            {"kind": "instances", "success": false},
            {"kind": "unknown", "success": true},
            {"kind": "vnic_public_ips", "success": 1}]})).unwrap();
        assert_eq!(count, json!(2));
    }

    #[test]
    fn vnic() {
        let ids = dispatch("vnic_ids", &json!({"attachments": [
            {"vnic-id": "vnic-1"}, {"vnic-id": "vnic-1"},
            {"vnic-id": ""}, {"vnic-id": null}, {"vnic-id": "vnic-2"},
            "junk"]})).unwrap();
        assert_eq!(ids, json!(["vnic-1", "vnic-2"]));
        let mapping = vnic_mapping(&json!(["vnic-1", "vnic-2", "vnic-3"]),
            &json!([{"success": true,
                     "vnic": {"is-primary": 1, "public-ip": "203.0.113.7"}},
                    {"success": false, "vnic": {"is-primary": true}},
                    {"success": true, "vnic": null}]));
        assert_eq!(mapping["vnic-1"],
                   json!({"is-primary": true, "public-ip": "203.0.113.7"}));
        assert_eq!(mapping["vnic-2"],
                   json!({"is-primary": false, "public-ip": null}));
        assert_eq!(mapping["vnic-3"],
                   json!({"is-primary": false, "public-ip": null}));
    }

    #[test]
    fn singleflight_and_key() {
        let key = dispatch("make_key", &json!({"profile": "prof-a",
            "region": "ap-singapore-1", "compartment": "comp-fake",
            "kind": "instances"})).unwrap();
        assert_eq!(key, json!(["prof-a", "ap-singapore-1", "comp-fake",
                               "instances"]));
        let leader = dispatch("singleflight_decision",
            &json!({"inflight": [], "key": key})).unwrap();
        assert_eq!(leader[0], json!("leader"));
        let waiter = dispatch("singleflight_decision",
            &json!({"inflight": leader[1].clone(),
                    "key": ["prof-a", "ap-singapore-1", "comp-fake",
                            "instances"]})).unwrap();
        assert_eq!(waiter[0], json!("waiter"));
        assert_eq!(waiter[1].as_array().unwrap().len(), 1);
        // Python equality: 1 == True inside key tuples.
        assert!(py_eq(&json!([1, "x"]), &json!([true, "x"])));
    }
}
