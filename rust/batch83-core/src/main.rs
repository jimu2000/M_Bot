// Batch83 pure logic core: web/tasks middle (VERSION 3.42 reconstruction).
// stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const DD_DISABLED: &str = "DD 已暂停维护，请勿使用";
const FREE_SHAPES: [&str; 2] = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"];

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => n.to_string(),
        Some(other) => other.to_string(),
    }
}
fn strip(v: Option<&Value>) -> String { s(v).trim().to_string() }
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v { Some(Value::Object(o)) => o.clone(), _ => Map::new() }
}
fn dv(v: Option<&Value>) -> Value { Value::Object(d(v)) }
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn err_text(inp: &Value, default: &str) -> String {
    let v = get(inp, "error_text").or_else(|| get(inp, "error"));
    if let Some(Value::String(x)) = v { if !x.is_empty() { return x.clone(); } }
    if truthy(v) {
        if !default.is_empty() { return default.into(); }
        return s(v);
    }
    default.into()
}
fn err(message: String) -> Value { json!({"ok": false, "error": message}) }
/// Python `a or b or default`: first truthy value, else default.
fn or_val(opts: &[Option<&Value>], default: Value) -> Value {
    for o in opts {
        if truthy(*o) { return (*o).unwrap().clone(); }
    }
    default
}
fn or_s(opts: &[Option<&Value>], default: &str) -> String {
    s(Some(&or_val(opts, json!(default))))
}
fn tail4(v: &str) -> String {
    let chars: Vec<char> = v.chars().collect();
    if chars.len() > 4 { chars[chars.len() - 4..].iter().collect() } else { v.into() }
}
fn outcome_errors(inp: &Value, key: &str) -> Vec<String> {
    match get(inp, key) {
        Some(Value::Object(o)) => lst(o.get("errors")).iter().map(|x| s(Some(x))).collect(),
        Some(Value::Array(a)) => a.iter().map(|x| s(Some(x))).collect(),
        _ => vec![],
    }
}
fn fmt_elapsed(v: Option<&Value>) -> String {
    let f = match v {
        Some(Value::Number(n)) => n.as_f64().unwrap_or(0.0),
        Some(Value::String(x)) => x.parse::<f64>().unwrap_or(0.0),
        Some(Value::Bool(b)) => if *b { 1.0 } else { 0.0 },
        _ => 0.0,
    };
    format!("{:.0}", f)
}
fn completion_log(result: &Value) -> String {
    let rid = or_s(&[get(result, "id"), get(result, "instance_id")], "");
    format!("抢机完成：实例 …{}，共尝试 {} 次，释放 {} 台 CPU 不符，总耗时 {} 秒。",
            tail4(&rid),
            s(Some(&or_val(&[get(result, "attempts")], json!(0)))),
            s(Some(&or_val(&[get(result, "releases")], json!(0)))),
            fmt_elapsed(Some(&or_val(&[get(result, "elapsed")], json!(0)))))
}
fn effective_port(params: &Value, inp: &Value) -> Value {
    if let Some(v) = get(inp, "effective_port") {
        if !v.is_null() { return v.clone(); }
    }
    if let Some(v) = get(params, "recorded_port") {
        if !v.is_null() { return v.clone(); }
    }
    if truthy(get(params, "dd")) { json!(16789) } else { json!(22) }
}
fn defaulted(v: Option<&Value>, default: Value) -> Value {
    match v { Some(x) => x.clone(), None => default }
}

