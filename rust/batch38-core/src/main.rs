//! batch38 pure logic: oci/client (VERSION 3.42).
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
        other => py_repr(other),
    }
}
/// Python repr() approximation.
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
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(_) => py_str(v),
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, val)| format!("{}: {}",
                py_repr(&Value::String(k.clone())), py_repr(val)))
                .collect::<Vec<_>>().join(", ")),
    }
}
fn text_of(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other if truthy(other) => py_str(other),
        _ => String::new(),
    }
}

const VALUE_ARGS: &[&str] = &[
    "--public-ip-id", "--security-rule-ids", "--assign-ipv6-ip",
    "--security-list-id", "--availability-domain",
    "--instance-console-connection-id", "--volume-attachment-id",
    "--operating-system", "--auth", "--time-invoice-end", "--image-id",
    "--port", "--granularity", "--user-id", "--shape-config",
    "--wait-for-state", "--generate-param-json-input", "--osp-home-region",
    "--group-id", "--vpus-per-gb", "--security-rules", "--tenancy-id",
    "--namespace-name", "--key-file", "--query", "--display-name",
    "--max-wait-seconds", "--egress-security-rules", "--vcn-id", "--vnic-id",
    "--subnet-id", "--sender-id", "--instance-id", "--endpoint",
    "--ip-address", "--content-type", "--time-invoice-start",
    "--ssh-public-key-file", "--boot-volume-attachment-id",
    "--time-usage-ended", "--host", "--type", "--nsg-id", "--statements",
    "--wait-interval-seconds", "--region", "--private-ip-id", "--scope",
    "--size-in-gbs", "--operating-system-version", "--email",
    "--fingerprint", "--mfa-totp-device-id", "--source-details",
    "--email-address", "--sort-order", "--bucket-name", "--assign-public-ip",
    "--source-details-boot-volume-id", "--sort-by", "--shape",
    "--compartment-id", "--name", "--description", "--boot-volume-id",
    "--ipv6-id", "--ssh-authorized-keys-file", "--version-date", "--limit",
    "--user-data-file", "--profile", "--lifetime", "--action",
    "--boot-volume-size-in-gbs", "--file", "--output", "--tenant-id",
    "--time-usage-started", "--boot-volume-backup-id",
    "--preserve-boot-volume", "--ingress-security-rules",
    "--source-boot-volume-id", "--config-file", "--policy-id",
    "--smtp-credential-id",
];
const BOOL_ARGS: &[&str] = &[
    "--json", "--no-block", "--renew", "--force", "--raw-output",
    "--assign-ipv6", "--help", "--no-retry", "--all", "--version",
    "--debug", "--empty",
];

fn validate_cli_args(args: &Value, allow: &Value) -> Value {
    let items = match args.as_array() {
        Some(a) if !a.is_empty() => a,
        _ => return json!([false, "OCI CLI 参数不能为空"]),
    };
    let mut i = 0;
    while i < items.len() {
        let item = &items[i];
        let s = match item.as_str() {
            Some(s) if !s.is_empty() => s,
            _ => return json!([false,
                format!("OCI CLI 参数非法：{}", py_repr(item))]),
        };
        if !s.starts_with('-') {
            i += 1;
            continue;
        }
        let (name, sep, value) = match s.find('=') {
            Some(p) => (&s[..p], true, &s[p + 1..]),
            None => (s, false, ""),
        };
        if name == "--no-check-certificate" {
            if !truthy(allow) {
                return json!([false, "--no-check-certificate 已禁用（关闭 TLS \
                    证书校验，中间人可顶替 API 端点）；确需调试时设环境变量 \
                    MBOT_ALLOW_INSECURE_OCI_TLS=1"]);
            }
            i += 1;
            continue;
        }
        let is_value = VALUE_ARGS.contains(&name);
        if !is_value && !BOOL_ARGS.contains(&name) {
            return json!([false,
                format!("不允许的 OCI CLI 参数：{}", py_repr(item))]);
        }
        if sep && value.starts_with('-') {
            return json!([false, format!(
                "参数 {} 的值不得以 - 开头：{}",
                name, py_repr(&Value::String(value.into())))]);
        }
        if is_value && !sep {
            if i + 1 >= items.len() {
                return json!([false, format!("参数 {} 缺少值", name)]);
            }
            let nxt = &items[i + 1];
            match nxt.as_str() {
                Some(t) if !t.starts_with('-') => {}
                _ => return json!([false, format!(
                    "参数 {} 的值不得以 - 开头：{}", name, py_repr(nxt))]),
            }
            i += 2;
            continue;
        }
        i += 1;
    }
    json!([true, args])
}

