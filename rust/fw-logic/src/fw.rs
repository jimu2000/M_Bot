//! Pure firewall logic ported from the public v3.9 reference
//! (oci/firewall.py + oci/ssh_firewall.py). No execution, no network,
//! no system calls: values in, values out. Error strings mirror the
//! Python reference so differential fixtures match byte for byte.

use crate::json::{obj, Json};

pub const MAX_DESCRIPTION_LEN: usize = 255;

// ---------- IP / CIDR (mirrors Python ipaddress for our shapes) ----------

#[derive(Clone, Copy, PartialEq)]
pub enum Ip {
    V4(u32),
    V6(u128),
}

fn parse_ipv4(text: &str) -> Option<u32> {
    let parts: Vec<&str> = text.split('.').collect();
    if parts.len() != 4 {
        return None;
    }
    let mut addr: u32 = 0;
    for part in parts {
        if part.is_empty() || part.len() > 3 || !part.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        if part.len() > 1 && part.starts_with('0') {
            return None; // Python rejects leading zeros
        }
        let n: u32 = part.parse().ok()?;
        if n > 255 {
            return None;
        }
        addr = (addr << 8) | n;
    }
    Some(addr)
}

fn parse_ipv6(text: &str) -> Option<u128> {
    let (addr_part, _zone) = match text.split_once('%') {
        Some((a, z)) if !z.is_empty() => (a, Some(z)),
        _ => (text, None),
    };
    if addr_part.is_empty() {
        return None;
    }
    // Embedded IPv4 tail, e.g. ::ffff:203.0.113.1
    let mut groups_text = addr_part.to_string();
    if addr_part.contains('.') {
        let idx = addr_part.rfind(':')?;
        let v4 = parse_ipv4(&addr_part[idx + 1..])?;
        groups_text = format!(
            "{}:{:x}:{:x}",
            &addr_part[..idx],
            (v4 >> 16) & 0xffff,
            v4 & 0xffff
        );
    }
    let mut groups: Vec<u16> = Vec::new();
    if let Some((left, right)) = groups_text.split_once("::") {
        if right.contains("::") {
            return None;
        }
        let left_g: Vec<&str> = if left.is_empty() { vec![] } else { left.split(':').collect() };
        let right_g: Vec<&str> =
            if right.is_empty() { vec![] } else { right.split(':').collect() };
        if left_g.len() + right_g.len() > 7 {
            return None;
        }
        for g in &left_g {
            groups.push(parse_hex_group(g)?);
        }
        groups.extend(std::iter::repeat_n(0, 8 - left_g.len() - right_g.len()));
        for g in &right_g {
            groups.push(parse_hex_group(g)?);
        }
    } else {
        let parts: Vec<&str> = groups_text.split(':').collect();
        if parts.len() != 8 {
            return None;
        }
        for g in parts {
            groups.push(parse_hex_group(g)?);
        }
    }
    if groups.len() != 8 {
        return None;
    }
    let mut addr: u128 = 0;
    for g in groups {
        addr = (addr << 16) | g as u128;
    }
    Some(addr)
}

fn parse_hex_group(g: &str) -> Option<u16> {
    if g.is_empty() || g.len() > 4 || !g.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    u16::from_str_radix(g, 16).ok()
}

pub fn parse_ip(text: &str) -> Option<Ip> {
    if text.contains(':') {
        parse_ipv6(text).map(Ip::V6)
    } else {
        parse_ipv4(text).map(Ip::V4)
    }
}

fn format_ipv4(addr: u32) -> String {
    format!(
        "{}.{}.{}.{}",
        (addr >> 24) & 0xff,
        (addr >> 16) & 0xff,
        (addr >> 8) & 0xff,
        addr & 0xff
    )
}

