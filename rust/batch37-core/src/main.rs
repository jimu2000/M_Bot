//! batch37 pure logic: oci/network (VERSION 3.42).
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
fn items_of(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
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
        other => py_repr(other),
    }
}
/// Python repr() approximation (for str() of list/dict).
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, v)| format!("{}: {}", py_repr(&json!(k)), py_repr(v)))
                .collect::<Vec<_>>().join(", ")),
        _ => py_str(v),
    }
}
/// str(v or "") approximation.
fn str_or_empty(v: &Value) -> String {
    if truthy(v) { py_str(v) } else { String::new() }
}

fn simplify(items: &Value, fields: &[&str]) -> Value {
    Value::Array(items_of(items).iter().map(|it| {
        let mut m = serde_json::Map::new();
        for f in fields { m.insert(f.to_string(), field(it, f)); }
        Value::Object(m)
    }).collect())
}
fn simplify_vnics(items: &Value) -> Value {
    simplify(items, &["id", "display-name", "public-ip", "private-ip",
                      "is-primary"])
}
fn public_ip_of(vnics: &Value) -> Value {
    for v in items_of(vnics) {
        if truthy(&field(&v, "is-primary")) {
            return field(&v, "public-ip");
        }
    }
    Value::Null
}
fn simplify_public_ips(items: &Value) -> Value {
    Value::Array(items_of(items).iter().map(|it| json!({
        "id": field(it, "id"),
        "ip-address": field(it, "ip-address"),
        "lifetime": field(it, "lifetime"),
        "lifecycle-state": field(it, "lifecycle-state"),
        "assigned-entity": field(it, "assigned-entity-id"),
        "display-name": field(it, "display-name"),
    })).collect())
}
fn unbound_reserved(items: &Value) -> Value {
    let all = simplify_public_ips(items);
    Value::Array(items_of(&all).into_iter().filter(|p| {
        field(p, "lifetime") == json!("RESERVED")
            && !truthy(&field(p, "assigned-entity"))
    }).collect())
}
fn simplify_private_ips(items: &Value) -> Value {
    simplify(items, &["id", "ip-address", "is-primary", "display-name"])
}
fn primary_of(items: &Value, kind: &Value, id_value: &Value) -> Value {
    for it in items_of(items) {
        if truthy(&field(&it, "is-primary")) {
            return json!([true, it]);
        }
    }
    if kind == &json!("vnic") {
        json!([false, format!("VNIC {} 没有主内网 IP", py_str(id_value))])
    } else {
        json!([false, format!("实例 {} 没有主 VNIC", py_str(id_value))])
    }
}
fn instance_ipv6(items: &Value) -> Value {
    for it in items_of(items) {
        let ip = field(&it, "ip-address");
        if truthy(&ip) { return ip; }
    }
    Value::Null
}
fn has_default_ipv6_route(rules: &Value) -> Value {
    for r in items_of(rules) {
        let dt = field(&r, "destination-type");
        let dt = if truthy(&dt) { dt } else { json!("CIDR_BLOCK") };
        if field(&r, "destination") == json!("::/0")
            && dt == json!("CIDR_BLOCK") {
            return json!(true);
        }
    }
    json!(false)
}
fn has_ipv6_egress(rules: &Value) -> Value {
    for r in items_of(rules) {
        let proto = field(&r, "protocol");
        // False == 0 in Python, so protocol false hits like numeric 0.
        let ok = proto == json!("all") || proto == json!("0")
            || proto == json!(false)
            || matches!(&proto, Value::Number(n)
                        if n.as_f64().map_or(false, |x| x == 0.0));
        if field(&r, "destination") == json!("::/0") && ok {
            return json!(true);
        }
    }
    json!(false)
}

