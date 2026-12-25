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

fn main_menu_keyboard() -> Value {
    json!([
        [btn("☁️ Oracle 菜单", "o:menu".into()), btn("🖥️ 实例列表", "i:list".into())],
        [btn("📊 查询配额", "o:quota".into()), btn("📈 本月流量", "o:traffic".into())],
        [btn("📋 任务管理", "o:tasks".into()),
         {"text": "GitHub 免费开源项目", "url": "https://github.com/jimu2000/M_Bot"}],
        [btn("🌐 Language: English", "o:lang".into())]
    ])
}

fn instance_actions_keyboard(inp: &Value) -> Value {
    let idx = py_str(get(inp, "idx"));
    let state_v = get(inp, "state");
    // exact compare RUNNING/STOPPED, no uppercasing
    let state = if truthy(state_v) { py_str(state_v) } else { String::new() };
    let mut rows: Vec<Value> = Vec::new();
    if state == "RUNNING" {
        rows.push(json!([btn("⏹️ 停止", format!("i:stop:{}", idx)),
                         btn("🔄 重启", format!("i:restart:{}", idx))]));
    } else if state == "STOPPED" {
        rows.push(json!([btn("▶️ 启动", format!("i:start:{}", idx))]));
    }
    rows.push(json!([btn("🔁 换 IP", format!("i:ip:{}", idx)),
                     btn("📐 升/降配", format!("i:resize:{}", idx))]));
    rows.push(json!([btn("✏️ 改名", format!("i:rename:{}", idx)),
                     btn("⚡ 一键DD", format!("i:dd:{}", idx))]));
    if state == "RUNNING" || state == "STOPPED" {
        rows.push(json!([btn("💾 引导卷备份", format!("i:bootbackup:{}", idx)),
                         btn("💾 引导卷恢复", format!("i:bootswap:{}", idx))]));
        rows.push(json!([btn("🗑️ 删除历史备份", format!("i:bootbackup-del:{}", idx))]));
    }
    rows.push(json!([btn("🌐 绑定域名", format!("bd:start:{}", idx))]));
    rows.push(json!([btn("🖥️ 串行控制台", format!("i:console:{}", idx))]));
    rows.push(json!([btn("🗑️ 终止实例", format!("i:terminate:{}", idx)),
                     btn("◀ 实例列表", "i:list".into())]));
    Value::Array(rows)
}

fn batch_select_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let instances = get(inp, "instances").as_array().unwrap_or(&empty);
    let selected = get(inp, "selected").as_array().unwrap_or(&empty);
    let mut rows: Vec<Value> = Vec::new();
    for (i, inst) in instances.iter().enumerate() {
        let blank = json!({});
        let inst = if inst.is_object() { inst } else { &blank };
        let name_v = get(inst, "display-name");
        let name = if truthy(name_v) {
            py_str(name_v)
        } else {
            let id_v = get(inst, "id");
            let id = if truthy(id_v) { py_str(id_v) } else { String::new() };
            let chars: Vec<char> = id.chars().collect();
            let start = chars.len().saturating_sub(4);
            chars[start..].iter().collect::<String>()
        };
        let state_v = get(inst, "lifecycle-state");
        let state = if truthy(state_v) { py_str(state_v) } else { "?".into() };
        let mark = if selected.iter().any(|s| s.as_i64() == Some(i as i64)) {
            "✅"
        } else {
            "☐"
        };
        rows.push(json!([btn(&format!("{} {} ({})", mark, name, state),
                             format!("ba:toggle:{}", i))]));
    }
    rows.push(json!([btn("➡️ 下一步：选动作", "ba:next".into())]));
    rows.push(json!([btn("◀ Oracle 菜单", "o:menu".into())]));
    Value::Array(rows)
}

fn batch_action_keyboard() -> Value {
    json!([
        [btn("▶️ 批量开机", "ba:action:start".into()),
         btn("⏹️ 批量关机", "ba:action:stop".into())],
        [btn("🔄 批量重启", "ba:action:restart".into()),
         btn("🗑️ 批量删除", "ba:action:terminate".into())],
        [btn("◀ 返回选择", "o:batch".into())]
    ])
}

