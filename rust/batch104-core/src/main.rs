//! Batch104 pure-logic core: handlers_client last (VERSION 3.52, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time is an input, credentials are presence only and never echoed.
use serde_json::{json, Map, Value};
use std::io::Read;

const LOG_PATH: &str = "/tmp/mbot_memhog.log";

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
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn int_like(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else { n.as_f64().map(|f| f as i64) }
        }
        Value::String(t) => {
            let t = t.trim();
            let digits = t.strip_prefix(['+', '-']).unwrap_or(t);
            if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) {
                t.parse::<i64>().ok()
            } else { None }
        }
        _ => None,
    }
}
fn fmt_fixed_trim(x: f64) -> String {
    let t = format!("{x:.10}");
    let t = t.trim_end_matches('0').trim_end_matches('.');
    if t.is_empty() || t == "-0" { "0".to_string() } else { t.to_string() }
}
fn num_str(v: &Value) -> String {
    match v {
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else if let Some(f) = n.as_f64() { fmt_fixed_trim(f) }
            else { String::new() }
        }
        Value::String(t) => t.clone(),
        _ => String::new(),
    }
}
fn btn(text: &str, data: &str) -> Value {
    json!({"text": text, "callback_data": data})
}
fn cancel_kb() -> Value { json!([[btn("❌ 取消", "x")]]) }
fn back_kb() -> Value { json!([[btn("⬅️ 返回菜单", "o:menu")]]) }
fn fmt_error(err: &Value) -> String {
    let e = s(err);
    format!("❌ {}", if e.is_empty() { "未知错误" } else { e })
}
fn inst_name(inst: &Value) -> String {
    let n = s(get(inst, "display_name"));
    if !n.is_empty() { return n.to_string(); }
    let n = s(get(inst, "name"));
    if !n.is_empty() { return n.to_string(); }
    "?".to_string()
}
fn inst_id(inst: &Value) -> &str { s(get(inst, "id")) }
fn inst_shape(inst: &Value) -> String {
    let shape = s(get(inst, "shape"));
    shape.strip_prefix("VM.Standard.").unwrap_or(shape).to_string()
}
fn inst_state(inst: &Value) -> String {
    for k in ["state", "lifecycle_state", "lifecycle-state"] {
        let v = s(get(inst, k));
        if !v.is_empty() { return v.to_string(); }
    }
    String::new()
}
fn tail_chars(t: &str, n: usize) -> String {
    let chars: Vec<char> = t.chars().collect();
    let start = chars.len().saturating_sub(n);
    chars[start..].iter().collect()
}
fn head_chars(t: &str, n: usize) -> String { t.chars().take(n).collect() }

fn fraction_str(v: &Value) -> String {
    let mut n: Option<f64> = match v {
        Value::Bool(_) => None,
        Value::Number(num) => num.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    };
    if n.map(|x| !x.is_finite()).unwrap_or(true) { n = Some(0.25); }
    fmt_fixed_trim(n.unwrap())
}

fn build_memhog_command(inp: &Value) -> Value {
    let frac = fraction_str(get(inp, "fraction"));
    let command = format!(
        "nohup python3 -c '\nimport time\n\
         total = int([l for l in open(\"/proc/meminfo\") \
         if l.startswith(\"MemTotal\")][0].split()[1]) * 1024\n\
         size = int(total * {frac})\nbuf = bytearray(size)\n\
         for i in range(0, size, 4096):\n    buf[i] = 1\n\
         time.sleep(1000000000)\n' >{LOG_PATH} 2>&1 & echo $!");
    json!({"ok": true, "command": command, "fraction": frac,
           "log_path": LOG_PATH})
}

fn parse_hog_pid_value(output: &str) -> Option<i64> {
    let whole = output.trim();
    if !whole.is_empty() && whole.bytes().all(|b| b.is_ascii_digit()) {
        return whole.parse::<i64>().ok();
    }
    for line in output.lines().rev() {
        let t = line.trim();
        if !t.is_empty() && t.bytes().all(|b| b.is_ascii_digit()) {
            return t.parse::<i64>().ok();
        }
    }
    None
}
fn parse_hog_pid(inp: &Value) -> Value {
    json!({"ok": true, "pid": parse_hog_pid_value(s(get(inp, "output")))})
}

