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
fn last_chars(s: &str, n: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(n);
    chars[start..].iter().collect()
}
fn zone(inp: &Value) -> String { py_str(get(inp, "zone_id")) }

fn domain_records_keyboard(inp: &Value) -> Value {
    let z = zone(inp);
    json!([
        [btn("➕ 添加记录", format!("domain:add:{}", z))],
        [btn("🗑️ 删除记录", format!("domain:delpick:{}", z))],
        [btn("🔄 刷新", format!("domain:zone:{}", z)),
         btn("◀ Zone 列表", "domain:back".into())]
    ])
}
fn domain_add_type_keyboard(inp: &Value) -> Value {
    let z = zone(inp);
    let types = ["A", "AAAA", "CNAME", "TXT", "MX"];
    let mut rows: Vec<Value> = types.chunks(2).map(|chunk| {
        Value::Array(chunk.iter().map(|t| {
            btn(t, format!("domain:addtype:{}:{}", z, t))
        }).collect())
    }).collect();
    rows.push(json!([btn("❌ 取消", format!("domain:zone:{}", z))]));
    Value::Array(rows)
}
fn domain_add_confirm_keyboard(inp: &Value) -> Value {
    let z = zone(inp);
    json!([
        [btn("✅ 确认添加", format!("domain:add:confirm:{}", z))],
        [btn("❌ 取消", format!("domain:zone:{}", z))]
    ])
}
fn domain_add_cancel_keyboard(inp: &Value) -> Value {
    json!([[btn("❌ 取消添加", format!("domain:zone:{}", zone(inp)))]])
}
fn domain_delete_pick_keyboard(inp: &Value) -> Value {
    let z = zone(inp);
    let empty: Vec<Value> = Vec::new();
    let blank = json!({});
    let records = as_list(get(inp, "records"), &empty);
    let bound_map = dict_or_blank(get(inp, "bound_map"), &blank);
    let is_bound = |rec: &Value| -> bool {
        let rec = dict_or_blank(rec, &blank);
        get(rec, "type").as_str() == Some("A")
            && bound_map.get(&py_str(get(rec, "content"))).is_some()
            && get(rec, "content").is_string()
    };
    let mut items: Vec<(usize, &Value)> = records.iter().take(20).enumerate().collect();
    items.sort_by_key(|(_, rec)| if is_bound(rec) { 0 } else { 1 });
    let mut rows: Vec<Value> = Vec::new();
    for (i, rec) in items {
        let rec = dict_or_blank(rec, &blank);
        let ty = if truthy(get(rec, "type")) { py_str(get(rec, "type")) } else { "?".into() };
        let name = if truthy(get(rec, "name")) { py_str(get(rec, "name")) } else { "?".into() };
        let mut text = format!("🗑️ {} {}", ty, name);
        if is_bound(rec) {
            let inst = bound_map.get(&py_str(get(rec, "content")))
                .cloned().unwrap_or(Value::Null);
            text += &format!(" 🔗{}", py_str(&inst));
        }
        rows.push(json!([btn(&text, format!("domain:del:{}:{}", z, i))]));
    }
    rows.push(json!([btn("◀ 返回记录列表", format!("domain:zone:{}", z))]));
    Value::Array(rows)
}
fn domain_delete_confirm_keyboard(inp: &Value) -> Value {
    let z = zone(inp);
    json!([
        [btn("🗑️ 确认删除",
             format!("domain:del:yes:{}:{}", z, py_str(get(inp, "idx"))))],
        [btn("❌ 取消", format!("domain:delpick:{}", z))]
    ])
}