// ---- IP parsing/formatting (hand-written, no extra dependency) ----
fn parse_ipv4(s: &str) -> Option<u32> {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 { return None; }
    let mut out: u32 = 0;
    for p in parts {
        if p.is_empty() || p.len() > 3
            || !p.bytes().all(|b| b.is_ascii_digit())
            || (p.len() > 1 && p.starts_with('0')) {
            return None;
        }
        let n: u32 = p.parse().ok()?;
        if n > 255 { return None; }
        out = (out << 8) | n;
    }
    Some(out)
}
/// Returns (value, zone) ; zone nonempty if present.
fn parse_ipv6(s: &str) -> Option<(u128, Option<String>)> {
    let (addr, zone) = match s.find('%') {
        Some(i) => {
            if i + 1 >= s.len() { return None; }
            (&s[..i], Some(s[i + 1..].to_string()))
        }
        None => (s, None),
    };
    if addr.is_empty() { return None; }
    let (head, tail, compressed) = match addr.find("::") {
        Some(i) => {
            if addr[i + 2..].contains("::") { return None; }
            (&addr[..i], &addr[i + 2..], true)
        }
        None => (addr, "", false),
    };
    let mut parts: Vec<&str> = Vec::new();
    if !head.is_empty() { parts.extend(head.split(':')); }
    let head_len = parts.len();
    if compressed && !tail.is_empty() { parts.extend(tail.split(':')); }
    let mut groups: Vec<u16> = Vec::new();
    for (idx, p) in parts.iter().enumerate() {
        if p.contains('.') {
            // Embedded IPv4 must be the final component of the whole
            // address: not in head before "::" (incl. trailing "::").
            if idx != parts.len() - 1
                || (compressed && idx < head_len) { return None; }
            let v4 = parse_ipv4(p)?;
            groups.push((v4 >> 16) as u16);
            groups.push((v4 & 0xffff) as u16);
        } else {
            if p.is_empty() || p.len() > 4
                || !p.bytes().all(|b| b.is_ascii_hexdigit()) {
                return None;
            }
            groups.push(u16::from_str_radix(p, 16).ok()?);
        }
    }
    let full: Vec<u16> = if compressed {
        if groups.len() >= 8 { return None; }
        let zeros = 8 - groups.len();
        // head groups may include embedded-v4 pair only at very end,
        // which cannot be in head when compressed tail exists; if tail
        // empty the v4 pair sits in head and zeros go after it, but
        // Python requires :: to compress at least... e.g. "1.2.3.4::"
        // is invalid in Python; head_len check below rejects v4-in-head
        // when it is not the final component overall (already checked)
        // and "a::" style is fine.
        let mut v: Vec<u16> = groups[..head_len.min(groups.len())].to_vec();
        // If embedded v4 was in head (tail empty), head_len counts it
        // as one part but two groups; adjust: zeros after all groups.
        if tail.is_empty() {
            v = groups.clone();
            v.extend(vec![0u16; zeros]);
        } else {
            v.extend(vec![0u16; zeros]);
            v.extend_from_slice(&groups[head_len..]);
        }
        v
    } else {
        if groups.len() != 8 { return None; }
        groups
    };
    if full.len() != 8 { return None; }
    let mut out: u128 = 0;
    for g in full { out = (out << 16) | g as u128; }
    Some((out, zone))
}
fn format_ipv6(v: u128) -> String {
    let g: Vec<u16> = (0..8).map(|i| (v >> (112 - 16 * i)) as u16).collect();
    // Longest run of >=2 zero groups, first wins (Python ipaddress).
    let (mut best_start, mut best_len) = (usize::MAX, 0usize);
    let (mut cur_start, mut cur_len) = (0usize, 0usize);
    for i in 0..8 {
        if g[i] == 0 {
            if cur_len == 0 { cur_start = i; }
            cur_len += 1;
            if cur_len > best_len { best_start = cur_start; best_len = cur_len; }
        } else {
            cur_len = 0;
        }
    }
    if best_len < 2 { best_start = usize::MAX; }
    let mut out = String::new();
    let mut i = 0;
    while i < 8 {
        if i == best_start {
            out.push_str("::");
            i += best_len;
            if i >= 8 && !out.ends_with("::") { out.push(':'); }
            continue;
        }
        if !out.is_empty() && !out.ends_with(':') { out.push(':'); }
        out.push_str(&format!("{:x}", g[i]));
        i += 1;
    }
    if out.is_empty() { out = "::".into(); }
    out
}
struct Net { version: u8, addr: u128, prefix: u32, zone: Option<String> }
fn parse_network(s: &str, strict: bool) -> Option<Net> {
    let parts: Vec<&str> = s.split('/').collect();
    if parts.len() != 2 { return None; }
    let (addr_s, pref_s) = (parts[0], parts[1]);
    if let Some(v4) = parse_ipv4(addr_s) {
        let prefix = if !pref_s.is_empty()
            && pref_s.bytes().all(|b| b.is_ascii_digit()) {
            let p: u32 = pref_s.parse().ok()?;
            if p > 32 { return None; }
            p
        } else if let Some(mask) = parse_ipv4(pref_s) {
            // Netmask (ones then zeros) or hostmask (zeros then ones).
            let ones = mask.count_ones();
            if mask == if ones == 0 { 0 } else { u32::MAX << (32 - ones) } {
                ones
            } else if mask == if ones == 0 { 0 }
                else { (1u32 << ones) - 1 } {
                32 - ones
            } else {
                return None;
            }
        } else {
            return None;
        };
        let masked = if prefix == 0 { 0 }
            else { v4 & (u32::MAX << (32 - prefix)) };
        if strict && masked != v4 { return None; }
        return Some(Net { version: 4, addr: masked as u128, prefix,
                          zone: None });
    }
    let (v6, zone) = parse_ipv6(addr_s)?;
    if pref_s.is_empty() || !pref_s.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let prefix: u32 = pref_s.parse().ok()?;
    if prefix > 128 { return None; }
    let masked = if prefix == 0 { 0 }
        else { v6 & (u128::MAX << (128 - prefix)) };
    if strict && masked != v6 { return None; }
    Some(Net { version: 6, addr: masked, prefix, zone })
}
fn net_canonical(n: &Net) -> String {
    match n.version {
        4 => {
            let a = n.addr as u32;
            format!("{}.{}.{}.{}/{}", a >> 24, (a >> 16) & 255,
                    (a >> 8) & 255, a & 255, n.prefix)
        }
        _ => match &n.zone {
            Some(z) => format!("{}%{}/{}", format_ipv6(n.addr), z, n.prefix),
            None => format!("{}/{}", format_ipv6(n.addr), n.prefix),
        },
    }
}
fn norm_used(block: &Value) -> String {
    if let Value::String(s) = block {
        if let Some(net) = parse_network(s, true) {
            if net.version == 6 { return net_canonical(&net); }
        }
        return s.clone();
    }
    py_str(block)
}
fn pick_free_64(vcn_blocks: &Value, used_blocks: &Value) -> Value {
    let used: std::collections::HashSet<String> =
        items_of(used_blocks).iter().map(norm_used).collect();
    for block in items_of(vcn_blocks) {
        let s = match &block { Value::String(s) => s, _ => continue };
        let net = match parse_network(s, true) {
            Some(n) if n.version == 6 => n,
            _ => continue,
        };
        if net.prefix > 64 { continue; }
        let count: u128 = 1u128 << (64 - net.prefix);
        for i in 0..count {
            let cand = Net { version: 6,
                             addr: net.addr | (i << 64),
                             prefix: 64, zone: net.zone.clone() };
            let text = net_canonical(&cand);
            if !used.contains(&text) { return json!(text); }
        }
    }
    Value::Null
}
fn type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(n) => if n.is_f64() { "float" } else { "int" },
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}
/// (version, value) or error reason string.
fn parse_ip(ip: &Value) -> Result<(u8, u128), String> {
    let s = match ip {
        Value::String(s) => s.clone(),
        other => return Err(format!(
            "'{}' does not appear to be an IPv4 or IPv6 address",
            py_str(other))),
    };
    if let Some(v4) = parse_ipv4(&s) {
        return Ok((4, v4 as u128));
    }
    if let Some((v6, _zone)) = parse_ipv6(&s) {
        return Ok((6, v6));
    }
    Err(format!("'{}' does not appear to be an IPv4 or IPv6 address", s))
}
fn nd_digit_value(c: char) -> Option<u32> {
    if c.is_ascii_digit() { return Some(c as u32 - '0' as u32); }
    const BLOCKS: &[u32] = &[
        0x660, 0x6F0, 0x7C0, 0x966, 0x9E6, 0xA66, 0xAE6, 0xB66, 0xBE6,
        0xC66, 0xCE6, 0xD66, 0xDE6, 0xE50, 0xED0, 0xF20, 0x1040, 0x1090,
        0x17E0, 0x1810, 0x1946, 0x19D0, 0x1A80, 0x1A90, 0x1B50, 0x1BB0,
        0x1C40, 0x1C50, 0xA620, 0xA8D0, 0xA900, 0xA9D0, 0xA9F0, 0xAA50,
        0xABF0, 0xFF10];
    let cp = c as u32;
    for b in BLOCKS {
        if cp >= *b && cp <= b + 9 { return Some(cp - b); }
    }
    None
}
fn ip_matches_prefix(ip: &Value, prefix: &Value) -> Value {
    if prefix.is_null() { return json!([true, null]); }
    let p_raw = match prefix {
        Value::String(s) => s.clone(),
        other => return json!([false, format!(
            "网段前缀须为字符串，收到 {}", type_name(other))]),
    };
    let p = p_raw.trim().to_string();
    if p.is_empty() { return json!([true, null]); }
    if p.contains('/') {
        let net = match parse_network(&p, false) {
            Some(n) => n,
            None => return json!([false, format!(
                "网段前缀格式非法：{} 不是有效 CIDR（'{}' does not appear \
                 to be an IPv4 or IPv6 network）",
                py_repr(&json!(p)), p)]),
        };
        let (version, value) = match parse_ip(ip) {
            Ok(x) => x,
            Err(e) => return json!([false, format!(
                "IP 地址格式非法：{}（{}）", py_repr(ip), e)]),
        };
        if version != net.version { return json!([false, null]); }
        let bits = if version == 4 { 32 } else { 128 };
        let masked = if net.prefix == 0 { 0 }
            else { value & (u128::MAX << (bits - net.prefix)) };
        // net.addr for v4 stored in low 32 bits; masked likewise.
        return json!([masked == net.addr, null]);
    }
    let trimmed = p.trim_end_matches('.');
    let parts: Vec<&str> = trimmed.split('.').collect();
    if parts.is_empty() || parts.len() > 4 {
        return json!([false, format!(
            "网段前缀格式非法：{} 须为 1–4 段点分十进制",
            py_repr(&json!(p)))]);
    }
    let mut values: Vec<u64> = Vec::new();
    for part in &parts {
        // Python str.isdigit approx: all chars numeric; int() then
        // only succeeds for decimal-digit (Nd) chars.
        if part.is_empty() || !part.chars().all(|c| c.is_numeric()) {
            return json!([false, format!(
                "网段前缀格式非法：{} 每段须为 0–255 的数字",
                py_repr(&json!(p)))]);
        }
        let mut v: u64 = 0;
        let mut ok = true;
        for c in part.chars() {
            match nd_digit_value(c) {
                Some(d) => v = (v * 10 + d as u64).min(1_000_000),
                None => { ok = false; break; }
            }
        }
        if !ok {
            return json!([false, format!(
                "网段前缀格式非法：{} 每段须为 0–255 的数字",
                py_repr(&json!(p)))]);
        }
        values.push(v);
    }
    if values.iter().any(|v| *v > 255) {
        return json!([false, format!(
            "网段前缀格式非法：{} 每段须在 0–255 之间",
            py_repr(&json!(p)))]);
    }
    let (version, value) = match parse_ip(ip) {
        Ok(x) => x,
        Err(e) => return json!([false, format!(
            "IP 地址格式非法：{}（{}）", py_repr(ip), e)]),
    };
    if version != 4 { return json!([false, null]); }
    let octets = [(value >> 24) & 255, (value >> 16) & 255,
                  (value >> 8) & 255, value & 255];
    let hit = values.iter().enumerate()
        .all(|(i, v)| octets[i] == *v as u128);
    json!([hit, null])
}
fn validate_ipv6_create(vnic_id: &Value, ip: &Value) -> Value {
    if !ip.is_null() {
        let s = py_str(ip);
        if parse_ipv6(&s).is_none() {
            return json!([false, format!(
                "IPv6 地址格式非法：{}", py_repr(ip))]);
        }
    }
    let mut args = vec![json!("network"), json!("ipv6"), json!("create"),
                        json!("--vnic-id"), json!(py_str(vnic_id))];
    if truthy(ip) {
        args.push(json!("--ip-address"));
        args.push(match ip {
            Value::String(s) => json!(s),
            other => json!(py_str(other)),
        });
    }
    json!([true, args])
}
fn attach_public_ips(instances: &Value, results: &Value) -> Value {
    let empty = serde_json::Map::new();
    let results = results.as_object().unwrap_or(&empty);
    Value::Array(items_of(instances).into_iter().map(|inst| {
        let mut item = match &inst {
            Value::Object(m) => m.clone(),
            _ => serde_json::Map::new(),
        };
        let state = str_or_empty(&field(&inst, "lifecycle-state"))
            .to_uppercase();
        let iid = field(&inst, "id");
        let public = if state == "TERMINATED" || state == "TERMINATING"
            || !truthy(&iid) {
            Value::Null
        } else if let Value::String(k) = &iid {
            results.get(k).cloned().unwrap_or(Value::Null)
        } else {
            Value::Null
        };
        item.insert("public-ip".into(), public);
        Value::Object(item)
    }).collect())
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "simplify_vnics" => simplify_vnics(&f("items")),
        "public_ip_of" => public_ip_of(&f("vnics")),
        "simplify_public_ips" => simplify_public_ips(&f("items")),
        "unbound_reserved" => unbound_reserved(&f("items")),
        "simplify_private_ips" => simplify_private_ips(&f("items")),
        "primary_of" => primary_of(&f("items"), &f("kind"), &f("id_value")),
        "instance_ipv6" => instance_ipv6(&f("items")),
        "has_default_ipv6_route" => has_default_ipv6_route(&f("rules")),
        "has_ipv6_egress" => has_ipv6_egress(&f("rules")),
        "pick_free_64" => pick_free_64(&f("vcn_blocks"), &f("used_blocks")),
        "ip_matches_prefix" => ip_matches_prefix(&f("ip"), &f("prefix")),
        "validate_ipv6_create" => validate_ipv6_create(&f("vnic_id"),
                                                       &f("ip")),
        "attach_public_ips" => attach_public_ips(&f("instances"),
                                                 &f("results")),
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
        Ok(v) => {
            if get(&v, "schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match dispatch(op, &input) {
                        Some(r) => (0, json!({"schema_version": 1, "op": op, "ok": true, "result": r})),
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn simplify_and_primary() {
        let vnics = json!([
            {"id": "vnic-1", "display-name": "a", "public-ip": "203.0.113.1",
             "private-ip": "10.0.0.1", "is-primary": false, "extra": 1},
            {"id": "vnic-2", "public-ip": "203.0.113.2",
             "is-primary": true}]);
        assert_eq!(simplify_vnics(&vnics)[0]["public-ip"],
                   json!("203.0.113.1"));
        assert_eq!(public_ip_of(&vnics), json!("203.0.113.2"));
        assert_eq!(public_ip_of(&json!([])), Value::Null);
        let pubs = json!([
            {"id": "ip-1", "lifetime": "RESERVED",
             "assigned-entity-id": null},
            {"id": "ip-2", "lifetime": "RESERVED",
             "assigned-entity-id": "vnic-1"},
            {"id": "ip-3", "lifetime": "EPHEMERAL"}]);
        let unbound = unbound_reserved(&pubs);
        assert_eq!(unbound.as_array().unwrap().len(), 1);
        assert_eq!(unbound[0]["id"], json!("ip-1"));
        assert_eq!(primary_of(&vnics, &json!("instance"), &json!("inst-1"))[0],
                   json!(true));
        assert_eq!(primary_of(&json!([]), &json!("vnic"), &json!("vnic-9")),
                   json!([false, "VNIC vnic-9 没有主内网 IP"]));
        assert_eq!(instance_ipv6(&json!([{"ip-address": ""},
                                         {"ip-address": "2001:db8::1"}])),
                   json!("2001:db8::1"));
    }
    #[test]
    fn route_and_egress() {
        assert_eq!(has_default_ipv6_route(&json!([
            {"destination": "::/0"}])), json!(true));
        assert_eq!(has_default_ipv6_route(&json!([
            {"destination": "::/0", "destination-type": "SERVICE_CIDR_BLOCK"}])),
            json!(false));
        assert_eq!(has_ipv6_egress(&json!([
            {"destination": "::/0", "protocol": "all"}])), json!(true));
        assert_eq!(has_ipv6_egress(&json!([
            {"destination": "::/0", "protocol": 0}])), json!(true));
        assert_eq!(has_ipv6_egress(&json!([
            {"destination": "::/0", "protocol": false}])), json!(true));
        assert_eq!(has_ipv6_egress(&json!([
            {"destination": "0.0.0.0/0", "protocol": "all"}])),
            json!(false));
    }
    #[test]
    fn pick_free_and_prefix() {
        assert_eq!(pick_free_64(&json!(["2001:db8::/63"]),
                                 &json!(["2001:db8::/64"])),
                   json!("2001:db8:0:1::/64"));
        assert_eq!(pick_free_64(&json!(["2001:db8::/64"]),
                                 &json!(["2001:0db8:0000::/64"])),
                   Value::Null);
        assert_eq!(pick_free_64(&json!(["bad", "203.0.113.0/24",
                                         "2001:db8::/65",
                                         "2001:db9::/64"]), &json!([])),
                   json!("2001:db9::/64"));
        assert_eq!(ip_matches_prefix(&json!("203.0.113.7"),
                                     &json!("203.0.113")),
                   json!([true, null]));
        assert_eq!(ip_matches_prefix(&json!("203.0.114.7"),
                                     &json!("203.0.113.0/24")),
                   json!([false, null]));
        assert_eq!(ip_matches_prefix(&json!("2001:db8::1"),
                                     &json!("2001:db8::/32")),
                   json!([true, null]));
        assert_eq!(ip_matches_prefix(&json!("203.0.113.7"),
                                     &json!("203.0.999"))[0], json!(false));
        assert_eq!(ip_matches_prefix(&json!("203.0.113.7"), &Value::Null),
                   json!([true, null]));
    }
    #[test]
    fn ipv6_create_and_attach() {
        assert_eq!(validate_ipv6_create(&json!("vnic-1"),
                                        &json!("2001:db8::5")),
                   json!([true, ["network", "ipv6", "create", "--vnic-id",
                                 "vnic-1", "--ip-address", "2001:db8::5"]]));
        assert_eq!(validate_ipv6_create(&json!("vnic-1"),
                                        &json!("203.0.113.1"))[0],
                   json!(false));
        assert_eq!(validate_ipv6_create(&json!("vnic-1"), &Value::Null),
                   json!([true, ["network", "ipv6", "create", "--vnic-id",
                                 "vnic-1"]]));
        let out = attach_public_ips(&json!([
            {"id": "inst-1", "lifecycle-state": "RUNNING"},
            {"id": "inst-2", "lifecycle-state": "TERMINATED"},
            {"id": "inst-3", "lifecycle-state": "STOPPED"}]),
            &json!({"inst-1": "203.0.113.1", "inst-2": "203.0.113.2"}));
        assert_eq!(out[0]["public-ip"], json!("203.0.113.1"));
        assert_eq!(out[1]["public-ip"], Value::Null);
        assert_eq!(out[2]["public-ip"], Value::Null);
    }
}
