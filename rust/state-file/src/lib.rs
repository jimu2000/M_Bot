//! Pure state/file-layer validation and write planning. No I/O, no locks,
//! no execution: Python keeps doing the actual file writes (mkstemp +
//! os.replace + chmod, flock, SQLite) and may consult this crate first.
//!
//! Semantics are extracted from the Python sources (see README.md for the
//! per-op source map): `tgbot/_secure_io.py`, `tgbot/task_store.py`,
//! `tgbot/instance_credentials.py`, `web/auth_store.py`, `mbot_config.py`,
//! `tgbot/handlers_extra.py` (presets), `tgbot/boot_form.py` (preset
//! shape/ranges) and `tgbot/config.py` (region plans).
//!
//! Wire format (schema v1):
//!   request:  {"schema_version":1,"op":"<op>","input":{...}}
//!   success:  {"schema_version":1,"op":"<op>","ok":true,"result":{...}}
//!   error:    {"schema_version":1,"ok":false,"error":"bad_input: ..."}
//! `result` is plain data built from an allowlist only (never `calls` /
//! `logs` / command-like keys) and always carries `ok:true`, `valid`,
//! `issues` (stable machine codes; non-empty means `valid:false`) and
//! `warnings`. Inputs containing reserved keys or secret-looking strings
//! (private-key material, long Bearer tokens, `enc:v1:` ciphertext,
//! `token=...`-style assignments) are rejected with the error envelope;
//! secret values are never echoed back.

pub mod json;

use json::Json;
use std::collections::BTreeMap;

pub const OPS: [&str; 11] = [
    "atomic_write_plan",
    "secure_path_ok",
    "file_mode_plan",
    "stale_temp_plan",
    "credential_record_validate",
    "pending_credential_validate",
    "task_record_validate",
    "auth_record_validate",
    "preset_validate",
    "region_plan_validate",
    "config_value_validate",
];

/// mkstemp prefixes known to the codebase (`_secure_io.STALE_TMP_PREFIXES`
/// plus `mbot_config.save_config`'s `.mbot-config-`).
pub const KNOWN_TEMP_PREFIXES: [&str; 7] = [
    ".mbot-",
    ".cf-config-",
    ".task-",
    ".bark-",
    ".paid-",
    ".monitor-",
    ".mbot-config-",
];
/// Prefixes `cleanup_stale_temp_files` actually sweeps (no `.mbot-config-`).
pub const STALE_TEMP_PREFIXES: [&str; 6] = [
    ".mbot-",
    ".cf-config-",
    ".task-",
    ".bark-",
    ".paid-",
    ".monitor-",
];
pub const STALE_TMP_MAX_AGE_SECONDS: f64 = 86400.0;
pub const PENDING_CREDENTIAL_TTL_SECONDS: f64 = 604800.0; // 7 days

// ---------- small JSON builders ----------

fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}
fn s(v: &str) -> Json {
    Json::Str(v.to_string())
}
fn b(v: bool) -> Json {
    Json::Bool(v)
}
fn i(v: i64) -> Json {
    Json::Num(v as f64)
}
fn f(v: f64) -> Json {
    Json::Num(v)
}
fn opt_i(v: Option<i64>) -> Json {
    v.map(i).unwrap_or(Json::Null)
}
fn opt_f(v: Option<f64>) -> Json {
    v.map(f).unwrap_or(Json::Null)
}
fn opt_s(v: Option<&str>) -> Json {
    v.map(s).unwrap_or(Json::Null)
}
fn arr_str(v: &[String]) -> Json {
    Json::Arr(v.iter().map(|x| s(x)).collect())
}
fn arr_static(v: &[&str]) -> Json {
    Json::Arr(v.iter().map(|x| s(x)).collect())
}

/// Every op result: ok/valid/issues/warnings first, then op fields.
fn result(issues: Vec<String>, warnings: Vec<String>, extra: Vec<(&str, Json)>) -> Json {
    let mut pairs = vec![
        ("ok", b(true)),
        ("valid", b(issues.is_empty())),
        ("issues", arr_str(&issues)),
        ("warnings", arr_str(&warnings)),
    ];
    pairs.extend(extra);
    obj(pairs)
}

fn round_ms(x: f64) -> f64 {
    // Half away from zero, mirrored exactly in the Python reference.
    let scaled = x * 1000.0;
    let r = if scaled >= 0.0 {
        (scaled + 0.5).floor()
    } else {
        (scaled - 0.5).ceil()
    };
    r / 1000.0
}

fn octal(mode: i64) -> String {
    if (0..=0o777).contains(&mode) {
        format!("{mode:04o}")
    } else {
        String::new()
    }
}

fn has_control(text: &str) -> bool {
    text.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f)
}

// ---------- envelope ----------

pub fn error_json(message: &str) -> Json {
    obj(vec![
        ("schema_version", i(1)),
        ("ok", b(false)),
        ("error", s(message)),
    ])
}

fn ok_json(op: &str, result: Json) -> String {
    json::to_string(&obj(vec![
        ("schema_version", i(1)),
        ("op", s(op)),
        ("ok", b(true)),
        ("result", result),
    ]))
}

const RESERVED_KEYS: [&str; 34] = [
    "calls",
    "logs",
    "action",
    "command",
    "cmd",
    "shell",
    "exec",
    "execute",
    "callback",
    "subprocess",
    "system",
    "eval",
    "url",
    "root_password",
    "password",
    "passwd",
    "token",
    "api_key",
    "apikey",
    "secret",
    "private_key",
    "credential",
    "credentials",
    "authorization",
    "bearer",
    "cookie",
    "key",
    "grab_spec",
    "signature",
    "pass_phrase",
    "passphrase",
    "client_secret",
    "session_token",
    "access_token",
];

fn reserved_key(key: &str) -> bool {
    let norm = key.to_ascii_lowercase().replace('-', "_");
    if RESERVED_KEYS.contains(&norm.as_str()) {
        return true;
    }
    // *_password / *_token / *_secret / *_api_key carry secret values;
    // has_* presence flags are the sanctioned way to talk about them.
    !norm.starts_with("has_")
        && (norm.ends_with("_password")
            || norm.ends_with("_token")
            || norm.ends_with("_secret")
            || norm.ends_with("_api_key"))
}

fn secret_string(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    if lower.contains("private key")
        || lower.contains("private_key")
        || lower.contains("-----begin")
        || lower.contains("enc:v1:")
    {
        return true;
    }
    // Bearer <long token>
    let bytes = lower.as_bytes();
    let mut idx = 0;
    while let Some(pos) = lower[idx..].find("bearer") {
        let start = idx + pos + "bearer".len();
        let mut j = start;
        while j < bytes.len() && matches!(bytes[j], b' ' | b'\t' | b':' | b'=' | b'"' | b'\'') {
            j += 1;
        }
        let mut k = j;
        while k < bytes.len()
            && !matches!(
                bytes[k],
                b' ' | b'\t' | b'\n' | b'\r' | b'"' | b'\'' | b',' | b'}' | b']'
            )
        {
            k += 1;
        }
        if k - j >= 16 {
            return true;
        }
        idx = start;
        if idx >= lower.len() {
            break;
        }
    }
    // token=... / api_key: ... style assignments with a real-looking value
    for kw in [
        "token", "api_key", "api-key", "apikey", "password", "passwd", "secret",
    ] {
        let mut from = 0;
        while let Some(pos) = lower[from..].find(kw) {
            let start = from + pos + kw.len();
            let mut j = start;
            while j < bytes.len() && matches!(bytes[j], b' ' | b'\t') {
                j += 1;
            }
            if j < bytes.len() && matches!(bytes[j], b':' | b'=') {
                j += 1;
                while j < bytes.len() && matches!(bytes[j], b' ' | b'\t' | b'"' | b'\'') {
                    j += 1;
                }
                let mut k = j;
                while k < bytes.len()
                    && !matches!(
                        bytes[k],
                        b' ' | b'\t' | b'\n' | b'\r' | b'"' | b'\'' | b',' | b'}' | b']'
                    )
                {
                    k += 1;
                }
                if k - j >= 8 {
                    return true;
                }
            }
            from = start;
            if from >= lower.len() {
                break;
            }
        }
    }
    false
}

fn scan_secrets(value: &Json) -> Result<(), String> {
    match value {
        Json::Obj(map) => {
            for (k, v) in map {
                if reserved_key(k) {
                    return Err("bad_input: reserved or secret field rejected".into());
                }
                scan_secrets(v)?;
            }
            Ok(())
        }
        Json::Arr(items) => {
            for v in items {
                scan_secrets(v)?;
            }
            Ok(())
        }
        Json::Str(text) => {
            if secret_string(text) {
                Err("bad_input: secret-looking value rejected".into())
            } else {
                Ok(())
            }
        }
        _ => Ok(()),
    }
}

fn envelope(root: &Json) -> Result<(&str, &Json), String> {
    let map = root.as_obj().ok_or("bad_input: root must be object")?;
    for k in map.keys() {
        if !matches!(k.as_str(), "schema_version" | "op" | "input") {
            return Err("bad_input: unknown top-level field".into());
        }
    }
    match root.get("schema_version") {
        Some(Json::Num(n)) if *n == 1.0 => {}
        _ => return Err("bad_input: schema_version must be 1".into()),
    }
    let op = root
        .get("op")
        .and_then(Json::as_str)
        .ok_or("bad_input: op must be a string")?;
    if !OPS.contains(&op) {
        return Err("bad_input: unknown op".into());
    }
    let input = root.get("input").ok_or("bad_input: missing input")?;
    if input.as_obj().is_none() {
        return Err("bad_input: input must be object".into());
    }
    scan_secrets(input)?;
    Ok((op, input))
}