fn build_kill_command(inp: &Value) -> Value {
    match int_like(get(inp, "pid")) {
        None => json!({"ok": true, "command": "", "pid": null,
                       "error": "invalid pid"}),
        Some(pid) => json!({"ok": true, "pid": pid, "error": null,
            "command": format!(
                "kill {pid} 2>/dev/null && echo KILLED || echo GONE")}),
    }
}

fn parse_kill_output(inp: &Value) -> Value {
    json!({"ok": true, "killed": s(get(inp, "output")).contains("KILLED")})
}

fn build_drop_caches(inp: &Value) -> Value {
    let sudo = truthy(get(inp, "sudo"));
    let command = if sudo {
        "sync; sudo sh -c 'echo 3 > /proc/sys/vm/drop_caches'"
    } else {
        "sync; echo 3 > /proc/sys/vm/drop_caches"
    };
    json!({"ok": true, "command": command, "sudo": sudo})
}

fn load_hogs(inp: &Value) -> Value {
    if truthy(get(inp, "error")) {
        return json!({"ok": true, "records": {}});
    }
    let data = get(inp, "data");
    json!({"ok": true,
           "records": if data.is_object() { data.clone() } else { json!({}) }})
}

fn save_hogs(inp: &Value) -> Value {
    let records = get(inp, "records");
    json!({"ok": true, "calls": ["atomic_write"],
           "records": if records.is_object() { records.clone() }
                      else { json!({}) }})
}

fn record_id(inp: &Value) -> String {
    let id = get(inp, "id");
    let t = s(id);
    if !t.is_empty() { t.to_string() } else { num_str(id) }
}

fn record_hog(inp: &Value) -> Value {
    let mut records = dict(get(inp, "records"));
    let rid = record_id(inp);
    let pid = int_like(get(inp, "pid"));
    if rid.is_empty() || pid.is_none() {
        return json!({"ok": true, "records": records, "saved": false,
                      "calls": []});
    }
    let now = get(inp, "now");
    let started = if now.is_string() {
        s(now).to_string()
    } else {
        num_str(now)
    };
    records.insert(rid, json!({"pid": pid, "host": s(get(inp, "host")),
                               "started": started}));
    json!({"ok": true, "records": records, "saved": true,
           "calls": ["atomic_write"]})
}

fn remove_hog(inp: &Value) -> Value {
    let mut records = dict(get(inp, "records"));
    let rid = record_id(inp);
    if rid.is_empty() || !records.contains_key(&rid) {
        return json!({"ok": true, "records": records, "removed": false,
                      "calls": []});
    }
    records.shift_remove(&rid);
    json!({"ok": true, "records": records, "removed": true,
           "calls": ["atomic_write"]})
}

fn make_target(host: &str, port: &Value, username: &str,
               key_present: bool, source: &str) -> Value {
    let p = int_like(port).filter(|p| *p != 0).unwrap_or(22);
    json!({"host": host, "port": p,
           "username": if username.is_empty() { "root" } else { username },
           "key_present": key_present, "source": source})
}

