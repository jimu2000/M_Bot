//! config-core: pure-logic parse/validate for `M_bot_config.conf`.
//!
//! Parse semantics mirror `mbot_config.load_config` in the public
//! M_Bot staging tree (extracted by reading the source, 2026-12-25):
//! - `#` comment lines and blank lines are ignored everywhere.
//! - Blocks `oci|bark|azure|ssh|solusvm` delimited by `<name>=begin` /
//!   `<name>=end` (case-insensitive, exact after trimming); any `=end`
//!   closes the current block, a new `=begin` switches blocks.
//! - `oci` block is INI (configparser, `default_section` renamed so
//!   `[DEFAULT]` is a normal profile, interpolation off, keys
//!   lower-cased, `=` or `:` delimiter, `;` full-line comments);
//!   on any configparser error (duplicate section/key, key before a
//!   section, line without delimiter) it falls back to the generic
//!   block parser, exactly like `_parse_ini_profiles`.
//! - Generic blocks (azure/ssh/solusvm, and the oci fallback):
//!   `[NAME]` opens a profile, `key=value` inside goes to the profile,
//!   flat `key=value` goes to `values`, empty values are kept,
//!   duplicate keys last-wins, lines without `=` are ignored.
//! - Top level: only `cf_email` / `cf_account_key` (case-sensitive,
//!   non-empty, last wins) are read; username/password/local_* /model
//!   and anything else is ignored.
//! - `bark`: empty values skipped; `enabled` via `_parse_bool`
//!   (true/1/yes/on, case-insensitive, anything else false);
//!   `chat_id` via Python `int()` when possible, else kept as string;
//!   other keys kept as strings.
//!
//! `validate` is new pure logic on top (Python only rejects unknown
//! OCI keys / newline injection at write time): it reports structured
//! issues without ever echoing credential values. No file IO.

pub mod json;

use json::Json;
use std::collections::BTreeMap;

pub const BLOCK_NAMES: [&str; 5] = ["oci", "bark", "azure", "ssh", "solusvm"];
pub const RESERVED_BLOCKS: [&str; 3] = ["azure", "ssh", "solusvm"];
pub const TXT_PROFILE_KEYS: [&str; 5] =
    ["user", "fingerprint", "tenancy", "region", "key_file"];
pub const ALLOWED_OCI_PROFILE_KEYS: [&str; 7] = [
    "user",
    "fingerprint",
    "key_file",
    "tenancy",
    "region",
    "pass_phrase",
    "security_token_file",
];

pub type Map = BTreeMap<String, String>;
pub type Profiles = BTreeMap<String, Map>;

