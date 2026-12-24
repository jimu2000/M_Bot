//! Pure-logic firewall rule generation. Port of M_Bot oci/firewall.py
//! validate_rule_input / normalize_source / describe_rule plus UFW
//! command text (tgbot/client_ops.py `ufw allow <port>/tcp`,
//! oci/sftp_rescue.py fix commands). Generates text only: never runs
//! ufw, never calls OCI, no file/network/process side effects.
pub mod json;
use json::Json;
use std::collections::BTreeMap;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr};

pub const SHARED_WARNING: &str = "注意：安全列表 / NSG 是共享的——规则改动会影响共用该安全列表 / NSG 的所有资源（同一子网 / VNIC 下的所有实例），不只是当前这台实例。";
pub const MAX_DESCRIPTION_LEN: usize = 255;

fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect::<BTreeMap<_, _>>())
}
fn s(v: &str) -> Json { Json::Str(v.to_string()) }
fn n(v: i64) -> Json { Json::Num(v as f64) }

/// Normalize source CIDR like Python ipaddress.ip_network(strict=False):
/// bare IP gets /32 or /128, host bits masked off.
pub fn normalize_source(source: Option<&str>) -> Result<String, String> {
    let text = source.map(|t| t.trim()).unwrap_or("");
    if text.is_empty() { return Err("来源 CIDR 不能为空".into()); }
    let (addr_s, prefix) = match text.split_once('/') {
        Some((a, p)) => {
            let p: i64 = p.trim().parse().map_err(|_| format!("来源格式非法：'{text}' 不是有效 CIDR"))?;
            (a.trim(), Some(p))
        }
        None => (text, None),
    };
    let addr: IpAddr = addr_s.parse().map_err(|_| {
        if prefix.is_none() { format!("来源格式非法：'{text}' 不是有效 IP 或 CIDR") }
        else { format!("来源格式非法：'{text}' 不是有效 CIDR") }
    })?;
    match addr {
        IpAddr::V4(a) => {
            let p = prefix.unwrap_or(32);
            if !(0..=32).contains(&p) { return Err(format!("来源格式非法：'{text}' 不是有效 CIDR")); }
            let mask: u32 = if p == 0 { 0 } else { u32::MAX << (32 - p) };
            let net = Ipv4Addr::from(u32::from(a) & mask);
            Ok(format!("{net}/{p}"))
        }
        IpAddr::V6(a) => {
            let p = prefix.unwrap_or(128);
            if !(0..=128).contains(&p) { return Err(format!("来源格式非法：'{text}' 不是有效 CIDR")); }
            let mask: u128 = if p == 0 { 0 } else { u128::MAX << (128 - p) };
            let net = Ipv6Addr::from(u128::from(a) & mask);
            Ok(format!("{net}/{p}"))
        }
    }
}

fn int_field(v: Option<&Json>) -> Option<Option<i64>> {
    // None outer = absent/null; Some(None)=present non-int; Some(Some)=int
    match v {
        None | Some(Json::Null) => None,
        Some(Json::Num(x)) if x.fract() == 0.0 && x.abs() < 9e15 => Some(Some(*x as i64)),
        Some(_) => Some(None),
    }
}
fn validate_port(v: Option<&Json>, name: &str) -> Result<i64, String> {
    match int_field(v) {
        Some(Some(p)) if (1..=65535).contains(&p) => Ok(p),
        Some(Some(p)) => Err(format!("{name}须在 1–65535 之间，收到 {p}")),
        _ => Err(format!("{name}须为 1–65535 的整数")),
    }
}
fn validate_icmp(v: Option<&Json>, name: &str) -> Result<Option<i64>, String> {
    match int_field(v) {
        None => Ok(None),
        Some(Some(p)) if (0..=255).contains(&p) => Ok(Some(p)),
        Some(Some(p)) => Err(format!("{name}须在 0–255 之间，收到 {p}")),
        _ => Err(format!("{name}须为 0–255 的整数")),
    }
}