fn notify_grab_success(inp: &Value) -> Value {
    if stage(inp).as_deref() == Some("other") {
        let exc = err_text(inp, "未知错误");
        return json!({"ok": false, "error": exc,
                      "logs": [format!("开机成功通知失败：{}", exc)], "calls": []});
    }
    let params = dv(get(inp, "params"));
    let result = dv(get(inp, "result"));
    let notify = dv(get(inp, "notify"));
    let mut logs: Vec<Value> = vec![];
    let mut calls: Vec<Value> = vec![];
    let ip = or_val(&[get(inp, "ip"), get(&result, "ip"), get(&result, "public_ip")],
                    Value::Null);
    let name = or_s(&[get(&result, "name"), get(&params, "name")], "?");
    let token_present = truthy(get(&notify, "token_present"));
    let chat = get(&notify, "chat").cloned().unwrap_or(Value::Null);
    if !truthy(Some(&ip)) {
        calls.push(json!({"call": "followup_ip", "name": name,
                          "token_present": token_present, "chat": chat}));
        calls.push(json!({"call": "update_task_ip", "ip": null}));
        return json!({"ok": true, "ip": null, "followup": true,
                      "notified": false, "logs": logs, "calls": calls});
    }
    let previous_id = if truthy(get(inp, "previous_error")) {
        Value::Null
    } else {
        match get(inp, "previous") {
            Some(Value::Object(o)) => o.get("id").cloned().unwrap_or(Value::Null),
            Some(v) if truthy(Some(v)) => v.clone(),
            _ => Value::Null,
        }
    };
    let iid = or_val(&[get(&result, "id"), get(&result, "instance_id")], Value::Null);
    let password_present = truthy(get(&params, "password_present"))
        || truthy(get(inp, "password_present"));
    let port = effective_port(&params, inp);
    if password_present && truthy(Some(&iid)) {
        calls.push(json!({"call": "save_root_password", "id": iid, "ip": ip,
                          "name": name, "port": port}));
        if truthy(get(inp, "save_error")) {
            logs.push(json!(format!("root 密码保存失败：{}", s(get(inp, "save_error")))));
        } else {
            calls.push(json!({"call": "delete_pending_password", "id": iid}));
        }
    }
    let shape = or_s(&[get(&params, "shape"), get(&result, "shape")], "");
    let ocpus = or_val(&[get(&params, "ocpus")], json!(1));
    let mut memory = or_val(&[get(&params, "memory_gb"), get(&params, "memory")],
                            Value::Null);
    if !truthy(Some(&memory)) {
        memory = if shape.contains("E2") { json!(1) } else { json!(6) };
    }
    let instances = json!([{"name": name, "ip": ip,
        "attempts": or_val(&[get(&result, "attempts")], json!(0)),
        "elapsed": or_val(&[get(&result, "elapsed")], json!(0))}]);
    calls.push(json!({"call": "notify_boot_success",
        "token_present": token_present, "chat": chat,
        "profile": or_s(&[get(&params, "profile")], "?"),
        "region": or_s(&[get(&params, "region")], "?"),
        "shape": shape, "ocpus": ocpus, "memory_gb": memory,
        "boot_gb": or_val(&[get(&params, "boot_gb"), get(&params, "boot")], json!(47)),
        "instances": instances, "password_present": password_present,
        "home": get(&params, "home").cloned().unwrap_or(Value::Null),
        "ssh_keys": truthy(get(&params, "ssh_keys_file"))
            || truthy(get(&params, "public_keys")),
        "cpu_unverified": truthy(get(&params, "cpu_unverified")),
        "cpu_model": get(&params, "cpu_model").cloned().unwrap_or(Value::Null),
        "port": port, "dd": truthy(get(&params, "dd")),
        "lang": or_s(&[get(&params, "lang")], "zh")}));
    let errors = outcome_errors(inp, "outcome");
    if !errors.is_empty() {
        logs.push(json!(format!("开机成功通知部分失败：{}", errors.join("; "))));
    } else {
        calls.push(json!({"call": "fmt_notify_result"}));
    }
    if !FREE_SHAPES.contains(&shape.as_str()) {
        calls.push(json!({"call": "notify_dual", "title": "⚠️ 付费实例提醒",
                          "group": "paid-instance", "pin": true}));
        let perrors = outcome_errors(inp, "paid_outcome");
        if !perrors.is_empty() {
            logs.push(json!(format!("付费实例提醒部分失败：{}", perrors.join("; "))));
        }
    }
    let dd = truthy(get(&params, "dd"));
    let region = or_val(&[get(&params, "region"), get(inp, "cli_region")], Value::Null);
    let schedule = json!({"call": "schedule_followup", "id": iid, "ip": ip,
                          "name": name, "region": region,
                          "token_present": token_present, "chat": chat});
    if !dd {
        calls.push(schedule);
        return json!({"ok": true, "ip": ip, "followup": false, "notified": true,
                      "previous_id": previous_id, "logs": logs, "calls": calls});
    }
    let enabled = match get(inp, "enabled") {
        Some(v) => truthy(Some(v)),
        None => true,
    };
    if !enabled {
        logs.push(json!(format!("{}，未起 DD 初始化。", DD_DISABLED)));
        calls.push(schedule);
        return json!({"ok": true, "ip": ip, "followup": false, "notified": true,
                      "previous_id": previous_id, "dd_started": false,
                      "logs": logs, "calls": calls});
    }
    let dd_password = truthy(get(inp, "dd_password_present")) || password_present;
    if !(dd_password && truthy(Some(&ip))) {
        logs.push(json!("DD 已开但缺 root 密码或公网 IP，未起 DD 初始化。"));
        return json!({"ok": true, "ip": ip, "followup": false, "notified": true,
                      "previous_id": previous_id, "dd_started": false,
                      "logs": logs, "calls": calls});
    }
    let payload = dv(get(inp, "payload"));
    let events = dv(get(inp, "events"));
    let outcome = s(get(&events, "outcome"));
    match outcome.as_str() {
        "done" => {
            let actual = or_val(&[get(&events, "actual_port")], port.clone());
            calls.push(json!({"call": "update_ssh_port", "id": iid,
                              "port": actual, "ip": ip, "name": name}));
            calls.push(json!({"call": "delete_os_version", "id": iid}));
            calls.push(json!({"call": "sync_ssh_firewall", "id": iid,
                              "new": actual,
                              "old": or_val(&[get(inp, "previous_port")], json!(22))}));
            calls.push(json!({"call": "notify_dd_done",
                              "token_present": token_present, "chat": chat,
                              "name": name, "ip": ip, "password_present": true,
                              "port": actual,
                              "init": truthy(Some(&defaulted(
                                  get(&events, "init_done"), json!(true)))),
                              "lang": or_s(&[get(&params, "lang")], "zh")}));
            calls.push(json!({"call": "notify_dual", "title": "✅ 初始化完成"}));
            calls.push(schedule.clone());
        }
        "ipv6" => calls.push(json!({"call": "notify_dual", "title": "✅ IPv6 已开启"})),
        "ipv6_failed" => calls.push(json!({"call": "notify_dual",
                                           "title": "❌ IPv6 开启失败"})),
        "timeout" | "init_failed" | "trigger" | "host" => {
            calls.push(json!({"call": "notify_dual", "title": "❌ DD 初始化失败"}));
            calls.push(schedule.clone());
        }
        _ => {}
    }
    if truthy(get(&events, "message")) {
        logs.push(json!(s(get(&events, "message"))));
    }
    calls.push(json!({"call": "sync_ssh_firewall", "id": iid, "new": port,
                      "old": or_val(&[get(inp, "previous_port")], json!(22))}));
    let expected_ipv6 = truthy(get(inp, "expected_ipv6"))
        || truthy(get(&params, "ipv6"));
    if expected_ipv6 && !truthy(get(inp, "ipv6_assigned")) {
        logs.push(json!("VNIC 上未读到已分配的 IPv6，延时开启时只核对任一 global 地址。"));
    }
    calls.push(json!({"call": "start_dd_init", "ip": ip, "password_present": true,
        "script_present": truthy(Some(&defaulted(
            get(&payload, "script_present"), json!(true)))),
        "name": name, "port": port, "event": true, "stop": true,
        "keys": lst(get(&payload, "keys")),
        "user_keys": lst(get(&payload, "user_keys")),
        "guard_present": truthy(get(&payload, "guard_present")),
        "files": lst(get(&payload, "files")),
        "ipv6": expected_ipv6,
        "expected_ipv6": get(inp, "expected_ipv6").cloned().unwrap_or(Value::Null),
        "disable_ipv6": defaulted(get(&params, "disable_ipv6"), json!(true)),
        "region": region}));
    logs.push(json!(format!("已起 DD 初始化任务：{}（{}）", name, s(Some(&ip)))));
    json!({"ok": true, "ip": ip, "followup": false, "notified": true,
           "previous_id": previous_id, "dd_started": true,
           "logs": logs, "calls": calls})
}