#[derive(Debug, Clone, PartialEq)]
pub enum BarkValue {
    Str(String),
    Bool(bool),
    Int(i64),
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Reserved {
    pub profiles: Profiles,
    pub values: Map,
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Config {
    pub oci_profiles: Profiles,
    pub cloudflare: Map,
    pub bark: BTreeMap<String, BarkValue>,
    pub azure: Reserved,
    pub ssh: Reserved,
    pub solusvm: Reserved,
}

pub fn parse_bool(value: &str) -> bool {
    matches!(
        value.trim().to_lowercase().as_str(),
        "true" | "1" | "yes" | "on"
    )
}

/// Python `int(text)` for ASCII input: optional sign, digits, single
/// underscores between digits. Overflow of i64 falls back to string
/// (Python would keep a bigint; chat_id never legitimately does).
pub fn parse_chat_id(value: &str) -> BarkValue {
    let text = value.trim();
    let digits = text
        .strip_prefix('+')
        .or_else(|| text.strip_prefix('-'))
        .unwrap_or(text);
    let valid = !digits.is_empty()
        && !digits.starts_with('_')
        && !digits.ends_with('_')
        && !digits.contains("__")
        && digits.chars().all(|c| c.is_ascii_digit() || c == '_');
    if valid {
        if let Ok(n) = text.replace('_', "").parse::<i64>() {
            return BarkValue::Int(n);
        }
    }
    BarkValue::Str(text.to_string())
}

fn parse_block_lines(lines: &[String]) -> Reserved {
    let mut out = Reserved::default();
    let mut current: Option<String> = None;
    for raw in lines {
        let line = raw.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if line.starts_with('[') && line.ends_with(']') && line.len() >= 2 {
            let name = line[1..line.len() - 1].trim();
            if !name.is_empty() {
                current = Some(name.to_string());
                out.profiles.entry(name.to_string()).or_default();
            }
            continue;
        }
        let Some(eq) = line.find('=') else { continue };
        let key = line[..eq].trim();
        let value = line[eq + 1..].trim();
        if key.is_empty() {
            continue;
        }
        match &current {
            Some(name) => {
                out.profiles
                    .entry(name.clone())
                    .or_default()
                    .insert(key.to_string(), value.to_string());
            }
            None => {
                out.values.insert(key.to_string(), value.to_string());
            }
        }
    }
    out
}

/// configparser emulation for the oci block; `None` = configparser
/// would raise, caller falls back to the generic parser.
fn parse_ini_profiles(lines: &[String]) -> Option<Profiles> {
    let mut sections: Profiles = BTreeMap::new();
    let mut defaults: Map = BTreeMap::new();
    let mut current: Option<String> = None;
    for raw in lines {
        let line = raw.trim();
        if line.is_empty() || line.starts_with('#') || line.starts_with(';') {
            continue;
        }
        if line.starts_with('[') {
            // configparser header: [name] possibly followed by comment
            let close = line.find(']')?;
            let name = line[1..close].trim().to_string();
            let rest = line[close + 1..].trim();
            if name.is_empty() || !(rest.is_empty() || rest.starts_with('#') || rest.starts_with(';')) {
                return None;
            }
            if name == "__oci_no_defaults__" {
                if current.as_deref() == Some(name.as_str()) || !defaults.is_empty() {
                    return None; // duplicate defaults section
                }
                current = Some(name);
                continue;
            }
            if sections.contains_key(&name) {
                return None; // DuplicateSectionError (strict)
            }
            sections.insert(name.clone(), BTreeMap::new());
            current = Some(name);
            continue;
        }
        let cur = current.as_ref()?; // MissingSectionHeaderError
        // delimiter: first '=' or ':'
        let delim = line.find(['=', ':'])?;
        let key = line[..delim].trim().to_lowercase();
        let value = line[delim + 1..].trim().to_string();
        if key.is_empty() {
            return None;
        }
        let target = if cur == "__oci_no_defaults__" {
            &mut defaults
        } else {
            sections.get_mut(cur)?
        };
        if target.contains_key(&key) {
            return None; // DuplicateOptionError (strict)
        }
        target.insert(key, value);
    }
    // parser.items(section) merges defaults under section values.
    if !defaults.is_empty() {
        for fields in sections.values_mut() {
            for (k, v) in &defaults {
                fields.entry(k.clone()).or_insert_with(|| v.clone());
            }
        }
    }
    Some(sections)
}

pub fn parse(text: &str) -> Config {
    let mut cfg = Config::default();
    let mut block: Option<&'static str> = None;
    let mut block_lines: BTreeMap<&str, Vec<String>> =
        BLOCK_NAMES.iter().map(|n| (*n, Vec::new())).collect();
    let mut top_lines: Vec<String> = Vec::new();

    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let lowered = line.to_lowercase();
        let mut matched = false;
        for name in BLOCK_NAMES {
            if lowered == format!("{name}=begin") {
                block = Some(name);
                matched = true;
                break;
            }
            if lowered == format!("{name}=end") {
                block = None;
                matched = true;
                break;
            }
        }
        if matched {
            continue;
        }
        match block {
            Some(name) => block_lines.get_mut(name).unwrap().push(line.to_string()),
            None => top_lines.push(line.to_string()),
        }
    }

    if !block_lines["oci"].is_empty() {
        cfg.oci_profiles = parse_ini_profiles(&block_lines["oci"])
            .unwrap_or_else(|| parse_block_lines(&block_lines["oci"]).profiles);
    }
    for line in &top_lines {
        let Some(eq) = line.find('=') else { continue };
        let key = line[..eq].trim();
        let value = line[eq + 1..].trim();
        if key == "cf_email" && !value.is_empty() {
            cfg.cloudflare.insert("email".into(), value.into());
        } else if key == "cf_account_key" && !value.is_empty() {
            cfg.cloudflare.insert("key".into(), value.into());
        }
    }
    for line in &block_lines["bark"] {
        let Some(eq) = line.find('=') else { continue };
        let key = line[..eq].trim();
        let value = line[eq + 1..].trim();
        if key.is_empty() || value.is_empty() {
            continue;
        }
        let v = match key {
            "enabled" => BarkValue::Bool(parse_bool(value)),
            "chat_id" => parse_chat_id(value),
            _ => BarkValue::Str(value.to_string()),
        };
        cfg.bark.insert(key.to_string(), v);
    }
    for name in RESERVED_BLOCKS {
        if !block_lines[name].is_empty() {
            let parsed = parse_block_lines(&block_lines[name]);
            match name {
                "azure" => cfg.azure = parsed,
                "ssh" => cfg.ssh = parsed,
                _ => cfg.solusvm = parsed,
            }
        }
    }
    cfg
}

// ---------- validate (new pure logic, no values echoed) ----------

#[derive(Debug, Clone, PartialEq)]
pub struct Issue {
    pub severity: &'static str, // "error" | "warning"
    pub code: &'static str,
    pub path: String,
    pub message: String,
}

fn issue(sev: &'static str, code: &'static str, path: String, msg: &str) -> Issue {
    Issue {
        severity: sev,
        code,
        path,
        message: msg.to_string(),
    }
}

fn is_placeholder(v: &str) -> bool {
    let t = v.trim().to_lowercase();
    t.contains("xxxx") || (!t.is_empty() && t.chars().all(|c| c == 'x'))
}

fn fingerprint_ok(v: &str) -> bool {
    let parts: Vec<&str> = v.trim().split(':').collect();
    parts.len() == 16
        && parts
            .iter()
            .all(|p| p.len() == 2 && p.chars().all(|c| c.is_ascii_hexdigit()))
}

fn region_ok(v: &str) -> bool {
    // e.g. ap-singapore-1, us-sanjose-1, eu-frankfurt-1, ap-tokyo-1
    let parts: Vec<&str> = v.trim().split('-').collect();
    parts.len() >= 3
        && parts[0].len() == 2
        && parts[0].chars().all(|c| c.is_ascii_lowercase())
        && parts[parts.len() - 1]
            .chars()
            .all(|c| c.is_ascii_digit())
        && !parts[parts.len() - 1].is_empty()
        && parts[1..parts.len() - 1]
            .iter()
            .all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit()))
}

