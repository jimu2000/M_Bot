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
fn base_map(data: &Value) -> Map<String, Value> {
    data.as_object().cloned().unwrap_or_default()
}
fn or_null(v: &Value) -> Value {
    if truthy(v) { v.clone() } else { Value::Null }
}

fn is_encrypted(inp: &Value) -> Value {
    match get(inp, "value").as_str() {
        Some(s) => json!(s.starts_with("enc:v1:")),
        None => json!(false),
    }
}

fn validate_root_password_strength(inp: &Value) -> Value {
    let pw = get(inp, "password").as_str().unwrap_or("");
    let n = pw.chars().count();
    if n < 12 {
        return json!([false, format!("root 密码太短（{} 位，至少 12 位）", n)]);
    }
    if pw.chars().any(|c| !(0x21..=0x7E).contains(&(c as u32)))
        || pw.contains('`') || pw.contains('\\') {
        return json!([false,
            "root 密码只能用可打印 ASCII 字符（不含空白、反引号、反斜杠）"]);
    }
    if !pw.chars().any(|c| c.is_ascii_alphabetic())
        || !pw.chars().any(|c| c.is_ascii_digit()) {
        return json!([false, "root 密码至少要同时含字母与数字"]);
    }
    json!([true, ""])
}

fn names_by_ip(inp: &Value) -> Value {
    let mut out = Map::new();
    if let Some(data) = get(inp, "data").as_object() {
        for entry in data.values() {
            if entry.is_object() && truthy(get(entry, "ip")) {
                let name = get(entry, "instance_name");
                out.insert(py_str(get(entry, "ip")),
                           if truthy(name) { name.clone() } else { json!("") });
            }
        }
    }
    Value::Object(out)
}

fn credential_tail(inp: &Value) -> Value {
    let id = get(inp, "instance_id");
    let text = if truthy(id) { py_str(id) } else { "?".into() };
    let chars: Vec<char> = text.chars().collect();
    let start = chars.len().saturating_sub(4);
    json!(chars[start..].iter().collect::<String>())
}

fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else { n.as_f64().filter(|f| f.is_finite())
                      .map(|f| f.trunc() as i64) }
        }
        Value::String(s) => {
            let t = s.trim();
            let (sign, digits) = match t.strip_prefix('-') {
                Some(rest) => (-1i64, rest),
                None => (1i64, t.strip_prefix('+').unwrap_or(t)),
            };
            if digits.is_empty()
                || digits.starts_with('_') || digits.ends_with('_')
                || digits.contains("__")
                || !digits.chars().all(|c| c.is_ascii_digit() || c == '_') {
                return None;
            }
            digits.replace('_', "").parse::<i64>().ok()
                .map(|v| sign * v)
        }
        _ => None,
    }
}
fn valid_port_value(v: &Value) -> Option<i64> {
    py_int(v).filter(|p| (1..=65535).contains(p))
}
fn valid_port(inp: &Value) -> Value {
    match valid_port_value(get(inp, "port")) {
        Some(p) => json!(p),
        None => Value::Null,
    }
}

fn save_credential(inp: &Value) -> Value {
    let id = get(inp, "instance_id");
    if !truthy(id) || !truthy(get(inp, "password")) {
        return get(inp, "data").clone();
    }
    let mut base = base_map(get(inp, "data"));
    let id_key = py_str(id);
    let old = base.get(&id_key).filter(|e| e.is_object()).cloned()
        .unwrap_or_else(|| json!({}));
    let port = valid_port_value(get(inp, "ssh_port"))
        .or_else(|| valid_port_value(get(&old, "ssh_port")));
    let pick = |v: &Value, old_v: &Value| -> Value {
        if truthy(v) { v.clone() } else { or_null(old_v) }
    };
    base.insert(id_key, json!({
        "ip": pick(get(inp, "ip"), get(&old, "ip")),
        "root_password": get(inp, "password").clone(),
        "updated_at": get(inp, "updated_at").clone(),
        "instance_name": pick(get(inp, "name"), get(&old, "instance_name")),
        "ssh_port": port,
    }));
    Value::Object(base)
}

