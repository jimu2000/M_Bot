//! M.Bot batch20 pure-logic core (dd_init group2, VERSION 3.42 mirror).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Only serde_json + std; ECDSA bigint hand-written.
use serde_json::{json, Value};
use std::io::Read;

const FMT_ERR: &str = "SSH 公钥格式无效（应为：类型 base64 体 [注释]，类型须为 ssh-rsa / ssh-ed25519 / ecdsa-sha2-... 等，不得含换行或控制字符）";
const TYPES: [&str; 7] = ["ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com"];

// ---------- base64 ----------
fn b64_val(c: u8) -> Option<u32> {
    match c {
        b'A'..=b'Z' => Some((c - b'A') as u32),
        b'a'..=b'z' => Some((c - b'a' + 26) as u32),
        b'0'..=b'9' => Some((c - b'0' + 52) as u32),
        b'+' => Some(62), b'/' => Some(63), _ => None,
    }
}
fn b64_decode(body: &str) -> Option<Vec<u8>> {
    let mut s = body.trim_end_matches('=').to_string();
    while s.len() % 4 != 0 { s.push('='); }
    let b = s.as_bytes();
    if b.len() % 4 != 0 { return None; }
    let mut out = Vec::new();
    for chunk in b.chunks(4) {
        let pad = chunk.iter().filter(|&&c| c == b'=').count();
        if pad > 2 { return None; }
        let mut v = [0u32; 4];
        for (i, &c) in chunk.iter().enumerate() {
            if c == b'=' { if i < 2 { return None; } }
            else { v[i] = b64_val(c)?; }
        }
        let n = (v[0] << 18) | (v[1] << 12) | (v[2] << 6) | v[3];
        out.push((n >> 16) as u8);
        if pad < 2 { out.push((n >> 8) as u8); }
        if pad < 1 { out.push(n as u8); }
    }
    Some(out)
}
fn b64_encode(data: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let n = chunk.iter().fold(0u32, |a, &c| (a << 8) | c as u32) << (8 * (3 - chunk.len()));
        for i in 0..4 {
            if i < chunk.len() + 1 { out.push(T[((n >> (18 - 6 * i)) & 63) as usize] as char); }
            else { out.push('='); }
        }
    }
    out
}

// ---------- bigint (little-endian u32 limbs) ----------
type Big = Vec<u32>;
fn big_trim(mut a: Big) -> Big { while a.len() > 1 && *a.last().unwrap() == 0 { a.pop(); } a }
fn big_from_bytes(b: &[u8]) -> Big {
    let mut a = vec![0u32; (b.len() + 3) / 4 + 1];
    for (i, &byte) in b.iter().rev().enumerate() { a[i / 4] |= (byte as u32) << (8 * (i % 4)); }
    big_trim(a)
}
fn big_from_hex(s: &str) -> Big {
    let bytes: Vec<u8> = (0..s.len()).step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap()).collect();
    big_from_bytes(&bytes)
}
fn big_cmp(a: &Big, b: &Big) -> std::cmp::Ordering {
    let (a, b) = (big_trim(a.clone()), big_trim(b.clone()));
    if a.len() != b.len() { return a.len().cmp(&b.len()); }
    for i in (0..a.len()).rev() { if a[i] != b[i] { return a[i].cmp(&b[i]); } }
    std::cmp::Ordering::Equal
}
fn big_sub(a: &Big, b: &Big) -> Big { // a>=b
    let mut out = Vec::with_capacity(a.len());
    let mut borrow = 0i64;
    for i in 0..a.len() {
        let d = a[i] as i64 - *b.get(i).unwrap_or(&0) as i64 - borrow;
        if d < 0 { out.push((d + (1i64 << 32)) as u32); borrow = 1; }
        else { out.push(d as u32); borrow = 0; }
    }
    big_trim(out)
}
fn big_add(a: &Big, b: &Big) -> Big {
    let mut out = Vec::new(); let mut carry = 0u64;
    for i in 0..a.len().max(b.len()) {
        let s = *a.get(i).unwrap_or(&0) as u64 + *b.get(i).unwrap_or(&0) as u64 + carry;
        out.push(s as u32); carry = s >> 32;
    }
    if carry > 0 { out.push(carry as u32); }
    big_trim(out)
}
fn big_mul(a: &Big, b: &Big) -> Big {
    let mut out = vec![0u32; a.len() + b.len() + 1];
    for (i, &x) in a.iter().enumerate() {
        let mut carry = 0u64;
        for (j, &y) in b.iter().enumerate() {
            let s = out[i + j] as u64 + x as u64 * y as u64 + carry;
            out[i + j] = s as u32; carry = s >> 32;
        }
        let mut k = i + b.len();
        while carry > 0 { let s = out[k] as u64 + carry; out[k] = s as u32; carry = s >> 32; k += 1; }
    }
    big_trim(out)
}
fn big_bitlen(a: &Big) -> usize {
    let a = big_trim(a.clone());
    if a.iter().all(|&x| x == 0) { return 0; }
    (a.len() - 1) * 32 + (32 - a.last().unwrap().leading_zeros() as usize)
}
fn big_mod(a: &Big, m: &Big) -> Big {
    let mut r = vec![0u32];
    for i in (0..big_bitlen(a)).rev() {
        // r <<= 1; r |= bit i
        let mut carry = (a[i / 32] >> (i % 32)) & 1;
        for limb in r.iter_mut() { let c = *limb >> 31; *limb = (*limb << 1) | carry; carry = c; }
        if carry > 0 { r.push(carry); }
        if big_cmp(&r, m) != std::cmp::Ordering::Less { r = big_sub(&r, m); }
    }
    big_trim(r)
}
fn mul_mod(a: &Big, b: &Big, m: &Big) -> Big { big_mod(&big_mul(a, b), m) }