fn confirm_keyboard(inp: &Value) -> Value {
    let target = get(inp, "target_id");
    let tail = if truthy(target) {
        let cleaned: String = py_str(target).chars()
            .filter(|c| c.is_ascii_alphanumeric()).collect();
        let chars: Vec<char> = cleaned.chars().collect();
        let start = chars.len().saturating_sub(8);
        chars[start..].iter().collect::<String>()
    } else {
        String::new()
    };
    let action = py_str(get(inp, "action"));
    let idx = py_str(get(inp, "idx"));
    let cb = if tail.is_empty() {
        format!("c:{}:{}", action, idx)
    } else {
        format!("c:{}:{}:{}", action, idx, tail)
    };
    let text_v = get(inp, "confirm_text");
    let text = if truthy(text_v) { py_str(text_v) } else { "✅ 确认执行".into() };
    json!([[btn(&text, cb)], [btn("❌ 取消", "x".into())]])
}

fn fmt_task_list(inp: &Value) -> Value {
    let f = match get(inp, "filter").as_str() {
        Some(s @ ("running" | "failed" | "success" | "all")) => s,
        _ => "running",
    };
    let empty: Vec<Value> = Vec::new();
    let tasks = get(inp, "tasks").as_array().unwrap_or(&empty);
    if tasks.is_empty() {
        return json!(match f {
            "failed" => "当前没有失败的任务。",
            "success" => "当前没有成功的任务。",
            "all" => "暂无任务。",
            _ => "当前没有运行中的任务。",
        });
    }
    let title = match f {
        "failed" => "📋 失败的任务：",
        "success" => "📋 成功的任务：",
        "all" => "📋 全部任务：",
        _ => "📋 运行中的任务：",
    };
    let mut lines = vec![title.to_string(), String::new()];
    for t in tasks {
        let blank = json!({});
        let t = if t.is_object() { t } else { &blank };
        let label = get(t, "label");
        let text = if truthy(label) {
            py_str(label)
        } else {
            format!("任务 {}", py_str(get(t, "id")))
        };
        lines.push(format!("• {}", text));
    }
    json!(lines.join("\n"))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    match op {
        "main_menu_keyboard" => Some(main_menu_keyboard()),
        "instance_actions_keyboard" => Some(instance_actions_keyboard(inp)),
        "batch_select_keyboard" => Some(batch_select_keyboard(inp)),
        "batch_action_keyboard" => Some(batch_action_keyboard()),
        "confirm_keyboard" => Some(confirm_keyboard(inp)),
        "fmt_task_list" => Some(fmt_task_list(inp)),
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
    fn main_menu_shape() {
        let kb = main_menu_keyboard();
        assert_eq!(kb.as_array().unwrap().len(), 4);
        assert_eq!(kb[2][1]["url"], "https://github.com/jimu2000/M_Bot");
        assert_eq!(kb[0][0]["callback_data"], "o:menu");
    }
    #[test]
    fn actions_by_state() {
        let run = instance_actions_keyboard(&json!({"idx":0,"state":"RUNNING"}));
        assert_eq!(run[0][0]["callback_data"], "i:stop:0");
        assert_eq!(run.as_array().unwrap().len(), 8);
        let other = instance_actions_keyboard(&json!({"idx":1,"state":"PROVISIONING"}));
        assert_eq!(other[0][0]["callback_data"], "i:ip:1");
        assert_eq!(other.as_array().unwrap().len(), 5);
        // exact compare: lowercase running -> no stop row, no backup rows
        let lower = instance_actions_keyboard(&json!({"idx":6,"state":"running"}));
        assert_eq!(lower[0][0]["callback_data"], "i:ip:6");
        assert_eq!(lower.as_array().unwrap().len(), 5);
    }
    #[test]
    fn confirm_tail() {
        let kb = confirm_keyboard(&json!({"action":"terminate","idx":1,
            "target_id":"ocid1.instance.oc1..aaaa1234wxyz"}));
        assert_eq!(kb[0][0]["callback_data"], "c:terminate:1:1234wxyz");
        let kb2 = confirm_keyboard(&json!({"action":"stop","idx":0}));
        assert_eq!(kb2[0][0]["text"], "✅ 确认执行");
        assert_eq!(kb2[0][0]["callback_data"], "c:stop:0");
    }
    #[test]
    fn task_list_texts() {
        assert_eq!(fmt_task_list(&json!({"tasks":[],"filter":"all"})), "暂无任务。");
        assert_eq!(fmt_task_list(&json!({"tasks":[],"filter":"x"})),
                   "当前没有运行中的任务。");
        let s = fmt_task_list(&json!({"tasks":[{"id":2}],"filter":"failed"}));
        assert_eq!(s, "📋 失败的任务：\n\n• 任务 2");
    }
}