fn notify_grab_failure(inp: &Value) -> Value {
    let notify = dv(get(inp, "notify"));
    if !truthy(Some(&notify)) && !truthy(get(inp, "notify_present")) {
        return json!({"ok": true, "skipped": true, "logs": [], "calls": []});
    }
    if stage(inp).as_deref() == Some("other") {
        let exc = err_text(inp, "未知错误");
        return json!({"ok": false, "error": exc,
                      "logs": [format!("抢机失败通知失败：{}", exc)], "calls": []});
    }
    let params = dv(get(inp, "params"));
    let task = dv(get(inp, "task"));
    let label = or_s(&[get(&params, "name"), get(&params, "label"),
                       get(&task, "label")], "?");
    let shape = or_s(&[get(&params, "shape")], "?");
    let region = or_s(&[get(&params, "region"), get(&params, "code")], "?");
    let profile = or_s(&[get(&params, "profile")], "?");
    let reason = {
        let r = s(get(inp, "reason"));
        if r.is_empty() { err_text(inp, "未知原因") } else { r }
    };
    let body = format!("实例 {}（{}）\n账号 {} / {}\n原因：{}",
                       label, shape, profile, region, reason);
    let mut calls = vec![json!({"call": "notify_dual", "title": "❌ 抢机失败",
        "body": body, "group": "m-bot",
        "token_present": truthy(get(&notify, "token_present")),
        "chat": get(&notify, "chat").cloned().unwrap_or(Value::Null)})];
    let mut logs: Vec<Value> = vec![];
    let errors = outcome_errors(inp, "outcome");
    if !errors.is_empty() {
        logs.push(json!(format!("抢机失败通知部分失败：{}", errors.join("; "))));
    } else {
        calls.push(json!({"call": "fmt_notify_result"}));
    }
    json!({"ok": true, "skipped": false, "body": body, "logs": logs, "calls": calls})
}

