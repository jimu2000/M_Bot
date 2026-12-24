//! Pure parsing logic mirroring spec v3.9 `tgbot/os_version.py`
//! (`parse_os_version`, `_short_distro_name`) and
//! `tgbot/cpu_model.py` (`parse_cpu_model`). Cache/SSH/file IO from
//! those modules is deliberately NOT ported: no execution wiring,
//! no deployment, no network or system calls.
//!
//! Python-semantics notes: falsy `text` -> null; truthy non-string
//! `text` goes through `str(text)` like the spec. Version digits are
//! ASCII here (Python `re \d` also matches Unicode decimal digits);
//! line splitting is `\n`/`\r\n` (Python `splitlines` splits on more
//! boundaries). Both differences only affect inputs the real
//! detection commands never produce.

use crate::json::{obj, Json};
use std::collections::HashMap;

const UNKNOWN_MAX_LEN: usize = 40;
const DEBIAN_MARKER: &str = "---DEBIAN_VERSION---";

fn truncate_chars(s: &str, max: usize) -> String {
    s.chars().take(max).collect()
}

/// Python `value.strip().strip('"').strip("'")`.
fn strip_quotes(s: &str) -> &str {
    s.trim().trim_matches('"').trim_matches('\'')
}

/// `^\d+(\.\d+)*$` with ASCII digits.
fn is_dotted_numeric(s: &str) -> bool {
    !s.is_empty()
        && s.split('.')
            .all(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_digit()))
}

/// `^(\d+(?:\.\d+)*)` numeric head, if any.
fn numeric_head(s: &str) -> Option<String> {
    let mut end = 0;
    let bytes = s.as_bytes();
    while end < bytes.len() && bytes[end].is_ascii_digit() {
        end += 1;
    }
    if end == 0 {
        return None;
    }
    loop {
        // ".digits" group; a bare trailing dot is not consumed.
        if end < bytes.len() && bytes[end] == b'.' {
            let mut j = end + 1;
            while j < bytes.len() && bytes[j].is_ascii_digit() {
                j += 1;
            }
            if j > end + 1 {
                end = j;
                continue;
            }
        }
        break;
    }
    Some(s[..end].to_string())
}

/// Mirror of `_short_distro_name(name, distro_id)`; the spec ignores
/// `distro_id`, kept in the signature for parity.
pub fn short_distro_name(name: Option<&str>, _distro_id: &str) -> Option<String> {
    let name = name?;
    if name.is_empty() {
        return None;
    }
    let name = strip_quotes(name);
    if name.is_empty() {
        return None;
    }
    let lowered = name.to_lowercase();
    for (needle, short) in [
        ("debian", "Debian"),
        ("ubuntu", "Ubuntu"),
        ("oracle", "Oracle Linux"),
        ("rocky", "Rocky Linux"),
        ("almalinux", "AlmaLinux"),
        ("centos", "CentOS"),
        ("fedora", "Fedora"),
        ("alpine", "Alpine"),
        ("arch", "Arch Linux"),
        ("opensuse", "openSUSE"),
    ] {
        if lowered.contains(needle) {
            return Some(short.to_string());
        }
    }
    name.split_whitespace().next().map(str::to_string)
}

/// Mirror of `parse_os_version(text)`.
pub fn parse_os_version(text: Option<&Json>) -> Option<String> {
    let text = text?;
    if !text.truthy() {
        return None;
    }
    let text = text.py_str();
    let (head, debian_version) = match text.split_once(DEBIAN_MARKER) {
        Some((head, tail)) => {
            let first = tail
                .trim()
                .lines()
                .next()
                .map(|line| line.trim().to_string())
                .filter(|v| is_dotted_numeric(v));
            (head.to_string(), first)
        }
        None => (text, None),
    };
    let mut fields: HashMap<String, String> = HashMap::new();
    for line in head.lines() {
        let line = line.trim();
        if let Some((key, value)) = line.split_once('=') {
            fields.insert(
                key.trim().to_string(),
                strip_quotes(value.trim()).to_string(),
            );
        }
    }
    let get = |key: &str| fields.get(key).filter(|v| !v.is_empty());
    let name = get("NAME").or_else(|| get("PRETTY_NAME"));
    let distro_id = fields
        .get("ID")
        .map(|v| v.to_lowercase())
        .unwrap_or_default();
    let short = short_distro_name(name.map(String::as_str), &distro_id)?;
    let version = if distro_id == "debian" || short == "Debian" {
        debian_version.or_else(|| get("VERSION_ID").cloned())
    } else {
        get("VERSION_ID").cloned()
    };
    let version = version.and_then(|v| {
        let v = v.trim();
        if is_dotted_numeric(v) {
            Some(v.to_string())
        } else {
            numeric_head(v)
        }
    });
    match version {
        Some(version) => Some(truncate_chars(
            &format!("{short} {version}"),
            UNKNOWN_MAX_LEN,
        )),
        None => {
            let pretty = get("PRETTY_NAME")?;
            let pretty = strip_quotes(pretty);
            if pretty.is_empty() {
                return None;
            }
            let collapsed = pretty.split_whitespace().collect::<Vec<_>>().join(" ");
            // `re.sub(r"\s*\([^)]*\)\s*$", "", pretty)`
            let stripped = strip_trailing_paren(&collapsed);
            let out = truncate_chars(stripped, UNKNOWN_MAX_LEN);
            if out.is_empty() {
                None
            } else {
                Some(out)
            }
        }
    }
}

