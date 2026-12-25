use serde_json::{json, Map, Value};
use std::io::{self, Read};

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
fn g<'a>(v: &'a Value, k: &str) -> &'a Value {
    static NULL: Value = Value::Null;
    v.get(k).unwrap_or(&NULL)
}
fn gs(v: &Value, k: &str) -> Option<String> {
    g(v, k).as_str().map(|s| s.to_string())
}
fn strip(v: &Value) -> Value {
    match v.as_str() {
        Some(s) => json!(s.trim()),
        None => v.clone(),
    }
}
fn route(status: i64, body: Value, call: Option<Value>, clear: Option<Value>) -> Value {
    let mut m = Map::new();
    m.insert("status".into(), json!(status));
    m.insert("body".into(), body);
    if let Some(c) = call { m.insert("call".into(), c); }
    if let Some(c) = clear { m.insert("clear".into(), c); }
    Value::Object(m)
}
fn err(status: i64, msg: &str, call: Option<Value>, extra: Option<Map<String, Value>>) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(false));
    body.insert("error".into(), json!(msg));
    if let Some(e) = extra { for (k, v) in e { body.insert(k, v); } }
    route(status, Value::Object(body), call, None)
}
fn oci_err(inp: &Value, call: Value) -> Option<Value> {
    let stage = gs(inp, "error_stage");
    let text = gs(inp, "error_text").filter(|s| !s.is_empty());
    match stage.as_deref() {
        Some("value") => Some(err(400, text.as_deref().unwrap_or("参数错误"), Some(call), None)),
        Some("oci") => Some(err(502, &match text { Some(t) => format!("OCI 错误：{}", t), None => "OCI 错误".into() }, Some(call), None)),
        Some("runtime") => Some(err(502, text.as_deref().unwrap_or("运行错误"), Some(call), None)),
        Some("toggle") => Some(err(502, text.as_deref().unwrap_or("SSH 执行失败"), Some(call), None)),
        _ => None,
    }
}
fn unwrap(data: &Value) -> Value {
    if let Value::Object(o) = data {
        if o.contains_key("data") {
            let d = &o["data"];
            return if truthy(d) { d.clone() } else { json!({}) };
        }
    }
    if truthy(data) { data.clone() } else { json!({}) }
}
fn body_of(inp: &Value) -> Value {
    let b = g(inp, "body");
    if b.is_object() { b.clone() } else { json!({}) }
}