fn check_keys(input: &Json, allowed: &[&str]) -> Result<(), String> {
    if let Some(map) = input.as_obj() {
        for k in map.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err("bad_input: unknown input field".into());
            }
        }
    }
    Ok(())
}

// ---------- typed field access (wrong primary type = error envelope) ----------

fn req_str<'a>(o: &'a Json, k: &str) -> Result<&'a str, String> {
    o.get(k)
        .and_then(Json::as_str)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a string"))
}
fn req_bool(o: &Json, k: &str) -> Result<bool, String> {
    o.get(k)
        .and_then(Json::as_bool)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a boolean"))
}
fn req_num(o: &Json, k: &str) -> Result<f64, String> {
    o.get(k)
        .and_then(Json::as_f64)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a number"))
}
fn req_obj<'a>(o: &'a Json, k: &str) -> Result<&'a BTreeMap<String, Json>, String> {
    o.get(k)
        .and_then(Json::as_obj)
        .ok_or_else(|| format!("bad_input: field '{k}' must be an object"))
}
fn req_arr<'a>(o: &'a Json, k: &str) -> Result<&'a Vec<Json>, String> {
    o.get(k)
        .and_then(Json::as_arr)
        .ok_or_else(|| format!("bad_input: field '{k}' must be an array"))
}

/// Missing and explicit null both map to None; wrong type is an error.
fn opt_str<'a>(o: &'a Json, k: &str) -> Result<Option<&'a str>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Str(v)) => Ok(Some(v)),
        _ => Err(format!("bad_input: field '{k}' must be a string or null")),
    }
}
fn opt_bool(o: &Json, k: &str, default: bool) -> Result<bool, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(default),
        Some(Json::Bool(v)) => Ok(*v),
        _ => Err(format!("bad_input: field '{k}' must be a boolean")),
    }
}
fn opt_num(o: &Json, k: &str) -> Result<Option<f64>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Num(v)) => Ok(Some(*v)),
        _ => Err(format!("bad_input: field '{k}' must be a number or null")),
    }
}
fn opt_int(o: &Json, k: &str) -> Result<Option<i64>, String> {
    match opt_num(o, k)? {
        None => Ok(None),
        Some(v) if v.is_finite() && v.fract() == 0.0 && v.abs() <= 9.007_199_254_740_992e15 => {
            Ok(Some(v as i64))
        }
        _ => Err(format!("bad_input: field '{k}' must be an integer or null")),
    }
}
fn present(o: &Json, k: &str) -> bool {
    matches!(o.get(k), Some(v) if *v != Json::Null)
}

// ---------- shared pure helpers ----------

/// Lexical POSIX dirname/basename (no filesystem, no symlink resolution).
fn dirname(path: &str) -> &str {
    let trimmed = path.trim_end_matches('/');
    if trimmed.is_empty() {
        return if path.starts_with('/') { "/" } else { "" };
    }
    match trimmed.rfind('/') {
        None => "",
        Some(0) => "/",
        Some(idx) => &trimmed[..idx],
    }
}
fn basename(path: &str) -> &str {
    let trimmed = path.trim_end_matches('/');
    match trimmed.rfind('/') {
        None => trimmed,
        Some(idx) => &trimmed[idx + 1..],
    }
}

/// Lexically normalize `.` / `..` segments. Absolute paths clamp at `/`;
/// relative paths keep leading `..` segments.
fn normalize_path(path: &str) -> String {
    let absolute = path.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for seg in path.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                if matches!(parts.last(), Some(&p) if p != "..") {
                    parts.pop();
                } else if !absolute {
                    parts.push("..");
                }
            }
            _ => parts.push(seg),
        }
    }
    let joined = parts.join("/");
    if absolute {
        format!("/{joined}")
    } else if joined.is_empty() {
        ".".to_string()
    } else {
        joined
    }
}

/// SSH-port coercion mirroring `int(ssh_port)` + 1..=65535 in
/// `save_credential` / `get_ssh_port` / `update_credential_ssh_port`,
/// except JSON booleans are not accepted as integers here.
fn normalize_port(value: Option<&Json>) -> (Option<i64>, Option<&'static str>) {
    let parsed: Option<i64> = match value {
        None | Some(Json::Null) => return (None, None),
        Some(Json::Num(n)) => {
            if !n.is_finite() || n.fract() != 0.0 {
                return (None, Some("ssh_port_invalid"));
            }
            if *n < 1.0 || *n > 65535.0 {
                return (None, Some("ssh_port_out_of_range"));
            }
            Some(*n as i64)
        }
        Some(Json::Str(text)) => {
            let t = text.trim();
            let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
            if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
                return (None, Some("ssh_port_invalid"));
            }
            if digits.len() > 18 {
                return (None, Some("ssh_port_out_of_range"));
            }
            match t.parse::<i64>() {
                Ok(v) => Some(v),
                Err(_) => return (None, Some("ssh_port_out_of_range")),
            }
        }
        _ => return (None, Some("ssh_port_invalid")),
    };
    match parsed {
        Some(v) if (1..=65535).contains(&v) => (Some(v), None),
        _ => (None, Some("ssh_port_out_of_range")),
    }
}

