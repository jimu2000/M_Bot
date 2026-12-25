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
fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}
fn state_of(inst: &Value) -> String {
    if !inst.is_object() { return String::new(); }
    let v = get(inst, "lifecycle-state");
    if truthy(v) { py_str(v).to_uppercase() } else { String::new() }
}
fn group_title(state: &str) -> &'static str {
    match state {
        "RUNNING" => "🟢 运行中",
        "STOPPED" => "🟡 已停止",
        "TERMINATED" => "⚫ 已终止",
        _ => "❓ 其他",
    }
}
fn fmt_shape_spec(shape: &str, ocpus: &Value, memory: &Value) -> String {
    let base = if shape.is_empty() { "?" } else { shape };
    let short = base.replace("VM.Standard.", "");
    let mut text = format!("{}（{} 核 / {}GB）", short, py_str(ocpus), py_str(memory));
    if short == "E2.1.Micro" { text += "永久免费"; }
    text
}
fn tail(ocid: &Value) -> String {
    if !truthy(ocid) { return "?".into(); }
    let s = py_str(ocid);
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(4);
    format!("…{}", chars[start..].iter().collect::<String>())
}
fn fmt_instance_list(inp: &Value) -> String {
    let profile = py_str(get(inp, "profile"));
    let empty: Vec<Value> = Vec::new();
    let instances = get(inp, "instances").as_array().unwrap_or(&empty);
    if instances.is_empty() {
        return format!("[{}] 该账号下没有实例。", profile);
    }
    let visible: Vec<&Value> = instances.iter()
        .filter(|i| state_of(i) != "TERMINATED").collect();
    if visible.is_empty() {
        return format!("[{}] 没有可显示的实例（已终止的实例已隐藏）。", profile);
    }
    let (mut run, mut stop, mut other) = (0usize, 0usize, 0usize);
    for i in &visible {
        match state_of(i).as_str() {
            "RUNNING" => run += 1,
            "STOPPED" => stop += 1,
            _ => other += 1,
        }
    }
    let mut parts = Vec::new();
    for (key, n) in [("RUNNING", run), ("STOPPED", stop), ("OTHER", other)] {
        if n > 0 { parts.push(format!("{} {} 台", group_title(key), n)); }
    }
    [format!("[{}] 实例列表（{} 台）：", profile, visible.len()),
     parts.join(" · "), String::new(), "点下面按钮查看详情或操作。".into()]
        .join("\n")
}
fn fmt_quota_summary(inp: &Value) -> String {
    let s = get(inp, "summary");
    let flag = if truthy(get(s, "overall_ok")) { "✅ 未超限" } else { "⚠️ 已超限" };
    [format!("[{}] 免费额度（{}）：", py_str(get(inp, "profile")), flag),
     String::new(),
     format!("A1.Flex：{}/{} 核，{}/{}GB", py_str(get(s, "ocpu_used")),
             py_str(get(s, "ocpu_limit")), py_str(get(s, "memory_used_gb")),
             py_str(get(s, "memory_limit_gb"))),
     format!("E2.1.Micro：{}/{} 台", py_str(get(s, "count")), py_str(get(s, "limit"))),
     format!("启动盘：{}/{}GB", py_str(get(s, "used_gb")), py_str(get(s, "limit_gb")))]
        .join("\n")
}
fn fmt_error(inp: &Value) -> String {
    let detail = py_str(get(inp, "detail"));
    match get(inp, "kind").as_str() {
        Some("capacity") => "❌ 无容量（Out of host capacity）：机房暂时没货，请稍后再试。".into(),
        Some("rate_limit") => "❌ API 限流（429）：请求太频繁，机器人已自动退避，请稍后再试。".into(),
        Some("quota") => "❌ 配额不足：免费额度已用完，继续重试也没用，请先释放资源或换账号。".into(),
        Some("auth") => "❌ 认证失败：请检查 ~/oci_config 与 API 密钥是否正确。".into(),
        Some("not_found") => "❌ 资源不存在：可能已被删除，请刷新列表后再试。".into(),
        Some("oci") => format!("❌ OCI 调用失败：{}", detail),
        _ => format!("❌ 出错了：{}", detail),
    }
}
fn or_q(v: &Value) -> String {
    if v.is_null() { "?".into() } else { py_str(v) }
}
fn fmt_instance_detail(inp: &Value) -> String {
    let inst = get(inp, "inst");
    let data_owned;
    let data = if inst.is_object() && !get(inst, "data").is_null() {
        data_owned = get(inst, "data").clone();
        &data_owned
    } else { inst };
    let empty_obj = json!({});
    let data = if data.is_object() { data } else { &empty_obj };
    let name = esc(&or_q(get(data, "display-name")));
    let cfg = get(data, "shape-config");
    let ocpus = if get(cfg, "ocpus").is_null() { json!("?") } else { get(cfg, "ocpus").clone() };
    let memory = if get(cfg, "memory-in-gbs").is_null() { json!("?") } else { get(cfg, "memory-in-gbs").clone() };
    let shape_raw = get(data, "shape");
    let shape = if truthy(shape_raw) { py_str(shape_raw) } else { String::new() }
        .replace("VM.Standard.", "");
    let spec = fmt_shape_spec(&shape, &ocpus, &memory);
    let created_v = get(data, "time-created");
    let created = if truthy(created_v) {
        py_str(created_v).chars().take(19).collect::<String>().replace('T', " ")
    } else { "?".into() };
    let cpu_model = get(inp, "cpu_model");
    let cpu_error = get(inp, "cpu_error");
    let cpu = if truthy(cpu_model) { py_str(cpu_model) }
        else if truthy(cpu_error) { format!("检测失败（{}）", py_str(cpu_error)) }
        else { "未知".into() };
    let os_v = get(inp, "os_version");
    let mut lines = vec![
        format!("🖥️ {}", name),
        format!("ID：{}", tail(get(data, "id"))),
        format!("状态：{}", or_q(get(data, "lifecycle-state"))),
        format!("规格：{}", spec),
        format!("CPU 型号：{}", cpu),
        format!("系统版本：{}", if truthy(os_v) { py_str(os_v) } else { "未知".into() }),
        format!("可用域：{}", or_q(get(data, "availability-domain"))),
        format!("创建时间：{}", created),
        format!("SSH连接密码：{}", if truthy(get(inp, "has_root_password")) { "已保存" } else { "未保存" }),
    ];
    let ip = get(inp, "public_ip");
    if truthy(ip) { lines.push(format!("公网 IP：{}", py_str(ip))); }
    let ds = get(inp, "domain_status");
    if !ds.is_null() {
        let empty: Vec<Value> = Vec::new();
        let domains = get(inp, "domains").as_array().unwrap_or(&empty);
        if !domains.is_empty() {
            let mut line = format!("域名：{}", domains.iter()
                .map(|d| esc(&py_str(d))).collect::<Vec<_>>().join("、"));
            if ds.as_str() == Some("partial") {
                line += "（部分 Zone 查询失败，可能不完整）";
            }
            lines.push(line);
        } else {
            lines.push(match ds.as_str() {
                Some("unknown") => "域名：未知（查不到绑定关系）".into(),
                Some("no_ip") => "域名：无公网 IP".into(),
                _ => "域名：未绑定（点下方🌐绑定域名）".into(),
            });
        }
    }
    lines.join("\n")
}
fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(json!(match op {
        "tail" => tail(get(inp, "ocid")),
        "fmt_instance_list" => fmt_instance_list(inp),
        "fmt_quota_summary" => fmt_quota_summary(inp),
        "fmt_error" => fmt_error(inp),
        "fmt_instance_detail" => fmt_instance_detail(inp),
        _ => return None,
    }))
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
    fn tail_cases() {
        assert_eq!(tail(&json!("ocid1.instance.oc1..aaaa1234")), "…1234");
        assert_eq!(tail(&json!(null)), "?");
        assert_eq!(tail(&json!("ab")), "…ab");
    }
    #[test]
    fn list_groups() {
        let s = fmt_instance_list(&json!({"profile":"甲","instances":[
            {"lifecycle-state":"RUNNING"},{"lifecycle-state":"STOPPED"},
            {"lifecycle-state":"TERMINATED"},{"lifecycle-state":"PROVISIONING"}]}));
        assert!(s.contains("实例列表（3 台）"));
        assert!(s.contains("🟢 运行中 1 台 · 🟡 已停止 1 台 · ❓ 其他 1 台"));
    }
    #[test]
    fn error_kinds() {
        assert!(fmt_error(&json!({"kind":"oci","detail":"x"})).contains("OCI 调用失败：x"));
        assert!(fmt_error(&json!({"kind":"zzz","detail":"y"})).contains("出错了：y"));
    }
    #[test]
    fn detail_escape() {
        let s = fmt_instance_detail(&json!({"inst":{"display-name":"a<b>&\"c\"",
            "id":"ocid1.instance.oc1..zzzz9999","shape":"VM.Standard.E2.1.Micro",
            "shape-config":{"ocpus":1,"memory-in-gbs":1},
            "lifecycle-state":"RUNNING","availability-domain":"AD-1",
            "time-created":"2026-12-25T10:00:00.000Z"},
            "has_root_password":true,"domain_status":"partial",
            "domains":["x.example.com"]}));
        assert!(s.contains("🖥️ a&lt;b&gt;&amp;\"c\""));
        assert!(s.contains("E2.1.Micro（1 核 / 1GB）永久免费"));
        assert!(s.contains("创建时间：2026-12-25 10:00:00"));
        assert!(s.ends_with("（部分 Zone 查询失败，可能不完整）"));
    }
}
