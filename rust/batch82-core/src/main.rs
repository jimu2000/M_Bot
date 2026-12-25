// Batch82 pure logic core: web/tasks first half (VERSION 3.42 reconstruction).
// stdin/stdout JSON only; no network/file/env/time. SHA256/HMAC hand-written.
use serde_json::{json, Map, Value};
use std::io::Read;

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> { v.get(k) }
fn s(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(x)) => x.clone(),
        Some(Value::Bool(b)) => if *b { "True".into() } else { "False".into() },
        Some(Value::Number(n)) => n.to_string(),
        Some(other) => other.to_string(),
    }
}
fn strip(v: Option<&Value>) -> String { s(v).trim().to_string() }
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v { Some(Value::Object(o)) => o.clone(), _ => Map::new() }
}
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v { Some(Value::Array(a)) => a.clone(), _ => vec![] }
}
fn stage(inp: &Value) -> Option<String> {
    match get(inp, "error_stage") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => None,
    }
}
fn err_text(inp: &Value, default: &str) -> String {
    let v = get(inp, "error_text").or_else(|| get(inp, "error"));
    if let Some(Value::String(x)) = v { if !x.is_empty() { return x.clone(); } }
    if truthy(v) {
        if !default.is_empty() { return default.into(); }
        return s(v);
    }
    default.into()
}
fn repr_s(v: &str) -> String {
    format!("'{}'", v.replace('\\', "\\\\").replace('\'', "\\'"))
}
fn err(message: String) -> Value { json!({"ok": false, "error": message}) }
fn err_status(message: String, status: i64) -> Value {
    json!({"ok": false, "error": message, "status": status})
}

// --- SHA256 / HMAC (hand-written) ---
const K: [u32; 64] = [
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
fn sha256(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                            0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
    let bitlen = (data.len() as u64) * 8;
    let mut msg = data.to_vec();
    msg.push(0x80);
    while msg.len() % 64 != 56 { msg.push(0); }
    msg.extend_from_slice(&bitlen.to_be_bytes());
    for chunk in msg.chunks(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[i*4],chunk[i*4+1],chunk[i*4+2],chunk[i*4+3]]);
        }
        for i in 16..64 {
            let s0 = w[i-15].rotate_right(7) ^ w[i-15].rotate_right(18) ^ (w[i-15] >> 3);
            let s1 = w[i-2].rotate_right(17) ^ w[i-2].rotate_right(19) ^ (w[i-2] >> 10);
            w[i] = w[i-16].wrapping_add(s0).wrapping_add(w[i-7]).wrapping_add(s1);
        }
        let (mut a,mut b,mut c,mut dd,mut e,mut f,mut g,mut hh) =
            (h[0],h[1],h[2],h[3],h[4],h[5],h[6],h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e; e = dd.wrapping_add(t1);
            dd = c; c = b; b = a; a = t1.wrapping_add(t2);
        }
        h[0]=h[0].wrapping_add(a); h[1]=h[1].wrapping_add(b);
        h[2]=h[2].wrapping_add(c); h[3]=h[3].wrapping_add(dd);
        h[4]=h[4].wrapping_add(e); h[5]=h[5].wrapping_add(f);
        h[6]=h[6].wrapping_add(g); h[7]=h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 32];
    for i in 0..8 { out[i*4..i*4+4].copy_from_slice(&h[i].to_be_bytes()); }
    out
}
fn hmac_sha256_hex(key: &[u8], data: &[u8]) -> String {
    let mut k = if key.len() > 64 { sha256(key).to_vec() } else { key.to_vec() };
    k.resize(64, 0);
    let ipad: Vec<u8> = k.iter().map(|b| b ^ 0x36).collect();
    let opad: Vec<u8> = k.iter().map(|b| b ^ 0x5c).collect();
    let inner = sha256(&[ipad.as_slice(), data].concat());
    let outer = sha256(&[opad.as_slice(), inner.as_slice()].concat());
    outer.iter().map(|b| format!("{:02x}", b)).collect()
}
fn canonical(v: &Value) -> String {
    match v {
        Value::Object(o) => {
            let mut keys: Vec<&String> = o.keys().collect();
            keys.sort();
            let parts: Vec<String> = keys.iter()
                .map(|k| format!("{}:{}", serde_json::to_string(k).unwrap(),
                                 canonical(&o[*k])))
                .collect();
            format!("{{{}}}", parts.join(","))
        }
        Value::Array(a) => format!("[{}]",
            a.iter().map(canonical).collect::<Vec<_>>().join(",")),
        other => serde_json::to_string(other).unwrap(),
    }
}
fn signing_key(inp: &Value) -> Option<String> {
    if get(inp, "key_present") == Some(&Value::Bool(false)) { return None; }
    match get(inp, "key") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => Some("fake-signing-key".into()),
    }
}
fn plans_of(inp: &Value) -> Value {
    match get(inp, "plans") {
        Some(v @ Value::Array(_)) => v.clone(),
        _ => json!([]),
    }
}
fn plans_signature(inp: &Value) -> Value {
    let plans = plans_of(inp);
    let canon = canonical(&plans);
    let key = signing_key(inp);
    let sig = key.as_ref().map(|k| hmac_sha256_hex(k.as_bytes(), canon.as_bytes()));
    json!({"ok": true, "canonical": canon, "signature": sig,
           "key_present": key.is_some()})
}
fn sign_plans_envelope(inp: &Value) -> Value {
    let plans = plans_of(inp);
    let sig = plans_signature(inp)["signature"].clone();
    json!({"ok": true, "envelope": {"version": 1, "plans": plans, "signature": sig}})
}
fn verify_plans_envelope(inp: &Value) -> Value {
    let data = get(inp, "data").or_else(|| get(inp, "envelope"));
    let obj = match data { Some(Value::Object(o)) => o,
        _ => return json!({"ok": true, "valid": false, "reason": "not_dict"}) };
    if obj.get("version") != Some(&json!(1)) {
        return json!({"ok": true, "valid": false, "reason": "bad_version"});
    }
    if !matches!(obj.get("plans"), Some(Value::Array(_))) {
        return json!({"ok": true, "valid": false, "reason": "bad_plans"});
    }
    let sig = match obj.get("signature") {
        Some(Value::String(x)) if !x.is_empty() => x.clone(),
        _ => return json!({"ok": true, "valid": false, "reason": "bad_signature"}),
    };
    let expected = match get(inp, "expected") {
        Some(Value::String(x)) if !x.is_empty() => Some(x.clone()),
        _ => {
            let mut sub = inp.clone();
            sub["plans"] = obj["plans"].clone();
            plans_signature(&sub)["signature"].as_str().map(|x| x.to_string())
        }
    };
    let valid = expected.as_deref() == Some(sig.as_str());
    json!({"ok": true, "valid": valid,
           "reason": if valid { Value::Null } else { json!("mismatch") }})
}

