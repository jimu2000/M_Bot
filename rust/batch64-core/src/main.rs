//! Batch64 pure-logic core: web/routes/firewall (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

const WIDE: &str = "⚠️ 来源为全部（0.0.0.0/0）：该端口将对全网放行，任何人都能访问，请确认这是你想要的。";
const KINDS: [&str; 4] = ["browser", "all", "server", "custom"];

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
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> &str { s(v).trim() }
fn err(status: i64, msg: Value) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn oci_err(text: &Value) -> Value {
    err(502, json!(format!("<oci_error:{}>", s(text))))
}
fn stage_error(inp: &Value, stages: &[&str]) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    if stages.contains(&stage) {
        if stage.ends_with("_oci") {
            return Some(oci_err(get(inp, "error_text")));
        }
        return Some(err(400, get(inp, "error_text").clone()));
    }
    None
}
fn target_label(ty: &Value, id: &Value) -> String {
    let kind = if s(ty) == "security_list" { "安全列表" } else { "NSG" };
    let raw = s(id);
    let tail: String = raw.chars().rev().take(8)
        .collect::<String>().chars().rev().collect();
    if tail.is_empty() { kind.into() } else { format!("{kind} …{tail}") }
}
fn preview_response(rule: Value, ty: Value, id: Value, normalized: Value,
                    summary: Value, shared: Value) -> Value {
    let label = target_label(&ty, &id);
    json!({"status": 200, "body": {"ok": true, "needs_confirm": true,
        "preview": {"target_type": ty, "target_id": id,
            "target_label": label, "rule": rule, "normalized": normalized,
            "summary": summary, "shared_warning": shared.clone()},
        "shared_warning": shared}})
}
fn validate_target(ty: &Value, id: &Value) -> Result<(String, String), Value> {
    let (t, i) = (strip(ty).to_string(), strip(id).to_string());
    if t != "security_list" && t != "nsg" {
        return Err(json!([false, 400,
            "target_type 非法（只支持 security_list / nsg）。"]));
    }
    if i.is_empty() {
        return Err(json!([false, 400,
            "缺少 target_id（要改规则的安全列表或 NSG）。"]));
    }
    Ok((t, i))
}
fn validate_call(raw: &Value, require_default: bool) -> Value {
    let r = obj(raw);
    let g = |k: &str| r.get(k).cloned().unwrap_or(Value::Null);
    let or_empty = |k: &str| {
        let v = g(k);
        if truthy(&v) { v } else { json!("") }
    };
    json!({"protocol": or_empty("protocol"), "port_min": g("port_min"),
        "port_max": g("port_max"), "source": or_empty("source"),
        "description": or_empty("description"),
        "icmp_type": g("icmp_type"), "icmp_code": g("icmp_code"),
        "stateless": truthy(&g("is_stateless")),
        "require_ports": r.get("require_ports").cloned()
            .unwrap_or(json!(require_default))})
}
fn body_target(body: &Map<String, Value>) -> Result<(String, String), Value> {
    validate_target(body.get("target_type").unwrap_or(&Value::Null),
                    body.get("target_id").unwrap_or(&Value::Null))
        .map_err(|v| {
            let a = v.as_array().unwrap();
            err(a[1].as_i64().unwrap_or(400), a[2].clone())
        })
}

