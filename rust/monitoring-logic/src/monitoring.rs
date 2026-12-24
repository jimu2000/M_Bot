//! Pure monitoring/state decision logic mirroring public v3.9
//! `tgbot/monitoring.py`: traffic-guard thresholds/scope/cooldown,
//! vnstat and usage parsing, keepalive failure counting, SSL
//! reminder thresholds, domain validation and monitor-rule
//! normalisation/evaluation. File persistence, the ip-api city
//! lookup and the remote guard command builders (block/limit/
//! unblock/vnstat-install shell strings) are deliberately excluded:
//! callers pass config/state dicts in and persist returned dicts
//! themselves. `now` is explicit (ISO-8601) for determinism; the
//! Python original defaults it to the current time.

use crate::json::{obj, Json};

pub type OpResult = Result<Json, (String, String)>;

const DEFAULT_THRESHOLD_GB: i64 = 200;
const COOLDOWN_HOURS: i64 = 24;
const KEEPALIVE_MAX_FAILURES: i64 = 3;
const SSL_REMIND_DAYS: [i64; 4] = [30, 14, 7, 1];
const ACTIONS: [&str; 3] = ["notify", "block", "limit"];
const RULE_KINDS: [&str; 2] = ["auto_stop", "stop_notify"];
const AUTO_STOP_WARNING: &str = "⚠️ 自动关机有丢容量风险：实例关机后，A1 免费实例的容量可能被 Oracle 回收（reclaim），之后再开机可能要重新抢机，未必能马上抢到。触发即关机，无二次确认；关机是优雅停机（STOP），不会删除实例，但停机期间业务会中断。如无必要，建议只用“仅通知 / 阻断断网 / 限速”——不断实例、不丢容量。";

fn err(message: impl Into<String>) -> (String, String) {
    ("invalid_input".to_string(), message.into())
}

fn field(v: &Json, key: &str) -> Json {
    v.get(key).cloned().unwrap_or(Json::Null)
}

fn has_field(v: &Json, key: &str) -> bool {
    matches!(v, Json::Obj(pairs) if pairs.iter().any(|(k, _)| k == key))
}

fn arr(v: &Json) -> Vec<Json> {
    match v {
        Json::Arr(items) => items.clone(),
        _ => Vec::new(),
    }
}

fn s(v: impl Into<String>) -> Json {
    Json::Str(v.into())
}

fn set_field(v: &mut Json, key: &str, value: Json) {
    if let Json::Obj(pairs) = v {
        if let Some(slot) = pairs.iter_mut().find(|(k, _)| k == key) {
            slot.1 = value;
        } else {
            pairs.push((key.to_string(), value));
        }
    }
}

fn remove_field(v: &mut Json, key: &str) {
    if let Json::Obj(pairs) = v {
        pairs.retain(|(k, _)| k != key);
    }
}

/// Python `str(value)` including list/dict repr shapes.
fn py_str(v: &Json) -> String {
    match v {
        Json::Arr(_) | Json::Obj(_) => py_repr(v),
        other => other.py_str(),
    }
}

/// Python `repr(value)` for JSON shapes.
fn py_repr(v: &Json) -> String {
    match v {
        Json::Str(_) => v.py_repr(),
        Json::Arr(items) => {
            let inner: Vec<String> = items.iter().map(py_repr).collect();
            format!("[{}]", inner.join(", "))
        }
        Json::Obj(pairs) => {
            let inner: Vec<String> = pairs
                .iter()
                .map(|(k, val)| format!("'{}': {}", k, py_repr(val)))
                .collect();
            format!("{{{}}}", inner.join(", "))
        }
        other => other.py_str(),
    }
}

/// Python float(text) acceptance for the shapes we meet: surrounding
/// whitespace, sign, digits with single underscores between digits,
/// inf/infinity/nan (case-insensitive).
fn py_float_str(text: &str) -> Option<f64> {
    let t = text.trim();
    match t.to_ascii_lowercase().as_str() {
        "inf" | "+inf" | "infinity" | "+infinity" => return Some(f64::INFINITY),
        "-inf" | "-infinity" => return Some(f64::NEG_INFINITY),
        "nan" | "+nan" | "-nan" => return Some(f64::NAN),
        _ => {}
    }
    if t.contains("__") || t.starts_with('_') || t.ends_with('_') {
        return None;
    }
    t.replace('_', "").parse::<f64>().ok()
}

/// Python `float(value)` for JSON shapes (bool counts as 1.0/0.0).
fn py_float(v: &Json) -> Option<f64> {
    match v {
        Json::Int(i) => Some(*i as f64),
        Json::Float(f) => Some(*f),
        Json::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Json::Str(text) => py_float_str(text),
        _ => None,
    }
}

/// Python `int(value)`: truncates floats, parses integer strings
/// (sign/whitespace/single underscores), bool counts.
fn py_int(v: &Json) -> Option<i64> {
    match v {
        Json::Int(i) => Some(*i),
        Json::Bool(b) => Some(if *b { 1 } else { 0 }),
        Json::Float(f) if f.is_finite() => Some(*f as i64),
        Json::Str(text) => {
            let t = text.trim();
            if t.contains("__") || t.starts_with('_') || t.ends_with('_') {
                return None;
            }
            t.replace('_', "").parse::<i64>().ok()
        }
        _ => None,
    }
}

/// Number that stays an int when integral, mirroring
/// `int(x) if float(x).is_integer() else x`.
fn int_or_float(x: f64) -> Json {
    if x.is_finite() && x == x.trunc() && x.abs() < 9.0e15 {
        Json::Int(x as i64)
    } else {
        Json::Float(x)
    }
}

fn last_chars(text: &str, n: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    let start = chars.len().saturating_sub(n);
    chars[start..].iter().collect()
}

// ---------- dates ----------

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

#[derive(Clone, Copy)]
struct Moment {
    /// Year/month as written (before offset conversion), matching
    /// Python `datetime.year/month` on an aware datetime.
    year: i64,
    month: i64,
    /// Microseconds since the Unix epoch (UTC).
    epoch_us: i64,
}