/// Generate rule. Input schema v1 fields mirror validate_rule_input args.
pub fn generate(input: &Json) -> Result<Json, String> {
    if input.get("schema_version").and_then(|v| v.as_f64()) != Some(1.0) {
        return Err("schema_version must be 1".into());
    }
    let proto_raw = input.get("protocol").and_then(|v| v.as_str());
    let proto = match proto_raw {
        None => return Err("协议不能为空（tcp / udp / icmp / all）".into()),
        Some(p) => p.trim().to_lowercase(),
    };
    let proto_value = match proto.as_str() {
        "tcp" => "6", "udp" => "17", "icmp" => "1", "all" => "all",
        _ => return Err(format!("协议非法：'{}'（只支持 tcp / udp / icmp / all）", proto_raw.unwrap())),
    };
    let stateless = match input.get("stateless") {
        None | Some(Json::Null) => false,
        Some(Json::Bool(b)) => *b,
        Some(_) => return Err("stateless 须为布尔值".into()),
    };
    let require_ports = match input.get("require_ports") {
        Some(Json::Bool(b)) => *b, _ => true,
    };
    let desc = match input.get("description") {
        None | Some(Json::Null) => String::new(),
        Some(Json::Str(d)) => {
            let d = d.trim().to_string();
            if d.chars().count() > MAX_DESCRIPTION_LEN {
                return Err(format!("描述过长（最多 {MAX_DESCRIPTION_LEN} 字符，收到 {} 字符）", d.chars().count()));
            }
            d
        }
        Some(_) => return Err("描述须为字符串".into()),
    };
    let source = normalize_source(input.get("source").and_then(|v| v.as_str()))?;
    let mut rule: BTreeMap<String, Json> = BTreeMap::new();
    rule.insert("protocol".into(), s(proto_value));
    rule.insert("source".into(), s(&source));
    rule.insert("source-type".into(), s("CIDR_BLOCK"));
    rule.insert("is-stateless".into(), Json::Bool(stateless));
    if !desc.is_empty() { rule.insert("description".into(), s(&desc)); }

    let (mut lo, mut hi) = (None, None);
    let (mut itype, mut icode) = (None, None);
    match proto.as_str() {
        "tcp" | "udp" => {
            let has_min = int_field(input.get("port_min")).is_some();
            let has_max = int_field(input.get("port_max")).is_some();
            if !has_min && !has_max && !require_ports {
                // all ports, delete-matching only
            } else {
                if !has_min || !has_max {
                    return Err(format!("{} 规则必须指定端口范围（port_min / port_max）", proto.to_uppercase()));
                }
                let a = validate_port(input.get("port_min"), "port_min")?;
                let b = validate_port(input.get("port_max"), "port_max")?;
                if a > b { return Err(format!("端口范围非法：port_min（{a}）大于 port_max（{b}）")); }
                lo = Some(a); hi = Some(b);
                let key = if proto == "tcp" { "tcp-options" } else { "udp-options" };
                rule.insert(key.into(), obj(vec![("destination-port-range",
                    obj(vec![("min", n(a)), ("max", n(b))]))]));
            }
        }
        "icmp" => {
            if int_field(input.get("port_min")).is_some() || int_field(input.get("port_max")).is_some() {
                return Err("ICMP 规则不能指定端口范围".into());
            }
            itype = validate_icmp(input.get("icmp_type"), "icmp_type")?;
            icode = validate_icmp(input.get("icmp_code"), "icmp_code")?;
            let mut opts = Vec::new();
            if let Some(t) = itype { opts.push(("type", n(t))); }
            if let Some(c) = icode { opts.push(("code", n(c))); }
            if !opts.is_empty() { rule.insert("icmp-options".into(), obj(opts)); }
        }
        _ => {
            if int_field(input.get("port_min")).is_some() || int_field(input.get("port_max")).is_some() {
                return Err("全部协议（all）规则不能指定端口范围".into());
            }
            if int_field(input.get("icmp_type")).is_some() || int_field(input.get("icmp_code")).is_some() {
                return Err("全部协议（all）规则不能指定 ICMP 类型/代码".into());
            }
        }
    }
    // describe_rule port
    let label = match proto.as_str() { "tcp" => "TCP", "udp" => "UDP", "icmp" => "ICMP", _ => "全部协议" };
    let mut text = match proto.as_str() {
        "tcp" | "udp" => {
            let pt = match (lo, hi) {
                (None, _) => "全部端口".to_string(),
                (Some(a), Some(b)) if a == b => format!("端口 {a}"),
                (Some(a), Some(b)) => format!("端口 {a}-{b}"),
                _ => "全部端口".into(),
            };
            format!("{label} 入方向：放行 {source} 访问{pt}")
        }
        "icmp" => {
            let mut detail = String::new();
            if let Some(t) = itype {
                detail = format!("（类型 {t}");
                if let Some(c) = icode { detail += &format!(" 代码 {c}"); }
                detail += "）";
            }
            format!("{label} 入方向：放行 {source}{detail}")
        }
        _ => format!("{label} 入方向：放行 {source} 全部端口"),
    };
    if !desc.is_empty() { text += &format!("（描述：{desc}）"); }
    if stateless { text += "（无状态）"; }

    // UFW text: existing form `ufw allow <port>/tcp` for world-open single
    // port; generalized deterministically for range/source/udp.
    let ufw: Json = match proto.as_str() {
        "tcp" | "udp" => match (lo, hi) {
            (Some(a), Some(b)) => {
                let ports = if a == b { a.to_string() } else { format!("{a}:{b}") };
                if source == "0.0.0.0/0" {
                    s(&format!("ufw allow {ports}/{proto}"))
                } else {
                    s(&format!("ufw allow proto {proto} from {source} to any port {ports}"))
                }
            }
            _ => Json::Null,
        },
        _ => Json::Null,
    };
    Ok(obj(vec![
        ("schema_version", n(1)), ("ok", Json::Bool(true)),
        ("security_list_rule_text", s(&json::to_string(&Json::Obj(rule.clone())))),
        ("security_list_rule", Json::Obj(rule)),
        ("describe", s(&text)), ("ufw_command", ufw),
        ("shared_warning", s(SHARED_WARNING)),
    ]))
}
