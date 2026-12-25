//! Batch71 pure-logic core: web/routes/profiles (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic fake PEM
//! shape only; credentials presence only.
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
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value { inp.get(k).unwrap_or(&Value::Null) }
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn err(status: i64, msg: String) -> Value {
    json!({"status":status,"body":{"ok":false,"error":msg}})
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
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn num_out(x: f64) -> Value {
    if x == x.trunc() && x.abs() < 1e15 { json!(x as i64) } else { json!(x) }
}
fn profile_names(profiles: &Value) -> Vec<Value> {
    arr(profiles).iter().map(|p| {
        if p.is_object() { get(p, "name").clone() } else { p.clone() }
    }).collect()
}
fn store_of(inp: &Value) -> Vec<Value> {
    arr(get(inp, "store")).into_iter().filter(|e| e.is_object()).collect()
}

fn op_pending_create(inp: &Value) -> Value {
    let token = if truthy(get(inp, "token")) {
        get(inp, "token").clone()
    } else { json!("<token>") };
    let expire = if get(inp, "expire").is_null() {
        600.0
    } else { num(get(inp, "expire")) };
    let expires = num(get(inp, "now")) + expire;
    let mut store: Vec<Value> = store_of(inp).into_iter()
        .filter(|e| get(e, "id") != &token).collect();
    store.push(json!({"id":token,"expires":num_out(expires),
                      "profiles":get(inp,"profiles").clone(),
                      "cf":get(inp,"cf").clone()}));
    json!({"token":token,"expires":num_out(expires),"store":store})
}
fn op_pending_consume(inp: &Value) -> Value {
    let store = store_of(inp);
    let pid = get(inp, "id").clone();
    if !truthy(&pid) {
        return json!({"item":null,"store":store});
    }
    let mut item: Option<Value> = None;
    let mut rest: Vec<Value> = Vec::new();
    for e in store {
        if item.is_none() && get(&e, "id") == &pid {
            item = Some(e);
        } else {
            rest.push(e);
        }
    }
    match item {
        Some(it) if num(get(&it, "expires")) > num(get(inp, "now")) => {
            json!({"item":{"profiles":get(&it,"profiles").clone(),
                           "cf":get(&it,"cf").clone(),
                           "expires":get(&it,"expires").clone()},
                   "store":rest})
        }
        _ => json!({"item":null,"store":rest}),
    }
}
fn op_pending_reset(_inp: &Value) -> Value {
    json!({"store":[],"cleared":true})
}
fn op_is_private_key(inp: &Value) -> Value {
    if truthy(get(inp, "decode_error")) { return json!(false); }
    let text = s(get(inp, "text"));
    if !text.contains("-----BEGIN") || !text.contains("PRIVATE KEY-----")
        || !text.contains("-----END") {
        return json!(false);
    }
    let results = get(inp, "parse_results");
    if truthy(get(results, "import_error")) { return json!(false); }
    for kind in ["RSA", "Ed25519", "ECDSA"] {
        match s(get(results, kind)) {
            "ok" => return json!(true),
            "os" | "value" | "import_error" => return json!(false),
            _ => {}
        }
    }
    json!(false)
}
fn norm_path(p: &Value) -> String {
    let p = s(p).trim();
    let absolute = p.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for seg in p.split('/') {
        match seg {
            "" | "." => {}
            ".." => { parts.pop(); }
            other => parts.push(other),
        }
    }
    let joined = parts.join("/");
    if absolute {
        format!("/{}", joined)
    } else if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}
fn op_key_under_home(inp: &Value) -> Value {
    if s(get(inp, "home")).trim().is_empty()
        || s(get(inp, "target")).trim().is_empty() {
        return json!(false);
    }
    let home = norm_path(get(inp, "home"));
    let target = norm_path(get(inp, "target"));
    if target == home { return json!(true); }
    let prefix = if home.ends_with('/') { home } else { format!("{}/", home) };
    json!(target.starts_with(&prefix))
}
fn op_configured_key_files(inp: &Value) -> Value {
    if truthy(get(inp, "error")) { return json!({}); }
    let mut out = Map::new();
    for (name, v) in obj(get(inp, "parsed")) {
        let val = if v.is_object() {
            let k = get(&v, "key_file");
            if truthy(k) { k.clone() } else { json!("") }
        } else if v.is_string() {
            v.clone()
        } else {
            json!("")
        };
        out.insert(name, val);
    }
    Value::Object(out)
}
fn sorted_values(mut vals: Vec<Value>) -> Vec<Value> {
    vals.sort_by(|a, b| py_str(a).cmp(&py_str(b)));
    vals
}
fn op_ordered_regions(inp: &Value) -> Value {
    let home = get(inp, "home").clone();
    let labels = get(inp, "labels");
    let mut codes: Vec<Value> = Vec::new();
    for c in arr(get(inp, "codes")) {
        if truthy(&c) && !codes.contains(&c) { codes.push(c); }
    }
    let mut ordered: Vec<Value> = Vec::new();
    if truthy(&home) { ordered.push(home.clone()); }
    let rest: Vec<Value> = codes.into_iter().filter(|c| c != &home).collect();
    ordered.extend(sorted_values(rest));
    let out: Vec<Value> = ordered.iter().map(|c| {
        let label = labels.get(s(c)).cloned()
            .filter(|v| truthy(v)).unwrap_or_else(|| c.clone());
        json!({"code":c,"label":label,"isHome":c == &home})
    }).collect();
    Value::Array(out)
}
fn exists_for(exists: &Value, name: &Value, key: &Value) -> bool {
    match exists {
        Value::Object(o) => {
            if let Some(v) = o.get(s(name)) {
                truthy(v)
            } else {
                truthy(o.get(s(key)).unwrap_or(&Value::Null))
            }
        }
        Value::Array(a) => a.contains(key),
        other => truthy(other),
    }
}
fn pick<'a>(map: &'a Value, name: &Value) -> &'a Value {
    map.get(s(name)).unwrap_or(&Value::Null)
}
fn op_list_profiles(inp: &Value) -> Value {
    let counts = get(inp, "counts");
    let regions = get(inp, "regions");
    let key_files = get(inp, "key_files");
    let labels = get(inp, "labels");
    let display = get(inp, "display");
    let exists = get(inp, "exists");
    let mut out: Vec<Value> = Vec::new();
    for p in arr(get(inp, "profiles")) {
        let p = if p.is_object() { p } else { json!({}) };
        let name = get(&p, "name").clone();
        let key0 = pick(key_files, &name);
        let key = if truthy(key0) {
            key0.clone()
        } else if truthy(get(&p, "key_file")) {
            get(&p, "key_file").clone()
        } else {
            json!("")
        };
        let label = if truthy(get(&p, "label")) {
            get(&p, "label").clone()
        } else if truthy(pick(labels, &name)) {
            pick(labels, &name).clone()
        } else {
            name.clone()
        };
        let count = if counts.get(s(&name)).is_some() {
            pick(counts, &name).clone()
        } else {
            json!(0)
        };
        let regs = pick(regions, &name);
        let disp = pick(display, &name);
        out.push(json!({
            "name":name,"region":get(&p,"region").clone(),"label":label,
            "count":count,
            "regions":if truthy(regs) { regs.clone() } else { json!([]) },
            "display":if truthy(disp) { disp.clone() } else { label.clone() },
            "key_file":key,
            "ready":truthy(&key) && exists_for(exists, &name, &key)
        }));
    }
    json!({"status":200,
           "body":{"ok":true,"default":get(inp,"default").clone(),"profiles":out},
           "call":{"reload":true,"counts":true,"regions":true,"key_files":true}})
}
fn op_profile_role(inp: &Value) -> Value {
    let profile = get(inp, "profile").clone();
    if !profile_names(get(inp, "profiles")).contains(&profile) {
        return err(400, format!("未知账号：{}", py_str(&profile)));
    }
    let mut body = Map::new();
    body.insert("ok".into(), json!(true));
    body.insert("profile".into(), profile);
    for (k, v) in obj(get(inp, "info")) { body.insert(k, v); }
    json!({"status":200,"body":Value::Object(body),"call":{"role":true}})
}
fn op_refresh(inp: &Value) -> Value {
    if !truthy(get(inp, "mbot_present")) {
        return err(500, "统一配置加载失败，无法刷新".into());
    }
    if truthy(get(inp, "error_text")) {
        return err(500, format!("重新读取配置失败：{}",
                                py_str(get(inp, "error_text"))));
    }
    let before = profile_names(get(inp, "before"));
    let after = profile_names(get(inp, "after"));
    let mut added: Vec<Value> = Vec::new();
    for x in &after {
        if !before.contains(x) && !added.contains(x) { added.push(x.clone()); }
    }
    let mut removed: Vec<Value> = Vec::new();
    for x in &before {
        if !after.contains(x) && !removed.contains(x) { removed.push(x.clone()); }
    }
    let added = sorted_values(added);
    let removed = sorted_values(removed);
    let profiles = sorted_values(after);
    let bot = !added.is_empty() || !removed.is_empty();
    json!({"status":200,
           "body":{"ok":true,"profiles":profiles,"count":profiles.len(),
                   "added":added,"removed":removed,"bot_restart":bot},
           "call":{"bootstrap":true,"reload":true,"clear_cache":true}})
}
fn op_upload_key(inp: &Value) -> Value {
    let profile = get(inp, "profile").clone();
    if !profile_names(get(inp, "profiles")).contains(&profile) {
        return err(404, format!("没有这个账号：{}", py_str(&profile)));
    }
    let target = get(inp, "target").clone();
    if !truthy(&target) {
        return err(400, format!("账号「{}」的配置里没有 key_file",
                                py_str(&profile)));
    }
    if !truthy(get(inp, "under_home")) {
        return err(400, "私钥路径不在 home 下，拒绝写入".into());
    }
    if num(get(inp, "raw_len")) > 16384.0 {
        return err(400, "私钥文件超过 16KB".into());
    }
    if !truthy(get(inp, "is_key")) {
        return err(400, "上传的不是可用私钥文件（需含 -----BEGIN ... \
                         PRIVATE KEY-----且能实际解析）".into());
    }
    if s(get(inp, "error_stage")) == "write_os" {
        return err(500, format!("写入私钥失败：{}",
                                py_str(get(inp, "error_text"))));
    }
    json!({"status":200,
           "body":{"ok":true,"profile":profile,"key_file":target,"ready":true},
           "call":{"read_limit":16385,"makedirs_parent":true,
                   "atomic_replace":true,"chmod":384}})
}
fn op_delete_profile(inp: &Value) -> Value {
    let profile = get(inp, "profile").clone();
    let profiles = profile_names(get(inp, "profiles"));
    if !profiles.contains(&profile) {
        return err(404, format!("没有这个账号：{}", py_str(&profile)));
    }
    if profiles.len() <= 1 {
        return err(400, "至少保留一个账号".into());
    }
    let doomed = get(inp, "doomed").clone();
    let mut remaining_keys: Vec<Value> = Vec::new();
    for r in arr(get(inp, "remaining")) {
        if r.is_object() {
            if truthy(get(&r, "key_file")) {
                remaining_keys.push(get(&r, "key_file").clone());
            }
        } else if truthy(&r) {
            remaining_keys.push(r);
        }
    }
    let key_removed = truthy(&doomed) && truthy(get(inp, "under_home"))
        && !remaining_keys.contains(&doomed)
        && truthy(get(inp, "exists"))
        && !truthy(get(inp, "unlink_error"));
    json!({"status":200,
           "body":{"ok":true,"profile":profile,
                   "config_removed":truthy(get(inp,"config_removed")),
                   "env_removed":truthy(get(inp,"env_removed")),
                   "key_removed":key_removed,"bot_restart":true},
           "call":{"remove_config":true,
                   "remove_env":format!("MBOT_COMPARTMENT_{}", py_str(&profile)),
                   "reload":true,"clear_cache":profile}})
}
fn entry_name(e: &Value) -> Value {
    if truthy(get(e, "profile")) {
        get(e, "profile").clone()
    } else {
        get(e, "name").clone()
    }
}
fn op_parse_profiles(inp: &Value) -> Value {
    let mut text = s(get(inp, "text_input")).trim().to_string();
    if truthy(get(inp, "file_present")) && truthy(get(inp, "filename")) {
        if num(get(inp, "raw_len")) > 65536.0 {
            return err(400, "配置文件超过 64KB".into());
        }
        if truthy(get(inp, "decode_error")) {
            return err(400, "配置文件不是 UTF-8 文本".into());
        }
        let file_text = s(get(inp, "file_text")).trim();
        if !file_text.is_empty() { text = file_text.to_string(); }
    }
    if text.is_empty() {
        return err(400, "请粘贴 config 文本或上传 config 文件".into());
    }
    let parsed = get(inp, "parsed");
    if truthy(get(parsed, "error")) {
        return err(400, py_str(get(parsed, "error")));
    }
    if truthy(get(inp, "prep_error")) {
        return err(400, py_str(get(inp, "prep_error")));
    }
    let new: Vec<Value> = arr(get(inp, "new")).into_iter()
        .map(|e| if e.is_object() { e } else { json!({}) }).collect();
    let cf = if inp.get("cf").is_some() {
        get(inp, "cf").clone()
    } else {
        get(parsed, "cf").clone()
    };
    if new.is_empty() && !truthy(&cf) {
        return err(400, "没有可添加的新账号（全部已存在）".into());
    }
    let labels = get(inp, "labels");
    let exists = get(inp, "exists");
    let mut items: Vec<Value> = Vec::new();
    let mut renamed: Vec<Value> = Vec::new();
    for e in &new {
        let name = entry_name(e);
        let key = if truthy(get(e, "key_file")) {
            get(e, "key_file").clone()
        } else {
            json!("")
        };
        let label = if truthy(get(e, "label")) {
            get(e, "label").clone()
        } else if truthy(pick(labels, &name)) {
            pick(labels, &name).clone()
        } else {
            name.clone()
        };
        items.push(json!({"profile":name,"region":get(e,"region").clone(),
                          "label":label,"key_file":key,
                          "ready":truthy(&key)
                              && exists_for(exists, &name, &key)}));
        if truthy(get(e, "renamed_from")) {
            renamed.push(json!({"from":get(e,"renamed_from").clone(),
                                "to":name}));
        }
    }
    let cloudflare = if truthy(&cf) {
        let has_email = truthy(get(&cf, "email_present"))
            || truthy(get(&cf, "email"));
        json!({"present":true,
               "token_present":truthy(get(&cf,"token_present"))
                   || truthy(get(&cf,"token")),
               "email_masked":if has_email {
                   get(inp,"masked").clone()
               } else { Value::Null }})
    } else {
        Value::Null
    };
    let pending_id = if truthy(get(inp, "pending_id")) {
        get(inp, "pending_id").clone()
    } else {
        json!("<pending>")
    };
    json!({"status":200,
           "body":{"ok":true,"pending_id":pending_id,"profiles":items,
                   "skipped":arr(get(inp,"skipped")),"renamed":renamed,
                   "cloudflare":cloudflare},
           "call":{"create_pending":true,"read_limit":65537}})
}
fn op_commit_profiles(inp: &Value) -> Value {
    let pending = get(inp, "pending").clone();
    if !truthy(&pending) {
        return err(400, "确认已过期或无效，请重新解析".into());
    }
    let entries: Vec<Value> = arr(get(&pending, "profiles")).into_iter()
        .map(|e| if e.is_object() { e } else { json!({}) }).collect();
    let uploads = get(inp, "uploads");
    for e in &entries {
        let name = entry_name(e);
        let up = pick(uploads, &name);
        if !up.is_object() { continue; }
        if num(get(up, "len")) > 16384.0 {
            return err(400, format!("profile「{}」的私钥文件超过 16KB",
                                    py_str(&name)));
        }
        if !truthy(get(up, "is_key")) {
            return err(400, format!("profile「{}」上传的不是可用私钥文件（需含 \
                                     -----BEGIN ... PRIVATE KEY----- \
                                     且能实际解析）", py_str(&name)));
        }
    }
    if ["commit_value", "commit_os"].contains(&s(get(inp, "error_stage"))) {
        return err(500, format!("写入配置失败：{}",
                                py_str(get(inp, "error_text"))));
    }
    let results = get(inp, "results");
    let mut added = arr(get(results, "added"));
    if added.is_empty() { added = arr(get(results, "committed")); }
    if added.is_empty() {
        added = entries.iter().map(|e| entry_name(e)).collect();
    }
    let mut committed = arr(get(results, "committed"));
    if committed.is_empty() { committed = added.clone(); }
    let mut candidates = arr(get(results, "pem_candidates"));
    if candidates.is_empty() { candidates = entries.clone(); }
    let mut pem_failed: Vec<Value> = Vec::new();
    let mut pem_written: Vec<Value> = Vec::new();
    for c in &candidates {
        let c = if c.is_object() { c.clone() } else { json!({}) };
        let name = entry_name(&c);
        if !committed.contains(&name) { continue; }
        let key = get(&c, "key_file");
        let under = if c.get("under_home").is_some() {
            truthy(get(&c, "under_home"))
        } else {
            true
        };
        if !truthy(key) || !under || truthy(get(&c, "write_error")) {
            pem_failed.push(name);
        } else {
            pem_written.push(name);
        }
    }
    let cloudflare = if truthy(get(&pending, "cf")) {
        let st = get(inp, "cf_status");
        json!({"status":if truthy(st) { st.clone() } else { json!("ok") }})
    } else {
        json!({"status":"skipped"})
    };
    let compartments = get(inp, "compartments");
    let comp: Vec<Value> = match compartments {
        Value::Object(o) => sorted_values(
            o.keys().map(|k| json!(k)).collect()),
        Value::Array(_) => sorted_values(arr(compartments)),
        _ => Vec::new(),
    };
    let exists = get(inp, "exists");
    let mut keys: Vec<Value> = Vec::new();
    for name in &added {
        let entry = entries.iter().find(|e| &entry_name(e) == name)
            .cloned().unwrap_or_else(|| json!({}));
        let key = if truthy(get(&entry, "key_file")) {
            get(&entry, "key_file").clone()
        } else {
            json!("")
        };
        keys.push(json!({"profile":name,"key_file":key,
                         "ready":pem_written.contains(name)
                             || (truthy(&key)
                                 && exists_for(exists, name, &key))}));
    }
    json!({"status":200,
           "body":{"ok":true,"added":added,"keys":keys,
                   "pem_failed":pem_failed,"cloudflare":cloudflare,
                   "compartments":comp,
                   "restart":truthy(get(inp,"results"))},
           "call":{"commit":true,"pem_written":pem_written,
                   "read_limit":16385}})
}
fn op_constants(_inp: &Value) -> Value {
    json!({
        "pending_expire":600,"config_max_bytes":65536,
        "pem_max_bytes":16384,"token_len":24,
        "routes":[
            {"method":"GET","path":"/api/profiles"},
            {"method":"GET","path":"/api/profiles/{profile}/role"},
            {"method":"POST","path":"/api/profiles/refresh"},
            {"method":"POST","path":"/api/profiles/{profile}/key"},
            {"method":"DELETE","path":"/api/profiles/{profile}"},
            {"method":"POST","path":"/api/profiles/parse"},
            {"method":"POST","path":"/api/profiles/commit"}
        ]
    })
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "pending_create" => op_pending_create(inp),
        "pending_consume" => op_pending_consume(inp),
        "pending_reset" => op_pending_reset(inp),
        "is_private_key" => op_is_private_key(inp),
        "key_under_home" => op_key_under_home(inp),
        "configured_key_files" => op_configured_key_files(inp),
        "ordered_regions" => op_ordered_regions(inp),
        "list_profiles_route" => op_list_profiles(inp),
        "profile_role_route" => op_profile_role(inp),
        "refresh_profiles_route" => op_refresh(inp),
        "upload_key_route" => op_upload_key(inp),
        "delete_profile_route" => op_delete_profile(inp),
        "parse_profiles_route" => op_parse_profiles(inp),
        "commit_profiles_route" => op_commit_profiles(inp),
        "profiles_constants" => op_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,
                          "error":{"code":code,"message":msg}}));
    std::process::exit(1);
}

