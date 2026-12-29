//! Pure OCI read-only call preparation/parsing, mirroring
//! python/oci_readonly_reference.py exactly (differential-tested).
//! No private key, no signing, no network: Python signs and sends.

use crate::json::{obj, parse, Json};

const SECRET_MARKERS: [&str; 7] = [
    "PRIVATE KEY",
    "BEGIN RSA",
    "BEGIN OPENSSH",
    "BEGIN EC",
    "ssh-rsa AAAA",
    "api_key",
    "apikey",
];

fn has_secret(v: &Json) -> bool {
    match v {
        Json::Str(s) => SECRET_MARKERS.iter().any(|m| s.contains(m)),
        Json::Arr(items) => items.iter().any(has_secret),
        Json::Obj(pairs) => pairs.iter().any(|(k, val)| {
            SECRET_MARKERS.iter().any(|m| k.contains(m)) || has_secret(val)
        }),
        _ => false,
    }
}

fn get_str<'a>(inp: &'a Json, key: &str) -> Option<&'a str> {
    match inp.get(key) {
        Some(Json::Str(s)) => Some(s),
        _ => None,
    }
}

fn base(op: &str) -> Vec<(&'static str, Json)> {
    vec![
        ("ok", Json::Bool(true)),
        ("op", Json::Str(op.to_string())),
        ("valid", Json::Bool(false)),
        ("error", Json::Str(String::new())),
    ]
}

