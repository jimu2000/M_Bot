use serde_json::{json, Map, Value};
use std::io::Read;

const SERVER_NAME: &str = "mbot";
const SERVER_VERSION: &str = "0.1.0";
const PROTOCOL_VERSION: &str = "2024-11-05";
const MAX_LINE: usize = 262144;
const MAX_ARG: usize = 4096;
const DETAIL_FIELDS: [&str; 9] = ["id", "name", "state", "shape", "region",
    "availability_domain", "public_ip", "private_ip", "time_created"];
const ENV_PROFILE: &str = "MBOT_MCP_PROFILE";
const ENV_REGION: &str = "MBOT_MCP_REGION";
const ENV_COMPARTMENT: &str = "MBOT_MCP_COMPARTMENT";
const ENV_REGIONS: &str = "MBOT_MCP_REGIONS";
const ENV_COMPARTMENTS: &str = "MBOT_MCP_COMPARTMENTS";
const DEFAULT_PROFILE: &str = "DEFAULT";
const DEFAULT_REGION: &str = "ap-singapore-1";
const PLACEHOLDER: &str = "ocid1.compartment.oc1..placeholder";
const ROLES: [&str; 4] = ["admin", "operator", "viewer", "billing"];
const CF_NOT_READY: &str = "cloudflare 模块未就绪";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn dump_compact(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(b) => b.to_string(),
        Value::Number(n) => num_str(n),
        Value::String(s) => dump_str(s),
        Value::Array(a) => format!("[{}]", a.iter().map(dump_compact).collect::<Vec<_>>().join(",")),
        Value::Object(o) => format!("{{{}}}", o.iter().map(|(k, x)| format!("{}:{}", dump_str(k), dump_compact(x))).collect::<Vec<_>>().join(",")),
    }
}
fn num_str(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() { return i.to_string(); }
    if let Some(u) = n.as_u64() { return u.to_string(); }
    let f = n.as_f64().unwrap_or(0.0);
    let s = format!("{}", f);
    if s.contains('.') || s.contains('e') || s.contains("inf") || s.contains("NaN") { s } else { format!("{}.0", s) }
}
fn dump_str(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
fn dump_py(v: &Value) -> String {
    match v {
        Value::Array(a) => format!("[{}]", a.iter().map(dump_py).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}", o.iter().map(|(k, x)| format!("{}: {}", dump_str(k), dump_py(x))).collect::<Vec<_>>().join(", ")),
        _ => dump_compact(v),
    }
}
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    return format!("{}", f as i64);
                }
            }
            n.to_string()
        }
        Value::String(s) => s.clone(),
        _ => dump_compact(v),
    }
}
fn dct(v: &Value) -> Map<String, Value> {
    match v { Value::Object(o) => o.clone(), _ => Map::new() }
}
fn lst(v: &Value) -> Vec<Value> {
    match v { Value::Array(a) => a.clone(), _ => vec![] }
}
fn get(inp: &Map<String, Value>, keys: &[&str]) -> Value {
    for k in keys {
        if let Some(v) = inp.get(*k) { return v.clone(); }
    }
    Value::Null
}
fn gv<'a>(o: &'a Map<String, Value>, k: &str) -> &'a Value {
    o.get(k).unwrap_or(&Value::Null)
}