fn resolve_mem_target(inp: &Value) -> Value {
    let mut ip = s(get(inp, "public_ip"));
    if ip.is_empty() { ip = s(get(inp, "public-ip")); }
    if ip.is_empty() {
        return json!({"ok": true, "target": null,
                      "error": "实例没有公网 IP", "calls": []});
    }
    let hosts = get(inp, "hosts");
    let mut calls: Vec<&str> = Vec::new();
    let host_list = if hosts.is_null() {
        calls.push("load_hosts");
        Vec::new()
    } else {
        list(hosts)
    };
    for h in &host_list {
        let mut hhost = s(get(h, "host"));
        if hhost.is_empty() { hhost = s(get(h, "ip")); }
        if hhost == ip
            && (!s(get(h, "key_path")).is_empty()
                || truthy(get(h, "key_present"))) {
            return json!({"ok": true, "error": null, "calls": calls,
                "target": make_target(ip, get(h, "port"),
                                      s(get(h, "username")), true, "hosts")});
        }
    }
    let d = get(inp, "defaults");
    let mut username = s(get(d, "username"));
    if username.is_empty() { username = s(get(d, "user")); }
    let key_present = !s(get(d, "key_path")).is_empty()
        || truthy(get(d, "key_present"));
    json!({"ok": true, "error": null, "calls": calls,
           "target": make_target(ip, get(d, "port"), username,
                                 key_present, "defaults")})
}

fn timeout_of(inp: &Value) -> i64 {
    int_like(get(inp, "timeout")).filter(|t| *t != 0).unwrap_or(30)
}

fn start_hog(inp: &Value) -> Value {
    let result = get(inp, "result");
    let code = int_like(get(result, "exit_status"))
        .or_else(|| int_like(get(result, "code")))
        .unwrap_or(0);
    let stdout = s(get(result, "stdout"));
    let stderr = s(get(result, "stderr"));
    let timeout = timeout_of(inp);
    if code != 0 {
        let detail = head_chars(format!("{stdout}{stderr}").trim(), 200);
        return json!({"ok": true, "calls": ["run_remote_command"],
            "timeout": timeout, "pid": null,
            "error": if detail.is_empty() {
                format!("远程命令退出码 {code}")
            } else { detail }});
    }
    match parse_hog_pid_value(stdout) {
        None => {
            let detail = head_chars(stdout.trim(), 200);
            json!({"ok": true, "calls": ["run_remote_command"],
                "timeout": timeout, "pid": null,
                "error": if detail.is_empty() {
                    "远程未返回 PID".to_string()
                } else { detail }})
        }
        Some(pid) => json!({"ok": true, "calls": ["run_remote_command"],
            "timeout": timeout, "pid": pid, "error": null}),
    }
}

fn result_output(result: &Value) -> String {
    if let Some(t) = result.as_str() { return t.to_string(); }
    let out = s(get(result, "output"));
    if !out.is_empty() { return out.to_string(); }
    format!("{}{}", s(get(result, "stdout")), s(get(result, "stderr")))
}
fn result_code(result: &Value) -> Option<i64> {
    int_like(get(result, "exit_status"))
        .or_else(|| int_like(get(result, "code")))
}

fn clear_hog(inp: &Value) -> Value {
    let pid = int_like(get(inp, "pid"));
    let sudo = truthy(get(inp, "sudo"));
    let mut calls: Vec<&str> = Vec::new();
    let mut killed: Value = Value::Null;
    let mut kill_command = String::new();
    if let Some(p) = pid {
        kill_command = s(get(&build_kill_command(&json!({"pid": p})),
                             "command")).to_string();
        calls.push("run_kill");
        killed = json!(result_output(get(inp, "kill_result"))
            .contains("KILLED"));
    }
    let drop_command = s(get(&build_drop_caches(&json!({"sudo": sudo})),
                             "command")).to_string();
    calls.push("run_drop_caches");
    let drop_result = get(inp, "drop_result");
    let drop_ok = result_code(drop_result) == Some(0);
    let drop_output = head_chars(result_output(drop_result).trim(), 300);
    json!({"ok": true, "killed": killed, "drop_ok": drop_ok,
           "drop_output": drop_output, "sudo": sudo,
           "timeout": timeout_of(inp), "calls": calls,
           "commands": {"kill": kill_command,
                        "drop_caches": drop_command}})
}