const KEY_PREFIXES: [&str; 6] = ["ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com"];
fn valid_key_line(line: &str, valid_map: Option<&Value>) -> bool {
    if let Some(Value::Object(m)) = valid_map {
        if let Some(v) = m.get(line) { return truthy(Some(v)); }
    }
    let parts: Vec<&str> = line.split_whitespace().collect();
    parts.len() >= 2 && KEY_PREFIXES.contains(&parts[0]) && parts[1].len() >= 8
}
fn validate_keys_file(inp: &Value) -> Value {
    let path = strip(get(inp, "path"));
    if path.is_empty() {
        return err("抢机计划的 ssh_keys_file 不能为空".into());
    }
    if !path.ends_with(".pub") {
        return err(format!("抢机计划的 ssh_keys_file 必须是 .pub 公钥文件路径：{}", repr_s(&path)));
    }
    let resolved_in = strip(get(inp, "resolved"));
    let resolved = if resolved_in.is_empty() { path.clone() } else { resolved_in };
    if resolved.contains("/.oci/") || resolved.ends_with("/.oci") {
        return err(format!("抢机计划的 ssh_keys_file 不能指向 OCI 配置目录下的文件：{}", repr_s(&resolved)));
    }
    for p in ["/etc/", "/proc/", "/sys/", "/dev/", "/boot/"] {
        if resolved == p.trim_end_matches('/') || resolved.starts_with(p) {
            return err(format!("抢机计划的 ssh_keys_file 不在允许的路径下：{}", repr_s(&resolved)));
        }
    }
    if !truthy(get(inp, "require").or(Some(&Value::Bool(true)))) {
        return json!({"ok": true, "path": path, "resolved": resolved,
                      "keys": [], "checked": false});
    }
    if !truthy(get(inp, "exists").or(Some(&Value::Bool(true)))) {
        return err(format!("抢机计划的 ssh_keys_file 不存在或不是文件：{}", repr_s(&resolved)));
    }
    if let Some(Value::Number(n)) = get(inp, "size") {
        if n.as_f64().map(|x| x > 65536.0).unwrap_or(false) {
            return err(format!("抢机计划的 ssh_keys_file 过大（超过 64KB）：{}", repr_s(&resolved)));
        }
    }
    if stage(inp).as_deref() == Some("os") || truthy(get(inp, "read_error")) {
        return err(format!("抢机计划的 ssh_keys_file 无法读取：{}", repr_s(&resolved)));
    }
    let line_errors = d(get(inp, "line_errors"));
    let mut keys: Vec<String> = vec![];
    for (i, raw) in lst(get(inp, "lines")).iter().enumerate() {
        let line = strip(Some(raw));
        if line.is_empty() { continue; }
        if let Some(exc) = line_errors.get(&(i + 1).to_string()) {
            if truthy(Some(exc)) {
                return err(format!("抢机计划的 ssh_keys_file 第 {} 行不是有效的 SSH 公钥：{}",
                                   i + 1, s(Some(exc))));
            }
        }
        if !valid_key_line(&line, get(inp, "valid_map")) {
            return err(format!("抢机计划的 ssh_keys_file 第 {} 行不是有效的 SSH 公钥：不支持的公钥类型或格式", i + 1));
        }
        keys.push(line);
    }
    if keys.is_empty() {
        return err("抢机计划的 ssh_keys_file 内容不是有效的 SSH 公钥（文件为空）".into());
    }
    json!({"ok": true, "path": path, "resolved": resolved, "keys": keys, "checked": true})
}

