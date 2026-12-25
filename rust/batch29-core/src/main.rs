//! batch29 pure logic: oci/console + console_rescue (VERSION 3.42).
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
        other => other.to_string(),
    }
}
fn s_or_empty(v: &Value) -> String {
    if v.is_null() { String::new() } else { py_str(v) }
}
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}

fn validate_rsa_key(text: &Value) -> Value {
    let s = s_or_empty(text);
    let s = s.trim();
    if s.is_empty() {
        return json!([false, "SSH 公钥为空"]);
    }
    let ktype = s.split_whitespace().next().unwrap_or("");
    if ktype != "ssh-rsa" {
        return json!([false, format!(
            "串行控制台只接受 RSA 密钥（ssh-rsa），当前密钥类型是 {}，OCI 会报 400 Invalid ssh public key type。请用 ssh-keygen -t rsa 生成一把 RSA 密钥再试。",
            ktype)]);
    }
    json!([true, s])
}

fn resolve_key_path(explicit: &Value, env_value: &Value, home: &Value,
                    exists: &Value) -> Value {
    let path = if truthy(explicit) { explicit.clone() }
        else if truthy(env_value) { env_value.clone() }
        else { json!(format!("{}/.ssh/id_rsa.pub", py_str(home))) };
    if !truthy(exists) {
        return json!([false, format!(
            "串行控制台需要 RSA 公钥文件，未找到：{}。请设环境变量 MBOT_CONSOLE_SSH_KEY_FILE 指向一把 RSA 公钥（ssh-keygen -t rsa 生成，ed25519 会被 OCI 拒绝）。",
            py_str(&path))]);
    }
    json!([true, path])
}

fn simplify(created: &Value, detail: &Value, fields: &[&str]) -> Value {
    let mut merged = Map::new();
    if let Some(o) = created.as_object() {
        for (k, v) in o { merged.insert(k.clone(), v.clone()); }
    }
    if let Some(o) = detail.as_object() {
        for (k, v) in o {
            if !v.is_null() { merged.insert(k.clone(), v.clone()); }
        }
    }
    let mut out = Map::new();
    for f in fields {
        out.insert(f.to_string(),
                   merged.get(*f).cloned().unwrap_or(Value::Null));
    }
    Value::Object(out)
}

const CREATE_FIELDS: [&str; 5] = ["id", "connection-string", "fingerprint",
    "service-host-key-fingerprint", "lifecycle-state"];
const LIST_FIELDS: [&str; 5] = ["id", "instance-id", "connection-string",
    "lifecycle-state", "time-created"];
const STEP_IDS: [&str; 8] = ["preflight", "create_console", "reboot",
    "intercept_uefi", "enter_efi_shell", "config_network",
    "download_netboot", "boot_single_user"];

fn rescue_step_defs() -> Value {
    Value::Array(STEP_IDS.iter().map(|s| json!({
        "id": s,
        "requires_confirm": matches!(*s, "reboot" | "boot_single_user"),
        "manual": matches!(*s, "enter_efi_shell" | "boot_single_user"),
    })).collect())
}

fn rescue_step_title(step: &Value, lang: &Value) -> Value {
    let step_s = step.as_str().unwrap_or("");
    let en = lang.as_str() == Some("en");
    let title = match (step_s, en) {
        ("preflight", false) => "前置检查",
        ("preflight", true) => "Pre-checks",
        ("create_console", false) => "创建串行控制台连接并接入终端",
        ("create_console", true) => "Create console connection and attach",
        ("reboot", false) => "重启实例",
        ("reboot", true) => "Reboot instance",
        ("intercept_uefi", false) => "拦截 UEFI（抢按 ESC）",
        ("intercept_uefi", true) => "Intercept UEFI (press ESC)",
        ("enter_efi_shell", false) => "进入 EFI Shell",
        ("enter_efi_shell", true) => "Enter the EFI Shell",
        ("config_network", false) => "EFI Shell 配网（DHCP + 测通）",
        ("config_network", true) => "Configure network in EFI Shell",
        ("download_netboot", false) => "下载并启动 netboot.xyz",
        ("download_netboot", true) => "Download and boot netboot.xyz",
        ("boot_single_user", false) => "改 GRUB 进单用户模式",
        ("boot_single_user", true) => "Edit GRUB to boot single-user",
        _ => return step.clone(),
    };
    json!(title)
}

