use serde_json::{json, Value};
use std::io::Read;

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
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else { let f = n.as_f64().unwrap_or(0.0);
                   if f.fract() == 0.0 { format!("{:.1}", f) } else { format!("{}", f) } }
        }
        other => other.to_string(),
    }
}
fn opt_str(v: &Value) -> Option<String> {
    if truthy(v) { Some(py_str(v)) } else { None }
}

fn cpu_type_label(shape: &Value) -> String {
    match shape.as_str() {
        Some("VM.Standard.A1.Flex") => "ARM".into(),
        Some("VM.Standard.E2.1.Micro") => "AMD".into(),
        _ => opt_str(shape).unwrap_or_else(|| "未知".into()),
    }
}
fn is_not_configured(err: &Value) -> bool {
    let s = if truthy(err) { py_str(err) } else { String::new() };
    s.contains("未配置") || s.contains("未开启")
}
fn fmt_notify_outcome(outcome: &Value) -> String {
    let errors: Vec<Value> = get(outcome, "errors").as_array().cloned().unwrap_or_default();
    let one = |key: &str, name: &str| -> String {
        if truthy(get(outcome, key)) { return format!("{} 已发送", name); }
        let prefix = format!("{}：", name);
        if errors.iter().any(|e| e.as_str().map(|s| s.starts_with(&prefix)).unwrap_or(false)) {
            return format!("{} 发送失败", name);
        }
        format!("{} 未配置，已跳过", name)
    };
    format!("通知：{}，{}", one("telegram", "Telegram"), one("bark", "Bark"))
}
fn fmt_paid(inp: &Value) -> String {
    let home = get(inp, "home_region_code");
    let rc = get(inp, "region_code");
    let mut lines = vec![format!("账号：{}", py_str(get(inp, "profile_label")))
        + &opt_str(home).map(|h| format!("（home 区 {}）", h)).unwrap_or_default()];
    let mut region = format!("地区：{}", py_str(get(inp, "region_label")));
    if truthy(rc) && truthy(home) && rc != home {
        region += &format!("（{}，跨区）", py_str(rc));
    }
    lines.push(region);
    lines.push(format!("形状：{}（不在免费层内，会产生费用）", py_str(get(inp, "shape"))));
    lines.push(String::new());
    if let Some(arr) = get(inp, "instances").as_array() {
        for inst in arr {
            lines.push(format!("• {}：{}",
                opt_str(get(inst, "name")).unwrap_or_else(|| "?".into()),
                opt_str(get(inst, "public_ip")).unwrap_or_else(|| "获取中".into())));
        }
    }
    lines.push(String::new());
    lines.push("不需要请尽快停止或释放，避免持续扣费。".into());
    lines.join("\n")
}
fn py_round(v: &Value) -> i64 {
    let f = v.as_f64().unwrap_or(0.0);
    // Python round(): banker's rounding to even
    let floor = f.floor();
    let diff = f - floor;
    let r = if diff < 0.5 { floor }
        else if diff > 0.5 { floor + 1.0 }
        else if (floor as i64) % 2 == 0 { floor } else { floor + 1.0 };
    r as i64
}
fn fmt_boot(inp: &Value) -> String {
    let home = get(inp, "home_region_code");
    let mut lines = vec!["🎉 恭喜，开机成功！".to_string(),
        format!("账号：{}", py_str(get(inp, "profile_label")))
            + &opt_str(home).map(|h| format!("（home 区 {}）", h)).unwrap_or_default(),
        format!("cpu类型：{}", opt_str(get(inp, "cpu_model"))
            .unwrap_or_else(|| cpu_type_label(get(inp, "shape")))),
        format!("cpu数量：{} 核", py_str(get(inp, "ocpus"))),
        format!("内存大小：{} GB", py_str(get(inp, "memory_gb"))),
        if get(inp, "disk_gb").is_null() { "硬盘选择：默认".into() }
        else { format!("硬盘选择：{} GB", py_str(get(inp, "disk_gb"))) }];
    if truthy(get(inp, "root_password")) {
        lines.push(format!("root密码：{}", py_str(get(inp, "root_password"))));
    }
    if !get(inp, "ssh_port").is_null() {
        lines.push(format!("SSH端口：{}", py_str(get(inp, "ssh_port"))));
    }
    lines.push(format!("公钥：{}", if truthy(get(inp, "ssh_key_set")) { "已设置" } else { "未设置" }));
    let (rc, rl) = (get(inp, "region_code"), get(inp, "region_label"));
    let region_text = if truthy(rc) && truthy(rl) && rc != rl {
        format!("{}（{}）", py_str(rc), py_str(rl))
    } else { opt_str(rc).or_else(|| opt_str(rl)).unwrap_or_else(|| "None".into()) };
    let region_line = if truthy(rc) && truthy(home) && rc != home {
        format!("开机地区：{}（跨区，账号 home 区 {}，跨区硬盘收费，计算按租户免费总量判定）",
                region_text, py_str(home))
    } else { format!("开机地区：{}", region_text) };
    let instances: Vec<Value> = get(inp, "instances").as_array().cloned().unwrap_or_default();
    let ip_line = |inst: &Value| format!("ip：{}",
        opt_str(get(inst, "public_ip")).unwrap_or_else(|| "获取中，稍后在实例列表查看".into()));
    if instances.len() == 1 {
        let inst = &instances[0];
        lines.push("开机数量：第 1/1 个".into());
        lines.push(format!("实例：{}", py_str(get(inst, "name"))));
        lines.push(format!("花费时间：{} 秒", py_round(get(inst, "elapsed_seconds"))));
        lines.push(format!("抢机次数：{} 次", py_str(get(inst, "attempts"))));
        lines.push(region_line);
        lines.push(ip_line(inst));
    } else {
        lines.push(region_line);
        let total = instances.len();
        for (i, inst) in instances.iter().enumerate() {
            lines.push(String::new());
            lines.push(format!("第 {}/{} 个：{}", i + 1, total, py_str(get(inst, "name"))));
            lines.push(ip_line(inst));
            lines.push(format!("花费时间：{} 秒", py_round(get(inst, "elapsed_seconds"))));
            lines.push(format!("抢机次数：{} 次", py_str(get(inst, "attempts"))));
        }
    }
    lines.push(if truthy(get(inp, "dd")) { "正在 DD，完成后会再通知" } else { "可以正常登录了" }.into());
    if truthy(get(inp, "cpu_unverified")) {
        lines.push("⚠️ CPU 未验明，请人工核对".into());
    }
    if truthy(get(inp, "root_password")) {
        lines.push("注意📢：root密码已在上面给出并已保存到凭据库；登录后请立即修改密码".into());
    }
    lines.join("\n")
}
fn fmt_dd(inp: &Value) -> String {
    let mut lines = vec!["🔄 DD 完成！".to_string(),
        format!("实例：{}", opt_str(get(inp, "instance_name")).unwrap_or_else(|| "?".into())),
        format!("IP：{}", opt_str(get(inp, "public_ip"))
            .unwrap_or_else(|| "获取中，稍后在实例列表查看".into()))];
    if truthy(get(inp, "root_password")) {
        lines.push(format!("root密码：{}", py_str(get(inp, "root_password"))));
    }
    if !get(inp, "ssh_port").is_null() {
        lines.push(format!("SSH端口：{}", py_str(get(inp, "ssh_port"))));
    }
    lines.push("可以正常登录了".into());
    if truthy(get(inp, "has_init_script")) {
        lines.push("初始化脚本开始执行，完成后会再通知".into());
    }
    lines.join("\n")
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "cpu_type_label" => json!(cpu_type_label(get(inp, "shape"))),
        "is_not_configured" => json!(is_not_configured(get(inp, "err"))),
        "fmt_notify_outcome" => json!(fmt_notify_outcome(get(inp, "outcome"))),
        "fmt_paid_instance_alert" => json!(fmt_paid(inp)),
        "fmt_boot_success" => json!(fmt_boot(inp)),
        "fmt_dd_done" => json!(fmt_dd(inp)),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().read_to_string(&mut buf);
    if buf.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{}", out);
        std::process::exit(code);
    }
    let (code, out) = run(&buf);
    println!("{}", out);
    std::process::exit(code);
}
fn err(code: &str, msg: &str) -> (i32, String) {
    (1, json!({"schema_version":1,"ok":false,"error":{"code":code,"message":msg}}).to_string())
}
fn run(buf: &str) -> (i32, String) {
    let v: Value = match serde_json::from_str(buf) {
        Ok(v) => v,
        Err(_) => return err("bad_json", "invalid json"),
    };
    if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match v.get("op").and_then(|o| o.as_str()) {
        Some(o) => o.to_string(),
        None => return err("bad_input", "op missing"),
    };
    let inp = v.get("input").cloned().unwrap_or(Value::Null);
    if !inp.is_object() && !inp.is_null() {
        return err("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => (0, json!({"schema_version":1,"ok":true,"result":result}).to_string()),
        None => err("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn labels() {
        assert_eq!(cpu_type_label(&json!("VM.Standard.A1.Flex")), "ARM");
        assert_eq!(cpu_type_label(&json!(null)), "未知");
        assert!(is_not_configured(&json!("未开启")));
    }
    #[test]
    fn outcome() {
        assert_eq!(fmt_notify_outcome(&json!({"telegram":true})),
                   "通知：Telegram 已发送，Bark 未配置，已跳过");
    }
    #[test]
    fn round_bankers() {
        assert_eq!(py_round(&json!(60.5)), 60);
        assert_eq!(py_round(&json!(61.5)), 62);
        assert_eq!(py_round(&json!(125.6)), 126);
    }
    #[test]
    fn dd() {
        let s = fmt_dd(&json!({"instance_name":"vm1","public_ip":"203.0.113.10",
            "root_password":"fake-pass","ssh_port":2222,"has_init_script":true}));
        assert!(s.contains("root密码：fake-pass"));
        assert!(s.ends_with("初始化脚本开始执行，完成后会再通知"));
    }
}
