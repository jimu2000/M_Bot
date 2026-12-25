//! Batch68 pure-logic core: web/routes/quota (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Token presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const TTL: f64 = 30.0;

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
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn int_if_whole(x: f64) -> Value {
    if x == x.trunc() && x.abs() < 9.0e15 { json!(x as i64) } else { json!(x) }
}
fn entries(cache: &Value) -> Vec<Value> { arr(cache) }
fn key_of(e: &Value) -> Option<Value> {
    let k = get(e, "key");
    if k.is_array() { Some(k.clone()) } else { None }
}
fn key_val(e: &Value) -> Value {
    key_of(e).unwrap_or(Value::Null)
}

fn op_clear(inp: &Value) -> Value {
    let profile = get(inp, "profile").clone();
    let mut kept = Vec::new();
    for e in entries(get(inp, "cache")) {
        if profile.is_null() { continue; }
        if let Some(k) = key_of(&e) {
            if k.as_array().map(|a| !a.is_empty() && a[0] == profile)
                .unwrap_or(false) { continue; }
        }
        kept.push(e);
    }
    json!({"clear_oci_cache": profile, "cache": kept})
}
fn op_cache_get(inp: &Value) -> Value {
    if truthy(get(inp, "refresh")) { return Value::Null; }
    let key = get(inp, "key").clone();
    let now = num(get(inp, "now"));
    for e in entries(get(inp, "cache")) {
        if e.is_object() && key_val(&e) == key
            && now < num(get(&e, "expires")) {
            return get(&e, "payload").clone();
        }
    }
    Value::Null
}
fn op_cache_put(inp: &Value) -> Value {
    let key = get(inp, "key").clone();
    let expires = num(get(inp, "now")) + TTL;
    let mut kept: Vec<Value> = entries(get(inp, "cache")).into_iter()
        .filter(|e| key_val(e) != key).collect();
    kept.push(json!({"key": key, "expires": int_if_whole(expires),
                     "payload": get(inp, "payload")}));
    json!({"cache": kept, "expires": int_if_whole(expires), "ttl": 30})
}
fn err_route(stage: &str, text: &Value) -> Value {
    if stage.ends_with("_oci") {
        json!({"status": 502, "body": {"ok": false,
            "error": format!("<oci_error:{}>", s(text))}})
    } else {
        json!({"status": 400, "body": {"ok": false, "error": s(text)}})
    }
}
fn route(inp: &Value, kind: &str, body: Value, call: Value) -> Value {
    let profile_name = if truthy(get(inp, "profile")) {
        get(inp, "profile").clone()
    } else { get(inp, "default").clone() };
    let region = if truthy(get(inp, "cli_region")) {
        get(inp, "cli_region").clone()
    } else { get(inp, "region").clone() };
    let stage = s(get(inp, "error_stage")).to_string();
    if stage == "resolve_value" || stage == "resolve_oci" {
        return err_route(&stage, get(inp, "error_text"));
    }
    let key = json!([profile_name, region, kind]);
    let cached = get(inp, "cached");
    if !cached.is_null() {
        return json!({"status": 200, "body": cached, "cached": true,
                      "cache_key": key});
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    json!({"status": 200, "body": body, "cached": false,
           "cache_key": key, "cache_put": true, "call": call})
}
fn profile_name(inp: &Value) -> Value {
    if truthy(get(inp, "profile")) { get(inp, "profile").clone() }
    else { get(inp, "default").clone() }
}
fn op_summary(inp: &Value) -> Value {
    let refresh = truthy(get(inp, "refresh"));
    let body = json!({"ok": true, "profile": profile_name(inp),
        "profileLabel": get(inp, "label"),
        "summary": get(inp, "summary")});
    route(inp, "summary", body,
          json!({"instances_refresh": refresh,
                 "volumes_refresh": refresh}))
}
fn or0(v: &Value) -> Value {
    if truthy(v) { v.clone() } else { json!(0) }
}
fn pick<'a>(o: &'a Value, keys: &[&str]) -> &'a Value {
    for k in keys {
        if let Some(v) = o.get(*k) { return v; }
    }
    &Value::Null
}
fn format_a1(usage_in: &Value) -> Value {
    let usage = if usage_in.is_object() { usage_in.clone() }
        else { json!({}) };
    let cap_ocpu = or0(pick(&usage, &["cap_ocpu", "capOcpu"]));
    let used_ocpu = or0(pick(&usage, &["used_ocpu", "usedOcpu"]));
    let cap_mem = or0(pick(&usage, &["cap_mem", "capMem"]));
    let used_mem = or0(pick(&usage, &["used_mem", "usedMem"]));
    let over_ocpu = (num(&used_ocpu) - num(&cap_ocpu)).max(0.0);
    let over_mem = (num(&used_mem) - num(&cap_mem)).max(0.0);
    let mut instances = Vec::new();
    for inst in arr(get(&usage, "instances")) {
        if !inst.is_object() { continue; }
        let name = ["name", "display_name", "display-name"].iter()
            .map(|k| get(&inst, k)).find(|v| truthy(v))
            .cloned().unwrap_or(Value::Null);
        let mem = ["memoryInGBs", "memory_gb", "memory-in-gbs"].iter()
            .map(|k| get(&inst, k)).find(|v| truthy(v))
            .cloned().unwrap_or(Value::Null);
        let state = ["state", "lifecycle-state"].iter()
            .map(|k| get(&inst, k)).find(|v| truthy(v))
            .cloned().unwrap_or_else(|| json!("RUNNING"));
        instances.push(json!({"id": get(&inst, "id"), "name": name,
            "ocpus": or0(get(&inst, "ocpus")),
            "memoryInGBs": or0(&mem), "state": state}));
    }
    json!({"capOcpu": cap_ocpu, "usedOcpu": used_ocpu,
        "overOcpu": int_if_whole(over_ocpu), "capMem": cap_mem,
        "usedMem": used_mem, "overMem": int_if_whole(over_mem),
        "over": over_ocpu > 0.0 || over_mem > 0.0,
        "instances": instances})
}
fn op_format_a1(inp: &Value) -> Value { format_a1(get(inp, "usage")) }
fn op_a1(inp: &Value) -> Value {
    let refresh = truthy(get(inp, "refresh"));
    let body = json!({"ok": true, "profile": profile_name(inp),
        "a1": format_a1(get(inp, "usage"))});
    route(inp, "a1", body, json!({"instances_refresh": refresh}))
}
fn op_health(inp: &Value) -> Value {
    let refresh = truthy(get(inp, "refresh"));
    let health = if inp.get("health").is_some() {
        get(inp, "health").clone()
    } else { get(inp, "result").clone() };
    let body = json!({"ok": true, "profile": profile_name(inp),
        "health": health});
    route(inp, "a1-health", body, json!({"instances_refresh": refresh}))
}
fn op_audit_helpers(inp: &Value) -> Value {
    json!({"resolve_profile": get(inp, "profile"),
        "instances": {"cached": true,
                      "refresh": truthy(get(inp, "refresh"))}})
}
fn op_notify(inp: &Value) -> Value {
    let allowed = arr(get(inp, "allowed"));
    let chat = if truthy(get(inp, "bark_chat")) {
        get(inp, "bark_chat").clone()
    } else if !allowed.is_empty() { allowed[0].clone() }
    else { Value::Null };
    if !truthy(get(inp, "token_present")) || !truthy(&chat) {
        return json!({"sent": false, "skipped": true, "chat_id": chat,
                      "group": "a1-downscale"});
    }
    let error = get(inp, "error");
    let warning = if truthy(error) {
        if error.is_string() { error.clone() } else { json!("Exception") }
    } else { Value::Null };
    json!({"sent": !truthy(error), "skipped": false, "chat_id": chat,
        "group": "a1-downscale", "title": get(inp, "title"),
        "body": get(inp, "body"), "warning": warning})
}
fn op_run_downscale(inp: &Value) -> Value {
    let label = get(inp, "label").clone();
    if truthy(get(inp, "error_stage")) {
        let exc = s(get(inp, "error_text")).to_string();
        return json!({
            "task_id": get(inp, "task_id"),
            "profile": get(inp, "profile"),
            "append_log": [format!("批量降配启动失败：{exc}")],
            "status": "failed",
            "result": {"status": "failed", "total": 0, "success": 0,
                "fail": 0, "skipped": 0, "done": [],
                "failed": [{"name": label, "error": exc}],
                "skipped": []},
            "notify": {"title": "⚠️ A1 批量降配未开始",
                "body": format!("账号 {}：连接失败（{exc}），未降配任何实例。",
                                py_str(&label)),
                "group": "a1-downscale"}});
    }
    let result = if get(inp, "result").is_object() {
        get(inp, "result").clone()
    } else { json!({}) };
    let status = if truthy(get(&result, "status")) {
        get(&result, "status").clone()
    } else { json!("done") };
    json!({"task_id": get(inp, "task_id"),
        "profile": get(inp, "profile"), "append_log": [],
        "plan": get(inp, "plan"), "status": status,
        "result": result, "clear_cache": get(inp, "profile"),
        "execute": {"progress": true, "notify": true,
                    "stop_event": true},
        "set_result": true})
}
fn op_audit(inp: &Value) -> Value {
    let cached = get(inp, "cached");
    if !cached.is_null() {
        return json!({"status": 200, "body": cached, "cached": true,
                      "cache_key": ["a1-audit"]});
    }
    let mut names: Vec<String> = arr(get(inp, "profiles")).iter()
        .map(py_str).collect();
    names.sort();
    let result = if get(inp, "result").is_object() {
        get(inp, "result").clone()
    } else { json!({}) };
    json!({"status": 200,
        "body": {"ok": true, "summary": get(&result, "summary"),
                 "accounts": get(&result, "accounts")},
        "cached": false, "cache_key": ["a1-audit"], "cache_put": true,
        "call": {"profiles": names, "resolver": "resolve_profile",
                 "label": true,
                 "instances_refresh": truthy(get(inp, "refresh"))}})
}
fn bad(msg: String) -> Value {
    json!({"status": 400, "body": {"ok": false, "error": msg}})
}
fn op_batch(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let bget = |k: &str| body.get(k).cloned().unwrap_or(Value::Null);
    if !truthy(&bget("confirm")) {
        return bad("批量降配需要确认：请求体须含 confirm=true（降配会重启运行中的实例）".into());
    }
    let profile = if truthy(&bget("profile")) { bget("profile") }
        else { get(inp, "default").clone() };
    let profiles = get(inp, "profiles");
    let known = profiles.as_array()
        .map(|a| a.iter().any(|p| *p == profile)).unwrap_or(false);
    if !known {
        return bad(format!("未知账号：{}", py_str(&profile)));
    }
    let ocpu = if bget("target_ocpu").is_null() { json!(4) }
        else { bget("target_ocpu") };
    let memory = if bget("target_memory").is_null() { json!(24) }
        else { bget("target_memory") };
    if num(&ocpu) < 1.0 || num(&memory) < 1.0 {
        return bad("目标 OCPU 与目标内存都必须大于 0".into());
    }
    if num(&memory) < num(&ocpu) {
        return bad("目标内存（GB）不能小于目标 OCPU 数（A1.Flex 要求每台内存 GB 数不小于其 OCPU 数）".into());
    }
    let stage = s(get(inp, "error_stage")).to_string();
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let plan = if get(inp, "plan").is_object() {
        get(inp, "plan").clone()
    } else { json!({}) };
    let reason = if truthy(get(&plan, "reason")) {
        get(&plan, "reason").clone()
    } else { json!("") };
    if !truthy(get(&plan, "feasible")) {
        return bad(s(&reason).to_string());
    }
    let actions = arr(get(&plan, "actions"));
    if actions.is_empty() {
        return json!({"status": 200, "body": {"ok": true, "task": null,
            "profile": profile, "plan": plan, "message": reason}});
    }
    let label = if truthy(get(inp, "label")) {
        get(inp, "label").clone()
    } else { profile.clone() };
    let n = actions.len();
    json!({"status": 200,
        "audit": {"action": "a1_batch_downscale",
            "username": get(inp, "username"),
            "detail": format!("{}（{}）{} 台 A1 降配到 {} 核/{}GB（只降配、不删除）",
                py_str(&profile), py_str(&label), n,
                py_str(&ocpu), py_str(&memory))},
        "create": {"type": "a1_batch_downscale",
            "detail": format!("A1 批量降配（{}）：{} 台 → {} 核/{}GB",
                py_str(&label), n, py_str(&ocpu), py_str(&memory)),
            "label": format!("A1 批量降配（{}）", py_str(&label))},
        "thread": {"daemon": true},
        "body": {"ok": true, "task": get(inp, "task_id"),
            "profile": profile, "plan": plan,
            "message": "批量降配已开始：运行中实例降配时会重启；只降配、不删除任何实例；容量不足时后台自动重试，完成后通过 Telegram 与 Bark 通知。进度见任务页。"}})
}
fn op_can_launch(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let bget = |k: &str| body.get(k).cloned().unwrap_or(Value::Null);
    let profile = profile_name(inp);
    let region = if truthy(get(inp, "cli_region")) {
        get(inp, "cli_region").clone()
    } else { get(inp, "region").clone() };
    let memory = if body.contains_key("memory_gb") {
        bget("memory_gb")
    } else { bget("memory") };
    let key = json!([profile, region, "can-launch", bget("shape"),
                     bget("ocpus"), memory]);
    let stage = s(get(inp, "error_stage")).to_string();
    if stage == "resolve_value" || stage == "resolve_oci" {
        return err_route(&stage, get(inp, "error_text"));
    }
    let cached = get(inp, "cached");
    if !cached.is_null() {
        return json!({"status": 200, "body": cached, "cached": true,
                      "cache_key": key});
    }
    if !stage.is_empty() {
        return err_route(&stage, get(inp, "error_text"));
    }
    let can = if inp.get("can_launch").is_some() {
        get(inp, "can_launch").clone()
    } else { get(inp, "ok").clone() };
    json!({"status": 200,
        "body": {"ok": true, "can_launch": truthy(&can),
                 "reason": get(inp, "reason")},
        "cached": false, "cache_key": key, "cache_put": true,
        "call": {"can_launch": true,
                 "refresh": truthy(get(inp, "refresh"))}})
}
fn op_defaults() -> Value {
    json!({"can_launch": {"shape": null, "ocpus": 0, "memory_gb": 0,
                          "required": ["shape"]},
           "batch_downscale": {"profile": "", "target_ocpu": 4,
                               "target_memory": 24, "confirm": false}})
}
fn op_constants() -> Value {
    json!({"ttl": 30, "routes": [
        {"method": "GET", "path": "/api/quota/summary"},
        {"method": "GET", "path": "/api/quota/a1"},
        {"method": "GET", "path": "/api/quota/a1/health"},
        {"method": "GET", "path": "/api/quota/a1/audit"},
        {"method": "POST", "path": "/api/quota/a1/batch-downscale"},
        {"method": "POST", "path": "/api/quota/can-launch"}]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "clear_quota_cache" => op_clear(inp),
        "quota_cache_get" => op_cache_get(inp),
        "quota_cache_put" => op_cache_put(inp),
        "quota_summary_route" => op_summary(inp),
        "format_a1" => op_format_a1(inp),
        "a1_route" => op_a1(inp),
        "a1_health_route" => op_health(inp),
        "audit_helpers" => op_audit_helpers(inp),
        "notify_downscale" => op_notify(inp),
        "run_downscale" => op_run_downscale(inp),
        "a1_audit_route" => op_audit(inp),
        "batch_downscale_route" => op_batch(inp),
        "can_launch_route" => op_can_launch(inp),
        "quota_body_defaults" => op_defaults(),
        "quota_constants" => op_constants(),
        _ => return None,
    })
}

