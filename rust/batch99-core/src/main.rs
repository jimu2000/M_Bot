// Batch99 pure logic core: handlers_extra last6 finale openport/clients/
// restart/upgrade/OraclePing/CF-IP + dispatch (VERSION 3.52, zh).
// Python spec mirror; shadow pool only. stdin/stdout JSON, schema_version=1.
// No network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

type Obj = Map<String, Value>;

fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::String(t)) => t.clone(),
        Some(Value::Number(n)) => {
            if let Some(f) = n.as_f64() {
                if n.is_f64() && f == f.trunc() && f.abs() < 1e15 {
                    return format!("{:.1}", f);
                }
            }
            n.to_string()
        }
        Some(other) => other.to_string(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d<'a>(v: Option<&'a Value>) -> Option<&'a Obj> {
    match v { Some(Value::Object(o)) => Some(o), _ => None }
}
fn lst<'a>(v: Option<&'a Value>) -> Vec<&'a Value> {
    match v { Some(Value::Array(a)) => a.iter().collect(), _ => Vec::new() }
}
fn get<'a>(o: Option<&'a Obj>, k: &str) -> Option<&'a Value> { o.and_then(|m| m.get(k)) }
fn or_v<'a>(vals: &[Option<&'a Value>]) -> Option<&'a Value> {
    for v in vals { if truthy(*v) { return *v; } }
    None
}
fn or_s(vals: &[Option<&Value>], default: &str) -> String {
    match or_v(vals) { Some(v) => s(Some(v)), None => default.to_string() }
}
fn num(v: Option<&Value>) -> Option<f64> {
    match v {
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(t)) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn btn(text: String, cb: String) -> Value { json!({"text": text, "callback_data": cb}) }
fn url_btn(text: &str, url: &str) -> Value {
    json!({"text": text, "callback_data": format!("url:{}", url), "url": url})
}
fn back_row() -> Value { json!([btn("⬅️ 返回".into(), "o:menu".into())]) }
fn ret(action: &str, text: String, keyboard: Vec<Value>, calls: Vec<Value>,
       extra: Vec<(&str, Value)>) -> Value {
    let mut o = Map::new();
    o.insert("ok".into(), json!(true));
    o.insert("action".into(), json!(action));
    o.insert("text".into(), json!(text));
    o.insert("keyboard".into(), json!(keyboard));
    o.insert("calls".into(), json!(calls));
    o.insert("logs".into(), json!(Vec::<String>::new()));
    for (k, v) in extra { o.insert(k.into(), v); }
    Value::Object(o)
}
fn parse_idx(raw: &str) -> Option<i64> { raw.trim().parse::<i64>().ok() }
fn confirm_kb(kind: &str, target: &str) -> Vec<Value> {
    let cb = if target.is_empty() { format!("confirm:{}", kind) }
             else { format!("confirm:{}:{}", kind, target) };
    vec![json!([btn("✅ 确认".into(), cb), btn("❌ 取消".into(), "o:menu".into())])]
}
fn tail_chars(t: &str, n: usize) -> String {
    let c: Vec<char> = t.chars().collect();
    let start = c.len().saturating_sub(n);
    c[start..].iter().collect()
}

const SERVICES: [(&str, &str); 2] = [("mbot-web", "WEB 面板"), ("mbot-bot", "机器人")];
const DEFAULT_PANEL_PORT: i64 = 8080;
const REGIONPING_URL: &str = "https://regionping.example.com";
const CFST_GITHUB_URL: &str = "https://github.com/XIU2/CloudflareSpeedTest";
const CF_SPEED_URL: &str = "https://speed.cloudflare.com";
const DISPATCH_KEYS: [&str; 59] = [
    "boot","ip","changeip","resume","ipv6","resize","volumes","users","monitor",
    "autostart","openport","workflows","profiles","clients","health","autoip",
    "presets","subscription","traffic","quota","tasks","load","cost",
    "monthly_cost","mfa","daily","emails","restart","upgrade","regions","logs",
    "batch","a1health","traffic_guard","keepalive","sslwatch","objectstorage",
    "email","plans","bark","rescue","oracleping","cfip","firewall","a1audit",
    "emaildomains","tftp","cost_guard","inbox","security_guard","domains",
    "rename","dd","console","bootswap","bootbackup","bootbackup-del",
    "memballoon","memclear"];
fn handler_name(key: &str) -> String {
    let fn_name = format!("handle_{}", key.replace('-', "_"));
    if key == "memballoon" || key == "memclear" {
        format!("handlers_client.{}", fn_name)
    } else {
        format!("handlers_extra.{}", fn_name)
    }
}

fn handle_openport(inp: &Obj) -> Value {
    let sl_id = or_s(&[inp.get("panel_security_list_id"),
                       inp.get("security_list_id")], "");
    let port_v = or_v(&[inp.get("panel_port"), inp.get("port")]);
    let port = match port_v {
        Some(v) => num(Some(v)).map(|f| f as i64).unwrap_or(DEFAULT_PANEL_PORT),
        None => DEFAULT_PANEL_PORT,
    };
    if sl_id.is_empty() || sl_id.contains("xxxxxxxx") {
        let text = "⚠️ 面板安全组未配置（panel_security_list_id 含 xxxxxxxx \
            占位或为空）。\n查法：在 OCI 控制台打开面板实例所在子网的\
            安全列表，复制其 OCID 填入配置后再试。".to_string();
        return ret("handle_openport", text, vec![back_row()], vec![],
                   vec![("configured", json!(false)), ("panel_port", json!(port))]);
    }
    let text = format!(
        "⚠️ 确认开放面板端口 {}？\n安全列表：…{}\n将添加 OCI 安全列表入站规则：0.0.0.0/0 → TCP {}，并放行本机 UFW {}/tcp。\n开放后公网可直连面板登录页，请确认面板已设强密码。",
        port, tail_chars(&sl_id, 4), port, port);
    ret("handle_openport", text, confirm_kb("openport", ""),
        vec![json!({"call": "confirm", "kind": "openport", "port": port})],
        vec![("configured", json!(true)), ("panel_port", json!(port))])
}

fn status_of(inp: &Obj, svc: &str) -> String {
    match inp.get("statuses") {
        Some(Value::Object(o)) => {
            match o.get(svc) {
                Some(Value::Object(v)) => or_s(
                    &[v.get("state"), v.get("status")], "unknown"),
                other => or_s(&[other], "unknown"),
            }
        }
        Some(Value::Array(_)) => {
            for item in lst(inp.get("statuses")) {
                let item = d(Some(item));
                if or_s(&[get(item, "service"), get(item, "name")], "") == svc {
                    return or_s(&[get(item, "state"), get(item, "status")],
                                "unknown");
                }
            }
            "unknown".into()
        }
        _ => "unknown".into(),
    }
}

fn handle_clients(inp: &Obj) -> Value {
    let mut lines = vec!["🖥️ 客户端服务状态".to_string()];
    let mut states = Vec::new();
    for (svc, label) in SERVICES {
        let state = status_of(inp, svc);
        states.push(json!({"service": svc, "label": label, "state": state}));
        let mark = if state == "active" { "✅" } else { "❌" };
        lines.push(format!("{} {}（{}）：{}", mark, label, svc, state));
    }
    lines.push("点下方按钮可重启对应服务。".into());
    let mut kb: Vec<Value> = SERVICES.iter().enumerate()
        .map(|(i, (_, label))| json!([btn(
            format!("🔁 重启 {}", label), format!("cl:restart:{}", i))]))
        .collect();
    kb.push(back_row());
    let calls: Vec<Value> = SERVICES.iter()
        .map(|(svc, _)| json!({"call": "service_status", "service": svc}))
        .collect();
    ret("handle_clients", lines.join("\n"), kb, calls,
        vec![("states", json!(states))])
}

fn client_callback(inp: &Obj) -> Value {
    let data = or_s(&[inp.get("data")], "");
    let parts: Vec<&str> = data.split(':').collect();
    if parts.len() != 3 || parts[1] != "restart" {
        return ret("client_callback", "参数错误，请重新打开菜单。".into(),
                   vec![back_row()], vec![], vec![("handled", json!(false))]);
    }
    let idx = parse_idx(parts[2]);
    let len = SERVICES.len() as i64;
    let norm = match idx {
        Some(i) if i >= -len && i < len => if i < 0 { len + i } else { i },
        _ => return ret("client_callback", "服务不存在或列表已过期。".into(),
                        vec![back_row()], vec![],
                        vec![("handled", json!(false))]),
    };
    let (svc, label) = SERVICES[norm as usize];
    let text = format!("⚠️ 确认重启{}（{}）？重启期间服务短暂不可用。", label, svc);
    ret("client_callback", text, confirm_kb("restartsvc", &norm.to_string()),
        vec![json!({"call": "confirm", "kind": "restartsvc",
                    "service": svc, "index": norm})],
        vec![("handled", json!(true)), ("service", json!(svc)),
             ("label", json!(label)), ("index", json!(norm))])
}

fn handle_restart(_inp: &Obj) -> Value {
    ret("handle_restart",
        "⚠️ 确认重启机器人（rbot-clone-bot）？\n将通过 systemd 重启服务，约 10 秒后恢复，期间机器人不响应消息。".into(),
        confirm_kb("restartbot", ""),
        vec![json!({"call": "confirm", "kind": "restartbot"})], vec![])
}

fn handle_upgrade(_inp: &Obj) -> Value {
    ret("handle_upgrade",
        "⚠️ 确认升级？\n将拉取最新代码、安装依赖，并重启面板与机器人，约 1 分钟后恢复。升级期间请勿重复操作。".into(),
        confirm_kb("upgrade", ""),
        vec![json!({"call": "confirm", "kind": "upgrade"})], vec![])
}

fn handle_oracleping(inp: &Obj) -> Value {
    let url = or_s(&[inp.get("url"), inp.get("regionping_url")], REGIONPING_URL);
    let text = "🌍 Oracle 区域延迟（OraclePing）\n覆盖 43 个区域，以 HTTPS 请求预热后采样往返延迟，不是 ICMP ping，结果供选区参考。\n点下方按钮打开 regionping 页面查看。".to_string();
    let kb = vec![json!([url_btn("🌍 打开 regionping", &url)]), back_row()];
    ret("handle_oracleping", text, kb, vec![],
        vec![("url", json!(url)), ("regions", json!(43))])
}

fn handle_cfip(_inp: &Obj) -> Value {
    let text = "⚡ Cloudflare 优选 IP\nCloudflare 为 Anycast，同一 IP 在不同网络延迟差异大，可用 CloudflareSpeedTest 以 TCP/HTTPS 测速筛选。\n流程：① 下载 CloudflareSpeedTest；② 运行测速（TCPing/HTTPS）；③ 按延迟与下载速度挑 IP；④ 手动把域名解析改到优选 IP。\n安全提示：本机器人不自动改 DNS，改解析前先确认 IP 可用。".to_string();
    let kb = vec![
        json!([url_btn("CloudflareSpeedTest（GitHub）", CFST_GITHUB_URL)]),
        json!([url_btn("speed.cloudflare.com", CF_SPEED_URL)]),
        back_row()];
    ret("handle_cfip", text, kb, vec![], vec![])
}

fn oracle_dispatch_table(_inp: &Obj) -> Value {
    let mut table = Map::new();
    for k in DISPATCH_KEYS { table.insert(k.into(), json!(handler_name(k))); }
    let count = table.len();
    ret("oracle_dispatch_table", format!("Oracle 动作分发表：{} 项", count),
        vec![], vec![],
        vec![("table", Value::Object(table)),
             ("keys", json!(DISPATCH_KEYS.to_vec())), ("count", json!(count))])
}

fn dispatch_oracle_action(inp: &Obj) -> Value {
    let item = or_s(&[inp.get("item"), inp.get("action"), inp.get("key")], "");
    let handler: Option<String> = match inp.get("table") {
        Some(Value::Object(t)) => {
            let v = t.get(&item);
            if truthy(v) { Some(s(v)) } else { None }
        }
        _ => {
            if DISPATCH_KEYS.contains(&item.as_str()) {
                Some(handler_name(&item))
            } else { None }
        }
    };
    match handler {
        None => ret("dispatch_oracle_action", String::new(), vec![], vec![],
                    vec![("handled", json!(false)), ("item", json!(item)),
                         ("handler", Value::Null)]),
        Some(h) => ret("dispatch_oracle_action", String::new(), vec![],
            vec![json!({"call": "dispatch", "item": item, "handler": h,
                        "await": true})],
            vec![("handled", json!(true)), ("item", json!(item)),
                 ("handler", json!(h))]),
    }
}

fn dispatch(op: &str, inp: &Obj) -> Option<Value> {
    Some(match op {
        "handle_openport" => handle_openport(inp),
        "handle_clients" => handle_clients(inp),
        "client_callback" => client_callback(inp),
        "handle_restart" => handle_restart(inp),
        "handle_upgrade" => handle_upgrade(inp),
        "handle_oracleping" => handle_oracleping(inp),
        "handle_cfip" => handle_cfip(inp),
        "oracle_dispatch_table" => oracle_dispatch_table(inp),
        "dispatch_oracle_action" => dispatch_oracle_action(inp),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = io::stdin().take(1_048_577).read_to_string(&mut raw);
    if raw.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false, "error": {"code": "bad_input",
            "message": "input too large"}}));
        std::process::exit(1);
    }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let req = match parsed {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_json",
                "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        println!("{}", json!({"ok": false, "error": {"code": "bad_schema_version",
            "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = obj.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let inp = match obj.get("input") {
        Some(Value::Object(o)) => o,
        Some(_) => {
            println!("{}", json!({"ok": false, "error": {"code": "bad_input",
                "message": "input must be object"}}));
            std::process::exit(1);
        }
        None => &empty,
    };
    match dispatch(op, inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => {
            println!("{}", json!({"ok": false, "error": {"code": "unknown_op",
                "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Obj { v.as_object().unwrap().clone() }
    #[test]
    fn openport_unconfigured() {
        let r = handle_openport(&inp(json!(
            {"panel_security_list_id": "ocid1.securitylist.oc1..xxxxxxxx"})));
        assert_eq!(r["configured"], json!(false));
    }
    #[test]
    fn client_negative_index() {
        let r = client_callback(&inp(json!({"data": "cl:restart:-1"})));
        assert_eq!(r["service"], json!("mbot-bot"));
        assert_eq!(r["index"], json!(1));
    }
    #[test]
    fn dispatch_count_and_client_handlers() {
        let r = oracle_dispatch_table(&inp(json!({})));
        assert_eq!(r["count"], json!(59));
        assert_eq!(r["table"]["memballoon"],
                   json!("handlers_client.handle_memballoon"));
    }
    #[test]
    fn dispatch_unknown() {
        let r = dispatch_oracle_action(&inp(json!({"item": "nope"})));
        assert_eq!(r["handled"], json!(false));
    }
}