/// Parse an ISO-8601 datetime like Python `datetime.fromisoformat`
/// (naive counts as UTC, as `_parse_time` does). Returns None on
/// anything unparseable, including impossible dates.
fn parse_moment(text: &str) -> Option<Moment> {
    let t = text.trim();
    let bytes = t.as_bytes();
    if bytes.len() < 10 {
        return None;
    }
    let num = |a: usize, b: usize| -> Option<i64> { t.get(a..b)?.parse().ok() };
    let (y, mo, d) = (num(0, 4)?, num(5, 7)?, num(8, 10)?);
    if bytes[4] != b'-' || bytes[7] != b'-' {
        return None;
    }
    // Reject impossible dates (2026-02-30) via civil round-trip.
    if civil_from_days(days_from_civil(y, mo, d)) != (y, mo, d) {
        return None;
    }
    let mut secs: i64 = days_from_civil(y, mo, d) * 86400;
    let mut micros: i64 = 0;
    if bytes.len() == 10 {
        return Some(Moment { year: y, month: mo, epoch_us: secs * 1_000_000 });
    }
    if bytes[10] != b'T' && bytes[10] != b' ' {
        return None;
    }
    let (h, mi) = (num(11, 13)?, num(14, 16)?);
    if bytes[13] != b':' || h > 23 || mi > 59 {
        return None;
    }
    let mut idx = 16;
    let mut sec = 0i64;
    if idx < bytes.len() && bytes[idx] == b':' {
        sec = num(17, 19)?;
        if sec > 59 {
            return None;
        }
        idx = 19;
    }
    if idx < bytes.len() && (bytes[idx] == b'.' || bytes[idx] == b',') {
        let start = idx + 1;
        let mut end = start;
        while end < bytes.len() && bytes[end].is_ascii_digit() {
            end += 1;
        }
        if end == start {
            return None;
        }
        let frac = &t[start..end];
        let mut padded = frac.to_string();
        while padded.len() < 6 {
            padded.push('0');
        }
        micros = padded[..6].parse().ok()?;
        idx = end;
    }
    secs += h * 3600 + mi * 60 + sec;
    if idx < bytes.len() {
        if bytes[idx] == b'Z' || bytes[idx] == b'z' {
            idx += 1;
        } else if bytes[idx] == b'+' || bytes[idx] == b'-' {
            let sign: i64 = if bytes[idx] == b'+' { 1 } else { -1 };
            let oh: i64 = t.get(idx + 1..idx + 3)?.parse().ok()?;
            let rest = &t[idx + 3..];
            let om: i64 = if let Some(stripped) = rest.strip_prefix(':') {
                if stripped.len() < 2 {
                    return None;
                }
                stripped[..2].parse().ok()?
            } else if rest.len() >= 2 && rest[..2].chars().all(|c| c.is_ascii_digit()) {
                rest[..2].parse().ok()?
            } else if rest.is_empty() {
                0
            } else {
                return None;
            };
            if oh > 23 || om > 59 {
                return None;
            }
            secs -= sign * (oh * 3600 + om * 60);
            idx = bytes.len();
        } else {
            return None;
        }
    }
    if idx != bytes.len() {
        return None;
    }
    Some(Moment {
        year: y,
        month: mo,
        epoch_us: secs * 1_000_000 + micros,
    })
}

/// `_parse_time`: falsy or unparseable -> None.
fn parse_time_field(v: &Json) -> Option<Moment> {
    if !v.truthy() {
        return None;
    }
    parse_moment(&py_str(v))
}

fn require_now(req: &Json) -> Result<Moment, (String, String)> {
    match req.get("now") {
        Some(Json::Str(text)) => parse_moment(text)
            .ok_or_else(|| err(format!("now 不是合法 ISO-8601 时间：{text}"))),
        _ => Err(err("now 必填（ISO-8601 字符串，纯逻辑不取当前时间）")),
    }
}

/// Python `datetime.isoformat()` in UTC (+00:00 suffix, fractional
/// seconds only when microseconds are non-zero).
fn isoformat_utc(epoch_us: i64) -> String {
    let secs = epoch_us.div_euclid(1_000_000);
    let micros = epoch_us.rem_euclid(1_000_000);
    let days = secs.div_euclid(86400);
    let day_secs = secs.rem_euclid(86400);
    let (y, mo, d) = civil_from_days(days);
    let (h, mi, sec) = (day_secs / 3600, (day_secs % 3600) / 60, day_secs % 60);
    if micros == 0 {
        format!("{y:04}-{mo:02}-{d:02}T{h:02}:{mi:02}:{sec:02}+00:00")
    } else {
        format!("{y:04}-{mo:02}-{d:02}T{h:02}:{mi:02}:{sec:02}.{micros:06}+00:00")
    }
}

// ---------- traffic guard ----------

fn fmt_threshold_gb(v: &Json) -> String {
    match py_int(v) {
        Some(value) if value >= 1024 && value % 1024 == 0 => {
            format!("{}TB", value / 1024)
        }
        Some(value) => format!("{value}GB"),
        None => format!("{}GB", py_str(v)),
    }
}

fn parse_custom_threshold_gb(v: &Json) -> Json {
    let raw0 = if v.truthy() { py_str(v) } else { String::new() };
    let mut raw = raw0
        .trim()
        .to_lowercase()
        .replace([',', ' '], "");
    let mut mult = 1.0f64;
    for (suffix, factor) in [("tb", 1024.0), ("t", 1024.0), ("gb", 1.0), ("g", 1.0)] {
        if let Some(stripped) = raw.strip_suffix(suffix) {
            mult = factor;
            raw = stripped.to_string();
            break;
        }
    }
    match py_float_str(&raw) {
        Some(n) => {
            let value = n * mult;
            if value <= 0.0 || value.is_nan() || value == f64::INFINITY {
                Json::Null
            } else {
                int_or_float(value)
            }
        }
        None => Json::Null,
    }
}

fn action_label(action: &Json) -> &'static str {
    match action {
        Json::Str(a) if a == "block" => "阻断断网（保留SSH）",
        Json::Str(a) if a == "limit" => "限速200K",
        _ => "仅通知",
    }
}

fn next_action(action: &Json) -> &'static str {
    match action {
        Json::Str(a) => match ACTIONS.iter().position(|x| x == a) {
            Some(idx) => ACTIONS[(idx + 1) % ACTIONS.len()],
            None => "notify",
        },
        _ => "notify",
    }
}

fn normalize_instance_ids(v: &Json) -> Vec<String> {
    let items: Vec<Json> = match v {
        Json::Str(text) => text
            .replace(',', "\n")
            .lines()
            .map(s)
            .collect(),
        Json::Arr(items) => items.clone(),
        Json::Obj(pairs) => pairs.iter().map(|(k, _)| s(k.clone())).collect(),
        _ => Vec::new(),
    };
    let mut out: Vec<String> = Vec::new();
    for item in &items {
        let text = py_str(item).trim().to_string();
        if text.starts_with("ocid1.") && !out.contains(&text) {
            out.push(text);
        }
    }
    out
}