fn curve_params(curve: &str) -> (usize, Big, Big) {
    match curve {
        "nistp256" => (32,
            big_from_hex("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff"),
            big_from_hex("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b")),
        "nistp384" => (48,
            big_from_hex("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff"),
            big_from_hex("b3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef")),
        _ => { // nistp521: p = 2^521-1
            let mut p = vec![0xffffffffu32; 17]; p[16] = 0x1ff;
            (66, big_trim(p),
             big_from_hex("0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00"))
        }
    }
}
fn check_point(curve: &str, point: &[u8]) -> Option<&'static str> {
    let (coord, p, b) = curve_params(curve);
    if point.len() != 1 + 2 * coord || point.first() != Some(&4) {
        return Some("SSH 公钥 ECDSA 点格式无效（须为未压缩点）");
    }
    let x = big_from_bytes(&point[1..1 + coord]);
    let y = big_from_bytes(&point[1 + coord..]);
    if big_cmp(&x, &p) != std::cmp::Ordering::Less
        || big_cmp(&y, &p) != std::cmp::Ordering::Less {
        return Some("SSH 公钥 ECDSA 坐标越界");
    }
    let lhs = mul_mod(&y, &y, &p);
    let x3 = mul_mod(&mul_mod(&x, &x, &p), &x, &p);
    let three_x = big_mod(&big_mul(&x, &vec![3]), &p);
    let rhs0 = if big_cmp(&x3, &three_x) == std::cmp::Ordering::Less {
        big_sub(&big_add(&x3, &p), &three_x)
    } else { big_sub(&x3, &three_x) };
    let rhs = big_mod(&big_add(&rhs0, &b), &p);
    if big_cmp(&lhs, &rhs) != std::cmp::Ordering::Equal {
        return Some("SSH 公钥 ECDSA 点不在曲线上");
    }
    None
}

