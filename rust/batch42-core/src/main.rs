//! batch42 pure logic: web/security (VERSION 3.42).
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, x)| format!("{}: {}",
                py_repr(&Value::String(k.clone())), py_repr(x)))
             .collect::<Vec<_>>().join(", ")),
    }
}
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
        other => py_str(other),
    }
}

// ---------- IP parsing (hand-written, ipaddress approximation) ----------
#[derive(Clone, Copy, PartialEq)]
enum Ip { V4(u32), V6(u128) }

fn parse_v4(s: &str) -> Option<u32> {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 { return None; }
    let mut out: u32 = 0;
    for p in parts {
        if p.is_empty() || p.len() > 3 || !p.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        if p.len() > 1 && p.starts_with('0') { return None; }
        let n: u32 = p.parse().ok()?;
        if n > 255 { return None; }
        out = (out << 8) | n;
    }
    Some(out)
}

fn parse_v6(raw: &str) -> Option<u128> {
    let s = match raw.split_once('%') {
        Some((addr, zone)) => {
            if zone.is_empty() { return None; }
            addr
        }
        None => raw,
    };
    if s.is_empty() { return None; }
    let (head, tail) = match s.split_once("::") {
        Some((h, t)) => {
            if t.contains("::") { return None; }
            (h, Some(t))
        }
        None => (s, None),
    };
    let parse_groups = |part: &str| -> Option<Vec<u16>> {
        if part.is_empty() { return Some(Vec::new()); }
        let mut groups = Vec::new();
        let pieces: Vec<&str> = part.split(':').collect();
        for (i, piece) in pieces.iter().enumerate() {
            if piece.contains('.') {
                if i != pieces.len() - 1 { return None; }
                let v4 = parse_v4(piece)?;
                groups.push((v4 >> 16) as u16);
                groups.push((v4 & 0xffff) as u16);
            } else {
                if piece.is_empty() || piece.len() > 4
                    || !piece.bytes().all(|b| b.is_ascii_hexdigit()) {
                    return None;
                }
                groups.push(u16::from_str_radix(piece, 16).ok()?);
            }
        }
        Some(groups)
    };
    let head_g = parse_groups(head)?;
    let groups: Vec<u16> = match tail {
        None => {
            if head_g.len() != 8 { return None; }
            head_g
        }
        Some(t) => {
            let tail_g = parse_groups(t)?;
            if head_g.len() + tail_g.len() > 7 { return None; }
            let zeros = 8 - head_g.len() - tail_g.len();
            let mut g = head_g;
            g.extend(std::iter::repeat(0u16).take(zeros));
            g.extend(tail_g);
            g
        }
    };
    let mut out: u128 = 0;
    for g in groups { out = (out << 16) | g as u128; }
    Some(out)
}

fn parse_ip(v: &Value) -> Option<Ip> {
    let s = v.as_str()?;
    if let Some(v4) = parse_v4(s) { return Some(Ip::V4(v4)); }
    parse_v6(s).map(Ip::V6)
}

fn ip_blocked(ip: &Value, allow_loopback: bool) -> bool {
    let addr = match parse_ip(ip) {
        Some(a) => a,
        None => return false,
    };
    let addr = match addr {
        Ip::V6(a) if (a >> 32) == 0xffff => Ip::V4((a & 0xffff_ffff) as u32),
        other => other,
    };
    match addr {
        Ip::V4(a) => {
            if allow_loopback && (a >> 24) == 127 { return false; }
            let in_net = |base: u32, bits: u32| {
                let mask = if bits == 0 { 0 } else { u32::MAX << (32 - bits) };
                (a & mask) == (base & mask)
            };
            in_net(0x0a00_0000, 8)          // 10/8
                || in_net(0xac10_0000, 12)  // 172.16/12
                || in_net(0xc0a8_0000, 16)  // 192.168/16
                || in_net(0xa9fe_0000, 16)  // 169.254/16
                || in_net(0x7f00_0000, 8)   // 127/8
                || in_net(0x0000_0000, 8)   // 0/8
                || in_net(0x6440_0000, 10)  // 100.64/10
        }
        Ip::V6(a) => {
            a == 1                                   // ::1/128
                || (a >> 118) == (0xfe80u128 << 112) >> 118  // fe80::/10
                || (a >> 121) == (0xfc00u128 << 112) >> 121  // fc00::/7
        }
    }
}

