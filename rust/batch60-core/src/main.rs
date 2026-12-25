//! Batch60 pure-logic core: web/routes/tftp (VERSION 3.42 mirror).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const WIDE_OPEN: &str = "⚠️ 来源为全部（0.0.0.0/0）：UDP 69 将对全网放行，任何人都能拉取救砖启动文件，请确认这是你想要的；建议改选“面板本机出口 IP”或“待救实例子网”。";
const KINDS: [&str; 4] = ["browser", "all", "server", "custom"];

fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}

/// Python repr approximation for synthetic scalar inputs.
fn py_repr(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => format!(
            "'{}'", t.replace('\\', "\\\\").replace('\'', "\\'")),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{f:.1}")
                } else { format!("{f}") }
            } else { n.to_string() }
        }
        other => other.to_string(),
    }
}


/// Python str() approximation for f-string interpolation.
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}

fn err(status: i64, message: &str) -> Value {
    json!({"status": status, "body": {"ok": false, "error": message}})
}
fn oci_err(text: &Value) -> Value {
    json!({"status": 502,
           "body": {"ok": false, "error": format!("<oci_error:{}>", s(text))}})
}
fn last8(v: &Value) -> String {
    let t = s(v);
    let chars: Vec<char> = t.chars().collect();
    let start = chars.len().saturating_sub(8);
    chars[start..].iter().collect()
}

