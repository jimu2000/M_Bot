//! batch56 pure-logic core: web/routes/objectstorage+batch (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic profile/bucket/command/host only.
use serde_json::{json, Map, Value};
use std::io::Read;

const UPLOAD_LIMIT: i64 = 104857600;
const CHUNK: i64 = 1048576;
const OUTPUT_LIMIT: i64 = 20000;

fn get<'a>(i: &'a Value, k: &str) -> &'a Value {
    i.get(k).unwrap_or(&Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(x) => x.clone(),
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{}.0", f as i64)
                } else {
                    format!("{}", f)
                }
            }
        }
        _ => v.to_string(),
    }
}
fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'")),
        _ => py_str(v),
    }
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn num(v: &Value, default: f64) -> f64 {
    match v {
        Value::Bool(b) => {
            if *b {
                1.0
            } else {
                0.0
            }
        }
        Value::Number(n) => n.as_f64().unwrap_or(default),
        _ => default,
    }
}
fn int_or(v: &Value, default: i64) -> i64 {
    if v.is_null() {
        return default;
    }
    match v {
        Value::Bool(b) => {
            if *b {
                1
            } else {
                0
            }
        }
        Value::Number(n) => n.as_f64().map(|x| x as i64).unwrap_or(default),
        _ => default,
    }
}
fn num_value(x: f64) -> Value {
    if x == x.trunc() && x.abs() < 9e15 {
        json!(x as i64)
    } else {
        json!(x)
    }
}
fn route_error(kind: &Value, text: &Value) -> Option<Value> {
    if !truthy(kind) {
        return None;
    }
    if kind.as_str() == Some("ValueError") {
        Some(err(400, text.clone()))
    } else {
        let t = if text.is_null() { String::new() } else { py_str(text) };
        Some(err(502, json!(format!("<oci_error:{}>", t))))
    }
}
fn with_field(mut v: Value, k: &str, val: Value) -> Value {
    if let Some(o) = v.as_object_mut() {
        o.insert(k.to_string(), val);
    }
    v
}

fn clear_bucket_cache(i: &Value) -> Value {
    let cache = arr(get(i, "cache"));
    let profile = get(i, "profile");
    if profile.is_null() {
        return json!([]);
    }
    Value::Array(
        cache
            .into_iter()
            .filter(|k| {
                !(k.as_array().map(|a| !a.is_empty() && &a[0] == profile).unwrap_or(false))
            })
            .collect(),
    )
}

fn stream_upload(i: &Value) -> Value {
    let limit = int_or(get(i, "limit"), UPLOAD_LIMIT);
    let chunk_size = int_or(get(i, "chunk_size"), CHUNK);
    let error_at = get(i, "error_at");
    let mut total: i64 = 0;
    for (idx, chunk) in arr(get(i, "chunks")).iter().enumerate() {
        if !error_at.is_null() && error_at.as_i64() == Some(idx as i64) {
            return json!({"error": "<stream_error>", "delete_tmp": true,
                          "raise": true, "total": total});
        }
        let size: i64 = match chunk {
            Value::String(s) => s.len() as i64,
            Value::Array(a) => a.len() as i64,
            Value::Number(n) => n.as_f64().map(|x| x as i64).unwrap_or(0),
            _ => 0,
        };
        if size == 0 {
            break;
        }
        total += size;
        if total > limit {
            return json!({"error": format!("上传文件超过 {}MB 上限",
                                            limit.div_euclid(1048576)),
                          "delete_tmp": true, "raise": true, "total": total});
        }
    }
    json!({"tmp": "<tmp>", "total": total, "chunk_size": chunk_size,
           "delete_tmp": false})
}

fn buckets_route(i: &Value) -> Value {
    let profile_name = if truthy(get(i, "profile")) {
        get(i, "profile").clone()
    } else {
        get(i, "default_profile").clone()
    };
    let key = json!([profile_name.clone(), get(i, "cli_region")]);
    let entry = get(i, "entry");
    let monotonic = num(get(i, "monotonic"), 0.0);
    if !truthy(get(i, "refresh"))
        && entry.is_object()
        && truthy(entry)
        && monotonic < num(get(entry, "expires"), 0.0)
    {
        return json!({"status": 200,
                      "body": {"ok": true, "profile": profile_name,
                               "buckets": get(entry, "buckets")},
                      "cached": true, "cache_key": key});
    }
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return with_field(with_field(e, "cached", json!(false)), "cache_key", key);
    }
    json!({"status": 200,
           "body": {"ok": true, "profile": profile_name,
                    "buckets": get(i, "buckets")},
           "cached": false, "cache_key": key,
           "cache_expires": num_value(monotonic + 30.0)})
}

