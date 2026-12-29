//! Pure machine-operation decisions for M_Bot (Rust batch 5, rebased on
//! v3.61 Python semantics). No SSH, no DD, no TFTP, no network, no files:
//! the caller passes plain data in and acts on the decision itself.
//!
//! Python sources (public tree, default SSH port 16789):
//! - pin_check / drop_pin / require_pinned_env / ssh_ports_to_try /
//!   protected_dd_target / dd_password_ok / validate_public_key:
//!   `oci/dd_init.py` (+ `web/ssh.py`, `web/tasks.py` call sites).
//! - sftp_arch / sftp_rule_allows_port: `oci/sftp_rescue.py`.
//! - tftp_allowlist / tftp_expired: `oci/tftp_server.py`
//!   (+ `oci/firewall.py` normalize_source at the call site).
//! - console_rsa_key_ok: `oci/console.py`.
//! - cert_domain_ok / cert_status: `web/routes/cert.py`.
//!
//! Wire format (schema v1): stdin `{"schema_version":1,"op":..,"input":{..}}`
//! (1MiB cap in main), stdout
//! `{"ok":true,"schema_version":1,"op":..,"result":{"ok":true,..}}`.
//! Bad input is an error envelope + exit 2 (see main.rs) so Python falls
//! back. `result` is plain data only: no calls/logs/command fields, and
//! dd_password_ok never echoes the password.

pub mod json;

use json::Json;
use std::collections::BTreeMap;

/// Public default SSH port (`oci/dd_init.py` DD_SSH_PORT, the single
/// hard-coded copy on the Python side; callers may pass `default_port`).
pub const DEFAULT_SSH_PORT: i64 = 16789;

pub const OPS: [&str; 14] = [
    "pin_check",
    "drop_pin",
    "require_pinned_env",
    "ssh_ports_to_try",
    "protected_dd_target",
    "dd_password_ok",
    "validate_public_key",
    "sftp_arch",
    "sftp_rule_allows_port",
    "tftp_allowlist",
    "tftp_expired",
    "console_rsa_key_ok",
    "cert_domain_ok",
    "cert_status",
];

// ---------- envelope / input helpers (fail-closed) ----------

pub fn error_json(message: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0, false));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(m)
}

fn ok_json(op: &str, result: Json) -> String {
    let mut m = BTreeMap::new();
    m.insert("ok".into(), Json::Bool(true));
    m.insert("schema_version".into(), Json::Num(1.0, false));
    m.insert("op".into(), Json::Str(op.to_string()));
    m.insert("result".into(), result);
    json::to_string(&Json::Obj(m))
}

type Pairs = Vec<(&'static str, Json)>;

fn result_obj(decision: &str, reason: &str, mut extra: Pairs) -> Json {
    let mut pairs: Pairs = vec![
        ("ok", Json::Bool(true)),
        ("decision", Json::Str(decision.into())),
        ("reason_code", Json::Str(reason.into())),
    ];
    pairs.append(&mut extra);
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}

fn s(v: &str) -> Json {
    Json::Str(v.to_string())
}
fn opt_s(v: Option<String>) -> Json {
    v.map(Json::Str).unwrap_or(Json::Null)
}
fn n(v: i64) -> Json {
    Json::Num(v as f64, false)
}
fn b(v: bool) -> Json {
    Json::Bool(v)
}

fn envelope<'a>(root: &'a Json) -> Result<(&'a str, &'a Json), String> {
    let Json::Obj(map) = root else {
        return Err("bad_input: root must be object".into());
    };
    for k in map.keys() {
        if !matches!(k.as_str(), "schema_version" | "op" | "input") {
            return Err(format!("bad_input: unknown field '{k}'"));
        }
    }
    match root.get("schema_version") {
        Some(Json::Num(v, _)) if *v == 1.0 => {}
        _ => return Err("bad_input: schema_version must be 1".into()),
    }
    let op = root
        .get("op")
        .and_then(Json::as_str)
        .ok_or("bad_input: op must be a string")?;
    if !OPS.contains(&op) {
        return Err(format!("bad_input: unknown op '{op}'"));
    }
    let input = root.get("input").ok_or("bad_input: missing input")?;
    if !matches!(input, Json::Obj(_)) {
        return Err("bad_input: input must be object".into());
    }
    Ok((op, input))
}

fn check_keys(input: &Json, allowed: &[&str]) -> Result<(), String> {
    if let Json::Obj(map) = input {
        for k in map.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(format!("bad_input: unknown input field '{k}'"));
            }
        }
    }
    Ok(())
}

/// String-or-null, preserving the null vs "" distinction (pin semantics).
/// Absent is treated as null.
fn opt_str_nullable(o: &Json, k: &str) -> Result<Option<String>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(v) => Ok(Some(
            v.as_str()
                .ok_or_else(|| format!("bad_input: field '{k}' must be a string or null"))?
                .to_string(),
        )),
    }
}

fn opt_str(o: &Json, k: &str, default: &str) -> Result<String, String> {
    Ok(opt_str_nullable(o, k)?.unwrap_or_else(|| default.to_string()))
}

fn opt_bool(o: &Json, k: &str, default: bool) -> Result<bool, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => v
            .as_bool()
            .ok_or_else(|| format!("bad_input: field '{k}' must be a boolean")),
    }
}

fn as_int(v: &Json) -> Option<i64> {
    match v {
        Json::Num(x, false)
            if x.is_finite()
                && x.fract() == 0.0
                && *x >= i64::MIN as f64
                && *x <= i64::MAX as f64 =>
        {
            Some(*x as i64)
        }
        _ => None,
    }
}

fn opt_int(o: &Json, k: &str, default: i64) -> Result<i64, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => as_int(v).ok_or_else(|| format!("bad_input: field '{k}' must be an integer")),
    }
}

fn opt_port(o: &Json, k: &str, default: i64) -> Result<i64, String> {
    let v = opt_int(o, k, default)?;
    if !(1..=65535).contains(&v) {
        return Err(format!(
            "bad_input: field '{k}' must be an integer port 1..=65535"
        ));
    }
    Ok(v)
}

fn opt_str_list(o: &Json, k: &str) -> Result<Vec<String>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(Vec::new()),
        Some(Json::Arr(items)) => items
            .iter()
            .map(|v| {
                v.as_str()
                    .map(str::to_string)
                    .ok_or_else(|| format!("bad_input: field '{k}' must be a string array"))
            })
            .collect(),
        Some(_) => Err(format!("bad_input: field '{k}' must be a string array")),
    }
}

// ---------- SSH host-key pinning (oci/dd_init.py) ----------

/// `_normalize_fingerprint`: strip ':' and ' ', lowercase.
pub fn normalize_fingerprint(fp: &str) -> String {
    fp.chars()
        .filter(|c| *c != ':' && *c != ' ')
        .collect::<String>()
        .to_lowercase()
}

/// `_format_fingerprint`: normalized hex in colon-separated byte pairs.
pub fn format_fingerprint(fp: &str) -> String {
    let norm = normalize_fingerprint(fp);
    let chars: Vec<char> = norm.chars().collect();
    chars
        .chunks(2)
        .map(|c| c.iter().collect::<String>())
        .collect::<Vec<_>>()
        .join(":")
}

fn op_pin_check(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &[
            "host",
            "port",
            "presented_fingerprint",
            "expected_fingerprint",
            "pinned_fingerprint",
            "store_present",
            "require_pinned",
        ],
    )?;
    let host = opt_str(input, "host", "")?;
    let port = opt_port(input, "port", 22)?;
    let presented = normalize_fingerprint(&opt_str(input, "presented_fingerprint", "")?);
    let expected = opt_str_nullable(input, "expected_fingerprint")?;
    let pinned = opt_str_nullable(input, "pinned_fingerprint")?;
    let store_present = opt_bool(input, "store_present", true)?;
    let require = opt_bool(input, "require_pinned", false)?;
    let pinned_norm = pinned.as_deref().map(normalize_fingerprint);
    // Order mirrors run_dd_init's require-pinned gate (before connecting)
    // then _pin_host_key: empty presented, expected wins, no store,
    // first pin, pinned match, changed = reject (possible MITM).
    let (decision, reason, pin_action, next_pinned): (&str, &str, &str, Option<String>) =
        if require && expected.is_none() {
            (
                "reject",
                "require_pinned_missing",
                "keep",
                pinned_norm.clone(),
            )
        } else if presented.is_empty() {
            ("reject", "missing_fingerprint", "keep", pinned_norm.clone())
        } else if let Some(exp) = &expected {
            if presented == normalize_fingerprint(exp) {
                ("accept", "expected_match", "keep", pinned_norm.clone())
            } else {
                ("reject", "expected_mismatch", "keep", pinned_norm.clone())
            }
        } else if !store_present {
            ("accept", "no_store", "none", None)
        } else if pinned.is_none() {
            ("accept", "first_pin", "pin", Some(presented.clone()))
        } else if pinned_norm.as_deref() == Some(presented.as_str()) {
            ("accept", "pinned_match", "keep", Some(presented.clone()))
        } else {
            ("reject", "pinned_changed", "keep", pinned_norm.clone())
        };
    Ok(result_obj(
        decision,
        reason,
        vec![
            ("accepted", b(decision == "accept")),
            ("label", s(&format!("{host}:{port}"))),
            ("fingerprint", s(&presented)),
            ("fingerprint_display", s(&format_fingerprint(&presented))),
            ("pin_action", s(pin_action)),
            ("next_pinned", opt_s(next_pinned)),
        ],
    ))
}