fn oci_code_of(raw: &str) -> Option<String> {
    // manual scan for "code"\s*:\s*"([^"]+)"
    let bytes = raw.as_bytes();
    let needle = b"\"code\"";
    let mut i = 0;
    while i + needle.len() <= bytes.len() {
        if &bytes[i..i + needle.len()] == needle {
            let mut j = i + needle.len();
            while j < bytes.len() && (bytes[j] as char).is_whitespace() { j += 1; }
            if j < bytes.len() && bytes[j] == b':' {
                j += 1;
                while j < bytes.len() && (bytes[j] as char).is_whitespace() { j += 1; }
                if j < bytes.len() && bytes[j] == b'"' {
                    let start = j + 1;
                    let mut k = start;
                    while k < bytes.len() && bytes[k] != b'"' { k += 1; }
                    if k > start && k < bytes.len() {
                        return Some(raw[start..k].to_string());
                    }
                }
            }
        }
        i += 1;
    }
    None
}
fn oci_error_code(inp: &Value) -> Value {
    let raw = or_s(&[get(inp, "raw"), get(inp, "error_text")], "");
    json!({"ok": true, "code": oci_code_of(&raw)})
}

fn pasted_keys_file(inp: &Value) -> Value {
    let key = strip(get(inp, "key"));
    if key.is_empty() {
        return json!({"ok": true, "path": null, "keys": [], "calls": []});
    }
    if get(inp, "validated") == Some(&json!(false)) {
        let mut e = err(err_text(inp, "公钥校验失败"));
        e["calls"] = json!([]);
        return e;
    }
    let mut validated: Vec<String> = lst(get(inp, "validated"))
        .iter().map(|x| s(Some(x))).collect();
    if validated.is_empty() { validated = vec![key]; }
    let path = or_s(&[get(inp, "temp")], "/tmp/mbot-pasted-keys-xxxx.pub");
    let calls = json!([
        {"call": "mkstemp", "prefix": "mbot-pasted-keys-", "suffix": ".pub"},
        {"call": "chmod", "path": path, "mode": 384},
        {"call": "write_keys", "path": path, "keys": validated},
        {"call": "unlink", "path": path,
         "error_swallowed": truthy(get(inp, "unlink_error"))}]);
    json!({"ok": true, "path": path, "keys": validated,
           "content": validated.join("\n") + "\n", "mode": 384, "calls": calls})
}

