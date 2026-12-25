//! batch33 pure logic: oci/boot_swap (VERSION 3.42).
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
fn items_of(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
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
        Value::Array(a) => format!("[{}]",
            a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, v)| format!("{}: {}", py_repr(&json!(k)), py_repr(v)))
                .collect::<Vec<_>>().join(", ")),
        _ => py_str(v),
    }
}
/// Numeric value: (f64, is_int). Non-numeric counts as 0 (int).
fn num(v: &Value) -> (f64, bool) {
    match v {
        Value::Bool(b) => (if *b { 1.0 } else { 0.0 }, true),
        Value::Number(n) => {
            if n.as_i64().is_some() || n.as_u64().is_some() {
                (n.as_f64().unwrap_or(0.0), true)
            } else {
                (n.as_f64().unwrap_or(0.0), false)
            }
        }
        _ => (0.0, true),
    }
}
fn num_value(x: f64, is_int: bool) -> Value {
    if is_int { json!(x as i64) } else { json!(x) }
}
fn num_str(x: f64, is_int: bool) -> String {
    if is_int { format!("{}", x as i64) }
    else if x == x.trunc() && x.abs() < 1e16 { format!("{:.1}", x) }
    else { format!("{}", x) }
}
fn tail4(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(4);
    chars[start..].iter().collect()
}