fn op_drop_pin(input: &Json) -> Result<Json, String> {
    check_keys(input, &["host", "port", "entries"])?;
    let host = opt_str(input, "host", "")?;
    let port = opt_port(input, "port", 22)?;
    let entries = match input.get("entries") {
        None | Some(Json::Null) => Vec::new(),
        Some(v) => v
            .as_arr()
            .cloned()
            .ok_or("bad_input: field 'entries' must be an array")?,
    };
    // _drop_host_key drops only the exact (host, port) pin; other ports on
    // the same host (the post-DD system) stay pinned.
    let mut remaining = Vec::new();
    let mut dropped = false;
    for e in &entries {
        if !matches!(e, Json::Obj(_)) {
            return Err("bad_input: field 'entries' must contain objects".into());
        }
        check_keys(e, &["host", "port", "fingerprint"])?;
        let eh = opt_str(e, "host", "")?;
        let ep = opt_port(e, "port", 22)?;
        // Validate fingerprint type if present; value passes through.
        let _ = opt_str_nullable(e, "fingerprint")?;
        if eh == host && ep == port {
            dropped = true;
        } else {
            remaining.push(e.clone());
        }
    }
    let remaining_count = remaining.len() as i64;
    Ok(result_obj(
        if dropped { "drop" } else { "noop" },
        if dropped { "dropped" } else { "not_found" },
        vec![
            ("label", s(&format!("{host}:{port}"))),
            ("dropped", b(dropped)),
            ("remaining_entries", Json::Arr(remaining)),
            ("remaining_count", n(remaining_count)),
        ],
    ))
}

/// `_require_pinned_fingerprint`: env strip+lower in {1,true,yes,on}.
pub fn require_pinned_env(value: Option<&str>) -> bool {
    matches!(
        value.unwrap_or("").trim().to_lowercase().as_str(),
        "1" | "true" | "yes" | "on"
    )
}

fn op_require_pinned_env(input: &Json) -> Result<Json, String> {
    check_keys(input, &["env_value", "has_expected"])?;
    let v = opt_str_nullable(input, "env_value")?;
    let require = require_pinned_env(v.as_deref());
    // Gate used by run_dd_init / trigger_dd_via_ssh: require + no expected
    // fingerprint blocks before any SSH. has_expected defaults true so a
    // bare env probe never reports a block it cannot know about.
    let has_expected = opt_bool(input, "has_expected", true)?;
    Ok(result_obj(
        if require { "require" } else { "allow_tofu" },
        if require { "env_on" } else { "env_off" },
        vec![
            ("require_pinned", b(require)),
            ("blocked", b(require && !has_expected)),
        ],
    ))
}

// ---------- SSH port probe order (oci/dd_init.py ssh_ports_to_try) ----------

/// Python `int(str.strip())` for ASCII input: optional sign, digits with
/// single underscores between digits. Returns None when Python would raise.
fn py_int_str(text: &str) -> Option<i64> {
    let t = text.trim();
    if t.is_empty() {
        return None;
    }
    let (sign, digits) = match t.strip_prefix('-') {
        Some(rest) => (-1i64, rest),
        None => (1i64, t.strip_prefix('+').unwrap_or(t)),
    };
    if digits.is_empty()
        || digits.starts_with('_')
        || digits.ends_with('_')
        || digits.contains("__")
        || !digits.chars().all(|c| c.is_ascii_digit() || c == '_')
    {
        return None;
    }
    let cleaned: String = digits.chars().filter(|c| *c != '_').collect();
    cleaned.parse::<i64>().ok().map(|v| sign * v)
}

/// `validate_ssh_port` on a recorded value of unknown JSON type: bool is
/// rejected, numbers go through `int(str(port).strip())` (so 22.0 fails,
/// exactly like Python), strings likewise. None = invalid, caller skips.
fn recorded_port_value(v: &Json) -> Option<i64> {
    let value = match v {
        Json::Bool(_) | Json::Null | Json::Arr(_) | Json::Obj(_) => return None,
        Json::Num(_, is_float) => {
            if *is_float {
                return None; // str(22.0) == "22.0", int() raises in Python
            }
            as_int(v)?
        }
        Json::Str(text) => py_int_str(text)?,
    };
    if (1..=65535).contains(&value) {
        Some(value)
    } else {
        None
    }
}

fn op_ssh_ports_to_try(input: &Json) -> Result<Json, String> {
    check_keys(input, &["recorded_port", "default_port"])?;
    let default_port = opt_port(input, "default_port", DEFAULT_SSH_PORT)?;
    // ssh_ports_to_try: recorded -> DD_SSH_PORT -> 22, dedup keep order.
    // A missing/empty recorded port is skipped silently; a present but
    // invalid one is also skipped (broken record must not block connect).
    let (recorded, reason) = match input.get("recorded_port") {
        None | Some(Json::Null) => (None, "default_order"),
        Some(Json::Str(t)) if t.trim().is_empty() => (None, "default_order"),
        Some(v) => match recorded_port_value(v) {
            Some(p) => (Some(p), "recorded_first"),
            None => (None, "invalid_recorded_skipped"),
        },
    };
    let mut ports: Vec<i64> = Vec::new();
    if let Some(p) = recorded {
        ports.push(p);
    }
    for cand in [default_port, 22] {
        if !ports.contains(&cand) {
            ports.push(cand);
        }
    }
    Ok(result_obj(
        "order",
        reason,
        vec![
            ("ports", Json::Arr(ports.iter().map(|p| n(*p)).collect())),
            ("recorded_port", recorded.map(n).unwrap_or(Json::Null)),
            ("default_port", n(default_port)),
        ],
    ))
}

// ---------- protected DD target (oci/dd_init.py + web/tasks.py) ----------

/// `_parse_protected_dd_env`: returns (ips, configured). Empty = not
/// configured; a lone "none" (any case) = explicitly no protected hosts.
fn parse_protected_env(raw: Option<&str>) -> (Vec<String>, bool) {
    let parts: Vec<String> = raw
        .unwrap_or("")
        .split(',')
        .map(|p| p.trim().to_string())
        .filter(|p| !p.is_empty())
        .collect();
    if parts.is_empty() {
        return (Vec::new(), false);
    }
    if parts.len() == 1 && parts[0].to_lowercase() == "none" {
        return (Vec::new(), true);
    }
    (parts, true)
}

fn op_protected_dd_target(input: &Json) -> Result<Json, String> {
    check_keys(input, &["public_ip", "protected_env", "import_time_ips"])?;
    let public_ip = opt_str(input, "public_ip", "")?;
    let env = opt_str_nullable(input, "protected_env")?;
    let import_time = opt_str_list(input, "import_time_ips")?;
    let (env_ips, env_configured) = parse_protected_env(env.as_deref());
    // protected_dd_configured: import-time set non-empty also counts.
    // _protected_dd_ips: union, only ever grows (a later empty env never
    // silently un-protects). Real IPs arrive via config input only; none
    // are hard-coded here and the list is never echoed back, only counted.
    let configured = env_configured || !import_time.is_empty();
    let mut all: Vec<String> = import_time;
    for ip in env_ips {
        if !all.contains(&ip) {
            all.push(ip);
        }
    }
    let protected = all.iter().any(|ip| ip == public_ip.trim());
    // web/tasks.start_instance_dd order: unconfigured fails closed first,
    // then a protected target is refused. Both deny the one-click DD.
    let (decision, reason, allowed) = if !configured {
        ("deny", "not_configured_fail_closed", false)
    } else if protected {
        ("deny", "protected", false)
    } else if all.is_empty() {
        ("allow", "explicit_none", true)
    } else {
        ("allow", "not_protected", true)
    };
    Ok(result_obj(
        decision,
        reason,
        vec![
            ("protected", b(protected)),
            ("configured", b(configured)),
            ("allowed", b(allowed)),
            ("protected_count", n(all.len() as i64)),
        ],
    ))
}