fn fmt_threshold_value(gb: &Value) -> String {
    let v: Option<i64> = match gb {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => n.as_f64().map(|f| f as i64),
        Value::String(s) => s.trim().parse::<i64>().ok(),
        _ => None,
    };
    match v {
        None => format!("{}GB", py_str(gb)),
        Some(v) if v >= 1024 && v % 1024 == 0 => format!("{}TB", v / 1024),
        Some(v) => format!("{}GB", v),
    }
}
fn traffic_action_label_str(action: &Value) -> &'static str {
    match action.as_str() {
        Some("block") => "阻断断网（保留SSH）",
        Some("limit") => "限速200K",
        _ => "仅通知",
    }
}
fn level_name(gb: &Value) -> &'static str {
    match gb.as_i64() {
        Some(200) => "日常提醒（推荐）",
        Some(1024) => "轻度使用",
        Some(5120) => "半程预警",
        Some(9216) => "封顶保护（推荐阻断）",
        _ => "",
    }
}
fn traffic_guard_keyboard(inp: &Value) -> Value {
    let blank = json!({});
    let cfg = dict_or_blank(get(inp, "cfg"), &blank);
    let default_presets = vec![json!(200), json!(1024), json!(5120), json!(9216)];
    let presets: &Vec<Value> = match get(inp, "presets") {
        Value::Null => &default_presets,
        v => match v.as_array() { Some(a) => a, None => &default_presets },
    };
    // non-list presets: Python _l -> []; handle by empty vec when not null/array
    let empty: Vec<Value> = Vec::new();
    let presets: &Vec<Value> = if get(inp, "presets").is_null() {
        &default_presets
    } else if get(inp, "presets").is_array() {
        presets
    } else {
        &empty
    };
    let mut rows: Vec<Value> = Vec::new();
    rows.push(json!([btn(
        if truthy(get(cfg, "enabled")) { "✅ 关闭流量看门狗" }
        else { "🚀 开启流量看门狗" }, "g:toggle".into())]));
    let actions = ["notify", "block", "limit"];
    rows.push(Value::Array(actions.iter().map(|a| {
        let prefix = if get(cfg, "action").as_str() == Some(a) { "✅ " } else { "" };
        btn(&format!("{}{}", prefix,
                     traffic_action_label_str(&json!(a))),
            format!("g:action:{}", a))
    }).collect()));
    let notify_on = match cfg.get("notify_enabled") {
        None => true,
        Some(v) => truthy(v),
    };
    rows.push(json!([btn(
        if notify_on { "🔔 通知：开（点关闭）" } else { "🔕 通知：关（点开启）" },
        "g:notify".into())]));
    for chunk in presets.chunks(2) {
        rows.push(Value::Array(chunk.iter().map(|gb| {
            let mut text = format!("{} {}", fmt_threshold_value(gb), level_name(gb));
            text = text.trim().to_string();
            if get(cfg, "threshold_gb") == gb {
                text = format!("✅ {}", text);
            }
            btn(&text, format!("g:threshold:{}", py_str(gb)))
        }).collect()));
    }
    rows.push(json!([btn("✏️ 自定义阈值（任意填，如 350 或 1.5TB）", "g:custom".into())]));
    let ids = as_list(get(cfg, "instance_ids"), &empty);
    let scope_text = if ids.is_empty() {
        "🎯 实例范围：全部实例（点选）".to_string()
    } else {
        format!("🎯 实例范围：{} 台指定（点选）", ids.len())
    };
    rows.push(json!([btn(&scope_text, "g:scope".into())]));
    rows.push(json!([btn("⚡ 一键应用到全部租户/全部实例", "g:apply_all".into())]));
    rows.push(json!([btn("🔓 解除限制（取消阻断/限速）", "g:unblock".into())]));
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}
fn inst_name(inst: &Value, blank: &Value, question: bool) -> String {
    let inst = dict_or_blank(inst, blank);
    if truthy(get(inst, "display-name")) {
        py_str(get(inst, "display-name"))
    } else {
        let id = get(inst, "id");
        let tail = if truthy(id) { last_chars(&py_str(id), 4) } else { String::new() };
        if tail.is_empty() && question { "?".into() } else { tail }
    }
}
fn traffic_guard_scope_keyboard(inp: &Value) -> Value {
    let blank = json!({});
    let empty: Vec<Value> = Vec::new();
    let cfg = dict_or_blank(get(inp, "cfg"), &blank);
    let scope = as_list(get(cfg, "instance_ids"), &empty);
    let first = if scope.is_empty() { "✅ 全部实例（清空指定）" }
                else { "全部实例（清空指定）" };
    let mut rows: Vec<Value> = vec![json!([btn(first, "g:scope:all".into())])];
    for (i, inst) in as_list(get(inp, "instances"), &empty).iter().enumerate() {
        let inst_d = dict_or_blank(inst, &blank);
        let mark = if scope.contains(get(inst_d, "id")) { "✅" } else { "⬜" };
        rows.push(json!([btn(
            &format!("{} {}", mark, inst_name(inst, &blank, true)),
            format!("g:scope:{}", i))]));
    }
    rows.push(json!([btn("◀ 返回流量看门狗", "g:back".into())]));
    Value::Array(rows)
}
fn keepalive_keyboard(inp: &Value) -> Value {
    let blank = json!({});
    let empty: Vec<Value> = Vec::new();
    let cfg = dict_or_blank(get(inp, "cfg"), &blank);
    let state = dict_or_blank(get(inp, "state"), &blank);
    let gave_up = as_list(get(state, "gave_up"), &empty);
    let mut rows: Vec<Value> = Vec::new();
    for (i, inst) in as_list(get(inp, "instances"), &empty).iter().enumerate() {
        let inst_d = dict_or_blank(inst, &blank);
        let id = get(inst_d, "id");
        let mark = if id.as_str().map(|s| truthy(get(cfg, s))).unwrap_or(false)
                   { "✅" } else { "⬜" };
        let suffix = if gave_up.contains(id) { " ⚠️已停试" } else { "" };
        rows.push(json!([btn(
            &format!("{} {}{}", mark, inst_name(inst, &blank, false), suffix),
            format!("k:toggle:{}", i))]));
    }
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}
fn ssl_watch_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let mut rows: Vec<Value> = vec![json!([btn("➕ 添加域名", "s:add".into())])];
    for (i, domain) in as_list(get(inp, "domains"), &empty).iter().enumerate() {
        rows.push(json!([btn(&format!("🗑️ 删除 {}", py_str(domain)),
                             format!("s:del:{}", i))]));
    }
    rows.push(json!([btn("🔄 刷新", "s:refresh".into()),
                     btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let blank = json!({});
    let inp = dict_or_blank(inp, &blank);
    Some(match op {
        "domain_records_keyboard" => domain_records_keyboard(inp),
        "domain_add_type_keyboard" => domain_add_type_keyboard(inp),
        "domain_add_confirm_keyboard" => domain_add_confirm_keyboard(inp),
        "domain_add_cancel_keyboard" => domain_add_cancel_keyboard(inp),
        "domain_delete_pick_keyboard" => domain_delete_pick_keyboard(inp),
        "domain_delete_confirm_keyboard" => domain_delete_confirm_keyboard(inp),
        "fmt_threshold" => json!(fmt_threshold_value(get(inp, "gb"))),
        "traffic_action_label" => json!(traffic_action_label_str(get(inp, "action"))),
        "traffic_guard_keyboard" => traffic_guard_keyboard(inp),
        "traffic_guard_scope_keyboard" => traffic_guard_scope_keyboard(inp),
        "keepalive_keyboard" => keepalive_keyboard(inp),
        "ssl_watch_keyboard" => ssl_watch_keyboard(inp),
        "ssl_add_cancel_keyboard" => json!([[btn("❌ 取消添加", "s:add_cancel".into())]]),
        _ => return None,
    })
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

fn main() {
    let mut buf = String::new();
    if std::io::stdin().read_to_string(&mut buf).is_err() {
        let (code, out) = err("internal", "read stdin failed");
        println!("{}", out);
        std::process::exit(code);
    }
        if buf.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{}", out);
        std::process::exit(code);
    }
    let (code, out) = run(&buf);
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn domain_keyboards() {
        let kb = domain_records_keyboard(&json!({"zone_id":"z1"}));
        assert_eq!(kb[2][1]["callback_data"], "domain:back");
        let kb = domain_add_type_keyboard(&json!({"zone_id":"z1"}));
        assert_eq!(kb.as_array().unwrap().len(), 4);
        assert_eq!(kb[2][0]["text"], "MX");
        let kb = domain_delete_pick_keyboard(&json!({"zone_id":"z1",
            "records":[{"type":"TXT","name":"a.example.com","content":"x"},
                       {"type":"A","name":"b.example.com","content":"203.0.113.9"}],
            "bound_map":{"203.0.113.9":"甲机"}}));
        assert_eq!(kb[0][0]["text"], "🗑️ A b.example.com 🔗甲机");
        assert_eq!(kb[0][0]["callback_data"], "domain:del:z1:1");
    }
    #[test]
    fn threshold_and_labels() {
        assert_eq!(fmt_threshold_value(&json!(1024)), "1TB");
        assert_eq!(fmt_threshold_value(&json!(9216)), "9TB");
        assert_eq!(fmt_threshold_value(&json!(200)), "200GB");
        assert_eq!(fmt_threshold_value(&json!("abc")), "abcGB");
        assert_eq!(traffic_action_label_str(&json!("block")), "阻断断网（保留SSH）");
        assert_eq!(traffic_action_label_str(&json!("x")), "仅通知");
    }
    #[test]
    fn traffic_guard_rows() {
        let kb = traffic_guard_keyboard(&json!({"cfg":{
            "enabled":true,"action":"block","notify_enabled":false,
            "threshold_gb":1024,"instance_ids":["i1"]}}));
        assert_eq!(kb[0][0]["text"], "✅ 关闭流量看门狗");
        assert_eq!(kb[1][1]["text"], "✅ 阻断断网（保留SSH）");
        assert_eq!(kb[2][0]["text"], "🔕 通知：关（点开启）");
        assert_eq!(kb[3][1]["text"], "✅ 1TB 轻度使用");
        assert_eq!(kb[6][0]["text"], "🎯 实例范围：1 台指定（点选）");
    }
    #[test]
    fn scope_keepalive_ssl() {
        let kb = traffic_guard_scope_keyboard(&json!({
            "instances":[{"id":"ocid1.instance.oc1..aaaa1111"}],
            "cfg":{"instance_ids":["ocid1.instance.oc1..aaaa1111"]}}));
        assert_eq!(kb[0][0]["text"], "全部实例（清空指定）");
        assert_eq!(kb[1][0]["text"], "✅ 1111");
        let kb = keepalive_keyboard(&json!({
            "instances":[{"id":"ocid1.instance.oc1..aaaa1111","display-name":"甲机"}],
            "cfg":{},"state":{"gave_up":["ocid1.instance.oc1..aaaa1111"]}}));
        assert_eq!(kb[0][0]["text"], "⬜ 甲机 ⚠️已停试");
        let kb = ssl_watch_keyboard(&json!({"domains":["example.com"]}));
        assert_eq!(kb[1][0]["callback_data"], "s:del:0");
    }
}