fn pick_attachment(instance_id: &Value, attachments: &Value) -> Value {
    let mine: Vec<Value> = items_of(attachments).into_iter()
        .filter(|a| &field(a, "instance-id") == instance_id).collect();
    for want in ["ATTACHED", "ATTACHING"] {
        for a in &mine {
            if field(a, "lifecycle-state").as_str() == Some(want) {
                return a.clone();
            }
        }
    }
    Value::Null
}
fn check_space(used: &Value, needed: &Value) -> Value {
    let (u, ui) = num(used);
    let (n, _) = num(needed);
    let remaining = 200.0 - u;
    json!([remaining >= n, num_value(remaining, ui)])
}
fn wait_state_decision(state: &Value, targets: &Value,
                       elapsed: &Value, timeout: &Value) -> Value {
    let list: Vec<Value> = match targets {
        Value::String(_) => vec![targets.clone()],
        Value::Array(a) => a.clone(),
        _ => vec![],
    };
    if list.contains(state) {
        return json!(["done", state]);
    }
    if num(elapsed).0 >= num(timeout).0 {
        let mut names: Vec<String> = list.iter().map(py_str).collect();
        names.sort();
        let ordered = Value::Array(names.into_iter().map(Value::String).collect());
        return json!([false, format!(
            "等待实例进入 {} 超时（{} 秒），当前状态：{}",
            py_repr(&ordered), py_str(timeout), py_str(state))]);
    }
    json!(["wait", state])
}
fn wait_attachment_decision(attachment: &Value, boot_id: &Value,
                            elapsed: &Value, timeout: &Value) -> Value {
    if attachment.is_object()
        && &field(attachment, "boot-volume-id") == boot_id
        && field(attachment, "lifecycle-state").as_str() == Some("ATTACHED") {
        return json!(["done", attachment]);
    }
    if num(elapsed).0 >= num(timeout).0 {
        return json!([false, format!(
            "等待实例挂上启动盘 …{} 超时（{} 秒）",
            tail4(&py_str(boot_id)), py_str(timeout))]);
    }
    json!(["wait", attachment])
}
fn replace_failed_message(exc: &Value, attached: &Value, old: &Value,
                          new: &Value, state: &Value, was: &Value,
                          cleanup_ok: &Value) -> Value {
    let exc = py_str(exc);
    if attached == new {
        return json!([false, format!(
            "替换启动盘失败：{}。新盘已经挂上，实例状态未知，请在控制台检查后再操作。",
            exc), false]);
    }
    let note = if truthy(cleanup_ok) { "" } else {
        "新建的启动盘（未挂载）删除失败，请手动删除以释放额度。"
    };
    let prior = if truthy(was) { "RUNNING" } else { "STOPPED" };
    if attached == old && state.as_str() == Some(prior) {
        return json!([false, format!(
            "替换启动盘失败：{}。OCI 已自动回滚：实例恢复{}，旧盘仍在使用。{}",
            exc, prior, note), true]);
    }
    let shown = if truthy(state) { py_str(state) } else { "未知".into() };
    json!([false, format!(
        "替换启动盘失败：{}。回滚状态不明（实例当前状态：{}），请在控制台手动处理。{}",
        exc, shown, note), false])
}
fn precheck_restore(backup: &Value, backup_id: &Value, detail: &Value,
                    instance_id: &Value, attachment: &Value,
                    used_gb: &Value) -> Value {
    let bstate = field(backup, "lifecycle-state");
    if bstate.as_str() != Some("AVAILABLE") {
        let bname = field(backup, "display-name");
        let shown_name = if truthy(&bname) { py_str(&bname) }
                         else { py_str(backup_id) };
        let shown_state = if truthy(&bstate) { py_str(&bstate) }
                          else { "未知".into() };
        return json!([false, format!(
            "备份「{}」当前状态是 {}，只有 AVAILABLE 状态的备份才能恢复。",
            shown_name, shown_state)]);
    }
    let dstate = field(detail, "lifecycle-state");
    if !matches!(dstate.as_str(), Some("RUNNING") | Some("STOPPED")) {
        let shown = if truthy(&dstate) { py_str(&dstate) }
                    else { "未知".into() };
        return json!([false, format!(
            "实例当前状态是 {}，只有运行中或已停止的实例才能恢复引导卷。",
            shown)]);
    }
    if attachment.is_null() {
        return json!([false, "找不到该实例当前挂载的启动盘，无法换盘。"]);
    }
    let raw_size = field(backup, "size-in-gbs");
    let (size, size_int) = if truthy(&raw_size) { num(&raw_size) }
                           else { (0.0, true) };
    let (used, used_int) = num(used_gb);
    let remaining = 200.0 - used;
    if remaining < size {
        return json!([false, format!(
            "启动盘额度不足：还剩 {}GB，新盘需要 {}GB。请先删除不用的启动盘再恢复。",
            num_str(remaining, used_int), num_str(size, size_int))]);
    }
    let dname = field(detail, "display-name");
    let name = if truthy(&dname) { py_str(&dname) }
               else { tail4(&py_str(instance_id)) };
    let dad = field(detail, "availability-domain");
    let ad = if truthy(&dad) { dad } else { field(backup, "availability-domain") };
    let mut m = Map::new();
    m.insert("was_running".into(),
             json!(dstate.as_str() == Some("RUNNING")));
    m.insert("ad".into(), ad);
    m.insert("name".into(), json!(name));
    m.insert("old_volume_id".into(), field(attachment, "boot-volume-id"));
    m.insert("size_gb".into(), num_value(size, size_int));
    m.insert("volume_name".into(),
             json!(format!("{}-restored-boot-volume", name)));
    json!([true, Value::Object(m)])
}
fn state_timeout_message(was: &Value) -> Value {
    let target = if truthy(was) { "RUNNING" } else { "STOPPED" };
    json!([false, format!(
        "新启动盘已挂上，但实例 600 秒未回到{} 状态，请在控制台检查。",
        target)])
}
fn swap_constants() -> Value {
    json!({"detach": 300, "attach": 300, "replace": 900, "state": 600,
           "poll": 10, "suffix": "-restored-boot-volume"})
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "pick_attachment" => pick_attachment(&f("instance_id"), &f("attachments")),
        "check_space" => check_space(&f("used"), &f("needed")),
        "wait_state_decision" => wait_state_decision(
            &f("state"), &f("targets"), &f("elapsed"), &f("timeout")),
        "wait_attachment_decision" => wait_attachment_decision(
            &f("attachment"), &f("boot_id"), &f("elapsed"), &f("timeout")),
        "replace_failed_message" => replace_failed_message(
            &f("exc"), &f("attached_id"), &f("old_id"), &f("new_id"),
            &f("state"), &f("was_running"), &f("cleanup_ok")),
        "precheck_restore" => precheck_restore(
            &f("backup"), &f("backup_id"), &f("detail"), &f("instance_id"),
            &f("attachment"), &f("used_gb")),
        "state_timeout_message" => state_timeout_message(&f("was_running")),
        "swap_constants" => swap_constants(),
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
    fn pick_prefers_attached() {
        let atts = json!([
            {"instance-id": "i1", "lifecycle-state": "ATTACHING", "id": "a1"},
            {"instance-id": "i1", "lifecycle-state": "ATTACHED", "id": "a2"},
            {"instance-id": "i2", "lifecycle-state": "ATTACHED", "id": "a3"}]);
        assert_eq!(pick_attachment(&json!("i1"), &atts)["id"], json!("a2"));
        assert_eq!(pick_attachment(&json!("i9"), &atts), Value::Null);
    }
    #[test]
    fn space_and_waits() {
        assert_eq!(check_space(&json!(150), &json!(50)), json!([true, 50]));
        assert_eq!(check_space(&json!(151), &json!(50)), json!([false, 49]));
        assert_eq!(wait_state_decision(&json!("RUNNING"), &json!("RUNNING"),
                                       &json!(0), &json!(600))[0],
                   json!("done"));
        let t = wait_state_decision(&json!("STOPPING"),
                                    &json!(["STOPPED", "RUNNING"]),
                                    &json!(600), &json!(600));
        assert!(t[1].as_str().unwrap().contains("['RUNNING', 'STOPPED']"));
        let a = wait_attachment_decision(&Value::Null, &json!("vol-1234"),
                                         &json!(300), &json!(300));
        assert!(a[1].as_str().unwrap().contains("…1234 超时"));
    }
    #[test]
    fn replace_branches() {
        let r = replace_failed_message(&json!("boom"), &json!("new"),
            &json!("old"), &json!("new"), &json!("RUNNING"),
            &json!(true), &json!(false));
        assert_eq!(r[2], json!(false));
        assert!(r[1].as_str().unwrap().contains("新盘已经挂上"));
        let r2 = replace_failed_message(&json!("boom"), &json!("old"),
            &json!("old"), &json!("new"), &json!("STOPPED"),
            &json!(false), &json!(false));
        assert_eq!(r2[2], json!(true));
        assert!(r2[1].as_str().unwrap().contains("删除失败"));
        let r3 = replace_failed_message(&json!("boom"), &json!(null),
            &json!("old"), &json!("new"), &json!(null),
            &json!(true), &json!(true));
        assert!(r3[1].as_str().unwrap().contains("当前状态：未知"));
    }
    #[test]
    fn precheck_and_constants() {
        let backup = json!({"display-name": "bk", "lifecycle-state": "AVAILABLE",
                            "size-in-gbs": 50, "availability-domain": "AD-1"});
        let detail = json!({"display-name": "inst-a", "lifecycle-state": "RUNNING",
                            "availability-domain": "AD-2"});
        let att = json!({"boot-volume-id": "vol-old"});
        let ok = precheck_restore(&backup, &json!("bk-1"), &detail,
                                  &json!("inst-9999"), &att, &json!(100));
        assert_eq!(ok[0], json!(true));
        assert_eq!(ok[1]["volume_name"], json!("inst-a-restored-boot-volume"));
        assert_eq!(ok[1]["ad"], json!("AD-2"));
        let no = precheck_restore(&backup, &json!("bk-1"), &detail,
                                  &json!("inst-9999"), &att, &json!(160));
        assert!(no[1].as_str().unwrap().contains("还剩 40GB"));
        assert_eq!(swap_constants()["replace"], json!(900));
        assert!(state_timeout_message(&json!(false))[1].as_str().unwrap()
                .contains("STOPPED"));
    }
}