fn ip_valid(text: &str) -> bool {
    !text.contains('%')
        && !text.chars().any(|c| c.is_whitespace())
        && text.parse::<std::net::IpAddr>().is_ok()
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

fn days_in_month(y: i64, m: i64) -> i64 {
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

/// Parse the ISO-8601 shapes `datetime.fromisoformat` accepts for the
/// timestamps this codebase writes (`isoformat()` output, optional `Z` /
/// offset; naive values are treated as UTC, as in
/// `_pending_entry_is_expired`). Returns epoch seconds.
fn parse_iso_epoch(text: &str) -> Option<f64> {
    let t = text.trim();
    let bytes = t.as_bytes();
    let digit = |idx: usize| -> Option<i64> {
        bytes
            .get(idx)
            .filter(|c| c.is_ascii_digit())
            .map(|c| (c - b'0') as i64)
    };
    let num2 = |idx: usize| -> Option<i64> { Some(digit(idx)? * 10 + digit(idx + 1)?) };
    if t.len() < 10 || bytes.get(4) != Some(&b'-') || bytes.get(7) != Some(&b'-') {
        return None;
    }
    let year = num2(0)? * 100 + num2(2)?;
    let month = num2(5)?;
    let day = num2(8)?;
    if !(1..=12).contains(&month) || day < 1 || day > days_in_month(year, month) {
        return None;
    }
    let mut epoch = days_from_civil(year, month, day) as f64 * 86400.0;
    if t.len() == 10 {
        return Some(epoch);
    }
    if !matches!(bytes.get(10), Some(b'T') | Some(b' ')) {
        return None;
    }
    let hour = num2(11)?;
    if bytes.get(13) != Some(&b':') {
        return None;
    }
    let minute = num2(14)?;
    if hour > 23 || minute > 59 {
        return None;
    }
    let mut idx = 16;
    let mut second = 0i64;
    if bytes.get(idx) == Some(&b':') {
        second = num2(idx + 1)?;
        if second > 59 {
            return None;
        }
        idx += 3;
    }
    let mut frac = 0.0f64;
    if matches!(bytes.get(idx), Some(b'.') | Some(b',')) {
        let start = idx + 1;
        let mut end = start;
        while end < t.len() && bytes[end].is_ascii_digit() {
            end += 1;
        }
        if end == start || end - start > 9 {
            return None;
        }
        frac = format!("0.{}", &t[start..end]).parse().ok()?;
        idx = end;
    }
    epoch += (hour * 3600 + minute * 60 + second) as f64 + frac;
    if idx == t.len() {
        return Some(epoch);
    }
    match bytes[idx] {
        b'Z' | b'z' if idx + 1 == t.len() => Some(epoch),
        b'+' | b'-' => {
            let sign = if bytes[idx] == b'+' { 1.0 } else { -1.0 };
            let rest = &t[idx + 1..];
            let (oh, om) = if rest.len() == 2 {
                (num2(idx + 1)?, 0)
            } else if rest.len() == 4 {
                (num2(idx + 1)?, num2(idx + 3)?)
            } else if rest.len() == 5 && rest.as_bytes()[2] == b':' {
                (num2(idx + 1)?, num2(idx + 4)?)
            } else {
                return None;
            };
            if oh > 23 || om > 59 {
                return None;
            }
            Some(epoch - sign * (oh * 3600 + om * 60) as f64)
        }
        _ => None,
    }
}

// ---------- op: atomic_write_plan ----------
// Source: tgbot/_secure_io.atomic_write_text/atomic_write_json and
// mbot_config.save_config (mkstemp in parent dir + os.replace + chmod,
// parent created 0700). Pure plan only; Python still writes.

fn op_atomic_write_plan(input: &Json) -> Result<Json, String> {
    check_keys(input, &["path", "mode", "temp_prefix"])?;
    let path = req_str(input, "path")?;
    let mode = opt_int(input, "mode")?.unwrap_or(0o600);
    let prefix = opt_str(input, "temp_prefix")?.unwrap_or(".mbot-");
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if path.is_empty() {
        issues.push("path_empty".into());
    }
    if has_control(path) {
        issues.push("path_control_char".into());
    }
    if path.len() > 1 && path.ends_with('/') {
        issues.push("path_trailing_slash".into());
    }
    let base = basename(path);
    if base.is_empty() || base == "." || base == ".." {
        issues.push("basename_invalid".into());
    }
    if !(0..=0o777).contains(&mode) {
        issues.push("mode_out_of_range".into());
    } else {
        if mode & 0o077 != 0 {
            issues.push("mode_too_wide".into());
        }
        if mode & 0o400 == 0 {
            warnings.push("mode_no_owner_read".into());
        }
        if mode & 0o200 == 0 {
            warnings.push("mode_no_owner_write".into());
        }
    }
    if !KNOWN_TEMP_PREFIXES.contains(&prefix) {
        issues.push("temp_prefix_unknown".into());
    }
    if !path.is_empty() && !path.starts_with('/') {
        warnings.push("path_relative".into());
    }
    let parent = dirname(path);
    let temp_dir = if parent.is_empty() { "." } else { parent };
    Ok(result(
        issues,
        warnings,
        vec![
            ("parent", s(parent)),
            ("temp_dir", s(temp_dir)),
            ("basename", s(base)),
            ("temp_prefix", s(prefix)),
            ("file_mode", i(mode)),
            ("file_mode_octal", s(&octal(mode))),
            ("dir_mode", i(0o700)),
            ("dir_mode_octal", s("0700")),
            ("create_parent", b(!parent.is_empty())),
            ("replace", b(true)),
            ("chmod_after_replace", b(true)),
            ("temp_name_random", b(true)),
        ],
    ))
}

// ---------- op: secure_path_ok ----------
// Source: tgbot/task_store._is_trusted_tasks_path/tasks_path (path must
// live under a trusted directory). Lexical only: Python's realpath also
// resolves symlinks, which stays Python's job before writing.

fn op_secure_path_ok(input: &Json) -> Result<Json, String> {
    check_keys(input, &["path", "allowed_dirs", "require_absolute"])?;
    let path = req_str(input, "path")?;
    let allowed = req_arr(input, "allowed_dirs")?;
    let require_absolute = opt_bool(input, "require_absolute", true)?;
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if path.is_empty() {
        issues.push("path_empty".into());
    }
    if has_control(path) {
        issues.push("path_control_char".into());
    }
    if require_absolute && !path.is_empty() && !path.starts_with('/') {
        issues.push("path_relative".into());
    }
    if path.split('/').any(|seg| seg == "..") {
        warnings.push("path_traversal".into());
    }
    if allowed.is_empty() {
        issues.push("allowed_dirs_empty".into());
    }
    let mut dirs: Vec<String> = Vec::new();
    for (idx, entry) in allowed.iter().enumerate() {
        let dir = entry
            .as_str()
            .ok_or("bad_input: field 'allowed_dirs' must contain strings")?;
        if dir.is_empty() {
            issues.push(format!("allowed_dir_empty:{idx}"));
        }
        if has_control(dir) {
            issues.push(format!("allowed_dir_control_char:{idx}"));
        }
        if require_absolute && !dir.is_empty() && !dir.starts_with('/') {
            issues.push(format!("allowed_dir_relative:{idx}"));
        }
        dirs.push(normalize_path(dir));
    }
    let normalized = if path.is_empty() || has_control(path) {
        None
    } else {
        Some(normalize_path(path))
    };
    let mut matched: Option<String> = None;
    if issues.is_empty() {
        if let Some(norm) = &normalized {
            for dir in &dirs {
                let inside = norm == dir || dir == "/" || norm.starts_with(&format!("{dir}/"));
                if inside {
                    matched = Some(dir.clone());
                    break;
                }
            }
        }
        if matched.is_none() {
            issues.push("path_not_trusted".into());
        }
    }
    let parent = normalized.as_deref().and_then(|norm| {
        let p = dirname(norm);
        if p.is_empty() {
            None
        } else {
            Some(p.to_string())
        }
    });
    Ok(result(
        issues,
        warnings,
        vec![
            ("trusted", b(matched.is_some())),
            ("normalized_path", opt_s(normalized.as_deref())),
            ("parent", opt_s(parent.as_deref())),
            ("matched_dir", opt_s(matched.as_deref())),
        ],
    ))
}

// ---------- op: file_mode_plan ----------
// Source: tgbot/_secure_io.audit_file_mode (file: exact mode or chmod;
// missing file needs nothing) and ensure_dir_mode (dir: chmod only when
// bits outside the expected mask are set, so 0500 vs 0700 is left alone).

fn op_file_mode_plan(input: &Json) -> Result<Json, String> {
    check_keys(input, &["kind", "exists", "current_mode", "expected_mode"])?;
    let kind = req_str(input, "kind")?;
    let exists = req_bool(input, "exists")?;
    let current = opt_int(input, "current_mode")?;
    let expected =
        opt_int(input, "expected_mode")?.unwrap_or(if kind == "dir" { 0o700 } else { 0o600 });
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if kind != "file" && kind != "dir" {
        issues.push("unknown_kind".into());
    }
    if !(0..=0o777).contains(&expected) {
        issues.push("expected_mode_out_of_range".into());
    }
    if let Some(cur) = current {
        if !(0..=0o777).contains(&cur) {
            issues.push("current_mode_out_of_range".into());
        }
    }
    if exists && current.is_none() {
        issues.push("current_mode_missing".into());
    }
    if !exists && current.is_some() {
        warnings.push("current_mode_present_but_not_exists".into());
    }
    let too_wide = exists
        && current
            .map(|cur| (0..=0o777).contains(&cur) && cur & !expected != 0)
            .unwrap_or(false);
    let action = if !issues.is_empty() {
        "none"
    } else if !exists {
        "create"
    } else if kind == "dir" {
        if too_wide {
            "chmod"
        } else {
            "none"
        }
    } else if current == Some(expected) {
        "none"
    } else {
        "chmod"
    };
    if issues.is_empty() && exists && kind == "dir" && action == "none" && current != Some(expected)
    {
        warnings.push("dir_mode_narrower_than_expected".into());
    }
    if issues.is_empty() && exists && kind == "file" && action == "chmod" && !too_wide {
        warnings.push("file_mode_differs_not_wider".into());
    }
    let target = if !issues.is_empty() {
        None
    } else if action == "none" {
        current
    } else {
        Some(expected)
    };
    Ok(result(
        issues,
        warnings,
        vec![
            ("kind", s(kind)),
            ("exists", b(exists)),
            ("current_mode", opt_i(current)),
            ("expected_mode", i(expected)),
            ("expected_mode_octal", s(&octal(expected))),
            ("target_mode", opt_i(target)),
            ("action", s(action)),
            ("too_wide", b(too_wide)),
        ],
    ))
}

// ---------- op: stale_temp_plan ----------
// Source: tgbot/_secure_io.cleanup_stale_temp_files (top-level files
// only, known prefix or .tmp suffix, mtime strictly older than cutoff).

fn op_stale_temp_plan(input: &Json) -> Result<Json, String> {
    check_keys(input, &["entries", "now", "max_age_seconds", "prefixes"])?;
    let entries = req_arr(input, "entries")?;
    let now = req_num(input, "now")?;
    let max_age = opt_num(input, "max_age_seconds")?.unwrap_or(STALE_TMP_MAX_AGE_SECONDS);
    let mut prefixes: Vec<String> = STALE_TEMP_PREFIXES.iter().map(|p| p.to_string()).collect();
    if let Some(raw) = input.get("prefixes") {
        if *raw != Json::Null {
            let arr = raw
                .as_arr()
                .ok_or("bad_input: field 'prefixes' must be an array or null")?;
            prefixes = Vec::new();
            for entry in arr {
                prefixes.push(
                    entry
                        .as_str()
                        .ok_or("bad_input: field 'prefixes' must contain strings")?
                        .to_string(),
                );
            }
        }
    }
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if !now.is_finite() || !max_age.is_finite() {
        issues.push("non_finite_number".into());
    }
    if max_age < 0.0 {
        issues.push("max_age_negative".into());
    }
    let cutoff = round_ms(now - max_age);
    let mut remove: Vec<String> = Vec::new();
    let mut removed_entries = 0i64;
    let mut seen: Vec<String> = Vec::new();
    for entry in entries {
        let map = entry
            .as_obj()
            .ok_or("bad_input: field 'entries' must contain objects")?;
        for k in map.keys() {
            if !matches!(k.as_str(), "name" | "mtime" | "is_file") {
                return Err("bad_input: unknown entry field".into());
            }
        }
        let name = req_str(entry, "name")?;
        let mtime = req_num(entry, "mtime")?;
        let is_file = req_bool(entry, "is_file")?;
        if !mtime.is_finite() && !issues.contains(&"non_finite_number".to_string()) {
            issues.push("non_finite_number".into());
        }
        if seen.contains(&name.to_string()) {
            if !warnings.contains(&"duplicate_name".to_string()) {
                warnings.push("duplicate_name".into());
            }
        } else {
            seen.push(name.to_string());
        }
        if !issues.is_empty() {
            continue;
        }
        let top_level = !name.is_empty()
            && !name.contains('/')
            && name != "."
            && name != ".."
            && !has_control(name);
        let stale_name = name.ends_with(".tmp")
            || prefixes
                .iter()
                .any(|p| !p.is_empty() && name.starts_with(p.as_str()));
        if top_level && is_file && stale_name && mtime < cutoff {
            removed_entries += 1;
            if !remove.contains(&name.to_string()) {
                remove.push(name.to_string());
            }
        }
    }
    if !issues.is_empty() {
        remove.clear();
        removed_entries = 0;
    }
    let total = entries.len() as i64;
    Ok(result(
        issues,
        warnings,
        vec![
            ("cutoff", f(cutoff)),
            ("remove", arr_str(&remove)),
            ("removed_count", i(removed_entries)),
            ("keep_count", i(total - removed_entries)),
            ("total_count", i(total)),
        ],
    ))
}

// ---------- op: credential_record_validate ----------
// Source: tgbot/instance_credentials.save_credential /
// update_credential_ssh_port / new_pending_credential record shape
// {ip, root_password, updated_at, instance_name, ssh_port[, pending_grab,
// task_id]}. The password itself never crosses this boundary: callers
// pass has_password / password_encrypted presence flags only.

fn op_credential_record_validate(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &[
            "has_password",
            "password_encrypted",
            "ip",
            "instance_name",
            "ssh_port",
            "updated_at",
            "pending_grab",
            "task_id",
        ],
    )?;
    let has_password = opt_bool(input, "has_password", false)?;
    let password_encrypted = opt_bool(input, "password_encrypted", false)?;
    let ip = opt_str(input, "ip")?;
    let instance_name = opt_str(input, "instance_name")?;
    let updated_at = opt_str(input, "updated_at")?;
    let pending = opt_bool(input, "pending_grab", false)?;
    let task_id = opt_str(input, "task_id")?;
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if password_encrypted && !has_password {
        issues.push("encrypted_without_password".into());
    }
    let password_state = if !has_password {
        "absent"
    } else if password_encrypted {
        "encrypted"
    } else {
        warnings.push("password_plaintext".into());
        "plaintext"
    };
    let has_ip = matches!(ip, Some(v) if !v.is_empty());
    match ip {
        None => warnings.push("ip_missing".into()),
        Some("") => warnings.push("ip_missing".into()),
        Some(v) if !ip_valid(v) => issues.push("ip_invalid".into()),
        _ => {}
    }
    let has_name = matches!(instance_name, Some(v) if !v.is_empty());
    match instance_name {
        Some("") => warnings.push("instance_name_empty".into()),
        Some(v) => {
            if has_control(v) {
                issues.push("instance_name_control_char".into());
            }
            if v.chars().count() > 128 {
                issues.push("instance_name_too_long".into());
            }
        }
        None => {}
    }
    let (port, port_issue) = normalize_port(input.get("ssh_port"));
    if let Some(code) = port_issue {
        issues.push(code.into());
    }
    match updated_at {
        None | Some("") => warnings.push("updated_at_missing".into()),
        Some(v) if parse_iso_epoch(v).is_none() => issues.push("updated_at_invalid".into()),
        _ => {}
    }
    if pending && !has_password {
        issues.push("pending_without_password".into());
    }
    if pending && has_ip {
        warnings.push("pending_with_ip".into());
    }
    if matches!(task_id, Some(v) if !v.is_empty()) && !pending {
        warnings.push("task_id_without_pending".into());
    }
    Ok(result(
        issues,
        warnings,
        vec![
            ("normalized_ssh_port", opt_i(port)),
            ("password_state", s(password_state)),
            ("is_pending", b(pending)),
            ("has_ip", b(has_ip)),
            ("has_instance_name", b(has_name)),
        ],
    ))
}

// ---------- op: pending_credential_validate ----------
// Source: tgbot/instance_credentials.PENDING_REF_RE,
// _pending_entry_is_expired (unparseable/missing updated_at = not
// expired; naive timestamps read as UTC; strictly older than TTL).

fn op_pending_credential_validate(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &["ref", "updated_at", "now_epoch", "max_age_seconds"],
    )?;
    let reference = req_str(input, "ref")?;
    let updated_at = opt_str(input, "updated_at")?;
    let now = req_num(input, "now_epoch")?;
    let max_age = opt_num(input, "max_age_seconds")?.unwrap_or(PENDING_CREDENTIAL_TTL_SECONDS);
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let ref_valid = (8..=64).contains(&reference.len())
        && reference
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-');
    if !ref_valid {
        issues.push("ref_invalid".into());
    }
    if !now.is_finite() || !max_age.is_finite() {
        issues.push("non_finite_number".into());
    }
    if max_age < 0.0 {
        issues.push("max_age_negative".into());
    }
    let created = match updated_at {
        None | Some("") => {
            warnings.push("updated_at_missing".into());
            None
        }
        Some(v) => match parse_iso_epoch(v) {
            Some(epoch) => Some(epoch),
            None => {
                warnings.push("updated_at_unparseable".into());
                None
            }
        },
    };
    let (expired, age, expires_at) = match created {
        Some(epoch) if issues.is_empty() => {
            let age = now - epoch;
            (
                age > max_age,
                Some(round_ms(age)),
                Some(round_ms(epoch + max_age)),
            )
        }
        _ => (false, None, None),
    };
    Ok(result(
        issues,
        warnings,
        vec![
            ("ref_valid", b(ref_valid)),
            ("expired", b(expired)),
            ("age_seconds", opt_f(age)),
            ("expires_at_epoch", opt_f(expires_at)),
            ("ttl_seconds", f(max_age)),
        ],
    ))
}

