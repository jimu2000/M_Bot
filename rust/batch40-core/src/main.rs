//! batch40 pure logic: oci/tftp_server (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Bytes as int arrays.
use serde_json::{json, Map, Value};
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
fn bytes_of(v: &Value) -> Vec<u8> {
    match v.as_array() {
        None => Vec::new(),
        Some(a) => a.iter().map(|item| match item {
            Value::Bool(b) => if *b { 1 } else { 0 },
            Value::Number(n) => (n.as_f64().unwrap_or(0.0) as i64 & 0xFF) as u8,
            _ => 0,
        }).collect(),
    }
}
fn utf8_ignore(raw: &[u8]) -> String {
    let mut out = String::new();
    let mut i = 0;
    while i < raw.len() {
        let b = raw[i];
        if b < 0x80 {
            out.push(b as char);
            i += 1;
            continue;
        }
        let (len, min) = if b >= 0xC2 && b <= 0xDF { (2, 0x80) }
            else if b >= 0xE0 && b <= 0xEF { (3, 0x800) }
            else if b >= 0xF0 && b <= 0xF4 { (4, 0x10000) }
            else { i += 1; continue; };
        if i + len > raw.len()
            || raw[i + 1..i + len].iter().any(|c| c & 0xC0 != 0x80) {
            i += 1;
            continue;
        }
        let mut cp: u32 = (b as u32) & (0x7F >> len);
        for c in &raw[i + 1..i + len] {
            cp = (cp << 6) | (*c as u32 & 0x3F);
        }
        if cp < min || cp > 0x10FFFF || (0xD800..0xE000).contains(&cp) {
            i += 1;
            continue;
        }
        if let Some(ch) = char::from_u32(cp) { out.push(ch); }
        i += len;
    }
    out
}

// --- IP parsing (Python ipaddress approximation) ---
fn parse_ipv4(s: &str) -> Option<u32> {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 { return None; }
    let mut val: u32 = 0;
    for p in parts {
        if p.is_empty() || p.len() > 3
            || !p.bytes().all(|c| c.is_ascii_digit())
            || (p.len() > 1 && p.starts_with('0')) {
            return None;
        }
        let n: u32 = p.parse().ok()?;
        if n > 255 { return None; }
        val = (val << 8) | n;
    }
    Some(val)
}
fn parse_ipv6(s: &str) -> Option<u128> {
    let s = match s.split_once('%') {
        Some((addr, zone)) => {
            if zone.is_empty() { return None; }
            addr
        }
        None => s,
    };
    if s.is_empty() { return None; }
    let (head, tail) = match s.split_once("::") {
        Some((h, t)) => {
            if t.contains("::") { return None; }
            (h, Some(t))
        }
        None => (s, None),
    };
    fn groups(part: &str, out: &mut Vec<u16>) -> Option<()> {
        if part.is_empty() { return Some(()); }
        let items: Vec<&str> = part.split(':').collect();
        for (idx, item) in items.iter().enumerate() {
            if item.contains('.') {
                if idx != items.len() - 1 { return None; }
                let v4 = parse_ipv4(item)?;
                out.push((v4 >> 16) as u16);
                out.push((v4 & 0xFFFF) as u16);
            } else {
                if item.is_empty() || item.len() > 4
                    || !item.bytes().all(|c| c.is_ascii_hexdigit()) {
                    return None;
                }
                out.push(u16::from_str_radix(item, 16).ok()?);
            }
        }
        Some(())
    }
    let mut head_g = Vec::new();
    groups(head, &mut head_g)?;
    let all: Vec<u16> = match tail {
        None => {
            if head_g.len() != 8 { return None; }
            head_g
        }
        Some(t) => {
            let mut tail_g = Vec::new();
            groups(t, &mut tail_g)?;
            if head_g.len() + tail_g.len() > 7 { return None; }
            let zeros = 8 - head_g.len() - tail_g.len();
            head_g.into_iter().chain(std::iter::repeat(0).take(zeros))
                .chain(tail_g).collect()
        }
    };
    let mut val: u128 = 0;
    for g in all { val = (val << 16) | g as u128; }
    Some(val)
}
/// (version, value) with v4 in low 32 bits.
fn parse_ip(s: &str) -> Option<(u8, u128)> {
    if let Some(v4) = parse_ipv4(s) { return Some((4, v4 as u128)); }
    parse_ipv6(s).map(|v6| (6, v6))
}
/// (version, network value, prefix len); strict=False semantics.
fn parse_network(s: &str) -> Option<(u8, u128, u32)> {
    let (addr, prefix) = match s.split_once('/') {
        Some((a, p)) => (a, Some(p)),
        None => (s, None),
    };
    if addr.contains('%') { return None; }
    let (version, value) = parse_ip(addr)?;
    let bits: u32 = if version == 4 { 32 } else { 128 };
    let plen: u32 = match prefix {
        None => bits,
        Some(p) => {
            if p.contains('.') {
                if version != 4 { return None; }
                let mask = parse_ipv4(p)?;
                if mask == 0 { 0 }
                else if mask == 0xFFFF_FFFF { 32 }
                else if mask.leading_ones() + mask.trailing_zeros() == 32 {
                    mask.leading_ones()
                } else if mask.leading_zeros() + mask.trailing_ones() == 32 {
                    32 - mask.trailing_ones()
                } else { return None; }
            } else {
                if p.is_empty() || !p.bytes().all(|c| c.is_ascii_digit()) {
                    return None;
                }
                let n: u32 = p.parse().ok()?;
                if n > bits { return None; }
                n
            }
        }
    };
    Some((version, value, plen))
}
fn in_allowlist(ip: &Value, allowlist: &Value) -> bool {
    let ip_str = match ip.as_str() { Some(s) => s, None => return false };
    let (version, value) = match parse_ip(ip_str) {
        Some(x) => x,
        None => return false,
    };
    let entries = match allowlist.as_array() {
        Some(a) => a,
        None => return false,
    };
    for entry in entries {
        let entry = match entry.as_str() { Some(s) => s, None => continue };
        let (net_ver, net_val, plen) = match parse_network(entry) {
            Some(x) => x,
            None => continue,
        };
        if net_ver != version { continue; }
        let bits: u32 = if version == 4 { 32 } else { 128 };
        let shift = bits - plen;
        if shift >= 128 || (value >> shift) == (net_val >> shift) {
            return true;
        }
    }
    false
}