fn default_guard() -> Json {
    obj(vec![
        ("enabled", Json::Bool(false)),
        ("threshold_gb", Json::Int(DEFAULT_THRESHOLD_GB)),
        ("action", s("notify")),
        ("notify_enabled", Json::Bool(true)),
        ("instance_ids", Json::Arr(vec![])),
        ("presets", Json::Arr(vec![])),
        ("last_triggered", Json::Null),
        ("chat_id", Json::Null),
    ])
}

fn clean_guard_presets(raw: &Json) -> Json {
    let mut out = Vec::new();
    for item in arr(raw).into_iter().take(20) {
        if !matches!(item, Json::Obj(_)) {
            continue;
        }
        let th = match py_float(&field(&item, "threshold_gb")) {
            Some(n) if n > 0.0 && n.is_finite() => n,
            _ => continue,
        };
        let action = match field(&item, "action") {
            Json::Str(a) if ACTIONS.contains(&a.as_str()) => a,
            _ => "notify".to_string(),
        };
        let name_raw = field(&item, "name");
        let name_text = if name_raw.truthy() {
            py_str(&name_raw)
        } else {
            String::new()
        };
        let trimmed: String = name_text.trim().chars().take(60).collect();
        let name = if trimmed.is_empty() {
            if th == th.trunc() {
                format!("{}GB", th as i64)
            } else {
                format!("{}GB", Json::Float(th).py_str())
            }
        } else {
            trimmed
        };
        out.push(obj(vec![
            ("name", s(name)),
            ("threshold_gb", int_or_float(th)),
            ("action", s(action)),
        ]));
    }
    Json::Arr(out)
}

/// `_normalize_guard`. Non-finite thresholds fall back to the
/// default here (the Python original would store inf/nan, which
/// JSON cannot carry back).
fn normalize_guard(data: &Json) -> Json {
    let data = if matches!(data, Json::Obj(_)) {
        data.clone()
    } else {
        obj(vec![])
    };
    let mut cfg = default_guard();
    set_field(
        &mut cfg,
        "enabled",
        Json::Bool(field(&data, "enabled").truthy()),
    );
    let raw_threshold = if has_field(&data, "threshold_gb") {
        field(&data, "threshold_gb")
    } else {
        Json::Int(DEFAULT_THRESHOLD_GB)
    };
    let mut threshold = py_float(&raw_threshold).unwrap_or(DEFAULT_THRESHOLD_GB as f64);
    if threshold <= 0.0 || !threshold.is_finite() {
        threshold = DEFAULT_THRESHOLD_GB as f64;
    }
    set_field(&mut cfg, "threshold_gb", int_or_float(threshold));
    let action = match field(&data, "action") {
        Json::Str(a) if ACTIONS.contains(&a.as_str()) => a,
        _ => "notify".to_string(),
    };
    set_field(&mut cfg, "action", s(action));
    let notify = if has_field(&data, "notify_enabled") {
        field(&data, "notify_enabled").truthy()
    } else {
        true
    };
    set_field(&mut cfg, "notify_enabled", Json::Bool(notify));
    let ids = normalize_instance_ids(&field(&data, "instance_ids"));
    set_field(
        &mut cfg,
        "instance_ids",
        Json::Arr(ids.into_iter().map(s).collect()),
    );
    set_field(&mut cfg, "presets", clean_guard_presets(&field(&data, "presets")));
    set_field(&mut cfg, "last_triggered", field(&data, "last_triggered"));
    set_field(&mut cfg, "chat_id", field(&data, "chat_id"));
    cfg
}

fn guard_profile_names(data: &Json) -> Vec<String> {
    let names: Vec<String> = match field(data, "profiles") {
        Json::Obj(pairs) => pairs.into_iter().map(|(k, _)| k).collect(),
        _ => Vec::new(),
    };
    if names.is_empty() {
        vec!["DEFAULT".to_string()]
    } else {
        names
    }
}

fn profile_name(v: &Json) -> String {
    if v.truthy() {
        py_str(v)
    } else {
        "DEFAULT".to_string()
    }
}

fn load_guard(data: &Json, profile: &Json) -> Json {
    let name = profile_name(profile);
    let mut cfg = if name != "DEFAULT" {
        let sub = field(&field(data, "profiles"), &name);
        normalize_guard(&sub)
    } else {
        normalize_guard(data)
    };
    set_field(&mut cfg, "profile", s(name));
    cfg
}

/// Pure half of `save_traffic_guard`: merge `cfg` into the stored
/// document `data`; returns (stored document, saved tenant cfg).
fn merge_save_guard(data: &Json, cfg: &Json, profile: &Json) -> (Json, Json) {
    let mut data = if matches!(data, Json::Obj(_)) {
        data.clone()
    } else {
        obj(vec![])
    };
    let name = if profile.truthy() {
        py_str(profile)
    } else {
        profile_name(&field(cfg, "profile"))
    };
    let normalized = normalize_guard(cfg);
    if name == "DEFAULT" {
        let profiles = field(&data, "profiles");
        data = normalized.clone();
        if matches!(&profiles, Json::Obj(pairs) if !pairs.is_empty()) {
            set_field(&mut data, "profiles", profiles);
        }
    } else {
        let mut profiles = match field(&data, "profiles") {
            Json::Obj(_) => field(&data, "profiles"),
            _ => obj(vec![]),
        };
        set_field(&mut profiles, &name, normalized.clone());
        set_field(&mut data, "profiles", profiles.clone());
        if !has_field(&data, "enabled") {
            if let Json::Obj(pairs) = normalize_guard(&obj(vec![])) {
                for (k, v) in pairs {
                    set_field(&mut data, &k, v);
                }
            }
            set_field(&mut data, "profiles", profiles);
        }
    }
    let mut saved = normalized;
    set_field(&mut saved, "profile", s(name));
    (data, saved)
}

fn should_trigger_guard(cfg: &Json, used_gb: &Json, now: Moment) -> Result<bool, (String, String)> {
    if !field(cfg, "enabled").truthy() {
        return Ok(false);
    }
    let threshold_raw = field(cfg, "threshold_gb");
    let threshold = if threshold_raw.truthy() {
        py_float(&threshold_raw).ok_or_else(|| err("threshold_gb 必须是数值"))?
    } else {
        0.0
    };
    let used = py_float(used_gb).ok_or_else(|| err("used_gb 必须是数值"))?;
    if used < threshold {
        return Ok(false);
    }
    if let Some(last) = parse_time_field(&field(cfg, "last_triggered")) {
        if now.epoch_us - last.epoch_us < COOLDOWN_HOURS * 3600 * 1_000_000 {
            return Ok(false);
        }
    }
    Ok(true)
}