// --- redact scanners (mirror Python) ---
// Swallow a secret value starting at k; return (resume, replacement).
// A quoted value is swallowed whole (spaces and escaped quotes inside
// included, the quotes themselves re-emitted); an unterminated quote
// swallows to the end. Mid-value quoted segments are swallowed too,
// but a quote that closes an enclosing string (followed by a
// delimiter/closer) ends the value so surrounding structure survives.
fn scan_value(chars: &[char], k: usize) -> (usize, String) {
    let n = chars.len();
    let mut e = k;
    let mut first = true;
    let mut quote: Option<char> = None;
    let mut closed = false;
    while e < n {
        let c = chars[e];
        if matches!(c, ' ' | '\t' | '\r' | '\n' | ',' | ';') { break; }
        if c == '"' || c == '\'' {
            if !first && (e + 1 >= n
                || matches!(chars[e + 1],
                            ' ' | '\t' | '\r' | '\n' | ',' | ';' | ')' | ']' | '}' | '>')) {
                break;
            }
            let q = c;
            e += 1;
            let mut seg_closed = false;
            while e < n {
                if chars[e] == '\\' && e + 1 < n { e += 2; continue; }
                if chars[e] == q { seg_closed = true; e += 1; break; }
                e += 1;
            }
            if first { quote = Some(q); closed = seg_closed; }
            first = false;
            if !seg_closed { break; }
            continue;
        }
        if quote.is_some() && matches!(c, ')' | ']' | '}' | '>') { break; }
        e += 1;
        first = false;
    }
    match quote {
        Some(q) => (e, format!("{}[已脱敏]{}", q,
                               if closed { q.to_string() } else { String::new() })),
        None => (e, "[已脱敏]".to_string()),
    }
}
fn redact_kv(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    // ASCII-only fold: to_lowercase() can change length (e.g. İ -> i̇),
    // which misaligns low[] indices with chars[] and skips later secrets.
    let low: Vec<char> = chars.iter().map(|c| c.to_ascii_lowercase()).collect();
    let n = chars.len();
    let starts = |i: usize, pat: &str| -> bool {
        let p: Vec<char> = pat.chars().collect();
        i + p.len() <= low.len() && low[i..i + p.len()] == p[..]
    };
    let boundary = |i: usize| i == 0 || !(chars[i - 1].is_alphanumeric() || chars[i - 1] == '_');
    let mut out = String::new();
    let mut i = 0;
    while i < n {
        let mut matched = false;
        if starts(i, "bearer") && boundary(i) {
            let j = i + 6;
            let mut k = j;
            while k < n && (chars[k] == ' ' || chars[k] == '\t') { k += 1; }
            if k > j && k < n && !matches!(chars[k], ' ' | '\t' | '\r' | '\n') {
                let (e, repl) = scan_value(&chars, k);
                out.extend(&chars[i..k]);
                out.push_str(&repl);
                i = e;
                matched = true;
            }
        }
        if matched { continue; }
        for key in ["api_key", "apikey", "api-key", "password", "passwd", "secret", "token"] {
            if starts(i, key) && boundary(i) {
                let j = i + key.chars().count();
                let mut k = j;
                if k < n && (chars[k] == '"' || chars[k] == '\'') {
                    k += 1; // quoted key, e.g. {"password": "..."}
                }
                while k < n && (chars[k] == ' ' || chars[k] == '\t') { k += 1; }
                if k < n && (chars[k] == ':' || chars[k] == '=') {
                    k += 1;
                    while k < n && (chars[k] == ' ' || chars[k] == '\t') { k += 1; }
                    if k < n && !matches!(chars[k], ' ' | '\t' | '\r' | '\n') {
                        let (e, repl) = scan_value(&chars, k);
                        out.extend(&chars[i..k]);
                        out.push_str(&repl);
                        i = e;
                        matched = true;
                        break;
                    }
                }
            }
        }
        if matched { continue; }
        out.push(chars[i]);
        i += 1;
    }
    out
}
fn redact_ocid(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut i = 0;
    while i < n {
        if chars[i..].iter().collect::<String>().starts_with("ocid1.") {
            let mut e = i + 6;
            while e < n && (chars[e].is_alphanumeric() || matches!(chars[e], '.' | '_' | '-')) { e += 1; }
            if e > i + 6 {
                let whole: String = chars[i..e].iter().collect();
                let last4: String = whole.chars().skip(whole.chars().count().saturating_sub(4)).collect();
                out.push_str(&format!("ocid1.…{}", last4));
                i = e;
                continue;
            }
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}
fn is_hex(s: &str) -> bool {
    !s.is_empty() && s.len() <= 4 && s.chars().all(|c| c.is_ascii_hexdigit())
}
fn ipv6_match(tok: &str) -> bool {
    if tok.contains("::") {
        if tok.matches("::").count() != 1 { return false; }
        let mut it = tok.splitn(2, "::");
        let left = it.next().unwrap_or("");
        let right = it.next().unwrap_or("");
        let lg: Vec<&str> = if left.is_empty() { vec![] } else { left.split(':').collect() };
        let rg: Vec<&str> = if right.is_empty() { vec![] } else { right.split(':').collect() };
        if lg.is_empty() && rg.is_empty() { return false; }
        if lg.len() + rg.len() > 7 { return false; }
        return lg.iter().chain(rg.iter()).all(|g| is_hex(g));
    }
    let parts: Vec<&str> = tok.split(':').collect();
    parts.len() == 8 && parts.iter().all(|g| is_hex(g))
}
fn redact_ipv6(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let hexc = |c: char| c.is_ascii_hexdigit() || c == ':';
    let mut out = String::new();
    let mut i = 0;
    while i < n {
        let c = chars[i];
        if hexc(c) && (i == 0 || !(chars[i - 1].is_alphanumeric() || matches!(chars[i - 1], ':' | '.' | '_' | '-'))) {
            let mut e = i;
            while e < n && hexc(chars[e]) { e += 1; }
            let tok: String = chars[i..e].iter().collect();
            let mut core = tok.clone();
            let mut suffix = String::new();
            while core.ends_with(':') && !core.ends_with("::") {
                suffix = format!(":{}", suffix);
                core.pop();
            }
            if core.contains(':') && ipv6_match(&core) {
                let last = core.rsplit(':').next().unwrap_or("");
                let last = if last.is_empty() { "0" } else { last };
                out.push_str(&format!("2001:db8::{}{}", last, suffix));
                i = e;
                continue;
            }
            out.push_str(&tok);
            i = e;
            continue;
        }
        out.push(c);
        i += 1;
    }
    out
}
fn redact_ipv4(text: &str) -> String {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut out = String::new();
    let mut i = 0;
    while i < n {
        if chars[i].is_ascii_digit() && (i == 0 || !(chars[i - 1].is_alphanumeric() || matches!(chars[i - 1], '.' | '_'))) {
            let mut e = i;
            while e < n && (chars[e].is_ascii_digit() || chars[e] == '.') { e += 1; }
            let tok: String = chars[i..e].iter().collect();
            let core = tok.trim_end_matches('.').to_string();
            let suffix = &tok[core.len()..];
            let parts: Vec<&str> = core.split('.').collect();
            if parts.len() == 4 && parts.iter().all(|p| !p.is_empty() && p.len() <= 3
                && p.chars().all(|c| c.is_ascii_digit())
                && p.parse::<u32>().map(|v| v <= 255).unwrap_or(false)) {
                out.push_str(&format!("203.0.113.{}{}", parts[3], suffix));
                i = e;
                continue;
            }
            out.push_str(&tok);
            i = e;
            continue;
        }
        out.push(chars[i]);
        i += 1;
    }
    out
}
fn redact(text: &str) -> String {
    if text.is_empty() { return text.to_string(); }
    redact_ipv4(&redact_ipv6(&redact_ocid(&redact_kv(text))))
}

// --- shared helpers ---
fn err_result(kind: &str, error: &Value) -> Value {
    json!({"ok": false, "error": format!("{}: {}", kind, redact(&ss(error)))})
}
fn value_error(msg: String) -> Value {
    err_result("value_error", &json!(msg))
}
fn auth_of(inp: &Map<String, Value>) -> (Value, Value) {
    let auth = dct(gv(inp, "auth"));
    let mut actor = get(&auth, &["actor", "user", "id"]);
    if actor.is_null() { actor = get(inp, &["actor", "user"]); }
    let role = if auth.contains_key("role") { auth["role"].clone() } else { gv(inp, "role").clone() };
    (actor, role)
}
fn bound_profile(inp: &Map<String, Value>) -> String {
    let bound = get(inp, &["bound_profile", "bound", "server_profile"]);
    if truthy(&bound) { return ss(&bound); }
    let env = dct(gv(inp, "env"));
    if truthy(gv(&env, ENV_PROFILE)) {
        let s = ss(gv(&env, ENV_PROFILE));
        let t = s.trim();
        return if t.is_empty() { DEFAULT_PROFILE.into() } else { t.to_string() };
    }
    DEFAULT_PROFILE.into()
}
fn allowlist(env: &Map<String, Value>, key: &str, default: &str) -> Vec<String> {
    match env.get(key) {
        None => vec![default.to_string()],
        Some(raw) => {
            let vals: Vec<String> = ss(raw).split(',')
                .map(|p| p.trim().to_string()).filter(|v| !v.is_empty()).collect();
            if vals.is_empty() { vec![default.to_string()] } else { vals }
        }
    }
}
fn validate_allowlisted(env: &Map<String, Value>, key: &str, default: &str,
                        value: &Value, label: &str) -> (Option<String>, Option<Value>) {
    let v = if value.is_null() { String::new() } else { ss(value).trim().to_string() };
    if v.is_empty() { return (None, None); }
    if !allowlist(env, key, default).contains(&v) {
        return (None, Some(value_error(format!("{} 不在白名单: {}", label, v))));
    }
    (Some(v), None)
}
fn check_lengths(args: &Map<String, Value>) -> Option<Value> {
    let mut keys: Vec<&String> = args.keys().collect();
    keys.sort();
    for k in keys {
        if let Value::String(s) = &args[k] {
            if s.chars().count() > MAX_ARG {
                return Some(value_error(format!("参数 {} 过长", k)));
            }
        }
    }
    None
}
fn authorize(actor: &Value, role: &Value) -> Option<Value> {
    if !truthy(actor) { return Some(value_error("缺少调用者身份".into())); }
    if !role.is_null() && !ROLES.contains(&ss(role).as_str()) {
        return Some(value_error(format!("未知角色: {}", ss(role))));
    }
    None
}
fn resolve_compartment(inp: &Map<String, Value>) -> (Option<String>, Option<Value>) {
    let args = dct(gv(inp, "args"));
    let env = dct(gv(inp, "env"));
    let defaults = dct(gv(inp, "defaults"));
    let default = {
        let d = gv(&defaults, "compartment");
        if truthy(d) { ss(d) }
        else if truthy(gv(&env, ENV_COMPARTMENT)) { ss(gv(&env, ENV_COMPARTMENT)) }
        else { PLACEHOLDER.into() }
    };
    let mut value = gv(&args, "compartment").clone();
    if value.is_null() { value = gv(inp, "compartment").clone(); }
    let (comp, err) = validate_allowlisted(&env, ENV_COMPARTMENTS, &default, &value, "compartment");
    if err.is_some() { return (None, err); }
    (Some(comp.unwrap_or(default)), None)
}
fn client_args(inp: &Map<String, Value>) -> (Option<Map<String, Value>>, Option<Value>) {
    let args = dct(gv(inp, "args"));
    let env = dct(gv(inp, "env"));
    let defaults = dct(gv(inp, "defaults"));
    let region_default = {
        let d = gv(&defaults, "region");
        if truthy(d) { ss(d) }
        else if truthy(gv(&env, ENV_REGION)) { ss(gv(&env, ENV_REGION)) }
        else { DEFAULT_REGION.into() }
    };
    let (region, err) = validate_allowlisted(&env, ENV_REGIONS, &region_default,
                                             gv(&args, "region"), "region");
    if err.is_some() { return (None, err); }
    let (comp, err) = resolve_compartment(inp);
    if err.is_some() { return (None, err); }
    let mut m = Map::new();
    m.insert("profile".into(), json!(bound_profile(inp)));
    m.insert("region".into(), json!(region.unwrap_or(region_default)));
    m.insert("compartment".into(), json!(comp.unwrap_or_default()));
    (Some(m), None)
}
fn stage_error(inp: &Map<String, Value>, kinds: &[(&str, &str)]) -> Option<Value> {
    let stage = ss(gv(inp, "error_stage"));
    for (k, kind) in kinds {
        if stage == *k {
            let e = if inp.contains_key("error_text") && truthy(gv(inp, "error_text")) {
                gv(inp, "error_text").clone()
            } else if truthy(gv(inp, "error")) {
                gv(inp, "error").clone()
            } else { json!(stage) };
            return Some(err_result(kind, &e));
        }
    }
    None
}
fn billing_check(inp: &Map<String, Value>) -> Option<Value> {
    let args = dct(gv(inp, "args"));
    let profile = gv(&args, "profile");
    if truthy(profile) && ss(profile) != bound_profile(inp) {
        return Some(value_error("profile 与绑定账号不一致".into()));
    }
    None
}
fn pre_tool(inp: &Map<String, Value>, billing: bool) -> (Option<Map<String, Value>>, Option<Value>) {
    if let Some(e) = check_lengths(&dct(gv(inp, "args"))) { return (None, Some(e)); }
    let (actor, role) = auth_of(inp);
    if let Some(e) = authorize(&actor, &role) { return (None, Some(e)); }
    if billing {
        if let Some(e) = billing_check(inp) { return (None, Some(e)); }
    }
    client_args(inp)
}
fn merge(base: Map<String, Value>, extra: Value) -> Value {
    let mut m = base;
    for (k, v) in dct(&extra) { m.insert(k, v); }
    Value::Object(m)
}
fn tools() -> Vec<Value> {
    let defs = [
        ("list_instances", "列出实例", json!({"type":"object","properties":{"region":{"type":"string"},"compartment":{"type":"string"}}}), json!([]), "tool_list_instances"),
        ("instance_detail", "查看实例详情", json!({"type":"object","properties":{"id":{"type":"string"},"region":{"type":"string"},"compartment":{"type":"string"}}}), json!(["id"]), "tool_instance_detail"),
        ("quota_summary", "查看免费额度汇总", json!({"type":"object","properties":{"region":{"type":"string"},"compartment":{"type":"string"}}}), json!([]), "tool_quota_summary"),
        ("cf_zones", "列出 Cloudflare 区域", json!({"type":"object","properties":{"name":{"type":"string"}}}), json!([]), "tool_cf_zones"),
        ("cf_dns_records", "列出 Cloudflare DNS 记录", json!({"type":"object","properties":{"zone":{"type":"string"},"name":{"type":"string"},"type":{"type":"string"}}}), json!(["zone"]), "tool_cf_dns"),
        ("health_check", "检查服务状态", json!({"type":"object","properties":{}}), json!([]), "mcp_health_check"),
    ];
    defs.iter().map(|(n, d, s, r, h)| json!({"name": n, "description": d,
        "inputSchema": s, "required": r, "handler": h})).collect()
}
fn rpc_err(code: i64, message: &str, rid: Value) -> Value {
    json!({"jsonrpc": "2.0", "id": rid,
           "error": {"code": code, "message": redact(message)}})
}
fn call_tool(params: &Value, result: &Value, error_stage: &str) -> Value {
    if !matches!(params, Value::Object(_)) {
        return json!({"rpc_error": {"code": -32602, "message": "params 必须是对象"}});
    }
    let p = dct(params);
    let name = gv(&p, "name");
    let names: Vec<String> = tools().iter().map(|t| ss(&t["name"])).collect();
    if !truthy(name) || !names.contains(&ss(name)) {
        return json!({"rpc_error": {"code": -32602,
            "message": format!("未知工具: {}", ss(name))}});
    }
    let arguments = if p.contains_key("arguments") { p["arguments"].clone() } else { json!({}) };
    let arguments = if arguments.is_null() { json!({}) } else { arguments };
    if !matches!(arguments, Value::Object(_)) {
        return json!({"rpc_error": {"code": -32602, "message": "arguments 必须是对象"}});
    }
    if error_stage == "type" {
        return json!({"rpc_error": {"code": -32602, "message": "参数类型错误"}});
    }
    let result = if matches!(result, Value::Object(_)) { result.clone() }
                 else { json!({"ok": true, "value": result}) };
    let text = redact(&dump_py(&result));
    let ok = dct(&result).get("ok").cloned().unwrap_or(json!(true));
    json!({"content": [{"type": "text", "text": text}],
           "isError": !truthy(&ok)})
}
fn handle(request: &Value, result: &Value, error_stage: &str) -> Option<Value> {
    if !matches!(request, Value::Object(_))
        || dct(request).get("jsonrpc") != Some(&json!("2.0")) {
        return Some(rpc_err(-32600, "无效请求", Value::Null));
    }
    let req = dct(request);
    let rid = gv(&req, "id").clone();
    let method = gv(&req, "method");
    if !matches!(method, Value::String(_)) {
        return Some(rpc_err(-32600, "无效请求", rid));
    }
    let method = ss(method);
    if method.starts_with("notifications/") { return None; }
    if error_stage == "rpc" {
        return Some(rpc_err(-32603, "内部错误", rid));
    }
    match method.as_str() {
        "initialize" => Some(json!({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}})),
        "tools/list" => {
            let ts: Vec<Value> = tools().iter().map(|t| json!({
                "name": t["name"], "description": t["description"],
                "inputSchema": t["inputSchema"]})).collect();
            Some(json!({"jsonrpc": "2.0", "id": rid, "result": {"tools": ts}}))
        }
        "tools/call" => {
            let called = call_tool(gv(&req, "params"), result, error_stage);
            if let Some(e) = dct(&called).get("rpc_error") {
                let ed = dct(e);
                let code = ed.get("code").and_then(|c| c.as_i64()).unwrap_or(-32603);
                Some(rpc_err(code, &ss(gv(&ed, "message")), rid))
            } else {
                Some(json!({"jsonrpc": "2.0", "id": rid, "result": called}))
            }
        }
        _ => {
            if error_stage == "other" {
                Some(rpc_err(-32603, "内部错误", rid))
            } else {
                Some(rpc_err(-32601, &format!("未知方法: {}", method), rid))
            }
        }
    }
}
fn cf_pre(inp: &Map<String, Value>) -> (Option<Map<String, Value>>, Option<Value>) {
    let present = if inp.contains_key("module_present") {
        gv(inp, "module_present").clone()
    } else { json!(true) };
    if !truthy(&present) {
        return (None, Some(err_result("cf_error", &json!(CF_NOT_READY))));
    }
    let (client, err) = pre_tool(inp, true);
    if err.is_some() { return (None, err); }
    if let Some(e) = stage_error(inp, &[("cf", "cf_error"), ("value", "value_error"),
                                        ("other", "cf_error")]) {
        return (None, Some(e));
    }
    (client, None)
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    let r = match op {
        "mcp_constants" => json!({"ok": true, "name": SERVER_NAME,
            "version": SERVER_VERSION, "protocol_version": PROTOCOL_VERSION,
            "max_line": MAX_LINE, "max_arg": MAX_ARG,
            "detail_fields": DETAIL_FIELDS, "env_profile": ENV_PROFILE,
            "env_region": ENV_REGION, "env_compartment": ENV_COMPARTMENT,
            "default_profile": DEFAULT_PROFILE, "default_region": DEFAULT_REGION,
            "placeholder_compartment": PLACEHOLDER, "roles": ROLES}),
        "mcp_import_state" => {
            let oci_ok = if inp.contains_key("oci_import_ok") { gv(inp, "oci_import_ok").clone() } else { json!(true) };
            let cf_ok = if inp.contains_key("cf_import_ok") { gv(inp, "cf_import_ok").clone() } else { json!(true) };
            json!({"ok": true, "path_inserted": true,
                "oci_available": truthy(&oci_ok), "cf_available": truthy(&cf_ok),
                "cf_error": if truthy(&cf_ok) { Value::Null }
                    else { json!(if truthy(gv(inp, "cf_error")) { ss(gv(inp, "cf_error")) } else { CF_NOT_READY.into() }) }})
        }
        "server_profile" => {
            let bound = get(inp, &["bound_profile", "bound"]);
            let env = dct(gv(inp, "env"));
            if truthy(&bound) {
                json!({"ok": true, "profile": ss(&bound), "source": "bound"})
            } else if truthy(gv(&env, ENV_PROFILE)) {
                json!({"ok": true, "profile": ss(gv(&env, ENV_PROFILE)).trim(), "source": "env"})
            } else {
                json!({"ok": true, "profile": DEFAULT_PROFILE, "source": "default"})
            }
        }
        "current_actor" => {
            let user = gv(inp, "user").clone();
            let mut actor = Value::Null;
            if matches!(user, Value::Object(_)) {
                actor = get(&dct(&user), &["id", "name", "actor"]);
            } else if truthy(&user) {
                actor = user.clone();
            }
            if actor.is_null() { actor = gv(inp, "actor").clone(); }
            let role = if truthy(gv(inp, "role")) { gv(inp, "role").clone() }
                       else { gv(&dct(&user), "role").clone() };
            json!({"ok": true, "actor": actor,
                   "bound_profile": bound_profile(inp), "role": role})
        }
        "allowlist_values" => {
            let env = dct(gv(inp, "env"));
            let key = {
                let k = get(inp, &["env_key", "key"]);
                if truthy(&k) { ss(&k) } else { ENV_REGIONS.into() }
            };
            let default = if truthy(gv(inp, "default")) { ss(gv(inp, "default")) }
                          else { DEFAULT_REGION.into() };
            json!({"ok": true, "env_key": key,
                   "values": allowlist(&env, &key, &default)})
        }
        "validate_allowlisted" => {
            let env = dct(gv(inp, "env"));
            let key = {
                let k = get(inp, &["env_key", "key"]);
                if truthy(&k) { ss(&k) } else { ENV_REGIONS.into() }
            };
            let default = if truthy(gv(inp, "default")) { ss(gv(inp, "default")) }
                          else { DEFAULT_REGION.into() };
            let label = if truthy(gv(inp, "label")) { ss(gv(inp, "label")) } else { key.clone() };
            let (value, err) = validate_allowlisted(&env, &key, &default,
                                                    gv(inp, "value"), &label);
            if let Some(e) = err { e } else { json!({"ok": true, "value": value}) }
        }
        "authorize_resource" => {
            let (actor, role) = auth_of(inp);
            if let Some(e) = authorize(&actor, &role) { e }
            else { json!({"ok": true, "actor": actor, "role": role}) }
        }
        "make_client_args" => {
            if let Some(e) = check_lengths(&dct(gv(inp, "args"))) { e }
            else {
                let (client, err) = client_args(inp);
                if let Some(e) = err { e }
                else {
                    let c = client.unwrap();
                    let calls = json!([{"call": "make_client",
                        "profile": c["profile"], "region": c["region"]}]);
                    let mut m = Map::new();
                    m.insert("ok".into(), json!(true));
                    merge(m, merge(c, json!({"calls": calls})))
                }
            }
        }
        "resolve_compartment_arg" => {
            let (comp, err) = resolve_compartment(inp);
            if let Some(e) = err { e }
            else { json!({"ok": true, "compartment": comp}) }
        }
        "unwrap_mcp_data" => {
            let data = gv(inp, "data").clone();
            if matches!(data, Value::Object(_)) && dct(&data).contains_key("data") {
                json!({"ok": true, "value": dct(&data)["data"]})
            } else { json!({"ok": true, "value": data}) }
        }
        "redact_mcp_text" => {
            let text = gv(inp, "text");
            if !truthy(text) {
                json!({"ok": true, "text": if matches!(text, Value::String(_)) { text.clone() } else { json!(ss(text)) }})
            } else { json!({"ok": true, "text": redact(&ss(text))}) }
        }
        "check_arg_length" => {
            let value = get(inp, &["value", "arg", "text"]);
            let label = if truthy(gv(inp, "label")) { ss(gv(inp, "label")) } else { "参数".into() };
            if let Value::String(s) = &value {
                if s.chars().count() > MAX_ARG {
                    value_error(format!("{} 过长", label))
                } else { json!({"ok": true, "length": s.chars().count()}) }
            } else { json!({"ok": true, "length": 0}) }
        }
        "tool_error_result" => {
            let kind = if truthy(gv(inp, "kind")) { ss(gv(inp, "kind")) } else { "error".into() };
            let e = if truthy(gv(inp, "error_text")) { gv(inp, "error_text").clone() }
                    else if truthy(gv(inp, "error")) { gv(inp, "error").clone() }
                    else { json!("") };
            err_result(&kind, &e)
        }
        "tool_list_instances" => {
            let (client, err) = pre_tool(inp, false);
            if let Some(e) = err { e }
            else if let Some(e) = stage_error(inp, &[("oci", "oci_error"),
                ("value", "value_error"), ("other", "oci_error")]) { e }
            else {
                let c = client.unwrap();
                let region = ss(&c["region"]);
                let items: Vec<Value> = lst(gv(inp, "items")).iter().map(|it| {
                    let d = dct(it);
                    let name = if truthy(gv(&d, "name")) { gv(&d, "name").clone() }
                               else { gv(&d, "display_name").clone() };
                    let state = ["state", "lifecycle_state", "lifecycle-state"].iter()
                        .map(|k| gv(&d, k).clone()).find(|v| truthy(v))
                        .unwrap_or(Value::Null);
                    let reg = if truthy(gv(&d, "region")) { gv(&d, "region").clone() }
                              else { json!(region) };
                    json!({"id": gv(&d, "id"), "name": name, "state": state,
                           "shape": gv(&d, "shape"), "region": reg})
                }).collect();
                let calls = json!([{"call": "list_instances",
                    "compartment": c["compartment"]}]);
                let mut m = Map::new();
                m.insert("ok".into(), json!(true));
                merge(m, merge(c, json!({"count": items.len(),
                    "instances": items, "calls": calls})))
            }
        }
        "tool_instance_detail" => {
            let args = dct(gv(inp, "args"));
            let mut iid = get(inp, &["id", "instance_id"]);
            if !truthy(&iid) { iid = get(&args, &["id", "instance_id"]); }
            if !truthy(&iid) || ss(&iid).trim().is_empty() {
                value_error("缺少实例 id".into())
            } else if matches!(&iid, Value::String(s) if s.chars().count() > MAX_ARG) {
                value_error("参数 id 过长".into())
            } else {
                let (client, err) = pre_tool(inp, false);
                if let Some(e) = err { e }
                else if let Some(e) = stage_error(inp, &[("oci", "oci_error"),
                    ("value", "value_error"), ("other", "oci_error")]) { e }
                else {
                    let mut data = gv(inp, "data").clone();
                    if matches!(data, Value::Object(_)) && dct(&data).contains_key("data") {
                        data = dct(&data)["data"].clone();
                    }
                    if !matches!(data, Value::Object(_)) {
                        err_result("oci_error", &json!("实例详情格式异常"))
                    } else {
                        let d = dct(&data);
                        let mut detail = Map::new();
                        for k in DETAIL_FIELDS {
                            if let Some(v) = d.get(k) { detail.insert(k.into(), v.clone()); }
                        }
                        let c = client.unwrap();
                        let calls = json!([{"call": "get_instance", "id": ss(&iid)}]);
                        let mut m = Map::new();
                        m.insert("ok".into(), json!(true));
                        merge(m, merge(c, json!({"instance": detail, "calls": calls})))
                    }
                }
            }
        }
        "authorize_billing" => {
            let (actor, role) = auth_of(inp);
            if let Some(e) = authorize(&actor, &role) { e }
            else if let Some(e) = billing_check(inp) { e }
            else { json!({"ok": true, "actor": actor, "profile": bound_profile(inp)}) }
        }
        "tool_quota_summary" => {
            let (client, err) = pre_tool(inp, true);
            if let Some(e) = err { e }
            else if let Some(e) = stage_error(inp, &[("oci", "oci_error"),
                ("value", "value_error"), ("other", "oci_error")]) { e }
            else {
                let c = client.unwrap();
                let results = dct(gv(inp, "results"));
                let pick = |k: &str| {
                    let v = gv(&results, k);
                    if truthy(v) { v.clone() } else { json!({}) }
                };
                let (a1, e2, boot) = (pick("a1"), pick("e2"), pick("boot"));
                let summary = if matches!(gv(&results, "summary"), Value::Object(_)) {
                    gv(&results, "summary").clone()
                } else { json!({"a1": a1, "e2": e2, "boot": boot}) };
                let calls = json!([{"call": "quota_summary",
                    "compartment": c["compartment"]}]);
                let mut m = Map::new();
                m.insert("ok".into(), json!(true));
                merge(m, merge(c, json!({"a1": a1, "e2": e2, "boot": boot,
                    "summary": summary, "calls": calls})))
            }
        }
        "tool_cf_zones" => {
            let (client, err) = cf_pre(inp);
            if let Some(e) = err { e }
            else {
                let c = client.unwrap();
                let results = dct(gv(inp, "results"));
                let src = if truthy(gv(&results, "zones")) { gv(&results, "zones").clone() }
                          else { gv(inp, "zones").clone() };
                let zones: Vec<Value> = lst(&src).iter().map(|z| {
                    let d = dct(z);
                    json!({"id": gv(&d, "id"), "name": gv(&d, "name"),
                           "status": gv(&d, "status")})
                }).collect();
                let name = gv(&dct(gv(inp, "args")), "name").clone();
                json!({"ok": true, "profile": c["profile"],
                    "name": if truthy(&name) { name } else { Value::Null },
                    "count": zones.len(), "zones": zones})
            }
        }
        "tool_cf_dns" => {
            let args = dct(gv(inp, "args"));
            let mut zone = gv(&args, "zone").clone();
            if !truthy(&zone) { zone = gv(inp, "zone").clone(); }
            if !truthy(&zone) || ss(&zone).trim().is_empty() {
                value_error("缺少 zone".into())
            } else {
                let (client, err) = cf_pre(inp);
                if let Some(e) = err { e }
                else {
                    let c = client.unwrap();
                    let results = dct(gv(inp, "results"));
                    let src = if truthy(gv(&results, "records")) { gv(&results, "records").clone() }
                              else { gv(inp, "records").clone() };
                    let records: Vec<Value> = lst(&src).iter().map(|r| {
                        let d = dct(r);
                        json!({"type": gv(&d, "type"), "name": gv(&d, "name"),
                            "content": gv(&d, "content"),
                            "proxied": truthy(gv(&d, "proxied")),
                            "ttl": if truthy(gv(&d, "ttl")) { gv(&d, "ttl").clone() } else { json!(1) }})
                    }).collect();
                    let name = gv(&args, "name").clone();
                    let rtype = gv(&args, "type").clone();
                    json!({"ok": true, "profile": c["profile"], "zone": ss(&zone),
                        "name": if truthy(&name) { name } else { Value::Null },
                        "type": if truthy(&rtype) { rtype } else { Value::Null },
                        "count": records.len(), "records": records})
                }
            }
        }
        "mcp_tool_defs" => json!({"ok": true, "count": tools().len(), "tools": tools()}),
        "get_mcp_tools" => {
            let ts: Vec<Value> = tools().iter().map(|t| json!({
                "name": t["name"], "description": t["description"],
                "inputSchema": t["inputSchema"]})).collect();
            json!({"ok": true, "count": ts.len(), "tools": ts})
        }
        "rpc_error_response" => {
            let code = gv(inp, "code").as_i64().unwrap_or(-32603);
            let msg = if truthy(gv(inp, "message")) { ss(gv(inp, "message")) } else { "error".into() };
            rpc_err(code, &msg, gv(inp, "id").clone())
        }
        "rpc_result_response" => json!({"jsonrpc": "2.0", "id": gv(inp, "id"),
                                        "result": gv(inp, "result")}),
        "call_mcp_tool" => call_tool(gv(inp, "params"), gv(inp, "result"),
                                     &ss(gv(inp, "error_stage"))),
        "handle_rpc_request" => json!({"response":
            handle(gv(inp, "request"), gv(inp, "result"),
                   &ss(gv(inp, "error_stage")))}),
        "serve_rpc_lines" => {
            let lines = lst(gv(inp, "lines"));
            let results = lst(gv(inp, "results"));
            let mut out: Vec<String> = vec![];
            let mut ri = 0usize;
            for line in &lines {
                let request: Value;
                if matches!(line, Value::Object(_)) {
                    request = line.clone();
                } else {
                    let raw = ss(line);
                    if raw.trim().is_empty() { continue; }
                    if raw.len() > MAX_LINE {
                        out.push(dump_py(&rpc_err(-32700, "请求过长", Value::Null)));
                        continue;
                    }
                    match serde_json::from_str::<Value>(&raw) {
                        Ok(v) => request = v,
                        Err(_) => {
                            out.push(dump_py(&rpc_err(-32700, "解析错误", Value::Null)));
                            continue;
                        }
                    }
                }
                let mut result = Value::Null;
                if matches!(request, Value::Object(_))
                    && dct(&request).get("method") == Some(&json!("tools/call")) {
                    if ri < results.len() {
                        result = results[ri].clone();
                        ri += 1;
                    }
                }
                if let Some(resp) = handle(&request, &result, "") {
                    out.push(dump_py(&resp));
                }
            }
            json!({"ok": true, "output_lines": out, "flushed": true, "eof": true})
        }
        "mcp_main" => json!({"ok": true, "transport": "stdio",
                             "calls": [{"call": "serve"}]}),
        _ => return None,
    };
    Some(r)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn redact_basic() {
        assert_eq!(redact("token=abc123 ip 203.0.113.9"),
                   "token=[已脱敏] ip 203.0.113.9");
        assert_eq!(redact("host 198.51.100.7"), "host 203.0.113.7");
        assert_eq!(redact("at 12:34:56"), "at 12:34:56");
    }
    #[test]
    fn redact_ocid_ipv6() {
        assert_eq!(redact("ocid1.instance.oc1..abcdef"),
                   "ocid1.…cdef");
        assert_eq!(redact("addr 2001:db8:1:2:3:4:5:6 end"),
                   "addr 2001:db8::6 end");
    }
    #[test]
    fn redact_quoted_and_unicode() {
        // Quoted values are swallowed whole, quotes re-emitted.
        assert_eq!(redact("password=\"fake pass phrase\" tail"),
                   "password=\"[已脱敏]\" tail");
        assert_eq!(redact("token='fake tok' end"),
                   "token='[已脱敏]' end");
        assert_eq!(redact("Bearer \"fake.tok\" x"),
                   "Bearer \"[已脱敏]\" x");
        assert_eq!(redact("{\"password\": \"fake123\"}"),
                   "{\"password\": \"[已脱敏]\"}");
        assert_eq!(redact("password=\"unterminated fake"),
                   "password=\"[已脱敏]");
        // Enclosing-string quote survives.
        assert_eq!(redact("msg=\"token=fake123\" done"),
                   "msg=\"token=[已脱敏]\" done");
        // İ lowercases to two chars; ASCII fold must not misalign.
        assert_eq!(redact("İ password=fake123 Bearer fake456"),
                   "İ password=[已脱敏] Bearer [已脱敏]");
        assert_eq!(redact("İİ PASSWORD = \"Fake Upper\""),
                   "İİ PASSWORD = \"[已脱敏]\"");
    }
    #[test]
    fn allowlist_validate() {
        let env = dct(&json!({"MBOT_MCP_REGIONS": "ap-singapore-1, us-sanjose-1"}));
        assert_eq!(allowlist(&env, ENV_REGIONS, DEFAULT_REGION).len(), 2);
        let (v, e) = validate_allowlisted(&env, ENV_REGIONS, DEFAULT_REGION,
                                          &json!("eu-frankfurt-1"), "region");
        assert!(v.is_none() && e.is_some());
    }
    #[test]
    fn rpc_handle() {
        let r = handle(&json!({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                       &Value::Null, "").unwrap();
        assert_eq!(r["result"]["protocolVersion"], json!(PROTOCOL_VERSION));
        assert!(handle(&json!({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                       &Value::Null, "").is_none());
    }
}

fn main() {
    let mut buf = String::new();
    let mut limited = std::io::stdin().take(1024 * 1024 + 1);
    let _ = limited.read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!("{}", json!({"ok":false,"error":{"code":code,"message":msg}}));
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    let obj = match &req {
        Value::Object(o) => o.clone(),
        _ => fail("bad_input", "request must be an object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(obj.get("op").unwrap_or(&Value::Null));
    let input = match obj.get("input") {
        Some(Value::Object(o)) => o.clone(),
        Some(_) => fail("bad_input", "input must be an object"),
        None => Map::new(),
    };
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}
