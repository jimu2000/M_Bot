//! Batch61 pure-logic core: web/routes/volumes (VERSION 3.42 mirror).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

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
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn key_str(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        Value::Number(n) => py_num(n),
        other => other.to_string(),
    }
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
fn or_val<'a>(a: &'a Value, b: &'a Value) -> &'a Value {
    if truthy(a) { a } else { b }
}

fn err_resp(stage: &Value, text: &Value) -> Value {
    let st = stage.as_str().unwrap_or("");
    if st.ends_with("_oci") {
        json!({"status": 502, "body": {"ok": false,
               "error": format!("<oci_error:{}>",
                                text.as_str().unwrap_or(""))}})
    } else {
        json!({"status": 400, "body": {"ok": false, "error": text}})
    }
}

fn clear_volumes_cache(inp: &Value) -> Value {
    let profile = get(inp, "profile");
    if profile.is_null() {
        return json!([]);
    }
    let mut out = Vec::new();
    for e in arr(get(inp, "cache")) {
        let key = get(&e, "key").clone();
        if let Some(k) = key.as_array() {
            if !k.is_empty() && &k[0] == profile {
                continue;
            }
        }
        out.push(e);
    }
    Value::Array(out)
}

fn attachment_map(inp: &Value) -> Value {
    let mut ads: Vec<Value> = Vec::new();
    for v in arr(get(inp, "volumes")) {
        let ad = get(&v, "availability-domain").clone();
        if truthy(&ad) && !ads.contains(&ad) {
            ads.push(ad);
        }
    }
    let results = obj(get(inp, "results"));
    let mut mapping = Map::new();
    for ad in &ads {
        let entry = results
            .get(&key_str(ad))
            .cloned()
            .unwrap_or(Value::Null);
        if truthy(get(&entry, "error")) {
            continue;
        }
        for att in arr(get(&entry, "attachments")) {
            if att.is_object() {
                mapping.insert(key_str(get(&att, "boot-volume-id")), att);
            }
        }
    }
    json!({"ads": ads, "attachments": mapping})
}

fn instance_name_map(inp: &Value) -> Value {
    if truthy(get(inp, "error")) {
        return json!({});
    }
    let mut out = Map::new();
    for inst in arr(get(inp, "instances")) {
        if inst.is_object() {
            out.insert(key_str(get(&inst, "id")),
                       get(&inst, "display-name").clone());
        }
    }
    Value::Object(out)
}

fn format_volume_value(volume: &Value, attachment: &Value,
                       instance_name: &Value) -> Value {
    let att = if attachment.is_object() { Some(attachment) } else { None };
    let att_state = att.map(|a| get(a, "lifecycle-state").clone())
        .unwrap_or(Value::Null);
    let att_instance = att.map(|a| get(a, "instance-id").clone())
        .unwrap_or(Value::Null);
    let instance_id = or_val(&att_instance, get(volume, "instance-id"))
        .clone();
    let attached = matches!(att_state.as_str(),
                            Some("ATTACHED") | Some("ATTACHING"));
    json!({
        "volumeId": get(volume, "id"),
        "attachmentId": att.map(|a| get(a, "id").clone())
            .unwrap_or(Value::Null),
        "displayName": get(volume, "display-name"),
        "sizeInGBs": get(volume, "size-in-gbs"),
        "vpusPerGB": get(volume, "vpus-per-gb"),
        "lifecycleState": get(volume, "lifecycle-state"),
        "instanceId": instance_id,
        "instanceName": instance_name,
        "attached": attached,
        "attachmentState": att_state,
        "availabilityDomain": get(volume, "availability-domain"),
        "timeCreated": get(volume, "time-created"),
        "id": get(volume, "id"),
        "display-name": get(volume, "display-name"),
        "size-in-gbs": get(volume, "size-in-gbs"),
        "vpus-per-gb": get(volume, "vpus-per-gb"),
        "lifecycle-state": get(volume, "lifecycle-state"),
        "availability-domain": get(volume, "availability-domain"),
        "time-created": get(volume, "time-created"),
    })
}

fn format_volumes(inp: &Value) -> Value {
    let attachments = obj(get(inp, "attachments"));
    let names = obj(get(inp, "names"));
    let mut out = Vec::new();
    for vol in arr(get(inp, "volumes")) {
        let att = attachments.get(&key_str(get(&vol, "id")))
            .cloned().unwrap_or(Value::Null);
        let att = if att.is_object() { att } else { Value::Null };
        let att_instance = if att.is_object() {
            get(&att, "instance-id").clone()
        } else {
            Value::Null
        };
        let instance_id = or_val(&att_instance, get(&vol, "instance-id"))
            .clone();
        let name = names.get(&key_str(&instance_id)).cloned()
            .unwrap_or(Value::Null);
        out.push(format_volume_value(&vol, &att, &name));
    }
    json!({"workers": 2, "volumes": out})
}