fn profile_or_default(i: &Value) -> Value {
    if truthy(get(i, "profile")) {
        get(i, "profile").clone()
    } else {
        get(i, "default_profile").clone()
    }
}

fn bucket_create_route(i: &Value) -> Value {
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return with_field(e, "clear_cache", Value::Null);
    }
    json!({"status": 201, "body": {"ok": true, "bucket": get(i, "bucket")},
           "clear_cache": profile_or_default(i),
           "call": {"name": get(i, "name"), "profile": profile_or_default(i)}})
}

fn bucket_delete_route(i: &Value) -> Value {
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return with_field(e, "clear_cache", Value::Null);
    }
    json!({"status": 200,
           "body": {"ok": true, "bucket_name": get(i, "bucket_name"),
                    "empty": get(i, "empty")},
           "clear_cache": profile_or_default(i)})
}

fn objects_route(i: &Value) -> Value {
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return e;
    }
    json!({"status": 200,
           "body": {"ok": true, "bucket_name": get(i, "bucket_name"),
                    "objects": get(i, "objects")}})
}

fn upload_route(i: &Value) -> Value {
    let delete_tmp = truthy(get(i, "tmp_exists"));
    let object_name = if truthy(get(i, "name")) {
        get(i, "name").clone()
    } else {
        get(i, "filename").clone()
    };
    if !truthy(&object_name) {
        return with_field(
            err(400, json!("对象名不能为空（请上传带文件名的文件，或显式传 name 参数）")),
            "delete_tmp",
            json!(delete_tmp),
        );
    }
    let kind = get(i, "error_kind");
    let text = get(i, "error_text");
    if kind.as_str() == Some("ValueError") {
        let status = match text.as_str() {
            Some(t) if t.contains("超过") && t.contains("MB 上限") => 413,
            _ => 400,
        };
        return with_field(err(status, text.clone()), "delete_tmp", json!(delete_tmp));
    }
    if let Some(e) = route_error(kind, text) {
        return with_field(e, "delete_tmp", json!(delete_tmp));
    }
    let content_type = if truthy(get(i, "content_type")) {
        get(i, "content_type").clone()
    } else {
        Value::Null
    };
    json!({"status": 201,
           "body": {"ok": true, "bucket_name": get(i, "bucket_name"),
                    "object_name": object_name, "object": get(i, "result")},
           "content_type": content_type, "delete_tmp": delete_tmp})
}

fn object_delete_route(i: &Value) -> Value {
    if let Some(e) = route_error(get(i, "error_kind"), get(i, "error_text")) {
        return e;
    }
    json!({"status": 200,
           "body": {"ok": true, "bucket_name": get(i, "bucket_name"),
                    "object_name": get(i, "object_name")}})
}

fn truncate_str(text: &str, limit: i64) -> String {
    let chars: Vec<char> = text.chars().collect();
    let len = chars.len() as i64;
    if len <= limit {
        return text.to_string();
    }
    let keep = if limit >= 0 {
        limit as usize
    } else {
        (len + limit).max(0) as usize
    };
    let head: String = chars.iter().take(keep).collect();
    format!("{}\n…（输出过长，已截断）", head)
}

fn truncate_output(i: &Value) -> Value {
    let text = get(i, "text");
    if text.is_null() {
        return json!("");
    }
    let s = match text {
        Value::String(x) => x.clone(),
        _ => py_str(text),
    };
    json!(truncate_str(&s, int_or(get(i, "limit"), OUTPUT_LIMIT)))
}

fn batch_create(i: &Value) -> Value {
    let uuid = get(i, "uuid_hex").as_str().unwrap_or("");
    let id: String = uuid.chars().take(12).collect();
    json!({"id": id, "command": get(i, "command"),
           "host_ids": arr(get(i, "host_ids")), "status": "running",
           "cancel_requested": false, "results": {},
           "created_at": get(i, "now"), "stop_event": "<stop_event>"})
}