fn mem_pick_keyboard(inp: &Value) -> Value {
    let hogs = dict(get(inp, "hogs"));
    let mut prefix = s(get(inp, "prefix"));
    if prefix.is_empty() { prefix = "mh"; }
    let mut rows: Vec<Value> = Vec::new();
    for (idx, inst) in list(get(inp, "instances")).iter().enumerate() {
        let mut name = s(get(inst, "display_name")).to_string();
        if name.is_empty() { name = s(get(inst, "name")).to_string(); }
        if name.is_empty() {
            let iid = inst_id(inst);
            name = if iid.is_empty() { "?".to_string() }
                   else { tail_chars(iid, 4) };
        }
        let iid = inst_id(inst);
        if !iid.is_empty() && hogs.contains_key(iid) {
            name = format!("🧠 {name}");
        }
        rows.push(json!([btn(&name, &format!("{prefix}:pick:{idx}"))]));
    }
    rows.push(json!([btn("❌ 取消", "x")]));
    json!({"ok": true, "keyboard": rows})
}

fn mem_confirm_keyboard(inp: &Value) -> Value {
    let mut prefix = s(get(inp, "prefix"));
    if prefix.is_empty() { prefix = "mh"; }
    let idx = int_like(get(inp, "idx")).unwrap_or(0);
    let mut text = s(get(inp, "text"));
    if text.is_empty() { text = "✅ 确认执行"; }
    json!({"ok": true, "keyboard": [
        [btn(text, &format!("{prefix}:go:{idx}"))],
        [btn("❌ 取消", "x")]]})
}

fn load_running_instances(inp: &Value) -> Value {
    if truthy(get(inp, "error")) {
        let err = s(get(inp, "error"));
        let err = if err.is_empty() { "未知错误" } else { err };
        return json!({"ok": true, "running": null, "error": err,
                      "text": format!("❌ {err}")});
    }
    let running: Vec<Value> = list(get(inp, "instances")).into_iter()
        .filter(|i| inst_state(i) == "RUNNING").collect();
    json!({"ok": true, "running": running, "error": null, "text": ""})
}

fn mem_lines(running: &[Value], hogs: &Map<String, Value>,
             occupied_word: &str) -> Vec<String> {
    let mut lines = Vec::new();
    for (idx, inst) in running.iter().enumerate() {
        let mut line = format!("{}. {}", idx + 1, inst_name(inst));
        let shape = inst_shape(inst);
        if !shape.is_empty() { line += &format!("（{shape}）"); }
        let iid = inst_id(inst);
        if !iid.is_empty() && hogs.contains_key(iid) {
            line += &format!(" 🧠 {occupied_word}");
        }
        lines.push(line);
    }
    lines
}

fn handle_mem(inp: &Value, balloon: bool) -> Value {
    if truthy(get(inp, "error")) {
        return json!({"ok": true, "calls": [],
                      "text": fmt_error(get(inp, "error")),
                      "keyboard": back_kb(), "store": {}});
    }
    let running = list(get(inp, "running"));
    if running.is_empty() {
        return json!({"ok": true, "calls": [],
                      "text": "没有运行中的实例。",
                      "keyboard": back_kb(), "store": {}});
    }
    let hogs = dict(get(inp, "hogs"));
    let (title, word, note, prefix) = if balloon {
        ("🧠 内存占用（菜单 23）", "已占用",
         "选择实例后将占用其约 25% 内存（常驻进程），可在菜单 24 清除。",
         "mh")
    } else {
        ("🧹 内存清除（菜单 24）", "有占用",
         "选择实例后将杀掉占用进程（如有）并清除系统缓存。", "mc")
    };
    let mut lines = vec![title.to_string(), String::new()];
    lines.extend(mem_lines(&running, &hogs, word));
    lines.push(String::new());
    lines.push(note.to_string());
    let kb = get(&mem_pick_keyboard(&json!({
        "instances": running, "prefix": prefix, "hogs": hogs})),
        "keyboard").clone();
    json!({"ok": true, "calls": ["store_instances"],
           "text": lines.join("\n"), "keyboard": kb,
           "store": {"instances": running}})
}
fn handle_memballoon(inp: &Value) -> Value { handle_mem(inp, true) }
fn handle_memclear(inp: &Value) -> Value { handle_mem(inp, false) }