fn public(rec: &Value) -> Value {
    match rec {
        Value::Object(o) => {
            let mut out = Map::new();
            for (k, v) in o {
                if k != "stop_event" && !k.starts_with('_') {
                    out.insert(k.clone(), v.clone());
                }
            }
            Value::Object(out)
        }
        _ => Value::Null,
    }
}
fn rec_of(inp: &Value) -> Option<Value> {
    match get(inp, "record") {
        Some(v @ Value::Object(_)) => Some(v.clone()),
        _ => None,
    }
}
fn task_registry_init(inp: &Value) -> Value {
    json!({"ok": true, "file": get(inp, "file").cloned().unwrap_or(Value::Null),
           "stop_events": {}, "records": [], "call": ["lock"]})
}
fn tasks_file_path(inp: &Value) -> Value {
    let f = if truthy(get(inp, "file")) { get(inp, "file").cloned() }
            else { get(inp, "store_path").cloned() };
    json!({"ok": true, "file": f.unwrap_or(Value::Null)})
}
fn recover_tasks(inp: &Value) -> Value {
    let mut out = tasks_file_path(inp);
    out["call"] = json!(["recover:web"]);
    out
}
fn create_task(inp: &Value) -> Value {
    let rec = d(get(inp, "record"));
    let pick = |k: &str, fallback: Value| rec.get(k).cloned().unwrap_or(fallback);
    let id = pick("id", get(inp, "task_id").cloned()
        .or_else(|| get(inp, "id").cloned()).unwrap_or(json!("task-1")));
    let task = json!({
        "id": id,
        "kind": pick("kind", get(inp, "kind").cloned().unwrap_or(json!(""))),
        "detail": pick("detail", get(inp, "detail").cloned().unwrap_or(json!(""))),
        "label": pick("label", get(inp, "label").cloned().unwrap_or(json!(""))),
        "status": pick("status", json!("pending")),
        "log": pick("log", json!([])),
        "result": pick("result", Value::Null),
    });
    json!({"ok": true, "task": task, "id": task["id"].clone(),
           "call": ["create:web", "stop_event"]})
}
fn get_task(inp: &Value) -> Value {
    json!({"ok": true, "task": rec_of(inp).map(|r| public(&r)).unwrap_or(Value::Null)})
}
fn list_tasks(inp: &Value) -> Value {
    let tasks: Vec<Value> = lst(get(inp, "records")).iter()
        .filter(|r| matches!(r, Value::Object(_))).map(public).collect();
    json!({"ok": true, "tasks": tasks})
}
fn attach_stop_event(inp: &Value) -> Value {
    if truthy(get(inp, "has_stop")) {
        return json!({"ok": true, "attached": true, "stop_event": true});
    }
    if rec_of(inp).is_none() {
        return json!({"ok": true, "attached": false, "stop_event": false});
    }
    json!({"ok": true, "attached": true, "stop_event": true})
}
fn get_stop_event(inp: &Value) -> Value {
    let events = d(get(inp, "events"));
    let id = get(inp, "id").cloned().unwrap_or(Value::Null);
    let found = match &id {
        Value::String(x) => truthy(events.get(x)),
        _ => false,
    };
    json!({"ok": true, "id": id, "stop_event": found})
}
fn update_task(inp: &Value) -> Value {
    if stage(inp).as_deref() == Some("os") || truthy(get(inp, "error")) {
        return json!({"ok": true, "task": null,
                      "warning": err_text(inp, "os error")});
    }
    match rec_of(inp) {
        None => json!({"ok": true, "task": null, "warning": null}),
        Some(rec) => {
            let mut task = public(&rec);
            for (k, v) in d(get(inp, "fields")) { task[k] = v; }
            json!({"ok": true, "task": task, "warning": null})
        }
    }
}
fn set_field(inp: &Value, field: &str) -> Value {
    match rec_of(inp) {
        None => json!({"ok": true, "updated": false, "task": null}),
        Some(rec) => {
            let mut task = public(&rec);
            if field == "log" {
                let mut log = lst(task.get("log"));
                log.push(get(inp, "value").cloned().unwrap_or(Value::Null));
                task["log"] = Value::Array(log);
            } else {
                task[field] = get(inp, "value").cloned().unwrap_or(Value::Null);
            }
            json!({"ok": true, "updated": true, "task": task})
        }
    }
}
fn cancel_task(inp: &Value) -> Value {
    let rec = rec_of(inp);
    if truthy(get(inp, "has_stop")) {
        let status_ok = rec.as_ref()
            .map(|r| matches!(r.get("status").and_then(|x| x.as_str()),
                              Some("pending") | Some("running")))
            .unwrap_or(false);
        if !status_ok {
            return json!({"ok": true, "cancelled": false,
                          "task": rec.map(|r| public(&r)).unwrap_or(Value::Null)});
        }
        let mut task = public(rec.as_ref().unwrap());
        task["status"] = json!("cancelled");
        let mut log = lst(task.get("log"));
        log.push(json!("任务已取消。"));
        task["log"] = Value::Array(log);
        return json!({"ok": true, "cancelled": true, "task": task});
    }
    json!({"ok": true, "cancelled": truthy(get(inp, "request_result")),
           "task": rec.map(|r| public(&r)).unwrap_or(Value::Null),
           "call": ["request_cancel"]})
}
fn delete_task(inp: &Value) -> Value {
    match rec_of(inp) {
        None => json!({"ok": true, "deleted": false}),
        Some(rec) => {
            if matches!(rec.get("status").and_then(|x| x.as_str()),
                        Some("pending") | Some("running")) {
                return json!({"ok": true, "deleted": false});
            }
            let del = get(inp, "delete_result").cloned().unwrap_or(json!(true));
            json!({"ok": true, "deleted": truthy(Some(&del)),
                   "call": ["pop", "delete"]})
        }
    }
}
fn reset_tasks(_inp: &Value) -> Value {
    json!({"ok": true, "stop_events": {}, "records": [],
           "call": ["stop_clear", "records_clear"]})
}