fn change_ip_route(inp: &Value) -> Value {
    let body = body_of(inp);
    let iid = g(inp, "id").clone();
    if !truthy(g(&body, "confirm")) {
        return err(400, "换 IP 需要确认：请求体须含 confirm=true", Some(json!([])), None);
    }
    let prefix_v = strip(g(&body, "prefix"));
    let prefix = prefix_v.as_str().filter(|s| !s.is_empty()).map(|s| s.to_string());
    if prefix.is_some() && truthy(g(inp, "prefix_error")) {
        let pe = g(inp, "prefix_error");
        let msg = pe.as_str().map(|s| s.to_string())
            .unwrap_or_else(|| format!("目标 IP 前缀无效：{}", prefix.clone().unwrap()));
        return err(400, &msg, Some(json!(["prefix_matches:0.0.0.0"])), None);
    }
    let mut call: Vec<Value> = vec![];
    if prefix.is_some() { call.push(json!("prefix_matches:0.0.0.0")); }
    if truthy(g(inp, "running")) {
        return err(409, "这台实例正在更换公网 IP，请等任务结束或先停止该任务。", Some(Value::Array(call)), None);
    }
    let task_id = if truthy(g(inp, "task_id")) { g(inp, "task_id").clone() } else { json!("task-1") };
    let id_s = iid.as_str().unwrap_or("None").to_string();
    // Python f-string of None id would be "None"; fixtures always have id here.
    call.push(json!("create_task:change-ip"));
    call.push(json!(format!("detail:实例 {} 换公网 IP", id_s)));
    call.push(json!(format!("label:换 IP · {}", id_s)));
    call.push(json!("watcher:running_stop"));
    call.push(json!("resolve"));
    call.push(json!("safe_public_ip"));
    let old = g(inp, "old_ip").clone();
    let lifetime = ["old_lifetime", "lifetime"].iter()
        .map(|k| g(inp, k)).find(|v| truthy(v)).cloned()
        .unwrap_or(json!("EPHEMERAL"));
    let mut logs: Vec<Value> = vec![];
    if truthy(&old) {
        logs.push(json!(format!("换 IP 前旧公网 IP：{}（OCID：{}，{}），删前已记录",
            old.as_str().unwrap_or(""), id_s, lifetime.as_str().unwrap_or(""))));
    }
    call.push(json!("record_old_ip"));
    call.push(json!("stop_watcher"));
    if let Some(p) = &prefix { call.push(json!(format!("prefix:{}", p))); }
    let max_attempts = if body.get("max_attempts").is_some() { g(&body, "max_attempts").clone() }
        else if body.get("max").is_some() { g(&body, "max").clone() } else { json!(10) };
    if max_attempts != json!(10) {
        call.push(json!(format!("max_attempts:{}", fmt_val(&max_attempts))));
    }
    call.push(json!("change_ip"));
    let stage = gs(inp, "error_stage");
    if matches!(stage.as_deref(), Some("value") | Some("oci") | Some("runtime")) {
        let text = gs(inp, "error_text").filter(|s| !s.is_empty());
        let msg = text.unwrap_or_else(|| "换 IP 失败".into());
        if gs(inp, "record_status").as_deref() != Some("cancelled") {
            logs.push(json!(format!("换 IP 失败：{}", msg)));
        }
        let status = if stage.as_deref() == Some("runtime") { 502 } else { 400 };
        let mut extra = Map::new();
        extra.insert("id".into(), iid.clone());
        extra.insert("task_id".into(), task_id.clone());
        extra.insert("task".into(), task_id);
        extra.insert("logs".into(), Value::Array(logs));
        extra.insert("old_ip".into(), old);
        extra.insert("status_text".into(), json!("failed"));
        return err(status, &msg, Some(Value::Array(call)), Some(extra));
    }
    let result = g(inp, "result").clone();
    let (new, attempts, matched, released, note, stopped, cancelled);
    if result.is_object() {
        new = ["new", "new_ip", "ip"].iter().map(|k| g(&result, k))
            .find(|v| truthy(v)).cloned().unwrap_or(Value::Null);
        let a = g(&result, "attempts");
        attempts = if a.is_null() && result.get("attempts").is_none() { json!(1) }
            else if a.is_null() { json!(1) } else { a.clone() };
        let m = g(&result, "matched");
        matched = if result.get("matched").is_none() || m.is_null() { json!(true) } else { m.clone() };
        released = truthy(g(&result, "released"));
        note = gs(&result, "note").unwrap_or_default();
        stopped = truthy(g(&result, "stopped"));
        cancelled = truthy(g(&result, "cancelled"));
    } else if let Some(s) = result.as_str() {
        new = json!(s); attempts = json!(1); matched = json!(true);
        released = false; note = String::new(); stopped = false; cancelled = false;
    } else {
        new = Value::Null; attempts = json!(1); matched = json!(true);
        released = false; note = String::new(); stopped = false; cancelled = false;
    }
    let dns = if g(inp, "dns_sync").is_object() { g(inp, "dns_sync").clone() }
        else { json!({"updated": [], "failed": []}) };
    if stopped || cancelled {
        let current = if truthy(&new) { new.clone() } else { old.clone() };
        logs.push(json!(format!("换 IP 已在轮次之间停止；保留当前 IP {}，不回滚旧 IP，也不删除当前绑定 IP。",
            current.as_str().unwrap_or("None"))));
        call.push(json!("sync_dns:cancelled"));
        let task_result = json!({"id": iid, "old_ip": old, "dns_sync": dns,
            "new_ip": new, "current_ip": current, "attempts": attempts,
            "matched": false, "released": released, "stopped": stopped,
            "cancelled": cancelled});
        return route(200, json!({"ok": true, "id": iid, "task_id": task_id,
            "task": task_id, "stopped": stopped, "cancelled": cancelled,
            "old_ip": old, "new_ip": new, "current_ip": current,
            "attempts": attempts, "matched": false, "dns_sync": dns,
            "released": released, "logs": logs, "result": task_result}),
            Some(Value::Array(call)), Some(json!(["list"])));
    }
    call.push(json!("sync_dns"));
    let mut log = format!("换 IP 完成：{} -> {}（{} 次尝试，命中目标网段：{}；旧 IP 已释放：{}",
        old.as_str().unwrap_or("None"), new.as_str().unwrap_or("None"),
        fmt_val(&attempts), fmt_bool(&matched), if released { "True" } else { "False" });
    if !note.is_empty() { log += &format!("；{}", note); }
    logs.push(json!(log));
    if truthy(&matched) && prefix.is_some() { call.push(json!("notify_prefix")); }
    let task_result = json!({"id": iid, "old_ip": old, "new_ip": new,
        "attempts": attempts, "matched": matched, "prefix": prefix,
        "released": released, "dns_sync": dns, "stopped": false, "cancelled": false});
    route(200, json!({"ok": true, "id": iid, "task_id": task_id, "task": task_id,
        "old_ip": old, "new_ip": new, "attempts": attempts, "matched": matched,
        "prefix": prefix, "released": released, "dns_sync": dns,
        "stopped": false, "cancelled": false, "logs": logs, "result": task_result}),
        Some(Value::Array(call)), Some(json!(["list"])))
}
fn fmt_val(v: &Value) -> String {
    match v { Value::String(s) => s.clone(), Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        _ => v.to_string() }
}
fn fmt_bool(v: &Value) -> String { fmt_val(v) }