// ---------- DD password + password-login rule (oci/dd_init.py) ----------

/// `_DD_PASSWORD_FORBIDDEN`: shell-meaningful characters. Note there is no
/// minimum-length/strength rule in Python beyond non-empty + this charset
/// (passwords are generated UUIDs); this op reports, never invents, rules.
const DD_PASSWORD_FORBIDDEN: &str = "'\"`:;| &$`\\<>(){}[]!#*?~\n\r\t ";

fn op_dd_password_ok(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &["password", "disable_password_login", "user_keys_present"],
    )?;
    // Password is judged only: never echoed, never put in an error message.
    let password = opt_str_nullable(input, "password")?;
    let pw = password.as_deref().unwrap_or("");
    let has_forbidden = pw.chars().any(|c| DD_PASSWORD_FORBIDDEN.contains(c));
    let has_control = pw.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f);
    // validate_dd_password order: empty, forbidden charset, control chars.
    let (valid, reason) = if pw.is_empty() {
        (false, "empty")
    } else if has_forbidden {
        (false, "forbidden_char")
    } else if has_control {
        (false, "control_char")
    } else {
        (true, "ok")
    };
    let classes = [
        pw.chars().any(|c| c.is_ascii_lowercase()),
        pw.chars().any(|c| c.is_ascii_uppercase()),
        pw.chars().any(|c| c.is_ascii_digit()),
        pw.chars().any(|c| !c.is_ascii_alphanumeric()),
    ]
    .iter()
    .filter(|x| **x)
    .count() as i64;
    let uuid_like = {
        let parts: Vec<&str> = pw.split('-').collect();
        parts.len() == 5
            && [8usize, 4, 4, 4, 12]
                .iter()
                .zip(&parts)
                .all(|(len, p)| p.len() == *len && p.chars().all(|c| c.is_ascii_hexdigit()))
    };
    // _maybe_disable_password_login (P0-16): choosing password login (the
    // disable option off, as one-click DD forces) keeps it; with the option
    // on it still stays unless the user's own key (never the guard key) is
    // confirmed in authorized_keys, else the user would be locked out.
    let disable_opt = opt_bool(input, "disable_password_login", true)?;
    let user_keys_present = opt_int(input, "user_keys_present", 0)?;
    let (disable_effective, login_reason) = if !disable_opt {
        (false, "disabled_by_option")
    } else if user_keys_present <= 0 {
        (false, "no_user_key_keep")
    } else {
        (true, "user_key_present_disable")
    };
    Ok(result_obj(
        if valid { "accept" } else { "reject" },
        reason,
        vec![
            ("valid", b(valid)),
            ("length", n(pw.chars().count() as i64)),
            ("classes", n(classes)),
            ("uuid_like", b(uuid_like)),
            ("has_forbidden", b(has_forbidden)),
            ("has_control", b(has_control)),
            ("disable_password_login_effective", b(disable_effective)),
            ("keep_password_login", b(!disable_effective)),
            ("password_login_reason", s(login_reason)),
        ],
    ))
}

// ---------- SSH public key (oci/dd_init.py validate_ssh_public_key) ----------
// v3.61 is a true wire-format parse, not just base64 shape: embedded
// algorithm must match the declared type, ed25519 is 32 non-zero bytes,
// RSA mpints are canonical with exponent/modulus rules, ECDSA points are
// uncompressed and on-curve, sk-* application fields are bounded. A fake
// "ssh-ed25519 AAAA..." key must not count as a user key (lockout guard).

const KEY_TYPES: [&str; 7] = [
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "ssh-ed25519",
    "ssh-rsa",
];

fn b64_val(c: u8) -> Option<u8> {
    match c {
        b'A'..=b'Z' => Some(c - b'A'),
        b'a'..=b'z' => Some(c - b'a' + 26),
        b'0'..=b'9' => Some(c - b'0' + 52),
        b'+' => Some(62),
        b'/' => Some(63),
        _ => None,
    }
}

fn b64_decode(blob: &str) -> Option<Vec<u8>> {
    let core = blob.trim_end_matches('=');
    if core.len() % 4 == 1 {
        return None; // Python b64decode(validate=True): invalid padding
    }
    let mut out = Vec::new();
    let bytes = core.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let take = (bytes.len() - i).min(4);
        let mut vals = [0u8; 4];
        for (j, slot) in vals.iter_mut().enumerate().take(take) {
            *slot = b64_val(bytes[i + j])?;
        }
        out.push((vals[0] << 2) | (vals[1] >> 4));
        if take > 2 {
            out.push((vals[1] << 4) | (vals[2] >> 2));
        }
        if take > 3 {
            out.push((vals[2] << 6) | vals[3]);
        }
        i += take;
    }
    Some(out)
}

fn b64_encode(data: &[u8]) -> String {
    const T: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let v = [
            chunk[0],
            *chunk.get(1).unwrap_or(&0),
            *chunk.get(2).unwrap_or(&0),
        ];
        out.push(T[(v[0] >> 2) as usize] as char);
        out.push(T[(((v[0] & 3) << 4) | (v[1] >> 4)) as usize] as char);
        out.push(if chunk.len() > 1 {
            T[(((v[1] & 15) << 2) | (v[2] >> 6)) as usize] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            T[(v[2] & 63) as usize] as char
        } else {
            '='
        });
    }
    out
}

/// Minimal big-unsigned for ECDSA curve checks (<=521 bits): little-endian
/// u32 limbs, modular multiply by double-and-add. Std-only, no deps.
#[derive(Clone, PartialEq, Eq)]
struct Big(Vec<u32>);