// ---------- op: task_record_validate ----------
// Source: tgbot/task_store._normalize defaults, _read_records_unlocked
// (dict with truthy id), TERMINAL_STATUSES, create_record id shape
// (<origin>-<kind initial><n>, legacy <letter><n>), request_cancel
// (only pending/running), summary_record field allowlist. Log/detail
// contents stay in Python; only counts/lengths cross.

pub const TASK_STATUSES: [&str; 5] = ["pending", "running", "done", "failed", "cancelled"];
pub const TASK_TERMINAL_STATUSES: [&str; 3] = ["done", "failed", "cancelled"];
pub const TASK_SUMMARY_FIELDS: [&str; 8] = [
    "id",
    "kind",
    "status",
    "detail",
    "label",
    "created_at",
    "origin",
    "cancel_requested",
];

fn op_task_record_validate(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &[
            "id",
            "kind",
            "status",
            "label",
            "log_count",
            "has_result",
            "has_grab_spec",
            "created_at",
            "origin",
            "cancel_requested",
            "detail_length",
        ],
    )?;
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    // id
    let id = opt_str(input, "id")?;
    let id_ok = matches!(id, Some(v) if !v.is_empty());
    if !id_ok {
        issues.push("id_missing_or_empty".into());
    }
    let mut id_origin: Option<&str> = None;
    let mut id_letter: Option<char> = None;
    let mut legacy_id = false;
    if let Some(v) = id.filter(|v| !v.is_empty()) {
        let parse_tail = |tail: &str| -> Option<char> {
            let mut chars = tail.chars();
            let letter = chars.next()?;
            let digits: String = chars.collect();
            if letter.is_ascii_lowercase()
                && !digits.is_empty()
                && digits.bytes().all(|c| c.is_ascii_digit())
            {
                Some(letter)
            } else {
                None
            }
        };
        if let Some(tail) = v.strip_prefix("bot-") {
            id_origin = Some("bot");
            id_letter = parse_tail(tail);
        } else if let Some(tail) = v.strip_prefix("web-") {
            id_origin = Some("web");
            id_letter = parse_tail(tail);
        } else {
            legacy_id = true;
            id_letter = parse_tail(v);
        }
        if id_letter.is_none() {
            issues.push("id_format_invalid".into());
            legacy_id = false;
        } else if legacy_id {
            warnings.push("legacy_id".into());
        }
    }
    // kind (missing -> "?" per _normalize; explicit null is invalid)
    let kind_missing = input.get("kind").is_none();
    let kind = opt_str(input, "kind")?;
    let normalized_kind: Option<String> = if kind_missing {
        warnings.push("kind_defaulted".into());
        Some("?".to_string())
    } else {
        match kind {
            Some(v) if !v.is_empty() => Some(v.to_string()),
            _ => {
                issues.push("kind_empty".into());
                None
            }
        }
    };
    if let (Some(letter), Some(k)) = (id_letter, normalized_kind.as_deref()) {
        if k != "?" && k.chars().next().map(|c| c.to_ascii_lowercase()) != Some(letter) {
            warnings.push("id_kind_mismatch".into());
        }
    }
    // status (missing -> "cancelled" per _normalize)
    let status_missing = input.get("status").is_none();
    let status = opt_str(input, "status")?;
    let normalized_status: Option<String> = if status_missing {
        warnings.push("status_defaulted".into());
        Some("cancelled".to_string())
    } else {
        match status {
            Some(v) if TASK_STATUSES.contains(&v) => Some(v.to_string()),
            _ => {
                issues.push("status_unknown".into());
                None
            }
        }
    };
    // origin (missing -> "web" per _normalize)
    let origin_missing = input.get("origin").is_none();
    let origin = opt_str(input, "origin")?;
    let normalized_origin: Option<String> = if origin_missing {
        Some("web".to_string())
    } else {
        match origin {
            Some(v @ ("bot" | "web")) => Some(v.to_string()),
            _ => {
                issues.push("origin_unknown".into());
                None
            }
        }
    };
    if let (Some(from_id), Some(norm)) = (id_origin, normalized_origin.as_deref()) {
        if from_id != norm {
            warnings.push("id_origin_mismatch".into());
        }
    }
    if legacy_id && normalized_origin.as_deref() == Some("bot") {
        warnings.push("legacy_id_bot_origin".into());
    }
    // created_at
    let created_at = opt_num(input, "created_at")?;
    match created_at {
        None => warnings.push("created_at_missing".into()),
        Some(v) if !v.is_finite() || v <= 0.0 => issues.push("created_at_invalid".into()),
        _ => {}
    }
    let log_count = opt_int(input, "log_count")?.unwrap_or(0);
    if log_count < 0 {
        issues.push("log_count_negative".into());
    }
    let detail_length = opt_int(input, "detail_length")?.unwrap_or(0);
    if detail_length < 0 {
        issues.push("detail_length_negative".into());
    }
    if let Some(label) = opt_str(input, "label")? {
        if label.chars().count() > 500 {
            warnings.push("label_over_summary_limit".into());
        }
    }
    let cancel_requested = opt_bool(input, "cancel_requested", false)?;
    let is_terminal = normalized_status
        .as_deref()
        .map(|v| TASK_TERMINAL_STATUSES.contains(&v))
        .unwrap_or(false);
    let is_running = matches!(normalized_status.as_deref(), Some("pending" | "running"));
    if cancel_requested && is_terminal {
        warnings.push("cancel_on_terminal".into());
    }
    Ok(result(
        issues,
        warnings,
        vec![
            ("normalized_id", opt_s(id.filter(|v| !v.is_empty()))),
            ("normalized_kind", opt_s(normalized_kind.as_deref())),
            ("normalized_status", opt_s(normalized_status.as_deref())),
            ("normalized_origin", opt_s(normalized_origin.as_deref())),
            ("is_terminal", b(is_terminal)),
            ("is_running", b(is_running)),
            ("cancel_requested", b(cancel_requested)),
            ("log_count", i(log_count)),
            ("has_result", b(opt_bool(input, "has_result", false)?)),
            ("has_grab_spec", b(opt_bool(input, "has_grab_spec", false)?)),
            ("created_at", opt_f(created_at)),
            ("summary_fields", arr_static(&TASK_SUMMARY_FIELDS)),
        ],
    ))
}

