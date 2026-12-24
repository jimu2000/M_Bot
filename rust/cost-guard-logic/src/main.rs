//! M.Bot cost guard pure decision core (P0-1).
//! Python `cost_guard_pure_spec.py` is the sole spec; this binary mirrors
//! it op-for-op behind the schema_version=1 JSON envelope (see ../SCHEMA.md).
//! No network/file/env/system-time access: now and injected lists come
//! from the request input.

use serde_json::{json, Map, Value};
use std::cmp::Ordering;
use std::io::Read;

const BUDGET_SGD: f64 = 1.0;
const A1_OCPU_LIMIT: f64 = 4.0;
const A1_MEM_LIMIT: f64 = 24.0;
const E2_COUNT_LIMIT: usize = 2;
const FREE_SHAPES: [&str; 2] = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"];
const INTERVALS: [i64; 4] = [1, 2, 6, 24];
const ACTIONS: [&str; 2] = ["alert_only", "alert_stop"];
const SCOPES: [&str; 2] = ["paid_only", "include_free"];
const STOP_ORDERS: [&str; 4] = [
    "downscale_delete",
    "downscale_stop",
    "stop_direct",
    "downscale_only",
];
const A1_MIN_OCPU: i64 = 1;
const A1_MIN_MEMORY_GB: i64 = 6;
const RETRIGGER_GUARD_MINUTES: f64 = 10.0;
const COST_INCREASE_EPSILON: f64 = 0.0001;
const MAX_RECORDS: usize = 50;
const MAX_CHECK_LOG: usize = 200;

// ---------- Python value semantics helpers ----------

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

/// Python `==` for JSON values (1 == 1.0 == True).
fn py_eq(a: &Value, b: &Value) -> bool {
    let na = as_num(a);
    let nb = as_num(b);
    if let (Some(x), Some(y)) = (na, nb) {
        return x == y;
    }
    match (a, b) {
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y.iter()).all(|(u, v)| py_eq(u, v))
        }
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len()
                && x.iter()
                    .all(|(k, v)| y.get(k).map(|w| py_eq(v, w)).unwrap_or(false))
        }
        _ => a == b,
    }
}

/// Numeric value if bool/number (Python bool is an int subclass).
fn as_num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        _ => None,
    }
}

fn is_num_like(v: &Value) -> bool {
    matches!(v, Value::Bool(_) | Value::Number(_))
}

/// Python `float(value)`; None on TypeError/ValueError.
fn py_float(v: &Value) -> Option<f64> {
    if let Some(n) = as_num(v) {
        return Some(n);
    }
    if let Value::String(s) = v {
        let t = s.trim();
        return match t {
            "inf" | "+inf" | "Infinity" | "+Infinity" => Some(f64::INFINITY),
            "-inf" | "-Infinity" => Some(f64::NEG_INFINITY),
            "nan" | "NaN" => Some(f64::NAN),
            _ => t.parse::<f64>().ok(),
        };
    }
    None
}

/// Python `int(value)`; None on TypeError/ValueError.
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(i)
            } else if let Some(u) = n.as_u64() {
                i64::try_from(u).ok()
            } else {
                n.as_f64().map(|f| f as i64)
            }
        }
        Value::String(s) => {
            let t = s.trim();
            // Python int() accepts underscores between digits.
            let cleaned: String = t.chars().filter(|c| *c != '_').collect();
            cleaned.parse::<i64>().ok()
        }
        _ => None,
    }
}

/// Python `str(float)` for the magnitudes used in reason text.
fn py_float_str(f: f64) -> String {
    if f.is_nan() {
        return "nan".to_string();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf" } else { "-inf" }.to_string();
    }
    if f == f.trunc() && f.abs() < 1e16 {
        return format!("{:.1}", f);
    }
    let s = format!("{}", f);
    s
}

/// Python `str(value)` approximation for JSON values in reason text.
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".to_string(),
        Value::Bool(b) => if *b { "True" } else { "False" }.to_string(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                py_float_str(n.as_f64().unwrap_or(0.0))
            }
        }
        Value::String(s) => s.clone(),
        Value::Array(a) => {
            let parts: Vec<String> = a.iter().map(py_repr).collect();
            format!("[{}]", parts.join(", "))
        }
        Value::Object(o) => {
            let parts: Vec<String> = o
                .iter()
                .map(|(k, val)| format!("'{}': {}", k, py_repr(val)))
                .collect();
            format!("{{{}}}", parts.join(", "))
        }
    }
}

fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s),
        _ => py_str(v),
    }
}

fn get<'a>(obj: &'a Value, key: &str) -> &'a Value {
    static NULL: Value = Value::Null;
    match obj {
        Value::Object(m) => m.get(key).unwrap_or(&NULL),
        _ => &NULL,
    }
}

fn get_str<'a>(obj: &'a Value, key: &str) -> Option<&'a str> {
    get(obj, key).as_str()
}

/// Python `set(value or [])` membership list: array items, or chars of a
/// string; null/missing -> empty.
fn set_values(v: &Value) -> Vec<Value> {
    match v {
        Value::Array(a) => a.clone(),
        Value::String(s) => s.chars().map(|c| Value::String(c.to_string())).collect(),
        _ => Vec::new(),
    }
}

fn contains(list: &[Value], v: &Value) -> bool {
    list.iter().any(|x| py_eq(x, v))
}

/// Injected external lists (env IPs / never-stop lists), from input only.
#[derive(Default, Clone)]
struct Ctx {
    env_protected_ips: Vec<Value>,
    never_stop_ocids: Vec<Value>,
    never_stop_names: Vec<Value>,
}

fn ctx_from_input(input: &Value) -> Ctx {
    // Mirror run_fixtures dispatch: env list is joined then re-split on
    // comma/space by env_protected_ips().
    let mut env_ips = Vec::new();
    match get(input, "env_protected_ips") {
        Value::Array(a) => {
            for item in a {
                if let Value::String(s) = item {
                    for part in s.split(|c: char| c == ',' || c.is_whitespace()) {
                        if !part.is_empty() {
                            env_ips.push(Value::String(part.to_string()));
                        }
                    }
                }
            }
        }
        Value::String(s) => {
            for part in s.split(|c: char| c == ',' || c.is_whitespace()) {
                if !part.is_empty() {
                    env_ips.push(Value::String(part.to_string()));
                }
            }
        }
        _ => {}
    }
    Ctx {
        env_protected_ips: env_ips,
        never_stop_ocids: set_values(get(input, "never_stop_ocids")),
        never_stop_names: set_values(get(input, "never_stop_names")),
    }
}

fn as_records(v: &Value) -> Result<Vec<Value>, String> {
    match v {
        Value::Null => Ok(Vec::new()),
        Value::Array(a) => {
            for item in a {
                if !item.is_object() {
                    return Err("record is not an object".to_string());
                }
            }
            Ok(a.clone())
        }
        _ => Err("expected an array of records".to_string()),
    }
}

fn set_field(rec: &mut Value, key: &str, val: Value) {
    if let Value::Object(m) = rec {
        m.insert(key.to_string(), val);
    }
}

