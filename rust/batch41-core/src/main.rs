//! batch41 pure logic: oci/sftp_rescue (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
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
/// Python `==` for JSON scalars (bool/number cross-compare, 1 == 1.0).
fn py_eq(a: &Value, b: &Value) -> bool {
    let num = |v: &Value| -> Option<f64> {
        match v {
            Value::Bool(x) => Some(if *x { 1.0 } else { 0.0 }),
            Value::Number(n) => n.as_f64(),
            _ => None,
        }
    };
    if let (Some(x), Some(y)) = (num(a), num(b)) {
        return x == y;
    }
    a == b
}
fn text_of(v: &Value) -> String {
    // Python: value if isinstance(str) else str(value or "")
    match v {
        Value::String(s) => s.clone(),
        other if truthy(other) => py_str(other),
        _ => String::new(),
    }
}

fn sftp_address(inp: &Value) -> Value {
    let remote = match get(inp, "remote_dir") {
        None | Some(Value::Null) => "/root/sftp-rescue".to_string(),
        Some(v) => py_str(v),
    };
    json!(format!("sftp://root@{}:{}{}",
        py_str(&field(inp, "host")), py_str(&field(inp, "port")), remote))
}

fn amd64_spec() -> Value {
    json!({"arch": "amd64", "name": "netboot.xyz.efi", "size": 1197056,
           "sha256": "41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc05695450b8ac1d"})
}
fn arm64_spec() -> Value {
    json!({"arch": "arm64", "name": "netboot.xyz-arm64.efi", "size": 1198080,
           "sha256": "d1a3e05303a05bca1cee67f8ca1feb4fd2141245580785b9eba43b034a37e8ed"})
}
fn word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}
/// \b(?:E2|E3|E4|E5|OPTIMIZED)\d*\b on the uppercased text.
fn amd_shape_match(upper: &str) -> bool {
    let chars: Vec<char> = upper.chars().collect();
    let tokens = ["OPTIMIZED", "E2", "E3", "E4", "E5"];
    for start in 0..chars.len() {
        if start > 0 && word_char(chars[start - 1]) {
            continue;
        }
        for tok in tokens {
            let t: Vec<char> = tok.chars().collect();
            if chars.len() - start < t.len() || chars[start..start + t.len()] != t[..] {
                continue;
            }
            let mut end = start + t.len();
            while end < chars.len() && chars[end].is_ascii_digit() {
                end += 1;
            }
            if end == chars.len() || !word_char(chars[end]) {
                return true;
            }
        }
    }
    false
}
fn arch_file_spec(value: &Value) -> Value {
    if !truthy(value) {
        return Value::Null;
    }
    let text = py_str(value);
    let text = text.trim();
    let lowered = text.to_lowercase();
    if ["arm64", "aarch64", "arm"].contains(&lowered.as_str()) {
        return arm64_spec();
    }
    if ["amd64", "x86_64", "x86-64", "x64", "x86", "amd"]
        .contains(&lowered.as_str()) {
        return amd64_spec();
    }
    let upper = text.to_uppercase();
    if upper.contains("A1") {
        return arm64_spec();
    }
    if amd_shape_match(&upper) {
        return amd64_spec();
    }
    Value::Null
}

fn verify_file_decision(inp: &Value) -> Value {
    let spec = field(inp, "spec");
    let name = py_str(&field(&spec, "name"));
    let size = field(&spec, "size");
    let actual_size = field(inp, "actual_size");
    if !py_eq(&actual_size, &size) {
        return json!([false, format!(
            "{} 大小不符：实测 {} 字节，期望 {} 字节（文件可能未下全或被篡改）",
            name, py_str(&actual_size), py_str(&size))]);
    }
    let sha = field(&spec, "sha256");
    let actual_sha = field(inp, "actual_sha");
    if !py_eq(&actual_sha, &sha) {
        return json!([false, format!(
            "{} SHA256 不符：实测 {}，期望 {}（文件可能被篡改，拒绝使用）",
            name, py_str(&actual_sha), py_str(&sha))]);
    }
    json!([true, "ok"])
}

