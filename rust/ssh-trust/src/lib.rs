//! Pure-logic SSH trust decision for M_Bot: host-key fingerprint
//! pinning/comparison, pin drop after DD, require-pinned gate, and
//! SSH public-key line validation. No network, no SSH, no files, no
//! secrets: caller passes fingerprints / key line in, persists
//! `next_pinned` / `remaining_entries`, and acts on the decision.
//!
//! Extracted spec (see ../../SPEC.md), oci/dd_init.py:
//! - _normalize_fingerprint: strip ':' and ' ', lowercase.
//! - _pin_host_key: expected wins; else store first-pin / compare;
//!   mismatch or empty presented fingerprint = reject (possible MITM).
//!   Pins are per (host, port): DD port and 22 are different endpoints.
//! - _drop_host_key: drop only the exact (host, port) pin.
//! - DD_REQUIRE_PINNED_FINGERPRINT env: 1/true/yes/on (strip, lower).
//! - validate_ssh_public_key: type whitelist + strict base64 blob
//!   (>=16 chars, decodes to >=4 bytes) + optional comment, no
//!   control characters / newlines.

pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: f64 = 1.0;

pub fn normalize_fingerprint(fp: &str) -> String {
    fp.chars()
        .filter(|c| *c != ':' && *c != ' ')
        .collect::<String>()
        .to_lowercase()
}

pub fn format_fingerprint(fp: &str) -> String {
    let n = normalize_fingerprint(fp);
    let chars: Vec<char> = n.chars().collect();
    chars
        .chunks(2)
        .map(|c| c.iter().collect::<String>())
        .collect::<Vec<_>>()
        .join(":")
}

pub fn require_pinned_env(value: Option<&str>) -> bool {
    matches!(
        value.unwrap_or("").trim().to_lowercase().as_str(),
        "1" | "true" | "yes" | "on"
    )
}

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

/// Strict base64 decode mirroring Python b64decode(validate=True)
/// after padding to a multiple of 4. Returns decoded byte count.
fn b64_decoded_len(blob: &str) -> Option<usize> {
    let pad = (4 - blob.len() % 4) % 4;
    let mut s = blob.to_string();
    for _ in 0..pad {
        s.push('=');
    }
    let b = s.as_bytes();
    if b.is_empty() || !b.len().is_multiple_of(4) {
        return None;
    }
    let mut out = 0usize;
    for chunk in b.chunks(4) {
        let pads = chunk.iter().filter(|&&c| c == b'=').count();
        if pads > 2 {
            return None;
        }
        // '=' only as trailing padding of the final chunk shape.
        for (i, &c) in chunk.iter().enumerate() {
            if c == b'=' {
                if i < 2 || chunk[i..].iter().any(|&x| x != b'=') {
                    return None;
                }
            } else if b64_val(c).is_none() {
                return None;
            }
        }
        out += 3 - pads;
    }
    Some(out)
}

/// Returns (valid, reason_code, key_type).
pub fn validate_public_key(raw: &str) -> (bool, &'static str, Option<String>) {
    let key = raw.trim();
    if key.is_empty() {
        return (false, "empty", None);
    }
    let Some(kt) = KEY_TYPES.iter().find(|t| {
        key.strip_prefix(**t)
            .is_some_and(|rest| rest.starts_with(' ') || rest.starts_with('\t'))
    }) else {
        return (false, "bad_format", None);
    };
    let rest = key[kt.len()..].trim_start_matches([' ', '\t']);
    // Blob is the first space/tab-delimited token; the rest is comment.
    let (blob, comment) = match rest.find([' ', '\t']) {
        Some(i) => (&rest[..i], Some(rest[i..].trim_start_matches([' ', '\t']))),
        None => (rest, None),
    };
    let blob_ok = blob.trim_end_matches('=').len() >= 16
        && blob
            .trim_end_matches('=')
            .bytes()
            .all(|c| b64_val(c).is_some())
        && blob.len() - blob.trim_end_matches('=').len() <= 2
        && !blob.trim_end_matches('=').contains('=');
    if !blob_ok {
        return (false, "bad_format", Some(kt.to_string()));
    }
    if let Some(c) = comment {
        if c.is_empty() || c.chars().any(|ch| (ch as u32) < 0x20 || ch as u32 == 0x7f) {
            return (false, "bad_format", Some(kt.to_string()));
        }
    }
    if key
        .chars()
        .any(|ch| (ch as u32) < 0x20 && ch != '\t' || ch as u32 == 0x7f)
    {
        return (false, "bad_format", Some(kt.to_string()));
    }
    match b64_decoded_len(blob) {
        None => (false, "bad_base64", Some(kt.to_string())),
        Some(n) if n < 4 => (false, "too_short", Some(kt.to_string())),
        Some(_) => (true, "ok", Some(kt.to_string())),
    }
}

// ---------- schema v1 wire format ----------