fn format_ipv6(addr: u128) -> String {
    let groups: Vec<u16> = (0..8).map(|i| ((addr >> (112 - 16 * i)) & 0xffff) as u16).collect();
    // Longest run of >=2 zero groups compresses to "::" (Python rule).
    let (mut best_start, mut best_len) = (usize::MAX, 0usize);
    let (mut cur_start, mut cur_len) = (0usize, 0usize);
    for (i, g) in groups.iter().enumerate() {
        if *g == 0 {
            if cur_len == 0 {
                cur_start = i;
            }
            cur_len += 1;
            if cur_len > best_len {
                best_start = cur_start;
                best_len = cur_len;
            }
        } else {
            cur_len = 0;
        }
    }
    if best_len < 2 {
        return groups
            .iter()
            .map(|g| format!("{g:x}"))
            .collect::<Vec<_>>()
            .join(":");
    }
    let left: Vec<String> = groups[..best_start].iter().map(|g| format!("{g:x}")).collect();
    let right: Vec<String> = groups[best_start + best_len..]
        .iter()
        .map(|g| format!("{g:x}"))
        .collect();
    format!("{}::{}", left.join(":"), right.join(":"))
}

/// Python `ip_network(text, strict=False)` -> canonical "addr/prefix".
fn parse_network(text: &str) -> Option<(Ip, u32)> {
    let (addr_text, prefix_text) = match text.split_once('/') {
        Some((a, p)) => (a, Some(p)),
        None => (text, None),
    };
    let ip = parse_ip(addr_text)?;
    let (bits, default_prefix): (u32, u32) = match ip {
        Ip::V4(_) => (32, 32),
        Ip::V6(_) => (128, 128),
    };
    let prefix: u32 = match prefix_text {
        None => default_prefix,
        Some(p) => {
            if let Ok(n) = p.parse::<i64>() {
                if n < 0 || n as u32 > bits {
                    return None;
                }
                n as u32
            } else if matches!(ip, Ip::V4(_)) {
                // Netmask form 255.255.255.0
                let mask = parse_ipv4(p)?;
                let ones = mask.count_ones();
                let expected: u32 = if ones == 0 { 0 } else { u32::MAX << (32 - ones) };
                if mask != expected {
                    return None;
                }
                ones
            } else {
                return None;
            }
        }
    };
    let masked = match ip {
        Ip::V4(a) => {
            let mask: u32 = if prefix == 0 { 0 } else { u32::MAX << (32 - prefix) };
            Ip::V4(a & mask)
        }
        Ip::V6(a) => {
            let mask: u128 = if prefix == 0 { 0 } else { u128::MAX << (128 - prefix) };
            Ip::V6(a & mask)
        }
    };
    Some((masked, prefix))
}

fn format_network(ip: Ip, prefix: u32, zone: Option<&str>) -> String {
    match ip {
        Ip::V4(a) => format!("{}/{prefix}", format_ipv4(a)),
        Ip::V6(a) => match zone {
            Some(z) => format!("{}%{z}/{prefix}", format_ipv6(a)),
            None => format!("{}/{prefix}", format_ipv6(a)),
        },
    }
}

/// Port of normalize_source(). `source` is the raw JSON value.
pub fn normalize_source(source: Option<&Json>) -> Result<String, String> {
    let source = match source {
        None | Some(Json::Null) => return Err("来源 CIDR 不能为空".to_string()),
        Some(v) => v,
    };
    let text = source.py_str().trim().to_string();
    if text.is_empty() {
        return Err("来源 CIDR 不能为空".to_string());
    }
    let mut text = text;
    if !text.contains('/') {
        match parse_ip(&text) {
            Some(Ip::V4(_)) => text = format!("{text}/32"),
            Some(Ip::V6(_)) => text = format!("{text}/128"),
            None => {
                return Err(format!(
                    "来源格式非法：'{text}' 不是有效 IP 或 CIDR（'{text}' does not appear to be an IPv4 or IPv6 address）"
                ))
            }
        }
    }
    let zone = text
        .split_once('%')
        .and_then(|(_, rest)| rest.split('/').next())
        .filter(|z| !z.is_empty())
        .map(|z| z.to_string());
    match parse_network(&text) {
        Some((ip, prefix)) => Ok(format_network(ip, prefix, zone.as_deref())),
        None => Err(format!(
            "来源格式非法：'{text}' 不是有效 CIDR（'{text}' does not appear to be an IPv4 or IPv6 network）"
        )),
    }
}

