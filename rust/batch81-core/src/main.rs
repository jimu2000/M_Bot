// Batch81 pure logic core: web/security_install (VERSION 3.42).
// stdin/stdout JSON only; no network/file/env/time. Synthetic inputs only.
use serde_json::{json, Map, Value};
use std::io::{self, Read};

const SUPPORT: [(&str, i64, &str); 5] = [
    ("vps_security_guard", 0o755, "/usr/local/bin/vps_security_guard"),
    ("vps_security_guard.sh", 0o755, "/usr/local/bin/vps_security_guard.sh"),
    ("traffic_guard.sh", 0o755, "/usr/local/bin/traffic_guard.sh"),
    ("bark_notify.sh", 0o700, "/usr/local/bin/bark_notify.sh"),
    ("security_guard.conf", 0o700, "/usr/local/bin/security_guard.conf"),
];
const BARK_FILES: [(&str, i64, &str); 2] = [
    ("bark_traffic.conf", 0o600, "/root/bark_traffic.conf"),
    ("bark_enc.conf", 0o600, "/root/bark_enc.conf"),
];
const DONE: &str = "/var/log/dd-security.done";
const FAILED: &str = "/var/log/dd-security.failed";
const BASELINES: [&str; 4] = [
    "/var/lib/vps_security_guard/baseline.files",
    "/var/lib/vps_security_guard/baseline.ports",
    "/var/lib/vps_security_guard/baseline.users",
    "/var/lib/vps_security_guard/baseline.cron",
];