fn ip_ranges_route(inp: &Value) -> Value {
    let region = ["region", "cli_region", "config_region"].iter()
        .map(|k| g(inp, k)).find(|v| truthy(v)).cloned().unwrap_or(Value::Null);
    let call = json!(["resolve", "cache:oci_ip_ranges.json"]);
    if gs(inp, "error_stage").as_deref() == Some("value")
        || (truthy(g(inp, "error_text")) && truthy(g(inp, "error_stage"))) {
        let msg = gs(inp, "error_text").filter(|s| !s.is_empty()).unwrap_or("参数错误".into());
        return err(400, &msg, Some(call), None);
    }
    let result = if g(inp, "result").is_object() { g(inp, "result").clone() } else { json!({}) };
    let seg = if result.get("segments").is_some() { g(&result, "segments").clone() }
        else { g(inp, "segments").clone() };
    let segments = if truthy(&seg) { seg } else { json!([]) };
    let pick = |k: &str| if result.get(k).is_some() { g(&result, k).clone() } else { g(inp, k).clone() };
    route(200, json!({"ok": true, "region": region, "segments": segments,
        "source": pick("source"), "updated": pick("updated"), "status": pick("status")}),
        Some(call), None)
}

fn root_password_value(inp: &Value) -> Value {
    if truthy(g(inp, "stored_error")) { return json!({"present": false, "source": null}); }
    if truthy(g(inp, "stored_present")) { return json!({"present": true, "source": "stored"}); }
    if truthy(g(inp, "fixed_present")) { return json!({"present": true, "source": "fixed"}); }
    json!({"present": false, "source": null})
}

fn decode(v: &Value) -> String {
    match v {
        Value::Array(a) => {
            let bytes: Vec<u8> = a.iter().filter_map(|x| x.as_u64().map(|n| n as u8)).collect();
            if bytes.len() != a.len() { return String::new(); }
            String::from_utf8_lossy(&bytes).into_owned()
        }
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        _ => v.to_string(),
    }
}