fn source_is_ipv6(normalized: &str) -> bool {
    normalized.contains(':')
}

// ---------- validate_rule_input ----------

fn validate_port(v: &Json, name: &str) -> Result<i64, String> {
    match v {
        Json::Int(i) => {
            if !(1..=65535).contains(i) {
                Err(format!("{name}须在 1–65535 之间，收到 {i}"))
            } else {
                Ok(*i)
            }
        }
        other => Err(format!(
            "{name}须为 1–65535 的整数，收到 {}",
            other.py_repr()
        )),
    }
}

fn validate_icmp_field(v: Option<&Json>, name: &str) -> Result<Option<i64>, String> {
    match v {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Int(i)) => {
            if !(0..=255).contains(i) {
                Err(format!("{name}须在 0–255 之间，收到 {i}"))
            } else {
                Ok(Some(*i))
            }
        }
        Some(other) => Err(format!(
            "{name}须为 0–255 的整数，收到 {}",
            other.py_repr()
        )),
    }
}

/// Port of validate_rule_input(). Input is the request object.
pub fn validate_rule_input(req: &Json) -> Result<Json, String> {
    let protocol = req.get("protocol");
    if Json::is_null_or_missing(protocol) {
        return Err("协议不能为空（tcp / udp / icmp / all）".to_string());
    }
    let protocol = protocol.unwrap();
    let proto = protocol.py_str().trim().to_lowercase();
    let protocol_value_base = match proto.as_str() {
        "tcp" => "6",
        "udp" => "17",
        "icmp" => "1",
        "all" => "all",
        _ => {
            return Err(format!(
                "协议非法：{}（只支持 tcp / udp / icmp / all）",
                protocol.py_repr()
            ))
        }
    };
    let stateless = match req.get("stateless") {
        None => false,
        Some(Json::Bool(b)) => *b,
        Some(other) => {
            return Err(format!(
                "stateless 须为布尔值，收到 {}",
                other.py_repr()
            ))
        }
    };
    let mut desc = String::new();
    if let Some(d) = req.get("description") {
        if !matches!(d, Json::Null) {
            match d {
                Json::Str(s) => {
                    desc = s.trim().to_string();
                    let len = desc.chars().count();
                    if len > MAX_DESCRIPTION_LEN {
                        return Err(format!(
                            "描述过长（最多 {MAX_DESCRIPTION_LEN} 字符，收到 {len} 字符）"
                        ));
                    }
                }
                other => {
                    return Err(format!(
                        "描述须为字符串，收到 {}",
                        other.py_type_name()
                    ))
                }
            }
        }
    }
    let normalized_source = normalize_source(req.get("source"))?;
    let mut protocol_value = protocol_value_base.to_string();
    if proto == "icmp" && source_is_ipv6(&normalized_source) {
        protocol_value = "58".to_string();
    }
    let mut rule: Vec<(String, Json)> = vec![
        ("protocol".into(), Json::Str(protocol_value)),
        ("source".into(), Json::Str(normalized_source)),
        ("source-type".into(), Json::Str("CIDR_BLOCK".into())),
        ("is-stateless".into(), Json::Bool(stateless)),
    ];
    if !desc.is_empty() {
        rule.push(("description".into(), Json::Str(desc)));
    }
    let port_min = req.get("port_min");
    let port_max = req.get("port_max");
    let require_ports = match req.get("require_ports") {
        Some(Json::Bool(b)) => *b,
        _ => true,
    };
    match proto.as_str() {
        "tcp" | "udp" => {
            if Json::is_null_or_missing(port_min)
                && Json::is_null_or_missing(port_max)
                && !require_ports
            {
                // No port range = all ports (delete-match only).
            } else {
                if Json::is_null_or_missing(port_min) || Json::is_null_or_missing(port_max) {
                    return Err(format!(
                        "{} 规则必须指定端口范围（port_min / port_max）",
                        proto.to_uppercase()
                    ));
                }
                let lo = validate_port(port_min.unwrap(), "port_min")?;
                let hi = validate_port(port_max.unwrap(), "port_max")?;
                if lo > hi {
                    return Err(format!(
                        "端口范围非法：port_min（{lo}）大于 port_max（{hi}）"
                    ));
                }
                let key = if proto == "tcp" { "tcp-options" } else { "udp-options" };
                rule.push((
                    key.into(),
                    obj(vec![(
                        "destination-port-range",
                        obj(vec![("min", Json::Int(lo)), ("max", Json::Int(hi))]),
                    )]),
                ));
            }
        }
        "icmp" => {
            if !Json::is_null_or_missing(port_min) || !Json::is_null_or_missing(port_max) {
                return Err("ICMP 规则不能指定端口范围".to_string());
            }
            let icmp_type = validate_icmp_field(req.get("icmp_type"), "icmp_type")?;
            let icmp_code = validate_icmp_field(req.get("icmp_code"), "icmp_code")?;
            let mut opts: Vec<(String, Json)> = Vec::new();
            if let Some(t) = icmp_type {
                opts.push(("type".into(), Json::Int(t)));
            }
            if let Some(c) = icmp_code {
                opts.push(("code".into(), Json::Int(c)));
            }
            if !opts.is_empty() {
                rule.push(("icmp-options".into(), Json::Obj(opts)));
            }
        }
        _ => {
            if !Json::is_null_or_missing(port_min) || !Json::is_null_or_missing(port_max) {
                return Err("全部协议（all）规则不能指定端口范围".to_string());
            }
            if !Json::is_null_or_missing(req.get("icmp_type"))
                || !Json::is_null_or_missing(req.get("icmp_code"))
            {
                return Err("全部协议（all）规则不能指定 ICMP 类型/代码".to_string());
            }
        }
    }
    Ok(Json::Obj(rule))
}