fn opt_bool(o: &Json, k: &str, d: bool) -> Result<bool, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d),
        Some(v) => v
            .as_bool()
            .ok_or_else(|| format!("field '{k}' must be a boolean")),
    }
}
fn opt_str(o: &Json, k: &str, d: &str) -> Result<String, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d.to_string()),
        Some(v) => v
            .as_str()
            .map(str::to_string)
            .ok_or_else(|| format!("field '{k}' must be a string")),
    }
}
/// String-or-null preserving the null vs "" distinction (pin semantics).
fn opt_str_nullable(o: &Json, k: &str) -> Result<Option<String>, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(None),
        Some(v) => Ok(Some(
            v.as_str()
                .ok_or_else(|| format!("field '{k}' must be a string or null"))?
                .to_string(),
        )),
    }
}
fn opt_port(o: &Json, k: &str, d: i64) -> Result<i64, String> {
    match o.get(k) {
        None | Some(Json::Null) => Ok(d),
        Some(v) => {
            let n = v
                .as_f64()
                .ok_or_else(|| format!("field '{k}' must be a number"))?;
            if n.fract() != 0.0 || !(1.0..=65535.0).contains(&n) {
                return Err(format!("field '{k}' must be an integer port 1..=65535"));
            }
            Ok(n as i64)
        }
    }
}

fn base(op: &str, decision: &str, reason: &str) -> BTreeMap<String, Json> {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    m.insert("ok".into(), Json::Bool(true));
    m.insert("op".into(), Json::Str(op.into()));
    m.insert("decision".into(), Json::Str(decision.into()));
    m.insert("reason_code".into(), Json::Str(reason.into()));
    m
}
fn opt_json(v: Option<String>) -> Json {
    v.map(Json::Str).unwrap_or(Json::Null)
}

pub fn decide(o: &Json) -> Result<Json, String> {
    if !matches!(o, Json::Obj(_)) {
        return Err("top-level input must be a JSON object".into());
    }
    let version = o
        .get("schema_version")
        .and_then(Json::as_f64)
        .ok_or("missing or non-numeric field 'schema_version'")?;
    if version != SCHEMA_VERSION {
        return Err(format!(
            "unsupported schema_version {version}, expected {SCHEMA_VERSION}"
        ));
    }
    let op = opt_str(o, "op", "pin_check")?;
    match op.as_str() {
        "pin_check" => {
            let host = opt_str(o, "host", "")?;
            let port = opt_port(o, "port", 22)?;
            let presented = normalize_fingerprint(&opt_str(o, "presented_fingerprint", "")?);
            let expected = opt_str_nullable(o, "expected_fingerprint")?;
            let pinned = opt_str_nullable(o, "pinned_fingerprint")?;
            let store_present = opt_bool(o, "store_present", true)?;
            let require = opt_bool(o, "require_pinned", false)?;
            let pinned_norm = pinned.as_deref().map(normalize_fingerprint);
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
            let mut m = base(&op, decision, reason);
            m.insert("label".into(), Json::Str(format!("{host}:{port}")));
            m.insert("fingerprint".into(), Json::Str(presented.clone()));
            m.insert(
                "fingerprint_display".into(),
                Json::Str(format_fingerprint(&presented)),
            );
            m.insert("pin_action".into(), Json::Str(pin_action.into()));
            m.insert("next_pinned".into(), opt_json(next_pinned));
            Ok(Json::Obj(m))
        }
        "drop_pin" => {
            let host = opt_str(o, "host", "")?;
            let port = opt_port(o, "port", 22)?;
            let entries = match o.get("entries") {
                None | Some(Json::Null) => Vec::new(),
                Some(v) => v
                    .as_arr()
                    .cloned()
                    .ok_or("field 'entries' must be an array")?,
            };
            let mut remaining = Vec::new();
            let mut dropped = false;
            for e in &entries {
                let eh = opt_str(e, "host", "")?;
                let ep = opt_port(e, "port", 22)?;
                if eh == host && ep == port {
                    dropped = true;
                } else {
                    remaining.push(e.clone());
                }
            }
            let mut m = base(
                &op,
                if dropped { "drop" } else { "noop" },
                if dropped { "dropped" } else { "not_found" },
            );
            m.insert("label".into(), Json::Str(format!("{host}:{port}")));
            m.insert("dropped".into(), Json::Bool(dropped));
            m.insert("remaining_entries".into(), Json::Arr(remaining));
            Ok(Json::Obj(m))
        }
        "require_pinned_env" => {
            let v = opt_str_nullable(o, "env_value")?;
            let require = require_pinned_env(v.as_deref());
            let mut m = base(
                &op,
                if require { "require" } else { "allow_tofu" },
                if require { "env_on" } else { "env_off" },
            );
            m.insert("require_pinned".into(), Json::Bool(require));
            Ok(Json::Obj(m))
        }
        "validate_public_key" => {
            let raw = opt_str(o, "public_key", "")?;
            let (valid, reason, kt) = validate_public_key(&raw);
            let mut m = base(&op, if valid { "accept" } else { "reject" }, reason);
            m.insert("valid".into(), Json::Bool(valid));
            m.insert("key_type".into(), opt_json(kt));
            m.insert(
                "normalized_key".into(),
                opt_json(valid.then(|| raw.trim().to_string())),
            );
            Ok(Json::Obj(m))
        }
        "format_fingerprint" => {
            let fp = opt_str(o, "fingerprint", "")?;
            let n = normalize_fingerprint(&fp);
            let mut m = base(&op, "format", if n.is_empty() { "empty" } else { "ok" });
            m.insert("fingerprint".into(), Json::Str(n));
            m.insert(
                "fingerprint_display".into(),
                Json::Str(format_fingerprint(&fp)),
            );
            Ok(Json::Obj(m))
        }
        _ => Err(format!("unsupported op '{op}'")),
    }
}

pub fn error_json(message: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(m)
}

pub fn run(input_text: &str) -> Result<String, String> {
    let parsed = json::parse(input_text).map_err(|e| e.to_string())?;
    Ok(json::to_string(&decide(&parsed)?))
}