fn tcp_node(node: &Value, depth: usize) -> bool {
    if depth > 100 || !node.is_object() {
        return false;
    }
    let kind = field(node, "kind");
    if let Some(k) = kind.as_str() {
        if ["ConnectionRefusedError", "TimeoutError",
            "ConnectionResetError", "ConnectionAbortedError"].contains(&k) {
            return true;
        }
        if k == "OSError" {
            let errno = field(node, "errno");
            if [111, 110, 113, 101, 112, 100, 104, 103]
                .iter().any(|e| py_eq(&errno, &json!(e))) {
                return true;
            }
        }
    }
    if let Some(errors) = get(node, "errors").and_then(|v| v.as_object()) {
        if !errors.is_empty() {
            return errors.values().all(|v| tcp_value(v, depth + 1));
        }
    }
    false
}
fn tcp_value(value: &Value, depth: usize) -> bool {
    match value.as_array() {
        Some(a) => a.iter().any(|n| tcp_node(n, depth)),
        None => tcp_node(value, depth),
    }
}
fn is_tcp_failure(chain: &Value) -> bool {
    tcp_value(chain, 0)
}

fn connect_decision(inp: &Value) -> Value {
    let ports = field(inp, "ports");
    let ports: Vec<Value> = ports.as_array().cloned().unwrap_or_default();
    let results = field(inp, "results");
    let results: Vec<Value> = results.as_array().cloned().unwrap_or_default();
    let host = py_str(&field(inp, "host"));
    let mut last_error = Value::Null;
    for (port, result) in ports.iter().zip(results.iter()) {
        if truthy(&field(result, "success")) {
            return json!([true, port]);
        }
        if truthy(&field(result, "tcp")) {
            last_error = field(result, "error");
            continue;
        }
        return json!([false, format!(
            "SSH 连接目标机 {}:{} 失败（非 TCP 层失败，不换端口重试）：{}",
            host, py_str(port), py_str(&field(result, "error")))]);
    }
    json!([false, format!(
        "SSH 连不上目标机 {}（试过端口 {}）：{}",
        host, py_repr(&Value::Array(ports)), py_str(&last_error))])
}

fn parse_ufw(out: &Value, port: &Value) -> Value {
    let text = text_of(out);
    let needle = format!("{}/tcp", py_str(port));
    let allowed = text.lines().any(|line|
        line.contains(&needle) && line.to_uppercase().contains("ALLOW"));
    json!({"active": text.contains("Status: active"), "allowed": allowed})
}

fn entry<'a>(results: &'a Value, key: &str) -> Value {
    field(results, key)
}
fn rc_zero(e: &Value) -> bool {
    py_eq(&field(e, "rc"), &json!(0))
}
fn detail(prefix: &str, port: &Value, allowed: bool) -> String {
    format!("{}，{}/tcp {}", prefix, py_str(port),
            if allowed { "已放行" } else { "未放行" })
}
fn system_firewall_decision(inp: &Value) -> Value {
    let results = field(inp, "results");
    let port = field(inp, "port");
    let ufw = entry(&results, "ufw");
    if rc_zero(&ufw) {
        let parsed = parse_ufw(&field(&ufw, "out"), &port);
        if parsed["active"] == json!(true) {
            let allowed = parsed["allowed"] == json!(true);
            return json!({"manager": "ufw", "allowed": allowed,
                          "detail": detail("UFW 已启用", &port, allowed)});
        }
    }
    let state = entry(&results, "firewalld_state");
    if rc_zero(&state) && text_of(&field(&state, "out")).trim() == "running" {
        let allowed = rc_zero(&entry(&results, "firewalld_query"));
        return json!({"manager": "firewalld", "allowed": allowed,
                      "detail": detail("firewalld 运行中", &port, allowed)});
    }
    let nft = entry(&results, "nft");
    let nft_out = text_of(&field(&nft, "out"));
    if rc_zero(&nft) && !nft_out.trim().is_empty() {
        let allowed = nft_out.contains(&py_str(&port))
            && nft_out.to_lowercase().contains("accept");
        return json!({"manager": "nft", "allowed": allowed,
                      "detail": detail("nftables 有规则", &port, allowed)});
    }
    let ipt = entry(&results, "iptables");
    let ipt_out = text_of(&field(&ipt, "out"));
    if rc_zero(&ipt) && !ipt_out.trim().is_empty() {
        let needle = format!("--dport {}", py_str(&port));
        let allowed = ipt_out.lines().any(|line|
            line.contains(&needle) && line.contains("ACCEPT"));
        return json!({"manager": "iptables", "allowed": allowed,
                      "detail": detail("iptables 有规则", &port, allowed)});
    }
    json!({"manager": "none", "allowed": true,
           "detail": format!(
               "未检测到系统层防火墙（UFW / firewalld / iptables / nftables 均无生效规则），{}/tcp 默认放行",
               py_str(&port))})
}