fn current_month_transfer_gb(items: &Json, now: Moment) -> f64 {
    let month = format!("{:04}-{:02}", now.year, now.month);
    let mut total = 0.0f64;
    for item in arr(items) {
        if !matches!(item, Json::Obj(_)) {
            continue;
        }
        let service = field(&item, "service");
        let service = if service.truthy() {
            match &service {
                Json::Str(t) => t.clone(),
                _ => continue,
            }
        } else {
            String::new()
        };
        if !service.contains("Data Transfer") {
            continue;
        }
        let started = field(&item, "time-usage-started");
        let started = if started.truthy() {
            match &started {
                Json::Str(t) => t.clone(),
                _ => continue,
            }
        } else {
            String::new()
        };
        if !started.starts_with(&month) {
            continue;
        }
        let qty = field(&item, "computed-quantity");
        let qty = if qty.truthy() { qty } else { Json::Int(0) };
        if let Some(n) = py_float(&qty) {
            if n.is_finite() {
                total += n;
            }
        }
    }
    total
}

fn parse_vnstat_monthly_gb(json_text: &Json, now: Moment) -> (Option<f64>, Option<f64>) {
    let text = match json_text {
        Json::Str(t) => t.clone(),
        _ => return (None, None),
    };
    let data = match crate::json::parse(&text) {
        Ok(v) => v,
        Err(_) => return (None, None),
    };
    let months = match field(&data, "interfaces") {
        Json::Arr(ifaces) if !ifaces.is_empty() => {
            field(&field(&ifaces[0], "traffic"), "month")
        }
        _ => return (None, None),
    };
    let months = match months {
        Json::Arr(m) if !m.is_empty() => m,
        _ => return (None, None),
    };
    let mut entry: Option<Json> = None;
    for item in &months {
        if !matches!(item, Json::Obj(_)) {
            continue;
        }
        let date = field(item, "date");
        let year_ok = py_float(&field(&date, "year")) == Some(now.year as f64);
        let month_ok = py_float(&field(&date, "month")) == Some(now.month as f64);
        if year_ok && month_ok {
            entry = Some(item.clone());
            break;
        }
    }
    let entry = entry.unwrap_or_else(|| months[months.len() - 1].clone());
    let rx = py_float(&field(&entry, "rx")).filter(|n| n.is_finite());
    let tx = py_float(&field(&entry, "tx")).filter(|n| n.is_finite());
    match (rx, tx) {
        (Some(rx), Some(tx)) => (
            Some(rx / 1024.0 / 1024.0 / 1024.0),
            Some(tx / 1024.0 / 1024.0 / 1024.0),
        ),
        _ => (None, None),
    }
}

// ---------- keepalive ----------

/// `load_keepalive` shape: {ocid: bool}.
fn normalize_keepalive(data: &Json) -> Json {
    match data {
        Json::Obj(pairs) => Json::Obj(
            pairs
                .iter()
                .map(|(k, v)| (k.clone(), Json::Bool(v.truthy())))
                .collect(),
        ),
        _ => obj(vec![]),
    }
}

/// Iterable items the way Python would walk them for list-building
/// comprehensions: list items, dict keys, string characters.
fn py_iter_items(v: &Json) -> Vec<Json> {
    match v {
        Json::Arr(items) => items.clone(),
        Json::Obj(pairs) => pairs.iter().map(|(k, _)| s(k.clone())).collect(),
        Json::Str(text) => text.chars().map(|c| s(c.to_string())).collect(),
        _ => Vec::new(),
    }
}

/// `load_keepalive_state` shape.
fn normalize_keepalive_state(data: &Json) -> Json {
    let mut failures: Vec<(String, Json)> = Vec::new();
    if let Json::Obj(pairs) = field(data, "failures") {
        for (k, v) in &pairs {
            if let Some(n) = py_int(v) {
                failures.push((k.clone(), Json::Int(n)));
            }
        }
    }
    let gave_up_raw = field(data, "gave_up");
    let gave_up: Vec<Json> = if gave_up_raw.truthy() {
        py_iter_items(&gave_up_raw)
            .iter()
            .map(|x| s(py_str(x)))
            .collect()
    } else {
        Vec::new()
    };
    obj(vec![
        ("chat_id", field(data, "chat_id")),
        ("failures", Json::Obj(failures)),
        ("gave_up", Json::Arr(gave_up)),
    ])
}

fn keepalive_record_failure(state: &Json, instance_id: &Json) -> (Json, i64, bool) {
    let mut state = if matches!(state, Json::Obj(_)) {
        state.clone()
    } else {
        obj(vec![])
    };
    if !matches!(field(&state, "failures"), Json::Obj(_)) {
        set_field(&mut state, "failures", obj(vec![]));
    }
    let key = py_str(instance_id);
    let prev = field(&field(&state, "failures"), &key);
    let count = match py_int(&prev) {
        // Missing key counts as 0 in Python (failures.get(id, 0));
        // a present unparseable value falls into the except -> 1.
        Some(n) => n + 1,
        None if !has_field(&field(&state, "failures"), &key) => 1,
        None => 1,
    };
    let mut failures = field(&state, "failures");
    set_field(&mut failures, &key, Json::Int(count));
    set_field(&mut state, "failures", failures);
    let gave_up = count >= KEEPALIVE_MAX_FAILURES;
    if gave_up {
        if !matches!(field(&state, "gave_up"), Json::Arr(_)) {
            set_field(&mut state, "gave_up", Json::Arr(vec![]));
        }
        let mut list = arr(&field(&state, "gave_up"));
        if !list.iter().any(|x| x == instance_id) {
            list.push(instance_id.clone());
        }
        set_field(&mut state, "gave_up", Json::Arr(list));
    }
    (state, count, gave_up)
}

fn keepalive_record_success(state: &Json, instance_id: &Json) -> Json {
    let mut state = if matches!(state, Json::Obj(_)) {
        state.clone()
    } else {
        obj(vec![])
    };
    if matches!(field(&state, "failures"), Json::Obj(_)) {
        let mut failures = field(&state, "failures");
        remove_field(&mut failures, &py_str(instance_id));
        set_field(&mut state, "failures", failures);
    }
    state
}

fn keepalive_reset(state: &Json, instance_id: &Json) -> Json {
    let mut state = keepalive_record_success(state, instance_id);
    let gave_up = field(&state, "gave_up");
    if gave_up.truthy() {
        let kept: Vec<Json> = arr(&gave_up)
            .into_iter()
            .filter(|x| x != instance_id)
            .collect();
        set_field(&mut state, "gave_up", Json::Arr(kept));
    }
    state
}