// ---------- op: auth_record_validate ----------
// Source: web/auth_store.py _SCHEMA (sessions / login_guard /
// telegram_codes / telegram_cooldowns / telegram_send_limits /
// magic_tokens / captchas / captcha_rate / reauth / meta). Secret
// columns (token/code/answer/token_hash/key/value) cross only as
// has_* presence flags; SQLite itself stays in Python.

#[derive(Clone, Copy, PartialEq)]
enum AuthKind {
    SecretBool,
    NonEmptyStr,
    EpochPositive,
    EpochNonNegative,
    CountNonNegative,
}
use AuthKind::*;
// (column, input field, kind, required)
type AuthField = (&'static str, &'static str, AuthKind, bool);
const AUTH_TABLES: [(&str, &[AuthField]); 10] = [
    (
        "sessions",
        &[
            ("token", "has_token", SecretBool, true),
            ("username", "username", NonEmptyStr, true),
            ("expires", "expires", EpochPositive, true),
            (
                "password_version",
                "password_version",
                CountNonNegative,
                false,
            ),
        ],
    ),
    (
        "login_guard",
        &[
            ("username", "username", NonEmptyStr, true),
            ("failures", "failures", CountNonNegative, true),
            ("locked_until", "locked_until", EpochNonNegative, true),
            ("lock_level", "lock_level", CountNonNegative, true),
        ],
    ),
    (
        "telegram_codes",
        &[
            ("code_id", "has_code_id", SecretBool, true),
            ("code", "has_code", SecretBool, true),
            ("expires", "expires", EpochPositive, true),
            ("failures", "failures", CountNonNegative, true),
        ],
    ),
    (
        "telegram_cooldowns",
        &[
            ("client_key", "client_key", NonEmptyStr, true),
            ("last_sent", "last_sent", EpochNonNegative, true),
        ],
    ),
    (
        "telegram_send_limits",
        &[
            ("client_key", "client_key", NonEmptyStr, true),
            ("hour_window", "hour_window", CountNonNegative, true),
            ("hour_count", "hour_count", CountNonNegative, true),
            ("day_window", "day_window", CountNonNegative, true),
            ("day_count", "day_count", CountNonNegative, true),
        ],
    ),
    (
        "magic_tokens",
        &[
            ("token", "has_token", SecretBool, true),
            ("expires", "expires", EpochPositive, true),
        ],
    ),
    (
        "captchas",
        &[
            ("captcha_id", "has_captcha_id", SecretBool, true),
            ("answer", "has_answer", SecretBool, true),
            ("expires", "expires", EpochPositive, true),
        ],
    ),
    (
        "captcha_rate",
        &[
            ("client_key", "client_key", NonEmptyStr, true),
            ("window_start", "window_start", EpochNonNegative, true),
            ("count", "count", CountNonNegative, true),
        ],
    ),
    (
        "reauth",
        &[
            ("token_hash", "has_token_hash", SecretBool, true),
            ("reauth_at", "reauth_at", EpochNonNegative, true),
        ],
    ),
    (
        "meta",
        &[
            ("key", "has_key", SecretBool, true),
            ("value", "has_value", SecretBool, true),
        ],
    ),
];
const AUTH_INPUT_FIELDS: [&str; 23] = [
    "has_token",
    "has_code_id",
    "has_code",
    "has_captcha_id",
    "has_answer",
    "has_token_hash",
    "has_key",
    "has_value",
    "username",
    "client_key",
    "expires",
    "failures",
    "locked_until",
    "lock_level",
    "password_version",
    "last_sent",
    "hour_window",
    "hour_count",
    "day_window",
    "day_count",
    "window_start",
    "count",
    "reauth_at",
];

fn op_auth_record_validate(input: &Json) -> Result<Json, String> {
    let mut allowed: Vec<&str> = vec!["table", "now_epoch"];
    allowed.extend(AUTH_INPUT_FIELDS);
    check_keys(input, &allowed)?;
    let table = req_str(input, "table")?;
    let now = opt_num(input, "now_epoch")?;
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let spec = AUTH_TABLES.iter().find(|(name, _)| *name == table);
    let (required_fields, missing_fields, is_expired) = match spec {
        None => {
            issues.push("unknown_table".into());
            (Vec::new(), Vec::new(), None)
        }
        Some((_, fields)) => {
            let mut missing: Vec<String> = Vec::new();
            for (column, field, kind, required) in *fields {
                let is_present = present(input, field);
                let mut ok = true;
                match kind {
                    SecretBool => {
                        ok = opt_bool(input, field, false)?;
                    }
                    NonEmptyStr => {
                        ok = matches!(opt_str(input, field)?, Some(v) if !v.is_empty());
                    }
                    EpochPositive | EpochNonNegative => {
                        match opt_num(input, field)? {
                            None => ok = false,
                            Some(v) => {
                                let valid = v.is_finite()
                                    && if *kind == EpochPositive {
                                        v > 0.0
                                    } else {
                                        v >= 0.0
                                    };
                                if !valid {
                                    issues.push(format!("invalid_field:{column}"));
                                    ok = true; // present but invalid, not missing
                                }
                            }
                        }
                    }
                    CountNonNegative => match input.get(field) {
                        None | Some(Json::Null) => ok = false,
                        Some(Json::Num(v)) => {
                            if !v.is_finite() || v.fract() != 0.0 || *v < 0.0 {
                                issues.push(format!("invalid_field:{column}"));
                            }
                        }
                        _ => {
                            return Err(format!(
                                "bad_input: field '{field}' must be a number or null"
                            ))
                        }
                    },
                }
                if *required && !ok {
                    missing.push(column.to_string());
                    issues.push(format!("missing_field:{column}"));
                }
                let _ = is_present;
            }
            // Columns from other tables must not ride along.
            let own: Vec<&str> = fields.iter().map(|(_, f, _, _)| *f).collect();
            for field in AUTH_INPUT_FIELDS {
                if own.contains(&field) {
                    continue;
                }
                let supplied = match input.get(field) {
                    None | Some(Json::Null) | Some(Json::Bool(false)) => false,
                    Some(Json::Str(v)) => !v.is_empty(),
                    Some(_) => true,
                };
                if supplied {
                    issues.push(format!("unexpected_field:{field}"));
                }
            }
            let required: Vec<String> = fields
                .iter()
                .filter(|(_, _, _, req)| *req)
                .map(|(column, _, _, _)| column.to_string())
                .collect();
            let expires = opt_num(input, "expires")?;
            let is_expired = match (expires, now) {
                (Some(exp), Some(at)) if exp.is_finite() && at.is_finite() => {
                    if exp <= at {
                        warnings.push("expired".into());
                    }
                    Some(exp <= at)
                }
                _ => None,
            };
            if table == "login_guard" {
                if let (Some(until), Some(at)) = (opt_num(input, "locked_until")?, now) {
                    if until > at {
                        warnings.push("currently_locked".into());
                    }
                }
            }
            (required, missing, is_expired)
        }
    };
    Ok(result(
        issues,
        warnings,
        vec![
            ("table", s(table)),
            ("required_fields", arr_str(&required_fields)),
            ("missing_fields", arr_str(&missing_fields)),
            ("is_expired", is_expired.map(b).unwrap_or(Json::Null)),
        ],
    ))
}

// ---------- op: preset_validate ----------
// Source: tgbot/boot_form.build_preset (preset keys), validate_form
// (A1 free cap 4/24, disk 50-200, count 1-10, delay 1-3600, SSH port
// 1-65535, reserved-IP and DD/root-login rules, AD tenant prefix),
// handlers_extra.save_preset (root_password stripped before saving --
// here it is rejected by the secret scan instead), form_from_preset
// (public_ip_mode fallback, count fallback). Values are never echoed.

