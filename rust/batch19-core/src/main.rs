use serde_json::{json, Map, Value};
use std::io::Read;

const DEFAULT_SSH_PORT: i64 = 16789;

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
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            let body = s.replace('\\', "\\\\").replace('\'', "\\'")
                .replace('\n', "\\n").replace('\r', "\\r").replace('\t', "\\t");
            format!("'{}'", body)
        }
        _ => py_str(v),
    }
}

fn parse_protected_dd_env(inp: &Value) -> Value {
    let raw = match get(inp, "raw").as_str() {
        Some(s) => s,
        None => return json!([[], false]),
    };
    let items: Vec<&str> = raw.split(',').map(|p| p.trim())
        .filter(|p| !p.is_empty()).collect();
    if items.is_empty() {
        return json!([[], false]);
    }
    if items.len() == 1 && items[0].to_lowercase() == "none" {
        return json!([[], true]);
    }
    let mut uniq: Vec<&str> = items.clone();
    uniq.sort();
    uniq.dedup();
    json!([uniq, true])
}

fn is_protected_dd_ip(inp: &Value) -> Value {
    let text = get(inp, "ip").as_str().unwrap_or("").trim();
    let hit = match get(inp, "protected") {
        Value::Array(a) => a.iter().any(|v| v.as_str() == Some(text)),
        _ => false,
    };
    json!(hit)
}

fn validate_port_value(port: &Value) -> Value {
    if port.is_boolean() {
        return json!([false, format!("SSH 端口无效：{}", py_repr(port))]);
    }
    let text = py_str(port);
    match text.trim().parse::<i64>() {
        Ok(value) => {
            if (1..=65535).contains(&value) {
                json!([true, value])
            } else {
                json!([false,
                    format!("SSH 端口超出范围 1-65535：{}", py_repr(port))])
            }
        }
        Err(_) => json!([false, format!("SSH 端口无效：{}", py_repr(port))]),
    }
}
fn validate_ssh_port(inp: &Value) -> Value {
    validate_port_value(get(inp, "port"))
}
fn normalize_ssh_port(inp: &Value) -> Value {
    let port = get(inp, "port");
    if port.is_null()
        || port.as_str().map(|s| s.trim().is_empty()).unwrap_or(false) {
        return json!([true, DEFAULT_SSH_PORT]);
    }
    validate_port_value(port)
}
fn ssh_ports_to_try(inp: &Value) -> Value {
    let recorded = get(inp, "recorded");
    let mut ports: Vec<i64> = Vec::new();
    let skip = recorded.is_null()
        || recorded.as_str().map(|s| s.trim().is_empty()).unwrap_or(false);
    if !skip {
        let out = validate_port_value(recorded);
        if out[0] == true {
            if let Some(v) = out[1].as_i64() { ports.push(v); }
        }
    }
    for p in [DEFAULT_SSH_PORT, 22] {
        if !ports.contains(&p) { ports.push(p); }
    }
    json!(ports)
}

fn normalize_fp_value(fp: &Value) -> String {
    match fp {
        Value::Null => String::new(),
        Value::Array(a) => {
            let mut out = String::new();
            for item in a {
                match item.as_u64() {
                    Some(n) if n <= 255 => out.push_str(&format!("{:02x}", n)),
                    _ => return String::new(),
                }
            }
            out
        }
        _ => py_str(fp).replace(':', "").replace(' ', "").to_lowercase(),
    }
}
fn normalize_fingerprint(inp: &Value) -> Value {
    json!(normalize_fp_value(get(inp, "fingerprint")))
}
fn label_value(host: &Value, port: &Value) -> String {
    if !port.is_null() {
        format!("{}:{}", py_str(host), py_str(port))
    } else {
        py_str(host)
    }
}
fn host_key_label(inp: &Value) -> Value {
    json!(label_value(get(inp, "host"), get(inp, "port")))
}

fn pin_host_key(inp: &Value) -> Value {
    let store = get(inp, "store").clone();
    let label = label_value(get(inp, "host"), get(inp, "port"));
    let fp = normalize_fp_value(get(inp, "fingerprint"));
    if fp.is_empty() {
        return json!([false,
            format!("主机 {} 未返回 host key 指纹", label), store]);
    }
    let expected = get(inp, "expected");
    if !expected.is_null() {
        if normalize_fp_value(expected) != fp {
            return json!([false,
                format!("主机 {} 的 host key 指纹与预期不一致 （可能中间人攻击），已拒绝连接", label),
                store]);
        }
        return json!([true, fp, store]);
    }
    if store.is_null() {
        return json!([true, fp, Value::Null]);
    }
    let mut map: Map<String, Value> =
        store.as_object().cloned().unwrap_or_default();
    if !map.contains_key(&label) {
        map.insert(label, json!(fp));
        return json!([true, fp, Value::Object(map)]);
    }
    let old = normalize_fp_value(&map[&label]);
    if old != fp {
        let old16: String = old.chars().take(16).collect();
        let fp16: String = fp.chars().take(16).collect();
        return json!([false,
            format!("主机 {} 的 host key 指纹变了（已钉住 {}…，现为 {}…），可能中间人攻击，已停止轮询",
                    label, old16, fp16),
            store]);
    }
    json!([true, fp, store])
}

