//! batch36 pure logic: oci/grabber (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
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
/// str(v or "") approximation.
fn str_or_empty(v: &Value) -> String {
    if truthy(v) { py_str(v) } else { String::new() }
}

/// Numeric value preserving int/float; bool counts 1/0, else 0.
#[derive(Clone, Copy)]
enum Num { Int(i64), Float(f64) }
fn num(v: &Value) -> Num {
    match v {
        Value::Bool(b) => Num::Int(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Num::Int(i) }
            else if let Some(u) = n.as_u64() {
                if u <= i64::MAX as u64 { Num::Int(u as i64) }
                else { Num::Float(u as f64) }
            } else { Num::Float(n.as_f64().unwrap_or(0.0)) }
        }
        _ => Num::Int(0),
    }
}
impl Num {
    fn as_f64(self) -> f64 {
        match self { Num::Int(i) => i as f64, Num::Float(f) => f }
    }
    fn to_value(self) -> Value {
        match self {
            Num::Int(i) => json!(i),
            Num::Float(f) => json!(f),
        }
    }
    fn add(self, other: Num) -> Num {
        match (self, other) {
            (Num::Int(a), Num::Int(b)) => Num::Int(a + b),
            (a, b) => Num::Float(a.as_f64() + b.as_f64()),
        }
    }
}

fn normalize_targets(target: &Value) -> Value {
    match target {
        Value::String(s) => {
            if s.is_empty() { json!([]) } else { json!([s]) }
        }
        Value::Array(a) => Value::Array(
            a.iter().filter(|t| truthy(t)).cloned().collect()),
        _ => json!([]),
    }
}

fn delay_range(min_delay: &Value, max_delay: &Value) -> Value {
    if truthy(min_delay) && truthy(max_delay) {
        let (lo, hi) = (num(min_delay).as_f64(), num(max_delay).as_f64());
        if lo > hi {
            return json!([false, format!(
                "min_delay（{}）不能大于 max_delay（{}）",
                py_str(min_delay), py_str(max_delay))]);
        }
        return json!([true, (lo + hi) / 2.0, (hi - lo) / 2.0]);
    }
    json!([true, 25, 5])
}

fn assign_public_decision(reserved_id: &Value, reserved_create: &Value,
                          assign: &Value) -> Value {
    if truthy(reserved_id) || truthy(reserved_create) {
        json!(false)
    } else {
        assign.clone()
    }
}