pub fn validate(cfg: &Config) -> Vec<Issue> {
    let mut out = Vec::new();
    if cfg.oci_profiles.is_empty() {
        out.push(issue("warning", "oci.no_profiles", "oci".into(),
                       "no OCI profile parsed"));
    }
    for (name, fields) in &cfg.oci_profiles {
        for req in TXT_PROFILE_KEYS {
            match fields.get(req) {
                None => out.push(issue("error", "oci.missing_required",
                    format!("oci.profiles.{name}.{req}"), "required OCI field missing")),
                Some(v) if v.trim().is_empty() => out.push(issue("error",
                    "oci.missing_required",
                    format!("oci.profiles.{name}.{req}"), "required OCI field empty")),
                Some(v) if is_placeholder(v) => out.push(issue("warning",
                    "oci.placeholder_value",
                    format!("oci.profiles.{name}.{req}"), "value looks like the example placeholder")),
                _ => {}
            }
        }
        for (k, v) in fields {
            if !ALLOWED_OCI_PROFILE_KEYS.contains(&k.as_str())
                && !k.starts_with('_')
                && !v.trim().is_empty()
            {
                out.push(issue("error", "oci.unknown_key",
                    format!("oci.profiles.{name}.{k}"),
                    "unknown OCI profile key (write would be refused)"));
            }
            if v.contains('\r') || v.contains('\n') {
                out.push(issue("error", "oci.newline_injection",
                    format!("oci.profiles.{name}.{k}"), "value contains a newline"));
            }
        }
        if let Some(fp) = fields.get("fingerprint") {
            if !fp.trim().is_empty() && !is_placeholder(fp) && !fingerprint_ok(fp) {
                out.push(issue("warning", "oci.fingerprint_format",
                    format!("oci.profiles.{name}.fingerprint"),
                    "fingerprint is not 16 colon-separated hex bytes"));
            }
        }
        if let Some(r) = fields.get("region") {
            if !r.trim().is_empty() && !region_ok(r) {
                out.push(issue("warning", "oci.region_format",
                    format!("oci.profiles.{name}.region"),
                    "region does not look like e.g. ap-singapore-1"));
            }
        }
        for (k, prefix) in [("user", "ocid1.user."), ("tenancy", "ocid1.tenancy.")] {
            if let Some(v) = fields.get(k) {
                if !v.trim().is_empty() && !is_placeholder(v) && !v.trim().starts_with(prefix) {
                    out.push(issue("warning", "oci.ocid_format",
                        format!("oci.profiles.{name}.{k}"), "value does not start with the expected OCID prefix"));
                }
            }
        }
        if let Some(kf) = fields.get("key_file") {
            let t = kf.trim();
            if !t.is_empty() && !t.ends_with(".pem") {
                out.push(issue("warning", "oci.key_file_format",
                    format!("oci.profiles.{name}.key_file"), "key_file does not end with .pem"));
            }
        }
    }
    // cloudflare: optional, but half-filled is suspicious
    let (has_email, has_key) = (
        cfg.cloudflare.contains_key("email"),
        cfg.cloudflare.contains_key("key"),
    );
    if has_email ^ has_key {
        out.push(issue("warning", "cloudflare.half_filled", "cloudflare".into(),
                       "only one of cf_email / cf_account_key is set"));
    }
    if let Some(e) = cfg.cloudflare.get("email") {
        if !e.contains('@') {
            out.push(issue("warning", "cloudflare.email_format",
                           "cloudflare.email".into(), "email has no @"));
        }
        if is_placeholder(e) {
            out.push(issue("warning", "cloudflare.placeholder_value",
                           "cloudflare.email".into(), "value looks like the example placeholder"));
        }
    }
    if let Some(k) = cfg.cloudflare.get("key") {
        if is_placeholder(k) {
            out.push(issue("warning", "cloudflare.placeholder_value",
                           "cloudflare.key".into(), "value looks like the example placeholder"));
        }
    }
    // bark
    let enabled = matches!(cfg.bark.get("enabled"), Some(BarkValue::Bool(true)));
    if enabled {
        for req in ["url", "key"] {
            if !cfg.bark.contains_key(req) {
                out.push(issue("error", "bark.missing_required",
                    format!("bark.{req}"), "bark enabled but required field missing"));
            }
        }
    }
    if let Some(BarkValue::Str(url)) = cfg.bark.get("url") {
        if !url.starts_with("https://") {
            out.push(issue("warning", "bark.url_format", "bark.url".into(),
                           "bark url is not https"));
        }
        if is_placeholder(url) {
            out.push(issue("warning", "bark.placeholder_value", "bark.url".into(),
                           "value looks like the example placeholder"));
        }
    }
    if let Some(BarkValue::Str(k)) = cfg.bark.get("key") {
        if is_placeholder(k) {
            out.push(issue("warning", "bark.placeholder_value", "bark.key".into(),
                           "value looks like the example placeholder"));
        }
    }
    if let Some(BarkValue::Str(_)) = cfg.bark.get("chat_id") {
        out.push(issue("warning", "bark.chat_id_format", "bark.chat_id".into(),
                       "chat_id is not an integer (inline comment after the number?)"));
    }
    // reserved blocks: solusvm profiles need key/hash per template
    for (name, fields) in &cfg.solusvm.profiles {
        for req in ["key", "hash"] {
            if fields.get(req).map(|v| v.trim().is_empty()).unwrap_or(true) {
                out.push(issue("warning", "solusvm.missing_required",
                    format!("solusvm.profiles.{name}.{req}"),
                    "solusvm profile missing key/hash"));
            }
        }
    }
    for k in cfg.ssh.values.keys() {
        let v = &cfg.ssh.values[k];
        if !v.is_empty() && !v.contains(':') {
            out.push(issue("warning", "ssh.value_format",
                format!("ssh.values.{k}"), "ssh value has no user:secret colon"));
        }
    }
    out
}