fn fix_command(inp: &Value) -> Value {
    let port = py_str(&field(inp, "port"));
    match field(inp, "manager").as_str() {
        Some("ufw") => json!(format!("ufw allow {}/tcp", port)),
        Some("firewalld") => json!(format!(
            "firewall-cmd --permanent --add-port={}/tcp && firewall-cmd --reload",
            port)),
        Some("iptables") => json!(format!(
            "iptables -I INPUT -p tcp --dport {} -j ACCEPT", port)),
        _ => Value::Null,
    }
}

fn missing_ingress_rule(port: &Value) -> Value {
    let mut range = Map::new();
    range.insert("min".into(), port.clone());
    range.insert("max".into(), port.clone());
    let mut options = Map::new();
    options.insert("destination-port-range".into(), Value::Object(range));
    let mut rule = Map::new();
    rule.insert("protocol".into(), json!("6"));
    rule.insert("source".into(), json!("0.0.0.0/0"));
    rule.insert("source-type".into(), json!("CIDR_BLOCK"));
    rule.insert("tcp-options".into(), Value::Object(options));
    rule.insert("description".into(),
                json!(format!("M_Bot SFTP rescue: allow {}/tcp", py_str(port))));
    Value::Object(rule)
}

/// Python int() approximation (ASCII digits; underscores between digits).
fn py_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => n.as_f64().map(|f| f as i64),
        Value::String(s) => {
            let t = s.trim();
            let (sign, digits) = match t.strip_prefix('-') {
                Some(rest) => (-1i64, rest),
                None => (1i64, t.strip_prefix('+').unwrap_or(t)),
            };
            if digits.is_empty()
                || digits.starts_with('_') || digits.ends_with('_')
                || digits.contains("__")
                || !digits.chars().all(|c| c.is_ascii_digit() || c == '_') {
                return None;
            }
            digits.replace('_', "").parse::<i64>().ok().map(|x| sign * x)
        }
        _ => None,
    }
}
fn port_range_covers(rule: &Value, port: &Value) -> bool {
    let options = field(rule, "tcp-options");
    let range = if truthy(&options) {
        field(&options, "destination-port-range")
    } else {
        Value::Null
    };
    if !truthy(&range) {
        return true;
    }
    if !range.is_object() {
        return false;
    }
    let low = get(&range, "min").cloned().unwrap_or(json!(0));
    let high = get(&range, "max").cloned().unwrap_or(json!(65535));
    match (py_int(&low), py_int(&high), py_int(port)) {
        (Some(lo), Some(hi), Some(p)) => lo <= p && p <= hi,
        _ => false,
    }
}
fn rule_allows_port(rule: &Value, port: &Value) -> bool {
    let protocol = py_str(&field(rule, "protocol"));
    if protocol != "6" && protocol != "all" {
        return false;
    }
    let source = field(rule, "source");
    let source = if truthy(&source) { source } else { json!("") };
    if source != json!("0.0.0.0/0") && source != json!("0.0.0.0") {
        return false;
    }
    port_range_covers(rule, port)
}

fn is_permission_error(inp: &Value) -> bool {
    if field(inp, "kind") == json!("AuthError") {
        return true;
    }
    let raw = field(inp, "raw");
    let haystack = if truthy(&raw) { raw } else { field(inp, "text") };
    let haystack = text_of(&haystack);
    haystack.contains("NotAuthorized") || haystack.contains("NotAuthenticated")
}