// ---------- key validation ----------
struct Valid { stripped: String, ktype: String, blob: Vec<u8> }
fn validate(key: &Value) -> Result<Valid, String> {
    let key = match key.as_str() { Some(s) => s, None => return Err("SSH 公钥不是字符串".into()) };
    let stripped = key.trim();
    if stripped.is_empty() { return Err("SSH 公钥为空".into()); }
    // format: type [ \t]+ body([A-Za-z0-9+/]{16,}={0,2}) ([ \t]+ comment-no-control)?
    let bytes = stripped.as_bytes();
    let mut parts: Vec<&str> = Vec::new();
    let mut i = 0;
    while i < bytes.len() && parts.len() < 2 {
        let start = i;
        while i < bytes.len() && bytes[i] != b' ' && bytes[i] != b'\t' { i += 1; }
        parts.push(&stripped[start..i]);
        while i < bytes.len() && (bytes[i] == b' ' || bytes[i] == b'\t') { i += 1; }
    }
    let comment = if i < bytes.len() { Some(&stripped[i..]) } else { None };
    let fmt_ok = parts.len() == 2 && TYPES.contains(&parts[0]) && {
        let body = parts[1];
        let core = body.trim_end_matches('=');
        body.len() - core.len() <= 2 && core.len() >= 16
            && core.bytes().all(|c| b64_val(c).is_some())
    } && comment.map_or(true, |c| !c.chars().any(|ch| (ch as u32) < 0x20 || ch as u32 == 0x7f));
    // separator presence: stripped must contain space/tab between type and body
    if !fmt_ok || !stripped[parts[0].len()..].starts_with([' ', '\t']) {
        return Err(FMT_ERR.into());
    }
    let (ktype, body) = (parts[0], parts[1]);
    let blob = b64_decode(body).ok_or("SSH 公钥 base64 体无效，不是合法的公钥")?;
    if b64_encode(&blob).trim_end_matches('=') != body.trim_end_matches('=') {
        return Err("SSH 公钥 base64 体不是规范编码".into());
    }
    if blob.len() > 16384 { return Err("SSH 公钥过长".into()); }
    let mut fields: Vec<&[u8]> = Vec::new();
    let mut j = 0;
    while j < blob.len() {
        if blob.len() - j < 4 { return Err("SSH 公钥 wire format 截断（字段长度不完整）".into()); }
        let n = u32::from_be_bytes([blob[j], blob[j + 1], blob[j + 2], blob[j + 3]]) as usize;
        j += 4;
        if n > blob.len() - j { return Err("SSH 公钥 wire format 字段长度越界".into()); }
        fields.push(&blob[j..j + n]); j += n;
    }
    if fields.is_empty() || fields[0] != ktype.as_bytes() {
        return Err("SSH 公钥内容与声明的类型不符".into());
    }
    let rest = &fields[1..];
    let ctrl = |f: &[u8]| f.iter().any(|&c| c < 0x20 || c == 0x7f);
    match ktype {
        "ssh-ed25519" => {
            if rest.len() != 1 || rest[0].len() != 32 || rest[0].iter().all(|&c| c == 0) {
                return Err("SSH 公钥 ed25519 密钥须为 32 字节非零值".into());
            }
        }
        "ssh-rsa" => {
            if rest.len() != 2 { return Err("SSH 公钥 RSA 字段数无效".into()); }
            let mut vals = Vec::new();
            for (label, f) in ["指数", "模数"].iter().zip(rest.iter()) {
                if f.is_empty() { return Err(format!("SSH 公钥 RSA {label} 为空")); }
                if f[0] & 0x80 != 0 { return Err(format!("SSH 公钥 RSA {label} 为负数")); }
                if f.len() > 1 && f[0] == 0 && f[1] & 0x80 == 0 {
                    return Err(format!("SSH 公钥 RSA {label} 有多余前导零"));
                }
                vals.push(big_from_bytes(f));
            }
            let (e, n) = (&vals[0], &vals[1]);
            let e_small = big_cmp(e, &vec![3]) == std::cmp::Ordering::Less;
            if e_small || e[0] % 2 == 0 || big_bitlen(e) > 33 {
                return Err("SSH 公钥 RSA 指数无效".into());
            }
            if n[0] % 2 == 0 || !(1024..=16384).contains(&big_bitlen(n)) {
                return Err("SSH 公钥 RSA 模数无效（须为 1024-16384 位奇数）".into());
            }
        }
        t if t.starts_with("ecdsa-sha2-") => {
            let curve = &t["ecdsa-sha2-".len()..];
            if rest.len() != 2 || rest[0] != curve.as_bytes() {
                return Err("SSH 公钥 ECDSA 曲线名与类型不符".into());
            }
            if let Some(e) = check_point(curve, rest[1]) { return Err(e.into()); }
        }
        "sk-ssh-ed25519@openssh.com" => {
            if rest.len() != 2 || rest[0].len() != 32 || rest[0].iter().all(|&c| c == 0)
                || !(1..=255).contains(&rest[1].len()) || ctrl(rest[1]) {
                return Err("SSH 公钥 sk-ed25519 字段无效".into());
            }
        }
        _ => { // sk-ecdsa
            if rest.len() != 3 || rest[0] != b"nistp256"
                || !(1..=255).contains(&rest[2].len()) || ctrl(rest[2]) {
                return Err("SSH 公钥 sk-ecdsa 字段无效".into());
            }
            if let Some(e) = check_point("nistp256", rest[1]) { return Err(e.into()); }
        }
    }
    Ok(Valid { stripped: stripped.to_string(), ktype: ktype.to_string(), blob })
}

fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        other => other.to_string(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        other => other.to_string(),
    }
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false, Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(), Value::Object(o) => !o.is_empty(),
    }
}