fn ssh_exec(inp: &Value) -> Value {
    let iid = g(inp, "id").clone();
    let mut pinned = g(inp, "pinned").clone();
    if truthy(&iid) && pinned.is_null() && !truthy(g(inp, "recorded_error")) {
        pinned = g(inp, "recorded").clone();
    }
    if truthy(g(inp, "recorded_error")) && g(inp, "pinned").is_null() {
        pinned = Value::Null;
    }
    let ports: Vec<Value> = match g(inp, "ports") {
        Value::Array(a) if !a.is_empty() => a.clone(),
        _ => vec![json!(16789)],
    };
    let mut auths: Vec<&str> = vec![];
    let key_exists = g(inp, "key_exists");
    if truthy(g(inp, "key_present")) && (key_exists.is_null() || truthy(key_exists)) {
        auths.push("key");
    }
    if truthy(g(inp, "password_present")) { auths.push("password"); }
    let timeout = if truthy(g(inp, "timeout")) { g(inp, "timeout").clone() } else { json!(30) };
    let base = |ok: bool, kind: &str, code: Value, out: String, err_s: String,
                error: Value, attempts: Vec<Value>| -> Value {
        json!({"pinned": pinned, "host": g(inp, "host"), "command": g(inp, "command"),
            "timeout": timeout, "known_hosts": g(inp, "known_hosts"),
            "ok": ok, "kind": kind, "code": code, "out": out, "err": err_s,
            "error": error, "attempts": attempts})
    };
    if auths.is_empty() {
        return base(false, "toggle", Value::Null, String::new(), String::new(),
            json!("SSH 认证失败：未提供密码或密钥"), vec![]);
    }
    let results: Vec<Value> = match g(inp, "attempt_results") {
        Value::Array(a) => a.clone(), _ => vec![] };
    let mut attempts: Vec<Value> = vec![];
    let mut last: Option<String> = None;
    let mut last_auth: Option<String> = None;
    let mut auth_failed = false;
    let mut idx = 0usize;
    for port in &ports {
        for auth in &auths {
            let r = if idx < results.len() && results[idx].is_object() {
                results[idx].clone() } else { json!({}) };
            idx += 1;
            attempts.push(json!({"port": port, "auth": auth,
                "look_for_keys": false, "allow_agent": false, "user": "root"}));
            let kind = gs(&r, "kind").unwrap_or_else(|| "ok".into());
            let sanitized = gs(&r, "sanitized").filter(|s| !s.is_empty())
                .or_else(|| gs(&r, "error")).unwrap_or_default();
            match kind.as_str() {
                "ok" => {
                    let code = if truthy(g(&r, "code_error")) { json!(0) }
                        else if r.get("code").is_some() { g(&r, "code").clone() }
                        else { json!(0) };
                    return base(true, "ok", code, decode(g(&r, "out")),
                        decode(g(&r, "err")), Value::Null, attempts);
                }
                "unknown" | "changed" => {
                    return base(false, "toggle", Value::Null, String::new(), String::new(),
                        json!(format!("主机密钥未确认（{}），请先在 Web SSH 里确认该实例的主机密钥指纹后再试", sanitized)), attempts);
                }
                "auth" => {
                    auth_failed = true;
                    let label = gs(&r, "label").filter(|s| !s.is_empty())
                        .unwrap_or_else(|| if *auth == "key" { "密钥".into() } else { "密码".into() });
                    last_auth = Some(format!("SSH 认证失败：{}认证未通过", label));
                    last = last_auth.clone();
                    continue;
                }
                "badhost" => {
                    let mut fp = gs(&r, "fingerprint").unwrap_or_default();
                    if truthy(g(&r, "record_error")) { fp = String::new(); }
                    return base(false, "toggle", Value::Null, String::new(), String::new(),
                        json!(format!("主机密钥已变更（{}:{}，新指纹 {}），请先在面板 Web SSH 里核对指纹并确认替换后再试",
                            g(inp, "host").as_str().unwrap_or("None"), fmt_val(port), fp)), attempts);
                }
                _ => {
                    if truthy(g(&r, "command_sent")) {
                        return base(false, "toggle", Value::Null, String::new(), String::new(),
                            json!(format!("SSH 命令已发出但读取结果失败（{}），为避免重复执行已停止换端口重试", sanitized)), attempts);
                    }
                    last = Some(format!("SSH 连接失败：{}", sanitized));
                    break;
                }
            }
        }
    }
    let msg = if auth_failed {
        last_auth.or(last).unwrap_or_else(|| "SSH 认证失败".into())
    } else {
        last.unwrap_or_else(|| "SSH 连接失败".into())
    };
    base(false, "toggle", Value::Null, String::new(), String::new(), json!(msg), attempts)
}

