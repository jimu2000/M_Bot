//! batch35 pure logic: oci/rescue decisions (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Value};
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
/// Python repr() approximation (for str() of list/dict).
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
/// str(v or "") approximation.
fn str_or_empty(v: &Value) -> String {
    if truthy(v) { py_str(v) } else { String::new() }
}

/// Numeric value preserving int/float; bool counts 1/0, else 0.
#[derive(Clone, Copy)]
enum Num { Int(i64), Float(f64) }
fn num(v: &Value) -> Num {
    match v {
        Value::Bool(b) => Num::Int(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Num::Int(i) }
            else if let Some(u) = n.as_u64() {
                if u <= i64::MAX as u64 { Num::Int(u as i64) }
                else { Num::Float(u as f64) }
            } else { Num::Float(n.as_f64().unwrap_or(0.0)) }
        }
        _ => Num::Int(0),
    }
}
impl Num {
    fn as_f64(self) -> f64 {
        match self { Num::Int(i) => i as f64, Num::Float(f) => f }
    }
    fn to_value(self) -> Value {
        match self {
            Num::Int(i) => json!(i),
            Num::Float(f) => json!(f),
        }
    }
    fn add(self, other: Num) -> Num {
        match (self, other) {
            (Num::Int(a), Num::Int(b)) => Num::Int(a + b),
            (a, b) => Num::Float(a.as_f64() + b.as_f64()),
        }
    }
}

fn valid_ipv4(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 { return false; }
    parts.iter().all(|p| {
        !p.is_empty() && p.len() <= 3
            && p.bytes().all(|b| b.is_ascii_digit())
            && !(p.len() > 1 && p.starts_with('0'))
            && p.parse::<u32>().map_or(false, |n| n <= 255)
    })
}
fn valid_ipv6(s: &str) -> bool {
    // Optional zone id: split at first '%', zone must be nonempty
    // (Python ipaddress scope_id approximation).
    let addr = match s.find('%') {
        Some(i) => {
            if i + 1 >= s.len() { return false; }
            &s[..i]
        }
        None => s,
    };
    if addr.is_empty() { return false; }
    let (head, tail, compressed) = match addr.find("::") {
        Some(i) => {
            if addr[i + 2..].contains("::") { return false; }
            (&addr[..i], &addr[i + 2..], true)
        }
        None => (addr, "", false),
    };
    let mut groups = 0usize;
    let mut parts: Vec<&str> = Vec::new();
    if !head.is_empty() { parts.extend(head.split(':')); }
    if compressed && !tail.is_empty() { parts.extend(tail.split(':')); }
    for (idx, p) in parts.iter().enumerate() {
        if p.contains('.') {
            // Embedded IPv4 only as the final component, counts as 2 groups.
            if idx != parts.len() - 1 || !valid_ipv4(p) { return false; }
            groups += 2;
        } else {
            if p.is_empty() || p.len() > 4
                || !p.bytes().all(|b| b.is_ascii_hexdigit()) {
                return false;
            }
            groups += 1;
        }
    }
    if compressed { groups < 8 } else { groups == 8 }
}
fn parse_tftp_node(raw: &Value) -> Value {
    let s = str_or_empty(raw).trim().to_string();
    if s.is_empty() { return Value::Null; }
    let ok = if s.contains(':') { valid_ipv6(&s) } else { valid_ipv4(&s) };
    if ok { json!(s) } else { Value::Null }
}

fn volume_quota(used: &Value, needed: &Value) -> Value {
    let (used, needed) = (num(used), num(needed));
    let remaining = Num::Int(200).add(match used {
        Num::Int(i) => Num::Int(-i),
        Num::Float(f) => Num::Float(-f),
    });
    json!({"ok": remaining.as_f64() >= needed.as_f64(),
           "used_gb": used.to_value(),
           "remaining_gb": remaining.to_value(),
           "needed_gb": needed.to_value()})
}