// ---------- rule inspection ----------

fn str_field(rule: &Json, key: &str) -> String {
    match rule.get(key) {
        Some(v) if v.truthy() => v.py_str(),
        _ => String::new(),
    }
}

/// Port of _port_range_of().
pub fn port_range_of(rule: &Json) -> (Option<i64>, Option<i64>) {
    for key in ["tcp-options", "udp-options"] {
        let opts = rule.get(key);
        let range = opts.and_then(|o| o.get("destination-port-range"));
        let range = match range {
            Some(r) if r.truthy() => r,
            _ => continue,
        };
        let lo = range.get("min");
        let hi = range.get("max");
        if Json::is_null_or_missing(lo) && Json::is_null_or_missing(hi) {
            return (None, None);
        }
        match (lo.and_then(|v| v.py_int()), hi.and_then(|v| v.py_int())) {
            (Some(l), Some(h)) => return (Some(l), Some(h)),
            _ => return (None, None),
        }
    }
    (None, None)
}

pub fn protocol_name(rule: &Json) -> String {
    let value = str_field(rule, "protocol");
    match value.as_str() {
        "6" => "tcp".into(),
        "17" => "udp".into(),
        "1" | "58" => "icmp".into(),
        "all" => "all".into(),
        other => other.to_string(),
    }
}

