// Batch116 pure logic core: clouds/cloudflare (VERSION 3.56, zh).
// JSON stdin/stdout, schema_version=1. No network/file/env/system time.
use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";
const API_BASE: &str = "https://api.cloudflare.com/client/v4";
const TIMEOUT: i64 = 30;
const PER_PAGE: i64 = 50;
const SSL_TIMEOUT: i64 = 10;
const RECORD_TYPES: [&str; 8] = ["A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA"];
const NOT_FOUND_CODES: [i64; 4] = [7000, 7003, 7007, 7008];
const PATH_WHITELIST: [&str; 4] = [
    "zones",
    "zones/{zone_id}",
    "zones/{zone_id}/dns_records",
    "zones/{zone_id}/dns_records/{record_id}",
];

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
        Some(Value::Bool(true)) => true,
    }
}
fn get<'a>(inp: &'a Map<String, Value>, k: &str) -> Option<&'a Value> {
    inp.get(k)
}
fn s(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(x)) => x.clone(),
        _ => String::new(),
    }
}
fn strip(v: Option<&Value>) -> String {
    s(v).trim().to_string()
}
fn num(v: Option<&Value>) -> Option<Value> {
    let f = match v {
        Some(Value::Number(n)) => n.as_f64()?,
        Some(Value::String(x)) => {
            let t = x.trim();
            if t.is_empty() || t.contains('_') {
                return None;
            }
            t.parse::<f64>().ok()?
        }
        _ => return None,
    };
    if !f.is_finite() {
        return None;
    }
    if f == f.trunc() && f.abs() < 9.007_199_254_740_992e15 {
        Some(json!(f as i64))
    } else {
        Some(json!(f))
    }
}
fn integer(v: Option<&Value>) -> Option<i64> {
    match num(v) {
        Some(Value::Number(n)) => n.as_i64(),
        _ => None,
    }
}
fn err_obj(message: &str, kind: &str, retry: Value) -> Value {
    json!({"message": message, "kind": if kind.is_empty() { "api" } else { kind },
           "retry_after": retry})
}
fn cf_fail(message: &str, kind: &str, calls: Value) -> Value {
    json!({"ok": false, "error": err_obj(message, kind, Value::Null), "calls": calls})
}
fn value_fail(message: &str, calls: Value) -> Value {
    json!({"ok": false, "error_type": "ValueError", "message": message, "calls": calls})
}
fn valid_id(v: Option<&Value>) -> bool {
    match v {
        Some(Value::String(x)) => {
            x.chars().count() == 32
                && x.chars().all(|c| c.is_ascii_digit() || ('a'..='f').contains(&c))
        }
        _ => false,
    }
}
fn check_path(v: Option<&Value>) -> Option<String> {
    let raw = match v {
        Some(Value::String(x)) => x.trim().to_string(),
        _ => return None,
    };
    let p = raw.strip_prefix('/').unwrap_or(&raw).to_string();
    if p.is_empty()
        || p.chars().any(|c| matches!(c, '?' | '#' | '\\' | ' ' | '\t' | '\r' | '\n'))
    {
        return None;
    }
    let parts: Vec<&str> = p.split('/').collect();
    if parts.iter().any(|x| x.is_empty()) || parts[0] != "zones" {
        return None;
    }
    let id_ok = |x: &str| valid_id(Some(&Value::String(x.to_string())));
    match parts.len() {
        1 => Some(p),
        2 if id_ok(parts[1]) => Some(p),
        3 if id_ok(parts[1]) && parts[2] == "dns_records" => Some(p),
        4 if id_ok(parts[1]) && parts[2] == "dns_records" && id_ok(parts[3]) => Some(p),
        _ => None,
    }
}
fn zone_map(z: Option<&Value>) -> Value {
    let empty = Map::new();
    let o = match z {
        Some(Value::Object(m)) => m,
        _ => &empty,
    };
    let ns = match o.get("name_servers") {
        Some(Value::Array(a)) => Value::Array(a.clone()),
        _ => json!([]),
    };
    json!({"id": s(o.get("id")), "name": s(o.get("name")), "status": s(o.get("status")),
           "paused": truthy(o.get("paused")), "name_servers": ns})
}
fn record_map(r: Option<&Value>) -> Value {
    let empty = Map::new();
    let o = match r {
        Some(Value::Object(m)) => m,
        _ => &empty,
    };
    json!({"id": s(o.get("id")), "type": s(o.get("type")), "name": s(o.get("name")),
           "content": s(o.get("content")), "proxied": truthy(o.get("proxied")),
           "ttl": integer(o.get("ttl")).unwrap_or(1), "zone_id": s(o.get("zone_id")),
           "created_on": s(o.get("created_on"))})
}
fn unwrap_result(v: Option<&Value>) -> Option<Value> {
    match v {
        Some(Value::Object(o)) if o.contains_key("result") => o.get("result").cloned(),
        other => other.cloned(),
    }
}
fn error_from_input(inp: &Map<String, Value>, calls: Value) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    let message = strip(get(inp, "error"));
    if stage == "http" || stage == "network" {
        return Some(cf_fail(
            if message.is_empty() { "network error" } else { &message },
            "network",
            calls,
        ));
    }
    if stage == "ssl" {
        return Some(cf_fail(
            if message.is_empty() { "SSL error" } else { &message },
            "network",
            calls,
        ));
    }
    if !message.is_empty() {
        let kind = s(get(inp, "error_kind"));
        return Some(cf_fail(
            &message,
            if kind.is_empty() { "api" } else { &kind },
            calls,
        ));
    }
    None
}
fn fields_check(
    rtype: Option<&Value>,
    name: Option<&Value>,
    content: Option<&Value>,
) -> Result<Value, String> {
    let t = strip(rtype).to_uppercase();
    if !RECORD_TYPES.contains(&t.as_str()) {
        let mut sorted = RECORD_TYPES.to_vec();
        sorted.sort();
        return Err(format!(
            "unsupported record type; allowed: {}",
            sorted.join(", ")
        ));
    }
    let n = strip(name);
    if n.is_empty() {
        return Err("name is required".into());
    }
    let c = strip(content);
    if c.is_empty() {
        return Err("content is required".into());
    }
    Ok(json!({"type": t, "name": n, "content": c}))
}
fn ttl_check(v: Option<&Value>) -> Option<i64> {
    match v {
        None | Some(Value::Null) => Some(1),
        other => match integer(other) {
            Some(t) if t > 0 => Some(t),
            _ => None,
        },
    }
}
fn presence(inp: &Map<String, Value>, name: &str) -> bool {
    if truthy(get(inp, &format!("{}_present", name))) {
        return true;
    }
    if let Some(Value::Object(env)) = get(inp, "env") {
        return truthy(env.get(&format!("{}_present", name))) || truthy(env.get(name));
    }
    false
}
fn timeout_of(v: Option<&Value>) -> Value {
    match num(v) {
        Some(n) if n.as_f64().map(|f| f > 0.0).unwrap_or(false) => n,
        _ => json!(TIMEOUT),
    }
}
fn client_init(inp: &Map<String, Value>) -> Value {
    let timeout = timeout_of(get(inp, "timeout"));
    let (mode, headers): (Option<&str>, Vec<&str>) = if presence(inp, "token") {
        (Some("bearer"), vec!["Authorization"])
    } else if presence(inp, "key") && presence(inp, "email") {
        (Some("x-auth"), vec!["X-Auth-Key", "X-Auth-Email"])
    } else {
        (None, vec![])
    };
    match mode {
        None => json!({"ok": false,
            "error": err_obj("Cloudflare credentials not configured", "config", Value::Null),
            "auth_mode": null, "headers": [], "timeout": timeout,
            "http_client": null, "lazy": true, "calls": []}),
        Some(m) => json!({"ok": true, "auth_mode": m, "headers": headers,
            "timeout": timeout, "http_client": null, "lazy": true, "calls": []}),
    }
}
fn parse_response(inp: &Map<String, Value>) -> Value {
    let status = integer(get(inp, "status")).unwrap_or(0);
    let empty = Map::new();
    let headers = match get(inp, "headers") {
        Some(Value::Object(m)) => m,
        _ => &empty,
    };
    let payload: Map<String, Value> =
        if s(get(inp, "error_stage")) == "json" {
            Map::new()
        } else {
            match get(inp, "payload") {
                Some(Value::Object(m)) => m.clone(),
                _ => Map::new(),
            }
        };
    let text = s(get(inp, "text"));
    let mut codes: Vec<i64> = Vec::new();
    let mut messages: Vec<String> = Vec::new();
    if let Some(Value::Array(errors)) = payload.get("errors") {
        for e in errors {
            if let Value::Object(o) = e {
                if let Some(c) = integer(o.get("code")) {
                    codes.push(c);
                }
                if let Some(Value::String(m)) = o.get("message") {
                    if !m.is_empty() {
                        messages.push(m.clone());
                    }
                }
            }
        }
    }
    if payload.get("success") == Some(&Value::Bool(true)) && (200..300).contains(&status) {
        let info = match payload.get("result_info") {
            Some(Value::Object(_)) => payload.get("result_info").cloned().unwrap(),
            _ => Value::Null,
        };
        return json!({"ok": true, "status": status,
            "result": payload.get("result").cloned().unwrap_or(Value::Null),
            "result_info": info, "payload": Value::Object(payload), "calls": []});
    }
    let mut retry = Value::Null;
    let kind = if status == 429 {
        let raw = headers
            .get("Retry-After")
            .or_else(|| headers.get("retry-after"));
        retry = num(raw).unwrap_or(Value::Null);
        "rate_limit"
    } else if status == 401 || status == 403 {
        "auth"
    } else if status == 404 || codes.iter().any(|c| NOT_FOUND_CODES.contains(c)) {
        "not_found"
    } else {
        "api"
    };
    let message = if let Some(m) = messages.first() {
        m.clone()
    } else if !text.is_empty() {
        text.chars().take(500).collect()
    } else {
        format!("Cloudflare API error ({})", status)
    };
    json!({"ok": false, "status": status, "error": err_obj(&message, kind, retry),
           "codes": codes, "calls": []})
}
fn record_write(inp: &Map<String, Value>, method: &str, path: &str) -> Value {
    let fields = match fields_check(get(inp, "type"), get(inp, "name"), get(inp, "content")) {
        Ok(f) => f,
        Err(m) => return value_fail(&m, json!([])),
    };
    let ttl = match ttl_check(get(inp, "ttl")) {
        Some(t) => t,
        None => return value_fail("invalid ttl", json!([])),
    };
    let mut body = fields.as_object().cloned().unwrap_or_default();
    body.insert("proxied".into(), json!(truthy(get(inp, "proxied"))));
    body.insert("ttl".into(), json!(ttl));
    let calls = json!([{"call": "request", "method": method, "path": path,
                        "json": Value::Object(body)}]);
    if let Some(f) = error_from_input(inp, calls.clone()) {
        return f;
    }
    let rec = unwrap_result(get(inp, "result"));
    json!({"ok": true, "record": record_map(rec.as_ref()), "calls": calls})
}