fn finish(mut fields: Vec<(&'static str, Json)>, valid: bool, error: &str) -> Json {
    for (k, v) in fields.iter_mut() {
        if *k == "valid" {
            *v = Json::Bool(valid);
        }
        if *k == "error" {
            *v = Json::Str(error.to_string());
        }
    }
    obj(fields)
}

fn is_unreserved(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~')
}

fn pct_encode(text: &str, allow_slash: bool) -> String {
    let mut out = String::new();
    for &b in text.as_bytes() {
        if is_unreserved(b) || (allow_slash && b == b'/') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

fn encode_path(path: &str) -> String {
    let bytes = path.as_bytes();
    let mut out = String::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%'
            && i + 3 <= bytes.len()
            && bytes[i + 1].is_ascii_hexdigit()
            && bytes[i + 2].is_ascii_hexdigit()
        {
            out.push('%');
            out.push((bytes[i + 1] as char).to_ascii_uppercase());
            out.push((bytes[i + 2] as char).to_ascii_uppercase());
            i += 3;
            continue;
        }
        // encode one char (UTF-8 aware via char_indices on the tail)
        let ch_len = path[i..].chars().next().map(|c| c.len_utf8()).unwrap_or(1);
        out.push_str(&pct_encode(&path[i..i + ch_len], true));
        i += ch_len;
    }
    out
}

fn valid_region(region: &str) -> bool {
    // ^[a-z]{2,}-[a-z]+(-[a-z]+)?-[0-9]$
    let parts: Vec<&str> = region.split('-').collect();
    if parts.len() != 3 && parts.len() != 4 {
        return false;
    }
    let alpha = |s: &str, min: usize| {
        s.len() >= min && s.bytes().all(|b| b.is_ascii_lowercase())
    };
    alpha(parts[0], 2)
        && parts[1..parts.len() - 1].iter().all(|p| alpha(p, 1))
        && parts[parts.len() - 1].len() == 1
        && parts[parts.len() - 1].bytes().all(|b| b.is_ascii_digit())
}

pub fn build_request(inp: &Json) -> Json {
    let mut r = base("build_request");
    r.extend([
        ("host", Json::Str(String::new())),
        ("url_path", Json::Str(String::new())),
        ("canonical_query", Json::Str(String::new())),
        ("request_target", Json::Str(String::new())),
    ]);
    if has_secret(inp) {
        return finish(r, false, "secret_material_rejected");
    }
    let prefix = match get_str(inp, "service") {
        Some("compute") | Some("networking") => "iaas",
        Some("identity") => "identity",
        Some("limits") => "limits",
        Some("objectstorage") => "objectstorage",
        Some("usage") => "usageapi",
        _ => return finish(r, false, "unknown_service"),
    };
    let region = match get_str(inp, "region") {
        Some(s) if valid_region(s) => s,
        _ => return finish(r, false, "invalid_region"),
    };
    match get_str(inp, "method") {
        Some("GET") | Some("HEAD") => {}
        _ => return finish(r, false, "method_not_readonly"),
    }
    let path = match get_str(inp, "path") {
        Some(p)
            if p.starts_with('/')
                && !p.contains("//")
                && !p.split('/').any(|seg| seg == "..")
                && !p.contains('\\')
                && !p.contains('?')
                && !p.contains('#')
                && p.chars().all(|c| (c as u32) >= 0x21 && (c as u32) != 0x7F) =>
        {
            p
        }
        _ => return finish(r, false, "invalid_path"),
    };
    let query_pairs: Vec<(String, String)> = match inp.get("query") {
        None => Vec::new(),
        Some(Json::Obj(pairs)) => {
            let mut out = Vec::new();
            for (k, v) in pairs {
                match v {
                    Json::Str(s) => out.push((k.clone(), s.clone())),
                    _ => return finish(r, false, "invalid_query"),
                }
            }
            out
        }
        Some(_) => return finish(r, false, "invalid_query"),
    };
    // last value wins per key, keys sorted ASCII (Python dict + sorted)
    let mut keys: Vec<&str> = query_pairs.iter().map(|(k, _)| k.as_str()).collect();
    keys.sort();
    keys.dedup();
    let canonical_query = keys
        .iter()
        .map(|k| {
            let v = query_pairs
                .iter()
                .rev()
                .find(|(qk, _)| qk == k)
                .map(|(_, v)| v.as_str())
                .unwrap_or("");
            format!("{}={}", pct_encode(k, false), pct_encode(v, false))
        })
        .collect::<Vec<_>>()
        .join("&");
    let host = format!("{prefix}.{region}.oraclecloud.com");
    let url_path = encode_path(path);
    let request_target = if canonical_query.is_empty() {
        url_path.clone()
    } else {
        format!("{url_path}?{canonical_query}")
    };
    for (k, v) in r.iter_mut() {
        match *k {
            "host" => *v = Json::Str(host.clone()),
            "url_path" => *v = Json::Str(url_path.clone()),
            "canonical_query" => *v = Json::Str(canonical_query.clone()),
            "request_target" => *v = Json::Str(request_target.clone()),
            _ => {}
        }
    }
    finish(r, true, "")
}

fn valid_fingerprint(fp: &str) -> bool {
    let parts: Vec<&str> = fp.split(':').collect();
    parts.len() == 16
        && parts
            .iter()
            .all(|p| p.len() == 2 && p.bytes().all(|b| b.is_ascii_hexdigit()))
}

fn valid_id(s: &str) -> bool {
    !s.is_empty()
        && s.bytes().next().map(|b| b.is_ascii_alphanumeric()).unwrap_or(false)
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

fn valid_host(host: &str) -> bool {
    host.ends_with(".oraclecloud.com")
        && host.len() > ".oraclecloud.com".len()
        && host
            .bytes()
            .next()
            .map(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
            .unwrap_or(false)
        && host.bytes().all(|b| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'.' || b == b'-'
        })
}

fn valid_date(date: &str) -> bool {
    // Mon, 02 Jan 2026 03:04:05 GMT  (fixed width 29)
    let b = date.as_bytes();
    if b.len() != 29 {
        return false;
    }
    let weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    let months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
        "Nov", "Dec",
    ];
    weekdays.contains(&&date[0..3])
        && &date[3..5] == ", "
        && b[5].is_ascii_digit()
        && b[6].is_ascii_digit()
        && b[7] == b' '
        && months.contains(&&date[8..11])
        && b[11] == b' '
        && b[12..16].iter().all(|c| c.is_ascii_digit())
        && b[16] == b' '
        && b[17].is_ascii_digit()
        && b[18].is_ascii_digit()
        && b[19] == b':'
        && b[20].is_ascii_digit()
        && b[21].is_ascii_digit()
        && b[22] == b':'
        && b[23].is_ascii_digit()
        && b[24].is_ascii_digit()
        && &date[25..29] == " GMT"
}

fn no_controls(s: &str) -> bool {
    s.chars().all(|c| (c as u32) >= 0x21 && (c as u32) != 0x7F)
}

pub fn signing_material(inp: &Json) -> Json {
    let mut r = base("signing_material");
    r.extend([
        ("key_id", Json::Str(String::new())),
        ("headers", Json::Str(String::new())),
        ("signing_string", Json::Str(String::new())),
    ]);
    if has_secret(inp) {
        return finish(r, false, "secret_material_rejected");
    }
    let method = match get_str(inp, "method") {
        Some(m @ ("GET" | "HEAD")) => m,
        _ => return finish(r, false, "method_not_readonly"),
    };
    let target = match get_str(inp, "request_target") {
        Some(t) if t.starts_with('/') && no_controls(t) => t,
        _ => return finish(r, false, "invalid_request_target"),
    };
    let host = match get_str(inp, "host") {
        Some(h) if valid_host(h) => h,
        _ => return finish(r, false, "invalid_host"),
    };
    let date = match get_str(inp, "date") {
        Some(d) if valid_date(d) => d,
        _ => return finish(r, false, "invalid_date"),
    };
    let (tenancy, user) = match (get_str(inp, "tenancy_id"), get_str(inp, "user_id")) {
        (Some(t), Some(u)) if valid_id(t) && valid_id(u) => (t, u),
        _ => return finish(r, false, "invalid_key_id_part"),
    };
    let fingerprint = match get_str(inp, "fingerprint") {
        Some(f) if valid_fingerprint(f) => f,
        _ => return finish(r, false, "invalid_fingerprint"),
    };
    let opc_id = match inp.get("opc_request_id") {
        None => "",
        Some(Json::Str(s)) if no_controls(s) => s.as_str(),
        _ => return finish(r, false, "invalid_opc_request_id"),
    };
    let mut headers = "(request-target) host date".to_string();
    let mut lines = vec![
        format!("(request-target): {} {}", method.to_lowercase(), target),
        format!("host: {host}"),
        format!("date: {date}"),
    ];
    if !opc_id.is_empty() {
        headers.push_str(" opc-request-id");
        lines.push(format!("opc-request-id: {opc_id}"));
    }
    for (k, v) in r.iter_mut() {
        match *k {
            "key_id" => *v = Json::Str(format!("{tenancy}/{user}/{fingerprint}")),
            "headers" => *v = Json::Str(headers.clone()),
            "signing_string" => *v = Json::Str(lines.join("\n")),
            _ => {}
        }
    }
    finish(r, true, "")
}

const ERROR_PATTERNS: [(&str, &str); 12] = [
    ("Out of host capacity", "capacity"),
    ("OutOfCapacity", "capacity"),
    ("TooManyRequests", "rate_limit"),
    ("LimitExceeded", "quota"),
    ("QuotaExceeded", "quota"),
    ("service limits", "quota"),
    ("NotAuthorizedOrNotFound", "not_found"),
    ("NotAuthenticated", "auth"),
    ("NotAuthorized", "auth"),
    ("NotFound", "not_found"),
    // Bare numerics last: opc-request-id hex can contain "429".
    ("429", "rate_limit"),
    ("404", "not_found"),
];

pub fn parse_response(inp: &Json) -> Json {
    let mut r = base("parse_response");
    r.extend([
        ("category", Json::Str("error".to_string())),
        ("retryable", Json::Bool(false)),
        ("request_id", Json::Str(String::new())),
        ("next_page", Json::Str(String::new())),
        ("item_count", Json::Int(-1)),
        ("error_code", Json::Str(String::new())),
    ]);
    let status = match inp.get("status") {
        Some(Json::Int(s)) if *s == 0 || (100..=599).contains(s) => *s,
        _ => return finish(r, false, "invalid_status"),
    };
    let mut request_id = String::new();
    let mut next_page = String::new();
    match inp.get("headers") {
        None => {}
        Some(Json::Obj(pairs)) => {
            for (k, v) in pairs {
                match v {
                    Json::Str(s) => match k.to_lowercase().as_str() {
                        "opc-request-id" => request_id = s.clone(),
                        "opc-next-page" => next_page = s.clone(),
                        _ => {}
                    },
                    _ => return finish(r, false, "invalid_headers"),
                }
            }
        }
        Some(_) => return finish(r, false, "invalid_headers"),
    }
    let body = match inp.get("body") {
        None => "",
        Some(Json::Str(s)) => s.as_str(),
        Some(_) => return finish(r, false, "invalid_body"),
    };
    let doc = if body.trim().is_empty() {
        None
    } else {
        parse(body.trim()).ok()
    };
    let item_count: i64 = match &doc {
        Some(Json::Arr(items)) => items.len() as i64,
        Some(d) => match d.get("items") {
            Some(Json::Arr(items)) => items.len() as i64,
            _ => -1,
        },
        None => -1,
    };
    let (mut category, mut retryable, mut error_code) =
        ("error".to_string(), false, String::new());
    if (200..=299).contains(&status) {
        category = "ok".to_string();
    } else {
        let (mut code, mut message) = (String::new(), String::new());
        if let Some(d) = &doc {
            if let Some(Json::Str(s)) = d.get("code") {
                code = s.clone();
            }
            if let Some(Json::Str(s)) = d.get("message") {
                message = s.clone();
            }
        }
        if code.is_empty() && message.is_empty() && !body.trim().is_empty() && doc.is_none() {
            message = body.to_string();
        }
        if !code.is_empty()
            && code
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
        {
            error_code = code.clone();
        }
        let mut parts: Vec<&str> = Vec::new();
        if !code.is_empty() {
            parts.push(&code);
        }
        if !message.is_empty() {
            parts.push(&message);
        }
        let status_s = status.to_string();
        if status != 0 {
            parts.push(&status_s);
        }
        let text = parts.join(" ");
        for (pattern, cat) in ERROR_PATTERNS {
            if text.contains(pattern) {
                category = cat.to_string();
                break;
            }
        }
        retryable = category == "capacity"
            || category == "rate_limit"
            || (category == "error" && (500..=599).contains(&status));
    }
    for (k, v) in r.iter_mut() {
        match *k {
            "category" => *v = Json::Str(category.clone()),
            "retryable" => *v = Json::Bool(retryable),
            "request_id" => *v = Json::Str(request_id.clone()),
            "next_page" => *v = Json::Str(next_page.clone()),
            "item_count" => *v = Json::Int(item_count),
            "error_code" => *v = Json::Str(error_code.clone()),
            _ => {}
        }
    }
    finish(r, true, "")
}

pub fn pagination_decision(inp: &Json) -> Json {
    let mut r = base("pagination_decision");
    r.extend([
        ("action", Json::Str("stop".to_string())),
        ("reason", Json::Str(String::new())),
    ]);
    let next_page = match inp.get("next_page") {
        None => Some(""),
        Some(Json::Str(s)) => Some(s.as_str()),
        Some(_) => None,
    };
    let page = match inp.get("page") {
        Some(Json::Int(p)) => Some(*p),
        _ => None,
    };
    let max_pages = match inp.get("max_pages") {
        Some(Json::Int(m)) => Some(*m),
        _ => None,
    };
    let seen: Option<Vec<&str>> = match inp.get("seen_tokens") {
        None => Some(Vec::new()),
        Some(Json::Arr(items)) => {
            let mut out = Vec::new();
            let mut ok = true;
            for item in items {
                match item {
                    Json::Str(s) => out.push(s.as_str()),
                    _ => ok = false,
                }
            }
            if ok {
                Some(out)
            } else {
                None
            }
        }
        Some(_) => None,
    };
    let (next_page, page, max_pages, seen) = match (next_page, page, max_pages, seen) {
        (Some(n), Some(p), Some(m), Some(s)) if p >= 1 && m >= 1 => (n, p, m, s),
        _ => {
            for (k, v) in r.iter_mut() {
                if *k == "reason" {
                    *v = Json::Str("invalid_input".to_string());
                }
            }
            return finish(r, false, "invalid_pagination_input");
        }
    };
    let (action, reason) = if next_page.is_empty() {
        ("stop", "no_next_page")
    } else if seen.contains(&next_page) {
        ("stop", "token_loop")
    } else if page >= max_pages {
        ("stop", "max_pages_reached")
    } else {
        ("continue", "has_next_page")
    };
    for (k, v) in r.iter_mut() {
        match *k {
            "action" => *v = Json::Str(action.to_string()),
            "reason" => *v = Json::Str(reason.to_string()),
            _ => {}
        }
    }
    finish(r, true, "")
}