fn identity(key: &str) -> String {
    let parts: Vec<&str> = key.trim().split_whitespace().collect();
    if parts.len() >= 2 { format!("{} {}", parts[0], parts[1]) }
    else { key.trim().to_string() }
}
fn guard_keys(inp: &Value) -> Value {
    if truthy(get(inp, "error")) || stage(inp).as_deref() == Some("os") {
        return json!({"ok": true, "keys": []});
    }
    let pubk = strip(get(inp, "pub").or_else(|| get(inp, "guard")));
    json!({"ok": true, "keys": if pubk.is_empty() { json!([]) } else { json!([pubk]) }})
}
fn guard_from_payload(inp: &Value) -> Value {
    let mut user_ids: Vec<String> = lst(get(inp, "user_keys")).iter()
        .map(|k| identity(&s(Some(k)))).collect();
    for ident in lst(get(inp, "identities")) { user_ids.push(s(Some(&ident))); }
    let guard: Vec<String> = lst(get(inp, "keys")).iter()
        .map(|k| strip(Some(k)))
        .filter(|k| !k.is_empty() && !user_ids.contains(&identity(k)))
        .collect();
    json!({"ok": true, "guard_keys": guard})
}
fn support_files() -> Vec<Value> {
    vec![
        json!({"name": "vps_security_guard", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard"}),
        json!({"name": "vps_security_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/vps_security_guard.sh"}),
        json!({"name": "traffic_guard.sh", "mode": 0o755, "remote": "/usr/local/bin/traffic_guard.sh"}),
        json!({"name": "bark_notify.sh", "mode": 0o700, "remote": "/usr/local/bin/bark_notify.sh"}),
        json!({"name": "security_guard.conf", "mode": 0o700, "remote": "/usr/local/bin/security_guard.conf"}),
    ]
}
fn dd_payload(inp: &Value) -> Value {
    let mut warnings: Vec<String> = vec![];
    let mut files: Vec<Value> = vec![];
    let install = truthy(get(inp, "install").or(Some(&Value::Bool(true))));
    if install {
        let existing = get(inp, "existing");
        for f in support_files() {
            let name = f["name"].as_str().unwrap().to_string();
            let present = match existing {
                None | Some(Value::Null) => true,
                Some(v) => lst(Some(v)).iter().any(|x| s(Some(x)) == name),
            };
            if present {
                let mut file = f.clone();
                file["content_present"] = json!(true);
                files.push(file);
            }
        }
    }
    let bark = if truthy(get(inp, "bark_error")) { Map::new() }
               else { d(get(inp, "bark")) };
    if truthy(bark.get("key_present")) && truthy(bark.get("server"))
        && truthy(bark.get("device")) {
        files.push(json!({"name": "bark_traffic.conf", "mode": 0o600,
                          "remote": "/root/bark_traffic.conf", "content_present": true}));
        files.push(json!({"name": "bark_enc.conf", "mode": 0o600,
                          "remote": "/root/bark_enc.conf", "content_present": true}));
    }
    let mut user_keys: Vec<String> = vec![];
    let mut guard: Option<String> = None;
    if truthy(get(inp, "guard_error")) {
        warnings.push("guard 公钥读取失败，已忽略".into());
    } else {
        let g = strip(get(inp, "guard"));
        if !g.is_empty() {
            let gv = truthy(get(inp, "guard_valid").or(Some(&Value::Bool(true))));
            if gv && valid_key_line(&g, get(inp, "valid_map")) {
                guard = Some(g);
            } else {
                warnings.push("guard 公钥校验失败，已忽略".into());
            }
        }
    }
    if truthy(get(inp, "file_error")) || stage(inp).as_deref() == Some("os") {
        warnings.push("ssh_keys_file 读取失败，已忽略".into());
    } else {
        let mut invalid = 0;
        for raw in lst(get(inp, "file_lines")) {
            let line = strip(Some(&raw));
            if line.is_empty() || line.starts_with('#') { continue; }
            if valid_key_line(&line, get(inp, "valid_map")) {
                user_keys.push(line);
            } else { invalid += 1; }
        }
        if invalid > 0 {
            warnings.push(format!("ssh_keys_file 有 {} 行不是有效的 SSH 公钥，已忽略", invalid));
        }
    }
    for raw in lst(get(inp, "public_keys")) {
        let line = strip(Some(&raw));
        if line.is_empty() { continue; }
        if valid_key_line(&line, get(inp, "valid_map")) {
            user_keys.push(line);
        } else {
            warnings.push("有一条公钥校验失败，已忽略".into());
        }
    }
    if let Some(g) = &guard {
        let gid = identity(g);
        user_keys.retain(|k| identity(k) != gid);
    }
    let mut seen: Vec<String> = vec![];
    let mut deduped: Vec<String> = vec![];
    for k in user_keys {
        let ident = identity(&k);
        if !seen.contains(&ident) { seen.push(ident); deduped.push(k); }
    }
    let mut keys: Vec<String> = vec![];
    if let Some(g) = &guard { keys.push(g.clone()); }
    keys.extend(deduped.iter().cloned());
    let mut parts: Vec<String> = vec![];
    if install {
        let sec = strip(get(inp, "security_script"));
        if !sec.is_empty() { parts.push(sec.trim_end_matches('\n').to_string()); }
    }
    let user_script = strip(get(inp, "user_script"));
    if !user_script.is_empty() { parts.push(user_script); }
    json!({"ok": true, "files": files, "combined_script": parts.join("\n\n"),
           "keys": keys, "user_keys": deduped,
           "guard": guard.map(|g| json!(g)).unwrap_or(Value::Null),
           "warnings": warnings})
}

fn image_region_of(iid: Option<&Value>) -> Option<String> {
    if let Some(Value::String(x)) = iid {
        let parts: Vec<&str> = x.split('.').collect();
        if parts.len() >= 4 && parts[0] == "ocid1" && parts[1] == "image"
            && parts[2] == "oc1" && !parts[3].is_empty() {
            return Some(parts[3].to_lowercase());
        }
    }
    None
}
fn image_region(inp: &Value) -> Value {
    let iid = get(inp, "id").or_else(|| get(inp, "image_id"));
    json!({"ok": true, "region": image_region_of(iid)})
}
fn validate_image_region(inp: &Value) -> Value {
    let img = image_region_of(get(inp, "id").or_else(|| get(inp, "image_id")));
    let expected = strip(get(inp, "region")).to_lowercase();
    if let Some(img) = &img {
        if !expected.is_empty() && *img != expected {
            return err(format!("镜像是 {} 区的，与所选区域 {} 不一致：请用 {} 区的镜像 OCID，或切到 {} 区的账号/区域再创建。",
                               img, expected, expected, img));
        }
    }
    json!({"ok": true, "region": img,
           "expected": if expected.is_empty() { Value::Null } else { json!(expected) }})
}
fn resolve_grab_image(inp: &Value) -> Value {
    let iid = get(inp, "id").or_else(|| get(inp, "image_id"));
    let mut arch: Option<&str> = None;
    if let Some(Value::String(x)) = iid {
        if x.ends_with("-aarch64") { arch = Some("aarch64"); }
        else if x.ends_with("-x86") { arch = Some("x86_64"); }
    }
    let arch = match arch {
        None => return json!({"ok": true,
            "image_id": match iid { Some(Value::String(x)) => json!(x), _ => Value::Null },
            "arch": null}),
        Some(a) => a,
    };
    let region = strip(get(inp, "cli_region").or_else(|| get(inp, "region"))).to_lowercase();
    let compartment = truthy(get(inp, "compartment").or(Some(&Value::Bool(true))));
    if region.is_empty() || !compartment
        || get(inp, "callable") == Some(&Value::Bool(false)) {
        return json!({"ok": true, "image_id": null, "arch": arch});
    }
    let table = d(get(inp, "table"));
    let table_id = s(table.get(arch));
    if !table_id.is_empty()
        && image_region_of(Some(&json!(table_id))).as_deref() == Some(region.as_str()) {
        return json!({"ok": true, "image_id": table_id, "arch": arch});
    }
    let resolved = get(inp, "resolved");
    let image_id = if truthy(resolved) { resolved.cloned().unwrap() }
                   else if table_id.is_empty() { Value::Null }
                   else { json!(table_id) };
    json!({"ok": true, "image_id": image_id, "arch": arch})
}
fn effective_dd_port(inp: &Value) -> Value {
    let params = d(get(inp, "params"));
    let dd = params.get("dd").or_else(|| get(inp, "dd"));
    if !truthy(dd) { return json!({"ok": true, "port": 22}); }
    if truthy(get(inp, "error")) { return json!({"ok": true, "port": 16789}); }
    let normalized = get(inp, "normalized").or_else(|| params.get("port"));
    let port = match normalized {
        Some(Value::Number(n)) if n.as_i64().is_some() => n.as_i64().unwrap(),
        _ => 16789,
    };
    json!({"ok": true, "port": port})
}
fn sync_ssh_firewall(inp: &Value) -> Value {
    if !truthy(get(inp, "cli_present").or(Some(&Value::Bool(true))))
        || !truthy(get(inp, "id")) {
        return json!({"ok": true, "result": null, "line": null});
    }
    if truthy(get(inp, "error"))
        || matches!(stage(inp).as_deref(), Some("value") | Some("os")) {
        return json!({"ok": true, "result": null,
                      "warning": err_text(inp, "sync failed"), "line": null});
    }
    let result = d(get(inp, "result"));
    let new = s(get(inp, "new"));
    let status = if truthy(result.get("status")) { s(result.get("status")) }
                 else { "ok".into() };
    let removed = if truthy(result.get("removed")) { s(result.get("removed")) }
                  else { "0".into() };
    let skipped = lst(result.get("skipped"));
    let mut line = format!("OCI 防火墙 SSH 端口同步：目标 {}，状态 {}，清理旧规则 {} 条",
                           new, status, removed);
    if !skipped.is_empty() {
        line += &format!("，{} 层已全放通、跳过", skipped.len());
    }
    if truthy(result.get("warning")) {
        line += &format!("；{}", s(result.get("warning")));
    }
    let log = if truthy(get(inp, "log").or(Some(&Value::Bool(true)))) {
        json!(line)
    } else { Value::Null };
    json!({"ok": true, "result": Value::Object(result), "line": line, "log": log})
}
fn running_blocking_task(inp: &Value) -> Value {
    let mut kinds: Vec<String> = lst(get(inp, "kinds")).iter()
        .map(|k| s(Some(k))).collect();
    if kinds.is_empty() { kinds = vec!["dd".into(), "change-ip".into()]; }
    let tid = get(inp, "id");
    for t in lst(get(inp, "tasks")) {
        if !matches!(t, Value::Object(_)) { continue; }
        let kind = s(t.get("kind"));
        if !kinds.contains(&kind) { continue; }
        if !matches!(t.get("status").and_then(|x| x.as_str()),
                     Some("pending") | Some("running")) { continue; }
        let hay = format!("{} {}", s(t.get("detail")), s(t.get("label")));
        if truthy(tid) && hay.contains(&s(tid)) {
            return json!({"ok": true, "blocking": {"kind": t.get("kind").cloned().unwrap_or(Value::Null),
                                                    "id": t.get("id").cloned().unwrap_or(Value::Null)}});
        }
    }
    json!({"ok": true, "blocking": null})
}
fn start_dd(inp: &Value) -> Value {
    if !truthy(get(inp, "enabled").or(Some(&Value::Bool(true)))) {
        return err_status("DD 已暂停维护，请勿使用".into(), 400);
    }
    let ip = get(inp, "ip").cloned().unwrap_or(Value::Null);
    let ip_ok = truthy(Some(&ip));
    if !truthy(get(inp, "configured").or(Some(&Value::Bool(true)))) {
        return err_status("受保护实例名单未配置（MBOT_PROTECTED_DD_IPS），一键 DD 已拒绝执行；请在服务端配置受保护实例 IP，确无受保护实例时填 none 后重试".into(), 400);
    }
    if ip_ok && truthy(get(inp, "protected")) {
        return err_status("该实例是受保护实例（面板本机 / 哨兵），绝不能 DD".into(), 403);
    }
    if !ip_ok {
        return err_status("实例暂无公网 IP，无法 DD".into(), 400);
    }
    let state = get(inp, "state");
    if truthy(state) && s(state) != "RUNNING" {
        return err_status(format!("实例未运行（{}），无法 DD", s(state)), 400);
    }
    if truthy(get(inp, "blocking")) {
        let kind = match get(inp, "blocking") {
            Some(Value::Object(o)) => s(o.get("kind")),
            _ => "dd".into(),
        };
        let label = if kind == "dd" || kind.is_empty() { "DD" } else { "换 IP" };
        return err_status(format!("这台实例正在跑{}任务，请等任务结束后再 DD", label), 409);
    }
    if !truthy(get(inp, "password_present")) && !truthy(get(inp, "stored_present")) {
        return err_status("凭据库里没有这台的 root 密码，请填写当前 root 密码".into(), 400);
    }
    if truthy(get(inp, "password_error")) {
        let exc = err_text(inp, &s(get(inp, "password_error")));
        return err_status(format!("root 密码不符合 DD 要求：{}", exc), 400);
    }
    let recorded = match get(inp, "recorded") {
        Some(Value::Number(n)) => n.as_i64(),
        _ => None,
    };
    let trigger = recorded.unwrap_or(22);
    let new_port = recorded.unwrap_or(16789);
    let name_in = s(get(inp, "name"));
    let name = if name_in.is_empty() { s(get(inp, "id")) } else { name_in };
    let shape = s(get(inp, "shape"));
    let expected = if shape.contains("A1") { "约 10 分钟" } else { "约 20 分钟" };
    let mut log: Vec<String> = vec![format!(
        "一键 DD 已开始：{}（{}），Debian 13，密码登录保持开启，IPv6 关闭，guard 公钥已添加，SSH 端口 {}，预计{}（ARM 约 10 分钟 / AMD 约 20 分钟）。",
        name, s(Some(&ip)), new_port, expected)];
    let events = d(get(inp, "events"));
    let outcome = {
        let o = s(events.get("outcome"));
        if !o.is_empty() { o }
        else {
            let o2 = s(get(inp, "outcome"));
            if o2.is_empty() { "done".into() } else { o2 }
        }
    };
    let actual = events.get("actual_port").cloned()
        .or_else(|| get(inp, "actual_port").cloned())
        .filter(|v| truthy(Some(v)))
        .unwrap_or(json!(new_port));
    let payload = d(get(inp, "payload"));
    let result = json!({"id": get(inp, "id").cloned().unwrap_or(Value::Null),
                        "name": name, "ip": ip, "port": actual});
    let mut call: Vec<&str> = vec!["create:dd", "start_dd"];
    let status: &str;
    if outcome == "cancelled" {
        status = "cancelled";
        log.push("任务已取消。".into());
    } else if ["timeout", "init_failed", "trigger", "host"].contains(&outcome.as_str()) {
        status = "failed";
        let msg = s(events.get("message"));
        log.push(if msg.is_empty() { "❌ DD 初始化失败".into() } else { msg });
        call.extend(["notify:dual", "schedule"]);
    } else {
        status = "done";
        if truthy(events.get("save_error")) {
            log.push(format!("root 密码保存失败：{}", s(events.get("save_error"))));
        }
        log.push("✅ 初始化完成".into());
        call.extend(["delete_os", "sync_firewall", "save_password",
                     "notify:dual", "schedule"]);
    }
    let task_id = get(inp, "task_id").cloned().unwrap_or(json!("task-1"));
    let task = json!({"id": task_id, "kind": "dd",
                      "detail": format!("实例 {} 一键 DD 到 Debian 13", name),
                      "label": format!("DD · {}", s(get(inp, "id"))),
                      "status": status, "log": log, "result": result});
    let mut payload_keys: Vec<String> = payload.keys().cloned().collect();
    payload_keys.sort();
    json!({"ok": true, "task": task, "id": task_id, "status": status,
           "result": result, "log": log, "trigger_port": trigger,
           "new_port": new_port, "expected": expected,
           "payload_keys": payload_keys, "call": call,
           "notify": {"token_present": truthy(get(inp, "token_present")),
                      "chat": get(inp, "chat").cloned().unwrap_or(Value::Null),
                      "lang": if truthy(get(inp, "lang")) { s(get(inp, "lang")) } else { "zh".into() },
                      "password_present": true,
                      "init": outcome == "done"}})
}
fn tasks_constants(_inp: &Value) -> Value {
    json!({"ok": true, "version": 1,
           "plan_defaults": {"shape": "VM.Standard.A1.Flex", "ocpus": 1,
                             "memory_gb": 6, "boot_gb": 47, "ssh_keys_file": "",
                             "region": "",
                             "compartment": "ocid1.compartment.oc1..xxxxxxxx"},
           "shapes": ["VM.Standard.E2.1.Micro", "VM.Standard.A1.Flex"],
           "max_ocpus": 4, "max_memory_gb": 24, "sync_interval": 60,
           "cutoff": 1795968000,
           "blocked_prefixes": ["/etc/", "/proc/", "/sys/", "/dev/", "/boot/"],
           "key_prefixes": KEY_PREFIXES,
           "placeholder_suffixes": ["-aarch64", "-x86"],
           "dd_disabled_message": "DD 已暂停维护，请勿使用",
           "support": support_files()})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "plans_signature" => plans_signature(inp),
        "sign_plans_envelope" => sign_plans_envelope(inp),
        "verify_plans_envelope" => verify_plans_envelope(inp),
        "validate_keys_file" => validate_keys_file(inp),
        "task_registry_init" => task_registry_init(inp),
        "tasks_file_path" => tasks_file_path(inp),
        "recover_tasks" => recover_tasks(inp),
        "create_task" => create_task(inp),
        "get_task" => get_task(inp),
        "list_tasks" => list_tasks(inp),
        "attach_stop_event" => attach_stop_event(inp),
        "get_stop_event" => get_stop_event(inp),
        "update_task" => update_task(inp),
        "append_task_log" => set_field(inp, "log"),
        "set_task_status" => set_field(inp, "status"),
        "set_task_result" => set_field(inp, "result"),
        "cancel_task" => cancel_task(inp),
        "delete_task" => delete_task(inp),
        "reset_tasks" => reset_tasks(inp),
        "guard_keys" => guard_keys(inp),
        "guard_from_payload" => guard_from_payload(inp),
        "dd_payload" => dd_payload(inp),
        "image_region" => image_region(inp),
        "validate_image_region" => validate_image_region(inp),
        "resolve_grab_image" => resolve_grab_image(inp),
        "effective_dd_port" => effective_dd_port(inp),
        "sync_ssh_firewall" => sync_ssh_firewall(inp),
        "running_blocking_task" => running_blocking_task(inp),
        "start_dd" => start_dd(inp),
        "tasks_constants" => tasks_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false, "error": {"code": code, "message": message}}));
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
        Err(_) => fail("bad_json", "invalid json"),
    };
    if req.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = match req.get("op").and_then(|v| v.as_str()) {
        Some(o) => o.to_string(),
        None => fail("bad_input", "op required"),
    };
    let inp = req.get("input").cloned().unwrap_or(json!({}));
    if !matches!(inp, Value::Object(_)) {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn sha256_abc() {
        let h: String = sha256(b"abc").iter().map(|b| format!("{:02x}", b)).collect();
        assert_eq!(h, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }
    #[test]
    fn hmac_rfc4231() {
        assert_eq!(hmac_sha256_hex(&[0x0b; 20], b"Hi There"),
                   "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7");
    }
    #[test]
    fn canonical_sorts_keys() {
        assert_eq!(canonical(&json!([{"b": 1, "a": "甲"}])), "[{\"a\":\"甲\",\"b\":1}]");
    }
    #[test]
    fn constants_ok() {
        assert_eq!(tasks_constants(&json!({}))["cutoff"], json!(1795968000));
    }
}