fn run_grabber(inp: &Value) -> Value {
    let mut params = d(get(inp, "params"));
    let mut logs: Vec<Value> = vec![];
    let mut calls: Vec<Value> = vec![];
    calls.push(json!({"call": "set_status", "status": "running"}));
    let shape = s(params.get("shape"));
    let target = get(inp, "target").cloned().unwrap_or(Value::Null);
    if !truthy(Some(&target)) && shape.contains("E2") {
        let allowed = get(inp, "allowed").cloned().unwrap_or(Value::Null);
        params.insert("allowed_cpu".into(),
                      if truthy(Some(&allowed)) { allowed } else { Value::Null });
    }
    let params_v = Value::Object(params.clone());
    let mut spec = or_val(&[get(inp, "resume_spec"), get(inp, "spec")], Value::Null);
    if truthy(get(inp, "resume_spec")) {
        calls.push(json!({"call": "use_resume_spec"}));
    } else if stage(inp).as_deref() == Some("spec") || truthy(get(inp, "spec_error")) {
        let exc = or_s(&[get(inp, "spec_error")], "");
        let exc = if exc.is_empty() { err_text(inp, "未知错误") } else { exc };
        logs.push(json!(format!("抢机规格保存失败：{}", exc)));
        spec = Value::Null;
    } else {
        calls.push(json!({"call": "build_grab_spec",
                          "profile": params.get("profile").cloned().unwrap_or(Value::Null),
                          "region": params.get("region").cloned().unwrap_or(Value::Null),
                          "compartment": get(inp, "compartment").cloned()
                              .unwrap_or(Value::Null)}));
        calls.push(json!({"call": "sign_grab_spec"}));
        calls.push(json!({"call": "update_task", "fields": {"grab_spec": true}}));
        if !truthy(Some(&spec)) {
            spec = json!({"params": params_v});
        }
    }
    let events = dv(get(inp, "events"));
    let mut cpu_unverified = truthy(params.get("cpu_unverified"));
    if ["failed", "unavailable"].contains(&s(get(&events, "cpu")).as_str()) {
        cpu_unverified = true;
        logs.push(json!("CPU 核对不可用，抢到即留（cpu_unverified）。"));
    }
    calls.push(json!({"call": "start_watcher"}));
    let mut filtering = truthy(get(inp, "filtering"));
    let applies = match get(inp, "applies") {
        Some(v) if !v.is_null() => truthy(Some(v)),
        _ => shape.contains("E2"),
    };
    if filtering && !applies {
        calls.push(json!({"call": "cpu_event", "event": "skipped"}));
        logs.push(json!(format!(
            "目标 CPU 筛选只对 E2 形状生效，当前形状 {} 不做 CPU 核对，抢到即留。", shape)));
        filtering = false;
    }
    calls.push(json!({"call": "pasted_keys_file",
                      "present": !strip(params.get("public_keys")).is_empty()}));
    let combined = or_val(&[get(inp, "combined_keys_file"),
                            params.get("ssh_keys_file")], Value::Null);
    let mut hook = get(inp, "hook").cloned().unwrap_or(Value::Null);
    let mut eff_target = target.clone();
    if filtering && !truthy(get(inp, "boot_guard")) {
        calls.push(json!({"call": "cpu_event", "event": "unavailable"}));
        logs.push(json!("未配置 guard 密钥，CPU 筛选未生效，抢到即留。"));
        eff_target = Value::Null;
        hook = Value::Null;
    }
    let p = &params;
    calls.push(json!({"call": "grabber_run",
        "compartment": get(inp, "compartment").cloned().unwrap_or(Value::Null),
        "ad": p.get("ad").cloned().unwrap_or(Value::Null),
        "shape": shape,
        "image": p.get("image").cloned().unwrap_or(Value::Null),
        "subnet": p.get("subnet").cloned().unwrap_or(Value::Null),
        "name": p.get("name").cloned().unwrap_or(Value::Null),
        "boot_gb": or_val(&[p.get("boot_gb"), p.get("boot")], json!(47)),
        "keys_file": combined,
        "target_cpu": if filtering { eff_target } else { Value::Null },
        "event": filtering, "stop": true,
        "ocpus": or_val(&[p.get("ocpus")], Value::Null),
        "memory_gb": or_val(&[p.get("memory_gb"), p.get("memory")], Value::Null),
        "assign_public_ip": defaulted(p.get("assign_public_ip"), json!(true)),
        "ipv6": defaulted(p.get("ipv6"), json!(false)),
        "user_script_present": truthy(p.get("user_script_present")),
        "min_delay": or_val(&[p.get("min_delay")], Value::Null),
        "max_delay": or_val(&[p.get("max_delay")], Value::Null),
        "reserved_ip": p.get("reserved_ip").cloned().unwrap_or(Value::Null),
        "create_reserved": defaulted(p.get("create_reserved"), json!(false)),
        "hook": if filtering { truthy(Some(&hook)) } else { false }}));
    if filtering && truthy(Some(&hook)) {
        calls.push(json!({"call": "set_hook"}));
    }
    let st = stage(inp);
    let exc = err_text(inp, "未知错误");
    let result = dv(get(inp, "result"));
    if truthy(Some(&spec)) && matches!(get(inp, "successes"), Some(Value::Object(_))) {
        calls.push(json!({"call": "sign_grab_spec"}));
        calls.push(json!({"call": "update_task", "fields": {"grab_spec": true}}));
    }
    let params_out = Value::Object(params.clone());
    match st.as_deref() {
        Some("cancelled") => {
            logs.push(json!("抢机已取消。"));
            return json!({"ok": true, "status": "cancelled", "params": params_out,
                          "cpu_unverified": cpu_unverified, "filtering": filtering,
                          "logs": logs, "calls": calls});
        }
        Some("quota") => {
            logs.push(json!(format!("配额不足，停止抢机：{}", exc)));
            calls.push(json!({"call": "notify_grab_failure", "reason": exc}));
            return json!({"ok": true, "status": "failed", "reason": exc,
                          "params": params_out, "cpu_unverified": cpu_unverified,
                          "filtering": filtering, "logs": logs, "calls": calls});
        }
        Some("other") => {
            let mut reason = exc.clone();
            let code = or_val(&[get(inp, "code")], Value::Null);
            let code_s = if truthy(Some(&code)) {
                s(Some(&code))
            } else {
                oci_code_of(&exc).unwrap_or_default()
            };
            if !code_s.is_empty() {
                reason += &format!("（OCI 错误码：{}）", code_s);
            }
            logs.push(json!(format!("抢机失败：{}", reason)));
            calls.push(json!({"call": "notify_grab_failure", "reason": reason}));
            return json!({"ok": true, "status": "failed", "reason": reason,
                          "params": params_out, "cpu_unverified": cpu_unverified,
                          "filtering": filtering, "logs": logs, "calls": calls});
        }
        _ => {}
    }
    if truthy(get(inp, "stop_set")) {
        logs.push(json!("抢机已取消。"));
        return json!({"ok": true, "status": "cancelled", "params": params_out,
                      "cpu_unverified": cpu_unverified, "filtering": filtering,
                      "logs": logs, "calls": calls});
    }
    if truthy(get(inp, "progress_error")) {
        logs.push(json!(format!("抢机进度保存失败：{}",
                                s(get(inp, "progress_error")))));
    }
    logs.push(json!(completion_log(&result)));
    calls.push(json!({"call": "set_result", "result": result}));
    calls.push(json!({"call": "set_status", "status": "done"}));
    calls.push(json!({"call": "clear_cache", "kinds": ["cloud", "quota"]}));
    let mut notify_params = params.clone();
    notify_params.insert("cpu_unverified".into(), json!(cpu_unverified));
    calls.push(json!({"call": "notify_grab_success",
                      "params": Value::Object(notify_params), "result": result}));
    json!({"ok": true, "status": "done", "result": result, "params": params_out,
           "cpu_unverified": cpu_unverified, "filtering": filtering,
           "logs": logs, "calls": calls})
}