fn cache_lookup(cache: &[Value], key: &Value, now: f64) -> Option<Value> {
    for e in cache {
        if get(e, "key") == key && now < num(get(e, "expires")) {
            return Some(e.clone());
        }
    }
    None
}

fn expires_value(now_v: &Value) -> Value {
    if let Some(i) = now_v.as_i64() {
        json!(i + 30)
    } else if let Some(u) = now_v.as_u64() {
        json!(u + 30)
    } else {
        json!(num(now_v) + 30.0)
    }
}

fn cache_store(cache: &[Value], key: &Value, expires: Value,
               payload: &Value) -> Value {
    let mut out = Vec::new();
    let mut replaced = false;
    for e in cache {
        if get(e, "key") == key && !replaced {
            out.push(json!({"key": key, "expires": expires,
                            "payload": payload}));
            replaced = true;
        } else {
            out.push(e.clone());
        }
    }
    if !replaced {
        out.push(json!({"key": key, "expires": expires, "payload": payload}));
    }
    Value::Array(out)
}

fn volumes_payload(inp: &Value) -> Value {
    let cache = arr(get(inp, "cache"));
    let key = json!([get(inp, "profile"), get(inp, "region"), "list"]);
    let now = num(get(inp, "now"));
    if !truthy(get(inp, "refresh")) {
        if let Some(hit) = cache_lookup(&cache, &key, now) {
            return json!({"cached": true, "payload": get(&hit, "payload"),
                          "cache": cache});
        }
    }
    let payload = json!({"ok": true, "profile": get(inp, "profile"),
                         "region": get(inp, "region"),
                         "volumes": arr(get(inp, "volumes"))});
    let new_cache = cache_store(&cache, &key,
                                expires_value(get(inp, "now")), &payload);
    json!({"cached": false, "payload": payload, "cache": new_cache})
}

fn list_route(inp: &Value, orphans: bool) -> Value {
    let stage = get(inp, "error_stage");
    if truthy(stage) {
        return err_resp(stage, get(inp, "error_text"));
    }
    let profile_name = or_val(get(inp, "profile"),
                              get(inp, "default_profile")).clone();
    let region = or_val(get(inp, "cli_region"), get(inp, "region")).clone();
    let mut volumes = arr(get(get(inp, "payload"), "volumes"));
    if orphans {
        volumes.retain(|v| {
            get(v, "lifecycleState").as_str() == Some("AVAILABLE")
                && !truthy(get(v, "attached"))
        });
    }
    json!({"status": 200,
           "body": {"ok": true, "profile": profile_name, "region": region,
                    "volumes": volumes},
           "cache_key": [profile_name, region, "list"],
           "refresh": truthy(get(inp, "refresh"))})
}

fn volume_detail_route(inp: &Value) -> Value {
    let cache = arr(get(inp, "cache"));
    let profile_name = or_val(get(inp, "profile"),
                              get(inp, "default_profile")).clone();
    let region = or_val(get(inp, "cli_region"), get(inp, "region")).clone();
    let key = json!([profile_name, region,
                     format!("detail:{}", py_str(get(inp, "volume_id")))]);
    let now = num(get(inp, "now"));
    if !truthy(get(inp, "refresh")) {
        if let Some(hit) = cache_lookup(&cache, &key, now) {
            return json!({"status": 200, "body": get(&hit, "payload"),
                          "cached": true, "cache": cache});
        }
    }
    let stage = get(inp, "error_stage");
    if truthy(stage) {
        let mut resp = obj(&err_resp(stage, get(inp, "error_text")));
        resp.insert("cached".into(), json!(false));
        resp.insert("cache".into(), Value::Array(cache));
        return Value::Object(resp);
    }
    let payload = json!({"ok": true, "volume": get(inp, "volume")});
    let new_cache = cache_store(&cache, &key,
                                expires_value(get(inp, "now")), &payload);
    json!({"status": 200, "body": payload, "cached": false,
           "cache": new_cache})
}

fn clear_markers(inp: &Value, extra: bool) -> Value {
    let profile = or_val(get(inp, "profile"),
                         get(inp, "default_profile")).clone();
    let mut markers = vec![json!({"cache": "volumes", "profile": profile})];
    if extra {
        markers.push(json!({"cache": "cloudreport"}));
        markers.push(json!({"cache": "quota", "profile": profile}));
    }
    Value::Array(markers)
}

fn with_clear(mut resp: Value) -> Value {
    let mut m = obj(&resp);
    m.insert("clear".into(), json!([]));
    resp = Value::Object(m);
    resp
}