impl Big {
    fn norm(mut self) -> Self {
        while self.0.last() == Some(&0) {
            self.0.pop();
        }
        self
    }
    fn from_bytes_be(bytes: &[u8]) -> Self {
        let mut limbs = Vec::new();
        let mut i = bytes.len();
        while i > 0 {
            let start = i.saturating_sub(4);
            let mut v: u32 = 0;
            for &byte in &bytes[start..i] {
                v = (v << 8) | byte as u32;
            }
            limbs.push(v);
            i = start;
        }
        Big(limbs).norm()
    }
    fn from_hex(hex: &str) -> Self {
        let bytes: Vec<u8> = (0..hex.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap_or(0))
            .collect();
        Big::from_bytes_be(&bytes)
    }
    fn cmp(&self, other: &Big) -> std::cmp::Ordering {
        use std::cmp::Ordering::*;
        if self.0.len() != other.0.len() {
            return self.0.len().cmp(&other.0.len());
        }
        for i in (0..self.0.len()).rev() {
            if self.0[i] != other.0[i] {
                return self.0[i].cmp(&other.0[i]);
            }
        }
        Equal
    }
    fn add(&self, other: &Big) -> Big {
        let mut out = Vec::new();
        let mut carry: u64 = 0;
        for i in 0..self.0.len().max(other.0.len()) {
            let sum =
                *self.0.get(i).unwrap_or(&0) as u64 + *other.0.get(i).unwrap_or(&0) as u64 + carry;
            out.push(sum as u32);
            carry = sum >> 32;
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        Big(out).norm()
    }
    /// self - other, requires self >= other.
    fn sub(&self, other: &Big) -> Big {
        let mut out = Vec::new();
        let mut borrow: i64 = 0;
        for i in 0..self.0.len() {
            let mut v = self.0[i] as i64 - *other.0.get(i).unwrap_or(&0) as i64 - borrow;
            if v < 0 {
                v += 1 << 32;
                borrow = 1;
            } else {
                borrow = 0;
            }
            out.push(v as u32);
        }
        Big(out).norm()
    }
    fn shr1(&mut self) {
        let mut carry = 0u32;
        for i in (0..self.0.len()).rev() {
            let next = self.0[i] & 1;
            self.0[i] = (self.0[i] >> 1) | (carry << 31);
            carry = next;
        }
        while self.0.last() == Some(&0) {
            self.0.pop();
        }
    }
    fn is_zero(&self) -> bool {
        self.0.is_empty()
    }
    fn addmod(&self, other: &Big, p: &Big) -> Big {
        let sum = self.add(other);
        if sum.cmp(p) != std::cmp::Ordering::Less {
            sum.sub(p)
        } else {
            sum
        }
    }
    fn mulmod(&self, other: &Big, p: &Big) -> Big {
        let mut result = Big(Vec::new());
        let mut cur = self.clone();
        let mut b = other.clone();
        while !b.is_zero() {
            if b.0.first().is_some_and(|v| v & 1 == 1) {
                result = result.addmod(&cur, p);
            }
            cur = cur.addmod(&cur.clone(), p);
            b.shr1();
        }
        result
    }
}

/// (p, a, b, coordinate bytes) per curve, FIPS 186-4, as in dd_init.py.
fn ecdsa_curve(name: &str) -> Option<(Big, Big, Big, usize)> {
    let (p, a, b, len) = match name {
        "nistp256" => (
            "ffffffff00000001000000000000000000000000ffffffffffffffffffffffff",
            "ffffffff00000001000000000000000000000000fffffffffffffffffffffffc",
            "5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b",
            32,
        ),
        "nistp384" => (
            "fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff",
            "fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000fffffffc",
            "b3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef",
            48,
        ),
        "nistp521" => (
            "01ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
            "01fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffc",
            "0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00",
            66,
        ),
        _ => return None,
    };
    Some((Big::from_hex(p), Big::from_hex(a), Big::from_hex(b), len))
}

fn check_ecdsa_point(curve: &str, point: &[u8]) -> bool {
    let Some((p, a, bcoef, coord)) = ecdsa_curve(curve) else {
        return false;
    };
    if point.len() != 1 + 2 * coord || point[0] != 0x04 {
        return false;
    }
    let x = Big::from_bytes_be(&point[1..1 + coord]);
    let y = Big::from_bytes_be(&point[1 + coord..]);
    if x.cmp(&p) != std::cmp::Ordering::Less || y.cmp(&p) != std::cmp::Ordering::Less {
        return false;
    }
    let lhs = y.mulmod(&y, &p);
    let rhs = x
        .mulmod(&x, &p)
        .mulmod(&x, &p)
        .addmod(&a.mulmod(&x, &p), &p)
        .addmod(&bcoef, &p);
    lhs == rhs
}

/// RSA mpint: canonical (no negative, no redundant leading zero).
/// Returns bit length of the value.
fn rsa_mpint_bitlen(value: &[u8]) -> Option<usize> {
    if value.is_empty() || value[0] & 0x80 != 0 {
        return None;
    }
    if value.len() > 1 && value[0] == 0 && value[1] & 0x80 == 0 {
        return None;
    }
    let bytes: &[u8] = if value[0] == 0 { &value[1..] } else { value };
    if bytes.is_empty() {
        return Some(0);
    }
    let first_bits = 8 - bytes[0].leading_zeros() as usize;
    Some((bytes.len() - 1) * 8 + first_bits)
}

fn app_field_ok(v: &[u8]) -> bool {
    !v.is_empty() && v.len() <= 255 && v.iter().all(|&x| x >= 0x20 && x != 0x7f)
}

/// Returns (valid, reason_code, key_type, decoded_len).
pub fn validate_public_key(raw: &str) -> (bool, &'static str, Option<String>, Option<i64>) {
    let key = raw.trim();
    if key.is_empty() {
        return (false, "empty", None, None);
    }
    let Some(kt) = KEY_TYPES.iter().find(|t| {
        key.strip_prefix(**t)
            .is_some_and(|rest| rest.starts_with(' ') || rest.starts_with('\t'))
    }) else {
        return (false, "bad_format", None, None);
    };
    let kt = *kt;
    let rest = key[kt.len()..].trim_start_matches([' ', '\t']);
    let (blob, comment) = match rest.find([' ', '\t']) {
        Some(i) => (&rest[..i], Some(rest[i..].trim_start_matches([' ', '\t']))),
        None => (rest, None),
    };
    // _SSH_KEY_RE: [A-Za-z0-9+/]{16,}={0,2} then optional comment with no
    // control characters. Anything else (newline, shell metachars in the
    // blob token, stray '=') is bad_format.
    let core = blob.trim_end_matches('=');
    let blob_ok = core.len() >= 16
        && blob.len() - core.len() <= 2
        && core.bytes().all(|c| b64_val(c).is_some());
    let comment_ok = comment.is_none_or(|c| {
        !c.is_empty() && c.chars().all(|ch| (ch as u32) >= 0x20 && ch as u32 != 0x7f)
    });
    if !blob_ok || !comment_ok {
        return (false, "bad_format", Some(kt.into()), None);
    }
    let Some(decoded) = b64_decode(blob) else {
        return (false, "bad_base64", Some(kt.into()), None);
    };
    // Canonical encoding: re-encode must match (padding may be omitted);
    // rejects non-zero pad bits / one key written many ways.
    if b64_encode(&decoded).trim_end_matches('=') != core {
        return (
            false,
            "non_canonical_base64",
            Some(kt.into()),
            Some(decoded.len() as i64),
        );
    }
    let dlen = Some(decoded.len() as i64);
    if decoded.len() > 16384 {
        return (false, "blob_too_long", Some(kt.into()), dlen);
    }
    // SSH wire format: uint32 length + bytes, no truncation/trailing junk.
    let mut fields: Vec<&[u8]> = Vec::new();
    let mut offset = 0usize;
    while offset < decoded.len() {
        if offset + 4 > decoded.len() {
            return (false, "wire_format", Some(kt.into()), dlen);
        }
        let size = u32::from_be_bytes([
            decoded[offset],
            decoded[offset + 1],
            decoded[offset + 2],
            decoded[offset + 3],
        ]) as usize;
        offset += 4;
        if size > decoded.len() - offset {
            return (false, "wire_format", Some(kt.into()), dlen);
        }
        fields.push(&decoded[offset..offset + size]);
        offset += size;
    }
    if fields.is_empty() || fields[0] != kt.as_bytes() {
        return (false, "type_mismatch", Some(kt.into()), dlen);
    }
    let rest = &fields[1..];
    let (valid, reason) = if kt == "ssh-ed25519" {
        let ok = rest.len() == 1 && rest[0].len() == 32 && rest[0].iter().any(|&x| x != 0);
        (ok, if ok { "ok" } else { "ed25519_invalid" })
    } else if kt == "ssh-rsa" {
        let ok = rest.len() == 2 && {
            match (rsa_mpint_bitlen(rest[0]), rsa_mpint_bitlen(rest[1])) {
                (Some(e_bits), Some(m_bits)) => {
                    let e_val: u64 = rest[0].iter().fold(0u64, |acc, &x| (acc << 8) | x as u64);
                    e_bits <= 33
                        && e_val >= 3
                        && e_val % 2 == 1
                        && rest[1].last().is_some_and(|x| x % 2 == 1)
                        && (1024..=16384).contains(&m_bits)
                }
                _ => false,
            }
        };
        (ok, if ok { "ok" } else { "rsa_invalid" })
    } else if let Some(curve) = kt.strip_prefix("ecdsa-sha2-") {
        let ok =
            rest.len() == 2 && rest[0] == curve.as_bytes() && check_ecdsa_point(curve, rest[1]);
        (ok, if ok { "ok" } else { "ecdsa_invalid" })
    } else if kt == "sk-ssh-ed25519@openssh.com" {
        let ok = rest.len() == 2
            && rest[0].len() == 32
            && rest[0].iter().any(|&x| x != 0)
            && app_field_ok(rest[1]);
        (ok, if ok { "ok" } else { "sk_ed25519_invalid" })
    } else {
        // sk-ecdsa-sha2-nistp256@openssh.com
        let ok = rest.len() == 3
            && rest[0] == b"nistp256"
            && app_field_ok(rest[2])
            && check_ecdsa_point("nistp256", rest[1]);
        (ok, if ok { "ok" } else { "sk_ecdsa_invalid" })
    };
    (valid, reason, Some(kt.into()), dlen)
}

fn op_validate_public_key(input: &Json) -> Result<Json, String> {
    check_keys(input, &["public_key"])?;
    let raw = opt_str(input, "public_key", "")?;
    let (valid, reason, kt, dlen) = validate_public_key(&raw);
    let trimmed = raw.trim();
    let comment_present = valid && trimmed.split([' ', '\t']).filter(|t| !t.is_empty()).count() > 2;
    Ok(result_obj(
        if valid { "accept" } else { "reject" },
        reason,
        vec![
            ("valid", b(valid)),
            ("key_type", opt_s(kt)),
            ("normalized_key", opt_s(valid.then(|| trimmed.to_string()))),
            ("comment_present", b(comment_present)),
            ("decoded_len", dlen.map(n).unwrap_or(Json::Null)),
        ],
    ))
}

// ---------- SFTP rescue arch + firewall rule (oci/sftp_rescue.py) ----------

/// BOOT_FILES: (arch, name, size, sha256) as published in sftp_rescue.py.
const BOOT_FILES: [(&str, &str, i64, &str); 2] = [
    (
        "amd64",
        "netboot.xyz.efi",
        1197056,
        "41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc05695450b8ac1d",
    ),
    (
        "arm64",
        "netboot.xyz-arm64.efi",
        1198080,
        "d1a3e05303a05bca1cee67f8ca1feb4fd2141245580785b9eba43b034a37e8ed",
    ),
];

fn is_word(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}

/// Python `re.search(r"\b(E2|E3|E4|E5|OPTIMIZED\d*)\b", upper)`.
fn shape_x86_match(upper: &str) -> bool {
    let chars: Vec<char> = upper.chars().collect();
    for i in 0..chars.len() {
        if i > 0 && is_word(chars[i - 1]) {
            continue; // no word boundary before a word char
        }
        for pat in ["E2", "E3", "E4", "E5"] {
            let p: Vec<char> = pat.chars().collect();
            if chars[i..].starts_with(&p) {
                let after = chars.get(i + p.len());
                if after.is_none_or(|c| !is_word(*c)) {
                    return true;
                }
            }
        }
        let pat: Vec<char> = "OPTIMIZED".chars().collect();
        if chars[i..].starts_with(&pat) {
            let mut j = i + pat.len();
            // \d* is greedy but backtracks; any end position with a word
            // boundary after it matches (digit->digit is not a boundary,
            // so only the full digit run or zero digits can match).
            while j < chars.len() && chars[j].is_ascii_digit() {
                j += 1;
            }
            if chars.get(j).is_none_or(|c| !is_word(*c)) {
                return true;
            }
            if chars.get(i + pat.len()).is_none_or(|c| !is_word(*c)) {
                return true;
            }
        }
    }
    false
}

fn op_sftp_arch(input: &Json) -> Result<Json, String> {
    check_keys(input, &["arch_or_shape"])?;
    let raw = opt_str_nullable(input, "arch_or_shape")?;
    // arch_file: exact arch names first, then A1 (ARM) substring, then the
    // x86 shape regex; unknown/empty -> None (caller prepares both files).
    let (arch, reason): (Option<&str>, &str) = match raw.as_deref() {
        None | Some("") => (None, "empty"),
        Some(text) => {
            let key = text.trim().to_lowercase();
            if matches!(key.as_str(), "arm64" | "aarch64" | "arm") {
                (Some("arm64"), "exact_arch")
            } else if matches!(
                key.as_str(),
                "amd64" | "x86_64" | "x86-64" | "x64" | "x86" | "amd"
            ) {
                (Some("amd64"), "exact_arch")
            } else {
                let upper = text.trim().to_uppercase();
                if upper.contains("A1") {
                    (Some("arm64"), "shape_a1")
                } else if shape_x86_match(&upper) {
                    (Some("amd64"), "shape_x86")
                } else {
                    (None, "unknown")
                }
            }
        }
    };
    let spec = arch.and_then(|a| BOOT_FILES.iter().find(|f| f.0 == a));
    Ok(result_obj(
        if spec.is_some() { "select" } else { "none" },
        reason,
        vec![
            ("arch", opt_s(arch.map(str::to_string))),
            ("file_name", opt_s(spec.map(|f| f.1.to_string()))),
            ("size", spec.map(|f| n(f.2)).unwrap_or(Json::Null)),
            ("sha256", opt_s(spec.map(|f| f.3.to_string()))),
        ],
    ))
}

/// Python `int(value)` for a JSON scalar: bool->1/0, float truncates,
/// string via int(str.strip()), null/missing handled by the caller.
fn py_int_value(v: &Json) -> Option<i64> {
    match v {
        Json::Bool(x) => Some(if *x { 1 } else { 0 }),
        Json::Num(x, _) if x.is_finite() => Some(*x as i64),
        Json::Str(t) => py_int_str(t),
        _ => None,
    }
}

/// Python `str(value)` for a JSON scalar (protocol comparison).
fn py_str_value(v: Option<&Json>) -> String {
    match v {
        None | Some(Json::Null) => "None".into(),
        Some(Json::Bool(x)) => if *x { "True" } else { "False" }.into(),
        Some(Json::Num(x, is_float)) => {
            // Mirror Python str(): int 6 -> "6" (matches), float 6.0 ->
            // "6.0" (does not). The parser keeps the float-syntax flag.
            if *is_float {
                format!("{x:.1}")
            } else if x.fract() == 0.0 && x.abs() < 9.007_199_254_740_992e15 {
                format!("{}", *x as i64)
            } else {
                format!("{x}")
            }
        }
        Some(Json::Str(t)) => t.clone(),
        Some(_) => String::new(),
    }
}

fn op_sftp_rule_allows_port(input: &Json) -> Result<Json, String> {
    check_keys(input, &["rule", "port"])?;
    let port = match input.get("port") {
        Some(v) => as_int(v).ok_or("bad_input: field 'port' must be an integer")?,
        None => return Err("bad_input: missing field 'port'".into()),
    };
    let rule = match input.get("rule") {
        Some(v @ Json::Obj(_)) => v,
        _ => return Err("bad_input: field 'rule' must be an object".into()),
    };
    check_keys(
        rule,
        &[
            "protocol",
            "source",
            "source-type",
            "tcp-options",
            "udp-options",
            "description",
            "is-stateless",
        ],
    )?;
    // sftp_rescue._rule_allows_port: protocol "6"/"all" (str() of the raw
    // value), source any, port covered.
    // Unlike ssh_firewall.py, "all" still goes through the port-range
    // check here. A rule with no port range covers every port.
    let protocol = match rule.get("protocol") {
        Some(Json::Str(t)) => t.clone(),
        other => py_str_value(other),
    };
    let source_ok = matches!(
        rule.get("source"),
        Some(Json::Str(t)) if t == "0.0.0.0/0" || t == "0.0.0.0"
    );
    let covers = {
        let tcp_opts = rule.get("tcp-options");
        let range = match tcp_opts {
            None | Some(Json::Null) => None,
            Some(o @ Json::Obj(_)) => {
                check_keys(o, &["destination-port-range", "source-port-range"])?;
                match o.get("destination-port-range") {
                    None | Some(Json::Null) => None,
                    Some(r @ Json::Obj(_)) => {
                        if matches!(r, Json::Obj(m) if m.is_empty()) {
                            None // falsy dict in Python: no restriction
                        } else {
                            check_keys(r, &["min", "max"])?;
                            Some(r)
                        }
                    }
                    Some(_) => {
                        return Err(
                            "bad_input: field 'destination-port-range' must be an object".into(),
                        )
                    }
                }
            }
            Some(_) => return Err("bad_input: field 'tcp-options' must be an object".into()),
        };
        match range {
            None => true,
            Some(r) => {
                // int(range.get("min", 0)) <= port <= int(range.get("max", 65535));
                // a present-but-null bound raises in Python -> False.
                let lo = match r.get("min") {
                    None => Some(0),
                    Some(v) => py_int_value(v),
                };
                let hi = match r.get("max") {
                    None => Some(65535),
                    Some(v) => py_int_value(v),
                };
                match (lo, hi) {
                    (Some(lo), Some(hi)) => lo <= port && port <= hi,
                    _ => false,
                }
            }
        }
    };
    let (allows, reason) = if protocol != "6" && protocol != "all" {
        (false, "protocol")
    } else if !source_ok {
        (false, "source")
    } else if !covers {
        (false, "port_range")
    } else {
        (true, "ok")
    };
    Ok(result_obj(
        if allows { "allow" } else { "deny" },
        reason,
        vec![
            ("allows", b(allows)),
            ("port", n(port)),
            ("protocol", s(&protocol)),
            ("port_range_covers", b(covers)),
        ],
    ))
}

// ---------- IP / CIDR (Python ipaddress semantics, oci/tftp_server.py) ----------

#[derive(Clone, Copy, PartialEq, Eq)]
enum IpVer {
    V4,
    V6,
}

fn parse_ipv4(text: &str) -> Option<u32> {
    let parts: Vec<&str> = text.split('.').collect();
    if parts.len() != 4 {
        return None;
    }
    let mut addr: u32 = 0;
    for part in parts {
        if part.is_empty()
            || part.len() > 3
            || !part.bytes().all(|c| c.is_ascii_digit())
            || (part.len() > 1 && part.starts_with('0'))
        {
            return None; // Python rejects leading zeros / shorthand forms
        }
        let v: u32 = part.parse().ok()?;
        if v > 255 {
            return None;
        }
        addr = (addr << 8) | v;
    }
    Some(addr)
}

fn parse_ipv6(text: &str) -> Option<u128> {
    // Optional zone id ("fe80::1%eth0"); Python keeps it on the address and
    // containment ignores it, so it is validated then dropped here.
    let addr_text = match text.split_once('%') {
        Some((head, zone)) => {
            if zone.is_empty()
                || zone
                    .chars()
                    .any(|c| c.is_whitespace() || c == '%' || c == '/')
            {
                return None;
            }
            head
        }
        None => text,
    };
    if addr_text.is_empty() {
        return None;
    }
    let parse_groups = |part: &str| -> Option<Vec<u16>> {
        if part.is_empty() {
            return Some(Vec::new());
        }
        let mut groups = Vec::new();
        let pieces: Vec<&str> = part.split(':').collect();
        for (i, piece) in pieces.iter().enumerate() {
            if piece.contains('.') {
                // Embedded IPv4 only as the final piece, counts as 2 groups.
                if i != pieces.len() - 1 {
                    return None;
                }
                let v4 = parse_ipv4(piece)?;
                groups.push((v4 >> 16) as u16);
                groups.push((v4 & 0xffff) as u16);
            } else {
                if piece.is_empty()
                    || piece.len() > 4
                    || !piece.bytes().all(|c| c.is_ascii_hexdigit())
                {
                    return None;
                }
                groups.push(u16::from_str_radix(piece, 16).ok()?);
            }
        }
        Some(groups)
    };
    let groups: Vec<u16> = if let Some((head, tail)) = addr_text.split_once("::") {
        if tail.contains("::") {
            return None;
        }
        let head_g = parse_groups(head)?;
        let tail_g = parse_groups(tail)?;
        if head_g.len() + tail_g.len() > 7 {
            return None; // "::" must compress at least one group
        }
        let zeros = 8 - head_g.len() - tail_g.len();
        let mut g = head_g;
        g.extend(std::iter::repeat_n(0, zeros));
        g.extend(tail_g);
        g
    } else {
        let g = parse_groups(addr_text)?;
        if g.len() != 8 {
            return None;
        }
        g
    };
    let mut addr: u128 = 0;
    for g in groups {
        addr = (addr << 16) | g as u128;
    }
    Some(addr)
}

fn parse_ip(text: &str) -> Option<(IpVer, u128)> {
    if text.contains(':') {
        parse_ipv6(text).map(|a| (IpVer::V6, a))
    } else {
        parse_ipv4(text).map(|a| (IpVer::V4, a as u128))
    }
}

/// Python `ip_network(entry, strict=False)`: bare IP is a host route, host
/// bits are masked off, v4 prefix may be a dotted netmask. Returns
/// (version, network address, prefix length).
fn parse_network(entry: &str) -> Option<(IpVer, u128, u32)> {
    let (addr_text, prefix_text) = match entry.split_once('/') {
        Some((a, p)) => {
            if p.contains('/') {
                return None;
            }
            (a, Some(p))
        }
        None => (entry, None),
    };
    let (ver, addr) = parse_ip(addr_text)?;
    let bits: u32 = match ver {
        IpVer::V4 => 32,
        IpVer::V6 => 128,
    };
    let prefix: u32 = match prefix_text {
        None => bits,
        Some(p) if ver == IpVer::V4 && p.contains('.') => {
            let mask = parse_ipv4(p)?;
            // Netmask must be contiguous ones then zeros.
            let ones = mask.count_ones();
            if mask != u32::MAX.checked_shl(32 - ones).unwrap_or(0) && ones != 0 {
                return None;
            }
            ones
        }
        Some(p) => {
            if p.is_empty() || !p.bytes().all(|c| c.is_ascii_digit()) {
                return None;
            }
            let v: u32 = p.parse().ok()?;
            if v > bits {
                return None;
            }
            v
        }
    };
    let mask: u128 = if prefix == 0 {
        0
    } else {
        u128::MAX << (bits - prefix)
    };
    // For v4 the address lives in the low 32 bits; the shift above already
    // yields the right low-bits mask because bits=32 there.
    Some((ver, addr & mask, prefix))
}

fn op_tftp_allowlist(input: &Json) -> Result<Json, String> {
    check_keys(input, &["client_ip", "allowlist"])?;
    let client_ip = opt_str(input, "client_ip", "")?;
    let allowlist = opt_str_list(input, "allowlist")?;
    // _is_in_allowlist: empty allowlist allows nobody (default deny);
    // invalid entries are skipped, an invalid client IP never matches.
    // (TFTPManager/TFTPServer normalize entries via firewall.normalize_source
    // first, which raises on invalid input -- that stays the caller's job.)
    let client = parse_ip(&client_ip);
    let mut matched_index: Option<i64> = None;
    let mut valid_entries: i64 = 0;
    let mut invalid_entries: i64 = 0;
    for (i, entry) in allowlist.iter().enumerate() {
        match parse_network(entry) {
            Some((ver, net, prefix)) => {
                valid_entries += 1;
                if matched_index.is_none() {
                    if let Some((cver, caddr)) = client {
                        if cver == ver {
                            let bits = match ver {
                                IpVer::V4 => 32,
                                IpVer::V6 => 128,
                            };
                            let mask: u128 = if prefix == 0 {
                                0
                            } else {
                                u128::MAX << (bits - prefix)
                            };
                            if caddr & mask == net {
                                matched_index = Some(i as i64);
                            }
                        }
                    }
                }
            }
            None => invalid_entries += 1,
        }
    }
    let allowed = matched_index.is_some();
    let reason = if allowed {
        "matched"
    } else if client.is_none() {
        "invalid_client_ip"
    } else if allowlist.is_empty() {
        "empty_allowlist"
    } else {
        "no_match"
    };
    Ok(result_obj(
        if allowed { "allow" } else { "deny" },
        reason,
        vec![
            ("allowed", b(allowed)),
            ("matched_index", matched_index.map(n).unwrap_or(Json::Null)),
            ("valid_entries", n(valid_entries)),
            ("invalid_entries", n(invalid_entries)),
        ],
    ))
}

// ---------- ISO-8601 subset (Python datetime.fromisoformat output) ----------

fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    // Howard Hinnant's algorithm; days since 1970-01-01.
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = ((m + 9) % 12) as i64;
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

fn is_leap(y: i64) -> bool {
    y % 4 == 0 && (y % 100 != 0 || y % 400 == 0)
}

/// Parse the ISO forms production writes (`datetime.isoformat()` /
/// `_iso()`): YYYY-MM-DD with optional [T| ]HH:MM[:SS[.fraction]] and
/// optional Z / ±HH:MM[:SS] offset; naive means UTC (tftp _parse_iso).
/// Returns microseconds since the Unix epoch.
fn parse_iso_micros(text: &str) -> Option<i128> {
    let t = text.trim();
    let bytes = t.as_bytes();
    if bytes.len() < 10
        || !bytes[0..4].iter().all(|c| c.is_ascii_digit())
        || bytes[4] != b'-'
        || !bytes[5..7].iter().all(|c| c.is_ascii_digit())
        || bytes[7] != b'-'
        || !bytes[8..10].iter().all(|c| c.is_ascii_digit())
    {
        return None;
    }
    let year: i64 = t[0..4].parse().ok()?;
    let month: u32 = t[5..7].parse().ok()?;
    let day: u32 = t[8..10].parse().ok()?;
    if !(1..=12).contains(&month) || day == 0 {
        return None;
    }
    let dim = [
        31,
        if is_leap(year) { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ][(month - 1) as usize];
    if day > dim {
        return None;
    }
    let mut rest = &t[10..];
    let (mut hh, mut mm, mut ss, mut micros) = (0i64, 0i64, 0i64, 0i128);
    if !rest.is_empty() {
        let sep = rest.chars().next()?;
        if sep != 'T' && sep != 't' && sep != ' ' {
            return None;
        }
        rest = &rest[sep.len_utf8()..];
        let rb = rest.as_bytes();
        if rb.len() < 5
            || !rb[0..2].iter().all(|c| c.is_ascii_digit())
            || rb[2] != b':'
            || !rb[3..5].iter().all(|c| c.is_ascii_digit())
        {
            return None;
        }
        hh = rest[0..2].parse().ok()?;
        mm = rest[3..5].parse().ok()?;
        rest = &rest[5..];
        if let Some(after) = rest.strip_prefix(':') {
            let ab = after.as_bytes();
            if ab.len() < 2 || !ab[0..2].iter().all(|c| c.is_ascii_digit()) {
                return None;
            }
            ss = after[0..2].parse().ok()?;
            rest = &after[2..];
            if let Some(frac) = rest.strip_prefix('.') {
                let digits: usize = frac.bytes().take_while(|c| c.is_ascii_digit()).count();
                if digits == 0 {
                    return None;
                }
                let mut padded = frac[..digits.min(6)].to_string();
                while padded.len() < 6 {
                    padded.push('0');
                }
                micros = padded.parse().ok()?;
                rest = &frac[digits..];
            }
        }
        if hh > 23 || mm > 59 || ss > 59 {
            return None;
        }
    }
    let mut offset_secs: i64 = 0;
    if !rest.is_empty() {
        if rest == "Z" || rest == "z" {
            offset_secs = 0;
        } else {
            let (sign, body) = match rest.strip_prefix('+') {
                Some(x) => (1i64, x),
                None => (-1i64, rest.strip_prefix('-')?),
            };
            let bb = body.as_bytes();
            if bb.len() < 5
                || !bb[0..2].iter().all(|c| c.is_ascii_digit())
                || bb[2] != b':'
                || !bb[3..5].iter().all(|c| c.is_ascii_digit())
            {
                return None;
            }
            let oh: i64 = body[0..2].parse().ok()?;
            let om: i64 = body[3..5].parse().ok()?;
            let mut os: i64 = 0;
            let tail = &body[5..];
            if !tail.is_empty() {
                let tb = tail.strip_prefix(':')?.as_bytes();
                if tb.len() != 2 || !tb.iter().all(|c| c.is_ascii_digit()) {
                    return None;
                }
                os = tail[1..].parse().ok()?;
            }
            if oh > 23 || om > 59 || os > 59 {
                return None;
            }
            offset_secs = sign * (oh * 3600 + om * 60 + os);
        }
    }
    let days = days_from_civil(year, month, day) as i128;
    let secs =
        days * 86400 + hh as i128 * 3600 + mm as i128 * 60 + ss as i128 - offset_secs as i128;
    Some(secs * 1_000_000 + micros)
}

/// `web/routes/cert.py _iso`: UTC `YYYY-MM-DDTHH:MM:SSZ` (seconds floor).
fn format_iso_z(micros: i128) -> String {
    let secs = micros.div_euclid(1_000_000);
    let days = secs.div_euclid(86400);
    let tod = secs.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days as i64);
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z",
        tod / 3600,
        (tod % 3600) / 60,
        tod % 60
    )
}