fn op_target_label(inp: &Value) -> Value {
    json!(target_label(get(inp, "type"), get(inp, "id")))
}
fn op_preview_response(inp: &Value) -> Value {
    preview_response(get(inp, "rule").clone(), get(inp, "type").clone(),
        get(inp, "id").clone(), get(inp, "normalized").clone(),
        get(inp, "summary").clone(), get(inp, "shared").clone())
}
fn op_validate_target(inp: &Value) -> Value {
    match validate_target(get(inp, "type"), get(inp, "id")) {
        Ok((t, i)) => json!([true, t, i]),
        Err(v) => v,
    }
}
fn op_rule_from_delete(inp: &Value) -> Value {
    let call = validate_call(get(inp, "raw"), false);
    if truthy(get(inp, "error_text")) {
        let mut out = err(400, get(inp, "error_text").clone());
        out["call"] = call;
        return out;
    }
    json!({"status": 200, "rule": get(inp, "validated"), "call": call})
}
fn op_list_route(inp: &Value) -> Value {
    if let Some(e) = stage_error(inp, &["list_value", "list_oci"]) {
        return e;
    }
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    for (k, v) in obj(get(inp, "data")) { body.insert(k, v); }
    body.insert("profile".into(), get(inp, "profile").clone());
    let region = if truthy(get(inp, "cli_region")) {
        get(inp, "cli_region").clone()
    } else { get(inp, "region").clone() };
    body.insert("region".into(), region);
    json!({"status": 200, "body": body,
           "call": {"instance_id": get(inp, "instance")}})
}
fn op_add_route(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let (t, i) = match body_target(&body) { Ok(x) => x, Err(e) => return e };
    let call = validate_call(&Value::Object(body.clone()), true);
    if let Some(mut e) = stage_error(inp, &["validate_value"]) {
        e["call"] = call;
        return e;
    }
    if !truthy(body.get("confirmed").unwrap_or(&Value::Null)) {
        let normalized = if inp.get("normalized").is_some() {
            get(inp, "normalized").clone()
        } else { get(inp, "rule").clone() };
        let mut out = preview_response(get(inp, "rule").clone(), json!(t),
            json!(i), normalized, get(inp, "summary").clone(),
            get(inp, "shared").clone());
        out["call"] = call;
        return out;
    }
    if let Some(e) = stage_error(inp,
        &["resolve_value", "resolve_oci", "add_value", "add_oci"]) {
        return e;
    }
    let result = get(inp, "result");
    let added = if result.is_object() {
        result.get("rule").cloned().unwrap_or(Value::Null)
    } else { result.clone() };
    let profile = body.get("profile").cloned().unwrap_or(Value::Null);
    json!({"status": 200, "body": {"ok": true, "added": added,
        "target_type": t, "target_id": i,
        "target_label": target_label(&json!(t), &json!(i)),
        "summary": get(inp, "summary"),
        "shared_warning": get(inp, "shared")},
        "call": {"profile": if truthy(&profile) { profile } else { Value::Null },
                 "validate": call}})
}
fn op_delete_route(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let (t, i) = match body_target(&body) { Ok(x) => x, Err(e) => return e };
    let raw = body.get("rule").cloned().unwrap_or(Value::Null);
    let (rule, rule_id, preview);
    if t == "security_list" {
        if let Some(mut e) = stage_error(inp, &["validate_value"]) {
            e["call"] = validate_call(&raw, false);
            return e;
        }
        rule = get(inp, "rule").clone();
        rule_id = Value::Null;
        preview = get(inp, "rule").clone();
    } else {
        rule = Value::Null;
        let rid = strip(body.get("rule_id").unwrap_or(&Value::Null)).to_string();
        if rid.is_empty() {
            return err(400, json!("删除 NSG 规则时必须提供 rule_id。"));
        }
        if !get(inp, "preview_rule").is_null() {
            preview = get(inp, "preview_rule").clone();
        } else {
            let r = obj(&raw);
            let has = truthy(r.get("protocol").unwrap_or(&Value::Null))
                && truthy(r.get("source").unwrap_or(&Value::Null));
            if has && s(get(inp, "error_stage")) != "validate_value" {
                let mut p = r;
                p.insert("id".into(), json!(rid));
                preview = Value::Object(p);
            } else {
                preview = json!({"id": rid, "protocol": "all", "source": "",
                                 "source-type": "CIDR_BLOCK"});
            }
        }
        rule_id = json!(rid);
    }
    if !truthy(body.get("confirmed").unwrap_or(&Value::Null)) {
        return preview_response(preview.clone(), json!(t), json!(i),
            preview, get(inp, "summary").clone(), get(inp, "shared").clone());
    }
    if let Some(e) = stage_error(inp, &["delete_value", "delete_oci"]) {
        return e;
    }
    json!({"status": 200, "body": {"ok": true,
        "removed": get(inp, "result"), "target_type": t, "target_id": i,
        "target_label": target_label(&json!(t), &json!(i)),
        "summary": get(inp, "summary"), "describe": preview,
        "shared_warning": get(inp, "shared")},
        "call": {"rule": rule, "rule_id": rule_id}})
}
fn op_allow_route(inp: &Value) -> Value {
    let body = obj(get(inp, "body"));
    let bg = |k: &str| body.get(k).cloned().unwrap_or(Value::Null);
    if strip(&bg("instance_id")).is_empty() {
        return err(400, json!("缺少 instance_id。"));
    }
    if bg("port").is_null() {
        return err(400, json!("缺少 port（要放行的端口）。"));
    }
    let kind = strip(&bg("source_kind")).to_string();
    if !kind.is_empty() && !KINDS.contains(&kind.as_str()) {
        return err(400, json!(
            "source_kind 非法（只支持 browser / all / server / custom）。"));
    }
    if let Some(e) = stage_error(inp, &["resolve_value"]) { return e; }
    let source_in = strip(&bg("source")).to_string();
    let mut kind_final = if !kind.is_empty() { kind } else if !source_in.is_empty() {
        "custom".into()
    } else { "browser".into() };
    let mut resolved = get(inp, "source").clone();
    if !truthy(&resolved) {
        resolved = match kind_final.as_str() {
            "all" => json!("0.0.0.0/0"),
            "browser" => get(inp, "client_ip").clone(),
            "custom" => json!(source_in),
            _ => json!("<server_ip>"),
        };
    }
    let mut t = strip(&bg("target_type")).to_string();
    let mut i = strip(&bg("target_id")).to_string();
    if t.is_empty() != i.is_empty() {
        return err(400, json!("target_type 与 target_id 须同时提供或同时不提供。"));
    }
    if !t.is_empty() && t != "security_list" && t != "nsg" {
        return err(400, json!("target_type 非法（只支持 security_list / nsg）。"));
    }
    if let Some(e) = stage_error(inp, &["preview_value", "preview_oci"]) {
        return e;
    }
    let preview = obj(get(inp, "preview"));
    let pg = |k: &str| preview.get(k).cloned().unwrap_or(Value::Null);
    let rule = pg("rule");
    if truthy(&pg("source_kind")) { kind_final = s(&pg("source_kind")).into(); }
    if truthy(&pg("target_type")) { t = s(&pg("target_type")).into(); }
    if truthy(&pg("target_id")) { i = s(&pg("target_id")).into(); }
    let already = truthy(&pg("already"));
    let summary = if preview.contains_key("summary") { pg("summary") }
        else { get(inp, "summary").clone() };
    let shared = if preview.contains_key("shared_warning") {
        pg("shared_warning")
    } else { get(inp, "shared").clone() };
    let wide = s(&resolved) == "0.0.0.0/0";
    let tval = if t.is_empty() { Value::Null } else { json!(t) };
    let ival = if i.is_empty() { Value::Null } else { json!(i) };
    if !truthy(&bg("confirmed")) {
        let normalized = if preview.contains_key("normalized") {
            pg("normalized")
        } else { rule.clone() };
        let mut out = preview_response(rule, tval, ival, normalized,
            summary, shared);
        for key in ["preview", ""] {
            let boxv = if key.is_empty() {
                out["body"].as_object_mut().unwrap()
            } else {
                out["body"]["preview"].as_object_mut().unwrap()
            };
            boxv.insert("already".into(), json!(already));
            boxv.insert("source_kind".into(), json!(kind_final));
            boxv.insert("resolved_source".into(), resolved.clone());
            if wide {
                boxv.insert("wide_open_warning".into(), json!(WIDE));
            }
        }
        return out;
    }
    let mut base = json!({"ok": true, "target_type": tval,
        "target_id": ival,
        "target_label": target_label(&json!(t), &json!(i)),
        "summary": summary, "source_kind": kind_final,
        "resolved_source": resolved, "shared_warning": shared});
    if already {
        base["already"] = json!(true);
        base["rule"] = rule;
        return json!({"status": 200, "body": base, "write": false});
    }
    if let Some(e) = stage_error(inp, &["allow_value", "allow_oci"]) {
        return e;
    }
    let result = get(inp, "result");
    if result.is_object() {
        base["already"] = json!(truthy(
            result.get("already").unwrap_or(&Value::Null)));
        base["rule"] = result.get("rule").cloned()
            .unwrap_or_else(|| result.clone());
    } else {
        base["already"] = json!(truthy(result));
        base["rule"] = rule;
    }
    json!({"status": 200, "body": base, "write": true})
}
fn op_defaults(_inp: &Value) -> Value {
    json!({
        "add": {"target_type": "", "target_id": "", "protocol": "",
            "source": "", "description": "", "profile": "",
            "port_min": null, "port_max": null, "icmp_type": null,
            "icmp_code": null, "region": null, "is_stateless": false,
            "confirmed": false},
        "delete": {"target_type": "", "target_id": "", "profile": "",
            "rule_id": null, "rule": null, "region": null,
            "confirmed": false},
        "allow": {"instance_id": "", "source_kind": "", "profile": "",
            "port": null, "source": null, "target_type": null,
            "target_id": null, "region": null, "confirmed": false},
        "required": []})
}
fn op_constants(_inp: &Value) -> Value {
    json!({"targets": ["security_list", "nsg"], "kinds": KINDS,
        "all_source": "0.0.0.0/0", "wide_open_warning": WIDE,
        "routes": [
            {"method": "GET", "path": "/api/firewall/list"},
            {"method": "POST", "path": "/api/firewall/add"},
            {"method": "POST", "path": "/api/firewall/delete"},
            {"method": "POST", "path": "/api/firewall/allow"}]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "target_label" => op_target_label(inp),
        "preview_response" => op_preview_response(inp),
        "validate_target" => op_validate_target(inp),
        "rule_from_delete" => op_rule_from_delete(inp),
        "firewall_list_route" => op_list_route(inp),
        "firewall_add_route" => op_add_route(inp),
        "firewall_delete_route" => op_delete_route(inp),
        "firewall_allow_route" => op_allow_route(inp),
        "firewall_body_defaults" => op_defaults(inp),
        "firewall_constants" => op_constants(inp),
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
                        "code": "bad_input", "message": "input must be object"}}))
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
    fn label() {
        assert_eq!(target_label(&json!("security_list"),
            &json!("ocid1.securitylist.oc1..aaaaaaaatail1234")),
            "安全列表 …tail1234");
    }
    #[test]
    fn validate() {
        assert!(validate_target(&json!(" nsg "), &json!(" x ")).is_ok());
        assert!(validate_target(&json!("bad"), &json!("x")).is_err());
    }
    #[test]
    fn allow_wide() {
        let out = op_allow_route(&json!({"body": {"instance_id": "i",
            "port": 22, "source_kind": "all"},
            "preview": {"rule": {}, "target_type": "nsg",
                        "target_id": "n1"}}));
        assert_eq!(out["body"]["wide_open_warning"], json!(WIDE));
    }
    #[test]
    fn defaults() {
        assert_eq!(op_defaults(&json!({}))["add"]["confirmed"], json!(false));
    }
}