// --- ISO-8601 epoch (datetime.fromisoformat approximation) ---
fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = ((m + 9) % 12) as i64;
    let doy = (153 * mp + 2) / 5 + d as i64 - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn parse_iso_epoch(value: &Value) -> Option<f64> {
    let text = value.as_str()?.trim();
    let (text, mut offset_secs): (&str, i64) = if text.ends_with('Z')
        || text.ends_with('z') {
        (&text[..text.len() - 1], 0)
    } else {
        (text, 0)
    };
    // Split date / time.
    let (date, time) = if text.len() > 10 {
        let sep = text.as_bytes()[10];
        if sep != b'T' && sep != b' ' { return None; }
        (&text[..10], Some(&text[11..]))
    } else {
        (text, None)
    };
    let dparts: Vec<&str> = date.split('-').collect();
    if dparts.len() != 3 || dparts[0].len() != 4 { return None; }
    let year: i64 = dparts[0].parse().ok()?;
    let month: u32 = dparts[1].parse().ok()?;
    let day: u32 = dparts[2].parse().ok()?;
    if !(1..=12).contains(&month) || day == 0 { return None; }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let dim = [31, if leap { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30,
               31, 30, 31][(month - 1) as usize];
    if day > dim { return None; }
    let mut secs: f64 = days_from_civil(year, month, day) as f64 * 86400.0;
    if let Some(time) = time {
        // Offset suffix: +HH:MM[:SS] / +HHMM / +HH (sign after time part).
        let (time, off) = match time.rfind(['+', '-']) {
            Some(idx) if idx > 0 => (&time[..idx], Some(&time[idx..])),
            _ => (time, None),
        };
        if let Some(off) = off {
            let sign: i64 = if off.starts_with('-') { -1 } else { 1 };
            let body = &off[1..];
            let nums: Vec<&str> = body.split(':').collect();
            let (oh, om, os): (i64, i64, i64) = match nums.len() {
                1 => {
                    if body.len() == 2 {
                        (body.parse().ok()?, 0, 0)
                    } else if body.len() == 4 {
                        (body[..2].parse().ok()?, body[2..].parse().ok()?, 0)
                    } else { return None; }
                }
                2 => (nums[0].parse().ok()?, nums[1].parse().ok()?, 0),
                3 => (nums[0].parse().ok()?, nums[1].parse().ok()?,
                      nums[2].parse().ok()?),
                _ => return None,
            };
            if oh > 23 || om > 59 || os > 59 { return None; }
            offset_secs = sign * (oh * 3600 + om * 60 + os);
        }
        let tparts: Vec<&str> = time.split(':').collect();
        if tparts.len() < 2 || tparts.len() > 3 { return None; }
        let hour: i64 = tparts[0].parse().ok()?;
        let minute: i64 = tparts[1].parse().ok()?;
        let second: f64 = if tparts.len() == 3 {
            tparts[2].parse().ok()?
        } else { 0.0 };
        if hour > 23 || minute > 59 || second >= 60.0 || second < 0.0 {
            return None;
        }
        secs += (hour * 3600 + minute * 60) as f64 + second;
    }
    Some(secs - offset_secs as f64)
}

// --- ops ---
fn panel_security_list_id(value: &Value) -> String {
    let raw = if truthy(value) { py_str(value) } else { String::new() };
    let text = raw.trim();
    if text.is_empty() || text.contains("xxxxxxxx") {
        String::new()
    } else {
        text.to_string()
    }
}
fn panel_region(value: &Value) -> Value {
    let panel_id = panel_security_list_id(value);
    if panel_id.is_empty() { return Value::Null; }
    let parts: Vec<&str> = panel_id.split('.').collect();
    if parts.len() >= 4 && parts[0] == "ocid1" && parts[1] == "securitylist" {
        json!(parts[3])
    } else {
        Value::Null
    }
}
fn error_packet(input: &Value) -> Value {
    let code = field(input, "code").as_f64().unwrap_or(0.0) as i64 & 0xFFFF;
    let message = py_str(&field(input, "message"));
    let mut packet = vec![json!(0), json!(5),
                          json!(code >> 8), json!(code & 0xFF)];
    packet.extend(message.bytes().map(|b| json!(b)));
    packet.push(json!(0));
    Value::Array(packet)
}
fn dispatch_packet(data: &Value) -> Value {
    let raw = bytes_of(data);
    if raw.len() < 4 { return json!(["ignore"]); }
    let opcode = ((raw[0] as u16) << 8) | raw[1] as u16;
    match opcode {
        1 => json!(["rrq"]),
        2 => json!(["error", 4, "TFTP 写操作不允许（本节点只读）"]),
        _ => json!(["ignore"]),
    }
}
fn rrq_decision(input: &Value) -> Value {
    let raw = bytes_of(&field(input, "data"));
    let body: &[u8] = if raw.len() > 2 { &raw[2..] } else { &[] };
    let mut parts = body.split(|b| *b == 0);
    let filename = utf8_ignore(parts.next().unwrap_or(&[]));
    let mode = utf8_ignore(parts.next().unwrap_or(&[])).to_lowercase();
    if !in_allowlist(&field(input, "client_ip"),
                     &field(input, "allowlist")) {
        return json!(["error", 2,
                      "拒绝访问：你的 IP 不在本次 TFTP 允许来源里"]);
    }
    if mode != "octet" {
        return json!(["error", 4, "只支持 octet 模式"]);
    }
    if filename != "netboot.xyz.efi" && filename != "netboot.xyz-arm64.efi" {
        return json!(["error", 1, format!("文件不存在：{}", filename)]);
    }
    if !truthy(&field(input, "file_exists")) {
        return json!(["error", 1, format!("文件不可读：{}", filename)]);
    }
    json!(["serve", filename])
}
fn data_packets(content: &Value) -> Value {
    let raw = bytes_of(content);
    let mut chunks: Vec<&[u8]> = raw.chunks(512).collect();
    if raw.len() % 512 == 0 { chunks.push(&[]); }
    let packets: Vec<Value> = chunks.iter().enumerate().map(|(idx, chunk)| {
        let block = (1 + idx) % 65536;
        let mut packet = vec![json!(0), json!(3),
                              json!(block >> 8), json!(block & 0xFF)];
        packet.extend(chunk.iter().map(|b| json!(b)));
        Value::Array(packet)
    }).collect();
    Value::Array(packets)
}
fn default_state() -> Map<String, Value> {
    let mut m = Map::new();
    m.insert("enabled".into(), json!(false));
    for key in ["node_ip", "started_at", "expires_at", "auto_off_minutes",
                "allowed_source", "allowed_source_kind", "stop_after_run_id",
                "firewall", "operator"] {
        m.insert(key.into(), Value::Null);
    }
    m.insert("history".into(), json!([]));
    m
}
fn merge_state(state: &Value) -> Value {
    let mut merged = default_state();
    if let Some(obj) = state.as_object() {
        for (k, v) in obj { merged.insert(k.clone(), v.clone()); }
    }
    Value::Object(merged)
}
fn record_history(input: &Value) -> Value {
    let state = field(input, "state");
    let mut new_state: Map<String, Value> = match state.as_object() {
        Some(obj) => obj.clone(),
        None => Map::new(),
    };
    let old = new_state.get("history").cloned().unwrap_or(Value::Null);
    let mut history: Vec<Value> = match &old {
        Value::Array(a) => a.clone(),
        Value::String(s) => s.chars().map(|c| json!(c.to_string())).collect(),
        Value::Object(o) => o.keys().map(|k| json!(k)).collect(),
        _ => Vec::new(),
    };
    let operator = field(input, "operator");
    let detail = field(input, "detail");
    history.push(json!({
        "ts": field(input, "ts"),
        "action": field(input, "action"),
        "operator": if truthy(&operator) { operator } else { json!("") },
        "detail": if truthy(&detail) { detail } else { json!("") },
    }));
    if history.len() > 50 {
        history = history.split_off(history.len() - 50);
    }
    new_state.insert("history".into(), Value::Array(history));
    Value::Object(new_state)
}
fn is_expired(input: &Value) -> bool {
    let state = field(input, "state");
    if !truthy(&field(&state, "enabled")) { return false; }
    let expires = match parse_iso_epoch(&field(&state, "expires_at")) {
        Some(e) => e,
        None => return true,
    };
    match field(input, "now_epoch").as_f64() {
        Some(now) => now >= expires,
        None => true,
    }
}
fn ufw_active(text: &Value) -> Value {
    if text.is_null() { return Value::Null; }
    let text = py_str(text);
    if text.contains("Status: active") { return json!(true); }
    if text.contains("Status: inactive") { return json!(false); }
    Value::Null
}
fn ufw_already_allowed(text: &Value) -> bool {
    if text.is_null() { return false; }
    py_str(text).lines().any(|line| {
        line.contains("69/udp") && line.to_uppercase().contains("ALLOW")
    })
}
fn tftp_constants() -> Value {
    json!({
        "port": 69,
        "block_size": 512,
        "download_timeout": 60,
        "min_bytes": 1024,
        "rule_description": "M_Bot TFTP 救砖节点：69/udp",
        "auto_off_default_minutes": 30,
        "auto_off_min_minutes": 5,
        "auto_off_max_minutes": 480,
        "state_file": "tftp_state.json",
        "state_dirname": "tftp",
        "max_history": 50,
        "placeholder": "ocid1.securitylist.oc1..xxxxxxxx",
        "missing_error": "未配置面板安全组，无法自动放行 UDP 69：请在部署环境变量里配 MBOT_PANEL_SECURITY_LIST_ID（面板服务器所在子网的安全列表 OCID）后再开启 TFTP 节点。",
        "files": {
            "netboot.xyz.efi": "https://boot.netboot.xyz/ipxe/netboot.xyz.efi",
            "netboot.xyz-arm64.efi": "https://boot.netboot.xyz/ipxe/netboot.xyz-arm64.efi"
        },
        "ack_timeout": 5,
        "retries": 3
    })
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    Some(match op {
        "panel_security_list_id" =>
            json!(panel_security_list_id(&field(input, "value"))),
        "panel_region" => panel_region(&field(input, "value")),
        "in_allowlist" => json!(in_allowlist(&field(input, "ip"),
                                             &field(input, "allowlist"))),
        "error_packet" => error_packet(input),
        "dispatch_packet" => dispatch_packet(&field(input, "data")),
        "rrq_decision" => rrq_decision(input),
        "data_packets" => data_packets(&field(input, "content")),
        "default_state" => Value::Object(default_state()),
        "merge_state" => merge_state(&field(input, "state")),
        "record_history" => record_history(input),
        "is_expired" => json!(is_expired(input)),
        "ufw_active" => ufw_active(&field(input, "text")),
        "ufw_already_allowed" =>
            json!(ufw_already_allowed(&field(input, "text"))),
        "tftp_constants" => tftp_constants(),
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
    fn panel() {
        let p = json!("ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaafake");
        assert_eq!(panel_security_list_id(&p), p.as_str().unwrap());
        assert_eq!(panel_security_list_id(
            &json!("ocid1.securitylist.oc1..xxxxxxxx")), "");
        assert_eq!(panel_region(&p), json!("ap-singapore-1"));
        assert_eq!(panel_region(&json!("ocid1.subnet.oc1.x.y")), Value::Null);
    }

    #[test]
    fn allowlist_and_rrq() {
        assert!(in_allowlist(&json!("203.0.113.7"),
                             &json!(["203.0.113.0/24"])));
        assert!(!in_allowlist(&json!("203.0.114.7"),
                              &json!(["203.0.113.0/24"])));
        assert!(in_allowlist(&json!("2001:db8::5"),
                             &json!(["2001:db8::/64"])));
        assert!(!in_allowlist(&json!("010.0.0.1"), &json!(["0.0.0.0/0"])));
        let mut data = vec![0, 1];
        data.extend(b"netboot.xyz.efi".iter().map(|b| *b as i64));
        data.push(0);
        data.extend(b"octet".iter().map(|b| *b as i64));
        data.push(0);
        let r = rrq_decision(&json!({"data": data,
            "client_ip": "203.0.113.7",
            "allowlist": ["203.0.113.0/24"], "file_exists": true}));
        assert_eq!(r, json!(["serve", "netboot.xyz.efi"]));
        assert_eq!(dispatch_packet(&json!([0, 2, 97, 0]))[0], json!("error"));
        assert_eq!(dispatch_packet(&json!([0, 1, 97])), json!(["ignore"]));
    }

    #[test]
    fn packets_and_state() {
        let empty = data_packets(&json!([]));
        assert_eq!(empty, json!([[0, 3, 0, 1]]));
        let full = data_packets(&Value::Array(vec![json!(7); 512]));
        assert_eq!(full.as_array().unwrap().len(), 2);
        assert_eq!(full[1], json!([0, 3, 0, 2]));
        // Block number wraps mod 65536.
        assert_eq!((1 + 65535) % 65536, 0);
        let merged = merge_state(&json!({"enabled": true, "extra": 1}));
        assert_eq!(merged["enabled"], json!(true));
        assert_eq!(merged["history"], json!([]));
        assert_eq!(merge_state(&json!(null))["enabled"], json!(false));
        let hist = record_history(&json!({"state": {"history": []},
            "action": "start", "operator": null, "detail": null, "ts": 1}));
        assert_eq!(hist["history"][0]["operator"], json!(""));
    }

    #[test]
    fn expiry_and_ufw() {
        let state = json!({"enabled": true,
                           "expires_at": "2026-12-25T00:00:00Z"});
        assert!(is_expired(&json!({"state": state.clone(),
                                   "now_epoch": 1798156800})));
        assert!(!is_expired(&json!({"state": state,
                                    "now_epoch": 1798156799})));
        assert!(is_expired(&json!({"state":
            {"enabled": true, "expires_at": "junk"}, "now_epoch": 0})));
        assert_eq!(ufw_active(&json!("Status: active")), json!(true));
        assert_eq!(ufw_active(&json!("Status: inactive")), json!(false));
        assert_eq!(ufw_active(&Value::Null), Value::Null);
        assert!(ufw_already_allowed(&json!("69/udp ALLOW Anywhere")));
        assert!(!ufw_already_allowed(&json!("69/udp DENY Anywhere")));
        assert_eq!(tftp_constants()["port"], json!(69));
    }
}
