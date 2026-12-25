//! M.Bot batch6 pure logic core (services), Python-spec mirror.
//! stdin: {"schema_version":1,"op":"...","input":{...}}
//! stdout: {"schema_version":1,"ok":true,"result":...} or error envelope.
use serde_json::{json, Map, Value};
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

/// Python str() approximation for scalars; None for array/object.
/// Null maps to "" (callers use `or` semantics); fmt uses py_str_or_none.
fn py_str(v: &Value) -> Option<String> {
    match v {
        Value::Null => Some(String::new()),
        Value::Bool(b) => Some(if *b { "True".into() } else { "False".into() }),
        Value::Number(n) => Some(n.to_string()),
        Value::String(s) => Some(s.clone()),
        _ => None,
    }
}

fn py_str_or_none(v: &Value) -> Option<String> {
    match v {
        Value::Null => Some("None".into()),
        _ => py_str(v),
    }
}

fn get(obj: &Map<String, Value>, key: &str) -> Value {
    obj.get(key).cloned().unwrap_or(Value::Null)
}

fn fmt_shape_spec(shape: &Value, ocpus: &Value, memory: &Value) -> Result<String, String> {
    let base = if truthy(shape) {
        py_str(shape).ok_or("bad_input")?
    } else {
        "?".into()
    };
    let short = base.replace("VM.Standard.", "");
    let oc = py_str_or_none(ocpus).ok_or("bad_input")?;
    let mem = py_str_or_none(memory).ok_or("bad_input")?;
    let mut text = format!("{short}（{oc} 核 / {mem}GB）");
    if short == "E2.1.Micro" {
        text += "永久免费";
    }
    Ok(text)
}

fn state_upper(state: &Value) -> Result<String, String> {
    if !truthy(state) {
        return Ok(String::new());
    }
    Ok(py_str(state).ok_or("bad_input")?.to_uppercase())
}

fn instance_group_title(state: &Value) -> Result<String, String> {
    Ok(match state_upper(state)?.as_str() {
        "RUNNING" => "🟢 运行中",
        "STOPPED" => "🟡 已停止",
        "TERMINATED" => "⚫ 已终止",
        _ => "❓ 其他",
    }
    .into())
}

fn volume_group_title(state: &Value) -> Result<String, String> {
    Ok(match state_upper(state)?.as_str() {
        "AVAILABLE" => "🟢 可用",
        "TERMINATING" => "🟡 删除中",
        "TERMINATED" => "⚫ 已删除",
        _ => "❓ 其他",
    }
    .into())
}

fn item_state(item: &Value) -> String {
    match item.as_object() {
        Some(obj) => {
            let v = get(obj, "lifecycle-state");
            if truthy(&v) {
                py_str(&v).unwrap_or_default().to_uppercase()
            } else {
                String::new()
            }
        }
        None => String::new(),
    }
}

fn sort_by_group(items: &Value, order: &[&str], drop_terminated: bool) -> Value {
    let empty: Vec<Value> = Vec::new();
    let list = items.as_array().unwrap_or(&empty);
    let mut pairs: Vec<(usize, usize, Value)> = Vec::new();
    for (i, item) in list.iter().enumerate() {
        let state = item_state(item);
        if drop_terminated && state == "TERMINATED" {
            continue;
        }
        let group = order.iter().position(|s| *s == state).unwrap_or(order.len());
        pairs.push((group, i, item.clone()));
    }
    pairs.sort_by_key(|p| p.0);
    Value::Array(
        pairs
            .into_iter()
            .map(|(_, i, item)| json!([i, item]))
            .collect(),
    )
}

fn py_int(v: &Value) -> Result<i64, String> {
    match v {
        Value::Bool(b) => Ok(*b as i64),
        Value::Number(n) => n
            .as_i64()
            .or_else(|| n.as_f64().map(|f| f as i64))
            .ok_or_else(|| "bad_input".to_string()),
        Value::String(s) => s
            .trim()
            .parse::<i64>()
            .map_err(|_| "bad_input".to_string()),
        _ => Err("bad_input".into()),
    }
}

fn fmt_duration(seconds: &Value) -> Result<String, String> {
    let total = py_int(seconds)?;
    let hours = total.div_euclid(3600);
    let rem = total.rem_euclid(3600);
    let minutes = rem.div_euclid(60);
    let secs = rem.rem_euclid(60);
    if hours != 0 {
        Ok(format!("{hours} 小时 {minutes} 分钟"))
    } else if minutes != 0 {
        Ok(format!("{minutes} 分钟 {secs} 秒"))
    } else {
        Ok(format!("{secs} 秒"))
    }
}

fn normalize_task_filter(value: &Value) -> String {
    match value.as_str() {
        Some(v @ ("running" | "failed" | "success" | "all")) => v.into(),
        _ => "running".into(),
    }
}