/// Days since 1970-01-01 for a civil date (Howard Hinnant algorithm).
fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn days_in_month(y: i64, m: i64) -> i64 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 { 29 } else { 28 },
        _ => 0,
    }
}
fn digits(s: &str, n: usize) -> Option<i64> {
    if s.len() == n && s.bytes().all(|b| b.is_ascii_digit()) {
        s.parse().ok()
    } else {
        None
    }
}
/// ISO time-created -> epoch seconds (fromisoformat approximation:
/// extended format, optional fraction, Z / numeric offset, naive = UTC).
fn parse_created(value: &Value) -> Option<f64> {
    let raw = value.as_str()?;
    if raw.is_empty() { return None; }
    let text = raw.replace('Z', "+00:00");
    let (date, rest) = if text.len() >= 10 {
        text.split_at(10)
    } else {
        return None;
    };
    let mut dp = date.split('-');
    let year = digits(dp.next()?, 4)?;
    let month = digits(dp.next()?, 2)?;
    let day = digits(dp.next()?, 2)?;
    if dp.next().is_some() || !(1..=12).contains(&month)
        || day < 1 || day > days_in_month(year, month) {
        return None;
    }
    let mut secs = days_from_civil(year, month, day) as f64 * 86400.0;
    if rest.is_empty() {
        return Some(secs);
    }
    // One separator character (T or space in practice), then time.
    let mut chars = rest.chars();
    chars.next()?;
    let time = chars.as_str();
    if time.is_empty() { return None; }
    // Split numeric offset suffix.
    let (time, offset_secs) = match time.rfind(['+', '-']) {
        Some(i) if i > 0 => {
            let (t, off) = time.split_at(i);
            let sign = if off.starts_with('-') { -1.0 } else { 1.0 };
            let body = &off[1..];
            let parts: Vec<&str> = body.split(':').collect();
            let (oh, om, os) = match parts.len() {
                1 if body.len() == 2 => (digits(body, 2)?, 0, 0),
                1 if body.len() == 4 => {
                    (digits(&body[..2], 2)?, digits(&body[2..], 2)?, 0)
                }
                2 => (digits(parts[0], 2)?, digits(parts[1], 2)?, 0),
                3 => (digits(parts[0], 2)?, digits(parts[1], 2)?,
                      digits(parts[2], 2)?),
                _ => return None,
            };
            if oh >= 24 || om >= 60 || os >= 60 { return None; }
            (t, sign * (oh * 3600 + om * 60 + os) as f64)
        }
        _ => (time, 0.0),
    };
    let tp: Vec<&str> = time.split(':').collect();
    if tp.len() < 2 || tp.len() > 3 { return None; }
    let hour = digits(tp[0], 2)?;
    let minute = digits(tp[1], 2)?;
    let (second, frac) = if tp.len() == 3 {
        match tp[2].find(['.', ',']) {
            Some(i) => {
                let (s, f) = tp[2].split_at(i);
                let f = &f[1..];
                if f.is_empty() || f.len() > 6
                    || !f.bytes().all(|b| b.is_ascii_digit()) {
                    return None;
                }
                let mut padded = f.to_string();
                while padded.len() < 6 { padded.push('0'); }
                (digits(s, 2)?, padded.parse::<f64>().ok()? / 1e6)
            }
            None => (digits(tp[2], 2)?, 0.0),
        }
    } else {
        (0, 0.0)
    };
    if hour >= 24 || minute >= 60 || second >= 60 { return None; }
    secs += (hour * 3600 + minute * 60 + second) as f64 + frac - offset_secs;
    Some(secs)
}

fn find_existing(items: &Value, now_epoch: &Value) -> Value {
    let mut candidates: Vec<(Value, Option<f64>)> = Vec::new();
    for item in items_of(items) {
        if !item.is_object() { continue; }
        let id = field(&item, "id");
        if !truthy(&id) { continue; }
        let state = str_or_empty(&field(&item, "lifecycle-state"))
            .to_uppercase();
        if !matches!(state.as_str(),
                     "" | "RUNNING" | "PROVISIONING" | "STARTING") {
            continue;
        }
        let created = parse_created(&field(&item, "time-created"));
        candidates.push((id, created));
    }
    if candidates.is_empty() { return Value::Null; }
    // Sort key (created is None, created) ascending, stable; take last,
    // so unparseable created sorts last and wins.
    candidates.sort_by(|a, b| {
        (a.1.is_none(), a.1.unwrap_or(0.0))
            .partial_cmp(&(b.1.is_none(), b.1.unwrap_or(0.0)))
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let (id, created) = candidates.into_iter().last().unwrap();
    match created {
        None => id,
        Some(created) => {
            let age = num(now_epoch).as_f64() - created;
            if (0.0..=900.0).contains(&age) { id } else { Value::Null }
        }
    }
}

/// json.dumps approximation (default separators, ensure_ascii).
fn py_json_dumps(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(b) => if *b { "true".into() } else { "false".into() },
        Value::Number(_) => py_str(v),
        Value::String(s) => {
            let mut out = String::from("\"");
            for c in s.chars() {
                match c {
                    '"' => out.push_str("\\\""),
                    '\\' => out.push_str("\\\\"),
                    '\n' => out.push_str("\\n"),
                    '\r' => out.push_str("\\r"),
                    '\t' => out.push_str("\\t"),
                    c if (c as u32) < 0x20 =>
                        out.push_str(&format!("\\u{:04x}", c as u32)),
                    c if (c as u32) < 0x7f => out.push(c),
                    c => {
                        let mut buf = [0u16; 2];
                        for unit in c.encode_utf16(&mut buf) {
                            out.push_str(&format!("\\u{:04x}", unit));
                        }
                    }
                }
            }
            out.push('"');
            out
        }
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_json_dumps).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter()
                .map(|(k, val)| format!("{}: {}",
                                        py_json_dumps(&json!(k)),
                                        py_json_dumps(val)))
                .collect::<Vec<_>>().join(", ")),
    }
}