fn op_tftp_expired(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &["enabled", "expires_at", "now_iso", "auto_off_minutes"],
    )?;
    let enabled = opt_bool(input, "enabled", false)?;
    let expires_at = opt_str_nullable(input, "expires_at")?;
    let now_iso = opt_str_nullable(input, "now_iso")?;
    // TFTPManager.start: auto-off must be an int in 5..=480 (bool excluded);
    // reported here, null when the caller did not ask.
    let auto_off_valid = match input.get("auto_off_minutes") {
        None | Some(Json::Null) => Json::Null,
        Some(v) => b(as_int(v).is_some_and(|m| (5..=480).contains(&m))),
    };
    // _is_expired: disabled never expires; enabled with a missing or
    // unparseable expires_at is expired (never expose UDP 69 forever);
    // otherwise now >= expires_at.
    let expires = expires_at.as_deref().and_then(parse_iso_micros);
    let (expired, decision, reason, remaining) = if !enabled {
        (false, "disabled", "disabled", None)
    } else if expires.is_none() {
        (true, "expired", "missing_or_invalid_expiry", None)
    } else {
        let now = now_iso
            .as_deref()
            .and_then(parse_iso_micros)
            .ok_or("bad_input: field 'now_iso' must be an ISO timestamp")?;
        let exp = expires.unwrap();
        let remaining_secs = (exp - now).div_euclid(1_000_000);
        if now >= exp {
            (true, "expired", "expired", Some(remaining_secs))
        } else {
            (false, "active", "not_yet_expired", Some(remaining_secs))
        }
    };
    Ok(result_obj(
        decision,
        reason,
        vec![
            ("expired", b(expired)),
            ("enabled", b(enabled)),
            (
                "remaining_seconds",
                remaining.map(|v| n(v as i64)).unwrap_or(Json::Null),
            ),
            ("auto_off_valid", auto_off_valid),
        ],
    ))
}