// ---------- billing helpers (verbatim templates) ----------

fn clean_region(v: &Value) -> Option<String> {
    let s = v.as_str()?;
    let t = s.trim();
    if t.is_empty() {
        None
    } else {
        Some(t.to_string())
    }
}

fn unknown_home_reason(shape: &Value, region: &Value) -> (String, String) {
    (
        format!(
            "拿不到账号 home 区，判定不了 {}（{}）是否免费，只报警不自动停",
            py_str(shape),
            py_str(region)
        ),
        format!(
            "home region unknown, cannot tell whether {} ({}) is free; alert only, never auto-stop",
            py_str(shape),
            py_str(region)
        ),
    )
}

fn cross_region_reason(
    shape: &Value,
    region: &Value,
    home_region: &str,
    over_quota: bool,
) -> (String, String) {
    // Branch order mirrors billing.py excerpt: E2 first, then over_quota,
    // else disk_only (equivalent for A1/E2).
    let shape_s = py_str(shape);
    let region_s = py_str(region);
    if shape_s == "VM.Standard.E2.1.Micro" {
        (
            format!(
                "{} 在非 home 区 {}（home 区 {}），跨区计费证据不足，保守按付费处理（至少硬盘收费）",
                shape_s, region_s, home_region
            ),
            format!(
                "{} is in non-home region {} (home region {}); cross-region billing evidence is insufficient, so it is conservatively treated as paid (at least the boot volume is billed)",
                shape_s, region_s, home_region
            ),
        )
    } else if over_quota {
        (
            format!(
                "{} 跨区（{}，home 区 {}）且超免费总量，计算+硬盘收费",
                shape_s, region_s, home_region
            ),
            format!(
                "{} is cross-region ({}, home region {}) and over the tenant free-quota total; compute and boot volume are billed",
                shape_s, region_s, home_region
            ),
        )
    } else {
        (
            format!(
                "{} 跨区（{}，home 区 {}）：计算在免费额度内免费，只收硬盘费",
                shape_s, region_s, home_region
            ),
            format!(
                "{} is cross-region ({}, home region {}): compute is free within the tenant free quota, the boot volume is billed",
                shape_s, region_s, home_region
            ),
        )
    }
}

// ---------- time parsing (Python _parse_time / fromisoformat subset) ----------

#[derive(Clone, Copy)]
struct ParsedTime {
    epoch_micros: i128,
    year: i64,
    month: u32,
}

fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    let y_adj = if m <= 2 { y - 1 } else { y };
    let era = if y_adj >= 0 { y_adj } else { y_adj - 399 } / 400;
    let yoe = y_adj - era * 400;
    let mp = ((m + 9) % 12) as i64;
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn days_in_month(y: i64, m: u32) -> u32 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 {
                29
            } else {
                28
            }
        }
        _ => 0,
    }
}

/// Parse ISO-8601 like Python datetime.fromisoformat (3.12): date,
/// optional time, fractional seconds, Z or numeric offset; naive = UTC.
fn parse_time_str(s: &str) -> Option<ParsedTime> {
    let bytes = s.as_bytes();
    let digits = |from: usize, len: usize| -> Option<i64> {
        if from + len > bytes.len() {
            return None;
        }
        let part = &s[from..from + len];
        if !part.chars().all(|c| c.is_ascii_digit()) {
            return None;
        }
        part.parse().ok()
    };
    if s.len() < 8 {
        return None;
    }
    let (year, month, day, mut idx);
    if bytes.get(4) == Some(&b'-') {
        year = digits(0, 4)?;
        if bytes.get(7) != Some(&b'-') {
            return None;
        }
        month = digits(5, 2)? as u32;
        day = digits(8, 2)? as u32;
        idx = 10;
    } else {
        year = digits(0, 4)?;
        month = digits(4, 2)? as u32;
        day = digits(6, 2)? as u32;
        idx = 8;
    }
    if !(1..=12).contains(&month) || day == 0 || day > days_in_month(year, month) {
        return None;
    }
    let (mut hh, mut mm, mut ss, mut micros) = (0i64, 0i64, 0i64, 0i64);
    let mut offset_secs: i64 = 0;
    if idx < s.len() {
        let sep = bytes[idx];
        if sep != b'T' && sep != b't' && sep != b' ' {
            return None;
        }
        idx += 1;
        hh = digits(idx, 2)?;
        idx += 2;
        if bytes.get(idx) == Some(&b':') {
            idx += 1;
            mm = digits(idx, 2)?;
            idx += 2;
            if bytes.get(idx) == Some(&b':') {
                idx += 1;
                ss = digits(idx, 2)?;
                idx += 2;
            }
        } else {
            // HHMMSS basic format
            if idx + 2 <= s.len() && s[idx..idx + 2].chars().all(|c| c.is_ascii_digit()) {
                mm = digits(idx, 2)?;
                idx += 2;
                if idx + 2 <= s.len()
                    && s[idx..idx + 2].chars().all(|c| c.is_ascii_digit())
                {
                    ss = digits(idx, 2)?;
                    idx += 2;
                }
            }
        }
        if bytes.get(idx) == Some(&b'.') || bytes.get(idx) == Some(&b',') {
            idx += 1;
            let start = idx;
            while idx < s.len() && bytes[idx].is_ascii_digit() {
                idx += 1;
            }
            if idx == start {
                return None;
            }
            let frac = &s[start..idx];
            let mut padded = frac.to_string();
            while padded.len() < 6 {
                padded.push('0');
            }
            micros = padded[..6].parse().ok()?;
        }
        if hh > 23 || mm > 59 || ss > 60 {
            return None;
        }
        if idx < s.len() {
            match bytes[idx] {
                b'Z' | b'z' => {
                    idx += 1;
                }
                b'+' | b'-' => {
                    let sign: i64 = if bytes[idx] == b'-' { -1 } else { 1 };
                    idx += 1;
                    let oh = digits(idx, 2)?;
                    idx += 2;
                    let mut om = 0i64;
                    let mut osec = 0i64;
                    if bytes.get(idx) == Some(&b':') {
                        idx += 1;
                        om = digits(idx, 2)?;
                        idx += 2;
                        if bytes.get(idx) == Some(&b':') {
                            idx += 1;
                            osec = digits(idx, 2)?;
                            idx += 2;
                        }
                    } else if idx + 2 <= s.len()
                        && s[idx..idx + 2].chars().all(|c| c.is_ascii_digit())
                    {
                        om = digits(idx, 2)?;
                        idx += 2;
                    }
                    if oh > 23 || om > 59 || osec > 59 {
                        return None;
                    }
                    offset_secs = sign * (oh * 3600 + om * 60 + osec);
                }
                _ => return None,
            }
        }
    }
    if idx != s.len() {
        return None;
    }
    let days = days_from_civil(year, month, day) as i128;
    let epoch_micros = ((days * 86400 + (hh * 3600 + mm * 60 + ss - offset_secs) as i128)
        * 1_000_000)
        + micros as i128;
    Some(ParsedTime {
        epoch_micros,
        year,
        month,
    })
}