fn sftp_constants() -> Value {
    json!({
        "user": "root",
        "remote_dir": "/root/sftp-rescue",
        "firewall_port": 16789,
        "target_ports": [16789, 22],
        "release_tag": "netboot-efi-v1",
        "ssh_timeout": 30,
        "download_timeout": 120,
        "guard_key": "/root/.ssh/rbot_guard"
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "sftp_address" => sftp_address(inp),
        "arch_file_spec" => arch_file_spec(&field(inp, "value")),
        "shape_arch" => {
            let spec = arch_file_spec(&field(inp, "value"));
            if spec.is_null() { Value::Null } else { field(&spec, "arch") }
        }
        "verify_file_decision" => verify_file_decision(inp),
        "is_tcp_failure" => json!(is_tcp_failure(&field(inp, "chain"))),
        "connect_decision" => connect_decision(inp),
        "parse_ufw" => parse_ufw(&field(inp, "out"), &field(inp, "port")),
        "system_firewall_decision" => system_firewall_decision(inp),
        "fix_command" => fix_command(inp),
        "missing_ingress_rule" => missing_ingress_rule(&field(inp, "port")),
        "port_range_covers" =>
            json!(port_range_covers(&field(inp, "rule"), &field(inp, "port"))),
        "rule_allows_port" =>
            json!(rule_allows_port(&field(inp, "rule"), &field(inp, "port"))),
        "is_permission_error" => json!(is_permission_error(inp)),
        "sftp_constants" => sftp_constants(),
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
    fn address_and_arch() {
        assert_eq!(sftp_address(&json!({"host": "203.0.113.7", "port": 16789,
                                        "remote_dir": null})),
                   json!("sftp://root@203.0.113.7:16789/root/sftp-rescue"));
        assert_eq!(sftp_address(&json!({"host": "h", "port": 22,
                                        "remote_dir": ""})),
                   json!("sftp://root@h:22"));
        assert_eq!(arch_file_spec(&json!("VM.Standard.A1.Flex"))["arch"],
                   json!("arm64"));
        assert_eq!(arch_file_spec(&json!("VM.Standard.E5.Flex"))["arch"],
                   json!("amd64"));
        // A1 wins over E-shape tokens.
        assert_eq!(arch_file_spec(&json!("A1 E5"))["arch"], json!("arm64"));
        assert_eq!(arch_file_spec(&json!("XE5")), Value::Null);
        assert_eq!(arch_file_spec(&json!("")), Value::Null);
    }

    #[test]
    fn verify_and_tcp() {
        let spec = amd64_spec();
        let ok = verify_file_decision(&json!({
            "spec": spec, "actual_size": 1197056,
            "actual_sha": "41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc05695450b8ac1d"}));
        assert_eq!(ok, json!([true, "ok"]));
        let bad = verify_file_decision(&json!({
            "spec": amd64_spec(), "actual_size": 1, "actual_sha": "x"}));
        assert_eq!(bad[0], json!(false));
        assert!(is_tcp_failure(&json!([{"kind": "OSError", "errno": 111}])));
        assert!(!is_tcp_failure(&json!([{"kind": "OSError", "errno": 13}])));
        assert!(is_tcp_failure(&json!([{"kind": "ExceptionGroup",
            "errors": {"a": [{"kind": "TimeoutError"}]}}])));
        assert!(!is_tcp_failure(&json!([{"kind": "ExceptionGroup",
            "errors": {"a": [{"kind": "TimeoutError"}],
                       "b": [{"kind": "ValueError"}]}}])));
    }

    #[test]
    fn connect_and_firewall() {
        let r = connect_decision(&json!({"host": "203.0.113.7",
            "ports": [16789, 22],
            "results": [{"success": false, "tcp": true, "error": "refused"},
                        {"success": true}]}));
        assert_eq!(r, json!([true, 22]));
        let r = connect_decision(&json!({"host": "203.0.113.7",
            "ports": [16789],
            "results": [{"success": false, "tcp": false, "error": "auth"}]}));
        assert_eq!(r[0], json!(false));
        let fw = system_firewall_decision(&json!({"port": 16789, "results": {
            "ufw": {"rc": 0, "out": "Status: active\n16789/tcp ALLOW Anywhere"}}}));
        assert_eq!(fw["manager"], json!("ufw"));
        assert_eq!(fw["allowed"], json!(true));
        let fw = system_firewall_decision(&json!({"port": 16789,
                                                   "results": {}}));
        assert_eq!(fw["manager"], json!("none"));
        assert_eq!(fw["allowed"], json!(true));
    }

    #[test]
    fn rules_and_constants() {
        let rule = missing_ingress_rule(&json!(16789));
        assert!(rule_allows_port(&rule, &json!(16789)));
        assert!(!rule_allows_port(&rule, &json!(22)));
        assert!(rule_allows_port(
            &json!({"protocol": 6, "source": "0.0.0.0"}), &json!(22)));
        assert!(!rule_allows_port(
            &json!({"protocol": null, "source": "0.0.0.0/0"}), &json!(22)));
        assert!(port_range_covers(&json!({}), &json!(22)));
        assert_eq!(fix_command(&json!({"manager": "nft", "port": 16789})),
                   Value::Null);
        assert_eq!(sftp_constants()["firewall_port"], json!(16789));
        assert!(is_permission_error(&json!({"kind": "OCIError",
            "raw": "", "text": "NotAuthorizedOrNotFound"})));
    }
}