// ---------- preseed ----------
fn case_a(text: &str) -> bool {
    // d-i\s+netcfg/get_ipaddress\s+string\s+(\S*:\S*)
    for (idx, _) in text.match_indices("netcfg/get_ipaddress") {
        let before = &text[..idx];
        let b = before.trim_end();
        if !b.ends_with("d-i") { continue; }
        if before.len() - b.len() == 0 { continue; } // need \s+
        let after = &text[idx + "netcfg/get_ipaddress".len()..];
        let a = after.trim_start();
        if after.len() - a.len() == 0 || !a.starts_with("string") { continue; }
        let rest = &a["string".len()..];
        let r = rest.trim_start();
        if rest.len() - r.len() == 0 { continue; }
        let tok: String = r.chars().take_while(|c| !c.is_whitespace()).collect();
        if tok.contains(':') { return true; }
    }
    false
}

/// Parse one append segment at pos; returns (key, value, end_pos).
fn parse_segment(line: &str, pos: usize, dns: bool) -> Option<(String, usize)> {
    let rest = &line[pos..];
    let prefix = "in-target sed -i '$a";
    if !rest.starts_with(prefix) { return None; }
    let mut i = pos + prefix.len();
    // optional sep: \\+t | \t | space | none
    let b = line.as_bytes();
    if i < b.len() && b[i] == b'\\' {
        let mut j = i;
        while j < b.len() && b[j] == b'\\' { j += 1; }
        if j < b.len() && b[j] == b't' { i = j + 1; }
    } else if i < b.len() && (b[i] == b'\t' || b[i] == b' ') { i += 1; }
    let tail = "' /etc/network/interfaces";
    let endmark = line[i..].find(tail)? + i;
    let inner = &line[i..endmark];
    let (key, value) = inner.split_once(' ')?;
    if dns {
        if key != "dns-nameservers" || value.is_empty() { return None; }
    } else {
        if !["address", "netmask", "gateway"].contains(&key) { return None; }
        if value.is_empty() || value.chars().any(|c| c.is_whitespace()) { return None; }
    }
    Some((key.to_string(), endmark + tail.len()))
}