fn get_ssh_port(inp: &Value) -> Value {
    let entry = get(inp, "entry");
    if !truthy(entry) || !entry.is_object()
        || get(entry, "ssh_port").is_null() {
        return Value::Null;
    }
    match valid_port_value(get(entry, "ssh_port")) {
        Some(p) => json!(p),
        None => Value::Null,
    }
}

fn py_eq(a: &Value, b: i64) -> bool {
    match a {
        Value::Bool(x) => (*x as i64) == b,
        Value::Number(n) => n.as_f64().map(|f| f == b as f64).unwrap_or(false),
        _ => false,
    }
}

fn update_ssh_port(inp: &Value) -> Value {
    let data = get(inp, "data");
    let id = get(inp, "instance_id");
    if !truthy(id) || get(inp, "ssh_port").is_null() {
        return json!([data.clone(), false]);
    }
    let value = match valid_port_value(get(inp, "ssh_port")) {
        Some(v) => v,
        None => return json!([data.clone(), false]),
    };
    let mut base = base_map(data);
    let id_key = py_str(id);
    if !base.get(&id_key).map(|e| e.is_object()).unwrap_or(false) {
        base.insert(id_key.clone(), json!({
            "ip": or_null(get(inp, "ip")),
            "root_password": Value::Null,
            "instance_name": or_null(get(inp, "name")),
        }));
    }
    let entry = base.get_mut(&id_key).unwrap().as_object_mut().unwrap();
    if py_eq(entry.get("ssh_port").unwrap_or(&Value::Null), value)
        && !truthy(get(inp, "ip")) {
        return json!([Value::Object(base), true]);
    }
    entry.insert("ssh_port".into(), json!(value));
    if truthy(get(inp, "ip")) {
        entry.insert("ip".into(), get(inp, "ip").clone());
    }
    if truthy(get(inp, "name")) {
        entry.insert("instance_name".into(), get(inp, "name").clone());
    }
    entry.insert("updated_at".into(), get(inp, "updated_at").clone());
    json!([Value::Object(base), true])
}

fn update_ip(inp: &Value) -> Value {
    let data = get(inp, "data");
    let id_key = py_str(get(inp, "instance_id"));
    let ok = truthy(get(inp, "instance_id")) && truthy(get(inp, "ip"))
        && data.as_object()
            .map(|o| o.get(&id_key).map(|e| e.is_object()).unwrap_or(false))
            .unwrap_or(false);
    if !ok {
        return data.clone();
    }
    let mut base = base_map(data);
    let entry = base.get_mut(&id_key).unwrap().as_object_mut().unwrap();
    entry.insert("ip".into(), get(inp, "ip").clone());
    entry.insert("updated_at".into(), get(inp, "updated_at").clone());
    Value::Object(base)
}

fn delete_credential(inp: &Value) -> Value {
    let data = get(inp, "data");
    let id_key = py_str(get(inp, "instance_id"));
    if !truthy(get(inp, "instance_id"))
        || !data.as_object().map(|o| o.contains_key(&id_key)).unwrap_or(false) {
        return data.clone();
    }
    let mut base = base_map(data);
    base.remove(&id_key);
    Value::Object(base)
}

fn prune_credentials(inp: &Value) -> Value {
    let data = get(inp, "data");
    if !data.is_object() {
        return json!([data.clone(), 0]);
    }
    let keep: Vec<String> = get(inp, "keep_ids").as_array()
        .map(|a| a.iter().map(py_str).collect()).unwrap_or_default();
    let mut base = base_map(data);
    let keys: Vec<String> = base.keys().cloned().collect();
    let mut deleted = 0i64;
    for key in keys {
        let pending = base.get(&key)
            .map(|e| e.is_object() && truthy(get(e, "pending_grab")))
            .unwrap_or(false);
        if !keep.contains(&key) && !pending {
            base.remove(&key);
            deleted += 1;
        }
    }
    json!([Value::Object(base), deleted])
}