pub const PRESET_FIELDS: [&str; 31] = [
    "shape",
    "ocpus",
    "memory_gb",
    "target_cpu",
    "display_name",
    "image_id",
    "subnet_id",
    "availability_domain",
    "ssh_keys_file",
    "ssh_public_key",
    "count",
    "boot_volume_size_gbs",
    "assign_public_ip",
    "public_ip_mode",
    "reserved_ip_id",
    "reserved_ip_create",
    "reserved_ip_address",
    "reserved_ip_name",
    "assign_ipv6",
    "startup_script",
    "root_login",
    "dd",
    "install_security",
    "disable_password_login",
    "ssh_port",
    "min_delay",
    "max_delay",
    "cpu",
    "os",
    "note",
    "saved_at",
];
const SHAPE_A1_FLEX: &str = "VM.Standard.A1.Flex";
const SHAPE_E2_MICRO: &str = "VM.Standard.E2.1.Micro";
const PUBLIC_IP_MODES: [&str; 3] = ["ephemeral", "reserved_existing", "reserved_new"];

fn shape_format_ok(shape: &str) -> bool {
    // boot_form._SHAPE_RE: ^(VM|BM)\.[A-Za-z0-9]+(\.[A-Za-z0-9_-]+)+$
    let parts: Vec<&str> = shape.split('.').collect();
    if parts.len() < 3 || !matches!(parts[0], "VM" | "BM") {
        return false;
    }
    if parts[1].is_empty() || !parts[1].bytes().all(|c| c.is_ascii_alphanumeric()) {
        return false;
    }
    parts[2..].iter().all(|seg| {
        !seg.is_empty()
            && seg
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
    })
}

fn region_format_ok(region: &str) -> bool {
    // e.g. ap-singapore-1, us-sanjose-1, eu-frankfurt-1
    let parts: Vec<&str> = region.split('-').collect();
    if parts.len() < 3 {
        return false;
    }
    let head = parts[0];
    if !(2..=3).contains(&head.len()) || !head.bytes().all(|c| c.is_ascii_lowercase()) {
        return false;
    }
    let last = parts[parts.len() - 1];
    if last.is_empty() || !last.bytes().all(|c| c.is_ascii_digit()) {
        return false;
    }
    parts[1..parts.len() - 1]
        .iter()
        .all(|seg| !seg.is_empty() && seg.bytes().all(|c| c.is_ascii_lowercase()))
}

fn preset_str<'a>(preset: &'a BTreeMap<String, Json>, key: &str) -> Option<&'a str> {
    preset.get(key).and_then(Json::as_str)
}
fn preset_nonempty(preset: &BTreeMap<String, Json>, key: &str) -> bool {
    matches!(preset_str(preset, key), Some(v) if !v.is_empty())
}
fn preset_bool(preset: &BTreeMap<String, Json>, key: &str) -> Option<bool> {
    preset.get(key).and_then(Json::as_bool)
}

fn op_preset_validate(input: &Json) -> Result<Json, String> {
    check_keys(input, &["preset"])?;
    let preset = req_obj(input, "preset")?;
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    for key in preset.keys() {
        if !PRESET_FIELDS.contains(&key.as_str()) {
            issues.push(format!("unknown_field:{key}"));
        }
    }
    // shape
    let shape = preset_str(preset, "shape");
    let known_shape = matches!(shape, Some(SHAPE_A1_FLEX) | Some(SHAPE_E2_MICRO));
    match preset.get("shape") {
        None | Some(Json::Null) => issues.push("shape_missing".into()),
        Some(Json::Str(v)) if v.is_empty() => issues.push("shape_missing".into()),
        Some(Json::Str(v)) => {
            if !shape_format_ok(v) {
                issues.push("shape_format_invalid".into());
            }
        }
        _ => issues.push("shape_invalid".into()),
    }
    // ocpus / memory_gb
    for (key, cap, cap_code, missing_code, ignored_code) in [
        (
            "ocpus",
            4.0,
            "a1_ocpus_over_free_cap",
            "ocpus_missing",
            "e2_ocpus_ignored",
        ),
        (
            "memory_gb",
            24.0,
            "a1_memory_over_free_cap",
            "memory_missing",
            "e2_memory_ignored",
        ),
    ] {
        match preset.get(key) {
            None | Some(Json::Null) => {
                if shape == Some(SHAPE_A1_FLEX) {
                    issues.push(missing_code.into());
                } else if shape != Some(SHAPE_E2_MICRO) {
                    warnings.push(missing_code.into());
                }
            }
            Some(Json::Num(v)) if v.is_finite() && *v > 0.0 => {
                if shape == Some(SHAPE_A1_FLEX) && *v > cap {
                    issues.push(cap_code.into());
                }
                if shape == Some(SHAPE_E2_MICRO) && *v != 1.0 {
                    warnings.push(ignored_code.into());
                }
            }
            _ => issues.push(format!("{key}_invalid")),
        }
    }
    // count
    let normalized_count = match preset.get("count") {
        None | Some(Json::Null) => {
            warnings.push("count_defaulted".into());
            Some(1)
        }
        Some(Json::Num(v)) if v.is_finite() && v.fract() == 0.0 => {
            let n = *v as i64;
            if (1..=10).contains(&n) {
                Some(n)
            } else {
                issues.push("count_out_of_range".into());
                None
            }
        }
        _ => {
            issues.push("count_invalid".into());
            None
        }
    };
    // boot disk
    match preset.get("boot_volume_size_gbs") {
        None | Some(Json::Null) => {}
        Some(Json::Num(v)) if v.is_finite() && v.fract() == 0.0 => {
            if !(50.0..=200.0).contains(v) {
                issues.push("disk_out_of_range".into());
            }
        }
        _ => issues.push("disk_invalid".into()),
    }
    // ssh port
    let (port, port_issue) = normalize_port(preset.get("ssh_port"));
    if let Some(code) = port_issue {
        issues.push(code.into());
    }
    // delays
    let mut delay_values: [Option<i64>; 2] = [None, None];
    for (idx, key) in ["min_delay", "max_delay"].iter().enumerate() {
        match preset.get(*key) {
            None | Some(Json::Null) => {}
            Some(Json::Num(v))
                if v.is_finite() && v.fract() == 0.0 && (1.0..=3600.0).contains(v) =>
            {
                delay_values[idx] = Some(*v as i64);
            }
            _ => issues.push(format!("{key}_invalid")),
        }
    }
    let min_present = matches!(preset.get("min_delay"), Some(v) if *v != Json::Null);
    let max_present = matches!(preset.get("max_delay"), Some(v) if *v != Json::Null);
    if min_present != max_present {
        warnings.push("delay_pair_incomplete".into());
    }
    if let (Some(min), Some(max)) = (delay_values[0], delay_values[1]) {
        if min > max {
            issues.push("delay_range_inverted".into());
        }
    }
    // string fields
    for key in [
        "display_name",
        "image_id",
        "subnet_id",
        "availability_domain",
        "ssh_keys_file",
        "ssh_public_key",
        "reserved_ip_id",
        "reserved_ip_address",
        "reserved_ip_name",
        "startup_script",
        "target_cpu",
        "cpu",
        "os",
        "note",
        "saved_at",
    ] {
        match preset.get(key) {
            None | Some(Json::Null) => {}
            Some(Json::Str(v)) => {
                if v.is_empty() {
                    warnings.push(format!("empty_field:{key}"));
                } else if v.contains("xxxxxxxx") || v == "/path/to/keys.pub" {
                    issues.push(format!("placeholder_field:{key}"));
                } else if key == "availability_domain" && !v.contains(':') {
                    issues.push("availability_domain_missing_prefix".into());
                }
            }
            _ => issues.push(format!("invalid_field:{key}")),
        }
    }
    // boolean fields
    for key in [
        "assign_public_ip",
        "reserved_ip_create",
        "assign_ipv6",
        "root_login",
        "dd",
        "install_security",
        "disable_password_login",
    ] {
        match preset.get(key) {
            None | Some(Json::Null) | Some(Json::Bool(_)) => {}
            _ => issues.push(format!("invalid_field:{key}")),
        }
    }
    // public IP mode
    let normalized_mode: Option<String> = match preset.get("public_ip_mode") {
        None | Some(Json::Null) => {
            warnings.push("public_ip_mode_defaulted".into());
            Some("ephemeral".to_string())
        }
        Some(Json::Str(v)) if PUBLIC_IP_MODES.contains(&v.as_str()) => Some(v.clone()),
        _ => {
            issues.push("public_ip_mode_invalid".into());
            None
        }
    };
    if let Some(mode) = normalized_mode.as_deref() {
        if mode == "reserved_existing" && !preset_nonempty(preset, "reserved_ip_id") {
            issues.push("reserved_ip_id_missing".into());
        }
        let create = preset_bool(preset, "reserved_ip_create");
        if (mode == "reserved_new" && create != Some(true))
            || (mode != "reserved_new" && create == Some(true))
        {
            warnings.push("reserved_ip_create_mismatch".into());
        }
        if let Some(assign) = preset_bool(preset, "assign_public_ip") {
            if assign != (mode == "ephemeral") {
                warnings.push("assign_public_ip_mismatch".into());
            }
        }
    }
    // login method / DD
    let root_login = preset_bool(preset, "root_login").unwrap_or(false);
    if preset_bool(preset, "dd") == Some(true) && !root_login {
        issues.push("dd_requires_root_login".into());
    }
    if !root_login
        && !preset_nonempty(preset, "ssh_public_key")
        && !preset_nonempty(preset, "ssh_keys_file")
    {
        issues.push("no_login_method".into());
    }
    // cpu / os hints
    if let Some(cpu) = preset_str(preset, "cpu").filter(|v| !v.is_empty()) {
        if !matches!(cpu, "arm" | "amd" | "intel") && !shape_format_ok(cpu) {
            warnings.push("cpu_unknown".into());
        }
    }
    if let Some(os) = preset_str(preset, "os").filter(|v| !v.is_empty()) {
        if !matches!(os, "ubuntu" | "centos") && !os.starts_with("ocid1.image.") {
            warnings.push("os_unknown".into());
        }
    }
    if let Some(saved) = preset_str(preset, "saved_at").filter(|v| !v.is_empty()) {
        if parse_iso_epoch(saved).is_none() {
            warnings.push("saved_at_unparseable".into());
        }
    }
    Ok(result(
        issues,
        warnings,
        vec![
            ("field_count", i(preset.len() as i64)),
            ("known_shape", b(known_shape)),
            ("normalized_count", opt_i(normalized_count)),
            (
                "normalized_public_ip_mode",
                opt_s(normalized_mode.as_deref()),
            ),
            ("normalized_ssh_port", opt_i(port)),
            ("has_image_id", b(preset_nonempty(preset, "image_id"))),
            ("has_subnet_id", b(preset_nonempty(preset, "subnet_id"))),
            (
                "has_availability_domain",
                b(preset_nonempty(preset, "availability_domain")),
            ),
            (
                "has_ssh_public_key",
                b(preset_nonempty(preset, "ssh_public_key")),
            ),
            (
                "has_startup_script",
                b(preset_nonempty(preset, "startup_script")),
            ),
        ],
    ))
}