fn rewrite_preseed(text_v: &Value) -> Value {
    let text = if let Some(s) = text_v.as_str() { s.to_string() }
        else if !truthy(text_v) { String::new() } else { py_str(text_v) };
    let refused = |msg: &str| json!([text, "refused", msg]);
    if case_a(&text) {
        return refused("preseed 里 d-i netcfg 手动配了 IPv6（Case A），static 段由安装器自己写，不敢改");
    }
    let late = text.split('\n').find(|l| l.starts_with("d-i preseed/late_command string"));
    let late = match late {
        Some(l) => l.to_string(),
        None => return refused("preseed 里没有 late_command 行，找不到要改的 static 段"),
    };
    let n_static = late.matches("inet6 static").count();
    if n_static > 1 { return refused("late_command 里有多个 inet6 static 段，不敢猜改哪段"); }
    if n_static == 0 {
        if late.contains("inet6 auto") {
            return json!([text, "already-auto", "late_command 里 IPv6 已是 auto，无需改动"]);
        }
        return refused("late_command 里没有 inet6 static 段，无可改");
    }
    // find five-segment span
    let head = "in-target sed -i '$aiface ";
    let mut found: Option<(usize, usize, String)> = None;
    for (start, _) in late.match_indices(head) {
        let after = &late[start + head.len()..];
        let iface: String = after.chars().take_while(|c| !c.is_whitespace()).collect();
        if iface.is_empty() { continue; }
        let mid = format!("{iface} inet6 static' /etc/network/interfaces");
        if !after.starts_with(&mid) { continue; }
        let mut pos = start + head.len() + mid.len();
        let mut ok = true;
        for seg in 0..4 {
            // \s*;\s*
            let rest = &late[pos..];
            let t = rest.trim_start();
            if !t.starts_with(';') { ok = false; break; }
            let after_semi = &t[1..];
            pos = late.len() - after_semi.trim_start().len();
            match parse_segment(&late, pos, seg == 3) {
                Some((_, end)) => pos = end,
                None => { ok = false; break; }
            }
        }
        if ok { found = Some((start, pos, iface)); break; }
    }
    let (start, end, iface) = match found {
        Some(f) => f,
        None => return refused("late_command 里有 inet6 static 段，但五段追加的格式认不出，不敢改"),
    };
    let replacement = format!("in-target sed -i '$aiface {iface} inet6 auto' /etc/network/interfaces");
    let new_line = format!("{}{}{}", &late[..start], replacement, &late[end..]);
    if new_line.matches("inet6 auto").count() != 1 || new_line.contains("inet6 static") {
        return refused("改写后复核失败（auto 不是恰一次或 static 还在）");
    }
    let new_text = text.replacen(&late, &new_line, 1);
    json!([new_text, "rewritten", format!("已把 preseed 里 {iface} 的 inet6 static 改成 inet6 auto")])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let get = |k: &str| inp.get(k).cloned().unwrap_or(Value::Null);
    Some(match op {
        "validate_ssh_public_key" => match validate(&get("key")) {
            Ok(v) => json!([true, v.stripped]),
            Err(e) => json!([false, e]),
        },
        "ssh_public_key_identity" => match validate(&get("key")) {
            Ok(v) => json!([v.ktype, v.blob.iter().map(|b| format!("{b:02x}")).collect::<String>()]),
            Err(_) => Value::Null,
        },
        "dedupe_ssh_public_keys" => {
            let mut out: Vec<Value> = Vec::new();
            let mut seen: Vec<String> = Vec::new();
            if let Some(keys) = get("keys").as_array() {
                for k in keys {
                    if !truthy(k) { continue; }
                    let text = py_str(k).trim().to_string();
                    if text.is_empty() { continue; }
                    let marker = match validate(&Value::String(text.clone())) {
                        Ok(v) => format!("id\0{}\0{}", v.ktype,
                            v.blob.iter().map(|b| format!("{b:02x}")).collect::<String>()),
                        Err(_) => format!("raw\0{text}"),
                    };
                    if seen.contains(&marker) { continue; }
                    seen.push(marker);
                    out.push(json!(text));
                }
            }
            Value::Array(out)
        }
        "dd_debian_codename" => {
            let v = get("version");
            if v.as_str() == Some("13") { json!([true, "trixie"]) }
            else { json!([false, format!("no Debian codename mapped for DD_VERSION={}", py_repr(&v))]) }
        }
        "dd_installnet_mirror" => {
            let r = get("region");
            if truthy(&r) && py_str(&r).trim().to_lowercase() == "us-sanjose-1" {
                json!("http://mirrors.ocf.berkeley.edu/debian")
            } else { Value::Null }
        }
        "dd_netboot_sums_base" => {
            let r = get("region");
            let base = if truthy(&r) && py_str(&r).trim().to_lowercase() == "us-sanjose-1" {
                "http://mirrors.ocf.berkeley.edu/debian".to_string()
            } else { "https://deb.debian.org/debian".to_string() };
            let base = base.strip_prefix("http://")
                .map(|s| format!("https://{s}")).unwrap_or(base);
            json!(base.trim_end_matches('/'))
        }
        "require_pinned" => {
            let v = get("value");
            let s = if truthy(&v) { py_str(&v) } else { String::new() };
            json!(["1", "true", "yes", "on"].contains(&s.trim().to_lowercase().as_str()))
        }
        "rewrite_preseed_ipv6_auto" => rewrite_preseed(&get("text")),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(req) => {
            if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version"}}))
            } else if !req.get("input").map_or(false, |i| i.is_object()) {
                (1, json!({"ok": false, "error": {"code": "bad_input"}}))
            } else {
                let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
                match dispatch(op, req.get("input").unwrap()) {
                    Some(result) => (0, json!({"ok": true, "result": result})),
                    None => (1, json!({"ok": false, "error": {"code": "unknown_op"}})),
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
    fn envelope_ops() {
        assert_eq!(dispatch("require_pinned", &json!({"value": "YES"})), Some(json!(true)));
        assert_eq!(dispatch("dd_debian_codename", &json!({"version": "13"})),
                   Some(json!([true, "trixie"])));
        assert_eq!(dispatch("nope", &json!({})), None);
    }
    #[test]
    fn b64_roundtrip() {
        for data in [&b""[..], b"f", b"fo", b"foo", b"\x00\xff\x10\x80"] {
            assert_eq!(b64_decode(&b64_encode(data)).unwrap(), data);
        }
    }
    #[test]
    fn bigint_mod() {
        let a = big_from_hex("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff");
        assert_eq!(big_cmp(&big_mod(&big_add(&a, &vec![1]), &a), &vec![1]),
                   std::cmp::Ordering::Equal);
    }
    #[test]
    fn preseed_refused() {
        let r = rewrite_preseed(&json!(""));
        assert_eq!(r[1], json!("refused"));
    }
}