// --- addresses / time -------------------------------------------------------
fn parse_ipv4(text: &str) -> Option<Vec<i64>> {
    let parts: Vec<&str> = text.split('.').collect();
    if parts.len() != 4 {
        return None;
    }
    let mut out = Vec::new();
    for part in parts {
        if part.is_empty()
            || part.len() > 3
            || !part.chars().all(|c| c.is_ascii_digit())
            || (part.len() > 1 && part.starts_with('0'))
        {
            return None;
        }
        let v: i64 = part.parse().ok()?;
        if v > 255 {
            return None;
        }
        out.push(v);
    }
    Some(out)
}
fn parse_ipv6(text: &str) -> Option<Vec<i64>> {
    let mut t = text.to_lowercase();
    if t.contains('%') || t.matches("::").count() > 1 {
        return None;
    }
    if t.contains('.') {
        let (head, tail) = t.rsplit_once(':')?;
        let v4 = parse_ipv4(tail)?;
        if head.is_empty() {
            return None;
        }
        t = format!(
            "{}:{:x}:{:x}",
            head,
            (v4[0] << 8) | v4[1],
            (v4[2] << 8) | v4[3]
        );
    }
    let groups: Vec<String> = if t.contains("::") {
        let (left, right) = t.split_once("::")?;
        let lg: Vec<&str> = if left.is_empty() {
            vec![]
        } else {
            left.split(':').collect()
        };
        let rg: Vec<&str> = if right.is_empty() {
            vec![]
        } else {
            right.split(':').collect()
        };
        if lg.len() + rg.len() > 7 {
            return None;
        }
        let mut g: Vec<String> = lg.iter().map(|x| x.to_string()).collect();
        for _ in 0..(8 - lg.len() - rg.len()) {
            g.push("0".into());
        }
        g.extend(rg.iter().map(|x| x.to_string()));
        g
    } else {
        let g: Vec<String> = t.split(':').map(|x| x.to_string()).collect();
        if g.len() != 8 {
            return None;
        }
        g
    };
    let mut out = Vec::new();
    for g in &groups {
        if g.is_empty()
            || g.len() > 4
            || !g.chars().all(|c| c.is_ascii_hexdigit())
        {
            return None;
        }
        out.push(i64::from_str_radix(g, 16).ok()?);
    }
    Some(out)
}
fn ipv4_non_public(o: &[i64]) -> bool {
    let (a, b) = (o[0], o[1]);
    if o == [0, 0, 0, 0] || a == 127 || a == 10 || a == 0 {
        return true;
    }
    if a == 172 && (16..=31).contains(&b) {
        return true;
    }
    if a == 192 && b == 168 {
        return true;
    }
    if a == 169 && b == 254 {
        return true;
    }
    if (224..=239).contains(&a) || a >= 240 {
        return true;
    }
    if a == 192 && b == 0 && (o[2] == 0 || o[2] == 2) {
        return !(o[2] == 0 && (o[3] == 9 || o[3] == 10));
    }
    if a == 198 && b == 51 && o[2] == 100 {
        return true;
    }
    if a == 203 && b == 0 && o[2] == 113 {
        return true;
    }
    if a == 198 && (b == 18 || b == 19) {
        return true;
    }
    false
}
fn ipv6_non_public(g: &[i64]) -> bool {
    if g.iter().all(|x| *x == 0) {
        return true;
    }
    if g[..7] == [0; 7] && g[7] == 1 {
        return true;
    }
    if g[0] & 0xFFC0 == 0xFE80 || g[0] & 0xFE00 == 0xFC00 || g[0] & 0xFF00 == 0xFF00 {
        return true;
    }
    if g[0] == 0x2001 && g[1] == 0x0DB8 {
        return true;
    }
    if g[..4] == [0x0100, 0, 0, 0] {
        return true;
    }
    if g[..5] == [0; 5] && g[5] == 0xFFFF {
        return true;
    }
    if g[0] == 0x2001 && g[1] < 0x0200 && !(1..=31).contains(&g[1]) {
        return true;
    }
    false
}
fn address_non_public(text: &str) -> Option<bool> {
    if let Some(v4) = parse_ipv4(text) {
        return Some(ipv4_non_public(&v4));
    }
    parse_ipv6(text).map(|v6| ipv6_non_public(&v6))
}
fn valid_domain(v: Option<&Value>) -> Option<String> {
    let mut d = strip(v).to_lowercase();
    if d.ends_with('.') {
        d.pop();
    }
    if d.is_empty()
        || d.contains('/')
        || d.contains('@')
        || d.starts_with('-')
        || d.contains(' ')
        || d.contains("..")
    {
        return None;
    }
    for label in d.split('.') {
        if label.is_empty() || label.starts_with('-') || label.ends_with('-') {
            return None;
        }
        if !label
            .chars()
            .all(|c| c.is_ascii() && (c.is_ascii_alphanumeric() || c == '-'))
        {
            return None;
        }
    }
    Some(d)
}
fn extract_addresses(infos: Option<&Value>) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    if let Some(Value::Array(items)) = infos {
        for item in items {
            let addr: Option<String> = match item {
                Value::String(x) => Some(x.clone()),
                Value::Object(o) => match o.get("address").or_else(|| o.get("ip")) {
                    Some(Value::String(x)) => Some(x.clone()),
                    _ => None,
                },
                Value::Array(a) if a.len() >= 5 => match &a[4] {
                    Value::Array(inner) if !inner.is_empty() => match &inner[0] {
                        Value::String(x) => Some(x.clone()),
                        _ => None,
                    },
                    _ => None,
                },
                _ => None,
            };
            if let Some(a) = addr {
                let a = a.trim().to_string();
                if !a.is_empty() && !out.contains(&a) {
                    out.push(a);
                }
            }
        }
    }
    out
}
fn public_addresses(inp: &Map<String, Value>) -> Value {
    let domain = match valid_domain(get(inp, "domain")) {
        Some(d) => d,
        None => return cf_fail("invalid domain", "api", json!([])),
    };
    let infos = get(inp, "infos").or_else(|| get(inp, "addresses"));
    let stage = s(get(inp, "error_stage"));
    let message = strip(get(inp, "error"));
    if stage == "network" || stage == "gaierror" || !message.is_empty() {
        return cf_fail(
            if message.is_empty() {
                "DNS resolution failed"
            } else {
                &message
            },
            "network",
            json!([]),
        );
    }
    let addresses = extract_addresses(infos);
    if addresses.is_empty() {
        return cf_fail("DNS resolution failed", "network", json!([]));
    }
    for addr in &addresses {
        match address_non_public(addr) {
            None | Some(true) => {
                return cf_fail(
                    "domain resolves to a non-public address",
                    "network",
                    json!([]),
                )
            }
            Some(false) => {}
        }
    }
    json!({"ok": true, "domain": domain, "addresses": addresses, "calls": []})
}
fn days_from_civil(y0: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y0 - 1 } else { y0 };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn civil_from_days(z0: i64) -> (i64, i64, i64) {
    let z = z0 + 719468;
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
fn valid_date(y: i64, m: i64, d: i64) -> bool {
    (1..=12).contains(&m) && (1..=31).contains(&d) && civil_from_days(days_from_civil(y, m, d)) == (y, m, d)
}
fn parse_time_value(v: Option<&Value>) -> Option<i64> {
    match v {
        Some(Value::Number(_)) => integer(v),
        Some(Value::String(raw)) => {
            let t = raw.split_whitespace().collect::<Vec<_>>().join(" ");
            if t.is_empty() {
                return None;
            }
            let months = [
                "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                "Dec",
            ];
            let parts: Vec<&str> = t.split(' ').collect();
            if parts.len() == 5 {
                if let Some(mi) = months.iter().position(|m| *m == parts[0]) {
                    let mon = mi as i64 + 1;
                    if !parts[1].chars().all(|c| c.is_ascii_digit())
                        || !parts[3].chars().all(|c| c.is_ascii_digit())
                    {
                        return None;
                    }
                    let day: i64 = parts[1].parse().ok()?;
                    let year: i64 = parts[3].parse().ok()?;
                    let hms: Vec<&str> = parts[2].split(':').collect();
                    if hms.len() != 3
                        || !hms
                            .iter()
                            .all(|x| !x.is_empty() && x.chars().all(|c| c.is_ascii_digit()))
                    {
                        return None;
                    }
                    let hh: i64 = hms[0].parse().ok()?;
                    let mm: i64 = hms[1].parse().ok()?;
                    let ss: i64 = hms[2].parse().ok()?;
                    if !valid_date(year, mon, day) || hh > 23 || mm > 59 || ss > 60 {
                        return None;
                    }
                    return Some(
                        days_from_civil(year, mon, day) * 86400 + hh * 3600 + mm * 60 + ss,
                    );
                }
            }
            let mut iso = t.replace('T', " ");
            let mut offset: i64 = 0;
            if iso.ends_with('Z') {
                iso.pop();
            } else if iso.len() > 6 {
                let bytes: Vec<char> = iso.chars().collect();
                let n = bytes.len();
                if bytes[n - 3] == ':' && (bytes[n - 6] == '+' || bytes[n - 6] == '-') {
                    let oh: String = bytes[n - 5..n - 3].iter().collect();
                    let om: String = bytes[n - 2..].iter().collect();
                    if !oh.chars().all(|c| c.is_ascii_digit())
                        || !om.chars().all(|c| c.is_ascii_digit())
                    {
                        return None;
                    }
                    let sign = if bytes[n - 6] == '+' { 1 } else { -1 };
                    offset = sign
                        * (oh.parse::<i64>().ok()? * 3600 + om.parse::<i64>().ok()? * 60);
                    iso = bytes[..n - 6].iter().collect();
                }
            }
            let seg: Vec<&str> = iso.split(' ').collect();
            let date: Vec<&str> = seg[0].split('-').collect();
            if date.len() != 3
                || !date
                    .iter()
                    .all(|x| !x.is_empty() && x.chars().all(|c| c.is_ascii_digit()))
            {
                return None;
            }
            let year: i64 = date[0].parse().ok()?;
            let mon: i64 = date[1].parse().ok()?;
            let day: i64 = date[2].parse().ok()?;
            let (mut hh, mut mm, mut ss) = (0i64, 0i64, 0i64);
            if seg.len() == 2 {
                let hms: Vec<&str> = seg[1].split(':').collect();
                if !(hms.len() == 2 || hms.len() == 3)
                    || !hms
                        .iter()
                        .all(|x| !x.is_empty() && x.chars().all(|c| c.is_ascii_digit()))
                {
                    return None;
                }
                hh = hms[0].parse().ok()?;
                mm = hms[1].parse().ok()?;
                ss = if hms.len() == 3 {
                    hms[2].parse().ok()?
                } else {
                    0
                };
            } else if seg.len() != 1 {
                return None;
            }
            if !valid_date(year, mon, day) || hh > 23 || mm > 59 || ss > 60 {
                return None;
            }
            Some(days_from_civil(year, mon, day) * 86400 + hh * 3600 + mm * 60 + ss - offset)
        }
        _ => None,
    }
}
fn iso_utc(ts: i64) -> String {
    let days = ts.div_euclid(86400);
    let rem = ts.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y,
        m,
        d,
        rem / 3600,
        (rem % 3600) / 60,
        rem % 60
    )
}
fn ssl_expiry(inp: &Map<String, Value>) -> Value {
    let port = match get(inp, "port") {
        None => 443,
        Some(Value::Number(n)) => match n.as_i64() {
            Some(p) => p,
            None => match n.as_f64() {
                Some(f) if f == f.trunc() => f as i64,
                _ => return cf_fail("invalid port", "api", json!([])),
            },
        },
        _ => return cf_fail("invalid port", "api", json!([])),
    };
    if !(1..=65535).contains(&port) {
        return cf_fail("invalid port", "api", json!([]));
    }
    let pubr = public_addresses(inp);
    if pubr["ok"] != json!(true) {
        return pubr;
    }
    let domain = pubr["domain"].as_str().unwrap_or("").to_string();
    let addresses = pubr["addresses"].clone();
    let first = addresses[0].clone();
    let calls = json!([
        {"call": "create_connection", "address": first, "port": port, "timeout": SSL_TIMEOUT},
        {"call": "wrap_socket", "server_hostname": domain}
    ]);
    let stage = s(get(inp, "error_stage"));
    let message = strip(get(inp, "error"));
    if stage == "ssl" || stage == "network" || stage == "os" || !message.is_empty() {
        return cf_fail(
            if message.is_empty() {
                "SSL connection failed"
            } else {
                &message
            },
            "network",
            calls,
        );
    }
    let empty = Map::new();
    let cert = match get(inp, "cert") {
        Some(Value::Object(m)) => m,
        _ => &empty,
    };
    let not_after = cert.get("notAfter").or_else(|| cert.get("not_after"));
    let expiry = match not_after {
        Some(Value::String(_)) => parse_time_value(not_after),
        _ => None,
    };
    let expiry = match expiry {
        Some(e) => e,
        None => return cf_fail("invalid certificate expiry", "api", calls),
    };
    let now = match get(inp, "now") {
        None | Some(Value::Null) => None,
        other => parse_time_value(other),
    };
    let days_left = match now {
        Some(n) => {
            let diff = expiry - n;
            json!(if diff >= 0 {
                diff / 86400
            } else {
                -((-diff + 86399) / 86400)
            })
        }
        None => Value::Null,
    };
    json!({"ok": true, "domain": domain, "port": port, "addresses": addresses,
           "expires_at": iso_utc(expiry), "days_left": days_left, "calls": calls})
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    Some(match op {
        "cloudflare_constants" => json!({"ok": true, "version": VERSION,
            "api_base": API_BASE, "timeout": TIMEOUT, "per_page": PER_PAGE,
            "ssl_timeout": SSL_TIMEOUT,
            "env_names": {"token": "CF_API_TOKEN", "key": "CF_API_KEY", "email": "CF_EMAIL"},
            "id_pattern": "^[0-9a-f]{32}$", "path_whitelist": PATH_WHITELIST,
            "record_types": RECORD_TYPES, "not_found_codes": NOT_FOUND_CODES,
            "zone_fields": ["id", "name", "status", "paused", "name_servers"],
            "record_fields": ["id", "type", "name", "content", "proxied", "ttl",
                              "zone_id", "created_on"]}),
        "validate_cf_id" => {
            let v = get(inp, "value").or_else(|| get(inp, "id"));
            if valid_id(v) {
                json!({"ok": true, "value": v.cloned().unwrap_or(Value::Null)})
            } else {
                value_fail("invalid Cloudflare id", json!([]))
            }
        }
        "safe_cf_path" => match check_path(get(inp, "path")) {
            Some(p) => json!({"ok": true, "path": p}),
            None => value_fail("invalid Cloudflare API path", json!([])),
        },
        "cf_api_path" => {
            let template = strip(get(inp, "template"));
            let empty = Map::new();
            let ids = match get(inp, "ids") {
                Some(Value::Object(m)) => m,
                _ => &empty,
            };
            if !PATH_WHITELIST.contains(&template.as_str()) {
                value_fail("invalid Cloudflare API path template", json!([]))
            } else if ids.values().any(|v| !valid_id(Some(v))) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                let mut out = template.clone();
                let mut bad = false;
                for name in ["zone_id", "record_id"] {
                    let token = format!("{{{}}}", name);
                    if out.contains(&token) {
                        match ids.get(name) {
                            Some(Value::String(v)) => out = out.replace(&token, v),
                            _ => bad = true,
                        }
                    }
                }
                if bad {
                    value_fail("invalid Cloudflare id", json!([]))
                } else if check_path(Some(&Value::String(out.clone()))).is_none() {
                    value_fail("invalid Cloudflare API path", json!([]))
                } else {
                    json!({"ok": true, "path": out})
                }
            }
        }
        "cloudflare_error" => {
            let message = s(get(inp, "message"));
            let kind = strip(get(inp, "kind"));
            json!({"ok": true,
                   "error": err_obj(&message, if kind.is_empty() { "api" } else { &kind },
                                    num(get(inp, "retry_after")).unwrap_or(Value::Null)),
                   "text": message})
        }
        "cloudflare_client_init" => client_init(inp),
        "cf_http_client" => {
            let timeout = timeout_of(get(inp, "timeout"));
            if truthy(get(inp, "existing")) {
                json!({"ok": true, "created": false, "client": "existing",
                       "timeout": timeout, "header_names": [], "calls": []})
            } else if get(inp, "httpx_present") == Some(&Value::Bool(false)) {
                cf_fail("httpx is not installed", "config", json!([]))
            } else {
                let names: Vec<String> = match get(inp, "headers") {
                    Some(Value::Object(m)) => m.keys().cloned().collect(),
                    _ => vec![],
                };
                json!({"ok": true, "created": true, "client": "httpx", "timeout": timeout,
                       "header_names": names,
                       "calls": [{"call": "httpx.Client", "timeout": timeout}]})
            }
        }
        "parse_cf_response" => parse_response(inp),
        "cf_request" => {
            let method = {
                let m = strip(get(inp, "method")).to_uppercase();
                if m.is_empty() {
                    "GET".to_string()
                } else {
                    m
                }
            };
            if !["GET", "POST", "PUT", "PATCH", "DELETE"].contains(&method.as_str()) {
                value_fail("invalid HTTP method", json!([]))
            } else {
                match check_path(get(inp, "path")) {
                    None => value_fail("invalid Cloudflare API path", json!([])),
                    Some(path) => {
                        let empty = Map::new();
                        let kwargs = match get(inp, "kwargs") {
                            Some(Value::Object(m)) => m,
                            _ => &empty,
                        };
                        let params = match kwargs.get("params") {
                            Some(Value::Object(_)) => kwargs.get("params").cloned().unwrap(),
                            _ => Value::Null,
                        };
                        let body = match kwargs.get("json") {
                            Some(Value::Object(_)) => kwargs.get("json").cloned().unwrap(),
                            _ => Value::Null,
                        };
                        let call = json!({"call": "request", "method": method,
                            "url": format!("{}/{}", API_BASE, path),
                            "params": params, "json": body});
                        if let Some(f) = error_from_input(inp, json!([call.clone()])) {
                            f
                        } else {
                            match get(inp, "result") {
                                Some(Value::Object(r)) if r.contains_key("status") => {
                                    let mut sub = Map::new();
                                    sub.insert(
                                        "status".into(),
                                        r.get("status").cloned().unwrap_or(Value::Null),
                                    );
                                    sub.insert(
                                        "headers".into(),
                                        r.get("headers").cloned().unwrap_or(Value::Null),
                                    );
                                    sub.insert(
                                        "payload".into(),
                                        r.get("payload").cloned().unwrap_or(Value::Null),
                                    );
                                    sub.insert(
                                        "text".into(),
                                        r.get("text").cloned().unwrap_or(Value::Null),
                                    );
                                    sub.insert(
                                        "error_stage".into(),
                                        get(inp, "error_stage")
                                            .cloned()
                                            .unwrap_or(Value::Null),
                                    );
                                    let mut parsed = parse_response(&sub);
                                    parsed["calls"] = json!([call]);
                                    parsed
                                }
                                other => json!({"ok": true,
                                    "result": other.cloned().unwrap_or(Value::Null),
                                    "calls": [call]}),
                            }
                        }
                    }
                }
            }
        }
        "list_cf_paged" => match check_path(get(inp, "path")) {
            None => value_fail("invalid Cloudflare API path", json!([])),
            Some(path) => {
                let params: Map<String, Value> = match get(inp, "params") {
                    Some(Value::Object(m)) => m.clone(),
                    _ => Map::new(),
                };
                let stage = s(get(inp, "error_stage"));
                if ["http", "network", "ssl"].contains(&stage.as_str()) {
                    let mut cp = params.clone();
                    cp.insert("page".into(), json!(1));
                    cp.insert("per_page".into(), json!(PER_PAGE));
                    let calls = json!([{"call": "request", "method": "GET", "path": path,
                                        "params": Value::Object(cp)}]);
                    let mut f = error_from_input(inp, calls).unwrap();
                    f["items"] = json!([]);
                    f
                } else {
                    let pages: Vec<Value> = match get(inp, "pages") {
                        Some(Value::Array(a)) => a.clone(),
                        _ => vec![],
                    };
                    let mut items: Vec<Value> = Vec::new();
                    let mut calls: Vec<Value> = Vec::new();
                    let mut fetched: i64 = 0;
                    let mut failure: Option<Value> = None;
                    for (i, page) in pages.iter().enumerate() {
                        let idx = i as i64 + 1;
                        let mut cp = params.clone();
                        cp.insert("page".into(), json!(idx));
                        cp.insert("per_page".into(), json!(PER_PAGE));
                        calls.push(json!({"call": "request", "method": "GET",
                                          "path": path, "params": Value::Object(cp)}));
                        fetched = idx;
                        if let Value::Object(o) = page {
                            if let Some(Value::String(e)) = o.get("error") {
                                if !e.is_empty() {
                                    let kind = s(o.get("error_kind"));
                                    failure = Some(json!({"ok": false,
                                        "error": err_obj(e,
                                            if kind.is_empty() { "api" } else { &kind },
                                            Value::Null),
                                        "items": items, "pages_fetched": fetched,
                                        "calls": calls}));
                                    break;
                                }
                            }
                        }
                        let (result, total): (Option<Vec<Value>>, Option<i64>) = match page {
                            Value::Array(a) => (Some(a.clone()), None),
                            Value::Object(o) => {
                                let total = match o.get("result_info") {
                                    Some(Value::Object(info)) => integer(info.get("total_pages")),
                                    _ => None,
                                };
                                match o.get("result") {
                                    Some(Value::Array(a)) => (Some(a.clone()), total),
                                    _ => (None, total),
                                }
                            }
                            _ => (None, None),
                        };
                        match result {
                            Some(r) if !r.is_empty() => {
                                items.extend(r);
                                if let Some(t) = total {
                                    if idx >= t {
                                        break;
                                    }
                                }
                            }
                            _ => break,
                        }
                    }
                    match failure {
                        Some(f) => f,
                        None => json!({"ok": true, "items": items,
                                       "pages_fetched": fetched, "calls": calls}),
                    }
                }
            }
        },
        "list_cf_zones" => {
            let mut params = Map::new();
            for key in ["name", "status"] {
                if let Some(v) = get(inp, key) {
                    if !v.is_null() {
                        params.insert(key.into(), v.clone());
                    }
                }
            }
            let calls = json!([{"call": "list_paged", "path": "zones",
                                "params": Value::Object(params.clone())}]);
            if let Some(mut f) = error_from_input(inp, calls.clone()) {
                f["zones"] = json!([]);
                f
            } else {
                let zones: Vec<Value> = match get(inp, "items") {
                    Some(Value::Array(a)) => a.iter().map(|z| zone_map(Some(z))).collect(),
                    _ => vec![],
                };
                json!({"ok": true, "params": Value::Object(params), "zones": zones,
                       "calls": calls})
            }
        }
        "get_cf_zone" => {
            let zid = get(inp, "zone_id").or_else(|| get(inp, "id"));
            if !valid_id(zid) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                let id = s(zid);
                let calls = json!([{"call": "request", "method": "GET",
                                    "path": format!("zones/{}", id)}]);
                if let Some(f) = error_from_input(inp, calls.clone()) {
                    f
                } else {
                    let z = unwrap_result(get(inp, "result"));
                    json!({"ok": true, "zone": zone_map(z.as_ref()), "calls": calls})
                }
            }
        }
        "list_cf_records" => {
            let zid = get(inp, "zone_id").or_else(|| get(inp, "id"));
            if !valid_id(zid) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                let mut params = Map::new();
                for key in ["type", "name"] {
                    if let Some(v) = get(inp, key) {
                        if !v.is_null() {
                            params.insert(key.into(), v.clone());
                        }
                    }
                }
                let path = format!("zones/{}/dns_records", s(zid));
                let calls = json!([{"call": "list_paged", "path": path,
                                    "params": Value::Object(params.clone())}]);
                if let Some(mut f) = error_from_input(inp, calls.clone()) {
                    f["records"] = json!([]);
                    f
                } else {
                    let records: Vec<Value> = match get(inp, "items") {
                        Some(Value::Array(a)) => {
                            a.iter().map(|r| record_map(Some(r))).collect()
                        }
                        _ => vec![],
                    };
                    json!({"ok": true, "params": Value::Object(params),
                           "records": records, "calls": calls})
                }
            }
        }
        "create_cf_record" => {
            if !valid_id(get(inp, "zone_id")) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                record_write(
                    inp,
                    "POST",
                    &format!("zones/{}/dns_records", s(get(inp, "zone_id"))),
                )
            }
        }
        "update_cf_record" => {
            if !valid_id(get(inp, "zone_id")) || !valid_id(get(inp, "record_id")) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                record_write(
                    inp,
                    "PUT",
                    &format!(
                        "zones/{}/dns_records/{}",
                        s(get(inp, "zone_id")),
                        s(get(inp, "record_id"))
                    ),
                )
            }
        }
        "delete_cf_record" => {
            if !valid_id(get(inp, "zone_id")) || !valid_id(get(inp, "record_id")) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                let path = format!(
                    "zones/{}/dns_records/{}",
                    s(get(inp, "zone_id")),
                    s(get(inp, "record_id"))
                );
                let calls = json!([{"call": "request", "method": "DELETE", "path": path}]);
                if let Some(f) = error_from_input(inp, calls.clone()) {
                    f
                } else {
                    json!({"ok": true, "result": true, "calls": calls})
                }
            }
        }
        "set_cf_proxied" => {
            if !valid_id(get(inp, "zone_id")) || !valid_id(get(inp, "record_id")) {
                value_fail("invalid Cloudflare id", json!([]))
            } else {
                let path = format!(
                    "zones/{}/dns_records/{}",
                    s(get(inp, "zone_id")),
                    s(get(inp, "record_id"))
                );
                let mut calls = vec![json!({"call": "request", "method": "GET",
                                            "path": path.clone()})];
                if let Some(f) = error_from_input(inp, Value::Array(calls.clone())) {
                    f
                } else {
                    match get(inp, "existing") {
                        Some(Value::Object(existing)) => {
                            match fields_check(
                                existing.get("type"),
                                existing.get("name"),
                                existing.get("content"),
                            ) {
                                Err(m) => value_fail(&m, Value::Array(calls)),
                                Ok(fields) => {
                                    let ttl =
                                        ttl_check(existing.get("ttl")).unwrap_or(1);
                                    let mut body =
                                        fields.as_object().cloned().unwrap_or_default();
                                    body.insert(
                                        "proxied".into(),
                                        json!(truthy(get(inp, "proxied"))),
                                    );
                                    body.insert("ttl".into(), json!(ttl));
                                    calls.push(json!({"call": "request", "method": "PUT",
                                        "path": path, "json": Value::Object(body)}));
                                    let rec = unwrap_result(get(inp, "result"));
                                    json!({"ok": true,
                                           "record": record_map(rec.as_ref()),
                                           "calls": calls})
                                }
                            }
                        }
                        _ => cf_fail("record not found", "not_found", Value::Array(calls)),
                    }
                }
            }
        }
        "validate_cf_fields" => {
            match fields_check(get(inp, "type"), get(inp, "name"), get(inp, "content")) {
                Ok(f) => json!({"ok": true, "fields": f}),
                Err(m) => value_fail(&m, json!([])),
            }
        }
        "close_cf_client" => {
            let mut has_close = truthy(get(inp, "has_close"));
            let mut present = truthy(get(inp, "client_present"));
            match get(inp, "client") {
                Some(Value::Object(c)) => {
                    present = present || truthy(c.get("present")) || truthy(c.get("has_close"));
                    has_close = has_close || truthy(c.get("has_close"));
                }
                other => {
                    if truthy(other) {
                        present = true;
                    }
                }
            }
            let closed = present && has_close;
            json!({"ok": true, "closed": closed, "client": null,
                   "calls": if closed { json!([{"call": "close"}]) } else { json!([]) }})
        }
        "get_cf_client" => {
            let mut r = client_init(inp);
            r["source"] = json!("env");
            r
        }
        "public_addresses" => public_addresses(inp),
        "ssl_expiry" => ssl_expiry(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut raw);
    if raw.len() > 1024 * 1024 {
        println!(
            "{}",
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "bad_input", "message": "input exceeds 1MiB"}})
        );
        std::process::exit(1);
    }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let req = match parsed {
        Ok(v) => v,
        Err(_) => {
            println!(
                "{}",
                json!({"schema_version": 1, "ok": false,
                       "error": {"code": "bad_json", "message": "invalid JSON"}})
            );
            std::process::exit(1);
        }
    };
    if req.get("schema_version") != Some(&json!(1)) {
        println!(
            "{}",
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "bad_schema_version",
                             "message": "schema_version must be 1"}})
        );
        std::process::exit(1);
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let input = match req.get("input") {
        Some(Value::Object(m)) => m,
        None => &empty,
        _ => {
            println!(
                "{}",
                json!({"schema_version": 1, "ok": false,
                       "error": {"code": "bad_input", "message": "input must be an object"}})
            );
            std::process::exit(1);
        }
    };
    match dispatch(op, input) {
        Some(result) => {
            println!(
                "{}",
                json!({"schema_version": 1, "ok": true, "op": op, "result": result})
            );
        }
        None => {
            println!(
                "{}",
                json!({"schema_version": 1, "ok": false,
                       "error": {"code": "unknown_op", "message": "unknown op"}})
            );
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Map<String, Value> {
        v.as_object().cloned().unwrap_or_default()
    }
    #[test]
    fn id_and_path() {
        let id = "0123456789abcdef0123456789abcdef";
        assert_eq!(
            dispatch("validate_cf_id", &inp(json!({"value": id}))).unwrap()["ok"],
            json!(true)
        );
        assert_eq!(
            dispatch(
                "safe_cf_path",
                &inp(json!({"path": format!("zones/{}/dns_records", id)}))
            )
            .unwrap()["ok"],
            json!(true)
        );
        assert_eq!(
            dispatch("safe_cf_path", &inp(json!({"path": "zones/../etc"}))).unwrap()["ok"],
            json!(false)
        );
    }
    #[test]
    fn auth_priority() {
        let r = dispatch(
            "cloudflare_client_init",
            &inp(json!({"token_present": true, "key_present": true, "email_present": true})),
        )
        .unwrap();
        assert_eq!(r["auth_mode"], json!("bearer"));
        let r = dispatch("cloudflare_client_init", &inp(json!({}))).unwrap();
        assert_eq!(r["error"]["kind"], json!("config"));
    }
    #[test]
    fn parse_kinds() {
        let r = dispatch(
            "parse_cf_response",
            &inp(json!({"status": 429, "headers": {"Retry-After": "7"},
                        "payload": {"success": false, "errors": [{"code": 1015, "message": "slow"}]}})),
        )
        .unwrap();
        assert_eq!(r["error"]["kind"], json!("rate_limit"));
        assert_eq!(r["error"]["retry_after"], json!(7));
    }
    #[test]
    fn addresses_and_ssl() {
        let r = dispatch(
            "public_addresses",
            &inp(json!({"domain": "example.com", "infos": ["8.8.8.8"]})),
        )
        .unwrap();
        assert_eq!(r["ok"], json!(true));
        let r = dispatch(
            "ssl_expiry",
            &inp(json!({"domain": "example.com", "addresses": ["8.8.8.8"],
                        "cert": {"notAfter": "Jan 15 12:00:00 2027 GMT"},
                        "now": "2026-12-25T00:00:00Z"})),
        )
        .unwrap();
        assert_eq!(r["expires_at"], json!("2027-01-15T12:00:00Z"));
    }
}