// ---------- serial console RSA key (oci/console.py) ----------

fn op_console_rsa_key_ok(input: &Json) -> Result<Json, String> {
    check_keys(input, &["key_text"])?;
    let raw = opt_str(input, "key_text", "")?;
    // validate_rsa_public_key: OCI serial console rejects ed25519 (400),
    // so only the first token being ssh-rsa is checked there -- the blob
    // is NOT parsed. strict_valid additionally runs the full dd_init
    // wire-format validation so callers can warn without diverging.
    let text = raw.trim();
    let key_type = text.split_whitespace().next().map(str::to_string);
    let (valid, reason) = if text.is_empty() {
        (false, "empty")
    } else if key_type.as_deref() != Some("ssh-rsa") {
        (false, "not_rsa")
    } else {
        (true, "ok")
    };
    let (strict_valid, _, _, _) = validate_public_key(&raw);
    Ok(result_obj(
        if valid { "accept" } else { "reject" },
        reason,
        vec![
            ("valid", b(valid)),
            ("key_type", opt_s(key_type)),
            ("blob_present", b(text.split_whitespace().count() >= 2)),
            ("strict_valid", b(strict_valid)),
            ("normalized_key", opt_s(valid.then(|| text.to_string()))),
        ],
    ))
}

// ---------- certificate domain + status (web/routes/cert.py) ----------