/// Port of describe_rule().
pub fn describe_rule(rule: &Json) -> String {
    let proto = protocol_name(rule);
    let mut label = match proto.as_str() {
        "tcp" => "TCP".to_string(),
        "udp" => "UDP".to_string(),
        "icmp" => "ICMP".to_string(),
        "all" => "全部协议".to_string(),
        other => other.to_uppercase(),
    };
    if str_field(rule, "protocol") == "58" {
        label = "ICMPv6".to_string();
    }
    let source = str_field(rule, "source");
    let (lo, hi) = port_range_of(rule);
    let mut text = match proto.as_str() {
        "tcp" | "udp" => {
            let port_text = match (lo, hi) {
                (None, _) => "全部端口".to_string(),
                (Some(l), Some(h)) if l == h => format!("端口 {l}"),
                (Some(l), Some(h)) => format!("端口 {l}-{h}"),
                (Some(l), None) => format!("端口 {l}-None"),
            };
            format!("{label} 入方向：放行 {source} 访问{port_text}")
        }
        "icmp" => {
            let opts = rule.get("icmp-options");
            let ty = opts.and_then(|o| o.get("type"));
            let code = opts.and_then(|o| o.get("code"));
            let mut detail = String::new();
            if !Json::is_null_or_missing(ty) {
                detail = format!("（类型 {}", ty.unwrap().py_str());
                if !Json::is_null_or_missing(code) {
                    detail += &format!(" 代码 {}", code.unwrap().py_str());
                }
                detail += "）";
            }
            format!("{label} 入方向：放行 {source}{detail}")
        }
        _ => format!("{label} 入方向：放行 {source} 全部端口"),
    };
    let desc = str_field(rule, "description").trim().to_string();
    if !desc.is_empty() {
        text += &format!("（描述：{desc}）");
    }
    if matches!(rule.get("is-stateless"), Some(v) if v.truthy()) {
        text += "（无状态）";
    }
    text
}

/// Port of normalize_rule().
pub fn normalize_rule(rule: &Json) -> Json {
    let (lo, hi) = port_range_of(rule);
    let opts = rule.get("icmp-options");
    let int_or_null = |v: Option<i64>| v.map(Json::Int).unwrap_or(Json::Null);
    let raw_or_null = |v: Option<&Json>| v.cloned().unwrap_or(Json::Null);
    obj(vec![
        ("id", raw_or_null(rule.get("id"))),
        (
            "direction",
            Json::Str({
                let d = str_field(rule, "direction");
                if d.is_empty() { "INGRESS".into() } else { d }
            }),
        ),
        ("protocol", Json::Str(protocol_name(rule))),
        ("protocol_value", Json::Str(str_field(rule, "protocol"))),
        ("port_min", int_or_null(lo)),
        ("port_max", int_or_null(hi)),
        ("icmp_type", raw_or_null(opts.and_then(|o| o.get("type")))),
        ("icmp_code", raw_or_null(opts.and_then(|o| o.get("code")))),
        ("source", Json::Str(str_field(rule, "source"))),
        ("source_type", Json::Str(str_field(rule, "source-type"))),
        ("description", Json::Str(str_field(rule, "description"))),
        (
            "is_stateless",
            Json::Bool(matches!(rule.get("is-stateless"), Some(v) if v.truthy())),
        ),
        ("summary", Json::Str(describe_rule(rule))),
    ])
}

fn options_equal(a: &Json, b: &Json) -> bool {
    for key in ["tcp-options", "udp-options", "icmp-options"] {
        let a_opts = a.get(key);
        let b_opts = b.get(key);
        if key == "icmp-options" {
            for field in ["type", "code"] {
                let av = a_opts.and_then(|o| o.get(field));
                let bv = b_opts.and_then(|o| o.get(field));
                if Json::is_null_or_missing(av) != Json::is_null_or_missing(bv) {
                    return false;
                }
                if let (Some(x), Some(y)) = (av, bv) {
                    if !matches!(x, Json::Null) && x.py_int() != y.py_int() {
                        return false;
                    }
                }
            }
        } else {
            let a_range = a_opts.and_then(|o| o.get("destination-port-range"));
            let b_range = b_opts.and_then(|o| o.get("destination-port-range"));
            for field in ["min", "max"] {
                let av = a_range.and_then(|o| o.get(field));
                let bv = b_range.and_then(|o| o.get(field));
                if Json::is_null_or_missing(av) != Json::is_null_or_missing(bv) {
                    return false;
                }
                if let (Some(x), Some(y)) = (av, bv) {
                    if !matches!(x, Json::Null) && x.py_int() != y.py_int() {
                        return false;
                    }
                }
            }
        }
    }
    true
}

