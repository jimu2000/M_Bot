//! Batch78 pure-logic core: web/routes/instances first half (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
//! Password presence-only, never values.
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
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> String { s(v).trim().to_string() }
fn num(v: &Value) -> Option<f64> { v.as_f64() }
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(t) => t.clone(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}
fn tail4(v: &Value) -> String {
    let t = s(v);
    if t.is_empty() { return String::new(); }
    let chars: Vec<char> = t.chars().collect();
    chars[chars.len().saturating_sub(4)..].iter().collect()
}
fn err(status: i64, msg: &str) -> Value {
    json!({"status": status, "body": {"ok": false, "error": msg}})
}
fn with_extra(mut v: Value, extra: Map<String, Value>) -> Value {
    if let Value::Object(ref mut o) = v {
        for (k, val) in extra { o.insert(k, val); }
    }
    v
}
fn ok(body: Map<String, Value>, extra: Map<String, Value>) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in body { b.insert(k, v); }
    with_extra(json!({"status": 200, "body": Value::Object(b)}), extra)
}
fn m(pairs: Vec<(&str, Value)>) -> Map<String, Value> {
    pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect()
}
fn stage(inp: &Value, value_default: &str) -> Option<Value> {
    match s(get(inp, "error_stage")) {
        "value" => {
            let t = get(inp, "error_text");
            Some(err(400, if truthy(t) { s(t) } else { value_default }))
        }
        "oci" | "other" => Some(err(502, &format!(
            "OCI 错误：{}", s(get(inp, "error_text"))))),
        _ => None,
    }
}
fn unwrap_val(data: &Value) -> Value {
    if let Value::Object(o) = data {
        if o.contains_key("data") {
            let inner = o.get("data").cloned().unwrap_or(Value::Null);
            return if truthy(&inner) { inner } else { json!({}) };
        }
    }
    if truthy(data) { data.clone() } else { json!({}) }
}
fn entry_model(entry: &Value, key: &str) -> Value {
    if entry.is_object() {
        entry.get(key).cloned().unwrap_or(Value::Null)
    } else {
        entry.clone()
    }
}
fn need(iid: &Value, cpu_models: &Value, os_versions: &Value)
        -> (bool, bool) {
    let key = s(iid);
    let cpu = entry_model(obj(cpu_models).get(key).unwrap_or(&Value::Null),
                          "model");
    let os_entry = obj(os_versions).get(key).cloned().unwrap_or(Value::Null);
    let mut osv = entry_model(&os_entry, "version");
    if os_entry.is_object() && !truthy(&osv) {
        osv = os_entry.get("osVersion").cloned().unwrap_or(Value::Null);
    }
    (!truthy(&cpu), !truthy(&osv))
}
fn state_of(inst: &Map<String, Value>) -> Value {
    for k in ["state", "lifecycleState", "lifecycle_state"] {
        let v = inst.get(k).cloned().unwrap_or(Value::Null);
        if truthy(&v) { return v; }
    }
    json!("")
}
fn inst_id(inst: &Map<String, Value>) -> Value {
    for k in ["id", "instanceId", "instance_id"] {
        let v = inst.get(k).cloned().unwrap_or(Value::Null);
        if truthy(&v) { return v; }
    }
    Value::Null
}
fn select(instances: &Value, ips: &Value, cpu_models: &Value,
          os_versions: &Value, now: &Value, in_flight: &Value,
          last_attempt: &Value) -> (Vec<Value>, Vec<Value>) {
    let mut selected = Vec::new();
    let mut skipped = Vec::new();
    let flying = arr(in_flight);
    let last = obj(last_attempt);
    for (inst_v, ip) in arr(instances).into_iter().zip(arr(ips)) {
        let inst = obj(&inst_v);
        let iid = inst_id(&inst);
        if !truthy(&iid) || !truthy(&ip) || state_of(&inst) != json!("RUNNING") {
            if truthy(&iid) { skipped.push(iid); }
            continue;
        }
        let (need_cpu, need_os) = need(&iid, cpu_models, os_versions);
        if !need_cpu && !need_os {
            skipped.push(iid);
            continue;
        }
        if flying.contains(&iid) {
            skipped.push(iid);
            continue;
        }
        let prev = last.get(s(&iid)).cloned().unwrap_or(Value::Null);
        if let (Some(p), Some(n)) = (num(&prev), num(now)) {
            if n - p < 60.0 {
                skipped.push(iid);
                continue;
            }
        }
        selected.push(json!({"id": iid, "ip": ip, "host": ip,
                             "need_cpu": need_cpu, "need_os": need_os,
                             "worker": true, "semaphore": 2}));
    }
    (selected, skipped)
}
fn extras(inp: &Value) -> Map<String, Value> {
    let mut out = m(vec![
        ("privateIp", Value::Null), ("ipv6Addresses", Value::Null),
        ("ipv6Disabled", Value::Null), ("bootVolumeId", Value::Null),
        ("bootVolumeSizeInGBs", Value::Null),
        ("bootVolumeVpusPerGB", Value::Null),
        ("bootVolumeState", Value::Null),
        ("bootAttachmentState", Value::Null)]);
    if !truthy(get(inp, "vnics_error")) {
        let vnics: Vec<Map<String, Value>> =
            arr(get(inp, "vnics")).iter().map(|v| obj(v)).collect();
        let mut primary: Option<Map<String, Value>> = None;
        for v in &vnics {
            if truthy(v.get("is-primary").unwrap_or(&Value::Null))
                || truthy(v.get("isPrimary").unwrap_or(&Value::Null))
                || truthy(v.get("primary").unwrap_or(&Value::Null)) {
                primary = Some(v.clone());
                break;
            }
        }
        if primary.is_none() && !vnics.is_empty() {
            primary = Some(vnics[0].clone());
        }
        if let Some(p) = primary {
            let mut ip = Value::Null;
            for k in ["private-ip", "privateIp", "private_ip"] {
                let v = p.get(k).cloned().unwrap_or(Value::Null);
                if truthy(&v) { ip = v; break; }
            }
            out.insert("privateIp".into(), ip);
        }
    }
    if !truthy(get(inp, "ipv6_error")) && !get(inp, "ipv6s").is_null() {
        let mut addrs = Vec::new();
        for item in arr(get(inp, "ipv6s")) {
            let addr = if item.is_object() {
                let mut a = Value::Null;
                for k in ["ip-address", "ipAddress", "address"] {
                    let v = item.get(k).cloned().unwrap_or(Value::Null);
                    if truthy(&v) { a = v; break; }
                }
                a
            } else { item };
            if truthy(&addr) { addrs.push(addr); }
        }
        out.insert("ipv6Disabled".into(), json!(addrs.is_empty()));
        out.insert("ipv6Addresses".into(), Value::Array(addrs));
    }
    if truthy(get(inp, "ad")) && !truthy(get(inp, "attachments_error"))
        && !truthy(get(inp, "volume_error")) {
        let mut iid = get(inp, "id").clone();
        if !truthy(&iid) { iid = get(inp, "instance_id").clone(); }
        for att_v in arr(get(inp, "attachments")) {
            let att = obj(&att_v);
            let mut att_inst = Value::Null;
            for k in ["instance-id", "instanceId", "instance_id"] {
                let v = att.get(k).cloned().unwrap_or(Value::Null);
                if truthy(&v) { att_inst = v; break; }
            }
            if truthy(&iid) && att_inst != iid { continue; }
            let volume = obj(get(inp, "volume"));
            let pick = |o: &Map<String, Value>, keys: &[&str]| -> Value {
                for k in keys {
                    let v = o.get(*k).cloned().unwrap_or(Value::Null);
                    if truthy(&v) { return v; }
                }
                Value::Null
            };
            let mut boot_id = pick(&volume, &["id"]);
            if !truthy(&boot_id) {
                boot_id = pick(&att, &["volume-id", "volumeId"]);
            }
            out.insert("bootVolumeId".into(), boot_id);
            let size = if !volume.get("sizeInGBs")
                .cloned().unwrap_or(Value::Null).is_null() {
                volume.get("sizeInGBs").cloned().unwrap()
            } else {
                volume.get("size").cloned().unwrap_or(Value::Null)
            };
            out.insert("bootVolumeSizeInGBs".into(), size);
            let vpus = if !volume.get("vpusPerGB")
                .cloned().unwrap_or(Value::Null).is_null() {
                volume.get("vpusPerGB").cloned().unwrap()
            } else {
                volume.get("vpus").cloned().unwrap_or(Value::Null)
            };
            out.insert("bootVolumeVpusPerGB".into(), vpus);
            out.insert("bootVolumeState".into(),
                       pick(&volume, &["lifecycleState", "state"]));
            out.insert("bootAttachmentState".into(),
                       pick(&att, &["lifecycleState", "state"]));
            break;
        }
    }
    out
}
fn format_inst(inst_v: &Value, ip: &Value, region: &Value,
               cpu_models: &Value, os_versions: &Value,
               watchdog_in: &Value, ssh_port_in: &Value,
               cpu_model_in: &Value, os_version_in: &Value,
               cpu_error_in: &Value) -> Value {
    let inst = obj(inst_v);
    let mut cfg = obj(inst.get("config").unwrap_or(&Value::Null));
    if cfg.is_empty() {
        cfg = obj(inst.get("shapeConfig").unwrap_or(&Value::Null));
    }
    if cfg.is_empty() {
        cfg = obj(inst.get("shape_config").unwrap_or(&Value::Null));
    }
    let iid = inst_id(&inst);
    let cpu_entry = obj(cpu_models).get(s(&iid)).cloned()
        .unwrap_or(Value::Null);
    let os_entry = obj(os_versions).get(s(&iid)).cloned()
        .unwrap_or(Value::Null);
    let cpu_model = if cpu_model_in.is_null() {
        entry_model(&cpu_entry, "model")
    } else { cpu_model_in.clone() };
    let mut cpu_error = cpu_error_in.clone();
    if cpu_error.is_null() && cpu_entry.is_object() {
        cpu_error = cpu_entry.get("error").cloned().unwrap_or(Value::Null);
    }
    let os_version = if os_version_in.is_null() {
        let mut v = entry_model(&os_entry, "version");
        if os_entry.is_object() && !truthy(&v) {
            v = os_entry.get("osVersion").cloned().unwrap_or(Value::Null);
        }
        v
    } else { os_version_in.clone() };
    let mut watchdog = watchdog_in.clone();
    if watchdog.is_object() {
        if let Some(v) = watchdog.get(s(&iid)) { watchdog = v.clone(); }
    }
    let mut ssh_port = ssh_port_in.clone();
    if ssh_port.is_object() {
        if let Some(v) = ssh_port.get(s(&iid)) { ssh_port = v.clone(); }
    }
    let pick = |keys: &[&str]| -> Value {
        for k in keys {
            let v = inst.get(*k).cloned().unwrap_or(Value::Null);
            if truthy(&v) { return v; }
        }
        Value::Null
    };
    let name = pick(&["name", "displayName", "display_name"]);
    let state_raw = state_of(&inst);
    let state = if truthy(&state_raw) { state_raw } else { Value::Null };
    let created = pick(&["timeCreated", "time_created"]);
    let mut memory = cfg.get("memoryInGBs").cloned().unwrap_or(Value::Null);
    if memory.is_null() {
        memory = cfg.get("memory_gb").cloned().unwrap_or(Value::Null);
    }
    if memory.is_null() {
        memory = inst.get("memoryInGBs").cloned().unwrap_or(Value::Null);
    }
    let mut ocpus = cfg.get("ocpus").cloned().unwrap_or(Value::Null);
    if ocpus.is_null() {
        ocpus = inst.get("ocpus").cloned().unwrap_or(Value::Null);
    }
    let region_out = if truthy(region) { region.clone() }
        else { inst.get("region").cloned().unwrap_or(Value::Null) };
    json!({"id": iid, "name": name, "publicIp": ip,
           "shape": inst.get("shape").cloned().unwrap_or(Value::Null),
           "state": state, "ocpus": ocpus, "memoryInGBs": memory,
           "region": region_out, "timeCreated": created,
           "cpuModel": cpu_model, "cpuError": cpu_error,
           "osVersion": os_version, "watchdog": watchdog,
           "sshPort": ssh_port, "display-name": name,
           "lifecycle-state": state, "time-created": created,
           "public-ip": ip})
}
fn ids_of(items: &Value) -> Vec<Value> {
    arr(items).into_iter().map(|item| {
        if item.is_object() {
            let id = item.get("id").cloned().unwrap_or(Value::Null);
            if truthy(&id) { id }
            else { item.get("instanceId").cloned().unwrap_or(Value::Null) }
        } else { item }
    }).collect()
}
fn current_name(inp: &Value) -> (Value, Map<String, Value>) {
    let current = obj(&unwrap_val(get(inp, "current")));
    let mut name = Value::Null;
    for k in ["name", "displayName", "display_name"] {
        let v = current.get(k).cloned().unwrap_or(Value::Null);
        if truthy(&v) { name = v; break; }
    }
    if !truthy(&name) { name = get(inp, "current_name").clone(); }
    (name, current)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "refresh_cpu_models" => {
            let (selected, skipped) = select(
                get(inp, "instances"), get(inp, "ips"),
                get(inp, "cpu_models"), get(inp, "os_versions"),
                get(inp, "now"), get(inp, "in_flight"),
                get(inp, "last_attempt"));
            let ids: Vec<Value> = selected.iter()
                .map(|x| x["id"].clone()).collect();
            json!({"selected": selected, "skipped": skipped,
                   "in_flight": ids,
                   "call": [{"refresh_cpu_background": ids}]})
        }
        "refresh_instance_detail" => {
            let iid = get(inp, "id").clone();
            let ip = get(inp, "ip").clone();
            let need_cpu = truthy(get(inp, "need_cpu"));
            let need_os = truthy(get(inp, "need_os"));
            let mut selected = truthy(&iid) && truthy(&ip)
                && (need_cpu || need_os);
            if selected && arr(get(inp, "in_flight")).contains(&iid) {
                selected = false;
            }
            let mut last = get(inp, "last_attempt").clone();
            if last.is_object() {
                last = last.get(s(&iid)).cloned().unwrap_or(Value::Null);
            }
            if selected {
                if let (Some(p), Some(n)) =
                    (num(&last), num(get(inp, "now"))) {
                    if n - p < 60.0 { selected = false; }
                }
            }
            json!({"selected": selected, "id": iid, "ip": ip,
                   "host": ip, "need_cpu": need_cpu, "need_os": need_os,
                   "worker": selected, "semaphore": 2,
                   "call": if selected {
                       json!([{"refresh_detail": iid}])
                   } else { json!([]) }})
        }
        "clear_instance_cache" => {
            let cache = arr(get(inp, "cache"));
            let profile = get(inp, "profile").clone();
            if profile.is_null() {
                json!({"cache": [], "cleared": cache.len(),
                       "profile": Value::Null})
            } else {
                let kept: Vec<Value> = cache.iter().filter(|e| {
                    !(e.is_object()
                      && e.get("key").map(|k| k.is_array()).unwrap_or(false)
                      && !arr(e.get("key").unwrap()).is_empty()
                      && arr(e.get("key").unwrap())[0] == profile)
                }).cloned().collect();
                json!({"cache": kept,
                       "cleared": cache.len() - kept.len(),
                       "profile": profile})
            }
        }
        "instance_notify_chat" => {
            let bark = get(inp, "bark_chat");
            let chat = if truthy(bark) { bark.clone() } else {
                let allowed = arr(get(inp, "allowed"));
                if allowed.is_empty() { Value::Null }
                else { allowed[0].clone() }
            };
            json!({"chat": chat})
        }
        "unwrap_data" => json!({"data": unwrap_val(get(inp, "data"))}),
        "safe_public_ip" => json!({"ip": if truthy(get(inp, "error")) {
            Value::Null
        } else { get(inp, "ip").clone() }}),
        "notify_prefix_change" => {
            let mut chat = get(inp, "chat").clone();
            if chat.is_null() {
                let bark = get(inp, "bark_chat");
                chat = if truthy(bark) { bark.clone() } else {
                    let allowed = arr(get(inp, "allowed"));
                    if allowed.is_empty() { Value::Null }
                    else { allowed[0].clone() }
                };
            }
            let iid = get(inp, "id").clone();
            if !truthy(&chat) || !truthy(get(inp, "token_present")) {
                return Some(json!({"sent": false, "telegram": false,
                                   "bark": false, "chat": chat,
                                   "name": Value::Null,
                                   "lang": Value::Null,
                                   "title": Value::Null,
                                   "body": Value::Null, "call": []}));
            }
            let name = if s(get(inp, "error_stage")) == "detail"
                || truthy(get(inp, "detail_error")) {
                json!(tail4(&iid))
            } else {
                let detail = obj(&unwrap_val(get(inp, "detail")));
                let mut n = Value::Null;
                for k in ["displayName", "display_name", "name"] {
                    let v = detail.get(k).cloned().unwrap_or(Value::Null);
                    if truthy(&v) { n = v; break; }
                }
                if truthy(&n) { n } else { json!(tail4(&iid)) }
            };
            let lang = if s(get(inp, "error_stage")) == "lang"
                || truthy(get(inp, "lang_error")) {
                json!("zh")
            } else if truthy(get(inp, "lang")) {
                get(inp, "lang").clone()
            } else { json!("zh") };
            let title = if truthy(get(inp, "title")) {
                get(inp, "title").clone()
            } else {
                json!(format!("🌐 {} 公网 IP 已更换", py_str(&name)))
            };
            let body = if truthy(get(inp, "body")) {
                get(inp, "body").clone()
            } else {
                let old = get(inp, "old");
                let new = get(inp, "new");
                let attempts = get(inp, "attempts");
                let mut lines = vec![
                    format!("实例：{}", py_str(&name)),
                    format!("旧 IP：{}", if truthy(old) {
                        py_str(old) } else { "—".into() }),
                    format!("新 IP：{}", if truthy(new) {
                        py_str(new) } else { "—".into() }),
                    format!("尝试次数：{}", if attempts.is_null() {
                        "—".into() } else { py_str(attempts) }),
                ];
                if truthy(get(inp, "prefix")) {
                    lines.push(format!("前缀：{}",
                                       py_str(get(inp, "prefix"))));
                }
                json!(lines.join("\n"))
            };
            let call = json!([{"notify_dual": {"chat": chat,
                                               "title": title,
                                               "body": body}}]);
            if ["notify", "other"].contains(&s(get(inp, "error_stage"))) {
                return Some(json!({"sent": false, "telegram": false,
                                   "bark": false, "chat": chat,
                                   "name": name, "lang": lang,
                                   "title": title, "body": body,
                                   "call": call}));
            }
            let result = obj(get(inp, "result"));
            let telegram = truthy(result.get("telegram")
                                  .unwrap_or(&Value::Null));
            let bark = truthy(result.get("bark").unwrap_or(&Value::Null));
            json!({"sent": telegram || bark, "telegram": telegram,
                   "bark": bark, "chat": chat, "name": name,
                   "lang": lang, "title": title, "body": body,
                   "call": call})
        }
        "instance_detail_extras" => Value::Object(extras(inp)),
        "format_instance" => {
            let mut inst = get(inp, "inst").clone();
            if !truthy(&inst) { inst = get(inp, "instance").clone(); }
            format_inst(&inst, get(inp, "ip"), get(inp, "region"),
                        get(inp, "cpu_models"), get(inp, "os_versions"),
                        get(inp, "watchdog"), get(inp, "ssh_port"),
                        get(inp, "cpu_model"), get(inp, "os_version"),
                        get(inp, "cpu_error"))
        }
        "recorded_ssh_port" => json!({"port":
            if truthy(get(inp, "error")) { Value::Null }
            else { get(inp, "port").clone() }}),
        "list_instances_route" => {
            let show_all = s(get(inp, "state")).to_lowercase() == "all";
            let mut prof = get(inp, "profile").clone();
            if !truthy(&prof) { prof = get(inp, "default").clone(); }
            if !truthy(&prof) { prof = json!("DEFAULT"); }
            let mut region = get(inp, "region").clone();
            if !truthy(&region) { region = get(inp, "cli_region").clone(); }
            let key = json!([prof, region,
                             if show_all { "all" } else { "running" }]);
            if s(get(inp, "error_stage")) == "resolve_value" {
                let t = get(inp, "error_text");
                let msg = if truthy(t) { s(t).to_string() }
                    else { format!("未知账号：{}", py_str(&prof)) };
                return Some(with_extra(err(400, &msg), m(vec![
                    ("cached", json!(false)), ("cache_key", key),
                    ("call", json!([]))])));
            }
            let cache = arr(get(inp, "cache"));
            if !truthy(get(inp, "refresh")) {
                for entry_v in &cache {
                    let entry = obj(entry_v);
                    let ekey = entry.get("key").cloned()
                        .unwrap_or(Value::Null);
                    let expires = entry.get("expires").cloned()
                        .unwrap_or(Value::Null);
                    let payload_v = entry.get("payload").cloned()
                        .unwrap_or(Value::Null);
                    if ekey == key
                        && num(get(inp, "now")).is_some()
                        && num(&expires).is_some()
                        && num(get(inp, "now")).unwrap()
                            < num(&expires).unwrap()
                        && !payload_v.is_null() {
                        let mut payload = obj(&payload_v);
                        let mut instances = Vec::new();
                        for inst_v in arr(payload.get("instances")
                                          .unwrap_or(&Value::Null)) {
                            let mut inst = obj(&inst_v);
                            let iid = inst.get("id").cloned()
                                .unwrap_or(Value::Null);
                            if get(inp, "watchdog_map").is_object() {
                                if let Some(v) = get(inp, "watchdog_map")
                                    .get(s(&iid)) {
                                    inst.insert("watchdog".into(),
                                                v.clone());
                                }
                            }
                            if get(inp, "port_map").is_object() {
                                if let Some(v) = get(inp, "port_map")
                                    .get(s(&iid)) {
                                    inst.insert("sshPort".into(),
                                                v.clone());
                                }
                            }
                            instances.push(Value::Object(inst));
                        }
                        payload.insert("instances".into(),
                                       Value::Array(instances));
                        return Some(json!({
                            "status": 200,
                            "body": Value::Object(payload),
                            "cached": true, "cache_key": key,
                            "call": []}));
                    }
                }
            }
            if let Some(bad) = stage(inp, &format!("未知账号：{}",
                                                   py_str(&prof))) {
                return Some(with_extra(bad, m(vec![
                    ("cached", json!(false)), ("cache_key", key),
                    ("call", json!([]))])));
            }
            let raw: Vec<Value> = arr(get(inp, "raw")).into_iter()
                .map(|x| Value::Object(obj(&x))).collect();
            let filtered: Vec<Value> = raw.into_iter().filter(|x| {
                let st = state_of(&obj(x));
                if show_all { st != json!("TERMINATED") }
                else { st == json!("RUNNING") }
            }).collect();
            let ips: Vec<Value> = if truthy(get(inp, "ip_error")) {
                let fb = get(inp, "fallback_ips");
                if truthy(fb) { arr(fb) } else { arr(get(inp, "ips")) }
            } else if !get(inp, "ips").is_null() {
                arr(get(inp, "ips"))
            } else {
                let ip_map = obj(get(inp, "ip_map"));
                filtered.iter().map(|x| {
                    ip_map.get(s(&inst_id(&obj(x)))).cloned()
                        .unwrap_or(Value::Null)
                }).collect()
            };
            let instances: Vec<Value> = filtered.iter()
                .zip(ips.iter()).map(|(inst, ip)| {
                    format_inst(inst, ip, &region,
                                get(inp, "cpu_models"),
                                get(inp, "os_versions"),
                                get(inp, "watchdog_map"),
                                get(inp, "port_map"),
                                &Value::Null, &Value::Null, &Value::Null)
                }).collect();
            let (selected, _) = select(
                &Value::Array(filtered), &Value::Array(ips),
                get(inp, "cpu_models"), get(inp, "os_versions"),
                get(inp, "now"), get(inp, "in_flight"),
                get(inp, "last_attempt"));
            let payload = json!({"ok": true, "profile": prof,
                                 "region": region,
                                 "instances": instances});
            let expires = match get(inp, "now") {
                Value::Number(n) if n.is_i64() =>
                    json!(n.as_i64().unwrap() + 30),
                Value::Number(n) if n.is_u64() =>
                    json!(n.as_u64().unwrap() + 30),
                Value::Number(n) => json!(n.as_f64().unwrap() + 30.0),
                _ => Value::Null,
            };
            let mut new_cache: Vec<Value> = cache.into_iter()
                .filter(|e| !(e.is_object()
                    && e.get("key").cloned().unwrap_or(Value::Null) == key))
                .collect();
            new_cache.push(json!({"key": key, "expires": expires,
                                  "payload": payload}));
            let sel_ids: Vec<Value> = selected.iter()
                .map(|x| x["id"].clone()).collect();
            json!({"status": 200, "body": payload, "cached": false,
                   "cache_key": key, "cache_put": true,
                   "expires": expires, "cache": new_cache,
                   "call": [{"list_instances": {
                                 "profile": prof, "region": region,
                                 "state": if show_all { "all" }
                                          else { "running" }}},
                            {"refresh_cpu_background": sel_ids}]})
        }
        "batch_instances_route" => {
            let body = obj(get(inp, "body"));
            let mut action = body.get("action").cloned()
                .unwrap_or(Value::Null);
            if !truthy(&action) { action = get(inp, "action").clone(); }
            let ids = if !body.get("ids").cloned()
                .unwrap_or(Value::Null).is_null() {
                arr(body.get("ids").unwrap())
            } else { arr(get(inp, "ids")) };
            if !["start", "stop", "restart", "terminate"]
                .contains(&s(&action)) {
                return Some(with_extra(err(400, &format!(
                    "未知的批量动作：{}（只支持 start/stop/restart/terminate）",
                    py_str(&action))), m(vec![("call", json!([]))])));
            }
            if ids.is_empty() {
                return Some(with_extra(err(400, "请至少选一台实例"),
                                       m(vec![("call", json!([]))])));
            }
            if s(&action) == "terminate"
                && !truthy(body.get("confirm").unwrap_or(&Value::Null)) {
                return Some(with_extra(err(400,
                    "批量删除需要确认：请求体须含 confirm=true"),
                    m(vec![("call", json!([]))])));
            }
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            if s(&action) == "terminate" {
                let current = obj(get(inp, "current_names"));
                let confirm_names = obj(body.get("confirm_names")
                                        .unwrap_or(&Value::Null));
                for iid in &ids {
                    let cur = current.get(s(iid)).cloned()
                        .unwrap_or(Value::Null);
                    let conf = confirm_names.get(s(iid)).cloned()
                        .unwrap_or(Value::Null);
                    let cur = if truthy(&cur) { cur } else { json!("") };
                    let conf = if truthy(&conf) { conf }
                        else { json!("") };
                    if cur != conf {
                        return Some(with_extra(err(400,
                            "批量删除：实例名称确认不匹配，请刷新后重试"),
                            m(vec![("call", json!([]))])));
                    }
                }
            }
            let result = obj(get(inp, "result"));
            let succeeded = arr(result.get("succeeded")
                                .unwrap_or(&Value::Null));
            let failed = arr(result.get("failed")
                             .unwrap_or(&Value::Null));
            let mut clear = vec![json!("instances"),
                                 json!("cloudreport"), json!("quota")];
            let mut delete = Vec::new();
            if s(&action) == "terminate" {
                clear.push(json!("volumes"));
                for iid in ids_of(&Value::Array(succeeded.clone())) {
                    delete.push(json!({"cpu": iid}));
                    delete.push(json!({"credential": iid}));
                }
            }
            ok(m(vec![("action", action.clone()),
                      ("succeeded", Value::Array(succeeded)),
                      ("failed", Value::Array(failed))]),
               m(vec![("call", json!([{"batch": {
                           "action": action, "ids": ids,
                           "profile": get(inp, "profile"),
                           "region": get(inp, "region")}}])),
                      ("clear", Value::Array(clear)),
                      ("delete", Value::Array(delete))]))
        }
        "cpu_models_route" => {
            let mut models = Map::new();
            for (iid, entry) in obj(get(inp, "models")) {
                let model = entry_model(&entry, "model");
                if truthy(&model) { models.insert(iid, model); }
            }
            ok(m(vec![("cpu_models", Value::Object(models.clone())),
                      ("models", Value::Object(models))]), m(vec![]))
        }
        "instance_detail_route" => {
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            let inst = obj(&unwrap_val(get(inp, "data")));
            let mut iid = get(inp, "id").clone();
            if !truthy(&iid) { iid = inst_id(&inst); }
            let ip = if truthy(get(inp, "ip_error")) { Value::Null }
                else { get(inp, "public_ip").clone() };
            let extras_map = if get(inp, "extras").is_object() {
                obj(get(inp, "extras"))
            } else {
                let mut merged = obj(inp);
                merged.insert("id".into(), iid.clone());
                extras(&Value::Object(merged))
            };
            let mut cpu_model = get(inp, "cpu_model").clone();
            if cpu_model.is_null() {
                cpu_model = entry_model(
                    obj(get(inp, "cpu_models")).get(s(&iid))
                        .unwrap_or(&Value::Null), "model");
            }
            let mut os_version = get(inp, "os_version").clone();
            if os_version.is_null() {
                let entry = obj(get(inp, "os_versions")).get(s(&iid))
                    .cloned().unwrap_or(Value::Null);
                os_version = entry_model(&entry, "version");
                if entry.is_object() && !truthy(&os_version) {
                    os_version = entry.get("osVersion").cloned()
                        .unwrap_or(Value::Null);
                }
            }
            let cpu_error = if truthy(&cpu_model) { Value::Null }
                else { get(inp, "cpu_error").clone() };
            let formatted = format_inst(
                &Value::Object(inst.clone()), &ip, get(inp, "region"),
                get(inp, "cpu_models"), get(inp, "os_versions"),
                get(inp, "watchdog"), get(inp, "ssh_port"),
                &cpu_model, &os_version, &cpu_error);
            let mut call = vec![json!({"get_instance": {
                "id": iid, "profile": get(inp, "profile"),
                "region": get(inp, "region")}})];
            if state_of(&inst) == json!("RUNNING") && truthy(&ip)
                && (!truthy(&cpu_model) || !truthy(&os_version)) {
                call.push(json!({"refresh_detail": iid}));
            }
            let mut body = m(vec![
                ("instance", formatted), ("publicIp", ip),
                ("cpuModel", cpu_model), ("cpuError", cpu_error),
                ("labels", Value::Object(obj(get(inp, "labels")))),
                ("osVersion", os_version)]);
            for (k, v) in extras_map { body.insert(k, v); }
            ok(body, m(vec![("call", Value::Array(call))]))
        }
        "get_root_password_route" => ok(m(vec![
            ("has_password",
             json!(truthy(get(inp, "password_present"))))]), m(vec![])),
        "save_root_password_route" => {
            let body = obj(get(inp, "body"));
            let mut present = get(inp, "password_present").clone();
            if present.is_null() {
                present = body.get("password_present").cloned()
                    .unwrap_or(Value::Null);
            }
            if !truthy(&present) {
                return Some(with_extra(err(400, "密码不能为空"),
                                       m(vec![("call", json!([]))])));
            }
            if s(get(inp, "error_stage")) == "os"
                || truthy(get(inp, "error")) {
                return Some(with_extra(
                    err(500, "保存密码失败，请稍后再试"),
                    m(vec![("call", json!([]))])));
            }
            ok(m(vec![("message", json!("SSH连接密码已保存"))]),
               m(vec![("call",
                       json!([{"save_password": get(inp, "id")}]))]))
        }
        "delete_root_password_route" => {
            if s(get(inp, "error_stage")) == "os"
                || truthy(get(inp, "error")) {
                return Some(with_extra(
                    err(500, "删除密码失败，请稍后再试"),
                    m(vec![("call", json!([]))])));
            }
            ok(m(vec![("message", json!("SSH连接密码已删除"))]),
               m(vec![("call",
                       json!([{"delete_password": get(inp, "id")}]))]))
        }
        "instance_action_route" => {
            let mut action = get(inp, "action_name").clone();
            if !truthy(&action) { action = get(inp, "action").clone(); }
            if !truthy(&action) { action = get(inp, "kind").clone(); }
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            let delete = if s(&action) == "terminate" {
                json!([{"cpu": get(inp, "id")},
                       {"os": get(inp, "id")},
                       {"credential": get(inp, "id")}])
            } else { json!([]) };
            let call_key = if truthy(&action) { s(&action).to_string() }
                else { "action".into() };
            let mut call_obj = Map::new();
            call_obj.insert(call_key, json!({
                "id": get(inp, "id"), "profile": get(inp, "profile"),
                "region": get(inp, "region")}));
            ok(m(vec![("id", get(inp, "id").clone()),
                      ("action", action)]),
               m(vec![("call", json!([Value::Object(call_obj)])),
                      ("clear", json!(["instances", "cloudreport",
                                        "quota"])),
                      ("delete", delete)]))
        }
        "instance_console_route" => {
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            ok(m(vec![("id", get(inp, "id").clone()),
                      ("console", get(inp, "connection").clone())]),
               m(vec![("call", json!([{"console": {
                           "id": get(inp, "id"),
                           "profile": get(inp, "profile"),
                           "region": get(inp, "region")}}]))]))
        }
        "rename_instance_route" => {
            let body = obj(get(inp, "body"));
            let raw_name = if !body.get("name").cloned()
                .unwrap_or(Value::Null).is_null() {
                body.get("name").cloned().unwrap()
            } else { get(inp, "name").clone() };
            let name = strip(&raw_name);
            if name.is_empty() {
                return Some(with_extra(err(400, "新实例名不能为空"),
                                       m(vec![("call", json!([]))])));
            }
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            let mut detail = obj(&unwrap_val(get(inp, "detail")));
            let mut original = Value::Null;
            for k in ["name", "displayName"] {
                let v = detail.get(k).cloned().unwrap_or(Value::Null);
                if truthy(&v) { original = v; break; }
            }
            if !truthy(&original) {
                original = get(inp, "current_name").clone();
            }
            detail.insert("name".into(), json!(name));
            detail.insert("displayName".into(), json!(name));
            ok(m(vec![("id", get(inp, "id").clone()),
                      ("instance", Value::Object(detail))]),
               m(vec![("call", json!([{"rename": {
                           "id": get(inp, "id"), "name": name,
                           "original_name": original}}])),
                      ("clear", json!(["instances"]))]))
        }
        "dd_instance_route" => {
            let body = obj(get(inp, "body"));
            if !truthy(body.get("confirm").unwrap_or(&Value::Null)) {
                return Some(with_extra(err(400,
                    "一键 DD 需要确认：请求体须含 confirm=true"),
                    m(vec![("call", json!([]))])));
            }
            let stage_name = s(get(inp, "error_stage")).to_string();
            if stage_name == "resolve_value" {
                let t = get(inp, "error_text");
                return Some(with_extra(err(400,
                    if truthy(t) { s(t) } else { "未知账号" }),
                    m(vec![("call", json!([]))])));
            }
            let (name, current) = current_name(inp);
            let confirm_name = body.get("confirm_name").cloned()
                .unwrap_or(Value::Null);
            let confirm_name = if truthy(&confirm_name) { confirm_name }
                else { json!("") };
            let name_cmp = if truthy(&name) { name.clone() }
                else { json!("") };
            if confirm_name != name_cmp {
                return Some(with_extra(err(400,
                    "确认名与实例当前名不符，请完整输入实例名再确认"),
                    m(vec![("call", json!([]))])));
            }
            if stage_name == "protected" {
                let t = get(inp, "error_text");
                return Some(with_extra(err(403,
                    if truthy(t) { s(t) } else { "该实例受保护，拒绝 DD" }),
                    m(vec![("call", json!([]))])));
            }
            if stage_name == "conflict" {
                let t = get(inp, "error_text");
                return Some(with_extra(err(409,
                    if truthy(t) { s(t) } else { "已有 DD 任务在运行" }),
                    m(vec![("call", json!([]))])));
            }
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            let ip = if truthy(get(inp, "ip_error")) { Value::Null }
                else { get(inp, "public_ip").clone() };
            let mut password_present = body.get("password_present")
                .cloned().unwrap_or(Value::Null);
            if password_present.is_null() {
                password_present = get(inp, "password_present").clone();
            }
            let task_id = get(inp, "task_id").clone();
            let state_raw = state_of(&current);
            ok(m(vec![("id", get(inp, "id").clone()),
                      ("task_id", task_id.clone()),
                      ("task", task_id), ("dd", json!(true))]),
               m(vec![("call", json!([{"dd_start": {
                           "id": get(inp, "id"),
                           "name": (if truthy(&name) { name } else { get(inp, "id").clone() }),
                           "ip": ip,
                           "state": (if truthy(&state_raw) { state_raw } else { Value::Null }),
                           "shape": ({
                               let sh = current.get("shape").cloned()
                                   .unwrap_or(Value::Null);
                               if truthy(&sh) { sh } else { json!("") }
                           }),
                           "password_present":
                               truthy(&password_present),
                           "token_present":
                               truthy(get(inp, "token_present")),
                           "chat": get(inp, "chat")}}])),
                      ("clear", json!(["instances"]))]))
        }
        "terminate_instance_route" => {
            let body = obj(get(inp, "body"));
            if !truthy(body.get("confirm").unwrap_or(&Value::Null)) {
                return Some(with_extra(err(400,
                    "终止实例需要确认：请求体须含 confirm=true"),
                    m(vec![("call", json!([]))])));
            }
            let (name, _) = current_name(inp);
            let confirm_name = body.get("confirm_name").cloned()
                .unwrap_or(Value::Null);
            let confirm_name = if truthy(&confirm_name) { confirm_name }
                else { json!("") };
            let name_cmp = if truthy(&name) { name } else { json!("") };
            if confirm_name != name_cmp {
                return Some(with_extra(err(400,
                    "确认名与实例当前名不符，请完整输入实例名再确认"),
                    m(vec![("call", json!([]))])));
            }
            if let Some(bad) = stage(inp, "未知账号") {
                return Some(with_extra(bad,
                                       m(vec![("call", json!([]))])));
            }
            let preserve_raw = if !body.get("preserve_boot_volume")
                .cloned().unwrap_or(Value::Null).is_null() {
                body.get("preserve_boot_volume").cloned().unwrap()
            } else {
                body.get("preserve").cloned().unwrap_or(Value::Null)
            };
            let preserve = truthy(&preserve_raw);
            ok(m(vec![("id", get(inp, "id").clone()),
                      ("terminated", json!(true)),
                      ("preserve_boot_volume", json!(preserve))]),
               m(vec![("call", json!([{"terminate": {
                           "id": get(inp, "id"),
                           "preserve_boot_volume": preserve}}])),
                      ("clear", json!(["instances", "volumes",
                                        "cloudreport", "quota"])),
                      ("delete", json!([{"cpu": get(inp, "id")},
                                         {"credential":
                                          get(inp, "id")}]))]))
        }
        "running_change_ip_task" => {
            let iid = get(inp, "id").clone();
            let mut found = Value::Null;
            for task_v in arr(get(inp, "tasks")) {
                let task = obj(&task_v);
                let kind = task.get("kind").cloned()
                    .unwrap_or(Value::Null);
                if !["change-ip", "change_ip"].contains(&s(&kind)) {
                    continue;
                }
                let status = task.get("status").cloned()
                    .unwrap_or(Value::Null);
                if !["pending", "running"].contains(&s(&status)) {
                    continue;
                }
                let detail = task.get("detail").cloned()
                    .unwrap_or(Value::Null);
                let label = task.get("label").cloned()
                    .unwrap_or(Value::Null);
                let text = format!("{} {}",
                    if truthy(&detail) { py_str(&detail) }
                    else { String::new() },
                    if truthy(&label) { py_str(&label) }
                    else { String::new() });
                if truthy(&iid) && text.contains(s(&iid)) {
                    found = task.get("id").cloned()
                        .unwrap_or(Value::Null);
                    break;
                }
            }
            json!({"task_id": found})
        }
        "sync_bound_dns" => {
            let call = json!([{"sync_dns": {"old": get(inp, "old"),
                                            "new": get(inp, "new")}}]);
            if truthy(get(inp, "error_stage"))
                || truthy(get(inp, "error_text")) {
                return Some(json!({
                    "result": {"status": "failed",
                               "old_ip": get(inp, "old"),
                               "new_ip": get(inp, "new"),
                               "updated": [],
                               "failed": [{"name": "*",
                                           "error": if truthy(
                                               get(inp, "error_text")) {
                                               get(inp, "error_text")
                                                   .clone()
                                           } else { json!("") }}]},
                    "logs": [], "call": call}));
            }
            let result_obj = obj(get(inp, "result"));
            let result = Value::Object(result_obj.clone());
            let updated = arr(result_obj.get("updated")
                              .unwrap_or(&Value::Null));
            let failed = arr(result_obj.get("failed")
                             .unwrap_or(&Value::Null));
            let mut logs = Vec::new();
            if !updated.is_empty() {
                let names: Vec<String> = updated.iter().map(|x| {
                    if x.is_object() {
                        py_str(x.get("name").unwrap_or(&Value::Null))
                    } else { py_str(x) }
                }).collect();
                logs.push(json!(format!("绑定域名已同步到新 IP：{}",
                                        names.join("、"))));
            }
            if !failed.is_empty() {
                let parts: Vec<String> = failed.iter().map(|x| {
                    let item = obj(x);
                    format!("{}：{}",
                            py_str(item.get("name")
                                   .unwrap_or(&Value::Null)),
                            py_str(item.get("error")
                                   .unwrap_or(&Value::Null)))
                }).collect();
                logs.push(json!(format!(
                    "⚠️ 绑定域名同步失败（可重试）：{}",
                    parts.join("；"))));
            }
            json!({"result": result, "logs": logs, "call": call})
        }
        "instances_body_defaults" => json!({
            "terminate": {"confirm": false, "confirm_name": "",
                          "preserve_boot_volume": false},
            "batch": {"action": {"required": true}, "ids": [],
                      "confirm": false, "confirm_names": {}},
            "rename": {"name": {"required": true}},
            "root_password": {"password_present": false},
            "dd": {"confirm": false, "confirm_name": "",
                   "password_present": false},
            "restore": {"backup_id": "", "confirm": false},
            "create_backup": {"display_name": Value::Null,
                              "type": "FULL"},
            "change_ip": {"confirm": false, "prefix": Value::Null,
                          "max_attempts": {"default": 10, "min": 1,
                                           "max": 200}},
            "resize": {"ocpus": {"required": true},
                       "memory_gb": {"required": true},
                       "confirm": false}}),
        "instances_constants" => json!({
            "version": "3.42", "ttl": 30, "pool": 2, "semaphore": 2,
            "cooldown": 60, "reauth": ["batch", "terminate"],
            "routes": [
                {"name": "list", "method": "GET",
                 "path": "/api/instances"},
                {"name": "batch", "method": "POST",
                 "path": "/api/instances/batch"},
                {"name": "cpu", "method": "GET",
                 "path": "/api/instances/cpu-models"},
                {"name": "detail", "method": "GET",
                 "path": "/api/instances/{id}"},
                {"name": "password", "method": "GET",
                 "path": "/api/instances/{id}/root-password"},
                {"name": "action", "method": "POST",
                 "path": "/api/instances/{id}/action"},
                {"name": "console", "method": "GET",
                 "path": "/api/instances/{id}/console"},
                {"name": "rename", "method": "POST",
                 "path": "/api/instances/{id}/rename"},
                {"name": "dd", "method": "POST",
                 "path": "/api/instances/{id}/dd"},
                {"name": "terminate", "method": "DELETE",
                 "path": "/api/instances/{id}"}]}),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn batch_terminate_confirm() {
        let r = dispatch("batch_instances_route",
            &json!({"body": {"action": "terminate", "ids": ["i1"]}}))
            .unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn dd_name_mismatch() {
        let r = dispatch("dd_instance_route",
            &json!({"id": "i1",
                    "body": {"confirm": true, "confirm_name": "x"},
                    "current": {"name": "AMD_1"}})).unwrap();
        assert_eq!(r["status"], json!(400));
    }
    #[test]
    fn format_shape() {
        let r = dispatch("format_instance",
            &json!({"inst": {"id": "i1", "name": "AMD_1",
                             "state": "RUNNING"},
                    "ip": "203.0.113.1"})).unwrap();
        assert_eq!(r["publicIp"], json!("203.0.113.1"));
    }
    #[test]
    fn unknown_op_none() {
        assert!(dispatch("nope", &json!({})).is_none());
    }
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version": 1, "ok": false,
                          "error": {"code": code, "message": msg}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    if std::io::stdin().read_to_string(&mut raw).is_err() {
        fail("bad_json", "read stdin failed");
    }
    if raw.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let input = req.get("input").cloned().unwrap_or(Value::Null);
    if !input.is_object() {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"schema_version": 1,
                                             "ok": true,
                                             "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}