/// Python `_parse_time`: falsy -> None, parse failure -> None.
fn parse_time(v: &Value) -> Option<ParsedTime> {
    if !truthy(v) {
        return None;
    }
    parse_time_str(&py_str(v))
}

// ---------- normalize ----------

fn clean_threshold(v: &Value) -> Option<f64> {
    if matches!(v, Value::Bool(_)) {
        return None;
    }
    let n = py_float(v)?;
    if !n.is_finite() || n <= 0.0 || n > 100000.0 {
        return None;
    }
    // Python round(n, 4): correctly-rounded decimal of the binary value.
    format!("{:.4}", n).parse::<f64>().ok()
}

fn clean_protected(v: &Value) -> Vec<Value> {
    let arr = match v {
        Value::Array(a) => a,
        _ => return Vec::new(),
    };
    let mut out: Vec<String> = Vec::new();
    for entry in arr {
        let text = if truthy(entry) {
            py_str(entry).trim().to_string()
        } else {
            String::new()
        };
        if !text.is_empty() && text.chars().count() <= 255 && !out.contains(&text) {
            out.push(text);
        }
        if out.len() >= 100 {
            break;
        }
    }
    out.into_iter().map(Value::String).collect()
}

fn profiles_list(v: &Value) -> Vec<String> {
    match v {
        Value::Array(a) => a
            .iter()
            .map(|x| match x {
                Value::String(s) => s.clone(),
                other => py_str(other),
            })
            .collect(),
        Value::String(s) => s.chars().map(|c| c.to_string()).collect(),
        _ => Vec::new(),
    }
}

fn default_cost_guard(profiles: &[String]) -> Map<String, Value> {
    let mut thresholds = Map::new();
    for name in profiles {
        thresholds.insert(name.clone(), json!(BUDGET_SGD));
    }
    let mut cfg = Map::new();
    cfg.insert("enabled".into(), json!(false));
    cfg.insert("check_interval_hours".into(), json!(1));
    cfg.insert("action".into(), json!("alert_stop"));
    cfg.insert("scope".into(), json!("paid_only"));
    cfg.insert("stop_order".into(), json!("downscale_delete"));
    cfg.insert("protected_last_downscale".into(), json!(true));
    cfg.insert("release_unbound_ips".into(), json!(false));
    cfg.insert("delete_excess_volumes".into(), json!(false));
    cfg.insert("thresholds".into(), Value::Object(thresholds));
    cfg.insert("protected".into(), json!([]));
    cfg.insert("chat_id".into(), Value::Null);
    cfg.insert("last_checked_at".into(), Value::Null);
    cfg.insert("last_triggered_by_profile".into(), json!({}));
    cfg.insert("records".into(), json!([]));
    cfg.insert("check_log".into(), json!([]));
    cfg
}

fn normalize_cost_guard(raw: &Value, profiles_v: &Value) -> Value {
    let profiles = profiles_list(profiles_v);
    let mut cfg = default_cost_guard(&profiles);
    let raw_obj = match raw {
        Value::Object(m) => m,
        _ => return Value::Object(cfg),
    };
    let raw_v = Value::Object(raw_obj.clone());
    let enabled = truthy(get(&raw_v, "enabled"));
    cfg.insert("enabled".into(), json!(enabled));
    let interval = py_int(get(&raw_v, "check_interval_hours")).unwrap_or(1);
    cfg.insert(
        "check_interval_hours".into(),
        json!(if INTERVALS.contains(&interval) { interval } else { 1 }),
    );
    let pick = |key: &str, allowed: &[&str], fallback: &str| -> Value {
        let v = get(&raw_v, key);
        if let Value::String(s) = v {
            if allowed.contains(&s.as_str()) {
                return v.clone();
            }
        }
        json!(fallback)
    };
    cfg.insert("action".into(), pick("action", &ACTIONS, "alert_stop"));
    cfg.insert("scope".into(), pick("scope", &SCOPES, "paid_only"));
    let legacy_enabled = enabled && !raw_obj.contains_key("stop_order");
    cfg.insert(
        "stop_order".into(),
        pick(
            "stop_order",
            &STOP_ORDERS,
            if legacy_enabled {
                "downscale_stop"
            } else {
                "downscale_delete"
            },
        ),
    );
    let pld = if raw_obj.contains_key("protected_last_downscale") {
        truthy(get(&raw_v, "protected_last_downscale"))
    } else {
        !legacy_enabled
    };
    cfg.insert("protected_last_downscale".into(), json!(pld));
    cfg.insert(
        "release_unbound_ips".into(),
        json!(truthy(get(&raw_v, "release_unbound_ips"))),
    );
    cfg.insert(
        "delete_excess_volumes".into(),
        json!(truthy(get(&raw_v, "delete_excess_volumes"))),
    );
    if let Value::Object(thresholds) = get(&raw_v, "thresholds") {
        let mut out = match cfg.get("thresholds").cloned() {
            Some(Value::Object(m)) => m,
            _ => Map::new(),
        };
        for name in profiles.iter() {
            if let Some(cleaned) = thresholds.get(name).and_then(clean_threshold) {
                out.insert(name.clone(), json!(cleaned));
            }
        }
        cfg.insert("thresholds".into(), Value::Object(out));
    }
    cfg.insert(
        "protected".into(),
        Value::Array(clean_protected(get(&raw_v, "protected"))),
    );
    cfg.insert("chat_id".into(), get(&raw_v, "chat_id").clone());
    cfg.insert(
        "last_checked_at".into(),
        get(&raw_v, "last_checked_at").clone(),
    );
    let triggered = get(&raw_v, "last_triggered_by_profile");
    cfg.insert(
        "last_triggered_by_profile".into(),
        if triggered.is_object() {
            triggered.clone()
        } else {
            json!({})
        },
    );
    let tail = |v: &Value, max: usize| -> Value {
        match v {
            Value::Array(a) => {
                let start = a.len().saturating_sub(max);
                Value::Array(a[start..].to_vec())
            }
            _ => json!([]),
        }
    };
    cfg.insert("records".into(), tail(get(&raw_v, "records"), MAX_RECORDS));
    cfg.insert(
        "check_log".into(),
        tail(get(&raw_v, "check_log"), MAX_CHECK_LOG),
    );
    Value::Object(cfg)
}

// ---------- protection / classification ----------

fn is_protected_instance(inst: &Value, cfg: &Value, ctx: &Ctx) -> bool {
    if !inst.is_object() {
        return false;
    }
    let entries = set_values(get(cfg, "protected"));
    let id = get(inst, "id");
    if truthy(id) && contains(&entries, id) {
        return true;
    }
    if contains(&ctx.never_stop_ocids, id) {
        return true;
    }
    let name = {
        let n = get(inst, "display-name");
        if truthy(n) {
            n.clone()
        } else {
            get(inst, "name").clone()
        }
    };
    if truthy(&name) && (contains(&entries, &name) || contains(&ctx.never_stop_names, &name)) {
        return true;
    }
    let ip = {
        let p = get(inst, "public-ip");
        if truthy(p) {
            p.clone()
        } else {
            get(inst, "public_ip").clone()
        }
    };
    if truthy(&ip) && (contains(&entries, &ip) || contains(&ctx.env_protected_ips, &ip)) {
        return true;
    }
    false
}