fn main() {
    let mut text = String::new();
    if std::io::stdin().read_to_string(&mut text).is_err() {
        fail("bad_json", "read failed");
    }
    if text.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if get(&req, "schema_version") != &json!(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() { fail("bad_input", "input must be object"); }
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"schema_version":1,"ok":true,
                                              "result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_pending_one_time() {
        let c = dispatch("pending_create",
            &json!({"token":"t1","now":100,"profiles":[]})).unwrap();
        assert_eq!(c["expires"], json!(700));
        let r = dispatch("pending_consume",
            &json!({"store":c["store"],"id":"t1","now":699})).unwrap();
        assert!(r["item"].is_object());
        let r2 = dispatch("pending_consume",
            &json!({"store":r["store"],"id":"t1","now":699})).unwrap();
        assert_eq!(r2["item"], Value::Null);
    }
    #[test]
    fn t_private_key_order() {
        let text = "-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----";
        let r = dispatch("is_private_key",
            &json!({"text":text,"parse_results":{"RSA":"ssh","Ed25519":"ok"}}))
            .unwrap();
        assert_eq!(r, json!(true));
        let r = dispatch("is_private_key",
            &json!({"text":text,"parse_results":{"RSA":"os","Ed25519":"ok"}}))
            .unwrap();
        assert_eq!(r, json!(false));
    }
    #[test]
    fn t_upload_guards() {
        let r = dispatch("upload_key_route",
            &json!({"profile":"P1","profiles":["P1"],"target":"/home/u/k.pem",
                    "under_home":true,"raw_len":20000,"is_key":true})).unwrap();
        assert_eq!(r["body"]["error"], json!("私钥文件超过 16KB"));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("profiles_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 7);
    }
}