fn volume_resize_route(inp: &Value) -> Value {
    let stage = get(inp, "error_stage");
    let stage_s = stage.as_str().unwrap_or("");
    if truthy(stage) && !stage_s.starts_with("resize_") {
        return with_clear(err_resp(stage, get(inp, "error_text")));
    }
    let current = get(inp, "current");
    let current_gb = if current.is_object() {
        let v = get(current, "size-in-gbs");
        if v.is_null() { get(current, "sizeInGBs").clone() }
        else { v.clone() }
    } else {
        current.clone()
    };
    let size = get(inp, "size");
    let size_ok = size.is_number();
    let cur_ok = current_gb.is_number();
    if !current_gb.is_null() && size_ok && cur_ok
        && num(size) <= num(&current_gb) {
        return json!({"status": 400,
                      "body": {"ok": false,
                               "error": format!(
                                   "新容量 {}GB 必须大于当前容量 {}GB",
                                   py_str(size), py_str(&current_gb))},
                      "clear": []});
    }
    if truthy(stage) {
        return with_clear(err_resp(stage, get(inp, "error_text")));
    }
    json!({"status": 200, "body": {"ok": true, "volume": get(inp, "volume")},
           "clear": clear_markers(inp, true)})
}

fn volume_vpus_route(inp: &Value) -> Value {
    let stage = get(inp, "error_stage");
    if truthy(stage) {
        return with_clear(err_resp(stage, get(inp, "error_text")));
    }
    json!({"status": 200, "body": {"ok": true, "volume": get(inp, "volume")},
           "clear": clear_markers(inp, false),
           "underlying_validation": "vpus"})
}

fn volume_delete_route(inp: &Value) -> Value {
    let stage = get(inp, "error_stage");
    if truthy(stage) {
        return with_clear(err_resp(stage, get(inp, "error_text")));
    }
    json!({"status": 200,
           "body": {"ok": true, "volume_id": get(inp, "volume_id")},
           "clear": clear_markers(inp, true)})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "clear_volumes_cache" => clear_volumes_cache(inp),
        "attachment_map" => attachment_map(inp),
        "instance_name_map" => instance_name_map(inp),
        "format_volume" => format_volume_value(
            get(inp, "volume"), get(inp, "attachment"),
            get(inp, "instance_name")),
        "format_volumes" => format_volumes(inp),
        "volumes_payload" => volumes_payload(inp),
        "orphans_route" => list_route(inp, true),
        "volumes_list_route" => list_route(inp, false),
        "volume_detail_route" => volume_detail_route(inp),
        "volume_resize_route" => volume_resize_route(inp),
        "volume_vpus_route" => volume_vpus_route(inp),
        "volume_delete_route" => volume_delete_route(inp),
        "volumes_body_required" => json!({
            "resize": {"size_in_gbs": "int", "required": ["size_in_gbs"]},
            "vpus": {"vpus_per_gb": "int", "required": ["vpus_per_gb"]}}),
        "volumes_constants" => json!({
            "cache_ttl": 30,
            "attached_states": ["ATTACHED", "ATTACHING"],
            "workers": 2,
            "routes": [
                {"method": "GET", "path": "/api/volumes/orphans"},
                {"method": "GET", "path": "/api/volumes"},
                {"method": "GET", "path": "/api/volumes/{volume_id}"},
                {"method": "POST", "path": "/api/volumes/{volume_id}/resize"},
                {"method": "POST", "path": "/api/volumes/{volume_id}/vpus"},
                {"method": "DELETE", "path": "/api/volumes/{volume_id}"},
            ]}),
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
    fn attached_states() {
        let v = format_volume_value(
            &json!({"id": "v1"}),
            &json!({"id": "a1", "lifecycle-state": "ATTACHING"}),
            &Value::Null);
        assert_eq!(v["attached"], json!(true));
        assert_eq!(v["attachmentState"], json!("ATTACHING"));
    }
    #[test]
    fn orphan_filter() {
        let v = dispatch("orphans_route", &json!({
            "payload": {"volumes": [
                {"lifecycleState": "AVAILABLE", "attached": false},
                {"lifecycleState": "AVAILABLE", "attached": true},
                {"lifecycleState": "TERMINATED", "attached": false}]}}))
            .unwrap();
        assert_eq!(v["body"]["volumes"].as_array().unwrap().len(), 1);
    }
    #[test]
    fn resize_compare() {
        let v = dispatch("volume_resize_route",
                         &json!({"size": 47, "current": 47})).unwrap();
        assert_eq!(v["status"], json!(400));
        assert_eq!(v["body"]["error"],
                   json!("新容量 47GB 必须大于当前容量 47GB"));
    }
    #[test]
    fn cache_clear_profile() {
        let v = dispatch("clear_volumes_cache", &json!({
            "cache": [{"key": ["A", "r", "list"]},
                      {"key": ["B", "r", "list"]}],
            "profile": "A"})).unwrap();
        assert_eq!(v.as_array().unwrap().len(), 1);
        let v = dispatch("clear_volumes_cache", &json!({
            "cache": [{"key": ["A", "r", "list"]}], "profile": null}))
            .unwrap();
        assert_eq!(v, json!([]));
    }
}