fn resolve_home_region(records: &[Value], home_region: &Value) -> Option<String> {
    if let Some(h) = clean_region(home_region) {
        return Some(h);
    }
    for rec in records {
        if rec.is_object() {
            if let Some(h) = clean_region(get(rec, "home_region")) {
                return Some(h);
            }
        }
    }
    None
}

fn is_cross_region(rec: &Value, home_region: &Option<String>) -> bool {
    match (home_region, clean_region(get(rec, "region"))) {
        (Some(home), Some(region)) => &region != home,
        _ => false,
    }
}

fn time_key(rec: &Value) -> String {
    let t = get(rec, "time-created");
    if truthy(t) {
        py_str(t)
    } else {
        String::new()
    }
}

fn classify_instances(instances: Vec<Value>, home_region_v: &Value) -> Vec<Value> {
    let home_region = resolve_home_region(&instances, home_region_v);
    let mut out: Vec<Value> = Vec::with_capacity(instances.len());
    for inst in &instances {
        let mut rec = inst.clone();
        let cross = is_cross_region(&rec, &home_region);
        set_field(&mut rec, "classification", json!("not_running"));
        set_field(&mut rec, "reason", json!("非运行中"));
        set_field(&mut rec, "reason_en", json!("not running"));
        set_field(
            &mut rec,
            "home_region",
            home_region.clone().map(Value::String).unwrap_or(Value::Null),
        );
        set_field(&mut rec, "cross_region", json!(cross));
        out.push(rec);
    }
    let running: Vec<usize> = out
        .iter()
        .enumerate()
        .filter(|(_, r)| get_str(r, "lifecycle-state") == Some("RUNNING"))
        .map(|(i, _)| i)
        .collect();
    for &i in &running {
        let shape = get(&out[i], "shape").clone();
        if !FREE_SHAPES.contains(&py_str(&shape).as_str())
            || !matches!(&shape, Value::String(s) if FREE_SHAPES.contains(&s.as_str()))
        {
            let reason = format!("非免费规格 {}", py_str(&shape));
            let reason_en = format!("non-free shape {}", py_str(&shape));
            set_field(&mut out[i], "classification", json!("paid"));
            set_field(&mut out[i], "reason", json!(reason));
            set_field(&mut out[i], "reason_en", json!(reason_en));
        }
    }
    // split_free(shape) -> (cross, home, unknown) indices, with side effects
    let split_free = |out: &mut Vec<Value>, shape: &str| -> (Vec<usize>, Vec<usize>, Vec<usize>) {
        let (mut cross, mut home, mut unknown) = (Vec::new(), Vec::new(), Vec::new());
        for &i in &running {
            if get_str(&out[i], "shape") != Some(shape) {
                continue;
            }
            let region_v = get(&out[i], "region").clone();
            if home_region.is_none() || clean_region(&region_v).is_none() {
                let (reason, reason_en) =
                    unknown_home_reason(&Value::String(shape.to_string()), &region_v);
                set_field(&mut out[i], "classification", json!("uncertain"));
                set_field(&mut out[i], "reason", json!(reason));
                set_field(&mut out[i], "reason_en", json!(reason_en));
                unknown.push(i);
            } else if region_v.as_str() != home_region.as_deref() {
                set_field(&mut out[i], "cross_region", json!(true));
                if shape == "VM.Standard.E2.1.Micro" {
                    let (reason, reason_en) = cross_region_reason(
                        &Value::String(shape.to_string()),
                        &region_v,
                        home_region.as_deref().unwrap_or(""),
                        false,
                    );
                    set_field(&mut out[i], "classification", json!("paid"));
                    set_field(&mut out[i], "billing_kind", json!("cross_e2_uncertain"));
                    set_field(&mut out[i], "reason", json!(reason));
                    set_field(&mut out[i], "reason_en", json!(reason_en));
                }
                cross.push(i);
            } else {
                home.push(i);
            }
        }
        (cross, home, unknown)
    };

    let (cross_a1, home_a1, _unknown_a1) = split_free(&mut out, "VM.Standard.A1.Flex");
    let mut a1: Vec<usize> = cross_a1.iter().chain(home_a1.iter()).cloned().collect();
    let a1_missing_time = a1.iter().any(|&i| !truthy(get(&out[i], "time-created")));
    // stable sort by time-created or "9999"
    a1.sort_by(|&a, &b| {
        let ka = {
            let t = get(&out[a], "time-created");
            if truthy(t) { py_str(t) } else { "9999".to_string() }
        };
        let kb = {
            let t = get(&out[b], "time-created");
            if truthy(t) { py_str(t) } else { "9999".to_string() }
        };
        ka.cmp(&kb)
    });
    let mut used_ocpu = 0.0f64;
    let mut used_mem = 0.0f64;
    let mut allocation_unknown = false;
    for &i in &a1 {
        let shape_config = get(&out[i], "shape-config").clone();
        let ocpus_v = get(&shape_config, "ocpus").clone();
        let mem_v = get(&shape_config, "memory-in-gbs").clone();
        if ocpus_v.is_null() || mem_v.is_null() {
            set_field(&mut out[i], "classification", json!("uncertain"));
            set_field(
                &mut out[i],
                "reason",
                json!("A1 规格配置缺失，判定不了是否超免费额度"),
            );
            set_field(
                &mut out[i],
                "reason_en",
                json!("A1 shape config missing; cannot tell whether it exceeds the free quota"),
            );
            allocation_unknown = true;
            continue;
        }
        if (allocation_unknown || (a1_missing_time && a1.len() > 1)) && a1.len() > 1 {
            set_field(&mut out[i], "classification", json!("uncertain"));
            set_field(
                &mut out[i],
                "reason",
                json!("A1 免费额度归属不明（有实例缺创建时间/规格）"),
            );
            set_field(
                &mut out[i],
                "reason_en",
                json!("A1 free-quota allocation unclear (an instance lacks creation time or shape config)"),
            );
            continue;
        }
        let ocpus = as_num(&ocpus_v).unwrap_or(0.0);
        let mem = as_num(&mem_v).unwrap_or(0.0);
        let within = used_ocpu + ocpus <= A1_OCPU_LIMIT && used_mem + mem <= A1_MEM_LIMIT;
        set_field(&mut out[i], "compute_free", json!(within));
        let cross = truthy(get(&out[i], "cross_region"));
        if cross {
            let region_v = get(&out[i], "region").clone();
            let (reason, reason_en) = cross_region_reason(
                &Value::String("VM.Standard.A1.Flex".to_string()),
                &region_v,
                home_region.as_deref().unwrap_or(""),
                !within,
            );
            set_field(&mut out[i], "classification", json!("paid"));
            set_field(
                &mut out[i],
                "billing_kind",
                json!(if within { "disk_only" } else { "compute_and_disk" }),
            );
            set_field(&mut out[i], "reason", json!(reason));
            set_field(&mut out[i], "reason_en", json!(reason_en));
        } else if within {
            set_field(&mut out[i], "classification", json!("free"));
            set_field(
                &mut out[i],
                "reason",
                json!("A1 在租户 4 OCPU / 24GB 免费额度内"),
            );
            set_field(
                &mut out[i],
                "reason_en",
                json!("A1 within the tenant 4 OCPU / 24 GB free quota"),
            );
        } else {
            let reason = format!(
                "A1 超租户免费额度总量（{} OCPU / {} GB，免费额度已被占用 {} OCPU / {} GB）",
                py_str(&ocpus_v),
                py_str(&mem_v),
                py_float_str(used_ocpu),
                py_float_str(used_mem)
            );
            let reason_en = format!(
                "A1 over the tenant free-quota total ({} OCPU / {} GB; quota already used {} OCPU / {} GB)",
                py_str(&ocpus_v),
                py_str(&mem_v),
                py_float_str(used_ocpu),
                py_float_str(used_mem)
            );
            set_field(&mut out[i], "classification", json!("paid"));
            set_field(&mut out[i], "billing_kind", json!("compute_and_disk"));
            set_field(&mut out[i], "reason", json!(reason));
            set_field(&mut out[i], "reason_en", json!(reason_en));
        }
        used_ocpu += ocpus;
        used_mem += mem;
    }

    let (_cross_e2, e2, _unknown_e2) = split_free(&mut out, "VM.Standard.E2.1.Micro");
    if e2.len() <= E2_COUNT_LIMIT {
        for &i in &e2 {
            set_field(&mut out[i], "classification", json!("free"));
            set_field(&mut out[i], "reason", json!("E2.1.Micro 在 home 区免费 2 台内"));
            set_field(
                &mut out[i],
                "reason_en",
                json!("E2.1.Micro within the home-region free 2 instances"),
            );
        }
    } else if e2.iter().any(|&i| !truthy(get(&out[i], "time-created"))) {
        for &i in &e2 {
            set_field(&mut out[i], "classification", json!("uncertain"));
            set_field(
                &mut out[i],
                "reason",
                json!("E2 超 2 台但有实例缺创建时间，判定不了哪台超额"),
            );
            set_field(
                &mut out[i],
                "reason_en",
                json!("more than 2 home-region E2 instances but one lacks creation time; cannot tell which is over quota"),
            );
        }
    } else {
        let mut sorted = e2.clone();
        sorted.sort_by(|&a, &b| time_key(&out[a]).cmp(&time_key(&out[b])));
        for (idx, &i) in sorted.iter().enumerate() {
            if idx < E2_COUNT_LIMIT {
                set_field(&mut out[i], "classification", json!("free"));
                set_field(&mut out[i], "reason", json!("E2.1.Micro 在 home 区免费 2 台内"));
                set_field(
                    &mut out[i],
                    "reason_en",
                    json!("E2.1.Micro within the home-region free 2 instances"),
                );
            } else {
                set_field(&mut out[i], "classification", json!("paid"));
                set_field(&mut out[i], "reason", json!("E2.1.Micro 超 home 区免费 2 台"));
                set_field(
                    &mut out[i],
                    "reason_en",
                    json!("E2.1.Micro over the home-region free 2 instances"),
                );
            }
        }
    }
    out
}