fn pending_key(inp: &Value) -> Value {
    json!(format!("pending:{}", py_str(get(inp, "ref"))))
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn parse_iso_epoch(s: &str) -> Option<f64> {
    let s = s.trim();
    let bytes = s.as_bytes();
    if bytes.len() < 10 { return None; }
    let num = |a: usize, b: usize| -> Option<i64> {
        s.get(a..b)?.parse().ok()
    };
    let (year, month, day) = (num(0, 4)?, num(5, 7)?, num(8, 10)?);
    if &s[4..5] != "-" || &s[7..8] != "-" { return None; }
    if !(1..=12).contains(&month) { return None; }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let dim = [31, if leap { 29 } else { 28 }, 31, 30, 31, 30,
               31, 31, 30, 31, 30, 31][(month - 1) as usize];
    if day < 1 || day > dim { return None; }
    let mut secs = days_from_civil(year, month, day) as f64 * 86400.0;
    if bytes.len() == 10 { return Some(secs); }
    if !matches!(bytes[10], b'T' | b't' | b' ') { return None; }
    let rest = &s[11..];
    if rest.len() < 5 { return None; }
    let hour: i64 = rest.get(0..2)?.parse().ok()?;
    if &rest[2..3] != ":" { return None; }
    let minute: i64 = rest.get(3..5)?.parse().ok()?;
    if hour > 23 || minute > 59 { return None; }
    secs += (hour * 3600 + minute * 60) as f64;
    let mut tail = &rest[5..];
    if let Some(t) = tail.strip_prefix(':') {
        if t.len() < 2 { return None; }
        let second: i64 = t.get(0..2)?.parse().ok()?;
        if second > 60 { return None; }
        secs += second as f64;
        tail = &t[2..];
        if let Some(frac) = tail.strip_prefix('.').or_else(|| tail.strip_prefix(',')) {
            let digits: String = frac.chars().take_while(|c| c.is_ascii_digit()).collect();
            if digits.is_empty() { return None; }
            secs += format!("0.{}", digits).parse::<f64>().ok()?;
            tail = &frac[digits.len()..];
        }
    }
    if tail.is_empty() { return Some(secs); }
    if tail == "Z" || tail == "z" { return Some(secs); }
    let (sign, off) = match tail.strip_prefix('+') {
        Some(o) => (1i64, o),
        None => (-1i64, tail.strip_prefix('-')?),
    };
    let parts: Vec<&str> = off.split(':').collect();
    let (oh, om) = match parts.len() {
        1 if off.len() == 2 => (off.parse::<i64>().ok()?, 0),
        1 if off.len() == 4 => (off[0..2].parse().ok()?, off[2..4].parse().ok()?),
        2 => (parts[0].parse().ok()?, parts[1].parse().ok()?),
        _ => return None,
    };
    if oh > 23 || om > 59 { return None; }
    Some(secs - (sign * (oh * 3600 + om * 60)) as f64)
}
fn pending_expired_value(entry: &Value, now: &Value, max_age: &Value) -> bool {
    if !entry.is_object() { return false; }
    let updated = match get(entry, "updated_at").as_str() {
        Some(s) if !s.is_empty() => s,
        _ => return false,
    };
    let created = match parse_iso_epoch(updated) {
        Some(v) => v,
        None => return false,
    };
    let now_f = match now.as_f64() { Some(v) => v, None => return false };
    let age = if max_age.is_null() { 604800.0 }
              else { match max_age.as_f64() { Some(v) => v, None => return false } };
    now_f - created > age
}
fn pending_expired(inp: &Value) -> Value {
    json!(pending_expired_value(get(inp, "entry"), get(inp, "now_epoch"),
                                get(inp, "max_age")))
}
fn prune_pending(inp: &Value) -> Value {
    let data = get(inp, "data");
    if !data.is_object() {
        return json!([data.clone(), 0]);
    }
    let mut base = base_map(data);
    let keys: Vec<String> = base.keys().cloned().collect();
    let mut deleted = 0i64;
    for key in keys {
        if key.starts_with("pending:")
            && pending_expired_value(base.get(&key).unwrap(),
                                     get(inp, "now_epoch"),
                                     get(inp, "max_age")) {
            base.remove(&key);
            deleted += 1;
        }
    }
    json!([Value::Object(base), deleted])
}
fn valid_pending_ref(inp: &Value) -> Value {
    match get(inp, "ref").as_str() {
        Some(s) => json!((8..=64).contains(&s.len())
            && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')),
        None => json!(false),
    }
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "is_encrypted" => is_encrypted(inp),
        "validate_root_password_strength" => validate_root_password_strength(inp),
        "names_by_ip" => names_by_ip(inp),
        "credential_tail" => credential_tail(inp),
        "valid_port" => valid_port(inp),
        "save_credential" => save_credential(inp),
        "get_ssh_port" => get_ssh_port(inp),
        "update_ssh_port" => update_ssh_port(inp),
        "update_ip" => update_ip(inp),
        "delete_credential" => delete_credential(inp),
        "prune_credentials" => prune_credentials(inp),
        "pending_key" => pending_key(inp),
        "pending_expired" => pending_expired(inp),
        "prune_pending" => prune_pending(inp),
        "valid_pending_ref" => valid_pending_ref(inp),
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
    fn encrypted_and_strength() {
        assert_eq!(is_encrypted(&json!({"value":"enc:v1:fake"})), true);
        assert_eq!(is_encrypted(&json!({"value":null})), false);
        assert_eq!(validate_root_password_strength(
            &json!({"password":"FakePass1234"})), json!([true, ""]));
        assert_eq!(validate_root_password_strength(
            &json!({"password":"Fake123"}))[0], false);
        assert_eq!(validate_root_password_strength(
            &json!({"password":"Fake`Pass1234"}))[0], false);
        assert_eq!(validate_root_password_strength(
            &json!({"password":"123456789012"}))[0], false);
    }
    #[test]
    fn port_and_tail() {
        assert_eq!(valid_port(&json!({"port":16789})), 16789);
        assert_eq!(valid_port(&json!({"port":"22"})), 22);
        assert_eq!(valid_port(&json!({"port":22.9})), 22);
        assert_eq!(valid_port(&json!({"port":0})), Value::Null);
        assert_eq!(valid_port(&json!({"port":true})), 1);
        assert_eq!(credential_tail(&json!({"instance_id":"fakewxyz"})), "wxyz");
        assert_eq!(credential_tail(&json!({"instance_id":null})), "?");
    }
    #[test]
    fn save_update_prune() {
        let inp = json!({"data":{},"instance_id":"i1",
            "password":"FakePass1234","ip":"203.0.113.10","name":"甲机",
            "ssh_port":16789,"updated_at":"2026-12-25T00:00:00+00:00"});
        let data = save_credential(&inp);
        assert_eq!(data["i1"]["ssh_port"], 16789);
        assert_eq!(get_ssh_port(&json!({"entry":data["i1"]})), 16789);
        let inp = json!({"data":data,"instance_id":"i1","ssh_port":16789,
            "updated_at":"later"});
        let out = update_ssh_port(&inp);
        assert_eq!(out[1], true);
        assert_eq!(out[0]["i1"]["updated_at"], "2026-12-25T00:00:00+00:00");
        let inp = json!({"data":out[0],"keep_ids":[]});
        assert_eq!(prune_credentials(&inp)[1], 1);
    }
    #[test]
    fn pending() {
        assert_eq!(pending_key(&json!({"ref":"abcd1234"})), "pending:abcd1234");
        assert_eq!(valid_pending_ref(&json!({"ref":"abcd1234"})), true);
        assert_eq!(valid_pending_ref(&json!({"ref":"ab cd"})), false);
        let inp = json!({"entry":{"updated_at":"2025-12-18T00:00:00+00:00"},
            "now_epoch":1766620800,"max_age":604800});
        assert_eq!(pending_expired(&inp), false);
        let inp = json!({"entry":{"updated_at":"2025-12-17T23:59:59Z"},
            "now_epoch":1766620800,"max_age":604800});
        assert_eq!(pending_expired(&inp), true);
    }
}