fn grabber_launch_args(cfg: &Value) -> Value {
    let f = |k: &str| field(cfg, k);
    let mut args: Vec<Value> = [
        "compute", "instance", "launch",
        "--compartment-id", &py_str(&f("compartment_id")),
        "--availability-domain", &py_str(&f("availability_domain")),
        "--shape", &py_str(&f("shape")),
        "--image-id", &py_str(&f("image_id")),
        "--subnet-id", &py_str(&f("subnet_id")),
        "--assign-public-ip",
        if truthy(&f("assign_public_ip")) { "true" } else { "false" },
        "--display-name", &py_str(&f("display_name")),
    ].iter().map(|s| json!(s)).collect();
    if truthy(&f("ssh_keys_file")) {
        args.push(json!("--ssh-authorized-keys-file"));
        args.push(json!(py_str(&f("ssh_keys_file"))));
    }
    let shape = str_or_empty(&f("shape"));
    if shape.ends_with(".Flex")
        && !f("ocpus").is_null() && !f("memory_gb").is_null() {
        args.push(json!("--shape-config"));
        args.push(json!(py_json_dumps(&json!({
            "ocpus": f("ocpus"), "memoryInGBs": f("memory_gb")}))));
    }
    if !f("boot_volume_size_gb").is_null() {
        args.push(json!("--boot-volume-size-in-gbs"));
        args.push(json!(py_str(&f("boot_volume_size_gb"))));
    }
    if truthy(&f("assign_ipv6")) {
        args.push(json!("--assign-ipv6-ip"));
        args.push(json!("true"));
    }
    if truthy(&f("user_data_file")) {
        args.push(json!("--user-data-file"));
        args.push(json!(py_str(&f("user_data_file"))));
    }
    for tail in ["--no-retry", "--query", "data.id", "--raw-output"] {
        args.push(json!(tail));
    }
    Value::Array(args)
}

fn listed(shape: &Value) -> Option<&'static str> {
    let text = str_or_empty(shape);
    if text.contains("E2.1.Micro") {
        Some("e2")
    } else if text.contains("A1") {
        Some("a1")
    } else {
        None
    }
}
fn or_default(v: &Value, default: Value) -> Value {
    if truthy(v) { v.clone() } else { default }
}

fn quota_checks(shape: &Value, ocpus: &Value, memory: &Value,
                boot_size: &Value) -> Value {
    let mut checks = match listed(shape) {
        None => return json!([]),
        Some("e2") => vec![json!({
            "kind": "limits", "service": "compute",
            "limit_name": "standard-e2-micro-core-count",
            "need": 1, "unit": "核"})],
        _ => vec![
            json!({"kind": "limits", "service": "compute",
                   "limit_name": "standard-a1-core-count",
                   "need": or_default(ocpus, json!(1)), "unit": "核"}),
            json!({"kind": "limits", "service": "compute",
                   "limit_name": "standard-a1-memory-count",
                   "need": or_default(memory, json!(1)), "unit": "GB"}),
        ],
    };
    checks.push(json!({"kind": "storage", "service": "block-storage",
                       "limit_name": "boot-volume-gb",
                       "need": or_default(boot_size, json!(47)),
                       "unit": "GB"}));
    Value::Array(checks)
}