// ---------- JSON wire format (schema v1) ----------

fn map_json(m: &Map) -> Json {
    Json::Obj(m.iter().map(|(k, v)| (k.clone(), Json::Str(v.clone()))).collect())
}
fn profiles_json(p: &Profiles) -> Json {
    Json::Obj(p.iter().map(|(k, v)| (k.clone(), map_json(v))).collect())
}
fn reserved_json(r: &Reserved) -> Json {
    let mut m = BTreeMap::new();
    m.insert("profiles".into(), profiles_json(&r.profiles));
    m.insert("values".into(), map_json(&r.values));
    Json::Obj(m)
}

pub fn config_json(cfg: &Config) -> Json {
    let mut bark = BTreeMap::new();
    for (k, v) in &cfg.bark {
        bark.insert(k.clone(), match v {
            BarkValue::Str(s) => Json::Str(s.clone()),
            BarkValue::Bool(b) => Json::Bool(*b),
            BarkValue::Int(n) => Json::Num(*n as f64),
        });
    }
    let mut oci = BTreeMap::new();
    oci.insert("profiles".into(), profiles_json(&cfg.oci_profiles));
    let mut root = BTreeMap::new();
    root.insert("oci".into(), Json::Obj(oci));
    root.insert("cloudflare".into(), map_json(&cfg.cloudflare));
    root.insert("bark".into(), Json::Obj(bark));
    root.insert("azure".into(), reserved_json(&cfg.azure));
    root.insert("ssh".into(), reserved_json(&cfg.ssh));
    root.insert("solusvm".into(), reserved_json(&cfg.solusvm));
    Json::Obj(root)
}