fn parse_callback(data: &Value) -> (String, Option<i64>) {
    let parts: Vec<&str> = s(data).split(':').collect();
    let action = if parts.len() >= 2 { parts[1].to_string() }
                 else { String::new() };
    let idx = if parts.len() >= 3 {
        int_like(&json!(parts[2]))
    } else { None };
    (action, idx)
}
fn record_pid(record: &Value) -> Option<i64> {
    int_like(get(record, "pid"))
}

fn memballoon_callback(inp: &Value) -> Value {
    let (action, idx) = parse_callback(get(inp, "data"));
    if (action != "pick" && action != "go") || idx.is_none() {
        return json!({"ok": true, "handled": false, "calls": [],
            "text": "❌ 参数错误，请重新打开菜单。",
            "keyboard": cancel_kb()});
    }
    let idx = idx.unwrap();
    let inst = get(inp, "inst");
    if !inst.is_object() {
        return json!({"ok": true, "handled": true, "calls": [],
            "text": "⌛ 实例已过期，请重新打开菜单 23。",
            "keyboard": back_kb()});
    }
    let name = inst_name(inst);
    if action == "go" {
        return json!({"ok": true, "handled": true, "action": "go",
                      "idx": idx, "calls": ["memballoon_go"],
                      "text": "", "keyboard": []});
    }
    let record = get(inp, "record");
    if record.is_object() && !dict(record).is_empty() {
        let mut text = format!("⚠️ {name} 已有内存占用进程");
        if let Some(pid) = record_pid(record) {
            text += &format!("（PID {pid}");
            let started = s(get(record, "started"));
            if !started.is_empty() {
                text += &format!("，{started} 启动");
            }
            text += "）";
        }
        text += "，请先在菜单 24 清除。";
        return json!({"ok": true, "handled": true, "action": "pick",
                      "idx": idx, "calls": [], "text": text,
                      "keyboard": back_kb()});
    }
    let text = format!(
        "🧠 确认在 {name} 上占用约 25% 内存？\n\
         将启动常驻进程，可在菜单 24 清除。");
    let kb = get(&mem_confirm_keyboard(&json!({
        "prefix": "mh", "idx": idx, "text": "✅ 确认占用 25%"})),
        "keyboard").clone();
    json!({"ok": true, "handled": true, "action": "pick", "idx": idx,
           "calls": [], "text": text, "keyboard": kb})
}

fn memclear_callback(inp: &Value) -> Value {
    let (action, idx) = parse_callback(get(inp, "data"));
    if (action != "pick" && action != "go") || idx.is_none() {
        return json!({"ok": true, "handled": false, "calls": [],
            "text": "❌ 参数错误，请重新打开菜单。",
            "keyboard": cancel_kb()});
    }
    let idx = idx.unwrap();
    let inst = get(inp, "inst");
    if !inst.is_object() {
        return json!({"ok": true, "handled": true, "calls": [],
            "text": "⌛ 实例已过期，请重新打开菜单 24。",
            "keyboard": back_kb()});
    }
    let name = inst_name(inst);
    if action == "go" {
        return json!({"ok": true, "handled": true, "action": "go",
                      "idx": idx, "calls": ["memclear_go"],
                      "text": "", "keyboard": []});
    }
    let record = get(inp, "record");
    let text = if record.is_object() && !dict(record).is_empty() {
        let mut text = format!("🧹 确认清除 {name} 的内存占用？");
        if let Some(pid) = record_pid(record) {
            text += &format!("\n占用进程 PID {pid}");
            let started = s(get(record, "started"));
            if !started.is_empty() {
                text += &format!("（{started} 启动）");
            }
            text += " 将被杀掉，并清除系统缓存。";
        }
        text
    } else {
        format!("🧹 {name} 无占用记录，确认只清除系统缓存？")
    };
    let kb = get(&mem_confirm_keyboard(&json!({
        "prefix": "mc", "idx": idx, "text": "✅ 确认清除"})),
        "keyboard").clone();
    json!({"ok": true, "handled": true, "action": "pick", "idx": idx,
           "calls": [], "text": text, "keyboard": kb})
}