fn start_grab(inp: &Value) -> Value {
    let mut params = d(get(inp, "params"));
    if stage(inp).as_deref() == Some("value") {
        let mut e = err(err_text(inp, "镜像区域不一致"));
        e["calls"] = json!([]);
        return e;
    }
    let resolved = or_val(&[get(inp, "resolved"), params.get("image")], Value::Null);
    if truthy(Some(&resolved)) {
        params.insert("image".into(), resolved);
    }
    let name = or_s(&[params.get("name")], "?");
    let shape = or_s(&[params.get("shape")], "?");
    let mut detail = format!("抢机：{}（{}）", name, shape);
    let prefix = strip(get(inp, "prefix"));
    if !prefix.is_empty() { detail = format!("{}：{}", prefix, detail); }
    let short = shape.replace("VM.Standard.", "");
    let region_label = s(get(inp, "region_label"));
    let label = if !region_label.is_empty() {
        format!("{}（{}）· {}", short, region_label, name)
    } else {
        format!("{} · {}", short, name)
    };
    let task_id = or_s(&[get(inp, "task_id")], "task-1");
    let calls = json!([
        {"call": "resolve_grab_image",
         "image": params.get("image").cloned().unwrap_or(Value::Null)},
        {"call": "validate_image_region",
         "region": params.get("region").cloned().unwrap_or(Value::Null)},
        {"call": "create_task", "kind": "grab", "detail": detail, "label": label},
        {"call": "start_thread", "daemon": true, "target": "run_grabber"}]);
    json!({"ok": true, "task_id": task_id, "detail": detail, "label": label,
           "params": Value::Object(params), "calls": calls})
}

