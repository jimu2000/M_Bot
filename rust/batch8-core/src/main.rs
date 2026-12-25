//! M.Bot batch8 pure logic: rescue text formatting (VERSION 3.42 mirror).
//! stdin one JSON envelope {schema_version:1, op, input}; stdout one JSON.
//! No network/file/env/time. Errors: nonzero exit, ok=false.
use serde_json::{json, Map, Value};
use std::io::Read;

fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn arr(v: Option<&Value>) -> Vec<Value> {
    match v {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
/// Python str() approximation for scalars.
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::Bool(b)) => if *b { "True" } else { "False" }.into(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Number(n)) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else if let Some(f) = n.as_f64() {
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{f:.1}")
                } else {
                    let t = format!("{f}");
                    t
                }
            } else {
                n.to_string()
            }
        }
        Some(other) => other.to_string(),
    }
}
fn get<'a>(m: &'a Map<String, Value>, k: &str) -> Option<&'a Value> {
    m.get(k)
}
fn orphan_line(i: usize, item: &Value) -> String {
    let m = obj(item);
    let name = if truthy(get(&m, "display-name")) {
        s(get(&m, "display-name"))
    } else if truthy(get(&m, "id")) {
        s(get(&m, "id"))
    } else {
        "?".into()
    };
    format!("{i}. {name}（{} GB）", s(get(&m, "size-in-gbs")))
}

fn preflight(result: &Value) -> String {
    let r = obj(result);
    let facts = obj(r.get("facts").unwrap_or(&Value::Null));
    let mut lines = vec![
        format!(
            "🔍 前置检查：{}",
            if truthy(get(&r, "can_do")) { "✅ 可以做" } else { "⛔ 不能做" }
        ),
        String::new(),
    ];
    for x in arr(get(&r, "blockers")) {
        lines.push(format!("⛔ {}", s(Some(&x))));
    }
    for x in arr(get(&r, "warnings")) {
        lines.push(format!("⚠️ {}", s(Some(&x))));
    }
    let state = if truthy(get(&facts, "instance_state")) {
        s(get(&facts, "instance_state"))
    } else {
        "?".into()
    };
    lines.push(String::new());
    lines.push(format!("实例状态：{state}"));
    lines.push(format!(
        "启动盘：{}",
        if truthy(get(&facts, "has_boot_volume")) { "已挂载" } else { "未挂载" }
    ));
    if let Some(v) = get(&facts, "remaining_gb") {
        if !v.is_null() {
            lines.push(format!("启动盘剩余额度：{} GB", s(Some(v))));
        }
    }
    if truthy(get(&facts, "is_backup_source")) {
        lines.push(format!("该盘是 {} 个备份的源盘", s(get(&facts, "backup_count"))));
    }
    lines.join("\n")
}

fn orphan_list(orphans: &Value, total_gb: Option<&Value>) -> String {
    let items = arr(Some(orphans));
    if items.is_empty() {
        return "🧹 没有孤儿盘（无挂载记录且源自备份恢复的启动盘）。".into();
    }
    let mut lines = vec![
        format!("🧹 孤儿盘（{} 块，共占 {} GB 额度）：", items.len(), s(total_gb)),
        String::new(),
    ];
    for (i, o) in items.iter().enumerate() {
        lines.push(orphan_line(i + 1, o));
    }
    lines.push(String::new());
    lines.push("点一条删盘腾额度（删了不可恢复）。".into());
    lines.join("\n")
}

fn diskless(plan: &Value) -> String {
    let p = obj(plan);
    let mut lines = vec![
        if truthy(get(&p, "message")) { s(get(&p, "message")) } else { String::new() },
        String::new(),
        if truthy(get(&p, "cost_note")) { s(get(&p, "cost_note")) } else { String::new() },
    ];
    if truthy(get(&p, "can_rebuild")) {
        lines.push(String::new());
        lines.push("可用备份：".into());
        for (i, o) in arr(get(&p, "backups")).iter().enumerate() {
            lines.push(orphan_line(i + 1, o));
        }
        lines.push(String::new());
        lines.push("选一个备份，从它新建实例。".into());
    }
    lines.join("\n")
}