pub fn error_json(msg: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(msg.to_string()));
    Json::Obj(m)
}

pub fn run(input: &str) -> Result<String, String> {
    let req = json::parse(input).map_err(|e| format!("bad json: {e}"))?;
    match req.get("schema_version").and_then(Json::as_f64) {
        Some(1.0) => {}
        _ => return Err("schema_version must be 1".into()),
    }
    let text = req
        .get("config_text")
        .and_then(Json::as_str)
        .ok_or("config_text (string) is required")?;
    let cfg = parse(text);
    let issues = validate(&cfg);
    let valid = !issues.iter().any(|i| i.severity == "error");
    let issues_json: Vec<Json> = issues
        .iter()
        .map(|i| {
            let mut m = BTreeMap::new();
            m.insert("severity".into(), Json::Str(i.severity.into()));
            m.insert("code".into(), Json::Str(i.code.into()));
            m.insert("path".into(), Json::Str(i.path.clone()));
            m.insert("message".into(), Json::Str(i.message.clone()));
            Json::Obj(m)
        })
        .collect();
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(1.0));
    root.insert("ok".into(), Json::Bool(true));
    root.insert("valid".into(), Json::Bool(valid));
    root.insert("config".into(), config_json(&cfg));
    root.insert("issues".into(), Json::Arr(issues_json));
    Ok(json::to_string(&Json::Obj(root)))
}
