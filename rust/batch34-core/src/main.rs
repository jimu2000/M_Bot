//! batch34 pure logic: oci/instance (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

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
fn items_of(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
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
        other => py_repr(other),
    }
}
/// Python repr() approximation (for str() of list/dict).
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, v)| format!("{}: {}", py_repr(&json!(k)), py_repr(v)))
                .collect::<Vec<_>>().join(", ")),
        _ => py_str(v),
    }
}
fn arg(v: &Value) -> Value {
    match v {
        Value::String(_) => v.clone(),
        other => json!(py_str(other)),
    }
}

fn slim_instances(items: &Value, include_shape: &Value) -> Value {
    let rows: Vec<Value> = items_of(items).iter().map(|it| {
        let mut m = Map::new();
        for k in ["id", "display-name", "shape", "lifecycle-state",
                  "time-created"] {
            m.insert(k.into(), field(it, k));
        }
        if truthy(include_shape) {
            m.insert("shape-config".into(), field(it, "shape-config"));
        }
        Value::Object(m)
    }).collect();
    Value::Array(rows)
}
fn state_of(result: &Value) -> Value {
    let inner = match get(result, "data") {
        Some(d) => d.clone(),
        None => result.clone(),
    };
    field(&inner, "lifecycle-state")
}
fn validate_rename(name: &Value) -> Value {
    let raw = if truthy(name) { py_str(name) } else { String::new() };
    let s = raw.trim().to_string();
    if s.is_empty() {
        return json!([false, "新实例名不能为空"]);
    }
    if s.chars().count() > 255 {
        return json!([false, "新实例名不能超过 255 字符"]);
    }
    json!([true, s])
}
fn pos_int(v: &Value) -> Option<i64> {
    // bool excluded; JSON float (incl. 2.0) rejected.
    match v {
        Value::Number(n) => n.as_i64().filter(|x| *x >= 1),
        _ => None,
    }
}
fn validate_resize(ocpus: &Value, memory: &Value) -> Value {
    let o = match pos_int(ocpus) {
        Some(x) => x,
        None => return json!([false, "OCPU 必须是大于 0 的整数"]),
    };
    let m = match pos_int(memory) {
        Some(x) => x,
        None => return json!([false, "内存必须是大于 0 的整数（GB）"]),
    };
    // Python json.dumps default separators: {"ocpus": 2, "memoryInGBs": 12}
    json!([true, format!("{{\"ocpus\": {}, \"memoryInGBs\": {}}}", o, m)])
}
fn batch_summary(results: &Value) -> Value {
    let mut succeeded = Vec::new();
    let mut failed = Vec::new();
    for r in items_of(results) {
        let err = field(&r, "error");
        if truthy(&err) {
            failed.push(json!({"id": field(&r, "id"), "error": err}));
        } else {
            succeeded.push(field(&r, "id"));
        }
    }
    json!({"succeeded": succeeded, "failed": failed})
}
fn find_by_name(items: &Value, name: &Value) -> Value {
    for it in items_of(items) {
        if &field(&it, "display-name") == name {
            return it;
        }
    }
    Value::Null
}
fn launch_args(input: &Value) -> Value {
    let f = |k: &str| field(input, k);
    let mut args = vec![
        json!("compute"), json!("instance"), json!("launch"),
        json!("--availability-domain"), arg(&f("ad")),
        json!("--compartment-id"), arg(&f("compartment")),
        json!("--shape"), arg(&f("shape")),
        json!("--image-id"), arg(&f("image")),
        json!("--subnet-id"), arg(&f("subnet")),
        json!("--display-name"), arg(&f("name")),
        json!("--ssh-authorized-keys-file"), arg(&f("keys_file")),
        json!("--assign-public-ip"),
        json!(if truthy(&f("assign_public")) { "true" } else { "false" }),
    ];
    if truthy(&f("no_retry")) {
        args.push(json!("--no-retry"));
    }
    Value::Array(args)
}
fn action_args(instance_id: &Value, action: &Value, preserve: &Value) -> Value {
    let mapped = match action.as_str() {
        Some("start") => Some("START"),
        Some("stop") => Some("STOP"),
        Some("restart") => Some("RESET"),
        _ => None,
    };
    if let Some(val) = mapped {
        return json!(["compute", "instance", "action",
                      "--instance-id", arg(instance_id),
                      "--action", val]);
    }
    if action.as_str() == Some("terminate") {
        return json!(["compute", "instance", "terminate",
                      "--instance-id", arg(instance_id),
                      "--preserve-boot-volume",
                      if truthy(preserve) { "true" } else { "false" },
                      "--force"]);
    }
    Value::Null
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "slim_instances" => slim_instances(&f("items"), &f("include_shape")),
        "state_of" => state_of(&f("result")),
        "validate_rename" => validate_rename(&f("name")),
        "validate_resize" => validate_resize(&f("ocpus"), &f("memory")),
        "batch_summary" => batch_summary(&f("results")),
        "find_by_name" => find_by_name(&f("items"), &f("name")),
        "launch_args" => launch_args(input),
        "action_args" => action_args(&f("instance_id"), &f("action"),
                                     &f("preserve")),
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
    fn slim_and_state() {
        let items = json!([{"id": "i1", "display-name": "a",
                            "shape": "VM.Standard.A1.Flex",
                            "lifecycle-state": "RUNNING",
                            "time-created": "2026-01-01", "extra": 1,
                            "shape-config": {"ocpus": 2}}]);
        let s = slim_instances(&items, &json!(false));
        assert!(s[0].get("shape-config").is_none());
        assert!(s[0].get("extra").is_none());
        let s2 = slim_instances(&items, &json!(true));
        assert_eq!(s2[0]["shape-config"]["ocpus"], json!(2));
        assert_eq!(state_of(&json!({"data": {"lifecycle-state": "STOPPED"}})),
                   json!("STOPPED"));
        assert_eq!(state_of(&json!({"lifecycle-state": "RUNNING"})),
                   json!("RUNNING"));
        assert_eq!(state_of(&Value::Null), Value::Null);
    }
    #[test]
    fn rename_resize() {
        assert_eq!(validate_rename(&json!("  inst-a ")),
                   json!([true, "inst-a"]));
        assert_eq!(validate_rename(&json!(""))[0], json!(false));
        assert_eq!(validate_rename(&json!("x".repeat(256)))[0], json!(false));
        assert_eq!(validate_rename(&json!("x".repeat(255)))[0], json!(true));
        assert_eq!(validate_resize(&json!(2), &json!(12)),
                   json!([true, "{\"ocpus\": 2, \"memoryInGBs\": 12}"]));
        assert_eq!(validate_resize(&json!(true), &json!(12))[0], json!(false));
        assert_eq!(validate_resize(&json!(2.0), &json!(12))[0], json!(false));
        assert_eq!(validate_resize(&json!(2), &json!(0))[1],
                   json!("内存必须是大于 0 的整数（GB）"));
    }
    #[test]
    fn summary_find() {
        let r = batch_summary(&json!([{"id": "i1", "error": null},
                                      {"id": "i2", "error": "boom"},
                                      {"id": "i3"}]));
        assert_eq!(r["succeeded"], json!(["i1", "i3"]));
        assert_eq!(r["failed"][0]["error"], json!("boom"));
        let items = json!([{"display-name": "a", "id": "i1"},
                           {"display-name": "a", "id": "i2"}]);
        assert_eq!(find_by_name(&items, &json!("a"))["id"], json!("i1"));
        assert_eq!(find_by_name(&items, &json!("b")), Value::Null);
    }
    #[test]
    fn args_builders() {
        let input = json!({"ad": "AD-1", "compartment": "comp-1",
                           "shape": "VM.Standard.A1.Flex", "image": "img-1",
                           "subnet": "sub-1", "name": "inst-a",
                           "keys_file": "/tmp/k.pub",
                           "assign_public": true, "no_retry": true});
        let a = launch_args(&input);
        assert_eq!(a.as_array().unwrap().len(), 20);
        assert_eq!(a[18], json!("true"));
        assert_eq!(a[19], json!("--no-retry"));
        assert_eq!(action_args(&json!("i1"), &json!("restart"),
                               &json!(false))[6], json!("RESET"));
        let t = action_args(&json!("i1"), &json!("terminate"), &json!(true));
        assert_eq!(t[6], json!("true"));
        assert_eq!(t[7], json!("--force"));
        assert_eq!(action_args(&json!("i1"), &json!("pause"),
                               &json!(false)), Value::Null);
    }
}