// ---------- ordering / selection ----------

fn newest_first_idx(records: &[Value], idxs: &[usize]) -> Vec<usize> {
    let mut v = idxs.to_vec();
    // Python: sorted(key=(bool(time), time or ""), reverse=True), stable.
    v.sort_by(|&a, &b| {
        let ha = truthy(get(&records[a], "time-created"));
        let hb = truthy(get(&records[b], "time-created"));
        match hb.cmp(&ha) {
            Ordering::Equal => time_key(&records[b]).cmp(&time_key(&records[a])),
            other => other,
        }
    });
    v
}

fn target_group(rec: &Value, home_region: &Option<String>) -> i64 {
    if get_str(rec, "classification") == Some("paid")
        && (truthy(get(rec, "cross_region")) || is_cross_region(rec, home_region))
    {
        0
    } else if get_str(rec, "classification") == Some("paid") {
        1
    } else {
        2
    }
}

fn prioritize_idx(records: &[Value], idxs: &[usize], home_region: &Option<String>) -> Vec<usize> {
    let mut v = newest_first_idx(records, idxs);
    v.sort_by_key(|&i| target_group(&records[i], home_region));
    v
}

fn pick(records: &[Value], idxs: &[usize]) -> Vec<Value> {
    idxs.iter().map(|&i| records[i].clone()).collect()
}

fn select_stop_idx(
    classified: &[Value],
    cfg: &Value,
    home_region: &Option<String>,
    ctx: &Ctx,
) -> (Vec<usize>, Vec<usize>, Vec<usize>) {
    let (mut targets, mut skipped, mut uncertain) = (Vec::new(), Vec::new(), Vec::new());
    for (i, rec) in classified.iter().enumerate() {
        if get_str(rec, "classification") == Some("uncertain") {
            uncertain.push(i);
            continue;
        }
        let wanted = get_str(rec, "classification") == Some("paid")
            || (get_str(cfg, "scope") == Some("include_free")
                && get_str(rec, "classification") == Some("free"));
        if !wanted {
            continue;
        }
        if is_protected_instance(rec, cfg, ctx) {
            skipped.push(i);
        } else {
            targets.push(i);
        }
    }
    (
        prioritize_idx(classified, &targets, home_region),
        newest_first_idx(classified, &skipped),
        newest_first_idx(classified, &uncertain),
    )
}

fn shape_spec(rec: &Value) -> (Value, Value) {
    let cfg = get(rec, "shape-config");
    (get(cfg, "ocpus").clone(), get(cfg, "memory-in-gbs").clone())
}

fn a1_totals(classified: &[Value]) -> (f64, f64) {
    let (mut total_ocpu, mut total_mem) = (0.0f64, 0.0f64);
    for rec in classified {
        if get_str(rec, "shape") != Some("VM.Standard.A1.Flex")
            || get_str(rec, "lifecycle-state") != Some("RUNNING")
        {
            continue;
        }
        let (ocpus, mem) = shape_spec(rec);
        if is_num_like(&ocpus) && is_num_like(&mem) {
            total_ocpu += as_num(&ocpus).unwrap_or(0.0);
            total_mem += as_num(&mem).unwrap_or(0.0);
        }
    }
    (total_ocpu, total_mem)
}