/// Port of rules_equal() (ignores id / direction).
pub fn rules_equal(a: &Json, b: &Json) -> bool {
    if str_field(a, "protocol") != str_field(b, "protocol") {
        return false;
    }
    if str_field(a, "source") != str_field(b, "source") {
        return false;
    }
    let st = |r: &Json| {
        let s = str_field(r, "source-type");
        if s.is_empty() { "CIDR_BLOCK".to_string() } else { s }
    };
    if st(a) != st(b) {
        return false;
    }
    if str_field(a, "description") != str_field(b, "description") {
        return false;
    }
    let stateless = |r: &Json| matches!(r.get("is-stateless"), Some(v) if v.truthy());
    if stateless(a) != stateless(b) {
        return false;
    }
    options_equal(a, b)
}

/// Multiset diff on rules_equal: added / removed / unchanged,
/// input order preserved.
pub fn fw_diff(current: &[Json], desired: &[Json]) -> Json {
    let mut matched = vec![false; current.len()];
    let mut added = Vec::new();
    let mut unchanged = Vec::new();
    for d in desired {
        let mut found = None;
        for (i, c) in current.iter().enumerate() {
            if !matched[i] && rules_equal(c, d) {
                found = Some(i);
                break;
            }
        }
        match found {
            Some(i) => {
                matched[i] = true;
                unchanged.push(d.clone());
            }
            None => added.push(d.clone()),
        }
    }
    let removed: Vec<Json> = current
        .iter()
        .enumerate()
        .filter(|(i, _)| !matched[*i])
        .map(|(_, c)| c.clone())
        .collect();
    obj(vec![
        ("added", Json::Arr(added)),
        ("removed", Json::Arr(removed)),
        ("unchanged", Json::Arr(unchanged)),
    ])
}

// ---------- SSH port decision (oci/ssh_firewall.py) ----------

const ALL_SOURCES: [&str; 2] = ["0.0.0.0/0", "0.0.0.0"];

fn tcp_port_range(rule: &Json) -> Option<&Json> {
    rule.get("tcp-options")
        .and_then(|o| o.get("destination-port-range"))
        .filter(|r| r.truthy())
}

pub fn ssh_rule_allows_port(rule: &Json, port: i64) -> bool {
    let proto = str_field(rule, "protocol");
    if proto != "6" && proto != "all" {
        return false;
    }
    if !ALL_SOURCES.contains(&str_field(rule, "source").as_str()) {
        return false;
    }
    if proto == "all" {
        return true;
    }
    match tcp_port_range(rule) {
        None => true,
        Some(range) => {
            let lo = range.get("min").and_then(|v| v.py_int()).unwrap_or(0);
            let hi = range.get("max").and_then(|v| v.py_int()).unwrap_or(65535);
            // Python: int(min) raising -> False. py_int None with a
            // present non-numeric value means the cast would fail.
            let bad = ["min", "max"].iter().any(|f| {
                matches!(range.get(f), Some(v) if !matches!(v, Json::Null) && v.py_int().is_none())
            });
            if bad {
                return false;
            }
            lo <= port && port <= hi
        }
    }
}

pub fn rule_allows_all_ports(rule: &Json) -> bool {
    if !ALL_SOURCES.contains(&str_field(rule, "source").as_str()) {
        return false;
    }
    let proto = str_field(rule, "protocol");
    if proto == "all" {
        return true;
    }
    if proto != "6" {
        return false;
    }
    match tcp_port_range(rule) {
        None => true,
        Some(range) => {
            let bad = ["min", "max"].iter().any(|f| {
                matches!(range.get(f), Some(v) if !matches!(v, Json::Null) && v.py_int().is_none())
            });
            if bad {
                return false;
            }
            let lo = range.get("min").and_then(|v| v.py_int()).unwrap_or(0);
            let hi = range.get("max").and_then(|v| v.py_int()).unwrap_or(65535);
            lo <= 1 && hi >= 65535
        }
    }
}