// ---------- SSL watch / domains ----------

/// `load_ssl_watch` shape.
fn normalize_ssl_watch(data: &Json) -> Json {
    let domains_raw = field(data, "domains");
    let domains: Vec<Json> = if domains_raw.truthy() {
        py_iter_items(&domains_raw)
            .iter()
            .filter(|d| d.truthy())
            .map(|d| s(py_str(d)))
            .collect()
    } else {
        Vec::new()
    };
    let mut reminded: Vec<(String, Json)> = Vec::new();
    if let Json::Obj(pairs) = field(data, "reminded") {
        for (domain, thresholds) in &pairs {
            let mut values: Vec<i64> = Vec::new();
            let mut ok = matches!(thresholds, Json::Arr(_) | Json::Str(_) | Json::Obj(_));
            if ok {
                for t in py_iter_items(thresholds) {
                    match py_int(&t) {
                        Some(n) => values.push(n),
                        None => {
                            ok = false;
                            break;
                        }
                    }
                }
            }
            if ok {
                values.sort_unstable();
                values.dedup();
                reminded.push((
                    domain.clone(),
                    Json::Arr(values.into_iter().map(Json::Int).collect()),
                ));
            }
        }
    }
    obj(vec![
        ("domains", Json::Arr(domains)),
        ("reminded", Json::Obj(reminded)),
        ("chat_id", field(data, "chat_id")),
    ])
}

fn ssl_reminder_due(days_left: &Json, reminded: &Json) -> Result<(Vec<i64>, Vec<i64>), (String, String)> {
    let days = py_float(days_left).ok_or_else(|| err("days_left 必须是数值"))?;
    let mut kept: Vec<Json> = Vec::new();
    for t in arr(reminded) {
        let tv = py_float(&t).ok_or_else(|| err("reminded 条目必须是数值"))?;
        if days <= tv {
            kept.push(t);
        }
    }
    let due: Vec<i64> = SSL_REMIND_DAYS
        .into_iter()
        .filter(|t| days <= *t as f64 && !kept.iter().any(|k| py_float(k) == Some(*t as f64)))
        .collect();
    let mut new_reminded: Vec<i64> = kept.iter().filter_map(py_int).collect();
    // Python: sorted(set(reminded) | set(due)); non-int reminded
    // values (e.g. 30.0) stay in the set, JSON-equal to ints here.
    for t in &due {
        if !new_reminded.contains(t) {
            new_reminded.push(*t);
        }
    }
    new_reminded.sort_unstable();
    new_reminded.dedup();
    Ok((due, new_reminded))
}

fn normalize_domain(text: &Json) -> Result<String, (String, String)> {
    let raw = match text {
        Json::Null => String::new(),
        Json::Str(t) => t.clone(),
        _ => return Err(err("text 必须是字符串")),
    };
    let mut domain = raw.trim().to_lowercase();
    if let Some(pos) = domain.find("://") {
        domain = domain[pos + 3..].to_string();
    }
    for sep in ['/', '?', '#'] {
        if let Some(pos) = domain.find(sep) {
            domain = domain[..pos].to_string();
        }
    }
    if let Some(pos) = domain.find(':') {
        domain = domain[..pos].to_string();
    }
    Ok(domain.trim().trim_end_matches('.').to_string())
}

fn is_valid_domain(domain: &Json) -> bool {
    let domain = match domain {
        Json::Str(t) if !t.is_empty() => t.as_str(),
        _ => return false,
    };
    if domain.chars().count() > 253 {
        return false;
    }
    let labels: Vec<&str> = domain.split('.').collect();
    if labels.len() < 2 {
        return false;
    }
    labels.iter().all(|label| {
        let chars: Vec<char> = label.chars().collect();
        !chars.is_empty()
            && chars.len() <= 63
            && chars
                .iter()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '-')
            && chars[0] != '-'
            && chars[chars.len() - 1] != '-'
    })
}

// ---------- monitor rules ----------

fn rule_kind_label(kind: &Json) -> String {
    match kind {
        Json::Str(k) => match k.as_str() {
            "traffic_guard" => "流量看门狗".to_string(),
            "keepalive" => "停机保活".to_string(),
            "auto_stop" => "流量超限自动关机".to_string(),
            "stop_notify" => "停机通知".to_string(),
            _ => k.clone(),
        },
        other => py_str(other),
    }
}

fn next_rule_id(rules: &Json) -> String {
    let mut max_num: i64 = 0;
    for rule in arr(rules) {
        if !matches!(rule, Json::Obj(_)) {
            continue;
        }
        let id_text = py_str(&field(&rule, "id"));
        let digits: String = id_text.chars().filter(|c| c.is_ascii_digit()).collect();
        if !digits.is_empty() {
            if let Ok(n) = digits.parse::<i64>() {
                max_num = max_num.max(n);
            }
        }
    }
    format!("r{}", max_num + 1)
}