fn netboot(guide: &Value) -> String {
    let g = obj(guide);
    let mut lines = vec![
        "🌐 Netboot 救机向导".into(),
        String::new(),
        format!("适用场景：{}", s(get(&g, "applies_when"))),
        String::new(),
        "先决条件：".into(),
    ];
    for x in arr(get(&g, "prerequisites")) {
        lines.push(format!("• {}", s(Some(&x))));
    }
    lines.push(String::new());
    lines.push("控制台步骤：".into());
    for (i, step) in arr(get(&g, "console_steps")).iter().enumerate() {
        let m = obj(step);
        lines.push(format!(
            "{}. {}{}",
            i + 1,
            s(get(&m, "text")),
            if truthy(get(&m, "manual")) { "（手动）" } else { "" }
        ));
    }
    lines.push(String::new());
    lines.push("EFI Shell 命令：".into());
    for c in arr(get(&g, "efi_commands")) {
        lines.push(format!("  {}", s(Some(&c))));
    }
    if truthy(get(&g, "efi_arch_note")) {
        lines.push(format!("  {}", s(get(&g, "efi_arch_note"))));
    }
    lines.push(String::new());
    if truthy(get(&g, "tftp_available")) && truthy(get(&g, "tftp_server")) {
        lines.push(format!("TFTP 节点：{}", s(get(&g, "tftp_server"))));
    } else if truthy(get(&g, "tftp_note")) {
        lines.push(s(get(&g, "tftp_note")));
    } else {
        lines.push("当前无可用 TFTP 节点，Netboot 向导暂不可用。".into());
    }
    lines.push(String::new());
    lines.push("netboot.xyz 菜单指引：".into());
    for (i, item) in arr(get(&g, "menu_steps")).iter().enumerate() {
        let m = obj(item);
        lines.push(format!("{}. {}（手动）", i + 1, s(get(&m, "text"))));
    }
    lines.push(String::new());
    lines.push("DD 步骤：".into());
    for (i, x) in arr(get(&g, "dd_steps")).iter().enumerate() {
        lines.push(format!("{}. {}", i + 1, s(Some(x))));
    }
    lines.join("\n")
}

fn console_text(name: Option<&Value>, console: &Value) -> String {
    let c = obj(console);
    let mut lines = vec![
        format!("🖥️ {} 的串行控制台：", s(name)),
        String::new(),
        "连接命令：".into(),
        if truthy(get(&c, "connection-string")) {
            s(get(&c, "connection-string"))
        } else {
            "（未返回连接命令）".into()
        },
    ];
    if truthy(get(&c, "lifecycle-state")) {
        lines.push(format!("状态：{}", s(get(&c, "lifecycle-state"))));
    }
    if truthy(get(&c, "fingerprint")) {
        lines.push(format!("指纹：{}", s(get(&c, "fingerprint"))));
    }
    lines.push(String::new());
    lines.push("用实例的 SSH 密钥连接；首次连接需接受主机密钥。".into());
    lines.join("\n")
}