fn main() {
    let mut text = String::new();
    let _ = std::io::stdin().read_to_string(&mut text);
    if text.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&text);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false,
            "error": {"code": "bad_json", "message": "invalid json"}})),
        Ok(v) => {
            if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {
                    "code": "bad_schema_version",
                    "message": "schema_version must be 1"}}))
            } else {
                let op = s(v.get("op").unwrap_or(&Value::Null)).to_string();
                let inp = v.get("input").cloned().unwrap_or(json!({}));
                if !inp.is_object() {
                    (1, json!({"ok": false, "error": {
                        "code": "bad_input",
                        "message": "input must be object"}}))
                } else {
                    match dispatch(&op, &inp) {
                        Some(result) => (0, json!({"ok": true,
                            "result": result})),
                        None => (1, json!({"ok": false, "error": {
                            "code": "unknown_op", "message": op}})),
                    }
                }
            }
        }
    };
    println!("{}", serde_json::to_string(&out).unwrap());
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cache_roundtrip() {
        let put = op_cache_put(&json!({"cache": [], "key": ["p", "r"],
            "payload": {"x": 1}, "now": 100}));
        let got = op_cache_get(&json!({"cache": put["cache"],
            "key": ["p", "r"], "now": 120}));
        assert_eq!(got, json!({"x": 1}));
        let expired = op_cache_get(&json!({"cache": put["cache"],
            "key": ["p", "r"], "now": 200}));
        assert_eq!(expired, Value::Null);
    }
    #[test]
    fn a1_over() {
        let out = format_a1(&json!({"cap_ocpu": 4, "used_ocpu": 6,
            "cap_mem": 24, "used_mem": 20, "instances": []}));
        assert_eq!(out["overOcpu"], json!(2));
        assert_eq!(out["over"], json!(true));
    }
    #[test]
    fn batch_needs_confirm() {
        let out = op_batch(&json!({"body": {}, "profiles": ["p"],
            "default": "p"}));
        assert_eq!(out["status"], json!(400));
    }
    #[test]
    fn constants() {
        assert_eq!(op_constants()["ttl"], json!(30));
        assert_eq!(op_defaults()["batch_downscale"]["target_ocpu"],
                   json!(4));
    }
}