fn resolved_check(host: &str, allow: bool, fail_closed: bool,
                  resolved: &Value, dns_word: &str) -> Value {
    if resolved.is_null() {
        if fail_closed {
            return json!([true, format!(
                "{} {} 解析失败，无法确认目标不是内网地址", dns_word, host)]);
        }
        return json!([false, ""]);
    }
    if let Some(items) = resolved.as_array() {
        for ip in items {
            if ip_blocked(ip, allow) {
                return json!([true, format!(
                    "主机 {} 解析到内网地址 {}，禁止访问", host, py_str(ip))]);
            }
        }
    }
    json!([false, ""])
}

/// urlparse hostname approximation: Ok(Some(host)) / Ok(None) / Err(parse fail)
fn url_hostname(url: &str) -> Result<Option<String>, ()> {
    let rest = if let Some(idx) = url.find("://") {
        &url[idx + 3..]
    } else if let Some(r) = url.strip_prefix("//") {
        r
    } else {
        return Ok(None);
    };
    let authority_end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let authority = &rest[..authority_end];
    if authority.is_empty() { return Ok(None); }
    let hostport = match authority.rfind('@') {
        Some(idx) => &authority[idx + 1..],
        None => authority,
    };
    if hostport.is_empty() { return Ok(None); }
    let (host, port) = if let Some(stripped) = hostport.strip_prefix('[') {
        match stripped.find(']') {
            None => return Err(()),
            Some(end) => {
                let after = &stripped[end + 1..];
                if after.is_empty() {
                    (&stripped[..end], None)
                } else if let Some(p) = after.strip_prefix(':') {
                    (&stripped[..end], Some(p))
                } else {
                    return Err(());
                }
            }
        }
    } else {
        match hostport.split_once(':') {
            Some((h, p)) => (h, Some(p)),
            None => (hostport, None),
        }
    };
    if let Some(p) = port {
        if !p.is_empty() {
            if !p.bytes().all(|b| b.is_ascii_digit()) { return Err(()); }
            match p.parse::<u64>() {
                Ok(n) if n <= 65535 => {}
                _ => return Err(()),
            }
        }
    }
    if host.is_empty() { return Ok(None); }
    Ok(Some(host.to_string()))
}

fn blocked_url(inp: &Value) -> Value {
    let url = field(inp, "url");
    let allow = truthy(&field(inp, "allow_loopback"));
    let fail_closed = truthy(&field(inp, "fail_closed"));
    let resolved = field(inp, "resolved");
    let url_s = match url.as_str() {
        Some(s) if !s.is_empty() => s.trim(),
        _ => return json!([true, "地址为空"]),
    };
    let host = match url_hostname(url_s) {
        Err(()) => return json!([true, "地址无法解析"]),
        Ok(None) => return json!([true, "地址缺少主机名"]),
        Ok(Some(h)) => h,
    };
    if host.trim().is_empty() {
        return json!([true, "地址缺少主机名"]);
    }
    let host = host.trim().to_lowercase();
    if ip_blocked(&json!(host), allow) {
        return json!([true, format!("主机 {} 属于内网段，禁止访问", host)]);
    }
    resolved_check(&host, allow, fail_closed, &resolved, "域名")
}

fn blocked_host(inp: &Value) -> Value {
    let host_v = field(inp, "host");
    let allow = truthy(&field(inp, "allow_loopback"));
    let fail_closed = truthy(&field(inp, "fail_closed"));
    let resolved = field(inp, "resolved");
    let host = match host_v.as_str() {
        Some(s) if !s.trim().is_empty() => s.trim().to_lowercase(),
        _ => return json!([true, "主机为空"]),
    };
    if ip_blocked(&json!(host), allow) {
        return json!([true, format!("主机 {} 属于内网段，禁止访问", host)]);
    }
    resolved_check(&host, allow, fail_closed, &resolved, "主机")
}

fn resolve_validated(inp: &Value) -> Value {
    let host_v = field(inp, "host");
    let allow = truthy(&field(inp, "allow_loopback"));
    let resolved = field(inp, "resolved");
    let host = match host_v.as_str() {
        Some(s) if !s.trim().is_empty() => s.trim().to_lowercase(),
        _ => return json!([false, "主机为空"]),
    };
    if ip_blocked(&json!(host), allow) {
        return json!([false, format!("主机 {} 属于内网段，禁止访问", host)]);
    }
    if resolved.is_null() {
        return json!([false, format!(
            "域名 {} 解析失败，无法确认目标不是内网地址", host)]);
    }
    let mut out: Vec<Value> = Vec::new();
    if let Some(items) = resolved.as_array() {
        for ip in items {
            if ip_blocked(ip, allow) {
                return json!([false, format!(
                    "主机 {} 解析到内网地址 {}，禁止访问", host, py_str(ip))]);
            }
            if !out.contains(ip) { out.push(ip.clone()); }
        }
    }
    if out.is_empty() {
        return json!([false, format!("域名 {} 未解析到任何地址", host)]);
    }
    json!([true, out])
}