fn resume_notify(inp: &Value) -> Value {
    let spec = dv(get(inp, "spec"));
    let mut notify = d(get(inp, "notify"));
    let mut logs: Vec<Value> = vec![];
    let calls = json!([{"call": "resolve_credentials"}]);
    if stage(inp).as_deref() == Some("value") || truthy(get(inp, "resolve_error")) {
        let exc = {
            let e = s(get(inp, "resolve_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        logs.push(json!(format!("恢复抢机通知凭据解析失败：{}", exc)));
        notify = d(get(&spec, "notify"));
    }
    let token_present = truthy(notify.get("token_present"));
    notify.insert("token_present".into(), json!(token_present));
    json!({"ok": true, "notify": Value::Object(notify),
           "token_present": token_present, "logs": logs, "calls": calls})
}

fn relaunch_grab(inp: &Value) -> Value {
    let record = dv(get(inp, "record"));
    let spec = dv(get(inp, "spec"));
    let params = {
        let p = dv(get(inp, "params"));
        if truthy(Some(&p)) { p } else { dv(get(&spec, "params")) }
    };
    let profile = or_s(&[get(&params, "profile")], "DEFAULT");
    let region = or_s(&[get(&params, "region")], "ap-singapore-1");
    let failed = |msg: String| json!({"ok": true, "status": "failed",
        "profile": profile, "region": region, "logs": [msg],
        "calls": [{"call": "attach_task", "status": "failed"}]});
    let verified = match get(inp, "verified") {
        Some(v) => truthy(Some(v)),
        None => true,
    };
    if !verified {
        return failed("重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。".into());
    }
    if stage(inp).as_deref() == Some("value") || truthy(get(inp, "resolve_error")) {
        let exc = {
            let e = s(get(inp, "resolve_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        return failed(format!("重启后恢复抢机失败：{}", exc));
    }
    if stage(inp).as_deref() == Some("cli") || truthy(get(inp, "cli_error")) {
        let exc = {
            let e = s(get(inp, "cli_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        return failed(format!("重启后恢复抢机失败：建 OCI 客户端失败：{}", exc));
    }
    let notify = {
        let n = dv(get(inp, "notify"));
        if truthy(Some(&n)) { n } else { dv(get(&spec, "notify")) }
    };
    json!({"ok": true, "status": "running", "profile": profile, "region": region,
           "task_id": or_s(&[get(inp, "task_id"), get(&record, "id")], "task-1"),
           "token_present": truthy(get(&notify, "token_present")),
           "logs": ["🔄 重启后恢复抢机"],
           "calls": [{"call": "attach_task", "status": "running"},
                     {"call": "start_thread", "daemon": true,
                      "target": "run_grabber", "resume": true}]})
}

fn finish_resumed_grab(inp: &Value) -> Value {
    let spec = dv(get(inp, "spec"));
    let params = dv(get(&spec, "params"));
    let successes = lst(get(inp, "successes"));
    let result = if successes.is_empty() {
        json!({})
    } else {
        dv(Some(&successes[0]))
    };
    let mut logs = vec![json!(completion_log(&result)
        + "（服务重启后恢复，抢机已完成）")];
    let mut calls = vec![
        json!({"call": "set_result", "result": result}),
        json!({"call": "set_status", "status": "done"}),
        json!({"call": "background_cli",
               "profile": or_s(&[get(&params, "profile")], "DEFAULT"),
               "region": or_s(&[get(&params, "region")], "ap-singapore-1")})];
    if stage(inp).as_deref() == Some("cli") || truthy(get(inp, "cli_error")) {
        let exc = {
            let e = s(get(inp, "cli_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        logs.push(json!(format!("恢复抢机通知客户端创建失败：{}", exc)));
    }
    calls.push(json!({"call": "start_thread", "daemon": true,
                      "target": "notify_grab_success"}));
    json!({"ok": true, "status": "done", "result": result, "params": params,
           "logs": logs, "calls": calls})
}

fn acquire_resume_lock(inp: &Value) -> Value {
    if let Some(fd) = get(inp, "fd") {
        if !fd.is_null() {
            return json!({"ok": true, "locked": true, "fd": fd,
                          "logs": [], "calls": []});
        }
    }
    let path = s(get(inp, "path"));
    let dirname = match path.rfind('/') {
        Some(i) => &path[..i],
        None => "",
    };
    let lock_path = if dirname.is_empty() {
        ".grab_resume.lock".to_string()
    } else {
        format!("{}/.grab_resume.lock", dirname)
    };
    let mut calls = vec![json!({"call": "open_lock", "path": lock_path,
                                "flags": "RDWR|CREAT", "mode": 384})];
    if truthy(get(inp, "open_error")) || stage(inp).as_deref() == Some("os") {
        let exc = {
            let e = s(get(inp, "open_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        return json!({"ok": true, "locked": false, "fd": null,
                      "lock_path": lock_path,
                      "logs": [format!("抢机恢复锁打开失败：{}", exc)],
                      "calls": calls});
    }
    calls.push(json!({"call": "flock", "path": lock_path, "mode": "EX|NB"}));
    if truthy(get(inp, "flock_error")) {
        calls.push(json!({"call": "close_fd"}));
        return json!({"ok": true, "locked": false, "fd": null,
                      "lock_path": lock_path, "logs": [], "calls": calls});
    }
    json!({"ok": true, "locked": true,
           "fd": or_val(&[get(inp, "new_fd")], json!(3)),
           "lock_path": lock_path, "logs": [], "calls": calls})
}

fn resume_grabs(inp: &Value) -> Value {
    let mut logs: Vec<Value> = vec![];
    let mut calls: Vec<Value> = vec![];
    let mut actions: Vec<Value> = vec![];
    let registry = or_s(&[get(inp, "registry")], "TASKS");
    if !truthy(get(inp, "path")) {
        calls.push(json!({"call": "recover_tasks", "registry": registry}));
    }
    let lock = match get(inp, "lock") {
        Some(v) => truthy(Some(v)),
        None => true,
    };
    if !lock {
        logs.push(json!("抢机恢复锁已被占用，跳过本次恢复。"));
        return json!({"ok": true, "locked": false, "resumable": 0,
                      "actions": actions, "logs": logs, "calls": calls});
    }
    if stage(inp).as_deref() == Some("migrate") || truthy(get(inp, "migrate_error")) {
        let exc = {
            let e = s(get(inp, "migrate_error"));
            if e.is_empty() { err_text(inp, "未知错误") } else { e }
        };
        logs.push(json!(format!("抢机规格迁移失败：{}", exc)));
    }
    let verified_map = d(get(inp, "verified_map"));
    let successes_map = d(get(inp, "successes_map"));
    let mut relaunch_ids: Vec<Value> = vec![];
    for rec_v in lst(get(inp, "records")) {
        let rec = dv(Some(&rec_v));
        if or_s(&[get(&rec, "origin")], "web") != "web" { continue; }
        if s(get(&rec, "kind")) != "grab" { continue; }
        if !["pending", "running"].contains(&s(get(&rec, "status")).as_str()) {
            continue;
        }
        let spec = match get(&rec, "spec") {
            Some(v @ Value::Object(_)) => v.clone(),
            _ => continue,
        };
        let params = match get(&spec, "params") {
            Some(v @ Value::Object(_)) => v.clone(),
            _ => continue,
        };
        let rid = s(get(&rec, "id"));
        let verified = match verified_map.get(&rid) {
            Some(v) => truthy(Some(v)),
            None => match get(inp, "verified") {
                Some(v) => truthy(Some(v)),
                None => true,
            },
        };
        if !verified {
            logs.push(json!("重启后恢复抢机失败：抢机规格验签失败，已拒绝执行。"));
            calls.push(json!({"call": "attach_task", "id": rid, "status": "failed"}));
            actions.push(json!({"id": rid, "action": "failed"}));
            continue;
        }
        let count = or_val(&[get(&params, "count")], json!(1))
            .as_f64().unwrap_or(1.0);
        let successes = lst(successes_map.get(&rid));
        if (successes.len() as f64) >= count {
            actions.push(json!({"id": rid, "action": "finish"}));
            calls.push(json!({"call": "finish_resumed_grab", "id": rid}));
        } else {
            actions.push(json!({"id": rid, "action": "relaunch"}));
            relaunch_ids.push(json!(rid));
        }
    }
    calls.push(json!({"call": "recover_tasks", "registry": registry,
                      "keep": relaunch_ids}));
    for rid in &relaunch_ids {
        calls.push(json!({"call": "relaunch_grab", "id": rid}));
    }
    json!({"ok": true, "locked": true, "resumable": actions.len(),
           "actions": actions, "relaunch_ids": relaunch_ids,
           "logs": logs, "calls": calls})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "notify_grab_success" => notify_grab_success(inp),
        "notify_grab_failure" => notify_grab_failure(inp),
        "oci_error_code" => oci_error_code(inp),
        "pasted_keys_file" => pasted_keys_file(inp),
        "run_grabber" => run_grabber(inp),
        "start_grab" => start_grab(inp),
        "resume_notify" => resume_notify(inp),
        "relaunch_grab" => relaunch_grab(inp),
        "finish_resumed_grab" => finish_resumed_grab(inp),
        "acquire_resume_lock" => acquire_resume_lock(inp),
        "resume_grabs" => resume_grabs(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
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
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let inp = req.get("input").cloned().unwrap_or(json!({}));
    if !matches!(inp, Value::Object(_)) {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn oci_code_scan() {
        assert_eq!(oci_code_of(r#"{"code": "LimitExceeded"}"#).as_deref(),
                   Some("LimitExceeded"));
        assert_eq!(oci_code_of("none"), None);
    }
    #[test]
    fn completion_log_tail() {
        let r = json!({"id": "ocid1.instance..aaaaaaaafake", "attempts": 3,
                       "releases": 1, "elapsed": 65});
        assert!(completion_log(&r).contains("…fake"));
    }
    #[test]
    fn failure_body() {
        let out = notify_grab_failure(&json!({"notify": {"token_present": true},
            "params": {"name": "甲", "shape": "A1", "profile": "P",
                       "region": "sin"}, "reason": "x"}));
        assert_eq!(out["body"], json!("实例 甲（A1）\n账号 P / sin\n原因：x"));
    }
    #[test]
    fn lock_path() {
        let out = acquire_resume_lock(&json!({"path": "/tmp/mbot/tasks.json"}));
        assert_eq!(out["lock_path"], json!("/tmp/mbot/.grab_resume.lock"));
    }
}