fn plan_downscale(
    classified: &[Value],
    targets: &[Value],
    protected: bool,
    home_region_v: &Value,
) -> Vec<Value> {
    let combined: Vec<Value> = classified.iter().chain(targets.iter()).cloned().collect();
    let home_region = resolve_home_region(&combined, home_region_v);
    let (mut total_ocpu, mut total_mem) = a1_totals(classified);

    let make_action = |rec: &Value, to_ocpu: i64, to_mem: i64| -> Value {
        let cross = target_group(rec, &home_region) == 0;
        let (from_ocpu, from_mem) = shape_spec(rec);
        let name = {
            let n = get(rec, "display-name");
            if truthy(n) {
                n.clone()
            } else {
                let n2 = get(rec, "name");
                if truthy(n2) {
                    n2.clone()
                } else {
                    json!("?")
                }
            }
        };
        let mut reason = get(rec, "reason").clone();
        let mut reason_en = get(rec, "reason_en").clone();
        if cross {
            reason = json!(format!(
                "{}；跨区 A1 降配后仍有硬盘费，优先进入删除/停机步",
                if truthy(&reason) { py_str(&reason) } else { String::new() }
            ));
            reason_en = json!(format!(
                "{}; a cross-region A1 still bills its boot volume after downscaling and is deleted/stopped first",
                if truthy(&reason_en) {
                    py_str(&reason_en)
                } else {
                    String::new()
                }
            ));
        }
        json!({
            "instance_id": get(rec, "id").clone(),
            "name": name,
            "region": get(rec, "region").clone(),
            "home_region": home_region.clone().map(Value::String).unwrap_or(Value::Null),
            "cross_region": cross,
            "from_ocpu": from_ocpu,
            "from_memory_gb": from_mem,
            "to_ocpu": to_ocpu,
            "to_memory_gb": to_mem,
            "reason": reason,
            "reason_en": reason_en,
        })
    };

    let all_idx: Vec<usize> = (0..targets.len()).collect();
    if protected && total_ocpu <= A1_OCPU_LIMIT && total_mem <= A1_MEM_LIMIT {
        for i in prioritize_idx(targets, &all_idx, &home_region) {
            let rec = &targets[i];
            if get_str(rec, "shape") != Some("VM.Standard.A1.Flex")
                || get_str(rec, "classification") == Some("uncertain")
            {
                continue;
            }
            let (from_ocpu_v, from_mem_v) = shape_spec(rec);
            if !is_num_like(&from_ocpu_v) || !is_num_like(&from_mem_v) {
                continue;
            }
            let from_ocpu = as_num(&from_ocpu_v).unwrap_or(0.0);
            let from_mem = as_num(&from_mem_v).unwrap_or(0.0);
            let to_ocpu = (from_ocpu as i64).min(A1_MIN_OCPU);
            let to_mem = (from_mem as i64).min(A1_MIN_MEMORY_GB);
            if to_ocpu as f64 == from_ocpu && to_mem as f64 == from_mem {
                continue;
            }
            return vec![make_action(rec, to_ocpu, to_mem)];
        }
        return Vec::new();
    }

    let mut actions = Vec::new();
    for i in prioritize_idx(targets, &all_idx, &home_region) {
        let rec = &targets[i];
        let class_ok = if protected {
            get_str(rec, "classification") != Some("uncertain")
        } else {
            get_str(rec, "classification") == Some("paid")
        };
        if get_str(rec, "shape") != Some("VM.Standard.A1.Flex") || !class_ok {
            continue;
        }
        let (from_ocpu_v, from_mem_v) = shape_spec(rec);
        if !is_num_like(&from_ocpu_v) || !is_num_like(&from_mem_v) {
            continue;
        }
        if get_str(rec, "billing_kind") == Some("disk_only") {
            continue;
        }
        let from_ocpu = as_num(&from_ocpu_v).unwrap_or(0.0);
        let from_mem = as_num(&from_mem_v).unwrap_or(0.0);
        if target_group(rec, &home_region) == 0 {
            let to_ocpu = (from_ocpu as i64).min(A1_MIN_OCPU);
            let to_mem = (from_mem as i64).min(A1_MIN_MEMORY_GB);
            if to_ocpu as f64 == from_ocpu && to_mem as f64 == from_mem {
                continue;
            }
            actions.push(make_action(rec, to_ocpu, to_mem));
            continue;
        }
        let excess_ocpu = (total_ocpu - A1_OCPU_LIMIT).max(0.0);
        let excess_mem = (total_mem - A1_MEM_LIMIT).max(0.0);
        if excess_ocpu <= 0.0 && excess_mem <= 0.0 {
            continue;
        }
        let mut to_ocpu_f = from_ocpu;
        let mut to_mem_f = from_mem;
        if excess_ocpu > 0.0 {
            to_ocpu_f = ((from_ocpu - excess_ocpu) as i64).max(A1_MIN_OCPU) as f64;
            to_ocpu_f = (from_ocpu as i64).min(to_ocpu_f as i64) as f64;
        }
        if excess_mem > 0.0 {
            to_mem_f = ((from_mem - excess_mem) as i64).max(A1_MIN_MEMORY_GB) as f64;
            to_mem_f = (from_mem as i64).min(to_mem_f as i64) as f64;
        }
        if to_ocpu_f == from_ocpu && to_mem_f == from_mem {
            continue;
        }
        actions.push(make_action(rec, to_ocpu_f as i64, to_mem_f as i64));
        total_ocpu -= from_ocpu - to_ocpu_f;
        total_mem -= from_mem - to_mem_f;
    }
    actions
}