// ---------- sanitize (hand-written regex approximations) ----------
fn is_word(c: char) -> bool { c.is_alphanumeric() || c == '_' }

fn replace_ocid(chars: &[char]) -> Vec<char> {
    let mut out: Vec<char> = Vec::new();
    let mut i = 0;
    let lit: Vec<char> = "ocid1.".chars().collect();
    let mid: Vec<char> = ".oc1.".chars().collect();
    while i < chars.len() {
        let mut matched = None;
        if chars[i..].starts_with(&lit) {
            let mut j = i + lit.len();
            let start = j;
            while j < chars.len()
                && (chars[j].is_ascii_lowercase() || chars[j].is_ascii_digit()
                    || chars[j] == '_') {
                j += 1;
            }
            if j > start && chars[j..].starts_with(&mid) {
                let mut k = j + mid.len();
                let tail_start = k;
                while k < chars.len()
                    && (chars[k].is_ascii_lowercase() || chars[k].is_ascii_digit()
                        || matches!(chars[k], '.' | '-' | '_')) {
                    k += 1;
                }
                if k > tail_start { matched = Some(k); }
            }
        }
        match matched {
            Some(end) => {
                out.extend("[OCID]".chars());
                i = end;
            }
            None => {
                out.push(chars[i]);
                i += 1;
            }
        }
    }
    out
}

fn replace_path(chars: &[char]) -> Vec<char> {
    let seg_char = |c: char| is_word(c) || c == '.' || c == '-';
    let mut out: Vec<char> = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let mut matched = None;
        if chars[i] == '/'
            && (i == 0 || !(is_word(chars[i - 1]) || chars[i - 1] == '.')) {
            let mut pos = i + 1;
            let mut groups = 0;
            let mut last_end = None;
            loop {
                let seg_start = pos;
                while pos < chars.len() && seg_char(chars[pos]) { pos += 1; }
                if pos > seg_start && pos < chars.len() && chars[pos] == '/' {
                    groups += 1;
                    pos += 1;
                    last_end = Some(pos);
                } else {
                    break;
                }
            }
            if groups >= 1 {
                let mut end = last_end.unwrap();
                while end < chars.len() && seg_char(chars[end]) { end += 1; }
                matched = Some(end);
            }
        }
        match matched {
            Some(end) => {
                out.extend("[路径]".chars());
                i = end;
            }
            None => {
                out.push(chars[i]);
                i += 1;
            }
        }
    }
    out
}

fn replace_email(chars: &[char]) -> Vec<char> {
    let local_char = |c: char| is_word(c) || matches!(c, '.' | '+' | '-');
    let label_char = |c: char| is_word(c) || c == '-';
    let mut out: Vec<char> = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let mut matched = None;
        if local_char(chars[i]) {
            let mut j = i;
            while j < chars.len() && local_char(chars[j]) { j += 1; }
            if j < chars.len() && chars[j] == '@' {
                let mut k = j + 1;
                let label_start = k;
                while k < chars.len() && label_char(chars[k]) { k += 1; }
                if k > label_start {
                    let mut end = k;
                    let mut dots = 0;
                    loop {
                        if end < chars.len() && chars[end] == '.' {
                            let mut m = end + 1;
                            let ls = m;
                            while m < chars.len() && label_char(chars[m]) {
                                m += 1;
                            }
                            if m > ls {
                                dots += 1;
                                end = m;
                                continue;
                            }
                        }
                        break;
                    }
                    if dots >= 1 { matched = Some(end); }
                }
            }
        }
        match matched {
            Some(end) => {
                out.extend("[邮箱]".chars());
                i = end;
            }
            None => {
                out.push(chars[i]);
                i += 1;
            }
        }
    }
    out
}

fn sanitize_error_text(text: &Value) -> String {
    if !truthy(text) { return String::new(); }
    let s = py_str(text);
    let chars: Vec<char> = s.chars().collect();
    let chars = replace_ocid(&chars);
    let chars = replace_path(&chars);
    let chars = replace_email(&chars);
    chars.into_iter().collect()
}