fn sftp_rescue(result: &Value) -> String {
    let r = obj(result);
    let sftp = obj(r.get("sftp").unwrap_or(&Value::Null));
    let transfer = obj(r.get("transfer").unwrap_or(&Value::Null));
    let firewall = obj(r.get("firewall").unwrap_or(&Value::Null));
    let addr = if truthy(get(&sftp, "address_text")) {
        s(get(&sftp, "address_text"))
    } else if truthy(get(&r, "sftp_url")) {
        s(get(&r, "sftp_url"))
    } else {
        "？".into()
    };
    let mut lines = vec![
        "📥 一键启动 SFTP 下载启动文件".into(),
        String::new(),
        "✅ SFTP 已就绪".into(),
        String::new(),
        "SFTP 地址（粘进 SFTP 客户端即可下载）：".into(),
        addr,
        String::new(),
        "启动文件：".into(),
    ];
    for f in arr(get(&r, "files")) {
        let m = obj(&f);
        lines.push(format!(
            "• {}（{}，{} 字节）",
            s(get(&m, "name")),
            s(get(&m, "arch")),
            s(get(&m, "size"))
        ));
    }
    let skipped = arr(get(&transfer, "skipped"));
    if !skipped.is_empty() {
        let names: Vec<String> = skipped.iter().map(|x| s(Some(x))).collect();
        lines.push(format!("已在目标机上（跳过重传）：{}", names.join("、")));
    }
    let warnings = arr(get(&firewall, "warnings"));
    if !warnings.is_empty() {
        lines.push(String::new());
        lines.push("防火墙提醒：".to_string());
        for x in warnings {
            lines.push(format!("⚠️ {}", s(Some(&x))));
        }
    }
    lines.join("\n")
}

fn dispatch(op: &str, input: &Map<String, Value>) -> Option<Value> {
    let null = Value::Null;
    let out = match op {
        "format_preflight_text" => preflight(input.get("result").unwrap_or(&null)),
        "format_orphan_list_text" => {
            orphan_list(input.get("orphans").unwrap_or(&null), input.get("total_gb"))
        }
        "format_diskless_plan_text" => diskless(input.get("plan").unwrap_or(&null)),
        "format_netboot_text" => netboot(input.get("guide").unwrap_or(&null)),
        "format_console_text" => {
            console_text(input.get("name"), input.get("console").unwrap_or(&null))
        }
        "format_sftp_rescue_text" => sftp_rescue(input.get("result").unwrap_or(&null)),
        _ => return None,
    };
    Some(Value::String(out))
}

fn err(code: &str, msg: &str) -> (String, i32) {
    (
        json!({"schema_version":1,"ok":false,"error":{"code":code,"message":msg}}).to_string(),
        1,
    )
}

fn run(raw: &str) -> (String, i32) {
    let v: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => return err("bad_json", &e.to_string()),
    };
    let m = match v.as_object() {
        Some(m) => m,
        None => return err("bad_input", "envelope must be object"),
    };
    if m.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match m.get("op").and_then(|x| x.as_str()) {
        Some(o) => o,
        None => return err("bad_input", "op must be string"),
    };
    let input = match m.get("input") {
        Some(Value::Object(i)) => i.clone(),
        _ => return err("bad_input", "input must be object"),
    };
    match dispatch(op, &input) {
        Some(result) => (
            json!({"schema_version":1,"ok":true,"result":result}).to_string(),
            0,
        ),
        None => err("unknown_op", op),
    }
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        let (out, code) = err("internal", "stdin read failed");
        println!("{out}");
        std::process::exit(code);
    }
    if raw.len() > 1_048_576 {
        let (out, code) = err("bad_input", "stdin exceeds 1MiB");
        println!("{out}");
        std::process::exit(code);
    }
    let (out, code) = run(&raw);
    println!("{out}");
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn orphan_empty() {
        assert!(orphan_list(&json!([]), Some(&json!(0))).contains("没有孤儿盘"));
    }
    #[test]
    fn preflight_blocked() {
        let t = preflight(&json!({"can_do":false,"blockers":["x"],"facts":{}}));
        assert!(t.contains("⛔ 不能做") && t.contains("⛔ x") && t.contains("未挂载"));
    }
    #[test]
    fn console_bare() {
        let t = console_text(Some(&json!("vm")), &json!({}));
        assert!(t.contains("（未返回连接命令）"));
    }
    #[test]
    fn envelope_errors() {
        assert_eq!(run("nope").1, 1);
        assert!(run(r#"{"schema_version":2,"op":"x","input":{}}"#).0.contains("bad_schema_version"));
        assert!(run(r#"{"schema_version":1,"op":"nope","input":{}}"#).0.contains("unknown_op"));
    }
}