fn starts_ci(chars: &[char], i: usize, pat: &str) -> bool {
    let p: Vec<char> = pat.chars().collect();
    i + p.len() <= chars.len()
        && chars[i..i + p.len()].iter().zip(&p)
            .all(|(a, b)| a.eq_ignore_ascii_case(b))
}

fn redact_ocid(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        if starts_ci(&chars, i, "ocid1.") {
            let mut j = i + 6;
            while j < chars.len() && (chars[j].is_ascii_alphanumeric()
                || matches!(chars[j], '.' | '_' | '-')) {
                j += 1;
            }
            if j > i + 6 {
                out.push_str("ocid1.<redacted>");
                i = j;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// Match \d{1,3}(\.\d{1,3}){3}\b at chars[start] with backtracking.
/// Returns end index (exclusive) on match. ASCII digits only (approx).
fn match_ipv4(chars: &[char], start: usize) -> Option<usize> {
    fn rec(chars: &[char], pos: usize, group: usize) -> Option<usize> {
        if group == 4 {
            let boundary = pos >= chars.len() || !is_word(chars[pos]);
            return if boundary { Some(pos) } else { None };
        }
        if group > 0 {
            if pos >= chars.len() || chars[pos] != '.' {
                return None;
            }
            return rec(chars, pos + 1, group + 100); // marker: digits next
        }
        None
    }
    fn digits(chars: &[char], pos: usize, group: usize) -> Option<usize> {
        let mut max = 0;
        while max < 3 && pos + max < chars.len()
            && chars[pos + max].is_ascii_digit() {
            max += 1;
        }
        for take in (1..=max).rev() {
            let next = pos + take;
            let r = if group == 3 {
                rec(chars, next, 4)
            } else if next < chars.len() && chars[next] == '.' {
                digits(chars, next + 1, group + 1)
            } else {
                None
            };
            if r.is_some() {
                return r;
            }
        }
        None
    }
    digits(chars, start, 0)
}

fn redact_ipv4(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        let boundary = i == 0 || !is_word(chars[i - 1]);
        if boundary && chars[i].is_ascii_digit() {
            if let Some(end) = match_ipv4(&chars, i) {
                out.push_str("xxx.xxx.xxx.xxx");
                i = end;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn redact_bearer(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    while i < chars.len() {
        if starts_ci(&chars, i, "bearer") {
            let mut j = i + 6;
            while j < chars.len() && chars[j].is_whitespace() {
                j += 1;
            }
            if j > i + 6 {
                let mut k = j;
                while k < chars.len() && (chars[k].is_ascii_alphanumeric()
                    || matches!(chars[k], '.' | '_' | '-')) {
                    k += 1;
                }
                if k > j {
                    out.extend(&chars[i..j]);
                    out.push_str("<redacted>");
                    i = k;
                    continue;
                }
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}

fn sanitize_error(text: &Value) -> Value {
    let s = text_of(text);
    json!(redact_bearer(&redact_ipv4(&redact_ocid(&s))))
}

fn classified_message(name: &Value) -> Value {
    let msg = match name.as_str() {
        Some("OutOfCapacityError") => "无容量（Out of host capacity），可稍后重试。",
        Some("RateLimitError") => "请求过于频繁（429 限流），请稍后重试。",
        Some("QuotaExceededError") => "配额不足，请检查免费额度。",
        Some("AuthError") => "认证失败，请检查 OCI 配置与 API 密钥。",
        Some("NotFoundError") => "资源不存在。",
        _ => "OCI 调用失败。",
    };
    json!(msg)
}

fn classify_error(text: &Value) -> Value {
    let s = text_of(text);
    let name = if s.contains("Out of host capacity")
        || s.contains("OutOfCapacity") {
        "OutOfCapacityError"
    } else if s.contains("TooManyRequests") || s.contains("429") {
        "RateLimitError"
    } else if s.contains("LimitExceeded") || s.contains("QuotaExceeded")
        || s.contains("service limits") {
        "QuotaExceededError"
    } else if s.contains("NotAuthorizedOrNotFound") {
        "NotFoundError"
    } else if s.contains("NotAuthenticated") || s.contains("NotAuthorized") {
        "AuthError"
    } else if s.contains("NotFound") || s.contains("404") {
        "NotFoundError"
    } else {
        "OCIError"
    };
    json!(name)
}

fn validate_proxy(proxy: &Value) -> Value {
    let s = match proxy.as_str() {
        Some(s) if !s.trim().is_empty() => s.trim(),
        _ => return json!([false, "代理地址为空"]),
    };
    let rest = ["http://", "https://", "socks5://"].iter()
        .find_map(|p| s.strip_prefix(p));
    let rest = match rest {
        Some(r) => r,
        None => return json!([false, "代理协议只支持 http/https/socks5"]),
    };
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let hostport = match authority.rfind('@') {
        Some(at) => {
            let userinfo = &authority[..at];
            let (user, pass) = match userinfo.find(':') {
                Some(c) => (&userinfo[..c], &userinfo[c + 1..]),
                None => (userinfo, ""),
            };
            if !user.is_empty() || !pass.is_empty() {
                return json!([false, "代理地址不得携带账号密码（userinfo）"]);
            }
            &authority[at + 1..]
        }
        None => authority,
    };
    // urlparse approximation: bracketed host, else split at first ':'.
    let (hostname, port_str): (&str, Option<&str>) =
        if let Some(stripped) = hostport.strip_prefix('[') {
            match stripped.find(']') {
                Some(close) => {
                    let after = &stripped[close + 1..];
                    if after.is_empty() {
                        (&stripped[..close], None)
                    } else if let Some(p) = after.strip_prefix(':') {
                        (&stripped[..close], Some(p))
                    } else {
                        return json!([false, "代理地址缺少 host"]);
                    }
                }
                None => return json!([false, "代理地址缺少 host"]),
            }
        } else {
            match hostport.find(':') {
                Some(c) => (&hostport[..c], Some(&hostport[c + 1..])),
                None => (hostport, None),
            }
        };
    if hostname.is_empty() {
        return json!([false, "代理地址缺少 host"]);
    }
    if let Some(p) = port_str {
        if !p.is_empty() {
            let ok = p.chars().all(|c| c.is_ascii_digit())
                && p.parse::<u64>().map_or(false, |n| (1..=65535).contains(&n));
            if !ok {
                return json!([false, "代理端口必须在 1-65535 之间"]);
            }
        }
    }
    json!([true, ""])
}

fn snake_to_kebab(v: &Value) -> Value {
    match v {
        Value::Object(o) => {
            let mut out = Map::new();
            for (k, val) in o {
                out.insert(k.replace('_', "-"), snake_to_kebab(val));
            }
            Value::Object(out)
        }
        Value::Array(a) => {
            Value::Array(a.iter().map(snake_to_kebab).collect())
        }
        other => other.clone(),
    }
}

fn proxy_env_decision(proxy: &Value, valid: &Value, use_ok: &Value) -> Value {
    if !truthy(proxy) || !truthy(valid) || !truthy(use_ok) {
        return json!({});
    }
    json!({
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "https_proxy": proxy,
        "http_proxy": proxy,
    })
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    Some(match op {
        "validate_cli_args" => validate_cli_args(
            &field(input, "args"), &field(input, "allow_insecure")),
        "sanitize_error" => sanitize_error(&field(input, "text")),
        "classified_message" => classified_message(&field(input, "name")),
        "classify_error" => classify_error(&field(input, "text")),
        "validate_proxy" => validate_proxy(&field(input, "proxy")),
        "snake_to_kebab" => snake_to_kebab(&field(input, "value")),
        "proxy_env_decision" => proxy_env_decision(
            &field(input, "proxy"), &field(input, "valid"),
            &field(input, "use_ok")),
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
mod tests {
    use super::*;

    #[test]
    fn cli_args() {
        assert_eq!(validate_cli_args(&json!(["compute", "instance", "list",
            "--compartment-id", "comp-1", "--all"]), &json!(false))[0],
            json!(true));
        assert_eq!(validate_cli_args(&json!([]), &json!(false)),
            json!([false, "OCI CLI 参数不能为空"]));
        assert_eq!(validate_cli_args(&json!(["--evil", "x"]), &json!(false))[0],
            json!(false));
        assert_eq!(validate_cli_args(&json!(["--json=-x"]), &json!(false))[0],
            json!(false));
        assert_eq!(validate_cli_args(&json!(["--name="]), &json!(false))[0],
            json!(true));
        assert_eq!(validate_cli_args(&json!(["--name"]), &json!(false)),
            json!([false, "参数 --name 缺少值"]));
        assert_eq!(validate_cli_args(
            &json!(["--no-check-certificate=-x"]), &json!(true))[0],
            json!(true));
        assert_eq!(validate_cli_args(
            &json!(["--no-check-certificate"]), &json!(false))[0],
            json!(false));
        assert_eq!(VALUE_ARGS.len(), 84);
        assert_eq!(BOOL_ARGS.len(), 12);
    }

    #[test]
    fn sanitize_and_classify() {
        assert_eq!(sanitize_error(&json!(
            "fail ocid1.instance.oc1.fake.aaaa1111 from 203.0.113.9 \
             Bearer faketoken123 end")),
            json!("fail ocid1.<redacted> from xxx.xxx.xxx.xxx \
                   Bearer <redacted> end"));
        assert_eq!(sanitize_error(&json!("OCID1.FAKE.AAAA BEARER  tok-1")),
            json!("ocid1.<redacted> BEARER  <redacted>"));
        assert_eq!(sanitize_error(&json!("ip 1.2.3.4444 and 999.1.1.1")),
            json!("ip 1.2.3.4444 and xxx.xxx.xxx.xxx"));
        assert_eq!(classify_error(&json!("NotAuthorizedOrNotFound")),
            json!("NotFoundError"));
        assert_eq!(classify_error(&json!("status 429")),
            json!("RateLimitError"));
        assert_eq!(classify_error(&json!("whatever")), json!("OCIError"));
        assert_eq!(classified_message(&json!("AuthError")),
            json!("认证失败，请检查 OCI 配置与 API 密钥。"));
        assert_eq!(classified_message(&json!("Nope")),
            json!("OCI 调用失败。"));
    }

    #[test]
    fn proxy() {
        assert_eq!(validate_proxy(&json!("http://203.0.113.1:8080")),
            json!([true, ""]));
        assert_eq!(validate_proxy(&json!("socks5://[2001:db8::1]:1080")),
            json!([true, ""]));
        assert_eq!(validate_proxy(&json!("HTTP://203.0.113.1")),
            json!([false, "代理协议只支持 http/https/socks5"]));
        assert_eq!(validate_proxy(&json!("http://user@203.0.113.1")),
            json!([false, "代理地址不得携带账号密码（userinfo）"]));
        assert_eq!(validate_proxy(&json!("http://@203.0.113.1:8080")),
            json!([true, ""]));
        assert_eq!(validate_proxy(&json!("http://:8080")),
            json!([false, "代理地址缺少 host"]));
        assert_eq!(validate_proxy(&json!("http://203.0.113.1:0")),
            json!([false, "代理端口必须在 1-65535 之间"]));
        assert_eq!(validate_proxy(&json!("http://203.0.113.1:")),
            json!([true, ""]));
        assert_eq!(validate_proxy(&json!("")), json!([false, "代理地址为空"]));
    }

    #[test]
    fn kebab_and_env() {
        assert_eq!(snake_to_kebab(&json!({"a_b": {"c_d": [1, {"e_f": 2}]},
            "a-b": 3})),
            json!({"a-b": 3}));
        assert_eq!(snake_to_kebab(&json!([{"x_y": 1}, "s_s", 5])),
            json!([{"x-y": 1}, "s_s", 5]));
        let env = proxy_env_decision(&json!(" http://203.0.113.1:8080 "),
            &json!(true), &json!(true));
        assert_eq!(env["https_proxy"], json!(" http://203.0.113.1:8080 "));
        assert_eq!(proxy_env_decision(&json!("http://x"), &json!(false),
            &json!(true)), json!({}));
        assert_eq!(proxy_env_decision(&Value::Null, &json!(true),
            &json!(true)), json!({}));
    }
}