fn marker_match(kind: &Value, text: &Value) -> Value {
    let markers: &[&str] = match kind.as_str().unwrap_or("") {
        "boot" => &["Press ESC", "Press Esc", "Boot Manager",
                    "UEFI Interactive Shell", "EFI Shell", "Shell>",
                    "Boot Option", "Entering Setup"],
        "efi" => &["Shell>"],
        "ping" => &["bytes from", "Reply from", "0% packet loss", "0% loss"],
        "netboot" => &["netboot.xyz", "Netboot", "iPXE"],
        _ => return json!(false),
    };
    let t = s_or_empty(text);
    json!(markers.iter().any(|m| t.contains(m)))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "validate_rsa_key" => validate_rsa_key(&field(inp, "text")),
        "resolve_key_path" => resolve_key_path(
            &field(inp, "explicit"), &field(inp, "env_value"),
            &field(inp, "home"), &field(inp, "exists")),
        "simplify_console_create" => simplify(
            &field(inp, "created"), &field(inp, "detail"), &CREATE_FIELDS),
        "simplify_console_list" => {
            let items = field(inp, "items");
            let arr = items.as_array().cloned().unwrap_or_default();
            Value::Array(arr.iter()
                .map(|i| simplify(i, &Value::Null, &LIST_FIELDS)).collect())
        }
        "rescue_step_defs" => rescue_step_defs(),
        "rescue_step_title" => rescue_step_title(
            &field(inp, "step"), &field(inp, "lang")),
        "marker_match" => marker_match(
            &field(inp, "kind"), &field(inp, "text")),
        "rescue_timeouts" => json!({"intercept": 120, "efi_shell": 600,
            "network": 120, "netboot": 300, "manual": 1800,
            "reboot_wait": 2}),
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
                (1, json!({"ok": false, "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false, "error": {"code": "bad_input"}}))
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
    fn rsa_key() {
        assert_eq!(validate_rsa_key(&json!("ssh-rsa AAAA"))[0], json!(true));
        assert_eq!(validate_rsa_key(&json!("ssh-ed25519 AAAA"))[0], json!(false));
        assert_eq!(validate_rsa_key(&json!(""))[1], json!("SSH 公钥为空"));
    }
    #[test]
    fn key_path() {
        assert_eq!(resolve_key_path(&Value::Null, &Value::Null,
            &json!("/home/fake"), &json!(true))[1],
            json!("/home/fake/.ssh/id_rsa.pub"));
        assert_eq!(resolve_key_path(&json!("/x"), &Value::Null,
            &json!("/h"), &json!(false))[0], json!(false));
    }
    #[test]
    fn steps_and_titles() {
        let defs = rescue_step_defs();
        assert_eq!(defs.as_array().unwrap().len(), 8);
        assert_eq!(defs[2]["requires_confirm"], json!(true));
        assert_eq!(defs[4]["manual"], json!(true));
        assert_eq!(rescue_step_title(&json!("reboot"), &json!("en")),
                   json!("Reboot instance"));
        assert_eq!(rescue_step_title(&json!("nope"), &json!("zh")),
                   json!("nope"));
    }
    #[test]
    fn markers() {
        assert_eq!(marker_match(&json!("efi"), &json!("Shell> ls")),
                   json!(true));
        assert_eq!(marker_match(&json!("efi"), &json!("EFI Shell")),
                   json!(false));
        assert_eq!(marker_match(&json!("ping"), &json!("0% loss")),
                   json!(true));
    }
}