fn ssh_runner(inp: &Value) -> Value {
    let mut sub = inp.clone();
    if let Value::Object(ref mut o) = sub {
        let host = if truthy(g(inp, "ip")) { g(inp, "ip").clone() } else { g(inp, "host").clone() };
        o.insert("host".into(), host);
        if !o.contains_key("key_present") && o.contains_key("key") {
            let kv = truthy(g(inp, "key"));
            o.insert("key_present".into(), json!(kv));
        }
    }
    let mut result = ssh_exec(&sub);
    let mut kwargs = Map::new();
    if truthy(g(inp, "key_present")) || truthy(g(inp, "key")) {
        kwargs.insert("key_present".into(), json!(true));
    }
    if truthy(g(inp, "id")) { kwargs.insert("id".into(), g(inp, "id").clone()); }
    if let Value::Object(ref mut o) = result {
        o.insert("kwargs".into(), Value::Object(kwargs));
        o.insert("call".into(), json!(["ssh_exec"]));
    }
    result
}

fn add_ipv6_route(inp: &Value) -> Value {
    let call = json!(["resolve", "primary_vnic", "create_ipv6"]);
    if let Some(e) = oci_err(inp, call.clone()) { return e; }
    let created = g(inp, "created").clone();
    let ip = if created.is_object() {
        ["ip-address", "ip_address", "ipv6"].iter().map(|k| g(&created, k))
            .find(|v| truthy(v)).cloned().unwrap_or(Value::Null)
    } else { created };
    route(200, json!({"ok": true, "id": g(inp, "id"), "ipv6": ip, "vnic": g(inp, "vnic")}),
        Some(call), Some(json!(["list"])))
}

fn delete_ipv6_route(inp: &Value) -> Value {
    let mut call: Vec<Value> = vec![json!("resolve"), json!("primary_vnic"), json!("list_ipv6")];
    if let Some(e) = oci_err(inp, Value::Array(call.clone())) { return e; }
    let ipv6s: Vec<Value> = match g(inp, "ipv6s") { Value::Array(a) => a.clone(), _ => vec![] };
    if ipv6s.is_empty() {
        return route(200, json!({"ok": true, "id": g(inp, "id"), "deleted": [],
            "message": "该实例没有 IPv6，无需删除"}),
            Some(Value::Array(call)), Some(json!(["list"])));
    }
    let mut deleted: Vec<Value> = vec![];
    for item in &ipv6s {
        let ip = if item.is_object() {
            ["ip-address", "ip_address", "ipv6"].iter().map(|k| g(item, k))
                .find(|v| truthy(v)).cloned().unwrap_or(Value::Null)
        } else { item.clone() };
        call.push(json!(format!("delete_ipv6:{}", fmt_val(&ip))));
        deleted.push(ip);
    }
    route(200, json!({"ok": true, "id": g(inp, "id"), "deleted": deleted}),
        Some(Value::Array(call)), Some(json!(["list"])))
}

fn ssh_gate(inp: &Value, call: &Value) -> Option<Value> {
    if matches!(gs(inp, "error_stage").as_deref(), Some("value") | Some("oci")) {
        if let Some(e) = oci_err(inp, call.clone()) { return Some(e); }
    }
    if !truthy(g(inp, "public_ip")) {
        return Some(err(502, "实例暂无公网 IP，无法直连 SSH", Some(call.clone()), None));
    }
    if !truthy(g(inp, "password_present")) {
        return Some(err(400, "需先保存 root 密码才能直连 SSH", Some(call.clone()), None));
    }
    None
}