fn g<'a>(v: &'a Value, k: &str) -> &'a Value {
    static NULL: Value = Value::Null;
    v.get(k).unwrap_or(&NULL)
}
fn has(v: &Value, k: &str) -> bool { v.get(k).is_some() }
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn s(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::String(x) => x.clone(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f.fract() == 0.0 && f.is_finite() { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        _ => v.to_string(),
    }
}
fn strip(v: &Value) -> String { s(v).trim().to_string() }
fn lst(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn err_text(v: &Value, default: &str) -> String {
    if let Some(x) = v.as_str() { if !x.is_empty() { return x.into(); } }
    if truthy(v) { if !default.is_empty() { return default.into(); } return s(v); }
    default.into()
}
fn error_obj(msg: &str, log: &str, checks: Value) -> Value {
    json!({"ok": false, "error": msg, "log_tail": log,
           "checks": if checks.is_object() { checks } else { json!({}) }})
}
fn scrub_text(mut text: String, secrets: &[Value]) -> String {
    for sec in secrets {
        if truthy(sec) { text = text.replace(&s(sec), "***"); }
    }
    text
}
fn log_tail_text(lines: &Value, secrets: &[Value]) -> String {
    let text = if let Some(a) = lines.as_array() {
        a.iter().map(|x| s(x)).collect::<Vec<_>>().join("\n")
    } else { s(lines) };
    let chars: Vec<char> = text.chars().collect();
    let text = if chars.len() > 8000 {
        format!("…（日志过长，只显示尾部）\n{}",
                chars[chars.len() - 8000..].iter().collect::<String>())
    } else { text };
    scrub_text(text, secrets)
}
fn target_of(inp: &Value) -> (Value, Value, bool, bool) {
    let t = g(inp, "target");
    let host = if has(inp, "host") { g(inp, "host").clone() } else { g(t, "host").clone() };
    let recorded = if has(inp, "recorded") { g(inp, "recorded").clone() }
        else if has(inp, "recorded_port") { g(inp, "recorded_port").clone() }
        else if has(t, "recorded") { g(t, "recorded").clone() }
        else { g(t, "recorded_port").clone() };
    let pw = if has(inp, "password_present") { g(inp, "password_present") }
        else if has(inp, "has_password") { g(inp, "has_password") }
        else if has(t, "password_present") { g(t, "password_present") }
        else { g(t, "has_password") };
    let prot = if has(inp, "protected") { g(inp, "protected") } else { g(t, "protected") };
    (host, recorded, truthy(pw), truthy(prot))
}
fn support_json() -> Vec<Value> {
    SUPPORT.iter().map(|(n, m, r)| json!({"name": n, "mode": m, "remote": r})).collect()
}
fn bark_json() -> Vec<Value> {
    BARK_FILES.iter().map(|(n, m, r)| json!({"name": n, "mode": m, "remote": r})).collect()
}
fn default_ports(recorded: &Value, ports: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = vec![];
    if let Some(a) = ports.as_array() {
        if !a.is_empty() {
            for p in a { if !out.contains(p) { out.push(p.clone()); } }
            return out;
        }
    }
    for p in [recorded.clone(), json!(16789), json!(22)] {
        if truthy(&p) && !out.contains(&p) { out.push(p); }
    }
    out
}

fn op_install_error(inp: &Value) -> Value {
    let log = if has(inp, "log_tail") { g(inp, "log_tail") } else { g(inp, "log") };
    let log = if log.is_array() {
        lst(log).iter().map(|x| s(x)).collect::<Vec<_>>().join("\n")
    } else { s(log) };
    let msg = if has(inp, "message") { s(g(inp, "message")) } else { s(g(inp, "error")) };
    error_obj(&msg, &log, g(inp, "checks").clone())
}
fn op_scrub(inp: &Value) -> Value {
    json!({"ok": true, "text": scrub_text(s(g(inp, "text")), &lst(g(inp, "secrets")))})
}
fn op_log_tail(inp: &Value) -> Value {
    let lines = if has(inp, "lines") { g(inp, "lines") } else { g(inp, "log") };
    json!({"ok": true, "log_tail": log_tail_text(lines, &lst(g(inp, "secrets")))})
}
fn op_resolve(inp: &Value) -> Value {
    let iid = strip(if has(inp, "id") { g(inp, "id") } else { g(inp, "instance_id") });
    if iid.is_empty() { return error_obj("缺少 instance_id（要装防护的实例）。", "", json!({})); }
    let stage = g(inp, "error_stage").as_str().unwrap_or("");
    if truthy(g(inp, "resolve_error")) || stage == "resolve" {
        let v = if truthy(g(inp, "resolve_error")) { g(inp, "resolve_error") } else { g(inp, "error_text") };
        return error_obj(&err_text(v, "解析实例失败"), "", json!({}));
    }
    if truthy(g(inp, "host_error")) || stage == "host" {
        let v = if truthy(g(inp, "host_error")) { g(inp, "host_error") } else { g(inp, "error_text") };
        return error_obj(&format!("查实例公网 IP 失败：{}", err_text(v, "未知错误")), "", json!({}));
    }
    let fixed = truthy(g(inp, "fixed_present"));
    let mut recorded = if has(inp, "recorded") { g(inp, "recorded").clone() }
        else { g(inp, "recorded_port").clone() };
    let mut password = fixed || truthy(g(inp, "stored_present"));
    if truthy(g(inp, "credential_error")) || stage == "credential" {
        recorded = Value::Null; password = fixed;
    }
    let host = g(inp, "host").clone();
    let prot = truthy(&host) && truthy(g(inp, "protected"));
    json!({"ok": true,
        "target": {"id": iid, "host": host, "profile": g(inp, "profile"),
                   "region": g(inp, "region"), "recorded_port": recorded,
                   "password_present": password, "protected": prot},
        "host": host, "recorded_port": recorded, "password_present": password,
        "protected": prot,
        "call": ["resolve_profile", "public_ip", "recorded_port", "stored_password"]})
}
fn op_preview(inp: &Value) -> Value {
    let (host, recorded, pw, prot) = target_of(inp);
    if !truthy(&host) {
        return error_obj("实例暂无公网 IP，无法 SSH 安装安全防护。", "", json!({}));
    }
    let mut warnings: Vec<Value> = vec![];
    if prot { warnings.push(json!("该实例是受保护实例（面板本机 / 哨兵）：装防护不会清盘、不会改 SSH 端口，但会装包并改防火墙 / fail2ban 配置，请确认后再执行。")); }
    if !pw { warnings.push(json!("未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有保存的 root 密码，安装将无法 SSH 登录。")); }
    warnings.push(json!("安装会 apt 装包（fail2ban / UFW / rkhunter 等）并启用 UFW（放行当前 SSH 端口 + 80/443），可能耗时数分钟；SSH 端口保持当前连接端口不变。"));
    let mut files = support_json(); files.extend(bark_json());
    let id = if has(inp, "id") { g(inp, "id").clone() } else { g(g(inp, "target"), "id").clone() };
    json!({"ok": true, "id": id, "host": host, "profile": g(inp, "profile"),
           "region": g(inp, "region"), "protected": prot, "has_password": pw,
           "password_present": pw, "recorded_port": recorded,
           "ports": default_ports(&recorded, g(inp, "ports")),
           "files": files, "warnings": warnings})
}
fn op_guard_pkey(inp: &Value) -> Value {
    let present = truthy(g(inp, "configured")) && truthy(g(inp, "key_present"))
        && !truthy(g(inp, "error"));
    json!({"ok": true, "configured": truthy(g(inp, "configured")),
           "present": present, "key_present": present})
}
fn op_connect(inp: &Value) -> Value {
    let (host, recorded, pw, _) = target_of(inp);
    let guard = truthy(if has(inp, "guard_present") { g(inp, "guard_present") }
                       else { g(inp, "guard_key_present") });
    let mut auths: Vec<&str> = vec![];
    if guard { auths.push("guard"); }
    if pw { auths.push("password"); }
    if auths.is_empty() {
        return error_obj("无可用 SSH 凭据：守护密钥未配置且无 root 密码。", "", json!({}));
    }
    let ports = default_ports(&recorded, g(inp, "ports"));
    let results = g(inp, "attempt_results").clone();
    let mut attempts: Vec<Value> = vec![];
    let mut idx = 0usize;
    let (mut last_auth, mut last_detail) = (String::new(), String::new());
    for port in &ports {
        for auth in &auths {
            let r = if let Some(o) = results.as_object() {
                o.get(&format!("{}:{}", s(port), auth))
                    .or_else(|| o.get(&s(port))).cloned().unwrap_or(json!({}))
            } else if let Some(a) = results.as_array() {
                a.get(idx).cloned().unwrap_or(json!({}))
            } else { json!({}) };
            idx += 1;
            let kind = s(if has(&r, "kind") { g(&r, "kind") } else { g(&r, "result") })
                .to_lowercase();
            let kind = if kind.is_empty() { "ok".to_string() } else { kind };
            attempts.push(json!({"port": port, "auth": auth, "kind": kind,
                                 "timeout": 15, "user": "root",
                                 "look_for_keys": false, "allow_agent": false}));
            match kind.as_str() {
                "ok" | "success" => {
                    let updated = truthy(g(inp, "id")) && recorded != *port
                        && !truthy(g(inp, "update_error"));
                    return json!({"ok": true, "host": host, "port": port, "auth": auth,
                        "client": {"host": host, "port": port, "auth": auth},
                        "attempts": attempts, "updated_port": updated,
                        "call": ["load_known_hosts", "connect"]});
                }
                "unknown" | "changed" => {
                    let label = if kind == "unknown" { "未知" } else { "已变更" };
                    let fp = s(g(&r, "fingerprint"));
                    let kt = s(if has(&r, "key_type") { g(&r, "key_type") } else { g(&r, "type") });
                    let detail = if !kt.is_empty() || !fp.is_empty() {
                        format!("（{} {}）", kt, fp)
                    } else { "（）".into() };
                    let mut e = error_obj(&format!(
                        "主机密钥{}，已拒绝连接：{}:{}{}。请先在面板 Web SSH 里连接该实例、核对指纹并确认入库，再重试安装。",
                        label, s(&host), s(port), detail), "", json!({}));
                    e["attempts"] = json!(attempts); return e;
                }
                "bad" | "badhost" | "bad_host" => {
                    let mut e = error_obj(&format!(
                        "主机密钥与 known_hosts 里存的不符：{}:{}，已拒绝连接。请在面板 Web SSH 里核对指纹后确认替换，再重试安装。",
                        s(&host), s(port)), "", json!({}));
                    e["attempts"] = json!(attempts); return e;
                }
                "auth" => {
                    last_auth = err_text(g(&r, "error"),
                        "SSH 认证失败：守护密钥与 root 密码均被拒绝");
                }
                _ => {
                    last_detail = format!("SSH 连接失败：{}",
                        err_text(g(&r, "error"), &kind));
                    break;
                }
            }
        }
    }
    let mut msg = if !last_detail.is_empty() { last_detail }
        else if !last_auth.is_empty() { last_auth }
        else { "SSH 认证失败".into() };
    if recorded.is_null() {
        msg += "；未记录 SSH 端口（已试公开默认端口与 22），若该机改过自定义端口，请在实例详情设置 SSH 端口后重试";
    }
    let mut e = error_obj(&msg, "", json!({}));
    e["attempts"] = json!(attempts); e
}
fn decode_chunk(c: &Value) -> String {
    if let Some(a) = c.as_array() {
        a.iter().map(|b| match b.as_i64() {
            Some(n) if (0..128).contains(&n) => (n as u8 as char).to_string(),
            _ => "�".into(),
        }).collect()
    } else { s(c) }
}
fn op_exec(inp: &Value) -> Value {
    let command = s(g(inp, "command"));
    let timeout = if has(inp, "timeout") { g(inp, "timeout").clone() } else { json!(120) };
    if truthy(g(inp, "start_error")) || g(inp, "error_stage").as_str() == Some("start") {
        let v = if truthy(g(inp, "start_error")) { g(inp, "start_error") } else { g(inp, "error_text") };
        return error_obj(&format!("远端命令启动失败：{}", err_text(v, "未知错误")), "", json!({}));
    }
    let chunks = lst(g(inp, "chunks"));
    let output = if !chunks.is_empty() {
        chunks.iter().map(decode_chunk).collect::<String>()
    } else if has(inp, "out") && !g(inp, "out").is_null() { s(g(inp, "out")) }
    else { String::new() };
    if truthy(g(inp, "alive")) {
        let first = command.split_whitespace().next().unwrap_or(&command).to_string();
        return error_obj(&format!("远端命令执行超时（{} 秒），已终止等待：{}",
                                  s(&timeout), first), "", json!({}));
    }
    let code = if truthy(g(inp, "exit_error")) { json!(-1) }
        else if has(inp, "exit_code") && !g(inp, "exit_code").is_null() {
            g(inp, "exit_code").clone()
        } else if has(inp, "code") && !g(inp, "code").is_null() { g(inp, "code").clone() }
        else { json!(0) };
    json!({"ok": true, "code": code, "output": output, "out": output,
           "call": [{"exec": command, "timeout": timeout, "read": 65536}]})
}
fn op_local_bytes(inp: &Value) -> Value {
    let name = s(g(inp, "name"));
    if truthy(g(inp, "error"))
        || (g(inp, "content").is_null() && !truthy(g(inp, "content_present"))) {
        return error_obj(&format!("本地配套文件缺失，拒绝安装：scripts/{}（{}）",
            name, err_text(g(inp, "error"), "不存在")), "", json!({}));
    }
    let size = if let Some(c) = g(inp, "content").as_str() { json!(c.len()) }
        else if has(inp, "size") { g(inp, "size").clone() } else { json!(0) };
    json!({"ok": true, "name": name, "path": format!("scripts/{}", name),
           "content_present": true, "size": size})
}
fn op_bark_payloads(inp: &Value) -> Value {
    let bark = g(inp, "bark").clone();
    if truthy(g(inp, "load_error")) {
        return json!({"ok": true, "payloads": [], "key_present": false});
    }
    let key = truthy(if has(inp, "key_present") { g(inp, "key_present") }
        else if has(&bark, "key_present") { g(&bark, "key_present") }
        else { g(&bark, "key") });
    if !key { return json!({"ok": true, "payloads": [], "key_present": false}); }
    let mut server = if has(inp, "server") { g(inp, "server").clone() }
        else { g(&bark, "server").clone() };
    let device = if has(inp, "device") { g(inp, "device").clone() }
        else if has(&bark, "device") { g(&bark, "device").clone() }
        else { g(&bark, "device_key").clone() };
    let url = s(if has(inp, "url") { g(inp, "url") } else { g(&bark, "url") });
    if !url.is_empty() && !truthy(&server) {
        let parts: Vec<&str> = url.split('/').collect();
        server = if url.contains("://") && parts.len() > 2 {
            json!(parts[2])
        } else { json!(url) };
    }
    if !truthy(&server) || !truthy(&device) {
        return json!({"ok": true, "payloads": [], "key_present": true});
    }
    let rendered = g(inp, "rendered").clone();
    let mut payloads = vec![];
    for ((n, m, r), kind) in BARK_FILES.iter().zip(["traffic", "enc"]) {
        let content = if has(&rendered, kind) { g(&rendered, kind) } else { g(&rendered, n) };
        payloads.push(json!({"name": n, "mode": m, "remote": r,
            "content_present": !content.is_null(),
            "size": content.as_str().map(|c| c.len()).unwrap_or(0),
            "encode": true}));
    }
    json!({"ok": true, "payloads": payloads, "key_present": true,
           "server": server, "device_present": true})
}
fn op_upload(inp: &Value) -> Value {
    let temp = {
        let t = s(g(inp, "temp"));
        if t.is_empty() { "/tmp/mbot-security-xxxxxxxx".into() } else { t }
    };
    let mut logs: Vec<String> = lst(g(inp, "log")).iter().map(|x| s(x)).collect();
    let results = lst(g(inp, "exec_results"));
    let secrets = lst(g(inp, "secrets"));
    let mut uploaded: Vec<Value> = vec![];
    for (i, p) in lst(g(inp, "payloads")).iter().enumerate() {
        let name = s(g(p, "name"));
        let r = results.get(i).cloned().unwrap_or(json!({}));
        let local = s(if has(p, "hash") { g(p, "hash") }
            else if has(p, "local_hash") { g(p, "local_hash") } else { g(p, "sha256") });
        let remote = {
            let rh = s(g(&r, "remote_hash"));
            if !rh.is_empty() { rh }
            else { s(g(&r, "out")).split_whitespace().next().unwrap_or("").into() }
        };
        let code = g(&r, "code").clone();
        if truthy(&code) || (!local.is_empty() && remote != local) {
            let l16: String = local.chars().take(16).collect();
            let r16: String = remote.chars().take(16).collect();
            let rshow = if remote.is_empty() { "取不到".into() } else { r16 };
            let logv = Value::Array(logs.iter().map(|x| json!(x)).collect());
            let mut e = error_obj(&format!(
                "文件哈希校验失败，拒绝执行：{}（本地 sha256={}…，远端 sha256={}…）",
                name, l16, rshow), &log_tail_text(&logv, &secrets), json!({}));
            e["logs"] = logv; return e;
        }
        uploaded.push(json!(name));
        logs.push(format!("已上传并校验：{}（sha256 一致）", name));
    }
    let logv = Value::Array(logs.iter().map(|x| json!(x)).collect());
    json!({"ok": true, "uploaded": uploaded, "logs": logs,
           "log_tail": log_tail_text(&logv, &secrets),
           "call": uploaded.iter().map(|n| json!({"sftp_put": format!("{}/{}", temp, s(n))}))
               .collect::<Vec<_>>()})
}
fn probe_command() -> String {
    let mut parts: Vec<String> = vec![];
    for (n, _, r) in SUPPORT {
        parts.push(format!("if [ -f {} ]; then echo '{}=1'; else echo '{}=0'; fi", r, n, n));
    }
    parts.push(format!("if [ -f {} ]; then echo 'done=1'; else echo 'done=0'; fi", DONE));
    parts.push(format!("if [ -f {} ]; then echo 'failed=1'; else echo 'failed=0'; fi", FAILED));
    parts.push("if crontab -l 2>/dev/null | grep -q vps_security_guard; then echo 'cron=1'; else echo 'cron=0'; fi".into());
    for b in BASELINES {
        parts.push(format!("if [ -f {} ]; then echo 'baseline:{}=1'; else echo 'baseline:{}=0'; fi", b, b, b));
    }
    parts.join("; ")
}
fn parse_probe(text: &str) -> Value {
    let mut entries = Map::new();
    for line in text.lines() {
        let line = line.trim();
        if let Some((k, v)) = line.split_once('=') {
            entries.insert(k.trim().into(), json!(v.trim() == "1"));
        }
    }
    let getb = |k: &str| entries.get(k).and_then(|v| v.as_bool()).unwrap_or(false);
    let mut guard = Map::new();
    for (n, _, r) in SUPPORT {
        guard.insert(n.into(), json!(getb(n) || getb(r)));
    }
    let mut baselines = Map::new();
    for b in BASELINES {
        baselines.insert(b.into(), json!(getb(&format!("baseline:{}", b)) || getb(b)));
    }
    let (done, failed, cron) = (getb("done"), getb("failed"), getb("cron"));
    let installed = done && cron && !guard.is_empty()
        && guard.values().all(|v| v.as_bool().unwrap_or(false));
    json!({"ok": true, "entries": entries, "guard": guard, "baselines": baselines,
           "done": done, "failed": failed, "cron": cron, "installed": installed})
}
fn op_parse_probe(inp: &Value) -> Value {
    let text = if has(inp, "text") { s(g(inp, "text")) } else { s(g(inp, "out")) };
    parse_probe(&text)
}
fn op_probe_client(inp: &Value) -> Value {
    let code = if has(inp, "code") { g(inp, "code").clone() } else { json!(0) };
    let out = if has(inp, "out") { s(g(inp, "out")) } else { s(g(inp, "text")) };
    if truthy(&code) {
        let t = out.trim();
        let tail: String = t.chars().skip(t.chars().count().saturating_sub(500)).collect();
        return error_obj(&format!("状态探测命令失败（退出码 {}）：{}", s(&code), tail),
                         "", json!({}));
    }
    let mut r = parse_probe(&out);
    r["call"] = json!([{"exec": "probe", "timeout": 60}]);
    r
}
fn op_probe_status(inp: &Value) -> Value {
    let (host, recorded, pw, prot) = target_of(inp);
    if !truthy(&host) { return error_obj("实例暂无公网 IP，无法探测。", "", json!({})); }
    if !pw {
        return error_obj("未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该实例没有保存的 root 密码，无法 SSH 探测。", "", json!({}));
    }
    let checks = if g(inp, "checks").is_object() { g(inp, "checks").clone() }
        else { parse_probe(&s(g(inp, "out"))) };
    let port = if has(inp, "port") { g(inp, "port").clone() } else { recorded };
    json!({"ok": true, "installed": truthy(g(&checks, "installed")),
           "host": host, "port": port, "protected": prot, "checks": checks,
           "call": ["connect", "probe", "close"]})
}
fn op_install(inp: &Value) -> Value {
    if truthy(g(inp, "running")) {
        return error_obj("该实例正在安装安全防护，请等当前安装完成后再试。", "", json!({}));
    }
    let result = if g(inp, "result").is_object() { g(inp, "result").clone() }
        else { json!({"started": true}) };
    let mut out = Map::new();
    out.insert("ok".into(), json!(true));
    out.insert("call".into(), json!(["lock", "install_locked", "discard"]));
    if let Some(o) = result.as_object() {
        for (k, v) in o { out.insert(k.clone(), v.clone()); }
    }
    if !out.contains_key("ok") { out.insert("ok".into(), json!(true)); }
    Value::Object(out)
}
fn checks_problems(checks: &Value) -> Vec<String> {
    let mut problems = vec![];
    if !truthy(g(checks, "done")) {
        problems.push("完成标记 /var/log/dd-security.done 缺失".into());
    }
    if truthy(g(checks, "failed")) {
        problems.push("存在失败标记 /var/log/dd-security.failed".into());
    }
    if !truthy(g(checks, "cron")) {
        problems.push("crontab 里没有 vps_security_guard".into());
    }
    if let Some(guard) = g(checks, "guard").as_object() {
        let missing: Vec<String> = guard.iter()
            .filter(|(_, v)| !truthy(v)).map(|(k, _)| k.clone()).collect();
        if !missing.is_empty() {
            problems.push(format!("guard 文件缺失：{}", missing.join("、")));
        }
    }
    if let Some(bl) = g(checks, "baselines").as_object() {
        let missing: Vec<String> = bl.iter()
            .filter(|(_, v)| !truthy(v)).map(|(k, _)| k.clone()).collect();
        if !missing.is_empty() {
            problems.push(format!("持久化基线未重建：{}", missing.join("、")));
        }
    }
    problems
}
fn op_install_locked(inp: &Value) -> Value {
    let (host, recorded, _pw, prot) = target_of(inp);
    let secrets = lst(g(inp, "secrets"));
    let mut logs: Vec<String> = vec![];
    let fail = |msg: String, logs: &Vec<String>, checks: Value| -> Value {
        let logv = Value::Array(logs.iter().map(|x| json!(x)).collect());
        let mut e = error_obj(&msg, &log_tail_text(&logv, &secrets), checks);
        e["logs"] = logv;
        e["call"] = json!(["cleanup_temp", "close"]);
        e
    };
    if !truthy(&host) {
        return fail("实例暂无公网 IP，无法 SSH 安装安全防护。".into(), &logs, json!({}));
    }
    if g(inp, "error_stage").as_str() == Some("upload") || truthy(g(inp, "upload_error")) {
        logs.push(format!("目标实例 {}，准备安装安全防护{}",
            s(&host), if prot { "（受保护实例）" } else { "" }));
        let v = if truthy(g(inp, "upload_error")) { g(inp, "upload_error") }
            else { g(inp, "error_text") };
        return fail(err_text(v, "文件哈希校验失败，拒绝执行"), &logs, json!({}));
    }
    let bark = lst(g(inp, "bark_payloads"));
    logs.push(format!("目标实例 {}，准备安装安全防护{}",
        s(&host), if prot { "（受保护实例）" } else { "" }));
    if bark.is_empty() {
        logs.push("⚠️ 面板未配置 Bark：guard 照常安装，但报警推送发不出，请在 Bark 通知页配置后重装。".into());
    }
    let port = if has(inp, "port") && truthy(g(inp, "port")) {
        g(inp, "port").clone()
    } else if truthy(&recorded) { recorded.clone() } else { json!(16789) };
    let temp = {
        let t = s(g(inp, "temp"));
        if t.is_empty() { "/tmp/mbot-security-xxxxxxxx".into() } else { t }
    };
    logs.push(format!("SSH 已连接 {}:{}（端口保持不变）", s(&host), s(&port)));
    let results = lst(g(inp, "exec_results"));
    let script = {
        let sc = s(g(inp, "script"));
        if sc.is_empty() { "dd_security.sh".into() } else { sc }
    };
    let tail500 = |out: &str| -> String {
        let t = out.trim();
        t.chars().skip(t.chars().count().saturating_sub(500)).collect()
    };
    for (i, step) in ["mkdir", "bash_n", "install_files", "dd", "rm_baseline", "guard"]
        .iter().enumerate() {
        let r = results.get(i).cloned().unwrap_or(json!({}));
        let code = g(&r, "code").clone();
        let out = s(g(&r, "out"));
        match *step {
            "mkdir" => if truthy(&code) {
                return fail(format!("远端临时目录创建失败：{}", tail500(&out)), &logs, json!({}));
            },
            "bash_n" => {
                if truthy(&code) {
                    return fail(format!("远端 bash -n 语法检查失败，拒绝执行：{}（{}）",
                        script, tail500(&out)), &logs, json!({}));
                }
                logs.push("bash -n 语法检查通过".into());
            }
            "install_files" => {
                if truthy(&code) {
                    return fail(format!("配套文件安装失败（退出码 {}）：{}",
                        s(&code), tail500(&out)), &logs, json!({}));
                }
                let mut msg = "配套文件已安装到 /usr/local/bin/".to_string();
                if !bark.is_empty() { msg += "，Bark 配置已写入 /root（600）"; }
                logs.push(msg);
                logs.push(format!("开始执行 dd_security.sh {}（apt 装包可能数分钟，请等待）…", s(&port)));
            }
            "dd" => {
                if truthy(g(&r, "timeout"))
                    || (g(inp, "error_stage").as_str() == Some("exec") && truthy(&code)) {
                    return fail(format!("{}。脚本可能仍在远端运行，日志见远端 /var/log/dd-security.log；稍后用状态探测确认是否装完，不要重复点击安装。",
                        err_text(g(&r, "error"), "执行超时")), &logs, json!({}));
                }
                if !out.trim_end().is_empty() { logs.push(out.trim_end().into()); }
                if truthy(&code) {
                    return fail(format!("dd_security.sh 执行失败（退出码 {}），详见日志尾部与远端 /var/log/dd-security.log。", s(&code)), &logs, json!({}));
                }
                logs.push("dd_security.sh 执行完成，刷新持久化基线…".into());
            }
            "rm_baseline" => if truthy(&code) {
                return fail(format!("旧持久化基线删除失败：{}", tail500(&out)), &logs, json!({}));
            },
            _ => if !out.trim().is_empty() { logs.push(out.trim_end().into()); },
        }
    }
    let checks = if g(inp, "checks").is_object() { g(inp, "checks").clone() }
        else { parse_probe(&s(g(inp, "probe_out"))) };
    let problems = checks_problems(&checks);
    if !problems.is_empty() {
        return fail(format!("安全防护安装未完成：{}。详见日志尾部与远端 /var/log/dd-security.log。",
            problems.join("；")), &logs, checks);
    }
    logs.push("核查通过：done 标记、cron、guard 文件、持久化基线齐全。".into());
    let logv = Value::Array(logs.iter().map(|x| json!(x)).collect());
    json!({"ok": true, "host": host, "port": port, "protected": prot,
           "logs": logs, "log_tail": log_tail_text(&logv, &secrets),
           "checks": checks, "temp": temp,
           "call": ["connect", "mkdir", "upload", "bash_n", "install_files",
                    "dd_security", "refresh_baseline", "probe",
                    "cleanup_temp", "close"]})
}
fn op_constants() -> Value {
    json!({"ok": true, "support": support_json(), "bark_files": bark_json(),
           "script": "dd_security.sh", "done": DONE, "failed": FAILED,
           "baselines": BASELINES,
           "persist": ["/var/lib/vps_security_guard/persist.state",
                       "/var/lib/vps_security_guard/persist.iptables"],
           "timeouts": {"connect": 15, "exec": 120, "install": 1800,
                        "guard": 300, "probe": 60},
           "log_limit": 8000})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "install_error" => op_install_error(inp),
        "scrub_secrets" => op_scrub(inp),
        "install_log_tail" => op_log_tail(inp),
        "resolve_install_target" => op_resolve(inp),
        "install_preview" => op_preview(inp),
        "guard_pkey" => op_guard_pkey(inp),
        "connect_install_ssh" => op_connect(inp),
        "exec_install_command" => op_exec(inp),
        "local_support_bytes" => op_local_bytes(inp),
        "bark_payloads" => op_bark_payloads(inp),
        "upload_install_files" => op_upload(inp),
        "probe_command" => json!({"ok": true, "command": probe_command()}),
        "parse_probe_output" => op_parse_probe(inp),
        "probe_install_client" => op_probe_client(inp),
        "probe_install_status" => op_probe_status(inp),
        "install_security" => op_install(inp),
        "install_security_locked" => op_install_locked(inp),
        "security_install_constants" => op_constants(),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = io::stdin().read_to_string(&mut buf);
    if buf.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&buf);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json",
            "message": "invalid json"}})),
        Ok(v) => {
            if g(&v, "schema_version").as_i64() != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version",
                    "message": "schema_version must be 1"}}))
            } else {
                let op = g(&v, "op").as_str().unwrap_or("");
                let inp = g(&v, "input");
                if !inp.is_object() && !inp.is_null() {
                    (1, json!({"ok": false, "error": {"code": "bad_input",
                        "message": "input must be object"}}))
                } else {
                    let inp = if inp.is_null() { json!({}) } else { inp.clone() };
                    match dispatch(op, &inp) {
                        Some(result) => (0, json!({"ok": true, "result": result})),
                        None => (1, json!({"ok": false, "error":
                            {"code": "unknown_op", "message": "unknown op"}})),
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
    fn scrub_works() {
        assert_eq!(scrub_text("a SECRET b".into(), &[json!("SECRET")]), "a *** b");
    }
    #[test]
    fn probe_parse() {
        let r = parse_probe("done=1\ncron=1\nvps_security_guard=1\n");
        assert_eq!(r["done"], json!(true));
        assert_eq!(r["installed"], json!(false));
    }
    #[test]
    fn preview_no_host() {
        assert_eq!(op_preview(&json!({}))["ok"], json!(false));
    }
    #[test]
    fn constants_shape() {
        assert_eq!(op_constants()["support"].as_array().unwrap().len(), 5);
    }
}