/// `_normalize_monitor_rule`; error messages match the Python
/// ValueError text verbatim.
fn normalize_rule(raw: &Json, rule_id: Option<&str>) -> Result<Json, (String, String)> {
    if !matches!(raw, Json::Obj(_)) {
        return Err(err("规则必须是对象"));
    }
    let kind = field(raw, "kind");
    if kind == s("auto_stop") && !field(raw, "id").truthy() {
        return Err(err(
            "自动关机规则已下线，请改用流量看门狗设置（通知 / 阻断断网 / 限速）",
        ));
    }
    let kind_text = match &kind {
        Json::Str(k) if RULE_KINDS.contains(&k.as_str()) => k.clone(),
        _ => {
            return Err(err(format!(
                "kind 只能是 {}，收到 {}",
                RULE_KINDS.join(", "),
                py_repr(&kind)
            )))
        }
    };
    let threshold = if kind_text == "auto_stop" {
        let parsed = py_float(&field(raw, "threshold_gb"));
        match parsed {
            Some(n) if n.is_finite() => {
                if n <= 0.0 {
                    return Err(err("threshold_gb 必须是正数"));
                }
                int_or_float(n)
            }
            _ => return Err(err("自动关机规则必须设置流量阈值 threshold_gb")),
        }
    } else {
        Json::Null
    };
    let instance_raw = field(raw, "instance_id");
    let instance_id: Option<String> = if matches!(instance_raw, Json::Null) {
        None
    } else {
        let text = py_str(&instance_raw).trim().to_string();
        if text.is_empty() {
            None
        } else {
            Some(text)
        }
    };
    if let Some(iid) = &instance_id {
        if !iid.starts_with("ocid1.") {
            return Err(err("instance_id 必须是 OCID（ocid1. 开头）"));
        }
    }
    let enabled = field(raw, "enabled").truthy();
    let acknowledged = field(raw, "acknowledged_capacity_risk").truthy();
    if kind_text == "auto_stop" && enabled && !acknowledged {
        return Err(err(
            "开启自动关机前必须确认容量风险警告（acknowledged_capacity_risk=true）",
        ));
    }
    let name_raw = field(raw, "name");
    let mut name = if name_raw.truthy() {
        py_str(&name_raw).trim().to_string()
    } else {
        String::new()
    };
    if name.is_empty() {
        let scope = match &instance_id {
            None => "全部实例".to_string(),
            Some(iid) => format!("…{}", last_chars(iid, 4)),
        };
        name = if kind_text == "auto_stop" {
            format!(
                "流量超 {} 自动关机（{}）",
                fmt_threshold_gb(&threshold),
                scope
            )
        } else {
            format!("停机通知（{scope}）")
        };
    }
    let id = match rule_id {
        Some(rid) => rid.to_string(),
        None => {
            let raw_id = field(raw, "id");
            if raw_id.truthy() {
                py_str(&raw_id)
            } else {
                String::new()
            }
        }
    };
    Ok(obj(vec![
        ("id", s(id)),
        ("kind", s(kind_text.clone())),
        ("enabled", Json::Bool(enabled)),
        ("name", s(name)),
        (
            "instance_id",
            match instance_id {
                Some(iid) => s(iid),
                None => Json::Null,
            },
        ),
        ("threshold_gb", threshold),
        (
            "acknowledged_capacity_risk",
            Json::Bool(acknowledged && kind_text == "auto_stop"),
        ),
        ("last_triggered", field(raw, "last_triggered")),
        ("created_at", field(raw, "created_at")),
    ]))
}

/// `load_monitor_rules` shape: bad rows dropped.
fn normalize_rules(data: &Json) -> Vec<Json> {
    let mut rules = Vec::new();
    for raw in arr(&field(data, "rules")) {
        if !matches!(raw, Json::Obj(_)) {
            continue;
        }
        if let Ok(rule) = normalize_rule(&raw, None) {
            rules.push(rule);
        }
    }
    rules
}

fn evaluate_rules(rules: &Json, instances: &Json, prev_states: &Json) -> Vec<Json> {
    let mut by_id: Vec<(String, Json)> = Vec::new();
    for inst in arr(instances) {
        if !matches!(inst, Json::Obj(_)) {
            continue;
        }
        let id = field(&inst, "id");
        if !id.truthy() {
            continue;
        }
        let key = py_str(&id);
        if let Some(slot) = by_id.iter_mut().find(|(k, _)| *k == key) {
            slot.1 = inst;
        } else {
            by_id.push((key, inst));
        }
    }
    let mut actions = Vec::new();
    for rule in arr(rules) {
        if !matches!(rule, Json::Obj(_)) || !field(&rule, "enabled").truthy() {
            continue;
        }
        // auto_stop is retired: stock rules are kept, never evaluated.
        if field(&rule, "kind") != s("stop_notify") {
            continue;
        }
        let target = field(&rule, "instance_id");
        for (instance_id, inst) in &by_id {
            if !matches!(target, Json::Null) && target != s(instance_id.clone()) {
                continue;
            }
            if field(inst, "lifecycle-state") != s("STOPPED") {
                continue;
            }
            let previous = field(prev_states, instance_id);
            if matches!(previous, Json::Null) || previous == s("STOPPED") {
                continue;
            }
            let display = field(inst, "display-name");
            let name = if display.truthy() {
                display
            } else {
                s(format!("…{}", last_chars(instance_id, 4)))
            };
            actions.push(obj(vec![
                ("action", s("notify_stop")),
                ("rule_id", field(&rule, "id")),
                ("instance_id", s(instance_id.clone())),
                ("name", name),
                ("previous_state", previous),
            ]));
        }
    }
    actions
}

// ---------- dispatch ----------

fn constants() -> Json {
    let presets = Json::Arr(vec![
        obj(vec![
            ("threshold_gb", Json::Int(200)),
            ("name", s("日常提醒（推荐）")),
            ("action", s("notify")),
            ("hint", s("默认推荐：用到 200GB 先提醒，不影响业务，适合先观察用量。")),
        ]),
        obj(vec![
            ("threshold_gb", Json::Int(1024)),
            ("name", s("轻度使用")),
            ("action", s("notify")),
            ("hint", s("1TB 提醒：适合少量代理/下载，仍只通知、不阻断。")),
        ]),
        obj(vec![
            ("threshold_gb", Json::Int(5120)),
            ("name", s("半程预警")),
            ("action", s("limit")),
            ("hint", s("5TB 已用免费额度一半：建议限速 200K，业务变慢但不断网。")),
        ]),
        obj(vec![
            ("threshold_gb", Json::Int(9216)),
            ("name", s("封顶保护（推荐阻断）")),
            ("action", s("block")),
            ("hint", s("9TB 封顶保护：距 10TB 免费出站额度留约 1TB 余量，建议阻断断网（保留 SSH），防超额扣费。")),
        ]),
    ]);
    obj(vec![
        ("default_threshold_gb", Json::Int(DEFAULT_THRESHOLD_GB)),
        ("preset_levels", presets),
        (
            "threshold_presets",
            Json::Arr(vec![
                Json::Int(200),
                Json::Int(1024),
                Json::Int(5120),
                Json::Int(9216),
            ]),
        ),
        (
            "actions",
            Json::Arr(ACTIONS.into_iter().map(s).collect()),
        ),
        (
            "action_labels",
            obj(vec![
                ("notify", s("仅通知")),
                ("block", s("阻断断网（保留SSH）")),
                ("limit", s("限速200K")),
            ]),
        ),
        ("rate_limit", s("1600kbit")),
        ("cooldown_hours", Json::Int(COOLDOWN_HOURS)),
        ("keepalive_max_failures", Json::Int(KEEPALIVE_MAX_FAILURES)),
        (
            "ssl_remind_days",
            Json::Arr(SSL_REMIND_DAYS.into_iter().map(Json::Int).collect()),
        ),
        (
            "rule_kinds",
            Json::Arr(RULE_KINDS.into_iter().map(s).collect()),
        ),
        (
            "rule_kinds_all",
            Json::Arr(
                ["traffic_guard", "keepalive", "auto_stop", "stop_notify"]
                    .into_iter()
                    .map(s)
                    .collect(),
            ),
        ),
        (
            "rule_kind_labels",
            obj(vec![
                ("traffic_guard", s("流量看门狗")),
                ("keepalive", s("停机保活")),
                ("auto_stop", s("流量超限自动关机")),
                ("stop_notify", s("停机通知")),
            ]),
        ),
        ("rule_check_interval_minutes", Json::Int(10)),
        ("auto_stop_cooldown_hours", Json::Int(COOLDOWN_HOURS)),
        ("auto_stop_warning", s(AUTO_STOP_WARNING)),
    ])
}