fn resolve_error(inp: &Value) -> String {
    let target_err = s(get(get(inp, "target"), "error"));
    if !target_err.is_empty() { return target_err.to_string(); }
    let err = s(get(inp, "error"));
    if !err.is_empty() && s(get(inp, "error_stage")) != "remote" {
        return err.to_string();
    }
    String::new()
}
fn remote_error(inp: &Value) -> String {
    let mut err = s(get(inp, "error"));
    if err.is_empty() { err = s(get(inp, "error_text")); }
    if err.is_empty() { "未知错误".to_string() } else { err.to_string() }
}

fn memballoon_go(inp: &Value) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() {
        return json!({"ok": true, "calls": [],
            "text": "⌛ 实例已过期，请重新打开菜单 23。",
            "keyboard": back_kb(), "pid": null});
    }
    let mut name = s(get(inp, "name")).to_string();
    if name.is_empty() { name = inst_name(inst); }
    let hogs = dict(get(inp, "hogs"));
    let iid = inst_id(inst);
    if !iid.is_empty() && hogs.contains_key(iid) {
        let pid = record_pid(hogs.get(iid).unwrap_or(&Value::Null));
        let mut text = format!("⚠️ {name} 已有内存占用进程");
        if let Some(p) = pid { text += &format!("（PID {p}）"); }
        text += "，请先在菜单 24 清除。";
        return json!({"ok": true, "calls": [], "text": text,
                      "keyboard": back_kb(), "pid": pid});
    }
    let rerr = resolve_error(inp);
    if !rerr.is_empty() {
        return json!({"ok": true, "calls": [],
                      "text": format!("❌ {rerr}"),
                      "keyboard": back_kb(), "pid": null});
    }
    let host = s(get(get(inp, "target"), "host")).to_string();
    let progress = format!("⏳ 正在 {name} 上启动内存占用进程…");
    if s(get(inp, "error_stage")) == "remote" {
        return json!({"ok": true, "calls": ["run_remote_command"],
            "progress_text": progress,
            "text": format!("❌ 远程执行失败：{}", remote_error(inp)),
            "keyboard": back_kb(), "pid": null});
    }
    match int_like(get(inp, "pid")) {
        None => json!({"ok": true, "calls": ["run_remote_command"],
            "progress_text": progress,
            "text": "❌ 远程未返回 PID，占用可能未启动。",
            "keyboard": back_kb(), "pid": null}),
        Some(pid) => json!({"ok": true,
            "calls": ["run_remote_command", "record_hog"],
            "progress_text": progress,
            "text": format!(
                "✅ {name} 已占用约 25% 内存（PID {pid}），\
                 可在菜单 24 清除。"),
            "keyboard": back_kb(), "pid": pid, "host": host}),
    }
}

