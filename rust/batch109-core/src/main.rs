//! Batch109 pure-logic core: tgbot/bind_domain (VERSION 3.56, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time and Cloudflare results are inputs, credentials are presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const MAX_ZONES: i64 = 50;
const CACHE_TTL: f64 = 60.0;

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
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    format!("{}", f as i64)
                } else { format!("{}", f) }
            } else { n.to_string() }
        }
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => n.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_json(v: Option<f64>) -> Value {
    match v {
        None => Value::Null,
        Some(f) if f.fract() == 0.0 && f.abs() < 9e15 => json!(f as i64),
        Some(f) => json!(f),
    }
}
fn ekind(inp: &Value) -> String { ss(get(inp, "error_kind")) }
fn estage(inp: &Value) -> String { ss(get(inp, "error_stage")) }
fn err_text(inp: &Value, default: &str) -> String {
    let e = ss(get(inp, "error"));
    if e.is_empty() { default.into() } else { e }
}
fn btn(text: &str, cb: &str) -> Value {
    json!({"text": text, "callback_data": cb})
}
fn cancel_row() -> Value { json!([btn("❌ 取消", "bd:cancel")]) }
fn norm_name(v: &Value) -> String {
    ss(v).trim().to_lowercase().trim_end_matches('.').to_string()
}
fn rec_type(r: &Map<String, Value>) -> String {
    let t = ss(r.get("type").unwrap_or(&Value::Null));
    if t.is_empty() { "A".into() } else { t.to_uppercase() }
}
fn ttl_of(r: &Map<String, Value>, inp: Option<&Value>) -> Value {
    let mut t = r.get("ttl").cloned().unwrap_or(Value::Null);
    if !truthy(&t) {
        if let Some(i) = inp { t = get(i, "ttl").clone(); }
    }
    match num(&t) {
        Some(n) if n != 0.0 => num_json(Some(n)),
        _ => json!(1),
    }
}
fn label_ok(label: &str) -> bool {
    let b = label.as_bytes();
    if b.is_empty() || b.len() > 63 { return false; }
    if !b[0].is_ascii_alphanumeric() { return false; }
    if b.len() > 1 && !b[b.len() - 1].is_ascii_alphanumeric() { return false; }
    b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

fn validate_subdomain(inp: &Value) -> Value {
    let raw = if inp.get("text").is_some() {
        ss(get(inp, "text"))
    } else { ss(get(inp, "subdomain")) };
    let value = raw.trim().to_lowercase().trim_end_matches('.').to_string();
    let mut valid = false;
    if value == "@" {
        valid = true;
    } else if !value.is_empty() && value.chars().count() <= 253 {
        valid = value.split('.').all(label_ok);
    }
    json!({"ok": true, "valid": valid,
        "value": if valid { json!(value) } else { Value::Null },
        "normalized": value,
        "error": if valid { Value::Null } else { json!("子域名格式不正确") }})
}

fn build_fqdn(inp: &Value) -> Value {
    let sub_raw = if inp.get("sub").is_some() { get(inp, "sub") } else { get(inp, "subdomain") };
    let zone_raw = if inp.get("zone").is_some() { get(inp, "zone") } else { get(inp, "zone_name") };
    let sub = norm_name(sub_raw);
    let zone = norm_name(zone_raw);
    let fqdn = if sub.is_empty() || sub == "@" {
        zone.clone()
    } else if !zone.is_empty() {
        format!("{}.{}", sub, zone)
    } else { sub.clone() };
    json!({"ok": true, "fqdn": fqdn, "value": fqdn, "sub": sub, "zone": zone})
}

fn find_existing_record(inp: &Value) -> Value {
    let fqdn = norm_name(get(inp, "fqdn"));
    for (i, r) in list(get(inp, "records")).iter().enumerate() {
        let rm = dict(r);
        if rec_type(&rm) == "A"
            && norm_name(rm.get("name").unwrap_or(&Value::Null)) == fqdn
            && !fqdn.is_empty() {
            return json!({"ok": true, "found": true, "index": i,
                "record": Value::Object(rm)});
        }
    }
    json!({"ok": true, "found": false, "index": Value::Null,
        "record": Value::Null})
}

fn bind_record(inp: &Value) -> Value {
    let mut existing: Option<Map<String, Value>> = None;
    if let Value::Object(o) = get(inp, "existing") {
        if !o.is_empty() { existing = Some(o.clone()); }
    }
    let ip = ss(get(inp, "ip")).trim().to_string();
    let fqdn_in = ss(get(inp, "fqdn"));
    let fqdn = norm_name(&if !fqdn_in.is_empty() {
        json!(fqdn_in)
    } else {
        existing.as_ref()
            .map(|e| e.get("name").cloned().unwrap_or(Value::Null))
            .unwrap_or(Value::Null)
    });
    let zone_in = ss(get(inp, "zone_id"));
    let zone_id = if !zone_in.is_empty() { zone_in } else {
        existing.as_ref()
            .map(|e| ss(e.get("zone_id").unwrap_or(&Value::Null)))
            .unwrap_or_default()
    };
    if let Some(ex) = &existing {
        let content = ss(ex.get("content").unwrap_or(&Value::Null));
        if content.trim() == ip && !ip.is_empty() {
            return json!({"ok": true, "status": "exists_same",
                "fqdn": fqdn, "ip": ip, "record": Value::Object(ex.clone()),
                "calls": [], "clear_cache": false});
        }
        if !truthy(get(inp, "overwrite")) {
            return json!({"ok": true, "status": "conflict", "fqdn": fqdn,
                "ip": ip, "record": Value::Object(ex.clone()),
                "existing_content": content.trim(), "calls": [],
                "clear_cache": false});
        }
        let proxied = truthy(ex.get("proxied").unwrap_or(&Value::Null));
        let ttl = ttl_of(ex, Some(inp));
        let call = json!({"op": "update_record", "zone_id": zone_id,
            "record_id": ss(ex.get("id").unwrap_or(&Value::Null)),
            "type": "A", "name": fqdn, "content": ip, "proxied": proxied,
            "ttl": ttl});
        let rec = match get(inp, "updated") {
            Value::Object(o) if !o.is_empty() => Value::Object(o.clone()),
            _ => {
                let mut m = ex.clone();
                m.insert("name".into(), json!(fqdn));
                m.insert("content".into(), json!(ip));
                m.insert("proxied".into(), json!(proxied));
                m.insert("ttl".into(), ttl);
                Value::Object(m)
            }
        };
        return json!({"ok": true, "status": "updated", "fqdn": fqdn,
            "ip": ip, "record": rec, "calls": [call], "clear_cache": true});
    }
    let proxied = truthy(get(inp, "proxied"));
    let ttl = ttl_of(&Map::new(), Some(inp));
    let call = json!({"op": "create_record", "zone_id": zone_id,
        "type": "A", "name": fqdn, "content": ip, "proxied": proxied,
        "ttl": ttl});
    let rec = match get(inp, "created") {
        Value::Object(o) if !o.is_empty() => Value::Object(o.clone()),
        _ => json!({"id": ss(get(inp, "record_id")), "type": "A",
            "name": fqdn, "content": ip, "proxied": proxied, "ttl": ttl}),
    };
    json!({"ok": true, "status": "created", "fqdn": fqdn, "ip": ip,
        "record": rec, "calls": [call], "clear_cache": true})
}

fn safe_unbind(inp: &Value) -> Value {
    let zone = dict(get(inp, "zone"));
    let zone_in = ss(get(inp, "zone_id"));
    let zone_id = if !zone_in.is_empty() { zone_in } else {
        ss(zone.get("id").unwrap_or(&Value::Null))
    };
    let want = ss(get(inp, "expected_zone_id"));
    if !want.is_empty() && zone_id != want {
        return json!({"ok": false, "status": "zone_not_found", "calls": [],
            "clear_cache": false, "error": "区域不存在"});
    }
    let rid = ss(get(inp, "record_id"));
    let mut target: Option<Map<String, Value>> = None;
    for r in list(get(inp, "records")) {
        let rm = dict(&r);
        if ss(rm.get("id").unwrap_or(&Value::Null)) == rid && !rid.is_empty() {
            target = Some(rm);
            break;
        }
    }
    if target.is_none() {
        if let Value::Object(o) = get(inp, "record") {
            target = Some(o.clone());
        }
    }
    let target = match target {
        Some(t) if rec_type(&t) == "A" => t,
        _ => return json!({"ok": false, "status": "record_not_found",
            "calls": [], "clear_cache": false, "error": "记录不存在"}),
    };
    let ef = norm_name(get(inp, "expected_fqdn"));
    if !ef.is_empty()
        && norm_name(target.get("name").unwrap_or(&Value::Null)) != ef {
        return json!({"ok": false, "status": "name_mismatch",
            "target": Value::Object(target), "calls": [],
            "clear_cache": false, "error": "记录名称不一致"});
    }
    let ec = ss(get(inp, "expected_content")).trim().to_string();
    let content = ss(target.get("content").unwrap_or(&Value::Null));
    if !ec.is_empty() && content.trim() != ec {
        return json!({"ok": false, "status": "content_mismatch",
            "target": Value::Object(target), "calls": [],
            "clear_cache": false, "error": "记录内容不一致"});
    }
    let tid = ss(target.get("id").unwrap_or(&Value::Null));
    let call = json!({"op": "delete_record", "zone_id": zone_id,
        "record_id": if tid.is_empty() { rid } else { tid }});
    json!({"ok": true, "status": "deleted",
        "target": Value::Object(target), "calls": [call],
        "clear_cache": true})
}

fn sync_records(inp: &Value) -> Value {
    let old_raw = if inp.get("old").is_some() { get(inp, "old") } else { get(inp, "old_ip") };
    let new_raw = if inp.get("new").is_some() { get(inp, "new") } else { get(inp, "new_ip") };
    let old = ss(old_raw).trim().to_string();
    let new = ss(new_raw).trim().to_string();
    let mut updated: Vec<Value> = vec![];
    let mut failed: Vec<Value> = vec![];
    let mut errors: Vec<Value> = vec![];
    let mut calls: Vec<Value> = vec![];
    let finish = |ok: bool, status: &str, updated: Vec<Value>,
                  failed: Vec<Value>, errors: Vec<Value>,
                  calls: Vec<Value>, matched: Option<i64>| {
        let mut m = json!({"ok": ok, "old": old, "new": new,
            "updated": updated, "failed": failed, "errors": errors,
            "calls": calls, "status": status});
        if let Some(n) = matched {
            m.as_object_mut().unwrap().insert("matched".into(), json!(n));
        }
        m
    };
    if old.is_empty() || new.is_empty() || old == new {
        return finish(true, "unchanged", updated, failed, errors, calls, None);
    }
    let kind = ekind(inp);
    if !kind.is_empty() || estage(inp) == "client" {
        if kind == "config" {
            errors.push(json!({"zone": "*",
                "error": err_text(inp, "Cloudflare 未配置")}));
            return finish(false, "not_configured", updated, failed, errors,
                          calls, None);
        }
        errors.push(json!({"zone": "*", "error": err_text(inp, "操作失败")}));
        return finish(false, "failed", updated, failed, errors, calls, None);
    }
    if truthy(get(inp, "zones_error")) || estage(inp) == "zones" {
        errors.push(json!({"zone": "*", "error": err_text(inp, "操作失败")}));
        return finish(false, "failed", updated, failed, errors, calls, None);
    }
    let by_zone = dict(get(inp, "records_by_zone"));
    let mut results = list(get(inp, "update_results"));
    let attempts = (num(get(inp, "attempts")).unwrap_or(1.0) as i64).max(1);
    let mut matched: i64 = 0;
    for zone in list(get(inp, "zones")) {
        let zm = dict(&zone);
        let zid = ss(zm.get("id").unwrap_or(&Value::Null));
        if zid.is_empty() { continue; }
        let zname_in = ss(zm.get("name").unwrap_or(&Value::Null));
        let zname = if zname_in.is_empty() { zid.clone() } else { zname_in };
        let recs = by_zone.get(&zid).or_else(|| by_zone.get(&zname))
            .cloned().unwrap_or(Value::Null);
        if let Value::Object(ro) = &recs {
            if truthy(ro.get("error").unwrap_or(&Value::Null))
                || truthy(ro.get("error_kind").unwrap_or(&Value::Null)) {
                let e = ss(ro.get("error").unwrap_or(&Value::Null));
                let e = if e.is_empty() { "查询失败".into() } else { e };
                failed.push(json!({"zone": zname, "zone_id": zid,
                    "error": e}));
                errors.push(json!({"zone": zname, "error": e}));
                matched += 1;
                continue;
            }
        }
        for r in list(&recs) {
            let rm = dict(&r);
            let content = ss(rm.get("content").unwrap_or(&Value::Null));
            if rec_type(&rm) != "A" || content.trim() != old { continue; }
            matched += 1;
            let mut ok = false;
            let mut last_err = "更新失败".to_string();
            let mut used: i64 = 0;
            for _ in 0..attempts {
                used += 1;
                let res = if results.is_empty() {
                    Map::new()
                } else { dict(&results.remove(0)) };
                if truthy(res.get("error").unwrap_or(&Value::Null))
                    || truthy(res.get("error_kind").unwrap_or(&Value::Null))
                    || res.get("ok") == Some(&Value::Bool(false)) {
                    let e = ss(res.get("error").unwrap_or(&Value::Null));
                    last_err = if e.is_empty() { "更新失败".into() } else { e };
                    continue;
                }
                ok = true;
                break;
            }
            let entry = json!({"zone": zname, "zone_id": zid,
                "record_id": ss(rm.get("id").unwrap_or(&Value::Null)),
                "name": norm_name(rm.get("name").unwrap_or(&Value::Null)),
                "content": new,
                "proxied": truthy(rm.get("proxied").unwrap_or(&Value::Null)),
                "ttl": ttl_of(&rm, None), "attempts_used": used});
            let mut call = entry.clone();
            call.as_object_mut().unwrap()
                .insert("op".into(), json!("update_record"));
            // Python builds {"op":..., **entry}: op first, same content.
            let mut ordered = Map::new();
            ordered.insert("op".into(), json!("update_record"));
            for (k, v) in entry.as_object().unwrap() {
                ordered.insert(k.clone(), v.clone());
            }
            calls.push(Value::Object(ordered));
            if ok {
                updated.push(entry);
            } else {
                let mut e2 = entry.clone();
                e2.as_object_mut().unwrap()
                    .insert("error".into(), json!(last_err));
                failed.push(e2);
                errors.push(json!({"zone": zname, "error": last_err}));
            }
        }
    }
    let status = if !failed.is_empty() && !updated.is_empty() {
        "partial"
    } else if !failed.is_empty() {
        "failed"
    } else if matched == 0 {
        "no_records"
    } else { "ok" };
    let ok = matches!(status, "ok" | "no_records" | "partial");
    finish(ok, status, updated, failed, errors, calls, Some(matched))
}

fn norm_inst_value(inst: &Value) -> Value {
    let m = dict(inst);
    let iid = ss(m.get("id").unwrap_or(&Value::Null));
    let mut name = ss(m.get("display_name").unwrap_or(&Value::Null));
    if name.is_empty() { name = ss(m.get("name").unwrap_or(&Value::Null)); }
    if name.is_empty() { name = iid.clone(); }
    let mut ip = ss(m.get("public-ip").unwrap_or(&Value::Null));
    if ip.is_empty() { ip = ss(m.get("public_ip").unwrap_or(&Value::Null)); }
    if ip.is_empty() { ip = ss(m.get("ip").unwrap_or(&Value::Null)); }
    let mut state = ss(m.get("lifecycle-state").unwrap_or(&Value::Null));
    if state.is_empty() {
        state = ss(m.get("lifecycle_state").unwrap_or(&Value::Null));
    }
    if state.is_empty() { state = ss(m.get("state").unwrap_or(&Value::Null)); }
    json!({"id": iid, "name": name, "ip": ip.trim(), "state": state})
}

fn normalize_bind_instance(inp: &Value) -> Value {
    let inst = if inp.get("inst").is_some() {
        get(inp, "inst").clone()
    } else if inp.get("instance").is_some() {
        get(inp, "instance").clone()
    } else {
        let keys = ["id", "name", "display_name", "public-ip", "public_ip",
                    "ip", "state"];
        if keys.iter().any(|k| inp.get(k).is_some()) {
            inp.clone()
        } else { json!({}) }
    };
    json!({"ok": true, "instance": norm_inst_value(&inst)})
}

fn collect_bindings(inp: &Value) -> Value {
    let instances: Vec<Value> = list(get(inp, "instances")).iter()
        .map(norm_inst_value).collect();
    let mut by_ip: Map<String, Value> = Map::new();
    for inst in &instances {
        let ip = ss(get(inst, "ip"));
        if !ip.is_empty() && !by_ip.contains_key(&ip) {
            by_ip.insert(ip, json!([]));
        }
    }
    let mut zones: Vec<Map<String, Value>> = list(get(inp, "zones")).iter()
        .map(dict).collect();
    let max_zones = (num(get(inp, "max_zones"))
        .unwrap_or(MAX_ZONES as f64) as i64).max(0);
    let mut warnings: Vec<Value> = vec![];
    let total = zones.len() as i64;
    let truncated = total > max_zones;
    if truncated {
        warnings.push(json!(format!(
            "区域过多，仅扫描前 {} 个（共 {} 个）", max_zones, total)));
        zones.truncate(max_zones as usize);
    }
    let max_workers = num(get(inp, "max_workers")).unwrap_or(4.0) as i64;
    let workers = if zones.is_empty() {
        1
    } else { max_workers.min(zones.len() as i64).max(1) };
    if by_ip.is_empty() {
        return json!({"ok": true, "bindings": {},
            "instances": instances, "scanned": 0, "total_zones": total,
            "truncated": truncated, "workers": workers,
            "warnings": warnings});
    }
    let by_zone = dict(get(inp, "records_by_zone"));
    let mut scanned: i64 = 0;
    for zone in &zones {
        let zid = ss(zone.get("id").unwrap_or(&Value::Null));
        let zname_in = ss(zone.get("name").unwrap_or(&Value::Null));
        let zname = if zname_in.is_empty() { zid.clone() } else { zname_in };
        if zid.is_empty() {
            warnings.push(json!("区域缺少 ID，已跳过"));
            continue;
        }
        let recs = by_zone.get(&zid).or_else(|| by_zone.get(&zname))
            .cloned().unwrap_or(Value::Null);
        if let Value::Object(ro) = &recs {
            if truthy(ro.get("error").unwrap_or(&Value::Null))
                || truthy(ro.get("error_kind").unwrap_or(&Value::Null)) {
                let e = ss(ro.get("error").unwrap_or(&Value::Null));
                let e = if e.is_empty() { "查询失败".into() } else { e };
                warnings.push(json!(format!("{} 查询失败：{}", zname, e)));
                continue;
            }
        }
        scanned += 1;
        for r in list(&recs) {
            let rm = dict(&r);
            let content = ss(rm.get("content").unwrap_or(&Value::Null))
                .trim().to_string();
            if rec_type(&rm) != "A" || !by_ip.contains_key(&content) {
                continue;
            }
            let entry = json!({
                "fqdn": norm_name(rm.get("name").unwrap_or(&Value::Null)),
                "zone_id": zid, "zone_name": zname,
                "record_id": ss(rm.get("id").unwrap_or(&Value::Null)),
                "content": content,
                "proxied": truthy(rm.get("proxied").unwrap_or(&Value::Null)),
                "ttl": ttl_of(&rm, None)});
            by_ip.get_mut(&content).unwrap().as_array_mut().unwrap()
                .push(entry);
        }
    }
    for (_, v) in by_ip.iter_mut() {
        v.as_array_mut().unwrap().sort_by(|a, b| {
            ss(get(a, "fqdn")).cmp(&ss(get(b, "fqdn")))
        });
    }
    let out_instances: Vec<Value> = instances.iter().map(|inst| {
        let mut m = dict(inst);
        let ip = ss(get(inst, "ip"));
        let domains = by_ip.get(&ip).cloned().unwrap_or(json!([]));
        m.insert("domains".into(), domains);
        Value::Object(m)
    }).collect();
    json!({"ok": true, "bindings": Value::Object(by_ip),
        "instances": out_instances, "scanned": scanned,
        "total_zones": total, "truncated": truncated, "workers": workers,
        "warnings": warnings})
}

fn domains_for_ip(inp: &Value) -> Value {
    let ip = ss(get(inp, "ip")).trim().to_string();
    let profile = ss(get(inp, "profile"));
    let key = format!("{}/{}", profile, ip);
    let now = num(get(inp, "now")).unwrap_or(0.0);
    if ip.is_empty() {
        return json!({"ok": true, "status": "no_ip", "ip": ip,
            "domains": [], "warnings": [], "cached": false, "key": key,
            "store": Value::Null});
    }
    let cache = dict(get(inp, "cache"));
    let entry = dict(cache.get(&key).unwrap_or(&Value::Null));
    let expires = num(entry.get("expires_at")
        .or_else(|| entry.get("expires")).unwrap_or(&Value::Null));
    if !entry.is_empty() {
        if let Some(exp) = expires {
            if now < exp {
                let st = ss(entry.get("status").unwrap_or(&Value::Null));
                return json!({"ok": true,
                    "status": if st.is_empty() { "ok".into() } else { st },
                    "ip": ip,
                    "domains": list(entry.get("domains").unwrap_or(&Value::Null)),
                    "warnings": list(entry.get("warnings").unwrap_or(&Value::Null)),
                    "cached": true, "key": key, "store": Value::Null});
            }
        }
    }
    if estage(inp) == "collect" || truthy(get(inp, "error")) {
        return json!({"ok": false, "status": "unknown", "ip": ip,
            "domains": [], "warnings": [err_text(inp, "查询失败")],
            "cached": false, "key": key, "store": Value::Null});
    }
    let (domains, warnings, mut status) = match get(inp, "result") {
        Value::Object(ro) => (
            list(ro.get("domains").unwrap_or(&Value::Null)),
            list(ro.get("warnings").unwrap_or(&Value::Null)),
            ss(ro.get("status").unwrap_or(&Value::Null))),
        Value::Array(a) => (a.clone(), vec![], String::new()),
        _ => (list(get(inp, "domains")), list(get(inp, "warnings")),
              ss(get(inp, "status"))),
    };
    if status.is_empty() {
        status = if warnings.is_empty() { "ok".into() } else { "partial".into() };
    }
    let gen = num(get(inp, "generation"));
    let cur = num(get(inp, "current_generation"));
    let store = if gen.is_none() || cur.is_none() || gen == cur {
        json!({"key": key, "entry": {"domains": domains,
            "warnings": warnings, "status": status,
            "expires_at": num_json(Some(now + CACHE_TTL))}})
    } else { Value::Null };
    json!({"ok": true, "status": status, "ip": ip, "domains": domains,
        "warnings": warnings, "cached": false, "key": key, "store": store})
}

fn clear_bind_cache(inp: &Value) -> Value {
    let state = dict(get(inp, "state"));
    let gen_in = state.get("generation")
        .cloned().unwrap_or_else(|| get(inp, "generation").clone());
    let gen = num(&gen_in).unwrap_or(0.0) as i64 + 1;
    let mut new_state = state.clone();
    new_state.insert("generation".into(), json!(gen));
    new_state.insert("cache".into(), json!({}));
    json!({"ok": true, "generation": gen, "cache": {}, "cleared": true,
        "state": Value::Object(new_state),
        "calls": [{"op": "clear_cache"}]})
}

fn get_cf_client(inp: &Value) -> Value {
    if truthy(get(inp, "configured")) {
        return json!({"ok": true, "source": "configured",
            "client_present": true, "error": Value::Null});
    }
    if truthy(get(inp, "fallback")) {
        return json!({"ok": true, "source": "fallback",
            "client_present": true, "error": Value::Null});
    }
    json!({"ok": false, "source": Value::Null, "client_present": false,
        "error_kind": "config", "error": "Cloudflare 未配置"})
}

fn cf_error_text(inp: &Value) -> Value {
    let kind_in = ekind(inp);
    let kind = if kind_in.is_empty() { ss(get(inp, "kind")) } else { kind_in };
    let lang = if ss(get(inp, "lang")) == "en" { "en" } else { "zh" };
    let code = match kind.as_str() {
        "config" | "auth" => "cf_auth",
        "not_found" => "not_found",
        "rate_limit" => "rate_limit",
        _ => "cf_failed",
    };
    let mut text = match (lang, code) {
        ("en", "cf_auth") => "❌ Cloudflare credentials are missing or invalid.",
        ("en", "not_found") => "❌ Cloudflare resource not found.",
        ("en", "rate_limit") => "❌ Cloudflare rate limit, try again later.",
        ("en", _) => "❌ Cloudflare operation failed.",
        (_, "cf_auth") => "❌ Cloudflare 凭据未配置或无效，请先添加凭据。",
        (_, "not_found") => "❌ Cloudflare 资源不存在。",
        (_, "rate_limit") => "❌ Cloudflare 请求过于频繁，请稍后再试。",
        _ => "❌ Cloudflare 操作失败。",
    }.to_string();
    if truthy(get(inp, "error")) && code == "cf_failed" {
        text = format!("{} {}", text, err_text(inp, "操作失败"));
    }
    json!({"ok": true, "code": code, "kind": kind, "lang": lang,
        "text": text})
}

fn zones_keyboard(zones: &[Value], idx: &str) -> Value {
    let mut rows: Vec<Value> = vec![];
    for (zidx, z) in zones.iter().enumerate() {
        let zm = dict(z);
        let mut label = ss(zm.get("name").unwrap_or(&Value::Null));
        if label.is_empty() { label = ss(zm.get("id").unwrap_or(&Value::Null)); }
        if label.is_empty() { label = "?".into(); }
        let status = ss(zm.get("status").unwrap_or(&Value::Null));
        if !status.is_empty() && status != "active" {
            label = format!("{}（{}）", label, status);
        }
        rows.push(json!([btn(&label,
            &format!("bd:zone:{}:{}", idx, zidx))]));
    }
    rows.push(cancel_row());
    Value::Array(rows)
}

fn bind_reply_helpers(inp: &Value) -> Value {
    let mode_in = ss(get(inp, "mode"));
    let mode = if !mode_in.is_empty() { mode_in } else {
        let k = ss(get(inp, "kind"));
        if k.is_empty() { "zones".into() } else { k }
    };
    let idx = if inp.get("idx").is_some() {
        ss(get(inp, "idx"))
    } else { "0".into() };
    match mode.as_str() {
        "zones" => json!({"ok": true, "mode": mode,
            "text": "🌐 请选择要绑定的区域：",
            "keyboard": zones_keyboard(&list(get(inp, "zones")), &idx),
            "calls": []}),
        "cancel" => json!({"ok": true, "mode": mode, "text": "已取消。",
            "keyboard": [], "calls": [{"op": "clear_pending"}],
            "pending": Value::Null}),
        "overwrite" => {
            let fqdn = ss(get(inp, "fqdn"));
            let mut old = ss(get(inp, "existing_content"));
            if old.is_empty() { old = ss(get(inp, "old")); }
            json!({"ok": true, "mode": mode,
                "text": format!("⚠️ {} 已指向 {}，是否覆盖？", fqdn,
                    if old.is_empty() { "?".into() } else { old }),
                "keyboard": [[btn("✅ 覆盖", "bd:overwrite")],
                    [btn("❌ 取消", "bd:cancel")]],
                "calls": []})
        }
        "clear_pending" | "clear_zones" => json!({"ok": true, "mode": mode,
            "text": "", "keyboard": [], "pending": Value::Null,
            "zones": [], "calls": [{"op": mode}]}),
        _ => json!({"ok": true, "mode": mode, "text": "参数错误。",
            "keyboard": [], "calls": []}),
    }
}

fn back_menu() -> Value { json!([[btn("⬅️ 返回", "o:menu")]]) }

fn bind_start(inp: &Value) -> Value {
    let idx = get(inp, "idx").clone();
    let idx = if idx.is_null() { json!(0) } else { idx };
    let inst_raw = if inp.get("inst").is_some() {
        get(inp, "inst").clone()
    } else { get(inp, "instance").clone() };
    let calls = json!([{"op": "pop_pending_input"}]);
    let inst_ok = matches!(&inst_raw, Value::Object(o) if !o.is_empty());
    if !inst_ok {
        return json!({"ok": true, "status": "gone",
            "text": "实例不存在或已过期。", "keyboard": back_menu(),
            "calls": calls, "pending": Value::Null, "store": Value::Null});
    }
    let inst = norm_inst_value(&inst_raw);
    let mut name = ss(get(&inst, "name"));
    if name.is_empty() {
        let iid = ss(get(&inst, "id"));
        let chars: Vec<char> = iid.chars().collect();
        name = chars[chars.len().saturating_sub(4)..].iter().collect();
    }
    let ip = ss(get(&inst, "ip"));
    if ip.is_empty() {
        return json!({"ok": true, "status": "no_ip",
            "text": format!("❌ {} 没有公网 IP，无法绑定域名。", name),
            "keyboard": back_menu(), "calls": calls,
            "pending": Value::Null, "store": Value::Null});
    }
    let kind = ekind(inp);
    if kind == "config" {
        return json!({"ok": true, "status": "no_credentials",
            "text": "❌ Cloudflare 凭据未配置，请先添加凭据。",
            "keyboard": [[btn("🔑 添加凭据", "cf:add")],
                [btn("⬅️ 返回", "o:menu")]],
            "calls": calls, "pending": Value::Null, "store": Value::Null});
    }
    if !kind.is_empty() || matches!(estage(inp).as_str(), "collect" | "other") {
        let mut cf_inp = dict(inp);
        cf_inp.insert("error_kind".into(),
            json!(if kind.is_empty() { "other".into() } else { kind }));
        let cf = cf_error_text(&Value::Object(cf_inp));
        return json!({"ok": true, "status": get(&cf, "code"),
            "text": get(&cf, "text"), "keyboard": back_menu(),
            "calls": calls, "pending": Value::Null, "store": Value::Null});
    }
    let zones = list(get(inp, "zones"));
    if zones.is_empty() {
        return json!({"ok": true, "status": "no_zones",
            "text": "❌ 没有可用的 Cloudflare 区域。",
            "keyboard": back_menu(), "calls": calls,
            "pending": Value::Null, "store": Value::Null});
    }
    let pending = json!({"idx": ss(&idx), "ip": ip, "name": name,
        "instance_id": ss(get(&inst, "id"))});
    json!({"ok": true, "status": "pick_zone",
        "text": format!("🌐 为 {}（{}）绑定域名\n请选择区域：", name, ip),
        "keyboard": zones_keyboard(&zones, &ss(&idx)), "calls": calls,
        "pending": pending,
        "store": {"zones": zones, "pending": pending}})
}

fn expired_bind() -> Value {
    json!({"ok": true, "status": "expired", "text": "选择已过期。",
        "keyboard": back_menu(), "calls": [], "pending": Value::Null})
}

fn bind_pick_zone(inp: &Value) -> Value {
    let pending = dict(get(inp, "pending"));
    let zones = list(get(inp, "zones"));
    let idx = if inp.get("idx").is_some() {
        ss(get(inp, "idx"))
    } else {
        ss(pending.get("idx").unwrap_or(&Value::Null))
    };
    let zidx = num(get(inp, "zidx")).map(|n| n as i64).unwrap_or(-1);
    if pending.is_empty()
        || ss(pending.get("idx").unwrap_or(&Value::Null)) != idx
        || zidx < 0 || zidx as usize >= zones.len() {
        return expired_bind();
    }
    let zone = dict(&zones[zidx as usize]);
    let zone_name_in = ss(zone.get("name").unwrap_or(&Value::Null));
    let zone_name = if zone_name_in.is_empty() {
        ss(zone.get("id").unwrap_or(&Value::Null))
    } else { zone_name_in };
    let mut new_pending = pending.clone();
    new_pending.insert("zone_id".into(),
        json!(ss(zone.get("id").unwrap_or(&Value::Null))));
    new_pending.insert("zone_name".into(), json!(zone_name));
    new_pending.insert("awaiting_input".into(), json!(true));
    json!({"ok": true, "status": "input",
        "text": format!("✏️ 请输入要绑定的子域名（区域 {}，根域名填 @）：",
            zone_name),
        "keyboard": [cancel_row()], "calls": [],
        "pending": Value::Object(new_pending)})
}

fn bind_overwrite(inp: &Value) -> Value {
    let pending = dict(get(inp, "pending"));
    let existing = dict(pending.get("existing").unwrap_or(&Value::Null));
    let fqdn = ss(pending.get("fqdn").unwrap_or(&Value::Null));
    let expired = | | {
        let mut v = expired_bind();
        v.as_object_mut().unwrap()
            .insert("clear_cache".into(), json!(false));
        v
    };
    if existing.is_empty()
        && !truthy(pending.get("existing_id").unwrap_or(&Value::Null)) {
        return expired();
    }
    if fqdn.is_empty() { return expired(); }
    let kind = ekind(inp);
    if !kind.is_empty() || !estage(inp).is_empty() {
        let mut cf_inp = dict(inp);
        cf_inp.insert("error_kind".into(),
            json!(if kind.is_empty() { "other".into() } else { kind }));
        let cf = cf_error_text(&Value::Object(cf_inp));
        return json!({"ok": true, "status": get(&cf, "code"),
            "text": get(&cf, "text"), "keyboard": [cancel_row()],
            "calls": [], "pending": Value::Object(pending),
            "clear_cache": false});
    }
    let ip = ss(pending.get("ip").unwrap_or(&Value::Null)).trim().to_string();
    let rid_in = ss(existing.get("id").unwrap_or(&Value::Null));
    let rid = if rid_in.is_empty() {
        ss(pending.get("existing_id").unwrap_or(&Value::Null))
    } else { rid_in };
    let proxied = if existing.get("proxied").is_some() {
        truthy(existing.get("proxied").unwrap())
    } else {
        truthy(pending.get("proxied").unwrap_or(&Value::Null))
    };
    let pending_val = Value::Object(pending.clone());
    let call = json!({"op": "update_record",
        "zone_id": ss(pending.get("zone_id").unwrap_or(&Value::Null)),
        "record_id": rid, "type": "A", "name": fqdn, "content": ip,
        "proxied": proxied, "ttl": ttl_of(&existing, Some(&pending_val))});
    let mut old = ss(existing.get("content").unwrap_or(&Value::Null));
    if old.is_empty() {
        old = ss(pending.get("existing_content").unwrap_or(&Value::Null));
    }
    json!({"ok": true, "status": "done_updated",
        "text": format!("✅ 已更新 {}：{} → {}", fqdn,
            if old.is_empty() { "?".into() } else { old }, ip),
        "keyboard": back_menu(),
        "calls": [call, {"op": "clear_pending"}, {"op": "clear_cache"}],
        "pending": Value::Null, "clear_cache": true})
}

fn bind_retry_keyboard(inp: &Value) -> Value {
    let text = ss(get(inp, "text"));
    json!({"ok": true,
        "text": if text.is_empty() { "同步失败，可重试。".into() } else { text },
        "keyboard": [[btn("🔄 重试同步", "bd:resync")],
            [btn("❌ 取消", "bd:cancel")]],
        "calls": []})
}

fn bind_resync(inp: &Value) -> Value {
    let pending = dict(get(inp, "pending"));
    let old_in = pending.get("old").cloned()
        .unwrap_or_else(|| get(inp, "old").clone());
    let new_in = pending.get("new").cloned()
        .unwrap_or_else(|| get(inp, "new").clone());
    let old = ss(&old_in).trim().to_string();
    let new = ss(&new_in).trim().to_string();
    if old.is_empty() || new.is_empty() {
        return expired_bind();
    }
    let mut result = dict(get(inp, "result"));
    if result.is_empty() {
        let mut sync_inp = dict(inp);
        sync_inp.insert("old".into(), json!(old));
        sync_inp.insert("new".into(), json!(new));
        result = dict(&sync_records(&Value::Object(sync_inp)));
    }
    let failed = list(result.get("failed").unwrap_or(&Value::Null));
    let errors = list(result.get("errors").unwrap_or(&Value::Null));
    let status_in = ss(result.get("status").unwrap_or(&Value::Null));
    if !failed.is_empty() || matches!(status_in.as_str(), "failed" | "partial") {
        let names: Vec<String> = failed.iter().map(|f| {
            let fm = dict(f);
            let n = ss(fm.get("name").unwrap_or(&Value::Null));
            if n.is_empty() { ss(fm.get("zone").unwrap_or(&Value::Null)) } else { n }
        }).collect();
        let names = if names.is_empty() { "-".into() } else { names.join("、") };
        let first = if errors.is_empty() {
            "同步失败".into()
        } else {
            ss(dict(&errors[0]).get("error").unwrap_or(&Value::Null))
        };
        return json!({"ok": true,
            "status": if status_in.is_empty() { "failed".into() } else { status_in },
            "text": format!("❌ 同步失败：{}\n{}", names, first),
            "keyboard": get(&bind_retry_keyboard(&json!({})), "keyboard"),
            "calls": [], "pending": Value::Object(pending),
            "result": Value::Object(result)});
    }
    let updated = list(result.get("updated").unwrap_or(&Value::Null));
    let names: Vec<String> = updated.iter().map(|u| {
        ss(dict(u).get("name").unwrap_or(&Value::Null))
    }).collect();
    let names = if names.is_empty() { "-".into() } else { names.join("、") };
    json!({"ok": true,
        "status": if status_in.is_empty() { "ok".into() } else { status_in },
        "text": format!("✅ 已同步：{}", names),
        "keyboard": back_menu(), "calls": [{"op": "clear_pending"}],
        "pending": Value::Null, "result": Value::Object(result)})
}

fn parse_int(s: &str) -> i64 { s.parse::<i64>().unwrap_or(-1) }

fn bind_callback(inp: &Value) -> Value {
    let data = ss(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 && parts[0] == "bd" {
        parts[1].to_string()
    } else { String::new() };
    let pending_in = dict(get(inp, "pending"));
    let mut out = json!({"ok": true,
        "action": if action.is_empty() { "param".into() } else { action.clone() },
        "idx": Value::Null, "zidx": Value::Null,
        "calls": [{"op": "answer"}], "text": "", "keyboard": [],
        "pending": if pending_in.is_empty() { Value::Null }
                   else { Value::Object(pending_in) }});
    let m = out.as_object_mut().unwrap();
    match action.as_str() {
        "start" => {
            m.insert("idx".into(), json!(if parts.len() > 2 {
                parse_int(parts[2]) } else { -1 }));
            m.insert("dispatch".into(), json!("bind_start"));
        }
        "zone" => {
            m.insert("idx".into(), json!(if parts.len() > 2 {
                parse_int(parts[2]) } else { -1 }));
            m.insert("zidx".into(), json!(if parts.len() > 3 {
                parse_int(parts[3]) } else { -1 }));
            m.insert("dispatch".into(), json!("bind_pick_zone"));
        }
        "resync" => { m.insert("dispatch".into(), json!("bind_resync")); }
        "overwrite" => {
            m.insert("dispatch".into(), json!("bind_overwrite"));
        }
        "cancel" => {
            m.insert("dispatch".into(), json!("cancel"));
            m.insert("text".into(), json!("已取消。"));
            m.insert("pending".into(), Value::Null);
            m.get_mut("calls").unwrap().as_array_mut().unwrap()
                .push(json!({"op": "clear_pending"}));
        }
        _ => {
            m.insert("action".into(), json!("param"));
            m.insert("dispatch".into(), Value::Null);
            m.insert("text".into(), json!("参数错误。"));
        }
    }
    out
}

fn bind_text_input(inp: &Value) -> Value {
    let pending = dict(get(inp, "pending"));
    if pending.is_empty()
        || (!truthy(pending.get("zone_id").unwrap_or(&Value::Null))
            && !truthy(pending.get("zone_name").unwrap_or(&Value::Null))) {
        return json!({"ok": true, "handled": false, "status": "no_pending",
            "text": "", "keyboard": [], "calls": [],
            "pending": if pending.is_empty() { Value::Null }
                       else { Value::Object(pending) }});
    }
    let text = ss(get(inp, "text")).trim().to_string();
    let v = validate_subdomain(&json!({"text": text}));
    if get(&v, "valid") != &Value::Bool(true) {
        return json!({"ok": true, "handled": true, "status": "invalid",
            "text": "❌ 子域名格式不正确，请重新输入（根域名填 @）：",
            "keyboard": [cancel_row()], "calls": [],
            "pending": Value::Object(pending)});
    }
    let fqdn = ss(get(&build_fqdn(&json!({
        "sub": get(&v, "value"),
        "zone": pending.get("zone_name").cloned().unwrap_or(Value::Null)})),
        "fqdn"));
    let kind = ekind(inp);
    if !kind.is_empty() || !estage(inp).is_empty() {
        let mut cf_inp = dict(inp);
        cf_inp.insert("error_kind".into(),
            json!(if kind.is_empty() { "other".into() } else { kind }));
        let cf = cf_error_text(&Value::Object(cf_inp));
        return json!({"ok": true, "handled": true,
            "status": get(&cf, "code"), "text": get(&cf, "text"),
            "keyboard": [cancel_row()], "calls": [],
            "pending": Value::Object(pending), "fqdn": fqdn});
    }
    let mut existing = if inp.get("record").is_some() {
        get(inp, "record").clone()
    } else { get(inp, "existing").clone() };
    if existing.is_null() && !list(get(inp, "records")).is_empty() {
        existing = get(&find_existing_record(&json!({
            "records": get(inp, "records"), "fqdn": fqdn})), "record")
            .clone();
    }
    let res = bind_record(&json!({"existing": existing,
        "ip": pending.get("ip").cloned().unwrap_or(Value::Null),
        "fqdn": fqdn,
        "zone_id": pending.get("zone_id").cloned().unwrap_or(Value::Null),
        "overwrite": false, "created": get(inp, "created"),
        "proxied": get(inp, "proxied"), "ttl": get(inp, "ttl")}));
    let ip = ss(pending.get("ip").unwrap_or(&Value::Null));
    if ss(get(&res, "status")) == "conflict" {
        let ex = dict(get(&res, "record"));
        let mut new_pending = pending.clone();
        new_pending.insert("fqdn".into(), json!(fqdn));
        new_pending.insert("existing".into(), Value::Object(ex.clone()));
        new_pending.insert("existing_id".into(),
            json!(ss(ex.get("id").unwrap_or(&Value::Null))));
        new_pending.insert("existing_content".into(),
            get(&res, "existing_content").clone());
        new_pending.insert("proxied".into(),
            json!(truthy(ex.get("proxied").unwrap_or(&Value::Null))));
        new_pending.insert("ttl".into(), ttl_of(&ex, None));
        let ec = ss(get(&res, "existing_content"));
        return json!({"ok": true, "handled": true, "status": "conflict",
            "text": format!("⚠️ {} 已指向 {}，是否覆盖为 {}？", fqdn,
                if ec.is_empty() { "?".into() } else { ec }, ip),
            "keyboard": [[btn("✅ 覆盖", "bd:overwrite")],
                [btn("❌ 取消", "bd:cancel")]],
            "calls": [], "pending": Value::Object(new_pending),
            "fqdn": fqdn});
    }
    let verb = if ss(get(&res, "status")) == "exists_same" {
        "已存在"
    } else { "已绑定" };
    let mut calls = list(get(&res, "calls"));
    calls.push(json!({"op": "clear_pending"}));
    json!({"ok": true, "handled": true, "status": get(&res, "status"),
        "text": format!("✅ {} {} → {}", verb, fqdn, ip),
        "keyboard": back_menu(), "calls": calls, "pending": Value::Null,
        "fqdn": fqdn, "clear_cache": get(&res, "clear_cache")})
}

fn fetch_bind_instances(inp: &Value) -> Value {
    if estage(inp) == "fetch" || truthy(get(inp, "error")) {
        return json!({"ok": false, "status": "load_failed",
            "instances": [],
            "error": err_text(inp, "实例列表加载失败")});
    }
    let mut out: Vec<Value> = vec![];
    for raw in list(get(inp, "instances")) {
        let inst = norm_inst_value(&raw);
        let state = ss(get(&inst, "state")).to_uppercase();
        if state == "TERMINATED" || state == "TERMINATING" { continue; }
        out.push(inst);
    }
    json!({"ok": true, "status": "ok", "instances": out,
        "error": Value::Null})
}

fn overview_instances(result: &Map<String, Value>) -> Vec<Map<String, Value>> {
    let insts = list(result.get("instances").unwrap_or(&Value::Null));
    if !insts.is_empty() {
        return insts.iter().map(dict).collect();
    }
    let bindings = dict(result.get("bindings").unwrap_or(&Value::Null));
    bindings.iter().map(|(ip, domains)| {
        let mut m = Map::new();
        m.insert("id".into(), json!(""));
        m.insert("name".into(), json!(ip));
        m.insert("ip".into(), json!(ip));
        m.insert("state".into(), json!(""));
        m.insert("domains".into(), json!(list(domains)));
        m
    }).collect()
}

fn trunc4000(s: String) -> String { s.chars().take(4000).collect() }

fn bind_overview(inp: &Value) -> Value {
    let result = dict(get(inp, "result"));
    let mut status = ss(get(inp, "status"));
    if status.is_empty() {
        status = ss(result.get("status").unwrap_or(&Value::Null));
    }
    let lang = if ss(get(inp, "lang")) == "en" { "en" } else { "zh" };
    let title = if lang == "en" {
        "🌐 Domain bindings"
    } else { "🌐 域名绑定总览" };
    let mut lines: Vec<String> = vec![title.into()];
    if status == "not_configured" {
        lines.push("❌ Cloudflare 凭据未配置。".into());
        return json!({"ok": true, "status": status,
            "text": trunc4000(lines.join("\n"))});
    }
    if status == "error" {
        let fallback = ss(result.get("error").unwrap_or(&Value::Null));
        let fallback = if fallback.is_empty() {
            "查询失败".into()
        } else { fallback };
        lines.push(format!("❌ 查询失败：{}", err_text(inp, &fallback)));
        return json!({"ok": true, "status": status,
            "text": trunc4000(lines.join("\n"))});
    }
    for w in list(result.get("warnings").unwrap_or(&Value::Null)) {
        lines.push(format!("⚠️ {}", ss(&w)));
    }
    let insts = overview_instances(&result);
    if insts.is_empty() {
        lines.push("暂无实例。".into());
    }
    for inst in &insts {
        let mut name = ss(inst.get("name").unwrap_or(&Value::Null));
        if name.is_empty() {
            name = ss(inst.get("id").unwrap_or(&Value::Null));
        }
        if name.is_empty() { name = "?".into(); }
        let ip = ss(inst.get("ip").unwrap_or(&Value::Null));
        let state = ss(inst.get("state").unwrap_or(&Value::Null));
        lines.push(format!("🖥️ {} {} {}", name,
            if ip.is_empty() { "-".into() } else { ip.clone() }, state)
            .trim_end().to_string());
        let domains = list(inst.get("domains").unwrap_or(&Value::Null));
        if !domains.is_empty() {
            let names: Vec<String> = domains.iter().map(|d| {
                let dm = dict(d);
                let f = ss(dm.get("fqdn").unwrap_or(&Value::Null));
                if f.is_empty() {
                    ss(dm.get("name").unwrap_or(&Value::Null))
                } else { f }
            }).collect();
            lines.push(format!("  🔗 {}", names.join("、")));
        } else if ip.is_empty() {
            lines.push("  （无公网 IP）".into());
        } else if !status.is_empty() && status != "ok" {
            lines.push("  （未知）".into());
        } else {
            lines.push("  （未绑定）".into());
        }
    }
    lines.push("点实例查看详情/绑定/解绑。".into());
    json!({"ok": true,
        "status": if status.is_empty() { "ok".into() } else { status },
        "text": trunc4000(lines.join("\n"))})
}

fn handle_domains(inp: &Value) -> Value {
    let fetched = fetch_bind_instances(inp);
    if get(&fetched, "ok") != &Value::Bool(true) {
        return json!({"ok": true, "status": "load_failed",
            "text": format!("❌ 实例列表加载失败：{}",
                ss(get(&fetched, "error"))),
            "keyboard": back_menu(), "calls": [], "store": Value::Null,
            "result": Value::Null});
    }
    let instances = list(get(&fetched, "instances"));
    let kind = ekind(inp);
    let (status, result): (String, Value) = if kind == "config" {
        let status = "not_configured".to_string();
        let insts: Vec<Value> = instances.iter().map(|i| {
            let mut m = dict(i);
            m.insert("domains".into(), json!([]));
            Value::Object(m)
        }).collect();
        (status.clone(), json!({"instances": insts, "bindings": {},
            "warnings": [], "status": status}))
    } else if !kind.is_empty() || estage(inp) == "collect" {
        let status = "error".to_string();
        let insts: Vec<Value> = instances.iter().map(|i| {
            let mut m = dict(i);
            m.insert("domains".into(), json!([]));
            Value::Object(m)
        }).collect();
        (status.clone(), json!({"instances": insts, "bindings": {},
            "warnings": [], "status": status,
            "error": err_text(inp, "查询失败")}))
    } else if matches!(get(inp, "result"), Value::Object(o) if !o.is_empty()) {
        let mut result = dict(get(inp, "result"));
        if list(result.get("instances").unwrap_or(&Value::Null)).is_empty() {
            let bindings = dict(result.get("bindings")
                .unwrap_or(&Value::Null));
            let insts: Vec<Value> = instances.iter().map(|i| {
                let mut m = dict(i);
                let ip = ss(get(i, "ip"));
                let domains = bindings.get(&ip)
                    .map(|d| json!(list(d))).unwrap_or(json!([]));
                m.insert("domains".into(), domains);
                Value::Object(m)
            }).collect();
            result.insert("instances".into(), json!(insts));
        }
        let mut status = ss(result.get("status").unwrap_or(&Value::Null));
        if status.is_empty() {
            status = if list(result.get("warnings")
                .unwrap_or(&Value::Null)).is_empty() {
                "ok".into()
            } else { "partial".into() };
        }
        result.insert("status".into(), json!(status));
        (status, Value::Object(result))
    } else {
        let mut collect_inp = dict(inp);
        collect_inp.insert("instances".into(), json!(instances));
        let collected = collect_bindings(&Value::Object(collect_inp));
        let status = if list(get(&collected, "warnings")).is_empty() {
            "ok".to_string()
        } else { "partial".to_string() };
        let mut result = dict(&collected);
        result.insert("status".into(), json!(status));
        (status, Value::Object(result))
    };
    let result_map = dict(&result);
    let mut rows: Vec<Value> = vec![];
    for (idx, inst) in overview_instances(&result_map).iter().enumerate() {
        let mut label = ss(inst.get("name").unwrap_or(&Value::Null));
        if label.is_empty() {
            label = ss(inst.get("id").unwrap_or(&Value::Null));
        }
        if label.is_empty() { label = "?".into(); }
        rows.push(json!([btn(&format!("🖥️ {}", label),
            &format!("dom:inst:{}", idx))]));
    }
    rows.push(json!([btn("⬅️ 返回", "o:menu")]));
    let overview = bind_overview(&json!({"result": result,
        "status": status, "error": get(inp, "error"),
        "lang": get(inp, "lang")}));
    json!({"ok": true, "status": status, "text": get(&overview, "text"),
        "keyboard": rows, "calls": [{"op": "store_instances"}],
        "store": {"instances": instances, "result": result,
            "status": status},
        "result": result})
}

fn bind_detail(inp: &Value) -> Value {
    let result = dict(get(inp, "result"));
    let mut status = ss(get(inp, "status"));
    if status.is_empty() {
        status = ss(result.get("status").unwrap_or(&Value::Null));
    }
    let insts = overview_instances(&result);
    let idx = num(get(inp, "idx")).map(|n| n as i64).unwrap_or(-1);
    if idx < 0 || idx as usize >= insts.len() {
        return json!({"ok": true, "status": "expired",
            "text": "选择已过期。",
            "keyboard": [[btn("⬅️ 返回列表", "dom:list")]], "calls": []});
    }
    let inst = &insts[idx as usize];
    let mut name = ss(inst.get("name").unwrap_or(&Value::Null));
    if name.is_empty() { name = ss(inst.get("id").unwrap_or(&Value::Null)); }
    if name.is_empty() { name = "?".into(); }
    let ip = ss(inst.get("ip").unwrap_or(&Value::Null));
    let mut lines: Vec<String> = vec![
        format!("🌐 {}", name),
        format!("IP：{}", if ip.is_empty() { "-".into() } else { ip.clone() }),
    ];
    let state = ss(inst.get("state").unwrap_or(&Value::Null));
    if !state.is_empty() {
        lines.push(format!("状态：{}", state));
    }
    let domains = list(inst.get("domains").unwrap_or(&Value::Null));
    let mut rows: Vec<Value> = vec![
        json!([btn("➕ 绑定域名", &format!("bd:start:{}", idx))])];
    if !domains.is_empty() {
        for (didx, d) in domains.iter().enumerate() {
            let dm = dict(d);
            let mut fqdn = ss(dm.get("fqdn").unwrap_or(&Value::Null));
            if fqdn.is_empty() {
                fqdn = ss(dm.get("name").unwrap_or(&Value::Null));
            }
            lines.push(format!("🔗 {}", fqdn));
            rows.push(json!([btn(&format!("🔓 解绑 {}", fqdn),
                &format!("dom:unbind:{}:{}", idx, didx))]));
        }
    } else if !status.is_empty() && status != "ok" {
        lines.push(if status == "partial" {
            "绑定状态未知（部分查询失败）。".into()
        } else { "绑定状态未知。".into() });
    } else if ip.is_empty() {
        lines.push("无公网 IP，无法绑定。".into());
    } else {
        lines.push("尚未绑定域名。".into());
    }
    lines.push("绑定后 DNS 记录指向该实例公网 IP。".into());
    rows.push(json!([btn("⬅️ 返回列表", "dom:list")]));
    json!({"ok": true,
        "status": if status.is_empty() { "ok".into() } else { status },
        "idx": idx, "text": trunc4000(lines.join("\n")),
        "keyboard": rows, "calls": []})
}

fn bind_unbind_confirm(inp: &Value) -> Value {
    let result = dict(get(inp, "result"));
    let insts = overview_instances(&result);
    let idx = num(get(inp, "idx")).map(|n| n as i64).unwrap_or(-1);
    let didx = num(get(inp, "didx")).map(|n| n as i64).unwrap_or(-1);
    let mut domain: Option<Map<String, Value>> = None;
    if idx >= 0 && (idx as usize) < insts.len() {
        let domains = list(insts[idx as usize].get("domains")
            .unwrap_or(&Value::Null));
        if didx >= 0 && (didx as usize) < domains.len() {
            domain = Some(dict(&domains[didx as usize]));
        }
    }
    let expired = json!({"ok": true, "status": "expired",
        "text": "选择已过期。",
        "keyboard": [[btn("⬅️ 返回列表", "dom:list")]], "calls": [],
        "pending": Value::Null});
    let domain = match domain {
        Some(d) if !ss(d.get("zone_id").unwrap_or(&Value::Null)).is_empty()
            && !ss(d.get("record_id").unwrap_or(&Value::Null)).is_empty() => d,
        _ => return expired,
    };
    let mut fqdn = ss(domain.get("fqdn").unwrap_or(&Value::Null));
    if fqdn.is_empty() {
        fqdn = ss(domain.get("name").unwrap_or(&Value::Null));
    }
    let pending = json!({
        "zone_id": ss(domain.get("zone_id").unwrap_or(&Value::Null)),
        "record_id": ss(domain.get("record_id").unwrap_or(&Value::Null)),
        "fqdn": fqdn,
        "content": ss(domain.get("content").unwrap_or(&Value::Null)),
        "idx": idx, "didx": didx});
    let content = ss(get(&pending, "content"));
    json!({"ok": true, "status": "confirm",
        "text": format!("⚠️ 确认解绑 {}（{}）？", fqdn,
            if content.is_empty() { "-".into() } else { content }),
        "keyboard": [[btn("✅ 确认解绑", "dom:unbind_yes")],
            [btn("❌ 取消", &format!("dom:inst:{}", idx))]],
        "calls": [], "pending": pending})
}

fn bind_unbind_yes(inp: &Value) -> Value {
    let pending = dict(get(inp, "pending"));
    let mut calls: Vec<Value> = vec![json!({"op": "pop_pending"})];
    if !truthy(pending.get("zone_id").unwrap_or(&Value::Null))
        || !truthy(pending.get("record_id").unwrap_or(&Value::Null)) {
        return json!({"ok": true, "status": "expired",
            "text": "选择已过期。",
            "keyboard": [[btn("⬅️ 返回列表", "dom:list")],
                [btn("⬅️ 返回", "o:menu")]],
            "calls": calls, "pending": Value::Null, "clear_cache": false});
    }
    let kind = ekind(inp);
    if !kind.is_empty() || !estage(inp).is_empty() {
        let mut cf_inp = dict(inp);
        cf_inp.insert("error_kind".into(),
            json!(if kind.is_empty() { "other".into() } else { kind }));
        let cf = cf_error_text(&Value::Object(cf_inp));
        return json!({"ok": true, "status": get(&cf, "code"),
            "text": get(&cf, "text"),
            "keyboard": [[btn("⬅️ 返回列表", "dom:list")]],
            "calls": calls, "pending": Value::Null, "clear_cache": false});
    }
    if !list(get(inp, "records")).is_empty() {
        let res = safe_unbind(&json!({
            "zone_id": pending.get("zone_id").cloned().unwrap_or(Value::Null),
            "records": get(inp, "records"),
            "record_id": pending.get("record_id").cloned().unwrap_or(Value::Null),
            "expected_fqdn": pending.get("fqdn").cloned().unwrap_or(Value::Null),
            "expected_content": pending.get("content").cloned().unwrap_or(Value::Null)}));
        if get(&res, "ok") != &Value::Bool(true) {
            return json!({"ok": true, "status": get(&res, "status"),
                "text": format!("❌ {}", ss(get(&res, "error"))),
                "keyboard": [[btn("⬅️ 返回列表", "dom:list")]],
                "calls": calls, "pending": Value::Null,
                "clear_cache": false});
        }
        calls.extend(list(get(&res, "calls")));
    } else {
        calls.push(json!({"op": "delete_record",
            "zone_id": ss(pending.get("zone_id").unwrap_or(&Value::Null)),
            "record_id": ss(pending.get("record_id").unwrap_or(&Value::Null))}));
    }
    calls.push(json!({"op": "clear_cache"}));
    json!({"ok": true, "status": "done",
        "text": format!("✅ 已解绑 {}",
            ss(pending.get("fqdn").unwrap_or(&Value::Null))),
        "keyboard": [[btn("⬅️ 返回列表", "dom:list")],
            [btn("⬅️ 返回", "o:menu")]],
        "calls": calls, "pending": Value::Null, "clear_cache": true})
}

fn domains_callback(inp: &Value) -> Value {
    let data = ss(get(inp, "data"));
    let parts: Vec<&str> = data.split(':').collect();
    let action = if parts.len() > 1 && parts[0] == "dom" {
        parts[1].to_string()
    } else { String::new() };
    let mut out = json!({"ok": true,
        "action": if action.is_empty() { "param".into() } else { action.clone() },
        "idx": Value::Null, "didx": Value::Null,
        "calls": [{"op": "answer"}], "text": "", "keyboard": []});
    let m = out.as_object_mut().unwrap();
    match action.as_str() {
        "list" => { m.insert("dispatch".into(), json!("handle_domains")); }
        "inst" => {
            m.insert("idx".into(), json!(if parts.len() > 2 {
                parse_int(parts[2]) } else { -1 }));
            m.insert("dispatch".into(), json!("bind_detail"));
        }
        "unbind" => {
            m.insert("idx".into(), json!(if parts.len() > 2 {
                parse_int(parts[2]) } else { -1 }));
            m.insert("didx".into(), json!(if parts.len() > 3 {
                parse_int(parts[3]) } else { -1 }));
            m.insert("dispatch".into(), json!("bind_unbind_confirm"));
        }
        "unbind_yes" => {
            m.insert("dispatch".into(), json!("bind_unbind_yes"));
        }
        _ => {
            m.insert("action".into(), json!("param"));
            m.insert("dispatch".into(), Value::Null);
            m.insert("text".into(), json!("参数错误。"));
        }
    }
    out
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "validate_subdomain" => validate_subdomain(inp),
        "build_fqdn" => build_fqdn(inp),
        "find_existing_record" => find_existing_record(inp),
        "bind_record" => bind_record(inp),
        "safe_unbind" => safe_unbind(inp),
        "sync_records" => sync_records(inp),
        "normalize_bind_instance" => normalize_bind_instance(inp),
        "collect_bindings" => collect_bindings(inp),
        "domains_for_ip" => domains_for_ip(inp),
        "clear_bind_cache" => clear_bind_cache(inp),
        "get_cf_client" => get_cf_client(inp),
        "cf_error_text" => cf_error_text(inp),
        "bind_reply_helpers" => bind_reply_helpers(inp),
        "bind_start" => bind_start(inp),
        "bind_pick_zone" => bind_pick_zone(inp),
        "bind_overwrite" => bind_overwrite(inp),
        "bind_retry_keyboard" => bind_retry_keyboard(inp),
        "bind_resync" => bind_resync(inp),
        "bind_callback" => bind_callback(inp),
        "bind_text_input" => bind_text_input(inp),
        "fetch_bind_instances" => fetch_bind_instances(inp),
        "bind_overview" => bind_overview(inp),
        "handle_domains" => handle_domains(inp),
        "bind_detail" => bind_detail(inp),
        "bind_unbind_confirm" => bind_unbind_confirm(inp),
        "bind_unbind_yes" => bind_unbind_yes(inp),
        "domains_callback" => domains_callback(inp),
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
    let mut buf = [0u8; 8192];
    let mut stdin = std::io::stdin().lock();
    loop {
        match stdin.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                raw.push_str(&String::from_utf8_lossy(&buf[..n]));
                if raw.len() > 1024 * 1024 {
                    fail("bad_input", "input exceeds 1MiB");
                }
            }
            Err(_) => fail("bad_json", "cannot read stdin"),
        }
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(get(&req, "op"));
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { json!({}) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn validate_and_fqdn() {
        let r = validate_subdomain(&json!({"text": " WWW.Example. "}));
        assert_eq!(get(&r, "valid").as_bool(), Some(true));
        let r = validate_subdomain(&json!({"text": "-bad"}));
        assert_eq!(get(&r, "valid").as_bool(), Some(false));
        let r = build_fqdn(&json!({"sub": "@", "zone": "example.com"}));
        assert_eq!(ss(get(&r, "fqdn")), "example.com");
    }
    #[test]
    fn bind_conflict_and_overwrite() {
        let r = bind_record(&json!({"existing": {"id": "r1", "type": "A",
            "name": "www.example.com", "content": "198.51.100.1",
            "proxied": true, "ttl": 300},
            "ip": "203.0.113.10", "fqdn": "www.example.com"}));
        assert_eq!(ss(get(&r, "status")), "conflict");
        let r = bind_record(&json!({"existing": {"id": "r1", "type": "A",
            "name": "www.example.com", "content": "198.51.100.1"},
            "ip": "203.0.113.10", "overwrite": true}));
        assert_eq!(ss(get(&r, "status")), "updated");
    }
    #[test]
    fn sync_partial() {
        let r = sync_records(&json!({"old": "198.51.100.1",
            "new": "203.0.113.10",
            "zones": [{"id": "z1", "name": "example.com"}],
            "records_by_zone": {"z1": [{"id": "r1", "type": "A",
                "name": "www.example.com", "content": "198.51.100.1"}]},
            "update_results": [{"error": "boom"}], "attempts": 1}));
        assert_eq!(ss(get(&r, "status")), "failed");
    }
    #[test]
    fn collect_and_callback() {
        let r = collect_bindings(&json!({
            "instances": [{"id": "i1", "name": "vm1",
                "public-ip": "203.0.113.10", "state": "RUNNING"}],
            "zones": [{"id": "z1", "name": "example.com"}],
            "records_by_zone": {"z1": [{"id": "r1", "type": "A",
                "name": "www.example.com", "content": "203.0.113.10"}]}}));
        assert_eq!(get(&r, "scanned").as_i64(), Some(1));
        let r = domains_callback(&json!({"data": "dom:unbind:0:x"}));
        assert_eq!(get(&r, "didx").as_i64(), Some(-1));
    }
}