/// Stored rules as `load_monitor_rules` would return them.
fn loaded_rules(req: &Json) -> Vec<Json> {
    normalize_rules(&obj(vec![("rules", field(req, "rules"))]))
}

pub fn dispatch(op: &str, req: &Json) -> OpResult {
    match op {
        "constants" => Ok(constants()),
        "fmt_threshold_gb" => Ok(obj(vec![(
            "text",
            s(fmt_threshold_gb(&field(req, "value"))),
        )])),
        "parse_custom_threshold_gb" => Ok(obj(vec![(
            "value",
            parse_custom_threshold_gb(&field(req, "text")),
        )])),
        "traffic_guard_action_label" => Ok(obj(vec![(
            "label",
            s(action_label(&field(req, "action"))),
        )])),
        "next_traffic_guard_action" => Ok(obj(vec![(
            "action",
            s(next_action(&field(req, "action"))),
        )])),
        "normalize_traffic_guard_instance_ids" => Ok(obj(vec![(
            "instance_ids",
            Json::Arr(
                normalize_instance_ids(&field(req, "value"))
                    .into_iter()
                    .map(s)
                    .collect(),
            ),
        )])),
        "traffic_guard_in_scope" => {
            let scope = normalize_instance_ids(&field(&field(req, "cfg"), "instance_ids"));
            let iid = field(req, "instance_id");
            let in_scope = scope.is_empty()
                || matches!(&iid, Json::Str(t) if scope.contains(t));
            Ok(obj(vec![("in_scope", Json::Bool(in_scope))]))
        }
        "default_traffic_guard" => Ok(obj(vec![("cfg", default_guard())])),
        "normalize_traffic_guard" => Ok(obj(vec![(
            "cfg",
            normalize_guard(&field(req, "data")),
        )])),
        "traffic_guard_profiles" => Ok(obj(vec![(
            "profiles",
            Json::Arr(
                guard_profile_names(&field(req, "data"))
                    .into_iter()
                    .map(s)
                    .collect(),
            ),
        )])),
        "load_traffic_guard" => Ok(obj(vec![(
            "cfg",
            load_guard(&field(req, "data"), &field(req, "profile")),
        )])),
        "merge_save_traffic_guard" => {
            let (stored, saved) = merge_save_guard(
                &field(req, "data"),
                &field(req, "cfg"),
                &field(req, "profile"),
            );
            Ok(obj(vec![("stored", stored), ("saved", saved)]))
        }
        "should_trigger_traffic_guard" => {
            let now = require_now(req)?;
            let trigger =
                should_trigger_guard(&field(req, "cfg"), &field(req, "used_gb"), now)?;
            Ok(obj(vec![("trigger", Json::Bool(trigger))]))
        }
        "record_traffic_guard_trigger" => {
            let now = require_now(req)?;
            let mut cfg = field(req, "cfg");
            if !matches!(cfg, Json::Obj(_)) {
                return Err(err("cfg 必须是对象"));
            }
            set_field(&mut cfg, "last_triggered", s(isoformat_utc(now.epoch_us)));
            Ok(obj(vec![("cfg", cfg)]))
        }
        "current_month_transfer_gb" => {
            let now = require_now(req)?;
            Ok(obj(vec![(
                "used_gb",
                Json::Float(current_month_transfer_gb(&field(req, "items"), now)),
            )]))
        }
        "parse_vnstat_monthly_gb" => {
            let now = require_now(req)?;
            let (rx, tx) = parse_vnstat_monthly_gb(&field(req, "json_text"), now);
            Ok(obj(vec![
                (
                    "rx_gb",
                    match rx {
                        Some(n) => Json::Float(n),
                        None => Json::Null,
                    },
                ),
                (
                    "tx_gb",
                    match tx {
                        Some(n) => Json::Float(n),
                        None => Json::Null,
                    },
                ),
            ]))
        }
        "normalize_keepalive" => Ok(obj(vec![(
            "cfg",
            normalize_keepalive(&field(req, "data")),
        )])),
        "normalize_keepalive_state" => Ok(obj(vec![(
            "state",
            normalize_keepalive_state(&field(req, "data")),
        )])),
        "keepalive_enabled_instances" => {
            let mut enabled: Vec<String> = match field(req, "cfg") {
                Json::Obj(pairs) => pairs
                    .into_iter()
                    .filter(|(_, v)| v.truthy())
                    .map(|(k, _)| k)
                    .collect(),
                _ => Vec::new(),
            };
            enabled.sort();
            Ok(obj(vec![(
                "instances",
                Json::Arr(enabled.into_iter().map(s).collect()),
            )]))
        }
        "keepalive_record_failure" => {
            let (state, count, gave_up) =
                keepalive_record_failure(&field(req, "state"), &field(req, "instance_id"));
            Ok(obj(vec![
                ("state", state),
                ("count", Json::Int(count)),
                ("gave_up_reached", Json::Bool(gave_up)),
            ]))
        }
        "keepalive_record_success" => Ok(obj(vec![(
            "state",
            keepalive_record_success(&field(req, "state"), &field(req, "instance_id")),
        )])),
        "keepalive_reset_instance" => Ok(obj(vec![(
            "state",
            keepalive_reset(&field(req, "state"), &field(req, "instance_id")),
        )])),
        "normalize_ssl_watch" => Ok(obj(vec![(
            "cfg",
            normalize_ssl_watch(&field(req, "data")),
        )])),
        "ssl_reminder_due" => {
            let (due, reminded) =
                ssl_reminder_due(&field(req, "days_left"), &field(req, "reminded"))?;
            Ok(obj(vec![
                (
                    "due",
                    Json::Arr(due.into_iter().map(Json::Int).collect()),
                ),
                (
                    "reminded",
                    Json::Arr(reminded.into_iter().map(Json::Int).collect()),
                ),
            ]))
        }
        "normalize_domain" => Ok(obj(vec![(
            "domain",
            s(normalize_domain(&field(req, "text"))?),
        )])),
        "is_valid_domain" => Ok(obj(vec![(
            "valid",
            Json::Bool(is_valid_domain(&field(req, "domain"))),
        )])),
        "monitor_rule_kind_label" => Ok(obj(vec![(
            "label",
            s(rule_kind_label(&field(req, "kind"))),
        )])),
        "next_monitor_rule_id" => Ok(obj(vec![(
            "id",
            s(next_rule_id(&field(req, "rules"))),
        )])),
        "normalize_monitor_rule" => {
            let rule_id = match req.get("rule_id") {
                Some(Json::Str(t)) => Some(t.clone()),
                _ => None,
            };
            let rule = normalize_rule(&field(req, "raw"), rule_id.as_deref())?;
            Ok(obj(vec![("rule", rule)]))
        }
        "normalize_monitor_rules" => Ok(obj(vec![(
            "rules",
            Json::Arr(normalize_rules(&field(req, "data"))),
        )])),
        "add_monitor_rule" => {
            let now = require_now(req)?;
            let mut rules = loaded_rules(req);
            let fields = field(req, "fields");
            let mut rule = normalize_rule(&fields, None)?;
            let new_id = next_rule_id(&Json::Arr(rules.clone()));
            set_field(&mut rule, "id", s(new_id));
            if !field(&rule, "created_at").truthy() {
                set_field(&mut rule, "created_at", s(isoformat_utc(now.epoch_us)));
            }
            rules.push(rule.clone());
            // save_monitor_rules re-normalises every row.
            let rules = normalize_rules(&obj(vec![("rules", Json::Arr(rules))]));
            Ok(obj(vec![("rule", rule), ("rules", Json::Arr(rules))]))
        }
        "update_monitor_rule" => {
            let rule_id = py_str(&field(req, "rule_id"));
            let mut rules = loaded_rules(req);
            let mut updated: Option<Json> = None;
            for rule in rules.iter_mut() {
                if field(rule, "id") != s(rule_id.clone()) {
                    continue;
                }
                let mut merged = rule.clone();
                if let Json::Obj(pairs) = field(req, "fields") {
                    for (k, v) in pairs {
                        if ["id", "created_at", "last_triggered"].contains(&k.as_str()) {
                            continue;
                        }
                        set_field(&mut merged, &k, v);
                    }
                }
                let mut new_rule = normalize_rule(&merged, Some(&rule_id))?;
                set_field(&mut new_rule, "created_at", field(rule, "created_at"));
                set_field(
                    &mut new_rule,
                    "last_triggered",
                    field(rule, "last_triggered"),
                );
                *rule = new_rule.clone();
                updated = Some(new_rule);
                break;
            }
            let rules = if updated.is_some() {
                normalize_rules(&obj(vec![("rules", Json::Arr(rules))]))
            } else {
                rules
            };
            Ok(obj(vec![
                (
                    "rule",
                    match updated {
                        Some(r) => r,
                        None => Json::Null,
                    },
                ),
                ("rules", Json::Arr(rules)),
            ]))
        }
        "delete_monitor_rule" => {
            let rule_id = py_str(&field(req, "rule_id"));
            let rules = loaded_rules(req);
            let kept: Vec<Json> = rules
                .iter()
                .filter(|r| field(r, "id") != s(rule_id.clone()))
                .cloned()
                .collect();
            let deleted = kept.len() != rules.len();
            let rules = if deleted {
                normalize_rules(&obj(vec![("rules", Json::Arr(kept))]))
            } else {
                rules
            };
            Ok(obj(vec![
                ("deleted", Json::Bool(deleted)),
                ("rules", Json::Arr(rules)),
            ]))
        }
        "set_monitor_rule_enabled" => {
            let rule_id = py_str(&field(req, "rule_id"));
            let enabled = field(req, "enabled").truthy();
            let mut rules = loaded_rules(req);
            let mut updated: Option<Json> = None;
            for rule in rules.iter_mut() {
                if field(rule, "id") != s(rule_id.clone()) {
                    continue;
                }
                let mut merged = rule.clone();
                set_field(&mut merged, "enabled", Json::Bool(enabled));
                if enabled && field(rule, "kind") == s("auto_stop") {
                    let ack = field(req, "acknowledged_capacity_risk").truthy()
                        || field(rule, "acknowledged_capacity_risk").truthy();
                    set_field(
                        &mut merged,
                        "acknowledged_capacity_risk",
                        Json::Bool(ack),
                    );
                }
                let mut new_rule = normalize_rule(&merged, Some(&rule_id))?;
                set_field(&mut new_rule, "created_at", field(rule, "created_at"));
                set_field(
                    &mut new_rule,
                    "last_triggered",
                    field(rule, "last_triggered"),
                );
                *rule = new_rule.clone();
                updated = Some(new_rule);
                break;
            }
            let rules = if updated.is_some() {
                normalize_rules(&obj(vec![("rules", Json::Arr(rules))]))
            } else {
                rules
            };
            Ok(obj(vec![
                (
                    "rule",
                    match updated {
                        Some(r) => r,
                        None => Json::Null,
                    },
                ),
                ("rules", Json::Arr(rules)),
            ]))
        }
        "record_monitor_rule_trigger" => {
            let now = require_now(req)?;
            let rule_id = field(req, "rule_id");
            let mut rules = arr(&field(req, "rules"));
            for rule in rules.iter_mut() {
                if matches!(rule, Json::Obj(_)) && field(rule, "id") == rule_id {
                    set_field(rule, "last_triggered", s(isoformat_utc(now.epoch_us)));
                }
            }
            // save_monitor_rules re-normalises (bad rows dropped).
            let rules = normalize_rules(&obj(vec![("rules", Json::Arr(rules))]));
            Ok(obj(vec![("rules", Json::Arr(rules))]))
        }
        "monitor_rule_in_cooldown" => {
            let now = require_now(req)?;
            let in_cooldown =
                match parse_time_field(&field(&field(req, "rule"), "last_triggered")) {
                    Some(last) => {
                        now.epoch_us - last.epoch_us < COOLDOWN_HOURS * 3600 * 1_000_000
                    }
                    None => false,
                };
            Ok(obj(vec![("in_cooldown", Json::Bool(in_cooldown))]))
        }
        "evaluate_monitor_rules" => Ok(obj(vec![(
            "actions",
            Json::Arr(evaluate_rules(
                &field(req, "rules"),
                &field(req, "instances"),
                &field(req, "prev_states"),
            )),
        )])),
        other => Err((
            "unknown_op".to_string(),
            format!("unknown op: {other}"),
        )),
    }
}
