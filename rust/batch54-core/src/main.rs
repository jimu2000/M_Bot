//! batch54 pure-logic core: web/routes/cloudreport+favorites+bark (VERSION 3.42).
//! stdin JSON {schema_version:1, op, input} -> stdout JSON envelope.
//! No network/file/env/time. Synthetic fake Bark values only. Shadow pool.
use serde_json::{json, Map, Value};
use std::io::Read;

const NOT_CONFIGURED: &str = "还没配齐：请先设置 Bark 地址和 32 位加密 Key。";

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
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => {
            if *b {
                1.0
            } else {
                0.0
            }
        }
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn text(v: &Value) -> String {
    v.as_str().map(|s| s.trim().to_string()).unwrap_or_default()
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
fn merged(payload: &Value) -> Value {
    let mut body = match payload.as_object() {
        Some(o) => o.clone(),
        None => {
            let mut m = Map::new();
            m.insert("result".into(), payload.clone());
            m
        }
    };
    body.insert("ok".into(), json!(true));
    Value::Object(body)
}
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn with_cfg(mut out: Value, cfg: &Map<String, Value>) -> Value {
    out.as_object_mut()
        .unwrap()
        .insert("cfg".into(), Value::Object(cfg.clone()));
    out
}

fn summarize_profile(i: &Value) -> Value {
    let instances = get(i, "instances").as_array().cloned().unwrap_or_default();
    let mut by_state = Map::new();
    let mut live: i64 = 0;
    for inst in &instances {
        let raw = get(inst, "lifecycle-state");
        let state = match raw.as_str() {
            Some(s) if !s.is_empty() => s.to_string(),
            _ if truthy(raw) => py_str(raw),
            _ => "UNKNOWN".to_string(),
        };
        let count = by_state.get(&state).and_then(|v| v.as_i64()).unwrap_or(0);
        by_state.insert(state.clone(), json!(count + 1));
        if state != "TERMINATING" && state != "TERMINATED" {
            live += 1;
        }
    }
    let volumes = get(i, "volumes").as_array().cloned().unwrap_or_default();
    let mut total_gb = json!(0);
    for vol in &volumes {
        let size = get(vol, "size-in-gbs");
        if size.is_number() {
            total_gb = match (total_gb.as_i64(), size.as_i64()) {
                (Some(a), Some(b)) => json!(a + b),
                _ => json!(num(&total_gb) + num(size)),
            };
        }
    }
    let a1 = get(i, "a1");
    let e2 = get(i, "e2");
    let pick = |src: &Value, keys: &[&str]| -> Value {
        let mut m = Map::new();
        for k in keys {
            m.insert(k.to_string(), get(src, k).clone());
        }
        Value::Object(m)
    };
    json!({
        "profile": get(i, "profile"),
        "profileLabel": get(i, "label"),
        "region": get(i, "region"),
        "instances": {"total": live, "byState": by_state},
        "volumes": {"count": volumes.len(), "totalGB": total_gb},
        "quota": {
            "a1": pick(a1, &["usedOcpu", "capOcpu", "usedMem", "capMem"]),
            "e2": pick(e2, &["count", "limit"]),
        },
    })
}

fn summarize_one(i: &Value) -> Value {
    let kind = get(i, "error_kind");
    if kind.as_str() == Some("OCIError") || kind.as_str() == Some("ValueError") {
        json!({"profile": get(i, "profile"), "profileLabel": get(i, "label"),
               "error": format!("<sanitized:{}>", py_str(get(i, "error_text")))})
    } else if truthy(kind) {
        json!({"raise": kind})
    } else {
        get(i, "group").clone()
    }
}

fn build_report(i: &Value) -> Value {
    let n = get(i, "profiles").as_array().map(|a| a.len()).unwrap_or(0);
    let groups = if n == 0 {
        json!([])
    } else if get(i, "groups").is_array() {
        get(i, "groups").clone()
    } else {
        json!([])
    };
    json!({
        "groups": groups,
        "generatedAtEpochSec": num(get(i, "now")) as i64,
        "execution": if n == 0 { "empty" } else if n == 1 { "single" } else { "parallel" },
        "max_workers": if n > 1 { n } else if n == 1 { 1 } else { 0 },
    })
}

fn report_route(i: &Value) -> Value {
    let entry = get(i, "entry");
    let mono = num(get(i, "monotonic"));
    if !truthy(get(i, "refresh")) && entry.is_object() && !entry.as_object().unwrap().is_empty()
        && mono < num(get(entry, "expires"))
    {
        json!({"status": 200, "body": merged(get(entry, "payload")), "cached": true})
    } else {
        json!({"status": 200, "body": merged(get(i, "payload")),
               "cached": false, "cache_expires": mono + 60.0})
    }
}

fn favorites_file(i: &Value) -> Value {
    let base = get(i, "data_dir").as_str().unwrap_or("").trim_end_matches('/');
    if base.is_empty() {
        json!("term_favorites.json")
    } else {
        json!(format!("{}/term_favorites.json", base))
    }
}

fn load_favorites(i: &Value) -> Value {
    let data = get(i, "data");
    let items = get(data, "items").as_array();
    if truthy(get(i, "load_error")) || !data.is_object() || items.is_none() {
        return json!({"version": 1, "items": []});
    }
    let kept: Vec<Value> = items
        .unwrap()
        .iter()
        .filter(|it| it.is_object() && truthy(get(it, "id")))
        .cloned()
        .collect();
    json!({"version": 1, "items": kept})
}

fn add_favorite(i: &Value) -> Value {
    let name = text(get(i, "name"));
    let command = text(get(i, "command"));
    if name.is_empty() {
        return json!([false, "收藏名称不能为空"]);
    }
    if command.is_empty() {
        return json!([false, "收藏命令不能为空"]);
    }
    if name.chars().count() > 100 {
        return json!([false, "收藏名称不能超过 100 个字符"]);
    }
    if command.chars().count() > 2000 {
        return json!([false, "收藏命令不能超过 2000 个字符"]);
    }
    let uuid = get(i, "uuid_hex").as_str().unwrap_or("");
    let id: String = uuid.chars().take(12).collect();
    let host = get(i, "host_id");
    let item = json!({"id": id, "name": name, "command": command,
                      "hostId": if truthy(host) { host.clone() } else { json!("") }});
    let mut items = get(i, "items").as_array().cloned().unwrap_or_default();
    items.push(item.clone());
    json!([true, item, items, true])
}

fn delete_favorite(i: &Value) -> Value {
    let items = get(i, "items").as_array().cloned().unwrap_or_default();
    let fid = get(i, "favorite_id");
    let kept: Vec<Value> = items
        .iter()
        .filter(|it| !(it.is_object() && get(it, "id") == fid))
        .cloned()
        .collect();
    let deleted = kept.len() != items.len();
    json!([deleted, kept, deleted])
}

fn favorites_routes(i: &Value) -> Value {
    match get(i, "kind").as_str() {
        Some("GET") => json!({"status": 200, "body": merged(get(i, "data"))}),
        Some("POST") => {
            if truthy(get(i, "error")) {
                err(400, get(i, "error").clone())
            } else {
                json!({"status": 201, "body": {"ok": true, "item": get(i, "item")}})
            }
        }
        Some("DELETE") => {
            if !truthy(get(i, "deleted")) {
                err(404, json!(format!("收藏不存在：{}", py_str(get(i, "favorite_id")))))
            } else {
                json!({"status": 200, "body": {"ok": true, "id": get(i, "favorite_id")}})
            }
        }
        _ => err(404, json!(format!("未知收藏操作：{}", py_str(get(i, "kind"))))),
    }
}

fn cfg_of(i: &Value) -> Map<String, Value> {
    get(i, "cfg").as_object().cloned().unwrap_or_default()
}
fn key_len(cfg: &Map<String, Value>) -> usize {
    cfg.get("key")
        .and_then(|v| v.as_str())
        .map(|s| s.chars().count())
        .unwrap_or(0)
}
fn status_body(cfg: &Map<String, Value>, configured: bool, url_masked: Value) -> Value {
    json!({"ok": true,
           "enabled": cfg.get("enabled").map(truthy).unwrap_or(false),
           "configured": configured,
           "url_masked": url_masked,
           "key_set": key_len(cfg) == 32})
}
fn derived_status(cfg: &Map<String, Value>) -> Value {
    let has_url = cfg.get("url").map(truthy).unwrap_or(false);
    status_body(
        cfg,
        has_url && key_len(cfg) == 32,
        if has_url { json!("<masked>") } else { json!("") },
    )
}

fn bark_config_route(i: &Value) -> Value {
    let url = text(get(i, "url"));
    let key = text(get(i, "key"));
    let mut cfg = cfg_of(i);
    if url.is_empty() && key.is_empty() {
        return with_cfg(err(400, json!("请至少填写 Bark 地址或加密 Key。")), &cfg);
    }
    if !url.is_empty() && !url.starts_with("http://") && !url.starts_with("https://") {
        return with_cfg(
            err(400, json!("地址格式不正确：请以 http:// 或 https:// 开头。")),
            &cfg,
        );
    }
    if !url.is_empty() && truthy(get(i, "blocked")) {
        let mut out = with_cfg(
            err(400, json!(format!("Bark 地址被拒绝：{}", py_str(get(i, "reason"))))),
            &cfg,
        );
        out.as_object_mut().unwrap().insert(
            "check".into(),
            json!({"allow_loopback": true, "fail_closed": true}),
        );
        return out;
    }
    if !key.is_empty() && key.chars().count() != 32 {
        return with_cfg(
            err(
                400,
                json!(format!(
                    "加密 Key 必须是 32 位（你填的是 {} 位）。",
                    key.chars().count()
                )),
            ),
            &cfg,
        );
    }
    if !url.is_empty() {
        cfg.insert("url".into(), json!(url));
    }
    if !key.is_empty() {
        cfg.insert("key".into(), json!(key));
    }
    if truthy(get(i, "save_error")) {
        return with_cfg(err(400, get(i, "save_error").clone()), &cfg);
    }
    with_cfg(
        json!({"status": 200, "body": derived_status(&cfg)}),
        &cfg,
    )
}

fn bark_toggle_route(i: &Value) -> Value {
    let mut cfg = cfg_of(i);
    if truthy(get(i, "enabled")) && !truthy(get(i, "configured")) {
        return with_cfg(err(400, json!(NOT_CONFIGURED)), &cfg);
    }
    cfg.insert("enabled".into(), json!(truthy(get(i, "enabled"))));
    if truthy(get(i, "save_error")) {
        return with_cfg(err(400, get(i, "save_error").clone()), &cfg);
    }
    let has_url = cfg.get("url").map(truthy).unwrap_or(false);
    with_cfg(
        json!({"status": 200,
               "body": status_body(&cfg, truthy(get(i, "configured")),
                                   if has_url { json!("<masked>") } else { json!("") })}),
        &cfg,
    )
}

fn b64_encode(raw: &[u8]) -> String {
    const T: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in raw.chunks(3) {
        let b = [
            chunk[0] as u32,
            *chunk.get(1).unwrap_or(&0) as u32,
            *chunk.get(2).unwrap_or(&0) as u32,
        ];
        let n = (b[0] << 16) | (b[1] << 8) | b[2];
        out.push(T[(n >> 18) as usize & 63] as char);
        out.push(T[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 {
            T[(n >> 6) as usize & 63] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            T[n as usize & 63] as char
        } else {
            '='
        });
    }
    out
}

fn bark_generate_route(i: &Value) -> Value {
    let mut cfg = cfg_of(i);
    cfg.insert("key".into(), get(i, "key").clone());
    if truthy(get(i, "save_error")) {
        let mut out = with_cfg(err(400, get(i, "save_error").clone()), &cfg);
        out.as_object_mut().unwrap().insert("audit".into(), Value::Null);
        out.as_object_mut().unwrap().insert("qr_png".into(), Value::Null);
        return out;
    }
    let qr = get(i, "qr_bytes").as_array().cloned().unwrap_or_default();
    let qr_png = if qr.is_empty() {
        Value::Null
    } else {
        let raw: Vec<u8> = qr.iter().map(|b| (num(b) as i64 & 0xFF) as u8).collect();
        json!(format!("data:image/png;base64,{}", b64_encode(&raw)))
    };
    let mut body = derived_status(&cfg);
    let bo = body.as_object_mut().unwrap();
    bo.insert("key".into(), get(i, "key").clone());
    bo.insert("one_time".into(), json!(true));
    bo.insert(
        "notice".into(),
        json!("Bark 加密 Key 只显示一次，请立即同步到 Bark App；本次响应之后面板不再返回该 Key。"),
    );
    bo.insert("qr_png".into(), qr_png.clone());
    let mut out = with_cfg(json!({"status": 200, "body": body}), &cfg);
    out.as_object_mut().unwrap().insert(
        "audit".into(),
        json!({"action": "bark_generate_key", "username": get(i, "user"),
               "detail": "Bark 加密 Key 已重新生成（仅本次响应显示一次）"}),
    );
    out.as_object_mut().unwrap().insert("qr_png".into(), qr_png);
    out
}

fn dispatch(op: &str, i: &Value) -> Option<Value> {
    Some(match op {
        "summarize_profile" => summarize_profile(i),
        "summarize_one" => summarize_one(i),
        "build_report" => build_report(i),
        "report_route" => report_route(i),
        "favorites_file" => favorites_file(i),
        "load_favorites" => load_favorites(i),
        "add_favorite" => add_favorite(i),
        "delete_favorite" => delete_favorite(i),
        "favorites_routes" => favorites_routes(i),
        "bark_status_payload" => status_body(
            &cfg_of(i),
            truthy(get(i, "configured")),
            get(i, "url_masked").clone(),
        ),
        "bark_config_route" => bark_config_route(i),
        "bark_toggle_route" => bark_toggle_route(i),
        "bark_generate_route" => bark_generate_route(i),
        "bark_test_route" => {
            if !truthy(get(i, "configured")) {
                err(400, json!(NOT_CONFIGURED))
            } else if !truthy(get(i, "ok")) {
                err(502, json!(format!("测试推送失败：{}", py_str(get(i, "err")))))
            } else {
                json!({"status": 200, "body": {"ok": true, "sent": true}})
            }
        }
        "route2_body_defaults" => json!({
            "favorite": {"name": null, "command": null, "hostId": null},
            "favorite_required": ["name", "command"],
            "bark_config": {"url": "", "key": ""},
            "bark_toggle": {"enabled": false},
        }),
        "route2_constants" => json!({
            "cache_seconds": 60,
            "excluded_states": ["TERMINATING", "TERMINATED"],
            "favorites_version": 1,
            "max_name": 100,
            "max_command": 2000,
            "bark_key_length": 32,
            "routes": [
                {"method": "GET", "path": "/api/cloud-report/summary"},
                {"method": "GET", "path": "/api/term-favorites"},
                {"method": "POST", "path": "/api/term-favorites"},
                {"method": "DELETE", "path": "/api/term-favorites/{favorite_id}"},
                {"method": "GET", "path": "/api/bark/status"},
                {"method": "POST", "path": "/api/bark/config"},
                {"method": "POST", "path": "/api/bark/toggle"},
                {"method": "POST", "path": "/api/bark/generate-key"},
                {"method": "POST", "path": "/api/bark/test"},
            ],
        }),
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
    fn summarize_excludes_terminated() {
        let r = dispatch(
            "summarize_profile",
            &json!({"profile": "DEFAULT", "instances": [
                {"lifecycle-state": "RUNNING"},
                {"lifecycle-state": "TERMINATED"}, {}],
                "volumes": [{"size-in-gbs": 50}, {"size-in-gbs": 47}]}),
        )
        .unwrap();
        assert_eq!(r["instances"]["total"], json!(2));
        assert_eq!(r["volumes"]["totalGB"], json!(97));
    }
    #[test]
    fn add_favorite_validation_order() {
        let r = dispatch("add_favorite", &json!({"name": "", "command": ""})).unwrap();
        assert_eq!(r[1], json!("收藏名称不能为空"));
    }
    #[test]
    fn bark_config_key_length() {
        let r = dispatch(
            "bark_config_route",
            &json!({"url": "", "key": "abc", "cfg": {}}),
        )
        .unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn bark_generate_qr_b64() {
        let r = dispatch(
            "bark_generate_route",
            &json!({"cfg": {"url": "https://bark.example.com"},
                    "key": "0123456789abcdef0123456789abcdef",
                    "qr_bytes": [137, 80, 78, 71], "user": "admin"}),
        )
        .unwrap();
        assert_eq!(r["body"]["qr_png"], json!("data:image/png;base64,iVBORw=="));
        assert_eq!(r["body"]["one_time"], json!(true));
    }
}