fn op_cert_domain_ok(input: &Json) -> Result<Json, String> {
    check_keys(input, &["domain"])?;
    let domain = opt_str_nullable(input, "domain")?;
    // _is_valid_domain: non-empty, <=253 chars, ^[A-Za-z0-9]
    // ([A-Za-z0-9.-]*[A-Za-z0-9])?$ -- note "a..b" and "a.-b" pass this
    // character check in Python; it is a path-safety gate, not DNS truth.
    let (valid, reason, length) = match domain.as_deref() {
        None | Some("") => (false, "empty", 0),
        Some(d) => {
            let len = d.chars().count() as i64;
            if len > 253 {
                (false, "too_long", len)
            } else {
                let chars: Vec<char> = d.chars().collect();
                let ok = chars.first().is_some_and(|c| c.is_ascii_alphanumeric())
                    && chars.last().is_some_and(|c| c.is_ascii_alphanumeric())
                    && chars
                        .iter()
                        .all(|c| c.is_ascii_alphanumeric() || *c == '.' || *c == '-');
                (ok, if ok { "ok" } else { "bad_format" }, len)
            }
        }
    };
    Ok(result_obj(
        if valid { "accept" } else { "reject" },
        reason,
        vec![
            ("valid", b(valid)),
            ("domain", opt_s(domain)),
            ("length", n(length)),
        ],
    ))
}