fn verify_quota(shape: &Value, checks_results: &Value) -> Value {
    if listed(shape).is_none() {
        return json!([false, format!(
            "形状 {} 未列入可核实清单，无法核实配额", py_str(shape))]);
    }
    let mut lines: Vec<String> = Vec::new();
    for r in items_of(checks_results) {
        let f = |k: &str| field(&r, k);
        if f("kind").as_str() == Some("storage") {
            if truthy(&f("error")) {
                return json!([false, format!(
                    "硬盘额度核实失败：{}", py_str(&f("error")))]);
            }
            let avail = num(&f("limit_gb")).add(match num(&f("used_gb")) {
                Num::Int(i) => Num::Int(-i),
                Num::Float(x) => Num::Float(-x),
            });
            lines.push(format!(
                "硬盘：已用 {}GB / 上限 {}GB，余 {}GB，需 {}GB",
                py_str(&f("used_gb")), py_str(&f("limit_gb")),
                py_str(&avail.to_value()), py_str(&f("need"))));
            if avail.as_f64() < num(&f("need")).as_f64() {
                return json!([false,
                              format!("{}；硬盘余量不足", lines.join("；"))]);
            }
        } else {
            if truthy(&f("error")) {
                return json!([false, format!(
                    "{} 核实失败：{}",
                    py_str(&f("limit_name")), py_str(&f("error")))]);
            }
            let avail = or_default(&f("avail"), json!(0));
            lines.push(format!(
                "{}：余 {}{}，已用 {}{}，需 {}{}",
                py_str(&f("limit_name")),
                py_str(&avail), py_str(&f("unit")),
                py_str(&f("used")), py_str(&f("unit")),
                py_str(&f("need")), py_str(&f("unit"))));
            if num(&avail).as_f64() < num(&f("need")).as_f64() {
                return json!([false, format!(
                    "{}；{} 已用完", lines.join("；"),
                    py_str(&f("limit_name")))]);
            }
        }
    }
    json!([true, lines.join("；")])
}

fn normalize_cap(value: &Value) -> Value {
    let v = if value.is_null() { json!(0) } else { value.clone() };
    if !truthy(&v) || v.as_str() == Some("inf") {
        return Value::Null;
    }
    if let Some(n) = v.as_f64() {
        if !v.is_boolean() && n < 0.0 {
            return Value::Null;
        }
    }
    v
}
fn normalize_caps(max_attempts: &Value, max_seconds: &Value) -> Value {
    json!([normalize_cap(max_attempts), normalize_cap(max_seconds)])
}