// ---------- client_ip ----------
fn client_ip(inp: &Value) -> Value {
    let direct = field(inp, "direct");
    let forwarded = field(inp, "forwarded");
    let trusted = field(inp, "trusted");
    let trusted_list: Vec<Value> = if trusted.is_null() {
        vec![json!("127.0.0.1"), json!("::1")]
    } else if let Some(a) = trusted.as_array() {
        a.clone()
    } else {
        Vec::new()
    };
    if truthy(&direct) && trusted_list.contains(&direct) {
        let fwd = if truthy(&forwarded) { py_str(&forwarded) } else { String::new() };
        let parts: Vec<&str> = fwd.split(',')
            .map(|p| p.trim()).filter(|p| !p.is_empty()).collect();
        if let Some(last) = parts.last() {
            return json!(last);
        }
    }
    if truthy(&direct) { direct } else { json!("") }
}

// ---------- SHA-256 / HMAC (hand-written) ----------
const K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let bit_len = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 { msg.push(0); }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes(
                [chunk[i * 4], chunk[i * 4 + 1], chunk[i * 4 + 2], chunk[i * 4 + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18)
                ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19)
                ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0)
                .wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch)
                .wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e;
            e = d.wrapping_add(t1);
            d = c; c = b; b = a;
            a = t1.wrapping_add(t2);
        }
        for (i, v) in [a, b, c, d, e, f, g, hh].iter().enumerate() {
            h[i] = h[i].wrapping_add(*v);
        }
    }
    let mut out = [0u8; 32];
    for i in 0..8 {
        out[i * 4..i * 4 + 4].copy_from_slice(&h[i].to_be_bytes());
    }
    out
}

fn hmac_sha256(key: &[u8], msg: &[u8]) -> [u8; 32] {
    let mut key_block = [0u8; 64];
    if key.len() > 64 {
        let hashed = sha256(key);
        key_block[..32].copy_from_slice(&hashed);
    } else {
        key_block[..key.len()].copy_from_slice(key);
    }
    let mut inner: Vec<u8> = key_block.iter().map(|b| b ^ 0x36).collect();
    inner.extend_from_slice(msg);
    let inner_hash = sha256(&inner);
    let mut outer: Vec<u8> = key_block.iter().map(|b| b ^ 0x5c).collect();
    outer.extend_from_slice(&inner_hash);
    sha256(&outer)
}

fn csrf_token(session: &Value, secret: &Value) -> String {
    if !truthy(session) { return String::new(); }
    let mac = hmac_sha256(py_str(secret).as_bytes(),
                          format!("csrf:{}", py_str(session)).as_bytes());
    mac.iter().map(|b| format!("{:02x}", b)).collect()
}

fn verify_csrf(inp: &Value) -> bool {
    let session = field(inp, "session");
    let token = field(inp, "token");
    if !truthy(&session) || !truthy(&token) { return false; }
    let expected = csrf_token(&session, &field(inp, "secret"));
    let given = py_str(&token);
    // constant-time compare over bytes
    let (a, b) = (given.as_bytes(), expected.as_bytes());
    let mut diff = (a.len() ^ b.len()) as u32;
    for i in 0..a.len().max(b.len()) {
        let x = if i < a.len() { a[i] } else { 0 };
        let y = if i < b.len() { b[i] } else { 0 };
        diff |= (x ^ y) as u32;
    }
    diff == 0
}

// ---------- content_disposition / audit ----------
fn content_disposition(filename: &Value) -> String {
    let name = if truthy(filename) { py_str(filename) } else { "download".into() };
    let mut ascii_name: String = name.chars().map(|c| {
        if (0x20..=0x7e).contains(&(c as u32)) && c != '"' && c != '\\' {
            c
        } else {
            '_'
        }
    }).collect();
    if ascii_name.is_empty() { ascii_name = "download".into(); }
    let mut quoted = String::new();
    for b in name.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-' | b'~') {
            quoted.push(b as char);
        } else {
            quoted.push_str(&format!("%{:02X}", b));
        }
    }
    format!("attachment; filename=\"{}\"; filename*=UTF-8''{}",
            ascii_name, quoted)
}