fn cancel_copy(batch: &Value) -> Value {
    let mut b = batch.clone();
    if get(&b, "status").as_str() == Some("running") {
        if let Some(o) = b.as_object_mut() {
            o.insert("cancel_requested".into(), json!(true));
            o.insert("stop_event".into(), json!("<stop_event:set>"));
        }
    }
    b
}

fn batch_get_cancel(i: &Value) -> Value {
    let found = arr(get(i, "batches"))
        .into_iter()
        .find(|b| b.is_object() && get(b, "id") == get(i, "batch_id"));
    match found {
        None => Value::Null,
        Some(b) => {
            if get(i, "action").as_str() == Some("cancel") {
                cancel_copy(&b)
            } else {
                b
            }
        }
    }
}

fn public_view(batch: &Value) -> Value {
    let b = if batch.is_object() { batch } else { &Value::Null };
    let host_ids = if truthy(get(b, "host_ids")) {
        get(b, "host_ids").clone()
    } else {
        json!([])
    };
    let results = if truthy(get(b, "results")) {
        get(b, "results").clone()
    } else {
        json!({})
    };
    json!({"id": get(b, "id"), "command": get(b, "command"),
           "host_ids": host_ids, "status": get(b, "status"),
           "cancel_requested": truthy(get(b, "cancel_requested")),
           "results": results, "created_at": get(b, "created_at")})
}

fn cancelled_entry() -> Value {
    json!({"hostName": null, "status": "cancelled", "exit_code": null,
           "stdout": "", "stderr": "", "error": "批量任务已取消"})
}

fn run_batch(i: &Value) -> Value {
    let mut batch = if get(i, "batch").is_object() {
        get(i, "batch").clone()
    } else {
        json!({})
    };
    let hosts = get(i, "hosts");
    let outcomes = get(i, "outcomes");
    let host_ids = arr(get(&batch, "host_ids"));
    let mut results: Map<String, Value> = match get(&batch, "results").as_object() {
        Some(o) => o.clone(),
        None => Map::new(),
    };
    let stop_at = get(i, "stop_at");
    let mut stopped = truthy(get(&batch, "cancel_requested"));
    let mut trace: Vec<Value> = Vec::new();
    for (idx, hid) in host_ids.iter().enumerate() {
        if stopped || (!stop_at.is_null() && stop_at.as_i64() == Some(idx as i64)) {
            stopped = true;
            for h in &host_ids {
                let key = h.as_str().map(|s| s.to_string()).unwrap_or_else(|| py_str(h));
                if !results.contains_key(&key) {
                    results.insert(key, cancelled_entry());
                }
            }
            break;
        }
        trace.push(hid.clone());
        let key = hid.as_str().map(|s| s.to_string()).unwrap_or_else(|| py_str(hid));
        let host = hid.as_str().and_then(|h| hosts.get(h));
        let host = match host {
            None => {
                results.insert(
                    key,
                    json!({"hostName": null, "status": "failed",
                           "exit_code": null, "stdout": "", "stderr": "",
                           "error": "主机不存在（可能已被删除）"}),
                );
                continue;
            }
            Some(h) => h.clone(),
        };
        let name = if host.is_object() {
            get(&host, "name").clone()
        } else {
            host.clone()
        };
        let outcome = hid
            .as_str()
            .and_then(|h| outcomes.get(h))
            .filter(|o| o.is_object())
            .cloned()
            .unwrap_or(json!({}));
        if matches!(get(&outcome, "kind").as_str(), Some("error") | Some("RemoteCommandError")) {
            let e = get(&outcome, "error");
            let t = if e.is_null() { String::new() } else { py_str(e) };
            results.insert(
                key,
                json!({"hostName": name, "status": "failed",
                       "exit_code": null, "stdout": "", "stderr": "",
                       "error": format!("<sanitized:{}>", t)}),
            );
        } else {
            let out_s = match get(&outcome, "stdout") {
                Value::Null => String::new(),
                Value::String(s) => truncate_str(s, OUTPUT_LIMIT),
                v => truncate_str(&py_str(v), OUTPUT_LIMIT),
            };
            let err_s = match get(&outcome, "stderr") {
                Value::Null => String::new(),
                Value::String(s) => truncate_str(s, OUTPUT_LIMIT),
                v => truncate_str(&py_str(v), OUTPUT_LIMIT),
            };
            results.insert(
                key,
                json!({"hostName": name, "status": "done",
                       "exit_code": get(&outcome, "exit"),
                       "stdout": out_s, "stderr": err_s, "error": null}),
            );
        }
    }
    if let Some(o) = batch.as_object_mut() {
        o.insert("results".into(), Value::Object(results));
        o.insert(
            "status".into(),
            json!(if stopped { "cancelled" } else { "done" }),
        );
        if stopped {
            o.insert("cancel_requested".into(), json!(true));
        }
    }
    json!({"batch": batch, "trace": trace})
}