// ---------- op: region_plan_validate ----------
// Source: tgbot/config.get_region_plan / save_region_plan (merge fills
// only missing keys, never overwrites manual values; plan keys are
// availability_domain/subnet_id/image_*/ol_*), boot_form AD prefix and
// region_of_availability_domain checks. Values are never echoed.

pub const REGION_PLAN_FIELDS: [&str; 6] = [
    "availability_domain",
    "subnet_id",
    "image_aarch64",
    "image_x86_64",
    "ol_aarch64",
    "ol_x86_64",
];

fn ad_region(ad: &str) -> Option<String> {
    // boot_form.region_of_availability_domain
    let middle = ad.rsplit(':').next().unwrap_or(ad);
    let idx = middle.rfind("-AD-")?;
    if idx == 0 {
        return None;
    }
    Some(middle[..idx].to_ascii_lowercase())
}

fn op_region_plan_validate(input: &Json) -> Result<Json, String> {
    check_keys(input, &["profile", "region", "plan", "existing"])?;
    let profile = req_str(input, "profile")?;
    let region = req_str(input, "region")?;
    let plan = req_obj(input, "plan")?;
    let existing_owned;
    let existing: &BTreeMap<String, Json> = match input.get("existing") {
        None | Some(Json::Null) => {
            existing_owned = BTreeMap::new();
            &existing_owned
        }
        Some(v) => v
            .as_obj()
            .ok_or("bad_input: field 'existing' must be an object or null")?,
    };
    let mut issues: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    if profile.is_empty() {
        issues.push("profile_empty".into());
    }
    if has_control(profile) {
        issues.push("profile_control_char".into());
    }
    if !region_format_ok(region) {
        issues.push("region_format_invalid".into());
    }
    for key in plan.keys() {
        if !REGION_PLAN_FIELDS.contains(&key.as_str()) {
            issues.push(format!("unknown_field:{key}"));
        }
    }
    for key in existing.keys() {
        if !REGION_PLAN_FIELDS.contains(&key.as_str()) {
            issues.push(format!("unknown_existing_field:{key}"));
        }
    }
    for key in REGION_PLAN_FIELDS {
        match plan.get(key) {
            None | Some(Json::Null) => {}
            Some(Json::Str(v)) => {
                if v.is_empty() {
                    warnings.push(format!("empty_field:{key}"));
                } else if v.contains("xxxxxxxx") {
                    issues.push(format!("placeholder_field:{key}"));
                } else if key == "availability_domain" {
                    if !v.contains(':') {
                        issues.push("availability_domain_missing_prefix".into());
                    } else if let Some(from_ad) = ad_region(v) {
                        if region_format_ok(region) && from_ad != region {
                            issues.push("availability_domain_region_mismatch".into());
                        }
                    }
                }
            }
            _ => issues.push(format!("invalid_field:{key}")),
        }
    }
    let nonempty = |map: &BTreeMap<String, Json>, key: &str| matches!(map.get(key), Some(Json::Str(v)) if !v.is_empty());
    let present_keys: Vec<String> = REGION_PLAN_FIELDS
        .iter()
        .filter(|k| nonempty(plan, k))
        .map(|k| k.to_string())
        .collect();
    // save_region_plan merge preview: existing manual values win.
    let mut merged_keys: Vec<String> = Vec::new();
    let mut added_keys: Vec<String> = Vec::new();
    let mut kept_keys: Vec<String> = Vec::new();
    let mut missing_keys: Vec<String> = Vec::new();
    for key in REGION_PLAN_FIELDS {
        if nonempty(existing, key) {
            kept_keys.push(key.to_string());
            merged_keys.push(key.to_string());
        } else if nonempty(plan, key) {
            added_keys.push(key.to_string());
            merged_keys.push(key.to_string());
        } else {
            missing_keys.push(key.to_string());
        }
    }
    if !merged_keys.iter().any(|k| k == "availability_domain") {
        warnings.push("missing_availability_domain".into());
    }
    if !merged_keys.iter().any(|k| k == "subnet_id") {
        warnings.push("missing_subnet_id".into());
    }
    let has_image = merged_keys
        .iter()
        .any(|k| k.starts_with("image_") || k.starts_with("ol_"));
    if !has_image {
        warnings.push("missing_image".into());
    }
    let complete = merged_keys.iter().any(|k| k == "availability_domain")
        && merged_keys.iter().any(|k| k == "subnet_id")
        && has_image;
    Ok(result(
        issues,
        warnings,
        vec![
            ("profile", s(profile)),
            ("region", s(region)),
            ("present_keys", arr_str(&present_keys)),
            ("merged_keys", arr_str(&merged_keys)),
            ("added_keys", arr_str(&added_keys)),
            ("kept_existing_keys", arr_str(&kept_keys)),
            ("missing_keys", arr_str(&missing_keys)),
            ("complete", b(complete)),
        ],
    ))
}

// ---------- op: config_value_validate ----------
// Source: mbot_config._clean_value (strip + drop CR/LF, flat values)
// and _require_single_line (CR/LF rejected as newline injection, OCI
// profile / INI values). The value itself is never echoed.

fn op_config_value_validate(input: &Json) -> Result<Json, String> {
    check_keys(input, &["value", "mode"])?;
    let value = req_str(input, "value")?;
    let mode = req_str(input, "mode")?;
    let mut issues: Vec<String> = Vec::new();
    let warnings: Vec<String> = Vec::new();
    let has_newline = value.contains('\n') || value.contains('\r');
    let trimmed = value.trim();
    let has_surrounding_space = trimmed != value;
    let cleaned: String = match mode {
        "clean" => trimmed.replace(['\r', '\n'], ""),
        "single_line" => {
            if has_newline {
                issues.push("newline_injection".into());
            }
            trimmed.to_string()
        }
        _ => {
            issues.push("unknown_mode".into());
            trimmed.to_string()
        }
    };
    Ok(result(
        issues,
        warnings,
        vec![
            ("mode", s(mode)),
            ("original_length", i(value.chars().count() as i64)),
            ("cleaned_length", i(cleaned.chars().count() as i64)),
            ("would_change", b(cleaned != value)),
            ("has_newline", b(has_newline)),
            ("has_surrounding_space", b(has_surrounding_space)),
            ("is_empty_after_clean", b(cleaned.is_empty())),
        ],
    ))
}

// ---------- dispatch ----------