fn filter_tasks(tasks: &Value, filter: &Value) -> Value {
    let normalized = normalize_task_filter(filter);
    let empty: Vec<Value> = Vec::new();
    let list = tasks.as_array().unwrap_or(&empty);
    if normalized == "all" {
        return Value::Array(list.clone());
    }
    let wanted: &[&str] = match normalized.as_str() {
        "failed" => &["failed"],
        "success" => &["done"],
        _ => &["pending", "running"],
    };
    Value::Array(
        list.iter()
            .filter(|t| {
                t.as_object()
                    .and_then(|o| o.get("status"))
                    .and_then(|s| s.as_str())
                    .map(|s| wanted.contains(&s))
                    .unwrap_or(false)
            })
            .cloned()
            .collect(),
    )
}

fn dispatch(op: &str, input: &Map<String, Value>) -> Result<Value, String> {
    Ok(match op {
        "fmt_shape_spec" => json!(fmt_shape_spec(
            &get(input, "shape"),
            &get(input, "ocpus"),
            &get(input, "memory")
        )?),
        "instance_group_title" => json!(instance_group_title(&get(input, "state"))?),
        "sort_instances_by_group" => sort_by_group(
            &get(input, "instances"),
            &["RUNNING", "STOPPED"],
            true,
        ),
        "volume_group_title" => json!(volume_group_title(&get(input, "state"))?),
        "sort_volumes_by_group" => sort_by_group(
            &get(input, "volumes"),
            &["AVAILABLE", "TERMINATING", "TERMINATED"],
            false,
        ),
        "fmt_duration" => json!(fmt_duration(&get(input, "seconds"))?),
        "normalize_task_filter" => json!(normalize_task_filter(&get(input, "value"))),
        "filter_tasks" => filter_tasks(&get(input, "tasks"), &get(input, "filter")),
        _ => return Err("unknown_op".into()),
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{out}");
        std::process::exit(code);
    }
    let (code, out) = run(&raw);
    println!("{out}");
    std::process::exit(code);
}

fn err(code_name: &str, msg: &str) -> (i32, String) {
    (
        1,
        json!({"schema_version":1,"ok":false,"error":{"code":code_name,"message":msg}}).to_string(),
    )
}

fn run(raw: &str) -> (i32, String) {
    let req: Value = match serde_json::from_str(raw) {
        Ok(v) => v,
        Err(e) => return err("bad_json", &e.to_string()),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let empty = Map::new();
    let input = req.get("input").and_then(|v| v.as_object()).unwrap_or(&empty);
    match dispatch(op, input) {
        Ok(result) => (
            0,
            json!({"schema_version":1,"ok":true,"result":result}).to_string(),
        ),
        Err(code) if code == "unknown_op" => err("unknown_op", "unknown op"),
        Err(code) => err(&code, "bad input"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn shape_spec() {
        assert_eq!(
            fmt_shape_spec(&json!("VM.Standard.E2.1.Micro"), &json!(1), &json!(1)).unwrap(),
            "E2.1.Micro（1 核 / 1GB）永久免费"
        );
        assert_eq!(
            fmt_shape_spec(&json!(null), &json!(2), &json!(12)).unwrap(),
            "?（2 核 / 12GB）"
        );
    }
    #[test]
    fn group_titles() {
        assert_eq!(instance_group_title(&json!("running")).unwrap(), "🟢 运行中");
        assert_eq!(volume_group_title(&json!("TERMINATED")).unwrap(), "⚫ 已删除");
        assert_eq!(instance_group_title(&json!(null)).unwrap(), "❓ 其他");
    }
    #[test]
    fn sorting() {
        let inst = json!([{"id":"a","lifecycle-state":"STOPPED"},
                          {"id":"b","lifecycle-state":"TERMINATED"},
                          {"id":"c","lifecycle-state":"RUNNING"}]);
        let out = sort_by_group(&inst, &["RUNNING", "STOPPED"], true);
        assert_eq!(out[0][0], json!(2));
        assert_eq!(out[1][0], json!(0));
        assert_eq!(out.as_array().unwrap().len(), 2);
    }
    #[test]
    fn duration_and_filter() {
        assert_eq!(fmt_duration(&json!(3661)).unwrap(), "1 小时 1 分钟");
        assert_eq!(fmt_duration(&json!(-61)).unwrap(), "-1 小时 58 分钟");
        assert_eq!(normalize_task_filter(&json!("bogus")), "running");
        let tasks = json!([{"status":"done"},{"status":"failed"}]);
        assert_eq!(filter_tasks(&tasks, &json!("success")).as_array().unwrap().len(), 1);
    }
}