fn grabber_constants() -> Value {
    json!({"interval": 25, "jitter": 5, "backoff_initial": 60,
           "backoff_max": 600, "target": "7J13", "public_ip_polls": 30,
           "public_ip_interval": 20, "terminate_polls": 40,
           "terminate_interval": 15, "dedup_window": 900,
           "transient_retries": 3, "reserved_suffix": "-ip"})
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "normalize_targets" => normalize_targets(&f("target")),
        "delay_range" => delay_range(&f("min_delay"), &f("max_delay")),
        "assign_public_decision" => assign_public_decision(
            &f("reserved_id"), &f("reserved_create"), &f("assign")),
        "find_existing" => find_existing(&f("items"), &f("now_epoch")),
        "grabber_launch_args" => grabber_launch_args(&f("cfg")),
        "quota_checks" => quota_checks(
            &f("shape"), &f("ocpus"), &f("memory"), &f("boot_size")),
        "verify_quota" => verify_quota(&f("shape"), &f("checks_results")),
        "normalize_caps" => normalize_caps(
            &f("max_attempts"), &f("max_seconds")),
        "grabber_constants" => grabber_constants(),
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

    #[test]
    fn targets_delay_assign() {
        assert_eq!(normalize_targets(&json!("7J13")), json!(["7J13"]));
        assert_eq!(normalize_targets(&json!("")), json!([]));
        assert_eq!(normalize_targets(&json!(["a", "", null, "b"])),
                   json!(["a", "b"]));
        assert_eq!(normalize_targets(&json!(7)), json!([]));
        assert_eq!(delay_range(&json!(20), &json!(30)),
                   json!([true, 25.0, 5.0]));
        assert_eq!(delay_range(&json!(30), &json!(20))[0], json!(false));
        assert_eq!(delay_range(&Value::Null, &json!(30)),
                   json!([true, 25, 5]));
        assert_eq!(assign_public_decision(
            &json!("rsv-1"), &Value::Null, &json!(true)), json!(false));
        assert_eq!(assign_public_decision(
            &Value::Null, &Value::Null, &json!(true)), json!(true));
    }
    #[test]
    fn existing_dedup() {
        // 2026-12-25T00:00:00Z == 1798156800
        let items = json!([
            {"id": "inst-old", "lifecycle-state": "RUNNING",
             "time-created": "2026-12-24T23:00:00Z"},
            {"id": "inst-new", "lifecycle-state": "PROVISIONING",
             "time-created": "2026-12-25T00:00:00+00:00"}]);
        assert_eq!(find_existing(&items, &json!(1798156800 + 900)),
                   json!("inst-new"));
        assert_eq!(find_existing(&items, &json!(1798156800 + 901)),
                   Value::Null);
        let bad = json!([
            {"id": "inst-a", "lifecycle-state": "RUNNING",
             "time-created": "2026-12-25T00:00:00Z"},
            {"id": "inst-b", "lifecycle-state": "STARTING",
             "time-created": "not-a-time"}]);
        assert_eq!(find_existing(&bad, &json!(1798156800)),
                   json!("inst-b"));
        let stopped = json!([{"id": "inst-c",
                              "lifecycle-state": "STOPPED",
                              "time-created": "2026-12-25T00:00:00Z"}]);
        assert_eq!(find_existing(&stopped, &json!(1798156800)),
                   Value::Null);
    }
    #[test]
    fn launch_and_quota() {
        let cfg = json!({"compartment_id": "comp-1",
                         "availability_domain": "AD-1",
                         "shape": "VM.Standard.A1.Flex",
                         "image_id": "img-1", "subnet_id": "sub-1",
                         "assign_public_ip": true,
                         "display_name": "inst-a",
                         "ssh_keys_file": "/tmp/key.pub",
                         "ocpus": 2, "memory_gb": 12,
                         "boot_volume_size_gb": 47});
        let args = grabber_launch_args(&cfg);
        let flat: Vec<&str> = args.as_array().unwrap().iter()
            .map(|v| v.as_str().unwrap()).collect();
        assert!(flat.windows(2).any(|w| w == ["--shape-config",
            "{\"ocpus\": 2, \"memoryInGBs\": 12}"]));
        assert_eq!(&flat[flat.len() - 4..],
                   ["--no-retry", "--query", "data.id", "--raw-output"]);
        let checks = quota_checks(&json!("VM.Standard.A1.Flex"),
                                  &json!(2), &json!(12), &Value::Null);
        assert_eq!(checks.as_array().unwrap().len(), 3);
        assert_eq!(checks[2]["need"], json!(47));
        assert_eq!(quota_checks(&json!("VM.Custom"), &Value::Null,
                                &Value::Null, &Value::Null), json!([]));
    }
    #[test]
    fn verify_caps_constants() {
        let results = json!([
            {"kind": "limits", "limit_name": "standard-a1-core-count",
             "need": 2, "unit": "核", "avail": 2, "used": 2},
            {"kind": "storage", "limit_name": "boot-volume-gb",
             "need": 47, "unit": "GB", "used_gb": 141, "limit_gb": 200}]);
        let ok = verify_quota(&json!("VM.Standard.A1.Flex"), &results);
        assert_eq!(ok[0], json!(true));
        assert!(ok[1].as_str().unwrap().contains("余 59GB"));
        let short = verify_quota(&json!("VM.Standard.E2.1.Micro"), &json!([
            {"kind": "limits",
             "limit_name": "standard-e2-micro-core-count",
             "need": 1, "unit": "核", "avail": 0, "used": 2}]));
        assert_eq!(short[0], json!(false));
        assert!(short[1].as_str().unwrap().ends_with("已用完"));
        assert_eq!(normalize_caps(&json!(100), &json!("inf")),
                   json!([100, null]));
        assert_eq!(normalize_caps(&Value::Null, &json!(-5)),
                   json!([null, null]));
        assert_eq!(grabber_constants()["target"], json!("7J13"));
        assert_eq!(grabber_constants()["dedup_window"], json!(900));
    }
}