pub fn is_single_port_rule(rule: &Json, port: Option<i64>) -> bool {
    let port = match port {
        Some(p) => p,
        None => return false,
    };
    if str_field(rule, "protocol") != "6" {
        return false;
    }
    if !ALL_SOURCES.contains(&str_field(rule, "source").as_str()) {
        return false;
    }
    match tcp_port_range(rule) {
        Some(range) => {
            range.get("min").and_then(|v| v.py_int()) == Some(port)
                && range.get("max").and_then(|v| v.py_int()) == Some(port)
        }
        None => false,
    }
}

pub fn ssh_ingress_rule(port: i64) -> Json {
    obj(vec![
        ("protocol", Json::Str("6".into())),
        ("source", Json::Str("0.0.0.0/0".into())),
        ("source-type", Json::Str("CIDR_BLOCK".into())),
        (
            "tcp-options",
            obj(vec![(
                "destination-port-range",
                obj(vec![("min", Json::Int(port)), ("max", Json::Int(port))]),
            )]),
        ),
        (
            "description",
            Json::Str(format!("M_Bot SSH: allow {port}/tcp")),
        ),
    ])
}

/// firewall.py _rule_allows_port(rule, port, source).
pub fn rule_allows_port_for_source(rule: &Json, port: i64, source: &str) -> bool {
    let proto = str_field(rule, "protocol");
    if proto != "6" && proto != "all" {
        return false;
    }
    let rule_source = str_field(rule, "source");
    if rule_source != source && rule_source != "0.0.0.0/0" && rule_source != "0.0.0.0" {
        return false;
    }
    if proto == "all" {
        return true;
    }
    let (lo, hi) = port_range_of(rule);
    match (lo, hi) {
        (None, _) => true,
        (Some(l), Some(h)) => l <= port && port <= h,
        (Some(l), None) => l <= port,
    }
}

pub fn ssh_port_decision(req: &Json) -> Result<Json, String> {
    let rules = match req.get("rules") {
        Some(Json::Arr(items)) => items.clone(),
        _ => return Err("rules 须为数组".to_string()),
    };
    let port = match req.get("port") {
        Some(v) => v
            .py_int()
            .ok_or_else(|| format!("port 须为整数，收到 {}", v.py_repr()))?,
        None => return Err("port 不能为空".to_string()),
    };
    let old_port = req.get("old_port").and_then(|v| v.py_int());
    let allowed = rules.iter().any(|r| ssh_rule_allows_port(r, port));
    let all_open = rules.iter().any(rule_allows_all_ports);
    let old_indexes: Vec<Json> = rules
        .iter()
        .enumerate()
        .filter(|(_, r)| is_single_port_rule(r, old_port))
        .map(|(i, _)| Json::Int(i as i64))
        .collect();
    let mut result: Vec<(String, Json)> = vec![
        ("port".into(), Json::Int(port)),
        ("allowed".into(), Json::Bool(allowed)),
        ("all_open".into(), Json::Bool(all_open)),
        ("old_single_port_rule_indexes".into(), Json::Arr(old_indexes)),
        (
            "missing_rule".into(),
            if allowed || all_open {
                Json::Null
            } else {
                ssh_ingress_rule(port)
            },
        ),
    ];
    if let Some(source) = req.get("source") {
        if !matches!(source, Json::Null) {
            let source = source.py_str();
            result.push((
                "allowed_for_source".into(),
                Json::Bool(
                    rules
                        .iter()
                        .any(|r| rule_allows_port_for_source(r, port, &source)),
                ),
            ));
        }
    }
    Ok(Json::Obj(result))
}