fn preview_body(node_ip: &Value, source: &Value, kind: &Value,
                minutes: &Value, stop_after: &Value, ufw: &Value,
                expires_iso: &Value, sl_id: &Value,
                shared_warning: &Value) -> Value {
    let mut actions: Vec<Value> = Vec::new();
    if truthy(sl_id) {
        actions.push(json!(format!(
            "面板安全组（…{}）加 UDP 69 入方向规则，只放来源 {}",
            last8(sl_id), s(source))));
    } else {
        actions.push(json!("面板安全组未配置：确认后会直接报错，不会放行"));
    }
    if ufw == &Value::Bool(true) {
        actions.push(json!("本机 UFW：ufw allow 69/udp"));
    } else if ufw == &Value::Bool(false) {
        actions.push(json!("本机 UFW 未启用：只走 OCI 安全列表"));
    } else {
        actions.push(json!("本机 UFW 状态未知：只走 OCI 安全列表"));
    }
    let mut preview = Map::new();
    preview.insert("node_ip".into(), node_ip.clone());
    preview.insert("allowed_source".into(), source.clone());
    preview.insert("kind".into(), kind.clone());
    preview.insert("auto_off_minutes".into(), minutes.clone());
    preview.insert("expires_at".into(), expires_iso.clone());
    preview.insert("stop_after".into(), stop_after.clone());
    preview.insert("firewall_actions".into(), Value::Array(actions));
    preview.insert("shared_warning".into(), shared_warning.clone());
    if s(source) == "0.0.0.0/0" {
        preview.insert("wide_open_warning".into(), json!(WIDE_OPEN));
    }
    json!({"ok": true, "needs_confirm": true, "preview": preview,
           "shared_warning": shared_warning})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "panel_cli" => {
            let region = get(inp, "region");
            if !truthy(region) {
                json!([false, s(get(inp, "missing_error"))])
            } else {
                let mut found = None;
                if let Some(list) = get(inp, "profiles").as_array() {
                    for p in list {
                        if !p.is_object() { continue; }
                        let mut pregion = get(p, "region").clone();
                        if pregion.is_null() {
                            pregion = get(get(p, "cfg"), "region").clone();
                        }
                        if &pregion == region {
                            found = Some(json!({"name": get(p, "name"),
                                                "region": region}));
                            break;
                        }
                    }
                }
                match found {
                    Some(v) => json!([true, v]),
                    None => json!([false, format!(
                        "面板安全组在区域 {}，但面板未配置该区域的账号，无法自动放行 UDP 69",
                        s(region))]),
                }
            }
        }
        "instance_subnet" => {
            let subnet_id = get(inp, "subnet_id");
            if !truthy(subnet_id) {
                json!([false, format!("实例 {} 没有主 VNIC 所在子网",
                                      py_str(get(inp, "instance_id")))])
            } else {
                let subnet = get(inp, "subnet");
                let mut cidr = get(subnet, "cidr-block").clone();
                if !truthy(&cidr) { cidr = get(subnet, "cidr_block").clone(); }
                if !truthy(&cidr) {
                    json!([false, format!(
                        "子网 {} 没有 CIDR，无法作允许来源", py_str(subnet_id))])
                } else if truthy(get(inp, "normalized")) {
                    json!([true, get(inp, "normalized")])
                } else {
                    json!([true, cidr])
                }
            }
        }
        "resolve_source" => {
            let body = get(inp, "body");
            let instance = s(get(body, "instance")).trim();
            if !instance.is_empty() {
                if !truthy(get(inp, "cli_present")) {
                    json!([false,
                        "按实例子网解析来源需要 OCI 客户端（请确认账号已配置）"])
                } else {
                    json!([true, {"source": get(inp, "instance_cidr"),
                                  "kind": "instance"}])
                }
            } else {
                let kind = s(get(body, "kind")).trim();
                let source = s(get(body, "source")).trim();
                if !kind.is_empty() && !KINDS.contains(&kind) {
                    json!([false, format!(
                        "来源种类非法（只支持 browser / all / server / custom / instance，收到 {}）",
                        py_repr(&json!(kind)))])
                } else if kind.is_empty() && source.is_empty() {
                    json!([true, {"source": "0.0.0.0/0", "kind": "all"}])
                } else if kind == "all" {
                    json!([true, {"source": "0.0.0.0/0", "kind": "all"}])
                } else {
                    let mut resolved = get(inp, "resolved_source").clone();
                    if !truthy(&resolved) && !source.is_empty() {
                        resolved = json!(source);
                    }
                    if !truthy(&resolved) && (kind == "browser" || kind.is_empty()) {
                        resolved = get(inp, "client_ip").clone();
                    }
                    let out_kind = if !kind.is_empty() { kind }
                        else if !source.is_empty() { "custom" }
                        else { "browser" };
                    json!([true, {"source": resolved, "kind": out_kind}])
                }
            }
        }
        "tftp_preview" => preview_body(
            get(inp, "node_ip"), get(inp, "source"), get(inp, "kind"),
            get(inp, "minutes"), get(inp, "stop_after"), get(inp, "ufw"),
            get(inp, "expires_iso"), get(inp, "sl_id"),
            get(inp, "shared_warning")),
        "tftp_status_route" => {
            let mut body = Map::new();
            body.insert("ok".into(), json!(true));
            for (k, v) in obj(get(inp, "status")) { body.insert(k, v); }
            json!({"status": 200, "body": body})
        }
        "tftp_start_route" => {
            let body = get(inp, "body");
            let minutes = if body.get("minutes").is_some() {
                get(body, "minutes").clone()
            } else { json!(30) };
            let minutes_ok = minutes.as_i64()
                .map(|m| (5..=480).contains(&m)).unwrap_or(false);
            if !minutes_ok {
                err(400, &format!(
                    "自动关时长须为 5–480 的整数分钟，收到 {}",
                    py_repr(&minutes)))
            } else if !truthy(get(body, "preview"))
                && !truthy(get(body, "confirm")) {
                err(400, "开启 TFTP 节点需要确认：请先带 preview=true 看预览，再带 confirm=true 确认执行")
            } else {
                let stage = s(get(inp, "error_stage"));
                let text = get(inp, "error_text");
                if stage == "instance_value" || stage == "source_value" {
                    err(400, s(text))
                } else if stage == "instance_oci" {
                    oci_err(text)
                } else if truthy(get(body, "preview"))
                    && !truthy(get(body, "confirm")) {
                    let node_ip = if stage == "node_value" {
                        Value::Null
                    } else { get(inp, "node_ip").clone() };
                    let stop = s(get(body, "stop_after")).trim();
                    let stop_after = if stop.is_empty() { Value::Null }
                        else { json!(stop) };
                    json!({"status": 200, "body": preview_body(
                        &node_ip, get(inp, "source"), get(inp, "kind"),
                        &minutes, &stop_after, get(inp, "ufw"),
                        get(inp, "expires_iso"), get(inp, "sl_id"),
                        get(inp, "shared_warning"))})
                } else if stage == "node_retry_value" {
                    err(400, &format!(
                        "无法获取面板服务器本机出口 IP（节点 IP 定不下来）：{}",
                        s(text)))
                } else if stage == "panel_value" || stage == "start_value" {
                    err(400, s(text))
                } else if stage == "panel_oci" {
                    oci_err(text)
                } else if stage == "start_other" {
                    err(502, &format!("开启 TFTP 节点失败：{}", s(text)))
                } else {
                    let mut out = Map::new();
                    out.insert("ok".into(), json!(true));
                    for (k, v) in obj(get(inp, "status")) { out.insert(k, v); }
                    json!({"status": 200, "body": out,
                           "log": {"action": "tftp_start",
                                   "username": get(inp, "username"),
                                   "minutes": minutes}})
                }
            }
        }
        "tftp_stop_route" => {
            let body = get(inp, "body");
            let status = get(inp, "status");
            if !truthy(get(body, "preview")) && !truthy(get(body, "confirm")) {
                err(400, "关闭 TFTP 节点需要确认：请先带 preview=true 看预览，再带 confirm=true 确认执行")
            } else {
                let enabled = truthy(get(status, "enabled"));
                if truthy(get(body, "preview"))
                    && !truthy(get(body, "confirm")) {
                    let mut actions: Vec<Value> = Vec::new();
                    if enabled {
                        actions.push(json!("停止本地 TFTP 服务（UDP 69）"));
                        if truthy(get(status, "target_sl_id")) {
                            actions.push(json!(format!(
                                "收回面板安全组（…{}）上的 UDP 69 规则（来源 {}）",
                                last8(get(status, "target_sl_id")),
                                s(get(status, "allowed_source")))));
                        }
                        if truthy(get(status, "ufw_active")) {
                            actions.push(json!(
                                "本机 UFW：ufw delete allow 69/udp"));
                        }
                        actions.push(json!("清除环境变量 MBOT_TFTP_NODE"));
                    } else {
                        actions.push(json!("TFTP 节点当前已关闭，无需任何操作"));
                    }
                    json!({"status": 200, "body": {
                        "ok": true, "needs_confirm": true,
                        "preview": {"enabled": enabled,
                                    "node_ip": get(status, "node_ip"),
                                    "allowed_source":
                                        get(status, "allowed_source"),
                                    "actions": actions}}})
                } else if !enabled {
                    let mut out = obj(status);
                    out.insert("ok".into(), json!(true));
                    out.insert("already_off".into(), json!(true));
                    json!({"status": 200, "body": out})
                } else if truthy(get(inp, "error_text")) {
                    err(502, &format!("关闭 TFTP 节点失败：{}",
                                      s(get(inp, "error_text"))))
                } else {
                    let mut out = Map::new();
                    out.insert("ok".into(), json!(true));
                    for (k, v) in obj(get(inp, "stopped")) { out.insert(k, v); }
                    json!({"status": 200, "body": out,
                           "log": {"action": "tftp_stop",
                                   "username": get(inp, "username")}})
                }
            }
        }
        "tftp_body_defaults" => json!({
            "start": {"minutes": 30, "kind": "", "source": "",
                      "instance": "", "stop_after": "", "profile": "",
                      "region": null, "preview": false, "confirm": false},
            "stop": {"preview": false, "confirm": false}}),
        "tftp_constants" => json!({
            "port": 69, "default_minutes": 30, "min_minutes": 5,
            "max_minutes": 480,
            "kinds": ["browser", "all", "server", "custom", "instance"],
            "all_source": "0.0.0.0/0",
            "routes": [{"method": "GET", "path": "/api/tftp/status"},
                       {"method": "POST", "path": "/api/tftp/start"},
                       {"method": "POST", "path": "/api/tftp/stop"}]}),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let inp = req.get("input").cloned().unwrap_or_else(|| json!({}));
    if !inp.is_object() {
        fail("bad_input", "input must be an object");
    }
    match dispatch(op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn repr_approx() {
        assert_eq!(py_repr(&json!("x")), "'x'");
        assert_eq!(py_repr(&Value::Null), "None");
        assert_eq!(py_repr(&json!(true)), "True");
        assert_eq!(py_repr(&json!(30)), "30");
    }
    #[test]
    fn last8_chars() {
        assert_eq!(last8(&json!("ocid1.securitylist.oc1..abcdefgh")),
                   "abcdefgh");
        assert_eq!(last8(&json!("short")), "short");
    }
    #[test]
    fn preview_wide_open() {
        let v = preview_body(&json!("192.0.2.1"), &json!("0.0.0.0/0"),
                             &json!("all"), &json!(30), &Value::Null,
                             &json!(true), &json!("2026-12-25T18:30:00"),
                             &json!("sl-12345678"), &Value::Null);
        assert_eq!(v["preview"]["wide_open_warning"], json!(WIDE_OPEN));
        assert_eq!(v["needs_confirm"], json!(true));
    }
    #[test]
    fn resolve_kinds() {
        let v = dispatch("resolve_source",
                         &json!({"body": {"kind": "bogus"}})).unwrap();
        assert_eq!(v[0], json!(false));
        let v = dispatch("resolve_source", &json!({"body": {}})).unwrap();
        assert_eq!(v[1]["kind"], json!("all"));
    }
}