fn select_final_targets(
    classified_in: &[Value],
    cfg: &Value,
    initial_targets: &[Value],
    home_region_v: &Value,
    ctx: &Ctx,
) -> Vec<Value> {
    let combined: Vec<Value> = classified_in
        .iter()
        .chain(initial_targets.iter())
        .cloned()
        .collect();
    let home_region = resolve_home_region(&combined, home_region_v);
    let order = {
        let o = get(cfg, "stop_order");
        if truthy(o) {
            py_str(o)
        } else {
            "downscale_delete".to_string()
        }
    };
    if order == "downscale_only" {
        return Vec::new();
    }
    let init_idx: Vec<usize> = (0..initial_targets.len()).collect();
    if order == "stop_direct" {
        return pick(
            initial_targets,
            &prioritize_idx(initial_targets, &init_idx, &home_region),
        );
    }
    let initially_paid = initial_targets
        .iter()
        .any(|r| get_str(r, "classification") == Some("paid"));
    let mut classified: Vec<Value> = classified_in.to_vec();
    let mut reclassified = classify_instances(
        classified.clone(),
        &home_region.clone().map(Value::String).unwrap_or(Value::Null),
    );
    // by_id: last original with a given id wins (dict construction).
    let find_original = |classified: &[Value], id: &Value| -> Option<usize> {
        classified
            .iter()
            .rposition(|r| py_eq(get(r, "id"), id))
    };
    for rec in reclassified.iter_mut() {
        let id = get(rec, "id").clone();
        if let Some(oi) = find_original(&classified, &id) {
            let ip_unknown = truthy(get(&classified[oi], "ip_unknown"));
            if ip_unknown
                && matches!(get_str(rec, "classification"), Some("paid") | Some("free"))
            {
                set_field(rec, "classification", json!("uncertain"));
                set_field(rec, "reason", json!("公网 IP 查不到，保护名单核对不了"));
                set_field(
                    rec,
                    "reason_en",
                    json!("public IP unknown; cannot verify the protected list"),
                );
            }
            for key in [
                "classification",
                "reason",
                "reason_en",
                "cross_region",
                "billing_kind",
                "compute_free",
                "home_region",
            ] {
                let v = get(rec, key).clone();
                set_field(&mut classified[oi], key, v);
            }
        }
    }
    let mut cfg_paid = cfg.clone();
    set_field(&mut cfg_paid, "scope", json!("paid_only"));
    let (remaining_idx, _skipped, _uncertain) =
        select_stop_idx(&reclassified, &cfg_paid, &home_region, ctx);
    // Map remaining back to original records (synced), else reclassified.
    let mut remaining: Vec<Value> = Vec::new();
    for &ri in &remaining_idx {
        let id = get(&reclassified[ri], "id").clone();
        match find_original(&classified, &id) {
            Some(oi) => remaining.push(classified[oi].clone()),
            None => remaining.push(reclassified[ri].clone()),
        }
    }
    if remaining.is_empty() {
        if !initially_paid && get_str(cfg, "scope") == Some("include_free") {
            return pick(
                initial_targets,
                &prioritize_idx(initial_targets, &init_idx, &home_region),
            );
        }
        return Vec::new();
    }
    let (mut total_ocpu, mut total_mem) = a1_totals(&classified);
    let mut e2_running: i64 = classified
        .iter()
        .filter(|r| {
            get_str(r, "shape") == Some("VM.Standard.E2.1.Micro")
                && get_str(r, "lifecycle-state") == Some("RUNNING")
                && (home_region.is_none()
                    || get(r, "region").as_str() == home_region.as_deref())
        })
        .count() as i64;
    let rem_idx: Vec<usize> = (0..remaining.len()).collect();
    let mut final_targets = Vec::new();
    for i in prioritize_idx(&remaining, &rem_idx, &home_region) {
        let rec = remaining[i].clone();
        let shape = get_str(&rec, "shape").map(|s| s.to_string());
        let cross = target_group(&rec, &home_region) == 0;
        if shape.as_deref() == Some("VM.Standard.A1.Flex") && !cross {
            if total_ocpu <= A1_OCPU_LIMIT && total_mem <= A1_MEM_LIMIT {
                continue;
            }
            let (ocpus, mem) = shape_spec(&rec);
            final_targets.push(rec);
            if is_num_like(&ocpus) {
                total_ocpu -= as_num(&ocpus).unwrap_or(0.0);
            }
            if is_num_like(&mem) {
                total_mem -= as_num(&mem).unwrap_or(0.0);
            }
        } else if shape.as_deref() == Some("VM.Standard.E2.1.Micro") && !cross {
            if e2_running <= E2_COUNT_LIMIT as i64 {
                continue;
            }
            final_targets.push(rec);
            e2_running -= 1;
        } else {
            let is_a1 = shape.as_deref() == Some("VM.Standard.A1.Flex");
            let (ocpus, mem) = shape_spec(&rec);
            final_targets.push(rec);
            if is_a1 {
                if is_num_like(&ocpus) {
                    total_ocpu -= as_num(&ocpus).unwrap_or(0.0);
                }
                if is_num_like(&mem) {
                    total_mem -= as_num(&mem).unwrap_or(0.0);
                }
            }
        }
    }
    final_targets
}

fn protected_candidates(
    classified: &[Value],
    cfg: &Value,
    home_region_v: &Value,
    ctx: &Ctx,
) -> Vec<Value> {
    if classified.iter().any(|r| {
        get_str(r, "classification") == Some("uncertain")
            && get_str(r, "lifecycle-state") == Some("RUNNING")
    }) {
        return Vec::new();
    }
    let home_region = resolve_home_region(classified, home_region_v);
    let idxs: Vec<usize> = classified
        .iter()
        .enumerate()
        .filter(|(_, r)| {
            get_str(r, "lifecycle-state") == Some("RUNNING")
                && get_str(r, "shape") == Some("VM.Standard.A1.Flex")
                && get_str(r, "classification") != Some("uncertain")
                && is_protected_instance(r, cfg, ctx)
        })
        .map(|(i, _)| i)
        .collect();
    pick(classified, &prioritize_idx(classified, &idxs, &home_region))
}

fn cost_guard_due(cfg: &Value, now_v: &Value) -> Result<bool, String> {
    if !truthy(get(cfg, "enabled")) {
        return Ok(false);
    }
    let now = parse_time(now_v).ok_or_else(|| "now is required and must be ISO-8601".to_string())?;
    let last = parse_time(get(cfg, "last_checked_at"));
    let last = match last {
        None => return Ok(true),
        Some(l) => l,
    };
    let interval_v = get(cfg, "check_interval_hours");
    let hours = if truthy(interval_v) {
        py_float(interval_v).ok_or_else(|| "check_interval_hours not numeric".to_string())?
    } else {
        1.0
    };
    let diff_micros = now.epoch_micros - last.epoch_micros;
    Ok(diff_micros as f64 >= hours * 3600.0 * 1_000_000.0)
}

#[allow(clippy::too_many_arguments)]
fn trigger_decision(
    cfg: &Value,
    profile: &Value,
    now_v: &Value,
    cost_v: &Value,
    classified: &[Value],
    targets: &[Value],
    force: bool,
    home_region_v: &Value,
    ctx: &Ctx,
) -> Result<Value, String> {
    let now = parse_time(now_v).ok_or_else(|| "now is required and must be ISO-8601".to_string())?;
    let triggered = get(cfg, "last_triggered_by_profile");
    let entry = if triggered.is_object() {
        get(triggered, &py_str(profile)).clone()
    } else {
        Value::Null
    };
    let month_now = format!("{:04}-{:02}", now.year, now.month);
    if force || !entry.is_object() || get_str(&entry, "month") != Some(month_now.as_str()) {
        return Ok(json!({
            "should_trigger": true,
            "info": {"cost_increased": true, "new_targets": true, "reason": "first_or_forced"}
        }));
    }
    let last_cost = py_float(get(&entry, "cost"));
    let cost = py_float(cost_v).ok_or_else(|| "cost not numeric".to_string())?;
    let cost_increased = match last_cost {
        None => true,
        Some(lc) => cost > lc + COST_INCREASE_EPSILON,
    };
    let last_target_ids = set_values(get(&entry, "target_ids"));
    let target_ids: Vec<Value> = targets
        .iter()
        .map(|r| get(r, "id").clone())
        .filter(truthy)
        .collect();
    let last_at = parse_time(get(&entry, "at"));
    let mut new_targets = target_ids.iter().any(|id| !contains(&last_target_ids, id));
    if let Some(la) = last_at {
        if targets.iter().any(|r| {
            let t = parse_time(get(r, "time-created")).unwrap_or(now);
            t.epoch_micros > la.epoch_micros
        }) {
            new_targets = true;
        }
    }
    let order = {
        let o = get(cfg, "stop_order");
        if truthy(o) {
            py_str(o)
        } else {
            "downscale_delete".to_string()
        }
    };
    let mut can_progress = false;
    if get_str(cfg, "action") == Some("alert_stop") && !targets.is_empty() {
        if ["downscale_delete", "downscale_stop", "stop_direct"].contains(&order.as_str()) {
            can_progress = true;
        } else if order == "downscale_only" {
            can_progress = !plan_downscale(classified, targets, false, home_region_v).is_empty();
        }
    }
    let protected_last = if cfg.is_object()
        && cfg.as_object().map(|m| m.contains_key("protected_last_downscale")).unwrap_or(false)
    {
        truthy(get(cfg, "protected_last_downscale"))
    } else {
        true
    };
    if get_str(cfg, "action") == Some("alert_stop") && protected_last {
        let candidates = protected_candidates(classified, cfg, home_region_v, ctx);
        if !plan_downscale(classified, &candidates, true, home_region_v).is_empty() {
            can_progress = true;
        }
    }
    let (should, reason) = if let Some(la) = last_at {
        if ((now.epoch_micros - la.epoch_micros) as f64)
            < RETRIGGER_GUARD_MINUTES * 60.0 * 1_000_000.0
            && !cost_increased
            && !new_targets
        {
            (false, "same_cycle_guard")
        } else if cost_increased || new_targets || can_progress {
            (true, "continuous")
        } else {
            (false, "no_new_cost_or_target")
        }
    } else if cost_increased || new_targets || can_progress {
        (true, "continuous")
    } else {
        (false, "no_new_cost_or_target")
    };
    Ok(json!({
        "should_trigger": should,
        "info": {
            "cost_increased": cost_increased,
            "new_targets": new_targets,
            "can_progress": can_progress,
            "reason": reason
        }
    }))
}