fn memclear_go(inp: &Value) -> Value {
    let inst = get(inp, "inst");
    if !inst.is_object() {
        return json!({"ok": true, "calls": [],
            "text": "⌛ 实例已过期，请重新打开菜单 24。",
            "keyboard": back_kb(), "pid": null});
    }
    let mut name = s(get(inp, "name")).to_string();
    if name.is_empty() { name = inst_name(inst); }
    let record = get(inp, "record");
    let pid = record_pid(record);
    let rerr = resolve_error(inp);
    if !rerr.is_empty() {
        return json!({"ok": true, "calls": [],
                      "text": format!("❌ {rerr}"),
                      "keyboard": back_kb(), "pid": pid});
    }
    let mut username = s(get(get(inp, "target"), "username"));
    if username.is_empty() { username = "root"; }
    let sudo = username != "root";
    let progress = format!("⏳ 正在清除 {name} 的内存占用…");
    if s(get(inp, "error_stage")) == "remote" {
        return json!({"ok": true, "calls": ["run_remote_command"],
            "progress_text": progress, "sudo": sudo,
            "text": format!("❌ 远程执行失败：{}", remote_error(inp)),
            "keyboard": back_kb(), "pid": pid});
    }
    let result = get(inp, "result");
    let killed = truthy(get(result, "killed"));
    let drop_ok = truthy(get(result, "drop_ok"))
        || truthy(get(result, "drop_success"));
    let mut drop_output = s(get(result, "drop_output"));
    if drop_output.is_empty() { drop_output = s(get(result, "output")); }
    let mut calls: Vec<&str> = vec!["run_remote_command"];
    let has_record = !dict(record).is_empty();
    if has_record { calls.push("remove_hog"); }
    let mut lines = vec![format!("🧹 {name} 内存清除完成：")];
    match pid {
        None => lines.push("无占用记录，未杀进程。".to_string()),
        Some(p) if killed =>
            lines.push(format!("已杀掉占用进程 PID {p}。")),
        Some(p) =>
            lines.push(format!("占用进程 PID {p} 已不存在。")),
    }
    if drop_ok {
        lines.push("系统缓存已清除。".to_string());
    } else {
        lines.push(format!("系统缓存清除失败：{}",
            if drop_output.is_empty() { "未知错误" } else { drop_output }));
    }
    if has_record {
        lines.push(if truthy(get(inp, "removed")) {
            "占用记录已删除。".to_string()
        } else {
            "占用记录未删除。".to_string()
        });
    }
    json!({"ok": true, "calls": calls, "progress_text": progress,
           "sudo": sudo, "text": lines.join("\n"),
           "keyboard": back_kb(), "pid": pid})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "build_memhog_command" => build_memhog_command(inp),
        "parse_hog_pid" => parse_hog_pid(inp),
        "build_kill_command" => build_kill_command(inp),
        "parse_kill_output" => parse_kill_output(inp),
        "build_drop_caches" => build_drop_caches(inp),
        "load_hogs" => load_hogs(inp),
        "save_hogs" => save_hogs(inp),
        "record_hog" => record_hog(inp),
        "remove_hog" => remove_hog(inp),
        "resolve_mem_target" => resolve_mem_target(inp),
        "start_hog" => start_hog(inp),
        "clear_hog" => clear_hog(inp),
        "mem_pick_keyboard" => mem_pick_keyboard(inp),
        "mem_confirm_keyboard" => mem_confirm_keyboard(inp),
        "load_running_instances" => load_running_instances(inp),
        "handle_memballoon" => handle_memballoon(inp),
        "memballoon_callback" => memballoon_callback(inp),
        "memballoon_go" => memballoon_go(inp),
        "handle_memclear" => handle_memclear(inp),
        "memclear_callback" => memclear_callback(inp),
        "memclear_go" => memclear_go(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": msg}}));
    std::process::exit(1);
}

fn main() {
    let mut buf = String::new();
    if std::io::stdin().take(1_048_577).read_to_string(&mut buf).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if buf.len() > 1_048_576 {
        fail("bad_input", "stdin exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { Value::Object(Map::new()) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn memhog_command() {
        let r = build_memhog_command(&json!({}));
        assert!(s(get(&r, "command")).contains("total * 0.25"));
        assert!(s(get(&r, "command")).contains("/tmp/mbot_memhog.log"));
    }
    #[test]
    fn parse_pid_reverse() {
        let r = parse_hog_pid(&json!({"output": "noise\n4242\n"}));
        assert_eq!(get(&r, "pid").as_i64(), Some(4242));
    }
    #[test]
    fn resolve_defaults() {
        let r = resolve_mem_target(&json!({
            "public_ip": "203.0.113.10", "hosts": null, "defaults": {}}));
        assert_eq!(s(get(get(&r, "target"), "username")), "root");
    }
    #[test]
    fn clear_no_pid() {
        let r = clear_hog(&json!({"pid": null, "sudo": true,
            "drop_result": {"exit_status": 0, "stdout": ""}}));
        assert!(get(&r, "killed").is_null());
        assert_eq!(get(&r, "drop_ok").as_bool(), Some(true));
    }
}