/// Remove a trailing `(...)` group plus surrounding whitespace,
/// mirroring `\s*\([^)]*\)\s*$` (last `(` whose group closes at end).
fn strip_trailing_paren(s: &str) -> &str {
    let trimmed = s.trim_end();
    if !trimmed.ends_with(')') {
        return s;
    }
    // Find the '(' that opens the final group: scan from the end,
    // the group content must contain no ')' (regex [^)]*).
    let inner = &trimmed[..trimmed.len() - 1];
    if let Some(open) = inner.rfind('(') {
        if !inner[open + 1..].contains(')') {
            return trimmed[..open].trim_end();
        }
    }
    s
}

/// Mirror of `parse_cpu_model(text)`.
pub fn parse_cpu_model(text: Option<&Json>) -> Option<String> {
    let text = text?;
    if !text.truthy() {
        return None;
    }
    let text = text.py_str();
    let mut value = None;
    for line in text.lines() {
        if let Some((_, rest)) = line.split_once(':') {
            let rest = rest.trim();
            if !rest.is_empty() {
                value = Some(rest.to_string());
                break;
            }
        }
    }
    let value = value?;
    let value = value.replace("(R)", "").replace("(r)", "");
    let tokens: Vec<&str> = value.split_whitespace().collect();
    if tokens.is_empty() {
        return None;
    }
    let joined = tokens.join(" ");
    if tokens.len() >= 3 && tokens[..2] == ["AMD", "EPYC"] {
        return Some(tokens[..3].join(" "));
    }
    if tokens.len() >= 2 && tokens[0] == "Ampere" {
        return Some(tokens[..2].join(" "));
    }
    if tokens.len() >= 4 && tokens[0] == "Intel" {
        return Some(tokens[..4].join(" "));
    }
    if joined == "Neoverse-N1" {
        return Some("Ampere Altra".to_string());
    }
    Some(truncate_chars(&joined, UNKNOWN_MAX_LEN))
}

fn opt_json(v: Option<String>) -> Json {
    match v {
        Some(s) => Json::Str(s),
        None => Json::Null,
    }
}

pub fn op_parse_os_version(req: &Json) -> Json {
    obj(vec![("os_version", opt_json(parse_os_version(req.get("text"))))])
}

pub fn op_parse_cpu_model(req: &Json) -> Json {
    obj(vec![("cpu_model", opt_json(parse_cpu_model(req.get("text"))))])
}

pub fn op_short_distro_name(req: &Json) -> Json {
    let name = match req.get("name") {
        Some(Json::Str(s)) => Some(s.as_str()),
        _ => None,
    };
    let distro_id = match req.get("distro_id") {
        Some(Json::Str(s)) => s.as_str(),
        _ => "",
    };
    obj(vec![(
        "short_name",
        opt_json(short_distro_name(name, distro_id)),
    )])
}

/// Combined convenience op (no single spec function; defined by the
/// Python reference): parse both detection outputs in one request.
pub fn op_parse_host_info(req: &Json) -> Json {
    obj(vec![
        ("os_version", opt_json(parse_os_version(req.get("os_text")))),
        ("cpu_model", opt_json(parse_cpu_model(req.get("cpu_text")))),
    ])
}

/// Mirror cpu_error_labels(error) -> (zh, en) (tgbot/cpu_model.py).
pub fn cpu_error_labels(error: Option<&str>) -> (Option<String>, Option<String>) {
    match error {
        None | Some("") => (None, None),
        Some(e) => (
            Some(format!("CPU 型号：检测失败（{e}）")),
            Some(format!("CPU model: detection failed ({e})")),
        ),
    }
}

pub fn op_cpu_error_labels(req: &Json) -> Json {
    let error = match req.get("error") {
        Some(Json::Str(s)) => Some(s.as_str()),
        _ => None,
    };
    let (zh, en) = cpu_error_labels(error);
    obj(vec![("zh", opt_json(zh)), ("en", opt_json(en))])
}