fn drop_host_key(inp: &Value) -> Value {
    let store = get(inp, "store").clone();
    if !truthy(&store) || !store.is_object() {
        return json!([false, store]);
    }
    let key = format!("{}:{}", py_str(get(inp, "ip")),
                      py_str(get(inp, "port")));
    let mut map = store.as_object().cloned().unwrap_or_default();
    if map.remove(&key).is_none() {
        return json!([false, store]);
    }
    json!([true, Value::Object(map)])
}

fn validate_dd_password(inp: &Value) -> Value {
    let pw = match get(inp, "password").as_str() {
        Some(s) if !s.is_empty() => s,
        _ => return json!([false, "DD root 密码不能为空"]),
    };
    const FORBIDDEN: &str = "'\":;|$`\\<>(){}[]!#*?~\n\r\t ";
    let mut bad: Vec<char> = pw.chars()
        .filter(|c| FORBIDDEN.contains(*c)).collect();
    bad.sort();
    bad.dedup();
    if !bad.is_empty() {
        let joined: String = bad.into_iter().collect();
        return json!([false,
            format!("DD root 密码含不允许的字符（{}），请用 UUID 形式密码",
                    joined)]);
    }
    if pw.chars().any(|c| (c as u32) < 32 || (c as u32) == 127) {
        return json!([false, "DD root 密码不得含控制字符"]);
    }
    json!([true, pw])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "parse_protected_dd_env" => parse_protected_dd_env(inp),
        "is_protected_dd_ip" => is_protected_dd_ip(inp),
        "validate_ssh_port" => validate_ssh_port(inp),
        "normalize_ssh_port" => normalize_ssh_port(inp),
        "ssh_ports_to_try" => ssh_ports_to_try(inp),
        "normalize_fingerprint" => normalize_fingerprint(inp),
        "host_key_label" => host_key_label(inp),
        "pin_host_key" => pin_host_key(inp),
        "drop_host_key" => drop_host_key(inp),
        "validate_dd_password" => validate_dd_password(inp),
        _ => return None,
    })
}
fn err(code: &str, message: &str) -> (i32, String) {
    (1, json!({"schema_version":1,"ok":false,
               "error":{"code":code,"message":message}}).to_string())
}
fn run(buf: &str) -> (i32, String) {
    let v: Value = match serde_json::from_str(buf) {
        Ok(v) => v,
        Err(_) => return err("bad_json", "invalid json"),
    };
    if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match v.get("op").and_then(|o| o.as_str()) {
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
    fn protected() {
        assert_eq!(parse_protected_dd_env(&json!({"raw":"none"})),
                   json!([[], true]));
        assert_eq!(parse_protected_dd_env(&json!({"raw":""})),
                   json!([[], false]));
        assert_eq!(parse_protected_dd_env(
            &json!({"raw":"203.0.113.11,203.0.113.10"}))[0],
            json!(["203.0.113.10", "203.0.113.11"]));
        assert_eq!(is_protected_dd_ip(&json!(
            {"ip":"203.0.113.10","protected":["203.0.113.10"]})), true);
    }
    #[test]
    fn ports() {
        assert_eq!(validate_ssh_port(&json!({"port":22})), json!([true, 22]));
        assert_eq!(validate_ssh_port(&json!({"port":true}))[0], false);
        assert_eq!(validate_ssh_port(&json!({"port":"abc"})),
                   json!([false, "SSH 端口无效：'abc'"]));
        assert_eq!(normalize_ssh_port(&json!({"port":null})),
                   json!([true, 16789]));
        assert_eq!(ssh_ports_to_try(&json!({"recorded":2222})),
                   json!([2222, 16789, 22]));
        assert_eq!(ssh_ports_to_try(&json!({"recorded":"abc"})),
                   json!([16789, 22]));
    }
    #[test]
    fn pin_drop() {
        assert_eq!(normalize_fingerprint(&json!({"fingerprint":"AA:BB"})),
                   "aabb");
        assert_eq!(host_key_label(&json!({"host":"h","port":22})), "h:22");
        let out = pin_host_key(&json!({"store":{},"host":"203.0.113.10",
            "port":22,"fingerprint":"aa:bb","expected":null}));
        assert_eq!(out[0], true);
        assert_eq!(out[2]["203.0.113.10:22"], "aabb");
        let out2 = pin_host_key(&json!({"store":out[2],"host":"203.0.113.10",
            "port":22,"fingerprint":"cc:dd","expected":null}));
        assert_eq!(out2[0], false);
        let dropped = drop_host_key(&json!({"store":out[2],
            "ip":"203.0.113.10","port":22}));
        assert_eq!(dropped, json!([true, {}]));
    }
    #[test]
    fn dd_password() {
        assert_eq!(validate_dd_password(
            &json!({"password":"550e8400-e29b-41d4-a716-446655440000"}))[0],
            true);
        assert_eq!(validate_dd_password(&json!({"password":""})),
                   json!([false, "DD root 密码不能为空"]));
        assert_eq!(validate_dd_password(&json!({"password":"a b:c"}))[0],
                   false);
        assert_eq!(validate_dd_password(
            &json!({"password":"Fake\u{1}Pass"})),
            json!([false, "DD root 密码不得含控制字符"]));
    }
}