fn disable_ipv6_route(inp: &Value) -> Value {
    let mut call: Vec<Value> = vec![json!("resolve"), json!("safe_public_ip")];
    if let Some(e) = ssh_gate(inp, &Value::Array(call.clone())) { return e; }
    call.push(json!("disable_ipv6_runner"));
    if gs(inp, "error_stage").as_deref() == Some("toggle") {
        let msg = gs(inp, "error_text").filter(|s| !s.is_empty()).unwrap_or("SSH 执行失败".into());
        return err(502, &msg, Some(Value::Array(call)), None);
    }
    route(200, json!({"ok": true, "id": g(inp, "id"), "disabled": true}),
        Some(Value::Array(call)), Some(json!(["list"])))
}

fn enable_ipv6_route(inp: &Value) -> Value {
    let mut call: Vec<Value> = vec![json!("resolve"), json!("safe_public_ip")];
    if let Some(e) = ssh_gate(inp, &Value::Array(call.clone())) { return e; }
    call.push(json!("ensure_ipv6"));
    let report = if g(inp, "report").is_object() { g(inp, "report").clone() } else { json!({}) };
    let report_ok = if report.get("ok").is_some() { truthy(g(&report, "ok")) } else { true };
    if !report.as_object().map(|o| o.is_empty()).unwrap_or(true) && !report_ok {
        let msg = gs(&report, "error").filter(|s| !s.is_empty()).unwrap_or("分配 IPv6 失败".into());
        return err(502, &msg, Some(Value::Array(call)), None);
    }
    call.push(json!("enable_ipv6_runner"));
    if gs(inp, "error_stage").as_deref() == Some("toggle") {
        let msg = gs(inp, "error_text").filter(|s| !s.is_empty()).unwrap_or("SSH 执行失败".into());
        return err(502, &msg, Some(Value::Array(call)), None);
    }
    let address = [g(inp, "address"), g(&report, "address"), g(&report, "ipv6")]
        .iter().find(|v| truthy(v)).cloned().cloned().unwrap_or(Value::Null);
    let created = if report.get("created").is_some() { g(&report, "created").clone() }
        else { g(inp, "created").clone() };
    route(200, json!({"ok": true, "id": g(inp, "id"), "ipv6": address,
        "created": truthy(&created)}), Some(Value::Array(call)), Some(json!(["list"])))
}

fn lt1(v: &Value) -> bool {
    match v { Value::Number(n) => n.as_f64().map(|f| f < 1.0).unwrap_or(true), _ => true }
}
fn resize_instance_route(inp: &Value) -> Value {
    let body = body_of(inp);
    if !truthy(g(&body, "confirm")) {
        return err(400, "升/降配需要确认：请求体须含 confirm=true", Some(json!([])), None);
    }
    let ocpus = if body.get("ocpus").is_some() { g(&body, "ocpus").clone() } else { g(inp, "ocpus").clone() };
    let memory = if body.get("memory_gb").is_some() { g(&body, "memory_gb").clone() }
        else if body.get("memory").is_some() { g(&body, "memory").clone() }
        else { g(inp, "memory_gb").clone() };
    if lt1(&ocpus) || lt1(&memory) {
        return err(400, "OCPU 与内存都必须大于 0", Some(json!([])), None);
    }
    let mut call: Vec<Value> = vec![json!("resolve"), json!("get_instance")];
    let detail = unwrap(g(inp, "detail"));
    let shape = if detail.is_object() {
        gs(&detail, "shape").unwrap_or_default() } else { String::new() };
    if shape == "VM.Standard.E2.1.Micro" {
        return err(400, "E2.1.Micro 是固定规格（1 核 / 1GB），不支持升/降配",
            Some(Value::Array(call)), None);
    }
    if !shape.contains("A1.Flex") {
        return err(400, &format!("规格 {} 不支持升/降配，只支持 A1.Flex", shape),
            Some(Value::Array(call)), None);
    }
    if truthy(g(inp, "cap_error")) {
        let ce = g(inp, "cap_error");
        let msg = ce.as_str().map(|s| s.to_string()).unwrap_or("配额不足".into());
        return err(400, &msg, Some(Value::Array(call)), None);
    }
    call.push(json!("resize"));
    if let Some(e) = oci_err(inp, Value::Array(call.clone())) { return e; }
    route(200, json!({"ok": true, "id": g(inp, "id"), "ocpus": ocpus,
        "memory_gb": memory, "message": "改规格已提交，实例可能会重启，请稍后查看状态"}),
        Some(Value::Array(call)), Some(json!(["list", "quota"])))
}