fn batch_exec_route(i: &Value) -> Value {
    if !truthy(get(i, "available")) {
        return err(503, json!("批量命令不可用：tgbot 模块未就绪"));
    }
    if !truthy(get(i, "confirm")) {
        return err(400, json!("批量命令需要确认：请求体须含 confirm=true"));
    }
    let host_ids = arr(get(i, "host_ids"));
    if host_ids.is_empty() {
        return err(400, json!("请至少选一台主机"));
    }
    if host_ids.len() > 20 {
        return err(400, json!(format!("一次最多选 20 台主机，收到 {} 台", host_ids.len())));
    }
    let command = get(i, "command").as_str().unwrap_or("");
    if command.trim().is_empty() {
        return err(400, json!("命令不能为空"));
    }
    if truthy(get(i, "blocked")) {
        return err(
            400,
            json!(format!("危险命令，已拒绝执行：{}", py_str(get(i, "blocked")))),
        );
    }
    let missing = arr(get(i, "missing"));
    if !missing.is_empty() {
        let names: Vec<String> = missing.iter().map(py_str).collect();
        return err(404, json!(format!("主机不存在：{}", names.join(", "))));
    }
    let head: String = command.chars().take(200).collect();
    json!({"status": 202,
           "body": {"ok": true, "batchId": get(i, "batch_id"),
                    "status": "running", "hosts": host_ids.len()},
           "audit": {"action": "batch_exec", "username": get(i, "username"),
                     "detail": format!("hosts={} command={}",
                                        host_ids.len(),
                                        py_repr(&json!(head)))},
           "thread": {"daemon": true}})
}

fn batch_get_route(i: &Value) -> Value {
    let batch = get(i, "batch");
    if !batch.is_object() {
        return err(404, json!(format!("批量任务不存在：{}", py_str(get(i, "batch_id")))));
    }
    json!({"status": 200, "body": {"ok": true, "batch": public_view(batch)}})
}