fn backups_by_source(backups: &Value, volume_id: &Value) -> Vec<Value> {
    items_of(backups).into_iter()
        .filter(|b| &field(b, "boot-volume-id") == volume_id)
        .collect()
}
fn delete_safety(backups: &Value, volume_id: &Value) -> Value {
    let src = backups_by_source(backups, volume_id);
    let warning = if src.is_empty() {
        String::new()
    } else {
        let names: Vec<String> = src.iter().map(|b| {
            let name = field(b, "display-name");
            let id = field(b, "id");
            if truthy(&name) { py_str(&name) }
            else if truthy(&id) { py_str(&id) }
            else { String::new() }
        }).collect();
        format!("该启动盘是 {} 个备份的源盘（{}）。删除后源盘数据永久丢失，\
                 这些备份本身仍可用于安全恢复或从备份新建实例，\
                 但无法再从源盘增量备份。",
                src.len(), names.join("、"))
    };
    json!({"is_backup_source": !src.is_empty(),
           "backups": src, "warning": warning})
}
fn delete_guard(confirm: &Value, allow_source: &Value,
                is_source: &Value, warning: &Value) -> Value {
    if !truthy(confirm) {
        return json!([false, "删除启动盘需要确认：请传 confirm=true"]);
    }
    if truthy(is_source) && !truthy(allow_source) {
        return json!([false, format!(
            "已拦截：{}确认要删请显式传 allow_backup_source=true。",
            py_str(warning))]);
    }
    json!([true, {"deleted": true,
                  "was_backup_source": truthy(is_source)}])
}

fn is_orphan_volume(detail: &Value, attached_ids: &Value) -> Value {
    let vid = field(detail, "id");
    if !truthy(&vid) || items_of(attached_ids).contains(&vid) {
        return json!(false);
    }
    let sd = field(detail, "source-details");
    json!(field(&sd, "type") == json!("bootVolumeBackup"))
}
fn orphan_total_gb(orphans: &Value) -> Value {
    let mut total = Num::Int(0);
    for o in items_of(orphans) {
        total = total.add(num(&field(&o, "size-in-gbs")));
    }
    total.to_value()
}

fn infer_arch(arch: &Value, shape: &Value) -> Option<&'static str> {
    let a = str_or_empty(arch).trim().to_lowercase();
    match a.as_str() {
        "amd" | "x86_64" | "x86-64" | "amd64" => return Some("amd"),
        "arm" | "arm64" | "aarch64" => return Some("arm"),
        _ => {}
    }
    let s = str_or_empty(shape);
    let s = s.trim();
    if s.contains("A1") { return Some("arm"); }
    if s.starts_with("VM.Standard.E") { return Some("amd"); }
    None
}
fn efi_commands(arch: &Value, shape: &Value, tftp_server: &Value) -> Value {
    let mut cmds: Vec<Value> = ["FS0:", "ls", "ifconfig -s eth0 dhcp",
                                "ping 8.8.8.8"]
        .iter().map(|c| json!(c)).collect();
    let files: Vec<&str> = match infer_arch(arch, shape) {
        Some("amd") => vec!["netboot.xyz.efi"],
        Some(_) => vec!["netboot.xyz-arm64.efi"],
        None => vec!["netboot.xyz.efi", "netboot.xyz-arm64.efi"],
    };
    let server = if truthy(tftp_server) {
        py_str(tftp_server)
    } else {
        "<TFTP节点IP>".to_string()
    };
    for f in files {
        cmds.push(json!(format!("tftp {} {}", server, f)));
        cmds.push(json!(f));
    }
    Value::Array(cmds)
}

const COST_NOTE: &str = "代价：新实例有新的 OCID 与新的公网 IP（旧 IP 不继承），\
                         旧实例无法复活，终止旧实例前请确认数据已迁移。";