fn repair_instance_route(inp: &Value) -> Value {
    let call = json!(["resolve", "repair"]);
    if let Some(e) = oci_err(inp, call.clone()) { return e; }
    route(200, json!({"ok": true, "id": g(inp, "id"), "report": g(inp, "report")}),
        Some(call), Some(json!(["list"])))
}

fn instances2_constants(_inp: &Value) -> Value {
    json!({"version": "3.42", "change_ip_max_attempts": 10, "ssh_timeout": 30,
        "shapes": ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"], "reauth": [],
        "routes": [
            {"method": "POST", "path": "/api/instances/{id}/change-ip"},
            {"method": "GET", "path": "/api/instances/ip-ranges"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6"},
            {"method": "DELETE", "path": "/api/instances/{id}/ipv6"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6/disable"},
            {"method": "POST", "path": "/api/instances/{id}/ipv6/enable"},
            {"method": "POST", "path": "/api/instances/{id}/resize"},
            {"method": "POST", "path": "/api/instances/{id}/repair"}]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "change_ip_route" => change_ip_route(inp),
        "ip_ranges_route" => ip_ranges_route(inp),
        "root_password_value" => root_password_value(inp),
        "ssh_exec" => ssh_exec(inp),
        "ssh_runner" => ssh_runner(inp),
        "add_ipv6_route" => add_ipv6_route(inp),
        "delete_ipv6_route" => delete_ipv6_route(inp),
        "disable_ipv6_route" => disable_ipv6_route(inp),
        "enable_ipv6_route" => enable_ipv6_route(inp),
        "resize_instance_route" => resize_instance_route(inp),
        "repair_instance_route" => repair_instance_route(inp),
        "instances2_constants" => instances2_constants(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = io::stdin().read_to_string(&mut buf);
    if buf.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&buf);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json", "message": "invalid json"}})),
        Ok(v) => {
            if g(&v, "schema_version") != &json!(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version", "message": "schema_version must be 1"}}))
            } else if !g(&v, "op").is_string() {
                (1, json!({"ok": false, "error": {"code": "bad_input", "message": "op required"}}))
            } else {
                let op = g(&v, "op").as_str().unwrap().to_string();
                let inp = if g(&v, "input").is_object() { g(&v, "input").clone() } else { json!({}) };
                match dispatch(&op, &inp) {
                    Some(result) => (0, json!({"ok": true, "result": result})),
                    None => (1, json!({"ok": false, "error": {"code": "unknown_op", "message": "unknown op"}})),
                }
            }
        }
    };
    println!("{}", out.to_string());
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn change_ip_confirm() {
        let r = change_ip_route(&json!({"id": "i1", "body": {}}));
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn ssh_no_auth() {
        let r = ssh_exec(&json!({"host": "203.0.113.1"}));
        assert_eq!(r["ok"], json!(false));
    }
    #[test]
    fn resize_e2() {
        let r = resize_instance_route(&json!({"body": {"confirm": true, "ocpus": 1, "memory_gb": 1},
            "detail": {"shape": "VM.Standard.E2.1.Micro"}}));
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn constants() {
        assert_eq!(instances2_constants(&json!({}))["ssh_timeout"], json!(30));
    }
}