fn batch_cancel_route(i: &Value) -> Value {
    let batch = get(i, "batch");
    let batch_id = if get(i, "batch_id").is_null() && batch.is_object() {
        get(batch, "id").clone()
    } else {
        get(i, "batch_id").clone()
    };
    if !batch.is_object() {
        return with_field(
            err(404, json!(format!("批量任务不存在：{}", py_str(&batch_id)))),
            "audit",
            Value::Null,
        );
    }
    let updated = cancel_copy(batch);
    json!({"status": 200,
           "body": {"ok": true, "batch": public_view(&updated)},
           "audit": {"action": "batch_cancel", "username": get(i, "username"),
                     "detail": format!("batch_id={}", py_str(&batch_id))}})
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "clear_bucket_cache" => clear_bucket_cache(i),
        "stream_upload" => stream_upload(i),
        "buckets_route" => buckets_route(i),
        "bucket_create_route" => bucket_create_route(i),
        "bucket_delete_route" => bucket_delete_route(i),
        "objects_route" => objects_route(i),
        "upload_route" => upload_route(i),
        "object_delete_route" => object_delete_route(i),
        "truncate_output" => truncate_output(i),
        "batch_create" => batch_create(i),
        "batch_get_cancel" => batch_get_cancel(i),
        "batch_public_view" => public_view(get(i, "batch")),
        "run_batch" => run_batch(i),
        "batch_exec_route" => batch_exec_route(i),
        "batch_get_route" => batch_get_route(i),
        "batch_cancel_route" => batch_cancel_route(i),
        "batch_import_fallback" => {
            if truthy(get(i, "import_ok")) {
                json!({"timeout": "<timeout>",
                       "remote_error": "RemoteCommandError",
                       "pattern": "<pattern>", "run": "<run>"})
            } else {
                json!({"timeout": 30, "remote_error": "Exception",
                       "pattern": null, "run": null})
            }
        }
        "object_batch_body_defaults" => json!({
            "create_bucket": {"name": null, "required": ["name"]},
            "batch_exec": {"host_ids": [], "command": "", "confirm": false}}),
        "object_batch_constants" => json!({
            "bucket_cache_ttl": 30, "upload_limit": UPLOAD_LIMIT,
            "upload_chunk_size": CHUNK, "batch_max_hosts": 20,
            "batch_output_limit": OUTPUT_LIMIT,
            "routes": [
                {"method": "GET", "path": "/api/objectstorage/buckets"},
                {"method": "POST", "path": "/api/objectstorage/buckets"},
                {"method": "DELETE",
                 "path": "/api/objectstorage/buckets/{bucket_name}"},
                {"method": "GET",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects"},
                {"method": "POST",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects"},
                {"method": "DELETE",
                 "path": "/api/objectstorage/buckets/{bucket_name}/objects/{object_name:path}"},
                {"method": "POST", "path": "/api/batch/exec"},
                {"method": "GET", "path": "/api/batch/{batch_id}"},
                {"method": "POST", "path": "/api/batch/{batch_id}/cancel"},
            ]}),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (ok, body, code) = match parsed {
        Err(_) => (false, json!({"code": "bad_json"}), 1),
        Ok(v) => {
            if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
                (false, json!({"code": "bad_schema_version"}), 1)
            } else {
                let op = v.get("op").and_then(|s| s.as_str()).unwrap_or("");
                let inp = v.get("input").cloned().unwrap_or(json!({}));
                if !inp.is_object() {
                    (false, json!({"code": "bad_input"}), 1)
                } else {
                    match dispatch(op, &inp) {
                        Some(r) => (true, r, 0),
                        None => (false, json!({"code": "unknown_op"}), 1),
                    }
                }
            }
        }
    };
    if ok {
        println!("{}", json!({"ok": true, "result": body}));
    } else {
        println!("{}", json!({"ok": false, "error": body}));
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stream_over_limit() {
        let r = dispatch("stream_upload", &json!({"chunks": ["aaaa", "bbbb"],
                                                  "limit": 5})).unwrap();
        assert_eq!(r["delete_tmp"], json!(true));
        assert_eq!(r["error"], json!("上传文件超过 0MB 上限"));
    }
    #[test]
    fn upload_too_big_413() {
        let r = dispatch("upload_route", &json!({"bucket_name": "b", "name": "o",
            "error_kind": "ValueError",
            "error_text": "上传文件超过 100MB 上限", "tmp_exists": true})).unwrap();
        assert_eq!(r["status"], json!(413));
        assert_eq!(r["delete_tmp"], json!(true));
    }
    #[test]
    fn run_batch_stop_cancels_pending() {
        let r = dispatch("run_batch", &json!({
            "batch": {"host_ids": ["h1", "h2"], "results": {},
                      "cancel_requested": false},
            "hosts": {"h1": "web", "h2": "db"},
            "outcomes": {"h1": {"kind": "done", "exit": 0,
                                "stdout": "ok", "stderr": ""}},
            "stop_at": 1})).unwrap();
        assert_eq!(r["batch"]["status"], json!("cancelled"));
        assert_eq!(r["batch"]["results"]["h2"]["status"], json!("cancelled"));
        assert_eq!(r["batch"]["results"]["h1"]["status"], json!("done"));
    }
    #[test]
    fn exec_validation_order() {
        let r = dispatch("batch_exec_route", &json!({"available": true,
            "confirm": false, "host_ids": [], "command": ""})).unwrap();
        assert_eq!(r["status"], json!(400));
        assert_eq!(r["body"]["error"],
                   json!("批量命令需要确认：请求体须含 confirm=true"));
    }
}