pub fn run(input_text: &str) -> Result<String, String> {
    let root = json::parse(input_text).map_err(|e| format!("bad_input: {e}"))?;
    let (op, input) = envelope(&root)?;
    let result = match op {
        "atomic_write_plan" => op_atomic_write_plan(input)?,
        "secure_path_ok" => op_secure_path_ok(input)?,
        "file_mode_plan" => op_file_mode_plan(input)?,
        "stale_temp_plan" => op_stale_temp_plan(input)?,
        "credential_record_validate" => op_credential_record_validate(input)?,
        "pending_credential_validate" => op_pending_credential_validate(input)?,
        "task_record_validate" => op_task_record_validate(input)?,
        "auth_record_validate" => op_auth_record_validate(input)?,
        "preset_validate" => op_preset_validate(input)?,
        "region_plan_validate" => op_region_plan_validate(input)?,
        "config_value_validate" => op_config_value_validate(input)?,
        _ => return Err("bad_input: unknown op".into()),
    };
    Ok(ok_json(op, result))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run_op(op: &str, input: &str) -> Json {
        let text = format!(r#"{{"schema_version":1,"op":"{op}","input":{input}}}"#);
        let out = run(&text).expect("op should succeed");
        let parsed = json::parse(&out).expect("output is json");
        assert_eq!(parsed.get("ok"), Some(&Json::Bool(true)));
        parsed.get("result").expect("result").clone()
    }
    fn valid(result: &Json) -> bool {
        result.get("valid") == Some(&Json::Bool(true))
    }
    fn issues(result: &Json) -> Vec<String> {
        match result.get("issues") {
            Some(Json::Arr(items)) => items
                .iter()
                .filter_map(|v| v.as_str().map(str::to_string))
                .collect(),
            _ => Vec::new(),
        }
    }

    #[test]
    fn atomic_write_plan_defaults_0600_0700() {
        let r = run_op("atomic_write_plan", r#"{"path":"/data/tasks.json"}"#);
        assert!(valid(&r));
        assert_eq!(r.get("file_mode"), Some(&Json::Num(384.0)));
        assert_eq!(r.get("dir_mode"), Some(&Json::Num(448.0)));
        assert_eq!(r.get("temp_dir").and_then(Json::as_str), Some("/data"));
        let wide = run_op(
            "atomic_write_plan",
            r#"{"path":"/data/tasks.json","mode":420}"#,
        );
        assert!(!valid(&wide));
        assert_eq!(issues(&wide), vec!["mode_too_wide"]);
    }

    #[test]
    fn secure_path_rejects_prefix_trick_and_traversal() {
        let ok = run_op(
            "secure_path_ok",
            r#"{"path":"/data/web/tasks.json","allowed_dirs":["/data/web"]}"#,
        );
        assert!(valid(&ok));
        let trick = run_op(
            "secure_path_ok",
            r#"{"path":"/data/web-evil/tasks.json","allowed_dirs":["/data/web"]}"#,
        );
        assert!(!valid(&trick));
        let escape = run_op(
            "secure_path_ok",
            r#"{"path":"/data/web/../etc/passwd","allowed_dirs":["/data/web"]}"#,
        );
        assert!(!valid(&escape));
    }

    #[test]
    fn file_mode_dir_narrower_is_left_alone() {
        // ensure_dir_mode: 0500 has no bits outside 0700, so no chmod.
        let r = run_op(
            "file_mode_plan",
            r#"{"kind":"dir","exists":true,"current_mode":320}"#,
        );
        assert!(valid(&r));
        assert_eq!(r.get("action").and_then(Json::as_str), Some("none"));
        let wide = run_op(
            "file_mode_plan",
            r#"{"kind":"dir","exists":true,"current_mode":493}"#,
        );
        assert_eq!(wide.get("action").and_then(Json::as_str), Some("chmod"));
        let file = run_op(
            "file_mode_plan",
            r#"{"kind":"file","exists":true,"current_mode":256}"#,
        );
        assert_eq!(file.get("action").and_then(Json::as_str), Some("chmod"));
        assert_eq!(file.get("too_wide"), Some(&Json::Bool(false)));
    }

    #[test]
    fn stale_temp_strict_cutoff_and_prefixes() {
        let r = run_op(
            "stale_temp_plan",
            r#"{"now":100000,"max_age_seconds":86400,"entries":[
                {"name":".mbot-abc","mtime":13599,"is_file":true},
                {"name":".mbot-edge","mtime":13600,"is_file":true},
                {"name":"tasks.json","mtime":1,"is_file":true},
                {"name":"old.tmp","mtime":1,"is_file":false},
                {"name":".mbot-config-x","mtime":1,"is_file":true}]}"#,
        );
        assert!(valid(&r));
        // ".mbot-config-x" also matches the ".mbot-" stale prefix, so it
        // is swept too even though ".mbot-config-" itself is not listed.
        assert_eq!(r.get("removed_count"), Some(&Json::Num(2.0)));
    }

    #[test]
    fn credential_port_coercion_and_pending() {
        let r = run_op(
            "credential_record_validate",
            r#"{"has_password":true,"password_encrypted":true,"ip":"203.0.113.9","ssh_port":"16789","updated_at":"2026-01-01T00:00:00+00:00"}"#,
        );
        assert!(valid(&r));
        assert_eq!(r.get("normalized_ssh_port"), Some(&Json::Num(16789.0)));
        let bad = run_op(
            "credential_record_validate",
            r#"{"pending_grab":true,"ssh_port":70000}"#,
        );
        assert!(!valid(&bad));
        assert!(issues(&bad).contains(&"ssh_port_out_of_range".to_string()));
        assert!(issues(&bad).contains(&"pending_without_password".to_string()));
    }

    #[test]
    fn pending_expiry_strict_and_unparseable_not_expired() {
        let r = run_op(
            "pending_credential_validate",
            r#"{"ref":"abcd1234","updated_at":"2026-01-01T00:00:00Z","now_epoch":1767830400}"#,
        );
        // Exactly 7 days later: age == TTL, not yet expired (strict >).
        assert_eq!(r.get("expired"), Some(&Json::Bool(false)));
        let later = run_op(
            "pending_credential_validate",
            r#"{"ref":"abcd1234","updated_at":"not-a-date","now_epoch":1999999999}"#,
        );
        assert_eq!(later.get("expired"), Some(&Json::Bool(false)));
    }

    #[test]
    fn task_defaults_and_terminal_cancel_warning() {
        let r = run_op("task_record_validate", r#"{"id":"bot-g3","kind":"grab"}"#);
        assert!(valid(&r));
        assert_eq!(
            r.get("normalized_status").and_then(Json::as_str),
            Some("cancelled")
        );
        let legacy = run_op(
            "task_record_validate",
            r#"{"id":"g1","kind":"grab","status":"done","cancel_requested":true,"created_at":1700000000}"#,
        );
        assert!(valid(&legacy));
        assert_eq!(legacy.get("is_terminal"), Some(&Json::Bool(true)));
    }

    #[test]
    fn auth_tables_require_secret_presence_flags() {
        let r = run_op(
            "auth_record_validate",
            r#"{"table":"sessions","has_token":true,"username":"admin","expires":1999999999}"#,
        );
        assert!(valid(&r));
        let missing = run_op(
            "auth_record_validate",
            r#"{"table":"magic_tokens","expires":1999999999}"#,
        );
        assert!(!valid(&missing));
        assert_eq!(issues(&missing), vec!["missing_field:token"]);
    }

    #[test]
    fn preset_a1_cap_and_reserved_ip() {
        let r = run_op(
            "preset_validate",
            r#"{"preset":{"shape":"VM.Standard.A1.Flex","ocpus":2,"memory_gb":12,"count":1,"public_ip_mode":"ephemeral","root_login":true,"ssh_port":16789}}"#,
        );
        assert!(valid(&r), "{:?}", issues(&r));
        let over = run_op(
            "preset_validate",
            r#"{"preset":{"shape":"VM.Standard.A1.Flex","ocpus":8,"memory_gb":12,"count":1,"public_ip_mode":"reserved_existing","root_login":true}}"#,
        );
        assert!(issues(&over).contains(&"a1_ocpus_over_free_cap".to_string()));
        assert!(issues(&over).contains(&"reserved_ip_id_missing".to_string()));
    }

    #[test]
    fn region_plan_merge_keeps_manual_values() {
        let r = run_op(
            "region_plan_validate",
            r#"{"profile":"DEFAULT","region":"ap-singapore-1",
                "plan":{"availability_domain":"xxxx:AP-SINGAPORE-1-AD-1","subnet_id":"subnet-example","image_aarch64":"image-example"},
                "existing":{"subnet_id":"subnet-manual"}}"#,
        );
        assert!(valid(&r), "{:?}", issues(&r));
        assert_eq!(r.get("complete"), Some(&Json::Bool(true)));
        match r.get("kept_existing_keys") {
            Some(Json::Arr(items)) => assert_eq!(items.len(), 1),
            other => panic!("kept_existing_keys: {other:?}"),
        }
    }

    #[test]
    fn config_value_single_line_rejects_newline() {
        let r = run_op(
            "config_value_validate",
            r#"{"value":"a\nb","mode":"single_line"}"#,
        );
        assert!(!valid(&r));
        let cleaned = run_op(
            "config_value_validate",
            "{\"value\":\"  a\\nb  \",\"mode\":\"clean\"}",
        );
        assert!(valid(&cleaned));
        assert_eq!(cleaned.get("cleaned_length"), Some(&Json::Num(2.0)));
    }

    #[test]
    fn envelope_rejects_reserved_and_secret_inputs() {
        for text in [
            r#"{"schema_version":1,"op":"task_record_validate","input":{"id":"bot-g1","logs":[]}}"#,
            r#"{"schema_version":1,"op":"credential_record_validate","input":{"root_password":"x"}}"#,
            r#"{"schema_version":1,"op":"config_value_validate","input":{"value":"-----BEGIN PRIVATE KEY-----","mode":"clean"}}"#,
            r#"{"schema_version":1,"op":"config_value_validate","input":{"value":"Bearer abcdefghijklmnop1234","mode":"clean"}}"#,
            r#"{"schema_version":2,"op":"atomic_write_plan","input":{"path":"/x"}}"#,
            r#"{"schema_version":1,"op":"nope","input":{}}"#,
            r#"{"schema_version":1,"op":"atomic_write_plan","input":{"path":"/x","extra":1}}"#,
        ] {
            assert!(run(text).is_err(), "should reject: {text}");
        }
    }

    #[test]
    fn iso_epoch_offsets_and_leap_day() {
        assert_eq!(parse_iso_epoch("1970-01-01T00:00:00Z"), Some(0.0));
        assert_eq!(parse_iso_epoch("1970-01-01T08:00:00+08:00"), Some(0.0));
        assert!(parse_iso_epoch("2024-02-29").is_some());
        assert!(parse_iso_epoch("2023-02-29").is_none());
        assert!(parse_iso_epoch("2026-13-01").is_none());
    }
}
