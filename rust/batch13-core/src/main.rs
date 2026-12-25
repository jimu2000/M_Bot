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
fn btn(text: &str, cb: String) -> Value {
    json!({"text": text, "callback_data": cb})
}
fn as_list<'a>(v: &'a Value, empty: &'a Vec<Value>) -> &'a Vec<Value> {
    v.as_array().unwrap_or(empty)
}
fn dict_or_blank<'a>(v: &'a Value, blank: &'a Value) -> &'a Value {
    if v.is_object() { v } else { blank }
}

fn region_label_str(code: &str) -> &str {
    match code {
        "ap-singapore-1" => "新加坡",
        "ap-seoul-1" => "首尔",
        "us-sanjose-1" => "圣何塞",
        "us-chicago-1" => "芝加哥",
        other => other,
    }
}
fn get_region_label(inp: &Value) -> Value {
    let code = get(inp, "code");
    match code.as_str() {
        Some(s) => json!(region_label_str(s)),
        None => code.clone(),
    }
}

fn normalize_filter(v: &Value) -> &'static str {
    match v.as_str() {
        Some("running") => "running",
        Some("failed") => "failed",
        Some("success") => "success",
        Some("all") => "all",
        _ => "running",
    }
}

fn task_list_keyboard(inp: &Value) -> Value {
    let f = normalize_filter(get(inp, "filter"));
    let buttons = [("running", "▶️ 正在运行"), ("failed", "❌ 失败"),
                   ("success", "✅ 成功"), ("all", "📋 全部任务")];
    let first: Vec<Value> = buttons.iter().map(|(key, text)| {
        let prefix = if *key == f { "✅ " } else { "" };
        btn(&format!("{}{}", prefix, text), format!("t:filter:{}", key))
    }).collect();
    let mut rows: Vec<Value> = vec![Value::Array(first)];
    let empty: Vec<Value> = Vec::new();
    let tasks = as_list(get(inp, "tasks"), &empty);
    let wanted: &[&str] = match f {
        "failed" => &["failed"],
        "success" => &["done"],
        "all" => &[],
        _ => &["pending", "running"],
    };
    for t in tasks {
        if f != "all" {
            if !t.is_object() { continue; }
            let st = get(t, "status").as_str().unwrap_or("");
            if !wanted.contains(&st) { continue; }
        }
        if !t.is_object() { continue; }
        let st = get(t, "status").as_str().unwrap_or("");
        if st == "running" || st == "pending" {
            let label = get(t, "label");
            let name = if truthy(label) { py_str(label) }
                       else { py_str(get(t, "id")) };
            rows.push(json!([btn(&format!("❌ 取消 {}", name),
                                 format!("t:cancel:{}", py_str(get(t, "id"))))]));
        }
    }
    rows.push(json!([btn("🔄 刷新", format!("o:tasks:{}", f)),
                     btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn profile_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let profiles = as_list(get(inp, "profiles"), &empty);
    let current = get(inp, "current");
    let labels = get(inp, "labels");
    let mut rows: Vec<Value> = Vec::new();
    for name in profiles {
        let prefix = if name == current { "✅ " } else { "" };
        let display = match name.as_str() {
            Some(s) => {
                let d = get(labels, s);
                if truthy(d) { py_str(d) } else { py_str(name) }
            }
            None => py_str(name),
        };
        rows.push(json!([btn(&format!("{}{}", prefix, display),
                             format!("p:{}", py_str(name)))]));
    }
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn region_rows(inp: &Value, quota: bool) -> Vec<Value> {
    let empty: Vec<Value> = Vec::new();
    let regions = as_list(get(inp, "regions"), &empty);
    let profile = py_str(get(inp, "profile"));
    let current = get(inp, "current");
    let blank = json!({});
    let mut rows: Vec<Value> = Vec::new();
    for r in regions {
        let r = dict_or_blank(r, &blank);
        let code_v = if truthy(get(r, "region-name")) { get(r, "region-name") }
                     else if truthy(get(r, "region-key")) { get(r, "region-key") }
                     else { &Value::Null };
        let code = if code_v.is_null() { "?".to_string() } else { py_str(code_v) };
        let mut text = region_label_str(&code).to_string();
        if truthy(get(r, "is-home-region")) {
            text += "（Home）";
        }
        if !quota && truthy(current) && py_str(current) == code {
            text = format!("✅ {}", text);
        }
        let cb = if quota { format!("q:region:{}:{}", profile, code) }
                 else { format!("pr:{}:{}", profile, code) };
        rows.push(json!([btn(&text, cb)]));
    }
    rows
}

fn profile_regions_keyboard(inp: &Value) -> Value {
    let mut rows = region_rows(inp, false);
    rows.push(json!([btn("◀ 返回账号列表", "o:profiles".into())]));
    Value::Array(rows)
}

fn quota_accounts_keyboard(inp: &Value) -> Value {
    let mut rows: Vec<Value> = Vec::new();
    if let Some(labels) = get(inp, "labels").as_object() {
        for (name, display) in labels {
            rows.push(json!([btn(&py_str(display), format!("q:acct:{}", name))]));
        }
    }
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn quota_regions_keyboard(inp: &Value) -> Value {
    let mut rows = region_rows(inp, true);
    rows.push(json!([btn("◀ 返回账号列表", "q:list".into())]));
    Value::Array(rows)
}

fn domain_zones_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let zones = as_list(get(inp, "zones"), &empty);
    let blank = json!({});
    let mut rows: Vec<Value> = Vec::new();
    for z in zones {
        let z = dict_or_blank(z, &blank);
        let name_v = if truthy(get(z, "name")) { get(z, "name") }
                     else if truthy(get(z, "id")) { get(z, "id") }
                     else { &Value::Null };
        let name = if name_v.is_null() { "?".to_string() } else { py_str(name_v) };
        let mut text = format!("🌐 {}", name);
        let status = get(z, "status");
        if status.as_str() != Some("active") {
            let s = if truthy(status) { py_str(status) } else { String::new() };
            text += &format!("（{}）", s);
        }
        rows.push(json!([btn(&text,
                             format!("domain:zone:{}", py_str(get(z, "id"))))]));
    }
    rows.push(json!([btn("⚙️ 凭据管理", "cf:manage".into())]));
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn cf_config_keyboard() -> Value {
    json!([[btn("➕ 手动添加凭据", "cf:add".into())],
           [btn("🔍 从服务器提取", "cf:extract".into())],
           [btn("◀ Oracle 菜单", "o:menu".into())]])
}
fn cf_add_mode_keyboard() -> Value {
    json!([[btn("API Token（推荐）", "cf:add:token".into())],
           [btn("Global API Key + 邮箱", "cf:add:key".into())],
           [btn("❌ 取消", "cf:cancel".into())]])
}
fn cf_manage_keyboard() -> Value {
    json!([[btn("🔄 更换凭据", "cf:add".into())],
           [btn("🗑️ 删除已保存凭据", "cf:delete".into())],
           [btn("🌐 查看 Zone 列表", "domain:back".into())],
           [btn("◀ Oracle 菜单", "o:menu".into())]])
}
fn cf_delete_confirm_keyboard() -> Value {
    json!([[btn("🗑️ 确认删除", "cf:delete:yes".into())],
           [btn("❌ 取消", "cf:manage".into())]])
}
fn cf_extract_hosts_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let hosts = as_list(get(inp, "hosts"), &empty);
    let blank = json!({});
    let mut rows: Vec<Value> = Vec::new();
    for (i, h) in hosts.iter().enumerate() {
        let h = dict_or_blank(h, &blank);
        let name = if truthy(get(h, "display-name")) {
            py_str(get(h, "display-name"))
        } else {
            let id = if truthy(get(h, "id")) { py_str(get(h, "id")) }
                     else { "?".to_string() };
            let chars: Vec<char> = id.chars().collect();
            let start = chars.len().saturating_sub(6);
            chars[start..].iter().collect::<String>()
        };
        let ip = if truthy(get(h, "public-ip")) { py_str(get(h, "public-ip")) }
                 else { String::new() };
        rows.push(json!([btn(&format!("{}（{}）", name, ip),
                             format!("cf:extract:{}", i))]));
    }
    rows.push(json!([btn("❌ 取消", "cf:cancel".into())]));
    Value::Array(rows)
}
fn cf_cancel_keyboard() -> Value {
    json!([[btn("❌ 取消", "cf:cancel".into())]])
}
fn back_to_oracle_keyboard() -> Value {
    json!([[btn("◀ Oracle 菜单", "o:menu".into())]])
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    match op {
        "get_region_label" => Some(get_region_label(inp)),
        "task_list_keyboard" => Some(task_list_keyboard(inp)),
        "profile_keyboard" => Some(profile_keyboard(inp)),
        "profile_regions_keyboard" => Some(profile_regions_keyboard(inp)),
        "quota_accounts_keyboard" => Some(quota_accounts_keyboard(inp)),
        "quota_regions_keyboard" => Some(quota_regions_keyboard(inp)),
        "domain_zones_keyboard" => Some(domain_zones_keyboard(inp)),
        "cf_config_keyboard" => Some(cf_config_keyboard()),
        "cf_add_mode_keyboard" => Some(cf_add_mode_keyboard()),
        "cf_manage_keyboard" => Some(cf_manage_keyboard()),
        "cf_delete_confirm_keyboard" => Some(cf_delete_confirm_keyboard()),
        "cf_extract_hosts_keyboard" => Some(cf_extract_hosts_keyboard(inp)),
        "cf_cancel_keyboard" => Some(cf_cancel_keyboard()),
        "back_to_oracle_keyboard" => Some(back_to_oracle_keyboard()),
        _ => None,
    }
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
    fn region_labels() {
        assert_eq!(get_region_label(&json!({"code":"ap-singapore-1"})), "新加坡");
        assert_eq!(get_region_label(&json!({"code":"eu-frankfurt-1"})), "eu-frankfurt-1");
        assert_eq!(get_region_label(&json!({})), Value::Null);
    }
    #[test]
    fn task_keyboard_filters() {
        let kb = task_list_keyboard(&json!({"filter":"failed","tasks":[
            {"id":1,"label":"甲","status":"failed"},
            {"id":2,"label":"乙","status":"running"}]}));
        // failed filter keeps only failed task -> no cancel rows
        assert_eq!(kb.as_array().unwrap().len(), 2);
        assert_eq!(kb[0][1]["text"], "✅ ❌ 失败");
        assert_eq!(kb[1][0]["callback_data"], "o:tasks:failed");
        let kb2 = task_list_keyboard(&json!({"filter":"all","tasks":[
            {"id":2,"label":"乙","status":"pending"},
            {"id":3,"status":"done"}]}));
        assert_eq!(kb2[1][0]["text"], "❌ 取消 乙");
        assert_eq!(kb2[1][0]["callback_data"], "t:cancel:2");
    }
    #[test]
    fn regions_and_zones() {
        let kb = profile_regions_keyboard(&json!({"profile":"DEFAULT",
            "current":"ap-singapore-1","regions":[
            {"region-name":"ap-singapore-1","is-home-region":true},
            {"region-key":"us-sanjose-1"},{}]}));
        assert_eq!(kb[0][0]["text"], "✅ 新加坡（Home）");
        assert_eq!(kb[0][0]["callback_data"], "pr:DEFAULT:ap-singapore-1");
        assert_eq!(kb[1][0]["text"], "圣何塞");
        assert_eq!(kb[2][0]["text"], "?");
        let z = domain_zones_keyboard(&json!({"zones":[
            {"name":"example.com","id":"z1","status":"active"},
            {"id":"z2"}]}));
        assert_eq!(z[0][0]["text"], "🌐 example.com");
        assert_eq!(z[1][0]["text"], "🌐 z2（）");
    }
    #[test]
    fn static_keyboards() {
        assert_eq!(cf_config_keyboard().as_array().unwrap().len(), 3);
        assert_eq!(cf_manage_keyboard()[2][0]["callback_data"], "domain:back");
        assert_eq!(cf_cancel_keyboard()[0][0]["callback_data"], "cf:cancel");
        let h = cf_extract_hosts_keyboard(&json!({"hosts":[
            {"id":"ocid1.instance.oc1..aaaa123456","public-ip":"203.0.113.9"},
            {"display-name":"甲机"}]}));
        assert_eq!(h[0][0]["text"], "123456（203.0.113.9）");
        assert_eq!(h[1][0]["text"], "甲机（）");
    }
}