fn op_cert_status(input: &Json) -> Result<Json, String> {
    check_keys(
        input,
        &[
            "cert_present",
            "parse_ok",
            "acme_enabled",
            "domain",
            "source",
            "issuer",
            "not_before_iso",
            "not_after_iso",
            "now_iso",
        ],
    )?;
    let cert_present = opt_bool(input, "cert_present", false)?;
    let parse_ok = opt_bool(input, "parse_ok", false)?;
    let acme_enabled = opt_bool(input, "acme_enabled", false)?;
    let domain = opt_str_nullable(input, "domain")?;
    let source = opt_str_nullable(input, "source")?;
    if let Some(src) = &source {
        if !matches!(src.as_str(), "acme.sh" | "certbot" | "lego" | "nginx") {
            return Err("bad_input: field 'source' is not a known cert source".into());
        }
    }
    // get_cert_status panel shape. No cert: everything null, status none
    // (found domain/source are None even if a domain was requested).
    // Unparseable cert: status none but domain/source are kept.
    let none_result = |reason: &str, dom: Option<String>, src: Option<String>| {
        result_obj(
            "none",
            reason,
            vec![
                ("acmeEnabled", b(acme_enabled)),
                ("domain", opt_s(dom)),
                ("issuer", Json::Null),
                ("notBefore", Json::Null),
                ("notAfter", Json::Null),
                ("remainingHours", Json::Null),
                ("status", s("none")),
                ("source", opt_s(src)),
            ],
        )
    };
    if !cert_present {
        return Ok(none_result("no_cert", None, None));
    }
    if !parse_ok {
        return Ok(none_result("parse_failed", domain, source));
    }
    let issuer = opt_str_nullable(input, "issuer")?;
    let not_before = opt_str_nullable(input, "not_before_iso")?
        .as_deref()
        .and_then(parse_iso_micros)
        .ok_or("bad_input: field 'not_before_iso' must be an ISO timestamp")?;
    let not_after = opt_str_nullable(input, "not_after_iso")?
        .as_deref()
        .and_then(parse_iso_micros)
        .ok_or("bad_input: field 'not_after_iso' must be an ISO timestamp")?;
    let now = opt_str_nullable(input, "now_iso")?
        .as_deref()
        .and_then(parse_iso_micros)
        .ok_or("bad_input: field 'now_iso' must be an ISO timestamp")?;
    // remaining_hours = floor((notAfter - now) / 3600); <0 expired,
    // <168 (7 days) expiring, else valid. Exactly 0h is expiring, and
    // -1 second already floors to -1h = expired, as in Python.
    let remaining_hours = (not_after - now).div_euclid(3_600_000_000);
    let status = if remaining_hours < 0 {
        "expired"
    } else if remaining_hours < 7 * 24 {
        "expiring"
    } else {
        "valid"
    };
    Ok(result_obj(
        status,
        status,
        vec![
            ("acmeEnabled", b(acme_enabled)),
            ("domain", opt_s(domain)),
            ("issuer", opt_s(issuer)),
            ("notBefore", s(&format_iso_z(not_before))),
            ("notAfter", s(&format_iso_z(not_after))),
            ("remainingHours", n(remaining_hours as i64)),
            ("status", s(status)),
            ("source", opt_s(source)),
        ],
    ))
}

// ---------- dispatch ----------

pub fn run(input_text: &str) -> Result<String, String> {
    let root = json::parse(input_text).map_err(|e| format!("bad_input: {e}"))?;
    let (op, input) = envelope(&root)?;
    let result = match op {
        "pin_check" => op_pin_check(input),
        "drop_pin" => op_drop_pin(input),
        "require_pinned_env" => op_require_pinned_env(input),
        "ssh_ports_to_try" => op_ssh_ports_to_try(input),
        "protected_dd_target" => op_protected_dd_target(input),
        "dd_password_ok" => op_dd_password_ok(input),
        "validate_public_key" => op_validate_public_key(input),
        "sftp_arch" => op_sftp_arch(input),
        "sftp_rule_allows_port" => op_sftp_rule_allows_port(input),
        "tftp_allowlist" => op_tftp_allowlist(input),
        "tftp_expired" => op_tftp_expired(input),
        "console_rsa_key_ok" => op_console_rsa_key_ok(input),
        "cert_domain_ok" => op_cert_domain_ok(input),
        "cert_status" => op_cert_status(input),
        _ => unreachable!("envelope checked the op"),
    }?;
    Ok(ok_json(op, result))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run_op(op: &str, input: &str) -> String {
        run(&format!(
            "{{\"schema_version\":1,\"op\":\"{op}\",\"input\":{input}}}"
        ))
        .unwrap()
    }

    #[test]
    fn pin_first_then_changed_rejected() {
        let out = run_op(
            "pin_check",
            "{\"host\":\"h\",\"port\":16789,\"presented_fingerprint\":\"AA:BB\"}",
        );
        assert!(out.contains("\"reason_code\":\"first_pin\""), "{out}");
        assert!(out.contains("\"next_pinned\":\"aabb\""), "{out}");
        let out = run_op(
            "pin_check",
            "{\"presented_fingerprint\":\"cc\",\"pinned_fingerprint\":\"aa\"}",
        );
        assert!(out.contains("\"decision\":\"reject\""), "{out}");
    }

    #[test]
    fn ports_recorded_first_then_default_then_22() {
        let out = run_op("ssh_ports_to_try", "{\"recorded_port\":22}");
        assert!(out.contains("\"ports\":[22,16789]"), "{out}");
        let out = run_op("ssh_ports_to_try", "{\"recorded_port\":\"bogus\"}");
        assert!(out.contains("\"ports\":[16789,22]"), "{out}");
    }

    #[test]
    fn protected_unconfigured_fails_closed() {
        let out = run_op(
            "protected_dd_target",
            "{\"public_ip\":\"203.0.113.9\",\"protected_env\":\"\"}",
        );
        assert!(out.contains("not_configured_fail_closed"), "{out}");
        let out = run_op(
            "protected_dd_target",
            "{\"public_ip\":\"203.0.113.9\",\"protected_env\":\"none\"}",
        );
        assert!(out.contains("\"allowed\":true"), "{out}");
    }

    #[test]
    fn dd_password_never_echoed_and_keeps_login_without_user_key() {
        let out = run_op(
            "dd_password_ok",
            "{\"password\":\"Abc-123\",\"disable_password_login\":true,\"user_keys_present\":0}",
        );
        assert!(!out.contains("Abc-123"), "{out}");
        assert!(out.contains("\"keep_password_login\":true"), "{out}");
        assert!(out.contains("no_user_key_keep"), "{out}");
    }

    #[test]
    fn fake_ed25519_key_rejected() {
        // Base64-decodable but not a wire-format ed25519 key.
        let (valid, reason, _, _) = validate_public_key("ssh-ed25519 AAAAAAAAAAAAAAAAAAAAAAAAAAAA");
        assert!(!valid);
        assert_eq!(reason, "wire_format");
        // Embedded algorithm says ssh-rsa, declared type says ed25519.
        let (valid, reason, _, _) =
            validate_public_key("ssh-ed25519 AAAAB3NzaC1yc2EAAAAQeHh4eHh4eHh4eHh4eHh4eA==");
        assert!(!valid);
        assert_eq!(reason, "type_mismatch");
    }

    #[test]
    fn tftp_empty_allowlist_denies_and_missing_expiry_expires() {
        let out = run_op(
            "tftp_allowlist",
            "{\"client_ip\":\"203.0.113.9\",\"allowlist\":[]}",
        );
        assert!(out.contains("empty_allowlist"), "{out}");
        let out = run_op("tftp_expired", "{\"enabled\":true,\"expires_at\":null}");
        assert!(out.contains("\"expired\":true"), "{out}");
    }

    #[test]
    fn cert_status_boundaries() {
        let base = "\"cert_present\":true,\"parse_ok\":true,\"domain\":\"example.com\",\"source\":\"acme.sh\",\"issuer\":\"CA\",\"not_before_iso\":\"2026-12-01T00:00:00Z\",\"now_iso\":\"2026-12-29T00:00:00Z\"";
        let out = run_op(
            "cert_status",
            &format!("{{{base},\"not_after_iso\":\"2027-01-05T00:00:00Z\"}}"),
        );
        assert!(out.contains("\"status\":\"valid\""), "{out}"); // exactly 168h
        let out = run_op(
            "cert_status",
            &format!("{{{base},\"not_after_iso\":\"2026-12-28T23:59:59Z\"}}"),
        );
        assert!(out.contains("\"status\":\"expired\""), "{out}");
    }

    #[test]
    fn bad_input_is_error_not_decision() {
        assert!(run("{\"schema_version\":2,\"op\":\"pin_check\",\"input\":{}}").is_err());
        assert!(run("{\"schema_version\":1,\"op\":\"nope\",\"input\":{}}").is_err());
        assert!(run("{\"schema_version\":1,\"op\":\"pin_check\",\"input\":{\"evil\":1}}").is_err());
    }
}