fn audit_line(inp: &Value) -> String {
    let username = field(inp, "username");
    let user = if truthy(&username) { py_str(&username) } else { "-".into() };
    let detail = field(inp, "detail");
    let detail_s = if truthy(&detail) { py_str(&detail) } else { String::new() };
    format!("AUDIT user={} action={} {}",
            user, py_str(&field(inp, "action")), detail_s)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "ip_blocked" => json!(ip_blocked(&field(inp, "ip"),
                                         truthy(&field(inp, "allow_loopback")))),
        "blocked_url" => blocked_url(inp),
        "blocked_host" => blocked_host(inp),
        "resolve_validated" => resolve_validated(inp),
        "sanitize_error_text" => json!(sanitize_error_text(&field(inp, "text"))),
        "client_ip" => client_ip(inp),
        "csrf_token" => json!(csrf_token(&field(inp, "session"),
                                         &field(inp, "secret"))),
        "verify_csrf" => json!(verify_csrf(inp)),
        "content_disposition" => json!(content_disposition(&field(inp, "filename"))),
        "audit_line" => json!(audit_line(inp)),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (code, out) = match serde_json::from_str::<Value>(&raw) {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if field(&v, "schema_version") != json!(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = field(&v, "op");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match op.as_str().and_then(|o| dispatch(o, &input)) {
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
    fn blocked_ranges() {
        assert!(ip_blocked(&json!("10.0.0.5"), false));
        assert!(ip_blocked(&json!("172.31.255.1"), false));
        assert!(!ip_blocked(&json!("172.32.0.1"), false));
        assert!(ip_blocked(&json!("100.64.0.1"), false));
        assert!(!ip_blocked(&json!("203.0.113.7"), false));
        assert!(ip_blocked(&json!("127.0.0.1"), false));
        assert!(!ip_blocked(&json!("127.0.0.1"), true));
        assert!(ip_blocked(&json!("::1"), true));  // allow_loopback 不放 ::1
        assert!(!ip_blocked(&json!("::ffff:127.0.0.1"), true));
        assert!(ip_blocked(&json!("::ffff:10.0.0.1"), false));
        assert!(ip_blocked(&json!("fe80::1"), false));
        assert!(ip_blocked(&json!("fd00::1"), false));
        assert!(!ip_blocked(&json!("2001:db8::1"), false));
        assert!(!ip_blocked(&json!("not-an-ip"), false));
    }

    #[test]
    fn url_host_decisions() {
        assert_eq!(blocked_url(&json!({"url": "http://10.0.0.1/x",
            "allow_loopback": false, "fail_closed": true, "resolved": null}))[0],
            json!(true));
        assert_eq!(blocked_url(&json!({"url": "https://example.com/x",
            "allow_loopback": false, "fail_closed": true,
            "resolved": ["203.0.113.7"]})),
            json!([false, ""]));
        assert_eq!(blocked_url(&json!({"url": "https://example.com/x",
            "allow_loopback": false, "fail_closed": true, "resolved": null}))[1],
            json!("域名 example.com 解析失败，无法确认目标不是内网地址"));
        assert_eq!(blocked_host(&json!({"host": "EXAMPLE.com",
            "allow_loopback": false, "fail_closed": false, "resolved": null})),
            json!([false, ""]));
        assert_eq!(resolve_validated(&json!({"host": "example.com",
            "allow_loopback": false,
            "resolved": ["203.0.113.7", "203.0.113.7", "198.51.100.9"]})),
            json!([true, ["203.0.113.7", "198.51.100.9"]]));
    }

    #[test]
    fn sanitize_and_client_ip() {
        assert_eq!(
            sanitize_error_text(&json!(
                "fail ocid1.instance.oc1.ap-singapore-1.aaaa1111 at /root/app/x.py mail a.b+tag@example.com end")),
            "fail [OCID] at [路径] mail [邮箱] end");
        assert_eq!(sanitize_error_text(&json!("")), "");
        assert_eq!(client_ip(&json!({"direct": "127.0.0.1",
            "forwarded": "203.0.113.1, 198.51.100.2", "trusted": null})),
            json!("198.51.100.2"));
        assert_eq!(client_ip(&json!({"direct": "203.0.113.9",
            "forwarded": "198.51.100.2", "trusted": null})),
            json!("203.0.113.9"));
    }

    #[test]
    fn csrf_and_disposition() {
        let token = csrf_token(&json!("sess-fake"), &json!("fake-secret"));
        assert_eq!(token.len(), 64);
        assert!(verify_csrf(&json!({"session": "sess-fake", "token": token,
                                    "secret": "fake-secret"})));
        assert!(!verify_csrf(&json!({"session": "sess-fake", "token": "00",
                                     "secret": "fake-secret"})));
        assert_eq!(csrf_token(&json!(""), &json!("fake-secret")), "");
        assert_eq!(content_disposition(&json!("report 2026.pdf")),
            "attachment; filename=\"report 2026.pdf\"; \
             filename*=UTF-8''report%202026.pdf");
        assert_eq!(audit_line(&json!({"action": "login", "username": null,
                                      "detail": null})),
            "AUDIT user=- action=login ");
    }
}
