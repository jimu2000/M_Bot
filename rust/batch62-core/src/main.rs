//! Batch62 pure-logic core: web/routes/console_rescue (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::cmp::Ordering;
use std::io::Read;

const MAX_RUNS: usize = 50;
const FINISHED: [&str; 3] = ["done", "failed", "stopped"];
const LABEL: &str = "串行控制台";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn py_num(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() {
        i.to_string()
    } else if let Some(u) = n.as_u64() {
        u.to_string()
    } else if let Some(f) = n.as_f64() {
        if f == f.trunc() && f.abs() < 1e16 {
            format!("{f:.1}")
        } else {
            format!("{f}")
        }
    } else {
        n.to_string()
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        Value::Number(n) => py_num(n),
        other => other.to_string(),
    }
}
fn quote(text: &str) -> String {
    let mut out = String::new();
    for ch in text.chars() {
        if ch.is_ascii_alphanumeric() || "_.-~/".contains(ch) {
            out.push(ch);
        } else {
            let mut buf = [0u8; 4];
            for b in ch.encode_utf8(&mut buf).bytes() {
                out.push_str(&format!("%{b:02X}"));
            }
        }
    }
    out
}
fn terminal_url_value(session: &Value, instance: &Value) -> String {
    format!("/terminal?session={}&console_instance={}&label={}",
            py_str(session), quote(&py_str(instance)), quote(LABEL))
}
fn sort_cmp(a: &Value, b: &Value) -> Ordering {
    fn rank(v: &Value) -> (u8, f64, String) {
        match v {
            Value::Bool(x) => (0, if *x { 1.0 } else { 0.0 }, String::new()),
            Value::Number(n) => (0, n.as_f64().unwrap_or(0.0), String::new()),
            Value::String(t) => (1, 0.0, t.clone()),
            other => (2, 0.0, py_str(other)),
        }
    }
    let (ra, fa, sa) = rank(a);
    let (rb, fb, sb) = rank(b);
    ra.cmp(&rb)
        .then(fa.partial_cmp(&fb).unwrap_or(Ordering::Equal))
        .then(sa.cmp(&sb))
}
fn summary(run: &Value) -> Value {
    let r = obj(run);
    let mut out = Map::new();
    for k in ["run_id", "instance_id", "status", "current_step",
              "terminal_url", "created_at", "updated_at"] {
        out.insert(k.into(), r.get(k).cloned().unwrap_or(Value::Null));
    }
    Value::Object(out)
}
fn get_run_err(runs: &Value, run_id: &Value, username: &Value)
    -> Result<Value, Value>
{
    for r in arr(runs) {
        if get(&r, "run_id") == run_id {
            if get(&r, "creator") != username {
                return Err(json!({"status": 403, "body": {
                    "ok": false, "error": "该救砖轮次属于其他用户"}}));
            }
            return Ok(r);
        }
    }
    Err(json!({"status": 404, "body": {"ok": false,
        "error": format!("救砖轮次不存在：{}", py_str(run_id))}}))
}
fn oci(text: &Value) -> String {
    format!("<oci_error:{}>", text.as_str().unwrap_or(""))
}
fn merge_status(status: &Value, extra: Map<String, Value>) -> Value {
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    for (k, v) in obj(status) {
        body.insert(k, v);
    }
    for (k, v) in extra {
        body.insert(k, v);
    }
    Value::Object(body)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "terminal_url" => json!(terminal_url_value(
            get(inp, "session"), get(inp, "instance"))),
        "driver_send" => {
            if !truthy(get(inp, "entry_present")) {
                json!({"ok": false, "error_kind": "RuntimeError",
                       "error": "控制台会话已关闭"})
            } else {
                json!({"ok": true, "send": get(inp, "text")})
            }
        }
        "driver_read" => {
            let s = get(inp, "snapshot");
            if truthy(s) { s.clone() } else { json!("") }
        }
        "console_factory" => {
            let conn = get(inp, "connection");
            if !truthy(get(conn, "conn_str")) {
                json!({"ok": false, "error_kind": "ValueError",
                       "error": "控制台连接未返回连接串"})
            } else {
                let parsed = get(inp, "parsed");
                json!({"ok": true,
                    "parse": {"host": get(parsed, "host"),
                              "port": get(parsed, "port"),
                              "conn_str": get(conn, "conn_str"),
                              "instance_id": get(parsed, "instance_id")},
                    "create": {"key_path": "<key_path>",
                               "creator": get(inp, "username")},
                    "driver": {"session_id": get(inp, "session_id"),
                               "connection_id": get(conn, "id")}})
            }
        }
        "register_run" => {
            let mut runs = arr(get(inp, "runs"));
            let run = get(inp, "run").clone();
            if runs.len() >= MAX_RUNS {
                let mut finished: Vec<usize> = runs.iter().enumerate()
                    .filter(|(_, r)| FINISHED.contains(
                        &get(r, "status").as_str().unwrap_or("")))
                    .map(|(i, _)| i).collect();
                finished.sort_by(|&a, &b| sort_cmp(
                    get(&runs[a], "updated_at"),
                    get(&runs[b], "updated_at")));
                let drop: Vec<usize> = finished.into_iter()
                    .take(runs.len() - MAX_RUNS + 1).collect();
                runs = runs.into_iter().enumerate()
                    .filter(|(i, _)| !drop.contains(i))
                    .map(|(_, r)| r).collect();
            }
            let rid = get(&run, "run_id").clone();
            if let Some(pos) = runs.iter()
                .position(|r| get(r, "run_id") == &rid) {
                runs[pos] = run;
            } else {
                runs.push(run);
            }
            Value::Array(runs)
        }
        "get_run" => match get_run_err(get(inp, "runs"),
                                       get(inp, "run_id"),
                                       get(inp, "username")) {
            Ok(run) => json!({"status": 200, "run": run}),
            Err(e) => e,
        },
        "run_summary" => summary(get(inp, "run")),
        "cleanup_connection" => {
            let conn = get(inp, "connection");
            if !truthy(get(inp, "cli_present"))
                || !truthy(get(conn, "id")) {
                json!({"action": "skip"})
            } else if truthy(get(inp, "delete_error")) {
                json!({"action": "delete", "warning": true,
                       "error": get(inp, "delete_error")})
            } else {
                json!({"action": "delete", "warning": false})
            }
        }
        "console_open_route" => {
            let body = get(inp, "body");
            if !truthy(get(body, "confirm")) {
                return Some(json!({"status": 400, "cleanup": false,
                    "body": {"ok": false, "error":
                        "打开控制台终端需要确认：请求体须含 confirm=true"}}));
            }
            let stage = get(inp, "error_stage").as_str().unwrap_or("");
            let text = get(inp, "error_text");
            let conn = get(inp, "connection");
            match stage {
                "resolve_value" | "create_value" | "parse_value" =>
                    json!({"status": 400, "cleanup": true,
                           "body": {"ok": false, "error": text}}),
                "resolve_oci" | "create_oci" | "parse_oci" =>
                    json!({"status": 502, "cleanup": false,
                           "body": {"ok": false, "error": oci(text)}}),
                "no_conn" => json!({"status": 502, "cleanup": true,
                    "body": {"ok": false,
                             "error": "控制台连接未返回连接串"}}),
                "session_hostkey" => json!({"status": 409,
                    "cleanup": true, "body": {"ok": false,
                        "code": "host_key_error",
                        "error": format!("<host_key_error:{}>",
                            text.as_str().unwrap_or(""))}}),
                "session_auth" => json!({"status": 401,
                    "cleanup": true, "body": {"ok": false, "error":
                        "串行控制台认证失败：服务端没有注册连接时那把 RSA 密钥对应的私钥，请检查后重试"}}),
                "session_ssh" => json!({"status": 502,
                    "cleanup": true, "body": {"ok": false, "error":
                        format!("串行控制台连接失败：{}", py_str(text))}}),
                "session_other" => json!({"status": 500,
                    "cleanup": true, "raise": true,
                    "body": {"ok": false, "error": text}}),
                _ => {
                    if !truthy(get(conn, "conn_str")) {
                        json!({"status": 502, "cleanup": true,
                            "body": {"ok": false,
                                     "error": "控制台连接未返回连接串"}})
                    } else {
                        let instance = get(body, "instance_id");
                        json!({"status": 200, "cleanup": false,
                            "log": {"username": get(inp, "username"),
                                    "profile": get(inp, "profile"),
                                    "region": get(inp, "region"),
                                    "instance_id": instance,
                                    "connection_id": get(conn, "id")},
                            "body": {"ok": true,
                                "session_id": get(inp, "session_id"),
                                "instance_id": instance,
                                "connection_id": get(conn, "id"),
                                "terminal_url": terminal_url_value(
                                    get(inp, "session_id"), instance)}})
                    }
                }
            }
        }
        "auto_start_route" => {
            let stage = get(inp, "error_stage").as_str().unwrap_or("");
            let text = get(inp, "error_text");
            match stage {
                "resolve_value" | "run_value" =>
                    json!({"status": 400,
                           "body": {"ok": false, "error": text}}),
                "resolve_oci" | "run_oci" =>
                    json!({"status": 502,
                           "body": {"ok": false, "error": oci(text)}}),
                _ => {
                    let run_id = get(inp, "run_id");
                    let name: String = py_str(run_id)
                        .chars().take(8).collect();
                    let mut extra = Map::new();
                    extra.insert("run_id".into(), run_id.clone());
                    json!({"status": 200, "register": true,
                        "thread": {"daemon": true,
                            "name": format!("console-rescue-{name}")},
                        "background_error_log": true,
                        "log": {"username": get(inp, "username"),
                                "profile": get(inp, "profile"),
                                "region": get(inp, "region"),
                                "instance_id":
                                    get(get(inp, "body"), "instance_id"),
                                "run_id": run_id},
                        "body": merge_status(get(inp, "status"), extra)})
                }
            }
        }
        "auto_list_route" => {
            let mut mine: Vec<Value> = arr(get(inp, "runs"))
                .into_iter()
                .filter(|r| get(r, "creator") == get(inp, "username"))
                .collect();
            mine.sort_by(|a, b| sort_cmp(get(b, "updated_at"),
                                          get(a, "updated_at")));
            json!({"status": 200, "body": {"ok": true,
                "runs": mine.iter().map(summary).collect::<Vec<_>>()}})
        }
        "auto_status_route" => match get_run_err(
            get(inp, "runs"), get(inp, "run_id"), get(inp, "username")) {
            Err(e) => e,
            Ok(_) => json!({"status": 200, "body":
                merge_status(get(inp, "status"), Map::new())}),
        },
        "auto_confirm_route" | "auto_manual_route" => {
            match get_run_err(get(inp, "runs"), get(inp, "run_id"),
                              get(inp, "username")) {
                Err(e) => e,
                Ok(_) => {
                    let body = get(inp, "body");
                    let step = get(body, "step");
                    if !truthy(get(inp, "confirm_result")) {
                        let gate = if op == "auto_confirm_route" {
                            "确认门"
                        } else {
                            "手动等待"
                        };
                        json!({"status": 409, "body": {"ok": false,
                            "error": format!(
                                "轮次当前不在步骤 {} 的{}上（状态 {}，当前步 {}）",
                                py_str(step), gate,
                                py_str(get(inp, "run_status")),
                                py_str(get(inp, "current_step")))}})
                    } else {
                        let mut extra = Map::new();
                        extra.insert("run_id".into(),
                                     get(inp, "run_id").clone());
                        extra.insert("step".into(), step.clone());
                        if op == "auto_confirm_route" {
                            extra.insert("confirmed".into(),
                                json!(truthy(get(body, "confirm"))));
                        }
                        json!({"status": 200, "body": merge_status(
                            get(inp, "status"), extra)})
                    }
                }
            }
        }
        "auto_stop_route" => match get_run_err(
            get(inp, "runs"), get(inp, "run_id"), get(inp, "username")) {
            Err(e) => e,
            Ok(_) => {
                let mut extra = Map::new();
                extra.insert("run_id".into(), get(inp, "run_id").clone());
                json!({"status": 200, "stop": true, "body":
                    merge_status(get(inp, "status"), extra)})
            }
        },
        "console_body_defaults" => json!({
            "open": {"instance_id": null, "confirm": false},
            "start": {"instance_id": null, "arch": null, "tftp": null},
            "confirm": {"step": null, "confirm": false},
            "manual": {"step": null},
            "required": {"open": ["instance_id"],
                         "start": ["instance_id"],
                         "confirm": ["step"], "manual": ["step"]}}),
        "console_constants" => json!({
            "max_runs": MAX_RUNS,
            "finished_statuses": FINISHED,
            "label": LABEL,
            "routes": [
                {"method": "POST",
                 "path": "/api/console-rescue/console-open"},
                {"method": "POST", "path": "/api/console-rescue/start"},
                {"method": "GET", "path": "/api/console-rescue/list"},
                {"method": "GET",
                 "path": "/api/console-rescue/status/{run_id}"},
                {"method": "POST",
                 "path": "/api/console-rescue/confirm/{run_id}"},
                {"method": "POST",
                 "path": "/api/console-rescue/manual/{run_id}"},
                {"method": "POST",
                 "path": "/api/console-rescue/stop/{run_id}"}]}),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
                          "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "cannot read stdin");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = req.get("op").and_then(|v| v.as_str()).unwrap_or("");
    let inp = req.get("input").cloned().unwrap_or_else(|| json!({}));
    if !inp.is_object() {
        fail("bad_input", "input must be an object");
    }
    match dispatch(op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quote_label() {
        let v = dispatch("terminal_url",
            &json!({"session": "s1", "instance": "a/b c"})).unwrap();
        assert_eq!(v, json!(
            "/terminal?session=s1&console_instance=a/b%20c&label=\
             %E4%B8%B2%E8%A1%8C%E6%8E%A7%E5%88%B6%E5%8F%B0"));
    }
    #[test]
    fn prune_finished_oldest() {
        let mut runs = Vec::new();
        for i in 0..50 {
            runs.push(json!({"run_id": format!("r{i}"),
                "status": if i < 3 { "done" } else { "running" },
                "updated_at": i}));
        }
        let v = dispatch("register_run", &json!({
            "runs": runs,
            "run": {"run_id": "new", "status": "running",
                    "updated_at": 99}})).unwrap();
        let a = v.as_array().unwrap();
        assert_eq!(a.len(), 50);
        assert!(a.iter().all(|r| r["run_id"] != json!("r0")));
        assert_eq!(a.last().unwrap()["run_id"], json!("new"));
    }
    #[test]
    fn open_oci_no_cleanup() {
        let v = dispatch("console_open_route", &json!({
            "body": {"instance_id": "i1", "confirm": true},
            "error_stage": "create_oci", "error_text": "boom"})).unwrap();
        assert_eq!(v["status"], json!(502));
        assert_eq!(v["cleanup"], json!(false));
    }
    #[test]
    fn gate_conflict() {
        let v = dispatch("auto_confirm_route", &json!({
            "runs": [{"run_id": "r1", "creator": "u"}],
            "run_id": "r1", "username": "u",
            "body": {"step": "efi", "confirm": true},
            "confirm_result": false, "run_status": "running",
            "current_step": "boot"})).unwrap();
        assert_eq!(v["status"], json!(409));
    }
}