// ---------- dispatch / envelope ----------

struct ApiError {
    code: &'static str,
    message: String,
}

fn bad_input(message: String) -> ApiError {
    ApiError {
        code: "bad_input",
        message,
    }
}

fn dispatch(op: &str, input: &Value) -> Result<Value, ApiError> {
    let ctx = ctx_from_input(input);
    match op {
        "normalize_cost_guard" => Ok(normalize_cost_guard(
            get(input, "raw"),
            get(input, "profiles"),
        )),
        "is_protected_instance" => Ok(json!(is_protected_instance(
            get(input, "instance"),
            get(input, "cfg"),
            &ctx
        ))),
        "classify_instances" => {
            let instances = as_records(get(input, "instances")).map_err(bad_input)?;
            Ok(Value::Array(classify_instances(
                instances,
                get(input, "home_region"),
            )))
        }
        "prioritize_targets" => {
            let records = as_records(get(input, "records")).map_err(bad_input)?;
            let home = resolve_home_region(&records, get(input, "home_region"));
            let idx: Vec<usize> = (0..records.len()).collect();
            Ok(Value::Array(pick(
                &records,
                &prioritize_idx(&records, &idx, &home),
            )))
        }
        "select_stop_targets" => {
            let classified = as_records(get(input, "classified")).map_err(bad_input)?;
            let cfg = get(input, "cfg");
            let home = resolve_home_region(&classified, get(input, "home_region"));
            let (t, s, u) = select_stop_idx(&classified, cfg, &home, &ctx);
            Ok(json!({
                "targets": pick(&classified, &t),
                "skipped_protected": pick(&classified, &s),
                "uncertain": pick(&classified, &u),
            }))
        }
        "plan_cost_guard_downscale" => {
            let classified = as_records(get(input, "classified")).map_err(bad_input)?;
            let targets = as_records(get(input, "targets")).map_err(bad_input)?;
            Ok(Value::Array(plan_downscale(
                &classified,
                &targets,
                truthy(get(input, "protected")),
                get(input, "home_region"),
            )))
        }
        "select_final_targets" => {
            let classified = as_records(get(input, "classified")).map_err(bad_input)?;
            let initial = as_records(get(input, "initial_targets")).map_err(bad_input)?;
            Ok(Value::Array(select_final_targets(
                &classified,
                get(input, "cfg"),
                &initial,
                get(input, "home_region"),
                &ctx,
            )))
        }
        "cost_guard_due" => cost_guard_due(get(input, "cfg"), get(input, "now"))
            .map(|b| json!(b))
            .map_err(bad_input),
        "protected_downscale_candidates" => {
            let classified = as_records(get(input, "classified")).map_err(bad_input)?;
            Ok(Value::Array(protected_candidates(
                &classified,
                get(input, "cfg"),
                get(input, "home_region"),
                &ctx,
            )))
        }
        "trigger_decision" => {
            let classified = as_records(get(input, "classified")).map_err(bad_input)?;
            let targets = as_records(get(input, "targets")).map_err(bad_input)?;
            trigger_decision(
                get(input, "cfg"),
                get(input, "profile"),
                get(input, "now"),
                get(input, "cost"),
                &classified,
                &targets,
                truthy(get(input, "force")),
                get(input, "home_region"),
                &ctx,
            )
            .map_err(bad_input)
        }
        _ => Err(ApiError {
            code: "unknown_op",
            message: format!("unknown op: {}", op),
        }),
    }
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        println!(
            "{}",
            json!({"schema_version":1,"ok":false,"error":{"code":"bad_json","message":"failed to read stdin"}})
        );
        std::process::exit(1);
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => {
            println!(
                "{}",
                json!({"schema_version":1,"ok":false,"error":{"code":"bad_json","message":e.to_string()}})
            );
            std::process::exit(1);
        }
    };
    if !req.is_object() {
        println!(
            "{}",
            json!({"schema_version":1,"ok":false,"error":{"code":"bad_json","message":"request must be a JSON object"}})
        );
        std::process::exit(1);
    }
    let version_ok = matches!(get(&req, "schema_version"), Value::Number(n) if n.as_i64() == Some(1));
    if !version_ok {
        println!(
            "{}",
            json!({"schema_version":1,"ok":false,"error":{"code":"bad_schema_version","message":"schema_version must be 1"}})
        );
        std::process::exit(1);
    }
    let op = match get(&req, "op").as_str() {
        Some(o) => o.to_string(),
        None => {
            println!(
                "{}",
                json!({"schema_version":1,"ok":false,"error":{"code":"unknown_op","message":"op must be a string"}})
            );
            std::process::exit(1);
        }
    };
    let input = get(&req, "input").clone();
    let input = if input.is_null() {
        json!({})
    } else if input.is_object() {
        input
    } else {
        println!(
            "{}",
            json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"input must be an object"}})
        );
        std::process::exit(1);
    };
    match std::panic::catch_unwind(|| dispatch(&op, &input)) {
        Ok(Ok(result)) => {
            println!(
                "{}",
                json!({"schema_version":1,"ok":true,"result":result})
            );
        }
        Ok(Err(e)) => {
            println!(
                "{}",
                json!({"schema_version":1,"ok":false,"error":{"code":e.code,"message":e.message}})
            );
            std::process::exit(1);
        }
        Err(_) => {
            println!(
                "{}",
                json!({"schema_version":1,"ok":false,"error":{"code":"internal","message":"internal panic"}})
            );
            std::process::exit(1);
        }
    }
}