fn diskless_plan(detail: &Value, instance_id: &Value,
                 has_boot: &Value, backups: &Value) -> Value {
    let display = field(detail, "display-name");
    let name = if truthy(&display) { display } else { instance_id.clone() };
    let name_str = py_str(&name);
    let avail: Vec<Value> = items_of(backups).into_iter()
        .filter(|b| field(b, "lifecycle-state") == json!("AVAILABLE"))
        .collect();
    let (can, message) = if truthy(has_boot) {
        (false, format!("实例「{}」当前挂着启动盘，不需要无盘救机。\
                         系统砖了请走 Netboot 向导；要恢复系统请走安全恢复。",
                        name_str))
    } else if avail.is_empty() {
        (false, format!("实例「{}」没有挂载启动盘，且当前没有任何可用备份，\
                         无法凭空恢复。只能新建实例重装系统（数据无法找回）。\
                         以后请先给启动盘建备份。", name_str))
    } else {
        (true, format!("实例「{}」没有挂载启动盘，原实例无法原地救回。\
                        可从以下 {} 个可用备份新建一台实例\
                        （恢复成盘 → launch 新实例，复用原 SSH 密钥）。",
                       name_str, avail.len()))
    };
    json!({"instance_id": instance_id, "instance_name": name,
           "instance_state": field(detail, "lifecycle-state"),
           "has_boot_volume": truthy(has_boot), "backups": avail,
           "can_rebuild": can, "message": message,
           "cost_note": COST_NOTE})
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    Some(match op {
        "parse_tftp_node" => parse_tftp_node(&f("raw")),
        "volume_quota" => volume_quota(&f("used"), &f("needed")),
        "backups_by_source" => Value::Array(
            backups_by_source(&f("backups"), &f("volume_id"))),
        "delete_safety" => delete_safety(&f("backups"), &f("volume_id")),
        "delete_guard" => delete_guard(&f("confirm"), &f("allow_source"),
                                       &f("is_source"), &f("warning")),
        "is_orphan_volume" => is_orphan_volume(&f("detail"),
                                               &f("attached_ids")),
        "orphan_total_gb" => orphan_total_gb(&f("orphans")),
        "infer_arch" => match infer_arch(&f("arch"), &f("shape")) {
            Some(a) => json!(a),
            None => Value::Null,
        },
        "efi_commands" => efi_commands(&f("arch"), &f("shape"),
                                       &f("tftp_server")),
        "diskless_plan" => diskless_plan(&f("detail"), &f("instance_id"),
                                         &f("has_boot"), &f("backups")),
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
    fn tftp_node() {
        assert_eq!(parse_tftp_node(&json!(" 203.0.113.7 ")),
                   json!("203.0.113.7"));
        assert_eq!(parse_tftp_node(&json!("2001:db8::1")),
                   json!("2001:db8::1"));
        assert_eq!(parse_tftp_node(&json!("::ffff:203.0.113.1")),
                   json!("::ffff:203.0.113.1"));
        assert_eq!(parse_tftp_node(&json!("fe80::1%eth0")),
                   json!("fe80::1%eth0"));
        assert_eq!(parse_tftp_node(&json!("010.0.0.1")), Value::Null);
        assert_eq!(parse_tftp_node(&json!("203.0.113.256")), Value::Null);
        assert_eq!(parse_tftp_node(&json!("1::2::3")), Value::Null);
        assert_eq!(parse_tftp_node(&json!("")), Value::Null);
        assert_eq!(parse_tftp_node(&Value::Null), Value::Null);
    }
    #[test]
    fn quota_and_safety() {
        let q = volume_quota(&json!(141), &json!(59));
        assert_eq!(q["ok"], json!(true));
        assert_eq!(q["remaining_gb"], json!(59));
        assert_eq!(volume_quota(&json!(141), &json!(60))["ok"],
                   json!(false));
        let backups = json!([
            {"id": "bk-1", "display-name": "备份甲",
             "boot-volume-id": "vol-1"},
            {"id": "bk-2", "boot-volume-id": "vol-1"},
            {"id": "bk-3", "display-name": "备份丙",
             "boot-volume-id": "vol-2"}]);
        let s = delete_safety(&backups, &json!("vol-1"));
        assert_eq!(s["is_backup_source"], json!(true));
        assert_eq!(s["backups"].as_array().unwrap().len(), 2);
        assert!(s["warning"].as_str().unwrap()
                    .contains("2 个备份的源盘（备份甲、bk-2）"));
        let s2 = delete_safety(&backups, &json!("vol-9"));
        assert_eq!(s2["warning"], json!(""));
        assert_eq!(delete_guard(&json!(false), &json!(true),
                                &json!(false), &json!(""))[0],
                   json!(false));
        assert_eq!(delete_guard(&json!(true), &json!(false),
                                &json!(true), &json!("W"))[1],
                   json!("已拦截：W确认要删请显式传 allow_backup_source=true。"));
        assert_eq!(delete_guard(&json!(true), &json!(true),
                                &json!(true), &json!("W"))[1]["deleted"],
                   json!(true));
    }
    #[test]
    fn orphan_and_arch() {
        let detail = json!({"id": "vol-1",
                            "source-details": {"type": "bootVolumeBackup"}});
        assert_eq!(is_orphan_volume(&detail, &json!(["vol-2"])),
                   json!(true));
        assert_eq!(is_orphan_volume(&detail, &json!(["vol-1"])),
                   json!(false));
        assert_eq!(is_orphan_volume(
            &json!({"id": "vol-1",
                    "source-details": {"type": "image"}}), &json!([])),
            json!(false));
        assert_eq!(orphan_total_gb(&json!([{"size-in-gbs": 47},
                                           {"size-in-gbs": 50}, {}])),
                   json!(97));
        assert_eq!(orphan_total_gb(&Value::Null), json!(0));
        assert_eq!(infer_arch(&json!(" AMD64 "), &Value::Null),
                   Some("amd"));
        assert_eq!(infer_arch(&json!(""), &json!("VM.Standard.A1.Flex")),
                   Some("arm"));
        assert_eq!(infer_arch(&Value::Null,
                              &json!("VM.Standard.E2.1.Micro")),
                   Some("amd"));
        assert_eq!(infer_arch(&json!("sparc"), &json!("VM.Custom")),
                   None);
    }
    #[test]
    fn efi_and_diskless() {
        let cmds = efi_commands(&json!("arm64"), &Value::Null,
                                &json!("203.0.113.7"));
        assert_eq!(cmds.as_array().unwrap().len(), 6);
        assert_eq!(cmds[4], json!("tftp 203.0.113.7 netboot.xyz-arm64.efi"));
        let unknown = efi_commands(&Value::Null, &Value::Null, &Value::Null);
        assert_eq!(unknown.as_array().unwrap().len(), 8);
        assert_eq!(unknown[4],
                   json!("tftp <TFTP节点IP> netboot.xyz.efi"));
        assert_eq!(unknown[6],
                   json!("tftp <TFTP节点IP> netboot.xyz-arm64.efi"));
        let plan = diskless_plan(
            &json!({"display-name": "inst-a",
                    "lifecycle-state": "STOPPED"}),
            &json!("inst-1"), &json!(false),
            &json!([{"id": "bk-1", "lifecycle-state": "AVAILABLE"},
                    {"id": "bk-2", "lifecycle-state": "CREATING"}]));
        assert_eq!(plan["can_rebuild"], json!(true));
        assert_eq!(plan["backups"].as_array().unwrap().len(), 1);
        assert!(plan["message"].as_str().unwrap()
                    .contains("可从以下 1 个可用备份"));
        let has = diskless_plan(&json!({}), &json!("inst-1"),
                                &json!(true), &json!([]));
        assert_eq!(has["can_rebuild"], json!(false));
        assert_eq!(has["instance_name"], json!("inst-1"));
    }
}
